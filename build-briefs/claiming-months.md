# Claiming months, and how they move with the full retirement age

## 1. What it's for

Today the model draws a whole claiming age that no law changes (`claiming.py`, `engine/claiming.py`). Three modules, built in this order, add: (1) a claiming month under present law, with the pile of claims at full retirement age (FRA) at each person's own FRA; (2) the month under another FRA; (3) the tests that Social Security's table 6.B5.1 allows. Only a run that asks for them uses them.

**Months of age** count from the month in which somebody attains age 0, the day before the birthday (20 CFR 404.2(c)(4)). 744 is 62 and 840 is 70. The first month with a benefit is 744 for births on the 2nd of a month and 745 for all others (42 U.S.C. 402(a): a full month at 62).

**Beside `monthly_claiming.py`, not on it.** Another pull request adds that module. It takes shares by whole age, which hide the pile, and draws month by month, where a reform needs one person's month under two laws. Don't import it; `for_claim_chances` gives it our shares in its form.

## 2. What to build

Modules go in `src/populace_dynamics/`. Shares are `Fraction`s; months, ids and seeds are ints; results are frozen.

**Piece 1, `claim_months.py`**

- `fra_birth_year(birth_date)`: births on 1 January count with the year before. `SSAParameters.fra_months` in `ss/params.py` then gives the FRA.
- `quiet_months(raw, month_weights, *, first_age, source) -> ClaimMonths` (`shares` by month, `fra`, `first_age`, `source`, `labels`). `raw` is `load_claim_age_reference(path).row(sex, year)["raw"]` of `claiming.py`, for a year from 2009 to 2020, when people reached 66 with an FRA of 66. Read each number as `Fraction(str(x))`, leave out `disability_conversion`, and divide by the sum of the rest. `age66_at_fra`, the pile, stands in month 792 and `age70plus` in 840. `age67_69` splits evenly over three ages. `month_weights` maps 62 to 65 and 67 to 69 to twelve fractions, and 66 to eleven (793 to 803). The table can't choose them, so offer `EVEN_12` and `EVEN_11` but no default. If `first_age` is 745, month 744's share moves there.
- `at_own_fra(months, fra)`: takes the pile, and nothing else, out of month 792 and adds it to month `fra` (792, 794, … or 804). At 804 the label is `PILE_AT_67_ASSUMED`: nobody born from 1960 had reached 66 by 2025.
- `draw_word(person_id, seed, use)`: SHA-256 of the ASCII text `populace_dynamics.claim_response.v1|<seed>|<person_id>|<use>`, first eight bytes, big-endian; `use` is `month` or `move`. `draw_month(months, word)`: the first month whose running total exceeds `word / 2**64`.
- `for_claim_chances(months)`: each age's share from 62 to 70, and twelve weights for 62 to 69.

**Piece 2, `claim_response.py`**

- `Law(fra, first_age)` and `RunShares(before=0, at_fra=0, after=0, spread_rest=False)`. The default moves nobody. Offer `LOW` (0, ¾, 0, `True`), `PILE_ONLY` (0, 1, 0) and `HIGH` (½, 1, 1).
- `move_month(month, *, now, reform, run, word) -> Move` (`month`, `group`, `labels`):
  1. The group goes by the FRA of `now`: `AGE_62` (to 755), `BEFORE` (756 to the month before the FRA), `AT_FRA`, `AFTER` (the next eleven months), `LATER`. `AGE_62` and `LATER` never move.
  2. If the FRA is the same, the month stays in every run: label `CLAIMS_HELD_FIXED`.
  3. If `word / 2**64` is below the group's share `s`, add the change of the FRA; never go past 840.
  4. With `spread_rest`, others in `AT_FRA` go to `now.first_age + floor((word/2**64 - s) / (1 - s) * (now.fra - now.first_age))`: evenly over the months before the old FRA.
  5. Raise a month below `reform.first_age` to it: label `RAISED_TO_FIRST_AGE`.

  Label `OUTSIDE_PAST` a reform FRA above 804 or below today's, and `COUPLES_CHOOSE_ALONE` every result.
- `mean_months_added(months, *, now, reform, run)`: the exact mean, with rule 4's months equally likely.

**Piece 3, `claim_table_tests.py`**

`table_tests(reference)` reads `data/external/ssa_claim_ages_2026supplement.json` (SHA-256 1721f82ae6bc865a…). Use `.row()` here too: `claim_age_distribution` silently gives 2022 for later years. A count is `number_thousands` times a share. For each sex:

- **Pile kept:** the pile's count in 2021 over 2020, divided by the same ratio for disability conversions, which by law happen at the FRA. The same for 2003 over 2002 (`age65_at_fra`), and there also divided by 10/12.
- **Test 1, place:** a least-squares line of `age66_before_fra` in 2021 to 2025 on 23, 43, 63, 83 and 103 (how many pairs of birth month and month of age lie there each year). At zero it must be under 0.5.
- **Test 2, false age:** claims at 63 in year *y*+1 over these plus claims at 62 in *y*. From *y* = 2021 to 2022 it rises under 2 points.
- **Test 3, across the rises:** the two piles kept (conversions) differ by at most 0.10. It fails; report that.
- **Revisions:** by year, the largest change of a share and of a count from the 2023 to the 2026 file.

## 3. What it refuses

`ClaimMonthError(ValueError)` with a `code`: `ROW_NOT_QUIET` (no `age66_at_fra`, or a number in `age65_at_fra`, `age65_after_fra` or `age66_before_fra`), `BAD_SHARE`, `BAD_WEIGHTS`, `BAD_FIRST_AGE` (`now`: 744 or 745), `NOT_PRESENT_LAW` (in `at_own_fra`), `FRA_AT_70` (840 or more: the named ages merge), `FRA_TOO_EARLY` (756 or less), `BAD_MONTH`, `BAD_WORD`, `BAD_RUN`, `YEAR_MISSING`.

## 4. Tests, before the code

By hand (cases 2 to 4: men, 2020, even weights, `first_age` 745, seed 1):

1. Births on 1 and 2 January 1960 count as 1959 and 1960.
2. The rest adds up to 83.6. Months 745, 746, 792, 793, 804 and 840 hold 235/5016, 235/10032, 195/836, 25/4598, 35/15048 and 61/836. With the FRA at 804, month 792 holds 0 and 804 holds 3545/15048; with 798, month 798 holds 2195/9196. `for_claim_chances` at 804 gives age 67 a share of 655/2508 and the weights 709/786 and eleven times 7/786.
3. Person 1's words are 17714009037578705057 (`month`) and 2523640005802135376 (`move`). With the FRA going from 804 to 816, persons 2 (now 747), 3 (780), 4 (804), 5 (804) and 32 (813) claim at 747, 780, 816, 764 and 813 in `LOW`; at 747, 780, 816, 816 and 813 in `PILE_ONLY`; at 747, 792, 816, 816 and 825 in `HIGH`.
4. Mean months added by that change: 3545/10032, 3545/1254 and 2135/418 (0.35, 2.83, 5.11). Women: 3125/10092, 6250/2523 and 3964/841.
5. Men, then women: pile kept 0.936 and 0.944 in 2021, 0.784 and 0.741 in 2003 (0.852 and 0.831 by 10/12); test 1 gives -0.14 and -0.16, test 2 gives 0.42 and 0.83 points.

Properties:

- Added up by the table's columns, the months give back all 24 quiet rows exactly, with either first age.
- With the same law twice, months 745 to 840 stay in every run, for the words `0`, `2**63` and `2**64 - 1`.
- Persons 1 to 2,000 fall 545, 663, 471, 45 and 276 to the five groups, and `HIGH` moves 319 of the 663. The mean of their moves lies within four standard errors of case 4.

Faults that a named test must catch: counting conversions or moving all of age 66 (case 2); one word for both uses (it moves 456 of the 663); `LOW` spreading people under an unchanged law; groups by age and not by the person's own FRA (800 is `BEFORE` at 804 but `AFTER` at 792); a row read through `claim_age_distribution` (case 5).

## 5. What it must not touch

Existing files stay as they are, and nothing in `engine/` imports the new modules. The owner adds these to `POST_REVIEW_SOURCE_EXCLUSIONS` in `scripts/first_estimates_birth_evidence.py` and the tests to `tests/tier_counts.json`; until then two checks fail for that reason alone.

## 6. What stays open

The month weights, and which quiet row stands for later births. All three runs start from `at_own_fra`. Whether people respond this way is for a later survey test. Widows' own FRA and responses to credits or cuts are left out.

**How to work.** Branch from `master`. One pull request holds all three modules, with at least one commit for each. Python 3.14, pytest, Black at 79 characters, Ruff, no new dependency. Run your new tests and those of the modules that you call. Use the committed table and invented people: no survey file, no download; don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md` or `paper/`. If the law, the table or this page leaves two readings, take none: raise a named refusal and list the question. Open it as a draft, described in at most 300 words: what it does and refuses, the tests' numbers, what stays open, which AI model wrote it. It needs an independent review before it merges.

## Added on 24 December, after all pieces were read together

This replaces what the sections above say about the same thing. Each rule gets a test of its own, written first.

`draw_month(months, word, *, not_before=None)`: with `not_before`, the first month of age that's still ahead when the plan is drawn, earlier months count 0 and the rest is divided by its sum. If nothing is left, raise `NO_MONTH_LEFT`. By hand (men, 2020, even weights, FRA at 804): with `not_before` 792, month 804 holds 3545/6768. Offer `at_fra(month, months)`, true if the month is the person's own FRA: that claim is an outcome of its own and has a factor of 1.
