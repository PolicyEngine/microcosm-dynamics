"""Quarter-of-coverage amounts after 2027, from a named wage path.

``insured_status`` knows what a quarter of coverage costs through 2027.
This module carries the amount on for every later year that a wage path
reaches, and turns a year's covered pay into zero to four quarters, which
that rule accepts as ``CoverageYear(qc_count=...)``.

42 U.S.C. 413(d)(2) sets each year's amount in the year before. It is "the
larger of" the amount then in effect and $250 times the national average
wage index "for the calendar year before the year in which the
determination under this paragraph is made" over the index for 1976. So the
amount of year y rests on the wage of y-2. That product is rounded "to the
next higher multiple of $10 where such amount is a multiple of $5 but not
of $10", and otherwise to the nearest. ``qc_amount_from_nawi`` does this.

Published amounts, 1978 to 2027, stay as published. A path first has to
give those of 1979 to 2026. The amount of 2027 rests on the wage of 2025,
which a path may only estimate, so a difference there is reported in
``gaps`` and stops nothing. The check misses a wrong wage that moves no
published amount.

There is no default path, and nothing here shows that a path is right. The
module sees no people: whoever calls it counts the refusals.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from math import isfinite, isnan
from types import MappingProxyType
from typing import Any

from populace_dynamics.track_b._insured_status_qc import QC_AMOUNTS
from populace_dynamics.track_b.insured_status import qc_amount_from_nawi

__all__ = [
    "QuarterAmountUnavailable",
    "QuarterAmounts",
    "WagePath",
    "project_quarter_amounts",
    "quarters_credited",
    "wage_path_from_baseline",
]

#: 413(d)(2)(B): the wage index for 1976, the base that
#: ``qc_amount_from_nawi`` has built in.
_BASE_YEAR = 1976
_BASE_WAGE = Fraction("9226.48")
_FIRST_YEAR = min(QC_AMOUNTS)
_LAST_PUBLISHED_YEAR = max(QC_AMOUNTS)
#: 413(d)(2) rounds each year's amount to a multiple of ten dollars.
_AMOUNT_STEP = 10

Dollars = int | float | str | Decimal | Fraction


class QuarterAmountUnavailable(LookupError):
    """No amount, or no count of quarters, can be given.

    ``reason`` is ``wage_year_missing``, ``base_wage_differs``,
    ``wage_path_misses_published_amounts``, ``amount_year_missing`` or
    ``covered_pay_unknown``. ``years`` holds every year concerned, in order.
    """

    def __init__(self, reason: str, years: tuple[int, ...]):
        self.reason = reason
        self.years = years
        super().__init__(reason, years)


def _year(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{label} must be a whole year, not {value!r}")
    return int(value)


def _by_year(table: Any, label: str) -> dict[int, Any]:
    """Read a table by year once, and refuse a year that stands there twice.

    The table is a mapping or pairs. ``dict`` would keep the last of two
    entries for a year and drop the first without a word.
    """
    entries: dict[int, Any] = {}
    for given, value in table.items() if hasattr(table, "items") else table:
        year = _year(given, label)
        if year in entries:
            raise ValueError(f"the {label} {year} stands there twice")
        entries[year] = value
    return entries


def _dollars(value: Any, label: str) -> Fraction | None:
    """Exact dollars, a float by its shortest decimal; None for NaN."""
    if isinstance(value, bool) or not isinstance(
        value, (int, float, str, Decimal, Fraction)
    ):
        raise TypeError(f"{label} must be a number, not {value!r}")
    if isinstance(value, Fraction):
        return Fraction(int(value.numerator), int(value.denominator))
    if isinstance(value, int):
        return Fraction(int(value))
    if isinstance(value, float):
        if isnan(value):
            return None
        if not isfinite(value):
            raise ValueError(f"{label} must be finite, not {value!r}")
        return Fraction(repr(float(value)))
    try:
        number = Decimal(value)
    except InvalidOperation:
        raise ValueError(f"{label} is not a decimal: {value!r}") from None
    if number.is_nan():
        return None
    if not number.is_finite():
        raise ValueError(f"{label} must be finite, not {value!r}")
    return Fraction(number)


@dataclass(frozen=True)
class WagePath:
    """A named path of the national average wage index.

    ``wages`` maps a wage year to dollars and ``sources`` maps the same
    years to where each wage comes from. Wages are kept as exact fractions,
    in the order of the years.
    """

    name: str
    wages: Mapping[int, Dollars]
    sources: Mapping[int, str]

    def __post_init__(self) -> None:
        if not isinstance(self.name, str):
            raise TypeError(f"a path's name must be text, not {self.name!r}")
        if not self.name.strip():
            raise ValueError("a wage path needs a name")
        for label in ("wages", "sources"):
            given = type(getattr(self, label))
            if not issubclass(given, Mapping):
                raise TypeError(
                    f"{label} must be a mapping by year, not {given.__name__}"
                )
        wages: dict[int, Fraction] = {}
        for year, value in _by_year(self.wages, "wage year").items():
            wage = _dollars(value, f"the wage of {year}")
            if wage is None or wage <= 0:
                raise ValueError(
                    f"the wage of {year} must be positive and finite, "
                    f"not {value!r}"
                )
            wages[year] = wage
        sources = _by_year(self.sources, "source year")
        for year, source in sources.items():
            if not isinstance(source, str):
                raise TypeError(
                    f"the source of {year} must be text, not {source!r}"
                )
        if set(sources) != set(wages):
            raise ValueError(
                "wages and sources must cover the same years; they differ in "
                f"{sorted(set(sources) ^ set(wages))}"
            )
        for name, values in (("wages", wages), ("sources", sources)):
            object.__setattr__(
                self, name, MappingProxyType(dict(sorted(values.items())))
            )


def wage_path_from_baseline(baseline: Any, last_wage_year: int) -> WagePath:
    """The wage index of ``baseline`` from 1976 through ``last_wage_year``.

    ``baseline`` follows the ``Baseline`` protocol of
    ``populace_dynamics.baselines``, which source modules don't import. Its
    own errors pass through.
    """
    last_wage_year = _year(last_wage_year, "last_wage_year")
    wages = baseline.awi(_BASE_YEAR, last_wage_year)
    return WagePath(
        name=baseline.name,
        wages=wages,
        sources={year: baseline.value_sources(year)["awi"] for year in wages},
    )


@dataclass(frozen=True)
class QuarterAmounts:
    """What a quarter of coverage costs in each year, in whole dollars.

    ``amounts`` runs from 1978 to the last year asked for, and
    ``later_amounts`` holds those from 2028 on. ``basis`` says "published"
    through 2027 and then names the source of the wage two years earlier,
    also where last year's amount is kept. ``gaps`` is empty, or holds
    ``(2027, published amount, amount from the path)``.

    A table made by hand has to keep 413(d)(2)'s form too: positive whole
    multiples of ten dollars that never fall, and the same amounts in
    ``later_amounts``. Each of its three tables is a mapping or pairs, and
    holds no year twice, also not with the same entry. Whether the amounts
    follow from ``path`` isn't checked.
    """

    path: WagePath
    amounts: Mapping[int, int]
    later_amounts: Mapping[int, int]
    basis: Mapping[int, str]
    gaps: tuple[tuple[int, int, int], ...]

    def __post_init__(self) -> None:
        table = _by_year(self.amounts, "amount year")
        amounts: dict[int, int] = {}
        before = 0
        for year in sorted(table):
            amount = table[year]
            if (
                isinstance(amount, bool)
                or not isinstance(amount, int)
                or amount <= 0
                or amount % _AMOUNT_STEP
            ):
                raise ValueError(
                    f"the amount of {year} must be an int, a positive "
                    f"multiple of ten dollars, not {amount!r}"
                )
            if amount < before:
                raise ValueError(
                    f"the amount of {year}, {amount}, is below the earlier "
                    f"{before}; 413(d)(2) lets none fall"
                )
            amounts[year] = before = amount
        later = {
            year: amount
            for year, amount in amounts.items()
            if year > _LAST_PUBLISHED_YEAR
        }
        given = _by_year(self.later_amounts, "later amount year")
        if given != later:
            differ = sorted(
                year
                for year in {*given, *later}
                if given.get(year) != later.get(year)
            )
            raise ValueError(
                f"later_amounts must hold the amounts after "
                f"{_LAST_PUBLISHED_YEAR}; it differs in {differ}"
            )
        for name, values in (
            ("amounts", amounts),
            ("later_amounts", later),
            ("basis", _by_year(self.basis, "basis year")),
        ):
            object.__setattr__(self, name, MappingProxyType(values))
        object.__setattr__(self, "gaps", tuple(self.gaps))


def project_quarter_amounts(path: WagePath, last_year: int) -> QuarterAmounts:
    """Published amounts through 2027, then 413(d)(2) on ``path``.

    Refuses, in this order, a path without every wage from 1976 to
    ``last_year - 2``, one whose 1976 is not 9,226.48, and one that misses a
    published amount of 1979 to 2026.
    """
    if not isinstance(path, WagePath):
        raise TypeError(f"path must be a WagePath, not {path!r}")
    last_year = _year(last_year, "last_year")
    if last_year <= _LAST_PUBLISHED_YEAR:
        raise ValueError(
            f"last_year must be after {_LAST_PUBLISHED_YEAR}, not {last_year}"
        )
    missing = tuple(
        year
        for year in range(_BASE_YEAR, last_year - 1)
        if year not in path.wages
    )
    if missing:
        raise QuarterAmountUnavailable("wage_year_missing", missing)
    if path.wages[_BASE_YEAR] != _BASE_WAGE:
        raise QuarterAmountUnavailable("base_wage_differs", (_BASE_YEAR,))

    from_path = {
        year: qc_amount_from_nawi(path.wages[year - 2], QC_AMOUNTS[year - 1])
        for year in range(_FIRST_YEAR + 1, _LAST_PUBLISHED_YEAR + 1)
    }
    differing = tuple(
        year
        for year, amount in from_path.items()
        if amount != QC_AMOUNTS[year]
    )
    missed = tuple(y for y in differing if y != _LAST_PUBLISHED_YEAR)
    if missed:
        raise QuarterAmountUnavailable(
            "wage_path_misses_published_amounts", missed
        )

    amounts = dict(QC_AMOUNTS)
    basis = dict.fromkeys(amounts, "published")
    for year in range(_LAST_PUBLISHED_YEAR + 1, last_year + 1):
        amounts[year] = qc_amount_from_nawi(
            path.wages[year - 2], amounts[year - 1]
        )
        basis[year] = path.sources[year - 2]
    return QuarterAmounts(
        path=path,
        amounts=amounts,
        later_amounts={
            year: amount
            for year, amount in amounts.items()
            if year > _LAST_PUBLISHED_YEAR
        },
        basis=basis,
        gaps=tuple(
            (year, QC_AMOUNTS[year], from_path[year]) for year in differing
        ),
    )


def quarters_credited(
    amounts: QuarterAmounts, year: int, covered_pay: Dollars | None
) -> int:
    """Quarters of coverage for a year's covered pay, zero to four.

    413(a)(2)(A)(ii) credits one for "each portion of the total" of wages
    and self-employment income that equals the amount, and (B)(vii) allows
    "no more than four" a year. ``covered_pay`` is that total in dollars,
    unrounded. Unknown pay, None or NaN, is refused and never zero.
    """
    if not isinstance(amounts, QuarterAmounts):
        raise TypeError(f"amounts must be QuarterAmounts, not {amounts!r}")
    year = _year(year, "year")
    pay = None if covered_pay is None else _dollars(covered_pay, "covered pay")
    if pay is not None and pay < 0:
        raise ValueError(f"covered pay cannot be negative: {covered_pay!r}")
    if year not in amounts.amounts:
        raise QuarterAmountUnavailable("amount_year_missing", (year,))
    if pay is None:
        raise QuarterAmountUnavailable("covered_pay_unknown", (year,))
    return int(min(4, pay // amounts.amounts[year]))
