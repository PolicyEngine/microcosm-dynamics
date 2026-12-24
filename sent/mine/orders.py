"""Drawn households with the file's rows in other orders."""
import sys

import drawn
import numpy as np

n, bad = int(sys.argv[1]), False
for k in range(3):
    rows = drawn.crowd(n, drawn.SEED + 1000 + k)
    order = np.random.default_rng(k).permutation(len(rows))
    bad |= drawn.compare(rows, drawn.deaths(rows, k), order, f"{n} households, order {k}")[-1]
sys.exit(bad)
