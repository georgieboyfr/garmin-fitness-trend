"""Prévisions et créneaux des séances ; phrase d'explication d'une sortie."""

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app import db, explain, forecast, settings
from tests.test_weather import add

TZ = ZoneInfo("Europe/Paris")
DAY = date(2026, 7, 14)  # un mardi
NOW = datetime(2026, 7, 13, 12, tzinfo=UTC)


def hours(temp=lambda h: 20.0, rain=lambda h: 0, days=3):
    """Prévision horaire à partir de la veille, température et pluie selon l'heure locale."""
    start = datetime(2026, 7, 13, tzinfo=TZ)
    at = [start + timedelta(hours=k) for k in range(24 * days)]
    return {
        "time": [int(t.timestamp()) for t in at],
        "temp": [temp(t.hour) for t in at],
        "rain_pct": [rain(t.hour) for t in at],
        "rain_mm": [0] * len(at),
        "wind": [8] * len(at),
    }


def acts(*starts, n=10):
    return [{"start": datetime(2026, 6, 1, h) + timedelta(days=7 * k)} for h in starts for k in range(n // 2)]


SESSION = {"date": DAY.isoformat(), "minutes": 60, "hard": True, "type": "seuil", "status": "à venir"}


def test_a_cooler_hour_is_proposed_only_within_the_runner_habits():
    hot_evening = hours(lambda h: 18 if h < 10 else 31)
    starts = forecast.usual_hours(acts(18, 18, 8), DAY)
    got = forecast.slot(SESSION, hot_evening, starts, TZ, NOW)
    assert got["usual"]["hour"] == 18 and got["usual"]["temp"] == 31
    assert got["better"]["hour"] == 8 and got["better"]["temp"] < 20 and not got["effort"]
    only_evening = forecast.usual_hours(acts(18, 18, 19), DAY)  # ne court jamais le matin
    got = forecast.slot(SESSION, hot_evening, only_evening, TZ, NOW)
    assert got["better"] is None and got["effort"]  # chaud partout : l'effort


def test_no_proposal_for_a_small_gain_or_without_history():
    mild = hours(lambda h: 16 if h < 10 else 17)
    got = forecast.slot(SESSION, mild, forecast.usual_hours(acts(18, 18, 8), DAY), TZ, NOW)
    assert got["better"] is None and not got["effort"]
    assert forecast.usual_hours(acts(18, n=2), DAY) is None
    assert forecast.slot(SESSION, mild, None, TZ, NOW) is None


def test_past_hours_and_missing_days_are_ignored():
    starts = forecast.usual_hours(acts(18, 18, 8), DAY)
    noon = datetime(2026, 7, 14, 12, tzinfo=TZ)
    assert forecast.slot(SESSION, hours(lambda h: 18 if h < 10 else 31), starts, TZ, noon)["better"] is None
    assert forecast.slot({**SESSION, "date": "2026-07-20"}, hours(), starts, TZ, NOW) is None


@pytest.fixture
def conn(config):
    config.ensure_dirs()
    c = db.connect(config.db_path)
    db.migrate(c)
    yield c
    c.close()


def test_forecast_job_uses_the_usual_place_and_expires(conn, config):
    for i in range(3):
        add(conn, i + 1, NOW - timedelta(days=i + 1))
    add(conn, 9, NOW - timedelta(days=5), lat=48.85)  # une sortie ailleurs
    urls, h = [], hours()
    reply = {
        "hourly": {
            "time": h["time"],
            "temperature_2m": h["temp"],
            "precipitation_probability": h["rain_pct"],
            "precipitation": h["rain_mm"],
            "wind_speed_10m": h["wind"],
        }
    }
    job = forecast.ForecastJob(config, get_json=lambda u: urls.append(u) or reply)
    assert job.run(conn, NOW) and not job.run(conn, NOW + timedelta(hours=1)) and len(urls) == 1
    assert "latitude=45.2&" in urls[0] and "forecast_days=7" in urls[0]
    assert forecast.stored(conn, "home", NOW)["temp"] == h["temp"]
    assert forecast.stored(conn, "home", NOW + timedelta(hours=13)) is None
    settings.set_state(conn, "forecast", None)
    assert forecast.stored(conn, "home", NOW) is None

    def down(url):
        raise OSError("panne")

    assert not forecast.ForecastJob(config, get_json=down).run(conn, NOW)


# ---------- explication d'une sortie ----------


def form(diff):
    verdict = "same" if abs(diff) < 3 else "better" if diff < 0 else "worse"
    return {"hr_diff": diff, "verdict": verdict}


USUAL = {"level": "usual", "gap": 2}


def test_heat_alone_explains_a_high_heart_rate():
    s = explain.sentence(form(6), 5.0, USUAL)
    assert s["tone"] == "neutral" and "la chaleur suffit" in s["text"]


def test_load_break_and_unknown_causes():
    s = explain.sentence(form(7), None, {"level": "heavy", "gap": 1})
    assert "deux jours chargés" in s["text"] and s["tone"] == "neutral"
    assert "après 14 jours" in explain.sentence(form(7), None, {"level": "light", "gap": 14})["text"]
    s = explain.sentence(form(7), None, USUAL)
    assert "sans explication" in s["text"] and s["tone"] == "warn"
    assert "3e sortie de suite" in explain.sentence(form(7), None, USUAL, streak=3)["text"]


def test_good_and_usual_days_and_races():
    assert "malgré la chaleur" in explain.sentence(form(1), 5.0, USUAL)["text"]
    assert explain.sentence(form(-5), None, {"level": "light", "gap": 3})["tone"] == "good"
    assert "course" in explain.sentence(form(15), None, USUAL, race=True)["text"]
    assert explain.sentence(None, None, USUAL) is None


def test_load_context_compares_to_the_runner_own_habits():
    day = date(2026, 6, 1)
    daily = {day - timedelta(days=k): 40.0 for k in range(3, 90, 2)}
    assert explain.load_context(daily, day) == {"level": "light", "gap": 3}
    busy = daily | {day - timedelta(days=1): 120.0, day - timedelta(days=2): 90.0}
    assert explain.load_context(busy, day)["level"] == "heavy"
    assert explain.load_context({}, day) == {"level": None, "gap": None}


def test_streak_counts_back_from_the_run():
    gaps = [{"id": i, "hr_diff": d} for i, d in enumerate([5, 1, 4, 6, 3.5, 0])]
    assert [explain.streak_until(gaps, i) for i in (4, 5, 2, 99)] == [3, 0, 1, 0]
