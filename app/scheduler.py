"""
Synchro Garmin quotidienne et dossier Strava surveillé, dans le conteneur.

Toutes les minutes, le planificateur regarde si la synchro du jour est due : synchro
activée, heure réglée atteinte, pas encore lancée aujourd'hui, compte Garmin
connecté. Un conteneur redémarré après l'heure prévue rattrape donc la synchro du jour.
Une synchro en échec pour une cause passagère (réseau, Garmin indisponible) est retentée quelques
fois dans la journée, de plus en plus espacées ; jamais après un refus de connexion.

Chaque semaine, une fois la synchro du jour faite (ou s'il n'y en a pas), la prédiction de chaque
course suivie est enregistrée avec la forme du dimanche soir (tracked.py).

Le dimanche soir, à l'heure réglée dans l'admin, une synchro rapporte les sorties du jour puis le
bilan de la semaine du coach part par ntfy (coach_notify.py), une fois par semaine.

Chaque jour, la synchro passée, la base et les fichiers d'origine sont sauvegardés (backup.py) ; un
échec est signalé par ntfy, s'il est configuré.

Une synchro Garmin en panne (refus de connexion, ou plus de nouvel essai dans la journée) est
signalée par ntfy ; prédictions et bilan attendent alors son retour (sync_health.py).

La météo des sorties qui n'en ont pas encore est complétée par petits lots (weather.py),
comme les noms des sommets du survol 3D (summits.py) et les photos de l'archive Strava (photos.py).
"""
import logging
import threading
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import (
    coach_live,
    coach_notify,
    coach_plan,
    coach_reliability,
    db,
    settings,
    strava,
    sync_health,
    tracked,
)

log = logging.getLogger("scheduler")


RETRY_DELAYS_MIN = (30, 60, 120, 240)    # nouveaux essais après un échec passager


def pending_retry(conn, today: date) -> dict | None:
    """Nouvel essai prévu aujourd'hui après une synchro automatique en échec : {day, failures, next}."""
    retry = settings.get_state(conn, "garmin_auto_retry")
    return retry if retry and retry["day"] == today.isoformat() else None


def synced_today(conn, today: date) -> bool:
    """La synchro automatique du jour est passée, et aucun nouvel essai n'est attendu : les sorties
    de la veille sont là (ou n'arriveront pas aujourd'hui)."""
    return (settings.get_state(conn, "garmin_last_auto_day") == today.isoformat()
            and pending_retry(conn, today) is None)


def is_due(now_local: datetime, cfg: dict, last_auto_day: str | None) -> bool:
    return (cfg["enabled"] and now_local.hour >= cfg["hour"]
            and last_auto_day != now_local.date().isoformat())


class DailyScheduler:
    def __init__(self, config, sync, account, interval_s=60, backup=None, weather=None, forecast=None,
                 summits=None, photos=None, library=None):
        self.config = config
        self.sync = sync
        self.account = account
        self.interval_s = interval_s
        self.backup = backup
        self.weather = weather
        self.forecast = forecast
        self.summits = summits
        self.photos = photos
        self.library = library
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        self._thread = threading.Thread(target=self._loop, daemon=True, name="scheduler")
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def _loop(self):
        while not self._stop.wait(self.interval_s):
            for job in (self.scan_strava, self.tick, self.weekly, self.sunday_review,
                        self.daily_backup, self.fill_weather, self.fill_summits, self.fill_photos):
                try:
                    job()
                except Exception:
                    log.exception("Planificateur : erreur")

    def scan_strava(self) -> list[dict]:
        """Importe un export Strava déposé dans le dossier surveillé, puis lit les traces
        des sorties importées et calcule leur D+ (sans appel à Garmin)."""
        if self.sync.running:
            return []   # la synchro en cours écrit dans la base : on repassera dans une minute
        conn = db.connect(self.config.db_path)
        try:
            results = strava.scan_folder(self.config, conn)
        finally:
            conn.close()
        if any(r["status"] == "ok" for r in results):
            try:
                self.sync.run(kind="strava", local_only=True)
            except Exception:
                pass  # déjà journalisée et enregistrée dans sync_runs
        return results

    def tick(self, now=None) -> bool:
        """Lance la synchro du jour si elle est due. Retourne True si elle a été lancée."""
        now = now or datetime.now(ZoneInfo(self.config.timezone))
        conn = db.connect(self.config.db_path)
        try:
            cfg = settings.get(conn, "garmin_sync")
            retry = pending_retry(conn, now.date())
            due = (is_due(now, cfg, settings.get_state(conn, "garmin_last_auto_day"))
                   or (cfg["enabled"] and retry and datetime.fromisoformat(retry["next"]) <= now))
            if not due or not self.account.is_configured() or self.sync.running:
                return False
            # noté avant de lancer : une synchro en échec n'est pas relancée en boucle
            settings.set_state(conn, "garmin_last_auto_day", now.date().isoformat())
            settings.set_state(conn, "garmin_auto_retry", None)
        finally:
            conn.close()
        log.info("Synchro Garmin quotidienne%s", " (nouvel essai)" if retry else "")
        failed = False
        try:
            self.sync.run(kind="garmin-auto")
        except Exception:
            failed = True  # déjà journalisée et enregistrée dans sync_runs
        conn = db.connect(self.config.db_path)
        try:
            failures = (retry["failures"] if retry else 0) + 1
            if failed and self.sync.retry_useful and failures <= len(RETRY_DELAYS_MIN):
                at = now + timedelta(minutes=RETRY_DELAYS_MIN[failures - 1])
                if at.date() == now.date():
                    settings.set_state(conn, "garmin_auto_retry",
                                       {"day": now.date().isoformat(), "failures": failures,
                                        "next": at.isoformat()})
                    log.info("Synchro Garmin en échec : nouvel essai à %s", at.strftime("%H:%M"))
            if failed and pending_retry(conn, now.date()) is None:
                self._alert_outage(conn, now.date())
            linked = tracked.link_races(self.config, conn, now.date())     # courses suivies courues
        finally:
            conn.close()
        if linked:
            log.info("Courses suivies : %d course(s) reliée(s) à leur sortie", linked)
        if not failed:
            self._send_waiting_review(now.date())
        return True

    def _alert_outage(self, conn, today: date) -> bool:
        """Prévient par ntfy que la synchro est en panne : une fois, puis un rappel par semaine."""
        broken = sync_health.outage(conn, self.config.timezone)
        if not broken or not self.config.ntfy_url or not sync_health.alert_due(conn, broken, today):
            return False
        title, text = sync_health.alert_message(broken, getattr(self.sync, "auth_failed", False))
        base = settings.get(conn, "notifications")["public_url"]
        try:
            coach_notify.send(self.config, title, text, f"{base}/admin" if base else None, tags="warning")
        except coach_notify.NotifyError as e:
            log.warning("Panne de synchro non signalée : %s", e)
            return False
        sync_health.alerted(conn, broken, today)
        return True

    def _send_waiting_review(self, today: date) -> bool:
        """Bilan du dimanche retenu par une panne : envoyé au retour de la synchro, sauf s'il a plus
        d'une semaine."""
        conn = db.connect(self.config.db_path)
        try:
            week = settings.get_state(conn, "coach_review_waiting")
            if not week:
                return False
            settings.set_state(conn, "coach_review_waiting", None)
            monday = date.fromisoformat(week)
            if not self.config.ntfy_url or coach_plan.monday(today) - monday > timedelta(days=7):
                return False
            ctx = coach_live.Coach(self.config, conn, today, None, True)
            return coach_notify.notify_review(self.config, ctx, monday + timedelta(days=6),
                                              settings.get(conn, "notifications"))
        except coach_notify.NotifyError as e:
            log.warning("Bilan retenu, non envoyé : %s", e)
            return False
        finally:
            conn.close()

    def _day_ready(self, conn, now) -> bool:
        """Heure de la synchro passée, et synchro du jour faite (ou aucune à attendre)."""
        cfg = settings.get(conn, "garmin_sync")
        return now.hour >= cfg["hour"] and (not cfg["enabled"] or not self.account.is_configured()
                                            or synced_today(conn, now.date()))

    def daily_backup(self, now=None) -> bool:
        """Sauvegarde du jour, après la synchro. Retourne True si elle a été lancée."""
        if self.backup is None or self.sync.running or self.backup.running:
            return False
        now = now or datetime.now(ZoneInfo(self.config.timezone))
        conn = db.connect(self.config.db_path)
        try:
            day = now.date().isoformat()
            if (not settings.get(conn, "backup")["enabled"] or not self._day_ready(conn, now)
                    or settings.get_state(conn, "backup_last_day") == day):
                return False
            settings.set_state(conn, "backup_last_day", day)    # un échec n'est retenté que le lendemain
        finally:
            conn.close()
        result = self.backup.run(now)
        if not result["ok"] and self.config.ntfy_url:
            try:
                coach_notify.send(self.config, "Fitness Trend : sauvegarde échouée", result["error"],
                                  tags="warning")
            except coach_notify.NotifyError as e:
                log.warning("Sauvegarde échouée non signalée : %s", e)
        return True

    def fill_weather(self) -> int:
        """Un lot de sorties sans météo ; jamais pendant une synchro. Retourne le nombre complété."""
        if self.weather is None or self.sync.running:
            return 0
        conn = db.connect(self.config.db_path)
        try:
            if self.forecast is not None:          # prévisions des prochains jours (forecast.py)
                self.forecast.run(conn)
            return self.weather.run(conn)
        finally:
            conn.close()

    def fill_summits(self) -> int:
        """Quelques carrés de lieux nommés pour le survol 3D ; jamais pendant une synchro."""
        if self.summits is None or self.sync.running:
            return 0
        conn = db.connect(self.config.db_path)
        try:
            return self.summits.run(conn)
        finally:
            conn.close()

    def fill_photos(self) -> int:
        """Un lot de photos de l'archive Strava, puis de la photothèque ; jamais pendant une synchro."""
        if self.photos is None or self.sync.running:
            return 0
        conn = db.connect(self.config.db_path)
        try:
            added = self.photos.run(conn)
            # l'archive d'abord : sans ses photos, rien à chercher
            if self.library is not None and self.photos.progress is None:
                self.library.run(conn)
            return added
        finally:
            conn.close()

    def weekly(self, now=None) -> int:
        """Prédictions de la semaine des courses suivies, une fois par semaine, après la synchro du
        jour (sinon les sorties du dimanche manqueraient). Retourne le nombre enregistré."""
        now = now or datetime.now(ZoneInfo(self.config.timezone))
        week = tracked.week_of(now.date()).isoformat()
        conn = db.connect(self.config.db_path)
        try:
            if settings.get_state(conn, "tracked_last_week") == week or self.sync.running:
                return 0
            if not self._day_ready(conn, now) or sync_health.outage(conn, self.config.timezone):
                return 0        # sorties manquantes : la prédiction attend le retour de la synchro
            done = tracked.record(self.config, conn, now.date())
            # temps prévu le jour J des échéances du coach, avec la fitness projetée par le plan
            co = coach_live.Coach(self.config, conn, now.date(), None, True)
            done += co.record_predictions(conn)
            coach_reliability.record(conn, co.week_plan, coach_plan.monday(now.date()))
            settings.set_state(conn, "tracked_last_week", week)
        finally:
            conn.close()
        if done:
            log.info("Courses suivies : %d prédiction(s) de la semaine enregistrée(s)", done)
        return done

    def sunday_review(self, now=None) -> bool:
        """Bilan du dimanche soir par ntfy, une fois par semaine, après une synchro qui rapporte les
        sorties du jour. Retourne True si une notification est partie."""
        if not self.config.ntfy_url:
            return False
        now = now or datetime.now(ZoneInfo(self.config.timezone))
        week = coach_plan.monday(now.date()).isoformat()
        conn = db.connect(self.config.db_path)
        try:
            cfg = settings.get(conn, "notifications")
            due = coach_notify.is_due(now, cfg, settings.get_state(conn, "coach_review_week"))
            if not due or self.sync.running:
                return False
            # notée avant l'envoi : une notification en échec n'est pas relancée chaque minute
            settings.set_state(conn, "coach_review_week", week)
        finally:
            conn.close()
        if self.account.is_configured():
            try:
                self.sync.run(kind="garmin-auto")
            except Exception:
                pass  # déjà journalisée ; le bilan attend le retour de la synchro
        conn = db.connect(self.config.db_path)
        try:
            if sync_health.outage(conn, self.config.timezone):
                settings.set_state(conn, "coach_review_waiting", week)
                self._alert_outage(conn, now.date())
                return False
            ctx = coach_live.Coach(self.config, conn, now.date(), None, True)
            return coach_notify.notify_review(self.config, ctx, now.date(), cfg)
        except coach_notify.NotifyError as e:
            log.warning("Bilan du dimanche : %s", e)
            return False
        finally:
            conn.close()
