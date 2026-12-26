"""Stand-ins for project modules that this small copy doesn't hold.

They serve names at import time only; a test that used one would fail.
"""

import importlib.abc
import importlib.machinery
import sys
import types


class _Meta(type):
    def __getattr__(cls, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return _make(name)


INVENTED = {"ASFR_AGE_BANDS": ((15, 49),), "SEXES": ("female", "male")}


def _make(name):
    return INVENTED.get(name) or _Meta(name, (), {})


class _Module(types.ModuleType):
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return _make(name)


E = "populace_dynamics.engine."
UNUSED = {E + n for n in ("assembly", "composition", "disability", "refit")}


class _Finder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def __init__(self, wanted):
        self.wanted = wanted

    def find_spec(self, name, path=None, target=None):
        if self.wanted(name):
            return importlib.machinery.ModuleSpec(name, self, is_package=True)
        return None

    def create_module(self, spec):
        return _Module(spec.name)

    def exec_module(self, module):
        pass


sys.meta_path.insert(0, _Finder(UNUSED.__contains__))
sys.meta_path.append(_Finder(lambda n: n.startswith("populace_dynamics.")))
