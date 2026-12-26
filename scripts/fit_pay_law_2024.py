"""Fit an earnings law whose last year is 2024, on made-up people.

INVENTED DATA from end to end, and not a result. The joined run starts in
2024, and :func:`populace_dynamics.joined.pay_start_2024.generator_for` takes
only a law fitted up to that year. This script makes up a panel, with a seed
of its own, and fits both laws on it: the forward law for ages 25 to 64 and
the one for 65 to 69. No person of the run gets in: nothing here takes a
person, and the run's own seed is refused.

The forward law needs populace-fit, which has an environment of its own::

    python scripts/fit_pay_law_2024.py --run-seed 1 --out law.pickle

A program that loads the file needs ``scripts/`` on its path.

The wages are those of the invented families in ``joined_run_invented``,
which the joined run follows too. Nobody fits a law for real people yet.
"""

from __future__ import annotations

import argparse
import pickle
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from joined_run_invented.families import todays_law

from populace_dynamics.engine.forward_earnings import (
    AGE_MIN,
    ForwardEarningsFit,
    QRFModelFactory,
    fit_forward_earnings,
)
from populace_dynamics.joined.pay_start_2024 import (
    START,
    reference_group,
    wages_of,
)
from populace_dynamics.joined.run_calendar import JoinedRunError, plain_int
from populace_dynamics.older_earnings import (
    LAST_AGE,
    OlderEarningsLaw,
    fit_older_earnings,
)

__all__ = ["FIT_SEED", "PayLaw", "fit_pay_law", "made_up_panel"]

HEADING = "INVENTED DATA, NOT A RESULT"
#: The seed of the made-up panel and of its fit, never that of a run.
FIT_SEED = 7_202_412
PEOPLE = 3_000
#: Every second year, as the law draws.
YEARS = tuple(range(START - 20, START + 1, 2))
#: The first year of the rows from which the law for 65 to 69 is fitted.
FIRST_YEAR = 2008
MINIMUM_PEOPLE = 20


@dataclass(frozen=True)
class PayLaw:
    """What the joined run needs of the fit.

    ``fitted.generator`` and ``older`` are for ``generator_for``, and
    ``reference`` is for ``law_state``.
    """

    fitted: ForwardEarningsFit
    older: OlderEarningsLaw
    reference: pd.DataFrame


def made_up_panel(
    index: Mapping[int, float], *, seed: int, people: int = PEOPLE
) -> pd.DataFrame:
    """Pay of made-up people of 25 to 69, every second year up to 2024.

    Each has a lasting level of pay and one that fades. Whoever worked two
    years before mostly works again, and from 60 on fewer do. Ages are those
    of 31 December.
    """
    people = plain_int(people, "people")
    if people < 1:
        raise JoinedRunError("NO_PEOPLE", "a panel needs somebody")
    seed = plain_int(seed, "seed")
    if seed < 0:
        raise JoinedRunError("NEGATIVE_SEED", "a seed is 0 or more")
    wages = wages_of(pd.Series(YEARS), index)
    rng = np.random.default_rng(seed)
    born = rng.integers(YEARS[0] - LAST_AGE, START - AGE_MIN + 1, people)
    weight = rng.uniform(500, 5_000, people)
    lasting = rng.normal(0, 0.6, people)
    fading = rng.normal(0, 0.4, people)
    works = rng.random(people) < 0.8
    parts = []
    for year, wage in zip(YEARS, wages, strict=True):
        age = year - born
        fading = 0.7 * fading + rng.normal(0, 0.3, people)
        stays = np.where(age < 60, 0.93, np.where(age < 65, 0.8, 0.6))
        starts = np.where(age < 60, 0.35, np.where(age < 65, 0.15, 0.08))
        works = rng.random(people) < np.where(works, stays, starts)
        level = np.exp(
            lasting + fading - 0.4 - ((age - 48) / 40) ** 2 - 0.4 * (age > 64)
        )
        parts.append(
            pd.DataFrame(
                {
                    "person_id": np.arange(1, people + 1),
                    "period": year,
                    "earnings": np.where(works, level * wage, 0.0),
                    "age": age,
                    "weight": weight,
                }
            )[(age >= AGE_MIN) & (age <= LAST_AGE)]
        )
    return pd.concat(parts, ignore_index=True)


def fit_pay_law(
    index: Mapping[int, float],
    *,
    run_seed: int,
    seed: int = FIT_SEED,
    people: int = PEOPLE,
    qrf_factory: QRFModelFactory | None = None,
) -> PayLaw:
    """Fit both laws on a made-up panel of ``seed``.

    ``index`` is the run's average wage by year, and ``run_seed`` the seed of
    its people, which can't be that of the fit. Without ``qrf_factory`` the
    chance of pay comes from populace-fit.
    """
    seed = plain_int(seed, "seed")
    if seed == plain_int(run_seed, "run_seed"):
        raise JoinedRunError(
            "SEED_OF_THE_RUN", "the fit needs another seed than the run"
        )
    panel = made_up_panel(index, seed=seed, people=people)
    fitted = fit_forward_earnings(
        panel, index, seed=seed, boundary_year=START, qrf_factory=qrf_factory
    )
    older = fit_older_earnings(
        panel,
        fitted.generator.wage_index,
        first_year=FIRST_YEAR,
        age_lead=0,
        minimum_people=MINIMUM_PEOPLE,
    )
    return PayLaw(
        fitted, older, reference_group(fitted.estimation_panel, index)
    )


def main(arguments: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=HEADING)
    parser.add_argument("--run-seed", type=int, required=True)
    parser.add_argument("--out", type=Path, required=True)
    given = parser.parse_args(arguments)
    law = fit_pay_law(todays_law().nawi, run_seed=given.run_seed)
    with given.out.open("wb") as file:
        pickle.dump(law, file)
    print(HEADING)
    print(f"seed of the fit {FIT_SEED}, of the run {given.run_seed}")
    print(f"people of 25 to 64 in the fit: {len(law.reference):,}")
    print(f"rows for the law of 65 to 69: {dict(law.older.counts)}")


if __name__ == "__main__":
    # Pickle writes down the module of ``PayLaw``. Here that's "__main__",
    # where no other program would find it.
    from fit_pay_law_2024 import main as main_by_name

    main_by_name()
