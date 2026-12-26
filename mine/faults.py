"""Plant one fault at a time in a copy, and name the tests that see it."""

import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

C = "src/populace_dynamics/joined/run_calendar.py"
Y = "src/populace_dynamics/joined/yearly_table.py"
TESTS = [
    "tests/joined/test_run_calendar.py",
    "tests/joined/test_yearly_table.py",
]
F = [
    ("conversion: a year of the past comes up", Y, "first = was.isna().to_numpy() & _known(since == year)", "first = was.isna().to_numpy() & since.notna().to_numpy()"),
    ("conversion: the entitlement of this year", Y, 'entitled = before.loc[before["di_entitled"], "person_id"]', 'entitled = after.loc[after["di_entitled"], "person_id"]'),
    ("a named divorce takes any marriage", Y, "    left = marriages - named\n", "    left = +marriages\n"),
    ("the deaths of others", Y, '"widowed" if last in dead else "married"', '"widowed" if last in dead or last == _UNNAMED else "married"'),
    ("last year's spouses of the dead aren't asked", Y, "for who in dead | parted.keys() if who in spouses", "for who in parted.keys() if who in spouses"),
    ("last year's spouses of the divorced aren't asked", Y, "for who in dead | parted.keys() if who in spouses", "for who in dead if who in spouses"),
    ("a wedding told by the other alone", Y, "wed.get(who, Counter()) | wed_too.get(who, Counter())", "wed.get(who, Counter())"),
    ("a divorce told by the other alone", Y, "by_others = parted_too.get(who, Counter()).copy()", "by_others = Counter()"),
    ("the year of an arrival's widowhood", Y, "        has_events | late_died,\n", "        late_died & False,\n"),
    ("whoever is born was married before", Y, "came = who in arrived and who not in spouses", "came = who not in spouses"),
]


def one(number):
    name, path, was, new = F[number]
    text = open(path).read()
    if was and text.count(was) != 1:
        return f"{name}: NOT PLANTED ({text.count(was)})"
    top = f"planted/{number}"
    for folder in ("src", "tests", "data"):
        if os.path.isdir(folder):
            shutil.copytree(folder, f"{top}/{folder}")
    if was:
        open(f"{top}/{path}", "w").write(text.replace(was, new))
    env = {**os.environ, "PYTHONPATH": os.path.abspath(f"{top}/src")}
    some = "conver or wed or divorce or partner or arriv or relative or care"
    some = f"({some} or label or one_year) and not as_many"
    # First the tests of these rules, and all others if none of them fails.
    for more in (["-k", some], ["-x"]):
        done = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
            + ["--tb=no", "-rfE", *more, *TESTS],
            cwd=top,
            env=env,
            capture_output=True,
            text=True,
        )
        found = [n for n in done.stdout.splitlines() if " tests/" in n]
        if found:
            break
    shutil.rmtree(top)
    names = [line.split("::")[1].split("[")[0].split(" ")[0] for line in found]
    names = list(dict.fromkeys(names))
    last = done.stdout.strip().splitlines()[-1]
    if not names:
        return f"{name}: SURVIVED ({last})" if was else f"{name}: {last}"
    return f"{name}: {len(found)}, {', '.join(names[:2])}"


with ThreadPoolExecutor(4) as pool:
    for line in pool.map(one, range(len(F))):
        print(line, flush=True)
