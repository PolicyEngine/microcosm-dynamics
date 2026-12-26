"""Plant one fault at a time in a copy, and name the test that sees it."""

import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

C = "src/populace_dynamics/joined/run_calendar.py"
Y = "src/populace_dynamics/joined/yearly_table.py"
TESTS = ["tests/joined/test_run_calendar.py", "tests/joined/test_yearly_table.py"]
NO = "np.zeros(len(people), dtype=bool)"
F = [
    ("control", C, "", ""),
    ("bounds cut to whole years", C, "_checked_year(first), _checked_year(last)", "_checked_year(int(first)), _checked_year(int(last))"),
    ("only the last bound cut", C, "_checked_year(first), _checked_year(last)", "_checked_year(first), _checked_year(int(last))"),
    ("a percent out of range in the message", C, 'f"an increase is outside', 'f"{float(number)} is outside'),
    ("a percent not in tenths in the message", C, '"an increase is not a whole', 'f"{float(number)} is not a whole'),
    ("the bounds in the message", C, '"the last year is before the first"', 'f"{last} is before {first}"'),
    ("an arrival's late spouse", Y, "bereaved | _known(late.isin(dead)),", "bereaved,"),
    ("a newcomer keeps a year", Y, "stayed & ~kept_year", "~kept_year"),
    ("a newcomer keeps a late spouse", Y, "stayed & ~kept_late", "~kept_late"),
    ("a year that goes missing", Y, 'kept_year = ~_differ(old["widowhood_year"], since)', 'kept_year = ~_known(old["widowhood_year"] != since)'),
    ("the late spouse of a wedding", Y, "        late_wed\n        | (is_alone", "        (late_wed & False)\n        | (is_alone"),
    ("any late spouse if one died", Y, "(late_last & ~remarried & ~is_alone)", "(late.notna().to_numpy() & ~remarried & ~is_alone)"),
    ("divorced from this year's alone", Y, "married = _couples(weddings) | _couples(\n        before", "married = _couples(weddings) | _couples(\n        before[:0]"),
    ("divorced from last year's alone", Y, "married = _couples(weddings) | _couples(", "married = _couples("),
    ("an unknown first person", Y, '"UNKNOWN_PERSON": unknown.to_numpy(dtype=bool)\n            | (', '"UNKNOWN_PERSON": (unknown.to_numpy(dtype=bool) & False)\n            | ('),
    ("a partner's death is free", Y, '~kind.isin(\n        ["death", "departure"]\n    )', '~kind.isin(\n        ["death", "departure", "partner_death"]\n    )'),
    ("no own number in the events", Y, '    "events": ("person_id", ("other_person_id",)),\n', ""),
    ("one parent is enough", Y, '    "facts": ("person_id", tuple(ROSTER["parents"])),\n', '    "facts": ("person_id", ("parent_person_id",)),\n'),
    ("missing pay is refused", Y, 'faults["EARNINGS_MISSING"] = pay == np.inf', 'faults["EARNINGS_MISSING"] = pay.isna() | (pay == np.inf)'),
    ("no dollars at 0", Y, "good = _known((cells >= 0)", "good = _known((cells > 0)"),
    ("one of two reasons is enough", Y, "            wrong |= table", "            wrong &= table"),
    ("never from 71", Y, 'roster["birth_year"] + 70', 'roster["birth_year"] + 71'),
    ("never from 69", Y, 'roster["birth_year"] + 70', 'roster["birth_year"] + 69'),
    ("the first of any month", Y, '(roster["birth_month"] == 1) & (roster["birth_day"] == 1)', '(roster["birth_day"] == 1)'),
    ("a flag needs no year", Y, "(converted & ~this_year)", "(converted & _known(since != roster['year']))"),
    ("a year of the flag for good", Y, "(this_year & ~converted & ~opening)", "(since.notna().to_numpy() & ~converted & ~opening)"),
    ("both must be wrong for a birth", Y, "is_birth = _known(entry.isin([ENTRY_KIND_BIRTH])) & (", "is_birth = _known(entry.isin([ENTRY_KIND_BIRTH])) | ("),
    ("those of last year asked for their entry", Y, "return (wrong & ~who.isin(before[\"person_id\"]))", "return (wrong)"),
    ("the age as the facts say", Y, "return year, year - born", 'return year, known["di_award_age"].fillna(year - born)'),
    ("the table's own year and age", Y, "wrong[0] | wrong[1]", "wrong[1]"),
    ("the index of a year", Y, "    roster = roster.reset_index(drop=True)\n    _refuse({\"REPEATED_PERSON\"", "    _refuse({\"REPEATED_PERSON\""),
    ("a late spouse in the year alone", Y, '"LATE_SPOUSE_LIVES": _known(late.isin(roster["person_id"]))', '"LATE_SPOUSE_LIVES": _known(late.isin(roster["person_id"])) & _known(widowhood == roster["year"])'),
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
    shutil.copy("pyproject.toml", top)
    if was:
        open(f"{top}/{path}", "w").write(text.replace(was, new))
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", "--tb=no", "-rfE", *TESTS],
        cwd=top,
        env={**os.environ, "PYTHONPATH": os.path.abspath(f"{top}/src")},
        capture_output=True,
        text=True,
    )
    shutil.rmtree(top)
    seen = [line for line in done.stdout.splitlines() if line.startswith(("FAILED", "ERROR"))]
    return f"{name}: {seen[0].split('::')[-1].split(' - ')[0] if seen else 'SURVIVED ' + done.stdout[-60:]}"


with ThreadPoolExecutor(4) as pool:
    for line in pool.map(one, range(len(F))):
        print(line, flush=True)
