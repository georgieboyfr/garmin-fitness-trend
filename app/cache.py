"""
Résultats longs à calculer, gardés en mémoire tant que la base n'a pas changé.

SQLite dit si une autre connexion a écrit depuis la dernière lecture (PRAGMA data_version, à lire
toujours sur la même connexion) : la moindre écriture (synchro, décision, réglage) vide la mémoire.
Rien à invalider à la main, et jamais de résultat périmé.
"""
import threading

from . import db


class DataCache:
    MAX_ENTRIES = 32

    def __init__(self, db_path):
        self._conn = db.connect(db_path)
        self._lock = threading.Lock()
        self._version = None
        self._values = {}

    def version(self) -> int:
        """État actuel de la base : à lire AVANT les données dont dépend le calcul, pour qu'une
        écriture pendant la lecture ne laisse pas un ancien résultat sous le nouvel état."""
        with self._lock:
            return self._conn.execute("PRAGMA data_version").fetchone()[0]

    def get(self, version: int, key, compute):
        """Résultat gardé pour cet état de la base et cette clé, sinon calculé (hors du verrou)."""
        with self._lock:
            if self._version == version and key in self._values:
                return self._values[key]
        value = compute()
        with self._lock:
            if self._version is None or version > self._version or len(self._values) >= self.MAX_ENTRIES:
                self._version, self._values = version, {}
            if self._version == version:
                self._values[key] = value
        return value

    def close(self):
        with self._lock:
            self._conn.close()
