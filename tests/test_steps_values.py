import warnings

import pandas as pd
import pytest

from autosignal.config import BASE_WINDOW
from autosignal.pipeline.columns import USECOLS
from autosignal.pipeline.steps import (
    VALID_STATES, Ctx, disguised_missing, impossible_dates, impossible_numbers, place_codes, read_raw,
)

FIXTURE = "tests/fixtures/sample_raw.tsv"


@pytest.fixture(autouse=True)
def no_warnings():
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        yield


def frame(rows):
    return pd.DataFrame([{c: r.get(c, "") for c in USECOLS} for r in rows], dtype=str)


def raw():
    return read_raw(FIXTURE, BASE_WINDOW, Ctx())


def typed(rows):
    return disguised_missing(frame(rows), Ctx())


def test_year_9999_becomes_null():
    ctx = Ctx()
    out = disguised_missing(frame([{"ODINO": "1", "YEARTXT": "9999"}, {"ODINO": "2", "YEARTXT": "2018"}]), ctx)
    assert out["YEARTXT"].isna().tolist() == [True, False] and str(out["YEARTXT"].dtype) == "Int64"
    assert ctx.counts["year_9999"] == 1
    r = ctx.log[0]
    assert (r.number, r.name) == (5, "Find missing values in disguise")
    assert r.values_changed == 1 and r.examples[0][1] == "empty" and "ODINO 1" in r.examples[0][0]


def test_miles_zero_becomes_null():
    ctx = Ctx()
    df = frame([{"MILES": "0"}, {"MILES": ""}, {"MILES": "5000"}, {"MILES": "abc"}])
    out = disguised_missing(df, ctx)
    assert out["MILES"].isna().tolist() == [True, True, False, True]
    assert ctx.counts["miles_zero"] == 1 and ctx.counts["miles_blank"] == 1
    assert ctx.log[0].values_changed == 1  # junk and blanks are not "changes"
    assert df["MILES"].tolist() == ["0", "", "5000", "abc"]  # input untouched


def test_injured_deaths_99_mean_not_given():
    from autosignal.pipeline import report
    ctx = Ctx()
    out = disguised_missing(frame([{"ODINO": "1", "INJURED": "99", "DEATHS": "99"}, {"ODINO": "2", "INJURED": "2", "DEATHS": "0"},
                                   {"ODINO": "3", "INJURED": "99", "DEATHS": "1"}]), ctx)
    assert out["INJURED"].isna().tolist() == [True, False, True] and out["DEATHS"].isna().tolist() == [True, False, False]
    assert out["INJURED"].iloc[1] == 2 and out["DEATHS"].iloc[1] == 0
    assert (ctx.counts["injured_99"], ctx.counts["deaths_99"]) == (2, 1) and ctx.log[0].values_changed == 3
    assert any("INJURED 99" in a for a, _ in ctx.log[0].examples)
    s = report.found(5, {"counts": dict(ctx.counts)})
    assert "3 injury or death counts are 99" in s and "not given" in s


def test_step5_types_and_junk():
    out = typed([{"FAILDATE": "20200102", "LDATE": "20200301", "VEH_SPEED": "x", "INJURED": "2", "DEATHS": "", "MILES": "inf"},
                 {"FAILDATE": "garbage", "LDATE": "20200301"}])
    assert all(str(out[c].dtype) == "Int64" for c in ["YEARTXT", "MILES", "VEH_SPEED", "INJURED", "DEATHS"])
    assert out["FAILDATE"].dtype.kind == "M" and out["LDATE"].dtype.kind == "M"
    assert out["FAILDATE"].isna().tolist() == [False, True]


def test_miles_over_500k_null_and_max_logged():
    ctx = Ctx()
    df = raw()
    df = disguised_missing(df, ctx)
    out = impossible_numbers(df, ctx)
    assert 9848609 not in set(out["MILES"].dropna())
    assert ctx.counts["miles_max"] == 9848609 and ctx.counts["miles_over_500k"] >= 1
    r = ctx.log[1]
    assert (r.number, r.name) == (6, "Remove impossible numbers")
    assert r.values_changed == ctx.counts["miles_over_500k"] + ctx.counts["speed_over_200"]
    assert any("MILES 9848609" in a and b == "empty" for a, b in r.examples)
    assert out["MILES"].dropna().max() <= 500_000


def test_miles_under_100_flagged_not_changed():
    ctx = Ctx()
    out = impossible_numbers(typed([{"MILES": "45"}, {"MILES": "100"}, {"MILES": "99"}, {"MILES": "0"}]), ctx)
    assert out["MILES"].tolist()[:3] == [45, 100, 99]
    assert out["miles_flag"].tolist() == ["maybe_thousands", None, "maybe_thousands", None]
    assert ctx.counts["miles_under_100"] == 2


def test_speed_999_null():
    ctx = Ctx()
    out = impossible_numbers(typed([{"VEH_SPEED": "999"}, {"VEH_SPEED": "200"}, {"VEH_SPEED": "65"}]), ctx)
    assert out["VEH_SPEED"].isna().tolist() == [True, False, False]
    assert ctx.counts["speed_over_200"] == 1 and ctx.counts["speed_max"] == 999


def test_fail_before_model_year_null():
    ctx = Ctx()
    df = typed([{"ODINO": "11322162", "MAKETXT": "BUICK", "MODELTXT": "LACROSSE", "YEARTXT": "2017",
                 "FAILDATE": "20000423", "LDATE": "20200424"},
                {"YEARTXT": "2017", "FAILDATE": "20160101", "LDATE": "20200424"},  # model year - 1: fine
                {"YEARTXT": "9999", "FAILDATE": "19170101", "LDATE": "20200424"}])  # null year: only LDATE rule
    out = impossible_dates(df, ctx)
    assert out["FAILDATE"].isna().tolist() == [True, False, False]
    assert ctx.counts["fail_before_model_year"] == 1 and ctx.counts["fail_min"] == "2000-04-23"
    r = ctx.log[0]
    assert (r.number, r.name, r.values_changed) == (7, "Fix dates that cannot be", 1)
    assert r.examples[0] == ("ODINO 11322162: 2017 BUICK LACROSSE, failed 2000-04-23", "failure date empty")


def test_fail_after_received_null():
    ctx = Ctx()
    out = impossible_dates(typed([{"YEARTXT": "2020", "FAILDATE": "20200510", "LDATE": "20200501"},
                                  {"YEARTXT": "2020", "FAILDATE": "20200501", "LDATE": "20200501"}]), ctx)
    assert out["FAILDATE"].isna().tolist() == [True, False]
    assert ctx.counts["fail_after_received"] == 1


def test_unparseable_faildate_counts_in_step7_blank_does_not():
    ctx = Ctx()
    df = disguised_missing(frame([{"FAILDATE": "20201399", "LDATE": "20200501"}, {"FAILDATE": "", "LDATE": "20200501"},
                                  {"FAILDATE": "20200401", "LDATE": "20200501"}]), ctx)
    assert ctx.log[0].values_changed == 0
    out = impossible_dates(df, ctx)
    assert ctx.log[1].values_changed == 1 and out["FAILDATE"].isna().tolist() == [True, True, False]
    assert not any(c.startswith("_") for c in out.columns)
    assert "20201399" in ctx.log[1].examples[0][0]
    assert set(ctx.counts["fail_year_hist_before"]) == {"2020"} and ctx.counts["fail_year_hist_after"] == {"2020": 1}


def test_state_00_removed_AE_kept():
    ctx = Ctx()
    df = frame([{"ODINO": "1", "STATE": "00"}, {"STATE": "AE"}, {"STATE": ""}, {"STATE": " ca "}, {"STATE": "??"}, {"STATE": "00"}])
    out = place_codes(df, ctx)
    assert out["STATE"].tolist()[1] == "AE" and out["STATE"].tolist()[3] == "CA"
    assert out["STATE"].isna().tolist() == [True, False, True, False, True, True]
    assert ctx.counts["bad_states"] == {"00": 2, "??": 1}
    assert ctx.counts["blank_states"] == 1
    r = ctx.log[0]
    assert (r.number, r.name, r.values_changed) == (8, "Check place codes", 3)
    assert r.examples[0] == ("ODINO 1: STATE 00", "empty")


def test_valid_states_set():
    assert len(VALID_STATES) == 62 and {"DC", "PR", "AE", "AA", "AP"} <= VALID_STATES


def test_fixture_end_to_end():
    ctx = Ctx()
    df = place_codes(impossible_dates(impossible_numbers(disguised_missing(raw(), ctx), ctx), ctx), ctx)
    assert [r.number for r in ctx.log] == [5, 6, 7, 8] and ctx.counts["bad_states"].get("00") == 1
    assert "AE" in set(df["STATE"].dropna())
    assert sum(ctx.counts["miles_hist_before"].values()) >= sum(ctx.counts["miles_hist_after"].values())
