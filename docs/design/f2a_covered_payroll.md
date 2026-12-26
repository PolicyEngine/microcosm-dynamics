# F2a covered-payroll arithmetic

## Scope

F2a admits statutory conformance of taxable-payroll arithmetic for classified
components. It consumes invented people and caller-supplied classifications,
joint probabilities, weights and yearly parameters. It classifies nothing,
fits nothing, reads no file and makes no claim about any population or any
national total. Projection and population work remain outside this admission.

## Frozen interface

The standard-library module `populace_dynamics.covered_payroll` exposes:

- `StatusProbabilities(covered_wage, covered_self_employment, noncovered,
  unresolved)`: four nonnegative integer numerators that sum to `2**20`.
- `EarningsComponent(amount_cents, probabilities, se_unit)`: signed integer
  cents and one statutory unit, `ordinary` or `church_employee`. All ordinary
  trades and businesses share the ordinary unit; callers cannot give each
  business a separate threshold. Every component names a unit even when its
  supplied status rules out self-employment.
- `JointOutcome(statuses, probability)`: a tuple with one of the four status
  names per component and an exact `Fraction` probability (integer zero and
  one also work). The joint probabilities must sum to one exactly and their
  marginals must equal every component's vector. The module preserves the
  caller's dependence pattern; it never constructs a dynamic program.
- `independent_joint_outcomes(components)`: an exhaustive independent-product
  helper for invented inputs and tests only, including the empty product.
- `PayrollParameters(taxable_maximum_cents, employee_rate, employer_rate,
  self_employment_rate, net_earnings_tax_rate, se_threshold_cents,
  church_threshold_cents)`: every argument is required. The last rate is the
  sum of the year's basic self-employment OASDI and HI rates, excluding the
  additional HI rate. The module computes `1 - net_earnings_tax_rate / 2`.
  Callers supply rates as `Fraction` or integer, between zero and one, and
  supply nonnegative integer-cent caps and thresholds. No rate schedule or
  default parameter exists, including for years whose statutory rates differ.
- `PersonYear(person_id, year, weight, components, outcomes,
  odd_year_carry_affected)`: a nonempty string identifier, integer year,
  rational weight of 0 or more, immutable component/outcome tuples and explicit
  carry flag. A person of weight 0 keeps a row and adds nothing to a weighted
  sum; `NoWeightError` refuses a year in which all weights are 0. `compute_person_year(person, parameters)` returns `PersonPayroll`.
- `build_annual_payroll(people, parameters_by_year)`: returns an immutable tuple
  of `AnnualPayroll` rows sorted by year, rejects duplicate person-years and
  requires a parameter entry for every observed year. After checking each
  item's type and rejecting duplicate person-years, it raises
  `PayrollInputError` if any entries are missing, listing the missing years
  in ascending order before computing any row. It emits no missing year.
- `report_payroll(row)`: the sole float boundary; returns a flat dictionary
  with money in dollars, rational counts/weights/probabilities as binary64,
  and unchanged identifiers, years, booleans and integer person-year counts.

`PayrollInputError` names invalid inputs. `NegativeCoveredWageError` refuses
any covered-wage probability on a negative component. `ChurchEmployeeLossError`
refuses any covered-self-employment probability on negative church income,
because that unit represents gross church employee income without deductions.
The module rebuilds each fraction from plain integers and refuses substitutes
for its input types.
It accepts `str` subclasses such as NumPy strings and `StrEnum` members and
stores each text input as a plain `str`.

## Channels and units

`PayrollAmounts` holds exact rational cents under the covered-earnings estimand
names: `covered_employee_wages_uncapped`, `covered_se_gains_pre_loss`,
`covered_se_loss_magnitude`, `covered_se_net_earnings_pre_seca`,
`covered_seca_base_uncapped`, `noncovered_earnings`,
`noncovered_se_loss_magnitude`, `unresolved_earnings`,
`unresolved_se_loss_magnitude`, `oasdi_taxable_wages_person`,
`oasdi_taxable_se_person` and `oasdi_person_taxable_payroll`.
It also holds `total_earnings`, `employee_contributions`,
`employer_contributions`, `combined_contributions`,
`self_employment_contributions` and `total_contributions`.
Benefit-only and benefit-creditable fields do not belong to this interface.

Noncovered and unresolved earnings are signed sums of their assigned amounts.
Their loss-magnitude fields separately describe the negative portions; a caller
must not subtract those magnitudes again. Covered gains and losses remain
separate even when their signed net equals zero. Conservation means wages plus
signed covered self-employment net plus signed noncovered and unresolved
amounts equal `total_earnings`, before any deductions or thresholds.

`PersonPayroll` adds the identifier, year, weight, carry flag and exact
`covered_earner_probability`: wages are positive or an eligible uncapped
self-employment base is positive. This includes a positive wage earner when the
supplied cap is zero. Annual rows weight every monetary channel and add the
shared `RevenueAnnualRow` fields. `weighted_taxable_payroll` aliases the annual
weighted `oasdi_person_taxable_payroll`. Unweighted covered-earner counts are
sums of earner probabilities; weighted counts multiply those probabilities by
weights. Realized statuses produce realized counts. The employee, employer and
combined contribution fields concern wages; `total_contributions` adds the
self-employment leg. The annual carry flag is the OR of supplied row flags.

Source amounts must fit signed 64-bit integer cents. Intermediate sums, products
and expectations use arbitrary-precision integers and `Fraction`. The module
applies no cent rounding. `report_payroll` alone converts to round-to-nearest,
ties-to-even binary64, after dividing monetary cents by 100 exactly.

## Statutory ordering and limits

The supplied statute texts establish these rules:

1. 26 U.S.C. 1402(a) aggregates covered ordinary self-employment gains and
   losses. They never offset covered wages. Classification and any special
   elective or deemed earnings concepts must already be resolved upstream.
2. Under section 1402(a)(12), the deduction equals each unit's aggregate
   multiplied by half the sum of the basic 1401(a) and (b)(1) rates.
   Section 1402(b)(2) excludes the resulting net earnings only when they are
   strictly below the supplied threshold.
3. Section 1402(j)(1) keeps church employee gross income apart from other net
   earnings. Paragraph (2) applies its own threshold; paragraph (3) still
   allows the (a)(12) deduction. The module applies that deduction before the
   threshold. The parallel rules appear in 42 U.S.C. 411(i).
4. Section 1402(b)(1) lets wages consume the maximum first. Taxable wages equal
   `min(wages, cap)`; taxable self-employment equals the smaller of the eligible
   base and `max(0, cap - taxable_wages)`. One person-year maximum covers both.
5. Sections 3101(a), 3111(a) and 1401(a) apply the supplied employee, employer
   and self-employment rates to their respective taxable bases.

Section 3121(a)(1) applies its wage exclusion to remuneration paid by an
employer, with a successor-employer rule. Several employers can therefore owe
employer contributions on separate capped wage amounts whose sum exceeds one
person's maximum. This module has no employer identity and uses one consolidated
maximum for both wage contribution legs. Its employer leg cannot reproduce
those multiple-employer liabilities. HI tax stays out of scope except for the
basic HI rate's part in the net-earnings factor. The caller supplies the maximum;
the module does not calculate the indexing or rounding in 42 U.S.C. 430.

Statutory conformance examples cite the supplied sections and use their rates
with invented earnings and an invented maximum. At factor `1847/2000`, no
integer-cent aggregate produces exactly 40000 or 10000 net cents: equality
would require divisibility by 1847. Tests therefore use adjacent gross cents
around each statutory threshold and separately test exact equality using an
explicitly invented zero-deduction factor. They do not invent statutory rounding.

## Invariants and tests

- Taxable earnings remain nonnegative and cannot exceed the cap or covered
  nonnegative earnings: `test_bounds_conservation_and_contribution_legs` tests
  every enumerated outcome and its expectation. The covered bound uses wages
  plus gains; a loss in the ordinary unit cannot erase an eligible church base.
- Noncovered and unresolved amounts incur no tax:
  `test_noncovered_and_unresolved_never_taxed` covers positive and negative sums.
- Employee plus employer equals combined exactly:
  `test_bounds_conservation_and_contribution_legs`.
- Raising wages never raises taxable self-employment, the two taxable bases
  never exceed the cap, and self-employment losses cannot alter taxable wages:
  `test_wage_first_and_no_loss_offset` and the bounds property.
- Splitting an amount in one unit and coverage-state group preserves all
  channels: `test_splitting_aggregate_in_one_state_group`; the explicit
  `test_threshold_uses_aggregate_example` catches per-component thresholding.
- Channels conserve total cents in outcomes, expectations and annual rows:
  the bounds, status-exclusion and order properties call `assert_conservation`.
- `test_noncoverage_probability_monotonicity` raises a nonnegative component's
  noncoverage probability while holding other earnings fixed. It checks that
  expected taxable payroll never rises and checks taxable wages directly for
  a wage component. `test_isolated_se_noncoverage_monotonicity` checks taxable
  self-employment with no other earnings. Negative components
  themselves supply no taxable amount. Removing coverage from a loss can
  release another component's gain; this invariant does not claim that doing
  so lowers that other component's taxable amount. Raising the cap never lowers
  payroll: `test_cap_monotonicity` also includes signed components.
- Expectations equal independent brute-force arithmetic under independent and
  correlated laws: `test_independent_joint_enumeration` and
  `test_correlated_joint_enumeration`. `test_joint_nonlinearity_and_dependence`
  proves that capping expected earnings gives a different answer.
- Repeated computation and component, outcome and row reordering preserve the
  result: `test_determinism_component_outcome_and_row_order`.
- All-covered wage-only annual rows match every shared `RevenueAnnualRow`
  field for each report year with people when the caller's carry flags match
  the ledger's. The ledger reports zeros for an empty year and flags odd years.
  F2a omits empty years and uses the caller's flags.
  `test_differential_all_covered_wages` supplies invented frames and
  shaped parameter objects to `build_revenue_ledger`. It compares the reporter
  against that ledger at relative tolerance `2e-15`, absolute tolerance
  `1e-10` dollars or counts. The older ledger multiplies and sums floats; the
  reporter converts an exact rational once. These tolerances allow the final
  few binary64 ulps across those different operation orders.

Hypothesis uses bounded integer strategies, at most 80 examples per property
(12 for the ledger differential), no deadline and no explain phase. The tests
retain default health checks. CI covers the rest of the repository.
