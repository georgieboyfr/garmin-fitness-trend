-- Tenue dans la durée (endurance.py) : demi-heures en mouvement des sorties longues, en JSON
-- [[mètres équivalents plat, FC moyenne, secondes], ...]. Foulée (stride.py) : cadence par pente,
-- vitesse et moitié de sortie, en JSON [[pente, vitesse, moitié, secondes, pas par minute], ...].
ALTER TABLE activity_metrics ADD COLUMN half_hours TEXT;
ALTER TABLE activity_metrics ADD COLUMN stride TEXT;

-- Fitness que le plan du lundi donnait 4 semaines plus tard, pour la comparer à celle atteinte.
CREATE TABLE coach_fitness_forecasts (
    monday TEXT PRIMARY KEY,
    target_day TEXT NOT NULL,             -- dimanche de la 4e semaine
    start_fitness REAL NOT NULL,
    predicted REAL NOT NULL,
    planned_load REAL NOT NULL,           -- charge prévue sur les 4 semaines
    replayed INTEGER NOT NULL,            -- plan rejoué après coup, avec les réglages d'aujourd'hui
    computed_at TEXT NOT NULL
);
