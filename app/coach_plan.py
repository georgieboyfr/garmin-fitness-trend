"""
Coach (phase 4), étape 2 : plan périodisé vers la course A (fonctions pures, versionnées,
recalculées à chaque ouverture). Règles explicites, choisies par Greg ou tirées de repères
généraux (section 10 du brief) ; ce qui dépend du coureur est appris sur ses sorties.

- Affûtage selon la durée estimée de la course : une semaine sous 2 h, deux au-delà (Bosquet
  2007), charge réduite de 40 puis 60 % (une semaine : 50 %), intensité gardée, veille au repos.
- Avant, phases à rebours : spécifique, développement, foncier (environ 30 / 30 / 40 %) ; cycle 3
  semaines de charge et 1 allégée à −30 %, compté à rebours depuis l'affûtage.
- Charge pilotée par la fitness (modèle de Banister de la page Forme) : au plus +5 par semaine de
  charge, jamais plus de 10 % au-dessus du pic des 12 derniers mois, bornée par le temps
  disponible.
- Séances : jours « oui » puis optionnels, nombre maximal par semaine, un jour de repos au moins,
  sortie longue le jour le plus long, qualité jamais à côté d'une autre séance dure, habitude
  gardée à sa place avec un rôle selon la phase.
- Le plan suit ce qui est fait (coach_follow) : après 2 semaines peu courues, reprise en endurance
  puis phases recalculées sur le temps qui reste ; semaine allégée seulement après 2 vraies
  semaines de charge ; une semaine de charge non faite ne fait pas avancer la rotation des séances.
- Durées : charge convertie en minutes avec la charge par heure du coureur (médiane de ses
  sorties faciles et de ses séances sur 12 mois).

Le reste du moteur : coach_load (charge et fitness), coach_calendar (jours, courses, périodes),
coach_sessions (séances d'une semaine), coach_season (ce qui avance de semaine en semaine),
coach_maintenance (sans course prévue). Leurs fonctions utiles ailleurs sont reprises ici.
"""
from datetime import date, timedelta

from . import coach_workouts as wk
from . import stats
from .coach_calendar import (
    DEFAULT_LEVEL,
    LEVELS,
    MINIMUM_SESSIONS,
    PERIOD_LABELS,
    RECOVERY_LOAD,
    RECOVERY_LOOKBACK_DAYS,
    WEEKDAYS,
    chosen_days,
    conflicts,
    effort_km,
    is_trail,
    period_days,
    race_calendar,
    race_kind,
    recovery_days,
    week_days,
)
from .coach_follow import LOOKBACK_WEEKS, Charged, dropout, weeks_run
from .coach_load import (
    DEFAULT_EASY_VAM,
    DEFAULT_RATES,
    fitness_after,
    fitness_state,
    foster,
    load_rates,
    load_spikes,
    monday,
    monotony,
    ordinary,
    rising_periods,
    run_kind,
    session_load,
    simulate,
    smoothed_daily,
    weekly_load_for,
)
from .coach_maintenance import (
    BAND_WEEKS,
    MAINT_WEEKS,
    ORIENTATIONS,
    build_maintenance,
    fitness_band,
    trail_oriented,
)
from .coach_season import (
    CYCLE,
    LONG_MAX_MIN,
    MIN_CHARGE_BEFORE_LIGHT,
    PLAN_VERSION,
    RAMP_PER_WEEK,
    Season,
    long_step,
    spread,
)
from .coach_sessions import (
    EVE_EASY_MAX,
    HILL_TYPES,
    IDEAL_CHOICE,
    MIN_LONG_MIN,
    OPTIONAL_EASY_MAX,
    SHORT_KINDS,
    TAPER_EASY_MAX,
    adjust_notes,
    apply_choices,
    build_week,
    drop_for_busy_week,
    habitual_routes,
    place_test,
    suggest_routes,
)

# ce que les autres modules et les tests appellent par coach_plan
__all__ = [
    "BAND_WEEKS", "DEFAULT_EASY_VAM", "DEFAULT_LEVEL", "DEFAULT_RATES", "EVE_EASY_MAX", "HILL_TYPES",
    "IDEAL_CHOICE", "LEVELS", "MAINT_WEEKS", "MINIMUM_SESSIONS", "MIN_LONG_MIN", "NUANCES",
    "OPTIONAL_EASY_MAX", "ORIENTATIONS", "PERIOD_LABELS", "PLAN_VERSION", "RAMP_PER_WEEK",
    "READY_WEEKS", "RECOVERY_LOOKBACK_DAYS", "SHORT_LONG_MAX", "TAPER_EASY_MAX", "WEEKDAYS",
    "apply_choices", "build_maintenance", "build_plan", "build_week", "chosen_days", "conflicts",
    "drop_for_busy_week", "effort_km", "fitness_after", "fitness_band", "fitness_state", "foster",
    "habitual_routes", "is_trail", "load_rates", "load_spikes", "long_extensions", "long_step",
    "monday", "monotony", "nuance_warning", "ordinary", "period_days", "race_calendar",
    "race_form_zone", "race_kind", "recovery_days", "rising_periods", "session_load", "skeleton",
    "smoothed_daily", "spread", "suggest_routes", "trail_oriented", "week_days", "weekly_load_for",
]

TAPER_SHORT_S = 7200            # course de moins de 2 h : une semaine d'affûtage (choix de Greg)
TAPER_LOADS = {1: (0.5,), 2: (0.6, 0.4)}   # part de la dernière semaine de charge
PEAK_MARGIN = 1.10              # jamais plus de 10 % au-dessus du pic des 12 derniers mois
PHASE_SHARES = (0.4, 0.3, 0.3)  # foncier, développement, spécifique
SHORT_PHASE_SHARES = (0.25, 0.35, 0.4)   # foncier, développement, spécifique : plus de spécifique
SHORT_LONG_MAX = {"5k": 90, "10k": 100}  # sortie longue au plus (Pfitzinger, Daniels : 75 à 100 min)
SEMI_LONG = (100, 1.2, 150)     # semi : sortie longue jusqu'à 1,2 fois la durée de course, entre 100 et 150
PRE_TAPER_LONG = 0.7            # sortie longue une semaine avant la course : −30 %
PRE_TAPER_LOAD = 0.85           # course de moins de 2 h : dernière semaine de charge −15 %, une séance
LONG_RACE_SHARE = 0.9           # sortie longue allongée : jusqu'à 90 % de la durée de la course
READY_WEEKS = 8                 # « aujourd'hui » : les 8 dernières semaines pleines


# ---------- squelette : phases et types de semaines ----------

def skeleton(today: date, race_date: date, race_duration_s: float | None,
             start: date | None = None, short: bool = False) -> list[dict]:
    """Semaines du plan, de sa semaine de départ (start, sinon la semaine en cours) à celle de la
    course : phase et type. Un départ fixe garde les phases, le cycle des semaines allégées et la
    rotation des séances d'une semaine sur l'autre ; seule la charge suit la forme du jour. short :
    course de 5 ou 10 km, plus de spécifique (SHORT_PHASE_SHARES). Avec une semaine d'affûtage, la
    dernière semaine de charge est marquée pre_taper (allégée de 15 %, une séance de qualité)."""
    return _phases(monday(min(start, today) if start else today), race_date, race_duration_s, short)


def _phases(first: date, race_date: date, race_duration_s: float | None, short: bool,
            index: int = 1) -> list[dict]:
    """Phases et types des semaines du lundi `first` à la course, numérotées depuis `index`."""
    n = (monday(race_date) - first).days // 7 + 1
    taper = 1 if (race_duration_s or 0) < TAPER_SHORT_S else 2
    taper = min(taper, n)
    m = n - taper
    if m < 3:
        phases = ["spécifique"] * m
    elif m < 6:
        dev = m // 2
        phases = ["développement"] * dev + ["spécifique"] * (m - dev)
    else:
        shares = SHORT_PHASE_SHARES if short else PHASE_SHARES
        spec, dev = round(shares[2] * m), round(shares[1] * m)
        phases = ["foncier"] * (m - spec - dev) + ["développement"] * dev + ["spécifique"] * spec
    weeks = []
    for i, phase in enumerate(phases):
        from_taper = m - 1 - i            # 0 : la semaine juste avant l'affûtage
        # une semaine allégée récupère de semaines chargées : jamais avant 2 semaines de charge du plan
        light = from_taper % CYCLE == CYCLE - 1 and i >= MIN_CHARGE_BEFORE_LIGHT
        weeks.append({"phase": phase, "kind": "allégée" if light else "charge"})
    if taper == 1 and weeks and weeks[-1]["kind"] == "charge":
        weeks[-1]["pre_taper"] = True
    if taper == 2:
        weeks.append({"phase": "affûtage", "kind": "affûtage"})
    weeks.append({"phase": "course", "kind": "course"})
    for i, w in enumerate(weeks):
        w["monday"] = first + timedelta(weeks=i)
        w["index"] = i + index
    return weeks


def rebuilt(weeks: list[dict], drop: dict, race_date: date, race_duration_s: float | None,
            short: bool) -> tuple[list[dict], dict]:
    """Plan reconstruit après un décrochage (coach_follow.dropout) : semaines de reprise en
    endurance, au plus la moitié du temps d'avant l'affûtage, puis phases, cycle et rotation
    repris de zéro sur les semaines qui restent. Les numéros de semaine continuent. Retourne les
    semaines depuis la reconstruction et ce qui l'explique."""
    since = drop["since"]
    index = next(w["index"] for w in weeks if w["monday"] == since)
    left = sum(1 for w in weeks if w["monday"] >= since and w["kind"] in ("charge", "allégée"))
    n = min(drop["resume"], left // 2)
    back = [{"phase": "reprise", "kind": "charge", "monday": since + timedelta(weeks=i), "index": index + i}
            for i in range(n)]
    rest = _phases(since + timedelta(weeks=n), race_date, race_duration_s, short, index + n)
    return back + rest, {"since": since.isoformat(), "from": drop["from"].isoformat(),
                         "weeks_off": drop["weeks_off"], "resume": n}


def long_ceiling(race_kind: str | None, duration_s: float | None) -> float:
    """Sortie longue au plus (min), selon la course : 5 et 10 km par la distance, semi selon la durée
    de course du coureur, 3 h au-delà."""
    if race_kind in SHORT_LONG_MAX:
        return SHORT_LONG_MAX[race_kind]
    if race_kind == "semi" and duration_s:
        low, share, high = SEMI_LONG
        return min(high, max(low, share * duration_s / 60))
    return LONG_MAX_MIN


def _core_max(days: list[dict]) -> float:
    core = [d for d in days if d.get("status") != "optionnel"] or days
    return max(d["max_min"] for d in core)


def long_extensions(weeks: list[dict], days: list[dict], race: dict, enabled: bool) -> dict:
    """Sorties longues allongées (réglage du coureur) : une semaine de charge spécifique sur deux,
    la dernière juste avant l'affûtage, au-delà du jour le plus long, en progression régulière
    jusqu'à 90 % de la durée de la course (3 h au plus) ; avec un jour optionnel plus long retenu
    une semaine sur n, les semaines où il l'est. {index de semaine : minutes}."""
    if not enabled or not days or not race.get("duration_s"):
        return {}
    day_max = _core_max(days)
    goal = min(LONG_RACE_SHARE * race["duration_s"] / 60, LONG_MAX_MIN)
    if goal <= day_max:
        return {}
    # semaines de charge du développement et du spécifique : celles où un jour plus long est libre,
    # sinon une sur deux en comptant depuis l'affûtage ; la durée visée est celle de la course, la
    # progression de la sortie longue (build_plan) en fait des paliers
    spec = [w["index"] for w in weeks
            if w["phase"] in ("développement", "spécifique") and w["kind"] == "charge"
            and not w.get("pre_taper")]
    roomy = [i for i in spec if _core_max(week_days(days, i)) > day_max]
    picked = roomy or sorted(spec[::-1][::2])
    return {i: wk.floor5(goal) for i in picked}


# ---------- repères du plan ----------

def readiness(acts, today: date, weeks: list[dict], race: dict, n_days: int) -> list[dict]:
    """Ce que la course demande, ce que le coureur fait aujourd'hui (8 dernières semaines pleines,
    courses comprises) et ce que le plan lui fait faire : sortie la plus longue, sorties longues,
    D+ par semaine (trail), séances par mois, semaines régulières, fraîcheur du jour J. Chaque
    repère : now, plan, need (None si sans objet), et ok quand le plan atteint le besoin."""
    start = monday(today) - timedelta(weeks=READY_WEEKS)
    recent = [a for a in acts if start <= a["start"].date() < monday(today)]
    race_min = (race.get("duration_s") or 0) / 60
    long_need = min(LONG_RACE_SHARE * race_min, LONG_MAX_MIN) if race_min else None
    long_min = max(60.0, 0.5 * race_min) if race_min else 90.0
    pre = [w for w in weeks if w["kind"] in ("charge", "allégée")]
    last8 = pre[-READY_WEEKS:]
    sess = [x for w in weeks for x in w["sessions"] if x["type"] != "course"]
    by_week = {}
    for a in recent:
        k = (a["start"].date() - start).days // 7
        by_week.setdefault(k, []).append(a)
    weekly_gain = sorted(sum(a.get("gain_m") or 0 for a in by_week.get(k, [])) for k in range(READY_WEEKS))
    spec = [w["gain_m"] for w in weeks if w["phase"] == "spécifique" and w["kind"] == "charge"]
    hard_recent = sum(1 for a in recent if run_kind(a) == "hard")
    hard_plan = sum(1 for w in pre for x in w["sessions"] if x["hard"] and x["type"] != "course")
    regular = max(1, n_days)
    out = [
        {"key": "long", "label": "Sortie la plus longue", "unit": "min",
         "now": round(max(((a.get("moving_duration_s") or 0) / 60 for a in recent), default=0)),
         "plan": max((x["minutes"] or 0 for x in sess if x["type"] == "sortie longue"), default=0),
         "need": round(long_need) if long_need else None,
         "why": "La durée de la course s'apprend en sortie longue : jusqu'à 90 % de son temps, 3 h au plus."},
        {"key": "longs", "label": f"Sorties de {round(long_min)} min et plus", "unit": "en 8 sem.",
         "now": sum(1 for a in recent if (a.get("moving_duration_s") or 0) / 60 >= long_min),
         "plan": sum(1 for w in last8 for x in w["sessions"]
                     if x["type"] == "sortie longue" and (x["minutes"] or 0) >= long_min),
         "need": None, "why": "Sur les 8 semaines avant l'affûtage : la moitié de la durée de la course."},
        {"key": "hard", "label": "Séances par mois", "unit": "",
         "now": round(hard_recent / READY_WEEKS * 4, 1),
         "plan": round(hard_plan / max(1, len(pre)) * 4, 1), "need": None,
         "why": "Séances de qualité (au moins 20 % du temps en zone 3 et plus), courses comprises."},
        {"key": "regular", "label": f"Semaines d'au moins {regular} sorties", "unit": "sur 8",
         "now": sum(1 for k in range(READY_WEEKS) if len(by_week.get(k, [])) >= regular),
         "plan": sum(1 for w in last8 if len([x for x in w["sessions"] if not x.get("optional")]) >= regular),
         "need": None, "why": "La régularité fait progresser plus que les grosses semaines isolées."},
    ]
    if is_trail(race) and race.get("gain_m"):
        out.insert(1, {"key": "gain", "label": "D+ par semaine", "unit": "m",
                       "now": round(weekly_gain[len(weekly_gain) // 2], -1),
                       "plan": round(sorted(spec)[len(spec) // 2], -1) if spec else 0,
                       "need": round(race["gain_m"], -1),
                       "why": "Semaine médiane ; en phase spécifique, le plan vise le D+ de la course."})
    for r in out:
        r["ok"] = r["need"] is not None and r["plan"] >= 0.95 * r["need"]
        r["better"] = r["plan"] > r["now"]
    return out


def race_form_zone(pct: float) -> tuple[str, str]:
    """Zone de fraîcheur relative (% de la fitness) le jour d'une course : mêmes seuils que la page
    Forme, rapportés à la fitness ; être très frais un jour de course n'est pas un défaut."""
    key, label = stats.form_zone(pct)
    return key, "Très frais, bien reposé" if key == "transition" else label


NUANCES = {"côtes": "Plus de côtes", "vitesse": "Plus de vitesse", "endurance": "Plus d'endurance"}
SHORT_RACE_S = 2700             # course courte : moins de 45 min, la vitesse y compte beaucoup
LONG_RACE_S = 7200              # course longue : plus de 2 h, le seuil et la durée y comptent davantage


def nuance_warning(nuance: str | None, race: dict) -> str | None:
    """Le coach signale, une fois, quand la nuance choisie éloigne de la course visée."""
    duration = race.get("duration_s") or 0
    km = (race.get("distance_m") or 0) / 1000
    flat = not is_trail(race) and (not km or (race.get("gain_m") or 0) / km < stats.FLAT_MAX_GAIN_PER_KM)
    if nuance == "côtes" and flat:
        return ("Plus de côtes pour une course plate : bon pour la force en foncier, mais en phase "
                "spécifique, l'allure de course reste la priorité.")
    if nuance == "vitesse" and duration > LONG_RACE_S:
        return ("Plus de vitesse pour une course de plus de 2 h : un peu moins de seuil et de travail "
                "spécifique, qui comptent davantage sur cette durée.")
    if nuance == "endurance" and duration and duration < SHORT_RACE_S:
        return ("Plus d'endurance pour une course courte : une seule séance de qualité par semaine, "
                "alors que la vitesse compte beaucoup sur cette distance.")
    return None


# ---------- plan complet ----------

class _Preparation(Season):
    """Préparation d'une course : la charge de chaque semaine suit sa place dans le plan."""

    def __init__(self, race: dict, race_date: date, weeks: list[dict], *args):
        super().__init__(*args)
        self.race, self.race_date, self.weeks = race, race_date, weeks
        peak = self.state["peak_12m"]
        self.cap_fitness = peak * PEAK_MARGIN if peak else None
        self.taper_loads = TAPER_LOADS[sum(1 for w in weeks if w["kind"] in ("affûtage", "course"))]
        self.taper_i = 0
        self.phase_counts = {}
        self.charged = Charged(MIN_CHARGE_BEFORE_LIGHT)

    def skip_past(self, w: dict, run: dict | None):
        """Semaine passée, avec ce qui en a été fait (coach_follow.weeks_run) : une semaine de charge
        compte dans la rotation des séances si elle a été faite ; l'affûtage compte toujours."""
        kind = self.charged.kind(w["kind"])
        self.charged.past(w["kind"], run)
        if kind != "charge" or run is None or run["counts"]:
            key = (w["phase"], kind)
            self.phase_counts[key] = self.phase_counts.get(key, 0) + 1
        if w["kind"] in ("affûtage", "course"):
            self.taper_i += 1

    def target_load(self, w: dict) -> float:
        """Charge visée d'une semaine, avant les courses B et C et les périodes particulières."""
        hold = weekly_load_for(self.fitness, self.fitness)
        if w["kind"] == "allégée":
            return RECOVERY_LOAD * (self.last_charge or hold)
        if w["kind"] != "charge":
            share = self.taper_loads[min(self.taper_i, len(self.taper_loads) - 1)]
            self.taper_i += 1
            return share * (self.last_charge or hold)
        if w["phase"] == "reprise":
            # reprise : la charge qui entretient la fitness d'aujourd'hui, la montée repart de là
            self.last_charge = hold
            return min(hold, self.week_cap(w))
        target = self.fitness + RAMP_PER_WEEK
        if self.cap_fitness:
            target = min(target, max(self.cap_fitness, self.fitness))
        # volume : au plus +ramp_pct % sur la dernière semaine de charge (au départ, la charge qui
        # entretient la fitness actuelle) ; après une allégée, retour au niveau d'avant ; la montée
        # suit la charge visée, pas le temps de la semaine (un weekend libre de temps en temps ne la
        # fait pas redescendre)
        ref = self.last_charge or weekly_load_for(self.state["fitness"], self.state["fitness"])
        room = self.week_cap(w)
        self.last_charge = min(weekly_load_for(self.fitness, target),
                               (1 + self.ramp_pct / 100) * max(ref, 1.0), max(self.max_load, room))
        load = min(self.last_charge, room)
        # course de moins de 2 h : arriver frais, la baisse commence dès la dernière semaine de charge
        return load * PRE_TAPER_LOAD if w.get("pre_taper") else load


def _plan_summary(p: _Preparation, out: list[dict], sim: dict, nuance: str | None, extend: bool) -> dict:
    """Plan complet : semaines, fitness et fraîcheur prévues, comparaison sans plan, repères."""
    def form_of(run):
        # fraîcheur relative (% de la fitness) : mêmes seuils que la page Forme, mais rapportés à la
        # fitness, pour valoir quel que soit le volume du coureur (convention d'intervals.icu)
        pct = run["race_form"] / run["race_fitness"] * 100 if run["race_fitness"] > 0 else 0.0
        return round(pct), *race_form_zone(pct)
    form_pct, form_key, form_label = form_of(sim)
    cont = sim["continue"]
    cont_pct, cont_key, cont_label = form_of(cont)
    sessions = [x for w in out for x in w["sessions"]]
    longs = [x["minutes"] for x in sessions if x["type"] == "sortie longue"]
    pre_taper = [w["fitness_end"] for w in out if w["kind"] in ("charge", "allégée")]
    return {"version": PLAN_VERSION, "start_fitness": round(sim["today_fitness"], 1),
            "peak_fitness": round(max(pre_taper) if pre_taper else sim["peak_fitness"], 1),
            "race_form": round(sim["race_form"], 1), "race_form_pct": form_pct,
            "race_form_zone": form_key,
            "continue": {"peak_fitness": round(max((x["fitness"] for x in cont["series"]),
                                                   default=cont["race_fitness"]), 1),
                         "race_fitness": round(cont["race_fitness"], 1),
                         "race_form": round(cont["race_form"], 1),
                         "race_form_pct": cont_pct, "race_form_zone": cont_key,
                         "race_form_label": cont_label, "weekly_load": cont["weekly_load"],
                         "weeks": cont["weeks"]},
            "series": [{**x, "continue_fitness": c["fitness"], "continue_form": c["form"]}
                       for x, c in zip(sim["series"], cont["series"], strict=True)],
            "hill_sessions": sum(1 for x in sessions if x["type"] in HILL_TYPES and x["type"] != "rappel"),
            "long_runs": len(longs), "longest_run": max(longs, default=0), "history": p.history,
            "readiness": readiness(ordinary(p.acts, p.today, p.race_ids, keep_races=True), p.today, out,
                                   p.race, p.n_core),
            "steady_runs": sum(1 for x in sessions if x["type"] == "footing soutenu"),
            "options": {"ramp_pct": p.ramp_pct, "long_extension": extend, "nuance": nuance},
            "nuance_warning": nuance_warning(nuance, p.race),
            "race_form_label": form_label, "peak_12m": p.state["peak_12m"],
            "capacity_limited": any(w.get("capped") for w in out),
            "capacity_fitness": round(p.max_load / 7, 1),
            "cap_fitness": round(p.cap_fitness, 1) if p.cap_fitness else None, "rates": p.rates,
            "days": p.days, "capacity_min": p.capacity_min, "weeks": out,
            "race_fitness": round(sim["race_fitness"], 1), "trail": is_trail(p.race),
            "rebuilt": p.rebuilt, "rhythm": p.rhythm}


def build_plan(race: dict, today: date, acts, availability: list[dict], max_sessions: int | None,
               habits: list[dict], paces: dict, lthr: float | None,
               options: dict | None = None, others: list[dict] | None = None,
               race_ids=()) -> dict | None:
    """Plan de la semaine en cours à la course A. race : échéance du coach avec duration_s (temps
    estimé ou objectif) ; habits : habitudes gardées (weekday, name, hilly) ; options : réglages
    posés au coureur (ramp_pct : montée du volume en % par semaine ; long_extension : sorties
    longues allongées une semaine de charge spécifique sur deux) ; others : les autres courses du
    calendrier (B, C, passées récentes), avec duration_s, distance_m et gain_m."""
    options = options or {}
    extend, nuance = options.get("long_extension", True), options.get("nuance")
    race_date = date.fromisoformat(race["race_date"])
    if race_date < today:
        return None
    # le plan part de sa semaine de départ (ajout de la course) : semaines passées comptées pour les
    # phases, le cycle et la rotation des séances, mais seules celles à venir sont construites
    short = paces.get("race_kind") in SHORT_KINDS
    weeks = skeleton(today, race_date, race.get("duration_s"), options.get("start"), short)
    start = weeks[0]["monday"]
    # ce qui a été fait : un décrochage reconstruit le plan depuis le lundi qui le suit
    done = weeks_run(acts, today, start - timedelta(weeks=LOOKBACK_WEEKS), race_ids, others,
                     [w["monday"] for w in weeks if w["kind"] in ("affûtage", "course")])
    drop, why = dropout(done), None
    if drop and drop["since"] >= start:
        weeks, why = rebuilt(weeks, drop, race_date, race.get("duration_s"), short)
    done = {w["monday"]: w for w in done}
    p = _Preparation(race, race_date, weeks, today, acts, availability, max_sessions, habits, paces, lthr,
                     options, race_ids)
    p.rebuilt = why
    p.set_calendar(others, start, race_date)
    extended = long_extensions(weeks, p.days, race, extend)
    long_max = long_ceiling(paces.get("race_kind"), race.get("duration_s"))
    phase_weeks = {}                    # semaines de charge de chaque phase : progression des séances
    for w in weeks:
        if w["kind"] == "charge":
            phase_weeks[w["phase"]] = phase_weeks.get(w["phase"], 0) + 1
    test_needed = bool(options.get("test_needed")) and not is_trail(race)
    out = []
    for w in weeks:
        if w["monday"] < p.this_monday:
            p.skip_past(w, done.get(w["monday"]))
            continue
        w = {**w, "kind": p.charged.kind(w["kind"])}      # allégée pas encore méritée : charge
        adj = p.adjusts.get(w["monday"].isoformat()) or {}
        if adj.get("light") and w["kind"] == "charge":
            # fatigue ressentie ou forme trop basse : semaine allégée à la place d'une semaine de
            # charge ; la progression est décalée (la semaine suivante repart du niveau d'avant)
            w = {**w, "kind": "allégée"}
        p.charged.planned(w["kind"])
        back = w["phase"] == "reprise"
        ref_before = p.last_charge
        load, _ = p.around_races(p.target_load(w), w["monday"])
        load, events, capped = p.limits(load, w, adj, ref_before)
        if events:
            adj = {**adj, "free": False}      # une période particulière prime sur la semaine libre
        # rang de la semaine parmi celles de même type de sa phase qui ont eu une séance de qualité :
        # les variantes tournent sans qu'une semaine allégée ou sans séance (course, récupération)
        # en fasse sauter une
        key = (w["phase"], w["kind"])
        week_in_phase = p.phase_counts.get(key, 0)
        built = build_week(w, p.open_days(w, adj), load, p.rates, race, p.paces, habits, lthr, week_in_phase,
                           extended.get(w["index"]), p.cal,
                           0 if back else spread(w["index"], p.steady_per_week),
                           min(p.long_step(), long_max) * (PRE_TAPER_LONG if w.get("pre_taper") else 1),
                           max_quality=0 if back else 1 if nuance == "endurance" else 2, nuance=nuance,
                           weeks_left=(monday(race_date) - w["monday"]).days // 7,
                           phase_weeks=phase_weeks.get(w["phase"]))
        if any(x["hard"] and x["type"] != "course" for x in built["sessions"]) or w["kind"] != "charge":
            p.phase_counts[key] = week_in_phase + 1
        notes = adjust_notes(built, adj, w["kind"], capped, p.rates)
        # estimation sans effort à fond récent : un test demi-Cooper à la place de la première séance
        # clé possible à partir de la semaine prochaine (la semaine en cours, figée le lundi, ne bouge
        # pas ; semaine de charge, hors dernière semaine et périodes particulières)
        if (test_needed and w["kind"] == "charge" and not back and not w.get("pre_taper") and not events
                and w["monday"] > p.this_monday
                and place_test(built, False, p.paces, p.rates, wk.demi_cooper(p.paces), today.isoformat())):
            test_needed = False
        if w["phase"] == "spécifique" and is_trail(race) and race.get("gain_m"):
            built["gain_target"] = round(race["gain_m"], -1)        # D+ de la course, visé chaque semaine
        p.close_week(w, built, load, events, notes)
        out.append(built)
    suggest_routes(out, habitual_routes(acts, today), today)
    sim = simulate(p.state, out, p.rates, today, race_date, smoothed_daily(acts, today, race_ids))
    for w in out:
        w["fitness_end"] = round(sim["week_end"].get(w["monday"], p.fitness), 1)
    return _plan_summary(p, out, sim, nuance, extend)
