"""Who still uses the claiming step that draws whole ages.

Finished runs keep that step. Everything new uses ``claim_by_month``. The
scan reads names and attributes in the syntax trees of ``src/`` and
``scripts/``, not only import lines, so an alias or a module set that brings
the old step along is found too.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "src/populace_dynamics/"

#: The two old steps, and the module sets that hold them.
OLD_NAMES = frozenset(
    {
        "apply_claiming",
        "assemble_period_modules",
        "build_period_modules",
        "di_aware_claiming",
    }
)
OLD_MODULE = "engine.claiming"

ALLOWED = {
    "cola_track_a/adapters.py": {
        OLD_MODULE,
        "apply_claiming",
        "di_aware_claiming",
    },
    "engine/assembly.py": {"apply_claiming"},
    "cola_track_a/runner.py": {"build_period_modules"},
    "track_a_v2/structural.py": {"build_period_modules"},
    "baselines/track_a.py": {"build_period_modules"},
    "engine/__init__.py": {"assemble_period_modules"},
    "harness/m6_runner.py": {"assemble_period_modules"},
}


def old_step_uses(source: str) -> set[str]:
    """The old names, and the old module, that a source file mentions."""
    found = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Name):
            found |= {node.id} & OLD_NAMES
        elif isinstance(node, ast.Attribute):
            found |= {node.attr} & OLD_NAMES
            if node.attr == "claiming" and (
                getattr(node.value, "id", None) == "engine"
                or getattr(node.value, "attr", None) == "engine"
            ):
                found.add(OLD_MODULE)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.endswith(OLD_MODULE):
                    found.add(OLD_MODULE)
        elif isinstance(node, ast.ImportFrom):
            names = {alias.name for alias in node.names}
            found |= names & OLD_NAMES
            module = node.module or ""
            if module.endswith(OLD_MODULE) or (
                module.split(".")[-1] == "engine" and "claiming" in names
            ):
                found.add(OLD_MODULE)
    return found


def uses_in_tree() -> dict[str, set[str]]:
    uses = {}
    for folder in ("src", "scripts"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            found = old_step_uses(path.read_text(encoding="utf-8"))
            if found:
                name = path.relative_to(ROOT).as_posix()
                uses[name.removeprefix(PACKAGE)] = found
    return uses


def test_only_finished_paths_use_the_old_step():
    uses = uses_in_tree()
    new = {
        name: sorted(found - ALLOWED.get(name, set()))
        for name, found in uses.items()
        if found - ALLOWED.get(name, set())
    }
    assert not new, f"use claim_by_month: {new}"
    # A path that has changed over comes off the list.
    assert uses == ALLOWED


@pytest.mark.parametrize(
    "source",
    [
        "from populace_dynamics.engine import claiming as old",
        "from populace_dynamics.engine.claiming import apply_claiming as x",
        "import populace_dynamics.engine.claiming as old",
        "from .engine.steps import apply_claiming",
        "import populace_dynamics.engine as e\ne.claiming.apply_claiming(1)",
        "from populace_dynamics import engine\nstep = engine.claiming",
        "from populace_dynamics.engine import steps\nf = steps.apply_claiming",
        "from ..cola_track_a import adapters as a\na.build_period_modules()",
        "import populace_dynamics as p\np.engine.assemble_period_modules(1)",
    ],
)
def test_the_scan_sees_every_way_in(source):
    assert old_step_uses(source)


def test_the_scan_leaves_the_table_module_alone():
    source = "from populace_dynamics import claiming\nclaiming.claim_age_pmf"
    assert old_step_uses(source) == set()
