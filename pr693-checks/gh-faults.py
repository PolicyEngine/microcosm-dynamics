"""Plant one fault at a time. The tests named beside it have to fail.

Run it from the repository's root. The unchanged tests come first and have to
pass. Then each fault is written, loaded, tested and undone. A fault in the
table gets a new pin, so the changed table loads. Prints one line per result.
Exits with 1 if the tests fail before, a fault doesn't load or goes unnoticed,
or a file isn't as it was at the end.

A name that starts with "review" is a fault of the outside review, by its
number there. The others are new.
"""

import hashlib
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path.cwd()
STEM = "psid_yearly_labor_income"
DATA = ROOT / "src/populace_dynamics/data"
TESTS = ROOT / "tests/income_resources"
FILES = {
    "module": DATA / f"{STEM}.py",
    "registry": DATA / f"{STEM}_registry.py",
    "table": ROOT / f"data/external/{STEM}_v1/fields.json",
    "table tests": TESTS / f"test_{STEM}_table.py",
}
TEST_FILES = {
    "main": TESTS / f"test_{STEM}.py",
    "table": TESTS / f"test_{STEM}_table.py",
    "properties": TESTS / f"test_{STEM}_properties.py",
    "metadata": TESTS / f"test_{STEM}_metadata.py",
}
LOAD = f"""
from pathlib import Path
from populace_dynamics.data import {STEM} as income
assert Path(income.__file__).is_relative_to({str(DATA)!r})
for wave in income.registered_waves():
    income.wave_fields(wave)
"""

# Each fault: its name, the file, the text there and the text put instead,
# the test file, and the tests that have to notice it. In the table, the file
# is "table VARIABLE", and the text is on that variable's line.
FAULTS = [
    # The order of the rows.
    (
        "review 27, reasons in the order of the results",
        "module",
        "for reason in (reason for reason in REASONS if reason in found):",
        "for reason in found:",
        "main",
        ["test_every_reason_is_reported_in_a_fixed_order"],
    ),
    (
        "reasons with the most refusals first",
        "module",
        "for reason in (reason for reason in REASONS if reason in found):",
        "for reason in sorted(found, key=lambda name: -len(found[name])):",
        "main",
        ["test_every_reason_is_reported_in_a_fixed_order"],
    ),
    (
        "outcomes in the order of the results",
        "module",
        "for outcome in JOINT_OUTCOMES\n        if outcome in found",
        "for outcome in found",
        "main",
        ["test_every_joint_outcome_is_counted_in_a_fixed_order"],
    ),
    (
        "an outcome's waves in the order of the results",
        "module",
        "waves=tuple(sorted(set(found[outcome]))),",
        "waves=tuple(dict.fromkeys(found[outcome])),",
        "main",
        ["test_every_joint_outcome_is_counted_in_a_fixed_order"],
    ),
    (
        "two reasons change places in the list",
        "module",
        "    NET_LOSS,\n    CODED_REMAINDER,\n",
        "    CODED_REMAINDER,\n    NET_LOSS,\n",
        "main",
        ["test_the_lists_of_reasons_and_outcomes_are_fixed"],
    ),
    (
        "two outcomes change places in the list",
        "module",
        "    SHARES_WITHOUT_DOLLARS,\n    JOINT_WITHOUT_DOLLARS,\n",
        "    JOINT_WITHOUT_DOLLARS,\n    SHARES_WITHOUT_DOLLARS,\n",
        "main",
        ["test_the_lists_of_reasons_and_outcomes_are_fixed"],
    ),
    # What a caller could change in the table.
    (
        "review 19, maps of job units that a caller can change",
        "registry",
        'MappingProxyType(dict(values["units"]))',
        'dict(values["units"])',
        "table",
        ["test_the_table_is_read_only"],
    ),
    (
        "lists of codes that a caller can change",
        "registry",
        "        key: tuple(value) if isinstance(value, list) else value\n"
        "        for key, value in entry.items()\n"
        "    }\n"
        '    if "units" in values:',
        "        key: value\n"
        "        for key, value in entry.items()\n"
        "    }\n"
        '    if "units" in values:',
        "table",
        ["test_the_table_is_read_only"],
    ),
    (
        "codes whose top code a caller can change",
        "registry",
        "@dataclass(frozen=True, slots=True)\nclass Codes:",
        "@dataclass(slots=True)\nclass Codes:",
        "table",
        ["test_the_table_is_read_only"],
    ),
    (
        "a check that never tries to change a map",
        "table tests",
        'for key in (*found, "invented"):',
        "for key in ():",
        "table",
        ["test_control_a_table_with_a_part_that_can_be_changed"],
    ),
    # Pay without a mark, and a person's own rules.
    (
        "a mark on every refused total",
        "module",
        "if KIND_NOT_SETTLED in self.source.fields[name].points",
        'if self.source.fields[name].use == "total"\n'
        "            or KIND_NOT_SETTLED in self.source.fields[name].points",
        "main",
        ["test_no_mark_does_not_mean_no_such_pay"],
    ),
    (
        "the points of the fields inside a refused total",
        "module",
        "*self.cautions([term.field for term in terms[1:]]),",
        "*self.cautions([term.field for term in terms[1:]]),\n"
        "            *self.cautions(inside),",
        "main",
        ["test_a_refused_total_has_no_points_of_the_parts_inside_it"],
    ),
    (
        "1993 shares that pass above their person's total",
        "module",
        "if difference < 0 and bound in (EXACT, AT_MOST) and not rounded:",
        "if read.source.wave != 1993 and (\n"
        "        difference < 0\n"
        "        and bound in (EXACT, AT_MOST)\n"
        "        and not rounded\n"
        "    ):",
        "main",
        ["test_a_joint_amount_never_makes_a_share_pass_or_fail"],
    ),
    (
        "one couple's amount from roomers that passes",
        "module",
        'if item.use == "couple":',
        'if item.use == "couple" and item.variable != "V7585":',
        "main",
        ["test_the_other_fields_with_such_pay_pass_nothing"],
    ),
    (
        "a sum by reason in the caller's precision",
        "module",
        "gains=_add(value for value in known if value > 0),",
        "gains=sum((value for value in known if value > 0), _ZERO),",
        "main",
        ["test_a_callers_decimal_context_never_rounds_an_amount"],
    ),
    (
        "a 1997 limit that counts parts of zero",
        "module",
        "nonzero = sum(read.decoded[name].dollars != 0 for name in parts)",
        "nonzero = len(parts)",
        "properties",
        ["test_without_a_code_the_1997_tolerance_needs_only_gap_and_count"],
    ),
    (
        "the farm point back on the 2003 accuracy code",
        "table ER24106",
        '"evidence": "read in the codebook"}',
        '"evidence": "read in the codebook", '
        '"points": ["farm_names_one_person"]}',
        "table",
        ["test_each_point_is_where_its_entry_puts_it"],
    ),
    (
        "a job's time unit without its point",
        "table ER21183",
        ', "points": ["job_year_unit_unstated"]',
        "",
        "table",
        ["test_job_fields_are_amounts_units_or_counts_of_open_scope"],
    ),
    (
        "every amount gets the highest accuracy code",
        "module",
        "accuracy = ((item.variable, self.accuracy[name]),)",
        "accuracy = ((item.variable, max(self.accuracy.values())),)",
        "main",
        ["test_an_amount_that_passes_has_its_own_accuracy_code"],
    ),
    # The faults that the last outside reading describes.
    (
        "only the first accuracy code that isn't zero is kept",
        "module",
        "accuracy = ((item.variable, self.accuracy[name]),)",
        "first = next((n for n, c in self.accuracy.items() if c), name)\n"
        "            code = self.accuracy[name] if name == first else 0\n"
        "            accuracy = ((item.variable, code),)",
        "main",
        ["test_an_amount_that_passes_has_its_own_accuracy_code"],
    ),
    (
        "two brackets of 1970 change places",
        "table V1195 V1202",
        '"use": "bracketed part"',
        '"use": "bracket beside total"',
        "main",
        ["test_the_other_fields_with_such_pay_pass_nothing"],
    ),
    (
        "a refused total has the points of its wages",
        "module",
        "*self.cautions([first], points),",
        "*self.cautions(\n"
        "                [first, *(n for n in inside if n.endswith('_wages'))],\n"
        "                points,\n"
        "            ),",
        "main",
        ["test_a_refused_total_has_no_points_of_the_parts_inside_it"],
    ),
    (
        "the bonus's caution stands on the wages",
        "module",
        "cautions=self.cautions([name], points),",
        "cautions=self.cautions(\n"
        "                [\n"
        "                    {\n"
        '                        "head_wages": "head_bonus_overtime_commissions",\n'
        '                        "head_bonus_overtime_commissions": "head_wages",\n'
        "                    }.get(name, name)\n"
        "                ],\n"
        "                points,\n"
        "            ),",
        "main",
        ["test_a_refused_total_has_no_points_of_the_parts_inside_it"],
    ),
    (
        "a map lets a caller delete",
        "registry",
        "from types import MappingProxyType\n",
        "\n\nclass MappingProxyType(dict):\n"
        "    def __setitem__(self, key, value):\n"
        "        raise TypeError(key)\n\n\n",
        "table",
        ["test_the_table_is_read_only"],
    ),
    # More of the review's faults, in the rules that the texts now describe.
    (
        "review 1, the accuracy code's variable for the amount's",
        "module",
        "accuracy = ((item.variable, self.accuracy[name]),)",
        "accuracy = ((self.source.fields[item.accuracy].variable, "
        "self.accuracy[name]),)",
        "main",
        [
            "test_an_amount_that_passes_has_its_own_accuracy_code",
            "test_an_accuracy_code_by_hand",
        ],
    ),
    (
        "review 3, sums in the caller's precision",
        "module",
        "with localcontext(Context(prec=60, traps=[Inexact])):",
        "with localcontext():",
        "main",
        ["test_a_callers_decimal_context_never_rounds_an_amount"],
    ),
    (
        "review 4, a subtracted bound that isn't turned round",
        "module",
        "_FLIPPED.get(bound, bound)",
        "bound",
        "main",
        [
            "test_a_code_comes_before_1997_rounding",
            "test_a_bottom_code_in_a_part_leaves_the_comparison_open",
        ],
    ),
    (
        "review 6, parts equal to their total count as above it",
        "module",
        "if difference < 0 and bound in",
        "if difference <= 0 and bound in",
        "main",
        [
            "test_a_total_that_equals_its_parts_needs_a_sure_list",
            "test_no_1997_gap_is_not_rounding",
        ],
    ),
    (
        "review 7, the 1997 limit itself counts as rounding",
        "module",
        "0 < difference.copy_abs() < nonzero",
        "0 < difference.copy_abs() <= nonzero",
        "main",
        ["test_a_1997_gap_below_a_dollar_a_part_could_be_rounding"],
    ),
    (
        "review 8, no lower bound for a part that may lie outside",
        "module",
        "if dollars is not None and self.may_leave_out(formula):",
        "if False and self.may_leave_out(formula):",
        "main",
        [
            "test_pay_that_a_total_may_leave_out_makes_the_rest_a_lower_bound",
            "test_a_total_that_equals_its_parts_needs_a_sure_list",
        ],
    ),
    (
        "review 9, the 1997 joint amount needs a code in all shares",
        "module",
        "if ADDED_SAMPLE in {self.decoded[share].state for share in read}",
        "if read and all(self.decoded[share].state == ADDED_SAMPLE "
        "for share in read)",
        "main",
        [
            "test_a_joint_business_amount_never_repeats_its_shares",
            "test_only_a_persons_own_code_leaves_the_joint_amount_to"
            "_the_couple",
        ],
    ),
    (
        "review 10, no mark for a field inside a refused total",
        "module",
        "for name in (*held, *inside)",
        "for name in held",
        "main",
        [
            "test_a_refused_field_with_such_pay_has_the_mark",
            "test_a_refused_total_names_the_unsettled_pay_in_it",
        ],
    ),
    (
        "review 13, amounts that weren't compared aren't counted",
        "module",
        "if item.joint is not None:",
        "if item.joint is not None and item.joint.outcome != NOT_COMPARED:",
        "main",
        [
            "test_joint_checks_are_counted_by_outcome",
            "test_every_joint_outcome_is_counted_in_a_fixed_order",
        ],
    ),
    (
        "review 14, the 1993 limit itself counts as rounding",
        "module",
        "elif difference.copy_abs() < nonzero:",
        "elif difference.copy_abs() <= nonzero:",
        "main",
        ["test_a_joint_difference_below_a_dollar_a_share_could_be_rounding"],
    ),
    (
        "review 16, a joint amount without dollars as not compared",
        "module",
        "return check(JOINT_WITHOUT_DOLLARS), None",
        "return check(NOT_COMPARED), None",
        "main",
        [
            "test_a_joint_amount_without_dollars_has_nothing_to_compare",
            "test_every_joint_outcome_is_counted_in_a_fixed_order",
        ],
    ),
    (
        "review 17, any bytes pass the pin",
        "registry",
        "if hashlib.sha256(data).hexdigest() != TABLE_SHA256:",
        "if not TABLE_SHA256:",
        "table",
        ["test_only_the_pinned_bytes_load"],
    ),
    (
        "review 28, an added-sample code counts only in the total",
        "module",
        "if ADDED_SAMPLE in states:",
        "if read.decoded[total].state == ADDED_SAMPLE:",
        "main",
        [
            "test_no_mark_does_not_mean_no_such_pay",
            "test_a_code_comes_before_1997_rounding",
        ],
    ),
    (
        "review 21, the 2003 farm amount is the couple's",
        "table ER24105",
        '"owner": "reference person or couple"',
        '"owner": "couple"',
        "table",
        ["test_only_two_farm_amounts_have_an_unsettled_owner"],
    ),
    (
        "review 22, the 1978 total without its low code",
        "table V6174",
        ', "dollar_or_less": 1',
        "",
        "main",
        ["test_a_total_of_one_dollar_or_less_is_never_exact"],
    ),
    (
        "review 23, other job pay without its point in 2007",
        "table ER40919",
        ', "points": ["kind_not_settled"]',
        "",
        "main",
        ["test_a_marked_fields_pay_passes_only_with_its_mark"],
    ),
]


def run(*arguments):
    """Run this Python on the checkout's own source, without caches."""
    return subprocess.run(
        [sys.executable, *arguments],
        cwd=ROOT,
        env={
            **os.environ,
            "PYTHONPATH": str(ROOT / "src"),
            "PYTHONDONTWRITEBYTECODE": "1",
        },
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=3000,
    )


def pytest(*targets):
    return run(
        *("-m", "pytest", "-q", "-p", "no:cacheprovider"),
        *("--tb=no", "-rfE", *targets),
    )


def failures(done):
    """Count the failed tests by name."""
    names = re.findall(r"^FAILED \S+?::(test_\w+)", done.stdout, re.M)
    return Counter(names)


def once(text, before, after):
    if text.count(before) != 1:
        raise ValueError("the text to change isn't there exactly once")
    return text.replace(before, after)


def planted(files, place, before, after):
    """Return the changed files' new texts by name."""
    name, _, variable = place.partition(" ")
    if name != "table" or place in files:
        return {place: once(files[place], before, after)}
    table = new = files["table"]
    # With two variables, the second one's line gets the opposite change.
    changes = [(before, after), (after, before)]
    for name, change in zip(variable.split(), changes, strict=False):
        mark = f'"variable": "{name}", "label"'
        (line,) = (line for line in table.splitlines() if mark in line)
        new = once(new, line, once(line, *change))
    if variable == "V1195 V1202":
        # The first formula with these brackets is that of 1970.
        labor, asset = (
            f'"head_gardening_and_roomers_{part}_bracket"], "open_parts"'
            for part in ("labor", "asset")
        )
        assert labor in table.split('"1971": {')[0]
        new = new.replace(labor, asset, 1)
    old_pin, new_pin = (
        hashlib.sha256(text.encode("utf-8")).hexdigest()
        for text in (table, new)
    )
    pinned = once(files["registry"], old_pin, new_pin)
    return {"table": new, "registry": pinned}


def try_fault(originals, fault):
    """Say whether the fault loads and one of its tests fails."""
    name, place, before, after, test_file, tests = fault
    texts = {key: data.decode("utf-8") for key, data in originals.items()}
    try:
        for key, text in planted(texts, place, before, after).items():
            FILES[key].write_bytes(text.encode("utf-8"))
        loads = run("-c", LOAD).returncode == 0
        path = TEST_FILES[test_file].relative_to(ROOT)
        done = pytest(*(f"{path}::{test}" for test in tests))
    finally:
        for key, data in originals.items():
            FILES[key].write_bytes(data)
    failed = failures(done)
    missed = [test for test in tests if test not in failed]
    # Exit code 1 means that tests ran and some failed.
    caught = loads and done.returncode == 1 and len(missed) < len(tests)
    print(
        f"{'caught' if caught else 'NOT CAUGHT'} | {name} | "
        f"{'loads' if loads else 'DOES NOT LOAD'} | "
        f"pytest exit {done.returncode} | failed: {dict(failed)}"
        + (f" | passed: {missed}" if missed else ""),
        flush=True,
    )
    return caught


def main():
    before = pytest(*(str(path) for path in TEST_FILES.values()))
    last = before.stdout.strip().splitlines()[-1:]
    print(f"unchanged tests | exit {before.returncode} | {last}", flush=True)
    if before.returncode != 0:
        print(f"failed before any fault | {dict(failures(before))}")
        return 1
    originals = {key: path.read_bytes() for key, path in FILES.items()}
    caught = [try_fault(originals, fault) for fault in FAULTS]
    same = all(
        path.read_bytes() == originals[key] for key, path in FILES.items()
    )
    print(f"files as they were at the end | {same}")
    print(f"faults | {len(caught)} planted | {sum(caught)} caught")
    return 0 if same and all(caught) else 1


if __name__ == "__main__":
    sys.exit(main())
