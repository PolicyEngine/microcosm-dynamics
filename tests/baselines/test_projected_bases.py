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
from fractions import Fraction

import numpy as np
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
    # 60,600 x 72,025.07 / 22,935.42 = 190,305.6; 300 x 634 = 190,200.
    assert baseline.ssa_parameters(_params()).wage_base_for(2027) == 190_200


def test_2035_follows_the_wage_index_of_2033():
    baseline = get_baseline("tr2026_intermediate")
    assert baseline.awi(2033, 2033) == {2033: 101_085.63}
    # 60,600 x 101,085.63 / 22,935.42 = 267,090.4; 300 x 890 = 267,000.
    assert baseline.ssa_parameters(_params()).wage_base_for(2035) == 267_000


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
    for year in range(1979, 2101):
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
