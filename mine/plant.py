"""Plant each fault, run the first tests and the present ones, take it out."""

import re
import shutil
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

MODULE = Path("src/populace_dynamics/earnings_recorder.py")
FIRST = "tests/test_earnings_recorder_first.py"
NOW = "tests/test_earnings_recorder.py"
FAULTS = [
    (
        "A a loss is told as a known zero",
        '"known_zero" if least == 0 else "known_amount"',
        '"known_amount" if least > 0 else "known_zero"',
    ),
    (
        "B a known amount loses its note",
        "return Amount(least, least, most, state, origin, note)",
        "return Amount(least, least, most, state, origin, None)",
    ),
    (
        "C a range is told with the row's own note",
        '            None, least, most, "unknown", origin, "coverage_unresolved"\n',
        '            None, least, most, "unknown", origin, note or "coverage_unresolved"\n',
    ),
    (
        "D the survey's 0 leaves the earnings test open",
        "    known_zero = drawn & (pay == 0)\n",
        '    known_zero = drawn & (pay == 0) & (origin == "projected")\n',
    ),
    (
        "E the survey's pay counts as covered in full",
        '"covered_least": np.where(drawn, 0.0, np.nan),',
        '"covered_least": np.where(drawn, 0.0 if origin == "projected" else pay, np.nan),',
    ),
    (
        "more 1 a person is gone in the year of the exit",
        "person.exit_year is not None and year > person.exit_year",
        "person.exit_year is not None and year >= person.exit_year",
    ),
    (
        "more 2 a weight may differ in its last digits",
        "                if weight != people[person_id].weight\n",
        "                if not math.isclose(weight, people[person_id].weight)\n",
    ),
    (
        "more 3 a range below a cent is a known amount",
        "    if least != most:\n",
        "    if most - least > 0.01:\n",
    ),
    (
        "more 4 birth and immigration change places",
        'PopulationEventKind.BIRTH: ("absent", "not_born"),\n    PopulationEventKind.SCHEDULED_ENTRY: ("unknown", "before_entry"),',
        'PopulationEventKind.SCHEDULED_ENTRY: ("absent", "not_born"),\n    PopulationEventKind.BIRTH: ("unknown", "before_entry"),',
    ),
    (
        "more 5 weights are added in single precision",
        "math.fsum(members),",
        'float(np.sum(members, dtype="float32")),',
    ),
]


def run(tests):
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--tb=no", "-p", "no:cacheprovider", tests],
        capture_output=True,
        text=True,
    )
    failed = re.findall(r"^FAILED \S+?::(\w+)", done.stdout, re.M)
    return list(dict.fromkeys(failed)), done.stdout.strip().splitlines()[-1]


shutil.copyfile("mine/first_tests.py", FIRST)
good = MODULE.read_text()
wrong = False
for tests in (FIRST, NOW):
    failed, last = run(tests)
    print("without a fault:", tests, last)
    wrong |= bool(failed)
for name, old, new in FAULTS:
    if good.count(old) != 1:
        print(name, "- NOT PLANTED:", good.count(old), "places")
        wrong = True
        continue
    MODULE.write_text(good.replace(old, new))
    for tests in (FIRST, NOW):
        failed, last = run(tests)
        when = "first tests" if tests == FIRST else "tests now  "
        print(f"{name} | {when} | {'caught' if failed else 'MISSED'} | {last}")
        print("     ", ", ".join(failed)[:300])
        wrong |= tests == NOW and not failed
    MODULE.write_text(good)
Path(FIRST).unlink()
print("module as before:", sha256(MODULE.read_bytes()).hexdigest())
sys.exit(wrong)
