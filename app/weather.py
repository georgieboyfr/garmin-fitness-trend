"""
Météo des sorties (Open-Meteo) et effet mesuré de la chaleur sur la FC du coureur.

Récupération (planificateur, par petits lots, hors synchro) : température, humidité et vent heure par
heure, moyennés sur la durée de la sortie. Envoyés au service : la position de départ arrondie à
0,1° (environ 10 km), l'altitude moyenne arrondie à 50 m (la température en dépend : en montagne, la
position arrondie peut tomber dans la vallée d'à côté) et le jour. Jamais la trace, l'heure ni le nom.

Effet de la chaleur (fonctions pures) : l'écart de FC de chaque sortie à celle attendue à sa vitesse
(hr_speed, relation des 90 jours précédents) est rapproché de sa chaleur par rapport à celle de ces
mêmes 90 jours. Comparer à une période récente retire l'essentiel des progrès et l'acclimatation déjà
acquise. Seul le graphique de la FC à la même vitesse (progress) en est corrigé : forme du jour, EF et
estimateur ne changent pas (choix de Greg).
"""
import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, date, datetime, timedelta

import numpy as np

from . import hr_speed
from .elevation_job import dem_profile_path
from .series import read_series
from .sports import RUNNING_TYPES

log = logging.getLogger("weather")

VERSION = 1
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
FIELDS = {"temp": "temperature_2m", "humidity": "relative_humidity_2m", "wind": "wind_speed_10m"}
RECENT_DAYS = 7            # l'archive a quelques jours de retard : avant, l'analyse des modèles du jour
EMPTY_AFTER_DAYS = 14      # sans donnée passé ce délai : noté, plus redemandé
POSITION_DECIMALS = 1
ALTITUDE_STEP_M = 50
PAUSE_S = 0.3              # entre deux demandes ; limites gratuites : 600 par minute, 5 000 par heure
BATCH = 60
RETRY_AFTER = timedelta(hours=1)


class WeatherUnavailable(RuntimeError):
    """Service injoignable ou limite atteinte : à retenter plus tard."""


def _get_json(url: str, timeout: int = 30) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "garmin-fitness-trend"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


# ---------- récupération ----------

def query(lat: float, lon: float, altitude: float | None, start: datetime, end: datetime,
          today: date) -> tuple[str, str]:
    """(source, adresse) de la demande : jours entiers en UTC, position et altitude arrondies."""
    recent = (today - end.date()).days < RECENT_DAYS
    params = {"latitude": round(lat, POSITION_DECIMALS), "longitude": round(lon, POSITION_DECIMALS),
              "start_date": start.date().isoformat(),
              "end_date": (end + timedelta(hours=1)).date().isoformat(),
              "hourly": ",".join(FIELDS.values()), "timeformat": "unixtime"}
    if altitude is not None:
        params["elevation"] = round(altitude / ALTITUDE_STEP_M) * ALTITUDE_STEP_M
    base = FORECAST_URL if recent else ARCHIVE_URL
    return "forecast" if recent else "archive", f"{base}?{urllib.parse.urlencode(params, safe=',')}"


def average(data: dict, start: datetime, end: datetime) -> dict | None:
    """Moyennes sur la durée de la sortie, valeurs horaires interpolées à la minute ; None sans
    température sur toute la durée."""
    hourly = data.get("hourly") or {}
    times = np.array(hourly.get("time") or [], dtype=float)
    a, b = start.timestamp(), max(end.timestamp(), start.timestamp() + 60)
    at = np.arange(a, b + 1, 60.0)

    def values(name):
        raw = hourly.get(FIELDS[name]) or []
        if len(raw) != times.size:
            return None
        v = np.array([np.nan if x is None else x for x in raw], dtype=float)
        ok = np.isfinite(v)
        if not ok.any() or times[ok][0] > a or times[ok][-1] < b - 3600:
            return None
        return np.interp(at, times[ok], v[ok])
    temp = values("temp")
    if temp is None:
        return None
    humidity, wind = values("humidity"), values("wind")
    return {"temp_c": round(float(temp.mean()), 1), "temp_max_c": round(float(temp.max()), 1),
            "humidity_pct": round(float(humidity.mean())) if humidity is not None else None,
            "wind_kmh": round(float(wind.mean()), 1) if wind is not None else None}


def pending(conn) -> list:
    """Sorties en extérieur sans météo, de la plus récente à la plus ancienne."""
    types = tuple(RUNNING_TYPES)
    return conn.execute(
        "SELECT a.id, a.start_time_utc, COALESCE(m.elapsed_s, a.duration_s, 0) AS elapsed_s, t.signature"
        " FROM activities a JOIN activity_tracks t ON t.activity_id = a.id"
        " JOIN activity_metrics m ON m.activity_id = a.id"
        " LEFT JOIN activity_weather w ON w.activity_id = a.id"
        " WHERE a.deleted_in_garmin = 0 AND m.terrain != 'indoor' AND length(t.signature) >= 16"
        f" AND a.activity_type IN ({','.join('?' * len(types))})"
        " AND (w.activity_id IS NULL OR w.version < ?) ORDER BY a.start_time_utc DESC",
        (*types, VERSION)).fetchall()


def mean_altitude(config, activity_id: int) -> float | None:
    """Altitude médiane de la sortie : profil du terrain s'il est déjà là, sinon celle de la montre."""
    import pyarrow.parquet as pq
    try:
        path = dem_profile_path(config, activity_id)
        table = (pq.read_table(path, columns=["altitude_m"]) if path.exists()
                 else read_series(config.series_dir, activity_id, ["altitude_m"]))
        alt = table["altitude_m"].to_numpy().astype(float)
    except (OSError, KeyError, ValueError):
        return None
    alt = alt[np.isfinite(alt)]
    return float(np.median(alt)) if alt.size else None


class WeatherJob:
    """Complète la météo manquante, par lots ; se met en pause quand le service refuse ou tombe."""

    def __init__(self, config, get_json=_get_json, sleep=time.sleep):
        self.config, self.get_json, self.sleep = config, get_json, sleep
        self._not_before = None
        self._waiting: dict[int, datetime] = {}     # sorties récentes sans donnée : essai suivant

    def run(self, conn, now: datetime | None = None, limit: int = BATCH) -> int:
        now = now or datetime.now(UTC)
        if not self.config.weather or (self._not_before and now < self._not_before):
            return 0
        rows = [r for r in pending(conn) if self._waiting.get(r["id"], now) <= now][:limit]
        done = 0
        for i, r in enumerate(rows):
            if i:
                self.sleep(PAUSE_S)
            try:
                done += self._one(conn, r, now)
            except WeatherUnavailable as e:
                log.warning("Météo indisponible, nouvel essai dans une heure : %s", e)
                self._not_before = now + RETRY_AFTER
                break
        if done:
            log.info("Météo : %d sortie(s) complétée(s), %d à venir", done, len(pending(conn)))
        return done

    def _one(self, conn, r, now: datetime) -> bool:
        lat, lon = np.frombuffer(r["signature"], dtype=np.float64, count=2)
        start = datetime.fromisoformat(r["start_time_utc"].replace("Z", "+00:00"))
        end = start + timedelta(seconds=r["elapsed_s"] or 0)
        altitude = mean_altitude(self.config, r["id"])
        source, url = query(float(lat), float(lon), altitude, start, end, now.date())
        try:
            data = self.get_json(url)
        except urllib.error.HTTPError as e:
            if e.code == 400:        # demande refusée pour cette sortie : les autres continuent
                log.warning("Météo de la sortie %s refusée par le service", r["id"])
                self._waiting[r["id"]] = now + timedelta(days=1)
                return False
            raise WeatherUnavailable(f"HTTP {e.code}") from None
        except (OSError, ValueError) as e:
            raise WeatherUnavailable(str(e) or e.__class__.__name__) from None
        found = average(data, start, end)
        if found is None and (now - end).days < EMPTY_AFTER_DAYS:
            self._waiting[r["id"]] = now + timedelta(hours=6)
            return False
        values = found or dict.fromkeys(("temp_c", "temp_max_c", "humidity_pct", "wind_kmh"))
        with conn:
            conn.execute(
                "INSERT OR REPLACE INTO activity_weather (activity_id, version, source, temp_c, temp_max_c,"
                " humidity_pct, wind_kmh, fetched_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (r["id"], VERSION, source, values["temp_c"], values["temp_max_c"], values["humidity_pct"],
                 values["wind_kmh"], now.replace(microsecond=0).isoformat()))
        return True


def of_activity(conn, activity_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM activity_weather WHERE activity_id=? AND temp_c IS NOT NULL",
                       (activity_id,)).fetchone()
    return dict(row) if row else None


# ---------- effet de la chaleur sur la FC ----------

HEAT_BASE_C = 15.0         # en dessous, la température n'est pas comptée comme chaleur (à valider)
YEARS = 3
MIN_RUNS = 30              # sorties comparables
MIN_WARM = 10              # dont sorties d'au moins 20 °C
WARM_C = 20.0


def heat(temp_c: float) -> float:
    return max(0.0, temp_c - HEAT_BASE_C)


def runs_with_weather(conn) -> list[dict]:
    """Sorties en extérieur avec leurs minutes stables et leur température, dans l'ordre."""
    return [{"id": r["id"], "start": r["start_time_local"], "name": r["name"], "temp": r["temp_c"],
             "blocks": json.loads(r["steady_blocks"])}
            for r in conn.execute(
                "SELECT x.id, x.start_time_local, n.name, m.steady_blocks, w.temp_c FROM activity_metrics m"
                " JOIN activities x ON x.id = m.activity_id JOIN activity_names n ON n.activity_id = x.id"
                " LEFT JOIN activity_weather w ON w.activity_id = x.id"
                " WHERE m.steady_blocks IS NOT NULL AND m.terrain != 'indoor' AND x.deleted_in_garmin = 0"
                " ORDER BY x.start_time_local")]


def heat_points(runs: list[dict], today: date) -> list[dict]:
    return [g for g in hr_gaps(runs, today) if g["extra"] is not None]


def hr_gaps(runs: list[dict], today: date) -> list[dict]:
    """Pour chaque sortie : écart de FC à l'attendu (bpm) et chaleur de plus ou de moins que dans les
    90 jours précédents (degrés au-dessus de HEAT_BASE_C ; None si la météo n'est pas connue)."""
    since = (today - timedelta(days=365 * YEARS)).isoformat()
    out, first = [], 0
    for i, r in enumerate(runs):
        if r["start"] < since or len(r["blocks"]) < hr_speed.MIN_ACTIVITY_BLOCKS:
            continue
        window = (datetime.fromisoformat(r["start"]) - timedelta(days=hr_speed.HISTORY_DAYS)).isoformat()
        while runs[first]["start"] < window:
            first += 1
        past = [x for x in runs[first:i] if x["start"] < r["start"] and x["blocks"]]
        result = hr_speed.assess(hr_speed.fit([b for x in past for b in x["blocks"]]), r["blocks"])
        known = [(heat(x["temp"]), len(x["blocks"])) for x in past if x["temp"] is not None]
        weight = sum(n for _, n in known)
        # la chaleur habituelle n'a de sens que si la météo de presque toute la période est connue
        if not result:
            continue
        enough = r["temp"] is not None and weight and weight >= 0.8 * sum(len(x["blocks"]) for x in past)
        extra = round(heat(r["temp"]) - sum(h * n for h, n in known) / weight, 2) if enough else None
        out.append({"id": r["id"], "date": r["start"][:10], "name": r["name"], "temp": r["temp"],
                    "hr_diff": result["hr_diff"], "extra": extra})
    return out


def heat_effect(points: list[dict]) -> dict:
    """Battements de plus par degré de chaleur : droite des moindres carrés, avec son intervalle à
    95 % (erreurs robustes : certaines sorties sont bien plus dispersées que d'autres).
    status : few (pas assez de sorties), none (pas d'effet net) ou measured."""
    n, warm = len(points), sum(p["temp"] >= WARM_C for p in points)
    out = {"n": n, "warm": warm, "status": "few"}
    if n < MIN_RUNS or warm < MIN_WARM:
        return out
    x = np.array([p["extra"] for p in points])
    y = np.array([p["hr_diff"] for p in points])
    xc = x - x.mean()
    sxx = float((xc ** 2).sum())
    if sxx < 1e-6:
        return out
    slope = float((xc * y).sum() / sxx)
    resid = y - y.mean() - slope * xc
    leverage = 1 / n + xc ** 2 / sxx
    se = float(np.sqrt((xc ** 2 * (resid / (1 - np.minimum(leverage, 0.99))) ** 2).sum()) / sxx)
    low, high = slope - 1.96 * se, slope + 1.96 * se
    return {**out, "status": "measured" if low > 0 else "none", "per_10c": round(10 * slope, 1),
            "low": round(10 * low, 1), "high": round(10 * high, 1)}


def analysis(conn, today: date) -> dict:
    """Points et effet mesuré, pour la page Forme et la fiche de sortie."""
    gaps = hr_gaps(runs_with_weather(conn), today)
    points = [g for g in gaps if g["extra"] is not None]
    return {"gaps": gaps, "points": points, "effect": heat_effect(points), "base": HEAT_BASE_C}


def explained(result: dict, activity_id: int) -> float | None:
    """Part de l'écart de FC d'une sortie que ta chaleur habituelle explique (bpm, au moins 1), si
    l'effet est mesuré."""
    if result["effect"]["status"] != "measured":
        return None
    p = next((p for p in result["points"] if p["id"] == activity_id), None)
    bpm = p["extra"] * result["effect"]["per_10c"] / 10 if p else 0
    return round(bpm, 1) if abs(bpm) >= 1 else None
