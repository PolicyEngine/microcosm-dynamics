"""Cases worked out by hand, and a recomputation with whole fractions."""
import sys
from collections import defaultdict
from dataclasses import replace
from datetime import date
from decimal import Decimal
from fractions import Fraction as F
from math import floor
from types import SimpleNamespace
sys.path.insert(0, ".")
import numpy as np
from populace_dynamics.baselines import get_baseline
from populace_dynamics.benefit_parameter_path import contribution_base
from populace_dynamics.estimates.parameters import COLASeries
from populace_dynamics.track_b.quarter_amounts import QuarterAmounts, WagePath, project_quarter_amounts, quarters_credited, wage_path_from_baseline
from tests.test_benefit_parameter_path import _params, _path
from tests.test_track_b_insured_career import _person, coverage_years

def say(label, call):
    try:
        out = call()
    except Exception as error:
        out = f"{type(error).__name__}: {str(error)[:110]}"
    print(label, "|", out)

def near(x, step): return step * floor(x / step + F(1, 2))

for wage, pct in (("91741.68", 2), ("86007.825", F("0.05")), ("86007.825", 0), ("86007.825", F("0.049"))):
    say(f"base {wage} {pct}", lambda: contribution_base(184500, F(wage), F(pct)))

for name in ("tr2026_intermediate", "cbo2026_long_term"):
    b = get_baseline(name); path = _path(name)
    w = {y: F(repr(float(v))) for y, v in b.awi(1975, 2100).items()}
    r = {y: F(repr(float(v))) * 100 for y, v in dict(b.cola_rates(2023, 2100)).items()}
    prior, low, high, off = 184500, 24480, 65160, []
    for y in range(2027, 2101):
        if r[y - 1]:
            prior = max(prior, near(60600 * w[y - 2] / F("22935.42"), 300))
            low = max(low, 12 * near(670 * w[y - 2] / w[1992], 10))
            high = max(high, 12 * near(2500 * w[y - 2] / w[2000], 10))
        ratio = w[y - 2] / F("9779.44")
        mine = (prior, tuple(near(a * ratio, 1) for a in (180, 1085)), tuple(near(a * ratio, 1) for a in (230, 332, 433)), low, high)
        a = path.for_year(y)
        theirs = (a.contribution_base, a.pia_bend_points, a.family_maximum_bend_points, a.exempt_amount_lower, a.exempt_amount_higher)
        if mine != theirs or path.december_percent(y) != F(near(r[y] * 10, 1), 10): off.append((y, mine, theirs))
    print(name, "years off:", len(off), off[:2], "| 2027", path.for_year(2027).contribution_base)
    table = project_quarter_amounts(wage_path_from_baseline(b, 2098), 2100)
    amount, off = 1970, []
    for y in range(2028, 2101):
        amount = max(amount, near(250 * w[y - 2] / F("9226.48"), 10))
        if table.amounts[y] != amount: off.append(y)
    print(name, "quarter amounts off:", off, [table.amounts[y] for y in (2028, 2029, 2030)], table.gaps)

b = get_baseline("tr2026_intermediate")
def given(**changed):
    s = {"wages": dict(b.awi(1975, 2100)), "rates": dict(b.cola_rates(2023, 2100)), "bases": dict(_params().wage_base), "nawi": dict(b.ssa_parameters(_params()).nawi)}
    for k, f in changed.items(): s[k] = f(s[k])
    ssa = replace(b.ssa_parameters(_params()), nawi=s["nawi"])
    hand = SimpleNamespace(name="hand", vintage="x", awi=lambda a, z: s["wages"], cola_rates=lambda a, z: COLASeries(s["rates"], {}), ssa_parameters=lambda p: ssa)
    p = _path(hand, replace(_params(), wage_base=s["bases"]))
    return p.for_year(2026).contribution_base, p.for_year(2007).family_maximum_bend_points
def without(y):
    def f(s): d = defaultdict(float, s); del d[y]; return d
    return f
def put(y, v, first=False): return lambda s: {y: v, **{k: x for k, x in s.items() if k != y}} if first else {**s, y: v}
say("nothing changed", given)
for k, y in (("rates", 2032), ("wages", 2100), ("wages", 1975), ("nawi", 2050), ("bases", 2026), ("bases", 1994)): say(f"{k} without {y}", lambda: given(**{k: without(y)}))
for first in (True, False):
    say(f"2026.25 {first}", lambda: given(bases=put(2026.25, 150000, first)))
    say(f"2005.25 {first}", lambda: given(nawi=put(2005.25, 36952.69, first)))
for y, v in ((2099, 0), (2100, -1), (2060, 0), (2035, None), (2035, float("nan")), (2035, "80000"), (2035, True)):
    say(f"both wages {y} {v!r}", lambda: given(wages=put(y, v), nawi=put(y, v)))
say("rate 2100 minus", lambda: given(rates=put(2100, -0.01)))
say("rate 2100 0.0005", lambda: given(rates=put(2100, 0.0005)))
say("rate 2100 0.00049", lambda: given(rates=put(2100, 0.00049)))
say("numpy years", lambda: given(wages=lambda s: {np.int64(k): np.float64(v) for k, v in s.items()}, rates=lambda s: {np.int32(k): v for k, v in s.items()}))
born = _person(date(1990, 2, 2))
for m, e in ((1, None), (2, None), (6, 1), (6, 2)):
    say(f"month {m} end {e}", lambda: list(coverage_years(born, [], date(1990, m, 1), coverage_end_month=e and date(1990, e, 1)).years))
say("month Dec 1989", lambda: coverage_years(born, [], date(1989, 12, 1)))
p = WagePath("x", {1976: 1}, {1976: "a"})
for pairs in ([(2028, 2040), (2028, 2050)], [(2028, 2050), (2028, 2040)], [(2028, 2040), (2029, 2040)]):
    say(f"pairs {pairs}", lambda: dict(QuarterAmounts(p, pairs, pairs, {}, ()).amounts))
t = project_quarter_amounts(wage_path_from_baseline(b, 2028), 2030)
say("pay 2028", lambda: [quarters_credited(t, 2028, x) for x in (Decimal("2039.99"), 2040, 6119.99, 6120, 99999)])
