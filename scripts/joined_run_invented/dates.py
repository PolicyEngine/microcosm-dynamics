"""Each person's dates under one law, from the book and nothing else."""

from __future__ import annotations

import pandas as pd
from joined_run_invented.book import Lives

from populace_dynamics.claiming import months_early, months_late
from populace_dynamics.disability_conversion import conversion_claim_age_months
from populace_dynamics.ss.params import SSAParameters

COLUMNS = {
    "person_id": "int64",
    "retire": "Int64",
    "disable": "Int64",
    "convert": "Int64",
    "early": "int64",
    "late": "int64",
}


def known(value: object) -> int | None:
    """A value of the book, or None where it is missing."""
    return None if pd.isna(value) else int(value)


def plan_month(born: int, claim_age_months: int) -> int:
    """The first month of the planned claim, to the month."""
    return born + claim_age_months


def event_dates(lives: Lives, law: SSAParameters) -> pd.DataFrame:
    """The months of retirement, disability and conversion; missing is never.

    ``early`` and ``late`` are the months by which the claim comes before or
    after full retirement age (42 U.S.C. 402(q) and (w)). Someone who dies
    before claiming earned credits up to the death. A disability benefit has
    neither: it becomes a retirement benefit of the same amount at that law's
    full retirement age.
    """
    rows = []
    for person in lives.people.itertuples(index=False):
        born, year = person.birth_month, person.birth_month // 12
        death, plan = known(person.death_month), known(person.claim_age_months)
        retire = convert = None
        early = late = 0
        disable = known(person.award_month)
        if disable is not None:
            # An award comes before 62, so the plan never took effect.
            convert = born + conversion_claim_age_months(year, law)
            if death is not None and convert >= death:
                convert = None
        else:
            if plan is not None:
                retire = plan_month(born, plan)
            if death is not None and (retire is None or retire >= death):
                retire = None
                late = months_late(death - born, year, law)
            elif plan is not None:
                early = months_early(plan, year, law)
                late = months_late(plan, year, law)
        rows.append((person.person_id, retire, disable, convert, early, late))
    return pd.DataFrame(rows, columns=list(COLUMNS)).astype(COLUMNS)
