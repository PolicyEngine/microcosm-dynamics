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
    ("eligibility: plain floor", "math.ceil((dimes + 1) / (1 + each / 100)) - 1", "math.floor(dimes / (1 + each / 100))"),
    ("eligibility: tolerance open", "10)) > _AMOUNT_TOLERANCE", "10)) >= _AMOUNT_TOLERANCE"),
    ("eligibility: first to last", "for each in reversed(_between(increases, year, _START - 1)):", "for each in _between(increases, year, _START - 1):"),
    ("average pay: a third", "Fraction(8, 25)", "Fraction(1, 3)"),
    ("average pay: bends unnamed", 'with _asking_the_rules("these bend points"):', "if True:"),
    ("raised: any amount", "if (10 * before).denominator != 1:", "if False:"),
    ("raised: any array", 'getattr(percents, "ndim", 1) != 1', "False"),
    ("below zero: zero too", "    if number < 0:", "    if number <= 0:"),
    ("award year: a month on", 'awards["award_month"] // 12', '(awards["award_month"] + 1) // 12'),
    ("award year: unknown differs", "other.fillna(False)", "other.fillna(True)"),
    ("awards keep their labels", "    awards = awards.reset_index(drop=True)\n", ""),
    ("claim: 120 refused", "award > birth + _AT_120", "award >= birth + _AT_120"),
    ("claim: conversion year refused", "award // 12 > person.di_conversion_year", "award // 12 >= person.di_conversion_year"),
    ("claim: 2024 refused", "elif at_62 > _START:", "elif at_62 >= _START:"),
    ("claim: no wait", "(first - _WAITING_MONTHS) // 12", "first // 12"),
    ("claim: 62 ignored", "min(began, at_62)", "began"),
    ("claim: month not moved", "min(claimed, _FILE_MONTH)", "claimed"),
    ("factor: 60 months at most", "birth_year=born if early else None", "birth_year=None"),
    ("amount: loose factor", "float(right)) <= _FACTOR_TOLERANCE", "float(right)) <= 1e-6"),
    ("increases not copied", "return {year: increases[year] for year in increases.keys()}", "return increases"),
    ("rules: refusal overheard", "if state.deferred_refusal is not None:", "if False:"),
    ("rules: without credits", "own_monthly_benefit(state.worker, law)[1]", "own_monthly_benefit(state.worker, law)[0]"),
    ("rules: missing cell", "        or value is pd.NA\n", ""),
    ("most below: a year more", "_between(increases, _START, year - 1)", "_between(increases, _START, year)"),
    ("most below: early and late", "    if early and late:\n        raise", "    if False:\n        raise"),
    ("most below: a dime less", "Fraction(dimes + 1, 10)", "Fraction(dimes, 10)"),
    ("counts: floats added", "float(sum(map(exact_number, weights), Fraction()))", "float(sum(weights))"),
    ("counts: over 62", "p.age >= 62", "p.age > 62"),
    ("counts: early for late", "if claim.late\n", "if claim.early\n"),
    ("kinds: equal sign", 'kind.isin(["none"])', '(kind == "none")'),
    ("law: any object", "if type(law) is not SSAParameters:", "if False:"),
    ("law: figures unread", "        statutory_rates(law)  # It reads all ages, credits and wages.", "        pass"),
    ("law: lacking year unnamed", "    except KeyError:\n", "    except ZeroDivisionError:\n"),
    ("tables: disagreement passes", "            if not same.all():", "            if False:"),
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
    print(run("the module as it was", before))
    with ThreadPoolExecutor(4) as pool:
        jobs = [pool.submit(run, name, planted(old, new), "-x") for name, old, new in FAULTS]
        for job in jobs:
            print(job.result(), flush=True)
