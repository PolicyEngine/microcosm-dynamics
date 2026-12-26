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
growth is a percentage; whoever wants COLAs in percent takes
:meth:`~populace_dynamics.benefit_parameter_path.BenefitParameterPath.\
december_percent`; AWI is dollars; ``q`` is a one-year death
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
years old, while a published ``q(x)`` is for somebody exactly ``x`` years
old.  The model names the footing of its chances (``age_footing``), and
the 2026 baselines convert theirs with :func:`last_birthday_chance`.
"""

from __future__ import annotations

import dataclasses
import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any, Protocol, runtime_checkable

import numpy as np
import pandas as pd

from populace_dynamics import benefit_parameter_path as law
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
    "with_projected_bases",
]

SEXES: tuple[str, ...] = ("female", "male")
#: What age ``x`` means in a vector of death chances: the age at the last
#: birthday (people between ``x`` and ``x + 1``) or exactly ``x``.
AGE_FOOTINGS: tuple[str, ...] = ("last_birthday", "exact")
#: The provenance text of a model on the ``"last_birthday"`` footing.
LAST_BIRTHDAY_CONVENTION = (
    "start-of-year age at the last birthday (year - 1 - birth_year); "
    "published exact-age q converted by baselines.base."
    "last_birthday_chance, age 0 as published"
)
#: Every baseline replaces the oracle's NAWI from this year on and keeps
#: the oracle's (policyengine-us) realized series before it.  It is the
#: legacy baseline's year (TR2008 V.C1 starts its AWI rows in 1975,
#: ``cola_track_a.runner``), kept for the 2026 baselines so that every
#: baseline shares the pre-1975 series and differs only by vintage.
AWI_FIRST_REPLACED_YEAR = 1975
#: What a 2026 baseline's provenance says about the taxable maximum.
TAXABLE_MAXIMUM_SPLICE = (
    f"the given list through {law.LAST_PUBLISHED_YEAR}; after that 42 U.S.C. "
    "430(a) and (b) on this baseline's own AWI and COLA path "
    "(baselines.base.with_projected_bases), not SSA's announced 192,300 "
    "for 2027"
)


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

    NumPy hands out what stands behind a mask, so a masked chance would
    count as a known one.  A decimal number just above 1 would turn into 1
    before anybody checks it, so chances are integers or ordinary floats.
    """
    if np.ma.getmaskarray(values).any():
        raise ValueError("a chance is masked")
    given = np.asarray(values)
    if given.dtype.kind not in "iuf" or given.dtype.itemsize > 8:
        raise ValueError("chances must be integers or floats")
    return np.array(given, dtype=np.float64)


def _is_number(value: object) -> bool:
    """Whether ``value`` is an integer or a float, and not a yes or no."""
    return isinstance(
        value, (int, float, np.integer, np.floating)
    ) and not isinstance(value, bool)


def _whole_ages(ages: pd.Series) -> np.ndarray:
    """``ages`` as integers, with 120 for every age from 120 on.

    Text, decimals, yes or no and lengths of time refuse: turned into a
    float, ``"64.999999999999999"`` would count as 65.
    """
    refusal = "mortality ages must be whole numbers, and none missing"
    if ages.dtype.kind == "O":
        if not all(map(_is_number, ages)):
            raise ValueError(refusal)
        given = np.array([min(age, MAX_AGE) for age in ages], dtype=np.float64)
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
    values = _plain(q)
    if values.shape != (MAX_AGE + 1,):
        raise ValueError(f"q must cover ages 0-{MAX_AGE}")
    if (
        not np.isfinite(values).all()
        or ((values < 0.0) | (values > 1.0)).any()
    ):
        raise ValueError("q must lie in [0, 1]")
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


def _check_listed_bases(
    params: SSAParameters,
    wages: Mapping[int, float],
    increases: Mapping[int, float],
) -> None:
    """Refuse a listed base of 1995 to 2026 that isn't the law's.

    ``wage_base`` lists changes only, so a year that it doesn't name isn't
    compared.
    """
    first = law._BASE_YEAR + 1
    listed = {
        year: amount
        for year, amount in params.wage_base.items()
        if first <= year <= law.LAST_PUBLISHED_YEAR
    }
    base, differ = law._BASE_AMOUNT, {}
    for year in range(first, max(listed, default=0) + 1):
        base = _next_base(base, year, wages, increases)
        if listed.get(year, base) != base:
            differ[year] = (listed[year], base)
    if differ:
        raise law.ParameterPathRefusal(
            "published_base_differs",
            f"listed and lawful taxable maximums by year: {differ}",
        )


def _next_base(
    prior: int,
    year: int,
    wages: Mapping[int, float],
    increases: Mapping[int, float],
) -> int:
    """The taxable maximum of ``year`` by law, given the one before.

    ``wages`` and ``increases`` are plain dictionaries, so that a year they
    don't name is missing and not zero.  An increase of NaN or None is
    missing too.
    """
    try:
        wage, rate = wages[year - 2], increases[year - 1]
    except LookupError as error:
        raise law.ParameterPathRefusal(
            "baseline_too_short",
            f"the taxable maximum of {year} needs the wage index of "
            f"{year - 2} and the increase of December {year - 1}; "
            f"{error} is missing",
        ) from error
    if not _is_number(rate) or not np.isfinite(rate):
        raise law.ParameterPathRefusal(
            "baseline_too_short",
            f"the taxable maximum of {year} needs the increase of December "
            f"{year - 1} as a finite number, not {rate!r}",
        )
    return law.contribution_base(
        prior, law._wage(wage), law._percent(float(rate))
    )


def with_projected_bases(
    params: SSAParameters,
    awi: Mapping[int, float],
    increases: COLASeries,
    *,
    revision_suffix: str,
) -> SSAParameters:
    """:func:`replace_awi`, and a taxable maximum that follows ``awi``.

    Listed bases through 2026, the last published year, stay.  From 2027
    to the last year of ``awi`` each year gets
    :func:`~populace_dynamics.benefit_parameter_path.contribution_base`
    from the base before it, the wage index two years back and the benefit
    increase of the December before (42 U.S.C. 430(a) and (b)).  Listed
    bases after 2026 go, because they follow another wage path.

    ``increases`` is a :class:`~populace_dynamics.estimates.parameters.
    COLASeries`, so fractions by determination year; a plain mapping is
    refused, because its unit is unknown.  Raises
    :class:`~populace_dynamics.benefit_parameter_path.ParameterPathRefusal`
    with the reason ``baseline_too_short`` if ``awi`` leaves out a year
    between its first and its last, or if a needed wage index or increase
    is missing, also from a dictionary that gives missing years a default,
    or if a needed increase is NaN, None, infinite or no number at all;
    and with ``published_base_differs`` if a listed base from 1995 to 2026
    isn't the law's.  An ``awi`` without any year, or with an amount that
    isn't positive, is :func:`replace_awi`'s ordinary ``ValueError``.
    """
    if not isinstance(increases, COLASeries):
        raise TypeError("increases must be a COLASeries (fractions)")
    # Reading a missing year from a defaultdict gives its default and adds
    # the year to the caller's data.  A plain copy does neither.
    wages, rates = dict(awi), dict(increases)
    covered = {int(year) for year in wages}
    first, last = min(covered, default=0), max(covered, default=0)
    gap = sorted(set(range(first, last)) - covered)
    if gap:
        raise law.ParameterPathRefusal(
            "baseline_too_short",
            f"the wage index from {first} to {last} leaves out {gap}",
        )
    replaced = replace_awi(params, wages, revision_suffix=revision_suffix)
    _check_listed_bases(params, wages, rates)
    last_published = law.LAST_PUBLISHED_YEAR
    bases = {
        year: amount
        for year, amount in sorted(params.wage_base.items())
        if year <= last_published
    }
    if not bases:
        raise law.ParameterPathRefusal(
            "published_base_differs",
            f"the list has no taxable maximum for {last_published}",
        )
    base = bases[max(bases)]
    base = int(base) if base == int(base) else base
    for year in range(last_published + 1, last + 1):
        base = _next_base(base, year, wages, rates)
        bases[year] = float(base)
    return dataclasses.replace(replaced, wage_base=bases)


@dataclass(frozen=True)
class BaselineYearAwareMortality:
    """Population death probabilities by single age, sex and year.

    ``qx_by_year[year][sex]`` is a read-only vector for ages 0-120.  See
    the module docstring for the age and year convention.  ``age_footing``
    has no default: whoever builds a model says whether its chances are
    for people at their last birthday or for people of an exact age.  The
    model never converts.
    """

    baseline: str
    qx_by_year: Mapping[int, Mapping[str, np.ndarray]]
    age_footing: str
    bands: tuple[tuple[int, int], ...] = SINGLE_YEAR_AGE_BANDS
    provenance: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if tuple(self.bands) != SINGLE_YEAR_AGE_BANDS:
            raise ValueError("bands must be the single-year age bands")
        if self.age_footing not in AGE_FOOTINGS:
            raise ValueError(
                f"age_footing must be one of {AGE_FOOTINGS}, not "
                f"{self.age_footing!r}"
            )
        frozen: dict[int, Mapping[str, np.ndarray]] = {}
        for year, by_sex in self.qx_by_year.items():
            if set(by_sex) != set(SEXES):
                raise ValueError(f"q for {year} must cover {SEXES}")
            arrays = {}
            for sex in SEXES:
                array = _plain(by_sex[sex])
                if array.shape != (MAX_AGE + 1,):
                    raise ValueError(
                        f"{year} {sex} q must cover ages 0-{MAX_AGE}"
                    )
                if (
                    not np.isfinite(array).all()
                    or ((array < 0.0) | (array > 1.0)).any()
                ):
                    raise ValueError(f"{year} {sex} q must lie in [0, 1]")
                array.setflags(write=False)
                arrays[sex] = array
            frozen[int(year)] = MappingProxyType(arrays)
        object.__setattr__(self, "qx_by_year", MappingProxyType(frozen))
        object.__setattr__(
            self, "provenance", MappingProxyType(dict(self.provenance))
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

        The rates are unrounded fractions.  Whoever wants a December's
        increase in percent takes ``december_percent(year)`` of
        :class:`~populace_dynamics.benefit_parameter_path.
        BenefitParameterPath`: exact, and rounded to a tenth as the law
        does (42 U.S.C. 415(i)(1)(D)). It starts in 1983, because earlier
        increases took effect in June.
        """
        ...

    def cpiw_growth(self, year: int) -> float:
        """Annual-average CPI-W growth in ``year``, percent."""
        ...

    def awi(self, first: int, last: int) -> dict[int, float]:
        """AWI in dollars for every year ``first..last``."""
        ...

    def ssa_parameters(self, params: SSAParameters) -> SSAParameters:
        """``params`` with the baseline's AWI and later taxable maximums.

        Years from :data:`AWI_FIRST_REPLACED_YEAR` take the baseline's
        AWI (``dataclasses.replace(params, nawi=...)``); earlier years
        keep ``params``'s series.  The 2026 baselines also project the
        taxable maximum after 2026 (:func:`with_projected_bases`); the
        legacy baseline keeps the list as given, as the finished runs do.
        """
        ...

    def qx(self, year: int) -> dict[str, np.ndarray]:
        """Death probabilities by sex for exact ages 0-120 in ``year``.

        As published.  :meth:`population_mortality` is what a projection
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
