import re
import struct

import pytest

from autosignal import db
from autosignal.pipeline import charts, report, runner

FIXTURE = "tests/fixtures/sample_raw.tsv"
NAMES = ["product_types", "rows", "miles", "fail_years", "families", "age_miles"]


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    root = tmp_path_factory.mktemp("built")
    path = root / "a.db"
    run_id = runner.run_pipeline(source=FIXTURE, db_path=path, out_root=root / "out")
    return run_id, path, root / "out"


def test_report_has_12_sections(built):
    text = (built[2] / "CLEANING_REPORT.md").read_text(encoding="utf-8")
    assert [int(n) for n in re.findall(r"^## Step (\d+):", text, re.M)] == list(range(1, 13))
    for part in ("Checked by hand", "Honesty note", "Reported by owners, not confirmed defects", "2020 to 2024"):
        assert part in text
    assert "\u2014" not in text and not re.search(r"generated\s+by", text, re.I) and "AI" not in text.split()


def test_report_numbers_match_log(built):
    run_id, path, out = built
    text = (out / "CLEANING_REPORT.md").read_text(encoding="utf-8")
    con = db.connect(path)
    rows = con.execute("SELECT step, rows_in, rows_out FROM cleaning_log WHERE run_id = ?", (run_id,)).fetchall()
    con.close()
    assert len(rows) == 12
    for r in rows:
        assert f"{r['rows_out']:,}" in text and f"{r['rows_in']:,}" in text
    assert "418,885" not in text  # no figure copied from the mockup


def test_charts_written(built):
    out = built[2]
    for n in NAMES:
        for p in (out / "docs/cleaning" / f"{n}.png", out / "app/static/img/charts" / f"{n}_dark.png", out / "app/static/img/charts" / f"{n}_light.png"):
            data = p.read_bytes()
            assert data[:8] == b"\x89PNG\r\n\x1a\n" and struct.unpack(">I", data[16:20])[0] == 1440
    assert set(charts.CHART_OF.values()) == set(NAMES)


def test_render_is_idempotent(built, tmp_path):
    run_id, path, out = built
    con = db.connect(path)
    runner.render_outputs(con, run_id, tmp_path)
    con.close()
    files = [p.relative_to(out) for p in out.rglob("*") if p.is_file() and p.suffix not in ("", ".parquet")]
    assert len(files) == 19  # six charts, three files each, and the report
    for f in files:
        assert (out / f).read_bytes() == (tmp_path / f).read_bytes(), f


def test_text_handles_zero_counts():
    zero = {"rows_in": 0, "rows_out": 0, "values_changed": 0, "counts": {}}
    for n in range(1, 13):
        s = report.found(n, zero)
        assert s and "None" not in s and "\u2014" not in s
        a, unit = report.headline(n, zero)
        assert isinstance(a, int) and unit
        assert set(report.STEP_TEXT[n]) == {"name", "why", "code", "plain_name", "plain"}
        ex = report.plain_example(n, {n: dict(zero, examples=[])})
        assert ex is None or (len(ex) == 4 and all(ex))


def test_plain_texts_hold_no_figure_from_a_run_and_no_jargon():
    for t in report.STEP_TEXT.values():
        for w in ("null", "regex", "dtype", "dataframe", "odino"):
            assert w not in (t["plain_name"] + t["plain"]).lower()
        assert not re.search(r"\d,\d|\d{5}", t["plain"])


def test_plain_examples_come_from_the_log():
    def ex(n, examples=(), counts=None, rin=10, rout=8):
        log = {n: {"rows_in": rin, "rows_out": rout, "counts": counts or {}, "examples": [list(e) for e in examples]}}
        return report.plain_example(n, log)
    assert ex(1, rin=1500, rout=1200) == ("In the file", "1,500 rows", "Kept", "1,200 rows")
    assert ex(2, [("ODINO 1: product type C, BRITAX B-SAFE", "removed (not a vehicle)")]) == ("Child seat", "BRITAX B-SAFE", "Now", "Removed")
    assert ex(3, [("ODINO 7: 3 rows", "1 complaint, 3 parts: A, B, C")]) == ("Complaint 7", "3 rows", "Now", "1 complaint naming 3 parts")
    assert ex(4, [("ODINO 9: MY HOOD", "removed, repeat of ODINO 8")]) == ("Complaint 9", "MY HOOD", "Now", "Removed, same as complaint 8")
    assert ex(5, [("ODINO 1: GMC GM, YEARTXT 9999", "empty"), ("ODINO 2: 2014 FORD FOCUS, MILES 0", "empty")]) == ("Mileage, 2014 FORD FOCUS", "0", "Now", "Not given")
    assert ex(5, [("ODINO 1: GMC GM, YEARTXT 9999", "empty")]) == ("Model year, GMC GM", "9999", "Now", "Not given")
    assert ex(6, [("ODINO 1: 2014 HYUNDAI AZERA, MILES 9848609", "empty")])[1] == "9,848,609"
    assert ex(7, [("ODINO 1: 2007 NISSAN FRONTIER, failed 1917-01-01", "failure date empty")]) == \
        ("Failure date, 2007 NISSAN FRONTIER", "1 January 1917", "Now", "Not given")
    assert ex(8, [("ODINO 1: STATE AE", "kept, military post"), ("ODINO 1: STATE NN", "empty")]) == ("State", "NN", "Now", "Not given")
    assert ex(9, [("STEERING ERRORS", "Steering errors")]) == ("Owner's text", "STEERING ERRORS", "Now", "Steering errors")
    assert ex(10, [("FORD F-250 SD", "F-250 Super Duty")], {"variants_bmw_3": {"328I": 5, "335I": 4, "M3": 2, "330I": 1}}) == \
        ("BMW model names", "328I, 335I, M3", "Now", "3 Series")
    assert ex(10, [("FORD F-250 SD", "F-250 Super Duty")]) == ("Model name", "FORD F-250 SD", "Now", "F-250 Super Duty")
    assert ex(11, [("ODINO 1: Oil smell", "3,000 miles"), ("ODINO 2: 12,000 miles on car", "12,000 miles")]) == \
        ("Mileage box", "Empty", "Now", "12,000 miles. The owner wrote “12,000 miles on car”")
    assert ex(11, [("ODINO 1: after 1000 miles", "1,000 miles kept, flagged ambiguous")]) is None
    log = {1: {"rows_in": 1500}, 12: {"rows_in": 8, "rows_out": 8, "counts": {"saved_complaints": 8}, "examples": []}}
    assert report.plain_example(12, log) == ("Rows in the raw file", "1,500", "Clean complaints saved", "8")


def test_markdown_escape():
    e = report.md_escape("a|b `c` <script> *x* [y]\nz")
    assert "|" not in e.replace("\\|", "") and "`" not in e and "<" not in e and "\n" not in e


def test_replace_retries_then_keeps_old(tmp_path, monkeypatch):
    path = tmp_path / "a.db"
    out = tmp_path / "out"
    out.mkdir()
    (out / "CLEANING_REPORT.md").write_text("old")
    real, calls = runner.os.replace, {"n": 0}

    def flaky(src, dst):
        if str(dst).endswith("CLEANING_REPORT.md"):
            raise PermissionError("in use")
        if str(dst).endswith("rows.png") and calls["n"] < 2:  # transient lock
            calls["n"] += 1
            raise PermissionError("in use")
        return real(src, dst)

    monkeypatch.setattr(runner.os, "replace", flaky)
    monkeypatch.setattr(runner.time, "sleep", lambda s: None)
    run_id = runner.run_pipeline(source=FIXTURE, db_path=path, out_root=out)  # must not raise
    assert run_id and (out / "CLEANING_REPORT.md").read_text() == "old"
    assert (out / "docs/cleaning/rows.png").exists() and calls["n"] == 2
    con = db.connect(path)
    assert con.execute("SELECT COUNT(*) FROM complaints").fetchone()[0] > 0
    con.close()


def test_zero_clauses_skipped_and_wording():
    e = {"rows_in": 9, "rows_out": 9, "values_changed": 3, "counts": {"fail_before_model_year": 3, "fail_min": "1917-01-01"}}
    s = report.found(7, e)
    assert s == "3 failure dates are more than a year before the car's model year (the earliest is 1917-01-01)."
    assert report.headline(12, e) == (4, "tables written")
    assert "0 " not in report.found(5, {"counts": {"year_9999": 2}}).replace("2 model", "")


def test_report_opens_with_fixes_at_a_glance(built):
    from autosignal import queries
    run_id, path, out = built
    text = (out / "CLEANING_REPORT.md").read_text(encoding="utf-8")
    con = db.connect(path)
    log = charts.load_log(con, run_id)
    fixes = report.fixes(log)
    studio = queries.pipeline_log(con, out / "app" / "static")
    con.close()
    glance = text[text.index("## Fixes at a glance"):text.index("## Step 1:")]
    rows = re.findall(r"^\| (\d+) \| [^|]+ \| [^|]+ \| [^|]+ \| ([\d,]+) \| (\d+) \|$", glance, re.M)
    assert len(fixes) >= 15 and [int(r[0]) for r in rows] == list(range(1, len(fixes) + 1))
    assert [r[1] for r in rows] == [f"{f['n']:,}" for f in fixes] and all(f["n"] > 0 for f in fixes)
    assert [int(r[2]) for r in rows] == sorted(int(r[2]) for r in rows)  # in step order
    assert studio["fixes"] == len(fixes)
    nuances = text[text.index("## Nuances"):]
    for part in ("stays missing", "becomes 0", "no unit", "placeholder", "military post", "possible repeat"):
        assert part in nuances.lower(), part


def test_fixes_leave_out_what_did_not_happen():
    log = {n: {"rows_in": 10, "rows_out": 10, "values_changed": 0, "counts": {}} for n in range(1, 13)}
    log[5]["counts"] = {"year_9999": 3}
    assert [f["step"] for f in report.fixes(log) if f["n"]] == [1, 5, 5]  # no header row, text to numbers, 9999


def test_every_chart_says_why_and_what_it_shows(built):
    run_id, path, out = built
    text = (out / "CLEANING_REPORT.md").read_text(encoding="utf-8")
    for name in NAMES:
        after = text[text.index(f"(docs/cleaning/{name}.png)"):]
        why, what = after.index("**Why this chart.**"), after.index("**What it shows.**")
        assert why < what < after.index("## ")
    assert "hexbin" in text[text.index("(docs/cleaning/age_miles.png)"):].lower()


def test_age_and_mileage_counted_in_step_11(built):
    run_id, path, out = built
    con = db.connect(path)
    c = charts.load_log(con, run_id)[11]["counts"]
    n = con.execute("""SELECT COUNT(*) FROM complaints WHERE fail_date IS NOT NULL AND model_year IS NOT NULL
        AND (CASE WHEN miles_flag IS NULL THEN COALESCE(miles, miles_text) END) IS NOT NULL""").fetchone()[0]
    con.close()
    assert c["age_miles_points"] == n > 0 and c["age_median"] >= 0 and c["miles_median"] > 0


def test_worker_processes_draw_the_same_charts(built, tmp_path):
    from autosignal.pipeline import parallel
    run_id, path, out = built
    con = db.connect(path)
    parallel.start()
    try:
        made = charts.render_all(con, tmp_path, run_id)
    finally:
        parallel.stop()
        con.close()
    assert sorted(made) == sorted(NAMES)
    for p in (q for paths in made.values() for q in paths):
        assert p.read_bytes() == (out / p.relative_to(tmp_path)).read_bytes(), p


def test_hexbin_points_from_memory_match_the_database(built):
    import pandas as pd
    run_id, path, _ = built
    con = db.connect(path)
    try:
        stored = pd.read_sql_query("SELECT * FROM complaints WHERE source_run = ? ORDER BY rowid", con, params=(run_id,),
                                   dtype={"model_year": "Int64", "miles": "Int64", "miles_text": "Int64"})
        want = charts.age_miles_points(con, run_id)
    finally:
        con.close()
    got = charts.points_of(stored)
    assert len(got) == len(want) > 0
    assert got["age"].tolist() == want["age"].tolist() and got["miles"].tolist() == want["miles"].astype(float).tolist()
