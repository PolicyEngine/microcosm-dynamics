# Death rates for the right age, and a taxable maximum that grows

Faults 2 and 53 (first pull request), 4 and 26 (second, on top of #706).

## 1. What it's for

`baselines/` supplies the 2026 paths to new runs. Two are wrong for everybody: death chances for somebody exactly x years old go to people who are x to x + 1, and the taxable maximum repeats its last listed amount for ever. No finished run uses `baselines/`: the 2010 tests have their own class.

## 2. What to build

Files: `baselines/base.py`, `tr2026_intermediate.py`, `cbo2026_long_term.py`, `common2026.py`, and in `tests/baselines/` `test_baseline_invariants.py`, `test_track_a_inputs.py`, `test_invented_smoke.py` and a new `test_age_footing.py`. The group `claiming` owns `baselines/track_a.py`, the group `births` `baselines/fertility.py`.

### First pull request: ages (2, 53)

- **`last_birthday_chance(q)`** in `base.py` takes exact-age chances for ages 0 to 120 and gives the chance of dying within the year for people who were x on 31 December. By the Trustees' own definitions (`LifeTableDefinitions.pdf` in `data/external/tr2026/sources/`), L(x) = l(x) − d(x)/2 from age 1 on, so the chance is 1 − L(x+1)/L(x):

  `1 − (1 − q(x)) × (1 − q(x+1)/2) / (1 − q(x)/2)` for ages 1 to 119. Age 120 keeps q(120). **Age 0 stays as it is:** no newborn dies in the birth year here, and today's q(0) a year later makes up for it (99,451 of 100,000 boys alive two New Years after birth, where 99,431 is right; converted, it would be 99,908).
- `population_mortality` of both baselines uses it. `qx()` stays as published. `BaselineYearAwareMortality` gets the field `age_footing` without a default, `"last_birthday"` here; the provenance text `age_convention` says the same.
- **The base for disabled workers** (`common2026.di_rates`). Their chance is the study's rate × the year's chance over the chance of 2000, so both have to be on one footing. Return `dataclasses.replace(rates, population_reference_death=…, provenance=…)`: the table of 2000 converted up to age 98, and from 99 on `base(98) × r(x) / r(98)`, where r is `death_attained`. That keeps the excess at its level of 98, because the table of 2000 ends there while the study goes on rising (53). `provenance["population_reference_age"]` is `"last_birthday"`.
- **Shared tests.** Three groups need `test_invented_smoke.py`, and two need `test_track_a_inputs.py`. This pull request goes first: both files compare with `last_birthday_chance(…)` under the 2026 baselines and with `qx` under 2008, and line 254 of the first gets `sim_years=frame[["person_id", "year"]].copy()`, which `births` needs. Then `births` merges, and `claiming` last. In `test_baseline_invariants.py`, lines 199 to 250 and 501 to 507 change too.
- **Leave the loader `load_di_entitlement_rates` alone.** `from_2024/deaths.py` and the finished runs read the exact-age table from it, and `deaths.py` converts by itself. Converted twice, disabled men of 60 would die 4.4 percent too seldom.

### Second pull request: the taxable maximum (4) and one unit (26)

It starts from #706's branch, or from `master` once #706 has merged.

- `with_projected_bases(params, awi, increases, *, revision_suffix)` in `base.py` calls `replace_awi` and then gives every year after the last published one (2026) `contribution_base(prior, wage index of y − 2, increase of December y − 1)` from #706's `benefit_parameter_path.py`. By 42 U.S.C. 430(b) that's 60,600 × the index over 22,935.42, to the nearest 300, never below the year before; by 430(a) it moves only after a year with an increase. Later entries of the list go: they follow another wage path. Both baselines' `ssa_parameters` change over. `replace_awi` keeps its name and its result, because #706's tests call it.
- One conversion for increases: #706's `december_percent(year)`, an exact `Fraction` in percent, rounded to a tenth (415(i)(1)(D)). The docstring of `cola_rates` names it for every reader that wants percents.

## 3. What it refuses

- `last_birthday_chance`: a vector that isn't 0 to 120, or a value outside 0 to 1.
- `BaselineYearAwareMortality` without `age_footing`, or with another word than `"last_birthday"` or `"exact"`.
- `with_projected_bases`: no increase for a year that it needs, or a base from 1995 to 2026 that differs from the law's. It compares only the years that the list names, because `SSAParameters.wage_base` holds changes only. An invented list that stops in 1990 passes, its years to 2026 unchanged.

The group `disability-domain` refuses a mix of two footings.

## 4. Tests, before the code

By hand:

| Case | Today | Right |
|---|---|---|
| 1. q(x) = 0.10, q(x+1) = 0.12 | 0.10 | 52/475 = 0.109474 |
| 2. Men of 80, 2030: 0.051842 and 0.057335 | 0.051842 | 0.054515 |
| 3. q(x) = 0.5, q(x+1) = 1 | 0.5 | 2/3 |
| 4. Disabled worker: base of 2000 0.08 and 0.096 beside case 1 | 1.25 times the study's rate | 6240/4997 = 1.2487 times. With one side converted: 1.3684 |
| 5. Former disabled worker of 105: base(98) 0.25, r(98) 0.30, r(105) 0.45, chance of the year 0.50 | 0.45 × 0.50 / 0.26 = 0.87 (base held at 99's 0.26) | 0.45 / (0.25 × 0.45 / 0.30) × 0.50 = 0.60 |
| 6. Base for 2027, index 72,025.07 | 184,500 | 190,200 |
| 7. 2035, index 101,085.63 | 184,500 | 267,000 |
| 8. 2027 after a December without an increase | 184,500 | 184,500, and 2028's from the law again |

**Independent check for 2:** the pinned period life tables print L(x). For 2030, `1 − L(x+1)/L(x)` is 0.01612, 0.03297 and 0.09211 for men of 65, 75 and 85, and 0.02332 and 0.07237 for women of 75 and 85. The model agrees to four decimals (today it's 3 to 6 percent low).

Properties:

- A population with equal births and one year's table: its deaths from 65 on equal the people who turn 65, within 0.1 percent (today 95.5 and 95.0 percent).
- For boys of 1 to 8 the chance falls, so no test may ask for a rise at every age.
- `qx()` and `load_di_entitlement_rates()` give the same bytes as before.
- For ages 99 to 120 the excess over the population's chance is constant until it reaches 1.
- From one list, both baselines give the same base for every year to 2026, and a base never falls.

| Fault to plant | Test that catches it |
|---|---|
| only the Trustees' side converted | case 4 |
| age 0 converted too | the newborn figures: 99,431 of 100,000 |
| base of 2000 held flat from 99 | case 5 |
| base of year y from the index of y − 1 | case 6 |
| base moves without an increase | case 8 |

## 5. How finished runs keep their numbers

`cola_track_a/mortality.py` (`Tr2008YearAwareMortality`), `engine/di_entitlement_rates.py`, `baselines/legacy.py`, `ss/params.py` and the disability check stay as they are, words of provenance included: the group replays compare those too. A test types the exact-age chance of men of 60 from the file of 2000 and compares it with the loader's.

Must pass untouched: `tests/baselines/test_legacy_differential.py`, `tests/cola_track_a/`, `tests/test_di_entitlement_validation_oracle.py`. `test_baseline_invariants.py:316-318` says that nothing but the wage index changes; from the second pull request on it says that index and later bases change.

## 6. What stays open

- **2027.** SSA has announced $192,300 (91 FR 67380), because 2025's wage index came out at 72,800.33. The baselines keep the Trustees' own path, so their 2027 is 2,100 lower. No run may mix the two unnamed.
- The date behind the ages in the start file. If ages were taken in spring, today's gap is bigger than this repairs.
- The CBO's rates are read as exact-age chances (`data/cbo2026.py:11-15`). If they're something else, the conversion is wrong there.
- `wage_base_for` still repeats the last base after 2100, because `ss/params.py` is sealed.
- `projection-mortality-entry` and `death-checks` hold the old reading.

**How to work.** The briefs' `README.md` holds, except that this page names existing files that change. Two pull requests; the second one's title and text name #706.
