# Insured or not, fast: count quarters, and ask the full rule only in close cases

## 1. What it's for

Microcosm Dynamics is PolicyEngine's open-source dynamic microsimulation model of US retirement and disability benefits. Its pieces are now joined into one run from 2024 to 2100, on made-up people first, in the package `src/populace_dynamics/joined/`.

A benefit needs insured status: enough quarters of coverage. The project has the full rule, `track_b/insured_status.py`, and `career_insured_status` (`track_b/insured_career.py` 369, pull request 696), which asks it about a career. That takes about 9 milliseconds a question, and a run of 100,000 people asks some 62,000 a year. Most answers need no special case, only a count. This piece counts first. **It says yes or no only where the rule can't say anything else,** and hands everybody else to the rule.

## 2. What to build

`src/populace_dynamics/joined/quick_insured.py`. A month is the whole number 12 × year + month − 1 (`joined/run_calendar.py`). `InsuredTest` is the rule's: `FULLY`, `CURRENTLY`, `DISABILITY`.

**`quarter_bounds(career, amounts) -> dict[int, tuple[int, int]]`:** for each year the fewest and the most quarters that its row allows. `career` is a tuple of `CareerYear` with a row for every year from birth, or 1937 if later; `amounts` maps a year to what a quarter costs, in whole dollars.

| Row | Fewest, most |
|---|---|
| from 1978 on | min(4, pay // amount), min(4, (pay + unresolved pay) // amount), exactly |
| UNKNOWN | 0, 4 |
| before 1978, no pay | 0, 0 |
| 1951 to 1977, pay at the year's maximum or $400 of self-employment income | 4, 4 |
| before 1978, other pay | 0, 4: a year's total doesn't show its quarters |

**`quick_answer(bounds, person, test, month) -> str`:** "yes", "no" or "ask". `person` is the rule's `Person`. It counts once with the fewest and once with the most quarters: "yes" if the fewest are enough, "no" if the most aren't, otherwise "ask". How the law counts (42 U.S.C. 413(a), 414(a) and (b), 423(c)(1)):

- **Quarters** are numbered 4 × year + 0 to 3. A year's quarters may be placed anywhere in that year, but not in a quarter that hasn't begun by `month`. So a window that holds only part of a year counts the smaller of the year's quarters and the part's length.
- **Fully:** one quarter for each year after the one in which 21 is reached (or after 1950) and before the year of `month` or the one in which 62 is reached, whichever is earlier. At least 6, at most 40. All years count.
- **Currently:** 6 of the 13 quarters that end with that of `month`.
- **Disability:** fully insured, and 20 of the last 40 quarters. **Before the quarter in which 31 is reached** another way is open too: from the quarter after the one in which 21 was reached, half of all quarters, an odd number rounded down, but at least 6. If fewer than 12 have passed, 6 of the last 12.
- An age is reached the day before the birthday.

**It always says "ask"** for somebody whose `Person` says more than a birth date and a sex: an earlier disability period or unknown ones, an onset, blindness, any `conditions`, a foreign worker, `sspa211_applies` other than false, an entitlement month, a death date; and for births before 1937, whose early pay has rules of its own. The rule may refuse such people, and a count mustn't hide that.

**`person_for_rule(row, periods, *, everybody_may_work, nobody_is_blind) -> Person`** builds the rule's person. `row` has `birth_year`, `birth_month`, `birth_day`, `sex`; `periods` are that person's rows of the table `disability_periods` with `ended` "recovery": `start_month`, and `end_month`, the month in which the disability ceased.

- `everybody_may_work` true: 42 U.S.C. 414(c), a worker without a number, applies to nobody. The fact goes in as `CONVENTION_FILLED` under that name. False: it stays unknown, and the rule refuses.
- `nobody_is_blind` true is needed, because the rule takes silence for "not blind".
- **An earlier period ends with the last day of `end_month` + 2:** 416(i)(2)(D) lets it run to the month before the termination month, which is the third after the disability ceases (423(a)(1)). It starts on the first day of `start_month`. Both go in as `CONVENTION_FILLED`, "began_five_months_before_award". Without periods "none" goes in the same way, "no_earlier_period_known".
- `special_insured` is true for a period that began before the quarter of 31 if at its start only the way for younger workers was open. If the count can't tell, the answer for this person is the text `period_rule_unknown`.

A death date is never handed over. The question about a death is asked for its month and has the same answer.

**`InsuredQuestion(careers, persons, amounts)`.** `careers` has a method `career(person_id, through)` that gives the tuple above; `persons` maps an id to its `Person`.

- `insured(person_id, test, month) -> bool or str`: the quick answer, or the rule's through `career_insured_status` with `quarter_amounts=amounts`. A text is a refusal: the rule's own reason (`outcome.unsupported.reason.value`), `earlier_period_not_over` if a period still runs in `month`, or `career_contradicts_period` where the rule raises `InvalidFamilyInput` because the career can't have supported the period. A period that begins after `month` is left out. One person never stops the run. **Say in the docstring that a text is true in an `if`,** so callers compare with `is True`.
- `tally`: how many answers came from the count and how many from the rule, by test and answer. A run prints it.
- Bounds of a closed year don't change, so keep them and add the new year. They belong to the career: the caller may put another `Person` into `persons`, after a recovery for example, and the next answer goes by it.

**`insured_counts(question, roster, test) -> DataFrame`:** `year`, `sex`, `age`, `answer` (yes, no, refused), `people`, `weight`, for 31 December of the roster's `year` and everybody who isn't `di_entitled`. Divided, these are the insured shares that award rates per insured person need.

**`missed_in(question, people, year) -> DataFrame`:** `person_id`, `first_month`. The run asks about an award of year Y in December of Y − 1, by a named convention, `insured_in_december_before`, because the pay of Y isn't drawn yet. This names whom that misses: "no" in December, "yes" in January, April, July or October of `year`. A run counts them.

## 3. What it refuses

`JoinedRunError`: `YEAR_MISSING` (no row for a year up to that of `month`: what nobody recorded has to be there as UNKNOWN), `AMOUNT_MISSING` (pay in a year from 1978 on without an amount), `BLINDNESS_NOT_STATED`, `NOT_A_TEST` (also `InsuredTest.ALL`), `PERSON_NOT_LISTED`.

## 4. Tests first: `tests/joined/test_quick_insured.py`

**The first test that fails:** born on 10 March 1985, in December 2029 and 2030. Every year in this table that isn't named has no pay; named years have four quarters.

| Born; pay in | Asked | Right |
|---|---|---|
| 10 March 1985; 2006 to 2009 and from 2026 on, $50,000 | December 2029, disability | **no:** 16 of 40. Fully insured: 32 quarters, 22 needed |
| the same | December 2030 | **yes:** 20 of 40; 36, 23 needed |
| 5 May 1980; 2002 to 2005 and 2021 to 2025 | December 2030; March 2031 | yes, 20 of 40; **no, 19:** the window starts in April 2021 |
| 10 June 2000; 2024 to 2026 | December 2026 | **yes:** 12 of 22 quarters since July 2021, 11 needed. 12 of 40 alone would say no |
| the same; 2025 and 2026 | December 2026 | no: 8 |
| 10 June 2004; 2025 and 2026 | December 2026 | yes: only 6 quarters since 21, so 6 of the last 12; 8 |
| 2 January 1996; 3 quarters in 2020, 4 each in 2023 to 2026 | December 2026 | **yes:** 19 of 39 since April 2017, 19 needed |
| 1 January 1996; the same | December 2026 | **no:** 31 is reached on 31 December 2026, so 20 of 40 are needed |
| 1 July 1990; 2025 and 2026 | currently, May and March 2026 | yes, 4 + 2; no, 4 + 1: a quarter counts from its first day |
| 2 January 1964 | fully, May 2026 | 40 needed |

**Unknown years.** Born 5 May 1980, pay in 2002 to 2007, nothing known of 2021 to 2023, asked in December 2026 about disability:

| Other years with pay | Of the last 40 | Right |
|---|---|---|
| 2018 to 2020, 2024, 2025 | 20 to 32 | yes |
| 2024 to 2026 | 12 to 24 | **ask,** and the rule refuses with `unknown_earnings_years_decide_status` |
| 2026 | 4 to 16 | no |

**Others:**

- Pay of 3,500 in 2007, when a quarter cost 1,000: 3 quarters. Another 500 of unresolved pay: 3 to 4.
- Pay of 2,000 in 1975, no self-employment: 0 to 4. The maximum of 14,100: 4.
- Missed by December: born 5 May 1980, pay in 2002, 2003 and 2020 to 2023, three quarters in 2024, then nothing until 2027. In December 2026 19 of 40, in January 2027 20: `missed_in(…, 2027)` has him with January 2027, 24,324.
- Somebody whose disability began in October 2021 and ceased in April 2027 has an earlier period from 1 October 2021 to 30 June 2027 and always goes to the rule. Asked for June 2027: `earlier_period_not_over`. Asked for December 2030, born 5 May 1980, with pay in 2012 to 2021 only: **yes.** The quarters inside the period don't count among the 40, so 26 of them have coverage. The plain count finds 4.
- `sspa211_applies` unknown and forty years of pay: "ask", and the text `sspa211_applicability_unknown`, never true.

**The independent check:** 2,000 drawn careers with gaps, one test and one month each, births from 1937 to 2008. **Every "yes" and "no" equals the rule's own answer, and where the rule refuses, the count said "ask".** Print how many were asked. Careers without an unknown year, unresolved pay, pay before 1978 or an earlier period are never asked. Somebody born in 1950 with 2,000 a year in 1972 to 1977 and eight full years later has 32 to 56 of the 40 quarters needed: "ask". Then in one test 200 of them: the quick answers take less than a tenth of the rule's time.

Property: replace unknown years by any number of quarters from 0 to 4; a "yes" or a "no" stays what it was.

| Fault to plant | Test that catches it |
|---|---|
| the window of 40 one quarter too long | March 2031 |
| a year's four quarters all counted at the window's edge or before they begin | March 2031; March 2026 |
| unknown years as 0 | 2024 to 2026 says no, not "ask" |
| the way for people under 31 left out | born 10 June 2000 |
| 31 reached on the birthday | born 1 January 1996 |
| "ask" counted as no | the text of the rule's refusal |
| a recovered person handed over without the period | the recovery: December 2030 says no |

## 5. What has to be there first

Pull requests 773 and 774 (the package) and 696. **Take the newest version of 696:** it's getting a second and third question for a year with some sure quarters and a possible one, and without that the rule refuses where the count is sure. Amounts after 2027 come from pull request 695. Careers come from the piece `covered_pay` of the same package; make them by hand here.

## 6. What it must not touch

No existing file changes, the rule's least of all. The files under `src/populace_dynamics` are sealed unless they're listed in `POST_REVIEW_SOURCE_EXCLUSIONS` (`scripts/first_estimates_birth_evidence.py`). Don't open or edit that script, nor `tests/tier_counts.json`: the owner adds the lines for new files before merging, and until then two GitHub checks fail for that reason alone.

## 7. What it leaves out

- The yearly step that draws awards. It asks the rule itself today, and taking this count is a small change there.
- Blindness, foreign credits, railroad and military service.
- The rule after a trial work period.

**How to work.** Branch `build/quick-insured` from the newest `master`, with the branches above merged in. Push a first commit within ten minutes, and push after each step. Tests first, then the code, then the faults one by one, each with the named test failing and passing again. Python 3.14, NumPy, pandas, pytest; no new dependency. Run your tests and the test file of pull request 696, not the whole suite. Black at 79 characters, Ruff. Invented data only: no survey file, no download, no result of the project's own comparisons, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md`, `paper/` or `benchmarks/`. If the law or this page leaves two readings, take none: raise a named refusal, and list the question in the pull request. Open a draft pull request with a plain title of at most ten words and a description of at most 250 words: what it does, what it refuses, how it was tested with the numbers, what stays open, and which AI model wrote it. Leave out this page's own labels. It needs an independent review before it merges, so leave it a draft and stop when its tests pass.
