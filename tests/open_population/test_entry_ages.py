"""Test ages on 31 December before a survey year on invented people only."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.open_population.acs_bridge import (
    AttainedAgeRule,
    InvalidAttainedAgeRule,
    InvalidAttainedAges,
    attained_ages,
)
from populace_dynamics.open_population.conventions import (
    ConventionSource,
    ConventionStatus,
)
from populace_dynamics.open_population.entry_ages import entry_ages

_INVENTED = ConventionSource("invented", ConventionStatus.INVENTED)


def _rule(younger, month=12, day=31, older=0):
    return AttainedAgeRule(month, day, younger, older, _INVENTED)


def _people(*pairs):
    """Give each person an age and an entry year."""
    return pd.DataFrame(pairs, columns=["age", "entry_year"], dtype="Int64")


# Under a share of 0.5, both seeds draw the child in both years.
@pytest.mark.parametrize("year", [2009, 2012])
@pytest.mark.parametrize("seed", [0, 1])
def test_a_child_who_had_arrived_had_been_born(year, seed):
    people = _people((0, year - 1), (20, year - 1))
    for share in (0.5, 1):
        child, _ = entry_ages(people, _rule(share), year=year, seed=seed)
        assert child == 0


def test_the_entry_year_limits_the_draw_at_every_age():
    """Under a share of 1, everybody was born in 2013 less their age."""
    cases = {
        (0, 2013): -1,  # born in the survey year, like the entry
        (0, 2012): 0,
        (0, 2011): 0,  # before any birth that the age allows
        (1, 2013): 0,
        (1, 2012): 0,  # entered in the year of birth
        (1, 2011): 1,
        (5, 2008): 4,
        (5, 2007): 5,
        (30, 2012): 29,
        (0, None): -1,
        (0, pd.NA): -1,
    }
    found = entry_ages(_people(*cases), _rule(1), year=2013, seed=7)
    assert found.tolist() == list(cases.values())


def test_everybody_elses_draw_stays_as_it_was():
    rng = np.random.default_rng(20261225)
    held = 0
    for seed in range(100):
        ages = rng.integers(0, 8, 30).tolist()
        entries = rng.integers(2006, 2014, 30).tolist()
        entries = [e if rng.random() < 0.8 else None for e in entries]
        people = _people(*zip(ages, entries, strict=True))
        rule = _rule(0.4)
        drawn = attained_ages(ages, rule, year=2013, seed=seed).tolist()
        found = entry_ages(people, rule, year=2013, seed=seed).tolist()
        for age, entry, was, now in zip(
            ages, entries, drawn, found, strict=True
        ):
            birth = 2012 - was
            if was < age and entry is not None and entry < birth:
                held += 1
                assert now == age
            else:
                assert now == was
    assert held


def test_the_order_of_people_belongs_to_the_draw():
    """A person whom the entry year holds still uses up their own draw."""
    rule = _rule(0.5)
    adults = [(40, 2012)] * 20
    one = entry_ages(_people((0, 2012), *adults), rule, year=2013, seed=3)
    two = entry_ages(_people((40, 2012), *adults), rule, year=2013, seed=3)
    assert one[1:].tolist() == two[1:].tolist()


@pytest.mark.parametrize(
    ("month", "day", "older"), [(7, 1, 0), (12, 30, 0), (12, 31, 0.1)]
)
def test_the_limit_holds_for_one_date_alone(month, day, older):
    with pytest.raises(InvalidAttainedAgeRule, match="before the survey"):
        entry_ages(
            _people((0, 2012)),
            _rule(0, month, day, older),
            year=2013,
            seed=1,
        )


def test_refusals_of_the_draw_pass_through():
    with pytest.raises(InvalidAttainedAgeRule):
        entry_ages(_people((0, 2012)), None, year=2013, seed=1)
    with pytest.raises(InvalidAttainedAges):
        entry_ages(_people((0, 2012)), _rule(0), year=2013, seed=-1)
