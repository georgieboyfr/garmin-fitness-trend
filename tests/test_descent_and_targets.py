"""Charge des descentes, et séance faite face à ses cibles."""
import json
from datetime import date, datetime, timedelta

from app import coach_workouts as cw
from app import descent
from app import session_targets as st
from tests.test_watch import P, every_session

DAY = date(2026, 6, 28)


def act(days_ago, bins, loss=500):
    return {"start": datetime(2026, 6, 28, 9) - timedelta(days=days_ago), "loss_m": loss,
            "grade_bins": json.dumps(bins)}


def test_steep_loss_counts_only_steep_slopes():
    # 1 000 m à −11 % (tranche −12), 500 m à −21 % ; −9 %, plat et montée ne comptent pas
    a = act(0, [[-22, 100, 500], [-12, 200, 1000], [-10, 200, 1000], [0, 300, 900], [14, 300, 400]])
    assert round(descent.steep_loss(a)) == 215
    assert descent.steep_loss({"grade_bins": None}) == 0


def test_unusual_week_is_compared_to_the_runner():
    usual = [act(7 * k + 3, [[-16, 100, 1000]]) for k in range(1, 9)]           # 150 m raides par semaine
    assert descent.recent(usual + [act(1, [[-16, 100, 1000]])], DAY) == {
        "now_m": 150, "max_m": 150, "unusual": False}
    assert descent.recent(usual + [act(1, [[-16, 100, 3000]])], DAY)["unusual"]
    assert descent.recent(usual[:2] + [act(1, [[-16, 100, 3000]])], DAY) is None    # pas assez de recul
    assert descent.recent([], DAY) is None
    weeks = descent.weekly(usual, DAY)
    assert len(weeks) == 26 and weeks[-1]["monday"] == "2026-06-22"
    assert sum(w["steep_m"] for w in weeks) == 1200


def rows(n, duration, distance, hr=170):
    out = []
    for _ in range(n):
        out += [{"kind": "effort", "duration_s": duration, "distance_m": distance, "avg_hr": hr},
                {"kind": "récupération", "duration_s": 120, "distance_m": 300, "avg_hr": 150}]
    return {"origin": "laps", "rows": out}


def test_efforts_against_pace_target():
    s = cw.seuil(1, P)                                                          # 3 × 10 min à 4:30
    ok = st.compare(s, rows(3, 600, 600 / 270 * 1000))
    assert ok["state"] == "ok" and ok["text"].startswith("3 efforts pour 3 prévus ; allure 4:30 /km")
    assert st.compare(s, rows(3, 600, 600 / 245 * 1000))["state"] == "faster"
    assert st.compare(s, rows(3, 600, 600 / 300 * 1000))["state"] == "slower"
    assert st.compare(s, rows(2, 600, 600 / 270 * 1000))["state"] == "partial"
    assert st.compare(s, None) is None


def test_hilly_efforts_use_heart_rate():
    s = cw.seuil(1, cw.hilly(P))
    assert "allure" not in st.compare(s, rows(3, 600, 1500, hr=166))["text"]
    assert st.compare(s, rows(3, 600, 1500, hr=166))["state"] == "ok"
    assert st.compare(s, rows(3, 600, 1500, hr=180))["state"] == "harder"
    assert "FC" not in st.compare(s, rows(3, 60, 200, hr=180))["text"]          # trop court pour la FC


def test_detection_says_nothing_when_it_cannot_see():
    fast = {**rows(12, 30, 145), "origin": "detected"}
    assert st.compare(cw.vma(0, P), fast) is None                               # 30/30
    assert st.compare(cw.vma(0, P), rows(12, 30, 145))["state"] == "ok"         # tours de la montre
    assert st.compare(cw.seuil(2, P), {**rows(3, 900, 3000), "origin": "detected"}) is None    # 2 blocs


def test_easy_run_stays_easy():
    s = {"type": "footing", "hard": False, "steps": [cw.step("steady", "50 min en endurance", 50,
                                                             cw.target_info(cw.EASY, P))]}
    assert st.compare(s, None, 140)["state"] == "ok"
    assert st.compare(s, None, 158)["state"] == "harder" and st.compare(s, None, None) is None


def test_every_session_of_the_catalogue_is_readable():
    for s in every_session():
        for found in (None, rows(4, 240, 900), {**rows(4, 240, 900), "origin": "detected"}):
            r = st.compare({**s, "hard": s.get("hard", True)}, found, 150)
            assert r is None or (r["text"] and r["state"])
