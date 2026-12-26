"""What Social Security's table 6.B5.1 can say about the pile of claims.

Full retirement age (FRA) rose twice while the table was kept: for people
who reached 65 from 2003 on, and for people who reached 66 from 2021 on.
These tests ask whether the pile of claims at FRA moved with it, for each
sex:

- **The pile kept.** The awards at FRA in the first year of a rise, over
  the year before, divided by the same ratio for disability conversions,
  which by law happen at FRA.
- **Test 1, place.** If claims before FRA at 66 come only from the months
  that the rise adds, a line through 2021 to 2025 is near zero at zero.
- **Test 2, false age.** Nothing changed at 63, so the share that waits
  from 62 to 63 shouldn't jump.
- **Test 3, across the rises.** The two rises should have kept about the
  same part of the pile. They didn't: the test fails in the 2026 table.

The table also gets revised. ``revisions`` shows by how much between its
2023 and 2026 editions. It says nothing on how single persons respond.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction
from types import MappingProxyType

from populace_dynamics.claim_months import ClaimMonthError, table_number
from populace_dynamics.claiming import (
    _DEFAULT_REFERENCE,
    ClaimAgeReference,
    _load,
)

__all__ = [
    "TABLE_2026_PATH",
    "TABLE_2026_SHA256",
    "Revision",
    "SexTests",
    "TableTests",
    "count",
    "load_2026_table",
    "table_tests",
]

TABLE_2026_PATH = _DEFAULT_REFERENCE.with_name(
    "ssa_claim_ages_2026supplement.json"
)
TABLE_2026_SHA256 = (
    "1721f82ae6bc865a1e19f22a9578963032e7b30da9ba3f6f53448ab49fd17210"
)

#: How many pairs of a birth month and a month of age lie before FRA at 66
#: in each year.
_PAIRS = {2021: 23, 2022: 43, 2023: 63, 2024: 83, 2025: 103}

_PLACE_LIMIT = Fraction(1, 2)
_FALSE_AGE_LIMIT = 2
_ACROSS_LIMIT = Fraction(1, 10)


@dataclass(frozen=True)
class Revision:
    """The largest change of a column between the editions of one year.

    ``share_points`` is in percentage points and ``thousands`` in thousands
    of awards; the two can come from different columns.
    """

    share_points: Fraction
    thousands: Fraction


@dataclass(frozen=True)
class SexTests:
    """The tests for one sex. ``_holds`` says whether a test is passed."""

    pile_kept_2021: Fraction
    pile_kept_2003: Fraction
    #: Divided by 10/12 in place of conversions: only ten months of 2003
    #: had people reaching the new FRA.
    pile_kept_2003_by_months: Fraction
    place_at_zero: Fraction
    place_holds: bool
    #: In percentage points.
    false_age_rise: Fraction
    false_age_holds: bool
    gap_across_rises: Fraction
    across_rises_holds: bool
    revisions: Mapping[int, Revision]


@dataclass(frozen=True)
class TableTests:
    """The tests by sex, ``male`` and ``female``."""

    by_sex: Mapping[str, SexTests]


def load_2026_table() -> ClaimAgeReference:
    """The committed 2026 edition, after checking the file's hash.

    Each call reads the file again, so what one caller changes in the rows
    reaches no other. ``load_claim_age_reference`` hands out one shared copy.
    """
    digest = hashlib.sha256(TABLE_2026_PATH.read_bytes()).hexdigest()
    if digest != TABLE_2026_SHA256:
        raise ValueError(
            f"{TABLE_2026_PATH}: SHA-256 {digest} isn't {TABLE_2026_SHA256}"
        )
    return _load(TABLE_2026_PATH)


def _row(table: ClaimAgeReference, sex: str, year: int) -> dict:
    # Not claim_age_distribution, which gives 2022 for every later year.
    # Nor years(), which reads the men's rows alone.
    try:
        return table.row(sex, year)
    except KeyError:
        raise ClaimMonthError(
            "YEAR_MISSING",
            f"the {table.supplement_year} table has no row for {sex}, {year}",
        ) from None


def _share(
    table: ClaimAgeReference, sex: str, year: int, column: str
) -> Fraction:
    value = _row(table, sex, year)["raw"][column]
    return table_number(value, f"{column}, {sex}, {year}")


def count(
    table: ClaimAgeReference, sex: str, year: int, column: str
) -> Fraction:
    """Thousands of awards in one column, exactly as the table gives them."""
    awards = Fraction(_row(table, sex, year)["number_thousands"])
    return awards * _share(table, sex, year, column) / 100


def _at_zero(points: Mapping[int, Fraction]) -> Fraction:
    """The height of the least-squares line through the points at zero."""
    middle = Fraction(sum(points), len(points))
    mean = sum(points.values()) / len(points)
    slope = sum((x - middle) * y for x, y in points.items()) / sum(
        (x - middle) ** 2 for x in points
    )
    return mean - slope * middle


def _revisions(
    old: ClaimAgeReference, new: ClaimAgeReference, sex: str
) -> Mapping[int, Revision]:
    revisions = {}
    for year in sorted(int(year) for year in old._data[sex]):
        before, after = (_row(table, sex, year)["raw"] for table in (old, new))
        columns = [
            name
            for name in old.raw_columns
            if not before[name] is after[name] is None
        ]
        revisions[year] = Revision(
            max(
                abs(_share(new, sex, year, one) - _share(old, sex, year, one))
                for one in columns
            ),
            max(
                abs(count(new, sex, year, one) - count(old, sex, year, one))
                for one in columns
            ),
        )
    return MappingProxyType(revisions)


def table_tests(reference: ClaimAgeReference) -> TableTests:
    """Run every test on the 2026 edition, from ``load_2026_table()``.

    A failed test is a finding, not an error, so it's reported.
    """
    old = _load(_DEFAULT_REFERENCE)
    by_sex = {}
    for sex in ("male", "female"):

        def ratio(column: str, year: int, sex: str = sex) -> Fraction:
            before = count(reference, sex, year - 1, column)
            return count(reference, sex, year, column) / before

        def waits(year: int, sex: str = sex) -> Fraction:
            waited = count(reference, sex, year + 1, "age63")
            return waited / (waited + count(reference, sex, year, "age62"))

        conversions = "disability_conversion"
        kept_2021 = ratio("age66_at_fra", 2021) / ratio(conversions, 2021)
        pile_2003 = ratio("age65_at_fra", 2003)
        kept_2003 = pile_2003 / ratio(conversions, 2003)
        at_zero = _at_zero(
            {
                pairs: _share(reference, sex, year, "age66_before_fra")
                for year, pairs in _PAIRS.items()
            }
        )
        rise = 100 * (waits(2022) - waits(2021))
        gap = abs(kept_2021 - kept_2003)
        by_sex[sex] = SexTests(
            pile_kept_2021=kept_2021,
            pile_kept_2003=kept_2003,
            pile_kept_2003_by_months=pile_2003 / Fraction(10, 12),
            place_at_zero=at_zero,
            place_holds=at_zero < _PLACE_LIMIT,
            false_age_rise=rise,
            false_age_holds=rise < _FALSE_AGE_LIMIT,
            gap_across_rises=gap,
            across_rises_holds=gap <= _ACROSS_LIMIT,
            revisions=_revisions(old, reference, sex),
        )
    return TableTests(MappingProxyType(by_sex))
