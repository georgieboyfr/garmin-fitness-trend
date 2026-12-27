"""
Synchro Garmin en panne : ce que l'application sait encore, et jusqu'à quand.

La panne se lit dans le journal des synchros : la dernière tentative a échoué, et rien n'a réussi
depuis. Les sorties faites depuis la dernière réussite sont inconnues ; une semaine qui les contient
n'est ni une semaine peu courue, ni un bilan à figer. Le coach garde donc le plan de la dernière
semaine connue, et tout repart à la première synchro réussie.

Sans aucune synchro réussie, sans synchro automatique, ou après une déconnexion volontaire du
compte, ce n'est pas une panne.
"""
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import settings

KINDS = ("garmin", "garmin-auto")
REMIND_DAYS = 7                 # une alerte par panne, puis un rappel par semaine


def _local_day(iso: str, tz: str) -> date:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(ZoneInfo(tz)).date()


def outage(conn, tz: str) -> dict | None:
    """Panne en cours : known (jour de la dernière synchro réussie), since (jour du premier échec) ;
    None si la dernière synchro terminée a réussi."""
    if not settings.get(conn, "garmin_sync")["enabled"]:
        return None
    marks = ",".join("?" * len(KINDS))
    last_ok = conn.execute(
        f"SELECT id, started_at FROM sync_runs WHERE status='ok' AND kind IN ({marks})"
        " ORDER BY id DESC LIMIT 1", KINDS).fetchone()
    if last_ok is None:
        return None
    failed = conn.execute(
        f"SELECT started_at FROM sync_runs WHERE status='error' AND kind IN ({marks}) AND id > ?"
        " AND started_at > ? ORDER BY id LIMIT 1",
        (*KINDS, last_ok["id"], settings.get_state(conn, "garmin_left_at", ""))).fetchone()
    if failed is None:
        return None
    return {"known": _local_day(last_ok["started_at"], tz), "since": _local_day(failed["started_at"], tz)}


def disconnected(conn):
    """Compte déconnecté exprès : les échecs d'avant ne comptent plus comme une panne."""
    settings.set_state(conn, "garmin_left_at", datetime.now(UTC).isoformat(timespec="seconds")
                       .replace("+00:00", "Z"))


def alert_due(conn, broken: dict, today: date) -> bool:
    """Faut-il prévenir ? Oui pour une nouvelle panne, puis une fois par semaine tant qu'elle dure."""
    last = settings.get_state(conn, "garmin_alert")
    return (not last or last["known"] != broken["known"].isoformat()
            or today - date.fromisoformat(last["day"]) >= timedelta(days=REMIND_DAYS))


def alerted(conn, broken: dict, today: date):
    settings.set_state(conn, "garmin_alert", {"known": broken["known"].isoformat(),
                                              "day": today.isoformat()})


def alert_message(broken: dict, auth: bool) -> tuple[str, str]:
    """Titre et texte de l'alerte, sans le détail technique (il est dans l'admin)."""
    todo = ("Garmin refuse la connexion : reconnecte ton compte dans l'admin." if auth
            else "Garmin ne répond pas ou l'analyse a échoué : le détail est dans l'admin.")
    return ("Fitness Trend : synchro Garmin en panne",
            f"{todo} Dernière synchro réussie le {broken['known']:%d/%m}. En attendant, le coach garde "
            "ton plan tel quel et le bilan de la semaine est mis en attente.")
