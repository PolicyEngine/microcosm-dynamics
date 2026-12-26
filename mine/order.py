"""What moves when the same rows come in another order, and by how much."""
import sys
import numpy as np
from tests.group_breakdowns import test_respondents as t

def leaves(a, b, path=()):
    if isinstance(a, dict):
        for k in a:
            yield from leaves(a[k], b[k], (*path, k))
    elif isinstance(a, (list, tuple)):
        for x, y in zip(a, b, strict=True):
            yield from leaves(x, y, path)
    elif a != b:
        size = abs(a - b) / max(abs(a), abs(b)) if isinstance(a, float) else None
        yield path[-2:], type(a).__name__, size

for sevenths in (False, True):
    for copied in (False, True):
        worst = {}
        for seed in range(6):
            frame = t.people(["female"] * 50 + ["male"] * 49, seed)
            if sevenths:
                frame["weight"] /= 7
            if copied:
                frame = t.with_copies(frame, share_weight=True)
            mixed = frame.sample(frac=1, random_state=seed)
            for a, b in zip(t._all_tables(frame), t._all_tables(mixed), strict=True):
                for path, kind, size in leaves(a, b):
                    key = ("/".join(path), kind)
                    worst[key] = max(worst.get(key, 0), size or 0)
        print("sevenths" if sevenths else "whole", "copied" if copied else "plain", worst)
