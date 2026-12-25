# A record for everybody paid on an own record in December 2024

## 1. What it's for

Microcosm Dynamics is PolicyEngine's open-source dynamic microsimulation model of US retirement and disability benefits. Its new run pays people month by month with the payment rules of `src/populace_dynamics/track_b/gross_benefits.py`. These rules start from a worker's **full benefit in the first year of eligibility,** before any yearly increase, and from the months by which a claim came early or late.

The starting file of 2024 knows something else: what each person was paid. The projection from 2024 (pull request 742, branch `projection-2024-to-2027`, `from_2024/`, not on the main branch yet) has worked out a full benefit at today's level from it. This piece goes the rest of the way back, so that the payment rules give the file's amount again. Everybody is made up for now.

## 2. What to build

`src/populace_dynamics/joined/opening_records.py`. The columns of `records` and `file_amounts` are those of `joined/yearly_table.py` (branch `build/yearly-table`), months and percents those of `joined/run_calendar.py`. A month is 12 × year + month − 1.

**An amount of the file is the benefit for November 2024,** paid in December. It carries the increases up to December 2023. An increase is a percent, filed under the year of its December.

**Functions**

- `raised(amount, percents) -> Fraction`: each increase in turn, cut to the dime each time (42 U.S.C. 415(i)(2)(A)(ii)). Use `increase_by_colas`.
- `eligibility_amount(full_benefit, eligibility_year, increases) -> Fraction`: **the largest whole-dime amount whose raised amount isn't above the file's full benefit.** Exactly one fits, because a raised amount grows by at least a dime for each dime below it. `full_benefit` counts by its shortest decimal (`exact_number`).
- `average_pay_behind(amount, bend_points) -> int`: the smallest whole-dollar average pay whose `exact_pia` (`track_b/recompute.py` 462) reaches the amount. `bend_points` come from `eligibility_bend_points` (437). A disabled worker's family maximum needs it (403(a)(6)).
- `opening_records(first_table, roster, awards, *, law, increases) -> OpeningRecords` (frozen): `records`, `file_amounts`, `counts`. `first_table` is the first table of #742, `roster` the same people in the run's own table, `awards` the first month of each disability benefit.
- `most_below(record, claim_factor, year, *, law, increases) -> Fraction`: by how much the rules' whole dollars for November of `year` can lie below the file's amount, raised without rounding. It's the raised amount of one dime more, up to December 2023, times the later increases without rounding, times `claim_factor`, less what the rules pay. A later piece compares two sets of payments and needs this limit for each person.

**What a record gets**

| | Retired worker | Disabled worker | Retired, converted from disability (`di_conversion_year`) |
|---|---|---|---|
| `kind` | retirement | disability | retirement |
| `first_month` | `month_reached(birth date, claim_age_months)`, at latest November 2024 | the award month | the award month |
| `reduction_months`, `credit_months` | `months_early`, `months_late` (`claiming.py`) at `cohort_year` | 0, 0 | 0, 0 |
| `eligibility_year` | `cohort_year` + 62 | see below | see below |
| `aime` | missing | `average_pay_behind` | the same |
| `first_disability_month` | missing | the award month | the award month |

A converted worker's record is a retirement record: the payment rules say so (`WorkerRecord`, RS 00615.742.2), and it gets another family maximum. `basis` is "file". `eligibility_dimes` is the amount in whole dimes: $666.70 is 6,667.

**Eligibility after a disability** starts in the year in which the period of disability began, or with 62 if that's earlier (415(a)(3)(B)). Benefits start after five full months (423(c)(2)). So the beginning is five months before the award month: rule `BEGAN_FIVE_MONTHS_BEFORE_AWARD`. An award in March 2022 began in October 2021.

**Three more rules by name,** each a constant that `counts` lists with people and weight:

- `IN_PAYMENT_IS_FULLY_INSURED`: `insured` is "fully" for everybody here.
- `ALL_CREDITS_AT_ONCE`: the file's factor holds all credits for a late claim, so the record has them all from November 2024 on, also those of 2024 itself.
- `FIRST_MONTH_MOVED`: a claim or award month after November 2024 becomes November 2024.

**Who gets no record** keeps the file's dollars: a row in `file_amounts` with `kind` "own", `role` "worker", `dollars` (both own amounts together), no `last_month`, and a reason: `two_worker_amounts`, `retirement_before_62`, `cut_by_earnings_test` (if the column is there and true), `eligible_before_1983`, `disabled_before_july_1980`. The payment rules refuse the last two. A missing full benefit is never 0.

## 3. What it refuses

`JoinedRunError`: `OTHER_PEOPLE` (the two tables differ in ids); `CLAIM_MONTH_MISSING`, `AWARD_MISSING`, `FULL_BENEFIT_MISSING` for somebody who needs one; `NOT_62_THROUGHOUT` (a claim at 744 months by somebody born after the 2nd); `FACTOR_DISAGREES` (the file's `claim_factor` differs from the one that the months give by more than 1e-9); `INCREASE_MISSING`. The detail gives numbers of people, no ids.

## 4. Tests first: `tests/joined/test_opening_records.py`

The law is made up: full retirement ages of 416(l), `nawi` 2,800 × 1.04^(year − 1951), as in `todays_law()` of #742's `tests/from_2024/from_2024_figures.py`. Copy it into your test.

**Going back,** by hand:

| Full benefit in 2024 | Increases since eligibility | Before | Because |
|---|---|---|---|
| 800.00 | 20 percent | 666.70 | × 1.2 = 800.04, cut to 800.00. 666.60 gives 799.90 |
| 800.96 | 20 percent | 667.40 | gives 800.80; 667.50 gives 801.00, which is nearer and above |
| 1,667.00 | 2, 2 | 1,602.40 | 1,634.40, then 1,667.00. 1,602.50 ends at 1,667.10 |
| 1,667.00 | 2, 2, 2 | 1,571.00 | 1,602.40; 1,634.40; 1,667.00 |

**Average pay behind an amount,** bend points 1,000 and 6,000:

| Amount | Average pay | Amount | Average pay |
|---|---|---|---|
| 900.00 | 1,000 | 2,500.00 | 6,000 |
| 996.00 | 1,300 | 2,500.10 | 6,001 |
| 996.10 | 1,301 | 0.10 | 1 |

**Records,** 2 percent in every December:

| Who | `eligibility_year` | Before | Months early, late | First month | November 2024 |
|---|---|---|---|---|---|
| Born July 1949, claimed at 63; full 2,000, factor 0.8 | 2011 | 1,546.60 | 36, 0 | July 2012 | 1,600.00 |
| Born March 1950, claimed at 70; full 1,000, factor 1.32 | 2012 | 789.00 | 0, 48 | March 2020 | 1,320.00 |
| Born December 1962, claimed at 62; full 1,500, factor 0.7 | 2024 | 1,500.00 | 60, 0 | November 2024, moved | 1,050.00 |
| Born May 1980, award September 2022; 1,667 | 2022 | 1,602.40 | – | September 2022 | 1,667.00 |
| The same, award March 2022 | **2021** | 1,571.00 | – | March 2022 | 1,667.00 |
| Born August 1960, award October 2023, at 63; 1,500 | **2022**, not 2023 | 1,441.80 | – | October 2023 | 1,500.00 |
| Born August 1957, award March 2015, converted in February 2024; 1,500 | 2014 | 1,230.80 | 0, 0 | March 2015 | 1,500.00 |

The average pay of the last four is 3,246, 3,215, 2,744 and 2,560 under the made-up law. The converted worker's family maximum is 2,730.00, not the 2,250.00 of a disability record. `most_below` for November 2024 is 0.08, 0.132 and 0.07 for the first three.

Properties, on 2,000 drawn workers with drawn increases of 0 to 9 percent:

- `raised(x) <= full benefit < raised(x + 0.10)`.
- What the rules give for November 2024 to 2027, in whole dollars (`own_monthly_benefit(state.worker, law)[1]` for a retirement record; for a disability record `state.worker` is `None`, and the amount is `state.pia`), lies below the unrounded amount by 0 to `most_below`. **There's no fixed limit:** in my trial with increases up to 8.7 percent the largest difference was $1.56.
- Everybody with an own amount has exactly one row, in `records` or in `file_amounts`. Shuffled rows change nothing.

**Independent check:** `starting_stock/pia.py::benefit_from_pia` with `statutory_rounding=True`, the increases as shares and the exact claim factor, for payment years 2024 to 2027, against the payment rules. In my trial 566 of 566 amounts were equal.

**The invented file,** with `pytest.importorskip` for `from_2024` and the piece `invented_opening` (branch `build/invented-opening`): 60 homes, seed 10, 2 percent a year: 26 records, 392,407 dimes in all, 526 months early and 242 late, no file amount.

| Fault to plant | Test that catches it |
|---|---|
| the increase of December 2024 comes off too | 1,667 with two increases |
| the nearest dime instead of the largest that fits | 800.96 |
| the year of the award as the year of eligibility | the award of March 2022 |
| 62 forgotten after a late award | born August 1960 |
| a missing full benefit read as 0 | `two_worker_amounts`, a hand case of your own |

## 5. What it must not touch

No existing file changes. The files under `src/populace_dynamics` are sealed unless they're listed in `POST_REVIEW_SOURCE_EXCLUSIONS` (`scripts/first_estimates_birth_evidence.py`). Don't open or edit that script, nor `tests/tier_counts.json`: the owner adds the lines for new files before merging, and until then two GitHub checks fail for that reason alone. The module doesn't import `from_2024`: it reads that table's columns by name, `person_id`, `worker_type`, `full_benefit`, `claim_factor`, `monthly_retirement`, `monthly_disability`, `di_conversion_year`.

## 6. What stays open

- **For real people:** nobody knows when a disability began. The five months are a rule for made-up people.
- **Not here:** who else is paid on these records, and the months that the earnings test took before 2025.
- Somebody who claimed early and got a disability award later has a cut for life (402(q)(2)). The file doesn't say who, so the record has none. `counts` gives the disabled of 62 and over.

**How to work.** Branch `build/opening-records` from `build/yearly-table` or, if that's merged, from the newest `master`. Push a first commit within ten minutes, and push after each step. Tests first, then the code, then the faults one by one, each with the named test failing and passing again. Python 3.14, NumPy, pandas, pytest; no new dependency. Run your tests and the test files of the modules that you call, not the whole suite. Black at 79 characters, Ruff. Invented data only: no survey file, no download, no result of the project's own comparisons, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md`, `paper/` or `benchmarks/`. If the law or this page leaves two readings, take none: raise a named refusal, and list the question in the pull request. Open a draft pull request with a plain title of at most ten words and a description of at most 250 words: what it does, what it refuses, how it was tested with the numbers, what stays open, and which AI model wrote it. Leave out this page's own labels. It needs an independent review before it merges, so leave it a draft and stop when its tests pass.
