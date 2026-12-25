"""Who still averages pay over years that nobody recorded.

Finished group tables keep that reading. A new table takes
``group_breakdowns/recorded_years.py``, which passes on only years that are
recorded or that a named rule fills. This scan reads names and attributes
in the syntax trees of ``src/`` and ``scripts/``.
"""

from __future__ import annotations

import ast
import functools
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GROUPS = "src/populace_dynamics/group_breakdowns/"
MEASURES = "src/populace_dynamics/estimates/lifetime_measures.py"
NEW = GROUPS + "recorded_years.py"

OLD_AVERAGE_USERS = {
    # The projection tests' tables.
    "_lifetime_side": {GROUPS + "common.py"},
    # The compared run's own and shared average.
    "averages": {GROUPS + "compared_run.py"},
    # The minimum benefit's tables: their careers, and the measures below.
    "lifetime_careers": {GROUPS + "min_benefit.py"},
    "lifetime_payroll_tax_pv_at_62": {
        MEASURES,
        GROUPS + "common.py",
        GROUPS + "min_benefit.py",
        GROUPS + "uniform_cut.py",
    },
    "initial_aime_at_62": {
        MEASURES,
        GROUPS + "common.py",
        GROUPS + "min_benefit.py",
        GROUPS + "uniform_cut.py",
    },
    "report_average_indexed_earnings_22_62": {
        MEASURES,
        GROUPS + "compared_run.py",
        GROUPS + "uniform_cut.py",
    },
}


def _names(tree: ast.AST) -> set[str]:
    """Names used, imported or defined, and attributes."""
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            found.add(node.attr)
        elif isinstance(node, ast.Name):
            found.add(node.id)
        elif isinstance(node, ast.alias):
            found.add(node.name.rsplit(".", 1)[-1])
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            found.add(node.name)
    return found


@functools.cache
def _names_by_file() -> dict[str, set[str]]:
    found = {}
    for base in ("src", "scripts"):
        for path in (ROOT / base).rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            if any(name in text for name in OLD_AVERAGE_USERS):
                found[path.relative_to(ROOT).as_posix()] = _names(
                    ast.parse(text)
                )
    return found


def test_no_new_table_averages_over_years_that_nobody_recorded():
    for name, listed in OLD_AVERAGE_USERS.items():
        users = {
            path for path, names in _names_by_file().items() if name in names
        }
        new = sorted(users - listed - {NEW})
        assert not new, f"{new} use {name}: use recorded_years"
        gone = sorted(listed - users)
        assert not gone, f"{gone} no longer use {name}: take them off"


def test_the_scan_sees_attributes_imports_and_definitions():
    tree = ast.parse(
        "from a import averages as b\nx = common._lifetime_side\n"
        "def lifetime_careers(): pass"
    )
    assert {"averages", "_lifetime_side", "lifetime_careers"} <= _names(tree)
