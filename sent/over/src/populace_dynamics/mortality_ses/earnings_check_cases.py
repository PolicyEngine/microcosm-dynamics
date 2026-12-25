"""Invented cases that the check of the earnings numbers has to get right.

Before any published number goes in, the check must pass a right table on
all four runs, fail 27 wrong ones, and see four wrong sortings of people.
**Every number here is invented.**  The print is awkward on purpose, since
some of the faults would pass on a plainer one.  It has a blank, two blanks
in a row, a zero, a missing size, a year without sizes halfway between two
that have them, several years printed together, some of them before and some
in the pandemic, open bands, a first band that starts before 62, bands that
begin in later years, a year in which one sex has a group without any value,
bands without any value between two others and at the top, and sizes that
differ by sex, band and year and add up to 1.001.  Three more right prints
hold the same with rates per 100,000, with chances for one person, or with
chances per 1,000, in place of the ratios.

:func:`prove_check` runs all of it.  Its ``make_tables`` can be the program
that makes the engine's tables; without one, the right tables come from the
check's own target.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import lru_cache

import numpy as np
import pandas as pd

from populace_dynamics.baselines.base import (
    BaselineYearAwareMortality,
    pad_to_max_age,
)
from populace_dynamics.data import tr2026
from populace_dynamics.engine.di_entitlement_rates import DIEntitlementSpec

from .earnings_check import (
    CHANCE,
    EARNINGS_COLUMN,
    FIRST_AGE,
    FIRST_YEAR,
    GROWTH,
    LAST_YEAR,
    MAX_AGE,
    NEVER,
    NOBODY,
    NOT_MODELED,
    OTHER_COLUMNS,
    RATE,
    SEXES,
    YEARS,
    Line,
    PrintedCopy,
    SizesAt,
    TableMaker,
    Verdict,
    all_pass,
    average_wage,
    build_target,
    check_engine,
    check_sorting,
    groups_by_year,
    read_copy,
    sort_people,
    write_copy,
    youngest_band_sizes,
)
from .model import DifferentialMortality
from .specification import (
    HoldLastCoefficientPath,
    RelativeRiskSpec,
    RiskDimension,
)

WEIGHT_COLUMN = "weight"

# -- The right print --------------------------------------------------------

#: Printed years with the first ages of their bands; the last band is open.
_PRINTED = {
    (2005, 2005): (60, 65, 70),
    (2010, 2010): (60, 65, 70, 75),
    (2012, 2012): (60, 65, 70, 75),
    (2014, 2015): (60, 65, 70, 75, 80),
    (2018, 2021): (60, 65, 70, 75, 80, 85),
    (2022, 2022): (60, 65, 70, 75, 80, 85, 90),
}
#: How far a group is from 1 at 60.  Among men, the highest group dies
#: sooner than the one below it.
_DISTANCE = {
    "female": (0.62, 0.27, 0.04, -0.17, -0.41),
    "male": (0.71, 0.33, 0.05, -0.41, -0.32),
}
#: Sizes in thousandths; they add up to 1,001.
_SIZES = {
    "female": (240, 220, 200, 180, 161),
    "male": (150, 180, 200, 220, 251),
}
_RATE_AT_60 = {"female": 0.0084, "male": 0.012}

BLANK = (2022, "female", 70, 2)
#: The next younger band that has a value is the same for both.
TWO_BLANKS = ((2022, "female", 75, 3), (2022, "female", 80, 3))
FIRST_BAND_BLANK = (2010, "female", 60, 1)
ZERO = (2014, "male", 80, 5)
NO_SIZE = (2022, "female", 75, 4)
#: As near to 2014 as to 2022, and the earlier one's sizes count.
YEAR_WITHOUT_SIZES = 2018
#: Bands in which no group has a value, though they have sizes: between two
#: others in an earlier year, at the top, and between two in the last year.
GAP = (2014, "female", 70)
TOP = (2018, "male", 85)
LAST_YEAR_GAP = (2022, "male", 80)
#: A missing size right after such a band, whose own sizes don't count.
SIZE_AFTER_THE_GAP = (2014, "female", 75, 1)
#: In this year, men have nothing at all for group 3.
GROUP_GONE = (2012, "male", 3)


def right_copy() -> PrintedCopy:
    """The invented print that a right table comes from."""
    lines = []
    for number, ((year, last), lowers) in enumerate(_PRINTED.items()):
        for sex in SEXES:
            for band, lower in enumerate(lowers):
                upper = lowers[band + 1] - 1 if lower < lowers[-1] else None
                fade = 1 - (lower - 60) / 60
                level = _RATE_AT_60[sex] * np.exp(0.09 * (lower - 60))
                # Some weight moves from the lowest to the highest group.
                moved = 4 * band + 3 * number
                sizes = np.array(_SIZES[sex]) + [-moved, 0, 0, 0, moved]
                for group, distance in enumerate(_DISTANCE[sex], start=1):
                    uneven = ((7 * group + 3 * band + year) % 5 - 2) / 100
                    ratio = 0.97 * (
                        1 + distance * fade * (1 + (year - 2010) / 40) + uneven
                    )
                    lines.append(
                        Line(
                            year=year,
                            year_last=last,
                            sex=sex,
                            age_lower=lower,
                            age_upper=upper,
                            group=group,
                            share=f"{sizes[group - 1] / 1000:.3f}",
                            ratio=f"{ratio:.2f}",
                            rate=f"{100_000 * level * ratio:.1f}",
                            page=str(10 + number),
                        )
                    )
    return PrintedCopy(2022, 1931, tuple(_make_awkward(lines)), 100_000, RATE)


def _make_awkward(lines: Sequence[Line]) -> Iterator[Line]:
    for line in lines:
        if (
            line.key in (BLANK, FIRST_BAND_BLANK, *TWO_BLANKS)
            or (line.year, line.sex, line.group) == GROUP_GONE
            or line.key[:3] in (GAP, TOP, LAST_YEAR_GAP)
        ):
            line = replace(line, ratio="", rate="")
        if line.key == ZERO:
            line = replace(line, ratio="0.00", rate="0.0")
        if (
            line.key in (NO_SIZE, SIZE_AFTER_THE_GAP)
            or line.year == YEAR_WITHOUT_SIZES
        ):
            line = replace(line, share="")
        yield line


def right_text() -> str:
    """The right print as the text of a printed copy."""
    return write_copy(right_copy())


def right_copy_of_rates() -> PrintedCopy:
    """The same print with rates per 100,000 in place of its ratios."""
    return _edit(right_copy(), lambda line: replace(line, ratio=""))


def right_copy_of_chances(per_people: int = 1) -> PrintedCopy:
    """The same print with chances in place of its ratios."""
    copy = right_copy()
    # As many digits as in a chance for one person with six decimals.
    decimals = 7 - len(str(per_people))

    def change(line: Line) -> Line:
        if not line.rate:
            return replace(line, ratio="")
        chance = f"{copy.chance(line) * per_people:.{decimals}f}"
        return replace(line, ratio="", rate=chance)

    return replace(_edit(copy, change), per_people=per_people, rate_is=CHANCE)


def right_copies() -> dict[str, PrintedCopy]:
    """The four right prints, by what the table comes from."""
    return {
        "ratios": right_copy(),
        "rates": right_copy_of_rates(),
        "chances": right_copy_of_chances(),
        "chances per 1,000": right_copy_of_chances(1000),
    }


# -- The engine's table and the engine --------------------------------------


def _write_table(numbers: Mapping[int, np.ndarray]) -> pd.DataFrame:
    """An engine table from numbers by year: sex, age, group."""
    rows = []

    def add(year: int, dimension: str, category: str, sex: str) -> None:
        rows.append((year, dimension, category, sex, 0, MAX_AGE, 0.0))

    for year, number in sorted(numbers.items()):
        for s, sex in enumerate(SEXES):
            add(year, "lifetime_earnings", NOBODY, sex)
            add(year, "education", NOT_MODELED, sex)
            add(year, "race_hispanic_origin", NOT_MODELED, sex)
            for g in range(number.shape[-1]):
                values = number[s, :, g]
                starts = [0, *(np.flatnonzero(np.diff(values)) + 1)]
                ends = [*(start - 1 for start in starts[1:]), MAX_AGE]
                for start, end in zip(starts, ends, strict=True):
                    rows.append(
                        (
                            year,
                            "lifetime_earnings",
                            str(g + 1),
                            sex,
                            int(start),
                            int(end),
                            float(values[start]),
                        )
                    )
    return pd.DataFrame(
        rows,
        columns=[
            "year",
            "dimension",
            "category",
            "sex",
            "age_lower",
            "age_upper",
            "log_relative_risk",
        ],
    )


def _read_table(table: pd.DataFrame) -> dict[int, np.ndarray]:
    """Numbers by year from an engine table: sex, age, group."""
    groups = table[
        (table["dimension"] == "lifetime_earnings")
        & (table["category"] != NOBODY)
    ]
    count = groups["category"].astype(int).max()
    out: dict[int, np.ndarray] = {}
    for row in groups.to_dict("records"):
        number = out.setdefault(
            int(row["year"]), np.zeros((len(SEXES), MAX_AGE + 1, count))
        )
        ages = slice(int(row["age_lower"]), int(row["age_upper"]) + 1)
        number[SEXES.index(row["sex"]), ages, int(row["category"]) - 1] = row[
            "log_relative_risk"
        ]
    return out


def right_tables(text: str, *, stop: bool = True) -> dict[str, pd.DataFrame]:
    """The engine's tables straight from the check's own target.

    Without ``stop``, a printed chance above 1 doesn't stop it.
    """
    copy = read_copy(text)
    tables = {}
    for name, run in build_target(copy, stop=stop).items():
        years = {FIRST_YEAR}
        for printed in run.printed.values():
            years |= {year for year in printed if year > FIRST_YEAR}
        if GROWTH.get(name):
            years |= set(range(copy.last_year + 1, LAST_YEAR + 1))
        tables[name] = _write_table(
            {
                year: np.log(run.ratio[YEARS.index(year)])
                for year in years
                if year in YEARS
            }
        )
    return tables


def _tables_without_stop(text: str) -> dict[str, pd.DataFrame]:
    return right_tables(text, stop=False)


@lru_cache(maxsize=2)
def _baseline(years_late: int) -> BaselineYearAwareMortality:
    return BaselineYearAwareMortality(
        baseline="tr2026_intermediate",
        qx_by_year={
            year: {
                sex: pad_to_max_age(
                    tr2026.death_probability(year - years_late, sex)
                )
                for sex in SEXES
            }
            for year in YEARS
        },
    )


def right_model(
    table: pd.DataFrame,
    *,
    post_conversion: str = "di_origin",
    years_late: int = 0,
) -> DifferentialMortality:
    """The real engine around the Trustees' chances, with one table."""
    earnings = table["dimension"] == "lifetime_earnings"
    groups = sorted(set(table.loc[earnings, "category"]) - {NOBODY}, key=int)
    dimensions = (
        RiskDimension(
            "lifetime_earnings", EARNINGS_COLUMN, (NOBODY, *groups), NOBODY
        ),
        *(
            RiskDimension(name, column, (NOT_MODELED,), NOT_MODELED)
            for name, column in zip(
                ("education", "race_hispanic_origin"),
                OTHER_COLUMNS,
                strict=True,
            )
        ),
    )
    return DifferentialMortality(
        _baseline(years_late),
        RelativeRiskSpec(dimensions, HoldLastCoefficientPath(table)),
        weight_column=WEIGHT_COLUMN,
        di_configuration=DIEntitlementSpec(
            post_conversion_mortality=post_conversion
        ),
    )


# -- The 27 wrong tables ----------------------------------------------------


@dataclass(frozen=True)
class WrongTable:
    """One fault: a table, and how the engine around it is set up.

    ``print_of`` says which of the right prints it should follow.
    """

    name: str
    table: pd.DataFrame
    post_conversion: str = "di_origin"
    years_late: int = 0
    print_of: str = "ratios"


def _edit(copy: PrintedCopy, change: Callable[[Line], Line]) -> PrintedCopy:
    return replace(copy, lines=tuple(change(line) for line in copy.lines))


def _off_by(
    copy: PrintedCopy, key: tuple[int, str, int, int], amount: float
) -> PrintedCopy:
    """One printed ratio off by a small amount."""
    return _edit(
        copy,
        lambda line: (
            replace(line, ratio=f"{float(line.ratio) + amount:.3f}")
            if line.key == key
            else line
        ),
    )


def _bands_too_late(copy: PrintedCopy) -> PrintedCopy:
    """Each band gets what is printed for the one before it."""
    by_key = {line.key: line for line in copy.lines}

    def change(line: Line) -> Line:
        before = by_key.get(
            (line.year, line.sex, line.age_lower - 5, line.group), line
        )
        return replace(line, share=before.share, ratio=before.ratio)

    return _edit(copy, change)


def _years_swapped(copy: PrintedCopy) -> PrintedCopy:
    """What 2010 prints stands under 2018, and the other way around."""
    printed = {line.year: line.year_last for line in copy.lines}
    other = {2010: 2018, 2018: 2010}

    def change(line: Line) -> Line:
        year = other.get(line.year, line.year)
        return replace(line, year=year, year_last=printed[year])

    return _edit(copy, change)


def _one_size_for_all_bands(copy: PrintedCopy) -> PrintedCopy:
    """The youngest band's sizes in every band."""
    first = {
        (line.year, line.sex, line.group): line.share
        for line in copy.lines
        if line.age_lower == 60
    }
    return _edit(
        copy,
        lambda line: replace(
            line, share=first[line.year, line.sex, line.group]
        ),
    )


def _filled(
    copy: PrintedCopy,
    key: tuple[int, str, int, int],
    from_lower: int,
    with_quotient: bool,
) -> PrintedCopy:
    """A blank filled by hand from the band that starts at another age."""
    year, sex, lower, group = key
    here, there = (
        {
            line.group: line
            for line in copy.lines
            if (line.year, line.sex, line.age_lower) == (year, sex, age)
        }
        for age in (lower, from_lower)
    )
    value = float(there[group].ratio)
    if with_quotient:
        both = [
            g
            for g in here
            if float(here[g].ratio or 0) and float(there[g].ratio or 0)
        ]
        value *= sum(
            float(here[g].share) * float(here[g].ratio) for g in both
        ) / sum(float(here[g].share) * float(there[g].ratio) for g in both)
    return _edit(
        copy,
        lambda line: (
            replace(line, ratio=repr(value)) if line.key == key else line
        ),
    )


def _last_band_to_the_end(copy: PrintedCopy) -> PrintedCopy:
    """In every year, the last band reaches up to 120."""
    return _edit(
        copy,
        lambda line: (
            replace(line, age_upper=MAX_AGE)
            if line.age_upper is None
            else line
        ),
    )


def rates_as_if_per_person() -> PrintedCopy:
    """Rates per 100,000 with the line ``U,1``; every program must stop."""
    return replace(right_copy_of_rates(), per_people=1)


def prints_to_refuse() -> dict[str, PrintedCopy]:
    """Prints with a chance above 1, also one whose table needs no rate."""
    return {
        "rates only": rates_as_if_per_person(),
        "ratios and rates": replace(right_copy(), per_people=1),
    }


def wrong_tables(
    make_tables: TableMaker = right_tables,
    make_without_stop: TableMaker = _tables_without_stop,
) -> Iterator[WrongTable]:
    """The 27 wrong tables, each with one fault, for the main run.

    One of them needs a program that doesn't stop at a chance above 1.  If
    the first program can do that, pass it as ``make_without_stop``; else
    that one table comes from the check's own.
    """
    copy = right_copy()
    right = make_tables(write_copy(copy))
    target = build_target(copy)["main"]
    numbers = _read_table(right["main"])
    old = np.arange(MAX_AGE + 1) >= FIRST_AGE

    def from_copy(name: str, wrong: PrintedCopy) -> WrongTable:
        return WrongTable(name, make_tables(write_copy(wrong))["main"])

    def from_numbers(
        name: str, change: Callable[[int, np.ndarray], np.ndarray]
    ) -> WrongTable:
        changed = {year: change(year, n) for year, n in numbers.items()}
        return WrongTable(name, _write_table(changed))

    def in_groups(change: Callable[[np.ndarray], np.ndarray]) -> Callable:
        """A change to every group's number from 62 on."""
        return lambda year, n: np.where(old[:, None], change(n), n)

    def undivided(year: int, n: np.ndarray) -> np.ndarray:
        total = target.size_sum[YEARS.index(year)][..., None]
        return np.where(old[:, None], n - np.log(total), n)

    def from_60(year: int, n: np.ndarray) -> np.ndarray:
        out = n.copy()
        out[:, 60:FIRST_AGE] = n[:, [FIRST_AGE]]
        return out

    def only_ages(first: int, last: int) -> Callable:
        age = np.arange(MAX_AGE + 1)[:, None]
        return lambda year, n: np.where((age >= first) & (age <= last), n, 0)

    yield from_numbers("sexes swapped", lambda year, n: n[::-1])
    yield from_numbers("groups reversed", lambda year, n: n[..., ::-1])
    yield from_copy("two printed years swapped", _years_swapped(copy))
    yield from_copy("bands one too late", _bands_too_late(copy))
    yield from_numbers("all ratios 1", lambda year, n: 0 * n)
    for name, key, amount in (
        ("a ratio 0.01 off, first band", (2022, "female", 60, 1), 0.01),
        ("a ratio 0.01 off, 75 to 79", (2022, "male", 75, 3), 0.01),
        ("a ratio 0.01 off, last band", (2022, "female", 90, 5), 0.01),
        ("a ratio 0.001 off", (2022, "male", 65, 2), 0.001),
    ):
        yield from_copy(name, _off_by(copy, key, amount))
    yield from_numbers("ratio not logged", in_groups(np.exp))
    yield from_numbers(
        "logged to base 10", in_groups(lambda n: n / np.log(10))
    )
    yield from_copy(
        "sizes ignored", _edit(copy, lambda line: replace(line, share=""))
    )
    yield from_numbers(
        "groups 5 percent too high", in_groups(lambda n: n + np.log(1.05))
    )
    yield from_numbers("numbers from 60 on", from_60)
    yield from_numbers("numbers from 65 on", only_ages(65, MAX_AGE))
    yield from_numbers("sizes not divided by their sum", undivided)
    yield from_copy(
        "the youngest band's sizes everywhere", _one_size_for_all_bands(copy)
    )
    yield from_copy(
        "a blank filled from the older band", _filled(copy, BLANK, 75, True)
    )
    yield from_copy(
        "a blank filled without the quotient",
        _filled(copy, BLANK, 65, False),
    )
    yield from_copy(
        "several years counted from their last",
        _edit(copy, lambda line: replace(line, year=line.year_last)),
    )
    # The oldest people whom the last print counts were 90.
    end = copy.last_year - 1 - copy.first_birth_year
    yield from_numbers("the last band stops at its end", only_ages(0, end))
    yield from_copy(
        "the oldest ages from the same year", _last_band_to_the_end(copy)
    )
    yield WrongTable("the growing table", right["growing"])
    yield WrongTable(
        "converted disabled workers not held",
        right["main"],
        post_conversion="population",
    )
    yield WrongTable("chances a year late", right["main"], years_late=1)
    yield WrongTable(
        "rates per 100,000 read as rates per person",
        make_without_stop(write_copy(rates_as_if_per_person()))["main"],
        print_of="rates",
    )
    twice = replace(right_copy_of_chances(), rate_is=RATE)
    yield WrongTable(
        "chances turned into chances again",
        make_tables(write_copy(twice))["main"],
        print_of="chances",
    )


# -- Invented people and the four wrong sortings ----------------------------


def invented_people(
    seed: int = 9, run: tuple[int, int] = (2010, 2040), each: int = 30
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """People for the sorting: who they are, and when they're in the run.

    About ``each`` people were born in every year for each sex, so nearly
    every list needs its neighbors.  Many weights and some earnings are
    equal, some facts are unknown, people die, and some join late, enough of
    them to show a joiner's place that is half their own weight too high.
    """
    draw = np.random.default_rng(seed)
    first, last = run
    births = np.repeat(np.arange(1908, last - 50), 2 * each)
    count = len(births)
    wages = np.array(
        [average_wage(max(1970, min(year + 60, 2100))) for year in births]
    )
    aime = np.round(wages / 12 * np.exp(draw.normal(-0.4, 0.7, count)), -1)
    aime[draw.random(count) < 0.04] = np.nan
    insured = np.where(draw.random(count) < 0.88, True, False).astype(object)
    insured[draw.random(count) < 0.02] = None
    disabled = np.where(
        draw.random(count) < 0.15, births + draw.integers(40, 67, count), NEVER
    ).astype(float)
    disabled[draw.random(count) < 0.02] = np.nan
    pension = (draw.random(count) < 0.03).astype(object)
    pension[draw.random(count) < 0.01] = None
    people = pd.DataFrame(
        {
            "person_id": draw.permutation(count) + 1000,
            "birth_year": births,
            "sex": np.tile(np.array(SEXES, dtype=object), count // 2),
            "aime": aime,
            "insured_at_62": insured,
            "first_disability_year": disabled,
            "uncovered_pension": pension,
        }
    )
    enters = np.where(
        draw.random(count) < 0.12, draw.integers(first, last + 1, count), first
    )
    leaves = np.maximum(enters, births + draw.integers(60, 101, count))
    weight = draw.choice([1.0, 1.0, 1.0, 2.0, 0.5, 3.25], count)
    parts = []
    for year in range(first, last + 1):
        here = (enters <= year) & (leaves >= year) & (births < year)
        parts.append(
            pd.DataFrame(
                {
                    "person_id": people["person_id"][here],
                    "year": year,
                    "weight": weight[here],
                }
            )
        )
    return people, pd.concat(parts, ignore_index=True)


def wrong_sortings(
    people: pd.DataFrame, presence: pd.DataFrame, sizes_at: SizesAt
) -> dict[str, pd.DataFrame]:
    """Everybody's group by year from four programs with one fault each."""
    ignorant = people.assign(aime=people["aime"].fillna(0.0))
    sortings = {
        "the sexes ranked together": sort_people(
            people, presence, sizes_at, ranked_as=lambda sex: "both"
        ),
        "earnings not divided by the average wage": sort_people(
            people, presence, sizes_at, wage_at=lambda year: 1.0
        ),
        "unknown earnings ranked as zero": sort_people(
            ignorant, presence, sizes_at
        ),
        "the last printed year's sizes for everybody": sort_people(
            people, presence, lambda sex, year: sizes_at(sex, LAST_YEAR)
        ),
    }
    return {
        name: groups_by_year(sorting, presence)
        for name, sorting in sortings.items()
    }


# -- All of it together -----------------------------------------------------

#: The rule that every wrong table has to fail.
CHANCES = "each group's chance over the Trustees'"


def prove_stop(who: str, make_tables: TableMaker) -> Verdict:
    """Whether a program refuses rates per 100,000 read as per person.

    It has to, whether it needs the rates or the print has ratios, too.
    """
    went_on, notes = 0, []
    for name, copy in prints_to_refuse().items():
        try:
            make_tables(write_copy(copy))
        except ValueError as error:
            notes.append(f"{name}: {error}")
        else:
            went_on += 1
            notes.append(f"{name}: it went on")
    return Verdict(
        f"{who} stops at a chance above 1",
        went_on == 0,
        failures=went_on,
        note="; ".join(notes),
    )


def prove_check(
    make_tables: TableMaker = right_tables,
    make_model: Callable[..., DifferentialMortality] = right_model,
    years: Sequence[int] = YEARS,
    make_without_stop: TableMaker = _tables_without_stop,
) -> list[Verdict]:
    """Whether the check passes what is right and fails what is wrong."""
    targets, out = {}, []
    for name, copy in right_copies().items():
        targets[name] = build_target(copy)
        right = make_tables(write_copy(copy))
        for run, target in targets[name].items():
            verdicts = check_engine(make_model(right[run]), target, years)
            failed = [v.rule for v in verdicts if not v.passed]
            out.append(
                Verdict(
                    f"the right table from {name} passes",
                    all_pass(verdicts),
                    run,
                    failures=len(failed),
                    note="; ".join(failed),
                )
            )
    out.append(prove_stop("the first program", make_tables))
    out.append(prove_stop("the check", right_tables))
    for wrong in wrong_tables(make_tables, make_without_stop):
        model = make_model(
            wrong.table,
            post_conversion=wrong.post_conversion,
            years_late=wrong.years_late,
        )
        target = targets[wrong.print_of]["main"]
        verdicts = check_engine(model, target, years)
        failed = [v.rule for v in verdicts if not v.passed]
        cell = next((v.cell for v in verdicts if v.rule == CHANCES), {})
        out.append(
            Verdict(
                f"the check fails: {wrong.name}",
                CHANCES in failed,
                "main",
                cell=cell,
                failures=len(failed),
                note="; ".join(failed),
            )
        )
    people, presence = invented_people()
    sizes_at = youngest_band_sizes(right_copy())
    given = groups_by_year(sort_people(people, presence, sizes_at), presence)
    out.append(
        Verdict(
            "a right sorting passes",
            all_pass(check_sorting(given, people, presence, sizes_at)),
        )
    )
    for name, wrong in wrong_sortings(people, presence, sizes_at).items():
        verdicts = check_sorting(wrong, people, presence, sizes_at)
        out.append(
            Verdict(
                f"the check sees: {name}",
                not all_pass(verdicts),
                cell=verdicts[0].cell,
                failures=verdicts[0].failures,
            )
        )
    return out
