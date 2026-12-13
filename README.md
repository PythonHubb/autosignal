# AutoSignal

AutoSignal cleans the public NHTSA car complaint file step by step, stores it in a database and shows what owners report about a car in a web dashboard.

![The Report for a 2018 Honda Accord, dark theme](docs/screenshots/hero-dark.png)

## What it does

You pick a car and a model year. The Report shows which parts owners complain about, how the complaints changed by quarter, how the model years compare and what owners wrote in their own words. The first car you see is the 2018 Honda Accord.

- **Report:** one page per car and year, with hotspots on a car silhouette for the parts owners mention most.
- **Cleaning Studio:** runs the cleaning pipeline from the browser and shows every step with its real counts and examples.
- **Watchlist:** follow cars, import the 2024 archive and get a notification for each followed car that has reports added from it. You can also email yourself a report.

![The Cleaning Studio](docs/screenshots/studio.png)

![The Watchlist after importing the 2024 archive](docs/screenshots/watchlist.png)

The light theme is one click away.

![The Report in the light theme](docs/screenshots/light.png)

## How it works

```
Raw → Cleaning → Database → Charts → Dashboard
```

The raw file is `data/raw/COMPLAINTS_RECEIVED_2020-2024.zip` (418,885 rows). The pipeline keeps complaints received 2020 to 2023 as the base. The 2024 complaints are a fixed archive; Import 2024 archive on the Watchlist adds them. The dashboard reads only the database, never the raw file.

### The twelve cleaning steps

Each step is a separate tested function that logs its own counts. The numbers below are from the last run, written to [CLEANING_REPORT.md](CLEANING_REPORT.md) by the pipeline itself. The report has the code, before and after examples and a chart for several steps.

| Step | What it does | Count |
|---|---|---|
| 1 | Reads the raw file in chunks and keeps 2020 to 2023 | 418,885 rows read, 320,869 kept |
| 2 | Keeps vehicles only (drops tyres, equipment, child seats) | 4,140 rows removed |
| 3 | One row per complaint (the file has one row per part) | 316,729 rows became 223,505 complaints |
| 4 | Removes proven repeats only: an exact copy (same text, car, failure date and parts), or NHTSA's own deletion note | 285 + 51 removed, 518 possible repeats kept and marked |
| 5 | Turns disguised missing values (year 9999, mileage 0, 99 injured) into blanks | 3,154 values |
| 6 | Removes impossible numbers (mileage over 500,000, speed over 200 mph) | 340 values |
| 7 | Clears failure dates that cannot be right | 188 dates |
| 8 | Checks state codes (military post codes stay) | 22 codes |
| 9 | Cleans the owners' text (capitals, redactions, broken characters, spaces) | 166,770 texts, originals kept |
| 10 | Unifies model names into families | 2,287 names became 2,034 families |
| 11 | Reads mileage and ten signs from the text | 16,186 mileages recovered, 145,129 sign tags |
| 12 | Saves everything to SQLite | 223,169 complaints in the database |

![Mileage before and after removing impossible values](docs/cleaning/miles.png)

![Model names folded into families](docs/cleaning/families.png)

### Checking one car

NHTSA lists 663 complaints for the 2018 Honda Accord received 2020 to 2023 (622 as Accord, 41 as Accord Hybrid). Hybrids stay a separate family. 27 of the 622 have the same text as another complaint for the same car, but another failure date or other parts, so they stay as possible repeats; none is a proven repeat. That leaves 663 − 41 = 622 complaints, the number the Report shows before the 2024 import. The import adds 346 more.

This was counted again from the raw file, without the pipeline, and the numbers match. The 2024 rows hold 349 Accord complaints; 3 of them are exact repeats of a complaint with a lower number, so the import adds 346. All the hand checks and their results are in [Checked by hand](CLEANING_REPORT.md#checked-by-hand).

## Run it

You need Python 3.12 or newer. The project was tested on Windows with Python 3.13. It was not tested on macOS or Linux, but nothing in it is specific to Windows.

Windows: double-click `start.bat`. The first time, it installs what the app needs, which takes a few minutes. It also works from a ZIP downloaded from GitHub.

Windows by hand (PowerShell):

```powershell
git clone https://github.com/PythonHubb/autosignal.git
cd autosignal
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python run.py
```

macOS and Linux (Terminal):

```bash
git clone https://github.com/PythonHubb/autosignal.git
cd autosignal
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python run.py
```

The app opens at http://localhost:8000. Pass `--no-browser` to `run.py` if you do not want the browser to open.

First run: there is no database yet, so open the Cleaning Studio and press Run. A dialog asks first, because a run clears the 2024 import; the cars you follow stay. It took about 45 seconds on a two-core laptop (the 2024 import about 25 seconds) and writes a database of about 340 MB (`autosignal.db`, not committed). Most of that time is the cleaning itself: pandas works through 223,169 owner texts with regular expressions, split over the processor's cores. A bar shows how far it is. When it finishes, the Report and the Watchlist work.

## Email (optional)

The "Email me this report" link and the email copy of a Watchlist import need an SMTP account. The rest of the app works without it. To use a Gmail account:

1. Turn on 2-step verification for the Google account and create an App Password.
2. Copy `.env.example` to `.env`.
3. Fill in these names: `SMTP_HOST` (smtp.gmail.com), `SMTP_PORT` (587), `SMTP_USER` (your address), `SMTP_PASSWORD` (the App Password) and `SMTP_FROM` (the sender address).
4. Restart `python run.py`.

`.env` is never committed. Without it, the email dialog tells you that email is not set up.

## Read the cleaned data from Parquet

Step 12 of every run and every import also writes all cleaned complaints to `data/clean/complaints.parquet` (about 180 MB after the 2024 import, not committed). Parquet stores each column apart, so a reader reads only the columns it needs. `tools/read_parquet.py` reads one make and model year with `pd.read_parquet(columns=[...], filters=[...])`: only the eight listed columns, with the rows filtered by `filters=` as they are read. It never reads the whole file, unless you add `--benchmark` to compare with a full read.

```bash
python tools/read_parquet.py --make HONDA --year 2018
python tools/read_parquet.py --make HONDA --year 2018 --benchmark
```

After the base run and the 2024 import, `--benchmark` printed:

```
                              rows  columns      memory      time
full read                  290,453       21    396.4 MB    1.14 s
HONDA 2018                   3,738        8      0.4 MB    0.07 s
```

`--year` is optional. The file needs `pyarrow`, which is in `requirements.txt`. The app itself still reads from SQLite.

## Tests

```bash
python -m pytest -m "not slow"
python -m pytest -m slow
```

The fast run has 206 tests and takes about a minute and a half. The slow run has 3 tests that run the whole pipeline on the real raw file; it took about 2.5 minutes here. Both passed on Windows with Python 3.13.

## Project structure

```
run.py                 starts the server on 127.0.0.1:8000
requirements.txt       .env.example
CLEANING_REPORT.md     written by the pipeline
autosignal/
  api.py db.py jobs.py queries.py emailer.py config.py
  pipeline/            steps.py text.py families.py runner.py report.py charts.py ...
app/
  templates/           index.html and the two email templates
  static/              css, js, self-hosted fonts, charts drawn by Matplotlib
data/
  raw/                 the NHTSA zip
  clean/               complaints.parquet, written by step 12 (not committed)
  reference/           body_types.csv and the demo rows
docs/
  cleaning/            charts used in CLEANING_REPORT.md
  screenshots/         the pictures in this README
tests/                 one test file per area, plus a 300-row real sample
tools/                 make_fixture.py, read_parquet.py, check_run.py, screenshots.mjs
```

## Data source and honesty note

The data is the NHTSA Office of Defects Investigation complaints file, from [NHTSA datasets and APIs](https://www.nhtsa.gov/nhtsa-datasets-and-apis). It is US government data in the public domain.

Every row is a complaint an owner sent to NHTSA. It says what the owner reported, not that the car is faulty. Cars that sell more have more owners and so more complaints, which makes counts hard to compare between models. NHTSA gives no body type, so the body types come from a table we wrote by hand for the 300 families with the most complaints (`data/reference/body_types.csv`). Other cars show no body type.

One known limit, found by the hand checks: NHTSA writes some complaints itself in a fixed form, so different owners can get the very same text. Of the 285 exact repeats that step 4 removes, 103 are such texts filed from another state than the complaint they repeat, so they are most likely other owners. Step 4 does not compare the state yet.

## What the course asks for, and where it is

| Asked for | Where it is |
|---|---|
| Messy data → cleaning → database → visual application, all in code | `autosignal/pipeline/` (twelve steps) → SQLite (`autosignal.db`) → the web dashboard |
| A cleaning report: each problem and its fix | [CLEANING_REPORT.md](CLEANING_REPORT.md), written by the pipeline on every run: 27 problems, 12 steps, code, before and after, charts |
| A graphical interface | the web dashboard: Report, Cleaning Studio and Watchlist |
| Library functions, not loops | the steps use pandas masks, `groupby`, `merge`, `str` methods and `extractall`. No loop goes over the complaints row by row. The few loops go over short fixed lists (file chunks, the ten signs, the twelve steps, the few example strings for the report) and each one has a `# loop:` comment saying what it goes over |
| Dirty data | 418,885 raw rows with no header, placeholders (9999, 0, 99), impossible numbers and dates, repeats, all-capital texts, 2,287 model names for 2,034 car families |
| Visualization: Matplotlib and beyond | six Matplotlib charts in the report (bars, before and after, log scale, a hexbin); the dashboard draws its own charts in the browser (a line chart of complaints per quarter, a lollipop chart of model years, hotspots on a car silhouette) |
| Bonus: a pipeline web page | the Cleaning Studio: the raw file, every step with its real counts, the database and the dashboard |
| Bonus: Parquet | step 12 writes `data/clean/complaints.parquet`; `tools/read_parquet.py` reads only the columns and rows it needs |

## Team and contributions

Every member owns three cleaning steps and the charts that go with them, and also Python code, web UI, tests and docs. Nobody did only one kind of work. The details, function by function and test by test, are in each person's contribution file. The project was pushed to GitHub from one account, so the commit history does not show who wrote what. The contribution files are that record.

| Name | Student ID | GitHub | Cleaning steps | Charts | Other parts | Contribution |
|---|---|---|---|---|---|---|
| Rosha Vafaee Shahi | 2309116505 | [roshavafaei](https://github.com/roshavafaei) | 1 Read the raw file · 4 Remove repeats · 6 Impossible numbers | mileage before and after | pipeline runner, web API, search, page shell and router, README | [Rosha's file](contributions/ROSHA_VAFAEE_SHAHI_2309116505_roshavafaei.md) |
| Seyedfarnam Niroomand | 2509015231 | [Farnam-N](https://github.com/Farnam-N) | 2 Keep vehicles · 8 Place codes · 10 Model families | product types, model families, chart machinery | cleaning report writer, Cleaning Studio, demo rows, body types, run check | [Farnam's file](contributions/SEYEDFARNAM_NIROOMAND_2509015231_Farnam-N.md) |
| Mohamed A Khalifa Omar | 2509115214 | [mohamedelmismary](https://github.com/mohamedelmismary) | 3 One row per complaint · 9 Owners' text · 11 Read the text | rows per step, hexbin | worker processes, Report queries and page, email, styles, test sample | [Mohamed's file](contributions/MOHAMED_A_KHALIFA_OMAR_2509115214_mohamedelmismary.md) |
| Borna Anlar | 2509115360 | [borna111184-creator](https://github.com/borna111184-creator) | 5 Missing values in disguise · 7 Impossible dates · 12 Save to the database | failure years | database, background runs, 2024 import, Parquet, Watchlist, setup and start scripts | [Borna's file](contributions/BORNA_ANLAR_2509115360_borna111184-creator.md) |

In the presentation each of us explains our own three steps and charts, in step order. Rosha opens with the data set.

| Step | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | 12 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Presented by | Rosha | Farnam | Mohamed | Rosha | Borna | Rosha | Borna | Farnam | Mohamed | Farnam | Mohamed | Borna |

COE203 Advanced Python, PythonHub Team. Professor: Prof. Yiğit Bekir Kaya.
