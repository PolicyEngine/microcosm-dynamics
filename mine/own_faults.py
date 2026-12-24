"""Plant the checker's faults, one at a time, and run a test file against each."""

import subprocess
import sys
from pathlib import Path

MODULE = Path("src/populace_dynamics/insured_awards.py")
FIVE = [
    (
        "1 the log's chance is that of the age a year on",
        "                start_age, [SEXES.index(s) for s in sex]",
        "                start_age + 1, [SEXES.index(s) for s in sex]",
    ),
    (
        "2 the last unsettled month is named, not the first",
        "month, reason = refused[0]",
        "month, reason = refused[-1]",
    ),
    (
        "3 an unsettled answer drops the note on unknowns",
        "return Answer(Status.UNSETTLED, reason, month, despite)",
        "return Answer(Status.UNSETTLED, reason, month, False)",
    ),
    (
        "4 at risk from 18, whatever the lowest award age",
        ">= rates.spec.min_award_age)",
        ">= FIRST_AGE)",
    ),
    (
        "5 a convention that fills in no period passes beside a recovery",
        "        is not EarningsProvenance.UNKNOWN",
        "        is EarningsProvenance.OBSERVED",
    ),
]
MORE = [
    (
        "6 the sexes swapped in the log's chance",
        "[SEXES.index(s) for s in sex]",
        "[1 - SEXES.index(s) for s in sex]",
    ),
]


def planted(text, old, new):
    assert text.count(old) == 1, (text.count(old), old)
    return text.replace(old, new)


def main():
    clean = MODULE.read_text()
    try:
        for name, old, new in FIVE + MORE:
            MODULE.write_text(planted(clean, old, new))
            done = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "-q",
                    "-p",
                    "no:cacheprovider",
                ]
                + ["--tb=line", *sys.argv[1:]],
                capture_output=True,
                text=True,
            )
            lines = done.stdout.splitlines()
            failed = [
                x.split(" ")[1].split("::")[-1]
                for x in lines
                if x.startswith("FAILED ")
            ]
            word = "CAUGHT" if done.returncode == 1 and failed else "MISSED"
            print(word, name, "|", failed[:4], lines[-1] if lines else "")
    finally:
        MODULE.write_text(clean)


if __name__ == "__main__":
    main()
