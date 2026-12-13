"""A finished run takes the place of the old database file: nothing is lost, and nobody reads half a database."""
import sqlite3
import threading
import time

import pytest

from autosignal import db
from autosignal.pipeline import runner

from conftest import FIXTURE, sql


@pytest.fixture(autouse=True)
def no_charts(monkeypatch):
    monkeypatch.setattr(runner, "render_outputs", lambda *a, **k: None)


def run(path, tmp_path, **kw):
    return runner.run_pipeline(FIXTURE, db_path=path, out_root=tmp_path / "out", **kw)


def test_a_car_followed_during_the_run_is_kept(path, tmp_path):
    def follow(step):
        if step.number == 11:
            sql(path, "INSERT INTO follows VALUES ('HONDA','Accord',2018,'t')")
    run_id = run(path, tmp_path, on_step=follow)
    assert sql(path, "SELECT make, family FROM follows") == [("HONDA", "Accord")]
    assert sql(path, "SELECT DISTINCT run_id FROM cleaning_log") == [(run_id,)]


def test_the_swap_waits_for_an_open_connection(path, tmp_path):
    con, late = db.connect(path), []
    def release():
        time.sleep(0.5)
        late.append(con.execute("SELECT COUNT(*) FROM complaints").fetchone()[0])  # still the old file, still whole
        con.close()
    new = tmp_path / "n.db"
    db.new_file(new).close()
    t = threading.Thread(target=lambda: (time.sleep(0.1), db.swap(new, path)))
    # the connection is used in the thread that opened it, so the swap gets the other one
    t.start()
    release()
    t.join(10)
    assert not t.is_alive() and late[0] > 0
    assert sql(path, "SELECT COUNT(*) FROM complaints") == [(0,)]  # now the new, empty one


def test_reading_goes_on_during_runs(path, tmp_path):
    seen, stop = set(), threading.Event()
    def read():
        while not stop.is_set():
            try:
                seen.add(sql(path, "SELECT COUNT(*) FROM complaints")[0][0])
            except Exception as e:
                seen.add(repr(e))
    n = sql(path, "SELECT COUNT(*) FROM complaints")[0][0]
    readers = [threading.Thread(target=read) for _ in range(3)]
    [t.start() for t in readers]
    try:
        for _ in range(3):
            run(path, tmp_path)
    finally:
        stop.set()
        [t.join(10) for t in readers]
    assert seen == {n}


def test_a_database_held_by_another_program_gives_a_plain_error(path, tmp_path, monkeypatch):
    monkeypatch.setattr(db, "WAIT", 0.3)
    before = sql(path, "SELECT run_id, COUNT(*) FROM cleaning_log")
    other = sqlite3.connect(path)  # not counted: as another program
    other.execute("BEGIN")
    other.execute("SELECT COUNT(*) FROM complaints").fetchone()
    try:
        with pytest.raises(runner.PipelineError) as e:
            run(path, tmp_path)
    finally:
        other.close()
    assert e.value.step == 12 and "open in another program" in str(e.value)
    assert sql(path, "SELECT run_id, COUNT(*) FROM cleaning_log WHERE status = 'ok'") == before
    assert sql(path, "SELECT status FROM cleaning_log WHERE status = 'error'") == [("error",)]
    assert not (path.parent / f"{path.name}.new").exists()
