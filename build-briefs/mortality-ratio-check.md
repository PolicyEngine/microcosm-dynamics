# The two-ratio mortality method against realized death probabilities, 2009 to 2023

**1. What it's for**

The projections on 2008 information take their deaths from `src/populace_dynamics/cola_track_a/mortality.py`: Social Security's 2004 life table, times one ratio under 65 and one from 65 on (`docs/design/mortality_groups_financing.md`, section 2.1). No code compares that with the deaths that followed. After this pull request a report shows the gap by year, sex, age and cause.

**2. What to build**

`src/populace_dynamics/two_ratio_mortality_check.py`, and a thin `scripts/report_two_ratio_mortality_check.py`. Both sides are public tables in the repository; the last paragraph's "invented data only" doesn't bar them:

- **Method:** `load_tr2008_mortality(years)` in `cola_track_a/mortality.py` returns a `Tr2008YearAwareMortality`. `probabilities_for_year(frame, year)` needs `age` and `sex` ("female", "male"). `qx_by_sex` holds the 2004 table (121 ages; 120 repeats 119), `ratio_by_year` the pair (under 65, 65 and over).
- **Realized:** in `src/populace_dynamics/data/tr2026.py`, `death_probability(year, sex)` gives the 2026 Trustees Report's probabilities for ages 0 to 119, and `asadr(year, group)` Table V.A1's death rate for "under_65" and "65_and_over". `value_provenance(series, year, sex=…)` or `(…, group=…)` names the source.

Functions:

- `RealizedMortality` (frozen): `base_year`, `base_q[sex]`, `q[year, sex]`, `ratio[year]` (the same pair, each rate over its `base_year` rate), and `sources`, keyed `"2010 male"` or `"2010 under_65"`: text with the provenance's `source`, `source_file` and `source_sha256`.
- `realized_from_trustees_2026(years=range(2009, 2024), *, base_year=2004) -> RealizedMortality`.
- `compare(method, realized, years) -> TwoRatioCheck` (frozen). p comes from `probabilities_for_year`.
- `band_table(check, periods=((2009, 2019), (2020, 2023)))`, `life_expectancy_table(check)` and `cohort_table(check, start_ages=(50, 55, 60, 65, 70, 75, 80, 85), periods=((2009, 2019), (2009, 2023)))`.

**The split.** b is the method's 2004 probability, r its ratio and p its result; n is the 2026 report's probability for 2004, R the realized ratio and q the realized probability.

|Column|Natural logarithm|Says|
|-|-|-|
|`gap`|ln(p / q)|the total|
|`base_table`|ln(b / n)|2004 was revised|
|`group_rate`|ln(r / R)|the group's rate moved otherwise than expected|
|`age_pattern`|ln(n × R / q)|one ratio doesn't fit every age and sex|
|`cap`|ln(min(1, b × r) / (b × r))|the method stops at one|

The parts add up to `gap`, but n and R cancel in that sum, so it hides an error in either. The reports standardize rates to the populations of 2000 and 2010: never compare levels.

**The tables** are DataFrames, sorted by key:

|Table|Key|Values|
|-|-|-|
|`check.cells`|`year`, `sex`, `age` (0–119)|`b`, `r`, `p`, `n`, `R`, `q` and the split|
|bands|`first_year`, `last_year`, `sex`, `first_age`, `last_age`|`method`, `realized` (deaths), `percent`|
|life expectancy, `life_expectancy(q, 65)`|`year`, `sex`|`method`, `realized`, `difference`|
|cohorts|`first_year`, `last_year`, `sex`, `start_age`|`method`, `realized`, `difference`|

`percent` is 100 × (method / realized - 1), `difference` method less realized (years, or a share).

- **Bands:** 0–24, 25–44, 45–64, 65–74, 75–84, 85–99, 100–119. Deaths are the sum of `lx` × probability over ages and years, both sides with that year's realized `lx` (of 100,000 births), from `period_life_table(q, f0=0.0)` (both functions: `data/life_table.py`).
- **Cohorts:** the share of people aged a at the first year's start who outlive the last; in year k, from 0, their age is a + k.

The script takes `--out FILE`, refuses an existing file, and writes JSON with sorted keys: the four tables as records, `sources`, `FILE_SHA256` of `data/tr2026.py` and `data/tr2008.py`, and "Report only: no threshold, no pass or fail".

**3. What it refuses**

`TwoRatioCheckRefused(ValueError)` carries `reason`, `year`, `sex` and `age` (or `None`):

- `year_not_realized`: a probability's source isn't `tr2026_death_probs_historical` (2024 and later).
- `year_missing`: either side, or a period, lacks a year, or the realized side a sex.
- `base_year_differs`.
- `ages_incomplete`: a realized table hasn't 120 ages.
- `value_unusable`: a probability is missing, zero, negative or above one, or a realized ratio isn't positive and finite. None is dropped.
- `parts_do_not_add_up`: by more than 1e-9 (the method has changed; test with a subclass).
- `cohort_not_covered`: a cohort passes age 119.

**4. Tests, before the code: `tests/test_two_ratio_mortality_check.py`**

Invented methods are `Tr2008YearAwareMortality(qx_by_sex=…, ratio_by_year=…, alternative="INVENTED", base_year=2004)`, with 121 ages. The first two rows are one pair of tables:

|Cell|b|r|n|R|q|gap|base|group|pattern|cap|
|-|-|-|-|-|-|-|-|-|-|-|
|Age 64|0.022|0.95|0.02|0.85|0.0144|0.3725|0.0953|0.1112|0.1660|0|
|Age 65|0.022|0.9|0.02|0.8|0.0144|0.3185|0.0953|0.1178|0.1054|0|
|Capped|0.8|1.5|0.8|1.5|1|0|0|0|0.1823|-0.1823|
|Committed: men, 65, 2010|0.017976|1.0127|0.017954|0.9084|0.016123|0.1214|0.0012|0.1086|0.0115|0|

The last row holds within 0.0001. The realized `ratio[2010]` is (248.5 / 270.2, 4641.9 / 5109.7).

- **Band:** realized 0.5 at every age; the method 1 at 65, else 0.5, ratios 1. Band 65–74 is 50.05 percent too high, the others 0.
- **Cohort:** start age 64, the method 0.02 with ratios (0.5, 0.8) in 2010 and (0.5, 0.6) in 2011, realized 0.02. 0.99 × 0.988 = 0.97812 against 0.9604.
- **Life expectancy:** 0.5 everywhere, ratio 0.8 from 65 on: 2.0 years against 1.5.
- **Refusals:** one test each. The script writes the same bytes twice.

**Properties,** within 1e-12, on 200 invented pairs with two years each, from `numpy.random.default_rng(20261224)`:

- Multiplying one year's r from 65 on by c adds ln c to `gap` and `group_rate` in those cells, unless capped before or after, and changes no other cell.
- Multiplying n by c below one moves ln c from `base_table` to `age_pattern`. Multiplying one year's R from 65 on moves it from `group_rate` to `age_pattern`, there only. `gap` stays.
- With the method itself as realized, every `gap`, `percent` and `difference` is 0.

**Independent comparison:** the actuaries' life tables for 2009 to 2023, `data/external/tr2026/sources/PerLifeTables_F_Hist_TR2026.csv.gz` and `…_M_…` (header on line 5). In each one-year period, a band's realized deaths are within 4 of the sum of d(x). Realized cohort shares are within 0.0001 of the product of each year's l(x+1) / l(x).

**Five faults,** each caught by a named test:

1. The 2026 report's rates divided by the 2008 report's rate for 2004, 4,940.6, not 5,109.7 (last row: `group_rate` 0.0750).
2. Table V.A1's total rate used for both groups (`ratio[2010]` is 0.9114 twice).
3. A band's plain average over ages (10 percent, not 50.05).
4. A cohort that doesn't age (0.9801), or stays in 2010's table (0.97416).
5. 2024's projected probabilities taken as realized.

**5. What it must not touch**

No existing file has to change, and those under `src/populace_dynamics` are sealed. Don't edit `POST_REVIEW_SOURCE_EXCLUSIONS` in `scripts/first_estimates_birth_evidence.py` or `tests/tier_counts.json`: the owner adds both lines before merging, and until then two checks on GitHub fail for that reason alone. Don't import `populace_dynamics.baselines`: `tests/baselines/test_isolation.py` forbids it.

**6. What stays open**

- **The report.** Run the script once, writing outside the repository. Beyond the committed test row, commit no result and put none in the description: the owner decides where it goes.
- **The realized side.** 2023's group rate from 65 on is preliminary, and that year both sexes share one probability from age 109 on.
- **What this doesn't claim.** Bands weigh by a life table, not the real population. The report chooses no method and leaves out disabled workers. It ignores that a projection applies exact-age probabilities to people half a year older on average. `group_rate` also holds the change of standard population.

**How to work.** Branch from `master`. Python 3.14, NumPy, pandas, pytest; no new dependency. Run your new tests and the test files of the modules that you call, not the whole suite. Format with Black at 79 characters and Ruff. Use invented data only: no survey file, no download, no result of the project's own comparisons, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md` or `paper/`. If the law, a table or this brief leaves two readings, take none: raise a named refusal, and list the question in the pull request. Open a draft pull request with a plain title of at most ten words, and a description of at most 250 words: what it does, what it refuses, how it was tested with the numbers, what stays open, and which AI model wrote it. It needs an independent review before it merges, so leave it a draft and stop when its tests pass.
