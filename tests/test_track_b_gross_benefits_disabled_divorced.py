"""A disabled surviving divorced spouse: the DWB rate, outside the maximum.

Verification class: statutory conformance on invented records, with no
population, behavioral or forecast claim. The reference family has a $1,000
PIA and a $1,500 maximum. A widow(er)'s original benefit (OB) is $1,000 and
a surviving child's is $750. The DWB reduction is 28.5 percent, rounded up
to a dime, so $1,000 pays 1,000 - 285 = $715. Months before a first
entitlement after 60 leave the reduction. From the month the person attains
62, so do credited months from 60, or from that entitlement, through the
month before 62.
"""

from __future__ import annotations

from datetime import date
from fractions import Fraction as F
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from populace_dynamics.track_b import arf
from populace_dynamics.track_b import cpi_1999_payment as chart
from populace_dynamics.track_b import gross_benefits as g
from populace_dynamics.track_b import ret_ledger as r
from populace_dynamics.track_b.ret_grace import BenefitType as T
from populace_dynamics.track_b.ret_params import load_ret_parameters
from tests.track_b_gross_benefit_support import source_text, ssa_params
from tests.track_b_ret_ledger_support import source_text as ret_source_text

PARAMS = ssa_params()
RET_PARAMS = load_ret_parameters()
NOW = g.YearMonth(2026, 1)
EX = g.Role.DISABLED_SURVIVING_DIVORCED_SPOUSE
REASON = g.UnsupportedReason
OWN_WORK = g.DeductionReason.OWN_EARNINGS_TEST
SOURCES = Path(__file__).with_name("data") / "track_b/arf_recompute_sources"


def _state(pia=1000, maximum=1500, **fields):
    fields.setdefault("insured_at_death", g.InsuredAtDeath.FULLY)
    fields.setdefault("widow_drc_savings_clause", False)
    return g.RecordState(g.FamilyKind.SURVIVOR, F(pia), F(maximum), **fields)


def _ex(role=EX, **fields):
    fields.setdefault("child_in_care", False)
    return g.Beneficiary("ex", role, **fields)


def _children(count=2):
    return [g.Beneficiary(f"c{i + 1}", g.Role.CHILD) for i in range(count)]


def _family(members, state=None, month=NOW):
    return g.family_benefits(
        _state() if state is None else state,
        members,
        payment_month=month,
        params=PARAMS,
        standalone=True,
    )


def _paid(result):
    return {
        row.beneficiary_id: row.auxiliary_payable
        for row in result.beneficiaries
    }


def _refusal(members, state=None, month=NOW):
    with pytest.raises(g.FamilyConfigurationUnsupported) as caught:
        _family(members, state, month)
    return caught.value.reason


def test_the_captures_carry_each_rule():
    assert (
        "or disabled surviving divorced spouse (W6/WR) is never reduced for "
        "the maximum" in source_text("poms_rs_00615_682")
    )
    assert "DWB are reduced by 28.5 percent." in source_text(
        "poms_rs_00615_310"
    )
    # 404.335 has the same phrase for a widow(er), so read 404.336 alone.
    subpart = source_text("ecfr_20cfr404_subpart_d")
    section = subpart.split("§ 404.336 How do I become entitled", 1)[1]
    section = section.split("§ 404.337 When does my entitlement", 1)[0]
    assert "as a surviving divorced spouse?" in section
    assert "you are at least 50 years old and have a disability" in section
    regulation = ret_source_text("ecfr_20cfr404_subpart_e")
    assert (
        "individual entitled as a divorced spouse or surviving divorced "
        "spouse will not be reduced pursuant to this section" in regulation
    )
    assert "You are deemed to be age 60" in regulation
    # Months to which excess earnings can't be charged: 404.435(a)(6).
    assert (
        "Are entitled to a widow's or widower's insurance benefit based on "
        "disability" in regulation.replace("’", "'")
    )


# ---------------------------------------------------------------------------
# The rate and the maximum
# ---------------------------------------------------------------------------
def test_issue_660_family_pays_the_manuals_amounts():
    result = _family([_ex(), *_children()])
    # The ex-spouse is outside: 1,000 - 285. The children's 750 + 750 fits
    # the $1,500 maximum, so neither is reduced.
    assert _paid(result) == {"ex": 715, "c1": 750, "c2": 750}
    assert result.record_total == 2215
    assert result.subject_total == 1500
    assert not result.family_maximum_binding
    row = result.by_id()["ex"]
    assert row.original_benefit == row.family_maximum_rate == 1000
    assert not row.subject_to_family_maximum
    assert row.counted_against_maximum == 0


@pytest.mark.parametrize(
    ("role", "fields", "own", "child"),
    [
        # OBs 1,000 + 750 + 750 = 2,500. Shares are 1,500/2,500 of each:
        # 600, 450 and 450. The widow(er)'s 600 less 171 is 429.
        (g.Role.DISABLED_WIDOW, {}, "429", "450"),
        (
            g.Role.WIDOW,
            {"reduction_months": 60, "reduction_period_months": 60},
            "429",
            "450",
        ),
        # Outside the maximum: 1,000 - 285, and 750 for each child.
        (
            g.Role.SURVIVING_DIVORCED_SPOUSE,
            {"reduction_months": 60, "reduction_period_months": 60},
            "715",
            "750",
        ),
        (EX, {}, "715", "750"),
        # Three OBs of 750 share 1,500 equally.
        (g.Role.MOTHER_FATHER, {"child_in_care": None}, "500", "500"),
        (g.Role.CHILD, {"child_in_care": None}, "500", "500"),
        # OBs 825 + 750 + 750 = 2,325. 1,500 x 825/2,325 = 532.25...,
        # and 1,500 x 750/2,325 = 483.87..., each floored to a dime.
        (g.Role.PARENT, {"child_in_care": None}, "532.20", "483.80"),
    ],
)
def test_the_same_family_with_each_survivor_role(role, fields, own, child):
    result = _family([_ex(role, **fields), *_children()])
    assert _paid(result) == {"ex": F(own), "c1": F(child), "c2": F(child)}


def test_only_the_maximum_separates_the_two_disabled_roles():
    # With a maximum equal to the 2,500 of OBs, both roles pay 715, 750, 750.
    # At 1,500 the disabled widow(er) shares it and the ex-spouse doesn't.
    for maximum, widow in ((2500, (715, 750, 750)), (1500, (429, 450, 450))):
        state = _state(maximum=maximum)
        inside = _family([_ex(g.Role.DISABLED_WIDOW), *_children()], state)
        outside = _family([_ex(), *_children()], state)
        assert tuple(_paid(inside).values()) == widow
        assert tuple(_paid(outside).values()) == (715, 750, 750)
        # Both report 71.5 percent: the factor after the 28.5 percent.
        for result in (inside, outside):
            row = result.beneficiaries[0]
            assert row.age_reduction_factor == F(715, 1000)


def test_the_ex_spouse_alone_and_beside_a_disabled_widow():
    assert _paid(_family([_ex()])) == {"ex": 715}
    widow = g.Beneficiary("w", g.Role.DISABLED_WIDOW, child_in_care=False)
    # The widow(er)'s 1,000 fits the maximum alone, so each gets 715.
    assert _paid(_family([_ex(), widow])) == {"ex": 715, "w": 715}
    # With two children the widow(er) counts: 429, 450 and 450 as above.
    result = _family([_ex(), widow, *_children()])
    assert _paid(result) == {"ex": 715, "w": 429, "c1": 450, "c2": 450}
    assert result.family_maximum_binding
    # The maximum counts shares before the 28.5 percent: 600 + 450 + 450.
    assert result.subject_total == 1500


@given(
    dimes=st.integers(0, 100_000),
    children=st.integers(0, 5),
    widow=st.booleans(),
    first=st.booleans(),
)
@settings(max_examples=60, deadline=None)
def test_the_ex_spouse_changes_no_one_else(dimes, children, widow, first):
    pia = F(dimes, 10)
    state = _state(pia, g.floor_dime(pia * F(3, 2)))
    others = _children(children)
    if widow:
        others.append(
            g.Beneficiary("w", g.Role.DISABLED_WIDOW, child_in_care=False)
        )
    without = _family(others, state)
    result = _family([_ex(), *others] if first else [*others, _ex()], state)
    rows = result.by_id()
    for row in without.beneficiaries:
        assert rows[row.beneficiary_id] == row
    # The 28.5 percent reduction in whole dimes, rounded up.
    assert rows["ex"].auxiliary_payable == F(
        dimes - (dimes * 285 + 999) // 1000, 10
    )
    assert result.subject_total == without.subject_total


def test_a_child_in_care_raises_the_rate_to_a_mothers():
    caring = _ex(child_in_care="c1")
    # A mother beside one child has OBs 750 + 750 = 1,500, so 750 beats 715.
    assert _paid(_family([caring, *_children(1)])) == {"ex": 750, "c1": 750}
    # Beside two children her share is 500, so 715 stands.
    assert _paid(_family([caring, *_children()])) == {
        "ex": 715,
        "c1": 750,
        "c2": 750,
    }
    unknown = _ex(child_in_care=None)
    assert (
        _refusal([unknown, *_children()]) is REASON.WIDOW_CHILD_IN_CARE_UNKNOWN
    )


def test_the_deceaseds_reduced_benefit_limits_the_rate():
    # A $1,400 basis less 399 is 1,001. The limit is the larger of 800 and
    # .825 x 1,000 = 825.
    state = _state(rib_lim_benefit=F(800))
    assert _paid(_family([_ex(original_benefit_basis=1400)], state)) == {
        "ex": 825
    }


def test_delayed_credits_need_no_may_1978_history_outside_the_maximum():
    state = _state(widow_drc_savings_clause=None, eligibility_year=2020)
    # 1,100 less 313.50 is 786.50. The disabled widow(er) shares the
    # maximum, so RS 00615.712 could protect a child, and G refuses.
    member = _ex(original_benefit_basis=1100)
    assert _paid(_family([member, *_children()], state)) == {
        "ex": F("786.50"),
        "c1": 750,
        "c2": 750,
    }
    widow = _ex(g.Role.DISABLED_WIDOW, original_benefit_basis=1100)
    assert (
        _refusal([widow, *_children()], state)
        is REASON.WIDOW_DRC_SAVINGS_CLAUSE_HISTORY_UNKNOWN
    )


# ---------------------------------------------------------------------------
# Months, input errors and refusals, as for a disabled widow(er)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("role", [EX, g.Role.DISABLED_WIDOW])
def test_months_before_january_1984_refuse(role):
    december, january = g.YearMonth(1983, 12), g.YearMonth(1984, 1)
    assert _refusal([_ex(role)], month=december) is (
        REASON.DISABLED_WIDOW_UNDER_60
    )
    assert _paid(_family([_ex(role)], month=january)) == {"ex": 715}
    outcome = g.evaluate_family(
        "row", F(7), lambda: _family([_ex(role)], month=december)
    )
    counts = g.count_family_outcomes([outcome])
    assert (counts.rows, counts.unsupported_weight) == (1, 7)


@pytest.mark.parametrize("role", [EX, g.Role.DISABLED_WIDOW])
@pytest.mark.parametrize(
    ("cohort", "year", "pays"),
    [
        # Cohort 1927 turned 50 in 1977, so a benefit could predate 1978.
        # It is under 60 through 1986 and can turn 60 in 1987.
        (1927, 1984, True),
        (1927, 1986, True),
        (1927, 1987, False),
        # Cohort 1928 turned 50 in 1978, so no month needs older history.
        (1928, 1987, True),
        (1928, 1988, True),
    ],
)
def test_the_under_60_rule_at_each_boundary(role, cohort, year, pays):
    members = [_ex(role, birth_year=cohort)]
    for month in (g.YearMonth(year, 1), g.YearMonth(year, 12)):
        if pays:
            assert _paid(_family(members, month=month)) == {"ex": 715}
        else:
            assert _refusal(members, month=month) is (
                REASON.REDUCED_BENEFIT_HISTORY_BEFORE_1978
            )


@pytest.mark.parametrize("role", [EX, g.Role.DISABLED_WIDOW])
def test_a_care_history_is_not_an_input(role):
    with pytest.raises(g.InvalidFamilyInput, match="divorced spouse only"):
        _ex(role, first_entitlement_child_in_care=False)


@pytest.mark.parametrize("role", [EX, g.Role.DISABLED_WIDOW])
@pytest.mark.parametrize(
    "kind", [g.FamilyKind.RETIREMENT, g.FamilyKind.DISABILITY]
)
def test_a_living_workers_record_is_an_input_error(role, kind):
    worker = (
        g.OwnBenefit(g.OwnBenefitKind.OLD_AGE, F(1000))
        if kind is g.FamilyKind.RETIREMENT
        else None
    )
    state = g.RecordState(kind, F(1000), F(1500), worker=worker)
    with pytest.raises(g.InvalidFamilyInput, match=f"A {role.value} cannot"):
        _family([_ex(role)], state)
    with pytest.raises(g.InvalidFamilyInput):
        g.original_benefit(role, kind, F(1000))


@pytest.mark.parametrize("role", [EX, g.Role.DISABLED_WIDOW])
def test_the_worker_must_have_died_fully_insured(role):
    currently = _state(insured_at_death=g.InsuredAtDeath.CURRENTLY_ONLY)
    with pytest.raises(
        g.InvalidFamilyInput, match=rf"{role.value}.*fully insured"
    ):
        _family([_ex(role)], currently)
    unknown = _state(insured_at_death=None)
    assert (
        _refusal([_ex(role)], unknown)
        is REASON.INSURED_STATUS_AT_DEATH_UNDECLARED
    )


@pytest.mark.parametrize("role", [EX, g.Role.DISABLED_WIDOW])
def test_other_input_errors_precede_the_1984_refusal(role):
    for month in (g.YearMonth(1983, 12), NOW):
        with pytest.raises(g.InvalidFamilyInput, match="unique"):
            _family([_ex(role), _ex(role)], month=month)
        with pytest.raises(g.InvalidFamilyInput):
            _family([_ex(role, original_benefit_basis=999)], month=month)
        with pytest.raises(g.InvalidFamilyInput):
            _family([_ex(role, child_in_care="nobody")], month=month)
    with pytest.raises(g.InvalidFamilyInput):
        g.original_benefit(role, g.FamilyKind.SURVIVOR, 1000, parent_count=1)


@pytest.mark.parametrize("role", [EX, g.Role.DISABLED_WIDOW])
@pytest.mark.parametrize("kind", list(g.OwnBenefitKind))
def test_an_own_benefit_refuses(role, kind):
    # Nobody under 62 has an old-age benefit, but a DWB can run past 62.
    own = g.OwnBenefit(kind, F(100), birth_year=1960)
    member = _ex(role, own_benefit=own, birth_year=1960)
    assert _refusal([member]) is REASON.DUAL_ENTITLEMENT_SEQUENCE


def test_the_1999_payment_chart_counts_a_w6_as_a_widow():
    for credits, row in (
        (False, chart.ChartRow.WORKER_OR_WIDOW),
        (True, chart.ChartRow.WORKER_OR_WIDOW_WITH_DRCS),
    ):
        assert (
            chart.chart_row(
                g.FamilyKind.SURVIVOR,
                EX,
                has_delayed_retirement_credits=credits,
            )
            is row
        )


# ---------------------------------------------------------------------------
# Months missing from the reduction: 402(q)(1)(B), (6), (7)
# ---------------------------------------------------------------------------
BOTH = pytest.mark.parametrize("role", [EX, g.Role.DISABLED_WIDOW])
AGED = {
    EX: g.Role.SURVIVING_DIVORCED_SPOUSE,
    g.Role.DISABLED_WIDOW: g.Role.WIDOW,
}


def _adjusted(role=EX, months=60, period=84, **fields):
    return _ex(
        role, reduction_months=months, reduction_period_months=period, **fields
    )


def test_the_captures_carry_the_missing_months():
    paragraph = (SOURCES / "lii_usc_402q_415f_excerpts.txt").read_text()
    assert (
        "or the first day of the month in which such individual attains age "
        "60, whichever is the later" in paragraph
    )
    assert "the PIA and the reduction factors remain the same" in source_text(
        "poms_rs_00615_315"
    )
    assert (
        "if less, the number of such months in the adjusted reduction period"
        in paragraph
    )
    # (q)(10)(B) also names the month of attaining 62, so read (q)(1)(B)(ii).
    assert (
        "if such benefit is (I) for the month in which such individual "
        "attains age 62, or (II)" in paragraph
    )
    regulation = " ".join(
        (SOURCES / "ecfr_20cfr_404_412.xml").read_text().split()
    )
    assert (
        "this adjustment is made in the month of attainment of age 62"
        in regulation
    )


@BOTH
def test_credited_months_leave_the_reduction_from_62(role):
    # Born January 2, 1964: the period is 84 months, and the person attains
    # 62 in January 2026. A child in care raised the benefit in all 24 months
    # at 60 and 61, so 60 of the 84 are left. 285 x 60/84 = 203.571..., up to
    # 203.60.
    result = _family([_adjusted(role, birth_year=1964)])
    assert _paid(result) == {"ex": F("796.40")}
    row = result.beneficiaries[0]
    assert row.age_reduction_factor == 1 - F(285, 1000) * F(60, 84)
    # With neither field, the same person has the whole 28.5 percent.
    assert _paid(_family([_ex(role, birth_year=1964)])) == {"ex": 715}


@BOTH
def test_a_switch_from_the_aged_benefit_keeps_its_months(role):
    # Born January 2, 1964, and first entitled to the aged benefit in January
    # 2025, 12 months after attaining 60. The disabled benefit keeps the 72
    # of 84 months (RS 00615.315B). 285 x 72/84 = 244.285..., up to 244.30.
    december = g.YearMonth(2025, 12)
    for either in (role, AGED[role]):
        member = _adjusted(either, 72, birth_year=1964)
        assert _paid(_family([member], month=december)) == {"ex": F("755.70")}


@BOTH
def test_a_period_with_zero_months_reduces_nothing(role):
    # G accepts this input. The law gives no such count below full retirement
    # age: the payment month itself is still in the period.
    result = _family([_adjusted(role, months=0)])
    assert _paid(result) == {"ex": 1000}
    assert result.beneficiaries[0].age_reduction_factor == 1


@BOTH
@given(
    dimes=st.integers(0, 100_000),
    period=st.sampled_from(range(60, 85, 2)),
    data=st.data(),
)
@settings(max_examples=60, deadline=None)
def test_the_adjusted_reduction_in_whole_dimes(role, dimes, period, data):
    pia = F(dimes, 10)
    state = _state(pia, pia * 2)
    months = data.draw(st.integers(0, period))
    paid = _paid(_family([_adjusted(role, months, period)], state))["ex"]
    # Rounded up: 28.5 percent x months / period of the rate.
    reduction = -(-dimes * 285 * months // (1000 * period))
    assert paid == F(dimes - reduction, 10)
    # Every month of the period equals the rate with neither field.
    whole = _family([_adjusted(role, period, period)], state)
    assert whole == _family([_ex(role)], state)


@BOTH
@pytest.mark.parametrize(
    ("cohort", "period", "year", "month", "missing", "pays"),
    [
        (1964, 84, 2023, 12, 0, "715"),  # before 60, none can be missing
        (1964, 84, 2024, 1, 0, "715"),  # the first month it can be 60
        (1964, 84, 2024, 2, 1, "718.30"),  # first entitled this month
        (1964, 84, 2025, 1, 12, "755.70"),
        (1964, 84, 2025, 12, 23, "793"),
        (1964, 84, 2026, 1, 24, "796.40"),  # every month at 60 and 61
        (1964, 84, 2027, 6, 41, "854.10"),
        (1939, 60, 2000, 12, 23, "824.20"),
        (1939, 60, 2001, 1, 24, "829"),
        (1950, 72, 2011, 12, 23, "806"),
        (1950, 72, 2012, 1, 24, "810"),
    ],
)
def test_no_more_months_are_missing_than_have_passed_since_60(
    role, cohort, period, year, month, missing, pays
):
    # 1,000 less 285 x (period - missing) / period, rounded up to a dime.
    month = g.YearMonth(year, month)
    fewest = period - missing
    member = _adjusted(role, fewest, period, birth_year=cohort)
    assert _paid(_family([member], month=month)) == {"ex": F(pays)}
    member = _adjusted(role, fewest - 1, period, birth_year=cohort)
    with pytest.raises(
        g.InvalidFamilyInput,
        match=f"missing {missing + 1} of {period} .* at most {missing} months",
    ):
        _family([member], month=month)
    # With no birth year, the caller answers for the months.
    _family([_adjusted(role, fewest - 1, period)], month=month)


def test_the_bound_covers_only_the_disabled_roles():
    # One month too many is missing, and the aged roles still take it.
    for role in AGED.values():
        member = _adjusted(role, 60, birth_year=1964)
        paid = _paid(_family([member], month=g.YearMonth(2025, 12)))
        assert paid == {"ex": F("796.40")}


@BOTH
def test_the_months_and_the_period_must_fit(role):
    with pytest.raises(
        g.InvalidFamilyInput,
        match=f"{role.value} with reduction_months needs",
    ):
        _ex(role, reduction_months=1)
    with pytest.raises(g.InvalidFamilyInput, match="between 0 and 84"):
        _adjusted(role, 85)
    with pytest.raises(g.InvalidFamilyInput, match="statutory cohort period"):
        _adjusted(role, 60, 61)
    with pytest.raises(g.InvalidFamilyInput, match="exceed the period"):
        _family([_adjusted(role, 61, 60)])
    # Cohort 1964's full retirement age is 67, so its period is 84.
    with pytest.raises(g.InvalidFamilyInput, match="differs from birth"):
        _family([_adjusted(role, 60, 72, birth_year=1964)])


@BOTH
def test_one_field_alone(role):
    # Zero months without a period is the default: the whole 28.5 percent. A
    # period without months counts as zero months, so nothing is reduced.
    assert _paid(_family([_ex(role, reduction_months=0)])) == {"ex": 715}
    member = _ex(role, reduction_period_months=84)
    assert _paid(_family([member])) == {"ex": 1000}
    # Cohort 1964 can't have lost all 84 months by January 2026.
    member = _ex(role, reduction_period_months=84, birth_year=1964)
    with pytest.raises(g.InvalidFamilyInput, match="missing 84 of 84"):
        _family([member])


@BOTH
def test_the_limit_and_the_adjusted_reduction(role):
    # 1,400 less 285 (1,400 x .285 x 60/84) is 1,115, over the 825 limit.
    member = _adjusted(role, original_benefit_basis=1400)
    state = _state(rib_lim_benefit=F(800))
    assert _paid(_family([member], state)) == {"ex": 825}
    # A 900 limit leaves 796.40 alone.
    state = _state(rib_lim_benefit=F(900))
    assert _paid(_family([_adjusted(role)], state)) == {"ex": F("796.40")}
    # Born in January 1962 and first entitled in January 2027, 60 months after
    # attaining 60, a person has 24 of 84 months. 1,000 less 81.50 is 918.50,
    # so 900 is paid.
    late = _adjusted(role, 24, birth_year=1962)
    february = g.YearMonth(2027, 2)
    assert _paid(_family([late], state, february)) == {"ex": 900}


def test_the_care_minimum_and_the_adjusted_reduction():
    # A mother beside one child gets 750, which 796.40 already exceeds. With
    # 78 of 84 months, 1,000 less 264.70 is 735.30, so 750 is paid.
    child = _children(1)
    for months, pays in ((60, F("796.40")), (78, F(750))):
        family = [_adjusted(EX, months, child_in_care="c1"), *child]
        assert _paid(_family(family)) == {"ex": pays, "c1": 750}
    # The disabled widow(er)'s share is 1,000 x 1,500/1,750 = 857.10. Less
    # 174.50 it is 682.60, so 750 is paid. The child's share is 642.80.
    shares = {"ex": F("682.60"), "c1": F("642.80")}
    widow = _adjusted(g.Role.DISABLED_WIDOW)
    assert _paid(_family([widow, *child])) == shares
    caring = _adjusted(g.Role.DISABLED_WIDOW, child_in_care="c1")
    assert _paid(_family([caring, *child])) == {**shares, "ex": 750}


@BOTH
def test_months_and_history_before_1978(role):
    # Cohort 1927 could have a benefit from before 1978, whose reduction G
    # doesn't have. It attained 62 in 1989, with at least 36 of 60 months left
    # for a person entitled by 60.
    january = g.YearMonth(1990, 1)
    for months in (60, 36):
        member = _adjusted(role, months, 60, birth_year=1927)
        assert _refusal([member], month=january) is (
            REASON.REDUCED_BENEFIT_HISTORY_BEFORE_1978
        )
    # At most 36 months have passed since 60, so 60 can't be missing. By
    # January 1992, 60 months can have passed and G accepts the input, though
    # no month below full retirement age has zero months left. With nothing
    # to reduce, G needs no history.
    member = _adjusted(role, 0, 60, birth_year=1927)
    with pytest.raises(g.InvalidFamilyInput, match="at most 36 months"):
        _family([member], month=january)
    result = _family([member], month=g.YearMonth(1992, 1))
    assert _paid(result) == {"ex": 1000}


@BOTH
@pytest.mark.parametrize(
    ("year", "month", "months", "pays"),
    [
        # Before 62, only a first entitlement after 60 leaves a month out.
        # Cohort 1927 attains 60 in January 1987 at the earliest.
        (1988, 12, 60, None),
        (1988, 12, 59, "719.70"),
        (1988, 12, 48, "772"),
        # From 62, credited months can explain 24 missing ones, but not 25.
        (1989, 1, 48, None),
        (1991, 1, 36, None),
        (1991, 1, 35, "833.70"),
        # Cohort 1927 can attain 65 in January 1992. From then credited months
        # can explain every missing one.
        (1991, 12, 1, "995.20"),
        (1992, 1, 1, None),
    ],
)
def test_missing_months_can_date_the_entitlement_after_1977(
    role, year, month, months, pays
):
    member = _adjusted(role, months, 60, birth_year=1927)
    month = g.YearMonth(year, month)
    if pays is None:
        assert _refusal([member], month=month) is (
            REASON.REDUCED_BENEFIT_HISTORY_BEFORE_1978
        )
    else:
        # 1,000 less 285 x months / 60, rounded up to a dime.
        assert _paid(_family([member], month=month)) == {"ex": F(pays)}


@BOTH
@pytest.mark.parametrize(
    ("cohort", "year", "age", "months"),
    [(1915, 1984, 68, 24), (1922, 1990, 67, 35)],
)
def test_no_count_dates_an_entitlement_past_retirement_age(
    role, cohort, year, age, months
):
    # In January of these years the person is `age` or a year older, past full
    # retirement age at 65. Credited months from 60 to 65 can explain all 36
    # or 25 missing ones, so the entitlement can date from before 1978. G
    # doesn't check that nobody has a disabled benefit at that age.
    assert year - cohort - 1 == age > 65
    member = _adjusted(role, months, 60, birth_year=cohort)
    assert _refusal([member], month=g.YearMonth(year, 1)) is (
        REASON.REDUCED_BENEFIT_HISTORY_BEFORE_1978
    )


def test_deductions_keep_a_dated_entitlement():
    # Cohort 1927 in December 1988 with 48 of 60 months, inside the maximum.
    # 1,500 shared over OBs of 1,000 and 3 x 750 gives 461.50 and 346.10.
    # 461.50 x .285 x 48/60 = 105.222, up to 105.30.
    month = g.YearMonth(1988, 12)
    widow = _adjusted(g.Role.DISABLED_WIDOW, 48, 60, birth_year=1927)
    children = _children(3)
    assert _paid(_family([widow, *children], month=month)) == {
        "ex": F("356.20"),
        "c1": F("346.10"),
        "c2": F("346.10"),
        "c3": F("346.10"),
    }
    # Without c1 the shares are 600 and 450. 600 x .285 x 48/60 = 136.80.
    assert _after([widow, *children], "c1", month=month) == {
        "ex": F("463.20"),
        "c1": 0,
        "c2": 450,
        "c3": 450,
    }


def _january(role, gross, **fields):
    """January 2026 alone, for a person born in 1964, with G's facts."""
    member = _ex(role, birth_year=1964, **fields)
    person = r.RETBeneficiary(
        "ex",
        (T.DWB,) * 12,
        {1},
        (F(gross),) + (F(0),) * 11,
        (F(1000),) + (F(0),) * 11,
    )
    context = r.RETFamilyMonth(_state(), (member,), PARAMS, {"ex": "one"})
    return r.RecordYear(
        2026,
        "nh",
        r.RecordKind.DECEASED,
        (person,),
        family_maximum_binding_months=frozenset(),
        family_months={1: context},
    )


@BOTH
def test_ret_takes_the_adjusted_rate_from_g(role):
    months = {"reduction_months": 60, "reduction_period_months": 84}
    for gross, fields in (("796.40", months), ("715", {})):
        result = r.apply_ret_year(_january(role, gross, **fields), RET_PARAMS)
        # RET pays whole dollars: 796 and 715.
        assert result.for_beneficiary("ex")[0].payment == int(F(gross))
    for gross, fields in (("715", months), ("796.40", {})):
        with pytest.raises(g.InvalidFamilyInput, match="RET rates"):
            r.apply_ret_year(_january(role, gross, **fields), RET_PARAMS)


# ---------------------------------------------------------------------------
# Deductions: the ex-spouse frees nothing, and gains only with a child in care
# ---------------------------------------------------------------------------
def _after(members, deducted, permanent=True, away=None, month=NOW):
    return _paid(
        g.family_benefits_after_deductions(
            _state(),
            members,
            payment_month=month,
            params=PARAMS,
            deductions={
                deducted: g.BenefitDeduction(OWN_WORK, F(0), permanent)
            },
            households={
                m.beneficiary_id: "two" if m.beneficiary_id == away else "one"
                for m in members
            },
            standalone=True,
        )
    )


@pytest.mark.parametrize("permanent", [False, True])
def test_a_deduction_moves_money_only_inside_the_maximum(permanent):
    # Three children's 2,250 share 1,500, so each gets 500.
    members = [_ex(), *_children(3)]
    assert _paid(_family(members)) == {
        "ex": 715,
        "c1": 500,
        "c2": 500,
        "c3": 500,
    }
    # G takes the event as given. The ex-spouse's frees no room.
    assert _after(members, "ex", permanent) == {
        "ex": 0,
        "c1": 500,
        "c2": 500,
        "c3": 500,
    }
    # One child's leaves 1,500 for two OBs of 750. The ex-spouse keeps 715.
    assert _after(members, "c1", permanent) == {
        "ex": 715,
        "c1": 0,
        "c2": 750,
        "c3": 750,
    }
    # A disabled widow(er) has 1,000 of 3,250 in OBs: a 461.50 share, which
    # pays 461.50 - 131.60 = 329.90. One full permanent deduction frees the
    # whole share, so each child rises to 500 (GN 02603.050A.1). A temporary
    # one keeps the 131.60 for age: (1,500 - 131.60) / 3 = 456.13.
    widow = [_ex(g.Role.DISABLED_WIDOW), *_children(3)]
    assert _paid(_family(widow))["ex"] == F("329.90")
    assert _paid(_family(widow))["c1"] == F("346.10")
    child = _after(widow, "ex", permanent)["c1"]
    assert child == (500 if permanent else F("456.10"))


@pytest.mark.parametrize("permanent", [False, True])
def test_a_childs_deduction_can_raise_the_care_minimum(permanent):
    # A mother beside both children would get 1,500 / 3 = 500, so 715 stands.
    members = [_ex(child_in_care="c1"), *_children()]
    assert _paid(_family(members)) == {"ex": 715, "c1": 750, "c2": 750}
    # Without c2's benefit, a mother and c1 would get 750 each (RS 00615.340).
    assert _after(members, "c2", permanent) == {"ex": 750, "c1": 750, "c2": 0}
    # A temporary deduction frees nothing for another household
    # (GN 02603.050D.1).
    apart = _after(members, "c2", permanent, away="c2")
    assert apart == {"ex": 750 if permanent else 715, "c1": 750, "c2": 0}


def _year(role, kind, excess, *, care=False, children=3):
    """January and February 2026, with G's facts for both months."""
    aged = role is g.Role.SURVIVING_DIVORCED_SPOUSE
    # Cohort 1966 turns 60 in 2026 and has an 84-month period.
    fields = (
        {
            "birth_year": 1966,
            "reduction_months": 84,
            "reduction_period_months": 84,
        }
        if aged
        else {}
    )
    members = (_ex(role, child_in_care=care, **fields), *_children(children))
    lower = RET_PARAMS.for_year(2026).lower_exempt_amount.value
    people = []
    for row in _family(members).beneficiaries:
        key = row.beneficiary_id
        wages = lower + excess[key] if key in excess else F(0)
        people.append(
            r.RETBeneficiary(
                key,
                (kind if key == "ex" else T.CHILD,) * 12,
                {1, 2},
                (row.auxiliary_payable,) * 2 + (F(0),) * 10,
                (row.original_benefit,) * 2 + (F(0),) * 10,
                earnings=r.WorkEarnings((wages,) + (F(0),) * 11),
            )
        )
    context = r.RETFamilyMonth(
        _state(), members, PARAMS, {m.beneficiary_id: "one" for m in members}
    )
    return r.RecordYear(
        2026,
        "nh",
        r.RecordKind.DECEASED,
        tuple(people),
        # Two children's 1,500 is exactly the maximum, so it doesn't bind.
        family_maximum_binding_months=frozenset(
            {1, 2} if children > 2 else ()
        ),
        family_months={1: context, 2: context},
    )


def _payments(record):
    result = r.apply_ret_year(record, RET_PARAMS)
    return {
        b.beneficiary_id: tuple(
            m.payment for m in result.for_beneficiary(b.beneficiary_id)
        )[:2]
        for b in record.beneficiaries
    }


UNCHANGED = {
    "ex": (715, 715),
    "c1": (500, 500),
    "c2": (500, 500),
    "c3": (500, 500),
}


def test_ret_the_ex_spouses_own_excess_changes_no_childs_benefit():
    # 20 CFR 404.435(a)(6) charges no own excess to a DWB month.
    assert _payments(_year(EX, T.DWB, {"ex": 100_000})) == UNCHANGED
    # An aged ex-spouse's 2,860 over the limit charges 1,430: both months.
    # That deduction frees nothing either.
    aged = _year(g.Role.SURVIVING_DIVORCED_SPOUSE, T.WIDOW, {"ex": 2860})
    assert _payments(aged) == {**UNCHANGED, "ex": (0, 0)}


def test_ret_charges_the_ex_spouses_excess_to_a_mothers_month():
    # A mother's or father's benefit in January and DWB in February, on one
    # record.
    caring = (g.Beneficiary("ex", g.Role.MOTHER_FATHER), *_children())
    disabled = (_ex(), *_children())
    january, february = _family(caring).by_id(), _family(disabled).by_id()
    lower = RET_PARAMS.for_year(2026).lower_exempt_amount.value
    people = []
    for key in ("ex", "c1", "c2"):
        kinds = (T.CHILD,) * 12
        if key == "ex":
            kinds = (T.MOTHER_FATHER,) + (T.DWB,) * 11
        wages = lower + 1000 if key == "ex" else F(0)
        rows = (january[key], february[key])
        people.append(
            r.RETBeneficiary(
                key,
                kinds,
                {1, 2},
                tuple(x.auxiliary_payable for x in rows) + (F(0),) * 10,
                tuple(x.original_benefit for x in rows) + (F(0),) * 10,
                earnings=r.WorkEarnings((F(0), wages) + (F(0),) * 10),
            )
        )
    homes = {"ex": "one", "c1": "one", "c2": "one"}
    record = r.RecordYear(
        2026,
        "nh",
        r.RecordKind.DECEASED,
        tuple(people),
        family_maximum_binding_months=frozenset({1}),
        family_months={
            month: r.RETFamilyMonth(_state(), members, PARAMS, homes)
            for month, members in ((1, caring), (2, disabled))
        },
    )
    # Each gets 500 in January. 1,000 over the limit charges 500, so the
    # children rise to 750. February's DWB isn't charged.
    assert _payments(record) == {
        "ex": (0, 715),
        "c1": (750, 750),
        "c2": (750, 750),
    }


@pytest.mark.parametrize(
    ("over", "left", "rate", "paid"),
    [
        (0, 72, "755.70", (755,) * 12),
        # 1,000 over the limit charges 500, all to January. 285 x 71/84 is
        # 240.892..., up to 240.90.
        (1000, 71, "759.10", (255,) + (755,) * 5 + (759,) * 6),
        # A large excess takes January through July and none of the disabled
        # months. Only January through June, before 62, leave the reduction.
        # 285 x 66/84 is 223.928..., up to 224.
        (99_000, 66, "776", (0,) * 7 + (776,) * 5),
    ],
)
def test_an_earlier_work_deduction_raises_a_later_dwb_rate(
    over, left, rate, paid
):
    # Born July 2, 1964, the person is first entitled to the aged benefit in
    # July 2025, 12 months after attaining 60: 72 of 84 months, or 755.70.
    # The person attains 62 in July 2026 and has the disabled benefit from
    # August.
    aged = g.Role.SURVIVING_DIVORCED_SPOUSE
    first = _adjusted(aged, 72, birth_year=1964)
    at_62 = _adjusted(aged, left, birth_year=1964)
    later = _adjusted(EX, left, birth_year=1964)
    members = (first,) * 6 + (at_62,) + (later,) * 5
    lower = RET_PARAMS.for_year(2026).lower_exempt_amount.value
    wages = lower + over if over else F(0)
    person = r.RETBeneficiary(
        "ex",
        (T.WIDOW,) * 7 + (T.DWB,) * 5,
        set(range(1, 13)),
        (F("755.70"),) * 6 + (F(rate),) * 6,
        (F(1000),) * 12,
        earnings=r.WorkEarnings((wages,) + (F(0),) * 11),
    )
    record = r.RecordYear(
        2026,
        "nh",
        r.RecordKind.DECEASED,
        (person,),
        family_maximum_binding_months=frozenset(),
        family_months={
            month: r.RETFamilyMonth(_state(), (member,), PARAMS, {"ex": "one"})
            for month, member in enumerate(members, 1)
        },
    )
    result = r.apply_ret_year(record, RET_PARAMS)
    assert tuple(m.payment for m in result.for_beneficiary("ex")) == paid
    # R3 gives the same count from the months that RET credits.
    credited = result.crediting_months["ex"]
    claim = arf.ARFClaim(
        arf.ARFBenefitKind.WIDOW,
        date(1964, 7, 2),
        g.YearMonth(2025, 7),
        F(1000),
        partial_work_deduction_months={
            g.YearMonth(2026, month) for month in credited
        },
    )
    july = arf.apply_arf(
        claim, payment_month=g.YearMonth(2026, 7), params=PARAMS
    )
    assert july.adjusted_reduction_months == left


def test_ret_a_childs_excess_raises_only_the_other_children():
    # 2,000 over the limit charges 1,000: the child's 500 in both months.
    # The other two children rise to 750. The ex-spouse stays at 715.
    assert _payments(_year(EX, T.DWB, {"c1": 2000})) == {
        "ex": (715, 715),
        "c1": (0, 0),
        "c2": (750, 750),
        "c3": (750, 750),
    }


def test_ret_a_childs_excess_can_raise_the_care_minimum():
    # 3,000 over the limit charges 1,500: c2's 750 in both months.
    case = _year(EX, T.DWB, {"c2": 3000}, care="c1", children=2)
    assert _payments(case) == {
        "ex": (750, 750),
        "c1": (750, 750),
        "c2": (0, 0),
    }


@pytest.mark.parametrize("kind", list(T))
def test_ret_pairs_the_ex_spouse_only_with_dwb(kind):
    if kind is T.DWB:
        assert _payments(_year(EX, kind, {})) == UNCHANGED
        return
    with pytest.raises(
        g.InvalidFamilyInput, match="G and RET benefit types differ"
    ):
        _year(EX, kind, {})
