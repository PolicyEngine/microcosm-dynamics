"""Plant each fault and run the tests as they were and as they are now."""

import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, "mine")
import plant as first  # noqa: E402  (the first round's faults)
from faults import FIVE, MORE, planted  # noqa: E402

MODULE = Path("src/populace_dynamics/trust_fund_feed.py")
SUITES = {"before": "mine/test_as_built.py", "after": "tests/test_trust_fund_feed.py"}


def tests(path):
    done = subprocess.run(
        [sys.executable, "-m", "pytest", path, "-q", "-rf", "--tb=no", "-p", "no:cacheprovider"],
        capture_output=True, text=True,
    )
    failed = re.findall(r"^FAILED \S+::(\w+(?:\[[^\]]*\])?)", done.stdout, re.M)
    return done.returncode, failed, done.stdout.strip().splitlines()[-1]


clean = MODULE.read_text()
for when, path in SUITES.items():
    code, failed, last = tests(path)
    print("clean", when, code, last, flush=True)
    if code:
        sys.exit("a clean run fails, so planting says nothing")
groups = [
    ("FIVE", FIVE), ("MORE", MORE),
    ("BRIEF", [(n, e) for n, e, *_ in first.FIVE]), ("FIRST", first.OTHER),
]
count = {}
for group, faults in groups:
    for name, edits in faults:
        MODULE.write_text(planted(clean, edits))
        try:
            for when, path in SUITES.items():
                # The first round has shown these on the tests as built.
                if when == "before" and group in ("BRIEF", "FIRST"):
                    continue
                code, failed, last = tests(path)
                key = group, when
                caught, total = count.get(key, (0, 0))
                count[key] = caught + (code == 1 and bool(failed)), total + 1
                word = {0: "MISSED", 1: "caught"}.get(code, f"ERROR {code}")
                if group in ("FIVE", "MORE") or word != "caught":
                    print(word, when, "|", group, name, "|", last, "|", *sorted(set(failed))[:4], flush=True)
        finally:
            MODULE.write_text(clean)
for (group, when), (caught, total) in count.items():
    print(group, when, f"{caught} of {total}")
code, failed, last = tests(SUITES["after"])
print("clean again", code, last)
sys.exit(code)
