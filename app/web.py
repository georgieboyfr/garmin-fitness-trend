"""
Pages de statistiques (templates Jinja + ECharts), protégées par la session de l'admin.

Les données de chaque page sont calculées côté serveur et insérées dans la page en JSON :
pas d'appel d'API supplémentaire, et rien à mettre en cache côté navigateur.
"""
import hashlib
import json
import logging
import math
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Annotated
from urllib.parse import quote, unquote
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from . import (
    __version__,
    climbs_job,
    coach,
    coach_follow,
    coach_live,
    coach_plan,
    coach_reliability,
    coach_review,
    courses,
    db,
    descent,
    detail,
    endurance,
    estimator,
    explain,
    forecast,
    garmin_account,
    gpx_store,
    hr_speed,
    metrics,
    metrics_job,
    photos,
    physio,
    progress,
    queries,
    race_plan,
    scheduler,
    settings,
    stats,
    stride,
    tracked,
    trail,
    vma_tests,
    watch,
    weather,
)
from .auth import SESSION_COOKIE
from .track_parser import parse_route

log = logging.getLogger("web")

TEMPLATES = Jinja2Templates(directory=Path(__file__).parent / "templates")

# (chemin, libellé, prête) : les pages pas encore prêtes n'apparaissent pas dans le menu
PAGES = [
    ("/", "Accueil", True),
    ("/volume", "Volume", True),
    ("/sorties", "Sorties", True),
    ("/performance", "Performance", True),
    ("/forme", "Forme", True),
    ("/courses", "Courses", True),
    ("/estimateur", "Estimateur", True),
    ("/coach", "Coach", True),
]

router = APIRouter(include_in_schema=False)

# paramètre de version des fichiers statiques : la version publiée, ou en développement l'heure de
# démarrage, pour que le navigateur ne garde pas d'anciens scripts d'une session à l'autre
ASSET_VERSION = __version__ if not __version__.endswith("-dev") else f"dev{int(time.time())}"


def _today(request: Request):
    return datetime.now(ZoneInfo(request.app.state.config.timezone)).date()


def _login_redirect(request: Request):
    """None si la session est valide, sinon la redirection vers la connexion."""
    if request.app.state.auth.check_session(request.cookies.get(SESSION_COOKIE)):
        return None
    return RedirectResponse(f"/admin?next={quote(request.url.path)}", status_code=303)


def render(request: Request, template: str, active: str, **context):
    return TEMPLATES.TemplateResponse(request, template, {
        "version": __version__,
        "asset_version": ASSET_VERSION,
        "nav": [(path, label) for path, label, ready in PAGES if ready],
        "active": active,
        **context,
    })


@router.get("/")
def home(request: Request):
    if (redirect := _login_redirect(request)):
        return redirect
    conn = db.connect(request.app.state.config.db_path)
    try:
        acts = queries.running_activities(conn)
    finally:
        conn.close()
    return render(request, "home.html", "/", data=stats.home(acts, _today(request)))


def _activities(request: Request):
    conn = db.connect(request.app.state.config.db_path)
    try:
        return queries.running_activities(conn)
    finally:
        conn.close()


@router.get("/volume")
def volume(request: Request, terrain: str = "all"):
    if (redirect := _login_redirect(request)):
        return redirect
    if terrain not in stats.TERRAINS:
        terrain = "all"
    acts = stats.filter_terrain(_activities(request), terrain)
    return render(request, "volume.html", "/volume", data=stats.volume(acts, _today(request)),
                  terrain=terrain, terrains=stats.TERRAINS)


PER_PAGE_COOKIE = "per_page"


def _number(value: str):
    """Borne d'un curseur : nombre positif, ou None (curseur en bout de course, pas de filtre)."""
    try:
        v = float(value.replace(",", "."))
    except ValueError:
        return None
    return v if v >= 0 and math.isfinite(v) else None


@router.get("/sorties")
def sorties(request: Request, page: int = 1, year: str = "", terrain: str = "all",
            sort: str = "date", order: str = "desc", q: str = "",
            dmin: str = "", dmax: str = "", gmin: str = "", gmax: str = "", per_page: str = ""):
    if (redirect := _login_redirect(request)):
        return redirect
    acts = _activities(request)
    years = sorted({a["start"].year for a in acts}, reverse=True)
    year_value = int(year) if year.isdigit() and int(year) in years else None
    terrain = terrain if terrain in stats.TERRAINS else "all"
    sort = sort if sort in stats.SORTS else "date"
    order = "asc" if order == "asc" else "desc"
    # nombre de sorties par page : choisi dans la page, sinon le dernier choix (cookie)
    chosen = per_page.isdigit() and int(per_page) in stats.PAGE_SIZES
    size = int(per_page) if chosen else int(request.cookies.get(PER_PAGE_COOKIE, "0") or 0)
    size = size if size in stats.PAGE_SIZES else stats.PER_PAGE
    distance = (_number(dmin), _number(dmax))
    gain = (_number(gmin), _number(gmax))
    data = stats.activity_list(acts, year_value, terrain, sort, order, page, q, distance, gain, size)
    keys = ("dmin", "dmax", "gmin", "gmax")
    bound = {k: "" if v is None else f"{v:g}" for k, v in zip(keys, distance + gain, strict=True)}
    filters = {"year": year_value or "", "terrain": terrain, "sort": sort, "order": order, "q": q, **bound}
    response = render(request, "sorties.html", "/sorties", data=data, years=years, filters=filters,
                      terrains=stats.TERRAINS, bounds=stats.list_bounds(acts), page_sizes=stats.PAGE_SIZES)
    if chosen:
        response.set_cookie(PER_PAGE_COOKIE, str(size), max_age=365 * 86400, httponly=True, samesite="lax")
    return response


@router.get("/performance")
def performance(request: Request, terrain: str = "road", year: str = ""):
    if (redirect := _login_redirect(request)):
        return redirect
    conn = db.connect(request.app.state.config.db_path)
    try:
        efforts = queries.best_efforts(conn)
        climbs = climbs_job.load(conn)
    finally:
        conn.close()
    terrain = terrain if terrain in ("road", "trail") else "road"
    years = sorted({e["year"] for e in efforts}, reverse=True)
    year_value = int(year) if year.isdigit() and int(year) in years else None
    return render(request, "performance.html", "/performance",
                  data=stats.performance(efforts, terrain, year_value), years=years, climbs=climbs)


def _heat(request: Request, conn, today) -> dict:
    """Effet de la chaleur sur la FC (weather.analysis), gardé tant que la base ne change pas."""
    cache = request.app.state.cache
    return cache.get(cache.version(), ("heat", today), lambda: weather.analysis(conn, today))


@router.get("/forme")
def forme(request: Request):
    if (redirect := _login_redirect(request)):
        return redirect
    cfg = request.app.state.config
    conn = db.connect(cfg.db_path)
    today = _today(request)
    try:
        acts = queries.running_activities(conn)
        efforts = queries.best_efforts(conn)
        params = metrics_job.params_of(cfg, conn)
        lthr = params["lthr"]
        trend = hr_speed.SpeedTrend(queries.steady_blocks(conn), lthr)
        lthr_est = metrics_job.lthr_estimate(conn, today)
        training = settings.get(conn, "training")
        latest_vma = vma_tests.latest(vma_tests.all_vmas(acts, efforts, conn, training), today)
        heat = _heat(request, conn, today)
        long_runs, cadence = queries.long_runs_and_stride(conn)
        curves = progress.hr_curves(weather.runs_with_weather(conn), progress.heat_correction(heat["effect"]))
    finally:
        conn.close()
    return render(request, "forme.html", "/forme", data=stats.forme(acts, today, lthr),
                  physio=physio.physiology(efforts, today, lthr_est, params["hr_max"], trend,
                                           latest_vma["kmh"] if latest_vma else None),
                  lthr_used=lthr, zone_labels=metrics.zone_labels(lthr, params["hr_max"]), heat=heat,
                  endurance=endurance.by_year(long_runs), hr_curves=curves,
                  hr_change=progress.hr_change(curves),
                  descents=descent.weekly(acts, today), descent_now=descent.recent(acts, today),
                  stride=stride.analysis(cadence, (today - timedelta(days=365)).isoformat()))


@router.get("/sorties/{activity_id}")
def sortie(request: Request, activity_id: int):
    if (redirect := _login_redirect(request)):
        return redirect
    cfg = request.app.state.config
    conn = db.connect(cfg.db_path)
    try:
        acts = queries.running_activities(conn)
        data = detail.activity_detail(cfg, conn, activity_id, acts, queries.best_efforts(conn))
    finally:
        conn.close()
    if data is not None:
        conn = db.connect(cfg.db_path)
        try:
            data["race_status"] = queries.race_decisions(conn).get(activity_id)
            data["weather"] = weather.of_activity(conn, activity_id)
            data["photos"] = photos.count(conn, activity_id)
            data["climbs"] = climbs_job.of_activity(climbs_job.load(conn), activity_id)
            form, heat = data["form_of_day"]["result"], None
            if form:
                analysis = _heat(request, conn, _today(request))
                heat = weather.explained(analysis, activity_id)
                if data["weather"]:
                    data["weather"]["explained"] = heat
                day = next(a["start"].date() for a in acts if a["id"] == activity_id)
                data["explanation"] = explain.sentence(
                    form, heat, explain.load_context(estimator._daily_load(acts), day),
                    explain.streak_until(analysis["gaps"], activity_id), data["race_status"] == "confirmed")
        finally:
            conn.close()
    if data is None:
        return HTMLResponse(TEMPLATES.get_template("not_found.html").render(
            version=__version__, asset_version=ASSET_VERSION, nav=[
            (path, label) for path, label, ready in PAGES if ready], active=""), status_code=404)
    conn = db.connect(cfg.db_path)
    try:
        # zones du jour de la sortie : FC max et LTHR ont pu changer depuis
        params = metrics_job.params_on(metrics_job.params_of(cfg, conn), metrics_job.history(conn),
                                       data["start"][:10])
    finally:
        conn.close()
    return render(request, "sortie.html", "/sorties", data=data,
                  zone_labels=metrics.zone_labels(params["lthr"], params["hr_max"]))




@router.get("/sorties/{activity_id}/survol")
def flyover_track(request: Request, activity_id: int):
    """Trace du survol 3D : positions lissées, cap de la caméra, allure, FC, altitude et pente."""
    if (error := _session_error(request)):
        return error
    cfg = request.app.state.config
    conn = db.connect(cfg.db_path)
    try:
        data = detail.flyover_data(cfg, conn, activity_id)
    finally:
        conn.close()
    if data is None:
        return JSONResponse({"error": "pas de trace GPS pour cette sortie"}, status_code=404)
    return JSONResponse(data)


@router.get("/sorties/{activity_id}/photos")
def activity_photos(request: Request, activity_id: int):
    """Photos de la sortie et leur place sur le tracé : demandées au clic seulement."""
    if (error := _session_error(request)):
        return error
    cfg = request.app.state.config
    conn = db.connect(cfg.db_path)
    try:
        return JSONResponse({"photos": photos.of_activity(cfg, conn, activity_id)})
    finally:
        conn.close()


@router.get("/photos/{photo_id}.jpg")
def photo_file(request: Request, photo_id: int, small: bool = False):
    if (error := _session_error(request)):
        return error
    path = photos.image_path(request.app.state.config, photo_id, small)
    if not path.exists():
        return JSONResponse({"error": "photo absente"}, status_code=404)
    # le contenu d'un numéro ne change jamais ; cache du navigateur seulement
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=2592000"})


@router.get("/sorties/{activity_id}/estime-reel")
def estimate_vs_actual(request: Request, activity_id: int):
    """Estimateur rejoué sur la trace d'une course réalisée (forme de la veille et d'aujourd'hui),
    écart cumulé au temps réel le long du parcours."""
    if (error := _session_error(request)):
        return error
    cfg = request.app.state.config
    conn = db.connect(cfg.db_path)
    try:
        result = tracked.estimate_vs_actual(cfg, conn, activity_id, _today(request))
    finally:
        conn.close()
    return JSONResponse(result, status_code=400 if "error" in result else 200)

@router.get("/courses")
def courses_page(request: Request):
    if (redirect := _login_redirect(request)):
        return redirect
    cfg = request.app.state.config
    conn = db.connect(cfg.db_path)
    try:
        acts = courses.load_activities(conn)
        data = courses.race_page(cfg, conn, _today(request), acts)
        pending = courses.pending_count(cfg, conn, acts)
        today = _today(request)
        main = coach.calendar(coach.all_races(conn), today)["main"]
        upcoming = None
        if main:
            facts = coach.race_facts(cfg, main, {"params": settings.get(conn, "elevation")})
            upcoming = {"name": main["name"], "date": main["race_date"], "gain_m": facts["gain_m"],
                        "distance_km": (facts["distance_m"] or 0) / 1000, "race_id": main["id"]}
        preps = progress.preparations(data["races"], acts, data["daily"], today, upcoming)
    finally:
        conn.close()
    return render(request, "courses.html", "/courses", data=data, pending=pending, preps=preps)


ESTIMATOR_COOKIE = "estimateur"


def _choice(value: str, cookie: str, allowed, default: int) -> tuple[int, bool]:
    """Réglage choisi dans la page, sinon le dernier choix (cookie), sinon la valeur par défaut ;
    et s'il vient d'être choisi."""
    if value.isdigit() and int(value) in allowed:
        return int(value), True
    return (int(cookie) if cookie.isdigit() and int(cookie) in allowed else default), False


@router.get("/estimateur")
def estimateur(request: Request, distance: str = "", gain: str = "", weeks: str = "", months: str = "",
               gpx: str = ""):
    if (redirect := _login_redirect(request)):
        return redirect
    cfg = request.app.state.config
    cache = request.app.state.cache
    version = cache.version()             # avant de lire les données (cache.py)
    conn = db.connect(cfg.db_path)
    try:
        acts = queries.running_activities(conn)
        efforts = tracked.reference_efforts(queries.best_efforts(conn), conn, acts)
        lthr = metrics_job.params_of(cfg, conn)["lthr"]
        confirmed = {i for i, status in queries.race_decisions(conn).items() if status == "confirmed"}
        elevation_params = settings.get(conn, "elevation")
        factors = tracked.corrections(conn)
        trend = hr_speed.SpeedTrend(queries.steady_blocks(conn), lthr)
    finally:
        conn.close()
    today = _today(request)
    # périodes de la forme (semaines) et du modèle allure-pente (mois), mémorisées dans un cookie
    saved = request.cookies.get(ESTIMATOR_COOKIE, "").split("-") + ["", ""]
    weeks_value, weeks_chosen = _choice(weeks, saved[0], estimator.FORM_WEEKS, estimator.WINDOW_DAYS // 7)
    months_value, months_chosen = _choice(months, saved[1], estimator.MODEL_PERIODS, 12)
    window = weeks_value * 7
    km, gain_m = _number(distance), _number(gain) or 0.0
    model = estimator.grade_pace_model(acts, today, estimator.MODEL_PERIODS[months_value])
    estimate = (estimator.predict_road(efforts, today, km * 1000, gain_m, window_days=window, trend=trend)
                if km else None)
    trail_result, gpx_meta = None, None
    if gpx_store.exists(cfg, gpx):
        gpx_meta = gpx_store.meta(cfg, gpx, stations=True)
        lats, lons, eles, dem_profile = gpx_store.route(cfg, gpx, getattr(request.app.state, "dem", None))
        trail_result = trail.estimate_gpx(lats, lons, eles, acts, efforts, today, window,
                                          estimator.MODEL_PERIODS[months_value],
                                          dem_profile, elevation_params,
                                          gpx_meta["aid_stations"], confirmed, trend)
    estimate = estimator.apply_correction(estimate, factors["road"])
    trail_result = estimator.apply_correction(trail_result, factors["trail"])
    # rejeu sur les courses passées : long, et le même tant que la base ne change pas
    validation = cache.get(version, ("road", window),
                           lambda: estimator.validate_road(acts, efforts, confirmed, window, trend))
    trail_validation = cache.get(version, ("trail", window, months_value), lambda: trail.validate_trail(
        tracked.race_profiles(cfg, acts, confirmed, elevation_params), acts, efforts, confirmed,
        window, estimator.MODEL_PERIODS[months_value], trend))
    if estimate:
        estimate["confidence"] = estimator.confidence(estimate, today, validation["used"])
    if trail_result and not trail_result.get("error"):
        trail_result["confidence"] = estimator.confidence(trail_result, today, trail_validation["total"],
                                                          estimator.longest_moving_s(acts, today))
    tracked_rows = _tracked_overview(cfg, today)
    profile = estimator.current_form(acts, efforts, today, lthr, window)
    slope = estimator.fitness_slope(acts, efforts, today, window)
    fitness = profile["load"]["fitness"] if profile["load"] else None

    def context(result, distance_m, gain):
        """Courses passées les plus proches et effet de la forme pour une estimation."""
        if not result or result.get("error"):
            return None
        return {"nearest": estimator.nearest_races(acts, confirmed, distance_m, gain),
                "scenarios": estimator.form_scenarios(result["realistic_s"], fitness, slope),
                "slope": slope, "fitness": fitness}

    response = render(request, "estimateur.html", "/estimateur",
                      profile=profile,
                      road_context=context(estimate, (km or 0) * 1000, gain_m),
                      trail_context=context(trail_result, trail_result.get("distance_m"),
                                            trail_result.get("gain_m")) if trail_result else None,
                      table=[estimator.apply_correction(r, factors["road"])
                             for r in estimator.road_table(efforts, today, window, trend)],
                      estimate=estimate, factors=factors,
                      validation=validation, trail_validation=trail_validation,
                      weeks=weeks_value, months=months_value, form_weeks=estimator.FORM_WEEKS,
                      personal_exponent=estimator.personal_exponent(efforts, today),
                      model=model, model_table=estimator.model_table(model) if model else [],
                      trail=trail_result, gpx=gpx_meta, gpx_recent=gpx_store.recent(cfg),
                      tracked=tracked_rows, ahead=tracked.ahead_errors(tracked_rows),
                      query={"distance": distance, "gain": gain, "gpx": gpx_meta["id"] if gpx_meta else ""})
    if weeks_chosen or months_chosen:
        response.set_cookie(ESTIMATOR_COOKIE, f"{weeks_value}-{months_value}", max_age=365 * 86400,
                            httponly=True, samesite="lax")
    return response



def _tracked_overview(cfg, today):
    conn = db.connect(cfg.db_path)
    try:
        return tracked.overview(cfg, conn, today)
    finally:
        conn.close()


# ---------- courses suivies ----------

def _session_error(request: Request):
    if not request.app.state.auth.check_session(request.cookies.get(SESSION_COOKIE)):
        return JSONResponse({"detail": "Session expirée : reconnecte-toi."}, status_code=401)
    return None


async def _read_body(request: Request) -> bytes:
    """Corps de la requête, lu dans la boucle d'événements ; la route elle-même est une fonction
    ordinaire, que FastAPI lance dans un thread : ses calculs (plusieurs secondes parfois) ne bloquent
    pas les autres pages. Sans session, rien n'est lu : la route répond 401."""
    if not request.app.state.auth.check_session(request.cookies.get(SESSION_COOKIE)):
        return b""
    return await request.body()


RawBody = Annotated[bytes, Depends(_read_body)]


def _json_or_none(raw: bytes):
    try:
        return json.loads(raw)
    except ValueError:
        return None


def _tracked_values(request: Request, raw: bytes):
    try:
        return tracked.clean(request.app.state.config, json.loads(raw)), None
    except ValueError as e:
        return None, JSONResponse({"detail": str(e) or "Saisie invalide."}, status_code=400)


@router.post("/estimateur/courses")
def tracked_create(request: Request, raw: RawBody):
    """Ajoute une course suivie et rejoue ses prédictions des 12 dernières semaines."""
    if (error := _session_error(request)):
        return error
    values, error = _tracked_values(request, raw)
    if error:
        return error
    cfg = request.app.state.config
    conn = db.connect(cfg.db_path)
    try:
        race_id = tracked.create(conn, values)
        tracked.record(cfg, conn, _today(request), race_ids={race_id}, replay_weeks=tracked.REPLAY_WEEKS,
                       dem=getattr(request.app.state, "dem", None))
    finally:
        conn.close()
    return {"id": race_id}


@router.post("/estimateur/courses/{race_id}")
def tracked_update(request: Request, race_id: int, raw: RawBody):
    if (error := _session_error(request)):
        return error
    values, error = _tracked_values(request, raw)
    if error:
        return error
    cfg = request.app.state.config
    conn = db.connect(cfg.db_path)
    try:
        if tracked.get(conn, race_id) is None:
            return JSONResponse({"detail": "Course inconnue."}, status_code=404)
        if tracked.update(conn, race_id, values):
            tracked.record(cfg, conn, _today(request), race_ids={race_id}, replay_weeks=tracked.REPLAY_WEEKS,
                           dem=getattr(request.app.state, "dem", None))
    finally:
        conn.close()
    return {"id": race_id}


@router.post("/estimateur/courses/{race_id}/supprimer")
def tracked_delete(request: Request, race_id: int):
    if (error := _session_error(request)):
        return error
    conn = db.connect(request.app.state.config.db_path)
    try:
        tracked.delete(conn, race_id)
    finally:
        conn.close()
    return {"deleted": race_id}


@router.get("/estimateur/courses/{race_id}")
def tracked_page(request: Request, race_id: int):
    if (redirect := _login_redirect(request)):
        return redirect
    cfg = request.app.state.config
    today = _today(request)
    conn = db.connect(cfg.db_path)
    try:
        race = tracked.get(conn, race_id)
        if race is None:
            return HTMLResponse(TEMPLATES.get_template("not_found.html").render(
                version=__version__, asset_version=ASSET_VERSION,
                nav=[(path, label) for path, label, ready in PAGES if ready], active=""),
                status_code=404)
        data = tracked.load_data(cfg, conn)
        if tracked.link_races(cfg, conn, today, data):
            race = tracked.get(conn, race_id)
        info = tracked.summary(cfg, conn, race, today)
        candidates = tracked.candidates(conn, race) if info["past"] or info["activity_id"] else []
    finally:
        conn.close()
    context = None
    if info["last"]:
        acts = data["acts"]
        distance_m, gain = race["distance_m"], race["gain_m"]
        if race["gpx_id"] and gpx_store.exists(cfg, race["gpx_id"]):
            lats, lons, eles, dem_profile = gpx_store.route(cfg, race["gpx_id"])
            profile = trail.route_profile(lats, lons, eles, dem_profile, data["params"])
            if profile:
                distance_m, gain = float(profile["distance"][-1]), profile["gain_m"]
        before = date.fromisoformat(race["race_date"]) if race["race_date"] else None
        slope = estimator.fitness_slope(acts, data["efforts"], today)
        last = info["last"]
        context = {"nearest": estimator.nearest_races(acts, data["confirmed"], distance_m or 0, gain or 0,
                                                      before=before),
                   "scenarios": estimator.form_scenarios(last["realistic_s"], last["fitness"], slope),
                   "slope": slope, "fitness": last["fitness"]}
    return render(request, "course_suivie.html", "/estimateur", race=info, predictions=info["predictions"],
                  estimate_context=context, gpx_recent=gpx_store.recent(cfg), candidates=candidates)


@router.post("/estimateur/courses/{race_id}/sortie")
def tracked_link(request: Request, race_id: int, raw: RawBody):
    """Relie à la main la course suivie à une sortie (ou la délie avec null)."""
    if (error := _session_error(request)):
        return error
    try:
        activity_id = json.loads(raw).get("activity_id")
        activity_id = None if activity_id is None else int(activity_id)
    except (ValueError, TypeError, AttributeError):
        return JSONResponse({"detail": "Sortie invalide."}, status_code=400)
    conn = db.connect(request.app.state.config.db_path)
    try:
        race = tracked.get(conn, race_id)
        if race is None:
            return JSONResponse({"detail": "Course inconnue."}, status_code=404)
        if activity_id is not None and activity_id not in {a["id"] for a in tracked.candidates(conn, race)}:
            return JSONResponse({"detail": "Sortie hors des jours de la course."}, status_code=400)
        tracked.set_activity(conn, race_id, activity_id, manual=True)
    finally:
        conn.close()
    return {"id": race_id, "activity_id": activity_id}


# ---------- GPX des courses à estimer ----------

GPX_MAX_BYTES = 20 * 1024 * 1024


@router.post("/estimateur/gpx")
def upload_gpx(request: Request, raw: RawBody):
    """GPX envoyé tel quel par la page (corps de la requête) : vérifié, puis rangé dans data/gpx
    sous l'empreinte de son contenu (le même fichier importé deux fois n'est stocké qu'une fois)."""
    if not request.app.state.auth.check_session(request.cookies.get(SESSION_COOKIE)):
        return JSONResponse({"detail": "Session expirée : reconnecte-toi."}, status_code=401)
    data = raw
    if not data or len(data) > GPX_MAX_BYTES:
        return JSONResponse({"detail": "Fichier vide ou trop gros (20 Mo au plus)."}, status_code=400)
    try:
        lats, lons, eles = parse_route(data)
    except Exception:
        return JSONResponse({"detail": "Ce fichier n'est pas un GPX lisible."}, status_code=400)
    if trail.route_profile(lats, lons, eles) is None:
        return JSONResponse({"detail": "Trace inutilisable : moins de 1 km, ou sans altitude."},
                            status_code=400)
    cfg = request.app.state.config
    gpx_id = hashlib.sha256(data).hexdigest()[:16]
    cfg.gpx_dir.mkdir(parents=True, exist_ok=True)
    (cfg.gpx_dir / f"{gpx_id}.gpx").write_bytes(data)
    name = unquote(request.headers.get("x-filename", "")).rsplit(".", 1)[0][:120] or "Parcours"
    (cfg.gpx_dir / f"{gpx_id}.json").write_text(json.dumps(
        {"name": name, "uploaded_at": datetime.now(UTC).replace(microsecond=0).isoformat()},
        ensure_ascii=False), encoding="utf-8")
    # altitude du MNT, interrogé une fois
    gpx_store.dem_profile(cfg, gpx_id, lats, lons, getattr(request.app.state, "dem", None))
    return {"id": gpx_id}


@router.post("/estimateur/gpx/{gpx_id}/ravitos")
def save_aid_stations(request: Request, gpx_id: str, raw: RawBody):
    """Ravitos d'un parcours (km, nom, arrêt en minutes), enregistrés avec son nom."""
    if not request.app.state.auth.check_session(request.cookies.get(SESSION_COOKIE)):
        return JSONResponse({"detail": "Session expirée : reconnecte-toi."}, status_code=401)
    cfg = request.app.state.config
    if not gpx_store.exists(cfg, gpx_id):
        return JSONResponse({"detail": "Parcours inconnu."}, status_code=404)
    try:
        stations = trail.clean_stations(json.loads(raw))
    except ValueError as e:
        return JSONResponse({"detail": str(e) if str(e).strip() else "Saisie invalide."}, status_code=400)
    path = cfg.gpx_dir / f"{gpx_id}.json"
    meta = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    meta["aid_stations"] = stations
    path.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return {"aid_stations": stations}


# ---------- coach ----------

@router.get("/coach")
def coach_page(request: Request, vue: str = ""):
    if (redirect := _login_redirect(request)):
        return redirect
    cfg = request.app.state.config
    today = _today(request)
    dem = getattr(request.app.state, "dem", None)
    conn = db.connect(cfg.db_path)
    try:
        sync_cfg = settings.get(conn, "garmin_sync")
        synced = not sync_cfg["enabled"] or scheduler.synced_today(conn, today)
        co = coach_live.Coach(cfg, conn, today, dem, synced)
        cal = co.cal
        if vue not in ("semaine", "plan", "echeances", "reglages", "seances"):
            vue = "semaine"
        # temps prévu le jour J, chaque semaine (forme du dimanche soir projetée sur la fitness du
        # plan) ; les courses s'informent entre elles : l'estimation suit la forme, résultats des
        # courses passées compris ; un objectif dont le temps prévu s'écarte durablement (3 semaines
        # de suite à plus de 3 %) est à revoir, avec la dernière course passée comme cause possible
        if vue != "reglages":
            co.record_predictions(conn)
        recent_past = next((r for r in cal["past"]
                            if (today - date.fromisoformat(r["race_date"])).days <= coach.DRIFT_SINCE_DAYS),
                           None)
        for r in cal["upcoming"]:
            r["route"] = tracked._route_label(cfg, r)
            r["predictions"] = coach.predictions(conn, r["id"])
            r["projection"] = r["predictions"][-1] if r["predictions"] else None
            # objectif proposé : le temps prévu à la fin du plan ; verdict de l'objectif du coureur
            r["proposal"] = co.race_day_proposal(r, r["projection"])
            r["target_verdict"] = coach.target_verdict(r.get("target_s"), r["proposal"])
            r["reference_check"] = co.reference_check(r)
            r["target_review"] = coach.target_review(r["predictions"], r.get("target_s"),
                                                     r.get("target_kept_week"))
            if r["target_review"]:
                r["target_review"]["since"] = recent_past["name"] if recent_past else None
        upcoming_tracked = [r for r in co.tracked_races
                            if not r["race_date"] or r["race_date"] >= today.isoformat()]
        effects = co.period_effects() if vue == "reglages" else {}
        plan = week = bilan = next_week = maintenance = reliability = None
        week_races, suggestions, monotony, recalculated = [], [], None, None
        library = co.library() if vue == "seances" else None
        if vue in ("semaine", "plan"):
            # la semaine en cours est celle du plan du lundi (forme et proposition de la veille) :
            # elle ne bouge pas au fil des sorties de la semaine ; le plan affiche la même.
            # Bilan : celui de la semaine en cours le dimanche, sinon celui de la semaine dernière
            # (figé une fois la semaine close) ; ses réponses orientent la semaine qui suit.
            monday_ = coach_plan.monday(today)
            reviewed = monday_ if today.weekday() == 6 else monday_ - timedelta(days=7)
            summary = co.review(reviewed, conn)
            frozen = co.week_plan(monday_)
            # ce que le recalcul du lundi a changé, dit chaque semaine
            recalculated = coach_follow.message(co.review(monday_ - timedelta(days=7)), frozen,
                                                cal["upcoming"])
            if vue == "plan":
                # le dimanche, la semaine suivante tient compte des réponses du bilan du jour
                nxt = co.adjust_for(monday_ + timedelta(days=7)) if reviewed == monday_ else None
                plan = co.held_plan(monday_) or co.plan_on(today, cal["main"], [co.adjust_for(monday_), nxt])
                reliability = coach_reliability.review(
                    coach_reliability.stored(conn), estimator._daily_load(co.data["acts"]),
                    lambda d: tracked.fitness_on(co.data["acts"], d), today)
            if frozen and frozen.get("maintenance"):
                # sans course à venir : maintien de forme, et des distances cohérentes avec la forme
                maintenance = plan if plan and plan.get("maintenance") else frozen
                if vue == "plan":
                    suggestions = coach.race_suggestions(cfg, today, co.data, co.factors, frozen["trail"],
                                                         dem)
            if frozen and frozen["weeks"]:
                if plan and plan["weeks"] and plan["weeks"][0]["monday"] == frozen["weeks"][0]["monday"]:
                    plan["weeks"][0] = frozen["weeks"][0]
                week = watch.annotate(co.week_view(monday_, frozen), watch.sent(conn))
                forecast.annotate(week, forecast.stored(conn, "home"), co.data["acts"],
                                  ZoneInfo(cfg.timezone), datetime.now(UTC))
                monotony = coach_plan.monotony(co.data["acts"], today, frozen["weeks"][0], frozen["rates"])
                # aperçu de la semaine suivante : celle du plan du lundi, et le dimanche celle qui
                # tient compte des réponses du bilan du jour (ce que lundi affichera)
                next_monday = (monday_ + timedelta(days=7)).isoformat()
                nxt_plan = co.week_plan(monday_ + timedelta(days=7)) if today.weekday() == 6 else frozen
                nxt = next((w for w in (nxt_plan or {}).get("weeks", []) if w["monday"] == next_monday), None)
                if nxt:
                    end = (monday_ + timedelta(days=13)).isoformat()
                    next_week = {**nxt, "races": [r for r in cal["upcoming"]
                                                  if next_monday <= r["race_date"] <= end]}
            # seules les courses de la semaine sont mises en avant : ce sont des jours importants
            if week:
                week_races = [r for r in cal["upcoming"] if r["race_date"] <= week["sunday"]]
                for r in week_races:
                    if r["days_left"] == 0:          # course du jour : la fraîcheur du matin
                        r["freshness"] = co.freshness(today)
            if summary:
                answers = co.answers(reviewed)
                bilan = {"summary": summary, "answers": answers, "current": reviewed == monday_,
                         "monday": reviewed.isoformat(),
                         "orientation": coach_review.orientation(answers, summary)}
    finally:
        conn.close()
    return render(request, "coach.html", "/coach", calendar=cal, vue=vue,
                  availability=co.availability, plan=plan, week=week, bilan=bilan,
                  week_races=week_races, next_week=next_week, maintenance=maintenance,
                  descent_now=descent.recent(co.data["acts"], today) if vue == "semaine" else None,
                  recalculated=recalculated, reliability=reliability, outage=co.outage,
                  suggestions=suggestions, monotony=monotony, library=library,
                  next_week_choices=coach_review.NEXT_WEEK, feeling_choices=coach_review.FEELINGS,
                  inferred=co.inferred, availability_saved=co.profile["availability"] is not None,
                  max_sessions=co.profile["max_sessions"], plan_options=co.profile,
                  period_labels=coach_plan.PERIOD_LABELS, levels=coach_plan.LEVELS,
                  default_levels=coach_plan.DEFAULT_LEVEL, effects=effects,
                  orientations=coach_plan.ORIENTATIONS, nuances=coach_plan.NUANCES,
                  habits=co.habits,
                  priorities=coach.PRIORITIES, gpx_recent=gpx_store.recent(cfg), weekdays=coach_plan.WEEKDAYS,
                  tracked_races=upcoming_tracked,
                  today=today.isoformat())


@router.get("/coach/courses/{race_id}")
def coach_race_page(request: Request, race_id: int):
    """Fiche d'une échéance : temps prévu, passages km par km pour un temps au choix (prévu par
    défaut), lien vers l'estimateur complet."""
    if (redirect := _login_redirect(request)):
        return redirect
    cfg = request.app.state.config
    today = _today(request)
    dem = getattr(request.app.state, "dem", None)
    conn = db.connect(cfg.db_path)
    try:
        race = coach.get(conn, race_id)
        if race is None:
            return HTMLResponse(TEMPLATES.get_template("not_found.html").render(
                version=__version__, asset_version=ASSET_VERSION,
                nav=[(path, label) for path, label, ready in PAGES if ready], active=""),
                status_code=404)
        row = coach.calendar([race], today)
        race = (row["upcoming"] or row["past"])[0]
        co = coach_live.Coach(cfg, conn, today, dem, True)
        data = co.data
        predictions = coach.predictions(conn, race_id)
        quantities = settings.get(conn, "fuel")
        sent = watch.sent(conn).get(race["race_date"])
        outlook = forecast.race_weather(conn, race, ZoneInfo(cfg.timezone))
    finally:
        conn.close()
    race["route"] = tracked._route_label(cfg, race)
    race["projection"] = predictions[-1] if predictions else None
    # objectif proposé : le temps prévu à la fin du plan (pas avec la forme du jour), et verdict
    race["proposal"] = co.race_day_proposal(race, race["projection"]) if row["upcoming"] else None
    race["target_verdict"] = coach.target_verdict(race.get("target_s"), race["proposal"])
    splits = coach.race_splits(cfg, race, today, data, dem)
    best = race["proposal"] or race["projection"] or {}
    predicted = best.get("realistic_s")
    choices = [(label, round(v)) for label, v in (
        ("Prévu le jour J", predicted),
        ("Objectif", race.get("target_s")),
        ("Optimiste", best.get("optimistic_s")), ("Prudent", best.get("prudent_s"))) if v]
    if race["gpx_id"]:
        estimator_url = f"/estimateur?gpx={race['gpx_id']}#trail"
    else:
        gain = f"&gain={round(race['gain_m'])}" if race.get("gain_m") else ""
        estimator_url = f"/estimateur?distance={race['distance_m'] / 1000:g}{gain}"
    return render(request, "coach_course.html", "/coach", race=race, splits=splits,
                  target_s=choices[0][1] if choices else None, choices=choices, estimator_url=estimator_url,
                  fuel=race_plan.fuel(splits["legs"], quantities) if splits else [], quantities=quantities,
                  sent=sent, outlook=outlook, hot_c=round(forecast.HOT_C))


@router.post("/coach/ravitaillement")
def coach_fuel(request: Request, raw: RawBody):
    """Quantités par heure du coureur (glucides, eau, eau par forte chaleur) ; null : non renseignée."""
    if (error := _session_error(request)):
        return error
    conn = db.connect(request.app.state.config.db_path)
    try:
        settings.update(conn, "fuel", json.loads(raw))
    except (ValueError, AttributeError, TypeError) as e:
        return JSONResponse({"detail": str(e) or "Quantités invalides."}, status_code=400)
    finally:
        conn.close()
    return {"ok": True}


@router.post("/coach/courses/{race_id}/montre")
def coach_race_watch(request: Request, race_id: int, raw: RawBody):
    """Plan de course dans le calendrier Garmin, le jour de la course, pour le temps visé (target_s) ;
    remove : le retire."""
    if (error := _session_error(request)):
        return error
    try:
        body = json.loads(raw)
        removing = body.get("remove") is True
        target = None if removing else float(body["target_s"])
        if target is not None and not 60 <= target <= 5 * 86400:
            raise ValueError
    except (ValueError, AttributeError, TypeError, KeyError):
        return JSONResponse({"detail": "Temps visé attendu."}, status_code=400)
    cfg, today = request.app.state.config, _today(request)
    dem = getattr(request.app.state, "dem", None)
    conn = db.connect(cfg.db_path)
    try:
        race = coach.get(conn, race_id)
        if race is None:
            return JSONResponse({"detail": "Course inconnue."}, status_code=404)
        day, payload = date.fromisoformat(race["race_date"]), None
        if not removing:
            if day < today:
                return JSONResponse({"detail": "Cette course est passée."}, status_code=400)
            splits = coach.race_splits(cfg, race, today, tracked.load_data(cfg, conn), dem)
            if not splits:
                return JSONResponse({"detail": "Passages indisponibles pour cette course."}, status_code=409)
            outlook = forecast.race_weather(conn, race, ZoneInfo(cfg.timezone))
            payload = race_plan.watch_plan(race["name"], splits["legs"], splits["base_s"], target,
                                           settings.get(conn, "fuel"),
                                           bool(outlook and outlook["temp"] >= forecast.HOT_C))
        return _garmin_send(request, conn, day, {"label": race["name"]}, payload, removing)
    finally:
        conn.close()


@router.post("/coach/choix")
def coach_choice(request: Request, raw: RawBody):
    """Choix entre les deux propositions d'une séance : la seconde (label : celle du coach), ou
    retour à celle du coach (label null)."""
    if (error := _session_error(request)):
        return error
    try:
        body = json.loads(raw)
        day = date.fromisoformat(body.get("date") or "")
        label = body.get("label")
        if label is not None and (not isinstance(label, str) or not label.strip()):
            raise ValueError
    except (ValueError, AttributeError, TypeError):
        return JSONResponse({"error": "Date et séance attendues."}, status_code=400)
    conn = db.connect(request.app.state.config.db_path)
    try:
        coach.save_choice(conn, day, label)
    finally:
        conn.close()
    return {"ok": True}


def _garmin_message(exc) -> tuple[str, int]:
    """Erreur Garmin en une phrase utile, et le code HTTP de la réponse."""
    name = exc.__class__.__name__
    if isinstance(exc, garmin_account.GarminNotConnected):
        return "Compte Garmin non connecté : connecte-le depuis l'admin.", 409
    if garmin_account._is_auth_error(exc):
        return "Garmin demande de te reconnecter : passe par l'admin.", 409
    if "TooManyRequests" in name:
        return "Garmin limite les demandes : réessaie dans quelques minutes.", 429
    return "Garmin n'a pas accepté la demande : réessaie plus tard.", 502


def _garmin_send(request: Request, conn, day: date, session: dict | None, payload: dict | None,
                 removing: bool):
    """Envoi ou retrait dans Garmin, avec une réponse lisible en cas d'échec."""
    account = request.app.state.garmin_account
    try:
        client = account.client()
        if removing:
            watch.remove(conn, client, day)
        else:
            watch.send(conn, client, day, session, payload)
    except Exception as e:
        log.exception("Envoi sur la montre : échec Garmin")
        if garmin_account._is_auth_error(e):
            account.record_error(e)
        else:
            account.invalidate()
        message, status = _garmin_message(e)
        return JSONResponse({"detail": message}, status_code=status)
    return {"ok": True}


@router.post("/coach/montre")
def coach_watch(request: Request, raw: RawBody):
    """Envoie une séance de la semaine dans le calendrier Garmin (ou la renvoie si elle a changé),
    ou la retire (remove). Toujours à la demande : rien ne part tout seul (choix de Greg)."""
    if (error := _session_error(request)):
        return error
    try:
        body = json.loads(raw)
        day = date.fromisoformat(body.get("date") or "")
        removing = body.get("remove") is True
    except (ValueError, AttributeError, TypeError):
        return JSONResponse({"detail": "Date de séance attendue."}, status_code=400)
    cfg, today = request.app.state.config, _today(request)
    conn = db.connect(cfg.db_path)
    try:
        session = None
        if not removing:
            synced = not settings.get(conn, "garmin_sync")["enabled"] or scheduler.synced_today(conn, today)
            co = coach_live.Coach(cfg, conn, today, getattr(request.app.state, "dem", None), synced)
            week = co.week_view(coach_plan.monday(today))
            if week:
                watch.annotate(week, watch.sent(conn))
                session = next((s for s in week["sessions"]
                                if s["date"] == day.isoformat() and s.get("watch")), None)
            if not session:
                return JSONResponse({"detail": "Aucune séance à envoyer ce jour-là : recharge la page."},
                                    status_code=404)
        return _garmin_send(request, conn, day, session, None, removing)
    finally:
        conn.close()


@router.post("/coach/bilan/{monday_}")
def coach_review_answers(request: Request, monday_: str, raw: RawBody):
    """Réponses du bilan d'une semaine (semaine suivante, ressenti) : elles orientent la suivante."""
    if (error := _session_error(request)):
        return error
    try:
        day = date.fromisoformat(monday_)
        if day.weekday() != 0:
            raise ValueError("La semaine doit commencer un lundi.")
        answers = coach_review.clean_answers(json.loads(raw))
    except ValueError as e:
        return JSONResponse({"detail": str(e) or "Saisie invalide."}, status_code=400)
    conn = db.connect(request.app.state.config.db_path)
    try:
        coach_review.save_answers(conn, day, answers)
    finally:
        conn.close()
    return {"saved": True}


def _coach_values(request: Request, raw: bytes):
    try:
        return coach.clean(request.app.state.config, json.loads(raw)), None
    except ValueError as e:
        return None, JSONResponse({"detail": str(e) or "Saisie invalide."}, status_code=400)


@router.post("/coach/courses")
def coach_create(request: Request, raw: RawBody):
    if (error := _session_error(request)):
        return error
    values, error = _coach_values(request, raw)
    if error:
        return error
    conn = db.connect(request.app.state.config.db_path)
    try:
        race_id = coach.create(conn, values)
    finally:
        conn.close()
    return {"id": race_id}


@router.post("/coach/courses/{race_id}")
def coach_update(request: Request, race_id: int, raw: RawBody):
    if (error := _session_error(request)):
        return error
    values, error = _coach_values(request, raw)
    if error:
        return error
    conn = db.connect(request.app.state.config.db_path)
    try:
        if coach.get(conn, race_id) is None:
            return JSONResponse({"detail": "Course inconnue."}, status_code=404)
        coach.update(conn, race_id, values)
    finally:
        conn.close()
    return {"id": race_id}


@router.post("/coach/courses/{race_id}/objectif")
def coach_target(request: Request, race_id: int, raw: RawBody):
    """Objectif accepté (temps proposé) ou modifié ; null le retire."""
    if (error := _session_error(request)):
        return error
    body = _json_or_none(raw)
    if not isinstance(body, dict):
        return JSONResponse({"detail": "Saisie invalide."}, status_code=400)
    target = body.get("target_s")
    if target is not None and (isinstance(target, bool) or not isinstance(target, int | float)
                               or not 0 < target <= tracked.MAX_TARGET_S):
        return JSONResponse({"detail": "Objectif invalide."}, status_code=400)
    conn = db.connect(request.app.state.config.db_path)
    try:
        if coach.get(conn, race_id) is None:
            return JSONResponse({"detail": "Course inconnue."}, status_code=404)
        coach.set_target(conn, race_id, float(target) if target is not None else None)
    finally:
        conn.close()
    return {"id": race_id}


@router.post("/coach/courses/{race_id}/garder")
def coach_keep_target(request: Request, race_id: int):
    """Objectif gardé malgré un écart durable : le coach ne le repropose pas avant 3 nouvelles
    semaines d'écart."""
    if (error := _session_error(request)):
        return error
    conn = db.connect(request.app.state.config.db_path)
    try:
        if coach.get(conn, race_id) is None:
            return JSONResponse({"detail": "Course inconnue."}, status_code=404)
        coach.keep_target(conn, race_id, coach_plan.monday(_today(request)))
    finally:
        conn.close()
    return {"id": race_id}


@router.post("/coach/courses/{race_id}/priorite")
def coach_priority(request: Request, race_id: int, raw: RawBody):
    """Priorité changée, par exemple pour résoudre un conflit du calendrier."""
    if (error := _session_error(request)):
        return error
    body = _json_or_none(raw)
    conn = db.connect(request.app.state.config.db_path)
    try:
        if coach.get(conn, race_id) is None:
            return JSONResponse({"detail": "Course inconnue."}, status_code=404)
        coach.set_priority(conn, race_id, body.get("priority") if isinstance(body, dict) else None)
    except ValueError as e:
        return JSONResponse({"detail": str(e)}, status_code=400)
    finally:
        conn.close()
    return {"id": race_id}


@router.post("/coach/courses/{race_id}/supprimer")
def coach_delete(request: Request, race_id: int):
    if (error := _session_error(request)):
        return error
    conn = db.connect(request.app.state.config.db_path)
    try:
        coach.delete(conn, race_id)
    finally:
        conn.close()
    return {"deleted": race_id}


@router.post("/coach/profil")
def coach_profile(request: Request, raw: RawBody):
    """Disponibilités par jour et habitudes gardées ; null revient à l'historique."""
    if (error := _session_error(request)):
        return error
    try:
        values = coach.clean_profile(json.loads(raw))
    except (ValueError, KeyError, TypeError) as e:
        return JSONResponse({"detail": str(e) or "Saisie invalide."}, status_code=400)
    conn = db.connect(request.app.state.config.db_path)
    try:
        settings.update(conn, "coach", values)
    finally:
        conn.close()
    return {"saved": True}
