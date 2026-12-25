"""Plant faults one at a time; each has to fail the test that is named."""

import re
import subprocess
import sys
from pathlib import Path

TESTS = "tests/test_older_earnings.py"
SCAN = "test_no_reader_of_finished_runs_takes_this_law"
FIT = "test_a_minimizer_scikit_learn_and_the_truth_agree_with_the_fit"
PACKAGE = "src/populace_dynamics/"
LAW = PACKAGE + "older_earnings.py"
#: (name, file, [(old, new), ...] or the text of a new file, test)
FAULTS = [
    ("a new file in src names the law and the first reader",
     PACKAGE + "planted.py",
     "from populace_dynamics.older_earnings import fit_older_earnings\n"
     "from populace_dynamics.track_b.replay import (\n"
     "    replay_earnings_on_realized_support,\n)\n", SCAN),
    ("a new file in scripts names the law and the second reader",
     "scripts/joined_run_invented/planted.md",
     "older_earnings, then project_earnings_on_realized_support\n", SCAN),
    ("the runner of the readers names the law",
     PACKAGE + "track_b/runner.py",
     [("from __future__ import annotations\n",
       "from __future__ import annotations\n\n"
       "import populace_dynamics.older_earnings  # noqa\n")], SCAN),
    ("a reader gets another name",
     PACKAGE + "track_b/replay.py",
     [("def replay_earnings_on_realized_support(", "def replay_all(")],
     SCAN),
    ("the logit is fitted without weights", LAW,
     [("        slope = design.T @ (weight * np.where(worked, none, -pay))\n",
       "        slope = design.T @ np.where(worked, none, -pay)\n"),
      ("(design * (weight * pay * none)[:, None])",
       "(design * (pay * none)[:, None])")], FIT),
    ("Newton's method stops early", LAW,
     [("_NEWTON_STEP = 1e-9", "_NEWTON_STEP = 3e-1")], FIT),
]


def failed():
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "--tb=line", "-rfE", TESTS], capture_output=True, text=True)
    lines = done.stdout.splitlines()
    names = {
        re.split(r"\[| - ", line.split("::", 1)[1])[0].strip()
        for line in lines
        if line.startswith(("FAILED ", "ERROR ")) and "::" in line
    }
    return names, lines[-1] if lines else done.stderr[-500:]


names, last = failed()
print("without a fault:", sorted(names), last)
wrong = bool(names) or "passed" not in last
for name, path, change, test in FAULTS:
    path = Path(path)
    right = path.read_text() if path.exists() else None
    if isinstance(change, str):
        assert right is None
        text = change
    else:
        text = right
        for old, new in change:
            assert text.count(old) == 1, (name, old, text.count(old))
            text = text.replace(old, new)
    path.write_text(text)
    try:
        names, last = failed()
    finally:
        path.unlink() if right is None else path.write_text(right)
    wrong |= test not in names
    print("caught" if test in names else "SURVIVED", "|", name, "|",
          sorted(names), "|", last)
sys.exit(int(wrong))
