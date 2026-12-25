# One row for each payment, and every sum from there

## 1. What it's for

Microcosm Dynamics is PolicyEngine's open-source dynamic microsimulation model of US retirement and disability benefits. Its new run works out, for each month, what is due on each worker's record and to whom. Several books read these amounts: what the trust funds pay in a year, what a person receives, how many are refused. If each made its own sum, there'd be three answers. This piece writes one table of payments, with the weight of **the person who is paid**, and takes every sum from it. Everybody is made up for now.

Three things go wrong easily. The benefit for December is paid in January, so it belongs to the next year. Whoever dies in a year was paid in it, and is missing from the people of its last day. And a month that the rules refuse isn't a month with $0.

## 2. What to build

`src/populace_dynamics/joined/payments.py`. A month is 12 × year + month − 1. `paid_year`, `exact_weight` and `person_text` come from `joined/run_calendar.py` (#773), tables from `joined/yearly_table.py` (#774).

**It takes** `GroupYear`s of `joined/price_group.py` (branch `build/price-group`), each with one law and one calendar year of benefit months. In your tests write their tables by hand:

- `amounts`: `law` text; `benefit_month` int64; `worker_id` Int64, missing if nobody knows the worker; `person_id` int64; `record_kind` text (retirement, disability, survivor, unknown); `role` text (retired_worker, disabled_worker, a value of `Role`, or for a file amount worker, adult, carer, child, adult_child); `due_dimes` Int64; `source` text (rules, file); `reason` text?. A refused row has a `reason` and no `due_dimes`. A right that pays nothing has 0.
- `record_months`: `law` text; `worker_id`, `benefit_month` int64; `record_kind` text; `people` int64; `reason` text?. It has every month from a record's first to the last one asked, also with nobody on it.

A file amount is what a survey says that somebody was paid at the start, on a record that nobody can name. It goes on in dollars, `source` "file".

**Two new tables.** Add them to `TABLES`, `KEYS` and `WORDS` of `yearly_table.py`, and a good row of each to `ROWS` in its test, unless they're there already:

| Table | Columns | Key |
|---|---|---|
| `payments` | those of `amounts`, and `paid_year` int64; `withheld_dimes` Int64; `earnings_test` text: not_built, asked; `paid_cents` Int64; `weight` float64; `lives_here` bool | law, month, worker, person, kind, source |
| `person_money` | `law` text; `person_id`, `year` int64; `retirement`, `disability`, `survivors`, `dependents` Int64, whole dollars; `refused_months` int64 | law, person, year |

**Functions**

- `payment_rows(year, weights, *, withheld=None) -> DataFrame`: a row of `payments` for each row of `amounts`. `weights` maps a person to the weight. `paid_cents` is 100 × the whole dollars in `due_dimes` − `withheld_dimes`, rounded down **row by row** (42 U.S.C. 415(g)). Without `withheld` the earnings test isn't built: `earnings_test` says so, and `withheld_dimes` is missing, not 0. With it, a table of the same key and `withheld_dimes`, each answered row needs one, 0 included. `lives_here` is true for everybody, until people move abroad.
- `add_up(payments, by, *, unknown_kind) -> DataFrame`: one row for each value of the columns in `by`, with `cents`, `rows` (all, refused ones too), `refused_rows` and `refused_weight`. `cents` is the exact sum of weight × `paid_cents`, a `Fraction`, and missing if no row was answered. `refused_weight` adds up the weights of the refused rows, month by month. `by` can also have "fund", from `paying_fund` of #705.
- `family_months(payments, record_months, *, unknown_kind) -> tuple[FamilyMonth, ...]`: the rows of the yearly program table (#705, `yearly_program_table.py`).
- `listed_people(book, year) -> DataFrame`: `person_id`, `weight`, `lives_at_end`. Everybody alive here on some day of the year, from `Book.people` of `joined/lives_book.py`: born or arrived by December, and no death or departure before January. The dead are paid too, so no table of a year starts from the people of 31 December.
- `received(payments, listed, year, *, unknown_kind) -> DataFrame`: `person_money`, a row for each listed person and law. The own benefit goes to `retirement` or `disability` by the record's kind. All others go to `survivors` if the record's kind is survivor, else to `dependents`. Nobody without a payment is left out: they have four zeros. A part with a refused month is missing.
- `tax_not_built(money, weights) -> tuple[UnitTax, ...]`: for each person with benefits a refused unit of #705, reason `tax_not_built`. The program table wants a row on tax for each year.

**`unknown_kind`,** "retirement" or "disability", has no default. The two funds pay by the record's kind, and nobody knows that of some file amounts. The caller chooses one, and `add_up` by `record_kind` shows how much hangs on it.

**A `FamilyMonth` is one worker's record,** not a household. Households change their number and split, and the program table stops at a gap.

- `family_id` is `person_text(worker_id)`. Its months are those of `record_months`, empty ones too, with no payment and weight 0.
- A file amount is a family of its own: `file-PERSON-KIND-ROLE`, with the row's `record_kind` and `role`, and that text is its `Payment.worker_id` too. Otherwise a refused record would hold a paid row, or one worker would stand in two families.
- A refused row without a worker is a family `unknown-PERSON`.
- `FamilyMonth.weight` is the sum of the weights of the people on the record, for the refused share only. `Payment.weight` is the paid person's own, on the newest version of #705.

**Do two books agree?** The weight and the rounding come in once, in `payment_rows`. No other function multiplies by a weight of its own or rounds.

## 3. What it refuses

`JoinedRunError`, with numbers of rows and no ids: `TWO_LAWS` (a sum over two laws, unless `law` is in `by`; `family_months` with two, always), `WEIGHT_MISSING`, `BAD_WEIGHT`, `WITHHELD_MISSING`, `WITHHELD_ABOVE_DUE`, `UNKNOWN_KIND_MISSING` (another word), `NOT_A_COLUMN` in `by`, `PAID_AND_NOT_LISTED` (somebody has a row in the year and isn't listed), `AMOUNT_WITHOUT_A_RECORD_MONTH` (a row of the rules with a worker and no month of that record), `RECORD_SKIPS_A_MONTH`, `REFUSAL_DISAGREES` (a record's month is refused and one of its rows by the rules isn't, or the reverse).

## 4. Tests first: `tests/joined/test_payments.py`

**Write `test_a_year_pays_december_to_november` first, before any code, and see it fail:** it's the row 2027 below.

**Four retired people.** Their amounts are handed in, all on records of their own but Nina's second row:

| Who | Weight | A month | Dies | Last benefit |
|---|---|---|---|---|
| Mel | 2,500 | 2,000 | June 2028 | May 2028 |
| Nina, his wife | 2,500 | 800 of her own and 200 on his record; from June 2028 800 and 1,200 as his widow | February 2029 | January 2029 |
| Omar | 500 | 1,500 | 25 December 2027 | November 2027 |
| Pia | 1,000 | 1,000 | 3 January 2028 | December 2027 |

| Paid in | Benefits for | Weighted dollars |
|---|---|---|
| 2027 | December 2026 to November 2027 | 2,500 × 12 × 3,000 + 500 × 12 × 1,500 + 1,000 × 12 × 1,000 = 90,000,000 + 9,000,000 + 12,000,000 = **111,000,000** |
| 2028 | December 2027 to November 2028 | 2,500 × (6 × 2,000 + 6 × 1,000 + 6 × 2,000) + 1,000 × 1,000 = **76,000,000** |
| 2029 | December 2028 and January 2029 | 2,500 × 2 × 2,000 = **10,000,000** |

By the year of the benefit month 2027 would be 110,250,000. Without the dead of the year it would be 102,000,000: Omar's November benefit arrives in December, and no table of 31 December has him.

- `received` gives Nina for 2028: retirement 9,600, dependents 1,200, survivors 7,200.
- `listed_people`: four in 2027; Mel, Nina and Pia in 2028, Nina alone at its end; Nina in 2029, and nobody at its end.

**One rule at a time:**

| Case | Right |
|---|---|
| He weighs 1,000 and gets 2,000; she weighs 1,500 and gets 1,000 on his record | 3,500,000 a month. With his weight for both it's 3,000,000 |
| A widow of weight 500 on her late husband's record, 1,494 a month for a year | 8,964,000, and 6,000 as the year's sum of `FamilyMonth.weight` |
| the same twelve months refused | `cents` missing, `refused_rows` 12, `refused_weight` 6,000 |
| Eleven months without a right and December refused | `refused_rows` 1. An outside review found that #740 prints such a year as refused altogether |
| 504.90 of her own and 182.90 on his record | 504 + 182 = 686. Added first it would be 687 |
| Due 1,400.50, withheld 900.00; the same without the test | 500.00; 1,400.00 and `withheld_dimes` missing |
| A record with nobody on it from March to May | three `FamilyMonth`s without payments, weight 0; #705 takes the year |
| A disabled worker with 1,600 and his child with 800, weight 1, until he reaches full retirement age in March 2028 | paid in 2028: DI 3 × 2,400 = 7,200, OASI 9 × 2,400 = 21,600. The child's part goes with the record |
| A child's file amount of 400 a month, record unknown | OASI with "retirement", DI with "disability" |
| A person of weight 1,234.56 with 100 a month | 1,481,472 a year, exactly |
| The rows of two laws in one call | `TWO_LAWS`; with `by=["law"]` two sums |

**Properties,** on 200 drawn sets of up to 30 people, three years and a tenth of the months refused:

- The sum by person, by record, by fund and by role is the same `Fraction`.
- `received` times weight adds up to `add_up`, for people without a refused month.
- Shuffled rows change nothing. One more refused row never raises `cents`.

**Independent checks**

1. For 100 drawn households, price a month with `household_month_outcome` (`track_b/gross_benefits.py`). Turn the outcome into `amounts` yourself, and compare your `FamilyMonth`s with that of #705's `family_month` for the same outcome (its `person_weights` are the paid people's): the same persons, workers, kinds, cents and weights.
2. Hand 2027 of the four people to `build_yearly_program_table`, with one made-up worker for payroll and `tax_not_built` for tax. `paid_oasi` is 11,100,000,000 cents.

| Fault to plant | Test that catches it |
|---|---|
| December's benefit counts in its own year | 111,000,000 |
| the worker's weight for the wife | 3,500,000 |
| the sum starts from the people of 31 December | Omar's 9,000,000 |
| a refused month becomes 0 | twelve months refused |
| rounding after adding a person's two rows | 686 |
| the fund goes by who is paid, not by the record | the disabled worker's child |
| two laws in one sum | `TWO_LAWS` |

## 5. What it must not touch

No existing file changes but `yearly_table.py` and its test, as said. #705 stays as its owner has it. Don't open or edit `scripts/first_estimates_birth_evidence.py` or `tests/tier_counts.json`: the owner adds the lines for new files before merging, and until then two GitHub checks fail for that reason alone.

## 6. What stays open

- **Not here:** the earnings test, tax, payments abroad, the Medicare premium, and the count of beneficiaries by type each December. That count needs the payment rules' own answer, not these rows.
- `withheld` is in dimes. If the earnings test takes a finer amount, its piece says how it's rounded.

**How to work.** Branch `build/payments`, on `build/price-group` and `build/lives-book` or on `master` once they're merged, with the newest version of #705 merged in. Push a first commit within ten minutes, and push after each step. Tests first, then the code, then the faults one by one, each with the named test failing and passing again. Python 3.14, NumPy, pandas, pytest; no new dependency. Run your tests, those of `joined/` and those of #705, not the whole suite. Black at 79 characters, Ruff. Invented data only: no survey file, no download, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md`, `paper/` or `benchmarks/`. If this page leaves two readings, raise a named refusal and list the question in the pull request. Open a draft with a plain title of at most ten words and at most 250 words: what it does and refuses, how it was tested with the numbers, what stays open, and which AI model wrote it. It needs an independent review, so leave it a draft and stop when its tests pass.
