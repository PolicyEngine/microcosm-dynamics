"""Cases of my own, on made-up tables: the old and the new module side by side."""
import datetime
import importlib.util
import json
import operator
import random
import sys
import tempfile
import warnings
from decimal import Decimal
from fractions import Fraction as F
from pathlib import Path

import standins  # noqa: F401
import numpy as np
import pandas as pd

warnings.simplefilter("ignore")
sys.path.insert(0, "tests")
import test_award_share_score as t
from populace_dynamics import award_share_score as new
from populace_dynamics.engine.steps import ClaimingSchedule

spec = importlib.util.spec_from_file_location(
    "old_score", "old/src/populace_dynamics/award_share_score.py"
)
old = importlib.util.module_from_spec(spec)
sys.modules["old_score"] = old
spec.loader.exec_module(old)
tmp = Path(tempfile.mkdtemp())
OUT = t._new(tmp)
print("numpy", np.__version__, "pandas", pd.__version__)


def say(call):
    try:
        got = call()
    except Exception as error:
        return getattr(error, "reason", "LEAK " + type(error).__name__)
    return got


def both(title, cases, run, want):
    for name, value in cases.items():
        a, b = say(lambda: run(old, value)), say(lambda: run(new, value))
        mark = "" if a == b else f"   (old: {a})"
        good = "ok " if b == want.get(name, want[""]) else "BAD"
        if mark or good == "BAD":
            print(good, title, "|", name, "|", b, mark)
    print("--", title, len(cases), "cases")


def last(m, value):
    shares = {(s, 2023): t._shares(*t.RIGHT) for s in t.SEXES}
    return m.score_forecast(
        m.ClaimForecast("LAST_ROW", value, shares), OUT, years=(2023,)
    ).last_year_used


arr = np.ma.array
bad_years = {
    "masked int": arr(2022, mask=True),
    "masked uint16": arr(2022, mask=True, dtype=np.uint16),
    "masked int in a row": arr([2022], mask=[True]),
    "masked structure": arr((2022,), dtype=[("y", int)], mask=True),
    "a row of one": np.array([2022]),
    "masked": np.ma.masked,
    "NA": pd.NA, "NaT": pd.NaT, "None": None, "nan": float("nan"),
    "true": True, "np true": np.True_, "0-d true": np.array(True),
    "0-d float": np.array(2022.0), "0-d object": np.array(2022, dtype=object),
    "float": 2022.0, "text": "2022", "decimal": Decimal(2022), "fraction": F(2022),
    "timestamp": pd.Timestamp("2022-01-01"), "period": pd.Period("2022"),
    "datetime64": np.datetime64("2022"), "timedelta64": np.timedelta64(2022, "Y"),
    "date": datetime.date(2022, 1, 1), "Series": pd.Series([2022]),
    "Int64 with NA": pd.array([2022, None], dtype="Int64"),
}
both("last year", bad_years, last, {"": "BAD_YEARS"})
good_years = {
    "int": 2022, "np.int16": np.int16(2022), "np.uint16": np.uint16(2022),
    "0-d": np.array(2022), "0-d unmasked": arr(2022, mask=False), "0-d no mask": arr(2022),
    "from a Series": pd.Series([2022])[0], "from Int64": pd.array([2022], dtype="Int64")[0],
}
both("good last year", good_years, last, {"": 2022})

schedule = ClaimingSchedule({(s, 2022): t._pmf() for s in t.SEXES})


def years_in(m, value):
    forecast = m.schedule_forecast(schedule, years=value() if callable(value) else value)
    value = value() if callable(value) else value
    result = m.score_forecast(forecast, OUT, years=value)
    assert all(type(r.year) is int for r in result.rows)
    return tuple(r.year for r in result.rows[: len(result.rows) // 2])


good_rows = {
    "list": [2023, 2024], "range": range(2023, 2025), "array": np.array([2023, 2024]),
    "int16": np.array([2023, 2024], dtype=np.int16),
    "Series": pd.Series([2023, 2024], index=[5, 3]), "Index": pd.Index([2023, 2024]),
    "Int64": pd.array([2023, 2024], dtype="Int64"), "dict": {2023: 1, 2024: 2},
    "generator": lambda: (y for y in (2023, 2024)), "unmasked": arr([2023, 2024], mask=[False, False]),
    "backwards": (2024, 2023),
}
both("rows of years", good_rows, years_in, {"": (2023, 2024), "backwards": (2024, 2023)})
bad_rows = {
    "0-d": np.array(2023), "0-d masked": arr(2023, mask=True), "masked": np.ma.masked,
    "None": None, "number": 2023, "text": "2023", "masked last": arr([2023, 2024], mask=[0, 1]),
    "all masked": arr([2023, 2024], mask=True), "NA": pd.array([2023, None], dtype="Int64"),
    "floats": np.array([2023.0]), "flags": np.array([True, False]), "2-d": np.array([[2023]]),
    "object": np.array([2023, None], dtype=object), "empty": np.array([], dtype=int),
    "twice": np.array([2023, 2023]), "column of a frame": pd.DataFrame({"y": [2023]}), "NaT": pd.NaT, "NA itself": pd.NA,
}
both("bad rows of years", bad_rows, years_in, {"": "BAD_YEARS"})


def share(m, value):
    row = t._shares(*t.RIGHT) | {"age67_69": value}
    shares = {("male", 2023): row}
    result = m.score_forecast(m.ClaimForecast("LAST_ROW", 2022, shares), OUT, years=(2023,))
    return round(float(result.rows[0].misplaced), 9)


shares = {
    "None": None, "nan": float("nan"), "np nan": np.float64("nan"), "f16 nan": np.float16("nan"),
    "NA": pd.NA, "NaT": pd.NaT,
    "masked": np.ma.masked, "masked 0-d": arr(3 / 40, mask=True), "0-d": np.array(3 / 40),
    "0-d nan": np.array(float("nan")), "two": np.array([3 / 40, 3 / 40]), "Series": pd.Series([3 / 40, 1]),
    "list": [3 / 40], "ragged": [[1], [1, 2]], "decimal": Decimal("0.075"), "decimal nan": Decimal("nan"),
    "complex": 0.075 + 0j, "complex nan": complex("nan"), "true": True, "np true": np.True_, "text": "0.075",
    "timedelta 0": np.timedelta64(0, "D"),
    "f64": np.float64(3 / 40), "float": 3 / 40, "fraction": F(3, 40), "longdouble": np.longdouble(3) / 40,
}
seen = "SHARE_MISSING"
want = dict.fromkeys(["None", "nan", "np nan", "f16 nan", "NA", "NaT"], seen)
want |= dict.fromkeys(["f64", "float", "fraction", "longdouble"], round(79 / 720, 9)) | {"": "BAD_FORECAST"}
both("a share", shares, share, want)

rows = {"Series row": pd.Series(t._shares(*t.RIGHT)), "Series of floats": pd.Series(t._shares(*t.RIGHT)).astype(float),
        "None": None, "empty": {}}


def whole_row(m, value):
    result = m.score_forecast(m.ClaimForecast("LAST_ROW", 2022, {("male", 2023): value}), OUT, years=(2023,))
    return round(float(result.rows[0].misplaced), 9)


both("a row of shares", rows, whole_row, {"": round(79 / 720, 9), "empty": seen, "None": "LEAK TypeError"})


def in_schedule(m, value):
    pmf = {(s, 2022): t._pmf() for s in t.SEXES}
    pmf["female", 2022] = dict.fromkeys(range(62, 71), 0) | {62: 1} | {66: value}
    return m.schedule_forecast(ClaimingSchedule(pmf), years=(2023,)).shares["female", 2023]["age62"]


both("a share in a schedule", {
    "masked 0": arr(0, mask=True), "masked 0.0": arr(0.0, mask=True), "masked": np.ma.masked, "NA": pd.NA,
    "nan": float("nan"), "None": None, "NaT": pd.NaT, "text": "x", "two": np.array([0, 0]), "infinite": float("inf"),
}, in_schedule, {"": "BAD_SCHEDULE"})
for value in (arr(2022, mask=True), np.ma.masked):
    print("hash:", say(lambda: hash(value)), "| index:", say(lambda: operator.index(value)))

# A schedule to 2025 or 2026 against rows to 2024, 2022 being the first one.
for end in (2024, 2025):
    f = new.schedule_forecast(t._schedule(t._old(tmp), last_year=end), years=range(2015, 2031))
    print("schedule to", end, [
        (y, say(lambda: dict(new.score_forecast(f, OUT, years=(y,)).counts))) for y in (2015, 2023, 2025, 2026)
    ])

# Order, repetition and later changes.
raw = {(s, y): t._row(v) for s in t.SEXES for y, v in ((2020, t.B), (2021, t.A), (2022, t.B))}
keys = list(raw)
answers = set()
for seed in range(6):
    random.Random(seed).shuffle(keys)
    table = t._table(tmp / f"o{seed}.json", 2023, {k: raw[k] for k in keys})
    pmf = {k: t.claim_age_pmf(*k, reference=table) for k in keys}
    pmf = {k: dict(reversed(v.items())) for k, v in pmf.items()}
    for f in (new.schedule_forecast(ClaimingSchedule(pmf), years=(2024, 2023)),
              new.trend_forecast(table, fit_years=(2022, 2020, 2021), years=(2024, 2023))):
        one = new.score_forecast(f, OUT, years=(2023, 2024))
        two = new.score_forecast(f, OUT, years=(2023, 2024))
        assert one == two
        f_rows = [(r.sex, r.year, r.state, round(float(r.misplaced or 0), 12), round(float(r.mean_age_gap or 0), 12)) for r in one.rows]
        answers.add((f.rule, json.dumps(f_rows)))
        kept = json.dumps(f_rows)
        for row in f.shares.values():
            row["age62"] = 9
        assert kept == json.dumps([(r.sex, r.year, r.state, round(float(r.misplaced or 0), 12), round(float(r.mean_age_gap or 0), 12)) for r in one.rows])
print("orders:", len(answers), "answers for 2 rules")
given = np.array([2023, 2024])
f = new.schedule_forecast(schedule, years=given)
given[0] = 2030
print("years changed afterwards:", sorted({y for _, y in f.shares}))

# My own arithmetic, from the printed percentages alone.
rng = np.random.default_rng(7)
AGES = np.array([62, 63, 64, 65, 66, 68, 70])
ADD = [[0], [1], [2], [3], [4, 5, 6], [8], [9]]
worst = 0.0
kept = outside = 0
for i in range(300):
    data, vec = {}, {}
    for s in t.SEXES:
        for y in (2020, 2021, 2022, 2023, 2024):
            x = rng.multinomial(1000, rng.dirichlet(np.ones(10) * 20)) / 10
            data[s, y] = t._row(x.tolist())
            g = np.array([x[c].sum() for c in ADD])
            vec[s, y] = g / (x.sum() - x[7])
    table = t._table(tmp / f"r{i}.json", 2026, data)
    f = new.trend_forecast(table, fit_years=(2020, 2021, 2022), years=(2023, 2024))
    result = new.score_forecast(f, table, years=(2023, 2024))
    total = []
    for r in result.rows:
        X = np.array([2020, 2021, 2022]) - 2021
        Y = np.array([vec[r.sex, y] for y in (2020, 2021, 2022)])
        slope, level = np.polyfit(X, Y, 1)
        line = level + slope * (r.year - 2021)
        if (line < 0).any() or (line > 1).any():
            outside += 1
            assert r.state == new.TREND_OUTSIDE_RANGE
            continue
        kept += 1
        gap = line - vec[r.sex, r.year]
        total.append(np.abs(gap).sum() / 2)
        worst = max(worst, abs(float(r.misplaced) - total[-1]), abs(float(r.mean_age_gap) - gap @ AGES))
    if total:
        worst = max(worst, abs(float(result.mean_misplaced) - np.mean(total)))
    else:
        assert result.mean_misplaced is None
print("own arithmetic:", kept, "rows scored,", outside, "outside, largest difference", worst)
