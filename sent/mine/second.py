"""New seeds, and widow(er)s whose own disability benefit ends."""

import sys

import numpy as np
from harness import YEARS, project
from homes import person
from law_homes import RISES, claim, disability, pia_in, widow_by_law, F
from main import SETS, drawn
from own_rules import start, survivor_full_age
from planted import MENDED, RECOVERY, changed


def recoveries(n, seed, steps=None):
    """He dies in 2025; her own disability benefit ends in 2026 or 2027."""
    rng = np.random.default_rng(seed)
    homes = []
    for k in range(1, n + 1):
        h = person(2 * k, k, 2024 - int(rng.integers(62, 90)), "male", "married")
        w = person(2 * k + 1, k, 2024 - int(rng.integers(59, 63)), "female", "married")
        h["spouse"], w["spouse"] = w["id"], h["id"]
        full = F(int(rng.integers(900, 3800)))
        claim(rng, h, full)
        disability(w, full * F(int(rng.integers(10, 99)), 100))
        homes.append(start([h, w]))
    ages = {61, 64}
    done = project(homes, {2025: {h["id"] for h, _ in homes}}, ages, set(), RISES, lambda *_: 0.0, **(steps or {}))
    count = off = 0
    most, over, under = 0.0, 0, 0
    rows = {y: done.tables[y].set_index("person_id").to_dict("index") for y in YEARS}
    for h, w in homes:
        ended = next((y for y in YEARS if y - 1 - w["born"] in ages), None)
        if ended is None or ended == 2025:
            continue
        for y in range(ended, 2028):
            whole = pia_in(h["full"], y) * max(F(1), h["factor"])
            # Who had nothing on top while her own was paid files when it ends.
            began = 2025 if widow_by_law(h, w, 2025, 2025 - w["born"]) > 0 else ended
            fra, at = survivor_full_age(w["born"]), max(60, began - w["born"])
            law = whole * (1 - F(285, 1000) * max(0, fra - 12 * at) / (fra - 720))
            if h["factor"] < 1:
                law = min(law, pia_in(h["full"], y) * max(h["factor"], F(825, 1000)))
            gap = rows[y][w["id"]]["monthly_survivors"] - float(law)
            count += 1
            over, under = over + (gap > 0.5), under + (gap < -0.5)
            most = max(most, abs(gap))
    print(f"  {count} rows after the recovery: {over} over, {under} under, largest gap {most:.2f}")


if __name__ == "__main__":
    n, pairs = int(sys.argv[1]), int(sys.argv[2])
    for seed, (_, percent, shuffle) in zip((31, 32, 33, 34), SETS):
        drawn(n, seed, percent, shuffle)
    widow, pay = changed("new_widow", *MENDED), changed("pay", *RECOVERY)
    for name, steps in {"as it is": {}, "cut on the excess": widow, "and at the recovery": widow | pay}.items():
        print(name)
        recoveries(pairs, 3, steps)
