"""
Calcul et stockage des métriques des sorties de course à pied (voir metrics.py).

Une sortie est (re)calculée si elle n'a pas encore de métriques, si METRICS_VERSION a
changé, ou si les paramètres physiologiques (FC repos, FC max, LTHR, sexe : réglés dans
l'admin, sinon ceux du .env) ne sont plus ceux utilisés. Le D+ doit être calculé avant
(classement route ou trail).

Les meilleurs efforts (bests.py) sont calculés dans la même passe, sauf sur tapis (distance
de l'accéléromètre, peu fiable) ; la VAM utilise l'altitude retenue pour le D+ (baromètre
ou profil MNT).

La FC est nettoyée avant tout calcul (hr_clean.py), sauf si le coureur a gardé celle d'origine (table
hr_kept). FC repos, FC max et LTHR peuvent dépendre de la date de la sortie (params_on).
"""
import json
import logging
from collections import Counter
from datetime import UTC, date, datetime, timedelta

import numpy as np
import pyarrow.parquet as pq

from . import climb_routes, endurance, grade, hr_clean, hr_speed, settings, stride
from .bests import activity_bests, clean_altitude, clean_distance
from .elevation import median_filter, resample, series_distance
from .elevation_job import dem_profile_path
from .metrics import _seconds, activity_metrics, decoupling_gap
from .series import read_series
from .sports import RUNNING_TYPES

log = logging.getLogger("metrics")

METRICS_VERSION = 8   # 2 : meilleurs efforts (bests.py) ; 3 : EF et découplage ;
                      # 4 : FC moyenne des efforts, paliers de montée, VAP, portions stables ;
                      # 5 : temps par tranche de pente ; 6 : VAP selon la courbe de Strava ;
                      # 7 : demi-heures des sorties longues, foulée ;
                      # 8 : FC nettoyée, découplage sur la VAP, montées


def _now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def params_of(config, conn=None) -> dict:
    """Paramètres physiologiques en vigueur : ceux réglés dans l'admin, sinon ceux du .env."""
    p = {"hr_rest": config.hr_rest, "hr_max": config.hr_max, "lthr": config.lthr, "sex": config.sex}
    if conn is not None:
        p.update({k: v for k, v in settings.get(conn, "physiology").items()
                  if v is not None and k != "history"})
    return p


DATED = ("hr_rest", "hr_max", "lthr")


def history(conn) -> list[dict]:
    """Anciennes valeurs de FC repos, FC max et LTHR, de la plus ancienne à la plus récente : chacune
    vaut pour les sorties d'avant sa date « until »."""
    return sorted(settings.get(conn, "physiology")["history"] or [], key=lambda h: h["until"])


def params_on(params: dict, past: list[dict], day: str) -> dict:
    """Paramètres valables le jour d'une sortie (AAAA-MM-JJ) : l'ancienne valeur si la sortie est d'avant
    un changement daté, sinon celle en vigueur."""
    old = next((h for h in past if day < h["until"]), None)
    return {**params, **{k: old[k] for k in DATED}} if old else params


def set_params(config, conn, values: dict, since: date | None = None) -> dict:
    """Enregistre les paramètres réglés dans l'admin, après contrôle de cohérence. since : ils ne valent
    qu'à partir de ce jour, les sorties d'avant gardent les valeurs actuelles ; sans date, c'est une
    correction, qui vaut aussi pour le passé (hors changements déjà datés)."""
    stored = settings.get(conn, "physiology")
    candidate = {**stored, **settings.VALIDATORS["physiology"](values)}
    merged = {**params_of(config), **{k: v for k, v in candidate.items() if v is not None}}
    if not merged["hr_rest"] < merged["lthr"] < merged["hr_max"]:
        raise ValueError("Il faut FC repos < LTHR < FC max")
    past = history(conn)
    if since:
        if past and since.isoformat() <= past[-1]["until"]:
            raise ValueError("La date doit être après le dernier changement daté "
                             f"({date.fromisoformat(past[-1]['until']):%d/%m/%Y}).")
        now = params_of(config, conn)
        past = [*past, {"until": since.isoformat(), **{k: now[k] for k in DATED}}]
    settings.update(conn, "physiology", {**values, "history": past or None})
    return params_of(config, conn)


def forget_change(conn, until: str):
    """Oublie un changement daté : les sorties d'avant prennent les valeurs suivantes."""
    past = history(conn)
    left = [h for h in past if h["until"] != until]
    if len(left) == len(past):
        raise ValueError("Changement introuvable.")
    settings.update(conn, "physiology", {"history": left or None})


def _key(params) -> str:
    return json.dumps(params, sort_keys=True)


def pending_metrics(conn, config) -> list[int]:
    types = tuple(RUNNING_TYPES)
    params, past = params_of(config, conn), history(conn)
    keys: dict[str, str] = {}

    def outdated(r) -> bool:
        if r["stale"]:
            return True
        day = r["start_time_local"][:10]
        if day not in keys:
            keys[day] = _key(params_on(params, past, day))
        return r["params"] != keys[day]
    return [r["id"] for r in conn.execute(
        "SELECT a.id, a.start_time_local, m.params,"
        " (m.activity_id IS NULL OR m.version < ?"
        "  OR e.computed_at > m.computed_at) AS stale"     # D+ recalculé depuis : terrain à revoir
        " FROM activities a"
        " JOIN activity_series s ON s.activity_id = a.id AND s.status = 'ok'"
        " JOIN activity_elevation e ON e.activity_id = a.id"
        " LEFT JOIN activity_metrics m ON m.activity_id = a.id"
        f" WHERE a.deleted_in_garmin = 0 AND a.activity_type IN ({','.join('?' * len(types))})"
        " ORDER BY a.start_time_utc",
        (METRICS_VERSION, *types),
    ) if outdated(r)]


def keep_original_hr(conn, activity_id: int, keep: bool):
    """Garde la FC d'origine d'une sortie (ou la nettoie de nouveau) : la sortie est à recalculer."""
    with conn:
        if keep:
            conn.execute("INSERT OR REPLACE INTO hr_kept (activity_id, decided_at) VALUES (?, ?)",
                         (activity_id, _now_iso()))
        else:
            conn.execute("DELETE FROM hr_kept WHERE activity_id=?", (activity_id,))
        conn.execute("UPDATE activity_metrics SET version=0 WHERE activity_id=?", (activity_id,))


def original_hr_kept(conn, activity_id: int) -> bool:
    return conn.execute("SELECT 1 FROM hr_kept WHERE activity_id=?", (activity_id,)).fetchone() is not None


def cleaned_hr(table, kept: bool = False) -> dict:
    """FC de la série, nettoyée (hr_clean) sauf si le coureur garde celle d'origine."""
    hr = table.column("heart_rate").to_numpy(zero_copy_only=False).astype(float)
    if kept or not table.num_rows:
        return {"hr": hr, "load_hr": hr, "spike_s": 0, "lock_s": 0, "unreliable": False}
    return hr_clean.clean(_seconds(table.column("timestamp").to_numpy(zero_copy_only=False)), hr,
                          table.column("cadence_rpm").to_numpy(zero_copy_only=False).astype(float),
                          series_distance(table))


def compute_pending(config, conn, progress=None) -> Counter:
    ids = pending_metrics(conn, config)
    counts = Counter()
    if not ids:
        return counts
    current, past = params_of(config, conn), history(conn)
    days = dict(conn.execute("SELECT id, start_time_local FROM activities").fetchall())
    kept = {r[0] for r in conn.execute("SELECT activity_id FROM hr_kept")}
    gains = dict(conn.execute("SELECT activity_id, gain_m FROM activity_elevation").fetchall())
    sources = dict(conn.execute("SELECT activity_id, source FROM activity_elevation").fetchall())
    log.info("Métriques de %d sortie(s)", len(ids))
    for index, activity_id in enumerate(ids, 1):
        if progress:
            progress("métriques des sorties", index, len(ids), str(activity_id))
        p = params_on(current, past, days[activity_id][:10])
        key = _key(p)
        try:
            table = read_series(config.series_dir, activity_id,
                                ["timestamp", "distance_m", "lat", "lon", "heart_rate", "altitude_m",
                                 "cadence_rpm"])
            pulse = cleaned_hr(table, activity_id in kept)
            m = activity_metrics(table, gains.get(activity_id),
                                 p["hr_rest"], p["hr_max"], p["lthr"], p["sex"], pulse)
            if m["terrain"] == "indoor":
                bests, extra = [], {"gap_pace_s_km": None, "steady_blocks": None, "grade_bins": None,
                                    "half_hours": None, "stride": None, "decoupling_gap": None,
                                    "climbs": []}
            else:
                bests, extra = _bests_and_profile(config, activity_id, table, sources.get(activity_id),
                                                  pulse["hr"])
        except Exception as e:
            log.warning("Métriques de %s en erreur : %s", activity_id, e)
            counts["metrics_errors"] += 1
            continue
        with conn:
            conn.execute(
                "INSERT INTO activity_metrics (activity_id, elapsed_s, moving_s, avg_hr, max_hr, trimp, hrss,"
                " zone1_s, zone2_s, zone3_s, zone4_s, zone5_s, hr_best_20min, hr_best_30min, hr_best_60min,"
                " terrain, ef, decoupling_pct, gap_pace_s_km, steady_blocks, grade_bins, half_hours, stride,"
                " decoupling_gap_pct, hr_spike_s, hr_lock_s, hr_unreliable,"
                f" version, params, computed_at) VALUES ({', '.join('?' * 30)})"
                " ON CONFLICT(activity_id) DO UPDATE SET elapsed_s=excluded.elapsed_s,"
                " moving_s=excluded.moving_s, avg_hr=excluded.avg_hr, max_hr=excluded.max_hr,"
                " trimp=excluded.trimp, hrss=excluded.hrss, zone1_s=excluded.zone1_s,"
                " zone2_s=excluded.zone2_s, zone3_s=excluded.zone3_s, zone4_s=excluded.zone4_s,"
                " zone5_s=excluded.zone5_s, hr_best_20min=excluded.hr_best_20min,"
                " hr_best_30min=excluded.hr_best_30min, hr_best_60min=excluded.hr_best_60min,"
                " terrain=excluded.terrain, ef=excluded.ef, decoupling_pct=excluded.decoupling_pct,"
                " gap_pace_s_km=excluded.gap_pace_s_km, steady_blocks=excluded.steady_blocks,"
                " grade_bins=excluded.grade_bins, half_hours=excluded.half_hours,"
                " stride=excluded.stride, decoupling_gap_pct=excluded.decoupling_gap_pct,"
                " hr_spike_s=excluded.hr_spike_s, hr_lock_s=excluded.hr_lock_s,"
                " hr_unreliable=excluded.hr_unreliable,"
                " version=excluded.version, params=excluded.params,"
                " computed_at=excluded.computed_at",
                (activity_id, m["elapsed_s"], m["moving_s"], m["avg_hr"], m["max_hr"], m["trimp"], m["hrss"],
                 *m["zones_s"], m["hr_best_20min"], m["hr_best_30min"], m["hr_best_60min"], m["terrain"],
                 m["ef"], m["decoupling_pct"], extra["gap_pace_s_km"], extra["steady_blocks"],
                 extra["grade_bins"], extra["half_hours"],
                 extra["stride"], extra["decoupling_gap"], pulse["spike_s"], pulse["lock_s"],
                 int(pulse["unreliable"]), METRICS_VERSION, key, _now_iso()),
            )
            conn.execute("DELETE FROM activity_bests WHERE activity_id=?", (activity_id,))
            conn.executemany(
                "INSERT INTO activity_bests (activity_id, kind, key, value, start_s, extra, avg_hr)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                [(activity_id, b["kind"], b["key"], b["value"], b["start_s"], b["extra"], b["avg_hr"])
                 for b in bests],
            )
            conn.execute("DELETE FROM activity_climbs WHERE activity_id=?", (activity_id,))
            conn.executemany("INSERT OR REPLACE INTO activity_climbs (activity_id, start_s, points)"
                             " VALUES (?, ?, ?)",
                             [(activity_id, float(c[0, climb_routes.T]), c.astype(np.float64).tobytes())
                              for c in extra["climbs"]])
        counts["metrics"] += 1
    log.info("Métriques calculées pour %d sortie(s)", counts["metrics"])
    return counts


def _altitude_profile(config, activity_id, table, source):
    """(distance, altitude) filtrée à pas de 10 m : baromètre, ou profil MNT en cache."""
    if source == "barometer":
        alt = table.column("altitude_m").to_numpy(zero_copy_only=False).astype(float)
        dist, alt = resample(series_distance(table), alt, 10.0)
    elif source == "dem" and dem_profile_path(config, activity_id).exists():
        prof = pq.read_table(dem_profile_path(config, activity_id))
        dist, alt = resample(prof["distance_m"].to_numpy(), prof["altitude_m"].to_numpy().astype(float), 10.0)
    else:
        return None, None
    return (dist, median_filter(alt, 3)) if alt.size > 1 else (None, None)


def _bests_and_profile(config, activity_id, table, source, hr):
    """Meilleurs efforts, VAP, portions stables, tranches de pente et montées : tout ce qui demande le
    profil d'altitude. hr : FC nettoyée."""
    t = _seconds(table.column("timestamp").to_numpy(zero_copy_only=False))
    raw_d = np.asarray(series_distance(table), dtype=float)
    dist, alt = _altitude_profile(config, activity_id, table, source)
    bests = activity_bests(t, raw_d, dist, alt, hr)
    ok = np.isfinite(t) & np.isfinite(raw_d)
    gap, eq_at_t, bins, drift, climbs = None, None, None, None, []
    if dist is not None and ok.sum() > 1:
        # le profil suit la distance brute de la série : le temps s'y lit sur la même échelle
        t_at = np.interp(dist, np.maximum.accumulate(raw_d[ok]), t[ok])
        gap = grade.gap_pace(t_at, dist, alt)
        bins = grade.grade_bins(t_at, dist, alt)
        eq_at_t = np.interp(np.maximum.accumulate(raw_d[ok]), dist, grade.equivalent_distance(dist, alt))
        t_eq = t[ok]
        drift = decoupling_gap(t_eq, raw_d[ok], eq_at_t, hr[ok])
        climbs = _climbs(table, t, raw_d, hr, t_at, dist, alt)
    else:
        t_eq, eq_at_t = clean_distance(t, raw_d)      # sans altitude : plat
    blocks = hr_speed.steady_blocks(t_eq, eq_at_t, hr[ok])      # clean_distance garde aussi les points ok
    halves = endurance.half_hours(t_eq, eq_at_t, hr[ok])
    cadence = table.column("cadence_rpm").to_numpy(zero_copy_only=False).astype(float)[ok]
    clean = np.maximum.accumulate(raw_d[ok])
    slope = np.interp(clean, dist, grade.smoothed_grade(dist, alt) * 100) if dist is not None else clean * 0
    steps = stride.summary(t[ok], clean, slope, cadence) if ok.sum() > 1 else None
    return bests, {"decoupling_gap": drift, "climbs": climbs,
                   "half_hours": json.dumps(halves) if halves else None,
                   "stride": json.dumps(steps) if steps else None, "gap_pace_s_km": gap,
                   "steady_blocks": json.dumps(blocks) if blocks else None,
                   "grade_bins": json.dumps(bins) if bins else None}


def _climbs(table, t, raw_d, hr, t_at, dist, alt) -> list[np.ndarray]:
    """Montées de la sortie avec leur trace (climb_routes), position et FC lues à chaque point du profil."""
    lat, lon = (table.column(c).to_numpy(zero_copy_only=False).astype(float) for c in ("lat", "lon"))
    ok = np.isfinite(lat) & np.isfinite(lon) & np.isfinite(raw_d)
    if ok.sum() < 2:
        return []
    along = np.maximum.accumulate(raw_d[ok])
    pulse = np.full(dist.size, np.nan)
    good = np.isfinite(hr) & np.isfinite(t)
    if good.sum() > 1:
        pulse = np.interp(t_at, t[good], hr[good])
        k = np.clip(np.searchsorted(t[good], t_at), 1, good.sum() - 1)
        pulse[t[good][k] - t[good][k - 1] > hr_clean.MAX_GAP_S] = np.nan      # FC écartée ou absente
    return climb_routes.of_activity(t_at, dist, clean_altitude(t_at, alt), np.interp(dist, along, lat[ok]),
                                    np.interp(dist, along, lon[ok]), pulse)


def lthr_estimate(conn, today: date, days=365) -> dict:
    """Estimation de la LTHR : meilleure FC moyenne tenue une heure sur la période (un effort
    d'une heure à fond se court au seuil), et à titre indicatif la meilleure sur 30 min.
    N'est jamais appliquée automatiquement : la valeur de référence reste LTHR dans .env."""
    since = (today - timedelta(days=days)).isoformat()

    def best(column):
        row = conn.execute(
            f"SELECT m.{column}, a.start_time_local, a.id FROM activity_metrics m"
            " JOIN activities a ON a.id = m.activity_id"
            f" WHERE a.start_time_local >= ? AND m.{column} IS NOT NULL"
            f" ORDER BY m.{column} DESC LIMIT 1", (since,)).fetchone()
        return {"hr": round(row[0]), "date": row[1][:10], "activity_id": row[2]} if row else None

    max_hr = conn.execute(
        "SELECT MAX(m.max_hr) FROM activity_metrics m JOIN activities a ON a.id = m.activity_id"
        " WHERE a.start_time_local >= ?", (since,)).fetchone()[0]
    return {"days": days, "best_60min": best("hr_best_60min"), "best_30min": best("hr_best_30min"),
            "max_hr": round(max_hr) if max_hr else None}
