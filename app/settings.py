"""
Réglages modifiables depuis l'admin, stockés en JSON dans la table settings.

Chaque groupe a ses valeurs par défaut et sa validation ; seules les valeurs
différentes des défauts sont enregistrées.
"""
import json
from datetime import date

DEFAULTS = {
    "garmin_sync": {
        "enabled": True,                  # synchro automatique quotidienne
        "hour": 4,                        # heure locale de la synchro quotidienne
        "history_start": "2015-01-01",    # début du premier import complet
    },
    "elevation": {
        "step_m": 10.0,                   # pas de rééchantillonnage du profil
        "window": 3,                      # fenêtre du filtre médian (points, impair)
        "threshold_barometer": 1.0,       # seuil d'hystérésis, altitude du baromètre (m)
        "threshold_dem": 3.5,             # seuil d'hystérésis, MNT le long de la trace GPS (m)
    },
    "races": {
        "keywords": None,                 # None = liste par défaut (races.DEFAULT_KEYWORDS)
        "threshold": 5,                   # score à partir duquel une sortie est proposée
    },
    # paramètres physiologiques réglés dans l'admin ; None = valeur du .env
    "physiology": {"hr_rest": None, "hr_max": None, "lthr": None, "sex": None,
                   # changements datés : anciennes valeurs, chacune jusqu'à sa date (metrics_job.history)
                   "history": None},
    # correction des estimations, activée par Greg dans l'admin : facteur multiplié aux temps
    # estimés (0,96 = 4 % plus rapide), figé au moment de l'activation ; None = pas de correction
    "estimator": {"correction_road": None, "correction_trail": None},
    # coach : disponibilités saisies (7 jours) et habitudes confirmées, vérifiées par
    # coach.clean_profile ; None = déduites de l'historique
    "coach": {"availability": None, "habits": None, "max_sessions": None,
              # réglages du plan posés au coureur : montée du volume (% par semaine) et sorties
              # longues allongées en phase spécifique au-delà du jour le plus long
              "ramp_pct": 10, "long_extension": True,
              # périodes particulières (vacances, maladie...), vérifiées par coach.clean_profile
              "periods": None,
              # orientation sans course (coach_plan.ORIENTATIONS, None : maintien) et nuance d'une
              # préparation (coach_plan.NUANCES), vérifiées par coach.clean_profile
              "orientation": None, "nuance": None},
    # cibles d'entraînement du coach, réglées dans l'admin : plage de FC de l'endurance (karvonen :
    # 60 à 70 % de la FC de réserve ; fcmax : 65 à 75 % de la FC max) et VMA testée en km/h (None :
    # estimée sur les sorties)
    "training": {"easy_hr_method": "karvonen", "vma_kmh": None, "vma_date": None,
                 # course « récente » pour l'estimateur : au-delà, une VMA récente passe devant
                 "race_fresh_weeks": 12},
    # notification du bilan du dimanche (ntfy, adresse dans le .env) : heure, et adresse publique
    # de l'application pour le lien de la notification (facultative)
    "notifications": {"review_enabled": True, "review_hour": 19, "public_url": None},
    # ravitaillement en course : quantités par heure du coureur, saisies par lui (aucune par défaut)
    "fuel": {"carbs_g_h": None, "water_ml_h": None, "water_hot_ml_h": None},
    # sauvegarde quotidienne, après la synchro du jour (dossier : BACKUP_DIR dans le .env)
    "backup": {"enabled": True},
}

CORRECTION_LIMITS = (0.8, 1.2)

PHYSIOLOGY_LIMITS = {"hr_rest": (30, 100), "hr_max": (120, 230), "lthr": (100, 220)}


def _validate_physiology(values: dict) -> dict:
    out = {}
    for key, value in values.items():
        if value is None:
            out[key] = None                # retour à la valeur du .env
        elif key in PHYSIOLOGY_LIMITS:
            lo, hi = PHYSIOLOGY_LIMITS[key]
            if isinstance(value, bool) or not isinstance(value, int | float) or not lo <= value <= hi:
                raise ValueError(f"{key} doit être un nombre entre {lo} et {hi}")
            out[key] = float(value)
        elif key == "sex":
            if value not in ("m", "f"):
                raise ValueError("sex doit valoir m ou f")
            out[key] = value
        elif key == "history":
            try:
                for h in value:
                    date.fromisoformat(h["until"])
                    _validate_physiology({k: h[k] for k in PHYSIOLOGY_LIMITS})
            except (TypeError, KeyError):
                raise ValueError("changements datés illisibles") from None
            out[key] = value
        else:
            raise ValueError(f"réglage inconnu : {key}")
    return out


def _validate_elevation(values: dict) -> dict:
    limits = {"step_m": (5.0, 50.0), "threshold_barometer": (0.0, 20.0), "threshold_dem": (0.0, 20.0)}
    out = {}
    for key, value in values.items():
        if key == "window":
            odd_int = isinstance(value, int) and not isinstance(value, bool) and value % 2 == 1
            if not odd_int or not 1 <= value <= 21:
                raise ValueError("window doit être un entier impair entre 1 et 21")
            out[key] = value
        elif key in limits:
            lo, hi = limits[key]
            if isinstance(value, bool) or not isinstance(value, int | float) or not lo <= value <= hi:
                raise ValueError(f"{key} doit être un nombre entre {lo:g} et {hi:g}")
            out[key] = float(value)
        else:
            raise ValueError(f"réglage inconnu : {key}")
    return out


def _validate_garmin_sync(values: dict) -> dict:
    out = {}
    for key, value in values.items():
        if key == "enabled":
            if not isinstance(value, bool):
                raise ValueError("enabled doit valoir true ou false")
        elif key == "hour":
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 23:
                raise ValueError("hour doit être un entier entre 0 et 23")
        elif key == "history_start":
            try:
                d = date.fromisoformat(value)
            except (TypeError, ValueError):
                raise ValueError("history_start doit être une date AAAA-MM-JJ") from None
            if not date(2000, 1, 1) <= d <= date.today():
                raise ValueError("history_start doit être entre 2000 et aujourd'hui")
        else:
            raise ValueError(f"réglage inconnu : {key}")
        out[key] = value
    return out


def _validate_races(values: dict) -> dict:
    out = {}
    for key, value in values.items():
        if key == "keywords":
            valid = isinstance(value, list) and all(isinstance(k, str) for k in value)
            if value is not None and not valid:
                raise ValueError("keywords doit être une liste de mots-clés")
            out[key] = None if value is None else [k.strip().lower() for k in value if k.strip()]
        elif key == "threshold":
            if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 15:
                raise ValueError("threshold doit être un entier entre 1 et 15")
            out[key] = value
        else:
            raise ValueError(f"réglage inconnu : {key}")
    return out


def _validate_estimator(values: dict) -> dict:
    out = {}
    for key, value in values.items():
        if key not in DEFAULTS["estimator"]:
            raise ValueError(f"réglage inconnu : {key}")
        if value is not None:
            low, high = CORRECTION_LIMITS
            if isinstance(value, bool) or not isinstance(value, int | float) or not low <= value <= high:
                raise ValueError(f"{key} doit être un facteur entre {low} et {high}, ou null")
            value = round(float(value), 4)
        out[key] = value
    return out


def _validate_coach(values: dict) -> dict:
    out = {}
    for key, value in values.items():
        if key not in DEFAULTS["coach"]:
            raise ValueError(f"réglage inconnu : {key}")
        if key == "ramp_pct":
            if isinstance(value, bool) or not isinstance(value, int) or value not in (10, 15):
                raise ValueError("ramp_pct doit valoir 10 ou 15")
        elif key == "long_extension":
            if not isinstance(value, bool):
                raise ValueError("long_extension doit valoir true ou false")
        elif key == "max_sessions":
            invalid = isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 7
            if value is not None and invalid:
                raise ValueError("max_sessions doit être un entier de 1 à 7, ou null")
        elif key in ("orientation", "nuance"):
            if value is not None and not isinstance(value, str):
                raise ValueError(f"{key} doit être un texte, ou null")
        elif value is not None and not isinstance(value, list):
            raise ValueError(f"{key} doit être une liste, ou null")
        out[key] = value
    return out


def _validate_training(values: dict) -> dict:
    out = {}
    for key, value in values.items():
        if key == "easy_hr_method":
            if value not in ("karvonen", "fcmax"):
                raise ValueError("easy_hr_method doit valoir karvonen ou fcmax")
        elif key == "vma_kmh":
            bad = isinstance(value, bool) or not isinstance(value, int | float) or not 8 <= value <= 30
            if value is not None and bad:
                raise ValueError("vma_kmh doit être un nombre entre 8 et 30 km/h, ou null")
            value = round(float(value), 1) if value is not None else None
        elif key == "race_fresh_weeks":
            if isinstance(value, bool) or not isinstance(value, int) or not 4 <= value <= 26:
                raise ValueError("race_fresh_weeks doit être un entier de 4 à 26 semaines")
        elif key == "vma_date":
            if value is not None:
                try:
                    date.fromisoformat(value)
                except (TypeError, ValueError):
                    raise ValueError("vma_date doit être une date AAAA-MM-JJ") from None
        else:
            raise ValueError(f"réglage inconnu : {key}")
        out[key] = value
    return out


def _validate_notifications(values: dict) -> dict:
    out = {}
    for key, value in values.items():
        if key == "review_enabled":
            if not isinstance(value, bool):
                raise ValueError("review_enabled doit valoir true ou false")
        elif key == "review_hour":
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 23:
                raise ValueError("review_hour doit être un entier entre 0 et 23")
        elif key == "public_url":
            if value is not None:
                if not isinstance(value, str) or not value.strip().startswith(("http://", "https://")):
                    raise ValueError("public_url doit commencer par http:// ou https://, ou être vide")
                value = value.strip().rstrip("/") or None
        else:
            raise ValueError(f"réglage inconnu : {key}")
        out[key] = value
    return out


def _validate_backup(values: dict) -> dict:
    for key, value in values.items():
        if key != "enabled":
            raise ValueError(f"réglage inconnu : {key}")
        if not isinstance(value, bool):
            raise ValueError("enabled doit valoir true ou false")
    return dict(values)


FUEL_LIMITS = {"carbs_g_h": (1, 150), "water_ml_h": (50, 2000), "water_hot_ml_h": (50, 2000)}


def _validate_fuel(values: dict) -> dict:
    out = {}
    for key, value in values.items():
        if key not in FUEL_LIMITS:
            raise ValueError(f"réglage inconnu : {key}")
        lo, hi = FUEL_LIMITS[key]
        if value is not None and (isinstance(value, bool) or not isinstance(value, int | float)
                                  or not lo <= value <= hi):
            raise ValueError(f"Quantité par heure attendue entre {lo} et {hi}.")
        out[key] = value
    return out


VALIDATORS = {"fuel": _validate_fuel, "backup": _validate_backup, "notifications": _validate_notifications,
              "garmin_sync": _validate_garmin_sync, "coach": _validate_coach,
              "elevation": _validate_elevation,
              "races": _validate_races, "estimator": _validate_estimator,
              "physiology": _validate_physiology, "training": _validate_training}


def get(conn, group: str) -> dict:
    row = conn.execute("SELECT value FROM settings WHERE key=?", (group,)).fetchone()
    stored = json.loads(row[0]) if row else {}
    return {**DEFAULTS[group], **stored}


def update(conn, group: str, values: dict) -> dict:
    if group not in VALIDATORS:
        raise ValueError(f"groupe de réglages inconnu : {group}")
    merged = {**get(conn, group), **VALIDATORS[group](values)}
    diff = {k: v for k, v in merged.items() if DEFAULTS[group].get(k) != v}
    with conn:
        if diff:
            conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (group, json.dumps(diff)),
            )
        else:
            conn.execute("DELETE FROM settings WHERE key=?", (group,))
    return merged


# --- état interne (pas un réglage) : même table, clé préfixée ---

def get_state(conn, key: str, default=None):
    row = conn.execute("SELECT value FROM settings WHERE key=?", (f"state.{key}",)).fetchone()
    return json.loads(row[0]) if row else default


def set_state(conn, key: str, value):
    with conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (f"state.{key}", json.dumps(value)),
        )
