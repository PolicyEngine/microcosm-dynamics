"""Tests of the payments and their sums. Everybody and every amount is made up.

Mel (1) and his wife Nina (2) weigh 2,500 each, Omar (3) 500 and Pia (4)
1,000. Their months run from December 2026 to November 2029.
"""

from collections import Counter
from fractions import Fraction as F
from functools import partial

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.covered_payroll import (
    PROBABILITY_DENOMINATOR,
    EarningsComponent,
    PayrollParameters,
    PersonYear,
    StatusProbabilities,
    independent_joint_outcomes,
)
from populace_dynamics.joined.lives_book import Book
from populace_dynamics.joined.payments import (
    add_up,
    family_months,
    listed_people,
    payment_rows,
    received,
    tax_not_built,
)
from populace_dynamics.joined.price_group import GroupYear
from populace_dynamics.joined.run_calendar import JoinedRunError, month_index
from populace_dynamics.joined.yearly_table import KEYS, check_rows, empty_rows
from populace_dynamics.track_b import gross_benefits as g
from populace_dynamics.yearly_program_table import (
    Payment,
    build_yearly_program_table,
    family_month,
)
from tests.track_b_gross_benefit_support import ssa_params

LAW = "today"
RETIRED = {"unknown_kind": "retirement"}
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


def test_nobody_paid_in_the_year_is_left_out():
    sums = add_up(
        paid(four_people(), FOUR),
        ["person_id", "paid_year"],
        unknown_kind="retirement",
    )
    omar = sums[(sums["person_id"] == OMAR) & (sums["paid_year"] == 2027)]
    assert omar["cents"].tolist() == [F(9_000_000_00)]


def four_records():
    return [
        *on_record(span(START, (2028, 5)), MEL, "retirement", 2),
        *on_record(span((2028, 6), (2029, 1)), MEL, "survivor", 1),
        *on_record(span((2029, 2), (2029, 11)), MEL, "survivor", 0),
        *on_record(span(START, (2029, 1)), NINA, "retirement", 1),
        *on_record(span((2029, 2), (2029, 11)), NINA, "retirement", 0),
        *on_record(span(START, (2027, 11)), OMAR, "retirement", 1),
        *on_record(span((2027, 12), (2029, 11)), OMAR, "retirement", 0),
        *on_record(span(START, (2027, 12)), PIA, "retirement", 1),
        *on_record(span((2028, 1), (2029, 11)), PIA, "retirement", 0),
    ]


def a_person(person, weight, *, first=2026, **months):
    """A row of ``people`` for somebody born in May 1950."""
    row = dict.fromkeys(empty_rows("people")) | {
        "person_id": person,
        "birth_year": 1950,
        "birth_month": 5,
        "birth_day": 2,
        "birth_date_drawn": False,
        "sex": "female",
        "weight": weight,
        "entry_kind": "incumbent",
        "first_year": first,
        "first_status": "never_married",
    }
    return row | months


def a_book(*people, through=2029):
    """A book of these people and nothing else."""
    rows = table("people", [tuple(row.values()) for row in people])
    others = ("disability_periods", "homes", "marriages", "events", "past_pay")
    return Book(rows, *map(empty_rows, others), month_index(through, 12))


def the_four():
    ends = {MEL: (2028, 6), NINA: (2029, 2), OMAR: (2027, 12), PIA: (2028, 1)}
    return a_book(
        *(
            a_person(p, FOUR[p], death_month=month_index(*end))
            for p, end in ends.items()
        )
    )


def test_listed_people_holds_the_dead_of_the_year():
    def found(year):
        listed = listed_people(the_four(), year)
        assert list(listed) == ["person_id", "weight", "lives_at_end"]
        assert [str(kind) for kind in listed.dtypes] == [
            *("int64", "float64", "bool")
        ]
        assert listed["weight"].tolist() == [
            FOUR[person] for person in listed["person_id"]
        ]
        return dict(
            zip(listed["person_id"], listed["lives_at_end"], strict=True)
        )

    assert found(2027) == {MEL: True, NINA: True, OMAR: False, PIA: True}
    assert found(2028) == {MEL: False, NINA: True, PIA: False}
    assert found(2029) == {NINA: False}


def test_listed_people_by_the_month_of_each_event():
    december, january = month_index(2028, 12), month_index(2028, 1)
    came = partial(a_person, entry_kind="immigrant_cohort")
    born = partial(a_person, entry_kind="maternal_birth", birth_year=2028)
    book = a_book(
        came(1, 1.0, first=2028, arrival_month=december),
        came(2, 1.0, first=2029, arrival_month=december + 1),
        born(3, 1.0, first=2028, birth_month=12),
        born(4, 1.0, first=2029, birth_year=2029, birth_month=1),
        a_person(5, 1.0, departure_month=january),
        a_person(6, 1.0, departure_month=january - 1),
        a_person(7, 1.0, death_month=december),
        a_person(8, 1.0, death_month=december + 1),
        born(9, 1.0, first=2028, birth_month=3, death_month=january + 4),
    )
    listed = listed_people(book, 2028)
    assert listed["person_id"].tolist() == [1, 3, 5, 7, 8, 9]
    assert listed["lives_at_end"].tolist() == [
        *(True, True, False, False, True, False)
    ]


@pytest.mark.parametrize("year", [2026, 2030])
def test_a_year_that_the_book_does_not_cover(year):
    """The dead of the first year aren't in the book of 2026's December."""
    refuses("YEAR_NOT_COVERED", listed_people, the_four(), year)


def parts(money, person):
    """The four amounts and the refused months of a person."""
    row = money[money["person_id"] == person]
    assert len(row) == 1
    cells = row.iloc[0, 3:].tolist()
    return tuple(None if cell is pd.NA else cell for cell in cells)


def test_received_by_kind_of_benefit():
    payments, book = paid(four_people(), FOUR), the_four()
    money = received(
        payments, listed_people(book, 2028), 2028, unknown_kind="retirement"
    )
    check_rows("person_money", money)
    assert parts(money, NINA) == (9_600, 0, 7_200, 1_200, 0)
    assert parts(money, PIA) == (1_000, 0, 0, 0, 0)
    assert money["person_id"].tolist() == [MEL, NINA, PIA]


@pytest.mark.parametrize(
    ("year", "right"),
    [(2027, 111_000_000), (2028, 76_000_000), (2029, 10_000_000)],
)
def test_the_people_receive_what_the_funds_pay(year, right):
    listed = listed_people(the_four(), year)
    money = received(paid(four_people(), FOUR), listed, year, **RETIRED)
    each = money.iloc[:, 3:7].sum(axis=1).to_numpy()
    assert (each * listed["weight"].to_numpy()).sum() == right


# One rule at a time --------------------------------------------------------

YEAR = span((2026, 12), (2027, 11))
JANUARY = span((2027, 1), (2027, 1))


def total(payments, **more):
    """The one row of a sum over everything."""
    (row,) = add_up(payments, [], **(RETIRED | more)).itertuples(index=False)
    return row


def test_each_person_counts_with_their_own_weight():
    rows = due(JANUARY, 1, 1, "retirement", 2_000)
    rows += due(JANUARY, 1, 2, "retirement", 1_000, "spouse")
    weights = {1: 1_000.0, 2: 1_500.0}
    assert total(paid(rows, weights)).cents == 3_500_000_00
    records = table("record_months", on_record(JANUARY, 1, "retirement", 2))
    (month,) = family_months(paid(rows, weights), records, **RETIRED)
    assert month.weight == 2_500
    assert [p.weight for p in month.payments] == [1_000, 1_500]


def test_a_widow_on_her_late_husbands_record():
    rows = due(YEAR, 1, 2, "survivor", 1_494, "widow")
    payments = paid(rows, {2: 500.0})
    assert total(payments).cents == 8_964_000_00
    records = table("record_months", on_record(YEAR, 1, "survivor", 1))
    months = family_months(payments, records, **RETIRED)
    assert sum(month.weight for month in months) == 6_000


def test_twelve_months_refused_are_not_0():
    rows = due(YEAR, 1, 2, "survivor", None, "widow")
    payments = paid(rows, {2: 500.0})
    row = total(payments)
    assert row.cents is None
    assert (row.rows, row.refused_rows, row.refused_weight) == (12, 12, 6_000)
    records = on_record(YEAR, 1, "survivor", 1, "savings_clause_403a5")
    months = family_months(
        payments, table("record_months", records), **RETIRED
    )
    assert {(m.weight, m.payments, m.refusal) for m in months} == {
        (500, (), "savings_clause_403a5")
    }


def test_one_refused_month_is_one():
    rows = due(YEAR[-1:], 1, 1, "retirement", None)
    row = total(paid(rows, {1: 3.0}))
    assert (row.rows, row.refused_rows, row.refused_weight) == (1, 1, 3)


def test_each_row_is_rounded_by_itself():
    rows = due(JANUARY, 1, 1, "retirement", "504.90")
    rows += due(JANUARY, 2, 1, "retirement", "182.90", "spouse")
    payments = paid(rows, {1: 1.0})
    assert payments["paid_cents"].tolist() == [504_00, 182_00]
    assert total(payments).cents == 686_00


def withheld(amounts, *dollars):
    """What the earnings test takes from each row of ``amounts``."""
    held = table("amounts", amounts)[list(KEYS["amounts"])]
    dimes = [None if d is None else int(10 * d) for d in dollars]
    return held.assign(withheld_dimes=pd.array(dimes, dtype="Int64"))


def test_the_earnings_test_comes_before_the_rounding():
    rows = due(JANUARY, 1, 1, "retirement", "1400.50")
    asked = paid(rows, {1: 1.0}, withheld=withheld(rows, 900))
    assert asked["paid_cents"].tolist() == [500_00]
    assert asked["withheld_dimes"].tolist() == [9_000]
    assert asked["earnings_test"].tolist() == ["asked"]
    rest = paid(rows, {1: 1.0}, withheld=withheld(rows, F("900.60")))
    assert rest["paid_cents"].tolist() == [499_00]
    without = paid(rows, {1: 1.0})
    assert without["paid_cents"].tolist() == [1_400_00]
    assert without["withheld_dimes"].isna().all()
    assert without["earnings_test"].tolist() == ["not_built"]


def test_withheld_goes_by_the_key_and_not_by_the_place():
    rows = due(JANUARY, 1, 1, "retirement", 100)
    rows += due(JANUARY, None, 1, "unknown", 200, "adult", source="file")
    rows += due(JANUARY, 2, 1, "retirement", None, "spouse")
    for held in (
        withheld(rows, 0, 50, None),
        withheld(rows, 0, 50, None).iloc[[2, 1, 0]],
        withheld(rows, 0, 50, None).iloc[:2],
    ):
        payments = paid(rows, {1: 1.0}, withheld=held)
        assert payments["worker_id"].fillna(0).tolist() == [1, 0, 2]
        assert payments["paid_cents"].fillna(-1).tolist() == [
            *(100_00, 150_00, -1)
        ]


def test_a_record_with_nobody_on_it():
    empty = on_record(span((2027, 3), (2027, 5)), 7, "survivor", 0)
    months = family_months(
        empty_rows("payments"), table("record_months", empty), **RETIRED
    )
    assert [m.family_id for m in months] == ["7"] * 3
    assert [m.benefit_month.month for m in months] == [3, 4, 5]
    assert {(m.weight, m.payments, m.refusal) for m in months} == {
        (0, (), None)
    }
    rows = due(YEAR, 1, 1, "retirement", 100)
    records = on_record(YEAR, 1, "retirement", 1)
    records += on_record(YEAR, 7, "survivor", 0)
    row = program_year(2027, rows, records, {1: 1.0})
    assert row.paid_oasi == 1_200_00
    assert row.payment_coverage.weight == 12


def test_the_fund_goes_with_the_record():
    before = span((2027, 12), (2028, 2))
    after = span((2028, 3), (2028, 11))
    rows = [
        *due(before, 1, 1, "disability", 1_600),
        *due(before, 1, 2, "disability", 800, "child"),
        *due(after, 1, 1, "retirement", 1_600),
        *due(after, 1, 2, "retirement", 800, "child"),
    ]
    weights = {1: 1.0, 2: 1.0}
    sums = add_up(paid(rows, weights), ["fund"], **RETIRED)
    assert dollars(sums) == {"DI": 7_200, "OASI": 21_600}
    records = on_record(before, 1, "disability", 2)
    records += on_record(after, 1, "retirement", 2)
    row = program_year(2028, rows, records, weights)
    assert (row.paid_di, row.paid_oasi) == (7_200_00, 21_600_00)


@pytest.mark.parametrize(
    ("word", "fund"), [("retirement", "OASI"), ("disability", "DI")]
)
def test_the_caller_says_which_fund_pays_an_unknown_record(word, fund):
    rows = due(JANUARY, None, 5, "unknown", 400, "child", source="file")
    payments = paid(rows, {5: 1.0})
    choice = {"unknown_kind": word}
    assert dollars(add_up(payments, ["fund"], **choice)) == {fund: 400}
    by_kind = add_up(payments, ["record_kind"], **choice)
    assert dollars(by_kind) == {"unknown": 400}
    (month,) = family_months(payments, empty_rows("record_months"), **choice)
    name = "file-5-unknown-child"
    assert month.family_id == name
    assert month.payments == (Payment("5", name, word, 400_00, F(1)),)


def test_an_own_file_amount_of_an_unknown_record():
    rows = due(YEAR, 5, 5, "unknown", 400, "worker", source="file")
    rows += due(YEAR, None, 5, "unknown", 100, "child", source="file")
    listed = people_of({5: 1.0})
    for word, right in (
        ("retirement", (4_800, 0, 0, 1_200, 0)),
        ("disability", (0, 4_800, 0, 1_200, 0)),
    ):
        # The two rows of one person differ in the worker alone.
        money = received(paid(rows, {5: 1.0}), listed, 2027, unknown_kind=word)
        assert parts(money, 5) == right


def test_a_weight_counts_exactly():
    payments = paid(due(YEAR, 1, 1, "retirement", 100), {1: 1_234.56})
    assert total(payments).cents == 1_481_472_00
    third = paid(due(YEAR, 1, 1, "retirement", 100), {1: F("0.1")})
    assert total(third).cents == 120_00


def test_two_laws_are_never_one_sum():
    rows = due(YEAR, 1, 1, "retirement", 100)
    rows += due(YEAR, 1, 1, "retirement", 90, law="lower")
    payments = paid(rows, {1: 1.0})
    refuses("TWO_LAWS", add_up, payments, ["paid_year"], **RETIRED)
    sums = add_up(payments, ["law"], **RETIRED)
    assert dollars(sums) == {"lower": 1_080, "today": 1_200}
    pd.testing.assert_frame_equal(add_up(payments, "law", **RETIRED), sums)
    records = on_record(YEAR, 1, "retirement", 1)
    refuses(
        "TWO_LAWS",
        *(family_months, payments, table("record_months", records)),
        **RETIRED,
    )
    one_law = payments[payments["law"] == "lower"]
    refuses(
        "TWO_LAWS",
        *(family_months, one_law, table("record_months", records)),
        **RETIRED,
    )
    money = received(payments, people_of({1: 1.0}), 2027, **RETIRED)
    assert money["law"].tolist() == ["lower", "today"]
    assert money["retirement"].tolist() == [1_080, 1_200]
    refuses("TWO_LAWS", tax_not_built, money, {1: 1.0})


def people_of(weights):
    """What ``listed_people`` gives for these people, all alive."""
    return pd.DataFrame(
        {
            "person_id": np.array(sorted(weights), dtype="int64"),
            "weight": [float(weights[p]) for p in sorted(weights)],
            "lives_at_end": True,
        }
    )


def test_received_leaves_nobody_out_and_adds_no_refused_month():
    rows = due(YEAR, 1, 1, "retirement", 100)
    rows += due(YEAR[:3], 2, 1, "survivor", 50, "widow")
    rows += due(YEAR[3:5], 2, 1, "survivor", None, "widow")
    rows += due(YEAR[4:5], 3, 1, "retirement", None, "spouse")
    payments = paid(rows, {1: 1.0})
    money = received(payments, people_of({1: 1, 2: 1}), 2027, **RETIRED)
    # Two rows of one month are one refused month.
    assert parts(money, 1) == (1_200, 0, None, None, 2)
    assert parts(money, 2) == (0, 0, 0, 0, 0)
    later = received(payments, people_of({1: 1, 2: 1}), 2028, **RETIRED)
    assert parts(later, 1) == (0, 0, 0, 0, 0)


def test_tax_is_refused_for_everybody_with_benefits():
    rows = due(YEAR, 1, 1, "retirement", 100)
    rows += due(YEAR, 2, 2, "retirement", None)
    weights = {1: 1.5, 2: 2.5, 3: 1.0}
    payments = paid(rows, weights)
    money = received(payments, people_of(weights), 2027, **RETIRED)
    units = tax_not_built(money, weights)
    assert [(u.unit_id, u.year, u.weight, u.refusal) for u in units] == [
        ("1", 2027, F("1.5"), "tax_not_built"),
        ("2", 2027, F("2.5"), "tax_not_built"),
    ]
    refuses("WEIGHT_MISSING", tax_not_built, money, {1: 1.0})


def test_families_of_file_amounts_and_of_unknown_workers():
    """A refused record doesn't hold the file amount of one of its people."""
    rows = due(JANUARY, 1, 2, "retirement", None, "spouse")
    rows += due(JANUARY, 1, 2, "retirement", 300, "adult", source="file")
    rows += due(JANUARY, None, 3, "survivor", None, "widow", reason="late")
    rows += due(
        *(JANUARY, None, 4, "unknown", None, "child"),
        **{"source": "file", "reason": "stepchild"},
    )
    records = on_record(JANUARY, 1, "retirement", 1, "savings_clause_403a5")
    months = family_months(
        paid(rows, {2: 2.0, 3: 3.0, 4: 4.0}),
        table("record_months", records),
        **RETIRED,
    )
    name = "file-2-retirement-adult"
    assert [
        (m.family_id, m.weight, m.payments, m.refusal) for m in months
    ] == [
        ("1", 2, (), "savings_clause_403a5"),
        (name, 2, (Payment("2", name, "retirement", 300_00, F(2)),), None),
        ("file-4-unknown-child", 4, (), "stepchild"),
        ("unknown-3", 3, (), "late"),
    ]


def test_payment_rows_keeps_every_row_in_its_form():
    rows = four_people()
    payments = paid(rows, FOUR)
    check_rows("payments", payments)
    assert len(payments) == len(rows)
    assert payments["lives_here"].all()
    assert payments["paid_year"].min() == 2027
    nothing = GroupYear(
        *(LAW, 2027),
        *map(
            empty_rows, ("amounts", "record_months", "rules_used", "records")
        ),
    )
    check_rows("payments", payment_rows(nothing, {}))
    assert not len(payment_rows(nothing, {}))
    empty = total(payment_rows(nothing, {}))
    assert (empty.cents, empty.rows, empty.refused_weight) == (None, 0, 0)


# What is refused -----------------------------------------------------------


def refuses(code, function, *inputs, **more):
    """The call is refused with this code; what it says comes back."""
    with pytest.raises(JoinedRunError) as refusal:
        function(*inputs, **more)
    assert refusal.value.code == code
    return refusal.value.detail


ONE = due(YEAR, 1_234_567, 1_234_567, "retirement", 100)
ONES = {1_234_567: 2.0}


@pytest.mark.parametrize(
    ("weights", "code"),
    [
        ({}, "WEIGHT_MISSING"),
        ({1_234_567: 0.0}, "BAD_WEIGHT"),
        ({1_234_567: -1.0}, "BAD_WEIGHT"),
        ({1_234_567: float("nan")}, "BAD_WEIGHT"),
        ({1_234_567: float("inf")}, "BAD_WEIGHT"),
        ({1_234_567: None}, "BAD_WEIGHT"),
        ({1_234_567: "2"}, "BAD_WEIGHT"),
        # No float holds a third, so a sum would be off.
        ({1_234_567: F(1, 3)}, "BAD_WEIGHT"),
    ],
)
def test_a_missing_or_a_bad_weight(weights, code):
    _, year = group_years(ONE)
    detail = refuses(code, payment_rows, year, weights)
    assert "11 row(s)" in detail
    assert "1234567" not in detail


@pytest.mark.parametrize(
    ("dollars_held", "change", "code"),
    [
        (None, None, "WITHHELD_MISSING"),
        (0, lambda t: t.iloc[:0], "WITHHELD_MISSING"),
        (101, None, "WITHHELD_ABOVE_DUE"),
        (-1, None, "WITHHELD_BELOW_ZERO"),
        (0, lambda t: t.assign(person_id=3), "WITHHELD_MISSING"),
        (0, lambda t: pd.concat([t, t]), "REPEATED_KEY"),
        (0, lambda t: t.drop(columns="law"), "WRONG_COLUMNS"),
        (
            0,
            lambda t: pd.concat([t, t.assign(person_id=3)]),
            "WITHHELD_WITHOUT_AMOUNT",
        ),
    ],
)
def test_a_wrong_table_of_what_is_withheld(dollars_held, change, code):
    rows = due(JANUARY, 1, 1, "retirement", 100)
    (year,), held = group_years(rows), withheld(rows, dollars_held)
    held = held if change is None else change(held)
    refuses(code, payment_rows, year, {1: 1.0}, withheld=held)


def test_nothing_is_withheld_from_an_unknown_amount():
    rows = due(JANUARY, 1, 1, "retirement", None)
    (year,), held = group_years(rows), withheld(rows, 5)
    refuses(
        *("WITHHELD_WITHOUT_AMOUNT", payment_rows, year, {1: 1.0}),
        withheld=held,
    )


@pytest.mark.parametrize("word", [None, "", "unknown", "survivor", "OASI"])
def test_the_kind_of_unknown_records_has_to_be_chosen(word):
    payments, records = paid(ONE, ONES), empty_rows("record_months")
    choice = {"unknown_kind": word}
    refuses("UNKNOWN_KIND_MISSING", add_up, payments, ["law"], **choice)
    refuses("UNKNOWN_KIND_MISSING", family_months, payments, records, **choice)
    listed = people_of(ONES)
    refuses("UNKNOWN_KIND_MISSING", received, payments, listed, 2027, **choice)
    with pytest.raises(TypeError):
        add_up(payments, ["law"])


@pytest.mark.parametrize(
    "by", [["household_id"], ["law", "cents"], "household_id", ["law", "law"]]
)
def test_a_sum_by_something_that_is_not_a_column(by):
    refuses("NOT_A_COLUMN", add_up, paid(ONE, ONES), by, **RETIRED)


def test_somebody_paid_and_not_listed():
    payments = paid(ONE, ONES)
    detail = refuses(
        *("PAID_AND_NOT_LISTED", received, payments),
        *(people_of({2: 1.0}), 2027),
        **RETIRED,
    )
    assert "1234567" not in detail
    # A refused month needs a listed person too.
    refused = paid(due(JANUARY, 1, 1, "retirement", None), {1: 1.0})
    refuses(
        *("PAID_AND_NOT_LISTED", received, refused),
        *(people_of({2: 1.0}), 2027),
        **RETIRED,
    )


@pytest.mark.parametrize(
    ("change", "code"),
    [
        (lambda t: t.assign(weight=3.0), "TWO_WEIGHTS"),
        (
            lambda t: pd.concat([t, t.assign(person_id=3, weight=np.nan)]),
            "BAD_WEIGHT",
        ),
        (lambda t: pd.concat([t, t]), "REPEATED_KEY"),
        (lambda t: t.drop(columns="weight"), "WRONG_COLUMNS"),
        (lambda t: t.assign(person_id=1.0), "WRONG_COLUMNS"),
    ],
)
def test_a_wrong_list_of_people(change, code):
    payments, listed = paid(ONE, ONES), change(people_of(ONES))
    refuses(code, received, payments, listed, 2027, **RETIRED)


def test_nobody_dead_is_paid_on_their_own_record():
    rows = due(JANUARY, 1, 1, "survivor", 100, "retired_worker")
    refuses(
        *("OWN_BENEFIT_OF_THE_DEAD", received, paid(rows, {1: 1.0})),
        *(people_of({1: 1.0}), 2027),
        **RETIRED,
    )


@pytest.mark.parametrize(
    ("worker", "role", "source"),
    [
        (2, "retired_worker", "rules"),
        (2, "worker", "file"),
        (1, "spouse", "rules"),
    ],
)
def test_an_own_benefit_is_on_the_own_record(worker, role, source):
    """A wife's benefit marked as a worker's would count as her own."""
    rows = due(JANUARY, worker, 1, "retirement", 100, role, source=source)
    refuses(
        *("WORKER_DISAGREES", received, paid(rows, {1: 1.0})),
        *(people_of({1: 1.0}), 2027),
        **RETIRED,
    )


def test_received_needs_a_law():
    refuses(
        *("NO_LAW", received, empty_rows("payments"), people_of(ONES), 2027),
        **RETIRED,
    )


@pytest.mark.parametrize(
    ("column", "value", "code"),
    [
        ("paid_year", 2026, "WRONG_YEAR"),
        ("paid_cents", 100_10, "PAID_DISAGREES"),
        ("paid_cents", 101_00, "PAID_DISAGREES"),
        ("paid_cents", 99_00, "PAID_DISAGREES"),
        ("paid_cents", pd.NA, "AMOUNT_OR_REASON"),
        ("reason", "late", "AMOUNT_OR_REASON"),
        ("withheld_dimes", 5, "WITHHELD_DISAGREES"),
        ("earnings_test", "asked", "WITHHELD_DISAGREES"),
        ("weight", float("nan"), "BAD_WEIGHT"),
        ("weight", 0.0, "BAD_WEIGHT"),
        ("weight", 5.0, "TWO_WEIGHTS"),
        ("role", "uncle", "BAD_WORD"),
    ],
)
def test_changed_payments_are_refused(column, value, code):
    payments = paid(ONE, ONES)
    payments.loc[3, column] = value
    records = table(
        "record_months", on_record(YEAR, 1_234_567, "retirement", 1)
    )
    refuses(code, add_up, payments, ["law"], **RETIRED)
    refuses(code, family_months, payments, records, **RETIRED)
    refuses(code, received, payments, people_of(ONES), 2027, **RETIRED)


FULL = on_record(YEAR, 1, "retirement", 1)


@pytest.mark.parametrize(
    ("records", "code"),
    [
        ([], "AMOUNT_WITHOUT_A_RECORD_MONTH"),
        (FULL[1:], "AMOUNT_WITHOUT_A_RECORD_MONTH"),
        (
            on_record(YEAR, 9, "retirement", 0),
            "AMOUNT_WITHOUT_A_RECORD_MONTH",
        ),
        (
            FULL + on_record([*YEAR[:3], *YEAR[4:]], 9, "retirement", 0),
            "RECORD_SKIPS_A_MONTH",
        ),
        # A record goes on to the last month asked, also with nobody on it.
        (
            FULL + on_record(YEAR[:3], 9, "retirement", 0),
            "RECORD_SKIPS_A_MONTH",
        ),
        (
            FULL[1:] + on_record(YEAR[:1], 1, "retirement", 1, "late"),
            "REFUSAL_DISAGREES",
        ),
        (on_record(YEAR, 1, "disability", 1), "KIND_DISAGREES"),
        (on_record(YEAR, 1, "retirement", 2), "PEOPLE_DISAGREE"),
        (on_record(YEAR, 1, "retirement", 0), "PEOPLE_DISAGREE"),
        (FULL + FULL, "REPEATED_KEY"),
    ],
)
def test_records_that_do_not_fit_the_payments(records, code):
    payments = paid(due(YEAR, 1, 1, "retirement", 100), {1: 1.0})
    records = table("record_months", records)
    refuses(code, family_months, payments, records, **RETIRED)


def test_a_refused_row_on_an_answered_record():
    rows = due(YEAR[1:], 1, 1, "retirement", 100)
    rows += due(YEAR[:1], 1, 1, "retirement", None)
    payments, records = paid(rows, {1: 1.0}), table("record_months", FULL)
    refuses("REFUSAL_DISAGREES", family_months, payments, records, **RETIRED)


def test_rows_that_no_family_can_hold():
    none = empty_rows("record_months")
    rows = due(JANUARY, None, 1, "retirement", 100)
    payments = paid(rows, {1: 1.0})
    refuses("PAID_WITHOUT_A_WORKER", family_months, payments, none, **RETIRED)
    rows = due(JANUARY, None, 1, "survivor", None, "widow")
    rows += due(JANUARY, None, 1, "retirement", None, "spouse")
    payments = paid(rows, {1: 1.0})
    refuses("FAMILY_TWICE", family_months, payments, none, **RETIRED)


# Drawn sets ----------------------------------------------------------------

THREE_YEARS = span(START, (2029, 11))
AUXILIARY = {
    "retirement": ("spouse", "child"),
    "disability": ("spouse_child_in_care", "child"),
    "survivor": ("widow", "child"),
}


def drawn(rng):
    """Up to 30 people, three years, a tenth of the months refused."""
    ids = [int(p) for p in rng.choice(900, rng.integers(2, 31), False)]
    weights = {p: round(float(rng.uniform(0.5, 3_000)), 2) for p in ids}
    rows, records = [], []

    def amount():
        return None if rng.random() < 0.1 else F(int(rng.integers(30_000)), 10)

    for worker in ids[: len(ids) // 2 + 1]:
        kind = str(rng.choice(list(AUXILIARY)))
        others = [p for p in ids if p != worker and rng.random() < 0.1]
        first = int(rng.integers(len(THREE_YEARS)))
        for month in THREE_YEARS[first:]:
            refused = amount() is None
            on_it = [p for p in others if rng.random() < 0.9]
            found = [(p, str(rng.choice(AUXILIARY[kind]))) for p in on_it]
            if kind != "survivor":
                found.append((worker, None))
            for person, role in found:
                due_now = F(int(rng.integers(30_000)), 10)
                rows += due(
                    *([month], worker, person, kind),
                    *(None if refused else float(due_now), role),
                )
            why = "savings_clause_403a5" if refused else None
            records += on_record([month], worker, kind, len(found), why)
    for person in ids:
        if person == ids[0] or rng.random() < 0.2:
            for month in THREE_YEARS:
                now = amount()
                rows += due(
                    *([month], None, person, "unknown"),
                    *(None if now is None else float(now), "child"),
                    source="file",
                )
        if rng.random() < 0.1:
            rows += due(
                THREE_YEARS[-5:], None, person, "survivor", None, "widow"
            )
    return rows, records, weights


def known(cents):
    """The sum of the cents that aren't missing."""
    return sum((c for c in cents if c is not None), F())


@pytest.mark.parametrize("seed", range(200))
def test_every_way_to_add_up_gives_the_same(seed):
    rng = np.random.default_rng([2027, seed])
    rows, records, weights = drawn(rng)
    payments, records = paid(rows, weights), table("record_months", records)
    word = {"unknown_kind": str(rng.choice(["retirement", "disability"]))}
    sums = {
        name: add_up(payments, [name], **word)
        for name in ("person_id", "worker_id", "fund", "role", "paid_year")
    }
    # By hand, with a weight for each row.
    right = sum(
        (
            F(str(weights[row[3]])) * (row[6] // 10 * 100)
            for row in rows
            if row[6] is not None
        ),
        F(),
    )
    refused = sum(F(str(weights[row[3]])) for row in rows if row[6] is None)
    for held in sums.values():
        assert known(held["cents"]) == right
        assert held["refused_weight"].sum() == refused
        assert held["rows"].sum() == len(rows)

    # What people receive.
    money = pd.concat(
        received(payments, people_of(weights), year, **word)
        for year in (2027, 2028, 2029)
    )
    assert len(money) == 3 * len(weights)
    whole = money[money["refused_months"] == 0]
    names = ["retirement", "disability", "survivors", "dependents"]
    got = Counter()
    for person, *four in whole[["person_id", *names]].itertuples(index=False):
        got[person] += 100 * F(str(weights[person])) * sum(four)
    by_year = add_up(payments, ["person_id", "paid_year"], **word)
    answered = by_year[by_year["refused_rows"] == 0]
    want = Counter()
    for row in answered.itertuples(index=False):
        want[row.person_id] += row.cents
    assert {p: c for p, c in got.items() if c} == {
        p: c for p, c in want.items() if c
    }

    # The families hold the same.
    months = family_months(payments, records, **word)
    held = [p for month in months for p in month.payments]
    assert sum((p.weight * p.cents for p in held), F()) == right
    assert len(held) == sum(row[6] is not None for row in rows)
    assert sum(m.weight for m in months if m.refusal) == refused
    assert sum(m.weight for m in months) == sum(
        F(str(weights[row[3]])) for row in rows
    )

    # Shuffled rows change nothing.
    mixed = payments.sample(frac=1, random_state=seed)
    for name in ("person_id", "worker_id", "fund"):
        after = add_up(mixed, [name], **word)
        pd.testing.assert_frame_equal(after, sums[name])
    # Tables put together repeat the numbers of their rows.
    mixed.index = np.arange(len(mixed)) // 2
    turned = records.sample(frac=1, random_state=seed)
    assert family_months(mixed, turned, **word) == months
    again = received(mixed, people_of(weights)[::-1], 2028, **word)
    first = money[money["year"] == 2028].reset_index(drop=True)
    pd.testing.assert_frame_equal(again, first)

    # One more refused row raises no sum, and neither does a refusal instead
    # of an amount.
    extra = due([THREE_YEARS[0]], 999, min(weights), "retirement", None)
    more = pd.concat([payments, paid(extra, weights)], ignore_index=True)
    assert known(add_up(more, ["fund"], **word)["cents"]) == right
    answered = payments.index[payments["reason"].isna()]
    if len(answered):
        fewer = payments.copy()
        place = answered[int(rng.integers(len(answered)))]
        fewer.loc[place, ["due_dimes", "paid_cents"]] = pd.NA
        fewer.loc[place, "reason"] = "late"
        less = add_up(fewer, ["fund"], **word)
        lost = payments.loc[place, ["weight", "paid_cents"]]
        assert known(less["cents"]) == right - F(str(lost.iloc[0])) * int(
            lost.iloc[1]
        )


PARAMS = ssa_params()
OLD_AGE = g.OwnBenefitKind.OLD_AGE
KINDS = {
    "retirement": g.FamilyKind.RETIREMENT,
    "disability": g.FamilyKind.DISABILITY,
    "survivor": g.FamilyKind.SURVIVOR,
}


def drawn_household(rng):
    """One or two workers' records, with a dually entitled spouse."""

    def dimes(low, high):
        return F(int(rng.integers(10 * low, 10 * high)), 10)

    kind = str(rng.choice(list(KINDS)))
    pia, own_pia = dimes(800, 3_000), dimes(100, 1_200)
    own = g.OwnBenefit(OLD_AGE, own_pia, birth_year=1960)
    both, no_care = rng.random() < 0.6, {"child_in_care": False}
    role = g.Role.WIDOW if kind == "survivor" else g.Role.SPOUSE
    first = {} if kind == "survivor" else {"own_benefit_first": True}
    adult = g.Beneficiary(
        *("2", role),
        birth_year=1960,
        **({"own_benefit": own, **first} if both else {}),
        # A widow's child in care that nobody knows about is refused.
        **({} if rng.random() < 0.4 or role is g.Role.SPOUSE else no_care),
    )
    children = [
        g.Beneficiary(str(3 + i), g.Role.CHILD)
        for i in range(int(rng.integers(0, 4)))
    ]
    entitled = kind == "retirement"
    state = g.RecordState(
        *(KINDS[kind], pia, pia * int(rng.integers(15, 19)) // 1 / 10),
        worker=(
            g.OwnBenefit(OLD_AGE, pia, birth_year=1960) if entitled else None
        ),
        worker_birth_year=1960 if kind != "disability" else 1970,
        eligibility_year=2022 if kind != "disability" else None,
        widow_drc_savings_clause=False,
        insured_at_death=(
            g.InsuredAtDeath.FULLY if kind == "survivor" else None
        ),
    )
    records = {"his": g.HouseholdRecord("1", state, (adult, *children))}
    if both:
        records["hers"] = g.HouseholdRecord(
            "2",
            g.RecordState(
                *(g.FamilyKind.RETIREMENT, own_pia, 2 * own_pia), worker=own
            ),
        )
    return records


@pytest.mark.parametrize("seed", range(100))
def test_the_families_are_those_of_the_payment_rules(seed):
    """The same month by ``family_month``, from the outcome itself."""
    rng = np.random.default_rng([415, seed])
    records, now = drawn_household(rng), g.YearMonth(2027, 1)
    outcome = g.household_month_outcome(
        records,
        payment_month=now,
        params=PARAMS,
        guards={
            key: g.SavingsClauseGuard(now, earlier_months_unknown=False)
            for key in records
        },
    )
    weights = {
        person: round(float(rng.uniform(1, 3_000)), 2)
        for person in range(1, 7)
    }
    reason = outcome.unsupported and outcome.unsupported.reason.value
    amounts, months = [], []
    for key, record in records.items():
        worker, kind = int(record.worker_id), record.state.kind.value
        if reason:
            people = [
                (int(b.beneficiary_id), b.role) for b in record.beneficiaries
            ]
            found = [(p, role.value, None) for p, role in people]
            if kind != "survivor":
                found.append((worker, OWN[kind], None))
        else:
            result = outcome.benefits.records[key]
            found = [
                (int(b.beneficiary_id), b.role.value, b.auxiliary_payable)
                for b in result.beneficiaries
            ]
            if result.worker_benefit is not None:
                found.append((worker, OWN[kind], result.worker_benefit))
        for person, role, amount in found:
            assert amount is None or (10 * amount).denominator == 1
            amounts.append(
                (LAW, JANUARY[0], worker, person, kind, role)
                + (None if amount is None else int(10 * amount), "rules")
                + (reason,)
            )
        months += on_record(JANUARY, worker, kind, len(found), reason)
    mine = family_months(
        paid(amounts, weights), table("record_months", months), **RETIRED
    )
    exact = {str(row[3]): F(str(weights[row[3]])) for row in amounts}
    theirs = family_month(
        *("home", now, outcome, {k: r.worker_id for k, r in records.items()}),
        *(dict.fromkeys(records, F(0)), exact),
    )
    assert {month.refusal for month in mine} == {theirs.refusal}

    def in_order(payments):
        return sorted(payments, key=lambda p: (p.person_id, p.worker_id))

    held = [p for month in mine for p in month.payments]
    assert in_order(held) == in_order(theirs.payments)
    assert bool(held) == (reason is None)


def a_worker(year):
    """Somebody with 60,000 of covered wages, for the payroll columns."""
    covered = dict.fromkeys(
        ("covered_self_employment", "noncovered", "unresolved"), 0
    ) | {"covered_wage": PROBABILITY_DENOMINATOR}
    pay = (
        EarningsComponent(
            60_000_00, StatusProbabilities(**covered), "ordinary"
        ),
    )
    outcomes = independent_joint_outcomes(pay)
    return PersonYear("worker", year, F(1), pay, outcomes, False)


PAYROLL = PayrollParameters(
    taxable_maximum_cents=100_000_00,
    employee_rate=F(62, 1000),
    employer_rate=F(62, 1000),
    self_employment_rate=F(124, 1000),
    net_earnings_tax_rate=F(153, 1000),
    se_threshold_cents=400_00,
    church_threshold_cents=100_00,
)


def program_year(year, amounts, records, weights):
    """The yearly program table's row for the months paid in this year."""
    payments = paid(amounts, weights)
    payments = payments[payments["paid_year"] == year]
    months = table("record_months", records)
    months = months[(months["benefit_month"] + 1) // 12 == year]
    money = received(payments, people_of(weights), year, **RETIRED)
    (row,) = build_yearly_program_table(
        (year,),
        family_months=family_months(payments, months, **RETIRED),
        people=[a_worker(year)],
        refused_people=[],
        payroll_parameters={year: PAYROLL},
        unit_taxes=tax_not_built(money, weights),
    )
    return row


@pytest.mark.parametrize(
    ("year", "cents", "weight"),
    [
        (2027, 11_100_000_000, 12 * (3 * 2_500 + 500 + 1_000)),
        (2028, 7_600_000_000, 2_500 * (6 * 3 + 6 * 2) + 1_000),
    ],
)
def test_the_yearly_program_table_pays_the_same(year, cents, weight):
    row = program_year(year, four_people(), four_records(), FOUR)
    assert (row.paid_oasi, row.paid_di) == (cents, 0)
    assert row.tax_oasi is None
    covered = row.payment_coverage
    assert (covered.weight, covered.refused_rows) == (weight, 0)
    assert row.tax_coverage.refused_share == 1
