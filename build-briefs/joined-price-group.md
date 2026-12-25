# One group of records, all its months, under one law

## 1. What it's for

Microcosm Dynamics is PolicyEngine's open-source dynamic microsimulation model of US retirement and disability benefits. This piece turns the book of a run's lives into monthly benefits. The payment rules (`src/populace_dynamics/track_b/gross_benefits.py`) carry an amount to the next month in an object that can't be saved, so records that can share a person go through together, as a group.

Pull request 740 (`scripts/joined_run_invented/price.py`, `cover.py`) does this for whole families from their first benefit on. Bring that code into the package, cut it up by group, and start from a file's December 2024.

## 2. What to build

`src/populace_dynamics/joined/price_group.py`. A month is 12 × year + month − 1. Months and percents come from `joined/run_calendar.py` (#773), tables from `joined/yearly_table.py` (#774).

**It takes**

- `Book` of `joined/lives_book.py` (branch `build/lives-book`). In your tests write its tables by hand.
- `Opening` (frozen, yours): #774's `records`, `file_amounts`, `places` and `closed_rights` for December 2024.
- `NewRecords`, a protocol. `new(person_id, event, month) -> dict | str`, `event` "claim", "award" or "death", gives a row of `records` or a text. `not_insured` and `never_claimed_by_70` mean that nobody is on this record; any other text is a refusal. `january(row, year) -> dict | str`, asked after each December about every living worker's record, gives the next January's row.

**Functions**

- `record_groups(book) -> DataFrame`: `person_id` and `group_id`, the lowest id in the group. Join each person with everybody they were ever married to, and a child's two known parents with each other, but not with the child.
- `Lives.of(book)`: a look-up, built once, with **an index of each couple's children**. `Opening.of(opening_records, opening_places)` joins the tables of both.
- `price_group(people, lives, opening, new_records, *, law_name, law, increases, months_paid_after_recovery, last) -> Iterator[GroupYear]`: `people` are the ids of one or more groups, `increases` comes from `december_percents`, `last` is a month. A calendar year at a time, 2024 with December alone. Nothing has a default.
- `answer(outcome, reason) -> dict[tuple[int, int], Fraction] | str`: amounts by worker and person, the only way from an outcome to amounts. A reason wins over a paid outcome.
- `StandInRecords(lives, law)`, for runs without real careers: #740's `first_amount` and `stand_in_insured` on `Book.pay`, a year without a row as 0. `january` changes nothing. Any event after a recovery gives `ended_disability_period`.

**`GroupYear`** (frozen): `law`, `year` and four tables. The first three go into `TABLES`, `KEYS` and `WORDS` of `yearly_table.py`, a row of each into `ROWS` of its test, unless they're there already.

| Table | Columns | Key |
|---|---|---|
| `amounts` | `law` text; `benefit_month` int64; `worker_id` Int64; `person_id` int64; `record_kind`, `role` text; `due_dimes` Int64; `source` text; `reason` text? | law, month, worker, person, kind, source |
| `record_months` | `law` text; `worker_id`, `benefit_month` int64; `record_kind` text; `people` int64; `reason` text? | law, worker, month |
| `rules_used` | `law`, `rule` text; `person_id`, `first_month` int64 | law, rule, person |
| `records` | those of #774, as they stand in December or the last month priced | worker |

`due_dimes` comes after the family maximum and before the earnings test. A refused row has a `reason` and no amount. A right that pays nothing has a row of 0. `record_kind`: retirement, disability, survivor, unknown. `role`: retired_worker, disabled_worker, the values of `Role`, or a file amount's own role. `source`: rules, file. `record_months` has each month from a record's first, or December 2024, to `last`. With nobody on it a record keeps its last kind, and the guard is still asked, except after a recovery.

**How it works**

1. **Dates.** A claim starts in the later of `month_reached(birth date, claim_age_months)` and `first_full_month(birth date, 744)`; the plan "file" has claimed before. A disability turns into retirement in the month of full retirement age (`month_reached`, `law.fra_months` at `cohort_year`). Before that it's paid through `end_month` + `months_paid_after_recovery`, 2 by 42 U.S.C. 423(a)(1), or to the month before a death. During a disability and after a conversion no claim plan counts.
2. **Who is on which record:** #740's `places_at`, `options_for`, `adult_role`, `pick_record`, `start_of`, `reduction_months`, `record_at`, `credits_at`. `linked` finds the records that share a person this month, `household_month_outcome` prices them, with one `SavingsClauseGuard` a record. `protection_unknown` stays.
3. **The start.** December 2024 has the file's records and places, a disabled spouse's too. A spouse's months count as reduced from `first_month` on; `own_benefit_first` only says that the person has a record too. A record with `basis` "file" has all its credits at once.
4. **New records** are asked for once at each claim, award, or death of a worker without a record; whoever has recovered counts as without one. They start in their `first_month`, which can lie later. `insured` "currently_only" pays children, mothers and fathers alone.
5. **File amounts,** dollars for November 2024, go on beside the rules. Each December raises them exactly; only `due_dimes` is cut to the dime. They end with `last_month` or the month before the person's death. Their `record_kind`: survivors "survivor"; dependents that of a known worker; own "retirement" for `retirement_before_62` and `cut_by_earnings_test`, "disability" for `disabled_before_july_1980`; else "unknown". An own one's worker is the person.

**Rules by name:** constants, whose text is the name in small letters; `rules_used` has whom they touched. `MONTHS_PAID_AFTER_RECOVERY` is one, and these:

| Rule | What it says |
|---|---|
| `NOTHING_BEYOND_THE_FILE` | a right in `closed_rights` is skipped while that worker lives. So is a spouse's or former spouse's right that no table has in December 2024, if the plan is "never" or a disability had turned into retirement |
| `WIDOW_CLAIMS_AT_ONCE` | a survivor's benefit starts with the death or with 60, if later |
| `NEVER_MEANS_NO_OWN_BENEFIT` | the plan "never" counts as a claim of a spouse's benefit |
| `OWN_BENEFIT_FIRST_OFF_THE_FILE_AMOUNT` | an own benefit that starts after 2024 comes off the file amount, down to 0 |
| `ENDED_BENEFIT_BACK_ONTO_THE_FILE_AMOUNT` | after a recovery the last own amount, raised since, is added to it. But a survivor's amount of an adult under 60 ends |
| `FILE_AMOUNT_ENDS_WITH_THE_WORKER` | a dependent's amount ends with the last month of a known worker or of the spouse |
| `LARGER_AMOUNT_ALONE` | of a survivor's or dependent's file amount and a new place on another's record only the larger is paid (402(k)(2)), chosen in the first month |

## 3. What it refuses

**A month,** by a `reason`: the payment rules' own; #740's `former_spouse_record_would_change` and `savings_clause_history_unknown`; for reasons 2 to 7 of `cover.py` `disabled_on_another_record`, `stepchild`, `married_briefly`, `divorced_worker_unpaid`, `two_former_spouses`, `married_again_after_60` (not reason 1, about a first amount); and `own_file_amount`, a new place beside an own file amount. From the first month in which one holds, everybody on the linked records is refused to the end. A right that stood in December 2024 isn't asked about.

Only the places on a record without an amount are refused with the text of `NewRecords`; with `late_worker_without_record`, if the late worker's own benefit was a file amount; and with `late_partner_unknown`, for a survivor of 60 or over after a `partner_death`, `worker_id` missing. If the worker of a record that pays is refused an award, everybody on it is refused from the award month on. A refused record keeps its `record_months`, with the reason.

**A run,** by `JoinedRunError`: `RIGHT_BEYOND_THE_OPENING` (any other right in December 2024 that no table has), `PLACE_WITHOUT_A_RECORD`, `HALF_A_GROUP` (`people` split one), `INCREASE_MISSING`, `DEPARTURE_NOT_BUILT`, `WEDDING_WITH_A_FILE_AMOUNT`.

## 4. Tests first: `tests/joined/test_price_group.py`

The law is made up: full retirement ages of 416(l), a wage index of 86,928 from 1978 on and 9,779.44 in 1977. Unless said, there are no increases, everybody is born on the 2nd, and nobody married within a year. "Full" is the full benefit, from a small `NewRecords` of your own. **Write `test_a_couple_from_claim_to_widowhood`, the first row, before any code, and see it fail.**

| Case | Right, a month |
|---|---|
| Both born April 1965, full 2,000 and 720, both claim at 62; he dies in September 2038 | April 2027 to August 2038: he 1,400; she 504, and (1,000 − 720) × 65% = 182 on his record. Then 504 and 1,146: he claimed early, so 82.5% of 2,000, 1,650, is her limit |
| Father, full 2,000, dies unclaimed in May 2030; mother born August 1986; children March 2014, September 2017, June 2021 | maximum 3,000: 750 each for four; from March 2032 1,000 each; from September 2035 1,500 each; from June 2037 the child's 1,500; from June 2039 86 months with nobody; from August 2046 her 2,000 × 71.5% = 1,430 |
| Born February 1962, full 2,000, claims in August 2029 | 2,000 to December 2029, then 2,080 |
| Born January 1965, full 2,000, claims in January 2027. An award for March 2029 is refused | 1,400 to February 2029, then refused, `award_after_early_claim` |
| She, 72, unpaid, plan "never"; he, born April 1959, full 2,000, claims at full age, February 2026 | from then on 1,000 |
| A man, full 2,000, and two former wives of 11 years each, all born January 1965, claim in January 2032; his wife, born January 1980; their child, January 2022. He dies in July 2035 | 2,000; former wives 1,000 each, outside the maximum; wife and child 500 each; 5,000 on one record. From July 2035 2,000, 2,000, 1,500, 1,500 |

**From the file:**

| Case | Right |
|---|---|
| Born June 1980, disabled, paid since March 2022, full 1,600, average pay 2,100; places for his wife in care and a child born 2015. The disability ends in April 2027; he dies in May 2030 | 1,600 and (1,785 − 1,600) ÷ 2 = 92.50 each, through June 2027. Then nobody. From May 2030 wife and child are refused, `ended_disability_period` |
| A widow born March 1963 has 900, record unknown. Increases of 2.5 and 2.8 percent in 2024 and 2025. She claims in March 2026, full 389.20 | 922.50; from December 2025 948.30; from March 2026 400.00 × 75% = 300.00 of her own and 948.33 − 300 = 648.30 |
| A widow born March 1964 has 900, record unknown, and 400 for her own disability, which ends in April 2027 | both through June 2027, then 1,300. Born March 1972: then nothing |
| She, 72, has file amounts of 1,200 as a survivor and 700 on her husband's record. He, full 1,600, dies in May 2025 | 1,600 alone, not 1,900. If his is 1,000: 1,200 alone |
| A child of 10 has 400, record unknown. The father, full 1,600, dies unclaimed in May 2025 | 1,200 alone, not 1,600. If he claims then: 800 alone |
| He has 2,000; she, born 1955, 500 of her own and a closed right. He dies in June 2026 | nothing on his record until then, then 1,500 |
| The same, but she, born 1952, is unpaid, plan "never", in no table | then 2,000 |

**An outside review found that #740 pays such families wrongly.** The repair is being built, so take its newest version:

| Case | Right |
|---|---|
| Married 2010 to 2016, child born January 2012; he, full 1,600, dies in January 2025; she turns 60 in February | 1,200 each through December 2027, then the child alone through December 2029 |
| She, born January 1960, first marries in February 2020; he, full 1,600.80, dies in January 2025; she marries again in March | 1,486.70 twice, then refused, `married_again_after_60`; not 0 |
| Two former husbands, over ten years each: full 1,600.80, dead since January 2025, with a child born 2011; full 1,625.90, dead in January 2026, when she turns 60 | refused from January 2026, `two_former_spouses`: the later record gives 1,162, the law 1,200 on the first |
| Both born January 1963, married January 1990 to January 1996 and January 1997 to January 2003; both claim in January 2025, his full 1,600 | 800 × 65% = 520: a wedding by the calendar year after the divorce joins the two marriages, gap included |

**Each other reason** once, with a family from #740's tests, `own_file_amount` with your own.

**Properties,** on 200 drawn groups: shuffled tables change nothing; two groups priced apart and together give the same rows.

**Independent check:** the eleven families of #740 from January 2025 to December 2034, with an `Opening` made from what `follow` gives for December 2024: each row in whole dollars and each refusal equals `price`'s.

| Fault to plant | Test that catches it |
|---|---|
| one guard for two records | the first couple |
| a refused month keeps its amount | the two former husbands |
| former wives left out of the group | 5,000 on one record |
| a birthday opens a closed right | nothing on his record |
| January's credits count a month late | 2,080 |
| nobody asks about a recovered worker's death | May 2030 |
| the file's amount and the new one are added | 1,600 alone |

## 5. What it must not touch

No existing file but `yearly_table.py` and its test. `src/` can't import from `scripts/`: copy, and name the source. Don't open or edit `scripts/first_estimates_birth_evidence.py` or `tests/tier_counts.json`: the owner does that, and until then two GitHub checks fail.

## 6. What stays open

The earnings test, the law's own rules for insured status, a second disability, disabled widows, adult children, payments abroad, whole dollars.

**How to work.** Branch `build/price-group` on `build/yearly-table` and `build/lives-book`, or on `master` once they're merged; merge #740 in for the comparison. Push within ten minutes, then after each step. Tests first, then the code, then the faults one by one, each with the named test failing and passing again. No new dependency. Run your tests and those of `joined/`, not the whole suite. Black at 79 characters, Ruff. Invented data only: no survey file, no download, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md`, `paper/` or `benchmarks/`. If two readings are left, raise a named refusal and list the question in the pull request. Open a draft for an independent review, with a plain title of at most ten words and at most 250 words: what it does and refuses, how it was tested with the numbers, what stays open, which AI model wrote it. Stop when its tests pass.
