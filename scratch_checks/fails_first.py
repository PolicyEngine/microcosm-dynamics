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


#: The tests that must fail, and what the old script does instead.
MUST_FAIL = {
    "test_failed_run_on_a_stream_that_exits": Change(
        "it lets SystemExit(0) from a stream through, and so ends well"
    ),
    "test_result_on_a_stream_that_exits": Change(
        "it lets SystemExit(0) from standard output end it in silence"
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
