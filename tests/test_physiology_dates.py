"""FC max et LTHR datées, FC d'origine gardée, découplage sur la VAP."""
from datetime import date

import numpy as np
import pytest

from app import metrics, metrics_job, settings
from tests.test_climb_routes import NoDem, add, conn, process  # noqa: F401


def flat(hr=140, n=720, lock=None):
    rows = [{"t": i * 5, "distance_m": i * 14.0, "lat": 44.0 + i * 1.2e-4, "lon": 3.0, "altitude_m": 200.0,
             "heart_rate": hr, "cadence": 87} for i in range(n)]
    for i in range(*(lock or (0, 0))):
        rows[i]["heart_rate"] = 174
    return rows


def hrss(conn):  # noqa: F811
    return {r[0]: round(r[1], 1) for r in conn.execute("SELECT activity_id, hrss FROM activity_metrics")}


def test_dated_change_keeps_the_past(conn, config):  # noqa: F811
    add(conn, config, 1, flat(), "2025-06-01")
    add(conn, config, 2, flat(), "2026-06-01")
    process(conn, config)
    before = hrss(conn)
    assert before[1] == before[2]
    old = metrics_job.params_of(config, conn)
    metrics_job.set_params(config, conn, {"lthr": old["lthr"] - 5}, since=date(2026, 1, 1))
    assert metrics_job.pending_metrics(conn, config) == [2]                    # seule la sortie d'après
    process(conn, config)
    after = hrss(conn)
    assert after[1] == before[1] and after[2] > before[2]
    assert metrics_job.pending_metrics(conn, config) == []
    with pytest.raises(ValueError):
        metrics_job.set_params(config, conn, {"lthr": 160}, since=date(2025, 12, 1))  # avant le dernier
    # sans date : correction de la valeur en vigueur, le passé daté ne bouge pas
    metrics_job.set_params(config, conn, {"lthr": old["lthr"] - 8})
    assert metrics_job.pending_metrics(conn, config) == [2]
    metrics_job.forget_change(conn, "2026-01-01")
    assert metrics_job.pending_metrics(conn, config) == [1, 2]
    with pytest.raises(ValueError):
        metrics_job.forget_change(conn, "2026-01-01")
    with pytest.raises(ValueError):
        settings.update(conn, "physiology", {"history": [{"until": "hier"}]})


def test_lock_does_not_inflate_load_and_can_be_kept(conn, config):  # noqa: F811
    add(conn, config, 1, flat())
    add(conn, config, 2, flat(lock=(240, 420)))                                # 15 min à 174, cadence 174
    process(conn, config)
    clean = hrss(conn)
    assert clean[2] == pytest.approx(clean[1], rel=0.01)
    row = conn.execute("SELECT * FROM activity_metrics WHERE activity_id=2").fetchone()
    assert row["hr_lock_s"] > 850 and row["max_hr"] == 140 and row["avg_hr"] == pytest.approx(140)
    metrics_job.keep_original_hr(conn, 2, True)
    process(conn, config)
    assert hrss(conn)[2] > 1.2 * clean[1]
    metrics_job.keep_original_hr(conn, 2, False)
    process(conn, config)
    assert hrss(conn)[2] == clean[2]


def test_decoupling_on_equivalent_distance():
    t = np.arange(0, 5401.0)
    d = t * 2.5
    hills = 1 + 0.4 * np.sin(t / 200)                                          # relief réparti
    eq = np.concatenate([[0], np.cumsum(hills[1:] * 2.5)])
    drift = np.where(t < 2700, 145.0, 158.0)
    assert metrics.decoupling_gap(t, d, eq, np.full(t.size, 145.0)) == pytest.approx(0, abs=1.5)
    assert metrics.decoupling_gap(t, d, eq, drift) == pytest.approx(8.2, abs=1.5)
    up_then_down = np.concatenate([[0], np.cumsum(np.where(t[1:] < 2700, 1.8, 0.9) * 2.5)])
    assert metrics.decoupling_gap(t, d, up_then_down, drift) is None           # moitiés incomparables
    assert metrics.decoupling_gap(t[:3000], d[:3000], eq[:3000], drift[:3000]) is None
