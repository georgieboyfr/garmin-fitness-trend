"""Le plan suit ce que le coureur fait vraiment : décrochage, allégée méritée, rotation, rythme réel."""
from datetime import date, datetime, timedelta

import pytest

from app import coach, coach_follow, coach_live, coach_notify, db, queries, settings, tracked
from app import coach_plan as cp

START = date(2026, 9, 7)                   # lundi, départ du plan
WEEK = timedelta(weeks=1)
RACE = {"name": "10 km", "race_date": (START + timedelta(weeks=14, days=6)).isoformat(), "gpx_id": None,
        "distance_m": 10000, "gain_m": 0, "duration_s": 2700, "priority": "A"}
DAYS = [{"weekday": d, "status": "oui" if m else "non", "max_min": m, "usual_min": m, "every": None}
        for d, m in enumerate([0, 60, 0, 60, 60, 0, 120])]


def run(day, hrss, minutes, hard=0.0, id_=None, km=None):
    t = minutes * 60
    return {"id": id_ or day.toordinal(), "start": datetime(day.year, day.month, day.day, 8), "hrss": hrss,
            "moving_duration_s": t, "distance_km": km or minutes / 6, "gain_m": 20, "terrain": "road",
            "zone1_s": t * (1 - hard), "zone2_s": 0, "zone3_s": t * hard, "zone4_s": 0, "zone5_s": 0}


def week(monday, scale=1.0):
    return [run(monday + timedelta(days=k), h * scale, m * scale, hard)
            for k, h, m, hard in ((1, 45, 55, 0.0), (3, 55, 50, 0.4), (6, 70, 85, 0.0))]


def history(scale=1.0):
    return [a for w in range(1, 31) for a in week(START - w * WEEK, scale)]


def weeks(*shares, scale=1.0):
    """Semaines du plan courues, en part de la semaine habituelle (0 : aucune sortie)."""
    return history(scale) + [a for i, s in enumerate(shares) if s for a in week(START + i * WEEK, s * scale)]


def plan(week_no, acts, **options):
    return cp.build_plan(RACE, START + week_no * WEEK, acts, DAYS, None, [], {"race_kind": "10k"}, 170,
                         {"start": START, **options})


def key_label(week_):
    return next(s["label"] for s in week_["sessions"] if s.get("key"))


def drop(acts, week_no, **kw):
    return coach_follow.dropout(coach_follow.weeks_run(acts, START + week_no * WEEK, START, **kw))


# ---------- décrochage ----------

@pytest.mark.parametrize("scale", [0.4, 1.0, 2.5])          # petit ou gros volume : mêmes règles
def test_dropout_is_two_low_weeks_in_a_row_relative_to_the_runner(scale):
    assert drop(weeks(1, 1, 1, scale=scale), 3) is None
    assert drop(weeks(1, 0, 1, 0, scale=scale), 4) is None            # jamais deux de suite
    d = drop(weeks(1, 0, 0.3, scale=scale), 3)
    assert d == {"from": START + WEEK, "since": START + 3 * WEEK, "weeks_off": 2, "resume": 1}
    assert drop(weeks(1, 0, 0, 0, 0, scale=scale), 5)["resume"] == 2
    # une fois reparti, le lundi de reconstruction ne bouge plus
    assert drop(weeks(1, 0, 0.3, 1, 1, scale=scale), 5)["since"] == START + 3 * WEEK


def test_race_taper_and_recovery_are_not_a_dropout():
    acts = weeks(1, 0.3, 0, 0.3)
    race = run(START + 2 * WEEK + timedelta(days=6), 60, 100, 0.9, id_=7, km=21.1)
    assert drop(acts, 4)["weeks_off"] == 3
    assert drop(acts + [race], 4, race_ids={7}) is None
    assert drop(weeks(1, 1, 0.3, 0.3), 4, taper=[START + 2 * WEEK, START + 3 * WEEK]) is None


def test_runs_without_load_are_estimated_and_no_history_says_nothing():
    acts = [{**a, "hrss": None} if a["start"].date() >= START else a for a in weeks(1, 1)]
    assert drop(acts, 2) is None                   # sans FC ou pas encore analysées : courues quand même
    assert coach_follow.weeks_run([], START + 3 * WEEK, START) == []


def test_plan_is_rebuilt_with_easy_weeks_then_new_phases():
    before = plan(0, history())
    p = plan(5, weeks(0, 0, 0, 0, 0))
    assert p["rebuilt"] == {"since": (START + 5 * WEEK).isoformat(), "from": START.isoformat(),
                            "weeks_off": 5, "resume": 2}
    assert [w["phase"] for w in p["weeks"][:3]] == ["reprise", "reprise", "foncier"]
    assert not any(s["hard"] for w in p["weeks"][:2] for s in w["sessions"])
    assert before["weeks"][5]["phase"] == "développement"                 # sans décrochage
    assert [w["index"] for w in p["weeks"]] == list(range(6, 16))
    assert p["weeks"][-1]["kind"] == "course"
    assert p["weeks"][0]["minutes"] < before["weeks"][5]["minutes"]
    # la semaine d'après, reprise faite : même reconstruction, une semaine plus loin
    after = plan(6, weeks(0, 0, 0, 0, 0, 0.6))
    assert after["rebuilt"] == p["rebuilt"]
    assert [w["phase"] for w in after["weeks"]] == [w["phase"] for w in p["weeks"][1:]]


def test_rebuilt_plan_leaves_room_before_a_close_race():
    p = plan(12, weeks(*[1] * 10, 0, 0))
    kinds = [(w["phase"], w["kind"]) for w in p["weeks"]]
    assert kinds == [("reprise", "charge"), ("spécifique", "charge"), ("course", "course")]
    last = plan(13, weeks(*[1] * 11, 0, 0))
    assert last["rebuilt"]["resume"] == 0 and last["weeks"][0]["phase"] == "spécifique"


def test_followed_plan_is_not_touched():
    first = plan(0, history())
    done = history() + [run(date.fromisoformat(s["date"]), s["load"], s["minutes"], 0.4 if s["hard"] else 0)
                        for w in first["weeks"][:5] for s in w["sessions"] if s.get("minutes")]
    p = plan(5, done)
    assert p["rebuilt"] is None and p["rhythm"] is None
    assert [(w["phase"], w["kind"]) for w in p["weeks"]] == [(w["phase"], w["kind"])
                                                             for w in first["weeks"][5:]]
    assert key_label(p["weeks"][0]) == key_label(first["weeks"][5])


# ---------- semaine allégée méritée, rotation ----------

def test_light_week_needs_two_real_weeks_before_it():
    c = coach_follow.Charged(2)
    ran = {"low": False, "charged": True, "quiet": False}
    low = {"low": True, "charged": False, "quiet": False}
    c.past("charge", ran)
    assert c.kind("allégée") == "charge"
    c.past("charge", ran)
    assert c.kind("allégée") == "allégée" and c.kind("course") == "course"
    c.past("charge", low)                           # semaine presque à l'arrêt : repos de fait
    assert c.kind("allégée") == "charge"
    kinds = [w["kind"] for w in plan(0, history())["weeks"]]
    light = kinds.index("allégée")
    ok, not_yet = plan(light, weeks(*[1] * light)), plan(light, weeks(*[1] * (light - 1), 0.3))
    assert ok["weeks"][0]["kind"] == "allégée" and not_yet["weeks"][0]["kind"] == "charge"


def test_undone_week_does_not_move_the_rotation():
    first = key_label(plan(0, history())["weeks"][0])
    missed = history() + [run(START + timedelta(days=1), 30, 40)]
    assert key_label(plan(1, weeks(1))["weeks"][0]) != first
    assert key_label(plan(1, missed)["weeks"][0]) == first


def test_maintenance_light_week_is_earned_too():
    def kinds(acts, k):
        p = cp.build_maintenance(START + k * WEEK, acts, DAYS, None, [], {}, 170, {"start": START})
        return p["weeks"][0]["kind"]
    assert kinds(weeks(1, 1, 1), 3) == "allégée"
    assert kinds(weeks(1, 1, 0.2), 3) == "charge"


# ---------- rythme réel ----------

def reviews(*rows):
    return {(START + i * WEEK).isoformat(): {"done": {"runs": r}, "planned": {"sessions": p}}
            for i, (r, p) in enumerate(rows)}


@pytest.mark.parametrize("rows, limit", [
    ([(4, 4), (3, 4), (4, 4), (5, 4)], None),
    ([(2, 4), (2, 4)], None),                                       # trop tôt
    ([(2, 4), (2, 4), (2, 4)], 2),
    ([(1, 4), (1, 4), (1, 4)], 2),                                  # jamais moins de 2
    ([(3, 5), (2, 5), (3, 5)], 3),
    ([(0, 4), (0, 4), (0, 4), (0, 4)], None),                       # absent : pas un rythme
    ([(2, 4), (2, 4), (2, 4), (2, 2), (2, 2), (2, 2)], 2),          # tenu : pas d'aller-retour
    ([(2, 4), (2, 4), (2, 4), (3, 2), (3, 2)], 3),
    ([(2, 4), (2, 4), (2, 4), (4, 2), (4, 2)], None),               # revenu au nombre prévu
])
def test_rhythm_follows_what_the_runner_holds(rows, limit):
    out = coach_follow.rhythm(reviews(*rows), START + len(rows) * WEEK)
    assert (out or {}).get("limit") == limit
    if out:
        assert out["usual"] == rows[0][1]


def test_rhythm_ignores_the_week_under_way():
    r = reviews((2, 4), (2, 4), (2, 4))
    assert coach_follow.rhythm(r, START + 2 * WEEK) is None


def test_limited_plan_keeps_the_usual_days_and_offers_the_others():
    p = plan(0, history(), rhythm={"limit": 2, "usual": 4})
    w = p["weeks"][0]
    counted = [s for s in w["sessions"] if not s.get("optional")]
    assert len(counted) == 2 and {s["weekday"] for s in counted} <= {1, 3, 6}      # ses jours de sortie
    assert any(s.get("optional") for s in w["sessions"])
    assert p["rhythm"] == {"limit": 2, "usual": 4}
    assert plan(0, history(), rhythm={"limit": 4, "usual": 5})["rhythm"] is None   # rien à retirer


# ---------- prévenir ----------

def test_message_says_what_changed():
    summary = {"planned": {"sessions": 4}, "done": {"sessions": 1}, "next": {"minutes": 220}}
    p = {"weeks": [{"monday": "2026-10-12", "minutes": 90}], "rhythm": None,
         "rebuilt": {"since": "2026-10-12", "from": "2026-09-28", "weeks_off": 2, "resume": 1}}
    m = coach_follow.message(summary, p, [{"name": "10 km", "target_verdict": {"key": "ambitious"}}])
    assert m["text"] == ("Plan recalculé lundi : 1 séance faite sur 4 la semaine dernière, "
                         "cette semaine réduite à 90 min au lieu de 220.")
    assert m["major"] and "1 semaine de reprise" in m["details"][0] and "à revoir" in m["details"][1]
    assert coach_follow.notification(p, date(2026, 10, 12)).startswith("2 semaines de suite peu courues")
    assert coach_follow.notification(p, date(2026, 10, 19)) is None      # dit une fois
    close = {**p, "rebuilt": {**p["rebuilt"], "resume": 0}}
    assert "trop proche" in coach_follow.message(summary, close)["details"][0]
    assert "trop proche" in coach_follow.notification(close, date(2026, 10, 12))
    calm = coach_follow.message({**summary, "next": {"minutes": 92}}, {**p, "rebuilt": None})
    assert "comme prévu (90 min)" in calm["text"] and not calm["major"] and not calm["details"]
    old = coach_follow.message({**summary, "next": {"load": 80}}, {**p, "rebuilt": None})
    assert old["text"].endswith("la semaine dernière.")                  # bilan figé avant la v1.5.0
    assert coach_follow.message(None, None) is None
    _, text = coach_notify.review_message({"verdict": {"label": "Semaine peu suivie"},
                                           "planned": {"sessions": 4, "load": 180},
                                           "done": {"sessions": 1, "load": 40}}, "Plan reconstruit.")
    assert "Plan reconstruit. Comment s'annonce" in text


@pytest.fixture
def conn(config):
    config.ensure_dirs()
    c = db.connect(config.db_path)
    db.migrate(c)
    yield c
    c.close()


@pytest.fixture
def live(config, conn, monkeypatch):
    real = tracked.load_data
    acts = weeks(1, 0, 0)
    monkeypatch.setattr(tracked, "load_data", lambda cfg, c: {**real(cfg, c), "acts": acts})
    race_id = coach.create(conn, {k: RACE.get(k) for k in ("name", "race_date", "priority", "gpx_id",
                                                           "distance_m", "gain_m")} | {"target_s": 2700.0})
    with conn:
        conn.execute("UPDATE coach_races SET created_at=? WHERE id=?", (f"{START}T08:00:00", race_id))
    settings.update(conn, "coach", {"availability": DAYS})
    return conn


def test_rebuilt_plan_is_announced_on_sunday(config, live, monkeypatch):
    sent = []
    monkeypatch.setattr(coach_notify, "send", lambda cfg, title, text, *a, **k: sent.append(text))
    sunday = START + timedelta(days=20)
    co = coach_live.Coach(config, live, sunday)
    assert coach_notify.notify_review(config, co, sunday, {"public_url": None})
    assert "ton plan est reconstruit à partir de lundi, avec 1 semaine de reprise" in sent[0]
    monday = coach_live.Coach(config, live, START + 3 * WEEK)
    p = monday.week_plan(START + 3 * WEEK)
    assert coach_follow.message(monday.review(START + 2 * WEEK), p)["major"]


def test_race_pace_sessions_stay_within_reach(config, live, monkeypatch):
    def pace(reach):
        monkeypatch.setattr(coach, "proposed_target", lambda *a, **k: {
            "optimistic_s": reach, "realistic_s": reach + 100, "prudent_s": reach + 200})
        p = coach_live.Coach(config, live, START).week_plan(START)
        work = next(x["intensity"]["pace"] for w in p["weeks"] for s in w["sessions"]
                    if s["type"] == "allure course" for x in s["steps"] if x["kind"] == "work")
        return p["pace_reach_s"], sum(work) / 2
    capped, slow = pace(3000)                     # objectif de 45:00 hors de portée : allure de 50:00
    assert capped == 3000 and slow == pytest.approx(300, abs=1)
    free, target = pace(2600)                     # à portée : l'allure de l'objectif
    assert free is None and target == pytest.approx(270, abs=1)


def test_review_waits_for_unread_runs(config, live):
    monday, today = START + 2 * WEEK, START + 3 * WEEK + timedelta(days=1)
    assert coach_live.Coach(config, live, today).closed(monday)
    with live:
        live.execute(
            "INSERT INTO activities (id, start_time_utc, start_time_local, activity_type, fit_status,"
            " first_seen_at, updated_at) VALUES (99, ?, ?, 'running', 'stored', 'x', 'x')",
            (f"{monday}T06:00:00", f"{monday}T08:00:00"))
    assert queries.unread_run_days(live) == {monday}
    assert not coach_live.Coach(config, live, today).closed(monday)
    assert coach_live.Coach(config, live, today + WEEK).closed(monday)     # pas indéfiniment
