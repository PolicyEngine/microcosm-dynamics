"""How long the step that withholds shares takes when many lines rest on 100 people or more."""
import sys, time
from types import SimpleNamespace as NS
import numpy as np
from cutlib import cr, LEFT
rng = np.random.default_rng([24, 7]); limit = float(sys.argv[2])
def lines(apart, n=3000):
    """The program's own lines for one table: missing race, schooling, work, own pay, shared pay with its cases, and OWN_ONLY."""
    big = 150 / n
    m = {i: np.zeros(n, bool) for i in range(1, 9)}
    if apart:   # everybody meets one case at most
        place = rng.permutation(n) // 150
        for i in range(1, 8): m[i] = place == i
        others = [place == 8, place == 9, place == 10]
    else:
        for i in range(1, 8): m[i] = rng.random(n) < 2 * big
        for i in range(3, 8): m[i] &= ~(m[1] | m[2])
        others = [rng.random(n) < 2 * big for _ in range(3)]
    U = np.logical_or.reduce([*m.values()]); own = m[1] | m[2] | m[4] | m[7]
    groups = [(g, cr.MAIN, {LEFT: o}) for g, o in zip(("boomers_race", cr.EDUCATION, cr.LABOR), others)]
    groups += [(cr.OWN, cr.MAIN, {LEFT: m[1]}), (cr.COUPLE, cr.MAIN, {**{cr.CASES[i - 1]: m[i] for i in m}, LEFT: U}),
               (cr.COUPLE, cr.OWN_ONLY, {**{cr.CASES[i - 1]: m[i] if i in (1, 2, 4, 7) else 0 * m[i] > 0 for i in m}, LEFT: own})]
    return [NS(group=g, option=o, lines=l) for g, o, l in groups]
for apart in (False, True):
    for keep in range(1, 7):
        blocks = lines(apart)
        blocks = blocks[-keep:]
        t = time.time(); gone = cr._withhold(blocks, NS(recipients=(np.ones(3000, bool),))); t = time.time() - t
        print("cases apart" if apart else "cases at random", "last", keep, "groups", f"{t:.1f} s", len(gone), "withheld", flush=True)
        if t > limit: break
