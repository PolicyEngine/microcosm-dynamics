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
    denominators, denominator_kind, last_year, targets,
    paid_benefit_tax=None
) -> SummaryResult
```

The first four arguments follow `account_funds` exactly. The caller supplies
`AnnualFlow` records, OASI and DI opening cents, common `AnnualRate` records
and either `opening_balance` or `mid_year_flows`. The accounts require a
nonempty common contiguous range and nonnegative exact rates. Every
argument but `paid_benefit_tax` is mandatory. That one goes to the accounts
unchanged: they ask it for the tax on the benefits that a short fund really
pays, for each fund and for the pooled account. Without it, a year that
falls short and whose scheduled tax isn't 0 stops with the accounts'
`PaidTaxMissingError`. A caller whose taxes can be negative always supplies
it, because amounts that cancel out also give 0. Income rates and present
values always take the tax on scheduled benefits. The module copies both
mappings to plain dictionaries before taking a tuple of each iterable once, in
any record order. It calls `account_funds` once with those copies, shares the
rate tuple with the discount calculation and takes all account amounts from the
result. The module copies the interest convention to a plain string for the
accounts, discounts and row labels. Like the accounts, it converts each
rate's numerator and denominator to built-in integers before arithmetic
to prevent fixed-width overflow.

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

`SummaryResult(annual, separate_payable, period, depletion_years,
account_result)` holds three tuples of frozen rows, the accounts' read-only
depletion mapping and the `AccountResult` that the summary was made from. The
last one shows the cost paid, the tax on it and the closing reserves of the
payable path.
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
include periods that end before the account range does. The tests compare
exact fractions, using equality for identities and unchanged values, and
bounds for ranges and directions of change.

1. Opening reserves plus income PV less cost PV, times end growth, equals scheduled closing reserves. `test_period_reconciliation_and_forward_calculation`
2. Adjusted difference times denominator PV and end growth equals closing reserves less target, with all three signs. `test_period_reconciliation_and_forward_calculation`, `test_target_sign`
3. Both differences subtract like cost rates from income rates. Their gap equals (opening reserves − target PV) / denominator PV. `test_period_reconciliation_and_forward_calculation`
4. Annual balance subtracts cost rate from income rate, rebuilding both from account rows. `test_annual_measures_and_paths`
5. Fund amounts, rates, balances and differences add. Denominator PV stays common. Ratios need not add. `test_additivity`, `test_shortfall_and_pooling`
6. Each unadjusted summarized rate lies between the lowest and highest corresponding annual rates in the period. When income is a constant share of the denominator, the summarized income rate equals that share. `test_period_reconciliation_and_forward_calculation`, `test_constant_shares`
7. `test_monotonicity` raises one input at a time. A change to one fund affects its period measures and the pooled measures. The other fund's period row stays the same.
   - More income raises both summarized income rates and both differences, leaving both cost rates unchanged. More cost raises both cost rates and lowers both differences, leaving both income rates unchanged.
   - Higher opening reserves raise the adjusted income rate and adjusted difference. All other period fields except opening reserves stay the same, including the income, cost and denominator present values and all unadjusted measures. Annual income rates, cost rates and balances stay the same. Reserve ratios and depletion years may change.
   - A higher target raises the adjusted cost rate and lowers the adjusted difference. Apart from those two measures, the target and its present value, every output stays the same, including annual rows, separate payable rows and depletion years.
   - A larger denominator in one period year raises its present value for all three funds. None of the four summarized rates increases. Neither difference moves farther from zero, and each keeps its sign, including zero.
   - `test_later_ratios` raises income in one year. Ratios through that year stay the same. Later ratios on both paths and the separate payable ratio cannot fall where defined, if income doesn't depend on payments. Undefined ratios stay undefined.
8. Later income, cost and denominator changes leave period measures intact. `test_after_period`
9. Zero interest gives plain sums and agreement apart from convention labels. At a constant positive interest rate, the unadjusted summarized rates and their difference agree across conventions, but adjusted rates can differ. Varying rates can change unadjusted rates. `test_constant_rates`, `test_convention_witnesses`
10. Common scaling preserves rates, balances, differences and ratios, if no tax follows the payment. Scaling only denominators divides rates, balances and differences by that factor and preserves ratios. `test_scale`
11. With zero income and interest and positive cost, paid cost equals scheduled cost times min(1, payable ratio). `test_reserves_alone`
12. Where defined, the payable ratio is at least the scheduled ratio and equals it through the first shortfall year. In the year after a shortfall the payable ratio is zero, or `None` at zero cost; if the tax on paid benefits swaps between two values, the few cents that stay in the fund show in it. The separate payable ratio is at least the pooled scheduled ratio where defined. `test_annual_measures_and_paths`, `test_shortfall_and_pooling`
13. Every defined measure has exact Fraction type. Only zero costs yield undefined ratios. `test_period_reconciliation_and_forward_calculation`, `test_annual_measures_and_paths`
14. Generator inputs give the same result in one accounts call. The summary uses each mapping's public lookups. Changing either fund's opening reserves or target during any input stream leaves the result unchanged. `test_generators_and_single_call`, `test_mapping_lookups`, `test_snapshot_before_iteration`
15. The tests check the error type for missing and invalid inputs and for errors from the accounts. A repeated denominator year raises `DuplicateDenominatorError` whether the amounts agree or conflict. `test_required_inputs`, `test_exact_integer_inputs`, `test_summary_errors`, `test_account_errors_pass_through`
16. Repetition and independent input permutations preserve results. `test_determinism_and_order`
17. A forward calculation from raw inputs reproduces every period field. `test_period_reconciliation_and_forward_calculation`, `forward_period`
18. Rates with 64-bit or 8-bit parts give the same period fields as rates built from plain integers under both conventions. Every returned fraction has built-in integer parts. `test_fixed_width_interest_rates`
19. A string subclass that always compares unequal still gives the exact opening-balance discounts and a plain string on every row. `test_interest_convention_snapshot`

`test_the_summary_hands_on_the_tax_on_paid_benefits`,
`test_the_summary_holds_the_one_result_that_it_was_made_from`,
`test_the_reserve_left_by_a_smaller_payment_reaches_the_next_ratio` and
`test_a_taxed_shortfall_without_a_function_stops_by_name` check the tax on
paid benefits. `test_two_year_period` and `test_year_zero_ends_period_early` check hand
calculations. `test_kind_labels_only` and `test_reporting_and_immutability`
check labels, percentage conversion and read-only records.
