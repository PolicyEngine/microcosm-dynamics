"""The ``Baseline`` interface and the pieces every baseline shares.

A baseline is the set of economic and demographic paths a projection
reads besides its cohort: the COLA path, the AWI, population mortality
by single age, sex and year, fertility by single age, the claim-age
table and the DI rates.  :class:`Baseline` is the protocol the three
registered baselines implement (:mod:`~populace_dynamics.baselines`
registry); each method's docstring here is the contract.

Units follow the projection code: COLA rates are fractions keyed by
determination year (``0.028`` is 2.8 percent), as a
:class:`~populace_dynamics.estimates.parameters.COLASeries` that is also
a :class:`~populace_dynamics.scenario_benefits.COLARateSource`; CPI-W
growth is a percentage; AWI is dollars; ``q`` is a one-year death
probability at exact age (ages 0-120, :data:`MAX_AGE`); ASFR is births
per woman at single ages 14-49 (not a probability); TFR is births per
woman.

:class:`BaselineYearAwareMortality` is the generic year-aware population
mortality model: the same interface as
:class:`~populace_dynamics.cola_track_a.mortality.Tr2008YearAwareMortality`
(``bands`` of single ages, ``__call__(frame, context)``, no
``probabilities`` attribute, so the A4 DI-aware adapter passes the period
context), with ``q`` stored by year and sex instead of a 2004 table times
a ratio.  Convention (as A5's): the probability applied in projection
year ``t``, deaths between the ``t - 1`` and ``t`` states, is the year-
``t`` period chance at the frame's start-of-year age ``t - 1 -
birth_year``; ages above 120 use age 120.  That age is the age at the
last birthday, so the people of age ``x`` are between ``x`` and ``x + 1``
years old, while the Trustees' ``q(x)`` is for somebody exactly ``x``
years old, and the CBO's is read the same way.  The model names the
footing of its chances (``age_footing``), and the 2026 baselines convert
theirs with :func:`last_birthday_chance`.
"""

from __future__ import annotations

import copy
import dataclasses
import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any, Protocol, runtime_checkable

import numpy as np
import pandas as pd

from populace_dynamics import scenario_benefits as sb
from populace_dynamics.engine.di_entitlement_rates import (
    MAX_AGE,
    SINGLE_YEAR_AGE_BANDS,
    DIEntitlementRates,
    DIEntitlementSpec,
)
from populace_dynamics.engine.loop import PeriodContext
from populace_dynamics.estimates.parameters import COLASeries
from populace_dynamics.ss.params import SSAParameters

__all__ = [
    "AGE_FOOTINGS",
    "AWI_FIRST_REPLACED_YEAR",
    "LAST_BIRTHDAY_CONVENTION",
    "SEXES",
    "Baseline",
    "BaselineGapError",
    "BaselineYearAwareMortality",
    "file_sha256",
    "last_birthday_chance",
    "pad_to_max_age",
    "repo_relative",
    "replace_awi",
    "splice_cola_percent",
]

SEXES: tuple[str, ...] = ("female", "male")
#: What age ``x`` means in a vector of death chances: the age at the last
#: birthday (people between ``x`` and ``x + 1``) or exactly ``x``.
AGE_FOOTINGS: tuple[str, ...] = ("last_birthday", "exact")
#: The provenance text of a model on the ``"last_birthday"`` footing.
LAST_BIRTHDAY_CONVENTION = (
    "start-of-year age at the last birthday (year - 1 - birth_year); "
    "exact-age q converted by baselines.base."
    "last_birthday_chance, age 0 as published"
)
#: Every baseline replaces the oracle's NAWI from this year on and keeps
#: the oracle's (policyengine-us) realized series before it.  It is the
#: legacy baseline's year (TR2008 V.C1 starts its AWI rows in 1975,
#: ``cola_track_a.runner``), kept for the 2026 baselines so that every
#: baseline shares the pre-1975 series and differs only by vintage.
AWI_FIRST_REPLACED_YEAR = 1975


class BaselineGapError(LookupError):
    """An input this baseline's sources do not supply (a named gap)."""


_ROOT = Path(__file__).resolve().parents[3]


def file_sha256(path: Path) -> str:
    """SHA-256 of a file's bytes."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def repo_relative(path: Path) -> str:
    """``path`` relative to the repository root (for provenance keys)."""
    return str(Path(path).resolve().relative_to(_ROOT))


def _plain(values: object) -> np.ndarray:
    """A copy of ``values`` as floats; other kinds and masks refuse.

    ``values`` is an array, a pandas Series, a list or a tuple.  NumPy
    hands out what stands behind a mask, so a masked chance would count as
    a known one.  A decimal number just above 1 would turn into 1 before
    anybody checks it, so chances are integers or ordinary floats.
    """
    refusal = "chances must be integers or floats"
    if not isinstance(values, (np.ndarray, pd.Series, list, tuple)):
        raise ValueError(refusal)
    if np.ma.is_masked(values):
        raise ValueError("a chance is masked")
    listed = isinstance(values, (list, tuple))
    given = values if listed else np.asarray(values)
    # Where kinds can mix, NumPy would turn a yes among numbers into 1.0.
    if listed or (given.dtype.kind == "O" and given.ndim == 1):
        numbers = [_number(value) for value in given]
        if None in numbers:
            raise ValueError(refusal)
        given = np.array(numbers)
    if given.dtype.kind not in "iuf" or given.dtype.itemsize > 8:
        raise ValueError(refusal)
    return np.array(given, dtype=np.float64)


def _every_age(values: object, name: str) -> np.ndarray:
    """A copy of ``values`` with one chance for each of the ages 0-120."""
    chances = _plain(values)
    if chances.shape != (MAX_AGE + 1,):
        raise ValueError(f"{name} must cover ages 0-{MAX_AGE}")
    if not ((chances >= 0.0) & (chances <= 1.0)).all():
        raise ValueError(f"{name} must lie in [0, 1], none missing")
    return chances


def _own(value: Any) -> Any:
    """A copy of ``value`` that shares no list, mapping or array with it."""
    if isinstance(value, Mapping):
        return {key: _own(item) for key, item in value.items()}
    if type(value) in (list, tuple):
        return type(value)(_own(item) for item in value)
    return copy.deepcopy(value)


def _number(value: object) -> int | float | None:
    """``value`` as Python's own integer or float, ``None`` for the rest.

    NumPy counts a length of time as an integer, and Python counts a yes
    as one, so this goes by what a value is and not by what it stands for.
    """
    if isinstance(value, np.generic) and value.dtype.kind in "iuf":
        value = value.item()
    return value if type(value) in (int, float) else None


def _whole_ages(ages: pd.Series) -> np.ndarray:
    """``ages`` as integers, with 120 for every age from 120 on.

    Text, decimals, yes or no and lengths of time refuse: turned into a
    float, ``"64.999999999999999"`` would count as 65.
    """
    refusal = "mortality ages must be whole numbers, and none missing"
    if ages.dtype.kind == "O":
        numbers = [_number(age) for age in ages]
        # Whole before the cap: 120.5 and infinity would turn into 120.
        if not all(age is not None and age % 1 == 0 for age in numbers):
            raise ValueError(refusal)
        given = np.array(
            [min(age, MAX_AGE) for age in numbers], dtype=np.float64
        )
    elif ages.dtype.kind in "iuf":
        given = ages.to_numpy(dtype=np.float64, na_value=np.nan)
    else:
        raise ValueError(refusal)
    if not (np.isfinite(given) & (given == np.floor(given))).all():
        raise ValueError(refusal)
    if (given < 0).any():
        raise ValueError("mortality ages must be non-negative")
    return np.minimum(given, MAX_AGE).astype(np.int64)


def pad_to_max_age(q: np.ndarray) -> np.ndarray:
    """``q`` for ages 0-119 extended to 0-120 by repeating age 119.

    Both 2026 sources stop at age 119 (A5's 2004 table too); the engine's
    DI rates and mortality cells run to :data:`MAX_AGE` = 120.  The
    legacy model pads the same way (``cola_track_a.mortality``).
    """
    values = _plain(q)
    if values.ndim != 1 or values.size < 1 or values.size > MAX_AGE + 1:
        raise ValueError(f"q must be a vector of at most {MAX_AGE + 1} ages")
    padded = np.full(MAX_AGE + 1, values[-1])
    padded[: values.size] = values
    return padded


def last_birthday_chance(q: np.ndarray) -> np.ndarray:
    """Exact-age chances ``q`` (ages 0-120) at the age of the last birthday.

    On 31 December the people who are ``x`` at their last birthday are
    spread over the year between ``x`` and ``x + 1``.  The Trustees'
    definitions (``LifeTableDefinitions.pdf``) give their number as
    ``L(x) = l(x) - d(x) / 2`` from age 1 on, so their chance of dying
    within the year is ``1 - L(x + 1) / L(x)``::

        1 - (1 - q(x)) * (1 - q(x + 1) / 2) / (1 - q(x) / 2)

    The code uses the same number in a form that keeps very small chances:
    ``(q(x) + (1 - q(x)) * q(x + 1)) / (2 - q(x))``.  A constant chance
    stays what it is.

    Age 120, the last one, keeps its chance.  **Age 0 keeps it too:** no
    newborn dies in the birth year in the projection, and the published
    ``q(0)`` a year later makes up for that.
    """
    values = _every_age(q, "q")
    out = values.copy()
    here, following = values[1:-1], values[2:]
    out[1:-1] = (here + (1.0 - here) * following) / (2.0 - here)
    return out


def splice_cola_percent(
    realized: COLASeries,
    projected_percent: Mapping[int, float],
    *,
    label: str,
) -> COLASeries:
    """Realized history with ``projected_percent`` from its first year on.

    Percentages become fractions rounded to ten decimals, as the legacy
    constructor (``cola_track_a.runner.tr2008_baseline_cola``) does, and
    :func:`~populace_dynamics.scenario_benefits.extend_cola_series`
    splices them (consecutive years, no gap, fractions in [0, 1)).
    """
    projected = {
        int(year): round(float(percent) / 100.0, 10)
        for year, percent in projected_percent.items()
    }
    return sb.extend_cola_series(realized, projected, projection_label=label)


def replace_awi(
    params: SSAParameters,
    awi: Mapping[int, float],
    *,
    revision_suffix: str,
) -> SSAParameters:
    """``params`` with NAWI replaced by ``awi`` for every year it covers.

    Years before the first year of ``awi`` keep ``params``'s series (the
    legacy ``tr2008_ssa_parameters`` rule); ``awi`` must cover
    consecutive years with positive finite amounts.
    """
    years = sorted(int(year) for year in awi)
    if not years or years != list(range(years[0], years[-1] + 1)):
        raise ValueError("awi must cover consecutive years")
    for year in years:
        amount = float(awi[year])
        if not np.isfinite(amount) or amount <= 0.0:
            raise ValueError(f"AWI for {year} must be positive and finite")
    nawi = {
        year: value for year, value in params.nawi.items() if year < years[0]
    }
    nawi.update({year: float(awi[year]) for year in years})
    return dataclasses.replace(
        params,
        nawi=dict(sorted(nawi.items())),
        pe_us_revision=f"{params.pe_us_revision}+{revision_suffix}",
    )


@dataclass(frozen=True)
class BaselineYearAwareMortality:
    """Population death probabilities by single age, sex and year.

    ``qx_by_year[year][sex]`` is a read-only vector for ages 0-120.  See
    the module docstring for the age and year convention.  ``age_footing``
    has no default: whoever builds a model says whether its chances are
    for people at their last birthday or for people of an exact age.  The
    model never converts.  It copies what it's given, so a later change
    to that doesn't reach it.
    """

    baseline: str
    qx_by_year: Mapping[int, Mapping[str, np.ndarray]]
    age_footing: str
    bands: tuple[tuple[int, int], ...] = SINGLE_YEAR_AGE_BANDS
    provenance: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if tuple(self.bands) != SINGLE_YEAR_AGE_BANDS:
            raise ValueError("bands must be the single-year age bands")
        object.__setattr__(self, "bands", SINGLE_YEAR_AGE_BANDS)
        # An array of one word equals the word, and can change later.
        if type(self.baseline) is not str:
            raise ValueError("baseline must be a plain string")
        footing = self.age_footing
        if type(footing) is not str or footing not in AGE_FOOTINGS:
            raise ValueError(
                f"age_footing must be one of {AGE_FOOTINGS}, not "
                f"{footing!r}"
            )
        frozen: dict[int, Mapping[str, np.ndarray]] = {}
        for year, by_sex in self.qx_by_year.items():
            if set(by_sex) != set(SEXES):
                raise ValueError(f"q for {year} must cover {SEXES}")
            arrays = {}
            for sex in SEXES:
                array = _every_age(by_sex[sex], f"{year} {sex} q")
                array.setflags(write=False)
                arrays[sex] = array
            frozen[int(year)] = MappingProxyType(arrays)
        object.__setattr__(self, "qx_by_year", MappingProxyType(frozen))
        object.__setattr__(
            self, "provenance", MappingProxyType(_own(dict(self.provenance)))
        )

    @property
    def years(self) -> tuple[int, ...]:
        return tuple(sorted(self.qx_by_year))

    def probabilities_for_year(
        self, frame: pd.DataFrame, year: int
    ) -> np.ndarray:
        """Death probabilities in ``year`` for the frame's rows."""
        missing = {"age", "sex"} - set(frame.columns)
        if missing:
            raise ValueError(
                f"mortality frame is missing columns {sorted(missing)}"
            )
        try:
            by_sex = self.qx_by_year[int(year)]
        except KeyError as error:
            raise KeyError(
                f"no {self.baseline} mortality for {year}; load the model "
                "for every projection year"
            ) from error
        index = _whole_ages(frame["age"])
        sex = frame["sex"].astype(str).to_numpy()
        out = np.full(len(frame), np.nan)
        for label in SEXES:
            rows = sex == label
            out[rows] = by_sex[label][index[rows]]
        if np.isnan(out).any():
            unknown = sorted(set(sex[np.isnan(out)]))
            raise ValueError(f"unknown mortality sex labels {unknown}")
        return out

    def __call__(
        self, frame: pd.DataFrame, context: PeriodContext
    ) -> np.ndarray:
        return self.probabilities_for_year(frame, context.year)


@runtime_checkable
class Baseline(Protocol):
    """What a selectable projection baseline supplies.

    ``name`` is the registry key, ``vintage`` a human-readable label of
    the sources' vintage.  ``claim_table_max_year`` is the last claim-age
    table row the projection may read (every later year snaps to it).
    """

    name: str
    vintage: str
    claim_table_max_year: int

    def cola_rates(self, first: int, last: int) -> COLASeries:
        """Determination-year COLA fractions, realized history to ``last``.

        The series starts at the realized history's first year (1979) and
        is consecutive through ``last``.  ``first`` is the caller's first
        rate year (the A1 section 4 splice year, ``TrackAConfig.
        tr2008_first_rate_year``): the legacy baseline takes TR2008's
        rates from it on.  Every 2026 baseline instead keeps the
        committed history through 2022 and the realized V.C1 rows through
        the last actual determination year (2025) whatever ``first`` is,
        so its path does not depend on ``first``.
        """
        ...

    def cpiw_growth(self, year: int) -> float:
        """Annual-average CPI-W growth in ``year``, percent."""
        ...

    def awi(self, first: int, last: int) -> dict[int, float]:
        """AWI in dollars for every year ``first..last``."""
        ...

    def ssa_parameters(self, params: SSAParameters) -> SSAParameters:
        """``params`` with NAWI replaced by the baseline's AWI.

        Years from :data:`AWI_FIRST_REPLACED_YEAR` take the baseline's
        AWI (``dataclasses.replace(params, nawi=...)``); earlier years
        keep ``params``'s series.
        """
        ...

    def qx(self, year: int) -> dict[str, np.ndarray]:
        """Death probabilities by sex for exact ages 0-120 in ``year``.

        The 2026 baselines return published chances at exact ages, with
        age 120 filled from 119; the CBO's deaths per 1,000 people are
        read as such chances.  The baseline of 2008 returns its derived
        chances.  :meth:`population_mortality` is what a projection
        applies to people.
        """
        ...

    def population_mortality(self, years: range) -> Any:
        """A year-aware single-age model covering every year in ``years``.

        The 2026 baselines give chances at the age of the last birthday
        (:func:`last_birthday_chance`); the legacy baseline keeps the
        finished runs' exact-age chances.
        """
        ...

    def tfr(self, year: int) -> float:
        """Period total fertility rate in ``year``, births per woman."""
        ...

    def asfr(self, year: int) -> dict[int, float]:
        """Births per woman at single ages 14-49 in ``year``."""
        ...

    def claim_pmf(self) -> dict[tuple[str, int], dict[int, float]]:
        """Claim-age PMFs by (sex, entitlement year), every table row."""
        ...

    def di_rates(
        self, spec: DIEntitlementSpec | None = None
    ) -> DIEntitlementRates:
        """DI incidence, recovery and death rates for ``spec``."""
        ...

    def value_sources(self, year: int) -> dict[str, str]:
        """Source tag of every series' value in ``year`` (derived tagged)."""
        ...

    def provenance(self) -> dict[str, Any]:
        """Sources, SHA-256 of every file read, splices and gaps."""
        ...
