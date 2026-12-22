"""Run the new tests against the script as it was before the change.

The old script lies beside this file, as ``old_script.py.txt``. It goes into a
copy of the tree in the place of the new one. Each test below is about
something that the old script doesn't do, so every case of it must fail. Every
other test must pass. The exit code is 0 only if both hold.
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
from pathlib import Path

import fails_common as common
from fails_mutants import TESTS, copy_tree

OLD_SCRIPT = common.HERE.parent / "old_script.py.txt"

#: The tests that must fail, and what the old script does instead.
MUST_FAIL = {
    "test_folder_that_refuses_its_first_file": (
        "it first writes to the folder once every row has been read"
    ),
    "test_all_that_a_good_run_does_to_files_in_order": (
        "it doesn't try the folder"
    ),
    "test_interrupts_at_every_line_after_a_failure": (
        "a second interrupt before the clean-up is guarded leaves the run"
    ),
    "test_interrupts_as_a_command_ends": (
        "an interrupt after the clean-up, or of the result, still counts"
    ),
    "test_who_handles_an_interrupt": (
        "Python's own handler stays in place during the run"
    ),
    "test_failure_right_after_a_member_of_an_archive_is_opened": (
        "it reports the error that zipfile raises in place of the first one"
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
    for function, why in MUST_FAIL.items():
        cases = found.pop(function, {})
        failed = [name for name, how in cases.items() if how == "failure"]
        print(f"\n{function}: {len(failed)} of {len(cases)} cases fail")
        print(f"  the old script: {why}")
        if not cases:
            wrong.append(f"{function} has no case")
        wrong += [f"{name} {cases[name]}" for name in cases.keys() - failed]
    others = [case for cases in found.values() for case in cases.items()]
    wrong += [f"{name} {how}" for name, how in others if how != "passed"]
    print(f"\n{len(others)} cases of other tests ran")
    print(f"not as they should be: {sorted(wrong) or 'none'}")
    return int(bool(wrong) or not others)


if __name__ == "__main__":
    sys.exit(main())
