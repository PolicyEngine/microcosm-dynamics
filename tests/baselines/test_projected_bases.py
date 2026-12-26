"""Test the taxable maximum that the 2026 baselines supply after 2026.

By 42 U.S.C. 430(b) it's 60,600 dollars times the wage index of two years
before over 22,935.42, to the nearest 300, and never below the year before.
By 430(a) it moves only after a December with a benefit increase. The wage
indexes and increases come from the committed tables; the lists of earlier
bases are typed in here or invented.
"""

from __future__ import annotations

import dataclasses
import subprocess
import sys
from collections import defaultdict
from fractions import Fraction

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.baselines import get_baseline
from populace_dynamics.baselines.base import (
    replace_awi,
    with_projected_bases,
)
from populace_dynamics.benefit_parameter_path import (
    ParameterPathRefusal,
    build_parameter_path,
)
from populace_dynamics.estimates.parameters import COLASeries
from tests.baselines.test_baseline_invariants import invented_base_params
from tests.test_benefit_parameter_path import _PINS, _PUBLISHED

BOTH = ("tr2026_intermediate", "cbo2026_long_term")


def _params(bases=None):
    if bases is None:
        bases = {year: 100.0 * base for year, base in _PUBLISHED.items()}
    return dataclasses.replace(invented_base_params(), wage_base=dict(bases))


def _paths(name="tr2026_intermediate"):
    baseline = get_baseline(name)
    return (
        baseline.awi(1975, 2100),
        dict(baseline.cola_rates(2023, 2100).by_determination_year),
    )


def _project(params, awi, rates):
    return with_projected_bases(
        params, awi, COLASeries(rates, {}), revision_suffix="test"
    )


# Worked by hand.


def test_2027_follows_the_wage_index_of_2025():
    baseline = get_baseline("tr2026_intermediate")
    assert baseline.awi(2025, 2025) == {2025: 72_025.07}
    # 60,600 x 72,025.07 / 22,935.42 = 190,304.7; 300 x 634 = 190,200.
    assert baseline.ssa_parameters(_params()).wage_base_for(2027) == 190_200


def test_2035_follows_the_wage_index_of_2033():
    baseline = get_baseline("tr2026_intermediate")
    assert baseline.awi(2033, 2033) == {2033: 101_085.63}
    # 60,600 x 101,085.63 / 22,935.42 = 267,088.6; 300 x 890 = 267,000.
    assert baseline.ssa_parameters(_params()).wage_base_for(2035) == 267_000


@pytest.mark.parametrize(
    ("name", "in_2027", "in_2035"),
    [
        ("tr2026_intermediate", 190_200, 267_000),
        ("cbo2026_long_term", 192_600, 258_300),
    ],
)
def test_the_bases_of_2027_and_2035(name, in_2027, in_2035):
    params = get_baseline(name).ssa_parameters(_params())
    assert params.wage_base_for(2027) == in_2027
    assert params.wage_base_for(2035) == in_2035


def test_a_quarter_million_in_2035_counts_65_500_dollars_more():
    params = get_baseline("tr2026_intermediate").ssa_parameters(_params())
    before = min(250_000, _params().wage_base_for(2035))
    now = min(250_000, params.wage_base_for(2035))
    assert (before, now, now - before) == (184_500, 250_000, 65_500)


def test_a_december_without_an_increase_holds_the_base_for_one_year():
    awi, rates = _paths()
    usual = _project(_params(), awi, rates)
    held = _project(_params(), awi, {**rates, 2026: 0.0})
    assert held.wage_base_for(2027) == 184_500
    for year in range(2028, 2101):
        assert held.wage_base_for(year) == usual.wage_base_for(year)


def test_the_base_never_falls_when_the_wage_index_does():
    awi, rates = _paths()
    params = _project(_params(), {**awi, 2025: 60_000.0}, rates)
    # 60,600 x 60,000 / 22,935.42 = 158,532, below 2026's base.
    assert params.wage_base_for(2027) == 184_500
    assert params.wage_base_for(2028) == 198_900


def test_the_projection_stops_with_the_wage_index():
    awi, rates = _paths()
    awi = {year: amount for year, amount in awi.items() if year <= 2040}
    rates = {year: rate for year, rate in rates.items() if year < 2040}
    params = _project(_params(), awi, rates)
    assert max(params.wage_base) == 2040
    assert params.wage_base[2040] == (
        get_baseline("tr2026_intermediate")
        .ssa_parameters(_params())
        .wage_base[2040]
    )


# Both baselines.


@pytest.mark.parametrize("name", BOTH)
def test_a_baseline_and_the_parameter_path_give_the_same_bases(name):
    baseline = get_baseline(name)
    params = baseline.ssa_parameters(_params())
    path = build_parameter_path(baseline, _params(), **_PINS)
    for year in range(2000, 2101):
        assert (
            params.wage_base_for(year) == path.for_year(year).contribution_base
        )


@pytest.mark.parametrize("name", BOTH)
def test_every_base_is_a_separate_calculation_of_the_law(name):
    """The law again, in whole cents and without the module's functions."""
    baseline = get_baseline(name)
    rates = baseline.cola_rates(2023, 2100)
    bases = baseline.ssa_parameters(_params()).wage_base
    base = 184_500
    for year in range(2027, 2101):
        wage = Fraction(repr(baseline.awi(year - 2, year - 2)[year - 2]))
        steps = 60_600 * wage / (Fraction("22935.42") * 300)
        if rates[year - 1] > 0:
            base = max(base, 300 * int(steps + Fraction(1, 2)))
        assert bases[year] == base, year
        assert type(bases[year]) is float


def test_both_baselines_keep_one_past_and_never_fall():
    given = _params()
    first, second = (
        get_baseline(name).ssa_parameters(given).wage_base for name in BOTH
    )
    for year in range(1994, 2027):
        assert first[year] == second[year] == given.wage_base[year]
    for bases in (first, second):
        values = [bases[year] for year in sorted(bases)]
        assert np.all(np.diff(values) >= 0)
        assert list(bases) == sorted(bases)
        assert max(bases) == 2100


@pytest.mark.parametrize("name", BOTH)
def test_later_entries_of_the_list_go(name):
    later = {2027: 190_800.0, 2028: 200_100.0, 2150: 9_999_900.0}
    given = _params()
    longer = _params({**given.wage_base, **later})
    baseline = get_baseline(name)
    assert baseline.ssa_parameters(longer) == baseline.ssa_parameters(given)
    assert longer.wage_base[2150] == 9_999_900.0


@pytest.mark.parametrize("name", BOTH)
def test_a_list_that_stops_in_1990_keeps_its_years_to_2026(name):
    given = _params({1937: 3_000.0, 1975: 14_100.0, 1990: 51_300.0})
    params = get_baseline(name).ssa_parameters(given)
    for year in range(1937, 2027):
        assert params.wage_base_for(year) == given.wage_base_for(year)
    published = get_baseline(name).ssa_parameters(_params())
    for year in range(2027, 2101):
        assert params.wage_base_for(year) == published.wage_base_for(year)


@pytest.mark.parametrize("name", BOTH)
def test_a_list_of_changes_only_keeps_the_years_without_one(name):
    """2010, 2011 and 2016 had the maximum of the year before."""
    given = _params()
    changes = {
        year: base
        for year, base in given.wage_base.items()
        if base != given.wage_base.get(year - 1)
    }
    assert set(range(1994, 2027)) - set(changes) == {2010, 2011, 2016}
    params = get_baseline(name).ssa_parameters(_params(changes))
    assert params.wage_base_for(2010) == 106_800
    assert params.wage_base_for(2011) == 106_800
    assert params.wage_base_for(2016) == 118_500
    full = get_baseline(name).ssa_parameters(given)
    for year in range(1994, 2101):
        assert params.wage_base_for(year) == full.wage_base_for(year)


def test_only_the_wage_index_the_later_bases_and_the_name_change():
    awi, rates = _paths()
    given = _params()
    before = dataclasses.replace(given, wage_base=dict(given.wage_base))
    ours = _project(given, awi, rates)
    assert given == before
    wages_only = replace_awi(given, awi, revision_suffix="test")
    assert dataclasses.replace(ours, wage_base=given.wage_base) == wages_only


@pytest.mark.parametrize("name", BOTH)
def test_the_provenance_says_how_the_base_goes_on(name):
    text = get_baseline(name).provenance()["splices"]["taxable_maximum"]
    assert "2026" in text and "42 U.S.C. 430" in text
    assert "192,300" in text


# What it refuses.


def test_a_missing_increase_is_refused_by_year():
    awi, rates = _paths()
    for year in (2026, 2050, 2099):
        short = {y: rate for y, rate in rates.items() if y != year}
        with pytest.raises(ParameterPathRefusal, match=str(year)) as caught:
            _project(_params(), awi, short)
        assert caught.value.reason == "baseline_too_short"


@pytest.mark.parametrize("year", [1995, 2009, 2026, 2099])
def test_a_missing_increase_is_refused_in_a_dictionary_with_a_default(year):
    awi, rates = _paths()
    short = defaultdict(float, rates)
    del short[year]
    before = dict(short)
    with pytest.raises(ParameterPathRefusal, match=str(year)) as caught:
        _project(_params(), awi, short)
    assert caught.value.reason == "baseline_too_short"
    assert short == before


def test_a_dictionary_with_a_default_and_no_gap_gives_the_same_bases():
    awi, rates = _paths()
    usual = _project(_params(), awi, rates)
    given = defaultdict(float, awi), defaultdict(float, rates)
    assert _project(_params(), *given) == usual
    assert given == (awi, rates)


@pytest.mark.parametrize("year", [2009, 2026])
@pytest.mark.parametrize(
    "unknown",
    [None, float("nan"), pd.NA, pd.NaT, float("inf"), True, np.False_, "0.03"],
    ids=repr,
)
def test_an_increase_that_is_no_finite_number_is_refused(unknown, year):
    awi, rates = _paths()
    with pytest.raises(ParameterPathRefusal, match=str(year)) as caught:
        _project(_params(), awi, {**rates, year: unknown})
    assert caught.value.reason == "baseline_too_short"


def test_numbers_and_years_of_numpy_give_the_same_bases():
    awi, rates = _paths()
    held = {**rates, 2026: 0}
    wages, increases = (
        {np.int64(year): np.float64(value) for year, value in given.items()}
        for given in (awi, held)
    )
    increases[2026] = np.int64(0)
    ours = _project(_params(), wages, increases)
    assert ours == _project(_params(), awi, held)
    assert ours.wage_base_for(2027) == 184_500


@pytest.mark.parametrize("year", [1995, 2010, 2026])
def test_a_base_other_than_the_laws_is_refused_by_year(year):
    awi, rates = _paths()
    bases = {**_params().wage_base, year: 99_900.0}
    with pytest.raises(ParameterPathRefusal, match=str(year)) as caught:
        _project(_params(bases), awi, rates)
    assert caught.value.reason == "published_base_differs"


def test_a_list_without_a_base_by_2026_is_refused():
    awi, rates = _paths()
    for bases in ({}, {2027: 190_200.0}):
        with pytest.raises(ParameterPathRefusal, match="2026") as caught:
            _project(_params(bases), awi, rates)
        assert caught.value.reason == "published_base_differs"


def test_a_wage_index_that_misses_a_needed_year_is_refused():
    awi, rates = _paths()
    late = {year: amount for year, amount in awi.items() if year >= 2010}
    with pytest.raises(ParameterPathRefusal, match="1993") as caught:
        _project(_params(), late, rates)
    assert caught.value.reason == "baseline_too_short"


@pytest.mark.parametrize("default", [float, lambda: 23_132.67])
def test_a_late_wage_index_with_a_default_is_refused(default):
    awi, rates = _paths()
    late = defaultdict(default, {y: awi[y] for y in range(1994, 2101)})
    before = dict(late)
    with pytest.raises(ParameterPathRefusal, match="1993") as caught:
        _project(_params(), late, rates)
    assert caught.value.reason == "baseline_too_short"
    assert late == before


@pytest.mark.parametrize("missing", [(1980,), (2025,), (2099,), (2025, 2060)])
def test_a_gap_inside_the_wage_index_is_refused_by_year(missing):
    """Also where no taxable maximum needs the year, as 1980 and 2099."""
    awi, rates = _paths()
    short = {y: amount for y, amount in awi.items() if y not in missing}
    with pytest.raises(ParameterPathRefusal) as caught:
        _project(_params(), short, rates)
    assert caught.value.reason == "baseline_too_short"
    assert str(list(missing)) in str(caught.value)


def test_a_wage_index_that_runs_backwards_gives_the_same_bases():
    awi, rates = _paths()
    backwards = dict(sorted(awi.items(), reverse=True))
    ours = _project(_params(), backwards, rates)
    assert ours == _project(_params(), awi, rates)


@pytest.mark.parametrize("change", ["no year", "zero", "infinite"])
def test_an_empty_or_unusable_wage_index_is_an_ordinary_value_error(change):
    awi, rates = _paths()
    awi = {
        "no year": {},
        "zero": {**awi, 2025: 0.0},
        "infinite": {**awi, 2025: float("inf")},
    }[change]
    with pytest.raises(ValueError, match="awi|AWI") as caught:
        _project(_params(), awi, rates)
    assert not isinstance(caught.value, ParameterPathRefusal)


def test_increases_without_a_unit_are_refused():
    awi, rates = _paths()
    percent = {year: 100 * rate for year, rate in rates.items()}
    with pytest.raises(TypeError, match="COLASeries"):
        with_projected_bases(_params(), awi, percent, revision_suffix="test")


# One unit for increases.


@pytest.mark.parametrize("name", BOTH)
def test_percents_come_from_the_series_rounded_to_a_tenth(name):
    baseline = get_baseline(name)
    path = build_parameter_path(baseline, _params(), **_PINS)
    rates = baseline.cola_rates(2023, 2100)
    assert path.december_percent(2025) == Fraction("2.8")
    for year in range(1983, 2101):
        percent = path.december_percent(year)
        assert percent.denominator in (1, 2, 5, 10)
        assert abs(float(percent) - 100 * rates[year]) <= 0.05 + 1e-9


def test_the_docstrings_name_the_one_conversion():
    from populace_dynamics.baselines import Baseline

    for cls in (Baseline, *(type(get_baseline(name)) for name in BOTH)):
        text = " ".join(cls.cola_rates.__doc__.split())
        assert "december_percent" in text, cls


@pytest.mark.parametrize(
    "first", ["populace_dynamics.baselines", "populace_dynamics.track_b"]
)
def test_the_imports_work_in_either_order(first):
    code = (
        f"import {first}, populace_dynamics.benefit_parameter_path, "
        "populace_dynamics.baselines"
    )
    subprocess.run([sys.executable, "-c", code], check=True)
