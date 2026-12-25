# From a career to a benefit record, and again each January

## 1. What it's for

Microcosm Dynamics is PolicyEngine's open-source dynamic microsimulation model of US retirement and disability benefits. Its new joined run pays people month by month from 2025 on. Payment starts from a worker's record: the full benefit in the first year of eligibility, before any yearly increase, and the months by which a claim came early or late.

Whoever is paid in 2024 has a record from the starting file. This piece makes all later ones from yearly pay: at a claim, at a disability award, and at the death of a worker without a benefit. Whoever works on after a claim gets a new amount each January.

## 2. What to build

`src/populace_dynamics/joined/first_amounts.py`. Months, ages and `JoinedRunError` come from `joined/run_calendar.py` (pull request 773), the columns of `records` from `joined/yearly_table.py` (pull request 774). A month is 12 × year + month − 1.

**`CareerRecords(book, history, insured, *, law, increases, fitted)`** is one object for one law. The pricing of months calls `new` and `january`.

| Taken | What it is |
|---|---|
| `book.people` | one row for each person: `person_id`; `birth_year`, `birth_month` (1 to 12), `birth_day`; `weight`; `death_month`; `claim_plan` ("file", "drawn", "never", "no_month_left") |
| `book.disability_periods` | `person_id`, `start_month` (the disability began), `award_month` (first benefit), `end_month`, `ended` ("" or "recovery") |
| `book.known_through` | the last month that the book knows |
| `history(person_id, through, *, claim_year)` | covered pay by year: a tuple of `CareerYear` (`track_b/insured_career.py` 104, pull request 696), or a text that says why not. `claim_year` is always the year of the record's `first_month` |
| `insured(person_id, test, month)` | `test` is an `InsuredTest` (`track_b/insured_status.py`). True, false, or the rule's reason as text. Compare with `is True`: a text is true in an `if` |
| `law`, `increases` | `SSAParameters`; the percent of each December as a `Fraction`, from `december_percents` |
| `fitted` | ids of people paid in 2024 whose made-up past gives the file's benefit back |

- `new(person_id, event, month) -> dict or str`: `event` is "claim", "award" or "death". A dict has the columns of `records` as Python values. A text is the reason of a refusal, for this event.
- `january(row, year) -> dict or str`: `row` as it stood in December of `year`. The answer holds from January of `year` + 1. Only `eligibility_dimes` and `aime` can differ.
- `counts() -> DataFrame`: `rule`, `people`, `weight`. `refused() -> DataFrame`: `person_id`, `event`, `month`, `reason`, `weight`.

**The record.** `basis` is "career". `eligibility_dimes` is the full benefit in whole dimes: $1,906.40 is 19,064. `aime` is the average behind it.

| | Claim | Award | Death without a record |
|---|---|---|---|
| `kind` | retirement | disability | survivor |
| `first_month` | see below | `award_month` | the month of the death |
| `eligibility_year` | the year of 62 | the year in which the disability began, or of 62 if earlier | the year of the death, or of 62 if earlier |
| pay counts up to | the year before `first_month` | the same (20 CFR 404.211(b)(2)) | the year of the death (42 U.S.C. 415(b)(2)(B)(ii)(II)) |
| `reduction_months`, `credit_months` | `months_early`, `months_late` (`claiming.py` 338, 349) | 0, 0 | 0, and `months_late` at the month of the death (404.313(e)) |
| `first_disability_month` | missing | `award_month` | missing |
| `insured` | fully | fully | fully or currently_only |

**How.** The birth year for every rule is `cohort_year(birth date)`, the age in months counts from `month_reached(birth date, 0)`. With `disability_year` the year of `start_month`, or `death_year`, or neither:

1. `ss/statutory_aime.py`: `indexing_year` (306) + 2 is the year of eligibility, and `benefit_computation_years` (276) says how many years count.
2. `track_b/recompute.py`: `eligibility_bend_points`; a `RecomputationBasis` with `first_month` as its `entitlement_month`; `earnings_aime`; `exact_pia`.

`ss/benefits.py::pia` is only the check: it returns a float, which January refuses.

**Pay goes in exactly.** `earnings_aime` wants an amount for each year from 1951, and stops the run if one is missing. Build the mapping yourself: `CareerYear.pay` for each year, and a true 0 for each year before the one of 15. If a year from 15 on is absent, unknown or has `unresolved_pay`, refuse the person, `pay_unknown`, before you call anything.

**When a claim starts.** `first_month` is the first month from the planned one on, and before a death, throughout which the person is 62 (`first_full_month(birth date, 744)`) and in which they're fully insured. Ask in the first possible month, then each January, April, July and October up to `known_through`: a quarter of coverage counts from its first day (20 CFR 404.145). The first answer that isn't false decides. If all are false: `not_insured`. A claim that waited counts under the rule `claim_waited_for_insured_status`.

**Insured at a death.** Ask `FULLY` and, if that's false, `CURRENTLY`. A text decides at once, here too: it's the refusal. For an award ask `FULLY` in the award month; the disability test was asked when the award was drawn.

**January** (42 U.S.C. 415(f)(2)). `annual_recomputation` takes the record's first index year, formula and number of years, and pay up to `year`. It keeps the amount in force unless the new one is at least $1 higher after all increases. These rows stay as they are:

- `kind` "survivor", and any year without pay;
- a record with a `first_disability_month`, converted or not (`recompute.py` refuses it): rule `disabled_keep_first_amount`;
- `basis` "file" and not in `fitted`: rule `file_amount_stays`.

The last two count whoever had pay.

## 3. What it refuses

**A person, by a text,** asked in this order: `ended_disability_period`, for any event after a disability that ended: no function has that rule yet; `award_after_early_claim`, if the plan is "file" or this object gave a record for an earlier claim; `never_claimed_by_70`, for a death with the plan "never"; `eligible_before_1983`; `not_insured` or the text of `insured`; `pay_unknown` or the text of `history`.

**The run, by `JoinedRunError`:** `UNKNOWN_PERSON`; `UNKNOWN_EVENT`; `AWARD_MISSING` (no period with this `award_month`); `DEATH_DISAGREES` (`month` isn't the person's `death_month`); `AFTER_DEATH` (a claim or award in the month of the death or later); `RECORD_EXISTS` (a death, though this object gave a record that no recovery has ended); `INCREASE_MISSING`.

## 4. Tests first: `tests/joined/test_first_amounts.py`

Two made-up laws, both with the full retirement ages of 42 U.S.C. 416(l), a taxable maximum of 155,100 and 2 percent each December. Everybody is born on 2 January, and years without pay are a known 0. **The first test to see fail is Al's claim.**

**Flat wages:** `nawi` is 9,779.44 up to 1977 and six times that from 1978. Bend points are 1,080 and 6,510 in every year.

| Who, and pay | Event | Years | `aime` | Full benefit |
|---|---|---|---|---|
| Al, born 1965: 48,000 in 1990 to 2024 | claim January 2027, 60 months early | 35 | 4,000 | 972.00 + 0.32 × 2,920 = **1,906.40** |
| The same with 400,000 | the same | 35 | 12,925 | **3,671.80** |
| Eve, born 1960: 48,000 in 1993 to 2026, 90,000 in 2027 | claim January 2027, at full age | 35 | 3,885 | **1,869.60** |
| Eve in January 2028 | | | 4,100 | **1,938.40** |
| Fay, born 1960: 48,000 in 1992 to 2026, 30,000 in 2027 | claim January 2027; January 2028 | 35 | 4,000 | **1,906.40**, both |
| Wim, born 1965: 48,000 in 2000 to 2008, 3,200 in 2009, 8,000 in 2027 | plan January 2027 | 35 | 1,036 | **932.40** from **April 2027**, 57 months early |
| Wim in January 2028 | | | 1,055 | **949.50** |
| Al dies in March 2029 without a claim | death | 35 | 4,000 | **1,906.40** from March 2029, no credits |
| Dan, born 1965: 48,000 in 1991 to 2024, 90,000 in 2029, dies in November 2029 | death | 35 | 4,100 | **1,938.40** |
| Quy, born 1980: 48,000 in 2025 and 2026, dies in February 2027 | death | 20 | 400 | **360.00**, `currently_only` |
| Yan, born 2004: 20,000 in 2024 to 2026 | award June 2027, began January 2027 | 2 | 1,666 | **1,159.50** |

Wim has 38 quarters. January 2027 brings the 39th, April the 40th. Without the pay of 2027: `not_insured`. Quy has 8 quarters of the 25 needed, and 8 in the last 13, where 6 are enough.

**Wages that grow:** `nawi` is 1,000 × (year − 1950). "The index" means pay equal to `nawi`.

| Who, and pay | Event | Eligible, years | Bend points | `aime` | Full benefit |
|---|---|---|---|---|---|
| Bo, born 1965: the index in 1987 to 2032 | claim January 2032, at full age | 2027, 35 | 500; 3,014 | 6,300 | **1,747.30** |
| Bo in January 2033 | | | the same | 6,316 | **1,749.70** |
| Lea: as Bo to 2031, then 76,680 in 2032 and in 2033 | January 2033 | | | 6,304 gives 1,747.90 | **1,747.30** stays |
| Lea in January 2034 | | | | 6,308 | **1,748.50** |
| Zoe, born 1982: the index in 2004 to 2026 | award March 2027, began October 2026 | **2026**, 18 | 493; 2,974 | 6,180 | **1,718.50** |
| Yul, born 1982: the index in 2010 to 2026 | the same | 2026, 18 | the same | 5,837 | **1,667.00** |
| Yul's pay, dies in March 2026 | death | 2026, 17 | the same | 6,181 | **1,718.60** |
| Ora, born 1963: the index in 1985 to 2026 | award February 2027, began September 2026 | **2025**, 35 | 487; 2,934 | 6,097 | **1,695.70** |

*Zoe:* 22 years count, 2004 to 2025; a fifth, 4, drops out. 76,000 + 75,000 + 16 × 74,000 = 1,335,000, over 216 is 6,180.

**Months:** born on 15 January 1965, a plan at 744 months starts in February 2027, 59 months early. Born on 1 January 1965, the year of 62 is 2026. Born on 2 January 1960, dies without a claim in July 2028: 18 months of credits.

**Refusals:** a claim, an award and a death after a recovery, each a text and never `RECORD_EXISTS`; an award after a claim; `insured` gives `sspa211_applicability_unknown` for Al's claim and, asked about `FULLY`, for his death: that text, no record, and `CURRENTLY` isn't asked; the year 2009 once absent and once `UNKNOWN`; a man of 75 with the plan "never" dies.

**Properties,** on 500 drawn careers for each event: more pay in one year never lowers the amount. A chain of Januaries equals one call of `recompute_sequence` over all years.

**Independent check,** on 2,000 drawn careers for each event: `statutory_aime.py::aime` (368) and `benefits.py::pia` (120) give the same average and amount. Where floats miss a whole dollar by a hair, the exact average holds.

| Fault to plant | Test that catches it |
|---|---|
| 35 years for everybody | Zoe: 1,400.30 |
| the year of the award as the year in which the disability began | Zoe: 1,740.40 |
| five years off at a disability as at a death | Yul: 1,718.60 |
| pay of the claim year in the first amount | Bo: 1,749.70 in 2032 |
| the $1 asked against the last amount tried | Lea in 2034 |
| an unknown year read as 0 | the year 2009 |
| the year of the death left out | Dan: 1,869.60 |
| `if insured(…)` in place of `is True` | the text for Al |

## 5. What it must not touch

No existing file changes. The files under `src/populace_dynamics` are sealed unless they're listed in `POST_REVIEW_SOURCE_EXCLUSIONS` (`scripts/first_estimates_birth_evidence.py`). Don't open or edit that script, nor `tests/tier_counts.json`: the owner adds the lines for new files before merging, and until then two GitHub checks fail for that reason alone.

## 6. What stays open

- **Not here:** the death of somebody with a record, whose amount goes on; the earnings test; benefits on others' records; a widow's own index year (404.211(d)(4)); years off for raising a child.
- The law rounds each indexed year to the cent; `recompute.py` doesn't.

**Merged first:** pull requests 773, 774 and 696. For the book, careers and insured answers, hand in small ones of your own. **How to work.** Branch `build/first-amounts`, from `build/yearly-table` with `build/insured-career` merged in or, once they're merged, from the newest `master`. Push a first commit within ten minutes, and push after each step. Tests first, then the code, then the faults one by one, each with the named test failing and passing again. Python 3.14, NumPy, pandas, pytest; no new dependency. Run your tests, those of `joined/` and those of the modules that you call, not the whole suite. Black at 79 characters, Ruff. Invented data only: no survey file, no download, no result of the project's own comparisons, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md`, `paper/` or `benchmarks/`. If the law or this page leaves two readings, take none: raise a named refusal, and list the question in the pull request. Open a draft pull request with a plain title of at most ten words and a description of at most 250 words: what it does, what it refuses, how it was tested with the numbers, what stays open, and which AI model wrote it. Leave out this page's own labels. It needs an independent review before it merges, so leave it a draft and stop when its tests pass.
