"""One fault at a time into the new module; which tests see it?"""

import os
import re
import subprocess
import sys
from pathlib import Path

MODULE = Path("src/populace_dynamics/harness/career_change_score.py")
TESTS = "tests/harness/test_career_change_score.py"
OWN = "mine/test_own.py"
BEFORE = "mine/test_before.py"  # as the builder left them
WHOLE = MODULE.read_text()
FEW = """    if people < min_people or too_few_pairs:
        return _Measured(math.nan, people, "too_few_people")
"""
FLAT = """    if len(rows) and measure == "persistence":
        if rows["x"].nunique() == 1 or rows["y"].nunique() == 1:
            return _Measured(math.nan, people, "no_spread")
"""
ABSENT = """    if absent:
        raise CareersNotComparable("index_year_missing", years=absent)
"""
NEEDED = "    _checked_index({year: index[year] for year in needed})\n"
FIVE = {
    "three people, not three pairs, for ranks": [
        (
            "len(rows) < _FEWEST_RANKED_PAIRS",
            "people < _FEWEST_RANKED_PAIRS",
        )
    ],
    "a year of unknown pay counts as not covered": [
        ('set(rows["year"])', 'set(rows["year"][rows["pay"].notna()])')
    ],
    "no_spread is looked at before too_few_people": [(FEW, FLAT + FEW)],
    "the index is checked in the needed years only": [
        (
            "index = _checked_index(wage_index)",
            "index = dict(wage_index.items())",
        ),
        (ABSENT, ABSENT + NEEDED),
    ],
    "only rows that repeat in full are refused": [
        ('.duplicated(["person", "year"])', ".duplicated()")
    ],
}
MORE = {
    "min_people itself is too few": [
        ("people < min_people", "people <= min_people")
    ],
    "logs rounded to 8 decimals": [
        ("_LOG_DECIMALS = 12", "_LOG_DECIMALS = 8")
    ],
    "an unknown end after no pay counts as started": [
        (
            "            np.isnan(end_pay),\n",
            "            np.isnan(end_pay) & (start_pay > 0),\n",
        )
    ],
    "an end row of weight 0 counts as no row": [
        (
            "    start_pay = rows",
            '    end_row[rows["weight"].to_numpy()[end_row] == 0] = -1\n'
            "    start_pay = rows",
        )
    ],
    "start pay's index is its first year's": [
        ("index[y] for y in years[both]", "min(index.values()) for y in years[both]")
    ],
    "covered years are looked for in both sets together": [
        (
            '        covered = set(rows["year"])',
            '        covered = {y for r in sides.values() for y in r["year"]}',
        )
    ],
    "a sex that changes is let through": [
        ('["sex"].nunique() > 1', '["sex"].nunique() > 2')
    ],
    "a year outside the start years keeps its band": [
        ("    band[~is_start] = -1\n", "")
    ],
}


def bare(pay, years):
    """The log of real pay without its rounding."""
    return (
        f"np.log(np.where(both, {pay}, np.nan)"
        f" / np.array([index.get(y, 1.0) for y in {years}]))"
    )


LAST = {
    "a band of one age is refused": [("b[0] > b[1]", "b[0] >= b[1]")],
    "end pay's log isn't rounded": [
        ("log_real_pay(end_pay, end_year)", bare("end_pay", "end_year"))
    ],
    "start pay's log isn't rounded": [
        ("log_real_pay(start_pay, year)", bare("start_pay", "year"))
    ],
    "unknown pay written as pd.NA is refused": [
        ("(dtype=np.float64, na_value=np.nan)", "(dtype=np.float64)")
    ],
}


def python(*words):
    done = subprocess.run(
        [sys.executable, *words],
        capture_output=True,
        text=True,
        env={**os.environ, "DRAWS": "60"},
    )
    return done.stdout + done.stderr


def failed(where):
    text = python("-m", "pytest", "-q", "--tb=no", "-rf", where)
    names = re.findall(r"^FAILED \S+::(\w+)", text, re.M)
    return sorted(set(names)), text.strip().splitlines()[-1]


print("as sent:", failed(BEFORE), failed(TESTS), failed(OWN))
seen = {}
try:
    for group, faults in (("five", FIVE), ("more", MORE), ("last", LAST)):
        for name, changes in faults.items():
            text = WHOLE
            for old, new in changes:
                assert text.count(old) == 1, (name, old, text.count(old))
                text = text.replace(old, new)
            MODULE.write_text(text)
            before, _ = failed(BEFORE)
            now, last = failed(TESTS)
            own, _ = failed(OWN)
            seen.setdefault(group, []).append((bool(before), bool(now)))
            print(f"[{group}] {name}: before {len(before)}, now {len(now)}")
            print("   ", last, "|", ", ".join(now[:3]) or "MISSED")
            print("    checker's own:", len(own), "fail")
finally:
    MODULE.write_text(WHOLE)
for group, found in seen.items():
    print(
        f"{group}: of {len(found)}, caught before",
        sum(a for a, _ in found),
        "and now",
        sum(b for _, b in found),
    )
print("after taking all out:", failed(TESTS)[1], "|", failed(OWN)[1])
