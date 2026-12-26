"""More made-up cases: two calls, later changes, order, odd kinds."""
import sys
import tempfile
import warnings
from fractions import Fraction as F
from pathlib import Path

import standins  # noqa: F401
import numpy as np
import pandas as pd

warnings.simplefilter("ignore")
sys.path.insert(0, "tests")
import test_award_share_score as t
from populace_dynamics import award_share_score as m
from populace_dynamics.engine.steps import ClaimingSchedule

out = t._new(Path(tempfile.mkdtemp()))


def say(call):
    try:
        return call()
    except Exception as error:
        return getattr(error, "reason", "LEAK " + type(error).__name__)


right = t._shares(*t.RIGHT)


def one(value, key=("male", 2023), last=2022, years=(2023,)):
    forecast = m.ClaimForecast("LAST_ROW", last, {key: value})
    return m.score_forecast(forecast, out, years=years)


last = np.array(2022)
row = dict(right)
first = one(row, last=last)
last[()] = 2030
row["age62"] = 5
print("changed later:", first.last_year_used, first.rows[0].forecast["age62"], first.rows[0].misplaced)
print("second call:", say(lambda: one(row, last=last)), "|", one(dict(right)) == one(dict(right)))
kinds = {
    "timedelta NaT": np.timedelta64("NaT"), "datetime NaT": np.datetime64("NaT"), "timedelta": np.timedelta64(0, "D"),
    "pandas timedelta": pd.Timedelta(0), "int8": np.int8(0), "uint8": np.uint8(0), "zero": -0.0, "list": [0], "bool": False,
}
for name, value in kinds.items():
    zero = right | {"age67_69": value, "age70plus": F(1, 8)}
    print("share", name, "|", say(lambda: str(round(float(one(zero).rows[0].misplaced), 6))))
for name, key in {"np year": ("male", np.int64(2023)), "np sex": (np.str_("male"), 2023), "other sex": ("M", 2023), "text year": ("male", "2023")}.items():
    print("key", name, "|", say(lambda: one(right, key=key).rows[0].state))
print("order:", [(r.sex, r.year) for r in one(right, years=(2025, 2023, 2024)).rows])
pmf = {(s, y): t._pmf() for s in t.SEXES for y in (2021, 2022)}
ages = {"np ages": np.int64, "float ages": float, "text ages": str}
for name, kind in ages.items():
    bad = pmf | {("female", 2021): {kind(a): v for a, v in t._pmf().items()}}
    print(name, "|", say(lambda: len(m.schedule_forecast(ClaimingSchedule(bad), years=(2023,)).shares)))
f = m.schedule_forecast(ClaimingSchedule(pmf), years=(2023,))
before = m.score_forecast(f, out, years=(2023,))
pmf["male", 2022][62] = 7
print("schedule changed later:", before == m.score_forecast(f, out, years=(2023,)))
