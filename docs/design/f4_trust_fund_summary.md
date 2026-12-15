# F4 trust fund summary measures

## Scope and inputs

This module measures one run of the annual accounts. It reads no files,
projects nothing and makes no population, national total, calibration or
actual fund, year or report claim. The supplied design extract (lines 375
and 930–932) limits this work to arithmetic on INVENTED flows. F5 controls
admission of long-range results. A later validation job can replicate a
published summary from published annual figures (line 346). Neither this
module nor these tests attempt that replication.

The sole source of definitions is the supplied 2026 Trustees Report
glossary extract. The caller answers for what each input contains. The
Cost entry includes scheduled benefits regardless of ability to pay,
administration, railroad interchange and vocational rehabilitation. The
Non-interest income entry includes cash tax revenue and any general fund
reimbursements. Taxable payroll weights taxable wages and taxable
self-employment income. This module cannot verify those components.
It uses one denominator series for both funds and their combination,
following the 2026 Trustees Report, glossary, Income rate entry.

> “Ratio of non-interest income to the OASDI taxable payroll (or GDP) for the year.”

## Frozen interface

```python
summarize_funds(
    flows, *, opening_reserves, interest_rates, interest_convention,
    denominators, denominator_kind, last_year, targets
) -> SummaryResult
```

The first four arguments follow `account_funds` exactly. The caller supplies
`AnnualFlow` records, OASI and DI opening cents, common `AnnualRate` records
and either `opening_balance` or `mid_year_flows`. The accounts require a
nonempty common contiguous range and nonnegative exact rates. Every
argument is mandatory. The module copies both mappings to plain dictionaries
before taking a tuple of each iterable once, in any record order. It calls
`account_funds` once with those copies, shares the rate tuple with the
discount calculation and takes all account amounts from the result.

- Supply one frozen `AnnualDenominator(year, amount)` per account year,
  including years beyond the period. Use positive integer cents.
- Choose `denominator_kind` from `taxable_payroll` and `gdp`. Only the label
  changes.
- Give an inclusive `last_year` within the range. Years can be negative or
  zero. Give `targets` as a mapping from exactly `OASI` and `DI` to
  nonnegative integer cents. The pooled target sums the two.
- Use built-in integers for years and integer amounts, built-in strings
  for the kind and target keys, and exact `Fraction` interest rates.
  The entry point validates records without coercion.

`SummaryResult(annual, separate_payable, period, depletion_years)` holds
three tuples of frozen rows and the accounts' read-only depletion mapping.
The module orders annual rows by year then OASI, DI, `OASDI_combined`,
separate rows by year and period rows in the same fund order.

- `AnnualMeasures(fund, year, denominator_kind, interest_convention,
  income_rate, cost_rate, annual_balance, scheduled_ratio, payable_ratio)`.
  Divide noninterest income and scheduled cost by that year's denominator.
  Subtract cost rate from income rate for the annual balance.
- `SeparatePayableRatio(fund, year, denominator_kind, interest_convention,
  payable_ratio)` uses `OASDI_separate`. Both annual collections span the
  full account range.
- `PeriodMeasures(fund, first_year, last_year, denominator_kind,
  interest_convention, pv_income, pv_cost, pv_denominator, opening_reserves,
  target, pv_target, summarized_income_rate, summarized_cost_rate,
  adjusted_income_rate, adjusted_cost_rate, unadjusted_difference,
  adjusted_difference)`. Divide income and cost present values by the
  common denominator present value. For adjusted rates first add opening
  reserves to income and target present value to cost. Each difference
  subtracts the corresponding cost rate from the income rate.

The accounts' own errors propagate unchanged. Under `SummaryInputError`
(a `ValueError`), the module raises `SummaryTypeError` for wrong new input
types or malformed containers, `MissingDenominatorError`,
`ExtraDenominatorError` or `DuplicateDenominatorError` for year coverage,
`NonpositiveDenominatorError` for amounts at or below zero,
`InvalidDenominatorKindError` for an unknown kind, `PeriodEndError` for an
out-of-range end, `TargetFundsError` for wrong fund membership and
`NegativeTargetError` for a negative target. Python raises `TypeError`
for an omitted argument.

## Glossary gaps and this module's own conventions

- **Timing and rate.** Present value describes interest adjustment and
  names the effective yield on combined reserves for the report. It gives
  no within-year timing. The module matches account credits as derived
  below and cannot tell whether the caller's annual rates equal that yield.
  This timing is the module's own convention. It implies no report method.
- **Target.** Summarized cost rate relates the target to annual cost without
  specifying the cost year. The next year may lie outside the range. The
  caller supplies each ending amount and the module assumes no cost year.
- **Period.** Valuation period specifies no length. This module takes one
  period per call starting in the first account year, with no default end.
  For a later start, pass a shorter range and that year's opening reserves.
- **Differences.** Actuarial balance leaves the adjustment choice open.
  The two Summarized entries give both pairs. The module distinguishes
  unadjusted and adjusted differences throughout.
- **Units.** The glossary uses percentages. The module keeps every measure
  as a `Fraction` in cents or as a ratio, including whole values.
  Only `rows_to_floats(rows)` converts to floats. It returns a tuple of
  dictionaries with `_cents` on amounts and `_percent` on rates, balances,
  differences and ratios after multiplying by 100. It preserves metadata
  and `None`. It applies no rounding. Conversion may lose precision or
  raise `OverflowError`.
- **Payable benefits.** The extract gives no entry. The module defines no
  payable income rate, cost rate or balance. Trust fund ratio uses each
  path's opening reserves over scheduled cost. The module returns `None`
  on zero cost. Scheduled reserves and ratios can go negative. The pooled
  payable ratio uses the combined account. The separate ratio divides
  summed payable openings by summed scheduled costs.

The 2026 Trustees Report, glossary, Trust fund reserve depletion entry says
“The point at which reserves in a trust fund are insufficient to pay scheduled benefits in full and on time.”
The accounts report the first year when payable cost paid falls below
scheduled cost, or `None` within the range. They cannot detect lateness
within a year and scheduled cost can include more than benefits. The module
passes these years through even when the valuation period ends earlier.

## Why the present values reconcile

Let B₀ be opening reserves, Bₜ scheduled closing reserves, Xₜ noninterest
income less scheduled cost and A₀ = 1. Let Aₜ = (1 + rₜ) Aₜ₋₁ for successive
period years, independent of their calendar labels.

- Under `opening_balance` the accounts credit rₜ Bₜ₋₁, so
  Bₜ = (1 + rₜ) Bₜ₋₁ + Xₜ. Dividing by Aₜ gives
  Bₜ/Aₜ − Bₜ₋₁/Aₜ₋₁ = Xₜ/Aₜ.
- Under `mid_year_flows` they credit rₜ (Bₜ₋₁ + Xₜ/2), so
  Bₜ = (1 + rₜ) Bₜ₋₁ + (1 + rₜ/2) Xₜ. Dividing gives
  Bₜ/Aₜ − Bₜ₋₁/Aₜ₋₁ = (1 + rₜ/2) Xₜ/Aₜ.

Sum either set of increments. All intermediate balances cancel, leaving
Bₙ/Aₙ = B₀ + PV(income) − PV(cost). Under the module's own convention
the same flow factor applies to the denominator. The ending target T
enters at T/Aₙ. Subtracting it and dividing by the positive denominator
PV gives the adjusted difference, with the sign of Bₙ − T.

## Invariants and tests

`tests/test_trust_fund_summary.py` uses INVENTED examples and bounded
Hypothesis cases for both conventions and all three funds. The tests
include periods that end before the account range does. The following
checks use exact equality throughout.

1. Opening reserves plus income PV less cost PV, times end growth, equals scheduled closing reserves. `test_period_reconciliation_and_forward_calculation`
2. Adjusted difference times denominator PV and end growth equals closing reserves less target, with all three signs. `test_period_reconciliation_and_forward_calculation`, `test_target_sign`
3. Both differences subtract like cost rates from income rates. Their gap equals (opening reserves − target PV) / denominator PV. `test_period_reconciliation_and_forward_calculation`
4. Annual balance subtracts cost rate from income rate, rebuilding both from account rows. `test_annual_measures_and_paths`
5. Fund amounts, rates, balances and differences add. Denominator PV stays common. Ratios need not add. `test_additivity`, `test_shortfall_and_pooling`
6. Each unadjusted rate lies within its annual range. Constant income shares persist. `test_period_reconciliation_and_forward_calculation`, `test_constant_shares`
7. More income or cost raises its own rates only and moves both differences up or down respectively. More opening reserves raise adjusted income and difference. Higher targets raise adjusted cost and lower adjusted difference. Larger denominators cannot raise rates or move differences away from zero or reverse signs. More income cannot lower later ratios. `test_monotonicity`, `test_later_ratios`
8. Later income, cost and denominator changes leave period measures intact. `test_after_period`
9. Zero rates give plain sums and agreement. Constant positive rates preserve unadjusted measures across conventions but adjusted rates can differ. Varying rates can change unadjusted rates. `test_constant_rates`, `test_convention_witnesses`
10. Common scaling preserves rates, balances, differences and ratios. Scaling only denominators divides rates, balances and differences by that factor and preserves ratios. `test_scale`
11. With zero income and interest and positive cost, paid cost equals scheduled cost times min(1, payable ratio). `test_reserves_alone`
12. Payable ratios cover scheduled ratios, agree before first shortfall and equal zero or None immediately after any shortfall. Separate payable covers pooled scheduled where defined. `test_annual_measures_and_paths`, `test_shortfall_and_pooling`
13. Every defined measure has exact Fraction type. Only zero costs yield undefined ratios. `test_period_reconciliation_and_forward_calculation`, `test_annual_measures_and_paths`
14. One accounts call accepts generators. Neither mapping changes the result when any iterable mutates it. `test_generators_and_single_call`, `test_snapshot_before_iteration`
15. The module rejects missing and invalid inputs by name and propagates all accounts errors. `test_required_inputs`, `test_exact_integer_inputs`, `test_summary_errors`, `test_account_errors_pass_through`
16. Repetition and independent input permutations preserve results. `test_determinism_and_order`
17. A forward calculation from raw inputs reproduces every period field. `test_period_reconciliation_and_forward_calculation`, `forward_period`

`test_two_year_period` and `test_year_zero_ends_period_early` check hand
calculations. `test_kind_labels_only` and `test_reporting_and_immutability`
check labels, percentage conversion and read-only records.
