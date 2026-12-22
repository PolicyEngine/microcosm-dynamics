"""Check insured status at death on invented G families and captured rules."""

import html
import re
from dataclasses import replace
from fractions import Fraction as F
from pathlib import Path

import pytest

from populace_dynamics.track_b import gross_benefits as g
from populace_dynamics.track_b import ret_ledger as r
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
            F(1500),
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
    """A caregiver needs an entitled child (20 CFR 404.339(e), .340(e))."""
    members = [g.Beneficiary("child", g.Role.CHILD)]
    if role is g.Role.MOTHER_FATHER:
        members.append(g.Beneficiary("caregiver", role))
    results = [
        _family(_outcome(route, _state(status, built), members))
        for status in (FULLY, CURRENTLY_ONLY, None)
    ]
    assert {
        row.beneficiary_id: row.auxiliary_payable
        for row in results[0].by_id().values()
    } == {member.beneficiary_id: 750 for member in members}
    assert results[0].record_total == 750 * len(members)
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
            1500,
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
            1500,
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


def _ret_person(key, kind, gross, original, *, month=1, fra_month=None):
    """Entitle one person in one month.

    ``fra_month=0`` puts old-age full retirement age before 2026. Survivor
    full retirement age never comes later (POMS RS 00615.003), so a
    widow(er) can then receive the full rate.
    """

    def rates(amount):
        return tuple(amount if m == month else 0 for m in range(1, 13))

    return r.RETBeneficiary(
        key,
        (kind,) * 12,
        frozenset({month}),
        rates(gross),
        rates(original),
        fra_month=fra_month,
    )


def _context(state, members):
    return r.RETFamilyMonth(
        state, tuple(members), PARAMS, {b.beneficiary_id: "h" for b in members}
    )


def _ret(people, contexts, *, binding=False):
    def compute():
        year = r.RecordYear(
            2026,
            "dead",
            r.RecordKind.DECEASED,
            tuple(people),
            family_months=contexts,
            family_maximum_binding_months=(
                frozenset({1}) if binding else frozenset()
            ),
        )
        return r.apply_ret_year(year)

    return r.evaluate_ret("year", WEIGHT, compute)


@pytest.mark.parametrize("built", [False, True], ids=["direct", "built"])
@pytest.mark.parametrize("status", [FULLY, None, CURRENTLY_ONLY])
def test_ret_widow_declaration(built, status):
    context = _context(
        _state(status, built), [g.Beneficiary("w", g.Role.WIDOW)]
    )
    people = [_ret_person("w", r.BenefitType.WIDOW, 1000, 1000, fra_month=0)]
    if status is CURRENTLY_ONLY:
        with pytest.raises(g.InvalidFamilyInput, match="widow.*fully insured"):
            _ret(people, {1: context})
        return
    outcome = _ret(people, {1: context})
    if status is FULLY:
        assert outcome.ledger.months[0].payment == 1000
    else:
        assert outcome.unsupported.reason is MISSING
        assert outcome.unsupported.beneficiary_id == "w"
        assert r.count_ret_outcomes([outcome]).unsupported_weight == WEIGHT


@pytest.mark.parametrize("built", [False, True], ids=["direct", "built"])
@pytest.mark.parametrize("status", [FULLY, None])
@pytest.mark.parametrize(
    "gross,original,binding,error",
    [
        (1000, 999, False, "RET rates"),
        (999, 1000, False, "RET rates"),
        (1000, 1000, True, "binding maximum"),
    ],
)
def test_ret_baseline_contradiction(
    built, status, gross, original, binding, error
):
    context = _context(
        _state(status, built), [g.Beneficiary("w", g.Role.WIDOW)]
    )
    with pytest.raises(g.InvalidFamilyInput, match=error):
        _ret(
            [
                _ret_person(
                    "w", r.BenefitType.WIDOW, gross, original, fra_month=0
                )
            ],
            {1: context},
            binding=binding,
        )


@pytest.mark.parametrize("route", [*ROUTES[:4], "ret"])
@pytest.mark.parametrize("built", [False, True], ids=["direct", "built"])
@pytest.mark.parametrize(
    "case", ["valid", "invalid", "record", "deferred", "beneficiary"]
)
def test_undeclared_matches_only_lawful_completion(route, built, case):
    def run(status):
        conditions = (
            {g.RecordCondition.ADMINISTRATIVE_FINALITY}
            if case == "record"
            else set()
        )
        state = _state(status, built, conditions=conditions)
        if case == "deferred":
            state = replace(
                state,
                deferred_refusal=(
                    g.UnsupportedReason.ADMINISTRATIVE_FINALITY,
                    "held",
                ),
            )
        members = [
            g.Beneficiary(
                "claimant",
                g.Role.WIDOW,
                original_benefit_basis=999 if case == "invalid" else None,
                conditions=(
                    {g.BeneficiaryCondition.LEGAL_SPOUSE_WITH_DEEMED_SPOUSE}
                    if case == "beneficiary"
                    else set()
                ),
            )
        ]
        if route == "ret":
            return _ret(
                [
                    _ret_person(
                        "claimant",
                        r.BenefitType.WIDOW,
                        1000,
                        1000,
                        fra_month=0,
                    )
                ],
                {1: _context(state, members)},
            )
        return _outcome(route, state, members)

    try:
        full = run(FULLY)
    except g.InvalidFamilyInput as error:
        assert case == "invalid"
        with pytest.raises(g.InvalidFamilyInput) as missing:
            run(None)
        assert str(missing.value) == str(error)
        return
    undeclared = run(None).unsupported
    if case in ("record", "deferred"):
        assert (
            full.unsupported.reason
            is g.UnsupportedReason.ADMINISTRATIVE_FINALITY
        )
        assert undeclared.reason is full.unsupported.reason
        assert undeclared.detail == full.unsupported.detail
    else:
        if case == "beneficiary":
            assert full.unsupported.reason is g.UnsupportedReason.DEEMED_SPOUSE
        else:
            assert full.supported
        assert undeclared.reason is MISSING
        assert undeclared.beneficiary_id == "claimant"


@pytest.mark.parametrize("route", ["household", "household_after_deductions"])
@pytest.mark.parametrize("built", [False, True], ids=["direct", "built"])
def test_household_refusal_precedes_status(route, built):
    def run(status):
        records = {
            key: g.HouseholdRecord(
                key, _state(status, built), [g.Beneficiary("w", g.Role.WIDOW)]
            )
            for key in ("a", "b")
        }
        with pytest.raises(g.FamilyConfigurationUnsupported) as caught:
            if route == "household":
                g.household_benefits(
                    records, payment_month=MONTH, params=PARAMS
                )
            else:
                g.household_benefits_after_deductions(
                    records,
                    payment_month=MONTH,
                    params=PARAMS,
                    deductions={},
                    households={},
                )
        return caught.value

    full, missing = run(FULLY), run(None)
    assert full.reason is g.UnsupportedReason.MULTIPLE_AUXILIARY_RECORDS
    assert missing.reason is full.reason
    assert missing.beneficiary_id == full.beneficiary_id == "w"


def _deduction_case(case, status, built):
    state = _state(status, built)
    if case == "children":
        # The formula maximum differs. Keep the review's $1,200 snapshot
        # on both records so each child gets exactly $600.
        state = replace(state, family_maximum=1200)
        members = [
            g.Beneficiary("a", g.Role.CHILD),
            g.Beneficiary("b", g.Role.CHILD),
            g.Beneficiary(
                "w", g.Role.SURVIVING_DIVORCED_SPOUSE, child_in_care=False
            ),
        ]
        return state, members, "a", 600
    if case == "widow":
        widow = g.Beneficiary(
            "w",
            g.Role.WIDOW,
            reduction_months=84,
            reduction_period_months=84,
            birth_year=1966,
        )
        return state, [widow], "w", 715
    assert case == "parent"
    parent = g.Beneficiary(
        "p",
        g.Role.PARENT,
        own_benefit=g.OwnBenefit(
            g.OwnBenefitKind.OLD_AGE, 1000, birth_year=1940
        ),
    )
    return state, [parent], "p", 0


@pytest.mark.parametrize(
    "household", [False, True], ids=["family", "household"]
)
@pytest.mark.parametrize("built", [False, True], ids=["direct", "built"])
@pytest.mark.parametrize("status", [FULLY, None])
@pytest.mark.parametrize("case", ["children", "widow", "parent"])
def test_invalid_deduction_survives_missing_status(
    household, built, status, case
):
    state, members, key, payable = _deduction_case(case, status, built)
    options = dict(
        payment_month=MONTH,
        params=PARAMS,
        households={},
        deductions={
            key: g.BenefitDeduction(
                g.DeductionReason.OWN_EARNINGS_TEST, payable
            )
        },
    )
    error = (
        "entitled beneficiary"
        if case == "parent"
        else "withhold a positive amount"
    )
    with pytest.raises(g.InvalidFamilyInput, match=error):
        if household:
            g.household_benefits_after_deductions(
                {"r": g.HouseholdRecord("dead", state, members)}, **options
            )
        else:
            g.family_benefits_after_deductions(
                state, members, standalone=True, **options
            )


@pytest.mark.parametrize("built", [False, True], ids=["direct", "built"])
@pytest.mark.parametrize("status", [FULLY, None])
@pytest.mark.parametrize("case", ["children", "widow", "parent"])
def test_ret_deduction_family_inputs(built, status, case):
    state, members, key, payable = _deduction_case(case, status, built)
    context = _context(state, members)
    if case == "parent":
        # RET has no parent benefit type. It rejects a parent in the
        # roster even if the caller supplies a zero gross.
        with pytest.raises(g.InvalidFamilyInput, match="benefit types differ"):
            _ret(
                [
                    _ret_person(
                        key, r.BenefitType.MOTHER_FATHER, 0, 825, fra_month=0
                    )
                ],
                {1: context},
            )
        return
    # RET generates only positive deductions. A $1 charge leaving the
    # review's payable would require an overstated gross.
    if case == "children":
        people = [
            _ret_person(key, r.BenefitType.CHILD, payable + 1, 750),
            _ret_person("b", r.BenefitType.CHILD, 600, 750),
            _ret_person("w", r.BenefitType.WIDOW, 1000, 1000, fra_month=0),
        ]
    else:
        people = [_ret_person(key, r.BenefitType.WIDOW, payable + 1, 1000)]
    exempt = r.load_ret_parameters().for_year(2026).lower_exempt_amount.value
    people[0] = replace(
        people[0], earnings=r.WorkEarnings(wages=(exempt + 2,) + (0,) * 11)
    )
    with pytest.raises(g.InvalidFamilyInput, match="RET rates"):
        _ret(people, {1: context}, binding=case == "children")


@pytest.mark.parametrize("invalid_first", [False, True])
def test_two_missing_records_still_check_deductions(invalid_first):
    state, members, key, payable = _deduction_case("widow", None, True)
    invalid = g.HouseholdRecord("dead1", state, members)
    valid = g.HouseholdRecord(
        "dead2", _state(None, False), [g.Beneficiary("other", g.Role.WIDOW)]
    )
    records = (
        {"a": invalid, "b": valid}
        if invalid_first
        else {"a": valid, "b": invalid}
    )
    with pytest.raises(
        g.InvalidFamilyInput, match="withhold a positive amount"
    ):
        g.household_benefits_after_deductions(
            records,
            payment_month=MONTH,
            params=PARAMS,
            households={},
            deductions={
                key: g.BenefitDeduction(
                    g.DeductionReason.OWN_EARNINGS_TEST, payable
                )
            },
        )


@pytest.mark.parametrize("built", [False, True], ids=["direct", "built"])
@pytest.mark.parametrize(
    "january,february",
    [
        (CURRENTLY_ONLY, FULLY),
        (FULLY, CURRENTLY_ONLY),
        (FULLY, FULLY),
        (CURRENTLY_ONLY, CURRENTLY_ONLY),
        (CURRENTLY_ONLY, None),
        (None, CURRENTLY_ONLY),
        (None, FULLY),
    ],
)
def test_ret_status_across_months(built, january, february):
    people = [
        _ret_person("c", r.BenefitType.CHILD, 750, 750),
        _ret_person(
            "w", r.BenefitType.WIDOW, 1000, 1000, month=2, fra_month=0
        ),
    ]
    contexts = {
        1: _context(
            _state(january, built), [g.Beneficiary("c", g.Role.CHILD)]
        ),
        2: _context(
            _state(february, built), [g.Beneficiary("w", g.Role.WIDOW)]
        ),
    }
    if {january, february} == {CURRENTLY_ONLY, FULLY}:
        with pytest.raises(
            g.InvalidFamilyInput, match="insured_at_death differs"
        ):
            _ret(people, contexts)
    elif february is CURRENTLY_ONLY:
        with pytest.raises(g.InvalidFamilyInput, match="widow.*fully insured"):
            _ret(people, contexts)
    elif february is None:
        outcome = _ret(people, contexts)
        assert outcome.unsupported.reason is MISSING
        assert r.count_ret_outcomes([outcome]).unsupported_weight == WEIGHT
    else:
        result = _ret(people, contexts)
        assert [
            (m.beneficiary_id, m.month, m.payment)
            for m in result.ledger.months
            if m.payment
        ] == [("c", 1, 750), ("w", 2, 1000)]


def _paid(result):
    return sorted(
        (m.month, m.beneficiary_id, m.payment)
        for m in result.ledger.months
        if m.payment
    )


@pytest.mark.parametrize("built", [False, True], ids=["direct", "built"])
@pytest.mark.parametrize("child,widow", [(1, 2), (2, 1), (1, 12)])
@pytest.mark.parametrize(
    "kind,rate,fra_month",
    [(r.BenefitType.WIDOW, 1000, 0), (r.BenefitType.DWB, 715, None)],
    ids=["widow", "dwb"],
)
@pytest.mark.parametrize("status", [CURRENTLY_ONLY, FULLY, None])
@pytest.mark.parametrize(
    "widow_listed_first", [False, True], ids=["child_first", "widow_first"]
)
def test_ret_known_status_covers_a_month_without_context(
    built, child, widow, kind, rate, fra_month, status, widow_listed_first
):
    """Only the child's month has a G context."""
    people = [
        _ret_person("c", r.BenefitType.CHILD, 750, 750, month=child),
        _ret_person("w", kind, rate, 1000, month=widow, fra_month=fra_month),
    ]
    if widow_listed_first:
        people.reverse()
    contexts = {
        child: _context(
            _state(status, built), [g.Beneficiary("c", g.Role.CHILD)]
        )
    }
    if status is CURRENTLY_ONLY:
        with pytest.raises(
            g.InvalidFamilyInput, match="widow requires a fully insured"
        ):
            _ret(people, contexts)
        return
    # A month with no G context takes RET's rates as given, and an
    # omitted status says nothing about the worker.
    assert _paid(_ret(people, contexts)) == sorted(
        [(child, "c", 750), (widow, "w", rate)]
    )


@pytest.mark.parametrize("built", [False, True], ids=["direct", "built"])
@pytest.mark.parametrize(
    "first,last", [(CURRENTLY_ONLY, FULLY), (FULLY, CURRENTLY_ONLY)]
)
def test_ret_status_conflict_across_an_omitted_status(built, first, last):
    """The caller supplies all three G contexts and omits February's status."""
    rates = (750, 750, 750, *(0,) * 9)
    child = r.RETBeneficiary(
        "c",
        (r.BenefitType.CHILD,) * 12,
        frozenset({1, 2, 3}),
        rates,
        rates,
    )
    contexts = {
        month: _context(
            _state(status, built), [g.Beneficiary("c", g.Role.CHILD)]
        )
        for month, status in ((1, first), (2, None), (3, last))
    }
    with pytest.raises(g.InvalidFamilyInput, match="insured_at_death differs"):
        _ret([child], contexts)


@pytest.mark.parametrize("built", [False, True], ids=["direct", "built"])
@pytest.mark.parametrize(
    "months", [(1, 2), (2, 1)], ids=["in_order", "reversed"]
)
@pytest.mark.parametrize("declaring", [1, 2], ids=["january", "february"])
@pytest.mark.parametrize("status", [CURRENTLY_ONLY, FULLY])
def test_ret_keeps_a_declared_status_past_an_omitted_one(
    built, months, declaring, status
):
    """January or February declares a status, the other omits it, and March,
    the widow's month, has no G context. RET applies the declared status to
    March whichever month declares it and whichever context the caller lists
    first.
    """
    rates = (750, 750, *(0,) * 10)
    people = [
        r.RETBeneficiary(
            "c",
            (r.BenefitType.CHILD,) * 12,
            frozenset({1, 2}),
            rates,
            rates,
        ),
        _ret_person(
            "w", r.BenefitType.WIDOW, 1000, 1000, month=3, fra_month=0
        ),
    ]
    declared = {1: None, 2: None, declaring: status}
    contexts = {
        month: _context(
            _state(declared[month], built),
            [g.Beneficiary("c", g.Role.CHILD)],
        )
        for month in months
    }
    if status is CURRENTLY_ONLY:
        with pytest.raises(
            g.InvalidFamilyInput, match="widow requires a fully insured"
        ):
            _ret(people, contexts)
    else:
        assert _paid(_ret(people, contexts)) == [
            (1, "c", 750),
            (2, "c", 750),
            (3, "w", 1000),
        ]


@pytest.mark.parametrize("built", [False, True], ids=["direct", "built"])
@pytest.mark.parametrize("status", [CURRENTLY_ONLY, FULLY])
@pytest.mark.parametrize(
    "kind,rate",
    [(r.BenefitType.MOTHER_FATHER, 750), (r.BenefitType.WIDOW, 1000)],
    ids=["caregiver", "widow"],
)
def test_ret_reads_each_month_benefit_without_context(
    built, status, kind, rate
):
    """January's caregiver claims ``kind`` in February, which has no G
    context. Only a widow(er)'s benefit needs a fully insured worker; a
    caregiver and child keep $750 each under either status. The caregiver
    is a surviving divorced parent, born on August 15, 1959, who reaches
    survivor full retirement age in February 2026 and old-age full
    retirement age in June (POMS RS 00615.003).
    """
    child_rates = (750, 750, *(0,) * 10)
    caregiver_rates = (750, rate, *(0,) * 10)
    people = [
        r.RETBeneficiary(
            "m",
            (r.BenefitType.MOTHER_FATHER, *(kind,) * 11),
            frozenset({1, 2}),
            caregiver_rates,
            caregiver_rates,
            fra_month=6,
        ),
        r.RETBeneficiary(
            "c",
            (r.BenefitType.CHILD,) * 12,
            frozenset({1, 2}),
            child_rates,
            child_rates,
        ),
    ]
    members = [
        g.Beneficiary("m", g.Role.MOTHER_FATHER),
        g.Beneficiary("c", g.Role.CHILD),
    ]
    contexts = {1: _context(_state(status, built), members)}
    if status is CURRENTLY_ONLY and kind is r.BenefitType.WIDOW:
        with pytest.raises(
            g.InvalidFamilyInput, match="widow requires a fully insured"
        ):
            _ret(people, contexts)
        return
    assert _paid(_ret(people, contexts)) == [
        (1, "c", 750),
        (1, "m", 750),
        (2, "c", 750),
        (2, "m", rate),
    ]


@pytest.mark.parametrize("built", [False, True], ids=["direct", "built"])
@pytest.mark.parametrize("status", [CURRENTLY_ONLY, FULLY])
def test_ret_checks_every_month_without_context(built, status):
    """Only January has a G context. The child's benefit ends after
    February, and the caregiver claims a disabled widow(er)'s benefit in
    March.
    """
    child_rates = (750, 750, *(0,) * 10)
    people = [
        r.RETBeneficiary(
            "m",
            (
                *(r.BenefitType.MOTHER_FATHER,) * 2,
                *(r.BenefitType.DWB,) * 10,
            ),
            frozenset({1, 2, 3}),
            (750, 750, 715, *(0,) * 9),
            (750, 750, 1000, *(0,) * 9),
        ),
        r.RETBeneficiary(
            "c",
            (r.BenefitType.CHILD,) * 12,
            frozenset({1, 2}),
            child_rates,
            child_rates,
        ),
    ]
    members = [
        g.Beneficiary("m", g.Role.MOTHER_FATHER),
        g.Beneficiary("c", g.Role.CHILD),
    ]
    contexts = {1: _context(_state(status, built), members)}
    if status is CURRENTLY_ONLY:
        with pytest.raises(
            g.InvalidFamilyInput,
            match="disabled_widow requires a fully insured",
        ):
            _ret(people, contexts)
        return
    assert _paid(_ret(people, contexts)) == [
        (1, "c", 750),
        (1, "m", 750),
        (2, "c", 750),
        (2, "m", 750),
        (3, "m", 715),
    ]


@pytest.mark.parametrize("built", [False, True], ids=["direct", "built"])
@pytest.mark.parametrize("status", [CURRENTLY_ONLY, FULLY])
@pytest.mark.parametrize("context_month", [1, 2])
def test_ret_pays_a_disabled_child_without_context(
    built, status, context_month
):
    """Only ``context_month`` has a G context. A child may claim on a worker
    who died fully or currently insured (42 U.S.C. 402(d)(1)), and RET pays
    the disabled child $750 in both months.
    """
    rates = (750, 750, *(0,) * 10)
    child = r.RETBeneficiary(
        "c",
        (r.BenefitType.CDB,) * 12,
        frozenset({1, 2}),
        rates,
        rates,
    )
    contexts = {
        context_month: _context(
            _state(status, built), [g.Beneficiary("c", g.Role.CHILD)]
        )
    }
    assert _paid(_ret([child], contexts)) == [(1, "c", 750), (2, "c", 750)]


@pytest.mark.parametrize("built", [False, True], ids=["direct", "built"])
def test_ret_rate_error_after_a_missing_status_refusal(built):
    """RET holds January's refusal while it checks February's rates."""
    people = [
        _ret_person(
            "a", r.BenefitType.WIDOW, 1000, 1000, month=1, fra_month=0
        ),
        _ret_person("b", r.BenefitType.WIDOW, 950, 1000, month=2, fra_month=0),
    ]
    contexts = {
        month: _context(
            _state(None, built), [g.Beneficiary(key, g.Role.WIDOW)]
        )
        for month, key in ((1, "a"), (2, "b"))
    }
    with pytest.raises(g.InvalidFamilyInput, match="RET rates"):
        _ret(people, contexts)
    del contexts[2]
    outcome = _ret(people[:1], contexts)
    assert outcome.unsupported.reason is MISSING
    assert r.count_ret_outcomes([outcome]).unsupported_weight == WEIGHT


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
