# 👩‍💻 Rosha Vafaee Shahi

- **Student ID:** 2309116505
- **GitHub:** [roshavafaei](https://github.com/roshavafaei)
- **Project:** [AutoSignal README](../README.md) · [Cleaning report](../CLEANING_REPORT.md)

> ℹ️ The whole project was pushed to GitHub from one account, so the commit history does not show who wrote what. **This file is the record of what I did.** Like everyone in the team, I own cleaning steps, charts, Python code, web UI, tests and docs.

---

## 🧹 My cleaning steps: 1, 4 and 6

I wrote steps 1, 4 and 6 of the twelve, their tests and their part of the cleaning report. They fix 7 of the 27 problems in the [Fixes at a glance](../CLEANING_REPORT.md#fixes-at-a-glance) table. Every number below is from the last run, read from the cleaning log.

| # | Problem | What it caused | My fix | Rows or values | Step |
|---:|---|---|---|---:|---:|
| 1 | The file has no header row: 51 unnamed columns | No column could be read by name | Names from NHTSA's data dictionary | 418,885 | 1 |
| 5 | The same complaint sent twice | One owner counted twice | Removed when text, car, failure date and parts all match | 285 | 4 |
| 6 | Complaints NHTSA marked for deletion | Duplicates NHTSA itself withdrew | Removed on NHTSA's own note | 51 | 4 |
| 7 | The same text with another date or other parts | Cannot be proven a repeat | Kept and marked possible\_repeat\_of | 518 | 4 |
| 13 | Mileage over 500,000 | One value moves an average more than a thousand honest ones | Emptied | 202 | 6 |
| 14 | Speed over 200 mph | Impossible speeds in the data | Emptied | 138 | 6 |
| 15 | Mileage under 100, maybe meant in thousands | Very low mileages that may be wrong | Flagged maybe\_thousands, value kept | 1,946 | 6 |

### Step 1: Read the raw file

**The problem.** The NHTSA file has no header row: 418,885 lines of 51 tab-separated fields. A column is only a number until it has a name.

**My fix.** The 51 names come from NHTSA's own data dictionary (`CMPL.txt`) and are written in `columns.py` in file order. The file is read with only the columns the app uses (`USECOLS`) and only the rows received 2020 to 2023.

**The code** ([`autosignal/pipeline/steps.py`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/steps.py#L71-L77), lines 71–77):

```python
            chunks = pd.read_csv(
                f, sep="\t", header=None, names=COLUMNS, usecols=USECOLS, dtype=str, quoting=csv.QUOTE_NONE,
                encoding="utf-8", encoding_errors="replace", keep_default_na=False, chunksize=chunksize,
            )
            for chunk in chunks:  # loop: the file is read in chunks
                rows_in += len(chunk)
                parts.append(chunk[chunk["LDATE"].between(*window)][USECOLS])  # file order -> USECOLS order
```

**The hard parts, and why the code does it this way:**

- **Everything is read as text first** (`dtype=str`, `keep_default_na=False`). If pandas guessed the types, a blank would become NaN, the word "NA" would become NaN and numbers would lose their leading zeros before we had even looked at them. Turning text into real numbers is a decision, so it happens later, in step 5, where it is logged.
- **`quoting=csv.QUOTE_NONE`**: owners type quote marks in their texts. With normal CSV quoting, one quote mark would swallow the tabs after it and glue the next fields into the text.
- **Two readers.** `_read_arrow()` reads the whole file with pyarrow on every core. If a line is not plain UTF-8 or does not have 51 fields, pyarrow stops with `ArrowInvalid` and the slower pandas reader takes over, in chunks of 50,000 with `encoding_errors="replace"`. Both give the same table; a test checks that.
- **The date window is a text comparison.** `LDATE` is written `YYYYMMDD`, and that sorts correctly as text, so `between("20200101", "20231231")` works before any date is parsed.

**Where it is:** [`read_raw()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/steps.py#L50-L85) · lines 50–85 · [`_read_arrow()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/steps.py#L37-L47) · lines 37–47 · [`COLUMNS`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/columns.py#L3-L55) · lines 3–55 · [`USECOLS`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/columns.py#L57-L60) · lines 57–60

### Step 4: Remove repeat submissions

**The problem.** Some owners sent the same complaint twice, and NHTSA itself marked some complaints as duplicates. One owner would be counted twice.

**My fix.** A complaint is removed only when it is **proven** to be a repeat: the same text, car, failure date **and** parts as a complaint with a lower ODINO, or NHTSA's own deletion note. The same text with another date or other parts stays and gets `possible_repeat_of`.

**The code** ([`autosignal/pipeline/steps.py`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/steps.py#L158-L172), lines 158–172):

```python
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
```

**The hard parts, and why the code does it this way:**

- **The same words are not proof.** One owner can report the same fault again on another day, and owners copy texts from forums. So a matching text alone never deletes anything: 518 complaints are kept and only marked.
- **Which one is the original?** The rows are sorted by the numeric ODINO first, so `duplicated()` always keeps the lowest number, the complaint NHTSA received first.
- **The order of the parts must not matter.** `part_keys()` sorts the part names before joining them, so "BRAKES, ENGINE" and "ENGINE, BRAKES" are the same set.
- **An empty text is never a repeat.** `repeat_keys()` returns NaN for an empty text, and NaN keys are left out.
- **Speed.** The deletion-note pattern takes about 30 seconds on the whole file. A plain `str.contains("DELETION")` / `"VOQ"` finds the few candidates first, and the regular expression runs only on those.
- **The 2024 import.** `_skip_existing()` compares the new complaints with the ones already in the database. The database holds cleaned years and dates, so the new rows go through steps 5 and 7 first; otherwise "9999" would never equal an empty year.
- **A limit the hand checks found.** NHTSA writes some complaints itself in a fixed form ("The contact owns a 2018 Honda Accord. The contact received notification of NHTSA Campaign Number ..."), so different owners can get the very same text. Of the 285 exact repeats removed, 103 are such texts filed from another state than the complaint they repeat, so they are most likely other owners. Step 4 does not compare the state yet.

**Where it is:** [`NOTICE`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/steps.py#L139) · line 139 · [`repeat_keys()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/steps.py#L142-L145) · lines 142–145 · [`part_keys()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/steps.py#L148-L150) · lines 148–150 · [`remove_repeats()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/steps.py#L153-L199) · lines 153–199 · [`_skip_existing()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/runner.py#L276-L302) · lines 276–302

### Step 6: Remove impossible numbers

**The problem.** 202 mileages are above 500,000 (the highest is 9,848,609) and 138 speeds are above 200 mph (the highest is 999).

**My fix.** Those values are emptied; the complaint itself stays. Mileages from 1 to 99 are **flagged** `maybe_thousands` and kept as written.

**The code** ([`autosignal/pipeline/steps.py`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/steps.py#L266-L276), lines 266–276):

```python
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
```

**The hard parts, and why the code does it this way:**

- **Empty the value, keep the row.** A complaint with a wrong mileage is still a real complaint about a real car. Deleting the row would lose the text and the parts.
- **A number with no unit.** A mileage of 45 may mean 45,000, but nothing in the row says so. There is no conversion factor to apply, so we do not multiply by 1,000; we keep the value and flag it. The flagged values are left out of the typical mileage.
- **`fillna(False)`.** After step 5 the columns are nullable `Int64`. `m > 500_000` gives `<NA>` for an empty mileage, and a mask with `<NA>` cannot select rows, so it becomes False.

**Where it is:** [`impossible_numbers()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/steps.py#L263-L280) · lines 263–280

---

## 📊 My charts

### `miles.png`: [`_miles()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/charts.py#L127-L143) · lines 127–143

![miles](../docs/cleaning/miles.png)

- **Why this chart:** Before and after on the same scale, so only the change stands out.
- **What it shows:** Mileage before and after steps 5 and 6. The 2,917 zeros and the 202 mileages above 500,000 are gone; the 1,946 under 100 stay, flagged.

---

## 📋 My files

| Part | File | What I did there |
|------|------|------------------|
| Cleaning | [`autosignal/pipeline/steps.py`](../autosignal/pipeline/steps.py) | steps 1, 4 and 6, and the shared step helpers (`StepResult`, `Ctx`, `_clip`, `_by_value`, `_nullable`) |
| Cleaning | [`autosignal/pipeline/columns.py`](../autosignal/pipeline/columns.py) | the 51 column names from NHTSA's data dictionary |
| Pipeline | [`autosignal/pipeline/runner.py`](../autosignal/pipeline/runner.py) | runs steps 1 to 11 in order, the base run, errors in plain words, the import's repeat check |
| Charts | [`autosignal/pipeline/charts.py`](../autosignal/pipeline/charts.py) | `_miles()`: the step 6 mileage chart |
| Database queries | [`autosignal/queries.py`](../autosignal/queries.py) | search: `vehicles()`, `explore()`, `_car_pairs()`, `_state()`, `make_name()`, `family_body()` |
| Web API | [`autosignal/api.py`](../autosignal/api.py) | the FastAPI app: every `/api` route, the local-only check, error answers |
| Web UI | [`app/static/js/app.js`](../app/static/js/app.js) | page shell: router, theme, search box, badges, toast, status poller |
| Web UI | [`app/templates/index.html`](../app/templates/index.html) | the page: Report, Cleaning Studio and Watchlist views |
| Tests | [`tests/test_step1_read.py`](../tests/test_step1_read.py) | step 1 |
| Tests | [`tests/test_steps_structure.py`](../tests/test_steps_structure.py) | step 4 (the repeat tests) |
| Tests | [`tests/test_steps_values.py`](../tests/test_steps_values.py) | step 6 tests |
| Tests | [`tests/test_runner.py`](../tests/test_runner.py) | base run tests |
| Tests | [`tests/test_api_read.py`](../tests/test_api_read.py) | search and first-run tests |
| Tests | [`tests/test_api_jobs.py`](../tests/test_api_jobs.py) | run and status tests |
| Tests | [`tests/test_review.py`](../tests/test_review.py) | safety and search tests |
| Tests | [`tests/test_page.py`](../tests/test_page.py) | the page and its files |
| Tests | [`tests/conftest.py`](../tests/conftest.py) | shared fixtures: one cleaned test database copied for each test |
| Docs | [`README.md`](../README.md) | how to run it, the pipeline, the twelve steps |
| Docs | [`contributions/ROSHA_VAFAEE_SHAHI_2309116505_roshavafaei.md`](ROSHA_VAFAEE_SHAHI_2309116505_roshavafaei.md) | this file |

---

## 🔍 The rest of my code, function by function

### Shared step helpers: `autosignal/pipeline/steps.py`

- [`StepResult (class)`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/steps.py#L21-L28) · lines 21–28
- [`Ctx (class)`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/steps.py#L32-L34) · lines 32–34
- [`_clip()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/steps.py#L88-L90) · lines 88–90
- [`_by_value()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/steps.py#L93-L98) · lines 93–98
- [`_nullable()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/steps.py#L101-L103) · lines 101–103

**How it works:** `StepResult` is one row of the cleaning log: step number, name, rows in, rows out, values changed, examples and a note. Every step appends one. `_by_value()` is the speed trick used by many steps: `pd.factorize()` finds each distinct value once, the function runs on those few values, and `.take(codes)` spreads the answers back to every row. A function over 2,287 model names is much cheaper than over 223,169 rows. `_nullable()` turns pandas missing values into `None`, which SQLite stores as NULL.

### Running the pipeline: `autosignal/pipeline/runner.py`

- [`PipelineError (class)`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/runner.py#L32-L35) · lines 32–35
- [`NoBaseError (class)`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/runner.py#L38-L40) · lines 38–40
- [`_now()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/runner.py#L97-L98) · lines 97–98
- [`_plain()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/runner.py#L101-L112) · lines 101–112
- [`new_run_id()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/runner.py#L115-L116) · lines 115–116
- [`_Run (class)`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/runner.py#L119-L152) · lines 119–152
- [`_clean()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/runner.py#L155-L179) · lines 155–179
- [`render_outputs()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/runner.py#L48-L52) · lines 48–52
- [`_end_step12()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/runner.py#L43-L45) · lines 43–45
- [`_draw()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/runner.py#L214-L232) · lines 214–232
- [`run_pipeline()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/runner.py#L235-L273) · lines 235–273

**How it works:** `_clean()` calls steps 1 to 11 in order through `_Run.do()`, which times each step and keeps its log row. Worker processes are started after step 3, once the raw rows are freed, so they are ready for steps 9 and 11. `run_pipeline()` writes a **new** database file and only swaps it in after every step, the charts and the report have succeeded. If anything fails, the old data stays and the error is written to the log in plain words (`_plain()`): "the database is open in another program", not a Python traceback. `_draw()` builds the indexes and the Parquet file in two threads while the charts are drawn.

### Search queries: `autosignal/queries.py`

- [`make_name()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/queries.py#L40-L42) · lines 40–42
- [`family_body()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/queries.py#L64-L67) · lines 64–67
- [`_squash()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/queries.py#L70-L71) · lines 70–71
- [`_state()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/queries.py#L78-L81) · lines 78–81
- [`_car_pairs()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/queries.py#L84-L91) · lines 84–91
- [`vehicles()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/queries.py#L97-L116) · lines 97–116
- [`explore()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/queries.py#L119-L122) · lines 119–122

**How it works:** `vehicles()` matches every typed word against the make and family, ignoring spaces and hyphens, so "crv" finds CR-V. A typed year ("accord 2018") opens that year. The list of cars is read once per database state (`_state()`), not on every key press.

### The web API: `autosignal/api.py`

- [`create_app()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/api.py#L79-L253) · lines 79–253
- [`local_only()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/api.py#L89-L94) · lines 89–94
- [`known()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/api.py#L121-L123) · lines 121–123
- [`check_filters()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/api.py#L125-L127) · lines 125–127
- [`vehicles()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/api.py#L130-L132) · lines 130–132
- [`report()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/api.py#L135-L140) · lines 135–140
- [`report_reports()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/api.py#L143-L148) · lines 143–148
- [`explore()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/api.py#L151-L156) · lines 151–156
- [`start()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/api.py#L158-L164) · lines 158–164
- [`run()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/api.py#L167-L168) · lines 167–168
- [`import_new()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/api.py#L171-L172) · lines 171–172
- [`status()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/api.py#L175-L176) · lines 175–176
- [`pipeline_log()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/api.py#L179-L181) · lines 179–181
- [`demo_rows()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/api.py#L184-L185) · lines 184–185
- [`get_follows()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/api.py#L188-L190) · lines 188–190
- [`put_follow()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/api.py#L193-L197) · lines 193–197
- [`get_notifications()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/api.py#L200-L202) · lines 200–202
- [`read_notifications()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/api.py#L205-L208) · lines 205–208
- [`send_email()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/api.py#L211-L242) · lines 211–242
- [`index()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/api.py#L245-L250) · lines 245–250

**How it works:** FastAPI with the interactive docs turned off. `local_only()` refuses any request whose Host is not this computer, and any write from another web site, so a page on the internet cannot start a run through the browser. Every error has the same shape (`error`, `code`); a locked database gives 409 "busy", not 500. `index()` puts each CSS and JS file's time in its URL, so the browser never shows an old file after an edit. The routes only check the input and call `queries`, `jobs` or `emailer`.

### Web UI: `app/static/js/app.js`

- [`api()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/app.js#L19-L36) · lines 19–36
- [`channel()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/app.js#L39-L44) · lines 39–44
- [`tween()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/app.js#L47-L58) · lines 47–58
- [`clipTo()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/app.js#L61-L66) · lines 61–66
- [`carSVG()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/app.js#L84-L90) · lines 84–90
- [`toast()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/app.js#L98-L101) · lines 98–101
- [`closeOutside()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/app.js#L109-L114) · lines 109–114
- [`parseHash()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/app.js#L125-L136) · lines 125–136
- [`applyRoute()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/app.js#L140-L160) · lines 140–160
- [`transition()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/app.js#L162-L168) · lines 162–168
- [`setTheme()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/app.js#L187-L191) · lines 187–191
- [`putFollow()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/app.js#L205-L212) · lines 205–212
- [`setWatchCount()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/app.js#L216-L221) · lines 216–221
- [`setBell()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/app.js#L222-L227) · lines 222–227
- [`refreshBadges()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/app.js#L229-L234) · lines 229–234
- [`initSearch()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/app.js#L238-L297) · lines 238–297
- [`poll()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/app.js#L300-L320) · lines 300–320

**How it works:** The page shell that the three views build on. `parseHash()` and `applyRoute()` are a small hash router (`#report/HONDA/Accord/2018`, `#studio`, `#watchlist`). `channel()` makes a request lane that cancels the older request when a new one starts, so a slow answer never paints over a newer one. `poll` is one shared status poller: every 400 ms while a run is going, paused while the tab is hidden.

### `app/templates/index.html`

The one HTML page with the three views, the search box, the theme button and the bell. It is rendered by Jinja2 in `index()`.

---

## 🧪 My tests (46)

**[`tests/test_step1_read.py`](../tests/test_step1_read.py)** (9): [`test_columns_are_the_51_fields`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_step1_read.py#L12-L14) · [`test_read_keeps_window`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_step1_read.py#L17-L22) · [`test_read_columns`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_step1_read.py#L25-L27) · [`test_read_blanks_stay_empty_strings`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_step1_read.py#L30-L32) · [`test_read_logs_step1`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_step1_read.py#L35-L39) · [`test_read_zip_full`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_step1_read.py#L43-L46) · [`test_read_empty_window`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_step1_read.py#L49-L55) · [`test_the_fast_and_the_slow_reader_agree`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_step1_read.py#L58-L64) · [`test_a_broken_byte_is_read_by_the_slow_reader`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_step1_read.py#L67-L73)

**[`tests/test_steps_structure.py`](../tests/test_steps_structure.py)** (7): [`test_repeats_in_the_real_file`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_steps_structure.py#L72-L86) · [`test_exact_repeats_keep_the_numerically_lowest_odino`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_steps_structure.py#L89-L91) · [`test_other_date_or_parts_is_only_a_possible_repeat`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_steps_structure.py#L94-L98) · [`test_the_order_of_the_parts_does_not_matter`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_steps_structure.py#L101-L103) · [`test_deletion_notices_go_and_are_never_an_original`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_steps_structure.py#L107-L109) · [`test_blank_texts_are_never_repeats`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_steps_structure.py#L112-L114) · [`test_repeats_of_stored_complaints`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_steps_structure.py#L117-L122)

**[`tests/test_steps_values.py`](../tests/test_steps_values.py)** (3): [`test_miles_over_500k_null_and_max_logged`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_steps_values.py#L75-L86) · [`test_miles_under_100_flagged_not_changed`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_steps_values.py#L89-L94) · [`test_speed_999_null`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_steps_values.py#L97-L101)

**[`tests/test_runner.py`](../tests/test_runner.py)** (8): [`test_run_creates_tables_and_log`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_runner.py#L39-L55) · [`test_parts_of_removed_repeats_not_saved`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_runner.py#L58-L61) · [`test_failed_run_keeps_old_data`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_runner.py#L64-L74) · [`test_missing_file_is_plain`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_runner.py#L77-L81) · [`test_run_clears_imports_keeps_follows`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_runner.py#L188-L200) · [`test_report_files_unchanged_when_charts_fail`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_runner.py#L227-L255) · [`test_repeat_of_base_complaint_dropped_on_import`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_runner.py#L169-L185) · [`test_import_flags_possible_repeats_of_stored_complaints`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_runner.py#L136-L140)

**[`tests/test_api_read.py`](../tests/test_api_read.py)** (8): [`test_api_without_db_returns_first_run`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_read.py#L64-L68) · [`test_vehicles_search_case_insensitive`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_read.py#L71-L77) · [`test_search_with_year_opens_that_year`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_read.py#L84-L87) · [`test_search_with_a_year_without_complaints_opens_the_newest`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_read.py#L90-L91) · [`test_search_nicknames`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_read.py#L94-L98) · [`test_unknown_api_path_and_server_error_shape`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_read.py#L118-L124) · [`test_explore`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_read.py#L167-L171) · [`test_index_and_static`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_read.py#L174-L175)

**[`tests/test_api_jobs.py`](../tests/test_api_jobs.py)** (4): [`test_run_twice_409`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_jobs.py#L42-L48) · [`test_run_during_import_409`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_jobs.py#L51-L59) · [`test_status_poll_sequence`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_jobs.py#L62-L98) · [`test_run_then_import_end_to_end`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_jobs.py#L124-L179)

**[`tests/test_review.py`](../tests/test_review.py)** (5): [`test_other_database_errors_stay_500`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_review.py#L51-L58) · [`test_host_must_be_local`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_review.py#L61-L66) · [`test_origin_of_a_write_must_be_local`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_review.py#L69-L76) · [`test_search_matches_every_word`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_review.py#L97-L98) · [`test_search_wildcards_stay_literal_and_empty_stays_empty`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_review.py#L101-L104)

**[`tests/test_page.py`](../tests/test_page.py)** (2): [`test_index_page`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_page.py#L4-L12) · [`test_static_assets_are_served`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_page.py#L15-L17)

---

## 🎤 My part of the presentation

I open the presentation with the data set: where it comes from (NHTSA's Office of Defects Investigation), what one row is, and why the file is messy. Then I explain steps 1, 4 and 6 and the mileage chart.

## ✋ Checked by hand

The course asks us to look at the data ourselves, not only trust the code. These checks read real rows from the raw file and the database, separate from the pipeline. All results are also in [Checked by hand](../CLEANING_REPORT.md#checked-by-hand) in the cleaning report.

- [x] Read ten complaints marked as possible repeats beside their original, and write down whether each one really is a second report.
  **Result:** 3 look like the same owner sending the form twice (same state, received the same day), 5 are clearly other owners (other states, NHTSA's recall text) and 2 cannot be told. Keeping them instead of deleting them was right.
- [x] Read ten complaints with a mileage under 100 and write down which ones are really in thousands, to check that flagging them (not multiplying) was right.
  **Result:** 6 are cars at least two years old, so the number is almost surely in thousands; 3 are new cars where the low number may be real; 1 (a 2008 car with 1 mile) is wrong either way. Multiplying by 1,000 would have been wrong for 4 of the 10, so flagging was right.
