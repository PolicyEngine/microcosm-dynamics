"""Placeholders for the package's modules that this small copy doesn't hold."""
import importlib.abc
import importlib.machinery
import sys
from unittest.mock import MagicMock

MADE = []


class Placeholders(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def find_spec(self, name, path=None, target=None):
        if not name.startswith("populace_dynamics."):
            return None
        return importlib.machinery.ModuleSpec(name, self, is_package=True)

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        MADE.append(module.__name__)

        def missing(name):
            if name.startswith("__"):
                raise AttributeError(name)
            return MagicMock(name=name)

        module.__getattr__ = missing


sys.meta_path.append(Placeholders())
