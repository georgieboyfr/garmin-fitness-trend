"""FC aberrante : les défauts des capteurs sont écartés, les vraies FC gardées."""
import numpy as np
import pytest

from app.hr_clean import clean

T = np.arange(3600.0)


def body(speed, seed=0):
    """FC qui suit la vitesse avec l'inertie d'un cœur (30 s, plutôt vive)."""
    rng = np.random.default_rng(seed)
    hr = np.empty(speed.size)
    hr[0] = 95
    for i in range(1, speed.size):
        hr[i] = hr[i - 1] + (60 + 33 * speed[i] - hr[i - 1]) / 30
    return np.round(hr + rng.normal(0, 1, speed.size))


def cadence(speed, seed=0):
    return np.round((150 + 9 * speed + np.random.default_rng(seed).normal(0, 2, speed.size)) / 2)


def check(speed, hr=None, seed=0):
    return clean(T, body(speed, seed) if hr is None else hr, cadence(speed, seed), np.cumsum(speed))


@pytest.mark.parametrize("name", ["footing", "30/30", "6 x 3 min", "fartlek", "tempo", "pauses"])
def test_true_heart_rate_is_never_touched(name):
    for seed in range(8):
        rng = np.random.default_rng(seed)
        speed = {"footing": np.full(3600, 2.8), "30/30": np.where((T // 30) % 2, 5.2, 2.4),
                 "6 x 3 min": np.where(T % 300 < 180, 4.6, 2.2),
                 "fartlek": np.repeat(rng.uniform(2, 5, 60), 60),
                 # FC de croisière égale à la cadence : vraie, et gardée
                 "tempo": np.where(T < 900, 2.7, 3.7),
                 "pauses": np.where(T % 600 < 60, 0.05, 3.3)}[name] + rng.normal(0, 0.05, 3600)
        r = check(speed, seed=seed)
        assert (r["spike_s"], r["lock_s"]) == (0, 0)


@pytest.mark.parametrize("start,end", [(0, 900), (1200, 2100), (2700, 3600)])
def test_cadence_lock_is_dropped_and_filled_for_load(start, end):
    speed = np.full(3600, 2.8)
    true = body(speed)
    hr = true.copy()
    hr[start:end] = cadence(speed)[start:end] * 2
    r = check(speed, hr)
    assert 890 <= r["lock_s"] <= 920 and not r["unreliable"]
    assert np.isnan(r["hr"][start + 10:end - 10]).all() and np.nanmax(r["hr"]) < 160
    middle = slice(max(start, 300), end)
    assert r["load_hr"][middle].mean() == pytest.approx(true[middle].mean(), abs=3)
    assert np.isfinite(r["load_hr"]).all()


def test_spike_is_dropped_and_drop_out_too():
    speed = np.full(3600, 2.8)
    hr = body(speed)
    hr[600:606], hr[2000:2008] = 215, 70
    r = check(speed, hr)
    assert 14 <= r["spike_s"] <= 24 and r["lock_s"] == 0
    assert np.nanmax(r["hr"]) < 160 and np.nanmin(r["hr"][300:]) > 140


def test_mostly_wrong_is_flagged_and_missing_data_is_fine():
    speed = np.full(3600, 2.8)
    hr = body(speed)
    hr[600:3000] = cadence(speed)[600:3000] * 2
    assert check(speed, hr)["unreliable"]
    empty = clean(T, np.full(3600, np.nan), cadence(speed), np.cumsum(speed))
    assert np.isnan(empty["hr"]).all() and empty["spike_s"] == 0
    assert clean(T, body(speed), None, None)["lock_s"] == 0         # sans cadence : pics seulement
