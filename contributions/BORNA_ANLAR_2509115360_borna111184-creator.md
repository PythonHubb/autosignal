# 👨‍💻 Borna Anlar

- **Student ID:** 2509115360
- **GitHub:** [borna111184-creator](https://github.com/borna111184-creator)
- **Project:** [AutoSignal README](../README.md) · [Cleaning report](../CLEANING_REPORT.md)

> ℹ️ The whole project was pushed to GitHub from one account, so the commit history does not show who wrote what. **This file is the record of what I did.** Like everyone in the team, I own cleaning steps, charts, Python code, web UI, tests and docs.

---

## 🧹 My cleaning steps: 5, 7 and 12

I wrote steps 5, 7 and 12 of the twelve, their tests and their part of the cleaning report. They fix 7 of the 27 problems in the [Fixes at a glance](../CLEANING_REPORT.md#fixes-at-a-glance) table. Every number below is from the last run, read from the cleaning log.

| # | Problem | What it caused | My fix | Rows or values | Step |
|---:|---|---|---|---:|---:|
| 8 | Numbers and dates stored as text | No sum, average or date order possible | Real numbers and dates; junk becomes empty | 223,169 | 5 |
| 9 | Model year 9999 | A car built in the year 9999 | Emptied: not given | 232 | 5 |
| 10 | Mileage 0 | Averages pulled towards zero | Emptied: not given | 2,917 | 5 |
| 11 | 99 people injured | Sums of injuries inflated by 99 | Emptied: not given | 2 | 5 |
| 12 | 99 people killed | Sums of deaths inflated by 99 | Emptied: not given | 3 | 5 |
| 16 | Failure more than a year before the model year | A car failing before it was built | Failure date emptied | 184 | 7 |
| 17 | Failure after NHTSA received the complaint | A failure reported before it happened | Failure date emptied | 4 | 7 |

### Step 5: Find missing values in disguise

**The problem.** NHTSA writes an unknown model year as 9999, many unknown mileages as 0 and an unknown number of people hurt or killed as 99. Averaged as real numbers they drag every figure: 232 years, 2,917 mileages and 5 counts.

**My fix.** Text becomes real numbers and dates. 9999, 0 and 99 in those columns become empty (NULL). Anything that is not a number becomes empty too, and nothing raises an error.

**The code** ([`autosignal/pipeline/steps.py`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/steps.py#L234-L256), lines 234–256):

```python
    year = _to_int(out["YEARTXT"])
    miles = _to_int(out["MILES"])
    y9999, m0 = year == 9999, miles == 0
    ...
    out["YEARTXT"] = year.mask(y9999)
    out["MILES"] = miles.mask(m0)
    out["VEH_SPEED"] = _to_int(out["VEH_SPEED"])
    hurt, dead = _to_int(out["INJURED"]), _to_int(out["DEATHS"])
    h99, d99 = (hurt == 99).fillna(False), (dead == 99).fillna(False)  # 99 is the placeholder for "not given"
    ...
    out["INJURED"], out["DEATHS"] = hurt.mask(h99), dead.mask(d99)
    fail = _by_value(out["FAILDATE"], lambda s: s.str.strip())
    out["FAILDATE"] = pd.to_datetime(fail, format="%Y%m%d", errors="coerce")
    out["_faildate_junk"] = fail.where((fail != "") & out["FAILDATE"].isna())
```

**The hard parts, and why the code does it this way:**

- **When does a missing count stay missing, and when is it 0?** An injury count of 99 means nobody gave the number. Writing 0 would claim that nobody was hurt, so it stays empty. A mileage of 0 also stays empty: NHTSA writes many unknown mileages as 0, and 2,917 zeros would pull the typical mileage down. A count becomes 0 only where 0 is the true answer: crash and fire are yes-or-no boxes, so anything but "Y" is stored as 0 (in step 12).
- **`errors="coerce"`.** `pd.to_numeric(..., errors="coerce")` turns junk like "N/A" into `<NA>` instead of stopping the run. Values of 10^15 or more become `<NA>` too, so a long run of digits cannot overflow.
- **Nullable `Int64`, not `float`.** A float column would turn 2018 into 2018.0 and use NaN for missing. `Int64` keeps whole numbers whole and has a real missing value.
- **A broken failure date is counted in step 7.** An unreadable date becomes `NaT` here, but its text is kept in a private column, so step 7 can count and log it as a date fix.

**Where it is:** [`_to_int()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/steps.py#L212-L217) · lines 212–217 · [`_miles_hist()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/steps.py#L220-L222) · lines 220–222 · [`_car()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/steps.py#L225-L226) · lines 225–226 · [`disguised_missing()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/steps.py#L229-L260) · lines 229–260

### Step 7: Fix dates that cannot be

**The problem.** 184 failure dates are more than a year before the car's model year (the earliest is 1917-01-01) and 4 are after NHTSA received the complaint.

**My fix.** Those failure dates are emptied. The complaint stays: the date is wrong, the complaint is not.

**The code** ([`autosignal/pipeline/steps.py`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/steps.py#L291-L307), lines 291–307):

```python
    fail = out["FAILDATE"]
    junk_text = out.pop("_faildate_junk") if "_faildate_junk" in out else pd.Series(pd.NA, index=out.index, dtype=object)
    junk = junk_text.notna()
    before = (fail.dt.year < out["YEARTXT"] - 1).fillna(False).to_numpy(dtype=bool)
    after = (fail > out["LDATE"]).fillna(False).to_numpy(dtype=bool) & ~before
    before, after = pd.Series(before, index=out.index), pd.Series(after, index=out.index)
    bad = before | after
    ...
    out["FAILDATE"] = fail.mask(bad)
```

**The hard parts, and why the code does it this way:**

- **Why "model year minus 1"?** A car of model year 2019 is often sold, and can fail, in 2018. So a failure one year before the model year is allowed; more than one year is not.
- **An empty model year skips the check.** With no model year there is nothing to compare, so `fillna(False)` keeps the date instead of guessing.
- **Two different rules, counted apart.** "Before it was built" and "after it was reported" are different mistakes, so the log counts them apart (184 and 4).

**Where it is:** [`_year_counts()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/steps.py#L283-L284) · lines 283–284 · [`impossible_dates()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/steps.py#L287-L311) · lines 287–311

### Step 12: Save to the database

**The problem.** The dashboard must never read the raw file. The cleaned data, its parts, its signs and the log of every step have to be saved together.

**My fix.** 223,169 complaints, 316,355 parts, 145,129 sign tags and the cleaning log go into SQLite. Every cleaned complaint is also written to `data/clean/complaints.parquet`.

**The code** ([`autosignal/pipeline/runner.py`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/runner.py#L241-L259), lines 241–259):

```python
    try:
        c, parts, tags = _clean(run, source, BASE_WINDOW)
        run.step, t0, before = 12, _now(), set(run.ctx.counts)
        con = db.new_file(new)
        complaints, *rows = _rows(c, parts, tags, run.id)
        con.execute("BEGIN")
        _insert(con, *rows)
        con.execute("COMMIT")
        r12 = _step12(run, c, parts, tags, t0, before)
        out_root = Path(out_root)
        out_root.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkdtemp(prefix=".render-", dir=out_root))
        log = _draw(run, con, tmp, complaints)
        con.execute("BEGIN")
        con.executemany(LOG_INSERT, log)
        con.execute("COMMIT")
        con.close()
        db.swap(new, db_path)
        _move_into_place(tmp, out_root)
```

**The hard parts, and why the code does it this way:**

- **A run that fails must not leave half a database.** The run writes a **new** database file next to the old one. Only when every step, the charts and the report succeed does `db.swap()` put it in place, taking the followed cars along. Until then the app keeps reading the old data.
- **`executemany()`, not a loop of inserts.** `_values()` turns each table into one list of rows (with `None` where a value is missing) and `executemany()` writes it in one go.
- **The 2024 import adds, it does not rebuild.** `run_import()` runs steps 1 to 11 on the 2024 rows, skips complaints that are already stored, saves the rest in one transaction and makes a notification for each followed car that got new complaints. Running it twice adds nothing.
- **Parquet (a bonus point).** Parquet stores each column apart, so a reader can load only the columns and rows it needs. If the Parquet copy cannot be replaced (Windows keeps open files locked), the database is still saved, and the next import writes the copy again from the database.

**Where it is:** [`_values()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/runner.py#L182-L186) · lines 182–186 · [`_rows()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/runner.py#L189-L199) · lines 189–199 · [`_insert()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/runner.py#L202-L204) · lines 202–204 · [`_step12()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/runner.py#L207-L211) · lines 207–211 · [`write_parquet()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/runner.py#L55-L64) · lines 55–64 · [`_stored_parquet()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/runner.py#L67-L78) · lines 67–78 · [`_move_into_place()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/runner.py#L81-L94) · lines 81–94 · [`run_import()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/runner.py#L305-L362) · lines 305–362

---

## 📊 My charts

### `fail_years.png`: [`_fail_years()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/charts.py#L146-L165) · lines 146–165

![fail_years](../docs/cleaning/fail_years.png)

- **Why this chart:** A log scale before, so the few impossible years stay visible beside the many real ones.
- **What it shows:** 188 failure dates that cannot be are emptied; what is left runs from 1994 to 2023.

---

## 📋 My files

| Part | File | What I did there |
|------|------|------------------|
| Cleaning | [`autosignal/pipeline/steps.py`](../autosignal/pipeline/steps.py) | steps 5 and 7 |
| Pipeline | [`autosignal/pipeline/runner.py`](../autosignal/pipeline/runner.py) | step 12 (saving the tables, Parquet) and the 2024 import |
| Database | [`autosignal/db.py`](../autosignal/db.py) | SQLite: tables, indexes, connections, swapping in a new database file |
| Background runs | [`autosignal/jobs.py`](../autosignal/jobs.py) | one run or import at a time, in a background thread, with its progress |
| Charts | [`autosignal/pipeline/charts.py`](../autosignal/pipeline/charts.py) | `_fail_years()`: the step 7 chart |
| Database queries | [`autosignal/queries.py`](../autosignal/queries.py) | the Watchlist: `follows()`, `set_follow()`, `notifications()`, `mark_read()`, `last_import()` |
| Parquet | [`tools/read_parquet.py`](../tools/read_parquet.py) | reads only the columns and rows it needs from the Parquet file |
| Setup | [`autosignal/config.py`](../autosignal/config.py) | paths, date windows, SMTP settings from `.env` |
| Setup | [`run.py`](../run.py) | starts the server and opens the browser once it answers |
| Setup | [`start.bat`](../start.bat) | double-click start on Windows: makes the virtual environment and installs what is needed |
| Setup | [`requirements.txt`](../requirements.txt) | the Python packages |
| Setup | [`.env.example`](../.env.example) | the SMTP setting names, with no values |
| Setup | [`pytest.ini`](../pytest.ini) | test settings and the `slow` marker |
| Web UI | [`app/static/js/watchlist.js`](../app/static/js/watchlist.js) | the Watchlist view: followed cars, the 2024 import, notifications |
| Web UI | [`app/static/css/tokens.css`](../app/static/css/tokens.css) | colour and size tokens for the dark and light themes |
| Web UI | [`app/static/css/base.css`](../app/static/css/base.css) | base styles and fonts |
| Docs | [`tools/screenshots.mjs`](../tools/screenshots.mjs) | takes the screenshots in the README |
| Docs | [`docs/screenshots/`](../docs/screenshots/) | the README pictures |
| Tests | [`tests/test_steps_values.py`](../tests/test_steps_values.py) | steps 5 and 7 |
| Tests | [`tests/test_runner.py`](../tests/test_runner.py) | import, schema and Parquet tests |
| Tests | [`tests/test_api_jobs.py`](../tests/test_api_jobs.py) | job, follow and notification tests |
| Tests | [`tests/test_review.py`](../tests/test_review.py) | database tests |
| Tests | [`tests/test_swap.py`](../tests/test_swap.py) | swapping in the new database |
| Tests | [`tests/test_read_parquet.py`](../tests/test_read_parquet.py) | Parquet reading |
| Tests | [`tests/test_run.py`](../tests/test_run.py) | starting the app |
| Tests | [`tests/test_smoke.py`](../tests/test_smoke.py) | paths |
| Tests | [`tests/test_e2e_real.py`](../tests/test_e2e_real.py) | the whole pipeline on the real raw file |
| Docs | [`contributions/BORNA_ANLAR_2509115360_borna111184-creator.md`](BORNA_ANLAR_2509115360_borna111184-creator.md) | this file |

---

## 🔍 The rest of my code, function by function

### The database: `autosignal/db.py`

- [`Connection (class)`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/db.py#L45-L55) · lines 45–55
- [`connect()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/db.py#L58-L75) · lines 58–75
- [`new_file()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/db.py#L78-L87) · lines 78–87
- [`remove()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/db.py#L90-L92) · lines 90–92
- [`swap()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/db.py#L95-L119) · lines 95–119
- [`_swap_now()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/db.py#L122-L138) · lines 122–138
- [`create_indexes()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/db.py#L141-L144) · lines 141–144
- [`create_tables()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/db.py#L147-L149) · lines 147–149
- [`init_schema()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/db.py#L152-L154) · lines 152–154
- [`has_base()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/db.py#L157-L158) · lines 157–158
- [`ensure()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/db.py#L161-L185) · lines 161–185

**How it works:** Four data tables (`complaints`, `complaint_parts`, `symptom_tags`, `cleaning_log`) and three for the app (`follows`, `notifications`, `imports`). One covering index holds every column a car's report needs, so a report is read from the index alone, never from the long rows with their texts. `connect()` turns on WAL, so the app can keep reading while a run writes, and waits up to 30 seconds for a lock. `swap()` waits until nobody has the database open before it replaces the file.

### Background runs: `autosignal/jobs.py`

- [`Busy (class)`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/jobs.py#L17-L18) · lines 17–18
- [`_idle()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/jobs.py#L21-L23) · lines 21–23
- [`status()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/jobs.py#L29-L34) · lines 29–34
- [`join()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/jobs.py#L37-L42) · lines 37–42
- [`_on_step()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/jobs.py#L45-L56) · lines 45–56
- [`_finish()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/jobs.py#L59-L63) · lines 59–63
- [`_work()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/jobs.py#L66-L80) · lines 66–80
- [`start()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/jobs.py#L83-L101) · lines 83–101

**How it works:** A run takes about 45 seconds, so it runs in a background thread and the page asks `/api/pipeline/status` for its progress. Only one run or import can go at a time; a second one gets `Busy` (409).

### Watchlist queries: `autosignal/queries.py`

- [`last_import()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/queries.py#L226-L231) · lines 226–231
- [`follows()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/queries.py#L307-L329) · lines 307–329
- [`set_follow()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/queries.py#L332-L337) · lines 332–337
- [`notifications()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/queries.py#L340-L344) · lines 340–344
- [`mark_read()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/queries.py#L347-L348) · lines 347–348

**How it works:** `follows()` gives each followed car with its count and how many complaints the imports added. `last_import()` adds up every import since the base run, so a later empty import does not hide the earlier ones.

### Reading Parquet (bonus): `tools/read_parquet.py`

- [`read()`](https://github.com/PythonHubb/autosignal/blob/main/tools/read_parquet.py#L18-L21) · lines 18–21
- [`_timed()`](https://github.com/PythonHubb/autosignal/blob/main/tools/read_parquet.py#L24-L27) · lines 24–27
- [`main()`](https://github.com/PythonHubb/autosignal/blob/main/tools/read_parquet.py#L30-L47) · lines 30–47

**How it works:** `pd.read_parquet(columns=[...], filters=[...])` reads only eight columns, and filters the rows as they are read. With `--benchmark` it compares with a full read: 0.4 MB and 0.07 s for HONDA 2018 against 396 MB and 1.14 s for the whole file.

### Settings: `autosignal/config.py`

- [`smtp()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/config.py#L18-L21) · lines 18–21

**How it works:** The SMTP settings come from `.env`; if any is empty, email is "not set up" and the rest of the app still works.

### Starting the app: `run.py`

- [`answers()`](https://github.com/PythonHubb/autosignal/blob/main/run.py#L13-L18) · lines 13–18
- [`open_when_ready()`](https://github.com/PythonHubb/autosignal/blob/main/run.py#L21-L28) · lines 21–28

**How it works:** Opens the browser only once the server answers, because the first import of pandas and Matplotlib takes seconds.

### Web UI: `app/static/js/watchlist.js`

- [`whenText()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/watchlist.js#L29-L33) · lines 29–33
- [`sync()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/watchlist.js#L37-L51) · lines 37–51
- [`spark()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/watchlist.js#L54-L58) · lines 54–58
- [`cardHtml()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/watchlist.js#L59-L69) · lines 59–69
- [`paintCards()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/watchlist.js#L99-L110) · lines 99–110
- [`paintNotes()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/watchlist.js#L111-L117) · lines 111–117
- [`stage()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/watchlist.js#L118-L126) · lines 118–126
- [`paintImport()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/watchlist.js#L128-L140) · lines 128–140
- [`loadFollows()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/watchlist.js#L144-L152) · lines 144–152
- [`loadNotes()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/watchlist.js#L153-L157) · lines 153–157
- [`follow()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/watchlist.js#L161-L173) · lines 161–173
- [`unfollow()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/watchlist.js#L174-L190) · lines 174–190
- [`showError()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/watchlist.js#L210-L214) · lines 210–214
- [`start()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/watchlist.js#L219-L232) · lines 219–232
- [`finish()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/watchlist.js#L236-L249) · lines 236–249
- [`onStatus()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/watchlist.js#L251-L263) · lines 251–263

**How it works:** The followed cars as cards with a small trend line (`spark()`), the Import 2024 archive button with a progress bar in four stages, and the notifications. Unfollowing can be undone from the toast.

### `start.bat`

Makes `.venv`, installs `requirements.txt` the first time, then runs `run.py`.

### `app/static/css/tokens.css`

The colour tokens of the dark and light themes.

---

## 🧪 My tests (44)

**[`tests/test_steps_values.py`](../tests/test_steps_values.py)** (8): [`test_year_9999_becomes_null`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_steps_values.py#L34-L41) · [`test_miles_zero_becomes_null`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_steps_values.py#L44-L51) · [`test_injured_deaths_99_mean_not_given`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_steps_values.py#L54-L64) · [`test_step5_types_and_junk`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_steps_values.py#L67-L72) · [`test_fail_before_model_year_null`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_steps_values.py#L104-L115) · [`test_fail_after_received_null`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_steps_values.py#L118-L123) · [`test_unparseable_faildate_counts_in_step7_blank_does_not`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_steps_values.py#L126-L135) · [`test_fixture_end_to_end`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_steps_values.py#L155-L160)

**[`tests/test_runner.py`](../tests/test_runner.py)** (10): [`test_import_requires_base`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_runner.py#L84-L86) · [`test_import_idempotent`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_runner.py#L89-L98) · [`test_import_twice_adds_nothing_and_notifies_nobody`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_runner.py#L116-L133) · [`test_version_1_database_keeps_its_data`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_runner.py#L143-L154) · [`test_import_makes_notifications_for_follows`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_runner.py#L157-L166) · [`test_stale_new_tables_dropped`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_runner.py#L203-L212) · [`test_old_schema_version_reset`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_runner.py#L215-L224) · [`test_step12_writes_the_cleaned_complaints_to_parquet`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_runner.py#L258-L268) · [`test_import_reads_the_database_when_the_parquet_file_is_out_of_step`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_runner.py#L272-L291) · [`test_a_parquet_file_that_cannot_be_replaced_after_the_commit_is_a_warning_and_the_next_import_mends_it`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_runner.py#L294-L329)

**[`tests/test_api_jobs.py`](../tests/test_api_jobs.py)** (9): [`test_import_before_base_409`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_jobs.py#L101-L104) · [`test_status_reports_error_with_step`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_jobs.py#L107-L114) · [`test_unexpected_exception_ends_in_error`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_jobs.py#L117-L121) · [`test_follow_put_idempotent`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_jobs.py#L196-L200) · [`test_follow_unfollow_roundtrip`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_jobs.py#L203-L213) · [`test_follow_validation`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_jobs.py#L216-L222) · [`test_follows_and_notifications_without_base`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_jobs.py#L225-L230) · [`test_notifications_mark_read`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_jobs.py#L233-L244) · [`test_an_import_whose_parquet_copy_is_behind_ends_done_with_the_warning`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_jobs.py#L281-L287)

**[`tests/test_review.py`](../tests/test_review.py)** (6): [`test_ensure_keeps_a_busy_database`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_review.py#L16-L30) · [`test_busy_timeout_is_30_seconds`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_review.py#L33-L38) · [`test_locked_database_is_409_busy`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_review.py#L41-L48) · [`test_failed_import_rolls_back`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_review.py#L107-L124) · [`test_last_import_adds_up_every_import`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_review.py#L127-L138) · [`test_notification_names_the_card_label_never_unknown`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_review.py#L141-L155)

**[`tests/test_swap.py`](../tests/test_swap.py)** (4): [`test_a_car_followed_during_the_run_is_kept`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_swap.py#L23-L29) · [`test_the_swap_waits_for_an_open_connection`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_swap.py#L32-L46) · [`test_reading_goes_on_during_runs`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_swap.py#L49-L66) · [`test_a_database_held_by_another_program_gives_a_plain_error`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_swap.py#L69-L83)

**[`tests/test_read_parquet.py`](../tests/test_read_parquet.py)** (2): [`test_reads_only_the_columns_and_rows_it_needs`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_read_parquet.py#L14-L25) · [`test_a_normal_call_never_reads_the_whole_file`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_read_parquet.py#L28-L39)

**[`tests/test_run.py`](../tests/test_run.py)** (3): [`test_browser_opens_only_once_the_port_answers`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_run.py#L8-L14) · [`test_browser_never_opens_when_the_server_never_answers`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_run.py#L17-L22) · [`test_a_busy_port_ends_with_a_plain_sentence`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_run.py#L25-L37)

**[`tests/test_smoke.py`](../tests/test_smoke.py)** (1): [`test_config_paths`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_smoke.py#L4-L8)

**[`tests/test_e2e_real.py`](../tests/test_e2e_real.py)** (1): [`test_real_file_run_follow_import_import_again`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_e2e_real.py#L22-L47)

---

## 🎤 My part of the presentation

I explain steps 5, 7 and 12 and the failure-year chart, then the database and the Parquet bonus (`tools/read_parquet.py --benchmark`).

## ✋ Checked by hand

The course asks us to look at the data ourselves, not only trust the code. These checks read real rows from the raw file and the database, separate from the pipeline. All results are also in [Checked by hand](../CLEANING_REPORT.md#checked-by-hand) in the cleaning report.

- [x] Look up the complaints 11431780 and 11431781 (Chevrolet Trax) and 11511260 and 11511261 (RAM 2500) in the raw file, and check that the first pair stays and the second pair goes.
  **Result:** 11431780 and 11431781 have the same text but other failure dates: both stay, and the second is marked as a possible repeat of the first. 11511260 and 11511261 are NHTSA deletion notes: both go.
