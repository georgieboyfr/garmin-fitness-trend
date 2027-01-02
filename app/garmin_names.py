"""
Renommer les sorties dans Garmin Connect avec leur nom Strava.

Seules les sorties au nom choisi dans Strava sont concernées, jamais un nom générique (« Course à pied le
midi »). Rien n'est automatique : la liste est montrée dans l'admin, et l'envoi part sur un bouton, une
sortie par seconde pour ménager Garmin. L'ancien nom est gardé, pour pouvoir y revenir.
"""
import logging
import threading
import time
from datetime import UTC, datetime

from . import db
from .garmin_account import GarminNotConnected, _is_auth_error

log = logging.getLogger("garmin_names")

DELAY_S = 1.0
MAX_FAILURES = 3          # échecs de suite : Garmin est indisponible, on s'arrête


def candidates(conn) -> list[dict]:
    """Sorties dont le nom Garmin diffère du nom donné dans Strava, les plus récentes d'abord."""
    return [dict(r) for r in conn.execute(
        "SELECT a.id, a.start_time_local AS start, a.garmin_name AS old, TRIM(s.name) AS new"
        " FROM activities a JOIN strava_activities s ON s.activity_id = a.id"
        " WHERE a.source='garmin' AND a.deleted_in_garmin=0 AND s.generic_name=0 AND TRIM(s.name) != ''"
        " AND TRIM(s.name) != COALESCE(TRIM(a.garmin_name), '')"
        " AND s.strava_id = (SELECT MIN(x.strava_id) FROM strava_activities x"
        "                    WHERE x.activity_id = a.id AND x.generic_name=0)"
        " ORDER BY a.start_time_utc DESC")]


def renamed(conn) -> list[dict]:
    """Sorties renommées d'ici, et toujours à ce nom dans Garmin : celles qu'on peut remettre."""
    return [dict(r) for r in conn.execute(
        "SELECT g.activity_id AS id, a.start_time_local AS start, g.new_name AS old, g.old_name AS new"
        " FROM garmin_renames g JOIN activities a ON a.id = g.activity_id"
        " WHERE a.garmin_name = g.new_name AND a.deleted_in_garmin=0 AND COALESCE(g.old_name, '') != ''"
        " ORDER BY a.start_time_utc DESC")]


class Renamer:
    """Une tâche de fond à la fois : renommer, ou remettre les anciens noms."""

    def __init__(self, config, account, sleep=time.sleep):
        self.config, self.account, self.sleep = config, account, sleep
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self.state = None        # {mode, done, total, failed, running, error}

    @property
    def running(self) -> bool:
        return bool(self.state and self.state["running"])

    def start(self, mode: str, ids=None, background=True) -> bool:
        """mode : rename ou restore ; ids : sorties choisies (toutes sinon). False si une tâche tourne."""
        with self._lock:
            if self.running:
                return False
            self._stop.clear()
            self.state = {"mode": mode, "done": 0, "total": 0, "failed": 0, "running": True, "error": None}
        wanted = None if ids is None else {int(i) for i in ids}
        if background:
            threading.Thread(target=self._run, args=(mode, wanted), daemon=True, name="garmin-names").start()
        else:
            self._run(mode, wanted)
        return True

    def stop(self):
        self._stop.set()

    def _run(self, mode, wanted):
        conn = db.connect(self.config.db_path)
        try:
            rows = candidates(conn) if mode == "rename" else renamed(conn)
            rows = [r for r in rows if wanted is None or r["id"] in wanted]
            self.state["total"] = len(rows)
            client, streak = self.account.client(), 0
            for k, r in enumerate(rows):
                if self._stop.is_set():
                    break
                if k:
                    self.sleep(DELAY_S)
                try:
                    client.set_activity_name(r["id"], r["new"])
                except Exception as e:
                    log.warning("Sortie %s non renommée dans Garmin : %s", r["id"], e)
                    self.state["failed"] += 1
                    streak += 1
                    if _is_auth_error(e):
                        self.account.record_error(e)
                        raise
                    if streak >= MAX_FAILURES:
                        raise RuntimeError(f"Garmin ne répond pas comme prévu, arrêt : {e}") from e
                    continue
                streak = 0
                self._record(conn, mode, r)
                self.state["done"] += 1
        except GarminNotConnected as e:
            self.state["error"] = str(e)
        except Exception as e:
            self.account.invalidate()
            self.state["error"] = str(e) or e.__class__.__name__
        finally:
            conn.close()
            self.state["running"] = False
            log.info("Noms Garmin (%s) : %d sur %d, %d échec(s)", mode, self.state["done"],
                     self.state["total"], self.state["failed"])

    def _record(self, conn, mode, r):
        """Une ligne par sortie, au fil de l'eau : une coupure ne perd rien."""
        now = datetime.now(UTC).replace(microsecond=0, tzinfo=None).isoformat() + "Z"
        with conn:
            conn.execute("UPDATE activities SET garmin_name=? WHERE id=?", (r["new"], r["id"]))
            if mode == "restore":
                conn.execute("DELETE FROM garmin_renames WHERE activity_id=?", (r["id"],))
            else:       # le tout premier nom reste celui à remettre
                conn.execute("INSERT INTO garmin_renames (activity_id, old_name, new_name, renamed_at)"
                             " VALUES (?, ?, ?, ?) ON CONFLICT(activity_id) DO UPDATE SET"
                             " new_name=excluded.new_name, renamed_at=excluded.renamed_at",
                             (r["id"], r["old"], r["new"], now))
