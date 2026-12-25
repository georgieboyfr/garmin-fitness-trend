-- Séances du coach envoyées dans le calendrier Garmin (phase 5) : seules celles-ci sont remplacées
-- ou retirées par l'application, jamais les autres entraînements du compte.
CREATE TABLE watch_workouts (
    day TEXT PRIMARY KEY,               -- date de la séance (AAAA-MM-JJ)
    label TEXT NOT NULL,                -- séance envoyée
    workout_id TEXT NOT NULL,           -- entraînement créé dans Garmin Connect
    schedule_id TEXT,                   -- sa place dans le calendrier ; vide : pas (encore) placée
    fingerprint TEXT NOT NULL,          -- empreinte du contenu envoyé : séance changée depuis ou non
    sent_at TEXT NOT NULL
);
