# 👨‍💻 Mohamed A Khalifa Omar

- **Student ID:** 2509115214
- **GitHub:** [mohamedelmismary](https://github.com/mohamedelmismary)
- **Project:** [AutoSignal README](../README.md) · [Cleaning report](../CLEANING_REPORT.md)

> ℹ️ The whole project was pushed to GitHub from one account, so the commit history does not show who wrote what. **This file is the record of what I did.** Like everyone in the team, I own cleaning steps, charts, Python code, web UI, tests and docs.

---

## 🧹 My cleaning steps: 3, 9 and 11

I wrote steps 3, 9 and 11 of the twelve, their tests and their part of the cleaning report. They fix 7 of the 27 problems in the [Fixes at a glance](../CLEANING_REPORT.md#fixes-at-a-glance) table. Every number below is from the last run, read from the cleaning log.

| # | Problem | What it caused | My fix | Rows or values | Step |
|---:|---|---|---|---:|---:|
| 4 | One row per part named, not per complaint | One owner counted once for every part | One row per complaint, parts in their own table | 93,224 | 3 |
| 19 | Texts written in capitals | Hard to read, reads as shouting | Sentence case; I, ABS, VIN and redactions keep capitals | 81,904 | 9 |
| 20 | Broken characters | Symbols where a letter should be | Removed | 35 | 9 |
| 21 | Extra spaces and line breaks | Ragged text | One space between words | 125,911 | 9 |
| 22 | Texts under 20 characters | Complaints that say nothing | Flagged too\_short and shown last | 986 | 9 |
| 26 | Mileage box empty, mileage in the text | Most complaints without a mileage | Read from the text, 100 to 500,000 | 16,186 | 11 |
| 27 | Texts naming several mileages | The failure mileage cannot be told | Flagged ambiguous, left out of the typical mileage | 3,262 | 11 |

### Step 3: One row per complaint

**The problem.** NHTSA writes one row per part, not per complaint. 316,729 rows hold 223,505 complaints; 66,611 complaints name two or more parts, the most naming 9.

**My fix.** The first row of each ODINO is the complaint. The parts move to their own table, `complaint_parts`, one row per distinct (ODINO, part).

**The code** ([`autosignal/pipeline/steps.py`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/steps.py#L122-L125), lines 122–125):

```python
    complaints = df.drop_duplicates("ODINO")
    p = df.loc[df["COMPDESC"] != "", ["ODINO", "COMPDESC"]].drop_duplicates()
    parts = pd.DataFrame({"odino": p["ODINO"], "part_raw": p["COMPDESC"],
                          "part_group": _by_value(p["COMPDESC"], lambda s: s.str.split(":").str[0].str.strip())}).reset_index(drop=True)
```

**The hard parts, and why the code does it this way:**

- **Counting rows counts people twice.** An owner who names brakes, engine and steering is one owner, not three. Every count in the app is a count of complaints.
- **The parts are not lost.** They go to their own table, so the Report can still say which parts owners name most. A complaint with three parts counts once for each of its parts there, and once in the total.
- **Part groups.** A part like "SERVICE BRAKES, HYDRAULIC:FOUNDATION COMPONENTS" is grouped by the text before the colon. That runs once per distinct part name (`_by_value`), not once per row.

**Where it is:** [`one_row_per_complaint()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/steps.py#L120-L136) · lines 120–136

### Step 9: Clean the owners' text

**The problem.** 81,904 texts are written in capitals, 35 hold broken characters, 125,911 have extra spaces or line breaks and 986 are under 20 characters.

**My fix.** Broken characters are removed, every run of whitespace becomes one space, and texts written all in capitals are put in sentence case. Texts under 20 characters are flagged `too_short` and shown last. The original stays in `text_raw`.

**The code** ([`autosignal/pipeline/text.py`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/text.py#L82-L91), lines 82–91):

```python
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
```

**The hard parts, and why the code does it this way:**

- **Only all-capital texts change case.** A text the owner wrote in normal case is left exactly as written. `all_caps()` checks that the text equals its upper-case form and has at least one letter.
- **Some words must stay in capitals.** After lower-casing, the pronoun I, acronyms (ABS, VIN, NHTSA, TPMS…) and redactions like [XXX] are put back in capitals. A redaction is NHTSA hiding a name; it must still look like one.
- **A short text is flagged, not deleted.** "Steering errors" says little, but it is still a complaint about a car. It counts, and it is shown at the end of the list.
- **Speed.** These are regular expressions over 223,169 texts. Cheap tests run first (`str.isascii()`, `"xxx" in text`), so the slow pattern only runs on the few texts that need it, and `in_parallel()` shares the work over the processor's cores. The answer is the same as on one core; a test checks that.

**Where it is:** [`ACRONYMS`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/text.py#L5) · line 5 · [`REDACTION`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/text.py#L10) · line 10 · [`BAD_CHARS`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/text.py#L17) · line 17 · [`_upper()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/text.py#L40-L41) · lines 40–41 · [`sentence_case()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/text.py#L44-L51) · lines 44–51 · [`one_space()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/text.py#L67-L74) · lines 67–74 · [`all_caps()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/text.py#L77-L79) · lines 77–79 · [`clean_texts()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/text.py#L82-L91) · lines 82–91 · [`clean_text()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/steps.py#L332-L350) · lines 332–350

### Step 11: Read the text

**The problem.** The mileage column is empty for most complaints (126,999 blank, plus the zeros of step 5). Owners often wrote the mileage in their own words anyway.

**My fix.** Where `MILES` is empty, the first mileage in the text (100 to 500,000) is saved as `miles_text`: 16,186 recovered. Ten signs (steering, stalling, airbag…) are tagged from word patterns: 145,129 tags.

**The code** ([`autosignal/pipeline/text.py`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/text.py#L54-L64), lines 54–64):

```python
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
```

**The hard parts, and why the code does it this way:**

- **"63k miles" carries its own unit.** The `k` means 1,000, so it counts as 63,000. A number with no word for miles next to it is never read as a mileage.
- **The first mileage is not always the failure mileage.** "Since about 10,000 miles, now 48,000" names two. The 3,262 texts with two or more different mileages are flagged `ambiguous` and left out of the typical mileage, instead of guessing which one is right.
- **The text only fills a gap.** A mileage from the text is used only where the `MILES` column is empty. The owner's number in the form wins.
- **`extractall()`, not a loop.** It finds every mileage in every text at once, then `groupby(level=0)` takes the first one and counts the different ones per complaint.

**Where it is:** [`MILES`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/text.py#L19) · line 19 · [`SIGNS`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/text.py#L21-L32) · lines 21–32 · [`miles_in()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/text.py#L54-L64) · lines 54–64 · [`read_texts()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/text.py#L94-L105) · lines 94–105 · [`read_text()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/steps.py#L393-L422) · lines 393–422

---

## 📊 My charts

### `rows.png`: [`_rows()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/charts.py#L102-L110) · lines 102–110

![rows](../docs/cleaning/rows.png)

- **Why this chart:** Bars in step order, because the story is how many rows each step leaves.
- **What it shows:** 320,869 rows become 223,169 complaints. The biggest cut is "one row per complaint" (93,224 rows).

### `age_miles.png`: [`_age_miles()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/charts.py#L193-L214) · lines 193–214

![age_miles](../docs/cleaning/age_miles.png)

- **Why this chart:** A hexbin, not a scatter plot: 104,011 points would hide each other, so each hexagon is shaded by how many complaints fall in it (log scale).
- **What it shows:** Half of the complaints come from cars up to 5 years old with up to 67,000 miles. The dark band climbs with age: the older the car when it failed, the more miles it had done.

---

## 📋 My files

| Part | File | What I did there |
|------|------|------------------|
| Cleaning | [`autosignal/pipeline/steps.py`](../autosignal/pipeline/steps.py) | steps 3, 9 and 11 |
| Cleaning | [`autosignal/pipeline/text.py`](../autosignal/pipeline/text.py) | text cleaning, mileage from the text, the ten signs |
| Cleaning | [`autosignal/pipeline/parallel.py`](../autosignal/pipeline/parallel.py) | shares steps 9 and 11 over the processor's cores |
| Charts | [`autosignal/pipeline/charts.py`](../autosignal/pipeline/charts.py) | the step 3 rows chart and the hexbin (`_rows()`, `_age_miles()`, `age_miles_points()`, `points_of()`) |
| Database queries | [`autosignal/queries.py`](../autosignal/queries.py) | the Report: `report()`, `reports()`, `_quarters()`, `_parts()`, `_marks()`, `pick_years()`, `top_part()` |
| Notifications | [`autosignal/emailer.py`](../autosignal/emailer.py) | builds and sends the report and watchlist emails over SMTP |
| Notifications | [`app/templates/email_report.html`](../app/templates/email_report.html) | the report email |
| Notifications | [`app/templates/email_watch.html`](../app/templates/email_watch.html) | the watchlist email |
| Web UI | [`app/static/js/report.js`](../app/static/js/report.js) | the Report view (the dashboard) |
| Web UI | [`app/static/js/email.js`](../app/static/js/email.js) | the "Email me this report" dialog |
| Web UI | [`app/static/css/app.css`](../app/static/css/app.css) | layout and component styles |
| Test data | [`tools/make_fixture.py`](../tools/make_fixture.py) | builds the 300-row test sample from real raw lines |
| Test data | [`tests/fixtures/sample_raw.tsv`](../tests/fixtures/sample_raw.tsv) | the 300 real raw lines, unchanged |
| Tests | [`tests/test_text.py`](../tests/test_text.py) | steps 9 and 11 |
| Tests | [`tests/test_parallel.py`](../tests/test_parallel.py) | the same answer on one core and on many |
| Tests | [`tests/test_email.py`](../tests/test_email.py) | email |
| Tests | [`tests/test_steps_structure.py`](../tests/test_steps_structure.py) | step 3 tests |
| Tests | [`tests/test_api_read.py`](../tests/test_api_read.py) | Report tests |
| Tests | [`tests/test_report_md.py`](../tests/test_report_md.py) | hexbin tests |
| Tests | [`tests/test_review.py`](../tests/test_review.py) | hotspot tests |
| Docs | [`contributions/MOHAMED_A_KHALIFA_OMAR_2509115214_mohamedelmismary.md`](MOHAMED_A_KHALIFA_OMAR_2509115214_mohamedelmismary.md) | this file |

---

## 🔍 The rest of my code, function by function

### Many cores: `autosignal/pipeline/parallel.py`

- [`_ready()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/parallel.py#L14-L16) · lines 14–16
- [`start()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/parallel.py#L19-L28) · lines 19–28
- [`stop()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/parallel.py#L31-L35) · lines 31–35
- [`pool()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/parallel.py#L38-L39) · lines 38–39
- [`in_parallel()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/parallel.py#L42-L59) · lines 42–59

**How it works:** `in_parallel(fn, *columns)` cuts the columns into chunks of 4,000 rows, runs `fn` on each chunk in a worker process and joins the answers with `pd.concat()`. Under 20,000 rows it just calls `fn`, because starting a process takes longer. If no worker can start (memory, a locked-down computer), one core does the work: slower, but it works.

### The hexbin: `autosignal/pipeline/charts.py`

- [`age_miles_points()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/charts.py#L180-L182) · lines 180–182
- [`points_of()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/charts.py#L185-L190) · lines 185–190
- [`_age_miles()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/pipeline/charts.py#L193-L214) · lines 193–214

**How it works:** Vehicle age at failure is the failure year minus the model year. The mileage is the form's mileage, or the text's if the form is empty, and never a flagged one. `points_of()` works the pairs out from the complaints as they are saved, so the chart does not read them back from the database.

### Report queries: `autosignal/queries.py`

- [`part_labels()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/queries.py#L45-L48) · lines 45–48
- [`part_label()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/queries.py#L51-L52) · lines 51–52
- [`pick_years()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/queries.py#L55-L61) · lines 55–61
- [`_quarters()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/queries.py#L125-L133) · lines 125–133
- [`_parts()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/queries.py#L136-L145) · lines 136–145
- [`_marks()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/queries.py#L148-L164) · lines 148–164
- [`reports()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/queries.py#L167-L191) · lines 167–191
- [`report()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/queries.py#L194-L213) · lines 194–213
- [`top_part()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/queries.py#L234-L242) · lines 234–242

**How it works:** `report()` gives one car and model year: complaints, crashes, injuries, the median mileage, complaints per quarter, the parts and the signs. The median is used, not the mean: a few very high mileages would pull a mean up. `top_part()` counts complaints, not part rows, so a complaint with three brake parts counts once. `_marks()` gives the places in a text where a sign was found, so the page can highlight them.

### Email: `autosignal/emailer.py`

- [`NotConfigured (class)`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/emailer.py#L16-L17) · lines 16–17
- [`SendFailed (class)`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/emailer.py#L20-L21) · lines 20–21
- [`AuthFailed (class)`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/emailer.py#L24-L25) · lines 24–25
- [`RecipientRefused (class)`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/emailer.py#L28-L29) · lines 28–29
- [`valid_address()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/emailer.py#L32-L33) · lines 32–33
- [`_message()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/emailer.py#L45-L50) · lines 45–50
- [`build_report_email()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/emailer.py#L53-L72) · lines 53–72
- [`build_watch_email()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/emailer.py#L78-L92) · lines 78–92
- [`send()`](https://github.com/PythonHubb/autosignal/blob/main/autosignal/emailer.py#L95-L114) · lines 95–114

**How it works:** Builds a plain-text and an HTML email from the Jinja2 templates and sends it with `smtplib` over STARTTLS. Each kind of failure is its own exception, so the page can say what went wrong ("the server refused the login") without ever showing the password.

### The test sample: `tools/make_fixture.py`

- [`main()`](https://github.com/PythonHubb/autosignal/blob/main/tools/make_fixture.py#L24-L95) · lines 24–95

**How it works:** Takes real raw lines from the zip, unchanged: rows with every kind of problem the steps fix. The tests run on real dirty data, not on rows we made up.

### Web UI: `app/static/js/report.js`

- [`renderHero()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/report.js#L84-L99) · lines 84–99
- [`renderSpots()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/report.js#L104-L121) · lines 104–121
- [`showDetail()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/report.js#L122-L134) · lines 122–134
- [`renderStats()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/report.js#L202-L209) · lines 202–209
- [`renderLolly()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/report.js#L210-L218) · lines 210–218
- [`drawTrend()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/report.js#L224-L243) · lines 224–243
- [`renderTrend()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/report.js#L245-L252) · lines 245–252
- [`renderSigns()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/report.js#L253-L258) · lines 253–258
- [`markup()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/report.js#L289-L294) · lines 289–294
- [`renderReports()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/report.js#L323-L334) · lines 323–334
- [`loadReports()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/report.js#L335-L350) · lines 335–350
- [`applyFilter()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/report.js#L351-L354) · lines 351–354
- [`renderBodies()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/report.js#L360-L362) · lines 360–362

**How it works:** The dashboard: the car silhouette with hotspots sized by complaints (`renderSpots()`), the stat cards, every model year as a lollipop chart, complaints per quarter as a line, the signs, and the owners' own words with the sign highlighted (`markup()`). Every figure comes from the API.

### Web UI: `app/static/js/email.js`

- [`setBusy()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/email.js#L18) · line 18
- [`problem()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/email.js#L19-L22) · lines 19–22
- [`open()`](https://github.com/PythonHubb/autosignal/blob/main/app/static/js/email.js#L24-L35) · lines 24–35

**How it works:** The email dialog. It checks the address first, sends to `/api/email`, and shows the server's own message when something goes wrong.

### `app/static/css/app.css`

Layout and component styles of the three views.

### `app/templates/email_report.html`

The HTML report email.

### `app/templates/email_watch.html`

The HTML watchlist email.

### `tests/fixtures/sample_raw.tsv`

300 real raw lines from the NHTSA file, unchanged.

---

## 🧪 My tests (49)

**[`tests/test_text.py`](../tests/test_text.py)** (12): [`test_sentence_case_vw`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_text.py#L42-L44) · [`test_sentence_case_leaves_the_verb_led_alone`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_text.py#L47-L48) · [`test_mixed_case_untouched`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_text.py#L51-L54) · [`test_sentence_case_pronouns_and_redactions`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_text.py#L57-L59) · [`test_clean_text_columns_and_counts`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_text.py#L62-L77) · [`test_clean_text_counts_tidied_spaces_too`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_text.py#L80-L88) · [`test_miles_from_text_cases`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_text.py#L91-L99) · [`test_signs_vw`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_text.py#L102-L104) · [`test_miles_text_only_when_blank`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_text.py#L107-L121) · [`test_fixture_runs`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_text.py#L124-L127) · [`test_acronyms_and_i_anywhere`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_text.py#L130-L132) · [`test_short_brackets_are_not_redactions`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_text.py#L135-L136)

**[`tests/test_parallel.py`](../tests/test_parallel.py)** (3): [`test_worker_processes_give_the_same_answer`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_parallel.py#L25-L28) · [`test_one_process_when_workers_cannot_start`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_parallel.py#L32-L36) · [`test_the_run_s_worker_processes_give_the_same_answer`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_parallel.py#L39-L46)

**[`tests/test_email.py`](../tests/test_email.py)** (16): [`test_email_not_configured_503`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_email.py#L64-L69) · [`test_email_bad_port_counts_as_not_configured`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_email.py#L72-L74) · [`test_email_bad_address_422`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_email.py#L77-L82) · [`test_email_crlf_rejected`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_email.py#L85-L89) · [`test_email_report_sent`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_email.py#L92-L99) · [`test_email_unknown_car_and_year`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_email.py#L102-L106) · [`test_email_send_failed_502`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_email.py#L109-L112) · [`test_email_auth_failed_502_message`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_email.py#L115-L119) · [`test_email_recipient_refused_422`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_email.py#L122-L125) · [`test_email_password_never_logged`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_email.py#L128-L134) · [`test_email_html_escapes_text`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_email.py#L137-L146) · [`test_email_watch_empty_422`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_email.py#L149-L151) · [`test_email_watch_without_new_reports_422`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_email.py#L164-L168) · [`test_email_watch_has_one_section_per_car_with_new_reports`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_email.py#L171-L185) · [`test_email_send_unicode_or_value_error_is_send_failed`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_email.py#L189-L193) · [`test_singular_counts_read_right`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_email.py#L196-L207)

**[`tests/test_steps_structure.py`](../tests/test_steps_structure.py)** (2): [`test_parts_fold`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_steps_structure.py#L34-L50) · [`test_parts_distinct_and_blank`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_steps_structure.py#L53-L56)

**[`tests/test_api_read.py`](../tests/test_api_read.py)** (12): [`test_report_featured_car_shape`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_read.py#L17-L33) · [`test_report_tiny_car`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_read.py#L36-L42) · [`test_report_path_roundtrip`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_read.py#L45-L53) · [`test_report_text_is_escaped_in_json`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_read.py#L56-L61) · [`test_bad_year_422`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_read.py#L101-L104) · [`test_empty_year_200`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_read.py#L107-L110) · [`test_unknown_family_404`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_read.py#L113-L115) · [`test_reports_filters_order_and_marks`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_read.py#L127-L143) · [`test_too_short_last_and_part_label`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_read.py#L146-L152) · [`test_parts_count_complaints_once`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_read.py#L155-L164) · [`test_family_without_model_year_404`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_read.py#L178-L183) · [`test_huge_offset_is_not_a_crash`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_api_read.py#L186-L188)

**[`tests/test_report_md.py`](../tests/test_report_md.py)** (2): [`test_age_and_mileage_counted_in_step_11`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_report_md.py#L179-L186) · [`test_hexbin_points_from_memory_match_the_database`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_report_md.py#L204-L216)

**[`tests/test_review.py`](../tests/test_review.py)** (2): [`test_top_part_counts_complaints_per_label_not_part_rows`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_review.py#L158-L166) · [`test_hotspot_with_several_labels_names_them_all`](https://github.com/PythonHubb/autosignal/blob/main/tests/test_review.py#L169-L175)

---

## 🎤 My part of the presentation

I explain steps 3, 9 and 11, the rows chart and the hexbin, and why we chose a hexbin and not a scatter plot.

## ✋ Checked by hand

The course asks us to look at the data ourselves, not only trust the code. These checks read real rows from the raw file and the database, separate from the pipeline. All results are also in [Checked by hand](../CLEANING_REPORT.md#checked-by-hand) in the cleaning report.

- [x] Read ten texts that name several mileages, and write down which mileage is the failure mileage, to check that flagging them was right.
  **Result:** The first mileage is the failure mileage in 6; in 3 it is another number (the mileage between oil changes, a warranty limit, the mileage when the car was bought); in 1 no mileage was saved. Leaving them out of the typical mileage was right.
