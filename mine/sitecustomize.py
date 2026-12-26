"""Empty stand-ins for project modules that this copy doesn't hold.

The finder comes last, so every module that is here is the real one. The
taxable maximum uses nothing from the stand-ins. The family maximum's bend
points, which nothing here checks, are fixed numbers.
"""

import importlib.abc
import importlib.machinery
import sys
from unittest.mock import MagicMock

FAKED = []


def anything(name):
    if name.startswith("__"):
        raise AttributeError(name)
    return MagicMock(name=name)


class Fake(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def find_spec(self, name, path=None, target=None):
        if name.startswith("populace_dynamics."):
            return importlib.machinery.ModuleSpec(name, self, is_package=True)

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        FAKED.append(module.__name__)
        module.__getattr__ = anything


class Family(Fake):
    def find_spec(self, name, path=None, target=None):
        if name == "populace_dynamics.track_b.gross_benefits":
            return importlib.machinery.ModuleSpec(name, self)

    def exec_module(self, module):
        super().exec_module(module)
        module.family_maximum_bend_points = lambda year, ssa: (1, 2, 3)


sys.meta_path.insert(0, Family())
sys.meta_path.append(Fake())
