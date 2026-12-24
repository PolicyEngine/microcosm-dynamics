"""Small tests for rules that the tests beside the module leave open."""

import pandas as pd
import pytest

from populace_dynamics.engine.loop import PeriodContext
from populace_dynamics.from_2024.in_payment import pay
from test_in_payment import NULLABLE, cents, person, run


def test_a_child_of_18_in_2024_stops_in_2025():
    history = run([person(1, 2006, dep=200.0, role="child")])
    assert history.paid(1, 2025) == {}
    assert history.why(1, 2025) == {"dependents": "reached_18"}


def test_a_child_goes_on_while_the_other_parent_is_disabled():
    history = run(
        [
            person(1, 1975, dis=900.0),
            person(2, 1976, dis=700.0),
            person(3, 2015, dep=200.0, role="child"),
        ],
        recovers={1: 2026},
    )
    assert history.paid(3, 2026) == cents(dependents=210.12)


def test_the_question_has_this_years_amounts():
    widow = person(
        1,
        1950,
        ret=500.0,
        survivor_outcome="waiting",
        partner_full_benefit=1000.0,
    )
    rows = []

    def new_widow(row):
        rows.append(row)
        return row["monthly_survivors"], "waiting"

    pay(
        pd.DataFrame([widow | {"year": 2025, "age": 75}]).astype(
            dict.fromkeys(NULLABLE, "Int64")
        ),
        PeriodContext(0, 2025, 0, {}),
        None,
        increase=lambda year: 0.02,
        new_widow=new_widow,
        changes={},
    )
    assert rows[0]["monthly_retirement"] == pytest.approx(510.0)
    assert rows[0]["partner_full_benefit"] == pytest.approx(1020.0)


def test_a_child_of_16_and_a_death_in_one_year():
    history = run(
        [
            person(1, 1964, spouse=2, dep=200.0, role="carer", child=3),
            person(2, 1950, spouse=1, ret=1400.0),
            person(3, 2009),
        ],
        dead={2: 2025},
        answers={(1, 2025): (None, "partner_not_paid")},
    )
    assert history.paid(1, 2025) == {}
    assert history.why(1, 2025) == {"dependents": "no_child_under_16"}


def test_an_answer_that_starts_nothing_leaves_a_carer_a_carer():
    carer = person(
        1, 1960, surv=200.0, role="carer", child=2,
        survivor_outcome="earlier_is_larger",
    )  # fmt: skip
    history = run(
        [carer, person(2, 2015)],
        answers={(1, y): (None, "earlier_is_larger") for y in (2025, 2026, 2027)},
    )
    assert history.cell(1, 2025, "family_role") == "carer"
    assert history.cell(1, 2025, "care_child_person_id") == 2


def test_an_adult_child_who_recovers():
    history = run(
        [person(1, 1990, dis=300.0, dep=200.0, role="adult_child")],
        recovers={1: 2026},
    )
    assert history.paid(1, 2026) == {}
    assert history.why(1, 2026)["dependents"] == "worker_not_paid"


@pytest.mark.parametrize("year", [2025, 2026])
def test_a_child_keeps_the_amount_of_a_dead_parent(year):
    """The father dies in 2025; the mother recovers then or a year later."""
    history = run(
        [
            person(1, 1975, spouse=2, dis=900.0),
            person(2, 1976, spouse=1, dis=700.0),
            person(3, 2015, dep=200.0, role="child"),
        ],
        dead={1: 2025},
        recovers={2: year},
        answers={(2, y): (None, "waiting") for y in (2025, 2026, 2027)},
    )
    assert history.paid(3, 2026) == cents(dependents=210.12)
