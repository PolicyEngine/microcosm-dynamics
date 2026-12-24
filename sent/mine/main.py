"""Everything in one go. Usage: main.py HOMES COUPLES FAMILIES"""

import sys
import time
from collections import Counter

import dora
import numpy as np
import ten
from harness import LAW, YEARS, compare, project
from homes import draw_homes
from law_homes import couples
from law_kids import families
from opening import opening
from own_rules import full_age_year, worker_full_age
from planted import FAULTS, HARMLESS, MENDED, changed

SETS = [  # seed, increases, order of rows
    (1, {2024: "2.5", 2025: "2.8", 2026: "3.6"}, None),
    (2, {2024: "2", 2025: "3", 2026: "5"}, 11),
    (3, {2024: "0", 2025: "0", 2026: "0"}, 12),
    (4, {2024: "2.5", 2025: "0", 2026: "8.7"}, 13),
]


def drawn(n, seed, percent, shuffle, steps=None, dying=0.12, verbose=True):
    homes, rng = draw_homes(n, seed)
    left, dead = np.array([p["id"] for home in homes for p in home]), {}
    everybody = len(left)
    for y in YEARS:
        pick = rng.random(len(left)) < dying
        dead[y], left = set(left[pick].tolist()), left[~pick]
    women, men = (set(np.flatnonzero(rng.random(67) < 0.2).tolist()) for _ in "ab")

    def chance(y, a, s):
        return float((y * 7 + a * 13 + (s == "male") * 5 + seed) % 4 == 0)

    done = project(homes, dead, women, men, percent, chance, shuffle=shuffle, **(steps or {}))
    wrong, seen, cells = compare(homes, done, dead, women, men, percent, chance)
    if verbose:
        print(f"seed {seed}: {n} homes, {everybody} people, {cells} cells and changes compared, {len(wrong)} differ")
        for w in wrong[:5]:
            print("   ", w)
    return wrong, seen


def told(since):
    print(f"  ({time.time() - since:.0f} s)", flush=True)


def main(n, pairs, broods):
    since = time.time()
    print("== typed cases")
    print(ten.main(), "of", len(ten.WANT), "differ")
    print("== drawn homes against my own yearly rules")
    all_seen, bad = Counter(), 0
    for seed, percent, shuffle in SETS:
        wrong, seen = drawn(n, seed, percent, shuffle)
        bad += len(wrong)
        all_seen += seen
    print(bad, "differ in all;", {" ".join(k): v for k, v in sorted(all_seen.items())})
    told(since)
    print("== couples against household_benefits, November")
    off, _ = couples(pairs, 7)
    told(since)
    print("== the same with the cut on the excess over a disability benefit only")
    mended = changed("new_widow", *MENDED)
    fixed, _ = couples(pairs, 7, mended, verbose=False)
    print("over 50 cents before:", {k: len(v) for k, v in off.items()}, "after:", {k: len(v) for k, v in fixed.items()})
    print("typed cases with it:")
    ten.main(mended)
    dora.main()
    told(since)
    print("== families with children against household_benefits, November")
    families(broods, 5)
    told(since)
    print("== the first table of 5,000 invented households")
    opening(5000, 9)
    told(since)
    print("== planted faults: how many cells differ in", n // 4, "homes")
    for name, fault in {**FAULTS, "harmless": HARMLESS}.items():
        steps = changed(*fault)
        try:
            wrong, _ = drawn(n // 4, 21, SETS[0][1], None, steps, verbose=False)
            count = len(wrong)
        except ValueError as error:
            count = f"the run stopped: {str(error)[:70]}"
        print(f"  {name}: {count}")
    told(since)


if __name__ == "__main__":
    main(*map(int, sys.argv[1:]))
