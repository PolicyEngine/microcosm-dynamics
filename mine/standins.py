"""Empty stand-ins for the project's modules that this copy doesn't hold.

The score needs none of them.  ``engine.steps`` names them when it is loaded.
"""
import importlib.machinery
import sys
from unittest.mock import MagicMock

STOOD_IN = []


class Finder:
    def find_spec(self, name, path=None, target=None):
        if not name.startswith("populace_dynamics."):
            return None
        STOOD_IN.append(name)
        return importlib.machinery.ModuleSpec(name, self, is_package=True)

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        def give(name):
            if name.startswith("__"):
                raise AttributeError(name)
            if name == "ASFR_AGE_BANDS":
                return ((15, 49),)
            return MagicMock(name=name)

        module.__getattr__ = give


sys.meta_path.append(Finder())


def pytest_terminal_summary(terminalreporter):
    terminalreporter.write_line(f"{len(STOOD_IN)} stand-ins: {STOOD_IN}")
