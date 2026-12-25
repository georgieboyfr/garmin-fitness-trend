"""Météo des sorties : demande au service, moyenne sur la durée, reprise, effet de la chaleur."""
import dataclasses
import io
import json
import urllib.error
from datetime import UTC, date, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import numpy as np
import pytest

from app import db, weather
from app.config import load_config

START = datetime(2026, 7, 14, 8, 30, tzinfo=UTC)
NOW = datetime(2026, 8, 20, 12, 0, tzinfo=UTC)


def hourly(day=date(2026, 7, 14), temps=None):
    """Réponse du service pour un jour entier (temps UTC en secondes)."""
    t0 = int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp())
    temps = temps if temps is not None else [10.0 + h for h in range(24)]
    return {"hourly": {"time": [t0 + 3600 * h for h in range(24)], "temperature_2m": temps,
                       "relative_humidity_2m": [60] * 24, "wind_speed_10m": [12.0] * 24}}


@pytest.fixture
def conn(config):
    config.ensure_dirs()
    c = db.connect(config.db_path)
    db.migrate(c)
    yield c
    c.close()


def add(conn, act_id, start=START, terrain="road", blocks=None, lat=45.18765):
    iso = start.replace(tzinfo=None).isoformat()
    with conn:
        conn.execute("INSERT INTO activities (id, start_time_utc, start_time_local, activity_type,"
                     " garmin_name, duration_s, fit_status, first_seen_at, updated_at)"
                     " VALUES (?, ?, ?, 'running', 'Sortie', 3600, 'stored', ?, ?)",
                     (act_id, iso + "Z", iso, iso, iso))
        conn.execute("INSERT INTO activity_tracks (activity_id, version, distance_m, signature)"
                     " VALUES (?, 1, 10000, ?)", (act_id, np.array([lat, 5.72345, lat, 5.73]).tobytes()))
        cols = {r[1]: r for r in conn.execute("PRAGMA table_info(activity_metrics)")}
        values = {"activity_id": act_id, "terrain": terrain, "elapsed_s": 3600,
                  "steady_blocks": json.dumps(blocks) if blocks else None}
        for name, info in cols.items():             # colonnes obligatoires sans défaut
            if info[3] and info[4] is None and name not in values:
                values[name] = 0 if info[2] in ("INTEGER", "REAL") else ""
        marks = ','.join('?' * len(values))
        conn.execute(f"INSERT INTO activity_metrics ({','.join(values)}) VALUES ({marks})",
                     tuple(values.values()))


def test_query_sends_only_rounded_place_and_days():
    source, url = weather.query(45.18765, 5.72345, 1234.0, START, START + timedelta(hours=1), NOW.date())
    q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
    assert source == "archive" and url.startswith(weather.ARCHIVE_URL)
    assert q == {"latitude": "45.2", "longitude": "5.7", "elevation": "1250", "start_date": "2026-07-14",
                 "end_date": "2026-07-14", "timeformat": "unixtime",
                 "hourly": "temperature_2m,relative_humidity_2m,wind_speed_10m"}
    source, url = weather.query(45.2, 5.7, None, NOW, NOW + timedelta(hours=1), NOW.date())
    assert source == "forecast" and "elevation" not in url
    late = datetime(2026, 7, 14, 22, 30, tzinfo=UTC)              # finit après minuit : deux jours
    assert "end_date=2026-07-15" in weather.query(45, 5, None, late, late + timedelta(hours=2), NOW.date())[1]


def test_average_over_the_run():
    got = weather.average(hourly(), START, START + timedelta(hours=2))      # 8 h 30 à 10 h 30
    assert got == {"temp_c": 19.5, "temp_max_c": 20.5, "humidity_pct": 60, "wind_kmh": 12.0}
    assert weather.average(hourly(temps=[None] * 24), START, START + timedelta(hours=1)) is None
    assert weather.average({"error": True}, START, START + timedelta(hours=1)) is None
    # données arrêtées avant la sortie : rien d'inventé
    assert weather.average(hourly(temps=[10.0] * 5 + [None] * 19), START, START + timedelta(hours=1)) is None


def test_job_fills_outdoor_runs_once(conn, config):
    add(conn, 1)
    add(conn, 2, terrain="indoor")
    urls = []
    job = weather.WeatherJob(config, get_json=lambda u: urls.append(u) or hourly(), sleep=lambda s: None)
    assert job.run(conn, NOW) == 1 and job.run(conn, NOW) == 0 and len(urls) == 1
    assert weather.of_activity(conn, 1)["temp_c"] == 19.0 and weather.of_activity(conn, 2) is None


def test_job_pauses_when_the_service_fails(conn, config):
    add(conn, 1)
    add(conn, 2, START - timedelta(days=1))
    calls = []

    def limited(url):
        calls.append(url)
        raise urllib.error.HTTPError(url, 429, "trop", {}, io.BytesIO())
    job = weather.WeatherJob(config, get_json=limited, sleep=lambda s: None)
    assert job.run(conn, NOW) == 0 and len(calls) == 1             # arrêt au premier refus
    assert job.run(conn, NOW + timedelta(minutes=30)) == 0 and len(calls) == 1
    job.run(conn, NOW + timedelta(minutes=61))
    assert len(calls) == 2


def test_missing_data_is_asked_again_only_while_recent(conn, config):
    empty = lambda url: hourly(temps=[None] * 24)                  # noqa: E731
    add(conn, 1)                                                   # plus d'un mois : noté sans donnée
    job = weather.WeatherJob(config, get_json=empty, sleep=lambda s: None)
    job.run(conn, NOW)
    assert weather.pending(conn) == [] and weather.of_activity(conn, 1) is None
    add(conn, 2, NOW - timedelta(days=1))                          # hier : redemandé plus tard
    job.run(conn, NOW)
    assert [r["id"] for r in weather.pending(conn)] == [2]


def test_weather_can_be_disabled(conn, config):
    assert load_config({"DATA_DIR": "/tmp/x"}).weather and not load_config({"WEATHER": "0"}).weather
    add(conn, 1)
    off = dataclasses.replace(config, weather=False)

    def never(url):
        raise AssertionError("aucune demande attendue")
    assert weather.WeatherJob(off, get_json=never).run(conn, NOW) == 0


# ---------- effet de la chaleur ----------

def simulated(per_degree, years=2, noise=2.0, seed=1):
    """Sorties tous les 3 jours, saisons comprises, forme qui progresse, FC + per_degree par degré
    au-dessus de 15 °C."""
    rng, runs, day = np.random.default_rng(seed), [], date(2026, 12, 1) - timedelta(days=365 * years)
    i = 0
    while day < date(2026, 12, 1):
        season = 12 - 10 * np.cos(2 * np.pi * (day.timetuple().tm_yday - 20) / 365)
        temp = float(season + rng.normal(0, 4))
        form = -4.0 * i / 240 + rng.normal(0, noise)               # progrès lents et forme du jour
        speeds = rng.uniform(2.5, 3.6, 12)
        hr = 60 + 28 * speeds + form + per_degree * weather.heat(temp) + rng.normal(0, 2, 12)
        runs.append({"id": i, "start": f"{day.isoformat()}T09:00:00", "name": "x", "temp": round(temp, 1),
                     "blocks": [[float(v), float(h)] for v, h in zip(speeds, hr, strict=True)]})
        day += timedelta(days=3)
        i += 1
    return runs


def test_heat_effect_is_recovered_despite_seasons_and_progress():
    points = weather.heat_points(simulated(0.8), date(2026, 12, 1))
    e = weather.heat_effect(points)
    assert e["status"] == "measured" and e["low"] < 8.0 < e["high"]
    assert e["per_10c"] == pytest.approx(8, abs=2)


def test_no_heat_effect_is_not_invented():
    """Intervalle à 95 % : sur 40 coureurs sans effet, au plus quelques fausses alertes."""
    false = sum(weather.heat_effect(weather.heat_points(simulated(0.0, seed=s), date(2026, 12, 1)))["status"]
                == "measured" for s in range(40))
    assert false <= 3


def test_heat_effect_needs_enough_warm_runs_and_known_weather():
    runs = simulated(0.8)
    assert weather.heat_effect(weather.heat_points(runs[:35], date(2026, 12, 1)))["status"] == "few"
    for r in runs[::2]:
        r["temp"] = None                                           # météo à moitié connue : on attend
    assert weather.heat_points(runs, date(2026, 12, 1)) == []


def test_explained_part_only_when_measured():
    points = [{"id": 1, "extra": 8.0}, {"id": 2, "extra": 0.5}]
    result = {"points": points, "effect": {"status": "measured", "per_10c": 6.0}}
    assert weather.explained(result, 1) == 4.8
    assert weather.explained(result, 2) is None and weather.explained(result, 3) is None
    assert weather.explained({"points": points, "effect": {"status": "none"}}, 1) is None
