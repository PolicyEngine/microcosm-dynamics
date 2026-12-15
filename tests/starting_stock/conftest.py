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

import importlib
import sys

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


def _take_package(root):
    """Save the whole tree, including parent packages with child attributes."""
    return {
        name: sys.modules.pop(name)
        for name in tuple(sys.modules)
        if name == root or name.startswith(root + ".")
    }


def check_imports(package, guard=GUARD):
    """Replay local dependencies even if another test already loaded them."""
    root = package.partition(".")[0]
    saved = _take_package(root)
    try:
        assert guard in sys.meta_path
        importlib.import_module(package)
        # Also catch optional imports whose ImportError was swallowed.
        assert not guard.attempts
        assert guard.barred.isdisjoint(sys.modules)
    finally:
        _take_package(root)
        sys.modules.update(saved)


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
