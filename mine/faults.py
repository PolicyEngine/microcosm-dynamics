"""Plant one fault at a time, run the tests, and put the file back."""

import re
import subprocess
import sys
from pathlib import Path

MODULE = Path("src/populace_dynamics/income_resources/starting_wealth.py")
TESTS = "tests/income_resources/test_starting_wealth.py"
FAULTS = [
    (
        "the list holds the head only",
        '            for adult in _ADULTS\n'
        '            for concept in ("coverage", "tax_deferred")\n',
        '            for adult in ("head",)\n'
        '            for concept in ("coverage", "tax_deferred")\n',
    ),
    (
        "the pension state forgets the word",
        'decided = ("none", "not_asked", "not_asked_or_unknown")',
        'decided = ("none", "not_asked")',
    ),
    (
        "the wife's pensions of 2013 aren't in the list",
        '        ("wife", "retirement_pensions_receipt", 2013),\n',
        "",
    ),
    (
        "such a plan counts as unknown",
        '_UNKNOWN_ACCOUNTS = (\n',
        '_UNKNOWN_ACCOUNTS = (\n    "not_asked_or_unknown",\n',
    ),
]


def failing():
    done = subprocess.run(
        [
            *(sys.executable, "-m", "pytest", "-q", "-rfE", "--tb=no"),
            *("-p", "no:cacheprovider", TESTS),
        ],
        capture_output=True,
        text=True,
    )
    names = re.findall(r"^(?:FAILED|ERROR) \S+::(\S+)", done.stdout, re.M)
    return names, done.stdout.strip().splitlines()[-1]


good = MODULE.read_text(encoding="utf-8")
names, last = failing()
print("no fault:", names, last, flush=True)
for name, old, new in FAULTS:
    assert good.count(old) == 1, name
    MODULE.write_text(good.replace(old, new), encoding="utf-8")
    names, last = failing()
    print(f"FAULT {name}\n  caught by {names}\n  {last}", flush=True)
    MODULE.write_text(good, encoding="utf-8")
