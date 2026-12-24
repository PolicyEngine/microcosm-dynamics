"""What moved between the unchanged program and the repaired one."""

import pickle
import sys
from collections import Counter
from pathlib import Path

import numpy as np

old, new = (pickle.loads(Path(p).read_bytes()) for p in sys.argv[1:3])
assert old.keys() == new.keys()


def differs(a, b):
    return ~((a == b) | (a.isna() & b.isna())).to_numpy(bool)


for name in old:
    a, b = old[name], new[name]
    print(name, "pool", a["pool"].equals(b["pool"]), "people", a["frame"].equals(b["frame"]))
    for option in ("main", "ALL_AGES", "OWN_ONLY"):
        x, y = a[option], b[option]
        assert x.person_id.equals(y.person_id)
        cases = [c for c in x if x[c].dtype == bool]
        change = {c: differs(x[c], y[c]) for c in cases}
        five_six = change["spouse unknown or without a career"] | change["spouse year missing"]
        seven = change["spouse record disagrees"]
        eight = change["wage index missing"]
        shared = differs(x.shared, y.shared)
        others = [c for c in cases[:4] if change[c].any()]
        print(
            f"  {option:9} own moved {int(differs(x.own, y.own).sum())}, ages moved",
            f"{int((x.n_ages_covered != y.n_ages_covered).sum())}, shared moved",
            f"{int(shared.sum())}, cases 5 or 6 {int(five_six.sum())}, case 7",
            f"{int(seven.sum())}, case 8 {int(eight.sum())}, cases 1 to 4 {others},",
            f"shared moved with no case moved {int((shared & ~five_six & ~seven & ~eight).sum())}",
        )
