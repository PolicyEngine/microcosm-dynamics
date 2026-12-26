"""Tests of the benefits of people who left. Everybody is made up.

Uwe (1) and his wife (2), Vera (3) and Will (5) were born on 2 January 1960
and claim at 67, in January 2027. Zoe (4) was born on 2 September 1968 and
plans to claim at 62. Uwe and Vera leave in June 2030, Will in December 2030,
and Zoe in March 2029, before her claim. His wife stays.
"""

import copy
from dataclasses import replace
from datetime import date
from fractions import Fraction as F
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.claiming import months_early, months_late
from populace_dynamics.joined import abroad_paid
from populace_dynamics.joined.abroad_paid import (
    CLAIM_AFTER_LEAVING,
    NO_NEW_PAY_FROM_THE_YEAR_OF_LEAVING,
    RecordsAbroad,
    abroad_list,
    abroad_years,
    as_if_here,
    counts,
    split_abroad,
)
from populace_dynamics.joined.lives_book import Book
from populace_dynamics.joined.payments import (
    add_up,
    family_months,
    listed_people,
    payment_rows,
    received,
)
from populace_dynamics.joined.price_group import (
    Lives,
    Opening,
    StandInRecords,
    price_group,
)
from populace_dynamics.joined.run_calendar import (
    JoinedRunError,
    cohort_year,
    month_index,
    month_reached,
    paid_year,
)
from populace_dynamics.joined.yearly_table import KEYS, check_rows, empty_rows
from tests.joined.test_lives_book import Town, begun, village
from tests.track_b_gross_benefit_support import ssa_params

RETIRED = {"unknown_kind": "retirement"}
UWE, WIFE, VERA, ZOE, WILL = 1, 2, 3, 4, 5
KEY = list(KEYS["payments"])
#: Flat wages, because the published ones end before these people claim.
LAW = ssa_params(
    nawi=dict.fromkeys(range(1951, 2101), 60_000.0),
    wage_base=dict.fromkeys(range(1951, 2101), 1e9),
)


def month(when):
    return None if when is None else month_index(*when)


def table(name, rows=()):
    """The rows as the table ``name``, in its types."""
    empty, rows = empty_rows(name), list(rows)
    if not rows:
        return empty
    return pd.DataFrame(rows, columns=list(empty)).astype(empty.dtypes)


# A small world --------------------------------------------------------------


def who(
    weight=1.0, born=(1960, 1, 2), plan=804, leaves=None, dies=None, **more
):
    """The cells of ``people``; ``plan`` is an age in months or a word."""
    drawn = isinstance(plan, int)
    return {
        **dict(
            zip(("birth_year", "birth_month", "birth_day"), born, strict=True)
        ),
        "birth_date_drawn": False,
        "sex": "female",
        "weight": weight,
        "entry_kind": "incumbent",
        "first_year": 2024,
        "first_status": "never_married",
        "departure_month": month(leaves),
        "death_month": month(dies),
        "claim_plan": "drawn" if drawn else plan,
        "claim_age_months": plan if drawn else None,
    } | more


def book_of(people, marriages=(), pay=(), last=2040):
    """``marriages`` are (one, other, start, end, how it ended)."""
    names, rows = list(empty_rows("people")), []
    for one, other, start, *rest in marriages:
        end, ended = rest or (None, "")
        cells = (month(start), month(end), ended, True)
        rows += [(one, other, *cells), (other, one, *cells)]
    return Book(
        people=table(
            "people",
            [
                tuple(({"person_id": one} | cells).get(n) for n in names)
                for one, cells in people.items()
            ],
        ),
        disability_periods=empty_rows("disability_periods"),
        homes=empty_rows("homes"),
        marriages=table("marriages", rows),
        events=empty_rows("events"),
        pay=table("past_pay", pay),
        known_through=month((last, 12)),
    )


class Later:
    """Later records from given full benefits, or the texts instead."""

    def __init__(self, book, full, january=lambda one, year: None):
        self.people = book.people.set_index("person_id")
        self.full, self.each_january = full, january
        self.asked = []

    def new(self, person_id, event, month):
        self.asked.append((person_id, event, month))
        full = self.full.get(person_id, "not_insured")
        if isinstance(full, str):
            return full
        born = self.people.loc[person_id]
        born = date(born.birth_year, born.birth_month, born.birth_day)
        year, age = cohort_year(born), month - month_reached(born, 0)
        return {
            "worker_id": person_id,
            "basis": "career",
            "kind": {"claim": "retirement"}.get(event, "survivor"),
            "eligibility_year": min(year + 62, month // 12),
            "eligibility_dimes": round(10 * full),
            "aime": 4_000,
            "first_month": month,
            "reduction_months": (
                months_early(age, year, LAW) if event == "claim" else 0
            ),
            "credit_months": months_late(age, year, LAW),
            "first_disability_month": None,
            "insured": "fully",
        }

    def january(self, row, year):
        self.asked.append((row["worker_id"], "january", year))
        return self.each_january(row["worker_id"], year) or row

    def years_asked(self, person):
        """The years of pay about which January asked."""
        return [
            y for p, what, y in self.asked if (p, what) == (person, "january")
        ]


def priced(book, ask, last, amounts=(), law="today"):
    """The payments and the records' months, up to the month ``last``."""
    nothing = {
        name: empty_rows(name)
        for name in ("records", "places", "closed_rights")
    }
    years = list(
        price_group(
            book.people["person_id"].tolist(),
            Lives.of(book),
            Opening(file_amounts=table("file_amounts", amounts), **nothing),
            ask,
            law_name=law,
            law=LAW,
            increases=dict.fromkeys(range(2000, 2101), 0),
            months_paid_after_recovery=2,
            last=month(last),
        )
    )
    weights = dict(
        zip(book.people["person_id"], book.people["weight"], strict=True)
    )
    return (
        pd.concat([payment_rows(y, weights) for y in years]),
        pd.concat([year.record_months for year in years]),
    )


def through(book, ask, last, **more):
    """A run through a book with departures."""
    abroad = RecordsAbroad(ask, book)
    payments, months = priced(as_if_here(book), abroad, last, **more)
    split = split_abroad(payments, months, book)
    return SimpleNamespace(
        book=book,
        ask=ask,
        payments=payments,
        record_months=months,
        touched=abroad.touched(),
        split=split,
        here=split.here,
        abroad=split.abroad,
    )


def the_five(**changes):
    people = {
        UWE: who(2_000.0, leaves=(2030, 6)),
        WIFE: who(1_500.0),
        VERA: who(1_000.0, leaves=(2030, 6)),
        ZOE: who(500.0, born=(1968, 9, 2), plan=744, leaves=(2029, 3)),
        WILL: who(100.0, leaves=(2030, 12)),
    }
    for person, cells in changes.items():
        people[int(person[1:])] |= cells
    return book_of(people, [(UWE, WIFE, (1990, 1))])


def their_records(book, **full):
    """Nobody knows what Uwe earned in the year in which he leaves."""
    full = {f"p{UWE}": 1_500, "p3": 1_200, "p4": 900, "p5": 1_000} | full
    return Later(
        book,
        {int(person[1:]): dollars for person, dollars in full.items()},
        lambda one, year: (
            "pay_unknown" if one == UWE and year >= 2030 else None
        ),
    )


NOVEMBER_2032 = (2032, 11)


@pytest.fixture(scope="module")
def run():
    book = the_five()
    return through(book, their_records(book), NOVEMBER_2032)


def dollars(rows, person):
    """What a person is paid in each year, in dollars."""
    rows = rows[(rows["person_id"] == person) & rows["paid_cents"].notna()]
    cents = rows.groupby("paid_year")["paid_cents"].sum()
    return {int(year): int(paid) // 100 for year, paid in cents.items()}


def weighted(rows):
    """The dollars of each year, each person with the weight."""
    sums = add_up(rows, ["paid_year"], **RETIRED)
    return {
        year: 0 if cents is None else cents / 100
        for year, cents in zip(sums["paid_year"], sums["cents"], strict=True)
    }


def refuses(code, function, *inputs, **more):
    """The call is refused with this code; what it says comes back."""
    with pytest.raises(JoinedRunError) as refusal:
        function(*inputs, **more)
    assert refusal.value.code == code
    return refusal.value.detail


def same(one, other):
    pd.testing.assert_frame_equal(one, other)


# Five people ----------------------------------------------------------------


def test_a_departure_no_longer_stops_the_run(run):
    book = the_five()
    refuses(
        *("DEPARTURE_NOT_BUILT", priced),
        *(book, their_records(book), NOVEMBER_2032),
    )
    assert dollars(run.here, UWE) == {
        **{2027: 16_500, 2028: 18_000, 2029: 18_000, 2030: 9_000}
    }
    assert dollars(run.abroad, UWE) == {
        **{2030: 9_000, 2031: 18_000, 2032: 18_000}
    }
    assert dollars(run.here, WIFE) == {
        **{2027: 8_250, 2028: 9_000, 2029: 9_000, 2030: 9_000},
        **{2031: 9_000, 2032: 9_000},
    }
    assert dollars(run.abroad, WIFE) == {}
    assert dollars(run.here, VERA) == {
        **{2027: 13_200, 2028: 14_400, 2029: 14_400, 2030: 7_200}
    }
    assert dollars(run.abroad, VERA) == {
        **{2030: 7_200, 2031: 14_400, 2032: 14_400}
    }
    assert dollars(run.here, WILL) == {
        **{2027: 11_000, 2028: 12_000, 2029: 12_000, 2030: 12_000}
    }
    assert dollars(run.abroad, WILL) == {2031: 12_000, 2032: 12_000}
    assert weighted(run.here) == {
        2027: 59_675_000,
        2028: 65_100_000,
        2029: 65_100_000,
        2030: 39_900_000,
        2031: 13_500_000,
        2032: 13_500_000,
    }
    assert weighted(run.abroad) == {
        **{2030: 25_200_000, 2031: 51_600_000, 2032: 51_600_000}
    }


def test_a_claim_after_the_departure_is_refused_and_abroad(run):
    rows = run.payments[run.payments["person_id"] == ZOE]
    assert set(rows["reason"]) == {CLAIM_AFTER_LEAVING}
    assert rows["benefit_month"].min() == month((2030, 9))
    assert ZOE not in set(run.here["person_id"])
    hers = run.abroad[run.abroad["person_id"] == ZOE]
    assert hers.groupby("paid_year").size().to_dict() == {
        **{2030: 3, 2031: 12, 2032: 12}
    }


def test_the_record_of_somebody_abroad_goes_on(run):
    rows = run.payments[run.payments["worker_id"] == UWE]
    own, hers = (rows[rows["person_id"] == p] for p in (UWE, WIFE))
    assert set(own["due_dimes"]) == {15_000}
    assert set(hers["due_dimes"]) == {7_500}
    assert set(hers["role"]) == {"spouse"}
    last = month(NOVEMBER_2032)
    assert own["benefit_month"].max() == hers["benefit_month"].max() == last

    book = the_five()
    alone, _ = priced(as_if_here(book), their_records(book), NOVEMBER_2032)
    lost = alone[(alone["worker_id"] == UWE) & alone["reason"].notna()]
    assert set(lost["reason"]) == {"pay_unknown"}
    assert set(lost["person_id"]) == {UWE, WIFE}
    assert lost["benefit_month"].min() == month((2031, 1))


def test_a_claim_abroad_can_refuse_a_record_at_home():
    """She'd be on his record at 62, and nobody knows what comes off there."""
    wife = who(500.0, born=(1968, 9, 2), plan=744, leaves=(2029, 3))
    book = book_of({1: who(100.0), 2: wife}, [(1, 2, (1990, 1))])
    found = through(book, Later(book, {1: 1_500, 2: 900}), (2031, 11))
    assert dollars(found.here, 1) == {
        **{2027: 16_500, 2028: 18_000, 2029: 18_000, 2030: 9 * 1_500}
    }
    lost = found.here[found.here["reason"].notna()]
    assert set(lost["person_id"]) == {1}
    assert set(lost["reason"]) == {CLAIM_AFTER_LEAVING}
    # Each month his own benefit, and what he'd have on her record.
    months = lost.groupby("worker_id")["benefit_month"].agg(list).to_dict()
    assert months == dict.fromkeys((1, 2), [*span((2030, 9), (2031, 11))])
    # Neither the rule's count nor the years abroad have him.
    assert found.touched.values.tolist() == [[CLAIM_AFTER_LEAVING, 2]]
    years = abroad_years(found.abroad, **RETIRED)
    assert years["people"].tolist() == [1, 1]
    assert years["weight"].tolist() == [500, 500]
    assert years["cents"].tolist() == [None, None]


def test_nobody_asks_about_the_pay_from_the_year_of_leaving_on(run):
    for person in (UWE, VERA, WILL):
        assert run.ask.years_asked(person) == [2027, 2028, 2029]
    assert run.ask.years_asked(ZOE) == run.ask.years_asked(WIFE) == []


def test_whoever_leaves_in_january_is_asked_about_the_year_before():
    """The answer about 2029 holds from January 2030, the month of leaving."""
    book = book_of({1: who(leaves=(2030, 1))})
    found = through(book, Later(book, {1: 1_000}), (2033, 1))
    assert found.ask.years_asked(1) == [2027, 2028, 2029]


def test_a_leavers_earlier_januaries_are_not_counted():
    """Uwe leaves in June 2030, and the pay of 2029 is still asked about."""
    book = the_five()
    ask = Later(book, {UWE: 1_500})
    abroad, row = RecordsAbroad(ask, book), {"worker_id": UWE}
    assert abroad.january(row, 2029) == row
    assert abroad.touched().empty and ask.years_asked(UWE) == [2029]
    assert abroad.january(row, 2030) == row
    rule = NO_NEW_PAY_FROM_THE_YEAR_OF_LEAVING
    assert abroad.touched().values.tolist() == [[rule, UWE]]
    assert ask.years_asked(UWE) == [2029]


def test_counts_of_the_two_rules(run):
    right = pd.DataFrame(
        {
            "rule": [CLAIM_AFTER_LEAVING, NO_NEW_PAY_FROM_THE_YEAR_OF_LEAVING],
            "people": [1, 3],
            "weight": [F(500), F(3_100)],
        }
    ).astype({"rule": "object"})
    found = counts(run.touched, run.book)
    same(found, right)
    assert all(type(weight) is F for weight in found["weight"])
    assert [str(kind) for kind in run.touched.dtypes] == ["object", "int64"]
    # Two parts of a run can name the same person.
    same(counts(pd.concat([run.touched, run.touched]), run.book), right)
    none = counts(run.touched[:0], run.book)
    same(none, right[:0].reset_index(drop=True))


def test_the_weights_are_exact():
    """0.1 and 0.2 make three tenths, which no float is."""
    leaves = {"leaves": (2030, 6)}
    book = book_of({1: who(0.1, **leaves), 2: who(0.2, **leaves)})
    touched = pd.DataFrame({"rule": ["one", "one"], "person_id": [1, 2]})
    touched = touched.astype({"rule": "object"})
    assert counts(touched, book)["weight"].tolist() == [F(3, 10)]
    now = span((2030, 9), (2030, 11))
    rows = [
        *paid_rows(now, 1, 1, 10, 0.1),
        *paid_rows(now, 2, 2, None, 0.2),
    ]
    months = on_record(now, 1, 1) + on_record(now, 2, 1, "late")
    split = split_abroad(
        table("payments", rows), table("record_months", months), book
    )
    [year] = abroad_years(split.abroad, **RETIRED).itertuples(index=False)
    assert (year.people, year.weight) == (2, F(3, 10))
    assert (year.cents, year.refused_weight) == (F(300), F(6, 10))


def test_a_records_people_fall_by_those_abroad(run):
    def people(months, worker, when):
        found = months[
            (months["worker_id"] == worker)
            & (months["benefit_month"] == month(when))
        ]
        return found[["people", "reason"]].fillna("").values.tolist()

    before, after = run.record_months, run.split.record_months
    assert people(before, UWE, (2030, 7)) == [[2, ""]]
    assert people(after, UWE, (2030, 7)) == [[1, ""]]
    # The benefit for the month before the departure is still paid here.
    assert people(after, UWE, (2030, 5)) == [[2, ""]]
    assert people(after, UWE, (2030, 6)) == [[1, ""]]
    # Months with nobody left stay, with their reason.
    assert people(after, VERA, (2030, 7)) == [[0, ""]]
    assert people(after, ZOE, (2030, 9)) == [[0, CLAIM_AFTER_LEAVING]]
    assert len(after) == len(before)

    families = family_months(run.here, after, **RETIRED)
    held = sum(p.weight * p.cents for m in families for p in m.payments)
    assert held == 100 * sum(weighted(run.here).values())
    refuses("PEOPLE_DISAGREE", family_months, run.here, before, **RETIRED)


LIST = {
    "person_id": "int64",
    "departure_month": "int64",
    "months_abroad": "int64",
    "weight": "float64",
    "age": "int64",
    "state": "object",
    "dollars": "Int64",
    "new_rights": "int64",
    "claim_plan": "object",
}


def listed(book, year, split):
    """The list by person, after a look at its form."""
    found = abroad_list(book, year, split.abroad, here=split.here)
    assert {n: str(k) for n, k in found.dtypes.items()} == LIST
    assert found["person_id"].is_monotonic_increasing
    out = {}
    for row in found.itertuples(index=False):
        assert row.departure_month + row.months_abroad == month((year, 12))
        paid = None if row.dollars is pd.NA else row.dollars
        out[row.person_id] = (row.state, paid, row.months_abroad)
    return out


def test_the_list_holds_everybody_who_left(run):
    assert listed(run.book, 2028, run.split) == {}
    assert listed(run.book, 2029, run.split) == {ZOE: ("nothing", 0, 9)}
    assert listed(run.book, 2030, run.split) == {
        UWE: ("paid", 9_000, 6),
        VERA: ("paid", 7_200, 6),
        ZOE: ("refused", None, 21),
        WILL: ("nothing", 0, 0),
    }
    assert listed(run.book, 2031, run.split)[WILL] == ("paid", 12_000, 12)
    # The amounts end in 2032, and the list can't know that.
    later = listed(run.book, 2035, run.split)
    assert {state for state, *_ in later.values()} == {"nothing"}
    found = abroad_list(run.book, 2030, run.abroad, here=run.here)
    assert found["weight"].tolist() == [2_000, 1_000, 500, 100]
    assert found["age"].tolist() == [70, 70, 62, 70]
    assert found["claim_plan"].tolist() == ["drawn"] * 4
    # Zoe's claim comes abroad, and the three others had theirs before.
    assert found["new_rights"].tolist() == [0, 0, 1, 0]


def test_the_list_goes_by_the_id_in_any_order_of_the_book(run):
    mixed = replace(run.book, people=run.book.people[::-1])
    right = abroad_list(run.book, 2030, run.abroad, here=run.here)
    same(abroad_list(mixed, 2030, run.abroad, here=run.here), right)


def test_the_funds_are_too_low_by_the_years_abroad(run):
    found = abroad_years(run.abroad, **RETIRED)
    right = pd.DataFrame(
        {
            "law": ["today"] * 3,
            "paid_year": [2030, 2031, 2032],
            "fund": [found["fund"].iloc[0]] * 3,
            "people": [3, 4, 4],
            "weight": [F(3_500), F(3_600), F(3_600)],
            "cents": [F(25_200_000_00), F(51_600_000_00), F(51_600_000_00)],
            "refused_rows": [3, 12, 12],
            "refused_weight": [F(1_500), F(6_000), F(6_000)],
        }
    ).astype({"law": "object", "fund": found["fund"].dtype})
    same(found.astype({"law": "object"}), right)
    pays = add_up(run.payments, ["fund"], **RETIRED)["fund"].tolist()
    assert set(found["fund"]) == set(pays) and len(pays) == 1


def test_each_table_says_that_nothing_happens_abroad(run):
    tables = (
        run.abroad,
        abroad_years(run.abroad, **RETIRED),
        abroad_list(run.book, 2031, run.abroad, here=run.here),
    )
    for found in tables:
        assert found.attrs["rules"] == [
            "here_until_the_month_of_leaving",
            "nothing_happens_abroad",
        ]


def test_only_the_people_here_are_listed_and_receive(run):
    for year, right in (
        (2030, {UWE: 9_000, WIFE: 9_000, VERA: 7_200, WILL: 12_000}),
        (2031, {WIFE: 9_000}),
    ):
        people = listed_people(run.book, year)
        assert set(people["person_id"]) == set(right)
        money = received(run.here, people, year, **RETIRED)
        parts = money[["retirement", "dependents"]].sum(axis=1)
        assert dict(zip(money["person_id"], parts, strict=True)) == right
        assert (money["refused_months"] == 0).all()
    refuses(
        *("PAID_AND_NOT_LISTED", received, run.payments),
        *(listed_people(run.book, 2031), 2031),
        **RETIRED,
    )


# Whether somebody is insured ------------------------------------------------


class Quarters(Later):
    """A claim looks for the 40th quarter up to the last month of the run.

    A year without an entry in ``quarters`` can have brought four.
    """

    def __init__(self, book, full, quarters, last):
        super().__init__(book, full)
        self.quarters, self.last = quarters, last

    def up_to(self, month):
        out = copy.copy(self)
        out.last = min(self.last, month)
        return out

    def new(self, person_id, event, month):
        mine = self.quarters.get(person_id)
        if mine is None or event != "claim":
            return super().new(person_id, event, month)
        most = sum(mine.get(y, 4) for y in range(2024, self.last // 12 + 1))
        return "not_insured" if most < 40 else "pay_unknown"


def a_man_who_came_at_58(last):
    """He has four quarters a year from 2027 to 2032, and leaves in 2033."""
    man = {"arrival_month": month((2026, 3)), "first_year": 2026}
    people = {
        1: who(born=(1968, 1, 2), plan=744, leaves=(2033, 2), **man),
        2: who(),
    }
    book = book_of(people, [(1, 2, (2026, 4))], last=last)
    quarters = {1: dict.fromkeys((2024, 2025, 2026), 0)}
    quarters[1] |= dict.fromkeys(range(2027, 2033), 4)
    ask = Quarters(book, {2: 1_500}, quarters, month((last, 12)))
    return book, ask


def test_somebody_is_insured_or_not_as_of_the_month_of_leaving():
    found = {}
    for last in (2035, 2036):
        book, ask = a_man_who_came_at_58(last)
        found[last] = through(book, ask, (last, 11))
        rows = found[last].payments
        his = rows[rows["person_id"] == 1]
        # He's on his wife's record alone, 65% of half of 1,500.
        assert set(his["worker_id"]) == {2}
        assert set(his["due_dimes"]) == {4_875}
        assert his["benefit_month"].min() == month((2030, 1))
        assert rows["reason"].isna().all()
        assert found[last].touched.empty
    shorter = found[2036].payments
    shorter = shorter[shorter["benefit_month"] <= month((2035, 11))]
    same(
        shorter.reset_index(drop=True),
        found[2035].payments.reset_index(drop=True),
    )

    # Without that the longer run refuses him, also on his wife's record.
    for last, refused in ((2035, False), (2036, True)):
        book, ask = a_man_who_came_at_58(last)
        rows, _ = priced(as_if_here(book), ask, (last, 11))
        lost = rows[rows["reason"].notna()]
        assert len(lost) > 0 if refused else lost.empty
        if refused:
            his = lost[lost["person_id"] == 1]
            assert set(his["worker_id"]) == {1, 2}
            assert his["benefit_month"].min() == month((2030, 1))

    # An object without ``up_to`` can't leave out the years abroad.
    book, ask = a_man_who_came_at_58(2036)
    ask.up_to = None
    rows = through(book, ask, (2036, 11)).payments
    own = rows[(rows["person_id"] == 1) & (rows["worker_id"] == 1)]
    assert set(own["reason"]) == {"pay_unknown"}


def test_a_claim_after_the_departure_asks_for_the_quarters_at_the_departure():
    """32 quarters at most when he leaves in 2031, and 40 or more by 2035."""
    book = book_of({1: who(born=(1968, 1, 2), leaves=(2031, 6))})
    quarters = {1: dict.fromkeys(range(2024, 2031), 4)}
    ask = Quarters(book, {}, quarters, month((2036, 12)))
    claim = month((2035, 1))
    assert ask.up_to(claim).new(1, "claim", claim) == "pay_unknown"
    abroad = RecordsAbroad(ask, book)
    assert abroad.new(1, "claim", claim) == "not_insured"
    assert abroad.touched().empty


# The object between price_group and the later records -----------------------


class IfClaimed(Later):
    def if_claimed(self, person_id, month):
        return Later.new(self, person_id, "claim", month)

    def at_death(self, *asked, **more):
        return asked, more


def zoe_asks(kind=IfClaimed, full=900, **ways):
    book = the_five()
    ask = kind(book, {ZOE: full, UWE: 1_500}, **ways)
    return ask, RecordsAbroad(ask, book)


def test_a_question_after_the_departure_goes_by_the_month_of_leaving():
    ask, abroad = zoe_asks()
    march, claim = month((2029, 3)), month((2030, 9))
    assert abroad.new(ZOE, "claim", claim) == CLAIM_AFTER_LEAVING
    assert abroad.if_claimed(ZOE, claim) == CLAIM_AFTER_LEAVING
    assert ask.asked == [(ZOE, "claim", march)] * 2
    assert abroad.touched().values.tolist() == [[CLAIM_AFTER_LEAVING, ZOE]]
    # In the month of leaving, and for whoever stays, nothing changes.
    assert abroad.new(ZOE, "claim", march)["first_month"] == march
    assert abroad.if_claimed(ZOE, march - 1)["first_month"] == march - 1
    assert abroad.new(WIFE, "claim", claim) == "not_insured"
    assert ask.asked[-1] == (WIFE, "claim", claim)
    assert len(abroad.touched()) == 1


@pytest.mark.parametrize("text", ["pay_unknown", "never_claimed_by_70"])
def test_every_other_text_after_the_departure_is_a_refusal(text):
    _, abroad = zoe_asks(full=text)
    assert abroad.new(ZOE, "death", month((2030, 9))) == CLAIM_AFTER_LEAVING
    assert abroad.new(ZOE, "death", month((2029, 3))) == text


def test_not_insured_stays_not_insured():
    _, abroad = zoe_asks(full="not_insured")
    for when in ((2029, 3), (2029, 4), (2030, 9)):
        assert abroad.new(ZOE, "claim", month(when)) == "not_insured"
        assert abroad.if_claimed(ZOE, month(when)) == "not_insured"
    assert abroad.touched().empty


def test_the_other_methods_are_there_if_the_object_has_them():
    ask, abroad = zoe_asks()
    assert abroad.at_death(ZOE, month=7) == ((ZOE,), {"month": 7})
    _, plain = zoe_asks(Later)
    assert not hasattr(plain, "if_claimed")
    assert not hasattr(plain, "at_death")


class NoAnswer:
    """It gives one answer to everything, or a record that starts later."""

    def __init__(self, answer):
        self.answer = answer

    def new(self, person_id, event, month):
        return self.answer


def test_a_record_from_after_the_departure_is_none_at_the_departure():
    """The 40th quarter would come in 2031, and Uwe leaves in June 2030."""
    book, claim = the_five(), month((2027, 1))
    for first, there in (((2030, 6), True), ((2030, 7), False)):
        row = {"first_month": np.int64(month(first))}
        found = RecordsAbroad(NoAnswer(row), book).new(UWE, "claim", claim)
        assert found == (row if there else "not_insured")


def test_a_later_first_month_can_be_that_of_the_claim():
    """Asked early, an object can answer with the first month at 62."""
    row = {"first_month": month((2030, 9))}
    abroad = RecordsAbroad(NoAnswer(row), the_five())
    found = abroad.new(ZOE, "claim", month((2030, 9)))
    assert found == CLAIM_AFTER_LEAVING
    assert abroad.touched().values.tolist() == [[CLAIM_AFTER_LEAVING, ZOE]]


@pytest.mark.parametrize("answer", [None, "", {}, 5])
def test_what_is_no_answer_goes_on_and_is_refused(answer):
    """It must not become a claim after the departure."""
    book = the_five()
    abroad = RecordsAbroad(NoAnswer(answer), book)
    for when in ((2027, 1), (2031, 1)):
        assert abroad.new(UWE, "claim", month(when)) == answer
    assert abroad.touched().empty
    refuses(
        *("WRONG_RECORD", priced, as_if_here(book), abroad),
        NOVEMBER_2032,
    )


def test_the_stand_in_records_with_a_departure():
    """Years abroad aren't years without pay for these stand-in records."""
    years = {1: range(1985, 2029), 2: range(2024, 2029)}
    leaves = {"born": (1968, 9, 2), "plan": 744, "leaves": (2029, 3)}
    pay = [
        (one, year, 50_000.0, "reported", None)
        for one, held in years.items()
        for year in held
    ]
    book = book_of({1: who(**leaves), 2: who(**leaves)}, pay=pay)
    ask = StandInRecords(Lives.of(book), LAW)
    found = through(book, ask, (2031, 1))
    assert set(found.payments["person_id"]) == {1}
    assert set(found.payments["reason"]) == {CLAIM_AFTER_LEAVING}


def test_somebody_who_is_not_in_the_book():
    _, abroad = zoe_asks()
    detail = refuses("UNKNOWN_PERSON", abroad.new, 1_234_567, "claim", 24_400)
    assert "1234567" not in detail
    refuses("UNKNOWN_PERSON", abroad.january, {"worker_id": 9}, 2030)
    refuses("NOT_A_WHOLE_NUMBER", abroad.new, True, "claim", 24_400)
    refuses("NOT_A_WHOLE_NUMBER", abroad.new, UWE, "claim", 24_400.0)


# The book as if everybody had stayed ----------------------------------------


def test_only_the_departures_are_missing():
    book = the_five()
    before = book.digest()
    stayed = as_if_here(book)
    assert stayed.people["departure_month"].isna().all()
    assert str(stayed.people["departure_month"].dtype) == "Int64"
    names = [n for n in book.people if n != "departure_month"]
    same(stayed.people[names], book.people[names])
    for name in ("disability_periods", "homes", "marriages", "events", "pay"):
        same(getattr(stayed, name), getattr(book, name))
    assert stayed.known_through == book.known_through
    assert book.digest() == before != stayed.digest()


def test_a_death_abroad_is_refused():
    """The marriage has ended, but the husband would live on and be paid."""
    ends = {"leaves": (2030, 6)}
    husband, wife = who(**ends), who()
    dies = [(1, 2, (1990, 1), (2032, 3), "death")]
    detail = refuses(
        *("DEATH_ABROAD_NOT_BUILT", as_if_here),
        book_of({1: husband, 2: wife}, dies),
    )
    assert "1 people" in detail
    refuses(
        *("DEATH_ABROAD_NOT_BUILT", as_if_here),
        book_of({1: who(dies=(2032, 3), **ends)}),
    )
    # He can die in the month in which he leaves.
    soon = [(1, 2, (1990, 1), (2030, 6), "death")]
    refuses(
        *("DEATH_ABROAD_NOT_BUILT", as_if_here),
        book_of({1: husband, 2: wife}, soon),
    )
    # The wife at home can die, and a divorce is known.
    as_if_here(book_of({1: husband, 2: who(dies=(2032, 3))}, dies))
    apart = [(1, 2, (1990, 1), (2032, 3), "divorce")]
    as_if_here(book_of({1: husband, 2: wife}, apart))
    # So can an earlier husband, before she leaves herself.
    as_if_here(
        book_of({1: who(leaves=(2032, 4)), 2: who(dies=(2032, 3))}, dies)
    )


def test_a_death_abroad_in_the_book_of_the_yearly_loop():
    """Number 1's husband leaves in 2025 and dies abroad in 2026."""
    town, book = Town(village()), begun()
    town.happen("departure", 2, month=month((2025, 4)))
    town.close(book)
    town.happen("partner_death", 1, month=month((2026, 5)))
    town.close(book)
    refuses("DEATH_ABROAD_NOT_BUILT", as_if_here, book.book())
    stayed = as_if_here(book.book(2025))
    assert stayed.people["departure_month"].isna().all()
    # Whoever dies here, with or without somebody abroad, stops nothing.
    town, book = Town(village()), begun()
    town.happen("departure", 2, month=month((2025, 4)))
    town.close(book)
    town.happen("death", 1)
    town.close(book)
    as_if_here(book.book())


# Rows handed in -------------------------------------------------------------


def paid_rows(months, worker, person, dollars, weight=1.0, **more):
    """A row of ``payments`` for each month; no dollars are a refusal."""
    refused = dollars is None
    cells = {
        "law": "today",
        "kind": "retirement",
        "role": "retired_worker" if worker == person else "spouse",
        "source": "rules",
    } | more
    dimes = None if refused else int(10 * F(str(dollars)))
    return [
        (
            *(cells["law"], now, worker, person, cells["kind"]),
            *(cells["role"], dimes, cells["source"]),
            *("late" if refused else None, paid_year(now), None, "not_built"),
            *(None if refused else dimes // 10 * 100, weight, True),
        )
        for now in months
    ]


def on_record(months, worker, people, reason=None, law="today", kind=None):
    return [
        (law, worker, now, kind or "retirement", people, reason)
        for now in months
    ]


def span(first, last):
    return range(month(first), month(last) + 1)


THREE_YEARS = span((2028, 12), (2031, 11))
YAN = 6


def three_who_leave():
    june = {"leaves": (2030, 6)}
    book = book_of({UWE: who(**june), VERA: who(**june), YAN: who(**june)})
    rows = paid_rows(THREE_YEARS, UWE, UWE, 1_500)
    rows += paid_rows(THREE_YEARS, VERA, VERA, 1_200)
    rows += paid_rows(THREE_YEARS, UWE, YAN, 750)
    months = on_record(THREE_YEARS, UWE, 2) + on_record(THREE_YEARS, VERA, 1)
    return table("payments", rows), table("record_months", months), book


def test_three_who_leave_together():
    split = split_abroad(*three_who_leave())
    assert weighted(split.here) == {2029: 41_400, 2030: 20_700}
    assert weighted(split.abroad) == {2030: 20_700, 2031: 41_400}
    people = split.record_months.groupby("benefit_month")["people"].sum()
    assert people[month((2030, 5))] == 3 and people[month((2030, 6))] == 0
    assert len(split.record_months) == 2 * len(THREE_YEARS)


def test_two_on_a_record_who_leave_in_the_same_year():
    """He leaves in April 2030 and she in September, each with own rows."""
    book = book_of({1: who(leaves=(2030, 4)), 2: who(leaves=(2030, 9))})
    rows = paid_rows(THREE_YEARS, 1, 1, 1_500)
    rows += paid_rows(THREE_YEARS, 1, 2, 750)
    payments = table("payments", rows)[::-1]
    months = table("record_months", on_record(THREE_YEARS, 1, 2))
    split = split_abroad(payments, months, book)
    assert dollars(split.here, 1)[2030] == 4 * 1_500
    assert dollars(split.abroad, 1)[2030] == 8 * 1_500
    assert dollars(split.here, 2)[2030] == 9 * 750
    assert dollars(split.abroad, 2)[2030] == 3 * 750
    people = split.record_months.set_index("benefit_month")["people"]
    around = [(2030, 3), (2030, 4), (2030, 8), (2030, 9)]
    assert [people[month(when)] for when in around] == [2, 1, 1, 0]
    # The rows keep the order in which they came.
    for part in (split.here, split.abroad):
        assert part["person_id"].is_monotonic_decreasing
        months_of = part.groupby("person_id")["benefit_month"]
        assert months_of.is_monotonic_decreasing.all()


def test_a_year_abroad_in_which_everything_is_refused():
    book = book_of({1: who(500.0, leaves=(2030, 6))})
    now = span((2030, 9), (2030, 11))
    split = split_abroad(
        table("payments", paid_rows(now, 1, 1, None, 500.0)),
        table("record_months", on_record(now, 1, 1, "late")),
        book,
    )
    years = abroad_years(split.abroad, **RETIRED)
    names = ["people", "weight", "cents", "refused_rows", "refused_weight"]
    assert years[names].values.tolist() == [[1, 500, None, 3, 1_500]]


def test_the_months_around_a_departure(run):
    """November's benefit is paid in December, the month in which he left."""
    both = {"here": run.here, "abroad": run.abroad}
    for when, where in (((2030, 11), "here"), ((2030, 12), "abroad")):
        for name, rows in both.items():
            his = rows[
                (rows["person_id"] == WILL)
                & (rows["benefit_month"] == month(when))
            ]
            assert len(his) == (name == where)
    january = run.abroad[run.abroad["person_id"] == WILL].iloc[0]
    assert january["paid_year"] == 2031
    assert run.here["lives_here"].all()
    assert not run.abroad["lives_here"].any()


def test_whoever_is_not_insured_has_no_row_but_is_on_the_list():
    book = the_five()
    ask = their_records(book, p4="not_insured")
    found = through(book, ask, NOVEMBER_2032)
    assert ZOE not in set(found.payments["person_id"])
    for year in (2029, 2030, 2031, 2032, 2040):
        assert listed(book, year, found.split)[ZOE][:2] == ("nothing", 0)


def new_rights(book, year, split):
    found = abroad_list(book, year, split.abroad, here=split.here)
    return dict(zip(found["person_id"], found["new_rights"], strict=True))


def test_a_wife_who_reaches_62_abroad():
    """Half of 1,500 at 62 is 487.50, paid from February 2032 on."""
    wife = who(born=(1970, 1, 2), plan=744, leaves=(2030, 3))
    book = book_of({1: who(), 2: wife}, [(1, 2, (1995, 1))])
    found = through(book, Later(book, {1: 1_500}), (2033, 11))
    hers = found.abroad
    assert set(hers["person_id"]) == {2}
    assert hers["benefit_month"].tolist() == [*span((2032, 1), (2033, 11))]
    assert dollars(hers, 2) == {2032: 11 * 487, 2033: 12 * 487}
    assert listed(book, 2031, found.split) == {2: ("nothing", 0, 21)}
    assert listed(book, 2032, found.split) == {2: ("paid", 5_357, 33)}
    assert new_rights(book, 2031, found.split) == {2: 0}
    assert new_rights(book, 2032, found.split) == {2: 1}
    assert dollars(found.here, 1)[2033] == 18_000


@pytest.mark.parametrize(("starts", "new"), [((2030, 5), 0), ((2030, 6), 1)])
def test_a_right_that_starts_in_the_month_of_leaving_is_new(starts, new):
    """Only the rows here tell it from a right of the month before."""
    book = book_of({1: who(), 2: who(leaves=(2030, 6))})
    rows = paid_rows(span(starts, (2031, 11)), 1, 2, 300)
    months = on_record(span(starts, (2031, 11)), 1, 1)
    split = split_abroad(
        table("payments", rows), table("record_months", months), book
    )
    assert split.abroad["benefit_month"].min() == month((2030, 6))
    for year in (2030, 2031):
        assert new_rights(book, year, split) == {2: new}


def test_a_right_that_ended_before_the_departure_is_new_abroad():
    """Paid up to March and again from August; he leaves in June."""
    book = book_of({1: who(), 2: who(leaves=(2030, 6))})
    old, new = span((2030, 1), (2030, 3)), span((2030, 8), (2030, 11))
    rows = paid_rows([*old, *new], 1, 2, 300)
    months = on_record(old, 1, 1) + on_record(span((2030, 4), (2030, 7)), 1, 0)
    split = split_abroad(
        table("payments", rows),
        table("record_months", months + on_record(new, 1, 1)),
        book,
    )
    assert len(split.here) == 3
    assert new_rights(book, 2030, split) == {2: 1}


def test_a_right_of_another_kind_is_new():
    """A second worker, another kind, and one that nobody knows."""
    book = book_of({1: who(), 2: who(leaves=(2030, 6)), 3: who()})
    before, after = span((2030, 1), (2030, 5)), span((2030, 6), (2031, 11))
    file = {"source": "file", "role": "child", "kind": "unknown"}
    rows = [
        *paid_rows([*before, *after], 1, 2, 300),
        *paid_rows(after, 1, 2, None, kind="disability"),
        *paid_rows(after[:2], 3, 2, 10),
        *paid_rows([*before, *after], None, 2, 100, **file),
        *paid_rows(after, None, 2, 0, **file | {"kind": "survivor"}),
    ]
    months = on_record([*before, *after], 1, 2) + on_record(after, 3, 1)
    split = split_abroad(
        table("payments", rows), table("record_months", months), book
    )
    assert new_rights(book, 2030, split) == {2: 3}
    # The third one ended in July 2030.
    assert new_rights(book, 2031, split) == {2: 2}
    # A paid amount wins over the refused months, whose dollars are missing.
    paid = 6 * 300 + 2 * 10 + 6 * 100
    assert listed(book, 2030, split) == {2: ("paid", paid, 6)}


@pytest.mark.parametrize(
    ("amounts", "right"),
    [
        ((0, None), ("refused", None, 6)),
        ((0, 0), ("nothing", 0, 6)),
        # Under a dollar nothing is paid.
        ((0.9, 0), ("nothing", 0, 6)),
        ((1, None), ("paid", 6, 6)),
    ],
)
def test_the_three_states(amounts, right):
    """Two amounts a month, each on the record of somebody at home."""
    book = book_of({1: who(), 2: who(leaves=(2030, 6)), 3: who()})
    months = span((2030, 6), (2030, 11))
    rows, records = [], []
    for worker, due in zip((1, 3), amounts, strict=True):
        rows += paid_rows(months, worker, 2, due)
        records += on_record(months, worker, 1)
    split = split_abroad(
        table("payments", rows), table("record_months", records), book
    )
    assert listed(book, 2030, split) == {2: right}


def test_a_file_amount_of_a_known_worker_is_on_no_record_either():
    book = book_of({1: who(), 2: who(leaves=(2030, 6))})
    file = {"source": "file", "role": "adult"}
    rows = paid_rows(THREE_YEARS, 1, 1, 900)
    rows += paid_rows(THREE_YEARS, 1, 2, 400, **file)
    months = table("record_months", on_record(THREE_YEARS, 1, 1))
    split = split_abroad(table("payments", rows), months, book)
    assert dollars(split.abroad, 2) == {2030: 2_400, 2031: 4_800}
    same(split.record_months, months)
    family_months(split.here, split.record_months, **RETIRED)


def test_a_claim_in_the_month_of_leaving_is_none_from_abroad():
    """It's a new right, and all of it is paid abroad. A month later it's
    refused."""
    for leaves, right in (((2027, 1), "paid"), ((2026, 12), "refused")):
        book = book_of({1: who(leaves=leaves)})
        found = through(book, Later(book, {1: 1_000}), (2027, 11))
        paid = 11_000 if right == "paid" else None
        months = 12 * (2027 - leaves[0]) + 12 - leaves[1]
        assert listed(book, 2027, found.split) == {1: (right, paid, months)}
        assert new_rights(book, 2027, found.split) == {1: 1}
        assert found.here.empty


def test_a_child_abroad_until_18():
    birth = {"born": (2020, 5, 2), "plan": None, "parent_person_id": 1}
    book = book_of({1: who(), 2: who(leaves=(2030, 6), **birth)})
    found = through(book, Later(book, {1: 800}), (2039, 11))
    kids = found.abroad
    assert set(kids["person_id"]) == {2} and set(kids["worker_id"]) == {1}
    assert kids["benefit_month"].tolist() == [*span((2030, 6), (2038, 4))]
    assert set(kids["paid_cents"]) == {400_00}
    assert listed(book, 2039, found.split) == {2: ("nothing", 0, 114)}


def test_a_file_amount_without_a_known_worker():
    """It's on no record, so no record loses a person."""
    book = book_of({1: who(born=(1950, 1, 2), plan="file", leaves=(2030, 6))})
    amount = (1, "survivors", "adult", 700.0, None, None, None, "no_worker")
    found = through(book, Later(book, {}), (2031, 11), amounts=[amount])
    assert dollars(found.here, 1)[2030] == 6 * 700
    assert dollars(found.abroad, 1) == {2030: 6 * 700, 2031: 12 * 700}
    same(
        found.split.record_months,
        found.record_months.reset_index(drop=True),
    )
    assert listed(book, 2031, found.split) == {1: ("paid", 8_400, 18)}


def test_somebody_who_arrives_and_leaves_again():
    came = {"arrival_month": month((2028, 2)), "first_year": 2028}
    book = book_of({1: who(), 2: who(leaves=(2031, 4), **came)})
    found = through(book, Later(book, {1: 1_000}), (2032, 11))
    assert listed(book, 2030, found.split) == {}
    assert listed(book, 2031, found.split) == {2: ("nothing", 0, 8)}
    assert listed(book, 2032, found.split) == {2: ("nothing", 0, 20)}


def test_nobody_leaves():
    payments, months, _ = three_who_leave()
    stayed = book_of({UWE: who(), VERA: who(), YAN: who()})
    split = split_abroad(payments, months, stayed)
    same(split.here, payments)
    same(split.record_months, months)
    assert split.abroad.empty
    assert split.abroad.dtypes.equals(payments.dtypes)
    check_rows("payments", split.abroad)
    years = abroad_years(split.abroad, **RETIRED)
    full = abroad_years(split_abroad(*three_who_leave()).abroad, **RETIRED)
    assert years.empty and years.dtypes.equals(full.dtypes)
    assert listed(stayed, 2030, split) == {}


def under_two_laws():
    payments, months, book = three_who_leave()
    other = payments.assign(
        **{"law": "other"},
        **{name: payments[name] * 2 for name in ("due_dimes", "paid_cents")},
    )
    return (
        pd.concat([payments, other]),
        pd.concat([months, months.assign(law="other")]),
        book,
    )


def test_two_laws_have_a_row_each_and_no_list():
    payments, months, book = under_two_laws()
    split = split_abroad(payments, months, book)
    years = abroad_years(split.abroad, **RETIRED)
    assert years["law"].tolist() == ["other"] * 2 + ["today"] * 2
    assert years["paid_year"].tolist() == [2030, 2031] * 2
    assert [cents / 100 for cents in years["cents"]] == [
        *(41_400, 82_800, 20_700, 41_400)
    ]
    assert years["people"].tolist() == [3] * 4
    detail = refuses(
        *("TWO_LAWS", abroad_list, book, 2030, split.abroad),
        here=split.here,
    )
    assert detail == "216 row(s) of 3 people are under 2 laws"


# What is refused ------------------------------------------------------------


def changed(name, rows, **cells):
    """The three tables with other cells in some rows of one of them."""
    payments, months, book = three_who_leave()
    held = {"payments": payments, "months": months}
    for column, value in cells.items():
        held[name].loc[held[name].index[rows], column] = value
    return held["payments"], held["months"], book


@pytest.mark.parametrize(
    ("code", "inputs", "said"),
    [
        (
            *("UNKNOWN_PERSON", changed("payments", slice(2), person_id=77)),
            "2 row(s) of 1 people",
        ),
        (
            "UNKNOWN_PERSON",
            changed("payments", slice(36, 72), worker_id=78, role="spouse"),
            "36 row(s) of 1 people",
        ),
        (
            "ABROAD_ALREADY",
            changed("payments", [0, 40], lives_here=False),
            "2 row(s) of 2 people",
        ),
        (
            *("PEOPLE_DISAGREE", changed("months", slice(20, 24), people=1)),
            "4 row(s) of 1 people",
        ),
        (
            "TWO_WEIGHTS",
            changed("payments", slice(36), weight=2.0),
            "36 row(s)",
        ),
    ],
)
def test_what_split_abroad_refuses(code, inputs, said):
    assert said in refuses(code, split_abroad, *inputs)


def test_a_record_month_that_is_missing():
    payments, months, book = three_who_leave()
    detail = refuses(
        "PEOPLE_DISAGREE", split_abroad, payments, months[:-1], book
    )
    assert detail == "1 row(s) of 1 people"
    stranger = pd.concat([months, months[:1].assign(worker_id=77)])
    refuses("UNKNOWN_PERSON", split_abroad, payments, stranger, book)


def test_a_lost_row_or_a_lost_cent_stops_the_run():
    payments, months, book = three_who_leave()
    split = split_abroad(payments, months, book)
    lost = SimpleNamespace(here=split.here[1:], abroad=split.abroad)
    detail = refuses(
        "ROWS_LOST", abroad_paid._check_nothing_lost, payments, lost
    )
    assert "108 row(s) of 3 people became 107 of 3" in detail
    less = split.abroad.copy()
    less.loc[0, ["due_dimes", "paid_cents"]] = (14_990, 1_499_00)
    lost = SimpleNamespace(here=split.here, abroad=less)
    refuses("ROWS_LOST", abroad_paid._check_nothing_lost, payments, lost)


def test_each_split_goes_through_the_last_check(monkeypatch):
    seen = []
    monkeypatch.setattr(
        abroad_paid, "_check_nothing_lost", lambda *both: seen.append(both)
    )
    payments, months, book = three_who_leave()
    split = split_abroad(payments, months, book)
    ((before, after),) = seen
    same(before, payments)
    assert after is split


def test_what_the_tables_of_those_abroad_refuse():
    split = split_abroad(*three_who_leave())
    book = three_who_leave()[2]
    here, abroad = split.here, split.abroad
    for wrong in (
        here,
        pd.concat([abroad, here[-1:]]),
        abroad.assign(lives_here=True),
    ):
        refuses("NOT_ABROAD", abroad_years, wrong, **RETIRED)
        refuses("NOT_ABROAD", abroad_list, book, 2030, wrong, here=here)
    # The list looks into the book, too.
    early = here[-1:].assign(lives_here=False)
    detail = refuses("NOT_ABROAD", abroad_list, book, 2030, early, here=here)
    assert detail == "1 row(s) of 1 people"
    stayed = book_of({UWE: who(), VERA: who(), YAN: who()})
    refuses("NOT_ABROAD", abroad_list, stayed, 2030, abroad, here=here)
    for wrong in (abroad, pd.concat([here, abroad.assign(lives_here=True)])):
        refuses("ABROAD_ALREADY", abroad_list, book, 2030, abroad, here=wrong)
    stranger = abroad.assign(person_id=abroad["person_id"].replace(YAN, 77))
    refuses("UNKNOWN_PERSON", abroad_list, book, 2030, stranger, here=here)
    for year in (2024, 2041):
        refuses("YEAR_NOT_COVERED", abroad_list, book, year, abroad, here=here)
    refuses("NOT_A_WHOLE_NUMBER", abroad_list, book, 2030.0, abroad, here=here)
    refuses("UNKNOWN_KIND_MISSING", abroad_years, abroad, unknown_kind=None)


def test_what_counts_refuses(run):
    touched = run.touched
    detail = refuses(
        *("UNKNOWN_PERSON", counts),
        *(touched.assign(person_id=1_234_567), run.book),
    )
    assert detail == "4 row(s) of 1 people"
    for word in (" ", None):
        refuses("BAD_WORD", counts, touched.assign(rule=word), run.book)
    refuses("WRONG_COLUMNS", counts, touched.assign(person_id=1.0), run.book)


def test_the_callers_tables_stay_as_they_are():
    payments, months, book = three_who_leave()
    # Tables put together repeat the numbers of their rows.
    payments.index = np.arange(len(payments)) // 2
    held = payments.copy(), months.copy(), book.digest()
    split = split_abroad(payments, months, book)
    abroad_years(split.abroad, **RETIRED)
    abroad_list(book, 2030, split.abroad, here=split.here)
    same(payments, held[0])
    same(months, held[1])
    assert book.digest() == held[2] and payments.attrs == {}
    # Nor do the tables of a split follow the caller's.
    payments["paid_cents"] = 0
    months["people"] = 0
    assert weighted(split.here) == {2029: 41_400, 2030: 20_700}
    assert split.record_months["people"].max() == 2


# Drawn sets -----------------------------------------------------------------

TWO_LAWS = ("today", "other")
REASON = "savings_clause_403a5"


def drawn(rng):
    """Up to 20 people and three years under two laws."""
    ids = [int(p) for p in rng.choice(900, rng.integers(2, 21), False)]
    people = {}
    for person in ids:
        left = 24_336 + int(rng.integers(40))  # From January 2028 on.
        people[person] = who(
            round(float(rng.uniform(0.5, 3_000)), 2),
            departure_month=left if rng.random() < 0.5 else None,
        )
    rows, months = [], []

    def dollars(refused=False):
        return None if refused else float(rng.integers(30_000)) / 10

    def weight(person):
        return people[person]["weight"]

    for worker in ids[: len(ids) // 2 + 1]:
        kind = str(rng.choice(["retirement", "disability", "survivor"]))
        role = "widow" if kind == "survivor" else "spouse"
        others = [p for p in ids if p != worker and rng.random() < 0.2]
        first = int(rng.integers(len(THREE_YEARS)))
        for law in TWO_LAWS:
            for now in THREE_YEARS[first:]:
                refused = rng.random() < 0.1
                found = [(p, role) for p in others if rng.random() < 0.9]
                if kind != "survivor":
                    found.append((worker, "retired_worker"))
                for person, name in found:
                    rows += paid_rows(
                        *([now], worker, person, dollars(refused)),
                        **{"weight": weight(person), "role": name},
                        **{"law": law, "kind": kind},
                    )
                reason = REASON if refused else None
                months += on_record(
                    *([now], worker, len(found), reason, law, kind)
                )
    for person in ids:
        if person == ids[0] or rng.random() < 0.2:
            file = {"kind": "unknown", "role": "child", "source": "file"}
            for law in TWO_LAWS:
                for now in THREE_YEARS:
                    rows += paid_rows(
                        *([now], None, person, dollars(rng.random() < 0.1)),
                        **{"weight": weight(person), "law": law},
                        **file,
                    )
    book = book_of(people, last=2032)
    return table("payments", rows), table("record_months", months), book


def by_hand(payments, book, abroad):
    """The rows, the refused ones and the cents of each law and paid year."""
    left = dict(
        zip(
            book.people["person_id"],
            book.people["departure_month"],
            strict=True,
        )
    )
    out = {}
    for row in payments.itertuples(index=False):
        month_paid, leaves = row.benefit_month + 1, left[row.person_id]
        away = leaves is not pd.NA and month_paid > leaves
        if away != abroad:
            continue
        cell = out.setdefault((row.law, month_paid // 12), [0, 0, F()])
        cell[0] += 1
        if pd.isna(row.reason):
            cell[2] += F(str(row.weight)) * int(row.paid_cents)
        else:
            cell[1] += 1
    return out


def by_law_and_year(rows):
    sums = add_up(rows, ["law", "paid_year"], **RETIRED)
    return {
        (r.law, r.paid_year): [r.rows, r.refused_rows, r.cents or F()]
        for r in sums.itertuples(index=False)
    }


def in_order(rows, key=KEY):
    return rows.sort_values(key, ignore_index=True)


@pytest.mark.parametrize("part", range(20))
def test_nothing_gets_lost(part):
    for seed in range(10 * part, 10 * part + 10):
        rng = np.random.default_rng([2030, seed])
        payments, months, book = drawn(rng)
        split = split_abroad(payments, months, book)
        here, abroad = split.here, split.abroad
        assert by_law_and_year(here) == by_hand(payments, book, False)
        assert by_law_and_year(abroad) == by_hand(payments, book, True)
        both = pd.concat([here, abroad.assign(lives_here=True)])
        same(in_order(both), in_order(payments))

        # The records have as many people as rows, and the people get theirs.
        for law in TWO_LAWS:
            mine = here[here["law"] == law]
            families = family_months(
                *(mine, split.record_months[months["law"] == law]),
                **RETIRED,
            )
            assert sum(len(m.payments) for m in families) == (
                mine["reason"].isna().sum()
            )
        years = abroad_years(abroad, **RETIRED)
        for year in (2029, 2030, 2031):
            if len(here):
                people = listed_people(book, year)
                money = received(here, people, year, **RETIRED)
                rows = here[here["paid_year"] == year]
                refused = rows[rows["reason"].notna()].groupby(
                    ["law", "person_id"]
                )["benefit_month"]
                assert money["refused_months"].sum() == (
                    refused.nunique().sum()
                )
            law = str(rng.choice(TWO_LAWS))
            one = split.abroad[split.abroad["law"] == law]
            found = abroad_list(
                *(book, year, one), here=here[here["law"] == law]
            )
            gone = book.people["departure_month"] < 12 * (year + 1)
            assert len(found) == gone.fillna(False).sum()
            cell = years[(years["law"] == law) & (years["paid_year"] == year)]
            assert sum(
                100 * F(str(w)) * int(d)
                for w, d in zip(found["weight"], found["dollars"], strict=True)
                if d is not pd.NA
            ) == sum(c for c in cell["cents"] if c is not None)

        # Shuffled rows give the same tables.
        mixed = split_abroad(
            payments.sample(frac=1, random_state=seed),
            months.sample(frac=1, random_state=seed),
            book,
        )
        same(in_order(mixed.here), in_order(here))
        same(in_order(mixed.abroad), in_order(abroad))
        key = list(KEYS["record_months"])
        same(
            in_order(mixed.record_months, key),
            in_order(split.record_months, key),
        )
        same(abroad_years(mixed.abroad, **RETIRED), years)
        one = mixed.abroad[mixed.abroad["law"] == law]
        same(
            abroad_list(
                *(book, 2031, one),
                here=mixed.here[mixed.here["law"] == law],
            ),
            found,
        )

        # If somebody else leaves, no month before that changes.
        stays = book.people["departure_month"].isna()
        if stays.any():
            other = int(book.people.loc[stays, "person_id"].iloc[0])
            left = int(rng.integers(24_336, 24_376))
            people = book.people.copy()
            people.loc[people["person_id"] == other, "departure_month"] = left
            more = split_abroad(payments, months, replace(book, people=people))
            theirs = here["person_id"] == other
            gone = theirs & (here["benefit_month"] >= left)
            same(more.here, here[~gone].reset_index(drop=True))
            early = months["benefit_month"] < left
            same(more.record_months[early], split.record_months[early])


def test_the_prices_of_the_others_do_not_change_if_somebody_leaves(run):
    """Vera stays, and every row of the others is the same."""
    book = the_five(p3={"departure_month": None})
    found = through(book, their_records(book), NOVEMBER_2032)
    for name in ("here", "abroad"):
        with_her, without = (getattr(r, name) for r in (run, found))
        same(
            *(
                rows[rows["person_id"] != VERA].reset_index(drop=True)
                for rows in (with_her, without)
            )
        )
    assert dollars(found.here, VERA)[2032] == 14_400
