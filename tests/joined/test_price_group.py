"""Tests of one group's months. Everybody and every amount is made up."""

import pandas as pd
import pytest

from populace_dynamics.joined.price_group import GroupYear
from populace_dynamics.joined.run_calendar import JoinedRunError
from populace_dynamics.joined.yearly_table import empty_rows


def table(name, *rows):
    """The rows as the table ``name``, in its types."""
    empty = empty_rows(name)
    if not rows:
        return empty
    return pd.DataFrame(rows, columns=list(empty)).astype(empty.dtypes)


# The class ------------------------------------------------------------------


def a_group_year(**changes):
    law, now = "today", 24_315  # April 2026
    cells = {
        "law": law,
        "year": 2026,
        "amounts": table(
            "amounts",
            (law, now, 1, 1, "retirement", "retired_worker", 9, "rules", None),
            (law, now, None, 2, "unknown", "child", None, "file", "stepchild"),
        ),
        "record_months": table(
            "record_months", (law, 1, now, "retirement", 1, None)
        ),
        "rules_used": table(
            "rules_used", (law, "larger_amount_alone", 2, now)
        ),
        "records": empty_rows("records"),
    }
    return GroupYear(**(cells | changes))


def test_a_group_year_holds_copies_of_its_tables():
    good = a_group_year()
    good.amounts.loc[0, "due_dimes"] = 10
    assert a_group_year(amounts=good.amounts).amounts["due_dimes"][0] == 10


@pytest.mark.parametrize(
    ("table_name", "column", "value", "code"),
    [
        ("amounts", "law", "other", "TWO_LAWS"),
        ("record_months", "law", "other", "TWO_LAWS"),
        ("amounts", "benefit_month", 24_311, "WRONG_YEAR"),
        ("rules_used", "first_month", 24_324, "WRONG_YEAR"),
        ("amounts", "reason", "pay_unknown", "AMOUNT_OR_REASON"),
        ("amounts", "due_dimes", pd.NA, "AMOUNT_OR_REASON"),
        ("amounts", "due_dimes", -1, "AMOUNT_BELOW_ZERO"),
        ("amounts", "role", "uncle", "BAD_WORD"),
        ("record_months", "people", -1, "PEOPLE_BELOW_ZERO"),
    ],
)
def test_a_group_year_refuses_a_wrong_table(table_name, column, value, code):
    wrong = getattr(a_group_year(), table_name)
    wrong.loc[0, column] = value
    with pytest.raises(JoinedRunError) as refusal:
        a_group_year(**{table_name: wrong})
    assert refusal.value.code == code


def test_a_group_year_needs_a_law():
    with pytest.raises(JoinedRunError, match="NO_NAME"):
        a_group_year(law="")
