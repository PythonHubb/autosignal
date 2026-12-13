import threading
import time
from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from autosignal import config, db, jobs
from autosignal.api import create_app
from autosignal.pipeline import runner

from conftest import FIXTURE, sql

STATUS_KEYS = {"kind", "state", "step", "step_name", "counts", "steps", "error", "finished_at", "added", "warning", "run_id", "elapsed", "step_elapsed"}
PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + (1440).to_bytes(4, "big") + (480).to_bytes(4, "big")


@pytest.fixture
def jc(tmp_path, monkeypatch):
    """A client with its own empty database and output folder; the raw file is the small fixture."""
    monkeypatch.setattr(config, "RAW_ZIP", FIXTURE)
    monkeypatch.setattr(runner, "render_outputs", lambda *a, **k: None)
    gate = threading.Event()
    with TestClient(create_app(tmp_path / "j.db", out_root=tmp_path / "out")) as c:
        c.gate, c.db, c.out = gate, tmp_path / "j.db", tmp_path / "out"
        yield c
        gate.set()
        assert jobs.join(10)


def finish(c):
    assert jobs.join(30)
    return c.get("/api/pipeline/status").json()


def block(monkeypatch, c, name):
    """Make runner.<name> wait for the gate, so a job stays running."""
    monkeypatch.setattr(runner, name, lambda *a, **k: c.gate.wait(10) and ("x", 0, None))


def test_run_twice_409(jc, monkeypatch):
    block(monkeypatch, jc, "run_pipeline")
    r = jc.post("/api/pipeline/run")
    assert r.status_code == 202 and len(r.json()["run_id"]) == 8
    assert jc.get("/api/pipeline/status").json()["state"] == "running"
    r = jc.post("/api/pipeline/run")
    assert r.status_code == 409 and r.json() == {"error": "Already running.", "code": "busy"}


def test_run_during_import_409(jc, monkeypatch):
    jc.post("/api/pipeline/run")
    assert finish(jc)["state"] == "done"
    block(monkeypatch, jc, "run_import")
    assert jc.post("/api/import").status_code == 202
    assert jc.get("/api/pipeline/status").json()["kind"] == "import"
    for u in ("/api/pipeline/run", "/api/import"):
        r = jc.post(u)
        assert r.status_code == 409 and r.json()["code"] == "busy"


def test_status_poll_sequence(jc, monkeypatch):
    """Polling during a run sees steps 1..12 arrive in order, the next step lit each time, then "done"."""
    go = threading.Semaphore(0)

    def fake(source, on_step=None, **kw):
        for n in range(1, 13):
            assert go.acquire(timeout=10)
            on_step(SimpleNamespace(number=n, name=runner.NAMES[n - 1], rows_in=1000 - n, rows_out=1000 - n - 1, values_changed=n))
        return "x", 0

    def poll_until(count):
        end = time.time() + 10
        while time.time() < end:
            s = jc.get("/api/pipeline/status").json()
            if len(s["steps"]) == count:
                return s
            time.sleep(0.01)
        raise AssertionError(f"step {count} never reported")

    monkeypatch.setattr(runner, "run_pipeline", fake)
    run_id = jc.post("/api/pipeline/run").json()["run_id"]
    s = jc.get("/api/pipeline/status").json()
    assert s["state"] == "running" and s["kind"] == "base" and s["steps"] == [] and s["step"] == 1 and s["run_id"] == run_id
    assert 0 <= s["step_elapsed"] <= s["elapsed"] < 10
    for n in range(1, 13):
        go.release()
        s = poll_until(n)
        assert [x["number"] for x in s["steps"]] == list(range(1, n + 1))
        assert s["step"] == min(n + 1, 12) and s["step_name"] == runner.NAMES[s["step"] - 1]
        assert set(s["counts"]) == set(["raw_rows", "vehicle_rows", "complaints", "after_dedupe"][:n]) | {"repaired"}
        if n < 12:
            assert s["state"] == "running" and s["finished_at"] is None
    s = finish(jc)
    assert s["state"] == "done" and s["error"] is None and s["finished_at"] and len(s["steps"]) == 12 and s["run_id"] == run_id
    time.sleep(0.2)
    assert jc.get("/api/pipeline/status").json()["elapsed"] == s["elapsed"]  # the clock stops with the run
    assert s["counts"]["raw_rows"] == s["steps"][0]["rows_out"] and s["counts"]["after_dedupe"] == s["steps"][3]["rows_out"]


def test_import_before_base_409(jc):
    r = jc.post("/api/import")
    assert r.status_code == 409 and r.json() == {"error": "Run the pipeline first.", "code": "no_base"}
    assert jc.get("/api/pipeline/status").json()["state"] != "running"


def test_status_reports_error_with_step(jc, monkeypatch, tmp_path):
    monkeypatch.setattr(config, "RAW_ZIP", tmp_path / "missing.zip")
    jc.post("/api/pipeline/run")
    s = finish(jc)
    assert set(s) == STATUS_KEYS and s["state"] == "error" and s["step"] == 1 and s["step_name"] == "Read the raw file"
    assert s["error"].startswith("The pipeline stopped at step 1: ") and s["error"].endswith("missing.zip was not found.")
    assert s["finished_at"] and s["steps"] == []
    assert sql(jc.db, "SELECT COUNT(*) FROM complaints") == [(0,)]


def test_unexpected_exception_ends_in_error(jc, monkeypatch):
    monkeypatch.setattr(runner, "run_pipeline", lambda *a, **k: 1 / 0)
    jc.post("/api/pipeline/run")
    s = finish(jc)
    assert s["state"] == "error" and s["error"] and "division" not in s["error"]


def test_run_then_import_end_to_end(jc):
    log = jc.get("/api/pipeline/log")
    assert log.status_code == 200
    j = log.json()
    assert j["durations"] is None
    assert j["has_run"] is False and j["funnel"] == [] and len(j["steps"]) == 12 and j["steps"][0]["n"] is None
    assert all(x["plain_name"] and x["plain"] and x["rows_left"] is None and x["example"] is None for x in j["steps"])
    assert j["steps"][0]["found"] == "" and j["steps"][0]["why"] and j["steps"][0]["code"] and j["last_import"] is None
    run_id = jc.post("/api/pipeline/run").json()["run_id"]
    s = finish(jc)
    assert s["state"] == "done" and s["run_id"] == run_id and s["added"] is None and s["finished_at"]
    assert [x["number"] for x in s["steps"]] == list(range(1, 13)) and set(s["steps"][0]) == {"number", "name", "rows_in", "rows_out", "values_changed"}
    assert s["counts"]["raw_rows"] == s["steps"][0]["rows_out"]
    assert sql(jc.db, "SELECT DISTINCT run_id FROM cleaning_log WHERE run_kind='base'") == [(run_id,)]
    assert jc.post("/api/pipeline/run").status_code == 202 and finish(jc)["state"] == "done"

    j = jc.get("/api/pipeline/log").json()
    assert j["has_run"] and len(j["steps"]) == 12 and j["last_import"] is None
    st = {x["number"]: x for x in j["steps"]}
    assert st[1]["n"] == s["steps"][0]["rows_out"] and st[1]["unit"] == "rows kept" and "rows" in st[1]["found"]
    assert all(x["why"] and x["code"] and x["name"] for x in st.values()) and isinstance(st[2]["examples"], list)
    assert [x["rows_left"] for x in j["steps"]] == [x["rows_out"] for x in s["steps"]]
    assert st[3]["example"][2:] == ["Now", "1 complaint naming " + st[3]["example"][3].split(" naming ")[1]] and len(st[9]["example"]) == 4
    assert [f["label"] for f in j["funnel"]] == ["Raw rows", "Vehicles only", "One per complaint", "Repeats removed"]
    assert j["funnel"][0]["n"] == st[1]["n"] and j["raw_rows_in_file"] >= j["funnel"][0]["n"]
    n = {k: sql(jc.db, f"SELECT COUNT(*) FROM {k}")[0][0] for k in ("complaints", "complaint_parts", "symptom_tags", "cleaning_log")}
    assert j["tables"] == n and j["funnel"][3]["n"] == n["complaints"]
    assert j["repaired"] == sum(st[i]["n"] for i in (5, 6, 7, 8, 11)) and set(j["checked"]) == {"bad_states", "bad_state_codes", "miles_under_100", "miles_ambiguous", "max_parts"}
    assert st[3]["chart"] is None  # no chart files in this temp folder

    assert jc.put("/api/follows", json={"make": "HONDA", "family": "Accord", "year": 2018, "following": True}).json() == {"following": True, "count": 1}
    before = sql(jc.db, "SELECT COUNT(*) FROM complaints WHERE family='Accord' AND model_year=2018")[0][0]
    assert jc.post("/api/import").status_code == 202
    s = finish(jc)
    assert s["state"] == "done" and s["kind"] == "import" and s["added"] > 0
    assert sql(jc.db, "SELECT COUNT(*) FROM complaints")[0][0] == n["complaints"] + s["added"]

    j = jc.get("/api/pipeline/log").json()
    assert j["tables"]["complaints"] == n["complaints"] + s["added"] and j["funnel"][3]["n"] == n["complaints"]
    assert j["last_import"]["added"] == s["added"] and j["last_import"]["received_to"] == "2024-12-31" and j["last_import"]["at"]

    f = jc.get("/api/follows").json()
    it = f["items"][0]
    assert f["last_import"] == j["last_import"] and f["received_to"] <= "2024-12-31" and len(f["items"]) == 1
    assert it["family"] == "Accord" and it["make_name"] == "Honda" and it["body"] == "Sedan" and it["new"] > 0
    assert it["complaints"] == before + it["new"] and len(it["monthly_new"]) == 12 and sum(it["monthly_new"]) == it["new"]
    assert it["top_new"]["label"] and 0 < it["top_new"]["n"] <= it["new"]
    assert it["latest"]["odino"] and it["latest"]["text"] and it["latest"]["received"].startswith("2024")

    nt = jc.get("/api/notifications").json()
    assert nt["unread"] == 1 and nt["items"][0]["new_count"] == it["new"] and nt["items"][0]["read"] is False
    assert nt["items"][0]["top_part"] == it["top_new"]["label"] and nt["items"][0]["make_name"] == "Honda"

    assert jc.post("/api/pipeline/run").status_code == 202 and finish(jc)["state"] == "done"
    f = jc.get("/api/follows").json()
    assert f["last_import"] is None and f["items"][0]["new"] == 0 and f["items"][0]["monthly_new"] is None and f["items"][0]["latest"] is None


def test_log_chart_urls_from_files(jc):
    d = jc.out / "app" / "static" / "img" / "charts"
    d.mkdir(parents=True)
    for t in ("dark", "light"):
        (d / f"rows_{t}.png").write_bytes(PNG)
    jc.post("/api/pipeline/run")
    finish(jc)
    c = {x["number"]: x["chart"] for x in jc.get("/api/pipeline/log").json()["steps"]}[3]
    v = int((d / "rows_dark.png").stat().st_mtime)
    assert c == {"dark": f"/static/img/charts/rows_dark.png?v={v}", "light": f"/static/img/charts/rows_light.png?v={int((d / 'rows_light.png').stat().st_mtime)}",
                 "width": 1440, "height": 480, "alt": "Rows left after each structural step",
                 "why": "Bars in step order, because the story is how many rows each step leaves."}


def test_follow_put_idempotent(client, path):
    body = {"make": "HONDA", "family": "Accord", "year": 2018, "following": True, "extra": 1}
    assert client.put("/api/follows", json=body).json() == {"following": True, "count": 1}
    assert client.put("/api/follows", json=body).json() == {"following": True, "count": 1}
    assert sql(path, "SELECT COUNT(*) FROM follows") == [(1,)]


def test_follow_unfollow_roundtrip(client):
    cars = [("HONDA", "Accord", 2018), ("FORD", "Focus", 2018)]
    for make, fam, y in cars:
        client.put("/api/follows", json={"make": make, "family": fam, "year": y, "following": True})
    items = client.get("/api/follows").json()["items"]
    assert [(i["make"], i["year"]) for i in items] == [("FORD", 2018), ("HONDA", 2018)]  # newest first
    assert items[1]["complaints"] == 8 and items[1]["new"] == 0 and items[1]["top_new"] is None and items[1]["monthly_new"] is None
    r = client.put("/api/follows", json={"make": "FORD", "family": "Focus", "year": 2018, "following": False})
    assert r.json() == {"following": False, "count": 1}
    assert client.put("/api/follows", json={"make": "FORD", "family": "Focus", "year": 2018, "following": False}).json()["count"] == 1
    assert [i["make"] for i in client.get("/api/follows").json()["items"]] == ["HONDA"]


def test_follow_validation(client):
    ok = {"make": "HONDA", "family": "Accord", "year": 2018, "following": True}
    assert client.put("/api/follows", json=ok | {"family": "Nonesuch"}).json() == {"error": "No car called Honda Nonesuch.", "code": "not_found"}
    for bad in ({"year": 1899}, {"year": 2101}, {"year": "2018x"}, {"following": "yes"}, {"following": 1}, {"make": None}):
        r = client.put("/api/follows", json=ok | bad)
        assert r.status_code == 422 and r.json()["code"] == "bad_input", bad
    assert client.put("/api/follows", content=b"nope", headers={"content-type": "application/json"}).status_code == 422


def test_follows_and_notifications_without_base(tmp_path):
    with TestClient(create_app(tmp_path / "n.db")) as c:
        f = c.get("/api/follows")
        assert f.status_code == 200 and f.json() == {"items": [], "last_import": None, "received_to": None}
        assert c.get("/api/notifications").json() == {"items": [], "unread": 0}
        assert c.post("/api/notifications/read").json() == {"unread": 0}


def test_notifications_mark_read(client, path):
    con = db.connect(path)
    con.executemany("INSERT INTO notifications (make, family, model_year, new_count, top_part, created_at) VALUES (?,?,?,?,?,?)",
                    [("HONDA", "Accord", 2018, 3, "FUEL SYSTEM, GASOLINE", "2024-12-31T10:00:00"), ("FORD", "Focus", 2018, 1, None, "2024-12-31T10:00:01")])
    con.close()
    j = client.get("/api/notifications").json()
    assert j["unread"] == 2 and [i["family"] for i in j["items"]] == ["Focus", "Accord"]
    assert j["items"][1]["top_part"] == "Fuel and propulsion" and j["items"][0]["top_part"] is None
    assert set(j["items"][0]) == {"id", "make", "make_name", "family", "year", "new_count", "top_part", "created_at", "read"}
    assert client.post("/api/notifications/read").json() == {"unread": 0}
    j = client.get("/api/notifications").json()
    assert j["unread"] == 0 and all(i["read"] for i in j["items"])


def test_demo_rows_use_real_steps(client):
    r = client.get("/api/pipeline/demo-rows")
    assert r.status_code == 200
    vw, ford = r.json()
    labels = ["Complaint", "Make", "Model", "Model year", "Failed on", "Received", "Mileage", "State", "Parts", "Text", "Signs"]
    assert [f["label"] for f in vw["fields"]] == labels and set(vw["fields"][0]) == {"label", "raw", "fixed", "step"}
    f = {x["label"]: x for x in vw["fields"]}
    assert f["Complaint"]["raw"] == "11322483" and f["Complaint"]["fixed"] is None
    assert f["Mileage"] == {"label": "Mileage", "raw": "(blank)", "fixed": "50,000, from the text", "step": 11}
    assert f["Received"]["fixed"] == "28 Apr 2020" and f["Failed on"]["fixed"] == "5 Mar 2020"
    assert f["Parts"]["fixed"] == "2 parts, 1 complaint" and f["Parts"]["step"] == 3
    assert f["Text"]["raw"].startswith("I STARTED TO HEAR") and f["Text"]["fixed"].startswith("I started to hear") and f["Text"]["step"] == 9
    assert "Airbag" in f["Signs"]["fixed"] and vw["raw_line"].startswith("11322483\u21e5VOLKSWAGEN\u21e5CC\u21e52015")
    assert vw["verdict"].startswith("Clean")
    g = {x["label"]: x for x in ford["fields"]}
    assert g["Model year"]["raw"] == "9999" and g["Model year"]["fixed"] == "Empty" and g["Model year"]["step"] == 5
    assert "left out of car reports" in ford["verdict"] and g["Model"]["fixed"] == "Ford Unknown" and g["Mileage"]["fixed"].startswith("60,000")


def test_log_has_the_seconds_of_each_step_of_the_last_run(client, path):
    con = db.connect(path)
    for n in range(1, 13):
        con.execute("UPDATE cleaning_log SET started_at = ?, finished_at = ? WHERE step = ?", ("2026-01-01T10:00:00.000", f"2026-01-01T10:00:{n:02}.500", n))
    con.close()
    assert client.get("/api/pipeline/log").json()["durations"] == [n + 0.5 for n in range(1, 13)]


def test_step_12_time_includes_the_charts(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "render_outputs", lambda *a: time.sleep(0.6))
    runner.run_pipeline(FIXTURE, db_path=tmp_path / "a.db", out_root=tmp_path / "out")
    (a, b), = sql(tmp_path / "a.db", "SELECT started_at, finished_at FROM cleaning_log WHERE step = 12")
    assert (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds() >= 0.6


def test_an_import_whose_parquet_copy_is_behind_ends_done_with_the_warning(jc, monkeypatch):
    jc.post("/api/pipeline/run")
    assert finish(jc)["state"] == "done"
    monkeypatch.setattr(runner, "run_import", lambda *a, **k: ("x", 3, runner.PARQUET_BEHIND))
    assert jc.post("/api/import").status_code == 202
    s = finish(jc)
    assert s["state"] == "done" and s["added"] == 3 and s["warning"] == runner.PARQUET_BEHIND and s["error"] is None
