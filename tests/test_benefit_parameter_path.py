"""Test the benefit parameters to 2100.

The baselines and amounts come from the repository's committed tables. The
invented baselines keep the actual past and draw everything after it.
"""

from __future__ import annotations

import ast
import json
import math
from collections import defaultdict
from dataclasses import FrozenInstanceError, dataclass, field, replace
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from populace_dynamics import benefit_parameter_path as module
from populace_dynamics.baselines import get_baseline
from populace_dynamics.baselines.base import replace_awi
from populace_dynamics.benefit_parameter_path import (
    ParameterPathRefusal,
    YearAmounts,
    build_parameter_path,
    contribution_base,
    tr2026_source_pins,
)
from populace_dynamics.cola_track_a.statutory import captured_ssa_parameters
from populace_dynamics.data import tr2008, tr2026
from populace_dynamics.estimates.parameters import COLASeries
from populace_dynamics.track_b.gross_benefits import (
    family_maximum_bend_points,
)
from populace_dynamics.track_b.ret_params import (
    ParameterValue,
    ProjectionInputs,
    SourcePin,
)
from tests.baselines.test_baseline_invariants import invented_base_params

_PIN = (
    SourcePin(
        "https://example.org/invented", "2026-12-24T00:00:00Z", "0" * 64
    ),
)
_PINS = {"wage_index_pins": _PIN, "increase_pins": _PIN}
#: SSA's published bases, 1994 to 2026, in hundreds of dollars.
_PUBLISHED = dict(
    zip(
        range(1994, 2027),
        (
            *(606, 612, 627, 654, 684, 726, 762, 804, 849, 870, 879, 900),
            *(942, 975, 1020, 1068, 1068, 1068, 1101, 1137, 1170, 1185),
            *(1185, 1272, 1284, 1329, 1377, 1428, 1470, 1602, 1686, 1761),
            1845,
        ),
        strict=True,
    )
)
_YEARS = range(2000, 2101)


def _params():
    """Give the invented parameters SSA's published bases."""
    published = {year: 100.0 * base for year, base in _PUBLISHED.items()}
    return replace(invented_base_params(), wage_base=published)


def _path(baseline="tr2026_intermediate", params=None):
    if isinstance(baseline, str):
        baseline = get_baseline(baseline)
    return build_parameter_path(baseline, params or _params(), **_PINS)


@pytest.fixture(scope="module")
def trustees():
    return _path()


@dataclass(frozen=True)
class _Invented:
    """An invented baseline: the actual past, then the given paths.

    ``rates`` replaces increases by fractions of one, as they are, and
    ``inside`` replaces wage indexes in ``ssa_parameters`` alone.
    """

    wages: dict[int, float]
    percent: dict[int, float]
    name: str = "invented"
    vintage: str = "invented vintage"
    rates: dict[int, float] = field(default_factory=dict)
    inside: dict[int, float] = field(default_factory=dict)

    def awi(self, first, last):
        return {year: self.wages[year] for year in range(first, last + 1)}

    def cola_rates(self, first, last):
        years = range(1979, last + 1)
        rates = {y: self.percent[y] / 100 for y in years}
        return COLASeries({**rates, **self.rates}, {})

    def ssa_parameters(self, params):
        wages = {**self.awi(1975, 2100), **self.inside}
        return replace_awi(params, wages, revision_suffix="invented")


def _actual():
    wages = {entry.year: entry.amount for entry in tr2026.awi(1975, 2024)}
    percent = {
        entry.determination_year: entry.percent
        for entry in tr2026.cola_path(1979, 2025)
    }
    return wages, percent


def _drawn(rng, wages=None, percent=None, first=None) -> _Invented:
    """Draw everything after the past, or from ``first`` on."""
    if wages is None:
        wages, percent = _actual()
    wages = {y: w for y, w in wages.items() if y < (first or 2025)}
    percent = {y: p for y, p in percent.items() if y < (first or 2026)}
    for year in range(max(wages) + 1, 2101):
        growth = 1 + rng.normal(0.03, 0.05)
        wages[year] = round(wages[year - 1] * growth, 2)
    for year in range(max(percent) + 1, 2101):
        percent[year] = float(rng.choice([0.0, 1.0, 2.4, 5.0]))
    return _Invented(wages, percent)


@pytest.fixture(scope="module")
def six():
    rng = np.random.default_rng(20261224)
    return [_drawn(rng) for _ in range(6)]


# Worked by hand.

_ROWS = [
    YearAmounts(
        *(2026, "published", 184_500, (1_286, 7_749)),
        *((1_643, 2_371, 3_093), 24_480, 65_160),
    ),
    YearAmounts(
        *(2027, "projected", 190_200, (1_326, 7_991)),
        *((1_694, 2_445, 3_189), 25_200, 67_200),
    ),
    YearAmounts(
        *(2028, "projected", 198_900, (1_385, 8_348)),
        *((1_770, 2_555, 3_332), 26_400, 70_200),
    ),
    YearAmounts(
        *(2100, "projected", 2_624_700, (18_284, 110_214)),
        *((23_363, 33_725, 43_984), 348_240, 926_880),
    ),
]


@pytest.mark.parametrize("row", _ROWS, ids=lambda row: str(row.year))
def test_rows_worked_by_hand(trustees, row):
    assert trustees.for_year(row.year) == row


def test_the_published_bases_come_back(trustees):
    for year in range(2000, 2027):
        row = trustees.for_year(year)
        assert row.contribution_base == 100 * _PUBLISHED[year]
        assert row.status == "published"
    for year, base in _PUBLISHED.items():
        assert trustees.ssa.wage_base_for(year) == 100 * base


def test_the_captured_parameters_give_the_same_rows(trustees):
    captured = _path(params=captured_ssa_parameters())
    assert captured.dropped_bases == {}
    for year in _YEARS:
        assert captured.for_year(year) == trustees.for_year(year)


def test_the_other_baseline_has_the_same_past(trustees):
    other = _path("cbo2026_long_term")
    assert other.baseline == "cbo2026_long_term"
    for year in range(2000, 2027):
        assert other.for_year(year) == trustees.for_year(year)
    assert other.for_year(2060) != trustees.for_year(2060)


def test_the_path_names_its_baseline(trustees):
    baseline = get_baseline("tr2026_intermediate")
    assert trustees.baseline == "tr2026_intermediate"
    assert trustees.vintage == baseline.vintage
    assert trustees.ssa.pe_us_revision == (
        baseline.ssa_parameters(_params()).pe_us_revision
        + "+contribution_base_tr2026_intermediate"
    )
    assert trustees.ssa.nawi[2050] == baseline.awi(2050, 2050)[2050]
    assert trustees.increases == baseline.cola_rates(2023, 2100)
    assert max(trustees.ssa.wage_base) == 2100
    for year in _YEARS:
        row = trustees.for_year(year)
        assert trustees.ssa.wage_base_for(year) == row.contribution_base
        ret = trustees.exempt_amounts.for_year(year)
        assert ret.lower_exempt_amount.value == row.exempt_amount_lower
        projected = ret.lower_exempt_amount.status == "projected"
        assert projected == (row.status == "projected") == (year > 2026)
    assert ret.vintage == "tr2026_intermediate"
    with pytest.raises(FrozenInstanceError):
        trustees.baseline = "other"


def test_the_given_parameters_stay_as_they_are():
    params = _params()
    before = dict(params.wage_base)
    _path(params=params)
    assert params.wage_base == before


def test_the_path_keeps_its_own_copies(six):
    params = _params()
    ssa = six[0].ssa_parameters(params)
    increases = six[0].cola_rates(2023, 2100)

    class Sharing:
        """Hands out the same objects each time."""

        name, vintage = "sharing", "invented"
        awi = staticmethod(six[0].awi)

        def cola_rates(self, first, last):
            return increases

        def ssa_parameters(self, params):
            return ssa

    path = _path(Sharing(), params)

    def everything():
        return [
            (path.for_year(year), path.december_percent(year))
            for year in _YEARS
        ]

    before = everything()
    for mapping in (
        increases.by_determination_year,
        ssa.nawi,
        ssa.wage_base,
        params.wage_base,
    ):
        for year in list(mapping):
            mapping[year] = 0.0
    increases.provenance["changed"] = True
    assert everything() == before
    assert "changed" not in path.increases.provenance


def test_the_mappings_of_the_path_are_read_only(six):
    # Those inside ssa aren't: the benefit formulas ask for built-in dicts.
    path = _path(six[0])
    assert type(path.ssa.nawi) is type(path.ssa.wage_base) is dict
    for mapping in (
        path.increases.by_determination_year,
        path.exempt_amounts.years,
        path.dropped_bases,
    ):
        with pytest.raises(TypeError):
            mapping[2030] = 0.0


# The five planted faults, a test each.


def test_the_base_uses_the_wage_index_of_two_years_before(trustees):
    # 2026's index would give 198,900 a year early.
    assert trustees.for_year(2027).contribution_base == 190_200


def test_a_year_without_an_increase_keeps_the_base():
    wage = Fraction("41334.97")
    assert contribution_base(106_800, wage, Fraction(0)) == 106_800
    assert contribution_base(106_800, wage, Fraction(1)) == 109_200


def test_a_half_rounds_up():
    wage = Fraction(1_455_252_399, 20_200)
    assert 60_600 * wage / Fraction("22935.42") == 190_350
    assert contribution_base(184_500, wage, Fraction(2)) == 190_500
    below = wage - Fraction(1, 10**9)
    assert contribution_base(184_500, below, Fraction(2)) == 190_200


def test_later_entries_of_another_forecast_are_dropped(trustees):
    params = replace(
        _params(), wage_base={**_params().wage_base, 2027: 190_800.0}
    )
    path = _path(params=params)
    assert dict(path.dropped_bases) == {2027: 190_800.0}
    assert path.for_year(2027).contribution_base == 190_200
    assert path.ssa.wage_base[2027] == 190_200
    assert dict(trustees.dropped_bases) == {}


def test_the_base_never_falls():
    wage = Fraction(69_000)
    assert contribution_base(182_100, wage, Fraction(2)) == 182_400
    assert contribution_base(184_500, wage, Fraction(2)) == 184_500


def test_an_increase_in_percent_is_exact_and_rounded_to_a_tenth(six):
    # 20 CFR 404.275(c) makes 3.2 of 3.15 percent, and a half always goes up.
    drawn = {2030: 3.15, 2031: 3.25, 2032: 2.349, 2033: 0.0, 2100: 1.26}
    path = _path(replace(six[0], percent={**six[0].percent, **drawn}))
    rounded = {
        2030: Fraction(16, 5),
        2031: Fraction(33, 10),
        2032: Fraction(23, 10),
        2033: Fraction(0),
        2100: Fraction(13, 10),
    }
    for year, percent in rounded.items():
        given = path.december_percent(year)
        assert type(given) is Fraction
        assert given == percent


def test_a_projected_increase_is_rounded_once(six):
    rounded = {
        0.02249999999: Fraction(11, 5),
        0.0225: Fraction(23, 10),
        0.024000000000000004: Fraction(12, 5),
        # A rate is the decimal that it prints as: 2.05 / 100 lies just
        # below the half, and a baseline that means 0.0205 has to say so.
        2.05 / 100: Fraction(2),
        0.0205: Fraction(21, 10),
    }
    for rate, percent in rounded.items():
        path = _path(
            replace(six[0], rates={2026: rate, 2030: rate, 2100: rate})
        )
        assert path.december_percent(2026) == percent
        assert path.december_percent(2030) == percent
        assert path.december_percent(2100) == percent


def test_numpy_floats_are_read_as_floats(six):
    path = _path(replace(six[0], rates={2030: 0.027}))
    percent = {y: np.float64(p) for y, p in six[0].percent.items()}
    wages = {y: np.float64(w) for y, w in six[0].wages.items()}
    given = _path(_Invented(wages, percent, rates={2030: np.float64(0.027)}))
    assert given.december_percent(2030) == Fraction(27, 10)
    for year in _YEARS:
        assert given.for_year(year) == path.for_year(year)
        assert given.december_percent(year) == path.december_percent(year)


def test_numpy_numbers_inside_ssa_become_built_in_ones(six):
    # The family maximum's formula refuses a NumPy number in the wages.
    def as_numpy(series):
        return {np.int64(y): np.float64(v) for y, v in series.items()}

    class Arrays(_Invented):
        def ssa_parameters(self, params):
            ssa = super().ssa_parameters(params)
            return replace(ssa, nawi=as_numpy(ssa.nawi))

    params = _params()
    # The base of 2027 has to be dropped.
    bases = as_numpy({**params.wage_base, 2027: 190_800})
    given = replace(params, wage_base=bases)
    path = _path(six[0], params)
    other = _path(Arrays(six[0].wages, six[0].percent), given)
    for year in _YEARS:
        assert other.for_year(year) == path.for_year(year)
    for series in (other.ssa.nawi, other.ssa.wage_base, other.dropped_bases):
        assert {(type(y), type(v)) for y, v in series.items()} == {
            (int, float)
        }


def test_the_actual_december_increases_in_percent_come_back(trustees):
    for year, percent in _actual()[1].items():
        if year >= 1983:
            assert trustees.december_percent(year) == Fraction(repr(percent))


@pytest.mark.parametrize("year", [1979, 1982, 2101])
def test_a_year_without_a_december_increase_is_refused(trustees, year):
    # Through 1982 benefits rose in June.
    assert str(year) in _refused(
        "outside_path", trustees.december_percent, year
    )


# Properties on invented baselines.


def test_no_amount_falls_or_moves_without_an_increase(six):
    still = 0
    for baseline in six:
        path = _path(baseline)
        for year in range(2001, 2101):
            before, row = path.for_year(year - 1), path.for_year(year)
            pairs = [
                (getattr(before, name), getattr(row, name))
                for name in (
                    "contribution_base",
                    "exempt_amount_lower",
                    "exempt_amount_higher",
                )
            ]
            assert all(old <= new for old, new in pairs)
            if baseline.percent[year - 1] == 0:
                still += 1
                assert all(old == new for old, new in pairs)
    assert still > 50


def test_bend_points_need_no_increase(six):
    fell = 0
    for baseline in six:
        path = _path(baseline)
        zeroed = {
            year: percent if year < 2026 else 0.0
            for year, percent in baseline.percent.items()
        }
        without = _path(replace(baseline, percent=zeroed))
        for year in _YEARS:
            one, two = path.for_year(year), without.for_year(year)
            assert one.pia_bend_points == two.pia_bend_points
            assert (
                one.family_maximum_bend_points
                == two.family_maximum_bend_points
            )
        fell += any(
            path.for_year(y).pia_bend_points
            < path.for_year(y - 1).pia_bend_points
            for y in range(2027, 2101)
        )
    assert fell


@pytest.mark.parametrize("change", [2026, 2027, 2040, 2099])
def test_the_future_changes_no_earlier_row(six, change):
    rng = np.random.default_rng(change)
    for baseline in six:
        other = _drawn(rng, baseline.wages, baseline.percent, change)
        assert other.wages[change] != baseline.wages[change]
        one, two = _path(baseline), _path(other)
        for year in range(2000, change + 1):
            assert one.for_year(year) == two.for_year(year)


# An independent comparison: the 2008 Trustees' own projected bases.


@pytest.mark.parametrize("name", ["intermediate", "low_cost", "high_cost"])
def test_the_2008_trustees_printed_the_same_bases(name):
    printed = tr2008.contribution_benefit_base_path(
        2009, 2017, alternative=name
    )
    base, ours = 102_000, []
    for year in range(2009, 2018):
        wage = tr2008.awi(year - 2, alternative=name)
        increase = tr2008.cola_percent(year - 1, alternative=name)
        base = contribution_base(
            base, Fraction(repr(wage)), Fraction(repr(increase))
        )
        ours.append(base)
    assert ours == [entry.amount for entry in printed]


# Pins.


def test_the_trustees_pins_come_from_the_committed_record():
    wages, increases = tr2026_source_pins()
    record = json.loads((tr2026.DATA_DIR / "sources.json").read_text())
    for pins, names in (
        (wages, ["lr6g1.html"]),
        (increases, ["V_C_prog.html", "lr5b1.html"]),
    ):
        assert [pin.sha256 for pin in pins] == [
            record["sources"][name]["sha256"] for name in names
        ]
        assert [pin.retrieved_at for pin in pins] == [
            "2026-10-01T00:00:00Z" for _ in names
        ]
    path = build_parameter_path(
        get_baseline("tr2026_intermediate"),
        _params(),
        wage_index_pins=wages,
        increase_pins=increases,
    )
    amount = path.exempt_amounts.for_year(2100).lower_exempt_amount
    assert set(wages + increases) <= set(amount.sources)


def test_each_input_carries_its_own_pins(six):
    wage_pin, increase_pin = (
        SourcePin(f"https://example.org/{name}", _PIN[0].retrieved_at, 64 * d)
        for name, d in (("wages", "1"), ("increases", "2"))
    )
    path = build_parameter_path(
        six[0],
        _params(),
        wage_index_pins=(wage_pin,),
        increase_pins=(increase_pin,),
    )
    row = path.exempt_amounts.for_year(2027)
    # A projected amount lists the wage's pins, and then the increase's.
    for amount in (row.lower_exempt_amount, row.higher_exempt_amount):
        assert amount.sources[-2:] == (wage_pin, increase_pin)
    # The fingerprint binds every value of the two series to its pins.
    wages = {
        year: ParameterValue(
            Fraction(repr(six[0].wages[year])), "projected", (wage_pin,)
        )
        for year in range(2025, 2099)
    }
    increases = {
        year: ParameterValue(
            Fraction(repr(six[0].percent[year])), "projected", (increase_pin,)
        )
        for year in range(2026, 2100)
    }
    inputs = ProjectionInputs("invented", wages, increases)
    assert row.vintage_sha256 == inputs.fingerprint


@pytest.mark.parametrize("name", list(_PINS))
@pytest.mark.parametrize("pins", [(), ("a page",), None, list(_PIN)])
def test_pins_have_to_be_a_nonempty_tuple(name, pins):
    with pytest.raises(ValueError, match=name):
        build_parameter_path(
            get_baseline("tr2026_intermediate"),
            _params(),
            **{**_PINS, name: pins},
        )


# Refusals.


def _refused(reason, call, *args, **keywords):
    with pytest.raises(ParameterPathRefusal) as caught:
        call(*args, **keywords)
    assert caught.value.reason == reason
    return str(caught.value)


def test_a_baseline_that_ends_early_is_refused(six):
    _refused("baseline_too_short", _path, "tr2008_intermediate")
    short = {y: p for y, p in six[0].percent.items() if y < 2100}
    _refused("baseline_too_short", _path, replace(six[0], percent=short))


@pytest.mark.parametrize(
    ("series", "year"),
    [("wages", 1975), ("wages", 2024), ("percent", 1979), ("percent", 2025)],
)
def test_another_past_is_refused(six, series, year):
    changed = dict(getattr(six[0], series))
    changed[year] = round(changed[year] + 0.1, 2)
    message = _refused(
        "past_differs", _path, replace(six[0], **{series: changed})
    )
    assert str(year) in message


def test_the_last_actual_values_are_the_last_ones_checked(six):
    wages = {**six[0].wages, 2025: 70_000.0}
    percent = {**six[0].percent, 2026: 1.0}
    _path(replace(six[0], wages=wages, percent=percent))


@pytest.mark.parametrize("year", [1994, 1995, 2010, 2026])
def test_another_published_base_is_refused(year):
    bases = {**_params().wage_base, year: 99_900.0}
    message = _refused(
        "published_base_differs",
        _path,
        params=replace(_params(), wage_base=bases),
    )
    assert str(year) in message


@pytest.mark.parametrize("bases", [{}, {2000: 76_200.0}, {1937: 3_000.0}])
def test_missing_published_bases_are_refused(bases):
    _refused(
        "published_base_differs",
        _path,
        params=replace(_params(), wage_base=bases),
    )


def test_bases_that_end_before_2026_are_refused():
    bases = {y: b for y, b in _params().wage_base.items() if y < 2026}
    message = _refused(
        "published_base_differs",
        _path,
        params=replace(_params(), wage_base=bases),
    )
    assert "2026" in message


def test_a_bend_point_on_a_half_dollar_is_refused(six):
    wages = {**six[0].wages, 2026: 83_125.24}
    assert Fraction("83125.24") * 1085 / Fraction("9779.44") == Fraction(
        "9222.5"
    )
    message = _refused(
        "bend_points_differ", _path, replace(six[0], wages=wages)
    )
    assert "2028" in message
    assert "9223" in message.replace(",", "")


def test_the_bend_points_of_the_last_year_are_checked(six):
    # Five times the wage index above, so 2100's second point is 46,112.50.
    wages = {**six[0].wages, 2098: 415_626.20}
    message = _refused(
        "bend_points_differ", _path, replace(six[0], wages=wages)
    )
    assert "2100" in message


def test_an_increase_of_a_twentieth_of_a_percent_counts(six):
    # 20 CFR 404.275(c) rounds "0.05 percent and above" up to 0.1 percent.
    wage = Fraction(75_000)
    assert contribution_base(184_500, wage, Fraction("0.05")) == 198_300
    path = _path(replace(six[0], rates={2030: 0.0005, 2100: 0.0005}))
    assert path.december_percent(2030) == Fraction(1, 10)
    assert path.december_percent(2100) == Fraction(1, 10)
    whole = _path(replace(six[0], rates={2030: 0.01}))
    assert path.for_year(2031) == whole.for_year(2031)


def test_an_increase_that_rounds_to_zero_is_refused(six):
    wage = Fraction(75_000)
    below = Fraction("0.05") - Fraction(1, 10**9)
    for percent in (Fraction(1, 10**9), below):
        _refused(
            "increase_rounds_to_zero",
            contribution_base,
            *(184_500, wage, percent),
        )
    # A rate of 1e-11 is a billionth of a percent, not zero.
    for rate in (1e-11, 0.0004, math.nextafter(0.0005, 0)):
        _refused(
            "increase_rounds_to_zero",
            _path,
            replace(six[0], rates={2030: rate}),
        )


# The increase of December 2100 moves no base in the path.
@pytest.mark.parametrize("year", [2026, 2030, 2099, 2100])
def test_every_increase_through_2100_is_checked(six, year):
    message = _refused(
        "increase_rounds_to_zero",
        _path,
        replace(six[0], rates={year: 0.0004}),
    )
    assert str(year) in message
    with pytest.raises(ValueError, match=str(year)) as caught:
        _path(replace(six[0], rates={year: -0.001}))
    assert not isinstance(caught.value, ParameterPathRefusal)


def test_a_family_maximum_on_another_wage_is_refused(six):
    # A quarter off the wage index of 2005 leaves both bend points of the
    # primary insurance amount, and moves one of the family maximum.
    assert six[0].wages[2005] == 36_952.94
    other = replace(six[0], inside={2005: 36_952.69})
    points = {}
    for baseline in (six[0], other):
        ssa = baseline.ssa_parameters(_params())
        assert ssa.bend_points(2007) == (680, 4_100)
        points[baseline is other] = family_maximum_bend_points(2007, ssa)
    assert points == {False: (869, 1255, 1636), True: (869, 1254, 1636)}
    assert "2005" in _refused("wage_series_differs", _path, other)


@pytest.mark.parametrize("year", [1975, 1977, 2024, 2025, 2098, 2100])
def test_a_wage_index_that_ssa_holds_otherwise_is_refused(six, year):
    wage = round(six[0].wages[year] + 0.01, 2)
    message = _refused(
        "wage_series_differs", _path, replace(six[0], inside={year: wage})
    )
    assert str(year) in message


def test_a_missing_wage_index_inside_ssa_is_refused_by_name(six):
    class Missing(_Invented):
        def ssa_parameters(self, params):
            ssa = super().ssa_parameters(params)
            return replace(ssa, nawi={**ssa.nawi, 2050: math.nan})

    message = _refused(
        "wage_series_differs", _path, Missing(six[0].wages, six[0].percent)
    )
    assert "of 2050 isn't a number: nan" in message


@pytest.mark.parametrize("year", [1975, 1977, 2050, 2099, 2100])
def test_a_wage_year_missing_from_ssa_is_refused_by_name(six, year):
    class Without(_Invented):
        def ssa_parameters(self, params):
            ssa = super().ssa_parameters(params)
            kept = {y: wage for y, wage in ssa.nawi.items() if y != year}
            return replace(ssa, nawi=kept)

    message = _refused(
        "wage_series_differs", _path, Without(six[0].wages, six[0].percent)
    )
    assert f"{year}: (None" in message


@pytest.mark.parametrize("series", ["wages", "percent"])
def test_a_baseline_with_a_missing_number_is_refused_by_name(six, series):
    broken = {**getattr(six[0], series), 2050: math.nan}
    message = _refused(
        "baseline_too_short", _path, replace(six[0], **{series: broken})
    )
    assert "of 2050 isn't a number" in message


# Reading the given series: the path gets the caller's own objects.

_SERIES = ("wages", "increases", "wage_base", "nawi")
#: The reason for an amount that is missing or isn't a number.
_REASONS = {
    "wages": "baseline_too_short",
    "increases": "baseline_too_short",
    "wage_base": "published_base_differs",
    "nawi": "wage_series_differs",
}


def _series(baseline, name):
    """One of the four series that the path reads, as a new dict."""
    if name == "wage_base":
        return dict(_params().wage_base)
    if name == "nawi":
        return dict(baseline.ssa_parameters(_params()).nawi)
    if name == "wages":
        return baseline.awi(1975, 2100)
    return dict(baseline.cola_rates(2023, 2100))


def _reading(baseline, **given):
    """Build a path that reads the given objects themselves."""
    series = {name: _series(baseline, name) for name in _SERIES} | given
    ssa = replace(baseline.ssa_parameters(_params()), nawi=series["nawi"])
    handing = SimpleNamespace(
        name="handing",
        vintage="invented",
        awi=lambda first, last: series["wages"],
        cola_rates=lambda first, last: COLASeries(series["increases"], {}),
        ssa_parameters=lambda params: ssa,
    )
    return _path(handing, replace(_params(), wage_base=series["wage_base"]))


def _numbers(path):
    return [
        (path.for_year(year), path.december_percent(year)) for year in _YEARS
    ]


@pytest.mark.parametrize(
    ("name", "years"),
    [
        ("wages", (1975, 2032, 2100)),
        ("increases", (1979, 2032, 2100)),
        ("nawi", (1975, 2032, 2100)),
    ],
)
def test_a_missing_year_is_never_read_as_zero(six, name, years):
    whole = defaultdict(float, _series(six[0], name))
    assert _numbers(_reading(six[0], **{name: whole})) == _numbers(
        _path(six[0])
    )
    for year in years:
        given = defaultdict(float, _series(six[0], name))
        del given[year]
        length = len(given)
        message = _refused(_REASONS[name], _reading, six[0], **{name: given})
        assert str(year) in message
        assert year not in given
        assert len(given) == length


@pytest.mark.parametrize("first", [True, False])
@pytest.mark.parametrize(
    ("name", "year", "amount"),
    [
        ("wages", 2040.5, 80_000.0),
        ("increases", 2030.5, 0.02),
        ("wage_base", 2026.25, 150_000.0),
        # This wage leaves both bend points of the primary insurance amount.
        ("nawi", 2005.25, 36_952.69),
    ],
)
def test_a_year_that_is_not_whole_is_refused(six, name, year, amount, first):
    series, odd = _series(six[0], name), {year: amount}
    given = {**odd, **series} if first else {**series, **odd}
    message = _refused("year_not_whole", _reading, six[0], **{name: given})
    assert repr(year) in message


@pytest.mark.parametrize("name", _SERIES)
@pytest.mark.parametrize("kind", [float, str, np.float64])
def test_a_year_of_another_type_is_refused(six, name, kind):
    series = _series(six[0], name)
    amount = series.pop(2026)
    given = {**series, kind(2026): amount}
    message = _refused("year_not_whole", _reading, six[0], **{name: given})
    assert "2026" in message
    # True counts as 1 elsewhere in Python.
    given = {**series, 2026: amount, True: amount}
    message = _refused("year_not_whole", _reading, six[0], **{name: given})
    assert "True" in message


@pytest.mark.parametrize("name", _SERIES)
def test_a_year_given_twice_is_refused(six, name):
    class Twice(dict):
        def items(self):
            return [*super().items(), (np.int64(2026), self[2026])]

    given = Twice(_series(six[0], name))
    if name == "increases":
        # COLASeries looks each of its years up by itself.
        class Doubled(COLASeries):
            def items(self):
                return self.by_determination_year.items()

        baseline = replace(six[0])
        object.__setattr__(
            baseline, "cola_rates", lambda first, last: Doubled(given, {})
        )
        message = _refused("year_given_twice", _path, baseline)
    else:
        message = _refused(
            "year_given_twice", _reading, six[0], **{name: given}
        )
    assert "2026" in message


@pytest.mark.parametrize("name", _SERIES)
@pytest.mark.parametrize(
    "amount",
    [
        *(None, "0.02", True, np.True_, 1j),
        *(math.nan, math.inf, -math.inf, np.float64("nan")),
        *(Decimal("NaN"), Decimal("sNaN")),
    ],
    ids=repr,
)
def test_an_amount_that_is_no_number_is_refused(six, name, amount):
    # No base after 2026 is compared, and no wage after 2098 is used.
    year = 2100
    given = {**_series(six[0], name), year: amount}
    message = _refused(_REASONS[name], _reading, six[0], **{name: given})
    assert f"of {year} isn't a number: {amount!r}" in message


def test_exact_numbers_are_read_as_well(six):
    wages = _series(six[0], "wages")
    given = {
        "wages": {y: Fraction(repr(w)) for y, w in wages.items()},
        "increases": {
            y: Decimal(repr(rate))
            for y, rate in _series(six[0], "increases").items()
        },
        "wage_base": {
            np.int64(y): int(base)
            for y, base in _series(six[0], "wage_base").items()
        },
    }
    path = _reading(six[0], **given)
    assert _numbers(path) == _numbers(_path(six[0]))
    for series in (path.ssa.nawi, path.ssa.wage_base, path.increases):
        assert {(type(y), type(v)) for y, v in series.items()} == {
            (int, float)
        }


@pytest.mark.parametrize(
    ("year", "wage"), [(2099, 0.0), (2100, -1.0), (2100, 0), (2099, -0.01)]
)
def test_a_wage_index_that_is_not_positive_is_refused(six, year, wage):
    # No amount of the path uses the last two wage indexes.
    given = {
        name: {**_series(six[0], name), year: wage}
        for name in ("wages", "nawi")
    }
    message = _refused("wage_not_positive", _reading, six[0], **given)
    assert f"of {year} is" in message
    for series in given.values():
        series[year] = 0.01
    assert _numbers(_reading(six[0], **given)) == _numbers(_path(six[0]))


@pytest.mark.parametrize("year", [2025, 2050, 2098])
@pytest.mark.parametrize("wage", [0.0, -1.0])
def test_a_wage_index_that_a_base_uses_is_refused_by_name(six, year, wage):
    given = {
        name: {**_series(six[0], name), year: wage}
        for name in ("wages", "nawi")
    }
    message = _refused("wage_not_positive", _reading, six[0], **given)
    assert f"handing's wage index of {year} is {wage}" in message


def test_an_early_wage_index_inside_ssa_is_positive_too(six):
    given = {**_series(six[0], "nawi"), 1960: 0.0}
    message = _refused("wage_not_positive", _reading, six[0], nawi=given)
    assert "of 1960 is" in message


def test_a_base_before_1994_only_has_to_be_a_number(six):
    # No published base before 1994 is compared.
    given = {**_series(six[0], "wage_base"), 1960: 0.0}
    path = _reading(six[0], wage_base=given)
    assert path.ssa.wage_base[1960] == 0
    message = _refused(
        "published_base_differs",
        _reading,
        six[0],
        wage_base={**given, 1960: None},
    )
    assert "of 1960 isn't a number" in message


def test_a_baseline_cannot_change_the_checked_bases(six):
    class Changing(_Invented):
        def ssa_parameters(self, params):
            params.wage_base[2026] = 150_000.0
            return super().ssa_parameters(params)

    params = _params()
    path = _path(Changing(six[0].wages, six[0].percent), params)
    assert path.ssa.wage_base[2026] == 184_500
    assert params.wage_base == _params().wage_base


@pytest.mark.parametrize("name", ["tr2026_intermediate", "cbo2026_long_term"])
def test_the_2026_baselines_hold_one_wage_series(name):
    baseline = get_baseline(name)
    wages = baseline.awi(1975, 2100)
    path = _path(name)
    assert {year: path.ssa.nawi[year] for year in wages} == wages


@pytest.mark.parametrize("name", ["tr2026_intermediate", "cbo2026_long_term"])
def test_the_2026_baselines_have_the_same_decembers_in_decimals(name):
    rates = get_baseline(name).cola_rates(2023, 2100)
    path = _path(name)
    for year in range(2026, 2101):
        exact = Decimal(repr(rates[year])) * 100
        tenth = exact.quantize(Decimal("0.1"), ROUND_HALF_UP)
        assert path.december_percent(year) == Fraction(tenth)
        # Taking binary noise away first would change none of them.
        smooth = Decimal(repr(round(rates[year] * 100, 8)))
        assert smooth.quantize(Decimal("0.1"), ROUND_HALF_UP) == tenth


@pytest.mark.parametrize("year", [1999, 2101, 0, -1])
def test_a_year_outside_the_path_is_refused(trustees, year):
    _refused("outside_path", trustees.for_year, year)


@pytest.mark.parametrize(
    ("prior", "wage", "increase"),
    [
        (184_500, Fraction(0), Fraction(1)),
        (184_500, Fraction(-1), Fraction(0)),
        (184_500, Fraction(70_000), Fraction(-1, 10)),
        (0, Fraction(70_000), Fraction(1)),
        (-300, Fraction(70_000), Fraction(1)),
        (184_600, Fraction(70_000), Fraction(0)),
        (184_500.0, Fraction(70_000), Fraction(0)),
        (True, Fraction(70_000), Fraction(0)),
        (184_500, 70_000.0, Fraction(1)),
        (184_500, Fraction(70_000), 1.0),
    ],
)
def test_impossible_inputs_are_value_errors(prior, wage, increase):
    with pytest.raises(ValueError) as caught:
        contribution_base(prior, wage, increase)
    assert not isinstance(caught.value, ParameterPathRefusal)


def test_the_module_leaves_the_baselines_package_alone():
    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    names = [
        node.module or ""
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
    ]
    assert not any("baselines" in name for name in names)
