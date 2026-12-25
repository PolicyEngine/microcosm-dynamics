# The words of the joined run's tables, and the checks of a year

## 1. What it's for

Microcosm Dynamics is PolicyEngine's open-source dynamic microsimulation model of US retirement and disability benefits. Its pieces are now joined into one run from 2024 to 2100, on made-up people first. The pieces name the same thing differently: a widow's year is `partner_died_year` in one and `widowhood_year` in another, and "missing" means "none" here and "unknown" there. This module fixes the names, the types and the meaning of an empty cell for every table that the first pieces hand on, and it checks each year of people. Five other pieces are built against it at the same time, so **the words of part 2 are the contract: don't change them.**

## 2. What to build

`src/populace_dynamics/joined/yearly_table.py`. It uses `JoinedRunError`, `month_index`, `month_reached` and `plain_int` from `joined/run_calendar.py` (branch `build/run-calendar`; start your branch from it if it isn't merged). A month is 12 × year + month − 1.

**The roster** has a row for each person alive on 31 December of `year`. Its columns come in groups. Later pieces add groups; no function changes for that. "?" marks a text that can be missing; `Int64` and `boolean` can be missing too.

| Group | Columns and types | Missing means |
|---|---|---|
| `core` | `person_id`, `year`, `birth_year`, `birth_month`, `birth_day` int64; `birth_date_drawn` bool; `age` int64; `sex` text; `weight` float64; `household_id` int64; `entry_kind` text; `source_person_id` text?; `source_year`, `support_clone_index` Int64 | the last three: born in the run, or arrived |
| `marriage` | `marital_status` text; `spouse_person_id` Int64; `no_link_reason` text?; `widowhood_year`, `late_spouse_person_id` Int64 | no spouse with a row; no reason needed; never widowed, or unknown at the start; unknown |
| `parents` | `parent_person_id`, `second_parent_person_id` Int64 | unknown |
| `disability` | `di_entitled` bool; `di_award_year`, `di_award_age`, `di_recovery_year`, `di_conversion_year` Int64; `di_converted` bool; `di_event` text | never, or unknown at the start |
| `claims` | `claim_plan` text?; `claim_age_months` Int64; `claim_at_fra` boolean; `claimed` bool; `claim_year` Int64 | nobody has asked yet, or the plan has no month |
| `pay` | `earnings` float64, dollars of `year` | – |

`STAGE_1` is the tuple of these six names. The words:

- `sex`: female, male. `entry_kind`: incumbent, maternal_birth, immigrant_cohort (as in `engine/entrant_schedule.py`). `marital_status`: never_married, married, divorced, widowed. `no_link_reason`: separated, spouse_absent, link_missing, abroad. `di_event`: `DI_EVENTS` of `engine/di_entitlement.py`.
- `claim_plan`: "file", already claimed at the start; "drawn", a planned month, past or ahead; "never", of 70 or over and unpaid at the start; "no_month_left".

**The other tables,** each with its key:

| Table | Columns | Key |
|---|---|---|
| `events` | `year` int64; `month` Int64; `kind` text; `person_id` int64; `other_person_id` Int64; `source` text | none |
| `marriages` | `person_id`, `spouse_person_id`, `start_month` int64; `end_month` Int64; `ended` text; `known` bool | person, start |
| `past_pay` | `person_id`, `year` int64; `labor` float64; `labor_origin` text; `labor_note` text? | person, year |
| `awards` | `person_id`, `award_month` int64 | person |
| `facts` | `person_id`, `birth_month`, `birth_day` int64; `birth_date_drawn` bool; `source_person_id` text?; the two parents, `di_award_year`, `di_award_age` Int64; `claim_plan` text?; `claim_age_months` Int64; `claim_at_fra` boolean; `earnings` float64 | person |
| `records` | `worker_id` int64; `basis`, `kind` text; `eligibility_year`, `eligibility_dimes` int64; `aime` Int64; `first_month`, `reduction_months`, `credit_months` int64; `first_disability_month` Int64; `insured` text | worker |
| `file_amounts` | `person_id` int64; `kind`, `role` text; `dollars` float64; `worker_id`, `care_child_person_id`, `last_month` Int64; `reason` text | person, kind |
| `places` | `worker_id`, `person_id` int64; `role` text; `reduction_months` int64; `first_month`, `care_child_person_id` Int64; `own_benefit_first` boolean | worker, person |
| `closed_rights` | `worker_id`, `person_id` int64; `relation` text | worker, person |

Their words: event `kind` birth, arrival, death, partner_death (the partner has no row; the person is the survivor), departure, wedding, divorce, award, recovery; `source` drawn, given, file; `ended` "", divorce, death; `labor_origin` reported, projected, filled, unknown; `basis` file, career; record `kind` retirement, disability, survivor; `insured` fully, currently_only, no; `file_amounts` `kind` own, survivors, dependents, and `role` worker, adult, carer, child, adult_child; `relation` spouse, former_spouse, child; a place's `role` the values of `Role` in `track_b/gross_benefits.py`. A `reason` can be any text that isn't empty.

**Functions**

- `check_rows(name, table)`: the columns are exactly these, with these types; every word is known; no key twice. Text can be "object", "str" or "string".
- `empty_rows(name) -> DataFrame`: no rows, the right types.
- `check_year(roster, year, *, groups)`: the rules below. `groups` has no default.
- `check_step(before, after, events)`: the rosters of two years in a row and the events between them.
- `roster_from_2024(table, facts) -> DataFrame`: one yearly table of the projection from 2024 (pull request 742, `from_2024/columns.py`) as a roster of `STAGE_1`. It reads its columns by name and imports nothing from there. It takes `person_id`, `year`, `birth_year`, `age`, `sex`, `weight`, `household_id`, `source_year`, `support_clone_index`, the marital columns (`partner_died_year` becomes `widowhood_year`) and the seven `di_` columns from the table, everything else from `facts`; an award's year or age that the table lacks comes from there too. `entry_kind` is "incumbent". No amount of a benefit gets in.

**When somebody has claimed.** The plan's month is `month_reached(birth date, claim_age_months)`, and `claim_year` is its year, also when it lies ahead. `claimed` is true for "file", and for "drawn" once that month has come by December, unless the person is disabled (`di_entitled`) or was converted (`di_conversion_year`): then no plan counts.

## 3. What it refuses

`JoinedRunError`. The detail names every broken rule of that round and its number of rows, never a person. `check_year` asks in three rounds, because a later rule can't be asked if an earlier one is broken:

1. `WRONG_COLUMNS` (missing, unknown, another type), then `REPEATED_PERSON`.
2. `WRONG_YEAR`; `NOT_A_BIRTH_DATE`; `WRONG_AGE` (`age` is `year` − `birth_year`, from 0 to 120); `BAD_WEIGHT` (above 0, finite); `BAD_WORD`.
3. `MARRIED_WITHOUT_LINK_OR_REASON`; `LINK_OR_REASON_OF_AN_UNMARRIED`; `LINK_AND_REASON`; `LINK_TO_SELF`; `LINK_TO_NOBODY`; `ONE_SIDED_LINK`; `WIDOWHOOD_DISAGREES` (a later year, or this year and not widowed); `DRAWN_PLAN_WITHOUT_MONTH`; `CLAIMED_DISAGREES`.

`check_step`: `WRONG_YEAR`; `EVENT_OF_ANOTHER_YEAR`; `PERSON_LOST` (gone without a death or departure); `PERSON_APPEARED` (new without a birth or arrival); `LEFT_AND_STILL_THERE`; `LEFT_TWICE`; `LEAVER_NOT_THERE`; `FIXED_FACT_CHANGED` (birth date, sex, weight, `entry_kind`, `source_person_id`, the parents); `WIDOWED_WITHOUT_A_DEATH` (neither the linked spouse died nor a `partner_death`); `DEATH_WITHOUT_A_WIDOW`; `DIVORCED_WITHOUT_AN_EVENT`; `MARRIED_WITHOUT_AN_EVENT`. `check_rows`: `WRONG_COLUMNS`, `BAD_WORD`, `REPEATED_KEY`. `roster_from_2024`: `FACTS_MISSING`.

## 4. Tests first: `tests/joined/test_yearly_table.py`

**A village,** by hand. Everybody was born on the 2nd.

| Id | Home | Born | | Status in 2024 | Plan | Weight |
|---|---|---|---|---|---|---|
| 1 | 1 | March 1950 | f | married to 2 | file, 792 | 1,234.56 |
| 2 | 1 | May 1948 | m | married to 1 | file, 744 | 1,234.56 |
| 3 | 2 | January 1955 | m | married, separated | file, 792 | 900 |
| 4 | 3 | September 1960 | f | widowed, year unknown | drawn, 780 | 500 |
| 5 | 3 | June 1990 | f | never married | none | 500 |
| 6 | 3 | October 2015 | m | never married, parent 5 | none | 500 |
| 7 | 4 | February 1962 | m | divorced; disabled since 2019 | drawn, 756 | 750 |
| 8 | 4 | December 1950 | m | divorced | never | 750 |

In 2025 number 2 dies and number 5 has a daughter, 9. Then 8 people, one birth and one death make 8 people, and both years and the step pass. By December 2025 number 4 has claimed (September 2025). Number 7 hasn't: his month was February 2025, but he's disabled.

| Change, in 2024 | Code |
|---|---|
| 1 names 3; 2 gets `link_missing` instead of a link | `ONE_SIDED_LINK` |
| 1 names 99 | `LINK_TO_NOBODY` |
| 3 loses the reason; 3 is widowed and keeps it | `MARRIED_WITHOUT_LINK_OR_REASON`; `LINK_OR_REASON_OF_AN_UNMARRIED` |
| 5 is 35 | `WRONG_AGE` |
| 4 is born in month 0; on 31 September | `NOT_A_BIRTH_DATE`, not an error from `datetime` in round 3 |
| 8 weighs 0 | `BAD_WEIGHT` |
| a column `monthly_retirement`; `person_id` as Int64 | `WRONG_COLUMNS` |
| 4 has claimed; 4 has no month; 8 "waits" | `CLAIMED_DISAGREES`; `DRAWN_PLAN_WITHOUT_MONTH`; `BAD_WORD` |
| 6 stands there twice | `REPEATED_PERSON` |

| Step to 2025 | Code |
|---|---|
| without the birth; without the death | `PERSON_APPEARED`; `PERSON_LOST` |
| 3 weighs 901 | `FIXED_FACT_CHANGED` |
| 1 is still married, `link_missing` | `DEATH_WITHOUT_A_WIDOW` |
| 3 is widowed; the same with a `partner_death` of 3 | `WIDOWED_WITHOUT_A_DEATH`; passes |
| 3 is divorced | `DIVORCED_WITHOUT_AN_EVENT` |
| 7 dies and is still there; 77 dies | `LEFT_AND_STILL_THERE`; `LEAVER_NOT_THERE` |
| 2 dies and departs | `LEFT_TWICE` |
| the events carry 2024 | `EVENT_OF_ANOTHER_YEAR` |

**`roster_from_2024`:** a table of three people by hand, with `partner_died_year` 2025 for one. Shuffled rows of either table give the same people. A person without facts: `FACTS_MISSING`.

**Independent,** with `pytest.importorskip("populace_dynamics.from_2024.families")`: the worked example of pull request 742 (`tests/from_2024/test_from_2024_worked_example.py`), 2024 to 2027, with births on 2 July and made-up facts. 24, 18, 17 and 16 people; 3, 6, 8 and 9 of them widowed; every year and every step passes. In 2026 Ines needs a `partner_death`, because her husband has no link.

Property: 300 drawn tables of up to 12 people that hold every rule pass, and each one with a single cell changed at random either passes `check_year` for a reason that the test works out itself, or stops with a code from the list.

| Fault to plant | Test that catches it |
|---|---|
| a link is checked in one direction only | 1 names 3 |
| a missing cell read as false or 0 | 4 is widowed without a year; 8 has no month |
| somebody lost without an event | without the death |
| an unknown column let through | `monthly_retirement` |
| a type that the first birth changes | the village in 2025 with `person_id` as Int64 |

## 5. What it must not touch

No existing file changes, `joined/run_calendar.py` included. The files under `src/populace_dynamics` are sealed unless they're listed in `POST_REVIEW_SOURCE_EXCLUSIONS` (`scripts/first_estimates_birth_evidence.py`). Don't open or edit that script, nor `tests/tier_counts.json`: the owner adds the lines for new files before merging, and until then two GitHub checks fail for that reason alone.

## 6. What stays open

- Later groups: `parity`, birthplace and entry, education, the earnings law's memory, a spouse abroad. They come with the pieces that write them.
- `month` in `events` is empty until the piece that draws months fills it. `check_step` doesn't ask for it.

**How to work.** Branch `build/yearly-table`, from `build/run-calendar` or, if that's merged, from the newest `master`. Push a first commit within ten minutes, and push after each step. Tests first, then the code, then the faults one by one, each with the named test failing and passing again. Python 3.14, NumPy, pandas, pytest; no new dependency. Run your tests and those of `joined/`, not the whole suite. Black at 79 characters, Ruff. Invented data only: no survey file, no download, no result of the project's own comparisons, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md`, `paper/` or `benchmarks/`. If this page leaves two readings, take none: raise a named refusal, and list the question in the pull request. Open a draft pull request with a plain title of at most ten words and a description of at most 250 words: what it does, what it refuses, how it was tested with the numbers, what stays open, and which AI model wrote it. Leave out this page's own labels. It needs an independent review before it merges, so leave it a draft and stop when its tests pass.
