"""
Coach : charge et fitness du coureur (fonctions pures). État de départ, charge par heure de ses
sorties faciles et de ses séances, pics de charge écartés, périodes où sa fitness a monté, modèle de
Banister jour par jour, monotonie. Tout est appris sur ses sorties, avec des valeurs par défaut.
"""
import math
from datetime import date, timedelta
from statistics import median, pstdev, quantiles

from . import coach_workouts as wk
from . import estimator, stats

TAU = stats.TAU_FITNESS
WEEK_DECAY = math.exp(-7 / TAU)  # fitness gardée d'une semaine sur l'autre sans charge
EASY_MAX_HARD_SHARE = 0.10      # sortie facile : moins de 10 % du temps en zone 3 et plus
QUALITY_MIN_HARD_SHARE = 0.20   # séance : au moins 20 %
DEFAULT_RATES = (60.0, 85.0)    # HRSS par heure à défaut : endurance, séance (100 = 1 h au seuil)
RATE_DAYS = 365
TRAIL_GAIN_PER_KM = 15.0        # sortie de trail : plus de 15 m de D+ par km
DEFAULT_EASY_VAM = 300          # m de D+ par heure en endurance, à défaut de sorties trail faciles
# mélange appris sur les périodes où la fitness du coureur a monté (demande de Greg du 4 novembre 2026)
RISE_DAYS = 56                  # fenêtre de 8 semaines
RISE_MIN = 5.0                  # hausse de fitness d'au moins 5 points
RISE_MIN_PERIODS = 2            # au moins 2 périodes, sinon le 80/20 par défaut
CONTINUE_WEEKS = 12             # « sans plan » : charge typique des semaines pleines passées, autant
CONTINUE_MAX_WEEKS = 52         # que le plan en compte, entre 12 et 52
SPIKE_WEEKS = 52                # pics de charge : semaines comparées aux 52 précédentes
SPIKE_MIN_WEEKS = 8
MONOTONY_WEEKS = 52             # monotonie : comparée aux semaines courues de l'année
_SPIKES: dict = {}              # mémo : mêmes sorties, même jour (une page recalcule plusieurs plans)


def monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


# ---------- état de départ et modèle de Banister ----------

def fitness_state(acts, today: date) -> dict:
    """Fitness à la veille de la semaine en cours (point de départ du plan) et pic des 12 mois."""
    daily = estimator._daily_load(acts)
    start_day = monday(today) - timedelta(days=1)
    if not daily:
        return {"fitness": 0.0, "fatigue": 0.0, "peak_12m": 0.0, "daily": {}}
    series = stats.banister(daily, min(daily), max(start_day, min(daily)))
    year_ago = start_day - timedelta(days=365)
    peak = max((p["fitness"] for p in series if p["date"] > year_ago), default=0.0)
    return {"fitness": round(series[-1]["fitness"], 1), "fatigue": series[-1]["fatigue"],
            "peak_12m": round(peak, 1), "daily": daily}


def weekly_load_for(fitness_now: float, fitness_next: float) -> float:
    """Charge hebdomadaire (répartie sur la semaine) qui fait passer la fitness de l'une à l'autre."""
    return max(0.0, 7 * (fitness_next - fitness_now * WEEK_DECAY) / (1 - WEEK_DECAY))


def fitness_after(fitness_now: float, load: float) -> float:
    return load / 7 + (fitness_now - load / 7) * WEEK_DECAY


def run_model(state: dict, start: date, race_date: date, today: date, future) -> dict:
    """Fitness et fatigue jour par jour (modèle de Banister) de `start` à la veille de la course :
    charge réelle avant aujourd'hui, puis future(jour). Série quotidienne, fitness d'aujourd'hui,
    plus haute fitness, fitness et fraîcheur (forme : fitness − fatigue) le matin de la course."""
    k_fit, k_fat = 1 - math.exp(-1 / stats.TAU_FITNESS), 1 - math.exp(-1 / stats.TAU_FATIGUE)
    fit, fat = state["fitness"], state["fatigue"]
    out = {"today_fitness": None, "peak_fitness": fit, "week_end": {}, "series": []}
    d = start
    while d < race_date:
        if d == today:
            out["today_fitness"] = fit
        load = state["daily"].get(d, 0.0) if d < today else future(d)
        fit += (load - fit) * k_fit
        fat += (load - fat) * k_fat
        out["peak_fitness"] = max(out["peak_fitness"], fit)
        out["week_end"][monday(d).isoformat()] = fit
        out["series"].append({"date": d.isoformat(), "fitness": round(fit, 1), "form": round(fit - fat, 1)})
        d += timedelta(days=1)
    if out["today_fitness"] is None:
        out["today_fitness"] = fit
    out["race_fitness"], out["race_form"] = fit, fit - fat
    return out


def session_load(s: dict, rates: dict) -> float:
    """Charge prévue d'une séance (HRSS) : coach_workouts.estimated_load."""
    return wk.estimated_load(s, rates)


def planned_by_day(weeks: list[dict], rates: dict) -> dict:
    """Charge prévue par jour : séances du plan, hors course principale et sorties optionnelles."""
    planned = {}
    for w in weeks:
        for s in w["sessions"]:
            if not s.get("main") and not s.get("optional") and s.get("minutes"):
                planned[s["date"]] = planned.get(s["date"], 0.0) + session_load(s, rates)
    return planned


def simulate(state: dict, weeks: list[dict], rates: dict, today: date, race_date: date,
             baseline: dict | None = None) -> dict:
    """Plan : séances prévues à partir d'aujourd'hui. Comparaison « sans plan » : la semaine typique
    des dernières semaines pleines (moyenne de leur moitié centrale), prolongée sans affûtage ; pas
    la moyenne de toutes, que quelques grosses semaines tirent vers le haut."""
    planned = planned_by_day(weeks, rates)
    start = date.fromisoformat(weeks[0]["monday"])
    out = run_model(state, start, race_date, today, lambda d: planned.get(d.isoformat(), 0.0))
    # « sans plan » : la semaine typique d'une période aussi longue que le plan (12 semaines au moins,
    # 52 au plus), pour ne pas prolonger un été en montagne sur tout un hiver
    n = min(CONTINUE_MAX_WEEKS, max(CONTINUE_WEEKS, len(weeks)))
    base = state["daily"] if baseline is None else baseline       # charge par jour, sans l'exceptionnel
    weeks_load = [sum(base.get(start - timedelta(weeks=w, days=-i), 0.0) for i in range(7))
                  for w in range(1, n + 1)]
    middle = sorted(weeks_load)[n // 4:n - n // 4]
    typical = sum(middle) / len(middle)
    out["continue"] = run_model(state, start, race_date, today, lambda d: typical / 7)
    out["continue"]["weekly_load"] = round(typical)
    out["continue"]["weeks"] = n
    return out


# ---------- ce que le coureur fait d'habitude ----------

def load_rates(acts, today: date) -> dict:
    """Charge par heure (HRSS/h) des sorties faciles et des séances du coureur sur 12 mois, et son
    allure habituelle en endurance (sorties faciles sur route plate), pour donner une distance."""
    since = today - timedelta(days=RATE_DAYS)
    easy, quality, steady, paces, climbs, q_min = [], [], [], [], [], []
    for a in acts:
        moving = a.get("moving_duration_s") or 0
        zones = [a.get(f"zone{i}_s") or 0 for i in range(1, 6)]
        if a["start"].date() < since or not a.get("hrss") or moving < 1200 or sum(zones) <= 0:
            continue
        hard = sum(zones[2:]) / sum(zones)
        rate = a["hrss"] / (moving / 3600)
        if hard < EASY_MAX_HARD_SHARE:
            easy.append(rate)
            km = a.get("distance_km")
            if km and (a.get("gain_m") or 0) / km > TRAIL_GAIN_PER_KM:
                climbs.append(a["gain_m"] / (moving / 3600))
            if km and a.get("terrain") == "road" and (a.get("gain_m") or 0) / km < stats.FLAT_MAX_GAIN_PER_KM:
                paces.append(moving / a["distance_km"])
        elif hard >= QUALITY_MIN_HARD_SHARE:
            quality.append(rate)
            q_min.append(moving / 60)
        else:
            steady.append(rate)
    e = round(median(easy), 1) if len(easy) >= 3 else DEFAULT_RATES[0]
    q = round(median(quality), 1) if len(quality) >= 3 else DEFAULT_RATES[1]
    return {"steady": round(median(steady), 1) if len(steady) >= 3 else round((e + q) / 2, 1),
            "quality_min": round(median(q_min)) if len(q_min) >= 3 else None,
            "easy": e, "quality": q, "personal": len(easy) >= 3, "easy_n": len(easy),
            "quality_n": len(quality),
            "easy_pace": round(median(paces), 1) if len(paces) >= 3 else None,
            "easy_vam": round(median(climbs)) if len(climbs) >= 3 else DEFAULT_EASY_VAM,
            "easy_vam_personal": len(climbs) >= 3}


def run_kind(a: dict) -> str | None:
    zones = [a.get(f"zone{i}_s") or 0 for i in range(1, 6)]
    if sum(zones) <= 0:
        return None
    hard = sum(zones[2:]) / sum(zones)
    return "easy" if hard < EASY_MAX_HARD_SHARE else "hard" if hard >= QUALITY_MIN_HARD_SHARE else "steady"


def load_spikes(acts, today: date) -> dict:
    """Pics de charge du coureur : semaines dont la charge dépasse la borne haute de Tukey (Q3 +
    1,5 × écart interquartile) de ses semaines courues de l'année précédente (règle standard des
    valeurs aberrantes, sans seuil à régler, qui suit l'évolution du coureur) ; un séjour de
    plusieurs grosses sorties d'affilée en fait un, pas une longue sortie isolée. {lundi : facteur
    qui ramène la semaine à la borne}."""
    key = (today, len(acts), round(sum(a.get("hrss") or 0 for a in acts), 3),
           max((a["start"] for a in acts), default=None))       # empreinte des sorties
    if key in _SPIKES:
        return _SPIKES[key]
    weekly = {}
    for a in acts:
        if a.get("hrss") and a["start"].date() < today:
            m = monday(a["start"].date())
            weekly[m] = weekly.get(m, 0.0) + a["hrss"]
    weeks = sorted(weekly)
    out = {}
    lo = 0
    for i, m in enumerate(weeks):                    # fenêtre glissante des 52 semaines précédentes
        while weeks[lo] < m - timedelta(weeks=SPIKE_WEEKS):
            lo += 1
        ref = [weekly[w] for w in weeks[lo:i + 1]]
        if len(ref) < SPIKE_MIN_WEEKS:
            continue
        q1, _, q3 = quantiles(ref, n=4)
        fence = q3 + 1.5 * (q3 - q1)
        if weekly[m] > fence > 0:
            out[m] = fence / weekly[m]
    if len(_SPIKES) > 32:
        _SPIKES.clear()
    _SPIKES[key] = out
    return out


def ordinary(acts, today: date, race_ids=(), keep_races: bool = False) -> list[dict]:
    """Sorties ordinaires d'avant aujourd'hui : hors des pics de charge (load_spikes) et, sauf
    keep_races, sans les courses confirmées."""
    spikes = load_spikes(acts, today)
    return [a for a in acts if a["start"].date() < today and monday(a["start"].date()) not in spikes
            and (keep_races or a.get("id") not in race_ids)]


def smoothed_daily(acts, today: date, race_ids=(), keep_races: bool = True) -> dict:
    """Charge par jour d'avant aujourd'hui, les semaines de pic ramenées à la borne de Tukey."""
    spikes = load_spikes(acts, today)
    daily = {}
    for a in acts:
        d = a["start"].date()
        if a.get("hrss") and d < today and (keep_races or a.get("id") not in race_ids):
            daily[d] = daily.get(d, 0.0) + a["hrss"] * spikes.get(monday(d), 1.0)
    return daily


def rising_periods(acts, today: date, race_ids=()) -> dict | None:
    """Ce qui a fait monter la fitness du coureur : périodes de 8 semaines où sa fitness, calculée
    sans les courses et avec les pics de charge ramenés à la borne (load_spikes), a
    gagné au moins 5 points, sans chevauchement ; sorties, temps et charge par semaine, charge par
    heure et part du temps facile, soutenu et en séance. None sous 2 périodes."""
    if sum(1 for a in acts if a.get("hrss") and a["start"].date() < today) < 30:
        return None
    normal = [a for a in ordinary(acts, today, race_ids) if a.get("hrss")]
    daily = smoothed_daily(acts, today, race_ids, keep_races=False)
    if not daily:
        return None
    fit = {p["date"]: p["fitness"] for p in stats.banister(daily, min(daily), today - timedelta(days=1))}
    days = sorted(fit)
    rises = sorted(((fit[days[i + RISE_DAYS]] - fit[days[i]], days[i]) for i in range(len(days) - RISE_DAYS)),
                   reverse=True)
    picked = []
    for rise, d0 in rises:
        if rise < RISE_MIN:
            break
        if all(abs((d0 - p).days) >= RISE_DAYS for _, p in picked):
            picked.append((rise, d0))
    if len(picked) < RISE_MIN_PERIODS:
        return None
    weeks = RISE_DAYS / 7
    per = []
    time = {"easy": 0.0, "steady": 0.0, "hard": 0.0}
    count = {"easy": 0, "steady": 0, "hard": 0}
    for _, d0 in picked:
        runs = [a for a in normal if d0 < a["start"].date() <= d0 + timedelta(days=RISE_DAYS)]
        per.append({"runs": len(runs) / weeks, "minutes": sum(a.get("moving_duration_s") or 0 for a in runs)
                    / 60 / weeks, "load": sum(a["hrss"] for a in runs) / weeks})
        for a in runs:
            k = run_kind(a)
            if k:
                time[k] += a.get("moving_duration_s") or 0
                count[k] += 1
    total_t, total_n = sum(time.values()) or 1, sum(count.values()) or 1
    return {"periods": len(picked), "starts": sorted(d0.isoformat() for _, d0 in picked),
            "runs_per_week": round(median(p["runs"] for p in per), 1),
            "weekly_min": round(median(p["minutes"] for p in per)),
            "weekly_load": round(median(p["load"] for p in per)),
            "rate": round(sum(p["load"] for p in per) / (sum(p["minutes"] for p in per) / 60), 1),
            "time_share": {k: round(v / total_t, 3) for k, v in time.items()},
            "count_share": {k: round(v / total_n, 3) for k, v in count.items()}}


# ---------- monotonie (étape 9) ----------

def foster(loads: list[float]) -> float | None:
    """Monotonie de Foster (1998) d'une semaine : moyenne / écart-type des charges des 7 jours,
    repos compris. Haute quand tous les jours se ressemblent."""
    mean = sum(loads) / len(loads)
    sd = pstdev(loads)
    return round(mean / sd, 2) if sd > 0 and mean > 0 else None


def monotony(acts, today: date, week: dict | None = None, rates: dict | None = None) -> dict | None:
    """Monotonie de la semaine dernière et de la semaine prévue, face aux semaines courues de
    l'année du coureur ; alerte au-delà de sa borne haute de Tukey (Q3 + 1,5 × écart interquartile) :
    le seuil de 2 souvent cité n'est pas confirmé, chacun a le sien."""
    daily = {}
    for a in acts:
        if a.get("hrss") and a["start"].date() < today:
            daily[a["start"].date()] = daily.get(a["start"].date(), 0.0) + a["hrss"]
    this = monday(today)
    values = []
    for k in range(MONOTONY_WEEKS, 0, -1):
        m = this - timedelta(weeks=k)
        v = foster([daily.get(m + timedelta(days=i), 0.0) for i in range(7)])
        if v is not None:
            values.append((m, v))
    if len(values) < SPIKE_MIN_WEEKS:
        return None
    q1, _, q3 = quantiles([v for _, v in values], n=4)
    fence = round(q3 + 1.5 * (q3 - q1), 2)
    last_week = this - timedelta(weeks=1)
    last = next((v for m, v in values if m == last_week), None)
    planned = None
    if week and rates:
        loads = [0.0] * 7
        for x in week["sessions"]:
            if not x.get("main") and not x.get("optional") and x.get("minutes"):
                loads[x["weekday"]] += session_load(x, rates)
        planned = foster(loads)
    return {"last": last, "planned": planned, "usual": [round(q1, 2), round(q3, 2)], "fence": fence,
            "high_last": last is not None and last > fence,
            "high_planned": planned is not None and planned > fence}
