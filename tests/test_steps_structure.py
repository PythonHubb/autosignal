import pandas as pd
import pytest

from autosignal.config import BASE_WINDOW
from autosignal.pipeline.columns import USECOLS
from autosignal.pipeline.steps import Ctx, keep_vehicles, one_row_per_complaint, read_raw, remove_repeats

FIXTURE = "tests/fixtures/sample_raw.tsv"


def frame(rows):
    """rows: dicts with only the columns a test cares about; the rest stay empty."""
    return pd.DataFrame([{c: r.get(c, "") for c in USECOLS} for r in rows], dtype=str)


def test_keep_vehicles_drops_T_E_C_and_blank():
    ctx = Ctx()
    df = frame([{"ODINO": str(i), "PROD_TYPE": t} for i, t in enumerate(["V", "T", "E", "C", "", "V"])])
    out = keep_vehicles(df, ctx)
    assert list(out["ODINO"]) == ["0", "5"]
    r = ctx.log[0]
    assert (r.number, r.name, r.rows_in, r.rows_out) == (2, "Keep vehicles only", 6, 2)
    assert ctx.counts["removed_by_prod_type"] == {"T": 1, "E": 1, "C": 1, "(blank)": 1}
    assert len(r.examples) == 3 and all(len(e) == 2 for e in r.examples)


def test_keep_vehicles_on_fixture():
    ctx = Ctx()
    raw = read_raw(FIXTURE, BASE_WINDOW, Ctx())
    out = keep_vehicles(raw, ctx)
    assert (out["PROD_TYPE"] == "V").all() and ctx.log[0].rows_out == 260 and ctx.log[0].rows_in == 266


def test_parts_fold():
    ctx = Ctx()
    df = read_raw(FIXTURE, BASE_WINDOW, Ctx())
    complaints, parts = one_row_per_complaint(df, ctx)
    assert list(parts.columns) == ["odino", "part_raw", "part_group"]
    assert (complaints["ODINO"] == "11292384").sum() == 1
    p = parts[parts["odino"] == "11292384"]
    # the fixture holds three parts for this complaint (the brief says two)
    assert list(p["part_group"]) == ["SERVICE BRAKES", "ELECTRICAL SYSTEM", "ENGINE"]
    nitro = parts[parts["odino"] == "11400077"]
    assert list(nitro["part_group"]) == ["FORWARD COLLISION AVOIDANCE", "LANE DEPARTURE", "LANE DEPARTURE"]
    assert "FORWARD COLLISION AVOIDANCE: AUTOMATIC EMERGENCY BRAKING" in set(nitro["part_raw"])
    r = ctx.log[0]
    assert (r.number, r.name, r.rows_in, r.rows_out) == (3, "One row per complaint", len(df), df["ODINO"].nunique())
    assert ctx.counts["complaints_with_2plus_parts"] == (parts.groupby("odino").size() >= 2).sum()
    assert ctx.counts["max_parts_per_complaint"] == parts.groupby("odino").size().max()
    assert r.examples


def test_parts_distinct_and_blank():
    df = frame([{"ODINO": "1", "COMPDESC": "ENGINE"}, {"ODINO": "1", "COMPDESC": "ENGINE"}, {"ODINO": "2", "COMPDESC": ""}])
    complaints, parts = one_row_per_complaint(df, Ctx())
    assert len(complaints) == 2 and list(parts["part_raw"]) == ["ENGINE"]


def step4(df, parts=(), ctx=None, **kw):
    parts = pd.DataFrame(list(parts), columns=["odino", "part_raw"])
    return remove_repeats(df, parts, ctx or Ctx(), **kw)


def same(**kw):
    return {"CDESCR": "Brake noise", "MAKETXT": "A", "MODELTXT": "B", "YEARTXT": "2020", "FAILDATE": "20200101", **kw}


def flags(out):
    return {o: f for o, f in zip(out["ODINO"], out["possible_repeat_of"]) if f is not None}


def test_repeats_in_the_real_file():
    ctx = Ctx()
    c, parts = one_row_per_complaint(read_raw(FIXTURE, BASE_WINDOW, Ctx()), Ctx())
    out = remove_repeats(c, parts, ctx)
    left, flagged = set(out["ODINO"]), flags(out)
    assert {"11431780", "11431781"} <= left and flagged["11431781"] == "11431780" and "11431780" not in flagged  # Trax: other date
    assert not {"11511260", "11511261"} & left  # RAM: both are NHTSA deletion notices
    assert "11425551" in left and "11425563" not in left  # a notice; the complaint it points to stays
    assert "11298282" in left and "11298291" not in left  # an exact repeat
    r, n = ctx.log[0], ctx.counts
    assert (r.number, r.rows_in, r.rows_out) == (4, len(c), len(out))
    assert n["exact_repeats"] + n["deletion_notices"] == len(c) - len(out) and n["deletion_notices"] >= 3 and n["exact_repeats"] >= 1
    assert n["possible_repeats"] == len(flagged) >= 1
    whys = " ".join(b for _, b in r.examples)
    assert "removed, repeat of ODINO" in whys and "NHTSA marked it" in whys and "kept, possible repeat of ODINO" in whys


def test_exact_repeats_keep_the_numerically_lowest_odino():
    df = frame([same(ODINO="900"), same(CDESCR=" BRAKE NOISE ", ODINO="1000"), same(ODINO="90")])
    assert list(step4(df)["ODINO"]) == ["90"]


def test_other_date_or_parts_is_only_a_possible_repeat():
    df = frame([same(ODINO="1"), same(ODINO="2", FAILDATE="20200102"), same(ODINO="3"), same(ODINO="4", FAILDATE="20200102")])
    out = step4(df, [("1", "BRAKES"), ("2", "BRAKES"), ("3", "BRAKES"), ("3", "ENGINE"), ("4", "BRAKES")])
    assert list(out["ODINO"]) == ["1", "2", "3"]  # 4 repeats 2 exactly
    assert flags(out) == {"2": "1", "3": "1"}


def test_the_order_of_the_parts_does_not_matter():
    out = step4(frame([same(ODINO="1"), same(ODINO="2")]), [("1", "X"), ("1", "Y"), ("2", "Y"), ("2", "X")])
    assert list(out["ODINO"]) == ["1"]


@pytest.mark.parametrize("text", ["*** DELETE VOQ ***", "duplicate  voq, see other", "This complaint is being marked for deletion because"])
def test_deletion_notices_go_and_are_never_an_original(text):
    out = step4(frame([same(ODINO="1", CDESCR=text), same(ODINO="2", CDESCR=text, FAILDATE="20200102"), same(ODINO="3")]))
    assert list(out["ODINO"]) == ["3"] and not flags(out)


def test_blank_texts_are_never_repeats():
    out = step4(frame([same(ODINO="1", CDESCR="  "), same(ODINO="2", CDESCR="  ")]))
    assert len(out) == 2 and not flags(out)


def test_repeats_of_stored_complaints():
    ctx = Ctx()
    df = frame([same(ODINO="5"), same(ODINO="6", FAILDATE="20200102"), same(ODINO="7", CDESCR="new one")])
    out = step4(df, ctx=ctx, exact_in_db={"5"}, same_in_db={"6": "1"})
    assert list(out["ODINO"]) == ["6", "7"] and flags(out) == {"6": "1"}
    assert ctx.counts["exact_repeats"] == 1 and "already in the database" in ctx.log[0].examples[0][1]
