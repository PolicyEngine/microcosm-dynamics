"""Hand cases and properties of ``benefit_rules``; all people invented."""

from __future__ import annotations

import dataclasses
import random
from datetime import date
from fractions import Fraction as F

import numpy as np
import pandas as pd
import pytest

from populace_dynamics import benefit_rules as rules
from populace_dynamics.ss import benefits, statutory_aime
from populace_dynamics.ss import statutory_delayed_credit as delayed
from populace_dynamics.track_b import arf
from populace_dynamics.track_b import gross_benefits as g

from .track_b_gross_benefit_support import ssa_params

PARAMS = ssa_params()
PIA = 2_000


def _cents(amount) -> float:
    return round(float(amount), 2)


def _retired(months, birth, at_fra=False, insured=744, params=PARAMS):
    return rules.retired_factor(
        months,
        at_fra=at_fra,
        fully_insured_from=insured,
        birth_year=birth,
        params=params,
    )


def _disabled(claim, award, birth=1960):
    return rules.disabled_after_claim_factor(
        claim, award, birth_year=birth, params=PARAMS
    )


def _unclaimed(months, birth, insured=744, params=PARAMS, known=True):
    return rules.unclaimed_death_factor(
        months,
        death_month_known=known,
        fully_insured_from=insured,
        birth_year=birth,
        params=params,
    )


def _extra(his, hers, paid, without, months, own_first=True):
    return rules.spouse_excess(
        his, hers, paid, without, months, PARAMS, own_benefit_first=own_first
    )


def _refused(code, function, *args, **kwargs):
    with pytest.raises(rules.BenefitRuleError) as caught:
        function(*args, **kwargs)
    assert caught.value.code == code


# Hand cases -----------------------------------------------------------------


@pytest.mark.parametrize(
    "award_age, monthly", [(63, 1866.67), (64, 1733.33), (65, 1600.00)]
)
def test_an_award_after_an_early_claim_keeps_the_cut_between(
    award_age, monthly
):
    assert _cents(PIA * _disabled(744, 12 * award_age)) == monthly


def test_no_cut_without_an_earlier_claim():
    assert _disabled(None, 600) == 1
    assert _disabled(None, 780) == 1
    assert _disabled(780, 780) == 1
    assert _disabled(804, 700) == 1


def test_an_award_in_the_year_of_fra_counts_to_fra_only():
    # Born 1959, FRA 802: the birthday month of an award year can't pass it.
    assert _disabled(744, 804, birth=1959) == _retired(744, 1959)
    # A claim exactly at FRA leaves no cut, whatever year follows.
    assert _disabled(802, 804, birth=1959) == 1


def test_her_delayed_credits_end_a_small_spouse_part():
    own = 900 * _retired(840, 1960)
    assert own == 1_116
    extra = _extra(2_000, 900, own, 900, 0)
    assert extra == 0
    assert PIA + own + extra == 3_116


def test_her_delayed_credits_lower_a_larger_spouse_part():
    own = 1_000 * _retired(816, 1950)
    assert own == 1_160
    extra = _extra(2_400, 1_000, own, 1_000, 0)
    assert extra == 40
    assert 2_400 + own + extra == 3_600


def test_spouse_part_with_an_early_claim_and_credits():
    extra = _extra(2_000, 600, F("523.90"), F("422.50"), 59)
    assert _cents(extra) == 160.27
    as_floats = _extra(2_000.0, 600.0, 523.9, 422.5, 59)
    assert as_floats == extra


def test_a_spouse_benefit_that_began_first_is_cut_as_a_whole():
    # Half of 2,000, 36 months early: 750. Later 600 of her own at full
    # retirement age come off. In the other order, 400 is cut to 300.
    assert _extra(2_000, 600, 600, 600, 36, own_first=False) == 150
    assert _extra(2_000, 600, 600, 600, 36, own_first=True) == 300
    # Her own benefit comes off as it's paid, with 10 months of credits.
    assert _extra(2_000, 600, 640, 600, 36, own_first=False) == 110
    # Or cut to 500 for an own claim before full retirement age.
    assert _extra(2_000, 600, 500, 500, 36, own_first=False) == 250
    # An own benefit above the cut half leaves nothing.
    assert _extra(2_000, 900, 900, 900, 36, own_first=False) == 0
    with pytest.raises(TypeError, match="own_benefit_first"):
        rules.spouse_excess(2_000, 600, 600, 600, 36, PARAMS)


def test_an_own_basic_amount_of_half_of_the_workers_ends_the_spouse_part():
    # Her own 1,000 cut to 700 for 60 months is less than the 750, and yet
    # nobody with half of the worker's basic amount gets a spouse's benefit.
    assert _extra(2_000, 1_000, 700, 700, 36, own_first=False) == 0
    assert _extra(2_000, 1_000, 700, 700, 36, own_first=True) == 0
    assert _extra(2_000, F("999.90"), 700, 700, 36, own_first=False) == 50


def test_half_of_an_odd_basic_amount_goes_down_to_the_dime_first():
    # Half of 2,000.10 is 1,000.05. Less 600 and four months' cut of a
    # 36th, 1,000.00 leaves 388.89 and pays 388.80; 1,000.05 would leave
    # 388.94 and pay 388.90.
    extra = _extra(F("2000.10"), 600, 600, 600, 4)
    assert extra == 400 * F(35, 36)
    assert g.floor_dime(extra) == F("388.80")
    # In the other order: 1,000 less a 36th less 600.
    extra = _extra(F("2000.10"), 600, 600, 600, 4, own_first=False)
    assert extra == 1_000 * F(35, 36) - 600
    # An own amount of 1,000.00 is still less than half of 2,000.10.
    odd = _extra(F("2000.10"), 1_000, 700, 700, 36, own_first=False)
    assert odd == 50


def test_an_own_benefit_comes_off_as_paid_down_to_the_dime():
    # Her spouse's benefit began at full retirement age, 804, and her own
    # 625 a month later. A month's credit of 4.1667 is paid as 4.10.
    exact = 625 * _retired(805, 1960)
    assert exact == F(625 * 151, 150)
    without, paid = g.worker_age_adjusted(625, 0, 1, 1960, PARAMS)
    assert (without, paid) == (625, F("629.10")) == (625, g.floor_dime(exact))
    extra = _extra(2_000, 625, paid, without, 0, own_first=False)
    assert extra == F("370.90")
    assert paid + extra == 1_000
    # The amount before rounding costs a dime.
    unrounded = _extra(2_000, 625, exact, 625, 0, own_first=False)
    assert g.floor_dime(unrounded) == F("370.80")
    # In the other order, the credits come off in the same way.
    assert _extra(2_000, 625, paid, without, 0) == F("370.90")


@pytest.mark.parametrize("factor", [_retired, _unclaimed])
def test_credits_count_only_from_the_month_of_being_fully_insured(factor):
    # Born 1960, full retirement age at 804. Insured from 68 on, a claim or
    # a death at 69: 12 months, not 24.
    assert factor(828, 1960, insured=816) == F(108, 100)
    # Months before full retirement age add nothing, whoever is insured then.
    for insured in (0, 480, 744, 780, 804):
        assert factor(828, 1960, insured=insured) == F(116, 100)
    assert factor(828, 1960, insured=805) == 1 + 23 * F(8, 1200)
    # Insured in that very month, or after 70: no credit.
    assert factor(828, 1960, insured=828) == 1
    assert factor(850, 1960, insured=845) == 1
    assert factor(850, 1960, insured=830) == 1 + 10 * F(8, 1200)


def test_nobody_claims_or_leaves_anything_before_being_insured():
    _refused("CLAIM_BEFORE_INSURED", _retired, 828, 1960, insured=829)
    _refused("CLAIM_BEFORE_INSURED", _retired, 750, 1960, insured=751)
    _refused(
        "CLAIM_BEFORE_INSURED", _retired, 804, 1960, at_fra=True, insured=805
    )
    _refused("DEATH_BEFORE_INSURED", _unclaimed, 828, 1960, insured=829)
    _refused("DEATH_BEFORE_INSURED", _unclaimed, 750, 1960, insured=751)
    # An early claim in the month itself has its ordinary cut.
    assert _retired(750, 1960, insured=750) == _retired(750, 1960)
    assert _unclaimed(750, 1960, insured=750) == 1
    for function, month in (
        (rules.retired_factor, {"claim_months": 828, "at_fra": False}),
        (
            rules.unclaimed_death_factor,
            {"death_months": 828, "death_month_known": True},
        ),
    ):
        with pytest.raises(TypeError, match="fully_insured_from"):
            function(**month, birth_year=1960, params=PARAMS)


def test_a_death_with_only_a_year_can_come_after_the_first_insured_month():
    # Born in 1960, first insured in April 2025 at 783, dead in that year.
    estimate = rules.birthday_month(1960, 2025)
    assert estimate == 780
    assert _unclaimed(estimate, 1960, insured=783, known=False) == 1
    assert _unclaimed(783, 1960, insured=783) == 1
    _refused("DEATH_BEFORE_INSURED", _unclaimed, 782, 1960, insured=783)
    _refused("DEATH_BEFORE_INSURED", _unclaimed, 780, 1960, insured=783)
    # A birthday in January and a death in December are 11 months apart.
    assert _unclaimed(780, 1960, insured=791, known=False) == 1
    _refused(
        "DEATH_BEFORE_INSURED", _unclaimed, 780, 1960, insured=792, known=False
    )
    # An estimate before 62 counts in the first insured month as well.
    assert _unclaimed(740, 1960, insured=745, known=False) == 1
    _refused(
        "DEATH_BEFORE_62", _unclaimed, 732, 1960, insured=743, known=False
    )


def test_an_estimated_death_earns_no_credits_before_being_insured():
    # Past full retirement age at 804: the first insured month earns none.
    assert _unclaimed(828, 1960, insured=835, known=False) == 1
    # Insured by the estimate: the same credits as for a known month.
    for insured in (744, 816, 828):
        for month in (780, 816, 828, 850):
            if insured <= month:
                known = _unclaimed(month, 1960, insured=insured)
                assert known == _unclaimed(
                    month, 1960, insured=insured, known=False
                )
    assert _unclaimed(828, 1960, insured=816, known=False) == F(108, 100)


def test_whether_the_month_of_death_is_known_has_to_be_said():
    with pytest.raises(TypeError, match="death_month_known"):
        rules.unclaimed_death_factor(
            780, fully_insured_from=744, birth_year=1960, params=PARAMS
        )
    for value in (None, 1, 0, "no", float("nan")):
        _refused("FLAG_INVALID", _unclaimed, 780, 1960, known=value)


def test_death_without_a_claim_leaves_the_credits_up_to_that_month():
    assert _unclaimed(828, 1955) == F(92, 75)
    assert _cents(2_359.70 * float(_unclaimed(828, 1955))) == 2_894.57
    assert _cents(PIA * _unclaimed(828, 1956)) == 2_426.67


def test_no_credits_for_a_death_before_fra_and_none_after_70():
    assert _unclaimed(744, 1955) == 1
    assert _unclaimed(794, 1955) == 1
    assert _unclaimed(795, 1955) == 1 + F(2, 300)
    assert _unclaimed(900, 1955) == _unclaimed(840, 1955)


def test_credits_run_to_70_and_not_for_48_months():
    # Born 1940: FRA 786, 54 months to 70 at 7 percent a year.
    assert _unclaimed(840, 1940) == 1 + F(54 * 7, 1200)
    assert _retired(840, 1940) == 1 + F(54 * 7, 1200)


@pytest.mark.parametrize(
    "birth, claim_age, monthly",
    [
        (1950, 60, 1430.00),
        (1950, 63, 1715.00),
        (1950, 66, 2000.00),
        (1959, 66, 1956.15),
        (1962, 66, 1918.57),
    ],
)
def test_widows_cut_spreads_over_the_span_of_the_birth_year(
    birth, claim_age, monthly
):
    span = rules.survivor_span(birth, PARAMS)
    months = max(0, span - 12 * (claim_age - 60))
    cut = g.survivor_reduction_fraction(months, span, PARAMS)
    assert _cents(PIA * (1 - cut)) == monthly


def test_survivor_span_by_birth_year():
    spans = {
        birth: rules.survivor_span(birth, PARAMS)
        for birth in range(1945, 1975)
    }
    assert {spans[birth] for birth in range(1945, 1957)} == {72}
    assert [spans[birth] for birth in range(1957, 1963)] == [
        74,
        76,
        78,
        80,
        82,
        84,
    ]
    assert {spans[birth] for birth in range(1962, 1975)} == {84}


def test_a_claim_at_fra_is_paid_in_full():
    assert _retired(804, 1960, at_fra=True) == 1
    assert _retired(804, 1960) == 1
    assert _retired(798, 1957, at_fra=True) == 1
    # Without the flag, the 66th birthday is 12 months early.
    assert _retired(792, 1960) == F(14, 15)


@pytest.mark.parametrize(
    "month, birth", [(792, 1960), (816, 1960), (792, 1957)]
)
def test_a_claim_marked_at_fra_in_another_month_is_refused(month, birth):
    _refused("AT_FRA_BUT_ANOTHER_MONTH", _retired, month, birth, at_fra=True)


def test_births_on_the_first_count_from_the_month_before():
    # Born on 1 June 1964, a claim in June 2026: age 0 came in May.
    start = arf.age_attainment_month(date(1964, 6, 1), 0)
    month = 12 * (2026 - start.year) + 6 - start.month
    assert month == 745
    factor = _retired(month, 1964)
    assert factor == 1 - 36 * F(5, 900) - 23 * F(5, 1200)
    assert round(float(factor), 4) == 0.7042
    assert _retired(744, 1964) == F(7, 10)


@pytest.mark.parametrize(
    "name",
    [
        "CLAIM_AT_BIRTHDAY_MONTH",
        "CREDITS_COUNTED_AT_ONCE",
        "DEATH_AT_BIRTHDAY_MONTH",
    ],
)
def test_the_three_labels(name):
    assert name in rules.__all__
    assert getattr(rules, name) == name


def test_a_claim_at_63_with_fra_66():
    month = rules.birthday_month(1945, 2008)
    assert month == 756
    assert _retired(month, 1945) == F(4, 5)


# Insured status ---------------------------------------------------------------


def test_quarters_needed_at_death():
    assert rules.quarters_needed_at_death(1963, 2008) == 23
    assert rules.quarters_needed_at_death(1963, 2030) == 40
    assert rules.quarters_needed_at_death(1929, 2000) == 40
    assert rules.quarters_needed_at_death(1920, 2000) == 31
    assert rules.quarters_needed_at_death(1990, 2013) == 6


def _at_death(quarters, death_year, disability_period=False):
    return rules.fully_insured_at_death(
        quarters,
        birth_year=1963,
        death_year=death_year,
        disability_period=disability_period,
    )


def test_a_widow_is_paid_only_on_an_insured_record():
    answer = rules.InsuredAnswer
    assert _at_death(36, 2030) is answer.NO
    assert _at_death(36, 2008) is answer.YES
    assert _at_death(40, 2030) is answer.YES
    assert _at_death(None, 2030) is answer.UNKNOWN
    assert _at_death(36, 2030, disability_period=True) is answer.UNKNOWN
    assert _at_death(40, 2030, disability_period=True) is answer.YES
    assert _at_death(5, 2030, disability_period=True) is answer.NO


def test_the_insured_function_gets_the_question_and_must_answer_by_name():
    asked = []

    def insured(person_id, month, test):
        asked.append((person_id, month, test))
        return rules.InsuredAnswer.NO

    test = next(iter(rules.InsuredTest))
    assert rules.ask_insured(insured, 7, 804, test) is rules.InsuredAnswer.NO
    assert asked == [(7, 804, test)]
    for wrong in (True, None, "yes"):
        _refused(
            "INSURED_ANSWER_INVALID",
            rules.ask_insured,
            lambda *_, wrong=wrong: wrong,
            7,
            804,
            test,
        )
    _refused(
        "INSURED_TEST_INVALID", rules.ask_insured, insured, 7, 804, "old age"
    )


ANSWERS = tuple(rules.InsuredAnswer)
QUESTIONS = tuple(rules.InsuredTest)


@pytest.mark.parametrize("asked", QUESTIONS)
@pytest.mark.parametrize("answer", ANSWERS)
@pytest.mark.parametrize("others", ANSWERS)
def test_each_question_gets_its_own_answer(asked, answer, others):
    # Such as a worker who is fully insured and not insured for disability.
    worker = dict.fromkeys(QUESTIONS, others) | {asked: answer}

    def insured(person_id, month, test):
        return worker[test]

    assert rules.ask_insured(insured, 7, 804, asked) is answer
    for test in QUESTIONS:
        if test is not asked:
            assert rules.ask_insured(insured, 7, 804, test) is others


def test_a_late_entrant_who_dies_insured_leaves_the_whole_basic_amount():
    # 38 quarters through 2024 and 2 more by the death in 2025.
    answer = rules.fully_insured_at_death(
        40, birth_year=1960, death_year=2025, disability_period=False
    )
    assert answer is rules.InsuredAnswer.YES
    month = rules.birthday_month(1960, 2025)
    assert _unclaimed(month, 1960, insured=783, known=False) == 1


# The number of years behind the PIA --------------------------------------------


def test_an_award_and_a_death_at_45_count_19_and_18_years():
    # The benefit calculator hands these dates on; the formula is there.
    years = statutory_aime.benefit_computation_years
    assert years(1990, disability_year=2035) == 19
    assert years(1990, death_year=2035) == 18
    assert years(1990) == 35


# Refusals ---------------------------------------------------------------------


@pytest.mark.parametrize("value", [744.5, 744.0, True, -1, "744", None])
def test_months_must_be_whole(value):
    _refused("MONTHS_NOT_WHOLE", _retired, value, 1960)
    _refused("MONTHS_NOT_WHOLE", _unclaimed, value, 1960)
    _refused("MONTHS_NOT_WHOLE", _disabled, 744, value)
    _refused("MONTHS_NOT_WHOLE", _extra, 1, 1, 1, 1, value)
    _refused("MONTHS_NOT_WHOLE", _retired, 750, 1960, insured=value)
    _refused("MONTHS_NOT_WHOLE", _unclaimed, 750, 1960, insured=value)
    if value is not None:
        _refused("MONTHS_NOT_WHOLE", _disabled, value, 800)


@pytest.mark.parametrize("value", [None, float("nan"), "no", 1])
def test_a_missing_yes_or_no_is_refused(value):
    # NaN would read as a claim at FRA, None as no period of disability.
    _refused("FLAG_INVALID", _retired, 792, 1960, at_fra=value)
    _refused("FLAG_INVALID", _at_death, 36, 2030, disability_period=value)
    _refused("FLAG_INVALID", _extra, 2_000, 600, 600, 600, 36, value)
    assert _retired(804, 1960, at_fra=np.bool_(True)) == 1


def test_numpy_months_and_amounts_give_the_same_exact_result():
    assert _retired(np.int64(750), 1960) == _retired(750, 1960)
    for first in (True, False):
        result = _extra(
            np.float64(2_000), 600, 600, np.int64(600), np.int64(5), first
        )
        assert type(result) is F
        assert result == _extra(2_000, 600, 600, 600, 5, first)


def test_refusals_by_name():
    _refused("CLAIM_BEFORE_62", _retired, 743, 1960)
    _refused("CLAIM_BEFORE_62", _disabled, 743, 756)
    _refused("AWARD_BEFORE_62", _disabled, 600, 700)
    _refused("AWARD_AFTER_FRA", _disabled, 810, 820)
    _refused("DEATH_BEFORE_62", _unclaimed, 743, 1960)
    _refused("CREDITS_BEFORE_1917", _retired, 840, 1916)
    _refused("BIRTH_BEFORE_1913", rules.quarters_needed_at_death, 1912, 1980)
    _refused("MONTHS_NOT_WHOLE", rules.birthday_month, 1960, 1950)
    for bad in (-1, float("nan"), float("inf"), "5", None, True):
        _refused("AMOUNT_INVALID", _extra, bad, 1, 1, 1, 0)
    _refused("OWN_PAID_BELOW_BASE", _extra, 2_000, 600, 500, 501, 0)


def _every_year(value):
    """Each function that takes a year, with ``value`` in its place."""
    needed = rules.quarters_needed_at_death
    return (
        lambda: _retired(750, value),
        lambda: _disabled(744, 756, value),
        lambda: _disabled(None, 756, value),
        lambda: _unclaimed(830, value),
        lambda: rules.survivor_span(value, PARAMS),
        lambda: rules.birthday_month(value, 2020),
        lambda: rules.birthday_month(1950, value),
        lambda: needed(value, 2020),
        lambda: needed(1950, value),
    )


@pytest.mark.parametrize(
    "value",
    [
        *(None, True, float("nan"), "1960", " ", 1960.0, 1960.5, 0, 10_000),
        *(np.float64(1960), np.timedelta64(1960, "Y"), pd.NA, np.ma.masked),
    ],
)
def test_years_must_be_whole_and_there(value):
    # A missing year of death read as a worker who lived to 62, and the
    # text "1960" and 1960.5 gave a widow's span.
    for ask in _every_year(value):
        _refused("YEAR_INVALID", ask)


@pytest.mark.parametrize("kind", [np.int16, np.uint16, np.int64])
def test_numpy_years_count_like_plain_ones(kind):
    plain, numpy = _every_year(1960), _every_year(kind(1960))
    for one, other in zip(plain, numpy, strict=True):
        assert one() == other()
        assert type(one()) is type(other())
    # An unsigned year wraps around below zero.
    _refused("MONTHS_NOT_WHOLE", rules.birthday_month, kind(1960), kind(1950))


def test_a_length_of_time_is_no_number():
    months = np.timedelta64(750, "M")
    _refused("MONTHS_NOT_WHOLE", _retired, months, 1960)
    _refused("AMOUNT_INVALID", _extra, months, 1, 1, 1, 0)


def test_a_fraction_of_narrow_numbers_stays_exact():
    small = F(np.int16(30_000), np.int16(7))
    result = _extra(small, small / 9, 0, 0, np.int8(59))
    plain = F(30_000, 7)
    assert result == _extra(plain, plain / 9, 0, 0, 59)
    assert type(result.numerator) is int


def test_births_that_the_parameters_do_not_cover():
    code = "BIRTH_YEAR_NOT_COVERED"
    _refused(code, _retired, 750, 1899)
    _refused(code, _disabled, 744, 756, 1899)
    _refused(code, _unclaimed, 830, 1899)
    bare = dataclasses.replace(PARAMS, delayed_credit_by_birth_year=[])
    _refused(code, _retired, 830, 1960, params=bare)
    _refused(code, _unclaimed, 830, 1960, params=bare)


def test_widows_of_the_older_rules_are_refused():
    # Born before 1911 their full age was 62; for 1911 the sources differ.
    for birth in (1899, 1901, 1902, 1909, 1910, 1911):
        _refused("BIRTH_YEAR_NOT_COVERED", rules.survivor_span, birth, PARAMS)
    assert rules.survivor_span(1912, PARAMS) == 60
    assert rules.survivor_span(1939, PARAMS) == 60
    # The retirement earnings code: 62 for 1910, a refusal for 1911, 65.
    widow = arf.ARFBenefitKind.WIDOW

    def full_age(birth):
        born = date(birth, 6, 15)
        month = arf.full_retirement_age_month(born, widow, PARAMS)
        return 12 * (month.year - birth) + month.month - 6

    assert full_age(1910) == 744
    with pytest.raises(arf.ARFConfigurationUnsupported):
        full_age(1911)
    assert full_age(1912) == 780


def test_spans_agree_with_the_family_code_by_date_of_birth():
    for birth in range(1912, 1975):
        assert rules.survivor_span(
            birth, PARAMS
        ) == g.widow_reduction_period_months(date(birth, 6, 15))


def test_schedules_in_the_wrong_order_are_refused():
    code = "SCHEDULE_OUT_OF_ORDER"
    # The last row that fits would give 1.075 to somebody born in 1960.
    credit = [(1941, 0.075), (1943, 0.08)]

    def params(field, rows):
        return dataclasses.replace(PARAMS, **{field: rows})

    good = params("delayed_credit_by_birth_year", credit)
    middle = [(1941, 0.075), (1945, 0.08), (1943, 0.08)]
    for factor in (_retired, _unclaimed):
        assert factor(816, 1960, params=good) == F(108, 100)
        for rows in (credit[::-1], [credit[1], credit[1]], middle):
            bad = params("delayed_credit_by_birth_year", rows)
            _refused(code, factor, 816, 1960, params=bad)
            # A claim at full retirement age reads no credits.
            assert factor(804, 1960, params=bad) == 1
    # The same with retirement ages: 65 for somebody born in 1960.
    bad = params("fra_months_by_birth_year", [(1960, 804), (1900, 780)])
    _refused(code, _retired, 804, 1960, params=bad)
    _refused(code, _unclaimed, 804, 1960, params=bad)
    _refused(code, rules.survivor_span, 1962, bad)
    _refused(
        code,
        rules.disabled_after_claim_factor,
        744,
        756,
        birth_year=1960,
        params=bad,
    )


@pytest.mark.parametrize("missing", [None, float("nan"), pd.NA])
def test_a_schedule_with_a_missing_year_or_age_is_refused(missing):
    def ages(rows):
        return dataclasses.replace(PARAMS, fra_months_by_birth_year=rows)

    # ``SSAParameters`` itself takes None for a year without a row.
    code = "BIRTH_YEAR_NOT_COVERED" if missing is None else "MONTHS_NOT_WHOLE"
    for factor in (_retired, _unclaimed):
        no_age = ages([(1900, missing)])
        _refused(code, factor, 816, 1960, params=no_age)
        for rows in ([(missing, 804)], [(1900, 780), (missing, 804)]):
            _refused(
                "SCHEDULE_OUT_OF_ORDER", factor, 816, 1960, params=ages(rows)
            )
    credits = dataclasses.replace(
        PARAMS, delayed_credit_by_birth_year=[(1917, missing)]
    )
    code = "BIRTH_YEAR_NOT_COVERED" if missing is None else "AMOUNT_INVALID"
    _refused(code, _unclaimed, 816, 1960, params=credits)


def test_a_claim_after_70_never_costs_anything():
    # A retirement age past 70 would make the credits negative.
    late = dataclasses.replace(PARAMS, fra_months_by_birth_year=[(1900, 852)])
    assert _retired(860, 1960, params=late) == 1
    assert _unclaimed(860, 1960, params=late) == 1


@pytest.mark.parametrize("claim, award", [(100, 50), (743, 740), (743, 743)])
def test_a_claim_before_62_is_refused_after_an_award_too(claim, award):
    _refused("CLAIM_BEFORE_62", _disabled, claim, award)


def test_the_edges_of_62_of_an_award_and_of_the_quarters():
    _refused("CLAIM_BEFORE_62", _disabled, 743, 744)
    _refused("AWARD_BEFORE_62", _disabled, 742, 743)
    # A claim one month after the award leaves no cut.
    assert _disabled(745, 744) == 1
    assert _disabled(744, 745) == 1 - F(5, 900)
    assert rules.birthday_month(1960, 2080) == 1_440
    assert rules.quarters_needed_at_death(1913, 1980) == 24
    # With a period of disability, 6 quarters can be enough and 5 can't.
    unknown = rules.InsuredAnswer.UNKNOWN
    assert _at_death(6, 2030, disability_period=True) is unknown


def test_a_month_of_age_is_no_number_of_months_early():
    # 25 percent for 36 months and 10 for the 24 others.
    for first in (True, False):
        assert _extra(2_000, 0, 0, 0, 60, first) == 650
        for months in (61, 744):
            _refused(
                "MONTHS_EARLY_TOO_MANY", _extra, 2_000, 0, 0, 0, months, first
            )


@pytest.mark.parametrize(
    "person", [None, True, float("nan"), 1.0, "", " ", "\t", (1, 2), pd.NA]
)
def test_the_insured_function_is_asked_about_a_person_only(person):
    asked = []
    test = rules.InsuredTest.FULLY
    _refused(
        "PERSON_ID_INVALID", rules.ask_insured, asked.append, person, 804, test
    )
    assert asked == []


def test_a_death_before_the_birth_is_refused():
    needed = rules.quarters_needed_at_death
    _refused("DEATH_BEFORE_BIRTH", needed, 1960, 1959)
    assert needed(1960, 1960) == 6
    # The year of turning 62 and later ones add nothing.
    assert needed(1920, 1981) == 30
    assert needed(1920, 1982) == needed(1920, 1983) == 31


def test_messages_hold_no_month_of_the_person():
    with pytest.raises(rules.BenefitRuleError) as caught:
        _retired(792, 1957, at_fra=True)
    assert "792" not in str(caught.value) and "798" not in str(caught.value)


# Properties -------------------------------------------------------------------


@pytest.mark.parametrize("birth", [1943, 1955, 1957, 1959, 1960, 1975])
def test_the_cut_after_an_award_lies_between_and_grows_with_the_wait(birth):
    fra = PARAMS.fra_months(birth)
    for claim in range(744, fra):
        factors = [
            _disabled(claim, award, birth) for award in range(claim, fra + 1)
        ]
        assert factors[0] == 1
        assert factors[-1] == _retired(claim, birth)
        assert all(a > b for a, b in zip(factors, factors[1:], strict=False))


@pytest.mark.parametrize("birth", range(1917, 1975))
def test_factors_agree_with_the_float_reference(birth):
    fra = PARAMS.fra_months(birth)
    for claim in range(744, 850):
        expected = (
            1
            - benefits.early_reduction(max(0, fra - claim), PARAMS)
            + delayed.delayed_credit(claim - fra, birth, PARAMS)
        )
        assert float(_retired(claim, birth)) == pytest.approx(
            expected, abs=1e-5
        )


def test_a_couple_that_claims_at_fra_gets_the_larger_of_hers_and_half():
    draw = random.Random(20261224)
    for _ in range(300):
        his, hers = draw.randrange(1, 40_000), draw.randrange(0, 40_000)
        his, hers = F(his, 10), F(hers, 10)
        half = g.floor_dime(his / 2)
        for first in (True, False):
            extra = _extra(his, hers, hers, hers, 0, first)
            assert his + hers + extra == his + max(hers, half)


def test_the_span_goes_by_the_schedule_two_births_earlier():
    for birth in range(1912, 1975):
        assert (
            rules.survivor_span(birth, PARAMS)
            == PARAMS.fra_months(birth - 2) - 720
        )


# An independent check against the family benefit code ---------------------------


@pytest.mark.parametrize("own_first", [True, False])
def test_drawn_couples_agree_with_the_family_code_but_for_its_dimes(own_first):
    month = g.YearMonth(2024, 12)
    draw = random.Random(1)
    paid = reduced = credited = ended = 0
    for _ in range(200):
        birth = draw.choice([1943, 1948, 1950, 1954])
        fra = PARAMS.fra_months(birth)
        his = F(draw.randrange(10_000, 40_000), 10)
        hers = F(draw.randrange(1_000, 15_000), 10)
        # The own claim, and that for the spouse's benefit: the same month
        # or a later one if the own benefit began first, else an earlier.
        own_claim = draw.choice([draw.randrange(745, 841), fra])
        months = (own_claim, 841) if own_first else (744, own_claim)
        spouse_claim = draw.choice([draw.randrange(*months), months[0]])
        early, late = max(0, fra - own_claim), max(0, own_claim - fra)
        spouse_early = max(0, fra - spouse_claim)
        own = g.OwnBenefit(
            g.OwnBenefitKind.OLD_AGE,
            hers,
            reduction_months=early,
            delayed_credit_months=late,
            birth_year=birth,
        )
        state = g.RecordState(
            g.FamilyKind.RETIREMENT,
            his,
            g.retirement_survivor_family_maximum(
                his, eligibility_year=2015, params=PARAMS
            ),
            worker=g.OwnBenefit(g.OwnBenefitKind.OLD_AGE, his),
        )
        spouse = g.Beneficiary(
            "spouse",
            g.Role.SPOUSE,
            reduction_months=spouse_early,
            own_benefit=own,
            own_benefit_first=own_first,
            birth_year=birth,
        )
        result = g.family_benefits(
            state,
            [spouse],
            payment_month=month,
            params=PARAMS,
            standalone=True,
        )
        without, with_credits = g.worker_age_adjusted(
            hers, early, late, birth, PARAMS
        )
        extra = _extra(
            his, hers, with_credits, without, spouse_early, own_first
        )
        theirs = result.by_id()["spouse"].auxiliary_payable
        # The family code takes the last amount down to a dime as well.
        assert theirs == g.floor_dime(extra)
        paid += extra > 0
        reduced += extra > 0 and spouse_early > 0
        credited += extra > 0 and late > 0
        ended += 2 * hers >= his and with_credits < his / 2
    assert paid > 40 and reduced > 10 and credited > 10 and ended > 0


def test_drawn_widows_agree_with_the_family_code_but_for_its_dimes():
    month = g.YearMonth(2030, 12)
    draw = random.Random(2)
    credited = reduced = 0
    for _ in range(100):
        born, widow_born = draw.randrange(1943, 1961), draw.randrange(
            1945, 1963
        )
        pia = F(draw.randrange(5_000, 40_000), 10)
        factor = _unclaimed(draw.randrange(744, 860), born)
        basis = g.floor_dime(pia * factor)
        span = rules.survivor_span(widow_born, PARAMS)
        months = draw.randrange(0, span + 1)
        state = g.RecordState(
            g.FamilyKind.SURVIVOR,
            pia,
            g.retirement_survivor_family_maximum(
                pia, eligibility_year=2015, params=PARAMS
            ),
            widow_drc_savings_clause=False,
            insured_at_death=g.InsuredAtDeath.FULLY,
        )
        widow = g.Beneficiary(
            "widow",
            g.Role.WIDOW,
            reduction_months=months,
            reduction_period_months=span,
            original_benefit_basis=basis,
            birth_year=widow_born,
        )
        result = g.family_benefits(
            state,
            [widow],
            payment_month=month,
            params=PARAMS,
            standalone=True,
        )
        cut = F(285, 1000) * months / span
        theirs = result.by_id()["widow"].auxiliary_payable
        assert 0 <= basis * (1 - cut) - theirs < F(1, 10)
        credited += factor > 1
        reduced += months > 0
    assert credited > 15 and reduced > 80
