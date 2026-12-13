# AutoSignal cleaning report

The pipeline writes this file every time it runs. Every number in it comes from the cleaning log in the database, so this report, the Cleaning Studio and the database always agree.

- **Data source:** the NHTSA complaints flat file `COMPLAINTS_RECEIVED_2020-2024.zip` ([NHTSA datasets and APIs](https://www.nhtsa.gov/nhtsa-datasets-and-apis), [data dictionary](https://static.nhtsa.gov/odi/ffdd/cmpl/CMPL.txt)).
- **Run:** 12 December 2026, run `5ce341b3`, took 45 s.
- **Window:** the source file holds complaints received 2020 to 2024. This run covers complaints received 2020 to 2023. The 2024 rows are held back and added through Import 2024 archive on the Watchlist. This report describes the base run only.

## Honesty note

Reported by owners, not confirmed defects. Each row is a complaint an owner sent to NHTSA. It says what the owner reported, not that the car is faulty. A popular car has more owners and so more complaints.

## Fixes at a glance

27 distinct problems fixed in 12 steps. Every number comes from this run's cleaning log.

| # | Problem | What it caused | Fix | Rows or values | Step |
|---:|---|---|---|---:|---:|
| 1 | The file has no header row: 51 unnamed columns | No column could be read by name | Names from NHTSA's data dictionary | 418,885 | 1 |
| 2 | Tyres, equipment and child seats filed as complaints | Products that are not cars counted as cars | Keep product type V only | 4,133 | 2 |
| 3 | Rows with no product type | Rows that cannot be told apart from a car | Removed with the other non-vehicles | 7 | 2 |
| 4 | One row per part named, not per complaint | One owner counted once for every part | One row per complaint, parts in their own table | 93,224 | 3 |
| 5 | The same complaint sent twice | One owner counted twice | Removed when text, car, failure date and parts all match | 285 | 4 |
| 6 | Complaints NHTSA marked for deletion | Duplicates NHTSA itself withdrew | Removed on NHTSA's own note | 51 | 4 |
| 7 | The same text with another date or other parts | Cannot be proven a repeat | Kept and marked possible\_repeat\_of | 518 | 4 |
| 8 | Numbers and dates stored as text | No sum, average or date order possible | Real numbers and dates; junk becomes empty | 223,169 | 5 |
| 9 | Model year 9999 | A car built in the year 9999 | Emptied: not given | 232 | 5 |
| 10 | Mileage 0 | Averages pulled towards zero | Emptied: not given | 2,917 | 5 |
| 11 | 99 people injured | Sums of injuries inflated by 99 | Emptied: not given | 2 | 5 |
| 12 | 99 people killed | Sums of deaths inflated by 99 | Emptied: not given | 3 | 5 |
| 13 | Mileage over 500,000 | One value moves an average more than a thousand honest ones | Emptied | 202 | 6 |
| 14 | Speed over 200 mph | Impossible speeds in the data | Emptied | 138 | 6 |
| 15 | Mileage under 100, maybe meant in thousands | Very low mileages that may be wrong | Flagged maybe\_thousands, value kept | 1,946 | 6 |
| 16 | Failure more than a year before the model year | A car failing before it was built | Failure date emptied | 184 | 7 |
| 17 | Failure after NHTSA received the complaint | A failure reported before it happened | Failure date emptied | 4 | 7 |
| 18 | State codes that are not places | A state called "00" on a map | Emptied; military post codes kept | 22 | 8 |
| 19 | Texts written in capitals | Hard to read, reads as shouting | Sentence case; I, ABS, VIN and redactions keep capitals | 81,904 | 9 |
| 20 | Broken characters | Symbols where a letter should be | Removed | 35 | 9 |
| 21 | Extra spaces and line breaks | Ragged text | One space between words | 125,911 | 9 |
| 22 | Texts under 20 characters | Complaints that say nothing | Flagged too\_short and shown last | 986 | 9 |
| 23 | One model spelled many ways | The most common cars look rare | One family per model | 13,044 | 10 |
| 24 | One make spelled two ways | Mercedes-Benz split in two | One spelling per make | 706 | 10 |
| 25 | Model given as UNKNOWN or blank | A car family called Unknown | Family left empty | 101 | 10 |
| 26 | Mileage box empty, mileage in the text | Most complaints without a mileage | Read from the text, 100 to 500,000 | 16,186 | 11 |
| 27 | Texts naming several mileages | The failure mileage cannot be told | Flagged ambiguous, left out of the typical mileage | 3,262 | 11 |

## The steps at a glance

| Step | Name | Rows in | Rows out | Values changed |
|---|---|---:|---:|---:|
| 1 | Read the raw file | 418,885 | 320,869 | 0 |
| 2 | Keep vehicles only | 320,869 | 316,729 | 0 |
| 3 | One row per complaint | 316,729 | 223,505 | 0 |
| 4 | Remove repeat submissions | 223,505 | 223,169 | 0 |
| 5 | Find missing values in disguise | 223,169 | 223,169 | 3,154 |
| 6 | Remove impossible numbers | 223,169 | 223,169 | 340 |
| 7 | Fix dates that cannot be | 223,169 | 223,169 | 188 |
| 8 | Check place codes | 223,169 | 223,169 | 22 |
| 9 | Clean the owners' text | 223,169 | 223,169 | 166,770 |
| 10 | Unify model names | 223,169 | 223,169 | 13,044 |
| 11 | Read the text | 223,169 | 223,169 | 16,186 |
| 12 | Save to the database | 223,169 | 223,169 | 0 |

Values changed counts each value or text a step emptied or rewrote. The Cleaning Studio's "values repaired in place" total adds steps 5, 6, 7, 8 and 11 and leaves out step 9, which rewrites whole texts.

## Step 1: Read the raw file

Rows in: 418,885. Rows out: 320,869. Values changed: 0.

**What we found.** The source file holds complaints received 2020 to 2024: 418,885 rows and 51 columns, separated by tabs, with no header row. This run keeps the 320,869 rows received 2020 to 2023. The 2024 rows are held back; Import 2024 archive on the Watchlist adds them.

**Why it matters.** Without names a column is just a number. We take all the column names from the data dictionary NHTSA publishes beside the file, and read only the columns the app uses.

**What the code does (shortened).**

```python
chunks = pd.read_csv(f, sep="\t", header=None, names=COLUMNS, usecols=USECOLS, dtype=str,
                     quoting=csv.QUOTE_NONE, encoding="utf-8", encoding_errors="replace",
                     keep_default_na=False, chunksize=50_000)
for chunk in chunks:
    parts.append(chunk[chunk["LDATE"].between(*window)][USECOLS])
```

## Step 2: Keep vehicles only

Rows in: 320,869. Rows out: 316,729. Values changed: 0.

**What we found.** 4,140 rows were not vehicles: 2,398 tyres, 1,183 equipment, 552 child seats and 7 with no type.

**Why it matters.** A tyre complaint filed under a tyre brand would show up as a car that does not exist.

**What the code does.**

```python
out = df[df["PROD_TYPE"] == "V"]
```

**Before and after.**

| Before | After |
|---|---|
| ODINO 11296686: product type C, BRITAX B-SAFE ULTRA | removed (not a vehicle) |
| ODINO 11296791: product type E, NISSAN 999R5-AR000 | removed (not a vehicle) |
| ODINO 11298031: product type T, COOPER EVOLUTION TOUR | removed (not a vehicle) |

![Rows removed because they are not vehicles, and the vehicle rows kept, by product type](docs/cleaning/product_types.png)

*Rows removed because they are not vehicles, and the vehicle rows kept, by product type. Drawn with Matplotlib by the pipeline.*

**Why this chart.** Bars, because the labels are words and the counts differ widely.

**What it shows.** 316,729 vehicle rows stay; 4,140 rows about tyres, equipment and child seats leave before anything else is counted.

## Step 3: One row per complaint

Rows in: 316,729. Rows out: 223,505. Values changed: 0.

**What we found.** 316,729 rows hold 223,505 complaints. 66,611 complaints name two or more parts, the most naming 9.

**Why it matters.** NHTSA writes one row per part. Counting rows would count the same owner once for every part they named.

**What the code does (shortened).**

```python
complaints = df.drop_duplicates("ODINO")
p = df.loc[df["COMPDESC"] != "", ["ODINO", "COMPDESC"]].drop_duplicates()
part_group = p["COMPDESC"].str.split(":").str[0].str.strip()
```

**Before and after.**

| Before | After |
|---|---|
| ODINO 11292384: 3 rows | 1 complaint, 3 parts: SERVICE BRAKES, ELECTRICAL SYSTEM, ENGINE |
| ODINO 11292386: 3 rows | 1 complaint, 3 parts: SERVICE BRAKES, ELECTRONIC STABILITY CONTROL (ESC), VEHICLE SPEED CONTROL |
| ODINO 11292389: 3 rows | 1 complaint, 3 parts: SERVICE BRAKES, STEERING, SUSPENSION |

![Rows left after each structural step](docs/cleaning/rows.png)

*Rows left after each structural step. Drawn with Matplotlib by the pipeline.*

**Why this chart.** Bars in step order, because the story is how many rows each step leaves.

**What it shows.** 320,869 rows become 223,169 complaints. The biggest cut is "one row per complaint" (93,224 rows).

## Step 4: Remove repeat submissions

Rows in: 223,505. Rows out: 223,169. Values changed: 0.

**What we found.** Exact repeats, removed: 285 (same text, car, failure date and parts as an earlier complaint). NHTSA deletion notices, removed: 51 (NHTSA's own note says the complaint is a duplicate). Possible repeats, kept: 518 (same text and car, but another failure date or other parts).

**Why it matters.** An owner who sends the form twice is one owner, not two. But the same words alone prove nothing: one owner can report the same fault again on another day, and several owners can copy one text. So we remove a complaint only if its text, car, failure date and parts all match one with a lower number, or if NHTSA's own note says it is a duplicate. Any other complaint with the same text stays, is marked as a possible repeat and counts like the rest.

**What the code does (shortened).**

```python
NOTICE = re.compile(r"marked\s+for\s+deletion|duplicate\s+voq|delete\s+voq", re.I)
d = d.sort_values("n")                                  # lowest ODINO first
notice = d["text"].str.contains(NOTICE)                  # removed: NHTSA says it is a duplicate
same = d[d["key"].notna() & ~notice]                     # key: text, make, model, year
exact = same.duplicated(["key", "date", "parts"])        # removed: a lower ODINO matches in all four
kept = same[~exact]
start = kept.groupby("key")["odino"].transform("first")
flag = start.where(start != kept["odino"])               # kept: possible_repeat_of
```

**Before and after.**

| Before | After |
|---|---|
| ODINO 11297539: I WAS DRIVING ON THE FREEWAY AND MY HOOD FLEW UP AGAINST MY… | removed, repeat of ODINO 11297538 |
| ODINO 11297540: I WAS DRIVING ON THE FREEWAY AND MY HOOD FLEW UP AGAINST MY… | removed, repeat of ODINO 11297538 |
| ODINO 11425563: MARKED FOR DELETION BECAUSE IT IS AN INADVERTENT DUPLICATE … | removed, NHTSA marked it as a duplicate |
| ODINO 11438855: DUPLICATE VOQ \*\*\*\*\*\*\* THIS COMPLAINT IS BEING MARKED FOR DE… | removed, NHTSA marked it as a duplicate |
| ODINO 11299646: MY 2014 CHEVY TRAVERSE HAS BEEN HAVING THIS ISSUE FOR MONTH… | kept, possible repeat of ODINO 11299642 (another failure date and other parts) |
| ODINO 11299648: MY 2014 CHEVY TRAVERSE HAS BEEN HAVING THIS ISSUE FOR MONTH… | kept, possible repeat of ODINO 11299642 (another failure date and other parts) |

## Step 5: Find missing values in disguise

Rows in: 223,169. Rows out: 223,169. Values changed: 3,154.

**What we found.** 232 model years are 9999, 2,917 mileages are 0 and 5 injury or death counts are 99. These mean "not given". A further 126,999 mileages are simply blank.

**Why it matters.** NHTSA writes unknown years as 9999, many blank mileages as 0, and an unknown count of people hurt or killed as 99. Averaging them as real numbers drags every figure down.

**What the code does (shortened).**

```python
year, miles = _to_int(out["YEARTXT"]), _to_int(out["MILES"])
hurt, dead = _to_int(out["INJURED"]), _to_int(out["DEATHS"])
out["YEARTXT"] = year.mask(year == 9999)
out["MILES"] = miles.mask(miles == 0)
out["INJURED"], out["DEATHS"] = hurt.mask(hurt == 99), dead.mask(dead == 99)
out["FAILDATE"] = pd.to_datetime(fail, format="%Y%m%d", errors="coerce")
```

**Before and after.**

| Before | After |
|---|---|
| ODINO 11297633: GMC GM, YEARTXT 9999 | empty |
| ODINO 11298751: UNKNOWN UNKNOWN, YEARTXT 9999 | empty |
| ODINO 11292452: 2014 FORD FOCUS, MILES 0 | empty |
| ODINO 11292503: 2017 SUBARU CROSSTREK, MILES 0 | empty |
| ODINO 11517246: TESLA MODEL Y, INJURED 99 | empty |
| ODINO 11516232: BENTLEY ARNAGE, DEATHS 99 | empty |

## Step 6: Remove impossible numbers

Rows in: 223,169. Rows out: 223,169. Values changed: 340.

**What we found.** 202 mileages are above 500,000 (the highest is 9,848,609), 138 speeds are above 200 mph (the highest is 999) and 1,946 mileages under 100 are flagged, not changed.

**Why it matters.** One mileage of several million moves an average more than a thousand honest ones do.

**What the code does (shortened).**

```python
big_m, big_v = (m > 500_000).fillna(False), (v > 200).fillna(False)
under = ((m >= 1) & (m < 100)).fillna(False)
out["MILES"], out["VEH_SPEED"] = m.mask(big_m), v.mask(big_v)
out["miles_flag"] = under.map({True: "maybe_thousands", False: np.nan})   # value kept
```

**Before and after.**

| Before | After |
|---|---|
| ODINO 11366781: 2014 HYUNDAI AZERA, MILES 9848609 | empty |
| ODINO 11320959: 2014 MAZDA MAZDA6, MILES 9800000 | empty |
| ODINO 11522603: 2018 RAM 2500, VEH\_SPEED 999 | empty |
| ODINO 11421304: 2011 DODGE RAM 1500, VEH\_SPEED 999 | empty |

![Mileage before and after removing impossible values](docs/cleaning/miles.png)

*Mileage before and after removing impossible values. Drawn with Matplotlib by the pipeline.*

**Why this chart.** Before and after on the same scale, so only the change stands out.

**What it shows.** The 2,917 zeros and the 202 mileages above 500,000 are gone; the 1,946 under 100 stay, flagged.

## Step 7: Fix dates that cannot be

Rows in: 223,169. Rows out: 223,169. Values changed: 188.

**What we found.** 184 failure dates are more than a year before the car's model year (the earliest is 1917-01-01) and 4 are after NHTSA had the complaint.

**Why it matters.** A failure date more than a year before the car's model year, or after the complaint was received, cannot be right. The date is wrong, the complaint is not.

**What the code does (shortened).**

```python
before = (fail.dt.year < out["YEARTXT"] - 1).fillna(False)
after = (fail > out["LDATE"]).fillna(False) & ~before
out["FAILDATE"] = fail.mask(before | after)
```

**Before and after.**

| Before | After |
|---|---|
| ODINO 11318723: 2007 NISSAN FRONTIER, failed 1917-01-01 | failure date empty |
| ODINO 11326567: 2001 GMC YUKON XL, failed 1917-08-15 | failure date empty |
| ODINO 11400347: 2018 HONDA CR-V, failed 2021-03-12 | failure date empty |

![Year of failure before and after removing impossible dates](docs/cleaning/fail_years.png)

*Year of failure before and after removing impossible dates. Drawn with Matplotlib by the pipeline.*

**Why this chart.** A log scale before, so the few impossible years stay visible beside the many real ones.

**What it shows.** 188 failure dates that cannot be are emptied; what is left runs from 1994 to 2023.

## Step 8: Check place codes

Rows in: 223,169. Rows out: 223,169. Values changed: 22.

**What we found.** 22 state codes are not places: 00 (13), CD (6), UN (2), NN (1). AE, AA and AP stay: they are military post.

**Why it matters.** A map or count by state should not have a state called "??".

**What the code does (shortened).**

```python
s = out["STATE"].fillna("").str.strip().str.upper()
bad = (s != "") & ~s.isin(VALID_STATES)      # 50 states, DC, territories, AE AA AP
out["STATE"] = s.mask((s == "") | bad)
```

**Before and after.**

| Before | After |
|---|---|
| ODINO 11301858: STATE NN | empty |
| ODINO 11328216: STATE 00 | empty |
| ODINO 11425174: STATE UN | empty |
| ODINO 11292425: STATE AE | kept, military post |

## Step 9: Clean the owners' text

Rows in: 223,169. Rows out: 223,169. Values changed: 166,770.

**What we found.** 81,904 texts are all capitals, 3,192 carry redactions like [XXX], 986 are under 20 characters, 35 hold broken characters and 125,911 texts had extra spaces tidied.

**Why it matters.** People read these texts. Capitals read as shouting, and a text that says only "1" tells no one anything. The original stays in text_raw.

**What the code does (shortened).**

```python
bad = raw.str.contains(BAD_CHARS)                       # broken characters
tidy = raw.mask(bad, raw[bad].str.replace(BAD_CHARS, ""))
tidy = tidy.str.strip().str.replace(r"\s+", " ")
up = tidy.str.upper()
caps = (tidy == up) & (up != tidy.str.lower())          # written in capitals
text = tidy.mask(caps, sentence_case(tidy[caps]))
short = text.str.len() < 20                             # text_flag "too_short"
```

**Before and after.**

| Before | After |
|---|---|
| DRIVING AT THE HIGHWAY, CAR SUDDENLY SLOW DOWN FROM 70MPH TO 40-50MPH… | Driving at the highway, car suddenly slow down from 70mph to 40-50mph… |
| DEEP SLEEP MODE ACTIVATES AFTER 2 DAYS. MOST RECENT EXPERIENCE INVOLV… | Deep sleep mode activates after 2 days. Most recent experience involv… |
| TL- THE CONTACT OWNS A 2016 RAM 3500. THE CONTACT STATED THAT THE 201… | Tl- the contact owns a 2016 ram 3500. The contact stated that the 201… |
| STEERING ERRORS | Steering errors |

## Step 10: Unify model names

Rows in: 223,169. Rows out: 223,169. Values changed: 13,044.

**What we found.** 2,287 different model names became 2,034 families. The BMW 3 Series alone hides under 25 names: 328I (583), 335I (102), 328D (95), 330I (93), 320I (62) and more.

**Why it matters.** A buyer looks for a 3 Series, not a 328XI. Without families, the most common cars look rare.

**What the code does (shortened).**

```python
NAMES = {"TOWN AND COUNTRY": "Town & Country", "MUSTANG MACH E": "Mustang Mach-E", ...}   # families.py
BMW_SERIES = re.compile(r"\A(?:M?([1-8])(?:\d\d)?[A-Z]{0,3}(?:\s|$)|([1-8]) SERIES)")   # one of the make rules
raw = model.str.upper().str.strip().str.replace(r"\s+", " ")
series = raw[bmw].str.extract(BMW_SERIES)
base[bmw] = series[0].fillna(series[1]) + " Series"
family = raw.map(NAMES).fillna(rules).fillna(_title(raw))
rows = out.merge(pairs, how="left", on=["MAKETXT", "MODELTXT"])   # once per distinct name, then joined
```

**Before and after.**

| Before | After |
|---|---|
| FORD F-250 SD | F-250 Super Duty |
| CHRYSLER TOWN AND COUNTRY | Town &amp; Country |
| FORD F-350 SD | F-350 Super Duty |
| MERCEDES BENZ C300 | MERCEDES-BENZ C-Class |

![The 15 model names with the most complaints that were folded into a family](docs/cleaning/families.png)

*The 15 model names with the most complaints that were folded into a family. Drawn with Matplotlib by the pipeline.*

**Why this chart.** Bars with the raw name and its family, longest first.

**What it shows.** 2,287 model names became 2,034 families; the largest fold is F-250 SD into F-250 Super Duty (2,046 complaints).

## Step 11: Read the text

Rows in: 223,169. Rows out: 223,169. Values changed: 16,186.

**What we found.** 16,186 complaints with no mileage say it in the text, 3,262 texts name several different mileages and are flagged ambiguous and 145,129 sign tags were found across 10 signs.

**Why it matters.** The mileage column is empty for most complaints. Owners often wrote it in their own words anyway.

**What the code does (shortened).**

```python
MILES = re.compile(r"(\d(?:\d{0,2}(?:,\d{3})+|\d*))\s*(k)?\s*(?:miles|mileage|mi\b)", re.I)
m = texts.str.extractall(MILES)                         # every mileage in every text
v = m[0].str.replace(",", "").astype("int64") * m[1].notna().map({True: 1000, False: 1})
first = v.groupby(level=0).first()                      # miles_text, if 100 to 500,000
ambiguous = v[v.between(100, 500_000)].groupby(level=0).nunique() >= 2
hit = low.str.contains("steering", regex=False)        # one of the ten signs
```

**Before and after.**

| Before | After |
|---|---|
| ODINO 11292391: Oil dip stick smell like gas going inside the oil car lack power I no… | 3,000 miles |
| ODINO 11292570: 12,000 miles on car, rear brakes are at 2mm, front brakes 4mm. Volvo … | 12,000 miles |
| ODINO 11292438: Car starts to stall after 1000 miles driven in between oil changes. T… | 1,000 miles kept, flagged ambiguous |

![Mileage at failure against vehicle age, as a hexbin](docs/cleaning/age_miles.png)

*Mileage at failure against vehicle age, as a hexbin. Drawn with Matplotlib by the pipeline.*

**Why this chart.** A hexbin, not a scatter plot: this many points would hide each other, so each hexagon is shaded by how many fall in it.

**What it shows.** 104,011 complaints give both a failure date and a mileage. Half of them come from cars up to 5 years old with up to 67,000 miles. The dark band climbs with age: the older the car when it failed, the more miles it had done.

## Step 12: Save to the database

Rows in: 223,169. Rows out: 223,169. Values changed: 0.

**What we found.** 223,169 complaints, 316,355 complaint parts, 145,129 sign tags and a log of every step, in SQLite.

**Why it matters.** The dashboard reads the database, never the raw file, so every page shows the cleaned numbers.

**What the code does (shortened).**

```python
con = db.new_file(new)                       # a new database file beside the old one
_insert(con, *_rows(c, parts, tags, run.id))
log = _draw(run, con, tmp)                   # the indexes, the charts, the report and
                                             # data/clean/complaints.parquet
con.executemany(LOG_INSERT, log)
db.swap(new, db_path)                        # only now the new file takes the place of the old one
```

## Nuances

The judgement calls, and why the code makes them this way.

- **When a missing count stays missing and when it becomes 0.** NHTSA writes 99 for a number of people injured or killed that nobody gave. Those 5 counts become empty and stay missing: writing 0 would claim that nobody was hurt. A mileage of 0 (2,917) also stays missing. A count becomes 0 only where 0 is the true answer: crash and fire are yes-or-no boxes, so anything but Y is stored as 0, and a car's injury total adds nothing for a count that is missing.
- **Numbers with no unit or conversion factor.** A mileage under 100 may be in thousands, but nothing in the row says so. The 1,946 such values are kept as written and flagged, not multiplied by 1,000. In the owner's text, "63k miles" carries its own unit, so the k counts as 1,000; a number with no word for miles next to it is not read as a mileage.
- **Placeholders: 9999, 0 and 99.** Each is a number in the file but means "not given": 232 model years of 9999, 2,917 mileages of 0 and 5 counts of 99 become empty instead of being averaged as real values.
- **Military post codes.** AE, AA and AP look like typing errors but are the post codes of the armed forces abroad. The 77 complaints with them keep their code; only the 22 codes that are no place at all are emptied.
- **Possible repeats kept, not deleted.** The same words alone prove nothing: an owner can report the same fault again on another day, and owners copy texts from forums. The 518 complaints with the same text and car but another failure date or other parts stay, marked possible_repeat_of. Only the 285 that match in all four and the 51 NHTSA withdrew are removed.

## Checked by hand

These checks were made on the raw file and the database, separate from the pipeline. Each one reads real rows.

- The 2018 Honda Accord was counted again from the raw file, without the pipeline: 622 complaints received 2020 to 2023 as ACCORD and 41 as ACCORD HYBRID, the numbers the app shows. The 2024 rows hold 349 more as ACCORD; the import adds 346, because 3 are exact repeats of a complaint with a lower number.
- The complaints with NHTSA's own deletion note were listed and looked through. Each one really carries the note.
- The complaints 11431780 and 11431781 (Chevrolet Trax) were looked up in the raw file: the same text but other failure dates, so both stay and the second is marked as a possible repeat of the first. 11511260 and 11511261 (RAM 2500) are NHTSA deletion notes, so both go.
- An import was run twice. The second one added nothing.
- Ten possible repeats were read beside their original. 3 look like the same owner sending the form twice (same state, received the same day), 5 are clearly other owners (other states, NHTSA's recall text) and 2 cannot be told. Keeping them instead of deleting them was right.
- Ten mileages under 100 were read. 6 are cars at least two years old, so the number is almost surely in thousands; 3 are new cars where the low number may be real; 1 (a 2008 car with 1 mile) is wrong either way. Multiplying by 1,000 would have been wrong for 4 of the 10, so they stay flagged.
- Ten texts with several mileages were read. The first mileage is the failure mileage in 6; in 3 it is another number (the mileage between oil changes, a warranty limit, the mileage when the car was bought); in 1 no mileage was saved. Leaving them out of the typical mileage was right.

**A problem the checks found.** NHTSA writes some complaints itself, in a fixed form ("The contact owns a 2018 Honda Accord. The contact received notification of NHTSA Campaign Number ..."), so different owners can get the very same text. Of the 285 exact repeats that step 4 removes, 103 are such texts filed from another state than the complaint they repeat, so they are most likely other owners. Step 4 does not compare the state yet.

## What the data taught us

Four findings changed what the code does.

- AE, AA and AP are military post codes, not errors. Only the 22 truly invalid state codes are removed.
- A mileage under 100 is often written in thousands. The 1,946 such mileages are flagged, not guessed.
- The first mileage in a text is not always the failure mileage ("since about 10,000 miles, now 48,000"). The 3,262 texts that name several mileages are flagged ambiguous and not used for the typical mileage.
- One complaint can name several parts, up to 9 here. Counting rows would count one owner that many times.

## What ended up in the database

| Table | Rows |
|---|---:|
| complaints | 223,169 |
| complaint_parts | 316,355 |
| symptom_tags | 145,129 |
| cleaning_log | 12 |
