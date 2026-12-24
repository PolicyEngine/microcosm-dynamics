"""Plant the second check's faults one at a time and see which tests fail."""

import re
import subprocess
import sys
from pathlib import Path

MODULE = Path("src/populace_dynamics/open_population/birth_gate_cells.py")
TESTS = "tests/open_population/test_birth_gate_cells.py"
UNIT = '''    if type(unit) is not str or unit not in known:
        raise InvalidBirthReference(f"{what} has the unknown unit {unit!r}")
'''
MISSING = "    if _missing(value):\n        return math.nan\n"
FIVE = [
    (
        "a design repeat is refused",
        'RUN_SOURCES = ("run", "design", "seed")',
        'RUN_SOURCES = ("run", "seed")',
    ),
    ("a missing value hides a wrong unit", UNIT + MISSING, MISSING + UNIT),
    (
        "women out of domain aren't split by the rule",
        "out = _by_age(ages[rows], weights[rows], younger)",
        "out = _by_age(ages[rows], weights[rows], 0)",
    ),
    (
        "the run's last year is refused",
        "year <= result.horizon:",
        "year < result.horizon:",
    ),
    (
        "men with the flag count as women out of domain",
        "rows = female & flagged",
        "rows = flagged",
    ),
]
MORE = [
    (
        "a used sex ratio passes while the value is missing",
        "if boys and eligible and year in used:",
        "if boys and eligible and year in used and not _missing(value):",
    ),
    (
        "a second unit passes in cells set aside",
        "    if len(set(units.values()) & set(RATE_UNITS)) > 1:",
        "    if len({units[r['cell']] for r in table if r['eligible']}"
        " & set(RATE_UNITS)) > 1:",
    ),
    (
        "births over 50 are set aside whole, at 49 too",
        "births = _by_age(ages[mothers], born, younger)",
        "births = _by_age(ages[mothers], born, younger); "
        "k = ages[mothers] == 50; "
        "births[-2] -= younger * math.fsum(born[k]); "
        "births[-1] += younger * math.fsum(born[k])",
    ),
    (
        "newborn girls aren't women",
        "women = _by_age(ages[female], weights[female], younger)",
        "women = _by_age(ages[female & (ages > 0)], "
        "weights[female & (ages > 0)], younger)",
    ),
    (
        "a missing unit is read as per woman",
        'raise InvalidBirthReference(f"{what} has the unknown unit {unit!r}")',
        "pass",
    ),
    (
        "years come in the table's order",
        "for year in sorted({year for year, _ in rows}):",
        "for year in dict.fromkeys(year for year, _ in rows):",
    ),
    (
        "the reference of boys keeps the ratio's unit",
        "units[name] = SHARE_OF_BIRTHS if boys else unit",
        "units[name] = unit",
    ),
    (
        "a repeat is always 0",
        '"repeat": number,',
        '"repeat": 0,',
    ),
]


def run(*args):
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
        + ["--tb=no", "-rfE", *args],
        capture_output=True,
        text=True,
    )
    names = re.findall(r"^(?:FAILED|ERROR) \S+?::(\w+)", done.stdout, re.M)
    last = done.stdout.strip().splitlines()[-1:]
    return done.returncode, sorted(set(names)), last


text = MODULE.read_text()
code, failed, last = run(TESTS)
print("without a fault:", code, failed, *last)
sound = code == 0
for title, faults in (("the five", FIVE), ("more", MORE)):
    count = 0
    for name, old, new in faults:
        if text.count(old) != 1:
            print("NOT PLANTED", text.count(old), name)
            sound = False
            continue
        MODULE.write_text(text.replace(old, new))
        try:
            code, failed, last = run(TESTS)
        finally:
            MODULE.write_text(text)
        caught = code == 1 and bool(failed)
        count += caught
        mark = "caught" if caught else f"NOT CAUGHT ({code})"
        print(mark, "|", name, "|", ", ".join(failed), "|", *last)
    print(f"{title}: {count} of {len(faults)} caught")
code, failed, last = run(TESTS)
print("after the faults:", code, failed, *last)
sys.exit(not (sound and code == 0))
