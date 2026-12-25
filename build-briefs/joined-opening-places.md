# Who is paid on whose record in December 2024

The owner has settled the main choice: the file decides who's paid at the start. Its dollars go on where no record is known (`file_dollars_go_on`), and nobody else is paid on that record while the worker lives (`nothing_beyond_the_file`).

## 1. What it's for

Microcosm Dynamics is PolicyEngine's open-source dynamic microsimulation model of US retirement and disability benefits. Its new run pays families month by month with the payment rules of `src/populace_dynamics/track_b/gross_benefits.py`: a worker's record, and the wife, husband or children who are paid on it. Everybody is made up for now.

The starting file of 2024 says what each person got, and seldom on whose record. A widow's late husband has no row. Many children's parents are unknown. This piece sorts everybody who is paid on somebody else's record into two groups. Where the payment rules give the file's amount back, the person gets a **place** on the worker's record. Where they don't, the file's dollars go on by themselves, as a **file amount.** And it writes down who the rules would pay and the file doesn't: these rights stay **closed,** so that the first year's total stays the file's.

## 2. What to build

`src/populace_dynamics/joined/opening_places.py`. The tables `records`, `file_amounts`, `places`, `closed_rights` and `marriages` have the columns of `joined/yearly_table.py` (branch `build/yearly-table`), months and percents come from `joined/run_calendar.py`. A month is 12 × year + month − 1. The benefit of the file is the one for **November 2024,** month 24,298, paid in December.

**`opening_places(first_table, roster, marriages, records, *, law, increases, tolerance, through=24298) -> OpeningPlaces`** (frozen): `places`, `file_amounts` (rows of `kind` survivors and dependents only), `closed_rights`, `counts`. `first_table` is the first table of the projection from 2024 (pull request 742, not on the main branch yet). Read its columns by name and don't import `from_2024`: `person_id`, `family_role` (the words none, adult, carer, child, adult_child), `care_child_person_id`, `spouse_person_id`, `monthly_survivors`, `monthly_dependents`. `records` comes from `joined/opening_records.py`, built at the same time as this piece; in your tests write its rows by hand. `tolerance`, in dollars a month, has no default.

**Smaller functions,** each tested by itself:

- `record_state_in(row, month, *, law, increases) -> RecordState`: a row of `records` through `applicable_cola_percents`, `WorkerRecord` and `record_state`. The payment rules want Python's own whole numbers, text ids and `Fraction`; `worker_birth_year` is `cohort_year` of the birth date.
- `amounts_on(worker_id, members, …) -> dict | str`: what each member of one record gets for the month, before whole dollars, or the reason of a refusal. It calls `household_month_outcome` with a fresh `SavingsClauseGuard(month, earlier_months_unknown=False)` for each record.
- `spouse_months(person, worker, …) -> range`: the months of reduction to try.
- `last_month_of(role, person, child, survivors) -> int | None`.

**Who is on which record**

1. All `monthly_survivors` are file amounts, reason `record_unknown`: nobody knows the late worker.
2. For `monthly_dependents` the possible workers are, for an adult or carer, the linked spouse, and for a child the known parents, if they have a row in `records`. None: `record_unknown`. Two: `two_possible_records`. An `adult_child`, or a child of 18 or over: `role_not_built`, role `adult_child`.
3. Take all members of one record together, because the family maximum ties them. Roles: adult = `SPOUSE`, carer = `SPOUSE_CHILD_IN_CARE`, child = `CHILD`.
4. A spouse's months of reduction are unknown. Try each number, and keep the one whose largest gap to the file's amounts is smallest; of two equal ones, the smaller number. The most months possible are those from the later of two months to the month of full retirement age (`law.fra_months` at `cohort_year`, by `month_reached`): her first month throughout which she is 62, and his `first_month`. The fewest are those that let her first month be November 2024 at the latest. Her first month is the month of full retirement age less the months found.
5. A spouse or carer with a record of her own gets `own_benefit` and `own_benefit_first=True`. A retirement record's own benefit is `state.worker`; for a disability record, where that's `None`, it's `OwnBenefit(OwnBenefitKind.DISABILITY, state.pia, birth_year=…)`. The rules compare it with her record, so that record stands in the same household. The rule's name is `OWN_BENEFIT_CAME_FIRST`: the file doesn't say, and the order changes the amount.
6. **If the largest gap is within the tolerance, all members get their places. Otherwise all of them become file amounts,** with `worker_id` and the reason `amount_does_not_fit`. One wrong member spoils the shares of all. If the rules refuse, their reason's text is the reason.

A place's `role` is the value of `Role` ("spouse", "spouse_child_in_care", "child"). `first_month` is known for a spouse only. `care_child_person_id` goes along for a carer.

**When a file amount ends by itself:** `last_month`

| Role | Last month |
|---|---|
| child | the month before the one in which it reaches 18 (216 months, `month_reached`) |
| carer | the month before the child in care reaches 16 (192 months). None, if by then the carer has reached 60 (survivors) or is 62 throughout a month (dependents): rule `CARER_GOES_ON_IF_OLD_ENOUGH` |
| adult, adult child | none |

Deaths and weddings end it too, but that's another piece's work.

**Closed rights:** everybody whom the family rules would put on a record of `records` in December 2024 and who has neither a place nor a file amount there. `relation` and conditions:

- `child`: a known parent has the record; never married; under 18 in December 2024.
- `spouse`: a marriage without an end; the person isn't disabled (`di_entitled`); and has either claimed (`claimed` of the roster) or has a child under 16 whose two known parents are these two.
- `former_spouse`: a marriage of at least 120 months that ended in a divorce; not married now, not disabled, and has claimed.

A right is closed also if it would pay nothing, because the own benefit is larger. It stays closed while that worker lives. Its rule's name is `NOTHING_BEYOND_THE_FILE`.

**`counts`,** a data frame with `what`, `people`, `weight`, `dollars` (a month): places by role; file amounts by kind, role and reason; closed rights by relation, without dollars; spouses with an own record first; carers who go on. Two more rules by name, listed in each result: `NO_EARLIER_MONTH_UNDER_THE_MAXIMUM` (the fresh guard) and the tolerance.

## 3. What it refuses

`JoinedRunError`: `OTHER_PEOPLE` (the ids of the tables differ); `RECORD_WITHOUT_A_ROW` (a worker of `records` isn't in the roster); `ROLE_MISSING` (dollars on another's record with a `family_role` of "none" or without one); `CARE_CHILD_MISSING`; `INCREASE_MISSING`; `BAD_TOLERANCE` (below 0, missing, a Boolean). The detail gives numbers of people, no ids. Nobody is dropped: whoever has dollars on another's record is in `places` or in `file_amounts`, exactly once for each kind.

## 4. Tests first: `tests/joined/test_opening_places.py`

The law is made up: full retirement ages of 416(l), `nawi` 2,800 × 1.04^(year − 1951), as in `todays_law()` of pull request 742 (`tests/from_2024/from_2024_figures.py`); copy it into your test. Increases are 2 percent in every December. Everybody was born on 2 July.

**One record at a time,** by hand:

| Record | On it | Right |
|---|---|---|
| Bert, born 1949, retired, eligible 2011, 1,546.60, 36 months early (2,000 in 2024) | Ada, born 1951, 700.00 | 48 months, first July 2013, gap 0. 47 months give 704.10 |
| the same | Ada, 640.00 | doesn't fit: 48 months are the most, 60 dollars too many |
| born 1950, full 2,000, on time | a wife born 1952 with an own full benefit of 700, 48 months early; 210.00 on his record | 48 months. With 36 it's 225.00, with none 300.00 |
| the same husband | a disabled wife born 1970 with a child in care, award September 2020, own full benefit 700; 300.00 on his record | 300.00 |
| born 1950, full 1,000, on time | a wife born 1952, 375.00 | 36 months. 35 give 378.40, 37 give 372.90 |
| Frank, disabled, eligible 2020, 1,478.40, average pay 2,991 (family maximum 2,400.20) | his wife in care and his child, 400.00 each | 400.10 each. With tolerance 1 two places, with 0.05 two file amounts with his id |
| the same | the child alone, 400.00 | 800.00, doesn't fit |
| born 1950, full 1,300, on time | a child, 400.00 | 649.90, doesn't fit |

For the wife with 700 of her own: half of 2,000 is 1,000, less 700 leaves 300; 30 percent off is 210.

**The worked example of pull request 742** (24 people, `tests/from_2024/test_from_2024_worked_example.py`; `pytest.importorskip("populace_dynamics.from_2024.families")`), with tolerance 1. Frank's award is September 2020, and all couples have been married since January 2000:

| Table | Right |
|---|---|
| `places` | Bert–Ada spouse 48; Frank–Fay spouse_child_in_care; Frank–Finn child |
| `file_amounts` | Gail (carer, 900, to June 2032), Gwen (June 2034), Gus (June 2032), Gabe (June 2025), Ines 650, Jo 400, Lena 800, all `record_unknown` |
| `closed_rights` | Dora–Dirk, Edna–Edgar, Edgar–Edna, each spouse |

**The invented file,** if the piece `invented_opening` (branch `build/invented-opening`) and its two programs are there, otherwise skip:

| | 60 homes, seed 10 | 400 homes, seed 5 |
|---|---|---|
| Places | 0 | 0 |
| File amounts: survivors adult, carer; children | 4, 3; 4 | 27, 9; 30 |
| With a last month; carers who go on | 7; 0 | 38; 1 |
| Closed: spouse, child, former spouse | 2, 2, 0 | 35, 7, 6 |

These come from a prototype. If one differs, find out who's right. That the made-up file has no place at all is its own weakness, so the hand cases carry the weight.

Properties:

- The dollars of `places` and `file_amounts` add up to all `monthly_survivors` and `monthly_dependents` of the file.
- Shuffled rows change nothing. A wider tolerance never makes fewer places.
- For 300 drawn couples: work out a wife's amount with the payment rules from a drawn number of months, hand it in, and the number found gives the same amount. It need not be the same number, because two can give the same dimes.

**Independent check:** closed rights against `places_at` of `scripts/joined_run_invented/price.py` (pull request 740), for the same people, marriages and records, with its question whether anything is paid (`entitled`) set to yes. In my trial 11 of 11 pairs agreed for 150 homes and 4 of 4 for 60.

| Fault to plant | Test that catches it |
|---|---|
| a widow gets a spouse's rate on a record that isn't there | Lena |
| a child of 17 counts as an adult | Gabe's last month; the closed child |
| each member is tried alone, not the family together | Frank: 800.00 for the child |
| a misfit gets the nearest place and no word | Ada with 640.00 |
| a right beyond the file is left open | Dora–Dirk |

## 5. What it must not touch

No existing file changes, those in `joined/` included. The files under `src/populace_dynamics` are sealed unless they're listed in `POST_REVIEW_SOURCE_EXCLUSIONS` (`scripts/first_estimates_birth_evidence.py`). Don't open or edit that script, nor `tests/tier_counts.json`: the owner adds the lines for new files before merging, and until then two GitHub checks fail for that reason alone.

## 6. What stays open

- **`NOTHING_BEYOND_THE_FILE` and the file's dollars** are the coordinator's to confirm. Keep each in one function and one name.
- **Not here:** what happens after December 2024 to a place, a file amount or a closed right.
- The search assumes that no reduction was ever taken back for months lost to the earnings test. The file doesn't say.

**How to work.** Branch `build/opening-places` from `build/yearly-table` or, if that's merged, from the newest `master`. Push a first commit within ten minutes, and push after each step. Tests first, then the code, then the faults one by one, each with the named test failing and passing again. Python 3.14, NumPy, pandas, pytest; no new dependency. Run your tests and the test files of the modules that you call, not the whole suite. Black at 79 characters, Ruff. Invented data only: no survey file, no download, no result of the project's own comparisons, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md`, `paper/` or `benchmarks/`. If the law or this page leaves two readings, take none: raise a named refusal, and list the question in the pull request. Open a draft pull request with a plain title of at most ten words and a description of at most 250 words: what it does, what it refuses, how it was tested with the numbers, what stays open, and which AI model wrote it. Leave out this page's own labels. It needs an independent review before it merges, so leave it a draft and stop when its tests pass.
