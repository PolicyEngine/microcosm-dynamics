"""Plant one fault at a time and name the tests that fail."""

import subprocess
import sys
from pathlib import Path

MODULE = Path("src/populace_dynamics/open_population/national_start.py")
TESTS = "tests/open_population/test_national_start.py"
FAULTS = [
    (
        "the check leaves the columns of the links out",
        "        for column in theirs:\n",
        "        for column in (c for c in theirs if 'person_id' not in c"
        " and '_link' not in c):\n",
        "test_what_no_margin_counts_is_checked_too",
    ),
    (
        "a value that went missing passes",
        "    differ = known != expected\n",
        "    differ = known & ~expected\n",
        "test_what_no_margin_counts_is_checked_too",
    ),
    (
        "a column too many passes",
        "if odd or not ours.columns.is_unique:",
        "if set(theirs) - set(ours):",
        "test_a_column_too_few_or_too_many_is_not_reproduced",
    ),
    (
        "any day of December passes",
        "if (rule.month, rule.day) != (12, 31):",
        "if rule.month != 12:",
        "test_only_31_december_after_the_interviews_is_a_start",
    ),
    (
        "women are counted by their age at the start",
        'first_year = roster["age"] + 1',
        'first_year = roster["age"]',
        "test_women_of_14_to_48_are_asked_for_their_parity",
    ),
    (
        "a man linked to both counts",
        '"spouse_and_partner": women & linked[0] & linked[1],',
        '"spouse_and_partner": linked[0] & linked[1],',
        "test_only_a_woman_linked_to_both_is_counted",
    ),
]
good = MODULE.read_text()
missed = 0
for name, old, new, test in FAULTS:
    if good.count(old) != 1:
        print("FAULT NOT PLANTED", name, good.count(old))
        missed += 1
        continue
    MODULE.write_text(good.replace(old, new))
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--tb=no", "-rf", TESTS],
        capture_output=True,
        text=True,
    )
    failed = {
        line.split("::")[1].split(" ")[0].split("[")[0]
        for line in done.stdout.splitlines()
        if line.startswith("FAILED")
    }
    missed += test not in failed
    print("caught" if test in failed else "MISSED", "|", name, "|")
    print("   ", *sorted(failed))
MODULE.write_text(good)
print("faults missed:", missed)
