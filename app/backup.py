"""
Sauvegarde quotidienne et restauration.

Ce qui ne se reconstruit pas : la base (réglages, coach, courses, décisions, prédictions), et les
fichiers d'origine (FIT, parcours GPX, export Strava). Les séries et les altitudes n'en font pas
partie : elles se recalculent. Les jetons Garmin non plus : ce sont des secrets, une reconnexion
suffit.

- Base : copie cohérente même pendant une écriture (sauvegarde en ligne de SQLite), vérifiée,
  compressée et datée. Sont gardées les 7 dernières, puis une par semaine sur 5 semaines et une par
  mois sur 12 mois.
- Fichiers : copiés une fois, jamais effacés de la sauvegarde.

Dossier : BACKUP_DIR, à monter sur un autre volume ou un autre appareil. Sans lui, la base seule est
copiée dans data/backups : utile après une fausse manœuvre, pas après une panne de disque (les
fichiers d'origine, déjà sur ce disque, n'y sont pas copiés une seconde fois).

Restauration, application arrêtée : python -m app.backup restore [AAAA-MM-JJ]
"""
import gzip
import logging
import os
import re
import shutil
import sqlite3
import threading
from datetime import date, datetime
from pathlib import Path

from . import db, settings

log = logging.getLogger("backup")

KEEP_DAILY, KEEP_WEEKLY, KEEP_MONTHLY = 7, 5, 12
FREE_MARGIN_BYTES = 100 * 1024 * 1024        # place laissée libre sur le disque de sauvegarde
_ARCHIVE_RE = re.compile(r"^trend-(\d{4}-\d{2}-\d{2})\.db\.gz$")


class BackupError(RuntimeError):
    pass


class BackupRunning(RuntimeError):
    pass


# ---------- archives de la base ----------

def archives(folder: Path) -> dict[date, Path]:
    """Copies datées de la base, par jour. Tout autre fichier du dossier est ignoré."""
    out = {}
    if folder.is_dir():
        for p in folder.iterdir():
            m = _ARCHIVE_RE.match(p.name)
            if m:
                try:
                    out[date.fromisoformat(m.group(1))] = p
                except ValueError:
                    continue
    return dict(sorted(out.items()))


def to_keep(days) -> set[date]:
    """Copies à garder : les dernières, puis la première de chaque semaine et de chaque mois récents."""
    days = sorted(days)
    keep = set(days[-KEEP_DAILY:])
    weeks, months = {}, {}
    for d in days:
        weeks.setdefault(d.isocalendar()[:2], d)
        months.setdefault((d.year, d.month), d)
    keep.update(list(weeks.values())[-KEEP_WEEKLY:])
    keep.update(list(months.values())[-KEEP_MONTHLY:])
    return keep


def _check(path: Path) -> int:
    """Vérifie qu'une copie est une base lisible et saine ; retourne sa version."""
    conn = sqlite3.connect(str(path))
    try:
        result = conn.execute("PRAGMA quick_check").fetchone()[0]
        if result != "ok":
            raise BackupError(f"copie de la base abîmée : {result}")
        conn.execute("SELECT COUNT(*) FROM activities").fetchone()
        return db.schema_version(conn)
    except sqlite3.DatabaseError as e:
        raise BackupError(f"copie de la base illisible : {e}") from None
    finally:
        conn.close()


def _snapshot(db_path: Path, target: Path):
    """Copie cohérente de la base dans un fichier unique, sans journal à côté."""
    target.unlink(missing_ok=True)
    source, copy = db.connect(db_path), sqlite3.connect(str(target))
    try:
        source.backup(copy)
        copy.execute("PRAGMA journal_mode=DELETE")
    finally:
        copy.close()
        source.close()


def _write_archive(config, folder: Path, day: date) -> Path:
    local = config.data_dir / "trend-backup.db.part"
    target = folder / f"trend-{day.isoformat()}.db.gz"
    tmp = target.with_name(target.name + ".part")
    try:
        _snapshot(config.db_path, local)
        _check(local)
        with open(local, "rb") as src, open(tmp, "wb") as raw:
            with gzip.GzipFile(filename="", fileobj=raw, mode="wb", compresslevel=6) as dst:
                shutil.copyfileobj(src, dst, 1024 * 1024)
            raw.flush()
            os.fsync(raw.fileno())
        os.replace(tmp, target)
    finally:
        local.unlink(missing_ok=True)
        tmp.unlink(missing_ok=True)
    return target


# ---------- fichiers d'origine ----------

def _folders(config) -> dict[str, Path]:
    return {"fit": config.fit_dir, "gpx": config.gpx_dir, "strava": config.strava_dir}


def _missing(source: Path, target: Path) -> list[tuple[Path, Path]]:
    """Fichiers absents de la copie. Un fichier modifié depuis (ravitos d'un parcours) est recopié ;
    un fichier d'origine vide ne remplace jamais une copie."""
    out = []
    if not source.is_dir():
        return out
    for p in sorted(source.rglob("*")):
        if not p.is_file() or p.name.endswith(".part"):
            continue
        copy, st = target / p.relative_to(source), p.stat()
        if not copy.exists():
            out.append((p, copy))
        elif st.st_size and p.suffix == ".json" and st.st_mtime > copy.stat().st_mtime + 2:
            out.append((p, copy))
    return out


def _copy(pairs):
    for p, copy in pairs:
        copy.parent.mkdir(parents=True, exist_ok=True)
        tmp = copy.with_name(copy.name + ".part")
        try:
            shutil.copyfile(p, tmp)
            os.utime(tmp, ns=(p.stat().st_atime_ns, p.stat().st_mtime_ns))
            os.replace(tmp, copy)
        finally:
            tmp.unlink(missing_ok=True)


# ---------- sauvegarde ----------

def inside_data(config) -> bool:
    return config.backup_path.resolve().is_relative_to(config.data_dir.resolve())


def create(config, day: date) -> dict:
    """Sauvegarde du jour. Une seconde le même jour remplace la première."""
    folder = config.backup_path
    try:
        folder.mkdir(parents=True, exist_ok=True)
        pairs = [] if inside_data(config) else [
            pair for name, source in _folders(config).items() for pair in _missing(source, folder / name)]
        need = config.db_path.stat().st_size + sum(p.stat().st_size for p, _ in pairs) + FREE_MARGIN_BYTES
        free = shutil.disk_usage(folder).free
        if free < need:
            raise BackupError(f"pas assez de place dans {folder} : {free // 2**20} Mo libres, "
                              f"{need // 2**20} Mo nécessaires")
        archive = _write_archive(config, folder, day)
        _copy(pairs)
        found = archives(folder)
        keep = to_keep(found)
        for d, p in found.items():
            if d not in keep:
                p.unlink()
    except OSError as e:
        raise BackupError(f"écriture impossible dans {folder} : {e.strerror or e}") from None
    return {"archive": archive.name, "size": archive.stat().st_size, "files": len(pairs)}


class BackupJob:
    """Sauvegarde lancée par le planificateur ou l'admin, une à la fois ; résultat gardé en base."""

    def __init__(self, config):
        self.config = config
        self._lock = threading.Lock()

    @property
    def running(self) -> bool:
        return self._lock.locked()

    def run(self, now: datetime) -> dict:
        if not self._lock.acquire(blocking=False):
            raise BackupRunning("Une sauvegarde est déjà en cours.")
        try:
            at = now.replace(microsecond=0).isoformat()
            try:
                result = {"at": at, "ok": True, "error": None, **create(self.config, now.date())}
                log.info("Sauvegarde %s : %d fichier(s) copié(s)", result["archive"], result["files"])
            except Exception as e:
                log.exception("Sauvegarde échouée")
                result = {"at": at, "ok": False, "error": str(e) or e.__class__.__name__}
            conn = db.connect(self.config.db_path)
            try:
                settings.set_state(conn, "backup_last", result)
            finally:
                conn.close()
            return result
        finally:
            self._lock.release()

    def status(self) -> dict:
        folder = self.config.backup_path
        conn = db.connect(self.config.db_path)
        try:
            last, cfg = settings.get_state(conn, "backup_last"), settings.get(conn, "backup")
        finally:
            conn.close()
        try:
            found = [{"date": d.isoformat(), "size": p.stat().st_size} for d, p in archives(folder).items()]
        except OSError:
            found = []
        return {"settings": cfg, "running": self.running, "last": last, "folder": str(folder),
                "same_disk": inside_data(self.config), "archives": found[::-1]}


# ---------- restauration ----------

def _forget_missing_files(config, conn) -> dict:
    """La base restaurée peut citer des fichiers absents du disque : FIT remis à télécharger, séries
    remises à lire, altitudes du MNT à redemander ; la prochaine synchro s'en charge."""
    counts = {"fit": 0, "series": 0, "elevation": 0}
    rows = conn.execute(
        "SELECT a.id, a.source, a.fit_status, s.activity_id AS parsed, e.source AS elevation"
        " FROM activities a LEFT JOIN activity_series s ON s.activity_id = a.id"
        " LEFT JOIN activity_elevation e ON e.activity_id = a.id").fetchall()
    for r in rows:
        if (r["source"] == "garmin" and r["fit_status"] == "stored"
                and not (config.fit_dir / f"{r['id']}.fit").exists()):
            conn.execute("UPDATE activities SET fit_status='pending' WHERE id=?", (r["id"],))
            counts["fit"] += 1
        if r["parsed"] and not (config.series_dir / f"{r['id']}.parquet").exists():
            conn.execute("DELETE FROM activity_series WHERE activity_id=?", (r["id"],))
            counts["series"] += 1
        if r["elevation"] == "dem" and not (config.dem_dir / "profiles" / f"{r['id']}.parquet").exists():
            conn.execute("DELETE FROM activity_elevation WHERE activity_id=?", (r["id"],))
            counts["elevation"] += 1
    conn.commit()
    return counts


def restore(config, day: date | None = None, now: datetime | None = None) -> dict:
    """Remet la base d'un jour donné (la dernière par défaut) et les fichiers absents du disque. La
    base en place est mise de côté, jamais effacée. L'application doit être arrêtée."""
    folder = config.backup_path
    found = archives(folder)
    if not found:
        raise BackupError(f"aucune sauvegarde dans {folder}")
    day = day or max(found)
    if day not in found:
        raise BackupError(f"pas de sauvegarde du {day.isoformat()} ; disponibles : "
                          + ", ".join(d.isoformat() for d in found))
    config.ensure_dirs()
    tmp = config.data_dir / "trend-restore.db.part"
    aside = None
    try:
        try:
            with gzip.open(found[day], "rb") as src, open(tmp, "wb") as dst:
                shutil.copyfileobj(src, dst, 1024 * 1024)
        except (OSError, EOFError) as e:
            raise BackupError(f"archive {found[day].name} illisible : {e}") from None
        known = len(db.load_migrations())
        if (version := _check(tmp)) > known:
            raise BackupError(f"sauvegarde en version {version}, plus récente que l'application ({known})")
        if config.db_path.exists():
            stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
            aside = config.db_path.with_name(f"trend-avant-restauration-{stamp}.db")
            for suffix in ("-wal", "-shm", ""):
                old = Path(f"{config.db_path}{suffix}")
                if old.exists():
                    os.replace(old, f"{aside}{suffix}")
        os.replace(tmp, config.db_path)
    finally:
        tmp.unlink(missing_ok=True)
    files = 0
    if not inside_data(config):
        for name, target in _folders(config).items():
            pairs = [(p, copy) for p, copy in _missing(folder / name, target) if not copy.exists()]
            _copy(pairs)
            files += len(pairs)
    conn = db.connect(config.db_path)
    try:
        db.migrate(conn)
        again = _forget_missing_files(config, conn)
    finally:
        conn.close()
    return {"day": day.isoformat(), "files": files, "aside": aside.name if aside else None, "again": again}


def main(argv=None):
    import argparse

    from .config import load_config

    parser = argparse.ArgumentParser(prog="python -m app.backup", description="Sauvegarde de Fitness Trend")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("list", help="sauvegardes disponibles")
    r = sub.add_parser("restore", help="restaurer (application arrêtée)")
    r.add_argument("day", nargs="?", type=date.fromisoformat, help="AAAA-MM-JJ, la dernière par défaut")
    args = parser.parse_args(argv)
    config = load_config()
    try:
        if args.action == "list":
            for d, p in archives(config.backup_path).items():
                print(f"{d.isoformat()}  {p.stat().st_size / 2**20:.1f} Mo")
            return
        out = restore(config, args.day)
    except BackupError as e:
        raise SystemExit(f"Échec : {e}") from None
    print(f"Base du {out['day']} restaurée, {out['files']} fichier(s) remis en place.")
    if out["aside"]:
        print(f"Ancienne base gardée : {out['aside']}")
    if any(out["again"].values()):
        print("À la prochaine synchro : {fit} FIT à télécharger, {series} sortie(s) à relire, "
              "{elevation} altitude(s) à recalculer.".format(**out["again"]))


if __name__ == "__main__":
    main()
