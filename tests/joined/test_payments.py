"""Tests of the payments and their sums. Everybody and every amount is made up.

Mel (1) and his wife Nina (2) weigh 2,500 each, Omar (3) 500 and Pia (4)
1,000. Their months run from December 2026 to November 2029.
"""

from fractions import Fraction as F

import pandas as pd
import pytest

from populace_dynamics.joined.payments import (
    add_up,
    payment_rows,
)
from populace_dynamics.joined.price_group import GroupYear
from populace_dynamics.joined.run_calendar import month_index
from populace_dynamics.joined.yearly_table import empty_rows

LAW = "today"
MEL, NINA, OMAR, PIA = 1, 2, 3, 4
FOUR = {MEL: 2_500.0, NINA: 2_500.0, OMAR: 500.0, PIA: 1_000.0}
OWN = {"retirement": "retired_worker", "disability": "disabled_worker"}


def table(name, rows):
    """The rows as the table ``name``, in its types."""
    empty = empty_rows(name)
    if not rows:
        return empty
    return pd.DataFrame(rows, columns=list(empty)).astype(empty.dtypes)


def span(first, last):
    """The months from one to the other, each a (year, month)."""
    return range(month_index(*first), month_index(*last) + 1)


def due(months, worker, person, kind, dollars, role=None, **more):
    """A row of ``amounts`` for each month; no dollars are a refusal."""
    refused = dollars is None
    cells = {
        "law": LAW,
        "source": "rules",
        "reason": "savings_clause_403a5" if refused else None,
    } | more
    role = role or OWN[kind]
    dimes = None if refused else int(F(str(dollars)) * 10)
    return [
        (cells["law"], month, worker, person, kind, role, dimes)
        + (cells["source"], cells["reason"])
        for month in months
    ]


def on_record(months, worker, kind, people, reason=None, law=LAW):
    """A row of ``record_months`` for each month."""
    return [(law, worker, month, kind, people, reason) for month in months]


def group_years(amounts, records=()):
    """The rows as one ``GroupYear`` for each law and year of benefits."""
    amounts, records = table("amounts", amounts), table(
        "record_months", list(records)
    )
    keys = {
        (law, month // 12)
        for held in (amounts, records)
        for law, month in zip(held["law"], held["benefit_month"], strict=True)
    }
    return [
        GroupYear(
            law,
            year,
            *(
                held[
                    (held["law"] == law)
                    & (held["benefit_month"] // 12 == year)
                ]
                for held in (amounts, records)
            ),
            empty_rows("rules_used"),
            empty_rows("records"),
        )
        for law, year in sorted(keys)
    ]


def paid(amounts, weights, **more):
    """The payments of all the years in one table."""
    parts = [payment_rows(y, weights, **more) for y in group_years(amounts)]
    return pd.concat(parts, ignore_index=True)


def dollars(sums):
    """The weighted dollars, by the one column that was summed over."""
    keys = sums.iloc[:, 0]
    return {k: c / 100 for k, c in zip(keys, sums["cents"], strict=True)}


START = (2026, 12)


def four_people():
    return [
        *due(span(START, (2028, 5)), MEL, MEL, "retirement", 2_000),
        *due(span(START, (2029, 1)), NINA, NINA, "retirement", 800),
        *due(span(START, (2028, 5)), MEL, NINA, "retirement", 200, "spouse"),
        *due(
            span((2028, 6), (2029, 1)), MEL, NINA, "survivor", 1_200, "widow"
        ),
        *due(span(START, (2027, 11)), OMAR, OMAR, "retirement", 1_500),
        *due(span(START, (2027, 12)), PIA, PIA, "retirement", 1_000),
    ]


def test_a_year_pays_december_to_november():
    sums = add_up(
        paid(four_people(), FOUR), ["paid_year"], unknown_kind="retirement"
    )
    assert dollars(sums) == {
        2027: 111_000_000,
        2028: 76_000_000,
        2029: 10_000_000,
    }
