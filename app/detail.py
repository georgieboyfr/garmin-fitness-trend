"""
Fiche d'une sortie : résumé, tracé, profils (altitude, allure, FC) le long de la distance,
temps par kilomètre, meilleurs efforts et comparaison avec les autres passages du parcours.
"""
import json
from datetime import timedelta
from functools import lru_cache
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

from . import flyover, grade, hr_speed, intervals, metrics_job, summits
from .bests import CLIMB_GAINS_M, DISTANCES_M, DURATIONS_S, clean_distance
from .elevation import median_filter, resample, series_distance
from .elevation_job import dem_profile_path
from .metrics import _seconds
from .series import read_series, series_path
from .sports import MOUNTAIN_TYPES
from .stats import (
    DISTANCE_LABELS,
    DURATION_LABELS,
    decoupling_applies,
    decoupling_gap_applies,
    ef_reference,
    pace_s_per_km,
    route_comparison,
)

PROFILE_POINTS = 800        # points des profils et du tracé envoyés à la page
PACE_WINDOW_M = 200.0       # allure lissée sur 200 m


def retained_altitude(config, activity_id, table, source):
    """(distance, altitude) retenue pour le D+ : baromètre, ou profil MNT en cache."""
    if source == "barometer":
        alt = table.column("altitude_m").to_numpy(zero_copy_only=False).astype(float)
        return resample(series_distance(table), alt, 10.0)
    path = dem_profile_path(config, activity_id)
    if path.exists():
        prof = pq.read_table(path)
        return prof["distance_m"].to_numpy(), prof["altitude_m"].to_numpy().astype(float)
    return np.zeros(0), np.zeros(0)


def _round(values, digits):
    return [None if v is None or not np.isfinite(v) else round(float(v), digits) for v in values]


def session_intervals(fit_path, terrain, t, distance, hr) -> dict | None:
    """Intervalles de la séance : tours de la montre s'ils la décrivent, sinon détection sur
    l'allure (route seulement)."""
    rows = intervals.from_laps(intervals.read_laps(fit_path)) if fit_path and fit_path.exists() else None
    origin = "laps"
    if rows is None and terrain == "road":
        rows, origin = intervals.detect(t, distance, hr), "detected"
    if not rows:
        return None
    for r in rows:
        r["pace_s_km"] = r["duration_s"] / r["distance_m"] * 1000 if r["distance_m"] > 20 else None
    return {"origin": origin, "rows": rows, "summary": intervals.summary(rows)}


def profiles(config, activity_id, source, fit_path=None, terrain=None, hr_kept=False) -> dict:
    table = read_series(config.series_dir, activity_id,
                        ["timestamp", "distance_m", "lat", "lon", "altitude_m", "heart_rate", "cadence_rpm"])
    t = _seconds(table.column("timestamp").to_numpy(zero_copy_only=False))
    raw_d = series_distance(table)
    lat = table.column("lat").to_numpy(zero_copy_only=False).astype(float)
    lon = table.column("lon").to_numpy(zero_copy_only=False).astype(float)
    raw_hr = table.column("heart_rate").to_numpy(zero_copy_only=False).astype(float)
    hr = metrics_job.cleaned_hr(table, hr_kept)["hr"]
    tc, dc = clean_distance(t, raw_d)
    if dc.size < 2 or dc[-1] - dc[0] < 50:
        return {"km": [], "track": [], "splits": []}
    total = dc[-1] - dc[0]
    step = max(10.0, total / PROFILE_POINTS)
    grid = np.arange(dc[0], dc[-1] + 1e-9, step)
    keep = np.concatenate([[True], np.diff(dc) > 0])          # distance strictement croissante
    d_k, t_k = dc[keep], tc[keep]
    t_at = np.interp(grid, d_k, t_k)

    ok_hr = np.isfinite(hr) & (hr > 0) & np.isfinite(raw_d)
    hr_at = np.interp(grid, raw_d[ok_hr], hr[ok_hr]) if ok_hr.sum() > 1 else np.full(grid.size, np.nan)
    dropped = np.isfinite(raw_hr) & (raw_hr > 0) & np.isfinite(raw_d) & ~np.isfinite(hr)
    if dropped.any() and ok_hr.any():             # FC écartée : un trou dans la courbe, pas une droite
        k = np.clip(np.searchsorted(np.maximum.accumulate(np.nan_to_num(raw_d)), grid), 0, raw_d.size - 1)
        hr_at[dropped[k]] = np.nan

    half = PACE_WINDOW_M / 2
    t_hi = np.interp(np.minimum(grid + half, d_k[-1]), d_k, t_k)
    t_lo = np.interp(np.maximum(grid - half, d_k[0]), d_k, t_k)
    span = np.minimum(grid + half, d_k[-1]) - np.maximum(grid - half, d_k[0])
    with np.errstate(divide="ignore", invalid="ignore"):
        pace = np.where(span > 0, (t_hi - t_lo) / span * 1000, np.nan)
    pace = np.where((pace >= 120) & (pace <= 1200), pace, np.nan)   # 2'00" à 20'00" /km

    alt_d, alt = retained_altitude(config, activity_id, table, source)
    alt_at = (np.interp(grid, alt_d, median_filter(alt, 3), left=np.nan, right=np.nan)
              if alt.size > 1 else np.full(grid.size, np.nan))

    ok_pos = np.isfinite(lat) & np.isfinite(lon) & np.isfinite(raw_d)
    track = []
    if ok_pos.sum() > 1:
        rd, rl, ro = raw_d[ok_pos], lat[ok_pos], lon[ok_pos]
        order = np.argsort(rd, kind="stable")
        track = np.column_stack([np.interp(grid, rd[order], rl[order]),
                                 np.interp(grid, rd[order], ro[order])]).round(6).tolist()

    # distance équivalente sur le plat (VAP par kilomètre, sorties trail)
    eq = None
    finite_alt = np.isfinite(alt_at)
    if terrain == "trail" and finite_alt.sum() > 1:
        eq = grade.equivalent_distance(grid, np.interp(grid, grid[finite_alt], alt_at[finite_alt]))

    # temps par kilomètre (dernier kilomètre partiel inclus)
    splits = []
    bounds = list(np.arange(dc[0], dc[-1], 1000.0)) + [dc[-1]]
    for k, (a, b) in enumerate(zip(bounds, bounds[1:], strict=False), 1):
        if b - a < 100:
            continue
        ta, tb = np.interp([a, b], d_k, t_k)
        sel = (grid >= a) & (grid <= b)
        h = hr_at[sel]
        seg_alt = alt_at[sel]
        seg_alt = seg_alt[np.isfinite(seg_alt)]
        diffs = np.diff(seg_alt)
        eq_m = float(np.interp(b, grid, eq) - np.interp(a, grid, eq)) if eq is not None else 0.0
        splits.append({
            "gap_pace_s_km": round((tb - ta) / eq_m * 1000) if eq_m > 50 else None,
            "km": k, "distance_m": round(b - a), "time_s": round(tb - ta),
            "pace_s_km": round((tb - ta) / (b - a) * 1000),
            "avg_hr": round(float(np.nanmean(h))) if np.isfinite(h).any() else None,
            "gain_m": round(float(diffs[diffs > 0].sum())) if diffs.size else None,
            "loss_m": round(float(-diffs[diffs < 0].sum())) if diffs.size else None,
        })
    return {
        "intervals": session_intervals(fit_path, terrain, t, raw_d, hr),
        "km": _round((grid - grid[0]) / 1000, 3),
        "time_s": _round(t_at - t_at[0], 0),
        "altitude": _round(alt_at, 1), "hr": _round(hr_at, 0), "pace": _round(pace, 0),
        "track": track, "splits": splits,
    }


def effort_ranks(efforts, activity_id, kind, key, terrain, year, higher_is_better=False) -> dict | None:
    """Rang d'un meilleur effort de la sortie parmi ceux de même nature : dans l'année et sur toute
    la période (même terrain, sauf pour la VAM, route et trail confondus)."""
    pool = [e for e in efforts if e["kind"] == kind and e["key"] == key
            and (kind == "climb" or e["terrain"] == terrain)]
    mine = next((e for e in pool if e["id"] == activity_id), None)
    if mine is None:
        return None

    def rank(rows):
        def beats(e):
            return e["value"] > mine["value"] if higher_is_better else e["value"] < mine["value"]

        better = sum(1 for e in rows if beats(e))
        return {"rank": better + 1, "of": len(rows)}

    return {"year": year, "in_year": rank([e for e in pool if e["year"] == year]), "all_time": rank(pool)}


def form_of_day(conn, a) -> dict:
    """Forme du jour (hr_speed.py) : FC de la sortie face à celle attendue à sa vitesse ajustée,
    d'après les portions stables des 90 jours précédents. reason explique une absence."""
    row = conn.execute("SELECT steady_blocks FROM activity_metrics WHERE activity_id=?",
                       (a["id"],)).fetchone()
    if not a.get("avg_hr"):
        return {"result": None, "reason": "sortie sans FC"}
    if a.get("terrain") == "indoor":
        return {"result": None, "reason": "tapis : la vitesse mesurée par la montre n'est pas assez fiable"}
    blocks = json.loads(row[0]) if row and row[0] else []
    since = (a["start"] - timedelta(days=hr_speed.HISTORY_DAYS)).isoformat()
    history = []
    for (text,) in conn.execute(
            "SELECT m.steady_blocks FROM activity_metrics m JOIN activities x ON x.id = m.activity_id"
            " WHERE x.start_time_local >= ? AND x.start_time_local < ? AND m.steady_blocks IS NOT NULL"
            " AND m.terrain != 'indoor' AND x.deleted_in_garmin = 0",
            (since, a["start"].isoformat())):
        history.extend(json.loads(text))
    model = hr_speed.fit(history)
    if model is None:
        return {"result": None, "reason": "pas assez de minutes stables dans les 90 jours précédents"}
    result = hr_speed.assess(model, blocks)
    if result is None:
        return {"result": None, "reason": "trop peu de minutes à allure stable dans cette sortie"}
    return {"result": result, "reason": None}


def hr_quality(a, kept: bool) -> dict | None:
    """FC écartée avant les calculs (hr_clean) : secondes calées sur la cadence, secondes de pics ; ou
    FC d'origine gardée par le coureur. None si rien n'est à dire."""
    lock, spike = a.get("hr_lock_s") or 0, a.get("hr_spike_s") or 0
    if not (kept or lock or spike):
        return None
    return {"kept": kept, "lock_s": lock, "spike_s": spike, "unreliable": bool(a.get("hr_unreliable"))}


@lru_cache(maxsize=128)
def _intervals_of(trace: str, mtime: float, fit_path: str, terrain: str, kept: bool):
    table = pq.read_table(trace, columns=["timestamp", "distance_m", "lat", "lon", "heart_rate",
                                          "cadence_rpm"])
    t = _seconds(table.column("timestamp").to_numpy(zero_copy_only=False))
    return session_intervals(Path(fit_path), terrain, t, series_distance(table),
                             metrics_job.cleaned_hr(table, kept)["hr"])


def intervals_of(config, a, kept: bool = False) -> dict | None:
    """Intervalles d'une sortie (session_intervals), gardés en mémoire ; None sans trace lue."""
    if a.get("id") is None or not (path := series_path(config.series_dir, a["id"])).exists():
        return None
    return _intervals_of(str(path), path.stat().st_mtime, str(config.fit_dir / f"{a['id']}.fit"),
                         a.get("terrain"), kept)


def activity_detail(config, conn, activity_id: int, acts, efforts=None) -> dict | None:
    """acts : toutes les sorties de course (queries.running_activities), pour le parcours."""
    a = next((x for x in acts if x["id"] == activity_id), None)
    if a is None:
        return None
    m = conn.execute("SELECT * FROM activity_metrics WHERE activity_id=?", (activity_id,)).fetchone()
    e = conn.execute("SELECT * FROM activity_elevation WHERE activity_id=?", (activity_id,)).fetchone()
    s = conn.execute("SELECT * FROM activity_series WHERE activity_id=?", (activity_id,)).fetchone()
    model = conn.execute(
        "SELECT d.model FROM activities x JOIN devices d ON d.garmin_product = x.garmin_product WHERE x.id=?",
        (activity_id,)).fetchone()
    bests = conn.execute("SELECT kind, key, value, extra FROM activity_bests WHERE activity_id=?",
                         (activity_id,)).fetchall()

    kept = metrics_job.original_hr_kept(conn, activity_id)
    cmp = route_comparison(acts).get(activity_id)
    passages = []
    if a.get("route_id") is not None:
        for x in acts:
            if x.get("route_id") == a["route_id"] and x["moving_duration_s"]:
                passages.append({"id": x["id"], "date": x["start"].date().isoformat(), "name": x["name"],
                                 "moving_s": x["moving_duration_s"], "avg_hr": x["avg_hr"],
                                 "pace_s_km": pace_s_per_km(x["moving_duration_s"], x["distance_km"])})

    zones = [m[f"zone{i}_s"] or 0 for i in range(1, 6)] if m else [0] * 5
    best = {(b["kind"], b["key"]): b["value"] for b in bests}
    year = a["start"].year

    def ranks(kind, key, higher=False):
        return effort_ranks(efforts or [], activity_id, kind, key, a.get("terrain"), year, higher)
    climb_gain = next((b["extra"] for b in bests if b["kind"] == "climb" and b["key"] == 0), None)
    return {
        "id": activity_id, "name": a["name"], "description": a["description"],
        "start": a["start"].isoformat(timespec="minutes"), "terrain": a.get("terrain"), "source": a["source"],
        "device": model[0] if model else None,
        "distance_km": round(a["distance_km"], 2), "gain_m": round(a["gain_m"]),
        "loss_m": round(e["loss_m"]) if e and e["loss_m"] is not None else None,
        "elevation_source": e["source"] if e else None,
        "moving_s": a["moving_duration_s"], "elapsed_s": a.get("elapsed_s"),
        "pace_s_km": pace_s_per_km(a["moving_duration_s"], a["distance_km"]),
        "gap_pace_s_km": m["gap_pace_s_km"] if m and a.get("terrain") == "trail" else None,
        "form_of_day": form_of_day(conn, a),
        "avg_hr": round(a["avg_hr"]) if a["avg_hr"] else None,
        "max_hr": round(a["max_hr"]) if a["max_hr"] else None,
        "hrss": round(a["hrss"]) if a.get("hrss") is not None else None,
        "ef": round(m["ef"], 2) if m and m["ef"] else None,
        "ef_ref": ef_reference(acts, a),
        "decoupling_pct": round(a["decoupling_pct"], 1) if decoupling_applies(a) else None,
        "decoupling_gap_pct": round(a["decoupling_gap_pct"], 1) if decoupling_gap_applies(a) else None,
        "hr_quality": hr_quality(a, kept),
        "hrss_per_h": round(a["hrss"] / (a["moving_duration_s"] / 3600))
        if a.get("hrss") is not None and a["moving_duration_s"] else None,
        "zones_s": zones,
        "bests": {
            "distance": [{"label": DISTANCE_LABELS[k], "time_s": best[("distance", k)],
                          "ranks": ranks("distance", k)}
                         for k in DISTANCES_M if ("distance", k) in best],
            "duration": [{"label": DURATION_LABELS[k], "pace_s_km": k / (best[("duration", k)] / 1000)}
                         for k in DURATIONS_S if ("duration", k) in best],
            "climb": {"vam": round(best[("climb", 0)]), "gain": round(climb_gain or 0),
                      "ranks": ranks("climb", 0, higher=True)}
            if ("climb", 0) in best else None,
            "climb_steps": [{"gain": k, "vam": round(best[("climb", k)]),
                             "time_s": k / best[("climb", k)] * 3600, "ranks": ranks("climb", k, higher=True)}
                            for k in CLIMB_GAINS_M if ("climb", k) in best],
        },
        "route": cmp, "passages": passages,
        "profiles": profiles(config, activity_id, e["source"] if e else None,
                             config.fit_dir / f"{activity_id}.fit" if a["source"] == "garmin" else None,
                             a.get("terrain"), kept)
        if s and s["status"] == "ok" else {"km": [], "track": [], "splits": []},
    }


def flyover_data(config, conn, activity_id: int) -> dict | None:
    """Trace du survol 3D (voir flyover.py), None sans série ou sans GPS."""
    s = conn.execute("SELECT status FROM activity_series WHERE activity_id=?", (activity_id,)).fetchone()
    if not s or s["status"] != "ok":
        return None
    e = conn.execute("SELECT source, gain_m FROM activity_elevation WHERE activity_id=?",
                     (activity_id,)).fetchone()
    table = read_series(config.series_dir, activity_id,
                        ["timestamp", "distance_m", "lat", "lon", "altitude_m", "heart_rate"])
    alt_d, alt = retained_altitude(config, activity_id, table, e["source"] if e else None)
    col = lambda name: table.column(name).to_numpy(zero_copy_only=False).astype(float)  # noqa: E731
    data = flyover.flyover(_seconds(table.column("timestamp").to_numpy(zero_copy_only=False)),
                           col("lat"), col("lon"), series_distance(table), col("heart_rate"), alt_d, alt)
    if data:
        data["summits"] = summits.of_track(data["lat"], data["lon"], data["alt"], data["step_m"],
                                           summits.places_for(conn, data["lat"], data["lon"]),
                                           summits.climb_tops(conn))
        alt = [np.nan if v is None else v for v in data["alt"]]
        gain = flyover.running_gain(alt, round((e and e["gain_m"]) or 0))       # même arrondi que la fiche
        data["gain"] = None if gain is None else np.round(gain, 1).tolist()
        # trail ou randonnée : couleur selon la pente ; route : selon l'allure
        a = conn.execute("SELECT a.activity_type, m.terrain FROM activities a LEFT JOIN activity_metrics m"
                         " ON m.activity_id = a.id WHERE a.id=?", (activity_id,)).fetchone()
        mountain = a and (a["terrain"] == "trail" or a["activity_type"] in MOUNTAIN_TYPES)
        data["metric"] = "grade" if mountain else "pace"
    return data
