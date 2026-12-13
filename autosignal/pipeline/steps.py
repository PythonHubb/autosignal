import csv
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv as pv

from ..config import BODY_TYPES_CSV
from .columns import COLUMNS, USECOLS
from .families import MAKES, families, load_body_types
from .parallel import in_parallel
from .text import SIGNS, clean_texts, read_texts


@dataclass
class StepResult:
    number: int
    name: str
    rows_in: int
    rows_out: int
    values_changed: int
    examples: list[tuple[str, str]]
    notes: str


@dataclass
class Ctx:
    log: list[StepResult] = field(default_factory=list)
    counts: dict = field(default_factory=dict)


def _read_arrow(f, window: tuple[str, str]) -> tuple[int, pd.DataFrame] | None:
    """The whole file at once with pyarrow, on every core. None when it is not plain UTF-8 with 51 fields on every line:
    the slower reader below handles that the way it always has."""
    try:
        t = pv.read_csv(f, read_options=pv.ReadOptions(column_names=COLUMNS, block_size=1 << 24),
                        parse_options=pv.ParseOptions(delimiter="\t", quote_char=False),
                        convert_options=pv.ConvertOptions(include_columns=USECOLS, column_types=dict.fromkeys(USECOLS, pa.string())))
    except pa.ArrowInvalid:
        return None
    inside = pc.and_(pc.greater_equal(t["LDATE"], window[0]), pc.less_equal(t["LDATE"], window[1]))
    return t.num_rows, t.filter(inside).to_pandas()


def read_raw(source: Path, window: tuple[str, str], ctx: Ctx, chunksize: int = 50_000) -> pd.DataFrame:
    """Step 1: read the zip or a .tsv, keep USECOLS and rows received inside the window."""
    source = Path(source)

    def open_source():
        opened = zipfile.ZipFile(source) if source.suffix == ".zip" else None
        return opened, opened.open(opened.namelist()[0]) if opened else open(source, "rb")

    opened, f = open_source()
    try:
        fast = _read_arrow(f, window)
    finally:
        f.close()
        if opened:
            opened.close()
    if fast:
        rows_in, df = fast
    else:
        opened, f = open_source()
        rows_in, parts = 0, []
        try:
            chunks = pd.read_csv(
                f, sep="\t", header=None, names=COLUMNS, usecols=USECOLS, dtype=str, quoting=csv.QUOTE_NONE,
                encoding="utf-8", encoding_errors="replace", keep_default_na=False, chunksize=chunksize,
            )
            for chunk in chunks:  # loop: the file is read in chunks
                rows_in += len(chunk)
                parts.append(chunk[chunk["LDATE"].between(*window)][USECOLS])  # file order -> USECOLS order
        finally:
            f.close()
            if opened:
                opened.close()
        df = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=USECOLS, dtype=str)
    ctx.log.append(StepResult(1, "Read the raw file", rows_in, len(df), 0, [],
                              f"kept rows received {window[0]} to {window[1]}"))
    return df


def _clip(s: str, n: int = 60) -> str:
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[: n - 1] + "…"


def _by_value(s: pd.Series, fn) -> pd.Series:
    """fn(s), worked out once per distinct value."""
    codes, values = pd.factorize(s, use_na_sentinel=False)
    out = fn(pd.Series(values)).take(codes)
    out.index = s.index
    return out


def _nullable(s: pd.Series) -> pd.Series:
    """Object column with None where s is missing, as the database and the report expect."""
    return pd.Series(np.where(s.notna(), s.astype(object), None), index=s.index, dtype=object)


def keep_vehicles(df: pd.DataFrame, ctx: Ctx) -> pd.DataFrame:
    """Step 2: keep PROD_TYPE == "V"; the removed rows are counted per product type in ctx.counts."""
    out = df[df["PROD_TYPE"] == "V"]
    gone = df[df["PROD_TYPE"] != "V"]
    ctx.counts["removed_by_prod_type"] = gone["PROD_TYPE"].replace("", "(blank)").value_counts().to_dict()
    examples = [  # loop: three example strings for the report
        (f"ODINO {r.ODINO}: product type {r.PROD_TYPE or '(blank)'}, {_clip(r.MAKETXT + ' ' + r.MODELTXT)}", "removed (not a vehicle)")
        for r in gone.drop_duplicates("PROD_TYPE").head(3).itertuples()  # loop: example strings for the report
    ]
    ctx.log.append(StepResult(2, "Keep vehicles only", len(df), len(out), 0, examples,
                              'kept PROD_TYPE "V"; tyres, equipment and child seats removed'))
    return out


def one_row_per_complaint(df: pd.DataFrame, ctx: Ctx) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Step 3: first row per ODINO (file order) is the complaint; distinct (ODINO, COMPDESC) are its parts."""
    complaints = df.drop_duplicates("ODINO")
    p = df.loc[df["COMPDESC"] != "", ["ODINO", "COMPDESC"]].drop_duplicates()
    parts = pd.DataFrame({"odino": p["ODINO"], "part_raw": p["COMPDESC"],
                          "part_group": _by_value(p["COMPDESC"], lambda s: s.str.split(":").str[0].str.strip())}).reset_index(drop=True)
    per = parts["odino"].value_counts(sort=False)
    ctx.counts["complaints_with_2plus_parts"] = int((per >= 2).sum())
    ctx.counts["max_parts_per_complaint"] = int(per.max()) if len(per) else 0
    examples = []
    for odino in sorted(per[per >= 2].index)[:3]:  # loop: three example strings for the report
        n_rows = int((df["ODINO"] == odino).sum())
        names = list(parts.loc[parts["odino"] == odino, "part_group"])
        examples.append((f"ODINO {odino}: {n_rows} rows", f"1 complaint, {len(names)} parts: {_clip(', '.join(names), 80)}"))
    ctx.log.append(StepResult(3, "One row per complaint", len(df), len(complaints), 0, examples,
                              "a complaint with several parts has one row per part in the file; parts moved to their own table"))
    return complaints, parts


NOTICE = re.compile(r"marked\s+for\s+deletion|duplicate\s+voq|delete\s+voq", re.I)  # NHTSA's own note that a complaint is a duplicate


def repeat_keys(text: pd.Series, make: pd.Series, model: pd.Series, year: pd.Series) -> pd.Series:
    """Text + make (spelling unified, so it matches the stored make) + raw model + year; NaN for an empty text."""
    t = text.str.strip()
    return (t.str.upper() + "|" + make.replace(MAKES) + "|" + model + "|" + year).where(t != "")


def part_keys(parts: pd.DataFrame) -> pd.Series:
    """ODINO -> the names of its parts, sorted and joined: the same set of parts gives the same text."""
    return parts.sort_values("part_raw").groupby("odino")["part_raw"].agg("\n".join)


def remove_repeats(complaints: pd.DataFrame, parts: pd.DataFrame, ctx: Ctx, exact_in_db=frozenset(), same_in_db=None) -> pd.DataFrame:
    """Step 4: remove only proven repeats: NHTSA's deletion notices, and complaints with the same text, car, failure date and parts as
    one with a lower ODINO. The same text with another date or other parts stays and gets possible_repeat_of. Empty texts are never repeats.
    The import also passes what it found in the database: the ODINOs stored already, and ODINO -> ODINO of a possible repeat."""
    df = complaints
    d = pd.DataFrame({"odino": df["ODINO"], "text": df["CDESCR"], "date": df["FAILDATE"], "n": pd.to_numeric(df["ODINO"]),
                      "key": repeat_keys(df["CDESCR"], df["MAKETXT"], df["MODELTXT"], df["YEARTXT"])}).sort_values("n")  # lowest ODINO first
    # a quick look first: the pattern alone takes 30 s on the whole file
    notice = d["key"].str.contains("DELETION", regex=False, na=False) | d["key"].str.contains("VOQ", regex=False, na=False)
    notice.loc[notice] = d.loc[notice, "text"].str.contains(NOTICE)
    in_db = d["odino"].isin(exact_in_db) & ~notice
    live = d["key"].notna() & ~notice & ~in_db
    shared = live & d["key"].duplicated(keep=False)  # only complaints that share their text and car need their parts
    d["parts"] = d["odino"].map(part_keys(parts[parts["odino"].isin(d.loc[shared, "odino"])])).astype(object).fillna("")
    full = ["key", "date", "parts"]
    same = d[live]
    exact = same.duplicated(full)  # a lower ODINO has the same text, car, failure date and parts
    kept = same[~exact]
    start = kept.groupby("key")[["odino", "date", "parts"]].transform("first")  # the lowest ODINO with this text and car
    flag = start["odino"].where(start["odino"] != kept["odino"]).reindex(d.index)
    if same_in_db:  # a possible repeat of a stored complaint comes first
        flag = d["odino"].map(same_in_db).fillna(flag)
    possible = flag[kept.index].notna()
    maybe = possible[possible].index
    why = pd.Series(pd.NA, index=d.index, dtype=object)
    why.loc[in_db] = "removed, already in the database"
    why.loc[exact[exact].index] = "removed, repeat of ODINO " + same.groupby(full)["odino"].transform("first")[exact]
    differs = pd.Series("", index=kept.index)
    differs.loc[start["date"] != kept["date"]] = "another failure date"
    differs.loc[start["parts"] != kept["parts"]] += " and other parts"
    differs = differs.str.removeprefix(" and ").where(differs == "", " (" + differs.str.removeprefix(" and ") + ")")
    why.loc[maybe] = "kept, possible repeat of ODINO " + flag[maybe] + differs[maybe]
    removed = d[why.str.startswith("removed", na=False)]
    notes = d[notice].head(2)
    flagged = d.loc[maybe].head(2)
    examples = [(f"ODINO {o}: {_clip(t)}", why[i]) for i, o, t in zip(removed.index[:2], removed["odino"], removed["text"])]  # loop: example strings
    examples += [(f"ODINO {o}: {_clip(t[NOTICE.search(t).start():])}", "removed, NHTSA marked it as a duplicate")  # loop: example strings
                 for o, t in zip(notes["odino"], notes["text"])]
    examples += [(f"ODINO {o}: {_clip(t)}", why[i]) for i, o, t in zip(flagged.index, flagged["odino"], flagged["text"])]  # loop: example strings
    gone = removed["odino"].tolist() + d.loc[notice, "odino"].tolist()
    out = df[~df["ODINO"].isin(gone)].copy()
    out["possible_repeat_of"] = _nullable(flag.reindex(out.index))
    ctx.counts.update(exact_repeats=len(removed), deletion_notices=int(notice.sum()), possible_repeats=int(possible.sum()))
    ctx.log.append(StepResult(4, "Remove repeat submissions", len(df), len(out), 0, examples,
                              "removed: same text, car, failure date and parts as a lower ODINO, and NHTSA's deletion notices; "
                              "kept and flagged: the same text with another date or other parts"))
    return out


VALID_STATES = frozenset(
    "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD "
    "TN TX UT VT VA WA WV WI WY DC PR VI GU AS MP FM PW MH AE AA AP".split()
)

_MILES_BINS = [(0, 0, "0"), (1, 99, "1-99"), (100, 9_999, "100-9,999"), (10_000, 49_999, "10,000-49,999"),
               (50_000, 99_999, "50,000-99,999"), (100_000, 199_999, "100,000-199,999"),
               (200_000, 500_000, "200,000-500,000"), (500_001, None, "over 500,000")]


def _to_int(s: pd.Series) -> pd.Series:
    """Text to nullable int; blanks and junk (non-digits, inf, huge) become <NA>, nothing raises."""
    def fn(values):
        n = pd.to_numeric(values.str.strip(), errors="coerce")
        return n.where(n.abs() < 1e15).round().astype("Int64")
    return _by_value(s, fn)


def _miles_hist(miles: pd.Series) -> dict:
    m = miles.dropna()
    return {label: int(((m >= lo) & (m <= hi if hi is not None else True)).sum()) for lo, hi, label in _MILES_BINS}  # loop: the fixed bins


def _car(r, year) -> str:
    return f"ODINO {r.ODINO}: {year} {_clip(r.MAKETXT + ' ' + r.MODELTXT, 40)}".replace("  ", " ")


def disguised_missing(df: pd.DataFrame, ctx: Ctx) -> pd.DataFrame:
    """Step 5: text to numbers and dates; model year 9999, mileage 0 and INJURED or DEATHS 99 are "not given" -> null.
    An unparseable non-blank FAILDATE becomes NaT here, but its raw text is kept in a private column
    ("_faildate_junk") so step 7 counts and logs it as its own change."""
    out = df.copy()
    year = _to_int(out["YEARTXT"])
    miles = _to_int(out["MILES"])
    y9999, m0 = year == 9999, miles == 0
    ctx.counts["year_9999"] = int(y9999.sum())
    ctx.counts["miles_zero"] = int(m0.sum())
    ctx.counts["miles_blank"] = int((_by_value(out["MILES"], lambda s: s.str.strip()) == "").sum())
    ctx.counts["miles_hist_before"] = _miles_hist(miles)
    # loop: the example strings for the report, here and below
    examples = [(f"ODINO {r.ODINO}: {_clip(r.MAKETXT + ' ' + r.MODELTXT, 40)}, YEARTXT 9999", "empty")
                for r in out[y9999].head(2).itertuples()]  # loop: example strings for the report
    examples += [(f"{_car(r, r.YEARTXT)}, MILES 0", "empty") for r in out[m0].head(2).itertuples()]  # loop: example strings for the report
    out["YEARTXT"] = year.mask(y9999)
    out["MILES"] = miles.mask(m0)
    out["VEH_SPEED"] = _to_int(out["VEH_SPEED"])
    hurt, dead = _to_int(out["INJURED"]), _to_int(out["DEATHS"])
    h99, d99 = (hurt == 99).fillna(False), (dead == 99).fillna(False)  # 99 is the placeholder for "not given"
    ctx.counts["injured_99"], ctx.counts["deaths_99"] = int(h99.sum()), int(d99.sum())
    examples += [(f"ODINO {r.ODINO}: {_clip(r.MAKETXT + ' ' + r.MODELTXT, 40)}, INJURED 99", "empty") for r in out[h99].head(1).itertuples()]  # loop: example strings for the report
    examples += [(f"ODINO {r.ODINO}: {_clip(r.MAKETXT + ' ' + r.MODELTXT, 40)}, DEATHS 99", "empty") for r in out[d99].head(1).itertuples()]  # loop: example strings for the report
    out["INJURED"], out["DEATHS"] = hurt.mask(h99), dead.mask(d99)
    fail = _by_value(out["FAILDATE"], lambda s: s.str.strip())
    out["FAILDATE"] = pd.to_datetime(fail, format="%Y%m%d", errors="coerce")
    out["_faildate_junk"] = fail.where((fail != "") & out["FAILDATE"].isna())
    out["LDATE"] = pd.to_datetime(_by_value(out["LDATE"], lambda s: s.str.strip()), format="%Y%m%d", errors="coerce")
    ctx.log.append(StepResult(5, "Find missing values in disguise", len(df), len(out), int(y9999.sum() + m0.sum() + h99.sum() + d99.sum()), examples,
                              "model year 9999, mileage 0 and 99 injured or dead mean not given; numbers and dates get real types, blanks become null"))
    return out


def impossible_numbers(df: pd.DataFrame, ctx: Ctx) -> pd.DataFrame:
    """Step 6: mileage over 500,000 and speed over 200 become null; mileage 1 to 99 is flagged, not changed."""
    out = df.copy()
    m, v = out["MILES"], out["VEH_SPEED"]
    big_m, big_v = (m > 500_000).fillna(False), (v > 200).fillna(False)
    under = ((m >= 1) & (m < 100)).fillna(False)
    ctx.counts.update(miles_over_500k=int(big_m.sum()), miles_max=int(m.max()) if m.notna().any() else 0,
                      speed_over_200=int(big_v.sum()), speed_max=int(v.max()) if v.notna().any() else 0,
                      miles_under_100=int(under.sum()))
    # loop: the example strings for the report
    examples = [(f"{_car(r, r.YEARTXT)}, MILES {r.MILES}", "empty") for r in out[big_m].sort_values("MILES", ascending=False).head(2).itertuples()]  # loop: example strings for the report
    examples += [(f"{_car(r, r.YEARTXT)}, VEH_SPEED {r.VEH_SPEED}", "empty") for r in out[big_v].sort_values("VEH_SPEED", ascending=False).head(2).itertuples()]  # loop: example strings for the report
    out["MILES"], out["VEH_SPEED"] = m.mask(big_m), v.mask(big_v)
    out["miles_flag"] = _nullable(under.map({True: "maybe_thousands", False: np.nan}))
    ctx.counts["miles_hist_after"] = _miles_hist(out["MILES"])
    ctx.log.append(StepResult(6, "Remove impossible numbers", len(df), len(out), int(big_m.sum() + big_v.sum()), examples,
                              "mileage over 500,000 and speed over 200 mph emptied; mileage under 100 flagged maybe_thousands, value kept"))
    return out


def _year_counts(d: pd.Series) -> dict:
    return d.dropna().dt.year.value_counts().sort_index().rename(str).to_dict()


def impossible_dates(df: pd.DataFrame, ctx: Ctx) -> pd.DataFrame:
    """Step 7: FAILDATE before model year - 1, after the received date, or unparseable (kept by step 5) -> null.
    A null model year skips the first check."""
    out = df.copy()
    fail = out["FAILDATE"]
    junk_text = out.pop("_faildate_junk") if "_faildate_junk" in out else pd.Series(pd.NA, index=out.index, dtype=object)
    junk = junk_text.notna()
    before = (fail.dt.year < out["YEARTXT"] - 1).fillna(False).to_numpy(dtype=bool)
    after = (fail > out["LDATE"]).fillna(False).to_numpy(dtype=bool) & ~before
    before, after = pd.Series(before, index=out.index), pd.Series(after, index=out.index)
    bad = before | after
    ctx.counts.update(fail_before_model_year=int(before.sum()), fail_after_received=int(after.sum()),
                      fail_unparseable=int(junk.sum()),
                      fail_min=fail[bad].min().date().isoformat() if bad.any() else "",
                      fail_year_hist_before=_year_counts(fail))
    def ex(mask, n):  # loop: the example strings for the report
        return [(f"{_car(r, r.YEARTXT)}, failed {r.FAILDATE:%Y-%m-%d}", "failure date empty") for r in out[mask].sort_values("FAILDATE").head(n).itertuples()]  # loop: example strings for the report
    examples = ex(before, 2) + ex(after, 1)
    examples += [(f"{_car(r, r.YEARTXT)}, FAILDATE {j!r}", "failure date empty")
                 for r, j in zip(out[junk].head(1).itertuples(), junk_text[junk].head(1))]  # loop: example strings for the report
    out["FAILDATE"] = fail.mask(bad)
    ctx.counts["fail_year_hist_after"] = _year_counts(out["FAILDATE"])
    ctx.log.append(StepResult(7, "Fix dates that cannot be", len(df), len(out), int(bad.sum() + junk.sum()), examples,
                              "failure date emptied when before model year minus 1, after the received date, or not a date"))
    return out


def place_codes(df: pd.DataFrame, ctx: Ctx) -> pd.DataFrame:
    """Step 8: STATE not in VALID_STATES -> null (blank also becomes null but is not a bad code); stored upper case."""
    out = df.copy()
    s = _by_value(out["STATE"].fillna(""), lambda v: v.str.strip().str.upper())
    blank, bad = s == "", (s != "") & ~s.isin(VALID_STATES)
    ctx.counts["bad_states"] = s[bad].value_counts().to_dict()
    ctx.counts["blank_states"] = int(blank.sum())
    ctx.counts["military_states"] = int(s.isin(["AE", "AA", "AP"]).sum())
    # loop: the example strings for the report
    examples = [(f"ODINO {r.ODINO}: STATE {r.STATE.strip()}", "empty") for r in out[bad].drop_duplicates("STATE").head(3).itertuples()]  # loop: example strings for the report
    ex_ok = out[s.isin(["AE", "AA", "AP"])].head(1)
    examples += [(f"ODINO {r.ODINO}: STATE {r.STATE.strip()}", "kept, military post") for r in ex_ok.itertuples()]  # loop: example strings for the report
    out["STATE"] = s.mask(blank | bad)
    ctx.log.append(StepResult(8, "Check place codes", len(df), len(out), int(bad.sum()), examples,
                              "codes that are not a state, DC, territory or military post emptied; AE, AA and AP kept"))
    return out


def clean_text(df: pd.DataFrame, ctx: Ctx) -> pd.DataFrame:
    """Step 9: CDESCR kept as text_raw; text = broken characters removed, whitespace collapsed, all-capitals
    texts in sentence case; text_flag "too_short" under 20 characters. A change is any text that differs from the original."""
    out = df.copy()
    raw = out["CDESCR"].fillna("")
    t, bad, spaces, caps, redacted = in_parallel(clean_texts, raw)
    short = t.str.len() < 20
    changed = t != raw
    ctx.counts.update(text_allcaps=int(caps.sum()), text_spaces=int(spaces.sum()), text_changed=int(changed.sum()),
                      text_redacted=int(redacted.sum()), text_short=int(short.sum()), text_badchars=int(bad.sum()))
    # loop: the example strings for the report
    ex = lambda m, n, why: [(_clip(a, 70), _clip(b, 70) if b != a else why) for a, b in zip(raw[m].head(n), t[m].head(n))]  # loop: example strings for the report
    examples = ex(caps, 2, "") + ex(bad, 1, "") + ex(short & (t != ""), 1, "kept, flagged too_short")
    out["text_raw"], out["text"] = raw, t
    out["text_flag"] = _nullable(short.map({True: "too_short", False: np.nan}))
    ctx.log.append(StepResult(9, "Clean the owners' text", len(df), len(out), int(changed.sum()), examples,
                              "broken characters removed, whitespace collapsed, all-capitals texts in sentence case; "
                              "redactions kept; texts under 20 characters flagged too_short"))
    return out


def unify_models(df: pd.DataFrame, ctx: Ctx, body_types: dict | None = None) -> pd.DataFrame:
    """Step 10: family (display name, null for UNKNOWN) and body_type per (make, model); MODELTXT stays raw, MAKETXT gets one spelling per make.
    A change is a family that differs from the raw name apart from case."""
    out = df.copy()
    bodies = load_body_types(BODY_TYPES_CSV) if body_types is None else body_types
    pairs = out.groupby(["MAKETXT", "MODELTXT"], sort=False).size().reset_index(name="n")  # work per distinct pair
    pairs["make_raw"] = pairs["MAKETXT"]
    pairs["MAKETXT"] = pairs["make_raw"].replace(MAKES)
    pairs["family"] = families(pairs["MAKETXT"], pairs["MODELTXT"])
    body = pd.Series(bodies, name="body", dtype=object).rename_axis(["MAKETXT", "family"]).reset_index()
    pairs = pairs.merge(body, how="left", on=["MAKETXT", "family"])
    rows = out[["MAKETXT", "MODELTXT"]].merge(pairs, how="left", left_on=["MAKETXT", "MODELTXT"], right_on=["make_raw", "MODELTXT"],
                                              suffixes=("_raw", ""))
    rows.index = out.index
    out["MAKETXT"], out["family"], out["body_type"] = rows["MAKETXT"], _nullable(rows["family"]), _nullable(rows["body"])
    known = pairs.dropna(subset=["family"]).copy()
    remade = known["make_raw"] != known["MAKETXT"]
    changed = known[(known["MODELTXT"].str.upper() != known["family"].str.upper()) | remade]
    fam_changed = changed[changed["MODELTXT"].str.upper() != changed["family"].str.upper()]
    n_raw = known.groupby(["MAKETXT", "family"])["MODELTXT"].transform("nunique")
    folded = fam_changed[n_raw[fam_changed.index] > 1].groupby(["MAKETXT", "MODELTXT", "family"], as_index=False)["n"].sum()
    folded = folded.sort_values(["n", "MODELTXT"], ascending=[False, True])
    bmw = known[(known["MAKETXT"] == "BMW") & (known["family"] == "3 Series")]
    bmw = bmw.groupby("MODELTXT")["n"].sum().reset_index()
    ctx.counts.update(
        models_raw=int(out["MODELTXT"].nunique()), families=int(out["family"].nunique()),
        makes_respelled=int((out["MAKETXT"] != df["MAKETXT"]).sum()), models_unknown=int(out["family"].isna().sum()),
        variants_bmw_3=bmw.sort_values(["n", "MODELTXT"], ascending=[False, True]).set_index("MODELTXT")["n"].to_dict(),
        top_variants=folded.head(15)[["MAKETXT", "MODELTXT", "family", "n"]].astype(object).to_numpy().tolist(),
    )
    examples = [(f"{r.MAKETXT} {r.MODELTXT}", r.family)  # loop: the example strings for the report
                for r in fam_changed.sort_values("n", ascending=False).drop_duplicates(["MAKETXT", "family"]).head(3).itertuples()]  # loop: example strings for the report
    spelled = known[remade].sort_values("n", ascending=False).head(1)
    examples += [(f"{r.make_raw} {r.MODELTXT}", f"{r.MAKETXT} {r.family}") for r in spelled.itertuples()]  # loop: example strings for the report
    ctx.log.append(StepResult(10, "Unify model names", len(df), len(out), int(changed["n"].sum()), examples,
                              f"{ctx.counts['models_raw']} distinct model names became {ctx.counts['families']} families; "
                              "hybrid and electric versions stay separate; body type from a hand-made list"))
    return out


def read_text(df: pd.DataFrame, ctx: Ctx) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Step 11: miles_text where MILES is null (several different mileages -> miles_flag "ambiguous"),
    and one (odino, sign) row per sign found in the text."""
    out = df.copy()
    t = (out["text"] if "text" in out else out["CDESCR"]).fillna("")
    no_miles = out["MILES"].isna()
    val, amb, *signs = in_parallel(read_texts, t, no_miles)
    flag = out["miles_flag"] if "miles_flag" in out else pd.Series(None, index=out.index, dtype=object)
    flag = flag.astype(object).mask(amb & flag.isna(), "ambiguous")
    out["miles_text"], out["miles_flag"] = val, flag
    tags = pd.concat([pd.DataFrame({"odino": out.loc[hit, "ODINO"], "sign": name})  # loop: one table per sign in the fixed list
                      for name, hit in zip(SIGNS, signs)], ignore_index=True)
    got = val.notna()
    # the hexbin's numbers: vehicle age and mileage at failure, the mileage the app counts (step 6 or the text, unless flagged)
    miles = pd.to_numeric(out["MILES"], errors="coerce").astype("Float64").fillna(val.astype("Float64")).where(out["miles_flag"].isna())
    age = pd.to_datetime(out["FAILDATE"], errors="coerce").dt.year - pd.to_numeric(out["YEARTXT"], errors="coerce")
    both = miles.notna() & age.notna()
    ctx.counts.update(miles_from_text=int(got.sum()), miles_ambiguous=int(amb.sum()), symptom_tags=len(tags),
                      age_miles_points=int(both.sum()), age_median=float(age[both].median()) if both.any() else 0,
                      miles_median=float(miles[both].median()) if both.any() else 0)
    plain = got & ~amb
    # loop: the example strings for the report
    examples = [(f"ODINO {r.ODINO}: {_clip(tx, 70)}", f"{v:,} miles") for r, tx, v in
                zip(out[plain].head(2).itertuples(), t[plain].head(2), val[plain].head(2))]
    examples += [(f"ODINO {r.ODINO}: {_clip(tx, 70)}", f"{v:,} miles kept, flagged ambiguous" if pd.notna(v) else "several mileages, flagged ambiguous")
                 for r, tx, v in zip(out[amb].head(1).itertuples(), t[amb].head(1), val[amb].head(1))]  # loop: example strings for the report
    ctx.log.append(StepResult(11, "Read the text", len(df), len(out), int(got.sum()), examples,
                              "mileage from the text where MILES is empty (100 to 500,000, first match); texts with several "
                              "different mileages flagged ambiguous; ten signs found by word patterns"))
    return out, tags
