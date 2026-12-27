"""
Montées récurrentes en base (voir climb_routes.py) : reconstruites après les métriques, quand les
montées des sorties ont changé ; lecture pour les pages et noms donnés par le coureur.
"""
import json
import logging
from collections import Counter

import numpy as np

from . import climb_routes, settings

log = logging.getLogger("climbs")

CLIMBS_VERSION = 1
NAME_MAX = 60


def _state(conn) -> list:
    """Ce dont dépend le regroupement : inchangé, rien à refaire."""
    return [CLIMBS_VERSION, *conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(c.activity_id % 1000003), 0), COALESCE(MAX(m.computed_at), '')"
        " FROM activity_climbs c JOIN activities a ON a.id = c.activity_id"
        " LEFT JOIN activity_metrics m ON m.activity_id = c.activity_id"
        " WHERE a.deleted_in_garmin = 0").fetchone()]


def compute(conn, progress=None) -> Counter:
    counts = Counter()
    state = _state(conn)
    if settings.get_state(conn, "climbs_state") == state:
        return counts
    if progress:
        progress("montées récurrentes")
    rows = [{"activity_id": r[0], "start_s": r[1], "points": np.frombuffer(r[2]).reshape(-1, 5)}
            for r in conn.execute(
                "SELECT c.activity_id, c.start_s, c.points FROM activity_climbs c"
                " JOIN activities a ON a.id = c.activity_id WHERE a.deleted_in_garmin = 0")]
    found = climb_routes.recurring(rows)
    with conn:
        conn.execute("DELETE FROM climbs")            # les passages partent avec (ON DELETE CASCADE)
        for ref, passes in found:
            conn.execute("INSERT INTO climbs (id, gain_m, distance_m, lat0, lon0, lat1, lon1)"
                         " VALUES (?, ?, ?, ?, ?, ?, ?)", (ref.id, ref.gain, ref.length, *ref.ends))
            conn.executemany(
                "INSERT OR REPLACE INTO climb_passes (climb_id, activity_id, start_s, duration_s, avg_hr)"
                " VALUES (?, ?, ?, ?, ?)",
                [(ref.id, p["activity_id"], p["start_s"], p["duration_s"], p["avg_hr"]) for p in passes])
        conn.execute("INSERT INTO settings (key, value) VALUES ('state.climbs_state', ?)"
                     " ON CONFLICT(key) DO UPDATE SET value=excluded.value", (json.dumps(state),))
    log.info("%d montée(s) récurrente(s) sur %d montées", len(found), len(rows))
    counts["climbs"] = len(found)
    return counts


def load(conn) -> list[dict]:
    """Montées récurrentes avec tous leurs passages, record, dernier passage et tendance."""
    passes = [dict(r) for r in conn.execute(
        "SELECT p.climb_id, p.activity_id, p.start_s, p.duration_s, p.avg_hr, n.name,"
        " substr(a.start_time_local, 1, 10) AS date FROM climb_passes p"
        " JOIN activities a ON a.id = p.activity_id AND a.deleted_in_garmin = 0"
        " JOIN activity_names n ON n.activity_id = a.id")]
    return climb_routes.summary([dict(r) for r in conn.execute("SELECT * FROM climbs")], passes,
                                [dict(r) for r in conn.execute("SELECT * FROM climb_names")])


def of_activity(climbs: list[dict], activity_id: int) -> list[dict]:
    """Passages d'une sortie sur ses montées récurrentes, dans l'ordre de la sortie."""
    out = [{"climb": {k: c[k] for k in ("id", "name", "gain_m", "distance_m", "slope_pct", "median_s")},
            "of": len(c["passes"]), "best_s": c["best"]["duration_s"], **p}
           for c in climbs for p in c["passes"] if p["activity_id"] == activity_id]
    return sorted(out, key=lambda x: x["start_s"])


def rename(conn, climb_id: str, name) -> str | None:
    """Nomme une montée (texte vide : retire le nom). Le nom suit le lieu, pas l'identifiant."""
    if name is not None and not isinstance(name, str):
        raise ValueError("Nom invalide.")
    name = " ".join((name or "").split())
    if len(name) > NAME_MAX:
        raise ValueError(f"Nom de {NAME_MAX} caractères au plus.")
    row = conn.execute("SELECT * FROM climbs WHERE id=?", (climb_id,)).fetchone()
    if row is None:
        raise LookupError("Montée introuvable.")
    ends = [row[k] for k in ("lat0", "lon0", "lat1", "lon1")]
    with conn:
        for n in conn.execute("SELECT * FROM climb_names").fetchall():
            if climb_routes.name_of(dict(row), [dict(n)]):
                conn.execute("DELETE FROM climb_names WHERE id=?", (n["id"],))
        if name:
            conn.execute("INSERT INTO climb_names (name, lat0, lon0, lat1, lon1) VALUES (?, ?, ?, ?, ?)",
                         (name, *ends))
    return name or None
