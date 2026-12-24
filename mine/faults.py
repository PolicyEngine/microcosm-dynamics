"""Five faults of the second check, against the first and the repaired tests."""

import re
import subprocess
import sys
from pathlib import Path

MODULE = Path("src/populace_dynamics/benefit_totals.py")
FILES = {"before": "tests/test_first_version.py", "after": "tests/test_benefit_totals.py"}
FAULTS = [
    (
        "an own benefit is compared without its delayed credits",
        "return g.own_monthly_benefit(own, params)[1]",
        "return g.own_monthly_benefit(own, params)[0]",
    ),
    (
        "full retirement age loses its months",
        "limit = params.fra_months(birth_year)",
        "limit = params.fra_months(birth_year) // 12 * 12",
    ),
    (
        "a person refused alone weighs 1",
        "person, claim, year, family.outcome.weight, ROLE_WITHOUT_TYPE",
        "person, claim, year, Fraction(1), ROLE_WITHOUT_TYPE",
    ),
    (
        "one worker type's source speaks for the other",
        "and table.two_benefits[line.beneficiary_type] is None",
        "and not any(table.two_benefits.values())",
    ),
    (
        "a withheld second benefit is in the row's money",
        "line.second_type in _SPOUSE_OR_SURVIVOR and line.second_dollars\n",
        "line.second_type in _SPOUSE_OR_SURVIVOR\n",
    ),
]


def failures(path):
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
        + ["--tb=no", "-rf", path],
        capture_output=True,
        text=True,
    )
    last = done.stdout.strip().splitlines()[-1]
    return sorted(set(re.findall(r"FAILED \S+::(\w+)", done.stdout))), last


sound = MODULE.read_text()
for when, path in FILES.items():
    names, last = failures(path)
    print("without a fault,", when, ":", last)
    if names or " passed" not in last:
        sys.exit("a test fails without a fault")
caught = dict.fromkeys(FILES, 0)
for what, right, wrong in FAULTS:
    if sound.count(right) != 1:
        sys.exit(f"NOT PLANTED: {what} {sound.count(right)}")
    MODULE.write_text(sound.replace(right, wrong))
    try:
        for when, path in FILES.items():
            names, last = failures(path)
            caught[when] += bool(names)
            print(what, "|", when, "|", names or "SURVIVED", "|", last)
    finally:
        MODULE.write_text(sound)
print("caught of", len(FAULTS), caught)
assert MODULE.read_text() == sound
