"""Plant faults one at a time and check that the named tests fail.

Usage: python mine/plant.py mine/plants.json
Each entry: name, file, edits (old and new), run (test files), expect (test names).
"""

import json
import re
import subprocess
import sys
from pathlib import Path


def failed(run):
    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-rfE",
            "--tb=no",
            "-p",
            "no:cacheprovider",
            *run,
        ],
        capture_output=True,
        text=True,
    )
    names = re.findall(r"^(?:FAILED|ERROR) (\S+)", done.stdout, re.M)
    last = done.stdout.strip().splitlines()[-1]
    return done.returncode, names, last


plants = json.loads(Path(sys.argv[1]).read_text())
runs = sorted({tuple(p["run"]) for p in plants})
bad = 0
for run in runs:
    code, names, last = failed(run)
    print("baseline", " ".join(run), "->", last)
    if code:
        print("THE BASELINE ISN'T CLEAN", names[:5])
        bad += 1
for p in plants:
    path = Path(p["file"])
    text = path.read_text()
    fits = [text.count(old) for old, _ in p["edits"]]
    if set(fits) != {1}:
        print("PLANT DOESN'T FIT", p["name"], fits)
        bad += 1
        continue
    changed = text
    for old, new in p["edits"]:
        changed = changed.replace(old, new)
    path.write_text(changed)
    try:
        code, names, last = failed(p["run"])
    finally:
        path.write_text(text)
    missed = [e for e in p["expect"] if not any(e in n for n in names)]
    ok = code == 1 and not missed
    bad += not ok
    print("CAUGHT" if ok else "MISSED", "|", p["name"], "|", last)
    for n in names[:8]:
        print("    ", n.split("::")[-1])
    if missed:
        print("     expected and not seen:", missed)
print("plants with a problem:", bad)
