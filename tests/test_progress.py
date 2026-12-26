"""FC à la même vitesse par année et préparations de course comparées."""

from datetime import date, datetime, timedelta

import pytest

from app import progress


def year_runs(year, shift=0.0, n=6, speeds=(2.6, 3.0, 3.4), temp=None):
    return [
        {
            "id": year * 100 + i,
            "start": f"{year}-04-{i + 1:02d}T09:00:00",
            "temp": temp,
            "blocks": [[v, 60 + 28 * v + shift] for v in speeds for _ in range(5)],
        }
        for i in range(n)
    ]


def test_lower_curve_means_less_effort():
    curves = progress.hr_curves(year_runs(2025) + year_runs(2026, shift=-4))
    assert [c["year"] for c in curves] == [2025, 2026] and len(curves[0]["points"]) == 3
    assert progress.hr_change(curves) == {"year": 2026, "before": 2025, "bpm": -4.0, "verdict": "better"}
    worse = progress.hr_curves(year_runs(2025) + year_runs(2026, shift=3))
    assert progress.hr_change(worse)["verdict"] == "worse"
    assert progress.hr_change(progress.hr_curves(year_runs(2025) + year_runs(2026, 0.5)))["verdict"] == "same"


def test_only_common_speeds_are_compared():
    """Une année courue plus vite n'est pas une année à FC plus haute."""
    curves = progress.hr_curves(year_runs(2025, speeds=(2.6, 3.0)) + year_runs(2026, speeds=(2.6, 3.0, 4.0)))
    assert progress.hr_change(curves)["bpm"] == 0
    apart = progress.hr_curves(year_runs(2025, speeds=(2.6, 2.8)) + year_runs(2026, speeds=(3.4, 3.6)))
    assert progress.hr_change(apart) is None


def test_warm_runs_and_thin_data_are_left_out():
    runs = year_runs(2026) + [{**r, "id": r["id"] + 50} for r in year_runs(2026, shift=12, temp=27.0)]
    assert progress.hr_curves(runs) == progress.hr_curves(year_runs(2026))
    assert progress.hr_curves(year_runs(2026, n=3)) == [] and progress.hr_change([]) is None


TODAY = date(2026, 12, 26)


def act(day, km=10.0, seconds=3600):
    return {
        "start": datetime(day.year, day.month, day.day, 9),
        "distance_km": km,
        "moving_duration_s": seconds,
    }


def race(i, day, km=10.0, gain=0.0, pct=None):
    return {
        "id": i,
        "name": f"Course {i}",
        "date": day.isoformat(),
        "distance_km": km,
        "gain_m": gain,
        "faster_than_usual_pct": pct,
    }


DAILY = {date(2025, 1, 1) + timedelta(days=k): 10.0 for k in range(725)}
ACTS = [act(d) for d in DAILY]


def test_weeks_are_counted_back_from_the_eve_of_the_race():
    day = date(2026, 6, 14)
    daily = {
        day - timedelta(days=1): 50.0,
        day - timedelta(days=7): 5.0,
        day - timedelta(days=8): 30.0,
        day: 200.0,
        day - timedelta(days=84): 7.0,
        day - timedelta(days=85): 99.0,
    }
    (p,) = progress.preparations([race(1, day)], ACTS, daily, TODAY)["races"]
    assert p["weeks"] == [7] + [0] * 9 + [30, 55]  # le jour de la course n'est pas compté


def test_facts_and_best_race():
    got = progress.preparations(
        [race(1, date(2026, 6, 14), pct=8.0), race(2, date(2025, 10, 5), pct=3.0)], ACTS, DAILY, TODAY
    )["races"]
    assert [p["best"] for p in got] == [True, False]
    assert (got[0]["load_week"], got[0]["peak_week"], got[0]["km_week"]) == (70, 70, 70.0)
    assert got[0]["longest_s"] == 3600


def test_history_too_short_is_skipped():
    assert progress.preparations([race(1, date(2025, 2, 1))], ACTS, DAILY, TODAY)["races"] == []


def test_similar_races_are_shown_first_with_the_current_preparation():
    races = [
        race(1, date(2026, 9, 6), 80, 5000),
        race(2, date(2026, 6, 14), 10),
        race(3, date(2026, 3, 1), 21),
        race(4, date(2025, 10, 5), 12),
        race(5, date(2025, 6, 1), 60, 3000),
    ]
    upcoming = {"name": "10 km", "date": "2027-02-14", "distance_km": 10.0, "gain_m": 0.0}
    got = progress.preparations(races, ACTS, DAILY, TODAY, upcoming)
    assert [p["id"] for p in got["races"] if p["shown"]] == [2, 3, 4]
    done = [w for w in got["current"]["weeks"] if w is not None]
    assert len(done) == 4 and got["starts_in"] is None  # semaines terminées seulement
    far = progress.preparations(races, ACTS, DAILY, TODAY, {**upcoming, "date": "2027-08-01"})
    assert far["current"] is None and far["starts_in"] == pytest.approx(19, abs=1)
    assert [p["id"] for p in progress.preparations(races, ACTS, DAILY, TODAY)["races"] if p["shown"]] == [
        1,
        2,
        3,
    ]
