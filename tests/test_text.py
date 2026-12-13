import warnings

import pandas as pd
import pytest

from autosignal.config import BASE_WINDOW
from autosignal.pipeline.columns import USECOLS
from autosignal.pipeline.steps import Ctx, clean_text, read_raw, read_text
from autosignal.pipeline.text import SIGNS, miles_in, read_texts, sentence_case


def to_sentence_case(text):
    return sentence_case(pd.Series([text]))[0]


def miles_from_text(text):
    val, amb = miles_in(pd.Series([text]))
    return (None if pd.isna(val[0]) else int(val[0])), bool(amb[0])


def signs_in(text):
    _, _, *signs = read_texts(pd.Series([text]), pd.Series([False]))
    return [name for name, hit in zip(SIGNS, signs) if hit[0]]

VW = ("I STARTED TO HEAR A WEIRD NOISE WHEN TURNING. A COUPLE OF DAYS LATER THE AIRBAG LIGHT CAME ON AND THE HORN "
      "AND BUTTONS ON THE STEERING WHEEL STOPPED WORKING. IT'S VERY DANGEROUS TO DRIVE WITHOUT A HORN. THIS HAPPENED AT 50,000 MILES.")
FORD = ("FORD ESCAPE. CONSUMER WRITES IN REGARD TO ENGINE FAILURE. THE CONSUMER STATED THAT AROUND 60K MILES VEHICLES "
        "NEED A NEW ENGINE. THE VEHICLE WAS 451 MILES OVER THE 60K POWER TRAIN WARRANTY.")


@pytest.fixture(autouse=True)
def no_warnings():
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        yield


def frame(rows):
    return pd.DataFrame([{c: r.get(c, "") for c in USECOLS} for r in rows], dtype=str)


def test_sentence_case_vw():
    assert to_sentence_case("I STARTED TO HEAR A WEIRD NOISE WHEN TURNING. THE ABS LIGHT") == \
        "I started to hear a weird noise when turning. The ABS light"


def test_sentence_case_leaves_the_verb_led_alone():
    assert to_sentence_case("THIS LED TO AN ABS FAULT") == "This led to an ABS fault"


def test_mixed_case_untouched():
    ctx = Ctx()
    out = clean_text(frame([{"CDESCR": "My car shut OFF on the highway twice"}]), ctx)
    assert out["text"].iloc[0] == "My car shut OFF on the highway twice" and ctx.counts["text_allcaps"] == 0


def test_sentence_case_pronouns_and_redactions():
    s = to_sentence_case("I'M SURE I'VE CALLED. MY VIN IS [XXX] AND (XXX) AND XXXXXXXX. I DID.")
    assert s == "I'm sure I've called. My VIN is [XXX] and (XXX) and XXXXXXXX. I did."


def test_clean_text_columns_and_counts():
    ctx = Ctx()
    rows = [{"ODINO": "1", "CDESCR": "  THE  BRAKES\n FAILED [XXX]  AT HIGHWAY SPEED "},
            {"ODINO": "2", "CDESCR": "short"},
            {"ODINO": "3", "CDESCR": "bad\ufffd char\x85s in this long enough text"},
            {"ODINO": "4", "CDESCR": ""}]
    out = clean_text(frame(rows), ctx)
    assert out["text_raw"].tolist() == [r["CDESCR"] for r in rows]
    assert out["text"].tolist() == ["The brakes failed [XXX] at highway speed", "short",
                                    "bad chars in this long enough text", ""]
    assert out["text_flag"].tolist() == [None, "too_short", None, "too_short"]
    c = ctx.counts
    assert (c["text_allcaps"], c["text_redacted"], c["text_short"], c["text_badchars"]) == (1, 1, 2, 1)
    r = ctx.log[0]
    assert (r.number, r.name, r.values_changed, r.rows_in, r.rows_out) == (9, "Clean the owners' text", 2, 4, 4)  # every changed text: capitals and broken characters
    assert r.examples and r.examples[0][0] != r.examples[0][1]


def test_clean_text_counts_tidied_spaces_too():
    from autosignal.pipeline import report
    ctx = Ctx()
    rows = [{"CDESCR": "The brakes   failed at  speed on the highway"}, {"CDESCR": "Nothing to change in this text at all"},
            {"CDESCR": "THE ENGINE STALLED ON THE HIGHWAY TODAY"}]
    clean_text(frame(rows), ctx)
    assert ctx.log[0].values_changed == 2 and ctx.counts["text_spaces"] == 1
    s = report.found(9, {"counts": dict(ctx.counts)})
    assert "1 text had extra spaces tidied" in s


def test_miles_from_text_cases():
    assert miles_from_text("AT 50,000 MILES") == (50000, False)
    assert miles_from_text(FORD) == (60000, True)
    assert miles_from_text("63k mileage") == (63000, False)
    assert miles_from_text("3 MILES") == (None, False)
    assert miles_from_text("no number here") == (None, False)
    assert miles_from_text("since 10,000 miles, now 48,000 miles") == (10000, True)
    assert miles_from_text("at 50,000 miles, again at 50000 mi") == (50000, False)
    assert miles_from_text("3 miles then 60,000 miles") == (None, False)  # first match out of range


def test_signs_vw():
    assert signs_in(VW) == ["Steering", "Airbag"]
    assert len(SIGNS) == 10 and signs_in("") == []


def test_miles_text_only_when_blank():
    ctx = Ctx()
    df = frame([{"ODINO": "1", "CDESCR": "AT 50,000 MILES"}, {"ODINO": "2", "CDESCR": "AT 40,000 MILES"},
                {"ODINO": "3", "CDESCR": FORD}, {"ODINO": "4", "CDESCR": FORD}])
    df["MILES"] = pd.array([None, 7000, None, 90000], dtype="Int64")
    df["miles_flag"] = pd.Series([None, None, None, "maybe_thousands"], dtype=object)
    df["miles_flag"] = df["miles_flag"].astype(object)
    out, tags = read_text(clean_text(df, ctx), ctx)
    assert out["miles_text"].tolist() == [50000, pd.NA, 60000, pd.NA] and str(out["miles_text"].dtype) == "Int64"
    assert out["miles_flag"].tolist() == [None, None, "ambiguous", "maybe_thousands"]
    assert ctx.counts["miles_from_text"] == 2 and ctx.counts["miles_ambiguous"] == 1
    assert list(tags.columns) == ["odino", "sign"]
    assert ctx.counts["symptom_tags"] == len(tags)
    r = ctx.log[-1]
    assert (r.number, r.name, r.values_changed) == (11, "Read the text", 2)


def test_fixture_runs():
    ctx = Ctx()
    out, tags = read_text(clean_text(read_raw("tests/fixtures/sample_raw.tsv", BASE_WINDOW, ctx), ctx), ctx)
    assert len(out) and set(tags["sign"]) <= set(SIGNS)


def test_acronyms_and_i_anywhere():
    assert to_sentence_case("ABS LIGHT CAME ON. VIN IS BAD. (GPS), THE [SUV] AND I'M SURE. I'LL GO") == \
        "ABS light came on. VIN is bad. (GPS), the [SUV] and I'm sure. I'll go"


def test_short_brackets_are_not_redactions():
    assert to_sentence_case("SEE [X] AND (XX) AND [XXX]") == "See [x] and (xx) and [XXX]"
