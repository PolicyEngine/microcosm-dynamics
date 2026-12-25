"""Do the other tests notice what the rule's own tests missed?"""
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import planted

TOP, OUT = Path.cwd(), Path("/tmp/survivors")
BY_NAME = {name: (old, new) for name, old, new, *_ in planted.M}
FIRST = ["1 race, step 2", "1 marital status, step 2", "1 ages, step 3", "4 families of all draws together",
         "7 a joined row after an own one", "11 half in the first draw"]
SECOND = ["one feature: own fifths by shared pay"]
THIRD = ["before: no reason needed"]


def run(names, words, limit):
    where = OUT / re.sub(r"\W+", "_", names[0])
    shutil.copytree(TOP, where, ignore=shutil.ignore_patterns("review", ".git", "runs"))
    path = where / planted.PROGRAM
    text = path.read_text()
    for name in names:
        old, new = BY_NAME[name]
        assert text.count(old) == 1, name
        text = text.replace(old, new)
    path.write_text(text)
    env = os.environ | dict(PYTHONPATH=str(where / "src"))
    start = time.time()
    command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:warnings", "-p", "no:xdist", "--tb=line", "-rfE", planted.TESTS, "-k", words]
    try:
        done = subprocess.run(command, cwd=where, env=env, capture_output=True, text=True, timeout=limit)
        lines = [x[:250] for x in done.stdout.splitlines() if x.startswith(("FAILED", "ERROR"))]
        last = done.stdout.strip().splitlines()[-1]
    except subprocess.TimeoutExpired as error:
        lines, last = [], "too long: " + (error.stdout or b"").decode()[-300:]
    print("+".join(names), "|", last, "|", round(time.time() - start), "s")
    for line in lines[:12]:
        print("   ", line)
    sys.stdout.flush()


rest = f"not ({planted.QUICK})"
run(SECOND, "poverty_rows or every_row or weighted_fifths or poverty_both or their_own_shares", 200)
run(THIRD, "reason or explained or left_out or all_cases", 120)
run(FIRST, rest, 520)
