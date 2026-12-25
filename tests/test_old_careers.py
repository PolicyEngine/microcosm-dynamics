"""Who still reads careers in which an unknown year is zero pay.

Finished runs keep that reading, because their numbers are published. A new
reader of pay takes ``career_coverage`` instead, which keeps unknown years
unknown. This scan reads names and attributes in the syntax trees of
``src/`` and ``scripts/``, so a reader that never imports the old modules
by name is found too.
"""

from __future__ import annotations

import ast
import functools
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "src/populace_dynamics/"
NEW = PACKAGE + "career_coverage.py"

#: Readers of ``TrackACohort.careers`` (zeros where nobody recorded pay)
#: and of the cohort careers behind it.
OLD_CAREER_READERS = {
    # The 2010 family.
    PACKAGE + "baselines/track_a.py",
    PACKAGE + "cola_track_a/benefits.py",
    PACKAGE + "cola_track_a/opening.py",
    PACKAGE + "cola_track_a/runner.py",
    PACKAGE + "track_a_v2/histories.py",
    "scripts/track_a_v2_dry_run.py",
    "scripts/track_c_aime_agreement.py",
    # The group tables.
    PACKAGE + "group_breakdowns/common.py",
    PACKAGE + "group_breakdowns/compared_run.py",
    # The cohort that carries the marks, its fill candidate and its scale.
    PACKAGE + "cohorts/psid2010.py",
    PACKAGE + "cohorts/psid2010_epuf_fill.py",
    "scripts/build_epuf_fill_psid_scale.py",
}
#: ``.careers`` of another object, which never was a 2010 cohort: the
#: invented joined run's book, and sets of person numbers.
OTHER_CAREERS = {
    "scripts/joined_run_invented/book.py",
    "scripts/joined_run_invented/price.py",
    "scripts/replication_caregiver.py",
    "scripts/replication_mermin_rows.py",
    "scripts/replication_r7_sharing.py",
}
BUILD_CAREER_USERS = {
    PACKAGE + "cohorts/psid2010.py",
    PACKAGE + "estimates/__init__.py",
    PACKAGE + "estimates/career.py",
}
REVENUE_LEDGER_USERS = {
    PACKAGE + "estimates/ledgers.py",
    PACKAGE + "estimates/preparation.py",
}


def _names(tree: ast.AST) -> set[str]:
    """Names used, imported or defined, and attributes as ``.name``."""
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            found |= {node.attr, "." + node.attr}
        elif isinstance(node, ast.Name):
            found.add(node.id)
        elif isinstance(node, ast.alias):
            found.add(node.name.rsplit(".", 1)[-1])
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            found.add(node.name)
    return found


@functools.cache
def _names_by_file() -> dict[str, set[str]]:
    """One pass over the sources for all tests of this file."""
    return {
        path.relative_to(ROOT).as_posix(): _names(
            ast.parse(path.read_text(encoding="utf-8"))
        )
        for base in ("src", "scripts")
        for path in (ROOT / base).rglob("*.py")
    }


def _users(name: str) -> set[str]:
    return {path for path, names in _names_by_file().items() if name in names}


def _check(name: str, listed: set[str]) -> None:
    users = _users(name)
    new = sorted(users - listed - {NEW})
    assert not new, f"{new} read {name}: use career_coverage"
    gone = sorted(listed - users)
    assert not gone, f"{gone} no longer read {name}: take them off the list"


def test_no_new_reader_of_careers_with_zeros_for_unknown_years():
    _check(".careers", OLD_CAREER_READERS | OTHER_CAREERS)


def test_no_new_user_of_the_old_career_builder():
    _check("build_career", BUILD_CAREER_USERS)


def test_no_new_user_of_the_old_payroll_ledger():
    _check("build_revenue_ledger", REVENUE_LEDGER_USERS)


def test_the_scan_sees_attributes_names_and_imports():
    tree = ast.parse(
        "from a import build_career as b\nx = cohort.careers\nbuild_revenue()"
    )
    assert {"build_career", ".careers", "build_revenue"} <= _names(tree)
    assert ".careers" not in _names(ast.parse("careers = {}"))
