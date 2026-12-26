"""Plant one fault at a time, run the tests that should see it, take it back."""
import re
import subprocess
import sys
from pathlib import Path

B = "src/populace_dynamics/benefit_rules.py"
P = "src/populace_dynamics/projected_deaths_check.py"
D = "src/populace_dynamics/disabled_worker_deaths_check.py"
G = "tests/test_old_benefit_rules.py"
TESTS = {
    B: "tests/test_benefit_rules.py",
    P: "tests/test_projected_deaths_check.py",
    D: "tests/test_disabled_worker_deaths_check.py",
    G: G,
}
ROOTED = ["test_no_new_user", "test_the_helper_has_an_argument"]
FAULTS = [
    ("the last bad slice is named", P, [("    for frame in slices:\n", "    for frame in list(slices)[::-1]:\n")]),
    ("cut months of the other order", B, [("(half - own) * (1 - cut) - credits)", "half * (1 - cut) - own - credits)")]),
    ("credits aren't taken off", B, [("(half - own) * (1 - cut) - credits)", "(half - own) * (1 - cut))")]),
    ("any whole-looking id", P, [("type(value) not in _WHOLE for value in person", "not _number(value) % 1 == 0 for value in person")]),
    ("a second year is a repeat", P, [('["year", "person_id"], keep=False)', '["person_id"], keep=False)')]),
    ("workers taken from the second cell", D, [("_printed_number(row[2], 2023)", "_printed_number(row[1], 2023)")]),
    ("a mix of footings passes", D, [("    if population_footing != footing_2000:\n", "    if False:\n")]),
    ("year doesn't count for the named row", P, [('for name in ("age", "sex", "year") if', 'for name in ("age", "sex") if')]),
]
only = sys.argv[1:]
for name, path, changes in FAULTS:
    if only and name not in only:
        continue
    kept = Path(path).read_text()
    text = kept
    for old, new in changes:
        if text.count(old) != 1:
            print("NOT PLANTED", name, text.count(old))
            break
        text = text.replace(old, new)
    else:
        Path(path).write_text(text)
        skip = [f"--deselect={G}::{t}" for t in ()]
        run = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-x", "--no-header", "-p", "no:cacheprovider",
             "-k", " and ".join(f"not {t}" for t in ROOTED), TESTS[path]],
            capture_output=True, text=True,
        )
        seen = re.findall(r"^(?:FAILED|ERROR) \S+?::(\w+)", run.stdout, re.M)
        print(("caught  " if run.returncode == 1 and seen else f"SURVIVED {run.returncode} "), name, "|", *seen[:1])
        Path(path).write_text(kept)
