"""Take each new line of the program out, or turn it round, one at a time."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

RUN = "src/populace_dynamics/group_breakdowns/compared_run.py"
TESTS = "tests/group_breakdowns/test_compared_run.py"
ROOT = Path.cwd()
text = (ROOT / RUN).read_text()
START = "    # A case without a number has 1 to 99 people"
STEP = text[text.index(START) : text.index("    return frozenset(withheld)")]
OWN = "if n[:2] == last[:2] and n != last]"

# name, old text, new text
CHANGES = [
    ("the whole step", STEP, ""),
    ("few left out", "        if small(times[last]):\n            continue\n", ""),
    ("each option's own cases", OWN, "if n[0] == last[0] and n != last]"),
    ("each group's own cases", OWN, "if n[1] == last[1] and n != last]"),
    ("not itself", OWN, "if n[:2] == last[:2]]"),
    ("a withheld case", "        if not withheld.isdisjoint(cases):\n", "        if False:\n"),
    ("199, not 200", "people @ times[last] < 199\n", "people @ times[last] < 200\n"),
    ("199, not 198", "people @ times[last] < 199\n", "people @ times[last] < 198\n"),
    ("only beside a few", "        elif few:\n", "        elif True:\n"),
    ("cases with a number", "sum(times[n] for n in cases if n not in few)", "sum(times[n] for n in cases)"),
    ("one person, not none", "> 99 * len(few) - 98\n", "> 99 * len(few) - 99\n"),
    ("one person, not two", "> 99 * len(few) - 98\n", "> 99 * len(few) - 97\n"),
    ("99 for each other one", "> 99 * len(few) - 98\n", "> 99 - 98\n"),
    ("in any draw", "        if shows.any():\n", "        if shows.all():\n"),
]
NOTICE = "share_that_shows or one_draw_withholds or one_option_alone or never_show or several_cases or small_group_in_one_draw"
CHANGES = [(*c, NOTICE) for c in CHANGES]


def tests(place, names):
    env = dict(os.environ, PYTHONPATH=f"{place}/src", COLUMNS="260")
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:warnings", "--tb=no", "-rfE", TESTS, "-k", names],
        cwd=place, env=env, capture_output=True, text=True, timeout=200,
    )
    found = re.findall(r"^(FAILED|ERROR) \S+?::(\S+)(?: - (.*))?$", done.stdout, re.M)
    return done.returncode, found, done.stdout.strip().splitlines()[-1:]


mine = CHANGES
with tempfile.TemporaryDirectory() as folder:
    place = Path(folder)
    for name in ("src", "tests", "scripts", "data", "docs"):
        shutil.copytree(ROOT / name, place / name)
    shutil.copy(ROOT / "pyproject.toml", place)
    names = " or ".join(sorted({c[3] for c in mine}))
    code, found, last = tests(place, names)
    print("unchanged: exit", code, last, found[:5], flush=True)
    for name, old, new, names in mine:
        if text.count(old) != 1:
            print(f"{name}: NOT TRIED, the text occurs {text.count(old)} times", flush=True)
            continue
        (place / RUN).write_text(text.replace(old, new))
        try:
            code, found, last = tests(place, names)
        except subprocess.TimeoutExpired:
            print(f"{name}: TIMED OUT", flush=True)
            continue
        verdict = "noticed" if code == 1 and found else "MISSED"
        first = f"{found[0][1][:80]} | {found[0][2][:60]}" if found else ""
        print(f"{name}: {verdict} {last[0][:40] if last else ''} {first}", flush=True)
