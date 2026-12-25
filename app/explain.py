"""
Une phrase pour comprendre une sortie (fonctions pures) : pourquoi la FC était plus haute, plus basse ou
conforme à l'habitude, à partir de ce que l'application sait déjà.

Ordre des explications : la chaleur (effet mesuré sur les sorties du coureur, weather.py), la charge des
deux jours précédents face à ses habitudes, une reprise après une coupure. Sans explication, le dire :
jamais de cause inventée, jamais de diagnostic. Les règles sont explicites, sans LLM.
"""
from datetime import date, timedelta

import numpy as np

from .hr_speed import SAME_THRESHOLD_BPM

LOAD_DAYS = 90
HEAVY_PCT, LIGHT_PCT = 80, 20      # deux jours chargés ou légers : par rapport aux 90 derniers
BREAK_DAYS = 10                    # reprise : au moins 10 jours sans courir
STREAK = 3


def load_context(daily: dict[date, float], day: date) -> dict:
    """Charge des deux jours d'avant (lourde, légère ou habituelle pour ce coureur) et jours écoulés
    depuis la sortie précédente. daily : charge HRSS par jour."""
    past = [d for d in daily if d < day]
    gap = (day - max(past)).days if past else None

    def two_days(d: date) -> float:
        return daily.get(d - timedelta(days=1), 0.0) + daily.get(d - timedelta(days=2), 0.0)
    before = two_days(day)
    history = [two_days(day - timedelta(days=k)) for k in range(1, LOAD_DAYS + 1)]
    ran = [v for v in history if v > 0]
    if len(ran) < 15:
        return {"level": None, "gap": gap}
    level = ("heavy" if before > 0 and before >= np.percentile(ran, HEAVY_PCT)
             else "light" if before <= np.percentile(history, LIGHT_PCT) else "usual")
    return {"level": level, "gap": gap}


def _bpm(value: float) -> str:
    return f"{abs(round(value))} bpm"


def sentence(form: dict | None, heat_bpm: float | None, load: dict, streak: int = 0,
             race: bool = False) -> dict | None:
    """{tone, text} : good, neutral ou warn. form : hr_speed.assess ; heat_bpm : part de la chaleur
    (weather.explained) ; streak : sorties de suite, celle-ci comprise, à FC plus haute que prévu."""
    if not form:
        return None
    if race:
        return {"tone": "neutral", "text": "C'était une course : ta FC ne se compare pas à celle d'un "
                                           "entraînement."}
    diff, heat = form["hr_diff"], heat_bpm or 0.0
    rest = diff - heat
    if form["verdict"] == "better":
        reasons = []
        if heat <= -SAME_THRESHOLD_BPM:
            reasons.append("un temps plus frais que d'habitude")
        if load["level"] == "light":
            reasons.append("deux jours légers juste avant")
        because = f", aidé par {' et '.join(reasons)}" if reasons else ""
        return {"tone": "good", "text": f"FC plus basse de {_bpm(diff)} à cette vitesse : tu étais en forme"
                                        f"{because}."}
    if form["verdict"] == "same":
        if heat >= SAME_THRESHOLD_BPM:
            return {"tone": "good", "text": "FC habituelle malgré la chaleur, qui t'ajoute environ "
                                            f"{_bpm(heat)} d'ordinaire : plutôt bon signe."}
        return {"tone": "neutral", "text": "Rien de particulier : ta FC était celle de d'habitude à cette "
                                           "vitesse."}
    start = f"FC plus haute de {_bpm(diff)} à cette vitesse"
    if heat >= SAME_THRESHOLD_BPM and rest < SAME_THRESHOLD_BPM:
        return {"tone": "neutral", "text": f"{start} : la chaleur suffit à l'expliquer, rien d'inquiétant."}
    reasons = [f"la chaleur (environ {_bpm(heat)})"] if heat >= SAME_THRESHOLD_BPM else []
    if load["level"] == "heavy":
        reasons.append("deux jours chargés juste avant")
    elif (load["gap"] or 0) >= BREAK_DAYS:
        reasons.append(f"une reprise après {load['gap']} jours sans courir")
    if reasons:
        text = f"{start}. Explication probable : {' et '.join(reasons)}."
    else:
        text = (f"{start}, sans explication dans tes données. Un mauvais sommeil, du stress ou un peu de "
                "fatigue suffisent souvent.")
    if streak >= STREAK:
        return {"tone": "warn", "text": f"{text} C'est la {streak}e sortie de suite dans ce cas : lève le "
                                        "pied quelques jours, et consulte si tu ne te sens pas bien."}
    return {"tone": "neutral" if reasons else "warn", "text": text}


def streak_until(gaps: list[dict], activity_id: int) -> int:
    """Sorties de suite à FC nettement plus haute que prévu, jusqu'à celle-ci comprise."""
    index = next((i for i, g in enumerate(gaps) if g["id"] == activity_id), None)
    n = 0
    while index is not None and index >= 0 and gaps[index]["hr_diff"] >= SAME_THRESHOLD_BPM:
        n, index = n + 1, index - 1
    return n
