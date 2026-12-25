"""Séances du coach envoyées sur la montre : conversion en entraînement Garmin, envoi et retrait."""
from datetime import date, timedelta

import pytest
from garminconnect import GarminConnectNotFoundError
from garminconnect.workout import RunningWorkout

from app import coach_workouts as cw
from app import db, watch

P = {"threshold": 270.0, "vma": 225.0, "easy": 350.0, "lthr": 170, "hr_max": 188, "easy_hr": (130, 145),
     "easy_vam": 500, "race": None}
DAY = date(2026, 12, 29)


def every_session():
    """Toutes les séances du catalogue, à tous les paliers, normales et raccourcies."""
    out = [s for f in cw.library(P) for s in f["sessions"]]
    makes = (cw.seuil, cw.vma, cw.pyramid, cw.hills_short, cw.hills_long, cw.race_pace, cw.tempo, cw.fartlek,
             cw.hill_sprints, cw.hills_medium, cw.uphill_tempo, cw.power_hike, cw.downhill)
    for make in makes:
        out += [make(level, P, compact=c) for level in range(7) for c in (False, True)]
    for kind, pace in (("5k", 240), ("10k", 250), ("semi", 265), ("marathon", 285)):
        q = {**P, "race_kind": kind, "race": pace}
        out += [cw.race_pace(level, q) for level in range(6)] + [cw.reminder(False, q)]
        out += [cw.long_run(v, m, q) for v in ("allure", "variations", "progressive") for m in (80, 120, 150)]
    out += [cw.reminder(True, P), cw.demi_cooper(P), cw.strides(50, P), cw.steady_run(60, P, True)]
    out += [cw.resize(cw.seuil(2, P), 20, P)]
    return out


def minutes_of(steps, pace_s=None):
    """Durée des étapes de la montre ; distances ramenées à l'allure donnée."""
    total = 0.0
    for st in steps:
        if "times" in st:
            inner = minutes_of(st["steps"], pace_s) * st["times"]
            total += inner - (st["steps"][-1]["value"] / 60 if st["skip_last"] else 0)
        elif st["end"] == "time":
            total += st["value"] / 60
        elif st["end"] == "distance":
            total += st["value"] / 1000 * pace_s / 60
    return total


def distance_pace(session):
    """Allure (s/km) des efforts en distance de la séance, déduite de leur durée prévue."""
    for st in session["steps"]:
        found = watch._effort(st) if st["kind"] == "work" else None
        if found and found[1]["end"] == "distance":
            return st["minutes"] * 60 / (found[0] * found[1]["value"] / 1000)
    return 300.0


def test_every_session_keeps_its_duration_and_its_repeats():
    for s in every_session():
        steps = watch.watch_steps(s)
        planned = sum(x["minutes"] for x in s["steps"])
        if not any(st.get("end") == "lap" for st in steps):
            assert minutes_of(steps, distance_pace(s)) == pytest.approx(planned, abs=1.0), s["label"]
        repeated = sum("×" in x["text"] for x in s["steps"])
        assert sum("times" in st for st in steps) == repeated, s["label"]


def test_vma_repeats_by_distance_without_the_last_rest():
    steps = watch.watch_steps(cw.vma(3, P))
    assert [st.get("kind", "repeat") for st in steps] == ["warmup", "repeat", "cooldown"]
    group = steps[1]
    assert group["times"] == 6 and group["skip_last"]
    assert (group["steps"][0]["end"], group["steps"][0]["value"]) == ("distance", 600)
    assert (group["steps"][1]["end"], group["steps"][1]["value"]) == ("time", 120)


def test_30_30_hills_and_pyramid():
    group = watch.watch_steps(cw.vma(0, P))[1]
    assert group["times"] == 12 and not group["skip_last"]
    assert [x["value"] for x in group["steps"]] == [30, 30]
    group = watch.watch_steps(cw.hills_short(0, P))[1]          # redescente après chaque côte
    assert group["times"] == 8 and not group["skip_last"] and [x["value"] for x in group["steps"]] == [30, 90]
    steps = watch.watch_steps(cw.pyramid(0, P))
    assert [x["value"] for x in steps[1:-1]] == [60, 30, 120, 60, 180, 90, 120, 60, 60]


def test_unreadable_step_stays_one_block_with_its_text():
    s = {"type": "x", "label": "Surprise", "minutes": 30, "steps": [
        {"kind": "work", "text": "5 × 3 min au feeling", "minutes": 30, "target": ""}]}      # 15 min, pas 30
    assert watch.watch_steps(s) == [{"kind": "work", "end": "time", "value": 1800,
                                     "note": "5 × 3 min au feeling"}]


def test_workout_has_no_target_and_fits_garmin_model():
    for s in every_session():
        payload = watch.workout(s)
        model = RunningWorkout(**payload)                       # structure attendue par la librairie
        assert model.workoutSegments[0].workoutSteps
        orders = []
        for st in payload["workoutSegments"][0]["workoutSteps"]:
            for x in [st, *st.get("workoutSteps", [])]:
                orders.append(x["stepOrder"])
                if x["type"] == "ExecutableStepDTO":
                    assert x["targetType"]["workoutTargetTypeKey"] == "no.target"
                    assert "targetValueOne" not in x and len(x.get("description", "")) <= watch.NOTE_MAX
        assert orders == list(range(1, len(orders) + 1))


# ---------- envoi ----------

class Garmin:
    def __init__(self):
        self.workouts, self.calendar, self.next_id, self.fail_schedule = {}, {}, 100, False

    def upload_workout(self, payload):
        self.next_id += 1
        self.workouts[str(self.next_id)] = payload
        return {"workoutId": self.next_id}

    def update_workout(self, workout_id, payload):
        if workout_id not in self.workouts:
            raise GarminConnectNotFoundError("404")
        self.workouts[workout_id] = payload

    def schedule_workout(self, workout_id, day):
        if self.fail_schedule:
            raise RuntimeError("panne")
        self.next_id += 1
        self.calendar[str(self.next_id)] = (workout_id, day)
        return {"workoutScheduleId": self.next_id}

    def unschedule_workout(self, schedule_id):
        if schedule_id not in self.calendar:
            raise GarminConnectNotFoundError("404")
        del self.calendar[schedule_id]

    def delete_workout(self, workout_id):
        if workout_id not in self.workouts:
            raise GarminConnectNotFoundError("404")
        del self.workouts[workout_id]


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.migrate(c)
    yield c
    c.close()


def test_send_then_update_then_remove(conn):
    g = Garmin()
    g.workouts["1"] = {"workoutName": "À moi"}                  # entraînement personnel, jamais touché
    watch.send(conn, g, DAY, cw.seuil(0, P))
    assert len(g.workouts) == 2 and [d for _, d in g.calendar.values()] == ["2026-12-29"]
    watch.send(conn, g, DAY, cw.tempo(0, P))                    # autre proposition choisie : remplacée
    assert len(g.workouts) == 2 and len(g.calendar) == 1
    assert any(w["workoutName"].startswith("Tempo") for w in g.workouts.values())
    assert watch.remove(conn, g, DAY) and not watch.remove(conn, g, DAY)
    assert list(g.workouts) == ["1"] and not g.calendar and watch.sent(conn) == {}


def test_failed_scheduling_leaves_no_duplicate(conn):
    g = Garmin()
    g.fail_schedule = True
    with pytest.raises(RuntimeError):
        watch.send(conn, g, DAY, cw.seuil(0, P))
    assert watch.sent(conn)["2026-12-29"]["schedule_id"] is None
    g.fail_schedule = False
    watch.send(conn, g, DAY, cw.seuil(0, P))
    assert len(g.workouts) == 1 and len(g.calendar) == 1


def test_workout_deleted_in_garmin_is_created_again_or_forgotten(conn):
    g = Garmin()
    watch.send(conn, g, DAY, cw.seuil(0, P))
    g.workouts.clear()
    g.calendar.clear()
    watch.send(conn, g, DAY, cw.seuil(0, P))
    assert len(g.workouts) == 1 and len(g.calendar) == 1
    g.workouts.clear()
    g.calendar.clear()
    assert watch.remove(conn, g, DAY) and watch.sent(conn) == {}


def test_annotate_states(conn):
    s = {**cw.seuil(0, P), "date": DAY.isoformat(), "status": "à venir"}
    race = {"type": "course", "date": (DAY + timedelta(days=1)).isoformat(), "status": "à venir", "steps": [],
            "minutes": 90}
    past = {**cw.tempo(0, P), "date": (DAY - timedelta(days=1)).isoformat(), "status": "passée"}

    def state():
        week = watch.annotate({"sessions": [dict(s), dict(race), dict(past)]}, watch.sent(conn))
        return [x.get("watch", {}).get("state") for x in week["sessions"]]
    assert state() == ["new", None, None]
    watch.send(conn, Garmin(), DAY, s)
    assert state() == ["sent", None, None]
    s.update(cw.seuil(1, P))
    assert state() == ["changed", None, None]
    assert watch.annotate(None, {}) is None
