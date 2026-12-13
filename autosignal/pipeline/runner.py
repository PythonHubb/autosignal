import json
import logging
import os
import shutil
import sqlite3
import tempfile
import time
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Callable

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from .. import db, queries
from ..config import BASE_WINDOW, DB_PATH, IMPORT_WINDOW, RAW_ZIP, ROOT
from . import charts, parallel, report, steps
from .steps import Ctx, StepResult

NAMES = [t["name"] for t in report.STEP_TEXT.values()]
LOG_INSERT = f"INSERT INTO cleaning_log VALUES ({','.join('?' * 13)})"
PARQUET_BEHIND = ("The 2024 archive was saved to the database, but the Parquet copy could not be updated. "
                  "Run the import again to bring it up to date.")
PARQUET = Path("data", "clean", "complaints.parquet")  # below out_root
WHOLE = {c: "Int64" for c in ("model_year", "miles", "miles_text", "crash", "fire", "injured", "deaths")}


class PipelineError(Exception):
    def __init__(self, step: int, reason: str):
        self.step, self.reason = step, reason
        super().__init__(f"The pipeline stopped at step {step}: {reason}")


class NoBaseError(Exception):
    def __init__(self):
        super().__init__("There is no base data yet. Run the pipeline first.")


def _end_step12(con) -> None:
    """Step 12 ends when the charts are drawn; the report, written right after, shows how long the run took."""
    con.execute("UPDATE cleaning_log SET finished_at = ? WHERE step = 12 AND finished_at IS NULL", (_now(),))


def render_outputs(con, run_id: str, out_dir: Path, points=None) -> None:
    """Write CLEANING_REPORT.md, docs/cleaning/* and app/static/img/charts/* below out_dir. points: see charts.render_all."""
    charts.render_all(con, out_dir, run_id, points)
    _end_step12(con)
    report.write_report(con, run_id, Path(out_dir) / "CLEANING_REPORT.md")


def write_parquet(frame: pd.DataFrame, path: Path, before: pa.Table | None = None) -> None:
    """Step 12: every cleaned complaint, also as Parquet, for reading only the columns and rows a question needs.
    frame: the complaints as saved; before: the stored file's rows, which an import's new complaints follow."""
    path.parent.mkdir(parents=True, exist_ok=True)
    frame = frame.astype({c: "Int64" if c in WHOLE else "str" for c in frame.columns})  # as the database gives them back
    if before is None:
        frame.to_parquet(path, index=False)
    else:
        new = pa.Table.from_pandas(frame, schema=before.schema, preserve_index=False)
        pq.write_table(pa.concat_tables([before, new]).combine_chunks(), path)  # one piece, as one frame gives: the same pages, the same bytes


def _stored_parquet(con, path: Path) -> pa.Table | None:
    """The Parquet file, if it holds exactly the stored complaints: the same ODINOs from the same runs in the same order.
    None when it is missing, unreadable or out of step, and the import reads the database instead."""
    try:
        t = pq.read_table(path)
    except (OSError, pa.ArrowException):
        return None
    cols = [r["name"] for r in con.execute("PRAGMA table_info(complaints)")]
    stored = con.execute("SELECT odino, source_run FROM complaints ORDER BY rowid").fetchall()
    same = t.schema.names == cols and t.num_rows == len(stored) and \
        t.column("odino").to_pylist() == [r[0] for r in stored] and t.column("source_run").to_pylist() == [r[1] for r in stored]
    return t if same else None


def _move_into_place(tmp: Path, out_root: Path) -> None:
    """After the commit. A file the browser holds open (Windows) is retried for about a second, then the old one stays."""
    for f in [p for p in tmp.rglob("*") if p.is_file()]:  # loop: the report and chart files
        dest = out_root / f.relative_to(tmp)
        dest.parent.mkdir(parents=True, exist_ok=True)
        for attempt in range(5):  # loop: retries
            try:
                os.replace(f, dest)
                break
            except OSError as e:
                if attempt == 4:
                    logging.getLogger(__name__).warning("kept the old %s: %s", dest.relative_to(out_root).as_posix(), e)
                else:
                    time.sleep(0.25)


def _now() -> str:
    return datetime.now().isoformat(timespec="milliseconds")


def _plain(step: int, e: Exception, source) -> PipelineError:
    try:
        shown = Path(source).resolve().relative_to(ROOT).as_posix()
    except ValueError:
        shown = str(source)
    if isinstance(e, FileNotFoundError):
        return PipelineError(step, f"{shown} was not found.")
    if step == 12 and isinstance(e, PermissionError):
        return PipelineError(step, "the database is open in another program. Close that program and run it again.")
    if isinstance(e, zipfile.BadZipFile):
        return PipelineError(step, f"{shown} is not a valid zip file.")
    return PipelineError(step, f"something went wrong ({type(e).__name__}: {e}).")


def new_run_id() -> str:
    return uuid.uuid4().hex[:8]


class _Run:
    """One run: runs steps, remembers the log rows (written to the database in step 12) and tells on_step."""

    def __init__(self, kind: str, on_step: Callable[[StepResult], None] | None, run_id: str | None = None):
        self.kind, self.on_step, self.id = kind, on_step, run_id or new_run_id()
        self.ctx, self.rows, self.step = Ctx(), [], 1

    def do(self, n, fn, *args):
        self.step = n
        before, t0 = set(self.ctx.counts), _now()
        out = fn(*args)
        self.record(before, t0)
        return out

    def record(self, before, t0, notify=True):
        r = self.ctx.log[-1]
        counts = {k: v for k, v in self.ctx.counts.items() if k not in before} | {"notes": r.notes}
        self.rows.append((self.id, self.kind, r.number, r.name, r.rows_in, r.rows_out, r.values_changed,
                          json.dumps(r.examples), t0, _now(), "ok", None, json.dumps(counts, default=str)))
        if notify and self.on_step:
            self.on_step(r)
        return r

    def fail(self, db_path, err: PipelineError, t0):
        """The error row goes in by itself, after any rollback."""
        try:
            con = db.connect(db_path)
            try:
                con.execute(LOG_INSERT,
                            (self.id, self.kind, err.step, NAMES[err.step - 1], None, None, None, None, t0, _now(), "error", str(err), None))
            finally:
                con.close()
        except Exception:
            logging.getLogger(__name__).warning("the error could not be written to the cleaning log", exc_info=True)


def _clean(run: _Run, source, window, skip=None):
    """Steps 1 to 11. skip(complaints, parts, ctx) is the import's look into the database: it returns
    the complaints that are not stored yet, and what remove_repeats needs to know about the stored ones."""
    ctx = run.ctx
    df = run.do(1, steps.read_raw, source, window, ctx)
    df = run.do(2, steps.keep_vehicles, df, ctx)
    c, parts = run.do(3, steps.one_row_per_complaint, df, ctx)
    del df
    if len(c) >= parallel.SMALL:
        parallel.start()  # ready by step 9; started once the raw rows are freed, for memory

    def repeats(c):
        c, *stored = skip(c, parts, ctx) if skip else (c,)
        return steps.remove_repeats(c, parts, ctx, *stored)

    c = run.do(4, repeats, c)
    c = run.do(5, steps.disguised_missing, c, ctx)
    c = run.do(6, steps.impossible_numbers, c, ctx)
    c = run.do(7, steps.impossible_dates, c, ctx)
    c = run.do(8, steps.place_codes, c, ctx)
    c = run.do(9, steps.clean_text, c, ctx)
    c = run.do(10, steps.unify_models, c, ctx)
    c, tags = run.do(11, steps.read_text, c, ctx)
    parts = parts[parts["odino"].isin(c["ODINO"])]  # parts of removed repeats are not saved
    return c, parts, tags


def _values(frame: pd.DataFrame) -> list[list]:
    """The rows as lists of Python values, None where a value is missing."""
    a = frame.astype(object).to_numpy()
    a[pd.isna(a)] = None
    return a.tolist()


def _rows(c, parts, tags, run_id):
    """The complaints as a table, then the rows of the three data tables."""
    day = lambda s: s.dt.strftime("%Y-%m-%d")
    flag = lambda s: (s == "Y").astype(int)
    complaints = pd.DataFrame({
        "odino": c["ODINO"], "make": c["MAKETXT"], "model_raw": c["MODELTXT"], "family": c["family"], "body_type": c["body_type"],
        "model_year": c["YEARTXT"], "fail_date": day(c["FAILDATE"]), "received_date": day(c["LDATE"]), "miles": c["MILES"],
        "miles_text": c["miles_text"], "miles_flag": c["miles_flag"], "crash": flag(c["CRASH"]), "fire": flag(c["FIRE"]),
        "injured": c["INJURED"], "deaths": c["DEATHS"], "state": c["STATE"], "text": c["text"], "text_raw": c["text_raw"],
        "text_flag": c["text_flag"], "source_run": run_id, "possible_repeat_of": c["possible_repeat_of"]})
    return complaints, _values(complaints), _values(parts[["odino", "part_raw", "part_group"]]), _values(tags[["odino", "sign"]])


def _insert(con, complaints, parts, tags):
    for table, width, rows in (("complaints", 21, complaints), ("complaint_parts", 3, parts), ("symptom_tags", 2, tags)):  # loop: the three tables
        con.executemany(f"INSERT INTO {table} VALUES ({','.join('?' * width)})", rows)


def _step12(run, c, parts, tags, t0, before):
    run.ctx.counts.update(saved_complaints=len(c), saved_parts=len(parts), saved_tags=len(tags))
    run.ctx.log.append(StepResult(12, NAMES[11], len(c), len(c), 0, [],
                                  f"{len(c):,} complaints, {len(parts):,} parts and {len(tags):,} signs saved"))
    return run.record(before, t0, notify=False)


def _draw(run, con, tmp, complaints) -> list[tuple]:
    """The report and the charts, drawn from a copy of the log (the charts in the worker processes) while SQLite builds the indexes
    and the Parquet file is written, each in a thread of its own. Returns the log."""
    log = sqlite3.connect(":memory:")
    try:
        log.execute(f"CREATE TABLE cleaning_log ({db.BASE_TABLES['cleaning_log']})")
        log.executemany(LOG_INSERT, run.rows)
        log.execute("UPDATE cleaning_log SET finished_at = NULL WHERE step = 12")  # not finished yet
        points = charts.points_of(complaints)
        with ThreadPoolExecutor(2) as pool:
            indexes = pool.submit(db.create_indexes, con)
            parquet = pool.submit(write_parquet, complaints, tmp / PARQUET)
            render_outputs(log, run.id, tmp, points)
            indexes.result()
            parquet.result()
        _end_step12(log)
        return log.execute("SELECT * FROM cleaning_log ORDER BY step").fetchall()
    finally:
        log.close()


def run_pipeline(source: Path = RAW_ZIP, on_step=None, db_path: Path = DB_PATH, out_root: Path = ROOT,
                 run_id: str | None = None) -> str:
    """Rebuild the base (BASE_WINDOW) from scratch in a new database file. It takes the place of the old one only if every step
    and the report files succeed."""
    db.ensure(db_path)
    run, con, tmp, t0, new = _Run("base", on_step, run_id), None, None, _now(), Path(f"{db_path}.new")
    try:
        c, parts, tags = _clean(run, source, BASE_WINDOW)
        run.step, t0, before = 12, _now(), set(run.ctx.counts)
        con = db.new_file(new)
        complaints, *rows = _rows(c, parts, tags, run.id)
        con.execute("BEGIN")
        _insert(con, *rows)
        con.execute("COMMIT")
        r12 = _step12(run, c, parts, tags, t0, before)
        out_root = Path(out_root)
        out_root.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkdtemp(prefix=".render-", dir=out_root))
        log = _draw(run, con, tmp, complaints)
        con.execute("BEGIN")
        con.executemany(LOG_INSERT, log)
        con.execute("COMMIT")
        con.close()
        db.swap(new, db_path)
        _move_into_place(tmp, out_root)
    except Exception as e:
        err = e if isinstance(e, PipelineError) else _plain(run.step, e, source)
        run.fail(db_path, err, t0)
        raise err from e
    finally:
        parallel.stop()
        if con:
            con.close()
        db.remove(new)
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    if on_step:
        on_step(r12)
    return run.id


def _skip_existing(con):
    """Import step 4: drop ODINOs already stored, and compare the rest with the stored complaints."""

    def skip(c, parts, ctx):
        have = pd.read_sql_query("SELECT odino FROM complaints", con)["odino"]
        gone = c["ODINO"].isin(have)
        ctx.counts["odino_already_present"] = int(gone.sum())
        c = c[~gone]
        # The database holds cleaned years and dates, so the new ones are cleaned (steps 5 and 7) before they are compared.
        clean = steps.impossible_dates(steps.disguised_missing(c, Ctx()), Ctx())
        year = lambda s: s.astype(object).where(s.notna(), "").astype(str)
        new = pd.DataFrame({"odino": clean["ODINO"], "day": clean["FAILDATE"].dt.strftime("%Y-%m-%d").fillna(""),
                            "key": steps.repeat_keys(clean["CDESCR"], clean["MAKETXT"], clean["MODELTXT"], year(clean["YEARTXT"]))})
        old = pd.read_sql_query("SELECT odino, text_raw, make, model_raw, model_year, fail_date FROM complaints", con,
                                dtype={"model_year": "Int64"})
        old = pd.DataFrame({"old": old["odino"], "day_old": old["fail_date"].fillna(""),
                            "key": steps.repeat_keys(old["text_raw"].fillna(""), old["make"], old["model_raw"], year(old["model_year"]))})
        pairs = new.dropna(subset=["key"]).merge(old.dropna(subset=["key"]), on="key")  # each new complaint with every stored one like it
        old_parts = pd.read_sql_query("SELECT odino, part_raw FROM complaint_parts", con)
        pairs["parts"] = pairs["odino"].map(steps.part_keys(parts[parts["odino"].isin(pairs["odino"])])).fillna("")
        pairs["parts_old"] = pairs["old"].map(steps.part_keys(old_parts[old_parts["odino"].isin(pairs["old"])])).fillna("")
        exact = set(pairs.loc[(pairs["day"] == pairs["day_old"]) & (pairs["parts"] == pairs["parts_old"]), "odino"])
        rest = pairs[~pairs["odino"].isin(exact)].assign(n=lambda f: pd.to_numeric(f["old"])).sort_values("n")
        same = rest.groupby("odino")["old"].first().to_dict()  # the lowest stored ODINO
        return c, exact, same

    return skip


def run_import(source: Path = RAW_ZIP, on_step=None, db_path: Path = DB_PATH, run_id: str | None = None,
               out_root: Path | None = None) -> tuple[str, int, str | None]:
    """Append complaints received in IMPORT_WINDOW; stored ODINOs and repeats of stored complaints are skipped.
    Returns the run id, the complaints added and a warning (PARQUET_BEHIND) or None."""
    db.ensure(db_path)
    run, con, t0 = _Run("import", on_step, run_id), db.connect(db_path), _now()
    con.execute("PRAGMA cache_size = -100000")  # 100 MB: the six indexes are updated in memory, not page by page from the disk
    parquet = Path(out_root or ROOT) / PARQUET
    new, warning = parquet.with_suffix(".new"), None
    try:
        if not db.has_base(con):
            raise NoBaseError()
        c, parts, tags = _clean(run, source, IMPORT_WINDOW, _skip_existing(con))
        run.step, t0, before = 12, _now(), set(run.ctx.counts)
        complaints, *rows = _rows(c, parts, tags, run.id)
        con.execute("BEGIN IMMEDIATE")
        stored = _stored_parquet(con, parquet)
        _insert(con, *rows)
        now = _now()
        for make, family, year in con.execute("SELECT make, family, model_year FROM follows").fetchall():  # loop: the followed cars
            car = (run.id, make, family, year)
            n = con.execute("SELECT COUNT(*) FROM complaints WHERE source_run=? AND make=? AND family=? AND model_year=?", car).fetchone()[0]
            if n:
                top = queries.top_part(con, "c.source_run = ? AND c.make = ? AND c.family = ? AND c.model_year = ?", car)
                con.execute("INSERT INTO notifications (make, family, model_year, new_count, top_part, created_at) VALUES (?,?,?,?,?,?)",
                            (make, family, year, n, top[0] if top else None, now))
        _step12(run, c, parts, tags, t0, before)
        con.execute("INSERT INTO imports VALUES (?,?,?)", (run.id, f"{IMPORT_WINDOW[1][:4]}-{IMPORT_WINDOW[1][4:6]}-{IMPORT_WINDOW[1][6:]}", now))
        con.executemany(LOG_INSERT, run.rows)
        if stored is None:  # the file is missing or out of step: every complaint is read back from the database
            write_parquet(pd.read_sql_query("SELECT * FROM complaints", con, dtype=WHOLE), new)
        else:
            write_parquet(complaints, new, stored)  # in place only after the commit
        con.execute("COMMIT")
        try:
            os.replace(new, parquet)
        except OSError as e:  # the import is saved; only the copy is behind, and the next import writes it again from the database
            warning = PARQUET_BEHIND
            logging.getLogger(__name__).warning("%s (%s)", warning, e)
            try:
                con.execute("UPDATE cleaning_log SET error = ? WHERE run_id = ? AND step = 12", (warning, run.id))
            except sqlite3.Error:
                logging.getLogger(__name__).warning("the warning could not be written to the cleaning log", exc_info=True)
    except NoBaseError:
        raise
    except Exception as e:
        if con.in_transaction:
            con.execute("ROLLBACK")
        err = e if isinstance(e, PipelineError) else _plain(run.step, e, source)
        run.fail(db_path, err, t0)
        raise err from e
    finally:
        parallel.stop()
        con.close()
        new.unlink(missing_ok=True)
    if on_step:
        on_step(run.ctx.log[-1])
    return run.id, len(c), warning
