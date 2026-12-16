"""Shared fixtures for the starting-stock tests, and an import guard.

The guard is a ``sys.meta_path`` finder, installed when this conftest is
imported, that refuses two modules no starting-stock test may load. If
it ever fires, its message names the module that tried the import.

The finder stays in ``sys.meta_path`` for the rest of the pytest
session, so it refuses an import only while this package's or these
tests' code is on the stack. Test modules elsewhere in a full-suite run
import those two modules as before.
"""

from __future__ import annotations

import ast
import importlib.util
import sys
from pathlib import Path

import pytest

#: Modules no starting-stock test may import or load.
BARRED_MODULES = frozenset(
    {
        "populace_dynamics.estimates.adjusted_poverty",
        "populace_dynamics.uniform_cut_track_u.rows",
    }
)

_IMPORT_MACHINERY = ("importlib", "_frozen_importlib")
#: Modules whose code on the stack puts an import under the guard.
_GUARDED_SCOPES = ("populace_dynamics.starting_stock", "tests.starting_stock")


def _in_guarded_scope(name: str) -> bool:
    return any(
        name == scope or name.startswith(scope + ".")
        for scope in _GUARDED_SCOPES
    )


def _guarded_stack() -> bool:
    """Whether code of this package or these tests is on the stack."""
    frame = sys._getframe(2)
    while frame is not None:
        if _in_guarded_scope(frame.f_globals.get("__name__", "")):
            return True
        frame = frame.f_back
    return False


def _importer() -> str:
    """The first module on the stack outside the import machinery."""
    frame = sys._getframe(2)
    while frame is not None:
        name = frame.f_globals.get("__name__", "")
        if name != __name__ and not name.startswith(_IMPORT_MACHINERY):
            return name
        frame = frame.f_back
    return "<unknown>"


class _BarredModuleFinder:
    """Raise ImportError for a barred module before any finder looks."""

    def __init__(self, barred):
        self.barred = barred
        self.attempts = []

    def find_spec(self, fullname, path=None, target=None):
        if fullname in self.barred and _guarded_stack():
            importer = _importer()
            self.attempts.append((fullname, importer))
            raise ImportError(
                f"import guard: {fullname} is barred (imported from "
                f"{importer})"
            )
        return None


GUARD = _BarredModuleFinder(BARRED_MODULES)
sys.meta_path.insert(0, GUARD)


def _in_tree(name, root):
    return name == root or name.startswith(root + ".")


def _take_package(root):
    """Save the whole tree, including parent packages with child attributes."""
    return {
        name: sys.modules.pop(name)
        for name in tuple(sys.modules)
        if _in_tree(name, root)
    }


class _ReplayImports:
    """Block a new external observer before it can retain replay objects."""

    def __init__(self, root):
        self.root = root
        self.unexpected = set()

    def find_spec(self, fullname, path=None, target=None):
        if not _in_tree(fullname, self.root):
            self.unexpected.add(fullname)
            raise ImportError(f"new external import during replay: {fullname}")
        return None


def _import_names(node, parent):
    if isinstance(node, ast.Import):
        return {alias.name for alias in node.names}
    base = importlib.util.resolve_name(
        "." * node.level + (node.module or ""), parent
    )
    return {base} | {f"{base}.{alias.name}" for alias in node.names}


def _check_package_source(name, tree):
    """Check direct uses and aliases introduced by import statements."""
    aliases = {}
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    aliases[alias.asname] = alias.name
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                target = f"{node.module}.{alias.name}"
                assert target != "sys.modules", f"{name} reads sys.modules"
                aliases[alias.asname or alias.name] = target

    def qualified(node):
        if isinstance(node, ast.Name):
            return aliases.get(node.id, node.id)
        if isinstance(node, ast.Attribute):
            return f"{qualified(node.value)}.{node.attr}"
        return ""

    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            assert node in tree.body, f"{name} has a nested import"
        elif isinstance(node, ast.Call):
            assert qualified(node.func) not in {
                "importlib.import_module",
                "builtins.__import__",
                "__import__",
            }, f"{name} calls a dynamic importer"
        elif isinstance(node, ast.Attribute):
            assert (
                qualified(node) != "sys.modules"
            ), f"{name} reads sys.modules"


def _check_sources(modules, package, barred):
    for name, module in modules.items():
        assert name not in barred, f"barred module {name}"
        tree = ast.parse(Path(module.__file__).read_bytes())
        if _in_tree(name, package):
            _check_package_source(name, tree)
        else:
            for node in ast.walk(tree):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    names = _import_names(node, module.__spec__.parent)
                    forbidden = barred.intersection(names)
                    assert not forbidden, f"{name} imports {forbidden}"


def check_imports(package, guard=GUARD):
    """Check imports in three scopes.

    1. Replay the import with a clean root package tree. Reject direct
       and transitive barred attempts, even after a caught ImportError.
    2. In the replayed package's own modules, require module-level
       import statements only. Reject calls to importlib.import_module
       or __import__ and reads of sys.modules.
    3. In other modules replayed under the same root, reject absolute
       or relative imports naming a barred module at any depth.

    Source checks exclude names built at run time, indirect imports
    through an unbarred helper imported locally inside a dependency,
    and code outside the root package.
    """
    root = package.partition(".")[0]
    assert guard in sys.meta_path
    # Warm external dependencies against the normal classes. An extension
    # module may not support unloading or a second initialization.
    before = sys.modules.copy()
    try:
        importlib.import_module(package)
        assert not guard.attempts
    finally:
        sys.modules.update(before)
    # Keep any normally loaded local classes alongside their observers.
    before = sys.modules.copy()
    replay = _ReplayImports(root)
    _take_package(root)
    sys.meta_path.insert(0, replay)
    try:
        importlib.import_module(package)
        assert not guard.attempts
        assert (
            not replay.unexpected
        ), f"new external imports: {replay.unexpected}"
        assert guard.barred.isdisjoint(sys.modules)
    finally:
        sys.meta_path.remove(replay)
        modules = _take_package(root)
        sys.modules.update(before)
    _check_sources(modules, package, guard.barred)


@pytest.fixture(scope="session")
def invented_ssa_parameters():
    """INVENTED parameters with the shape of ``SSAParameters``.

    Every value is invented for these tests and stands for no year's
    law: a full-retirement-age schedule by birth year, the two early
    reduction rates and their bracket, and delayed credits by birth
    year. No checkout is read.
    """
    from populace_dynamics.ss.params import SSAParameters

    return SSAParameters(
        nawi={},
        wage_base={},
        pia_factors=(0.85, 0.30, 0.12),
        fra_months_by_birth_year=[(1900, 774), (1940, 786), (1958, 798)],
        early_monthly_rates=(0.006, 0.004),
        early_first_bracket_months=30,
        pe_us_revision="INVENTED",
        delayed_credit_by_birth_year=[(1900, 0.04), (1942, 0.07)],
        max_delayed_months=48,
    )
