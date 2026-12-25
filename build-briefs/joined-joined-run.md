# The first joined run: one start, two books, two laws

## 1. What it's for

Microcosm Dynamics is PolicyEngine's open-source dynamic microsimulation model of US retirement and disability benefits. This piece runs its parts together for the first time, on made-up people, from December 2024 to 2027.

It pays the same people twice. **The older book** is the projection from 2024 (pull request 742, `src/populace_dynamics/from_2024/`): each person's monthly amount goes from one December to the next, by whole years. **The new book** pays by the month, from workers' records. Where the two differ, the run has to work out why, and how much. Then it pays the new book under a second law with lower increases, and shows who loses what.

## 2. What to build

`scripts/joined_run/run.py` and `second_book.py`, and `src/populace_dynamics/joined/two_laws.py`. A month is 12 × year + month − 1.

**In `run.py`**

- `run_lives(start, law, figures, *, seed, last) -> LivesRun` (frozen: `start`, `projection`, `rosters`, `book`). `start` is an `InventedOpening`. Its `first_table` goes through #742's `run`; each yearly table becomes a roster with `roster_from_2024(table, start.facts)`; and `EventBook`, started with `groups=STAGE_1`, takes each year's `events_from_2024` before it closes the year. `figures` holds what `run` wants besides: `tables`, `di_rates` and the five steps.
- `open_money(lives, law, increases, tolerance) -> Opening`: `opening_records` and `opening_places`, **once, under today's law.**
- `run_money(lives, opening, reform) -> MoneyRun` (frozen: `reform`, `payments`, `record_months`, `rules_used`, `person_money`, `book_digest`): `price_group` for one group of `record_groups` after the other, with `StandInRecords`, then `payment_rows`.
- `check_run(lives, raw, today, again, lower, compared) -> DataFrame`: part 4. `raw` is the invented file, as #740's `drawn_people(draw_invented_frame(…), seed)` gives it; a test hands in its own.
- `main`: `--households 2000 --seed 1 --last 2027 --out FOLDER`. It prints `INVENTED DATA, NOT A RESULT`, what's left out (`start.left_out`, #742's `LEFT_OUT`, part 7), the counts of `rules_used`, refused months by reason with weight, the share of file amounts, the differences by reason, the groups by year of birth, and each check. `--out` writes the tables as CSV, that heading first. A failed check ends it with code 1.

**Law and figures.** `todays_law()` and `increases()` of `scripts/joined_run_invented/families.py` (#740), because the made-up careers follow those wages. The increases of December 2024 to 2026 come from #742's `YearlyTables.published`: 2.5, 2.8 and 3.6 percent. Both books get the same, through `december_percents`. Recoveries come from `load_di_entitlement_rates()`.

**Months:** December 2024 to **November** of the last year. They make up the payments of 2025 to `last`, and nobody knows the increase of December 2027.

**Choices,** printed with each table: `unknown_kind="retirement"`, `months_paid_after_recovery=2`, `tolerance` one dollar.

**In `two_laws.py`**

- `Reform(name, law, increases)`, frozen; today's law is one too. For now it can only change increases, from December 2025 on. `lower_increases(today, name, *, points, first) -> Reform`.
- `compare_people(one, other, book) -> Compared` (frozen): `people` with `person_id`, `year`, `weight`, `dollars_one`, `dollars_other`, `difference`, `cause` ("increase" or ""), and `only_one`: whoever just one law answers, with `law`, dollars and `reason`.
- `by_birth_group(compared, book)`: for each ten years of birth and each year people, weight, weighted dollars under both laws, and the loss in percent.

`WORK_HELD_FIXED` stands on each: everybody works, claims and dies as under today's law.

## 3. The two books against each other

`compare_with_2024(lives, opening, today) -> DataFrame` in `second_book.py` has a row for each November and everybody in #742's table of that December, or dead in that December. #742's December amount, the sum of its four `monthly_…` columns, is the benefit for November. The new one is the person's `paid_cents` for November.

**Without a reason** #742's amount lies above the new one by 0 to the limit. **With one,** the reason's own amount takes #742's place. It's worked out from the book, `first_table`, `opening` and the float formulas of `ss/benefits.py`, and **never from `price_group`.** F is the worker's full benefit in that November: the record's dimes, `raised`; for a claim or death after 2024 `pia(aime(…))` on `Book.pay`, with `aime` of `statutory_aime.py`, raised since the year of eligibility. Whoever `stand_in_insured` (#740) turns down, or has the plan "never", gives no record.

| Reason | Holds for | Its amount |
|---|---|---|
| `claim_after_2024` | whoever's planned month has come, if not disabled, and everybody on that worker's record | own: F less `early_reduction`, or with `delayed_credit` for months before January; a file amount goes down by it. Spouses, former ones too: `spousal_benefit`. A child, a parent with a child in care: F ÷ 2 |
| `worker_never_claimed` | survivors of a husband or wife who died after 2024 unpaid | `widow_benefit`, with the credits up to the death |
| `child_of_a_dead_worker` | a known parent died after 2024 | ¾ F |
| `child_in_care` | carers, and survivors with a child of both under 16 | ¾ F, from 60 on `widow_benefit` if larger; a file amount until its `last_month`, then 0 |
| `former_spouse` | divorced after ten years or more; the worker died after 2024 | `widow_benefit` |
| `adult_child` | a disabled child who turned 18 after 2024 | nothing from others |
| `age_in_whole_years` | new survivors whose months to full age differ if counted from the birth date and from 12 × #742's `age`; whoever turns 16, 18 or 60 in December | `widow_benefit` with the age in the benefit's first month. For the birthday: last November's amount, raised; 0 before 60 |
| `recovery` | whoever has recovered, everybody on that record, children in that home | last November's, raised, through the second month after `end_month`; then nothing from that record. A child's file amount on an unknown record goes on; a survivor's of an adult under 60 ends |
| `death_in_december` | the dead, their widow or widower | last November's, raised |

- `widow_benefit` gets the survivor's own `survivor_reduction_period_months`, as in #742's `new_widow`, and counts for what lies above an own benefit.
- A survivor's or dependent's file amount without a `worker_id` is never added to a reason's amount from another's record: the larger of the two counts.
- If two or more people besides the worker are on a record, scale them to `RecordState.family_maximum`. If one of these has an own benefit too, don't compare, and count them: `maximum_and_own_benefit`.
- If two reasons hold, the row names both, and one amount takes in both.

The list is closed. **A reason counts only if its condition holds in the book and its amount fits.** Anything else stops the run. Refused months have a table of their own.

**The limit** adds up over the person's rows: `most_below` (`opening_records.py`) for an own record of the file; one dollar for a file amount; 1.30 for any other row, and `most_below` of the worker's record with factor 1 on top, if it's #742's amount that has to hold.

## 4. The checks

Each names its two sides, never from the same table, and has a test in which it has to fail.

| Check | Holds | Broken in the test by |
|---|---|---|
| `same_start` | the raw invented file, #742's first table and the first roster: ids, sex, birth year, weight, home, partner | a weight, 1 more |
| `people_add_up` | people and weight = the year before less the book's deaths | somebody gone in 2026 |
| `book_gives_back` | book and rosters | a birth month |
| `differences_have_amounts` | part 3 | the widow with 2,000 |
| `amounts_change_with_events` | `due_dimes` differ from last month's only in December, in January after a late claim, or when somebody of the group is born, dies, claims, loses a benefit, or turns 16, 18, 60, 62 or full age | 10 dollars more in one August |
| `month_of_death` | nobody is paid for it or later | a row for the dead |
| `two_sums` | `add_up` by year; `received` times weight; people with a refused month left out of both | one row less |
| `same_law_twice` | today's payments and those of a second copy of that law, byte for byte but for `law` | one dime |
| `lower_increases` | the two laws in part 5 | 1 percent off one row |
| `refused_share` | at most a tenth of the paid weight | a fifth refused |

## 5. Tests first: `tests/test_joined_run_two_books.py`, `tests/joined/test_two_laws.py`

**Write `test_five_people_in_payment` first and see it fail.** Hand in a first table of your own, in the form of #742's `families.py`. Increases: 0 through 2022, 20 percent in December 2023, then 0, 5, 0. The 20 is a trap: the amounts hold it already.

| | Born | Paid since | Full | November 2024 |
|---|---|---|---|---|
| Rosa | 2 May 1948 | May 2011, retired | 1,500 | 1,200 |
| Sam | 2 February 1952 | August 2020, retired | 2,500 | 3,000 |
| Tess | 2 July 1946 | widow, record unknown | – | 1,400 |
| Uri | 2 October 1978 | March 2017, disabled | 1,000 | 1,000 |
| Vera | 2 April 1961 | April 2024, retired | 800 | 600 |

Together 7,200 a month to November 2025, then 1,260 + 3,150 + 1,470 + 1,050 + 630 = 7,560. **Due** for the months of 2025: 11 × 7,200 + 7,560 = **86,760. Paid** in 2025: 12 × 7,200 = 86,400; in 2026 and 2027 90,720 each. Both books agree, without a reason.

**Twenty people without benefits,** deaths from a list. Couples 1–2, 3–4, 5–6, 7–8, 9–10, 11–12, 17–18; 13 and 14 divorced; 15 widowed in 2018; 16 single; 19 and 20 children of 17 and 18. In 2025 die 4 and 6; in 2026 1, 3, 9, 10, 11, 13, 16 and 17.

| December | People | Married | Widowed | Divorced | Never married |
|---|---|---|---|---|---|
| 2024 | 20 | 14 | 1 | 2 | 3 |
| 2025 | 18 | 10 | 3 | 2 | 3 |
| 2026, 2027 | 10 | 2 | 5 | 1 | 2 |

**Differences** in November 2025, increases 0, everybody born on the 2nd. Wages are flat: an index of 86,928 from 1978 on, 9,779.44 in 1977. So 40,200 a year from 22 on is an average of 3,350 and a full benefit of 0.9 × 1,600 + 0.32 × 1,750 = 2,000.

| Case | #742 | New | Reason |
|---|---|---|---|
| He has 2,000 and dies in February; she, born October 1963, has nothing | 12 × 62 months: 2,000 × (1 − 0.285 × 60 ÷ 84) = 1,592.86 | 736 months: 2,000 × (1 − 0.285 × 68 ÷ 84) = 1,538.57, paid 1,538 | `age_in_whole_years` |
| He claimed at 62, full 2,000, and dies in June; she's 72 with 300 of her own | 1,650 | 300 + 1,350. If the new book has 2,000, the run stops | none |
| Disabled, 1,600, to September; to August | 0; 0 | 1,600; 0 | `recovery`; none |
| He, born September 1963, 40,200 a year, plans 62; his wife is 70, unpaid, plan "never" | 0; 0 | 1,400; 1,000 | `claim_after_2024` |
| He, born June 1961, 40,200 a year, unpaid, dies in July; she's 72 | 0 | 2,000 | `worker_never_claimed` |
| A child of 10 has 400, record unknown; the father, full 1,600, dies in May | 400 | 1,200, not 1,600 | `child_of_a_dead_worker` |
| Divorced after 12 years, she's 70 with 500; he, full 2,000, dies in May | 500 | 500 + 1,500 | `former_spouse` |
| He has 1,500 and dies in December; she's 70 with 800 | no row; 1,500 | 1,500; 800 | `death_in_december` |
| She's 72 with 1,200 as a widow and 700 on her second husband's record; he, full 1,600, dies in May | 1,600 | 1,600 | none |

An outside review found 1,900 in #742 for the last case. If your branch still has it, the run has to stop there.

**Two laws,** increases 2.5, 2.8, 3.6 against 2.5, 1.8, 2.6, for somebody at full age with 1,600.00 before December 2024:

| Paid in | Today | Lower | Less |
|---|---|---|---|
| 2025 | 12 × 1,640 = 19,680 | the same | 0 |
| 2026 | 1,640 × 1.028 = 1,685.92, so 12 × 1,685 = 20,220 | 1,640 × 1.018 = 1,669.52, so 12 × 1,669 = 20,028 | 192 |
| 2027 | 1,685.90 × 1.036 = 1,746.59, so 20,952 | 1,669.50 × 1.026 = 1,712.91, so 20,544 | 408 |

For December 2025 to November 2026 each `due_dimes` is today's × 1.018 ÷ 1.028, less than 60 cents off, if every full benefit behind the row dates from 2025 or before. If none does, both are equal. Rows with one of each are counted. Nobody unpaid gets a row.

**Properties,** for five seeds and 60 homes: every check passes; shuffled rows of the start change no byte; a death's month in the book is `drawn_month` of the run's seed.

| Fault to plant | Test that catches it |
|---|---|
| somebody drops out before the comparison | as many rows as #742's table and December's dead |
| a reason counts without its amount | the widow with 2,000 |
| `same_start` compares the roster with itself | the weight |
| the seed doesn't reach `EventBook` | a death's month |
| the second law is paid on another book | `OTHER_BOOK` |
| the lower increase starts in December 2024 | 1,640 |

## 6. What it refuses

`JoinedRunError`: `DIFFERENCE_WITHOUT_AMOUNT`; `BOOK_CHANGED`; `OTHER_BOOK` and `SAME_NAME` (`compare_people`); `LAW_NOT_BUILT` (other parameters than increases); `PAST_CHANGED` (an increase before December 2025); `INCREASE_BELOW_ZERO`. Yearly tables show the known dollars and beside them the refused months.

## 7. What it leaves out, and what comes first

The run prints this too: no earnings test, new awards, births, weddings, divorces, arrivals or departures; insured status by a stand-in; pay as in 2024; the file's dollars where nobody can name the record; no payroll, tax or trust funds.

**Before it:** #773, #774, the branches `build/invented-opening`, `build/opening-records`, `build/opening-places`, `build/lives-book`, `build/price-group` and `build/payments`, and the newest versions of #740, #742 and #705.

**How to work.** Branch `build/joined-run`, on `build/payments` with the others merged in. Push within ten minutes, then after each step. Tests first, then the code, then the faults one by one, each with the named test failing and passing again. No new dependency. Run your tests and those of `joined/`, not the whole suite; tests use at most 60 homes. Black at 79 characters, Ruff. No existing file changes. Don't open or edit `scripts/first_estimates_birth_evidence.py` or `tests/tier_counts.json`: the owner does that, and until then two GitHub checks fail. Invented data only: no survey file, no download, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md`, `paper/` or `benchmarks/`. If this page leaves two readings, raise a named refusal and list the question in the pull request. Open a draft for an independent review, with a plain title of at most ten words and at most 250 words: what it does and refuses, how it was tested with the numbers, what stays open, which AI model wrote it. Stop when its tests pass.
