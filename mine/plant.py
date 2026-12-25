"""Plant faults one at a time; each has to fail exactly the tests named.

    python mine/plant.py FAULTS.py

FAULTS.py sets MODULE, TESTS and FAULTS, a list of (name, [(old, new), ...],
{names of tests that have to fail}).  The files come back afterwards.
"""

import re
import runpy
import subprocess
import sys
from pathlib import Path


def failed(tests):
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "--tb=line", "-rfE", *tests],
        capture_output=True, text=True,
    )
    lines = done.stdout.splitlines()
    names = {
        re.split(r"\[| - ", line.split("::", 1)[1])[0].strip()
        for line in lines
        if line.startswith(("FAILED ", "ERROR ")) and "::" in line
    }
    return names, lines[-1] if lines else done.stderr[-500:]


def main():
    plan = runpy.run_path(sys.argv[1])
    module, tests = Path(plan["MODULE"]), plan["TESTS"]
    right = module.read_text()
    names, last = failed(tests)
    print("without a fault:", sorted(names), last)
    wrong = bool(names) or "passed" not in last
    for name, changes, expected in plan["FAULTS"]:
        text = right
        for old, new in changes:
            assert text.count(old) == 1, (name, old, text.count(old))
            text = text.replace(old, new)
        module.write_text(text)
        try:
            names, last = failed(tests)
        finally:
            module.write_text(right)
        good = expected <= names
        wrong |= not good
        print("caught" if good else "SURVIVED", "|", name, "|",
              sorted(names), "|", last)
    return int(wrong)


sys.exit(main())
