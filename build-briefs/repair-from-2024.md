# For the projection from 2024: what the stock's repair asks of it, and three faults of its own

The projection's side of faults 6, 16 and 17 (with 8, 22, 34, 35 and N1), and N3, N4, N5 and 41. `from_2024/` lies in pull request 742 and isn't on the main branch yet.

## 1. What it's for

`first_table` turns the starting stock into the table of December 2024. The group `starting-stock` changes what the stock says about whose benefit it is, when it was claimed and what cut it. **The two changes have to land together:** with either one alone, `check_table` stops the first table, or the counts of the new limits never reach a reader. The three small faults are the projection's own.

This page describes the files as of 24 December; a last correction of the law in them came after it, so check each name and line first.

## 2. What to change

### In one step with `starting-stock`

**A flagged worker has no full benefit (16),** in `start_invented.py` and `columns.py`.

- New column `cut_by_earnings_test` (bool), from the stock's `limit_earnings_test`.
- For a flagged retired worker `full_benefit` **and `claim_factor`** are missing. If the factor stays, `check_table` stops: it multiplies the two.
- In `_wrong_payments`, "a full benefit that disagrees with worker_type" gets the exception: a retired worker has a full benefit exactly if the new column is false.
- The file's dollars stay and are raised each December. `new_widow` needs no change: a survivor on such a record gets `no_full_benefit`, which is counted already. That's too little, and it's named.

**Whoever is disabled on another's record (17).** The stock's new type is `disabled_on_another_record`. `first_table` translates it, so `columns.py` needs no new word:

- The disability amount moves: with reason 3 to `monthly_survivors`, role "adult"; with 5 to `monthly_survivors`, role "adult_child"; with 6 to `monthly_dependents`, role "adult_child". These roles go before the guesses of `_family_roles`.
- `worker_type` becomes "none", `di_entitled` false, `claim_state` as without an own amount. Otherwise disabled workers' chances of death and recovery go on.
- `converted` leaves these people out: a childhood disability benefit doesn't become a retirement benefit at full retirement age (FRA).
- **A trap:** `_open` refuses a married adult child with a dependent's amount who can reach 60 by the last year. That refusal is right until `pay` pays the larger of the two benefits (42 U.S.C. 402(k)(2)), but the real file will meet it. Count these people at the first read. The invented frame draws none.

**Claims at FRA (6, 34).** `_CLAIM_AGES` becomes made-up `AwardCounts` by outcome, "at FRA" among them, and `invented_start` passes `earnings_test_limits` for 2022 to 2024. `first_paid_year` is birth year + (`claim_age_months` + 6) // 12, at most 2024, because the run puts every birthday in July.

**The stock's counts (N4),** with the new ones for 16, 17, 35 and N1. `first_table` returns `stock.limits` too. `run` takes them as `stock_limits`, prints one line for each after its own list, with people and weight, and puts them into `Projection.left_out` for 2024. A limit whose count is `None` prints as "can't be counted".

**Carry four more columns** from the stock: `claimed`, `claim_year`, `claim_age_months` and `claim_at_fra` (8), and `source_person_id` from the file (22). Nothing here reads them yet. Without the first four the claiming step stops, and without the last the first table by group does.

### By themselves, now

- **N3, the printed list.** "No earnings test: a working widow of 62 is paid in full" isn't true of whoever the test had cut in 2024. New words: "There is no lump sum at a death. The earnings test isn't worked out: whoever works is paid in full, but amounts in the file that it had cut stay cut, and no full benefit is worked out from them."
- **N5, an increase given as a fraction.** `_increases` divides by 100 and stops above 20 percent, so 0.028 passes as 0.028 percent. Announced increases go by tenths (415(i)(1)(D)). Refuse a percent above 0 and below 0.1, before the division. 0 stays allowed.
- **41, made-up figures.** `run` takes `YearlyTables.invented` like the published ones. Print one line for each series with its source and standing, and keep them in `Projection`.

## 3. Tests, before the code

By hand:

| Case | Today | Right |
|---|---|---|
| 1. Born 1960, claimed at 62 on 2,000, earned 40,000 in 2024: 7,960 is left | full benefit 947.62; paid 663.33, 679.92, 698.95, 724.12 from 2024 to 2027 | full benefit and factor missing, flagged; the same payments |
| 2. She dies in 2025; her husband of 69 has no benefit | 801.33 a month | 0, `no_full_benefit`, counted (by law 1,691.25) |
| 3. Man of 55, 900 on his father's record (reasons 2 and 6), wife of 64 with 350 of her own; he dies in 2025 | he's a disabled worker; she gets 498.02 on top of 358.75 | "none", `adult_child`, 900 as a dependent; she gets 0, `partner_not_paid` |
| 4. The same man at 58, `last` 2027 | runs | `_open` stops by name |
| 5. Widow of 57, 1,000 of disability dollars, reasons 2 and 3 | disabled worker | "none", survivor, "adult", not `di_entitled` |
| 6. Man of 70, 900, reasons 2 and 6 | converted to a retired worker | a dependent's amount, no conversion |
| 7. Born March 1957, claimed at 66 and 6 months, 2,000; he dies in 2025, his widow is 60 | full benefit 2,068.97, she gets 1,516.29 | 2,000 and 1,465.75 |
| 8. An increase of 0.028; of 0; of 2.8, on 2,000 | 2,000.56; 2,000; 2,056 | stops; 2,000; 2,056 |

By hand for 3: 900 × 1.025 = 922.50, less 7.125 percent (20 of 80 months) is 856.77, less 358.75 is 498.02. For 7: 2,000 × 1.025 × 0.715.

Properties:

- For each person the four amounts of December 2024 add up to what they do today; nobody is lost, and no weight changes.
- If nobody is flagged or disabled on another's record, and each claim keeps its month, every yearly table is the same as before, apart from the new columns.
- The printed counts equal `stock.limits`, name by name.

| Fault to plant | Test that catches it |
|---|---|
| the factor stays on a flagged worker | case 1: `check_table` stops |
| the amount moves, `di_entitled` stays true | cases 3 and 5 |
| `converted` takes him too | case 6 |
| the increase is checked after the division, against 0.1 | case 8: 2.8 stops |
| a limit without a count is dropped | the third property |

## 4. What other groups change under it

- **`arrivals`:** `run_gate` will need `reserved_real_ids`. Pass every `person_id` of the file; `first_table` drops nobody.
- **`baselines`:** `deaths.py` goes on converting the table of 2000 itself. Don't take `baseline.di_rates()` there: converted twice, disabled men of 60 would die 4.4 percent too seldom.
- **`claiming`:** its step reads the first four columns and a birth date, and can replace nothing here before they're in.

## 5. What stays open

- Whether the file puts a child's amount in the parent's row (35). The first real read counts dependents' dollars of adults by reason code, and different `source_person_id`. Neither needs an amount.
- The date behind the file's ages.
- **For later joins:** births come after `copy_marriage`, in one function. When careers join, `partner_not_paid` becomes an outcome that's asked again (15), and pay after 2024 goes through `on_baseline` (12). When awards join, take `disabled_after_claim_factor` (13).

**How to work.** `repair-starting-stock.md` says how to build the two pages together, and `repair-README.md` holds.
