"""
Fiabilité du coach : la fitness que le plan annonçait 4 semaines plus tôt, face à celle atteinte.

Chaque lundi, la fitness prévue au bout de 4 semaines est enregistrée, avec la charge prévue ; les 12
semaines d'avant sont rejouées une fois (marquées comme telles : elles utilisent les réglages
d'aujourd'hui). L'écart se lit avec la charge réellement faite : un plan peu suivi n'est pas une
mauvaise prévision.
"""

from datetime import UTC, date, datetime, timedelta
from statistics import median

WEEKS = 4
REPLAY_WEEKS = 12
FOLLOWED = (0.8, 1.2)  # plan suivi : entre 80 et 120 % de la charge prévue
MIN_FOLLOWED = 3


def forecast(plan: dict | None, monday: date) -> dict | None:
    """Fitness prévue au soir du dimanche de la 4e semaine ; None si le plan s'arrête avant."""
    target = (monday + timedelta(days=7 * WEEKS - 1)).isoformat()
    row = next((p for p in (plan or {}).get("series") or [] if p["date"] == target), None)
    if row is None or len(plan["weeks"]) < WEEKS or plan.get("start_fitness") is None:
        return None
    return {
        "monday": monday.isoformat(),
        "target_day": target,
        "start_fitness": plan["start_fitness"],
        "predicted": row["fitness"],
        "planned_load": sum(w["planned_load"] for w in plan["weeks"][:WEEKS]),
    }


def record(conn, week_plan, this_monday: date) -> int:
    """Prévisions manquantes, de cette semaine et des 12 d'avant. week_plan(lundi) : le plan de ce lundi."""
    have = {r[0] for r in conn.execute("SELECT monday FROM coach_fitness_forecasts")}
    done = 0
    for k in range(REPLAY_WEEKS, -1, -1):
        monday = this_monday - timedelta(weeks=k)
        if monday.isoformat() in have or not (f := forecast(week_plan(monday), monday)):
            continue
        with conn:
            conn.execute(
                "INSERT INTO coach_fitness_forecasts (monday, target_day, start_fitness, predicted,"
                " planned_load, replayed, computed_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (*f.values(), int(k > 0), datetime.now(UTC).replace(microsecond=0).isoformat()),
            )
        done += 1
    return done


def stored(conn) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM coach_fitness_forecasts ORDER BY monday")]


def review(rows: list[dict], daily: dict[date, float], fitness_on, today: date) -> dict:
    """Prévisions arrivées à échéance : fitness atteinte, part de la charge prévue réellement faite, et
    écart type quand le plan a été suivi. fitness_on(jour) : fitness du modèle ce jour-là."""
    out = []
    for r in rows:
        target, monday = date.fromisoformat(r["target_day"]), date.fromisoformat(r["monday"])
        if target >= today:
            continue
        load = sum(v for d, v in daily.items() if monday <= d <= target)
        reached = fitness_on(target)
        if reached is None:
            continue
        share = load / r["planned_load"] if r["planned_load"] else None
        out.append(
            {
                **r,
                "reached": round(reached, 1),
                "error": round(reached - r["predicted"], 1),
                "share_pct": round(share * 100) if share is not None else None,
                "followed": share is not None and FOLLOWED[0] <= share <= FOLLOWED[1],
            }
        )
    followed = [abs(x["error"]) for x in out if x["followed"]]
    return {
        "rows": out,
        "followed": len(followed),
        "next": next((r["target_day"] for r in rows if date.fromisoformat(r["target_day"]) >= today), None),
        "typical_error": round(median(followed), 1) if len(followed) >= MIN_FOLLOWED else None,
    }
