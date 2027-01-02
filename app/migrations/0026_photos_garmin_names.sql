-- Photos de l'archive Strava (photos.py). Les images allégées sont dans data/photos : <id>.jpg et
-- <id>-s.jpg ; elles se reconstruisent depuis l'archive.
CREATE TABLE strava_photos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    strava_id INTEGER NOT NULL,           -- activité Strava (strava_activities)
    name TEXT NOT NULL,                   -- fichier dans l'archive (media/...)
    sha1 TEXT NOT NULL,                   -- contenu d'origine : un nouvel export ne crée pas de double
    ord INTEGER NOT NULL DEFAULT 0,       -- ordre dans l'activité
    width INTEGER NOT NULL,
    height INTEGER NOT NULL,
    caption TEXT,
    taken_utc TEXT,                       -- heure de prise de vue (EXIF), si elle y est encore
    lat REAL,                             -- position (EXIF), si elle y est encore
    lon REAL,
    manual_km REAL,                       -- placée à la main sur le tracé
    created_at TEXT NOT NULL,
    UNIQUE (strava_id, sha1)
);
CREATE INDEX idx_strava_photos_name ON strava_photos (strava_id, name);

-- Archives dont les photos ont été extraites.
CREATE TABLE strava_photo_archives (
    filename TEXT NOT NULL,
    size INTEGER NOT NULL,
    mtime REAL NOT NULL,
    photos INTEGER NOT NULL,              -- photos lues
    skipped INTEGER NOT NULL,             -- vidéos et images illisibles
    error TEXT,
    done_at TEXT NOT NULL,
    PRIMARY KEY (filename, size, mtime)
);

-- Sorties renommées dans Garmin Connect avec leur nom Strava (garmin_names.py) : de quoi revenir en arrière.
CREATE TABLE garmin_renames (
    activity_id INTEGER PRIMARY KEY REFERENCES activities (id) ON DELETE CASCADE,
    old_name TEXT,
    new_name TEXT NOT NULL,
    renamed_at TEXT NOT NULL
);
