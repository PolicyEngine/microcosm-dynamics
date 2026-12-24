"""The new tests on the program before, and with each new line out or turned round."""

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
NAMES = "loss or infinite"
SPOUSES = "        spouses, _without_losses(raw.observed_earnings), cohort.start_year\n    )\n"
RAW = "        spouses, raw.observed_earnings, cohort.start_year\n    )\n"
RULE = 'pay.earnings.between(-np.inf, 0, inclusive="neither")'
ALL = "    careers = pd.concat([careers, theirs])\n"
COHORT = "        pool.copy(), raw.observed_earnings, cohort.start_year\n"

# name, old text, new text
CHANGES = [
    ("spouses in tests 1 and 3", SPOUSES, RAW),
    ("the survey file in test 2", "_without_losses(inputs.observed_earnings)[", "inputs.observed_earnings["),
    ("the zero", "pay.earnings.mask(loss, 0.0)", "pay.earnings"),
    ("a gap instead of a zero", "mask(loss, 0.0)", "mask(loss, np.nan)"),
    ("the size of the loss as pay", "mask(loss, 0.0)", "mask(loss, -pay.earnings)"),
    ("infinite as zero", RULE, "pay.earnings.lt(0)"),
    ("missing as zero", RULE, "~pay.earnings.gt(-np.inf) | pay.earnings.lt(0)"),
    ("after the skipped years", SPOUSES, RAW + "    theirs = _without_losses(theirs)\n"),
    ("the cohort's careers too", ALL, "    careers = _without_losses(pd.concat([careers, theirs]))\n"),
    ("the cohort's answers too", COHORT, COHORT.replace("raw.observed_earnings", "_without_losses(raw.observed_earnings)")),
    ("the sentence", "            \"farm. A year with a loss counts as a year without pay. \"\n", "            \"farm. \"\n"),
]


def tests(place):
    env = dict(os.environ, PYTHONPATH=f"{place}/src", COLUMNS="260")
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:warnings", "--tb=no", "-rfE", TESTS, "-k", NAMES],
        cwd=place, env=env, capture_output=True, text=True, timeout=300,
    )
    found = re.findall(r"^(FAILED|ERROR) \S+?::(\S+)(?: - (.*))?$", done.stdout, re.M)
    return done.returncode, found, (done.stdout.strip().splitlines() or [""])[-1]


def show(name, only=99):
    try:
        code, found, last = tests(place)
    except subprocess.TimeoutExpired:
        print(f"{name}: TIMED OUT", flush=True)
        return
    print(f"## {name}: exit {code}, {last}", flush=True)
    for _, test, why in found[:only]:
        print("   ", test, "|", why[:110], flush=True)


text = (ROOT / RUN).read_text()
with tempfile.TemporaryDirectory() as folder:
    place = Path(folder)
    for name in ("src", "tests", "scripts", "data", "docs"):
        shutil.copytree(ROOT / name, place / name)
    shutil.copy(ROOT / "pyproject.toml", place)
    show("the new program")
    (place / RUN).write_text((ROOT / "review/before/compared_run.py").read_text())
    show("the program before")
    for name, old, new in CHANGES:
        if text.count(old) != 1:
            print(f"## {name}: NOT TRIED, the text occurs {text.count(old)} times", flush=True)
            continue
        (place / RUN).write_text(text.replace(old, new))
        show(name)
