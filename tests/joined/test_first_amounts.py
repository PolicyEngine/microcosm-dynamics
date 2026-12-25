"""First amounts from yearly pay, by hand and against the float formulas.

Everybody is made up, and so are both laws: one with wages that never change
after 1978 and one with wages that grow by 1,000 a year.
"""

from __future__ import annotations

import math
import random
from dataclasses import replace
from datetime import date
from fractions import Fraction
from types import MappingProxyType, SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.joined.first_amounts import CareerRecords
from populace_dynamics.joined.run_calendar import (
    JoinedRunError,
    as_date,
    cohort_year,
    year_month,
)
from populace_dynamics.joined.yearly_table import (
    TABLES,
    check_rows,
    empty_rows,
)
from populace_dynamics.ss import statutory_aime
from populace_dynamics.ss.benefits import pia
from populace_dynamics.ss.params import SSAParameters
from populace_dynamics.track_b.insured_career import (
    CareerYear,
    YearOrigin,
    career_insured_status,
)
from populace_dynamics.track_b.insured_status import (
    EarningsProvenance,
    InsuredTest,
    Person,
)
from populace_dynamics.track_b.recompute import (
    RecomputationBasis,
    recompute_sequence,
)

FULLY, CURRENTLY = InsuredTest.FULLY, InsuredTest.CURRENTLY
YEARS = range(1951, 2101)
MAXIMUM = 155_100
SSPA211 = "sspa211_applicability_unknown"


def law(wages, last_maximum=2100):
    return SSAParameters(
        nawi={year: float(wages(year)) for year in YEARS},
        wage_base={
            year: float(MAXIMUM) for year in YEARS if year <= last_maximum
        },
        pia_factors=(0.9, 0.32, 0.15),
        # 42 U.S.C. 416(l): 65, then two months a year to 66, and to 67.
        fra_months_by_birth_year=[
            (1900, 780),
            *((1938 + step, 782 + 2 * step) for step in range(6)),
            *((1955 + step, 794 + 2 * step) for step in range(6)),
        ],
        early_monthly_rates=(5 / 900, 5 / 1200),
        early_first_bracket_months=36,
        pe_us_revision="made up",
    )


FLAT = law(lambda year: 9_779.44 * (6 if year >= 1978 else 1))
GROWING = law(lambda year: 1_000 * (year - 1950))
INCREASES = dict.fromkeys(range(1983, 2101), Fraction(2))


def month(year, number):
    return 12 * year + number - 1


LAST_MONTH = month(2060, 12)


def the_index(first, last):
    """Pay equal to the growing wages."""
    return {year: 1_000 * (year - 1950) for year in range(first, last + 1)}


def steady(amount, first, last):
    return dict.fromkeys(range(first, last + 1), amount)


def book_of(*people, periods=(), known_through=LAST_MONTH):
    """``people`` are id, birth date, month of death, plan and weight."""
    rows = [
        (
            *(who, born.year, born.month, born.day),
            *(weight, death, plan),
        )
        for who, born, death, plan, weight in people
    ]
    names = ["person_id", "birth_year", "birth_month", "birth_day"]
    names += ["weight", "death_month", "claim_plan"]
    kinds = {name: TABLES["people"][name] for name in names[:-1]}
    spells = [
        (who, start, award, end, "" if end is None else "recovery", "given")
        for who, start, award, end in periods
    ]
    table = TABLES["disability_periods"]
    return SimpleNamespace(
        people=pd.DataFrame(rows, columns=names).astype(kinds),
        disability_periods=pd.DataFrame(spells, columns=list(table)).astype(
            {name: kind for name, kind in table.items() if kind != "text"}
        ),
        known_through=known_through,
    )


class Pay:
    """Careers with a known 0 in each year that isn't named."""

    def __init__(self, book, careers, change=None):
        self.births = dict(
            zip(
                book.people["person_id"],
                book.people["birth_year"],
                strict=True,
            )
        )
        self.careers, self.change = careers, change or {}
        self.asked = []

    def __call__(self, person_id, through, *, claim_year):
        self.asked.append((through, claim_year))
        pay = self.careers[person_id]
        if isinstance(pay, str):
            return pay
        rows = {
            year: CareerYear(year, YearOrigin.REPORTED, pay.get(year, 0), 0)
            for year in range(max(1937, self.births[person_id]), through + 1)
        }
        for year, row in self.change.items():
            rows[year] = row
        return tuple(row for row in rows.values() if row is not None)


class Rule:
    """The full insured-status rule, and what it was asked."""

    def __init__(self, book, pay, answers=None):
        self.births = {
            row.person_id: date(row.birth_year, row.birth_month, row.birth_day)
            for row in book.people.itertuples()
        }
        self.pay, self.answers = pay, answers or {}
        self.asked = []

    def __call__(self, person_id, test, index):
        self.asked.append((test, index))
        if test in self.answers:
            return self.answers[test]
        person = Person(
            self.births[person_id],
            prior_disability_periods_provenance=EarningsProvenance.OBSERVED,
            sspa211_applies=False,
            sspa211_provenance=EarningsProvenance.OBSERVED,
        )
        year = index // 12
        outcome = career_insured_status(
            "somebody",
            1,
            person,
            self.pay(person_id, year, claim_year=year),
            as_date(index),
            tests=(test,),
            quarter_amounts=dict.fromkeys(range(2028, 2101), 1_970),
        ).outcomes[test]
        if not outcome.supported:
            return outcome.unsupported.reason.value
        return getattr(outcome.result, test.value).insured


def one(
    born,
    pay,
    *,
    under=FLAT,
    death=None,
    plan="drawn",
    periods=(),
    change=None,
    answers=None,
    fitted=(),
    increases=INCREASES,
    known_through=LAST_MONTH,
):
    """The records of person 1 alone, with weight 1,000."""
    book = book_of(
        (1, born, death, plan, 1_000.0),
        periods=[(1, *period) for period in periods],
        known_through=known_through,
    )
    history = Pay(book, {1: pay}, change)
    insured = Rule(book, Pay(book, {1: pay}, change), answers)
    records = CareerRecords(
        book,
        history,
        insured,
        law=under,
        increases=increases,
        fitted=fitted,
    )
    return records, history, insured


def in_table(row):
    """The row as the table ``records`` takes it."""
    table = pd.DataFrame([row]).astype(
        {
            name: kind
            for name, kind in TABLES["records"].items()
            if kind != "text"
        }
    )
    check_rows("records", table)
    return table


def amount(row):
    assert isinstance(row, dict), row
    assert list(row) == list(TABLES["records"])
    assert all(
        value is None or type(value) in (int, str) for value in row.values()
    )
    in_table(row)
    return row["aime"], row["eligibility_dimes"]


def refused(code, function, *arguments, **named):
    with pytest.raises(JoinedRunError) as caught:
        function(*arguments, **named)
    assert caught.value.code == code, str(caught.value)


# --- Wages that never change ----------------------------------------------

AL = date(1965, 1, 2)
EVE = date(1960, 1, 2)
AL_PAY = steady(48_000, 1990, 2024)
EVE_PAY = steady(48_000, 1993, 2026) | {2027: 90_000}
WIM_PAY = steady(48_000, 2000, 2008) | {2009: 3_200, 2027: 8_000}
JANUARY_2027 = month(2027, 1)


def test_als_claim():
    records, history, insured = one(AL, AL_PAY)
    row = records.new(1, "claim", JANUARY_2027)
    assert row == {
        "worker_id": 1,
        "basis": "career",
        "kind": "retirement",
        "eligibility_year": 2027,
        "eligibility_dimes": 19_064,
        "aime": 4_000,
        "first_month": JANUARY_2027,
        "reduction_months": 60,
        "credit_months": 0,
        "first_disability_month": None,
        "insured": "fully",
    }
    assert amount(row) == (4_000, 19_064)
    # Pay up to the year before, and the year of the record's first month.
    assert history.asked == [(2026, 2027)]
    assert insured.asked == [(FULLY, JANUARY_2027)]
    assert records.refused().empty


def test_pay_above_the_maximum():
    records, _, _ = one(AL, steady(400_000, 1990, 2024))
    row = records.new(1, "claim", JANUARY_2027)
    assert amount(row) == (12_925, 36_718)


def test_eve_works_on():
    records, history, _ = one(EVE, EVE_PAY)
    row = records.new(1, "claim", JANUARY_2027)
    assert amount(row) == (3_885, 18_696)
    assert (row["reduction_months"], row["credit_months"]) == (0, 0)
    assert row["eligibility_year"] == 2022
    before = dict(row)
    later = records.january(row, 2027)
    assert row == before
    assert amount(later) == (4_100, 19_384)
    changed = {name for name in row if row[name] != later[name]}
    assert changed == {"eligibility_dimes", "aime"}
    assert history.asked == [(2026, 2027), (2027, 2027)]
    # The claim year stays that of the first month.
    records.january(later, 2028)
    assert history.asked[-1] == (2028, 2027)


def test_pay_of_a_poor_year_changes_nothing():
    pay = steady(48_000, 1992, 2026) | {2027: 30_000}
    records, _, _ = one(EVE, pay)
    row = records.new(1, "claim", JANUARY_2027)
    assert amount(row) == (4_000, 19_064)
    assert records.january(row, 2027) == row


def test_wim_waits_for_his_fortieth_quarter():
    records, _, insured = one(AL, WIM_PAY)
    row = records.new(1, "claim", JANUARY_2027)
    assert amount(row) == (1_036, 9_324)
    assert row["first_month"] == month(2027, 4)
    assert row["reduction_months"] == 57
    assert insured.asked == [(FULLY, JANUARY_2027), (FULLY, month(2027, 4))]
    assert amount(records.january(row, 2027)) == (1_055, 9_495)
    counts = records.counts().set_index("rule")
    waited = counts.loc["claim_waited_for_insured_status"]
    assert (waited["people"], waited["weight"]) == (1, 1_000.0)


def test_wim_without_the_pay_of_2027_is_never_insured():
    pay = {year: paid for year, paid in WIM_PAY.items() if year != 2027}
    last = month(2028, 12)
    records, history, insured = one(AL, pay, known_through=last)
    assert records.new(1, "claim", JANUARY_2027) == "not_insured"
    # Every quarter to the end of the book was asked, and no pay.
    assert [asked for _, asked in insured.asked] == list(
        range(JANUARY_2027, last + 1, 3)
    )
    assert history.asked == []
    assert records.counts()["people"].sum() == 0


def test_a_claim_that_waits_ends_before_the_death():
    pay = {year: paid for year, paid in WIM_PAY.items() if year != 2027}
    records, _, insured = one(AL, pay, death=month(2027, 7))
    assert records.new(1, "claim", JANUARY_2027) == "not_insured"
    assert [asked for _, asked in insured.asked] == [
        JANUARY_2027,
        month(2027, 4),
    ]


def test_a_claim_from_the_middle_of_a_quarter_waits_for_the_next():
    records, _, insured = one(AL, WIM_PAY)
    row = records.new(1, "claim", month(2027, 2))
    assert row["first_month"] == month(2027, 4)
    assert [asked for _, asked in insured.asked] == [
        month(2027, 2),
        month(2027, 4),
    ]


def test_al_dies_without_a_claim():
    death = month(2029, 3)
    records, history, _ = one(AL, AL_PAY, death=death)
    row = records.new(1, "death", death)
    assert amount(row) == (4_000, 19_064)
    assert (row["kind"], row["insured"]) == ("survivor", "fully")
    assert (row["first_month"], row["eligibility_year"]) == (death, 2027)
    assert (row["reduction_months"], row["credit_months"]) == (0, 0)
    assert row["first_disability_month"] is None
    assert history.asked == [(2029, 2029)]


def test_dans_last_year_counts():
    death = month(2029, 11)
    pay = steady(48_000, 1991, 2024) | {2029: 90_000}
    records, _, _ = one(AL, pay, death=death)
    assert amount(records.new(1, "death", death)) == (4_100, 19_384)


def test_quy_is_only_currently_insured():
    death = month(2027, 2)
    pay = steady(48_000, 2025, 2026)
    records, _, insured = one(date(1980, 1, 2), pay, death=death)
    row = records.new(1, "death", death)
    assert amount(row) == (400, 3_600)
    assert row["insured"] == "currently_only"
    assert row["eligibility_year"] == 2027
    assert insured.asked == [(FULLY, death), (CURRENTLY, death)]


def test_a_death_without_either_status():
    death = month(2027, 2)
    records, history, _ = one(date(1980, 1, 2), {2026: 48_000}, death=death)
    assert records.new(1, "death", death) == "not_insured"
    assert history.asked == []


def test_yans_award():
    award = month(2027, 6)
    records, history, insured = one(
        date(2004, 1, 2),
        steady(20_000, 2024, 2026),
        periods=[(JANUARY_2027, award, None)],
    )
    row = records.new(1, "award", award)
    assert amount(row) == (1_666, 11_595)
    assert row["kind"] == "disability"
    assert row["first_month"] == row["first_disability_month"] == award
    assert (row["reduction_months"], row["credit_months"]) == (0, 0)
    assert history.asked == [(2026, 2027)]
    assert insured.asked == [(FULLY, award)]


# --- Wages that grow ------------------------------------------------------

BO_PAY = the_index(1987, 2032)
LEA_PAY = the_index(1987, 2031) | {2032: 76_680, 2033: 76_680}
ZOE_AWARD, ZOE_START = month(2027, 3), month(2026, 10)


def test_bo_at_full_age():
    records, _, _ = one(AL, BO_PAY, under=GROWING)
    row = records.new(1, "claim", month(2032, 1))
    assert amount(row) == (6_300, 17_473)
    assert (row["reduction_months"], row["credit_months"]) == (0, 0)
    assert amount(records.january(row, 2032)) == (6_316, 17_497)


def test_lea_reaches_a_dollar_in_two_years():
    records, _, _ = one(AL, LEA_PAY, under=GROWING)
    row = records.new(1, "claim", month(2032, 1))
    assert amount(row) == (6_300, 17_473)
    # An average of 6,304 would give 1,747.90. The record keeps both cells.
    row = records.january(row, 2032)
    assert amount(row) == (6_300, 17_473)
    assert amount(records.january(row, 2033)) == (6_308, 17_485)


@pytest.mark.parametrize(
    ("born", "pay", "start", "award", "eligible", "right"),
    [
        (
            1982,
            the_index(2004, 2026),
            ZOE_START,
            ZOE_AWARD,
            2026,
            (6180, 17185),
        ),
        (
            1982,
            the_index(2010, 2026),
            ZOE_START,
            ZOE_AWARD,
            2026,
            (5837, 16670),
        ),
        (
            *(1963, the_index(1985, 2026)),
            *(month(2026, 9), month(2027, 2), 2025, (6097, 16957)),
        ),
    ],
    ids=["Zoe", "Yul", "Ora"],
)
def test_awards_with_growing_wages(born, pay, start, award, eligible, right):
    records, _, _ = one(
        date(born, 1, 2), pay, under=GROWING, periods=[(start, award, None)]
    )
    row = records.new(1, "award", award)
    assert amount(row) == right
    assert row["eligibility_year"] == eligible


def test_yuls_pay_at_a_death():
    death = month(2026, 3)
    records, _, _ = one(
        date(1982, 1, 2), the_index(2010, 2026), under=GROWING, death=death
    )
    row = records.new(1, "death", death)
    assert amount(row) == (6_181, 17_186)
    assert row["eligibility_year"] == 2026


# --- Months ---------------------------------------------------------------


def test_born_in_the_middle_of_a_month():
    records, _, _ = one(date(1965, 1, 15), AL_PAY)
    row = records.new(1, "claim", JANUARY_2027)
    assert row["first_month"] == month(2027, 2)
    assert row["reduction_months"] == 59
    # He couldn't have claimed earlier, so he waited for nothing.
    assert records.counts()["people"].sum() == 0


def test_born_on_the_first_of_january():
    records, _, _ = one(date(1965, 1, 1), AL_PAY)
    row = records.new(1, "claim", JANUARY_2027)
    assert row["eligibility_year"] == 2026
    assert (row["first_month"], row["reduction_months"]) == (JANUARY_2027, 59)


def test_credits_up_to_the_death():
    death = month(2028, 7)
    records, _, _ = one(EVE, EVE_PAY, death=death)
    assert records.new(1, "death", death)["credit_months"] == 18


def test_a_late_claim_has_credits_up_to_70():
    records, _, _ = one(EVE, EVE_PAY)
    row = records.new(1, "claim", month(2028, 7))
    assert (row["reduction_months"], row["credit_months"]) == (0, 18)
    records, _, _ = one(EVE, EVE_PAY)
    assert records.new(1, "claim", month(2031, 7))["credit_months"] == 36


def test_no_month_of_62_before_the_death_or_the_end_of_the_book():
    born = date(1965, 1, 15)
    records, _, insured = one(born, AL_PAY, death=month(2027, 2))
    assert records.new(1, "claim", JANUARY_2027) == "not_insured"
    assert insured.asked == []
    records, _, insured = one(born, AL_PAY, known_through=JANUARY_2027)
    assert records.new(1, "claim", JANUARY_2027) == "not_insured"
    assert insured.asked == []


# --- A person who is refused ----------------------------------------------


def test_every_event_after_a_recovery():
    award, end = month(2020, 3), month(2027, 4)
    claim, death = month(2028, 1), month(2030, 5)
    again = month(2029, 6)
    records, history, insured = one(
        AL,
        AL_PAY,
        death=death,
        periods=[(award - 5, award, end), (again, again, None)],
    )
    assert isinstance(records.new(1, "award", award), dict)
    history.asked.clear(), insured.asked.clear()
    # The record of the first award ended, so the death isn't an error.
    for event, asked in (("claim", claim), ("award", again), ("death", death)):
        assert records.new(1, event, asked) == "ended_disability_period"
    assert history.asked == insured.asked == []
    table = records.refused()
    assert table["event"].tolist() == ["claim", "award", "death"]
    assert table["month"].tolist() == [claim, again, death]
    assert set(table["reason"]) == {"ended_disability_period"}
    assert table["weight"].tolist() == [1_000.0] * 3


def test_the_month_of_the_recovery_is_after_it():
    award, end = month(2020, 3), month(2027, 4)
    periods = [(award - 5, award, end)]
    records, _, _ = one(AL, AL_PAY, death=end, periods=periods)
    assert records.new(1, "death", end) == "ended_disability_period"
    # A death a month before: nothing has ended, and this object gave nothing.
    records, _, _ = one(AL, AL_PAY, death=end - 1, periods=periods)
    assert isinstance(records.new(1, "death", end - 1), dict)


def test_a_claim_that_waits_into_a_recovery():
    award, end = month(2028, 3), month(2030, 2)
    records, _, insured = one(
        *(AL, AL_PAY),
        periods=[(award - 5, award, end)],
        answers={FULLY: False},
    )
    assert records.new(1, "claim", JANUARY_2027) == "ended_disability_period"
    assert insured.asked[-1] == (FULLY, month(2030, 1))


def test_an_award_after_a_claim():
    award = month(2029, 3)
    periods = [(award - 5, award, None)]
    records, _, _ = one(AL, AL_PAY, periods=periods)
    assert isinstance(records.new(1, "claim", JANUARY_2027), dict)
    assert records.new(1, "award", award) == "award_after_early_claim"
    records, _, _ = one(AL, AL_PAY, periods=periods, plan="file")
    assert records.new(1, "award", award) == "award_after_early_claim"
    # A claim that got no record doesn't count.
    records, _, _ = one(AL, AL_PAY, periods=periods)
    assert isinstance(records.new(1, "award", award), dict)


def test_a_text_about_insured_status_is_a_refusal():
    records, history, _ = one(AL, AL_PAY, answers={FULLY: SSPA211})
    assert records.new(1, "claim", JANUARY_2027) == SSPA211
    assert history.asked == []

    death = month(2029, 3)
    records, _, insured = one(
        AL, AL_PAY, death=death, answers={FULLY: SSPA211, CURRENTLY: True}
    )
    assert records.new(1, "death", death) == SSPA211
    assert insured.asked == [(FULLY, death)]
    assert records.refused()["reason"].tolist() == [SSPA211]

    # The text of the second question decides as well.
    records, _, _ = one(
        AL, AL_PAY, death=death, answers={FULLY: False, CURRENTLY: SSPA211}
    )
    assert records.new(1, "death", death) == SSPA211

    award = month(2026, 6)
    records, _, _ = one(
        AL,
        AL_PAY,
        periods=[(award - 5, award, None)],
        answers={FULLY: SSPA211},
    )
    assert records.new(1, "award", award) == SSPA211


def test_an_award_without_insured_status():
    award = month(2026, 6)
    periods = [(award - 5, award, None)]
    records, _, insured = one(AL, {2025: 48_000}, periods=periods)
    assert records.new(1, "award", award) == "not_insured"
    assert insured.asked == [(FULLY, award)]


UNKNOWN_2009 = CareerYear(2009, YearOrigin.UNKNOWN, note="nobody asked")
OPEN_2009 = CareerYear(2009, YearOrigin.REPORTED, 40_000, 0, 8_000)


@pytest.mark.parametrize(
    "row", [None, UNKNOWN_2009, OPEN_2009], ids=["absent", "UNKNOWN", "open"]
)
def test_the_year_2009(row):
    change = {2009: row}
    # Without 2009, 34 years of 48,000 would give 3,885 and 1,869.60.
    records, _, _ = one(AL, AL_PAY, change=change)
    assert records.new(1, "claim", JANUARY_2027) == "pay_unknown"

    award, death = month(2026, 6), month(2029, 3)
    records, _, _ = one(
        *(AL, AL_PAY),
        change=change,
        periods=[(award - 5, award, None)],
    )
    assert records.new(1, "award", award) == "pay_unknown"
    records, _, _ = one(AL, AL_PAY, death=death, change=change)
    assert records.new(1, "death", death) == "pay_unknown"

    good, _, _ = one(EVE, EVE_PAY)
    row = good.new(1, "claim", JANUARY_2027)
    records, _, _ = one(EVE, EVE_PAY, change=change)
    assert records.january(row, 2027) == "pay_unknown"
    table = records.refused()
    assert table[["event", "month", "reason"]].values.tolist() == [
        ["january", month(2028, 1), "pay_unknown"]
    ]


def test_the_year_of_15_of_somebody_born_on_the_first_of_january():
    # The day before the birthday is in 1964, so 1979 is the year of 15.
    born, absent = date(1965, 1, 1), dict.fromkeys(range(1965, 1979))
    records, _, _ = one(born, AL_PAY, change=absent, answers={FULLY: True})
    assert isinstance(records.new(1, "claim", JANUARY_2027), dict)
    absent |= {1979: None}
    records, _, _ = one(born, AL_PAY, change=absent, answers={FULLY: True})
    assert records.new(1, "claim", JANUARY_2027) == "pay_unknown"


def test_years_before_15_are_a_true_0():
    absent = dict.fromkeys(range(1965, 1980))
    records, _, _ = one(AL, AL_PAY, change=absent, answers={FULLY: True})
    row = records.new(1, "claim", JANUARY_2027)
    assert amount(row) == (4_000, 19_064)
    records, _, _ = one(
        AL, AL_PAY, change=absent | {1980: None}, answers={FULLY: True}
    )
    assert records.new(1, "claim", JANUARY_2027) == "pay_unknown"


def test_the_text_of_a_history():
    book = book_of((1, AL, None, "drawn", 1_000.0))
    records = CareerRecords(
        book,
        Pay(book, {1: "too_few_years"}),
        lambda person_id, test, index: True,
        law=FLAT,
        increases=INCREASES,
        fitted=(),
    )
    assert records.new(1, "claim", JANUARY_2027) == "too_few_years"


def test_never_claimed_by_70():
    death = month(2026, 6)
    born = date(1951, 1, 2)
    records, _, insured = one(born, AL_PAY, death=death, plan="never")
    assert records.new(1, "death", death) == "never_claimed_by_70"
    assert insured.asked == []


@pytest.mark.parametrize("born", [1910, 1920])
def test_eligible_before_1983(born):
    death = month(2025, 6)
    pay = steady(3_000, 1951, 1970)
    records, _, insured = one(date(born, 1, 2), pay, death=death)
    assert records.new(1, "death", death) == "eligible_before_1983"
    assert insured.asked == []


def test_62_in_1983_is_the_first_year_that_counts():
    death = month(2025, 6)
    pay = steady(3_000, 1951, 1970)
    records, _, _ = one(
        date(1921, 1, 2), pay, death=death, answers={FULLY: True}
    )
    row = records.new(1, "death", death)
    # 33 elapsed years less 5 make 27: 1951 to 1982 are 32.
    assert row["eligibility_year"] == 1983
    assert row["aime"] == 20 * 3_000 * 6 // (27 * 12)


def test_the_order_of_the_reasons():
    """Each person has all later reasons too, and gets the first."""
    award, end, death = month(2020, 3), month(2024, 4), month(2026, 6)
    old = date(1910, 1, 2)
    named = {"death": death, "plan": "never", "answers": {FULLY: SSPA211}}
    periods = [(award - 5, award, end)]
    records, _, _ = one(old, "unknown", periods=periods, **named)
    assert records.new(1, "death", death) == "ended_disability_period"
    records, _, _ = one(old, "unknown", **named)
    assert records.new(1, "death", death) == "never_claimed_by_70"
    records, _, _ = one(old, "unknown", **(named | {"plan": "drawn"}))
    assert records.new(1, "death", death) == "eligible_before_1983"
    records, _, _ = one(AL, "unknown", **(named | {"plan": "drawn"}))
    assert records.new(1, "death", death) == SSPA211


def test_pay_above_a_maximum_that_nobody_listed():
    short = law(lambda year: 60_000, last_maximum=2020)
    reason = "recompute_wage_base_not_listed"
    records, _, _ = one(AL, steady(400_000, 1990, 2024), under=short)
    assert records.new(1, "claim", JANUARY_2027) == reason


# --- January --------------------------------------------------------------


def file_row(**changes):
    row = {
        "worker_id": 1,
        "basis": "file",
        "kind": "retirement",
        "eligibility_year": 2022,
        "eligibility_dimes": 18_696,
        "aime": None,
        "first_month": month(2024, 1),
        "reduction_months": 36,
        "credit_months": 0,
        "first_disability_month": None,
        "insured": "fully",
    }
    return row | changes


def test_a_file_amount_stays_unless_its_past_is_fitted():
    records, _, _ = one(EVE, EVE_PAY, plan="file")
    row = file_row()
    assert records.january(row, 2027) == row
    counts = records.counts().set_index("rule")
    assert counts.loc["file_amount_stays"].tolist() == [1, 1_000.0]
    # Asked for a second year, it's still one person.
    records.january(row, 2026)
    assert records.counts().set_index("rule")["people"].sum() == 1

    records, _, _ = one(EVE, EVE_PAY, plan="file", fitted=[1])
    later = records.january(row, 2027)
    assert amount(later) == (4_100, 19_384)
    assert records.counts()["people"].sum() == 0


def test_a_fitted_amount_that_stays_has_no_average():
    pay = steady(48_000, 1993, 2027)
    records, _, _ = one(EVE, pay, plan="file", fitted=np.array([1]))
    row = file_row(eligibility_dimes=19_060)
    # The new amount, 1,906.40, is less than a dollar above the old one.
    assert records.january(row, 2027) == row


@pytest.mark.parametrize("kind", ["disability", "retirement"])
@pytest.mark.parametrize("basis", ["career", "file"])
def test_a_disabled_worker_keeps_the_first_amount(kind, basis):
    first = month(2024, 1)
    records, _, _ = one(EVE, EVE_PAY, fitted=[1])
    row = file_row(
        kind=kind, basis=basis, first_disability_month=first, aime=3_885
    )
    assert records.january(row, 2027) == row
    counts = records.counts().set_index("rule")["people"]
    assert counts["disabled_keep_first_amount"] == 1
    assert counts.sum() == 1


def test_years_that_nobody_counts():
    # No pay in 2030, a survivor, and a record that starts later.
    records, history, _ = one(EVE, EVE_PAY)
    disabled = file_row(first_disability_month=month(2024, 1), aime=3_885)
    for row in (file_row(), disabled, file_row(basis="career")):
        assert records.january(row, 2030) == row
    survivor = file_row(kind="survivor", basis="career")
    assert records.january(survivor, 2027) == survivor
    history.asked.clear()
    later = file_row(basis="career", first_month=month(2028, 4))
    assert records.january(later, 2027) == later
    assert history.asked == []
    assert records.counts()["people"].sum() == 0
    assert records.refused().empty


OPEN_2027 = CareerYear(2027, YearOrigin.PROJECTED, 0, 0, 90_000)


@pytest.mark.parametrize(
    "last",
    [None, CareerYear(2027, YearOrigin.UNKNOWN), OPEN_2027],
    ids=["absent", "UNKNOWN", "open"],
)
def test_a_january_after_a_year_that_nobody_knows(last):
    change = {2027: last}
    records, _, _ = one(EVE, EVE_PAY, change=change)
    row = records.new(1, "claim", JANUARY_2027)
    assert records.january(row, 2027) == "pay_unknown"
    # Amounts that stay need no pay, and unknown pay isn't counted as pay.
    first = month(2024, 1)
    for stays in (file_row(), file_row(first_disability_month=first)):
        assert records.january(stays, 2027) == stays
        without, _, _ = one(EVE, "too_few_years")
        assert without.january(stays, 2027) == stays
        assert without.refused().empty
    assert records.counts()["people"].sum() == 0


def test_a_fitted_amount_from_before_1983():
    records, _, _ = one(date(1920, 1, 2), {2027: 9_000}, fitted=[1])
    row = file_row(eligibility_year=1982)
    assert records.january(row, 2027) == "eligible_before_1983"


def test_increases_that_nobody_can_change():
    records, _, _ = one(EVE, EVE_PAY, increases=MappingProxyType(INCREASES))
    row = records.new(1, "claim", JANUARY_2027)
    assert amount(records.january(row, 2027)) == (4_100, 19_384)


def test_a_dollar_counts_after_all_increases():
    # 0.30 more at 62 is 1.20 more after ten increases of 15 percent.
    pay = steady(48_000, 1992, 2026) | {2032: 48_420}
    steep = dict.fromkeys(range(2022, 2033), Fraction(15))
    row = file_row(basis="career", eligibility_dimes=19_064, aime=4_000)
    records, _, _ = one(EVE, pay)
    assert records.january(row, 2032) == row
    records, _, _ = one(EVE, pay, increases=steep)
    assert amount(records.january(row, 2032)) == (4_001, 19_067)


def test_january_takes_a_row_as_a_table_gives_it():
    records, _, _ = one(EVE, EVE_PAY)
    row = records.new(1, "claim", JANUARY_2027)
    [cells] = in_table(row).to_dict("records")
    assert amount(records.january(cells, 2027)) == (4_100, 19_384)
    assert records.january(in_table(row).iloc[0], 2027)["aime"] == 4_100
    same = records.january(cells, 2030)
    assert same == row and same["first_disability_month"] is None


# --- The run is refused ---------------------------------------------------


def test_what_stops_the_run():
    death = month(2029, 3)
    award = month(2028, 3)
    records, _, _ = one(
        AL, AL_PAY, death=death, periods=[(award - 5, award, None)]
    )
    row = file_row(eligibility_year=2027)
    refused("UNKNOWN_PERSON", records.new, 2, "claim", JANUARY_2027)
    refused("UNKNOWN_PERSON", records.january, row | {"worker_id": 2}, 2026)
    refused("UNKNOWN_EVENT", records.new, 1, "recovery", JANUARY_2027)
    refused("AWARD_MISSING", records.new, 1, "award", award - 5)
    refused("DEATH_DISAGREES", records.new, 1, "death", death - 1)
    refused("AFTER_DEATH", records.new, 1, "claim", death)
    refused("NOT_A_WHOLE_NUMBER", records.new, 1, "claim", 24_324.5)
    # The amount of somebody who has died isn't January's question.
    refused("AFTER_DEATH", records.january, row, 2029)
    assert records.refused().empty


def test_a_death_of_somebody_who_never_dies():
    records, _, _ = one(AL, AL_PAY)
    refused("DEATH_DISAGREES", records.new, 1, "death", month(2029, 3))


def test_an_award_in_the_month_of_the_death():
    award = month(2026, 6)
    records, _, _ = one(
        AL, AL_PAY, death=award, periods=[(award - 5, award, None)]
    )
    refused("AFTER_DEATH", records.new, 1, "award", award)


def test_one_worker_has_one_record():
    death, award = month(2029, 3), month(2026, 3)
    records, _, _ = one(AL, AL_PAY, death=death)
    records.new(1, "claim", JANUARY_2027)
    refused("RECORD_EXISTS", records.new, 1, "death", death)

    records, _, _ = one(
        AL, AL_PAY, death=death, periods=[(award - 5, award, None)]
    )
    first = records.new(1, "award", award)
    refused("RECORD_EXISTS", records.new, 1, "death", death)
    refused("RECORD_EXISTS", records.new, 1, "claim", JANUARY_2027)
    # The same question again has the same answer.
    assert records.new(1, "award", award) == first


def test_an_increase_is_missing():
    short = {year: 2 for year in range(1983, 2027)}
    records, _, _ = one(EVE, EVE_PAY, increases=short)
    row = records.new(1, "claim", JANUARY_2027)
    refused("INCREASE_MISSING", records.january, row, 2027)
    # Nobody asks for it in a year without pay.
    assert records.january(row, 2030) == row


def test_a_claim_beyond_the_book():
    records, _, _ = one(AL, AL_PAY, known_through=month(2026, 12))
    refused("BEYOND_THE_BOOK", records.new, 1, "claim", JANUARY_2027)


@pytest.mark.parametrize("answer", [None, 1, np.True_, ""])
def test_an_answer_that_is_none(answer):
    records, _, _ = one(AL, AL_PAY, answers={FULLY: answer})
    refused("NOT_AN_ANSWER", records.new, 1, "claim", JANUARY_2027)


@pytest.mark.parametrize("career", [None, "", {2026: 48_000}, (48_000,)])
def test_a_history_that_is_none(career):
    book = book_of((1, EVE, None, "drawn", 1.0))
    records = CareerRecords(
        book,
        lambda *asked, **named: career,
        lambda *asked: True,
        law=FLAT,
        increases=INCREASES,
        fitted=(),
    )
    refused("NOT_A_CAREER", records.new, 1, "claim", JANUARY_2027)
    refused("NOT_A_CAREER", records.january, file_row(), 2027)


def test_a_law_with_another_formula():
    book = book_of((1, AL, None, "drawn", 1.0))
    other = replace(FLAT, pia_factors=(0.95, 0.32, 0.15))
    for given in (other, None):
        refused(
            *("LAW_NOT_BUILT", CareerRecords, book, None, None),
            **{"law": given, "increases": INCREASES, "fitted": ()},
        )


def test_two_rows_for_a_year():
    book = book_of((1, AL, None, "drawn", 1.0))
    history = Pay(book, {1: AL_PAY})
    records = CareerRecords(
        book,
        lambda *asked, **named: 2 * history(*asked, **named),
        lambda *asked: True,
        law=FLAT,
        increases=INCREASES,
        fitted=(),
    )
    refused("YEAR_TWICE", records.new, 1, "claim", JANUARY_2027)


def test_a_row_that_is_no_record():
    records, _, _ = one(EVE, EVE_PAY)
    row = file_row()
    refused("WRONG_COLUMNS", records.january, row | {"law": "today"}, 2027)
    short = {name: row[name] for name in row if name != "aime"}
    refused("WRONG_COLUMNS", records.january, short, 2027)
    refused("BAD_WORD", records.january, row | {"kind": "child"}, 2027)
    dollars = row | {"eligibility_dimes": 1_869.6}
    refused("NOT_A_WHOLE_NUMBER", records.january, dollars, 2027)


def test_a_book_that_cannot_be_read():
    def start(change, fitted=()):
        book = book_of(
            (1, AL, None, "drawn", 1.0),
            (2, EVE, None, None, 1.0),
            periods=[(1, 24_310, 24_315, None)],
        )
        change(book)
        return CareerRecords(
            book, None, None, law=FLAT, increases=INCREASES, fitted=fitted
        )

    def cell(name, value):
        def change(book):
            book.people.loc[0, name] = value

        return change

    def twice(book):
        book.people = pd.concat([book.people, book.people.iloc[:1]])

    def two_awards(book):
        rows = book.disability_periods
        book.disability_periods = pd.concat([rows, rows])

    def dropped(book):
        book.people = book.people.drop(columns="claim_plan")

    def dollars(book):
        book.people["birth_year"] = book.people["birth_year"].astype(float)

    def endless(book):
        book.disability_periods["ended"] = "recovery"

    def stranger(book):
        book.disability_periods["person_id"] = 9

    start(lambda book: None)
    refused("REPEATED_KEY", start, twice)
    refused("REPEATED_KEY", start, two_awards)
    refused("WRONG_COLUMNS", start, dropped)
    refused("WRONG_COLUMNS", start, dollars)
    refused("NOT_A_BIRTH_DATE", start, cell("birth_month", 13))
    refused("BAD_WEIGHT", start, cell("weight", 0.0))
    refused("BAD_WEIGHT", start, cell("weight", np.nan))
    refused("BAD_WORD", start, cell("claim_plan", "soon"))
    refused("RECOVERY_WITHOUT_A_MONTH", start, endless)
    refused("UNKNOWN_PERSON", start, stranger)
    refused("UNKNOWN_PERSON", start, lambda book: None, fitted=[3])


def test_nobody_asked_yet():
    book = book_of((1, AL, None, "drawn", 1.0))
    book.disability_periods = empty_rows("disability_periods")
    records = CareerRecords(
        book, None, None, law=FLAT, increases=INCREASES, fitted=()
    )
    counts = records.counts()
    assert counts["rule"].tolist() == [
        "claim_waited_for_insured_status",
        "disabled_keep_first_amount",
        "file_amount_stays",
    ]
    assert counts["people"].tolist() == [0, 0, 0]
    assert {name: str(kind) for name, kind in counts.dtypes.items()} == {
        "rule": counts["rule"].dtype.name,
        "people": "int64",
        "weight": "float64",
    }
    table = records.refused()
    assert list(table) == ["person_id", "event", "month", "reason", "weight"]
    assert (
        str(table["person_id"].dtype) == str(table["month"].dtype) == "int64"
    )
    assert str(table["weight"].dtype) == "float64"


# --- Drawn careers --------------------------------------------------------

EVENTS = ("claim", "award", "death")


def drawn(rng, event):
    """A birth date, pay in whole dollars, and the months of one event."""
    index = month(rng.randint(2025, 2090), rng.randint(1, 12))
    if event == "claim":
        age = rng.randint(745, 860)
    else:
        age = rng.randint(22 * 12, 66 * 12)
    year, before = divmod(index - age, 12)
    born = date(year, before + 1, rng.choice([1, 2, 3, 15, 28]))
    start = index - rng.choice([0, 5, 5, 5])
    first = max(1951, cohort_year(born) + rng.randint(15, 30))
    pay = {
        year: rng.randint(1, 200_000)
        for year in range(first, index // 12 + 6)
        if rng.random() < 0.8
    }
    return born, pay, index, start


def ask_all(event, cases, under, increases=INCREASES):
    """One object for all drawn cases, and each one's record.

    Everybody is insured, and the ids are the places in the list.
    """
    book = book_of(
        *(
            (who, born, index if event == "death" else None, "drawn", 1.0)
            for who, (born, _, index, _) in enumerate(cases)
        ),
        periods=[
            (who, start, index, None)
            for who, (_, _, index, start) in enumerate(cases)
            if event == "award"
        ],
        known_through=month(2098, 12),
    )
    records = CareerRecords(
        book,
        Pay(book, {who: pay for who, (_, pay, _, _) in enumerate(cases)}),
        lambda person_id, test, index: True,
        law=under,
        increases=increases,
        fitted=(),
    )
    rows = [
        records.new(who, event, index)
        for who, (_, _, index, _) in enumerate(cases)
    ]
    assert records.refused().empty
    return records, rows


@pytest.mark.parametrize("under", [FLAT, GROWING], ids=["flat", "growing"])
@pytest.mark.parametrize("event", EVENTS)
def test_more_pay_never_lowers_the_amount(event, under):
    rng = random.Random(f"more {event}")
    cases = [drawn(rng, event) for _ in range(250)]
    richer = []
    for born, pay, index, start in cases:
        year = rng.randint(max(1951, cohort_year(born) + 15), index // 12)
        more = pay | {year: pay.get(year, 0) + rng.randint(1, 50_000)}
        richer.append((born, more, index, start))
    _, before = ask_all(event, cases, under)
    _, after = ask_all(event, richer, under)
    for row, other in zip(before, after, strict=True):
        assert other["eligibility_dimes"] >= row["eligibility_dimes"]
        assert other["aime"] >= row["aime"]
    assert before != after


@pytest.mark.parametrize("under", [FLAT, GROWING], ids=["flat", "growing"])
def test_a_chain_of_januaries_is_one_sequence(under):
    rng = random.Random("chain")
    cases = [drawn(rng, "claim") for _ in range(250)]
    increases = {
        year: Fraction(rng.randint(0, 80), 10) for year in range(1983, 2101)
    }
    records, rows = ask_all("claim", cases, under, increases)
    kept = changed = 0
    for (born, pay, index, _), row in zip(cases, rows, strict=True):
        cohort = cohort_year(born)
        ratio = Fraction(under.nawi[cohort + 60]) / Fraction(under.nawi[1977])
        basis = RecomputationBasis(
            cohort + 62,
            cohort + 60,
            35,
            tuple(math.floor(v * ratio + Fraction(1, 2)) for v in (180, 1085)),
            year_month(index),
        )
        years = tuple(range(index // 12, index // 12 + 5))
        folded = recompute_sequence(
            basis,
            {year: Fraction(pay.get(year, 0)) for year in range(1951, 2099)},
            years,
            Fraction(row["eligibility_dimes"], 10),
            under,
            increases,
        )
        for year, step in zip(years, folded, strict=True):
            before, row = row, records.january(row, year)
            dimes = 10 * step.eligibility_pia_in_force
            assert row["eligibility_dimes"] == dimes
            if step.decision.applied:
                changed += 1
                assert row["aime"] == step.aime
            else:
                kept += 1
                assert row == before
    assert kept > 100 and changed > 100


@pytest.mark.parametrize("event", ["award", "death"])
def test_a_chain_of_januaries_changes_no_other_record(event):
    rng = random.Random(f"chain {event}")
    cases = [drawn(rng, event) for _ in range(500)]
    records, rows = ask_all(event, cases, FLAT)
    for (_, _, index, _), row in zip(cases, rows, strict=True):
        for year in range(index // 12, index // 12 + 5):
            assert records.january(row, year) == row


@pytest.mark.parametrize("under", [FLAT, GROWING], ids=["flat", "growing"])
@pytest.mark.parametrize("event", EVENTS)
def test_the_float_formulas_agree(event, under):
    rng = random.Random(f"floats {event}")
    cases = [drawn(rng, event) for _ in range(1_000)]
    _, rows = ask_all(event, cases, under)
    hairs = 0
    for (born, pay, index, start), row in zip(cases, rows, strict=True):
        birth = born.year - (born.month == born.day == 1)
        last = index // 12 - (event != "death")
        base = {year: paid for year, paid in pay.items() if year <= last}
        dates = {}
        if event == "award":
            dates = {"disability_year": start // 12}
        if event == "death":
            dates = {"death_year": last}
        eligible = min([birth + 62, *dates.values()])
        average = statutory_aime.aime(base, birth, under, **dates)
        if average != row["aime"]:
            # Only a whole dollar that a float misses by a hair.
            hairs += 1
            count = statutory_aime.benefit_computation_years(birth, **dates)
            wages = {y: Fraction(repr(w)) for y, w in under.nawi.items()}
            indexed = sorted(
                min(paid, MAXIMUM)
                * wages[eligible - 2]
                / wages[min(year, eligible - 2)]
                for year, paid in base.items()
            )
            exact = sum(indexed[-count:]) / (12 * count)
            assert row["aime"] == math.floor(exact)
            assert abs(exact - round(exact)) < Fraction(1, 10**6)
            average = row["aime"]
        assert row["eligibility_year"] == eligible
        dimes = round(10 * pia(average, eligible, under))
        assert row["eligibility_dimes"] == dimes
    assert hairs < 10
