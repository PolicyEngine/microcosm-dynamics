"""Plant one fault at a time, run the test that should catch it, undo it."""
import re
import subprocess
import sys
from pathlib import Path

MODULE = Path("src/populace_dynamics/open_population/immigration_gate_cells.py")
TESTS = "tests/open_population/test_immigration_gate_cells.py"
CLEAN = MODULE.read_text()
FAULTS = {
    "a total held at the person weights'": (
        "test_a_share_moves_with_its_total",
        [("self.weights / self.totals", "self.weights / self.totals[0]")],
    ),
    "all donor years swapped at once": (
        "test_each_donor_year_brings_its_own_repeats",
        [
            ("in enumerate(donors):", "in enumerate(donors[:1]):"),
            (
                "[*main[:place], column, *main[place + 1 :]]",
                "[column] * len(main)",
            ),
            (
                "count=sum(acs.design.count for acs in donors)",
                "count=donors[0].design.count",
            ),
        ],
    ),
    "natives with a recent entry count as arrivals": (
        "test_natives_with_a_recent_entry_stay_out",
        [
            (
                "[native & recent, native, unknown,",
                "[native & (age < -9), native & ~recent, unknown,",
            )
        ],
    ),
    "the later year sets empty cells aside": (
        "test_the_later_year_changes_no_eligibility",
        [
            (
                "        cells=plan.cells.assign(\n",
                "        cells=plan.cells.assign(\n"
                "            eligible=plan.cells['eligible']\n"
                "            & (added['share'] > 0).to_numpy(),\n",
            )
        ],
    ),
    "a zero reference goes missing": (
        "test_a_zero_reference_keeps_its_cell",
        [
            (
                'reference=added["share"].to_numpy()',
                'reference=added["share"].where(added["share"] > 0)',
            )
        ],
    ),
    "each further seed repeats the first ages": (
        "test_each_seed_draws_the_ages_again",
        [
            (
                "_tally(acs, persons, rule, age_rule, seed, repl",
                "_tally(acs, persons, rule, age_rule, seeds[0], repl",
            )
        ],
    ),
    "extra: one entry year too few": (
        "",
        [("acs.year - rule.years_back)", "acs.year - rule.years_back + 1)")],
    ),
    "extra: equal years ignored": (
        "",
        [("rule.pooling is Pooling.EQUAL_YEARS", "rule.pooling is None")],
    ),
    "extra: a zero repeat passes under a logarithm": (
        "",
        [("any(value <= 0 for value", "any(value < 0 for value")],
    ),
    "extra: the later year may equal the last donor year": (
        "",
        [("later.year <= plan.donor_years", "later.year < plan.donor_years")],
    ),
    "extra: the hash leaves out left_out": (
        "",
        [('del content["sha256"]', 'del content["sha256"], content["left_out"]')],
    ),
    "extra: the age rule need not be frozen": (
        "",
        [("    plan.age_rule.source.require_frozen", "    print")],
    ),
    "extra: replicate columns unchecked for a total above 0": (
        "",
        [("(totals <= 0).any()", "totals[0] <= 0")],
    ),
    "extra: the unborn count as arrivals": (
        "",
        [("~recent, age < 0]", "~recent, age < -1]")],
    ),
    "extra: precision judged before the count of people": (
        "",
        [
            (
                "people < rule.minimum_people for _, _, people",
                "people < 0 for _, _, people",
            )
        ],
    ),
    "extra: the later year under the last seed": (
        "",
        [("plan.seeds[0]", "plan.seeds[-1]")],
    ),
    "extra: an error at the limit is too much": (
        "",
        [
            (
                "math.sqrt(variance) > rule.max",
                "math.sqrt(variance) >= rule.max",
            )
        ],
    ),
    "extra: the minimum of people is not enough": (
        "",
        [("people < rule.minimum_people", "people <= rule.minimum_people")],
    ),
    "extra: a plan's own hash goes unread": (
        "",
        [("recorded_sha256 == found == plan.sha256", "recorded_sha256 == found")],
    ),
    "extra: a recent arrival may weigh nothing": (
        "",
        [("(columns == 0).any()", "(columns < 0).any()")],
    ),
    "extra: nativity and citizenship may disagree": (
        "",
        [('(native != (persons["citizenship"]', '(native & (persons["citizenship"]')],
    ),
    "extra: a gate the year does not name may open it": (
        "",
        [(" or GATE not in ACS_HOLDOUT_GATES[year]", "")],
    ),
}


def tests(name):
    where = f"{TESTS}::{name}" if name else TESTS
    skip = ["-k", "not recorded_hash_still"] if not name else []
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", where]
        + skip,
        capture_output=True,
        text=True,
    )
    failed = re.findall(r"^FAILED \S+::(\S+)", done.stdout, re.M)
    first = re.findall(r"^E  +(.*)", done.stdout, re.M)
    return done.returncode, failed, first[:1]


print("without a fault:", tests("")[:2])
missed = 0
for title, (name, changes) in FAULTS.items():
    text = CLEAN
    for old, new in changes:
        assert text.count(old) == 1, (title, text.count(old), old)
        text = text.replace(old, new)
    MODULE.write_text(text)
    try:
        code, failed, first = tests(name)
    finally:
        MODULE.write_text(CLEAN)
    caught = code == 1 and (name in failed if name else bool(failed))
    missed += not caught
    print("caught" if caught else "MISSED", "|", title, "|", len(failed))
    print("   ", ", ".join(failed[:6]), "|", *(line[:150] for line in first))
print("missed:", missed, "| after:", tests("")[:2])
