"""Plants one fault at a time, runs the tests, puts it back."""
import re, subprocess, sys
P = "src/populace_dynamics/insured_awards.py"
FAULTS = [
    ("_exact: a float by its binary digits", "    return Fraction(str(value))\n", "    return Fraction(float(value))\n"),
    ("_by_age: exactly 1 per person refused", "        if number > 1:\n", "        if number >= 1:\n"),
    ("rates_per_insured: times the share", "at: number / share[at] if number else number", "at: number * share[at] if number else number"),
    ("rates_per_insured: a yearly rate taken for a chance", "-math.expm1(-chance) if yearly else chance", "chance"),
    ("_december_before: December of the award's year", "    return date(year - 1, 12, 1)\n", "    return date(year, 12, 1)\n"),
    ("_other_months: October instead of July", "        date(year, 7, 1),\n", "        date(year, 10, 1),\n"),
    ("_other_months: August a year late", "        date(year - 1, 8, 1),\n", "        date(year, 8, 1),\n"),
    ("_at_risk: the lowest age left out", "(year - 1 - birth_year >= rates.spec.min_award_age)", "(year - 1 - birth_year > rates.spec.min_award_age)"),
    ("_at_risk: the year of retirement age let in", "& (year < fra_year)", "& (year <= fra_year)"),
    ("step: age at the year's end", '    start_age = year - 1 - people["birth_year"]', '    start_age = year - people["birth_year"]'),
    ("step: unsettled people awarded", "[answer.status is Status.INSURED for answer in answers]", "[answer.status is not Status.NOT_INSURED for answer in answers]"),
    ("_weights: people counted equally", "    return np.array(weights, dtype=np.float64)\n", "    return np.ones(len(weights))\n"),
    ("_expected: people times chance", 'math.fsum(rows["weight"] * rows["chance"])', 'math.fsum(rows["chance"])'),
    ("award_counts: everybody's weight as awards", 'math.fsum(awarded["weight"])', 'math.fsum(rows["weight"])'),
    ("expected_awards: everybody is the insured only", "                _expected(log),\n", '                _expected(log[log["status"] == "insured"]),\n'),
    ("missed_by_december: an unknown month hides a yes", "                        Status.INSURED,\n                        Status.UNSETTLED,\n", "                        Status.UNSETTLED,\n                        Status.INSURED,\n"),
    ("missed_by_december: the first month only", "for month in _other_months(year)", "for month in _other_months(year)[:1]"),
    ("step: the caller's own log goes to the engine", "newcomers = None if outside_log is None else dict(outside_log)", "newcomers = outside_log"),
    ("step: rows from before are lost", "newcomers = None if outside_log is None else dict(outside_log)", "newcomers = None if outside_log is None else {}"),
    ("_logs: text for a no passes", "                and isinstance(awarded, (bool, np.bool_))\n", ""),
    ("_logs: a number for a reason passes", "                and isinstance(reason, str)\n", ""),
    ("_logs: a number for a basis passes", "                and isinstance(basis, str)\n", ""),
    ("_logs: a list for a status is looked up", "            not isinstance(status, str)\n            or status not in known\n", "            status not in known\n"),
    ("_logs: any rule passes", "            or rule != INSURED_IN_DECEMBER_BEFORE\n", ""),
    ("todays_table: women's rates for men", "float(rates.incidence[index, age])", "float(rates.incidence[0, age])"),
]
good = open(P).read()
caught = 0
for n, (name, old, new) in enumerate(FAULTS):
    assert good.count(old) == 1, (good.count(old), name)
    open(P, "w").write(good.replace(old, new))
    try:
        out = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no", "--maxfail=3", "tests/test_insured_awards.py", "-k", "not 200_careers and not three_years and not one_month"], capture_output=True, text=True).stdout
    finally:
        open(P, "w").write(good)
    failed = re.findall(r"^(?:FAILED|ERROR) \S+::(\S+)", out, re.M)
    caught += bool(failed)
    print(n, name, "->", " ".join(failed) or "NOT CAUGHT", flush=True)
print(caught, "of", len(FAULTS), "caught")
sys.exit(caught != len(FAULTS))
