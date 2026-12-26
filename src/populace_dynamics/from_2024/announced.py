"""The amounts that Social Security announced in October 2026.

The notice "Cost-of-Living Increase and Other Determinations for 2027",
91 FR 67380, 26 October 2026, sets the increase of December 2026, the
national average wage index of 2025 and the amounts of 2027 that follow from
it. The 2026 Trustees Report, of June 2026, could only project them.
:data:`ANNOUNCED` holds them, and :func:`with_announced` puts them in place of
the report's. The notice's text is in
``data/external/fr_2026_21796/notice.txt``, with its address and hash in
``provenance.md``.

**Who has the increase.** People first eligible before 2027. For those first
eligible in 2027 the bend points of 2027 apply, and no increase before that
of December 2027 (42 USC 415(i)).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from types import MappingProxyType
from typing import NamedTuple

__all__ = ["ANNOUNCED", "Amount", "with_announced"]

_NOTICE = (
    "Social Security Administration, Cost-of-Living Increase and Other "
    "Determinations for 2027, 91 FR 67380 (26 October 2026)"
)


class Amount(NamedTuple):
    """One yearly figure and where it comes from."""

    value: float
    source: str
    #: The page or file, and the place in it.
    place: str
    #: Actual, announced or projected.
    standing: str


def _amount(value: float, page: int, section: str) -> Amount:
    return Amount(value, _NOTICE, f'91 FR {page}, "{section}"', "announced")


_FAMILY = "Computing the Old-Age and Survivor Family Maximum"
#: By name and year. An increase is in percent and stands under the year of
#: the December from which it counts; the rest is in dollars. Bend points are
#: those of the year in which somebody is first eligible, or dies before.
#: The earnings test's limits are for a year: the higher one for the year in
#: which somebody reaches full retirement age, the lower one for years before.
ANNOUNCED: Mapping[tuple[str, int], Amount] = MappingProxyType(
    {
        ("increase", 2026): _amount(3.6, 67381, "Computation"),
        ("wage_index", 2025): _amount(
            72_800.33, 67382, "National Average Wage Index Amount"
        ),
        ("taxable_maximum", 2027): _amount(
            192_300.0, 67383, "OASDI Contribution and Benefit Base Amount"
        ),
        ("quarter_of_coverage", 2027): _amount(
            1_970.0, 67384, "Quarter of Coverage Amount"
        ),
        ("first_bend_point", 2027): _amount(
            1_340.0, 67383, "Computing the PIA"
        ),
        ("second_bend_point", 2027): _amount(
            8_077.0, 67383, "Computing the PIA"
        ),
        ("first_family_bend_point", 2027): _amount(1_712.0, 67384, _FAMILY),
        ("second_family_bend_point", 2027): _amount(2_471.0, 67384, _FAMILY),
        ("third_family_bend_point", 2027): _amount(3_223.0, 67384, _FAMILY),
        ("earnings_test_lower", 2027): _amount(
            25_560.0, 67383, "Lower Exempt Amount"
        ),
        ("earnings_test_higher", 2027): _amount(
            67_920.0, 67383, "Higher Exempt Amount"
        ),
    }
)
#: The series that a projection reads year by year, and the announced year.
_YEAR = {"wage_index": 2025, "increase": 2026, "taxable_maximum": 2027}


def with_announced(
    name: str, report: Mapping[int, Amount], years: Iterable[int]
) -> dict[int, Amount]:
    """The report's series for ``years``, with the announced figure in it.

    ``name`` is ``"wage_index"``, ``"increase"`` or ``"taxable_maximum"``, and
    ``report`` holds the series as it was, by year. Years before the
    announced one are the report's own. For the years after it:

    - The wage index keeps the report's growth on the announced level. The
      index of 2026 is 72,800.33 times 75,246.70 / 72,025.07, or 76,056.64.
    - An increase is growth already and stays as the report has it.
    - A taxable maximum is refused, a forecast in ``report`` included. By law
      it follows the wage index of two years before, so one made with the
      old index is too low.

    A year without a figure raises ``LookupError``.
    """
    if name not in _YEAR:
        raise ValueError(f"unknown series {name!r}; expected {list(_YEAR)}")
    label = name.replace("_", " ")
    known, announced = _YEAR[name], ANNOUNCED[name, _YEAR[name]]
    figures = {}
    for year in years:
        if year == known:
            figures[year] = announced
            continue
        if year not in report or (year > known and name == "taxable_maximum"):
            raise LookupError(f"no {label} for {year}")
        figure = report[year]
        if year > known and name == "wage_index":
            if known not in report:
                raise LookupError(
                    f"no {label} for {year}: the report's own {known}, "
                    "from which it grows, is missing"
                )
            figure = Amount(
                announced.value * figure.value / report[known].value,
                f"{figure.source}: its growth from {known}, on the level "
                f"announced in {announced.source}",
                f"{figure.place}; {announced.place}",
                "projected",
            )
        figures[year] = figure
    return figures
