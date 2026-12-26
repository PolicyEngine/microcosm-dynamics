"""Disabled-worker awards for insured people only.

:func:`populace_dynamics.engine.di_entitlement.apply_di_entitlement` can
award a disabled worker's benefit to anybody from 18 to full retirement age
(FRA), insured or not.  The step here asks first and awards to the insured
only.  People whose status nobody can settle get no award and are counted
apart.

* :func:`apply_insured_di_entitlement` fits ``PeriodModules.disability``.
  Recoveries, conversions at FRA and everybody's draw stay as they are.
  Nobody on the rolls is asked: a benefit ends with death, FRA or the
  disability (42 U.S.C. 423(a)(1)), not with insured status.
* :func:`award_counts` adds up everybody at risk, by status, reason and age.
* :func:`expected_awards` shows, year by year, the expected awards over
  everybody at risk and over the insured.
* :func:`missed_by_december` counts whom the rule for the month misses.
* :func:`rates_per_insured` turns a table of awards, and the insured shares
  where the table counts everybody, into rates per insured person.

**The month.**  Whoever is awarded a benefit in a year must be insured in
December of the year before: the rule :data:`INSURED_IN_DECEMBER_BEFORE`,
which stands on each table.  The model draws the year of an award and not
its month.  By law a waiting period of five whole months mostly comes first,
and it begins only once the person is insured (42 U.S.C. 423(c)(2)).

**The step scales nothing.**  Today's rates count awards against insured and
uninsured people alike, and the project has no rate per insured person and
no insured share.  With today's rates, total awards therefore fall short by
what :func:`expected_awards` shows.  A caller who has a source for both can
use :func:`rates_per_insured`.

**Newcomers come first.**  Whom
:func:`populace_dynamics.engine.entrant_domains.outside_process` puts outside
``"disability"`` isn't asked and gets no award, whatever their record says.
"""

from __future__ import annotations

import functools
import math
import operator
from collections.abc import Callable, Mapping, MutableMapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from enum import Enum
from fractions import Fraction
from numbers import Integral, Rational, Real
from typing import Any

import numpy as np
import pandas as pd

from populace_dynamics.engine.di_entitlement import (
    DI_STATE_COLUMNS,
    FraSchedule,
    apply_di_entitlement,
    fra_attainment_year,
)
from populace_dynamics.engine.di_entitlement_rates import (
    INCIDENCE_BANDS,
    SEXES,
    DIEntitlementRates,
)
from populace_dynamics.engine.entrant_domains import (
    _check_person_ids,
    outside_process,
)
from populace_dynamics.engine.loop import PeriodContext
from populace_dynamics.track_b.insured_status import InsuredTest

__all__ = [
    "Answer",
    "AwardTable",
    "Base",
    "COUNT_COLUMNS",
    "EXPECTED_COLUMNS",
    "INSURED_IN_DECEMBER_BEFORE",
    "InsuredAwardError",
    "InsuredShares",
    "Kind",
    "MISSED_COLUMNS",
    "STATUS_LOG_COLUMNS",
    "Status",
    "Unit",
    "apply_insured_di_entitlement",
    "award_counts",
    "expected_awards",
    "missed_by_december",
    "rates_per_insured",
    "todays_table",
]

#: The rule for the month in which an awarded person must be insured.
INSURED_IN_DECEMBER_BEFORE = "insured_in_december_before"

#: The ages, at the year's start, that have award rates: 18 to 69.
FIRST_AGE, LAST_AGE = INCIDENCE_BANDS[0][0], INCIDENCE_BANDS[-1][1]

STATUS_LOG_COLUMNS = (
    "person_id",
    "sex",
    "start_age",
    "weight",
    "rule",
    "status",
    "reason",
    "decided_despite_unknowns",
    "incidence_basis",
    "chance",
    "awarded",
)
#: The columns of :func:`award_counts` and their types.
COUNT_COLUMNS = {
    "year": "int64",
    "rule": "str",
    "status": "str",
    "reason": "str",
    "start_age": "Int64",
    "people": "int64",
    "weight": "float64",
    "expected_awards": "float64",
    "awards": "int64",
    "awards_weighted": "float64",
}
#: The columns of :func:`expected_awards` and their types.
EXPECTED_COLUMNS = {
    "year": "int64",
    "rule": "str",
    "incidence_basis": "str",
    "everybody": "float64",
    "insured": "float64",
    "not_insured": "float64",
    "unsettled": "float64",
    "outside_model": "float64",
}
#: The columns of :func:`missed_by_december` and their types.
MISSED_COLUMNS = {
    "year": "int64",
    "rule": "str",
    "in_another_month": "str",
    "people": "int64",
    "weight": "float64",
    "expected_awards": "float64",
}


class InsuredAwardError(ValueError):
    """A refusal with a name: ``code`` says which."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code


# --- rates ----------------------------------------------------------------


class Unit(Enum):
    """How many people a number in a table counts against."""

    PER_PERSON = 1
    PERCENT = 100
    PER_1000 = 1_000
    PER_100000 = 100_000


class Kind(Enum):
    """A chance within the year, or awards per person-year at risk."""

    CHANCE = "chance"
    YEARLY_RATE = "yearly_rate"


class Base(Enum):
    """Whom a table of awards counts: people without the benefit."""

    NOT_ON_ROLLS = "not_on_rolls"
    INSURED_NOT_ON_ROLLS = "insured_not_on_rolls"


Cells = Mapping[tuple[str, int, int], float]
"""``(sex, first_age, last_age)`` to a number; ages at the year's start."""


def _keep(table: AwardTable | InsuredShares, **types: type) -> None:
    """Refuse a field that only looks right, and keep a copy of the cells."""
    for name, expected in {"cells": Mapping, "source": str, **types}.items():
        if not isinstance(getattr(table, name), expected):
            raise InsuredAwardError(
                "BAD_LABEL", f"{name} must be of type {expected.__name__}"
            )
    if not table.source.strip():
        raise InsuredAwardError("SOURCE_MISSING", "the table names no source")
    object.__setattr__(table, "cells", dict(table.cells))


@dataclass(frozen=True)
class AwardTable:
    """Awards by sex and age, with what the numbers mean and their source."""

    cells: Cells
    unit: Unit
    kind: Kind
    base: Base
    source: str

    def __post_init__(self) -> None:
        _keep(self, unit=Unit, kind=Kind, base=Base)


@dataclass(frozen=True)
class InsuredShares:
    """The insured among people not on the rolls, by sex and age."""

    cells: Cells
    unit: Unit
    source: str

    def __post_init__(self) -> None:
        _keep(self, unit=Unit)


def _is_whole(value: Any) -> bool:
    return isinstance(value, Integral) and not isinstance(
        value, (bool, np.timedelta64)
    )


def _is_amount(value: Any) -> bool:
    """A finite number of at least zero: no Boolean and no length of time."""
    return (
        isinstance(value, Real)
        and not isinstance(value, (bool, np.timedelta64))
        and math.isfinite(value)
        and value >= 0
    )


def _exact(value: Real) -> Fraction:
    """The number itself; a float counts as the decimal that it prints."""
    if isinstance(value, Rational):
        return Fraction(
            operator.index(value.numerator), operator.index(value.denominator)
        )
    return Fraction(str(value))


def _cell(cell: Any) -> tuple[int, int, int]:
    """A cell's place in the arrays: the sex's row, first and last age."""
    match cell:
        case (str() as sex, first, last) if (
            sex in SEXES
            and _is_whole(first)
            and _is_whole(last)
            and 0 <= first <= last
        ):
            return (
                SEXES.index(sex),
                operator.index(first),
                operator.index(last),
            )
    raise InsuredAwardError(
        "BAD_CELL", f"{cell!r} isn't (sex, first age, last age)"
    )


def _by_age(
    table: AwardTable | InsuredShares, min_age: int, above_one: str
) -> dict[tuple[int, int], Fraction]:
    """The number per person at each sex and age from ``min_age`` to 69.

    ``above_one`` is the refusal for a cell of more than 1 per person.  Each
    check goes over all cells before the next one starts, so the order of the
    cells doesn't choose the refusal.
    """
    cells = [(*_cell(cell), value) for cell, value in table.cells.items()]
    if bad := sum(not _is_amount(value) for *_, value in cells):
        raise InsuredAwardError(
            "BAD_NUMBER", f"{bad} cell(s) hold no finite number of 0 or more"
        )
    cells = sorted(
        (sex, first, last, _exact(value) / table.unit.value)
        for sex, first, last, value in cells
    )
    out: dict[tuple[int, int], Fraction] = {}
    for sex, first, last, number in cells:
        if number > 1:
            raise InsuredAwardError(
                above_one,
                f"{SEXES[sex]}, {first} to {last}: {float(number):g} per "
                "person",
            )
    for sex, first, last, number in cells:
        for age in range(max(first, min_age), min(last, LAST_AGE) + 1):
            if (sex, age) in out:
                raise InsuredAwardError(
                    "CELL_OVERLAP", f"two cells for {SEXES[sex]} at age {age}"
                )
            out[sex, age] = number
    for sex, name in enumerate(SEXES):
        for age in range(min_age, LAST_AGE + 1):
            if (sex, age) not in out:
                raise InsuredAwardError(
                    "CELL_MISSING", f"no cell for {name} at age {age}"
                )
    return out


def todays_table(rates: DIEntitlementRates) -> AwardTable:
    """Today's chances of an award, for everybody without the benefit."""
    if rates.spec.incidence_basis == "per_insured":
        raise InsuredAwardError(
            "RATES_PER_INSURED", "these rates count insured people already"
        )
    return AwardTable(
        cells={
            (sex, age, age): float(rates.incidence[index, age])
            for index, sex in enumerate(SEXES)
            for age in range(FIRST_AGE, LAST_AGE + 1)
        },
        unit=Unit.PER_PERSON,
        kind=Kind.CHANCE,
        base=Base.NOT_ON_ROLLS,
        source=(
            f"DIEntitlementRates.incidence, fit year {rates.spec.fit_year}, "
            f"{rates.spec.incidence_basis}"
        ),
    )


def rates_per_insured(
    rates: DIEntitlementRates,
    awards: AwardTable,
    shares: InsuredShares | None = None,
) -> DIEntitlementRates:
    """``rates`` with a yearly chance of an award per insured person.

    Awards per person not on the rolls, divided by the insured share of those
    people, are awards per insured person.  A yearly rate ``m`` is divided
    first and then becomes the chance ``1 - exp(-m)``: the share applies to
    awards per person-year, not to the chance.
    """
    if not isinstance(awards, AwardTable) or not isinstance(
        shares, InsuredShares | None
    ):
        raise InsuredAwardError(
            "BAD_LABEL", "awards need an AwardTable, shares an InsuredShares"
        )
    if awards.base is Base.NOT_ON_ROLLS and shares is None:
        raise InsuredAwardError(
            "SHARES_MISSING", "awards among everybody need insured shares"
        )
    if awards.base is Base.INSURED_NOT_ON_ROLLS and shares is not None:
        raise InsuredAwardError(
            "SHARES_NOT_WANTED", "the awards count insured people already"
        )
    min_age = int(rates.spec.min_award_age)
    yearly = awards.kind is Kind.YEARLY_RATE
    numbers = _by_age(
        awards, min_age, "RATE_ABOVE_ONE" if yearly else "CHANCE_ABOVE_ONE"
    )
    if shares is not None:
        share = _by_age(shares, min_age, "SHARE_OUT_OF_RANGE")
        if any(number and not share[at] for at, number in numbers.items()):
            raise InsuredAwardError(
                "SHARE_OUT_OF_RANGE", "awards where nobody is insured"
            )
        numbers = {
            at: number / share[at] if number else number
            for at, number in numbers.items()
        }
    if not yearly and max(numbers.values()) > 1:
        raise InsuredAwardError(
            "CHANCE_ABOVE_ONE",
            f"the shares lift a chance to {float(max(numbers.values())):g}",
        )
    incidence = np.zeros_like(rates.incidence)
    for at, number in numbers.items():
        chance = float(number)
        incidence[at] = -math.expm1(-chance) if yearly else chance
    origin = {
        "awards": {
            "unit": awards.unit.name.lower(),
            "kind": awards.kind.value,
            "base": awards.base.value,
            "source": awards.source,
        },
        "shares": (
            None
            if shares is None
            else {"unit": shares.unit.name.lower(), "source": shares.source}
        ),
    }
    return replace(
        rates,
        spec=replace(rates.spec, incidence_basis="per_insured"),
        incidence=incidence,
        diagnostics={**rates.diagnostics, "incidence": origin},
    )


# --- insured status -------------------------------------------------------


class Status(Enum):
    INSURED = "insured"
    NOT_INSURED = "not_insured"
    UNSETTLED = "unsettled"
    OUTSIDE_MODEL = "outside_model"


@dataclass(frozen=True)
class Answer:
    """One person's insured status in one month.

    ``reason`` names why the status is unsettled, and is empty otherwise.
    ``decided_despite_unknowns`` is true if a yes or a no stands although
    something about the person is unknown.  ``OUTSIDE_MODEL`` is the step's
    own word for people whom it doesn't ask about.
    """

    status: Status
    reason: str
    decided_despite_unknowns: bool


Insured = Callable[[int, InsuredTest, date], Answer]
"""``insured(person_id, test, month)``: the status in the month that begins
on the date ``month``."""


def _is_answer(answer: Any) -> bool:
    return (
        isinstance(answer, Answer)
        and answer.status
        in (Status.INSURED, Status.NOT_INSURED, Status.UNSETTLED)
        and isinstance(answer.reason, str)
        and (
            bool(answer.reason.strip())
            if answer.status is Status.UNSETTLED
            else answer.reason == ""
        )
        and isinstance(answer.decided_despite_unknowns, (bool, np.bool_))
    )


def _ask(insured: Insured, people: Sequence[int], month: date) -> list[Answer]:
    """Ask once about each person, by the disability test."""
    answers = [
        insured(operator.index(person), InsuredTest.DISABILITY, month)
        for person in people
    ]
    if bad := sum(not _is_answer(answer) for answer in answers):
        raise InsuredAwardError(
            "BAD_ANSWER",
            f"{bad} answer(s) for {month} aren't an Answer that says insured, "
            "not insured, or unsettled with a reason",
        )
    return answers


def _december_before(year: int) -> date:
    """The month of the rule :data:`INSURED_IN_DECEMBER_BEFORE`."""
    return date(year - 1, 12, 1)


def _other_months(year: int) -> tuple[date, ...]:
    """The other months in which the law could want the person insured.

    A benefit that starts in ``year`` follows a waiting period of five whole
    months (42 U.S.C. 423(c)(2)), which begins from August of the year before
    to July.  Quarters of coverage count by the quarter (423(c)(1)), so one
    month stands for its quarter, and December for October and November.
    """
    return (
        date(year - 1, 8, 1),
        date(year, 1, 1),
        date(year, 4, 1),
        date(year, 7, 1),
    )


# --- the step -------------------------------------------------------------


def _year(year: Any) -> int:
    if not _is_whole(year):
        raise InsuredAwardError("BAD_YEAR", f"{year!r} is no whole year")
    return operator.index(year)


def _weights(frame: pd.DataFrame, column: str | None) -> np.ndarray:
    if column is None:
        return np.ones(len(frame))
    if column not in frame:
        raise InsuredAwardError(
            "WEIGHT_COLUMN_MISSING", f"the frame has no column {column!r}"
        )
    weights = list(frame[column])
    if bad := sum(not _is_amount(weight) for weight in weights):
        raise InsuredAwardError(
            "BAD_NUMBER",
            f"{bad} weight(s) in {column!r} are no finite number of 0 or more",
        )
    return np.array(weights, dtype=np.float64)


def _at_risk(
    frame: pd.DataFrame,
    year: int,
    rates: DIEntitlementRates,
    fra_schedule: FraSchedule,
) -> np.ndarray:
    """Positions of the people who could be awarded a benefit in ``year``."""
    if frame.empty:
        return np.empty(0, dtype=np.int64)
    birth_year = frame["birth_year"].to_numpy(dtype=np.int64)
    fra_year = fra_attainment_year(
        birth_year,
        fra_schedule,
        birth_month=(
            frame["birth_month"].to_numpy(dtype=np.int64)
            if "birth_month" in frame
            else None
        ),
        assumed_birth_month=rates.spec.assumed_birth_month,
    )
    return np.flatnonzero(
        (frame["di_event"] == "none").to_numpy(dtype=bool)
        & frame["di_conversion_year"].isna().to_numpy(dtype=bool)
        & (year - 1 - birth_year >= rates.spec.min_award_age)
        & (year < fra_year)
    )


def apply_insured_di_entitlement(
    frame: pd.DataFrame,
    context: PeriodContext,
    rng: np.random.Generator,
    *,
    rates: DIEntitlementRates,
    fra_schedule: FraSchedule,
    insured: Insured,
    weight_column: str | None,
    status_log: MutableMapping[int, pd.DataFrame],
    outside_log: MutableMapping[int, pd.DataFrame] | None,
) -> pd.DataFrame:
    """The disability step, with awards to insured people only.

    ``insured(person_id, test, month)`` gives the :class:`Answer` for a
    person at risk.  It's asked once about each of them, whatever the draw,
    because the counts need it: by :attr:`InsuredTest.DISABILITY
    <populace_dynamics.track_b.insured_status.InsuredTest.DISABILITY>`, for
    December of the year before.  The step can't see what stands behind an
    answer.  Above all, ``insured`` must know the earlier disability period
    of somebody with a ``di_recovery_year``: quarters in it without coverage
    leave the 40 (42 U.S.C. 423(c)(1)).

    People outside the disability model aren't asked about: they have the
    status ``OUTSIDE_MODEL``, and ``outside_log`` gets them too, as
    :func:`apply_di_entitlement` writes it, with the column ``weight``.
    Without that log a year with such a person stops there.

    ``rates`` are used as they are, on either basis.  ``weight_column`` names
    the people's weights; ``None`` counts them equally.  ``status_log[year]``
    gets a row for each person at risk (:data:`STATUS_LOG_COLUMNS`), where
    ``chance`` is the one that ``rates`` give to that sex and age, whatever
    the status.  A year that has a log already is refused.  A refused call
    writes to neither log, so it can be made again.
    """
    if context.rng_registry is None:
        raise InsuredAwardError(
            "NO_PERSON_STREAMS",
            "without context.rng_registry a draw depends on the row",
        )
    year = _year(context.year)
    if status_log is None:
        raise InsuredAwardError(
            "STATUS_LOG_MISSING", "nobody would see who was left out"
        )
    if year in status_log:
        raise InsuredAwardError("YEAR_TWICE", f"{year} has a log already")
    weight = _weights(frame, weight_column)
    # Asked once for each birth year, so both calls below hear the same.
    fra_schedule = functools.cache(
        getattr(fra_schedule, "fra_months", fra_schedule)
    )
    # Kept apart until the end: the engine adds rows to a year's log, so a
    # call that is refused below and made again would count people twice.
    newcomers = None if outside_log is None else dict(outside_log)
    out = apply_di_entitlement(
        frame,
        context,
        rng,
        rates=replace(rates, incidence=np.zeros_like(rates.incidence)),
        fra_schedule=fra_schedule,
        outside_log=newcomers,
    )
    rows = _at_risk(out, year, rates, fra_schedule)
    people = out.iloc[rows]
    # Taken before anybody is asked, in case the asking changes the frame.
    before = frame.iloc[rows].copy()
    outside = outside_process(people, "disability")
    asked = iter(
        _ask(
            insured,
            people["person_id"][~outside].tolist(),
            _december_before(year),
        )
    )
    answers = [
        Answer(Status.OUTSIDE_MODEL, "", False) if out_of_it else next(asked)
        for out_of_it in outside
    ]

    awardable = np.array(
        [answer.status is Status.INSURED for answer in answers], dtype=bool
    )
    awarded = np.zeros(len(rows), dtype=bool)
    if awardable.any():
        drawn = apply_di_entitlement(
            before[awardable],
            context,
            rng,
            rates=rates,
            fra_schedule=fra_schedule,
        )
        for column in DI_STATE_COLUMNS:
            values = out[column].array.copy()
            values[rows[awardable]] = drawn[column].array
            out[column] = values
        awarded[awardable] = (drawn["di_event"] == "award").to_numpy()

    start_age = year - 1 - people["birth_year"].to_numpy(dtype=np.int64)
    sex = people["sex"].astype(str)
    log = pd.DataFrame(
        {
            "person_id": people["person_id"].to_numpy(),
            "sex": sex.to_numpy(),
            "start_age": start_age,
            "weight": weight[rows],
            "rule": INSURED_IN_DECEMBER_BEFORE,
            "status": [a.status.value for a in answers],
            "reason": [a.reason for a in answers],
            "decided_despite_unknowns": [
                a.decided_despite_unknowns for a in answers
            ],
            "incidence_basis": rates.spec.incidence_basis,
            "chance": rates.incidence_probability(
                start_age, [SEXES.index(s) for s in sex]
            ),
            "awarded": awarded,
        },
        columns=list(STATUS_LOG_COLUMNS),
    )
    if outside_log is not None:
        outside_log[year] = newcomers[year]
    status_log[year] = log
    return out


# --- the tables -----------------------------------------------------------


def _logs(
    status_log: Mapping[int, pd.DataFrame],
) -> list[tuple[int, pd.DataFrame]]:
    """The years in order, each log checked for gaps and misfit values."""
    known = {status.value for status in Status}
    logs = []
    for key, log in status_log.items():
        year = _year(key)
        if not isinstance(log, pd.DataFrame):
            raise InsuredAwardError("BAD_LOG", f"{year}: no table")
        if missing := set(STATUS_LOG_COLUMNS) - set(log.columns):
            raise InsuredAwardError(
                "BAD_LOG", f"{year}: no column {sorted(missing)}"
            )
        if twice := int(log.columns.duplicated().sum()):
            raise InsuredAwardError(
                "BAD_LOG", f"{year}: {twice} column(s) stand there twice"
            )
        # An empty reason, for one, comes back from a file as a gap.
        gaps = int(log[list(STATUS_LOG_COLUMNS)].isna().any(axis=1).sum())
        named = log["status"].isin(known) & log["rule"].isin(
            [INSURED_IN_DECEMBER_BEFORE]
        )
        unknown = int((~named).sum())
        unfit = sum(
            not (
                _is_whole(age)
                and _is_amount(weight)
                and _is_amount(chance)
                and chance <= 1
                and isinstance(awarded, (bool, np.bool_))
                and isinstance(reason, str)
                and isinstance(basis, str)
            )
            for age, weight, chance, awarded, reason, basis in zip(
                log["start_age"],
                log["weight"],
                log["chance"],
                log["awarded"],
                log["reason"],
                log["incidence_basis"],
                strict=True,
            )
        )
        if gaps or unknown or unfit:
            raise InsuredAwardError(
                "BAD_LOG",
                f"{year}: {gaps} row(s) with a gap, {unknown} with another "
                f"status or rule, {unfit} with an age, weight, chance, "
                "award, reason or basis that doesn't fit",
            )
        _check_person_ids(log["person_id"], f"the log of {year}")
        logs.append((year, log))
    return sorted(logs, key=lambda item: item[0])


def _expected(rows: pd.DataFrame) -> float:
    """Weight times chance, added up without regard to the order of rows."""
    return math.fsum(rows["weight"] * rows["chance"])


def _table(rows: list[tuple], columns: Mapping[str, str]) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=list(columns)).astype(dict(columns))


def award_counts(status_log: Mapping[int, pd.DataFrame]) -> pd.DataFrame:
    """People at risk and their awards, by year, status, reason and age.

    ``expected_awards`` is weight times chance, so on the rows of people
    without the status ``insured`` it says what their status costs.  A status
    that nobody has in a year keeps a row of zeros, without a ``start_age``.
    """
    counts = []
    for year, log in _logs(status_log):
        for status in Status:
            group = log[log["status"] == status.value]
            cells = sorted(
                set(zip(group["reason"], group["start_age"], strict=True))
            )
            for reason, age in cells or [("", pd.NA)]:
                rows = group[
                    (group["reason"] == reason) & (group["start_age"] == age)
                ]
                awarded = rows[rows["awarded"].astype(bool)]
                counts.append(
                    (
                        year,
                        INSURED_IN_DECEMBER_BEFORE,
                        status.value,
                        reason,
                        age,
                        len(rows),
                        math.fsum(rows["weight"]),
                        _expected(rows),
                        len(awarded),
                        math.fsum(awarded["weight"]),
                    )
                )
    return _table(counts, COUNT_COLUMNS)


def expected_awards(status_log: Mapping[int, pd.DataFrame]) -> pd.DataFrame:
    """Expected awards over everybody at risk and over the insured, by year.

    ``everybody`` is the sum of the four columns after it.  Only ``insured``
    can become awards, so ``everybody`` less ``insured`` is the gap.
    ``incidence_basis`` says whom the rates count.  On the basis
    ``per_population_non_entitled``, ``everybody`` less ``outside_model`` is
    what the step without the insured-status rule expects.  A year without
    anybody at risk has zeros and no basis.
    """
    table = []
    for year, log in _logs(status_log):
        basis = sorted(set(log["incidence_basis"]))
        if len(basis) > 1:
            raise InsuredAwardError("BAD_LOG", f"{year}: rates on two bases")
        table.append(
            (
                year,
                INSURED_IN_DECEMBER_BEFORE,
                basis[0] if basis else "",
                _expected(log),
                *(
                    _expected(log[log["status"] == status.value])
                    for status in Status
                ),
            )
        )
    return _table(table, EXPECTED_COLUMNS)


def missed_by_december(
    status_log: Mapping[int, pd.DataFrame], insured: Insured
) -> pd.DataFrame:
    """Whom the rule :data:`INSURED_IN_DECEMBER_BEFORE` misses, by year.

    The rows split the people with the status ``not_insured`` by what
    ``insured`` says about the other months in which their waiting period
    could begin, from August of the year before to July.  ``insured``: a yes
    in one of them, so the law could give the award and the rule doesn't.
    ``unsettled``: no yes, but a month that nobody can settle.
    ``not_insured``: a no in each.  ``expected_awards`` is weight times the
    chance for the whole year, so it's the most that the rule can cost.

    Ask when the pay of the log's last year is known.  The count leaves out
    benefits without a waiting period (423(a)(1)), which can start up to
    December.
    """
    table = []
    for year, log in _logs(status_log):
        people = log[log["status"] == Status.NOT_INSURED.value]
        months = [
            _ask(insured, people["person_id"].tolist(), month)
            for month in _other_months(year)
        ]
        found = np.array(
            [
                next(
                    status.value
                    for status in (
                        Status.INSURED,
                        Status.UNSETTLED,
                        Status.NOT_INSURED,
                    )
                    if any(answer.status is status for answer in answers)
                )
                for answers in zip(*months, strict=True)
            ],
            dtype=object,
        )
        for status in (Status.INSURED, Status.UNSETTLED, Status.NOT_INSURED):
            rows = people[found == status.value]
            table.append(
                (
                    year,
                    INSURED_IN_DECEMBER_BEFORE,
                    status.value,
                    len(rows),
                    math.fsum(rows["weight"]),
                    _expected(rows),
                )
            )
    return _table(table, MISSED_COLUMNS)
