import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

RAW_ZIP = ROOT / "data" / "raw" / "COMPLAINTS_RECEIVED_2020-2024.zip"
BODY_TYPES_CSV = ROOT / "data" / "reference" / "body_types.csv"
DEMO_TSV = ROOT / "data" / "reference" / "demo_rows.tsv"  # three raw lines of the NHTSA file, exactly as they are in it
DB_PATH = ROOT / "autosignal.db"
BASE_WINDOW = ("20200101", "20231231")
IMPORT_WINDOW = ("20240101", "20241231")
FEATURED = ("HONDA", "Accord", 2018)


def smtp():
    """SMTP settings from the environment, or None when any value is empty."""
    cfg = {k: os.environ.get("SMTP_" + k.upper(), "") for k in ("host", "port", "user", "password", "from")}
    return cfg if all(cfg.values()) else None
