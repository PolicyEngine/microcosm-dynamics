"""A second way to the earnings numbers, and the check that compares.

``mortality_ses`` raises or lowers the chance of dying by group of career
earnings.  Its numbers come from a printed table.  This module works from a
second, separate copy of that print and shares no code with the program that
makes the engine's table.  It says whether the two agree:

* :func:`compare_copies`: every cell and every line at the top of the two
  printed copies agree;
* :func:`check_chances`: no printed rate or chance gives a chance above 1;
* :func:`build_target`: what each group's chance of dying should be, over
  the Trustees', for the main run and the three beside it;
* :func:`check_engine`: the engine, run on made-up people, gives that;
* :func:`check_shuffled_copy`: the order of the print's lines is no matter;
* :func:`sort_people` and :func:`check_sorting`: a second sorting of the
  model's people into groups, and whether everybody's group agrees;
* :func:`beside_the_pass`, with :func:`compare_sources`,
  :func:`check_rates` and :func:`level`, and :func:`printed_life_years`:
  numbers that stand beside the pass.

No published number is in this file, and none has been compared yet.
``earnings_check_cases`` holds an invented print and the wrong tables and
sortings that this check has to catch.
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from fractions import Fraction
from functools import lru_cache
from typing import Any

import numpy as np
import pandas as pd

from populace_dynamics.data import tr2026
from populace_dynamics.data.life_table import (
    life_expectancy_profile,
    period_life_table,
)
from populace_dynamics.engine.loop import PeriodContext

FIRST_YEAR, LAST_YEAR = 2010, 2100
YEARS = tuple(range(FIRST_YEAR, LAST_YEAR + 1))
MAX_AGE = 120
#: Below this age nobody has a group, and every number is 0.
FIRST_AGE = 62
#: Years of life are counted from 65 to the last age of the Trustees' table.
LIFE_AGE, TABLE_LAST_AGE = 65, 119
SEXES = ("female", "male")
RUNS = ("main", "growing", "shrinking", "before_pandemic")
#: By how much the growing and shrinking runs change the ratios by 2100.
GROWTH = {"main": 0.0, "growing": 0.5, "shrinking": -0.5}
PANDEMIC_YEAR = 2020

#: What the column ``rate`` can hold, and for how many people a number in
#: it can stand.
RATE, CHANCE = "rate", "chance"
PEOPLE_COUNTS = ("1", "100", "1000", "100000")
#: The lines above the columns, in this order.
TOP_LINES = ("T", "B", "U", "K")
#: Dashes and stars; a printed cell with nothing else is a blank.
BLANK_SIGNS = "-\u2010\u2011\u2012\u2013\u2014\u2015\u2212*"
#: No page prints a number in any other way, once commas and marks are gone.
PRINTED_NUMBER = re.compile(r"[0-9]+\.?[0-9]*|\.[0-9]+")

NOBODY = "none"
NOT_MODELED = "not_modeled"
EARNINGS_COLUMN = "earnings_group"
OTHER_COLUMNS = ("education_mortality", "race_mortality")

#: The limits.  Nobody loosens them after a table fails.
CHANCE_LIMIT = 1e-4
LIFE_YEARS_LIMIT = 0.1
DEATHS_LIMIT = 1e-9
#: Differences below this are the computer's rounding, not the table's.
ROUNDING = 1e-9

#: Made-up people: weight in the groups, in ``none``, disabled.
GROUPS_WEIGHT, NOBODY_WEIGHT, DISABLED_WEIGHT = 0.80, 0.15, 0.05

#: Who can be ranked: the present benefit formula starts with people who
#: turn 62 after 1978.
FIRST_BIRTH_YEAR = 1917
#: First year with a disability benefit, for somebody who never had one.
#: A missing value means that nobody knows.
NEVER = 9999
FEWEST_RANKED_TOGETHER = 50
CUT_ROUNDING = 1e-9

#: Smallest PSID counts that may be shown: people behind a row, in a cell.
PSID_ROW, PSID_CELL = 100, 10

INCONSISTENT = "GRADIENT_SOURCES_INCONSISTENT"


@dataclass(frozen=True)
class Verdict:
    """Pass or fail for one rule, with the cell that failed worst."""

    rule: str
    passed: bool
    run: str = ""
    cell: Mapping[str, Any] = field(default_factory=dict)
    size: float = 0.0
    failures: int = 0
    note: str = ""


def all_pass(verdicts: Iterable[Verdict]) -> bool:
    """Whether there is at least one verdict and none failed."""
    listed = list(verdicts)
    return bool(listed) and all(verdict.passed for verdict in listed)


def _worst(
    rule: str,
    run: str,
    size: np.ndarray,
    limit: float,
    axes: Mapping[str, Sequence[Any]],
    *,
    counted: np.ndarray | None = None,
    note: str = "",
) -> Verdict:
    """Fail if any counted size is above the limit or isn't a number."""
    values = np.where(np.isnan(size), np.inf, size)
    if counted is not None:
        values = np.where(counted, values, 0.0)
    wrong = values > limit
    place = np.unravel_index(int(np.argmax(values)), values.shape)
    failed = bool(wrong.any())
    cell = {
        name: labels[index]
        for (name, labels), index in zip(axes.items(), place, strict=True)
    }
    return Verdict(
        rule=rule,
        passed=not failed,
        run=run,
        cell=cell if failed else {},
        size=float(values[place]),
        failures=int(np.count_nonzero(wrong)),
        note=note,
    )


# -- The printed copy ------------------------------------------------------

COPY_COLUMNS = (
    "year",
    "year_last",
    "sex",
    "age_lower",
    "age_upper",
    "group",
    "share",
    "ratio",
    "rate",
    "page",
)


@dataclass(frozen=True)
class Line:
    """One line of the print.  Its numbers stay text, as printed."""

    year: int
    year_last: int
    sex: str
    age_lower: int
    age_upper: int | None
    group: int
    share: str
    ratio: str
    rate: str
    page: str

    @property
    def key(self) -> tuple[int, str, int, int]:
        return self.year, self.sex, self.age_lower, self.group


@dataclass(frozen=True)
class PrintedCopy:
    """One person's copy of the printed table.

    ``per_people`` is the number of people that a printed rate or chance
    stands for, and ``rate_is`` says which of the two the print holds.
    Both are empty if it holds neither.
    """

    last_year: int
    first_birth_year: int
    lines: tuple[Line, ...]
    per_people: int | None = None
    rate_is: str = ""

    @property
    def groups(self) -> int:
        return max(line.group for line in self.lines)

    @property
    def uses_rates(self) -> bool:
        """The rates stand in if no number stands under ``ratio``."""
        return not any(line.ratio for line in self.lines)

    def chance(self, line: Line) -> float:
        """A line's rate or chance as one person's chance of dying."""
        if line.rate == "":
            return float("nan")
        value = _number(line.rate) / self.per_people
        return chance_from_rate(value) if self.rate_is == RATE else value


def _number(text: str) -> float:
    """A printed number, digits with at most one point; a blank is ``nan``."""
    if text == "":
        return float("nan")
    if not PRINTED_NUMBER.fullmatch(text):
        raise ValueError(f"{text!r} is not a printed number")
    return float(text)


def _whole(text: str, column: str) -> int:
    if not (text.isascii() and text.isdecimal()):
        raise ValueError(f"{column} needs a whole number, not {text!r}")
    return int(text)


def _cell(text: str) -> str:
    """A printed cell's text; one with only dashes or stars is a blank."""
    return text if text.strip(BLANK_SIGNS) else ""


def read_copy(text: str) -> PrintedCopy:
    """Read a printed copy and refuse one that contradicts itself.

    It's a strict form, so that a slip shows.  Not even a space may stand
    beside a number.
    """
    rows = csv.reader(io.StringIO(text.removeprefix("\ufeff")))
    cells = [row for row in rows if any(row)]
    marks: dict[str, str] = {}
    for name, row in zip(TOP_LINES, cells, strict=False):
        if row[0] != name or len(row) < 2 or any(row[2:]):
            raise ValueError(
                f"a printed copy starts with the lines {', '.join(TOP_LINES)}"
                f", each with one cell; {name!r} is missing"
            )
        marks[name] = row[1]
    if tuple(marks) != TOP_LINES or marks["U"] not in ("", *PEOPLE_COUNTS):
        raise ValueError(f"U must be one of {PEOPLE_COUNTS}, or empty")
    columns, *cells = cells[len(TOP_LINES) :] or [[]]
    if tuple(columns) != COPY_COLUMNS:
        raise ValueError(f"the columns must be {', '.join(COPY_COLUMNS)}")
    lines = []
    for row in cells:
        if len(row) != len(COPY_COLUMNS):
            raise ValueError(f"a line has {len(row)} cells: {row}")
        cell = dict(zip(COPY_COLUMNS, row, strict=True))
        upper = cell["age_upper"]
        line = Line(
            year=_whole(cell["year"], "year"),
            year_last=_whole(cell["year_last"], "year_last"),
            sex=cell["sex"],
            age_lower=_whole(cell["age_lower"], "age_lower"),
            age_upper=_whole(upper, "age_upper") if upper else None,
            group=_whole(cell["group"], "group"),
            share=_cell(cell["share"]),
            ratio=_cell(cell["ratio"]),
            rate=_cell(cell["rate"]),
            page=cell["page"],
        )
        for number in (line.share, line.ratio, line.rate):
            _number(number)
        lines.append(line)
    copy = PrintedCopy(
        last_year=_whole(marks["T"], "T"),
        first_birth_year=_whole(marks["B"], "B"),
        lines=tuple(lines),
        per_people=int(marks["U"]) if marks["U"] else None,
        rate_is=marks["K"],
    )
    _refuse_contradictions(copy)
    return copy


def _refuse_contradictions(copy: PrintedCopy) -> None:
    lines = copy.lines
    has_rate = any(line.rate for line in lines)
    if copy.per_people is None and copy.rate_is == "":
        if has_rate:
            raise ValueError("a print with rates needs the lines U and K")
    elif copy.per_people is None:
        raise ValueError("U is empty, and K isn't")
    elif copy.rate_is not in (RATE, CHANCE):
        raise ValueError(f"K must be {RATE!r} or {CHANCE!r}")
    elif not has_rate:
        # Most likely, somebody forgot the column.
        raise ValueError("U and K are filled, but no rate stands in the copy")
    if {line.sex for line in lines} != set(SEXES):
        raise ValueError(f"the print must cover the sexes {SEXES}")
    if {line.group for line in lines} != set(range(1, copy.groups + 1)):
        raise ValueError("groups must count up from 1 without a gap")
    if len({line.key for line in lines}) != len(lines):
        raise ValueError("a cell stands in the print twice")
    if not copy.last_year < LAST_YEAR:
        raise ValueError(f"T must be before {LAST_YEAR}")
    last: dict[tuple[int, str], int] = {}
    ends: dict[tuple[int, str], dict[int, int | None]] = {}
    for line in lines:
        where = f"{line.year}, {line.sex}, {line.age_lower}"
        if not line.year <= line.year_last <= copy.last_year:
            raise ValueError(f"{where}: its years don't fit with T")
        if last.setdefault((line.year, line.sex), line.year_last) != (
            line.year_last
        ):
            raise ValueError(f"{where}: two prints start in one year")
        bands = ends.setdefault((line.year, line.sex), {})
        if bands.setdefault(line.age_lower, line.age_upper) != (
            line.age_upper
        ):
            raise ValueError(f"{where}: one band has two ends")
    for (year, sex), bands in ends.items():
        ordered = sorted(bands.items())
        for (lower, upper), (following, _) in zip(
            ordered, ordered[1:], strict=False
        ):
            # A gap between two bands is a band that isn't printed.
            if upper is None or not lower <= upper < following:
                raise ValueError(
                    f"{year}, {sex}: the band from {lower} must end before "
                    f"{following}"
                )
        # The ages here end at 120, so a later one is most likely a slip.
        lower, upper = ordered[-1]
        if not lower <= (MAX_AGE if upper is None else upper) <= MAX_AGE:
            raise ValueError(
                f"{year}, {sex}: from {lower} to {upper} is no band"
            )


def write_copy(copy: PrintedCopy) -> str:
    """The text of a printed copy, as :func:`read_copy` reads it."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["T", copy.last_year])
    writer.writerow(["B", copy.first_birth_year])
    writer.writerow(["U", "" if copy.per_people is None else copy.per_people])
    writer.writerow(["K", copy.rate_is])
    writer.writerow(COPY_COLUMNS)
    for line in copy.lines:
        values = [getattr(line, column) for column in COPY_COLUMNS]
        writer.writerow(["" if value is None else value for value in values])
    return out.getvalue()


def compare_copies(first: str, second: str) -> Verdict:
    """Two people copied the print separately; every cell must agree.

    So must the lines at the top.  Cells are compared as text, since 1.30
    and 1.3 are different prints.  The order of the lines doesn't count.
    A dash, a star and a missing line are all blanks, so a line without any
    number agrees with no line at all.
    """
    rule = "the two copies agree"
    one, other = read_copy(first), read_copy(second)
    different: list[dict[str, Any]] = []
    # The number of groups is no line at the top, but a group without any
    # number would otherwise be lost with its blank lines.
    top = "last_year", "first_birth_year", "per_people", "rate_is", "groups"
    for mark in top:
        if getattr(one, mark) != getattr(other, mark):
            different.append({"column": mark})
    ones, others = (
        {
            line.key: line
            for line in copy.lines
            if line.share or line.ratio or line.rate
        }
        for copy in (one, other)
    )
    for key in sorted(set(ones) | set(others)):
        cell = dict(zip(("year", "sex", "age", "group"), key, strict=True))
        if key not in ones or key not in others:
            different.append(cell | {"column": "the whole line"})
            continue
        for column in COPY_COLUMNS:
            if getattr(ones[key], column) != getattr(others[key], column):
                different.append(cell | {"column": column})
    return Verdict(
        rule=rule,
        passed=not different,
        cell=different[0] if different else {},
        failures=len(different),
    )


# -- From the copy to the target -------------------------------------------


@dataclass(frozen=True)
class _Print:
    """What one sex has in one printed year; ``nan`` where it's blank.

    It holds only the bands that count as printed.
    """

    #: Whether the values are ratios; if not, they're chances.
    ratios: bool
    year: int
    year_last: int
    lowers: tuple[int, ...]
    uppers: tuple[int | None, ...]
    #: Band by group.
    values: np.ndarray
    shares: np.ndarray

    def band_order(self, lower: int) -> list[int]:
        """The band at this age, then the younger, then the older ones."""
        younger = [i for i, low in enumerate(self.lowers) if low <= lower]
        older = [i for i, low in enumerate(self.lowers) if low > lower]
        return younger[::-1] + older

    def ends(self, first_birth_year: int) -> list[int]:
        """The last age of each band.

        An open band ends at the age of the oldest people whom the study
        counts that year, but not before its first age.
        """
        oldest = self.year_last - 1 - first_birth_year
        return [
            max(oldest, lower) if upper is None else upper
            for lower, upper in zip(self.lowers, self.uppers, strict=True)
        ]

    def first_band(self, first_birth_year: int) -> int:
        """The first band with ages from 62 on, or else the last one.

        A band that ends before 62 only helps to fill blanks.
        """
        ends = self.ends(first_birth_year)
        old = [band for band, end in enumerate(ends) if end >= FIRST_AGE]
        return old[0] if old else len(ends) - 1


def chance_from_rate(rate: Any) -> Any:
    """A yearly rate as a chance: deaths spread evenly over the year."""
    return rate / (1 + rate / 2)


def rate_from_chance(chance: Any) -> Any:
    """A chance as a yearly rate, the other way around."""
    return chance / (1 - chance / 2)


def check_chances(copy: PrintedCopy) -> Verdict:
    """Nobody's chance of dying is above 1, whatever a print holds.

    If one is, somebody looks at the lines ``U`` and ``K`` and at the page
    again.  This holds for a print with ratios, too.
    """
    chances = {line.key: copy.chance(line) for line in copy.lines}
    above = {key: chance for key, chance in chances.items() if chance > 1}
    worst = max(above, key=above.__getitem__, default=None)
    names = ("year", "sex", "age", "group")
    return Verdict(
        rule="no printed chance is above 1",
        passed=worst is None,
        cell={} if worst is None else dict(zip(names, worst, strict=True)),
        size=0.0 if worst is None else above[worst],
        failures=len(above),
    )


def _prints(
    copy: PrintedCopy, sex: str, ends_before: int | None = None
) -> list[_Print]:
    """The years that count as printed for this sex, in order.

    A band in which no group has a value above 0 doesn't count, and then a
    year in which a group has no value in any band doesn't either.  Their
    sizes go too.
    """
    uses_rates = copy.uses_rates
    found: dict[int, list[Line]] = {}
    for line in copy.lines:
        if line.sex == sex and (
            ends_before is None or line.year_last < ends_before
        ):
            found.setdefault(line.year, []).append(line)
    out = []
    for year, lines in sorted(found.items()):
        bands = dict(
            sorted({(line.age_lower, line.age_upper) for line in lines})
        )
        place = {lower: i for i, lower in enumerate(bands)}
        values = np.full((len(bands), copy.groups), np.nan)
        shares = values.copy()
        for line in lines:
            at = place[line.age_lower], line.group - 1
            shares[at] = _number(line.share)
            value = copy.chance(line) if uses_rates else _number(line.ratio)
            # A zero is a blank: nobody's chance of dying is 0.
            values[at] = value if value > 0 else np.nan
        counts = np.isfinite(values).any(axis=1)
        values, shares = values[counts], shares[counts]
        kept = [
            band
            for band, count in zip(bands.items(), counts, strict=True)
            if count
        ]
        if np.isfinite(values).any(axis=0).all():
            out.append(
                _Print(
                    ratios=not uses_rates,
                    year=year,
                    year_last=lines[0].year_last,
                    lowers=tuple(lower for lower, _ in kept),
                    uppers=tuple(upper for _, upper in kept),
                    values=values,
                    shares=shares,
                )
            )
    return out


def _nearest(years: Sequence[int], year: int) -> list[int]:
    """Positions from the nearest year on; of two, the earlier first."""
    return sorted(
        range(len(years)), key=lambda i: (abs(years[i] - year), years[i])
    )


def _filled_shares(prints: Sequence[_Print], at: int) -> np.ndarray:
    """Sizes as printed, with the missing ones filled: band by group.

    A missing size comes from the next younger band that has one, or else
    the next older.  If none has, it comes from the nearest printed year
    that has one, by the same steps, starting there with the band at the
    same age.  If a group has no size in any year, all sizes are equal.
    """
    here = prints[at]
    years = [printed.year for printed in prints]
    shares = here.shares.copy()
    for band, group in zip(*np.nonzero(np.isnan(shares)), strict=True):
        for i in _nearest(years, here.year):
            order = prints[i].band_order(here.lowers[band])
            sizes = prints[i].shares[order, group]
            if np.isfinite(sizes).any():
                shares[band, group] = sizes[np.isfinite(sizes)][0]
                break
        else:
            return np.full(shares.shape, 1 / shares.shape[1])
    return shares


def _sizes(prints: Sequence[_Print], at: int) -> np.ndarray:
    """The filled sizes; without any size above 0, a band has no average."""
    shares = _filled_shares(prints, at)
    if (shares.sum(axis=1) <= 0).any():
        raise ValueError(
            f"{prints[at].year}: a band's sizes add up to nothing"
        )
    return shares


def _filled_values(here: _Print, shares: np.ndarray) -> np.ndarray:
    """Printed values with the blanks filled: band by group.

    A blank takes the group's printed value from the next younger band
    that has one, or else the next older, times a quotient: the average of
    the groups that both bands print, here over there, both with this
    band's sizes.  Only groups with a size above 0 count there.  If there is
    none, the quotient is 1 between ratios.  Rates and chances rise with
    age, so there the blank stays, as ``nan``.
    """
    values = here.values.copy()
    printed = np.isfinite(here.values)
    for band, group in zip(*np.nonzero(~printed), strict=True):
        there = next(
            i for i in here.band_order(here.lowers[band]) if printed[i, group]
        )
        both = printed[band] & printed[there]
        size = shares[band, both]
        quotient = 1.0 if here.ratios else np.nan
        if size.sum() > 0:
            quotient = (size @ here.values[band, both]) / (
                size @ here.values[there, both]
            )
        values[band, group] = here.values[there, group] * quotient
    return values


@dataclass(frozen=True)
class RunTarget:
    """What one run should give, by year, sex, age and group.

    ``ratio`` is each group's chance of dying over the Trustees', 1 below
    62.  ``size`` is each group's share among people in a group.
    ``size_sum`` is what the sizes added up to before they were divided.
    """

    name: str
    ratio: np.ndarray
    size: np.ndarray
    size_sum: np.ndarray
    #: The years that count as printed, by sex.
    printed: Mapping[str, tuple[int, ...]]

    @property
    def groups(self) -> int:
        return self.ratio.shape[-1]


def _band_at(
    prints: Sequence[_Print], at: int, age: int, first_birth_year: int
) -> tuple[int, int]:
    """Which printed year and band an age from 62 on takes its number from.

    The first band reaches down to 62.  In the last printed year, each band
    reaches up to the next one, and the last one up to 120.  Before, an age
    above the last band or in a gap between two goes to the next printed
    year, step by step.
    """
    while True:
        here = prints[at]
        first = here.first_band(first_birth_year)
        starts = [FIRST_AGE, *here.lowers[first + 1 :]]
        ends = here.ends(first_birth_year)[first:]
        if at == len(prints) - 1:
            ends = [*(start - 1 for start in starts[1:]), MAX_AGE]
        for band, (start, end) in enumerate(
            zip(starts, ends, strict=True), start=first
        ):
            if start <= age <= end:
                return at, band
        at += 1


def _build_run(
    copy: PrintedCopy, name: str, ends_before: int | None = None
) -> RunTarget | None:
    by_sex = {sex: _prints(copy, sex, ends_before) for sex in SEXES}
    if not all(by_sex.values()):
        return None
    shape = (len(YEARS), len(SEXES), MAX_AGE + 1)
    ratio = np.ones((*shape, copy.groups))
    size = np.empty((*shape, copy.groups))
    size_sum = np.empty(shape)
    for s, sex in enumerate(SEXES):
        prints = by_sex[sex]
        shares = [_sizes(prints, at) for at in range(len(prints))]
        values = [
            _filled_values(here, share)
            for here, share in zip(prints, shares, strict=True)
        ]
        for here, value in zip(prints, values, strict=True):
            for band, group in np.argwhere(np.isnan(value)):
                raise ValueError(
                    f"{sex}, {here.year}, the band from {here.lowers[band]}: "
                    f"group {group + 1} is blank, and the band that could "
                    "lend its rate shares no group with this one"
                )
        # All bands of all years below each other, and for each printed
        # year the line that an age takes its number and sizes from.
        above = np.cumsum([0, *(len(here.lowers) for here in prints)])
        all_shares, all_values = np.concatenate(shares), np.concatenate(values)
        line_at = np.array(
            [
                [
                    above[source] + band
                    for source, band in (
                        _band_at(
                            prints,
                            at,
                            max(age, FIRST_AGE),
                            copy.first_birth_year,
                        )
                        for age in range(MAX_AGE + 1)
                    )
                ]
                for at in range(len(prints))
            ]
        )
        for y, year in enumerate(YEARS):
            # A printed year holds until the next one.  Before the first,
            # the first one counts.
            begun = sum(here.year <= year for here in prints)
            lines = line_at[max(begun - 1, 0)]
            # After the last year that the study covers, the ratios grow or
            # shrink step by step; this is their power.
            after = max(0, year - copy.last_year)
            power = 1 + GROWTH.get(name, 0.0) * after / (
                LAST_YEAR - copy.last_year
            )
            share = all_shares[lines]
            size_sum[y, s] = share.sum(axis=-1)
            size[y, s] = share / size_sum[y, s][:, None]
            value = all_values[lines] ** power
            average = (size[y, s] * value).sum(axis=-1, keepdims=True)
            ratio[y, s, FIRST_AGE:] = (value / average)[FIRST_AGE:]
    return RunTarget(
        name=name,
        ratio=ratio,
        size=size,
        size_sum=size_sum,
        printed={
            sex: tuple(here.year for here in by_sex[sex]) for sex in SEXES
        },
    )


def build_target(
    copy: PrintedCopy, *, stop: bool = True
) -> dict[str, RunTarget]:
    """The target for the main run and the three that stand beside it.

    ``before_pandemic`` counts only prints that end before 2020.  If a sex
    has none, that run is left out.  A printed chance above 1 stops all of
    it; only a test of the check itself turns that off.  So does a band
    whose sizes add up to 0, or a blank rate that no other band can fill.
    """
    chances = check_chances(copy)
    if stop and not chances.passed:
        raise ValueError(
            f"a chance above 1 at {chances.cell}: look at U and K again"
        )
    out = {}
    for name in RUNS:
        ends_before = PANDEMIC_YEAR if name == "before_pandemic" else None
        run = _build_run(copy, name, ends_before)
        if run is not None:
            out[name] = run
        elif name != "before_pandemic":
            raise ValueError("a sex has no year in which every group prints")
    return out


# -- The engine against the target -----------------------------------------


@lru_cache(maxsize=1)
def trustees_chances() -> np.ndarray:
    """The Trustees' chances by year, sex and age, from the repository.

    Their table ends at 119; at 120 the chance is that at 119.
    """
    out = np.empty((len(YEARS), len(SEXES), MAX_AGE + 1))
    for y, year in enumerate(YEARS):
        for s, sex in enumerate(SEXES):
            chances = tr2026.death_probability(year, sex)
            if chances.shape != (TABLE_LAST_AGE + 1,):
                raise ValueError("the Trustees' table must end at 119")
            out[y, s, :MAX_AGE] = chances
            out[y, s, MAX_AGE] = chances[TABLE_LAST_AGE]
    out.setflags(write=False)
    return out


def _members(groups: int) -> tuple[str, ...]:
    """The made-up people in one cell, in order."""
    return (
        *(str(group) for group in range(1, groups + 1)),
        NOBODY,
        "disabled",
        "converted",
    )


def made_up_people(
    target: RunTarget, year: int, weight_column: str
) -> pd.DataFrame:
    """At each sex and age: every group, ``none`` and disabled people.

    Half of the disabled have a converted benefit, and all of them have
    group 1 from before.
    """
    y = YEARS.index(year)
    members = _members(target.groups)
    cells = len(SEXES) * (MAX_AGE + 1)
    weights = np.empty((len(SEXES), MAX_AGE + 1, len(members)))
    weights[..., : target.groups] = GROUPS_WEIGHT * target.size[y]
    weights[..., target.groups] = NOBODY_WEIGHT
    weights[..., target.groups + 1 :] = DISABLED_WEIGHT / 2
    age = np.tile(np.repeat(np.arange(MAX_AGE + 1), len(members)), len(SEXES))
    member = np.tile(np.array(members, dtype=object), cells)
    disabled = np.isin(member, ["disabled", "converted"])
    conversion = pd.array([pd.NA] * len(member), dtype="Int64")
    conversion[member == "converted"] = year - 1
    people = pd.DataFrame(
        {
            "person_id": np.arange(len(member)),
            "sex": np.repeat(
                np.array(SEXES, dtype=object), (MAX_AGE + 1) * len(members)
            ),
            "age": age,
            "birth_year": year - 1 - age,
            "year": year - 1,
            weight_column: weights.ravel(),
            EARNINGS_COLUMN: np.where(disabled, "1", member),
            "di_entitled": member == "disabled",
            "di_conversion_year": conversion,
        }
    )
    for column in OTHER_COLUMNS:
        people[column] = NOT_MODELED
    return people


def years_of_life(chances: np.ndarray) -> np.ndarray:
    """Years of life at 65 from chances by age, the last axis from 0 on.

    Start with 1 at 65, multiply by 1 minus the chance at each age, and add
    the average of before and after from 65 to 119.
    """
    chance = chances[..., LIFE_AGE : TABLE_LAST_AGE + 1]
    after = np.cumprod(1 - chance, axis=-1)
    before = np.concatenate(
        [np.ones((*after.shape[:-1], 1)), after[..., :-1]], axis=-1
    )
    return ((before + after) / 2).sum(axis=-1)


def _positions(years: Sequence[int]) -> list[int]:
    return [YEARS.index(int(year)) for year in years]


def target_life_years(
    target: RunTarget,
    years: Sequence[int] = YEARS,
    engine: np.ndarray | None = None,
) -> np.ndarray:
    """Years of life at 65 that the target gives: year, sex, group.

    The engine holds a chance at 1 and spreads that group's other deaths
    over everybody else.  So at an age where a target chance reaches 1, all
    groups take their chance from ``engine``, the engine's own on made-up
    people by year, sex, age and group.  Without it, a chance above 1 counts
    as 1: two printed tables side by side know no engine.
    """
    at = _positions(years)
    chances = trustees_chances()[at][..., None] * target.ratio[at]
    if engine is not None:
        reaches_one = (chances >= 1).any(axis=-1, keepdims=True)
        chances = np.where(reaches_one, engine, chances)
    return years_of_life(np.moveaxis(np.minimum(1, chances), 2, -1))


def _check_life_tables(
    run: str, chances: np.ndarray, axes: Mapping[str, Sequence[Any]]
) -> Verdict:
    """The groups' tables pass the checks in ``data/life_table.py``.

    That module closes the table with everybody who is still alive at 119,
    while our years stop there, so the two differ by exactly that rest.
    """
    rule = "the years-of-life tables pass the repository's checks"
    size = np.zeros(chances.shape[:-1])
    note = ""
    for place in np.ndindex(size.shape):
        chance = chances[place][: TABLE_LAST_AGE + 1]
        try:
            # The factor for age 0 doesn't reach 65; any one will do.
            table = period_life_table(chance, f0=0.5, radix=1.0)
            profile = life_expectancy_profile(chance)
        except ValueError as error:
            size[place], note = np.inf, str(error)
            continue
        alive, last = table.lx[LIFE_AGE], chance[-1]
        rest = table.lx[-1] * (1 - last / 2) * (1 / last - 1)
        ours = years_of_life(chance) * alive
        size[place] = max(
            abs(ours + rest - table.Tx[LIFE_AGE]),
            abs(profile[LIFE_AGE] * alive - table.Tx[LIFE_AGE]),
            np.abs(table.dx[:-1] + np.diff(table.lx)).max(),
            max(0.0, np.diff(table.lx).max()),
            max(0.0, np.diff(table.Tx).max()),
            max(0.0, -table.lx.min(), -table.Tx.min()),
        )
    return _worst(rule, run, size, ROUNDING, axes, note=note)


def _in_year(year: int) -> PeriodContext:
    return PeriodContext(period_index=0, year=year, draw_index=0, metadata={})


def engine_chances(
    model: Any, target: RunTarget, years: Sequence[int] = YEARS
) -> np.ndarray:
    """The groups' chances in the engine on the made-up people.

    By year, sex, age and group.
    """
    out = []
    for year in years:
        people = made_up_people(target, year, model.weight_column)
        chances = model.evaluate(people, _in_year(year))[0]
        by_member = chances.reshape(len(SEXES), MAX_AGE + 1, -1)
        out.append(by_member[..., : target.groups])
    return np.stack(out)


def check_engine(
    model: Any, target: RunTarget, years: Sequence[int] = YEARS
) -> list[Verdict]:
    """Run the engine on made-up people and compare with the target.

    ``model`` is a ``DifferentialMortality``.  It says itself which column
    holds the weights.
    """
    run = target.name
    column = model.weight_column
    if column is None:
        raise ValueError("the check needs an engine that uses weights")
    members = _members(target.groups)
    at = _positions(years)
    shape = (len(at), len(SEXES), MAX_AGE + 1, len(members))
    chances, shuffled, weights = (np.empty(shape) for _ in range(3))
    shuffle = np.random.default_rng(20261224)
    for i, year in enumerate(years):
        people = made_up_people(target, year, column)
        context = _in_year(year)
        order = shuffle.permutation(len(people))
        mixed = np.empty(len(people))
        try:
            straight = model.evaluate(people, context)[0]
            mixed[order] = model.evaluate(
                people.iloc[order].reset_index(drop=True), context
            )[0]
        except (KeyError, ValueError) as error:
            return [
                Verdict(
                    rule="the engine runs",
                    passed=False,
                    run=run,
                    cell={"year": year},
                    size=float("inf"),
                    failures=1,
                    note=f"{type(error).__name__}: {error}",
                )
            ]
        chances[i] = straight.reshape(shape[1:])
        shuffled[i] = mixed.reshape(shape[1:])
        weights[i] = people[column].to_numpy().reshape(shape[1:])

    groups = target.groups
    trustees = trustees_chances()[at]
    axes = {
        "year": tuple(years),
        "sex": SEXES,
        "age": range(MAX_AGE + 1),
    }
    sorted_people = slice(0, groups + 1)

    # Each group's chance over the Trustees', and that of ``none``.  A cell
    # in which a target chance reaches 1 is left out.
    wanted = np.ones((*shape[:-1], groups + 1))
    wanted[..., :groups] = target.ratio[at]
    reaches_one = (trustees[..., None] * wanted >= 1).any(axis=-1)
    with np.errstate(divide="ignore", invalid="ignore"):
        off = np.abs(
            chances[..., sorted_people] / trustees[..., None] / wanted - 1
        )
    verdicts = [
        _worst(
            "each group's chance over the Trustees'",
            run,
            off,
            CHANCE_LIMIT,
            axes | {"group": members[sorted_people]},
            counted=~np.broadcast_to(reaches_one[..., None], off.shape),
            note=f"{int(reaches_one.sum())} cells left out: a chance of 1",
        )
    ]

    # Years of life at 65, and the groups in the target's order.
    by_group = {name: axes[name] for name in ("year", "sex")} | {
        "group": members[:groups]
    }
    in_groups = chances[..., :groups]
    ours = target_life_years(target, years, in_groups)
    theirs = years_of_life(np.moveaxis(in_groups, 2, -1))
    verdicts.append(
        _worst(
            "years of life at 65",
            run,
            np.abs(theirs - ours),
            LIFE_YEARS_LIMIT,
            by_group,
        )
    )
    longer = ours[..., :, None] - ours[..., None, :] > ROUNDING
    turned = longer & ~(theirs[..., :, None] > theirs[..., None, :])
    verdicts.append(
        _worst(
            "the groups' order by years of life",
            run,
            turned.astype(float),
            0.5,
            by_group | {"should live longer than": members[:groups]},
        )
    )

    # What must hold whatever the ratios are.
    deaths = (weights * chances).sum(axis=-1)
    expected = weights.sum(axis=-1) * trustees
    verdicts.append(
        _worst(
            "each cell's deaths are the Trustees'",
            run,
            np.abs(deaths / expected - 1),
            DEATHS_LIMIT,
            axes,
        )
    )
    verdicts.append(
        _worst(
            "disabled people have exactly the Trustees' chance",
            run,
            np.abs(chances[..., groups + 1 :] - trustees[..., None]),
            0.0,
            axes | {"group": members[groups + 1 :]},
        )
    )
    verdicts.append(
        _worst(
            "shuffled people change nothing",
            run,
            np.abs(chances - shuffled),
            0.0,
            axes | {"group": members},
        )
    )
    verdicts.append(
        _check_life_tables(run, np.moveaxis(in_groups, 2, -1), by_group)
    )
    return verdicts


TableMaker = Callable[[str], Mapping[str, pd.DataFrame]]
ModelMaker = Callable[[pd.DataFrame], Any]


def shuffled_copy(text: str, seed: int = 20261224) -> str:
    """The same print with its lines in another order."""
    copy = read_copy(text)
    order = np.random.default_rng(seed).permutation(len(copy.lines))
    return write_copy(replace(copy, lines=tuple(copy.lines[i] for i in order)))


def _table_numbers(table: pd.DataFrame) -> pd.Series:
    """An engine table's numbers by single age, in one fixed order."""
    keys = ["year", "dimension", "category", "sex"]
    table = table.reset_index(drop=True)
    lower = table["age_lower"].to_numpy(dtype=int)
    count = table["age_upper"].to_numpy(dtype=int) - lower + 1
    first = np.repeat(np.cumsum(count) - count, count)
    wide = table.loc[table.index.repeat(count), keys].reset_index(drop=True)
    wide["age"] = np.repeat(lower, count) + np.arange(count.sum()) - first
    wide["number"] = np.repeat(
        table["log_relative_risk"].to_numpy(dtype=float), count
    )
    return wide.set_index([*keys, "age"])["number"].sort_index()


def check_shuffled_copy(text: str, make_tables: TableMaker) -> list[Verdict]:
    """A copy with its lines in another order gives the same tables."""
    straight = make_tables(text)
    mixed = make_tables(shuffled_copy(text))
    verdicts = []
    for run in sorted(set(straight) | set(mixed)):
        rule = "a shuffled copy gives the same table"
        if run not in straight or run not in mixed:
            verdicts.append(
                Verdict(rule, False, run, failures=1, note="a run is gone")
            )
            continue
        one = _table_numbers(straight[run])
        other = _table_numbers(mixed[run])
        if not one.index.equals(other.index):
            verdicts.append(
                Verdict(rule, False, run, failures=1, note="other cells")
            )
            continue
        # Sums taken in another order may differ in the last digit.
        verdicts.append(
            _worst(
                rule,
                run,
                np.abs(one.to_numpy() - other.to_numpy()),
                1e-12,
                {"cell": one.index},
            )
        )
    return verdicts


def check_release(
    copy_a: str,
    copy_b: str,
    make_tables: TableMaker,
    make_model: ModelMaker,
    years: Sequence[int] = YEARS,
) -> list[Verdict]:
    """Everything that has to pass before a table is released.

    ``make_tables`` is the first program: it turns copy A into the engine's
    tables, by run.  ``make_model`` puts one of them into the engine.
    """
    verdicts = [compare_copies(copy_a, copy_b)]
    verdicts.append(
        max(
            (check_chances(read_copy(copy)) for copy in (copy_a, copy_b)),
            key=lambda verdict: verdict.size,
        )
    )
    if not verdicts[-1].passed:
        return verdicts
    target = build_target(read_copy(copy_b))
    if "before_pandemic" not in target:
        verdicts.append(
            Verdict(
                "a run is left out",
                True,
                "before_pandemic",
                note="no print ends before 2020",
            )
        )
    tables = make_tables(copy_a)
    if set(tables) != set(target):
        verdicts.append(
            Verdict(
                "the same runs are there",
                False,
                failures=len(set(tables) ^ set(target)),
                note=f"{sorted(tables)}, but should be {sorted(target)}",
            )
        )
    for run in target:
        if run in tables:
            verdicts += check_engine(
                make_model(tables[run]), target[run], years
            )
    return verdicts + check_shuffled_copy(copy_a, make_tables)


# -- The second sorting of the model's people -------------------------------

SizesAt = Callable[[str, int], np.ndarray]
WageAt = Callable[[int], float]

PEOPLE_COLUMNS = (
    "person_id",
    "birth_year",
    "sex",
    "aime",
    "insured_at_62",
    "first_disability_year",
)
#: Marks that some data have; people with one are in ``none`` in every year.
#: The second is a pension of one's own from work that Social Security
#: didn't cover, of the kind that the windfall provision counted.
OPTIONAL_MARKS = {
    "totalization": "totalization agreement",
    "uncovered_pension": "pension from uncovered work",
}


def youngest_band_sizes(copy: PrintedCopy) -> SizesAt:
    """The study's sizes that cut the places, by sex and year of turning 62.

    They are those of the first band with people from 62 on, in the printed
    year nearest to the year in which somebody turned 62, filled and divided
    as in the main run.
    """
    table: dict[str, tuple[list[int], list[np.ndarray]]] = {}
    for sex in SEXES:
        prints = _prints(copy, sex)
        sizes = []
        for at, here in enumerate(prints):
            first = here.first_band(copy.first_birth_year)
            share = _sizes(prints, at)[first]
            sizes.append(share / share.sum())
        table[sex] = [here.year for here in prints], sizes

    def sizes_at(sex: str, year: int) -> np.ndarray:
        years, sizes = table[sex]
        return sizes[_nearest(years, year)[0]]

    return sizes_at


@lru_cache(maxsize=1)
def _wages() -> dict[int, float]:
    return {entry.year: entry.amount for entry in tr2026.awi(1970, LAST_YEAR)}


def average_wage(year: int) -> float:
    """The national average wage of one year, from the repository."""
    return _wages()[int(year)]


def _why_nobody(people: pd.DataFrame) -> np.ndarray:
    """Why a person can't be ranked; an empty text for all who can.

    Somebody with several reasons has the one that comes first here.  An
    unknown amount, or not knowing whether somebody was insured or had a
    disability benefit, puts a person in ``none`` as well.  A missing mark
    is no mark.
    """
    birth = people["birth_year"].to_numpy(dtype=float, na_value=np.nan)
    disability = people["first_disability_year"].to_numpy(
        dtype=float, na_value=np.nan
    )
    aime = people["aime"].to_numpy(dtype=float, na_value=np.nan)
    if np.isinf(aime).any() or (aime < 0).any():
        raise ValueError("average earnings must be finite and at least 0")
    insured = people["insured_at_62"].astype("boolean")
    unknown = np.isnan(disability) | np.isnan(aime) | insured.isna().to_numpy()
    why = np.full(len(people), "", dtype=object)

    def mark(rows: np.ndarray, reason: str) -> None:
        why[rows & (why == "")] = reason

    mark((~insured).fillna(False).to_numpy(dtype=bool), "not insured at 62")
    mark(disability <= birth + FIRST_AGE, "disability benefit by then")
    mark(birth < FIRST_BIRTH_YEAR, "born before 1917")
    mark(unknown, "unknown")
    for column, reason in OPTIONAL_MARKS.items():
        if column in people:
            marked = people[column].astype("boolean")
            mark(marked.fillna(False).to_numpy(dtype=bool), reason)
    return why


@dataclass(frozen=True)
class _Ranked:
    """One birth year's list, kept for people who join the model later."""

    earnings: np.ndarray
    person: np.ndarray
    weight: np.ndarray

    @classmethod
    def of(
        cls, earnings: np.ndarray, person: np.ndarray, weight: np.ndarray
    ) -> _Ranked:
        order = np.lexsort((person, earnings))
        if not weight.sum() > 0:
            raise ValueError("people ranked together have no weight at all")
        return cls(earnings[order], person[order], weight[order])

    def places(self) -> np.ndarray:
        """Weight below, plus half of one's own, over the list's total."""
        up_to = np.cumsum(self.weight)
        return (up_to - self.weight / 2) / up_to[-1]

    def place_of_joiner(self, earnings: float, person: int) -> float:
        """Weight below, over the list's total."""
        below = (self.earnings < earnings) | (
            (self.earnings == earnings) & (self.person < person)
        )
        return float(self.weight[below].sum() / self.weight.sum())


def _group_at(place: np.ndarray | float, sizes: np.ndarray) -> np.ndarray:
    """The group for a place; one on a cut belongs to the higher group."""
    cuts = np.cumsum(sizes)[:-1]
    return 1 + (np.asarray(place)[..., None] >= cuts - CUT_ROUNDING).sum(
        axis=-1
    )


def _presence_arrays(
    people: pd.DataFrame, presence: pd.DataFrame
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Year, position in ``people`` and weight for each line of presence."""
    missing = set(PEOPLE_COLUMNS) - set(people)
    if missing:
        raise ValueError(f"people miss the columns {sorted(missing)}")
    if not people["person_id"].is_unique:
        raise ValueError("a person stands in the list twice")
    if people["birth_year"].isna().any():
        raise ValueError("somebody's year of birth is unknown")
    if not people["sex"].isin(SEXES).all():
        raise ValueError(f"sex must be one of {SEXES}")
    if presence.duplicated(["person_id", "year"]).any():
        raise ValueError("a person is present twice in one year")
    who = pd.Index(people["person_id"]).get_indexer(presence["person_id"])
    if (who < 0).any():
        raise ValueError("somebody is present who isn't in the list")
    weight = presence["weight"].to_numpy(dtype=float)
    if not np.isfinite(weight).all() or (weight < 0).any():
        raise ValueError("weights must be finite and at least 0")
    return presence["year"].to_numpy(dtype=int), who, weight


def _join_nearest(
    birth_year: int, births: np.ndarray, own: np.ndarray
) -> np.ndarray:
    """Whole birth years join a short list, the nearest first.

    ``births`` are those of everybody who may be on the list.  Of two
    equally near birth years, the earlier comes first.
    """
    chosen = own.copy()
    years = np.unique(births)
    for i in _nearest(years.tolist(), birth_year):
        if np.count_nonzero(chosen) >= FEWEST_RANKED_TOGETHER:
            break
        chosen |= births == years[i]
    return chosen


def sort_people(
    people: pd.DataFrame,
    presence: pd.DataFrame,
    sizes_at: SizesAt,
    wage_at: WageAt = average_wage,
    ranked_as: Callable[[str], str] = str,
) -> pd.DataFrame:
    """Everybody's group of career earnings, worked out a second time.

    ``people`` has one line for each person: number, year of birth, sex,
    average indexed monthly earnings as if they claimed at 62, whether they
    were fully insured then, and the first year with a disability benefit
    (:data:`NEVER` if there was none).  A missing value means that nobody
    knows, and the person is in ``none``; a missing year of birth stops the
    run, since nobody knows their age.  ``presence`` has one line for
    each person and year of the run in which they're alive at its start,
    with their weight in that year.

    Each person is ranked once, in the first year of the run in which
    they're 62 or older, within their year of birth and sex.  Somebody who
    joins after that gets the place they'd have had in the list.
    ``ranked_as`` names the list for a sex.  It exists so that a test can
    put both sexes on one list.
    """
    years, who, weights = _presence_arrays(people, presence)
    person = people["person_id"].to_numpy(dtype=np.int64)
    sex = people["sex"].to_numpy(dtype=object)
    on_list = np.array([ranked_as(value) for value in sex], dtype=object)
    birth = people["birth_year"].to_numpy(dtype=float, na_value=np.nan)
    aime = people["aime"].to_numpy(dtype=float, na_value=np.nan)
    why = _why_nobody(people)

    count = len(people)
    out = pd.DataFrame(
        {
            "person_id": person,
            "sex": sex,
            "birth_year": birth,
            "aime": aime,
        }
    )
    ranked_in = np.full(count, -1)
    group = np.full(count, NOBODY, dtype=object)
    reason = np.where(why == "", "under 62", why)
    place = np.full(count, np.nan)
    weight_then = np.full(count, np.nan)
    together = np.zeros(count, dtype=int)
    joined = np.zeros(count, dtype=bool)
    study_size: list[np.ndarray | None] = [None] * count
    earnings = np.full(count, np.nan)

    lists: dict[tuple[int, str], _Ranked] = {}
    for year in np.unique(years):
        present = years == year
        here, weight = who[present], weights[present]
        old = year - 1 - birth[here] >= FIRST_AGE
        here, weight = here[old], weight[old]
        new = ranked_in[here] < 0
        ranked_in[here[new]] = year
        weight_then[here[new]] = weight[new]
        can = why[here] == ""
        here, weight, new = here[can], weight[can], new[can]
        reason[here[new]] = ""
        # Earnings are set against the average wage of the year of turning
        # 60, so that birth years can stand on one list.
        for i in here[new]:
            earnings[i] = aime[i] / wage_at(int(birth[i]) + 60)
        births = birth[here].astype(int)
        for birth_year, name in sorted(
            set(zip(births[new], on_list[here[new]], strict=True))
        ):
            same_list = on_list[here] == name
            own = same_list & (births == birth_year)
            fresh = np.flatnonzero(own & new)
            key = (int(birth_year), str(name))
            if key in lists:
                ranked = lists[key]
                for i in here[fresh]:
                    place[i] = ranked.place_of_joiner(earnings[i], person[i])
                    joined[i] = True
            else:
                chosen = np.zeros(len(here), dtype=bool)
                chosen[same_list] = _join_nearest(
                    int(birth_year), births[same_list], own[same_list]
                )
                members = here[chosen]
                ranked = _Ranked.of(
                    earnings[members], person[members], weight[chosen]
                )
                lists[key] = ranked
                found = dict(zip(ranked.person, ranked.places(), strict=True))
                for i in here[fresh]:
                    place[i] = found[person[i]]
            for i in here[fresh]:
                sizes = sizes_at(str(sex[i]), int(birth_year) + FIRST_AGE)
                study_size[i] = sizes
                group[i] = str(int(_group_at(place[i], sizes)))
                together[i] = len(ranked.person)

    out["year_ranked"] = pd.array(
        [None if year < 0 else int(year) for year in ranked_in],
        dtype="Int64",
    )
    out["group"] = group
    out["reason"] = reason
    out["place"] = place
    out["weight_then"] = weight_then
    out["ranked_together"] = together
    out["joined_later"] = joined
    out["study_sizes"] = study_size
    return out


def groups_by_year(
    sorting: pd.DataFrame, presence: pd.DataFrame
) -> pd.DataFrame:
    """Everybody's group in each year; ``none`` before they're ranked."""
    out = presence[["person_id", "year"]].merge(
        sorting[["person_id", "year_ranked", "group"]],
        on="person_id",
        how="left",
        validate="many_to_one",
    )
    ranked = (out["year"] >= out["year_ranked"]).fillna(False)
    out["group"] = out["group"].where(ranked.astype(bool), NOBODY)
    return out[["person_id", "year", "group"]]


def check_sorting(
    given: pd.DataFrame,
    people: pd.DataFrame,
    presence: pd.DataFrame,
    sizes_at: SizesAt,
    wage_at: WageAt = average_wage,
) -> list[Verdict]:
    """Compare the first program's groups with a second sorting.

    ``given`` has a line with ``person_id``, ``year`` and ``group`` for
    each line of ``presence``.
    """
    sorting = sort_people(people, presence, sizes_at, wage_at)
    ours = groups_by_year(sorting, presence)
    both = ours.merge(
        given[["person_id", "year", "group"]],
        on=["person_id", "year"],
        how="outer",
        suffixes=("_second", "_first"),
    ).sort_values(["year", "person_id"], ignore_index=True)

    def verdict(rule: str, wrong: pd.DataFrame, columns: list[str]) -> Verdict:
        cell = wrong.iloc[0][columns].to_dict() if len(wrong) else {}
        return Verdict(rule, wrong.empty, cell=cell, failures=len(wrong))

    # A person or year that one side lacks differs too.
    differs = both["group_first"].fillna("") != both["group_second"].fillna("")
    verdicts = [
        verdict(
            "two programs sort everybody alike",
            both[differs],
            ["person_id", "year", "group_first", "group_second"],
        )
    ]

    facts = given[["person_id", "year", "group"]].merge(
        people[["person_id", "birth_year", "sex", "aime"]], on="person_id"
    )
    facts = facts.sort_values(["person_id", "year"], ignore_index=True)
    old = facts[facts["year"] - 1 - facts["birth_year"] >= FIRST_AGE]
    before = old.groupby("person_id")["group"].shift()
    changed = old[before.notna() & (before != old["group"])]
    verdicts.append(
        verdict(
            "nobody changes group",
            changed,
            ["person_id", "year", "group"],
        )
    )

    in_groups = old[old["group"] != NOBODY].drop_duplicates("person_id")
    in_groups = in_groups.assign(
        number=pd.to_numeric(in_groups["group"], errors="coerce")
    )
    turned = []
    for (sex, birth_year), one in in_groups.groupby(["sex", "birth_year"]):
        top = -np.inf
        for number, group in one.groupby("number", dropna=False):
            low = group["aime"].min()
            # An unknown amount can't stand in order either.
            if low < top or group["aime"].isna().any():
                turned.append(
                    {"sex": sex, "birth_year": birth_year, "group": number}
                )
            top = max(top, group["aime"].max())
    verdicts.append(
        verdict(
            "higher groups have the higher earnings",
            pd.DataFrame(turned, columns=["sex", "birth_year", "group"]),
            ["sex", "birth_year", "group"],
        )
    )
    return verdicts


def _may_count(psid: bool, authorized: bool) -> None:
    if psid and not authorized:
        raise PermissionError(
            "people in the PSID are counted only inside an authorized run"
        )


def _hide_small(
    table: pd.DataFrame, rows: list[str], hidden: list[str]
) -> pd.DataFrame:
    """Blank small PSID cells, and one more if the rest would show them.

    A row of fewer than 100 people is hidden as a whole, and so is a cell
    with 1 to 9 people.  If just one cell of a row is hidden, the next
    smallest goes too.
    """
    out = table.copy()
    out[hidden] = out[hidden].astype("Float64")
    for _, row in table.groupby(rows):
        people = row["people"]
        small = people.between(1, PSID_CELL - 1)
        if people.sum() < PSID_ROW:
            small[:] = True
        elif small.sum() == 1 and len(row) > 1:
            rest = people[~small & (people > 0)]
            small[rest.idxmin()] = True
        out.loc[small[small].index, hidden] = pd.NA
    return out


def group_shares(
    sorting: pd.DataFrame,
    through: int = LAST_YEAR,
    *,
    psid: bool,
    authorized: bool = False,
) -> pd.DataFrame:
    """Each group's share of everybody ranked so far, living or dead.

    The weights are those that people had when they were ranked.  The
    study's size stands beside the share, averaged over the same people,
    since birth years are cut by different sizes.  There is no limit.
    """
    _may_count(psid, authorized)
    ranked = sorting[
        (sorting["group"] != NOBODY)
        & (sorting["year_ranked"] <= through).fillna(False)
    ]
    rows = []
    for sex, one in ranked.groupby("sex"):
        weight = one["weight_then"].to_numpy()
        sizes = np.average(
            np.stack(one["study_sizes"].tolist()), axis=0, weights=weight
        )
        for number, size in enumerate(sizes, start=1):
            mine = (one["group"] == str(number)).to_numpy()
            rows.append(
                {
                    "sex": sex,
                    "group": str(number),
                    "people": int(mine.sum()),
                    "share": float(weight[mine].sum() / weight.sum()),
                    "study_size": float(size),
                }
            )
    table = pd.DataFrame(
        rows, columns=["sex", "group", "people", "share", "study_size"]
    )
    return _hide_small(table, ["sex"], ["people", "share"]) if psid else table


def people_in_none(
    sorting: pd.DataFrame,
    presence: pd.DataFrame,
    year: int,
    *,
    psid: bool,
    authorized: bool = False,
) -> pd.DataFrame:
    """How many people of 62 and over are in ``none`` in a year, and why.

    The line ``in a group`` counts all others.
    """
    _may_count(psid, authorized)
    here = presence[presence["year"] == year].merge(sorting, on="person_id")
    here = here[(here["year_ranked"] <= year).fillna(False)]
    why = here["reason"].where(here["reason"] != "", "in a group")
    table = (
        here.assign(reason=why, year=year)
        .groupby(["year", "reason"])["weight"]
        .agg(["size", "sum"])
        .reset_index()
        .rename(columns={"size": "people", "sum": "weight"})
    )
    table["share"] = table["weight"] / table["weight"].sum()
    if psid:
        return _hide_small(table, ["year"], ["people", "weight", "share"])
    return table


# -- Numbers that stand beside the pass, without a limit --------------------


def compare_sources(first: RunTarget, second: RunTarget) -> pd.DataFrame:
    """Two studies' years of life at 65, side by side for every year.

    ``mark`` says where they differ by more than 0.1 for a group and year
    that both print.  It stops nothing.  If the studies cut people into
    different numbers of groups, they print no group in common, and each
    study's groups stand on lines of their own.
    """
    alike = first.groups == second.groups
    long = []
    for name, target in (("first", first), ("second", second)):
        years = target_life_years(target)
        for (y, s, g), value in np.ndenumerate(years):
            of = "" if alike else f" of {target.groups}"
            long.append((YEARS[y], SEXES[s], f"{g + 1}{of}", name, value))
    table = (
        pd.DataFrame(long, columns=["year", "sex", "group", "study", "value"])
        .pivot(index=["year", "sex", "group"], columns="study", values="value")
        .reset_index()
        .rename_axis(columns=None)
    )
    shared = {
        (year, sex)
        for sex in SEXES
        for year in set(first.printed[sex]) & set(second.printed[sex])
    }
    table["both_print"] = alike & np.array(
        [
            place in shared
            for place in zip(table["year"], table["sex"], strict=True)
        ]
    )
    apart = (table["second"] - table["first"]).abs() > LIFE_YEARS_LIMIT
    table["mark"] = np.where(table["both_print"] & apart, INCONSISTENT, "")
    return table


def _rounded(text: str, per_people: int = 1) -> tuple[Fraction, Fraction]:
    """The smallest and largest number, for one person, printed like this."""
    value = Fraction(text)
    decimals = len(text.partition(".")[2])
    half = Fraction(1, 2 * 10**decimals)
    low, high = max(value - half, Fraction(0)), value + half
    return low / per_people, high / per_people


def _quotient(
    one: tuple[Fraction, Fraction], other: tuple[Fraction, Fraction]
) -> tuple[Fraction, Fraction]:
    return one[0] / other[1], one[1] / other[0]


def _overlap(
    one: tuple[Fraction, Fraction], other: tuple[Fraction, Fraction]
) -> bool:
    return one[0] <= other[1] and other[0] <= one[1]


def check_rates(copy: PrintedCopy) -> pd.DataFrame:
    """Pairs of neighboring groups whose rates and ratios disagree.

    The quotient of the two rates, read as yearly rates or as chances,
    whichever fits, must equal that of the two ratios within the rounding of
    all four.  A printed rate is turned into a chance for the second
    reading, a printed chance into a rate for the first.  If neither fits,
    somebody looks at the page again; the printed ratio stays.
    """
    by_key = {line.key: line for line in copy.lines}
    rows = []
    for (year, sex, age, group), line in sorted(by_key.items()):
        other = by_key.get((year, sex, age, group + 1))
        if other is None:
            continue
        numbers = (line.rate, other.rate, line.ratio, other.ratio)
        if not all(_number(text) > 0 for text in numbers):
            continue
        printed = [_rounded(text, copy.per_people) for text in numbers[:2]]
        turn = chance_from_rate if copy.rate_is == RATE else rate_from_chance
        turned = [tuple(turn(end) for end in ends) for ends in printed]
        rates, chances = (
            (printed, turned) if copy.rate_is == RATE else (turned, printed)
        )
        ratios = _quotient(*(_rounded(text) for text in numbers[2:]))
        rows.append(
            {
                "year": year,
                "sex": sex,
                "age_lower": age,
                "group": str(group),
                "neighbor": str(group + 1),
                "page": line.page,
                "as_rates": _overlap(_quotient(*rates), ratios),
                "as_chances": _overlap(_quotient(*chances), ratios),
            }
        )
    table = pd.DataFrame(
        rows,
        columns=[
            "year",
            "sex",
            "age_lower",
            "group",
            "neighbor",
            "page",
            "as_rates",
            "as_chances",
        ],
    )
    table["agrees"] = table["as_rates"] | table["as_chances"]
    return table


@dataclass(frozen=True)
class Factors:
    """What two parts of a run did to everybody who isn't disabled.

    Both arrays go by year, sex and age.  ``disability`` is missing if the
    run had no disability part.  Where disabled workers' expected deaths
    alone exceed the Trustees', that part gives everybody else a chance of
    0.  The last number counts these cells (sex, age, year) from 65 on.
    """

    years: tuple[int, ...]
    engine: np.ndarray
    disability: np.ndarray | None
    cells_without_other_deaths: int | None = None

    @property
    def both(self) -> np.ndarray:
        if self.disability is None:
            return self.engine
        return self.engine * self.disability


def _down_the_ages(values: np.ndarray, people: np.ndarray) -> np.ndarray:
    """An age without people takes the number of the next younger one.

    If nobody is younger, it takes that of the next older one.
    """
    ages = np.arange(MAX_AGE + 1)
    younger = np.maximum.accumulate(np.where(people, ages, -1), axis=-1)
    from_the_top = np.where(people, ages, MAX_AGE)[..., ::-1]
    older = np.minimum.accumulate(from_the_top, axis=-1)[..., ::-1]
    source = np.where(younger >= 0, younger, older)
    return np.take_along_axis(np.where(people, values, 1.0), source, axis=-1)


def read_factors(
    engine_log: Mapping[int, pd.DataFrame],
    disability_log: Mapping[int, pd.DataFrame] | None = None,
) -> Factors:
    """The factors that the engine and the disability part have logged.

    ``engine_log`` is the ``cell_log`` of ``DifferentialMortality`` and
    ``disability_log`` that of ``apply_di_aware_mortality``.
    """
    years = tuple(sorted(int(year) for year in engine_log))
    shape = (len(years), len(SEXES), MAX_AGE + 1)
    people = np.zeros(shape, dtype=bool)
    engine = np.ones(shape)
    disability = np.ones(shape)
    without_deaths = 0
    for y, year in enumerate(years):
        log = engine_log[year]
        s = [SEXES.index(sex) for sex in log["sex"]]
        age = log["age"].to_numpy(dtype=int)
        engine[y, s, age] = log["factor"].to_numpy(dtype=float)
        people[y, s, age] = True
        if disability_log is not None:
            for cell in disability_log[year].to_dict("records"):
                ages = slice(cell["band_lower"], cell["band_upper"] + 1)
                disability[y, SEXES.index(cell["sex"]), ages] = cell[
                    "non_di_factor"
                ]
                if cell["infeasible"]:
                    first = max(cell["band_lower"], LIFE_AGE)
                    without_deaths += max(0, ages.stop - first)
    return Factors(
        years=years,
        engine=_down_the_ages(engine, people),
        disability=(
            None
            if disability_log is None
            else _down_the_ages(disability, people)
        ),
        cells_without_other_deaths=(
            None if disability_log is None else without_deaths
        ),
    )


def printed_life_years(
    target: RunTarget, factors: Factors, model: Any = None
) -> pd.DataFrame:
    """The years of life that the model prints, beside the target's.

    They come from the chance that the run's people really have: the
    Trustees', times the group's ratio, times both factors, at most 1.
    ``model`` is the run's engine.  With it, the target is the one that
    :func:`check_engine` uses, also where a target chance reaches 1.
    """
    at = _positions(factors.years)
    chances = np.minimum(
        1,
        (trustees_chances()[at] * factors.both)[..., None] * target.ratio[at],
    )
    ours = years_of_life(np.moveaxis(chances, 2, -1))
    wanted = target_life_years(
        target,
        factors.years,
        (
            None
            if model is None
            else engine_chances(model, target, factors.years)
        ),
    )
    return pd.DataFrame(
        [
            {
                "run": target.name,
                "year": year,
                "sex": sex,
                "group": str(g + 1),
                "years_of_life": ours[y, s, g],
                "target": wanted[y, s, g],
                "cells_without_other_deaths": (
                    factors.cells_without_other_deaths
                ),
            }
            for y, year in enumerate(factors.years)
            for s, sex in enumerate(SEXES)
            for g in range(target.groups)
        ]
    )


def level(copy: PrintedCopy, factors: Factors) -> pd.DataFrame:
    """The study's average chance over that of people in ``none``.

    For each sex, band and printed year from 2010 on.  The study's rates
    are turned into chances and averaged by the groups' sizes.  The chance
    in ``none`` is the mean over the band's ages, weighted by the survivors
    in the Trustees' own table, and for several years together the mean
    over the years.  A band here has its printed ages from 62 on, and an
    open one ends with the study's oldest, also in the last printed year,
    since the study counted nobody else.  Blank rates are filled as for the
    target.  A band has no line if that can't be done, if its sizes add up
    to 0, or if a group has no rate at all that year.  Nothing stops here.
    """
    trustees = trustees_chances()
    rates = replace(
        copy, lines=tuple(replace(line, ratio="") for line in copy.lines)
    )
    note = (
        ""
        if factors.disability is not None
        else ("without the disability part")
    )
    rows = []
    for s, sex in enumerate(SEXES):
        prints = _prints(rates, sex)
        for at, here in enumerate(prints):
            years = range(here.year, here.year_last + 1)
            if here.year < FIRST_YEAR or not set(years) <= set(factors.years):
                continue
            shares = _filled_shares(prints, at)
            values = _filled_values(here, shares)
            ends = here.ends(copy.first_birth_year)
            for band, (lower, upper) in enumerate(
                zip(here.lowers, ends, strict=True)
            ):
                ages = np.arange(
                    max(lower, FIRST_AGE), min(upper, MAX_AGE) + 1
                )
                average = shares[band] @ values[band]
                if not len(ages) or not average > 0:
                    continue
                means = []
                for year in years:
                    chance = trustees[YEARS.index(year), s]
                    alive = np.cumprod(np.append(1.0, 1 - chance))[ages]
                    factor = factors.both[factors.years.index(year), s]
                    nobody = np.minimum(1, chance * factor)[ages]
                    means.append(np.average(nobody, weights=alive))
                study = average / shares[band].sum()
                rows.append(
                    {
                        "sex": sex,
                        "year": here.year,
                        "age_lower": lower,
                        "study": study,
                        "none": float(np.mean(means)),
                        "level": study / float(np.mean(means)),
                        "note": note,
                    }
                )
    return pd.DataFrame(
        rows,
        columns=[
            "sex",
            "year",
            "age_lower",
            "study",
            "none",
            "level",
            "note",
        ],
    )


@dataclass(frozen=True)
class Beside:
    """Numbers that stand beside the pass; a missing one couldn't be made."""

    #: Two sources' years of life at 65, with the mark where they differ.
    sources: pd.DataFrame | None
    #: The third source's odds, as printed.
    odds: pd.DataFrame | None
    #: The first source's rates against its ratios, and over ``none``.
    rates: pd.DataFrame | None
    level: pd.DataFrame | None
    #: What every result says.
    notes: tuple[str, ...]

    @property
    def mark(self) -> str:
        """What results carry if the two sources are too far apart."""
        if self.sources is None or not self.sources["mark"].any():
            return ""
        return INCONSISTENT


def beside_the_pass(
    first: str,
    factors: Factors,
    second: str | None = None,
    odds: pd.DataFrame | None = None,
    stands_in: bool = False,
) -> Beside:
    """The numbers beside the pass, from the printed copies.  No limit.

    If the first source prints neither ratios nor rates, the second takes
    its place: ``first`` is then the second source's copy and ``stands_in``
    is set.  Nothing but the odds stands beside it then, since a source
    can't stand beside itself.  What needs rates is left out if the source
    prints none.
    """
    if stands_in and second is not None:
        raise ValueError("a source can't stand beside itself")
    copy = read_copy(first)
    sources = None
    if second is not None:
        sources = compare_sources(
            build_target(copy)["main"], build_target(read_copy(second))["main"]
        )
    has_rates = any(copy.chance(line) > 0 for line in copy.lines)
    notes = []
    if stands_in:
        notes.append("source 2 stands in for source 1")
    if not has_rates:
        notes.append("no rates printed")
    if factors.cells_without_other_deaths is not None:
        notes.append(
            f"in {factors.cells_without_other_deaths} cells (sex, age, year) "
            "from 65 on, only disabled workers die"
        )
    return Beside(
        sources=sources,
        odds=odds,
        rates=check_rates(copy) if has_rates else None,
        level=level(copy, factors) if has_rates else None,
        notes=tuple(notes),
    )
