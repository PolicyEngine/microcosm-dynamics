# A yearly record of three kinds of earnings

## 1. What it's for

The model's yearly records of pay stop in 2022, let nobody join, and don't hold what the retirement earnings test counts. After this pull request a projection can record all pay, covered pay and what the test counts, for everybody, each year from 2010 on.

## 2. What to build

One new module, `src/populace_dynamics/earnings_recorder.py`. Section 6.1 of `docs/design/open_population.md` asks for it.

**Why three.** By 42 U.S.C. 403(f)(5)(A) the test counts "(i) the sum of his wages for services rendered in such year and his net earnings from self-employment for such year, minus (ii) any net loss". (C) adds noncovered jobs. So a public job outside Social Security counts, and a business loss lowers this count, not covered wages.

**The rows.** One row a person, exactly these columns:

|Columns|Meaning|
|-|-|
|`person_id`, `year`, `weight`|`int64`, `int64`, `float64`; weights never change|
|`labor`|all pay from work|
|`covered_least`, `covered_most`|the least and most possible covered wages plus self-employment income (411(b)), before the yearly maximum; equal if known|
|`earnings_test`|what the test counts|
|`labor_origin`, `covered_origin`, `earnings_test_origin`|reported, projected, filled (assumed) or unknown|
|`labor_note`, `covered_note`, `earnings_test_note`|filled: the assumption's id; unknown: a reason; otherwise optional|

Amounts are `float64` dollars of that year: NaN if the origin is unknown, otherwise finite. Only `labor` and `earnings_test` may be negative. A caller's reasons are `outside_earnings_law`, `coverage_unresolved`, `earnings_test_unresolved` and `source_missing`.

**The functions.**

- `labor_rows(frame, *, origin="projected")` turns a projected year into rows, or with `reported` the opening year, whose pay is the survey's. It reads `person_id`, `year`, `age` (`int64`, or `Int64` without gaps), `weight`, `earnings` and, with `earnings_domain_mask` (`engine/earnings_domain.py`), `earnings_domain`. Pay becomes `labor`; covered pay is 0 to all of it; the earnings test is unknown, `earnings_test_unresolved`. A known 0 is 0 in all three. But `apply_earnings` (`engine/steps.py`) writes an undrawn 0 outside the domain and, in projected years, under 15: that's `outside_earnings_law` in all three.
- `EarningsHistory.start(rows, *, run_id)` opens an immutable record, 2010 or later.
- `history.append(rows, *, year, events=())` returns a new one with the next year; `events` holds its `FlowEvent`s (`open_population/events.py`).
- `history.amount(person_id, year, account)` returns `Amount(value, least, most, state, origin, note)`. The account is `labor`, `covered` or `earnings_test`. A known amount is also its `least` and `most`.
- `history.table()` copies all rows, by year and person. `history.counts()` is a DataFrame: `people` and `weight` by `year`, `account`, `state`, `origin` and, if unknown, `note`.
- `history.to_json()`, `EarningsHistory.from_json(text, *, expected_digest=None)`, and `history.digest`, the text's SHA-256. Floats are stored as `float.hex()`.

**Who has a row.** Everybody, from first to last year. If no row comes for a year of death or emigration, the record writes one, unknown throughout (`died_in_year`, `emigrated_in_year`).

**What `amount` says:**

|Year asked about|State|Note|
|-|-|-|
|amount known|`known_amount`, `known_zero`|the row's|
|least below most|`unknown`, with both ends|`coverage_unresolved`|
|origin unknown|`unknown`|the row's|
|before immigration; after emigration|`unknown`|`before_entry`; `after_emigration`|
|before a birth; after a death|`absent`|`not_born`; `after_death`|

The rest is `None`: `value` after the first line, `least` and `most` after the second, `origin` after the third.

## 3. What it refuses

`EarningsHistoryError(ValueError)` has a `reason` and `person_ids`:

|Reason|When|
|-|-|
|`year_skipped`|`year` isn't the next|
|`person_missing`|somebody here has neither row nor exit|
|`person_unannounced`|a new person without an entry|
|`person_returned`|a row or entry after an exit|
|`weight_changed`|in a row or an event|
|`bad_event`|another year, two exits, entry of somebody here, exit of somebody else|
|`bad_row`|anything else against part 2: a missing column, an empty `run_id`, rows of another year, pay where nothing is drawn|
|`not_recorded`|a person, year or account outside the record|
|`bad_text`|other fields or digest|

## 4. Tests, before the code: `tests/test_earnings_recorder.py`

**1. Three amounts, 2010,** reported, with weights 1 to 4.

|Person|Labor|Covered: least, most|Earnings test|
|-|-|-|-|
|Anna, covered job|50,000|50,000; 50,000|50,000|
|Ben, noncovered public job|60,000|0; 0|60,000|
|Cleo, 30,000 covered wages, 10,000 business loss|20,000|30,000; 30,000|20,000|
|Dan, 18,000 covered, 7,000 unclear|25,000|18,000; 25,000|unknown|

`covered` counts: 2 people of weight 4 `known_amount`, 1 of 2 `known_zero`, 1 of 4 `unknown`.

**2. Coming and going.** Case 1 goes on. In 2011 Ben dies and Eva (weight 5) immigrates. In 2012 Eva emigrates, Fay (6) is born, and Gus (7) immigrates and dies. Entries need `entry_kind`: `ENTRY_KIND_BIRTH` or `ENTRY_KIND_IMMIGRANT` (`engine/entrant_schedule.py`). No rows come for exit years. 2010–2013 have 4, 5, 6 and 4 rows, of weight 10, 15, 26 and 14. Ben: `died_in_year`, then `after_death`. Eva: `before_entry` in 2010, `emigrated_in_year` in 2012, `after_emigration` in 2013. Fay in 2011: `not_born`.

**3. From the projection.** People of 40 earn 40,000, 0, 0 and 0, the third outside the domain, the fourth without a marker. A fifth, inside, is 12 with 0. The first's covered pay is 0 to 40,000. The second is `known_zero` throughout, the last three unknown. `Int64` columns give the same rows. 500 for the third is a `bad_row`.

**4.** Each refusal in part 3.

**Properties,** on 20 populations from `numpy.random.default_rng(20261224)`: 30 people, 2010–2030, entries, exits, amounts not in whole cents.

- Stopped after a drawn year, saved, loaded and continued, a run gives the same text. Right after loading, each amount's `float.hex()` is unchanged.
- The order of rows and events changes nothing; a later year changes no earlier row.

**Independent comparisons.**

- For each drawn year, `reconcile_period` (`engine/accounting.py`) gets the people without the exits as `closing`, last year's as `opening`, and the events' `as_accounting_event()`. The rows are `closing` plus the returned `departed_person_ids`.
- For a fixed roster aged 15 or more in 2014, `labor` agrees with `ForwardEarningsHistory` (`forward_earnings_history.py`) for 2014–2022: the same `float.hex()`, or none in both. It wants keys of a `PersonIdentityMap` as `person_id`, a `bool` domain, and odd years repeating the year before.

**Five faults,** each caught by a named test: an unknown amount filled with 0 (case 3); Dan's covered pay as 18,000 (1); the earnings test copied from covered pay (1); no row in the year of a death (2); amounts saved in whole cents (first property).

## 5. What it must not touch

No existing file has to change: everything under `src/populace_dynamics` is sealed. Don't edit `scripts/first_estimates_birth_evidence.py` or `tests/tier_counts.json`: the owner adds both lines before merging. Until then two checks on GitHub fail for that alone.

## 6. What stays open

- This says nothing about real people.
- Section 8.1 of `docs/design/income_and_resources.md` labels covered pay "labor-income proxy" until coverage is classified. This record gives a range; the owner decides.
- Two related modules are being built; import neither. `earnings_record.py` works out these amounts in cents: take covered pay before the yearly maximum. `track_b/insured_career.py` can take `covered_least` as wages, 0 as self-employment income and the rest as `unresolved_pay`.
- The projection from 2024 has no `earnings_domain` and keeps pay constant: its caller builds `filled` rows.
- A hidden business loss would lift covered pay above drawn pay.

**How to work.** Branch from `master`. Python 3.14, NumPy, pandas, pytest; no new dependency. Run your new tests and the test files of the modules that you call, not the whole suite. Format with Black at 79 characters and Ruff. Use invented data only: no survey file, no download, no result of the project's own comparisons, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md` or `paper/`. If the law, a table or this brief leaves two readings, take none: raise a named refusal, and list the question in the pull request. Open a draft pull request with a plain title of at most ten words, and a description of at most 250 words: what it does, what it refuses, how it was tested with the numbers, what stays open, and which AI model wrote it. It needs an independent review before it merges, so leave it a draft and stop when its tests pass.

## Added on 24 December, after all pieces were read together

This replaces what the sections above say about the same thing. Each rule gets a test of its own, written first.

`labor_rows` takes the wage index of the run's baseline and the law's own path, and calls `on_baseline` of `wage_path.py` once, before covered pay is taken; `labor_note` keeps the factor. Without them a projected year is refused: `wage_path_missing`. In an odd year `drawn_year` is the year before. States come from `pay_state.py`: a child under 15 has a true zero, `outside_earnings_law` is for people of 15 and over, and `counts()` is by age too. The record never turns an unknown year into 0, and neither may its reader.
