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
    "converted at 62 before 1983 needs an award": ("known = converted and at_62 < _FIRST_YEAR", "known = False"),
    "converted at 62 in 1983 needs none": ("known = converted and at_62 < _FIRST_YEAR", "known = converted and at_62 <= _FIRST_YEAR"),
    "disabled at 62 before 1983 needs none": ("known = converted and at_62 < _FIRST_YEAR", "known = at_62 < _FIRST_YEAR"),
    "award year is the year of payment": ('other = known != awards["award_month"] // 12', 'other = known != (awards["award_month"] + 1) // 12'),
    "later increases begin a year late": ("for each in _between(increases, _START, year - 1):", "for each in _between(increases, _START + 1, year - 1):"),
    "a disability pays dimes": ("return whole_dollars(state.pia)", "return state.pia"),
    "birth years not compared": ('    "year": "int64",\n    "birth_year": "int64",\n', '    "year": "int64",\n'),
    "converted counted as disabled of 62": ('if claim.kind == "disability" and p.age >= 62', 'if (claim.kind == "disability" or not pd.isna(p.di_conversion_year)) and p.age >= 62'),
    "award not moved": ("first = min(award, _FILE_MONTH)", "first = award"),
    "claim not moved": ("min(claimed, _FILE_MONTH)", "claimed"),
    "four months of waiting": ("_WAITING_MONTHS = 5", "_WAITING_MONTHS = 4"),
    "six months of waiting": ("_WAITING_MONTHS = 5", "_WAITING_MONTHS = 6"),
    "year of 62 forgotten": ("kind, min(began, at_62), first,", "kind, began, first,"),
    "earnings test asked first": ('    if person.worker_type in ("two_worker_amounts"', '    if person.cut_by_earnings_test:\n        return "cut_by_earnings_test"\n    if person.worker_type in ("two_worker_amounts"'),
    "no column means a cut": ("first_table.assign(**{_CUT: False})", "first_table.assign(**{_CUT: True})"),
    "120 from the year of birth": ("award > birth + _AT_120", "award > 12 * born.year + _AT_120"),
    "weights not compared": ('    "weight": "float64",\n    "di_conversion_year": "Int64",\n}\n#: What the payment', '    "di_conversion_year": "Int64",\n}\n#: What the payment'),
    "largest pay below a dime": ("return pay + math.ceil(left / share)", "return pay + math.floor(left / share) + 1"),
    "a law not looked at in most_below": ("    _check_law(law)\n    increases = _as_they_stand(increases)\n    lacking", "    increases = _as_they_stand(increases)\n    lacking"),
    "full benefit of zero missing": ("if pd.isna(person.full_benefit):", "if not person.full_benefit:"),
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
