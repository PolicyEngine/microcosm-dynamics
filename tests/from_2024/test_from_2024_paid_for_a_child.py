"""An amount as a dependent that an adult is paid for a child.

The survey gives two reasons for a benefit. Reason 7 is "on behalf of" a
child, and reason 4 is a spouse's own. An adult's amount as a dependent with
the first and without the second is a child's, on a record that nobody names.
So no event at home touches it. Everybody is invented.
"""

from __future__ import annotations

from itertools import product

import pandas as pd
import pytest
from from_2024_figures import InventedTables, recovery_rates
from test_from_2024_reasons import edited, refused
from test_from_2024_reviewed_cases import (
    CHILD,
    HUSBAND,
    cell,
    cells,
    go,
    opening,
    paid,
)
from test_from_2024_runner import PERCENT, project
from test_from_2024_second_review import YEARS, why

from populace_dynamics.from_2024 import columns
from populace_dynamics.from_2024.columns import (
    check_changes,
    check_table,
    copy_partners,
)

FOR_CHILD = "dependents_for_child"
#: She is 64 and retired, and he has a disability benefit.
HER = {"age": 64, "code": 1, "spouse": 2, "retirement": 1000.0}
HER |= {"dependents": 400.0, "reasons": (1, 7)}
HIM = {"age": 60, "code": 1, "spouse": 1, "female": False, "disability": 900.0}


@pytest.mark.parametrize("survivors", [0.0, 50.0])
@pytest.mark.parametrize(
    ("his_age", "recovers", "dies"),
    [
        (60, [60], None),
        (60, [61], None),
        (60, [], 2025),
        # He recovers in 2025 and dies in 2026.
        (60, [60], 2026),
        # Both would come in 2025, or in 2026.
        (60, [60], 2025),
        (60, [61], 2026),
        # His benefit becomes a retirement benefit in 2025, and he dies.
        (66, [], None),
        (66, [], 2026),
        (66, [], 2025),
    ],
)
def test_nothing_that_happens_to_him_changes_it(
    his_age, recovers, dies, survivors
):
    """400, and 408, 420.24 and 441.25 with 2, 3 and 5 percent.

    His 900 are less than her own 1,000, so his death gives her nothing. The
    50 that she may have since an earlier husband's go on, too.
    """
    done = project(
        opening(HER | {"survivors": survivors}, HIM | {"age": his_age}),
        tables=InventedTables(PERCENT),
        deaths={dies: [2]} if dies else {},
        di_rates=recovery_rates(men=recovers),
    )
    up = [1, 1.02, 1.0506, 1.10313]
    assert paid(done, 1, "dependents") == pytest.approx([400 * x for x in up])
    assert paid(done, 1, "retirement") == pytest.approx([1000 * x for x in up])
    hers = [survivors * x for x in up]
    assert paid(done, 1, "survivors") == pytest.approx(hers)
    role = "adult" if survivors else "none"
    for year in YEARS:
        assert cell(done, 1, year, "family_role") == role
        assert cell(done, 1, year, FOR_CHILD)
    counts = done.left_out.set_index(["line", "year"])
    counts = counts.loc["child_amount_not_followed"]
    assert counts["people"].tolist() == [1, 1, 1, 1]
    # Each person of the file stands for two.
    dollars = [800 * x for x in up]
    assert counts["dollars_a_month"].tolist() == pytest.approx(dollars)


def test_a_widows_benefit_comes_beside_it():
    """Born in 1960, she's 20 of 80 months early at 65, in 2025.

    1,200 x (1 - 28.5% x 20/80) = 1,114.50, of which 114.50 come on top of
    her own 1,000. The child's 400 are neither part of it nor compared.
    """
    done = go(opening(HER, HIM | {"disability": 1200.0}), deaths={2025: [2]})
    assert paid(done, 1, "survivors") == pytest.approx([0] + [114.5] * 3)
    assert paid(done, 1, "dependents") == [400] * 4
    assert why(done, 1, 2025) == {"survivors": "widowed"}
    assert cell(done, 1, 2027, "family_role") == "adult"
    counts = done.left_out.set_index(["line", "year"])["people"]
    at_once = counts["paid as a survivor and as a dependent at once"]
    assert at_once.tolist() == [0, 0, 0, 0]


@pytest.mark.parametrize("survivors", [0.0, 200.0])
def test_her_own_recovery_adds_nothing_to_it(survivors):
    """Her own 500 end. They go to what she has as a survivor, or nowhere."""
    her = {"age": 61, "code": 4, "disability": 500.0, "survivors": survivors}
    first = opening(her | {"dependents": 300.0, "reasons": (2, 7)})
    done = go(first, di_rates=recovery_rates(women=[61]))
    after = survivors + 500 if survivors else 0
    assert paid(done, 1, "survivors") == [survivors] + [after] * 3
    assert paid(done, 1, "dependents") == [300] * 4


@pytest.mark.parametrize("code", [1, 5, 7])
def test_it_goes_on_when_the_child_at_home_is_grown(code):
    """She is 40, and the child is 16 in 2025. It may be another child."""
    her = {"age": 40, "code": code, "dependents": 300.0, "reasons": (7, 0)}
    done = go(opening(her, {"age": 15}))
    assert paid(done, 1) == [300] * 4
    assert cell(done, 1, 2024, "family_role") == "none"
    counts = done.left_out.groupby("line")["people"].sum()
    assert counts["child_amount_not_followed"] == 4
    assert counts["divorced, on a living former spouse's record"] == 0
    assert counts["dependents' amounts of adults under 62"] == 0


def test_a_mothers_own_amount_ends_without_it():
    """She has 600 for the care of a child of 15, and 300 for a child.

    The 600 are hers and end in 2025, when the child at home is 16.
    """
    her = {"age": 50, "code": 4, "survivors": 600.0, "dependents": 300.0}
    done = go(opening(her | {"reasons": (3, 7)}, {"age": 15}))
    assert paid(done, 1, "survivors") == [600, 0, 0, 0]
    assert paid(done, 1, "dependents") == [300] * 4
    roles = [cell(done, 1, year, "family_role") for year in YEARS]
    assert roles == ["carer", "none", "none", "none"]


def test_a_grown_childs_recovery_leaves_it():
    """She is 40 and has 300 since a parent's death, and 200 for a child."""
    her = {"age": 40, "disability": 500.0, "survivors": 300.0}
    first = opening(her | {"dependents": 200.0, "reasons": (2, 7)})
    done = go(first, di_rates=recovery_rates(women=[40]))
    assert cell(done, 1, 2024, "family_role") == "adult_child"
    assert paid(done, 1, "dependents") == [200] * 4
    assert paid(done, 1, "survivors") == [300] * 4


def test_it_shows_nothing_about_the_child_in_care():
    """With a wife's own 500 the child is known as his: 1,500 of his 2,000.

    An amount for a child doesn't say on whose record it is: 1,430.
    """
    wife = {"age": 59, "code": 1, "spouse": 2, "dependents": 500.0}
    child = CHILD | {"dependents": 0.0}
    for reasons, survivors, record, expected in (
        ((4, 7), 0.0, "partner", [500, 1500, 1500, 1500]),
        ((7, 0), 0.0, "unknown", [500, 1930, 1930, 1930]),
        # 100 of her own for the care, since an earlier husband's death.
        ((3, 7), 100.0, "unknown", [600, 1930, 1930, 1930]),
    ):
        wife |= {"reasons": reasons, "survivors": survivors}
        first = opening(wife, HUSBAND, child)
        assert first.at[0, "care_record"] == record
        done = go(first, deaths={2025: [2]})
        assert paid(done, 1) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("person", "role", "for_child"),
    [
        ({"reasons": (1, 7)}, "none", True),
        ({"reasons": (7, 1)}, "none", True),
        ({"reasons": (7, 0)}, "none", True),
        ({"reasons": (7, 0), "age": 40, "code": 7}, "none", True),
        ({"reasons": (7, 0), "age": 18, "code": 7}, "none", True),
        # A widow's own amount beside a child's.
        ({"reasons": (3, 7), "code": 4, "survivors": 9.0}, "adult", True),
        # A wife's own amount, with or without a child's in it.
        ({"reasons": (4, 7)}, "adult", False),
        ({"reasons": (7, 4)}, "adult", False),
        ({"reasons": (4, 0)}, "adult", False),
        ({"reasons": (1, 0)}, "adult", False),
        ({"reasons": (0, 0)}, "adult", False),
        # Under 18 the child is the person, and without an amount nobody is.
        ({"reasons": (7, 0), "age": 17, "code": 7}, "child", False),
        ({"reasons": (7, 0), "dependents": 0.0}, "none", False),
    ],
)
def test_who_is_paid_for_a_child(person, role, for_child):
    usual = {"age": 64, "code": 1, "dependents": 400.0}
    first = opening(usual | person)
    assert first.at[0, FOR_CHILD] == for_child
    assert first.at[0, "family_role"] == role


@pytest.mark.parametrize(
    ("deaths", "fits"),
    [
        # Nothing goes up in the year of his death.
        ({2025: [2]}, [("worker_died", "adult"), ("worker_died", "carer")]),
        ({}, [("own_ended", "adult"), ("own_ended", "carer")]),
    ],
)
def test_no_reason_changes_it(deaths, fits):
    """The check takes none, though some would fit an amount of her own.

    He dies in 2025, or nobody does. Say that she recovers, too, and has 900
    to lose.
    """
    first = opening(HER, HIM | {"disability": 1200.0}, CHILD | {"age": 15})
    done = go(first, deaths=deaths, last=2025)
    check_changes(done.tables[2024], done.tables[2025], 0, done.changes[2025])
    reasons = columns.REASONS["dependents"]
    roles = ("none", "adult", "carer", "child", "adult_child")
    fitting = set()
    for reason, role, amount in product(reasons, roles, (0.0, 1300.0)):
        before, after, changes = edited(done, 1, "dependents", amount, reason)
        was = {"family_role": role, "monthly_disability": 900.0}
        before = cells(before.copy(), 1, **was)
        cells(after, 1, di_recovery_year=2025)
        assert refused(before, after, changes, "dependents")
        for table in (before, after):
            cells(table, 1, **{FOR_CHILD: False})
        wrong = columns._not_borne_out(
            changes, *(t.set_index("person_id") for t in (before, after)), 1.0
        )
        if not wrong.any():
            fitting.add((reason, role, amount))
    amounts = {"worker_died": 0.0, "own_ended": 1300.0}
    assert fitting == {
        *((reason, role, amounts[reason]) for reason, role in fits),
        ("reached_18", "child", 0.0),
    }


def test_it_never_becomes_a_survivors_amount():
    """The reviewer's case: his death had turned the 400 into a widow's."""
    done = go(opening(HER, HIM), deaths={2025: [2]}, last=2025)
    before, after = done.tables[2024], done.tables[2025].copy()
    cells(after, 1, monthly_survivors=400.0, monthly_dependents=0.0)
    cells(after, 1, family_role="adult", dependents_for_child=False)
    rows = [
        [1, 2025, "dependents", "worker_died", 400.0, 0.0],
        [1, 2025, "survivors", "kept", 0.0, 400.0],
    ]
    changes = pd.DataFrame(rows, columns=list(done.changes[2025]))
    check_table(after)
    with pytest.raises(ValueError, match="bear out: 2 row") as error:
        check_changes(before, after, 0.0, changes)
    assert f"another {FOR_CHILD} than last year" in str(error.value)


@pytest.mark.parametrize(
    ("wrong", "rule"),
    [
        ({"monthly_dependents": 0.0}, "an amount for a child"),
        ({"age": 17, "birth_year": 2007}, "an amount for a child"),
        # The role is about her own amounts, and she has none.
        ({"family_role": "adult"}, "family_role that disagrees"),
        ({FOR_CHILD: False}, "family_role that disagrees"),
    ],
)
def test_a_table_that_contradicts_it_is_refused(wrong, rule):
    first = copy_partners(opening(HER, HIM))
    check_table(first)
    with pytest.raises(ValueError, match=rule):
        check_table(cells(first, 1, **wrong))
