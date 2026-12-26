"""From a yearly career to insured status, on invented careers only."""

import random
from dataclasses import replace
from datetime import date
from decimal import Decimal
from fractions import Fraction
from itertools import product
from types import MappingProxyType

import numpy as np
import pytest

from populace_dynamics.track_b.gross_benefits import count_family_outcomes
from populace_dynamics.track_b.insured_career import (
    CareerYear,
    YearOrigin,
    career_insured_status,
    coverage_years,
    zero_years,
)
from populace_dynamics.track_b.insured_status import (
    CoverageYear,
    EarningsProvenance,
    InsuredTest,
    InsuredUnsupportedReason,
    Person,
    insured_status,
)

OBSERVED = EarningsProvenance.OBSERVED
REPORTED = YearOrigin.REPORTED
FULLY = InsuredTest.FULLY
CURRENTLY = InsuredTest.CURRENTLY
DISABILITY = InsuredTest.DISABILITY
UNDECIDED = InsuredUnsupportedReason.UNKNOWN_EARNINGS


def _person(birth, death=None):
    return Person(
        birth,
        death_date=death,
        prior_disability_periods_provenance=OBSERVED,
        sspa211_applies=False,
        sspa211_provenance=OBSERVED,
    )


def _row(year, wages=0, sei=0, unresolved=0, origin=REPORTED, note=None):
    return CareerYear(year, origin, wages, sei, unresolved, note)


def _unknown(year, note="not asked"):
    return CareerYear(year, YearOrigin.UNKNOWN, note=note)


def _career(first, last, pay=None, *, replace=(), drop=()):
    """Rows of 0 from ``first`` to ``last``, but for ``pay`` and the rest."""
    rows = {y: _row(y, (pay or {}).get(y, 0)) for y in range(first, last + 1)}
    rows |= {row.year: row for row in replace}
    return [row for year, row in rows.items() if year not in drop]


def _status(person, career, month, **options):
    return career_insured_status("a", 1, person, career, month, **options)


def _decision(status, test):
    outcome = status.outcomes[test]
    assert outcome.supported, outcome.unsupported
    return getattr(outcome.result, test.value)


def _quarters(status, test):
    """The fewest and the most quarters that an answered test counted."""
    pairs = status.outcomes[test].result.qcs_by_year.values()
    return sum(low for low, _ in pairs), sum(high for _, high in pairs)


def _reason(status, test):
    outcome = status.outcomes[test]
    assert not outcome.supported
    return outcome.unsupported.reason


# --- Case 1: a gap that matters, and one that can't ----------------------

BORN_1985 = _person(date(1985, 2, 2))
JUNE_2022 = date(2022, 6, 1)
PAY_1985 = dict.fromkeys(range(2015, 2019), 10000)


def test_case_1_sixteen_quarters_of_fifteen():
    status = _status(BORN_1985, _career(1985, 2022, PAY_1985), JUNE_2022)
    fully = _decision(status, FULLY)
    assert fully.insured
    assert fully.required == 15
    assert (fully.qc_count_lower, fully.qc_count_upper) == (16, 16)
    assert status.coverage.unknown == {}


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"replace": [_unknown(2016)]}, "declared_unknown"),
        ({"drop": (2016,)}, "no_row"),
    ],
)
def test_case_1_a_gap_refuses_only_the_test_that_it_decides(change, reason):
    career = _career(1985, 2022, PAY_1985, **change)
    status = _status(BORN_1985, career, JUNE_2022)
    assert status.coverage.unknown == {2016: reason}
    assert _reason(status, FULLY) is UNDECIDED
    assert not _decision(status, CURRENTLY).insured
    assert _quarters(status, CURRENTLY) == (12, 16)

    career = _career(1985, 2022, PAY_1985 | {2019: 10000}, **change)
    status = _status(BORN_1985, career, JUNE_2022)
    fully = _decision(status, FULLY)
    assert fully.insured
    assert (fully.qc_count_lower, fully.qc_count_upper) == (16, 20)
    assert status.outcomes[FULLY].result.decided_despite_unknowns


def test_case_1_an_undeclared_person_is_refused():
    career = _career(1985, 2022, PAY_1985)
    status = _status(Person(date(1985, 2, 2)), career, JUNE_2022)
    assert (
        _reason(status, FULLY).value
        == InsuredUnsupportedReason.UNKNOWN_SSPA211.value
        == "sspa211_applicability_unknown"
    )


# --- Case 2: pay whose coverage isn't known ------------------------------


@pytest.mark.parametrize(
    "row",
    [_row(2020, 3800, 430), _row(2020, 4230), _row(2020, 4230, 0, 1409)],
)
def test_case_2_three_quarters_in_2020(row):
    career = _career(1985, 2022, PAY_1985, replace=[row])
    status = _status(BORN_1985, career, JUNE_2022)
    assert status.outcomes[FULLY].result.qcs_by_year[2020] == (3, 3)
    assert status.coverage.unknown == {}
    # The rule gets the covered pay alone.
    declared = status.coverage.years[2020]
    assert declared.wages + declared.self_employment == 4230


def test_unresolved_pay_beside_four_quarters_changes_nothing():
    career = _career(1985, 2022, replace=[_row(2020, 5640, 0, 100000)])
    coverage = coverage_years(BORN_1985, career, JUNE_2022)
    assert coverage.years[2020].wages == 5640
    assert coverage.unknown == {}


def test_case_2_unresolved_pay_that_could_add_a_quarter():
    row = _row(2020, 4230, 0, 1410)
    career = _career(1985, 2022, PAY_1985, replace=[row])
    status = _status(BORN_1985, career, JUNE_2022)
    assert status.coverage.unknown == {2020: "coverage_unresolved"}
    assert status.outcomes[FULLY].result.qcs_by_year[2020] == (0, 4)


def test_unresolved_pay_alone_is_never_zero_quarters():
    rows = [
        _row(2020, 0, 0, 1409),
        _row(2021, 0, 0, 1470),
        _row(2028, 0, 0, 2039),
        _row(2029, 0, 0, 2040),
    ]
    coverage = coverage_years(
        BORN_1985,
        _career(1985, 2029, replace=rows),
        date(2029, 6, 1),
        quarter_amounts={2028: 2040, 2029: 2040},
    )
    assert coverage.years[2020].wages == coverage.years[2028].qc_count == 0
    assert coverage.unknown == dict.fromkeys(
        (2021, 2029), "coverage_unresolved"
    )


# --- Pay just below the price of a quarter -------------------------------


def _after_eight_quarters(row, **options):
    """Born in April 1990, asked in December 2022: ten quarters needed.

    2018 and 2019 give eight, and ``row`` is that of 2020, when a quarter
    costs $1,410.
    """
    career = _career(1990, 2022, {2018: 10000, 2019: 10000}, replace=[row])
    person = _person(date(1990, 4, 1))
    return _status(person, career, date(2022, 12, 1), **options)


def test_two_quarters_after_eight_are_enough():
    fully = _decision(_after_eight_quarters(_row(2020, 2820)), FULLY)
    assert fully.insured
    assert fully.required == 10
    assert (fully.qc_count_lower, fully.qc_count_upper) == (10, 10)


@pytest.mark.parametrize("kind", [Decimal, Fraction])
def test_exact_pay_is_not_rounded(kind):
    # As a float, this is 2,820.
    below = kind("2819.9999999999999")
    for row in (_row(2020, below), _row(2020, 0, below)):
        fully = _decision(_after_eight_quarters(row), FULLY)
        assert not fully.insured
        assert (fully.qc_count_lower, fully.qc_count_upper) == (9, 9)
    # As a float, this is 1,410.
    row = _row(2020, 0, 0, kind("1409.9999999999999"))
    assert row.unresolved_pay == Fraction("1409.9999999999999")
    assert _after_eight_quarters(row).coverage.possible == {}


def test_a_decimal_weight_is_not_rounded():
    weight = Decimal("2819.9999999999999")
    career = _career(1985, 2022, PAY_1985)
    status = career_insured_status("a", weight, BORN_1985, career, JUNE_2022)
    assert status.outcomes[FULLY].weight == Fraction("2819.9999999999999")


@pytest.mark.parametrize(
    "amounts",
    [
        *((2819, 0, 1), (0, 2819, 1), (1409, 1410, 1), (2818, 1, 1)),
        (2819.99, 0, 0.01),
    ],
)
def test_an_unresolved_dollar_or_cent_can_complete_a_quarter(amounts):
    status = _after_eight_quarters(_row(2020, *amounts))
    assert status.coverage.possible == {2020: (1, 2)}
    assert status.coverage.unknown == {2020: "coverage_unresolved"}
    assert _reason(status, FULLY) is UNDECIDED
    assert FULLY not in status.asked_twice


# --- Some sure quarters and a possible one: asked twice ------------------

#: 12 quarters, and 15 are needed in June 2022.
TWELVE = dict.fromkeys(range(2015, 2018), 10000)


def _with_2020(wages, unresolved, **options):
    row = _row(2020, wages, 0, unresolved)
    career = _career(1985, 2022, TWELVE, replace=[row])
    return _status(BORN_1985, career, JUNE_2022, **options)


@pytest.mark.parametrize(
    ("wages", "possible", "insured", "counts"),
    [(4230, (3, 4), True, (15, 16)), (0, (0, 1), False, (12, 13))],
)
def test_equal_answers_for_the_fewest_and_the_most_are_certain(
    wages, possible, insured, counts
):
    status = _with_2020(wages, 1410)
    fully = _decision(status, FULLY)
    assert fully.insured is insured
    assert fully.required == 15
    fewest, most = status.asked_twice[FULLY]
    assert status.outcomes[FULLY] is fewest
    for outcome, count in zip((fewest, most), counts, strict=True):
        decision = outcome.result.fully
        assert (decision.qc_count_lower, decision.qc_count_upper) == (
            count,
            count,
        )
    # What the rule got first stays on record.
    assert status.coverage.possible == {2020: possible}
    assert status.coverage.unknown == {2020: "coverage_unresolved"}
    assert status.coverage.years[2020] == CoverageYear(
        EarningsProvenance.UNKNOWN
    )


def test_different_answers_stay_refused():
    # 14 quarters aren't enough, and 15 are.
    status = _with_2020(2820, 1410)
    assert _reason(status, FULLY) is UNDECIDED
    assert FULLY not in status.asked_twice
    assert status.coverage.possible == {2020: (2, 3)}
    assert status.coverage.unknown == {2020: "coverage_unresolved"}


def test_an_answer_on_the_first_question_is_not_asked_again():
    row = _row(2020, 4230, 0, 1410)
    career = _career(1985, 2022, PAY_1985, replace=[row])
    status = _status(BORN_1985, career, JUNE_2022, tests=(FULLY,))
    assert _quarters(status, FULLY) == (16, 20)
    assert status.asked_twice == {}


def test_other_unknown_years_stay_unknown_when_asked_twice():
    row = _row(2020, 4230, 0, 1410)
    career = _career(
        1985, 2022, TWELVE, replace=[row, _unknown(2019)], drop=(2018,)
    )
    status = _status(BORN_1985, career, JUNE_2022, tests=(FULLY,))
    fewest, most = status.asked_twice[FULLY]
    for outcome, count in ((fewest, 3), (most, 4)):
        by_year = outcome.result.qcs_by_year
        assert by_year[2018] == by_year[2019] == (0, 4)
        assert by_year[2020] == (count, count)
        assert outcome.result.unknown_years == (2018, 2019)
    assert status.coverage.possible == {2020: (3, 4)}
    # Without 2020's pay, the two gaps decide.
    career = _career(1985, 2022, TWELVE, replace=[_unknown(2019)])
    status = _status(BORN_1985, career, JUNE_2022, tests=(FULLY,))
    assert _reason(status, FULLY) is UNDECIDED
    assert status.coverage.possible == status.asked_twice == {}


def test_a_filled_year_keeps_its_convention_when_asked_twice():
    row = _row(2020, 4230, 0, 1410, YearOrigin.FILLED, "mean")
    career = _career(1985, 2022, TWELVE, replace=[row])
    status = _status(BORN_1985, iter(career), JUNE_2022, tests=(FULLY,))
    for outcome in status.asked_twice[FULLY]:
        assert outcome.result.convention_years == {2020: "mean"}


def test_possible_quarters_after_2027_and_at_four():
    rows = [
        _row(2020, 4230, 0, 99999),
        _row(2027, 0, 0, 3940),
        _row(2028, 2040, 0, 2040),
        _row(2029, 2040, 0, 2039),
        _row(2030, 2040, 0, 2040),
        _unknown(2019),
    ]
    coverage = coverage_years(
        BORN_1985,
        _career(1985, 2030, replace=rows),
        date(2030, 6, 1),
        quarter_amounts={2028: 2040, 2029: 2040},
    )
    assert coverage.possible == {2020: (3, 4), 2027: (0, 2), 2028: (1, 2)}
    assert coverage.unknown[2030] == "no_quarter_amount"


def test_a_period_that_the_fewest_quarters_cannot_support():
    """19 or 20 quarters in the ten years to March 2021, and 20 are needed.

    With 19 the rule calls the established period an input error.
    """
    person = replace(
        BORN_1985,
        disability_onset=date(2021, 3, 10),
        current_disability_period_established=True,
        current_disability_period_provenance=OBSERVED,
    )
    row = _row(2020, 4230, 0, 1410)
    pay = dict.fromkeys(range(2012, 2016), 10000)
    career = _career(1985, 2022, pay, replace=[row])
    with pytest.raises(ValueError):
        _status(person, _career(1985, 2022, pay | {2020: 4230}), JUNE_2022)
    status = _status(person, career, JUNE_2022)
    assert _reason(status, DISABILITY) is UNDECIDED
    assert DISABILITY not in status.asked_twice
    assert status.coverage.unknown == {2020: "coverage_unresolved"}


def test_a_refusal_for_another_reason_keeps_its_reason():
    status = _with_2020(4230, 1410, totalization_credits=("invented",))
    for test in (FULLY, CURRENTLY, DISABILITY):
        assert _reason(status, test) is InsuredUnsupportedReason.TOTALIZATION
    assert status.asked_twice == {}


# --- Case 3: yearly pay before 1978 --------------------------------------


def test_case_3_the_years_maximum_fills_four_quarters():
    person, month = _person(date(1948, 2, 2)), date(2010, 3, 1)
    pay = {1970: 7800, 1971: 7800, 1972: 9000}
    pay |= dict.fromkeys(range(1978, 1985), 10000)
    status = _status(person, _career(1948, 2010, pay), month)
    fully = _decision(status, FULLY)
    assert fully.insured
    assert fully.required == 40
    assert (fully.qc_count_lower, fully.qc_count_upper) == (40, 40)

    career = _career(1948, 2010, pay | {1970: 7799})
    status = _status(person, career, month)
    assert status.coverage.unknown == {1970: "quarters_before_1978"}
    assert _reason(status, FULLY) is UNDECIDED
    assert _quarters(status, CURRENTLY) == (36, 40)


@pytest.mark.parametrize(
    ("row", "credited"),
    [
        (_row(1960, 0, 400), True),
        (_row(1960, 0, 400, 5000), True),
        (_row(1960, 4500, 300), True),
        (_row(1960, 0, 399.99), False),
        (_row(1960, 200), False),
        (_row(1960, 4799, 0, 10000), False),
        (_row(1960, 0, 0, 10000), False),
        (_row(1951, 3600), True),
        # 9,000 is the maximum of 1972, and 7,800 that of 1971.
        (_row(1972, 9000), True),
        (_row(1972, 8999), False),
        (_row(1977, 16500), True),
        (_row(1976, 15000, 300), True),
        (_row(1977, 0, 400), True),
        (_row(1950, 3000), False),
        (_row(1950, 0, 400), False),
    ],
)
def test_pay_before_1978(row, credited):
    coverage = coverage_years(
        _person(date(1930, 2, 2)),
        _career(1930, 1995, replace=[row]),
        date(1995, 3, 1),
    )
    declared = coverage.years[row.year]
    if credited:
        assert declared.qc_quarters == (True,) * 4
        assert coverage.unknown == {}
    else:
        assert declared.provenance is EarningsProvenance.UNKNOWN
        assert coverage.unknown == {row.year: "quarters_before_1978"}


def test_no_quarter_before_1978_is_credited_before_birth():
    # The rule calls such a quarter an input error, as it does one after
    # the month asked for.
    row = _row(1960, 0, 400)
    for birth, unknown in (
        (date(1960, 3, 31), {}),
        (date(1960, 4, 1), {1960: "quarters_before_1978"}),
    ):
        status = _status(
            _person(birth),
            _career(1960, 1995, replace=[row]),
            date(1995, 3, 1),
        )
        assert status.coverage.unknown == unknown


# --- Case 4: after 2027 --------------------------------------------------


def test_case_4_later_years_need_an_amount():
    person, month = _person(date(1997, 2, 2)), date(2029, 12, 1)
    career = _career(1997, 2029, {2027: 10000, 2028: 8000, 2029: 8000})
    status = _status(person, career, month)
    assert status.coverage.unknown == dict.fromkeys(
        (2028, 2029), "no_quarter_amount"
    )
    assert _reason(status, FULLY) is UNDECIDED

    status = _status(
        person, career, month, quarter_amounts={2028: 2040, 2029: 2110}
    )
    fully = _decision(status, FULLY)
    assert fully.insured
    assert fully.required == 10
    assert (fully.qc_count_lower, fully.qc_count_upper) == (10, 10)
    assert status.outcomes[FULLY].result.qcs_by_year[2028] == (3, 3)
    assert type(status.coverage.years[2028].qc_count) is int


def test_an_amount_for_one_later_year_says_nothing_of_another():
    career = _career(1997, 2030, {2028: 2110, 2029: 2110, 2030: 2110})
    coverage = coverage_years(
        _person(date(1997, 2, 2)),
        career,
        date(2030, 12, 1),
        # In any order.
        quarter_amounts={2030: 2120, 2029: 2110},
    )
    assert coverage.unknown == {2028: "no_quarter_amount"}
    assert coverage.years[2029].qc_count == 1
    assert coverage.years[2030].qc_count == 0


def test_self_employment_income_counts_after_2027():
    rows = [_row(2028, 0, 4080), _row(2029, 2040, 2040)]
    coverage = coverage_years(
        _person(date(1997, 2, 2)),
        _career(1997, 2029, replace=rows),
        date(2029, 12, 1),
        quarter_amounts={2028: 2040, 2029: 2040},
    )
    assert [coverage.years[y].qc_count for y in (2028, 2029)] == [2, 2]


def test_later_years_without_pay_or_with_unresolved_pay():
    person, month = _person(date(1997, 2, 2)), date(2030, 12, 1)
    career = _career(
        1997,
        2030,
        replace=[_row(2028, 2040, 0, 2039), _row(2029, 2040, 0, 2040)],
    )
    coverage = coverage_years(
        person,
        career,
        month,
        quarter_amounts=MappingProxyType({2027: 1970, 2028: 2040, 2029: 2040}),
    )
    assert coverage.years[2028].qc_count == 1
    assert coverage.unknown == {2029: "coverage_unresolved"}
    # No pay is no quarter, whatever the amount.
    assert coverage.years[2030].qc_count == 0


# --- Case 5: the year of death -------------------------------------------


def test_case_5_the_year_of_death_stays_unknown_before_1978():
    person = _person(date(1940, 2, 2), date(1975, 5, 9))
    pay = {1971: 7800, 1972: 9000, 1973: 10800, 1974: 13200, 1975: 14100}
    status = _status(person, _career(1940, 1975, pay), date(1975, 5, 1))
    assert status.coverage.unknown == {1975: "quarters_before_1978"}
    fully = _decision(status, FULLY)
    assert fully.insured
    assert fully.required == 13
    assert (fully.qc_count_lower, fully.qc_count_upper) == (16, 18)


@pytest.mark.parametrize("pay", [0, 14100])
def test_the_last_year_is_the_same_when_asked_about_later(pay):
    """Coverage ends in May 1975, by death or otherwise; the month is 1980."""
    career = _career(1940, 1975, {1974: 13200, 1975: pay})
    died = _person(date(1940, 2, 2), date(1975, 5, 9))
    left = _person(date(1940, 2, 2))
    for person, end in ((died, None), (left, date(1975, 5, 1))):
        status = _status(
            person, career, date(1980, 3, 1), coverage_end_month=end
        )
        years = status.coverage.years
        assert years[1974].qc_quarters == (True,) * 4
        if pay:
            assert status.coverage.unknown == {1975: "quarters_before_1978"}
            assert years[1975].qc_quarters is None
        else:
            assert status.coverage.unknown == {}
            assert years[1975].quarterly_wages == (0,) * 4


# --- What the rule gets --------------------------------------------------


def test_origins_and_conventions():
    career = [
        *zero_years(1985, 2009, "zero-before-entry"),
        _row(2010, 5000, origin=YearOrigin.PROJECTED),
        _row(2011, 5000, origin=YearOrigin.FILLED, note="mean-of-neighbours"),
        _unknown(2012),
        _row(2014, 5000),
    ]
    coverage = coverage_years(BORN_1985, career, date(2014, 1, 1))
    provenance = {y: c.provenance for y, c in coverage.years.items()}
    assert provenance[1985] is EarningsProvenance.CONVENTION_FILLED
    assert coverage.years[1985].convention_id == "zero-before-entry"
    assert provenance[2010] is OBSERVED
    assert coverage.years[2010].convention_id is None
    assert provenance[2011] is EarningsProvenance.CONVENTION_FILLED
    assert coverage.years[2011].convention_id == "mean-of-neighbours"
    assert provenance[2012] is EarningsProvenance.UNKNOWN
    assert provenance[2014] is OBSERVED
    assert {y: coverage.origins[y] for y in range(2009, 2015)} == {
        2009: YearOrigin.FILLED,
        2010: YearOrigin.PROJECTED,
        2011: YearOrigin.FILLED,
        2012: YearOrigin.UNKNOWN,
        2013: YearOrigin.UNKNOWN,
        2014: YearOrigin.REPORTED,
    }
    assert coverage.unknown == {2012: "declared_unknown", 2013: "no_row"}


def test_filled_years_keep_their_convention_in_each_period():
    pay = {1970: 7800, 1978: 0, 1979: 500, 2028: 0, 2029: 2040}
    rows = [
        _row(year, dollars, origin=YearOrigin.FILLED, note=f"rule {year}")
        for year, dollars in ({1969: 0} | pay).items()
    ]
    coverage = coverage_years(
        _person(date(1948, 2, 2)),
        _career(1948, 2029, replace=rows),
        date(2029, 6, 1),
        quarter_amounts={2028: 2040, 2029: 2040},
    )
    assert coverage.unknown == {}
    for row in rows:
        declared = coverage.years[row.year]
        assert declared.provenance is EarningsProvenance.CONVENTION_FILLED
        assert declared.convention_id == row.note


def test_a_year_that_stays_unknown_keeps_its_rows_origin():
    row = _row(2020, 0, 0, 1410, YearOrigin.PROJECTED)
    career = _career(1985, 2022, replace=[row])
    coverage = coverage_years(BORN_1985, career, JUNE_2022)
    assert coverage.unknown == {2020: "coverage_unresolved"}
    assert coverage.origins[2020] is YearOrigin.PROJECTED


def test_a_year_without_a_row_is_unknown_in_each_period():
    person = _person(date(1970, 2, 2))
    coverage = coverage_years(person, [], date(2030, 1, 1))
    assert coverage.unknown == dict.fromkeys(range(1970, 2031), "no_row")


def test_zero_years_before_entry():
    assert [r.year for r in zero_years(2000, 2000, "z")] == [2000]
    # A newborn, or anybody whose rows start at birth, has none to fill.
    assert zero_years(2000, 1999, "z") == ()


def test_zero_rows_in_each_period():
    coverage = coverage_years(
        _person(date(1970, 2, 2)), _career(1970, 2030), date(2030, 1, 1)
    )
    assert coverage.years[1977].quarterly_wages == (0, 0, 0, 0)
    assert coverage.years[1978].wages == 0
    assert coverage.years[2027].self_employment == 0
    assert coverage.years[2028].qc_count == 0
    assert coverage.unknown == {}


def test_years_run_from_1937_or_birth_to_the_earliest_end():
    old = _person(date(1930, 2, 2))
    career = _career(1930, 2000, {1936: 500, 1999: 500})
    coverage = coverage_years(old, career, date(1995, 3, 1))
    assert list(coverage.years) == list(range(1937, 1996))
    assert list(coverage.origins) == list(range(1937, 1996))
    assert coverage.left_out == (*range(1930, 1937), *range(1996, 2001))

    career = _career(1985, 2022)
    coverage = coverage_years(
        BORN_1985, career, JUNE_2022, coverage_end_month=date(2015, 3, 1)
    )
    assert list(coverage.years) == list(range(1985, 2016))
    dead = _person(date(1985, 2, 2), date(2012, 3, 9))
    assert max(coverage_years(dead, career, JUNE_2022).years) == 2012


@pytest.mark.parametrize(
    ("month", "death", "end", "last"),
    [
        (2018, 2015, 2012, 2012),
        (2018, 2012, 2015, 2012),
        (2010, 2015, 2012, 2010),
        (2010, 2012, 2015, 2010),
        (1985, 2015, 2012, 1985),
    ],
)
def test_the_earliest_of_month_death_and_coverage_end_is_last(
    month, death, end, last
):
    person = _person(date(1985, 2, 2), date(death, 6, 15))
    month, end_month = date(month, 6, 1), date(end, 6, 1)
    career = _career(1985, 2012, {2012: 9000})
    # A row without pay may follow either end.
    career += [_unknown(2016), _row(2017)]
    coverage = coverage_years(
        person, career, month, coverage_end_month=end_month
    )
    assert list(coverage.years) == list(range(1985, last + 1))
    assert set(coverage.left_out) == {*range(last + 1, 2013), 2016, 2017}
    # 2013 follows the earlier end, though not the later one.
    with pytest.raises(ValueError, match="2013"):
        coverage_years(
            person,
            [*career, _row(2013, 1)],
            month,
            coverage_end_month=end_month,
        )


def test_coverage_end_and_foreign_credits_reach_the_rule():
    career = _career(1985, 2015, PAY_1985 | {2016: 0, 2017: 0, 2018: 0})
    status = _status(
        BORN_1985, career, JUNE_2022, coverage_end_month=date(2015, 3, 1)
    )
    assert max(status.outcomes[FULLY].result.qcs_by_year) == 2015
    status = _status(
        BORN_1985,
        _career(1985, 2022, PAY_1985),
        JUNE_2022,
        totalization_credits=("invented",),
    )
    for test in (FULLY, CURRENTLY, DISABILITY):
        assert _reason(status, test) is InsuredUnsupportedReason.TOTALIZATION


def test_numpy_numbers_reach_the_rule_as_built_in_ones():
    career = _career(1985, 2022, PAY_1985)
    career[30] = _row(2015, np.float64(9999.1), np.int64(3), np.float32(0))
    career[31] = _row(2016, Fraction(np.int64(20001), np.int64(2)))
    career[32] = _row(2017, Decimal("9999.1"))
    status = career_insured_status(
        "a", np.float64(1234.1), BORN_1985, career, JUNE_2022
    )
    assert status.outcomes[FULLY].weight == Fraction("1234.1")
    assert _decision(status, FULLY).insured
    assert status.coverage.years[2015].wages == Fraction("9999.1")
    assert status.coverage.years[2017].wages == Fraction("9999.1")
    assert type(status.coverage.years[2016].wages.numerator) is int


def test_a_career_may_be_read_only_once():
    career = _career(1985, 2022, PAY_1985)
    status = career_insured_status(
        "a", 0, BORN_1985, iter(career), JUNE_2022, tests=iter((FULLY,))
    )
    assert _decision(status, FULLY).insured
    assert status.outcomes[FULLY].weight == 0


def test_numpy_years_amounts_and_text_become_built_in_ones():
    career = [_row(year) for year in np.arange(1985, 2029)]
    career[30] = _row(
        2015, 500, origin=YearOrigin.FILLED, note=np.array(["mean"])[0]
    )
    career[-1] = _row(np.int64(2028), 8000)
    coverage = coverage_years(
        BORN_1985,
        career,
        date(2028, 6, 1),
        quarter_amounts={np.int64(2028): np.int64(2040)},
    )
    assert coverage.years[2028].qc_count == 3
    assert type(coverage.years[2028].qc_count) is int
    assert {type(year) for year in coverage.years} == {int}
    assert type(coverage.years[2015].convention_id) is str


def test_only_the_tests_asked_for():
    career = _career(1985, 2022, PAY_1985)
    status = _status(BORN_1985, career, JUNE_2022, tests=(CURRENTLY,))
    assert list(status.outcomes) == [CURRENTLY]
    assert status.outcomes[CURRENTLY].key == "a"
    status = _status(BORN_1985, career, JUNE_2022)
    assert list(status.outcomes) == [FULLY, CURRENTLY, DISABILITY]
    for test, outcome in status.outcomes.items():
        answered = [
            name
            for name in ("fully", "currently", "disability")
            if getattr(outcome.result, name) is not None
        ]
        assert answered == [test.value]
    for tests in ((InsuredTest.ALL,), (FULLY, InsuredTest.ALL)):
        with pytest.raises(ValueError):
            _status(BORN_1985, career, JUNE_2022, tests=tests)


def test_results_are_read_only():
    status = _status(BORN_1985, _career(1985, 2022, PAY_1985), JUNE_2022)
    coverage = status.coverage
    for mapping in (
        coverage.years,
        coverage.origins,
        coverage.unknown,
        coverage.possible,
        status.outcomes,
        status.asked_twice,
    ):
        assert type(mapping) is MappingProxyType


# --- Input errors --------------------------------------------------------


@pytest.mark.parametrize(
    "amount",
    [
        *(None, -1, -0.01, Fraction(-1, 2), True, np.True_),
        *(float("nan"), float("inf"), "100"),
    ],
)
@pytest.mark.parametrize("place", range(3))
def test_bad_amounts(place, amount):
    amounts = [0, 0, 0]
    amounts[place] = amount
    with pytest.raises(ValueError):
        CareerYear(2000, REPORTED, *amounts)


@pytest.mark.parametrize(
    ("amount", "message"),
    [
        # As a float, this is zero.
        ("-1e-400", "cannot be negative"),
        ("-0.01", "cannot be negative"),
        ("NaN", "must be finite"),
        ("-sNaN", "must be finite"),
        ("Infinity", "must be finite"),
        ("-Infinity", "must be finite"),
    ],
)
@pytest.mark.parametrize("place", range(3))
def test_bad_decimal_amounts(place, amount, message):
    amounts = [0, 0, 0]
    amounts[place] = Decimal(amount)
    with pytest.raises(ValueError, match=message):
        CareerYear(2000, REPORTED, *amounts)


def test_the_pay_of_an_unknown_year_is_unknown():
    assert _row(2000, 700, 500).pay == 1200
    assert _row(2000).pay == 0
    assert _unknown(2000).pay is None


def test_bad_rows():
    for amounts in (
        {"wages": 0},
        {"self_employment_income": 5},
        {"unresolved_pay": 5},
    ):
        with pytest.raises(ValueError):
            CareerYear(2000, YearOrigin.UNKNOWN, **amounts)
    for note in (None, "", "  "):
        with pytest.raises(ValueError):
            _row(2000, origin=YearOrigin.FILLED, note=note)
        with pytest.raises(ValueError):
            zero_years(2000, 2001, note)
    with pytest.raises(ValueError):
        _row(2000, note="a convention that nothing would read")
    with pytest.raises(ValueError):
        zero_years(2001, 1999, "zero")
    for year in (True, 2000.0, "2000"):
        with pytest.raises(TypeError):
            _row(year)
    with pytest.raises(TypeError):
        CareerYear(2000, "reported", 0, 0)


def test_bad_careers():
    career = _career(1985, 2022)
    with pytest.raises(ValueError, match="two rows"):
        coverage_years(BORN_1985, [*career, _row(2000)], JUNE_2022)
    # Also in a year that the rule doesn't want.
    with pytest.raises(ValueError, match="two rows"):
        coverage_years(BORN_1985, [*career, _row(2025), _row(2025)], JUNE_2022)
    with pytest.raises(ValueError, match="birth"):
        coverage_years(BORN_1985, [*career, _row(1984)], JUNE_2022)
    with pytest.raises(TypeError):
        coverage_years(BORN_1985, [(2000, 0)], JUNE_2022)
    with pytest.raises(ValueError):
        coverage_years(BORN_1985, career, date(2022, 6, 2))
    with pytest.raises(ValueError):
        coverage_years(
            BORN_1985, career, JUNE_2022, coverage_end_month=date(2020, 6, 2)
        )
    with pytest.raises(ValueError):
        coverage_years(BORN_1985, [], date(1984, 6, 1))
    with pytest.raises(ValueError):
        coverage_years(
            BORN_1985, [], JUNE_2022, coverage_end_month=date(1984, 6, 1)
        )


def test_a_month_before_the_month_of_birth_is_refused():
    born = _person(date(1990, 2, 2))
    january, february = date(1990, 1, 1), date(1990, 2, 1)
    june = date(1990, 6, 1)
    with pytest.raises(ValueError, match="the month, 1990-01, is before"):
        coverage_years(born, [], january)
    with pytest.raises(ValueError, match="coverage end, 1990-01, is before"):
        coverage_years(born, [], june, coverage_end_month=january)
    # The month of birth itself goes through, though it starts before birth.
    for month, end in ((february, None), (february, february), (june, june)):
        coverage = coverage_years(born, [], month, coverage_end_month=end)
        assert list(coverage.years) == [1990]
    # An earlier month in a later year is no fault.
    later = coverage_years(born, [], date(1991, 1, 1))
    assert list(later.years) == [1990, 1991]


def test_the_rule_checks_both_months_and_a_person_the_death():
    born = _person(date(1990, 2, 2))
    january, june = date(1990, 1, 1), date(1990, 6, 1)
    years = {1990: CoverageYear(EarningsProvenance.UNKNOWN)}
    for month, end in ((january, None), (june, january)):
        with pytest.raises(ValueError):
            insured_status(
                born, years, month, test=FULLY, coverage_end_month=end
            )
    with pytest.raises(ValueError, match="precedes birth"):
        _person(date(1990, 2, 2), date(1990, 2, 1))
    dead = _person(date(1990, 2, 2), date(1990, 2, 2))
    assert list(coverage_years(dead, [], june).years) == [1990]


@pytest.mark.parametrize(
    "row", [_row(2016, 1), _row(2016, 0, 1), _row(2016, 0, 0, 1)]
)
def test_pay_after_death_or_coverage_end(row):
    dead = _person(date(1985, 2, 2), date(2015, 3, 9))
    career = _career(1985, 2022, replace=[row])
    with pytest.raises(ValueError, match="2016"):
        coverage_years(dead, career, JUNE_2022)
    with pytest.raises(ValueError, match="2016"):
        coverage_years(
            BORN_1985, career, JUNE_2022, coverage_end_month=date(2015, 3, 1)
        )
    # Pay after the month alone is a later row, not an error.
    coverage = coverage_years(BORN_1985, career, date(2015, 3, 1))
    assert 2016 in coverage.left_out


def test_a_year_that_stands_twice_in_the_amounts_is_refused():
    class Twice(dict):
        def items(self):
            return [(2028, 2040), (2028, 2050)]

    with pytest.raises(ValueError, match="2028 twice"):
        coverage_years(
            BORN_1985, [], JUNE_2022, quarter_amounts=Twice({2028: 2050})
        )


@pytest.mark.parametrize(
    "amounts",
    [
        {2027: 1960},
        {1977: 250},
        {2028: 1960},
        {2030: 1969},
        {2028: 2040, 2030: 2030},
        {2028: 2040.0},
        {2028: True},
        {2028: None},
        {"2028": 2040},
        [2040],
    ],
)
def test_bad_quarter_amounts(amounts):
    with pytest.raises(ValueError):
        coverage_years(
            BORN_1985,
            _career(1985, 2022),
            JUNE_2022,
            quarter_amounts=amounts,
        )


@pytest.mark.parametrize(
    ("year", "amounts"),
    [
        (2028, {2028: 2041}),
        (2028, {2028: 2045}),
        (2028, {2028: 2045, 2029: 2050}),
        (2030, {2028: 2040, 2029: 2040, 2030: 2049}),
    ],
)
def test_a_later_amount_is_a_multiple_of_ten(year, amounts):
    with pytest.raises(ValueError, match=f"{year}.*multiple of ten"):
        coverage_years(
            BORN_1985,
            _career(1985, 2022),
            JUNE_2022,
            quarter_amounts=amounts,
        )


def test_an_amount_may_stay_the_same():
    coverage = coverage_years(
        _person(date(1997, 2, 2)),
        _career(1997, 2029, {2028: 1970, 2029: 1970}),
        date(2029, 12, 1),
        quarter_amounts={2028: 1970, 2029: 1970},
    )
    assert [coverage.years[y].qc_count for y in (2028, 2029)] == [1, 1]


# --- Properties on drawn careers -----------------------------------------


def _drawn(rng):
    """An invented person, month and career, with some gaps."""
    birth = date(rng.randint(1935, 1995), rng.randint(1, 12), 2)
    year = rng.randint(max(birth.year + 22, 1983), 2035)
    month = date(year, rng.randint(1, 12), 1)
    death = None
    if rng.random() < 0.3:
        death = date(rng.randint(birth.year + 22, year), 6, 15)
        month = min(month, death.replace(day=1))
        month = max(month, date(1983, 5, 1))
    level = rng.choice((1500, 4000, 9000))
    rows = []
    for y in range(birth.year, (death or month).year + 1):
        draw = rng.random()
        if y < birth.year + 16 or draw < 0.35:
            rows.append(_row(y))
        elif draw < 0.40:
            rows.append(_unknown(y))
        elif draw > 0.98:
            continue
        else:
            unresolved = rng.randint(0, 3000) if rng.random() < 0.1 else 0
            rows.append(
                _row(y, rng.randint(0, 2 * level), rng.choice((0, 0, 450)))
                if not unresolved
                else _row(y, rng.randint(0, 2 * level), 0, unresolved)
            )
    return _person(birth, death), month, rows


AMOUNTS = {2028 + i: 2040 + 80 * i for i in range(8)}


@pytest.fixture(scope="module")
def drawn():
    rng = random.Random(20261224)
    people = []
    for number in range(100):
        person, month, rows = _drawn(rng)
        weight = Fraction(rng.randint(1, 5000), 7)
        status = career_insured_status(
            f"p{number}", weight, person, rows, month, quarter_amounts=AMOUNTS
        )
        people.append((person, month, rows, weight, status))
    return people


def _answers(status):
    return {
        test: (
            outcome.result if outcome.supported else outcome.unsupported.reason
        )
        for test, outcome in status.outcomes.items()
    }


def test_row_order_and_later_rows_change_nothing(drawn):
    rng = random.Random(1)
    for person, month, rows, _, before in drawn:
        last = max(before.coverage.years)
        later = [
            _row(y, 0 if person.death_date else 30000)
            for y in range(max(last, rows[-1].year) + 1, 2045)
        ]
        shuffled = [*rows, *later]
        rng.shuffle(shuffled)
        after = _status(person, shuffled, month, quarter_amounts=AMOUNTS)
        assert after.coverage.years == before.coverage.years
        assert after.coverage.unknown == before.coverage.unknown
        assert _answers(after) == _answers(before)
        kept, left = set(after.coverage.years), set(after.coverage.left_out)
        assert not kept & left
        assert {row.year for row in shuffled} <= kept | left


def test_an_unknown_year_keeps_an_answer_or_refuses_it(drawn):
    rng = random.Random(2)
    refused = 0
    for person, month, rows, _, before in drawn:
        # With pay or without. The rule has a refusal of its own for 1950 and
        # before, where no year here has pay.
        known = [
            r.year
            for r in rows
            if r.origin is REPORTED and 1951 <= r.year <= month.year
        ]
        gone = rng.choice(known)
        changed = [_unknown(gone) if r.year == gone else r for r in rows]
        after = _status(person, changed, month, quarter_amounts=AMOUNTS)
        for test, outcome in before.outcomes.items():
            if not outcome.supported:
                continue
            if after.outcomes[test].supported:
                assert (
                    _decision(after, test).insured
                    is _decision(before, test).insured
                )
            else:
                assert _reason(after, test) is UNDECIDED
                refused += 1
    assert refused > 0


def test_answers_and_refusals_add_up_to_everybodys_weight(drawn):
    everybody = sum(weight for *_, weight, _ in drawn)
    for test in (FULLY, CURRENTLY, DISABILITY):
        counted = count_family_outcomes(
            [status.outcomes[test] for *_, status in drawn]
        )
        assert counted.rows == len(drawn)
        assert counted.supported_weight + counted.unsupported_weight == (
            everybody
        )
        assert counted.supported_rows > 0
        assert counted.unsupported_rows > 0
        assert set(counted.unsupported_by_reason) == {UNDECIDED}


def test_each_count_in_between_gives_the_answer_that_both_give():
    rng = random.Random(3)
    agreed = {True: 0, False: 0}
    differed = between = 0
    for _ in range(200):
        birth = date(rng.randint(1960, 1995), rng.randint(1, 12), 2)
        year = rng.randint(max(birth.year + 22, 2012), 2027)
        month = date(year, rng.randint(1, 12), 1)
        person = _person(birth)
        if rng.random() < 0.5:
            onset = date(rng.randint(year - 2, year), rng.randint(1, 12), 9)
            onset = min(onset, month)
            if onset.year < birth.year + 60:
                person = replace(
                    person,
                    disability_onset=onset,
                    current_disability_period_established=False,
                    current_disability_period_provenance=OBSERVED,
                )
        works = rng.random()
        rows = []
        for y in range(birth.year, year + 1):
            pay = 0
            if y >= max(1978, birth.year + 16) and rng.random() < works:
                pay = rng.randint(0, 9000)
            rows.append(_row(y, pay))
        for y in rng.sample(range(year - 9, year + 1), 2):
            rows[y - birth.year] = _row(
                y, rng.randint(0, 6000), 0, rng.randint(1000, 5000)
            )
        status = _status(person, rows, month)
        coverage = status.coverage
        spans = [range(a, b + 1) for a, b in coverage.possible.values()]
        for test, outcome in status.outcomes.items():
            if test not in status.asked_twice:
                differed += not outcome.supported
                continue
            answer = _decision(status, test).insured
            agreed[answer] += 1
            for counts in product(*spans):
                years = dict(coverage.years)
                for y, count in zip(coverage.possible, counts, strict=True):
                    years[y] = CoverageYear(OBSERVED, qc_count=count)
                result = insured_status(person, years, month, test=test)
                assert getattr(result, test.value).insured is answer
                between += 1
    assert min(agreed.values()) >= 10, agreed
    assert differed >= 15
    assert between > 3 * sum(agreed.values())


# --- An independent count ------------------------------------------------

TYPED_AMOUNTS = dict(
    zip(
        range(2010, 2028),
        (
            *(1120, 1120, 1130, 1160, 1200, 1220, 1260, 1300, 1320),
            *(1360, 1410, 1470, 1510, 1640, 1730, 1810, 1890, 1970),
        ),
        strict=True,
    )
)


def _fully_by_hand(birth, month, pay):
    """Section 414(a) by itself; ``pay`` maps a year to dollars or None.

    True, False, or None where the unknown years decide. Nobody is born on
    1 January, so everybody reaches 21 and 62 in the year of that birthday.
    """
    elapsed = min(birth.year + 62, month.year) - (birth.year + 21) - 1
    needed = min(40, max(6, elapsed))
    fewest = most = 0
    for year, dollars in pay.items():
        begun = (month.month + 2) // 3 if year == month.year else 4
        if dollars is None:
            low, high = 0, 4
        elif year < 2010:
            low = high = 4 if dollars == 10000 else 0
        else:
            low = high = min(4, dollars // TYPED_AMOUNTS[year])
        fewest += min(low, begun)
        most += min(high, begun)
    if fewest >= needed:
        return True
    return None if most >= needed else False


def test_fully_insured_agrees_with_an_independent_count():
    rng = random.Random(20261225)
    seen = {True: 0, False: 0, None: 0}
    for _ in range(200):
        birth = date(rng.randint(1960, 1992), rng.randint(1, 12), 2)
        month = date(rng.randint(2010, 2027), rng.randint(1, 12), 1)
        works = rng.random()
        pay = {}
        for year in range(birth.year, month.year + 1):
            if year < max(1978, birth.year + 16) or rng.random() > works:
                pay[year] = 0
            elif year < 2010:
                pay[year] = 10000
            else:
                pay[year] = rng.randint(1, 6000)
            if year >= birth.year + 16 and rng.random() < 0.08:
                pay[year] = None
        career = [
            _unknown(year) if dollars is None else _row(year, dollars)
            for year, dollars in pay.items()
        ]
        status = _status(_person(birth), career, month, tests=(FULLY,))
        outcome = status.outcomes[FULLY]
        expected = _fully_by_hand(birth, month, pay)
        seen[expected] += 1
        if expected is None:
            assert _reason(status, FULLY) is UNDECIDED
        else:
            assert outcome.supported
            assert outcome.result.fully.insured is expected
    assert min(seen.values()) >= 15, seen
