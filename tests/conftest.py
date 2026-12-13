import shutil

import pytest
from fastapi.testclient import TestClient

from autosignal import db
from autosignal.api import create_app
from autosignal.pipeline import runner

FIXTURE = "tests/fixtures/sample_raw.tsv"


@pytest.fixture(scope="session")
def template_db(tmp_path_factory):
    d = tmp_path_factory.mktemp("tpl")
    mp = pytest.MonkeyPatch()
    mp.setattr(runner, "render_outputs", lambda *a, **k: None)  # charts are not under test here
    try:
        runner.run_pipeline(FIXTURE, db_path=d / "tpl.db", out_root=d / "out")
    finally:
        mp.undo()
    return d / "tpl.db"


@pytest.fixture
def path(tmp_path, template_db):
    p = tmp_path / "a.db"
    shutil.copy(template_db, p)
    return p


@pytest.fixture
def client(path):
    with TestClient(create_app(path)) as c:
        yield c


def sql(path, query, *args):
    con = db.connect(path)
    try:
        return [tuple(r) for r in con.execute(query, args)]
    finally:
        con.close()


@pytest.fixture(autouse=True)
def no_real_files(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "ROOT", tmp_path / "root")  # an import writes data/clean/ below ROOT; never the real one in tests
