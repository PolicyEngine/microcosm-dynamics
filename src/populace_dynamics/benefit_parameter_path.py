"""Hold the yearly benefit parameters from 2000 to 2100 for one baseline.

The amounts are the contribution and benefit base, the bend points of the
primary insurance amount and of the family maximum, and the exempt amounts
of the retirement earnings test. They are the published ones through 2026.
After that they follow from one named baseline's wage index and December
benefit increases by the law in force:

- the base: 42 U.S.C. 430(a) and (b)
- the bend points: 42 U.S.C. 415(a)(1)(B) and 403(a)(2)
- the exempt amounts: 42 U.S.C. 403(f)(8), in track_b/ret_params.py

An amount for year y takes the wage index of y-2. The base and the exempt
amounts stand still after a December without an increase; bend points don't
wait for one and can fall. The baseline arrives as an object, because no
module outside the baselines package may import that package.

A forecast isn't checked here, only the past that it has to share. After
2100 ``for_year`` refuses, but ``ssa.wage_base_for`` repeats the last base.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass, replace
from decimal import Decimal
from fractions import Fraction
from numbers import Integral, Real
from operator import index
from types import MappingProxyType
from typing import Any, Literal

from populace_dynamics.data import tr2026
from populace_dynamics.estimates.parameters import COLASeries
from populace_dynamics.ss.params import SSAParameters
from populace_dynamics.track_b.gross_benefits import (
    family_maximum_bend_points,
)
from populace_dynamics.track_b.ret_params import (
    ParameterValue,
    ProjectionInputs,
    RETParameters,
    SourcePin,
    load_ret_parameters,
)

__all__ = [
    "BenefitParameterPath",
    "ParameterPathRefusal",
    "YearAmounts",
    "build_parameter_path",
    "contribution_base",
    "tr2026_source_pins",
]

FIRST_YEAR = 2000
LAST_PUBLISHED_YEAR = 2026
LAST_YEAR = 2100
#: 42 U.S.C. 430(b): the base of 1994, times the wage index over 1992's.
_BASE_YEAR = 1994
_BASE_AMOUNT = 60_600
_BASE_WAGE_INDEX = Fraction("22935.42")
_BASE_STEP = 300
#: 42 U.S.C. 415(a)(1)(B): 1979's bend points over the wage index of 1977.
_BEND_POINTS = (180, 1_085)
_BEND_WAGE_INDEX = Fraction("9779.44")
#: The first and last years of the actual wage indexes and increases.
_ACTUAL_WAGES = (1975, 2024)
_ACTUAL_INCREASES = (1979, 2025)
#: Through 1982 benefits rose in June, and since 1983 in December.
_FIRST_DECEMBER = 1983
#: 20 CFR 404.275(c): from this many percent on, an increase rounds to 0.1.
_SMALLEST_INCREASE = Fraction("0.05")

Reason = Literal[
    "baseline_too_short",
    "past_differs",
    "published_base_differs",
    "wage_series_differs",
    "bend_points_differ",
    "increase_rounds_to_zero",
    "wage_not_positive",
    "year_not_whole",
    "year_given_twice",
    "outside_path",
]


class ParameterPathRefusal(ValueError):
    """Refuse a path that the law or the published past doesn't support."""

    def __init__(self, reason: Reason, message: str) -> None:
        super().__init__(f"{reason}: {message}")
        self.reason = reason


def _nearest(amount: Fraction, step: int = 1) -> int:
    """Round to the nearest multiple of ``step``, and a half upwards."""
    return step * math.floor(amount / step + Fraction(1, 2))


def _exact(value: object) -> bool:
    return isinstance(value, (int, Fraction)) and not isinstance(value, bool)


def _check_increase(percent: Fraction, label: str = "the increase") -> None:
    """Refuse an increase below zero, or one that rounds to nothing."""
    if not _exact(percent) or percent < 0:
        raise ValueError(f"{label} must be exact and not negative")
    if 0 < percent < _SMALLEST_INCREASE:
        raise ParameterPathRefusal(
            "increase_rounds_to_zero",
            f"{label} is {float(percent)} percent, which rounds to none at a "
            "tenth of a percent (20 CFR 404.275(c))",
        )


def contribution_base(
    prior: int, wage_index: Fraction, increase_percent: Fraction
) -> int:
    """Return a year's contribution and benefit base, in dollars a year.

    For year y, ``prior`` is the base of y-1, ``wage_index`` the national
    average wage index of y-2 and ``increase_percent`` the benefit increase
    of December y-1. Without an increase the base stays (430(a)). With one
    it's the larger of ``prior`` and the indexed 1994 base, rounded to the
    nearest $300, with a half going up (430(b)). An increase counts from
    0.05 percent on, which 20 CFR 404.275(c) rounds up to 0.1 percent; a
    smaller one is refused.
    """
    if type(prior) is not int or prior <= 0 or prior % _BASE_STEP:
        raise ValueError("the prior base must be a positive multiple of 300")
    if not _exact(wage_index) or wage_index <= 0:
        raise ValueError("the wage index must be exact and positive")
    _check_increase(increase_percent)
    if increase_percent == 0:
        return prior
    product = _BASE_AMOUNT * Fraction(wage_index) / _BASE_WAGE_INDEX
    return max(prior, _nearest(product, _BASE_STEP))


@dataclass(frozen=True)
class YearAmounts:
    """One year's amounts in whole dollars.

    Bend points are monthly amounts. The base and the exempt amounts of the
    earnings test are yearly ones.
    """

    year: int
    status: Literal["published", "projected"]
    contribution_base: int
    pia_bend_points: tuple[int, int]
    family_maximum_bend_points: tuple[int, int, int]
    exempt_amount_lower: int
    exempt_amount_higher: int


@dataclass(frozen=True)
class BenefitParameterPath:
    """The parameters of one baseline, with a row a year from 2000 to 2100.

    ``ssa`` carries the baseline's wage index and the bases, for the code
    that computes benefits. ``dropped_bases`` holds the bases after 2026
    that the given parameters had from another forecast.

    ``build_parameter_path`` copies every yearly series. The copies are
    read-only except the two inside ``ssa``, because the benefit formulas
    take nothing but built-in dicts there. ``increases.provenance`` is a
    copy too, a plain dict. What else the given objects hold is passed on:
    the two schedules by birth year in ``ssa``, and the notes nested in
    ``increases.provenance``.
    """

    baseline: str
    vintage: str
    ssa: SSAParameters
    increases: COLASeries
    exempt_amounts: RETParameters
    dropped_bases: Mapping[int, float]

    def for_year(self, year: int) -> YearAmounts:
        """Return one year's amounts, or refuse a year outside the path."""
        year = index(year)
        if not FIRST_YEAR <= year <= LAST_YEAR:
            raise ParameterPathRefusal(
                "outside_path",
                f"{year} isn't in {FIRST_YEAR} to {LAST_YEAR}",
            )
        first, second = self.ssa.bend_points(year)
        exempt = self.exempt_amounts.for_year(year)
        published = year <= LAST_PUBLISHED_YEAR
        return YearAmounts(
            year=year,
            status="published" if published else "projected",
            contribution_base=int(self.ssa.wage_base_for(year)),
            pia_bend_points=(int(first), int(second)),
            family_maximum_bend_points=family_maximum_bend_points(
                year, self.ssa
            ),
            exempt_amount_lower=int(exempt.lower_exempt_amount.value),
            exempt_amount_higher=int(exempt.higher_exempt_amount.value),
        )

    def december_percent(self, year: int) -> Fraction:
        """Return the benefit increase of December ``year`` in percent.

        It's exact and rounded to a tenth: 20 CFR 404.275(c) rounds "0.05
        percent and above to the next higher 0.1 percent", so a half goes
        up. ``increases`` holds the same series as unrounded fractions of
        one, from 1979 on. Increases before 1983 took effect in June, so
        those years are refused.
        """
        year = index(year)
        if not _FIRST_DECEMBER <= year <= LAST_YEAR:
            raise ParameterPathRefusal(
                "outside_path",
                f"December {year} isn't in {_FIRST_DECEMBER} to {LAST_YEAR}",
            )
        percent = _percent(year, self.increases[year])
        return Fraction(_nearest(percent * 10), 10)


def _wage(amount: float) -> Fraction:
    """Read a wage index as the decimal that it prints as."""
    return Fraction(repr(float(amount)))


def _percent(year: int, rate: float) -> Fraction:
    """Read an increase, given as a fraction of one, in percent.

    The history holds 14.3 percent as 0.14300000000000002, so rounding
    takes the binary noise away in the years with actual increases. A later
    rate is exactly the decimal that it prints as, because rounding it here
    and then to a tenth could cross a half. So a baseline has to round its
    own rates: 2.05 / 100 prints as 0.020499999999999997 and gives 2.0, where
    0.0205 gives 2.1.
    """
    if year <= _ACTUAL_INCREASES[1]:
        return Fraction(repr(round(float(rate) * 100, 8)))
    return Fraction(repr(float(rate))) * 100


def _yearly(
    what: str, series: Mapping[int, float], reason: Reason
) -> dict[int, float]:
    """Copy a yearly series in built-in numbers, as benefit formulas need.

    The checks and the path use this copy, not the series given. Looking a
    missing year up in a ``defaultdict`` would fill it with zero. A year that
    isn't an integer is refused, because ``int`` would lay it over another
    one. So is a year that stands there twice, and for ``reason`` an amount
    that isn't a finite number.
    """
    copy: dict[int, float] = {}
    for given, amount in series.items():
        if isinstance(given, bool) or not isinstance(given, Integral):
            raise ParameterPathRefusal(
                "year_not_whole", f"{what} has {given!r} for a year"
            )
        year = int(given)
        if year in copy:
            raise ParameterPathRefusal(
                "year_given_twice", f"{what} has two entries for {year}"
            )
        number = math.nan
        if isinstance(amount, (Real, Decimal)) and type(amount) is not bool:
            try:
                number = float(amount)
            except (OverflowError, ValueError):
                pass
        if not math.isfinite(number):
            raise ParameterPathRefusal(
                reason, f"{what} of {year} isn't a number: {amount!r}"
            )
        copy[year] = number
    return copy


def _read_baseline(
    baseline: Any,
) -> tuple[dict[int, Fraction], dict[int, Fraction], COLASeries]:
    """Read both series to 2100 as exact numbers."""
    short: Reason = "baseline_too_short"
    try:
        given = baseline.awi(_ACTUAL_WAGES[0], LAST_YEAR)
        wages = _yearly(f"{baseline.name}'s wage index", given, short)
        # The series starts in 1979, whatever first year is asked for.
        given = baseline.cola_rates(2023, LAST_YEAR)
        rates = _yearly(f"{baseline.name}'s increase", given, short)
    except LookupError as error:
        raise ParameterPathRefusal(
            short, f"{baseline.name} doesn't reach {LAST_YEAR}: {error}"
        ) from error
    for what, series, first in (
        ("wage index", wages, _ACTUAL_WAGES[0]),
        ("increase", rates, _ACTUAL_INCREASES[0]),
    ):
        missing = [y for y in range(first, LAST_YEAR + 1) if y not in series]
        if missing:
            raise ParameterPathRefusal(
                short, f"{baseline.name} has no {what} for {missing}"
            )
    return (
        {
            year: _wage(wages[year])
            for year in range(_ACTUAL_WAGES[0], LAST_YEAR + 1)
        },
        {
            year: _percent(year, rates[year])
            for year in range(_ACTUAL_INCREASES[0], LAST_YEAR + 1)
        },
        COLASeries(MappingProxyType(rates), dict(given.provenance)),
    )


def _check_past(
    wages: Mapping[int, Fraction], increases: Mapping[int, Fraction]
) -> None:
    """Refuse a baseline whose past isn't the actual one."""
    actual_wages = {
        entry.year: _wage(entry.amount) for entry in tr2026.awi(*_ACTUAL_WAGES)
    }
    actual_increases = {
        entry.determination_year: Fraction(repr(entry.percent))
        for entry in tr2026.cola_path(*_ACTUAL_INCREASES)
    }
    for what, given, actual in (
        ("wage indexes", wages, actual_wages),
        ("increases", increases, actual_increases),
    ):
        years = [year for year in actual if given[year] != actual[year]]
        if years:
            raise ParameterPathRefusal(
                "past_differs", f"the {what} of {years} aren't the actual ones"
            )


def _check_positive(what: str, wages: Mapping[int, float]) -> None:
    """Refuse a wage index of zero or less, also one that no base uses."""
    for year, wage in wages.items():
        if wage <= 0:
            raise ParameterPathRefusal(
                "wage_not_positive", f"{what} of {year} is {float(wage)}"
            )


def _bases(
    wages: Mapping[int, Fraction],
    increases: Mapping[int, Fraction],
    params: SSAParameters,
) -> dict[int, int]:
    """Compute the bases from 1994 on and compare the published ones."""
    bases = {_BASE_YEAR: _BASE_AMOUNT}
    for year in range(_BASE_YEAR + 1, LAST_YEAR + 1):
        bases[year] = contribution_base(
            bases[year - 1], wages[year - 2], increases[year - 1]
        )
    differ = {}
    for year in range(_BASE_YEAR, LAST_PUBLISHED_YEAR + 1):
        try:
            supplied = params.wage_base_for(year)
        except KeyError:
            supplied = None
        if supplied != bases[year]:
            differ[year] = (supplied, bases[year])
    if differ:
        raise ParameterPathRefusal(
            "published_base_differs",
            f"supplied and computed bases by year: {differ}",
        )
    return bases


def _check_wages(
    inside: Mapping[int, float], wages: Mapping[int, Fraction]
) -> None:
    """Refuse a series unless it holds each checked wage, 1975 to 2100."""
    differ = {
        year: (inside.get(year), float(wage))
        for year, wage in wages.items()
        if inside.get(year) != float(wage)
    }
    if differ:
        raise ParameterPathRefusal(
            "wage_series_differs",
            f"wage indexes in ssa_parameters and in awi by year: {differ}",
        )


def _check_bend_points(
    ssa: SSAParameters, wages: Mapping[int, Fraction]
) -> None:
    """Refuse a year whose ``ssa`` bend points miss the law's rounding.

    ``SSAParameters.bend_points`` rounds a half to the even dollar, and
    the law rounds it up.
    """
    differ = {}
    for year in range(FIRST_YEAR, LAST_YEAR + 1):
        law = tuple(
            _nearest(amount * wages[year - 2] / _BEND_WAGE_INDEX)
            for amount in _BEND_POINTS
        )
        given = ssa.bend_points(year)
        if given != law:
            differ[year] = (given, law)
    if differ:
        raise ParameterPathRefusal(
            "bend_points_differ",
            f"computed and lawful bend points by year: {differ}",
        )


def _check_pins(name: str, pins: tuple[SourcePin, ...]) -> None:
    if (
        type(pins) is not tuple
        or not pins
        or not all(isinstance(pin, SourcePin) for pin in pins)
    ):
        raise ValueError(f"{name} must be a nonempty tuple of SourcePin")


def build_parameter_path(
    baseline: Any,
    params: SSAParameters,
    *,
    wage_index_pins: tuple[SourcePin, ...],
    increase_pins: tuple[SourcePin, ...],
) -> BenefitParameterPath:
    """Build the yearly parameters to 2100 from one baseline.

    ``baseline`` has the interface ``Baseline`` of baselines/base.py, and
    ``params`` has to hold the published bases of 1994 to 2026. The pins
    name the sources of the baseline's wage indexes and increases; every
    projected exempt amount carries them.
    """
    _check_pins("wage_index_pins", wage_index_pins)
    _check_pins("increase_pins", increase_pins)
    wages, increases, series = _read_baseline(baseline)
    _check_past(wages, increases)
    _check_positive(f"{baseline.name}'s wage index", wages)
    # The increase of the last December moves no base before 2101.
    for year, percent in increases.items():
        _check_increase(percent, f"the increase of December {year}")
    given = _yearly(
        "the given wage base", params.wage_base, "published_base_differs"
    )
    params = replace(params, wage_base=given)
    bases = _bases(wages, increases, params)

    kept, dropped = {}, {}
    for year, base in sorted(given.items()):
        (kept if year <= LAST_PUBLISHED_YEAR else dropped)[year] = base
    for year in range(LAST_PUBLISHED_YEAR + 1, LAST_YEAR + 1):
        kept[year] = float(bases[year])
    ssa = baseline.ssa_parameters(params)
    inside = "the wage index inside ssa"
    nawi = _yearly(inside, ssa.nawi, "wage_series_differs")
    _check_wages(nawi, wages)
    _check_positive(inside, nawi)
    ssa = replace(
        ssa,
        nawi=nawi,
        wage_base=kept,
        pe_us_revision=(
            f"{ssa.pe_us_revision}+contribution_base_{baseline.name}"
        ),
    )
    _check_bend_points(ssa, wages)

    # An exempt amount for year y takes the wage of y-2 and the increase of
    # December y-1, and the first projected year is 2027.
    first = LAST_PUBLISHED_YEAR + 1
    inputs = ProjectionInputs(
        baseline.name,
        {
            year: ParameterValue(wages[year], "projected", wage_index_pins)
            for year in range(first - 2, LAST_YEAR - 1)
        },
        {
            year: ParameterValue(increases[year], "projected", increase_pins)
            for year in range(first - 1, LAST_YEAR)
        },
    )
    exempt = load_ret_parameters().project_through(
        LAST_YEAR, inputs, permitted_vintage=baseline.name
    )
    return BenefitParameterPath(
        baseline=baseline.name,
        vintage=baseline.vintage,
        ssa=ssa,
        increases=series,
        exempt_amounts=exempt,
        dropped_bases=MappingProxyType(dropped),
    )


def tr2026_source_pins() -> (
    tuple[tuple[SourcePin, ...], tuple[SourcePin, ...]]
):
    """Return the Trustees' pins for wage indexes and for increases.

    They come from the committed record of the 2026 report's pages. That
    record gives only the day of retrieval, so the pins say midnight UTC
    (``T00:00:00Z``), which isn't the actual time.
    """
    tr2026.verify_files()
    record = json.loads(
        (tr2026.DATA_DIR / "sources.json").read_text(encoding="utf-8")
    )["sources"]

    def pins(*names: str) -> tuple[SourcePin, ...]:
        return tuple(
            SourcePin(
                url=record[name]["original_url"],
                retrieved_at=f"{record[name]['retrieved']}T00:00:00Z",
                sha256=record[name]["sha256"],
            )
            for name in names
        )

    return pins("lr6g1.html"), pins("V_C_prog.html", "lr5b1.html")
