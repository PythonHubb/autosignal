import logging
import os
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool

import pandas as pd

CHUNK = 4_000
SMALL = 20_000  # fewer rows than this are done before a second process has even started
WORKERS = min(os.cpu_count() or 1, 8)
_pool: ProcessPoolExecutor | None = None  # the run's worker processes, see start()


def _ready() -> None:
    """A worker's first task: load what steps 9 and 11 need, while the main process still cleans."""
    from . import text  # noqa: F401


def start() -> None:
    """Start the run's worker processes now: starting them takes seconds, and steps 2 to 8 hide that. stop() ends them."""
    global _pool
    try:
        _pool = ProcessPoolExecutor(WORKERS)
        for _ in range(WORKERS):  # loop: one first task per worker, so every worker starts now
            _pool.submit(_ready)
    except OSError:
        logging.getLogger(__name__).warning("worker processes are not available; one core does the work", exc_info=True)
        _pool = None


def stop() -> None:
    global _pool
    if _pool:
        _pool.shutdown(cancel_futures=True)
    _pool = None


def pool() -> ProcessPoolExecutor | None:
    return _pool


def in_parallel(fn, *columns: pd.Series) -> tuple[pd.Series, ...]:
    """fn(*columns), shared out over the processor's cores. fn takes equally long Series and returns a tuple of Series with
    the same index. The answer is the same as fn(*columns) itself."""
    n = len(columns[0])
    if n < SMALL:
        return fn(*columns)
    starts = range(0, n, CHUNK)
    cut = [[c.iloc[i:i + CHUNK] for i in starts] for c in columns]  # loop: the columns cut in chunks
    try:
        if _pool:
            done = list(_pool.map(fn, *cut))
        else:
            with ProcessPoolExecutor(WORKERS) as own:
                done = list(own.map(fn, *cut))
    except (OSError, BrokenProcessPool):  # no worker could be started (memory, a locked-down computer): slower, but it works
        logging.getLogger(__name__).warning("worker processes are not available; one core does the work", exc_info=True)
        return fn(*columns)
    return tuple(pd.concat(parts) for parts in zip(*done))  # loop: one Series per answer of fn
