"""Insured or not by a count, against cases by hand and the full rule."""

from __future__ import annotations

import random
import time
from collections import Counter
from dataclasses import replace
from datetime import date
from types import SimpleNamespace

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
    "wrong", [{2020: 1400}, {2028: 1960}, {2028: 2000.0}, {2028: True}]
)
def test_the_question_refuses_amounts_that_the_rule_would(wrong):
    book = Book({7: career(B1980, 2030)})
    persons = {7: somebody(B1980)}
    amounts = AMOUNTS | wrong
    refused("BAD_AMOUNT", InsuredQuestion, book, persons, amounts)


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
        4: career(B1980, 2026, [*past, *years((2020, 2026))]),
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

    empty = insured_counts(asked, table.iloc[:0], DISABILITY)
    assert len(empty) == 0
    assert list(map(str, empty.dtypes)) == kinds
    core = table.drop(columns=[c for c in table if c.startswith("di_")])
    refused("GROUP_MISSING", insured_counts, asked, core, DISABILITY)
    mixed = table.assign(year=[2025, *[2026] * 6])
    refused("WRONG_YEAR", insured_counts, asked, mixed, DISABILITY)
    refused("NOT_A_TEST", insured_counts, asked, table, InsuredTest.ALL)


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
