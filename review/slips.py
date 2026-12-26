"""Plant one mistake at a time in a copy, and name the tests that fail."""
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path.cwd()
PROGRAM = "src/populace_dynamics/group_breakdowns/compared_run.py"
TESTS = "tests/group_breakdowns/test_compared_run.py"
TEXT = (ROOT / PROGRAM).read_text()
CHOSEN = "half or nobody or missing_weight or table_6 or public_check or public_cells or rule_10"
SLIPS = [
    ("a missing weight is overwritten",
     "if known and not pool.weight[pool[value]", "if not pool.weight[pool[value]"),
    ("ranking goes on only if nobody at all has a weight",
     "not pool.weight[pool[value].notna()].any()", "not pool.weight.any()"),
    ("a draw without weight counts as if nobody had a fifth",
     "                leads.append((without - having) / (without + having))\n",
     "                leads.append((without - having) / (without + having))\n            else:\n                leads.append(1.0)\n"),
    ("those with a fifth include people without a benefit",
     "math.fsum(weights[counted & ~lacking])", "math.fsum(weights[~lacking])"),
    ("a lead of one percent is a tie",
     "> 1e-12 * len(leads)", "> 1e-2 * len(leads)"),
    ("a row without a percent can't have anybody who gets the minimum",
     "least[row], most[row] = 0, n", "least[row], most[row] = 0, 0"),
    ("only everybody's weight is read, not each row's",
     'and counted[row]["weighted"] > 0', 'and counted["all"]["weighted"] > 0'),
    ("Table 21 has no warning",
     "    if block.under_half:\n        item", "    if block.under_half and block.table != T21:\n        item"),
    ("the check takes a longer sentence",
     "item[body] == NOT_PRINTED", "item[body].startswith(NOT_PRINTED)"),
    ("the check compares the warnings only if both tables have rows",
     '            _require(before.get("note") == after.get("note"), "another note")',
     '            _require("rows" not in after or before.get("note") == after.get("note"), "another note")'),
]


def run(number, name, old, new):
    text = TEXT
    if old:
        if text.count(old) != 1:
            return f"{number} | {name} | NOT PLANTED: {text.count(old)} places"
        text = text.replace(old, new)
    place = Path("/tmp/slips") / str(number)
    shutil.copytree(ROOT, place)
    (place / PROGRAM).write_text(text)
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=line", "-rfE", TESTS, "-k", CHOSEN],
        cwd=place, capture_output=True, text=True,
        env=dict(os.environ, PYTHONPATH=str(place / "src")),
    )
    shutil.rmtree(place)
    failed = re.findall(r"^(?:FAILED|ERROR) \S+::([\w]+)", done.stdout, re.M)
    why = set(re.findall(r"(?:Failed: |AssertionError|Refusal: ).{0,60}", done.stdout))
    word = "caught" if failed else ("clean" if not old else "NOT CAUGHT")
    last = done.stdout.strip().splitlines()[-1]
    return f"{number} | {name} | {word} | {last} | {dict(Counter(failed))} | {sorted(why)[:3]}"


jobs = [(0, "no slip", "", ""), *((n, *p) for n, p in enumerate(SLIPS, 1))]
wanted = sys.argv[2:]
jobs = [j for j in jobs if not wanted or str(j[0]) in wanted]
with ThreadPoolExecutor(int(sys.argv[1])) as pool:
    for line in pool.map(lambda j: run(*j), jobs):
        print(line[:700], flush=True)
