"""Sorties simulées en terrain vallonné, lieu imaginaire : approche plate variable, une montée toujours
par le même chemin en lacets, puis la descente. Aucune donnée réelle."""
import numpy as np

LAT0, LON0 = 44.0, 3.0
M_LAT = 111_195.0
M_LON = M_LAT * np.cos(np.radians(LAT0))


def _densify(pts, step=5.0):
    pts = np.asarray(pts, dtype=float)
    d = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(pts[:, :2], axis=0).T))])
    grid = np.arange(0, d[-1], step)
    return np.column_stack([np.interp(grid, d, pts[:, k]) for k in range(3)])


def climb_path(side=1, top=260.0):
    """Lacets de 2 km et `top` m de D+, vers le nord ; side=-1 : un autre versant."""
    z = np.linspace(200, 200 + top, 11)
    return [(side * (0 if k % 2 == 0 else 180), k * 75, z[k]) for k in range(11)]


def route(approach_m, exit_m, extra_top=0.0, side=1, repeats=1):
    """(x, y, z) d'une boucle ; extra_top : monter plus haut que la montée commune."""
    up = climb_path(side)
    if extra_top:
        x, y, z = up[-1]
        up = [*up, (x + 300, y + 400, z + extra_top)]
    pts = [(-approach_m, -300, 200), (-50, -60, 200)]
    for _ in range(repeats):
        x, y, _z = up[-1]
        pts += [*up, (x + 700, y - 500, 330), (400, -100, 200), (-40, -50, 200)]
    return _densify([*pts, (-60, -exit_m, 200)])


def run(xyz, vam=800.0, flat=3.0, hr0=150, noise=0.0, seed=0, every_s=2, cadence=84):
    """Points pour fit_builder : vitesse selon la pente, FC lissée ; bruit GPS en mètres."""
    rng = np.random.default_rng(seed)
    step = np.hypot(*np.diff(xyz[:, :2], axis=0).T)
    dz = np.diff(xyz[:, 2])
    downhill = np.where(dz < -0.2, flat * 1.1, flat)
    speed = np.where(dz > 0.2, vam / 3600 * step / np.maximum(dz, 1e-6), downhill)
    speed = np.minimum(speed, flat * 1.2)
    t = np.concatenate([[0], np.cumsum(step / speed)])
    d = np.concatenate([[0], np.cumsum(step)])
    grid = np.arange(0, t[-1], every_s)
    effort = np.interp(grid, t[1:], np.where(dz > 0.2, 18.0, np.where(dz < -0.2, -12.0, 0.0)))
    hr = np.empty(grid.size)
    hr[0] = hr0 - 30
    for i in range(1, grid.size):
        hr[i] = hr[i - 1] + (hr0 + effort[i] - hr[i - 1]) * every_s / 40
    x, y, z = (np.interp(grid, t, xyz[:, k]) for k in range(3))
    drift = np.cumsum(rng.normal(0, 1, (grid.size, 2)), axis=0)       # bruit lent, comme un vrai GPS
    drift = noise * drift / max(np.abs(drift).max(), 1e-9)
    return [{"t": int(g), "distance_m": float(np.interp(g, t, d)), "lat": LAT0 + (y[i] + drift[i, 0]) / M_LAT,
             "lon": LON0 + (x[i] + drift[i, 1]) / M_LON, "altitude_m": float(z[i]),
             "heart_rate": int(round(hr[i])), "cadence": cadence, "speed_mps": flat}
            for i, g in enumerate(grid)]
