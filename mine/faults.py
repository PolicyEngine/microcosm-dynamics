"""Plant a second reader's faults; run the tests as they were and as they are."""

import re
import subprocess
import sys
from pathlib import Path

MODULE = Path("src/populace_dynamics/labor_alignment.py")
CLEAN = MODULE.read_text()
BEFORE, AFTER = "mine/test_builder.py", "tests/test_labor_alignment.py"
PAY_YEARS = (
    "            *(cell.year for cell in targets.pay"
    " if cell.average is not None),\n"
)
PEOPLE_YEARS = "cell.year for cell in targets.people if cell.people is not None"
FAULTS = [
    (
        "FIVE 1: weights added up in floats",
        [
            ("    total = Fraction(0)\n    best", "    total = 0.0\n    best"),
            ("total += Fraction(person.weight)", "total += person.weight"),
        ],
    ),
    (
        "FIVE 2: a frame with somebody twice is taken",
        [("if len(ids) != len(rows) or set(ids)", "if set(ids)")],
    ),
    (
        "FIVE 3: pay targets forgotten in the first target's year",
        [(PAY_YEARS, "")],
    ),
    (
        "FIVE 4: without a known target only the first year is compared",
        [("default=years[-1],", "default=years[0],")],
    ),
    (
        "FIVE 5: a uniform above 1 is taken",
        [("max(chance, uniform) > 1", "chance > 1")],
    ),
    (
        "more: pay outside a float's range is kept",
        [
            (
                "if any(not 0 < y < math.inf for y in scaled.values()):",
                "if False:",
            )
        ],
    ),
    (
        "more: an unavailable target counts as the first known one",
        [(PEOPLE_YEARS, "cell.year for cell in targets.people")],
    ),
    (
        "more: an unknown person's uniform is taken",
        [
            (
                "if (chance, uniform, pay) != (None, None, None):",
                "if (chance, pay) != (None, None):",
            )
        ],
    ),
    (
        "more: pay of 0 at chance 0 is taken",
        [
            (
                "if pay == 0 or (pay is None and chance > 0):",
                "if chance > 0 and not pay:",
            )
        ],
    ),
    (
        "more: equal ranks go by the ID's text",
        [("self.chance, self.person_id", "self.chance, str(self.person_id)")],
    ),
    (
        "more: a people target outside the years is taken",
        [
            (
                "for cell in (*targets.people, *targets.pay):",
                "for cell in targets.pay:",
            )
        ],
    ),
]


def run(path):
    command = [sys.executable, "-m", "pytest", "-q", "--tb=line"]
    command += ["-p", "no:cacheprovider", path]
    done = subprocess.run(command, capture_output=True, text=True)
    names = sorted(
        set(re.findall(r"^FAILED \S+?::([^\s\[]+)", done.stdout, re.M))
    )
    last = done.stdout.strip().splitlines()[-1:]
    why = re.findall(r"\.py:\d+: (.{0,90})", done.stdout)
    return done.returncode, names, last, why[:1]


bad = 0
for path in (BEFORE, AFTER):
    code, _, last, _ = run(path)
    print("clean:", path, code, last)
    bad += code != 0
for name, edits in FAULTS:
    text = CLEAN
    for old, new in edits:
        if text.count(old) != 1:
            print("NOT PLANTED", name, text.count(old), old)
            bad += 1
            break
        text = text.replace(old, new)
    else:
        MODULE.write_text(text)
        print(name)
        for path in (BEFORE, AFTER):
            code, names, last, why = run(path)
            caught = code == 1 and bool(names)
            label = "before" if path == BEFORE else "after "
            print("  ", label, "caught" if caught else "MISSED", names, why, last)
            bad += path == AFTER and not caught
        MODULE.write_text(CLEAN)
code, _, last, _ = run(AFTER)
print("clean again:", code, last, MODULE.read_text() == CLEAN)
sys.exit(bool(bad or code))
