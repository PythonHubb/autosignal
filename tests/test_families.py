import warnings

import pandas as pd
import pytest

from autosignal.config import BASE_WINDOW, RAW_ZIP
from autosignal.pipeline import steps
from autosignal.pipeline.families import family_of, load_body_types
from autosignal.pipeline.steps import Ctx, unify_models


@pytest.fixture(autouse=True)
def no_warnings():
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        yield


def test_bmw_3_series():
    for m in ["328I", "330I", "335XI", "M3", "328D", "320I", "340I", "M340I", "3 SERIES"]:
        assert family_of("BMW", m) == "3 Series", m
    assert family_of("BMW", "535I") == "5 Series"
    assert family_of("BMW", "X5") == "X5"
    assert family_of("BMW", "X3 XDRIVE30I") == "X3"
    assert family_of("BMW", "I3") == "i3"
    assert family_of("BMW", "I3 REX") == "i3"


def test_hybrid_stays_separate():
    assert family_of("FORD", "ESCAPE HYBRID") == "Escape Hybrid"
    assert family_of("FORD", "ESCAPE HYBRID") != family_of("FORD", "ESCAPE")
    assert family_of("LEXUS", "RX450H") == "RX Hybrid"
    assert family_of("LEXUS", "RX HYBRID") == "RX Hybrid"
    assert family_of("LEXUS", "RX350") == "RX"
    assert family_of("BMW", "X5 HYBRID") == "X5 Hybrid"
    assert family_of("BMW", "330XE") == "3 Series Hybrid"
    assert family_of("BMW", "330E") == "3 Series Hybrid"
    assert family_of("BMW", "325E") == "3 Series"  # old petrol car
    assert family_of("LEXUS", "LS600HL") == "LS Hybrid"
    for m in ["C350E", "C 350 E", "C350 E"]:
        assert family_of("MERCEDES-BENZ", m) == "C-Class Hybrid", m
    assert family_of("MERCEDES-BENZ", "GLC350E") == "GLC Hybrid"
    assert family_of("MERCEDES-BENZ", "GLE550E") == "GLE Hybrid"
    assert family_of("MERCEDES-BENZ", "S550E") == "S-Class Hybrid"
    assert family_of("MERCEDES-BENZ", "B250E") == "B-Class Electric"
    assert family_of("MERCEDES-BENZ", "E350") == "E-Class"


def test_super_duty():
    for m in ["F-250 SD", "F250", "F-250 SUPER DUTY", "F-250"]:
        assert family_of("FORD", m) == "F-250 Super Duty", m
    assert family_of("FORD", "F-350 SD") == "F-350 Super Duty"
    assert family_of("FORD", "F-450 SD") == "F-450 Super Duty"
    assert family_of("FORD", "F-150") == "F-150"


def test_mercedes_lexus_infiniti():
    for make in ["MERCEDES-BENZ", "MERCEDES BENZ"]:
        for m in ["C300", "C 300", "C250", "C63"]:
            assert family_of(make, m) == "C-Class", m
        assert family_of(make, "E350") == "E-Class"
        assert family_of(make, "GLC 300") == "GLC"
        assert family_of(make, "GLC300") == "GLC"
        assert family_of(make, "GLK350") == "GLK"
        assert family_of(make, "GL450") == "GL"
        assert family_of(make, "SPRINTER 2500") == "Sprinter"
    assert family_of("LEXUS", "RX 350") == "RX"
    assert family_of("LEXUS", "IS250") == "IS"
    assert family_of("INFINITI", "QX 60") == "QX60"
    assert family_of("INFINITI", "Q50") == "Q50"


@pytest.mark.parametrize("make,raw,want", [
    ("TOYOTA", "RAV4", "RAV4"), ("HONDA", "CR-V", "CR-V"), ("MAZDA", "CX-5", "CX-5"), ("SUBARU", "WRX", "WRX"),
    ("VOLKSWAGEN", "GTI", "GTI"), ("TOYOTA", "4RUNNER", "4Runner"), ("MAZDA", "MAZDA3", "Mazda3"),
    ("VOLKSWAGEN", "ID.4", "ID.4"), ("HYUNDAI", "IONIQ 5", "Ioniq 5"), ("LINCOLN", "MKZ", "MKZ"),
    ("CADILLAC", "CTS", "CTS"), ("HONDA", "HR-V", "HR-V"), ("FORD", "F-150", "F-150"), ("RAM", "1500", "1500"),
    ("TESLA", "MODEL 3", "Model 3"), ("HONDA", "ACCORD", "Accord"), ("CHRYSLER", "TOWN AND COUNTRY", "Town & Country"),
    ("CHEVROLET", "BOLT EUV", "Bolt EUV"), ("FORD", "MUSTANG MACH E", "Mustang Mach-E"), ("TOYOTA", "redundant SIENNA", "Sienna"),
    ("KIA", "SANTA FE", "Santa Fe"),
])
def test_casing(make, raw, want):
    assert family_of(make, raw) == want


def test_unknown_and_blank_model():
    assert family_of("HONDA", "UNKNOWN") is None
    assert family_of("HONDA", "") is None
    assert family_of("HONDA", "  ") is None


def test_unknown_body_is_none(tmp_path):
    p = tmp_path / "b.csv"
    p.write_text("make,family,body\nHONDA,Accord,Sedan\nFORD,Oddity,\n", encoding="utf-8")
    bodies = load_body_types(p)
    assert bodies[("HONDA", "Accord")] == "Sedan"
    assert bodies[("FORD", "Oddity")] is None
    assert bodies.get(("HONDA", "Nothing")) is None


def frame(rows):
    return pd.DataFrame(rows, columns=["ODINO", "MAKETXT", "MODELTXT"], dtype=str)


def test_make_spellings_merge():
    df = frame([("1", "MERCEDES BENZ", "C300"), ("2", "MERCEDES-BENZ", "C300"), ("3", "MERCEDES-BENz", "E350"),
                ("4", "HONDA", "CIVIC")])
    ctx = Ctx()
    out = unify_models(df, ctx)
    assert list(out["MAKETXT"]) == ["MERCEDES-BENZ"] * 3 + ["HONDA"]
    assert list(df["MAKETXT"])[0] == "MERCEDES BENZ"  # input untouched
    assert ctx.log[-1].values_changed == 3  # C-Class x2 + E-Class are family changes anyway; make-only rows count too
    assert ("MERCEDES BENZ C300", "MERCEDES-BENZ C-Class") in ctx.log[-1].examples
    out2 = unify_models(frame([("1", "MERCEDES BENZ", "GLE")]), Ctx())
    assert out2.loc[0, "MAKETXT"] == "MERCEDES-BENZ" and out2.loc[0, "family"] == "GLE"


def test_unify_models_step():
    df = frame([("1", "HONDA", "ACCORD"), ("2", "BMW", "328I"), ("3", "BMW", "330I"), ("4", "BMW", "330I"),
                ("5", "FORD", "UNKNOWN"), ("6", "FORD", "F-250 SD")])
    ctx = Ctx()
    out = unify_models(df, ctx)
    assert list(out["family"]) == ["Accord", "3 Series", "3 Series", "3 Series", None, "F-250 Super Duty"]
    assert out.loc[0, "body_type"] == "Sedan"
    assert out["body_type"].iloc[4] is None
    assert list(df.columns) == ["ODINO", "MAKETXT", "MODELTXT"]  # input untouched
    r = ctx.log[-1]
    assert (r.number, r.name, r.rows_in, r.rows_out) == (10, "Unify model names", 6, 6)
    assert r.values_changed == 4  # Accord only changes case; UNKNOWN is null, not a change
    assert r.examples and all(len(e) == 2 for e in r.examples)
    assert ctx.counts["models_raw"] == 5 and ctx.counts["families"] == 3
    assert ctx.counts["variants_bmw_3"] == {"330I": 2, "328I": 1}
    assert ctx.counts["top_variants"][0] == ["BMW", "330I", "3 Series", 2]


@pytest.mark.slow
def test_body_types_cover_top_150():
    c = Ctx()
    df = steps.read_raw(RAW_ZIP, BASE_WINDOW, c)
    df = steps.keep_vehicles(df, c)
    df, parts = steps.one_row_per_complaint(df, c)
    df = steps.remove_repeats(df, parts, c)
    df = unify_models(df, c)
    top = (df.dropna(subset=["family"]).groupby(["MAKETXT", "family"])["ODINO"].nunique().nlargest(150).index)
    bodies = load_body_types(steps.BODY_TYPES_CSV)
    missing = [k for k in top if k not in bodies]
    assert not missing, missing
    assert set(v for v in bodies.values() if v) <= {"Sedan", "SUV", "Pickup", "Minivan", "Hatchback", "Coupe"}
    top_ids = df.loc[df["MAKETXT"].eq("HONDA") & df["family"].eq("Accord"), "body_type"]
    assert len(top_ids) > 0 and (top_ids == "Sedan").all()
    assert not df["MAKETXT"].eq("MERCEDES BENZ").any()
