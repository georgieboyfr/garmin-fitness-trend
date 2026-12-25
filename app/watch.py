"""
Séances du coach envoyées sur la montre (phase 5) : conversion d'une séance en entraînement
Garmin Connect, puis envoi dans le calendrier, séance par séance, à la demande du coureur.

- Étapes et durées seulement : aucune alerte d'allure ni de FC (choix de Greg). La cible reste
  écrite dans la note de l'étape.
- La conversion lit le texte des étapes (« 6 × 600 m », « récupération 2 min »), déjà présent dans
  les semaines du plan ; la durée totale de chaque étape sert de contrôle. Une étape illisible
  devient un seul bloc de sa durée, avec son texte en note : jamais de séance perdue ni inventée.
- Une séance renvoyée remplace la précédente (même entraînement, même jour). Seuls les
  entraînements créés ici (table watch_workouts) sont modifiés ou supprimés.
- Rien de Strava : libellé, étapes et cibles viennent du coach.
"""
import hashlib
import json
import re
import threading
from datetime import UTC, date, datetime

NAME_MAX = 80
NOTE_MAX = 200                  # caractères par note d'étape
DESCRIPTION_MAX = 500
TOLERANCE_MIN = 0.35            # écart accepté entre la durée lue dans le texte et celle de l'étape

_KIND = {"warmup": (1, "warmup"), "cooldown": (2, "cooldown"), "work": (3, "interval"),
         "steady": (3, "interval"), "recovery": (4, "recovery")}
_END = {"lap": (1, "lap.button"), "time": (2, "time"), "distance": (3, "distance")}
_RUNNING = {"sportTypeId": 1, "sportTypeKey": "running", "displayOrder": 1}
_NO_TARGET = {"workoutTargetTypeId": 1, "workoutTargetTypeKey": "no.target", "displayOrder": 1}

_send_lock = threading.Lock()   # deux clics rapprochés ne créent pas deux entraînements


# ---------- conversion (fonctions pures) ----------

def _number(text: str) -> float:
    return float(text.replace(",", "."))


def _duration_min(text: str) -> float | None:
    """Première durée d'un texte : « 1 min 30 », « 2 min », « 45 s »."""
    m = re.search(r"(\d+) min(?: (\d{2})\b)?|(\d+) s\b", text)
    if not m:
        return None
    if m.group(3):
        return int(m.group(3)) / 60
    return int(m.group(1)) + int(m.group(2) or 0) / 60


def _step(kind: str, end: str, value: float | None, note: str = "") -> dict:
    return {"kind": kind, "end": end, "value": value, "note": note}


def _time(kind: str, minutes: float, note: str = "") -> dict:
    return _step(kind, "time", round(minutes * 60), note)


def _note(st: dict) -> str:
    text = st["text"][:1].upper() + st["text"][1:]
    return f"{text}. {st['target']}" if st.get("target") else text


def _repeat(times: int, steps: list[dict], skip_last: bool) -> dict:
    return {"times": times, "steps": steps, "skip_last": skip_last}


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= TOLERANCE_MIN


def _effort(st: dict) -> tuple[int, dict, float | None] | None:
    """Effort répété « N × ... » : (répétitions, étape, durée d'une répétition ; None en distance)."""
    m = re.search(r"(\d+) × (.+)", st["text"])
    if not m:
        return None
    times, rest = int(m.group(1)), m.group(2)
    if (d := re.match(r"([\d,]+) (km|m)\b", rest)):
        meters = _number(d.group(1)) * (1000 if d.group(2) == "km" else 1)
        return times, _step("work", "distance", round(meters), _note(st)), None
    if re.match(r"\d+ (min|s)\b", rest) and (minutes := _duration_min(rest)):
        return times, _time("work", minutes, _note(st)), minutes
    return None


def _repeated(st: dict, rec: dict | None) -> tuple[list[dict], bool] | None:
    """Effort répété et sa récupération : (étapes de la montre, récupération consommée)."""
    found = _effort(st)
    if not found:
        return None
    times, effort, minutes = found
    # récupération écrite dans l'effort lui-même : « 12 × 30 s vite / 30 s au trot », « 3 × 20 s...,
    # 1 min au trot entre »
    inner = re.search(r"/ (\d+ (?:s|min)) au trot|, (\d+ (?:s|min)) au trot entre", st["text"])
    if inner and minutes:
        rest = _duration_min(inner.group(1) or inner.group(2))
        skip = bool(inner.group(2))
        total = times * minutes + (times - skip) * rest
        if _close(total, st["minutes"]) or (skip and _close(total, st["minutes"] + rest)):
            return [_repeat(times, [effort, _time("recovery", rest, "Au trot")], skip)], False
        return None
    if minutes and not _close(times * minutes, st["minutes"]):
        return None
    if times == 1:
        return [effort], False
    if rec is None or rec["kind"] != "recovery":
        return [_repeat(times, [effort], False)], False
    rest = _duration_min(rec["text"])
    if not rest:
        return None
    for count in (times - 1, times):
        if _close(count * rest, rec["minutes"]):
            return [_repeat(times, [effort, _time("recovery", rest, _note(rec))], count < times)], True
    return None


def _pyramid(st: dict, rec: dict | None) -> tuple[list[dict], bool] | None:
    """« pyramide 1-2-3-2-1 min » : chaque effort, puis la moitié de sa durée au trot."""
    m = re.match(r"pyramide ([\d-]+) min", st["text"])
    if not m or rec is None:
        return None
    blocks = [int(x) for x in m.group(1).split("-")]
    if not (_close(sum(blocks), st["minutes"]) and _close(sum(b / 2 for b in blocks[:-1]), rec["minutes"])):
        return None
    out = []
    for i, b in enumerate(blocks):
        out.append(_time("work", b, _note(st)))
        if i < len(blocks) - 1:
            out.append(_time("recovery", b / 2, "Au trot"))
    return out, True


def _single(st: dict) -> dict:
    """Étape d'un seul tenant : sa distance si le texte la donne, le bouton Lap pour une montée à la
    durée inconnue, sinon sa durée."""
    if st["kind"] == "work":
        if (m := re.match(r"([\d,]+) km à fond", st["text"])):
            return _step("work", "distance", round(_number(m.group(1)) * 1000), _note(st))
        if st["text"].startswith("une montée connue"):
            return _step("work", "lap", None, _note(st))
    return _time(st["kind"], st["minutes"], _note(st))


def watch_steps(session: dict) -> list[dict]:
    """Étapes de la montre d'une séance du coach : étapes simples et groupes répétés."""
    steps, out, i = session.get("steps") or [], [], 0
    while i < len(steps):
        st = steps[i]
        following = steps[i + 1] if i + 1 < len(steps) else None
        if not st.get("minutes"):
            # consigne sans durée (« dans 3 ou 4 descentes... ») : ajoutée à la note de l'étape d'avant
            if out and "note" in out[-1]:
                out[-1]["note"] = f"{_note(st)} — {out[-1]['note']}"
            i += 1
            continue
        found = None
        if st["kind"] == "work":
            found = _pyramid(st, following) or _repeated(st, following)
        if found:
            out += found[0]
            i += 2 if found[1] else 1
        else:
            out.append(_single(st))
            i += 1
    return out


def sendable(session: dict) -> bool:
    """Séance que l'on peut envoyer : prévue avec des étapes, pas une course."""
    return session.get("type") != "course" and bool(session.get("steps")) and bool(session.get("minutes"))


def _executable(st: dict, order: int) -> dict:
    type_id, key = _KIND[st["kind"]]
    end_id, end_key = _END[st["end"]]
    out = {"type": "ExecutableStepDTO", "stepOrder": order,
           "stepType": {"stepTypeId": type_id, "stepTypeKey": key, "displayOrder": type_id},
           "endCondition": {"conditionTypeId": end_id, "conditionTypeKey": end_key, "displayOrder": end_id,
                            "displayable": True},
           "targetType": dict(_NO_TARGET)}
    if st["value"] is not None:
        out["endConditionValue"] = float(st["value"])
    if st["note"]:
        out["description"] = st["note"][:NOTE_MAX]
    return out


def workout(session: dict) -> dict:
    """Entraînement Garmin Connect (JSON) d'une séance du coach, sans aucune cible."""
    return workout_payload(f"{session['label']} · {session['minutes']} min", watch_steps(session),
                           session["minutes"] * 60, session.get("description"))


def workout_payload(name: str, watch: list[dict], seconds: float, description: str | None = None) -> dict:
    """JSON Garmin d'une suite d'étapes de la montre (watch_steps, race_plan)."""
    order, steps = 0, []
    for st in watch:
        order += 1
        if "times" not in st:
            steps.append(_executable(st, order))
            continue
        group = {"type": "RepeatGroupDTO", "stepOrder": order,
                 "stepType": {"stepTypeId": 6, "stepTypeKey": "repeat", "displayOrder": 6},
                 "numberOfIterations": st["times"], "smartRepeat": False, "skipLastRestStep": st["skip_last"],
                 "endCondition": {"conditionTypeId": 7, "conditionTypeKey": "iterations", "displayOrder": 7,
                                  "displayable": False},
                 "endConditionValue": float(st["times"]), "workoutSteps": []}
        for inner in st["steps"]:
            order += 1
            group["workoutSteps"].append(_executable(inner, order))
        steps.append(group)
    out = {"workoutName": name[:NAME_MAX], "sportType": dict(_RUNNING),
           "estimatedDurationInSecs": round(seconds),
           "workoutSegments": [{"segmentOrder": 1, "sportType": dict(_RUNNING), "workoutSteps": steps}]}
    if description:
        out["description"] = description[:DESCRIPTION_MAX]
    return out


def fingerprint(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


# ---------- séances envoyées ----------

def sent(conn) -> dict[str, dict]:
    return {r["day"]: dict(r) for r in conn.execute("SELECT * FROM watch_workouts")}


def annotate(week: dict | None, rows: dict[str, dict]) -> dict | None:
    """Ajoute à chaque séance à venir de la semaine son état sur la montre : à envoyer, envoyée ou
    changée depuis l'envoi. Une séance par jour (comme le choix entre deux propositions), celle du plan
    avant une optionnelle."""
    if not week:
        return week
    seen = set()
    for s in sorted(week["sessions"], key=lambda s: bool(s.get("optional"))):
        if s["status"] not in ("à venir", "aujourd'hui") or s["date"] in seen or not sendable(s):
            continue
        seen.add(s["date"])
        row = rows.get(s["date"])
        if not row:
            state = "new"
        elif not row["schedule_id"] or row["fingerprint"] != fingerprint(workout(s)):
            state = "changed"
        else:
            state = "sent"
        s["watch"] = {"state": state, "label": row["label"] if row else None}
    return week


def _not_found(exc) -> bool:
    return exc.__class__.__name__ == "GarminConnectNotFoundError"


def _delete(call, *args):
    """Suppression dans Garmin ; déjà supprimé là-bas : rien à faire."""
    try:
        call(*args)
    except Exception as e:
        if not _not_found(e):
            raise


def send(conn, client, day: date, session: dict, payload: dict | None = None) -> dict:
    """Envoie une séance dans le calendrier Garmin, ou remplace celle déjà envoyée ce jour-là. Chaque
    étape réussie est enregistrée aussitôt : un échec au milieu ne laisse pas de doublon. payload :
    entraînement déjà prêt (plan de course), sinon celui de la séance."""
    payload, iso = payload or workout(session), day.isoformat()
    with _send_lock:
        row = conn.execute("SELECT * FROM watch_workouts WHERE day=?", (iso,)).fetchone()
        workout_id, schedule_id = (row["workout_id"], row["schedule_id"]) if row else (None, None)
        if workout_id:
            try:
                client.update_workout(workout_id, payload)
            except Exception as e:
                if not _not_found(e):
                    raise
                workout_id = schedule_id = None        # supprimé dans Garmin Connect : on le recrée
        if not workout_id:
            created = client.upload_workout(payload)
            workout_id = str(created["workoutId"])
        _save(conn, iso, session["label"], workout_id, schedule_id, payload)
        if not schedule_id:
            placed = client.schedule_workout(workout_id, iso) or {}
            schedule_id = str(placed.get("workoutScheduleId") or placed.get("id") or "placée")
            _save(conn, iso, session["label"], workout_id, schedule_id, payload)
    return {"workout_id": workout_id, "schedule_id": schedule_id}


def _save(conn, iso: str, label: str, workout_id: str, schedule_id: str | None, payload: dict):
    with conn:
        conn.execute("INSERT OR REPLACE INTO watch_workouts (day, label, workout_id, schedule_id,"
                     " fingerprint, sent_at) VALUES (?, ?, ?, ?, ?, ?)",
                     (iso, label, workout_id, schedule_id, fingerprint(payload),
                      datetime.now(UTC).replace(microsecond=0).isoformat()))


def remove(conn, client, day: date) -> bool:
    """Retire de Garmin la séance envoyée ce jour-là ; False si aucune ne l'a été."""
    iso = day.isoformat()
    with _send_lock:
        row = conn.execute("SELECT * FROM watch_workouts WHERE day=?", (iso,)).fetchone()
        if not row:
            return False
        if (row["schedule_id"] or "").isdigit():
            _delete(client.unschedule_workout, row["schedule_id"])
        _delete(client.delete_workout, row["workout_id"])
        with conn:
            conn.execute("DELETE FROM watch_workouts WHERE day=?", (iso,))
    return True
