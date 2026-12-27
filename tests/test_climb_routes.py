"""Montées récurrentes : retrouvées quand le reste de la boucle change, du FIT à la page."""
from datetime import date, timedelta

import numpy as np
import pytest

from app import climb_routes as cr
from app import climbs_job, db, elevation_job, metrics_job, processing
from tests.fit_builder import build_fit
from tests.parcours import route, run

NOW = "2026-03-01T08:00:00Z"


@pytest.fixture
def conn(config):
    config.ensure_dirs()
    c = db.connect(config.db_path)
    db.migrate(c)
    yield c
    c.close()


class NoDem:
    def elevations(self, lats, lons):
        raise AssertionError("baromètre attendu")


def add(conn, config, act_id, points, day="2026-03-01"):
    with conn:
        conn.execute("INSERT INTO activities (id, start_time_utc, start_time_local, activity_type,"
                     " garmin_name, fit_status, first_seen_at, updated_at)"
                     " VALUES (?, ?, ?, 'running', 'Boucle', 'stored', ?, ?)",
                     (act_id, f"{day}T08:00:00Z", f"{day}T09:00:00", NOW, NOW))
    (config.fit_dir / f"{act_id}.fit").write_bytes(build_fit(points, garmin_product=3992))


def process(conn, config):
    processing.parse_pending(config, conn, workers=1)
    elevation_job.compute_pending(config, conn, NoDem())
    metrics_job.compute_pending(config, conn)
    climbs_job.compute(conn)


def test_same_climb_in_different_loops(conn, config):
    day = date(2026, 1, 5)
    loops = [(800, 500, 0), (2500, 300, 0), (400, 2000, 0), (1500, 900, 120), (900, 600, 0)]
    for k, (approach, exit_m, top) in enumerate(loops):
        add(conn, config, k + 1, run(route(approach, exit_m, top), vam=700 + 40 * k, noise=8, seed=k),
            (day + timedelta(weeks=k)).isoformat())
    other_side = run(route(800, 500, side=-1), vam=1500, noise=8, seed=9)
    add(conn, config, 10, other_side, "2026-02-20")
    process(conn, config)
    (climb,) = climbs_job.load(conn)
    assert [p["activity_id"] for p in climb["passes"]] == [1, 2, 3, 4, 5]      # même en montant plus haut
    assert climb["gain_m"] == pytest.approx(240, abs=6)                       # 260 m, rognés de 2 × 10
    for k, p in enumerate(climb["passes"]):
        assert p["vam"] == pytest.approx(700 + 40 * k, rel=0.05) and p["avg_hr"] > 150
    assert climb["best"]["activity_id"] == 5 and climb["last"]["rank"] == 1
    (mine,) = climbs_job.of_activity([climb], 2)
    assert mine["rank"] == 4 and mine["of"] == 5
    assert climbs_job.compute(conn) == {}                                      # rien de neuf : rien à refaire


def test_repeats_in_one_run_and_name_follows_the_place(conn, config):
    add(conn, config, 1, run(route(800, 500, repeats=3), noise=6))
    process(conn, config)
    (climb,) = climbs_job.load(conn)
    assert len(climb["passes"]) == 3 and climb["name"] is None
    assert climbs_job.rename(conn, climb["id"], "  La   butte ") == "La butte"
    # une sortie plus ancienne, un peu plus courte : la référence change, le nom reste
    add(conn, config, 2, run(route(300, 300), vam=600, noise=6, seed=3), "2026-02-01")
    process(conn, config)
    (climb,) = climbs_job.load(conn)
    assert len(climb["passes"]) == 4 and climb["name"] == "La butte"
    assert climbs_job.rename(conn, climb["id"], "") is None and climbs_job.load(conn)[0]["name"] is None
    with pytest.raises(LookupError):
        climbs_job.rename(conn, "0-0", "x")
    with pytest.raises(ValueError):
        climbs_job.rename(conn, climb["id"], "x" * 61)


def test_deleted_runs_leave_the_climb(conn, config):
    for k in range(3):
        add(conn, config, k + 1, run(route(600 + 300 * k, 500), seed=k))
    process(conn, config)
    assert len(climbs_job.load(conn)) == 1
    with conn:
        conn.execute("UPDATE activities SET deleted_in_garmin=1 WHERE id=2")
    assert climbs_job.load(conn) == []                                         # 2 passages : trop peu
    climbs_job.compute(conn)
    assert conn.execute("SELECT COUNT(*) FROM climbs").fetchone()[0] == 0


def test_trend_compares_time_and_heart_rate():
    rows = [{"activity_id": k, "duration_s": 1200.0 if k < 6 else 1140.0, "avg_hr": 165.0 if k < 6 else 161.0}
            for k in range(12)]
    assert cr.trend(rows) == {"n": 6, "pct": -5.0, "hr_bpm": -4}
    assert cr.trend(rows[:8]) is None
    slower = [{**r, "duration_s": r["duration_s"] + 90} for r in rows[6:]]           # répétitions
    assert cr.trend(rows + slower) == cr.trend(rows)
    assert cr.trend([{**r, "avg_hr": None} for r in rows])["hr_bpm"] is None


def test_points_without_position_are_ignored():
    n = 200
    alt, t = np.linspace(0, 300, n), np.arange(n) * 5.0
    nan = np.full(n, np.nan)
    assert cr.of_activity(t, np.arange(n) * 10.0, alt, nan, nan, nan) == []
