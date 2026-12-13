"""Check that two pipeline runs give exactly the same result, and show how long each step took.

    python tools/check_run.py run OUT_DIR [SOURCE]    run the pipeline on the real file (or SOURCE) into OUT_DIR (a new folder)
    python tools/check_run.py import BASE_DIR OUT_DIR [SOURCE]    import into a copy of BASE_DIR's database (one followed car)
    python tools/check_run.py compare DIR_A DIR_B     compare two such runs; exits 1 on any difference

Compared: the cleaning log rows of every run, every row of every base table in stored order, CLEANING_REPORT.md and the charts.
Only dates, times and the run id may differ.
"""
import hashlib
import re
import shutil
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
TABLES = ("complaints", "complaint_parts", "symptom_tags")


def run(out: Path, source=None) -> None:
    from autosignal.config import RAW_ZIP
    from autosignal.pipeline import runner
    out.mkdir(parents=True)
    t = time.perf_counter()
    runner.run_pipeline(source or RAW_ZIP, db_path=out / "a.db", out_root=out / "files", run_id="check000")
    print(f"whole run: {time.perf_counter() - t:.1f} s, database {(out / 'a.db').stat().st_size / 1e6:.0f} MB")


def run_import(base: Path, out: Path, source=None) -> None:
    from autosignal.config import FEATURED, RAW_ZIP
    from autosignal.pipeline import runner
    out.mkdir(parents=True)
    shutil.copy(base / "a.db", out / "a.db")
    pq = Path("data", "clean", "complaints.parquet")
    (out / "files" / pq).parent.mkdir(parents=True)
    shutil.copy(base / "files" / pq, out / "files" / pq)  # the base run's file, as the app keeps it next to the database
    con = sqlite3.connect(out / "a.db")
    con.execute("INSERT INTO follows VALUES (?, ?, ?, '2026-01-01T00:00:00')", FEATURED)  # so the import also writes a notification
    con.commit()
    con.close()
    t = time.perf_counter()
    runner.run_import(source or RAW_ZIP, db_path=out / "a.db", run_id="check001", out_root=out / "files")
    print(f"whole import: {time.perf_counter() - t:.1f} s, database {(out / 'a.db').stat().st_size / 1e6:.0f} MB")


def facts(d: Path) -> dict:
    con = sqlite3.connect(f"file:{(d / 'a.db').as_posix()}?mode=ro", uri=True)
    con.text_factory = bytes  # compare what is stored, byte for byte
    out = {}
    for t in TABLES:
        h, n = hashlib.sha256(), 0
        for r in con.execute(f"SELECT * FROM {t} ORDER BY rowid"):
            h.update(repr(r).encode())
            n += 1
        out[f"{t} ({n:,} rows)"] = h.hexdigest()
    for r in con.execute("SELECT run_kind, step, name, rows_in, rows_out, values_changed, examples_json, status, error, counts_json FROM cleaning_log ORDER BY rowid"):
        out[f"log {r[0]} step {r[1]}"] = r[2:]
    out["follows, imports, notifications"] = [con.execute(f"SELECT COUNT(*) FROM {t}").fetchone() for t in ("follows", "imports", "notifications")]
    out["notifications"] = con.execute("SELECT make, family, model_year, new_count, top_part FROM notifications ORDER BY id").fetchall()
    out["indexes"] = sorted(con.execute("SELECT sql FROM sqlite_master WHERE type = 'index' AND sql IS NOT NULL"))
    con.close()
    for f in sorted((d / "files").rglob("*")):
        if f.name == "CLEANING_REPORT.md":
            out["CLEANING_REPORT.md"] = re.sub(r"(?m)^- \*\*Run:\*\*.*$", "", f.read_text(encoding="utf-8"))
        elif f.is_file():
            out[f.relative_to(d / "files").as_posix()] = hashlib.sha256(f.read_bytes()).hexdigest()
    return out


def seconds(d: Path) -> dict:
    con = sqlite3.connect(f"file:{(d / 'a.db').as_posix()}?mode=ro", uri=True)
    rows = con.execute("SELECT run_kind, step, name, started_at, finished_at FROM cleaning_log ORDER BY rowid").fetchall()
    con.close()
    return {f"{k} {n}. {name}": (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds() for k, n, name, a, b in rows}


def compare(a: Path, b: Path) -> bool:
    fa, fb, ta, tb = facts(a), facts(b), seconds(a), seconds(b)
    for k in ta:
        print(f"{k:<44}{ta[k]:>8.1f} s {tb.get(k, 0):>8.1f} s")
    print(f"{'Total':<44}{sum(ta.values()):>8.1f} s {sum(tb.values()):>8.1f} s")
    bad = [k for k in fa.keys() | fb.keys() if fa.get(k) != fb.get(k)]
    for k in sorted(bad):
        print(f"DIFFERENT {k}\n  {str(fa.get(k))[:400]}\n  {str(fb.get(k))[:400]}")
    print("IDENTICAL" if not bad else f"{len(bad)} differences", f"({len(fa)} things compared)")
    return not bad


if __name__ == "__main__":
    if sys.argv[1:2] == ["run"] and len(sys.argv) in (3, 4):
        run(Path(sys.argv[2]), *sys.argv[3:])
    elif sys.argv[1:2] == ["import"] and len(sys.argv) in (4, 5):
        run_import(Path(sys.argv[2]), Path(sys.argv[3]), *sys.argv[4:])
    elif sys.argv[1:2] == ["compare"] and len(sys.argv) == 4:
        sys.exit(0 if compare(Path(sys.argv[2]), Path(sys.argv[3])) else 1)
    else:
        sys.exit(__doc__)
