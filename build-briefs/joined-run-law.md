# One law for the whole run: every yearly amount to 2100, from one wage index and one row of increases

## 1. What it's for

Microcosm Dynamics is PolicyEngine's open-source dynamic microsimulation model of US retirement and disability benefits. Its pieces are now joined into one run from 2024 to 2100, on made-up people first. A new package, `src/populace_dynamics/joined/`, holds the joining pieces.

Every piece needs amounts that change each year: the taxable maximum, bend points, the earnings test's limits, the price of a quarter of coverage, yearly increases, payroll rates. Today they come from three places, and for 2027 they disagree. The Trustees' report of June 2026 could only guess the wage index of 2025 and gives a maximum of $190,200. Social Security announced $192,300 in October. This piece makes one object with one set of amounts, and every later piece reads only that.

## 2. What to build

`src/populace_dynamics/joined/run_law.py`. It uses `JoinedRunError`, `exact_number` and `december_percents` of `joined/run_calendar.py` (pull request 773).

**`announced_baseline(report)`** lays the announced wage index of 2025 and the announced increase of December 2026 over a report. `report` is an object with the interface `Baseline` (`baselines/base.py`), for example `get_baseline("tr2026_intermediate")`. The result has the seven names that the pieces below read, and no others:

- `name`: the report's, with "+announced_2027" behind it. `vintage`: the report's, with the notice, 91 FR 67380.
- `awi(first, last)`: through 2024 the report's; 2025 is 72,800.33; from 2026 on the report's growth on that level. `with_announced("wage_index", …)` does this (`from_2024/announced.py` 85, pull request 742).
- `cola_rates(first, last)`: the report's `COLASeries`, a share for each December, with 0.036 for 2026 and a word on it in `provenance`.
- `cpiw_growth(year)`: the report's. The announced increase compares two third quarters, this one whole years.
- `ssa_parameters(params)`: the report's, with this wage index and with maximums after 2026 from `contribution_base` (`benefit_parameter_path.py` 100).
- `value_sources(year)`: the report's, with the notice for `awi` from 2025 on and for `cola` in 2026.

Deaths and births don't change with a notice, so the run takes them from the report itself.

**`RunLaw`** (frozen), one law for one run:

| Field | What it holds |
|---|---|
| `name` | text. Every table with money has a column `law`, and this is what stands there |
| `path` | `BenefitParameterPath` (pull request 706): `for_year(year)` gives maximum, bend points and limits |
| `ssa` | `path.ssa`, the `SSAParameters` that the payment rules take |
| `increases` | the year of a December → percent, a `Fraction` in tenths, 1983 to 2100 |
| `quarter_amounts` | year → whole dollars, 1978 to 2100 |
| `exempt_amounts` | `path.exempt_amounts`, for the earnings test |
| `payroll` | year → `PayrollParameters` (`covered_payroll.py` 168), 2013 to 2100 |
| `fund_rates` | year → `FundRates(oasi, di)`, shares of taxable pay, employee and employer together |
| `wage_index` | year → dollars as a `Fraction`, 1951 to 2100 |
| `price_index` | year → `Fraction`, 1983 to 2100, 2024 is 1 |
| `announced_2027`, `quarter_gaps` | whether 2027 was checked against the notice; `QuarterAmounts.gaps` |

All mappings are read-only.

**`run_law(name, baseline, params, tax_rates, *, wage_index_pins, increase_pins, announced_2027) -> RunLaw`.** No default for any argument. In this order:

1. `build_parameter_path` (321) with the baseline and the pins, which name the notice beside the report's own sources (`tr2026_source_pins`, 383). The notice's address and hash are in `data/external/fr_2026_21796/provenance.md` (742). In most tests `tr2026_source_pins()` is enough.
2. `project_quarter_amounts(wage_path_from_baseline(baseline, 2098), 2100)` (`track_b/quarter_amounts.py`, pull request 695).
3. `increases` from `path.december_percent(year)`, checked by `december_percents`.
4. `payroll_parameters` and `fund_rates`.
5. The two indexes. A year's prices are those of the year before times 1 + `cpiw_growth(year)` / 100, exactly.
6. With `announced_2027=True` the nine amounts of 2027 in `ANNOUNCED` have to come out of the baseline's wage index to the dollar, and `increases[2026]` has to be 18/5. **The nine amounts alone would hide a wrong increase:** they only need one above 0. With `False` a run has to print that 2027 isn't the announced one.

**`load_tax_rates()`** reads `data/external/ssa_oasdi_tax_rates_2026.json`: periods with `first_year`, `last_year` (missing: open), and for `employee_employer_each` and `self_employed` the percents `oasi`, `di`, `total`.

**`payroll_parameters(path, tax_rates) -> dict[int, PayrollParameters]`.** The maximum and both limits are in **cents**, the rates are shares as a `Fraction`:

- employee and employer 31/500 each, self-employed 31/250, from the file through `exact_number(…) / 100`.
- `net_earnings_tax_rate`: the self-employed rate plus 29/1000 for hospital insurance (26 U.S.C. 1401, 1402(a)(12)).
- limits of $400 (1402(b)(2)) and of $100 for church pay (1402(j)(2)(B)).
- 2013 is the first year: in 2011 and 2012 employees paid less.

**Two methods, so that amounts of different years can be compared:**

- `in_prices_of(amount, year, other_year)`: what `amount` of `year` buys in dollars of `other_year`.
- `over_wages(amount, year)`: a yearly amount over that year's wage index.

A changed law is a second `RunLaw` with a name of its own, made with `dataclasses.replace`. The piece that compares two laws does that. Here `__post_init__` only checks types and years.

**The module imports nothing from `baselines/`.** `tests/baselines/test_isolation.py` holds that for all of `src/` and `scripts/`. Tests may import it.

## 3. What it refuses

`JoinedRunError`:

| Code | When |
|---|---|
| `NO_NAME` | a law without a name |
| `ANNOUNCED_DISAGREES` | step 6; names each figure with both numbers |
| `REPORT_LACKS_YEAR` | the report has no wage index for 2025, no increase for 2026, or no price growth for a year |
| `RATE_MISSING` | a year in no period or in two, another `schema_version` or unit, `oasi` + `di` other than `total` |
| `YEAR_OUTSIDE_LAW` | a year outside a field, in both methods |

What the two paths refuse passes through with its own reason (`ParameterPathRefusal`, `QuarterAmountUnavailable`): a past that isn't the actual one, a path that stops before 2100.

## 4. Tests first: `tests/joined/test_run_law.py`

**The first test that fails:** the maximum of 2027 is 192,300. Take the published maximums and the invented parameters from `tests/test_benefit_parameter_path.py` (`_params`), and the Trustees' baseline.

**2027 by hand,** from the wage index of 2025, 72,800.33:

| Amount | Arithmetic | Announced | On the report's own index |
|---|---|---|---|
| maximum | 60,600 × 72,800.33 / 22,935.42 = 192,353.14, nearest 300 | 192,300 | 190,200 |
| bend points | 180 and 1,085 × 72,800.33 / 9,779.44 | 1,340 and 8,077 | 1,326 and 7,991 |
| family maximum | 230, 332, 433, the same way | 1,712; 2,471; 3,223 | 1,694; 2,445; 3,189 |
| earnings test | 12 × the nearest 10 of 670 × 72,800.33 / 22,935.42, and of 2,500 × 72,800.33 / 32,154.82 | 25,560 and 67,920 | 25,200 and 67,200 |
| quarter | 250 × 72,800.33 / 9,226.48 = 1,972.59, nearest 10 | 1,970 | 1,950 |

**2028,** from the index of 2026, 72,800.33 × 75,246.70 / 72,025.07 = 76,056.64: maximum 201,000 (the report alone gives 198,900), bend points 1,400 and 8,438, family maximum 1,789, 2,582 and 3,368, limits 26,640 and 70,920, a quarter 2,060.

| Asked | Right |
|---|---|
| `increases[2026]`, `increases[2025]` | 18/5, 14/5 |
| `applicable_cola_percents(year, YearMonth(2027, 12), law.increases)` for people first eligible in 2027; in 2026 | (12/5,); (18/5, 12/5). A full benefit of 1,000 is then 1,024.00; 1,060.80 |
| `payroll[2027].taxable_maximum_cents` | 19,230,000 |
| employee, employer, self-employed, net earnings | 31/500, 31/500, 31/250, 153/1000, equal as fractions |
| `fund_rates[2027]` | 53/500 and 9/500: of 12.4 percent 1.80 go to DI. `fund_rates[2017].di` is 237/10,000 |
| pay of $200,000 in 2027, one wage, through `compute_person_year` | contributions of $23,845.20, of which $3,461.40 for DI |
| `payroll` and 2012; 2101 | no such year |
| `announced_2027=True` with the report alone | `ANNOUNCED_DISAGREES`, and the detail holds 190,200 and 192,300 |
| the same with the announced wage index and the report's 2.7 percent | `ANNOUNCED_DISAGREES`: 27/10 and 18/5 |
| the report alone with `False` | passes; `quarter_gaps` is ((2027, 1970, 1950),) |

**Prices and wages,** with a made-up baseline: the actual past, then each year prices 2.5 percent, wages 3.5 percent and increases of 2 percent.

| Asked | Right |
|---|---|
| $4,000 of 2075 in dollars of 2030 | 4,000 / 1.025^45 = 1,316.70. On the Trustees' prices 1,375.82 |
| $4,000 a month in 2075 and $2,000 a month in 2030 over the year's wage index | 11.9 and 28.0 percent (12 × 4,000 / 403,741.06; 12 × 2,000 / 85,859.27) |

**Properties,** on 200 drawn baselines (actual past, drawn wages and increases, some of them 0): the maximum is a multiple of 300; maximum, limits and quarter amounts never fall; there and back through `in_prices_of` gives the same fraction.

**Independent check:** maximum, bend points and quarter amounts of 2027 to 2100 worked out in the test with `Fraction` and the formulas above alone. And `fund_rates[y].di` equals `disability_share(y)` of `yearly_program_table.py`, with `pytest.importorskip`.

| Fault to plant | Test that catches it |
|---|---|
| the notice laid over 2025 only, later years as in the report | 2028 |
| the report's 2.7 percent left for December 2026 | `increases[2026]`; step 6 |
| the maximum in dollars where cents belong | contributions of $200,000 |
| the last maximum repeated after 2027 | 2028; the independent check |
| a rate from a rounded float, `Fraction(0.062)` | equal as fractions |
| the increase of December 2026 filed under 2027 | `applicable_cola_percents` |
| prices from the benefit increases in place of `cpiw_growth` | $4,000 of 2075 |

## 5. What has to be there first

Pull requests 773 (`build/run-calendar`), 695 (`build/quarter-amounts`) and 706 (`build/parameters-to-2100`, with `december_percent`), and from 742 (`projection-2024-to-2027`) only `from_2024/__init__.py`, `from_2024/announced.py` and the folder `data/external/fr_2026_21796/`. Its repairs are being built, so take the newest version of each branch. Merge what isn't on `master` into your own branch.

## 6. What it must not touch

No existing file changes. The files under `src/populace_dynamics` are sealed unless they're listed in `POST_REVIEW_SOURCE_EXCLUSIONS` (`scripts/first_estimates_birth_evidence.py`). Don't open or edit that script, nor `tests/tier_counts.json`: the owner adds the lines for new files before merging, and until then two GitHub checks fail for that reason alone.

## 7. What it leaves out

- Which law is compared with which, and claims that answer to a law.
- From 2036 on the report's increases are its yearly price growth, by a rule that the baseline names.
- Prices and increases aren't the same series: 2.62 and 3.6 percent for 2026. So a benefit that only follows the increases doesn't stay flat in prices of 2024. Poverty lines follow a third index. A table with two of them says so.

**How to work.** Branch `build/run-law` from the newest `master`. Push a first commit within ten minutes, and push after each step. Tests first, then the code, then the faults one by one, each with the named test failing and passing again. Python 3.14, NumPy, pytest; no new dependency. Run your tests and the test files of the modules that you call, not the whole suite. Black at 79 characters, Ruff. No survey file, no download, no result of the project's own comparisons, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md`, `paper/` or `benchmarks/`. If the law or this page leaves two readings, take none: raise a named refusal, and list the question in the pull request. Open a draft pull request with a plain title of at most ten words and a description of at most 250 words: what it does, what it refuses, how it was tested with the numbers, what stays open, and which AI model wrote it. Leave out this page's own labels. It needs an independent review before it merges, so leave it a draft and stop when its tests pass.
