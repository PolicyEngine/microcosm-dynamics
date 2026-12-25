"""Hand cases of the calculator with the law's rules; all people invented."""

from __future__ import annotations

import random
from dataclasses import replace
from fractions import Fraction as F

import pandas as pd
import pytest

from populace_dynamics import benefit_rules as rules
from populace_dynamics import current_benefits as current
from populace_dynamics.career_coverage import (
    Career,
    NoCareer,
    NoCareerReason,
    Person,
)
from populace_dynamics.cola_track_a.benefits import (
    BenefitContext,
    StateLookups,
    reference_benefit_rows,
)
from populace_dynamics.cola_track_a.config import REGISTERED_ROWS, TrackAConfig
from populace_dynamics.cola_track_a.opening import (
    OpeningStockRecord,
    TrackACohort,
)
from populace_dynamics.engine.loop import ProjectionResult
from populace_dynamics.estimates.parameters import COLASeries
from populace_dynamics.track_b import gross_benefits as g

from .track_b_gross_benefit_support import published_nawi, ssa_params

YES = rules.InsuredAnswer.YES
NO = rules.InsuredAnswer.NO
UNKNOWN = rules.InsuredAnswer.UNKNOWN
AGAIN = "claims_again_when_insured"
#: Wages stand still and every PIA factor is 1, so the PIA is the average
#: monthly pay of the best 35 years.
FLAT = ssa_params(
    nawi=dict.fromkeys(range(1951, 2060), 100.0),
    wage_base={1951: 1e9},
    pia_factors=(1.0, 1.0, 1.0),
)


def _everybody(person_id, month, test):
    return YES


def _wages():
    """Published average wages, then 3.17 percent more each year."""
    nawi = dict(published_nawi())
    for year in range(2025, 2060):
        nawi[year] = nawi[year - 1] * 1.0317
    return nawi


WAGES = _wages()
AT_WAGES = ssa_params(nawi=WAGES, wage_base={1951: 1e9})


def person(pid, birth, **facts):
    return {"person_id": pid, "birth": birth, **facts}


def career(pid, birth, years):
    return Career(
        person=Person(pid, birth, "female", 1.0),
        years=dict(years),
        share_known=F(1),
        share_filled=F(0),
        share_projected=F(0),
        labels=(),
        unknown_outside=(),
    )


def no_career(pid, birth, reason):
    return NoCareer(
        Person(pid, birth, "female", 1.0), reason, F(0), F(0), F(0)
    )


def pay(pid, birth, pia):
    """35 years that give this PIA under ``FLAT``."""
    first = birth + 22
    return career(
        pid, birth, dict.fromkeys(range(first, first + 35), 12.0 * pia)
    )


def world(people, reference, *, careers, opening=None, drop=(), wave=2011):
    """The last state of each person, as the projection leaves it."""
    persons, by_year = [], {reference: []}
    for item in people:
        birth, death = item["birth"], item.get("death")
        persons.append(
            {
                "person_id": item["person_id"],
                "birth_year": birth,
                "opening_status": item.get("status", "nonrecipient"),
                "family_unit_id": 1,
                "ss_receipt_opening": False,
                **item.get("table", {}),
            }
        )
        award = item.get("award")
        conversion = item.get("conversion")
        by_year.setdefault(
            reference if death is None else death - 1, []
        ).append(
            {
                "person_id": item["person_id"],
                "birth_year": birth,
                "weight": 1.0,
                "di_entitled": award is not None and conversion is None,
                "di_award_year": award,
                "di_recovery_year": None,
                "di_conversion_year": conversion,
                "claimed": item.get("claim_year") is not None,
                "claim_year": item.get("claim_year"),
                "claim_age_months": item.get("months"),
                "claim_at_fra": item.get("at_fra", False),
                "marital_status": item.get("marital", "single"),
                "spouse_person_id": item.get("spouse"),
                "late_spouse_person_id": item.get("late"),
                "widowhood_year": item.get("widowhood"),
                **item.get("state", {}),
            }
        )
    slices = tuple(
        pd.DataFrame(rows).assign(year=year).drop(columns=list(drop))
        for year, rows in sorted(by_year.items())
    )
    everybody = pd.DataFrame({"person_id": [p["person_id"] for p in people]})
    cohort = TrackACohort(
        pd.DataFrame(persons),
        careers,
        everybody,
        opening or {},
        "invented",
        ("INVENTED DATA - NOT A COMPARISON",),
        {},
        anchor_wave=wave,
    )
    return cohort, ProjectionResult(slices, (), 0)


def _context(cohort, reference, params, cola):
    return BenefitContext(
        cohort,
        params,
        COLASeries(dict.fromkeys(range(1970, 2060), cola), {"invented": True}),
        TrackAConfig(reference_year=reference, annual_reduction=0.0),
    )


def benefits(
    people,
    careers,
    reference,
    *,
    params=FLAT,
    insured=_everybody,
    insured_after_claim=AGAIN,
    cola=0.0,
    **kwargs,
):
    """Rows by person and the counters."""
    cohort, result = world(people, reference, careers={}, **kwargs)
    rows, counters = current.current_benefit_rows(
        result,
        draw=0,
        row=REGISTERED_ROWS["R0"],
        context=_context(cohort, reference, params, cola),
        careers=careers,
        insured=insured,
        insured_after_claim=insured_after_claim,
    )
    return {row["person_id"]: row for row in rows}, counters


def monthly(rows, pid):
    return round(rows[pid]["benefit_base"] / 12, 2) if pid in rows else None


def _refused(code, *args, **kwargs):
    with pytest.raises(rules.BenefitRuleError) as caught:
        benefits(*args, **kwargs)
    assert caught.value.code == code


# Hand cases -----------------------------------------------------------------


@pytest.mark.parametrize("conversion", [None, 2027])
@pytest.mark.parametrize(
    "award, amount", [(2023, 1866.6), (2024, 1733.3), (2025, 1600.0)]
)
def test_an_award_after_an_early_claim_keeps_the_cut(
    award, amount, conversion
):
    he = person(
        1,
        1960,
        claim_year=2022,
        months=744,
        award=award,
        conversion=conversion,
    )
    rows, _ = benefits([he], {1: pay(1, 1960, 2_000)}, 2030)
    assert monthly(rows, 1) == amount


def test_an_open_plan_during_an_award_is_no_claim():
    # The claiming step leaves the planned month beside ``claimed`` False.
    he = person(1, 1960, months=744, award=2023)
    rows, _ = benefits([he], {1: pay(1, 1960, 2_000)}, 2024)
    assert monthly(rows, 1) == 2_000


def test_a_conversion_is_a_claim_at_fra_without_a_month():
    he = person(
        1, 1960, claim_year=2027, award=2023, conversion=2027, at_fra=None
    )
    rows, _ = benefits([he], {1: pay(1, 1960, 2_000)}, 2030)
    assert monthly(rows, 1) == 2_000


def couple(his, hers, birth, her_months, her_year, his_year, **facts):
    fra = FLAT.fra_months(birth)
    people = [
        person(
            1,
            birth,
            claim_year=his_year,
            months=fra,
            at_fra=True,
            marital="married",
            spouse=2,
        ),
        person(
            2,
            birth,
            claim_year=her_year,
            months=her_months,
            marital="married",
            spouse=1,
            **facts,
        ),
    ]
    return people, {1: pay(1, birth, his), 2: pay(2, birth, hers)}


def test_delayed_credits_end_a_small_spouse_part():
    people, careers = couple(2_000, 900, 1960, 840, 2030, 2027)
    rows, _ = benefits(people, careers, 2031)
    assert monthly(rows, 1) + monthly(rows, 2) == 3_116
    assert "spouse" not in rows[2]["benefit_components"]


def test_delayed_credits_lower_a_larger_spouse_part():
    people, careers = couple(2_400, 1_000, 1950, 816, 2018, 2016)
    rows, counters = benefits(people, careers, 2020)
    assert monthly(rows, 1) + monthly(rows, 2) == 3_600
    assert rows[2]["benefit_components"]["spouse"]["base"] == 480
    assert counters["spouse_excess_paid"] == 1


def widow(birth, widowhood, pia, *, his_birth, his=None, **facts):
    he = person(1, his_birth, death=widowhood, **(his or {}))
    she = person(
        2, birth, marital="widowed", late=1, widowhood=widowhood, **facts
    )
    careers = {1: pay(1, his_birth, pia), 2: pay(2, birth, 100)}
    return [he, she], careers


@pytest.mark.parametrize(
    "birth, death, pia, amount",
    [(1955, 2024, 2_359, 2893.7), (1956, 2025, 2_000, 2426.6)],
)
def test_a_widow_gets_the_credits_of_a_worker_who_never_claimed(
    birth, death, pia, amount
):
    people, careers = widow(birth, death, pia, his_birth=birth)
    rows, counters = benefits(people, careers, 2030)
    assert monthly(rows, 2) == amount
    assert counters[rules.DEATH_AT_BIRTHDAY_MONTH] == 1


def test_credits_of_an_unclaimed_worker_run_to_70():
    # Born 1940, FRA 786: 54 months at 7 percent a year, not 48.
    people, careers = widow(1945, 2012, 2_000, his_birth=1940)
    rows, _ = benefits(people, careers, 2015)
    assert monthly(rows, 2) == 2_630


@pytest.mark.parametrize(
    "birth, year, amount",
    [
        (1950, 2010, 1430.0),
        (1950, 2013, 1715.0),
        (1950, 2016, 2000.0),
        (1959, 2025, 1956.1),
        (1962, 2028, 1918.5),
    ],
)
def test_the_widows_cut_goes_by_her_own_year_of_birth(birth, year, amount):
    # He claimed at his full retirement age before the start: factor 1.
    his = {"claim_year": 2009, "at_fra": True}
    people, careers = widow(birth, year, 2_000, his_birth=1943, his=his)
    rows, _ = benefits(people, careers, 2030)
    assert monthly(rows, 2) == amount


def test_a_claim_at_fra_is_paid_in_full():
    her = person(1, 1960, claim_year=2027, months=804, at_fra=True)
    rows, _ = benefits([her], {1: pay(1, 1960, 2_000)}, 2030)
    assert monthly(rows, 1) == 2_000


def test_a_claim_before_the_start_takes_the_birthday_month_and_says_so():
    # Born 1945, FRA 66, claimed at 63.
    him = person(1, 1945, claim_year=2008)
    rows, counters = benefits([him], {1: pay(1, 1945, 2_000)}, 2020)
    assert monthly(rows, 1) == 1_600
    assert counters[rules.CLAIM_AT_BIRTHDAY_MONTH] == 1


def test_the_label_counts_people_and_not_questions():
    # He is asked about for himself and again for her extra.
    people, careers = couple(2_000, 500, 1945, None, 2008, 2008)
    people[0].update(months=None, at_fra=False)
    _, counters = benefits(people, careers, 2020)
    assert counters[rules.CLAIM_AT_BIRTHDAY_MONTH] == 2


def test_births_on_1_january_belong_to_the_year_before():
    # FRA is 802 for births in 1959, and the claiming step says so too.
    day = {"birth_month": 1, "birth_day": 1}
    her = person(1, 1960, claim_year=2026, months=802, at_fra=True, state=day)
    rows, _ = benefits([her], {1: pay(1, 1960, 2_000)}, 2030)
    assert monthly(rows, 1) == 2_000
    # Without a month and day the birth year stands.
    her.update(months=804, state={"birth_month": pd.NA, "birth_day": pd.NA})
    rows, _ = benefits([her], {1: pay(1, 1960, 2_000)}, 2030)
    assert monthly(rows, 1) == 2_000


def test_credits_of_the_filing_year_are_counted_at_once_and_named():
    label = current.CREDITS_COUNTED_AT_ONCE
    her = person(1, 1960, claim_year=2029, months=828)
    careers = {1: pay(1, 1960, 1_000)}
    assert benefits([her], careers, 2029)[1][label] == 1
    assert benefits([her], careers, 2030)[1][label] == 0
    at_70 = person(1, 1960, claim_year=2030, months=840)
    assert benefits([at_70], careers, 2030)[1][label] == 0


# The years behind the PIA -----------------------------------------------------


def _average_pay(pid, birth, first, last):
    return career(
        pid, birth, {year: WAGES[year] for year in range(first, last + 1)}
    )


@pytest.mark.parametrize(
    "first, amount, before", [(2012, 3457.5, 2610.2), (2017, 3327.9, 2257.8)]
)
def test_an_award_at_45_counts_19_years(first, amount, before):
    # On the brief's own wages: 3,457.80 for 2,610.40, 3,327.90 for 2,258.10.
    his = _average_pay(1, 1990, first, 2034)
    he = person(1, 1990, award=2035)
    rows, _ = benefits([he], {1: his}, 2035, params=AT_WAGES)
    assert monthly(rows, 1) == amount
    cohort, result = world([he], 2035, careers={1: dict(his.years)})
    old, _ = reference_benefit_rows(
        result,
        draw=0,
        row=REGISTERED_ROWS["R0"],
        context=_context(cohort, 2035, AT_WAGES, 0.0),
    )
    assert round(old[0]["benefit_base"] / 12, 2) == before


def test_a_death_at_45_counts_18_years():
    people, careers = widow(1973, 2035, 1, his_birth=1990)
    careers[1] = _average_pay(1, 1990, 2012, 2034)
    rows, _ = benefits(people, careers, 2040, params=AT_WAGES)
    # 3,457.80 of his, at her 62 in 2035: 60 of 84 months early.
    assert monthly(rows, 2) == float(
        g.floor_dime(F("3457.8") * (1 - F(285, 1000) * 60 / 84))
    )


def test_pay_after_the_reference_year_or_a_death_never_counts():
    years = dict.fromkeys(range(1982, 2017), 12_000.0)
    her = person(1, 1960, claim_year=2027, months=804, at_fra=True)
    more = career(1, 1960, {**years, 2030: 900_000.0, 2031: 900_000.0})
    rows, _ = benefits([her], {1: more}, 2030)
    assert monthly(rows, 1) == 1_000
    people, careers = widow(1955, 2024, 1_000, his_birth=1955)
    late = {**careers[1].years, 2025: 900_000.0}
    assert (
        benefits(people, {**careers, 1: career(1, 1955, late)}, 2030)[0]
        == benefits(people, careers, 2030)[0]
    )


def test_pay_before_1951_is_left_out_and_older_births_count_fewer_years():
    # Born 1926: 62 in 1988, 37 years after 1950 and before it, less 5 is 32.
    years = dict.fromkeys(range(1948, 1988), 12_000.0)
    him = person(1, 1926, claim_year=1991, at_fra=True)
    rows, _ = benefits([him], {1: career(1, 1926, years)}, 2012)
    assert monthly(rows, 1) == 1_000


# Who is insured ---------------------------------------------------------------


def _by_quarters(quarters):
    """Answers for people born in 1963, by quarters of coverage."""

    def insured(person_id, month, test):
        assert test is rules.InsuredTest.FULLY
        return rules.fully_insured_at_death(
            quarters.get(person_id, 40),
            birth_year=1963,
            death_year=1963 + month // 12,
            disability_period=False,
        )

    return insured


def test_nine_years_of_pay_give_no_benefit_and_ten_do():
    her = person(1, 1963, claim_year=2030, months=804, at_fra=True)
    careers = {1: _average_pay(1, 1963, 1985, 1993)}
    nine, counters = benefits(
        [her], careers, 2030, params=AT_WAGES, insured=_by_quarters({1: 36})
    )
    assert nine == {}
    assert counters["not_insured"] == 1
    ten, _ = benefits(
        [her], careers, 2030, params=AT_WAGES, insured=_by_quarters({1: 40})
    )
    assert ten[1]["benefit_base"] > 0


@pytest.mark.parametrize("death, paid", [(2030, False), (2008, True)])
def test_a_widow_is_paid_only_on_an_insured_record(death, paid):
    # 36 quarters are too few at 67, and at 45 only 23 are needed.
    people, careers = widow(1963, death, 1_000, his_birth=1963)
    rows, _ = benefits(people, careers, 2031, insured=_by_quarters({1: 36}))
    assert (2 in rows) is paid


def test_a_spouse_gets_nothing_from_an_uninsured_record():
    people, careers = couple(2_000, 500, 1960, 804, 2027, 2027)
    rows, _ = benefits(
        people,
        careers,
        2030,
        insured=lambda pid, month, test: NO if pid == 1 else YES,
    )
    assert monthly(rows, 2) == 500
    # He isn't insured, and still gets half of hers.
    assert set(rows[1]["benefit_components"]) == {"spouse"}
    assert monthly(rows, 1) == 250


def test_an_uninsured_spouse_still_gets_half():
    people, careers = couple(2_000, 500, 1960, 804, 2027, 2027)
    rows, _ = benefits(
        people,
        careers,
        2030,
        insured=lambda pid, month, test: NO if pid == 2 else YES,
    )
    assert monthly(rows, 2) == 1_000
    assert set(rows[2]["benefit_components"]) == {"spouse"}


def test_an_unknown_answer_gives_no_amount_and_is_counted():
    people, careers = couple(2_000, 500, 1960, 804, 2027, 2027)
    for unknown, left in ((1, {2}), (2, {1})):
        rows, counters = benefits(
            people,
            careers,
            2030,
            insured=lambda pid, month, test, unknown=unknown: (
                UNKNOWN if pid == unknown else YES
            ),
        )
        assert set(rows) == left
        assert counters["insured_unknown"] == 1
    assert monthly(rows, 1) == 2_000


JANUARY_2 = {"birth_month": 1, "birth_day": 2}


def _insured_from(first, *people, before=NO):
    """These people, or everybody, are insured from a month of age on."""

    def insured(person_id, month, test):
        if people and person_id not in people:
            return YES
        return YES if month >= first else before

    return insured


@pytest.mark.parametrize(
    "first, amount",
    [
        # One month later: 36 x 5/9 and 23 x 5/12 percent.
        (745, 704.1),
        # July 2023, at 63 and a half: 36 x 5/9 and 6 x 5/12 percent.
        (762, 775.0),
        # January 2027 is full retirement age, and January 2028 is 68.
        (804, 1_000.0),
        (816, 1_000.0),
    ],
)
def test_a_claim_counts_from_the_first_insured_month(first, amount):
    her = person(1, 1960, claim_year=2022, months=744, state=JANUARY_2)
    careers = {1: pay(1, 1960, 1_000)}
    insured = _insured_from(first)
    rows, counters = benefits([her], careers, 2030, insured=insured)
    assert monthly(rows, 1) == amount
    assert counters["claims_moved_to_insured"] == 1
    assert counters["claims_moved_months"] == first - 744
    year = 1960 + first // 12
    assert monthly(benefits([her], careers, year, insured=insured)[0], 1) == (
        amount
    )
    before, counters = benefits([her], careers, year - 1, insured=insured)
    assert before == {}
    assert counters["not_insured"] == 1
    assert counters["claims_moved_to_insured"] == 0


def test_the_first_insured_month_falls_in_its_calendar_year():
    # Month 762 of somebody born in October 1960 is April 2024.
    careers = {1: pay(1, 1960, 1_000)}
    insured = _insured_from(762)
    born = {"birth_month": 10, "birth_day": 9}
    her = person(1, 1960, claim_year=2022, months=744, state=born)
    assert benefits([her], careers, 2023, insured=insured)[0] == {}
    rows, _ = benefits([her], careers, 2024, insured=insured)
    assert monthly(rows, 1) == 775
    # Born on 1 January, she turns 62 in December 2021: June 2023.
    her = person(
        1,
        1961,
        claim_year=2022,
        months=744,
        state={"birth_month": 1, "birth_day": 1},
    )
    rows, _ = benefits([her], {1: pay(1, 1961, 1_000)}, 2024, insured=insured)
    assert monthly(rows, 1) == 775


@pytest.mark.parametrize("known", [False, True])
def test_a_first_insured_month_that_nobody_can_name_gives_no_amount(known):
    # An unknown month comes first, or no birth month dates the first one.
    her = person(1, 1960, claim_year=2022, months=744)

    def insured(person_id, month, test):
        return NO if month < 750 else UNKNOWN if month < 762 else YES

    if known:
        her["state"], asked = JANUARY_2, insured
    else:
        asked = _insured_from(762)
    rows, counters = benefits(
        [her], {1: pay(1, 1960, 1_000)}, 2030, insured=asked
    )
    assert rows == {}
    assert counters["insured_only_after_the_claim"] == 1
    assert counters["claims_moved_to_insured"] == 0


def test_months_without_insured_status_earn_no_credits():
    # Claims at 70, insured from 68 on: two years of credits, not three.
    her = person(1, 1960, claim_year=2030, months=840, state=JANUARY_2)
    careers = {1: pay(1, 1960, 1_000)}
    rows, _ = benefits([her], careers, 2031, insured=_insured_from(816))
    assert monthly(rows, 1) == 1_160
    # The same for a worker who dies at 70 without a claim.
    people, careers = widow(1955, 2030, 1_000, his_birth=1960)
    rows, _ = benefits(people, careers, 2031, insured=_insured_from(816, 1))
    assert monthly(rows, 2) == 1_160
    # An unknown month among them leaves the credits open.
    insured = _insured_from(816, 1, before=UNKNOWN)
    rows, counters = benefits(people, careers, 2031, insured=insured)
    assert rows == {}
    assert counters["insured_unknown"] == 1


def test_no_cut_before_an_award_for_months_without_insured_status():
    # Claims at 62, insured from 63 and a half, award at 65: 18 months.
    he = person(1, 1960, claim_year=2022, months=744, award=2025)
    careers = {1: pay(1, 1960, 1_000)}
    for first, amount in ((762, 900.0), (780, 1_000.0)):
        rows, _ = benefits([he], careers, 2026, insured=_insured_from(first))
        assert monthly(rows, 1) == amount


def test_a_spouses_part_keeps_the_month_of_the_first_claim():
    # Hers: 775 from July 2023. Half of his less her 1,000 is 200, from
    # the claim at 62 on: 60 months, 35 percent off, 130.
    people, careers = couple(2_400, 1_000, 1960, 744, 2022, 2022)
    people[0].update(birth=1950, months=792, claim_year=2016)
    careers[1] = pay(1, 1950, 2_400)
    people[1]["state"] = JANUARY_2
    rows, _ = benefits(people, careers, 2030, insured=_insured_from(762, 2))
    assert monthly(rows, 2) == 905
    assert rows[2]["benefit_components"]["spouse"]["base"] == 12 * 130


def test_the_word_for_people_insured_later_has_to_be_known():
    for word in (None, True, "never"):
        _refused(
            "INSURED_AFTER_CLAIM_UNNAMED",
            [person(1, 1960)],
            {},
            2030,
            insured_after_claim=word,
        )


# Paid on another record at the start ------------------------------------------


def _dead_spouse(birth, death, pia, *, status="spouse", start=2010, her=1945):
    """A widow of somebody who was in payment on another record."""
    people, careers = widow(her, death, pia, his_birth=birth)
    people[0].update(status=status, claim_year=start)
    return people, careers


def test_a_limit_that_rests_on_an_unknown_claim_is_refused():
    # Born 1950, dead at 66, in 2016. Never claimed: 1,500. Claimed at 62:
    # the larger of 1,125 and 1,237.50.
    people, careers = _dead_spouse(1950, 2016, 1_500)
    rows, counters = benefits(people, careers, 2020)
    assert rows == {}
    assert counters["own_claim_unknown"] == 1
    # With 1,600 of her own neither pays her anything on top.
    people[1].update(claim_year=2011, months=792, at_fra=True)
    careers[2] = pay(2, 1945, 1_600)
    rows, counters = benefits(people, careers, 2020)
    assert monthly(rows, 2) == 1_600
    assert counters["own_claim_unknown"] == 0
    # With 1,300 one of the two would.
    careers[2] = pay(2, 1945, 1_300)
    assert benefits(people, careers, 2020)[1]["own_claim_unknown"] == 1


def test_an_amount_below_the_limit_is_the_same_either_way():
    # She is 60 in 2016: 71.5 percent, below 82.5.
    people, careers = _dead_spouse(1950, 2016, 1_500, her=1956)
    rows, counters = benefits(people, careers, 2020)
    assert monthly(rows, 2) == 1_072.5
    assert counters["own_claim_unknown"] == 0


@pytest.mark.parametrize(
    "birth, day, status, amount",
    [
        # Claims at 62 with the spouse's benefit: 82.5 percent of 1,500.
        (1954, 2, "spouse", 1_237.5),
        (1955, 1, "spouse", 1_237.5),
        (1954, 1, "spouse", None),
        (1953, 2, "spouse", None),
        # The rule is about husbands' and wives' benefits only.
        (1954, 2, "survivor", None),
    ],
)
def test_from_1954_on_a_spouses_benefit_brings_the_own_claim(
    birth, day, status, amount
):
    legal = birth - (day == 1)
    people, careers = _dead_spouse(
        birth, legal + 66, 1_500, status=status, start=legal + 62
    )
    people[0]["state"] = {"birth_month": 1, "birth_day": day}
    rows, counters = benefits(people, careers, 2025, wave=2018)
    assert monthly(rows, 2) == amount
    assert counters["own_claim_unknown"] == (amount is None)
    # Without quarters there is no record, whoever had claimed.
    rows, counters = benefits(
        people,
        careers,
        2025,
        wave=2018,
        insured=lambda pid, month, test: NO if pid == 1 else YES,
    )
    assert rows == {} and counters["own_claim_unknown"] == 0


def test_a_spouses_benefit_before_62_brings_no_own_claim():
    # With a child in care: 402(r) asks for an old-age benefit at hand.
    people, careers = _dead_spouse(1956, 2022, 1_500, start=2015)
    rows, counters = benefits(people, careers, 2025, wave=2018)
    assert rows == {}
    assert counters["own_claim_unknown"] == 1


# After an ended disability ------------------------------------------------------

ENDED = {"di_award_year": 2010, "di_recovery_year": 2014}


def test_a_claim_after_an_ended_disability_gets_no_amount():
    careers = {1: pay(1, 1960, 1_000)}
    her = person(1, 1960, claim_year=2026, months=792)
    rows, counters = benefits([her], careers, 2030)
    assert monthly(rows, 1) == 933.3
    assert counters["ended_disability"] == 0
    her["state"] = ENDED
    rows, counters = benefits([her], careers, 2030)
    assert rows == {}
    assert counters["ended_disability"] == 1
    # A second award has the first period behind it too.
    again = person(1, 1960, award=2018, state={"di_recovery_year": 2014})
    rows, counters = benefits([again], careers, 2020)
    assert rows == {}
    assert counters["ended_disability"] == 1
    # Known to have had no pay: zero on every count of years.
    careers = {1: no_career(1, 1960, NoCareerReason.KNOWN_NO_PAY)}
    assert benefits([her], careers, 2030)[1]["ended_disability"] == 0


@pytest.mark.parametrize("death", [2020, 2024])
def test_a_widow_on_a_record_after_an_ended_disability(death):
    people, careers = widow(1955, death, 1_000, his_birth=1960)
    assert monthly(benefits(people, careers, 2030)[0], 2)
    people[0]["state"] = ENDED
    rows, counters = benefits(people, careers, 2030)
    assert rows == {}
    assert counters["ended_disability"] == 1


def test_an_award_without_disability_insurance_leaves_the_old_claim():
    def insured(person_id, month, test):
        return NO if test is rules.InsuredTest.DISABILITY else YES

    careers = {1: pay(1, 1960, 2_000)}
    early = person(1, 1960, claim_year=2022, months=744, award=2023)
    rows, counters = benefits([early], careers, 2024, insured=insured)
    assert monthly(rows, 1) == 1_400
    assert counters["not_disability_insured"] == 1
    none = person(1, 1960, award=2015)
    assert benefits([none], careers, 2016, insured=insured)[0] == {}


def test_a_month_that_isnt_whole_is_refused_and_not_cut_off():
    her = person(1, 1960, claim_year=2022, months=744.5)
    _refused("MONTHS_NOT_WHOLE", [her], {1: pay(1, 1960, 1_000)}, 2030)


def test_an_unknown_claim_is_no_missing_claim():
    careers = {1: pay(1, 1960, 1_000)}
    for unknown in (None, pd.NA, float("nan")):
        her = person(1, 1960, state={"claimed": unknown})
        rows, counters = benefits([her], careers, 2030)
        assert rows == {}
        assert counters["claim_unknown"] == 1
        # Before the year of 62 nobody can have claimed.
        assert benefits([her], careers, 2021)[1]["claim_unknown"] == 0


@pytest.mark.parametrize(
    "months, amount", [(760, 1410.0), (799, 1790.0), (800, 1800.0)]
)
def test_months_before_fra_for_births_in_1958(months, amount):
    # FRA 800: 40 months are 36 x 5/9 and 4 x 5/12 percent, 21.67 in all.
    her = person(1, 1958, claim_year=1958 + months // 12, months=months)
    rows, _ = benefits([her], {1: pay(1, 1958, 1_800)}, 2030)
    assert monthly(rows, 1) == amount


def test_a_later_claim_never_pays_less():
    draw = random.Random(3)
    for _ in range(8):
        birth, pia = draw.randrange(1949, 1961), draw.randrange(300, 4_000)
        people = [
            person(m, birth, claim_year=birth + m // 12, months=m)
            for m in range(744, 841)
        ]
        careers = {m: pay(m, birth, pia) for m in range(744, 841)}
        rows, _ = benefits(people, careers, 2032)
        amounts = [monthly(rows, m) for m in range(744, 841)]
        assert amounts == sorted(amounts)
        assert amounts[0] < pia < amounts[-1]


def test_the_insured_function_and_the_careers_have_no_default():
    cohort, result = world([person(1, 1960)], 2030, careers={})
    context = _context(cohort, 2030, FLAT, 0.0)
    kwargs = dict(draw=0, row=REGISTERED_ROWS["R0"], context=context)
    own = dict(careers={}, insured=_everybody, insured_after_claim=AGAIN)
    for name in own:
        others = {key: own[key] for key in own if key != name}
        with pytest.raises(TypeError, match=f"'{name}'"):
            current.current_benefit_rows(result, **others, **kwargs)


# Careers ----------------------------------------------------------------------


def test_people_without_a_career_are_counted_by_reason():
    reasons = NoCareerReason
    people = [
        person(pid, 1960, claim_year=2027, months=804, at_fra=True)
        for pid in (1, 2, 3)
    ]
    careers = {
        1: no_career(1, 1960, reasons.NO_RECORD),
        2: no_career(2, 1960, reasons.COVERAGE_TOO_LOW),
        3: no_career(3, 1960, reasons.KNOWN_NO_PAY),
    }
    rows, counters = benefits(people, careers, 2030)
    assert rows == {}
    for reason in reasons:
        if f"no_career_{reason.value}" in counters:
            assert counters[f"no_career_{reason.value}"] == 1
    assert sum(n for k, n in counters.items() if k[:9] == "no_career") == 3


@pytest.mark.parametrize(
    "reason, amount",
    [(NoCareerReason.NO_RECORD, None), (NoCareerReason.KNOWN_NO_PAY, 1_000)],
)
def test_a_spouses_part_beside_no_career(reason, amount):
    people, careers = couple(2_000, 500, 1960, 804, 2027, 2027)
    careers[2] = no_career(2, 1960, reason)
    rows, _ = benefits(people, careers, 2030)
    assert monthly(rows, 1) == 2_000
    assert monthly(rows, 2) == amount


def test_a_career_without_the_rule_is_refused():
    her = person(1, 1960, claim_year=2027, months=804, at_fra=True)
    bare = {year: 12_000.0 for year in range(1982, 2017)}
    _refused("CAREER_WITHOUT_RULE", [her], {1: bare}, 2030)
    _refused("CAREER_WITHOUT_RULE", [her], {}, 2030)
    _refused("CAREER_WITHOUT_RULE", [her], {1: pay(2, 1960, 1_000)}, 2030)


def test_the_old_way_to_the_careers_is_closed():
    cohort, result = world([person(1, 1960)], 2030, careers={1: {2000: 1.0}})
    calculator = current.CurrentCalculator(
        _context(cohort, 2030, FLAT, 0.0),
        REGISTERED_ROWS["R0"],
        StateLookups(result, 2030),
        {},
        careers={},
        insured=_everybody,
        insured_after_claim=AGAIN,
    )
    with pytest.raises(rules.BenefitRuleError, match="CAREER_WITHOUT_RULE"):
        calculator._history(1)


# What is refused or left without an amount ------------------------------------


@pytest.mark.parametrize("column", ["claim_age_months", "claim_at_fra"])
def test_a_state_without_the_months_is_refused(column):
    _refused(
        "CLAIM_MONTH_MISSING", [person(1, 1960)], {}, 2030, drop=(column,)
    )


def test_a_claim_of_the_run_needs_its_month():
    careers = {1: pay(1, 1960, 1_000)}
    her = person(1, 1960, claim_year=2027)
    _refused("CLAIM_MONTH_MISSING", [her], careers, 2030)
    unsaid = person(1, 1960, claim_year=2027, months=804, at_fra=None)
    _refused("CLAIM_MONTH_MISSING", [unsaid], careers, 2030)


def test_a_claim_at_fra_in_another_month_is_refused():
    her = person(1, 1960, claim_year=2026, months=792, at_fra=True)
    _refused("AT_FRA_BUT_ANOTHER_MONTH", [her], {1: pay(1, 1960, 1_000)}, 2030)


def test_an_award_beside_a_claim_of_unknown_year_gives_no_amount():
    he = person(1, 1960, award=2024, state={"claimed": True})
    rows, counters = benefits([he], {1: pay(1, 1960, 1_000)}, 2025)
    assert rows == {}
    assert counters["claim_unknown"] == 1


def test_no_credits_for_a_survivor_in_payment_at_the_start():
    # Whether he had claimed on his own record too, nobody recorded:
    # 2,630 with the credits to 70, or 1,650 after a claim at 62.
    people, careers = widow(1945, 2012, 2_000, his_birth=1940)
    people[0].update(status="survivor", claim_year=2005)
    rows, counters = benefits(people, careers, 2015)
    assert rows == {}
    assert counters["own_claim_unknown"] == 1


def test_copies_need_the_respondent_behind_them():
    her = person(1, 1960, claim_year=2027, months=804, at_fra=True)
    careers = {1: pay(1, 1960, 1_000)}
    for mark in ("support_clone_index", "support_channel"):
        her["table"] = {mark: 1}
        _refused("SOURCE_PERSON_MISSING", [her], careers, 2030)
    her["table"] = {"support_clone_index": 1, "source_person_id": None}
    _refused("SOURCE_PERSON_MISSING", [her], careers, 2030)
    her["table"] = {"support_clone_index": 1, "source_person_id": 77}
    rows, _ = benefits([her], careers, 2030)
    assert rows[1]["source_person_id"] == 77


# Properties -------------------------------------------------------------------


def test_a_claim_in_the_birthday_month_gives_the_old_row():
    draw = random.Random(5)
    people, careers = [], {}
    for pid in range(1, 121):
        birth = draw.randrange(1949, 1967)
        age = draw.randrange(62, FLAT.fra_months(birth) // 12 + 1)
        people.append(
            person(pid, birth, claim_year=birth + age, months=12 * age)
        )
        careers[pid] = career(
            pid,
            birth,
            {
                year: WAGES[year] * draw.random() * 2
                for year in range(birth + 22, birth + 22 + draw.randrange(36))
            },
        )
    old_careers = {pid: dict(c.years) for pid, c in careers.items()}
    cohort, result = world(people, 2035, careers=old_careers)
    # The stored rates are rounded decimals; the new rule has 5/9 and 5/12.
    exact = replace(AT_WAGES, early_monthly_rates=(5 / 900, 5 / 1200))
    context = _context(cohort, 2035, exact, 0.024)
    kwargs = dict(draw=3, row=REGISTERED_ROWS["R0"], context=context)
    old, _ = reference_benefit_rows(result, **kwargs)
    new, counters = current.current_benefit_rows(
        result,
        careers=careers,
        insured=_everybody,
        insured_after_claim=AGAIN,
        **kwargs,
    )
    assert len(old) > 100
    assert new == old
    assert counters[current.RULES] == 1


def test_people_in_payment_at_the_start_keep_their_observed_amount():
    record = OpeningStockRecord(
        1,
        "retired_worker",
        "retired_worker",
        9_600.0,
        2007,
        "own",
        2008,
        False,
    )
    him = person(1, 1945, claim_year=2008, status="retired_worker")
    asked = []
    rows, _ = benefits(
        [him],
        {},
        2020,
        opening={1: record},
        insured=lambda *question: asked.append(question),
    )
    assert monthly(rows, 1) == 800 and asked == []


# An independent check against the family benefit code ---------------------------


def test_drawn_couples_agree_with_the_family_code():
    draw = random.Random(11)
    paid = 0
    for _ in range(200):
        birth = draw.choice([1945, 1950, 1954])
        fra = FLAT.fra_months(birth)
        his = draw.randrange(1_000, 4_000)
        hers = draw.randrange(100, 1_500)
        months = draw.choice([draw.randrange(744, 841), fra])
        people, careers = couple(
            his, hers, birth, months, birth + months // 12, birth + fra // 12
        )
        # He claims no later than she does, so her part starts with her own.
        older, his_fra = birth - 8, FLAT.fra_months(birth - 8)
        people[0].update(
            birth=older, months=his_fra, claim_year=older + his_fra // 12
        )
        careers[1] = pay(1, birth - 8, his)
        rows, _ = benefits(people, careers, 2030)
        early, late = max(0, fra - months), max(0, months - fra)
        his, hers = F(his), F(hers)
        family = g.family_benefits(
            g.RecordState(
                g.FamilyKind.RETIREMENT,
                his,
                g.retirement_survivor_family_maximum(
                    his, eligibility_year=2015, params=ssa_params()
                ),
                worker=g.OwnBenefit(g.OwnBenefitKind.OLD_AGE, his),
            ),
            [
                g.Beneficiary(
                    "spouse",
                    g.Role.SPOUSE,
                    reduction_months=early,
                    own_benefit=g.OwnBenefit(
                        g.OwnBenefitKind.OLD_AGE,
                        hers,
                        reduction_months=early,
                        delayed_credit_months=late,
                        birth_year=birth,
                    ),
                    own_benefit_first=True,
                    birth_year=birth,
                )
            ],
            payment_month=g.YearMonth(2024, 12),
            params=FLAT,
            standalone=True,
        ).by_id()["spouse"]
        extra = rows[2]["benefit_components"].get("spouse", {"base": 0})
        ours = F(round(extra["base"] / 12 * 10), 10)
        assert abs(ours - family.auxiliary_payable) <= F(1, 10)
        paid += ours > 0
    assert paid > 40


def test_drawn_widows_agree_with_the_family_code():
    draw = random.Random(12)
    reduced = credited = 0
    for _ in range(100):
        his_birth = draw.randrange(1943, 1961)
        birth = draw.randrange(1945, 1963)
        death = max(his_birth + draw.randrange(62, 74), birth + 60, 2011)
        pia = draw.randrange(500, 4_000)
        people, careers = widow(birth, death, pia, his_birth=his_birth)
        rows, _ = benefits(people, careers, 2036)
        span = rules.survivor_span(birth, FLAT)
        months = max(0, span - 12 * (death - birth - 60))
        exact = F(pia)
        factor = rules.unclaimed_death_factor(
            12 * (death - his_birth), birth_year=his_birth, params=FLAT
        )
        family = g.family_benefits(
            g.RecordState(
                g.FamilyKind.SURVIVOR,
                exact,
                g.retirement_survivor_family_maximum(
                    exact, eligibility_year=2015, params=ssa_params()
                ),
                widow_drc_savings_clause=False,
                insured_at_death=g.InsuredAtDeath.FULLY,
            ),
            [
                g.Beneficiary(
                    "widow",
                    g.Role.WIDOW,
                    reduction_months=months,
                    reduction_period_months=span,
                    original_benefit_basis=g.floor_dime(exact * factor),
                    birth_year=birth,
                )
            ],
            payment_month=g.YearMonth(2036, 12),
            params=FLAT,
            standalone=True,
        ).by_id()["widow"]
        ours = F(round(rows[2]["benefit_base"] / 12 * 10), 10)
        assert abs(ours - family.auxiliary_payable) <= F(1, 10)
        reduced += months > 0
        credited += factor > 1
    assert reduced > 15 and credited > 30
