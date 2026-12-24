"""Edits a copy of the program in one place and runs all the tests on it.

The first copy has only a comment more, and every test has to pass on it. On
each other copy a test has to fail.
"""
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path.cwd()
FAST = "not (hand_catches or later_start_changes or data_file or slow_run or row_order)"
P, C, B, F = "price.py", "checks.py", "book.py", "families.py"
EDITS = [
    ("a comment", P, "    if kept in paying:\n", "    # Nothing new.\n    if kept in paying:\n"),
    ("1 keeps a record", P, "    if kept in paying:\n", "    if kept:\n"),
    ("1 any record", P, "any(o in paying for o in earlier)", "bool(paying)"),
    ("1 no refusal", P, "any(o in paying for o in earlier)", "False"),
    ("2 stays open", P, " and options[0].role not in MARRIED:", ":"),
    ("2 closes early", P, "past.open_.get(person.id, before if uncovered else None)", "before if uncovered else None"),
    ("2 fresh cut", P, "reduction_months(person, widow, months, case.law)", "reduction_months(person, widow, months[-1:], case.law)"),
    ("3 under 18", P, "        if record_kind(person, now) is FamilyKind.DISABILITY:\n", "        if now - person.born < AGE_18 or record_kind(\n            person, now\n        ) is FamilyKind.DISABILITY:\n"),
    ("3 married", P, "AGE_18 and not person.has_married(now)", "AGE_18"),
    ("4 unknown", P, "False if worker.death > MAY_1978 else None", "None"),
    ("4 always", P, "False if worker.death > MAY_1978 else None", "False"),
    ("5 new guard", P, "            state = case.record(w, now)[0]\n", "            del guards[w]\n            continue\n"),
    ("6 child", P, "if small and not worker.pay.get(year):", "if False:"),
    ("7 credits", F, "delayed_credit_by_birth_year=CREDITS", "delayed_credit_by_birth_year=[(1900, 0.08)]"),
    ("8 parent", B, 'need(same.all(), "a parent', 'need(True, "a parent'),
    ("8 spouse", B, 'need(same.all(), "a spouse', 'need(True, "a spouse'),
    ("9 one record", P, "if entitled(case, person, o, now)", "if len(options) == 1 or entitled(case, person, o, now)"),
    ("9 a month gone", P, "        if place:\n            places[", "        if place and (person.id, now) != (64, 24418):\n            places["),
    ("10 amounts", C, "assert got == right,", "assert True,"),
    ("10 record", C, "assert not odd,", "assert True,"),
    ("10 reason", C, "assert (reason == gone).all(),", "assert True,"),
    ("11 one law", C, "pd.concat([today.paid, changed.paid])", "today.paid"),
    ("12 ceiling", P, "fits = dollars <= law.wage_base_for(y)", "fits = True"),
    ("13 words", "README.md", "402(e)(3)", "402(e)"),
]


def one(number):
    name, file, old, new = EDITS[number]
    copy = ROOT / "mine" / f"copy-{number}"
    for part in ("scripts", "tests"):
        shutil.copytree(ROOT / part, copy / part)
    file = copy / "scripts" / "joined_run_invented" / file
    text = file.read_text()
    if text.count(old) < 1:
        return f"{name}: the text to edit is not there"
    file.write_text(text.replace(old, new))
    own = copy / "tmp"
    own.mkdir()
    env = os.environ | {"PYTHONPATH": str(ROOT / "src"), "TMPDIR": str(own)}
    run = subprocess.run(
        [sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider"]
        + ["--tb=line", "-rf", "tests", "-k", FAST],
        capture_output=True,
        text=True,
        cwd=copy,
        env=env,
    )
    lines = run.stdout.splitlines()
    failed = [x.split("::")[-1][:120] for x in lines if x.startswith("FAILED")]
    return "\n    ".join([f"{name}: {lines[-1]}", *failed[:9]])


first, last = int(sys.argv[1]), int(sys.argv[2])
with ThreadPoolExecutor(4) as pool:
    for text in pool.map(one, range(first, min(last, len(EDITS)))):
        print(text, flush=True)
