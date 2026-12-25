"""Who still counts the whole interview year as time at risk.

Finished fits, floors and gate runs keep that count, because their numbers
are published. A new fit takes ``survey_exposure`` instead. This scan reads
names and attributes in the syntax trees of ``src/`` and ``scripts/``. It
finds files that name one of the three functions. A fit that takes finished
slices from another file isn't found.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

OLD_USERS = {
    "build_exposure_slices": {
        "scripts/build_mortality_floors.py",
        "scripts/registered_m6_inputs.py",
        "scripts/run_gate2_candidate1.py",
        "scripts/run_gate2_candidate2.py",
        "scripts/run_gate2_candidate3.py",
        "scripts/run_gate2_candidate4.py",
    },
    # Hands the slices of build_exposure_slices on to the fit.
    "mortality_exposure_adapter": {
        "scripts/registered_m6_candidate2_inputs.py",
        "scripts/registered_m6_inputs.py",
    },
    "mortality_slices": {
        "src/populace_dynamics/harness/m6_cells.py",
        "src/populace_dynamics/harness/m6_inputs.py",
        "scripts/build_m6_holdout_floors.py",
        "scripts/build_m6_holdout_floors_v2.py",
        "scripts/build_m6_holdout_floors_v3.py",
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


def _users(name: str) -> set[str]:
    users = set()
    for base in ("src", "scripts"):
        for path in (ROOT / base).rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            if name in text and name in _names(ast.parse(text)):
                users.add(path.relative_to(ROOT).as_posix())
    return users


@pytest.mark.parametrize("name", sorted(OLD_USERS))
def test_no_new_fit_takes_the_old_count(name):
    users = _users(name)
    new = sorted(users - OLD_USERS[name])
    assert not new, f"{new} use {name}: use the exact days (survey_exposure)"
    gone = sorted(OLD_USERS[name] - users)
    assert not gone, f"{gone} no longer use {name}: take them off the list"


def test_the_scan_sees_attributes_names_and_imports():
    for text in (
        "from a import mortality_slices as m",
        "v1.mortality_slices(demo)",
        "mortality_slices(demo)",
    ):
        assert "mortality_slices" in _names(ast.parse(text))
    assert "mortality_slices" not in _names(ast.parse("'mortality_slices'"))
