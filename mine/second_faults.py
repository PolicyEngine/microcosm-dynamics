"""Five more faults, one at a time: the tests before and after the second check."""
import hashlib
import re
import subprocess
import sys
from pathlib import Path

MODULE = Path("src/populace_dynamics/award_share_score.py")
CLEAN = MODULE.read_text()
SUITES = {
    "before": "mine/test_before.py",
    "after": "tests/test_award_share_score.py",
    "own": "mine/test_second_look.py",
}
FAULTS = [
    ("1 the schedule's first row in place of its nearest",
     "(sex, year): _schedule_shares(schedule, sex, year)",
     "(sex, year): _schedule_shares(schedule, sex, min(y for _, y in schedule.pmf))"),
    ("2 the last year is the one that stands last",
     "last[sex] = max(year, last.get(sex, year))",
     "last[sex] = year"),
    ("3 awards at 65 at and after full retirement age left out",
     '("age65_before_fra", "age65_at_fra", "age65_after_fra")',
     '("age65_before_fra",)'),
    ("4 published years taken from the men's rows",
     "if _table_row(outcome, sex, year) is None:",
     "if year not in outcome.years():"),
    ("5 conversions not compared with categories",
     "if percent[group] != collapsed:",
     "if group != _CONVERSIONS and percent[group] != collapsed:"),
]


def run(suite):
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "--tb=line", SUITES[suite]],
        capture_output=True, text=True,
    )
    failed = re.findall(r"^(?:FAILED|ERROR) \S+::(\S+)", done.stdout, re.M)
    return done.returncode, failed, done.stdout.strip().splitlines()[-1]


caught = dict.fromkeys(SUITES, 0)
for suite in SUITES:
    print("clean,", suite, run(suite))
try:
    for title, old, new in FAULTS:
        assert CLEAN.count(old) == 1, (CLEAN.count(old), old)
        MODULE.write_text(CLEAN.replace(old, new))
        for suite in SUITES:
            code, failed, last = run(suite)
            hit = code == 1 and bool(failed)
            caught[suite] += hit
            print(f"fault {title}: {suite}", "CAUGHT" if hit else "MISSED", failed[:4], last)
finally:
    MODULE.write_text(CLEAN)
print("caught of", len(FAULTS), caught)
for suite in SUITES:
    print("clean again,", suite, run(suite)[2])
print(hashlib.sha256(MODULE.read_bytes()).hexdigest())
