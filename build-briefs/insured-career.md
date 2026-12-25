# From a projected career to insured status

## 1. What it's for

`src/populace_dynamics/track_b/insured_status.py` decides whether somebody is fully, currently or disability insured, but no code turns a person's yearly pay into its input. This pull request adds that step. A career with gaps gets an answer where the gaps can't matter, and a counted refusal where they can.

## 2. What to build

One new module, `src/populace_dynamics/track_b/insured_career.py`, with frozen dataclasses. `month` is a month's first day.

- `YearOrigin`: REPORTED, PROJECTED, FILLED (assumed or imputed), UNKNOWN.
- `CareerYear(year, origin, wages=None, self_employment_income=None, unresolved_pay=0, note=None)`, in that year's dollars. `wages` are covered wages. `self_employment_income` follows 42 U.S.C. 411(b): 0 if net earnings were under $400; beside high wages, amounts under 400 occur. `unresolved_pay` is pay whose coverage isn't known, like the model's labor income. `note` holds FILLED's convention id or UNKNOWN's reason. UNKNOWN has no amounts; every other row needs the first two.
- `zero_years(first, last, convention_id)`: FILLED rows of 0, never by default.
- `coverage_years(person, career, month, *, coverage_end_month=None, quarter_amounts=None)` returns `CareerCoverage`: `years` (year to `CoverageYear`), `origins`, `unknown` (year to reason) and `left_out` (rows before 1937 or after the last year).
- `career_insured_status(key, weight, person, career, month, *, tests=(FULLY, CURRENTLY, DISABILITY), coverage_end_month=None, quarter_amounts=None, totalization_credits=())` returns `CareerInsuredStatus`: `coverage`, and `outcomes` (test to `InsuredOutcome`).

The caller's `Person` goes to the rule unchanged. For each test, call `evaluate_insured_status(key, weight, compute)`, where `compute` calls `insured_status(person, years, month, test=..., coverage_end_month=..., totalization_credits=...)`. `InsuredTest.ALL` is a `ValueError`: one refusal would hide the other answers (`docs/design/open_population.md`, section 6.1, point 5).

The rule wants every year from birth (or 1937, if later) to the earliest of `month`, death and `coverage_end_month`, and no other. Pay is wages plus self-employment income.

| Row | What the rule gets |
|---|---|
| none | UNKNOWN: `no_row` |
| UNKNOWN | UNKNOWN: `declared_unknown` |
| all three amounts 0 | four zeros in `quarterly_wages` before 1978, zero amounts to 2027, then `qc_count=0` |
| any other before 1978 | four true `qc_quarters` if self-employment income is at least $400 or pay reaches `_annual_wage_limit(year)`, whatever `unresolved_pay` is. UNKNOWN otherwise, before 1951, and in the last year the rule wants (crediting a quarter after `month` or a death is an error): `quarters_before_1978` |
| any other in 1978–2027 | count `min(4, pay // QC_AMOUNTS[year])` without and with `unresolved_pay`: if equal, `wages` and `self_employment`; otherwise UNKNOWN: `coverage_unresolved` |
| any other after 2027 | the same with `quarter_amounts[year]`, as `qc_count`; without an amount UNKNOWN: `no_quarter_amount` |

`_annual_wage_limit` and `QC_AMOUNTS` are in `track_b/_insured_status_qc.py`. By 42 U.S.C. 413(a)(2), a quarter before 1978 needed "$50 or more in wages", which a year's total doesn't show. $400 of self-employment income, or pay at the year's maximum, filled all four. `quarter_amounts`, from another pull request, maps years to whole dollars: to 2027, if given, those of `QC_AMOUNTS`; later at least $1,970 and never falling ((d)(2)).

REPORTED and PROJECTED go in as OBSERVED (section 6.1, point 1), FILLED as CONVENTION_FILLED with its id. The rule takes only a plain `dict` with `int` years, no float as pay, and no NumPy number, even inside a Fraction. Convert pay and `weight` with `Fraction(repr(float(x)))` unless they're Fractions.

## 3. What it refuses

- The table's five reasons, kept in `unknown`.
- The rule's refusals, unchanged. `count_family_outcomes` in `gross_benefits.py` counts them, test by test.
- `ValueError`: two rows for a year; a row before the birth year; an amount that's missing, negative, Boolean or not finite; pay in a year after death or coverage end; bad `quarter_amounts`.

## 4. Tests, before the code

`tests/test_track_b_insured_career.py`. Build people with `prior_disability_periods_provenance=OBSERVED`, `sspa211_applies=False` and `sspa211_provenance=OBSERVED`. With a bare `Person(birth_date)`, case 1 must refuse FULLY with `sspa211_applicability_unknown`. Years that a case doesn't name have rows of 0. Of the rule's tests, run `tests/test_track_b_insured_status.py` and `tests/test_track_b_insured_status_qc.py`.

1. Born 2 February 1985, June 2022: needs 15 (2007–2021). $10,000 in each of 2015–2018 gives 16: fully insured. With 2016 unknown or its row missing, 12 to 16: refused, but currently insured is no. With $10,000 in 2019 too, 16 to 20: insured.
2. The same person's 2020, at $1,410 a quarter (read the pair `qcs_by_year[2020]`): wages 3,800 and self-employment income 430 give 3. Wages 4,230 give 3 with 1,409 unresolved; with 1,410 the year is unknown.
3. Born 2 February 1948, March 2010: needs 40 (1970–2009). 7,800, 7,800 and 9,000 in 1970–1972 give 12, and $10,000 in each of 1978–1984 gives 28: insured. With 7,799 in 1970, 36 to 40: refused.
4. Born 2 February 1997, December 2029: needs 10 (2019–2028). $10,000 in 2027, $8,000 in 2028 and 2029. Without amounts, 4 to 12: refused. With invented amounts of 2,040 and 2,110, 4 + 3 + 3 = 10: insured.
5. Born 2 February 1940, died 9 May 1975, asked that month: needs 13 (1962–1974). 7,800, 9,000, 10,800, 13,200 and 14,100 in 1971–1975 give 16 to 18, because 1975 stays unknown: insured.

**Properties,** on drawn careers with a fixed seed: row order and later rows change nothing, and every row's year is in `years` or `left_out`; making a known year UNKNOWN keeps an answer or refuses it; answers and refusals add up to everybody's weight.

**Independent comparison:** FULLY on 200 drawn careers against a function in the test that uses neither module. Section 414(a) requires one quarter for each year after that of reaching 21 and before that of reaching 62 or, if earlier, that of `month`; at least 6, at most 40. Add up the fewest and the most quarters: 0 to 4 for an unknown year, and in the last year only quarters begun by `month`. Yes if the fewest suffice, no if the most don't, else refused. Draw births in 1960–1992 (never 1 January), months in 2010–2027, no pay before 1978, 0 or $10,000 a year to 2009, then wages up to $6,000, some years unknown. Type the amounts for 2010–2027: 1120, 1120, 1130, 1160, 1200, 1220, 1260, 1300, 1320, 1360, 1410, 1470, 1510, 1640, 1730, 1810, 1890, 1970.

**Faults,** with the case that catches each: a missing row read as 0 (1); one call with `ALL` (1); unresolved pay counted as covered (2); $200 a year before 1978 credited as four quarters (3); 2028 counted at $1,970 (4: `qcs_by_year[2028]` is (3, 3)).

## 5. What it must not touch

No existing file has to change. `src/populace_dynamics` is sealed. Don't edit `scripts/first_estimates_birth_evidence.py` or `tests/tier_counts.json`: the owner adds both lines before merging, and until then two checks on GitHub fail for that reason alone.

## 6. What stays open

- No projection uses this yet, and it says nothing about real people. Nothing fills `covered_wage_history.py` (covered wages, 2014–2022): don't read it.
- The owner chooses the conventions for gaps. Pay before 1951 stays unknown by choice, though $3,000 filled a year.
- Citizenship, disability periods and people without a birth date stay with the caller.
- The last year's row holds the whole year's pay, so an answer is hindsight.

**How to work.** Branch from `master`. Python 3.14, NumPy, pandas, pytest; no new dependency. Run your new tests and the test files of the modules that you call, not the whole suite. Format with Black at 79 characters and Ruff. Use invented data only: no survey file, no download, no result of the project's own comparisons, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md` or `paper/`. If the law, a table or this brief leaves two readings, take none: raise a named refusal, and list the question in the pull request. Open a draft pull request with a plain title of at most ten words, and a description of at most 250 words: what it does, what it refuses, how it was tested with the numbers, what stays open, and which AI model wrote it. It needs an independent review before it merges, so leave it a draft and stop when its tests pass.
