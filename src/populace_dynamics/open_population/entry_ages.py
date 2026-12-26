"""Date survey ages on 31 December before the survey year.

The survey gives a completed age, so a draw decides who was a year younger
on that day (``attained_ages`` in acs_bridge.py). The entry year limits the
draw: whoever had already arrived had already been born. Somebody aged 0 at
the interview who entered in an earlier year was alive on that 31 December
and stays at 0.

immigrant_families.py, which gives a run its arrivals, and
immigration_gate_cells.py, which checks them, both call this function. So a
person has the same age in both.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from populace_dynamics.open_population.acs_bridge import (
    AttainedAgeRule,
    InvalidAttainedAgeRule,
    attained_ages,
)


def entry_ages(
    persons: pd.DataFrame, rule: AttainedAgeRule, *, year: int, seed: int
) -> np.ndarray:
    """Return each person's age on 31 December before the survey ``year``.

    Pass a whole file from ``AcsYear.persons``, because a draw belongs to a
    row. The draw that makes somebody of age ``a`` a year younger puts the
    birth in ``year - a``. Whoever entered before that year keeps ``a``.
    Nobody else's draw changes, and a missing entry year limits nothing.

    Another date, or an ``older_share`` above 0, is refused, because the
    limit holds for 31 December before the survey year alone. An entry
    before ``year - a - 1`` precedes every birth that the age allows. That
    record isn't corrected here: the person keeps ``a``.
    """
    ages = attained_ages(persons["age"], rule, year=year, seed=seed)
    if (rule.month, rule.day) != (12, 31) or rule.older_share > 0:
        raise InvalidAttainedAgeRule(
            "entry ages are those of 31 December before the survey year"
        )
    completed = persons["age"].to_numpy(dtype=np.int64)
    entry = persons["entry_year"].to_numpy(dtype=np.int64, na_value=year)
    return np.where(entry < year - completed, completed, ages)
