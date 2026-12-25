# One earnings record a person and year

## 1. What it's for

The projections treat all labor income as covered by Social Security, and nothing holds what the retirement earnings test counts or how far unknown pay could move a result. After this pull request, one record a person and year serves payroll, benefits and the earnings test. Unknown pay stays unknown.

## 2. What to build

One new module of frozen dataclasses, `src/populace_dynamics/earnings_record.py`. Whole cents of that year go in, `Fraction` cents come out. The caller decides coverage and earnings-test status.

- `PayPart(part_id, kind, amount_cents, coverage, earnings_test, reason=None)`: one job or business. `coverage` is one of `STATUSES` in `src/populace_dynamics/covered_payroll.py`; `earnings_test` is `counts`, `excluded` or `unresolved`. An amount of `None`, an `unresolved` or an `excluded` needs a `reason`, free text from the caller.

|`kind`|`coverage`, besides `noncovered` and `unresolved`|Loss allowed|
|-|-|-|
|`wage`|`covered_wage`|no|
|`church_wage`: work for a church that elected out (42 U.S.C. 410(a)(8)(B))|`covered_self_employment`|no|
|`self_employment`: net profit|`covered_self_employment`|yes|
|`unknown`: type not known|none|yes|

- `PayYear(person_id, year, weight, parts, odd_year_carry_affected, known_zero=False)`. A year without pay has `known_zero=True` and no parts. Even in a refused year, `person_id` is non-empty text, `weight` a positive `int` or `Fraction`, and cents are plain `int`s.
- `person_year(pay)` returns the `PersonYear` of `covered_payroll.py`, with probability one on the given statuses. `church_wage` has `se_unit="church_employee"`, the rest `"ordinary"`.
- `earnings_record(pay, parameters)`, with that module's `PayrollParameters`, returns an `EarningsRecord`: `pay`, `payroll`, `least`, `most`, `earnings_test`, `refusal`.
- `earnings_records(pays, parameters_by_year)` returns `EarningsRecords(records, counts)`: `records` by year and person, `counts` a tuple of `Count(year, label, rows, weight)`. Labels, all in every year: `everybody`; `refused`, `unresolved` (coverage or earnings test) and `complete`, which add up to it; `coverage_unresolved` and part 3's reasons, which can overlap.
- `work_earnings(record, wages_by_month, self_employment_months, substantial_service_months=())` returns the `WorkEarnings` of `track_b/ret_ledger.py`, in dollars. The caller's twelve monthly wages, in cents, must add up to the counted wages; months are tuples.

**Payroll.** `payroll` is what `compute_person_year` returns. Its creditable pay (`oasdi_person_taxable_payroll`; before the yearly maximum, `covered_employee_wages_uncapped` plus `covered_seca_base_uncapped`) leaves unresolved parts out. So the record adds a range, two more `PersonPayroll`s:

- `least`: unresolved gains noncovered, unresolved losses covered as self-employment.
- `most`: unresolved gains covered, unresolved losses noncovered. That's exact, unless an `unknown` gain is unresolved: it could be wages, or lift a business over the $400 of 411(b)(2). Then take it as wages with both thresholds 0; `most` is too high by less than their sum.

**The earnings test** (`docs/design/covered_earnings_v2.md`, section 2.3) follows 42 U.S.C. 403(f)(5): "his wages for services rendered in such year and his net earnings from self-employment", less a net loss. `earnings_test` holds `wages`, `net_self_employment`, `total` and `unresolved`:

- Wages have no yearly maximum. A noncovered wage counts too, for work as an employee in the United States or active military service abroad, if it isn't self-employment income ((C)).
- For `net_self_employment`, add up the `self_employment` parts. Multiply a net gain by `1 - net_earnings_tax_rate / 2`, the deduction of 411(a)(11); count a net loss in full. Then add `church_wage` times the same factor. The $400 and $100 thresholds don't apply. An exempt minister's noncovered business counts too ((B)(i)).
- An `excluded` part, such as a retirement payment ((C)(i)), stays out.
- One `unresolved` part makes all three amounts `None`; `unresolved` lists each one's ID, reason (part 3) and amount. An `unknown` part must be `unresolved`. A covered wage can't be: 403(f)(6) presumes wages earned in the year they're paid.

## 3. What it refuses

- `refusal`, on a record that keeps `pay` but has no amounts: `no_pay_record` (no parts, no known zero) or `amount_unknown`.
- Earnings-test reasons: `wage_eligibility_unresolved` (`wage`), `self_employment_facts_unresolved` (`self_employment`, `church_wage`), `remuneration_type_unresolved` (`unknown`).
- `ValueError`: anything that part 2 rules out; a part ID or person-year given twice; a year without parameters; `person_year` for a refused year; `work_earnings` without an earnings-test total.

## 4. Tests, before the code

`tests/test_earnings_record.py`, in dollars. Maximum 100,000; rates 6.2, 6.2 and 12.4 percent, for net earnings 15.3 (factor 0.9235); thresholds 400 and 100. Unless noted, parts count for the earnings test.

1. Covered wages 50,000, a noncovered State job 8,000, covered businesses 12,000 and -2,000, a wage of 3,000 with both statuses unresolved. Total 71,000; creditable 59,235 to 62,235; no earnings-test total, one entry of 3,000. If that part counts, 70,235.
2. Covered wages 20,000 and a covered loss of 5,000: creditable 20,000, earnings test 15,000. With 2,000 a month to October and self-employment all year, `countable_earnings` of `ret_ledger.py` gives 15,000, or 9,498 for `fra_month=7`.
3. A covered business of 300: creditable 0, earnings test 277.05. With another of 200, coverage unresolved: 0 to 461.75, and 461.75. With an `unknown`, unresolved 200 instead: 0 to 477.05, no total.
4. Covered wages 105,000, a covered business of 20,000 and a wage of 3,000, coverage unresolved: earnings test 126,470; creditable 123,470 to 126,470 before the maximum, 100,000 after.
5. A covered church wage of 200 and business of 300: creditable 184.70, earnings test 461.75. With a business loss of 1,000 instead: 184.70 and -815.30.
6. A known zero gives zeros. No parts, or an amount of `None`, gives a refusal, and `person_year` raises. The first people of cases 1 and 2 and these three, weights 1 to 5: everybody 15, refused 9, unresolved 1, complete 5.

**Properties,** on 500 drawn years with a fixed seed: `covered_employee_wages_uncapped`, `covered_se_net_earnings_pre_seca`, `noncovered_earnings` and `unresolved_earnings` add up to `total_earnings`; part order changes nothing; `build_annual_payroll` equals the weighted sum of `payroll` over records without a refusal.

**Independent comparison:** on the same years, a function in the test that imports neither `earnings_record` nor `covered_payroll` works out the earnings test, and creditable pay for every way to resolve unresolved parts (`unknown` as wage or business). `least` equals the lowest, `most` the highest or, with an unresolved `unknown` gain, less than $500 above.

**Faults to catch:** a net loss cut by the factor (case 2); the State job left out of the earnings test (1); the $400 threshold used there (3); the maximum used there (4); a missing amount read as 0 (6).

## 5. What it must not touch

No existing file has to change; all of `src/populace_dynamics` is sealed. Don't edit `scripts/first_estimates_birth_evidence.py` or `tests/tier_counts.json`: the owner adds both lines before merging, and until then two checks on GitHub fail for that reason alone.

## 6. What stays open

- Who sets the statuses. Until then all labor income is one `unknown` part, and this says nothing about real people.
- Who supplies the parameters. The deduction of 411(a)(11) starts in 1990; before, `net_earnings_tax_rate` is 0.
- Two readings are settled: build them, don't refuse. A net loss gets no deduction under 411(a)(11), a share of "net earnings". And 411(i) keeps church pay apart from a business loss in the earnings test too; section 2.3 leaves that open.
- This isn't the design note's handoff table (section 2.5): no probabilities, draws or sources.

**How to work.** Branch from `master`. Python 3.14, NumPy, pandas, pytest; no new dependency. Run your new tests and the test files of the modules that you call, not the whole suite. Format with Black at 79 characters and Ruff. Use invented data only: no survey file, no download, no result of the project's own comparisons, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md` or `paper/`. If the law, a table or this brief leaves two readings, take none: raise a named refusal, and list the question in the pull request. Open a draft pull request with a plain title of at most ten words, and a description of at most 250 words: what it does, what it refuses, how it was tested with the numbers, what stays open, and which AI model wrote it. It needs an independent review before it merges, so leave it a draft and stop when its tests pass.
