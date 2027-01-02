-- Photos retrouvées dans la photothèque (photo_library.py) : l'archive Strava ne garde ni heure ni position.
-- L'index de la photothèque est à part (data/photo_library.db) : il se refait.
ALTER TABLE strava_photos ADD COLUMN library_file TEXT;          -- fichier reconnu, relatif à la photothèque
ALTER TABLE strava_photos ADD COLUMN library_checked_at REAL;    -- dernière comparaison (secondes Unix)
