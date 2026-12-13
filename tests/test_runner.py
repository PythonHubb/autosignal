import sqlite3
from pathlib import Path

import pytest

from autosignal import db
from autosignal.pipeline import runner, steps

FIXTURE = "tests/fixtures/sample_raw.tsv"


@pytest.fixture(autouse=True)
def no_charts(monkeypatch):
    monkeypatch.setattr(runner, "render_outputs", lambda *a, **k: None)  # charts are tested in test_report_md and the real run


@pytest.fixture
def env(tmp_path):
    return {"source": FIXTURE, "db_path": tmp_path / "a.db"}, tmp_path / "out"


def base(env, **kw):
    e, out = env
    return runner.run_pipeline(**e, out_root=out, **kw)


def imp(env, **kw):
    return runner.run_import(**env[0], **kw)


def q(env, sql, *args):
    con = db.connect(env[0]["db_path"])
    try:
        return [tuple(r) for r in con.execute(sql, args)]
    finally:
        con.close()


def test_run_creates_tables_and_log(env):
    seen = []
    run_id = base(env, on_step=seen.append)
    assert [r.number for r in seen] == list(range(1, 13))
    log = q(env, "SELECT step, run_kind, status, run_id FROM cleaning_log ORDER BY step")
    assert [r[0] for r in log] == list(range(1, 13))
    assert {(r[1], r[2], r[3]) for r in log} == {("base", "ok", run_id)}
    n = q(env, "SELECT COUNT(*) FROM complaints")[0][0]
    assert n == seen[10].rows_out > 0 and seen[11].rows_out == n
    assert q(env, "SELECT COUNT(*) FROM complaints WHERE received_date > '2023-12-31' OR source_run != ?", run_id)[0][0] == 0
    # complaint 11292384 (Honda Accord 2018): raw model, normalised make, 0/1 flags, ISO dates, parts kept
    r = q(env, "SELECT make, model_raw, family, model_year, received_date, crash, fire, text_raw FROM complaints WHERE odino='11292384'")[0]
    assert r[:6] == ("HONDA", "ACCORD", "Accord", 2018, "2020-01-01", 0) and r[6] == 0 and r[7].startswith("DRIVING AT THE HIGHWAY")
    assert q(env, "SELECT COUNT(*) FROM complaint_parts WHERE odino='11292384'")[0][0] == 3
    assert q(env, "PRAGMA user_version") == [(db.VERSION,)]
    counts = q(env, "SELECT counts_json FROM cleaning_log WHERE step = 2")[0][0]
    assert "removed_by_prod_type" in counts and "notes" in counts


def test_parts_of_removed_repeats_not_saved(env):
    base(env)
    assert q(env, "SELECT COUNT(*) FROM complaint_parts WHERE odino NOT IN (SELECT odino FROM complaints)")[0][0] == 0
    assert q(env, "SELECT COUNT(*) FROM symptom_tags WHERE odino NOT IN (SELECT odino FROM complaints)")[0][0] == 0


def test_failed_run_keeps_old_data(env, monkeypatch):
    base(env)
    before = q(env, "SELECT COUNT(*) FROM complaints")[0][0]
    monkeypatch.setattr(steps, "clean_text", lambda *a, **k: 1 / 0)
    with pytest.raises(runner.PipelineError) as e:
        base(env)
    assert e.value.step == 9 and str(e.value).startswith("The pipeline stopped at step 9: ")
    assert q(env, "SELECT COUNT(*) FROM complaints")[0][0] == before
    err = q(env, "SELECT step, status, error FROM cleaning_log WHERE status = 'error'")
    assert err and err[0][0] == 9 and err[0][2].startswith("The pipeline stopped at step 9")
    assert q(env, "SELECT COUNT(*) FROM cleaning_log WHERE status = 'ok'")[0][0] == 12


def test_missing_file_is_plain(env, tmp_path):
    e, out = env
    with pytest.raises(runner.PipelineError) as ex:
        runner.run_pipeline(source=tmp_path / "nope.zip", db_path=e["db_path"], out_root=out)
    assert ex.value.step == 1 and str(ex.value).endswith("nope.zip was not found.")


def test_import_requires_base(env):
    with pytest.raises(runner.NoBaseError):
        imp(env)


def test_import_idempotent(env):
    base(env)
    n0 = q(env, "SELECT COUNT(*) FROM complaints")[0][0]
    run_id, added, _ = imp(env)
    assert added > 0 and q(env, "SELECT COUNT(*) FROM complaints")[0][0] == n0 + added
    assert q(env, "SELECT COUNT(*) FROM complaints WHERE received_date >= '2024-01-01'")[0][0] == added
    assert q(env, "SELECT received_to FROM imports") == [("2024-12-31",)]
    assert q(env, "SELECT COUNT(*) FROM cleaning_log WHERE run_kind = 'import'")[0][0] == 12
    _, again, _ = imp(env)
    assert again == 0 and q(env, "SELECT COUNT(*) FROM complaints")[0][0] == n0 + added


def edited(tmp_path, *changes):
    """The fixture plus copies of complaint 11292384 (Honda Accord 2018, three rows), each with some fields changed."""
    lines = Path(FIXTURE).read_text(encoding="utf-8").splitlines()
    for change in changes:
        for l in lines[:]:
            f = l.split("\t")
            if f[1] == "11292384":
                for k, v in change.items():
                    f[k] = v
                lines.append("\t".join(f))
    src = tmp_path / "plus.tsv"
    src.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return src


def test_import_twice_adds_nothing_and_notifies_nobody(env, tmp_path):
    late = {16: "20240301"}
    src = edited(tmp_path, {1: "99999991", 7: "19010101", **late}, {1: "99999992", 7: "19010101", **late},  # an impossible date, sent twice
                 {1: "99999993", 5: "9999", 19: "only in 2024", **late}, {1: "99999994", 5: "9999", 19: "only in 2024", **late},
                 {1: "99999995", 5: "", 19: "no year", **late}, {1: "99999996", 5: "", 19: "no year", **late},
                 {1: "99999997", 19: "DELETE VOQ", **late})
    env = ({**env[0], "source": src}, env[1])
    base(env)
    con = db.connect(env[0]["db_path"])
    con.execute("INSERT INTO follows VALUES ('HONDA','Accord',2018,'t')")
    con.close()
    _, added, _ = imp(env)
    stored = q(env, "SELECT * FROM complaints ORDER BY odino")
    assert added > 0 and len(q(env, "SELECT * FROM notifications")) == 1
    assert [r[0] for r in q(env, "SELECT odino FROM complaints WHERE odino LIKE '9999999%' ORDER BY 1")] == ["99999991", "99999993", "99999995"]
    _, again, _ = imp(env)
    assert again == 0 and q(env, "SELECT * FROM complaints ORDER BY odino") == stored
    assert len(q(env, "SELECT * FROM notifications")) == 1


def test_import_flags_possible_repeats_of_stored_complaints(env, tmp_path):
    env = ({**env[0], "source": edited(tmp_path, {1: "99999991", 7: "20240105", 16: "20240301"})}, env[1])
    base(env)
    imp(env)
    assert q(env, "SELECT possible_repeat_of FROM complaints WHERE odino = '99999991'") == [("11292384",)]


def test_version_1_database_keeps_its_data(env):
    base(env)
    con = db.connect(env[0]["db_path"])
    con.execute("ALTER TABLE complaints DROP COLUMN possible_repeat_of")
    con.execute("INSERT INTO follows VALUES ('HONDA','Accord',2018,'t')")
    con.execute("PRAGMA user_version = 1")
    con.close()
    n = q(env, "SELECT COUNT(*) FROM complaints")
    db.ensure(env[0]["db_path"])
    assert q(env, "SELECT COUNT(*) FROM complaints") == n and q(env, "PRAGMA user_version") == [(db.VERSION,)]
    assert q(env, "SELECT make FROM follows") == [("HONDA",)] and not q(env, "SELECT * FROM complaints WHERE possible_repeat_of IS NOT NULL")
    imp(env)


def test_import_makes_notifications_for_follows(env):
    base(env)
    con = db.connect(env[0]["db_path"])
    con.execute("INSERT INTO follows VALUES ('HONDA','Accord',2018,'t'), ('HONDA','Accord',1990,'t')")
    con.close()
    run_id, added, _ = imp(env)
    n = q(env, "SELECT make, family, model_year, new_count, top_part FROM notifications")
    assert len(n) == 1 and n[0][:3] == ("HONDA", "Accord", 2018)
    new = q(env, "SELECT COUNT(*) FROM complaints WHERE source_run = ? AND make='HONDA' AND family='Accord' AND model_year=2018", run_id)[0][0]
    assert n[0][3] == new > 0 and n[0][4]


def test_repeat_of_base_complaint_dropped_on_import(env, tmp_path):
    lines = Path(FIXTURE).read_text(encoding="utf-8").splitlines()
    copies = []
    for l in lines:
        f = l.split("\t")
        if f[1] == "11292384":  # in the base, 3 rows
            f[1], f[16] = "99999991", "20240301"
            copies.append("\t".join(f))
    src = tmp_path / "plus.tsv"
    src.write_text("\n".join(lines + copies) + "\n", encoding="utf-8")
    e, out = env
    e = {**e, "source": src}
    runner.run_pipeline(**e, out_root=out)
    _, added, _ = runner.run_import(**e)
    assert added > 0
    assert q((e, out), "SELECT COUNT(*) FROM complaints WHERE odino = '99999991'")[0][0] == 0
    assert q((e, out), "SELECT COUNT(*) FROM complaint_parts WHERE odino = '99999991'")[0][0] == 0


def test_run_clears_imports_keeps_follows(env):
    base(env)
    con = db.connect(env[0]["db_path"])
    con.execute("INSERT INTO follows VALUES ('HONDA','Accord',2018,'t')")
    con.close()
    imp(env)
    assert q(env, "SELECT COUNT(*) FROM notifications")[0][0] == 1
    base(env)
    assert q(env, "SELECT COUNT(*) FROM notifications")[0][0] == 0
    assert q(env, "SELECT COUNT(*) FROM imports")[0][0] == 0
    assert q(env, "SELECT COUNT(*) FROM complaints WHERE received_date >= '2024-01-01'")[0][0] == 0
    assert q(env, "SELECT COUNT(*) FROM follows")[0][0] == 1
    assert q(env, "SELECT COUNT(*) FROM cleaning_log")[0][0] == 12


def test_stale_new_tables_dropped(env):
    db.ensure(env[0]["db_path"])
    con = db.connect(env[0]["db_path"])
    con.execute("CREATE TABLE complaints_new (junk TEXT)")
    con.execute("CREATE TABLE symptom_tags_new (junk TEXT)")
    con.close()
    base(env)
    names = {r[0] for r in q(env, "SELECT name FROM sqlite_master WHERE type='table'")}
    assert not any(n.endswith("_new") for n in names)
    assert q(env, "SELECT COUNT(*) FROM complaints")[0][0] > 0


def test_old_schema_version_reset(env):
    p = env[0]["db_path"]
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE old (x)")
    c.execute("PRAGMA user_version = 7")
    c.commit()
    c.close()
    base(env)
    names = {r[0] for r in q(env, "SELECT name FROM sqlite_master WHERE type='table'")}
    assert "old" not in names and q(env, "PRAGMA user_version") == [(db.VERSION,)]


def test_report_files_unchanged_when_charts_fail(env, monkeypatch):
    e, out = env
    out.mkdir()
    (out / "CLEANING_REPORT.md").write_text("old")
    monkeypatch.setattr(runner, "render_outputs", lambda *a: None)
    base(env)  # nothing rendered: the old file stays
    assert (out / "CLEANING_REPORT.md").read_text() == "old"

    def good(con, run_id, d, *a):
        (d / "CLEANING_REPORT.md").write_text("new")
        (d / "docs" / "cleaning").mkdir(parents=True)
        (d / "docs" / "cleaning" / "a.png").write_text("png")

    monkeypatch.setattr(runner, "render_outputs", good)
    base(env)
    assert (out / "CLEANING_REPORT.md").read_text() == "new" and (out / "docs" / "cleaning" / "a.png").read_text() == "png"

    def bad(con, run_id, d, *a):
        (d / "CLEANING_REPORT.md").write_text("half")
        raise RuntimeError("chart failed")

    monkeypatch.setattr(runner, "render_outputs", bad)
    before = q(env, "SELECT run_id FROM cleaning_log LIMIT 1")
    with pytest.raises(runner.PipelineError) as ex:
        base(env)
    assert ex.value.step == 12
    assert (out / "CLEANING_REPORT.md").read_text() == "new"
    assert q(env, "SELECT run_id FROM cleaning_log WHERE status='ok' LIMIT 1") == before
    assert [p.name for p in out.iterdir() if p.name.startswith(".")] == []  # temp folder removed


def test_step12_writes_the_cleaned_complaints_to_parquet(env):
    import pandas as pd
    e, out = env
    base(env)
    path = out / "data" / "clean" / "complaints.parquet"
    df = pd.read_parquet(path)
    assert len(df) == q(env, "SELECT COUNT(*) FROM complaints")[0][0]
    assert list(df.columns) == [r[1] for r in q(env, "PRAGMA table_info(complaints)")]
    assert df.loc[df["odino"] == "11292384", "model_year"].tolist() == [2018] and str(df["model_year"].dtype) == "Int64"
    imp(env, out_root=out)
    assert len(pd.read_parquet(path)) == q(env, "SELECT COUNT(*) FROM complaints")[0][0] > len(df)


@pytest.mark.parametrize("change", ["missing", "fewer rows", "other run"])
def test_import_reads_the_database_when_the_parquet_file_is_out_of_step(env, change):
    import pandas as pd
    e, out = env
    base(env)
    path = out / "data" / "clean" / "complaints.parquet"
    stored = pd.read_parquet(path)
    if change == "missing":
        path.unlink()
    elif change == "fewer rows":
        stored.iloc[:-1].to_parquet(path, index=False)
    else:
        stored.assign(source_run="another").to_parquet(path, index=False)
    imp(env, out_root=out)
    con = db.connect(e["db_path"])
    try:
        want = pd.read_sql_query("SELECT * FROM complaints", con, dtype=runner.WHOLE)
    finally:
        con.close()
    want = want.astype({c: "str" for c in want.columns if c not in runner.WHOLE})  # an all-empty column comes back from SQLite untyped
    pd.testing.assert_frame_equal(pd.read_parquet(path), want)


def test_a_parquet_file_that_cannot_be_replaced_after_the_commit_is_a_warning_and_the_next_import_mends_it(env, monkeypatch):
    import os
    import pandas as pd
    e, out = env
    base(env)
    con = db.connect(e["db_path"])
    con.execute("INSERT INTO follows SELECT DISTINCT make, family, model_year, 't' FROM complaints WHERE family IS NOT NULL AND model_year IS NOT NULL")
    con.close()
    path = out / "data" / "clean" / "complaints.parquet"
    n0, rows0 = q(env, "SELECT COUNT(*) FROM complaints")[0][0], len(pd.read_parquet(path))
    real = os.replace

    def locked(src, dst):
        if Path(dst) == path:
            raise PermissionError("the file is open in another program")
        return real(src, dst)

    monkeypatch.setattr(runner.os, "replace", locked)
    run_id, added, warning = imp(env, out_root=out)
    monkeypatch.setattr(runner.os, "replace", real)
    assert added > 0 and warning == runner.PARQUET_BEHIND
    assert q(env, "SELECT COUNT(*) FROM complaints")[0][0] == n0 + added and len(pd.read_parquet(path)) == rows0 == n0  # SQLite has them, Parquet is behind
    assert q(env, "SELECT status, error FROM cleaning_log WHERE run_id = ? AND step = 12", run_id) == [("ok", runner.PARQUET_BEHIND)]
    assert not path.with_suffix(".new").exists()
    notes = q(env, "SELECT COUNT(*) FROM notifications")[0][0]
    assert notes > 0

    _, again, warning = imp(env, out_root=out)
    assert again == 0 and warning is None and q(env, "SELECT COUNT(*) FROM notifications")[0][0] == notes
    con = db.connect(e["db_path"])
    try:
        want = pd.read_sql_query("SELECT * FROM complaints", con, dtype=runner.WHOLE)
    finally:
        con.close()
    want = want.astype({c: "str" for c in want.columns if c not in runner.WHOLE})
    pd.testing.assert_frame_equal(pd.read_parquet(path), want)
