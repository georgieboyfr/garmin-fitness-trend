"""Sommets du survol 3D : arrêts, noms, et demandes à OpenStreetMap (réponses simulées)."""
import dataclasses
import urllib.error
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from app import climbs_job, detail, routes_job, summits
from tests.parcours import LAT0, LON0, M_LAT, M_LON, route, run
from tests.test_climb_routes import add, conn, process  # noqa: F401

NOW = datetime(2026, 12, 31, 10, tzinfo=UTC)
STEP = 10.0


def place(x, y, name="Mont Essai", kind="peak", ele=None):
    return {"kind": kind, "name": name, "lat": LAT0 + y / M_LAT, "lon": LON0 + x / M_LON, "ele": ele}


def hills(*tops, length=1500.0, low=200.0):
    """Trace vers le nord : un sommet triangulaire par altitude, tous les `length` mètres."""
    y = np.arange(0, length * len(tops) + 1, STEP)
    knots = np.arange(0, 2 * len(tops) + 1) * length / 2
    z = np.interp(y, knots, [low] + [v for t in tops for v in (t, low)])
    return LAT0 + y / M_LAT, np.full(y.size, LON0), z


def test_without_a_name_only_the_highest_point_counts():
    lat, lon, alt = hills(420, 230, 500, 480)                       # 30 m de relief : pas un sommet
    found = summits.of_track(lat, lon, alt, STEP)
    assert [(s["alt"], s["gain_m"], s["kind"], s["name"], s["stop"]) for s in found] == [
        (500, 300, "high", None, True)]
    # un point haut nommé reste, même plus bas
    named = summits.of_track(lat, lon, alt, STEP, [place(0, 750)])
    assert [(s["name"], s["alt"]) for s in named] == [("Mont Essai", 420), (None, 500)]
    assert summits.of_track(lat, lon, [None] * lat.size, STEP) == []
    assert summits.of_track(lat, lon, np.full(lat.size, 200.0), STEP) == []


def test_names_by_priority_and_official_altitude():
    lat, lon, alt = hills(500)
    fort, peak = place(20, 750, "Fort", "place", 480), place(90, 760, "Mont Essai", ele=505)
    (s,) = summits.of_track(lat, lon, alt, STEP, [fort, peak])
    assert (s["name"], s["kind"], s["alt"]) == ("Mont Essai", "peak", 505)
    (s,) = summits.of_track(lat, lon, alt, STEP, [fort])
    assert (s["name"], s["kind"], s["alt"]) == ("Fort", "place", 500)       # altitude de la sortie
    (s,) = summits.of_track(lat, lon, alt, STEP, [place(0, 750, ele=5050)])
    assert s["alt"] == 500                                                  # altitude d'OSM absurde
    (s,) = summits.of_track(lat, lon, alt, STEP, [peak], [{**place(0, 700), "name": "Ma butte"}])
    assert s["name"] == "Ma butte"
    (s,) = summits.of_track(lat, lon, alt, STEP, [place(400, 750)])
    assert s["name"] is None                                                # trop loin


def test_named_pass_on_a_slope_but_not_a_hut():
    lat, lon, alt = hills(800, length=4000)
    col, hut = place(30, 1000, "Col du Test", "pass"), place(10, 3000, "Refuge", "place")
    found = summits.of_track(lat, lon, alt, STEP, [col, hut])
    assert [(s["name"], s["kind"], s["stop"]) for s in found] == [
        ("Col du Test", "pass", True), (None, "high", True)]


def test_one_stop_per_place_none_at_the_ends_eight_at_most():
    lat, lon, alt = hills(500, 500)
    back = np.concatenate([np.arange(0, 1001, STEP), np.arange(990, 490, -STEP),
                           np.arange(500, 1501, STEP)])
    i = (back / STEP).astype(int)
    z = np.interp(back, [0, 750, 1000, 1500], [200, 500, 300, 200])
    found = summits.of_track(lat[i], lon[i], z, STEP)
    assert [s["stop"] for s in found] == [True, False, False]               # repassé : étiquette seule
    tops = [place(0, 750 + 1500 * k, f"Mont {k}") for k in range(12)]
    many = summits.of_track(*hills(*range(300, 420, 10)), STEP, tops)
    assert len(many) == 12 and sum(s["stop"] for s in many) == 8 and not many[0]["stop"]
    lat, lon, alt = hills(500)
    near_start = summits.of_track(lat, lon, alt, STEP, [place(0, 50, "Départ")])
    assert [(s["name"], s["stop"]) for s in near_start] == [("Départ", False), (None, True)]


def answer(*elements):
    return {"elements": list(elements)}


def test_parse_keeps_named_places_only():
    peak = {"type": "node", "lat": 44.05, "lon": 3.05}
    got = summits.parse_places(answer(
        {**peak, "tags": {"natural": "peak", "name": " Le  Pic ", "ele": "1 204"}},
        {**peak, "tags": {"natural": "peak", "name": "Le Pic", "ele": "1204 m"}},
        {"type": "way", "center": {"lat": 44.01, "lon": 3.01}, "tags": {"historic": "fort", "name": "Fort"}},
        {"type": "node", "lat": 44.0, "lon": 3.0, "tags": {"mountain_pass": "yes", "name": "Col"}},
        {**peak, "tags": {"natural": "peak"}}, {"type": "way", "tags": {"name": "x"}}))
    assert [(p["kind"], p["name"], p["ele"]) for p in got] == [
        ("peak", "Le Pic", None), ("peak", "Le Pic", 1204.0), ("place", "Fort", None), ("pass", "Col", None)]


def test_only_rounded_squares_are_sent():
    cells = summits.cells_of([45.1834, 45.1834], [5.7211, 5.8433])
    assert cells == [(451, 57), (451, 58)]
    q = summits.overpass_query(cells)
    assert "(45.1,5.7,45.2,5.8)" in q and "(45.1,5.8,45.2,5.9)" in q and "45.18" not in q and "5.72" not in q
    assert summits.cells_of([-0.05], [-0.05]) == [(-1, -1)]


@pytest.fixture
def one_run(conn, config):  # noqa: F811
    for k in range(3):
        add(conn, config, k + 1, run(route(800, 500 + 100 * k), seed=k), f"2026-12-0{k + 1}")
    process(conn, config)
    routes_job.compute(config, conn)
    return conn


def test_job_asks_once_per_square_then_the_flyover_has_names(one_run, config):
    asked = []
    x, y = 0, 750                                                   # haut de la montée simulée

    def post(url, query):
        asked.append(query)
        return answer({"type": "node", "lat": LAT0 + y / M_LAT, "lon": LON0 + x / M_LON,
                       "tags": {"natural": "peak", "name": "Mont Essai"}})
    before = detail.flyover_data(config, one_run, 1)["summits"]
    assert [(s["name"], s["stop"]) for s in before] == [(None, True)]
    job = summits.SummitJob(config, post)
    assert job.run(one_run, NOW) >= 1
    later = NOW + timedelta(minutes=5)
    assert job.run(one_run, later) == 0 and len(asked) == 1         # trois sorties, une seule demande
    (s,) = detail.flyover_data(config, one_run, 2)["summits"]
    assert s["name"] == "Mont Essai" and s["alt"] == pytest.approx(460, abs=3)
    (climb,) = climbs_job.load(one_run)
    climbs_job.rename(one_run, climb["id"], "Ma butte")
    assert detail.flyover_data(config, one_run, 2)["summits"][0]["name"] == "Ma butte"
    assert summits.SummitJob(config, post).run(one_run, NOW + timedelta(days=366)) >= 1     # un an après


def test_flyover_colour_by_slope_on_trails_by_pace_on_roads(one_run, config):
    metric = lambda: detail.flyover_data(config, one_run, 1)["metric"]  # noqa: E731
    for terrain, kind, want in (("road", "running", "pace"), ("trail", "running", "grade"),
                                ("road", "trail_running", "grade"), ("road", "hiking", "grade")):
        with one_run:
            one_run.execute("UPDATE activity_metrics SET terrain=? WHERE activity_id=1", (terrain,))
            one_run.execute("UPDATE activities SET activity_type=? WHERE id=1", (kind,))
        assert metric() == want
    with one_run:
        one_run.execute("UPDATE activities SET activity_type='running' WHERE id=1")
        one_run.execute("DELETE FROM activity_metrics WHERE activity_id=1")
    assert metric() == "pace"                                       # métriques pas encore calculées


def test_flyover_gain_matches_the_sheet(one_run, config):
    gain = detail.flyover_data(config, one_run, 1)["gain"]
    (total,) = one_run.execute("SELECT gain_m FROM activity_elevation WHERE activity_id=1").fetchone()
    assert total > 200 and gain[0] == 0 and gain[-1] == round(total)


def test_job_waits_when_refused_and_can_be_off(one_run, config):
    calls = []

    def refuse(url, query):
        calls.append(1)
        raise urllib.error.HTTPError(url, 429, "trop", {}, None)
    job = summits.SummitJob(config, refuse)
    assert job.run(one_run, NOW) == 0 and job.run(one_run, NOW + timedelta(hours=1)) == 0 and len(calls) == 1
    job.run(one_run, NOW + timedelta(hours=4))
    assert len(calls) == 2
    # réponse tronquée : rien n'est gardé
    summits.SummitJob(config, lambda *a: {"remark": "timeout", "elements": []}).run(one_run, NOW)
    assert one_run.execute("SELECT COUNT(*) FROM summit_cells").fetchone()[0] == 0
    assert summits.SummitJob(dataclasses.replace(config, summits=False), refuse).run(one_run, NOW) == 0
    assert len(calls) == 2
