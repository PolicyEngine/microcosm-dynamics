"""The cases of the third outside review, each worked out by hand.

They are about ``check_changes``. A year of the run passes it, and the same
year with one amount, reason or cell changed by hand doesn't. Everybody is
invented, and the increases are zero unless a test says so.
"""

from __future__ import annotations

import pandas as pd
import pytest
from from_2024_figures import InventedTables, recovery_rates
from test_from_2024_reasons import WIFE, edited
from test_from_2024_reviewed_cases import (
    CHILD,
    HUSBAND,
    cell,
    cells,
    go,
    opening,
    paid,
)
from test_from_2024_runner import project
from test_from_2024_second_review import ORPHAN, two_amounts, why

from populace_dynamics.from_2024.columns import check_changes, check_table

NO_CARE = {"care_child_person_id": pd.NA, "care_record": None}


def takes(done, who, kind, amount, reason, year=2025) -> bool:
    """Whether the check takes this amount for this reason."""
    before, after, changes = edited(done, who, kind, amount, reason, year)
    try:
        check_changes(before, after, 0.0, changes)
    except ValueError as error:
        assert "reason that the tables" in str(error)
        return False
    return True


# 1. Another child of his carries the care on -------------------------------


@pytest.mark.parametrize(
    "says", [NO_CARE, {"care_child_person_id": 4, "care_record": "unknown"}]
)
def test_care_goes_on_with_the_other_child_on_his_record(says):
    """Both children have 1,000 on his record, and the one named dies.

    So she keeps 1,500, whatever her row says of the care. Without a child of
    his in care it would be 1,430.
    """
    children = (CHILD | {"age": 10}, CHILD | {"age": 12})
    first = opening(WIFE, HUSBAND, *children)
    done = go(first, deaths={2025: [2], 2026: [3]}, last=2026)
    assert cell(done, 1, 2025, "care_child_person_id") == 3
    before, after, changes = edited(
        done, 1, "survivors", 1430.0, "care_ended", 2026
    )
    cells(after, 1, **says)
    check_table(after)
    with pytest.raises(ValueError, match="reason that the tables"):
        check_changes(before, after, 0.0, changes)


def test_the_run_itself_goes_on_with_the_other_child():
    children = (CHILD | {"age": 10}, CHILD | {"age": 12})
    first = opening(WIFE, HUSBAND, *children)
    done = go(first, deaths={2025: [2], 2026: [3]})
    assert paid(done, 1) == pytest.approx([0, 1500, 1500, 1500])
    assert cell(done, 1, 2026, "care_child_person_id") == 4


@pytest.mark.parametrize(
    "others",
    [
        [],
        # He is 16 in the year in which the child of 10 dies.
        [CHILD | {"age": 14}],
        # The run takes no disabled child of 17 into care.
        [CHILD | {"age": 17, "disabled": True}],
        # The next child isn't paid, or is paid after somebody else's death.
        [{"age": 12}],
        [ORPHAN | {"age": 12}],
    ],
)
def test_care_ends_with_his_last_child(others):
    """1,500 fall to 1,430, and the run's own check takes it."""
    done = go(
        opening(WIFE, HUSBAND, CHILD | {"age": 10}, *others),
        deaths={2025: [2], 2026: [3]},
    )
    assert cell(done, 1, 2025, "care_child_person_id") == 3
    assert paid(done, 1) == pytest.approx([0, 1500, 1430, 1430])
    assert why(done, 1, 2026) == {"survivors": "care_ended"}


# 2. An amount that an event has ended doesn't go up ------------------------

#: She has 200 of her own and 300 as his wife, and is 62 in 2025.
SPOUSE = {"age": 61, "code": 1, "spouse": 2}
SPOUSE |= {"disability": 200.0, "dependents": 300.0}
DISABLED_MAN = {"age": 62, "code": 1, "spouse": 1, "female": False}
DISABLED_MAN |= {"disability": 2000.0}


def test_a_wifes_amount_ends_with_his_recovery_and_hers():
    """Both recover, and he has no retirement benefit. So 500 are wrong."""
    rates = recovery_rates(women=[61], men=[62])
    done = go(opening(SPOUSE, DISABLED_MAN), di_rates=rates, last=2025)
    assert paid(done, 1) == [500, 0]
    assert why(done, 1, 2025)["dependents"] == "worker_not_paid"
    assert not takes(done, 1, "dependents", 500.0, "own_ended")


@pytest.mark.parametrize(
    ("retirement", "disability", "recovers"),
    [
        (0.0, 2000.0, False),
        # He has 700 left.
        (700.0, 2000.0, True),
        # The file has no benefit of his, so this year has ended none.
        (0.0, 0.0, False),
    ],
)
def test_a_wifes_amount_goes_up_if_his_record_has_not_ended(
    retirement, disability, recovers
):
    """Her own 200 end, and come on top of the 300 that she has as a wife."""
    first = opening(SPOUSE, DISABLED_MAN | {"disability": disability})
    if retirement:
        first = two_amounts(first, retirement, disability, number=2)
    rates = recovery_rates(women=[61], men=[62] if recovers else [])
    done = go(first, di_rates=rates, last=2025)
    assert paid(done, 2) == [
        retirement + disability,
        retirement + disability * (not recovers),
    ]
    assert paid(done, 1, "dependents") == [300, 500]
    assert why(done, 1, 2025)["dependents"] == "own_ended"


def test_a_wifes_amount_does_not_go_up_in_the_year_of_his_death():
    done = go(
        opening(SPOUSE, HUSBAND),
        deaths={2025: [2]},
        di_rates=recovery_rates(women=[61]),
        last=2025,
    )
    assert paid(done, 1, "dependents") == [300, 0]
    assert not takes(done, 1, "dependents", 500.0, "own_ended")


@pytest.mark.parametrize("has", ["survivors", "dependents"])
@pytest.mark.parametrize(("child", "expected"), [(15, 0), (14, 500)])
def test_a_carers_amount_ends_with_the_care(has, child, expected):
    """She is 41 when her 200 end. The child is 16 then, or 15."""
    her = {"age": 40, "disability": 200.0, has: 300.0}
    if has == "survivors":
        first = opening(her | {"code": 4}, {"age": child})
    else:
        wife = her | {"code": 1, "spouse": 2}
        first = opening(wife, HUSBAND, {"age": child})
    done = go(first, di_rates=recovery_rates(women=[40]), last=2025)
    assert cell(done, 1, 2024, "family_role") == "carer"
    assert paid(done, 1) == [500, expected]
    assert takes(done, 1, has, 500.0, "own_ended") == (expected == 500)


def test_a_recovery_under_60_goes_before_the_end_of_care():
    """At 58 her right to a widow's benefit ends, and with it all of it.

    The child dies in the same year. At 60 the end of care would leave 1,430.
    """
    first = opening(WIFE | {"age": 56, "disability": 500.0}, HUSBAND, CHILD)
    done = go(
        first,
        deaths={2025: [2], 2026: [3]},
        di_rates=recovery_rates(women=[57]),
        last=2026,
    )
    assert paid(done, 1) == pytest.approx([500, 1572.5, 0])
    assert why(done, 1, 2026)["survivors"] == "own_ended"
    assert not takes(done, 1, "survivors", 930.0, "care_ended", 2026)


def test_a_widows_benefit_starts_in_the_year_in_which_care_ends():
    """A carer of 56 has 200 as a wife and 500 of her own.

    He dies and the child is 16 in one year, so nothing is due for the care.
    Her widow's benefit starts all the same: 1,572.50 less her 500.
    """
    her = WIFE | {"age": 55, "disability": 500.0, "dependents": 200.0}
    first = opening(her, HUSBAND, CHILD | {"age": 15})
    done = go(first, deaths={2025: [2]}, last=2025)
    assert cell(done, 1, 2024, "family_role") == "carer"
    assert paid(done, 1, "survivors") == pytest.approx([0, 1072.5])
    assert why(done, 1, 2025)["survivors"] == "widowed"


@pytest.mark.parametrize(
    ("survivors", "right", "wrong"), [(0.0, 2200, 1700), (300.0, 1700, 2200)]
)
def test_what_is_kept_of_a_wifes_amount(survivors, right, wrong):
    """She has 1,700 as a wife and 500 of her own. He dies as she recovers.

    The 500 go to an earlier survivors' amount if there is one, and else to
    the 1,700. Either way she keeps more than the 1,430 of a widow of 60.
    """
    her = WIFE | {"disability": 500.0, "dependents": 1700.0}
    done = go(
        opening(her | {"survivors": survivors}, HUSBAND),
        deaths={2025: [2]},
        di_rates=recovery_rates(women=[59]),
        last=2025,
    )
    assert paid(done, 1, "survivors") == pytest.approx([survivors, right])
    assert why(done, 1, 2025)["survivors"] == "kept"
    assert takes(done, 1, "survivors", right, "kept")
    assert not takes(done, 1, "survivors", wrong, "kept")


# 3. Less than a cent isn't paid until the own benefit has ended ------------


def larger(first: pd.DataFrame) -> pd.DataFrame:
    """The husband, person 2, claimed at full age: all of his 2,001."""
    his = {"monthly_retirement": 2001.0, "full_benefit": 2001.0}
    return cells(first, 2, **his, claim_factor=1.0)


@pytest.mark.parametrize(
    ("disability", "percent"),
    [
        # 0.005 more than her own are due.
        (730.71, 0.0),
        # 0.0099 are, and 5 percent later it's more than a cent.
        (730.7051, 5.0),
    ],
)
def test_a_part_of_a_cent_comes_with_the_own_benefit_that_ends(
    disability, percent
):
    """71.5 percent of 2,001 are 1,430.715, and her own are 1,430.71.

    So the 70.04 that the child had made due fall to 0 when it is 16, in
    2026. She recovers in 2027, and 730.715 are paid beside her 700.
    """
    first = opening(
        WIFE | {"disability": 1430.71}, HUSBAND, CHILD | {"age": 14}
    )
    done = project(
        two_amounts(larger(first), 700.0, disability),
        deaths={2025: [2]},
        di_rates=recovery_rates(women=[61]),
        tables=InventedTables({2024: 0.0, 2025: 0.0, 2026: percent}),
    )
    up = 1 + percent / 100
    assert paid(done, 1, "survivors") == pytest.approx(
        [0, 1500.75 - 700 - disability, 0, 730.715 * up]
    )
    assert why(done, 1, 2027)["survivors"] == "own_ended"
    before, after, changes = edited(
        done, 1, "survivors", (disability + 0.011) * up, "own_ended", 2027
    )
    with pytest.raises(ValueError, match="reason that the tables"):
        check_changes(before, after, percent / 100, changes)


# 4. A recovery adds the disability benefit at most -------------------------


@pytest.mark.parametrize(
    ("amount", "right"),
    [(1430.0, True), (1572.5, True), (1572.505, False), (1600.0, False)],
)
def test_a_recovery_adds_no_more_than_what_has_ended(amount, right):
    """She has 1,072.50 as a widow beside 500, which end: 1,572.50 at most.

    1,430 are right. An amount that was paid leaves no part of a cent over.
    """
    first = opening(WIFE | {"disability": 500.0}, HUSBAND)
    done = go(
        first,
        deaths={2025: [2]},
        di_rates=recovery_rates(women=[60]),
        last=2026,
    )
    assert paid(done, 1, "survivors") == pytest.approx([0, 1072.5, 1430])
    assert takes(done, 1, "survivors", amount, "own_ended", 2026) == right
