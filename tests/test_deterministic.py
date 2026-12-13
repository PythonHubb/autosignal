import os
import shutil
import sqlite3
import subprocess
import sys

FIXTURE = "tests/fixtures/sample_raw.tsv"


def check(*args, **env):
    return subprocess.run([sys.executable, "tools/check_run.py", *map(str, args)], env={**os.environ, **env}, capture_output=True, text=True)


def test_two_runs_give_the_same_log_tables_and_report(tmp_path):
    for name, seed in (("a", "1"), ("b", "2")):  # another hash seed: sets iterate in another order, as in another process
        r = check("run", tmp_path / name, FIXTURE, PYTHONHASHSEED=seed)
        assert r.returncode == 0, r.stderr
    r = check("compare", tmp_path / "a", tmp_path / "b")
    assert r.returncode == 0 and "IDENTICAL" in r.stdout, r.stdout + r.stderr


def test_the_check_sees_a_difference(tmp_path):
    assert check("run", tmp_path / "a", FIXTURE).returncode == 0
    shutil.copytree(tmp_path / "a", tmp_path / "b")
    con = sqlite3.connect(tmp_path / "b" / "a.db")
    con.execute("UPDATE complaints SET miles = 1 WHERE rowid = 5")
    con.commit()
    con.close()
    r = check("compare", tmp_path / "a", tmp_path / "b")
    assert r.returncode == 1 and "DIFFERENT complaints" in r.stdout
