"""Cases worked by hand, with invented people and tables only."""
import dataclasses
import math

import numpy as np
import pandas as pd

from populace_dynamics import two_ratio_mortality_check as m
from populace_dynamics.banded_mortality import TopBandMortality
from populace_dynamics.cola_track_a.mortality import Tr2008YearAwareMortality
from populace_dynamics.engine.steps import AgeSexMortalityModel
from populace_dynamics.survey_exposure import SurveyExposureError, chances, exposure


def say(name, ok, *more):
    print("ok  " if ok else "BAD ", name, *more)


def tried(name, call):
    try:
        got = call()
    except Exception as error:
        print("    ", name, "->", type(error).__name__, str(error)[:110])
    else:
        print("    ", name, "-> passes:", str(got)[:110].replace("\n", " | "))


def close(a, b):
    return bool(np.allclose(np.asarray(a, float), b, atol=1e-5, rtol=0))


flat = lambda v, size=120: np.full(size, v)
method = Tr2008YearAwareMortality(
    qx_by_sex={"male": flat(0.2, 121), "female": flat(0.1, 121)},
    ratio_by_year={2012: (1.0, 2.0), 2013: (0.5, 6.0)},
    alternative="invented", base_year=2004)
q = {(2012, s): flat(0.1) for s in ("male", "female")} | {(2013, s): flat(0.2) for s in ("male", "female")}
real = m.RealizedMortality(2004, {"male": flat(0.1), "female": flat(0.1)}, q,
                           {2012: (0.8, 1.25), 2013: (1.6, 2.0)}, {})
years = iter([2013, 2012, 2013])
check = m.compare(method, real, years)
c = check.cells
row = c[(c.year == 2013) & (c.sex == "male") & (c.age == 65)].iloc[0]
say("men at 65 in 2013", close(row[["p", "gap", "base_table", "group_rate", "age_pattern", "cap"]],
    [1, 1.609438, 0.693147, 1.098612, 0, -0.182322]))
b = m.band_table(check, [(2012, 2013)]).set_index(["sex", "first_age"])
say("men 0 to 24 over two years", close(b.loc[("male", 0), ["method", "realized"]].astype(float) / 1e5, [2.3545315, 1.924432]))
b = m.band_table(check, [(2013, 2013)]).set_index(["sex", "first_age"])["percent"]
say("bands 2013", close([b["male", 0], b["male", 65], b["female", 65]], [-50, 400, 200]))
e = m.life_expectancy_table(check).set_index(["year", "sex"])
say("years left at 65", abs(e.loc[(2013, "male"), "method"] - 0.5) < 1e-9 and abs(e.loc[(2013, "male"), "realized"] - 4.5) < 1e-3)
k = m.cohort_table(check, [64], [(2012, 2013)]).set_index("sex")
say("cohort from 64", close(k.loc["male", ["method", "realized"]].astype(float), [0, 0.72]) and close(k.loc["female", ["method", "realized"]].astype(float), [0.36, 0.72]))

want = [t.copy() for t in (m.band_table(check, [(2012, 2013)]), m.life_expectancy_table(check), m.cohort_table(check, [64], [(2012, 2013)]))]
before = c.copy()
q[2013, "male"][:] = 0.9
real.base_q["male"][:] = 0.9
method.qx_by_sex["male"][:] = 0.9
again = [m.band_table(check, [(2012, 2013)]), m.life_expectancy_table(check), m.cohort_table(check, [64], [(2012, 2013)])]
say("changing the inputs afterwards", all(a.equals(b) for a, b in zip(want, again)) and c.equals(before))
one, two = m.realized_from_trustees_2026([2010]), m.realized_from_trustees_2026([2010])
say("the loader twice", one.sources == two.sources and all(np.array_equal(one.q[i], two.q[i]) for i in one.q) and not one.q[2010, "male"].flags.writeable)

shuffled = c.sample(frac=1, random_state=1)
for name, made in {
    "arrow or python texts": shuffled.assign(sex=shuffled.sex.astype("string")),
    "numpy texts": shuffled.assign(sex=pd.Series([np.str_(s) for s in shuffled.sex], shuffled.index, dtype=object)),
    "nullable values": shuffled.assign(p=shuffled.p.astype("Float64"), q=shuffled.q.astype("Float64")),
    "category values": shuffled.assign(p=shuffled.p.astype("category")),
    "one index for all rows": shuffled.set_axis([0] * len(c)),
    "unsigned years": shuffled.assign(year=shuffled.year.astype("uint16")),
}.items():
    t = m.TwoRatioCheck(made)
    got = [m.band_table(t, [(2012, 2013)]), m.life_expectancy_table(t), m.cohort_table(t, [64], [(2012, 2013)])]
    say(name, all(np.allclose(a.select_dtypes("number"), b.select_dtypes("number")) for a, b in zip(want, got)))
for v in (pd.Timestamp("2013-01-01"), np.bool_(True), b"2013", 2013 + 0j, pd.Timedelta(2013), [2013], np.ma.masked):
    y = c.year.astype(object)
    y.iloc[5] = v if not isinstance(v, list) else 0
    if isinstance(v, list):
        y = pd.Series([v if i == 5 else a for i, a in enumerate(y)], c.index, dtype=object)
    tried(f"year {v!r}", lambda: len(m.life_expectancy_table(m.TwoRatioCheck(c.assign(year=y)))))
tried("start at 119 for two years", lambda: m.cohort_table(check, [119], [(2012, 2013)]))
tried("start at -1", lambda: m.cohort_table(check, [-1], [(2012, 2013)]))
tried("backwards", lambda: m.band_table(check, [(2013, 2012)]))

F = "female"


def people(rows):
    frame = pd.DataFrame(rows, columns=["person_id", "sex", "birth_date", "date", "weight", "next_planned"])
    for name in ("birth_date", "date", "next_planned"):
        frame[name] = pd.to_datetime(frame[name])
    return frame


def dead(*rows):
    return pd.DataFrame(rows, columns=["person_id", "first_year", "last_year"])


who = people([(1, F, "1950-07-01", "2010-03-01", 3.0, "2011-03-01")])
count = lambda i, d, y=range(2009, 2013): exposure(i, d, years=y, dates_source="invented")
t = count(who, dead((1, 2010, 2010)))
say("dead in 2010", close(t.cells[["age", "year", "deaths", "person_years"]], [[59, 2010, 0, 366 / 365.25], [60, 2010, 3, 93 / 365.25]])
    and abs(t.years_after_death - 636 / 365.25) < 1e-9)
t = count(who, dead((1, 2010, 2011)))
say("dead in 2010 or 2011", close(t.cells[["age", "year", "deaths", "person_years"]], [[59, 2010, 0, 366 / 365.25], [60, 2010, 3, 181.5 / 365.25]]))
t = count(who, dead((1, 2010, 2012)))
# 1037 days are possible, 671 of them in years that reach into the stretch.
a, b = 671 / 1037, 366 / 1037
say("dead in 2010 to 2012", close(t.cells[["age", "year", "deaths", "person_years"]],
    [[59, 2010, 0, 366 / 365.25], [60, 2010, 3 * a, 3 * (60.5 * a + 184 * b) / 365.25], [60, 2011, 0, 3 * 59 * b / 365.25]]))
two = people([(1, F, "1950-07-01", "2010-03-01", 3.0, "2011-03-01"), (2, "male", "1950-07-01", "2010-03-01", 1.0, "2011-03-01")])
base = count(two, dead((1, 2010, 2011), (2, 2010, 2010)))
for name, i, d in (
    ("days as categories", two.assign(date=two.date.astype("category"), birth_date=two.birth_date.astype("category")), dead((1, 2010, 2011), (2, 2010, 2010))),
    ("years as categories turned round", two, dead((1, 2010, 2011), (2, 2010, 2010)).assign(last_year=pd.Categorical([2011, 2010], categories=[2011, 2010], ordered=True))),
    ("sex as category, rows turned", two.assign(sex=pd.Categorical(two.sex, ["male", F], ordered=True))[::-1], dead((2, 2010, 2010), (1, 2010, 2011))),
    ("small whole numbers", two.assign(person_id=two.person_id.astype("uint8")), dead((1, 2010, 2011), (2, 2010, 2010)).astype("Int16")),
):
    keep = i.copy(), d.copy()
    got = count(i, d)
    say(name, np.allclose(got.cells.drop(columns="sex"), base.cells.drop(columns="sex")) and i.equals(keep[0]) and d.equals(keep[1]))
one = dataclasses.replace(base, cells=base.cells.assign(age=base.cells.age.astype(float)))
want = chances(base, ((0, 59), (60, 120))) if False else chances(base, ((59, 59), (60, 120)))
say("women's chance from 60", abs(want["60+", F] - (1 - math.exp(-3 / (181.5 / 365.25)))) < 1e-9, sorted(want))
half = base.cells.age.astype(float)
half.iloc[half.argmax()] = 59.5
tried("a cell of 59.5 years", lambda: chances(dataclasses.replace(base, cells=base.cells.assign(age=half)), ((59, 59), (60, 120))))
for y in (2010, None, "2010", [np.int64(2010)], (v for v in [2010])):
    tried(f"years {type(y).__name__}", lambda: len(count(two, dead(), y).left_out))
model = AgeSexMortalityModel(bands=((0, 84), (85, 120)), probability={(b, s): p for b, p in (("0-84", 0.02), ("85+", 0.2)) for s in (F, "male")})
top = TopBandMortality(model)
f = pd.DataFrame({"age": pd.Categorical([80, 120, 135], [135, 120, 80], ordered=True), "sex": F})
say("80, 120, 135", top.probabilities(f).tolist() == [0.02, 0.2, 0.2])
for name, ages in {"empty object": pd.Series([], dtype=object), "empty float": pd.Series([], dtype=float), "empty Int64": pd.Series([], dtype="Int64"),
                   "true": pd.Series([True, False]), "texts with space": pd.Series([" 90 "], dtype=object), "below zero": pd.Series([-1]),
                   "bytes": pd.Series([b"90"], dtype=object), "nullable float": pd.Series([90.0, 121.5], dtype="Float64")}.items():
    g = pd.DataFrame({"age": ages, "sex": F}).assign(sex=F)
    tried(f"model, {name}", lambda: model.probabilities(g).tolist())
    tried(f"wrapper, {name}", lambda: top.probabilities(g).tolist())
