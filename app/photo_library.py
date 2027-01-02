"""
Retrouver l'heure et la position des photos Strava dans la photothèque d'origine (Synology Photos...).

L'archive Strava ne garde ni l'heure ni la position des photos. La photothèque, montée en lecture seule
(PHOTO_LIBRARY), les a encore :

1. index : la date de prise de vue de chaque fichier, lue dans son en-tête. Il est gardé dans une base à
   part (data/photo_library.db), qui se refait, et ne contient aucune position ;
2. comparaison : pour chaque sortie qui a des photos Strava sans heure, seules les images prises autour
   de cette sortie sont ouvertes, et comparées à celles de Strava ;
3. une photo reconnue reprend l'heure et la position de l'original ; photos.py la place sur la trace.

Rien n'est écrit ni copié dans ou depuis la photothèque. Par petits lots, hors synchro.
"""
import logging
import os
import sqlite3
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

from . import photos

register_heif_opener()               # photos HEIC des iPhone et de certains Android
log = logging.getLogger("photo_library")

BATCH_S = 20.0
WALK_EVERY_S = 24 * 3600
AROUND = timedelta(hours=3)          # photos prises avant ou après la sortie, appareil mal réglé
SIDE = 64                            # comparaison sur des images de 64 x 64 en gris
SAME = 0.96                          # corrélation à partir de laquelle deux images sont la même
RIVAL = 0.01                         # autre image presque aussi proche : doute
BURST_S = 120.0                      # sauf si elle a été prise au même moment (rafale)
ASPECT = 0.03                        # écart de proportions toléré (recadrage : pas la même image)
EXTENSIONS = {".jpg", ".jpeg", ".heic", ".heif", ".png", ".webp"}
SKIPPED_DIRS = {"@eaDir", "#recycle", "#snapshot", "@tmp"}       # miniatures et corbeille de Synology


def _connect(config) -> sqlite3.Connection:
    conn = sqlite3.connect(config.data_dir / "photo_library.db", timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, size INTEGER NOT NULL,"
                 " mtime REAL NOT NULL, taken_utc TEXT, seen_at REAL NOT NULL)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_files_taken ON files (taken_utc)")
    return conn


# ---------- comparaison d'images ----------

def signature(image) -> tuple[np.ndarray, float]:
    """Image réduite en gris, centrée et normée, et proportions. Insensible à la taille, à la
    compression et à un changement uniforme de luminosité ou de contraste."""
    image.draft("L", (256, 256))
    upright = ImageOps.exif_transpose(image).convert("L")
    small = np.asarray(upright.resize((SIDE, SIDE), Image.Resampling.BOX), dtype=float).ravel()
    small -= small.mean()
    norm = np.linalg.norm(small)
    return (small / norm if norm > 0 else small), upright.width / upright.height


def best_match(target, candidates: list[dict]) -> dict | None:
    """Candidat qui est la même image que target, ou None s'il n'y en a pas ou s'il y a un doute.
    candidates : {sig, aspect, taken (secondes), ...}."""
    sig, aspect = target
    scored = sorted(((float(sig @ c["sig"]), c) for c in candidates
                     if abs(c["aspect"] / aspect - 1) <= ASPECT), key=lambda s: -s[0])
    if not scored or scored[0][0] < SAME:
        return None
    top, best = scored[0]
    if any(top - s < RIVAL and abs(c["taken"] - best["taken"]) > BURST_S for s, c in scored[1:]):
        return None
    return best


def _epoch(iso: str) -> float:
    return datetime.fromisoformat(iso.rstrip("Z")).replace(tzinfo=UTC).timestamp()


def _iso(d: datetime) -> str:
    return d.replace(microsecond=0, tzinfo=None).isoformat() + "Z"


# ---------- tâche de fond ----------

class LibraryJob:
    def __init__(self, config, batch_s: float = BATCH_S, clock=time.monotonic, now=time.time):
        self.config, self.batch_s, self.clock, self.now = config, batch_s, clock, now
        self._todo: list[tuple[str, int, float]] = []
        self._walked_at = None
        self.state = {"total": 0, "left": 0, "denied": 0, "error": None}

    @property
    def root(self) -> Path | None:
        return self.config.photo_library

    def run(self, conn) -> int:
        """Un lot : index, puis comparaison. Retourne le nombre de photos reconnues."""
        if self.root is None or not conn.execute("SELECT 1 FROM strava_photos LIMIT 1").fetchone():
            return 0
        lib = _connect(self.config)
        try:
            if self._walked_at is None or self.clock() - self._walked_at >= WALK_EVERY_S:
                self._walk(conn, lib)
            self._index(lib)
            return self._match(conn, lib)
        finally:
            lib.close()

    def _walk(self, conn, lib):
        """Liste des fichiers nouveaux ou changés. D'abord ceux datés d'un jour de sortie avec photos."""
        self._walked_at = self.clock()
        denied, found = [], []
        try:
            os.listdir(self.root)
        except OSError as e:
            self.state.update(error=f"Photothèque illisible : {e.strerror or e}", total=0, left=0)
            log.warning("Photothèque %s illisible : %s", self.root, e)
            return
        for folder, dirs, names in os.walk(self.root, onerror=denied.append):
            dirs[:] = [d for d in dirs if d not in SKIPPED_DIRS and not d.startswith(".")]
            for name in names:
                if os.path.splitext(name)[1].lower() in EXTENSIONS and not name.startswith("."):
                    path = os.path.join(folder, name)
                    try:
                        st = os.stat(path)
                    except OSError:
                        continue
                    found.append((os.path.relpath(path, self.root), st.st_size, st.st_mtime))
        known = {tuple(r) for r in lib.execute("SELECT path, size, mtime FROM files")}
        days = {r[0] for r in conn.execute(
            "SELECT DISTINCT substr(s.start_time_utc, 1, 10) FROM strava_photos p"
            " JOIN strava_activities s ON s.strava_id = p.strava_id")}
        todo = [f for f in found if f not in known]
        todo.sort(key=lambda f: datetime.fromtimestamp(f[2], UTC).date().isoformat() in days)
        self._todo = todo                       # lue par la fin : les jours de sortie d'abord
        self.state.update(total=len(found), left=len(todo), denied=len(denied), error=None)
        log.info("Photothèque : %d image(s), %d à lire, %d dossier(s) refusé(s)",
                 len(found), len(todo), len(denied))

    def _index(self, lib):
        tz, rows, end = ZoneInfo(self.config.timezone), [], self.clock() + self.batch_s
        while self._todo and self.clock() < end:
            path, size, mtime = self._todo.pop()
            try:
                with Image.open(self.root / path) as image:          # en-tête seulement
                    taken = photos.read_exif(image, tz)["taken_utc"]
            except Exception:                   # fichier illisible : noté, pour ne pas y revenir
                taken = None
            rows.append((path, size, mtime, taken, self.now()))
        with lib:
            lib.executemany("INSERT OR REPLACE INTO files (path, size, mtime, taken_utc, seen_at)"
                            " VALUES (?, ?, ?, ?, ?)", rows)
        self.state["left"] = len(self._todo)

    def _match(self, conn, lib) -> int:
        """Compare les photos Strava sans heure ni position aux images prises autour de leur sortie."""
        waiting = {}
        for r in conn.execute(
                "SELECT p.id, p.library_checked_at, s.strava_id, s.start_time_utc, s.elapsed_s"
                " FROM strava_photos p JOIN strava_activities s ON s.strava_id = p.strava_id"
                " WHERE p.taken_utc IS NULL AND p.lat IS NULL AND p.manual_km IS NULL"
                " ORDER BY s.start_time_utc DESC, p.ord").fetchall():
            waiting.setdefault(r["strava_id"], []).append(r)
        found, end = 0, self.clock() + self.batch_s
        for group in waiting.values():
            if self.clock() > end:
                break
            start = datetime.fromisoformat(group[0]["start_time_utc"].rstrip("Z"))
            stop = start + timedelta(seconds=group[0]["elapsed_s"] or 0)
            files = lib.execute("SELECT path, taken_utc, seen_at FROM files WHERE taken_utc BETWEEN ? AND ?",
                                (_iso(start - AROUND), _iso(stop + AROUND))).fetchall()
            newest = max((f["seen_at"] for f in files), default=None)
            # déjà comparées, et rien de neuf autour de cette sortie
            todo = [p for p in group if newest is not None and newest > (p["library_checked_at"] or 0)]
            if todo:
                found += self._match_outing(conn, todo, files, newest)
        return found

    def _match_outing(self, conn, todo, files, newest) -> int:
        candidates = []
        for f in files:
            try:
                with Image.open(self.root / f["path"]) as image:
                    meta = photos.read_exif(image, ZoneInfo(self.config.timezone))
                    sig, aspect = signature(image)
            except Exception as e:
                log.warning("Photothèque, %s illisible : %s", f["path"], e)
                continue
            candidates.append({"sig": sig, "aspect": aspect, "taken": _epoch(f["taken_utc"]),
                               "path": f["path"], **meta})
        found = 0
        with conn:
            for p in todo:
                try:
                    with Image.open(photos.image_path(self.config, p["id"], small=True)) as image:
                        hit = best_match(signature(image), candidates)
                except OSError:
                    continue                    # refaite depuis l'archive au prochain démarrage
                if hit:
                    conn.execute("UPDATE strava_photos SET taken_utc=?, lat=?, lon=?, library_file=?"
                                 " WHERE id=?",
                                 (hit["taken_utc"], hit["lat"], hit["lon"], hit["path"], p["id"]))
                    found += 1
                conn.execute("UPDATE strava_photos SET library_checked_at=? WHERE id=?", (newest, p["id"]))
        log.info("Photothèque : %d photo(s) reconnue(s) sur %d, parmi %d image(s)",
                 found, len(todo), len(candidates))
        return found


def status(job, conn) -> dict:
    """Bilan pour l'admin."""
    matched, unknown = conn.execute(
        "SELECT COALESCE(SUM(library_file IS NOT NULL), 0), COALESCE(SUM(library_file IS NULL"
        " AND taken_utc IS NULL AND lat IS NULL AND manual_km IS NULL), 0) FROM strava_photos").fetchone()
    return {"enabled": job.root is not None, "matched": matched, "unknown": unknown, **job.state}
