"""Plant one fault at a time and name the tests that fail."""

import subprocess
import sys
from pathlib import Path

FOLDER = Path("src/populace_dynamics/open_population")
CELLS, RUN = "immigration_gate_cells.py", "immigrant_families.py"
TESTS = "tests/open_population/test_immigration_gate_cells.py"
FAULTS = [
    (
        CELLS,
        "a cell set aside stays eligible if it passes all other tests",
        "        aside.get(cell.name)\n        or _why_not(",
        "        (lambda *a: (found := _why_not(*a))"
        " and aside.get(cell.name, found))(",
        "test_a_cell_can_be_set_aside_with_a_reason_in_words",
    ),
    (
        CELLS,
        "a share who are older passes",
        " or age_rule.older_share > 0:",
        ":",
        "test_ages_that_no_run_can_bring_in_are_refused",
    ),
    (
        CELLS,
        "a cell can be set aside twice",
        "if len(dict(self.set_aside)) != len(self.set_aside):",
        "if False:",
        "test_a_malformed_rule_is_refused",
    ),
    (
        CELLS,
        "the later draws repeat the first",
        "            plan.age_rule,\n            seed,\n",
        "            plan.age_rule,\n            plan.seeds[0],\n",
        "test_the_later_year_shows_its_other_draws",
    ),
    (
        RUN,
        "in a run, infants count in their year's sum",
        'whole = math.fsum(one.persons["weight"])',
        'whole = math.fsum([*one.persons["weight"], *one.infants["weight"]])',
        "test_a_run_pools_the_worked_people_in_the_same_way",
    ),
    (
        RUN,
        "a run takes the sum of weights for equal years",
        "if pooling is Pooling.EQUAL_YEARS:",
        "if False:",
        "test_a_run_pools_drawn_people_in_the_same_way",
    ),
]
missed = 0
for module, name, old, new, test in FAULTS:
    path = FOLDER / module
    good = path.read_text()
    if good.count(old) != 1:
        print("FAULT NOT PLANTED", name, good.count(old))
        missed += 1
        continue
    path.write_text(good.replace(old, new))
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--tb=no", "-rf", TESTS],
        capture_output=True,
        text=True,
    )
    path.write_text(good)
    failed = {
        line.split("::")[1].split(" ")[0].split("[")[0]
        for line in done.stdout.splitlines()
        if line.startswith("FAILED")
    }
    missed += test not in failed
    print("caught" if test in failed else "MISSED", "|", name, "|")
    print("   ", *sorted(failed))
print("faults missed:", missed)
