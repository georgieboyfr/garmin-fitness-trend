"""Tenue dans la durée, foulée et fiabilité des prévisions du coach."""

from datetime import date, timedelta

import numpy as np
import pytest

from app import coach_reliability as rel
from app import db, endurance, stride


def run(hours=4.0, slow=0.9, hr=145.0, pause_at=None):
    """Sortie à 3 m/s, ralentie du facteur `slow` après 2 h."""
    t = np.arange(0, hours * 3600 + 1, 5.0)
    v = np.where(t < 7200, 3.0, 3.0 * slow)
    if pause_at is not None:
        v[(t >= pause_at) & (t < pause_at + 900)] = 0
    d = np.concatenate([[0], np.cumsum(v[1:] * 5)])
    return t, d, np.full(t.size, hr)


def test_drop_after_two_hours():
    got = endurance.drop(endurance.half_hours(*run()))
    assert got["speed_pct"] == pytest.approx(10, abs=0.3) and got["eff_pct"] == pytest.approx(10, abs=0.3)
    assert endurance.half_hours(*run(hours=2.2)) is None


def test_pauses_do_not_count_and_missing_heart_rate_is_tolerated():
    t, d, hr = run(slow=1.0, pause_at=8000)
    assert endurance.drop(endurance.half_hours(t, d, hr))["speed_pct"] == pytest.approx(0, abs=0.5)
    got = endurance.drop(endurance.half_hours(t, d, hr * np.nan))
    assert got["eff_pct"] is None and got["speed_pct"] == pytest.approx(0, abs=0.5)


def test_years_need_three_runs():
    bins = endurance.half_hours(*run())
    runs = [
        {"id": i, "date": f"{y}-05-0{i + 1}", "name": "x", "bins": bins}
        for y, n in ((2025, 2), (2026, 3))
        for i in range(n)
    ]
    got = endurance.by_year(runs)
    assert len(got["points"]) == 5 and [y["year"] for y in got["years"]] == [2026]


def cadence_run(spm, hours=2.0, late=0.0, grade=0.0, unit=2):
    t = np.arange(0, hours * 3600, 5.0)
    c = np.where(t < t[-1] / 2, spm, spm + late) / unit
    return stride.summary(t, t * 3.0, np.full(t.size, grade), c)


def test_cadence_counts_both_feet_whatever_the_file():
    for unit in (1, 2):
        rows = cadence_run(170, unit=unit)
        assert {(r[0], r[1]) for r in rows} == {("flat", 3.0)} and rows[0][4] == pytest.approx(170, abs=0.2)
    assert cadence_run(110) is None  # marche
    assert cadence_run(170, grade=8)[0][0] == "up" and cadence_run(170, grade=-8)[0][0] == "down"


def test_stride_analysis_compares_equal_speeds():
    runs = [{"date": f"2025-06-{i + 1:02d}", "rows": cadence_run(166)} for i in range(6)]
    runs += [{"date": f"2026-06-{i + 1:02d}", "rows": cadence_run(172, late=-4)} for i in range(6)]
    got = stride.analysis(runs, "2026-01-01")
    assert got["usual_pace_s_km"] == 333 and got["usual_spm"] == pytest.approx(170, abs=0.3)
    assert [(y["year"], round(y["spm"])) for y in got["years"]] == [(2025, 166), (2026, 170)]
    assert got["fatigue"]["spm"] == pytest.approx(-4, abs=0.2) and got["fatigue"]["n"] == 6
    assert stride.analysis([], "2026-01-01") is None


# ---------- fiabilité du coach ----------

MONDAY = date(2026, 11, 30)


def plan(monday, end=45.0, weeks=6):
    return {
        "start_fitness": 40.0,
        "weeks": [{"planned_load": 300}] * weeks,
        "series": [
            {"date": (monday + timedelta(days=k)).isoformat(), "fitness": round(40 + (end - 40) * k / 27, 1)}
            for k in range(7 * weeks)
        ],
    }


@pytest.fixture
def conn(config):
    config.ensure_dirs()
    c = db.connect(config.db_path)
    db.migrate(c)
    yield c
    c.close()


def test_forecasts_are_recorded_once_and_the_past_is_replayed(conn):
    assert rel.record(conn, plan, MONDAY) == 13 and rel.record(conn, plan, MONDAY) == 0
    rows = rel.stored(conn)
    assert [r["replayed"] for r in rows] == [1] * 12 + [0]
    assert rows[-1]["target_day"] == "2026-12-27" and rows[-1]["predicted"] == 45.0
    assert rows[-1]["planned_load"] == 1200
    assert rel.forecast(plan(MONDAY, weeks=3), MONDAY) is None and rel.forecast(None, MONDAY) is None


def test_review_separates_followed_plans(conn):
    rel.record(conn, plan, MONDAY)
    daily = {MONDAY - timedelta(days=k): 1200 / 28 for k in range(1, 57)}  # suivi 8 semaines seulement
    got = rel.review(rel.stored(conn), daily, lambda d: 43.0, MONDAY)
    assert all(x["error"] == -2.0 for x in got["rows"]) and got["next"] == "2026-12-06"
    assert got["rows"][-1]["followed"] and not got["rows"][0]["followed"]
    assert got["typical_error"] == 2.0 and 3 <= got["followed"] < len(got["rows"])
