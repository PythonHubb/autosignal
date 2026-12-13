"""Build tests/fixtures/sample_raw.tsv: real raw lines (unchanged) from the 2020-2024 zip.

Run from the project root: python tools/make_fixture.py
"""
import random
import sys
import zipfile
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from autosignal.config import BASE_WINDOW, RAW_ZIP  # noqa: E402

OUT = ROOT / "tests" / "fixtures" / "sample_raw.tsv"
# 0-based field positions in the flat file (CMPL.txt field number - 1)
ODINO, MAKE, MODEL, YEAR, FAILDATE, STATE, LDATE, MILES, CDESCR, SPEED, PTYPE = 1, 3, 4, 5, 7, 13, 16, 17, 19, 31, 45
FIXED_ODINOS = ["11322483", "11469330", "11292384", "11322162", "11400077", "11400078"]

# step 4: kept and flagged; two NHTSA deletion notices; a notice and its original; an exact repeat
REPEATS = ["11431780", "11431781", "11511260", "11511261", "11425551", "11425563", "11298282", "11298291"]


def main():
    with zipfile.ZipFile(RAW_ZIP) as z:
        raw = z.open(z.namelist()[0]).read().split(b"\n")
    if raw and raw[-1] == b"":
        raw.pop()
    rows = [(l, l.decode("utf-8", "replace").rstrip("\r").split("\t")) for l in raw]
    by_odino = defaultdict(list)
    for i, (_, f) in enumerate(rows):
        by_odino[f[ODINO]].append(i)

    def in_base(f):
        return BASE_WINDOW[0] <= f[LDATE] <= BASE_WINDOW[1]

    def veh(f):
        return f[PTYPE] == "V" and in_base(f)

    def first(pred, n=1, skip=()):
        """ODINOs of the first n rows (file order) matching pred, not already in skip."""
        found = []
        for _, f in rows:
            if pred(f) and f[ODINO] not in skip and f[ODINO] not in found:
                found.append(f[ODINO])
                if len(found) == n:
                    return found
        raise SystemExit(f"fixture: not enough rows for {pred}")

    def num(s):
        return int(s) if s.isdigit() else -1

    picked = list(FIXED_ODINOS)
    for t in "TEC":
        picked += first(lambda f, t=t: f[PTYPE] == t and in_base(f), skip=picked)
    cases = [
        lambda f: veh(f) and f[YEAR] == "9999",
        lambda f: veh(f) and f[MILES] == "0",
        lambda f: veh(f) and num(f[MILES]) > 500000,
        lambda f: veh(f) and f[SPEED] == "999",
        lambda f: veh(f) and f[MILES] == "9848609",
        lambda f: veh(f) and f[STATE] == "00",
        lambda f: veh(f) and f[STATE] == "AE",
        lambda f: veh(f) and f[FAILDATE].isdigit() and 0 < int(f[FAILDATE]) < 19900101,
        lambda f: veh(f) and f[FAILDATE].isdigit() and f[FAILDATE] > f[LDATE],  # failed after received
        lambda f: veh(f) and len(f[CDESCR]) > 60 and f[CDESCR] == f[CDESCR].upper(),
        lambda f: veh(f) and "[XXX]" in f[CDESCR],
    ]
    for c in cases:
        picked += first(c, skip=picked)
    # Decision 47
    accord = lambda f: veh(f) and f[MAKE] == "HONDA" and f[MODEL] == "ACCORD" and f[YEAR] == "2018"
    picked += first(accord, 6, picked)
    picked += first(lambda f: veh(f) and f[MAKE] == "MERCEDES-BENZ" and f[MODEL].upper() in ("C300", "C 300", "C-CLASS"), 2, picked)
    picked += first(lambda f: veh(f) and "/" in f[MODEL], 2, picked)
    counts = defaultdict(set)
    for _, f in rows:
        counts[(f[MAKE], f[MODEL], f[YEAR])].add(f[ODINO])
    single = first(lambda f: veh(f) and len(counts[(f[MAKE], f[MODEL], f[YEAR])]) == 1, skip=picked)
    picked += single
    print("one-complaint car:", next(f[MAKE:YEAR + 1] for _, f in rows if f[ODINO] == single[0]))
    in2024 = lambda f: f[PTYPE] == "V" and f[LDATE].startswith("2024")
    picked += first(lambda f: in2024(f) and f[MAKE] == "HONDA" and f[MODEL] == "ACCORD", 8, picked)
    picked += first(lambda f: in2024(f) and f[MAKE] == "TOYOTA" and f[MODEL] == "CAMRY", 6, picked)
    picked += first(in2024, 8, picked)

    picked += REPEATS

    keep = {i for o in picked for i in by_odino[o]}
    keep |= set(random.Random(7).sample(range(len(rows)), 250))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "wb") as out:  # bytes in, bytes out: lines stay exactly as in the zip
        for i in sorted(keep):
            out.write(rows[i][0] + b"\n")
    print(f"{len(keep)} rows, {OUT.stat().st_size} bytes -> {OUT}")


if __name__ == "__main__":
    main()
