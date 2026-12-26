"""Plant one mistake at a time in a copy, and name the tests that fail."""
import os
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path.cwd()
PROGRAM = "src/populace_dynamics/group_breakdowns/compared_run.py"
TESTS = "tests/group_breakdowns/test_compared_run.py"
TEXT = (ROOT / PROGRAM).read_text()
CHOSEN = "members_of or tables or nobody or half or table_6 or note or without_rows"
PLANTED = [
    ("labor force, step 3: 30-34 years are under 30",
     '{"Under 30": 2, "30+": 2}', '{"Under 30": 3, "30+": 1}'),
    ("labor force, step 2: 30-34 years are under 30",
     '{"Under 30": 2, "30–34": 1, "35+": 1}', '{"Under 30": 1, "30–34": 2, "35+": 1}'),
    ("fifths, step 2: the second fifth is in the middle",
     '{"Lowest two fifths": 2, "Middle fifth": 1, "Highest two fifths": 2}',
     '{"Lowest two fifths": 1, "Middle fifth": 2, "Highest two fifths": 2}'),
    ("schooling, step 2: 12-15 years are 0-11",
     '{"0–11": 1, "12+": 2}', '{"0–11": 2, "12+": 1}'),
    ("race, step 3: Black people are in the first row",
     '{"White": 1, "Black, Hispanic or other": 3}', '{"White": 2, "Black, Hispanic or other": 2}'),
    ("marital status, step 3: widowed people are married",
     '{"Married": 1, "Not married": 3}', '{"Married": 2, "Not married": 2}'),
    ("own earnings: people without a fifth join the fourth",
     'Breakdown("Own earnings", OWN, _FIFTHS, "no fifth", 2)', 'Breakdown("Own earnings", OWN, _FIFTHS, "no fifth", 3)'),
    ("the warning needs printed rows",
     '    if block.under_half:\n        item["note"]', '    if block.under_half and rows:\n        item["note"]'),
    ("the warning goes if a percent can't be worked out",
     "            breakdown.group in under_half,\n", "            breakdown.group in under_half and breakdown.group not in closed,\n"),
    ("the check takes a warning in one table alone",
     '_require(before.get("note") == after.get("note"), "another note")', "pass"),
    ("the check takes the warning on any breakdown",
     'breakdown.steps == _FIFTHS and item["note"] == UNDER_HALF', 'item["note"] == UNDER_HALF'),
    ("the check doesn't read the sentence beside a warning",
     '_require(item[body] == NOT_PRINTED, "unexpected sentence")', '_require(extra or item[body] == NOT_PRINTED, "unexpected sentence")'),
    ("any lead counts, also a rounding error",
     "> 1e-12 * len(leads)", "> 0"),
    ("half counts as under half",
     "> 1e-12 * len(leads)", ">= -1e-12 * len(leads)"),
    ("one share of all draws together",
     "leads.append((without - having) / (without + having))", "leads.append(without - having)"),
    ("a draw without anybody stops the program",
     "            if without + having > 0:\n", "            _require(without + having > 0, 'empty')\n            if True:\n"),
    ("a ranking without any weight stops the program",
     "if not pool.weight[pool[value].notna()].any():", "if False:"),
    ("test 4 with no weight at all stops the program",
     'min(missing, *people.values()) >= 0, "inconsistent', 'min(missing, *people.values()) >= 0 and counted["all"]["weighted"] > 0, "inconsistent'),
    ("test 4: only option 3 is checked",
     '                receiving = item["unweighted_receiving"]\n                _require(\n                    item["unweighted_n"] == n\n',
     '                receiving = item["unweighted_receiving"]\n                _require(\n                    (column != "option_3" or item["unweighted_n"] == n)\n'),
    ("test 4: the count of all people isn't checked",
     '                    item["unweighted_n"] == n\n', '                    (row == "all" or item["unweighted_n"] == n)\n'),
    ("test 4: more can receive the minimum than there are",
     "and 0 <= receiving <= n", "and 0 <= receiving"),
    ("test 4: men and women can receive it without being in all",
     'least["men"] + least["women"] <= most["all"]\n            and ', ""),
    ("test 4: everybody has a known sex",
     'most["men"] + most["women"] + missing', 'most["men"] + most["women"]'),
    ("test 4: a percent needs no weight",
     '\n                    and counted[row]["weighted"] > 0', ""),
    ("test 4: fewer than nobody can receive the minimum",
     "and 0 <= receiving <= n", "and receiving <= n"),
    ("test 4: an option's count is checked after the rows are chosen",
     '                    item["unweighted_n"] == n\n                    and 0', "                    0"),
]


def run(number, name, old, new):
    text = TEXT
    if old:
        if text.count(old) != 1:
            return f"{number} | {name} | NOT PLANTED: {text.count(old)} places"
        text = text.replace(old, new)
    place = Path("/tmp/planted") / str(number)
    shutil.copytree(ROOT, place)
    (place / PROGRAM).write_text(text)
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no", "-rfE", TESTS, "-k", CHOSEN],
        cwd=place, capture_output=True, text=True,
        env=dict(os.environ, PYTHONPATH=str(place / "src")),
    )
    shutil.rmtree(place)
    failed = re.findall(r"^(?:FAILED|ERROR) \S+::(.+?)(?: - .*)?$", done.stdout, re.M)
    names = {}
    for f in failed:
        names.setdefault(f.split("[")[0], []).append(f)
    last = done.stdout.strip().splitlines()[-1]
    short = ", ".join(f"{k} ({len(v)})" for k, v in names.items())
    word = "caught" if failed else ("clean" if not old else "NOT CAUGHT")
    return f"{number} | {name} | {word} | {last} | {short}"


jobs = [(0, "no mistake", "", ""), *((n, *p) for n, p in enumerate(PLANTED, 1))]
wanted = sys.argv[1:]
jobs = [j for j in jobs if not wanted or str(j[0]) in wanted]
with ThreadPoolExecutor(os.cpu_count()) as pool:
    for line in pool.map(lambda j: run(*j), jobs):
        print(line[:420], flush=True)
