"""Import guard for the PSID reader tests.

PSID use follows the project's data-access record.

A ``sys.meta_path`` finder, installed when this conftest is imported,
refuses two modules by name: nothing these tests run may import them.
A refusal names the importing module.
"""

from __future__ import annotations

import importlib.abc
import sys

import pytest

BARRED_MODULES = frozenset(
    {
        "populace_dynamics.estimates.adjusted_poverty",
        "populace_dynamics.uniform_cut_track_u.rows",
    }
)


def _importer() -> str:
    frame = sys._getframe(1)
    while frame is not None:
        name = frame.f_globals.get("__name__", "")
        if name and name != __name__ and "importlib" not in name:
            return name
        frame = frame.f_back
    return "unknown"


class BarredModuleFinder(importlib.abc.MetaPathFinder):
    """Raise ``ImportError`` for the barred modules; defer otherwise."""

    def find_spec(self, fullname, path=None, target=None):
        if fullname in BARRED_MODULES:
            raise ImportError(
                f"barred import of {fullname}, from {_importer()}"
            )
        return None


if not any(type(f).__name__ == "BarredModuleFinder" for f in sys.meta_path):
    sys.meta_path.insert(0, BarredModuleFinder())


@pytest.fixture(scope="session")
def barred_modules() -> frozenset[str]:
    """The module names the guard refuses."""

    return BARRED_MODULES
