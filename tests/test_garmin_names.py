import pytest
from garminconnect import GarminConnectAuthenticationError

from app import db, garmin_names, strava

from .test_strava import FR_HEADER, add_garmin, row, write_zip


class Client:
    def __init__(self, fail=()):
        self.names, self.fail = {}, fail

    def set_activity_name(self, activity_id, title):
        if activity_id in self.fail:
            raise self.fail[activity_id]
        self.names[activity_id] = title


class Account:
    def __init__(self, client):
        self._client, self.errors = client, []

    def client(self):
        return self._client

    def invalidate(self):
        pass

    def record_error(self, exc):
        self.errors.append(exc)


@pytest.fixture
def conn(config):
    config.ensure_dirs()
    c = db.connect(config.db_path)
    db.migrate(c)
    text = FR_HEADER
    for k, name in enumerate(["Bastille du cowork", "Course à pied le midi", "Déjà bon",
                              "Saint-Eynard", "Néron"]):
        add_garmin(c, k + 1, f"2020-11-0{k + 1}T10:00:00Z",
                   "Déjà bon" if name == "Déjà bon" else "Grenoble Course")
        text += row(100 + k, f"{k + 1} nov. 2020, 10:00:00", name)
    write_zip(config.strava_dir / "e.zip", text)
    strava.scan_folder(config, c)
    yield c
    c.close()


def run(config, client, mode="rename", ids=None):
    r = garmin_names.Renamer(config, Account(client), sleep=lambda s: None)
    assert r.start(mode, ids, background=False)
    return r


def test_only_chosen_names_that_differ(conn):
    got = garmin_names.candidates(conn)
    assert [(r["id"], r["old"], r["new"]) for r in got] == [
        (5, "Grenoble Course", "Néron"), (4, "Grenoble Course", "Saint-Eynard"),
        (1, "Grenoble Course", "Bastille du cowork")]


def test_rename_then_restore(config, conn):
    client = Client()
    r = run(config, client, ids=[1, 5, 2])            # 2 : nom générique, jamais envoyé
    assert client.names == {1: "Bastille du cowork", 5: "Néron"}
    assert (r.state["done"], r.state["total"], r.state["error"]) == (2, 2, None)
    assert [x["id"] for x in garmin_names.candidates(conn)] == [4]
    assert len(garmin_names.renamed(conn)) == 2
    run(config, client, mode="restore")
    assert client.names == {1: "Grenoble Course", 5: "Grenoble Course"}
    assert garmin_names.renamed(conn) == [] and len(garmin_names.candidates(conn)) == 3


def test_name_changed_in_garmin_since_is_left_alone(config, conn):
    run(config, Client(), ids=[1])
    with conn:
        conn.execute("UPDATE activities SET garmin_name='Choisi à la main' WHERE id=1")
    client = Client()
    run(config, client, mode="restore")
    assert client.names == {}


def test_one_failure_does_not_stop_the_others(config, conn):
    r = run(config, Client(fail={4: RuntimeError("500")}))
    assert (r.state["done"], r.state["failed"], r.state["error"]) == (2, 1, None)
    assert [x["id"] for x in garmin_names.candidates(conn)] == [4]


def test_expired_session_stops_everything(config, conn):
    client = Client(fail={5: GarminConnectAuthenticationError("401")})
    r = run(config, client)
    assert client.names == {} and r.state["done"] == 0 and "401" in r.state["error"] and not r.running
