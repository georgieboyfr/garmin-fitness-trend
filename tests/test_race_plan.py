"""Plan de course : étapes d'un trail ou d'une route, passages visés, ravitaillement."""
import pytest

from app import race_plan as rp
from app import settings


def seg(start, end, passage, gain=0, loss=0, label="Montée"):
    return {"start_km": start, "end_km": end, "passage_s": passage, "gain_m": gain, "loss_m": loss,
            "label": label}


# 10 km : montée, descente coupée par un ravito (5 min d'arrêt) au km 6, plat
SEGMENTS = [seg(0, 4, 2400, 400), seg(4, 8, 2400 + 1200 + 300, 0, 400, "Descente"),
            seg(8, 10, 4500, label="Plat")]
AID = [{"km": 6, "name": "Refuge", "arrival_s": 3000, "departure_s": 3300, "stop_s": 300},
       {"km": 10, "name": "Arrivée", "finish": True, "arrival_s": 4500, "departure_s": 4500}]


def test_trail_legs_split_at_aid_stations_and_add_up():
    legs = rp.trail_legs(SEGMENTS, AID)
    assert [(x["name"], x["start_km"], x["end_km"]) for x in legs] == [
        ("Montée", 0, 4), ("Descente", 4, 6), ("Refuge", 6, 6), ("Descente", 6, 8), ("Plat", 8, 10)]
    assert [round(x["seconds"]) for x in legs] == [2400, 600, 300, 600, 600]
    assert sum(x["seconds"] for x in legs) == pytest.approx(4500)
    assert legs[1]["loss_m"] + legs[3]["loss_m"] == 400


def test_short_legs_are_merged_and_long_courses_stay_under_the_limit():
    many = [seg(i * 0.8, (i + 1) * 0.8, (i + 1) * 400, 60 * (i % 2), 60 * (1 - i % 2)) for i in range(150)]
    aid = [{"km": 20.0 * k, "name": f"R{k}", "arrival_s": 10000 * k, "departure_s": 10000 * k + 60}
           for k in range(1, 6)] + [{"km": 120, "finish": True, "name": "Arrivée"}]
    legs = rp.trail_legs(many, aid)
    assert len(legs) <= rp.MAX_STEPS
    assert [x["name"] for x in legs if x.get("stop")] == [f"R{k}" for k in range(1, 6)]
    walked = [x for x in legs if not x.get("stop")]
    assert walked[0]["start_km"] == 0 and walked[-1]["end_km"] == 120
    assert all(a["end_km"] == b["start_km"] for a, b in zip(walked, walked[1:], strict=False))
    tiny = rp.trail_legs([seg(0, 5, 1500), seg(5, 5.1, 1530), seg(5.1, 9, 2700)], [])
    assert [(x["start_km"], x["end_km"]) for x in tiny] in ([(0, 5), (5, 9)], [(0, 5.1), (5.1, 9)])


def test_road_legs():
    legs = rp.road_legs(10000, 2700)
    assert len(legs) == 10 and all(x["seconds"] == pytest.approx(270) for x in legs)
    semi = rp.road_legs(21097.5, 6300)
    assert [x["end_km"] for x in semi] == [5, 10, 15, 20, 21.1]
    assert semi[-1]["passage_s"] == pytest.approx(6300)


def test_fuel_uses_only_the_runner_quantities():
    legs = rp.trail_legs(SEGMENTS, AID)
    rows = rp.fuel(legs, {"carbs_g_h": 60, "water_ml_h": 500, "water_hot_ml_h": None})
    assert [(r["from"], r["to"], r["seconds"]) for r in rows] == [("Départ", "Refuge", 3000),
                                                                  ("Refuge", "Arrivée", 1200)]
    assert [(r["carbs_g"], r["water_ml"]) for r in rows] == [(50, 400), (20, 150)]
    assert all(r["water_hot_ml"] is None for r in rows)
    assert all(r["carbs_g"] is None and r["water_ml"] is None for r in rp.fuel(legs, {}))


def test_watch_plan_scales_to_the_target_without_alerts():
    legs = rp.trail_legs(SEGMENTS, AID)
    plan = rp.watch_plan("Trail du lac", legs, 4500, 9000, {"carbs_g_h": 60, "water_ml_h": 500,
                                                           "water_hot_ml_h": 800}, hot=True)
    steps = plan["workoutSegments"][0]["workoutSteps"]
    assert plan["workoutName"] == "Trail du lac · 2:30:00" and len(steps) == 5
    assert steps[0]["endConditionValue"] == 4000 and "Km 4 à 1:20:00" in steps[0]["description"]
    assert "Jusqu'à Refuge : 100 g de glucides et 1350 ml" in steps[0]["description"]
    assert steps[2]["endCondition"]["conditionTypeKey"] == "lap.button"
    assert "arrivée visée 1:40:00" in steps[2]["description"] and "Jusqu'à Arrivée" in steps[2]["description"]
    assert all(s["targetType"]["workoutTargetTypeKey"] == "no.target" for s in steps)


def test_fuel_settings_are_checked():
    assert settings.VALIDATORS["fuel"]({"carbs_g_h": 60, "water_ml_h": None}) == {"carbs_g_h": 60,
                                                                                 "water_ml_h": None}
    for bad in ({"carbs_g_h": 500}, {"water_ml_h": "beaucoup"}, {"sel": 1}):
        with pytest.raises(ValueError):
            settings.VALIDATORS["fuel"](bad)


def test_legs_from_the_real_trail_estimator():
    from app import trail
    from app.track_parser import parse_route
    from tests.test_trail import DAY, SLOPE_MODEL, eff, gpx, line
    lats, lons, eles = parse_route(gpx(line(12, lambda d: 300 - abs(d - 6000) * 0.05)))
    stations = [{"km": 6.0, "name": "Sommet", "stop_min": 5.0}, {"km": 9.0, "name": "Ferme", "stop_min": 2.0}]
    r = trail.predict_trail(trail.route_profile(lats, lons, eles), SLOPE_MODEL,
                            [eff("distance", 10000, 3000, "2026-10-01")], DAY, aid_stations=stations)
    legs = rp.trail_legs(r["segments"], r["aid_stations"])
    assert [x["name"] for x in legs if x.get("stop")] == ["Sommet", "Ferme"]
    assert [x["seconds"] for x in legs if x.get("stop")] == [300, 120]
    assert sum(x["seconds"] for x in legs) == pytest.approx(r["realistic_s"], abs=3)
    assert sum(x["end_km"] - x["start_km"] for x in legs) == pytest.approx(r["distance_m"] / 1000, abs=0.05)
    times = [x["passage_s"] for x in legs]
    assert times == sorted(times) and all(x["seconds"] > 0 for x in legs)
