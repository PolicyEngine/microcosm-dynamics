"""Put five faults in, one at a time, and see which tests of a file fail."""

import re
import subprocess
import sys
from pathlib import Path

MODULE = Path("src/populace_dynamics/earnings_record.py")
FAULTS = {
    "1 an unresolved business is listed as pay of unknown type": (
        '    "self_employment": _Rule(\n'
        '        "covered_self_employment", True, "self_employment_facts_unresolved"\n',
        '    "self_employment": _Rule(\n'
        '        "covered_self_employment", True, "remuneration_type_unresolved"\n',
    ),
    "2 an unresolved loss is listed as a gain": (
        "            Fraction(part.amount_cents),\n",
        "            Fraction(abs(part.amount_cents)),\n",
    ),
    "3 the least leaves unresolved losses out": (
        "        if gain != gains_covered:\n",
        "        if not gain or not gains_covered:\n",
    ),
    "4 a business that payroll doesn't cover is left out of the test": (
        '        if part.earnings_test == "counts":\n',
        '        if part.earnings_test == "counts" and not (\n'
        '            part.kind == "self_employment"\n'
        '            and part.coverage == "noncovered"\n'
        "        ):\n",
    ),
    "5 the first year's parameters serve every year": (
        "earnings_record(by_key[key], parameters_by_year[key[0]])",
        "earnings_record(by_key[key], parameters_by_year[years[0]])",
    ),
}


def run(test):
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "--tb=no", test],
        capture_output=True, text=True,
    )
    failed = sorted(
        set(re.findall(r"^(?:FAILED|ERROR) \S+?::(\w+)", done.stdout, re.M))
    )
    return done.returncode, failed


def main(tests, only):
    clean = MODULE.read_text()
    missed = 0
    for test in tests:
        print(f"-- {test}: clean", run(test))
        for fault, (old, new) in FAULTS.items():
            if only and fault[0] not in only:
                continue
            assert clean.count(old) == 1, (fault, clean.count(old))
            MODULE.write_text(clean.replace(old, new))
            try:
                code, failed = run(test)
            finally:
                MODULE.write_text(clean)
            missed += code != 1
            print("CAUGHT" if code == 1 else "MISSED", fault, failed)
        print("clean again", run(test))
    return missed


if __name__ == "__main__":
    only = "".join(a[1:] for a in sys.argv[1:] if a.startswith("+"))
    sys.exit(main([a for a in sys.argv[1:] if not a.startswith("+")], only))
