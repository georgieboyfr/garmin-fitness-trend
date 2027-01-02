"""
Photos des sorties, tirées de l'archive complète de l'export Strava.

- activities.csv donne les fichiers de chaque activité (« media/a.jpg|media/b.jpg »), media.csv leurs
  légendes. Chaque photo est réduite (1 600 px, et une vignette) dans data/photos ; l'original reste
  dans l'archive. Les vidéos sont ignorées.
- Extraction par petits lots, hors synchro : une grosse archive ne bloque pas le planificateur. Une
  photo déjà extraite (même contenu) ne l'est pas deux fois, même depuis un export plus récent.
- Place sur le tracé : celle choisie à la main, sinon la position de la photo si elle est près de la
  trace, sinon son heure de prise de vue. Strava peut avoir retiré ces deux informations : la photo est
  alors montrée sans place.
"""
import csv
import hashlib
import io
import logging
import os
import re
import time
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
from PIL import Image, ImageOps

from . import strava
from .elevation import series_distance
from .series import read_series

log = logging.getLogger("photos")

LARGE_PX, SMALL_PX = 1600, 320
BATCH_S = 20.0                     # durée d'un lot, à chaque passage du planificateur
MAX_BYTES = 60 * 1024 * 1024       # au-delà, ce n'est pas une photo de téléphone
NEAR_TRACK_M = 150.0               # position de la photo plus loin de la trace : non retenue
MARGIN_S = 120.0                   # photo prise juste avant le départ ou juste après l'arrivée
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp"}
Image.MAX_IMAGE_PIXELS = 120_000_000


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0, tzinfo=None).isoformat() + "Z"


def image_path(config, photo_id: int, small: bool = False) -> Path:
    return config.photos_dir / f"{int(photo_id)}{'-s' if small else ''}.jpg"


# ---------- lecture d'une photo ----------

def _degrees(values, ref) -> float | None:
    try:
        d, m, s = (float(v) for v in values)
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    out = d + m / 60 + s / 3600
    return -out if str(ref).strip("\0 ").upper() in ("S", "W") else out


def read_exif(image, tz: ZoneInfo) -> dict:
    """Heure UTC et position de prise de vue, ou None pour ce qui manque."""
    out = {"taken_utc": None, "lat": None, "lon": None}
    try:
        exif = image.getexif()
        gps, details = exif.get_ifd(0x8825), exif.get_ifd(0x8769)
    except Exception:
        return out
    lat, lon = _degrees(gps.get(2), gps.get(1)), _degrees(gps.get(4), gps.get(3))
    if lat is not None and lon is not None and abs(lat) <= 90 and abs(lon) <= 180 and (lat or lon):
        out.update(lat=round(lat, 6), lon=round(lon, 6))
    try:
        local = datetime.strptime(str(details.get(0x9003)).strip("\0 ")[:19], "%Y:%m:%d %H:%M:%S")
        # décalage horaire écrit par l'appareil, sinon fuseau de l'application
        m = re.match(r"^([+-])(\d{2}):(\d{2})", str(details.get(0x9011) or ""))
        if m:
            shift = timedelta(hours=int(m[2]), minutes=int(m[3]))
            utc = local - shift if m[1] == "+" else local + shift
        else:
            utc = local.replace(tzinfo=tz).astimezone(UTC).replace(tzinfo=None)
        out["taken_utc"] = utc.isoformat() + "Z"
    except ValueError:
        pass
    return out


def _save(image, path: Path, px: int, quality: int):
    copy = image.copy()
    copy.thumbnail((px, px), Image.Resampling.LANCZOS)
    tmp = path.with_name(path.name + ".part")
    copy.save(tmp, "JPEG", quality=quality, optimize=True, progressive=px > SMALL_PX)   # sans EXIF
    os.replace(tmp, path)
    return copy.size


def _stored(config, photo_id: int) -> bool:
    return all(image_path(config, photo_id, small).exists() for small in (False, True))


def add_photo(config, conn, strava_id: int, name: str, data: bytes, ord_: int, caption: str | None) -> bool:
    """Réduit et enregistre une photo. False si son contenu est déjà connu. Lève si elle est illisible."""
    sha = hashlib.sha1(data).hexdigest()
    known = conn.execute("SELECT id FROM strava_photos WHERE strava_id=? AND sha1=?",
                         (strava_id, sha)).fetchone()
    if known and _stored(config, known["id"]):
        return False
    with Image.open(io.BytesIO(data)) as image:
        meta = read_exif(image, ZoneInfo(config.timezone))
        image.draft("RGB", (LARGE_PX, LARGE_PX))          # JPEG : décodé directement en plus petit
        upright = ImageOps.exif_transpose(image).convert("RGB")
    config.photos_dir.mkdir(parents=True, exist_ok=True)
    with conn:
        # ligne connue, fichier perdu (base restaurée seule) : la photo garde son numéro et sa place
        photo_id = known["id"] if known else conn.execute(
            "INSERT INTO strava_photos (strava_id, name, sha1, ord, width, height, caption, taken_utc,"
            " lat, lon, created_at) VALUES (?, ?, ?, ?, 0, 0, ?, ?, ?, ?, ?)",
            (strava_id, name, sha, ord_, caption, meta["taken_utc"], meta["lat"], meta["lon"],
             _now())).lastrowid
        width, height = _save(upright, image_path(config, photo_id), LARGE_PX, 82)
        _save(upright, image_path(config, photo_id, small=True), SMALL_PX, 76)
        conn.execute("UPDATE strava_photos SET width=?, height=? WHERE id=?", (width, height, photo_id))
    return True


# ---------- archive ----------

def _captions(archive, root: str) -> dict[str, str]:
    """Légendes de media.csv : première colonne le fichier, deuxième la légende (langue du compte)."""
    try:
        with archive.open(f"{root}media.csv") as f:
            rows = list(csv.reader(io.TextIOWrapper(f, encoding="utf-8-sig", newline="")))
    except (KeyError, UnicodeDecodeError, csv.Error):
        return {}
    return {r[0].strip(): r[1].strip() for r in rows[1:] if len(r) > 1 and r[1].strip()}


class PhotoJob:
    """Extrait les photos des archives du dossier Strava, un lot à la fois."""

    def __init__(self, config, batch_s: float = BATCH_S, clock=time.monotonic):
        self.config, self.batch_s, self.clock = config, batch_s, clock
        self.progress = None                # {file, done, total} pendant une extraction
        self._checked = False

    def _waiting(self, conn) -> list[tuple[Path, os.stat_result]]:
        folder = self.config.strava_dir
        files = [(p, p.stat()) for p in folder.glob("*.zip")] if folder.is_dir() else []
        done = {(r[0], r[1], r[2]) for r in conn.execute(
            "SELECT filename, size, mtime FROM strava_photo_archives")}
        # l'archive doit d'abord être lue par l'import des noms ; la plus récente passe en premier
        known = {(r[0], r[1], r[2]) for r in conn.execute("SELECT filename, size, mtime FROM strava_imports")}
        key = {p: (p.name, st.st_size, st.st_mtime) for p, st in files}
        return sorted(((p, st) for p, st in files if key[p] in known and key[p] not in done),
                      key=lambda f: -f[1].st_mtime)

    def run(self, conn) -> int:
        """Un lot. Retourne le nombre de photos ajoutées."""
        if not self._checked:               # au démarrage : des fichiers perdus se refont depuis l'archive
            self._checked = True
            if any(not _stored(self.config, r[0]) for r in conn.execute("SELECT id FROM strava_photos")):
                with conn:
                    conn.execute("DELETE FROM strava_photo_archives")
        waiting = self._waiting(conn)
        if not waiting:
            self.progress = None
            return 0
        path, st = waiting[0]
        try:
            kind, acts, archive = strava.read_export(path)
        except Exception as e:
            self._done(conn, path, st, 0, 0, str(e)[:500])
            return 0
        with archive:
            return self._extract(conn, path, st, acts, archive)

    def _extract(self, conn, path, st, acts, archive) -> int:
        names = {i.filename: i for i in archive.infolist()}
        listing = min((n for n in names if n.rsplit("/", 1)[-1] == "activities.csv"), key=len)
        root = listing[:-len("activities.csv")]
        captions = _captions(archive, root)
        todo = [(a.strava_id, m, k) for a in acts for k, m in enumerate(a.media)]
        photos = [t for t in todo if Path(t[1]).suffix.lower() in IMAGE_EXT]
        have = {(r[1], r[2]) for r in conn.execute("SELECT id, strava_id, name FROM strava_photos")
                if _stored(self.config, r[0])}
        added, bad, end = 0, 0, self.clock() + self.batch_s
        for i, (strava_id, name, ord_) in enumerate(photos):
            self.progress = {"file": path.name, "done": i, "total": len(photos)}
            if (strava_id, name) in have or name in self._bad(path):
                continue
            if self.clock() > end:
                log.info("Photos Strava : %d sur %d", i, len(photos))
                return added
            info = names.get(root + name)
            try:
                if info is None or info.file_size > MAX_BYTES:
                    raise ValueError("absente de l'archive ou trop grosse")
                added += add_photo(self.config, conn, strava_id, name, archive.read(info), ord_,
                                   captions.get(name))
            except (OSError, ValueError, zipfile.BadZipFile, Image.DecompressionBombError) as e:
                log.warning("Photo Strava %s ignorée : %s", name, e)
                self._bad(path).add(name)
                bad += 1
        self._done(conn, path, st, len(photos) - len(self._bad(path)),
                   len(todo) - len(photos) + len(self._bad(path)), None)
        self.progress = None
        return added

    def _bad(self, path) -> set:
        """Photos illisibles d'une archive en cours : passées aux lots suivants."""
        if getattr(self, "_bad_of", None) != path:
            self._bad_of, self._bad_names = path, set()
        return self._bad_names

    def _done(self, conn, path, st, photos, skipped, error):
        with conn:
            conn.execute("INSERT OR REPLACE INTO strava_photo_archives (filename, size, mtime, photos,"
                         " skipped, error, done_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                         (path.name, st.st_size, st.st_mtime, photos, skipped, error, _now()))
        log.info("Photos de %s : %d, %d fichier(s) ignoré(s)%s", path.name, photos, skipped,
                 f", {error}" if error else "")


def status(conn) -> dict:
    """Bilan pour l'admin."""
    r = conn.execute(
        "SELECT COUNT(*) AS photos, COUNT(DISTINCT s.activity_id) AS activities,"
        " COALESCE(SUM(p.lat IS NOT NULL), 0) AS with_position,"
        " COALESCE(SUM(p.taken_utc IS NOT NULL), 0) AS with_time"
        " FROM strava_photos p LEFT JOIN strava_activities s ON s.strava_id = p.strava_id").fetchone()
    last = conn.execute("SELECT filename, photos, skipped, error FROM strava_photo_archives"
                        " ORDER BY done_at DESC LIMIT 1").fetchone()
    return {**dict(r), "last": dict(last) if last else None}


# ---------- photos d'une sortie ----------

def count(conn, activity_id: int) -> int:
    return conn.execute("SELECT COUNT(*) FROM strava_photos p JOIN strava_activities s"
                        " ON s.strava_id = p.strava_id WHERE s.activity_id=?", (activity_id,)).fetchone()[0]


def place(photo: dict, t, km, lat, lon) -> tuple[int, str] | None:
    """(indice de la série, origine) où montrer la photo, ou None. t : secondes Unix ; km : distance."""
    t, km = np.asarray(t, dtype=float), np.asarray(km, dtype=float)
    lat, lon = np.asarray(lat, dtype=float), np.asarray(lon, dtype=float)
    gps = np.isfinite(lat) & np.isfinite(lon)
    if not gps.any():
        return None
    idx = np.flatnonzero(gps)
    if photo.get("manual_km") is not None:
        d = np.where(np.isfinite(km[idx]), np.abs(km[idx] - photo["manual_km"]), np.inf)
        return int(idx[np.argmin(d)]), "manual"
    taken = photo.get("taken_utc")
    taken = (datetime.fromisoformat(taken.rstrip("Z")).replace(tzinfo=UTC).timestamp()) if taken else None
    during = taken is not None and t[0] - MARGIN_S <= taken <= t[-1] + MARGIN_S
    if photo.get("lat") is not None:
        gap = np.hypot((lat[idx] - photo["lat"]) * 111_195.0,
                       (lon[idx] - photo["lon"]) * 111_195.0 * np.cos(np.radians(photo["lat"])))
        if gap.min() <= NEAR_TRACK_M:
            # aller-retour : parmi les passages aussi proches, celui de l'heure de la photo
            close = np.flatnonzero(gap <= gap.min() + 30.0)
            best = close[np.argmin(np.abs(t[idx][close] - taken))] if during else close[np.argmin(gap[close])]
            return int(idx[best]), "gps"
    if during:
        return int(idx[np.argmin(np.abs(t[idx] - taken))]), "time"
    return None


def of_activity(config, conn, activity_id: int) -> list[dict]:
    """Photos d'une sortie dans l'ordre du parcours, celles sans place à la fin."""
    rows = [dict(r) for r in conn.execute(
        "SELECT p.* FROM strava_photos p JOIN strava_activities s ON s.strava_id = p.strava_id"
        " WHERE s.activity_id=? ORDER BY p.ord, p.id", (activity_id,))]
    series = None
    ok = conn.execute("SELECT 1 FROM activity_series WHERE activity_id=? AND status='ok'",
                      (activity_id,)).fetchone()
    if rows and ok:
        table = read_series(config.series_dir, activity_id, ["timestamp", "distance_m", "lat", "lon"])
        col = {c: table.column(c).to_numpy(zero_copy_only=False) for c in ("timestamp", "lat", "lon")}
        series = (_seconds(col["timestamp"]), series_distance(table) / 1000, col["lat"], col["lon"])
    out = []
    for r in rows:
        spot = place(r, *series) if series else None
        item = {"id": r["id"], "width": r["width"], "height": r["height"], "caption": r["caption"],
                "placed": None, "km": None, "lat": None, "lon": None, "time_s": None}
        if spot:
            i, origin = spot
            t, km, lat, lon = series
            item.update(placed=origin, km=round(float(km[i]), 3) if np.isfinite(km[i]) else None,
                        lat=round(float(lat[i]), 6), lon=round(float(lon[i]), 6),
                        time_s=round(float(t[i] - t[0])))
        out.append(item)
    return sorted(out, key=lambda p: (p["placed"] is None, p["time_s"] or 0))


def _seconds(ts) -> np.ndarray:
    ts = np.asarray(ts)
    return ts.astype("datetime64[ms]").astype(float) / 1000 if ts.dtype.kind in "MO" else ts.astype(float)


def set_position(conn, photo_id: int, km: float | None) -> bool:
    """Place la photo à la main (km), ou revient à la place automatique (None)."""
    with conn:
        return conn.execute("UPDATE strava_photos SET manual_km=? WHERE id=?", (km, photo_id)).rowcount > 0
