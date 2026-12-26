"""Look for the other pieces' faults in rank_ageing.py; invented data."""
import math
from fractions import Fraction
import numpy as np
import pandas as pd
import pytest
from populace_dynamics.income_resources.rank_ageing import (
    RankAgeingError, RankedAmount, age_amounts, fit_ranks)

FLAT = {2022: 100.0, 2030: 100.0}

def start(ids, weight=(1, 1, 1, 1)):
    return pd.DataFrame({"id": pd.Series(ids, dtype=object), "group": list("AAAA"),
        "weight": weight, "draw": [0.1, 0.2, 0.3, 0.4], "wealth": [0.0, 5.0, 9.0, 20.0]})

def fit(rows, index=FLAT, year=2022, totals=None, min_known=1):
    return fit_ranks(rows, key="id", amounts=(RankedAmount("wealth", draw="draw", dollar_year=year, index=index),),
                     totals=totals or {}, min_known=min_known)

def later(rows):
    return rows[["id", "group", "weight"]].assign(changed=False)

@pytest.mark.parametrize("flag", [True, False, np.True_, np.False_])
def test_flags_are_no_key(flag):
    good = start([5, 1, 0, 7])
    ranks = fit(good)
    bad = later(good)
    bad["id"] = pd.Series([5, flag, 8, 7], dtype=object)
    for call in (lambda: age_amounts(ranks, bad, 2030), lambda: fit(start([5, flag, 8, 7]))):
        with pytest.raises(RankAgeingError) as caught:
            call()
        assert caught.value.code == "KEY_INVALID"

@pytest.mark.parametrize("year", [math.nan, 2030.5, True, np.float64("nan")])
def test_no_unknown_year(year):
    rows = start([1, 2, 3, 4])
    with pytest.raises(RankAgeingError):
        age_amounts(fit(rows), later(rows), year)
    with pytest.raises(RankAgeingError):
        fit(rows, year=year)

def test_short_floats_rank_as_long_ones():
    short = np.array([0.1, 0.7, 1 / 3, 1 / 7], dtype=np.float32)
    one = fit(start([1, 2, 3, 4], short)).ranks["rank"].tolist()
    two = fit(start([1, 2, 3, 4], short.astype(float))).ranks["rank"].tolist()
    assert one == two
    w = [Fraction(float(x)) for x in short]
    exact = [float((sum(w[:i]) + w[i] / 2) / sum(w)) for i in range(4)]
    assert one == pytest.approx(exact, abs=1e-15)

@pytest.mark.parametrize("value", [True, math.nan, 0.0, None])
def test_no_bad_index(value):
    with pytest.raises(RankAgeingError):
        fit(start([1, 2, 3, 4]), index=FLAT | {2025: value})

def test_no_amount_without_the_state_aged():
    rows = start([1, 2, 3, 4])
    rows.loc[2, "wealth"] = np.nan
    ranks = fit(rows, totals={"sum": {"wealth": 1}})
    after = later(rows)
    after["changed"] = [True, False, False, False]
    after["group"] = ["A", None, "A", "A"]
    aged = age_amounts(ranks, after, 2030).amounts
    assert (aged["wealth"].notna() == (aged["wealth_state"] == "aged")).all()
    assert aged["wealth"].isna().tolist() == aged["sum"].isna().tolist() == [True, True, True, False]
