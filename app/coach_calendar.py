"""
Coach : le calendrier (fonctions pures). Jours de séance de la semaine, type de chaque course, courses
B et C autour de la course A (mini-affûtage, récupération, conflits), périodes particulières
(vacances, maladie, douleur...) et leur effet sur les jours et la charge.
"""
from datetime import date, timedelta

WEEKDAYS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
DEFAULT_DAY_MIN = 60            # jour possible sans durée connue


# ---------- jours retenus ----------

def chosen_days(availability: list[dict], max_sessions: int | None) -> list[dict]:
    """Jours de séance : « oui » d'abord, puis optionnels, au plus max_sessions et 6 (un jour de
    repos), chacun avec son temps maximal."""
    yes = [d for d in availability if d["status"] == "oui"]
    optional = [d for d in availability if d["status"] == "optionnel"]
    limit = min(max_sessions or 7, 6)
    picked = (yes + sorted(optional, key=lambda d: -(d.get("max_min") or 0)))[:limit]
    return sorted(({"weekday": d["weekday"], "status": d["status"],
                    "every": 1 if d["status"] == "oui" else d.get("every"),
                    "max_min": d.get("max_min") or d.get("usual_min") or DEFAULT_DAY_MIN} for d in picked),
                  key=lambda d: d["weekday"])


def week_days(days: list[dict], index: int, monday_: date | None = None,
              optional_done: dict | None = None) -> list[dict]:
    """Jours d'une semaine du plan. Un jour optionnel garde toujours sa sortie, marquée optionnelle ;
    avec une fréquence (une semaine sur n), il entre dans le plan comme un jour « oui » une semaine
    sur n (les semaines n, 2n...), sauf si une sortie optionnelle de ce jour a été faite dans les
    n − 1 semaines d'avant (optional_done : {jour de la semaine : lundis des semaines où elle l'a
    été}) : elle reste alors optionnelle, le coureur choisit quand la faire (règle de Greg du
    5 novembre 2026)."""
    out = []
    for d in days:
        every = d.get("every")
        if d["status"] != "optionnel" or not every or index % every:
            out.append(d)
            continue
        done = (optional_done or {}).get(d["weekday"]) or ()
        recent = monday_ is not None and any(
            monday_ - timedelta(weeks=every - 1) <= date.fromisoformat(m) < monday_ for m in done)
        out.append(d if recent else {**d, "status": "oui"})
    return out


# ---------- courses ----------

# plusieurs courses (étape 6) : repères généraux, à valider par Greg
RECOVERY_KM_PER_DAY = 3.0       # récupération : un jour sans séance dure par 3 km d'effort (Daniels)
RECOVERY_MIN_DAYS, RECOVERY_MAX_DAYS = 2, 21
C_RECOVERY_SHARE = 0.5          # course C courue comme une séance : moitié de la récupération
B_TAPER_DAYS = 3                # course B : mini-affûtage, 3 jours faciles avant, veille au repos
RECOVERY_LOOKBACK_DAYS = RECOVERY_MAX_DAYS
A_MIN_GAP_DAYS = 56             # deux courses A à moins de 8 semaines : conflit
B_BEFORE_A_DAYS = 21            # course B moins de 3 semaines avant la A : conflit
C_BEFORE_A_DAYS = 7             # course C dans la semaine de la A : conflit


def is_trail(race: dict) -> bool:
    """Trail : un GPX, ou plus de 15 m de D+ par km ; en maintien, l'orientation du coureur."""
    if "trail" in race:
        return bool(race["trail"])
    km = (race.get("distance_m") or 0) / 1000
    return bool(race.get("gpx_id")) or (km > 0 and (race.get("gain_m") or 0) / km > 15)


def race_kind(race: dict) -> str | None:
    """Type de course sur route, pour le travail spécifique : 5 km, 10 km, semi ou marathon (par la
    distance) ; None en trail ou sans distance."""
    km = (race.get("distance_m") or 0) / 1000
    if is_trail(race) or not km:
        return None
    return "5k" if km <= 7 else "10k" if km <= 15 else "semi" if km <= 30 else "marathon"


def effort_km(race: dict) -> float:
    """Kilomètres-effort : distance plus 1 km par 100 m de D+ ; à défaut, la durée à 6 min/km."""
    km = (race.get("distance_m") or 0) / 1000 + (race.get("gain_m") or 0) / 100
    return km or (race.get("duration_s") or 0) / 360


def recovery_days(race: dict) -> int:
    """Jours sans séance dure ni sortie longue après une course : un par 3 km d'effort (repère de
    Daniels, un jour facile par 3 000 m de course), moitié pour une course C courue en séance."""
    days = effort_km(race) / RECOVERY_KM_PER_DAY
    if race.get("priority") == "C":
        days *= C_RECOVERY_SHARE
    return int(min(max(round(days), RECOVERY_MIN_DAYS), RECOVERY_MAX_DAYS))


def race_calendar(others: list[dict], start: date, race_date: date) -> dict:
    """Courses B et C (et passées récentes) autour du plan : course par date, jours au repos
    (veille d'une B), jours faciles (mini-affûtage d'une B, récupération de chaque course), avec la
    fin de récupération de chaque course."""
    out = {"races": {}, "rest": set(), "easy": set(), "recovery": set(), "recovery_end": {}}
    for r in others:
        d = date.fromisoformat(r["race_date"])
        if d >= race_date or d < start - timedelta(days=RECOVERY_LOOKBACK_DAYS):
            continue
        if d >= start:
            out["races"][d] = r
        if r.get("priority") == "B":
            out["rest"].add(d - timedelta(days=1))
            out["easy"].update(d - timedelta(days=k) for k in range(2, B_TAPER_DAYS + 1))
        n = recovery_days(r)
        # lendemain au repos complet (course B, ou C d'au moins une heure), puis récupération
        if r.get("priority") != "C" or (r.get("duration_s") or 0) >= 3600:
            out["rest"].add(d + timedelta(days=1))
        out["recovery"].update(d + timedelta(days=k) for k in range(1, n + 1))
        out["recovery_end"][r["race_date"]] = (d + timedelta(days=n)).isoformat()
    out["easy"] |= out["recovery"]
    out["easy"] -= set(out["races"])
    out["recovery"] -= set(out["races"])
    return out


def conflicts(upcoming: list[dict]) -> list[dict]:
    """Conflits du calendrier, avec des solutions au choix du coureur : deux courses A à moins de
    8 semaines, une course B moins de 3 semaines avant une A (sa récupération mange l'affûtage),
    une course C dans la semaine d'une A."""
    out = []
    a_races = [r for r in upcoming if r["priority"] == "A"]
    for a, b in zip(a_races, a_races[1:], strict=False):
        gap = (date.fromisoformat(b["race_date"]) - date.fromisoformat(a["race_date"])).days
        if gap < A_MIN_GAP_DAYS:
            out.append({"text": f"{a['name']} et {b['name']} : deux courses A à {gap // 7} semaines d'écart, "
                                "pas le temps de récupérer de l'une puis de s'affûter pour l'autre.",
                        "solutions": [{"label": f"Passer {x['name']} en B", "race_id": x["id"],
                                       "priority": "B"} for x in (b, a)]})
    for r in upcoming:
        if r["priority"] == "A":
            continue
        d = date.fromisoformat(r["race_date"])
        a = next((x for x in a_races if date.fromisoformat(x["race_date"]) > d), None)
        if not a:
            continue
        gap = (date.fromisoformat(a["race_date"]) - d).days
        if r["priority"] == "B" and gap < B_BEFORE_A_DAYS:
            out.append({"text": f"{r['name']} (B) à {gap} jours de {a['name']} (A) : sa récupération "
                                "empiète sur l'affûtage.",
                        "solutions": [{"label": f"Passer {r['name']} en C (courue en séance)",
                                       "race_id": r["id"], "priority": "C"}]})
        elif r["priority"] == "C" and gap < C_BEFORE_A_DAYS:
            out.append({"text": f"{r['name']} (C) à {gap} jours de {a['name']} (A) : en pleine semaine de "
                                "course, elle entame la fraîcheur.",
                        "solutions": [{"label": f"Retirer {r['name']} du calendrier", "race_id": r["id"],
                                       "delete": True}]})
    return out


# ---------- périodes particulières (étape 8) ----------

RECOVERY_LOAD = 0.7             # semaine allégée : −30 % (choix de Greg)
PERIOD_LABELS = {"vacances": "Vacances", "noel": "Noël", "deplacement": "Déplacement",
                 "chargee": "Semaine chargée", "maladie": "Maladie", "blessure": "Blessure",
                 "douleur": "Douleur"}
PERIOD_REST = ("maladie", "blessure")   # sans séance par défaut, reprise progressive ensuite
REPRISE_DAYS = 7                        # semaine de reprise après une période sans course ou minimale
# semaines particulières à trois niveaux (étape 8) : le coureur choisit, sinon celui du type
LEVELS = {"aucune": "Pas de course à pied", "minimum": "Minimum (1 ou 2 footings)",
          "allégé": "Normal allégé"}
DEFAULT_LEVEL = {"vacances": "minimum", "noel": "minimum", "deplacement": "minimum", "chargee": "allégé",
                 "maladie": "aucune", "blessure": "aucune", "douleur": "allégé"}
MINIMUM_SESSIONS = 2                    # minimum : 2 footings par semaine (au prorata des jours)
LIGHT_PERIOD_CUT = 0.3                  # normal allégé : charge −30 % sur les jours de la période
SUSPEND = ("maladie", "blessure", "douleur")   # progression suspendue, que des séances faciles
REPRISE_MIN_DAYS = 7                    # reprise après une période sans course ou minimale d'une semaine


def period_level(p: dict) -> str:
    return p.get("level") or DEFAULT_LEVEL.get(p["kind"], "allégé")


def _needs_reprise(p: dict) -> bool:
    long_break = (date.fromisoformat(p["end"]) - date.fromisoformat(p["start"])).days + 1 >= REPRISE_MIN_DAYS
    return p["kind"] in SUSPEND or (period_level(p) in ("aucune", "minimum") and long_break)


def period_days(days: list[dict], monday_: date, periods: list[dict], availability: list[dict]) -> list[dict]:
    """Jours d'une semaine avec les périodes particulières du coureur (vacances, maladie...) : les
    jours d'une période remplacent les disponibilités, avec le nombre de séances prévu par semaine
    (au prorata des jours de la période dans la semaine), sinon selon son niveau : aucune séance
    (pas de course à pied), 2 footings par semaine au prorata (minimum), les jours habituels (normal
    allégé) ; placées d'abord sur les jours habituels, jamais deux jours de suite si possible,
    chacune avec la durée maximale saisie (sinon celle du jour, sinon la plus longue des jours).
    Jours en séances faciles seulement (easy_only) : niveau minimum, maladie, blessure, douleur."""
    if not periods:
        return days
    by_wd = {d["weekday"]: d for d in availability}
    longest = max((d.get("max_min") or 0 for d in availability), default=0) or DEFAULT_DAY_MIN
    out = list(days)
    for p in periods:
        start, end = date.fromisoformat(p["start"]), date.fromisoformat(p["end"])
        inside = [wd for wd in range(7) if start <= monday_ + timedelta(days=wd) <= end]
        if not inside:
            continue
        out = [d for d in out if d["weekday"] not in inside]
        n, level = p.get("sessions"), period_level(p)
        share = len(inside) / 7
        if n is None and level == "aucune":
            n = 0
        elif n is None and level == "minimum":
            n = MINIMUM_SESSIONS
        elif n is None:
            n, share = len([d for d in days if d["weekday"] in inside]), 1.0
        n = min(len(inside), int(n * share + 0.5))
        order = sorted(inside, key=lambda wd: (by_wd.get(wd, {}).get("status", "non") == "non",
                                               -(by_wd.get(wd, {}).get("max_min") or 0), wd))
        picked = []
        for wd in order:                             # d'abord sans jours de suite, puis comme on peut
            if len(picked) < n and all(abs(wd - x) > 1 for x in picked):
                picked.append(wd)
        for wd in order:
            if len(picked) < n and wd not in picked:
                picked.append(wd)
        for wd in picked:
            minutes = p.get("max_min") or by_wd.get(wd, {}).get("max_min") or longest
            out.append({"weekday": wd, "status": "oui", "every": 1, "max_min": minutes, "period": p["kind"],
                        "easy_only": level == "minimum" or p["kind"] in SUSPEND})
    return sorted(out, key=lambda d: d["weekday"])


def _period_events(monday_: date, periods: list[dict]) -> list[dict]:
    end_week = monday_ + timedelta(days=6)
    out = []
    for p in periods or []:
        start, end = date.fromisoformat(p["start"]), date.fromisoformat(p["end"])
        if start <= end_week and end >= monday_:
            level = period_level(p)
            out.append({"kind": p["kind"], "label": PERIOD_LABELS.get(p["kind"], p["kind"]),
                        "start": p["start"], "end": p["end"], "sessions": p.get("sessions"),
                        "level": level, "level_label": LEVELS[level], "suspend": p["kind"] in SUSPEND})
        elif _needs_reprise(p) and end < monday_ <= end + timedelta(days=REPRISE_DAYS):
            out.append({"kind": "reprise", "label": f"Reprise après {PERIOD_LABELS[p['kind']].lower()}",
                        "start": p["start"], "end": p["end"], "sessions": None, "level": None,
                        "suspend": False})
    return out


def period_load(load: float, monday_: date, periods: list[dict], cap: float,
                 ref_before: float | None) -> tuple[float, list[dict], bool]:
    """Charge d'une semaine avec les périodes particulières : bornée par les séances prévues,
    −30 % sur les jours d'une période « normal allégé », −30 % la semaine de reprise ; progression
    suspendue (maladie, blessure, douleur) : jamais plus que la charge d'avant. Retourne la charge,
    les évènements de la semaine et si la progression est suspendue."""
    events = _period_events(monday_, periods)
    if not events:
        return load, events, False
    load = min(load, cap)
    light = 0
    for k in range(7):
        d = monday_ + timedelta(days=k)
        if any(date.fromisoformat(p["start"]) <= d <= date.fromisoformat(p["end"])
               and period_level(p) == "allégé" for p in periods):
            light += 1
    load *= 1 - LIGHT_PERIOD_CUT * light / 7
    if any(e["kind"] == "reprise" for e in events):
        load *= RECOVERY_LOAD
    suspended = any(e.get("suspend") for e in events)
    if suspended and ref_before:
        load = min(load, ref_before)
    return load, events, suspended


def period_eves(periods: list[dict]) -> set[date]:
    """Veilles des périodes sans course ou minimales : pas de séance dure juste avant."""
    return {date.fromisoformat(p["start"]) - timedelta(days=1) for p in periods or []
            if period_level(p) in ("aucune", "minimum") or p["kind"] in SUSPEND}
