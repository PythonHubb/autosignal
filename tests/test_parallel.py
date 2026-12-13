from concurrent.futures.process import BrokenProcessPool

import pandas as pd
import pytest

from autosignal.pipeline import parallel
from autosignal.pipeline.text import clean_texts, read_texts

TEXTS = pd.Series(["THE ABS LIGHT CAME ON AT 50,000 MILES. I STOPPED.", "bad\ufffd  char", "Oil leak at 10 miles, then 20,000 mi and 30,000 miles",
         "VIN [XXX] IS MINE", "", "The steering failed on its own"])


def same(a, b):
    assert len(a) == len(b)
    for x, y in zip(a, b):
        pd.testing.assert_series_equal(x, y)


@pytest.fixture
def many(monkeypatch):
    monkeypatch.setattr(parallel, "SMALL", 0)
    monkeypatch.setattr(parallel, "CHUNK", 2)


def test_worker_processes_give_the_same_answer(many):
    same(parallel.in_parallel(clean_texts, TEXTS), clean_texts(TEXTS))
    wanted = pd.Series([True, True, False, True, True, True])
    same(parallel.in_parallel(read_texts, TEXTS, wanted), read_texts(TEXTS, wanted))


@pytest.mark.parametrize("error", [OSError("no"), BrokenProcessPool("no")])
def test_one_process_when_workers_cannot_start(many, monkeypatch, error):
    def broken(*a):
        raise error
    monkeypatch.setattr(parallel, "ProcessPoolExecutor", broken)
    same(parallel.in_parallel(clean_texts, TEXTS), clean_texts(TEXTS))


def test_the_run_s_worker_processes_give_the_same_answer(many):
    parallel.start()
    try:
        assert parallel.pool() is not None
        same(parallel.in_parallel(clean_texts, TEXTS), clean_texts(TEXTS))
    finally:
        parallel.stop()
    assert parallel.pool() is None
