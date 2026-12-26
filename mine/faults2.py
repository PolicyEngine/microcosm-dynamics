"""Plants one fault at a time, runs the tests, puts it back."""
import re, subprocess, sys
P = "src/populace_dynamics/insured_awards.py"
FAULTS = [
    ("step: awards written to other rows", "values[rows[awardable]] = drawn", "values[np.flatnonzero(awardable)] = drawn"),
    ("step: weights of other rows in the log", '"weight": weight[rows]', '"weight": weight[: len(rows)]'),
    ("step: every insured person logged as awarded", 'awarded[awardable] = (drawn["di_event"] == "award").to_numpy()', "awarded[awardable] = True"),
    ("_ask: fully insured instead of the disability test", "InsuredTest.DISABILITY, month)", "InsuredTest.FULLY, month)"),
    ("_logs: years as they come", "return sorted(logs, key=lambda item: item[0])", "return logs"),
    ("_logs: a person may stand twice", '        _check_person_ids(log["person_id"], f"the log of {year}")\n', ""),
    ("award_counts: expected awards of the awarded only", "                        _expected(rows),\n                        len(awarded),", "                        _expected(awarded),\n                        len(awarded),"),
    ("expected_awards: two bases pass", "if len(basis) > 1:", "if len(basis) > 2:"),
    ("missed_by_december: the unsettled are asked too", 'log[log["status"] == Status.NOT_INSURED.value]', 'log[log["status"].isin(["not_insured", "unsettled"])]'),
    ("rates_per_insured: awards of zero need a share", "any(number and not share[at] for", "any(not share[at] for"),
    ("_by_age: a second cell wins", "            if (sex, age) in out:\n", "            if False:\n"),
    ("_by_age: a percent is a number per 1,000", "_exact(value) / table.unit.value", "_exact(value) / max(table.unit.value, 1000)"),
    ("step: a year's second log replaces the first", "    if year in status_log:\n", "    if False:\n"),
]
good = open(P).read()
caught = 0
for n, (name, old, new) in enumerate(FAULTS):
    assert good.count(old) == 1, (good.count(old), name)
    open(P, "w").write(good.replace(old, new))
    try:
        out = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no", "--maxfail=2", "tests/test_insured_awards.py"], capture_output=True, text=True).stdout
    finally:
        open(P, "w").write(good)
    failed = re.findall(r"^(?:FAILED|ERROR) \S+::(\S+)", out, re.M)
    caught += bool(failed)
    print(n, name, "->", " ".join(failed) or "NOT CAUGHT", flush=True)
print(caught, "of", len(FAULTS), "caught")
sys.exit(caught != len(FAULTS))
