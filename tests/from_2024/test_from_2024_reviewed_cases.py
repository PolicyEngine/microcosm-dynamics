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
