# Benefit parameters to 2100, from one named baseline

**1. What it's for**

The model has a wage index to 2100, but nothing projects the contribution and benefit base, the most pay that counts in a year. `SSAParameters.wage_base_for` in `ss/params.py` repeats its last entry for ever, so capped and indexed pay drift apart. After this pull request one object holds each year's base, bend points and earnings-test amounts from 2000 to 2100: the published ones through 2026, then one baseline's.

**2. What to build**

`src/populace_dynamics/benefit_parameter_path.py`, with frozen dataclasses and exact `Fraction` arithmetic. The baseline (`Baseline` in `baselines/base.py`) arrives as an object: `tests/baselines/test_isolation.py` fails if another part of `src` imports `baselines/`.

**`contribution_base(prior: int, wage_index: Fraction, increase_percent: Fraction) -> int`** gives year y's base in dollars a year. It takes the base of y-1, the wage index of y-2 and the increase of December y-1. Without an increase the base stays at `prior` (42 U.S.C. 430(a)). With one it's `prior` "or, if larger, the product of" $60,600 and the wage index over 1992's, 22,935.42, "rounded to the next higher multiple of $300 where such product is a multiple of $150 but not of $300", otherwise to the nearest (430(b)).

**`build_parameter_path(baseline, params: SSAParameters, *, wage_index_pins, increase_pins) -> BenefitParameterPath`:** (each `pins` is a nonempty tuple of `SourcePin` from `track_b/ret_params.py`)

1. Read `baseline.awi(1975, 2100)` and `baseline.cola_rates(2023, 2100)`, which starts in 1979. Take a wage as `Fraction(repr(float(wage)))` and an increase in percent as `Fraction(repr(round(rate * 100, 8)))`, because the committed history holds 14.3 percent as 0.14300000000000002.
2. The past has to equal `tr2026.awi(1975, 2024)` and `tr2026.cola_path(1979, 2025)` of `data/tr2026.py`, the actual values.
3. Compute the base from 1995 on, starting from 60,600 in 1994. Through 2026 it has to equal `params.wage_base_for(year)`. Later entries belong to another forecast: move them to `dropped_bases`.
4. `ssa` is `baseline.ssa_parameters(params)` with the kept bases and those of 2027 to 2100 (`dataclasses.replace`). Its `pe_us_revision` gains `+contribution_base_` and the baseline's name.
5. Bend points: `ssa.bend_points(year)` and `family_maximum_bend_points(year, ssa)` of `track_b/gross_benefits.py`. They need no increase and can fall (415(a)(1)(B), 403(a)(2)). The first rounds halves to the even dollar, the law rounds them up: check it against the exact 180 and 1,085 × wage index(y-2) / 9,779.44.
6. Earnings test: `load_ret_parameters().project_through(2100, inputs, permitted_vintage=baseline.name)` of `track_b/ret_params.py`. `inputs` is `ProjectionInputs(baseline.name, nawi, december_cola_percent)`: `ParameterValue`s with the status "projected" and the caller's pins, wages of 2025 to 2098 and increases of 2026 to 2099.

**`BenefitParameterPath`** has `baseline` (`baseline.name`), `vintage` (`baseline.vintage`), `ssa`, `increases` (the `COLASeries`), `exempt_amounts` (`RETParameters`), `dropped_bases` and `for_year(year) -> YearAmounts`. That row has `year`, `status` ("published" through 2026, then "projected"), `contribution_base`, `pia_bend_points`, `family_maximum_bend_points`, `exempt_amount_lower` and `exempt_amount_higher`, in whole dollars: monthly for bend points, yearly for the rest.

**`tr2026_source_pins()`** returns both tuples for the Trustees' baseline from `data/external/tr2026/sources.json`, after `tr2026.verify_files()`: `lr6g1.html` for wages, `V_C_prog.html` and `lr5b1.html` for increases. That file gives only the day: add `T00:00:00Z`, and say so in the docstring.

**3. What it refuses**

`ParameterPathRefusal(ValueError)` has a `reason`:

- `baseline_too_short`: a `LookupError` in step 1, as with `tr2008_intermediate`, which ends in 2085.
- `past_differs` and `published_base_differs`: steps 2 and 3, with the years.
- `bend_points_differ`: step 5. With a wage index of 83,125.24 for 2026, 2028's second point is exactly 9,222.50: 9,223 by law, 9,222 from `ssa`.
- `increase_rounds_to_zero`, from `contribution_base`: an increase above 0 and up to 0.05 percent. The law rounds to a tenth (415(i)(1)(D)).
- `outside_path`: a year before 2000 or after 2100.

A wage index of 0 or less, a negative increase or a prior base that isn't a positive multiple of 300 is a `ValueError`.

**4. Tests, before the code: `tests/test_benefit_parameter_path.py`**

By hand, on `get_baseline("tr2026_intermediate")`:

|Year|Wage index of y-2|Base, unrounded|Base|Bend points|Family maximum|Exempt|
|-|-|-|-|-|-|-|
|2026|69,846.57|184,548.71|184,500|1,286; 7,749|1,643; 2,371; 3,093|24,480; 65,160|
|2027|72,025.07|190,304.74|190,200|1,326; 7,991|1,694; 2,445; 3,189|25,200; 67,200|
|2028|75,246.70|198,816.94|198,900|1,385; 8,348|1,770; 2,555; 3,332|26,400; 70,200|
|2100|993,393.76|2,624,746.43|2,624,700|18,284; 110,214|23,363; 33,725; 43,984|348,240; 926,880|

- **SSA's published bases, 1994 to 2026, in thousands:** 60.6, 61.2, 62.7, 65.4, 68.4, 72.6, 76.2, 80.4, 84.9, 87, 87.9, 90, 94.2, 97.5, 102, 106.8, 106.8, 106.8, 110.1, 113.7, 117, 118.5, 118.5, 127.2, 128.4, 132.9, 137.7, 142.8, 147, 160.2, 168.6, 176.1, 184.5. Give them to a copy of `invented_base_params()` from `tests/baselines/test_baseline_invariants.py`, with 190,800 for 2027, which has to be dropped. `captured_ssa_parameters()` of `cola_track_a/statutory.py` should give the same rows; if its entries end before 2026, test that refusal.
- **The other baseline,** `cbo2026_long_term`, with an invented pin, gives the same rows through 2026.
- **A half:** a wage index of 1,455,252,399/20,200 gives exactly 190,350, so 190,500.

**Properties,** on six invented baselines with the actual past and an invented pin, from `numpy.random.default_rng(20261224)`: normal wage growth (mean 0.03, deviation 0.05) to the cent, increases of 0, 1, 2.4 or 5 percent. `replace_awi` of `baselines/base.py` gives their `ssa_parameters`.

- The base and both exempt amounts never fall, and stand still after a December without an increase.
- Zeroing every increase from 2026 on changes no year's bend points.
- Other wages and increases from year c on, for c from 2026, change no row up to c.

**Independent comparison:** the 2008 Trustees printed their own projected bases. Start from 102,000 in 2008 and feed `tr2008.awi(y-2, alternative=a)` and `tr2008.cola_percent(y-1, alternative=a)` of `data/tr2008.py` to `contribution_base`. It has to give all 27 amounts of `tr2008.contribution_benefit_base_path(2009, 2017, alternative=a)` for `intermediate`, `low_cost` and `high_cost`. Nobody has run it yet. If an amount differs, keep the exact check, mark that case `xfail(strict=True)` with both amounts in the reason, and list it in the pull request.

**Five faults,** each caught by a named test:

1. The wage index of y-1 (2027 becomes 198,900).
2. A missing increase ignored (2010, on 41,334.97, becomes 109,200, not 106,800).
3. `round()` on halves (190,200, not 190,500).
4. Supplied entries after 2026 kept (2027 becomes 190,800).
5. No floor: after 184,500, a wage index of 69,000 gives 182,400.

**5. What it must not touch**

No existing file has to change. Files under `src/populace_dynamics` are sealed unless `POST_REVIEW_SOURCE_EXCLUSIONS` in `scripts/first_estimates_birth_evidence.py` lists them. Don't edit that script or `tests/tier_counts.json`: the owner adds both lines before merging, and until then two checks on GitHub fail for that reason alone.

**6. What stays open**

- **2027.** The baseline puts 2025's wage index at 72,025.07. SSA's is 72,800.33 (`tests/test_track_b_insured_status_qc.py`), which gives 192,300 if benefits rise. The path keeps the baseline's; the owner decides whether later actual values go in.
- **`from_2024/yearly_tables.py`,** if merged, refuses a base for 2027. Leave it alone: the owner decides whether it takes this one.
- **Increases after 2035** are yearly price growth, a default in `data/tr2026.py` that awaits approval. CBO's aren't rounded to a tenth.
- **After 2100,** only `for_year` refuses: `ssa.wage_base_for` repeats 2100's base.
- **What this doesn't claim:** that the forecast is right, or that a projection of real people may use it.

**How to work.** Branch from `master`. Python 3.14, NumPy, pandas, pytest; no new dependency. Run your new tests and the test files of the modules that you call, not the whole suite. Format with Black at 79 characters and Ruff. Use invented data only: no survey file, no download, no result of the project's own comparisons, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md` or `paper/`. If the law, a table or this brief leaves two readings, take none: raise a named refusal, and list the question in the pull request. Open a draft pull request with a plain title of at most ten words, and a description of at most 250 words: what it does, what it refuses, how it was tested with the numbers, what stays open, and which AI model wrote it. It needs an independent review before it merges, so leave it a draft and stop when its tests pass.

## Added on 24 December, after all pieces were read together

This replaces what the sections above say about the same thing. Each rule gets a test of its own, written first.

`baseline.ssa_parameters(params)` still repeats the last listed base. The pull request that repairs `baselines/base.py` calls `contribution_base` from here; `replace_awi` keeps its name and its result. `december_percent(year)` gives the increase in percent as an exact `Fraction`, rounded to a tenth.
