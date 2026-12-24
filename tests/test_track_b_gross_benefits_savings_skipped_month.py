"""A refused month after a month that 403(a)(5) can protect (issue 682).

Verification class: statutory conformance on invented families. No
population, behavioral or forecast claim. The worked examples take their
amounts from the Act, in comments. The Hypothesis property works out from the
declared facts whether a protection could start, and then compares the
guard's payment with the formula's own result.

RS 00630.400 starts the 1972 Family Payment Saving Clause on four
conditions: two or more persons entitled; benefits reduced for the maximum
and at least one of them for age; a PIA increase the following month; and a
lower total after it. A month whose formula G can't compute has no total, so
the fourth condition stays open and a protection may exist.
"""

from dataclasses import replace
from fractions import Fraction as F

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from populace_dynamics.track_b import gross_benefits as g
from tests.track_b_gross_benefit_support import (
    poms_bend_point_table,
    source_text,
    ssa_params,
)

PARAMS = ssa_params()
NOV, DEC = g.YearMonth(2026, 11), g.YearMonth(2026, 12)
JAN, FEB = g.YearMonth(2027, 1), g.YearMonth(2027, 2)
MAR = g.YearMonth(2027, 3)
OPERATIONAL = g.SavingsClauseReading.SSA_OPERATIONAL
LITERAL = g.SavingsClauseReading.LITERAL_REFUSAL
READINGS = (OPERATIONAL, LITERAL)
REASON = g.UnsupportedReason
UNKNOWN = REASON.SAVINGS_CLAUSE_HISTORY_UNKNOWN
MEMBERSHIP = REASON.SAVINGS_CLAUSE_MEMBERSHIP_CHANGE
FINALITY = g.RecordCondition.ADMINISTRATIVE_FINALITY


def guard(reading=OPERATIONAL, *, first=NOV, unknown=False):
    return g.SavingsClauseGuard(
        first, earlier_months_unknown=unknown, reading=reading
    )


def retired(pia, maximum, *, months=60, hold=False):
    return g.RecordState(
        g.FamilyKind.RETIREMENT,
        F(pia),
        F(maximum),
        worker=g.OwnBenefit(
            g.OwnBenefitKind.OLD_AGE, F(pia), reduction_months=months
        ),
        conditions={FINALITY} if hold else set(),
    )


def children(*names):
    return [g.Beneficiary(name, g.Role.CHILD) for name in names]


def benefits(state, members, month):
    return g.family_benefits(
        state, members, payment_month=month, params=PARAMS, standalone=True
    )


def step(value, route, state, members, *, give_pia=True):
    """Feed one month through one public route; ``skip`` returns None.

    ``household_month_outcome`` always passes the record's PIA.
    """
    month = value.next_month
    pia = state.pia if give_pia else None
    if route == "skip":
        value.skip(month, pia=pia)
        return None
    if route == "evaluate":
        return value.evaluate(
            "record", 1, lambda: benefits(state, members, month), pia=pia
        )
    return g.household_month_outcome(
        {"record": g.HouseholdRecord("worker", state, members)},
        payment_month=month,
        params=PARAMS,
        guards={"record": value},
    )


def reason(outcome):
    return None if outcome.supported else outcome.unsupported.reason


def record(outcome):
    paid = outcome.benefits
    if type(paid) is g.HouseholdBenefits:
        return paid.records["record"]
    return paid


def amounts(outcome):
    paid = record(outcome)
    return paid.worker_benefit, *(
        row.auxiliary_payable for row in paid.beneficiaries
    )


# ---------------------------------------------------------------------------
# The issue's two families
# ---------------------------------------------------------------------------
def issue_state(month, *, hold=False):
    """A worker born in 1963, claiming 60 months early on a $2,000 PIA.

    An invented 2 percent increase takes effect each December from 2025.
    """
    increases = month.year - 2025 + (month.month == 12)
    return g.record_state(
        g.WorkerRecord(
            g.FamilyKind.RETIREMENT,
            2025,
            F(2000),
            cola_percents=(2,) * increases,
            worker_reduction_months=60,
            worker_birth_year=1963,
            conditions={FINALITY} if hold else set(),
        ),
        PARAMS,
    )


def issue_members(month, *, wife):
    """The younger child leaves in December and the wife in January.

    The younger child was in her care, so December turns on whether the
    care in her first month still exempts her from the age reduction.
    """
    names = ("older", "younger") if month == NOV else ("older",)
    members = children(*names)
    if wife and month in (NOV, DEC):
        members.append(
            g.Beneficiary(
                "wife",
                g.Role.DIVORCED_SPOUSE,
                birth_year=1964,
                reduction_months=48,
                child_in_care="younger" if month == NOV else False,
                first_entitlement_child_in_care=True,
            )
        )
    return members


def test_issue_amounts_follow_from_the_act():
    # RS 00605.900 gives 2025 maximum bend points $1,567, $2,262, $2,950.
    assert poms_bend_point_table()[2025][2:] == (1567, 2262, 2950)
    # 150% x 1,567 + 272% x (2,000 - 1,567) = 2,350.50 + 1,177.76
    # = 3,528.26, floored to 3,528.20. Two 2 percent increases, each
    # floored to a dime, give 3,598.70 and 3,670.60.
    november, january = issue_state(NOV), issue_state(JAN)
    assert (november.pia, november.family_maximum) == (F(2040), F("3598.7"))
    assert (january.pia, january.family_maximum) == (F("2080.8"), F("3670.6"))


@pytest.mark.parametrize(
    "route, give_pia",
    [
        ("skip", True),
        ("skip", False),
        ("evaluate", True),
        ("evaluate", False),
        ("household", True),
    ],
)
@pytest.mark.parametrize("wife", (True, False))
def test_issue_families_are_refused_from_january(wife, route, give_pia):
    value = guard()
    other = "evaluate" if route == "skip" else route
    november = step(
        value, other, issue_state(NOV), issue_members(NOV, wife=wife)
    )
    # Worker: 36 x 5/9% + 24 x 5/12% = 30% off 2,040.00 leaves 1,428.00.
    # Children: (3,598.70 - 2,040.00) / 2 = 779.35, floored to 779.30.
    # The wife, 50% of 2,040.00, is outside the maximum (403(a)(3)(C)).
    expected = (F(1428), F("779.3"), F("779.3"))
    assert amounts(november) == expected + ((F(1020),) if wife else ())
    december = step(
        value,
        route,
        issue_state(DEC),
        issue_members(DEC, wife=wife),
        give_pia=give_pia,
    )
    if route != "skip":
        assert reason(december) is (
            REASON.DIVORCED_SPOUSE_CARE_HISTORY if wife else MEMBERSHIP
        )
    # The worker and older child would get 1,456.50 + 1,040.40 = 2,496.90,
    # below November's 1,428.00 + 2 x 779.30 = 2,986.60.
    assert value.unknown_since == DEC
    seen = route != "skip" and not wife
    for month in (JAN, FEB):
        outcome = step(
            value, other, issue_state(month), issue_members(month, wife=wife)
        )
        assert reason(outcome) is (MEMBERSHIP if seen else UNKNOWN)
    assert value.unknown_since == DEC


@pytest.mark.parametrize("give_pia", (True, False))
def test_issue_january_refusal_does_not_depend_on_the_given_pia(give_pia):
    value = guard()
    step(value, "evaluate", issue_state(NOV), issue_members(NOV, wife=True))
    step(value, "skip", issue_state(DEC), (), give_pia=give_pia)
    outcome = step(
        value, "evaluate", issue_state(JAN), issue_members(JAN, wife=True)
    )
    assert reason(outcome) is UNKNOWN
    assert outcome.unsupported.detail == (
        "a skipped or pre-entitlement month may carry an unknown "
        "203(a)(5) protection"
    )
    assert value.unknown_since == DEC


@pytest.mark.parametrize("give_pia", (True, False))
@pytest.mark.parametrize("wife", (True, False))
def test_literal_reading_keeps_its_answers(wife, give_pia):
    value = guard(LITERAL)
    step(value, "evaluate", issue_state(NOV), issue_members(NOV, wife=wife))
    step(value, "skip", issue_state(DEC), (), give_pia=give_pia)
    assert value.protected_total == F("2986.6")
    assert value.protected_since == NOV
    assert value.unknown_since == DEC
    january, february = (
        step(
            value,
            "evaluate",
            issue_state(month),
            issue_members(month, wife=wife),
        )
        for month in (JAN, FEB)
    )
    assert reason(january) is UNKNOWN
    assert reason(february) is REASON.SAVINGS_CLAUSE


def test_household_refused_before_any_record_is_computed():
    """In December the older child is also on a second worker's record."""
    values = {"record": guard(), "second": guard()}
    survivor = g.RecordState(
        g.FamilyKind.SURVIVOR,
        F(1000),
        F(1500),
        widow_drc_savings_clause=False,
    )
    seen = []
    for month in (NOV, DEC, JAN):
        names = ("other", "older") if month == DEC else ("other",)
        seen.append(
            g.household_month_outcome(
                {
                    "record": g.HouseholdRecord(
                        "worker",
                        issue_state(month),
                        issue_members(month, wife=False),
                    ),
                    "second": g.HouseholdRecord(
                        "dead", survivor, children(*names)
                    ),
                },
                payment_month=month,
                params=PARAMS,
                guards=values,
            )
        )
    november, december, january = seen
    assert november.supported
    assert reason(december) is REASON.COMBINED_FAMILY_MAXIMUM
    assert reason(january) is UNKNOWN
    assert january.unsupported.record_id == "record"
    assert values["record"].unknown_since == DEC
    # The second record's maximum didn't bind in November (one child at
    # 75% of 1,000 = 750, below 1,500), so its history stays known.
    assert values["second"].unknown_since is None


OCT = g.YearMonth(2026, 10)


def linked_household(month):
    """Two divorced workers whose former spouses have open care histories.

    Child 6 leaves record 3 in November and child 5 leaves record 1 in
    December. Each former spouse cared for that child, so record 3 refuses
    in November and record 1 in December. Both remarry in January.
    """
    increases = month.year - 2025 + (month.month == 12)
    state = g.record_state(
        g.WorkerRecord(
            g.FamilyKind.RETIREMENT,
            2025,
            F("1892.8"),
            cola_percents=(2,) * increases,
            worker_reduction_months=60,
            worker_birth_year=1963,
        ),
        PARAMS,
    )

    def former(name, child, in_care):
        return g.Beneficiary(
            name,
            g.Role.DIVORCED_SPOUSE,
            birth_year=1963,
            reduction_months=60,
            child_in_care=child if in_care else False,
            first_entitlement_child_in_care=True,
        )

    before_december = month in (OCT, NOV)
    one = children("child 7", *(("child 5",) if before_december else ()))
    three = children(*(("child 6",) if month == OCT else ()))
    if before_december or month == DEC:
        one.append(former("adult 2", "child 5", before_december))
        three.append(former("adult 4", "child 6", month == OCT))
    return {
        "one": g.HouseholdRecord("worker 1", state, one),
        "three": g.HouseholdRecord("worker 3", state, three),
    }


@pytest.mark.parametrize(
    "november, unknown_since",
    [("refused for record 3", DEC), ("not computed", NOV)],
)
def test_a_linked_records_refusal_doesnt_hide_novembers_cut(
    november, unknown_since
):
    """Record 1 stays refused however its November result is lost.

    150% x 1,567 + 272% x (1,892.80 - 1,567) = 3,236.67, floored to 3,236.60.
    One 2 percent increase gives a PIA of 1,930.60 and a maximum of 3,301.30,
    so the two children share 1,370.70 in October and November. December's
    increase could start a protection that nobody can check.
    """
    values = {key: guard(first=OCT) for key in linked_household(OCT)}
    seen = {}
    for month in (OCT, NOV, DEC, JAN, FEB):
        records = linked_household(month)
        if month == NOV and november == "not computed":
            for key, value in values.items():
                value.skip(month, pia=records[key].state.pia)
            continue
        seen[month] = g.household_month_outcome(
            records, payment_month=month, params=PARAMS, guards=values
        )
    october = seen[OCT].benefits.records["one"]
    assert october.worker_benefit == F("1351.4")
    assert [
        row.auxiliary_payable
        for row in october.beneficiaries
        if row.beneficiary_id.startswith("child")
    ] == [F("685.3")] * 2
    care = REASON.DIVORCED_SPOUSE_CARE_HISTORY
    if NOV in seen:
        assert reason(seen[NOV]) is care
        assert seen[NOV].unsupported.record_id == "three"
    assert reason(seen[DEC]) is care
    assert seen[DEC].unsupported.record_id == "one"
    for month in (JAN, FEB):
        assert reason(seen[month]) is UNKNOWN
        assert seen[month].unsupported.record_id == "one"
    assert values["one"].unknown_since == unknown_since


def test_one_refused_record_leaves_the_other_records_history_known():
    values = {"record": guard(), "second": guard()}
    for month in (NOV, DEC, JAN):
        up = month != NOV
        outcome = g.household_month_outcome(
            {
                "record": g.HouseholdRecord(
                    "w1",
                    retired(1010 if up else 1000, 1500, hold=month == DEC),
                    children("a", "b"),
                ),
                "second": g.HouseholdRecord(
                    "w2",
                    retired(1010 if up else 1000, 1515 if up else 1500),
                    children("c", "d"),
                ),
            },
            payment_month=month,
            params=PARAMS,
            guards=values,
        )
        expected = {NOV: None, DEC: REASON.ADMINISTRATIVE_FINALITY}
        assert reason(outcome) is expected.get(month, UNKNOWN)
    assert outcome.unsupported.record_id == "record"
    assert values["record"].unknown_since == DEC
    assert values["second"].unknown_since is None


# ---------------------------------------------------------------------------
# Each condition switched off alone: the answer stays as it was
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("route", ("skip", "evaluate", "household"))
def test_all_conditions_met_is_the_control(route):
    value = guard()
    step(value, "evaluate", retired(1000, 1500), children("a", "b"))
    step(value, route, retired(1010, 1500, hold=True), children("a"))
    january = step(value, "evaluate", retired(1010, 1500), children("a"))
    assert reason(january) is UNKNOWN


@pytest.mark.parametrize("route", ("skip", "evaluate", "household"))
@pytest.mark.parametrize("reading", READINGS)
def test_a_maximum_that_does_not_bind_starts_nothing(reading, route):
    value = guard(reading)
    # One child at 500 uses exactly the room under 1,500.
    november = step(value, "evaluate", retired(1000, 1500), children("a"))
    assert amounts(november) == (F(700), F(500))
    step(value, route, retired(1010, 1515, hold=True), children("a"))
    january = step(value, "evaluate", retired(1010, 1515), children("a"))
    assert amounts(january) == (F(707), F(505))
    assert value.unknown_since is None


def lone_widow(pia, *, hold=False):
    """One widow whose $1,100 OB passes a $1,000 maximum."""
    state = g.RecordState(
        g.FamilyKind.SURVIVOR,
        F(pia),
        F(pia),
        widow_drc_savings_clause=False,
        insured_at_death=g.InsuredAtDeath.FULLY,
        conditions={FINALITY} if hold else set(),
    )
    widow = g.Beneficiary(
        "widow",
        g.Role.WIDOW,
        reduction_months=60,
        reduction_period_months=60,
        original_benefit_basis=F(pia) * F(11, 10),
    )
    return state, [widow]


@pytest.mark.parametrize("route", ("skip", "evaluate", "household"))
@pytest.mark.parametrize("reading", READINGS)
def test_one_entitled_person_starts_nothing(reading, route):
    value = guard(reading)
    november = step(value, "evaluate", *lone_widow(1000))
    assert record(november).family_maximum_binding
    # The maximum leaves 1,000.00; 28.5% off for age leaves 715.00.
    assert amounts(november) == (None, F(715))
    step(value, route, *lone_widow(1010, hold=True))
    # 1,010.00 x 71.5% = 722.15, floored to 722.10.
    january = step(value, "evaluate", *lone_widow(1010))
    assert amounts(january) == (None, F("722.1"))
    assert value.unknown_since is None


@pytest.mark.parametrize("route", ("skip", "evaluate", "household"))
@pytest.mark.parametrize("reading", READINGS)
def test_nobody_reduced_for_age_starts_nothing_operationally(reading, route):
    value = guard(reading)
    november = step(
        value, "evaluate", retired(1000, 1500, months=0), children("a", "b")
    )
    assert amounts(november) == (F(1000), F(250), F(250))
    step(value, route, retired(1010, 1500, months=0, hold=True), children("a"))
    january = step(
        value, "evaluate", retired(1010, 1500, months=0), children("a")
    )
    if reading is LITERAL:
        # The Act's text has no age condition.
        assert reason(january) is UNKNOWN
        return
    # The child's room is 1,500 - 1,010 = 490, below 50% of 1,010.
    assert amounts(january) == (F(1010), F(490))
    assert value.unknown_since is None


@pytest.mark.parametrize("route", ("skip", "evaluate", "household"))
def test_an_age_reduction_outside_the_maximum_starts_nothing(route):
    """Act 203(a)(3)(C) sets the divorced wife's benefit apart."""
    assert (
        "shall be determined without regard to this subsection"
    ) in source_text("ssa_act_203")
    wife = g.Beneficiary(
        "wife",
        g.Role.DIVORCED_SPOUSE,
        reduction_months=36,
        child_in_care=False,
        first_entitlement_child_in_care=False,
    )
    value = guard()
    step(
        value,
        "evaluate",
        retired(1000, 1500, months=0),
        [*children("a", "b"), wife],
    )
    step(value, route, retired(1010, 1500, months=0, hold=True), [wife])
    january = step(
        value, "evaluate", retired(1010, 1500, months=0), children("a")
    )
    assert amounts(january) == (F(1010), F(490))
    assert value.unknown_since is None


@pytest.mark.parametrize("route", ("skip", "evaluate", "household"))
@pytest.mark.parametrize("reading", READINGS)
@pytest.mark.parametrize(
    "pia, paid",
    [
        (1000, (F(700), F(500))),
        # 990 x 70% = 693; the child's 50% is 495, within 1,500 - 990.
        (990, (F(693), F(495))),
    ],
)
def test_a_pia_that_does_not_rise_starts_nothing(reading, route, pia, paid):
    value = guard(reading)
    step(value, "evaluate", retired(1000, 1500), children("a", "b"))
    step(value, route, retired(pia, 1500, hold=True), children("a"))
    january = step(value, "evaluate", retired(pia, 1500), children("a"))
    assert amounts(january) == paid
    assert value.unknown_since is None


# ---------------------------------------------------------------------------
# Other orders of refused months
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "skipped, later, since",
    [
        # Two refused months: the rise is in the first or the second.
        ((1010, 1010), 1010, DEC),
        ((1000, 1010), 1010, DEC),
        ((1000, 1000), 1010, JAN),
        ((1000, 1000), 1000, None),
        # The PIA falls and rises again, or rises and falls back.
        ((990, 1000), 1000, DEC),
        ((990, 990), 1000, JAN),
        ((1010, 1000), 1000, DEC),
        ((990, 990), 990, None),
        # A missing PIA in either refused month.
        ((None, 1000), 1000, DEC),
        ((1000, None), 1000, DEC),
    ],
)
def test_runs_of_refused_months(skipped, later, since):
    value = guard()
    value.admit(benefits(retired(1000, 1500), children("a", "b"), NOV))
    for month, pia in zip((DEC, JAN), skipped, strict=True):
        value.skip(month, pia=pia)
    outcome = step(value, "evaluate", retired(later, 1500), children("a"))
    assert reason(outcome) is (None if since is None else UNKNOWN)
    assert value.unknown_since == since


@pytest.mark.parametrize("reading", READINGS)
def test_a_second_refused_month_keeps_the_first_unknown_month(reading):
    value, family = guard(reading), children("a", "b")
    step(value, "evaluate", retired(1000, 1500), family)
    step(value, "skip", retired(1010, 1500), family)
    january = step(value, "evaluate", retired(1010, 1500), family)
    assert reason(january) is UNKNOWN
    # January could start a protection too, and February's PIA is higher.
    step(value, "skip", retired(1020, 1500), family)
    assert value.unknown_since == DEC


@pytest.mark.parametrize("reading", READINGS)
@pytest.mark.parametrize(
    "unknown, pia, later, since",
    [
        (False, 1000, 1000, None),
        (False, 1000, 1010, NOV),
        (False, None, 1000, NOV),
        (True, 1000, 1000, g.YearMonth(2026, 10)),
    ],
)
def test_a_refused_first_month(reading, unknown, pia, later, since):
    value = guard(reading, unknown=unknown)
    value.skip(NOV, pia=pia)
    outcome = step(value, "evaluate", retired(later, 1500), children("a"))
    assert reason(outcome) is (None if since is None else UNKNOWN)
    assert value.unknown_since == since


def test_a_month_with_nobody_under_the_maximum_is_still_paid():
    """403(a)(4) never decreases the worker's own benefit."""
    value = guard()
    step(value, "evaluate", retired(1000, 1500), children("a", "b"))
    step(value, "skip", retired(1010, 1500), ())
    assert amounts(step(value, "evaluate", retired(1010, 1500), ())) == (
        F(707),
    )
    february = step(value, "evaluate", retired(1010, 1500), children("a"))
    assert reason(february) is UNKNOWN


@pytest.mark.parametrize("hold", (True, False))
def test_an_unknown_history_hides_a_later_membership_change(hold):
    """One child leaves in December 2027 and the other in February 2028.

    A guard that sees every month refuses February 2028 for the membership
    change, although only the worker is left. After a refused December
    2026 the history is unknown before that change, and G pays February.
    """
    value = guard()
    while value.next_month != g.YearMonth(2028, 3):
        month = value.next_month
        names = (
            ("older", "younger")
            if month < g.YearMonth(2027, 12)
            else ("older",) if month < g.YearMonth(2028, 2) else ()
        )
        state = issue_state(month, hold=hold and month == DEC)
        outcome = step(value, "evaluate", state, children(*names))
        if month == g.YearMonth(2027, 12):
            assert reason(outcome) is (UNKNOWN if hold else MEMBERSHIP)
    if hold:
        # The third increase makes the PIA 2,122.416, floored to 2,122.40;
        # 70% of it is 1,485.68, floored to 1,485.60.
        assert amounts(outcome) == (F("1485.6"),)
    else:
        assert reason(outcome) is MEMBERSHIP


def disabled_state(month, *, hold=False):
    """A disabled worker whose maximum equals the PIA.

    2024 AIME $800, below the first bend point: 90% is a $720 PIA.
    403(a)(6) takes the lesser of 85% of AIME ($680) and 150% of the PIA
    ($1,080), but no less than the PIA: $720.
    """
    return g.record_state(
        g.WorkerRecord(
            g.FamilyKind.DISABILITY,
            2024,
            F(720),
            cola_percents=(2,) if month == NOV else (2, 2),
            aime=800,
            first_dib_entitlement=g.YearMonth(2024, 6),
            worker_birth_year=1962,
            conditions={FINALITY} if hold else set(),
        ),
        PARAMS,
    )


def method_c_state(month, *, hold=False):
    """An unreduced worker, born in 1963, with a $2,000 PIA for 2025."""
    return g.record_state(
        g.WorkerRecord(
            g.FamilyKind.RETIREMENT,
            2025,
            F(2000),
            cola_percents=(2,) * (month.year - 2030 + (month.month == 12) + 1),
            worker_birth_year=1963,
            conditions={FINALITY} if hold else set(),
        ),
        PARAMS,
    )


def method_c_members(month):
    """A spouse whose own benefit began 36 months early, and children.

    The spouse first claimed the spouse's benefit at full retirement age,
    so ``reduction_months`` is zero.
    """
    first = month == g.YearMonth(2030, 11)
    spouse = g.Beneficiary(
        "spouse",
        g.Role.SPOUSE,
        own_benefit_first=True,
        own_benefit=g.OwnBenefit(
            g.OwnBenefitKind.OLD_AGE,
            F("394.7") if first else F("402.5"),
            reduction_months=36,
            birth_year=1962,
        ),
    )
    return [spouse, *children(*(("a", "b") if first else ("a",)))]


def test_a_spouses_own_early_benefit_reduces_the_spouses_benefit():
    # November: 3,598.70 - 2,040 = 1,558.70 for three people, so the spouse's
    # share is 519.50. The own benefit is 80% of 394.70, floored to 315.70,
    # and 402(q)(3)(B)(i) takes the difference of 79.00: 440.50. The spouse
    # uses 440.50 - 315.70 = 124.80 of the maximum, so each child gets
    # (1,558.70 - 124.80) / 2, floored to 716.90. In all 3,914.30.
    # December: 3,670.60 - 2,080.80 = 1,589.80 for two people, 794.90 each.
    # 402.50 - 322.00 = 80.50 leaves 714.40 and uses 392.40, and the child
    # gets the original benefit, 1,040.40. In all 3,835.60, which is lower.
    november, december = g.YearMonth(2030, 11), g.YearMonth(2030, 12)
    totals = []
    for month, rate, reduced in (
        (november, "519.5", "440.5"),
        (december, "794.9", "714.4"),
    ):
        result = benefits(
            method_c_state(month), method_c_members(month), month
        )
        row = result.beneficiaries[0]
        assert row.age_reduction_factor == 1
        assert (row.family_maximum_rate, row.age_adjusted_rate) == (
            F(rate),
            F(reduced),
        )
        totals.append(g.savings_clause_total(result))
    assert totals == [F("3914.3"), F("3835.6")]


@settings(max_examples=60, deadline=None)
@given(
    own_pia=st.integers(1, 9000),
    own_months=st.integers(0, 60),
    months=st.integers(0, 60),
    first=st.booleans(),
    maximum=st.integers(2001, 3600),
)
def test_a_spouses_two_rates_differ_exactly_when_402q_reduces(
    own_pia, own_months, months, first, maximum
):
    spouse = g.Beneficiary(
        "spouse",
        g.Role.SPOUSE,
        months,
        own_benefit_first=first,
        own_benefit=g.OwnBenefit(
            g.OwnBenefitKind.OLD_AGE,
            F(own_pia, 10),
            reduction_months=own_months,
        ),
    )
    result = benefits(
        retired(2000, maximum, months=0), [spouse, *children("a")], NOV
    )
    row = result.beneficiaries[0]
    if not row.entitled:
        return
    # 402(q)(3) applies when the own benefit came first: its reduction, plus
    # the spouse's own reduction of an excess above zero.
    excess = row.family_maximum_rate > F(own_pia, 10)
    reduced = (own_months or (months and excess)) if first else months
    assert (row.age_adjusted_rate < row.family_maximum_rate) == bool(reduced)


@pytest.mark.parametrize("route", ("skip", "evaluate", "household"))
def test_that_reduction_can_start_a_protection_in_a_refused_month(route):
    november, december = g.YearMonth(2030, 11), g.YearMonth(2030, 12)
    january = g.YearMonth(2031, 1)
    value = guard(first=november)
    seen = {}
    for month in (november, december, january):
        held = month == december
        seen[month] = step(
            value,
            route if held or route != "skip" else "evaluate",
            method_c_state(month, hold=held),
            method_c_members(month),
        )
    assert seen[november].supported
    assert value.unknown_since == december
    assert reason(seen[january]) is UNKNOWN


def test_that_reduction_counts_when_every_month_is_computed():
    november, december = g.YearMonth(2030, 11), g.YearMonth(2030, 12)
    value = guard(first=november)
    outcomes = [
        step(value, "evaluate", method_c_state(month), method_c_members(month))
        for month in (november, december)
    ]
    assert outcomes[0].supported
    # One child left as the PIA rose and the total fell.
    assert reason(outcomes[1]) is MEMBERSHIP


def test_without_the_spouses_early_claim_nobody_is_reduced():
    """The control: the same family, with the own benefit at full age."""
    november, december = g.YearMonth(2030, 11), g.YearMonth(2030, 12)
    january = g.YearMonth(2031, 1)
    value = guard(first=november)
    for month in (november, december, january):
        spouse, *rest = method_c_members(month)
        spouse = replace(
            spouse, own_benefit=replace(spouse.own_benefit, reduction_months=0)
        )
        outcome = step(
            value,
            "evaluate",
            method_c_state(month, hold=month == december),
            [spouse, *rest],
        )
    assert outcome.supported
    assert value.unknown_since is None


def test_a_skipped_month_under_a_running_protection():
    # 700 + 2 x 250 = 1,200 in November. In December the formula gives
    # 707 + 2 x 245 = 1,197, so 1,200 is protected and paid.
    value = guard()
    for pia, total in ((1000, 1200), (1010, 1200)):
        outcome = step(
            value, "evaluate", retired(pia, 1500), children("a", "b")
        )
        assert outcome.benefits.record_total == total
    assert value.protected_total == 1200
    value.skip(JAN, pia=1010)
    assert value.unknown_since == JAN
    assert (value.protected_total, value.protected_since) == (1200, NOV)
    february = step(value, "evaluate", retired(1010, 1500), children("a", "b"))
    assert reason(february) is UNKNOWN


def test_known_over_refusal_a_maximum_equal_to_the_pia():
    """The total is the worker's own benefit, which rises with the PIA."""
    spouse = [
        g.Beneficiary(
            "spouse", g.Role.SPOUSE, reduction_months=36, birth_year=1962
        )
    ]
    value = guard()
    november = step(value, "evaluate", disabled_state(NOV), spouse)
    assert amounts(november) == (F("734.4"), F(0))
    # Without the hold December pays 749.088, floored to 749.00: no fall.
    december = benefits(disabled_state(DEC), spouse, DEC)
    assert g.savings_clause_total(december) == F(749)
    step(value, "evaluate", disabled_state(DEC, hold=True), spouse)
    january = step(value, "evaluate", disabled_state(JAN), spouse)
    assert reason(january) is UNKNOWN


def test_known_over_refusal_a_december_total_that_would_not_have_fallen():
    """The guard gets a refused month's PIA, not its total or members."""
    family = children("older", "younger")
    # December without the hold: 1,456.50 + 2 x 794.90 = 3,046.30, above
    # November's 2,986.60. No protection could start.
    # Children: (3,670.60 - 2,080.80) / 2 = 794.90.
    december = benefits(issue_state(DEC), family, DEC)
    assert g.savings_clause_total(december) == F("3046.3")
    value = guard()
    step(value, "evaluate", issue_state(NOV), family)
    step(value, "skip", issue_state(DEC), family)
    january = step(value, "evaluate", issue_state(JAN), family)
    assert reason(january) is UNKNOWN


# ---------------------------------------------------------------------------
# Property: a refused month that may hide a protection
# ---------------------------------------------------------------------------
def invented(pia, maximum, months, kids, spouse, outside, *, hold=False):
    members = children(*"abc"[:kids])
    if spouse is not None:
        members.append(
            g.Beneficiary("spouse", g.Role.SPOUSE, reduction_months=spouse)
        )
    if outside:
        members.append(
            g.Beneficiary(
                "divorced",
                g.Role.DIVORCED_SPOUSE,
                reduction_months=36,
                child_in_care=False,
                first_entitlement_child_in_care=False,
            )
        )
    return retired(pia, maximum, months=months, hold=hold), members


def could_have_started(pia, maximum, months, kids, spouse, next_pia):
    """RS 00630.400's first three conditions, from the declared facts.

    A child and a spouse each have an original benefit of half the PIA,
    floored to a dime. The divorced wife is absent from every condition
    (Act 203(a)(3)(C)).
    """
    auxiliaries = kids + (spouse is not None)
    half_in_dimes = pia * 10 // 2
    reduced_for_max = auxiliaries * half_in_dimes > (maximum - pia) * 10
    two_persons = 1 + auxiliaries >= 2
    reduced_for_age = months > 0 or (spouse or 0) > 0
    increased = next_pia is None or next_pia > pia
    return reduced_for_max and two_persons and reduced_for_age and increased


FAMILIES = st.tuples(
    st.sampled_from((0, 60)),
    st.integers(0, 3),
    st.sampled_from((None, 0, 36)),
    st.booleans(),
)
LATER = st.tuples(st.integers(-15, 15), st.integers(0, 3))


@settings(max_examples=120, deadline=None, derandomize=True)
@example(1000, 50, (60, 2, None, False), 10, "skip", True, [(0, 1)])
@example(1000, 50, (60, 2, None, False), 10, "evaluate", False, [(0, 1)])
@example(1000, 50, (0, 2, 36, False), 10, "skip", True, [(0, 1)])
@example(1000, 50, (0, 2, None, True), 10, "household", True, [(0, 1)])
@example(1000, 50, (60, 2, None, False), 0, "skip", True, [(0, 1)])
@example(1000, 50, (60, 1, None, False), 10, "skip", True, [(0, 1)])
@given(
    st.integers(20, 2000),
    st.integers(0, 100),
    FAMILIES,
    st.integers(-5, 15),
    st.sampled_from(("skip", "evaluate", "household")),
    st.booleans(),
    st.lists(LATER, min_size=1, max_size=3),
)
def test_no_month_is_paid_after_a_refused_month_that_may_hide_a_protection(
    pia, room_percent, family, change, route, give_pia, later
):
    months, kids, spouse, outside = family
    room = pia * room_percent // 100
    maximum = pia + room
    value = guard()
    november = step(
        value,
        "evaluate",
        *invented(pia, maximum, months, kids, spouse, outside),
    )
    assert november.supported
    pias = [pia + change]
    refused = step(
        value,
        route,
        *invented(
            pias[0], pias[0] + room, months, kids, spouse, False, hold=True
        ),
        give_pia=give_pia or route == "household",
    )
    assert refused is None or (
        reason(refused) is REASON.ADMINISTRATIVE_FINALITY
    )
    known = give_pia or route == "household"
    may_hide = could_have_started(
        pia, maximum, months, kids, spouse, pias[0] if known else None
    )
    assert (value.unknown_since == DEC) is may_hide
    for step_change, later_kids in later:
        pias.append(max(1, pias[-1] + step_change))
        state, members = invented(
            pias[-1], pias[-1] + room, months, later_kids, spouse, outside
        )
        governed = any(
            member.role is not g.Role.DIVORCED_SPOUSE for member in members
        )
        month = value.next_month
        outcome = step(value, "evaluate", state, members)
        if may_hide and governed:
            assert reason(outcome) is UNKNOWN
        if not may_hide and known and pias == sorted(pias, reverse=True):
            # No PIA increase since the refused month, and nothing to
            # protect before it: the formula payment is the answer.
            plain = benefits(state, members, month)
            assert record(outcome).record_total == plain.record_total
            assert value.unknown_since is None
