"""Disabled-worker awards for insured people only.

:func:`populace_dynamics.engine.di_entitlement.apply_di_entitlement` can
award a disabled worker's benefit to anybody from 18 to full retirement age
(FRA), because its rates count awards against the whole population.  The step
here asks the insured-status rule first and awards to the insured only, at
rates per insured person.  People whom the rule can't settle get no award and
are counted apart.

* :func:`rates_per_insured` turns a table of awards, and the insured shares
  where the table counts everybody, into rates per insured person.  This
  module holds no award rate and no insured share: the caller names a source
  for each table.
* :func:`insured_for_disability` asks
  :func:`populace_dynamics.track_b.insured_status.insured_status` in each
  month that the caller names.  The rule follows 42 U.S.C. 423(c)(1): fully
  insured, with 20 quarters of coverage in the 40 up to the month's, or the
  rules for people under 31 or blind.
* :func:`apply_insured_di_entitlement` fits ``PeriodModules.disability``.
  Recoveries, conversions at FRA and everybody's draw stay as they are.
  Nobody on the rolls is asked: a benefit ends with death, FRA or the
  disability (42 U.S.C. 423(a)(1)), not with insured status.
* :func:`award_counts` adds up everybody at risk, by status, reason and age.

**Newcomers come first.**  Whom
:func:`populace_dynamics.engine.entrant_domains.outside_process` puts outside
``"disability"`` isn't asked and gets no award, whatever their record says.
The rates aren't raised for it, so total awards fall short.

**The months are the caller's choice.**  A waiting period begins only once
the person is insured (42 U.S.C. 423(c)(2)(B)), but the model draws the year
of an award and not its month.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, MutableMapping
from dataclasses import dataclass, replace
from datetime import date
from enum import Enum
from fractions import Fraction
from numbers import Integral, Real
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
    MAX_AGE,
    SEXES,
    DIEntitlementRates,
)
from populace_dynamics.engine.entrant_domains import outside_process
from populace_dynamics.engine.loop import PeriodContext
from populace_dynamics.track_b.insured_status import (
    CoverageYear,
    EarningsProvenance,
    InsuredOutcome,
    InsuredTest,
    Person,
    evaluate_insured_status,
    insured_status,
)

__all__ = [
    "Answer",
    "AwardRecord",
    "AwardTable",
    "Base",
    "COUNT_COLUMNS",
    "InsuredAwardError",
    "InsuredShares",
    "Kind",
    "STATUS_LOG_COLUMNS",
    "Status",
    "Unit",
    "apply_insured_di_entitlement",
    "award_counts",
    "insured_for_disability",
    "rates_per_insured",
    "todays_table",
]

#: The ages, at the year's start, that have award rates: 18 to 69.
FIRST_AGE, LAST_AGE = INCIDENCE_BANDS[0][0], INCIDENCE_BANDS[-1][1]

STATUS_LOG_COLUMNS = (
    "person_id",
    "sex",
    "start_age",
    "weight",
    "status",
    "reason",
    "month",
    "decided_despite_unknowns",
    "chance",
    "awarded",
)
COUNT_COLUMNS = (
    "year",
    "status",
    "reason",
    "start_age",
    "people",
    "weight",
    "expected_awards",
    "awards",
    "awards_weighted",
)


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


def _check_labels(table: AwardTable | InsuredShares, **types: type) -> None:
    """Refuse text or a number that only looks like a label."""
    for name, expected in types.items():
        if not isinstance(getattr(table, name), expected):
            raise TypeError(f"{name} must be of type {expected.__name__}")


@dataclass(frozen=True)
class AwardTable:
    """Awards by sex and age, with what the numbers mean and their source."""

    cells: Cells
    unit: Unit
    kind: Kind
    base: Base
    source: str

    def __post_init__(self) -> None:
        _check_labels(self, unit=Unit, kind=Kind, base=Base, source=str)


@dataclass(frozen=True)
class InsuredShares:
    """The insured among people not on the rolls, by sex and age."""

    cells: Cells
    unit: Unit
    source: str

    def __post_init__(self) -> None:
        _check_labels(self, unit=Unit, source=str)


def _number(value: Any, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, Real):
        raise InsuredAwardError("BAD_NUMBER", f"{what} is {value!r}")
    number = float(value)
    if not math.isfinite(number) or number < 0:
        raise InsuredAwardError("BAD_NUMBER", f"{what} is {value!r}")
    return number


def _cell(cell: Any) -> tuple[int, int, int]:
    """A cell's place in the arrays: the sex's row, first and last age."""
    match cell:
        case (sex, Integral() as first, Integral() as last) if (
            sex in SEXES and 0 <= first <= last
        ):
            return SEXES.index(sex), int(first), int(last)
    raise InsuredAwardError(
        "BAD_CELL", f"{cell!r} isn't (sex, first age, last age)"
    )


def _by_age(
    table: AwardTable | InsuredShares, min_age: int, above_one: str
) -> np.ndarray:
    """Each sex and age's number per person: zero outside the award ages.

    ``above_one`` is the refusal for a cell of more than 1 per person.
    """
    out = np.full((len(SEXES), MAX_AGE + 1), np.nan)
    for cell, value in table.cells.items():
        row, first, last = _cell(cell)
        number = _number(value, f"cell {cell}") / table.unit.value
        if number > 1:
            raise InsuredAwardError(
                above_one, f"cell {cell} is {number:g} per person"
            )
        ages = out[row, max(first, min_age) : min(last, LAST_AGE) + 1]
        if not np.isnan(ages).all():
            raise InsuredAwardError(
                "CELL_OVERLAP", f"cell {cell} repeats an age of another cell"
            )
        ages[:] = number
    out[:, :min_age] = 0.0
    out[:, LAST_AGE + 1 :] = 0.0
    missing = np.argwhere(np.isnan(out))
    if len(missing):
        sex, age = missing[0]
        raise InsuredAwardError(
            "CELL_MISSING", f"no cell for {SEXES[sex]} at age {age}"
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
    incidence = _by_age(
        awards, min_age, "RATE_ABOVE_ONE" if yearly else "CHANCE_ABOVE_ONE"
    )
    if shares is not None:
        share = _by_age(shares, min_age, "SHARE_OUT_OF_RANGE")
        if ((share == 0) & (incidence > 0)).any():
            raise InsuredAwardError(
                "SHARE_OUT_OF_RANGE", "awards where nobody is insured"
            )
        incidence = np.divide(
            incidence, share, out=np.zeros_like(incidence), where=share > 0
        )
    if yearly:
        incidence = -np.expm1(-incidence)
    elif (incidence > 1).any():
        raise InsuredAwardError(
            "CHANCE_ABOVE_ONE",
            f"the shares lift a chance to {incidence.max():g}",
        )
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
class AwardRecord:
    """What the rule needs to know about one person.

    ``years`` holds a row for each calendar year from birth (or 1937) to the
    last month's year.  ``months`` are the first days of the months in which
    the person must be insured for an award.
    """

    person: Person
    years: Mapping[int, CoverageYear]
    months: tuple[date, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "months", tuple(self.months))


@dataclass(frozen=True)
class Answer:
    """One person's status for an award in one year.

    ``OUTSIDE_MODEL`` says that nobody asked the rule, because the award rates
    don't describe the person.

    ``month`` is the first month that is unsettled, or else the first in
    which the person isn't insured.  ``reason`` names why it's unsettled.
    ``decided_despite_unknowns`` is true if the rule says so for any month.
    """

    status: Status
    reason: str
    month: date | None
    decided_despite_unknowns: bool


def _bad_record(person_id: Any, detail: str) -> InsuredAwardError:
    return InsuredAwardError("BAD_RECORD", f"person {person_id!r}: {detail}")


def _ask(person_id: Any, record: AwardRecord, month: date) -> InsuredOutcome:
    """The rule's answer for one month, with the rows up to its year."""
    rows = {y: row for y, row in record.years.items() if y <= month.year}
    return evaluate_insured_status(
        str(person_id),
        Fraction(1),
        lambda: insured_status(
            record.person, rows, month, test=InsuredTest.DISABILITY
        ),
    )


def insured_for_disability(
    person_id: Any, record: AwardRecord | None, year: int
) -> Answer:
    """Whether a person is insured in every month that an award needs.

    One month that the rule refuses to decide leaves the person unsettled,
    whatever the other months say.  The rule's input errors are raised.
    """
    if record is None:
        return Answer(Status.UNSETTLED, "no_record", None, False)
    months = sorted(record.months)
    if not months:
        raise _bad_record(person_id, "no month to ask for")
    if len(set(months)) < len(months):
        raise _bad_record(person_id, "a month is there twice")
    if months[-1].year > year:
        raise _bad_record(person_id, f"{months[-1]} is after {year}")
    if record.person.death_date is not None:
        raise _bad_record(person_id, "a death date, so no award can follow")
    if record.person.disability_onset is not None:
        raise _bad_record(
            person_id, "an onset, but only the months may date it"
        )

    outcomes = [(month, _ask(person_id, record, month)) for month in months]
    refused = [
        (month, outcome.unsupported.reason.value)
        for month, outcome in outcomes
        if outcome.unsupported is not None
    ]
    results = [
        (month, outcome.result)
        for month, outcome in outcomes
        if outcome.result is not None
    ]
    despite = any(result.decided_despite_unknowns for _, result in results)
    if refused:
        month, reason = refused[0]
        return Answer(Status.UNSETTLED, reason, month, despite)
    for month, result in results:
        if not result.disability.insured:
            return Answer(Status.NOT_INSURED, "", month, despite)
    return Answer(Status.INSURED, "", None, despite)


# --- the step -------------------------------------------------------------


def _weights(frame: pd.DataFrame, column: str | None) -> np.ndarray:
    if column is None:
        return np.ones(len(frame))
    return np.array(
        [_number(w, f"a weight in {column!r}") for w in frame[column]],
        dtype=np.float64,
    )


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


def _check_against_frame(
    person_id: Any, record: AwardRecord, birth_year: int, recovered: bool
) -> None:
    person = record.person
    if person.birth_date.year != birth_year:
        raise _bad_record(
            person_id, f"born {person.birth_date}, in the frame {birth_year}"
        )
    if (
        recovered
        and not person.prior_disability_periods
        and person.prior_disability_periods_provenance
        is not EarningsProvenance.UNKNOWN
    ):
        # 42 U.S.C. 423(c)(1) leaves a prior period's quarters without
        # coverage out of the 40, so without the period a yes can turn into
        # a no.
        raise _bad_record(
            person_id, "a recovery, but no prior disability period declared"
        )


def apply_insured_di_entitlement(
    frame: pd.DataFrame,
    context: PeriodContext,
    rng: np.random.Generator,
    *,
    rates: DIEntitlementRates,
    fra_schedule: FraSchedule,
    record_of: Callable[[Any, int], AwardRecord | None],
    weight_column: str | None,
    status_log: MutableMapping[int, pd.DataFrame],
    outside_log: MutableMapping[int, pd.DataFrame] | None,
) -> pd.DataFrame:
    """The disability step, with awards to insured people only.

    ``record_of(person_id, year)`` gives the record of a person at risk, or
    ``None``.  Everybody at risk is asked, whatever the draw, because the
    counts need it.  Only people outside the disability model aren't: they
    have the status ``OUTSIDE_MODEL``, and ``outside_log`` gets them too, as
    :func:`apply_di_entitlement` writes it, with the column ``weight``.
    Without that log a year with such a person stops there.  ``weight_column`` names the people's weights; ``None``
    counts them equally.  ``status_log[year]`` gets a row for each person at
    risk (:data:`STATUS_LOG_COLUMNS`), where ``chance`` is the one that an
    insured person of that sex and age has, whatever the status.
    """
    if rates.spec.incidence_basis != "per_insured":
        raise InsuredAwardError(
            "RATES_PER_PERSON", "the step needs rates per insured person"
        )
    if context.rng_registry is None:
        raise InsuredAwardError(
            "NO_PERSON_STREAMS",
            "without context.rng_registry a draw depends on the row",
        )
    year = int(context.year)
    weight = _weights(frame, weight_column)
    out = apply_di_entitlement(
        frame,
        context,
        rng,
        rates=replace(rates, incidence=np.zeros_like(rates.incidence)),
        fra_schedule=fra_schedule,
        outside_log=outside_log,
    )
    rows = _at_risk(out, year, rates, fra_schedule)
    people = out.iloc[rows]
    answers = []
    for person_id, birth_year, recovered, outside in zip(
        people["person_id"].tolist(),
        people["birth_year"].tolist(),
        people["di_recovery_year"].notna().tolist(),
        outside_process(people, "disability").tolist(),
        strict=True,
    ):
        if outside:
            answers.append(Answer(Status.OUTSIDE_MODEL, "", None, False))
            continue
        record = record_of(person_id, year)
        if record is not None:
            _check_against_frame(person_id, record, birth_year, recovered)
        answers.append(insured_for_disability(person_id, record, year))

    insured = rows[
        np.array([a.status is Status.INSURED for a in answers], dtype=bool)
    ]
    if len(insured):
        drawn = apply_di_entitlement(
            frame.iloc[insured],
            context,
            rng,
            rates=rates,
            fra_schedule=fra_schedule,
        )
        for column in DI_STATE_COLUMNS:
            values = out[column].array.copy()
            values[insured] = drawn[column].array
            out[column] = values

    start_age = year - 1 - people["birth_year"].to_numpy(dtype=np.int64)
    sex = people["sex"].astype(str)
    status_log[year] = pd.DataFrame(
        {
            "person_id": people["person_id"].to_numpy(),
            "sex": sex.to_numpy(),
            "start_age": start_age,
            "weight": weight[rows],
            "status": [a.status.value for a in answers],
            "reason": [a.reason for a in answers],
            "month": [a.month for a in answers],
            "decided_despite_unknowns": [
                a.decided_despite_unknowns for a in answers
            ],
            "chance": rates.incidence_probability(
                start_age, [SEXES.index(s) for s in sex]
            ),
            "awarded": (out["di_event"].iloc[rows] == "award").to_numpy(),
        },
        columns=list(STATUS_LOG_COLUMNS),
    )
    return out


def award_counts(status_log: Mapping[int, pd.DataFrame]) -> pd.DataFrame:
    """People at risk and their awards, by year, status, reason and age.

    ``expected_awards`` is weight times chance, so on the rows of people
    without the status ``insured`` it says what their status costs.  A status
    that nobody has in a year keeps a row of zeros, without a ``start_age``.
    """
    counts = []
    for year in sorted(status_log):
        log = status_log[year]
        for status in Status:
            group = log[log["status"] == status.value]
            cells = sorted(
                set(zip(group["reason"], group["start_age"], strict=True))
            )
            for reason, age in cells or [("", pd.NA)]:
                rows = group[
                    (group["reason"] == reason) & (group["start_age"] == age)
                ]
                weight = rows["weight"].to_numpy(dtype=np.float64)
                chance = rows["chance"].to_numpy(dtype=np.float64)
                awarded = rows["awarded"].to_numpy(dtype=bool)
                counts.append(
                    (
                        year,
                        status.value,
                        reason,
                        age,
                        len(rows),
                        float(weight.sum()),
                        float((weight * chance).sum()),
                        int(awarded.sum()),
                        float(weight[awarded].sum()),
                    )
                )
    table = pd.DataFrame(counts, columns=list(COUNT_COLUMNS))
    return table.astype({"start_age": "Int64"})
