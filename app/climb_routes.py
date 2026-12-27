"""
Montées récurrentes : la même montée retrouvée dans des sorties différentes (fonctions pures).

Les parcours similaires (routes.py) demandent la même trace du début à la fin. Ici, seule la montée
compte : le reste de la boucle, le point de départ ou la suite au-delà du sommet peuvent changer.

- Montées d'une sortie : au moins MIN_GAIN_M de D+, sans redescendre de plus de 20 m (bests.climbs).
  Le bas et le haut sont rognés de TRIM_M mètres d'altitude : sur un replat, le vrai départ et le vrai
  sommet sont flous.
- Référence : de la plus petite montée à la plus grande, chacune rejoint la référence qu'elle couvre
  si celle-ci fait au moins SAME_SHARE de son D+ ; sinon elle ouvre la sienne.
- Passage : la montée passe au bas puis au haut de la référence (à END_GAP_M près) en suivant le même
  chemin (PATH_GAP_M en moyenne, longueur à 15 % près). Un autre chemin vers le même sommet est une
  autre montée. Temps écoulé entre les deux points, arrêts compris ; VAM sur le D+ de la référence,
  le même pour tous les passages.
- Une montée contenue dans une plus longue courue presque aussi souvent n'est pas montrée deux fois.
"""
import numpy as np

from .bests import climbs as find_climbs
from .elevation import EARTH_RADIUS_M

MIN_GAIN_M = 100.0
TRIM_M = 10.0
SAME_SHARE = 0.6
END_GAP_M = 40.0
PATH_GAP_M = 25.0
LENGTH_TOLERANCE = 0.15
REF_POINTS = 60
MIN_PASSES = 3
CONTAINED_SHARE = 0.6
NAME_GAP_M = 150.0
LAT, LON, T, ALT, HR = range(5)


def of_activity(t_at, dist, alt, lat, lon, hr) -> list[np.ndarray]:
    """Montées d'une sortie, sur le profil d'altitude à pas régulier : points (lat, lon, temps,
    altitude, FC) du bas au haut."""
    out = []
    cols = np.column_stack([lat, lon, t_at, alt, hr]).astype(float)
    for c in find_climbs(t_at, alt, min_gain=MIN_GAIN_M):
        a = int(np.searchsorted(t_at, c["start_s"], side="left"))
        b = int(np.searchsorted(t_at, c["start_s"] + c["duration_s"], side="left"))
        part = cols[a:b + 1]
        if part.shape[0] > 5 and np.isfinite(part[:, :4]).all():
            out.append(part)
    return out


def trimmed(points) -> np.ndarray:
    alt = points[:, ALT]
    lo, hi = alt[0] + TRIM_M, alt[-1] - TRIM_M
    a = int(np.flatnonzero(alt <= lo)[-1])
    after = np.flatnonzero(alt[a:] >= hi)
    return points[a:a + int(after[0]) + 1] if after.size else points[a:]


def _xy(points, lat0) -> np.ndarray:
    k = np.radians(1) * EARTH_RADIUS_M
    return np.column_stack([points[:, LON] * k * np.cos(np.radians(lat0)), points[:, LAT] * k])


def _length(xy) -> float:
    return float(np.hypot(*np.diff(xy, axis=0).T).sum())


class Reference:
    """Montée de référence : son tracé en mètres, son D+ et sa longueur."""

    def __init__(self, climb: dict):
        pts = trimmed(climb["points"])
        self.activity_id, self.start_s = climb["activity_id"], climb["start_s"]
        self.lat0 = float(pts[0, LAT])
        xy = _xy(pts, self.lat0)
        self.length = _length(xy)
        self.gain = float(pts[-1, ALT] - pts[0, ALT])
        self.ends = [float(x) for x in (pts[0, LAT], pts[0, LON], pts[-1, LAT], pts[-1, LON])]
        self.xy = xy[np.linspace(0, len(xy) - 1, min(REF_POINTS, len(xy))).round().astype(int)]

    @property
    def id(self) -> str:
        return f"{self.activity_id}-{round(self.start_s)}"

    def passage(self, points) -> dict | None:
        """Passage de cette montée dans une autre : départ, durée, FC moyenne ; None si le chemin
        diffère."""
        margin = 0.002                                # environ 200 m : écarte d'emblée le reste du monde
        for lat, lon in (self.ends[:2], self.ends[2:]):
            if not (points[:, LAT].min() - margin <= lat <= points[:, LAT].max() + margin
                    and points[:, LON].min() - margin <= lon <= points[:, LON].max() + margin):
                return None
        xy = _xy(points, self.lat0)
        near0, near1 = np.hypot(*(xy - self.xy[0]).T), np.hypot(*(xy - self.xy[-1]).T)
        a, b = int(near0.argmin()), int(near1.argmin())
        if near0[a] > END_GAP_M or near1[b] > END_GAP_M or b <= a:
            return None
        path = xy[a:b + 1]
        if abs(_length(path) - self.length) > LENGTH_TOLERANCE * self.length:
            return None
        gap = np.hypot(*(self.xy[:, None, :] - path[None, :, :]).transpose(2, 0, 1)).min(axis=1)
        if gap.mean() > PATH_GAP_M:
            return None
        duration = float(points[b, T] - points[a, T])
        if duration <= 0:
            return None
        hr, dt = points[a:b + 1, HR], np.gradient(points[a:b + 1, T])
        ok = np.isfinite(hr)
        known = dt[ok].sum() >= 0.8 * dt.sum()
        return {"start_s": float(points[a, T]), "duration_s": duration,
                "avg_hr": float(np.average(hr[ok], weights=dt[ok])) if known else None}


def recurring(climbs) -> list[tuple[Reference, list[dict]]]:
    """climbs : dicts (activity_id, start_s, points). Montées faites au moins MIN_PASSES fois, avec
    tous leurs passages ; les plus fréquentes d'abord."""
    refs: list[Reference] = []
    rows = sorted(climbs, key=lambda c: (c["points"][-1, ALT] - c["points"][0, ALT], c["activity_id"]))
    for c in rows:
        gain = c["points"][-1, ALT] - c["points"][0, ALT] - 2 * TRIM_M
        if not any(r.gain >= SAME_SHARE * gain and r.passage(c["points"]) for r in refs):
            refs.append(Reference(c))
    found = []
    for r in refs:
        passes = [{"activity_id": c["activity_id"], **p} for c in rows if (p := r.passage(c["points"]))]
        if len(passes) >= MIN_PASSES:
            found.append((r, passes))
    by_key = {(c["activity_id"], c["start_s"]): c for c in rows}
    kept = []
    for r, passes in found:
        longer = (len(q) for s, q in found if s.gain > r.gain
                  and r.passage(by_key[(s.activity_id, s.start_s)]["points"]))
        if not any(n >= CONTAINED_SHARE * len(passes) for n in longer):
            kept.append((r, passes))
    return sorted(kept, key=lambda x: (-len(x[1]), -x[0].gain))


def _gap_m(lat0, lon0, lat1, lon1) -> float:
    k = np.radians(1) * EARTH_RADIUS_M
    return float(np.hypot((lat1 - lat0) * k, (lon1 - lon0) * k * np.cos(np.radians(lat0))))


def name_of(climb: dict, names: list[dict]) -> str | None:
    """Nom donné par le coureur à cette montée : même bas et même haut, à NAME_GAP_M près."""
    best, best_gap = None, NAME_GAP_M
    for n in names:
        gap = max(_gap_m(climb["lat0"], climb["lon0"], n["lat0"], n["lon0"]),
                  _gap_m(climb["lat1"], climb["lon1"], n["lat1"], n["lon1"]))
        if gap <= best_gap:
            best, best_gap = n["name"], gap
    return best


def summary(climbs: list[dict], passes: list[dict], names: list[dict]) -> list[dict]:
    """Montées récurrentes pour les pages. passes : climb_id, activity_id, date, name, duration_s,
    avg_hr ; record, dernier passage, et tendance (trend)."""
    out = []
    for c in climbs:
        rows = sorted((p for p in passes if p["climb_id"] == c["id"]),
                      key=lambda p: (p["date"], p["start_s"]))
        if len(rows) < MIN_PASSES:
            continue
        ranked = sorted(rows, key=lambda p: p["duration_s"])
        points = [{**p, "rank": ranked.index(p) + 1, "vam": round(c["gain_m"] / p["duration_s"] * 3600),
                   "duration_s": round(p["duration_s"]),
                   "avg_hr": round(p["avg_hr"]) if p["avg_hr"] else None} for p in rows]
        out.append({**c, "name": name_of(c, names), "passes": points,
                    "slope_pct": round(c["gain_m"] / c["distance_m"] * 100) if c["distance_m"] else None,
                    "best": min(points, key=lambda p: p["rank"]), "last": points[-1],
                    "median_s": round(float(np.median([p["duration_s"] for p in rows]))),
                    "trend": trend(rows)})
    return sorted(out, key=lambda c: (-len(c["passes"]), -c["gain_m"]))


TREND_PASSES = 12
TREND_MIN = 5


def trend(rows: list[dict]) -> dict | None:
    """Temps médian des dernières sorties face aux précédentes (12 au plus, 5 au moins de chaque côté),
    en %, et l'écart de FC moyenne : aller plus vite avec un cœur plus haut n'est pas le même progrès.
    Une séance de répétitions ne compte qu'une fois, par son meilleur passage."""
    best: dict = {}
    for p in rows:
        if p["activity_id"] not in best or p["duration_s"] < best[p["activity_id"]]["duration_s"]:
            best[p["activity_id"]] = p
    rows = list(best.values())
    n = min(TREND_PASSES, len(rows) // 2)
    if n < TREND_MIN:
        return None
    now, before = rows[-n:], rows[-2 * n:-n]

    def middle(part, key):
        values = [p[key] for p in part if p[key]]
        return float(np.median(values)) if len(values) >= TREND_MIN else None
    a, b = middle(before, "duration_s"), middle(now, "duration_s")
    h0, h1 = middle(before, "avg_hr"), middle(now, "avg_hr")
    return {"n": n, "pct": round((b / a - 1) * 100, 1),
            "hr_bpm": round(h1 - h0) if h0 and h1 else None}
