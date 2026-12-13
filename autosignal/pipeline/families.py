import csv
import re
from pathlib import Path

import pandas as pd

from .text import one_space

# Whole names that no general rule gets right (key: upper-case raw name, spaces collapsed).
NAMES = {
    "TOWN AND COUNTRY": "Town & Country", "MUSTANG MACH E": "Mustang Mach-E", "MUSTANG MACH-E": "Mustang Mach-E",
    "I3": "i3", "I3 REX": "i3", "I3S": "i3", "I4": "i4", "I5": "i5", "I7": "i7", "I8": "i8", "IX": "iX", "IX3": "iX3",
    "E-TRON": "e-tron", "E-TRON GT": "e-tron GT", "ID.4": "ID.4", "ID.BUZZ": "ID. Buzz", "ID. BUZZ": "ID. Buzz",
    "C/K 1500": "C/K 1500", "CR-V": "CR-V", "HR-V": "HR-V", "BR-Z": "BRZ", "F-150": "F-150",
}
# Single words kept in capitals although they hold a vowel, or written in a special way.
WORDS = {"GTI": "GTI", "GLI": "GLI", "EUV": "EUV", "ESV": "ESV", "EXT": "EXT", "BEV": "BEV", "PHEV": "PHEV", "HEV": "HEV",
         "SRT": "SRT", "SVT": "SVT", "AMG": "AMG", "TRD": "TRD", "4XE": "4xe", "SUV": "SUV", "SXT": "SXT",
         "ECOSPORT": "EcoSport", "PROMASTER": "ProMaster", "SI": "Si", "FE": "Fe"}
SMALL = {"IN", "OF", "TO", "ON", "AT"}  # two-letter words that are not initials
# Three-letter names that are words; any other short letters-only token is an initialism (CTS, ATS, GLE, MKZ).
WORDS3 = set("AND RAM FIT RIO MAX VUE ION SKY EOS CAR AIR POD BAY NEW BUS RED ALL BIG ACE VAN LOW ERA PRO DEL SOL TEX ECO "
             "BED TOW CAB REX FOX OAK CUP PUP GUY JAY REV KIA SUN TOP".split())


def _word(t: str) -> str:
    if t in WORDS:
        return WORDS[t]
    if not t or t.isdigit() or not t[0].isalnum():
        return t
    if t.isalpha():
        return t.capitalize() if t in SMALL or t in WORDS3 or len(t) > 3 else t
    if re.fullmatch(r"[A-Z]{4,}\d+", t) or re.fullmatch(r"\d+[A-Z]{3,}", t):  # MAZDA3, 4RUNNER
        return re.sub(r"[A-Z]+", lambda m: m.group().capitalize(), t)
    return t  # RAV4, XC60, 328I, 500X


TOKEN = re.compile(r"[^ \-./]+")  # the words between spaces, dashes, dots and slashes
SPACES = re.compile(r"\s+")


def _title(raw: pd.Series) -> pd.Series:
    """Title case with initials and model codes kept in capitals: RAV4, CR-V, CTS, MKZ, Mazda3, Santa Fe."""
    return raw.str.replace(TOKEN, lambda m: _word(m[0]), regex=True)


# The Appendix B make rules. Each pattern is anchored at the start of the upper-case model name.
BMW_SERIES = re.compile(r"\A(?:M?([1-8])(?:\d\d)?[A-Z]{0,3}(?:\s|$)|([1-8]) SERIES)")
BMW_X = re.compile(r"\AX([1-7])(?!\d)")
BMW_PLUGIN = re.compile(r"(?<!\d)(?!(?:325|528)E\b)\d{2,3}L?X?E\b")  # 330E, X5 XDRIVE45E; 325E and 528E are old petrol cars
# group 2: an E right after the number, C350E: plug-in hybrid; B250E: battery car
MERCEDES = re.compile(r"\A(GL[ABCEKS]|CL[AKS]|SL[CK]?|GL|ML|EQ[A-Z]|[CESABG])\s?-?\d{2,3}(?!\d)(\s?E\b)?")
LEXUS = re.compile(r"\A(ES|IS|GS|LS|RX|NX|GX|LX|UX|CT|LC|RC|SC)(?=\s|\d|$)")
LEXUS_HYBRID = re.compile(r"\d{3}HL?\b")  # RX450H, LS600HL
INFINITI = re.compile(r"\A(QX|Q)\s?(\d{2})(?!\d)")
SUPER_DUTY = re.compile(r"\AF-?([2-5]50)(?:\s?(?:SD|SUPER\s?DUTY))?\Z")


def _rules(raw: pd.Series, make: pd.Series) -> pd.Series:
    """The Appendix B rule family for each model, or NaN when no rule matches."""
    base, hybrid = pd.Series(pd.NA, index=raw.index, dtype=object), raw.str.contains("HYBRID", regex=False)
    bmw = make == "BMW"
    x, series = raw[bmw].str.extract(BMW_X)[0], raw[bmw].str.extract(BMW_SERIES)
    base[bmw] = ("X" + x).fillna(series[0].fillna(series[1]) + " Series")
    hybrid[bmw] |= raw[bmw].str.contains(BMW_PLUGIN)
    benz = make == "MERCEDES-BENZ"
    m = raw[benz].str.extract(MERCEDES)
    base[benz] = m[0].where(m[0].str.len() != 1, m[0] + "-Class").mask(m[0] == "ML", "M-Class")
    lexus = make == "LEXUS"
    base[lexus] = raw[lexus].str.extract(LEXUS)[0]
    hybrid[lexus] |= raw[lexus].str.contains(LEXUS_HYBRID)
    q = make == "INFINITI"
    m2 = raw[q].str.extract(INFINITI)
    base[q] = m2[0] + m2[1]
    out = base.mask(hybrid, base + " Hybrid")
    out[benz] = out[benz].mask(m[1].notna(), base[benz] + m[0].eq("B").map({True: " Electric", False: " Hybrid"}))
    out[benz] = out[benz].mask(raw[benz].str.startswith("SPRINTER"), "Sprinter")
    ford = make == "FORD"
    out[ford] = "F-" + raw[ford].str.extract(SUPER_DUTY)[0] + " Super Duty"
    return out


# Other spellings of the same make in the file (checked on the base window: only Mercedes-Benz is a car make with one).
MAKES = {"MERCEDES BENZ": "MERCEDES-BENZ", "MERCEDES-BENz": "MERCEDES-BENZ"}


def families(make: pd.Series, model: pd.Series) -> pd.Series:
    """Display family per raw (make, model): Appendix B rules, else title case. UNKNOWN or blank model -> NaN."""
    raw = one_space(model.astype(str).str.upper()).str.replace(r"^REDUNDANT ", "", regex=True)
    rule = _rules(raw, make.astype(str).str.upper().replace(MAKES))
    return raw.map(NAMES).fillna(rule).fillna(_title(raw)).mask(raw.isin(["", "UNKNOWN"]))


def family_of(make: str, model: str) -> str | None:
    """One (make, model); None for UNKNOWN or blank."""
    f = families(pd.Series([make]), pd.Series([model]))[0]
    return None if pd.isna(f) else f


def load_body_types(path) -> dict[tuple[str, str], str | None]:
    """(make, family) -> body, with None where the CSV leaves the body empty."""
    with open(path, newline="", encoding="utf-8") as f:
        return {(r["make"], r["family"]): r["body"] or None for r in csv.DictReader(f)}  # loop: the hand-made list, about 300 rows
