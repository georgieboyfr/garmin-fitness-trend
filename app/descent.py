"""
Charge des descentes (fonctions pures) : ce que le HRSS ne voit pas.

En descente, le cœur travaille peu mais les muscles freinent : une longue descente raide laisse des
jambes lourdes pour un HRSS modeste. Aucun coefficient reconnu ne convertit des mètres de D− en HRSS :
en inventer un fausserait la fitness et tout ce qui en dépend. La charge des descentes est donc
suivie à part, en mètres, et comparée au coureur lui-même.

- D− raide : dénivelé perdu sur les portions à STEEP_PCT % ou plus (tranches de pente de 2 %).
- 7 derniers jours face aux 8 périodes de 7 jours d'avant. Au-dessus de la plus grosse : « inhabituel ».
"""
import json
from datetime import date, timedelta

STEEP_PCT = 10
WEEKS_BEFORE = 8
MIN_WEEKS_RUN = 4               # semaines courues parmi les 8, pour comparer
MARGIN = 1.1                    # dépasser d'au moins 10 % la plus grosse semaine récente
CHART_WEEKS = 26


def steep_loss(a: dict) -> float:
    """D− (m) d'une sortie sur les pentes d'au moins STEEP_PCT %."""
    bins = a.get("grade_bins")
    if not bins:
        return 0.0
    # tranche [low, low + 2[ : pente du milieu, low + 1
    return sum(m * -(low + 1) / 100 for low, _, m in json.loads(bins) if low + 2 <= -STEEP_PCT)


def recent(acts, today: date) -> dict | None:
    """D− raide des 7 derniers jours (aujourd'hui compris) face aux 8 périodes d'avant ; None sans
    descente raide ou sans assez de recul."""
    totals, runs = [0.0] * (WEEKS_BEFORE + 1), [0] * (WEEKS_BEFORE + 1)
    for a in acts:
        k = (today - a["start"].date()).days
        if 0 <= k < 7 * (WEEKS_BEFORE + 1):
            totals[k // 7] += steep_loss(a)
            runs[k // 7] += 1
    if not max(totals) or sum(n > 0 for n in runs[1:]) < MIN_WEEKS_RUN:
        return None
    before = max(totals[1:])
    return {"now_m": round(totals[0]), "max_m": round(before), "unusual": totals[0] > MARGIN * before}


def weekly(acts, today: date) -> list[dict]:
    """D− de chaque semaine (lundi), total et part raide, sur les 26 dernières."""
    this = today - timedelta(days=today.weekday())
    rows = {this - timedelta(weeks=k): [0.0, 0.0] for k in range(CHART_WEEKS - 1, -1, -1)}
    for a in acts:
        day = a["start"].date()
        row = rows.get(day - timedelta(days=day.weekday()))
        if row is not None:
            row[0] += a.get("loss_m") or 0.0
            row[1] += steep_loss(a)
    return [{"monday": m.isoformat(), "loss_m": round(max(t, s)), "steep_m": round(s)}
            for m, (t, s) in rows.items()]
