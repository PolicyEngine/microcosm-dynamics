"""The money by a second program and by household_benefits.

Usage: all.py HOMES COUPLES. The last part takes the modules from before the
change, and there the differences have to come back.
"""

import importlib.util
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np
import ten
from harness import YEARS, compare, project
from homes import draw_homes, person
from law_homes import RISES, F, claim, couples, disability, pia_in, widow_by_law
from own_rules import start, survivor_full_age

SETS = [  # seed, increases, order of rows
    (41, {2024: "2.5", 2025: "2.8", 2026: "3.6"}, None),
    (42, {2024: "2", 2025: "3", 2026: "5"}, 11),
    (43, {2024: "0", 2025: "0", 2026: "0"}, 12),
    (44, {2024: "2.5", 2025: "0", 2026: "8.7"}, 13),
]


def drawn(n, seed, percent, shuffle, **steps):
    homes, rng = draw_homes(n, seed)
    left, dead = np.array([p["id"] for home in homes for p in home]), {}
    everybody = len(left)
    for y in YEARS:
        pick = rng.random(len(left)) < 0.12
        dead[y], left = set(left[pick].tolist()), left[~pick]
    women, men = (set(np.flatnonzero(rng.random(67) < 0.2).tolist()) for _ in "ab")

    def chance(y, a, s):
        return float((y * 7 + a * 13 + (s == "male") * 5 + seed) % 4 == 0)

    done = project(homes, dead, women, men, percent, chance, shuffle=shuffle, **steps)
    wrong, seen, cells = compare(homes, done, dead, women, men, percent, chance)
    # The reasons alone can differ where two events end one amount.
    money = [w for w in wrong if not (w[2] == "change" and w[3] and w[4] and w[3][2] == w[4][2] == 0)]
    again = 0
    for y in (2026, 2027):
        last = done.tables[y - 1].set_index("person_id")["survivor_outcome"]
        rows = done.changes[y]
        rows = rows[(rows["kind"] == "survivors") & (rows["reason"] == "own_ended")]
        again += int(last.reindex(rows["person_id"]).eq("started").sum())
    print(f"seed {seed}: {n} homes, {everybody} people, {cells} cells and changes, {len(money)} differ, "
          f"{len(wrong) - len(money)} in the reason alone; {again} benefits worked out again", flush=True)
    for w in money[:4]:
        print("   ", w)
    return money, seen


def recoveries(n, seed, **steps):
    """He dies in 2025; her own disability benefit ends in 2026 or 2027."""
    rng = np.random.default_rng(seed)
    homes = []
    for k in range(1, n + 1):
        h = person(2 * k, k, 2024 - int(rng.integers(62, 90)), "male", "married")
        w = person(2 * k + 1, k, 2024 - int(rng.integers(58, 63)), "female", "married")
        h["spouse"], w["spouse"] = w["id"], h["id"]
        full = F(int(rng.integers(900, 3800)))
        claim(rng, h, full)
        disability(w, full * F(int(rng.integers(10, 99)), 100))
        homes.append(start([h, w]))
    ages = {60, 61, 64}
    done = project(homes, {2025: {h["id"] for h, _ in homes}}, ages, set(), RISES, lambda *_: 0.0, **steps)
    count, most, over, under = 0, 0.0, 0, 0
    rows = {y: done.tables[y].set_index("person_id").to_dict("index") for y in YEARS}
    for h, w in homes:
        ended = next((y for y in YEARS if y - 1 - w["born"] in ages), None)
        if ended is None or ended == 2025:
            continue
        # Whoever had nothing on top while her own was paid files when it ends.
        first = max(2025, w["born"] + 60)
        paid = first < ended and widow_by_law(h, w, first, first - w["born"]) > 0
        at = (first if paid else ended) - w["born"]
        if at < 60:
            continue
        for y in range(ended, 2028):
            whole = pia_in(h["full"], y) * max(F(1), h["factor"])
            fra = survivor_full_age(w["born"])
            law = whole * (1 - F(285, 1000) * max(0, fra - 12 * at) / (fra - 720))
            if h["factor"] < 1:
                law = min(law, pia_in(h["full"], y) * max(h["factor"], F(825, 1000)))
            gap = rows[y][w["id"]]["monthly_survivors"] - float(law)
            count += 1
            over, under = over + (gap > 0.5), under + (gap < -0.5)
            most = max(most, abs(gap))
    print(f"  {count} rows after a recovery: {over} over, {under} under, largest gap {most:.2f}")
    return over + under


def before(name):
    """A module as it was before the change."""
    path = Path(__file__).resolve().parents[1] / f"before/{name}.py"
    spec = importlib.util.spec_from_file_location(f"before_{name}", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def main(n, pairs):
    since, bad = time.time(), 0
    print("== typed cases (111 and 120 stand in the printed list)")
    bad += ten.main() != 2
    print("== drawn homes against a second program")
    seen = Counter()
    for seed, percent, shuffle in SETS:
        wrong, found = drawn(n, seed, percent, shuffle)
        bad += len(wrong)
        seen += found
    print({" ".join(k): v for k, v in sorted(seen.items())})
    print("== couples against household_benefits, November")
    off, _ = couples(pairs, 17)
    bad += sum(map(len, off.values()))
    print("== an own disability benefit that ends, by the law")
    bad += recoveries(pairs, 5)
    print(f"({time.time() - since:.0f} s) == the same with the modules from before")
    old = {"pay": before("in_payment").pay, "new_widow": before("widowing").new_widow}
    back = [len(drawn(n // 4, 41, SETS[0][1], None, **old)[0])]
    back.append(sum(map(len, couples(pairs // 2, 17, old, verbose=False)[0].values())))
    back.append(recoveries(pairs // 2, 5, **old))
    print("differences then:", back)
    bad += not all(back)
    print(f"=== the money: {'DIFFERENCES' if bad else 'good'}, {time.time() - since:.0f} s")
    return bool(bad)


if __name__ == "__main__":
    sys.exit(main(*map(int, sys.argv[1:])))
