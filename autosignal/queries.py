"""Read queries behind the API. Every function takes an open connection and returns plain dicts and lists."""
import re
from datetime import datetime
from pathlib import Path
from collections import defaultdict

import pandas as pd

from .config import DEMO_TSV
from .db import BASE_TABLES
from .pipeline.charts import CHART_OF, load_log
from .pipeline.report import ALT, CHART_WHY, STEP_TEXT, fixes, found, headline, plain_example
from .pipeline.text import SIGNS

# part_group -> (hotspot anchor, label), spec Appendix A
PART_ANCHOR = {
    "FORWARD COLLISION AVOIDANCE": ("front", "Collision avoidance"), "LANE DEPARTURE": ("wind", "Lane keeping camera"),
    "VEHICLE SPEED CONTROL": ("steer", "Cruise and speed control"), "BACK OVER PREVENTION": ("rear", "Rear camera and sensors"),
    "ELECTRICAL SYSTEM": ("dash", "Electrical system"), "SERVICE BRAKES": ("wF", "Brakes"), "SERVICE BRAKES, AIR": ("wF", "Brakes"),
    "SERVICE BRAKES, HYDRAULIC": ("wF", "Brakes"), "PARKING BRAKE": ("wF", "Brakes"), "WHEELS": ("wF", "Wheels and tyres"),
    "TIRES": ("wF", "Wheels and tyres"), "ENGINE": ("hood", "Engine"), "ENGINE AND ENGINE COOLING": ("hood", "Engine"),
    "FUEL/PROPULSION SYSTEM": ("fuel", "Fuel and propulsion"), "FUEL SYSTEM, GASOLINE": ("fuel", "Fuel and propulsion"),
    "FUEL SYSTEM, DIESEL": ("fuel", "Fuel and propulsion"), "POWER TRAIN": ("under", "Transmission and drivetrain"),
    "STRUCTURE": ("roof", "Body and structure"), "AIR BAGS": ("cabin", "Airbags"), "STEERING": ("steer", "Steering"),
    "SEAT BELTS": ("seats", "Seats and belts"), "SEATS": ("seats", "Seats and belts"), "VISIBILITY": ("wind", "Windows, mirrors and wipers"),
    "VISIBILITY/WIPER": ("wind", "Windows, mirrors and wipers"), "SUSPENSION": ("wR", "Suspension"),
    "EXTERIOR LIGHTING": ("head", "Lights"), "ELECTRONIC STABILITY CONTROL (ESC)": ("wR", "Stability control"),
    "TRACTION CONTROL SYSTEM": ("wR", "Stability control"),
}
ANCHORS = {a for a, _ in PART_ANCHOR.values()}
ANCHOR_OF = pd.DataFrame(PART_ANCHOR, index=["anchor", "label"]).T.rename_axis("part_group").reset_index()
PAGE = 4
MIN_YEAR_N, MAX_YEARS = 10, 8
INITIALISMS = {"BMW", "GMC", "RAM", "MINI", "KTM"}
# a mileage counts unless it is flagged; the text mileage fills in when the MILES column is empty
MILES_SQL = "CASE WHEN c.miles_flag IS NULL THEN COALESCE(c.miles, c.miles_text) END"
MONTHS = ["January", "April", "July", "October"], ["March", "June", "September", "December"]


def make_name(make: str) -> str:
    cap = lambda w: w if w in INITIALISMS else w.capitalize()
    return " ".join("-".join(cap(p) for p in word.split("-")) for word in make.split(" "))


def part_labels(groups: pd.Series) -> pd.Series:
    """part_label for a whole column."""
    named = groups.map(ANCHOR_OF.set_index("part_group")["label"])
    return named.fillna(groups.where(~groups.str.isupper(), groups.str.capitalize()))


def part_label(group: str) -> str:
    return PART_ANCHOR[group][1] if group in PART_ANCHOR else (group.lower().capitalize() if group.isupper() else group)


def pick_years(counts: dict[int, int], requested: int | None = None) -> list[int]:
    """Newest 8 years with at least 10 complaints (else the newest 8 with any), ascending, the requested year always in."""
    newest = sorted(counts, reverse=True)
    years = [y for y in newest if counts[y] >= MIN_YEAR_N][:MAX_YEARS] or newest[:MAX_YEARS]
    if requested is not None and requested not in years:
        years.append(requested)
    return sorted(years)


def family_body(con, make, family) -> str | None:
    r = con.execute("""SELECT body_type FROM complaints WHERE make = ? AND family = ? AND body_type IS NOT NULL
        GROUP BY body_type ORDER BY COUNT(*) DESC LIMIT 1""", (make, family)).fetchone()
    return r[0] if r else None


def _squash(s: str) -> str:
    return re.sub(r"[\s\-]+", "", s.lower())


_pairs: dict = {}  # database file -> (run ids it was read at, make, family, complaints n and make+family squashed)
_logs: dict = {}  # (database file, static folder) -> (run ids it was read at, the Cleaning Studio's data)


def _state(con) -> tuple[str, tuple]:
    """The database file and the runs it has seen: a run or import writes a new run id to the log."""
    path = con.execute("PRAGMA database_list").fetchone()["file"]
    return path, tuple(r[0] for r in con.execute("SELECT run_id FROM cleaning_log WHERE step = 12 ORDER BY rowid"))  # shortcut: rows written outside a run are not noticed


def _car_pairs(con) -> pd.DataFrame:
    """Every make and family with its complaint count. Read once per database state."""
    path, state = _state(con)
    if _pairs.get(path, (None,))[0] != state:
        pairs = pd.read_sql_query("""SELECT make, family, COUNT(*) n FROM complaints WHERE family IS NOT NULL AND model_year IS NOT NULL
            GROUP BY make, family""", con)
        _pairs[path] = (state, pairs.assign(key=(pairs["make"] + pairs["family"]).str.lower().str.replace(r"[\s\-]+", "", regex=True)))
    return _pairs[path][1]


NICKNAMES = {"chevy": "chevrolet", "vw": "volkswagen"}


def vehicles(con, q: str) -> list[dict]:
    """Cars whose make and family hold every typed word (spaces and hyphens ignored); a typed model year picks the year to open."""
    typed = q.split()
    words = [w for w in typed if not re.fullmatch(r"(19[7-9]|20[0-3])\d", w)]
    asked = [int(w) for w in typed if w not in words]
    words = [NICKNAMES.get(w, w) for w in map(_squash, words or typed) if w]
    if not words:
        return []
    pairs = _car_pairs(con)
    hit = pd.concat([pairs["key"].str.contains(w, regex=False) for w in words], axis=1).all(axis=1)  # loop: the typed words
    hits = pairs[hit].sort_values(["n", "make", "family"], ascending=[False, True, True]).head(6)
    out = []
    for make, family, n in hits[["make", "family", "n"]].to_numpy().tolist():  # loop: the six cars shown
        years = {y: c for y, c in con.execute("SELECT model_year, COUNT(*) FROM complaints WHERE make = ? AND family = ? AND model_year IS NOT NULL GROUP BY 1",
                                              (make, family))}
        latest = pick_years(years)[-1]
        out.append({"make": make, "make_name": make_name(make), "family": family, "body": family_body(con, make, family),
                    "complaints": n, "latest_year": latest,
                    "open_year": next((y for y in asked if y in years), latest)})
    return out


def explore(con, body: str) -> list[dict] | None:
    rows = con.execute("""SELECT make, family, COUNT(*) n FROM complaints WHERE body_type = ? AND family IS NOT NULL
        GROUP BY make, family ORDER BY n DESC, make, family LIMIT 6""", (body,)).fetchall()
    return [{"make": r["make"], "make_name": make_name(r["make"]), "family": r["family"], "complaints": r["n"]} for r in rows] or None


def _quarters(con, make, family, year):
    lo = con.execute("SELECT MIN(received_date) FROM complaints").fetchone()[0]  # one aggregate per query keeps the index shortcut
    hi = con.execute("SELECT MAX(received_date) FROM complaints").fetchone()[0]
    q = lambda d: (int(d[:4]), (int(d[5:7]) - 1) // 3)
    (y0, q0), (y1, q1) = q(lo), q(hi)
    have = {(int(r["y"]), r["q"]): r["n"] for r in con.execute("""SELECT substr(received_date, 1, 4) y, (CAST(substr(received_date, 6, 2) AS INTEGER) - 1) / 3 q,
        COUNT(*) n FROM complaints WHERE make = ? AND family = ? AND model_year = ? GROUP BY 1, 2""", (make, family, year))}
    keys = [(y, k) for y in range(y0, y1 + 1) for k in range(4) if (y, k) >= (y0, q0) and (y, k) <= (y1, q1)]
    return lo, hi, [have.get(k, 0) for k in keys], [f"{MONTHS[0][k]} to {MONTHS[1][k]} {y}" for y, k in keys]


def _parts(con, make, family, year):
    p = pd.read_sql_query("""SELECT DISTINCT p.odino, p.part_group FROM complaint_parts p JOIN complaints c ON c.odino = p.odino
        WHERE c.make = ? AND c.family = ? AND c.model_year = ?""", con, params=(make, family, year)).merge(ANCHOR_OF, on="part_group")
    people = p.groupby("anchor")["odino"].nunique().rename("n")
    groups = p.groupby(["anchor", "label"])["odino"].nunique().rename("n").reset_index()
    groups = groups.sort_values(["n", "label"], ascending=[False, True])
    label = groups.groupby("anchor", sort=False)["label"].agg(" / ".join)
    top = people.reset_index().sort_values(["n", "anchor"], ascending=[False, True]).head(8)
    return [{"anchor": a, "label": label[a], "n": n,  # loop: the eight parts shown
             "groups": groups.loc[groups["anchor"] == a, ["label", "n"]].to_dict("records")} for a, n in top.to_numpy().tolist()]


def _marks(text: str, sign: str | None) -> list[list[int]]:
    """Code-point ranges of the sign's matches, widened to whole words and merged."""
    if not sign:
        return []
    word = lambda ch: ch.isalnum() or ch == "_"
    out: list[list[int]] = []
    for m in SIGNS[sign].finditer(text):  # loop: the few matches in one shown text
        a, b = m.start(), m.end()
        while a > 0 and word(text[a - 1]):
            a -= 1
        while b < len(text) and word(text[b]):
            b += 1
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def reports(con, make, family, year, part=None, sign=None, offset=0) -> dict:
    where, args = "c.make = ? AND c.family = ? AND c.model_year = ?", [make, family, year]
    if part:
        groups = [g for g, (a, _) in PART_ANCHOR.items() if a == part]
        where += f" AND EXISTS (SELECT 1 FROM complaint_parts p WHERE p.odino = c.odino AND p.part_group IN ({','.join('?' * len(groups))}))"
        args += groups
    if sign:
        where += " AND EXISTS (SELECT 1 FROM symptom_tags t WHERE t.odino = c.odino AND t.sign = ?)"
        args.append(sign)
    total = con.execute(f"SELECT COUNT(*) FROM complaints c WHERE {where}", args).fetchone()[0]
    order = "ORDER BY (c.text_flag = 'too_short'), c.received_date DESC, c.odino DESC"
    # the page is picked from the index; only its twenty rows are read with their texts
    rows = con.execute(f"""SELECT c.odino, c.text, c.received_date, {MILES_SQL} AS miles,
        (c.miles_flag IS NULL AND c.miles IS NULL AND c.miles_text IS NOT NULL) AS from_text, c.state FROM complaints c
        WHERE c.rowid IN (SELECT c.rowid FROM complaints c WHERE {where} {order} LIMIT ? OFFSET ?) {order}""", args + [PAGE, offset]).fetchall()
    labels: dict = defaultdict(list)
    if rows:
        ids = [r["odino"] for r in rows]
        for p in con.execute(f"SELECT odino, part_group FROM complaint_parts WHERE odino IN ({','.join('?' * len(ids))}) ORDER BY rowid", ids):  # loop: the parts of one page of reports
            lb = part_label(p["part_group"])
            if lb not in labels[p["odino"]]:
                labels[p["odino"]].append(lb)
    return {"total": total, "reports": [{
        "odino": r["odino"], "text": r["text"], "part": ", ".join(labels[r["odino"]]), "received": r["received_date"],
        "miles": r["miles"], "miles_from_text": bool(r["from_text"]), "state": r["state"], "marks": _marks(r["text"] or "", sign)} for r in rows]}


def report(con, make, family, year) -> dict | None:
    """The whole report for one model year; None when the family is unknown."""
    by_year = {r["model_year"]: r["n"] for r in con.execute(
        "SELECT model_year, COUNT(*) n FROM complaints WHERE make = ? AND family = ? AND model_year IS NOT NULL GROUP BY 1", (make, family))}
    if not by_year:
        return None
    car = (make, family, year)
    n, crash, fire, injured = con.execute("""SELECT COUNT(*), COALESCE(SUM(crash), 0), COALESCE(SUM(fire), 0), COALESCE(SUM(injured), 0)
        FROM complaints WHERE make = ? AND family = ? AND model_year = ?""", car).fetchone()
    miles = pd.read_sql_query(f"SELECT {MILES_SQL} AS m FROM complaints c WHERE make = ? AND family = ? AND model_year = ?", con, params=car)["m"].dropna()
    lo, hi, quarters, qlabels = _quarters(con, *car)
    first = reports(con, *car)
    signs = con.execute("""SELECT t.sign, COUNT(DISTINCT t.odino) n FROM symptom_tags t JOIN complaints c ON c.odino = t.odino
        WHERE c.make = ? AND c.family = ? AND c.model_year = ? GROUP BY t.sign ORDER BY n DESC, t.sign LIMIT 6""", car).fetchall()
    return {"make": make, "make_name": make_name(make), "family": family, "year": year, "body": family_body(con, make, family),
            "complaints": n, "crash": int(crash), "injured": int(injured), "fire": int(fire),
            "median_miles": round(miles.median()) if len(miles) else None, "miles_n": len(miles),
            "received_from": lo, "received_to": hi, "by_year": dict(sorted(by_year.items())), "years": pick_years(by_year, year),
            "quarters": quarters, "quarter_labels": qlabels, "parts": _parts(con, *car),
            "signs": [{"sign": r["sign"], "n": r["n"]} for r in signs], "reports": first["reports"], "total_reports": first["total"]}


# ---- studio, follows, notifications ----
def _png_size(path) -> tuple[int, int] | None:
    try:
        with open(path, "rb") as f:
            head = f.read(24)
    except OSError:
        return None
    return (int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")) if head[:8] == b"\x89PNG\r\n\x1a\n" else None


def last_import(con) -> dict | None:
    """The newest import's date; added is the sum of every import since the base run (a later empty import does not hide them)."""
    r = con.execute("SELECT received_to, created_at FROM imports ORDER BY created_at DESC, rowid DESC LIMIT 1").fetchone()
    added = con.execute("""SELECT COALESCE(SUM(rows_out), 0) FROM cleaning_log
        WHERE step = 12 AND run_kind = 'import' AND status = 'ok' AND run_id IN (SELECT run_id FROM imports)""").fetchone()[0]
    return {"received_to": r[0], "added": added, "at": r[1]} if r else None


def top_part(con, where: str, args) -> tuple[str, int] | None:
    """The part label named by most complaints matching where (complaints c); counts complaints, not part rows. "Unknown or other" never wins."""
    p = pd.read_sql_query(f"""SELECT DISTINCT p.odino, p.part_group FROM complaint_parts p JOIN complaints c ON c.odino = p.odino
        WHERE p.part_group NOT IN ('UNKNOWN OR OTHER', 'Other/I am not sure') AND {where}""", con, params=args)
    if p.empty:
        return None
    n = p.assign(label=part_labels(p["part_group"])).groupby("label")["odino"].nunique().rename("n").reset_index()
    label, count = n.sort_values(["n", "label"], ascending=[False, True]).iloc[0]
    return label, int(count)


def _sample(con, odinos: list[str]) -> list[dict]:
    """Three stored complaints, the ones of the raw lines first; long texts cut to 80 characters."""
    cols = [r["name"] for r in con.execute("PRAGMA table_info(complaints)")]
    cut = lambda c: f"substr({c}, 1, 80) || CASE WHEN length({c}) > 80 THEN '\u2026' ELSE '' END AS {c}"
    pick = ", ".join(cut(c) if c in ("text", "text_raw") else c for c in cols)  # loop: the table's columns
    marks = ",".join("?" * len(odinos))
    rows = con.execute(f"SELECT {pick} FROM complaints WHERE odino IN ({marks}) ORDER BY odino", odinos).fetchall()
    rows += con.execute(f"SELECT {pick} FROM complaints WHERE odino NOT IN ({marks}) ORDER BY rowid LIMIT ?", [*odinos, 3 - len(rows)]).fetchall()
    return [dict(zip(cols, r)) for r in rows[:3]]  # loop: three rows


def pipeline_log(con, static_dir) -> dict:
    """The Cleaning Studio's data, read once per database state (it changes only when a run or import finishes)."""
    path, state = _state(con)
    key = (path, str(static_dir))
    charts = Path(static_dir) / "img" / "charts"
    # a run moves its chart files in just after the database: their times are part of the state
    state += tuple(f.stat().st_mtime_ns if f.exists() else 0 for f in (charts / f"{n}_{t}.png" for n in CHART_OF.values() for t in ("dark", "light")))  # loop: the twelve chart files
    if _logs.get(key, (None,))[0] != state:
        _logs[key] = (state, _pipeline_log(con, static_dir))
    return _logs[key][1]


def _pipeline_log(con, static_dir) -> dict:
    """The newest base run, step by step (steps are listed even before the first run)."""
    log = load_log(con)
    raw = DEMO_TSV.read_text(encoding="utf-8").splitlines()[:3]
    steps_out = []
    for n, t in STEP_TEXT.items():  # loop: the twelve steps
        e = log.get(n)
        chart = None
        if e and n in CHART_OF:
            name = CHART_OF[n]
            size = _png_size(static_dir / "img" / "charts" / f"{name}_dark.png")
            if size and (static_dir / "img" / "charts" / f"{name}_light.png").exists():
                v = lambda t: int((static_dir / "img" / "charts" / f"{name}_{t}.png").stat().st_mtime)  # a new picture gets a new address
                chart = {"dark": f"/static/img/charts/{name}_dark.png?v={v('dark')}", "light": f"/static/img/charts/{name}_light.png?v={v('light')}",
                         "width": size[0], "height": size[1], "alt": ALT[name], "why": CHART_WHY[name][0]}
        big = headline(n, e) if e else (None, None)
        steps_out.append({"number": n, "name": t["name"], "n": big[0], "unit": big[1], "found": found(n, e) if e else "", "why": t["why"],
                          "plain_name": t["plain_name"], "plain": t["plain"], "rows_left": e["rows_out"] if e else None,
                          "example": plain_example(n, log) if e else None, "code": t["code"], "examples": e["examples"] if e else [], "chart": chart})
    g = lambda s, k: log[s]["counts"].get(k, 0) if s in log else None
    labels = ["Raw rows", "Vehicles only", "One per complaint", "Repeats removed"]
    return {
        "has_run": bool(log), "steps": steps_out,
        "funnel": [{"label": lb, "n": log[i + 1]["rows_out"]} for i, lb in enumerate(labels)] if log else [],
        "raw_rows_in_file": log[1]["rows_in"] if log else None,
        # seconds per step, for the run bar
        "durations": [(datetime.fromisoformat(log[n]["finished_at"]) - datetime.fromisoformat(log[n]["started_at"])).total_seconds() for n in STEP_TEXT] if log else None,
        "repaired": sum(log[i]["values_changed"] for i in (5, 6, 7, 8, 11)) if log else 0,
        "fixes": len(fixes(log)) if log else None,
        "tables": {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in BASE_TABLES},
        "columns": {t: [r["name"] for r in con.execute(f"PRAGMA table_info({t})")] for t in BASE_TABLES},
        "raw_lines": raw,
        "sample": _sample(con, list(dict.fromkeys(line.split("\t")[1] for line in raw))) if log else [],
        "checked": {"bad_states": log[8]["values_changed"] if log else None,
                    "bad_state_codes": list(log[8]["counts"].get("bad_states", {})) if 8 in log else [], "miles_under_100": g(6, "miles_under_100"),
                    "miles_ambiguous": g(11, "miles_ambiguous"), "max_parts": g(3, "max_parts_per_complaint")},
        "last_import": last_import(con)}


def follows(con) -> dict:
    imp = last_import(con)
    new_run = "source_run IN (SELECT run_id FROM imports)"
    items = []
    for make, family, year in con.execute("SELECT make, family, model_year FROM follows ORDER BY created_at DESC, rowid DESC").fetchall():  # loop: the followed cars
        car = (make, family, year)
        total = con.execute("SELECT COUNT(*) FROM complaints WHERE make = ? AND family = ? AND model_year = ?", car).fetchone()[0]
        new = con.execute(f"SELECT COUNT(*) FROM complaints WHERE {new_run} AND make = ? AND family = ? AND model_year = ?", car).fetchone()[0]
        top = latest = monthly = None
        if new:
            t = top_part(con, f"c.{new_run} AND c.make = ? AND c.family = ? AND c.model_year = ?", car)
            top = {"label": t[0], "n": t[1]} if t else None
            r = con.execute(f"""SELECT odino, received_date, text FROM complaints WHERE {new_run} AND make = ? AND family = ? AND model_year = ?
                ORDER BY received_date DESC, odino DESC LIMIT 1""", car).fetchone()
            latest = {"odino": r["odino"], "received": r["received_date"], "text": r["text"]}
            by = {int(m): n for m, n in con.execute(f"""SELECT CAST(substr(received_date, 6, 2) AS INTEGER), COUNT(*) FROM complaints
                WHERE {new_run} AND make = ? AND family = ? AND model_year = ? AND substr(received_date, 1, 4) = ? GROUP BY 1""",
                                                      car + (imp["received_to"][:4],))}
            monthly = [by.get(m, 0) for m in range(1, 13)]
        items.append({"make": make, "make_name": make_name(make), "family": family, "year": year, "body": family_body(con, make, family),
                      "complaints": total, "new": new, "top_new": top, "latest": latest, "monthly_new": monthly})
    return {"items": items, "last_import": imp,
            "received_to": imp["received_to"] if imp else con.execute("SELECT MAX(received_date) FROM complaints").fetchone()[0]}


def set_follow(con, make, family, year, following: bool, now: str) -> int:
    if following:
        con.execute("INSERT OR IGNORE INTO follows VALUES (?,?,?,?)", (make, family, year, now))
    else:
        con.execute("DELETE FROM follows WHERE make = ? AND family = ? AND model_year = ?", (make, family, year))
    return con.execute("SELECT COUNT(*) FROM follows").fetchone()[0]


def notifications(con) -> dict:
    items = [{"id": r["id"], "make": r["make"], "make_name": make_name(r["make"]), "family": r["family"], "year": r["model_year"],
              "new_count": r["new_count"], "top_part": part_label(r["top_part"]) if r["top_part"] else None, "created_at": r["created_at"],
              "read": r["read_at"] is not None} for r in con.execute("SELECT * FROM notifications ORDER BY id DESC")]
    return {"items": items, "unread": sum(not i["read"] for i in items)}


def mark_read(con, now: str) -> None:
    con.execute("UPDATE notifications SET read_at = ? WHERE read_at IS NULL", (now,))
