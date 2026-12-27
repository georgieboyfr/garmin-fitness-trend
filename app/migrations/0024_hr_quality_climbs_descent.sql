-- FC écartée d'une sortie (hr_clean.py) et découplage sur l'allure ajustée à la pente.
ALTER TABLE activity_metrics ADD COLUMN hr_spike_s INTEGER;
ALTER TABLE activity_metrics ADD COLUMN hr_lock_s INTEGER;
ALTER TABLE activity_metrics ADD COLUMN hr_unreliable INTEGER;
ALTER TABLE activity_metrics ADD COLUMN decoupling_gap_pct REAL;
-- Sorties dont le coureur garde la FC d'origine, sans rien écarter.
CREATE TABLE hr_kept (
    activity_id INTEGER PRIMARY KEY REFERENCES activities (id) ON DELETE CASCADE,
    decided_at TEXT NOT NULL
);
-- Montées de chaque sortie (climb_routes.py) : points lat, lon, temps, altitude, FC (float64).
CREATE TABLE activity_climbs (
    activity_id INTEGER NOT NULL REFERENCES activities (id) ON DELETE CASCADE,
    start_s REAL NOT NULL,
    points BLOB NOT NULL,
    PRIMARY KEY (activity_id, start_s)
);
-- Montées récurrentes et leurs passages : reconstruits après chaque synchro.
CREATE TABLE climbs (
    id TEXT PRIMARY KEY,                  -- sortie et départ de la montée de référence
    gain_m REAL NOT NULL,
    distance_m REAL NOT NULL,
    lat0 REAL NOT NULL, lon0 REAL NOT NULL, lat1 REAL NOT NULL, lon1 REAL NOT NULL
);
CREATE TABLE climb_passes (
    climb_id TEXT NOT NULL REFERENCES climbs (id) ON DELETE CASCADE,
    activity_id INTEGER NOT NULL REFERENCES activities (id) ON DELETE CASCADE,
    start_s REAL NOT NULL,
    duration_s REAL NOT NULL,
    avg_hr REAL,
    PRIMARY KEY (climb_id, activity_id, start_s)
);
-- Noms donnés par le coureur, retrouvés par le bas et le haut de la montée.
CREATE TABLE climb_names (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    lat0 REAL NOT NULL, lon0 REAL NOT NULL, lat1 REAL NOT NULL, lon1 REAL NOT NULL
);
