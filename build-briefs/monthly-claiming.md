# A monthly chance of claiming for insured people

## 1. What it's for

Today the model draws one claim age per person from Social Security's award shares, insured or not (`engine/claiming.py`). After this pull request it can give each insured person who hasn't claimed a monthly chance of claiming, and draw who does. The shares count only people who claimed, so all chances carry two labels: `NO_RISK_DENOMINATOR` (no verified public source counts insured people who haven't claimed; `docs/design/track_b_b0_2_landscape.md`, section 7) and `EVERYONE_CLAIMS_BY_70`.

## 2. What to build

`src/populace_dynamics/monthly_claiming.py`; module paths below are in that folder. Chances and weights are exact `Fraction`s; `person_id` and `seed` are ints. A month is a `date` on its first day: the month of entitlement, not of application.

- **`first_claim_month(birth_date) -> date`.** The benefit starts with "the first month throughout which" the person is 62 and insured (42 U.S.C. 402(a)). An age is attained on "the day preceding the anniversary" of birth (20 CFR 404.2(c)(4)). `age_attainment_month(birth_date, 744)` of `track_b/arf.py` gives a `YearMonth`: return its first day for births on the 2nd, the next month's for all others.
- **`age_in_months(birth_date, month) -> int`.** Calendar months since `age_attainment_month(birth_date, 0)`: 744 in the first claim month for births on the 2nd, otherwise 745.
- **`claim_chances(age_shares, month_weights, *, first_age, shares_source, weights_source) -> ClaimChances`.**
  - `age_shares` maps each age from 62 to 70 to an int, float or `Fraction`, like a row of `claim_pmf_2026_supplement()` in `baselines/claim_tables.py`. Convert each exactly and divide by their sum. The caller leaves out disability conversions, as that table does.
  - `month_weights` maps each age from 62 to 69 to twelve `Fraction`s that add up to 1. A month's share is share times weight. If `first_age` is 745, month 744's share moves to 745. Age 70's whole share falls in month 840, as in `claim_age_pmf` of `claiming.py`.
  - A month's chance is its share divided by the sum of its own and all later shares. The table ends with the last positive share.
  - The frozen result holds `first_age`, `chances` (read-only, by age in months), both sources and `labels`. Offer one age's twelve weights as `EVEN_MONTHS` and `FIRST_MONTH_ONLY`; neither is a default.
- **`draws_claim(chance, *, person_id, month, seed) -> bool`.** Hash the ASCII text `populace_dynamics.monthly_claiming.v1|<seed>|<person_id>|<YYYY-MM>` with SHA-256 and read the first eight bytes as a big-endian integer `word`. True if `word * chance.denominator < chance.numerator * 2**64`.
- **`claim_month(people, *, month, seed) -> ClaimMonth`.** Each frozen `PersonMonth` holds `person_id`, `birth_date`, `weight`, `alive_through_month`, `already_claimed`, `disability_beneficiary`, `insured` and `chances`; `None` in the last four means unknown. `insured` comes from `evaluate_insured_status(str(person_id), weight, …)` around `insured_status(…, month, test=InsuredTest.FULLY)`, both in `track_b/insured_status.py`. The result has `rows`, one a person in input order (`person_id`, `state`, `chance`, `claims`, `reason`, `detail`), `people_by_state`, `weight_by_state` and `labels`. The caller sets `already_claimed` from the month after a claim, and from the month a disability benefit converts, or a converted worker could be drawn.

The first state that applies counts:

1. `DIED`: not alive through the month. That month pays nothing, 402(a).
2. `TOO_YOUNG`: before `first_claim_month`.
3. `ALREADY_CLAIMED`.
4. `DISABILITY_BENEFICIARY`: the benefit converts at full retirement age without an application, 402(a)(3).
5. `NOT_INSURED`: `insured.result.fully.insured` is false.
6. `AT_RISK`: look up the chance and draw.

## 3. What it refuses

An unknown met going down that list gives `REFUSED`, `claims=None` and a reason, and the person still counts: `CLAIM_HISTORY_UNKNOWN`, `DISABILITY_UNKNOWN`, `INSURED_STATUS_MISSING`, `INSURED_STATUS_REFUSED` (`detail` keeps `insured.unsupported.reason.value`), `CHANCES_MISSING`, `NO_SHARE_LEFT` (past the last chance). States 1 to 5 give `claims=False`.

`ClaimingInputError(ValueError)` stops the call: a wrong type, a month not on its first day, a missing or extra age, a negative or nonfinite number, all-zero shares, weights that don't fit, a `first_age` that isn't 744 or 745 or isn't the person's, a repeated person, or an `insured` with another key, weight or month (a refusal has no month) or without `fully`.

## 4. Tests, before the code

`tests/test_monthly_claiming.py`. By hand:

1. Births on 1, 2 and 3 June 1964: first months June, June and July 2026, at 745, 744 and 745.
2. Shares of 36, 24 and 40 at 62, 67 and 70, otherwise 0. Even months from 744: 3/100 at 744, 3/97 at 745, 1/32 at 804, 1 at 840. From 745: 3/50 at 745, 3/94 at 746. First month only, from 745: 9/25 at 745, 3/8 at 804.
3. July 2026, seed 1, case 2's shares, even months from 745, all born 3 June 1964, who need 40 quarters. With four quarters a year in 1986 to 1995, person 7 doesn't claim (`word` 10830251534183421897) and person 11 does (1003884930252176259). Person 12 has only three in 1995: `NOT_INSURED`. Person 13 has that and an unknown 2000: `REFUSED`, `unknown_earnings_years_decide_status`. Person 14 draws disability benefits. Person 15, born 15 September 1959, converts this month: `ALREADY_CLAIMED`. Declare the records as `tests/test_track_b_insured_status.py` does.

Drawn, with a fixed seed:

- For 200 sets of shares and weights, walking through the chances gives back every share exactly.
- Shuffling or dropping some of 100 people changes nobody else's row. States add up to all people and all weight.
- Persons 1 to 2,000, case 3's chances, from July 2026, with `draws_claim` alone: 685, 517 and 798 claim at 62, 67 and 70, within four standard errors of 720, 480 and 800.

Independent, without `arf.py`: for all 13,149 birthdays from 1935 to 1970, step daily from the day before the 62nd anniversary (1 March for 29 February) to a month's first day. `first_claim_month` agrees. The chances have no independent source.

Faults to catch: dividing by the total share (case 2); starting everybody in the birthday month (case 1); reading a refused status as not insured, or drawing for a disability beneficiary (case 3); leaving the month out of the key (the 2,000 people).

## 5. What it must not touch

Existing files stay as they are. The owner adds the new module to `POST_REVIEW_SOURCE_EXCLUSIONS` in `scripts/first_estimates_birth_evidence.py` and the tests to `tests/tier_counts.json`; until then two checks fail for that reason alone. Other pull requests change `track_b/insured_status.py`, so use only its public names.

## 6. What stays open

- The month weights: SSA's table gives whole ages, so it can't choose them.
- People who never claim, and which year's shares a person gets: a row is one year's awards, not one cohort's.
- Use in a projection, which needs full birth dates and must reuse insured-status answers, as each call is slow.
- Somebody first insured at 66 gets that month's chance, so the shares come back only for people at risk from their first month.

It doesn't show that insured people claim at these rates, or how they respond to policy. It leaves out spouse-only claims (issue 680).

**How to work.** Branch from `master`. Python 3.14, NumPy, pandas, pytest; no new dependency. Run your new tests and the test files of the modules that you call, not the whole suite. Format with Black at 79 characters and Ruff. Use invented data only: no survey file, no download, no result of the project's own comparisons, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md` or `paper/`. If the law, a table or this brief leaves two readings, take none: raise a named refusal, and list the question in the pull request. Open a draft pull request with a plain title of at most ten words, and a description of at most 250 words: what it does, what it refuses, how it was tested with the numbers, what stays open, and which AI model wrote it. It needs an independent review before it merges, so leave it a draft and stop when its tests pass.

## Added on 24 December, after all pieces were read together

This replaces what the sections above say about the same thing. Each rule gets a test of its own, written first.

Somebody who is past the first claim month when the run starts enters at their month of age then; months that are past get no chance. The caller takes the weights from the shares at the person's own FRA (`for_claim_chances(at_own_fra(…))`). Each month's chances come from the table row of the calendar year in which that year of age begins, or of `last_row` if that's earlier. The caller names `last_row`: 2020, and 2019 in a second run.
