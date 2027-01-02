import dataclasses
import json

import pytest
from fastapi.testclient import TestClient

from app import coach, db
from app.auth import hash_password
from app.main import create_app

PASSWORD = "mot-de-passe-admin"


class NoDem:
    """MNT injoignable : les GPX gardent leur propre altitude."""

    def elevations(self, lats, lons):
        from app.dem import DemUnavailable
        raise DemUnavailable("hors ligne")
NOW = "2026-03-01T08:00:00Z"


@pytest.fixture(scope="module")
def admin_hash():
    return hash_password(PASSWORD)


@pytest.fixture
def client(config, admin_hash):
    cfg = dataclasses.replace(config, admin_user="greg", admin_password_hash=admin_hash)
    with TestClient(create_app(cfg, start_scheduler=False, dem_factory=NoDem)) as c:
        yield c


def login(client):
    assert client.post("/admin/api/login", json={"username": "greg", "password": PASSWORD}).status_code == 200


def test_pages_require_login(client):
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/admin?next=/"


def test_session_cookie_covers_whole_site(client):
    r = client.post("/admin/api/login", json={"username": "greg", "password": PASSWORD})
    assert "Path=/;" in r.headers["set-cookie"] or r.headers["set-cookie"].endswith("Path=/")


def test_home_empty_database(client):
    login(client)
    r = client.get("/")
    assert r.status_code == 200
    assert "à ce jour" in r.text and "Distance cumulée" in r.text


def test_home_with_activities(client, config):
    conn = db.connect(config.db_path)
    with conn:
        conn.execute(
            "INSERT INTO activities (id, start_time_utc, start_time_local, activity_type, garmin_name,"
            " distance_m, duration_s, fit_status, first_seen_at, updated_at)"
            " VALUES (1, ?, '2026-03-01T09:00:00', 'trail_running', 'Bastille', 12000, 4000, 'stored', ?, ?)",
            (NOW, NOW, NOW))
        conn.execute(
            "INSERT INTO activities (id, start_time_utc, start_time_local, activity_type, garmin_name,"
            " distance_m, duration_s, fit_status, first_seen_at, updated_at)"
            " VALUES (2, ?, '2026-03-02T09:00:00', 'lap_swimming', 'Piscine', 1500, 2000, 'stored', ?, ?)",
            (NOW, NOW, NOW))
    conn.close()
    login(client)
    r = client.get("/")
    assert "Bastille" in r.text           # dernière sortie de course
    assert "Piscine" not in r.text        # la natation ne compte pas


def test_volume_page(client, config):
    login(client)
    for terrain in ("all", "road", "trail", "nimporte"):
        r = client.get(f"/volume?terrain={terrain}")
        assert r.status_code == 200 and "Volume et régularité" in r.text
    assert client.get("/volume", follow_redirects=False).status_code == 200


def test_sorties_page(client, config):
    conn = db.connect(config.db_path)
    with conn:
        for i in range(30):
            conn.execute(
                "INSERT INTO activities (id, start_time_utc, start_time_local, activity_type, garmin_name,"
                " distance_m, duration_s, fit_status, first_seen_at, updated_at)"
                " VALUES (?, ?, ?, 'running', ?, 10000, 3000, 'stored', ?, ?)",
                (100 + i, NOW, f"2026-02-{1 + i % 28:02d}T09:00:00", f"Course {i}", NOW, NOW))
    conn.close()
    login(client)
    r = client.get("/sorties")
    assert r.status_code == 200 and "30 sortie(s)" in r.text and "<strong>1–30</strong> sur 30" in r.text
    # nombre par page choisi, puis mémorisé dans un cookie
    r = client.get("/sorties?per_page=25")
    assert "page 1 / 2" in r.text and r.cookies.get("per_page") == "25"
    r = client.get("/sorties?page=2&sort=distance&order=asc&year=2026&terrain=all&q=course")
    assert r.status_code == 200 and "page 2 / 2" in r.text and "<strong>26–30</strong> sur 30" in r.text
    r = client.get("/sorties?per_page=7")                              # taille inconnue : dernier choix gardé
    assert "page 1 / 2" in r.text
    r = client.get("/sorties?dmin=5&dmax=12,5&gmin=abc&gmax=-3")
    assert "30 sortie(s)" in r.text and 'name="dmax" value="12.5"' in r.text
    assert 'name="gmin" value=""' in r.text and 'name="gmax" value=""' in r.text
    assert "0 sortie(s)" in client.get("/sorties?dmin=11").text
    r = client.get("/sorties?q=introuvable&year=1999&sort=pirate&order=x")
    assert "Aucune sortie" in r.text


def test_performance_page(client):
    login(client)
    for q in ("", "?terrain=trail", "?terrain=road&year=2026", "?terrain=x&year=abc"):
        r = client.get("/performance" + q)
        assert r.status_code == 200 and "Courbe allure-durée" in r.text


def test_forme_page(client):
    login(client)
    r = client.get("/forme")
    assert r.status_code == 200 and "Efficiency Factor" in r.text


def test_activity_page(client, config):
    conn = db.connect(config.db_path)
    with conn:
        conn.execute(
            "INSERT INTO activities (id, start_time_utc, start_time_local, activity_type, garmin_name,"
            " distance_m, duration_s, fit_status, first_seen_at, updated_at)"
            " VALUES (55, ?, '2026-03-01T09:00:00', 'running', 'Bastille', 8000, 3000, 'stored', ?, ?)",
            (NOW, NOW, NOW))
    conn.close()
    login(client)
    r = client.get("/sorties/55")
    assert r.status_code == 200 and "Bastille" in r.text and "Par kilomètre" not in r.text   # pas de série
    assert client.get("/sorties/999").status_code == 404
    assert client.get("/sorties/55", cookies={}).status_code == 200


def test_courses_page_and_race_toggle(client, config):
    conn = db.connect(config.db_path)
    with conn:
        conn.execute(
            "INSERT INTO activities (id, start_time_utc, start_time_local, activity_type, garmin_name,"
            " distance_m, duration_s, fit_status, first_seen_at, updated_at)"
            " VALUES (77, ?, '2026-03-01T09:00:00', 'running', 'Semi de Grenoble', 21100, 6000, 'stored',"
            " ?, ?)",
            (NOW, NOW, NOW))
    conn.close()
    login(client)
    assert "Aucune course confirmée" in client.get("/courses").text
    ui = {"X-Requested-With": "admin-ui"}
    assert client.post("/admin/api/races/77", headers=ui, json={"status": "confirmed"}).status_code == 200
    r = client.get("/courses")
    assert r.status_code == 200 and "Semi de Grenoble" in r.text
    assert "badge-race" in client.get("/sorties/77").text
    st = client.get("/admin/api/races").json()
    assert [x["id"] for x in st["confirmed"]] == [77]
    client.post("/admin/api/races/77", headers=ui, json={"status": "rejected"})
    st = client.get("/admin/api/races").json()
    assert [x["id"] for x in st["rejected"]] == [77] and st["confirmed"] == []
    client.post("/admin/api/races/77", headers=ui, json={"status": "confirmed"})       # on revient dessus
    assert client.post("/admin/api/races/settings", headers=ui, json={"threshold": 99}).status_code == 400
    st = client.post("/admin/api/races/settings", headers=ui,
                     json={"keywords": ["Trail Du"], "threshold": 4}).json()
    assert st["settings"]["keywords"] == ["trail du"] and st["settings"]["custom_keywords"]


def test_estimateur_page(client):
    login(client)
    for q in ("", "?distance=10", "?distance=12,5&gain=150", "?distance=abc"):
        r = client.get("/estimateur" + q)
        assert r.status_code == 200 and "Forme actuelle" in r.text
    assert "Aucune course trail confirmée" in r.text
    assert 'href="/estimateur"' in client.get("/").text


def test_estimateur_periods_are_remembered(client):
    login(client)
    r = client.get("/estimateur?weeks=6&months=24")
    assert r.status_code == 200 and r.cookies.get("estimateur") == "6-24"
    assert '<option value="6" selected>6 semaines' in r.text
    r = client.get("/estimateur")
    assert '<option value="24" selected>2 ans' in r.text
    r = client.get("/estimateur?weeks=5&months=7")                     # valeurs refusées : dernier choix
    assert '<option value="6" selected>6 semaines' in r.text


def test_estimateur_gpx_upload(client, config):
    pts = "".join(f'<trkpt lat="{45 + i * 20 / 111195}" lon="5"><ele>{i * 2}</ele></trkpt>'
                  for i in range(200))
    data = f'<gpx><trk><trkseg>{pts}</trkseg></trk></gpx>'.encode()
    assert client.post("/estimateur/gpx", content=data).status_code == 401
    login(client)
    assert client.post("/estimateur/gpx", content=b"pas un gpx").status_code == 400
    r = client.post("/estimateur/gpx", content=data, headers={"X-Filename": "Trail%20du%20Vercors.gpx"})
    assert r.status_code == 200
    gpx_id = r.json()["id"]
    assert (config.gpx_dir / f"{gpx_id}.gpx").read_bytes() == data
    page = client.get(f"/estimateur?gpx={gpx_id}")
    assert page.status_code == 200 and "Trail du Vercors" in page.text
    assert "modèle allure-pente" in page.text                     # base vide : message d'erreur affiché
    assert client.get("/estimateur?gpx=../../etc").status_code == 200


def test_estimateur_aid_stations(client, config):
    pts = "".join(f'<trkpt lat="{45 + i * 20 / 111195}" lon="5"><ele>{i * 2}</ele></trkpt>'
                  for i in range(200))
    wpt = f'<wpt lat="{45 + 2000 / 111195}" lon="5"><name>Ravito du col</name></wpt>'
    login(client)
    data = f"<gpx>{wpt}<trk><trkseg>{pts}</trkseg></trk></gpx>".encode()
    gpx_id = client.post("/estimateur/gpx", content=data).json()["id"]
    gpx_page = client.get(f"/estimateur?gpx={gpx_id}")
    assert gpx_page.status_code == 200
    assert gpx_page.text.count("Ravito du col") == 1             # proposé d'après le waypoint (éditeur)
    url = f"/estimateur/gpx/{gpx_id}/ravitos"
    assert client.post(url, json=[{"km": -2}]).status_code == 400
    assert client.post(url, content=b"{pas du json").status_code == 400
    assert client.post("/estimateur/gpx/0123456789abcdef/ravitos", json=[]).status_code == 404
    r = client.post(url, json=[{"km": 3.2, "name": "Buvette", "stop_min": 4}])
    assert r.status_code == 200
    assert r.json()["aid_stations"] == [{"km": 3.2, "name": "Buvette", "stop_min": 4.0}]
    meta = json.loads((config.gpx_dir / f"{gpx_id}.json").read_text(encoding="utf-8"))
    assert meta["aid_stations"][0]["name"] == "Buvette" and meta["name"] == "Parcours"
    text = client.get(f"/estimateur?gpx={gpx_id}").text
    assert "Buvette" in text and "Ravito du col" not in text
    assert client.post(url, json=[]).status_code == 200            # tout retirer : plus de proposition
    assert "Ravito du col" not in client.get(f"/estimateur?gpx={gpx_id}").text
    client.cookies.clear()
    assert client.post(url, json=[]).status_code == 401


def test_tracked_races_pages(client):
    body = {"name": "Semi de Grenoble", "distance_km": "21,1", "gain_m": "", "race_date": "2027-03-14",
            "target_s": 5400}
    assert client.post("/estimateur/courses", json=body).status_code == 401
    login(client)
    assert client.post("/estimateur/courses", json={"name": ""}).status_code == 400
    r = client.post("/estimateur/courses", json=body)
    assert r.status_code == 200
    race_id = r.json()["id"]
    page = client.get(f"/estimateur/courses/{race_id}")
    assert page.status_code == 200 and "Semi de Grenoble" in page.text
    assert "Pas encore de prédiction" in page.text                     # base vide : aucun effort route
    assert "Semi de Grenoble" in client.get("/estimateur").text
    r = client.post(f"/estimateur/courses/{race_id}", json={**body, "name": "Semi"})
    assert r.status_code == 200 and "Semi" in client.get(f"/estimateur/courses/{race_id}").text
    assert client.post("/estimateur/courses/999", json=body).status_code == 404
    assert client.get("/estimateur/courses/999").status_code == 404
    assert client.post(f"/estimateur/courses/{race_id}/supprimer").status_code == 200
    assert client.get(f"/estimateur/courses/{race_id}").status_code == 404


def test_tracked_race_manual_link_and_calibration_admin(client, config):
    login(client)
    race_id = client.post("/estimateur/courses", json={"name": "Semi", "distance_km": 21.1,
                                                       "race_date": "2026-02-28"}).json()["id"]
    conn = db.connect(config.db_path)
    with conn:
        conn.execute(
            "INSERT INTO activities (id, start_time_utc, start_time_local, activity_type, garmin_name,"
            " distance_m, duration_s, fit_status, first_seen_at, updated_at)"
            " VALUES (88, ?, '2026-03-01T09:00:00', 'running', 'Semi de Paris', 30000, 9000, 'stored', ?, ?)",
            (NOW, NOW, NOW))
    conn.close()
    page = client.get(f"/estimateur/courses/{race_id}").text            # 30 km : pas reliée d'office
    assert "Semi de Paris" in page and "Temps réel" not in page
    url = f"/estimateur/courses/{race_id}/sortie"
    assert client.post(url, json={"activity_id": 999}).status_code == 400
    assert client.post(url, json={"activity_id": "abc"}).status_code == 400
    assert client.post(url, json={"activity_id": 88}).status_code == 200
    page = client.get(f"/estimateur/courses/{race_id}").text
    assert "Temps réel" in page and "Comparer l'estimé et le réel" in page
    assert client.post(url, json={"activity_id": None}).status_code == 200
    ui = {"X-Requested-With": "admin-ui"}
    st = client.get("/admin/api/estimator").json()
    assert st["applied"] == {"correction_road": None, "correction_trail": None}
    assert st["proposed"]["road"]["factor"] is None
    assert client.post("/admin/api/estimator", headers=ui, json={"correction_road": 3}).status_code == 400
    st = client.post("/admin/api/estimator", headers=ui, json={"correction_road": 0.97}).json()
    assert st["applied"]["correction_road"] == 0.97
    assert "Correction en vigueur" in client.get("/estimateur").text


def test_estimate_vs_actual_endpoint(client, config):
    conn = db.connect(config.db_path)
    with conn:
        conn.execute(
            "INSERT INTO activities (id, start_time_utc, start_time_local, activity_type, garmin_name,"
            " distance_m, duration_s, fit_status, first_seen_at, updated_at)"
            " VALUES (66, ?, '2026-03-01T09:00:00', 'running', 'Trail', 10000, 4000, 'stored', ?, ?)",
            (NOW, NOW, NOW))
    conn.close()
    assert client.get("/sorties/66/estime-reel").status_code == 401
    login(client)
    r = client.get("/sorties/66/estime-reel")
    assert r.status_code == 400 and "trace" in r.json()["error"]



def test_coach_this_week_page(client, config):
    from datetime import date, timedelta

    from app import coach
    conn = db.connect(config.db_path)
    with conn:
        day = (date.today() + timedelta(weeks=12)).isoformat()
        coach.create(conn, {"name": "Semi du lac", "race_date": day,
                            "priority": "A", "gpx_id": None, "distance_m": 21100.0, "gain_m": 0.0,
                            "target_s": 6300.0})
    conn.close()
    login(client)
    r = client.get("/coach")                       # vue par défaut avec une course A
    assert r.status_code == 200
    assert "Cette semaine" in r.text and "Séances faites" in r.text
    assert "dans 12 semaines" not in r.text                 # course lointaine : pas dans la semaine
    assert "La semaine prochaine" in r.text
    r = client.get("/coach?vue=plan")
    assert r.status_code == 200 and "Ton plan" in r.text


def test_coach_review_answers_and_notification_settings(client, config):
    ui = {"X-Requested-With": "admin-ui"}
    assert client.post("/coach/bilan/2026-11-02", json={"feeling": "fatigué"}).status_code == 401
    login(client)
    assert client.post("/coach/bilan/2026-11-03", json={"feeling": "fatigué"}).status_code == 400  # un mardi
    assert client.post("/coach/bilan/2026-11-02", json={"feeling": "épuisé"}).status_code == 400
    r = client.post("/coach/bilan/2026-11-02", json={"next_week": "chargée", "feeling": "fatigué"})
    assert r.status_code == 200
    from app import coach_review
    conn = db.connect(config.db_path)
    row = coach_review.all_reviews(conn)["2026-11-02"]
    conn.close()
    assert row["next_week"] == "chargée" and row["feeling"] == "fatigué"

    st = client.get("/admin/api/notifications").json()
    assert st == {"settings": {"review_enabled": True, "review_hour": 19, "public_url": None},
                  "configured": False}
    st = client.post("/admin/api/notifications", headers=ui,
                     json={"review_hour": 20, "public_url": "https://trend.example/"}).json()
    assert st["settings"]["review_hour"] == 20 and st["settings"]["public_url"] == "https://trend.example"
    r = client.post("/admin/api/notifications", headers=ui, json={"public_url": "ftp://x"})
    assert r.status_code == 400
    r = client.post("/admin/api/notifications/test", headers=ui, json={})
    assert r.status_code == 400 and "NTFY_URL" in r.json()["detail"]


def test_coach_page_shows_the_sunday_review(client, config, monkeypatch):
    from datetime import date

    from app import coach, settings, web
    monkeypatch.setattr(web, "_today", lambda request: date(2026, 11, 8))           # un dimanche
    conn = db.connect(config.db_path)
    with conn:
        race_id = coach.create(conn, {"name": "Semi du lac", "race_date": "2027-02-14", "priority": "A",
                                      "gpx_id": None, "distance_m": 21100.0, "gain_m": 0.0,
                                      "target_s": 6300.0})
        conn.execute("UPDATE coach_races SET created_at='2026-11-02T08:00:00' WHERE id=?", (race_id,))
        coach.create(conn, {"name": "Trail du dimanche", "race_date": "2026-11-08", "priority": "B",
                            "gpx_id": None, "distance_m": 15000.0, "gain_m": 600.0, "target_s": None})
    days = [{"weekday": d, "status": "oui" if d in (1, 3, 5) else "non", "max_min": 60} for d in range(7)]
    settings.update(conn, "coach", {"availability": days})
    conn.close()
    login(client)
    r = client.get("/coach?vue=semaine")
    assert r.status_code == 200
    assert "Bilan de la semaine" in r.text and 'data-url="/coach/bilan/2026-11-02"' in r.text
    assert "Semaine peu suivie" in r.text and "La semaine prochaine" in r.text
    assert 'class="coach-race-day"' in r.text and "Trail du dimanche" in r.text and "jour de course" in r.text
    assert "Course B : Trail du dimanche : encore à courir" in r.text
    assert "Fraîcheur ce matin" not in r.text                  # pas de sorties : pas de fitness
    r = client.post("/coach/bilan/2026-11-02", json={"next_week": "chargée", "feeling": None})
    assert r.status_code == 200
    r = client.get("/coach?vue=plan")
    assert r.status_code == 200 and "Semaine chargée" in r.text


def test_coach_keep_target(client, config):
    from app import coach
    conn = db.connect(config.db_path)
    race_id = coach.create(conn, {"name": "Semi", "race_date": "2027-02-14", "priority": "A", "gpx_id": None,
                                  "distance_m": 21100.0, "gain_m": 0.0, "target_s": 6300.0})
    conn.close()
    assert client.post(f"/coach/courses/{race_id}/garder").status_code == 401
    login(client)
    assert client.post("/coach/courses/999/garder").status_code == 404
    assert client.post(f"/coach/courses/{race_id}/garder").status_code == 200
    conn = db.connect(config.db_path)
    assert coach.get(conn, race_id)["target_kept_week"] is not None
    conn.close()
    assert client.get("/coach?vue=echeances").status_code == 200


def test_coach_without_race_offers_maintenance(client, config):
    login(client)
    r = client.get("/coach")                       # sans course : maintien de forme par défaut
    assert r.status_code == 200 and 'id="maintien"' in r.text
    r = client.get("/coach?vue=plan")
    assert r.status_code == 200 and "prochaines semaines" in r.text


def test_coach_settings_show_orientation_and_period_effect(client, config):
    from datetime import date, timedelta

    from app import coach, settings
    conn = db.connect(config.db_path)
    with conn:
        day = (date.today() + timedelta(weeks=12)).isoformat()
        coach.create(conn, {"name": "Semi du lac", "race_date": day, "priority": "A", "gpx_id": None,
                            "distance_m": 21100.0, "gain_m": 0.0, "target_s": 6300.0})
    start = date.today() + timedelta(weeks=3)
    settings.update(conn, "coach", {"periods": [{"kind": "noel", "start": start.isoformat(),
                                                 "end": (start + timedelta(days=6)).isoformat(),
                                                 "sessions": None, "max_min": None, "level": None}],
                                    "nuance": "côtes"})
    conn.close()
    login(client)
    r = client.get("/coach?vue=reglages")
    assert r.status_code == 200 and "Sans course, orientation" in r.text and "minimum" in r.text
    r = client.post("/coach/profil", json={"orientation": "trail", "nuance": None})
    assert r.status_code == 200
    assert client.post("/coach/profil", json={"orientation": "sprint"}).status_code == 400
    r = client.get("/coach?vue=plan")
    assert r.status_code == 200


def test_coach_choice_and_library(client, config):
    assert client.post("/coach/choix", json={"date": "2026-11-05", "label": "Seuil"}).status_code == 401
    login(client)
    assert client.post("/coach/choix", json={"date": "jeudi", "label": "Seuil"}).status_code == 400
    assert client.post("/coach/choix", json={"date": "2026-11-05", "label": "Seuil"}).status_code == 200
    from app import coach
    conn = db.connect(config.db_path)
    assert coach.choices(conn) == {"2026-11-05": "Seuil"}
    assert client.post("/coach/choix", json={"date": "2026-11-05", "label": None}).status_code == 200
    assert coach.choices(conn) == {}
    conn.close()
    r = client.get("/coach?vue=seances")
    assert r.status_code == 200 and "Bibliothèque de séances" in r.text and "Pyramide" in r.text


def test_coach_race_page_shows_km_splits(client, config):
    from app import coach
    conn = db.connect(config.db_path)
    with conn:
        race_id = coach.create(conn, {"name": "10 km du lac", "race_date": "2027-02-14", "priority": "A",
                                      "gpx_id": None, "distance_m": 10000.0, "gain_m": 0.0,
                                      "target_s": 2700.0})
    conn.close()
    assert client.get(f"/coach/courses/{race_id}", follow_redirects=False).status_code in (302, 303, 307)
    login(client)
    r = client.get(f"/coach/courses/{race_id}")
    assert r.status_code == 200 and "10 km du lac" in r.text and "estimateur?distance=10" in r.text
    assert client.get("/coach/courses/999").status_code == 404
    r = client.get("/coach?vue=echeances")
    assert f'href="/coach/courses/{race_id}"' in r.text


def test_flyover_endpoint(client, config):
    assert client.get("/sorties/55/survol").status_code == 401
    login(client)
    r = client.get("/sorties/12345/survol")
    assert r.status_code == 404 and "trace" in r.json()["error"]


def test_unreadable_body_is_refused(client, config):
    login(client)
    conn = db.connect(config.db_path)
    with conn:
        race_id = coach.create(conn, coach.clean(config, {"name": "10 km", "race_date": "2099-05-01",
                                                          "priority": "A", "distance_km": 10}))
        coach.set_target(conn, race_id, 2700.0)
    for path in (f"/coach/courses/{race_id}/objectif", f"/coach/courses/{race_id}/priorite",
                 "/estimateur/courses", "/coach/profil", "/coach/choix"):
        assert client.post(path, content=b"{").status_code == 400, path
    assert coach.get(conn, race_id)["target_s"] == 2700        # l'objectif n'est pas effacé
    conn.close()


def test_coach_sends_a_session_to_the_watch(client, config, monkeypatch):
    from datetime import date

    from app import coach, settings, watch, web
    from tests.test_watch import Garmin
    monkeypatch.setattr(web, "_today", lambda request: date(2026, 11, 9))           # un lundi
    conn = db.connect(config.db_path)
    coach.create(conn, {"name": "Semi du lac", "race_date": "2027-02-14", "priority": "A", "gpx_id": None,
                        "distance_m": 21100.0, "gain_m": 0.0, "target_s": 6300.0})
    days = [{"weekday": d, "status": "oui" if d in (1, 3, 5) else "non", "max_min": 60} for d in range(7)]
    settings.update(conn, "coach", {"availability": days})
    assert client.post("/coach/montre", json={"date": "2026-11-10"}).status_code == 401
    login(client)
    r = client.get("/coach")
    assert 'data-watch="2026-11-10"' in r.text and "Envoyer sur la montre" in r.text
    assert client.post("/coach/montre", json={"date": "mardi"}).status_code == 400
    assert client.post("/coach/montre", json={"date": "2026-11-11"}).status_code == 404   # jour de repos
    r = client.post("/coach/montre", json={"date": "2026-11-10"})                  # compte non connecté
    assert r.status_code == 409 and "connecte-le" in r.json()["detail"]
    garmin = Garmin()
    monkeypatch.setattr(client.app.state.garmin_account, "client", lambda: garmin)
    assert client.post("/coach/montre", json={"date": "2026-11-10"}).status_code == 200
    assert len(garmin.workouts) == 1 and "2026-11-10" in watch.sent(conn)
    assert "Dans ton calendrier Garmin" in client.get("/coach").text
    assert client.post("/coach/montre", json={"date": "2026-11-10", "remove": True}).status_code == 200
    assert not garmin.workouts and watch.sent(conn) == {}
    conn.close()


def test_race_plan_is_sent_to_the_watch(client, config, monkeypatch):
    from app import coach, race_plan, watch
    from tests.test_watch import Garmin
    conn = db.connect(config.db_path)
    race_id = coach.create(conn, {"name": "10 km du lac", "race_date": "2027-02-14", "priority": "A",
                                  "gpx_id": None, "distance_m": 10000.0, "gain_m": 0.0, "target_s": 2700.0})
    url = f"/coach/courses/{race_id}/montre"
    assert client.post(url, json={"target_s": 2700}).status_code == 401
    login(client)
    assert client.post(url, json={}).status_code == 400
    assert client.post(url, json={"target_s": 2700}).status_code == 409        # pas d'estimation possible
    splits = {"kind": "road", "distance_m": 10000, "gain_m": 0, "base_s": 3000, "aid": [], "kms": [],
              "legs": race_plan.road_legs(10000, 3000)}
    monkeypatch.setattr(coach, "race_splits", lambda *a, **k: splits)
    garmin = Garmin()
    monkeypatch.setattr(client.app.state.garmin_account, "client", lambda: garmin)
    assert client.post("/coach/ravitaillement", json={"carbs_g_h": 999}).status_code == 400
    assert client.post("/coach/ravitaillement", json={"carbs_g_h": 60, "water_ml_h": 500}).status_code == 200
    assert client.post(url, json={"target_s": 2700}).status_code == 200
    assert [w["workoutName"] for w in garmin.workouts.values()] == ["10 km du lac · 45:00"]
    r = client.get(f"/coach/courses/{race_id}")
    assert r.status_code == 200 and "Dans ton calendrier Garmin" in r.text and "Ravitaillement" in r.text
    assert client.post(url, json={"remove": True}).status_code == 200 and watch.sent(conn) == {}
    conn.close()


def test_preparations_with_gpx_race(client, config):
    from datetime import date, timedelta

    from tests.test_trail import gpx, line

    login(client)
    today = date.today()
    conn = db.connect(config.db_path)
    with conn:
        for k in range(200):
            day = today - timedelta(days=200 - k)
            conn.execute(
                "INSERT INTO activities (id, start_time_utc, start_time_local, activity_type, garmin_name,"
                " distance_m, duration_s, fit_status, first_seen_at, updated_at)"
                " VALUES (?, ?, ?, 'running', ?, 10000, 3000, 'stored', ?, ?)",
                (500 + k, f"{day}T08:00:00Z", f"{day}T09:00:00", "Footing", NOW, NOW))
            conn.execute("INSERT INTO activity_metrics (activity_id, version, params, hrss, computed_at)"
                         " VALUES (?, 7, '{}', 40, ?)", (500 + k, NOW))
        conn.execute("INSERT INTO races (activity_id, status, decided_at)"
                     " VALUES (650, 'confirmed', ?)", (NOW,))
    config.gpx_dir.mkdir(parents=True, exist_ok=True)
    (config.gpx_dir / "0123456789abcdef.gpx").write_bytes(gpx(line(10, lambda x: 100.0)))
    coach.create(conn, {"name": "Trail visé", "race_date": (today + timedelta(days=30)).isoformat(),
                        "priority": "A", "gpx_id": "0123456789abcdef", "distance_m": None, "gain_m": 0.0,
                        "target_s": None})
    conn.close()
    page = client.get("/courses")
    assert page.status_code == 200 and "Tes préparations comparées" in page.text
    preps = json.loads(page.text.split('id="preps-data">')[1].split("</script>")[0])
    assert preps["races"][0]["weeks"] == [280] * 12
    assert preps["current"]["name"] == "Trail visé"
    assert preps["current"]["distance_km"] == pytest.approx(10, abs=0.1)
    assert client.get("/forme").status_code == 200


def test_quality_climbs_and_dated_physiology_on_the_pages(client, config):
    """Du FIT aux pages : FC écartée et rétablie, montées connues et nommées, LTHR datée."""
    from datetime import date, timedelta

    from app import climbs_job
    from tests.parcours import route, run
    from tests.test_climb_routes import add, process
    conn = db.connect(config.db_path)
    today = date.today()
    for k in range(4):
        points = run(route(600 + 200 * k, 500, repeats=2), seed=k)
        if k == 3:
            for p in points[len(points) // 5:len(points) // 5 + 300]:
                p["heart_rate"] = 2 * p["cadence"] + 28           # 196 : collé à une cadence de 98
                p["cadence"] = 98
        add(conn, config, k + 1, points, (today - timedelta(days=30 - k)).isoformat())
    process(conn, config)
    (climb,) = climbs_job.load(conn)
    assert client.post("/admin/api/sorties/4/fc", json={"keep": True}).status_code == 401
    login(client)
    headers = {"X-Requested-With": "admin-ui"}
    assert client.post("/admin/api/sorties/4/fc", json={"keep": True}).status_code == 403
    r = client.get("/sorties/1")
    assert "Tes montées connues" in r.text and 'id="fc"' not in r.text
    r = client.post(f"/admin/api/montees/{climb['id']}", json={"name": "Butte <b>test</b>"}, headers=headers)
    assert r.status_code == 200
    page = client.get("/performance").text
    assert "Butte &lt;b&gt;test" in page and "<b>test</b>" not in page and "8 passages" in page
    assert client.post("/admin/api/montees/0-0", json={"name": "x"}, headers=headers).status_code == 404
    page = client.get("/forme").text
    assert "Charge des descentes" in page and "vallonnées" in page
    r = client.post("/admin/api/sorties/4/fc", json={"keep": True}, headers=headers)
    assert r.status_code == 200 and "gardé la FC d'origine" in client.get("/sorties/4").text
    assert client.post("/admin/api/sorties/99/fc", json={"keep": True}, headers=headers).status_code == 404
    url = "/admin/api/physiology"
    assert client.post(url, json={"lthr": 165, "since": "2999-01-01"}, headers=headers).status_code == 400
    assert client.post(url, json={"history": []}, headers=headers).status_code == 400
    r = client.post(url, json={"lthr": 165, "since": today.isoformat()}, headers=headers)
    assert r.status_code == 200 and r.json()["history"][0]["until"] == today.isoformat()
    r = client.post(f"{url}/oublier", json={"until": today.isoformat()}, headers=headers)
    assert r.status_code == 200 and r.json()["history"] == []
    conn.close()


def test_outage_is_said_on_the_coach_page(client, config):
    conn = db.connect(config.db_path)
    with conn:
        for day, status in (("2026-11-02", "ok"), ("2026-11-04", "error")):
            conn.execute("INSERT INTO sync_runs (kind, started_at, status) VALUES ('garmin-auto', ?, ?)",
                         (f"{day}T04:00:00Z", status))
    conn.close()
    login(client)
    assert "Synchro Garmin en panne" in client.get("/coach").text
    r = client.post("/admin/api/garmin/logout", headers={"X-Requested-With": "admin-ui"})
    assert r.status_code == 200


def test_photos_need_a_session_and_stay_out_of_the_page(client, config):
    for url in ("/sorties/1/photos", "/photos/1.jpg"):
        assert client.get(url).status_code == 401
    login(client)
    assert client.get("/photos/1.jpg").status_code == 404
    assert client.get("/photos/..%2Ftrend.jpg").status_code in (404, 422)
    config.photos_dir.mkdir(parents=True, exist_ok=True)
    (config.photos_dir / "7.jpg").write_bytes(b"jpeg")
    r = client.get("/photos/7.jpg")
    assert r.content == b"jpeg" and r.headers["cache-control"].startswith("private")
    assert client.post("/admin/api/photos/7/position", json={"km": 1},
                       headers={"X-Requested-With": "admin-ui"}).status_code == 404


def test_garmin_names_need_a_connected_account(client):
    assert client.get("/admin/api/garmin-names").status_code == 401
    login(client)
    ui = {"X-Requested-With": "admin-ui"}
    assert client.get("/admin/api/garmin-names").json() == {"rows": [], "renamed": 0, "task": None}
    assert client.post("/admin/api/garmin-names", json={"mode": "rename"}, headers=ui).status_code == 400
    assert client.post("/admin/api/garmin-names", json={"mode": "x"}, headers=ui).status_code == 400
