"""
Plan de course (fonctions pures) : le parcours découpé en étapes, avec le temps de passage de chacune,
pour la montre, et le ravitaillement à prévoir entre deux ravitos.

- Trail : une étape par tronçon de l'estimateur (montée, descente, vallonné, plat), coupée aux
  ravitos ; les tronçons très courts et, au-delà de MAX_STEPS étapes, les plus courts sont fusionnés
  avec leur voisin. Chaque ravito est une étape à part, terminée au bouton Lap : la montre se recale
  sur le vrai ravito, car sa distance dérive de celle du parcours.
- Route : une étape par km jusqu'à 12 km, par 5 km au-delà.
- Aucune alerte (comme les séances) : le passage visé et l'allure sont dans la note de l'étape.
- Ravitaillement : les quantités par heure sont celles du coureur, saisies par lui ; rien n'est proposé.
"""
from .watch import NOTE_MAX, workout_payload

MAX_STEPS = 45                 # étapes de la montre, ravitos compris (Garmin en accepte 50)
MIN_LEG_KM = 0.3
ROAD_BLOCK_KM = ((12, 1), (float("inf"), 5))
CLIMB_M_PER_KM = 20            # montée ou descente nette d'une étape fusionnée


def _clock(seconds: float) -> str:
    s = round(seconds)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def _pace(s_km: float) -> str:
    s = round(s_km)
    return f"{s // 60}:{s % 60:02d} /km"


def _km(value: float) -> str:
    return f"{value:.1f}".replace(".0", "").replace(".", ",")


def _name(gain: float, loss: float, km: float) -> str:
    net = (gain - loss) / km if km else 0
    if net >= CLIMB_M_PER_KM:
        return "Montée"
    if net <= -CLIMB_M_PER_KM:
        return "Descente"
    return "Vallonné" if (gain + loss) / max(km, 0.1) >= CLIMB_M_PER_KM else "Plat"


def _leg(start_km, end_km, seconds, passage_s, gain=0, loss=0, name=None) -> dict:
    km = end_km - start_km
    return {"start_km": round(start_km, 2), "end_km": round(end_km, 2), "seconds": seconds,
            "passage_s": passage_s, "gain_m": round(gain), "loss_m": round(loss),
            "name": name or _name(gain, loss, km)}


def _join(a: dict, b: dict) -> dict:
    return _leg(a["start_km"], b["end_km"], a["seconds"] + b["seconds"], b["passage_s"],
                a["gain_m"] + b["gain_m"], a["loss_m"] + b["loss_m"])


def _merge_shortest(groups: list[list[dict]]) -> bool:
    """Fusionne l'étape la plus courte avec son voisin le plus court, sans franchir un ravito."""
    best = min(((leg["end_km"] - leg["start_km"], g, i) for g, legs in enumerate(groups) if len(legs) > 1
                for i, leg in enumerate(legs)), default=None)
    if best is None:
        return False
    legs, i = groups[best[1]], best[2]
    around = [j for j in (i - 1, i + 1) if 0 <= j < len(legs)]
    j = min(around, key=lambda j: legs[j]["end_km"] - legs[j]["start_km"])
    a, b = min(i, j), max(i, j)
    legs[a:b + 1] = [_join(legs[a], legs[b])]
    return True


def trail_legs(segments: list[dict], aid: list[dict]) -> list[dict]:
    """Étapes d'un trail à partir des tronçons et des ravitos de l'estimateur (temps totaux).
    aid : aid_table, arrivée comprise. Une étape de ravito a la clé stop."""
    stations = [a for a in aid if not a.get("finish")]
    groups, current, k = [], [], 0
    for s in segments:
        start, end = s["start_km"], s["end_km"]
        length = max(end - start, 1e-6)
        while k < len(stations) and stations[k]["km"] <= end:
            km = max(stations[k]["km"], start)
            part = (km - start) / length
            if km - start > 1e-6:
                current.append(_leg(start, km, 0, stations[k]["arrival_s"], s["gain_m"] * part,
                                    s["loss_m"] * part, s["label"]))
            groups.append(current)
            current, start, k = [], km, k + 1
        if end - start > 1e-6:
            part = (end - start) / length
            current.append(_leg(start, end, 0, s["passage_s"], s["gain_m"] * part, s["loss_m"] * part,
                                s["label"]))
    groups.append(current)
    # durée de chaque étape : écart entre passages, le ravito étant quitté à son heure de départ
    left = 0.0
    for g, legs in enumerate(groups):
        for leg in legs:
            leg["seconds"], left = max(0.0, leg["passage_s"] - left), leg["passage_s"]
        if g < len(stations):
            left = stations[g]["departure_s"]
    for legs in groups:
        while len(legs) > 1 and min(x["end_km"] - x["start_km"] for x in legs) < MIN_LEG_KM:
            _merge_shortest([legs])
    while sum(len(x) for x in groups) + len(stations) > MAX_STEPS and _merge_shortest(groups):
        pass
    out = []
    for g, legs in enumerate(groups):
        out += legs
        if g < len(stations):
            a = stations[g]
            out.append({"stop": True, "name": a["name"], "start_km": a["km"], "end_km": a["km"],
                        "seconds": a["departure_s"] - a["arrival_s"], "passage_s": a["arrival_s"]})
    return out


def road_legs(distance_m: float, seconds: float) -> list[dict]:
    """Étapes régulières d'une course sur route."""
    total = distance_m / 1000
    block = next(b for limit, b in ROAD_BLOCK_KM if total <= limit)
    marks = [float(k) for k in range(block, int(total) + 1, block)]
    if not marks or total - marks[-1] > 0.05:
        marks.append(total)
    else:
        marks[-1] = total
    out, prev = [], 0.0
    for m in marks:
        out.append(_leg(prev, m, (m - prev) / total * seconds, m / total * seconds, name="Régulier"))
        prev = m
    return out


def fuel(legs: list[dict], quantities: dict, factor: float = 1.0) -> list[dict]:
    """Glucides (g) et eau (ml) à emporter entre deux ravitos, aux quantités horaires du coureur ;
    None pour ce qu'il n'a pas renseigné."""
    rows, start, since = [], "Départ", 0.0
    points = [x for x in legs if x.get("stop")]
    finish = legs[-1] if legs else None
    for p in [*points, *([{**finish, "name": "Arrivée", "seconds": 0}] if finish else [])]:
        hours = (p["passage_s"] - since) * factor / 3600

        def amount(key, step, hours=hours):
            value = quantities.get(key)
            return round(value * hours / step) * step if value else None
        rows.append({"from": start, "to": p["name"], "km": p["end_km"], "seconds": hours * 3600,
                     "carbs_g": amount("carbs_g_h", 5), "water_ml": amount("water_ml_h", 50),
                     "water_hot_ml": amount("water_hot_ml_h", 50)})
        start, since = p["name"], p["passage_s"] + p["seconds"]
    return rows


def _fuel_text(row: dict, hot: bool) -> str:
    water = (row["water_hot_ml"] if hot else None) or row["water_ml"]
    parts = [f"{row['carbs_g']} g de glucides"] if row["carbs_g"] else []
    if water:
        parts.append(f"{water} ml")
    return f"Jusqu'à {row['to']} : {' et '.join(parts)}" if parts else ""


def watch_plan(name: str, legs: list[dict], base_s: float, target_s: float, quantities: dict | None = None,
               hot: bool = False) -> dict:
    """Entraînement Garmin du plan de course, tous les temps ramenés au temps visé."""
    factor = target_s / base_s
    rows = fuel(legs, quantities or {}, factor)
    steps, k = [], 0
    for i, leg in enumerate(legs):
        passage = _clock(leg["passage_s"] * factor)
        if leg.get("stop"):
            k += 1
            extra = _fuel_text(rows[k], hot)
            note = f"{leg['name']}, arrivée visée {passage}. Lap en repartant. {extra}".strip()
            steps.append({"kind": "recovery", "end": "lap", "value": None, "note": note[:NOTE_MAX]})
            continue
        km = leg["end_km"] - leg["start_km"]
        climb = " ".join(t for t in (f"+{leg['gain_m']}" if leg["gain_m"] >= 10 else "",
                                     f"−{leg['loss_m']}" if leg["loss_m"] >= 10 else "") if t)
        note = (f"Km {_km(leg['end_km'])} à {passage}. {leg['name']}{f' ({climb} m)' if climb else ''}, "
                f"{_pace(leg['seconds'] * factor / km)}")
        if i == 0 and (extra := _fuel_text(rows[0], hot)):
            note += f". {extra}"
        steps.append({"kind": "work", "end": "distance", "value": round(km * 1000), "note": note[:NOTE_MAX]})
    return workout_payload(f"{name} · {_clock(target_s)}", steps, target_s,
                           "Plan de course : passages visés en temps total, arrêts compris. La distance de "
                           "la montre peut s'écarter de celle du parcours ; le bouton Lap passe à l'étape "
                           "suivante.")
