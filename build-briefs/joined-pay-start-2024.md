# Pay from 2025 on for the people of 2024, and what stops it

## 1. What it's for

Microcosm Dynamics is PolicyEngine's open-source dynamic microsimulation model of US retirement and disability benefits. Its new joined run follows people from 2024 to 2100, made-up people first. Pay after 2024 comes from the model's earnings law, `engine/forward_earnings.py` on the main branch. It draws in even years, from the pay of two and four years before, and repeats that pay in odd years.

Two things are missing. The law knows its people by number: only those of its own fit get pay, and everybody else gets 0. And it doesn't see disability awards or claims, so pay goes on as if nothing had happened. This piece gives the law the people of 2024, and it writes the named rules that stop pay after an award or a claim.

## 2. What to build

`src/populace_dynamics/joined/pay_start_2024.py`. It reads the roster and `past_pay` of `joined/yearly_table.py` (pull request 774). `past_pay` has a row for each person and year up to 2024: `labor` in dollars of that year, missing if unknown.

**A new group of roster columns.** Add `pay_memory` as the last entry of `ROSTER` in `yearly_table.py`, unless it's there already. `STAGE_1` stays as it is.

| Column | Type | Meaning |
|---|---|---|
| `earnings_domain` | bool | true: the law draws this person's pay. False: nobody does, so a 0 in `earnings` isn't a known 0 |
| `gen_earn_w2` | float64 | the last pay that the law drew, in dollars of its year. In the row of an even year that's this year's pay, in that of an odd one last year's |
| `gen_earn_w4` | float64 | pay of two years before that |
| `u_w` | float64 | a rank from 0 to 1 for lifelong pay |
| `realized_earn_2014`, `realized_earn_2012` | float64 | pay of 2024 and of 2022. The law reads these old names |

All but the first are missing for people outside the law. `gen_earn_w4` and the last one are also missing if pay of 2022 is unknown. That's allowed, and it's never 0.

**Functions**

- `reference_group(panel, index) -> DataFrame`: a row for each person of the fit, `value` and `weight`. `panel` is `ForwardEarningsFit.estimation_panel` (`person_id`, `period`, `earnings`, `age`, `weight`). `value` is the mean of pay over the wage index of the same year, zeros included; `weight` is that of the last row.
- `law_state(roster, past_pay, reference, index) -> LawState` (frozen). `people`: `person_id`, `u_w`, `pay_2024`, `pay_2022`. `left_out`: `person_id`, `weight`, `reason`. The law takes everybody who's 25 to 69 on 31 December 2024 and whose pay of 2024 is known, a known 0 too. All others are in `left_out`: `under_25`, `over_69` or `pay_unknown`. The roster's `earnings` can't be missing, so whoever's `labor` of 2024 is missing in `past_pay` is `pay_unknown`, whatever `earnings` says. Together the two tables hold everybody once.
- `generator_for(state, fitted, older, *, index) -> OlderEarningsGenerator`: `dataclasses.replace` of the fitted `ForwardEarningsGenerator` (1347) with three new maps, `u_w_by_person`, `realized_earn_2014_by_person` and `realized_earn_2012_by_person`, inside `OlderEarningsGenerator(…, older, after_69="leave")` (pull request 751, `older_earnings.py` 550; `older` is its `OlderEarningsLaw`). The fitted object doesn't change.
- `with_memory(roster, generator) -> DataFrame`: the roster of 2024 with the new group, through `generator.materialize_initial_frame`. That function writes 0 into `earnings` for people outside the law: put the roster's own pay back.
- `pay_after_award(roster, rule)` and `pay_after_claim(roster, rule, *, not_insured) -> Stopped` (frozen): `roster`, and `people`, everybody inside the law for whom the rule holds this year: `person_id`, `rule`, `earnings_before`, `weight`.
- `check_memory(roster)`: refuses a roster whose memory can't be right; see part 3.

`index` maps years to the average wage of the run, in dollars.

**The rank.** For each person, the mean of pay over index in the known years of ages 25 to 64 up to 2024. Its rank is the weight of the reference people below it plus half of the weight of those equal to it, over all weight, kept between 0.001 and 0.999. With no known year it's 0.5, as in the fit. Today's law only checks that `u_w` is a number: it enters no draw (`forward_earnings.py` 1927). A test holds that, so that whoever changes it sees that the rank then matters.

**The rules, by name.** None is a default.

| Function | Rule | Pay |
|---|---|---|
| both | `work_goes_on` | the law's, unchanged |
| `pay_after_award` | `no_pay_from_the_year_after_the_award` | 0 in each year after `di_award_year`, up to and with `di_recovery_year` if that's later than the award. A conversion to a retirement benefit doesn't end it |
| `pay_after_claim` | `no_pay_from_the_year_after_the_claim` | 0 for whoever is `claimed`, unless `claim_year` is this year or later. A missing `claim_year` beside `claimed` means a claim before 2025 |

Pay of the year of the award or claim stays whole, whatever the month. After a recovery the law draws again in the next even year; until then it repeats the 0. `not_insured` holds the ids of people who have claimed and lack quarters of coverage: they go on working. Without that, somebody with 38 of 40 quarters would stop at 62 and never get a benefit.

**Where the 0 goes.** In an even year into `earnings` and `gen_earn_w2`. In an odd year into `earnings` alone, because `gen_earn_w2` then holds last year's pay, which the person really had. `earnings_domain` stays true: this 0 is known. A later step, which moves pay to targets, needs both columns equal in even years.

**Order in a year:** `apply_earnings` (`engine/steps.py` 210), `pay_after_award`, `pay_after_claim`, `check_memory`. Everything here stays in the law's dollars. The change to the baseline's wages comes later (pull request 755, `wage_path.py`).

## 3. What it refuses

`JoinedRunError` of `joined/run_calendar.py` (pull request 773). Details give numbers of people, no ids.

| Code | When |
|---|---|
| `NOT_THE_START` | the roster of `law_state` or `with_memory` isn't that of 2024 |
| `PAY_OF_2024_DISAGREES` | `earnings` and a known `labor` of 2024 in `past_pay` differ |
| `LAW_OF_ANOTHER_YEAR` | `fitted.boundary_year` isn't 2024. A law fitted up to 2014 can't be moved: its own wage path starts there |
| `WAGE_INDEX_DIFFERS` | the law's `wage_index.actual` and `index` differ for 2022 or 2024 by more than 1e-9 of themselves |
| `WAGE_INDEX_MISSING` | a known year of pay has no index |
| `LAW_WITH_MORE_MEMORY` | `earnings_frame_update_columns` isn't empty: that law keeps a column more |
| `UNKNOWN_RULE` | another word |
| `NOT_A_CLAIMANT` | `not_insured` names somebody who hasn't claimed |
| `MEMORY_DISAGREES` | inside the law, `u_w`, `gen_earn_w2` or `realized_earn_2014` is missing; or in an even year `gen_earn_w2` isn't `earnings`. Outside, any memory isn't missing |

## 4. Tests first: `tests/joined/test_pay_start_2024.py`

The first test that fails: the row of 2024 for Ada below.

**The rank,** by hand. Pay of 50 and 55 beside an index of 100 and 110 is 0.5 both times, so 0.5.

| Reference values, weights | Value | Rank |
|---|---|---|
| 0.2, 0.4, 0.6, 0.8; all 1 | 0.5 | 2/4 = 0.5 |
| the same | 0.4 | (1 + 1/2)/4 = 0.375 |
| the same | 0; 0.9 | 0.001; 0.999 |
| the same; 1, 1, 1, 3 | 0.5 | 2/6 = 0.3333 |

**A law that you can follow by hand.** `_generator()` of `tests/test_m6_engine_forward_earnings.py` with `boundary_year=2024` and the wage index `ProjectedWageIndex({2022: 1000.0, 2024: 1000.0}, log(1000), 0.0, 2024)`. Everybody works, and in an even year pay is:

- 80,000 with pay in both earlier years, but not before 2028;
- 20,000 with pay two years before otherwise;
- 50,000 without pay two years before.

For ages 65 to 69 take `_hand_law` of pull request 751's test with this index: half of last pay; a quarter of it if the earlier year is unknown.

Run each person through `apply_earnings` from 2024 on, with the rules after it, and compare within 1e-9 of the amount. Pay of 2022 is 40,000 and of 2024 50,000 unless the row says otherwise. In brackets the memory, `gen_earn_w2` and `gen_earn_w4`, in thousands.

| Who | 2024 | 2026 | 2027 | 2028 | 2029 | 2030 |
|---|---|---|---|---|---|---|
| Ada, born 1980 | 50 (50, 40) | 20 (20, 50) | 20 (20, 50) | 80 (80, 20) | 80 | 80 (80, 80) |
| Award in 2027 | 50 | 20 (20, 50) | **20** (20, 50) | **0 (0, 20)** | 0 (0, 20) | 0 (0, 0) |
| Award in 2026 | 50 | **20** (20, 50) | **0 (20, 50)** | 0 (0, 20) | 0 | 0 (0, 0) |
| Award in 2026, recovery in 2027 | 50 | 20 | 0 (20, 50) | **80** (80, 20) | 80 | 80 |
| Award in 2026, recovery in 2028 | 50 | 20 | 0 | 0 (0, 20) | 0 | **50** (50, 0) |
| Born 1961 | 50 | 25 (25, 50) | 25 | 12.5 (12.5, 25) | 12.5 | 6.25 |
| Born 1961, pay of 2022 unknown | 50 (50, –) | 12.5 (12.5, 50) | 12.5 | 6.25 | 6.25 | 3.125 |
| Born 1980, known 0 in 2022 and 2024 | 0 (0, 0) | 50 (50, 0) | 50 | 20 (20, 50) | 20 | 80 (80, 20) |
| Born 2004, pay 8,000 | 8 (–, –), mark false | 0, false | 0 | 0 | 0 | 0 |

Born in 1961, somebody leaves the law in 2031, at 70: the mark is false. Claims do the same: with `claim_year` 2027 and `claimed`, the row of the award in 2027; with the id in `not_insured`, Ada's row. An award in 2020 gives 0 from 2025 on.

**Properties,** on 300 drawn rosters: both rules in either order give the same roster, and a second call changes nothing. Nobody outside the law and nobody without an award or claim changes by a bit. Shuffled rows give the same people. Two ranks, 0.5 and 0.93 for everybody, give the same pay.

**Independent check:** 200 drawn people of 30 to 50, without awards and claims, have to 2034, bit for bit, the pay of a bare `EarningsDomainAdapter` whose maps the test fills itself.

| Fault to plant | Test that catches it |
|---|---|
| pay of 2022 in `gen_earn_w2` in the row of 2024 | Ada in 2024 |
| the 0 also into `gen_earn_w2` of an odd year | recovery in 2027: 2028 is 50, not 80 |
| the 0 into `earnings` alone in an even year | `check_memory`, award in 2027 |
| ranks without weights | 1, 1, 1, 3 |
| pay stops in the year of the award | 2027 stays 20 |
| a recovery doesn't end the rule | recovery in 2028: 2030 is 50 |
| people under 25 dropped without a count | born 2004 in `left_out` |

## 5. What it must not touch

Two files of pull request 774 change, by a few lines each. In `yearly_table.py`: the new group and its words in the docstring. In `tests/joined/test_yearly_table.py`, `test_the_groups_and_tables` says today that `STAGE_1` is all of `ROSTER` and that there are 34 columns: let it say that `STAGE_1` is the first six groups and count theirs. The village of that test is built from `COLUMNS`, which takes every group: let `COLUMNS` take the groups of `STAGE_1` alone, or `check_year` refuses the village in nearly every test. No other file changes. The files under `src/populace_dynamics` are sealed unless they're listed in `POST_REVIEW_SOURCE_EXCLUSIONS` (`scripts/first_estimates_birth_evidence.py`). Don't open or edit that script, nor `tests/tier_counts.json`: the owner adds the lines for new files before merging, and until then two GitHub checks fail for that reason alone.

## 6. What stays open

- **Not here:** pay of people under 25, of newcomers and of people of 70 and over; targets for total pay; what pay is covered; the earnings test.
- Somebody whose disability began months before the award keeps the whole pay of the award's year.
- The law doesn't react to a claim: under `work_goes_on` many early claimants have full pay, and the earnings test takes their whole benefit.
- **For real people** the law's last year isn't 2024, because surveys come later. The boundary is one constant.

**Merged first:** pull requests 773, 774 and 751. **How to work.** Branch `build/pay-start-2024`, from `build/yearly-table` with `build/older-earnings` merged in or, once they're merged, from the newest `master`. Take the newest version of each. Push a first commit within ten minutes, and push after each step. Tests first, then the code, then the faults one by one, each with the named test failing and passing again. Python 3.14, NumPy, pandas, pytest; no new dependency. Run your tests, those of `joined/` and those of the modules that you call, not the whole suite. Black at 79 characters, Ruff. Invented data only: no survey file, no download, no result of the project's own comparisons, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md`, `paper/` or `benchmarks/`. If this page leaves two readings, take none: raise a named refusal, and list the question in the pull request. Open a draft pull request with a plain title of at most ten words and a description of at most 250 words: what it does, what it refuses, how it was tested with the numbers, what stays open, and which AI model wrote it. Leave out this page's own labels. It needs an independent review before it merges, so leave it a draft and stop when its tests pass.
