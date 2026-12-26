"""More made-up cases: right ones beside each refusal, order, mutation."""

import dataclasses
import sys
from fractions import Fraction as F

import numpy as np

sys.path.insert(0, "mine")
from cases import ORDER, P, bundle, claim, death, guard, h, value

from populace_dynamics import benefit_rules as r
from populace_dynamics.track_b import gross_benefits as g

wrong = 0


def see(label, got, want):
    global wrong
    if got != want:
        wrong += 1
        print("DIFFERS", label, "got", repr(got), "want", repr(want))


early = 1 - F(36 * 5, 900) - F(24 * 5, 1200)
for label, rows in {
    "numpy years": [(np.int64(1900), np.int32(780)), (np.uint16(1960), np.int64(804))],
    "lists": [[1900, 780], [1960, 804]],
    "one row": [(1960, 804)],
    "a tuple": ((1900, 780), (1960, 804)),
    "an array": np.array([(1900, 780), (1960, 804)]),
    "68 for all from 1970": [(1900, 780), (1960, 804), (1970, 816)],
}.items():
    b = bundle(ages=rows)
    see(label, claim(744, params=b), early)
    see(label, claim(804, params=b, at=True), 1)
    see(label, claim(816, params=b), F(108, 100))
    see(label, death(816, 744, True, params=b), F(108, 100))
    if label != "one row":
        see(label, value(r.survivor_span, 1962, b), 84)
b = bundle(ages=[(1900, 780), (1960, 804), (1970, 816)])
see("68", claim(816, birth=1970, params=b, at=True), 1)
see("68 at 62", claim(744, birth=1970, params=b), 1 - F(20, 100) - F(36 * 5, 1200))
see("68 span", value(r.survivor_span, 1972, b), 96)
for rows in ([(1900, 780), (1900, 804)], [(1960, 804), (1900, 780)], [(1900, 780), (1960.0, 804)], [(True, 804)]):
    see(f"ages {rows}", claim(744, params=bundle(ages=rows)), ORDER)
    see(f"span {rows}", value(r.survivor_span, 1962, bundle(ages=rows)), ORDER)
rows = [(1941, 0.075), (1943, 0.08)]
b = bundle(credits=rows)
see("before", claim(816, params=b), F(108, 100))
rows.reverse()
see("reversed later", claim(816, params=b), ORDER)
rows.sort()
see("sorted again", claim(816, params=b), F(108, 100))
see("no credits needed", claim(744, params=bundle(credits=[])), early)
for month, insured, want in [(780, 783, 1), (776, 787, 1), (775, 787, "DEATH_BEFORE_INSURED"), (840, 851, 1), (828, 827, 1 + F(8, 1200)), (804, 804, 1), (816, 805, 1 + F(88, 1200))]:
    see(f"estimate {month} from {insured}", death(month, insured, False), want)
for months, want in [(780, "CLAIM_BEFORE_INSURED"), (783, F(53, 60))]:
    see(f"claim {months} from 783", claim(months, 783), want)
see("1915 at 62", claim(744, birth=1915), F(4, 5))
try:
    g.worker_age_adjusted(1000, 36, 0, 1915, P)
    see("1915 there", "paid", "a refusal")
except Exception as error:
    print("1915 there:", type(error).__name__)
see("award", 2000 * r.disabled_after_claim_factor(744, 756, birth_year=1960, params=P), F(5600, 3))
see("widow 1912 in January", g.widow_reduction_period_months(__import__("datetime").date(1912, 1, 2)), 60)
I = f"from a import {h}\n"
for source, want in [
    (I + f"def f(age, by={h}):\n    return by(age)", True), (I + f"if (early := {h}):\n    early(63)", True),
    (I + f"{h}(63, survivor_span_months=72)\n{h}(64)", True), (f"from . import household as x\nx.{h}(63, span=2)", False),
    (f"import a as b, c.d as e\ne.{h}", True), (f"for row in rows:\n    row.{h}", False),
    (f"from a import ROW\nprint(ROW.{h})", True),
]:
    got = guard._strangers(source)
    see("guard " + repr(source.replace(h, "HELPER")), got, want)
print("more cases that differ:", wrong)
