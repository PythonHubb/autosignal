"""The real raw file through the API: run, follow, import, import again. Slow (a few minutes); run with `pytest -m slow`."""
import pytest
from fastapi.testclient import TestClient

from autosignal import jobs
from autosignal.api import create_app
from autosignal.config import FEATURED

from conftest import sql


def finish(c, path):
    r = c.post(path)
    assert r.status_code == 202
    assert jobs.join(900)
    status = c.get("/api/pipeline/status").json()
    assert status["state"] == "done", status
    return status


@pytest.mark.slow
def test_real_file_run_follow_import_import_again(tmp_path):
    db_path = tmp_path / "real.db"
    make, family, year = FEATURED
    with TestClient(create_app(db_path, out_root=tmp_path / "out")) as c:
        assert c.get("/api/report/X/Y/2018").json()["code"] == "first_run"

        finish(c, "/api/pipeline/run")
        total = sql(db_path, "SELECT COUNT(*) FROM complaints")[0][0]
        log = c.get("/api/pipeline/log").json()
        assert log["funnel"][-1]["n"] == log["tables"]["complaints"] == total
        assert sql(db_path, "SELECT MAX(received_date) FROM complaints")[0][0] <= "2023-12-31"
        car = f"/api/report/{make}/{family}/{year}"
        assert c.get(car).json()["complaints"] == sql(db_path, "SELECT COUNT(*) FROM complaints WHERE make=? AND family=? AND model_year=?", make, family, year)[0][0]

        assert c.put("/api/follows", json={"make": make, "family": family, "year": year, "following": True}).status_code == 200
        added = finish(c, "/api/import")["added"]
        assert added == sql(db_path, "SELECT COUNT(*) FROM complaints WHERE source_run IN (SELECT run_id FROM imports)")[0][0] > 0
        assert sql(db_path, "SELECT COUNT(*) FROM complaints")[0][0] == total + added
        new = sql(db_path, "SELECT COUNT(*) FROM complaints WHERE source_run IN (SELECT run_id FROM imports) AND make=? AND family=? AND model_year=?", make, family, year)[0][0]
        assert c.get("/api/follows").json()["items"][0]["new"] == new
        assert [n["new_count"] for n in c.get("/api/notifications").json()["items"]] == [new]
        assert c.get(car).json()["complaints"] == sql(db_path, "SELECT COUNT(*) FROM complaints WHERE make=? AND family=? AND model_year=?", make, family, year)[0][0]

        assert finish(c, "/api/import")["added"] == 0
        assert sql(db_path, "SELECT COUNT(*) FROM complaints")[0][0] == total + added
        assert len(c.get("/api/notifications").json()["items"]) == 1
