"""Plant one fault at a time and name the tests that fail."""

import subprocess
import sys
from pathlib import Path

MODULE = Path("src/populace_dynamics/open_population/joint_run.py")
TESTS = "tests/open_population/test_joint_run.py"
FAULTS = [
    (
        "the carried columns are left out of the comparison",
        "        written = list(frame)\n",
        "        written = [n for n in _OWNED_COLUMNS if n in frame]\n",
        "test_a_link_keeps_the_columns_that_the_plan_carries",
    ),
    (
        "nothing carried has no rows",
        "            index=range(len(plan.donors)),\n",
        "",
        "test_a_plan_that_carries_nothing_brings_the_same_arrivals",
    ),
    (
        "no word about families",
        '                schedule.provenance["families"] = "none"\n',
        "                pass\n",
        "test_a_plan_says_whether_arrivals_have_families",
    ),
    (
        "link has a default again",
        "    link: Callable[[EntrantSchedule], EntrantSchedule] | None\n",
        "    link: Callable[[EntrantSchedule], EntrantSchedule] | None = None\n",
        "test_a_plan_says_whether_arrivals_have_families",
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
        [
            *(sys.executable, "-m", "pytest", "-q", "--tb=no", "-rf", TESTS),
            *("-k", "link or plan or carr or hand or frozen or widowed"),
        ],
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
