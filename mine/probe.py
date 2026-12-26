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

F = t.sixteen_people
for name, make in {
    "int8": lambda f: np.arange(16).astype("int8"), "Int8": lambda f: pd.array(range(16), dtype="Int8"),
    "float32": lambda f: np.ones(16, "float32"), "fractions": lambda f: [Fraction(1, 3)] * 16,
    "NA": lambda f: pd.array([1] * 15 + [None], dtype="Int64"), "None": lambda f: [1.0] * 15 + ["x"],
    "decimal": lambda f: [Decimal(1)] * 16, "object true": lambda f: [1.0] * 15 + [True],
    "days": lambda f: pd.to_timedelta(range(16), unit="D"), "zeros": lambda f: [0.0] * 16,
}.items():
    @case("weight " + name)
    def _():
        out, log = go(F().assign(weight=make(None)), weight="weight")
        c = expected_awards(log)
        return log[2022]["weight"].dtype, round(c["everybody"][0], 6)
@case("ids as objects")
def _(): return same(F().assign(person_id=lambda f: f.person_id.astype(object)))
@case("ids uint8")
def _(): return same(F().assign(person_id=lambda f: f.person_id.astype("uint8")))
@case("sex as category")
def _(): return same(F().assign(sex=lambda f: f.sex.astype("category")))
@case("one label for all rows")
def _(): return same(F().set_axis(["x"] * 16))
@case("birth year Int16")
def _(): return same(F().assign(birth_year=lambda f: f.birth_year.astype("Int16")))
@case("two calls in a row")
def _():
    f, rates = F(), t.per_insured(); keep = rates.incidence.copy()
    a, la = go(f, rates=rates); b, lb = go(f, rates=rates)
    return a.equals(b), la[2022].equals(lb[2022]), bool((rates.incidence == keep).all())
@case("frame, result changed afterwards")
def _():
    f = F(); out, log = go(f); keep, kept = log[2022].copy(), out.copy()
    f.loc[:, "person_id"] = 0; f.loc[:, "sex"] = "x"
    a = out.equals(kept)
    out.loc[:, "person_id"] = 0; out.loc[:, "di_event"] = "x"
    return a, log[2022].equals(keep)
@case("outside log with a default")
def _():
    from collections import defaultdict
    f = t.with_newcomers(p2="immigrant", p5="immigrant"); o = defaultdict(pd.DataFrame)
    _, log = go(f, outside=o, weight="weight"); return o[2022]["people"].tolist()
@case("a log with pandas' own types")
def _():
    log = {2022: base_log[2022].convert_dtypes()}
    ins = t.always(Status.INSURED)
    return (award_counts(log).equals(award_counts(base_log)), expected_awards(log).equals(expected_awards(base_log)), missed_by_december(log, ins).equals(missed_by_december(base_log, ins)))
@case("years in another order, rows shuffled")
def _():
    a = t.nobody_at_risk(2021) | base_log; b = {np.int64(2022): base_log[2022].sample(frac=1, random_state=3)} | t.nobody_at_risk(2021)
    return [bool(x(a).equals(x(b))) for x in (award_counts, expected_awards)]
@case("tables of no year")
def _(): return [len(x) for x in (award_counts({}), expected_awards({}), missed_by_december({}, rule))]
@case("the parts add up")
def _():
    r = expected_awards(base_log).iloc[0]; return abs(r["everybody"] - r[["insured", "not_insured", "unsettled", "outside_model"]].sum()) < 1e-12
@case("nobody is at risk")
def _():
    f = F(); f = f[f.person_id.isin([13, 14, 15])]; o = {}
    out, log = go(f, outside=o); return len(log[2022]), out["di_event"].tolist(), len(o[2022]), award_counts(log)["people"].tolist()
@case("cell names from NumPy")
def _():
    c = {(np.str_("female"), np.int8(18), np.uint8(69)): np.float16(4), ("male", 18, 69): np.int64(8)}
    return rates_per_insured(t.invented_rates(), t.awards(c), t.shares(t.both(80))).incidence[:, 40].tolist()
@case("a masked cell")
def _(): return rates_per_insured(t.invented_rates(), t.awards(t.both(1, np.ma.masked)), t.shares(t.both(80)))
@case("NA in a cell")
def _(): return rates_per_insured(t.invented_rates(), t.awards(t.both(1, pd.NA)), t.shares(t.both(80)))
@case("decimal cell")
def _(): return rates_per_insured(t.invented_rates(), t.awards(t.both(1, Decimal("1"))), t.shares(t.both(80)))
@case("result shares no array with the first rates")
def _():
    r = t.invented_rates(); o = rates_per_insured(r, t.awards(t.both(1)), t.shares(t.both(80)))
    return "recovery writable", r.recovery_attained.flags.writeable, "same array", o.recovery_attained is r.recovery_attained
@case("one month stands for its quarter around 21 to 31")
def _():
    n = differ = 0; yes = set()
    for year in range(1988, 2002):
        for month in (1, 2, 3, 4, 5, 6, 7, 9, 10, 11, 12):
            for day in (1, 2, 15):
                born = date(year, month, day)
                pay = {y: (10_000 if (y + month) % 3 else 3_000) for y in range(year + 17, 2023)}
                ask = t.by_full_rule({9: t.career(born, pay, 2022)})
                for months in ([(2021, 10), (2021, 11), (2021, 12)], [(2021, 8), (2021, 9)], [(2022, 1), (2022, 2), (2022, 3)], [(2022, 4), (2022, 5), (2022, 6)]):
                    got = {ask(9, InsuredTest.DISABILITY, date(*m, 1)).status.value for m in months}
                    n += 1; differ += len(got) > 1; yes |= got
    return n, "quarters,", differ, "with two answers", sorted(yes)
@case("text column names in the log given twice")
def _():
    log = base_log[2022]; return award_counts({2022: pd.concat([log, log[["reason"]]], axis=1)})["people"].tolist()
@case("low ages: 17, 18, 19 at the year's start")
def _():
    f = F().iloc[:3].assign(birth_year=[2004, 2003, 2002]); _, log = go(f, t.always(Status.INSURED)); return log[2022]["start_age"].tolist()
@case("high ages: retirement age in January next year, December this year")
def _():
    f = F().iloc[:3].assign(birth_year=[1956, 1955, 1955], birth_month=[1, 12, 1]); _, log = go(f, t.always(Status.INSURED)); return log[2022]["start_age"].tolist()
