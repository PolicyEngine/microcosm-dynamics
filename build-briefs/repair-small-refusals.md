# Five inputs that lose their unit, their year or their meaning

Faults 32, 43, 51, 56 and 26 (the pension side). Each sits in a file of its own, so these can go one by one.

## 1. What it's for

Five modules take a bare number or word and can't tell whether it's the right kind. None of them has given a wrong finished number. Each repair is small: the value carries its unit or its year, and the module refuses anything else by name.

## 2. What to build

**32. SSI amounts keep their year.** **`ssi/parameters.py` stays as it is, to the byte:** the record of a finished comparison with Axiom's engine holds its hash (`tests/income_resources/test_ssi_parameters_differential.py:97`). New file `income_resources/ssi/year_overrides.py`: `year_overrides(parameters)` calls `ssi0_overrides`, adds the year of `parameters`, and returns a `YearOverrides`, a read-only mapping with a `year`. In `ssi/runner.py`, `prepare(case)` compares it with the case's year and refuses another one: `AMOUNTS_OF_ANOTHER_YEAR`. A plain dictionary for a year after the last one in `inventory.json` is refused too: `AMOUNTS_WITHOUT_YEAR`.

**43. Alignment targets come from their controls.** File: `open_population/alignment.py`. `TargetBundle.from_controls(controls, *, margin, years, tolerance)` takes a `ComponentControls`, demands resident outflow (area controls: `UNIVERSE_BRIDGE_UNRESOLVED`, as the exit law does) and multiplies thousands by 1,000. `Target` gets a field `unit` without a default. The one accepted word is `"persons"`. Don't refuse a target just because the distance left equals it: #703 draws targets from 0 up, and such a case can be right.

**51. The bridge to Axiom takes known birth years.** File: `axiom_benefit_bridge.py`. The recorded age is the one at the interview in the year after, so `frame_year − age` makes about half of the 2014 cohort a year too old. `run_cohort` and `prepare_cohort_person` get `birth_years: Mapping[int, int]`, by person key and required. Each has to be `frame_year − age` or that plus 1, never earlier. Who's missing is refused: `BIRTH_YEAR_UNKNOWN`. That refusal counts the person and stops nobody else. `cohort_demographics` keeps its name and says in its `derivation` that it can be a year early.

**56. Whom a group's risk describes.** Files: `mortality_ses/specification.py` and `model.py`. `RelativeRiskSpec` gets `describes`, without a default: `"not_disabled"` or `"everybody"`. The adapter applies risks to people who aren't disabled workers, so `DifferentialMortality` refuses `"everybody"` beside a disability configuration: `RISKS_FOR_EVERYBODY`. Its message says what's missing: the share of disabled workers in each group.

**26. Price growth for pensions as two index levels.** File: `income_resources/pension_cola.py`. `federal_pension_cola_rate` and the assumption for state and private plans take `price_index=(base, current)` instead of `price_index_change`: the third quarter's average CPI-W **in the last year that brought an increase**, and this year's (`pension_cola.py:14-18`). The increase of December 2011 counts from 2008, because 2009 and 2010 brought none. A small helper, `last_increase_base(averages, year)`, finds that year; growth that rounds to 0 is no increase. Two levels have no unit to mistake. Growth is `current/base − 1`, unrounded, as 5 U.S.C. 8462(b)(1) wants for the 3-percent line. The old argument raises `GROWTH_WITHOUT_LEVELS`.

## 3. What it refuses

The codes above, each on its module's own error class. Nothing here turns an unclear value into a likely one.

## 4. Tests, before the code

By hand:

| Case | Today | Right |
|---|---|---|
| 1. SSI case of 2028 with the amounts of 2027, 2028 and 2029 (1,018, 1,043 and 1,068 a month) | accepted three times | 2028 only |
| 2. The seven amounts of 2026 for a 2026 case | 994 and 1,491 a month | the same |
| 3. Outflow of 200 thousand, 400 units of 5,000 people | target 200: aligned total 0, "checked" | 200,000: 40 units, 200,000 |
| 4. Controls for the Social Security area | accepted | refused by name |
| 5. Born in March 1953, interviewed at 62 in 2015, recorded for 2014 | born 1952, first year 2018 with a claim at 66, AIME 3,733 | born 1953, 2019, 3,791 |
| 6. The same without a birth year | born 1952 | refused, and everybody else answered |
| 7. Men of 58, chance 0.01, two groups with 20 and 5 percent disabled workers, risk 2 | 2.54 comes out | `RISKS_FOR_EVERYBODY`, or 2 between people who aren't disabled |
| 8. Index 300 to 303.6 | given as 1.2: state plans 3 percent, CSRS 120 percent | 1.2 percent for both |
| 9. Index 300 to 309.3 for FERS | – | growth of 3.1 percent: more than 3, so 3.1 − 1 = 2.1 |
| 10. Index 300 to 298 | – | no increase |
| 11. Third quarters 300 (an increase), 296, 299 and 306: the last year's increase | – | the helper gives 300: 2.0 percent. From 299 it would be 2.3 |
| 12. As 5, with 1952, 1953 and 1954 given as birth years | – | 1952 and 1953 pass, 1954 is refused |

Properties:

- 32: `year_overrides` holds the seven values of `ssi0_overrides`, unchanged.
- 43: a bundle from controls equals the exit law's own target for the same year, over drawn controls.
- 51: with the right birth years for everybody, nobody's result depends on the recorded age.
- 56: with nobody disabled, both words give the same chances.
- 26: scaling both index levels changes nothing.

Independent checks: 32 against the published amounts in `ssi/inventory.json` for 1986 to 2026; 26 in plain `Decimal`, without the module, for 200 drawn pairs of levels. No committed file holds index levels or OPM's announced increases, so nobody can compare with those yet.

| Fault to plant | Test that catches it |
|---|---|
| 32: the year of the increase (December) instead of the year paid | case 1 |
| 43: thousands not multiplied | case 3 |
| 51: a missing birth year falls back to the age | case 6 |
| 56: the word is stored and never read | case 7 |
| 26: base and current swapped, or last year's quarter as base | cases 8, 10 and 11 |

## 5. How finished runs keep their numbers

- 32: the pinned file doesn't change. Must pass untouched: `tests/income_resources/test_ssi_parameters_differential.py`.
- 43 and 56: nothing has run on them. No script builds a `DifferentialMortality` or a `TargetBundle`. The tests in `tests/mortality_ses/` that build a `RelativeRiskSpec` change here.
- 51: `run_cohort` has no caller among the open scripts, and no finished comparison has pinned the file, so it may change. `scripts/track_c_aime_agreement.py` records its hash and calls neither function: a rerun shows another hash and the same amounts. `tests/test_axiom_benefit_bridge.py:966-1097` changes.
- 26: nothing in `src/` calls the function; `tests/income_resources/test_pension_cola.py` changes its calls and none of its results.

## 6. Who has to follow, and what stays open

- **`ssi-inputs`** hands on amounts, so it calls `year_overrides`. **#703** builds its targets through `from_controls`. **#595** should say whom its published risks describe.
- **#673** changes SSI's worked examples, not these two files.
- 56 becomes a P1 on the day when risks for all persons go in. Then somebody has to work out each group's share of disabled workers.
- The increase for family benefits (G) in percent is Track B's; see `track-b.md`. The piece `from_2024/` divides announced percents by 100 and stops above 20 percent, but takes 0.028 as 0.028 percent. Its owner should refuse an increase above 0 and below 0.1 percent.

**How to work.** The briefs' `README.md` holds, except that this page names existing files that change. One pull request for each fault.
