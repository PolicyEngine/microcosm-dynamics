"""Plant one fault at a time, run the tests, and put the file back."""

import re
import subprocess
import sys
from pathlib import Path

MODULE = Path("src/populace_dynamics/cola_track_a/outside_spouses.py")
TESTS = "tests/cola_track_a/test_outside_spouses.py"
FAULTS = [
    (
        "every unmarried member's naming is left out",
        'one["spouse"] is not None and one["status"] != "divorced"',
        'one["spouse"] is not None and one["status"] == "married"',
    ),
    (
        "the assumed sexes count refused spouses too",
        '            refused[refusal] += 1\n        else:\n'
        '            sex_assumed += sex_source == "assumed_other"\n',
        '            refused[refusal] += 1\n'
        '        sex_assumed += sex_source == "assumed_other"\n'
        '        if refusal is None:\n',
    ),
    (
        "the number of dead spouses is that of the refusals",
        '"known_dead": len(dead),',
        '"known_dead": refused["spouse_dead_at_opening"],',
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
assert not names
for name, old, new in FAULTS:
    assert good.count(old) == 1, name
    MODULE.write_text(good.replace(old, new), encoding="utf-8")
    names, last = failing()
    print(f"FAULT {name}\n  caught by {names}\n  {last}", flush=True)
    MODULE.write_text(good, encoding="utf-8")
