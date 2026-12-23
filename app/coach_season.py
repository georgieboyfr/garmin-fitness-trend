"""
Coach : ce que la préparation d'une course (coach_plan) et le maintien de forme (coach_maintenance)
partagent d'une semaine à l'autre, et les repères de progression communs.
"""
import math
from datetime import date, timedelta

from .coach_calendar import (
    DEFAULT_DAY_MIN,
    PERIOD_REST,
    chosen_days,
    period_days,
    period_eves,
    period_load,
    race_calendar,
    week_days,
)
from .coach_follow import limit_days
from .coach_load import fitness_after, fitness_state, load_rates, monday, ordinary, rising_periods

PLAN_VERSION = 2                # 2 : plan reconstruit après un décrochage, rythme réel
RAMP_PER_WEEK = 5.0             # fitness gagnée au plus par semaine de charge (choix de Greg)
CYCLE = 4                       # 3 semaines de charge, 1 allégée
MIN_CHARGE_BEFORE_LIGHT = 2     # pas de semaine allégée avant 2 semaines de charge du plan
EASY_TIME_SHARE = 0.8           # 80/20 : 80 % du temps en endurance
DEFAULT_RAMP_PCT = 10           # montée du volume, % par semaine (réglage posé au coureur : 10 ou 15)
LONG_MAX_MIN = 180              # jamais plus de 3 h
LONG_STEP_SHARE = 0.10          # sortie : au plus +10 % sur la plus longue des 30 derniers jours (Frandsen
                                # et al., BJSM 2025 : au-delà, plus de blessures de surmenage)
LONG_START_WEEKS = 4            # départ : la plus longue sortie ordinaire des 4 dernières semaines
RECOVERY_LOAD_CUT = 0.5         # une semaine entière de récupération : charge −50 %
RACE_WEEK_LOAD = {"B": 0.5, "C": 0.7}     # semaine d'une course B ou C : entraînement autour, course en plus


def long_step(ref: float) -> float:
    """Plus longue sortie permise une semaine : la plus longue des 4 semaines précédentes (environ
    30 jours) plus 10 % (Frandsen et al., BJSM 2025)."""
    return ref * (1 + LONG_STEP_SHARE)


def spread(index: int, per_week: float) -> int:
    """Nombre d'occurrences en semaine `index` d'une chose prévue `per_week` fois par semaine en
    moyenne, réparties régulièrement (0,5 : une semaine sur deux)."""
    return math.floor(index * per_week) - math.floor((index - 1) * per_week)


class Season:
    """Ce qu'une préparation et un maintien de forme ont en commun : le coureur aujourd'hui (jours,
    charge par heure, fitness, mélange de ses hausses passées), son calendrier (courses, périodes,
    réajustements), et l'état qui avance de semaine en semaine (fitness, dernière charge, sorties
    longues)."""

    def __init__(self, today: date, acts, availability: list[dict], max_sessions: int | None,
                 habits: list[dict], paces: dict, lthr: float | None, options: dict | None, race_ids):
        options = options or {}
        self.today, self.this_monday = today, monday(today)
        self.acts, self.race_ids = acts, race_ids
        self.availability, self.habits, self.lthr = availability, habits, lthr
        self.ramp_pct = options.get("ramp_pct") or DEFAULT_RAMP_PCT
        self.adjusts = {a["monday"]: a for a in options.get("adjust") or []}
        self.periods = options.get("periods") or []
        self.optional_done = options.get("optional_done") or {}
        self.days = chosen_days(availability, max_sessions)
        # rythme réel : pas plus de séances que ce que le coureur tient (coach_follow.rhythm)
        self.rhythm = options.get("rhythm")
        limited = limit_days(self.days, (self.rhythm or {}).get("limit"), acts, today)
        if limited is self.days:
            self.rhythm = None
        self.days = limited
        self.rates = load_rates(acts, today)
        self.paces = {**paces, "lthr": lthr, "easy": self.rates["easy_pace"],
                      "easy_vam": self.rates["easy_vam"]}
        self.state = fitness_state(acts, today)
        self._capacity()
        recent_long = [(a.get("moving_duration_s") or 0) / 60 for a in ordinary(acts, today, race_ids, True)
                       if a["start"].date() >= self.this_monday - timedelta(weeks=LONG_START_WEEKS)]
        # plus longues sorties, semaine par semaine
        self.long_hist = [max(recent_long, default=0) or DEFAULT_DAY_MIN]
        self.fitness, self.last_charge = self.state["fitness"], None
        self.cal, self.others = None, []

    def _capacity(self):
        """Temps disponible par semaine : les jours « oui », et les jours optionnels au prorata de
        leur fréquence (sans fréquence, ce sont des bonus hors du plan). Charge par heure moyenne :
        tout le temps réparti comme dans les hausses passées du coureur, sinon en 80/20."""
        days, rates = self.days, self.rates
        core = [d for d in days if d.get("status") != "optionnel"] or days
        self.capacity_min = round(sum(d["max_min"] for d in core)
                                  + sum(d["max_min"] / d["every"] for d in days
                                        if d.get("status") == "optionnel" and d.get("every")
                                        and d not in core))
        self.n_core = len([d for d in days if d.get("status") != "optionnel"])
        self.history = rising_periods(self.acts, self.today, self.race_ids)
        if self.history:
            sh = self.history["time_share"]
            self.blended = (sh["easy"] * rates["easy"] + sh["steady"] * rates["steady"]
                            + sh["hard"] * rates["quality"])
            # sorties soutenues : la part de ses hausses, en nombre de sorties
            self.steady_per_week = self.history["count_share"]["steady"] * self.n_core
        else:
            self.blended = EASY_TIME_SHARE * rates["easy"] + (1 - EASY_TIME_SHARE) * rates["quality"]
            self.steady_per_week = 0.0
        self.max_load = self.capacity_min / 60 * self.blended

    def set_calendar(self, others: list[dict] | None, start: date, end: date):
        self.others = others or []
        self.cal = race_calendar(self.others, start, end)
        self.cal["easy"] |= period_eves(self.periods)

    def days_of(self, w: dict) -> list[dict]:
        return period_days(week_days(self.days, w["index"], w["monday"], self.optional_done), w["monday"],
                           self.periods, self.availability)

    def week_cap(self, w: dict) -> float:
        """Charge que permet le temps disponible de la semaine."""
        wd = self.days_of(w)
        core = [d for d in wd if d.get("status") != "optionnel"] or wd
        return sum(d["max_min"] for d in core) / 60 * self.blended

    def long_step(self) -> float:
        return long_step(max(self.long_hist[-LONG_START_WEEKS:]))

    def around_races(self, load: float, monday_: date) -> tuple[float, int]:
        """Courses B et C : semaine allégée autour de la course, récupération au prorata des jours.
        Retourne la charge et le nombre de jours en récupération."""
        dates_ = [monday_ + timedelta(days=k) for k in range(7)]
        for d in dates_:
            if d in self.cal["races"]:
                load *= RACE_WEEK_LOAD.get(self.cal["races"][d]["priority"], RACE_WEEK_LOAD["B"])
        recovering = sum(d in self.cal["recovery"] for d in dates_)
        return load * (1 - RECOVERY_LOAD_CUT * recovering / 7), recovering

    def limits(self, load: float, w: dict, adj: dict, ref_before: float | None):
        """Périodes particulières (progression suspendue en cas de maladie, blessure ou douleur) et
        avance sur le plan : jamais plus que la charge que prévoyait pour cette semaine le plan du
        lundi précédent. Retourne la charge, les évènements et si l'avance l'a plafonnée."""
        load, events, suspended = period_load(load, w["monday"], self.periods, self.week_cap(w), ref_before)
        if suspended:
            self.last_charge = ref_before
        capped = bool(adj.get("cap_load") and load > adj["cap_load"])
        return (adj["cap_load"] if capped else load), events, capped

    def open_days(self, w: dict, adj: dict) -> list[dict]:
        """Jours de la semaine ; semaine libre : les jours optionnels entrent dans le plan, la charge
        visée ne change pas."""
        wdays = self.days_of(w)
        if not adj.get("free"):
            return wdays
        have = {d["weekday"] for d in wdays}
        return sorted([{**d, "status": "oui"} for d in wdays]
                      + [{**d, "status": "oui"} for d in self.days if d["weekday"] not in have],
                      key=lambda d: d["weekday"])

    def close_week(self, w: dict, built: dict, load: float, events: list[dict], notes: list[dict]):
        """Compléments d'une semaine construite, et fitness où elle mène."""
        built["adjust"] = notes
        built["periods"] = events
        if any(e["kind"] in PERIOD_REST for e in events):
            built["strength_days"] = []
        built["strength"] = len(built.get("strength_days") or [])
        ends, m = self.cal["recovery_end"], w["monday"]
        built["events"] = [{"name": r["name"], "until": ends[r["race_date"]]} for r in self.others
                           if r["race_date"] in ends
                           and r["race_date"] < (m + timedelta(days=6)).isoformat()
                           and ends[r["race_date"]] >= m.isoformat()]
        # disponibilités limitantes : la charge visée bute sur le temps de la semaine (la progression
        # de la sortie longue, elle, est voulue)
        built["capped"] = w["kind"] == "charge" and not events and load >= self.week_cap(w) - 0.5
        self.long_hist.append(max([0] + [x.get("level_min", x["minutes"]) for x in built["sessions"]
                                         if x["type"] == "sortie longue" and not x.get("optional")]))
        self.fitness = fitness_after(self.fitness, built["planned_load"])
