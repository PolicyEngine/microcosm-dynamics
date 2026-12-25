# What pay counts: covered pay by named rules, and one career for each question

## 1. What it's for

Microcosm Dynamics is PolicyEngine's open-source dynamic microsimulation model of US retirement and disability benefits. Its pieces are now joined into one run from 2024 to 2100, on made-up people first, in the package `src/populace_dynamics/joined/`.

Contributions, insured status, the full benefit and the earnings test need to know what of somebody's pay counts. Nobody says that today, so nobody would be insured. And no earnings law gives pay to people of 70 and over, nor in the year of a death. This piece answers with named rules, counts whom each touches, and keeps unknown pay unknown.

It also gives people who are paid in 2024 a past that fits their benefit. Their careers are made up, and without this step the two have nothing to do with each other.

## 2. What to build

`src/populace_dynamics/joined/covered_pay.py`. Types and checks come from `joined/yearly_table.py`, months and exact numbers from `joined/run_calendar.py`.

**It takes**

- `pay`: rows with the columns of the table `past_pay`: `person_id`, `year`, `labor` (dollars of the year), `labor_origin` (reported, projected, filled, unknown), `labor_note`. Through 2024 they come from `past_pay` itself, from **2025** on from the earnings recorder's table.
- `people`: one row for each person: `person_id`, `birth_year`, `birth_month`, `birth_day` int64, `weight` float64, `entry_kind` text, `arrival_month`, `death_month`, `departure_month` Int64.

**It gives the table `pay_years`,** key `person_id` and `year` (int64). Add it to `TABLES`, `KEYS` and `WORDS` of `yearly_table.py`, and one good row to `ROWS` in `tests/joined/test_yearly_table.py`, unless it's there already.

| Column | Type, unit | Missing means |
|---|---|---|
| `labor` | float64, dollars of the year | unknown |
| `covered_least`, `covered_most` | float64, whole cents, before the maximum | unknown |
| `earnings_test` | float64, what the earnings test counts | unknown |
| `labor_origin`, `covered_origin`, `earnings_test_origin` | text, the four words above | – |
| `labor_note`, `covered_note`, `earnings_test_note` | text? | nothing to say. "unknown" and "filled" always have one |

**`PayRule(name, source)`** (frozen); `source` says who set the rule. Three names:

| Name | What it does |
|---|---|
| `all_pay_is_covered_wages` | known pay is one covered wage: least = most = earnings test = `labor`, rounded to the cent, a half up. Origin "filled", note: the rule's name |
| `no_pay_from_70` | from the year of the 70th birthday on, `labor` that's unknown because of "outside_earnings_law" becomes 0 |
| `no_pay_in_year_of_death` | unknown `labor` in the year of `death_month` becomes 0, and a missing row is added |

**`covered_rows(pay, people, rules, *, invented) -> CoveredPay`** (frozen: `pay_years`, `counts`). `rules` has no default, and each name can be there once. The rules are for made-up people: `invented=False` with any rule is refused. Without a rule:

- Under 15 (`year` − `birth_year`) unknown pay is 0, "filled", note `under_15`. The earnings laws start at 15.
- A known 0 is 0 in all three, with `labor`'s origin and note.
- Other known pay leaves covered pay between 0 and all of it, and the earnings test unknown, note `earnings_test_unresolved`.

`counts` has a row for each year and word: `year`, `word` (a rule, `under_15`, or `unknown: ` and the note), `people`, `weight`, `dollars` (weighted). For the first rule these are covered dollars, **for the other two what the rule took away:** last year's known pay of those whom it meets for the first time, so hand in the year before too. For unknown pay they're missing.

**`Careers(pay_years, people)`** looks up one person at a time. `add(pay_years, people)` appends a later year.

- `career(person_id, through) -> tuple[CareerYear, ...]`: `CareerYear` of `track_b/insured_career.py` (104, pull request 696), one for each year from birth, or 1937 if later, to `through` or the year of death. `wages` is `covered_least`, `unresolved_pay` is most less least, `self_employment_income` 0. A year without a row is UNKNOWN, note `no_row`; under 15 it's 0. Only filled and unknown years take their note along, `CareerYear` refuses others. **This one is for insured status.**
- `history_for_average(person_id, through, *, rule, wage_index, claim_year) -> tuple[CareerYear, ...] or str`: for the average. `rule` is a `CoverageRule` of `career_coverage.py` (184, pull request 755), and `complete_career` (400) applies it. It counts the years before `claim_year`. An unknown year at the rule's ages gets the person's own mean to the cent, "filled", note `own_mean`. An unknown year at other ages is never filled, and open coverage counts as unknown. Either every year has an amount, or the answer is the text `pay_unknown`, also for a `NoCareer` with any reason but one: `KNOWN_NO_PAY` is a career of zeros. If `claim_year` isn't after the year of the rule's first age, `complete_career` has no year to look at and stops the run (`NO_YEARS_TO_COVER`). So don't ask it: every year known gives the amounts, one unknown year `pay_unknown`. **Never count quarters on it.**

`RecordedCareer` gets `labor_origin` (reported is `KNOWN`), not `covered_origin`. Its newest version wants `entered`: `BORN_HERE` for `maternal_birth`, the arrival's year, `ENTRY_UNKNOWN` for an incumbent.

**`payroll_people(pay_years, people, year) -> PayrollPeople`** (frozen: `answered`, `refused`). Everybody with a row in `year` is in exactly one of them. `answered`: `PayYear`s of `earnings_record.py` (139, pull request 746), with one part of kind "wage", in **cents**, or `known_zero`; `person_year` turns them into payroll's input. `refused`: `RefusedPersonYear`s of `yearly_program_table.py` (178, pull request 705), with the note as reason, `coverage_unresolved` if least and most differ. Ids as `person_text`, weights as `exact_weight`.

**`fit_careers(past_pay, records, people, law) -> FittedCareers`** (frozen: `past_pay`, `fits`) runs once, before anybody reads `past_pay`. Of `records` only `basis` "file" counts, and of `people` it reads the id and the birth date alone, so the roster of 2024 will do. `law` is an `SSAParameters`. For each worker:

1. **The average behind the benefit:** `aime` where the record has one (disability; its formula ends 0 to 8 dimes above the file, so `below_dimes` is 0 to −8). Otherwise the largest whole-dollar average whose `exact_pia` (`track_b/recompute.py`) isn't above `eligibility_dimes`. A dollar of average moves the benefit by 90, 32 or 15 cents, so it's the file's benefit or up to 8 dimes less, **never more:** otherwise the next January would raise it by rounding alone.
2. **The years:** `benefit_computation_years` (`ss/statutory_aime.py`) at `cohort_year`. For somebody with a `first_disability_month` the disability began five months before it, and pay counts to the year before that. For others it counts to 2023.
3. **The factor:** the smallest whole number of 1/100,000 with which these years, each to the cent and then cut at its maximum, give that average. The average grows with the factor, so halve the interval from 0 to 1,000. At the end `earnings_aime` of the same file has to give the same average.

`labor` in those years is multiplied, "filled", note `fitted_to_the_files_benefit`. `fits` has `person_id`, `factor` float64, `average`, `below_dimes` Int64, `reason` text?. A worker with a reason keeps the old career: `career_too_short` (even at the maximum in each year with pay), `no_pay_to_scale`, `pay_unknown`.

## 3. What it refuses

`JoinedRunError`; the detail gives numbers of people, no ids.

| Code | When |
|---|---|
| `UNKNOWN_RULE`, `RULE_TWICE`, `NO_SOURCE` | the list of rules |
| `RULE_FOR_MADE_UP_PEOPLE` | `invented=False` with a rule |
| `PERSON_NOT_LISTED` | a row for somebody who isn't in `people` |
| `BAD_PAY` | negative, infinite, missing with a known origin, there with "unknown"; positive under 15 |
| `PAY_OUTSIDE_LIFE` | a year before birth, after the year of death or after that of departure |
| `YEAR_NOT_THERE` | `through` after the last year of the table |
| `AVERAGE_DISAGREES` | the end of step 3 |

## 4. Tests first: `tests/joined/test_covered_pay.py`

**The first test that fails:** Ada's row below.

**Six people in 2026,** all three rules:

| Who | Row that comes in | `covered_least` = `covered_most` | Note | Payroll |
|---|---|---|---|---|
| Ada, 45, weight 1,000 | 40,000 projected | 40,000 | first rule | answered, 4,000,000 cents |
| Ben, 72, 500 | unknown, outside_earnings_law; 8,000 in 2025 | 0 | `no_pay_from_70` | answered, 0 |
| Cal, 12, 200 | the same | 0 | `under_15` | answered, 0 |
| Dot, 50, 300, dies in May 2026 | no row; 30,000 in 2025 | 0 | `no_pay_in_year_of_death` | answered, 0 |
| Eve, 30, 700 | unknown, outside_earnings_law | missing | outside_earnings_law | **refused** |
| Fay, 40, 400 | 0 projected | 0 | none, origin "projected" | answered, 0 |

Contributions: 1,000 × 40,000 × 12.4 percent = $4,960,000. Refused weight 700 of 3,100. `counts`: Ben's rule 1 person, weight 500, $4,000,000 taken away; Dot's $9,000,000. In 2027 Ben is counted again, with $0.

| Change | Right |
|---|---|
| without `no_pay_from_70` | Ben is refused, weight 500, not a 0 |
| without the first rule | Ada 0 to 40,000; `career` has 40,000 `unresolved_pay`; payroll refuses her, `coverage_unresolved` |
| pay of 12,345.678 and of 0.005 | 12,345.68 and 0.01 |
| pay of 3,500 in 2007, a quarter costs 1,000 | `career_insured_status` counts three quarters |
| Ada's 2009 has no row | `career`: UNKNOWN, `no_row`, not 0 |

**The average,** a rule of 80 percent of the ages 22 to 61 with `OWN_MEAN`, born 1962, claim in 2024, a wage index of 50,000 in each year, 0 from 15 to 21, $40,000 in each known year from 22 on:

| Known years of 40 | Right |
|---|---|
| 32 | 80 percent: eight years of 40,000, `own_mean`; average 3,333. With unknown as 0 it would be 3,047 |
| 31 | `pay_unknown` |
| 32, and 60,000 as the index of one unknown year | that year is 48,000 |
| 40, but nothing known at 19 | `pay_unknown` |
| 40, all of them 0 | zeros, not `pay_unknown` |
| born 2005, an award in June 2027: the rule would start in 2027. All years known; 2025 unknown | the amounts as they are; `pay_unknown` |

`career` for the same person still has eight UNKNOWN years.

**Fitting,** born 1962, never disabled, a wage index of 54,330.22 in each year but 1977 (9,779.44, so bend points 1,000 and 6,028), a maximum of 84,000 in each year:

| Career | File, before increases | Average | Factor | Result |
|---|---|---|---|---|
| 35 × 30,000 | 2,180.00 | 5,000 | 2 | 35 × 60,000; 0 dimes below |
| 35 × 30,000 | 1,380.10 | 2,500 | 1 | 1,380.00; 1 below. 2,501 would give 1,380.30 |
| 20 × 60,000, 15 × 12,000 | 2,180.00 | 5,000 | 2.33334 | 28,000.08 in the poor years. The ratio 5,000 / 3,285 would end at an average of 4,652, 2,068.60 |
| 10 × 60,000 | 2,180.00 | – | – | `career_too_short`: ten years at 84,000 give 2,000 |

**A disabled worker,** the same wages: born 2 January 1980, `first_disability_month` March 2022, 21,000 a year in 2001 to 2020, `aime` 2,100, 1,251.80 from the file. The disability began in October 2021, so pay counts to 2020 and 16 years count: average 1,750, factor 1.2, then 2,100 and 1,252.00. `below_dimes` is −2. Read as a retired worker, with 35 years, the factor would be 2.1.

With wages that grow, 2,800 × 1.04^(year − 1951), and a maximum of three times the index: born July 1949, half the index in each year from 1971 to 2010, 1,546.60 from the file: factor 3.24738, average 3,689, 1,546.40, so 2 below. Unfitted it's 1,135 and 729.10.

**Properties,** on 500 drawn people: `answered` and `refused` add up to everybody's weight; shuffled rows change nothing; `below_dimes` lies in its range; fitting a fitted career gives the same average.

**Independent check:** contributions through `build_annual_payroll` equal 12.4 percent of weight × the smaller of pay and maximum, added up from `pay` alone.

| Fault to plant | Test that catches it |
|---|---|
| unknown read as 0 | Eve; the UNKNOWN year of 2009 |
| dollars where cents belong | Ada's payroll |
| `no_pay_from_70` fills any unknown pay | Eve; an unknown `source_missing` at 72 stays |
| the note lost on the way into `CareerYear` | `under_15` and the rule's name in `career` |
| quarters counted on the filled average | eight UNKNOWN years |
| the factor as a ratio of the averages | 20 rich and 15 poor years |
| a disabled worker's years as a retired one's | the disabled worker: 2.1 |
| the rule asked before its first age | born 2005 |

## 5. What has to be there first

Pull requests 773 and 774 (the package), 755, 746, 696 and 705. Take the newest version of each branch. Make `people` and `records` by hand.

## 6. What it must not touch

No existing file changes except the two of part 2. The files under `src/populace_dynamics` are sealed unless they're listed in `POST_REVIEW_SOURCE_EXCLUSIONS` (`scripts/first_estimates_birth_evidence.py`). Don't open or edit that script, nor `tests/tier_counts.json`: the owner adds the lines for new files before merging, and until then two GitHub checks fail for that reason alone.

## 7. What it leaves out

- Which part of real people's pay is covered: nobody has set that rule.
- Self-employment, several jobs, the earnings test by month.
- Pay from 15 to 24 that no earnings law describes: refused and counted.

**How to work.** Branch `build/covered-pay` from the newest `master`, with the branches above merged in. Push a first commit within ten minutes, and push after each step. Tests first, then the code, then the faults one by one, each with the named test failing and passing again. Python 3.14, NumPy, pandas, pytest; no new dependency. Run your tests and the test files of the modules that you call, not the whole suite. Black at 79 characters, Ruff. Invented data only: no survey file, no download, no result of the project's own comparisons, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md`, `paper/` or `benchmarks/`. If the law or this page leaves two readings, take none: raise a named refusal, and list the question in the pull request. Open a draft pull request with a plain title of at most ten words and a description of at most 250 words: what it does, what it refuses, how it was tested with the numbers, what stays open, and which AI model wrote it. Leave out this page's own labels. It needs an independent review before it merges, so leave it a draft and stop when its tests pass.
