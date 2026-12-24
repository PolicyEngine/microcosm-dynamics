# A score for the model's forecast of award shares

## 1. What it's for

The model draws claim ages from Social Security's shares of retired-worker awards by age, and uses the last table row it was given for every later year. Nothing says how far that misses. After this pull request, that rule can be scored against the rows for 2023 to 2025, beside a straight-line trend, without a pass or a fail.

## 2. What to build

`src/populace_dynamics/award_share_score.py`; module paths below are in that folder.

**The table.** Supplement Table 6.B5.1 gives percentages by age and entitlement year, with 67 to 69 as one number. The repository holds the 2023 edition (1998 to 2022, read by `claiming.load_claim_age_reference()`) and the 2026 edition (to 2025, `data/external/ssa_claim_ages_2026supplement.json`). Read rows with `ClaimAgeReference.row(sex, year)` only: **`claiming.claim_age_distribution` and `claim_age_pmf` answer every year after 2022 with 2022.** Turn each printed number into an exact `Fraction(str(value))`.

- **`CLAIM_GROUPS`:** `age62`, `age63`, `age64`, `age65`, `age66`, `age67_69`, `age70plus`.
- **`published_shares(reference, sex, year)`:** each group's share, 0 to 1. Add up its columns in `raw` that aren't `None` (`…_before_fra`, `…_at_fra` and `…_after_fra` for 65 and 66), and divide by the sum of the seven groups. Disability conversions stay out, as in `claim_age_pmf`: that benefit "automatically converts" at full retirement age (footnote b).
- **`ClaimForecast`:** `rule` (`LAST_ROW` or `LINEAR_TREND`), `last_year_used`, `shares` by (sex, year) and group, and `refused`, a reason by (sex, year).
- **`schedule_forecast(schedule, *, years) -> ClaimForecast`:** the model's rule, from `distribution(sex, year)` of the `ClaimingSchedule` in `engine/steps.py`, which takes the nearest year. Add up ages 67 to 69. `last_year_used` is the latest year in `schedule.pmf`.
- **`trend_forecast(reference, *, fit_years, years) -> ClaimForecast`:** for each sex and group, an exact least-squares line through the fit years' `published_shares`. `last_year_used` is the latest.
- **`score_forecast(forecast, outcome, *, years=(2023, 2024, 2025)) -> ShareScore`:** one row for each sex (`male`, then `female`) and year, with its state and:
  - each group's forecast, published share and `difference`, forecast minus published;
  - `misplaced`, half the sum of the absolute differences;
  - `mean_age_gap`, the difference in mean age in years, with 67 to 69 as 68 and 70 or older as 70.

  The score adds counts by state, `mean_misplaced` over the scored rows (`None` without any), the outcome's `supplement_year`, `rule`, `last_year_used` and `labels`.
- **`published_outcome(path=OUTCOME_PATH) -> ClaimAgeReference`:** the 2026 edition, if the file's SHA-256 is `1721f82ae6bc865a1e19f22a9578963032e7b30da9ba3f6f53448ab49fd17210`. Don't import that hash from `baselines/`: `tests/baselines/test_isolation.py` forbids it.

`labels` is always `REPORT_ONLY`, `NOT_HELD_OUT` (the repository already held these rows) and `NO_RISK_DENOMINATOR` (the shares count only people who claimed); see `docs/design/track_b_b0_2_landscape.md`, sections 2 and 7.

## 3. What it refuses

A row with numbers is `SCORED`. The others stay, without numbers, and are counted under the first state that applies:

1. `YEAR_NOT_PUBLISHED`: the outcome lacks the year.
2. The forecast's own reason: `TREND_OUTSIDE_RANGE`, a trend share below 0 or above 1 in any group. Never clip it.
3. `NO_FORECAST`: neither shares nor a reason.

`AwardShareScoreError(ValueError)` stops the call, with a `reason`:

- `FORECAST_SAW_THE_YEAR`: `last_year_used` isn't before the first year to score.
- `SHARE_MISSING`: a group or the conversions have no printed column. `categories` holds 0.0 there.
- `BAD_TABLE_ROW`: a negative or nonfinite number, a group that differs from `categories`, only conversions, or a total, conversions included, more than 0.5 away from 100.
- `BAD_SCHEDULE`: ages other than 62 to 70, a missing sex, sexes with different last years, or a row that `distribution` rejects.
- `BAD_YEARS`: none, repeated, fewer than three fit years, or a year that the table lacks in `published_shares`.
- `FILE_CHANGED`: another hash.

## 4. Tests, before the code

`tests/test_award_share_score.py`. Write invented tables to `tmp_path` in the committed files' format, each row with `raw`, `categories`, `fra_at`, `number_thousands` and `average_age`. The loader caches by path, so give each its own name. In percent, with `age65_at_fra` and `age65_after_fra` null:

| Row | 62 | 63 | 64 | 65 before | 66 before, at, after | conversions | 67–69 | 70+ |
|---|---|---|---|---|---|---|---|---|
| A | 30 | 5 | 5 | 10 | 2, 14, 4 | 20 | 6 | 4 |
| B | 27 | 5 | 6 | 12 | 3, 13, 4 | 10 | 9 | 11 |

The old edition has A for 2022, the new one A for 2022 and, in 2023 and 2024, B for men and A for women. The schedule holds `claim_age_pmf(sex, 2022, reference=old)`; its results hold within 1e-12, those of fractions exactly.

1. **Men, 2023.** Forecast 3/8, 1/16, 1/16, 1/8, 1/4, 3/40, 1/20; published 3/10, 1/18, 1/15, 2/15, 2/9, 1/10, 11/90. `misplaced` 79/720, `mean_age_gap` -463/720.
2. **2023 to 2025.** Four rows scored, two `YEAR_NOT_PUBLISHED`; women's differences 0. `mean_misplaced` 79/1440.
3. **Trend.** At 62, conversions and 70+, both sexes have (40, 20, 40) in 2020, (36, 10, 54) in 2021 and (36, 0, 64) in 2022, and a printed 0 elsewhere. The share at 62 is 7/25 in 2023, 7/50 in 2025 and 0 in 2027; 2028 is `TREND_OUTSIDE_RANGE`.
4. **States.** A hand-made forecast for 2023 refuses men with `TREND_OUTSIDE_RANGE` and lacks women: one row of that, one `NO_FORECAST`.

One test for each error, in that order: a schedule with a row for 2023; A with 67–69 null and 70+ at 10; A with 31 at age 62; a schedule with ages 62 and 70 only; two fit years; an invented file given to `published_outcome`.

Drawn, 200 pairs of tables in tenths that add up to 100, fixed seed:

- A forecast equal to the published shares scores exactly 0; another table's shares give differences that add up to exactly 0.
- With two different 2022 rows in the schedule, the differences are apart by those rows' gap in shares, every year.

Independent: `misplaced` equals the same sum in NumPy from `claim_pmf_from_reference` (`baselines/claim_tables.py`; a test may import it) within 1e-12. The trend equals `_predict_trend` in `scripts/build_claiming_reference.py` (`np.polyfit`) on `published_shares` as floats, within 1e-9.

Faults that a named test must catch: reading the outcome through `claim_age_pmf` (case 1's `misplaced` is then 0); leaving conversions in the sum of `published_shares` (then 1/8); subtracting the other way round; counting an unpublished year as 0 (case 2's mean is then 79/2160); fitting the trend on printed percentages, as that script does (case 3).

One test opens the committed 2026 file and checks only its edition and last year, no shares.

Also run, in `tests/`, `test_claiming.py -k "not heldout"`, `test_ssa_claim_ages_2026.py`, `test_m6_engine_steps.py`, `baselines/test_asfr_and_claim_tables.py` and `baselines/test_isolation.py`.

## 5. What it must not touch

No existing file changes; those under `src` are sealed. The owner adds the module to `POST_REVIEW_SOURCE_EXCLUSIONS` in `scripts/first_estimates_birth_evidence.py` and the tests to `tests/tier_counts.json`; until then two GitHub checks fail for that alone.

## 6. What stays open

- **It scores the rule, not today's runs.** The 2026 baselines (`baselines/common2026.py`) read rows to 2025, so their schedule gets `FORECAST_SAW_THE_YEAR`. A schedule has to end by 2022.
- **The first run on the published rows,** the schedule's last year and the trend's fit years are the owner's to decide. Don't run it.
- Part of a gap can come from the law (full retirement age rises by two months a year for people who turn 65 in 2020 to 2025) or from revisions of the 2022 row.

The pull request doesn't say whether the forecast is good, or anything about insured people who haven't claimed.

**How to work.** Branch from `master`. Python 3.14, NumPy, pandas, pytest; no new dependency. Run your new tests and the test files of the modules that you call, not the whole suite. Format with Black at 79 characters and Ruff. Use invented data only: no survey file, no download, no result of the project's own comparisons, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md` or `paper/`. If the law, a table or this brief leaves two readings, take none: raise a named refusal, and list the question in the pull request. Open a draft pull request with a plain title of at most ten words, and a description of at most 250 words: what it does, what it refuses, how it was tested with the numbers, what stays open, and which AI model wrote it. It needs an independent review before it merges, so leave it a draft and stop when its tests pass.
