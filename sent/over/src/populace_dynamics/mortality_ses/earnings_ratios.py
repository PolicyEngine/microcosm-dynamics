"""Turn a printed table of death ratios by earnings into the engine's table.

A study prints, by sex, age band and year, how often people at each level of
career earnings die, next to each other. This module takes a hand-made copy
of such a table and returns the coefficients that
:class:`~populace_dynamics.mortality_ses.DifferentialMortality` reads. It
estimates nothing and holds no number from any study.

For each sex, band and printed year the engine's number of a group is
``ln(P / sum(s * P))``: ``P`` is the group's printed ratio, ``s`` its size as
a share of everybody ranked, and the sum runs over the groups. The groups'
chances, weighted by size, then average exactly the chance of the category
``none``, whatever the study's ratios are measured against.

Four runs come out of one copy (:data:`RUNS`):

* ``main``: the ratios as printed, held at their last level;
* ``growing`` and ``shrinking``: the ratios raised to a power that moves
  evenly from 1 in the last year that the study covers to 1.5 or 0.5 in 2100;
* ``before_pandemic``: only prints that end before 2020 count.

A printed copy is a CSV file. Four lines come first, in this order:

* ``T,`` with the last year that the study covers;
* ``B,`` with the first year of birth that it counts;
* ``U,`` with the number of people that a printed rate or chance stands for,
  written ``1``, ``100``, ``1000`` or ``100000``;
* ``K,`` with what the column ``rate`` holds: ``rate``, deaths in a year for
  each person alive on average, or ``chance``, for each person alive at the
  start of the year (``chance`` if the study prints both).

``U,`` and ``K,`` stay empty if no number stands under ``rate``, and only
then. The next line names the columns in :data:`COPY_COLUMNS`. A single year
stands in both year columns, a band open at the top has no ``age_upper``, no
age is above 120, and groups count up from ``1``, the lowest earners. Numbers
stay text as printed, but without commas, marks or spaces: only the digits 0
to 9 and at most one point. An empty cell, a missing row, and a cell with
nothing but dashes and stars are blanks: the study prints no number there. A
copy that breaks any of this is refused.

Age is year minus 1 minus year of birth, as in the engine.

No copy of a real study is released yet: :data:`RELEASED_COPIES` is empty,
and a copy that isn't called invented is refused unless its SHA-256 stands
there.
"""

from __future__ import annotations

import csv
import hashlib
import io
import math
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import MappingProxyType

import numpy as np
import pandas as pd

from .specification import MAX_AGE, SEXES

__all__ = [
    "COPY_COLUMNS",
    "FIRST_AGE",
    "FIRST_YEAR",
    "LAST_YEAR",
    "NONE",
    "NOT_MODELED",
    "RELEASED_COPIES",
    "RUNS",
    "TABLE_COLUMNS",
    "CopyRefusedError",
    "EngineTables",
    "PrintedCopy",
    "PrintedRow",
    "engine_tables",
    "parse_printed_copy",
    "read_printed_copy",
    "sorting_sizes",
]

#: SHA-256 of every copy of a real study that may be read. Nobody has
#: released one, so only invented copies pass.
RELEASED_COPIES: frozenset[str] = frozenset()

RUNS = ("main", "growing", "shrinking", "before_pandemic")
#: The years that a table serves, and the age from which groups differ.
FIRST_YEAR = 2010
LAST_YEAR = 2100
FIRST_AGE = 62
#: The category of everybody without an earnings group, always at number 0.
NONE = "none"
#: The one category of education and of race, always at number 0.
NOT_MODELED = "not_modeled"
#: How far the power has moved from 1 by 2100 in the two runs beside the
#: main one. A round number, neither an estimate nor a range for the truth.
_POWER_CHANGE = 0.5
_PANDEMIC_YEAR = 2020
#: What a printed rate or chance can stand for, and which of the two it is.
_PEOPLE_PER_RATE = ("1", "100", "1000", "100000")
_RATE_KINDS = ("rate", "chance")
#: No chance is above 1, so one that is shows a wrong line U or K.
#: Nothing switches this stop off but a test that needs a wrong table.
_HIGHEST_CHANCE = 1.0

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
TABLE_COLUMNS = (
    "year",
    "dimension",
    "category",
    "sex",
    "age_lower",
    "age_upper",
    "log_relative_risk",
)
_SIZE_COLUMNS = ("year", "sex", "age_lower", "age_upper", "group", "size")

# Only the digits 0 to 9 and at most one point: no other script's digits.
_NUMBER = re.compile(r"[0-9]+(\.[0-9]*)?|\.[0-9]+")
_WHOLE = re.compile(r"[0-9]+")
# Nothing but dashes of any length and stars where a number would stand.
_BLANK = re.compile("[-\u2010-\u2015\u2212*]+")
_INVENTED = re.compile(r"(?<![a-z])invented(?![a-z])")
# The names under which the three real sources go: two actuarial studies of
# the Social Security Administration and a paper of the Congressional Budget
# Office.
_REAL_SOURCE = re.compile(
    r"stud(y|ies)[\W_]*(no|number)?[\W_]*12[49]|actuarial"
    r"|social[\W_]*security|congressional[\W_]*budget"
    r"|(?<![a-z0-9])(ssa|oact|cbo|s[123]|source[\W_]*[123])(?![a-z0-9])"
)


class CopyRefusedError(ValueError):
    """The copy names a real study, and nobody has released its SHA-256."""


@dataclass(frozen=True)
class PrintedRow:
    """One line of a copy: one group in one band, sex and printed year.

    ``age_upper`` is ``None`` for a band open at the top. ``share``,
    ``ratio`` and ``rate`` stay the text that the study prints, and are empty
    where it prints no number.
    """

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


@dataclass(frozen=True)
class PrintedCopy:
    """A checked copy of one printed table.

    ``last_year`` is the last year that the study covers and
    ``first_birth_year`` the first year of birth that it counts. The column
    ``rate`` holds a ``rate_kind``, ``rate`` or ``chance``, for each
    ``people_per_rate`` people; both are ``None`` if the study prints
    neither.
    """

    source: str
    sha256: str
    last_year: int
    first_birth_year: int
    people_per_rate: int | None
    rate_kind: str | None
    rows: tuple[PrintedRow, ...]

    @property
    def groups(self) -> tuple[str, ...]:
        """The groups' names, from the lowest earners up."""
        count = max(row.group for row in self.rows)
        return tuple(str(group) for group in range(1, count + 1))

    @property
    def prints_ratios(self) -> bool:
        """Whether a number, be it a 0, stands under ``ratio`` anywhere.

        If none does, the rates or chances take the ratios' place.
        """
        return any(row.ratio for row in self.rows)


@dataclass(frozen=True)
class EngineTables:
    """The engine's coefficients for each run, and what they rest on.

    ``coefficients[run]`` has :data:`TABLE_COLUMNS`. ``sizes[run]`` holds the
    share of each group from which the numbers of that run were made, for the
    same years, sexes and ages from 62 on. ``left_out`` names each run that
    can't be made and says why; every result has to repeat it.
    """

    coefficients: Mapping[str, pd.DataFrame]
    sizes: Mapping[str, pd.DataFrame]
    left_out: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class _Print:
    """One sex in one printed year: bands down the rows, groups across.

    ``values`` are ratios, or chances where the study prints no ratios.
    ``nan`` marks a blank. Only bands in which some group has a value stand
    here. ``upper`` is the last age of each band, for an open one the age of
    the oldest people whom the study counts.
    """

    year: int
    year_last: int
    lower: tuple[int, ...]
    upper: tuple[int, ...]
    values: np.ndarray
    sizes: np.ndarray

    @property
    def first(self) -> int:
        """The youngest band that reaches the age at which groups begin.

        If none does, it's the last one.
        """
        top = len(self.upper) - 1
        return next(
            (i for i, age in enumerate(self.upper) if age >= FIRST_AGE), top
        )


@dataclass(frozen=True)
class _Span:
    """Ages that share one number and one size for each group."""

    lower: int
    upper: int
    numbers: tuple[float, ...]
    sizes: tuple[float, ...]


# -- Reading a copy --------------------------------------------------------


def read_printed_copy(path: str | Path, *, source: str) -> PrintedCopy:
    """Read and check a copy; ``source`` says which study it copies.

    An invented copy says so in ``source``. Any other is refused unless its
    SHA-256 stands in :data:`RELEASED_COPIES`.
    """
    path = Path(path)
    return parse_printed_copy(
        path.read_bytes(), source=source, file_name=path.name
    )


def parse_printed_copy(
    data: bytes | str, *, source: str, file_name: str = ""
) -> PrintedCopy:
    """Check a copy already in memory (see :func:`read_printed_copy`)."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    sha256 = hashlib.sha256(data).hexdigest()
    # The names come first, so that nothing of a real copy is used before.
    _refuse_unreleased(f"{source}\n{file_name}", sha256)
    text = data.decode("utf-8-sig")
    lines = [
        line for line in csv.reader(io.StringIO(text, newline="")) if line
    ]
    if len(lines) < 6:
        raise ValueError("a copy needs T, B, U, K, the column names and rows")
    last_year = int(_heading(lines[0], "T"))
    first_birth_year = int(_heading(lines[1], "B"))
    people = _heading(lines[2], "U", _PEOPLE_PER_RATE)
    kind = _heading(lines[3], "K", _RATE_KINDS)
    if tuple(lines[4]) != COPY_COLUMNS:
        raise ValueError(f"the fifth line must be {','.join(COPY_COLUMNS)}")
    rows = sorted(
        (_row(cells, number) for number, cells in enumerate(lines[5:], 6)),
        key=lambda row: (row.year, row.sex, row.age_lower, row.group),
    )
    if bool(people) != bool(kind):
        raise ValueError("the lines U and K go together: fill both or none")
    if bool(kind) != any(row.rate for row in rows):
        raise ValueError(
            "no rate stands in the copy, so U and K must be empty"
            if kind
            else "a printed rate or chance needs the lines U and K"
        )
    pages = "\n".join(sorted({row.page for row in rows}))
    _refuse_unreleased(f"{source}\n{pages}", sha256)
    if not last_year < LAST_YEAR:
        raise ValueError(f"T must lie before {LAST_YEAR}")
    if any(row.year_last > last_year for row in rows):
        raise ValueError("a printed year lies after T")
    groups = {row.group for row in rows}
    if groups != set(range(1, len(groups) + 1)):
        raise ValueError("groups must count up from 1 without a gap")
    copy = PrintedCopy(
        source=source,
        sha256=sha256,
        last_year=last_year,
        first_birth_year=first_birth_year,
        people_per_rate=int(people) if people else None,
        rate_kind=kind or None,
        rows=tuple(rows),
    )
    _printed(copy)
    return copy


def _refuse_unreleased(names: str, sha256: str) -> None:
    names = names.lower()
    if sha256 in RELEASED_COPIES:
        return
    if _REAL_SOURCE.search(names) or not _INVENTED.search(names):
        raise CopyRefusedError(
            "only invented copies may be read: this one names a real source "
            "or doesn't say that it's invented, and its SHA-256 "
            f"{sha256} isn't released"
        )


def _heading(
    cells: Sequence[str], name: str, choices: Sequence[str] = ()
) -> str:
    """What stands behind a line's name: a year, or nothing or a choice."""
    if len(cells) >= 2 and cells[0] == name and not any(cells[2:]):
        if choices and cells[1] in ("", *choices):
            return cells[1]
        if not choices and _WHOLE.fullmatch(cells[1]):
            return cells[1]
    wanted = f"nothing or {', '.join(choices)}" if choices else "a year"
    raise ValueError(f"expected a line '{name},' with {wanted}")


def _row(cells: Sequence[str], number: int) -> PrintedRow:
    if len(cells) != len(COPY_COLUMNS):
        raise ValueError(f"line {number} needs {len(COPY_COLUMNS)} cells")
    cell = dict(zip(COPY_COLUMNS, cells, strict=True))
    for name in ("year", "year_last", "age_lower", "group"):
        if not _WHOLE.fullmatch(cell[name]):
            raise ValueError(f"line {number}: {name} must be a whole number")
    if cell["age_upper"] and not _WHOLE.fullmatch(cell["age_upper"]):
        raise ValueError(f"line {number}: age_upper must be whole or empty")
    for name in ("share", "ratio", "rate"):
        if _BLANK.fullmatch(cell[name]):
            cell[name] = ""
        if cell[name] and not _NUMBER.fullmatch(cell[name]):
            raise ValueError(
                f"line {number}: {name} must be a plain number or empty"
            )
    if cell["sex"] not in SEXES:
        raise ValueError(f"line {number}: sex must be one of {SEXES}")
    row = PrintedRow(
        year=int(cell["year"]),
        year_last=int(cell["year_last"]),
        sex=cell["sex"],
        age_lower=int(cell["age_lower"]),
        age_upper=int(cell["age_upper"]) if cell["age_upper"] else None,
        group=int(cell["group"]),
        share=cell["share"],
        ratio=cell["ratio"],
        rate=cell["rate"],
        page=cell["page"],
    )
    if row.year_last < row.year:
        raise ValueError(f"line {number}: year_last comes before year")
    top = MAX_AGE if row.age_upper is None else row.age_upper
    if not row.age_lower <= top <= MAX_AGE:
        raise ValueError(f"line {number}: the band must lie in 0-{MAX_AGE}")
    return row


# -- What the study prints for each sex and year ---------------------------


def _printed(copy: PrintedCopy) -> dict[str, list[_Print]]:
    """The copy as arrays, with chances in place of rates.

    The death rates take the ratios' place only if no number stands under
    ``ratio`` in the whole copy. A chance above 1 stops the run in any case,
    since somebody has to look at the lines U and K then. A zero has no
    logarithm, so it's filled like a blank.
    """
    for row in copy.rows:
        _chance(copy, row)
    out: dict[str, list[_Print]] = {sex: [] for sex in SEXES}
    by_print: dict[tuple[str, int], list[PrintedRow]] = {}
    for row in copy.rows:
        by_print.setdefault((row.sex, row.year), []).append(row)
    for (sex, year), rows in sorted(by_print.items()):
        out[sex].append(_one_print(copy, sex, year, rows))
    return out


def _chance(copy: PrintedCopy, row: PrintedRow) -> float:
    """The chance of dying in a year behind a printed rate, 0 for a blank.

    What's printed is first divided by the number of people it stands for. A
    yearly rate ``r`` is the chance ``r / (1 + r / 2)``: with deaths spread
    evenly over the year, the people alive on average are 1 minus half the
    chance. A printed chance stays as it is.
    """
    if not row.rate:
        return 0.0
    chance = float(row.rate) / copy.people_per_rate
    if copy.rate_kind == "rate":
        chance /= 1 + chance / 2
    if chance > _HIGHEST_CHANCE:
        raise ValueError(
            f"{row.sex}, {row.year}, age {row.age_lower}, group {row.group}: "
            f"{row.rate} is a chance above 1; check the lines U and K "
            "against the page"
        )
    return chance


def _one_print(
    copy: PrintedCopy,
    sex: str,
    year: int,
    rows: Sequence[PrintedRow],
) -> _Print:
    where = f"{sex}, {year}"
    if len({row.year_last for row in rows}) != 1:
        raise ValueError(f"{where}: two prints begin in the same year")
    year_last = rows[0].year_last
    bands = sorted({(row.age_lower, row.age_upper) for row in rows}, key=_low)
    lower = [band[0] for band in bands]
    if len(set(lower)) != len(lower):
        raise ValueError(f"{where}: two bands begin at the same age")
    if any(upper is None for _, upper in bands[:-1]):
        raise ValueError(f"{where}: only the oldest band can be open")
    # An open band ends at the age of the oldest people whom the study counts
    # that year, but not before its first age.
    oldest = min(MAX_AGE, year_last - 1 - copy.first_birth_year)
    upper = [
        max(first, oldest) if last is None else last for first, last in bands
    ]
    if any(
        above <= below
        for below, above in zip(upper[:-1], lower[1:], strict=True)
    ):
        raise ValueError(f"{where}: the bands overlap")
    ratios = copy.prints_ratios
    values = np.full((len(bands), len(copy.groups)), np.nan)
    sizes = np.full_like(values, np.nan)
    seen = set()
    for row in rows:
        cell = (lower.index(row.age_lower), row.group - 1)
        if cell in seen:
            raise ValueError(f"{where}: a group stands twice in one band")
        seen.add(cell)
        if row.share:
            sizes[cell] = float(row.share)
        value = float(row.ratio or 0) if ratios else _chance(copy, row)
        if value:
            values[cell] = value
    # A band without any value counts as not printed, sizes included.
    kept = np.flatnonzero(~np.isnan(values).all(axis=1))
    return _Print(
        year,
        year_last,
        tuple(lower[band] for band in kept),
        tuple(upper[band] for band in kept),
        values[kept],
        sizes[kept],
    )


def _low(band: tuple[int, int | None]) -> tuple[int, int]:
    return band[0], MAX_AGE + 1 if band[1] is None else band[1]


# -- Completing sizes and values -------------------------------------------


def _completed(
    copy: PrintedCopy, *, ends_before: int | None = None
) -> dict[str, list[_Print]]:
    """Each sex's printed years with every size and every value in place.

    With ``ends_before``, later prints don't count for anything, so they
    don't lend a size either. A year in which a group has no value in any
    band for one sex counts as not printed for that sex, sizes included.
    """
    out = {}
    for sex, prints in _printed(copy).items():
        counted = [
            item
            for item in prints
            if (ends_before is None or item.year_last < ends_before)
            and not np.isnan(item.values).all(axis=0).any()
        ]
        sizes = _complete_sizes(counted)
        out[sex] = [
            _Print(
                item.year,
                item.year_last,
                item.lower,
                item.upper,
                _fill_values(sex, item, size, ratios=copy.prints_ratios),
                size,
            )
            for item, size in zip(counted, sizes, strict=True)
        ]
    return out


def _outward(start: int, count: int) -> list[int]:
    """Band ``start``, the younger ones, nearest first, then the older.

    With -1 for ``start`` there's no younger one.
    """
    return [*range(start, -1, -1), *range(start + 1, count)]


def _complete_sizes(prints: Sequence[_Print]) -> list[np.ndarray]:
    """Sizes for every band and group of one sex, adding to 1 in each band.

    A missing size comes from the next younger band of that year that has
    one, or else the next older, or else from the nearest printed year that
    has one, the earlier of two equally near. There, the band that begins at
    the same age comes first, then the younger ones, then the older. If a
    group has no size in any year, all sizes of that sex are equal. Sizes
    come over as printed; only then is each band divided by its sum.
    """
    if not prints:
        return []
    missing = np.isnan(np.concatenate([item.sizes for item in prints]))
    if missing.all(axis=0).any():
        return [
            np.full_like(item.sizes, 1 / item.sizes.shape[1])
            for item in prints
        ]
    out = []
    for item in prints:
        years = sorted(
            prints,
            key=lambda other, year=item.year: (
                abs(other.year - year),
                other.year,
            ),
        )
        sizes = item.sizes.copy()
        for band, group in np.argwhere(np.isnan(item.sizes)):
            sizes[band, group] = next(
                _printed_sizes(years, item.lower[band], group)
            )
        total = np.array([math.fsum(row) for row in sizes])
        if (total <= 0).any():
            raise ValueError("the sizes of a band add to zero")
        out.append(sizes / total[:, None])
    return out


def _printed_sizes(
    years: Sequence[_Print], age: int, group: int
) -> Iterator[float]:
    """A group's printed sizes, the nearest to a band that begins at ``age``.

    ``years`` start with the band's own.
    """
    for item in years:
        begin_by_then = sum(lower <= age for lower in item.lower)
        for band in _outward(begin_by_then - 1, len(item.lower)):
            if not np.isnan(item.sizes[band, group]):
                yield float(item.sizes[band, group])


def _fill_values(
    sex: str, item: _Print, sizes: np.ndarray, *, ratios: bool
) -> np.ndarray:
    """Values for every band and group of one sex and year.

    A missing value takes the group's printed value from the next younger
    band that has one, or else the next older, times a quotient: the average
    of the groups that both bands print, in this band over that one, both
    with this band's sizes. The group then stays as far from the average as
    in that band. Only groups with a size above 0 in this band count for the
    quotient. If there's none, nothing shows how far the values rise from one
    band to the other. Ratios of two bands stand at about the same height, so
    the quotient is 1. Rates and chances rise with age, so the run stops.
    """
    printed = item.values
    known = ~np.isnan(printed)
    out = printed.copy()
    for band, group in np.argwhere(~known):
        other = next(
            b for b in _outward(band, len(printed)) if known[b, group]
        )
        shared = known[band] & known[other] & (sizes[band] > 0)
        quotient = 1.0
        if shared.any():
            here = math.fsum(sizes[band, shared] * printed[band, shared])
            there = math.fsum(sizes[band, shared] * printed[other, shared])
            quotient = here / there
        elif not ratios:
            raise ValueError(
                f"{sex}, {item.year}, the band from age {item.lower[band]}, "
                f"group {group + 1}: no rate or chance is printed, and no "
                "group with a size above 0 shows how far the band stands "
                "from the one that prints it"
            )
        out[band, group] = printed[other, group] * quotient
    return out


# -- Numbers by age and year -----------------------------------------------


def _numbers(
    values: np.ndarray, sizes: np.ndarray, power: float
) -> tuple[float, ...]:
    """``ln(P / sum(s * P))`` for each group, with ``P`` to a power."""
    raised = values**power
    average = math.fsum(sizes * raised)
    return tuple(math.log(value / average) for value in raised)


def _spans(item: _Print, later: Sequence[_Span], power: float) -> list[_Span]:
    """The ages from 62 to 120 in one printed year.

    One number holds for every age of a band. The first band reaches down to
    62 or is cut there. Ages above the last band or in a gap between bands
    take number and sizes from the next printed year (``later``), which took
    its own from the year after where it had to. In the last printed year,
    where ``later`` is empty, each band reaches up to the next one and the
    last one up to 120.
    """
    out: list[_Span] = []
    free = FIRST_AGE
    for band in range(item.first, len(item.lower)):
        lower = FIRST_AGE if band == item.first else item.lower[band]
        out.extend(_part(later, free, lower - 1))
        is_last = band == len(item.lower) - 1
        upper = item.upper[band]
        if not later:
            upper = MAX_AGE if is_last else item.lower[band + 1] - 1
        if upper >= lower:
            out.append(
                _Span(
                    lower,
                    upper,
                    _numbers(item.values[band], item.sizes[band], power),
                    tuple(float(size) for size in item.sizes[band]),
                )
            )
        free = upper + 1
    out.extend(_part(later, free, MAX_AGE))
    return out


def _part(spans: Sequence[_Span], lower: int, upper: int) -> list[_Span]:
    """What ``spans`` hold for the ages from ``lower`` to ``upper``."""
    return [
        replace(
            span, lower=max(span.lower, lower), upper=min(span.upper, upper)
        )
        for span in spans
        if max(span.lower, lower) <= min(span.upper, upper)
    ]


def _ages(prints: Sequence[_Print]) -> dict[int, list[_Span]]:
    """Every printed year's ages, worked from the last year back."""
    out: dict[int, list[_Span]] = {}
    later: list[_Span] = []
    for item in reversed(prints):
        later = out[item.year] = _spans(item, later, 1.0)
    return out


def _in_force(years: Sequence[int], year: int) -> int:
    """The printed year that holds in ``year``.

    A printed year holds until the next one, and several years printed
    together count from their first. Before the first, that one holds.
    """
    return max((y for y in years if y <= year), default=min(years))


def engine_tables(copy: PrintedCopy) -> EngineTables:
    """The engine's coefficients for the four runs.

    The table lists 2010, each later year printed for either sex and, in the
    growing and shrinking runs, every year after the last that the study
    covers. In each year every category covers ages 0 to 120 for both sexes.
    """
    main = _completed(copy)
    for sex in SEXES:
        if not main[sex]:
            raise ValueError(f"no year is printed in full for sex {sex}")
    earlier = _completed(copy, ends_before=_PANDEMIC_YEAR)
    coefficients, sizes, left_out = {}, {}, {}
    for run, change in (
        ("main", 0.0),
        ("growing", _POWER_CHANGE),
        ("shrinking", -_POWER_CHANGE),
    ):
        coefficients[run], sizes[run] = _run_table(copy, main, change)
    missing = [sex for sex in SEXES if not earlier[sex]]
    if missing:
        left_out["before_pandemic"] = (
            "The run without the pandemic is left out: no print that ends "
            f"before {_PANDEMIC_YEAR} counts for sex {' or '.join(missing)}."
        )
    else:
        coefficients["before_pandemic"], sizes["before_pandemic"] = _run_table(
            copy, earlier, 0.0
        )
    return EngineTables(
        MappingProxyType(coefficients),
        MappingProxyType(sizes),
        MappingProxyType(left_out),
    )


def _run_table(
    copy: PrintedCopy, prints: Mapping[str, Sequence[_Print]], change: float
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Coefficients and sizes of one run."""
    ages = {sex: _ages(prints[sex]) for sex in SEXES}
    years = {FIRST_YEAR}
    years.update(y for sex in SEXES for y in ages[sex] if y > FIRST_YEAR)
    covered = copy.last_year
    if change:
        years.update(range(max(covered + 1, FIRST_YEAR), LAST_YEAR + 1))
    rows, size_rows = [], []
    for year in sorted(years):
        power = 1.0
        if year > covered:
            power += change * (year - covered) / (LAST_YEAR - covered)
        for sex in SEXES:
            if power == 1:
                spans = ages[sex][_in_force(list(ages[sex]), year)]
            else:
                # After the study's last year its last print holds.
                spans = _spans(prints[sex][-1], [], power)
            rows.extend(_coefficient_rows(copy.groups, year, sex, spans))
            size_rows.extend(
                (year, sex, span.lower, span.upper, group, size)
                for span in spans
                for group, size in zip(copy.groups, span.sizes, strict=True)
            )
    return (
        pd.DataFrame(rows, columns=list(TABLE_COLUMNS)),
        pd.DataFrame(size_rows, columns=list(_SIZE_COLUMNS)),
    )


def _coefficient_rows(
    groups: Sequence[str], year: int, sex: str, spans: Sequence[_Span]
) -> list[tuple]:
    """One year and sex, all three dimensions, ages 0 to 120."""
    earnings = "lifetime_earnings"
    out: list[tuple] = []
    for index, group in enumerate(groups):
        # Careers aren't finished before 62, and the study counts retired
        # workers, so the groups don't differ there.
        out.append((year, earnings, group, sex, 0, FIRST_AGE - 1, 0.0))
        out.extend(
            (year, earnings, group, sex, s.lower, s.upper, s.numbers[index])
            for s in spans
        )
    out.append((year, earnings, NONE, sex, 0, MAX_AGE, 0.0))
    out.extend(
        (year, dimension, NOT_MODELED, sex, 0, MAX_AGE, 0.0)
        for dimension in ("education", "race_hispanic_origin")
    )
    return out


def sorting_sizes(copy: PrintedCopy) -> pd.DataFrame:
    """The sizes that cut a ranked list into groups, by printed year and sex.

    They're the main run's, in every year that counts as printed for that
    sex: those of the youngest band with ages from 62 on, or else of the last
    band. All four runs sort people by them, since the runs beside the main
    one keep its groups.
    """
    rows = [
        (item.year, sex, group, float(size))
        for sex, prints in _completed(copy).items()
        for item in prints
        for group, size in zip(
            copy.groups, item.sizes[item.first], strict=True
        )
    ]
    return pd.DataFrame(rows, columns=["year", "sex", "group", "size"])
