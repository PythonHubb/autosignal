"""Review fixes: busy database, request origin, search words, import rollback, notification wording."""
import sqlite3

import pytest
from fastapi.testclient import TestClient

from autosignal import db, queries
from autosignal.api import create_app
from autosignal.pipeline import runner

from conftest import FIXTURE, sql

FOLLOW = {"make": "HONDA", "family": "Accord", "year": 2018, "following": True}


def test_ensure_keeps_a_busy_database(tmp_path, monkeypatch):
    p = tmp_path / "a.db"
    db.ensure(p)
    con = db.connect(p)
    con.execute("INSERT INTO follows VALUES ('HONDA','Accord',2018,'t')")
    con.close()

    def locked(*a, **k):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(db.sqlite3, "connect", locked)
    with pytest.raises(sqlite3.OperationalError):
        db.ensure(p)
    monkeypatch.undo()
    assert sql(p, "SELECT COUNT(*) FROM follows") == [(1,)]


def test_busy_timeout_is_30_seconds(path):
    con = db.connect(path)
    try:
        assert con.execute("PRAGMA busy_timeout").fetchone()[0] == 30000
    finally:
        con.close()


def test_locked_database_is_409_busy(client, monkeypatch):
    def locked(*a, **k):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(queries, "set_follow", locked)
    monkeypatch.setattr(queries, "mark_read", locked)
    for r in (client.put("/api/follows", json=FOLLOW), client.post("/api/notifications/read")):
        assert r.status_code == 409 and r.json()["code"] == "busy" and "busy" in r.json()["error"]


def test_other_database_errors_stay_500(path, monkeypatch):
    def broken(*a, **k):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(queries, "mark_read", broken)
    with TestClient(create_app(path), raise_server_exceptions=False) as c:
        r = c.post("/api/notifications/read")
    assert r.status_code == 500 and r.json()["code"] == "server_error"


def test_host_must_be_local(client):
    for h in ("evil.com", "127.0.0.1.evil.com", "localhost.evil.com:8000"):
        r = client.get("/api/pipeline/status", headers={"host": h})
        assert r.status_code == 403 and r.json()["code"] == "bad_input", h
    for h in ("127.0.0.1:8000", "localhost", "localhost:9", "testserver"):
        assert client.get("/api/pipeline/status", headers={"host": h}).status_code == 200, h


def test_origin_of_a_write_must_be_local(client):
    for o in ("http://evil.com", "null", "http://127.0.0.1.evil.com", "https://localhost", "http://localhost:80@evil.com"):
        r = client.post("/api/notifications/read", headers={"origin": o})
        assert r.status_code == 403 and r.json()["code"] == "bad_input", o
    for o in ("http://127.0.0.1:8000", "http://localhost", "http://localhost:3000"):
        assert client.post("/api/notifications/read", headers={"origin": o}).status_code == 200, o
    assert client.post("/api/notifications/read").status_code == 200  # no Origin header
    assert client.get("/api/pipeline/status", headers={"origin": "http://evil.com"}).status_code == 200  # reads are not checked


CARS = [("HONDA", "CR-V", 2018), ("FORD", "F-150", 2019), ("HONDA", "Accord", 2018), ("MERCEDES-BENZ", "C-Class", 2017),
        ("FORD", "F-250 SD", 2018), ("TOYOTA", "100%_Car", 2018)]


@pytest.fixture
def cars(tmp_path):
    p = tmp_path / "s.db"
    db.ensure(p)
    con = db.connect(p)
    con.executemany("INSERT INTO complaints (odino, make, family, model_year) VALUES (?,?,?,?)",
                    [(str(i), m, f, y) for i, (m, f, y) in enumerate(CARS)])
    yield con
    con.close()


@pytest.mark.parametrize("q, want", [("crv", "CR-V"), ("CR V", "CR-V"), ("f150", "F-150"), ("F-150", "F-150"), ("2018 honda accord", "Accord"),
                                     ("honda 2018 crv", "CR-V"), ("mercedes c-class", "C-Class"), ("mercedes c class", "C-Class"),
                                     ("benz cclass", "C-Class"), ("f 250", "F-250 SD")])
def test_search_matches_every_word(cars, q, want):
    assert [v["family"] for v in queries.vehicles(cars, q)] == [want]


def test_search_wildcards_stay_literal_and_empty_stays_empty(cars):
    assert [v["family"] for v in queries.vehicles(cars, "100%")] == ["100%_Car"]
    assert queries.vehicles(cars, "h%nda") == [] and queries.vehicles(cars, "ho_da") == [] and queries.vehicles(cars, "  ") == []
    assert queries.vehicles(cars, "honda zzz") == [] and queries.vehicles(cars, "2018") == []


def test_failed_import_rolls_back(tmp_path, monkeypatch):
    e = {"source": FIXTURE, "db_path": tmp_path / "a.db"}
    monkeypatch.setattr(runner, "render_outputs", lambda *a, **k: None)
    runner.run_pipeline(**e, out_root=tmp_path / "out")
    con = db.connect(e["db_path"])
    con.execute("INSERT INTO follows VALUES ('HONDA','Accord',2018,'t')")
    con.close()
    before = sql(e["db_path"], "SELECT COUNT(*) FROM complaints")[0][0]

    def boom(*a, **k):
        raise RuntimeError("disk full")

    monkeypatch.setattr(runner, "_step12", boom)  # runs after the rows and notifications are written, inside the transaction
    with pytest.raises(runner.PipelineError):
        runner.run_import(**e)
    assert sql(e["db_path"], "SELECT COUNT(*) FROM complaints") == [(before,)]
    assert sql(e["db_path"], "SELECT COUNT(*) FROM notifications") == [(0,)] and sql(e["db_path"], "SELECT COUNT(*) FROM imports") == [(0,)]
    assert sql(e["db_path"], "SELECT COUNT(*) FROM cleaning_log WHERE run_kind = 'import' AND status = 'error'") == [(1,)]


def test_last_import_adds_up_every_import(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "render_outputs", lambda *a, **k: None)
    e = {"source": FIXTURE, "db_path": tmp_path / "a.db"}
    runner.run_pipeline(**e, out_root=tmp_path / "out")
    _, first, _ = runner.run_import(**e)
    _, second, _ = runner.run_import(**e)
    assert first > 0 and second == 0
    con = db.connect(e["db_path"])
    try:
        assert queries.last_import(con)["added"] == first
    finally:
        con.close()


def test_notification_names_the_card_label_never_unknown(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "render_outputs", lambda *a, **k: None)
    e = {"source": FIXTURE, "db_path": tmp_path / "a.db"}
    runner.run_pipeline(**e, out_root=tmp_path / "out")
    con = db.connect(e["db_path"])
    con.execute("INSERT INTO follows VALUES ('HONDA','Accord',2018,'t')")
    con.close()
    runner.run_import(**e)
    con = db.connect(e["db_path"])
    try:
        card = queries.follows(con)["items"][0]["top_new"]
        note = queries.notifications(con)["items"][0]
    finally:
        con.close()
    assert card and note["top_part"] == card["label"] != "Unknown or other"


def test_top_part_counts_complaints_per_label_not_part_rows(cars):
    cars.execute("UPDATE complaints SET source_run = 'r1'")
    rows = [("0", "SERVICE BRAKES"), ("0", "SERVICE BRAKES, HYDRAULIC"), ("1", "SERVICE BRAKES"), ("2", "STEERING"), ("3", "STEERING"),
            ("4", "STEERING"), ("5", "UNKNOWN OR OTHER"), ("5", "UNKNOWN OR OTHER"), ("5", "Other/I am not sure")]
    cars.executemany("INSERT INTO complaint_parts (odino, part_group) VALUES (?,?)", rows)
    cars.execute("UPDATE complaints SET make = 'X', family = 'Y', model_year = 1 WHERE 1")
    assert queries.top_part(cars, "c.source_run = ? AND c.make = ? AND c.family = ? AND c.model_year = ?", ("r1", "X", "Y", 1)) == ("Steering", 3)
    cars.execute("DELETE FROM complaint_parts WHERE part_group NOT IN ('UNKNOWN OR OTHER', 'Other/I am not sure')")
    assert queries.top_part(cars, "c.source_run = ? AND c.make = ? AND c.family = ? AND c.model_year = ?", ("r1", "X", "Y", 1)) is None


def test_hotspot_with_several_labels_names_them_all(cars):
    cars.execute("UPDATE complaints SET make = 'X', family = 'Y', model_year = 1")
    cars.executemany("INSERT INTO complaint_parts (odino, part_group) VALUES (?,?)",
                     [("0", "SERVICE BRAKES"), ("1", "SERVICE BRAKES"), ("2", "WHEELS"), ("3", "SERVICE BRAKES"), ("1", "STEERING"), ("4", "STEERING")])
    parts = {p["anchor"]: p for p in queries._parts(cars, "X", "Y", 1)}
    assert parts["wF"]["label"] == "Brakes / Wheels and tyres" and parts["wF"]["n"] == 4 and parts["wF"]["groups"][0] == {"label": "Brakes", "n": 3}
    assert parts["steer"]["label"] == "Steering"
