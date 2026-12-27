"""Synchro Garmin en panne : alerte, plan gardé, bilan retenu puis envoyé."""
import dataclasses
from datetime import date, datetime, timedelta

import pytest

from app import coach, coach_live, coach_notify, coach_review, settings, sync_health
from app.scheduler import DailyScheduler
from tests.test_coach_review import SUNDAY, conn, live  # noqa: F401

TZ = "Europe/Paris"


def log_run(conn, day, status, kind="garmin-auto", hour=4):  # noqa: F811
    with conn:
        conn.execute("INSERT INTO sync_runs (kind, started_at, finished_at, status) VALUES (?, ?, ?, ?)",
                     (kind, f"{day}T{hour:02d}:00:00Z", f"{day}T{hour:02d}:05:00Z", status))


class Account:
    def is_configured(self):
        return True


class Sync:
    """Synchro qui échoue tant que broken est vrai, et le note dans le journal."""
    running = False
    retry_useful = False
    auth_failed = True

    def __init__(self, conn):  # noqa: F811
        self.conn, self.broken, self.day = conn, True, None

    def run(self, **kw):
        log_run(self.conn, self.day, "error" if self.broken else "ok")
        if self.broken:
            raise RuntimeError("401")


def test_outage_reads_the_log(live):  # noqa: F811
    assert sync_health.outage(live, TZ) is None                     # aucune synchro
    log_run(live, "2026-11-01", "error")
    assert sync_health.outage(live, TZ) is None                     # jamais réussie : pas une panne
    log_run(live, "2026-11-02", "ok")
    assert sync_health.outage(live, TZ) is None
    log_run(live, "2026-11-04", "error", kind="recalcul")           # calcul local : pas Garmin
    assert sync_health.outage(live, TZ) is None
    log_run(live, "2026-11-05", "error")
    log_run(live, "2026-11-06", "error")
    assert sync_health.outage(live, TZ) == {"known": date(2026, 11, 2), "since": date(2026, 11, 5)}
    settings.update(live, "garmin_sync", {"enabled": False})
    assert sync_health.outage(live, TZ) is None
    settings.update(live, "garmin_sync", {"enabled": True})
    settings.set_state(live, "garmin_left_at", "2026-11-06T20:00:00Z")      # compte retiré exprès
    assert sync_health.outage(live, TZ) is None


def test_plan_is_kept_while_runs_are_missing(config, live):  # noqa: F811
    """Trois semaines sans synchro : même plan que le lundi connu, ni reprise ni bilan figé."""
    known = date(2026, 11, 2)
    log_run(live, known, "ok")
    expected = {w["monday"]: w["target_load"] for w in
                coach_live.Coach(config, live, known).week_plan(known)["weeks"]}
    later = known + timedelta(weeks=3)
    lost = coach_live.Coach(config, live, later).week_plan(later)
    assert lost["rebuilt"]                                          # sans la panne : décrochage
    live.execute("DELETE FROM coach_reviews")
    log_run(live, "2026-11-04", "error")
    co = coach_live.Coach(config, live, later, synced_today=True)
    plan = co.week_plan(later)
    assert plan["held"] and not plan["rebuilt"]
    assert plan["weeks"][0]["target_load"] == expected[later.isoformat()]
    assert co.review(known, live) is None and coach_review.all_reviews(live) == {}
    assert co.week_view(later)["planned"]["sessions"] >= 1 and co.plan_today()["held"]
    assert co.record_predictions(live) >= 0
    race = co.cal["upcoming"][0]
    late = [r["week"] for r in coach.predictions(live, race["id"])
            if r["week"] == later.isoformat()]
    assert late == []
    log_run(live, later, "ok")
    assert "held" not in coach_live.Coach(config, live, later).week_plan(later)


@pytest.fixture
def sched(config, live, monkeypatch):  # noqa: F811
    sent = []
    monkeypatch.setattr(coach_notify, "send",
                        lambda c, title, text, click=None, tags=None: sent.append((title, text)))
    log_run(live, "2026-11-07", "ok")
    sync = Sync(live)
    s = DailyScheduler(dataclasses.replace(config, ntfy_url="https://ntfy.example/x"), sync, Account())
    return s, sync, sent


def test_alert_once_then_weekly(sched):
    s, sync, sent = sched
    for k in range(9):
        now = datetime(2026, 11, 9, 5) + timedelta(days=k)
        sync.day = now.date().isoformat()
        assert s.tick(now)
        assert len(sent) == (1 if k < 7 else 2)
    assert "en panne" in sent[0][0] and "reconnecte" in sent[0][1] and "07/11" in sent[0][1]


def test_no_alert_while_a_retry_is_expected(sched):
    s, sync, sent = sched
    sync.retry_useful, sync.day = True, "2026-11-09"
    s.tick(datetime(2026, 11, 9, 5))
    assert sent == []


def test_review_waits_for_the_sync(sched, live):  # noqa: F811
    s, sync, sent = sched
    sync.day = SUNDAY.isoformat()
    assert not s.sunday_review(datetime(2026, 11, 8, 19, 5))
    assert [t for t, _ in sent] == ["Fitness Trend : synchro Garmin en panne"]       # pas de bilan faux
    sync.broken, sync.day = False, "2026-11-10"
    assert s.tick(datetime(2026, 11, 10, 5))
    assert len(sent) == 2 and sent[1][0].startswith("Bilan : ")
    assert s.tick(datetime(2026, 11, 11, 5)) and len(sent) == 2


def test_weekly_predictions_wait_too(sched, live):  # noqa: F811
    s, sync, _ = sched
    log_run(live, "2026-11-09", "error")
    settings.set_state(live, "garmin_last_auto_day", "2026-11-09")
    assert s.weekly(datetime(2026, 11, 9, 6)) == 0
    assert settings.get_state(live, "tracked_last_week") is None
