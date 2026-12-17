"""Check insured status at death on invented G families and captured rules."""

import html
import re
from fractions import Fraction as F
from pathlib import Path

import pytest

from populace_dynamics.track_b import gross_benefits as g
from tests.track_b_gross_benefit_support import source_text, ssa_params

PARAMS = ssa_params()
MONTH = g.YearMonth(2026, 1)
WEIGHT = F(7, 3)
FULLY = g.InsuredAtDeath.FULLY
CURRENTLY_ONLY = g.InsuredAtDeath.CURRENTLY_ONLY
MISSING = g.UnsupportedReason.INSURED_STATUS_AT_DEATH_UNDECLARED
ROUTES = (
    "family",
    "family_after_deductions",
    "household",
    "household_after_deductions",
    "household_month_outcome",
    "guard_evaluate",
)


def _state(status, built, *, conditions=()):
    fields = dict(conditions=frozenset(conditions))
    if status is not None:
        fields["insured_at_death"] = status
    if built:
        record = g.WorkerRecord(g.FamilyKind.SURVIVOR, 2020, F(1000), **fields)
        state = g.record_state(record, PARAMS)
    else:
        state = g.RecordState(
            g.FamilyKind.SURVIVOR,
            F(1000),
            F(1750),
            eligibility_year=2020,
            **fields,
        )
    assert state.insured_at_death is status
    return state


def _outcome(route, state, members):
    """Keep refusals and their weights on the routes that raise them."""
    records = {"r": g.HouseholdRecord("worker", state, members)}
    common = dict(payment_month=MONTH, params=PARAMS)
    guard = g.SavingsClauseGuard(MONTH, earlier_months_unknown=False)
    if route == "household_month_outcome":
        return g.household_month_outcome(
            records, guards={"r": guard}, weight=WEIGHT, **common
        )

    def compute():
        if route == "household":
            return g.household_benefits(records, **common)
        if route == "household_after_deductions":
            return g.household_benefits_after_deductions(
                records, deductions={}, households={}, **common
            )
        if route == "family_after_deductions":
            return g.family_benefits_after_deductions(
                state,
                members,
                standalone=True,
                deductions={},
                households={},
                **common,
            )
        assert route in ("family", "guard_evaluate")
        return g.family_benefits(state, members, standalone=True, **common)

    if route == "guard_evaluate":
        return guard.evaluate("r", WEIGHT, compute, pia=state.pia)
    return g.evaluate_family("r", WEIGHT, compute)


def _family(outcome):
    assert outcome.supported
    result = outcome.benefits
    if isinstance(result, g.HouseholdBenefits):
        return result.records["r"]
    return result


def _assert_missing(outcome, role):
    error = outcome.unsupported
    assert type(error) is g.FamilyConfigurationUnsupported
    assert error.reason is MISSING
    assert role.value in error.detail
    assert error.beneficiary_id == "claimant"
    counts = g.count_family_outcomes([outcome])
    assert counts.rows == counts.unsupported_rows == 1
    assert counts.weight == counts.unsupported_weight == WEIGHT
    assert counts.unsupported_by_reason == {MISSING: (1, WEIGHT)}


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("built", [False, True], ids=["direct", "built"])
@pytest.mark.parametrize("status", [FULLY, CURRENTLY_ONLY, None])
@pytest.mark.parametrize(
    "role,amount",
    [
        (g.Role.WIDOW, 1000),
        (g.Role.SURVIVING_DIVORCED_SPOUSE, 1000),
        (g.Role.DISABLED_WIDOW, 715),
        (g.Role.PARENT, 825),
    ],
)
def test_full_insurance_required(route, built, status, role, amount):
    state = _state(status, built)
    members = [g.Beneficiary("claimant", role)]
    if status is CURRENTLY_ONLY:
        with pytest.raises(
            g.InvalidFamilyInput, match=rf"{role.value}.*fully insured"
        ):
            _outcome(route, state, members)
    elif status is None:
        outcome = _outcome(route, state, members)
        _assert_missing(outcome, role)
        if route == "household_month_outcome":
            assert outcome.unsupported.record_id == "r"
    else:
        assert _family(_outcome(route, state, members)).record_total == amount


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("built", [False, True], ids=["direct", "built"])
@pytest.mark.parametrize("role", [g.Role.CHILD, g.Role.MOTHER_FATHER])
def test_either_status_suffices(route, built, role):
    members = [g.Beneficiary("claimant", role)]
    results = [
        _family(_outcome(route, _state(status, built), members))
        for status in (FULLY, CURRENTLY_ONLY, None)
    ]
    assert results[0].record_total == 750
    assert results[0] == results[1] == results[2]


@pytest.mark.parametrize("route", ROUTES)
def test_child_in_care_does_not_convert_a_widow_claim(route):
    members = [
        g.Beneficiary("child", g.Role.CHILD),
        g.Beneficiary("claimant", g.Role.WIDOW, child_in_care="child"),
    ]
    with pytest.raises(g.InvalidFamilyInput, match="widow.*fully insured"):
        _outcome(route, _state(CURRENTLY_ONLY, False), members)
    _assert_missing(
        _outcome(route, _state(None, False), members), g.Role.WIDOW
    )
    members[1] = g.Beneficiary("claimant", g.Role.MOTHER_FATHER)
    result = _family(_outcome(route, _state(CURRENTLY_ONLY, False), members))
    assert result.record_total == 1500


@pytest.mark.parametrize(
    "kind", [g.FamilyKind.RETIREMENT, g.FamilyKind.DISABILITY]
)
@pytest.mark.parametrize("status", [FULLY, CURRENTLY_ONLY])
def test_living_worker_cannot_declare_insured_at_death(kind, status):
    with pytest.raises(g.InvalidFamilyInput, match="insured_at_death"):
        g.WorkerRecord(kind, 2020, F(1000), insured_at_death=status)
    worker = (
        g.OwnBenefit(g.OwnBenefitKind.OLD_AGE, F(1000))
        if kind is g.FamilyKind.RETIREMENT
        else None
    )
    with pytest.raises(g.InvalidFamilyInput, match="insured_at_death"):
        g.RecordState(
            kind, F(1000), F(1500), worker=worker, insured_at_death=status
        )


@pytest.mark.parametrize("bad", ["fully_insured", g.FamilyKind.SURVIVOR, True])
def test_status_requires_an_enum_member(bad):
    with pytest.raises(g.InvalidFamilyInput):
        g.WorkerRecord(
            g.FamilyKind.SURVIVOR, 2020, F(1000), insured_at_death=bad
        )
    with pytest.raises(g.InvalidFamilyInput):
        g.RecordState(
            g.FamilyKind.SURVIVOR, F(1000), F(1500), insured_at_death=bad
        )


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("built", [False, True], ids=["direct", "built"])
def test_input_then_record_then_status_then_parent_refusal(route, built):
    members = [
        g.Beneficiary(name, g.Role.PARENT) for name in ("claimant", "p2", "p3")
    ]
    conditions = {g.RecordCondition.ADMINISTRATIVE_FINALITY}
    with pytest.raises(g.InvalidFamilyInput, match="parent.*fully insured"):
        _outcome(
            route,
            _state(CURRENTLY_ONLY, built, conditions=conditions),
            members,
        )
    held = _outcome(route, _state(None, built, conditions=conditions), members)
    assert (
        held.unsupported.reason is g.UnsupportedReason.ADMINISTRATIVE_FINALITY
    )
    _assert_missing(
        _outcome(route, _state(None, built), members), g.Role.PARENT
    )
    full = _outcome(route, _state(FULLY, built), members)
    assert full.unsupported.reason is g.UnsupportedReason.PARENT_BENEFIT


def test_household_checks_other_inputs_before_refusing_or_advancing_guards():
    records = {
        "a": g.HouseholdRecord(
            "a", _state(None, True), [g.Beneficiary("w", g.Role.WIDOW)]
        ),
        "b": g.HouseholdRecord(
            "b",
            _state(CURRENTLY_ONLY, False),
            [g.Beneficiary("p", g.Role.PARENT)],
        ),
    }
    guards = {
        key: g.SavingsClauseGuard(MONTH, earlier_months_unknown=False)
        for key in records
    }
    with pytest.raises(g.InvalidFamilyInput, match="parent.*fully insured"):
        g.household_month_outcome(
            records, guards=guards, payment_month=MONTH, params=PARAMS
        )
    assert all(guard.next_month == MONTH for guard in guards.values())


@pytest.mark.parametrize("household", [False, True])
def test_deduction_error_precedes_missing_status(household):
    state = _state(None, False)
    members = (g.Beneficiary("w", g.Role.WIDOW),)
    options = dict(
        payment_month=MONTH,
        params=PARAMS,
        households={},
        deductions={},
        worker_deductions={"absent": F(1)},
    )
    with pytest.raises(g.InvalidFamilyInput, match="unknown beneficiary"):
        if household:
            g.household_benefits_after_deductions(
                {"r": g.HouseholdRecord("worker", state, members)}, **options
            )
        else:
            g.family_benefits_after_deductions(
                state, members, standalone=True, **options
            )


@pytest.mark.parametrize(
    "kind,status",
    [
        (g.FamilyKind.SURVIVOR, FULLY),
        (g.FamilyKind.SURVIVOR, CURRENTLY_ONLY),
        (g.FamilyKind.SURVIVOR, None),
        (g.FamilyKind.RETIREMENT, None),
        (g.FamilyKind.DISABILITY, None),
    ],
)
def test_missing_status_cannot_be_deferred(kind, status):
    worker = (
        g.OwnBenefit(g.OwnBenefitKind.OLD_AGE, 1000)
        if kind is g.FamilyKind.RETIREMENT
        else None
    )
    with pytest.raises(g.InvalidFamilyInput, match="deferred_refusal"):
        g.RecordState(
            kind,
            1000,
            1750,
            worker=worker,
            insured_at_death=status,
            deferred_refusal=(MISSING, "invented"),
        )


def test_missing_status_unsettles_no_preflight_fact():
    assert g._PREFLIGHT_FACT_UNSETTLERS[MISSING] == frozenset()


@pytest.mark.parametrize(
    "role,month,deferred,full_reason",
    [
        (
            g.Role.WIDOW,
            g.YearMonth(1982, 12),
            None,
            g.UnsupportedReason.PAYMENT_MONTH_BEFORE_1983,
        ),
        (
            g.Role.WIDOW,
            MONTH,
            (g.UnsupportedReason.ADMINISTRATIVE_FINALITY, "held"),
            g.UnsupportedReason.ADMINISTRATIVE_FINALITY,
        ),
        (
            g.Role.DISABLED_WIDOW,
            g.YearMonth(1983, 12),
            None,
            g.UnsupportedReason.DISABLED_WIDOW_UNDER_60,
        ),
    ],
)
def test_status_between_deferred_and_month_or_member_refusals(
    role, month, deferred, full_reason
):
    for status in (None, FULLY):
        state = g.RecordState(
            g.FamilyKind.SURVIVOR,
            1000,
            1750,
            insured_at_death=status,
            deferred_refusal=deferred,
        )
        with pytest.raises(g.FamilyConfigurationUnsupported) as caught:
            g.family_benefits(
                state,
                [g.Beneficiary("w", role)],
                payment_month=month,
                params=PARAMS,
                standalone=True,
            )
        expected = full_reason if status is FULLY or deferred else MISSING
        assert caught.value.reason is expected
        if deferred:
            assert caught.value.detail == "held"


def test_status_values_and_sealed_refusal():
    assert FULLY.value == "fully_insured"
    assert CURRENTLY_ONLY.value == "currently_insured_only"
    assert MISSING.value == "insured_status_at_death_undeclared"
    with pytest.raises(g.InvalidFamilyInput):
        g.FamilyConfigurationUnsupported(MISSING, "invented")
    outcome = _outcome(
        "family",
        _state(None, False),
        [g.Beneficiary("claimant", g.Role.PARENT)],
    )
    _assert_missing(outcome, g.Role.PARENT)
    with pytest.raises(g.FamilyTargetBlocked, match=MISSING.value):
        g.weighted_record_total([outcome])
    object.__setattr__(outcome.unsupported, "detail", "altered")
    with pytest.raises(g.InvalidFamilyInput):
        g.count_family_outcomes([outcome])


def test_poms_deceased_worker_rows():
    capture = (
        Path(__file__).parent
        / "data/track_b/insured_status_sources/poms_rs_00301_101.html"
    )
    rows = [
        " ".join(html.unescape(re.sub(r"<[^>]+>", "", row)).split())
        for row in re.findall(
            r"<tr[^>]*>(.*?)</tr>", capture.read_text(), re.S
        )
    ]
    fully = "Fully insured status (RS 00301.105)"
    either = fully + "; or Currently insured status (RS 00301.110)"
    assert f"NH is deceased Child’s benefits (RS 00203.001) {either}" in rows
    assert (
        f"NH is deceased Widow(er)’s benefits (RS 00207.001) {fully};" in rows
    )
    assert (
        f"NH is deceased Mother’s/father’s benefits (RS 00208.001) {either}"
        in rows
    )
    assert f"NH is deceased Parent’s Benefits (RS 00209.001) {fully}" in rows
    assert "of a worker who died fully insured" in source_text(
        "poms_rs_00209_001"
    )


STATUTE_AND_REGULATION = [
    # 42 U.S.C. 402(d)(1) through (h)(1), each paragraph's opening clause.
    (
        "lii_usc_402_415",
        "(d) Child's insurance benefits (1) Every child (as defined in "
        "section 416(e) of this title ) of an individual entitled to old-age "
        "or disability insurance benefits, or of an individual who dies a "
        "fully or currently insured individual",
    ),
    (
        "lii_usc_402_415",
        "every surviving divorced wife (as defined in section 416(d) of this "
        "title ) of an individual who died a fully insured individual",
    ),
    (
        "lii_usc_402_415",
        "every surviving divorced husband (as defined in section 416(d) of "
        "this title ) of an individual who died a fully insured individual",
    ),
    (
        "lii_usc_402_415",
        "(g) Mother's and father's insurance benefits (1) The surviving "
        "spouse and every surviving divorced parent (as defined in section "
        "416(d) of this title ) of an individual who died a fully or "
        "currently insured individual",
    ),
    (
        "lii_usc_402_415",
        "(h) Parent's insurance benefits (1) Every parent (as defined in "
        "this subsection) of an individual who died a fully insured "
        "individual",
    ),
    # 20 CFR 404.335, .336, .339, .340, .350 and .370.
    (
        "ecfr_20cfr404_subpart_d",
        "We will find you entitled to benefits as the widow or widower of a "
        "person who died fully insured",
    ),
    (
        "ecfr_20cfr404_subpart_d",
        "as the surviving divorced wife or the surviving divorced husband of "
        "a person who died fully insured",
    ),
    (
        "ecfr_20cfr404_subpart_d",
        "You may be entitled as the widow or widower to mother's or father's "
        "benefits on the earnings record of someone who was fully or "
        "currently insured when he or she died.",
    ),
    (
        "ecfr_20cfr404_subpart_d",
        "on the earnings record of someone who was fully or currently "
        "insured when she or he died",
    ),
    (
        "ecfr_20cfr404_subpart_d",
        "You are entitled to child's benefits on the earnings record of an "
        "insured person who is entitled to old-age or disability benefits "
        "or who has died",
    ),
    (
        "ecfr_20cfr404_subpart_d",
        "You may be entitled to parent's benefits on the earnings record of "
        "someone who has died and was fully insured.",
    ),
]


@pytest.mark.parametrize("source_id,quote", STATUTE_AND_REGULATION)
def test_statute_and_regulation_state_the_rule(source_id, quote):
    assert quote in source_text(source_id)


def test_an_insured_person_is_fully_or_currently_insured():
    # 20 CFR 404.101(a): 404.350's "insured person" is one or the other.
    capture = (
        Path(__file__).parent
        / "data/track_b/insured_status_sources/ecfr_20cfr404_subpart_b.xml"
    )
    text = " ".join(
        html.unescape(re.sub(r"<[^>]+>", " ", capture.read_text())).split()
    )
    assert (
        "If you are neither fully nor currently insured, no benefits are "
        "payable based on your earnings." in text
    )
