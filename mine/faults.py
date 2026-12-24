"""Put one fault at a time into the module and list the tests that fail.

Each fault is held against the first version of the test file and against the
present one.
"""

import re
import subprocess
import sys
from pathlib import Path

MODULE = Path("src/populace_dynamics/open_population/entrant_histories.py")
AFTER = Path("tests/open_population/test_entrant_histories.py")
BEFORE = Path("tests/open_population/test_entrant_histories_before.py")
BEFORE.write_text(Path("mine/tests_before.py").read_text())
CLEAN = MODULE.read_text()

FAULTS = (
    (
        "1 a weight of zero is refused",
        "(bool, np.bool_, str)) and weight >= 0",
        "(bool, np.bool_, str)) and weight > 0",
    ),
    (
        "2 a weight by its binary value",
        "Fraction(repr(float(value)))",
        "Fraction(float(value))",
    ),
    (
        "3 the last refused month's reason",
        "    for answer in answers:\n        if answer.state == REFUSED:",
        "    for answer in answers[::-1]:\n        if answer.state == REFUSED:",
    ),
    (
        "4 domains takes either convention's answer",
        "day == month and way == convention and state != REFUSED",
        "day == month and state != REFUSED",
    ),
    (
        "5 no earlier disability read as unknown",
        "    if entrant.disability_periods is not None:\n",
        "    if entrant.disability_periods:\n",
    ),
    (
        "extra 6 the entry year's pay lost",
        "        if year >= entrant.entry_year:\n",
        "        if year > entrant.entry_year:\n",
    ),
    (
        "extra 7 one answer of many persons counts as sure",
        "    return len(answer.outcomes) > 1 or any(\n",
        "    return any(\n",
    ),
    (
        "extra 8 a date or month listed twice is asked twice",
        "    return tuple(sorted(set(value)))\n",
        "    return tuple(sorted(value))\n",
    ),
    (
        "extra 9 a period may end on the first needed day",
        "                period.end < first,\n",
        "                period.end <= first,\n",
    ),
)


def run(path):
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
        + ["--tb=no", "-rfE", str(path)],
        capture_output=True,
        text=True,
    )
    failed = re.findall(r"^(?:FAILED|ERROR) \S+::(\S+)", done.stdout, re.M)
    last = (done.stdout.splitlines() or [done.stderr[-300:]])[-1]
    return failed, re.sub(r" in .*", "", last)


bad = 0
for path in (BEFORE, AFTER):
    failed, last = run(path)
    bad += bool(failed) or "passed" not in last
    print("clean", path.name, last, failed)
caught = {BEFORE: 0, AFTER: 0}
for title, old, new in FAULTS:
    if CLEAN.count(old) != 1:
        print("NOT PLANTED", title, CLEAN.count(old))
        bad += 1
        continue
    MODULE.write_text(CLEAN.replace(old, new))
    try:
        for path in caught:
            failed, last = run(path)
            mine = not title.startswith("extra")
            caught[path] += bool(failed) and mine
            bad += mine and path is AFTER and not failed
            word = "caught" if failed else "MISSED"
            when = "before" if path is BEFORE else "after"
            print(word, when, "|", title, "|", last, failed[:4])
    finally:
        MODULE.write_text(CLEAN)
assert MODULE.read_text() == CLEAN
BEFORE.unlink()
print("of my five, before:", caught[BEFORE], "after:", caught[AFTER])
sys.exit(min(bad, 99))
