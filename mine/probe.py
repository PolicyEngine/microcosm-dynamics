"""Try the taxable maximum against a separate calculation in whole cents."""
import copy
import random
from collections import defaultdict
from types import MappingProxyType

import standin
from populace_dynamics.baselines.base import with_projected_bases
from populace_dynamics.benefit_parameter_path import ParameterPathRefusal
from populace_dynamics.estimates.parameters import COLASeries
from tests.baselines.test_baseline_invariants import invented_base_params
import dataclasses

LIST = {y: 100.0 * b for y, b in standin.BASES.items()}
WAGES = {y: a for y, a in standin.TRUSTEES.items()}
RATES = {y: round(p / 100, 10) for y, p in standin.RISES.items()}


def params(bases=LIST):
    return dataclasses.replace(invented_base_params(), wage_base=dict(bases))


def run(wages=WAGES, rates=RATES, bases=LIST):
    return with_projected_bases(
        params(bases), wages, COLASeries(rates, {}), revision_suffix="x")


def by_hand(wages, rates, last):
    """Whole numbers only: cents and hundredths of a percent."""
    out, base = {}, 184_500
    for y in range(2027, last + 1):
        cents = round(wages[y - 2] * 100)
        if rates[y - 1] > 0:
            top, bottom = 60_600 * cents, 2_293_542 * 300
            base = max(base, 300 * ((2 * top + bottom) // (2 * bottom)))
        out[y] = base
    return out


def said(call):
    try:
        got = call()
    except Exception as e:
        return f"{type(e).__name__}: {e}"[:150]
    return [got.wage_base_for(y) for y in (2025, 2026, 2027, 2028)]


rng, wrong = random.Random(779), 0
for n in range(400):
    last = rng.choice([2027, 2031, 2060, 2100, 2110])
    wages, level = dict(WAGES), 69_846.57
    rates = dict(RATES)
    for y in range(2025, last + 1):
        level = round(level * rng.uniform(0.93, 1.09), 2)
        wages[y] = level
        rates[y + 1] = rng.choice([0.0, 0, 0.001, 0.028, 0.143])
    wages = {y: a for y, a in wages.items() if y <= last}
    items = list(wages.items()), list(rates.items()), list(LIST.items())
    for i in items:
        rng.shuffle(i)
    given = [dict(i) for i in items]
    before = copy.deepcopy(given)
    got = run(*given)
    again = run(*given)
    want = by_hand(wages, rates, last)
    ours = {y: b for y, b in got.wage_base.items() if y > 2026}
    wrong += (ours != want or got != again or given != before
              or list(got.wage_base) != sorted(got.wage_base)
              or got.nawi[last] != wages[last])
    given[0].clear(), given[1].clear(), given[2].clear()
    wrong += got != again
print("random paths wrong:", wrong, "of 400")

steps = {}
for wage in (72_042.19, 72_042.20):
    steps[wage] = run({**WAGES, 2025: wage}).wage_base_for(2027)
print("rounding", steps)
print("zero 2026, wage 2026 of 80,000:",
      said(lambda: run({**WAGES, 2026: 80_000.0}, {**RATES, 2026: 0.0})))
print("read-only wages:", said(lambda: run(MappingProxyType(WAGES))))
for what, value in (("nan", float("nan")), ("none", None), ("true", True),
                    ("negative", -0.01), ("0.04 percent", 0.0004),
                    ("0.05 percent", 0.0005), ("0.06 percent", 0.0006)):
    print("increase", what, said(lambda: run(rates={**RATES, 2026: value})))
    print("wage", what, said(lambda: run({**WAGES, 2025: value})))
print("wage key text:", said(lambda: run(
    {**{y: a for y, a in WAGES.items() if y != 2025}, "2025": 72_025.07})))
print("wage key true:", said(lambda: run({**WAGES, True: 5.0})))
print("key 2025.0:", said(lambda: run(
    {float(y): a for y, a in WAGES.items()},
    {float(y): a for y, a in RATES.items()})))
print("both 2025 and 2025.5:", said(lambda: run({**WAGES, 2025.5: 1.0})))
short = {y: b for y, b in LIST.items() if y != 2025}
print("list without 2025:", said(lambda: run(bases=short)))
short = {y: b for y, b in LIST.items() if y <= 2025}
print("list to 2025:", said(lambda: run(bases=short)))
print("... and no increase in 2026:",
      said(lambda: run(rates={**RATES, 2026: 0.0}, bases=short)))
print("listed nan:", said(lambda: run(bases={**LIST, 2011: float("nan")})))
print("after 2100:", run().wage_base_for(2100) == run().wage_base_for(2150))
d = defaultdict(float, {y: r for y, r in RATES.items() if y != 2026})
print("default:", said(lambda: run(rates=d)), 2026 in d)
