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
    ("control", Y, "", ""),
    ("conversion: no such word", Y, '            "conversion",\n        ),\n        "source"', '        ),\n        "source"'),
    ("conversion: of anybody", Y, "~who.isin(entitled)\n", "(who != who)\n"),
    ("conversion: without a year in the row", Y, "(who.isin(after[\"person_id\"]) & ~who.isin(done))", "(who != who)"),
    ("conversion: a row asked of the dead", Y, "(who.isin(after[\"person_id\"]) & ~who.isin(done))", "~who.isin(done)"),
    ("conversion: twice", Y, "                | who.duplicated()\n", ""),
    ("conversion: unknown has two codes", Y, "    who = who[who.isin(everybody)]\n", ""),
    ("conversion: a row without entitlement", Y, '& ~old["di_entitled"].to_numpy(dtype=bool)', "& False"),
    ("conversion: the year can go", Y, '"CONVERSION_CHANGED": _differ(was, since) & ~first', '"CONVERSION_CHANGED": _differ(was, since) & ~first & since.notna().to_numpy()'),
    ("conversion: the year can change", Y, '"CONVERSION_CHANGED": _differ(was, since) & ~first', '"CONVERSION_CHANGED": since.isna().to_numpy() & was.notna().to_numpy()'),
    ("conversion: a late year for the first time", Y, "first = was.isna().to_numpy() & _known(since == year)", "first = was.isna().to_numpy()"),
    ("conversion: columns in one roster alone", Y, "for roster in (before, after) for name in disability", "for roster in (before,) for name in disability"),
    ("one wedding for any number of divorces", Y, "unnamed = marriages[_UNNAMED] - (named - marriages).total()", "unnamed = marriages[_UNNAMED]"),
    ("unnamed divorces are free", Y, "divorces[_UNNAMED] + lost <= left.total()", "lost <= left.total()"),
    ("two unnamed weddings count once", Y, "        own[one][other] += 1\n", "        own[one][other] = 1\n"),
    ("both tell of a wedding: two weddings", Y, "wed.get(who, Counter()) | wed_too", "wed.get(who, Counter()) + wed_too"),
    ("both tell of a divorce: two divorces", Y, "divorces = told | by_others", "divorces = told + by_others"),
    ("one names the other, who names nobody", Y, "max(0, told[_UNNAMED] - more)", "told[_UNNAMED]"),
    ("the spouse's divorce isn't one's own", Y, "if spouse in parted and parted[spouse][_UNNAMED]:", "if False:"),
    ("a divorced spouse's death makes a widow", Y, 'if last in free:', 'if last in free or last in dead:'),
    ("any earlier marriage can be the last", Y, "for last in weddings or first:", "for last in every:"),
    ("a partner's death can't be the known one's", Y, "_fits(every, divorces, lost, dead | gone)", "_fits(every, divorces, lost, gone)"),
    ("any number of partners' deaths", Y, "return lost <= alone and divorces[_UNNAMED] + lost <= left.total()", "return divorces[_UNNAMED] <= left.total()"),
    ("a partner's death needs no unnamed marriage", Y, "return lost <= alone and ", "return "),
    ("whoever left has a row", Y, "if who == _UNNAMED or who in rowless", "if who == _UNNAMED"),
    ("whoever arrives isn't asked", Y, "if who not in spouses and who not in arrived | born:", "if who not in spouses:"),
    ("whoever arrives was never married", Y, "if came and (divorces.total() or found[who] is None):", "if False:"),
    ("whoever arrives was always married", Y, "if came and (divorces.total() or found[who] is None):", "if came:"),
    ("a divorce after the arrival before a wedding", Y, "if came and (divorces.total() or found[who] is None):", "if came and found[who] is None:"),
    ("a former spouse as the late one", Y, "return _Marriages(dict(ends), free - dead, free & dead)", "return _Marriages(dict(ends), free - dead, dead & every.keys())"),
    ("no late spouse after a new wedding", Y, "return _Marriages(dict(ends), free - dead, free & dead)", "return _Marriages(dict(ends), free - dead, set())"),
    ("a used-up wedding supports a marriage", Y, "return _Marriages(dict(ends), free - dead, free & dead)", "return _Marriages(dict(ends), set(every) - dead, free & dead)"),
    ("widowed after the arrival without a death", Y, "        & (stayed | has_events)\n", "        & stayed\n"),
    ("no widow after the arrival", Y, '"DEATH_WITHOUT_A_WIDOW": no_widow', '"DEATH_WITHOUT_A_WIDOW": no_widow & stayed'),
    ("another end is as good as none", Y, "no_widow = can_be_widowed & ~is_widowed & ~can_be_that", "no_widow = can_be_widowed & ~is_widowed"),
    ("the late spouse of others", Y, "                late_of_another,\n", "                False,\n"),
    ("the late spouse whom nobody knew", Y, '        | before["spouse_person_id"].notna().to_numpy(),\n', '        | (before["person_id"] > 0).to_numpy(),\n'),
    ("the late spouse after an arrival", Y, "                stayed | has_events,\n", "                stayed,\n"),
    ("the ENDING code isn't there", Y, "            one is None for one in marriages.values()\n", "            False for one in marriages.values()\n"),
    ("a relative on the own record", Y, 'faults["LINK_TO_SELF (worker_id)"] = same & ~own', 'faults["LINK_TO_SELF (worker_id)"] = same & False'),
    ("an own benefit of somebody else", Y, 'faults["OWN_BENEFIT_OF_ANOTHER"] = known & ~same & own', 'faults["OWN_BENEFIT_OF_ANOTHER"] = known & False'),
    ("an own benefit without a worker", Y, 'faults["OWN_BENEFIT_OF_ANOTHER"] = known & ~same & own', 'faults["OWN_BENEFIT_OF_ANOTHER"] = ~same & own'),
    ("the file's worker is a relative", Y, '_OWN_ROLES = ("retired_worker", "disabled_worker", "worker")', '_OWN_ROLES = ("retired_worker", "disabled_worker")'),
    ("payments without roles", Y, '_BY_ROLE = ("file_amounts", "amounts", "payments")', '_BY_ROLE = ("file_amounts", "amounts")'),
    ("the child in the own care", Y, '_WITH_CARE = ("file_amounts", "places")', '_WITH_CARE = ("file_amounts",)'),
    ("a label that isn't text", C, "if isinstance(what, str) and not any(sign.isdigit() for sign in what):", "if not isinstance(what, str) or not any(sign.isdigit() for sign in what):"),
    ("a label with digits", C, "if isinstance(what, str) and not any(sign.isdigit() for sign in what):", "if isinstance(what, str):"),
    ("no label in exact_number", C, 'f"{_label(what)} must be a finite number', 'f"{what} must be a finite number'),
    ("an empty step has no year", Y, '        year = int(events["year"].iloc[0])\n', "        return 0\n"),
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
