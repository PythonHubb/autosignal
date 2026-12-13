from urllib.parse import quote

from autosignal import db
from autosignal.api import create_app
from fastapi.testclient import TestClient

from conftest import sql

KEYS = {"make", "make_name", "family", "year", "body", "complaints", "crash", "injured", "fire", "median_miles", "miles_n",
        "received_from", "received_to", "by_year", "years", "quarters", "quarter_labels", "parts", "signs", "reports", "total_reports"}


def url(make, family, year, tail=""):
    return f"/api/report/{quote(make, safe='')}/{quote(family, safe='')}/{year}{tail}"


def test_report_featured_car_shape(client, path):
    r = client.get(url("HONDA", "Accord", 2018))
    assert r.status_code == 200
    j = r.json()
    assert KEYS <= set(j) and j["make_name"] == "Honda" and j["body"] == "Sedan"
    assert sum(j["by_year"].values()) >= j["complaints"] == 8
    assert j["years"] == sorted(j["years"]) and 2018 in j["years"]
    assert len(j["quarters"]) == len(j["quarter_labels"]) == 16 and j["quarter_labels"][0] == "January to March 2020"
    assert j["received_from"] == "2020-01-01" and sum(j["quarters"]) == j["complaints"]
    assert len(j["reports"]) == 4 and j["total_reports"] == 8
    r0 = j["reports"][0]
    assert {"odino", "text", "part", "received", "miles", "miles_from_text", "state", "marks"} <= set(r0)
    assert isinstance(r0["miles_from_text"], bool) and r0["marks"] == []
    assert [p["n"] for p in j["parts"]] == sorted((p["n"] for p in j["parts"]), reverse=True) and len(j["parts"]) <= 8
    for p in j["parts"]:
        assert p["label"] and p["groups"] and p["n"] <= j["complaints"]
    assert j["crash"] == sql(path, "SELECT SUM(crash) FROM complaints WHERE family='Accord' AND model_year=2018")[0][0]


def test_report_tiny_car(client, path):
    make, fam, yr = sql(path, """SELECT make, family, model_year FROM complaints c WHERE body_type IS NOT NULL AND
        (SELECT COUNT(*) FROM complaints d WHERE d.make=c.make AND d.family=c.family AND d.model_year=c.model_year) = 1
        AND EXISTS (SELECT 1 FROM complaint_parts p WHERE p.odino=c.odino AND p.part_group != 'UNKNOWN OR OTHER') LIMIT 1""")[0]
    j = client.get(url(make, fam, yr)).json()
    assert j["complaints"] == 1 and all(isinstance(n, int) for n in j["quarters"]) and sum(j["quarters"]) == 1
    assert len(j["parts"]) <= 1 and yr in j["years"]


def test_report_path_roundtrip(client, path):
    make, fam, yr = sql(path, "SELECT make, family, model_year FROM complaints WHERE make='MERCEDES-BENZ' AND family='C-Class' LIMIT 1")[0]
    j = client.get(url(make, fam, yr)).json()
    assert j["make"] == "MERCEDES-BENZ" and j["make_name"] == "Mercedes-Benz" and j["family"] == "C-Class"
    make, fam, yr = sql(path, "SELECT make, family, model_year FROM complaints WHERE family LIKE '%/%' AND model_year IS NOT NULL LIMIT 1")[0]
    assert "%2F" in url(make, fam, yr)
    r = client.get(url(make, fam, yr))
    assert r.status_code == 200 and r.json()["family"] == fam
    assert client.get(url(make, fam, yr, "/reports")).status_code == 200


def test_report_text_is_escaped_in_json(client, path):
    con = db.connect(path)
    con.execute("UPDATE complaints SET text = '<script>alert(1)</script> brakes' WHERE odino = '11292384'")
    con.close()
    reps = [r for o in (0, 4) for r in client.get(url("HONDA", "Accord", 2018, f"/reports?offset={o}")).json()["reports"]]
    assert any(r["text"] == "<script>alert(1)</script> brakes" for r in reps)


def test_api_without_db_returns_first_run(tmp_path):
    with TestClient(create_app(tmp_path / "new.db")) as c:
        for u in ("/api/vehicles?q=ac", url("HONDA", "Accord", 2018), url("HONDA", "Accord", 2018, "/reports"), "/api/explore/SUV"):
            r = c.get(u)
            assert r.status_code == 409 and r.json() == {"error": "No cleaned data yet. Run the pipeline in the Cleaning studio.", "code": "first_run"}


def test_vehicles_search_case_insensitive(client):
    a = client.get("/api/vehicles?q=honda acc").json()
    assert a == client.get("/api/vehicles?q=HONDA%20ACC").json() and a[0]["family"] == "Accord" and a[0]["make_name"] == "Honda"
    assert {"make", "family", "body", "complaints", "latest_year", "make_name"} <= set(a[0])
    assert a[0]["complaints"] >= 8 and len(client.get("/api/vehicles?q=a").json()) <= 6
    assert client.get("/api/vehicles?q=zzzzqq").json() == [] and client.get("/api/vehicles?q=").json() == []
    assert client.get("/api/vehicles?q=%25").json() == []  # % is a letter here, not a wildcard


def _car(client, q, family):
    return next(c for c in client.get("/api/vehicles", params={"q": q}).json() if c["family"] == family)


def test_search_with_year_opens_that_year(client):
    assert _car(client, "jeep cherokee", "Cherokee")["open_year"] == 2019  # no year typed: the newest
    assert _car(client, "2014 jeep cherokee", "Cherokee")["open_year"] == 2014
    assert _car(client, "jeep cherokee 2014", "Cherokee")["open_year"] == 2014


def test_search_with_a_year_without_complaints_opens_the_newest(client):
    assert _car(client, "1999 jeep cherokee", "Cherokee")["open_year"] == 2019


def test_search_nicknames(client):
    for nick, make in (("chevy", "CHEVROLET"), ("VW", "VOLKSWAGEN")):
        cars = client.get("/api/vehicles", params={"q": nick}).json()
        assert cars and {c["make"] for c in cars} == {make}
        assert cars == client.get("/api/vehicles", params={"q": make}).json()


def test_bad_year_422(client):
    for y in (1899, 2101):
        r = client.get(url("HONDA", "Accord", y))
        assert r.status_code == 422 and r.json()["code"] == "bad_input" and r.json()["error"]


def test_empty_year_200(client):
    j = client.get(url("HONDA", "Accord", 1999)).json()
    assert j["complaints"] == 0 and j["median_miles"] is None and j["parts"] == [] and j["reports"] == [] and 1999 in j["years"]
    assert j["crash"] == 0 and all(n == 0 for n in j["quarters"]) and j["total_reports"] == 0


def test_unknown_family_404(client):
    r = client.get(url("HONDA", "Nonesuch", 2018))
    assert r.status_code == 404 and r.json() == {"error": "No car called Honda Nonesuch.", "code": "not_found"}


def test_unknown_api_path_and_server_error_shape(client, path, monkeypatch):
    assert client.get("/api/nothing").json()["code"] == "not_found"
    from autosignal import queries
    monkeypatch.setattr(queries, "explore", lambda *a: 1 / 0)
    with TestClient(create_app(path), raise_server_exceptions=False) as c:
        r = c.get("/api/explore/SUV")
    assert r.status_code == 500 and r.json() == {"error": "Something went wrong on our side.", "code": "server_error"}


def test_reports_filters_order_and_marks(client, path):
    base = url("HONDA", "Accord", 2018, "/reports")
    j = client.get(base).json()
    assert j["total"] == 8 and len(j["reports"]) == 4
    assert len(client.get(base + "?offset=4").json()["reports"]) == 4 and client.get(base + "?offset=8").json()["reports"] == []
    dates = [r["received"] for r in j["reports"]]
    assert dates == sorted(dates, reverse=True)
    s = client.get(base + "?sign=Automatic%20braking%20error").json()
    assert 0 < s["total"] <= 8
    for r in s["reports"]:
        assert r["marks"] and all(0 <= a < b <= len(r["text"]) for a, b in r["marks"])
        assert not r["text"][r["marks"][0][0] - 1:r["marks"][0][0]].isalnum() if r["marks"][0][0] else True
    assert client.get(base + "?sign=Nope").status_code == 422 and client.get(base + "?part=nope").status_code == 422
    assert client.get(base + "?offset=-1").status_code == 422
    p = client.get(url("HONDA", "Accord", 2018)).json()["parts"][0]
    f = client.get(base + f"?part={p['anchor']}").json()
    assert f["total"] == p["n"] and f["reports"] and all(any(g["label"] in r["part"] for g in p["groups"]) for r in f["reports"])


def test_too_short_last_and_part_label(client, path):
    con = db.connect(path)
    con.execute("UPDATE complaints SET text_flag='too_short', received_date='2023-12-30' WHERE odino='11292384'")
    con.close()
    j = client.get(url("HONDA", "Accord", 2018, "/reports?offset=4")).json()
    assert j["reports"][-1]["odino"] == "11292384"
    assert client.get(url("HONDA", "Accord", 2018, "/reports")).json()["reports"][0]["odino"] != "11292384"


def test_parts_count_complaints_once(client, path):
    con = db.connect(path)
    con.execute("DELETE FROM complaint_parts WHERE odino='11292384'")
    con.executemany("INSERT INTO complaint_parts VALUES ('11292384', ?, ?)", [("a", "SERVICE BRAKES"), ("b", "PARKING BRAKE"), ("c", "SERVICE BRAKES")])
    con.close()
    parts = {p["anchor"]: p for p in client.get(url("HONDA", "Accord", 2018)).json()["parts"]}
    wf = parts["wF"]
    assert wf["label"] == "Brakes" and wf["groups"] == [{"label": "Brakes", "n": wf["n"]}]
    only = sql(path, "SELECT COUNT(DISTINCT odino) FROM complaint_parts WHERE odino IN (SELECT odino FROM complaints WHERE family='Accord' AND model_year=2018) AND part_group IN ('SERVICE BRAKES','PARKING BRAKE','WHEELS','TIRES','SERVICE BRAKES, AIR','SERVICE BRAKES, HYDRAULIC')")[0][0]
    assert wf["n"] == only


def test_explore(client):
    j = client.get("/api/explore/SUV").json()
    assert 0 < len(j) <= 6 and {"make", "family", "complaints", "make_name"} <= set(j[0])
    assert [x["complaints"] for x in j] == sorted((x["complaints"] for x in j), reverse=True)
    assert client.get("/api/explore/Spaceship").status_code == 404


def test_index_and_static(client):
    assert client.get("/").status_code == 200


def test_family_without_model_year_404(client, path):
    con = db.connect(path)
    con.execute("UPDATE complaints SET model_year = NULL WHERE family = 'Accord'")
    con.close()
    r = client.get(url("HONDA", "Accord", 2018))
    assert r.status_code == 404 and r.json()["code"] == "not_found"


def test_huge_offset_is_not_a_crash(client):
    r = client.get(url("HONDA", "Accord", 2018, "/reports?offset=99999999999999999999"))
    assert r.status_code == 422 and r.json()["code"] == "bad_input"


def test_studio_shows_the_messy_file_and_the_database(client, path):
    from autosignal.pipeline.columns import COLUMNS
    j = client.get("/api/pipeline/log").json()
    raw = j["raw_lines"]
    assert len(raw) == 3 and all(line.count("\t") == len(COLUMNS) - 1 for line in raw)  # every column, exactly as in the file
    assert raw == open("data/reference/demo_rows.tsv", encoding="utf-8").read().splitlines()[:3]
    assert j["columns"]["complaints"][:3] == ["odino", "make", "model_raw"] and len(j["columns"]["complaints"]) == 21
    assert set(j["columns"]) == set(j["tables"])
    rows = j["sample"]
    assert len(rows) == 3 and list(rows[0]) == j["columns"]["complaints"]
    stored = {r[0] for r in sql(path, "SELECT odino FROM complaints")}
    assert {r["odino"] for r in rows} <= stored and len({r["odino"] for r in rows}) == 3
    assert all(len(r["text"] or "") <= 81 for r in rows)  # long texts are cut
