"""Plant one fault at a time and see which tests fail, then undo it."""
import os
import re
import subprocess
import sys
from pathlib import Path

MODULE = Path("src/populace_dynamics/open_population/immigration_gate_cells.py")
PIECE = "tests/open_population/test_immigration_gate_cells.py"
OWN = "mine/test_own.py"
CLEAN = MODULE.read_text()
AGAIN = "_tally(acs, persons, rule, age_rule, seed, replicates=False)"
FAULTS = {
    "FIVE 1: only the first further seed gives a repeat": [
        ("enumerate(seeds[1:]):", "enumerate(seeds[1:2]):")
    ],
    "FIVE 2: the later variance takes the donors' factor": [
        (
            "    return ImmigrationCells(\n",
            "    added['variance'] *= plan.donor_design.factor\n"
            "    added['variance'] /= later.design.factor\n"
            "    return ImmigrationCells(\n",
        )
    ],
    "FIVE 3: only the newest donor year is checked as a holdout": [
        ("    for acs in ordered:\n", "    for acs in ordered[-1:]:\n")
    ],
    "FIVE 4: a further seed redraws only the newest donor year": [
        (
            AGAIN,
            AGAIN.replace(" seed,", " seed if acs is donors[-1] else seeds[0],"),
        )
    ],
    "FIVE 5: the hash rounds to 12 places": [
        ("float(value).hex()", "round(float(value), 12).hex()")
    ],
    "more: a further seed redraws only the oldest donor year": [
        (
            AGAIN,
            AGAIN.replace(" seed,", " seed if acs is donors[0] else seeds[0],"),
        )
    ],
    "more: precision judged against the pooled share": [
        ("rule.maximum_relative_error * share", "rule.maximum_relative_error * repeats[0]")
    ],
    "more: one year with spread is enough": [
        ("if any(variance == 0 for", "if all(variance == 0 for")
    ],
    "more: seed repeats all numbered 0": [
        ('repeats.append(("seed", number,', 'repeats.append(("seed", 0,')
    ],
    "more: only the oldest donor year's records are checked": [
        (
            "[(acs, _checked_persons(acs)) for acs in donors]",
            "[(acs, _checked_persons(acs) if acs is donors[0] else acs.persons) for acs in donors]",
        )
    ],
    "more: the later year's records go unchecked": [
        ("        _checked_persons(later),\n", "        later.persons,\n")
    ],
    "more: cells take the interview age": [
        ("rule.age_starts, age[rows], side", "rule.age_starts, persons['age'].to_numpy()[rows], side")
    ],
    "more: the log ratio ignores the further seeds": [
        (
            "[values[place] for _, _, values in repeats],",
            "[values[place] for kind, _, values in repeats if kind != 'seed'],",
        )
    ],
    "more: the donors' design loses its factor": [
        ("donors[0].design, count=", "donors[0].design, factor=1.0, count=")
    ],
}


def tests(path, **env):
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--tb=no", "-p", "no:cacheprovider", path],
        capture_output=True,
        text=True,
        env={**os.environ, **env},
    )
    failed = re.findall(r"^FAILED \S+?::(\S+)", done.stdout, re.M)
    return done.returncode, failed


print("without a fault:", tests(PIECE), tests(OWN, DRAWS="40"))
for title, changes in FAULTS.items():
    text = CLEAN
    for old, new in changes:
        assert text.count(old) == 1, (title, text.count(old), old)
        text = text.replace(old, new)
    MODULE.write_text(text)
    try:
        piece, own = tests(PIECE), tests(OWN, DRAWS="40")
    finally:
        MODULE.write_text(CLEAN)
    print("caught" if piece[0] == 1 else f"MISSED {piece[0]}", "|", title)
    print("    piece:", len(piece[1]), ", ".join(piece[1][:5]))
    print("    own:", len(own[1]), ", ".join(own[1][:4]))
print("after:", tests(PIECE))
