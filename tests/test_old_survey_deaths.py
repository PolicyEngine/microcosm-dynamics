"""Who still counts the whole interview year as time at risk.

Finished fits, floors and gate runs keep that count, because their numbers
are published. A new fit takes ``survey_exposure`` instead. The scan reads
names and attributes in the syntax trees of ``src/`` and ``scripts/``, and
finds a file that names one of the functions in ``OLD_USERS``. It doesn't
find a file that takes the old count under another name.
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
    # It hands the slices of build_exposure_slices on to the fit.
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


def _old_names(text: str) -> set[str]:
    """The old counting functions that a source text names."""
    if not any(name in text for name in OLD_USERS):
        return set()
    return _names(ast.parse(text)) & set(OLD_USERS)


def _users(name: str) -> set[str]:
    users = set()
    for base in ("src", "scripts"):
        for path in (ROOT / base).rglob("*.py"):
            if name in _old_names(path.read_text(encoding="utf-8")):
                users.add(path.relative_to(ROOT).as_posix())
    return users


@pytest.mark.parametrize("name", sorted(OLD_USERS))
def test_no_new_fit_takes_the_old_count(name):
    users = _users(name)
    new = sorted(users - OLD_USERS[name])
    assert not new, f"{new} use {name}: use the exact days (survey_exposure)"
    gone = sorted(OLD_USERS[name] - users)
    assert not gone, f"{gone} no longer use {name}: take them off the list"


@pytest.mark.parametrize(
    "name",
    [
        "build_exposure_slices",
        "mortality_exposure_adapter",
        "mortality_slices",
    ],
)
def test_the_scan_sees_attributes_names_and_imports(name):
    for text in (
        f"from a import {name} as m",
        f"v1.{name}(demo)",
        f"{name}(demo)",
        f"def {name}(demo): ...",
    ):
        assert _old_names(text) == {name}
    assert _old_names(f"'{name}'") == set()
