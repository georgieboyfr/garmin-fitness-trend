import io
import os
from datetime import UTC, datetime

import numpy as np
import pytest
from PIL import Image

from app import db, photos, processing, strava

from .test_strava import EN_HEADER, FR_HEADER, GPX, add_garmin, row, write_zip

HEAD_FR = FR_HEADER.rstrip("\n") + ",Contenus multimédias\n"
START = "2020-11-07T15:54:37Z"
DATE = "7 nov. 2020, 15:54:37"


def photo(color=(200, 80, 40), size=(2400, 1800), taken=None, offset=None, gps=None, rotate=None, fmt="JPEG"):
    image, exif = Image.new("RGB", size, color), Image.Exif()
    if rotate:
        exif[0x0112] = rotate
    details = exif.get_ifd(0x8769)
    if taken:
        details[0x9003] = taken
    if offset:
        details[0x9011] = offset
    if gps:
        ifd = exif.get_ifd(0x8825)
        for ref, tag, v, names in ((1, 2, gps[0], "NS"), (3, 4, gps[1], "EW")):
            a = abs(v)
            ifd[ref] = names[v < 0]
            ifd[tag] = (float(int(a)), float(int(a * 60 % 60)), a * 3600 % 60)
    buf = io.BytesIO()
    image.save(buf, fmt, exif=exif)
    return buf.getvalue()


@pytest.fixture
def conn(config):
    config.ensure_dirs()
    c = db.connect(config.db_path)
    db.migrate(c)
    yield c
    c.close()


def with_media(line, media):
    return line.rstrip("\n") + f",{media}\n"


def export(config, media, files, name="export.zip", header=HEAD_FR, sid=11):
    path = write_zip(config.strava_dir / name,
                     header + with_media(row(sid, DATE, "Bastille", file="activities/11.gpx"), media),
                     {"activities/11.gpx": GPX, **files})
    return path


def extract(config, conn, job=None):
    strava.scan_folder(config, conn)
    return (job or photos.PhotoJob(config)).run(conn)


def rows(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM strava_photos ORDER BY ord")]


# ---------- archive ----------

def test_media_column_is_found_by_its_content():
    line = ["12", "Nom", "", "media/a.jpg|media/b-2.mp4|media/a.jpg"]
    assert strava._media(line) == ("media/a.jpg", "media/b-2.mp4")
    assert strava._media(["12", "media/ est un dossier", "media/../../etc/x.jpg"]) == ()


def test_photos_are_reduced_and_stripped(config, conn):
    add_garmin(conn, 1, START)
    export(config, "media/a.jpg|media/clip.mp4|media/b.png", {
        "media/a.jpg": photo(gps=(45.199, 5.72), taken="2020:11:07 17:00:37", rotate=6),
        "media/clip.mp4": b"video", "media/b.png": photo(size=(300, 200), fmt="PNG"),
        "media.csv": "Nom du fichier multimédia,Légende\nmedia/a.jpg,Au fort\n"})
    assert extract(config, conn) == 2
    a, b = rows(conn)
    assert (a["width"], a["height"]) == (1200, 1600) and a["caption"] == "Au fort"
    assert (b["width"], b["height"]) == (300, 200)                                        # jamais agrandie
    with Image.open(photos.image_path(config, a["id"])) as im:
        assert im.size == (1200, 1600) and not im.getexif()           # position retirée
    with Image.open(photos.image_path(config, a["id"], small=True)) as im:
        assert max(im.size) == 320
    st = photos.status(conn)
    assert (st["photos"], st["activities"], st["with_position"], st["last"]["skipped"]) == (2, 1, 1, 1)
    assert photos.count(conn, 1) == 2


def test_same_photo_is_never_added_twice(config, conn):
    add_garmin(conn, 1, START)
    data = photo()
    export(config, "media/a.jpg", {"media/a.jpg": data})
    job = photos.PhotoJob(config)
    assert extract(config, conn, job) == 1 and extract(config, conn, job) == 0
    # nouvel export, autre nom de fichier, même contenu
    new = export(config, "media/z.jpg", {"media/z.jpg": data}, name="export-2.zip")
    os.utime(new, (2e9, 2e9))
    extract(config, conn, job)
    assert len(rows(conn)) == 1


def test_archive_already_imported_before_this_version(config, conn):
    add_garmin(conn, 1, START)
    export(config, "media/a.jpg", {"media/a.jpg": photo()})
    strava.scan_folder(config, conn)
    strava.scan_folder(config, conn)
    assert photos.PhotoJob(config).run(conn) == 1


def test_batches_resume_and_skip_unreadable_files(config, conn):
    add_garmin(conn, 1, START)
    export(config, "media/a.jpg|media/bad.jpg|media/gone.jpg|media/b.jpg", {
        "media/a.jpg": photo((1, 2, 3)), "media/bad.jpg": b"pas une image", "media/b.jpg": photo((9, 9, 9))})
    ticks = iter(range(0, 1000, 10))
    job = photos.PhotoJob(config, batch_s=15, clock=lambda: next(ticks))
    strava.scan_folder(config, conn)
    added = [job.run(conn) for _ in range(6)]
    assert sum(added) == 2 and added[0] == 1
    last = photos.status(conn)["last"]
    assert (last["photos"], last["skipped"]) == (2, 2)


def test_lost_files_are_rebuilt_with_their_manual_place(config, conn):
    add_garmin(conn, 1, START)
    export(config, "media/a.jpg", {"media/a.jpg": photo()})
    extract(config, conn)
    pid = rows(conn)[0]["id"]
    photos.set_position(conn, pid, 1.5)
    photos.image_path(config, pid).unlink()
    assert photos.PhotoJob(config).run(conn) == 1
    r = rows(conn)
    assert len(r) == 1 and r[0]["id"] == pid and r[0]["manual_km"] == 1.5
    assert photos.image_path(config, pid).exists()


def test_archive_without_photos(config, conn):
    write_zip(config.strava_dir / "e.zip", EN_HEADER + row(11, "Nov 7, 2020, 3:54:37 PM", "Bastille"))
    assert extract(config, conn) == 0
    assert photos.status(conn)["last"]["photos"] == 0


# ---------- EXIF ----------

def test_exif_time_and_position(config):
    from zoneinfo import ZoneInfo
    paris = ZoneInfo("Europe/Paris")
    read = lambda **k: photos.read_exif(Image.open(io.BytesIO(photo(**k))), paris)      # noqa: E731
    assert read(taken="2026:07:01 10:00:00")["taken_utc"] == "2026-07-01T08:00:00Z"
    assert read(taken="2026:07:01 10:00:00", offset="-03:30")["taken_utc"] == "2026-07-01T13:30:00Z"
    got = read(gps=(-33.5, -70.25))
    assert got["lat"] == pytest.approx(-33.5, abs=1e-4) and got["lon"] == pytest.approx(-70.25, abs=1e-4)
    assert read() == {"taken_utc": None, "lat": None, "lon": None}
    assert read(taken="0000:00:00 00:00:00")["taken_utc"] is None


# ---------- place sur le tracé ----------

T0 = datetime(2026, 7, 1, 8, tzinfo=UTC).timestamp()


def out_and_back():
    """Aller-retour de 2 × 1 km plein nord, 1 point toutes les 10 s."""
    up = np.linspace(0, 1, 51)
    along = np.concatenate([up, up[-2::-1]])
    t = T0 + np.arange(along.size) * 10.0
    return t, np.arange(along.size) * 0.02, 45.0 + along / 111.195, np.full(along.size, 5.0)


def test_place_by_position_time_and_hand():
    s = out_and_back()
    halfway = 45.0 + 0.5 / 111.195
    utc = lambda sec: datetime.fromtimestamp(T0 + sec, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")   # noqa: E731
    assert photos.place({"lat": halfway, "lon": 5.0}, *s) == (25, "gps")
    # même endroit au retour : l'heure départage
    assert photos.place({"lat": halfway, "lon": 5.0, "taken_utc": utc(750)}, *s) == (75, "gps")
    assert photos.place({"taken_utc": utc(300)}, *s) == (30, "time")
    assert photos.place({"taken_utc": utc(-60)}, *s) == (0, "time")
    assert photos.place({"taken_utc": utc(-4000)}, *s) is None                # prise un autre moment
    assert photos.place({"lat": 46.0, "lon": 5.0}, *s) is None                # loin du parcours
    assert photos.place({"lat": halfway, "lon": 5.0, "manual_km": 1.9}, *s) == (95, "manual")
    assert photos.place({}, *s) is None


def test_photos_of_an_activity_follow_the_track(config, conn):
    export(config, "media/late.jpg|media/none.jpg|media/early.jpg", {
        "media/late.jpg": photo((1, 1, 1), gps=(45.2079, 5.72)), "media/none.jpg": photo((2, 2, 2)),
        "media/early.jpg": photo((3, 3, 3), taken="2020:11:07 16:54:40")})
    extract(config, conn)
    act = conn.execute("SELECT activity_id FROM strava_activities").fetchone()[0]
    processing.parse_pending(config, conn, workers=1)
    got = photos.of_activity(config, conn, act)
    assert [p["placed"] for p in got] == ["time", "gps", None]
    assert got[0]["km"] == pytest.approx(0, abs=0.05) and got[1]["km"] == pytest.approx(2.0, abs=0.05)
