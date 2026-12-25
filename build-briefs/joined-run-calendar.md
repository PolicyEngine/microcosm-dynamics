# One calendar for the joined run: months, ages, ids, weights and percents

## 1. What it's for

Microcosm Dynamics is PolicyEngine's open-source dynamic microsimulation model of US retirement and disability benefits. Its pieces exist one by one. They're now joined into one run from 2024 to 2100, on made-up people first. A new package, `src/populace_dynamics/joined/`, holds the joining pieces, and this is its first module.

Today each piece has its own form of a month (`YearMonth`, a count of months, a year with a number), of an id (whole number or text), of a weight (float or `Fraction`) and of a yearly increase (2.8 or 0.028). Each seam between them can go wrong in silence. After this pull request one module holds all these forms, and every later piece takes them from here.

## 2. What to build

`src/populace_dynamics/joined/__init__.py`, with a docstring only, and `src/populace_dynamics/joined/run_calendar.py`. Pure functions, no pandas.

**One error for the whole package.** `JoinedRunError(ValueError)`, made with `(code, detail)`. `error.code` is a short word in capitals, `str(error)` is "CODE: detail". Later pieces raise it with codes of their own.

**Whole numbers**

- `plain_int(value, what="value") -> int`: Python's `int` from a Python or NumPy whole number. Everything else is refused, a Boolean, 5.0, "5" and a missing value too: a float among ids means that a column has lost its type. Tables hand out NumPy numbers, and `track_b/gross_benefits.py` refuses them.
- `person_text(value) -> str` and `person_number(text) -> int`: 100006 and "100006". `person_number` takes only the text that `person_text` gives, so not "007", "+7" or " 7".

**Months.** A month is the whole number 12 × year + month − 1.

- `month_index(year, number) -> int`; `year_month(index) -> YearMonth` (of `track_b/gross_benefits.py`); `index_of(month: YearMonth) -> int`; `as_date(index, day=1) -> date`.
- `paid_year(index) -> int`: the year in which the benefit for this month is paid. That's the year of the next month.

**Ages in months.** Two rules of the law differ, and each has its own function. Both take a `datetime.date` and a whole number of months of 0 or more.

- `month_reached(birth_date, months) -> int`: the month in which somebody reaches this age. The law counts the day before the birthday (20 CFR 404.2(c)(4)), so whoever is born on the 1st reaches it a month earlier. It serves full retirement age, 16, 18, 50 and 60. `track_b/arf.py::age_attainment_month` has the same rule.
- `first_full_month(birth_date, months) -> int`: the first month throughout which somebody has this age. A retirement or spouse's benefit at 62 starts then (42 U.S.C. 402(a) and (b)). For births on the 1st and 2nd it's the month of the birthday, for all others the next one.
- `cohort_year(birth_date) -> int`: the year of the day before the birthday. The payment rules' `birth_year` is this year.

**Exact numbers**

- `exact_number(value, what="value") -> Fraction`: from an `int`, NumPy whole number, `float`, `numpy.float64` or `Fraction`. A float counts by its shortest decimal, `Fraction(repr(float(value)))`. `numpy.float32` is refused, because widening it changes that decimal. So are Booleans, text, `Decimal`, infinite and missing values.
- `exact_weight(value) -> Fraction`: the same, above 0.

**Increases.** An increase is a percent in tenths (42 U.S.C. 415(i)(1)(D)), filed under the year of its December.

- `percent(value) -> Fraction`: a whole number of tenths, from 0 to 20.
- `as_share(value) -> Fraction`: that percent over 100, for `starting_stock/pia.py`, which wants 0.028.
- `december_percents(percents, first, last) -> dict[int, Fraction]`: the percent of each December from `first` to `last`, checked. A year without one is refused; it isn't 0. Other years in the mapping are left out.

## 3. What it refuses

| Code | When |
|---|---|
| `NOT_A_WHOLE_NUMBER` | `plain_int`, and every argument that has to be one |
| `NOT_A_MONTH` | a month outside 1 to 12, a year outside 1 to 9998, an index outside these |
| `NOT_A_DATE` | a birth date that isn't exactly a `date`; a `datetime` too |
| `NOT_A_PERSON` | a text that `person_text` wouldn't give; a negative id |
| `NOT_A_NUMBER` | see `exact_number` |
| `BAD_WEIGHT` | 0 or below |
| `PERCENT_NOT_IN_TENTHS` | 0.028, 2.85 |
| `PERCENT_OUT_OF_RANGE` | −1, 25 |
| `INCREASE_MISSING` | names the years |

## 4. Tests first: `tests/joined/test_run_calendar.py`

By hand:

| Asked | Right |
|---|---|
| March 2026; November and December 2024; January 2025 | 24,314; 24,298 and 24,299; 24,300 |
| December 2026, 24,323: paid in | 2027. November 2026: 2026 |
| The ages of 744 months below | see the table |
| A child born on 2 December 2008: 216 months | December 2026, so November 2026 is the last month before 18 |
| Weight 1,234.56, as `float` and as `numpy.float64` | 30864/25 |
| Percent 2.8; as a share; `numpy.float64(3.6)`; 0 | 14/5; 7/250; 18/5; 0 |
| Percent 0.028; 2.85; 25; −1; `True` | refused, each with its code |
| `plain_int` of `numpy.int64(5)` | 5, and its type is exactly `int` |
| `plain_int` of 5.0, `True`, `numpy.bool_(True)`, "5", `None`, `float("nan")` | refused |
| `december_percents({2023: 3.2, 2025: 2.8}, 2023, 2025)` | `INCREASE_MISSING`, 2024 |

| Born | 744 months reached | throughout a month from | `cohort_year` |
|---|---|---|---|
| 1 May 1964 | April 2026 | May 2026 | 1964 |
| 2 May 1964 | May 2026 | May 2026 | 1964 |
| 3 May 1964 | May 2026 | June 2026 | 1964 |
| 31 May 1964 | May 2026 | June 2026 | 1964 |
| 1 January 1964 | December 2025 | January 2026 | 1963 |

Properties:

- For every month from 1900 to 2100, `index_of(year_month(i))` is i, and `paid_year(i)` is the year of `as_date(i + 1)`.
- For 5,000 drawn birth dates and ages, `month_reached` agrees with `age_attainment_month`.
- For 5,000 drawn weights with up to four decimals, `exact_weight` equals `Fraction` of the decimal's text.

Independent check, with `datetime` alone: `first_full_month` is the first month whose first day isn't before the day before the birthday in question. For births from the 1st to the 28th.

| Fault to plant | Test that catches it |
|---|---|
| January counts as month 1 of the index | March 2026 |
| December's benefit is paid in its own year | December 2026 |
| 62 is reached in the month of the birthday, also for births on the 1st | the table of ages |
| a float weight is taken in binary | 1,234.56 |
| 0.028 passes as a percent | its row |
| a NumPy number comes back | `type(...) is int` |

## 5. What it must not touch

No existing file changes. The files under `src/populace_dynamics` are sealed unless they're listed in `POST_REVIEW_SOURCE_EXCLUSIONS` (`scripts/first_estimates_birth_evidence.py`). Don't open or edit that script, nor `tests/tier_counts.json`: the owner adds the lines for new files before merging, and until then two GitHub checks fail for that reason alone. `tests/joined/` gets no `__init__.py` if its neighbors have none.

## 6. What stays open

- **Not here:** nothing about a law's own ages. Full retirement age comes from `SSAParameters.fra_months`, 16 and 18 from the piece that needs them.
- An increase of over 20 percent has never happened. If a test law wants one, the limit is one constant.

**How to work.** Branch `build/run-calendar` from the newest `master`. Push a first commit within ten minutes, and push after each step. Tests first, then the code, then the faults one by one, each with the named test failing and passing again. Python 3.14, NumPy, pytest; no new dependency. Run your tests and those of the modules that you call (`tests/` for `track_b/arf.py`), not the whole suite. Black at 79 characters, Ruff. Invented data only: no survey file, no download, no result of the project's own comparisons, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md`, `paper/` or `benchmarks/`. If the law or this page leaves two readings, take none: raise a named refusal, and list the question in the pull request. Open a draft pull request with a plain title of at most ten words and a description of at most 250 words: what it does, what it refuses, how it was tested with the numbers, what stays open, and which AI model wrote it. Leave out this page's own labels. It needs an independent review before it merges, so leave it a draft and stop when its tests pass.
