"""More cases on made-up people: one line for each."""
import sys, traceback
from datetime import date
from decimal import Decimal
from fractions import Fraction
import numpy as np
import pandas as pd
sys.path.insert(0, "tests")
import test_insured_awards as t
from populace_dynamics.insured_awards import *
from populace_dynamics.track_b.insured_status import InsuredTest

def case(name):
    def run(f):
        try:
            print("  ", name, "->", f())
        except Exception as error:
            print("  ", name, "-> ERROR", type(error).__name__, str(error)[:110].replace("\n", " "))
    return run

rule = t.by_full_rule(t.careers_of_sixteen())
def go(frame, insured=rule, **more):
    log = {}
    out = t.step(frame, insured, log, **more)
    return out, log
base_out, base_log = go(t.sixteen_people())
def same(frame, **more):
    out, log = go(frame, **more)
    return award_counts(log).equals(award_counts(base_log)), sorted(out["person_id"][(out["di_event"] == "award").to_numpy()])


@case("outside log with a default")
def _():
    from collections import defaultdict
    f = t.with_newcomers(p2=t.ENTRY_KIND_IMMIGRANT, p5=t.ENTRY_KIND_BIRTH); o = defaultdict(pd.DataFrame)
    _, log = go(f, outside=o, weight="weight"); return o[2022]["people"].tolist(), award_counts(log)["people"].tolist()
@case("one month stands for its quarter, ages 21 to 33, thin pay")
def _():
    rng = np.random.default_rng(799); n = differ = 0; seen = {}
    for _ in range(700):
        born = date(int(rng.integers(1988, 2001)), int(rng.integers(1, 13)), int(rng.choice([1, 2, 15, 28])))
        pay = {y: int(rng.choice([0, 0, 2_000, 4_500, 10_000])) for y in range(born.year + 17, 2023)}
        ask = t.by_full_rule({9: t.career(born, pay, 2022)})
        for months in ([(2021, 10), (2021, 11), (2021, 12)], [(2021, 8), (2021, 9)], [(2022, 1), (2022, 2), (2022, 3)], [(2022, 4), (2022, 5), (2022, 6)]):
            got = [ask(9, InsuredTest.DISABILITY, date(*m, 1)).status.value for m in months]
            n += 1; differ += len(set(got)) > 1; seen[got[0]] = seen.get(got[0], 0) + 1
    return n, "quarters,", differ, "with two answers", seen
