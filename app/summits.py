"""
Sommets du survol 3D : où s'arrêter, et sous quel nom.

Sommets d'une sortie (fonctions pures) :
- points hauts de la trace : au moins PROMINENCE_M de montée avant et de descente après ;
- sommets et cols nommés d'OpenStreetMap, à NEAR_M au plus de la trace, même sans point haut marqué.
Nom d'un point haut, dans l'ordre : celui donné par le coureur à la montée qui y mène (page
Performance), le sommet ou le col le plus proche, puis un fort, un belvédère ou un refuge. Sans nom,
seul le point le plus haut du parcours est gardé, avec son altitude. Un lieu repassé garde son
étiquette, mais le survol ne s'y arrête qu'une fois.

Lieux nommés (planificateur, hors synchro et hors affichage) : demandés à l'API Overpass par carrés de
0,1° (environ 10 km), la même précision que la météo ; jamais la trace, la date ni l'heure. Un carré
n'est demandé qu'une fois par an, quel que soit le nombre de sorties qui le traversent. Sans réponse,
le survol marche quand même, avec les altitudes seules. SUMMITS=0 : rien n'est envoyé.
"""
import json
import logging
import math
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime, timedelta

import numpy as np

from .bests import turning_points
from .flyover import EARTH_RADIUS_M
from .sports import RUNNING_TYPES

log = logging.getLogger("summits")

VERSION = 1
OVERPASS_URL = "https://overpass-api.de/api/interpreter"
CELL_DEG = 0.1
CELLS_PER_REQUEST = 4
MAX_AGE = timedelta(days=365)
RETRY_AFTER = timedelta(hours=3)
PAUSE = timedelta(minutes=2)           # entre deux demandes : service gratuit et chargé

PROMINENCE_M = 40.0
NEAR_M = 60.0                          # sommet ou col traversé
NAME_NEAR_M = 150.0                    # nom d'un point haut
CLIMB_NAME_M = 200.0                   # haut d'une montée nommée, rogné de 10 m d'altitude
SAME_PLACE_M = 150.0
EDGE_M = 150.0                         # pas d'arrêt au départ ni à l'arrivée
MAX_STOPS = 8
OFFICIAL_ALT_GAP_M = 30.0              # altitude d'OSM gardée si elle confirme celle de la sortie
RANK = {"peak": 0, "pass": 0, "place": 1}


# ---------- lieux nommés ----------

def cells_of(lat, lon) -> list[tuple[int, int]]:
    """Carrés de 0,1° traversés par une trace, même entre deux points espacés."""
    lat, lon = np.asarray(lat, dtype=float), np.asarray(lon, dtype=float)
    ok = np.isfinite(lat) & np.isfinite(lon)
    lat, lon = lat[ok], lon[ok]
    if not lat.size:
        return []
    k = np.linspace(0, lat.size - 1, lat.size * 10)
    i = np.arange(lat.size)
    cells = np.floor(np.column_stack([np.interp(k, i, lat), np.interp(k, i, lon)]) / CELL_DEG + 1e-9)
    return sorted({(int(a), int(b)) for a, b in cells})


def overpass_query(cells) -> str:
    """Sommets, cols, et à défaut forts, belvédères et refuges nommés de ces carrés."""
    parts = []
    for a, b in cells:
        box = ",".join(f"{x * CELL_DEG:.1f}" for x in (a, b, a + 1, b + 1))
        parts += [f'node[natural~"^(peak|volcano|saddle)$"][name]({box});',
                  f"node[mountain_pass=yes][name]({box});",
                  f'nwr[historic~"^(fort|castle)$"][name]({box});',
                  f'nwr[tourism~"^(viewpoint|alpine_hut|wilderness_hut)$"][name]({box});']
    return f"[out:json][timeout:40];({''.join(parts)});out center tags 3000;"


def parse_places(data: dict) -> list[dict]:
    out = []
    for e in data.get("elements") or []:
        tags, at = e.get("tags") or {}, e.get("center") or e
        name = " ".join(str(tags.get("name:fr") or tags.get("name") or "").split())[:60]
        if not name or not all(isinstance(at.get(k), int | float) for k in ("lat", "lon")):
            continue
        kind = ("peak" if tags.get("natural") in ("peak", "volcano")
                else "pass" if tags.get("natural") == "saddle" or tags.get("mountain_pass") == "yes"
                else "place")
        try:
            ele = float(str(tags.get("ele", "")).replace(",", ".").removesuffix("m").strip())
        except ValueError:
            ele = None
        out.append({"kind": kind, "name": name, "lat": round(at["lat"], 6), "lon": round(at["lon"], 6),
                    "ele": ele if ele is not None and math.isfinite(ele) else None})
    return out


def _post(url: str, query: str, timeout: int = 60) -> dict:
    req = urllib.request.Request(
        url, data=urllib.parse.urlencode({"data": query}).encode(),
        headers={"User-Agent": "garmin-fitness-trend (github.com/georgieboyfr/garmin-fitness-trend)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def _key(cell) -> str:
    return f"{cell[0]},{cell[1]}"


def missing_cells(conn, now: datetime) -> list[tuple[int, int]]:
    """Carrés des sorties en extérieur encore inconnus ou trop anciens, les sorties récentes d'abord."""
    since = (now - MAX_AGE).replace(microsecond=0).isoformat()
    known = {r[0] for r in conn.execute(
        "SELECT cell FROM summit_cells WHERE version=? AND fetched_at > ?", (VERSION, since))}
    types = tuple(RUNNING_TYPES)
    out: dict[tuple[int, int], None] = {}
    for r in conn.execute(
            "SELECT t.signature FROM activities a JOIN activity_tracks t ON t.activity_id = a.id"
            f" WHERE a.deleted_in_garmin = 0 AND a.activity_type IN ({','.join('?' * len(types))})"
            " AND length(t.signature) >= 16 ORDER BY a.start_time_utc DESC", types):
        pts = np.frombuffer(r[0], dtype=np.float64).reshape(-1, 2)
        for cell in cells_of(pts[:, 0], pts[:, 1]):
            if _key(cell) not in known:
                out.setdefault(cell)
    return list(out)


class SummitJob:
    """Complète les lieux nommés, quelques carrés à la fois ; attend quand le service refuse."""

    def __init__(self, config, post=_post):
        self.config, self.post = config, post
        self._not_before = None
        self._seen = None              # nombre de sorties à la dernière recherche sans rien à faire

    def run(self, conn, now: datetime | None = None) -> int:
        now = now or datetime.now(UTC)
        if not self.config.summits or (self._not_before and now < self._not_before):
            return 0
        state = (now.date(),
                 *conn.execute("SELECT COUNT(*), MAX(activity_id) FROM activity_tracks").fetchone())
        if state == self._seen:
            return 0
        cells = missing_cells(conn, now)[:CELLS_PER_REQUEST]
        if not cells:
            self._seen = state
            return 0
        self._not_before = now + PAUSE
        try:
            data = self.post(OVERPASS_URL, overpass_query(cells))
            if data.get("remark"):     # réponse tronquée : délai ou mémoire dépassés côté serveur
                raise ValueError(data["remark"])
            places = parse_places(data)
        except (OSError, ValueError, AttributeError) as e:
            log.warning("Noms des sommets indisponibles, nouvel essai plus tard : %s", e)
            self._not_before = now + RETRY_AFTER
            return 0
        stamp = now.replace(microsecond=0).isoformat()
        with conn:
            for cell in cells:
                mine = [p for p in places if cells_of([p["lat"]], [p["lon"]]) == [cell]]
                conn.execute("INSERT OR REPLACE INTO summit_cells (cell, version, places, fetched_at)"
                             " VALUES (?, ?, ?, ?)", (_key(cell), VERSION, json.dumps(mine), stamp))
        log.info("Noms des sommets : %d carré(s), %d lieu(x)", len(cells), len(places))
        return len(cells)


def places_for(conn, lat, lon) -> list[dict]:
    """Lieux nommés connus autour d'une trace (carrés traversés et voisins immédiats)."""
    keys = {_key((a + i, b + j)) for a, b in cells_of(lat, lon) for i in (-1, 0, 1) for j in (-1, 0, 1)}
    return [p for r in conn.execute("SELECT cell, places FROM summit_cells") if r["cell"] in keys
            for p in json.loads(r["places"])]


def climb_tops(conn) -> list[dict]:
    """Hauts des montées nommées par le coureur (climbs_job.rename)."""
    return [{"name": r["name"], "lat": r["lat1"], "lon": r["lon1"]}
            for r in conn.execute("SELECT name, lat1, lon1 FROM climb_names")]


# ---------- sommets d'une sortie ----------

def _gap(lat, lon, place) -> np.ndarray:
    k = math.radians(1) * EARTH_RADIUS_M
    return np.hypot((np.asarray(lat) - place["lat"]) * k,
                    (np.asarray(lon) - place["lon"]) * k * math.cos(math.radians(place["lat"])))


def _passages(gap, step_m) -> list[int]:
    """Point le plus proche de chaque passage à moins de NEAR_M ; deux passages sont séparés par au
    moins SAME_PLACE_M de trace."""
    near = np.flatnonzero(gap <= NEAR_M)
    if not near.size:
        return []
    groups = np.split(near, np.flatnonzero(np.diff(near) * step_m > SAME_PLACE_M) + 1)
    return [int(g[np.argmin(gap[g])]) for g in groups]


def of_track(lat, lon, alt, step_m: float, places=(), tops=()) -> list[dict]:
    """Sommets le long de la trace du survol, dans l'ordre : i (indice), kind (peak, pass, place ou
    high), name, alt (m), gain_m (depuis le dernier point bas), stop (s'y arrêter)."""
    lat, lon = np.asarray(lat, dtype=float), np.asarray(lon, dtype=float)
    alt = np.array([np.nan if v is None else v for v in alt], dtype=float)
    ok = np.isfinite(alt)
    if ok.sum() < 3:
        return []
    alt = np.interp(np.arange(alt.size), np.flatnonzero(ok), alt[ok])
    pts = turning_points(alt, PROMINENCE_M)
    found: dict[int, dict] = {}
    for a, b, c in zip(pts, pts[1:], pts[2:], strict=False):
        if alt[b] > alt[a] and alt[b] > alt[c]:
            here = [(RANK[p["kind"]], float(_gap(lat[b], lon[b], p)), p) for p in places]
            here = sorted((x for x in here if x[1] <= NAME_NEAR_M), key=lambda x: x[:2])
            mine = [(float(_gap(lat[b], lon[b], p)), p["name"]) for p in tops]
            mine = min((x for x in mine if x[0] <= CLIMB_NAME_M), default=None)
            p = here[0][2] if here else None
            found[b] = {"kind": p["kind"] if p else "high",
                        "name": mine[1] if mine else p["name"] if p else None,
                        "place": p, "prominence": float(min(alt[b] - alt[a], alt[b] - alt[c]))}
    for p in places:
        if p["kind"] == "place":
            continue                   # un refuge ou un fort au bord du chemin n'est pas un sommet
        for i in _passages(_gap(lat, lon, p), step_m):
            twin = next((j for j in found if abs(i - j) * step_m <= 2 * SAME_PLACE_M
                         and _gap(lat[j], lon[j], {"lat": lat[i], "lon": lon[i]}) <= SAME_PLACE_M), None)
            if twin is None:
                found[i] = {"kind": p["kind"], "name": p["name"], "place": p, "prominence": 0.0}
    summit = int(np.argmax(alt))
    peak = {"lat": lat[summit], "lon": lon[summit]}
    # un point haut sans nom n'a d'intérêt que s'il est le plus haut du parcours
    found = {i: s for i, s in found.items() if s["name"] or _gap(lat[i], lon[i], peak) <= SAME_PLACE_M}
    lows = [k for k, v in zip(pts, pts[1:], strict=False) if alt[v] > alt[k]]
    out, kept = [], []
    last = lat.size - 1
    for i in sorted(found):
        s = found[i]
        ele = s["place"]["ele"] if s["place"] and s["kind"] in ("peak", "pass") else None
        low = max((k for k in lows if k < i), default=0)
        again = any(_gap(lat[i], lon[i], {"lat": lat[j], "lon": lon[j]}) <= SAME_PLACE_M for j in kept)
        kept.append(i)
        inside = EDGE_M <= i * step_m and EDGE_M <= (last - i) * step_m
        official = ele is not None and abs(ele - alt[i]) <= OFFICIAL_ALT_GAP_M
        out.append({"i": i, "kind": s["kind"], "name": s["name"], "alt": round(ele if official else alt[i]),
                    "gain_m": max(0, round(float(alt[i] - alt[low]))), "prominence": s["prominence"],
                    "stop": inside and not again})
    # trop d'arrêts lasseraient : les plus marqués d'abord
    for s in sorted((s for s in out if s["stop"]), key=lambda s: -s["prominence"])[MAX_STOPS:]:
        s["stop"] = False
    for s in out:
        del s["prominence"]
    return out
