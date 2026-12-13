"""Read the cleaned complaints from Parquet: only the columns and rows a question needs.

    python tools/read_parquet.py --make HONDA --year 2018
    python tools/read_parquet.py --make HONDA --year 2018 --benchmark   # also a full read, to compare

data/clean/complaints.parquet is written by step 12 of every pipeline run and every import.
"""
import argparse
import time
from pathlib import Path

import pandas as pd

PARQUET = Path(__file__).resolve().parent.parent / "data" / "clean" / "complaints.parquet"
COLUMNS = ["odino", "make", "family", "model_year", "fail_date", "miles", "crash", "fire"]


def read(path: Path, make: str, year: int | None) -> pd.DataFrame:
    """One make (and model year): only the listed columns are read, and the rows are filtered by `filters=` as they are read."""
    filters = [("make", "==", make.upper())] + ([("model_year", "==", year)] if year else [])
    return pd.read_parquet(path, columns=COLUMNS, filters=filters)


def _timed(read_it):
    t = time.perf_counter()
    df = read_it()
    return df, time.perf_counter() - t


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--make", required=True)
    ap.add_argument("--year", type=int)
    ap.add_argument("--file", type=Path, default=PARQUET)
    ap.add_argument("--benchmark", action="store_true", help="also read the whole file and compare")
    a = ap.parse_args(argv)
    if not a.file.exists():
        raise SystemExit(f"{a.file} is missing: run the pipeline first (python -m autosignal.pipeline).")
    part, t_part = _timed(lambda: read(a.file, a.make, a.year))
    mb = lambda df: df.memory_usage(deep=True).sum() / 1e6
    print(f"{'':<22}{'rows':>12}{'columns':>9}{'memory':>12}{'time':>10}")
    if a.benchmark:
        full, t_full = _timed(lambda: pd.read_parquet(a.file))
        print(f"{'full read':<22}{len(full):>12,}{full.shape[1]:>9}{mb(full):>9.1f} MB{t_full:>8.2f} s")
    print(f"{f'{a.make.upper()} {a.year or ''}'.strip():<22}{len(part):>12,}{part.shape[1]:>9}{mb(part):>9.1f} MB{t_part:>8.2f} s")
    print(f"\ncolumns read: {', '.join(COLUMNS)}")
    print(part.head(5).to_string(index=False))


if __name__ == "__main__":
    main()
