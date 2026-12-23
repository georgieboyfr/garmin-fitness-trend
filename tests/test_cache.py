import inspect

from fastapi.testclient import TestClient

from app import db, web
from app.cache import DataCache
from app.main import create_app


def test_cache_is_kept_until_the_database_changes(config):
    config.ensure_dirs()
    conn = db.connect(config.db_path)
    db.migrate(conn)
    cache = DataCache(config.db_path)
    calls = []

    def compute():
        calls.append(1)
        return len(calls)
    assert [cache.get(cache.version(), "k", compute) for _ in range(3)] == [1, 1, 1]
    assert cache.get(cache.version(), "autre", compute) == 2
    with conn:
        conn.execute("INSERT INTO settings (key, value) VALUES ('x', '1')")
    assert cache.get(cache.version(), "k", compute) == 3
    cache.close()
    conn.close()


def test_result_read_before_a_write_is_not_kept_after_it(config):
    config.ensure_dirs()
    conn = db.connect(config.db_path)
    db.migrate(conn)
    cache = DataCache(config.db_path)
    before = cache.version()
    with conn:
        conn.execute("INSERT INTO settings (key, value) VALUES ('x', '1')")
    cache.get(before, "k", lambda: "ancien")
    assert cache.get(cache.version(), "k", lambda: "nouveau") == "nouveau"
    cache.get(before, "k", lambda: "ancien")           # requête lente, terminée après coup
    assert cache.get(cache.version(), "k", lambda: "recalculé") == "nouveau"
    cache.close()
    conn.close()


def test_static_files_are_compressed_and_cached(config):
    with TestClient(create_app(config, start_scheduler=False)) as c:
        r = c.get("/static/app.js?v=1.4.0")
        assert r.headers["content-encoding"] == "gzip" and "max-age=31536000" in r.headers["cache-control"]
        r = c.get("/static/admin.js")
        assert r.headers["cache-control"] == "no-cache"
        again = c.get("/static/admin.js", headers={"If-None-Match": r.headers["etag"]})
        assert again.status_code == 304
        assert "cache-control" not in c.get("/static/absent.js?v=1").headers


def test_routes_never_compute_in_the_event_loop():
    """Une route asynchrone qui calcule fige toute l'application : aucune dans les pages."""
    assert not [r.path for r in web.router.routes if inspect.iscoroutinefunction(r.endpoint)]
