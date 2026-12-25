"""
Foulée (fonctions pures) : cadence en pas par minute, selon la vitesse, la pente et la fatigue.

La cadence monte naturellement avec la vitesse : on ne compare que des vitesses égales. Il n'existe pas de
cadence idéale valable pour tous ; seule l'évolution du coureur face à lui-même est montrée.
"""

from statistics import median

import numpy as np

BLOCK_S = 30
SPEED_STEP = 0.25  # m/s
FLAT_PCT, SLOPE_PCT = 2.0, 4.0
MIN_SPM = 130  # en dessous : marche
MAX_SPM = 240
MIN_SECONDS = 1200  # une moyenne demande au moins 20 min
LONG_RUN_S = 5400  # fatigue : sorties d'au moins 1 h 30
MIN_RUNS = 5


def summary(t, distance, grade_pct, cadence) -> list[list] | None:
    """[pente (flat, up, down), vitesse (m/s, par 0,25), moitié (0 ou 1), secondes, pas par minute]."""
    t, d = np.asarray(t, dtype=float), np.asarray(distance, dtype=float)
    g, c = np.asarray(grade_pct, dtype=float), np.asarray(cadence, dtype=float)
    has = np.isfinite(c) & (c > 0)
    if has.sum() < 60 or t.size < 2 or t[-1] - t[0] < 600:
        return None
    # une montre compte les pas d'une jambe ; certains fichiers donnent déjà les deux
    factor = 1 if np.median(c[has]) > 120 else 2
    edges = np.arange(t[0], t[-1], BLOCK_S)
    at = np.interp(edges, t, np.maximum.accumulate(d))
    index = np.clip(np.searchsorted(edges, t, side="right") - 1, 0, edges.size - 1)
    half = (t[0] + t[-1]) / 2
    cells: dict[tuple, list[float]] = {}
    for k in range(edges.size - 1):
        sel = (index == k) & has
        if sel.sum() < 3:
            continue
        speed, spm = (at[k + 1] - at[k]) / BLOCK_S, float(c[sel].mean()) * factor
        slope = float(np.nanmean(g[sel])) if np.isfinite(g[sel]).any() else 0.0
        if not MIN_SPM <= spm <= MAX_SPM or speed < 1:
            continue
        kind = (
            "flat"
            if abs(slope) < FLAT_PCT
            else "up"
            if slope >= SLOPE_PCT
            else "down"
            if slope <= -SLOPE_PCT
            else None
        )
        if kind:
            key = (kind, round(speed / SPEED_STEP) * SPEED_STEP, int(edges[k] >= half))
            cells.setdefault(key, []).append(spm)
    out = [[*key, len(v) * BLOCK_S, round(sum(v) / len(v), 1)] for key, v in sorted(cells.items())]
    return out or None


def _mean(rows) -> float | None:
    seconds = sum(r[3] for r in rows)
    return round(sum(r[3] * r[4] for r in rows) / seconds, 1) if seconds >= MIN_SECONDS else None


def analysis(runs: list[dict], since: str) -> dict | None:
    """runs : {date, rows}. since : début des 12 derniers mois. Cadence à la vitesse habituelle par année,
    selon l'allure et la pente sur 12 mois, et entre les deux moitiés des sorties longues."""
    recent = [r for run in runs if run["date"] >= since for r in run["rows"]]
    flat = [r for r in recent if r[0] == "flat"]
    if sum(r[3] for r in flat) < MIN_SECONDS:
        return None
    speeds = {}
    for r in flat:
        speeds[r[1]] = speeds.get(r[1], 0) + r[3]
    usual = max(speeds, key=speeds.get)
    near = {usual - SPEED_STEP, usual, usual + SPEED_STEP}
    years = []
    for y in sorted({run["date"][:4] for run in runs}):
        rows = [
            r for run in runs if run["date"][:4] == y for r in run["rows"] if r[0] == "flat" and r[1] in near
        ]
        if spm := _mean(rows):
            years.append({"year": int(y), "spm": spm})
    by_pace = [
        {"pace_s_km": round(1000 / v), "spm": spm}
        for v in sorted(speeds)
        if (spm := _mean([r for r in flat if r[1] == v]))
    ]
    changes = []
    for run in runs:
        if run["date"] < since or sum(r[3] for r in run["rows"]) < LONG_RUN_S:
            continue
        first = {(r[0], r[1]): r for r in run["rows"] if r[2] == 0}
        pairs = [
            (min(first[k][3], r[3]), r[4] - first[k][4])
            for r in run["rows"]
            if r[2] == 1 and (k := (r[0], r[1])) in first
        ]
        if (weight := sum(w for w, _ in pairs)) >= MIN_SECONDS:
            changes.append(sum(w * x for w, x in pairs) / weight)
    return {
        "usual_pace_s_km": round(1000 / usual),
        "usual_spm": _mean([r for r in flat if r[1] in near]),
        "years": years,
        "by_pace": by_pace,
        "up": _mean([r for r in recent if r[0] == "up"]),
        "down": _mean([r for r in recent if r[0] == "down"]),
        "fatigue": {"n": len(changes), "spm": round(median(changes), 1)}
        if len(changes) >= MIN_RUNS
        else None,
    }
