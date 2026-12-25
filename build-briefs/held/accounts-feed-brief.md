# Feed the yearly program table into the trust fund accounts

## 1. What it's for

A draft adds up a run's payments, contributions and tax on benefits by year and trust fund, and the accounts for Old-Age and Survivors Insurance (OASI) and Disability Insurance (DI) have merged. Nothing connects them, and the table lacks administrative costs and the railroad exchange. After this pull request one call gives reserves, yearly rates and years of depletion, with each year's refused shares beside them.

## 2. What to build

`src/populace_dynamics/trust_fund_feed.py`. Flows are a calendar year's sums, in cents of that year's dollars; reserves and targets are balances in cents. No argument has a default. Copy each iterable first: the accounts run several times.

**Inputs**

- `table`: `ProgramYear` rows. Their module, `yearly_program_table.py`, is still a draft: import nothing from it, read these fields by name, and test with a stand-in: `year`; `paid_oasi`, `paid_di`; `contributions_oasi`, `contributions_di`; `tax_oasi`, `tax_di`, `tax_fund_unresolved`, `tax_hi`; `earnings`, `earnings_unresolved`; `odd_year_carry_affected`; `payment_coverage`, `payroll_coverage`, `tax_coverage`, each with `refused_rows` and `refused_share` (by weight). Amounts are exact `Fraction` cents, or `None` if unknown; taxes can be negative.
- `payroll`: the `AnnualPayroll` rows of `build_annual_payroll` (`covered_payroll.py`) for the same people.
- `outside`: for each fund and year one frozen `OutsideAmounts(fund, year, administrative_cost, railroad_exchange, other_cost, other_income, source)`, in integer cents. `source` says where the four come from, and why one is 0.

**Rules**

- **Cost** is what's paid plus the first three outside amounts. The railroad exchange (45 U.S.C. 231f(c)(2)) is positive if the fund pays. Vocational rehabilitation (`docs/design/f4_trust_fund_summary.md`) and lump-sum death payments go into `other_cost`.
- **Income** is contributions, the fund's tax on benefits and `other_income`: general fund reimbursements and nonresidents' tax, never interest. `tax_hi` belongs to Hospital Insurance (HI): show it, outside the accounts.
- **Tax without a fund.** `tax_fund_unresolved` comes from units that both funds pay. Pub. L. 98-21, section 121(e)(1)(A), gives "each payor fund" the tax on its own payments, but no rule divides one unit's tax. Run everything twice: all years' amounts to OASI, then all to DI.
- **Whole cents.** The accounts take only `int`. Add exactly, then round once with Python's `round` (ties to even): each fund's income without the unresolved tax, its cost, the unresolved tax by itself, and taxable payroll.

**Functions**

- `feed_years(table, payroll, outside)` returns a `FeedYear` for each year, ascending: exact `income_oasi`, `income_di`, `cost_oasi`, `cost_di`, `tax_fund_unresolved`, `tax_hi`, `taxable_payroll` (`weighted_taxable_payroll`), `earnings_unresolved`, `losses_unresolved` (`unresolved_se_loss_magnitude` of the payroll), the coverages, `odd_year_carry_affected`, both `sources`, `complete` (true if no row is refused and the three unresolved amounts are 0) and `complete_so_far` (true if this and every earlier year is complete, because reserves carry over).
- `annual_flows(years, unresolved_to)` returns `AnnualFlow` records (`trust_fund_accounts.py`); `unresolved_to` is "OASI" or "DI".
- `run_accounts(table, *, payroll, outside, opening_reserves, interest_rates, interest_convention, last_year, targets)` returns `AccountsRun(years, to_oasi, to_di)`. Each of the last two is an `AssignedRun(accounts, summary)`: what `account_funds` and `summarize_funds` (`trust_fund_summary.py`) return for the same flows, with `AnnualDenominator`s of taxable payroll and the kind "taxable_payroll". The last five arguments pass through; targets are for the end of `last_year`. A rate is a yearly share: 5 percent is `Fraction(1, 20)`.
- `run_table(run)` returns a data frame, a row for each `unresolved_to` and row of `accounts.rows`: its `fund`, `year`, `path` and `MONEY_FIELDS`; its path's reserve ratio; on scheduled rows `income_rate` and `cost_rate`, on payable rows the fund's depletion year, missing elsewhere; and the year's three refused shares, three unresolved amounts, `tax_hi`, `odd_year_carry_affected`, `complete` and `complete_so_far`. Money is in float dollars; rates, ratios and shares are floats, 1 for 100 percent.

## 3. What it refuses

A year with refusals runs, but isn't `complete`: totals cover answered rows and are never scaled up (`docs/design/mortality_groups_financing.md`, section 5.1). Errors of the called modules pass through; new ones derive from `AccountsFeedError(ValueError)` and name the year, if there's one:

- `UnknownAmountError`, checked first: an amount of the table is `None`. It lists every such year and field.
- `TableFieldError`: a missing field, an amount or refused share that's neither `Fraction` nor `int`, or a share outside 0 to 1.
- `YearMismatchError`: a year twice, or payroll or outside amounts that don't match the table's years one to one.
- `FundNameError`: a fund other than "OASI" or "DI" in an outside amount or as `unresolved_to`.
- `PayrollMismatchError`: the payroll's `total_contributions`, `total_earnings` or `unresolved_earnings` differs from the table's.
- `OutsideAmountError`: `None` or no `int`, a negative amount other than the exchange, a blank `source`.
- `NegativeTotalError`: a fund's income or cost below 0 before rounding, in either run.
- `RateUnitError`: an interest rate above 1.

## 4. Tests, written before the code

`tests/test_trust_fund_feed.py`: each error of part 3, and by hand, OASI/DI, in dollars (cases 2 and 3 and the draws build `AnnualPayroll` directly):

1. **One year,** 2030, checked in `run_table` too. Payroll from `build_annual_payroll`: rates 6.2, 6.2 and 12.4 percent, net-earnings rate 15.3, maximum 100,000, thresholds 400 and 100. Weight 10: wages 60,000. Weight 5: wages 90,000, self-employment 20,000. Weight 4: 30,000 unresolved. That's taxable payroll 1,100,000 and earnings 1,270,000. The table: paid 57,300/54,000, contributions 116,600/19,800, tax 1,538/−70, unresolved 2,154, HI 2,135; refused shares 48, 5 and 30 percent. Administration 500/400, exchange 150/−200, other cost 50/0, other income 62/166. Opening reserves 10,000/32,000, interest 5 percent (`opening_balance`), targets 40,000/10,150. Costs 58,000/54,200. Scheduled closing with the tax to OASI: 72,854/−704, DI depleted in 2030. To DI: 70,700/1,450, no depletion. Combined in both: closing 72,150, income rate 12.75 percent, cost rate 10.2, adjusted difference 2.
2. **Rounding,** in cents. Contributions 1,000⅓/500½, OASI tax ⅓, unresolved 1½. Income 1,003/500, then 1,001/502.
3. **Two years,** all outside amounts, interest and targets 0, `last_year` 2030. Each year: earnings 10,000, all taxable; contributions 900/100. Opening reserves 600/50. Paid 500/100 in 2030 and 2,000/100 in 2031, when unresolved tax is −40. OASI's shortfall in 2031 is 140, then 100; combined 90 in both. The combined adjusted difference is 10.5 percent. With that tax 0 and a refused row in 2030, 2031 is `complete` but not `complete_so_far`.

Properties, on one to six years drawn with `numpy.random.default_rng(20311224)`:

- In both runs a year's income is within 1.5 cents of the exact contributions, other income and tax except HI's, and the combined rows are equal.
- Shuffled generators give the same result. A larger refused share moves no amount.

Independent check: on drawn whole cents, a loop over the raw fields, calling none of these modules, gives the scheduled closing exactly: `(1+r)*B+I-C`, or `(1+r)*B+(1+r/2)*(I-C)` for mid-year flows.

Name a test that catches each fault: unresolved tax dropped (case 1 closes at 69,996); HI's tax given to OASI; the exchange's sign turned (DI's cost 54,600); earnings as the denominator (11.04 percent); `None` read as 0.

## 5. What it must not touch

Change no existing file: `src/populace_dynamics` is sealed, except what `POST_REVIEW_SOURCE_EXCLUSIONS` in `scripts/first_estimates_birth_evidence.py` lists. Don't edit that script or `tests/tier_counts.json`: the owner adds both lines before merging; until then two GitHub checks fail for that reason alone.

## 6. What stays open

- Dividing the tax of units paid by both funds. The two runs bracket the answer only if no such unit's tax is negative, which the table's sum can't show.
- No limit on refused shares is frozen, so none is set. Payments and payroll leave out different people, so an incomplete run's depletion can come too early or too late.
- Once the table has merged, a real `ProgramYear` should run through this.

It claims nothing about real funds. By the financing note's section 8, no 75-year figure is published before its gate passes.

**How to work.** Branch from `master`. Python 3.14, NumPy, pandas, pytest; no new dependency. Run your new tests and the test files of the modules that you call, not the whole suite. Format with Black at 79 characters and Ruff. Use invented data only: no survey file, no download, no result of the project's own comparisons, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md` or `paper/`. If the law, a table or this brief leaves two readings, take none: raise a named refusal, and list the question in the pull request. Open a draft pull request with a plain title of at most ten words, and a description of at most 250 words: what it does, what it refuses, how it was tested with the numbers, what stays open, and which AI model wrote it. It needs an independent review before it merges, so leave it a draft and stop when its tests pass.

## Added on 24 December, after all pieces were read together

This replaces what the sections above say about the same thing. Each rule gets a test of its own, written first.

Each fund's tax on benefits goes into `AnnualFlow.benefit_tax`, never into `noninterest_income`: only the funds' part, by the rule from before 1993. It may be negative. `run_accounts` takes `paid_benefit_tax`, the tax if only so much of the cost is paid, and passes it on. In case 3, OASI's shortfall of 140 and the combined 90 belong to the old rule. This piece waits for that change in `trust_fund_accounts.py`.
