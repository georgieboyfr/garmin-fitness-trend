"""
Coach : les séances d'une semaine pour une charge visée (fonctions pures). Sortie longue, qualité,
footings, bonus et renforcement, pris dans le catalogue de coach_workouts ; semaine réajustée, choix
du coureur entre deux propositions, parcours habituels proposés.
"""
import math
from datetime import date, timedelta
from statistics import median

from . import coach_workouts as wk
from . import stats
from .coach_calendar import WEEKDAYS, is_trail
from .coach_load import DEFAULT_EASY_VAM, session_load

MIN_EASY_MIN = 30               # un footing dure au moins 30 min
QUALITY_MAX_SHARE = 0.6         # deux séances de qualité seulement si elles laissent 40 % de la charge
LONG_SHARE = 0.35               # sortie longue : environ un tiers du temps de la semaine
MIN_LONG_MIN = 50               # sortie longue plus courte : un simple footing
TAPER_MIN_EASY = 20             # affûtage : footings raccourcis plutôt que supprimés, la fréquence est
                                # gardée (Bosquet 2007 ; méta-analyse de 2023 sur l'endurance)
TAPER_EASY_MAX = 40             # footings de la semaine de course : 40 min au plus...
EVE_EASY_MAX = 30               # ... et 30 min pour le dernier avant la course
OPTIONAL_EASY_MIN = 45          # footing optionnel, quand la semaine n'a pas d'autre footing
OPTIONAL_EASY_MAX = 60          # footing optionnel : une heure au plus (au-delà, une sortie longue)
OPTIONAL_TAPER_MIN = 30         # footing optionnel en semaine d'affûtage
LONG_MAX_SHARE = {False: 0.5, True: 0.6}   # sortie longue : au plus la moitié de la semaine (60 % en
                                # trail), dès 3 séances ; au-delà, elle mange les footings
SECOND_QUALITY_EASY_MIN = 60    # du semi à l'ultra : une seconde séance seulement s'il reste, en plus
                                # de la sortie longue, au moins 2 footings de 30 min
BACK_TO_BACK_S = 5 * 3600       # trail d'au moins 5 h : week-ends enchaînés en phase spécifique
BACK_TO_BACK_FACTOR = 1.6       # le footing de la veille de la sortie longue, allongé
NO_DOWNHILL_WEEKS = 3           # pas de descente travaillée dans les 3 semaines avant la course
STRENGTH = {"foncier": 2, "développement": 2, "spécifique": 1, "allégée": 1,
            "maintien": 1, "reprise": 1, "vitesse": 1, "route longue": 1, "trail": 1}
                                # renforcement par semaine (2 à 3 séances sur 8 à 12 semaines
                                # améliorent l'économie de course, Balsalobre-Fernández 2016 ;
                                # entretien ensuite)
# courses courtes (5 et 10 km), d'après la littérature (section 10 du brief, 5 novembre 2026)
SHORT_KINDS = ("5k", "10k")
STRIDE_PHASES = ("foncier", "développement", "maintien", "vitesse", "route longue")   # lignes droites
HILL_TYPES = {"côtes", "côtes longues", "vma en côte", "montée au seuil", "marche en côte", "descente",
              "sprints en côte", "rappel"}


# ---------- construction d'une semaine ----------

def _adjacent(a: int, b: int) -> bool:
    return abs(a - b) == 1


def _race_session(race: dict, main: bool = True) -> dict:
    target = f" Objectif {race['target_text']}." if race.get("target_text") else ""
    if main:
        label, text = f"Course : {race['name']}", "L'objectif du plan."
    elif race["priority"] == "B":
        label = f"Course B : {race['name']}"
        text = "Course importante : mini-affûtage avant, récupération après."
    else:
        label = f"Course C : {race['name']}"
        text = "Course de préparation, courue comme une grosse séance : elle remplace la séance clé."
    return {"weekday": date.fromisoformat(race["race_date"]).weekday(), "type": "course",
            "label": label, "main": main, "priority": race.get("priority"),
            "minutes": round(race["duration_s"] / 60) if race.get("duration_s") else None,
            "description": text + target, "key": True, "hard": True, "steps": [],
            "gain_m": race.get("gain_m") or 0}


def _pick_day(candidates, long_day, picked, kind, race_wd, habit_by_day, hills: bool, needed: float = 0):
    """Jour d'une séance de qualité : jamais à côté de la sortie longue, d'une autre séance dure ou
    de la course ; d'abord un jour assez long pour la séance entière (needed, min), le plus long à
    défaut ; séance en côte sur le jour d'une habitude vallonnée, les autres ailleurs ; en
    semaine de course, le rappel 3 jours avant, sinon 4, et 2 en dernier recours : les deux
    derniers jours restent faciles, pour la fraîcheur (remarque de Greg du 4 novembre 2026)."""
    hilly = {wd for wd, h in habit_by_day.items() if h.get("hilly")}
    ok = [d for d in candidates if d not in picked
          and not (long_day and _adjacent(d["weekday"], long_day["weekday"]))
          and not any(_adjacent(d["weekday"], q["weekday"]) for q in picked)
          and not (kind == "course" and _adjacent(d["weekday"], race_wd))]
    if not ok:
        return None

    def key(d):
        if kind == "course":
            return ({3: 0, 4: 1, 2: 2}.get(race_wd - d["weekday"], 3), -d["weekday"])
        avoid = (d["weekday"] not in hilly) if hills else (d["weekday"] in habit_by_day)
        return -min(d["max_min"], needed), avoid, d["weekday"]
    return min(ok, key=key)


def _work(s: dict) -> list[str]:
    return [x["text"] for x in s["steps"] if x["kind"] in ("work", "recovery")]


def ideal_session(proto: dict, q: dict, day: dict) -> dict | None:
    """Séance idéale quand celle du jour est tronquée par son temps maximal (palier plus bas, ou
    échauffement raccourci) : la séance prévue en entier, proposée en plus, au choix du coureur."""
    shorter_warmup = (q["steps"] and proto["steps"] and q["steps"][0]["kind"] == "warmup"
                      and q["steps"][0]["minutes"] < proto["steps"][0]["minutes"])
    if proto["type"] != q["type"] or (_work(proto) == _work(q) and not shorter_warmup):
        return None
    out = {**proto, "ideal": True}
    out["description"] = ("La séance prévue en entier, plus longue que ton temps du "
                          f"{WEEKDAYS[day['weekday']]} "
                          f"({day['max_min']} min) : si tu as le temps. " + proto["description"])
    return out


def _fill(q: dict, day_max: float, paces: dict) -> dict:
    """Une séance dure comme les séances du coureur (durée médiane de ses sorties de qualité, dans
    le temps du jour) : la partie structurée, puis un footing (la charge par heure des séances est
    mesurée sur la sortie entière)."""
    add = wk.floor5(day_max - q["minutes"])
    if add < 10:
        return q
    return wk.resize(q, add, paces)


def _bonus(day: dict, long_min: int, long_override: int | None, variant: str | None, phase: str, kind: str,
           trail: bool, week_in_phase: int, paces: dict, habit_by_day: dict,
           long_cap: float | None = None) -> dict:
    """Sortie du jour optionnel, en bonus : une sortie longue en endurance (la sortie allongée de la
    semaine, s'il y en a une), hors de la charge prévue ; le plan ne compte pas dessus."""
    minutes = long_override or wk.floor5(min(day["max_min"], max(long_min, 60), long_cap or math.inf))
    # en bonus, une sortie longue toute simple en endurance (la variante de la semaine pour l'allongée)
    if not long_override or not variant:
        variant = "vallonnée" if trail else "classique"
    s = wk.long_run(variant, max(MIN_EASY_MIN, minutes), paces, km=not trail)
    s["label"] += " (optionnelle)"
    s["description"] = "En bonus, si tu es disponible : le plan ne compte pas dessus. " + s["description"]
    if long_override and minutes > day["max_min"]:
        s["extended"] = True
        s["description"] += (f" Plus long que ton temps du {WEEKDAYS[day['weekday']]} "
                             f"({day['max_min']} min) : à caler, c'est la sortie qui prépare la durée de "
                             "la course.")
    elif long_override:
        s["description"] += " C'est la sortie qui prépare la durée de la course : à privilégier."
    habit = habit_by_day.get(day["weekday"])
    return {"weekday": day["weekday"], **s, "key": False, "optional": True,
            "habit": habit["name"] if habit else None}


def _optional_easy(d: dict, per_easy: float, kind: str, phase: str, trail: bool, week: dict, paces: dict,
                   habit_by_day: dict) -> dict:
    """Sortie d'un jour optionnel qui n'accueille pas la sortie longue en bonus : un footing de la
    durée des footings de la semaine (dans le temps du jour), plus court en semaine d'affûtage."""
    short = kind in ("affûtage", "course")
    base = per_easy if per_easy >= MIN_EASY_MIN else OPTIONAL_EASY_MIN
    minutes = max(TAPER_MIN_EASY if short else MIN_EASY_MIN,
                  wk.floor5(min(d["max_min"], OPTIONAL_TAPER_MIN if short else base + 2.5,
                                OPTIONAL_EASY_MAX)))
    habit = habit_by_day.get(d["weekday"])
    hilly = (bool(habit and habit.get("hilly"))
             or (trail and (phase == "spécifique" or week["index"] % 2 == 1)))
    s = wk.easy_run(minutes, paces, hilly, km=not hilly)
    s["alt"] = wk.easy_alternative(s, paces)
    s["label"] += " (optionnelle)"
    s["description"] = "En bonus, si tu es disponible : le plan ne compte pas dessus. " + s["description"]
    return {"weekday": d["weekday"], **s, "key": False, "optional": True,
            "habit": habit["name"] if habit else None}


def _strength_count(week: dict) -> int:
    if week["kind"] == "course":
        return 0
    if week["kind"] == "allégée":
        return STRENGTH["allégée"]
    return STRENGTH.get(week["phase"], 1)


def strength_days(sessions: list[dict], n: int, cal: dict | None = None,
                  monday_: date | None = None) -> list[int]:
    """Jours suggérés pour le renforcement (15 à 20 min) : jamais la veille d'une séance dure, d'une
    sortie longue ou d'une course, ni dans les 2 jours avant une course ; d'abord un jour de footing
    (le plus court), puis un jour de séance dure ou son lendemain (« dur les jours durs »), sinon un
    jour de repos ; jamais deux jours de suite."""
    if not n:
        return []
    by_day = {}
    for s in sessions:
        by_day.setdefault(s["weekday"], []).append(s)

    def heavy(wd):
        return any(s["hard"] or s["type"] in ("sortie longue", "course") for s in by_day.get(wd, [])
                   if not s.get("optional"))
    races = {wd for wd in range(7)
             if monday_ and cal and monday_ + timedelta(days=wd) in cal.get("races", {})}
    scored = []
    for wd in range(7):
        race_soon = any(r - 2 <= wd <= r for r in races) or any(
            s["type"] == "course" and 0 <= s["weekday"] - wd <= 2 for s in sessions)
        if heavy(wd + 1) or race_soon:
            continue
        runs = [s for s in by_day.get(wd, []) if not s.get("optional")]
        if runs and all(not s["hard"] and s["type"] != "sortie longue" for s in runs):
            score = (0, max(s["minutes"] or 0 for s in runs))     # footing : le plus court d'abord
        elif runs or heavy(wd - 1):
            score = (1, 0)                                        # jour dur, ou son lendemain
        else:
            score = (2, 0)
        scored.append((score, wd))
    out = []
    for _, wd in sorted(scored):
        if len(out) < n and all(abs(wd - x) > 1 for x in out):
            out.append(wd)
    return sorted(out)


def _finish(week: dict, sessions: list[dict], load: float, rates: dict) -> dict:
    sessions.sort(key=lambda s: (s["weekday"], bool(s.get("optional"))))
    for s in sessions:
        s["date"] = (week["monday"] + timedelta(days=s["weekday"])).isoformat()
        s["day"] = WEEKDAYS[s["weekday"]]
        if not s.get("main"):
            s["load"] = round(session_load(s, rates))
        for k in ("alt", "ideal"):
            if s.get(k):
                s[k]["load"] = round(session_load(s[k], rates))
    counted = [s for s in sessions if not s.get("main") and not s.get("optional")]
    minutes = sum(s["minutes"] or 0 for s in counted)
    planned = sum(session_load(s, rates) for s in counted)
    gain = sum(s.get("gain_m") or 0 for s in counted)
    return {**week, "monday": week["monday"].isoformat(), "target_load": round(load),
            "planned_load": round(planned), "minutes": minutes, "gain_m": round(gain, -1),
            "sessions": sessions}


class _WeekBuilder:
    """Construit une semaine, étape par étape : cadre (jours libres, courses, récupération), séances
    de qualité, sortie longue, footings, bonus. Le temps de la semaine (total_min, en minutes
    d'endurance) se réduit à mesure que les séances sont placées."""

    def __init__(self, week: dict, days: list[dict], load: float, rates: dict, race: dict, paces: dict,
                 habits: list[dict], lthr: float | None, week_in_phase: int, long_override: int | None,
                 cal: dict | None, n_steady: int, long_cap: float | None, max_quality: int,
                 nuance: str | None, weeks_left: int | None, phase_weeks: int | None = None):
        self.week, self.load, self.rates, self.race = week, load, rates, race
        self.phase, self.kind = week["phase"], week["kind"]
        self.week_in_phase, self.max_quality, self.nuance = week_in_phase, max_quality, nuance
        self.long_override, self.long_cap, self.n_steady = long_override, long_cap, n_steady
        self.phase_weeks, self.eve = phase_weeks, None      # eve : veille d'un week-end enchaîné
        self.no_down = weeks_left is not None and weeks_left <= NO_DOWNHILL_WEEKS
        self.short = paces.get("race_kind") in SHORT_KINDS
        self.pre_taper = bool(week.get("pre_taper"))
        self.paces = {"lthr": lthr, "easy_vam": DEFAULT_EASY_VAM, **paces}
        self.trail = is_trail(race)
        self.race_wd = date.fromisoformat(race["race_date"]).weekday()
        self.habit_by_day = {h["weekday"]: h for h in habits}
        self.cal = cal or {"races": {}, "rest": set(), "easy": set()}
        self.sessions, self.q_sessions = [], []
        self.long_day, self.long_min, self.level, self.variant, self.steady = None, 0, 0, None, False
        self.total_min = self.budget = load * 60 / rates["easy"]        # en minutes d'endurance
        self._frame(days)

    def build(self) -> dict:
        if not self.usable:
            return _finish(self.week, self.sessions, self.load, self.rates)
        self._choose_long_day()
        others = [d for d in self.usable if d is not self.long_day]
        easy_days = self._place_quality(others)
        self._size_long_run(easy_days)
        per_easy = self._place_easy_runs(easy_days)
        self._add_long_run()
        self.sessions.extend(self.q_sessions)
        self._place_optional(per_easy)
        built = _finish(self.week, self.sessions, self.load, self.rates)
        built["strength_days"] = strength_days(built["sessions"], _strength_count(self.week), self.cal,
                                               self.week["monday"])
        return built

    def _habit_name(self, weekday: int) -> str | None:
        habit = self.habit_by_day.get(weekday)
        return habit["name"] if habit else None

    def _frame(self, days: list[dict]):
        """Courses de la semaine à leur jour ; jours utilisables, optionnels et sans séance dure."""
        monday_, cal = self.week["monday"], self.cal
        on = {wd: monday_ + timedelta(days=wd) for wd in range(7)}
        self.side = [(wd, cal["races"][on[wd]]) for wd in range(7) if on[wd] in cal["races"]]
        self.easy_wd = {wd for wd in range(7) if on[wd] in cal["easy"]}
        for _, r in self.side:
            self.sessions.append(_race_session(r, main=False))          # sa charge s'ajoute à la semaine
        self.side_wd = {wd for wd, _ in self.side}
        usable = [d for d in days if d["weekday"] not in self.side_wd
                  and on[d["weekday"]] not in cal["rest"]]
        # période minimale, douleur... : jours en séances faciles seulement
        self.no_hard = (self.easy_wd | {wd + k for wd in self.side_wd for k in (-1, 1)}
                        | {d["weekday"] for d in usable if d.get("easy_only")})
        if self.kind == "course":
            self.sessions.append(_race_session(self.race))
            usable = [d for d in usable if d["weekday"] < self.race_wd - 1]      # veille au repos
        # jours optionnels : en bonus, hors du plan (choix de Greg du 4 novembre 2026) ; le plan tient
        # sur les jours « oui », sauf s'il n'y en a aucun
        optional = [d for d in usable if d.get("status") == "optionnel"]
        if len(optional) < len(usable):
            usable = [d for d in usable if d not in optional]
        else:
            optional = []
        self.usable, self.optional = usable, optional

    def _choose_long_day(self):
        """Sortie longue : le jour au temps maximal le plus long (à égalité, le plus tard dans la
        semaine), hors récupération et mini-affûtage ; une course C d'au moins une heure en tient
        lieu. Bonus : le jour optionnel le plus long, ni en récupération ni à côté d'une course, en
        semaine de charge seulement (sinon un footing) et jamais pour 5 et 10 km."""
        pool = [d for d in self.usable if d["weekday"] not in self.no_hard]
        c_long = any(r["priority"] == "C" and (r.get("duration_s") or 0) >= 3600 for _, r in self.side)
        if self.kind != "course" and pool and not c_long:
            self.long_day = max(pool, key=lambda d: (d["max_min"], d["weekday"]))
        bonus = ([d for d in self.optional if d["weekday"] not in self.no_hard]
                 if self.kind == "charge" and not self.short else [])
        self.bonus_day = max(bonus, key=lambda d: (d["max_min"], d["weekday"])) if bonus else None

    def _quality_count(self) -> int:
        """Nombre de séances de qualité : une, ou deux en semaine de charge avec assez de jours ; une
        course B limite la semaine à une séance, une course C remplace la séance clé."""
        n_days = len(self.usable)
        if self.kind == "course":
            n = 1
        elif n_days < 2:
            n = 0
        else:
            n = 2 if n_days >= 5 and self.kind == "charge" else 1
            # 5 et 10 km : deux séances dès 4 jours, en développement et en spécifique (Seiler : deux
            # séances intenses par semaine suffisent ; Festa 2020 : 2 dures sur 4 chez des amateurs)
            if (self.short and self.kind == "charge" and self.phase in ("développement", "spécifique")
                    and n_days >= 4):
                n = 2
            if self.pre_taper:
                n = 1                                   # dernière semaine de charge : une seule séance
        n = min(n, self.max_quality)
        if any(r["priority"] == "B" for _, r in self.side):
            n = min(n, 1)
        return max(0, n - sum(1 for _, r in self.side if r["priority"] == "C"))

    def _like_usual(self, q: dict, day: dict) -> dict:
        """Séance dure de semaine de charge : la durée habituelle des séances du coureur."""
        usual = self.rates.get("quality_min")
        if self.kind == "charge" and q["hard"] and usual:
            return _fill(q, min(day["max_min"], usual), self.paces)
        return q

    def _place_quality(self, others: list[dict]) -> list[dict]:
        """Séances de qualité, jamais à côté d'une autre séance dure. Retourne les jours restants."""
        placed = [{"weekday": wd} for wd in self.side_wd]
        pool = [d for d in others if d["weekday"] not in self.no_hard]
        where = (self.phase, self.kind)
        for rank in range(self._quality_count()):
            avoid = self.q_sessions[0]["type"] if self.q_sessions else None
            proto = wk.quality(*where, rank, self.trail, self.week_in_phase, self.paces, 999, self.nuance,
                               self.no_down, avoid, self.phase_weeks)
            d = _pick_day(pool, self.long_day, placed, self.kind, self.race_wd, self.habit_by_day,
                          proto["type"] in HILL_TYPES, proto["minutes"])
            if d is None:
                break
            q = wk.quality(*where, rank, self.trail, self.week_in_phase, self.paces, d["max_min"],
                           self.nuance, self.no_down, avoid, self.phase_weeks)
            ideal = ideal_session(proto, q, d)
            q = self._like_usual(q, d)
            cost = (q["minutes"] * (self.rates["quality"] if q["hard"] else self.rates["easy"])
                    / self.rates["easy"])
            if rank > 0 and self.budget - self.total_min + cost > QUALITY_MAX_SHARE * self.budget:
                break                                   # une seule séance : la seconde mangerait la semaine
            if (rank > 0 and not self.short
                    and self.total_min - cost - self._long_target() < SECOND_QUALITY_EASY_MIN):
                break                                   # courses longues : le volume facile d'abord
            alt = wk.alternative(*where, rank, self.trail, self.week_in_phase, self.paces, d["max_min"], q,
                                 self.no_down, avoid)
            if alt:
                q["alt"] = self._like_usual(alt, d)
            if ideal:
                q["ideal"] = ideal
            habit = self._habit_name(d["weekday"])
            if habit:
                q["label"] += f" ({habit})"
            self.q_sessions.append({"weekday": d["weekday"], **q, "key": rank == 0 and not self.side,
                                    "habit": habit})
            placed.append(d)
            self.total_min -= cost
        return [d for d in others if d not in placed]

    def _long_target(self) -> float:
        """Durée visée par la sortie longue de la semaine (avant ce que les séances laissent)."""
        if not self.long_day:
            return 0.0
        wanted = self.long_cap if self.long_cap and self.kind == "charge" else LONG_SHARE * self.budget
        return min(self.long_day["max_min"], wanted, self._long_ceiling())

    def _long_ceiling(self) -> float:
        """Part de la semaine que la sortie longue ne dépasse pas, dès 3 séances ; une sortie allongée
        (réglage du coureur) y échappe."""
        if len(self.usable) < 3 or self.long_override:
            return math.inf
        return LONG_MAX_SHARE[self.trail] * self.budget

    def _size_long_run(self, easy_days: list[dict]):
        """Variante et durée de la sortie longue, la plus longue de la semaine ; ce sont les footings
        qui sautent. Trop peu de temps : son jour devient un jour de footing."""
        if not self.long_day:
            return
        day_max, kind = self.long_day["max_min"], self.kind
        if min(day_max, max(LONG_SHARE * self.budget, self.total_min / 2), self.total_min) < MIN_LONG_MIN:
            easy_days.append(self.long_day)
            self.long_day = None
            return
        variant = wk.long_variant(self.phase, kind, self.trail, self.week_in_phase, self.no_down,
                                  self.paces.get("race_kind"))
        if self.pre_taper and variant == "allure":
            variant = "classique"
        # une semaine de charge sur deux, la sortie longue finit en allure soutenue (choix de Greg)
        self.steady = (kind == "charge" and self.week["index"] % 2 == 0 and len(self.q_sessions) < 2
                       and self.max_quality > 0
                       and not self.pre_taper
                       and variant not in ("progressive", "spécifique", "variations", "allure"))
        if len(self.q_sessions) >= 2 and variant in ("progressive", "variations", "allure"):
            variant = "vallonnée" if self.trail else "classique"   # deux séances : elle reste facile
        self.variant = variant
        # en semaine de charge, elle vise le palier suivant de sa progression (le jour et la charge de
        # la semaine le permettant) ; sinon environ un tiers de la semaine
        if self.long_cap and kind == "charge":
            wanted = self.long_cap
        else:
            wanted = max(LONG_SHARE * self.budget, self.total_min / 2)
        cap = min(day_max, wanted, self.total_min, self._long_ceiling())
        if self.long_override and self.long_override > day_max and not self.bonus_day:
            # allongée : prise sur les footings, mais il en reste un
            cap = min(self.long_override, self.total_min - (MIN_EASY_MIN if easy_days else 0))
        if self.long_cap:
            cap = min(cap, self.long_cap)                      # progression de la sortie longue
        minutes = self.level = max(MIN_EASY_MIN, wk.floor5(cap))     # palier atteint cette semaine
        if self.steady:     # la fin soutenue charge plus : la sortie raccourcit d'autant, en endurance
            extra = wk.steady_finish_min(minutes) * (self.rates["quality"] / self.rates["easy"] - 1)
            minutes = max(MIN_EASY_MIN, wk.floor5(minutes - extra))
            self.total_min -= extra
        self.total_min -= minutes
        self.long_min = minutes

    def _place_easy_runs(self, easy_days: list[dict]) -> float:
        """Footings sur les jours restants : jamais trop courts, on retire plutôt un jour (le moins
        long, celui d'une habitude en dernier). Retourne leur durée moyenne."""
        taper = self.kind in ("affûtage", "course")
        # en affûtage, la fréquence est gardée : footings plus courts plutôt qu'un jour de moins
        min_easy = TAPER_MIN_EASY if taper else MIN_EASY_MIN
        if self.total_min < min_easy:
            easy_days = []                              # plus assez pour un footing : repos
        while len(easy_days) > 1 and self.total_min / len(easy_days) < min_easy:
            easy_days.remove(min(easy_days,
                                 key=lambda d: (d["weekday"] in self.habit_by_day, d["max_min"])))
        per_easy = self.total_min / len(easy_days) if easy_days else 0
        if len(self.q_sessions) >= 2 or self.pre_taper:
            self.n_steady = 0                           # deux séances : le reste en endurance (polarisé)
        last = max((d["weekday"] for d in easy_days), default=None)
        shares = self._back_to_back(easy_days, per_easy, min_easy)
        for i, d in enumerate(easy_days):
            minutes = max(min_easy, wk.floor5(min(d["max_min"], shares.get(d["weekday"], per_easy) + 2.5)))
            if taper:
                # semaine de course : footings courts, le dernier avant la course plus court encore
                eve = self.kind == "course" and d["weekday"] == last
                minutes = min(minutes, EVE_EASY_MAX if eve else TAPER_EASY_MAX)
            self._add_easy_run(d, i, minutes, is_last=i == len(easy_days) - 1)
        return per_easy

    def _back_to_back(self, easy_days: list[dict], per_easy: float, min_easy: float) -> dict[int, float]:
        """Trail d'au moins 5 h, une semaine de charge spécifique sur deux : le footing de la veille de
        la sortie longue s'allonge, les autres raccourcissent d'autant (même temps total). Courir sur
        des jambes fatiguées sans sortie unique démesurée : usage des entraîneurs d'ultra, pas une
        preuve d'étude. {jour : minutes}, vide sinon ; le jour enchaîné est noté dans self.eve."""
        if not (self.trail and self.kind == "charge" and self.phase == "spécifique" and self.long_day
                and (self.race.get("duration_s") or 0) >= BACK_TO_BACK_S and self.week_in_phase % 2 == 0):
            return {}
        eve = next((d for d in easy_days if d["weekday"] == self.long_day["weekday"] - 1), None)
        if not eve or eve["weekday"] in self.easy_wd:
            return {}
        others = [d for d in easy_days if d is not eve]
        long_eve = min(eve["max_min"], per_easy * BACK_TO_BACK_FACTOR if others else per_easy,
                       self.total_min - min_easy * len(others))
        self.eve = eve["weekday"]
        rest = (self.total_min - long_eve) / len(others) if others else 0
        return {eve["weekday"]: long_eve} | {d["weekday"]: rest for d in others}

    def _add_easy_run(self, d: dict, i: int, minutes: int, is_last: bool):
        """Un footing, varié : vallonné et plat en alternance en trail (tous vallonnés en phase
        spécifique : le D+ de la course), sortie soutenue, ou lignes droites une semaine sur deux."""
        weekday, index, paces = d["weekday"], self.week["index"], self.paces
        habit = self.habit_by_day.get(weekday)
        hilly = (bool(habit and habit.get("hilly"))
                 or (self.trail and (self.phase == "spécifique" or (i + index) % 2 == 0)))
        before_hard = (any(q["weekday"] == weekday + 1 for q in self.q_sessions)
                       or (self.long_day and self.long_day["weekday"] == weekday + 1))
        # une variante plus vive : semaine de charge, ni habitude, ni récupération, ni veille de séance
        free = not habit and self.kind == "charge" and weekday not in self.easy_wd and not before_hard
        if self.n_steady and free and minutes >= MIN_EASY_MIN + 10:
            # sortie soutenue, comme dans les hausses du coureur : même charge qu'un footing plus long
            easy, steady = self.rates["easy"], self.rates["steady"]
            ratio = easy / (easy + (steady - easy) * 0.6)
            s = wk.steady_run(max(MIN_EASY_MIN + 10, wk.floor5(minutes * ratio + 2.5)), paces, hilly)
            self.n_steady -= 1
        elif free and self.phase in STRIDE_PHASES and is_last and index % 2 == 0:
            s = wk.strides(max(MIN_EASY_MIN + 5, minutes), paces)
        else:
            s = wk.easy_run(minutes, paces, hilly, km=not hilly)
            if not habit:
                s["alt"] = wk.easy_alternative(s, paces)
        if habit:
            shorter = habit.get("moving_min") and minutes < habit["moving_min"] - 5
            s["label"] = f"{s['label']} : {habit['name']}"
            s["description"] += (" Ta sortie habituelle en version courte." if shorter
                                 else " Garde ta sortie habituelle, à allure facile.")
        if weekday == self.eve:
            s["description"] += (" Week-end enchaîné : la sortie longue de demain se courra sur des jambes "
                                 "déjà fatiguées, comme en fin de course. Reste très facile.")
        self.sessions.append({"weekday": weekday, **s, "key": False,
                              "habit": habit["name"] if habit else None})

    def _add_long_run(self):
        if not self.long_day:
            return
        weekday, day_max = self.long_day["weekday"], self.long_day["max_min"]
        km = not self.trail or self.variant == "variations"
        s = wk.long_run(self.variant, self.long_min, self.paces, km=km, steady_finish=self.steady)
        alt = wk.long_alternative(self.phase, self.kind, self.trail, self.week_in_phase, self.variant,
                                  self.long_min, self.paces, km, s, self.rates)
        if alt:
            s["alt"] = alt
        s["level_min"] = self.level
        if self.long_min > day_max:
            s["extended"] = True
            s["label"] += " allongée"
            s["description"] += (f" Plus long que ton temps du {WEEKDAYS[weekday]} ({day_max} min) : à "
                                 "caler, c'est la sortie qui prépare la durée de la course.")
        self.sessions.append({"weekday": weekday, **s, "key": not self.q_sessions and not self.side,
                              "habit": self._habit_name(weekday)})

    def _place_optional(self, per_easy: float):
        """Jours optionnels, en bonus : une sortie longue le plus long, un footing les autres."""
        if self.bonus_day:
            over = (min(self.long_override, self.long_cap) if self.long_override and self.long_cap
                    else self.long_override)
            self.sessions.append(_bonus(self.bonus_day, self.long_min, wk.floor5(over) if over else None,
                                        self.variant, self.phase, self.kind, self.trail, self.week_in_phase,
                                        self.paces, self.habit_by_day, self.long_cap))
        for d in self.optional:
            if d is not self.bonus_day:
                self.sessions.append(_optional_easy(d, per_easy, self.kind, self.phase, self.trail,
                                                    self.week, self.paces, self.habit_by_day))


def build_week(week: dict, days: list[dict], load: float, rates: dict, race: dict, paces: dict,
               habits: list[dict], lthr: float | None, week_in_phase: int,
               long_override: int | None = None, cal: dict | None = None, n_steady: int = 0,
               long_cap: float | None = None, max_quality: int = 2, nuance: str | None = None,
               weeks_left: int | None = None, phase_weeks: int | None = None) -> dict:
    """Séances d'une semaine pour une charge visée : sortie longue, qualité, footings, prises dans
    le catalogue de coach_workouts et variées d'une semaine à l'autre. Durées rondes (5 min) ; un
    footing dure au moins MIN_EASY_MIN, sinon un jour de footing saute. long_override : sortie
    longue allongée au-delà du temps du jour (exception à caler, réglage du coureur). cal : courses
    B et C (race_calendar) ; une course prend son jour, sa charge est comptée dans la semaine, ni
    séance dure ni sortie longue à côté ou pendant un mini-affûtage ou une récupération ; une
    course B limite la semaine à une séance de qualité, une course C remplace la séance clé.
    weeks_left : semaines jusqu'à celle de la course ; dans les NO_DOWNHILL_WEEKS dernières, pas de
    descente travaillée (fatigue neuromusculaire des descentes, jusqu'à 48 h et plus). Chaque jour
    optionnel garde une sortie, optionnelle ; jours de renforcement suggérés (strength_days)."""
    return _WeekBuilder(week, days, load, rates, race, paces, habits, lthr, week_in_phase, long_override,
                        cal, n_steady, long_cap, max_quality, nuance, weeks_left, phase_weeks).build()


def place_test(built: dict, trail: bool, paces: dict, rates: dict, test: dict | None = None,
               after: str = "") -> bool:
    """Test facultatif à la place de la séance clé (gardée en remplacement) : celui du maintien
    (5 km ou montée connue), ou `test` (demi-Cooper). Retourne s'il a été placé."""
    placed = False
    for j, s in enumerate(built["sessions"]):
        if s.get("key") and s["hard"] and s["type"] != "course" and s["date"] >= after:
            t = test or wk.test_run(trail, paces)
            main = {k: v for k, v in s.items() if k not in ("alt", "ideal")}
            built["sessions"][j] = {**s, **t, "key": True, "alt": main, "ideal": None,
                                    "load": round(session_load(t, rates))}
            placed = True
            break
    counted = [s for s in built["sessions"] if not s.get("main") and not s.get("optional")]
    built["planned_load"] = round(sum(session_load(s, rates) for s in counted))
    built["minutes"] = sum(s["minutes"] or 0 for s in counted)
    return placed


# ---------- réajustements de la semaine (bilan du dimanche) ----------

BUSY_CUT = 1 / 3                # semaine chargée : un tiers des séances en moins (choix de Greg)
BUSY_MIN_SESSIONS = 2           # au moins 2 séances gardées


def drop_for_busy_week(week: dict, rates: dict) -> list[dict]:
    """Semaine chargée : environ un tiers des séances retirées (au moins 2 gardées), les séances
    optionnelles en plus ; d'abord les footings du plus court au plus long (habitudes en dernier),
    puis une séance dure qui n'est pas la séance clé ; jamais la séance clé, la sortie longue ni une
    course. Charge, minutes et D+ prévus recalculés. Retourne les séances retirées."""
    sessions = week["sessions"]
    counted = [s for s in sessions if not s.get("main") and not s.get("optional")]
    n_drop = min(math.floor(len(counted) * BUSY_CUT), max(0, len(counted) - BUSY_MIN_SESSIONS))
    keep = ("sortie longue", "course")
    easy = sorted((s for s in counted if not s["hard"] and not s.get("key") and s["type"] not in keep),
                  key=lambda s: (s.get("habit") is not None, s.get("minutes") or 0))
    hard = [s for s in counted if s["hard"] and not s.get("key") and s["type"] not in keep]
    dropped = [s for s in sessions if s.get("optional")] + (easy + hard)[:n_drop]
    if not dropped:
        return []
    week["sessions"] = [s for s in sessions if all(s is not d for d in dropped)]
    left = [s for s in week["sessions"] if not s.get("main") and not s.get("optional")]
    week["planned_load"] = round(sum(session_load(s, rates) for s in left))
    week["minutes"] = sum(s["minutes"] or 0 for s in left)
    week["gain_m"] = round(sum(s.get("gain_m") or 0 for s in left), -1)
    return dropped


def adjust_notes(built: dict, adj: dict, kind: str, capped: bool, rates: dict) -> list[dict]:
    """Réajustements appliqués à une semaine, chacun avec sa phrase d'explication."""
    notes = []
    if adj.get("light") and kind == "allégée":
        notes.append({"kind": "light", "text": adj["light"]})
    if adj.get("busy"):
        dropped = drop_for_busy_week(built, rates)
        names = ", ".join(f"{x['label'].lower()} du {x['day']}" for x in dropped)
        notes.append({"kind": "busy", "text": (
            f"Semaine chargée : {names} en moins ; la séance clé et la sortie longue restent."
            if dropped else "Semaine chargée : rien à retirer, la semaine est déjà courte.")})
    if adj.get("free"):
        notes.append({"kind": "free", "text": "Semaine libre : tes jours optionnels entrent dans le "
                                              "plan, sans hausse de la progression."})
    if capped:
        notes.append({"kind": "cap", "text": "En avance sur le plan : la charge reste celle que "
                                             "prévoyait le plan la semaine dernière, sans accélérer."})
    return notes


# ---------- choix du coureur (étape 9) ----------

IDEAL_CHOICE = "idéale|"         # choix enregistré de la séance idéale : préfixe + libellé du coach


def apply_choices(plan: dict | None, choices: dict, rates: dict | None = None) -> dict | None:
    """Choix du coureur entre les deux propositions d'une séance (étape 9) : {jour : libellé de la
    proposition du coach au moment du choix} ; la seconde proposition prend sa place (la première
    devient l'autre choix) si la séance de ce jour est toujours la même ; « idéale|libellé » : la
    séance idéale (séance tronquée par le temps du jour, proposée en entier). Charge, minutes et D+ de
    la semaine recalculés : le reste du plan en tient compte."""
    if not plan or not choices:
        return plan
    rates = rates or plan.get("rates")
    for w in plan["weeks"]:
        changed = False
        for j, x in enumerate(w["sessions"]):
            label = choices.get(x["date"]) or ""
            want_ideal = label.startswith(IDEAL_CHOICE)
            label = label[len(IDEAL_CHOICE):] if want_ideal else label
            pick = x.get("ideal") if want_ideal else x.get("alt")
            if label and pick and x["label"] == label:
                main = {k: v for k, v in x.items() if k not in ("alt", "ideal")}
                keep = {k: x[k] for k in ("weekday", "date", "day", "key", "habit", "optional") if k in x}
                w["sessions"][j] = {**pick, **keep, "alt": main, "chosen": "ideal" if want_ideal else True}
                changed = True
        if changed and rates:
            counted = [x for x in w["sessions"] if not x.get("main") and not x.get("optional")]
            w["planned_load"] = round(sum(session_load(x, rates) for x in counted))
            w["minutes"] = sum(x["minutes"] or 0 for x in counted)
            w["gain_m"] = round(sum(x.get("gain_m") or 0 for x in counted), -1)
    return plan


# ---------- parcours habituels (étape 9) ----------

ROUTE_WEEKS = 52                # parcours habituels : courus au moins 3 fois sur l'année
ROUTE_MIN_RUNS = 3
ROUTE_FIT = 0.2                 # parcours proposé : durée habituelle à ±20 % de la séance
ROUTE_TYPES = ("footing", "footing vallonné", "footing soutenu", "lignes droites", "sortie longue")
ROUTE_FIELDS = ("name", "activity_id", "distance_km", "gain_m", "minutes", "runs")


def habitual_routes(acts, today: date) -> list[dict]:
    """Parcours habituels (regroupement des parcours similaires, phase 2) : courus au moins 3 fois
    sur les 52 dernières semaines, avec leur durée, distance et D+ médians et la dernière sortie."""
    since = today - timedelta(weeks=ROUTE_WEEKS)
    by = {}
    for a in acts:
        if a.get("route_id") is not None and since <= a["start"].date() < today:
            by.setdefault(a["route_id"], []).append(a)
    out = []
    for rid, runs in by.items():
        if len(runs) < ROUTE_MIN_RUNS:
            continue
        last = max(runs, key=lambda a: a["start"])
        km = median(a.get("distance_km") or 0 for a in runs)
        gain = median(a.get("gain_m") or 0 for a in runs)
        out.append({"id": rid, "name": last.get("name"), "activity_id": last.get("id"), "runs": len(runs),
                    "distance_km": round(km, 1), "gain_m": round(gain),
                    "minutes": round(median((a.get("moving_duration_s") or 0) / 60 for a in runs)),
                    "hilly": km > 0 and gain / km >= stats.FLAT_MAX_GAIN_PER_KM,
                    "last": last["start"].date()})
    return out


def suggest_routes(weeks: list[dict], routes: list[dict], today: date):
    """Parcours proposé pour chaque footing et sortie longue à venir, hors habitudes : un parcours
    habituel de durée proche (±20 %), plat ou vallonné comme la séance, le moins récemment couru
    d'abord, pour varier sans rien imposer."""
    if not routes:
        return
    last = {r["id"]: r["last"] for r in routes}
    for w in weeks:
        for s in w["sessions"]:
            if (s["date"] < today.isoformat() or s.get("habit") or s["type"] not in ROUTE_TYPES
                    or not s.get("minutes")):
                continue
            hilly = (s["type"] == "footing vallonné"
                     or (s["type"] == "sortie longue" and bool(s.get("gain_m"))))
            fits = [r for r in routes if r["hilly"] == hilly and r["minutes"]
                    and abs(r["minutes"] / s["minutes"] - 1) <= ROUTE_FIT]
            if not fits:
                continue
            r = min(fits, key=lambda r: (last[r["id"]], r["id"]))
            s["route"] = {k: r[k] for k in ROUTE_FIELDS}
            s["route"]["last"] = last[r["id"]].isoformat()
            last[r["id"]] = date.fromisoformat(s["date"])
