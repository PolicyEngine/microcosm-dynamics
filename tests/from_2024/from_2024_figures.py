"""Invented law and figures for the tests, and deaths from a list."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from populace_dynamics.engine.di_entitlement_rates import (
    MAX_AGE,
    DIEntitlementRates,
    DIEntitlementSpec,
)
from populace_dynamics.ss.params import SSAParameters


def todays_law() -> SSAParameters:
    """Invented wages with the full retirement ages of 42 U.S.C. 416(l)."""
    full_age = {1900: 780, 1938: 782, 1939: 784, 1940: 786, 1941: 788}
    full_age |= {1942: 790, 1943: 792, 1955: 794, 1956: 796, 1957: 798}
    full_age |= {1958: 800, 1959: 802, 1960: 804}
    credit = {1900: 0.01, 1917: 0.03, 1925: 0.035, 1927: 0.04, 1929: 0.045}
    credit |= {1931: 0.05, 1933: 0.055, 1935: 0.06, 1937: 0.065}
    credit |= {1939: 0.07, 1941: 0.075, 1943: 0.08}
    return SSAParameters(
        nawi={y: 2800 * 1.04 ** (y - 1951) for y in range(1951, 2061)},
        wage_base={1951: 1e9},
        pia_factors=(0.9, 0.32, 0.15),
        fra_months_by_birth_year=list(full_age.items()),
        early_monthly_rates=(5 / 900, 5 / 1200),
        early_first_bracket_months=36,
        delayed_credit_by_birth_year=list(credit.items()),
        pe_us_revision="INVENTED DATA - NOT A COMPARISON",
    )


def recovery_rates(women=(), men=()) -> DIEntitlementRates:
    """Whoever is of one of these ages at the last year's end recovers."""
    shape = (2, MAX_AGE + 1)
    recovery = np.zeros(shape)
    recovery[0, list(women)] = recovery[1, list(men)] = 1.0
    return DIEntitlementRates(
        spec=DIEntitlementSpec(),
        # The run has to leave these out: nobody gets a new award.
        incidence=np.ones(shape),
        recovery_attained=recovery,
        death_attained=np.zeros(shape),
        population_reference_death=np.full(shape, 0.01),
        recovery_select=None,
        death_select=None,
        recovery_level_factor=1.0,
        death_level_factor=1.0,
    )


def nobody_dies(year: int, age: int, sex: str) -> float:
    return 0.0


@dataclass
class InventedTables:
    """Increases in percent and chances of death, and what was asked for."""

    percent: dict[int, float]
    chance: Callable[[int, int, str], float] = nobody_dies
    asked: set[tuple] = field(default_factory=set)

    def increase(self, year: int) -> float:
        self.asked.add((year,))
        return self.percent[year]

    def death_rate(self, year: int, age: int, sex: str) -> float:
        self.asked.add((year, age, sex))
        return self.chance(year, age, sex)


def listed_deaths(frame, context, rng, *, deaths) -> pd.DataFrame:
    """A deaths step that reads the year's dead from a list."""
    dead = frame["person_id"].isin(deaths.get(context.year, []))
    return frame[~dead].reset_index(drop=True)
