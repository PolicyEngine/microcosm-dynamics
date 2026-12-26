"""What do pandas and both states of the module make of a NUL in a key?"""
import importlib.util
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, "tests/open_population")
import test_own_children as c
from populace_dynamics.open_population import own_children as new

spec = importlib.util.spec_from_file_location("old_own", "old/src/populace_dynamics/open_population/own_children.py")
old = importlib.util.module_from_spec(spec)
sys.modules["old_own"] = old
spec.loader.exec_module(old)
print("pandas", pd.__version__, "numpy", np.__version__)
for pair in (["Y", "Y\0"], ["Y\0", "Y"], ["Y", "Y\0x"], ["Y", "\0Y"]):
    held = np.array(pair, dtype=object)
    other = np.array(pair[:1], dtype=object)
    print([ascii(p) for p in pair], "factorize", pd.factorize(held)[0].tolist(), "Series", pd.factorize(pd.Series(pair))[0].tolist(),
          "duplicated", pd.DataFrame({"a": [0, 0], "b": held}, copy=False).duplicated().tolist(),
          "MultiIndex", pd.MultiIndex.from_arrays([held, [0, 0]]).has_duplicates,
          "lookup", pd.MultiIndex.from_arrays([other, [0]]).get_indexer(pd.MultiIndex.from_arrays([held, [0, 0]])).tolist())


def run(module, persons, ages):
    rule = module.OwnChildrenRule(module.CoupleChildren.RECORDED_PARENT_ONLY, c.SOURCE, 49)
    try:
        return module.count_own_children(persons, ages, rule).people["own_children"].tolist()
    except Exception as error:
        return f"{type(error).__name__}: {str(error)[:80]}"


# By hand: 1, 0 in the first home and 2, 0, 0 in the second.
p, a = c.people_of("Y0 R F30 1 Y1 C F3 1 Z0 R F40 1 Z1 C F9 1 Z2 C F8 1")
for dtype in (object, "str", "string"):
    for order in ([0, 1, 2, 3, 4], [4, 3, 2, 1, 0], [2, 0, 3, 1, 4]):
        q = p.assign(household=pd.Series(["Y", "Y", "Y\0", "Y\0", "Y\0"], dtype=object).astype(dtype)).iloc[order]
        print("two homes", dtype, order, "last reviewed", run(old, q, a[order]), "now", run(new, q, a[order]))
        texts = p.assign(person_number=pd.Series(["0", "0\0", "0", "1", "1\0"], dtype=object).astype(dtype)).iloc[order]
        print("  numbers", "last reviewed", run(old, texts, a[order]), "now", run(new, texts, a[order]))
