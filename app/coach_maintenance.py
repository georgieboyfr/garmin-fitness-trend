"""
Coach : maintien de forme sans course prévue (étape 7) et orientation choisie (étape 8), fonctions
pures. Plage de fitness habituelle du coureur, semaine type, reprise progressive sous la plage.
"""
from datetime import date, timedelta
from statistics import median

from . import stats
from .coach_calendar import RECOVERY_LOAD
from .coach_follow import Charged, weeks_run
from .coach_load import monday, ordinary, planned_by_day, run_model, smoothed_daily, weekly_load_for
from .coach_season import (
    CYCLE,
    LONG_MAX_MIN,
    MIN_CHARGE_BEFORE_LIGHT,
    PLAN_VERSION,
    RAMP_PER_WEEK,
    Season,
    spread,
)
from .coach_sessions import (
    MIN_LONG_MIN,
    adjust_notes,
    build_week,
    habitual_routes,
    place_test,
    suggest_routes,
)

BAND_WEEKS = 12                 # plage de fitness : tirée des 12 dernières semaines
BAND_SHARE = 0.10               # plage : médiane ± 10 %
BELOW_DAYS = 14                 # sous la plage « durablement » : 14 jours de suite
SEASON_DAYS = 14                # creux de l'an dernier à la même période, à 2 semaines près
MAINT_WEEKS = 8                 # semaines affichées : deux cycles de 3 + 1
MAINT_EPOCH = date(2024, 1, 1)  # lundi de référence du cycle quand aucune course n'est passée
TEST_EVERY = 8                  # test facultatif : une semaine sur 8, la 2e d'un cycle sur deux
TRAIL_SHARE = 0.5               # orientation trail : au moins la moitié des sorties récentes en trail
# orientation sans course : phase des séances (catalogue), route ou trail (None : selon
# l'historique), fitness visée dans la plage, sortie longue au plus (part de la sortie habituelle),
# séances de qualité au plus par semaine
ORIENTATIONS = {
    "maintien": {"label": "Maintien", "phase": "maintien", "trail": None, "goal": "center", "long": 1.0,
                 "quality": 1},
    "reprise": {"label": "Reprise", "phase": "reprise", "trail": None, "goal": "center", "long": 1.0,
                "quality": 1},
    "foncier": {"label": "Foncier", "phase": "foncier", "trail": None, "goal": "high", "long": 1.25,
                "quality": 1},
    "vitesse": {"label": "Vitesse (10 km et moins)", "phase": "vitesse", "trail": False, "goal": "center",
                "long": 1.0, "quality": 2},
    "route_longue": {"label": "Route longue (semi, marathon)", "phase": "route longue", "trail": False,
                     "goal": "high", "long": 1.5, "quality": 1},
    "trail": {"label": "Trail", "phase": "trail", "trail": True, "goal": "high", "long": 1.25, "quality": 1},
}


# ---------- plage de fitness et habitudes ----------

def _fitness_series(acts, today: date, race_ids=()) -> list[dict]:
    """Fitness jour par jour jusqu'à la veille, pics de charge ramenés à la borne de Tukey (un
    séjour exceptionnel ne déplace pas la plage), courses gardées."""
    daily = smoothed_daily(acts, today, race_ids)
    if not daily:
        return []
    return stats.banister(daily, min(daily), today - timedelta(days=1))


def _band_at(series: list[dict], day: date) -> dict | None:
    """Plage de fitness vue d'un jour : médiane des BAND_WEEKS semaines d'avant, ± BAND_SHARE ;
    sous la plage durablement quand les BELOW_DAYS derniers jours y sont tous."""
    window = [p for p in series if day - timedelta(weeks=BAND_WEEKS) <= p["date"] < day]
    run_weeks = {monday(p["date"]) for p in window if p["stress"] > 0}
    if len(run_weeks) < BAND_WEEKS // 2:            # au moins une semaine courue sur deux
        return None
    center = median(p["fitness"] for p in window)
    low, high = center * (1 - BAND_SHARE), center * (1 + BAND_SHARE)
    last = window[-BELOW_DAYS:]
    below = center > 0 and len(last) == BELOW_DAYS and all(p["fitness"] < low for p in last)
    return {"center": center, "low": low, "high": high, "below": below,
            "fitness": window[-1]["fitness"]}


def fitness_band(acts, today: date, race_ids=()) -> dict | None:
    """Plage de fitness à tenir (médiane des 12 dernières semaines ± 10 %, qui suit le coureur :
    s'il en fait spontanément plus, elle remonte doucement), position du coureur, et creux de saison :
    sous la plage aujourd'hui comme à la même période l'an dernier (été, fêtes), accepté comme tel."""
    series = _fitness_series(acts, today, race_ids)
    band = _band_at(series, today)
    if not band:
        return None
    seasonal = False
    if band["below"]:
        ago = today - timedelta(days=365)
        for k in range(-SEASON_DAYS, SEASON_DAYS + 1, 7):
            then = _band_at(series, ago + timedelta(days=k))
            if then and then["below"]:
                seasonal = True
                break
    out = {k: round(v, 1) if isinstance(v, float) else v for k, v in band.items()}
    return out | {"seasonal": seasonal, "weeks": BAND_WEEKS, "share_pct": round(BAND_SHARE * 100)}


def trail_oriented(acts, today: date) -> bool:
    """Orientation trail par défaut : au moins la moitié des sorties des 12 dernières semaines."""
    since = monday(today) - timedelta(weeks=BAND_WEEKS)
    recent = [a for a in acts if since <= a["start"].date() < today and a.get("terrain") in ("road", "trail")]
    return bool(recent) and sum(a["terrain"] == "trail" for a in recent) / len(recent) >= TRAIL_SHARE


def usual_long(acts, today: date, race_ids=()) -> float | None:
    """Sortie longue du maintien : la médiane des plus longues sorties de chaque semaine courue des
    12 dernières semaines (hors pics de charge et courses), un peu plus courte qu'en préparation."""
    since = monday(today) - timedelta(weeks=BAND_WEEKS)
    longest = {}
    for a in ordinary(acts, today, race_ids, keep_races=False):
        if a["start"].date() >= since:
            m = monday(a["start"].date())
            longest[m] = max(longest.get(m, 0.0), (a.get("moving_duration_s") or 0) / 60)
    return round(median(longest.values())) if longest else None


# ---------- semaines de maintien ----------

class _Maintenance(Season):
    """Maintien : la charge vise la plage de fitness habituelle du coureur."""

    def __init__(self, orient: dict, start: date | None, *args):
        super().__init__(*args)
        self.orient, self.anchor = orient, monday(start or MAINT_EPOCH)
        self.paces["race"] = None
        self.band = fitness_band(self.acts, self.today, self.race_ids)
        self.reprise = bool(self.band and self.band["below"]) or orient["phase"] == "reprise"
        self.level = self.fitness                   # fitness au bout de la dernière semaine normale
        self.long_usual = usual_long(self.acts, self.today, self.race_ids)

    @staticmethod
    def is_light(rank: int) -> bool:
        return rank % CYCLE == CYCLE - 1 and rank >= MIN_CHARGE_BEFORE_LIGHT

    def rank(self, monday_: date) -> int:
        """Rang dans le cycle, depuis la dernière course."""
        return max(0, (monday_ - self.anchor).days // 7)

    def charged_so_far(self) -> Charged:
        """Vraies semaines de charge depuis la dernière allégée, relues sur les 12 dernières semaines
        (au-delà : cycle supposé suivi)."""
        out = Charged(MIN_CHARGE_BEFORE_LIGHT)
        since = max(self.anchor, self.this_monday - timedelta(weeks=BAND_WEEKS))
        if since > self.anchor:
            out.n = MIN_CHARGE_BEFORE_LIGHT
        for run in weeks_run(self.acts, self.today, since, self.race_ids, self.others):
            out.past("allégée" if self.is_light(self.rank(run["monday"])) else "charge", run)
        return out

    def returning(self) -> bool:
        """Fitness pas encore revenue : au bas de la plage, ou en son centre si le coureur a choisi
        l'orientation reprise."""
        if self.orient["phase"] == "reprise":
            return not self.band or self.fitness < self.band["center"]
        return self.reprise and self.fitness < self.band["low"]

    def _wanted(self, hold: float) -> float:
        band, fitness = self.band, self.fitness
        if not band:
            return hold                              # pas assez d'historique : on garde la fitness
        if fitness > band["high"]:
            # au-dessus de la plage : la charge qui entretient le haut de la plage, la fitness y
            # redescend doucement d'elle-même, sans semaine creuse pour l'y ramener
            return weekly_load_for(band["high"], band["high"])
        if self.returning():
            goal = band["center"] if self.orient["phase"] == "reprise" else band["low"]
        else:
            # le niveau d'avant la dernière semaine allégée : le cycle tient la fitness ; une
            # orientation de développement (foncier, route longue, trail) vise le haut de la plage
            aim = band["high"] if self.orient["goal"] == "high" else band["center"]
            goal = max(fitness, min(self.level, band["high"]), aim)
        return weekly_load_for(fitness, min(goal, fitness + RAMP_PER_WEEK))

    def target_load(self, w: dict) -> float:
        hold = weekly_load_for(self.fitness, self.fitness)
        if w["kind"] != "charge":
            return RECOVERY_LOAD * (self.last_charge or hold)
        wanted, ref = self._wanted(hold), self.last_charge or hold
        if wanted > ref:                             # montée progressive, jamais d'à-coup
            wanted = min(wanted, (1 + self.ramp_pct / 100) * max(ref, 1.0))
        self.last_charge = wanted
        return min(wanted, self.week_cap(w))

    def long_cap(self) -> float:
        """Sortie longue : la durée habituelle du coureur, selon l'orientation, sans brûler d'étape."""
        cap = self.long_step()
        if self.long_usual:
            cap = min(cap, max(self.long_usual * self.orient["long"], MIN_LONG_MIN), LONG_MAX_MIN)
        return cap


def _mode(p: _Maintenance, out: list[dict], recovery_until: str | None) -> str:
    if recovery_until and recovery_until >= p.today.isoformat():
        return "récupération"
    return "reprise" if p.reprise and out and out[0]["phase"] == "reprise" else "maintien"


def build_maintenance(today: date, acts, availability: list[dict], max_sessions: int | None,
                      habits: list[dict], paces: dict, lthr: float | None,
                      options: dict | None = None, others: list[dict] | None = None,
                      race_ids=()) -> dict:
    """Maintien de forme sans course prévue : MAINT_WEEKS semaines depuis la semaine en cours.

    - Cible : la plage de fitness (fitness_band), avec le cycle 3 semaines normales et 1 allégée
      (−30 %), compté depuis le lendemain de la dernière course (options["start"]) ; la charge vise
      le centre de la plage, sans redescendre un coureur qui la dépasse (jusqu'au haut de la plage).
    - Semaine type : une seule séance de qualité, qui varie (seuil, fractionné, côtes), une sortie
      longue à la durée habituelle du coureur, le reste en endurance.
    - Sous la plage durablement : reprise progressive (charge au plus +ramp_pct % par semaine,
      fitness au plus +5 par semaine) jusqu'au bas de la plage, intensité légère.
    - Après une course (others : courses passées récentes) : récupération d'abord.
    - Séances manquées jamais rattrapées : chaque semaine repart de la forme réelle.
    - Un test facultatif de temps en temps (5 km ou montée connue) à la place de la séance clé."""
    options = options or {}
    orientation = options.get("orientation") or "maintien"
    orient = ORIENTATIONS[orientation]
    p = _Maintenance(orient, options.get("start"), today, acts, availability, max_sessions, habits, paces,
                     lthr, options, race_ids)
    forced = orient["trail"] if orient["trail"] is not None else options.get("trail")
    trail = forced if forced is not None else trail_oriented(acts, today)
    pseudo = {"name": "Maintien", "race_date": date.max.isoformat(), "trail": trail}
    end = p.this_monday + timedelta(weeks=MAINT_WEEKS)
    p.set_calendar(others, p.this_monday, end)
    charged = p.charged_so_far()
    out = []
    for k in range(MAINT_WEEKS):
        m = p.this_monday + timedelta(weeks=k)
        i = p.rank(m)
        w = {"phase": "reprise" if p.returning() else orient["phase"],
             "kind": charged.kind("allégée" if p.is_light(i) else "charge"), "monday": m, "index": i + 1}
        # allégée pas encore méritée, devenue une semaine de charge
        swapped = p.is_light(i) and w["kind"] == "charge"
        adj = p.adjusts.get(m.isoformat()) or {}
        if adj.get("light") and w["kind"] == "charge":
            w["kind"] = "allégée"
        charged.planned(w["kind"])
        ref_before = p.last_charge
        load, recovering = p.around_races(p.target_load(w), m)
        load, events, capped = p.limits(load, w, adj, ref_before)
        if events:
            adj = {**adj, "free": False}
        # rotation des séances : rang parmi les semaines du même type depuis le départ du cycle
        # (deux rangs plus loin pour une allégée devenue charge : pas la même séance que sa voisine)
        lights = sum(1 for j in range(i) if p.is_light(j))
        turn = lights if w["kind"] == "allégée" else i - lights + (2 if swapped else 0)
        built = build_week(w, p.open_days(w, adj), load, p.rates, pseudo, p.paces, habits, lthr,
                           turn, None, p.cal,
                           spread(w["index"], p.steady_per_week), p.long_cap(),
                           max_quality=1 if w["phase"] == "reprise" else orient["quality"])
        if (w["kind"] == "charge" and w["phase"] != "reprise" and i % TEST_EVERY == 1 and not events
                and not recovering):
            place_test(built, trail, p.paces, p.rates)
        p.close_week(w, built, load, events, adjust_notes(built, adj, w["kind"], capped, p.rates))
        if w["kind"] == "charge":
            p.level = p.fitness
        out.append(built)
    suggest_routes(out, habitual_routes(acts, today), today)
    planned = planned_by_day(out, p.rates)
    sim = run_model(p.state, p.this_monday, end, today, lambda d: planned.get(d.isoformat(), 0.0))
    for w in out:
        w["fitness_end"] = round(sim["week_end"].get(w["monday"], p.fitness), 1)
    now, band = sim["today_fitness"], p.band
    position = None
    if band:
        position = "below" if now < band["low"] else "above" if now > band["high"] else "inside"
    recovery_until = max(p.cal["recovery_end"].values(), default=None)
    return {"version": PLAN_VERSION, "maintenance": True, "mode": _mode(p, out, recovery_until),
            "band": band, "position": position,
            "start_fitness": round(now, 1), "end_fitness": round(sim["race_fitness"], 1),
            "recovery_until": recovery_until, "series": sim["series"], "weeks": out, "rates": p.rates,
            "days": p.days, "trail": trail, "capacity_min": p.capacity_min,
            "capacity_limited": any(w.get("capped") for w in out),
            "capacity_fitness": round(p.max_load / 7, 1), "long_usual": p.long_usual,
            "history": p.history, "options": {"ramp_pct": p.ramp_pct},
            "rhythm": p.rhythm, "orientation": orientation, "orientation_label": orient["label"]}
