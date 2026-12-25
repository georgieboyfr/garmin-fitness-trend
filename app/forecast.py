"""
Prévisions météo des prochains jours (Open-Meteo) et meilleur créneau de chaque séance du coach.

- Lieu : la case de 0,1° (environ 10 km) d'où partent le plus de sorties des 60 derniers jours ; pour une
  course avec GPX dans les deux semaines, la case de son départ. Mêmes données envoyées que la météo
  des sorties : position et altitude arrondies.
- Créneaux comparés : les heures où le coureur part vraiment (son historique, semaine et week-end à
  part) ; jamais une heure à laquelle il ne court pas.
- Un autre créneau n'est proposé que s'il est nettement plus favorable que l'heure habituelle : chaleur
  d'abord, puis pluie, vent et froid. C'est une idée, le plan ne change pas.
"""
import logging
import urllib.error
import urllib.parse
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np

from . import gpx_store, queries, settings, weather

log = logging.getLogger("forecast")

REFRESH = timedelta(hours=3)
STALE = timedelta(hours=12)        # au-delà, une prévision n'est plus montrée
HOME_DAYS = 60
RACE_DAYS = 14
HOURS_DAYS = 180
MIN_STARTS = 5
FIELDS = {"temp": "temperature_2m", "rain_pct": "precipitation_probability", "rain_mm": "precipitation",
          "wind": "wind_speed_10m"}
HOT_C = weather.WARM_C
# gêne d'un créneau, en « degrés de chaleur » (repères à valider)
COLD_BASE_C, COLD_WEIGHT = 0.0, 0.5
RAIN_WEIGHT = 5.0                  # pluie certaine
WIND_BASE_KMH, WIND_WEIGHT = 20.0, 0.2
BETTER_BY = 3.0                    # un autre créneau n'est proposé qu'à partir de 3 points de moins


# ---------- récupération ----------

def home_place(conn, today: date) -> tuple[float, float, int] | None:
    """(lat, lon, une sortie) de la case d'où partent le plus de sorties récentes."""
    since = (today - timedelta(days=HOME_DAYS)).isoformat()
    recent = [r[0] for r in conn.execute(
        "SELECT a.id FROM activities a JOIN activity_metrics m ON m.activity_id = a.id"
        " WHERE a.start_time_local >= ? AND a.deleted_in_garmin = 0 AND m.terrain != 'indoor'"
        " ORDER BY a.start_time_local DESC", (since,))]
    starts = queries.start_positions(conn)
    cells = [(round(starts[i][0], 1), round(starts[i][1], 1), i) for i in recent if i in starts]
    if not cells:
        return None
    best = Counter(c[:2] for c in cells).most_common(1)[0][0]
    return next(c for c in cells if c[:2] == best)


def query(lat: float, lon: float, altitude: float | None, days: int) -> str:
    params = {"latitude": round(lat, 1), "longitude": round(lon, 1), "hourly": ",".join(FIELDS.values()),
              "forecast_days": days, "timeformat": "unixtime"}
    if altitude is not None:
        params["elevation"] = round(altitude / weather.ALTITUDE_STEP_M) * weather.ALTITUDE_STEP_M
    return f"{weather.FORECAST_URL}?{urllib.parse.urlencode(params, safe=',')}"


def compact(data: dict) -> dict | None:
    """Séries horaires gardées en base ; None si la réponse est inexploitable."""
    hourly = data.get("hourly") or {}
    times = hourly.get("time") or []
    out = {"time": times} | {k: hourly.get(name) or [None] * len(times) for k, name in FIELDS.items()}
    ok = len(times) > 1 and all(len(v) == len(times) for v in out.values())
    return out if ok and any(v is not None for v in out["temp"]) else None


class ForecastJob:
    """Rafraîchit les prévisions du lieu habituel et des courses proches, toutes les 3 heures."""

    def __init__(self, config, get_json=weather._get_json):
        self.config, self.get_json = config, get_json
        self._not_before = None

    def run(self, conn, now: datetime | None = None) -> bool:
        now = now or datetime.now(UTC)
        if not self.config.weather or (self._not_before and now < self._not_before):
            return False
        self._not_before = now + REFRESH
        today = now.astimezone(ZoneInfo(self.config.timezone)).date()
        places = {}
        if (home := home_place(conn, today)):
            places["home"] = (*home[:2], weather.mean_altitude(self.config, home[2]), 7)
        for r in conn.execute("SELECT id, race_date, gpx_id FROM coach_races WHERE race_date BETWEEN ? AND ?",
                              (today.isoformat(), (today + timedelta(days=RACE_DAYS)).isoformat())):
            if r["gpx_id"] and gpx_store.exists(self.config, r["gpx_id"]):
                lats, lons, eles, _ = gpx_store.route(self.config, r["gpx_id"])
                alt = [e for e in eles if e is not None]
                places[f"race_{r['id']}"] = (lats[0], lons[0], float(np.median(alt)) if alt else None, 16)
        found = {}
        for key, (lat, lon, alt, days) in places.items():
            try:
                hours = compact(self.get_json(query(lat, lon, alt, days)))
            except (OSError, ValueError, urllib.error.URLError) as e:
                log.warning("Prévisions indisponibles, nouvel essai dans 3 heures : %s", e)
                return False
            if hours:
                found[key] = {"fetched_at": now.replace(microsecond=0).isoformat(), "hours": hours}
        settings.set_state(conn, "forecast", found)
        return bool(found)


def stored(conn, key: str, now: datetime | None = None) -> dict | None:
    """Prévision gardée en base, si elle n'est pas trop vieille."""
    row = (settings.get_state(conn, "forecast") or {}).get(key)
    now = now or datetime.now(UTC)
    if not row or now - datetime.fromisoformat(row["fetched_at"]) > STALE:
        return None
    return row["hours"]


# ---------- créneaux (fonctions pures) ----------

def usual_hours(acts: list[dict], day: date) -> list[int] | None:
    """Heures de départ du coureur, en semaine ou le week-end selon `day`, triées ; toutes les sorties
    s'il y en a trop peu ces jours-là ; None sans assez d'historique."""
    since = day - timedelta(days=HOURS_DAYS)
    recent = [a["start"] for a in acts if since <= a["start"].date() <= day]
    same = [s for s in recent if (s.weekday() >= 5) == (day.weekday() >= 5)]
    starts = same if len(same) >= MIN_STARTS else recent
    return sorted(s.hour for s in starts) if len(starts) >= MIN_STARTS else None


def window(hours: dict, start: datetime, minutes: float) -> dict | None:
    """Conditions d'un créneau : température, vent moyens, risque de pluie le plus haut."""
    a, b = start.timestamp(), start.timestamp() + minutes * 60
    t = np.array(hours["time"], dtype=float)
    if t[0] > a or t[-1] < b:
        return None
    at = np.arange(a, b + 1, 600.0)

    def series(key):
        v = np.array([np.nan if x is None else x for x in hours[key]], dtype=float)
        ok = np.isfinite(v)
        return np.interp(at, t[ok], v[ok]) if ok.any() else None
    temp, rain, wind = series("temp"), series("rain_pct"), series("wind")
    return {"hour": start.hour, "temp": round(float(temp.mean())),
            "rain_pct": round(float(rain.max())) if rain is not None else None,
            "wind": round(float(wind.mean())) if wind is not None else None}


def discomfort(w: dict) -> float:
    return (weather.heat(w["temp"]) + COLD_WEIGHT * max(0.0, COLD_BASE_C - w["temp"])
            + RAIN_WEIGHT * (w["rain_pct"] or 0) / 100
            + WIND_WEIGHT * max(0.0, (w["wind"] or 0) - WIND_BASE_KMH))


def slot(session: dict, hours: dict, starts: list[int] | None, tz: ZoneInfo, now: datetime) -> dict | None:
    """Créneau habituel d'une séance et, s'il est nettement meilleur, celui à lui préférer."""
    if not starts or not session.get("minutes"):
        return None
    day = date.fromisoformat(session["date"])
    low, high = int(np.percentile(starts, 5)), int(np.percentile(starts, 95))
    windows = {}
    for h in range(low, high + 1):
        start = datetime(day.year, day.month, day.day, h, tzinfo=tz)
        if start > now and (w := window(hours, start, session["minutes"])):
            windows[h] = w
    if not windows:
        return None
    middle = Counter(starts).most_common(1)[0][0]
    usual = windows[min(windows, key=lambda h: abs(h - middle))]
    best = min(windows.values(), key=lambda w: (discomfort(w), abs(w["hour"] - middle)))
    better = best if discomfort(usual) - discomfort(best) >= BETTER_BY else None
    kept = better or usual
    return {"usual": usual, "better": better,
            "effort": bool(session.get("hard")) and kept["temp"] >= HOT_C}


def annotate(week: dict | None, hours: dict | None, acts: list[dict], tz: ZoneInfo, now: datetime):
    """Ajoute à chaque séance à venir de la semaine la météo de son créneau."""
    if week and hours:
        for s in week["sessions"]:
            if s["status"] in ("à venir", "aujourd'hui") and s["type"] != "course":
                s["slot"] = slot(s, hours, usual_hours(acts, date.fromisoformat(s["date"])), tz, now)
    return week


def race_weather(conn, race: dict, tz: ZoneInfo, start_hour: int = 9, hours: float = 4) -> dict | None:
    """Prévision du jour de la course, à partir de 9 h (heure de départ inconnue)."""
    found = stored(conn, f"race_{race['id']}")
    if not found:
        return None
    d = date.fromisoformat(race["race_date"])
    return window(found, datetime(d.year, d.month, d.day, start_hour, tzinfo=tz), hours * 60)

