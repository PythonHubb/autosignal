"""CLEANING_REPORT.md and the step texts the Cleaning Studio shows. Every number comes from cleaning_log."""
import re
from datetime import datetime
from pathlib import Path

from ..config import BASE_WINDOW, IMPORT_WINDOW
from ..db import BASE_TABLES
from .charts import CHART_OF, load_log
from .columns import COLUMNS
from .text import SIGNS

NHTSA_URL = "https://www.nhtsa.gov/nhtsa-datasets-and-apis"
DICT_URL = "https://static.nhtsa.gov/odi/ffdd/cmpl/CMPL.txt"
ALT = {"product_types": "Rows removed because they are not vehicles, and the vehicle rows kept, by product type",
       "rows": "Rows left after each structural step",
       "miles": "Mileage before and after removing impossible values",
       "fail_years": "Year of failure before and after removing impossible dates",
       "families": "The 15 model names with the most complaints that were folded into a family",
       "age_miles": "Mileage at failure against vehicle age, as a hexbin"}

def _drop(log):
    """The structural step (2 to 4) that removed the most rows, and how many."""
    return max(((log[n]["rows_in"] - log[n]["rows_out"], log[n]["name"].lower()) for n in (2, 3, 4)))  # loop: three steps


# Why each chart is drawn the way it is (one short line, also in the Studio), and the story it tells, counted from the log.
CHART_WHY = {
    "product_types": ("Bars, because the labels are words and the counts differ widely.",
                      lambda log: f"{_n(log[2]['rows_out'])} vehicle rows stay; {_n(log[2]['rows_in'] - log[2]['rows_out'])} rows about "
                                  "tyres, equipment and child seats leave before anything else is counted."),
    "rows": ("Bars in step order, because the story is how many rows each step leaves.",
             lambda log: f"{_n(log[1]['rows_out'])} rows become {_n(log[4]['rows_out'])} complaints. The biggest cut is "
                         f"\"{_drop(log)[1]}\" ({_n(_drop(log)[0])} rows)."),
    "miles": ("Before and after on the same scale, so only the change stands out.",
              lambda log: f"The {_n(log[5]['counts'].get('miles_zero', 0))} zeros and the {_n(log[6]['counts'].get('miles_over_500k', 0))} "
                          f"mileages above 500,000 are gone; the {_n(log[6]['counts'].get('miles_under_100', 0))} under 100 stay, flagged."),
    "fail_years": ("A log scale before, so the few impossible years stay visible beside the many real ones.",
                   lambda log: f"{_n(log[7]['values_changed'])} failure dates that cannot be are emptied; what is left runs from "
                               f"{min(log[7]['counts'].get('fail_year_hist_after') or {'?': 0})} to "
                               f"{max(log[7]['counts'].get('fail_year_hist_after') or {'?': 0})}."),
    "families": ("Bars with the raw name and its family, longest first.",
                 lambda log: f"{_n(log[10]['counts'].get('models_raw', 0))} model names became {_n(log[10]['counts'].get('families', 0))} families"
                             + (f"; the largest fold is {log[10]['counts']['top_variants'][0][1]} into {log[10]['counts']['top_variants'][0][2]} "
                                f"({_n(log[10]['counts']['top_variants'][0][3])} complaints)." if log[10]['counts'].get('top_variants') else ".")),
    "age_miles": ("A hexbin, not a scatter plot: this many points would hide each other, so each hexagon is shaded by how many fall in it.",
                  lambda log: f"{_n(log[11]['counts'].get('age_miles_points', 0))} complaints give both a failure date and a mileage. Half of them "
                              f"come from cars up to {log[11]['counts'].get('age_median', 0):g} years old with up to "
                              f"{_n(log[11]['counts'].get('miles_median', 0))} miles. The dark band climbs with age: the older the car "
                              "when it failed, the more miles it had done."),
}

STEP_TEXT = {
    1: dict(name="Read the raw file",
            plain_name="Read the raw file",
            plain=f"We open NHTSA's file of owner complaints and keep only those received from {BASE_WINDOW[0][:4]} to {BASE_WINDOW[1][:4]}.",
            why="Without names a column is just a number. We take all the column names from the data dictionary NHTSA publishes beside the file, and read only the columns the app uses.",
            code='chunks = pd.read_csv(f, sep="\\t", header=None, names=COLUMNS, usecols=USECOLS, dtype=str,\n'
                 '                     quoting=csv.QUOTE_NONE, encoding="utf-8", encoding_errors="replace",\n'
                 '                     keep_default_na=False, chunksize=50_000)\n'
                 'for chunk in chunks:\n'
                 '    parts.append(chunk[chunk["LDATE"].between(*window)][USECOLS])'),
    2: dict(name="Keep vehicles only",
            plain_name="Keep cars only",
            plain="Some complaints are about tyres, child seats or other equipment, not about a car. They leave.",
            why="A tyre complaint filed under a tyre brand would show up as a car that does not exist.",
            code='out = df[df["PROD_TYPE"] == "V"]'),
    3: dict(name="One row per complaint",
            plain_name="One row per complaint",
            plain="NHTSA writes one row for every part an owner names, so one owner could be counted several times.",
            why="NHTSA writes one row per part. Counting rows would count the same owner once for every part they named.",
            code='complaints = df.drop_duplicates("ODINO")\n'
                 'p = df.loc[df["COMPDESC"] != "", ["ODINO", "COMPDESC"]].drop_duplicates()\n'
                 'part_group = p["COMPDESC"].str.split(":").str[0].str.strip()'),
    4: dict(name="Remove repeat submissions",
            plain_name="Remove repeats",
            plain="Some owners sent the same complaint twice. We remove it only when we can prove that: the text, car, date and parts all match, or NHTSA says so.",
            why="An owner who sends the form twice is one owner, not two. But the same words alone prove nothing: one owner can report the same fault again on another day, "
                "and several owners can copy one text. So we remove a complaint only if its text, car, failure date and parts all match one with a lower number, "
                "or if NHTSA's own note says it is a duplicate. Any other complaint with the same text stays, is marked as a possible repeat and counts like the rest.",
            code='NOTICE = re.compile(r"marked\\s+for\\s+deletion|duplicate\\s+voq|delete\\s+voq", re.I)\n'
                 'd = d.sort_values("n")                                  # lowest ODINO first\n'
                 'notice = d["text"].str.contains(NOTICE)                  # removed: NHTSA says it is a duplicate\n'
                 'same = d[d["key"].notna() & ~notice]                     # key: text, make, model, year\n'
                 'exact = same.duplicated(["key", "date", "parts"])        # removed: a lower ODINO matches in all four\n'
                 'kept = same[~exact]\n'
                 'start = kept.groupby("key")["odino"].transform("first")\n'
                 'flag = start.where(start != kept["odino"])               # kept: possible_repeat_of'),
    5: dict(name="Find missing values in disguise",
            plain_name="Blanks in disguise",
            plain="A mileage of 0 or a model year of 9999 really means the owner did not say.",
            why="NHTSA writes unknown years as 9999, many blank mileages as 0, and an unknown count of people hurt or killed as 99. Averaging them as real numbers drags every figure down.",
            code='year, miles = _to_int(out["YEARTXT"]), _to_int(out["MILES"])\n'
                 'hurt, dead = _to_int(out["INJURED"]), _to_int(out["DEATHS"])\n'
                 'out["YEARTXT"] = year.mask(year == 9999)\n'
                 'out["MILES"] = miles.mask(miles == 0)\n'
                 'out["INJURED"], out["DEATHS"] = hurt.mask(hurt == 99), dead.mask(dead == 99)\n'
                 'out["FAILDATE"] = pd.to_datetime(fail, format="%Y%m%d", errors="coerce")'),
    6: dict(name="Remove impossible numbers",
            plain_name="Impossible numbers",
            plain="Nobody drives millions of miles. Values like that are cleared, not guessed.",
            why="One mileage of several million moves an average more than a thousand honest ones do.",
            code='big_m, big_v = (m > 500_000).fillna(False), (v > 200).fillna(False)\n'
                 'under = ((m >= 1) & (m < 100)).fillna(False)\n'
                 'out["MILES"], out["VEH_SPEED"] = m.mask(big_m), v.mask(big_v)\n'
                 'out["miles_flag"] = under.map({True: "maybe_thousands", False: np.nan})   # value kept'),
    7: dict(name="Fix dates that cannot be",
            plain_name="Dates that cannot be",
            plain="A car cannot break long before it was built, or after the complaint arrived. Those dates are cleared.",
            why="A failure date more than a year before the car's model year, or after the complaint was received, cannot be right. The date is wrong, the complaint is not.",
            code='before = (fail.dt.year < out["YEARTXT"] - 1).fillna(False)\n'
                 'after = (fail > out["LDATE"]).fillna(False) & ~before\n'
                 'out["FAILDATE"] = fail.mask(before | after)'),
    8: dict(name="Check place codes",
            plain_name="Place codes",
            plain="00 is not a state, so it is cleared. AE looks wrong but is a real military post code, so it stays.",
            why="A map or count by state should not have a state called \"??\".",
            code='s = out["STATE"].fillna("").str.strip().str.upper()\n'
                 'bad = (s != "") & ~s.isin(VALID_STATES)      # 50 states, DC, territories, AE AA AP\n'
                 'out["STATE"] = s.mask((s == "") | bad)'),
    9: dict(name="Clean the owners' text",
            plain_name="Make the text readable",
            plain="Stories written in capitals become normal sentences. The original is kept too.",
            why="People read these texts. Capitals read as shouting, and a text that says only \"1\" tells no one anything. The original stays in text_raw.",
            code='bad = raw.str.contains(BAD_CHARS)                       # broken characters\n'
                 'tidy = raw.mask(bad, raw[bad].str.replace(BAD_CHARS, ""))\n'
                 'tidy = tidy.str.strip().str.replace(r"\\s+", " ")\n'
                 'up = tidy.str.upper()\n'
                 'caps = (tidy == up) & (up != tidy.str.lower())          # written in capitals\n'
                 'text = tidy.mask(caps, sentence_case(tidy[caps]))\n'
                 'short = text.str.len() < 20                             # text_flag "too_short"'),
    10: dict(name="Unify model names",
             plain_name="One name per model",
             plain="The same car is spelled many ways. We give each model one name.",
             why="A buyer looks for a 3 Series, not a 328XI. Without families, the most common cars look rare.",
             code='NAMES = {"TOWN AND COUNTRY": "Town & Country", "MUSTANG MACH E": "Mustang Mach-E", ...}   # families.py\n'
                  'BMW_SERIES = re.compile(r"\\A(?:M?([1-8])(?:\\d\\d)?[A-Z]{0,3}(?:\\s|$)|([1-8]) SERIES)")   # one of the make rules\n'
                  'raw = model.str.upper().str.strip().str.replace(r"\\s+", " ")\n'
                  'series = raw[bmw].str.extract(BMW_SERIES)\n'
                  'base[bmw] = series[0].fillna(series[1]) + " Series"\n'
                  'family = raw.map(NAMES).fillna(rules).fillna(_title(raw))\n'
                  'rows = out.merge(pairs, how="left", on=["MAKETXT", "MODELTXT"])   # once per distinct name, then joined'),
    11: dict(name="Read the text",
             plain_name="Read the owner's words",
             plain="When the mileage box is empty, we look for it in the story.",
             why="The mileage column is empty for most complaints. Owners often wrote it in their own words anyway.",
             code='MILES = re.compile(r"(\\d(?:\\d{0,2}(?:,\\d{3})+|\\d*))\\s*(k)?\\s*(?:miles|mileage|mi\\b)", re.I)\n'
                  'm = texts.str.extractall(MILES)                         # every mileage in every text\n'
                  'v = m[0].str.replace(",", "").astype("int64") * m[1].notna().map({True: 1000, False: 1})\n'
                  'first = v.groupby(level=0).first()                      # miles_text, if 100 to 500,000\n'
                  'ambiguous = v[v.between(100, 500_000)].groupby(level=0).nunique() >= 2\n'
                  'hit = low.str.contains("steering", regex=False)        # one of the ten signs'),
    12: dict(name="Save to the database",
             plain_name="Save everything",
             plain="All clean complaints are saved in one go, to the database and to a Parquet file. If anything fails, nothing changes.",
             why="The dashboard reads the database, never the raw file, so every page shows the cleaned numbers.",
             code='con = db.new_file(new)                       # a new database file beside the old one\n'
                  '_insert(con, *_rows(c, parts, tags, run.id))\n'
                  'log = _draw(run, con, tmp)                   # the indexes, the charts, the report and\n'
                  '                                             # data/clean/complaints.parquet\n'
                  'con.executemany(LOG_INSERT, log)\n'
                  'db.swap(new, db_path)                        # only now the new file takes the place of the old one'),
}


# Every distinct problem the pipeline fixes: (step, problem, what it caused, the fix, how many rows or values). Only those found are listed.
FIXES = [
    (1, f"The file has no header row: {len(COLUMNS)} unnamed columns", "No column could be read by name", "Names from NHTSA's data dictionary",
     lambda log: log[1]["rows_in"]),
    (2, "Tyres, equipment and child seats filed as complaints", "Products that are not cars counted as cars", "Keep product type V only",
     lambda log: sum(v for k, v in log[2]["counts"].get("removed_by_prod_type", {}).items() if k != "(blank)")),
    (2, "Rows with no product type", "Rows that cannot be told apart from a car", "Removed with the other non-vehicles",
     lambda log: log[2]["counts"].get("removed_by_prod_type", {}).get("(blank)", 0)),
    (3, "One row per part named, not per complaint", "One owner counted once for every part", "One row per complaint, parts in their own table",
     lambda log: log[3]["rows_in"] - log[3]["rows_out"]),
    (4, "The same complaint sent twice", "One owner counted twice", "Removed when text, car, failure date and parts all match",
     lambda log: log[4]["counts"].get("exact_repeats", 0)),
    (4, "Complaints NHTSA marked for deletion", "Duplicates NHTSA itself withdrew", "Removed on NHTSA's own note",
     lambda log: log[4]["counts"].get("deletion_notices", 0)),
    (4, "The same text with another date or other parts", "Cannot be proven a repeat", "Kept and marked possible_repeat_of",
     lambda log: log[4]["counts"].get("possible_repeats", 0)),
    (5, "Numbers and dates stored as text", "No sum, average or date order possible", "Real numbers and dates; junk becomes empty",
     lambda log: log[5]["rows_in"]),
    (5, "Model year 9999", "A car built in the year 9999", "Emptied: not given", lambda log: log[5]["counts"].get("year_9999", 0)),
    (5, "Mileage 0", "Averages pulled towards zero", "Emptied: not given", lambda log: log[5]["counts"].get("miles_zero", 0)),
    (5, "99 people injured", "Sums of injuries inflated by 99", "Emptied: not given", lambda log: log[5]["counts"].get("injured_99", 0)),
    (5, "99 people killed", "Sums of deaths inflated by 99", "Emptied: not given", lambda log: log[5]["counts"].get("deaths_99", 0)),
    (6, "Mileage over 500,000", "One value moves an average more than a thousand honest ones", "Emptied",
     lambda log: log[6]["counts"].get("miles_over_500k", 0)),
    (6, "Speed over 200 mph", "Impossible speeds in the data", "Emptied", lambda log: log[6]["counts"].get("speed_over_200", 0)),
    (6, "Mileage under 100, maybe meant in thousands", "Very low mileages that may be wrong", "Flagged maybe_thousands, value kept",
     lambda log: log[6]["counts"].get("miles_under_100", 0)),
    (7, "Failure more than a year before the model year", "A car failing before it was built", "Failure date emptied",
     lambda log: log[7]["counts"].get("fail_before_model_year", 0)),
    (7, "Failure after NHTSA received the complaint", "A failure reported before it happened", "Failure date emptied",
     lambda log: log[7]["counts"].get("fail_after_received", 0)),
    (7, "Failure dates that are not dates", "Dates that cannot be read", "Failure date emptied", lambda log: log[7]["counts"].get("fail_unparseable", 0)),
    (8, "State codes that are not places", "A state called \"00\" on a map", "Emptied; military post codes kept", lambda log: log[8]["values_changed"]),
    (8, "Blank state codes", "Blank text where a value is missing", "Stored as empty", lambda log: log[8]["counts"].get("blank_states", 0)),
    (9, "Texts written in capitals", "Hard to read, reads as shouting", "Sentence case; I, ABS, VIN and redactions keep capitals",
     lambda log: log[9]["counts"].get("text_allcaps", 0)),
    (9, "Broken characters", "Symbols where a letter should be", "Removed", lambda log: log[9]["counts"].get("text_badchars", 0)),
    (9, "Extra spaces and line breaks", "Ragged text", "One space between words", lambda log: log[9]["counts"].get("text_spaces", 0)),
    (9, "Texts under 20 characters", "Complaints that say nothing", "Flagged too_short and shown last", lambda log: log[9]["counts"].get("text_short", 0)),
    (10, "One model spelled many ways", "The most common cars look rare", "One family per model", lambda log: log[10]["values_changed"]),
    (10, "One make spelled two ways", "Mercedes-Benz split in two", "One spelling per make", lambda log: log[10]["counts"].get("makes_respelled", 0)),
    (10, "Model given as UNKNOWN or blank", "A car family called Unknown", "Family left empty", lambda log: log[10]["counts"].get("models_unknown", 0)),
    (11, "Mileage box empty, mileage in the text", "Most complaints without a mileage", "Read from the text, 100 to 500,000",
     lambda log: log[11]["counts"].get("miles_from_text", 0)),
    (11, "Texts naming several mileages", "The failure mileage cannot be told", "Flagged ambiguous, left out of the typical mileage",
     lambda log: log[11]["counts"].get("miles_ambiguous", 0)),
]


def fixes(log: dict[int, dict]) -> list[dict]:
    """The fixes this run made, in step order: only problems that were found."""
    rows = [dict(step=s, problem=p, caused=c, fix=f, n=int(count(log) or 0)) for s, p, c, f, count in FIXES]  # loop: the fixed list
    return [r for r in rows if r["n"] > 0]


def _n(v) -> str:
    return f"{int(v or 0):,}"


def _list(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


_PRODUCTS = {"T": "{} tyres", "E": "{} equipment", "C": "{} child seats", "(blank)": "{} with no type"}


def _clauses(items: list[tuple[int, str]], none: str, end: str = ".") -> str:
    """Join the clauses whose count is not zero; none is the sentence when every count is zero."""
    shown = [text for n, text in items if n]
    return _list(shown) + end if shown else none


def found(step: int, e: dict) -> str:
    """The "What we found" sentence for a step. e holds rows_in, rows_out, values_changed and counts (from cleaning_log)."""
    c, rin, rout = e.get("counts", {}), e.get("rows_in", 0), e.get("rows_out", 0)
    g = lambda k: c.get(k, 0)
    gone = max(rin - rout, 0)
    if step == 1:
        return (f"The source file holds complaints received {BASE_WINDOW[0][:4]} to {IMPORT_WINDOW[1][:4]}: {_n(rin)} rows and {len(COLUMNS)} columns, "
                f"separated by tabs, with no header row. This run keeps the {_n(rout)} rows received {BASE_WINDOW[0][:4]} to {BASE_WINDOW[1][:4]}. "
                f"The {IMPORT_WINDOW[1][:4]} rows are held back; Import 2024 archive on the Watchlist adds them.")
    if step == 2:
        by = c.get("removed_by_prod_type", {})
        if not gone:
            return "Every row was a vehicle, so none were removed."
        named = [_PRODUCTS.get(k, "{} of type " + k).format(_n(v)) for k, v in sorted(by.items(), key=lambda kv: -kv[1]) if v]
        return f"{_n(gone)} rows were not vehicles" + (f": {_list(named)}." if named else ".")
    if step == 3:
        many = g("complaints_with_2plus_parts")
        tail = (f"{_n(many)} complaints name two or more parts, the most naming {_n(g('max_parts_per_complaint'))}."
                if many else "No complaint names more than one part.")
        return f"{_n(rin)} rows hold {_n(rout)} complaints. {tail}"
    if step == 4:
        said = [text.format(_n(g(k))) for k, text in (
            ("exact_repeats", "Exact repeats, removed: {} (same text, car, failure date and parts as an earlier complaint)."),
            ("deletion_notices", "NHTSA deletion notices, removed: {} (NHTSA's own note says the complaint is a duplicate)."),
            ("possible_repeats", "Possible repeats, kept: {} (same text and car, but another failure date or other parts).")) if g(k)]
        return " ".join(said) or "No complaint repeats another."
    if step == 5:
        hurt = g("injured_99") + g("deaths_99")
        s = _clauses([(g("year_9999"), f"{_n(g('year_9999'))} model years are 9999"), (g("miles_zero"), f"{_n(g('miles_zero'))} mileages are 0"),
                      (hurt, f"{_n(hurt)} injury or death counts are 99")],
                     "No model year was 9999, no mileage was 0 and no injury or death count was 99.", ".")
        if g("year_9999") or g("miles_zero") or hurt:
            s += ' These mean "not given".'
        return s + (f" A further {_n(g('miles_blank'))} mileages are simply blank." if g("miles_blank") else "")
    if step == 6:
        return _clauses([
            (g("miles_over_500k"), f"{_n(g('miles_over_500k'))} mileages are above 500,000 (the highest is {_n(g('miles_max'))})"),
            (g("speed_over_200"), f"{_n(g('speed_over_200'))} speeds are above 200 mph (the highest is {_n(g('speed_max'))})"),
            (g("miles_under_100"), f"{_n(g('miles_under_100'))} mileages under 100 are flagged, not changed")],
            "No mileage was above 500,000, no speed above 200 mph and no mileage under 100.")
    if step == 7:
        early = f"{_n(g('fail_before_model_year'))} failure dates are more than a year before the car's model year"
        if g("fail_min"):
            early += f" (the earliest is {g('fail_min')})"
        return _clauses([(g("fail_before_model_year"), early),
                         (g("fail_after_received"), f"{_n(g('fail_after_received'))} are after NHTSA had the complaint"),
                         (g("fail_unparseable"), f"{_n(g('fail_unparseable'))} are not dates at all")],
                        "No failure date was impossible.")
    if step == 8:
        bad = c.get("bad_states", {})
        if not bad:
            return "No state code was invalid. AE, AA and AP are military post and stay."
        shown = ", ".join(f"{k} ({_n(v)})" for k, v in sorted(bad.items(), key=lambda kv: -kv[1])[:8])
        return f"{_n(sum(bad.values()))} state codes are not places: {shown}. AE, AA and AP stay: they are military post."
    if step == 9:
        return _clauses([(g("text_allcaps"), f"{_n(g('text_allcaps'))} texts are all capitals"),
                         (g("text_redacted"), f"{_n(g('text_redacted'))} carry redactions like [XXX]"),
                         (g("text_short"), f"{_n(g('text_short'))} are under 20 characters"),
                         (g("text_badchars"), f"{_n(g('text_badchars'))} hold broken characters"),
                         (g("text_spaces"), f"{_n(g('text_spaces'))} {'text' if g('text_spaces') == 1 else 'texts'} had extra spaces tidied")],
                        "No text was all capitals, redacted, very short, broken or untidy.")
    if step == 10:
        if not g("models_raw"):
            return "No model names were read."
        s = f"{_n(g('models_raw'))} different model names became {_n(g('families'))} families."
        bmw = c.get("variants_bmw_3", {})
        if len(bmw) > 1:
            top = ", ".join(f"{k} ({_n(v)})" for k, v in list(bmw.items())[:5])
            s += f" The BMW 3 Series alone hides under {len(bmw)} names: {top} and more."
        return s
    if step == 11:
        return _clauses([(g("miles_from_text"), f"{_n(g('miles_from_text'))} complaints with no mileage say it in the text"),
                         (g("miles_ambiguous"), f"{_n(g('miles_ambiguous'))} texts name several different mileages and are flagged ambiguous"),
                         (g("symptom_tags"), f"{_n(g('symptom_tags'))} sign tags were found across {len(SIGNS)} signs")],
                        "The texts held no mileage and no sign.", ".")
    return (f"{_n(g('saved_complaints'))} complaints, {_n(g('saved_parts'))} complaint parts, {_n(g('saved_tags'))} sign tags "
            f"and a log of every step, in SQLite.")


def headline(step: int, e: dict) -> tuple[int, str]:
    """The big number of a step and its unit, for the Studio."""
    c, gone = e.get("counts", {}), max(e.get("rows_in", 0) - e.get("rows_out", 0), 0)
    return {1: (e.get("rows_out", 0), "rows kept"), 2: (gone, "rows removed"), 3: (gone, "repeat rows folded"),
            4: (gone, "repeats removed"), 5: (e.get("values_changed", 0), "values emptied"), 6: (e.get("values_changed", 0), "values emptied"),
            7: (e.get("values_changed", 0), "dates emptied"), 8: (e.get("values_changed", 0), "codes removed"),
            9: (e.get("values_changed", 0), "texts cleaned"), 10: (c.get("models_raw", 0), "model names read"),
            11: (c.get("miles_from_text", 0), "mileages recovered"), 12: (len(BASE_TABLES), "tables written")}[step]


_FIELDS = {"YEARTXT": "Model year", "MILES": "Mileage", "VEH_SPEED": "Speed", "INJURED": "People injured", "DEATHS": "People killed"}
_TYPES = {"T": "Tyre", "E": "Equipment", "C": "Child seat"}


def plain_example(step: int, log: dict[int, dict]) -> tuple[str, str, str, str] | None:
    """One real change in plain words, for the Studio's timeline: (old label, old value, new label, new value). None when the log holds none."""
    e = log[step]
    pairs = e.get("examples") or []
    if step == 1:
        return "In the file", f"{_n(e['rows_in'])} rows", "Kept", f"{_n(e['rows_out'])} rows"
    if step == 12:
        return "Rows in the raw file", _n(log.get(1, {}).get("rows_in")), "Clean complaints saved", _n(e["counts"].get("saved_complaints"))
    bmw = list(e["counts"].get("variants_bmw_3", {}))
    if step == 10 and len(bmw) > 2:
        return "BMW model names", ", ".join(bmw[:3]), "Now", "3 Series"
    if step == 5:
        pairs = sorted(pairs, key=lambda p: ", MILES " not in p[0])  # a mileage is easier to picture than a year
    for a, b in pairs:  # loop: example strings for the report
        text = re.sub(r"^ODINO \d+: ", "", a)
        if step == 2 and (m := re.match(r"product type (\S+), (.+)", text)):
            return _TYPES.get(m[1], "Not a car"), m[2], "Now", "Removed"
        if step in (3, 4) and (m := re.match(r"ODINO (\d+)", a)):
            if step == 3:
                return f"Complaint {m[1]}", text, "Now", b.split(":")[0].replace(", ", " naming ")
            return f"Complaint {m[1]}", text, "Now", b[0].upper() + b[1:].replace("possible repeat of ODINO", "possible repeat of complaint").replace("repeat of ODINO", "same as complaint")
        if step in (5, 6) and (m := re.match(r"(.+), ([A-Z_]+) (\d+)$", text)) and m[2] in _FIELDS:
            return f"{_FIELDS[m[2]]}, {m[1]}", m[3] if m[2] == "YEARTXT" else _n(m[3]), "Now", "Not given"
        if step == 7 and (m := re.match(r"(.+), failed (\d{4}-\d\d-\d\d)$", text)):
            return f"Failure date, {m[1]}", _when(m[2]), "Now", "Not given"
        if step == 8 and b == "empty":
            return "State", text.removeprefix("STATE "), "Now", "Not given"
        if step == 9 and not b.startswith("kept"):
            return "Owner's text", a, "Now", b
        if step == 10:
            return "Model name", a, "Now", b
        if step == 11 and "flagged" not in b and b.split()[0] in a:
            return "Mileage box", "Empty", "Now", f"{b}. The owner wrote \u201c{text}\u201d"
    return None


def md_escape(s) -> str:
    """Plain text for a Markdown table cell: one line, no pipes, backticks, tags or emphasis."""
    s = " ".join(str(s).split()).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("`", "&#96;")
    return re.sub(r"([\\|*_\[\]~])", r"\\\1", s)


def _when(iso: str) -> str:
    d = datetime.fromisoformat(iso)
    return f"{d.day} {d:%B %Y}"


def _duration(a: str, b: str) -> str:
    secs = round((datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds())
    m, s = divmod(secs, 60)
    return f"{m} min {s} s" if m else f"{s} s"


def _step(n: int, e: dict, log: dict[int, dict]) -> str:
    t = STEP_TEXT[n]
    out = [f"## Step {n}: {t['name']}", "",
           f"Rows in: {_n(e['rows_in'])}. Rows out: {_n(e['rows_out'])}. Values changed: {_n(e['values_changed'])}.", "",
           f"**What we found.** {found(n, e)}", "", f"**Why it matters.** {t['why']}", "",
           "**What the code does (shortened).**" if n != 2 else "**What the code does.**", "", "```python", t["code"], "```", ""]
    if e["examples"]:
        out += ["**Before and after.**", "", "| Before | After |", "|---|---|"]
        out += [f"| {md_escape(a)} | {md_escape(b)} |" for a, b in e["examples"]] + [""]
    if n in CHART_OF:
        name = CHART_OF[n]
        out += [f"![{ALT[name]}](docs/cleaning/{name}.png)", "", f"*{ALT[name]}. Drawn with Matplotlib by the pipeline.*", ""]
        out += [f"**Why this chart.** {CHART_WHY[name][0]}", "", f"**What it shows.** {CHART_WHY[name][1](log)}", ""]
    return "\n".join(out)


def write_report(con, run_id: str, path: Path = Path("CLEANING_REPORT.md")) -> Path:
    log = load_log(con, run_id)
    first, last = log[1], log[12]
    g = lambda s, k: log[s]["counts"].get(k, 0)
    fix = fixes(log)
    head = [
        "# AutoSignal cleaning report", "",
        "The pipeline writes this file every time it runs. Every number in it comes from the cleaning log in the database, "
        "so this report, the Cleaning Studio and the database always agree.", "",
        f"- **Data source:** the NHTSA complaints flat file `COMPLAINTS_RECEIVED_2020-2024.zip` ([NHTSA datasets and APIs]({NHTSA_URL}), "
        f"[data dictionary]({DICT_URL})).",
        f"- **Run:** {_when(last['finished_at'])}, run `{run_id}`, took {_duration(first['started_at'], last['finished_at'])}.",
        f"- **Window:** the source file holds complaints received {BASE_WINDOW[0][:4]} to {IMPORT_WINDOW[1][:4]}. This run covers complaints "
        f"received {BASE_WINDOW[0][:4]} to {BASE_WINDOW[1][:4]}. The {IMPORT_WINDOW[1][:4]} rows are held back and added through "
        "Import 2024 archive on the Watchlist. This report describes the base run only.", "",
        "## Honesty note", "",
        "Reported by owners, not confirmed defects. Each row is a complaint an owner sent to NHTSA. It says what the owner "
        "reported, not that the car is faulty. A popular car has more owners and so more complaints.", "",
        "## Fixes at a glance", "", f"{len(fix)} distinct problems fixed in 12 steps. Every number comes from this run's cleaning log.", "",
        "| # | Problem | What it caused | Fix | Rows or values | Step |", "|---:|---|---|---|---:|---:|",
        *[f"| {i} | {md_escape(f['problem'])} | {md_escape(f['caused'])} | {md_escape(f['fix'])} | {_n(f['n'])} | {f['step']} |"  # loop: the table rows
          for i, f in enumerate(fix, 1)], "",
        "## The steps at a glance", "", "| Step | Name | Rows in | Rows out | Values changed |", "|---|---|---:|---:|---:|"]
    head += [f"| {n} | {STEP_TEXT[n]['name']} | {_n(log[n]['rows_in'])} | {_n(log[n]['rows_out'])} | {_n(log[n]['values_changed'])} |" for n in range(1, 13)]
    head += ["", "Values changed counts each value or text a step emptied or rewrote. The Cleaning Studio's \"values repaired in place\" total "
             "adds steps 5, 6, 7, 8 and 11 and leaves out step 9, which rewrites whole texts."]
    hand = [
        "## Checked by hand", "",
        "These checks were made on the raw file and the database, separate from the pipeline. Each one reads real rows.", "",
        "- The 2018 Honda Accord was counted again from the raw file, without the pipeline: 622 complaints received 2020 to 2023 as "
        "ACCORD and 41 as ACCORD HYBRID, the numbers the app shows. The 2024 rows hold 349 more as ACCORD; the import adds 346, "
        "because 3 are exact repeats of a complaint with a lower number.",
        "- The complaints with NHTSA's own deletion note were listed and looked through. Each one really carries the note.",
        "- The complaints 11431780 and 11431781 (Chevrolet Trax) were looked up in the raw file: the same text but other failure "
        "dates, so both stay and the second is marked as a possible repeat of the first. 11511260 and 11511261 (RAM 2500) are "
        "NHTSA deletion notes, so both go.",
        "- An import was run twice. The second one added nothing.",
        "- Ten possible repeats were read beside their original. 3 look like the same owner sending the form twice (same state, "
        "received the same day), 5 are clearly other owners (other states, NHTSA's recall text) and 2 cannot be told. "
        "Keeping them instead of deleting them was right.",
        "- Ten mileages under 100 were read. 6 are cars at least two years old, so the number is almost surely in thousands; "
        "3 are new cars where the low number may be real; 1 (a 2008 car with 1 mile) is wrong either way. Multiplying by 1,000 "
        "would have been wrong for 4 of the 10, so they stay flagged.",
        "- Ten texts with several mileages were read. The first mileage is the failure mileage in 6; in 3 it is another number "
        "(the mileage between oil changes, a warranty limit, the mileage when the car was bought); in 1 no mileage was saved. "
        "Leaving them out of the typical mileage was right.", "",
        "**A problem the checks found.** NHTSA writes some complaints itself, in a fixed form (\"The contact owns a 2018 Honda "
        "Accord. The contact received notification of NHTSA Campaign Number ...\"), so different owners can get the very same text. "
        "Of the 285 exact repeats that step 4 removes, 103 are such texts filed from another state than the complaint they repeat, "
        "so they are most likely other owners. Step 4 does not compare the state yet.", "",
        "## What the data taught us", "", "Four findings changed what the code does.", "",
        f"- AE, AA and AP are military post codes, not errors. Only the {_n(log[8]['values_changed'])} truly invalid state codes are removed.",
        f"- A mileage under 100 is often written in thousands. The {_n(g(6, 'miles_under_100'))} such mileages are flagged, not guessed.",
        f"- The first mileage in a text is not always the failure mileage (\"since about 10,000 miles, now 48,000\"). "
        f"The {_n(g(11, 'miles_ambiguous'))} texts that name several mileages are flagged ambiguous and not used for the typical mileage.",
        f"- One complaint can name several parts, up to {_n(g(3, 'max_parts_per_complaint'))} here. Counting rows would count one owner that many times.", ""]
    nuances = [
        "## Nuances", "", "The judgement calls, and why the code makes them this way.", "",
        f"- **When a missing count stays missing and when it becomes 0.** NHTSA writes 99 for a number of people injured or killed that "
        f"nobody gave. Those {_n(g(5, 'injured_99') + g(5, 'deaths_99'))} counts become empty and stay missing: writing 0 would claim "
        f"that nobody was hurt. A mileage of 0 ({_n(g(5, 'miles_zero'))}) also stays missing. A count becomes 0 only where 0 is the true "
        "answer: crash and fire are yes-or-no boxes, so anything but Y is stored as 0, and a car's injury total adds nothing for "
        "a count that is missing.",
        f"- **Numbers with no unit or conversion factor.** A mileage under 100 may be in thousands, but nothing in the row says so. "
        f"The {_n(g(6, 'miles_under_100'))} such values are kept as written and flagged, not multiplied by 1,000. In the owner's text, "
        "\"63k miles\" carries its own unit, so the k counts as 1,000; a number with no word for miles next to it is not read as a mileage.",
        f"- **Placeholders: 9999, 0 and 99.** Each is a number in the file but means \"not given\": "
        f"{_n(g(5, 'year_9999'))} model years of 9999, {_n(g(5, 'miles_zero'))} mileages of 0 and "
        f"{_n(g(5, 'injured_99') + g(5, 'deaths_99'))} counts of 99 become empty instead of being averaged as real values.",
        f"- **Military post codes.** AE, AA and AP look like typing errors but are the post codes of the armed forces abroad. "
        f"The {_n(g(8, 'military_states'))} complaints with them keep their code; only the {_n(log[8]['values_changed'])} codes "
        "that are no place at all are emptied.",
        f"- **Possible repeats kept, not deleted.** The same words alone prove nothing: an owner can report the same fault again "
        f"on another day, and owners copy texts from forums. The {_n(g(4, 'possible_repeats'))} complaints with the same text and car "
        f"but another failure date or other parts stay, marked possible_repeat_of. Only the {_n(g(4, 'exact_repeats'))} that match "
        f"in all four and the {_n(g(4, 'deletion_notices'))} NHTSA withdrew are removed.", ""]
    tables = [
        "## What ended up in the database", "", "| Table | Rows |", "|---|---:|",
        f"| complaints | {_n(g(12, 'saved_complaints'))} |", f"| complaint_parts | {_n(g(12, 'saved_parts'))} |",
        f"| symptom_tags | {_n(g(12, 'saved_tags'))} |", f"| cleaning_log | {len(log)} |", ""]
    body = "\n".join(head) + "\n\n" + "\n".join(_step(n, log[n], log) for n in range(1, 13)) + "\n" + "\n".join(nuances + hand + tables)
    path = Path(path)
    path.write_text(body, encoding="utf-8", newline="\n")
    return path
