"""Empty stand-ins for project modules that this copy doesn't hold.

The taxable maximum uses nothing from them. The family maximum's bend
points, which nothing here checks, are fixed numbers.
"""

import sys
import types
from unittest.mock import MagicMock


def anything(name):
    if name.startswith("__"):
        raise AttributeError(name)
    return MagicMock(name=name)


for name in ("engine.claiming", "engine.steps", "estimates.career",
             "firms.banding", "harness.panel", "track_b.gross_benefits"):
    module = types.ModuleType("populace_dynamics." + name)
    module.__getattr__ = anything
    sys.modules[module.__name__] = module
module.family_maximum_bend_points = lambda year, ssa: (1, 2, 3)
