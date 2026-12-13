"""One background run or import at a time; its progress lives in process memory only."""
import logging
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Literal

from . import config, db
from .pipeline import runner

log = logging.getLogger(__name__)
_lock = threading.Lock()
_thread: threading.Thread | None = None


class Busy(Exception):
    pass


def _idle() -> dict:
    return dict(kind=None, state="idle", step=None, step_name=None, counts={}, steps=[], error=None, finished_at=None, added=None, warning=None, run_id=None,
                began=None, step_began=None, ended=None)  # time.monotonic()


_state = _idle()


def status() -> dict:
    with _lock:
        out, now = dict(_state), time.monotonic()
        began, step_began, ended = out.pop("began"), out.pop("step_began"), out.pop("ended")
        seconds = lambda t: None if t is None else round((ended or now) - t, 2)
        return {**out, "elapsed": seconds(began), "step_elapsed": seconds(step_began), "counts": dict(_state["counts"]), "steps": [dict(s) for s in _state["steps"]]}


def join(timeout: float) -> bool:
    """Wait for the running job (tests); True when none is left running."""
    t = _thread
    if t:
        t.join(timeout)
    return not (t and t.is_alive())


def _on_step(r) -> None:
    with _lock:
        _state["steps"].append(dict(number=r.number, name=r.name, rows_in=r.rows_in, rows_out=r.rows_out, values_changed=r.values_changed))
        _state["step_began"] = time.monotonic()
        _state["step"] = min(r.number + 1, 12)
        _state["step_name"] = runner.NAMES[_state["step"] - 1]
        out = {s["number"]: s for s in _state["steps"]}
        for n, key in ((1, "raw_rows"), (2, "vehicle_rows"), (3, "complaints"), (4, "after_dedupe")):
            if n in out:
                _state["counts"][key] = out[n]["rows_out"]
        # values repaired in place: steps 5 to 8 and 11; step 9 rewrites whole texts and is not part of it
        _state["counts"]["repaired"] = sum(s["values_changed"] for n, s in out.items() if n in (5, 6, 7, 8, 11))


def _finish(state: str, **kw) -> None:
    with _lock:
        _state.update(state=state, finished_at=datetime.now().isoformat(timespec="seconds"), ended=time.monotonic(), **kw)
        if kw.get("step"):
            _state["step_name"] = runner.NAMES[kw["step"] - 1]


def _work(kind, run_id, db_path, out_root, source) -> None:
    try:
        if kind == "base":
            runner.run_pipeline(source, on_step=_on_step, db_path=db_path, out_root=out_root, run_id=run_id)
            _finish("done")
        else:
            _, added, warning = runner.run_import(source, on_step=_on_step, db_path=db_path, run_id=run_id, out_root=out_root)
            _finish("done", added=added, warning=warning)
    except runner.PipelineError as e:
        _finish("error", error=str(e), step=e.step)
    except runner.NoBaseError as e:
        _finish("error", error=str(e))
    except Exception:
        log.exception("%s run failed", kind)
        _finish("error", error="The run stopped unexpectedly. Nothing in the database was changed.")


def start(kind: Literal["base", "import"], db_path: Path = config.DB_PATH, out_root: Path = config.ROOT, source=None) -> str:
    """Start a run in a daemon thread and return its id. Raises Busy, or NoBaseError for an import without base data."""
    global _thread, _state
    with _lock:
        if _state["state"] == "running":
            raise Busy()
        if kind == "import":
            db.ensure(db_path)
            con = db.connect(db_path)
            try:
                if not db.has_base(con):
                    raise runner.NoBaseError()
            finally:
                con.close()
        run_id = runner.new_run_id()
        _state = _idle() | dict(kind=kind, state="running", step=1, step_name=runner.NAMES[0], run_id=run_id, began=time.monotonic(), step_began=time.monotonic())
        _thread = threading.Thread(target=_work, args=(kind, run_id, db_path, out_root, source or config.RAW_ZIP), daemon=True)
        _thread.start()
    return run_id
