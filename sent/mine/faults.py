"""One fault at a time in a copy, and the tests that fail: faults.py [texts | names of faults]"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import faults_all

TOP = Path.cwd()
P, C = "price.py", "cover.py"
COVER = (
    f"({faults_all.COVER} or window or each_marriage) and not history"
    " and not former_spouse_gets and not first_month and not whose_care"
    " and not cannot_be_priced"
)
IN_USE = "        (worker, case.people[worker].lives(now)) in used\n"
MARRIAGES = "    for link in person.marriages:\n"
YOUNG = "small_child_year(case.people, case.people[w])"
NEW = [
    ("earlier months aren't asked", C, "            if others and began_wrongly(", "            if False and began_wrongly("),
    ("on anybody's record", C, IN_USE, "        bool(used)\n"),
    ("a widow's benefit is a wife's", C, IN_USE, "        worker in {w for w, _ in used}\n"),
    ("also from full retirement age on", C, "range(begun, min(first, full))", "range(begun, first)"),
    ("also in the month of full retirement age", C, "range(begun, min(first, full))", "range(begun, min(first, full + 1))"),
    ("not in the last month before that age", C, "range(begun, min(first, full))", "range(begun, min(first, full - 1))"),
    ("only the year before the window", C, "range(begun, min(first, full))", "range(max(begun, first - 12), min(first, full))"),
    ("a record used before the window", C, "in places if now >= first else ():", "in places:"),
    ("the window's own month comes first", C, "                when = first\n", "                when = when or first\n"),
    ("the month in which it began", C, "                when = first\n", "                when = person.first_date\n"),
    ("reason 3 by the first parent", C, "        for parent in child.parents\n", "        for parent in child.parents[:1]\n"),
    ("reason 4 by the first marriage", C, MARRIAGES + "        then, worker", MARRIAGES.replace("marriages:", "marriages[:1]:") + "        then, worker"),
    ("reason 5 by the first marriage", C, MARRIAGES + "        worker = case", MARRIAGES.replace("marriages:", "marriages[:1]:") + "        worker = case"),
    ("reason 1 for living workers", C, "        if " + YOUNG + ":", "        if case.people[w].death is None and " + YOUNG + ":"),
    ("price stops for living workers", P, "        year = " + YOUNG + "\n", "        year = case.people[w].death is None and " + YOUNG + "\n"),
    ("control: a comment", C, "    used = records_used(case, first, last)\n", "    # By person.\n    used = records_used(case, first, last)\n"),
]
CHANGED = {
    "2: as much as the own one": ("if amount > own}", "if amount >= own}"),
    "2: smallest amount": ("    offers = amounts_while_disabled(case, person, now)\n", "    offers = [*amounts_while_disabled(case, person, now)][:1]\n"),
    "2: the whole of a living worker's": ("yield worker.id, state.pia / 2", "yield worker.id, state.pia"),
    "2: nothing of a living worker's": ("yield worker.id, state.pia / 2", "pass"),
    "2: no 75 percent": ("        if child:\n            yield worker.id, state.pia * 3 / 4\n", ""),
    "2: 75 percent with credits": ("yield worker.id, state.pia * 3 / 4", "yield worker.id, (credited or state.pia) * 3 / 4"),
    "2: widows without credits": ("yield worker.id, (credited or state.pia) * share", "yield worker.id, state.pia * share"),
    "3: the own child": ("        if link.spouse not in child.parents\n        and still_tied", "        if still_tied"),
    "3: worker not paid": ("        and record_pays(case, case.people[link.spouse], now) is not None\n    }", "    }"),
}
ALL = [(*n[:2], COVER, *n[2:]) for n in NEW]
later = []
for name, file, _, old, new in faults_all.FAULTS:
    if file == C and not name.startswith("control"):
        old, new = CHANGED.get(name, (old, new))
        (ALL if name in CHANGED else later).append((name, file, COVER, old, new))
ALL += later


def one(fault):
    name, file, tests, old, new = fault
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder)
        for part in ("scripts", "tests"):
            shutil.copytree(TOP / part, copy / part)
        path = copy / "scripts/joined_run_invented" / file
        text = path.read_text()
        assert text.count(old) == 1, name
        path.write_text(text.replace(old, new))
        found = subprocess.run(
            [sys.executable, "-m", "pytest", "tests/test_joined_run_invented.py", "-q", "--maxfail=2", "--tb=no", "-rfE", "-p", "no:cacheprovider", "-k", tests],
            cwd=copy, capture_output=True, text=True, env=os.environ | {"TMPDIR": folder},
        ).stdout
    failed = re.findall(r"^(?:FAILED|ERROR) \S*::(\S+)", found, re.M)
    return name, found.strip().splitlines()[-1].strip("= !"), failed


if __name__ == "__main__":
    for name, file, _, old, new in ALL:
        text = (TOP / "scripts/joined_run_invented" / file).read_text()
        if text.count(old) != 1 or old == new:
            print("TEXT", name, text.count(old))
            sys.exit(1)
    assert len({f[0] for f in ALL}) == len(ALL)
    print(len(ALL), "faults", flush=True)
    if sys.argv[1:] == ["texts"]:
        sys.exit()
    wanted = [f for f in ALL if not sys.argv[1:] or f[0] in sys.argv[1:]]
    if sys.argv[1:2] == ["after"]:
        wanted = ALL[int(sys.argv[2]):]
    with ThreadPoolExecutor(4) as pool:
        for name, last, failed in pool.map(one, wanted):
            ok = bool(failed) != name.startswith("control") and "TEXT" not in last
            some = sorted({f.removeprefix("test_") for f in failed})
            print("ok" if ok else "MISSED", "|", name, "|", last.split(" in ")[0], "|", ", ".join(some[:2]), flush=True)
