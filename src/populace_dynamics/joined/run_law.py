"""One law for the whole run: every yearly amount to 2100 in one object.

The taxable maximum, bend points, the earnings test's limits, the price of a
quarter of coverage, the yearly increases and the payroll rates all come from
one wage index and one row of increases. :func:`run_law` builds them once, and
every later piece reads only the :class:`RunLaw`.

:func:`announced_baseline` puts the wage index of 2025 and the increase of
December 2026, which Social Security announced in October 2026, in place of a
report's guesses. Deaths and births don't change with a notice, so a run takes
them from the report itself.

A baseline arrives as an object with the interface ``Baseline`` of
``baselines/base.py``, because no module outside that package imports it.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from fractions import Fraction
from pathlib import Path
from types import MappingProxyType
from typing import Any, NamedTuple

from populace_dynamics.benefit_parameter_path import (
    BenefitParameterPath,
    build_parameter_path,
    contribution_base,
)
from populace_dynamics.covered_payroll import PayrollParameters
from populace_dynamics.estimates.parameters import COLASeries
from populace_dynamics.from_2024.announced import (
    ANNOUNCED,
    Amount,
    with_announced,
)
from populace_dynamics.joined.run_calendar import (
    JoinedRunError,
    december_percents,
    exact_number,
    plain_int,
)
from populace_dynamics.ss.params import SSAParameters
from populace_dynamics.track_b.quarter_amounts import (
    QuarterAmounts,
    project_quarter_amounts,
    wage_path_from_baseline,
)
from populace_dynamics.track_b.ret_params import RETParameters, SourcePin

__all__ = [
    "FundRates",
    "RunLaw",
    "announced_baseline",
    "fund_rates",
    "load_tax_rates",
    "payroll_parameters",
    "run_law",
]

_LAST_YEAR = 2100
_FIRST_WAGE = 1951
#: Before this year the wage index comes from the given parameters, and from
#: it on from the report.
_FIRST_WAGE_OF_REPORTS = 1975
#: The price of a quarter in a year takes the wage index of two years before.
_LAST_WAGE_FOR_QUARTERS = _LAST_YEAR - 2
_FIRST_QUARTER_AMOUNT = 1978
#: Through 1982 benefits rose in June, and since 1983 in December.
_FIRST_DECEMBER = 1983
#: The year whose prices are 1 in the price index.
_PRICES_OF = 2024
#: In 2011 and 2012 employees paid less than the table says.
_FIRST_PAYROLL = 2013
#: The last year whose amounts are published in every source.
_LAST_PUBLISHED = 2026
_WAGE_YEAR = 2025
_INCREASE_YEAR = 2026
_AMOUNTS_YEAR = 2027
#: A report's increases are asked for from this year on, as
#: ``build_parameter_path`` does. For some reports it's where they begin.
_FIRST_ASKED = 2023

_TAX_RATES = (
    Path(__file__).resolve().parents[3]
    / "data"
    / "external"
    / "ssa_oasdi_tax_rates_2026.json"
)
_TAX_RATES_FORM = {
    "schema_version": "ssa_oasdi_tax_rates.v1",
    "unit": "percent of taxable earnings",
}
#: Hospital insurance on self-employment income: 26 U.S.C. 1401(b)(1). It
#: counts in the deduction of 1402(a)(12).
_HOSPITAL_RATE = Fraction(29, 1000)
#: 26 U.S.C. 1402(b)(2): $400, and 1402(j)(2)(B): $100 for church pay.
_LEAST_NET_EARNINGS_CENTS = 40_000
_LEAST_CHURCH_PAY_CENTS = 10_000


class FundRates(NamedTuple):
    """Both funds' shares of taxable pay, employee and employer together."""

    oasi: Fraction
    di: Fraction


# A report's figures


def _figure(
    name: str, what: str, year: int, ask: Callable[[int], Any]
) -> Fraction:
    """The report's figure for a year, or a refusal if it's no number.

    ``name`` is the report's, and ``ask`` gives its figure for a year.

    A wage index has to be above 0. An increase can be 0, and prices can
    fall, but not to nothing.
    """
    try:
        figure = exact_number(ask(year), what)
        lowest = {"wage index": 0, "increase": 0, "price growth": -100}[what]
        if figure < lowest or (figure == lowest and what != "increase"):
            raise ValueError(f"{what} is too low")
    except (LookupError, ValueError) as error:
        raise JoinedRunError(
            "REPORT_LACKS_YEAR", f"{name} has no {what} for {year}"
        ) from error
    return figure


def _check_figures(name: str, what: str, series: Mapping[int, Any]) -> None:
    for year in series:
        _figure(name, what, year, series.__getitem__)


# The announced figures over a report


def _exact_percent(rate: float) -> Fraction:
    """A share such as 0.027 in percent, without its binary noise."""
    return exact_number(round(rate * 100, 8), "increase")


def _source(amount: Amount) -> str:
    return f"{amount.source}; {amount.place}"


@dataclass(frozen=True)
class _AnnouncedBaseline:
    """A report with the wage index and the increase announced in 2026."""

    _report: Any

    @property
    def name(self) -> str:
        return f"{self._report.name}+announced_2027"

    @property
    def vintage(self) -> str:
        return f"{self._report.vintage}, with the notice of 91 FR 67380"

    def awi(self, first: int, last: int) -> dict[int, float]:
        """The report's wage index, from 2025 on at the announced level."""
        if last < _WAGE_YEAR:
            return self._report.awi(first, last)
        wages = self._report.awi(min(first, _WAGE_YEAR), last)
        # Growth would turn some of what isn't a wage into one.
        _check_figures(self._report.name, "wage index", wages)
        report = {
            year: Amount(wage, self._report.name, "wage index", "report")
            for year, wage in wages.items()
        }
        laid = with_announced("wage_index", report, range(first, last + 1))
        return {year: amount.value for year, amount in laid.items()}

    def cola_rates(self, first: int, last: int) -> COLASeries:
        """The report's increases as shares, with 0.036 for 2026."""
        series = self._report.cola_rates(first, last)
        if last < _INCREASE_YEAR:
            return series
        announced = ANNOUNCED["increase", _INCREASE_YEAR]
        share = float(exact_number(announced.value) / 100)
        return COLASeries(
            {**series, _INCREASE_YEAR: share},
            {
                **series.provenance,
                f"announced_{_INCREASE_YEAR}": (
                    f"{announced.value} percent for December "
                    f"{_INCREASE_YEAR}: {_source(announced)}"
                ),
            },
        )

    def cpiw_growth(self, year: int) -> float:
        """The report's own: the notice compares only two third quarters."""
        return self._report.cpiw_growth(year)

    def ssa_parameters(self, params: SSAParameters) -> SSAParameters:
        """The report's, with this wage index and the maximums it leads to."""
        ssa = self._report.ssa_parameters(params)
        last = max(ssa.nawi)
        wages = self.awi(_WAGE_YEAR, last)
        increases = self.cola_rates(_FIRST_ASKED, last)
        maximums = {
            year: amount
            for year, amount in params.wage_base.items()
            if year <= _LAST_PUBLISHED
        }
        maximum = int(params.wage_base_for(_LAST_PUBLISHED))
        for year in range(_LAST_PUBLISHED + 1, last + 1):
            maximum = contribution_base(
                maximum,
                exact_number(wages[year - 2]),
                _exact_percent(increases[year - 1]),
            )
            maximums[year] = float(maximum)
        return replace(
            ssa,
            nawi={**ssa.nawi, **wages},
            wage_base=maximums,
            pe_us_revision=f"{ssa.pe_us_revision}+announced_2027",
        )

    def value_sources(self, year: int) -> dict[str, str]:
        """The report's sources, and the notice where it changes a figure."""
        sources = dict(self._report.value_sources(year))
        if year >= _WAGE_YEAR:
            report = {
                y: Amount(wage, sources["awi"], self._report.name, "report")
                for y, wage in self._report.awi(_WAGE_YEAR, year).items()
            }
            laid = with_announced("wage_index", report, [year])
            sources["awi"] = _source(laid[year])
        if year == _INCREASE_YEAR:
            sources["cola"] = _source(ANNOUNCED["increase", year])
        return sources


def announced_baseline(report: Any) -> _AnnouncedBaseline:
    """Lay the wage index of 2025 and the increase of 2026 over a report.

    ``report`` has the interface ``Baseline``. The result has its ``name``,
    ``vintage``, ``awi``, ``cola_rates``, ``cpiw_growth``, ``ssa_parameters``
    and ``value_sources``, and nothing else.
    """
    # An unknown figure counts as none, though the notice would cover it.
    _figure(
        *(report.name, "wage index", _WAGE_YEAR),
        lambda year: report.awi(year, year)[year],
    )
    _figure(
        *(report.name, "increase", _INCREASE_YEAR),
        lambda year: report.cola_rates(_FIRST_ASKED, year)[year],
    )
    return _AnnouncedBaseline(report)


class _AskedOnce:
    """A baseline whose wage index is asked for once.

    Maximums, bend points and quarters each read it. A second answer could
    differ, and then one law would have two wage indexes. What the baseline
    has for a year has to be a number. A year that it lacks is left to the
    paths, which refuse it with their own reasons.
    """

    def __init__(self, baseline: Any) -> None:
        self._baseline = baseline
        self._wages: dict[int, Any] | None = None
        self.name = baseline.name
        self.vintage = baseline.vintage
        self.value_sources = baseline.value_sources

    def awi(self, first: int, last: int) -> dict[int, Any]:
        if self._wages is None:
            wages = dict(
                self._baseline.awi(_FIRST_WAGE_OF_REPORTS, _LAST_YEAR)
            )
            _check_figures(self.name, "wage index", wages)
            self._wages = wages
        return {y: w for y, w in self._wages.items() if first <= y <= last}

    def cola_rates(self, first: int, last: int) -> COLASeries:
        series = self._baseline.cola_rates(first, last)
        _check_figures(self.name, "increase", series)
        return series

    def ssa_parameters(self, params: SSAParameters) -> SSAParameters:
        ssa = self._baseline.ssa_parameters(params)
        wages = self.awi(_FIRST_WAGE_OF_REPORTS, _LAST_YEAR)
        differ = [year for year in wages if ssa.nawi.get(year) != wages[year]]
        if differ:
            raise JoinedRunError(
                "REPORT_DISAGREES",
                f"{self.name} has two wage indexes for "
                f"{', '.join(map(str, sorted(differ)))}",
            )
        return ssa


# Payroll


def load_tax_rates() -> dict[str, Any]:
    """Social Security's table of tax rates by period, in percent."""
    return json.loads(_TAX_RATES.read_text(encoding="utf-8"))


def _period_rates(period: Mapping[str, Any], payer: str) -> dict:
    """The exact percents of one period, checked against their total."""
    try:
        found = {name: period[payer][name] for name in ("oasi", "di", "total")}
        rates = {name: exact_number(rate) for name, rate in found.items()}
    except (LookupError, TypeError, JoinedRunError) as error:
        raise JoinedRunError(
            "RATE_MISSING",
            f"the period from {period['first_year']} has no full {payer}",
        ) from error
    if min(rates.values()) < 0 or rates["total"] > 100:
        raise JoinedRunError(
            "RATE_MISSING",
            f"the {payer} from {period['first_year']} is outside 0 to 100",
        )
    if rates["oasi"] + rates["di"] != rates["total"]:
        raise JoinedRunError(
            "RATE_MISSING",
            f"oasi and di of {payer} from {period['first_year']} don't make "
            f"the total of {float(rates['total'])}",
        )
    return rates


def _rates_by_year(tax_rates: Mapping[str, Any]) -> dict[int, tuple]:
    """Each year's percents for employees or employers, and self-employed."""
    if not isinstance(tax_rates, Mapping):
        raise TypeError("tax_rates must be the table of load_tax_rates")
    for name, expected in _TAX_RATES_FORM.items():
        if tax_rates.get(name) != expected:
            raise JoinedRunError(
                "RATE_MISSING",
                f"{name} must be {expected!r}, not {tax_rates.get(name)!r}",
            )
    try:
        periods = [
            (
                plain_int(row["first_year"], "first_year"),
                (
                    _LAST_YEAR
                    if row.get("last_year") is None
                    else plain_int(row["last_year"], "last_year")
                ),
                row,
            )
            for row in tax_rates["rows"]
        ]
    except (LookupError, TypeError, AttributeError, ValueError) as error:
        raise JoinedRunError(
            "RATE_MISSING", "the table lacks its rows or a row its years"
        ) from error
    by_year = {}
    for year in range(_FIRST_PAYROLL, _LAST_YEAR + 1):
        rows = [row for first, last, row in periods if first <= year <= last]
        if len(rows) != 1:
            raise JoinedRunError(
                "RATE_MISSING", f"{year} is in {len(rows)} periods, not in one"
            )
        by_year[year] = tuple(
            _period_rates(rows[0], payer)
            for payer in ("employee_employer_each", "self_employed")
        )
    return by_year


def payroll_parameters(
    path: BenefitParameterPath, tax_rates: Mapping[str, Any]
) -> dict[int, PayrollParameters]:
    """The maximum and limits in cents and the rates as shares, 2013 to 2100.

    ``tax_rates`` has the form of :func:`load_tax_rates`.
    """
    payroll = {}
    for year, (each, self_employed) in _rates_by_year(tax_rates).items():
        rate = self_employed["total"] / 100
        payroll[year] = PayrollParameters(
            taxable_maximum_cents=100 * path.for_year(year).contribution_base,
            employee_rate=each["total"] / 100,
            employer_rate=each["total"] / 100,
            self_employment_rate=rate,
            net_earnings_tax_rate=rate + _HOSPITAL_RATE,
            se_threshold_cents=_LEAST_NET_EARNINGS_CENTS,
            church_threshold_cents=_LEAST_CHURCH_PAY_CENTS,
        )
    return payroll


def fund_rates(tax_rates: Mapping[str, Any]) -> dict[int, FundRates]:
    """What each fund gets of a dollar of taxable wages, 2013 to 2100.

    The rates are those of employees and employers. The table's split for the
    self-employed isn't read here.
    """
    return {
        year: FundRates(2 * each["oasi"] / 100, 2 * each["di"] / 100)
        for year, (each, _) in _rates_by_year(tax_rates).items()
    }


# The law


def _checked_name(name: object) -> None:
    if not isinstance(name, str) or not name.strip():
        raise JoinedRunError("NO_NAME", "a law needs a name")


#: Each mapping's first year and what it holds. All end in 2100.
_MAPPINGS = {
    "increases": (_FIRST_DECEMBER, Fraction),
    "quarter_amounts": (_FIRST_QUARTER_AMOUNT, int),
    "payroll": (_FIRST_PAYROLL, PayrollParameters),
    "fund_rates": (_FIRST_PAYROLL, FundRates),
    "wage_index": (_FIRST_WAGE, Fraction),
    "price_index": (_FIRST_DECEMBER, Fraction),
}
_OTHERS = {
    "path": BenefitParameterPath,
    "ssa": SSAParameters,
    "exempt_amounts": RETParameters,
    "announced_2027": bool,
    "quarter_gaps": tuple,
}


def _rebuilt(value: Any) -> Any:
    """The value, its fractions with Python's own whole numbers inside.

    ``Fraction(numpy.int16(300))`` keeps the narrow number and overflows.
    """
    if isinstance(value, FundRates):
        return FundRates(*map(_rebuilt, value))
    if type(value) is Fraction:
        return Fraction(int(value.numerator), int(value.denominator))
    return value


def _checked_mapping(name: str, given: object) -> Mapping[int, Any]:
    """A read-only copy that holds every year of the field and no other."""
    first, kind = _MAPPINGS[name]
    if not isinstance(given, Mapping):
        raise TypeError(f"{name} must be a mapping by year")
    for year, value in given.items():
        if type(year) is not int or type(value) is not kind:
            raise TypeError(
                f"{name} must map an int to a {kind.__name__}, and "
                f"{year!r} doesn't"
            )
        if kind is FundRates and any(type(v) is not Fraction for v in value):
            raise TypeError(f"{name} of {year} must be two fractions")
    wrong = sorted(set(range(first, _LAST_YEAR + 1)) ^ set(given))
    if wrong:
        raise JoinedRunError(
            "YEAR_OUTSIDE_LAW",
            f"{name} must hold {first} to {_LAST_YEAR}; it lacks or adds "
            f"{', '.join(map(str, wrong))}",
        )
    return MappingProxyType(
        {year: _rebuilt(value) for year, value in sorted(given.items())}
    )


@dataclass(frozen=True)
class RunLaw:
    """Every amount of one law, to 2100. Its own mappings are read-only.

    Those inside ``path`` and ``ssa`` are built-in ones, so nobody may write
    into them. A changed law is a second one with a name of its own, made
    with ``dataclasses.replace``. Only types and years are checked here.

    The family benefit rules take a built-in ``dict`` and refuse a read-only
    view, so they get ``dict(law.increases)``.
    """

    #: What stands in the column ``law`` of every table with money.
    name: str
    #: ``path.for_year(year)`` has the maximum, bend points and limits.
    path: BenefitParameterPath
    #: What the payment rules take.
    ssa: SSAParameters
    #: The year of a December to percent, in tenths, 1983 to 2100.
    increases: Mapping[int, Fraction]
    #: What a quarter of coverage costs in whole dollars, 1978 to 2100.
    quarter_amounts: Mapping[int, int]
    #: The limits of the earnings test.
    exempt_amounts: RETParameters
    #: The maximum and limits in cents, rates as shares, 2013 to 2100.
    payroll: Mapping[int, PayrollParameters]
    #: Shares of taxable pay, 2013 to 2100.
    fund_rates: Mapping[int, FundRates]
    #: The national average wage index in dollars, 1951 to 2100.
    wage_index: Mapping[int, Fraction]
    #: Yearly prices, 1983 to 2100, with 2024 as 1.
    price_index: Mapping[int, Fraction]
    #: Whether 2027 was checked against the notice. If not, a run has to
    #: print that its 2027 isn't the announced one.
    announced_2027: bool
    #: ``QuarterAmounts.gaps``: year, published amount, the path's amount.
    quarter_gaps: tuple[tuple[int, int, int], ...]

    def __post_init__(self) -> None:
        _checked_name(self.name)
        for name, kind in _OTHERS.items():
            if not isinstance(getattr(self, name), kind):
                raise TypeError(f"{name} must be of type {kind.__name__}")
        for name in _MAPPINGS:
            checked = _checked_mapping(name, getattr(self, name))
            object.__setattr__(self, name, checked)

    def _of(self, field: str, year: object) -> Fraction:
        year, values = plain_int(year, "year"), getattr(self, field)
        if year not in values:
            raise JoinedRunError(
                "YEAR_OUTSIDE_LAW",
                f"{field} holds {min(values)} to {max(values)}, not {year}",
            )
        if values[year] <= 0:
            raise JoinedRunError(
                "INDEX_NOT_ABOVE_ZERO", f"{field} of {year} isn't above 0"
            )
        return values[year]

    def in_prices_of(
        self, amount: object, year: int, other_year: int
    ) -> Fraction:
        """What ``amount`` of ``year`` buys, in dollars of ``other_year``."""
        prices = self._of("price_index", year)
        other = self._of("price_index", other_year)
        return exact_number(amount, "amount") * other / prices

    def over_wages(self, amount: object, year: int) -> Fraction:
        """A yearly amount over that year's average wage index."""
        wage = self._of("wage_index", year)
        return exact_number(amount, "amount") / wage


def _price_index(baseline: Any) -> dict[int, Fraction]:
    """Each year's prices, from the growth of yearly prices, 2024 as 1."""
    level = Fraction(1)
    levels = {_FIRST_DECEMBER: level}
    for year in range(_FIRST_DECEMBER + 1, _LAST_YEAR + 1):
        growth = _figure(
            baseline.name, "price growth", year, baseline.cpiw_growth
        )
        level *= 1 + growth / 100
        levels[year] = level
    return {year: level / levels[_PRICES_OF] for year, level in levels.items()}


def _check_announced(
    path: BenefitParameterPath,
    quarters: QuarterAmounts,
    increases: Mapping[int, Fraction],
) -> None:
    """Refuse a law whose 2027 isn't the one that was announced."""
    year = _AMOUNTS_YEAR
    amounts = path.for_year(year)
    # The held quarter's amount of 2027 is the published one in any case.
    # What the wage index gives for it stands in the gaps, if it differs.
    from_path = {gap[0]: gap[2] for gap in quarters.gaps}
    first, second = amounts.pia_bend_points
    family = amounts.family_maximum_bend_points
    ours = {
        "taxable_maximum": amounts.contribution_base,
        "quarter_of_coverage": from_path.get(year, quarters.amounts[year]),
        "first_bend_point": first,
        "second_bend_point": second,
        "first_family_bend_point": family[0],
        "second_family_bend_point": family[1],
        "third_family_bend_point": family[2],
        "earnings_test_lower": amounts.exempt_amount_lower,
        "earnings_test_higher": amounts.exempt_amount_higher,
    }
    notice = {name: int(ANNOUNCED[name, year].value) for name in ours}
    differ = [
        f"{name} of {year} is {amount:,}, not {notice[name]:,}"
        for name, amount in ours.items()
        if amount != notice[name]
    ]
    # An increase only has to be above 0 for the nine amounts.
    increase = exact_number(ANNOUNCED["increase", _INCREASE_YEAR].value)
    if increases[_INCREASE_YEAR] != increase:
        differ.append(
            f"increase of December {_INCREASE_YEAR} is "
            f"{increases[_INCREASE_YEAR]}, not {increase}"
        )
    if differ:
        raise JoinedRunError("ANNOUNCED_DISAGREES", "; ".join(differ))


def _decembers(path: BenefitParameterPath) -> dict[int, Fraction]:
    years = range(_FIRST_DECEMBER, _LAST_YEAR + 1)
    percents = {year: path.december_percent(year) for year in years}
    return december_percents(percents, _FIRST_DECEMBER, _LAST_YEAR)


def run_law(
    name: str,
    baseline: Any,
    params: SSAParameters,
    tax_rates: Mapping[str, Any],
    *,
    wage_index_pins: tuple[SourcePin, ...],
    increase_pins: tuple[SourcePin, ...],
    announced_2027: bool,
) -> RunLaw:
    """Build one law from one baseline.

    ``baseline`` comes from :func:`announced_baseline`, or is a report as it
    is. ``params`` holds the published maximums of 1994 to 2026 and the wage
    index before 1975, and ``tax_rates`` comes from :func:`load_tax_rates`.
    The pins name the sources of the baseline's wage index and increases.

    With ``announced_2027`` the nine announced amounts of 2027 have to come
    out of the baseline's wage index to the dollar, and the increase of
    December 2026 has to be the announced one.
    """
    _checked_name(name)
    if not isinstance(announced_2027, bool):
        raise TypeError("announced_2027 must be True or False")
    once = _AskedOnce(baseline)
    path = build_parameter_path(
        once,
        # The path keeps the parameters, and the caller may change them.
        copy.deepcopy(params),
        wage_index_pins=wage_index_pins,
        increase_pins=increase_pins,
    )
    quarters = project_quarter_amounts(
        wage_path_from_baseline(once, _LAST_WAGE_FOR_QUARTERS), _LAST_YEAR
    )
    increases = _decembers(path)
    payroll = payroll_parameters(path, tax_rates)
    shares = fund_rates(tax_rates)
    wage_index = {
        year: exact_number(wage, "wage index")
        for year, wage in path.ssa.nawi.items()
        if _FIRST_WAGE <= year <= _LAST_YEAR
    }
    price_index = _price_index(baseline)
    if announced_2027:
        _check_announced(path, quarters, increases)
    return RunLaw(
        name=name,
        path=path,
        ssa=path.ssa,
        increases=increases,
        quarter_amounts=quarters.amounts,
        exempt_amounts=path.exempt_amounts,
        payroll=payroll,
        fund_rates=shares,
        wage_index=wage_index,
        price_index=price_index,
        announced_2027=announced_2027,
        quarter_gaps=quarters.gaps,
    )
