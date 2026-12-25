"""Compare recent immigrants of the donor years with a later survey year.

``docs/design/open_population.md`` §5.3 has ``gate_imm`` resample its donor
files by their replicate design, and set thin cells aside by a "machine
partition fixed before any candidate runs". So the comparison takes two
calls. ``plan_cells`` fixes the groups, their shares and which of them are
eligible, from the donor years alone, and gives the plan a hash. The caller
records that hash. ``add_later_year`` takes the recorded plan and adds a
later year's shares as the references. It changes no eligibility.

A recent arrival is foreign-born, entered in the survey year or one of the
``years_back`` years before it, and is already born on 31 December before the
survey year. Ages are those of that day, from the same function
(entry_ages.py) as in immigrant_families.py, which gives a run its arrivals.
A cell is a value of one trait, or a combination
of two. Its share is its weight over that of all the year's recent arrivals.
Each replicate share is over its own column's total, because the replicate
weights move the total too.

The donor years count as independent samples, so each year's replicate
columns give repeats of their own. A further seed draws the ages again and
nothing else, so a cell without age may keep its value. ``later_draws`` has
the later year's shares under these seeds too.

Everybody else in a file is counted under a named reason, in ``left_out``.
A weight, a design's factor and the rule's largest error are read as the
decimals that they print as. Sums, shares and variances are exact fractions
of these, and are rounded once, for the tables. So the order of people and
of donor years changes neither a value nor the hash, and columns in the same
proportions have no spread. A number that would round to infinity, or to 0
without being 0, is refused, because its table would mislead.

The rule has no defaults, because the design leaves each of its fields open.
This module opens no file. It compares people who were still in the country
when interviewed, not all who came, and says nothing about their number or
legal status.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, fields, is_dataclass, replace
from enum import Enum
from fractions import Fraction
from itertools import pairwise, product
from numbers import Integral, Real

import numpy as np
import pandas as pd

from populace_dynamics.open_population.acs_bridge import (
    AttainedAgeRule,
    InvalidAttainedAgeRule,
)
from populace_dynamics.open_population.acs_reader import (
    ACS_HOLDOUT_GATES,
    ACS_HOLDOUT_YEARS,
    AcsYear,
    HoldoutReadRefused,
    ReplicateDesign,
    ScoringLock,
)
from populace_dynamics.open_population.conventions import ConventionSource
from populace_dynamics.open_population.entry_ages import entry_ages
from populace_dynamics.open_population.errors import OpenPopulationError

GATE = "gate_imm"
TRAITS = ("age", "sex", "citizenship", "years_since_entry")
SEXES = ("female", "male")
NATIVITIES = ("native", "foreign_born")
#: A native is a citizen by birth, and a foreign-born person is not.
ARRIVAL_CITIZENSHIPS = ("naturalized", "not_a_citizen")
CITIZENSHIPS = ("citizen_by_birth", *ARRIVAL_CITIZENSHIPS)
#: Why a person is no recent arrival. The first that fits counts.
LEFT_OUT_REASONS = (
    "native_recent_entry",
    "native",
    "entry_year_unknown",
    "arrived_earlier",
    "not_born_at_reference_date",
)


class InvalidImmigrationCellRule(OpenPopulationError):
    """Reject a malformed rule or malformed seeds."""

    code = "INVALID_IMMIGRATION_CELL_RULE"


class InvalidDonorYears(OpenPopulationError):
    """Reject survey years that cannot be pooled, or are out of order."""

    code = "INVALID_DONOR_YEARS"


class InvalidArrivalRecords(OpenPopulationError):
    """Reject people whose labels, entry years or weights cannot be used."""

    code = "INVALID_ARRIVAL_RECORDS"


class PlanNotRecorded(OpenPopulationError):
    """Reject a plan that differs from the one that was recorded."""

    code = "PLAN_NOT_RECORDED"


class Pooling(Enum):
    """Say how the donor years combine into one share."""

    SUM_OF_WEIGHTS = "sum_of_weights"
    EQUAL_YEARS = "equal_years"


def _whole(value: object, least: int, what: str) -> int:
    if (
        not isinstance(value, Integral)
        or isinstance(value, (bool, np.bool_, np.timedelta64))
        or value < least
    ):
        raise InvalidImmigrationCellRule(
            f"{what} must be a whole number of at least {least}"
        )
    return int(value)


def _sequence(value: object, what: str) -> tuple:
    if type(value) not in (list, tuple):
        raise InvalidImmigrationCellRule(f"supply a tuple of {what}")
    return tuple(value)


def _pair(value: object) -> tuple[str, str]:
    pair = _sequence(value, "two traits")
    if (
        len(pair) != 2
        or not all(type(name) is str and name in TRAITS for name in pair)
        or pair[0] == pair[1]
    ):
        raise InvalidImmigrationCellRule(
            f"pair two different traits of {TRAITS}"
        )
    return pair


@dataclass(frozen=True, slots=True)
class ImmigrationCellRule:
    """Hold every choice behind the cells and their eligibility.

    ``years_back`` counts the entry years before the survey year that are
    still recent. ``age_starts`` rises from 0, each start opening a group
    that ends a year before the next. ``pairs`` names the traits to combine.
    A cell is eligible with ``minimum_people`` rows, and a standard error of
    at most ``maximum_relative_error`` times its share, in every donor year.
    Both tests of the variance are exact: a cell at the limit is eligible,
    and a cell has no spread only at a variance of exactly 0.
    ``difference_cells`` are compared by their difference, the others by the
    logarithm of their ratio. ``set_aside`` pairs a cell's name with a reason
    in words, such as one half of a two-way trait. That cell isn't eligible,
    whatever the donor years show.
    """

    years_back: int
    age_starts: tuple[int, ...]
    pairs: tuple[tuple[str, str], ...]
    pooling: Pooling
    minimum_people: int
    maximum_relative_error: float
    difference_cells: tuple[str, ...]
    set_aside: tuple[tuple[str, str], ...]
    source: ConventionSource

    def __post_init__(self) -> None:
        if type(self.source) is not ConventionSource:
            raise InvalidImmigrationCellRule("supply a ConventionSource")
        if type(self.pooling) is not Pooling:
            raise InvalidImmigrationCellRule("supply a Pooling")
        starts = tuple(
            _whole(start, 0, "an age start")
            for start in _sequence(self.age_starts, "age starts")
        )
        if starts[:1] != (0,) or any(b <= a for a, b in pairwise(starts)):
            raise InvalidImmigrationCellRule("age starts must rise from 0")
        pairs = tuple(map(_pair, _sequence(self.pairs, "pairs of traits")))
        if len(set(map(frozenset, pairs))) != len(pairs):
            raise InvalidImmigrationCellRule("name each pair of traits once")
        error = self.maximum_relative_error
        if (
            not isinstance(error, Real)
            or isinstance(error, (bool, np.bool_, np.timedelta64))
            or not 0 < error < math.inf
        ):
            raise InvalidImmigrationCellRule(
                "the largest relative error must be positive and finite"
            )
        settings = {
            "years_back": _whole(self.years_back, 0, "years_back"),
            "age_starts": starts,
            "pairs": pairs,
            "minimum_people": _whole(self.minimum_people, 1, "minimum_people"),
            "maximum_relative_error": float(error),
            "difference_cells": _sequence(
                self.difference_cells, "names of cells"
            ),
            "set_aside": tuple(
                _sequence(pair, "a cell and a reason")
                for pair in _sequence(self.set_aside, "cells to set aside")
            ),
        }
        for name, value in settings.items():
            object.__setattr__(self, name, value)

        names = [cell.name for cell in _cells(self)]
        chosen = self.difference_cells
        if not all(type(name) is str and name in names for name in chosen):
            raise InvalidImmigrationCellRule("difference_cells names no cell")
        if len(set(chosen)) != len(chosen):
            raise InvalidImmigrationCellRule("name each difference cell once")
        for pair in self.set_aside:
            if (
                len(pair) != 2
                or not all(type(word) is str for word in pair)
                or pair[0] not in names
                or not pair[1].strip()
            ):
                raise InvalidImmigrationCellRule(
                    "set_aside pairs a cell's name with a reason in words"
                )
        if len(dict(self.set_aside)) != len(self.set_aside):
            raise InvalidImmigrationCellRule("set each cell aside once")


@dataclass(frozen=True, slots=True)
class _Cell:
    """Name a cell, its trait or pair, and the values that define it."""

    name: str
    family: str
    parts: tuple[tuple[str, str], ...]


def _trait_values(rule: ImmigrationCellRule) -> dict[str, tuple[str, ...]]:
    starts = rule.age_starts
    return {
        "age": (
            *(f"{low}-{high - 1}" for low, high in pairwise(starts)),
            f"{starts[-1]}+",
        ),
        "sex": SEXES,
        "citizenship": ARRIVAL_CITIZENSHIPS,
        "years_since_entry": tuple(map(str, range(rule.years_back + 1))),
    }


def _cells(rule: ImmigrationCellRule) -> list[_Cell]:
    """List every value of each trait, then every combination in each pair."""
    values = _trait_values(rule)
    cells = []
    for family in (*((trait,) for trait in TRAITS), *rule.pairs):
        for chosen in product(*(values[trait] for trait in family)):
            parts = tuple(zip(family, chosen, strict=True))
            name = "|".join(f"{trait}={value}" for trait, value in parts)
            cells.append(_Cell(name, "|".join(family), parts))
    return cells


@dataclass(frozen=True, eq=False)
class CellPlan:
    """Hold what the donor years fix before the later year is read.

    ``cells`` has a row for each cell, its references still missing.
    ``values`` has a row for each cell and repeat: ``run``, then ``design``
    by donor year and replicate column, then ``seed``. ``support`` has the
    people, share and variance of each cell in each donor year, and
    ``left_out`` everybody who is no recent arrival, both under the first
    seed. ``donor_design`` turns the ``design`` repeats into a variance.
    ``sha256`` covers all the other fields.
    """

    donor_years: tuple[int, ...]
    rule: ImmigrationCellRule
    age_rule: AttainedAgeRule
    seeds: tuple[int, ...]
    cells: pd.DataFrame
    values: pd.DataFrame
    donor_design: ReplicateDesign
    support: pd.DataFrame
    left_out: pd.DataFrame
    sha256: str


@dataclass(frozen=True, eq=False)
class ImmigrationCells:
    """Hold a recorded plan's tables with the later year's references.

    ``support`` and ``left_out`` have the later year's rows after the donor
    years'. ``later_draws`` has the later year's ``share`` of each ``cell``
    under each further ``seed`` of the plan. The references come from the
    first. ``plan_sha256`` names the plan.
    """

    plan_sha256: str
    later_year: int
    cells: pd.DataFrame
    values: pd.DataFrame
    donor_design: ReplicateDesign
    support: pd.DataFrame
    left_out: pd.DataFrame
    later_draws: pd.DataFrame


def _checked_persons(acs: AcsYear) -> pd.DataFrame:
    """Return a file's people once every label and entry year is usable."""
    persons = acs.persons
    for name, labels in (
        ("sex", SEXES),
        ("nativity", NATIVITIES),
        ("citizenship", CITIZENSHIPS),
    ):
        if not persons[name].isin(labels).all():
            raise InvalidArrivalRecords(f"unknown {name} in {acs.year}")
    native = persons["nativity"] == "native"
    if (native != (persons["citizenship"] == "citizen_by_birth")).any():
        raise InvalidArrivalRecords(
            f"nativity and citizenship disagree in {acs.year}"
        )
    if (persons["entry_year"] > acs.year).any():
        raise InvalidArrivalRecords(f"entry after the survey of {acs.year}")
    return persons


def _decimal(value: float) -> Fraction:
    """Read a number as the decimal that it prints as."""
    return Fraction(repr(float(value)))


def _decimals(weights: np.ndarray) -> tuple[np.ndarray, int]:
    """Read each weight as a decimal, over one common denominator.

    The numerators are Python integers, so their sums are exact.
    """
    values, place = np.unique(weights, return_inverse=True)
    exact = [_decimal(value) for value in values]
    whole = math.lcm(*(value.denominator for value in exact))
    numbers = np.array([int(value * whole) for value in exact], dtype=object)
    return numbers[place].reshape(weights.shape), whole


def _rounded(value: Fraction) -> float:
    """Round an exact number for a table, or refuse one out of range."""
    try:
        result = float(value)
    except OverflowError:
        result = math.inf
    if math.isinf(result) or (value and not result):
        raise InvalidArrivalRecords("the weights give a number out of range")
    return result


@dataclass(frozen=True)
class _Tally:
    """Hold one file's recent arrivals under one draw of ages.

    ``weights`` has a row for each cell, and ``totals`` one number for all
    the arrivals, by weight column: the person weight, then the replicates.
    Both are exact.
    """

    acs: AcsYear
    people: list[int]
    weights: list[list[Fraction]]
    totals: list[Fraction]
    left_out: list[tuple[int, str, int, float]]

    def shares(self) -> list[list[Fraction]]:
        """Divide each column by its own total."""
        return [
            [
                weight / total
                for weight, total in zip(cell, self.totals, strict=True)
            ]
            for cell in self.weights
        ]


def _tally(
    acs: AcsYear,
    persons: pd.DataFrame,
    rule: ImmigrationCellRule,
    age_rule: AttainedAgeRule,
    seed: int,
    *,
    replicates: bool,
) -> _Tally:
    """Count one file's recent arrivals by cell, and everybody else."""
    # The ages of the whole file come first: a draw belongs to a row.
    age = entry_ages(persons, age_rule, year=acs.year, seed=seed)
    native = (persons["nativity"] == "native").to_numpy(dtype=bool)
    unknown = persons["entry_year"].isna().to_numpy(dtype=bool)
    entry = persons["entry_year"].to_numpy(dtype=np.int64, na_value=0)
    recent = ~unknown & (entry >= acs.year - rule.years_back)
    conditions = [native & recent, native, unknown, ~recent, age < 0]
    arrival = len(LEFT_OUT_REASONS)
    group = np.select(conditions, list(range(arrival)), arrival)
    person_weight = persons["person_weight"].to_numpy(dtype=np.float64)
    numbers, whole = _decimals(person_weight)
    left_out = [
        (
            acs.year,
            reason,
            int(np.count_nonzero(group == place)),
            _rounded(Fraction(numbers[group == place].sum(), whole)),
        )
        for place, reason in enumerate(LEFT_OUT_REASONS)
    ]

    rows = np.flatnonzero(group == arrival)
    columns = person_weight[rows, np.newaxis]
    if (columns == 0).any():
        raise InvalidArrivalRecords(
            f"a recent arrival of {acs.year} has a weight of 0"
        )
    if replicates:
        columns = np.hstack([columns, acs.replicate_weights[rows]])
    numbers, whole = _decimals(columns)
    totals = [Fraction(total, whole) for total in numbers.sum(axis=0)]
    if any(total <= 0 for total in totals):
        raise InvalidArrivalRecords(
            f"a weight column of {acs.year} must sum above 0 over the "
            "recent arrivals"
        )

    values = _trait_values(rule)
    start = np.searchsorted(rule.age_starts, age[rows], side="right") - 1
    traits = {
        "age": np.array(values["age"])[start],
        "sex": persons["sex"].to_numpy(dtype=object)[rows],
        "citizenship": persons["citizenship"].to_numpy(dtype=object)[rows],
        "years_since_entry": (acs.year - entry[rows]).astype(str),
    }
    people, weights = [], []
    for cell in _cells(rule):
        inside = np.logical_and.reduce(
            [traits[trait] == value for trait, value in cell.parts]
        )
        people.append(int(np.count_nonzero(inside)))
        sums = numbers[inside].sum(axis=0)
        weights.append([Fraction(weight, whole) for weight in sums])
    return _Tally(acs, people, weights, totals, left_out)


def _pooled(
    tallies: list[_Tally], rule: ImmigrationCellRule, chosen: list[int]
) -> list[float]:
    """Combine the years, each by the weight column chosen for it."""
    picked = list(zip(tallies, chosen, strict=True))
    if rule.pooling is Pooling.EQUAL_YEARS:
        tables = [tally.shares() for tally in tallies]
        whole = len(picked)
    else:
        tables = [tally.weights for tally in tallies]
        whole = sum(tally.totals[column] for tally, column in picked)
    return [
        _rounded(
            sum(row[column] for row, column in zip(cell, chosen, strict=True))
            / whole
        )
        for cell in zip(*tables, strict=True)
    ]


def _variance(shares: list[Fraction], design: ReplicateDesign) -> Fraction:
    """Scale the sum of squared differences from the first share."""
    squares = sum((share - shares[0]) ** 2 for share in shares[1:])
    return _decimal(design.factor) * squares


def _support(
    tally: _Tally, cells: list[_Cell]
) -> list[tuple[str, int, int, Fraction, Fraction]]:
    """Give each cell's people, and exact share and variance in one year."""
    return [
        (
            cell.name,
            tally.acs.year,
            people,
            shares[0],
            _variance(shares, tally.acs.design),
        )
        for cell, people, shares in zip(
            cells, tally.people, tally.shares(), strict=True
        )
    ]


def _support_frame(rows: list[tuple]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            (cell, year, people, _rounded(share), _rounded(variance))
            for cell, year, people, share, variance in rows
        ],
        columns=["cell", "year", "people", "share", "variance"],
    )


def _left_out_frame(rows: list[tuple]) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=["year", "reason", "people", "weight"])


def _why_not(
    rows: list[tuple[str, int, int, Fraction, Fraction]],
    repeats: list[float],
    measure: str,
    rule: ImmigrationCellRule,
) -> str | None:
    """Name the first reason to set a cell aside, or None if it's eligible."""
    if any(people < rule.minimum_people for _, _, people, _, _ in rows):
        return "too_few_people"
    limit = _decimal(rule.maximum_relative_error)
    if any(
        variance > (limit * share) ** 2 for _, _, _, share, variance in rows
    ):
        return "too_imprecise"
    if any(variance == 0 for *_, variance in rows):
        return "no_spread"
    if measure == "log_ratio" and any(value <= 0 for value in repeats):
        return "nonpositive_repeat"
    return None


def _checked_donors(donors: object) -> list[AcsYear]:
    """Return the donor years in order, or refuse them unread."""
    if (
        type(donors) not in (list, tuple)
        or not donors
        or not all(type(acs) is AcsYear for acs in donors)
    ):
        raise InvalidDonorYears("supply a tuple of at least one AcsYear")
    ordered = sorted(donors, key=lambda acs: acs.year)
    for acs in ordered:
        if acs.year in ACS_HOLDOUT_YEARS:
            raise HoldoutReadRefused(f"{acs.year} is held out, not a donor")
    if any(a.year == b.year for a, b in pairwise(ordered)):
        raise InvalidDonorYears("supply each donor year once")
    designs = [acs.design for acs in ordered]
    if any(
        (design.factor, design.source)
        != (designs[0].factor, designs[0].source)
        for design in designs
    ):
        raise InvalidDonorYears(
            "the donor years' designs differ in factor or source"
        )
    return ordered


def _checked_seeds(seeds: object) -> tuple[int, ...]:
    chosen = tuple(
        _whole(seed, 0, "a seed") for seed in _sequence(seeds, "seeds")
    )
    if len(chosen) < 2 or len(set(chosen)) != len(chosen):
        raise InvalidImmigrationCellRule("supply two or more different seeds")
    return chosen


def _check_ages(age_rule: object) -> None:
    """Refuse ages that no run can bring in."""
    if type(age_rule) is not AttainedAgeRule:
        raise InvalidAttainedAgeRule("supply an AttainedAgeRule")
    if (age_rule.month, age_rule.day) != (12, 31) or age_rule.older_share > 0:
        raise InvalidImmigrationCellRule(
            "ages are those of 31 December before the survey year"
        )


def plan_cells(
    donors: tuple[AcsYear, ...],
    rule: ImmigrationCellRule,
    *,
    age_rule: AttainedAgeRule,
    seeds: tuple[int, ...],
) -> CellPlan:
    """Fix the cells, their shares and their eligibility from the donors.

    Record the plan's ``sha256`` before anybody reads the later year.
    """
    if type(rule) is not ImmigrationCellRule:
        raise InvalidImmigrationCellRule("supply an ImmigrationCellRule")
    _check_ages(age_rule)
    seeds = _checked_seeds(seeds)
    donors = _checked_donors(donors)
    files = [(acs, _checked_persons(acs)) for acs in donors]
    first = [
        _tally(acs, persons, rule, age_rule, seeds[0], replicates=True)
        for acs, persons in files
    ]

    main = [0] * len(first)
    repeats = [("run", 0, _pooled(first, rule, main))]
    for place, acs in enumerate(donors):
        for column in range(1, acs.design.count + 1):
            chosen = [*main[:place], column, *main[place + 1 :]]
            number = len(repeats) - 1
            repeats.append(("design", number, _pooled(first, rule, chosen)))
    for number, seed in enumerate(seeds[1:]):
        again = [
            _tally(acs, persons, rule, age_rule, seed, replicates=False)
            for acs, persons in files
        ]
        repeats.append(("seed", number, _pooled(again, rule, main)))

    cells = _cells(rule)
    support = [_support(tally, cells) for tally in first]
    measures = [
        "difference" if cell.name in rule.difference_cells else "log_ratio"
        for cell in cells
    ]
    aside = dict(rule.set_aside)
    reasons = [
        aside.get(cell.name)
        or _why_not(
            [year[place] for year in support],
            [values[place] for _, _, values in repeats],
            measures[place],
            rule,
        )
        for place, cell in enumerate(cells)
    ]
    plan = CellPlan(
        donor_years=tuple(acs.year for acs in donors),
        rule=rule,
        age_rule=age_rule,
        seeds=seeds,
        cells=pd.DataFrame(
            {
                "cell": [cell.name for cell in cells],
                "family": [cell.family for cell in cells],
                "source_class": "survey",
                "measure": measures,
                "reference": math.nan,
                "reference_variance": math.nan,
                "eligible": [reason is None for reason in reasons],
                "reason": pd.Series(reasons, dtype=object),
            }
        ),
        values=pd.DataFrame(
            [
                (cell.name, source, number, values[place])
                for place, cell in enumerate(cells)
                for source, number, values in repeats
            ],
            columns=["cell", "source", "repeat", "value"],
        ),
        donor_design=replace(
            donors[0].design, count=sum(acs.design.count for acs in donors)
        ),
        support=_support_frame([row for year in support for row in year]),
        left_out=_left_out_frame(
            [row for tally in first for row in tally.left_out]
        ),
        sha256="",
    )
    return replace(plan, sha256=_digest(plan))


def _plain(value: object) -> object:
    """Turn a plan's content into JSON that keeps every bit of a float."""
    if isinstance(value, pd.DataFrame):
        rows = value.itertuples(index=False, name=None)
        return {
            "columns": _plain(list(value.columns)),
            "rows": [_plain(row) for row in rows],
        }
    if is_dataclass(value):
        return {
            field.name: _plain(getattr(value, field.name))
            for field in fields(value)
        }
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, str):
        return value
    if value is None or value is pd.NA:
        return None
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, Integral):
        return int(value)
    if isinstance(value, Real):
        return None if math.isnan(value) else float(value).hex()
    raise TypeError(f"no plan holds a {type(value).__name__}")


def _digest(plan: CellPlan) -> str:
    """Hash every field but the hash itself, as canonical JSON."""
    content = _plain(plan)
    del content["sha256"]
    text = json.dumps(content, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def _check_recorded(plan: object, recorded_sha256: object) -> None:
    if type(plan) is not CellPlan:
        raise PlanNotRecorded("supply the plan that plan_cells returned")
    try:
        found = _digest(plan)
    except (AttributeError, TypeError, ValueError) as exc:
        raise PlanNotRecorded("this plan's content was replaced") from exc
    # A missing value has no truth value to compare by.
    if not all(
        isinstance(digest, str) and digest == found
        for digest in (recorded_sha256, plan.sha256)
    ):
        raise PlanNotRecorded(f"the recorded hash is not this plan's, {found}")


def _check_holdout(plan: CellPlan, year: int, lock: object) -> None:
    """Keep a held-out year shut without this gate's lock and frozen rules."""
    if lock is not None and type(lock) is not ScoringLock:
        raise HoldoutReadRefused("supply a ScoringLock")
    if year not in ACS_HOLDOUT_YEARS:
        return
    if lock is None:
        raise HoldoutReadRefused(f"{year} needs a scoring lock")
    if lock.gate != GATE or GATE not in ACS_HOLDOUT_GATES[year]:
        raise HoldoutReadRefused(f"{lock.gate} cannot open {year} here")
    plan.rule.source.require_frozen(HoldoutReadRefused, "the cell rule")
    plan.age_rule.source.require_frozen(HoldoutReadRefused, "the age rule")


def add_later_year(
    plan: CellPlan,
    later: AcsYear,
    *,
    recorded_sha256: str,
    lock: ScoringLock | None = None,
) -> ImmigrationCells:
    """Fill the references of a recorded plan from one later survey year.

    A cell keeps its eligibility and measure, whatever the later year shows,
    even a share of 0. ``reference_variance`` is in squared shares.
    """
    _check_recorded(plan, recorded_sha256)
    if type(later) is not AcsYear:
        raise InvalidDonorYears("supply the later year as an AcsYear")
    _check_holdout(plan, later.year, lock)
    if later.year <= plan.donor_years[-1]:
        raise InvalidDonorYears("the later year must follow every donor year")
    persons = _checked_persons(later)
    first, *others = (
        _tally(
            later,
            persons,
            plan.rule,
            plan.age_rule,
            seed,
            replicates=seed == plan.seeds[0],
        )
        for seed in plan.seeds
    )
    cells = _cells(plan.rule)
    added = _support_frame(_support(first, cells))
    draws = [
        (seed, [_rounded(shares[0]) for shares in tally.shares()])
        for seed, tally in zip(plan.seeds[1:], others, strict=True)
    ]
    return ImmigrationCells(
        plan_sha256=plan.sha256,
        later_year=later.year,
        cells=plan.cells.assign(
            reference=added["share"].to_numpy(),
            reference_variance=added["variance"].to_numpy(),
        ),
        values=plan.values.copy(),
        donor_design=plan.donor_design,
        support=pd.concat([plan.support, added], ignore_index=True),
        left_out=pd.concat(
            [plan.left_out, _left_out_frame(first.left_out)],
            ignore_index=True,
        ),
        later_draws=pd.DataFrame(
            [
                (cell.name, seed, shares[place])
                for place, cell in enumerate(cells)
                for seed, shares in draws
            ],
            columns=["cell", "seed", "share"],
        ),
    )
