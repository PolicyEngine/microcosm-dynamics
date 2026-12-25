# Unknown years, pay on the right index, and who has no earnings model

Faults 3 (the benefit side), 12 and 20.

## 1. What it's for

A run from 2024 has no careers yet. The code that would supply them turns a year that nobody recorded into zero pay, lets projected pay follow a wage path of its own, and gives $0 to people whom no earnings model describes. This group builds the small functions that every new reader of pay goes through, before careers join. New files only.

## 2. What to build

**`src/populace_dynamics/career_coverage.py` (3)**

- `careers_with_origin(cohort)` takes a `Psid2010Cohort` (`cohorts/psid2010.py`) and returns, by person and year, amount and origin: `known`, `filled` or `unknown`. `filled` is the career code's `gap_imputed`: an odd year that nobody was asked about, taken from its neighbors (`estimates/career.py:964-978`). The mark is there already (`careers.provenance`, `:2010-2035`); `cola_track_a/opening.py:374-384` drops it. An unknown year has no amount. A year from an earnings model has the origin `projected`.
- `CoverageRule(first_age, last_age, least_share, unknown_years, source)`, frozen, **no defaults: the caller names the rule.** The owner has accepted this one: at least 80 percent (`Fraction(4, 5)`) of the years from 22 to 61, or to the year before the claim, are known. Filled and projected years count toward the share, as in the finished runs (`estimates/career.py:36-43`). `unknown_years` says what stands in an unknown year for people who pass: `OWN_MEAN` (the mean of the person's own years at these ages, zeros included, in average-wage terms, times that year's index) or `ZERO`, whose results carry the label `UNKNOWN_YEARS_AS_ZERO`. A second run with `ZERO` shows how much the choice matters.
- `complete_career(career, rule, wage_index)` returns `Career(years, share_known, share_filled, share_projected, labels)` or a `NoCareer` with its reason: `no_record`, `coverage_too_low`, or `known_no_pay` if the rule is met and no known year has pay.
- `counts(results)`: people and weight by reason, age and sex, for every table. **A benefit takes a `Career` and nothing else,** so whoever has none is counted and gets no amount.

**`src/populace_dynamics/wage_path.py` (12)**

`on_baseline(pay, year, *, drawn_year, law_index, baseline_index) -> Rescaled(pay, factor)`, with the factor `baseline_index[year] / law_index[drawn_year]`. An average worker's pay grows with the average wage, by definition of the index. That's our reading, and the module says so. The earnings laws keep a path of their own on purpose (`engine/forward_earnings.py:435-460`), so the change happens once, where pay leaves the law and **before** the taxable maximum, the payroll and the AIME. `drawn_year` is the year for which the law drew the amount: in an odd year, which repeats the pay of the year before, it's that year before. Both indexes arrive as arguments, because `engine/` and `ss/` may not import `baselines/`. `Rescaled` can't be rescaled again.

**`src/populace_dynamics/pay_state.py` (20)**

`pay_state(age, amount, in_earnings_model)` returns `known_amount`, `known_zero`, `under_15` (a true zero: the law starts at 15) or `outside_model`, whose amount is missing. `count_by_age(rows)` gives people and weight by year, age and state.

## 3. What it refuses

Each module has one `ValueError` with a `code`:

- `COVERAGE_RULE_MISSING`; a rule without a source, with a share outside 0 to 1 or ages outside 0 to 120; `ORIGIN_MISSING` (careers without the mark).
- `WAGE_INDEX_MISSING` with the year, `ALREADY_RESCALED`, an index that isn't positive.
- `EARNINGS_MODEL_UNSTATED`: `in_earnings_model` is missing for somebody of 15 or over.

## 4. Tests, before the code

By hand:

| Case | Today | Right |
|---|---|---|
| 1. Born 1950, $60,000 known in 2006, 2008 and 2010, the rest unknown; rule: 80 percent of ages 22 to 61 | $14,410.80 a year, from six years: 2005, 2007 and 2009 are filled | 6 of 40 years: `coverage_too_low`, no amount |
| 2. Nobody ever recorded her | no row, no count | `no_record`, counted |
| 3. All 40 years known, no pay; the same with 4 of them unknown | no row | `known_no_pay` both times, and she isn't in the missing count |
| 4. Index 100, 110, 121; pay 100 and 121 in the first and third year, the second unknown | 0 | `OWN_MEAN`: 110. `ZERO`: 0, with the label |
| 5. Married, his record known, hers `no_record` | the full spouse's extra | no extra: her own benefit is unknown, so nobody can say |
| 6. Law's index 74,127 in 2035, baseline's 109,065; pay 74,127 | 74,127 | 109,065 |
| 7. Drawn for 2034 at the law's 72,477, repeated in 2035; baseline 109,065 in 2035 | 72,477 | 109,065 |
| 8. Case 6 again on the result | – | `ALREADY_RESCALED` |
| 9. Pay of three times the average in 2035, maximum 267,000 | capped after no rescaling: 222,381 | 327,195, then capped: 267,000 |
| 10. Weight 3 at 45 with a model, weight 1 at 5 and weight 2 at 40 without | 0 missing | `known` 3, `under_15` 1, `outside_model` 2 |

(72,477 in case 7 is invented; any index works.)

Properties:

- With nothing unknown, the career is the record, whatever the rule says.
- More unknown years never turn a `NoCareer` into a `Career`.
- Somebody who always earns the average wage of the law gets the baseline's index in every year, even and odd.
- With equal indexes every factor is 1 and nothing moves, to the bit.
- States add up to all people and all weight.

Independent check: `initial_aime_at_62` with `ss.benefits.aime` on fully known careers gives the same average with `Career` years and with the raw record; case 6 against the Trustees' Table VI.G1.

| Fault to plant | Test that catches it |
|---|---|
| `unknown` read as 0 | cases 1 and 4 |
| nobody counts `no_record` | case 2 |
| factor by the year and not by `drawn_year` | case 7 |
| the maximum before the factor | case 9 |
| children counted as unknown | case 10 |

## 5. How finished runs keep their numbers

Nothing that exists changes. The 2010 family reads `TrackACohort.careers` with zeros, as registered; the first estimates keep their 80 percent rule, their ledger and their pay. A count added there, or a new entry in the cohort's `diagnostics`, would break the group replays even with every amount the same.

`tests/test_old_careers.py` reads names and attributes in the syntax trees of `src/` and `scripts/`, not only import lines. It lists who uses `TrackACohort.careers` or `estimates.career.build_career` (the 2010 family, the group tables, the first estimates) and `build_revenue_ledger` (`estimates/preparation.py`). A new name fails with "use career_coverage". A new module that calls the old average-earnings rule needs a line in `tests/ss/test_statutory_aime.py:373-412`; use `ss/statutory_aime.py` instead.

## 6. Who has to follow, and what stays open

- **`earnings-recorder`** has no pull request yet and is the place for 12 and 20 in a run: `labor_rows` calls `on_baseline` and `pay_state`. **`labor-alignment`** has to align after that, or pay is scaled twice.
- **`from_2024/`** holds pay in the same dollars. When careers join: `on_baseline` for pay after 2024, and `partner_not_paid` must become an open outcome, or the widow of a worker who never claimed gets nothing for good (15). **`joined_run_invented/`** writes 0.0 for everybody under 22, also with pay in the table (`opening.py:447`): that's `outside_model` from 15 on.
- **The survey cohort of 2010:** its recorded pay ends in 2010, so nobody born from 1958 on can pass (births of 1958 have 31 of 40 years) unless a model supplies the later years. The owner has to say what a corrected run beside the 2010 family does.
- Nobody has run the rescaling on a fitted law.

**How to work.** The shared rules in the briefs' `README.md` hold: new files only. The sealed files `estimates/ledgers.py`, `estimates/preparation.py` and `estimates/career.py` stay.

## Added on 24 December, after the pages were finished

A later check found nine more differences. `repair-nine-more.md`, beside this file, explains each, with a case, the source, the smallest repair and the test. These belong to you, and they count like the items above:

- **C, first of all:** pay before 22 that's on record stays in the career, in the new `career_coverage.py`. A year without a record is unknown, never zero, and the share that has to be covered still runs from 22 to 61. The function takes the earnings panel as well, because the cohort's careers have already lost those years. Test: average pay at 18 to 27 only gives 40 quarters.
