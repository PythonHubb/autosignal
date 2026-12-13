from pathlib import Path

import pytest

from autosignal.config import BASE_WINDOW, RAW_ZIP
from autosignal.pipeline.columns import COLUMNS, USECOLS
from autosignal.pipeline.steps import Ctx, read_raw

FIXTURE = Path(__file__).parent / "fixtures" / "sample_raw.tsv"


def test_columns_are_the_51_fields():
    assert len(COLUMNS) == 51 and COLUMNS[0] == "CMPLID" and COLUMNS[-1] == "VEHICLE_OPERATOR"
    assert set(USECOLS) <= set(COLUMNS)


def test_read_keeps_window():
    all_2024 = [l for l in FIXTURE.read_text(encoding="utf-8").splitlines() if l.split("\t")[16].startswith("2024")]
    assert all_2024  # the fixture holds 2024 rows, so the filter has something to drop
    df = read_raw(FIXTURE, BASE_WINDOW, Ctx(), chunksize=100)  # small chunks: crosses chunk borders
    assert df["LDATE"].between(*BASE_WINDOW).all() and not df["LDATE"].str.startswith("2024").any()
    assert len(df) == sum(BASE_WINDOW[0] <= l.split("\t")[16] <= BASE_WINDOW[1] for l in FIXTURE.read_text(encoding="utf-8").splitlines())


def test_read_columns():
    df = read_raw(FIXTURE, BASE_WINDOW, Ctx())
    assert list(df.columns) == USECOLS


def test_read_blanks_stay_empty_strings():
    df = read_raw(FIXTURE, BASE_WINDOW, Ctx())
    assert df["MILES"].isin([""]).any() and not df.isna().any().any()


def test_read_logs_step1():
    ctx = Ctx()
    df = read_raw(FIXTURE, BASE_WINDOW, ctx)
    assert ctx.log[0].number == 1 and ctx.log[0].rows_out == len(df)
    assert ctx.log[0].rows_in > len(df)


@pytest.mark.slow
def test_read_zip_full():
    ctx = Ctx()
    read_raw(RAW_ZIP, ("20200101", "20241231"), ctx)
    assert ctx.log[0].rows_out > 300_000


def test_read_empty_window(tmp_path):
    ctx = Ctx()
    df = read_raw(FIXTURE, ("19000101", "19001231"), ctx)
    assert df.empty and list(df.columns) == USECOLS and ctx.log[0].rows_out == 0
    empty = tmp_path / "empty.tsv"
    empty.write_bytes(b"")
    assert list(read_raw(empty, BASE_WINDOW, Ctx()).columns) == USECOLS


def test_the_fast_and_the_slow_reader_agree(tmp_path, monkeypatch):
    from autosignal.pipeline import steps
    fast = read_raw(FIXTURE, BASE_WINDOW, Ctx())
    monkeypatch.setattr(steps, "_read_arrow", lambda f, window: None)
    slow_ctx = Ctx()
    slow = read_raw(FIXTURE, BASE_WINDOW, slow_ctx, chunksize=100)
    assert fast.equals(slow) and slow_ctx.log[0].rows_in == len(FIXTURE.read_text(encoding="utf-8").splitlines())


def test_a_broken_byte_is_read_by_the_slow_reader(tmp_path):
    line = FIXTURE.read_bytes().splitlines()[0].split(b"\t")
    line[19] = b"BROKEN \xff BYTE"  # CDESCR
    line[16] = BASE_WINDOW[0].encode()  # LDATE
    bad = tmp_path / "bad.tsv"
    bad.write_bytes(b"\t".join(line) + b"\n")
    assert read_raw(bad, BASE_WINDOW, Ctx())["CDESCR"].tolist() == ["BROKEN � BYTE"]
