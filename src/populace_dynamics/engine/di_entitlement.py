"""SSDI disabled-worker entitlement adapters for the projection loop.

Track A item A4 of ``critical-path-cola-20260922.md``.  The certified M4
component (:mod:`populace_dynamics.engine.disability`) models self-reported
work limitation, which is a different concept from Social Security Disability
Insurance awards.  This module adds an entitlement component with the engine's
``FrameStep`` signature ``(frame, context, rng) -> frame``:

* :func:`apply_di_entitlement` is the step-5 (``PeriodModules.disability``)
  adapter.  Each projected year it draws, for every surviving person, at most
  one transition: disabled workers entitled at the start of the year convert
  to retired-worker status in the calendar year they attain the full
  retirement age (no draw) or otherwise face a recovery termination; every
  other person below FRA is exposed to award incidence per non-entitled
  population by age and sex.  The exposed set matches the fit's
  denominator: it includes previously recovered workers and retired-worker
  claimants below FRA, and it never consults insured status.  Converted
  workers are never exposed again.
* :func:`apply_di_aware_mortality` is the step-1 (``PeriodModules.mortality``)
  adapter.  With a registry it uses exactly the person-keyed uniform that
  :func:`populace_dynamics.engine.steps.apply_mortality` uses.  Disabled
  workers (and, by default, converted former disabled workers) die at
  disabled-worker rates.  The population model is all-person mortality, so by
  default (``non_di_mortality="net_of_di_origin"``) everyone else's
  probability is scaled within each population age band and sex to keep the
  cell's expected deaths equal to the population model's; with
  ``population_total`` and a registry they die exactly as under
  ``apply_mortality``, and the disabled-worker excess deaths are added on
  top.  Deaths are the "death" termination; they happen in step 1 because the
  loop removes decedents there.  In the default multiplier death mode the
  NCHS 2000 base is averaged over the population model's own age bands, so a
  banded population model does not reshape the disabled-worker age profile
  within a band.
* :func:`prepare_opening_di_state` validates the opening disabled-worker
  stock (supplied by the A3 cohort builder) and can be the loop's
  ``initialize`` hook.
* :func:`di_stock_flow` reconciles ``stock_end = stock_start + awards +
  entrants - deaths - recoveries - conversions`` year by year, less
  emigrations if the caller names the emigrants.

Who is outside: nobody has said that the award rates describe immigrants or
people born in the run, so those whom
:func:`populace_dynamics.engine.entrant_domains.outside_process` names are
never exposed to award incidence.  The rates are awards per resident off the
rolls and are not raised for it, so total awards fall short; the step's
``outside_log`` says by whom, and a step that would leave somebody out
without that log stops.  An entrant who arrives entitled recovers, converts
and dies like anybody else.

Timing conventions (explicit, not ratified):

* Every rate is looked up at the start-of-year age ``year - 1 - birth_year``
  (the same age the mortality step sees before step 2 advances age).
* Mortality runs before the DI step, so a person awarded in year ``t`` first
  faces disabled-worker mortality in ``t + 1``.  A worker converted in ``t``
  is a converted (``di_origin``) person from ``t + 1``.
* FRA comes from the statute's birth-year schedule (42 USC 416(l)), injected
  as ``fra_schedule`` (for example :meth:`SSAParameters.fra_months`, which
  reads the pinned policyengine-us parameter tree); it is never re-typed
  here.  FRA is attained in calendar year
  ``birth_year + (birth_month - 1 + fra_months) // 12``, with
  ``spec.assumed_birth_month`` when the frame has no ``birth_month``.
  The law has people reach an age on the day before the birthday (20 CFR
  404.2(c)(4)).  So if the frame has a ``birth_day``, somebody born on the
  1st counts here as born in the month before, also for the birth year that
  picks the FRA from the schedule.  Rates and ages keep the birth year.
  Nobody is exposed to award incidence in or after that year.
* ``di_award_year`` is the calendar year the model adds the award; SSA's
  entitlement (onset plus the five-month waiting period, often retroactive)
  can precede it.  ``di_award_age`` is ``di_award_year - birth_year``, the
  select age of the select-and-ultimate basis.  The exposure-clock choice for
  COLA credits belongs to the A6 benefit calculator, which reads these
  columns.
* ``di_converted`` is a one-year event flag, like the M4 flag that
  :func:`populace_dynamics.engine.claiming.apply_claiming` reads to mark a
  conversion as claimed; ``di_conversion_year`` persists.  A claiming step
  that should not draw retirement plans for entitled disabled workers must
  exclude ``di_entitled`` rows itself; this module does not change claiming.

Random numbers: step 5 draws one uniform per exposed or entitled person from
``ProjectionRNGRegistry.tagged_child_generator(period, DISABILITY,
DI_ENTITLEMENT_COMPONENT_TAG, ordinal)``, a stable person-keyed stream (the
ordinal is the canonical ``person_id`` rank the loop assigns), so one
person's draw does not depend on anyone else's state.  The loop ranks
everybody together whom it knows at the start, scheduled entrants included.
So give entrants higher numbers than the residents: an entrant with a lower
one moves the rank, and with it the draw, of each resident above.  Without a
registry the injected generator is consumed once per row, first for the
residents and then for the newcomers, each in ``person_id`` order; there a
newcomer moves no resident's draw, whatever the numbers are.  Under
``net_of_di_origin`` the uniforms stay person-keyed, but a non-DI-origin
person's death *probability* depends on the disabled-worker share of the
person's band-sex cell.
"""

from __future__ import annotations

import warnings
from collections.abc import (
    Callable,
    Iterable,
    Mapping,
    MutableMapping,
    Sequence,
)
from typing import Any, Protocol

import numpy as np
import pandas as pd

from populace_dynamics.engine.di_entitlement_rates import (
    MAX_AGE,
    SEXES,
    DIEntitlementRates,
    validate_age_bands,
)
from populace_dynamics.engine.entrant_domains import (
    _check_person_ids,
    _real_array,
    _true_flags,
    _whole_array,
    _whole_numbers,
    outside_process,
)
from populace_dynamics.engine.entrant_schedule import (
    ENTRY_KIND_BIRTH,
    ENTRY_KIND_COLUMN,
    ENTRY_KIND_IMMIGRANT,
)
from populace_dynamics.engine.loop import PeriodContext
from populace_dynamics.engine.rng import ProjectionModule

__all__ = [
    "DI_ENTITLEMENT_COMPONENT_TAG",
    "DI_EVENTS",
    "DI_STATE_COLUMNS",
    "DIDomainError",
    "FraSchedule",
    "MORTALITY_CELL_LOG_COLUMNS",
    "OUTSIDE_LOG_COLUMNS",
    "apply_di_aware_mortality",
    "apply_di_entitlement",
    "di_prevalence",
    "di_stock_flow",
    "fra_attainment_year",
    "fra_schedule_from_parameters",
    "prepare_opening_di_state",
]

#: Component tag for the DI entitlement draw below the DISABILITY stream.
DI_ENTITLEMENT_COMPONENT_TAG = 0xD1E1
DI_STATE_COLUMNS = (
    "di_entitled",
    "di_award_year",
    "di_award_age",
    "di_recovery_year",
    "di_conversion_year",
    "di_converted",
    "di_event",
)
DI_EVENTS = (
    "opening",
    "none",
    "continuing",
    "award",
    "recovery",
    "conversion",
)
#: One row of ``outside_log[year]`` for each start-of-year age and sex.
OUTSIDE_LOG_COLUMNS = ("start_age", "sex", "people", "weight")
_SEX_INDEX = {sex: index for index, sex in enumerate(SEXES)}

FraSchedule = Callable[[int], int]
"""Birth year -> full retirement age in months (42 USC 416(l))."""


class DIDomainError(ValueError):
    """Inputs that do not fit together, or people nobody accounts for.

    ``code`` is ``OUTSIDE_LOG_MISSING``, ``MORTALITY_WEIGHTS_DIFFER``,
    ``AGE_FOOTINGS_DIFFER``, ``ENTITLEMENT_MISSING`` or
    ``BIRTH_DAY_MISSING``.
    """

    def __init__(self, code: str, detail: str) -> None:
        # Both, so that a worker process can hand the error back.
        super().__init__(code, detail)
        self.code = code
        self.detail = detail

    def __str__(self) -> str:
        return f"{self.code}: {self.detail}"


class _HasFraMonths(Protocol):
    def fra_months(self, birth_year: int) -> int: ...


class PopulationMortality(Protocol):
    def probabilities(self, frame: pd.DataFrame) -> np.ndarray: ...


def fra_schedule_from_parameters(params: _HasFraMonths) -> FraSchedule:
    """Adapt :class:`populace_dynamics.ss.params.SSAParameters`."""
    return params.fra_months


def _require(frame: pd.DataFrame, columns: Iterable[str], label: str) -> None:
    missing = sorted(set(columns) - set(frame.columns))
    if missing:
        raise ValueError(f"{label} is missing columns {missing}")


def _int_array(frame: pd.DataFrame, column: str) -> np.ndarray:
    return _whole_array(frame[column], f"column {column!r}")


def _sex_index(frame: pd.DataFrame) -> np.ndarray:
    labels = frame["sex"].astype(str).to_numpy()
    out = np.full(len(labels), -1, dtype=np.int64)
    for label, index in _SEX_INDEX.items():
        out[labels == label] = index
    if (out < 0).any():
        unknown = sorted(set(labels[out < 0]))
        raise ValueError(f"unknown sex labels {unknown}; expected {SEXES}")
    return out


def _nullable_years(frame: pd.DataFrame, column: str) -> pd.array:
    if column in frame:
        # A copy: the caller writes into it.
        return _whole_numbers(frame[column], f"column {column!r}").copy()
    return pd.array([pd.NA] * len(frame), dtype="Int64")


def _bool_column(frame: pd.DataFrame, column: str) -> np.ndarray:
    series = frame[column]
    if series.isna().any():
        raise ValueError(f"column {column!r} has missing values")
    if not (
        pd.api.types.is_bool_dtype(series.dtype)
        or series.isin([True, False]).all()
    ):
        raise ValueError(f"column {column!r} must be boolean")
    return series.to_numpy(dtype=bool)


def _fra_months(
    birth_year: np.ndarray, fra_schedule: FraSchedule | _HasFraMonths
) -> np.ndarray:
    """Full retirement age in months for each birth year (checked range)."""
    schedule = (
        fra_schedule.fra_months
        if hasattr(fra_schedule, "fra_months")
        else fra_schedule
    )
    births = _whole_array(birth_year, "birth_year")
    unique, inverse = np.unique(births, return_inverse=True)
    unique_months = np.empty(len(unique), dtype=np.int64)
    for position, value in enumerate(unique):
        months = int(
            _whole_array([schedule(int(value))], "the FRA in months")[0]
        )
        if not 12 * 62 <= months <= 12 * 70:
            raise ValueError(
                f"FRA of {months} months for birth year {value} is outside "
                "the statutory range"
            )
        unique_months[position] = months
    return unique_months[inverse.reshape(-1)]


def fra_attainment_year(
    birth_year: np.ndarray,
    fra_schedule: FraSchedule | _HasFraMonths,
    *,
    birth_month: np.ndarray | None = None,
    assumed_birth_month: int = 7,
    birth_day: Any = None,
) -> np.ndarray:
    """Calendar year in which each person attains full retirement age.

    With ``birth_day``, somebody born on the 1st counts as born in the month
    before: the law has people reach an age on the day before the birthday
    (20 CFR 404.2(c)(4)).  Born on 1 May 1958, with 66 years and 8 months,
    that is December 2024.  Born on 1 January, the year before picks the full
    retirement age.  A missing day beside ``birth_month`` is refused
    (``BIRTH_DAY_MISSING``); beside an assumed month it counts as no 1st.
    """
    births = _whole_array(birth_year, "birth_year")
    if birth_month is None:
        month = np.full(len(births), int(assumed_birth_month), dtype=np.int64)
    else:
        month = _whole_array(birth_month, "birth_month")
        if ((month < 1) | (month > 12)).any():
            raise ValueError("birth_month must lie in [1, 12]")
    if birth_day is not None:
        days = _whole_numbers(birth_day, "birth_day")
        unsaid = int(days.isna().sum())
        if unsaid and birth_month is not None:
            raise DIDomainError(
                "BIRTH_DAY_MISSING",
                f"{unsaid} row(s) have a birth_month but no birth_day",
            )
        if ((days < 1) | (days > 31)).fillna(False).any():
            raise ValueError("birth_day must lie in [1, 31]")
        first = (days == 1).fillna(False).to_numpy(dtype=bool)
        births = births - (first & (month == 1))
        month = np.where(first, (month - 2) % 12 + 1, month)
    fra_months = _fra_months(births, fra_schedule)
    return births + (month - 1 + fra_months) // 12


def _earliest_fra_year(
    birth_year: np.ndarray,
    fra_schedule: FraSchedule | _HasFraMonths,
    *,
    birth_month: np.ndarray | None,
    birth_day: Any,
) -> np.ndarray:
    """Earliest year of full retirement age that a birthday allows.

    It tries January to December where the month is unknown, and the 1st and
    the 2nd where the day is: the law tells no other days apart.
    """
    months = (
        [np.full(len(birth_year), month) for month in range(1, 13)]
        if birth_month is None
        else [birth_month]
    )
    if birth_day is None:
        birth_day = pd.array([pd.NA] * len(birth_year), dtype="Int64")
    days = _whole_numbers(birth_day, "birth_day")
    either = [days.fillna(1), days.fillna(2)] if days.isna().any() else [days]
    return np.minimum.reduce(
        [
            fra_attainment_year(
                birth_year, fra_schedule, birth_month=month, birth_day=day
            )
            for month in months
            for day in either
        ]
    )


def _refuse_early_conversions(
    frame: pd.DataFrame,
    conversion_year: pd.array,
    fra_schedule: FraSchedule | _HasFraMonths,
    label: str,
) -> None:
    """Refuse a conversion before the earliest full retirement age."""
    rows = np.flatnonzero(~np.asarray(pd.isna(conversion_year)))
    if not len(rows):
        return
    converted = frame.iloc[rows]
    earliest = _earliest_fra_year(
        _int_array(converted, "birth_year"),
        fra_schedule,
        birth_month=_birth_months(converted),
        birth_day=_birth_days(converted),
    )
    early = conversion_year[rows].to_numpy(dtype=np.int64) < earliest
    if early.any():
        raise ValueError(
            f"{int(early.sum())} {label} years precede the earliest possible "
            "FRA attainment year; conversion happens at FRA"
        )


def _birth_months(frame: pd.DataFrame) -> np.ndarray | None:
    if "birth_month" not in frame:
        return None
    return _int_array(frame, "birth_month")


def _birth_days(frame: pd.DataFrame) -> pd.Series | None:
    return frame["birth_day"] if "birth_day" in frame else None


def _check_age(
    frame: pd.DataFrame,
    birth_year: np.ndarray,
    expected_age_year: int,
    rates: DIEntitlementRates,
    label: str,
) -> None:
    if not rates.spec.validate_age_column or "age" not in frame:
        return
    age = _int_array(frame, "age")
    expected = expected_age_year - birth_year
    if (age != expected).any():
        bad = int(np.flatnonzero(age != expected)[0])
        raise ValueError(
            f"{label}: age {age[bad]} disagrees with {expected_age_year} - "
            f"birth_year {birth_year[bad]}; the DI component keys every rate "
            "on birth year (set validate_age_column=False to override)"
        )


def _check_year(frame: pd.DataFrame, year: int, label: str) -> None:
    if "year" in frame and len(frame):
        years = set(np.unique(_int_array(frame, "year")).tolist())
        if years != {year}:
            raise ValueError(f"{label} expects year {year}, got {years}")


def _select_inputs(
    frame: pd.DataFrame, year: int, mask: np.ndarray, rates: DIEntitlementRates
) -> tuple[np.ndarray | None, np.ndarray | None]:
    """Select age and duration for rows of ``mask`` under the select basis."""
    if rates.spec.termination_basis != "select_and_ultimate":
        return None, None
    award_year = _nullable_years(frame, "di_award_year")
    award_age = _nullable_years(frame, "di_award_age")
    missing = mask & (
        np.asarray(pd.isna(award_year)) | np.asarray(pd.isna(award_age))
    )
    if missing.any():
        raise ValueError(
            "select-and-ultimate termination rates need di_award_year and "
            f"di_award_age for every disabled-worker-origin person; "
            f"{int(missing.sum())} are missing"
        )
    select_age = np.zeros(len(frame), dtype=np.int64)
    duration = np.zeros(len(frame), dtype=np.int64)
    rows = np.flatnonzero(mask)
    select_age[rows] = award_age[rows].to_numpy(dtype=np.int64)
    duration[rows] = year - 1 - award_year[rows].to_numpy(dtype=np.int64)
    if (duration[rows] < 0).any():
        raise ValueError("an award year lies after the projection year")
    return select_age, duration


def prepare_opening_di_state(
    frame: pd.DataFrame,
    *,
    rates: DIEntitlementRates,
    fra_schedule: FraSchedule | _HasFraMonths,
) -> pd.DataFrame:
    """Validate the opening DI stock and add the derived DI columns.

    Required: ``person_id``, ``year`` (one start year), ``sex``,
    ``birth_year`` and a boolean ``di_entitled`` (the A3 opening stock; the
    component refuses to guess it).  Optional: ``di_award_year`` (award year
    of an entitled person, at or before the start year) and
    ``di_conversion_year`` (a person converted from disabled-worker to
    retired-worker status before the start year, for DI-origin mortality).
    A conversion is refused if it precedes every year in which the person can
    have attained full retirement age, given what the frame says of the
    birthday.
    Use with :func:`functools.partial` as ``PeriodModules.initialize``.
    """
    _require(
        frame,
        ("person_id", "year", "sex", "birth_year", "di_entitled"),
        "opening DI frame",
    )
    out = frame.copy()
    if out.empty:
        for column in DI_STATE_COLUMNS:
            if column not in out:
                out[column] = pd.Series(dtype="object")
        return out
    _check_person_ids(out["person_id"], "opening DI frame")
    years = set(np.unique(_int_array(out, "year")).tolist())
    if len(years) != 1:
        raise ValueError("the opening DI frame must carry one start year")
    start_year = years.pop()
    birth_year = _int_array(out, "birth_year")
    _sex_index(out)
    _check_age(out, birth_year, start_year, rates, "opening DI frame")
    entitled = _bool_column(out, "di_entitled")
    award_year = _nullable_years(out, "di_award_year")
    conversion_year = _nullable_years(out, "di_conversion_year")
    recovery_year = _nullable_years(out, "di_recovery_year")
    has_award = ~np.asarray(pd.isna(award_year))
    converted = ~np.asarray(pd.isna(conversion_year))
    recovered = ~np.asarray(pd.isna(recovery_year))
    if (has_award & ~(entitled | converted | recovered)).any():
        raise ValueError(
            "an opening award year is given for a person who is not "
            "entitled, converted, or recovered"
        )
    award_values = award_year.fillna(start_year).to_numpy(dtype=np.int64)
    if (award_values > start_year).any():
        raise ValueError("an opening award year lies after the start year")
    if (entitled & converted).any():
        raise ValueError("a person cannot be both entitled and converted")
    for label, values in (
        ("conversion", conversion_year),
        ("recovery", recovery_year),
    ):
        filled = values.fillna(start_year).to_numpy(dtype=np.int64)
        if (filled > start_year).any():
            raise ValueError(
                f"an opening {label} year lies after the start year"
            )
    fra_year = fra_attainment_year(
        birth_year,
        fra_schedule,
        birth_month=_birth_months(out),
        assumed_birth_month=rates.spec.assumed_birth_month,
        birth_day=_birth_days(out),
    )
    past_fra = entitled & (fra_year <= start_year)
    if past_fra.any():
        raise ValueError(
            f"{int(past_fra.sum())} opening disabled workers have already "
            "attained FRA; they should enter as converted, not entitled"
        )
    _refuse_early_conversions(
        out, conversion_year, fra_schedule, "opening conversion"
    )
    out["di_entitled"] = entitled
    out["di_award_year"] = award_year
    award_age = pd.array([pd.NA] * len(out), dtype="Int64")
    award_age[has_award] = award_values[has_award] - birth_year[has_award]
    out["di_award_age"] = award_age
    out["di_recovery_year"] = recovery_year
    out["di_conversion_year"] = conversion_year
    out["di_converted"] = np.zeros(len(out), dtype=bool)
    out["di_event"] = np.full(len(out), "opening", dtype=object)
    di_origin = entitled | converted
    _select_inputs(out, start_year + 1, di_origin, rates)
    return out


def _normalize_new_rows(frame: pd.DataFrame) -> pd.DataFrame:
    """Give synthetic rows without a DI state the state "not entitled".

    That is a fact for somebody born in the run.  For an immigrant it is a
    guess: no award follows from it as long as the person stays outside the
    disability model, but the stock misses whoever was entitled.  So whoever
    is no birth and is let in must say whether they are entitled
    (``ENTITLEMENT_MISSING``).
    """
    missing = [column for column in DI_STATE_COLUMNS if column not in frame]
    if missing:
        raise ValueError(
            f"DI state columns {missing} are absent; run "
            "prepare_opening_di_state on the opening slice"
        )
    unset = frame["di_entitled"].isna().to_numpy()
    if not unset.any():
        return frame
    synthetic = _true_flags(frame, "synthetic_entry")
    if (unset & ~synthetic).any():
        raise ValueError(
            "persons without a DI state entered the frame; only loop-created "
            "synthetic entrants are initialized automatically"
        )
    guessed = unset.copy()
    if ENTRY_KIND_COLUMN in frame:
        guessed &= (
            ~frame[ENTRY_KIND_COLUMN]
            .isin((ENTRY_KIND_BIRTH,))
            .to_numpy(dtype=bool)
        )
    if guessed.any():
        inside = ~outside_process(frame.loc[guessed], "disability")
        if inside.any():
            raise DIDomainError(
                "ENTITLEMENT_MISSING",
                f"{int(inside.sum())} newcomer(s) inside the disability model "
                "have no di_entitled; it must say true or false for whoever "
                "was not born in the run",
            )
    out = frame.copy()
    out["di_entitled"] = out["di_entitled"].astype(object)
    out.loc[unset, "di_entitled"] = False
    out["di_entitled"] = _bool_column(out, "di_entitled")
    out["di_converted"] = out["di_converted"].fillna(False).astype(bool)
    out.loc[unset, "di_event"] = "none"
    return out


def _newcomers(frame: pd.DataFrame) -> np.ndarray:
    """Synthetic rows, and rows of a newcomer's kind."""
    joined = _true_flags(frame, "synthetic_entry")
    if ENTRY_KIND_COLUMN in frame:
        joined |= (
            frame[ENTRY_KIND_COLUMN]
            .isin((ENTRY_KIND_IMMIGRANT, ENTRY_KIND_BIRTH))
            .to_numpy(dtype=bool)
        )
    return joined


def _person_uniforms(
    person_ids: np.ndarray,
    newcomer: np.ndarray,
    needed: np.ndarray,
    context: PeriodContext,
    rng: np.random.Generator,
    module: ProjectionModule,
    component_tag: int | None,
) -> np.ndarray:
    """One uniform per row (``person_ids`` sorted).

    With a registry it is NaN where not needed.  Without one everybody draws,
    the residents first, so that no newcomer moves one of them.
    """
    out = np.full(len(person_ids), np.nan)
    if context.rng_registry is None:
        out[np.argsort(newcomer, kind="stable")] = rng.random(len(person_ids))
        return out
    for index in np.flatnonzero(needed):
        person_id = person_ids[index]
        if component_tag is None:
            generator = context.person_generator(module, person_id)
        else:
            try:
                ordinal = context.person_ordinals[person_id]
            except KeyError as error:
                raise KeyError(
                    "somebody in the frame has no stable RNG ordinal"
                ) from error
            generator = context.rng_registry.tagged_child_generator(
                context.period_index, module, component_tag, ordinal
            )
        out[index] = generator.random()
    return out


def _outside_rows(
    ordered: pd.DataFrame,
    outside: np.ndarray,
    start_age: np.ndarray,
    year: int,
    outside_log: MutableMapping[int, pd.DataFrame] | None,
) -> pd.DataFrame | None:
    """Count who would have been exposed to an award but is outside.

    This writes nothing: the step adds the rows to the log when it is done,
    so that a failed call leaves none behind.
    """
    if outside_log is None:
        if outside.any():
            raise DIDomainError(
                "OUTSIDE_LOG_MISSING",
                f"{year}: {int(outside.sum())} people below full retirement "
                "age are outside the disability model and get no award; "
                "pass outside_log so that the run can say who they are",
            )
        return None
    people = ordered.loc[outside, ["sex"]].astype(str)
    people["start_age"] = start_age[outside]
    people["weight"] = (
        _row_weights(
            ordered.loc[outside], "weight", "frame of the outside_log"
        )
        if outside.any()
        else 0.0
    )
    return (
        people.groupby(["start_age", "sex"])["weight"]
        .agg(people="size", weight="sum")
        .reset_index()[list(OUTSIDE_LOG_COLUMNS)]
        .astype({"start_age": "int64", "people": "int64", "weight": "float64"})
    )


def _add_to_log(
    outside_log: MutableMapping[int, pd.DataFrame],
    year: int,
    rows: pd.DataFrame,
) -> None:
    """Put the rows behind those of earlier calls in the same year."""
    earlier = outside_log.get(year)
    if earlier is not None and len(earlier):
        rows = (
            pd.concat([earlier, rows], ignore_index=True)
            if len(rows)
            else earlier
        )
    outside_log[year] = rows


def apply_di_entitlement(
    frame: pd.DataFrame,
    context: PeriodContext,
    rng: np.random.Generator,
    *,
    rates: DIEntitlementRates,
    fra_schedule: FraSchedule | _HasFraMonths,
    outside_log: MutableMapping[int, pd.DataFrame] | None = None,
) -> pd.DataFrame:
    """Step-5 adapter: conversion, recovery, and award incidence.

    Nobody whom :func:`~populace_dynamics.engine.entrant_domains.
    outside_process` puts outside ``"disability"`` is exposed to an award.
    ``outside_log[year]`` counts those who would have been, with their
    ``weight``, by start-of-year age and sex (:data:`OUTSIDE_LOG_COLUMNS`); a
    second call in one year adds rows, and a call that fails adds none.
    Without a log, a year with such a person is refused
    (``OUTSIDE_LOG_MISSING``).  Only their weights are read.  A conversion
    before the earliest possible full retirement age is refused, as in
    :func:`prepare_opening_di_state`.  A newcomer who is let in, was not born
    in the run and has no ``di_entitled`` is refused too
    (``ENTITLEMENT_MISSING``).
    """
    _require(
        frame,
        ("person_id", "year", "sex", "birth_year"),
        "DI entitlement frame",
    )
    _check_person_ids(frame["person_id"], "DI entitlement frame")
    year = int(context.year)
    if frame.empty:
        if outside_log is not None:
            outside_log.setdefault(
                year, pd.DataFrame(columns=list(OUTSIDE_LOG_COLUMNS))
            )
        return frame.copy()
    _check_year(frame, year, "DI entitlement step (run after aging)")
    frame = _normalize_new_rows(frame)
    order = np.argsort(frame["person_id"].to_numpy(), kind="stable")
    ordered = frame.iloc[order].reset_index(drop=True)
    person_ids = ordered["person_id"].to_numpy()
    birth_year = _int_array(ordered, "birth_year")
    _check_age(ordered, birth_year, year, rates, "DI entitlement step")
    sex = _sex_index(ordered)
    start_age = year - 1 - birth_year
    entitled = _bool_column(ordered, "di_entitled")
    conversion_year = _nullable_years(ordered, "di_conversion_year")
    converted_before = ~np.asarray(pd.isna(conversion_year))
    if (entitled & converted_before).any():
        raise ValueError("a person is both entitled and already converted")
    fra_year = fra_attainment_year(
        birth_year,
        fra_schedule,
        birth_month=_birth_months(ordered),
        assumed_birth_month=rates.spec.assumed_birth_month,
        birth_day=_birth_days(ordered),
    )
    _refuse_early_conversions(
        ordered, conversion_year, fra_schedule, "conversion"
    )
    overdue = entitled & (fra_year < year)
    if overdue.any():
        raise ValueError(
            f"{int(overdue.sum())} entitled disabled workers passed FRA "
            "without conversion"
        )

    convert = entitled & (fra_year == year)
    continuing = entitled & ~convert
    exposed = (
        ~entitled
        & ~converted_before
        & (start_age >= rates.spec.min_award_age)
        & (year < fra_year)
    )
    outside = exposed & outside_process(ordered, "disability")
    exposed &= ~outside
    left_out = _outside_rows(ordered, outside, start_age, year, outside_log)
    uniform = _person_uniforms(
        person_ids,
        _newcomers(ordered),
        continuing | exposed,
        context,
        rng,
        ProjectionModule.DISABILITY,
        DI_ENTITLEMENT_COMPONENT_TAG,
    )

    recovery_probability = np.zeros(len(ordered))
    if continuing.any():
        select_age, duration = _select_inputs(ordered, year, continuing, rates)
        rows = np.flatnonzero(continuing)
        recovery_probability[rows] = rates.recovery_probability(
            start_age[rows],
            sex[rows],
            select_age=None if select_age is None else select_age[rows],
            duration=None if duration is None else duration[rows],
        )
    incidence_probability = np.zeros(len(ordered))
    if exposed.any():
        rows = np.flatnonzero(exposed)
        incidence_probability[rows] = rates.incidence_probability(
            start_age[rows], sex[rows]
        )
    recover = continuing & (uniform < recovery_probability)
    award = exposed & (uniform < incidence_probability)

    award_year = _nullable_years(ordered, "di_award_year")
    award_age = _nullable_years(ordered, "di_award_age")
    recovery_year = _nullable_years(ordered, "di_recovery_year")
    award_year[award] = year
    award_age[award] = year - birth_year[award]
    recovery_year[recover] = year
    conversion_year[convert] = year
    event = np.full(len(ordered), "none", dtype=object)
    event[continuing & ~recover] = "continuing"
    event[recover] = "recovery"
    event[convert] = "conversion"
    event[award] = "award"

    ordered["di_entitled"] = (continuing & ~recover) | award
    ordered["di_award_year"] = award_year
    ordered["di_award_age"] = award_age
    ordered["di_recovery_year"] = recovery_year
    ordered["di_conversion_year"] = conversion_year
    ordered["di_converted"] = convert
    ordered["di_event"] = event
    inverse = np.empty_like(order)
    inverse[order] = np.arange(len(order))
    out = ordered.iloc[inverse].reset_index(drop=True)
    out.index = frame.index
    if outside_log is not None:
        _add_to_log(outside_log, year, left_out)
    return out


def _population_probabilities(
    population_model: (
        PopulationMortality
        | Callable[[pd.DataFrame, PeriodContext], np.ndarray]
    ),
    frame: pd.DataFrame,
    context: PeriodContext,
) -> np.ndarray:
    if hasattr(population_model, "probabilities"):
        values = population_model.probabilities(frame)
    elif callable(population_model):
        values = population_model(frame, context)
    else:
        raise TypeError("population_model has no probabilities method")
    # As it stands, a mask included: np.asarray would hand out what's behind.
    if np.shape(values) == (len(frame),):
        values = _real_array(values, "population mortality")
    values = np.asarray(values, dtype=np.float64)
    if values.shape != (len(frame),):
        raise ValueError("population mortality returned the wrong shape")
    if not np.isfinite(values).all() or ((values < 0) | (values > 1)).any():
        raise ValueError("population mortality must lie in [0, 1]")
    return values


def _population_age_bands(
    population_model: object,
    declared: Sequence[tuple[int, int]] | None,
) -> tuple[tuple[int, int], ...]:
    """The population model's age resolution (multiplier base, net cells)."""
    if declared is not None:
        return validate_age_bands(declared)
    bands = getattr(population_model, "bands", None)
    if bands is None:
        raise ValueError(
            "the multiplier death mode (NCHS 2000 base) and "
            "net_of_di_origin non-DI mortality (band-sex cells) need the "
            "population model's age resolution; this population model has "
            "no 'bands', so pass population_age_bands (SINGLE_YEAR_AGE_BANDS "
            "for a single-year-of-age model)"
        )
    return validate_age_bands(bands)


class _Unset:
    """Sentinel: a keyword the caller must give explicitly."""

    def __repr__(self) -> str:
        return "<required>"


_REQUIRED = _Unset()

MORTALITY_CELL_LOG_COLUMNS = (
    "sex",
    "band_lower",
    "band_upper",
    "persons",
    "di_origin_persons",
    "weight",
    "di_origin_weight",
    "expected_deaths_population_model",
    "expected_deaths_di_origin",
    "expected_deaths_applied",
    "non_di_factor",
    "infeasible",
)


def _row_weights(
    frame: pd.DataFrame, weight_column: str | None, label: str
) -> np.ndarray:
    if weight_column is None:
        return np.ones(len(frame))
    _require(frame, (weight_column,), label)
    values = _real_array(
        frame[weight_column], f"weight column {weight_column!r}"
    )
    if (values < 0).any():
        raise ValueError(
            f"weight column {weight_column!r} must be finite and >= 0"
        )
    return values


def _check_model_agrees(
    population_model: object,
    rates: DIEntitlementRates,
    weight_column: str | None | _Unset,
    *,
    net: bool,
) -> None:
    """Refuse a population model that counts people or ages differently."""
    if net and hasattr(population_model, "weight_column"):
        of_model = population_model.weight_column
        if of_model != weight_column:
            raise DIDomainError(
                "MORTALITY_WEIGHTS_DIFFER",
                f"the population model spreads each cell's deaths by "
                f"{of_model!r}, but this step nets them by "
                f"{weight_column!r} (None counts heads); the cell would lose "
                "or gain deaths",
            )
    if rates.spec.death_mode == "multiplier":
        # A model's own word, else its baseline's, else exact ages.
        baseline = getattr(population_model, "baseline", None)
        of_model = getattr(
            population_model,
            "age_footing",
            getattr(baseline, "age_footing", "exact"),
        )
        of_rates = rates.provenance.get("population_reference_age", "exact")
        if of_model != of_rates:
            raise DIDomainError(
                "AGE_FOOTINGS_DIFFER",
                f"the population model's ages are {of_model!r}, but the "
                f"reference deaths that it is divided by are {of_rates!r}",
            )


def _net_of_di_origin(
    q: np.ndarray,
    q_population: np.ndarray,
    di_origin: np.ndarray,
    sex: np.ndarray,
    start_age: np.ndarray,
    weight: np.ndarray,
    bands: Sequence[tuple[int, int]],
) -> tuple[np.ndarray, pd.DataFrame]:
    """Scale non-DI-origin probabilities to keep each cell's expected deaths.

    A cell is one population age band and sex.  The population model's
    expected deaths in the cell, ``sum(w * q_population)``, are all-person
    deaths.  The DI-origin rows keep their disabled-worker probabilities;
    every other row's population probability is multiplied by one factor so
    that the cell's expected deaths are unchanged.  When the DI-origin
    expected deaths alone exceed the population model's (``infeasible``),
    the other rows get probability zero and the cell's expected deaths
    exceed the population model's; the cell log records it.
    """
    out = q.copy()
    lowers = np.asarray([lower for lower, _ in bands], dtype=np.int64)
    band_index = (
        np.searchsorted(lowers, np.minimum(start_age, MAX_AGE), side="right")
        - 1
    )
    n_cells = len(SEXES) * len(bands)
    cell_id = sex * len(bands) + band_index
    other = ~di_origin

    def total(values: np.ndarray, mask: np.ndarray | None = None):
        if mask is None:
            return np.bincount(cell_id, weights=values, minlength=n_cells)
        return np.bincount(
            cell_id[mask], weights=values[mask], minlength=n_cells
        )

    expected_population = total(weight * q_population)
    expected_di = total(weight * q, di_origin)
    expected_other = total(weight * q_population, other)
    di_persons = np.bincount(cell_id[di_origin], minlength=n_cells)
    adjusted = (di_persons > 0) & (expected_other > 0)
    factor = np.ones(n_cells)
    factor[adjusted] = (
        np.maximum(expected_population - expected_di, 0.0)[adjusted]
        / expected_other[adjusted]
    )
    out[other] = np.clip(
        q_population[other] * factor[cell_id[other]], 0.0, 1.0
    )
    persons = np.bincount(cell_id, minlength=n_cells)
    present = np.flatnonzero(persons > 0)
    band_array = np.asarray(bands, dtype=np.int64)
    cells = pd.DataFrame(
        {
            "sex": np.asarray(SEXES, dtype=object)[present // len(bands)],
            "band_lower": band_array[present % len(bands), 0],
            "band_upper": band_array[present % len(bands), 1],
            "persons": persons[present],
            "di_origin_persons": di_persons[present],
            "weight": total(weight)[present],
            "di_origin_weight": total(weight, di_origin)[present],
            "expected_deaths_population_model": expected_population[present],
            "expected_deaths_di_origin": expected_di[present],
            "expected_deaths_applied": total(weight * out)[present],
            "non_di_factor": factor[present],
            "infeasible": (expected_di > expected_population)[present],
        },
        columns=list(MORTALITY_CELL_LOG_COLUMNS),
    )
    return out, cells


def apply_di_aware_mortality(
    frame: pd.DataFrame,
    context: PeriodContext,
    rng: np.random.Generator,
    *,
    population_model: (
        PopulationMortality
        | Callable[[pd.DataFrame, PeriodContext], np.ndarray]
    ),
    rates: DIEntitlementRates,
    death_log: MutableMapping[int, pd.DataFrame] | None = None,
    population_age_bands: Sequence[tuple[int, int]] | None = None,
    weight_column: str | None | _Unset = _REQUIRED,
    cell_log: MutableMapping[int, pd.DataFrame] | None = None,
) -> pd.DataFrame:
    """Step-1 adapter: population mortality with DI-origin death rates.

    Returns the period's survivors sorted by ``person_id``, like
    :func:`populace_dynamics.engine.steps.apply_mortality`.  When
    ``death_log`` is given, ``death_log[year]`` records every decedent.
    Without a registry the residents draw before the newcomers;
    ``apply_mortality`` draws in the order of the numbers alone.

    In the ``multiplier`` death mode the NCHS 2000 base is taken at the
    population model's age resolution: ``population_age_bands`` when given,
    otherwise the model's ``bands`` attribute (as on
    :class:`populace_dynamics.engine.steps.AgeSexMortalityModel`).  A model
    with neither is refused rather than assumed to be single-age.

    Under ``spec.non_di_mortality="net_of_di_origin"`` (the default) the
    same bands, by sex, are the cells within which non-DI-origin
    probabilities are scaled so that each cell's expected deaths equal the
    population model's.  ``weight_column`` must then be given explicitly:
    the column of person weights, or ``None`` to count persons equally.
    ``cell_log[year]``, when given, records every cell's expected deaths
    (columns :data:`MORTALITY_CELL_LOG_COLUMNS`).  A cell whose DI-origin
    expected deaths alone exceed the population model's is ``infeasible``:
    its other persons get probability zero, and a ``RuntimeWarning`` names
    the cells whether or not ``cell_log`` is given.

    A population model with a ``weight_column`` of its own must name the same
    one (``MORTALITY_WEIGHTS_DIFFER``) when the step nets by cell.  In the
    multiplier mode the model's ``age_footing``, or its baseline's, must equal
    the rates' ``population_reference_age``; both are ``"exact"`` unless they
    say otherwise (``AGE_FOOTINGS_DIFFER``).
    """
    net = rates.spec.non_di_mortality == "net_of_di_origin"
    population_bands = (
        _population_age_bands(population_model, population_age_bands)
        if rates.spec.death_mode == "multiplier" or net
        else None
    )
    if net and isinstance(weight_column, _Unset):
        raise ValueError(
            "non_di_mortality='net_of_di_origin' needs weight_column: the "
            "column holding each person's weight, or None to count persons "
            "equally"
        )
    _check_model_agrees(population_model, rates, weight_column, net=net)
    _require(
        frame,
        (
            "person_id",
            "sex",
            "birth_year",
            "di_entitled",
            "di_conversion_year",
        ),
        "DI-aware mortality frame",
    )
    _check_person_ids(frame["person_id"], "DI-aware mortality frame")
    year = int(context.year)
    ordered = frame.sort_values("person_id", kind="stable").reset_index(
        drop=True
    )
    if ordered.empty:
        if death_log is not None:
            death_log[year] = pd.DataFrame(
                columns=[
                    "person_id",
                    "sex",
                    "start_age",
                    "di_entitled",
                    "di_origin_converted",
                    "q_population",
                    "q_applied",
                ]
            )
        if cell_log is not None and net:
            cell_log[year] = pd.DataFrame(
                columns=list(MORTALITY_CELL_LOG_COLUMNS)
            )
        return ordered
    _check_year(ordered, year - 1, "DI-aware mortality (run before aging)")
    ordered = _normalize_new_rows(ordered)
    birth_year = _int_array(ordered, "birth_year")
    _check_age(ordered, birth_year, year - 1, rates, "DI-aware mortality")
    sex = _sex_index(ordered)
    start_age = year - 1 - birth_year
    entitled = _bool_column(ordered, "di_entitled")
    converted = ~np.asarray(
        pd.isna(_nullable_years(ordered, "di_conversion_year"))
    )
    di_origin = entitled | (
        converted & (rates.spec.post_conversion_mortality == "di_origin")
    )
    person_ids = ordered["person_id"].to_numpy()
    uniform = _person_uniforms(
        person_ids,
        _newcomers(ordered),
        np.ones(len(ordered), dtype=bool),
        context,
        rng,
        ProjectionModule.MORTALITY,
        None,
    )
    q_population = _population_probabilities(
        population_model, ordered, context
    )
    q = q_population.copy()
    if di_origin.any():
        rows = np.flatnonzero(di_origin)
        select_age, duration = _select_inputs(ordered, year, di_origin, rates)
        reference = rates.reference_death_probability(
            start_age[rows],
            sex[rows],
            select_age=None if select_age is None else select_age[rows],
            duration=None if duration is None else duration[rows],
        )
        if rates.spec.death_mode == "multiplier":
            assert population_bands is not None
            base = rates.population_reference_probability(
                start_age[rows], sex[rows], age_bands=population_bands
            )
            reference = reference * q_population[rows] / base
        q[rows] = np.clip(reference, 0.0, 1.0)
    if net:
        assert population_bands is not None
        assert not isinstance(weight_column, _Unset)
        q, cells = _net_of_di_origin(
            q,
            q_population,
            di_origin,
            sex,
            start_age,
            _row_weights(ordered, weight_column, "DI-aware mortality frame"),
            population_bands,
        )
        infeasible = cells.loc[cells["infeasible"].to_numpy(dtype=bool)]
        if len(infeasible):
            listed = ", ".join(
                f"{row.sex} {row.band_lower}-{row.band_upper}"
                for row in infeasible.itertuples(index=False)
            )
            warnings.warn(
                f"{year}: DI-origin expected deaths exceed the population "
                f"model's in {len(infeasible)} band-sex cell(s) ({listed}); "
                "their non-DI-origin persons, if any, get death probability "
                "zero and the cells' expected deaths exceed the population "
                "model's",
                RuntimeWarning,
                stacklevel=2,
            )
        if cell_log is not None:
            cell_log[year] = cells
    death = uniform < q
    if death_log is not None:
        death_log[year] = pd.DataFrame(
            {
                "person_id": person_ids[death],
                "sex": ordered["sex"].to_numpy()[death],
                "start_age": start_age[death],
                "di_entitled": entitled[death],
                "di_origin_converted": (converted & ~entitled)[death],
                "q_population": q_population[death],
                "q_applied": q[death],
            }
        )
    return ordered.loc[~death].reset_index(drop=True)


def _weights(
    frame: pd.DataFrame, people: set[Any], weight_column: str | None
) -> dict[Any, float]:
    """The weights of ``people``; nobody else's weight is read."""
    counted = frame.loc[frame["person_id"].isin(people)]
    ids = counted["person_id"].tolist()
    values = _row_weights(counted, weight_column, "DI slice")
    return dict(zip(ids, values, strict=True))


def _slice_year(frame: pd.DataFrame) -> int | None:
    """The one year of a slice; ``None`` if nobody is in it."""
    if frame.empty:
        return None
    _require(frame, ("year",), "DI slice")
    years = np.unique(_int_array(frame, "year"))
    if len(years) != 1:
        raise ValueError("a DI slice must carry one year")
    return int(years[0])


def _emigrant_ids(
    emigrants: Mapping[int, Iterable[Any]] | None,
) -> dict[int, set[Any]]:
    """Read every year's emigrants once, and check years and ids."""
    if emigrants is None:
        return {}
    listed = list(emigrants.items())
    _whole_array([year for year, _ in listed], "the years of emigrants")
    out = {}
    for year, people in listed:
        if isinstance(people, (str, bytes)):
            raise ValueError("emigrants must hold collections of person_id")
        out[year] = list(people)
        _check_person_ids(
            pd.Series(out[year], dtype=object), "emigrants", distinct=False
        )
    return {year: set(people) for year, people in out.items()}


def di_stock_flow(
    slices: Iterable[pd.DataFrame],
    *,
    weight_column: str | None = None,
    death_log: Mapping[int, pd.DataFrame] | None,
    emigrants: Mapping[int, Iterable[Any]] | None = None,
) -> pd.DataFrame:
    """Reconcile the disabled-worker stock year by year.

    One row per projected year with the stock at the start and end and each
    flow.  Deaths are entitled persons of the prior slice who are absent from
    the current one; with ``death_log`` they must match exactly the logged
    entitled decedents who were in the prior slice.  A logged decedent who
    was not in the prior slice is a scheduled entrant who died in its entry
    year (the loop adds scheduled entrants before mortality); it never
    enters the stock, and it must be absent from the current slice.
    ``entrants_entitled`` are the persons absent from the prior slice who
    were entitled on entry and survived the entry year: their current event
    is ``continuing``, ``recovery`` or ``conversion`` (a scheduled entrant
    can recover or convert in its entry year; that entrant is counted both
    as an entrant and as the termination).  Weighted flows use each person's
    prior-slice weight (current-slice weight for entrants), so the identity
    also holds weighted; nobody else's weight is read.  Raises ``ValueError``
    if any identity fails.

    A caller without a death log passes ``None`` by name: every departure is
    then a death.  ``emigrants[year]``, when given, holds the ``person_id`` of
    everybody who left the country in that year.  An entitled one counts in
    ``emigrations`` and not in ``deaths``; the two ``emigrations`` columns
    exist only then.

    The slices are consecutive years, one row for each person.  A slice
    without anybody takes the year after the one before it.
    """
    frames = list(slices)
    left_in = _emigrant_ids(emigrants)
    for frame in frames:
        _require(frame, ("person_id", "di_entitled"), "DI slice")
        _check_person_ids(frame["person_id"], "DI slice")
    rows: list[dict[str, Any]] = []
    last_year = _slice_year(frames[0]) if frames else None
    for previous, current in zip(frames[:-1], frames[1:], strict=True):
        _require(current, ("di_event",), "DI slice")
        year = _slice_year(current)
        if year is None:
            if last_year is None:
                raise ValueError("no slice says which year the empty ones are")
            year = last_year + 1
        elif last_year is not None and year != last_year + 1:
            raise ValueError(
                f"DI slices must be consecutive years, not {last_year} and "
                f"then {year}"
            )
        last_year = year
        prior_entitled = set(
            previous.loc[_bool_column(previous, "di_entitled"), "person_id"]
        )
        current_ids = set(current["person_id"])
        previous_ids = set(previous["person_id"])
        left = left_in.get(year, set())
        if left & current_ids:
            raise ValueError(f"{year}: an emigrant is still in the frame")
        emigrations = prior_entitled & left
        deaths = prior_entitled - current_ids - left
        if death_log is not None:
            logged = death_log.get(year)
            if logged is not None and not logged.empty:
                _check_person_ids(
                    logged["person_id"], f"the death log of {year}"
                )
            if left and logged is not None and not logged.empty:
                both = left & set(logged["person_id"])
            else:
                both = set()
            if both:
                raise ValueError(
                    f"{year}: somebody is in the death log and among the "
                    "emigrants"
                )
            logged_ids = (
                set()
                if logged is None or logged.empty
                else set(
                    logged.loc[
                        _bool_column(logged, "di_entitled"), "person_id"
                    ]
                )
            )
            if logged_ids & previous_ids != deaths:
                raise ValueError(
                    f"{year}: entitled persons leaving the frame differ "
                    "from the logged entitled decedents"
                )
            if (logged_ids - previous_ids) & current_ids:
                raise ValueError(
                    f"{year}: a logged decedent entrant is still in the frame"
                )
        events = current.set_index("person_id")["di_event"]
        entitled_now = _bool_column(current, "di_entitled")
        awards = set(events.index[events == "award"])
        recoveries = set(events.index[events == "recovery"])
        conversions = set(events.index[events == "conversion"])
        new_ids = current_ids - previous_ids
        entrants = {
            person_id
            for person_id in new_ids
            if events[person_id] in ("continuing", "recovery", "conversion")
        }
        entitled_at_start = prior_entitled | entrants
        if (recoveries | conversions) - entitled_at_start:
            raise ValueError(f"{year}: a termination has no prior entitlement")
        if awards & entitled_at_start:
            raise ValueError(f"{year}: an award went to an entitled person")
        stock_end_ids = set(current.loc[entitled_now, "person_id"])
        flows = {
            "stock_start": prior_entitled,
            "awards": awards,
            "entrants_entitled": entrants,
            "deaths": deaths,
            "recoveries": recoveries,
            "conversions": conversions,
            "stock_end": stock_end_ids,
        }
        if emigrants is not None:
            flows["emigrations"] = emigrations
        expected = (
            entitled_at_start - deaths - emigrations - recoveries - conversions
        ) | awards
        if expected != stock_end_ids:
            raise ValueError(
                f"{year}: disabled-worker stock does not reconcile"
            )
        counted = set().union(*flows.values())
        weights = {
            **_weights(current, counted - previous_ids, weight_column),
            **_weights(previous, counted, weight_column),
        }
        row: dict[str, Any] = {"year": year}
        for name, ids in flows.items():
            row[name] = len(ids)
            row[f"{name}_weighted"] = float(sum(weights[i] for i in ids))
        rows.append(row)
    return pd.DataFrame(rows)


def di_prevalence(
    frame: pd.DataFrame,
    *,
    age_groups: Iterable[tuple[str, int, int | None]],
    weight_column: str | None = None,
    age_column: str = "age",
) -> pd.DataFrame:
    """Entitled disabled workers by age group and sex in one slice.

    ``age_groups`` are ``(label, lower, upper)`` with inclusive bounds and
    ``upper=None`` for an open top group.  Returns counts, weighted counts,
    and each group's share of the sex's entitled stock.  Only the weights of
    the entitled are read.
    """
    groups = list(age_groups)
    _sex_index(frame)
    entitled = _bool_column(frame, "di_entitled")
    age = _int_array(frame, age_column)
    weight = np.zeros(len(frame))
    weight[entitled] = _row_weights(
        frame.loc[entitled], weight_column, "DI prevalence frame"
    )
    sex = frame["sex"].astype(str).to_numpy()
    rows = []
    for sex_label in SEXES:
        in_sex = entitled & (sex == sex_label)
        total = float(weight[in_sex].sum())
        for label, lower, upper in groups:
            in_group = in_sex & (age >= lower)
            if upper is not None:
                in_group &= age <= upper
            weighted = float(weight[in_group].sum())
            rows.append(
                {
                    "sex": sex_label,
                    "age_group": label,
                    "count": int(in_group.sum()),
                    "weighted": weighted,
                    "share_of_sex_stock": (
                        weighted / total if total > 0 else float("nan")
                    ),
                }
            )
    return pd.DataFrame(rows)
