"""The two real raw rows of "A real row, repaired", run through the real step functions."""
from functools import cache

import pandas as pd

from ..config import DEMO_TSV
from ..queries import make_name
from . import steps
from .steps import Ctx

TAB = "\u21e5"  # a tab, shown as a symbol


def _day(d) -> str:
    return f"{d.day} {d:%b %Y}"


def _cut(s: str, n: int) -> str:
    return s if len(s) <= n else s[:n] + "…"


def _row(raw: pd.DataFrame, after: dict, parts: pd.DataFrame, tags: pd.DataFrame, odino: str) -> dict:
    """One demo row. raw is the file's rows, after[n] the one-row frame once step n has run."""
    r, c = raw[raw["ODINO"] == odino].iloc[0], {n: d[d["ODINO"] == odino].iloc[0] for n, d in after.items()}
    fin, names = c[11], list(parts.loc[parts["odino"] == odino, "part_group"])
    changed = lambda a, b: b if a != b else None
    text = " ".join(r["CDESCR"].split())
    miles = f"{int(fin['miles_text']):,}, from the text" if pd.notna(fin["miles_text"]) else None
    if miles and fin["miles_flag"] == "ambiguous":
        miles += ", flagged ambiguous"
    signs = list(tags.loc[tags["odino"] == odino, "sign"])
    model = "Unknown" if pd.isna(fin["family"]) else changed(r["MODELTXT"], fin["family"])
    make = make_name(fin["MAKETXT"])
    fields = [
        ("Complaint", odino, None, 1),
        ("Make", r["MAKETXT"], changed(r["MAKETXT"], make), 10),
        ("Model", r["MODELTXT"], model, 10),
        ("Model year", r["YEARTXT"], "Empty" if pd.isna(c[5]["YEARTXT"]) else None, 5),
        ("Failed on", r["FAILDATE"], "Empty" if pd.isna(fin["FAILDATE"]) else _day(fin["FAILDATE"]), 7 if pd.isna(fin["FAILDATE"]) else 5),
        ("Received", r["LDATE"], _day(fin["LDATE"]), 5),
        ("Mileage", r["MILES"] or "(blank)", miles, 11),
        ("State", r["STATE"], changed(r["STATE"], fin["STATE"] if pd.notna(fin["STATE"]) else "Empty"), 8),
        ("Parts", " | ".join(r_p for r_p in parts.loc[parts["odino"] == odino, "part_raw"]),
         f"{len(names)} parts, 1 complaint" if len(names) > 1 else None, 3),
        ("Text", _cut(text, 90), _cut(fin["text"], 90) if fin["text"] != text else None, 9),
        ("Signs", "(none)", ", ".join(signs) if signs else "None found", 11),
    ]
    out = [{"label": k, "raw": raw_v, "fixed": fx, "step": n} for k, raw_v, fx, n in fields]
    left_out = pd.isna(fin["family"]) or pd.isna(fin["YEARTXT"])
    return {
        "title": f"{make} {fin['family']}" if not left_out else f"{make}, no model",
        "raw_line": TAB.join([odino, r["MAKETXT"], r["MODELTXT"], r["YEARTXT"], r["FAILDATE"], r["LDATE"], r["MILES"], r["STATE"],
                              " | ".join(parts.loc[parts["odino"] == odino, "part_raw"]), _cut(r["CDESCR"], 70)]),
        "fields": out,
        "verdict": "Kept, but left out of car reports: no model or year." if left_out
        else "Clean. It now counts once, on the right car" + (", with a mileage." if pd.notna(fin["MILES"]) or miles else "."),
    }


@cache
def demo_rows() -> list[dict]:
    ctx = Ctx()
    raw = steps.read_raw(DEMO_TSV, ("00000000", "99999999"), ctx)
    df = steps.keep_vehicles(raw, ctx)
    df, parts = steps.one_row_per_complaint(df, ctx)
    after = {}
    for n, fn in ((4, lambda c, x: steps.remove_repeats(c, parts, x)), (5, steps.disguised_missing), (6, steps.impossible_numbers), (7, steps.impossible_dates),  # loop: a fixed list of steps, on three demo rows
                  (8, steps.place_codes), (9, steps.clean_text), (10, steps.unify_models)):
        df = fn(df, ctx)
        after[n] = df
    df, tags = steps.read_text(df, ctx)
    after[11] = df
    return [_row(raw, after, parts, tags, o) for o in dict.fromkeys(raw["ODINO"])]
