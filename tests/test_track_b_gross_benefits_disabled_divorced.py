"""A disabled surviving divorced spouse: the DWB rate, outside the maximum.

Verification class: statutory conformance on invented records, with no
population, behavioral or forecast claim. The reference family has a $1,000
PIA and a $1,500 maximum. A widow(er)'s original benefit (OB) is $1,000 and
a surviving child's is $750. The DWB reduction is 28.5 percent, rounded up
to a dime, so $1,000 pays 1,000 - 285 = $715.
"""

from __future__ import annotations

from fractions import Fraction as F

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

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
    assert (
        "you are at least 50 years old and have a disability"
        in source_text("ecfr_20cfr404_subpart_d")
    )
    regulation = ret_source_text("ecfr_20cfr404_subpart_e")
    assert (
        "individual entitled as a divorced spouse or surviving divorced "
        "spouse will not be reduced pursuant to this section" in regulation
    )
    assert "You are deemed to be age 60" in regulation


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
    # With a maximum above the 2,500 of OBs, both roles pay 715, 750, 750.
    # At 1,500 the disabled widow(er) shares it and the ex-spouse doesn't.
    for maximum, widow in ((2500, (715, 750, 750)), (1500, (429, 450, 450))):
        state = _state(maximum=maximum)
        inside = _family([_ex(g.Role.DISABLED_WIDOW), *_children()], state)
        outside = _family([_ex(), *_children()], state)
        assert tuple(_paid(inside).values()) == widow
        assert tuple(_paid(outside).values()) == (715, 750, 750)
        # Both report the fixed 28.5 percent as their age factor.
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
@pytest.mark.parametrize(
    "fields",
    [
        {"reduction_months": 1},
        {"reduction_period_months": 60},
        {"reduction_months": 60, "reduction_period_months": 60},
        {"first_entitlement_child_in_care": False},
    ],
)
def test_the_fixed_reduction_takes_no_reduction_months(role, fields):
    with pytest.raises(g.InvalidFamilyInput):
        _ex(role, **fields)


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
# Deductions: the ex-spouse frees nothing, and gains only with a child in care
# ---------------------------------------------------------------------------
def _after(members, deducted, permanent=True):
    return _paid(
        g.family_benefits_after_deductions(
            _state(),
            members,
            payment_month=NOW,
            params=PARAMS,
            deductions={
                deducted: g.BenefitDeduction(OWN_WORK, F(0), permanent)
            },
            households={m.beneficiary_id: "one" for m in members},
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


def _year(role, kind, excess, *, care=False, children=3):
    """January and February 2026, with G's facts for both months."""
    aged = role is g.Role.SURVIVING_DIVORCED_SPOUSE
    fields = (
        {"reduction_months": 60, "reduction_period_months": 60} if aged else {}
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
    # Act 203(f)(1) charges no own excess to a DWB month.
    assert _payments(_year(EX, T.DWB, {"ex": 100_000})) == UNCHANGED
    # An aged ex-spouse's 2,860 over the limit charges 1,430: both months.
    # That deduction frees nothing either.
    aged = _year(g.Role.SURVIVING_DIVORCED_SPOUSE, T.WIDOW, {"ex": 2860})
    assert _payments(aged) == {**UNCHANGED, "ex": (0, 0)}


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
