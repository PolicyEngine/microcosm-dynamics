"""One fault at a time in a copy; prints the first test that sees it."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

MODULE = "src/populace_dynamics/joined/opening_records.py"
TEST = "tests/joined/test_opening_records.py"
TOP = Path.cwd()
FAULTS = {
    "four months of waiting": ("_WAITING_MONTHS = 5", "_WAITING_MONTHS = 4"),
    "a claim at 62 before 1983 needs a month": ("    if at_62 < _FIRST_YEAR:  #", "    if at_62 < _FIRST_YEAR and not pd.isna(person.claim_age_months):  #"),
    "converted at 62 before 1983 needs an award": ("known = converted and at_62 < _FIRST_YEAR", "known = False"),
    "a reason hides a fault": ("reason = None if claim.fault else claim.reason", "reason = claim.reason"),
    "drawn plans pass": (' or person.claim_plan != "file"', ""),
    "first percent last": ("[percent(each) for each in percents]", "[percent(each) for each in percents][::-1]"),
}


def run(name, change):
    top = Path(tempfile.mkdtemp())
    for part in ("src", "tests"):
        shutil.copytree(TOP / part, top / part, symlinks=True)
    for one in ("pyproject.toml",):
        shutil.copy(TOP / one, top / one)
    path = top / MODULE
    text = path.read_text()
    if text.count(change[0]) != 1:
        return f"{name}: stands there {text.count(change[0])} times"
    path.write_text(text.replace(*change))
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", "--tb=no", "-rfE", TEST],
        cwd=top, env=os.environ | {"PYTHONPATH": str(top / "src")}, capture_output=True, text=True,
    )
    shutil.rmtree(top)
    seen = re.findall(r"^(?:FAILED|ERROR) \S+?::(.+?)(?: - .*)?$", done.stdout, re.M)
    last = (done.stdout.strip().splitlines() or [done.stderr[-200:]])[-1]
    return f"{name}: {', '.join(seen) or 'NOT SEEN ' + last}"


print("no fault:", run("as it is", ("_WAITING_MONTHS = 5", "_WAITING_MONTHS = 5")))
with ThreadPoolExecutor(4) as pool:
    for told in pool.map(run, FAULTS, FAULTS.values()):
        print(told, flush=True)
