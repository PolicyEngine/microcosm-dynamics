# Tax on benefits that were paid, and people of weight zero

Faults 21 and 45.

## 1. What it's for

After a trust fund runs dry it pays less than the scheduled benefits. The accounts still book the income tax on the scheduled ones, so they pay out 0.8 to 1.1 percent too much in every later year. And one person of weight 0 stops the payroll. No finished run uses either module. The projection from 2024 meets this when payroll and the funds join.

## 2. What to build

Files: `trust_fund_accounts.py`, `covered_payroll.py`, `tests/test_trust_fund_accounts.py`, `tests/test_trust_fund_summary.py`, `tests/test_covered_payroll.py`.

**The tax by itself (21).** The note to 42 U.S.C. 401 gives each fund the tax due on "payments from such payor fund", so what isn't paid brings no tax. That's the funds' part, by the rule from before 1993. What the 1993 law added belongs to Hospital Insurance and stays outside.

- `AnnualFlow` gets a fifth field, `benefit_tax`: cents, `int`, the tax on that fund's **scheduled** benefits of the year. It has no default, so nobody can leave the tax inside `noninterest_income` without having been asked. It may be negative, as tables of tax by fund can hold small negative sums; `noninterest_income` stays 0 or more, and so does the sum of the two.
- `account_funds` gets `paid_benefit_tax`: `None`, or a function `(fund, year, cost_paid) -> int` in cents, for `"OASI"`, `"DI"` and `"OASDI_combined"`. `cost_paid` is a whole number of cents. The function works out the tax if only so much of that year's cost is paid. Whoever builds it knows which part of the cost is benefits.
- **The scheduled path** takes `noninterest_income + benefit_tax`, as today's callers mean it.
- **The payable path:** first the same income. If the year's cost can be paid in full, nothing changes. If not:
  1. Start with the tax on the scheduled benefits. Work out what can be paid, `P`, with the formula that's there for the chosen interest convention.
  2. Round `P` down to whole cents and ask for the tax on it. Work out `P` again with that tax.
  3. Stop when the tax repeats. If it only swaps between two values (a cent's rounding can do that when the tax falls as the payment rises), take the smaller payment with the tax that belongs to it; the difference stays in the fund.
- `AccountRow` gets `benefit_tax` too: the tax that the path really used. `noninterest_income` stays the sum of all income without interest, so `trust_fund_summary.py` needs no change, and `MONEY_FIELDS` grows by one name.

**Weight 0 (45).** `PersonYear.weight` may be 0. Such a person keeps a row and adds nothing to a weighted sum. A negative weight is refused as before. `build_annual_payroll` refuses a year in which all weights together are 0, because every share would be undefined.

## 3. What it refuses

- `PaidTaxMissingError`: a year falls short, its `benefit_tax` isn't 0, and `paid_benefit_tax` is `None`. The message names fund and year. Without a shortfall no function is needed.
- `PaidTaxInvalidError`: the function returns something that isn't an `int`. More tax on a smaller payment isn't an error: with negative tax it's right.
- `PaidTaxUnsettledError`: the tax neither repeats nor swaps after 100 rounds.
- `ExactValueError` for a `benefit_tax` that isn't an `int`; `NegativeFlowError` if income and tax together are below 0.
- `NoWeightError` in the payroll.

## 4. Tests, before the code

By hand, in dollars:

| Case | Today | Right |
|---|---|---|
| 1. No reserves, no interest, payroll tax 18,000. One single person with 24,000 of benefits, 30,000 of other income, 12 percent bracket: tax on a payment P is 0.12 × (30,000 + P/2 − 25,000)/2 = 300 + 0.03 P | pays 19,020.00 | 18,865.98, tax 865.98 |
| 2. As 1, scaled by paid over scheduled cost instead | – | the trap: 18,798.96 |
| 3. As 1, reserves of 10,000 | 24,000 paid | the same, tax 1,020, no function asked |
| 4. As 1, `paid_benefit_tax=None` | 19,020.00 | `PaidTaxMissingError`: OASI, the year |
| 5. OASI short, DI rich, one year | one tax for both | OASI's tax follows its own payment, DI's stays; the combined path asks for `"OASDI_combined"` |
| 6. Three people of weight 2, 0 and 1 with 50,000 each | stops | 150,000 of weighted wages, three rows |
| 7. DI, no reserves, no interest, payroll tax 500, benefits 1,000, tax of −1.75 percent of what's paid | pays 482.50 | 491.40, tax −8.60 |
| 8. In cents: income 100, cost 200, scheduled tax 0; the function gives 1 up to a payment of 100, else 0 | – | the tax swaps: pays 100, tax 1, and 1 cent stays |

By hand for 1: P = 18,000 + 300 + 0.03 P, so P = 18,300/0.97 = 18,865.979. In cents: 19,020.00 → tax 870.60 → 18,870.60 → 866.12 → 18,866.12 → 865.98 → 18,865.98 → 865.98, stop. For 7: 482.50 → −8.44 → 491.56 → −8.60 → 491.40 → −8.60, stop.

Properties, over drawn flows, both interest conventions, one to six years:

- With `benefit_tax` 0 everywhere, every number equals today's for the same total income.
- `closing = opening + income + interest − paid` on every row, exactly, and `closing` is never below 0 on the payable path.
- The payable tax is never above the scheduled one when it's positive, and what's paid is never above the scheduled cost.
- Doubling all weights doubles all weighted sums; adding people of weight 0 changes none.

**Independent check:** solve cases with a tax of `a + b × P` in closed form with `Fraction`, `(reserves × (1 + r) + income + a) / (1 − b)` for `opening_balance`, and compare within a cent. For `mid_year_flows`, bisect on P with the accounting identity alone.

| Fault to plant | Test that catches it |
|---|---|
| tax scaled by paid over cost | case 1 against 18,798.96 |
| one round only | case 1: 18,870.60 |
| the scheduled path uses the lower tax too | case 1, scheduled row: 1,020 |
| DI's tax computed on OASI's payment | case 5 |
| weight 0 dropped from the rows | case 6 |

## 5. How finished runs keep their numbers

None uses them: no script imports `trust_fund_accounts`, and no open pull request changes either file. Every existing test call of `AnnualFlow` gains a `benefit_tax` of 0; amounts in the tests don't move. If one does, the change is wrong.

## 6. Who has to follow, and what stays open

- **`accounts-feed`** (no pull request yet) adds the tax to other income, and its case 3 holds the old rule. It waits for this change. Its `annual_flows` then fills `benefit_tax`, and its run hands on a function. The table of #705 gives the tax on benefits paid in full; for a smaller payment somebody has to run the tax rule again on smaller benefits. Until such a function exists, a run past depletion stops by name.
- **How a shortfall falls on people.** The function has to assume something: everybody's benefit cut by the same share is what the accounts have meant so far. The model has no law for it, because there is none.
- **`earnings-record`** refuses weight 0 by itself, and **#705** accepts it and then stops inside `build_annual_payroll`. Both have been told.
- Units paid by both funds: `accounts-feed` runs everything twice for them. That stays.

**How to work.** The briefs' `README.md` holds, except that this page names existing files that change.

## Added on 25 December: the summary belongs to this group

The sentence above that leaves `trust_fund_summary.py` alone no longer holds.

- `summarize_funds` takes `paid_benefit_tax` and hands it to `account_funds`, for each fund and for the pooled account. Without it, a taxed shortfall stops by name, as now.
- Test it with this page's first hand case, carried through the summary: the year's cost, the tax and the closing reserve are the same as from `account_funds` alone.
- `docs/design/f4_trust_fund_accounts.md` describes today's interface: the tax on scheduled benefits is an argument of its own, and the caller gives the tax on what's paid.

Whoever checks this group makes the change if it isn't there yet.
