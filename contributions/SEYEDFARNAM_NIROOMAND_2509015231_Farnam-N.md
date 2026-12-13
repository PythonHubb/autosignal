# 👨‍💻 Seyedfarnam Niroomand

- **Student ID:** 2509015231
- **GitHub:** [Farnam-N](https://github.com/Farnam-N)
- **Project:** [AutoSignal README](../README.md) · [Cleaning report](../CLEANING_REPORT.md)

> ℹ️ The whole project was pushed to GitHub from one account, so the commit history does not show who wrote what. **This file is the record of what I did.** Like everyone in the team, I own cleaning steps, charts, Python code, web UI, tests and docs.

---

## 🧹 My cleaning steps: 2, 8 and 10

I wrote steps 2, 8 and 10 of the twelve, their tests and their part of the cleaning report. They fix 6 of the 27 problems in the [Fixes at a glance](../CLEANING_REPORT.md#fixes-at-a-glance) table. Every number below is from the last run, read from the cleaning log.

| # | Problem | What it caused | My fix | Rows or values | Step |
|---:|---|---|---|---:|---:|
| 2 | Tyres, equipment and child seats filed as complaints | Products that are not cars counted as cars | Keep product type V only | 4,133 | 2 |
| 3 | Rows with no product type | Rows that cannot be told apart from a car | Removed with the other non-vehicles | 7 | 2 |
| 18 | State codes that are not places | A state called "00" on a map | Emptied; military post codes kept | 22 | 8 |
| 23 | One model spelled many ways | The most common cars look rare | One family per model | 13,044 | 10 |
| 24 | One make spelled two ways | Mercedes-Benz split in two | One spelling per make | 706 | 10 |
| 25 | Model given as UNKNOWN or blank | A car family called Unknown | Family left empty | 101 | 10 |

### Step 2: Keep vehicles only

**The problem.** The complaints file also holds tyres (2,398), equipment (1,183) and child seats (552). A tyre filed under a tyre brand would show up as a car that does not exist.

**My fix.** Keep `PROD_TYPE == "V"` only. The removed rows are counted per product type for the chart.

**The code** ([`autosignal/pipeline/steps.py`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/steps.py#L108-L110), lines 108–110):

```python
    out = df[df["PROD_TYPE"] == "V"]
    gone = df[df["PROD_TYPE"] != "V"]
    ctx.counts["removed_by_prod_type"] = gone["PROD_TYPE"].replace("", "(blank)").value_counts().to_dict()
```

**The hard parts, and why the code does it this way:**

- **Rows with no product type go too.** 7 rows have an empty `PROD_TYPE`. Nothing in them says they are a car, so they are removed with the other non-vehicles, and counted as "(blank)" so the report shows them apart.
- **This step comes before the others.** A tyre complaint has no model year and no mileage that make sense for a car. Removing it first means steps 5 to 11 never have to handle it.

**Where it is:** [`keep_vehicles()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/steps.py#L106-L117) · lines 106–117

### Step 8: Check place codes

**The problem.** 22 state codes are not places: 00 (13), CD (6), UN (2), NN (1). A count or map by state would show a state called "00".

**My fix.** Any code that is not one of the 50 states, DC, a territory or a military post code is emptied. Codes are stored in capitals.

**The code** ([`autosignal/pipeline/steps.py`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/steps.py#L317-L326), lines 317–326):

```python
    s = _by_value(out["STATE"].fillna(""), lambda v: v.str.strip().str.upper())
    blank, bad = s == "", (s != "") & ~s.isin(VALID_STATES)
    ctx.counts["bad_states"] = s[bad].value_counts().to_dict()
    ctx.counts["blank_states"] = int(blank.sum())
    ctx.counts["military_states"] = int(s.isin(["AE", "AA", "AP"]).sum())
    ...
    out["STATE"] = s.mask(blank | bad)
```

**The hard parts, and why the code does it this way:**

- **AE, AA and AP look like typing errors, but they are not.** They are the post codes of US armed forces abroad. The 77 complaints with them keep their code.
- **An empty code is not a bad code.** Blank states also become NULL, but they are counted apart (`blank_states`), not as errors: the owner just did not fill it in.

**Where it is:** [`VALID_STATES`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/steps.py#L202-L205) · lines 202–205 · [`place_codes()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/steps.py#L314-L329) · lines 314–329

### Step 10: Unify model names

**The problem.** One model is spelled many ways. The BMW 3 Series alone hides under 25 names: 328I, 335I, 328D, 330I, 320I and more. Mercedes-Benz is spelled two ways. Without families the most common cars look rare.

**My fix.** 2,287 model names become 2,034 families: special names from a table (`NAMES`), make rules for BMW, Mercedes-Benz, Lexus, Infiniti and the Ford Super Duty trucks, and title case for the rest. One spelling per make (`MAKES`). The raw name stays in `model_raw`.

**The code** ([`autosignal/pipeline/steps.py`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/steps.py#L358-L367), lines 358–367):

```python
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
```

**The hard parts, and why the code does it this way:**

- **Hybrids stay a separate family.** An Accord Hybrid has another engine and other faults than an Accord. Folding it in would mix two different cars, so "Hybrid" (and the BMW plug-in "330E" and Lexus "RX450H") stay their own family.
- **Title case breaks model codes.** `.str.title()` turns RAV4 into Rav4 and CR-V into Cr-V. `_word()` keeps codes, initials (CTS, MKZ) and words like GTI in capitals, and writes Mazda3 and 4Runner the way the maker does.
- **Work per distinct name, not per row.** `groupby(["MAKETXT", "MODELTXT"])` gives about 2,300 pairs; the rules run on those, and `merge()` joins the answer back to 223,169 rows.
- **UNKNOWN is not a family.** A model given as UNKNOWN or blank gets no family (101 complaints), so the app never shows a car called "Unknown".
- **Body types are hand-made.** NHTSA gives no body type, so we wrote `data/reference/body_types.csv` by hand for the 300 families with the most complaints. Other cars show no body type.

**Where it is:** [`NAMES`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/families.py#L10-L15) · lines 10–15 · [`MAKES`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/families.py#L84) · line 84 · [`_word()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/families.py#L26-L35) · lines 26–35 · [`_title()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/families.py#L42-L44) · lines 42–44 · [`_rules()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/families.py#L59-L80) · lines 59–80 · [`families()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/families.py#L87-L91) · lines 87–91 · [`family_of()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/families.py#L94-L97) · lines 94–97 · [`load_body_types()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/families.py#L100-L103) · lines 100–103 · [`unify_models()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/steps.py#L353-L390) · lines 353–390

---

## 📊 My charts

### `product_types.png`: [`_product_types()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/charts.py#L113-L124) · lines 113–124

![product_types](../docs/cleaning/product_types.png)

- **Why this chart:** Bars, because the labels are words and the counts differ widely.
- **What it shows:** 316,729 vehicle rows stay; 4,140 rows about tyres, equipment and child seats leave before anything else is counted.

### `families.png`: [`_families()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/charts.py#L168-L177) · lines 168–177

![families](../docs/cleaning/families.png)

- **Why this chart:** Bars with the raw name and its family, longest first.
- **What it shows:** The 15 model names with the most complaints that were folded into a family; the largest fold is F-250 SD into F-250 Super Duty (2,046 complaints).

---

## 📋 My files

| Part | File | What I did there |
|------|------|------------------|
| Cleaning | [`autosignal/pipeline/steps.py`](../autosignal/pipeline/steps.py) | steps 2, 8 and 10 |
| Cleaning | [`autosignal/pipeline/families.py`](../autosignal/pipeline/families.py) | model families: special names, make rules, title case, make spellings |
| Cleaning | [`data/reference/body_types.csv`](../data/reference/body_types.csv) | the hand-made body type for the 300 biggest families |
| Cleaning report | [`autosignal/pipeline/report.py`](../autosignal/pipeline/report.py) | writes `CLEANING_REPORT.md` and the Studio's step texts from the cleaning log |
| Cleaning report | [`CLEANING_REPORT.md`](../CLEANING_REPORT.md) | the step-by-step cleaning report (written by the pipeline) |
| Charts | [`autosignal/pipeline/charts.py`](../autosignal/pipeline/charts.py) | the chart machinery (both themes, worker processes) and the step 2 and step 10 charts |
| Pipeline web page | [`autosignal/pipeline/demo.py`](../autosignal/pipeline/demo.py) | "A real row, repaired": two real raw rows through the real step functions |
| Pipeline web page | [`data/reference/demo_rows.tsv`](../data/reference/demo_rows.tsv) | the two raw rows of the demo |
| Pipeline | [`autosignal/pipeline/__main__.py`](../autosignal/pipeline/__main__.py) | `python -m autosignal.pipeline` runs the cleaning from the terminal |
| Database queries | [`autosignal/queries.py`](../autosignal/queries.py) | the Studio's data: `pipeline_log()`, `_pipeline_log()`, `_sample()`, `_png_size()` |
| Web UI | [`app/static/js/studio.js`](../app/static/js/studio.js) | the Cleaning Studio view |
| Tools | [`tools/check_run.py`](../tools/check_run.py) | checks that two runs give exactly the same result, and times each step |
| Tests | [`tests/test_families.py`](../tests/test_families.py) | step 10 |
| Tests | [`tests/test_report_md.py`](../tests/test_report_md.py) | the cleaning report and the charts |
| Tests | [`tests/test_deterministic.py`](../tests/test_deterministic.py) | two runs give the same log, tables and report |
| Tests | [`tests/test_steps_structure.py`](../tests/test_steps_structure.py) | step 2 tests |
| Tests | [`tests/test_steps_values.py`](../tests/test_steps_values.py) | step 8 tests |
| Tests | [`tests/test_api_jobs.py`](../tests/test_api_jobs.py) | Studio log tests |
| Tests | [`tests/test_api_read.py`](../tests/test_api_read.py) | the Studio test |
| Docs | [`contributions/SEYEDFARNAM_NIROOMAND_2509015231_Farnam-N.md`](SEYEDFARNAM_NIROOMAND_2509015231_Farnam-N.md) | this file |

---

## 🔍 The rest of my code, function by function

### The cleaning report: `autosignal/pipeline/report.py`

- [`_drop()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/report.py#L21-L23) · lines 21–23
- [`fixes()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/report.py#L214-L217) · lines 214–217
- [`_clauses()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/report.py#L231-L234) · lines 231–234
- [`found()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/report.py#L237-L313) · lines 237–313
- [`headline()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/report.py#L316-L323) · lines 316–323
- [`plain_example()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/report.py#L330-L363) · lines 330–363
- [`md_escape()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/report.py#L366-L369) · lines 366–369
- [`_when()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/report.py#L372-L374) · lines 372–374
- [`_duration()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/report.py#L377-L380) · lines 377–380
- [`_step()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/report.py#L383-L396) · lines 383–396
- [`write_report()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/report.py#L399-L482) · lines 399–482

**How it works:** Every number in `CLEANING_REPORT.md` is read from the `cleaning_log` table, never typed by hand, so the report, the Cleaning Studio and the database always agree. `fixes()` builds the "Fixes at a glance" table and leaves out a problem that this run did not find. `found()` writes each step's "What we found" sentence from its counts. `md_escape()` makes owner texts safe inside a Markdown table (no pipes, backticks or tags). The same texts feed the Studio, so the web page and the report say the same thing.

### Chart machinery: `autosignal/pipeline/charts.py`

- [`_load_matplotlib()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/charts.py#L28-L35) · lines 28–35
- [`load_log()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/charts.py#L38-L50) · lines 38–50
- [`_fonts()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/charts.py#L53-L55) · lines 53–55
- [`_num()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/charts.py#L58-L59) · lines 58–59
- [`_fig()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/charts.py#L62-L66) · lines 62–66
- [`_style()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/charts.py#L69-L77) · lines 69–77
- [`_title()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/charts.py#L80-L81) · lines 80–81
- [`_empty()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/charts.py#L84-L85) · lines 84–85
- [`_hbars()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/charts.py#L88-L99) · lines 88–99
- [`_draw_one()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/charts.py#L220-L233) · lines 220–233
- [`render_all()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/charts.py#L236-L253) · lines 236–253

**How it works:** Each chart is drawn twice, dark and light, from the cleaning log. The light one is also copied to `docs/cleaning/` for the report on GitHub. Matplotlib is loaded only for the first chart, because loading it takes most of a second. `render_all()` gives each chart to a worker process when the run has them, and falls back to one core if the workers stop.

### The demo rows: `autosignal/pipeline/demo.py`

- [`_day()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/demo.py#L14-L15) · lines 14–15
- [`_cut()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/demo.py#L18-L19) · lines 18–19
- [`_row()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/demo.py#L22-L57) · lines 22–57
- [`demo_rows()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/demo.py#L61-L73) · lines 61–73

**How it works:** The Studio's "A real row, repaired" panel. Two real raw rows go through the real step functions one by one, and `_row()` records what each step changed. Nothing is faked for the demo.

### Studio queries: `autosignal/queries.py`

- [`_png_size()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/queries.py#L217-L223) · lines 217–223
- [`_sample()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/queries.py#L245-L253) · lines 245–253
- [`pipeline_log()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/queries.py#L256-L265) · lines 256–265
- [`_pipeline_log()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/queries.py#L268-L304) · lines 268–304

**How it works:** `pipeline_log()` gives the Studio everything for the newest base run: each step with its counts, examples, chart, "why this chart" and seconds. It is read once per database state, because it changes only when a run or import finishes.

### Same input, same output: `tools/check_run.py`

- [`run()`](https://github.com/PythonHubb/autosignal/blob/main/tools/check_run.py#L24-L30) · lines 24–30
- [`run_import()`](https://github.com/PythonHubb/autosignal/blob/main/tools/check_run.py#L33-L47) · lines 33–47
- [`facts()`](https://github.com/PythonHubb/autosignal/blob/main/tools/check_run.py#L50-L71) · lines 50–71
- [`seconds()`](https://github.com/PythonHubb/autosignal/blob/main/tools/check_run.py#L74-L78) · lines 74–78
- [`compare()`](https://github.com/PythonHubb/autosignal/blob/main/tools/check_run.py#L81-L90) · lines 81–90

**How it works:** Runs the pipeline twice into two folders and compares the logs, tables and report. A cleaning that gives another answer on the second run cannot be trusted.

### Web UI: `app/static/js/studio.js`

- [`num()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/studio.js#L32-L36) · lines 32–36
- [`paintFunnel()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/studio.js#L43-L53) · lines 43–53
- [`paintBar()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/studio.js#L59-L75) · lines 59–75
- [`paintHero()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/studio.js#L78-L92) · lines 78–92
- [`buildList()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/studio.js#L95-L98) · lines 95–98
- [`paintList()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/studio.js#L99-L111) · lines 99–111
- [`chartHtml()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/studio.js#L112-L116) · lines 112–116
- [`panelHtml()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/studio.js#L117-L127) · lines 117–127
- [`paintPanel()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/studio.js#L128-L146) · lines 128–146
- [`pick()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/studio.js#L147-L151) · lines 147–151
- [`paintMessy()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/studio.js#L164-L166) · lines 164–166
- [`paintTables()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/studio.js#L167-L176) · lines 167–176
- [`paintChecked()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/studio.js#L177-L187) · lines 177–187
- [`drawRow()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/studio.js#L191-L199) · lines 191–199
- [`paintRows()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/studio.js#L200-L204) · lines 200–204
- [`play()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/studio.js#L205-L218) · lines 205–218
- [`tlDraw()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/studio.js#L247-L255) · lines 247–255
- [`paintTimeline()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/studio.js#L261-L268) · lines 261–268
- [`showError()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/studio.js#L292-L297) · lines 292–297
- [`loadLog()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/studio.js#L303-L308) · lines 303–308
- [`loadRows()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/studio.js#L309-L313) · lines 309–313
- [`start()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/studio.js#L316-L325) · lines 316–325
- [`confirmRun()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/studio.js#L328-L334) · lines 328–334
- [`finish()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/studio.js#L341-L352) · lines 341–352
- [`onStatus()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/studio.js#L354-L370) · lines 354–370

**How it works:** The pipeline web page (a bonus point): the messy raw file, the funnel of rows, the twelve steps with their real counts, examples, code and chart, the tables in the database and what was checked by hand. `confirmRun()` asks before a run, because a run clears the 2024 import. Every text and number comes from `/api/pipeline/log`, `/api/pipeline/demo-rows` and `/api/pipeline/status`.

### `data/reference/body_types.csv`

About 300 rows: make, family, body. Written by hand, because NHTSA gives no body type.

### `CLEANING_REPORT.md`

Written by `write_report()` on every run. I read it after each run and checked the numbers against the Studio.

---

## 🧪 My tests (35)

**[`tests/test_families.py`](../tests/test_families.py)** (10): [`test_bmw_3_series`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_families.py#L19-L26) · [`test_hybrid_stays_separate`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_families.py#L29-L46) · [`test_super_duty`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_families.py#L49-L54) · [`test_mercedes_lexus_infiniti`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_families.py#L57-L70) · [`test_casing`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_families.py#L82-L83) · [`test_unknown_and_blank_model`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_families.py#L86-L89) · [`test_unknown_body_is_none`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_families.py#L92-L98) · [`test_make_spellings_merge`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_families.py#L105-L115) · [`test_unify_models_step`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_families.py#L118-L133) · [`test_body_types_cover_top_150`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_families.py#L137-L151)

**[`tests/test_report_md.py`](../tests/test_report_md.py)** (14): [`test_report_has_12_sections`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_report_md.py#L21-L26) · [`test_report_numbers_match_log`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_report_md.py#L29-L38) · [`test_charts_written`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_report_md.py#L41-L47) · [`test_render_is_idempotent`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_report_md.py#L50-L58) · [`test_text_handles_zero_counts`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_report_md.py#L61-L70) · [`test_plain_texts_hold_no_figure_from_a_run_and_no_jargon`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_report_md.py#L73-L77) · [`test_plain_examples_come_from_the_log`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_report_md.py#L80-L102) · [`test_markdown_escape`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_report_md.py#L105-L107) · [`test_replace_retries_then_keeps_old`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_report_md.py#L110-L132) · [`test_zero_clauses_skipped_and_wording`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_report_md.py#L135-L140) · [`test_report_opens_with_fixes_at_a_glance`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_report_md.py#L143-L160) · [`test_fixes_leave_out_what_did_not_happen`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_report_md.py#L163-L166) · [`test_every_chart_says_why_and_what_it_shows`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_report_md.py#L169-L176) · [`test_worker_processes_draw_the_same_charts`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_report_md.py#L189-L201)

**[`tests/test_deterministic.py`](../tests/test_deterministic.py)** (2): [`test_two_runs_give_the_same_log_tables_and_report`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_deterministic.py#L14-L19) · [`test_the_check_sees_a_difference`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_deterministic.py#L22-L30)

**[`tests/test_steps_structure.py`](../tests/test_steps_structure.py)** (2): [`test_keep_vehicles_drops_T_E_C_and_blank`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_steps_structure.py#L16-L24) · [`test_keep_vehicles_on_fixture`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_steps_structure.py#L27-L31)

**[`tests/test_steps_values.py`](../tests/test_steps_values.py)** (2): [`test_state_00_removed_AE_kept`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_steps_values.py#L138-L148) · [`test_valid_states_set`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_steps_values.py#L151-L152)

**[`tests/test_api_jobs.py`](../tests/test_api_jobs.py)** (4): [`test_log_chart_urls_from_files`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_jobs.py#L182-L193) · [`test_demo_rows_use_real_steps`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_jobs.py#L247-L263) · [`test_log_has_the_seconds_of_each_step_of_the_last_run`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_jobs.py#L266-L271) · [`test_step_12_time_includes_the_charts`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_jobs.py#L274-L278)

**[`tests/test_api_read.py`](../tests/test_api_read.py)** (1): [`test_studio_shows_the_messy_file_and_the_database`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_read.py#L191-L203)

---

## 🎤 My part of the presentation

I explain steps 2, 8 and 10, the product-type chart and the model-family chart, and show the Cleaning Studio as the pipeline web page.

## ✋ Checked by hand

The course asks us to look at the data ourselves, not only trust the code. These checks read real rows from the raw file and the database, separate from the pipeline. All results are also in [Checked by hand](../CLEANING_REPORT.md#checked-by-hand) in the cleaning report.

- [x] Open the raw file, filter on the 2018 Honda Accord, and count its complaint numbers (Accord and Accord Hybrid apart). Compare with the README.
  **Result:** 622 complaints received 2020 to 2023 as ACCORD and 41 as ACCORD HYBRID, the numbers the app shows. The 2024 rows hold 349 more as ACCORD; the import adds 346, because 3 are exact repeats of a complaint with a lower number.
