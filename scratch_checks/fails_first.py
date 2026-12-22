"""Run the new tests against the script as it was before the change.

The old script lies beside this file, as ``old_script.py.txt``. It goes into a
copy of the tree in the place of the new one. Each test below is about
something that the old script does otherwise, so each of its cases must fail,
but for those that are said to pass. Every other test must pass. The exit code
is 0 only if all of that holds.
"""

from __future__ import annotations

import collections
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

import fails_common as common
from fails_mutants import TESTS, copy_tree

OLD_SCRIPT = common.HERE.parent / "old_script.py.txt"


class Change(NamedTuple):
    """Why a test fails on the old script, and which of its cases don't."""

    why: str
    #: Whether a case, by its name, passes on the old script too.
    passes: Callable[[str], bool] = lambda case: False


#: The tests that expect a failure's text on both streams. The old script
#: prints it on standard output only if standard error fails.
ONE_STREAM = """
test_field_that_holds_no_whole_number
test_bad_row
test_bad_first_row
test_two_rows_for_one_year
test_wrong_header
test_lines_before_the_header_that_are_refused
test_line_numbers_count_blank_lines
test_file_without_a_line_end
test_the_longest_field_and_one_byte_more
test_layout_that_only_the_repositorys_reader_accepts
test_odd_layout_of_a_field_that_is_never_converted
test_the_order_of_the_checks_after_the_header
test_the_hash_then_the_header_then_the_characters
test_files_that_do_not_match_their_pins
test_bytes_that_change_before_the_rows_are_read
test_rows_that_are_gone_before_they_are_read
test_missing_input_file
test_input_that_cannot_be_read
test_header_that_cannot_be_read_again
test_full_disk
test_folder_that_refuses_its_first_file
test_failure_after_so_many_lines
test_failure_as_the_first_row_is_awaited
test_failure_with_the_first_row_just_in_hand
test_a_header_and_blank_lines_alone
test_failure_before_the_files_get_their_names
test_failure_while_the_files_get_their_names
test_interrupts_at_every_line_after_a_failure
test_failure_right_after_a_member_of_an_archive_is_opened
test_interrupt_of_a_removal
test_interrupt_between_the_steps_of_a_failure
test_output_folder_that_exists
test_output_folder_inside_a_git_work_tree
test_output_folder_inside_a_linked_work_tree
test_output_folder_that_a_link_puts_in_a_work_tree
test_output_folder_without_a_parent
test_output_folder_that_cannot_be_made
test_interrupt_right_after_the_output_folder_is_made
test_free_space
test_checks_that_need_no_input_come_first
test_repository_with_a_change
test_repository_that_git_cannot_read
test_git_variables_do_not_reach_git
test_command_line
test_a_field_too_many_where_pandas_starts_a_new_piece
""".split()
#: The cases of one spoiled stream that the old script fails.
SPOILED = (
    *("[stderr-stdout-missing]", "[stdout-stderr-missing]"),
    *("[stderr-stdout-takes a part]", "[stderr-stdout-takes a part unseen]"),
)

#: The tests that must fail, and what the old script does instead.
MUST_FAIL = {
    name: Change("it prints its sentence on standard error alone")
    for name in ONE_STREAM
} | {
    "test_interrupts_as_a_command_ends": Change(
        "it prints its sentence on standard error alone",
        # A good run prints none.
        lambda case: case.endswith("[True]"),
    ),
    "test_failure_of_a_real_command": Change(
        "it prints its sentence on standard error alone if both are open",
        # With one of the two closed, it prints the sentence on the other.
        lambda case: "[-" not in case,
    ),
    "test_result_that_cannot_be_printed": Change(
        "it doesn't write on standard output again, so that stays open",
        # It flushes that again, and closes it if the flush fails.
        lambda case: "[flush-" in case,
    ),
    "test_a_spoiled_stream_does_not_touch_the_other": Change(
        "it takes a part of a sentence for the whole, and needs both streams "
        "to be in sys",
        # It copies the sentence if standard error raises an error.
        lambda case: not case.endswith(SPOILED),
    ),
    "test_sentence_after_a_result_that_was_not_flushed": Change(
        "it prints its sentence on standard error alone",
        # Standard output shows nothing at all if every flush fails.
        lambda case: case.endswith("[inf]"),
    ),
    "test_output_that_cannot_be_removed": Change(
        "it says what is still there, and on standard error alone"
    ),
    "test_clean_up_names_what_it_could_not_remove": Change(
        "it names nothing that a look-up doesn't find"
    ),
    "test_clean_up_does_not_name_what_is_not_there": Change(
        "it names whatever a look-up finds",
        lambda case: case.endswith("-False]"),
    ),
    "test_clean_up_that_is_interrupted_and_run_again": Change(
        "it says what is still there, not what may be"
    ),
}


def results(report: Path) -> dict[str, dict[str, str]]:
    """How each case ended, by the function that it belongs to."""
    found: dict[str, dict[str, str]] = collections.defaultdict(dict)
    for case in xml.etree.ElementTree.parse(report).iter("testcase"):
        name = case.get("name")
        bad = [
            part.tag
            for part in case
            if part.tag in ("failure", "error", "skipped")
        ]
        found[name.split("[")[0]][name] = bad[0] if bad else "passed"
    return found


def main() -> int:
    common.print_versions()
    digest = hashlib.sha256(OLD_SCRIPT.read_bytes()).hexdigest()
    print(f"old script SHA-256 {digest}", flush=True)
    top = Path(tempfile.mkdtemp(prefix="donor-first-")).resolve()
    try:
        tree = copy_tree(top / "tree")
        shutil.copyfile(OLD_SCRIPT, tree / "scripts" / common.NAME)
        report = top / "report.xml"
        done = subprocess.run(
            [
                *(sys.executable, "-m", "pytest", "-q", "--tb=line", "-rfE"),
                *("-p", "no:cacheprovider", f"--junitxml={report}"),
                *("--basetemp", str(top / "temporary")),
                str(tree / "tests" / TESTS),
            ],
            cwd=tree,
            env=os.environ
            | {
                "PYTHONPATH": str(common.ROOT / "src"),
                "PYTHONDONTWRITEBYTECODE": "1",
                "HYPOTHESIS_STORAGE_DIRECTORY": str(top / "hypothesis"),
            },
            stdin=subprocess.DEVNULL,
        )
        if done.returncode != 1 or not report.exists():
            print(f"NO RESULT: pytest exit {done.returncode}")
            return 1
        found = results(report)
    finally:
        shutil.rmtree(top, ignore_errors=True)

    wrong = []
    for function, change in MUST_FAIL.items():
        cases = found.pop(function, {})
        failed = [name for name, how in cases.items() if how == "failure"]
        passing = [name for name in cases if change.passes(name)]
        print(f"\n{function}: {len(failed)} of {len(cases)} cases fail")
        print(f"  {len(passing)} should pass; the old script: {change.why}")
        if len(cases) == len(passing):
            wrong.append(f"{function} has no case that should fail")
        for name, how in cases.items():
            if how != ("passed" if name in passing else "failure"):
                wrong.append(f"{name} {how}")
    others = [case for cases in found.values() for case in cases.items()]
    wrong += [f"{name} {how}" for name, how in others if how != "passed"]
    print(f"\n{len(others)} cases of other tests ran")
    print(f"not as they should be: {sorted(wrong) or 'none'}")
    return int(bool(wrong) or not others)


if __name__ == "__main__":
    sys.exit(main())
