"""The cases of the first outside review, each worked out by hand.

Everybody is invented, and the increases are zero, so an amount moves only
with an event. A widow(er)'s cut at 60 is 28.5 percent, and it shrinks evenly
over the 84 months to 67 for births from 1962 on, 42 U.S.C. 402(q)(1).
"""

from __future__ import annotations

import pandas as pd
import pytest
from from_2024_figures import InventedTables, recovery_rates
from test_from_2024_runner import project
from test_from_2024_start_invented import LAW, benefits, reader_rows

from populace_dynamics.from_2024.start_invented import first_table

FLAT = {2024: 0.0, 2025: 0.0, 2026: 0.0}
KINDS = ("retirement", "disability", "survivors", "dependents")


def opening(*rows: dict) -> pd.DataFrame:
    """The table of 2024 for these people of the file, numbered from 1."""
    persons = reader_rows(*rows)
    persons["is_female"] = [row.get("female", True) for row in rows]
    return first_table(persons, benefits(persons), LAW.fra_months)[0]


def cells(table: pd.DataFrame, number: int, **values) -> pd.DataFrame:
    """The table with other cells for one person."""
    for column, value in values.items():
        table.loc[table["person_id"] == number, column] = value
    return table


def go(table: pd.DataFrame, **others):
    return project(table, tables=InventedTables(FLAT), **others)


def paid(done, number: int, *kinds: str) -> list[float]:
    """The sum of these amounts by year, or of all four."""
    names = [f"monthly_{kind}" for kind in kinds or KINDS]
    return [
        table.set_index("person_id").loc[number, names].sum()
        for table in done.tables.values()
    ]


def cell(done, number: int, year: int, column: str):
    return done.tables[year].set_index("person_id").at[number, column]


# A child in care -----------------------------------------------------------

#: He was born in 1950 and claimed at 63, so 1,600 are 80 percent of 2,000.
HUSBAND = {"age": 74, "code": 1, "spouse": 1, "retirement": 1600.0}
HUSBAND |= {"female": False}
CHILD = {"age": 10, "dependents": 1000.0}


def test_a_wife_without_a_payment_has_a_child_in_care():
    """She is 59, and he dies in 2025. At 60 she has 75 percent of 2,000.

    Without the child it's 71.5 percent, 1,430. The amount is a mother's,
    402(g)(2), below which 402(q)(5)(D) allows no cut for age.
    """
    wife = {"age": 59, "code": 1, "spouse": 2}
    done = go(opening(wife, HUSBAND, CHILD), deaths={2025: [2]})
    assert paid(done, 1) == pytest.approx([0, 1500, 1500, 1500])
    assert cell(done, 1, 2024, "family_role") == "none"
    assert cell(done, 1, 2025, "family_role") == "adult"
    for year in done.tables:
        assert cell(done, 1, year, "care_child_person_id") == 3
        assert cell(done, 1, year, "care_record") == "partner"


def test_a_carer_who_waits_for_60_still_has_the_child_in_care():
    """At 58 she loses the 500 of a wife with a child in care, and waits."""
    wife = {"age": 58, "code": 1, "spouse": 2, "dependents": 500.0}
    done = go(opening(wife, HUSBAND, CHILD), deaths={2025: [2]})
    assert paid(done, 1) == pytest.approx([500, 0, 1500, 1500])


def test_a_child_who_turns_16_before_60_gives_nothing():
    wife = {"age": 58, "code": 1, "spouse": 2}
    child = CHILD | {"age": 14}
    done = go(opening(wife, HUSBAND, child), deaths={2025: [2]})
    # The child is 16 in 2026: 2,000 x 71.5%.
    assert paid(done, 1) == pytest.approx([0, 0, 1430, 1430])
    assert pd.isna(cell(done, 1, 2026, "care_child_person_id"))
    assert pd.isna(cell(done, 1, 2026, "care_record"))


@pytest.mark.parametrize(
    "others",
    [
        # The child isn't paid, so nothing shows an entitlement.
        [CHILD | {"dependents": 0.0}],
        # A grandfather's record could pay the child, too.
        [CHILD, {"age": 74, "code": 4, "retirement": 900.0}],
        # The child is paid after somebody else's death.
        [CHILD | {"dependents": 0.0, "survivors": 1000.0}],
    ],
)
def test_a_child_of_an_unknown_record_is_flagged(others):
    """She keeps the full cut, and the run counts her."""
    wife = {"age": 59, "code": 1, "spouse": 2}
    done = go(opening(wife, HUSBAND, *others), deaths={2025: [2]})
    assert cell(done, 1, 2024, "care_child_person_id") == 3
    assert cell(done, 1, 2024, "care_record") == "unknown"
    assert paid(done, 1) == pytest.approx([0, 1430, 1430, 1430])
    counts = done.left_out.set_index(["line", "year"])["people"]
    flagged = counts["survivors with a child in care, record unknown"]
    assert flagged.tolist() == [0, 1, 1, 1]


def widower(**others) -> pd.DataFrame:
    """59 and disabled, with a wife of 74 whose full benefit is 2,000."""
    him = {"age": 59, "code": 1, "spouse": 2, "female": False}
    her = {"age": 74, "code": 1, "spouse": 1, "retirement": 1600.0}
    return opening(him | others, her, CHILD)


def test_a_recovery_leaves_the_child_in_care():
    """100 of his own beside 1,400, and 1,500 when his own ends at 61."""
    done = go(
        widower(disability=100.0),
        deaths={2025: [2]},
        di_rates=recovery_rates(men=[60]),
    )
    assert paid(done, 1) == pytest.approx([100, 1500, 1500, 1500])
    assert paid(done, 1, "survivors") == pytest.approx([0, 1400, 1500, 1500])
    assert cell(done, 1, 2027, "care_child_person_id") == 3


def test_a_conversion_leaves_the_child_in_care():
    """Born in 1959, he reaches full retirement age in May 2026."""
    done = go(widower(age=65, disability=100.0), deaths={2025: [2]})
    assert cell(done, 1, 2026, "di_conversion_year") == 2026
    assert cell(done, 1, 2027, "care_child_person_id") == 3
    first, *later = paid(done, 1)[1:]
    assert later == [first] * 2


# The start of a delayed benefit --------------------------------------------


def disabled_wife(age: int) -> pd.DataFrame:
    """She has 1,000 of her own, and her husband all of his 2,000."""
    her = {"age": age, "code": 1, "spouse": 2, "disability": 1000.0}
    table = opening(her, HUSBAND)
    return cells(table, 2, monthly_retirement=2000.0, claim_factor=1.0)


def test_a_delayed_benefit_keeps_the_cut_of_its_start():
    """She waits at 60, starts at 61 and recovers at 62.

    At 60 the new benefit is 2,000 - 28.5% x 1,000 - 1,000 = 715, below 730.
    At 61, 72 of 84 months early, it's 1,000 x (1 - 28.5% x 72/84) = 755.71.
    Once her own has ended the cut of 61 falls on all of it: 2,000 x (1 -
    28.5% x 72/84) = 1,511.43, and not the 1,430 of 60.
    """
    first = disabled_wife(59)
    first = cells(first, 1, monthly_survivors=730.0, family_role="adult")
    done = go(
        first,
        deaths={2025: [2]},
        di_rates=recovery_rates(women=[61]),
    )
    survivors = paid(done, 1, "survivors")
    assert survivors == pytest.approx([730, 730, 755.714286, 1511.428571])
    assert paid(done, 1, "disability") == [1000, 1000, 1000, 0]
    started = [
        cell(done, 1, year, "survivor_started_year") for year in done.tables
    ]
    assert started[2:] == [2026, 2026]
    assert pd.isna(started[0]) and pd.isna(started[1])


def test_a_start_under_60_ends_with_the_recovery_and_begins_again():
    """She starts at 58, recovers at 59 and starts anew at 60."""
    done = go(
        disabled_wife(57),
        deaths={2025: [2]},
        di_rates=recovery_rates(women=[58]),
    )
    assert paid(done, 1, "survivors") == pytest.approx([0, 715, 0, 1430])
    started = [
        cell(done, 1, year, "survivor_started_year") for year in done.tables
    ]
    assert [None if pd.isna(year) else year for year in started] == [
        *(None, 2025, None, 2027)
    ]


# Born in 1960: 66 years and 8 months for a widow, 416(l), and 67 for her own
# benefit. At 65 she is 20 of 80 months early, a cut of 7.125 percent.


def test_a_widow_born_in_1960_has_two_full_retirement_ages():
    """The cut stays on the excess until her own benefit converts at 67.

    2,000 - 7.125% x 1,000 = 1,928.75, in 2026 as well, and in 2027, when
    both ages have passed. With 24 of 84 months it would be 1,918.57.
    """
    done = go(disabled_wife(64), deaths={2025: [2]})
    assert paid(done, 1) == pytest.approx([1000, 1928.75, 1928.75, 1928.75])
    assert cell(done, 1, 2026, "monthly_disability") == 1000
    assert cell(done, 1, 2027, "di_conversion_year") == 2027


def test_months_of_disability_take_nothing_off_a_widows_cut():
    """402(q)(7) leaves them out for a worker's own benefit alone.

    She recovers at 66: 2,000 less the cut of all 20 months, 7.125 percent.
    A credit for the 12 beside her disability would leave 8, and 1,943.
    """
    done = go(
        disabled_wife(64),
        deaths={2025: [2]},
        di_rates=recovery_rates(women=[65]),
    )
    assert paid(done, 1) == pytest.approx([1000, 1928.75, 1857.50, 1857.50])


# Two amounts on other people's records -------------------------------------


@pytest.mark.parametrize(
    ("earlier", "dependents", "full", "survivors"),
    [
        # The reviewer's case: 1,600 is the largest of 1,200, 700 and 1,600.
        (1200.0, 700.0, 1600.0, 1600.0),
        # The earlier amount is the largest, and nothing is added to it.
        (1200.0, 700.0, 1000.0, 1200.0),
    ],
)
def test_two_amounts_on_other_records_are_not_added(
    earlier, dependents, full, survivors
):
    """Only the largest is paid, 402(k)(2). She is 70, so nothing is cut."""
    wife = {"age": 70, "code": 1, "spouse": 2}
    first = opening(wife, HUSBAND)
    first = cells(
        first,
        1,
        monthly_survivors=earlier,
        monthly_dependents=dependents,
        family_role="adult",
    )
    first = cells(
        first,
        2,
        monthly_retirement=full,
        full_benefit=full,
        claim_factor=1.0,
    )
    done = go(first, deaths={2025: [2]})
    assert paid(done, 1) == pytest.approx(
        [earlier + dependents, survivors, survivors, survivors]
    )
    counts = done.left_out.set_index(["line", "year"])["people"]
    both = counts["paid as a survivor and as a dependent at once"]
    assert both.tolist() == [1, 0, 0, 0]
