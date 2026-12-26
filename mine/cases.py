"""Cases worked out by reading, before the change."""
import numpy as np
import pandas as pd

from populace_dynamics import survey_exposure as se
from populace_dynamics import two_ratio_mortality_check as tr
from populace_dynamics.banded_mortality import TopBandMortality
from populace_dynamics.engine.steps import AgeSexMortalityModel


def tryit(f):
    try:
        return f()
    except Exception as e:
        return f"{type(e).__name__} {getattr(e, 'reason', getattr(e, 'code', '-'))}: {str(e)[:70]}"


ages = np.arange(120)
cells = pd.concat(
    [pd.DataFrame({"year": y, "sex": s, "age": ages, "p": 0.1, "q": 0.08})
     for y in (2012, 2013) for s in ("female", "male")], ignore_index=True)
life = lambda c: tryit(lambda: tr.life_expectancy_table(tr.TwoRatioCheck(cells=c)).round(3).values.tolist())
print("708 whole", life(cells))
more = cells[cells.age.isin([3, 4]) & (cells.year == 2013) & (cells.sex == "male")]
for bad in (None, 1.5):
    for n in (1, 2):
        extra = more.head(n).assign(age=pd.Series([bad] * n, dtype=object, index=more.index[:n]))
        print("708 extra rows, age", bad, n, life(pd.concat([cells, extra])))
for name, value in (("date", np.datetime64("2013-01-01", "ns")), ("length", np.timedelta64(2013, "ns"))):
    y = cells["year"].astype(object)
    y[cells.year == 2013] = pd.Series([value] * len(cells), dtype=object)
    print("708 year", name, type(y.iloc[-1]).__name__, life(cells.assign(year=y)))

iv = pd.DataFrame({"person_id": [1], "sex": "female", "birth_date": pd.to_datetime(["1940-05-05"]),
                   "date": pd.to_datetime(["2019-12-31"]), "weight": 1.0, "next_planned": pd.to_datetime(["2020-07-01"])})
def count(i, first, last):
    d = pd.DataFrame({"person_id": [1], "first_year": pd.Series([first], dtype=object), "last_year": pd.Series([last], dtype=object)})
    t = se.exposure(i, d, years=range(2015, 2023), dates_source="invented")
    return t.cells.values.tolist(), t.left_out.values.tolist()
print("759 plain", tryit(lambda: count(iv, 2020, 2020)))
for name, value in (("date", np.datetime64("2020-01-01", "ns")), ("day", np.datetime64("2020-01-01")), ("length", np.timedelta64(2020, "ns")), ("complex", np.complex128(2020 + 1j))):
    print("759 death", name, tryit(lambda: count(iv, value, value)))
    print("759 weight", name, tryit(lambda: count(iv.assign(weight=pd.Series([value], dtype=object)), 2020, 2020)))
model = AgeSexMortalityModel(bands=((0, 84), (85, 120)), probability={(b, s): v for b, v in (("0-84", .02), ("85+", .2)) for s in ("female", "male")})
for name, value in (("date", np.datetime64("2020-01-01", "ns")), ("length", np.timedelta64(80, "ns"))):
    f = pd.DataFrame({"age": pd.Series([value], dtype=object), "sex": "female"})
    print("759 banded", name, type(f.age[0]).__name__, tryit(lambda: TopBandMortality(model).probabilities(f).tolist()), "| model", tryit(lambda: model.probabilities(f).tolist()))
bands = ((0, 120),)
for dtype in ("string", "category", object):
    i = iv.assign(sex=iv.sex.astype(dtype))
    t = se.exposure(i, pd.DataFrame({"person_id": [1], "first_year": [2020], "last_year": [2020]}), years=range(2015, 2023), dates_source="invented")
    print("759 chances sex", dtype, tryit(lambda: se.chances(t, bands)))
    import dataclasses
    t2 = dataclasses.replace(t, cells=t.cells.assign(sex=t.cells.sex.astype(dtype)))
    print("   rebuilt", tryit(lambda: se.chances(t2, bands)))
    t3 = dataclasses.replace(t, cells=t.cells.convert_dtypes())
    print("   convert_dtypes", tryit(lambda: se.chances(t3, bands)))
