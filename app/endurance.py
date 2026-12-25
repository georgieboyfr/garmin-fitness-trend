"""
Tenue dans la durée (fonctions pures) : de combien la vitesse et l'efficacité baissent après 2 h.

Chaque sortie d'au moins 2 h 30 en mouvement est découpée en demi-heures : distance équivalente sur le
plat (VAP, le relief est donc pris en compte) et FC moyenne. Le début (de 30 min à 2 h) sert de repère ;
la première demi-heure, d'échauffement, est ignorée. Baisse de vitesse : ce que tu perds en allant
moins vite ; baisse d'efficacité (vitesse / FC) : ce que tu perds à effort cardiaque égal.
"""

from statistics import median

import numpy as np

from .metrics import MAX_SEGMENT_S, MOVING_SPEED_MPS

BIN_S = 1800
MIN_MOVING_S = 9000  # 2 h 30 : au moins une demi-heure pleine après 2 h
START_S = 7200
MIN_BIN_S = 1500  # demi-heure comptée à partir de 25 min
MIN_RUNS = 3


def half_hours(t, eq_distance, hr) -> list[list] | None:
    """[mètres équivalents plat, FC moyenne ou None, secondes] par demi-heure en mouvement ; None pour
    une sortie de moins de 2 h 30."""
    t, d = np.asarray(t, dtype=float), np.asarray(eq_distance, dtype=float)
    hr = np.asarray(hr, dtype=float)
    if t.size < 2:
        return None
    dt, dd = np.diff(t), np.diff(np.maximum.accumulate(d))
    with np.errstate(divide="ignore", invalid="ignore"):
        moving = (dt > 0) & (dt <= MAX_SEGMENT_S) & (dd / dt >= MOVING_SPEED_MPS)
    dt, dd, h = dt[moving], dd[moving], ((hr[1:] + hr[:-1]) / 2)[moving]
    if dt.sum() < MIN_MOVING_S:
        return None
    index = ((np.cumsum(dt) - dt / 2) // BIN_S).astype(int)
    out = []
    for k in range(index.max() + 1):
        sel = index == k
        ok = sel & np.isfinite(h) & (h > 0)
        seconds = float(dt[sel].sum())
        bpm = float((h[ok] * dt[ok]).sum() / dt[ok].sum()) if dt[ok].sum() > seconds / 2 else None
        out.append([round(float(dd[sel].sum())), round(bpm, 1) if bpm else None, round(seconds)])
    return out


def drop(bins: list[list]) -> dict | None:
    """Baisse après 2 h face au début (%) : speed_pct, et eff_pct si la FC est connue."""
    full = [(k * BIN_S, *b) for k, b in enumerate(bins) if b[2] >= MIN_BIN_S]
    early = [b for b in full if BIN_S <= b[0] < START_S]
    late = [b for b in full if b[0] >= START_S]
    if len(early) < 2 or not late:
        return None

    def speed(rows):
        return sum(r[1] for r in rows) / sum(r[3] for r in rows)

    def efficiency(rows):
        rows = [r for r in rows if r[2]]
        return (sum(r[1] for r in rows) / sum(r[2] * r[3] for r in rows)) if rows else None

    e0, e1 = efficiency(early), efficiency(late)
    return {
        "speed_pct": round((1 - speed(late) / speed(early)) * 100, 1),
        "eff_pct": round((1 - e1 / e0) * 100, 1) if e0 and e1 else None,
        "hours": round(sum(b[2] for b in bins) / 3600, 1),
    }


def by_year(runs: list[dict]) -> dict:
    """runs : {id, date, name, bins}. Baisse de chaque sortie longue et médiane de chaque année (à partir
    de 3 sorties)."""
    points = [
        {"id": r["id"], "date": r["date"], "name": r["name"], **d} for r in runs if (d := drop(r["bins"]))
    ]
    years = []
    for y in sorted({p["date"][:4] for p in points}):
        rows = [p for p in points if p["date"][:4] == y]
        eff = [p["eff_pct"] for p in rows if p["eff_pct"] is not None]
        if len(rows) >= MIN_RUNS:
            years.append(
                {
                    "year": int(y),
                    "n": len(rows),
                    "speed_pct": round(median(p["speed_pct"] for p in rows), 1),
                    "eff_pct": round(median(eff), 1) if len(eff) >= MIN_RUNS else None,
                }
            )
    return {"points": points, "years": years}
