"""Plants one fault in a copy and runs tests there. Usage: plant.py FOLDER TESTFILE FAULT [pytest arguments]"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

LINE = "        cut |= dict.fromkeys(workers, now)\n"
RECORDS = "    records = {w: outcome.benefits.records[str(w)] for w in workers}\n"
FAULTS = {
    "none": (LINE, LINE),
    "first": (LINE, "        cut |= dict.fromkeys(workers[:1], now)\n"),
    "increase": (RECORDS, "    if now % 12 == 11:\n        doubt -= {*workers}\n" + RECORDS),
}
folder, tests, fault, *more = sys.argv[1:]
at = Path(folder)
shutil.copytree("scripts", at / "scripts")
(at / "tests").mkdir()
shutil.copyfile(tests, at / "tests/test_joined_run_invented.py")
f = at / "scripts/joined_run_invented/price.py"
text = f.read_text()
old, new = FAULTS[fault]
assert text.count(old) == 1
f.write_text(text.replace(old, new))
(at / "tmp").mkdir()
found = subprocess.run(
    [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=line", "-rf", "tests", *more],
    cwd=at, capture_output=True, text=True, env=os.environ | {"TMPDIR": str((at / "tmp").resolve())},
)
lines = found.stdout.strip().splitlines()
print(*[line[:260] for line in lines if line.startswith("FAILED")], lines[-1], f"exit {found.returncode}", sep="\n")
