import re

import pandas as pd

ACRONYMS = {"ABS", "ACC", "AEB", "CMBS", "VIN", "NHTSA", "GPS", "USB", "TPMS", "ECU", "CVT", "EV", "SUV"}
# The pronoun I (also the i of i'm, i've, i'll, i'd) and the acronyms, wherever they stand as a word. One pattern per word,
# with the "not inside a word" check at the end: a pattern that starts with plain letters is found many times faster.
_WORDS = [(w.lower(), w,  # loop: the fixed word list
           re.compile(rf"{w.lower()}\b(?<!\w{w.lower()})")) for w in ["I", *sorted(ACRONYMS)]]
REDACTION = re.compile(r"\[X{3,}\]|\(X{3,}\)|\bX{4,}\b")  # [XXX], (XXX), XXXX or longer
LOW_REDACTION = re.compile(REDACTION.pattern.replace("X", "x"))  # the same, once the text is in lower case
SPACES = re.compile(r"\s+")
SPACE_RUNS = re.compile(" {2,}")
OTHER_SPACES = re.compile("[\t\n\x0b\x0c\r\x1c-\x1f]")
_TEXT_START = re.compile(r"\A\s*[a-z]")  # the first letter of the text
_SENTENCE_START = re.compile(r"[.!?]\s+[a-z]")
BAD_CHARS = re.compile("[\ufffd\x80-\x9f]")
# the first digit stands alone: a pattern that must start with a digit is found five times faster
MILES = re.compile(r"(\d(?:\d{0,2}(?:,\d{3})+|\d*))\s*(k)?\s*(?:miles|mileage|mi\b)", re.I)

SIGNS = {name: re.compile(p, re.I) for name, p in {
    "Automatic braking error": r"collision mitigation|cmbs|emergency brak",
    "Brakes on its own": r"brak\w* (?:by itself|on its own)|phantom|slamm?ed on (?:the )?brakes",
    "Screen or infotainment": r"screen|infotainment|radio|display|carplay",
    "Steering": r"steering",
    "Stalling": r"stall",
    "Check engine light": r"check engine",
    "Airbag": r"airbag|air bag",
    "Oil": r"\boil\b",
    "Transmission": r"transmission|shift",
    "Battery": r"battery",
}.items()}

# A sign made of plain words is found by looking for those words. The two real patterns get words that every match must hold,
# so most texts are skipped without running the pattern.
PLAIN_SIGNS = {name: p.pattern.split("|") for name, p in SIGNS.items() if re.fullmatch(r"[a-z |]+", p.pattern)}  # loop: the fixed sign list
SIGN_HINTS = PLAIN_SIGNS | {"Brakes on its own": ["itself", "its own", "phantom", "med on"], "Oil": ["oil"]}


def _upper(m: re.Match) -> str:
    return m[0].upper()


def sentence_case(s: pd.Series) -> pd.Series:
    """Lower-case, then capital after . ! ? and for I and the acronyms; redactions keep their capitals."""
    out = s.str.lower()
    red = out.str.contains("xxx", regex=False)  # cheap test first: most texts hold no redaction
    out.loc[red] = out[red].str.replace(LOW_REDACTION, _upper, regex=True)
    for low, word, pattern in _WORDS:  # loop: a fixed list of rules, one pattern per word
        out = out.str.replace(pattern, word, regex=True)
    return out.str.replace(_TEXT_START, _upper, regex=True).str.replace(_SENTENCE_START, _upper, regex=True)


def miles_in(texts: pd.Series) -> tuple[pd.Series, pd.Series]:
    """First mileage in each text if it is 100 to 500,000; ambiguous when 2+ different such mileages appear."""
    m = texts.str.extractall(MILES)
    digits = m[0].str.replace(",", "", regex=False)
    # more than nine digits is far out of range: a stand-in value keeps int64 from overflowing
    v = digits.where(digits.str.len() <= 9, "10000000000").astype("int64") * m[1].notna().map({True: 1000, False: 1})
    ok = v.between(100, 500_000)
    first = v.groupby(level=0).first()
    val = first.where(first.between(100, 500_000)).reindex(texts.index).astype("Int64")
    amb = (v[ok].groupby(level=0).nunique() >= 2).reindex(texts.index, fill_value=False)
    return val, amb


def one_space(s: pd.Series) -> pd.Series:
    """Ends trimmed, every run of whitespace one plain space."""
    s = s.str.strip()
    other = ~s.str.isascii() | s.str.contains(OTHER_SPACES)  # whitespace that is not a plain space
    runs = ~other & s.str.contains("  ", regex=False)  # only plain spaces: a much faster pattern does the same
    s.loc[runs] = s[runs].str.replace(SPACE_RUNS, " ", regex=True)
    s.loc[other] = s[other].str.replace(SPACES, " ", regex=True)
    return s


def all_caps(s: pd.Series) -> pd.Series:
    up = s.str.upper()
    return (s == up) & (up != s.str.lower())


def clean_texts(raw: pd.Series) -> tuple[pd.Series, ...]:
    """Step 9: the clean texts, and which ones had broken characters, only odd spaces, all capitals, a redaction."""
    bad = ~raw.str.isascii()  # cheap test first, here and for the redactions
    bad.loc[bad] = raw[bad].str.contains(BAD_CHARS)
    tidy = one_space(raw.mask(bad, raw[bad].str.replace(BAD_CHARS, "", regex=True)))
    caps = all_caps(tidy)
    spaces = (tidy != raw) & ~bad
    redacted = raw.str.contains("XXX", regex=False)
    redacted.loc[redacted] = raw[redacted].str.contains(REDACTION)
    return tidy.mask(caps, sentence_case(tidy[caps])), bad, spaces, caps, redacted


def read_texts(texts: pd.Series, want_miles: pd.Series) -> tuple[pd.Series, ...]:
    """Step 11: the mileage and whether it is ambiguous (where wanted), then one yes/no Series per sign."""
    low = texts.str.lower()
    look = want_miles & low.str.contains("mi", regex=False)  # every mileage word holds "mi"
    val, amb = miles_in(texts[look])
    signs = []
    for name, p in SIGNS.items():  # loop: a fixed list of rules, the ten signs
        hit = pd.concat([low.str.contains(w, regex=False) for w in SIGN_HINTS[name]], axis=1).any(axis=1)  # loop: the sign's few words
        if name not in PLAIN_SIGNS:
            hit.loc[hit] = low[hit].str.contains(p)
        signs.append(hit)
    return val.reindex(texts.index), amb.reindex(texts.index, fill_value=False), *signs
