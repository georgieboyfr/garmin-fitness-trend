"""
FC aberrante écartée avant les calculs (fonctions pures).

Deux défauts des capteurs, l'optique du poignet surtout, faussent la charge :

- pic isolé : la FC s'écarte de plus de SPIKE_BPM de la médiane de la minute qui l'entoure, moins de
  SPIKE_MAX_S secondes, avec un saut d'au moins FAST_BPM en FAST_S secondes à l'aller et au retour.
  Même entre deux répétitions très vives, le cœur suit plus lentement ;
- FC calée sur la cadence : le capteur compte les pas au lieu des battements. La FC colle à la cadence
  (à LOCK_BPM près) pendant au moins LOCK_MIN_S, et elle y entre ou en sort par un saut d'au moins
  FAST_BPM en FAST_S secondes alors que la vitesse est stable depuis STABLE_S secondes. Sans ce
  saut, rien ne prouve l'erreur : on peut courir à 170 battements et 170 pas par minute.

Les points écartés deviennent « sans FC » pour les moyennes, zones, records et relations FC / vitesse.
Pour la charge seulement, un passage écarté est comblé en ligne droite entre les FC sûres qui
l'entourent : l'effort a bien eu lieu, le compter pour zéro serait une autre erreur.
Dans le doute, la FC est gardée. Le coureur peut toujours rétablir la FC d'origine sur la fiche.
"""
import numpy as np

SPIKE_BPM = 25.0
SPIKE_MAX_S = 20
SPIKE_WINDOW_S = 61
LOCK_BPM = 4.0
LOCK_MIN_S = 120
LOCK_BRIDGE_S = 15              # écarts plus courts que cela à l'intérieur d'un passage calé
FAST_BPM = 15.0                 # saut impossible pour un cœur : 15 battements...
FAST_S = 5                      # ... en 5 s (une FC qui rattrape un effort vif prend 10 battements au plus)
STABLE_S = 120                  # vitesse stable depuis 2 min, à moins de 10 %
STABLE_CHANGE = 0.10
EDGE_S = 15                     # le saut se cherche à moins de 15 s du bord du passage calé
MAX_GAP_S = 30                  # pas de FC ni de cadence supposée sur un trou plus long
UNRELIABLE_SHARE = 0.5          # plus de la moitié du temps écartée : FC de la sortie peu fiable


def _on_grid(grid, t, values):
    """Valeurs à chaque seconde ; NaN dans un trou de plus de MAX_GAP_S."""
    ok = np.isfinite(values) & (values > 0) & np.isfinite(t)
    if ok.sum() < 2:
        return np.full(grid.size, np.nan)
    ts, vs = t[ok], values[ok]
    out = np.interp(grid, ts, vs, left=np.nan, right=np.nan)
    k = np.clip(np.searchsorted(ts, grid), 1, ts.size - 1)
    out[(ts[k] - ts[k - 1] > MAX_GAP_S) & (grid > ts[k - 1]) & (grid < ts[k])] = np.nan
    return out


def _runs(mask) -> list[tuple[int, int]]:
    """Suites de vrai : [début, fin[."""
    edges = np.flatnonzero(np.diff(np.concatenate([[False], mask, [False]]).astype(int)))
    return list(zip(edges[::2], edges[1::2], strict=True))


def _spikes(hr) -> np.ndarray:
    half = SPIKE_WINDOW_S // 2
    padded = np.pad(hr, half, constant_values=np.nan)
    windows = np.lib.stride_tricks.sliding_window_view(padded, SPIKE_WINDOW_S)
    known = np.isfinite(windows).sum(axis=1) >= SPIKE_WINDOW_S // 2
    middle = np.full(hr.size, np.nan)
    if known.any():
        middle[known] = np.nanmedian(windows[known], axis=1)
    far = np.isfinite(middle) & np.isfinite(hr) & (np.abs(hr - middle) > SPIKE_BPM)
    out = np.zeros(hr.size, dtype=bool)
    for a, b in _runs(far):
        if b - a >= SPIKE_MAX_S:
            continue
        go, back = _fast(hr, a - FAST_S, a + FAST_S), _fast(hr, b - FAST_S, b + FAST_S)
        if go is None or back is None:
            continue
        if (hr[go + FAST_S] > hr[go]) != (hr[back + FAST_S] > hr[back]):          # aller, puis retour
            # les flancs du pic, moins écartés, en font partie
            out[max(0, a - 2):b + 2] = True
    return out


def _fast(hr, a, b) -> int | None:
    """Instant du saut le plus fort entre a et b, s'il dépasse FAST_BPM en FAST_S secondes."""
    a, b = max(0, a), min(hr.size, b + FAST_S)
    if b - a <= FAST_S:
        return None
    change = np.abs(hr[a + FAST_S:b] - hr[a:b - FAST_S])
    change = np.where(np.isfinite(change), change, 0)
    k = int(np.argmax(change))
    return a + k if change[k] >= FAST_BPM else None


def _stable(speed, at) -> bool:
    """Vitesse stable de STABLE_S secondes avant l'instant jusqu'à 30 s après, par tranches de 30 s."""
    part = speed[max(0, at - STABLE_S):at + 30]
    means = [part[k:k + 30].mean() for k in range(0, part.size - 29, 30)]
    return len(means) >= 3 and max(means) > 0 and max(means) - min(means) <= STABLE_CHANGE * max(means)


def _locked(hr, spm, speed) -> np.ndarray:
    out = np.zeros(hr.size, dtype=bool)
    close = np.isfinite(hr) & np.isfinite(spm) & (np.abs(hr - spm) <= LOCK_BPM)
    for a, b in _runs(~close):                    # petits écarts à l'intérieur d'un passage calé
        if 0 < a and b < close.size and b - a <= LOCK_BRIDGE_S:
            close[a:b] = True
    for a, b in _runs(close):
        if b - a < LOCK_MIN_S:
            continue
        enter, leave = _fast(hr, a - EDGE_S, a + FAST_S), _fast(hr, b - FAST_S, b + EDGE_S)
        enter = enter if enter is not None and _stable(speed, enter) else None
        leave = leave if leave is not None and _stable(speed, leave) else None
        if enter is not None or leave is not None:
            # du saut d'entrée au saut de sortie ; sans saut d'un côté, le bord du passage
            out[a if enter is None else min(a, enter):b if leave is None else max(b, leave + FAST_S)] = True
    return out


def clean(t, hr, cadence_rpm=None, distance=None) -> dict:
    """FC nettoyée d'une sortie. hr : FC sûre (NaN ailleurs) ; load_hr : la même, passages écartés
    comblés, pour la charge ; spike_s, lock_s : secondes écartées ; unreliable : plus de la moitié du
    temps écartée."""
    t = np.asarray(t, dtype=float)
    hr = np.asarray(hr, dtype=float)
    out = {"hr": hr, "load_hr": hr, "spike_s": 0, "lock_s": 0, "unreliable": False}
    ok = np.isfinite(t) & np.isfinite(hr) & (hr > 0)
    if ok.sum() < SPIKE_WINDOW_S or t[ok][-1] - t[ok][0] < SPIKE_WINDOW_S:
        return out
    grid = np.arange(t[ok][0], t[ok][-1] + 1)
    h = _on_grid(grid, t, hr)
    lock = np.zeros(grid.size, dtype=bool)
    if cadence_rpm is not None and distance is not None:
        d = np.asarray(distance, dtype=float)
        good = np.isfinite(d) & np.isfinite(t)
        if good.sum() > 1:
            speed = np.gradient(np.interp(grid, t[good], np.maximum.accumulate(d[good])))
            spm = _on_grid(grid, t, np.asarray(cadence_rpm, dtype=float) * 2)
            lock = _locked(h, spm, speed)
    spike = _spikes(h) & ~lock
    bad = lock | spike
    if not bad.any():
        return out
    at = np.clip(np.round(t - grid[0]), 0, grid.size - 1)
    drop = ok & bad[np.where(np.isfinite(at), at, 0).astype(int)]
    kept = ok & ~drop
    if kept.sum() < 2:
        return {**out, "unreliable": True, "lock_s": int(lock.sum()), "spike_s": int(spike.sum())}
    filled = hr.copy()
    filled[drop] = np.interp(t[drop], t[kept], hr[kept])
    return {"hr": np.where(drop, np.nan, hr), "load_hr": filled,
            "spike_s": int(spike.sum()), "lock_s": int(lock.sum()),
            "unreliable": bool(bad.sum() > UNRELIABLE_SHARE * np.isfinite(h).sum())}
