"""Put the earnings table and the earnings groups into the mortality engine.

:func:`earnings_mortality` wraps the Trustees' 2026 death probabilities in
:class:`~populace_dynamics.mortality_ses.DifferentialMortality` with one
run's coefficients, and :func:`add_mortality_categories` gives a frame the
three columns that it reads. Education and race have one category each and
change nobody's chance of dying.

Nothing here is wired into a projection. The ratios are calibrated, not
validated: they reproduce a printed table, and nobody has tested yet whether
they predict deaths.
"""

from __future__ import annotations

from collections.abc import MutableMapping

import pandas as pd

from populace_dynamics.baselines.base import BaselineYearAwareMortality
from populace_dynamics.baselines.tr2026_intermediate import TR2026Intermediate
from populace_dynamics.data import tr2026
from populace_dynamics.engine.di_entitlement_rates import (
    DIEntitlementRates,
    DIEntitlementSpec,
)

from .earnings_groups import EarningsGroups, earnings_categories
from .earnings_ratios import FIRST_YEAR, LAST_YEAR, NONE, NOT_MODELED
from .model import DifferentialMortality
from .specification import (
    HoldLastCoefficientPath,
    RelativeRiskSpec,
    RiskDimension,
)

__all__ = [
    "COLUMNS",
    "add_mortality_categories",
    "average_wages",
    "earnings_mortality",
    "earnings_specification",
    "trustees_mortality",
]

#: The frame column that holds each dimension's category.
COLUMNS = {
    "lifetime_earnings": "earnings_group",
    "education": "education_mortality",
    "race_hispanic_origin": "race_mortality",
}
_REFERENCES = {
    "lifetime_earnings": NONE,
    "education": NOT_MODELED,
    "race_hispanic_origin": NOT_MODELED,
}


def earnings_specification(coefficients: pd.DataFrame) -> RelativeRiskSpec:
    """The engine's specification for one run's coefficients.

    A person without a category stops the run: the rule is ``refuse``, so a
    slip in the sorting can't hide behind the average.
    """
    dimensions = []
    for name, column in COLUMNS.items():
        rows = coefficients.loc[coefficients["dimension"].eq(name)]
        dimensions.append(
            RiskDimension(
                name=name,
                column=column,
                categories=tuple(rows["category"].unique()),
                reference=_REFERENCES[name],
            )
        )
    return RelativeRiskSpec(
        dimensions=tuple(dimensions),
        path=HoldLastCoefficientPath(coefficients),
        unclassified_rule="refuse",
    )


def trustees_mortality(
    first: int = FIRST_YEAR, last: int = LAST_YEAR
) -> BaselineYearAwareMortality:
    """The 2026 Trustees' chances by age, sex and year.

    Their table ends at age 119, and age 120 takes the chance at 119.
    """
    if not FIRST_YEAR <= first <= last <= LAST_YEAR:
        raise ValueError(f"years must lie in {FIRST_YEAR}-{LAST_YEAR}")
    return TR2026Intermediate().population_mortality(range(first, last + 1))


def average_wages() -> dict[int, float]:
    """The national average wage by year in the 2026 Trustees' report."""
    return {
        entry.year: entry.amount for entry in tr2026.awi(1970, LAST_YEAR)
    }


def earnings_mortality(
    coefficients: pd.DataFrame,
    *,
    weight_column: str | None,
    di_configuration: DIEntitlementRates | DIEntitlementSpec | None = None,
    baseline: BaselineYearAwareMortality | None = None,
    cell_log: MutableMapping[int, pd.DataFrame] | None = None,
) -> DifferentialMortality:
    """The engine with one run's coefficients around the Trustees' chances.

    ``coefficients`` is one table of
    :class:`~populace_dynamics.mortality_ses.earnings_ratios.EngineTables`.
    ``weight_column`` and ``di_configuration`` are the run's own, the same
    that its disability part uses: that part, not this model, sets the rates
    of disabled workers. ``baseline`` can hold fewer years than the default
    of 2010 to 2100.
    """
    return DifferentialMortality(
        trustees_mortality() if baseline is None else baseline,
        earnings_specification(coefficients),
        weight_column=weight_column,
        di_configuration=di_configuration,
        cell_log=cell_log,
    )


def add_mortality_categories(
    frame: pd.DataFrame, groups: EarningsGroups
) -> pd.DataFrame:
    """A copy of ``frame`` with the three columns that the engine reads.

    ``groups`` must be the sorting for the year in which people face the
    chance of dying; the frame needs ``person_id`` and ``birth_year``.
    """
    return frame.assign(
        **{
            COLUMNS["lifetime_earnings"]: earnings_categories(frame, groups),
            COLUMNS["education"]: NOT_MODELED,
            COLUMNS["race_hispanic_origin"]: NOT_MODELED,
        }
    )
