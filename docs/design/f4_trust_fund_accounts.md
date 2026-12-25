# F4 trust-fund accounts

## Scope

The engine rolls caller-supplied annual flows forward. It reads no files,
projects no flows and imports only the standard library. All fixtures are
INVENTED. The engine makes no population, national-total, calibration or
projection claim and describes no actual fund or year. It implements the
accounting-conformance scope that the [design](mortality_groups_financing.md)
sets for F4 in section 3.2. Until F5 is admitted, rule F of the design's kill
criteria (section 8) lets F4's accounts publish only invented-flow tests and an
arithmetic replication. This change publishes only invented-flow tests. It
publishes no long-horizon financing estimate and makes no admission claim.

Summarized rates, trust-fund ratios, the actuarial balance and any definition
“as the Trustees Report defines” remain out of scope. A later change needs a
cleared definitions extract for them. This note supplies no formula for them.

## Frozen interface

`src/populace_dynamics/trust_fund_accounts.py` exposes these frozen records:

- `AnnualFlow(fund, year, noninterest_income, scheduled_cost, benefit_tax)`
  accepts `OASI` or `DI`, a built-in integer year and built-in integer cents.
  `noninterest_income` and `scheduled_cost` are non-negative. `benefit_tax`
  is the income tax on the fund's scheduled benefits of the year, in built-in
  integer cents, and has no default. `noninterest_income` leaves it out. It
  may be negative, but not by more than `noninterest_income`.
- `AnnualRate(year, rate)` accepts a built-in integer year and a non-negative
  `fractions.Fraction`. Each year's rate applies to both funds. The engine
  rebuilds each rate from plain integers, because a NumPy integer inside a
  `Fraction` keeps fixed-width arithmetic.
- `AccountRow(fund, year, path, opening_reserves, noninterest_income,
  interest, scheduled_cost, cost_paid, shortfall, closing_reserves,
  benefit_tax)` records every money field as a `Fraction` of cents. `path`
  names `scheduled` or `payable`. `benefit_tax` is the tax that the path
  really used, and `noninterest_income` includes it.
- `AccountResult(rows, separate_payable, depletion_years)` holds tuples of
  rows and a read-only mapping of fund names to depletion years or `None`.

The entry point is:

```python
account_funds(
    flows: Iterable[AnnualFlow],
    *,
    opening_reserves: Mapping[str, int],
    interest_rates: Iterable[AnnualRate],
    interest_convention: Literal["opening_balance", "mid_year_flows"],
    paid_benefit_tax: PaidBenefitTax | None = None,
) -> AccountResult
```

The function `(fund, year, cost_paid) -> tax` works in whole cents and is
asked for `OASI`, `DI` and `OASDI_combined`, only in a year that falls short,
and there also when the scheduled tax is 0. `summarize_funds` hands it on. It
returns the tax on benefits if only `cost_paid` of the year's scheduled cost is
paid, and the scheduled tax if all of it is paid. Whoever writes it knows which
part of the cost is benefits, and must name a rule for how a shortfall falls on
people; we know of none in the statute.

A scheduled tax of exactly 0 needs no function: a fund without tax on its
benefits has none on smaller benefits either. The engine sees only the sum,
though. A 0 can also come from amounts that cancel out, such as 10 and -10, and
then a smaller payment can bring tax that nobody asks for. So a caller whose
taxes can be negative supplies the function.

The caller supplies exactly `OASI` and `DI` opening reserves, non-negative
integer cents. Both funds must cover the same nonempty contiguous range;
rates must cover exactly that range. Iterables may arrive in any order and
may be generators. The engine sorts by year and does not mutate inputs.
The engine reads each input once and works from that copy.
Constructing a record stores values; `account_funds` validates them.

`rows` contains six rows per year: scheduled OASI, DI, `OASDI_combined`,
then payable OASI, DI, `OASDI_combined`. The scheduled combined row sums
the separate scheduled rows in every money field. The engine independently
runs the payable combined account with summed income, cost and opening
reserves, and asks for its tax as `OASDI_combined`. `separate_payable`
contains one `OASDI_separate` payable row per year, summing the separate
funds in every money field. It allows callers to compare pooling with
separate accounting without confusing either result.
Metadata labels identify rows; the sum identities concern the eight money
fields. The engine reports depletion for OASI, DI and `OASDI_combined`.

`rows_to_floats(rows)` returns a tuple of dictionaries. It retains `fund`,
`year` and `path` and converts the eight money fields to float **cents**.
This is the sole floating-point boundary. Binary conversion can lose
precision; an amount outside float's range can raise `OverflowError`.
Account amounts retain exact fractions. The tax function receives the payment
rounded down to whole cents. The engine rounds no security yields.

## Named refusals

Every domain refusal derives from `AccountInputError`, a `ValueError`:

| Error | Caller input that the engine refuses |
| --- | --- |
| `ExactValueError` | Wrong record type; non-integer year, flow, benefit tax or reserve; non-`Fraction` rate |
| `NegativeFlowError` | Negative noninterest income or scheduled cost; income and tax on benefits together below 0, scheduled or paid |
| `PaidTaxMissingError` | A year whose scheduled tax on benefits isn't 0 falls short and `paid_benefit_tax` is `None`; the message names fund and year. The pooled account needs the function if either fund's tax isn't 0 |
| `PaidTaxInvalidError` | `paid_benefit_tax` returns something other than a built-in integer, or, asked about the full scheduled cost, something other than the scheduled tax |
| `PaidTaxUnsettledError` | No stable tax on paid benefits after 100 rounds |
| `NegativeOpeningReservesError` | Negative opening reserves |
| `NegativeRateError` | Negative rate |
| `DuplicateYearError` | Repeated year within one fund or within the rate series |
| `YearGapError` | An internal gap in the matching fund ranges |
| `FundYearMismatchError` | Different fund ranges, including one missing fund |
| `RateYearMismatchError` | Missing or extra rate year |
| `InvalidFundError` | A flow names a fund other than OASI or DI |
| `OpeningFundsError` | Opening reserves have missing or extra fund keys |
| `EmptyYearsError` | No annual flows |
| `InvalidInterestConventionError` | An unsupported convention name |

The engine rejects floats, booleans, strings and integer-valued fractions
where it requires built-in integers; it also rejects integer rates. It
never coerces an invalid exact input. Omitting the required convention
raises Python's `TypeError`. When several defects coexist, the engine
reports the first validation defect it reaches.

## Annual arithmetic and the closed-form solve

Let B denote the path's opening reserves, I all income without interest, C
scheduled cost, P cost actually paid, r the year's common rate, J interest
and E closing reserves. The engine always uses E = B + I + J − P and records
shortfall C − P. Next year's B equals this year's E.

The scheduled path sets P = C, including after reserves become negative.
Under `opening_balance`, J = rB. Under `mid_year_flows`,
J = r[B + (I − P)/2]. A negative interest base produces an interest charge.
For fixed rates the scheduled path remains linear in opening reserves,
income and cost.

The payable path chooses the smaller of scheduled cost and payment capacity.
With `opening_balance`, capacity is (1 + r)B + I. With `mid_year_flows`, a
shortfall year ends at zero, so:

```text
P = B + I + r[B + (I − P)/2]
P(1 + r/2) = (1 + r)B + (1 + r/2)I
capacity = [(1 + r)B + (1 + r/2)I] / (1 + r/2)
P = min(C, capacity)
```

The denominator is strictly positive for every allowed rate. Substitution
into the interest definition gives exact zero closing reserves when the
fund runs short, unless the tax swaps.

I holds the tax on benefits, which depends on P. In a shortfall year the
engine works out P with the scheduled tax, asks for the tax on P rounded down
to whole cents, and repeats until the tax repeats. If rounding makes it swap
between two values, the smaller payment holds and the difference stays in the
fund. A tax that neither repeats nor swaps within 100 rounds is refused.
Whenever a round asks about P = C, the answer has to be the scheduled tax.

The engine carries no shortfall to a later year. Positive
later income can fund full payment even after an earlier shortfall. It
allows every non-negative exact rate, including rates greater than one.

The module's **operational definition** of depletion is the first year
within the input range when payable cost paid falls below scheduled cost.
An exact zero closing balance after full payment does not count. `None`
means no such shortfall within the supplied range, not a claim about later
years. A later source-based definition may replace this choice.

## Statutory context and choices

The text of 42 U.S.C. 401 provides the legal context:

- Subsection (a) creates the OASI trust fund and specifies amounts credited
  to it. The caller supplies its income; the engine derives no tax flow.
- Subsection (b) separately creates the DI trust fund and specifies its
  credits. The engine therefore maintains a distinct DI account.
- Subsection (d) directs the Managing Trustee to invest assets not needed
  for current withdrawals in specified interest-bearing obligations and
  describes security-level yields and terms. It does not choose either
  annual timing convention offered here. The caller chooses one explicitly;
  this note claims neither as a Trustees method and models no securities.
- Subsection (f) credits interest and redemption or sale proceeds to the
  fund holding the obligations, respectively. The separate paths credit
  interest to each originating account. The engine models no securities
  transactions; callers must avoid treating redemption of existing principal as
  new income.
- Subsection (h) directs specified disability benefits to DI and the other
  covered benefits to OASI. The separate payable accounts respect fund
  separation. `OASDI_combined` is an analytical pooling scenario, not an
  assertion that either fund may spend the other's assets under this text.
- Subsection (l) authorizes borrowing during a specified historical period
  and prescribes interest, repayment and reporting conditions. It supplies
  no standing permission to pool reserves in every caller-supplied year.
  The engine implements no interfund transfer or loan and does not attempt
  to reproduce that historical borrowing program.

These subsections do not supply the module's annual shortfall rule or its
operational depletion definition. The job specifies those accounting
choices. The combined scenario does not implement a statutory merger.

Scheduled cost and noninterest income are inputs. The engine does not know
whether they include benefits, administrative expenses, the railroad
interchange or general fund transfers. The caller must choose their contents
and avoid double counting. A caller who needs fund-specific rates must run
funds separately, for example by pairing the active fund with a zero-flow,
zero-reserve second account and supplying the active fund's rate series. The
`OASDI_combined` run does not apply across funds with different rates.

Income tax on benefits follows what each path pays. The note to 42 U.S.C.
401 credits a fund with the tax due on "payments from such payor fund", so
benefits that aren't paid bring no tax. The part of the tax that the 1993 law
gives to Hospital Insurance stays outside.

## Invariants and tests

All tests live in `tests/test_trust_fund_accounts.py` and use INVENTED
inputs. Hypothesis generates bounded integers, at most eight years per
example and whole basis-point rates with small denominators. Each property
uses at most 100 examples, no deadline, default health checks and the
explicit, reuse, generate, target and shrink phases. An example separately
checks a forty-year range.

| Invariant | Test |
| --- | --- |
| Exact roll-forward and opening-to-prior-closing continuity on both paths and all funds | `test_path_invariants_and_independent_recomputation` |
| Payable cost never exceeds scheduled; paid plus shortfall equals scheduled | `test_path_invariants_and_independent_recomputation` |
| Payable reserves never go negative; both paths agree before the first shortfall | `test_path_invariants_and_independent_recomputation` |
| Every scheduled combined money field equals OASI plus DI | `test_path_invariants_and_independent_recomputation` |
| More income never lowers current or later reserves or advances depletion, including combined | `test_monotonicity_in_income_and_cost` with `income` |
| Lower cost has the same monotonicity | `test_monotonicity_in_income_and_cost` with `cost` |
| Zero rates make conventions agree; positive flows and rate can distinguish them | `test_zero_rate_conventions_agree`; `test_positive_rate_conventions_differ` |
| Combined equals separate before either shortfall; combined depletion never precedes the earlier separate depletion; combined closing never exceeds separate closing | `test_combined_against_separate` under both conventions |
| At zero rates, cumulative combined payment never falls below cumulative separate payment | `test_zero_rate_cumulative_combined_payment_bound` under both conventions |
| Mid-year shortfall solution satisfies its defining equation exactly | `test_closed_form_substitution` |
| Asked about full payment, the function has to give the scheduled tax, in each fund and in the pooled account | `test_full_payment_has_to_bring_the_scheduled_tax`; `test_every_account_compares_both_ways` |
| A given function is asked when the scheduled tax is 0; without one, a tax of either fund stops the pooled account | `test_a_function_is_asked_when_the_scheduled_tax_is_zero`; `test_a_tax_of_one_fund_alone_needs_the_function_in_the_pool` |
| Only paid benefits bring tax, on each account by its own payment | `test_only_paid_benefits_bring_tax`; `test_each_account_asks_for_the_tax_on_its_own_payment`; `test_paid_tax_invariants_and_independent_solution` |
| If the tax swaps between two values, the smaller payment holds and the difference stays in the fund | `test_a_tax_that_swaps_takes_the_smaller_payment` |
| A tax that settles in round 100 is accepted, and one that needs more is refused | `test_a_tax_has_100_rounds_to_settle`; `test_a_tax_that_goes_round_three_payments_never_settles` |
| The function gets the payment rounded down to whole cents | `test_the_function_gets_whole_cents_rounded_down` |
| Repeat calls and arbitrary input row orders preserve results | `test_determinism_and_row_order` |
| A separate end-balance recurrence reproduces every exact field for each account and path | `test_path_invariants_and_independent_recomputation` with `independent_path` |

The rows on more income, on lower cost and on pooled against separate
accounts hold for income that doesn't depend on payments. Their tests set no
tax on benefits. A tax that follows the payment can break them. Two examples:

- **Pooling can pay less, at zero rates too.** Each fund costs 100. OASI has no
  income and no tax. DI has income of 90 and tax of 10 percent of what it pays.
  Separate accounts pay 100: DI alone gets 90 + 10. The pool cuts both funds by
  the same share, so its tax is 5 percent, and in whole cents it pays
  90 + 4 = 94. `test_pooling_can_pay_less_when_the_tax_follows_the_payment`
- **More income can leave less.** A tax of 1 on payments up to 100 and of 0
  above swaps at income of 100, and 1 cent stays. Income of 101 is paid out in
  full. `test_more_income_can_leave_less_when_the_tax_swaps`

The independent calculation derives a scheduled end balance from the
opening and flows, clamps the payable end balance at zero, then recovers
paid cost and interest. It does not call engine helpers.

Hand-calculated examples cover a never-short fund, a large-cost shortfall
followed by recovery, zero opening reserves and one short fund whose pooled
account can pay in full, under both conventions. Additional tests check
all named refusals, exact exhaustion, large exact inputs, a forty-year
horizon, immutable outputs and the reporting boundary.

Pooling need not increase payment in **every year**. The pinned INVENTED
zero-rate case opens OASI at 0 and DI at 100 cents, gives neither income,
and supplies OASI costs 50 then 0 and DI costs 0 then 100. Separate accounts
pay 0 then 100; the combined account pays 50 then 50.
`test_combined_need_not_pay_more_each_year` checks both conventions.

No positive-rate cumulative bound applies: pooling can give up interest
by spending reserves sooner. `test_positive_rate_has_no_cumulative_payment_bound`
pins an INVENTED two-year case under both conventions. These are examples
of deliberately excluded claims, not exceptions to the stated invariants.

A bounded enumeration minimized the positive-rate example within the
zero-income, two-year family: DI opens at 1 cent, OASI costs 1 then 0 and
DI costs 0 then 2, at rate 1/10. It ordered candidates by the sum of opening
reserves and the two positive costs, then by their tuple, searching opening
and early cost from 0 through 3 and later cost from 0 through 4. Under
`opening_balance`, cumulative separate payment is 121/100 and combined
payment is 111/100 cents. Under `mid_year_flows`, those payments are
121/105 and 221/210 cents. The tests pin this executed example. No required
invariant produced an unexpected counterexample.
