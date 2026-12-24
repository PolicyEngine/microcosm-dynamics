"""Five more faults, one at a time, against the tests before and after."""

import re
import subprocess
import sys
from pathlib import Path

MODULE = Path("src/populace_dynamics/older_earnings.py")
FAULTS = [
    ("rows of 70 are fitted too", 'rows["age"].between(FIRST_AGE, LAST_AGE)',
     'rows["age"].between(FIRST_AGE, LAST_AGE + 1)'),
    ("0 last and unknown earlier is drawn as neither",
     'name = "last_unknown" if last > 0 else "none_unknown"',
     'name = "last_unknown" if last > 0 else "neither"'),
    ("a row without pay and last amount counts as no_last_amount",
     '[rows["weight"] == 0, rows["pay"].isna(), rows["last"].isna()],\n        _COUNTS[:3],',
     '[rows["weight"] == 0, rows["last"].isna(), rows["pay"].isna()],\n'
     '        ["weight_zero", "no_last_amount", "pay_unknown"],'),
    ("a wage index that is no number passes",
     "if not (np.isfinite(index) and index > 0):", "if False:"),
    ("Newton stops at a thousandth", "_NEWTON_STEP = 1e-9", "_NEWTON_STEP = 1e-3"),
]
SETS = {"before": "mine/before_tests.py", "after": "tests/test_older_earnings.py"}


def failed(tests):
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--tb=no", "-rfE", "-p",
         "no:cacheprovider", tests, "-k", "not under_65"],
        capture_output=True, text=True,
    )
    lines = done.stdout.splitlines()
    names = {re.split(r"[\[ ]", line.split("::")[1])[0]
             for line in lines if line.startswith(("FAILED", "ERROR")) and "::" in line}
    return sorted(names), lines[-1]


text = MODULE.read_text()
for label, tests in SETS.items():
    print("no fault,", label, *failed(tests))
for what, old, new in FAULTS:
    print("*", what, "| places:", text.count(old))
    MODULE.write_text(text.replace(old, new))
    for label, tests in SETS.items():
        names, last = failed(tests)
        print("   ", label, "CAUGHT" if names else "MISSED", names, "|", last)
    MODULE.write_text(text)
