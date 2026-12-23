import dataclasses
import gzip
import os
import shutil
import time
from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app import backup, coach_notify, db, settings
from app.auth import hash_password
from app.config import load_config
from app.main import create_app
from app.scheduler import DailyScheduler

DAY = date(2026, 3, 10)


@pytest.fixture
def cfg(config, tmp_path):
    """Données d'essai et dossier de sauvegarde à part."""
    c = dataclasses.replace(config, backup_dir=tmp_path / "ailleurs")
    c.ensure_dirs()
    c.gpx_dir.mkdir()
    conn = db.connect(c.db_path)
    db.migrate(conn)
    with conn:
        for i in (1, 2):
            conn.execute("INSERT INTO activities (id, start_time_utc, start_time_local, activity_type,"
                         " fit_status, garmin_name, first_seen_at, updated_at)"
                         " VALUES (?, 'x', '2026-03-01T09:00:00',"
                         " 'running', 'stored', 'Sortie', 'x', 'x')", (i,))
            conn.execute("INSERT INTO activity_series (activity_id, parser_version, status, parsed_at)"
                         " VALUES (?, 1, 'ok', 'x')", (i,))
            (c.fit_dir / f"{i}.fit").write_bytes(b"fit%d" % i)
            (c.series_dir / f"{i}.parquet").write_bytes(b"serie")
    conn.close()
    (c.gpx_dir / "abc.json").write_text("{}")
    (c.strava_dir / "files").mkdir()
    (c.strava_dir / "files" / "9.gpx").write_text("<gpx/>")
    return c


def names(cfg):
    conn = db.connect(cfg.db_path)
    try:
        return [r[0] for r in conn.execute("SELECT garmin_name FROM activities ORDER BY id")]
    finally:
        conn.close()


def test_backup_dir_comes_from_the_environment(tmp_path):
    assert load_config({"DATA_DIR": str(tmp_path)}).backup_path == tmp_path / "backups"
    assert load_config({"DATA_DIR": str(tmp_path), "BACKUP_DIR": "/copie"}).backup_path.name == "copie"


def test_to_keep_thins_out_old_copies():
    days = [DAY - timedelta(days=k) for k in range(800)]
    keep = backup.to_keep(days)
    assert set(days[:7]) <= keep
    assert len(keep) <= backup.KEEP_DAILY + backup.KEEP_WEEKLY + backup.KEEP_MONTHLY
    assert min(keep) == date(2025, 4, 1)                 # 12 mois, le premier jour de chacun
    assert backup.to_keep([]) == set()


def test_thinning_day_after_day_still_leaves_a_year():
    kept = set()
    for k in range(500):                                 # une sauvegarde par jour, tri à chaque fois
        kept = backup.to_keep(kept | {DAY + timedelta(days=k)})
    last = DAY + timedelta(days=499)
    assert (last - min(kept)).days > 320 and len({(d.year, d.month) for d in kept}) == 12


def test_create_copies_database_and_original_files(cfg):
    out = backup.create(cfg, DAY)
    folder = cfg.backup_path
    assert out["archive"] == "trend-2026-03-10.db.gz" and out["files"] == 4
    assert (folder / "fit" / "1.fit").read_bytes() == b"fit1"
    assert (folder / "strava" / "files" / "9.gpx").exists()
    assert not list(folder.rglob("*.part")) and not list(cfg.data_dir.glob("*.part"))
    # rien à recopier ensuite ; un FIT effacé du disque reste dans la sauvegarde
    (cfg.fit_dir / "1.fit").unlink()
    assert backup.create(cfg, DAY + timedelta(days=1))["files"] == 0
    assert (folder / "fit" / "1.fit").exists() and len(backup.archives(folder)) == 2


def test_edited_course_file_is_copied_again_but_originals_are_not(cfg):
    backup.create(cfg, DAY)
    later = time.time() + 60
    (cfg.gpx_dir / "abc.json").write_text('{"aid_stations": []}')
    (cfg.fit_dir / "1.fit").write_bytes(b"")             # fichier abîmé sur le disque
    os.utime(cfg.gpx_dir / "abc.json", (later, later))
    os.utime(cfg.fit_dir / "1.fit", (later, later))
    assert backup.create(cfg, DAY)["files"] == 1
    assert "aid" in (cfg.backup_path / "gpx" / "abc.json").read_text()
    assert (cfg.backup_path / "fit" / "1.fit").read_bytes() == b"fit1"


def test_backup_next_to_the_data_holds_the_database_only(cfg):
    same = dataclasses.replace(cfg, backup_dir=None)
    assert backup.create(same, DAY)["files"] == 0
    assert backup.inside_data(same) and not backup.inside_data(cfg)
    assert [p.name for p in same.backup_path.iterdir()] == ["trend-2026-03-10.db.gz"]


def test_backup_while_the_application_is_writing(cfg):
    conn = db.connect(cfg.db_path)
    conn.execute("BEGIN IMMEDIATE")
    conn.execute("UPDATE activities SET garmin_name='pas encore validé'")
    backup.create(cfg, DAY)
    conn.rollback()
    conn.close()
    backup.restore(cfg)
    assert names(cfg) == ["Sortie", "Sortie"]


def test_old_copies_are_removed_and_other_files_left_alone(cfg):
    cfg.backup_path.mkdir()
    for k in range(1, 40):
        (cfg.backup_path / f"trend-{(DAY - timedelta(days=k)).isoformat()}.db.gz").write_bytes(b"x")
    (cfg.backup_path / "photo.jpg").write_bytes(b"x")
    backup.create(cfg, DAY)
    found = backup.archives(cfg.backup_path)
    assert DAY in found and len(found) < 20 and (cfg.backup_path / "photo.jpg").exists()


def test_not_enough_room_changes_nothing(cfg, monkeypatch):
    monkeypatch.setattr(backup.shutil, "disk_usage", lambda p: shutil._ntuple_diskusage(10, 10, 0))
    with pytest.raises(backup.BackupError, match="pas assez de place"):
        backup.create(cfg, DAY)
    assert backup.archives(cfg.backup_path) == {}


def test_restore_on_an_empty_disk(cfg):
    backup.create(cfg, DAY)
    shutil.rmtree(cfg.data_dir)
    out = backup.restore(cfg)
    assert out["day"] == "2026-03-10" and out["files"] == 4 and out["aside"] is None
    assert names(cfg) == ["Sortie", "Sortie"] and (cfg.fit_dir / "2.fit").read_bytes() == b"fit2"
    # séries perdues (non sauvegardées, recalculables) : à relire à la prochaine synchro
    assert out["again"] == {"fit": 0, "series": 2, "elevation": 0}


def test_restore_keeps_the_current_database_aside(cfg):
    backup.create(cfg, DAY)
    backup.create(cfg, DAY + timedelta(days=1))
    conn = db.connect(cfg.db_path)
    with conn:
        conn.execute("UPDATE activities SET garmin_name='fausse manœuvre'")
    conn.close()
    out = backup.restore(cfg, DAY)
    assert names(cfg) == ["Sortie", "Sortie"] and out["again"] == {"fit": 0, "series": 0, "elevation": 0}
    old = db.connect(cfg.data_dir / out["aside"])
    assert old.execute("SELECT garmin_name FROM activities").fetchone()[0] == "fausse manœuvre"
    old.close()


def test_restore_without_fits_asks_garmin_again(cfg):
    same = dataclasses.replace(cfg, backup_dir=None)
    backup.create(same, DAY)
    shutil.rmtree(cfg.fit_dir)
    assert backup.restore(same)["again"]["fit"] == 2


def test_restore_refuses_a_broken_or_unknown_archive(cfg):
    with pytest.raises(backup.BackupError, match="aucune sauvegarde"):
        backup.restore(cfg)
    backup.create(cfg, DAY)
    with pytest.raises(backup.BackupError, match="pas de sauvegarde du"):
        backup.restore(cfg, date(2020, 1, 1))
    archive = cfg.backup_path / "trend-2026-03-10.db.gz"
    for broken in (archive.read_bytes()[:200], gzip.compress(b"pas une base" * 500)):
        archive.write_bytes(broken)
        with pytest.raises(backup.BackupError):
            backup.restore(cfg)
    assert names(cfg) == ["Sortie", "Sortie"]            # la base en place n'a pas bougé


# ---------- planificateur et admin ----------

class FakeSync:
    running = False


class FakeAccount:
    def __init__(self, configured):
        self.configured = configured

    def is_configured(self):
        return self.configured


def test_scheduler_backs_up_once_a_day_after_the_sync(cfg):
    account = FakeAccount(True)
    sched = DailyScheduler(cfg, FakeSync(), account, backup=backup.BackupJob(cfg))
    at = datetime(2026, 3, 10, 5, 0)
    assert not sched.daily_backup(at)                    # synchro du jour pas encore passée
    conn = db.connect(cfg.db_path)
    settings.set_state(conn, "garmin_last_auto_day", "2026-03-10")
    assert not sched.daily_backup(datetime(2026, 3, 10, 3, 0))
    assert sched.daily_backup(at) and not sched.daily_backup(at + timedelta(hours=1))
    assert settings.get_state(conn, "backup_last")["ok"]
    account.configured = False                           # sans compte Garmin, rien à attendre
    assert sched.daily_backup(at + timedelta(days=1))
    settings.update(conn, "backup", {"enabled": False})
    assert not sched.daily_backup(at + timedelta(days=2))
    conn.close()


def test_failed_backup_is_reported(cfg, monkeypatch):
    sent = []
    monkeypatch.setattr(coach_notify, "send", lambda c, title, text, **k: sent.append((title, text)))
    blocked = cfg.data_dir / "fichier"
    blocked.write_text("pas un dossier")
    broken = dataclasses.replace(cfg, backup_dir=blocked / "x", ntfy_url="https://ntfy.example/s")
    job = backup.BackupJob(broken)
    assert DailyScheduler(broken, FakeSync(), FakeAccount(False), backup=job).daily_backup(
        datetime(2026, 3, 10, 5, 0))
    assert len(sent) == 1 and "échouée" in sent[0][0]
    status = job.status()
    assert not status["last"]["ok"] and status["last"]["error"] and not status["running"]


def test_admin_backup(cfg):
    c = dataclasses.replace(cfg, admin_user="greg", admin_password_hash=hash_password("mot-de-passe-admin"))
    ui = {"X-Requested-With": "admin-ui"}
    with TestClient(create_app(c, start_scheduler=False)) as client:
        assert client.get("/admin/api/backup").status_code == 401
        client.post("/admin/api/login", json={"username": "greg", "password": "mot-de-passe-admin"})
        assert client.get("/admin/api/backup").json()["last"] is None
        assert client.post("/admin/api/backup").status_code == 403           # sans l'en-tête de l'admin
        assert client.post("/admin/api/backup", headers=ui).status_code == 200
        for _ in range(100):
            st = client.get("/admin/api/backup").json()
            if st["last"] and not st["running"]:
                break
            time.sleep(0.05)
        assert st["last"]["ok"] and len(st["archives"]) == 1 and not st["same_disk"]
        assert client.post("/admin/api/backup/settings", headers=ui, json={"enabled": 1}).status_code == 400
        r = client.post("/admin/api/backup/settings", headers=ui, json={"enabled": False})
        assert r.json()["settings"] == {"enabled": False}
