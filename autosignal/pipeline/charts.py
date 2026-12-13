"""The six Matplotlib charts of the cleaning report, drawn from cleaning_log (dark and light); the hexbin reads the complaints."""
import json
import logging
import shutil
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path

import pandas as pd

from ..config import BASE_WINDOW
from . import parallel

CHART_OF = {2: "product_types", 3: "rows", 6: "miles", 7: "fail_years", 10: "families", 11: "age_miles"}
MAX_AGE, MAX_MILES = 20, 300_000  # the hexbin's frame: the few older cars and higher mileages would squash the rest
# vehicle age and mileage at failure; the mileage is the one the app counts (the MILES column or the text, unless flagged)
AGE_MILES_SQL = """SELECT CAST(substr(fail_date, 1, 4) AS INTEGER) - model_year AS age,
    CASE WHEN miles_flag IS NULL THEN COALESCE(miles, miles_text) END AS miles
    FROM complaints WHERE source_run = ? AND fail_date IS NOT NULL AND model_year IS NOT NULL"""
THEMES = {
    "dark": dict(ground="#1b1f27", ink="#eceef3", muted="#9ca5b5", grid="#2c313b", bar="#9aa4b4", accent="#09D8C7"),
    "light": dict(ground="#fafbfc", ink="#1b1f27", muted="#5d6678", grid="#e4e7ec", bar="#6b7384", accent="#0f8f84"),
}
PREFERRED = ["Inter", "Segoe UI", "Helvetica Neue", "Arial"]
PRODUCT_NAMES = {"T": "Tyres", "E": "Equipment", "C": "Child seats", "(blank)": "No type"}
WIDTH = 14.4  # inches at 100 dpi = 1440 px


def _load_matplotlib() -> None:
    """Matplotlib is loaded for the first chart, not when the app starts: loading it takes most of a second."""
    global font_manager, rc_context, LinearSegmentedColormap, FigureCanvasAgg, Figure, FuncFormatter, MaxNLocator
    from matplotlib import font_manager, rc_context
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.colors import LinearSegmentedColormap
    from matplotlib.figure import Figure
    from matplotlib.ticker import FuncFormatter, MaxNLocator


def load_log(con, run_id: str | None = None) -> dict[int, dict]:
    """The ok rows of one run (default: the newest base run) by step number, counts_json already decoded."""
    if run_id is None:
        r = con.execute("SELECT run_id FROM cleaning_log WHERE run_kind='base' AND status='ok' ORDER BY finished_at DESC LIMIT 1").fetchone()
        run_id = r[0] if r else None
    out = {}
    for step, name, rin, rout, changed, ex, counts, t0, t1 in con.execute(  # loop: the twelve log rows
            "SELECT step, name, rows_in, rows_out, values_changed, examples_json, counts_json, started_at, finished_at "
            "FROM cleaning_log WHERE run_id = ? AND status = 'ok' ORDER BY step", (run_id,)):
        c = json.loads(counts or "{}")
        out[step] = dict(name=name, rows_in=rin or 0, rows_out=rout or 0, values_changed=changed or 0, examples=json.loads(ex or "[]"),
                         notes=c.pop("notes", ""), counts=c, started_at=t0, finished_at=t1, run_id=run_id)
    return out


def _fonts() -> list[str]:
    have = {f.name for f in font_manager.fontManager.ttflist}
    return [f for f in PREFERRED if f in have] + ["DejaVu Sans"]  # DejaVu ships with Matplotlib


def _num(v, _pos=None) -> str:
    return f"{v:,.0f}"


def _fig(height_px, theme):
    t = THEMES[theme]
    fig = Figure(figsize=(WIDTH, height_px / 100), dpi=100, facecolor=t["ground"])
    FigureCanvasAgg(fig)
    return fig, t


def _style(ax, t, grid="x"):
    ax.set_facecolor(t["ground"])
    for s in ax.spines.values():  # loop: the four sides of the plot
        s.set_visible(False)
    ax.spines["bottom"].set_visible(True)
    ax.spines["bottom"].set_color(t["grid"])
    ax.tick_params(colors=t["muted"], labelsize=12, length=0, pad=8)
    ax.grid(axis=grid, color=t["grid"], linewidth=1)
    ax.set_axisbelow(True)


def _title(ax, text, t):
    ax.set_title(text, loc="left", color=t["ink"], fontsize=13, pad=14)


def _empty(fig, t, message):
    fig.text(0.5, 0.5, message, ha="center", va="center", color=t["muted"], fontsize=14)


def _hbars(ax, labels, values, t, colors, xmax=None):
    n = len(labels)
    ax.barh(range(n), values, color=colors, height=0.7)
    ax.set_yticks(range(n), labels)
    ax.invert_yaxis()
    ax.xaxis.set_major_formatter(FuncFormatter(_num))
    ax.xaxis.set_major_locator(MaxNLocator(5, integer=True))
    top = xmax or max(values + [1])
    ax.set_xlim(0, top * 1.16)
    for i, v in enumerate(values):  # loop: one label per bar
        ax.text(v + top * 0.008, i, _num(v), va="center", color=t["ink"], fontsize=12)
    _style(ax, t, "x")


def _rows(log, theme):
    fig, t = _fig(480, theme)
    got = lambda s: log.get(s, {}).get("rows_out", 0)
    labels = [f"Rows received {BASE_WINDOW[0][:4]} to {BASE_WINDOW[1][:4]}", "Vehicles only", "One row per complaint", "Repeats removed"]
    values = [got(1), got(2), got(3), got(4)]
    ax = fig.add_axes([0.2, 0.12, 0.76, 0.7])
    _hbars(ax, labels, values, t, [t["bar"]] * 3 + [t["accent"]])
    _title(ax, "Rows left after each structural step", t)
    return fig


def _product_types(log, theme):
    fig, t = _fig(480, theme)
    kept = log.get(2, {}).get("rows_out", 0)
    by = log.get(2, {}).get("counts", {}).get("removed_by_prod_type", {})
    items = [("Vehicles (kept)", kept)] + sorted(((PRODUCT_NAMES.get(k, k), v) for k, v in by.items() if v), key=lambda kv: -kv[1])
    if not any(v for _, v in items):
        _empty(fig, t, "No rows in this run.")
        return fig
    ax = fig.add_axes([0.2, 0.12, 0.76, 0.7])
    _hbars(ax, [k for k, _ in items], [v for _, v in items], t, [t["accent"]] + [t["bar"]] * (len(items) - 1))
    _title(ax, "Rows by product type: vehicles are kept, the rest are removed", t)
    return fig


def _miles(log, theme):
    fig, t = _fig(512, theme)
    before = log.get(5, {}).get("counts", {}).get("miles_hist_before")  # counted in step 5, before the zeros are emptied
    after = log.get(6, {}).get("counts", {}).get("miles_hist_after")
    if not before or not after:
        _empty(fig, t, "No mileage figures in this run.")
        return fig
    labels = list(before)
    top = max(list(before.values()) + list(after.values()) + [1])
    a = fig.add_axes([0.13, 0.1, 0.36, 0.78])
    b = fig.add_axes([0.6, 0.1, 0.36, 0.78])
    for ax, h, color, title in ((a, before, t["bar"], "Before: mileage as written in the file"),  # loop: the two panels, before and after
                                (b, after, t["accent"], "After: zeros and impossible values removed (steps 5 and 6)")):
        _hbars(ax, labels, [h[k] for k in labels], t, [color] * len(labels), xmax=top)
        _title(ax, title, t)
    b.set_yticklabels([])
    return fig


def _fail_years(log, theme):
    fig, t = _fig(512, theme)
    c = log.get(7, {}).get("counts", {})
    before, after = c.get("fail_year_hist_before"), c.get("fail_year_hist_after")
    if not before or not after:
        _empty(fig, t, "No failure dates in this run.")
        return fig
    a = fig.add_axes([0.06, 0.1, 0.4, 0.78])
    b = fig.add_axes([0.58, 0.1, 0.4, 0.78])
    for ax, h, color, title, log_y in ((a, before, t["bar"], "Before: year of failure, as written (log scale)", True),  # loop: the two panels, before and after
                                       (b, after, t["accent"], "After: impossible dates removed", False)):
        ax.bar([int(y) for y in h], list(h.values()), width=0.8, color=color)
        if log_y:
            ax.set_yscale("log")
        ax.yaxis.set_major_formatter(FuncFormatter(_num))
        ax.xaxis.set_major_locator(MaxNLocator(6, integer=True))
        ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _p: f"{v:.0f}"))
        _style(ax, t, "y")
        _title(ax, title, t)
    return fig


def _families(log, theme):
    top = log.get(10, {}).get("counts", {}).get("top_variants", [])
    fig, t = _fig(max(300, 130 + 34 * len(top)) if top else 300, theme)
    if not top:
        _empty(fig, t, "No model names were folded into families in this run.")
        return fig
    ax = fig.add_axes([0.26, 0.09, 0.7, 0.8 - 0.0])
    _hbars(ax, [f"{mk.title() if len(mk) > 3 else mk} {raw} \u2192 {fam}" for mk, raw, fam, _n in top], [n for *_x, n in top], t, [t["accent"]] * len(top))
    _title(ax, f"Top {len(top)} model names folded into a family (complaints)", t)
    return fig


def age_miles_points(con, run_id: str) -> pd.DataFrame:
    """One (age, miles) pair per complaint of the run that has both."""
    return pd.read_sql_query(AGE_MILES_SQL, con, params=(run_id,)).dropna()


def points_of(complaints: pd.DataFrame) -> pd.DataFrame:
    """age_miles_points, worked out from a run's complaints as they are saved instead of reading them back."""
    c = complaints[complaints["fail_date"].notna() & complaints["model_year"].notna()]
    miles = c["miles"].fillna(c["miles_text"]).where(c["miles_flag"].isna())
    age = c["fail_date"].str[:4].astype("int64") - c["model_year"].astype("int64")
    return pd.DataFrame({"age": age, "miles": miles.astype("float64")}).dropna()


def _age_miles(log, theme, points):
    fig, t = _fig(600, theme)
    p = points[points["age"].between(-1, MAX_AGE) & points["miles"].between(0, MAX_MILES)]
    if p.empty:
        _empty(fig, t, "No complaint has both a failure date and a mileage in this run.")
        return fig
    ax = fig.add_axes([0.08, 0.12, 0.8, 0.74])
    shades = LinearSegmentedColormap.from_list("shades", [t["grid"], t["accent"]])
    hb = ax.hexbin(p["age"], p["miles"], gridsize=(MAX_AGE + 1, 14), extent=(-1, MAX_AGE, 0, MAX_MILES), bins="log", mincnt=1,
                   cmap=shades, linewidths=0)
    ax.set_xlim(-1.5, MAX_AGE + 0.5)
    ax.yaxis.set_major_formatter(FuncFormatter(_num))
    ax.xaxis.set_major_locator(MaxNLocator(11, integer=True))
    ax.set_xlabel("Vehicle age at failure (failure year minus model year)", color=t["muted"], fontsize=12, labelpad=8)
    ax.set_ylabel("Mileage at failure", color=t["muted"], fontsize=12, labelpad=8)
    _style(ax, t, "both")
    _title(ax, f"Mileage at failure against vehicle age: {len(p):,} complaints up to {MAX_AGE} years and {MAX_MILES:,} miles", t)
    bar = fig.colorbar(hb, cax=fig.add_axes([0.9, 0.12, 0.015, 0.74]))
    bar.set_label("Complaints per hexagon (log scale)", color=t["muted"], fontsize=12)
    bar.ax.tick_params(colors=t["muted"], labelsize=11, length=0)
    bar.outline.set_visible(False)
    return fig


DRAW = {"product_types": _product_types, "rows": _rows, "miles": _miles, "fail_years": _fail_years, "families": _families, "age_miles": _age_miles}


def _draw_one(name: str, log, points, docs: Path, static: Path) -> list[Path]:
    """One chart in both themes, written to its files; a task for a worker process when the run has them."""
    _load_matplotlib()
    made = []
    with rc_context({"font.family": _fonts(), "axes.unicode_minus": False}):
        for theme in ("dark", "light"):  # loop: two themes
            fig = DRAW[name](log, theme, points) if name == "age_miles" else DRAW[name](log, theme)
            paths = [static / f"{name}_{theme}.png"] + ([docs / f"{name}.png"] if theme == "light" else [])
            fig.savefig(paths[0], format="png", facecolor=fig.get_facecolor(), metadata={"Software": None})
            for p in paths[1:]:  # loop: copies of the same picture
                shutil.copyfile(paths[0], p)
            made += paths
            fig.clear()  # Figure objects are not pyplot-managed; dropping the reference frees them
    return made


def render_all(con, out_dir: Path, run_id: str | None = None, points: pd.DataFrame | None = None) -> dict[str, list[Path]]:
    """Write each chart: docs/cleaning/<name>.png (light, for GitHub) and app/static/img/charts/<name>_dark|_light.png.
    points: the hexbin's (age, miles) pairs, read from con when not given. The run's worker processes draw them side by side."""
    out_dir, log = Path(out_dir), load_log(con, run_id)
    if points is None:
        points = age_miles_points(con, log[1]["run_id"]) if log else pd.DataFrame({"age": [], "miles": []})
    docs, static = out_dir / "docs" / "cleaning", out_dir / "app" / "static" / "img" / "charts"
    docs.mkdir(parents=True, exist_ok=True)
    static.mkdir(parents=True, exist_ok=True)
    args = lambda name: (name, log, points if name == "age_miles" else None, docs, static)
    pool = parallel.pool()
    if pool:
        try:
            jobs = {name: pool.submit(_draw_one, *args(name)) for name in DRAW}  # loop: one task per chart
            return {name: job.result() for name, job in jobs.items()}  # loop: the charts, as they are done
        except BrokenProcessPool:
            logging.getLogger(__name__).warning("worker processes stopped; one core draws the charts", exc_info=True)
    return {name: _draw_one(*args(name)) for name in DRAW}  # loop: the charts
