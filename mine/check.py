"""Run the tests on the module, on its former version and with planted faults.

The plan beside this file names the module, its tests, a few lines that let
the former version take the new arguments, and the faults.
"""

import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import plan  # noqa: E402

MODULE = Path(plan.MODULE)
NEW = MODULE.read_text()


def tests(*more):
    began = time.time()
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-rf", "--tb=line"]
        + ["-p", "no:cacheprovider", *more, *plan.TESTS],
        capture_output=True,
        text=True,
    )
    lines = done.stdout.splitlines()
    failed = {}
    for line in lines:
        found = re.match(r"(?:FAILED|ERROR) \S*?::(.+?)(?: - (.*))?$", line)
        if found:
            failed[found[1]] = (found[2] or "")[:150]
    last = lines[-1] if lines else done.stderr[-300:]
    return failed, last, time.time() - began


def show(title, failed, last, seconds, most=40):
    print(f"\n## {title}\n{last} [{seconds:.0f} s]")
    for name, why in list(failed.items())[:most]:
        print("  ", name, "|", why)
    if len(failed) > most:
        print("   and", len(failed) - most, "more")


failed, last, seconds = tests("--durations=5")
show("the module as it is now", failed, last, seconds)
clean = set(failed)

MODULE.write_text(Path(plan.FORMER).read_text() + plan.SHIM)
failed, last, seconds = tests()
MODULE.write_text(NEW)
show("the former module, with the new tests", failed, last, seconds)
for name in plan.FAILS_BEFORE:
    hit = [test for test in failed if test.startswith(name)]
    print("  ", "FAILED AS PLANNED" if hit else "DID NOT FAIL", name, len(hit))

for title, pairs, named in plan.FAULTS:
    planted = NEW
    for old, new in pairs:
        assert planted.count(old) == 1, (title, planted.count(old), old)
        planted = planted.replace(old, new)
    MODULE.write_text(planted)
    failed, last, seconds = tests()
    MODULE.write_text(NEW)
    failed = {name: why for name, why in failed.items() if name not in clean}
    show(f"fault: {title}", failed, last, seconds, most=8)
    hit = [test for test in failed if test.startswith(named)]
    print("  ", "CAUGHT by" if hit else "NOT CAUGHT by", named, len(hit))
