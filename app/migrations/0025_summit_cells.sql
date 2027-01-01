-- Lieux nommés d'OpenStreetMap par carré de 0,1° (summits.py), gardés pour le survol 3D.
CREATE TABLE summit_cells (
    cell TEXT PRIMARY KEY,                -- coin sud-ouest en dixièmes de degré : « 441,30 »
    version INTEGER NOT NULL,             -- summits.VERSION
    places TEXT NOT NULL,                 -- JSON : [{kind, name, lat, lon, ele}]
    fetched_at TEXT NOT NULL
);
