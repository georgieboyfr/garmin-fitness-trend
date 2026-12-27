"""
Séance faite face à ses cibles (fonctions pures) : les efforts courus sont comptés et comparés à ceux
du plan. Un constat, sans jugement ; le plan ne change pas.

- Efforts prévus : lus dans les étapes de la séance, comme pour la montre (watch.watch_steps).
- Efforts faits : tours structurés de la montre, sinon détection sur l'allure (intervals.py). Des
  efforts trop courts (moins de 40 s) ou trop peu nombreux ne se détectent pas : rien n'est dit.
- Allure : médiane des efforts face à la plage visée, à TOLERANCE près (les bords d'un effort détecté
  mordent un peu sur la récupération). En terrain vallonné, l'allure ne se compare pas : FC seule.
- FC : moyenne des efforts d'au moins 3 min ; plus courts, le cœur n'a pas le temps de monter.
- Séance facile ou sortie longue : FC moyenne face à la plage d'endurance.
"""
from statistics import median

from .intervals import MIN_EFFORT_S, MIN_EFFORTS
from .watch import watch_steps

TOLERANCE = 0.02
HR_TOLERANCE = 2
HR_MIN_S = 180
EASY_HR_TOLERANCE = 3


def _planned(session: dict) -> list[dict]:
    """Efforts prévus, un par répétition : {end, value}."""
    out = []
    for st in watch_steps(session):
        times, steps = (st["times"], st["steps"]) if "times" in st else (1, [st])
        out += [s for s in steps if s["kind"] == "work" and s["end"] != "lap"] * times
    return out


def _intensity(session: dict) -> dict:
    """Cible commune à tous les efforts de la séance ; vide s'il y en a plusieurs."""
    found = [s.get("intensity") or {} for s in session.get("steps") or [] if s["kind"] == "work"]
    return found[0] if found and all(i.get("key") == found[0].get("key") for i in found) else {}


def _pace(s_km: float) -> str:
    s = round(s_km)
    return f"{s // 60}:{s % 60:02d}"


def _place(value, low, high, tolerance) -> str:
    if low and value < low - tolerance:
        return "below"
    return "above" if high and value > high + tolerance else "in"


def compare(session: dict, found: dict | None, avg_hr: float | None = None) -> dict | None:
    """found : intervalles de la sortie (detail.session_intervals) ; avg_hr : sa FC moyenne.
    state : ok, faster, slower, harder, easier, partial ; text : une phrase. None si rien n'est
    comparable."""
    if session.get("type") == "course":
        return None
    planned = _planned(session) if session.get("hard") else []
    if not planned:
        return _easy(session, avg_hr)
    rows = [r for r in (found or {}).get("rows") or [] if r["kind"] == "effort" and r["duration_s"]]
    if not rows:
        return None
    detected = found.get("origin") == "detected"
    if detected and (len(planned) < MIN_EFFORTS
                     or any(p["end"] == "time" and p["value"] < MIN_EFFORT_S for p in planned)):
        return None                 # la détection ne peut pas voir cette séance : ne rien conclure
    n, wanted = len(rows), len(planned)
    parts = [f"{n} effort{'s' if n > 1 else ''} pour {wanted} prévu{'s' if wanted > 1 else ''}"]
    state = "partial" if n < wanted else "ok"
    target = _intensity(session)
    pace, hr = target.get("pace"), target.get("hr")
    paces = [r["duration_s"] / r["distance_m"] * 1000 for r in rows if r.get("distance_m")]
    if pace and paces and not (target.get("pace_text") or "").startswith("VAP"):
        value = median(paces)
        place = _place(value, *pace, TOLERANCE * pace[1])
        parts.append(f"allure {_pace(value)} /km pour {_pace(pace[0])} à {_pace(pace[1])} visés")
        if place != "in":
            state = state if state == "partial" else "faster" if place == "below" else "slower"
            parts[-1] += ", plus vite que prévu" if place == "below" else ", plus lent que prévu"
    elif hr and (rates := [r["avg_hr"] for r in rows if r.get("avg_hr") and r["duration_s"] >= HR_MIN_S]):
        value = round(median(rates))
        place = _place(value, *hr, HR_TOLERANCE)
        low, high = hr
        aim = f"{low} à {high}" if low and high else f"plus de {low}" if low else f"moins de {high}"
        parts.append(f"FC {value} pour {aim}")
        if place != "in":
            state = state if state == "partial" else "harder" if place == "above" else "easier"
    return {"state": state, "text": " ; ".join(parts), "detected": detected}


def _easy(session: dict, avg_hr: float | None) -> dict | None:
    """Séance d'endurance : la FC moyenne reste-t-elle dans la plage facile ?"""
    steps = [s for s in session.get("steps") or [] if s["kind"] in ("steady", "work")]
    hr = (steps[0].get("intensity") or {}).get("hr") if len(steps) == 1 else None
    if session.get("hard") or not avg_hr or not hr or (steps[0]["intensity"].get("key") != "endurance"):
        return None
    if _place(avg_hr, None, hr[1], EASY_HR_TOLERANCE) == "above":
        return {"state": "harder", "detected": False,
                "text": f"FC moyenne {round(avg_hr)} pour {hr[0]} à {hr[1]} visés : plus soutenu que "
                        "l'endurance prévue"}
    return {"state": "ok", "detected": False, "text": f"FC moyenne {round(avg_hr)}, dans l'endurance prévue"}
