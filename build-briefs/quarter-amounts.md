# Quarter-of-coverage amounts after 2027, from a named wage path

**1. What it's for**

The insured-status rule, `src/populace_dynamics/track_b/insured_status.py`, knows what a quarter of coverage costs only through 2027, and refuses later pay with `qc_amount_year_unsupported`. After this pull request the model has an amount for every later year that a named wage path reaches. It can also turn a later year's covered pay into zero to four quarters, which that rule already accepts as `CoverageYear(qc_count=...)`.

**2. What to build**

One new module, `src/populace_dynamics/track_b/quarter_amounts.py`: frozen dataclasses with copied, read-only mappings, and exact `Fraction` arithmetic.

- `WagePath(name, wages, sources)`: the national average wage index in dollars by wage year, and each year's source as text. A wage may be an int, float, decimal string, `Decimal` or `Fraction`. Read a float as `Fraction(repr(float(value)))`, never as `Fraction(value)`.
- `wage_path_from_baseline(baseline, last_wage_year) -> WagePath` reads `baseline.name`, `baseline.awi(1976, last_wage_year)` and `baseline.value_sources(year)["awi"]`, as `baselines/base.py` defines them. The baseline's own errors pass through. Don't import that package: `tests/baselines/test_isolation.py` forbids it in `src`.
- `project_quarter_amounts(path, last_year) -> QuarterAmounts`, for `last_year` from 2028 on.
- `QuarterAmounts`: `path`; `amounts` (year to whole dollars, `int`, from 1978 to `last_year`); `later_amounts` (from 2028 on, for a separate piece on careers); `basis` (year to "published" through 2027, then the source of the wage of `y-2`, even when last year's amount is kept); and `gaps`.
- `quarters_credited(amounts: QuarterAmounts, year, covered_pay) -> int`, a built-in `int`: `CoverageYear` refuses NumPy's.

**The amount.** 42 U.S.C. 413(d)(2) sets each year's amount in the year before. It's "the larger of" the amount then in effect, and $250 times the wage index "for the calendar year before the year in which the determination under this paragraph is made" over the index for 1976. That product is rounded "to the next higher multiple of $10 where such amount is a multiple of $5 but not of $10", and otherwise to the nearest. So:

`amount(y) = max(amount(y-1), rounded(250*wage(y-2)/9226.48))`

`qc_amount_from_nawi(nawi: Fraction, prior_amount: int) -> int` in `insured_status.py` does this, with 9,226.48 built in. Call it; don't copy it.

**Published years stay published.** 1978 to 2027 come from `QC_AMOUNTS` in `track_b/_insured_status_qc.py`, and 2028 builds on its $1,970 for 2027. First check the path: for each `y` from 1979 to 2026, `wage(y-2)` and last year's published amount have to give the published one. The amount for 2027 rests on the wage of 2025, which the 2026 baselines only estimate. A difference there goes into `gaps` as `(2027, published, from the path)` and stops nothing.

**The quarters.** 413(a)(2)(A)(ii) credits one for "each portion of the total" of wages and self-employment income that equals the amount, and (B)(vii) allows "no more than four" a year. `covered_pay` is that total in dollars, read like a wage, unrounded.

**3. What it refuses**

`QuarterAmountUnavailable(LookupError)` has `reason: str` and `years: tuple[int, ...]`, all years concerned, in order. The first three are checked in this order:

- `wage_year_missing`: a year from 1976 to `last_year-2` isn't in the path.
- `base_wage_differs`: the path's 1976 isn't 9,226.48.
- `wage_path_misses_published_amounts`: the check for 1979 to 2026 fails.
- `amount_year_missing`: quarters are asked for a year outside the table.
- `covered_pay_unknown`: the pay is `None` or NaN. It never counts as zero.

`ValueError`: an empty name, a wage that isn't positive and finite, sources for other years than the wages, negative or infinite pay, a `last_year` before 2028. `TypeError`: a Boolean or any other type. The module sees no people, so its caller counts the refusals.

**4. Tests, before the code: `tests/test_track_b_quarter_amounts.py`**

"Trustees" is `wage_path_from_baseline(get_baseline("tr2026_intermediate"), 2100)`; a test may import `populace_dynamics.baselines`. "Invented" has the Trustees' wages through 2025 as decimal strings, then the table's as floats.

|Path|Wage years|Wages|Unrounded|Result|
|-|-|-|-|-|
|Trustees|2026 to 2028|75,246.70; 78,286.92; 81,537.43|2,038.88; 2,121.26; 2,209.33|2028 to 2030: 2,040; 2,120; 2,210|
|Trustees|2025|72,025.07|1,951.59|`gaps` is ((2027, 1970, 1950),)|
|Trustees, with SSA's 2025 wage|2025|72,800.33|1,972.59|`gaps` is empty|
|Invented|2026 to 2029|70,000; 74,000; 70,000; 103,890.1648|1,896.71; 2,005.10; 1,896.71; 2,815 exactly|2028 to 2031: 1,970; 2,010; 2,010; 2,820|

- **Basis, Trustees:** 2027 `published`, 2028 `tr2026_vi_g1_projected`.
- **Quarters in 2028, Trustees:** pay of 2,039.99 gives 0; 2,040 gives 1; 8,159.99 gives 3; 8,160 and 100,000 give 4.
- **Refusals,** a test for each name in part 3: a 2023 wage of 70,000 gives 1,900 for 2025, not the published 1,810, so `years` is (2025,). Without a wage for 2027, `last_year` 2028 works and 2029 is refused.
- **Through the rule:** `Person(date(2004, 3, 10), prior_disability_periods_provenance=OBSERVED, sspa211_applies=False, sspa211_provenance=OBSERVED)` has `CoverageYear(OBSERVED, wages=Fraction(0))` from 2004 to 2027, then $6,120 a year, entered as `qc_count`: 3 for 2028 and 2 for 2029. (`OBSERVED` is `EarningsProvenance.OBSERVED`.) Six are needed, so `insured_status(person, years, date(2029, 12, 1), test=InsuredTest.FULLY).fully.insured` is false.

**Properties,** on 200 paths from `numpy.random.default_rng(20261224)`: Trustees' wages through 2024, 72,800.33 for 2025, then 40 years of normal growth (mean 0.03, deviation 0.05), to the cent.

- Every amount is a multiple of $10 and never below the year before.
- A higher wage in one year from 2026 on lowers no amount, and changes none before the second year after it. In 2025 it changes only `gaps`.

**Independent comparison:** `statutory_qc_amounts(nawi, last_year)` in `min_benefit_track_m/coverage.py` is separate code. On those paths it has to give the same amounts for 1978 to 2067.

**Five faults,** planted one at a time, each caught by a named test:

1. The wage of `y-1` (Trustees' 2028 becomes 2,120, or the path is refused).
2. A start from the path's own 2027 (invented 2028 becomes 1,950).
3. A floor of 1,970 for ever (invented 2030 becomes 1,970).
4. `Fraction(value)` on a float (Trustees is refused with `base_wage_differs`; invented 2031 becomes 2,810).
5. A missing wage filled with the last known one (2029 isn't refused).

Of the existing tests, run `tests/test_track_b_insured_status.py`, `tests/test_track_b_insured_status_qc.py`, `tests/min_benefit_track_m/test_coverage.py` and `tests/baselines/test_isolation.py`.

**5. What it must not touch**

No existing file has to change. Every file under `src/populace_dynamics` is sealed unless `POST_REVIEW_SOURCE_EXCLUSIONS` in `scripts/first_estimates_birth_evidence.py` lists it. Don't edit that script or `tests/tier_counts.json`: the owner adds the new module and test file there before merging, and until then two checks on GitHub fail for that reason alone.

**6. What stays open**

- **Which path a projection uses.** There's no default. The Trustees' path estimates 2025's wage at 72,025.07; SSA's is 72,800.33 (`tests/test_track_b_insured_status_qc.py`).
- **The other baselines.** The repository's default, `tr2008_intermediate`, has 2008's estimates from 2007 on, so the check should refuse it. Project all three registered baselines to 2030, and report each refusal or `gaps` in the pull request. If one is refused, the owner decides what replaces it.
- **What this doesn't claim.** The repository holds no published amount after 2027, so no test shows that the path is right. The check misses a wrong wage that moves no amount. The comparison tests the code, not the reading of the law.

**How to work.** Branch from `master`. Python 3.14, NumPy, pandas, pytest; no new dependency. Run your new tests and the test files of the modules that you call, not the whole suite. Format with Black at 79 characters and Ruff. Use invented data only: no survey file, no download, no result of the project's own comparisons, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md` or `paper/`. If the law, a table or this brief leaves two readings, take none: raise a named refusal, and list the question in the pull request. Open a draft pull request with a plain title of at most ten words, and a description of at most 250 words: what it does, what it refuses, how it was tested with the numbers, what stays open, and which AI model wrote it. It needs an independent review before it merges, so leave it a draft and stop when its tests pass.
