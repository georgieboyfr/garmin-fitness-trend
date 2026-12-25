-- Météo de chaque sortie en extérieur (weather.py), moyennée sur sa durée. Températures vides :
-- service interrogé, mais sans donnée pour ce lieu et ce jour (pas redemandé).
CREATE TABLE activity_weather (
    activity_id INTEGER PRIMARY KEY REFERENCES activities (id) ON DELETE CASCADE,
    version INTEGER NOT NULL,             -- weather.VERSION
    source TEXT NOT NULL,                 -- archive ou forecast (sorties de moins d'une semaine)
    temp_c REAL,
    temp_max_c REAL,
    humidity_pct REAL,
    wind_kmh REAL,
    fetched_at TEXT NOT NULL
);
