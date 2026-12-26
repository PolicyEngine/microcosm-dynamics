"""Insured or not by a count, against cases by hand and the full rule."""

from __future__ import annotations

import random
import time
from collections import Counter
from collections.abc import Mapping
from dataclasses import replace
from datetime import date
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.joined.quick_insured import (
    InsuredQuestion,
    insured_counts,
    missed_in,
    person_for_rule,
    quarter_bounds,
    quick_answer,
)
from populace_dynamics.joined.run_calendar import (
    JoinedRunError,
    as_date,
    month_index,
)
from populace_dynamics.joined.yearly_table import empty_rows
from populace_dynamics.track_b._insured_status_qc import QC_AMOUNTS
from populace_dynamics.track_b.gross_benefits import InvalidFamilyInput
from populace_dynamics.track_b.insured_career import (
    CareerYear,
    YearOrigin,
    career_insured_status,
)
from populace_dynamics.track_b.insured_status import (
    CoverageCondition,
    DisabilityPeriod,
    EarningsProvenance,
    InsuredTest,
    Person,
    Sex,
)

FULLY = InsuredTest.FULLY
CURRENTLY = InsuredTest.CURRENTLY
DISABILITY = InsuredTest.DISABILITY
FILLED = EarningsProvenance.CONVENTION_FILLED
UNKNOWN = EarningsProvenance.UNKNOWN
#: Published through 2027, then invented: 60 dollars more each year.
AMOUNTS = dict(QC_AMOUNTS) | {
    year: 1970 + 60 * (year - 2027) for year in range(2028, 2101)
}


def refused(code, function, *arguments, **named):
    with pytest.raises(JoinedRunError) as caught:
        function(*arguments, **named)
    assert caught.value.code == code, str(caught.value)
    return str(caught.value)


# --- People and careers by hand ------------------------------------------


def row(year, wages=0, sei=0, unresolved=0):
    return CareerYear(year, YearOrigin.PROJECTED, wages, sei, unresolved)


def unknown(year):
    return CareerYear(year, YearOrigin.UNKNOWN, note="nobody recorded it")


def quarters(year, count):
    """A row with exactly so many quarters."""
    return row(year, count * AMOUNTS[year])


def career(born, through, full=(), *, others=()):
    """Four quarters in each year of ``full`` and no pay in the rest."""
    rows = {y: row(y) for y in range(max(1937, born.year), through + 1)}
    rows |= {y: row(y, 50_000) for y in full if y <= through}
    rows |= {one.year: one for one in others if one.year <= through}
    return tuple(rows[year] for year in sorted(rows))


def home(born, sex="female"):
    return SimpleNamespace(
        birth_year=born.year,
        birth_month=born.month,
        birth_day=born.day,
        sex=sex,
    )


def periods(*spans):
    """Rows of ``disability_periods`` for (start, end) months."""
    table = empty_rows("disability_periods")
    for number, (start, end) in enumerate(spans):
        table.loc[number] = [7, start, start + 5, end, "recovery", "drawn"]
    return table.astype(empty_rows("disability_periods").dtypes)


def somebody(born, *spans, work=True, sex="female"):
    return person_for_rule(
        home(born, sex),
        periods(*spans),
        everybody_may_work=work,
        nobody_is_blind=True,
    )


class Book:
    """Careers by hand, which count how often somebody is looked up."""

    def __init__(self, careers):
        self.careers = careers
        self.asked = []

    def career(self, person_id, through):
        self.asked.append((person_id, through))
        return tuple(
            one for one in self.careers[person_id] if one.year <= through
        )


def question(person, rows):
    return InsuredQuestion(Book({7: tuple(rows)}), {7: person}, AMOUNTS)


def the_rule(person, rows, test, month):
    """The full rule's outcome, asked without this module."""
    return career_insured_status(
        "7",
        1,
        person,
        rows,
        as_date(month),
        tests=(test,),
        quarter_amounts=AMOUNTS,
    ).outcomes[test]


def rule_says(outcome, test):
    if not outcome.supported:
        return "refused"
    return "yes" if getattr(outcome.result, test.value).insured else "no"


def years(*spans):
    return [y for first, last in spans for y in range(first, last + 1)]


# --- The table of the law's cases ----------------------------------------

# Somebody born on 1 January 1996 reaches 21 and 31 on 31 December. By the
# birthday instead, 19 of 39 quarters would do. 31 alone can't show it: in its
# quarter 40 quarters have passed since 21, and half of them are 20 of 40.

B1985, P1985 = date(1985, 3, 10), years((2006, 2009), (2026, 2040))
B1980, P1980 = date(1980, 5, 5), years((2002, 2005), (2021, 2025))
B2000 = date(2000, 6, 10)
THREE = (quarters(2020, 3),)
# Born, years of four quarters, other rows, test, month, answer, quarters in
# the window and needed there, all quarters and needed for fully insured.
CASES = {
    "1985_december_2029": (
        *(B1985, P1985, (), DISABILITY, (2029, 12), "no"),
        *((16, 20), (32, 22)),
    ),
    "1985_december_2030": (
        *(B1985, P1985, (), DISABILITY, (2030, 12), "yes"),
        *((20, 20), (36, 23)),
    ),
    "1980_december_2030": (
        *(B1980, P1980, (), DISABILITY, (2030, 12), "yes"),
        *((20, 20), (36, 28)),
    ),
    "1980_march_2031": (
        *(B1980, P1980, (), DISABILITY, (2031, 3), "no"),
        *((19, 20), (36, 29)),
    ),
    "2000_three_years": (
        *(B2000, years((2024, 2026)), (), DISABILITY, (2026, 12), "yes"),
        *((12, 11), (12, 6)),
    ),
    "2000_two_years": (
        *(B2000, years((2025, 2026)), (), DISABILITY, (2026, 12), "no"),
        *((8, 11), (8, 6)),
    ),
    "2004": (
        *(date(2004, 6, 10), [2025, 2026], (), DISABILITY, (2026, 12)),
        *("yes", (8, 6), (8, 6)),
    ),
    # 21 in June 2025. In March 2028, 11 quarters have passed, and the last 12
    # hold three of 2025. In December 2027 they begin with January 2025.
    "2004_with_the_quarter_of_21": (
        *(date(2004, 6, 10), [], (quarters(2025, 3), quarters(2026, 3))),
        *(DISABILITY, (2028, 3), "yes", (6, 6), (6, 6)),
    ),
    "2004_a_year_before_the_12": (
        *(date(2004, 6, 10), [2024], (quarters(2025, 3), quarters(2026, 2))),
        *(DISABILITY, (2027, 12), "no", (5, 6), (9, 6)),
    ),
    "2_january_1996": (
        *(date(1996, 1, 2), years((2023, 2026)), THREE, DISABILITY),
        *((2026, 12), "yes", (19, 19), (19, 8)),
    ),
    "1_january_1996": (
        *(date(1996, 1, 1), years((2023, 2026)), THREE, DISABILITY),
        *((2026, 12), "no", (19, 20), (19, 9)),
    ),
    "currently_may_2026": (
        *(date(1990, 7, 1), [2025, 2026], (), CURRENTLY, (2026, 5)),
        *("yes", (6, 6), None),
    ),
    "currently_march_2026": (
        *(date(1990, 7, 1), [2025, 2026], (), CURRENTLY, (2026, 3)),
        *("no", (5, 6), None),
    ),
    "1964_with_40": (
        *(date(1964, 1, 2), years((2000, 2009)), (), FULLY, (2026, 5)),
        *("yes", (40, 40), None),
    ),
    "1964_with_39": (
        *(date(1964, 1, 2), years((2001, 2009)), (quarters(2000, 3),)),
        *(FULLY, (2026, 5), "no", (39, 40), None),
    ),
    # Exactly at an edge: the first of the 40 quarters is that of January
    # 2017, and 24 years lie between 2001 and 2026.
    "1980_from_the_first_of_the_40": (
        *(B1980, [2002, *years((2017, 2021))], (), DISABILITY, (2026, 12)),
        *("yes", (20, 20), (24, 24)),
    ),
    "1980_a_year_before_the_40": (
        *(B1980, [2002, *years((2016, 2020))], (quarters(2021, 3),)),
        *(DISABILITY, (2026, 12), "no", (19, 20), (27, 24)),
    ),
    "1980_fully_with_24": (
        *(B1980, years((2002, 2007)), (), FULLY, (2026, 12)),
        *("yes", (24, 24), None),
    ),
    "1980_fully_with_23": (
        *(B1980, years((2002, 2006)), (quarters(2007, 3),), FULLY),
        *((2026, 12), "no", (23, 24), None),
    ),
    # 21 on 31 December 2000, so 2001 counts as well.
    "1_january_1980_fully_with_24": (
        *(date(1980, 1, 1), years((2002, 2007)), (), FULLY, (2026, 12)),
        *("no", (24, 25), None),
    ),
    "2000_fully_with_6": (
        *(B2000, [2025], (quarters(2026, 2),), FULLY, (2026, 12)),
        *("yes", (6, 6), None),
    ),
    "2000_fully_with_5": (
        *(B2000, [2025], (quarters(2026, 1),), FULLY, (2026, 12)),
        *("no", (5, 6), None),
    ),
    # The 13 quarters begin with October 2023.
    "currently_with_one_quarter_of_2023": (
        *(date(1990, 7, 1), [2023, 2024], (quarters(2025, 1),)),
        *(CURRENTLY, (2026, 12), "yes", (6, 6), None),
    ),
    "currently_with_no_more_of_2023": (
        *(date(1990, 7, 1), [2023, 2024], (), CURRENTLY, (2026, 12)),
        *("no", (5, 6), None),
    ),
}


@pytest.mark.parametrize("name", CASES)
def test_the_law_by_hand(name):
    born, full, others, test, month, right, window, fully = CASES[name]
    month = month_index(*month)
    rows = career(born, month // 12, full, others=others)
    person = somebody(born)
    bounds = quarter_bounds(rows, AMOUNTS)
    assert quick_answer(bounds, person, test, month) == right
    asked = question(person, rows)
    assert asked.insured(7, test, month) is (right == "yes")
    assert asked.tally == {("count", test.value, right): 1}

    outcome = the_rule(person, rows, test, month)
    assert rule_says(outcome, test) == right
    decision = getattr(outcome.result, test.value)
    assert (decision.qc_count_lower, decision.required) == window
    if fully:
        assert decision.fully_qc_count_lower == fully[0]
        assert decision.fully_required == fully[1]


# --- What a row allows ---------------------------------------------------


@pytest.mark.parametrize(
    ("one", "bounds"),
    [
        (row(2007, 3500), (3, 3)),
        (row(2007, 3500, 0, 500), (3, 4)),
        (row(2007, 3000, 500), (3, 3)),
        (row(2007, 999), (0, 0)),
        (row(2007, 1000), (1, 1)),
        (row(2007, 0, 0, 999), (0, 0)),
        (row(2007, 90_000, 0, 90_000), (4, 4)),
        (row(2007), (0, 0)),
        (unknown(2007), (0, 4)),
        (row(1978, 250), (1, 1)),
        (unknown(1975), (0, 4)),
        (row(1975), (0, 0)),
        (row(1975, 2000), (0, 4)),
        (row(1975, 0, 0, 2000), (0, 4)),
        (row(1975, 14_099), (0, 4)),
        (row(1975, 14_100), (4, 4)),
        (row(1975, 14_000, 100), (4, 4)),
        (row(1975, 0, 399), (0, 4)),
        (row(1975, 0, 400), (4, 4)),
        (row(1951, 3600), (4, 4)),
        (row(1950, 3600), (0, 4)),
        (row(1950, 0, 400), (0, 4)),
        (row(1950), (0, 0)),
    ],
)
def test_the_fewest_and_the_most_quarters_of_a_row(one, bounds):
    assert quarter_bounds((one,), AMOUNTS) == {one.year: bounds}


def test_bounds_refuse_what_they_cannot_divide():
    refused("AMOUNT_MISSING", quarter_bounds, (row(2101, 1),), AMOUNTS)
    refused("AMOUNT_MISSING", quarter_bounds, (row(2101, 0, 0, 1),), AMOUNTS)
    assert quarter_bounds((row(2101),), AMOUNTS) == {2101: (0, 0)}
    assert quarter_bounds((unknown(2101),), AMOUNTS) == {2101: (0, 4)}
    assert quarter_bounds((row(1960, 1),), {}) == {1960: (0, 4)}
    refused("YEAR_TWICE", quarter_bounds, (row(2007), row(2007, 9)), AMOUNTS)
    for amount in (0, -1000, 1000.0, True):
        rows = (row(2007, 3500),)
        refused("BAD_AMOUNT", quarter_bounds, rows, {2007: amount})


def test_bounds_name_a_career_or_amounts_of_another_kind():
    for wrong in (None, [{"year": 2007, "wages": 3500}], [2007]):
        refused("NOT_A_CAREER", quarter_bounds, wrong, AMOUNTS)
    for wrong in (None, [(2007, 1000)]):
        refused("BAD_AMOUNT", quarter_bounds, (row(2007, 3500),), wrong)


def test_narrow_bounds_do_not_overflow():
    # 47 years of four quarters are 188, which an int8 can't hold.
    born, month = date(1960, 2, 2), month_index(2026, 12)
    bounds = dict.fromkeys(range(1960, 1980), (0, 0))
    bounds |= dict.fromkeys(range(1980, 2027), (4, 4))
    narrow = {
        np.int16(year): (np.int8(low), np.int8(high))
        for year, (low, high) in bounds.items()
    }
    for some in (bounds, narrow):
        assert quick_answer(some, somebody(born), FULLY, month) == "yes"


@pytest.mark.parametrize(
    "wrong",
    [
        (float("nan"), float("nan")),
        (4.0, 4.0),
        (4, 0),
        (0, 5),
        (-1, 0),
        (True, True),
        ("4", "4"),
        (4, 4, 4),
        4,
        None,
    ],
)
def test_bounds_are_two_whole_numbers_from_zero_to_four(wrong):
    person, month = somebody(B1980), month_index(2026, 12)
    bounds = dict.fromkeys(range(1980, 2027), (4, 4))
    assert quick_answer(bounds, person, FULLY, month) == "yes"
    bounds[1981] = wrong
    refused("BAD_BOUNDS", quick_answer, bounds, person, FULLY, month)


# --- Unknown years -------------------------------------------------------


@pytest.mark.parametrize(
    ("full", "right", "window"),
    [
        (years((2018, 2020), (2024, 2025)), "yes", (20, 32)),
        (years((2024, 2026)), "ask", (12, 24)),
        ([2026], "no", (4, 16)),
    ],
)
def test_unknown_years_count_none_and_four(full, right, window):
    rows = career(
        *(B1980, 2026, [*years((2002, 2007)), *full]),
        others=[unknown(year) for year in years((2021, 2023))],
    )
    person, month = somebody(B1980), month_index(2026, 12)
    bounds = quarter_bounds(rows, AMOUNTS)
    in_window = [bounds[year] for year in range(2017, 2027)]
    assert tuple(map(sum, zip(*in_window, strict=True))) == window
    assert quick_answer(bounds, person, DISABILITY, month) == right

    asked = question(person, rows)
    answer = asked.insured(7, DISABILITY, month)
    outcome = the_rule(person, rows, DISABILITY, month)
    if right == "ask":
        reason = "unknown_earnings_years_decide_status"
        assert answer == reason
        assert outcome.unsupported.reason.value == reason
        assert asked.tally == {("rule", "disability", reason): 1}
    else:
        assert answer is (right == "yes")
        assert rule_says(outcome, DISABILITY) == right


def test_sure_quarters_beside_a_possible_one_are_sure():
    # 19 to 20 or 20 to 21 of the last 40.
    person, month = somebody(B1980), month_index(2026, 12)
    past = years((2002, 2005), (2018, 2020))
    for sure, right in ((3, "ask"), (4, "yes")):
        others = (
            quarters(2021, sure),
            row(2022, 3 * AMOUNTS[2022], 0, AMOUNTS[2022]),
            quarters(2023, 1),
        )
        rows = career(B1980, 2026, past, others=others)
        bounds = quarter_bounds(rows, AMOUNTS)
        assert bounds[2022] == (3, 4)
        assert quick_answer(bounds, person, DISABILITY, month) == right
        says = rule_says(the_rule(person, rows, DISABILITY, month), DISABILITY)
        assert says == {"ask": "refused", "yes": "yes"}[right]


# --- Who always goes to the rule -----------------------------------------


@pytest.mark.parametrize(
    "more",
    [
        {
            "prior_disability_periods": (
                DisabilityPeriod(date(2010, 1, 1), date(2012, 3, 31)),
            )
        },
        {
            "prior_disability_periods_provenance": UNKNOWN,
            "prior_disability_periods_convention_id": None,
        },
        {
            "disability_onset": date(2020, 1, 1),
            "current_disability_period_provenance": UNKNOWN,
        },
        {"statutory_blindness": True},
        {"conditions": frozenset({CoverageCondition.RAILROAD_CREDITS})},
        {"alien_worker": True},
        {"ssn_never_assigned": True},
        {"ssn_assignment_date": date(2000, 1, 1)},
        {
            "sspa211_applies": None,
            "sspa211_provenance": UNKNOWN,
            "sspa211_convention_id": None,
        },
        {"sspa211_applies": True},
        {"rib_entitlement_month": date(2025, 6, 1)},
        {"dib_entitlement_month": date(2020, 6, 1)},
        {"death_date": date(2026, 12, 5)},
    ],
)
def test_a_person_who_says_more_is_asked(more):
    born = date(1963, 5, 5)
    bounds = dict.fromkeys(range(1963, 2027), (4, 4))
    plain, month = somebody(born), month_index(2026, 12)
    person = replace(plain, **more)
    for test in (FULLY, CURRENTLY, DISABILITY):
        assert quick_answer(bounds, plain, test, month) == "yes"
        assert quick_answer(bounds, person, test, month) == "ask"


def test_births_before_1937_are_asked():
    bounds = dict.fromkeys(range(1936, 2027), (4, 4))
    month = month_index(2026, 12)
    before, after = somebody(date(1936, 12, 31)), somebody(date(1937, 1, 1))
    assert quick_answer(bounds, before, FULLY, month) == "ask"
    del bounds[1936]
    assert quick_answer(bounds, before, FULLY, month) == "ask"
    assert quick_answer(bounds, after, FULLY, month) == "yes"


def test_a_month_before_1937_has_no_rows_and_is_asked():
    # Nobody has a row before 1937, so the career is empty.
    born, month = date(1930, 5, 5), month_index(1936, 5)
    assert quick_answer({}, somebody(born), FULLY, month) == "ask"
    answer = question(somebody(born), ()).insured(7, FULLY, month)
    assert answer == "entitlement_before_1968_unsupported"


def test_unknown_years_before_1951_may_count_by_their_dollars():
    # Wages before 1951 can count by 400 dollars a quarter, so even the most
    # quarters don't say no, and the rule refuses.
    born, month = date(1940, 2, 2), month_index(2026, 12)
    person = somebody(born)
    rows = career(born, 2026, years((2000, 2005)), others=[unknown(1948)])
    bounds = quarter_bounds(rows, AMOUNTS)
    assert quick_answer(bounds, person, FULLY, month) == "ask"
    asked = question(person, rows)
    assert asked.insured(7, FULLY, month) == "simplified_pre1951_unsupported"
    assert asked.insured(7, CURRENTLY, month) is False
    rows = career(born, 2026, years((2000, 2009)), others=[unknown(1948)])
    assert question(person, rows).insured(7, FULLY, month) is True


def test_full_years_before_1978_that_the_rule_does_not_know():
    # The rule takes the last year's quarters, and those of a year of birth
    # after March, as unknown if that year is before 1978.
    born = date(1950, 5, 5)
    rows = career(
        born, 1977, others=[row(1976, 2_000, 400), row(1977, 1, 400)]
    )
    bounds = quarter_bounds(rows, AMOUNTS)
    month = month_index(1977, 12)
    person = somebody(born)
    assert quick_answer(bounds, person, FULLY, month) == "ask"
    assert rule_says(the_rule(person, rows, FULLY, month), FULLY) == "refused"

    born, month = date(1955, 5, 5), month_index(1984, 12)
    person = somebody(born)
    full = [row(1955, 0, 400), quarters(1980, 3)]
    rows = career(born, 1984, others=full)
    bounds = quarter_bounds(rows, AMOUNTS)
    assert quick_answer(bounds, person, FULLY, month) == "ask"
    assert rule_says(the_rule(person, rows, FULLY, month), FULLY) == "refused"


def test_a_worker_of_unknown_right_to_work_is_refused_and_never_true():
    born, month = date(1964, 1, 2), month_index(2026, 5)
    rows = career(born, 2026, years((1983, 2022)))
    asked = question(somebody(born, work=False), rows)
    answer = asked.insured(7, FULLY, month)
    assert answer == "sspa211_applicability_unknown"
    assert answer is not True
    assert question(somebody(born), rows).insured(7, FULLY, month) is True


# --- The rule's person ---------------------------------------------------


def test_the_person_without_a_period():
    person = somebody(date(1980, 5, 5), sex="male")
    assert person == Person(
        birth_date=date(1980, 5, 5),
        sex=Sex.MALE,
        prior_disability_periods_provenance=FILLED,
        prior_disability_periods_convention_id="no_earlier_period_known",
        sspa211_applies=False,
        sspa211_provenance=FILLED,
        sspa211_convention_id="everybody_may_work",
    )
    unsure = somebody(date(1980, 5, 5), work=False)
    assert unsure.sspa211_applies is None
    assert unsure.sspa211_provenance is UNKNOWN
    assert unsure.sspa211_convention_id is None


def test_a_recovered_person_has_the_period_to_two_months_later():
    person = somebody(
        B1980,
        (month_index(2030, 1), month_index(2032, 12)),
        (month_index(2021, 10), month_index(2027, 4)),
    )
    assert person.prior_disability_periods == (
        DisabilityPeriod(date(2021, 10, 1), date(2027, 6, 30)),
        DisabilityPeriod(date(2030, 1, 1), date(2033, 2, 28)),
    )
    assert person.prior_disability_periods_provenance is FILLED
    assert (
        person.prior_disability_periods_convention_id
        == "began_five_months_before_award"
    )


def test_a_period_ends_before_full_retirement_age():
    # Born in May 1965: 67 in May 2032, so April is the last month at most.
    born = date(1965, 5, 5)
    for ceased, last in (
        ((2032, 1), date(2032, 3, 31)),
        ((2032, 2), date(2032, 4, 30)),
        ((2032, 3), date(2032, 4, 30)),
        ((2032, 4), date(2032, 4, 30)),
    ):
        span = (month_index(2028, 1), month_index(*ceased))
        (period,) = somebody(born, span).prior_disability_periods
        assert period.end == last


def test_the_person_refuses_what_is_not_stated_or_not_a_period():
    born, table = date(1980, 5, 5), periods()
    for blind in (False, None, "yes"):
        refused(
            *("BLINDNESS_NOT_STATED", person_for_rule, home(born), table),
            everybody_may_work=True,
            nobody_is_blind=blind,
        )
    stated = {"everybody_may_work": True, "nobody_is_blind": True}

    def wrong(code, row=None, table=table, **more):
        row = row or home(born)
        refused(code, person_for_rule, row, table, **(stated | more))

    wrong("RIGHT_TO_WORK_NOT_STATED", everybody_may_work=None)
    wrong("NOT_A_DATE", row=home(SimpleNamespace(year=2001, month=2, day=29)))
    wrong("BAD_WORD", row=home(born, sex="unknown"))
    one = periods((24_250, 24_260))
    wrong("NOT_A_RECOVERY", table=one.assign(ended=""))
    wrong("NOT_A_RECOVERY", table=periods((24_250, None)))
    wrong("WRONG_COLUMNS", table=one.drop(columns="ended"))
    wrong("NOT_A_PERIOD", table=periods((24_260, 24_259)))
    wrong("NOT_A_PERIOD", table=periods((12 * 1979, 24_259)))
    two = periods((24_250, 24_260), (24_300, 24_310))
    wrong("ANOTHER_PERSON", table=two.assign(person_id=[7, 8]))
    other = SimpleNamespace(**vars(home(born)), person_id=8)
    wrong("ANOTHER_PERSON", row=other, table=one)
    # A table of another kind says nothing about periods, even without rows.
    wrong("WRONG_COLUMNS", table=empty_rows("events"))
    wrong("WRONG_COLUMNS", table=pd.DataFrame())
    # The new disability begins before the old period is over.
    wrong("NOT_A_PERIOD", table=periods((24_250, 24_260), (24_262, 24_300)))
    assert somebody(born, (24_250, 24_260), (24_263, 24_300))


def test_the_row_and_the_periods_name_what_they_lack():
    born = date(1980, 5, 5)
    stated = {"everybody_may_work": True, "nobody_is_blind": True}
    for wrong in (None, []):
        refused("NOT_A_TABLE", person_for_rule, home(born), wrong, **stated)
    for name in vars(home(born)):
        less = vars(home(born)).copy()
        del less[name]
        less = SimpleNamespace(**less)
        refused("WRONG_COLUMNS", person_for_rule, less, periods(), **stated)


@pytest.mark.parametrize(
    ("wrong", "code"),
    [
        (7.0, "NOT_A_WHOLE_NUMBER"),
        (True, "NOT_A_WHOLE_NUMBER"),
        ("7", "NOT_A_WHOLE_NUMBER"),
        (None, "NOT_A_WHOLE_NUMBER"),
        (float("nan"), "NOT_A_WHOLE_NUMBER"),
        (-7, "NOT_A_PERSON"),
    ],
)
def test_the_id_of_a_row_is_checked_with_and_without_a_period(wrong, code):
    # 7.0 and True once passed for the 7 and the 1 of the periods.
    stated = {"everybody_may_work": True, "nobody_is_blind": True}
    born = SimpleNamespace(**vars(home(B1980)), person_id=wrong)
    one = periods((24_250, 24_260))
    for table in (periods(), one, one.assign(person_id=1)):
        refused(code, person_for_rule, born, table, **stated)
    below = one.assign(person_id=-7)
    refused("NOT_A_PERSON", person_for_rule, home(B1980), below, **stated)
    right = SimpleNamespace(**vars(home(B1980)), person_id=np.int64(7))
    assert person_for_rule(right, one, **stated).prior_disability_periods


# --- Recovered people ----------------------------------------------------

SPAN = (month_index(2021, 10), month_index(2027, 4))


def test_a_recovered_person_goes_to_the_rule_with_the_period():
    rows = career(B1980, 2030, years((2012, 2021)))
    person, plain = somebody(B1980, SPAN), somebody(B1980)
    december = month_index(2030, 12)
    bounds = quarter_bounds(rows, AMOUNTS)
    assert quick_answer(bounds, person, DISABILITY, december) == "ask"
    assert quick_answer(bounds, plain, DISABILITY, december) == "no"
    asked = question(person, rows)
    assert asked.insured(7, DISABILITY, december) is True
    assert asked.tally == {("rule", "disability", "yes"): 1}
    decision = the_rule(person, rows, DISABILITY, december).result.disability
    assert (decision.qc_count_lower, decision.required) == (26, 20)


def test_the_months_of_the_period_and_before_it():
    rows = career(B1980, 2030, years((2012, 2021)))
    asked = question(somebody(B1980, SPAN), rows)
    for month in ((2021, 10), (2024, 1), (2027, 4), (2027, 6)):
        answer = asked.insured(7, DISABILITY, month_index(*month))
        assert answer == "earlier_period_not_over"
    assert asked.insured(7, DISABILITY, month_index(2027, 7)) is True
    assert asked.tally == {
        ("neither", "disability", "earlier_period_not_over"): 4,
        ("rule", "disability", "yes"): 1,
    }
    # A period that begins later is left out, so the count answers.
    assert asked.insured(7, DISABILITY, month_index(2021, 9)) is True
    assert asked.tally["count", "disability", "yes"] == 1


def test_a_career_that_cannot_have_supported_the_period():
    # An earlier period without the pay for it: the rule's own refusal.
    december = month_index(2030, 12)
    rows = career(B1980, 2030, years((2028, 2030)))
    person = somebody(B1980, SPAN)
    answer = question(person, rows).insured(7, DISABILITY, december)
    outcome = the_rule(person, rows, DISABILITY, december)
    assert answer == outcome.unsupported.reason.value
    assert answer == "disability_boundary_assignments_unsupported"

    # Unknown years later on can give the rule another reason.
    others = [unknown(year) for year in years((2022, 2030))]
    rows = career(B1980, 2030, others=others)
    answer = question(person, rows).insured(7, DISABILITY, december)
    assert answer == "unknown_earnings_years_decide_status"

    # A period on record that still runs: here the rule raises.
    disabled = replace(
        somebody(B1980),
        disability_onset=date(2029, 1, 1),
        current_disability_period_established=True,
        current_disability_period_provenance=EarningsProvenance.OBSERVED,
    )
    rows = career(B1980, 2030)
    with pytest.raises(InvalidFamilyInput):
        the_rule(disabled, rows, DISABILITY, december)
    asked = question(disabled, rows)
    answer = asked.insured(7, DISABILITY, december)
    assert answer == "career_contradicts_period"
    # A person whose facts don't fit the month is an error, not an answer.
    with pytest.raises(InvalidFamilyInput, match="onset follows"):
        asked.insured(7, DISABILITY, month_index(2028, 12))


def test_a_new_person_after_a_recovery_counts_at_once():
    rows = career(B1980, 2030, years((2012, 2021)))
    persons = {7: somebody(B1980)}
    asked = InsuredQuestion(Book({7: rows}), persons, AMOUNTS)
    december = month_index(2030, 12)
    assert asked.insured(7, DISABILITY, december) is False
    persons[7] = somebody(B1980, SPAN)
    assert asked.insured(7, DISABILITY, december) is True


# Born on 10 June 1995: 21 in the second quarter of 2016, 31 in that of 2026.
YOUNG = date(1995, 6, 10)
EARLY = (month_index(2021, 7), month_index(2023, 4))


@pytest.mark.parametrize(
    ("born", "span", "others", "special"),
    [
        # 21 quarters since July 2016, 12 with coverage, 10 needed.
        (YOUNG, EARLY, [quarters(y, 4) for y in (2018, 2019, 2020)], True),
        # 20 of the last 40 as well.
        (
            *(YOUNG, EARLY),
            *([quarters(y, 4) for y in range(2016, 2021)], False),
        ),
        # 12 to 20: whether 20 of 40 was open isn't known.
        (
            *(YOUNG, EARLY),
            [
                *(quarters(y, 4) for y in (2018, 2019, 2020)),
                *(unknown(2016), unknown(2017)),
            ],
            None,
        ),
        # 8 to 12: whether the younger way was open isn't known.
        (
            *(YOUNG, EARLY),
            [quarters(2018, 4), quarters(2019, 4), unknown(2020)],
            None,
        ),
        # Began in the quarter of 31: only 20 of 40 was open.
        (
            *(YOUNG, (month_index(2026, 4), month_index(2028, 1))),
            *([quarters(y, 4) for y in range(2018, 2023)], False),
        ),
    ],
)
def test_the_way_by_which_an_early_period_began(born, span, others, special):
    # Asked in December 2030, after 31, where 20 of 40 are out of reach.
    rows = career(born, 2030, others=others)
    person = somebody(born, span)
    asked = question(person, rows)
    answer = asked.insured(7, DISABILITY, month_index(2030, 12))
    if special is None:
        assert answer == "period_rule_unknown"
        return
    (period,) = person.prior_disability_periods
    right = replace(
        person,
        prior_disability_periods=(replace(period, special_insured=special),),
    )
    outcome = the_rule(right, rows, DISABILITY, month_index(2030, 12))
    assert outcome.supported
    assert answer is outcome.result.disability.insured


def test_the_younger_way_began_no_period_after_31():
    # In April 2028 only 18 of the last 40 quarters count. 26 of the 48 since
    # 21 are more than half, but at 32 that's no way any more. In December 2030
    # it's 8 of 40, or 16 without the quarters of the period.
    rows = career(YOUNG, 2030, years((2016, 2022)))
    span = (month_index(2028, 4), month_index(2030, 1))
    asked = question(somebody(YOUNG, span), rows)
    assert asked.insured(7, DISABILITY, month_index(2030, 12)) is False
    assert asked.tally == {("rule", "disability", "no"): 1}


def test_an_earlier_period_without_20_of_40_is_taken_as_it_stands():
    # 18 of 40 in April 2020, so only a blind person could have had it. The
    # rule allows for that. In December 2028 the 40 quarters outside the period
    # reach back to April 2012 and hold 25. With the period's own it's 8.
    rows = career(
        *(B1985, 2028, [*years((2012, 2015)), 2027, 2028]),
        others=(quarters(2016, 2),),
    )
    start, month = month_index(2020, 4), month_index(2028, 12)
    plain, person = somebody(B1985), somebody(B1985, (start, 12 * 2027))
    assert question(plain, rows).insured(7, DISABILITY, start) is False
    assert question(plain, rows).insured(7, DISABILITY, month) is False
    assert question(person, rows).insured(7, DISABILITY, month) is True
    decision = the_rule(person, rows, DISABILITY, month).result.disability
    assert (decision.qc_count_lower, decision.required) == (25, 20)


def test_a_second_early_period_after_one_by_the_younger_way():
    # The first period can leave the 40 quarters, so they may reach further
    # back than the count does. Only sure 20 of 40 tell the second one's way.
    second = (month_index(2025, 10), month_index(2027, 4))
    person, month = somebody(YOUNG, EARLY, second), month_index(2029, 12)
    for more, answer in (
        ([], "period_rule_unknown"),  # 12 in the 40 quarters to October 2025
        ([2024], "period_rule_unknown"),  # 16
        ([2024, 2025], True),  # 20
    ):
        rows = career(YOUNG, 2029, [2018, 2019, 2020, *more, 2028, 2029])
        assert question(person, rows).insured(7, DISABILITY, month) == answer


def test_the_younger_way_serves_again_after_31():
    # 20 CFR 404.130(d): after an early period by the younger way, half of the
    # quarters since 21 insure again. 19 of 37 outside the period, 18 needed.
    others = [quarters(y, 4) for y in (2018, 2019, 2020, 2026)]
    others.append(quarters(2025, 3))
    rows = career(YOUNG, 2027, others=others)
    person = somebody(YOUNG, EARLY)
    month = month_index(2027, 3)
    outcome = the_rule(person, rows, DISABILITY, month)
    flagged = replace(
        person,
        prior_disability_periods=(
            replace(person.prior_disability_periods[0], special_insured=True),
        ),
    )
    right = rule_says(the_rule(flagged, rows, DISABILITY, month), DISABILITY)
    assert right == "yes"
    assert rule_says(outcome, DISABILITY) != "yes"
    assert question(person, rows).insured(7, DISABILITY, month) is True


# --- The object ----------------------------------------------------------


def test_the_question_refuses_by_name():
    rows = career(B1980, 2030, years((2012, 2021)))
    asked = question(somebody(B1980), rows)
    month = month_index(2030, 12)
    refused("PERSON_NOT_LISTED", asked.insured, 8, FULLY, month)
    refused("NOT_A_TEST", asked.insured, 7, InsuredTest.ALL, month)
    refused("NOT_A_TEST", asked.insured, 7, "fully", month)
    refused("YEAR_MISSING", asked.insured, 7, FULLY, month + 1)
    refused("NOT_A_WHOLE_NUMBER", asked.insured, 7, FULLY, date(2030, 12, 1))
    refused("NOT_A_MONTH", asked.insured, 7, FULLY, month_index(1980, 4))
    assert asked.insured(7, FULLY, month_index(1980, 5)) is False
    holed = question(somebody(B1980), [r for r in rows if r.year != 2009])
    refused("YEAR_MISSING", holed.insured, 7, FULLY, month)
    bounds = quarter_bounds(rows, AMOUNTS)
    refused(
        *("NOT_A_TEST", quick_answer, bounds, somebody(B1980)),
        *(InsuredTest.ALL, month),
    )
    early = {1979: (4, 4)} | bounds
    refused(
        *("ROW_BEFORE_BIRTH", quick_answer, early, somebody(B1980)),
        *(FULLY, month),
    )
    # A missing year is named, too, where the rule has to be asked anyway.
    del bounds[2009]
    unsure = somebody(B1980, work=False)
    refused("YEAR_MISSING", quick_answer, bounds, unsure, FULLY, month)


@pytest.mark.parametrize(
    "wrong",
    [
        *({2020: 1400}, {2028: 1960}, {2028: 2000.0}, {2028: True}),
        *({2020.0: 1410}, {2028: np.timedelta64(2030, "D")}),
    ],
)
def test_the_question_refuses_amounts_that_the_rule_would(wrong):
    book = Book({7: career(B1980, 2030)})
    persons = {7: somebody(B1980)}
    refused("BAD_AMOUNT", InsuredQuestion, book, persons, wrong)
    for wrong in (None, list(AMOUNTS.items())):
        refused("BAD_AMOUNT", InsuredQuestion, book, persons, wrong)


@pytest.mark.parametrize(
    ("wrong", "code"),
    [
        (True, "NOT_A_WHOLE_NUMBER"),
        (7.0, "NOT_A_WHOLE_NUMBER"),
        ("7", "NOT_A_WHOLE_NUMBER"),
        (None, "NOT_A_WHOLE_NUMBER"),
        (-7, "NOT_A_PERSON"),
    ],
)
def test_the_ids_of_the_persons_are_checked(wrong, code):
    # True and 7.0 once passed for 1 and 7, because Python finds them equal.
    persons = {np.int64(5): somebody(B1980)}
    assert InsuredQuestion(Book({}), persons, AMOUNTS)
    persons[wrong] = somebody(B1980)
    refused(code, InsuredQuestion, Book({}), persons, AMOUNTS)


def test_the_question_names_careers_and_persons_of_another_kind():
    persons = {7: somebody(B1980)}
    for wrong in (None, {7: career(B1980, 2030)}):
        refused("NOT_A_CAREER", InsuredQuestion, wrong, persons, AMOUNTS)
    for wrong in (None, [somebody(B1980)]):
        refused("NOT_A_PERSON", InsuredQuestion, Book({}), wrong, AMOUNTS)
    table = roster({7: (B1980, "female", 1.0, False)})
    for some in (table, table.iloc[:0]):
        refused("NOT_A_QUESTION", insured_counts, None, some, DISABILITY)
    for some in ([7], []):
        refused("NOT_A_QUESTION", missed_in, None, some, 2030)


def test_an_id_below_zero_is_refused_even_if_the_count_could_answer():
    rows, persons = career(B1980, 2030, years((2002, 2030))), {}
    asked = InsuredQuestion(Book({-1: rows}), persons, AMOUNTS)
    persons[-1] = somebody(B1980)
    month = month_index(2030, 12)
    refused("NOT_A_PERSON", asked.insured, -1, FULLY, month)
    refused("NOT_A_PERSON", missed_in, asked, [-1], 2030)
    assert not asked.tally


def test_a_person_of_another_kind_is_named():
    rows = career(B1980, 2030)
    month = month_index(2030, 12)
    bounds = quarter_bounds(rows, AMOUNTS)
    for wrong in (None, home(B1980)):
        refused("NOT_A_PERSON", quick_answer, bounds, wrong, FULLY, month)
        refused("NOT_A_PERSON", question(wrong, rows).insured, 7, FULLY, month)
    refused("BAD_BOUNDS", quick_answer, None, somebody(B1980), FULLY, month)


class Changing(Mapping):
    """Amounts that cost 10 dollars from the fourth reading on."""

    readings = 0

    def __iter__(self):
        self.readings += 1
        return iter(AMOUNTS)

    def __len__(self):
        return len(AMOUNTS)

    def __getitem__(self, year):
        return AMOUNTS[year] if self.readings < 4 else 10


def test_the_amounts_are_those_that_were_checked():
    # 50 dollars a year are no quarter, but five of 10 dollars each.
    rows = [row(y, 50 if y > 2000 else 0) for y in range(1980, 2031)]
    persons = {7: somebody(B1980)}
    month = month_index(2030, 12)
    asked = InsuredQuestion(Book({7: tuple(rows)}), persons, Changing())
    assert asked.insured(7, CURRENTLY, month) is False
    amounts = dict(AMOUNTS)
    asked = InsuredQuestion(Book({7: tuple(rows)}), persons, amounts)
    amounts.update(dict.fromkeys(amounts, 10))
    assert asked.insured(7, CURRENTLY, month) is False


def test_the_rule_is_asked_about_the_career_that_was_counted():
    # 12 to 24 of the last 40 at first, then 40, which the rule would affirm.
    past = years((2002, 2007), (2024, 2026))
    hidden = [unknown(year) for year in (2021, 2022, 2023)]
    careers = [
        career(B1980, 2026, past, others=hidden),
        career(B1980, 2026, years((2002, 2026))),
    ]
    turns = SimpleNamespace(career=lambda *_: careers.pop(0))
    asked = InsuredQuestion(turns, {7: somebody(B1980)}, AMOUNTS)
    month = month_index(2026, 12)
    text = refused("CAREER_CHANGED", asked.insured, 7, DISABILITY, month)
    assert "7" not in text


@pytest.mark.parametrize("year", [1979, 1981])
def test_a_row_more_or_less_is_another_career(year):
    # A row before the birth, or none for 1981, only at the second look.
    first = career(B1980, 2026, others=[unknown(2025), unknown(2026)])
    second = {one.year: one for one in first}
    if second.pop(year, None) is None:
        second[year] = row(year)
    turns = iter([first, tuple(second.values()), first, first[::-1]])
    book = SimpleNamespace(career=lambda *_: next(turns))
    asked = InsuredQuestion(book, {7: somebody(B1980)}, AMOUNTS)
    month = month_index(2026, 12)
    refused("CAREER_CHANGED", asked.insured, 7, CURRENTLY, month)
    # Another order of the same rows is the same career.
    answer = asked.insured(7, CURRENTLY, month)
    assert answer == "unknown_earnings_years_decide_status"


def test_a_career_may_be_a_one_time_iterator():
    rows = career(B1980, 2026, others=[unknown(2025), unknown(2026)])
    book = SimpleNamespace(career=lambda *_: iter(rows))
    asked = InsuredQuestion(book, {7: somebody(B1980)}, AMOUNTS)
    answer = asked.insured(7, CURRENTLY, month_index(2026, 12))
    assert answer == "unknown_earnings_years_decide_status"


def test_a_career_that_was_refused_for_a_hole_can_be_mended():
    rows = career(B1980, 2030, years((2002, 2030)))
    book = Book({7: tuple(one for one in rows if one.year != 2009)})
    asked = InsuredQuestion(book, {7: somebody(B1980)}, AMOUNTS)
    refused("YEAR_MISSING", asked.insured, 7, FULLY, month_index(2030, 12))
    book.careers[7] = rows
    assert asked.insured(7, FULLY, month_index(2029, 12)) is True


def test_closed_years_are_kept_and_the_new_one_is_added():
    rows = career(B1980, 2030, years((2012, 2021)))
    book = Book({7: rows})
    asked = InsuredQuestion(book, {7: somebody(B1980)}, AMOUNTS)
    for month in ((2028, 12), (2029, 1), (2029, 12), (2030, 12)):
        month = month_index(*month)
        right = the_rule(somebody(B1980), rows, FULLY, month)
        assert asked.insured(7, FULLY, month) is right.result.fully.insured
    assert {through for _, through in book.asked} == {2028, 2029, 2030}
    # A closed year is looked up no more.
    before = len(book.asked)
    assert asked.insured(7, FULLY, month_index(2028, 12)) is True
    assert len(book.asked) == before


def test_the_year_of_the_month_may_still_change():
    book = Book({7: career(B1980, 2030, [2029])})
    asked = InsuredQuestion(book, {7: somebody(B1980)}, AMOUNTS)
    month = month_index(2030, 12)
    assert asked.insured(7, CURRENTLY, month) is False
    book.careers[7] = career(B1980, 2030, [2029, 2030])
    assert asked.insured(7, CURRENTLY, month) is True


# --- Counts and those whom December misses -------------------------------


def roster(people):
    """A roster with the groups that the counts read."""
    table = pd.DataFrame(
        [
            {
                "person_id": number,
                "year": 2026,
                "birth_year": born.year,
                "birth_month": born.month,
                "birth_day": born.day,
                "birth_date_drawn": True,
                "age": 2026 - born.year,
                "sex": sex,
                "weight": weight,
                "household_id": number,
                "entry_kind": "incumbent",
                "source_person_id": None,
                "source_year": None,
                "support_clone_index": None,
                "di_entitled": entitled,
                "di_award_year": 2020 if entitled else None,
                "di_award_age": None,
                "di_recovery_year": None,
                "di_conversion_year": None,
                "di_converted": False,
                "di_event": "continuing" if entitled else "none",
            }
            for number, (born, sex, weight, entitled) in people.items()
        ]
    )
    whole = [
        *("source_year", "support_clone_index", "di_award_year"),
        *("di_award_age", "di_recovery_year", "di_conversion_year"),
    ]
    return table.astype(dict.fromkeys(whole, "Int64"))


def test_the_counts_hold_everybody_who_is_not_entitled():
    people = {
        1: (B1980, "female", 1.5, False),
        2: (B1980, "female", 2.0, False),
        3: (B1980, "female", 4.0, False),
        4: (B1980, "male", 8.0, False),
        5: (B1980, "female", 16.0, True),
        6: (B2000, "female", 32.0, False),
        7: (B1980, "female", 64.0, False),
    }
    past = years((2002, 2007))
    lives = {
        1: career(B1980, 2026, [*past, *years((2018, 2026))]),
        2: career(B1980, 2026, past),
        3: career(
            *(B1980, 2026, [*past, 2025, 2026, 2024]),
            others=[unknown(y) for y in (2021, 2022, 2023)],
        ),
        # 20 of 40 in December, but 19 in September.
        4: career(B1980, 2026, [*past, *years((2022, 2026))]),
        6: career(B2000, 2026, years((2024, 2026))),
        7: career(B1980, 2026, [*past, *years((2017, 2026))]),
    }
    persons = {
        number: somebody(born, sex=sex)
        for number, (born, sex, _, _) in people.items()
    }
    asked = InsuredQuestion(Book(lives), persons, AMOUNTS)
    table = roster(people)
    counts = insured_counts(asked, table, DISABILITY)
    assert list(counts.itertuples(index=False, name=None)) == [
        (2026, "female", 26, "yes", 1, 32.0),
        (2026, "female", 46, "no", 1, 2.0),
        (2026, "female", 46, "refused", 1, 4.0),
        (2026, "female", 46, "yes", 2, 65.5),
        (2026, "male", 46, "yes", 1, 8.0),
    ]
    assert counts["people"].sum() == 6
    kinds = ["int64", "object", "int64", "object", "int64", "float64"]
    assert list(map(str, counts.dtypes)) == kinds

    # Another order and one label for all rows change nothing.
    mixed = table.iloc[::-1].set_index(pd.Index([5] * 7))
    pd.testing.assert_frame_equal(
        insured_counts(asked, mixed, DISABILITY), counts
    )

    empty = insured_counts(asked, table.iloc[:0], DISABILITY)
    assert len(empty) == 0
    assert list(map(str, empty.dtypes)) == kinds
    core = table.drop(columns=[c for c in table if c.startswith("di_")])
    refused("GROUP_MISSING", insured_counts, asked, core, DISABILITY)
    mixed = table.assign(year=[2025, *[2026] * 6])
    refused("WRONG_YEAR", insured_counts, asked, mixed, DISABILITY)
    refused("NOT_A_TEST", insured_counts, asked, table, InsuredTest.ALL)


def test_the_counts_refuse_a_roster_of_other_people():
    # The roster's age and sex, but the listed person's answer: a man of 36
    # once stood in the row of the women of 46.
    lives = {
        1: career(B1980, 2026),
        2: career(date(1990, 1, 5), 2026, [2025, 2026]),
    }
    persons = {1: somebody(B1980), 2: somebody(date(1990, 1, 5), sex="male")}
    asked = InsuredQuestion(Book(lives), persons, AMOUNTS)
    for born, sex in ((B1980, "male"), (date(1990, 1, 5), "female")):
        table = roster(
            {1: (B1980, "female", 1.0, False), 2: (born, sex, 1.0, False)}
        )
        text = refused(
            "ANOTHER_PERSON", insured_counts, asked, table, CURRENTLY
        )
        assert "1 row(s)" in text
    # A person who says nothing about sex contradicts neither.
    persons[2] = replace(persons[2], sex=None)
    counts = insured_counts(asked, table, CURRENTLY)
    assert counts["answer"].to_list() == ["yes", "no"]
    refused("NOT_A_TABLE", insured_counts, asked, None, CURRENTLY)


def test_who_is_missed_by_december():
    rows = career(
        *(B1980, 2027, [2002, 2003, *years((2020, 2023)), 2027]),
        others=(quarters(2024, 3),),
    )
    sure = career(B1980, 2027, years((2000, 2027)))
    never = career(B1980, 2027)
    july = career(  # 18 of 40, then 19 in January and 20 in April
        *(B1980, 2027, [2002, 2003, *years((2020, 2023)), 2027]),
        others=(quarters(2024, 2),),
    )
    unsure = career(
        *(B1980, 2027, [2002, 2003, *years((2020, 2023))]),
        others=(unknown(2024), unknown(2025), unknown(2027)),
    )
    lives = {7: rows, 8: sure, 9: never, 10: july, 11: unsure}
    persons = dict.fromkeys(lives, somebody(B1980))
    asked = InsuredQuestion(Book(lives), persons, AMOUNTS)
    assert asked.insured(7, DISABILITY, month_index(2026, 12)) is False
    assert asked.insured(7, DISABILITY, 24_324) is True
    missed = missed_in(asked, [10, 9, 8, 11, 7], 2027)
    assert list(missed.itertuples(index=False, name=None)) == [
        (7, 24_324),
        (10, 24_327),
    ]
    assert list(map(str, missed.dtypes)) == ["int64", "int64"]
    nobody = missed_in(asked, [], 2027)
    assert list(map(str, nobody.dtypes)) == ["int64", "int64"]
    refused("REPEATED_PERSON", missed_in, asked, [7, 7], 2027)
    refused("NOT_A_LIST", missed_in, asked, None, 2027)


def test_somebody_born_in_the_year_is_not_missed_by_december():
    # There's no December before the birth, and no six quarters by October.
    lives, persons = {}, {}
    for number, born in ((7, date(2027, 1, 1)), (8, date(2027, 12, 31))):
        lives[number] = career(born, 2027, [2027])
        persons[number] = somebody(born)
    asked = InsuredQuestion(Book(lives), persons, AMOUNTS)
    assert len(missed_in(asked, [7, 8], 2027)) == 0
    # Whoever is born later than the year isn't there yet.
    refused("NOT_A_MONTH", missed_in, asked, [7], 2026)


def test_a_refusal_is_neither_missed_by_december_nor_insured_later():
    # 8's period runs to June 2027. Of 9 nobody knows the pay of 2027.
    lives = {
        8: career(B1980, 2027, years((2012, 2021))),
        9: career(
            *(B1980, 2027, [2002, 2003, *years((2020, 2023))]),
            others=(quarters(2024, 3), unknown(2027)),
        ),
    }
    persons = {8: somebody(B1980, SPAN), 9: somebody(B1980)}
    asked = InsuredQuestion(Book(lives), persons, AMOUNTS)
    unknown_pay = "unknown_earnings_years_decide_status"
    for month, answers in (
        ((2026, 12), ["earlier_period_not_over", False]),
        ((2027, 7), [True, unknown_pay]),
    ):
        month = month_index(*month)
        found = [asked.insured(one, DISABILITY, month) for one in (8, 9)]
        assert found == answers
    assert len(missed_in(asked, [8, 9], 2027)) == 0


# --- Drawn careers against the full rule ---------------------------------


def drawn(rng, *, clean=False):
    """A birth date, a career with gaps, a test and a month."""
    born = date(rng.randint(1937, 2008), rng.randint(1, 12), 1)
    born = born.replace(day=rng.choice((1, 1, 2, rng.randint(3, 28))))
    first = max(2024, born.year + 18)
    month = month_index(rng.randint(first, first + 25), rng.randint(1, 12))
    share = rng.choice((0.2, 0.5, 0.8, 0.95))
    muddle = 0 if clean else rng.choice((0.05, 0.2, 0.4))
    rows, works = [], False
    for year in range(born.year, month // 12 + 1):
        if rng.random() < 0.3:
            works = rng.random() < share
        amount = AMOUNTS.get(year, 200)
        wages = sei = unresolved = 0
        if works and year >= born.year + 15 and not (clean and year < 1978):
            wages = rng.choice((rng.randint(0, 5 * amount), 9 * amount))
            sei = rng.choice((0, 0, 0, 400, amount))
            wages = rng.choice((wages, wages, 20_000))
        if rng.random() < muddle / 2:
            unresolved = rng.randint(1, 3 * amount)
        hidden = rng.random() < muddle
        rows.append(
            unknown(year) if hidden else row(year, wages, sei, unresolved)
        )
    test = rng.choice((FULLY, CURRENTLY, DISABILITY, DISABILITY))
    return born, tuple(rows), test, month


def test_two_thousand_drawn_careers_equal_the_rule(capsys):
    rng = random.Random(20261225)
    seen = Counter()
    for number in range(2000):
        born, rows, test, month = drawn(rng, clean=number % 2 == 0)
        person = somebody(born)
        bounds = quarter_bounds(rows, AMOUNTS)
        quick = quick_answer(bounds, person, test, month)
        rule = rule_says(the_rule(person, rows, test, month), test)
        assert quick in ("ask", rule), (born, test, month, rows)
        if number % 2 == 0:
            assert quick != "ask", (born, test, month, rows)
        seen[quick, rule] += 1
    with capsys.disabled():
        asked = sum(n for (quick, _), n in seen.items() if quick == "ask")
        print(f"\n{asked} of 2,000 drawn careers were asked: {dict(seen)}")
    assert min(seen["yes", "yes"], seen["no", "no"]) > 300
    assert seen["ask", "refused"] > 100


def test_a_worker_of_the_seventies_is_asked():
    born, month = date(1950, 3, 3), month_index(2024, 12)
    others = [row(year, 2_000) for year in years((1972, 1977))]
    rows = career(born, 2024, years((1980, 1987)), others=others)
    bounds = quarter_bounds(rows, AMOUNTS)
    assert tuple(map(sum, zip(*bounds.values(), strict=True))) == (32, 56)
    assert quick_answer(bounds, somebody(born), FULLY, month) == "ask"
    answer = question(somebody(born), rows).insured(7, FULLY, month)
    assert answer == "unknown_earnings_years_decide_status"


def test_two_hundred_quick_answers_take_a_tenth_of_the_time():
    rng = random.Random(7)
    lives, persons, asks = {}, {}, []
    for number in range(200):
        born, rows, test, month = drawn(rng, clean=True)
        lives[number], persons[number] = rows, somebody(born)
        asks.append((number, test, month))
    asked = InsuredQuestion(Book(lives), persons, AMOUNTS)
    started = time.process_time()
    quick = [asked.insured(*one) for one in asks]
    middle = time.process_time()
    rule = [
        rule_says(the_rule(persons[n], lives[n], test, month), test)
        for n, test, month in asks
    ]
    ended = time.process_time()
    assert [("no", "yes")[answer] for answer in quick] == rule
    assert middle - started < (ended - middle) / 10


def test_a_sure_answer_holds_for_every_number_of_quarters():
    rng = random.Random(99)
    sure = 0
    for _ in range(600):
        born, rows, test, month = drawn(rng)
        rows = [unknown(r.year) if rng.random() < 0.1 else r for r in rows]
        person, bounds = somebody(born), quarter_bounds(rows, AMOUNTS)
        answer = quick_answer(bounds, person, test, month)
        if answer == "ask":
            continue
        open_years = [r.year for r in rows if r.origin is YearOrigin.UNKNOWN]
        sure += bool(open_years)
        for _ in range(5):
            count = {year: rng.randint(0, 4) for year in open_years}
            known = bounds | {y: (n, n) for y, n in count.items()}
            again = quick_answer(known, person, test, month)
            assert again == answer
    assert sure > 200
