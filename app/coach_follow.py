"""
Coach : ce que le coureur a vraiment fait du plan (fonctions pures). Un plan peu suivi se
reconstruit tout seul, avec un message (choix de Greg du 23 décembre 2026, section 10 du brief) :

- décrochage : au moins 2 semaines de suite où la charge réelle est sous la moitié de celle qui
  entretient la fitness du moment ; le plan repart alors d'une ou deux semaines de reprise en
  endurance, puis de phases recalculées sur le temps qui reste ;
- semaine allégée méritée : seulement après 2 vraies semaines de charge ;
- rotation des séances : une semaine de charge non faite ne compte pas ;
- rythme réel : un coureur qui sort durablement moins souvent que prévu reçoit un plan à son
  nombre de sorties ; les autres jours restent proposés en bonus.

Tout se mesure en proportion de la fitness du coureur, sans valeur propre à l'un d'eux. Rien n'est
stocké : les mêmes sorties et les mêmes bilans redonnent le même plan.
"""
import math
from datetime import date, timedelta
from statistics import median

from . import stats
from .coach_calendar import DEFAULT_DAY_MIN, recovery_days
from .coach_load import DEFAULT_RATES, monday, run_kind

LOW_SHARE = 0.5                 # semaine peu courue : sous la moitié de la charge d'entretien
CHARGED_SHARE = 0.75            # vraie semaine de charge : au moins les trois quarts
DROP_WEEKS = 2                  # décrochage : 2 semaines peu courues de suite
LONG_DROP_WEEKS = 4             # à partir de 4 semaines, deux semaines de reprise au lieu d'une
LOOKBACK_WEEKS = 8              # semaines d'avant le plan regardées aussi
RHYTHM_WEEKS = 4                # rythme réel : les 4 dernières semaines courues
RHYTHM_BELOW = 3                # dont au moins 3 sous le nombre de séances prévues
RHYTHM_MIN = 2                  # jamais moins de 2 séances par semaine
RHYTHM_UP_WEEKS = 2             # 2 semaines au-dessus de la limite : une séance revient dans le plan
VOLUME_SAME = 0.10              # volume « comme prévu » : à moins de 10 %
TOO_CLOSE = ("ta course est trop proche pour une semaine de reprise, la charge repart simplement de ta "
             "forme réelle")


# ---------- semaines réellement courues ----------

def _quiet_weeks(acts, race_ids, others, taper) -> set[date]:
    """Semaines où peu courir est normal : affûtage du plan, course, semaine d'avant et
    récupération (courses du calendrier et sorties confirmées comme courses)."""
    races = [(date.fromisoformat(r["race_date"]), r) for r in others or []]
    races += [(a["start"].date(), {"distance_m": (a.get("distance_km") or 0) * 1000,
                                   "gain_m": a.get("gain_m") or 0,
                                   "duration_s": a.get("moving_duration_s")})
              for a in acts if a.get("id") in race_ids]
    out = set(taper)
    for day, race in races:
        m, last = monday(day) - timedelta(days=7), monday(day + timedelta(days=recovery_days(race)))
        while m <= last:
            out.add(m)
            m += timedelta(days=7)
    return out


def weeks_run(acts, today: date, since: date, race_ids=(), others=(), taper=()) -> list[dict]:
    """Semaines pleines passées depuis `since` : part de la charge d'entretien réalisée (share, None
    sans fitness), peu courue (low), vraie semaine de charge (charged), semaine de course ou de
    récupération (quiet), et si elle compte dans la rotation des séances (counts). Une sortie sans
    charge connue (sans FC, ou pas encore analysée) est estimée sur sa durée."""
    this_monday, first = monday(today), monday(since)
    daily, by_week = {}, {}
    for a in acts:
        d = a["start"].date()
        if d >= this_monday:
            continue
        load = a.get("hrss") or (a.get("moving_duration_s") or 0) / 3600 * DEFAULT_RATES[0]
        daily[d] = daily.get(d, 0.0) + load
        by_week.setdefault(monday(d), []).append((a, load))
    if not daily or first >= this_monday:
        return []
    fitness = {p["date"]: p["fitness"] for p in stats.banister(daily, min(daily), this_monday)}
    quiet = _quiet_weeks(acts, race_ids, others, taper)
    out, m = [], first
    while m < this_monday:
        runs = by_week.get(m, [])
        hold = 7 * fitness.get(m - timedelta(days=1), 0.0)
        share = sum(load for _, load in runs) / hold if hold > 0 else None
        kinds = [run_kind(a) for a, _ in runs]
        charged = share is None or share >= CHARGED_SHARE
        out.append({"monday": m, "share": share, "quiet": m in quiet,
                    "low": share is not None and share < LOW_SHARE and m not in quiet,
                    "charged": charged,
                    "counts": charged or any(k in ("steady", "hard") for k in kinds)})
        m += timedelta(days=7)
    return out


def dropout(weeks: list[dict]) -> dict | None:
    """Dernier décrochage : au moins DROP_WEEKS semaines peu courues de suite. from : première
    semaine, since : le lundi où le plan repart, weeks_off : sa durée, resume : semaines de
    reprise. Il avance d'une semaine tant que le coureur n'a pas repris."""
    last, streak = None, []
    for w in weeks:
        streak = [*streak, w["monday"]] if w["low"] else []
        if len(streak) >= DROP_WEEKS:
            last = streak
    if not last:
        return None
    return {"from": last[0], "since": last[-1] + timedelta(days=7), "weeks_off": len(last),
            "resume": 2 if len(last) >= LONG_DROP_WEEKS else 1}


class Charged:
    """Compte des vraies semaines de charge depuis la dernière semaine allégée : une allégée ne se
    prend qu'après `needed` d'entre elles, sinon elle devient une semaine de charge."""

    def __init__(self, needed: int):
        self.needed, self.n = needed, 0

    def kind(self, kind: str) -> str:
        """Type réel d'une semaine du plan."""
        return "charge" if kind == "allégée" and self.n < self.needed else kind

    def past(self, kind: str, week: dict | None):
        """Semaine passée, avec ce qui en a été fait (weeks_run ; None : inconnu, comme prévu)."""
        if self.kind(kind) == "allégée" or (week and week["low"]):
            self.n = 0                      # allégée prise, ou semaine peu courue : repos de fait
        elif week is None or week["charged"] or week["quiet"]:
            self.n += 1

    def planned(self, kind: str):
        self.n = 0 if kind == "allégée" else self.n + 1


# ---------- rythme réel ----------

def rhythm(summaries: dict[str, dict | None], day: date) -> dict | None:
    """Nombre de séances par semaine que le coureur tient vraiment, d'après les bilans des semaines
    d'avant `day` ({lundi : bilan}) ; None s'il suit le nombre prévu. Au moins 3 des 4 dernières
    semaines sous le nombre prévu : le plan passe à la médiane de ses sorties (2 au moins). Deux
    semaines de suite au-dessus : une séance ou plus revient. Les semaines sans aucune sortie
    (absence, pas un rythme) ou sans séance prévue sont ignorées. limit : séances par semaine,
    usual : ce que le plan prévoyait avant."""
    limit = usual = None
    window: list[tuple[int, int]] = []                  # (sorties faites, séances prévues)
    for iso in sorted(summaries):
        s = summaries[iso]
        if not s or iso >= monday(day).isoformat():
            continue
        runs, planned = s["done"]["runs"], s["planned"]["sessions"]
        if not runs or not planned:
            continue
        window = [*window, (runs, planned)][-RHYTHM_WEEKS:]
        above = window[-RHYTHM_UP_WEEKS:]
        if limit and len(above) == RHYTHM_UP_WEEKS and all(r > limit for r, _ in above):
            limit = min(r for r, _ in above)
            if limit >= usual:
                limit = usual = None
            window = []
        elif sum(r < p for r, p in window) >= RHYTHM_BELOW:
            held = max(RHYTHM_MIN, math.ceil(median(r for r, _ in window)))
            before = max(p for _, p in window)
            if held < before:
                limit, usual = held, usual or before
                window = []
    return {"limit": limit, "usual": usual} if limit else None


def limit_days(days: list[dict], limit: int | None, acts, today: date) -> list[dict]:
    """Jours du plan au rythme réel : les `limit` jours où le coureur sort le plus (8 dernières
    semaines ; à égalité, les plus longs), sans deux jours de suite si possible ; les autres jours
    « oui » deviennent optionnels, en bonus."""
    core = [d for d in days if d.get("status") != "optionnel"]
    if not limit or len(core) <= limit:
        return days
    since = monday(today) - timedelta(weeks=LOOKBACK_WEEKS)
    runs = [a["start"].weekday() for a in acts if since <= a["start"].date() < monday(today)]
    order = sorted(core, key=lambda d: (-runs.count(d["weekday"]), -(d.get("max_min") or DEFAULT_DAY_MIN),
                                        d["weekday"]))
    kept: list[int] = []
    for apart in (True, False):
        for d in order:
            wd = d["weekday"]
            if len(kept) < limit and wd not in kept and (
                    not apart or all((wd - x) % 7 not in (1, 6) for x in kept)):
                kept.append(wd)
    return [d if d.get("status") == "optionnel" or d["weekday"] in kept
            else {**d, "status": "optionnel", "every": None} for d in days]


# ---------- prévenir ----------

def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'s' if n > 1 else ''}"


def off_text(rebuilt: dict) -> str:
    return f"{_plural(rebuilt['weeks_off'], 'semaine')} de suite peu courues"


def message(summary: dict | None, plan: dict | None, races=()) -> dict | None:
    """Ce que le recalcul du lundi a changé, pour la semaine en cours. summary : bilan de la semaine
    d'avant ; plan : celui du lundi ; races : échéances avec target_verdict. text : la phrase de
    chaque semaine ; details : plan reconstruit, rythme réel ; major : à mettre en avant (le plan
    vient d'être reconstruit)."""
    if not plan or not plan.get("weeks"):
        return None
    week, parts = plan["weeks"][0], []
    if summary and summary["planned"]["sessions"]:
        n, p = summary["done"]["sessions"], summary["planned"]["sessions"]
        parts.append(f"{_plural(n, 'séance')} faite{'s' if n > 1 else ''} sur {p} la semaine dernière")
    before = ((summary or {}).get("next") or {}).get("minutes")
    if before and week["minutes"]:
        if abs(week["minutes"] / before - 1) < VOLUME_SAME:
            parts.append(f"cette semaine comme prévu ({week['minutes']} min)")
        else:
            verb = "réduite" if week["minutes"] < before else "portée"
            parts.append(f"cette semaine {verb} à {week['minutes']} min au lieu de {before}")
    details, rebuilt, limited = [], plan.get("rebuilt"), plan.get("rhythm")
    major = bool(rebuilt and rebuilt["since"] == week["monday"])
    if major:
        how = (f"le plan est reconstruit, avec {_plural(rebuilt['resume'], 'semaine')} de reprise en "
               "endurance, puis des phases recalculées sur le temps qui reste"
               if rebuilt["resume"] else TOO_CLOSE)
        details.append(f"{off_text(rebuilt)} : {how}. Rien à rattraper.")
        details += [f"{r['name']} : objectif trop ambitieux pour ta forme, à revoir." for r in races
                    if (r.get("target_verdict") or {}).get("key") == "ambitious"]
    if limited:
        details.append(f"Plan à {limited['limit']} séances par semaine au lieu de {limited['usual']}, ton "
                       "rythme de ces dernières semaines. Les autres jours restent en bonus : cours plus "
                       f"de {limited['limit']} fois par semaine deux semaines de suite et ils reviennent "
                       "dans le plan.")
    if not parts and not details:
        return None
    return {"text": "Plan recalculé lundi : " + ", ".join(parts) + "." if parts else None,
            "details": details, "major": major}


def notification(plan: dict | None, next_monday: date) -> str | None:
    """Phrase ajoutée à la notification du dimanche quand le plan de lundi est reconstruit."""
    rebuilt = (plan or {}).get("rebuilt")
    if not rebuilt or rebuilt["since"] != next_monday.isoformat():
        return None
    how = (f"ton plan est reconstruit à partir de lundi, avec {_plural(rebuilt['resume'], 'semaine')} de "
           "reprise en endurance" if rebuilt["resume"] else TOO_CLOSE)
    return f"{off_text(rebuilt)} : {how}."
