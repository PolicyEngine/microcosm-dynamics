# One yearly table of payments, contributions and tax on benefits by trust fund

## 1. What it's for

The model prices a family's month, a year's payroll tax and a household's income tax on benefits, but nothing adds them up by trust fund. After this pull request, one function gives a yearly row for Old-Age and Survivors Insurance (OASI), Disability Insurance (DI) and the tax for Hospital Insurance (HI). Each block shows its refused share.

## 2. What to build

`src/populace_dynamics/yearly_program_table.py`. Amounts are integer cents, weights `Fraction`, neither negative; sums are exact `Fraction` cents. Frozen dataclasses:

- `Payment(person_id, worker_id, record_kind, cents)`: paid on a worker's record of kind "retirement", "disability" or "survivor".
- `FamilyMonth(family_id, benefit_month, weight, payments, refusal)`: `benefit_month` is a `YearMonth` of `track_b/gross_benefits.py`, `refusal` a reason (then no payments) or `None`. No payments and no refusal: a known zero.
- `RefusedPersonYear(person_id, year, weight, reason)`: earnings unknown.
- `UnitTax(unit_id, year, weight, oasi_benefits, di_benefits, split, refusal)`: a tax unit's benefits by paying fund, not both 0, and the `primary` `FundAllocation` of `tax_on_benefits.py` (signed `Decimal` dollars; convert exactly). With a reason, all three are `None`.

Functions:

- `paying_fund(record_kind)`: "DI" for "disability", "OASI" for "retirement" and "survivor". 42 U.S.C. 401(h) pays disabled workers, and spouses and children on their records, "only from" DI, and "all other benefit payments" from OASI.
- `disability_share(year)`: DI's `Fraction` of taxable wages and self-employment income. 401(b)(1) and (2), (R) to (T): 1.80 percent for 2013–2015, 2.37 for 2016–2018, 1.80 from 2019.
- `paid_year(benefit_month)`: the year of the next month, when it's paid. Year Y holds December Y-1 to November Y, the payment year of `scenario_benefits.py`.
- `family_month(family_id, benefit_month, outcome, worker_ids, own_withheld)`: reads a `FamilyOutcome` of `gross_benefits.py` and keeps its `weight`; `payment_month` there means the benefit month. Two mappings share its record keys: the workers' person IDs, and the `Fraction` dollars that the earnings test, 403(b), withholds from the worker's own benefit (`worker_benefit` includes them; none is an explicit 0). A refusal's reason is `outcome.unsupported.reason.value`. Otherwise `outcome.benefits` must be `HouseholdBenefits` for that month with the same keys. Each record pays, in cents and under its `kind.value`, `whole_dollars(worker_benefit - withheld)` (415(g)) unless `worker_benefit` is `None`, and each row's `whole_dollar_auxiliary`. Never add a row's `own_benefit`: that person's own record pays it.
- `build_yearly_program_table(years, *, family_months, people, refused_people, payroll_parameters, unit_taxes)` returns a tuple of `ProgramYear`.
  - Contributions: `build_annual_payroll(people, payroll_parameters)` of `covered_payroll.py`. DI gets its share of `oasdi_taxable_wages_person` plus `oasdi_taxable_se_person`, OASI the rest of `total_contributions` (401(a)(3) and (4)).
  - Tax: `split.hi` goes to HI, `split.oasdi` to the fund that paid the benefits. Pub. L. 98-21, section 121(e)(1)(A), gives "each payor fund" the tax on "payments from such payor fund". It doesn't divide one unit's tax, so a unit paid by both goes in `tax_fund_unresolved`.

`ProgramYear` holds `year`; `paid_retirement`, `paid_survivor`, `paid_oasi`, `paid_di`; `contributions_employee`, `_employer`, `_self_employment`, `_oasi`, `_di`; `earnings`, `earnings_unresolved`, `odd_year_carry_affected` (the payroll's `total_earnings`, `unresolved_earnings` and flag); `tax_oasi`, `tax_di`, `tax_fund_unresolved`, `tax_hi`; and `payment_coverage`, `payroll_coverage`, `tax_coverage`. A `Coverage` counts family-months, person-years or units: `rows`, `weight`, `refused_rows`, `refused_weight`, sorted `reasons` (reason, rows, weight) and `refused_share`, by weight.

## 3. What it refuses

A year's block with only refusals has `None` amounts, never 0. Unresolved earnings bring no contributions and aren't in `refused_share`: read `earnings_unresolved` beside it. If contributions total 0 while `unresolved_earnings` or `unresolved_se_loss_magnitude` isn't 0, all five contributions are `None`. Totals cover answered rows, never scaled up (`docs/design/mortality_groups_financing.md`, section 5.1). `PayrollInputError` passes through; other errors derive from `ProgramTableError(ValueError)`:

- `InvalidRowError`: a wrong type, sign, kind or key, blank text, a refusal with amounts, a split that doesn't add up, more withheld than due.
- `DuplicateRowError`: a family's month, a person's year (answered or refused) or a unit's year twice; in a month, a worker's record in two families or a person twice on it.
- `OwnRecordMissingError`: no given record pays a row's `own_benefit`.
- `FamilyGapError`: a month missing between a family's first and last.
- `YearsError`: a year before 2013 (general revenue paid part of 2011's and 2012's employee rate); `years` empty or not consecutive; a row outside them; a year without all twelve benefit months; a block without rows or weight.

## 4. Tests, written before the code

`tests/test_yearly_program_table.py`, by hand, for 2030, in dollars; 1 to 3 are one call:

1. **Payments** each month, December 2029 to November 2030. Weight 2: retired worker 1,500, spouse 700. Weight 3: disabled worker 1,200, child 300. Weight 5: refused. Weight 1: widow 900, first five months. OASI 57,300, DI 54,000, refused share 60/125.
2. **Contributions.** Rates 6.2, 6.2 and 12.4 percent, net-earnings rate 15.3, maximum 100,000, thresholds 400 and 100. Weight 10: wages 60,000. Weight 5: wages 90,000, self-employment 20,000 (18,470 counts, capped at 10,000). Weight 4: 30,000 unresolved. Weight 1: refused. Employees 65,100, employers 65,100, self-employed 6,200; DI 19,800, OASI 116,600; unresolved 120,000; refused share 5 percent. Without the first two: contributions `None`.
3. **Tax,** OASDI/HI. Weight 2, OASI benefits 20,000: 769/252. Weight 4, DI benefits 1,000: −17.50/−12.25. Weight 1, OASI 25,000 and DI 15,000: 2,154/1,680. Weight 3: refused. OASI 1,538, DI −70, unresolved 2,154, HI 2,135; refused share 30 percent.
4. **Two records,** December 2029, by `household_benefits` inside `evaluate_family`, with `ssa_params` from `tests/track_b_gross_benefit_support.py`. Hal: full benefit 2,000, family maximum 3,500. Wen, his wife: own 600.50 (maximum 900), claimed first. Both born 1960, no reductions. Paid 2,000, 600 and 399: OASI 2,999. With 250.20 withheld, Hal gets 1,749: OASI 2,748. If he's disabled (born 1970, maximum 3,000): DI 2,399, OASI 600. Without Wen's record: `OwnRecordMissingError`.

Properties, on tables drawn with `numpy.random.default_rng(20301231)`: in any row order, every total equals a plain loop over people and the sum of its funds; refusing an answered row lowers its block by exactly its amount (or leaves `None`) and changes no other.

Independent check, `tests/test_yearly_program_table_rates.py`: for 2013 to 2030, `disability_share` equals SSA's published rates in `data/external/ssa_oasdi_tax_rates_2026.json`: in `rows`, twice `employee_employer_each.di`, and `self_employed.di`. These percents are floats: read `Fraction(str(x)) / 100`.

Name a test that catches each fault: a disabled worker's child paid by OASI; `own_benefit` added; December's benefit booked in its own year; a two-fund unit's tax given to OASI; a refused month dropped from the weight.

## 5. What it must not touch

Change no existing file: `src/populace_dynamics` is sealed, except files on `POST_REVIEW_SOURCE_EXCLUSIONS` in `scripts/first_estimates_birth_evidence.py`. Don't edit that script or `tests/tier_counts.json`: the owner adds both lines before merging; until then two GitHub checks fail for that reason alone.

## 6. What stays open

- Dividing the tax of a unit paid by both funds.
- Timing: 42 U.S.C. 909(a) can pay December's benefit in December; tax and contributions stand in the year owed.
- 415(g) rounds after the Medicare premium, `gross_benefits.py` before it.
- Known zeros lower the refused share: it depends on whom the caller lists.
- Left out: administrative costs, the railroad exchange, death payments, interest, nonresidents' tax, the feed into `trust_fund_accounts.py`.

It claims no national total.

**How to work.** Branch from `master`. Python 3.14, NumPy, pandas, pytest; no new dependency. Run your new tests and the test files of the modules that you call, not the whole suite. Format with Black at 79 characters and Ruff. Use invented data only: no survey file, no download, no result of the project's own comparisons, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md` or `paper/`. If the law, a table or this brief leaves two readings, take none: raise a named refusal, and list the question in the pull request. Open a draft pull request with a plain title of at most ten words, and a description of at most 250 words: what it does, what it refuses, how it was tested with the numbers, what stays open, and which AI model wrote it. It needs an independent review before it merges, so leave it a draft and stop when its tests pass.

## Added on 24 December, after all pieces were read together

This replaces what the sections above say about the same thing. Each rule gets a test of its own, written first.

Somebody of weight 0 counts as a row and changes no amount. `tax_oasi` and `tax_di` are the tax on the benefits in this table, paid in full.

**Added on 25 December: `Payment` gets its own `weight`,** an `int` or `Fraction` of 0 or more, without a default. Members of one family can carry different weights: a wife who came with a marriage after 2024 keeps hers. An amount is a payment's weight times its cents. The weight of a family's month goes on counting months and refusals. Test: a worker of weight 100 with $1,000.00 and a wife of weight 80 with $500.00 in one month make $140,000.00, not $150,000.00.
