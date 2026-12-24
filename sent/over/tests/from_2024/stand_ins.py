"""Invented law and figures for the tests, and stand-ins for three steps.

The stand-ins know linked people only. ``stand_in_pay`` raises every amount,
and moves or ends disability amounts, but nobody else's.
"""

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
from populace_dynamics.engine.loop import MaritalStepResult
from populace_dynamics.ss.params import SSAParameters

MARRIAGE = [
    "marital_status",
    "spouse_person_id",
    "no_link_reason",
    "partner_died_year",
    "late_spouse_person_id",
    "survivor_outcome",
]
RAISED = [
    "monthly_retirement",
    "monthly_disability",
    "monthly_survivors",
    "monthly_dependents",
    "full_benefit",
    "partner_full_benefit",
]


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


def stand_in_mark_deaths(before, survivors, year) -> pd.DataFrame:
    out = survivors.copy()
    spouse = out["spouse_person_id"]
    gone = spouse.notna() & ~spouse.isin(out["person_id"])
    out.loc[gone, "partner_died_year"] = year
    return out


def stand_in_marriage_step(
    frame, context, rng, *, death_rate, partner_age_gap
) -> MaritalStepResult:
    """Widows the linked. Its rows come in another order than the table's."""
    out = frame[["person_id", "year", *MARRIAGE]].copy()
    new = (out["partner_died_year"] == context.year).fillna(False).astype(bool)
    out.loc[new, "late_spouse_person_id"] = out.loc[new, "spouse_person_id"]
    out.loc[new, "spouse_person_id"] = pd.NA
    out.loc[new, "marital_status"] = "widowed"
    out.loc[new, "survivor_outcome"] = "waiting"
    return MaritalStepResult(sim_years=out[::-1], births=pd.DataFrame())


def stand_in_new_widow(row, *, params) -> tuple[float, str]:
    return row.monthly_survivors, "waiting"


def stand_in_pay(
    frame, context, rng, *, increase, new_widow, changes
) -> pd.DataFrame:
    year, out = context.year, frame.copy()
    out[RAISED] *= 1 + increase(year - 1)
    old = out.copy()
    moved = out["di_conversion_year"].eq(year).fillna(False).astype(bool)
    ended = out["di_recovery_year"].eq(year).fillna(False).astype(bool)
    out.loc[moved, "monthly_retirement"] += out["monthly_disability"]
    out.loc[moved | ended, "monthly_disability"] = 0.0
    single = moved & (out["worker_type"] == "disabled_worker")
    out.loc[single, "worker_type"] = "retired_worker"
    out.loc[ended, "worker_type"] = "none"
    out.loc[ended, "claim_state"] = "not_yet"
    out.loc[ended, ["full_benefit", "claim_factor"]] = np.nan
    listed = []
    for kind, reason, rows in (
        ("retirement", "converted", moved),
        ("disability", "converted", moved),
        ("disability", "recovered", ended),
    ):
        listed.append(
            pd.DataFrame(
                {
                    "person_id": out.loc[rows, "person_id"],
                    "year": year,
                    "kind": kind,
                    "reason": reason,
                    "before": old.loc[rows, f"monthly_{kind}"],
                    "after": out.loc[rows, f"monthly_{kind}"],
                }
            )
        )
    changes[year] = pd.concat(listed, ignore_index=True)
    return out
