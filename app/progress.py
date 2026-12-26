"""
Progrès du coureur (fonctions pures) : sa FC à la même vitesse d'une année à l'autre, et ses préparations de
course comparées.

FC selon la vitesse : les minutes stables de chaque sortie (hr_speed.steady_blocks, vitesse ajustée à la
pente), par année et par tranche de vitesse. La chaleur ferait passer un été pour une baisse de forme : si
son effet est mesuré chez ce coureur (weather.heat_effect), il est retiré de la FC de chaque sortie ; sinon,
les sorties d'au moins 25 °C sont écartées. Une sortie sans météo connue est gardée telle quelle. L'écart
entre deux années ne compare que les vitesses courues les deux années.

Préparations : la charge des 12 semaines avant chaque course confirmée, comptées à rebours depuis la
veille de la course, avec son résultat (allure comparée aux sorties habituelles) ; et celle en cours vers
la prochaine course. Rien n'est conclu sur « la meilleure méthode » : trop peu de courses pour cela.
"""

from datetime import date, timedelta
from math import log
from statistics import median

from .weather import heat

SPEED_STEP = 0.2  # m/s
MIN_BLOCKS = 20  # minutes stables par point
MIN_RUNS = 4  # sorties différentes par point
MIN_COMMON = 2  # vitesses communes pour comparer deux années
SAME_BPM = 1.5  # en dessous : pareil
TOO_WARM_C = 25.0  # écartées si l'effet de la chaleur n'est pas mesuré

PREP_WEEKS = 12
SHOWN = 3  # préparations affichées au départ, en plus de celle en cours


def heat_correction(effect: dict) -> float | None:
    """Battements à retirer par degré de chaleur, si l'effet est net chez ce coureur (weather.heat_effect)."""
    return effect["per_10c"] / 10 if effect["status"] == "measured" else None


def hr_curves(runs: list[dict], bpm_per_degree: float | None = None) -> list[dict]:
    """runs : weather.runs_with_weather. Pour chaque année : FC médiane par tranche de vitesse, ramenée
    à un temps frais avec bpm_per_degree (heat_correction)."""
    cells: dict[int, dict[int, dict]] = {}
    for r in runs:
        known = r["temp"] is not None
        if known and bpm_per_degree is None and r["temp"] >= TOO_WARM_C:
            continue
        extra = heat(r["temp"]) * bpm_per_degree if known and bpm_per_degree else 0.0
        year = cells.setdefault(int(r["start"][:4]), {})
        for v, hr in r["blocks"]:
            c = year.setdefault(round(v / SPEED_STEP), {"hr": [], "runs": set()})
            c["hr"].append(hr - extra)
            c["runs"].add(r["id"])
    out = []
    for y in sorted(cells):
        points = [
            {"speed": round(k * SPEED_STEP, 1), "hr": round(median(c["hr"]), 1), "minutes": len(c["hr"])}
            for k, c in sorted(cells[y].items())
            if len(c["hr"]) >= MIN_BLOCKS and len(c["runs"]) >= MIN_RUNS
        ]
        if points:
            out.append({"year": y, "points": points})
    return out


def hr_change(curves: list[dict]) -> dict | None:
    """Écart moyen de FC entre les deux dernières années, aux vitesses communes (pondéré par le temps
    passé à chacune la moins courue des deux années). verdict : better, same ou worse."""
    if len(curves) < 2:
        return None
    before, now = curves[-2], curves[-1]
    old = {p["speed"]: p for p in before["points"]}
    pairs = [(p["hr"] - old[p["speed"]]["hr"], min(p["minutes"], old[p["speed"]]["minutes"]))
             for p in now["points"] if p["speed"] in old]
    if len(pairs) < MIN_COMMON:
        return None
    diff = sum(d * w for d, w in pairs) / sum(w for _, w in pairs)
    return {
        "year": now["year"],
        "before": before["year"],
        "bpm": round(diff, 1),
        "verdict": "same" if abs(diff) < SAME_BPM else "better" if diff < 0 else "worse",
    }


def _weeks(race_day: date, daily: dict[date, float], today: date) -> list[float | None]:
    """Charge des 12 semaines avant la course (la dernière finit la veille) ; None si pas terminée."""
    out = []
    for k in range(PREP_WEEKS, 0, -1):
        first = race_day - timedelta(days=7 * k)
        days = [first + timedelta(days=i) for i in range(7)]
        out.append(round(sum(daily.get(d, 0.0) for d in days)) if days[-1] < today else None)
    return out


def _facts(race_day: date, acts: list[dict], weeks: list[float | None]) -> dict:
    start = race_day - timedelta(days=7 * PREP_WEEKS)
    runs = [a for a in acts if start <= a["start"].date() < race_day]
    done = [w for w in weeks if w is not None]
    longest = max((a["moving_duration_s"] or 0 for a in runs), default=0)
    return {
        "load_week": round(sum(done) / len(done)) if done else None,
        "peak_week": max(done, default=None),
        "km_week": round(sum(a["distance_km"] for a in runs) / len(done), 1) if done else None,
        "longest_s": longest or None,
    }


def effort_km(distance_km: float, gain_m: float) -> float:
    return distance_km + (gain_m or 0) / 100


def preparations(races: list[dict], acts: list[dict], daily: dict[date, float], today: date,
                 upcoming: dict | None = None) -> dict:
    """races : courses.race_page. upcoming : {name, date, distance_km, gain_m} de la prochaine course.
    shown : affichées au départ, celles dont l'effort (km + D+/100) ressemble le plus à la prochaine
    course, sinon les plus récentes."""
    first = min((a["start"].date() for a in acts), default=today)
    out = []
    for r in races:
        day = date.fromisoformat(r["date"])
        if day - timedelta(days=7 * PREP_WEEKS) < first:
            continue  # historique trop court pour voir toute la préparation
        weeks = _weeks(day, daily, today)
        if not any(weeks):
            continue
        out.append({
            "id": r["id"], "name": r["name"] or "Sans nom", "date": r["date"], "weeks": weeks,
            "result_pct": r["faster_than_usual_pct"], "effort_km": effort_km(r["distance_km"], r["gain_m"]),
            **_facts(day, acts, weeks),
        })
    current, starts_in = None, None
    if upcoming:
        day = date.fromisoformat(upcoming["date"])
        weeks = _weeks(day, daily, today)
        effort = effort_km(upcoming["distance_km"], upcoming["gain_m"]) if upcoming["distance_km"] else None
        if any(w is not None for w in weeks):
            current = {**upcoming, "weeks": weeks, "current": True, **_facts(day, acts, weeks)}
        else:
            starts_in = max(1, (day - timedelta(days=7 * PREP_WEEKS) - today).days // 7 + 1)
        if effort:
            ranked = sorted(out, key=lambda p: abs(log(max(p["effort_km"], 1) / effort)))
        else:
            ranked = out
    else:
        ranked = out
    shown = {p["id"] for p in ranked[:SHOWN]}
    results = [p["result_pct"] for p in out if p["result_pct"] is not None]
    for p in out:
        p["shown"] = p["id"] in shown
        p["best"] = len(results) >= 2 and p["result_pct"] == max(results) and results.count(max(results)) == 1
    return {"races": out, "current": current, "starts_in": starts_in}
