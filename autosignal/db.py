import os
import sqlite3
import threading
import time
from pathlib import Path

from .config import DB_PATH

VERSION = 2

# (column list) per base table
BASE_TABLES = {
    "complaints": """odino TEXT PRIMARY KEY, make TEXT, model_raw TEXT, family TEXT, body_type TEXT, model_year INTEGER,
        fail_date TEXT, received_date TEXT, miles INTEGER, miles_text INTEGER, miles_flag TEXT, crash INTEGER, fire INTEGER,
        injured INTEGER, deaths INTEGER, state TEXT, text TEXT, text_raw TEXT, text_flag TEXT, source_run TEXT,
        possible_repeat_of TEXT""",
    "complaint_parts": "odino TEXT, part_raw TEXT, part_group TEXT",
    "symptom_tags": "odino TEXT, sign TEXT",
    "cleaning_log": """run_id TEXT, run_kind TEXT, step INTEGER, name TEXT, rows_in INTEGER, rows_out INTEGER,
        values_changed INTEGER, examples_json TEXT, started_at TEXT, finished_at TEXT, status TEXT, error TEXT, counts_json TEXT""",
}
OTHER_TABLES = {
    "follows": "make TEXT, family TEXT, model_year INTEGER, created_at TEXT, PRIMARY KEY (make, family, model_year)",
    "notifications": """id INTEGER PRIMARY KEY AUTOINCREMENT, make TEXT, family TEXT, model_year INTEGER, new_count INTEGER,
        top_part TEXT, created_at TEXT, read_at TEXT""",
    "imports": "run_id TEXT, received_to TEXT, created_at TEXT",
}
INDEXES = [
    # a car's report is read from this index alone, never from the long rows with their texts
    """CREATE INDEX IF NOT EXISTS idx_complaints_car_cover ON complaints (make, family, model_year, received_date, crash, fire, injured,
        miles, miles_text, miles_flag, text_flag, odino, source_run)""",
    "CREATE INDEX IF NOT EXISTS idx_complaints_body ON complaints (body_type, make, family)",  # explore by body
    "CREATE INDEX IF NOT EXISTS idx_complaints_family_body ON complaints (make, family, body_type)",  # a family's body type
    "CREATE INDEX IF NOT EXISTS idx_complaints_received ON complaints (received_date)",
    "CREATE INDEX IF NOT EXISTS idx_parts_odino ON complaint_parts (odino)",
    "CREATE INDEX IF NOT EXISTS idx_tags_odino ON symptom_tags (odino)",
]


# How many connections this program has open, so that a finished run can swap the file when there is none.
_gate, _open, _swapping = threading.Condition(), 0, False
WAIT = 30  # seconds


class Connection(sqlite3.Connection):
    counted = False

    def close(self):
        global _open
        super().close()
        with _gate:
            if self.counted:
                self.counted = False
                _open -= 1
                _gate.notify_all()


def connect(path: Path = DB_PATH) -> sqlite3.Connection:
    """One connection: autocommit (transactions are explicit), WAL, 30 s busy timeout, foreign keys on, rows by name."""
    global _open
    with _gate:
        if not _gate.wait_for(lambda: not _swapping, WAIT):
            raise sqlite3.OperationalError("database is locked")
        con = sqlite3.connect(path, timeout=30, isolation_level=None, factory=Connection)
        con.counted = True
        _open += 1
    try:
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA busy_timeout=30000")
        con.execute("PRAGMA foreign_keys=ON")
    except BaseException:
        con.close()
        raise
    return con


def new_file(path: Path) -> sqlite3.Connection:
    """An empty database file for a run to fill, tables but no indexes. No journal and no disk syncs: until swap() nothing
    else reads it, and a half-written one is simply thrown away."""
    remove(path)
    con = sqlite3.connect(path, isolation_level=None, check_same_thread=False)  # the indexes are built in a second thread
    for pragma in ("page_size=32768", "journal_mode=OFF", "synchronous=OFF", "locking_mode=EXCLUSIVE", "cache_size=-100000"):
        con.execute(f"PRAGMA {pragma}")
    create_tables(con)
    con.execute(f"PRAGMA user_version = {VERSION}")
    return con


def remove(path: Path) -> None:
    for suffix in ("", "-journal", "-wal", "-shm"):
        Path(str(path) + suffix).unlink(missing_ok=True)


def swap(new: Path, path: Path) -> None:
    """Put the finished file `new` (closed) in the place of the database, taking the followed cars along.
    Waits until nobody has the database open; connect() waits meanwhile. Raises PermissionError if that takes too long."""
    global _swapping
    with open(new, "r+b") as f:
        os.fsync(f.fileno())  # all of it is on the disk before it replaces anything
    with _gate:
        _swapping = True
    try:
        with _gate:
            if not _gate.wait_for(lambda: _open == 0, WAIT):
                raise PermissionError("the database is in use")
        end = time.monotonic() + WAIT
        while True:
            try:
                _swap_now(new, path)
                return
            except PermissionError:  # another program has the file open
                if time.monotonic() > end:
                    raise
                time.sleep(0.1)
    finally:
        with _gate:
            _swapping = False
            _gate.notify_all()


def _swap_now(new: Path, path: Path) -> None:
    old = sqlite3.connect(path, timeout=30)
    try:
        follows = old.execute("SELECT * FROM follows ORDER BY rowid").fetchall()
    finally:
        old.close()  # the last close also folds the WAL file into the database and deletes it
    if Path(f"{path}-wal").exists():
        raise PermissionError("the database is in use")  # a WAL file next to another database would damage it
    con = sqlite3.connect(new)
    try:
        con.execute("DELETE FROM follows")
        con.executemany("INSERT INTO follows VALUES (?,?,?,?)", follows)
        con.commit()
        con.execute("PRAGMA journal_mode=WAL")  # the switch fails when two connections open at once, so it is made here
    finally:
        con.close()
    os.replace(new, path)


def create_indexes(con: sqlite3.Connection) -> None:
    con.execute("DROP INDEX IF EXISTS idx_complaints_car")  # the narrow index of older databases; idx_complaints_car_cover does its work
    for sql in INDEXES:
        con.execute(sql)


def create_tables(con: sqlite3.Connection) -> None:
    for name, cols in {**BASE_TABLES, **OTHER_TABLES}.items():
        con.execute(f"CREATE TABLE IF NOT EXISTS {name} ({cols})")


def init_schema(con: sqlite3.Connection) -> None:
    create_tables(con)
    create_indexes(con)


def has_base(con: sqlite3.Connection) -> bool:
    return con.execute("SELECT 1 FROM cleaning_log WHERE run_kind = 'base' AND status = 'ok' LIMIT 1").fetchone() is not None


def ensure(path: Path = DB_PATH) -> None:
    """Make the database usable: version 1 gets its new column, a file of any other user_version (or not a database) is deleted, then the schema is created."""
    path = Path(path)
    if path.exists() and path.stat().st_size > 0:
        try:
            con = sqlite3.connect(path)
            try:
                version = con.execute("PRAGMA user_version").fetchone()[0]
                if version == 1:
                    con.executescript("BEGIN; ALTER TABLE complaints ADD COLUMN possible_repeat_of TEXT; PRAGMA user_version = 2; COMMIT")
                    version = 2
            finally:
                con.close()
        except sqlite3.OperationalError:
            raise  # locked or an I/O error is not a broken file: never delete the database for it
        except sqlite3.DatabaseError:  # "file is not a database"
            version = None
        if version != VERSION:
            remove(path)
    con = connect(path)
    try:
        init_schema(con)
        con.execute(f"PRAGMA user_version = {VERSION}")
    finally:
        con.close()
