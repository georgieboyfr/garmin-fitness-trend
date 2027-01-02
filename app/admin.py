"""
Routes de l'admin : session (connexion / déconnexion), compte Garmin, synchro, D+, Strava.

Les actions exigent la session de l'admin ET, hors GET, l'en-tête
X-Requested-With: admin-ui, qu'une page tierce ne peut pas envoyer (protection CSRF).
"""
import logging
import threading
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel

from . import (
    climbs_job,
    coach_notify,
    coach_workouts,
    courses,
    db,
    elevation_job,
    garmin_names,
    metrics_job,
    photo_library,
    photos,
    settings,
    strava,
    sync_health,
    tracked,
    vma_tests,
)
from .auth import SESSION_COOKIE
from .backup import BackupRunning
from .garmin_sync import SyncAlreadyRunning
from .metrics import ZONE_BOUNDS
from .sports import RUNNING_TYPES

log = logging.getLogger("admin")

STATIC_DIR = Path(__file__).parent / "static"
DISABLED = "Administration désactivée : définir ADMIN_PASSWORD_HASH dans .env (voir README)."


def require_admin(request: Request):
    auth = request.app.state.auth
    if not auth.enabled:
        raise HTTPException(403, DISABLED)
    if not auth.check_session(request.cookies.get(SESSION_COOKIE)):
        raise HTTPException(401, "Authentification requise")
    if request.method not in ("GET", "HEAD") and request.headers.get("x-requested-with") != "admin-ui":
        raise HTTPException(403, "En-tête X-Requested-With manquant")


pages = APIRouter(include_in_schema=False)
public = APIRouter(prefix="/admin/api")
protected = APIRouter(prefix="/admin/api", dependencies=[Depends(require_admin)])


@pages.get("/admin")
def admin_page():
    return FileResponse(STATIC_DIR / "admin.html", headers={"Cache-Control": "no-cache"})


@pages.get("/admin/")
def admin_page_slash():
    return RedirectResponse("/admin")


# ---------- session ----------

class LoginBody(BaseModel):
    username: str
    password: str


@public.get("/session")
def session(request: Request):
    auth = request.app.state.auth
    return {"admin_enabled": auth.enabled,
            "authenticated": auth.check_session(request.cookies.get(SESSION_COOKIE))}


@public.post("/login")
def login(body: LoginBody, request: Request, response: Response):
    auth, throttle = request.app.state.auth, request.app.state.login_throttle
    if not auth.enabled:
        raise HTTPException(403, DISABLED)
    client = request.client.host if request.client else "?"
    wait = throttle.retry_after(client)
    if wait:
        raise HTTPException(429, f"Trop d'essais : réessaie dans {wait // 60 + 1} min.",
                            headers={"Retry-After": str(wait)})
    if not auth.verify_password(body.username.strip(), body.password):
        throttle.failure(client)
        log.warning("Connexion admin refusée depuis %s", client)
        raise HTTPException(401, "Identifiant ou mot de passe incorrect")
    throttle.success(client)
    secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    response.set_cookie(SESSION_COOKIE, auth.make_session(), max_age=auth.max_age, httponly=True,
                        samesite="strict", secure=secure, path="/")
    return {"authenticated": True}


@public.post("/logout")
def logout(response: Response):
    response.delete_cookie(SESSION_COOKIE, path="/")
    return {"authenticated": False}


# ---------- compte Garmin ----------

class GarminLoginBody(BaseModel):
    email: str
    password: str
    remember: bool = False


class MfaBody(BaseModel):
    code: str


def _garmin_call(fn, *args):
    try:
        return fn(*args)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    except Exception as e:
        name = e.__class__.__name__
        log.warning("Connexion Garmin refusée : %s: %s", name, e)
        status = 429 if "TooManyRequests" in name else 400
        raise HTTPException(status, f"Garmin a refusé la connexion : {e}") from None


@protected.get("/garmin")
def garmin_status(request: Request):
    return request.app.state.garmin_account.status()


@protected.post("/garmin/login")
def garmin_login(body: GarminLoginBody, request: Request):
    account = request.app.state.garmin_account
    _garmin_call(account.start_login, body.email.strip(), body.password, body.remember)
    return account.status()


@protected.post("/garmin/mfa")
def garmin_mfa(body: MfaBody, request: Request):
    account = request.app.state.garmin_account
    _garmin_call(account.submit_mfa, body.code)
    return account.status()


@protected.post("/garmin/mfa/cancel")
def garmin_mfa_cancel(request: Request):
    account = request.app.state.garmin_account
    account.cancel_login()
    return account.status()


@protected.post("/garmin/logout")
def garmin_logout(request: Request):
    account = request.app.state.garmin_account
    account.logout()
    conn = db.connect(request.app.state.config.db_path)
    try:
        sync_health.disconnected(conn)
    finally:
        conn.close()
    return account.status()


@protected.post("/garmin/forget-password")
def garmin_forget_password(request: Request):
    account = request.app.state.garmin_account
    account.forget_password()
    return account.status()


# ---------- synchro ----------

class SyncBody(BaseModel):
    full_history: bool = False


def _sync_status(request: Request):
    sync = request.app.state.garmin_sync
    conn = db.connect(request.app.state.config.db_path)
    try:
        counts = conn.execute(
            "SELECT COUNT(*) AS total,"
            " COALESCE(SUM(deleted_in_garmin = 0 AND fit_status = 'stored'), 0) AS fit_stored,"
            " COALESCE(SUM(deleted_in_garmin = 0 AND fit_status = 'pending'), 0) AS fit_pending,"
            " COALESCE(SUM(deleted_in_garmin = 0 AND fit_status = 'error'), 0) AS fit_error,"
            " COALESCE(SUM(deleted_in_garmin), 0) AS deleted,"
            " MIN(start_time_local) AS first, MAX(start_time_local) AS last"
            " FROM activities"
        ).fetchone()
        running = conn.execute(
            "SELECT COUNT(*) FROM activities WHERE deleted_in_garmin = 0 AND activity_type IN"
            f" ({','.join('?' * len(RUNNING_TYPES))})", tuple(RUNNING_TYPES),
        ).fetchone()[0]
        runs = conn.execute(
            "SELECT kind, started_at, finished_at, status, summary, error FROM sync_runs"
            " ORDER BY id DESC LIMIT 10"
        ).fetchall()
        return {
            "running": sync.running,
            "progress": sync.progress,
            "settings": settings.get(conn, "garmin_sync"),
            "first_import_done": settings.get_state(conn, "garmin_first_import_done", False),
            "counts": {**dict(counts), "running_activities": running},
            "runs": [dict(r) for r in runs],
        }
    finally:
        conn.close()


@protected.get("/sync")
def sync_status(request: Request):
    return _sync_status(request)


@protected.post("/sync", status_code=202)
def sync_start(body: SyncBody, request: Request):
    if not request.app.state.garmin_account.is_configured():
        raise HTTPException(400, "Compte Garmin non connecté")
    _start_background(request, full_history=body.full_history)
    return _sync_status(request)


def _start_background(request: Request, **run_args):
    sync = request.app.state.garmin_sync
    if sync.running:
        raise HTTPException(409, "Une synchronisation ou un recalcul est déjà en cours")

    def target():
        try:
            sync.run(**run_args)
        except SyncAlreadyRunning:
            pass
        except Exception:
            pass  # journalisée et enregistrée dans sync_runs

    threading.Thread(target=target, daemon=True, name="garmin-sync").start()


@protected.post("/recompute", status_code=202)
def recompute(request: Request):
    """Traitements locaux seulement (après un changement de réglage), sans appel à Garmin."""
    _start_background(request, kind="recalcul", local_only=True)
    return _sync_status(request)


@protected.get("/elevation")
def elevation_status(request: Request):
    conn = db.connect(request.app.state.config.db_path)
    try:
        by_source = conn.execute(
            "SELECT e.source, e.dem_provider, COUNT(*) AS n, ROUND(SUM(e.gain_m)) AS gain_m,"
            " ROUND(SUM(a.garmin_elevation_gain_m)) AS garmin_gain_m"
            " FROM activity_elevation e JOIN activities a ON a.id = e.activity_id"
            " GROUP BY e.source, e.dem_provider ORDER BY n DESC"
        ).fetchall()
        return {
            "settings": settings.get(conn, "elevation"),
            "pending": len(elevation_job.pending_elevation(conn)),
            "by_source": [dict(r) for r in by_source],
            "devices": [dict(r) for r in conn.execute(
                "SELECT d.garmin_product, d.model, d.has_barometer, COUNT(a.id) AS activities"
                " FROM devices d LEFT JOIN activities a ON a.garmin_product = d.garmin_product"
                " GROUP BY d.garmin_product ORDER BY d.garmin_product")],
        }
    finally:
        conn.close()


@protected.post("/elevation/settings")
def elevation_settings(values: dict, request: Request):
    conn = db.connect(request.app.state.config.db_path)
    try:
        return settings.update(conn, "elevation", values)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    finally:
        conn.close()


# ---------- physiologie ----------

@protected.get("/physiology")
def physiology(request: Request):
    cfg = request.app.state.config
    conn = db.connect(cfg.db_path)
    try:
        today = datetime.now().date()
        current = metrics_job.params_of(cfg, conn)
        return {
            "settings": current,
            "env": metrics_job.params_of(cfg),
            "history": metrics_job.history(conn),
            "zones": [round(b * current["lthr"]) for b in ZONE_BOUNDS],
            "last_12_months": metrics_job.lthr_estimate(conn, today),
            "all_time": metrics_job.lthr_estimate(conn, today, days=100 * 365),
        }
    finally:
        conn.close()


@protected.post("/physiology")
def physiology_update(values: dict, request: Request):
    """Règle LTHR, FC max, FC repos ou sexe (None = valeur du .env), puis recalcule les sorties. since
    (AAAA-MM-JJ, facultatif) : les sorties d'avant ce jour gardent les anciennes valeurs."""
    values = dict(values)
    since = values.pop("since", None)
    if "history" in values:
        raise HTTPException(400, "réglage inconnu : history")
    cfg = request.app.state.config
    conn = db.connect(cfg.db_path)
    try:
        metrics_job.set_params(cfg, conn, values, _change_day(since, cfg) if since else None)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    finally:
        conn.close()
    if not request.app.state.garmin_sync.running:
        _start_background(request, kind="recalcul", local_only=True)
    return physiology(request)


def _change_day(value, cfg) -> date:
    try:
        day = date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError("Date attendue au format AAAA-MM-JJ.") from None
    if day > datetime.now(ZoneInfo(cfg.timezone)).date():
        raise ValueError("La date ne peut pas être dans le futur.")
    return day


class ChangeBody(BaseModel):
    until: str


@protected.post("/physiology/oublier")
def physiology_forget(body: ChangeBody, request: Request):
    """Oublie un changement daté, puis recalcule les sorties d'avant."""
    conn = db.connect(request.app.state.config.db_path)
    try:
        metrics_job.forget_change(conn, body.until)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    finally:
        conn.close()
    if not request.app.state.garmin_sync.running:
        _start_background(request, kind="recalcul", local_only=True)
    return physiology(request)


class HrBody(BaseModel):
    keep: bool


@protected.post("/sorties/{activity_id}/fc")
def original_hr(activity_id: int, body: HrBody, request: Request):
    """Garde la FC d'origine d'une sortie, ou la nettoie de nouveau ; recalcule cette sortie."""
    cfg = request.app.state.config
    sync = request.app.state.garmin_sync
    conn = db.connect(cfg.db_path)
    try:
        known = conn.execute("SELECT 1 FROM activity_metrics WHERE activity_id=?", (activity_id,)).fetchone()
        if known is None:
            raise HTTPException(404, "Sortie introuvable ou pas encore analysée.")
        metrics_job.keep_original_hr(conn, activity_id, body.keep)
    finally:
        conn.close()
    try:
        sync.run(kind="recalcul", local_only=True)         # une seule sortie : la page attend le résultat
    except SyncAlreadyRunning:
        pass                                               # la synchro en cours s'en chargera
    return {"activity_id": activity_id, "keep": body.keep}


class ClimbName(BaseModel):
    name: str | None = None


@protected.post("/montees/{climb_id}")
def climb_rename(climb_id: str, body: ClimbName, request: Request):
    conn = db.connect(request.app.state.config.db_path)
    try:
        return {"id": climb_id, "name": climbs_job.rename(conn, climb_id, body.name)}
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    except LookupError as e:
        raise HTTPException(404, str(e)) from None
    finally:
        conn.close()


# ---------- cibles d'entraînement du coach ----------

@protected.get("/training")
def training(request: Request):
    """Méthode de la plage de FC d'endurance et VMA testée, avec la plage qui en découle."""
    cfg = request.app.state.config
    conn = db.connect(cfg.db_path)
    try:
        current = settings.get(conn, "training")
        p = metrics_job.params_of(cfg, conn)
    finally:
        conn.close()
    return {"settings": current,
            "easy_hr": {m: coach_workouts.easy_hr(m, p["hr_max"], p["hr_rest"], p["lthr"])
                        for m in ("karvonen", "fcmax")}}


@protected.post("/training")
def training_update(values: dict, request: Request):
    conn = db.connect(request.app.state.config.db_path)
    try:
        current = settings.get(conn, "training")
        # date du test : celle de la saisie d'une nouvelle VMA, sauf si elle est donnée
        if ("vma_kmh" in values and "vma_date" not in values
                and (values["vma_kmh"] != current["vma_kmh"] or not current.get("vma_date"))):
            values = {**values, "vma_date": datetime.now().date().isoformat() if values["vma_kmh"] else None}
        settings.update(conn, "training", values)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    finally:
        conn.close()
    return training(request)


# ---------- estimateur : calibration ----------

@protected.get("/estimator")
def estimator_calibration(request: Request):
    """Correction proposée (rejeu des courses confirmées) et correction appliquée, par terrain."""
    cfg = request.app.state.config
    conn = db.connect(cfg.db_path)
    try:
        return {"proposed": tracked.proposed_corrections(cfg, conn),
                "applied": settings.get(conn, "estimator"),
                "min_races": tracked.CALIBRATION_MIN}
    finally:
        conn.close()


@protected.post("/estimator")
def estimator_calibration_update(values: dict, request: Request):
    conn = db.connect(request.app.state.config.db_path)
    try:
        settings.update(conn, "estimator", values)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    finally:
        conn.close()
    return estimator_calibration(request)


# ---------- notifications ----------

def _notifications(request: Request) -> dict:
    cfg = request.app.state.config
    conn = db.connect(cfg.db_path)
    try:
        return {"settings": settings.get(conn, "notifications"), "configured": bool(cfg.ntfy_url)}
    finally:
        conn.close()


@protected.get("/notifications")
def notifications(request: Request):
    """Réglages de la notification du bilan du dimanche ; l'adresse ntfy vient du .env."""
    return _notifications(request)


@protected.post("/notifications")
def notifications_update(values: dict, request: Request):
    conn = db.connect(request.app.state.config.db_path)
    try:
        settings.update(conn, "notifications", values)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    finally:
        conn.close()
    return _notifications(request)


@protected.post("/notifications/test")
def notifications_test(request: Request):
    """Notification d'essai, avec le lien vers le bilan si l'adresse publique est réglée."""
    state = _notifications(request)
    try:
        coach_notify.send(request.app.state.config, "Fitness Trend : essai",
                          "Les notifications du bilan du dimanche arrivent bien.",
                          coach_notify.review_link(state["settings"]), tags="running")
    except coach_notify.NotifyError as e:
        raise HTTPException(400, str(e)) from None
    return {"sent": True}


# ---------- sauvegarde ----------

@protected.get("/backup")
def backup_status(request: Request):
    return request.app.state.backup.status()


@protected.post("/backup")
def backup_start(request: Request):
    """Sauvegarde immédiate, en tâche de fond."""
    job = request.app.state.backup
    if job.running:
        raise HTTPException(409, "Une sauvegarde est déjà en cours")
    now = datetime.now(ZoneInfo(request.app.state.config.timezone))

    def target():
        try:
            job.run(now)
        except BackupRunning:
            pass

    threading.Thread(target=target, daemon=True, name="backup").start()
    return {"started": True}


@protected.post("/backup/settings")
def backup_settings(values: dict, request: Request):
    conn = db.connect(request.app.state.config.db_path)
    try:
        settings.update(conn, "backup", values)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    finally:
        conn.close()
    return request.app.state.backup.status()


# ---------- courses ----------

class RaceDecision(BaseModel):
    status: str | None = None


@protected.get("/races")
def races_overview(request: Request):
    conn = db.connect(request.app.state.config.db_path)
    try:
        return courses.overview(request.app.state.config, conn)
    finally:
        conn.close()


@protected.post("/races/settings")
def races_settings(values: dict, request: Request):
    conn = db.connect(request.app.state.config.db_path)
    try:
        settings.update(conn, "races", values)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    finally:
        conn.close()
    return races_overview(request)


@protected.post("/races/{activity_id}")
def races_decide(activity_id: int, body: RaceDecision, request: Request):
    conn = db.connect(request.app.state.config.db_path)
    try:
        courses.decide(conn, activity_id, body.status)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    finally:
        conn.close()
    return {"activity_id": activity_id, "status": body.status}


# ---------- tests de VMA ----------

@protected.get("/vma-tests")
def vma_tests_overview(request: Request):
    conn = db.connect(request.app.state.config.db_path)
    try:
        return courses.vma_overview(conn)
    finally:
        conn.close()


@protected.post("/vma-tests/{activity_id}")
def vma_tests_decide(activity_id: int, body: RaceDecision, request: Request):
    conn = db.connect(request.app.state.config.db_path)
    try:
        vma_tests.decide(conn, activity_id, body.status)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    finally:
        conn.close()
    return {"activity_id": activity_id, "status": body.status}


# ---------- Strava ----------

MAX_UPLOAD_BYTES = 1024 * 1024 * 1024


@protected.get("/strava")
def strava_status(request: Request):
    conn = db.connect(request.app.state.config.db_path)
    try:
        running = tuple(strava.RUNNING_TYPES)
        marks = ",".join("?" * len(running))
        counts = conn.execute(
            "SELECT COUNT(*) AS total,"
            " COALESCE(SUM(activity_id > 0), 0) AS matched,"
            " COALESCE(SUM(activity_id > 0 AND generic_name = 0), 0) AS named,"
            " COALESCE(SUM(activity_id < 0), 0) AS imported,"
            " MAX(start_time_utc) AS last_activity"
            " FROM strava_activities").fetchone()
        unmatched = conn.execute(
            "SELECT start_time_utc, name, activity_type, distance_m FROM strava_activities"
            f" WHERE activity_id IS NULL AND activity_type IN ({marks})"
            " ORDER BY start_time_utc DESC LIMIT 20", running).fetchall()
        # sorties Garmin plus récentes que le dernier export : leur nom Strava viendra au prochain
        waiting = conn.execute(
            "SELECT COUNT(*) FROM activities a WHERE a.source = 'garmin' AND a.deleted_in_garmin = 0"
            " AND a.start_time_utc > COALESCE((SELECT MAX(start_time_utc) FROM strava_activities), '')"
        ).fetchone()[0]
        imports = conn.execute(
            "SELECT filename, kind, status, activities, last_activity_utc, error, imported_at"
            " FROM strava_imports ORDER BY id DESC LIMIT 10").fetchall()
        return {"counts": {**dict(counts), "waiting_next_export": waiting},
                "unmatched_runs": [dict(r) for r in unmatched],
                "imports": [dict(r) for r in imports],
                "photos": {**photos.status(conn), "progress": request.app.state.photos.progress,
                           "library": photo_library.status(request.app.state.photo_library, conn)}}
    finally:
        conn.close()


@protected.post("/strava/upload")
async def strava_upload(request: Request, name: str):
    """Envoi de l'export Strava (zip complet ou activities.csv), corps brut de la requête."""
    cfg = request.app.state.config
    filename = Path(name).name
    if Path(filename).suffix.lower() not in (".zip", ".csv"):
        raise HTTPException(400, "Fichier attendu : l'archive .zip de l'export Strava ou activities.csv")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = cfg.strava_dir / f"{stamp}-{filename}"
    tmp = target.with_name(target.name + ".part")
    size = 0
    try:
        with open(tmp, "wb") as f:
            async for chunk in request.stream():
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(413, "Fichier trop volumineux (1 Go au plus)")
                f.write(chunk)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    tmp.replace(target)

    def process():
        conn = db.connect(cfg.db_path)
        try:
            return strava.import_file(cfg, conn, target)
        finally:
            conn.close()

    result = await run_in_threadpool(process)
    if result["status"] == "ok" and not request.app.state.garmin_sync.running:
        # lecture des traces importées et calcul de leur D+, en tâche de fond
        _start_background(request, kind="strava", local_only=True)
    return {"file": target.name, **result}


# ---------- photos ----------

class PhotoPosition(BaseModel):
    km: float | None = None


@protected.post("/photos/{photo_id}/position")
def photo_position(photo_id: int, body: PhotoPosition, request: Request):
    """Place une photo à la main sur le tracé ; sans km, retour à la place automatique."""
    if body.km is not None and not 0 <= body.km < 1000:
        raise HTTPException(400, "Distance invalide")
    conn = db.connect(request.app.state.config.db_path)
    try:
        if not photos.set_position(conn, photo_id, body.km):
            raise HTTPException(404, "Photo inconnue")
    finally:
        conn.close()
    return {"ok": True}


# ---------- noms dans Garmin ----------

class NameChoice(BaseModel):
    mode: str = "rename"
    ids: list[int] | None = None


@protected.get("/garmin-names")
def garmin_names_status(request: Request):
    conn = db.connect(request.app.state.config.db_path)
    try:
        return {"rows": garmin_names.candidates(conn), "renamed": len(garmin_names.renamed(conn)),
                "task": request.app.state.renamer.state}
    finally:
        conn.close()


@protected.post("/garmin-names", status_code=202)
def garmin_names_start(body: NameChoice, request: Request):
    """Renomme les sorties choisies dans Garmin Connect, ou remet leurs anciens noms."""
    if body.mode not in ("rename", "restore"):
        raise HTTPException(400, "Action inconnue")
    if request.app.state.garmin_sync.running:
        raise HTTPException(409, "Une synchronisation est en cours : réessaie dans un instant")
    if not request.app.state.garmin_account.is_configured():
        raise HTTPException(400, "Compte Garmin non connecté")
    if not request.app.state.renamer.start(body.mode, body.ids):
        raise HTTPException(409, "Un renommage est déjà en cours")
    return garmin_names_status(request)


@protected.post("/garmin-names/stop")
def garmin_names_stop(request: Request):
    request.app.state.renamer.stop()
    return garmin_names_status(request)


@protected.post("/sync/settings")
def sync_settings(values: dict, request: Request):
    conn = db.connect(request.app.state.config.db_path)
    try:
        return settings.update(conn, "garmin_sync", values)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    finally:
        conn.close()
