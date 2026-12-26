"""Put one fault after the other into a copy, and name the test that sees it."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

M = "src/populace_dynamics/joined/opening_records.py"
T = "tests/joined/test_opening_records.py"
TOP = Path.cwd()
FAULTS = [
    ('kinds: conversion ahead', 'ahead = (converted > _START)', 'ahead = (converted > _START + 1)'),
    ('kinds: disability forgiven', 'only_retired = (retired > 0) & (disabled == 0)', 'only_retired = retired > 0'),
    ('refusal: last code first', 'code = next(code for code, n in counts.items() if n)', 'code = [code for code, n in counts.items() if n][-1]'),
    ('amount: own dollars off', 'person.full_benefit * factor - own) <= _AMOUNT_TOLERANCE', 'person.full_benefit * factor - own) <= 1'),
    ('claim: month of 62 refused', 'if claimed < first_full_month(born, _AT_62):', 'if claimed <= first_full_month(born, _AT_62):'),
    ('claim: 62 for a day', 'if claimed < first_full_month(born, _AT_62):', 'if claimed < first_full_month(born, _AT_62) - 1:'),
    ('reason: July 1980', 'self.first_month < _FIRST_AWARD', 'self.first_month <= _FIRST_AWARD'),
    ('reason: 1983', 'self.eligibility_year < _FIRST_YEAR', 'self.eligibility_year <= _FIRST_YEAR'),
    ('claim: at 62 before 1983', '    if at_62 < _FIRST_YEAR:  #', '    if at_62 <= _FIRST_YEAR:  #'),
    ('claim: before the birth', 'if award < birth:', 'if award <= birth - 12:'),
    ('award: moved too soon', 'moved=award > _FILE_MONTH', 'moved=award >= _FILE_MONTH'),
    ('claim: moved too soon', 'moved=claimed > _FILE_MONTH', 'moved=claimed >= _FILE_MONTH'),
    ('record: bends of the next year', 'eligibility_bend_points(year, law)', 'eligibility_bend_points(year + 1, law)'),
    ('record: converted without pay', 'if claim.kind == "disability" or not pd.isna(person.di_conversion_year):\n        year', 'if claim.kind == "disability":\n        year'),
    ('file amounts: disability lost', 'person.monthly_retirement\n                    + person.monthly_disability,', 'person.monthly_retirement,'),
    ('people: as they come', 'people.sort_values("person_id", ignore_index=True)', 'people'),
    ('factor: credit by 11', 'exact_number(yearly, "yearly credit") / 12', 'exact_number(yearly, "yearly credit") / 11'),
    ('factor: next cohort', 'born, yearly = eligibility_year - 62, 0', 'born, yearly = eligibility_year - 61, 0'),
    ('average pay: no dime up', 'ceil_dime(_not_below_zero(amount, "an amount")), 0', '_not_below_zero(amount, "an amount"), 0'),
    ('average pay: second width', 'second - first)', 'second)'),
    ('average pay: 16 percent', 'Fraction(3, 20)', 'Fraction(4, 25)'),
    ('average pay: rounded down', 'pay + math.ceil(left / share)', 'pay + math.floor(left / share)'),
    ('eligible: 2024 refused', '    if year > _START:\n', '    if year >= _START:\n'),
    ('most below: 2024 refused', '    if year < _START:\n', '    if year <= _START:\n'),
    ('most below: any factor', '_factor(early, late, first, law)) > _FACTOR_TOLERANCE', '_factor(early, late, first, law)) > 1'),
    ("rules: a year's increase more", '_between(increases, first, year - 1)', '_between(increases, first, year)'),
    ('rules: 60 months at most', 'first - 62 if early or late else None', 'None'),
    ('same: both missing differ', '(one == other).fillna(False) | (one.isna() & other.isna())', '(one == other).fillna(False)'),
    ('cut: unknown passes', '_refuse({"EARNINGS_TEST_UNKNOWN": first_table[_CUT].isna()})', 'pass'),
    ('cut: not asked', '"cut_by_earnings_test" if person.cut_by_earnings_test else None', 'None'),
    ('people: strangers pass', '                *~roster["person_id"].isin(ids),\n', ''),
    ('counts: one too many', '[len(weights) for weights', '[len(weights) + 1 for weights'),
    ("award year: first people's", 'known.loc[awards["person_id"]]', 'known.iloc[: len(awards)]'),
]


def run(name, change, *more):
    top = Path(tempfile.mkdtemp())
    for entry in TOP.iterdir():
        if entry.name in ("src", "tests"):
            shutil.copytree(entry, top / entry.name)
        elif entry.name not in ("old", "mine"):
            (top / entry.name).symlink_to(entry)
    problem = change(top / M)
    if problem:
        return f"{name}: {problem}"
    env = os.environ | {"PYTHONPATH": str(top / "src")}
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no", "-rfE", *more, T],
        cwd=top, env=env, capture_output=True, text=True,
    )
    shutil.rmtree(top)
    seen = re.findall(r"^(?:FAILED|ERROR) \S+?(?:::(\S+))?(?: |$)", done.stdout, re.M)
    last = done.stdout.strip().splitlines()[-1:] or [done.stderr[-200:]]
    return f"{name}: {', '.join(seen) or 'NOT SEEN'}" + ("" if more else f" | {last[0]}")


def planted(old, new):
    def change(path):
        text = path.read_text()
        if text.count(old) != 1:
            return f"stands there {text.count(old)} times"
        path.write_text(text.replace(old, new))
    return change


def before(path):
    old = TOP / "old" / M
    if not old.is_file():
        return "no older file"
    shutil.copyfile(old, path)


if __name__ == "__main__":
    with ThreadPoolExecutor(4) as pool:
        jobs = [pool.submit(run, name, planted(old, new), "-x") for name, old, new in FAULTS]
        for job in jobs:
            print(job.result(), flush=True)
