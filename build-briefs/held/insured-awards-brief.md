# Disability awards for insured people only

## 1. What it's for

Today the model can award a disabled worker's benefit to anybody from 18 to full retirement age (FRA), insured or not. After this pull request a run can ask the insured-status rule first and award to the insured only. People whom the rule can't settle get no award and a separate count.

## 2. What to build

One new module, `src/populace_dynamics/insured_awards.py`. It calls `apply_di_entitlement` and `fra_attainment_year` of `engine/di_entitlement.py`, `DIEntitlementRates` of `engine/di_entitlement_rates.py`, and `evaluate_insured_status` and `insured_status` of `track_b/insured_status.py`.

**Rates.** Cells map `(sex, first_age, last_age)` to a number: `female` or `male`, and ages at the year's start, both included.

- `Unit`: PER_PERSON, PERCENT, PER_1000, PER_100000. `Kind`: CHANCE or YEARLY_RATE (awards per person-year at risk). `Base`: NOT_ON_ROLLS (everybody without the benefit) or INSURED_NOT_ON_ROLLS.
- `AwardTable(cells, unit, kind, base, source)` and `InsuredShares(cells, unit, source)`, without defaults. A share: the insured among people not on the rolls.
- `todays_table(rates)`: `rates.incidence` at 18 to 69, as PER_PERSON, CHANCE, NOT_ON_ROLLS.
- `rates_per_insured(rates, awards, shares=None) -> DIEntitlementRates`. Divide by the unit and, with base NOT_ON_ROLLS, by the share. Then turn a yearly rate *m* into the chance 1 − e^(−m). Return `dataclasses.replace(rates, …)` with this `incidence` (0 outside `spec.min_award_age` to 69), `incidence_basis="per_insured"` in the spec, and, in `diagnostics["incidence"]`, both tables' other fields as text.

**Status.**

- `AwardRecord(person, years, months)`: a `Person`, its `CoverageYear` rows by year, and the months (first days) in which the person must be insured.
- `insured_for_disability(person_id, record, year) -> Answer(status, reason, month, decided_despite_unknowns)`, for an award in `year`. Fix the months before the first question. Ask in each: `evaluate_insured_status(str(person_id), Fraction(1), compute)`, where `compute` calls `insured_status(person, rows, month, test=InsuredTest.DISABILITY)` with the rows up to that month's year. A refused month gives UNSETTLED, with the first such month and its `unsupported.reason.value`. Otherwise a "no" gives NOT_INSURED with its first month; otherwise it's INSURED. Both have the reason `""`. No record: UNSETTLED, `no_record`. Never carry an answer to another month or year. The last field is true if any month's result says so.

The rule follows 42 U.S.C. 423(c)(1): fully insured, with 20 quarters of coverage in the 40 up to the month's, or the rules for people under 31 or blind.

**Step.** `apply_insured_di_entitlement(frame, context, rng, *, rates, fra_schedule, record_of, weight_column, status_log) -> DataFrame` fits `PeriodModules.disability`. `record_of(person_id, year)` gives an `AwardRecord` or `None`; `weight_column` is a name, or `None` for equal weights.

1. Call `apply_di_entitlement` on the whole frame with `incidence` all zero, for recoveries, conversions and checks.
2. At risk is whoever then has event `none`, no `di_conversion_year`, a start age (`year - 1 - birth_year`) from `min_award_age` on, and an FRA year after `year` (by `birth_month`, else `assumed_birth_month`).
3. Ask for everybody at risk, whatever their draw: the counts need it. Nobody on the rolls is asked: a benefit ends with death, FRA or disability (423(a)(1)).
4. Call `apply_di_entitlement` with `rates` on the original rows of the insured alone, and write their `DI_STATE_COLUMNS` into the first result.
5. Rows, order, index and columns stay as today's. `status_log[year]` becomes a DataFrame with a row for each person at risk: `person_id`, `sex`, `start_age`, `weight`, the answer's four fields, `chance` (by `rates`, whatever the status) and `awarded`.

`award_counts(status_log) -> DataFrame` gives, by year, status and reason, `people`, `weight`, `expected_awards` (weight times chance), `awards` and `awards_weighted`, with zeros for a status nobody has.

## 3. What it refuses

`InsuredAwardError(ValueError)` with a `code`:

- `CELL_MISSING`, `CELL_OVERLAP`: for either sex, from `min_award_age` to 69
- `BAD_NUMBER`: negative, not finite or Boolean, weights too
- `RATE_ABOVE_ONE`: a yearly rate above 1 per person in the table (a wrong unit); `CHANCE_ABOVE_ONE`: a chance, even after the division
- `SHARE_OUT_OF_RANGE`: above 1, or 0 where awards aren't 0
- `SHARES_MISSING`, `SHARES_NOT_WANTED`: by the base
- `RATES_PER_INSURED` in `todays_table`, `RATES_PER_PERSON` in the step: rates on the wrong base
- `NO_PERSON_STREAMS`: no `context.rng_registry`, so draws would go by row
- `BAD_RECORD`: no month, a repeated one, one after December of `year`, a `death_date` or a `disability_onset`. In the step also another birth year than the frame's, or prior disability periods declared as none beside a `di_recovery_year`. Their uncredited quarters leave the 40 (423(c)(1)), so without the period a yes can turn into a no. UNKNOWN passes.

The rule's input errors stop the run too; its named refusals are counted.

## 4. Tests, before the code

`tests/test_insured_awards.py`. Build people with `prior_disability_periods_provenance=OBSERVED`, `sspa211_applies=False` and `sspa211_provenance=OBSERVED`. Pay is a year's covered wages in that year's dollars. The rule wants every year from birth to the month's: zero where a case names none, before 1978 as four zeros in `quarterly_wages`. Of the rule's tests, run only `test_track_b_insured_status.py` and `test_track_b_insured_status_qc.py`.

1. **Rates.** 8 per 1,000 for men and 4 for women at 80 percent give 0.01 and 0.005. At 50 percent, a yearly rate of 500 per 1,000 gives 0.632121 (converting first: 0.786939), and a chance of 900 is refused. So is a yearly rate of 8 PER_PERSON.
2. **Status,** for awards in 2022. Born 2 February 1985, month December 2021. $10,000 a year in 2017–2021 gives 20 quarters: insured. $5,000 in 2019: 19, not insured, though fully insured. 2019 unknown: `unknown_earnings_years_decide_status`. $5,000 in 2019, 2022 unknown, December and January needed: UNSETTLED, though December alone is a no. Born 2 February 1975, $10,000 a year in 2000–2014, a prior period from 1 January 2015 to 31 December 2020: 36 quarters, insured. Period UNKNOWN: unsettled. Declared as none: 12, a no, and in the step, with `di_recovery_year` 2020, `BAD_RECORD`.
3. **Step,** 2022, `ProjectionRNGRegistry(0, 25)`, period 1, people 1 to 16 with ordinals 0 to 15, born 1985 unless named, FRA 67. Today's chance is 0.24, recovery 0.01 at every age, and the share 80 percent: 0.3. Persons 1 to 12 have case 2's insured record, but 4 the one with 19 quarters and 11 the unknown year; the rest have none. Persons 2, 4, 11 and 12 draw 0.0470, 0.2351, 0.2843 and 0.2821, the others at risk above 0.3. Awards go to 2 and 4 today, to 2 and 12 now. `award_counts`: 10 insured, 1 not, 2 unsettled (0.6 expected awards). Not asked: 13 (on the rolls, draws 0.0141, continues), 14 (on the rolls, born 1955, converts), 15 (born 2005).

**Properties,** on frames drawn with a fixed seed, with recovered, converting and newborn people:

- With `qc_count=4` for everybody each year from 1978, prior periods UNKNOWN, and `todays_table` with all shares 1, three years equal `apply_di_entitlement`'s in every cell.
- Changing one record changes no other row. The log holds exactly those awarded at chance 1, `award_counts` adds up to it, and its awards are those of `di_stock_flow`.

**Independent comparison.** 200 careers, born 1960–1988 (not on 1 January), asked for December 2021: $0 or $10,000 a year from 18 to 2011, up to $6,000 in 2012–2021, one year in 25 unknown, at least ten people of each status. The test counts quarters itself: one for each full amount of pay, at most four a year, 0 to 4 if unknown. Amounts from 2012: $1,130, 1,160, 1,200, 1,220, 1,260, 1,300, 1,320, 1,360, 1,410, 1,470; before that, $10,000 gives four. Insured takes 20 in 2012–2021 and, in all, one for each year from reaching 22 to 2020, at least 6. Compare statuses, and awards by draws straight from `tagged_child_generator`.

**Faults,** and the case that catches each: FULLY asked for DISABILITY (2); a refusal read as "no" (3); converting before dividing (1); asking the first month only (2); ending 13's benefit for want of a record (3).

## 5. What it must not touch

No existing file changes. The owner, not you, adds the module to `POST_REVIEW_SOURCE_EXCLUSIONS` in `scripts/first_estimates_birth_evidence.py` and the tests to `tests/tier_counts.json`; until then two checks fail for that reason alone. Other pull requests make `CoverageYear` rows from careers: don't import them.

## 6. What stays open

- **Which months.** A waiting period begins only once the person is insured (423(c)(2)(B)), but the model draws a year, not a month, before that year's pay. The owner chooses.
- **Numbers.** The repository has no award rates per insured worker or insured shares; this claims none.
- **Later pay.** The rule's amounts end in 2027. Later pay is unsettled (`qc_amount_year_unsupported`) unless the caller gives `qc_count` from the run's own wage path.
- **Time.** A question took 0.03 to 0.1 seconds on a laptop: 8 to 28 hours a million.

**How to work.** Branch from `master`. Python 3.14, NumPy, pandas, pytest; no new dependency. Run your new tests and the test files of the modules that you call, not the whole suite. Format with Black at 79 characters and Ruff. Use invented data only: no survey file, no download, no result of the project's own comparisons, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md` or `paper/`. If the law, a table or this brief leaves two readings, take none: raise a named refusal, and list the question in the pull request. Open a draft pull request with a plain title of at most ten words, and a description of at most 250 words: what it does, what it refuses, how it was tested with the numbers, what stays open, and which AI model wrote it. It needs an independent review before it merges, so leave it a draft and stop when its tests pass.

## Added on 24 December, after all pieces were read together

This replaces what the sections above say about the same thing. Each rule gets a test of its own, written first.

First set aside everybody whom `outside_process(frame, "disability")` names: status `OUTSIDE_MODEL`, not asked, no award, whatever their record says. Rates aren't raised for it. `award_counts` gives people and weight by `start_age` too. The step takes an `outside_log` and passes it to the first call, the one on the whole frame. Its comparison with `di_stock_flow` passes `death_log` by name.
