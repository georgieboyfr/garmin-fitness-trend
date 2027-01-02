import io
import os

import numpy as np
import pytest
from PIL import Image

from app import db, photo_library, photos, strava

from .test_photos import HEAD_FR, photo, with_media
from .test_strava import GPX, add_garmin, row, write_zip


def scene(seed, size=(2000, 1500), noise=3.0):
    """Paysage de synthèse : formes larges propres à chaque graine, et un peu de bruit."""
    rng = np.random.default_rng(seed)
    tiles = Image.fromarray(rng.integers(0, 255, (9, 12, 3), dtype=np.uint8))
    base = tiles.resize(size, Image.Resampling.BICUBIC)
    a = np.asarray(base, dtype=float) + np.random.default_rng(99).normal(0, noise, (size[1], size[0], 3))
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


def jpeg(image, like=None, quality=90):
    """JPEG, avec les EXIF d'une photo de test (like : arguments de photo())."""
    buf = io.BytesIO()
    exif = Image.open(io.BytesIO(photo(size=(40, 30), **like))).getexif() if like else Image.Exif()
    if like:
        exif.get_ifd(0x8769), exif.get_ifd(0x8825)
    image.save(buf, "JPEG", quality=quality, exif=exif)
    return buf.getvalue()


def sent_to_strava(image):
    """Ce que Strava en garde : plus petite, recompressée, sans EXIF."""
    small = image.copy()
    small.thumbnail((1024, 1024))
    return jpeg(small, quality=70)


@pytest.fixture
def setup(config, tmp_path):
    import dataclasses
    root = tmp_path / "phototheque"
    root.mkdir()
    cfg = dataclasses.replace(config, photo_library=root)
    cfg.ensure_dirs()
    conn = db.connect(cfg.db_path)
    db.migrate(conn)
    add_garmin(conn, 1, "2020-11-07T15:54:37Z")
    yield cfg, conn, root
    conn.close()


def load(cfg, conn, files):
    write_zip(cfg.strava_dir / "e.zip", HEAD_FR + with_media(
        row(11, "7 nov. 2020, 15:54:37", "Bastille", file="activities/11.gpx"),
        "|".join(f"media/{k}.jpg" for k in files)),
        {"activities/11.gpx": GPX, **{f"media/{k}.jpg": v for k, v in files.items()}})
    strava.scan_folder(cfg, conn)
    photos.PhotoJob(cfg).run(conn)


def put(root, name, data):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def result(conn):
    return {r["name"]: (r["library_file"], r["taken_utc"], r["lat"])
            for r in conn.execute("SELECT * FROM strava_photos")}


AT = {"taken": "2020:11:07 17:00:00"}              # 16:00 UTC, pendant la sortie


def test_photo_is_recognised_and_takes_time_and_position(setup):
    cfg, conn, root = setup
    load(cfg, conn, {"a": sent_to_strava(scene(1)), "b": sent_to_strava(scene(2))})
    put(root, "2020/11/IMG_1.jpg", jpeg(scene(1), {**AT, "gps": (45.199, 5.72)}))
    put(root, "2020/11/IMG_3.jpg", jpeg(scene(3), AT))
    before = {p: p.stat().st_mtime for p in root.rglob("*.jpg")}
    job = photo_library.LibraryJob(cfg)
    assert job.run(conn) == 1
    got = result(conn)
    assert got["media/a.jpg"] == ("2020/11/IMG_1.jpg", "2020-11-07T16:00:00Z",
                                  pytest.approx(45.199, abs=1e-4))
    assert got["media/b.jpg"] == (None, None, None)
    st = photo_library.status(job, conn)
    assert (st["matched"], st["unknown"], st["total"], st["left"]) == (1, 1, 2, 0)
    assert {p: p.stat().st_mtime for p in root.rglob("*.jpg")} == before        # photothèque intacte
    assert job.run(conn) == 0


def test_heic_and_rotated_originals(setup):
    cfg, conn, root = setup
    upright = scene(4, (1500, 2000))
    load(cfg, conn, {"a": sent_to_strava(upright), "b": sent_to_strava(scene(5))})
    put(root, "tournee.jpg", jpeg(upright.transpose(Image.Transpose.ROTATE_90), {**AT, "rotate": 6}))
    heic = io.BytesIO()
    scene(5).save(heic, "HEIF", exif=Image.open(io.BytesIO(jpeg(scene(5, (40, 30)), AT))).getexif())
    put(root, "IMG_5.HEIC", heic.getvalue())
    assert photo_library.LibraryJob(cfg).run(conn) == 2


def test_only_images_taken_around_the_outing_are_compared(setup):
    cfg, conn, root = setup
    load(cfg, conn, {"a": sent_to_strava(scene(1))})
    put(root, "autre_jour.jpg", jpeg(scene(1), {"taken": "2020:11:09 17:00:00"}))
    put(root, "sans_date.jpg", jpeg(scene(1)))
    put(root, "@eaDir/IMG_1.jpg", jpeg(scene(1), AT))             # miniature de Synology
    put(root, "#recycle/IMG_1.jpg", jpeg(scene(1), AT))
    put(root, "casse.jpg", b"rien")
    job = photo_library.LibraryJob(cfg)
    assert job.run(conn) == 0 and job.state["total"] == 3


def test_new_files_are_found_the_next_day(setup):
    cfg, conn, root = setup
    load(cfg, conn, {"a": sent_to_strava(scene(1))})
    put(root, "x.jpg", jpeg(scene(8), AT))
    t = [0.0]
    job = photo_library.LibraryJob(cfg, clock=lambda: t[0], now=lambda: 1000 + t[0])
    assert job.run(conn) == 0
    put(root, "y.jpg", jpeg(scene(1), AT))
    assert job.run(conn) == 0                                     # dossier relu une fois par jour
    t[0] = photo_library.WALK_EVERY_S
    assert job.run(conn) == 1


def test_outing_days_are_read_first(setup):
    cfg, conn, root = setup
    load(cfg, conn, {"a": sent_to_strava(scene(1))})
    for k in range(6):
        os.utime(put(root, f"vieux{k}.jpg", jpeg(scene(20 + k, (80, 60)))), (1e9, 1e9))
    os.utime(put(root, "zz.jpg", jpeg(scene(1), AT)), (1604764800, 1604764800))
    ticks = iter(range(0, 10000, 10))
    job = photo_library.LibraryJob(cfg, batch_s=15, clock=lambda: next(ticks))
    assert job.run(conn) == 1 and job.state["left"] > 0


def test_missing_folder_is_reported(setup):
    cfg, conn, root = setup
    load(cfg, conn, {"a": sent_to_strava(scene(1))})
    root.rmdir()
    job = photo_library.LibraryJob(cfg)
    assert job.run(conn) == 0
    assert "illisible" in photo_library.status(job, conn)["error"]


def test_manual_place_is_kept(setup):
    cfg, conn, root = setup
    load(cfg, conn, {"a": sent_to_strava(scene(1))})
    photos.set_position(conn, conn.execute("SELECT id FROM strava_photos").fetchone()[0], 0.5)
    put(root, "a.jpg", jpeg(scene(1), AT))
    assert photo_library.LibraryJob(cfg).run(conn) == 0


# ---------- comparaison ----------

def candidate(image, taken):
    sig, aspect = photo_library.signature(image)
    return {"sig": sig, "aspect": aspect, "taken": taken}


def test_best_match_rejects_doubt_and_crops():
    target = photo_library.signature(Image.open(io.BytesIO(sent_to_strava(scene(1)))))
    same, other = candidate(scene(1), 1000), candidate(scene(2), 1000)
    assert photo_library.best_match(target, [other, same]) is same
    assert photo_library.best_match(target, [other]) is None
    assert photo_library.best_match(target, []) is None
    burst, later = candidate(scene(1), 1030), candidate(scene(1), 9000)
    assert photo_library.best_match(target, [same, burst])["taken"] in (1000, 1030)
    assert photo_library.best_match(target, [same, later]) is None
    assert photo_library.best_match(target, [candidate(scene(1).crop((0, 0, 1500, 1500)), 1000)]) is None
