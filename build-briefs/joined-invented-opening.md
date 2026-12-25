# One made-up start in 2024 for two ways of working out benefits

## 1. What it's for

Microcosm Dynamics is PolicyEngine's open-source dynamic microsimulation model of US retirement and disability benefits. Two programs already start from the same made-up file of people for December 2024, and neither is on the main branch yet:

- **Pull request 742,** `src/populace_dynamics/from_2024/`, carries each person's monthly amounts forward from year to year. It knows no birth dates, careers or weddings.
- **Pull request 740,** `scripts/joined_run_invented/`, makes up a whole past and pays families month by month from it. It doesn't use the file's amounts.

A new run will hold the two against each other: same people, same lives, two ways to the payments. For that both have to start from one table and one past. This piece builds it. Everybody in it is made up.

## 2. What to build

`scripts/joined_run/__init__.py`, with a docstring only, and `scripts/joined_run/invented_opening.py`. It lies in `scripts/` because it's made up from end to end and because it uses `joined_run_invented`, which lies there. The tables are those of `src/populace_dynamics/joined/yearly_table.py` (branch `build/yearly-table`): its roster with the groups `STAGE_1`, and its tables `facts`, `marriages`, `past_pay` and `awards`. Months are 12 × year + month − 1 (`joined/run_calendar.py`).

**`invented_opening(households, seed, law, *, plans_through) -> InventedOpening`** (frozen): `roster`; `first_table`, exactly what #742's `invented_start` returned; `links_dropped`; `facts`; `marriages`; `past_pay`; `awards`; `left_out`. It calls `merge_opening`.

**`merge_opening(first_table, links_dropped, drawn, source_ids, *, law, seed, plans_through) -> InventedOpening`** takes what the two programs gave, so that a test can hand in shuffled rows.

**How**

1. `first_table, links_dropped = invented_start(households, seed, law)` (`from_2024/start_invented.py`). `tables = draw_invented_frame(n_households=households, seed=seed)` and `drawn = drawn_people(tables, seed)` (`joined_run_invented/opening.py`). Both draw the same file. `source_ids` comes from `person_table(tables)["source_person_id"]`.
2. **The same people:** the ids are equal, and for each id sex, weight, birth year, home and linked partner. Otherwise stop.
3. **Birth dates** are those of `drawn`: `born` is a month, the day is always the 2nd, `birth_date_drawn` is true.
4. **Marital status** is that of `first_table`. #740 counts separated people and those whose spouse is absent as divorced. The law doesn't: a spouse's benefit ends at a divorce, never at a separation (42 U.S.C. 402(b)(1)). They stay married, with their reason.
5. **Claims.** The words and months of `claim_plan`:

| Who | Plan |
|---|---|
| `worker_type` "retired_worker" | "file", 12 × `claim_age(person, seed)`. It has to agree with `first_paid_year`, or stop |
| other retirement dollars (`two_worker_amounts`, `retirement_before_62`) | "file", no month |
| 70 or over without an own amount | "never". #740 gives them a claim at 70, and then pays people whom the file doesn't |
| 62 to 69 without a retirement amount | "drawn", 12 × `claim_age(person, seed)`: from the next age to 70. For somebody disabled the plan counts only after a recovery |
| 62 by the end of `plans_through`, also if disabled now | "drawn": an age by the shares of `CLAIM_AGES`, picked by `word(seed, "claim plan", id)` modulo their sum, ages in rising order |
| everybody else | missing |

   `claim_at_fra` is true if the months equal `law.fra_months(cohort_year(birth date))`.

6. **Awards.** Each disabled worker gets a first month of benefits: `event_month(seed, "award", year, id)`, with the year `one_of(birth year + 26, 2024, seed, "award year", id)`, as in #740. Under 26 the year is 2024. A month after November 2024 becomes November 2024, because the file pays that month. `di_award_year` and `di_award_age` in `facts` come from it; #742 leaves both out.
7. **Marriages.** A row for each side. Couples with a link: the year `one_of(min(low, 2022), 2022, seed, "wedding year", a, b)`, where `low` is the year in which the younger turns 19, and the month `event_month(seed, "marriage", year, a, b)`. Former couples: only people whom `first_table` calls divorced, of 30 or over, in the order of birth month and id, two by two; the wedding as before, the divorce in `one_of(wedding year + 1, 2023, seed, "divorce year", a, b)`, its month by `event_month(seed, "divorce", …)`. `known` is true.
8. **Pay before 2025.** For each year from the one of 15 to 2024: 0 up to 21, noted "made up: no pay before 22"; from 22 on `career(seed, id, birth year, stop, 2024)` of #740, where `stop` is the year of the award or of a claim in the file; and in 2024 the file's own pay, `labor_origin` "reported", at any age. Everything else is "filled", with a note.
9. **The file's pay in dollars of 2024.** The file mixes the years 2022 to 2024. Pay of an earlier `source_year` is multiplied by `law.nawi[2024] / law.nawi[source_year]`. The rule's name, `PAY_TO_2024_BY_WAGE_INDEX`, goes into the note. `facts.earnings` and the row of 2024 hold it. `first_table` keeps the file's amount.
10. **Parents** come from `parents_at_home(drawn)`, both or none.
11. `roster = roster_from_2024(first_table, facts)`, then `check_year(roster, 2024, groups=STAGE_1)` and `check_rows` for each other table.

**`left_out`,** a data frame with `what`, `people` and `weight`, is printed by every run: married without a linked spouse; divorced without a former spouse; widowed, whose late spouse nobody knows; under 18, parents unknown; paid on somebody else's record; pay before 22 that the made-up past calls 0 in other years; pay raised from an earlier year; months moved to November 2024. #740's made-up late spouses aren't taken over: the file pays these widows and widowers, and a made-up career would pay them something else.

## 3. What it refuses

`JoinedRunError` (`joined/run_calendar.py`): `OTHER_PEOPLE`, with how many differ in what; `CLAIM_YEAR_DIFFERS`; `PLANS_TOO_SHORT` (`plans_through` before 2024); `INDEX_MISSING` for a source year.

## 4. Tests first: `tests/test_joined_invented_opening.py`

Put `scripts/` on `sys.path` as `tests/test_joined_run_loop.py` of #740 does. The law is `todays_law()` of `joined_run_invented/families.py`, `plans_through` 2027.

By hand, on `merge_opening` with six people of your own (a couple, a separated man, a divorced pair, a widow of 75 without an own amount), built without the invented file:

| Case | Right | The other program |
|---|---|---|
| Separated man of 60 | married, `separated`, no former wife | #740: divorced, and paired off |
| Widow of 75 without an own amount | "never", not claimed | #740: claimed at 70 |
| Woman born in July 1963, unpaid | "drawn", 62 to 70, `claimed` false in 2024 | #742 has no plan |
| Pay of 50,000 in a row of 2022; wages grow by 4 percent a year | 54,080 | 50,000 |
| Disabled man, award drawn for December 2024 | November 2024, counted | – |
| Disabled at 25 | an award in 2024 | #740: none |

**The invented file.** I worked these out with a prototype. Treat them as a check of your reading, and if one differs, find out who's right:

| | 60 homes, seed 10 | 400 homes, seed 5 |
|---|---|---|
| People; links dropped | 197; 0 | 1,405; 0 |
| Couples with a link | 23 | 158 |
| Married without a link: spouse absent, separated | 17, 6 | 93, 87 |
| Retired workers = plans "file"; disabled workers | 24; 2 | 262; 21 |
| Plans "drawn", "never" | 7, 3 | 43, 74 |
| Claims that fall into 2025 to 2027 | 4 | 27 |
| Divorced; without a former spouse | 8; 2 | 75; 15 |
| Under 18; parents unknown | 99; 65 | 673; 482 |
| Paid on somebody else's record | 11 | 66 |
| Rows of `past_pay` | 3,529 | 33,097 |

With seed 10, number 100006 has an award in December 1999 and number 100045 in April 2023.

Properties:

- Shuffled rows of `first_table` and `drawn` give the same tables, up to order.
- Nobody of the file is missing or new. `first_table` comes back untouched.
- For 20 seeds and 60 homes `check_year` passes, every person has at most one marriage at a time, and the two rows of each marriage agree in months and reason.

**Independent check:** `drawn_opening(seed, ten_families(), households)` of #740. Birth months and linked couples with their wedding months are the same for everybody of the file, and awards for everybody disabled of 26 or over.

| Fault to plant | Test that catches it |
|---|---|
| the two programs get different seeds | `OTHER_PEOPLE` |
| separated people become divorced | the separated man; 17 and 6 |
| a widow of 75 gets a plan at 70 | "never", 3 |
| pay stays in dollars of 2022 | 54,080 |
| each side's wedding month is drawn from its own id alone | the two rows of a marriage, and the independent check |

## 5. What it must not touch

No file of #740 or #742, and no other existing file. Nothing goes under `src/`. Don't open or edit `scripts/first_estimates_birth_evidence.py` or `tests/tier_counts.json`: the owner adds the line for the new test file before merging, and until then a GitHub check fails for that reason alone.

## 6. What stays open

- **A repair of the starting stock is on its way.** It will give claims to the month, new kinds of people (disabled on another's record, workers whose benefit the earnings test had cut) and a column `source_person_id` in #742's table. The numbers above will then change. Keep the claim's month in one function, so that the change stays small.
- **Not claimed:** weddings, careers and awards are made up and say nothing about anybody.

**How to work.** The branch needs three things: `build/yearly-table` with `build/run-calendar` under it, and the code of pull requests 740 and 742. Pull request 740 is the branch `yearly-loop-made-up-families`, 742 is `projection-2024-to-2027`. Start `build/invented-opening` from the newest `master` and merge in what isn't there yet; say in the pull request what it stands on. Push a first commit within ten minutes, and push after each step. Tests first, then the code, then the faults one by one, each with the named test failing and passing again. Python 3.14, NumPy, pandas, pytest; no new dependency. Run your tests and those of the two programs that you call, not the whole suite. Black at 79 characters, Ruff. Invented data only: no survey file, no download, no result of the project's own comparisons, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md`, `paper/` or `benchmarks/`. If this page leaves two readings, take none: raise a named refusal, and list the question in the pull request. Open a draft pull request with a plain title of at most ten words and a description of at most 250 words: what it does, what it refuses, how it was tested with the numbers, what stays open, and which AI model wrote it. Leave out this page's own labels. It needs an independent review before it merges, so leave it a draft and stop when its tests pass.
