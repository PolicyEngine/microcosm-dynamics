"""Plants one fault at a time in a copy and says which tests fail."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TOP = Path.cwd()
P, C = "price.py", "cover.py"
NEW = (
    "credits or january or named or disabled or stepchild or spouse"
    " or claim_in_that_month or each_law or reason or small_child or own_one"
    " or run_stops or year_without_pay or covered"
)
FAULTS = [
    ("control", C, "    then, worker", None),
    ("A all credits only from the month after 70", P, "now - worker.born >= AGE_70", "now - worker.born > AGE_70"),
    ("B credits of the claim's year never count", P, "january = now - now % 12", "january = worker.retire - worker.retire % 12"),
    ("C price stops only for living workers", P, "        year = small_child_year(case.people, case.people[w])\n        need(", "        year = case.people[w].death is None and small_child_year(case.people, case.people[w])\n        need("),
    ("D own amount without increases", C, "    return case.record(person.id, now)[0].pia\n", "    return Fraction(str(case.bases[person.id].pia))\n"),
    ("E 120 months counted up to now", C, "            or link.end - link.start >= TEN_YEARS\n", "            or now - link.start >= TEN_YEARS\n"),
    ("F a disabled worker counts as dead", C, "if kind is not FamilyKind.SURVIVOR:", "if kind is FamilyKind.RETIREMENT:"),
    ("G stepchild by the first parent only", C, "for parent in child.parents\n", "for parent in child.parents[:1]\n"),
    ("H reason 4 for the first marriage only", C, "    for link in person.marriages:\n        then, worker", "    for link in person.marriages[:1]:\n        then, worker"),
    ("I reason 5 for the first marriage only", C, "    for link in person.marriages:\n        worker = case", "    for link in person.marriages[:1]:\n        worker = case"),
    ("J the claim's own year counts too", C, "    basis = first_amount(claimant, case.law)\n", "    basis = first_amount(replace(claimant, retire=now + 12), case.law)\n"),
    ("K reason 4 before a conversion", C, "                and person.retired(now)\n", "                and person.begun(now)\n"),
    ("L reason 1 only for living workers", C, "        if small_child_year(case.people, case.people[w]):", "        if case.people[w].death is None and small_child_year(case.people, case.people[w]):"),
]


#: A look at reasons 2, 4 and 5 from the first record on. It isn't a fault.
EARLIER = (
    "earlier months too",
    C,
    """    for person in case.people.values():
        months = [n for n in range(first, last + 1) if person.lives(n)]
        for reason, rule in RULES.items():
            when = next((n for n in months if rule(case, person, n)), None)
            if when is not None:
                yield reason, when, person.id
""",
    """    dates = (p.first_date for p in case.people.values())
    since = min([first, *(d for d in dates if d is not None)])
    on = {}
    for now, places, _ in follow(case, last):
        for worker, p in places if now >= first else ():
            if worker != p:
                on.setdefault(p, now)
    for person in case.people.values():
        months = [n for n in range(first, last + 1) if person.lives(n)]
        for reason, rule in RULES.items():
            when = next((n for n in months if rule(case, person, n)), None)
            # What began earlier matters while a benefit from it goes on.
            if reason != 3 and person.id in on:
                before = range(max(since, person.born), first)
                if any(rule(case, person, n) for n in before):
                    when = min(on[person.id], when or last)
            if when is not None:
                yield reason, when, person.id
""",
)


def one(job):
    (name, file, old, new), tests = job
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder)
        for part in ("scripts", "tests"):
            shutil.copytree(TOP / part, copy / part)
        path = copy / "scripts/joined_run_invented" / file
        text = path.read_text()
        if name == EARLIER[0]:
            text = text.replace("    first_amount,\n", "    first_amount,\n    follow,\n", 1)
        if new is None:
            text = "# Nothing changes.\n" + text
        elif text.count(old) != 1:
            return job, f"TEXT FOUND {text.count(old)} TIMES", []
        else:
            text = text.replace(old, new)
        path.write_text(text)
        more = ["-k", tests] if tests else []
        found = subprocess.run(
            [sys.executable, "-m", "pytest", "tests/test_joined_run_invented.py", "-q", "--tb=no", "-rfE", "-p", "no:cacheprovider", *more],
            cwd=copy, capture_output=True, text=True, env=os.environ | {"TMPDIR": folder},
        ).stdout
    failed = re.findall(r"^(?:FAILED|ERROR) \S*::(\S+)", found, re.M)
    return job, found.strip().splitlines()[-1].strip("= "), failed


def go(jobs, pool):
    left = []
    for job, last, failed in pool.map(one, jobs):
        some = sorted({f.split("[")[0].removeprefix("test_") for f in failed})
        print("caught" if failed else "NONE FAILS", "|", job[0][0], "|", last, "|", ", ".join(some[:4]), flush=True)
        if not failed:
            left.append((job[0], None))
    return left


if __name__ == "__main__":
    for name, file, old, new in [*FAULTS, EARLIER]:
        text = (TOP / "scripts/joined_run_invented" / file).read_text()
        if new is not None and text.count(old) != 1:
            print("TEXT", name, text.count(old))
    if sys.argv[1:] == ["texts"]:
        sys.exit()
    with ThreadPoolExecutor(4) as pool:
        if sys.argv[1:] == ["earlier"]:
            go([(EARLIER, "")], pool)
            sys.exit()
        left = go([(f, NEW) for f in [*FAULTS, EARLIER]], pool)
        print("--- those that no test caught, on the whole file")
        go(left, pool)
