"""Limits on months early under a higher full retirement age (FRA).

Invented families only. ``law`` gives every cohort from 1955 one FRA.
``TODAY`` is the schedule in 416(l), and two tests give cohort 1962 an FRA of
69. Amounts are worked out from 402(q)(1)(A) and (9)(A): 5/9 of 1 percent
(worker) or 25/36 of 1 percent (spouse) for 36 months, then 5/12 of 1 percent
for each further one.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from fractions import Fraction as F
from inspect import isfunction, signature

import pytest

from populace_dynamics.track_b import arf as a
from populace_dynamics.track_b import gross_benefits as g
from populace_dynamics.track_b import ret_ledger as r
from populace_dynamics.track_b.ret_grace import BenefitType as T
from populace_dynamics.track_b.ret_params import load_ret_parameters
from tests.track_b_gross_benefit_support import (
    FULL_RETIREMENT_AGE_SCHEDULE,
    ssa_params,
)

COHORT = 1960
MONTH = g.YearMonth(2026, 1)
OLD_AGE = g.OwnBenefitKind.OLD_AGE
RET_PARAMS = load_ret_parameters()


def law(fra):
    """Today's schedule, with one FRA for every cohort from 1955."""
    earlier = [row for row in FULL_RETIREMENT_AGE_SCHEDULE if row[0] < 1955]
    return ssa_params(fra_months_by_birth_year=[*earlier, (1955, fra)])


TODAY = ssa_params()
LAWS = {804: TODAY, 828: law(828), 840: law(840)}


def _worker(months=0, year=COHORT, credits=0, pia=1000):
    return g.OwnBenefit(
        OLD_AGE,
        F(pia),
        reduction_months=months,
        delayed_credit_months=credits,
        birth_year=year,
    )


def _state(worker=None):
    return g.RecordState(
        g.FamilyKind.RETIREMENT,
        F(1000),
        F(1750),
        worker=worker or _worker(),
        eligibility_year=2022,
    )


def _spouse(months=0, year=COHORT, role=g.Role.SPOUSE, **values):
    if role is g.Role.DIVORCED_SPOUSE:
        values["first_entitlement_child_in_care"] = False
    return g.Beneficiary(
        "s", role, reduction_months=months, birth_year=year, **values
    )


# ---------------------------------------------------------------------------
# One family for each place that carries months early
# ---------------------------------------------------------------------------
def _worker_family(months, year):
    return _state(_worker(months, year)), ()


def _spouse_family(months, year):
    return _state(), (_spouse(months, year),)


def _divorced_family(months, year):
    return _state(), (_spouse(months, year, g.Role.DIVORCED_SPOUSE),)


def _own_family(months, year):
    own = _worker(months, year, pia=200)
    member = _spouse(0, year, own_benefit=own, own_benefit_first=True)
    return _state(), (member,)


CARRIERS = {
    "worker": _worker_family,
    "spouse": _spouse_family,
    "divorced": _divorced_family,
    "own": _own_family,
}


def _family(state, members, params):
    return g.family_benefits(
        state, members, payment_month=MONTH, params=params, standalone=True
    )


def _family_after(state, members, params):
    return g.family_benefits_after_deductions(
        state,
        members,
        payment_month=MONTH,
        params=params,
        deductions={},
        households={},
        standalone=True,
    )


def _records(state, members):
    return {"record": g.HouseholdRecord("nh", state, members)}


def _household(state, members, params):
    return g.household_benefits(
        _records(state, members), payment_month=MONTH, params=params
    )


def _household_after(state, members, params):
    return g.household_benefits_after_deductions(
        _records(state, members),
        payment_month=MONTH,
        params=params,
        deductions={},
        households={},
    )


def _household_outcome(state, members, params):
    guard = g.SavingsClauseGuard(MONTH, earlier_months_unknown=False)
    outcome = g.household_month_outcome(
        _records(state, members),
        payment_month=MONTH,
        params=params,
        guards={"record": guard},
    )
    assert outcome.supported
    return outcome


def _ret_year(
    state, members, params, *, nh=1000, spouse=0, fra=None, earnings=0
):
    """A calendar year in 2026 with the same G context every month."""
    everymonth = frozenset(range(1, 13))
    people = [
        r.RETBeneficiary(
            "nh",
            (T.RIB,) * 12,
            everymonth,
            (F(nh),) * 12,
            (F(1000),) * 12,
            earnings=r.WorkEarnings((F(earnings),) + (F(0),) * 11),
            fra_month=fra,
        )
    ]
    for member in members:
        divorced = member.role is g.Role.DIVORCED_SPOUSE
        kind = T.DIVORCED_SPOUSE if divorced else T.SPOUSE
        people.append(
            r.RETBeneficiary(
                "s",
                (kind,) * 12,
                everymonth,
                (F(spouse),) * 12,
                (F(500),) * 12,
                fra_month=fra,
            )
        )
    homes = {member.beneficiary_id: "home" for member in members}
    context = r.RETFamilyMonth(state, members, params, homes)
    record = r.RecordYear(
        2026,
        "nh",
        beneficiaries=tuple(people),
        family_months=dict.fromkeys(range(1, 13), context),
    )
    return r.apply_ret_year(record, RET_PARAMS)


def _ret(state, members, params):
    """RET declares the rates G gives, or any rates when G rejects them."""
    try:
        result = _family(state, members, params)
    except g.InvalidFamilyInput:
        return _ret_year(state, members, params)
    spouse = sum(row.auxiliary_payable for row in result.beneficiaries)
    return _ret_year(
        state, members, params, nh=result.worker_benefit, spouse=spouse
    )


FAMILY_ENTRIES = {
    "family_benefits": _family,
    "family_benefits_after_deductions": _family_after,
    "household_benefits": _household,
    "household_benefits_after_deductions": _household_after,
    "household_month_outcome": _household_outcome,
    "apply_ret_year": _ret,
}


# ---------------------------------------------------------------------------
# Entry points that take one person's months early
# ---------------------------------------------------------------------------
def _record_state(months, year, params):
    record = g.WorkerRecord(
        g.FamilyKind.RETIREMENT,
        2022,
        F(1000),
        worker_reduction_months=months,
        worker_birth_year=year,
    )
    return g.record_state(record, params)


PERSON_ENTRIES = {
    "worker_reduction_fraction": lambda months, year, params: (
        g.worker_reduction_fraction(months, params, birth_year=year)
    ),
    "spouse_reduction_fraction": lambda months, year, params: (
        g.spouse_reduction_fraction(months, params, birth_year=year)
    ),
    "spouse_age_reduced": lambda months, year, params: (
        g.spouse_age_reduced(F(500), months, params, birth_year=year)
    ),
    "worker_age_adjusted": lambda months, year, params: (
        g.worker_age_adjusted(F(1000), months, 0, year, params)
    ),
    "own_monthly_benefit": lambda months, year, params: (
        g.own_monthly_benefit(_worker(months, year), params)
    ),
    "record_state": _record_state,
}


def _family_entry(entry, carrier):
    def call(months, year, params):
        state, members = CARRIERS[carrier](months, year)
        return FAMILY_ENTRIES[entry](state, members, params)

    return call


ENTRIES = {
    **PERSON_ENTRIES,
    **{
        f"{entry}-{carrier}": _family_entry(entry, carrier)
        for entry in FAMILY_ENTRIES
        for carrier in CARRIERS
    },
}
#: Survivors' functions keep the widow(er)'s own period, and
#: check_household_records can do without parameters. Each has its own test
#: below.
OTHER_ENTRIES = {
    "check_household_records",
    "survivor_age_reduced",
    "survivor_reduction_fraction",
}
CARRYING_ARGUMENTS = {
    "months",
    "reduction_months",
    "own",
    "record",
    "records",
    "state",
    "beneficiaries",
}


def test_every_function_that_takes_months_early_is_listed():
    found = {
        name
        for name in g.__all__
        if isfunction(getattr(g, name))
        and CARRYING_ARGUMENTS & set(signature(getattr(g, name)).parameters)
    }
    listed = {*PERSON_ENTRIES, *FAMILY_ENTRIES} - {"apply_ret_year"}
    assert found == listed | OTHER_ENTRIES


@pytest.mark.parametrize("entry", ENTRIES)
def test_the_persons_own_fra_bounds_the_months(entry):
    call = ENTRIES[entry]
    for fra, limit in ((804, 60), (828, 84), (840, 96)):
        call(limit, COHORT, LAWS[fra])
        for months in (limit + 1, 97):
            with pytest.raises(g.InvalidFamilyInput, match="between 0 and"):
                call(months, COHORT, LAWS[fra])


@pytest.mark.parametrize("entry", ENTRIES)
def test_todays_error_keeps_its_text_for_a_cohort_with_an_fra_of_67(entry):
    with pytest.raises(g.InvalidFamilyInput, match="between 0 and 60$"):
        ENTRIES[entry](61, COHORT, TODAY)


@pytest.mark.parametrize("fra", LAWS)
@pytest.mark.parametrize("entry", ENTRIES)
def test_without_a_birth_year_the_limit_is_60_under_every_law(entry, fra):
    ENTRIES[entry](60, None, LAWS[fra])
    with pytest.raises(g.InvalidFamilyInput, match="between 0 and 60$"):
        ENTRIES[entry](61, None, LAWS[fra])


def test_constructors_take_the_outer_limit_only_with_a_birth_year():
    def worker_record(months, year):
        return g.WorkerRecord(
            g.FamilyKind.RETIREMENT,
            2022,
            F(1000),
            worker_reduction_months=months,
            worker_birth_year=year,
        )

    for build in (_worker, _spouse, worker_record):
        build(96, COHORT)
        with pytest.raises(g.InvalidFamilyInput, match="between 0 and 96$"):
            build(97, COHORT)
        build(60, None)
        with pytest.raises(g.InvalidFamilyInput, match="between 0 and 60$"):
            build(61, None)


def test_the_own_benefits_birth_year_dates_the_spouses_months():
    own = _worker(84, pia=200)
    member = _spouse(84, None, own_benefit=own, own_benefit_first=True)
    dated = replace(member, birth_year=COHORT)
    results = [
        _family(_state(), (each,), LAWS[828]) for each in (member, dated)
    ]
    assert results[0] == results[1]


def test_an_own_benefit_above_60_months_needs_its_own_birth_year():
    """Its constructor runs before the spouse's birth year can reach it."""
    with pytest.raises(g.InvalidFamilyInput, match="between 0 and 60$"):
        _spouse(
            84,
            own_benefit=_worker(84, None, pia=200),
            own_benefit_first=True,
        )


def test_a_cohort_without_an_fra_keeps_the_60_month_limit():
    """The schedule here starts in 1900. A valid count is then a KeyError."""
    worker = g.RecordState(
        g.FamilyKind.RETIREMENT, F(1000), F(1750), worker=_worker(year=None)
    )
    for months, error in ((60, KeyError), (61, g.InvalidFamilyInput)):
        with pytest.raises(error):
            g.own_monthly_benefit(_worker(months, 1890), TODAY)
        with pytest.raises(error):
            _family(worker, (_spouse(months, 1890),), TODAY)
        with pytest.raises(error):
            _family(replace(worker, worker=_worker(months, 1890)), (), TODAY)


@pytest.mark.parametrize("carrier", CARRIERS)
def test_the_household_check_limits_the_months(carrier):
    """Without parameters the limit is 60. With them it is the person's own."""

    def check(months, **values):
        g.check_household_records(
            _records(*CARRIERS[carrier](months, COHORT)), **values
        )

    for months, values in (
        (60, {}),
        (60, {"params": TODAY}),
        (84, {"params": law(828)}),
        (96, {"params": law(840)}),
    ):
        check(months, **values)
    for months, values, upper in (
        (61, {}, 60),
        (61, {"params": TODAY}, 60),
        (85, {"params": law(828)}, 84),
    ):
        with pytest.raises(g.InvalidFamilyInput, match=f"and {upper}$"):
            check(months, **values)


def test_the_household_check_reads_every_record_and_person():
    """Each worker, spouse and own benefit, but no widow(er)'s own period."""

    def survivor(**values):
        state = g.RecordState(
            g.FamilyKind.SURVIVOR,
            F(1000),
            F(1750),
            eligibility_year=2022,
            insured_at_death=g.InsuredAtDeath.FULLY,
            widow_drc_savings_clause=False,
        )
        widow = g.Beneficiary(
            "w",
            g.Role.WIDOW,
            reduction_months=80,
            reduction_period_months=80,
            birth_year=COHORT,
            **values,
        )
        return _records(state, (widow,))

    def two(first, second):
        return {
            key: g.HouseholdRecord(f"nh-{key}", *family)
            for key, family in (("a", first), ("b", second))
        }

    for values in ({}, {"params": TODAY}):
        g.check_household_records(survivor(), **values)
        own = _worker(61, pia=400)
        second = two((_state(), ()), (_state(_worker(61)), ()))
        for records in (survivor(own_benefit=own), second):
            with pytest.raises(g.InvalidFamilyInput, match="and 60$"):
                g.check_household_records(records, **values)
    # Only record b gives the spouse's birth year. Cohort 1940 has 42 months.
    records = two(
        (_state(), (_spouse(43, None),)), (_state(), (_spouse(0, 1940),))
    )
    with pytest.raises(g.InvalidFamilyInput, match="and 42$"):
        g.check_household_records(records, params=TODAY)


def test_the_household_check_never_refuses_before_the_month_limit():
    """A spouse on two records with 61 months is an input error everywhere."""

    def records(months):
        return {
            key: g.HouseholdRecord(f"nh-{key}", _state(), (_spouse(months),))
            for key in ("a", "b")
        }

    reason = g.UnsupportedReason.MULTIPLE_AUXILIARY_RECORDS
    for values in ({}, {"params": TODAY}):
        with pytest.raises(g.InvalidFamilyInput, match="between 0 and 60$"):
            g.check_household_records(records(61), **values)
        with pytest.raises(g.FamilyConfigurationUnsupported) as refusal:
            g.check_household_records(records(60), **values)
        assert refusal.value.reason is reason
    guards = {
        key: g.SavingsClauseGuard(MONTH, earlier_months_unknown=False)
        for key in ("a", "b")
    }
    for compute, values in (
        (g.household_benefits, {}),
        (g.household_month_outcome, {"guards": guards}),
    ):
        with pytest.raises(g.InvalidFamilyInput, match="between 0 and 60$"):
            compute(records(61), payment_month=MONTH, params=TODAY, **values)


@pytest.mark.parametrize("entry", FAMILY_ENTRIES)
@pytest.mark.parametrize("carrier", CARRIERS)
def test_the_month_limit_precedes_a_coverage_refusal(carrier, entry):
    """A record that G also refuses is an input error, never a refused row."""

    def held(months):
        state, members = CARRIERS[carrier](months, COHORT)
        finality = {g.RecordCondition.ADMINISTRATIVE_FINALITY}
        return replace(state, conditions=finality), members

    with pytest.raises(g.InvalidFamilyInput, match="between 0 and 60$"):
        FAMILY_ENTRIES[entry](*held(61), TODAY)
    with pytest.raises(g.FamilyConfigurationUnsupported):
        _family(*held(60), TODAY)


# ---------------------------------------------------------------------------
# Amounts for a claim at 62
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "fra,months,worker,spouse",
    [
        # 36 x 5/9 = 20; 24 x 5/12 = 10. 36 x 25/36 = 25; 24 x 5/12 = 10.
        (804, 60, 700, 325),
        # 48 x 5/12 = 20 percent: 1000 x 60 percent; 500 x 55 percent.
        (828, 84, 600, 275),
        # 60 x 5/12 = 25 percent: 1000 x 55 percent; 500 x 50 percent.
        (840, 96, 550, 250),
    ],
)
def test_a_claim_at_62_pays_the_statutes_rates(fra, months, worker, spouse):
    params = LAWS[fra]
    assert g.own_monthly_benefit(_worker(months), params) == (worker, worker)
    for role in (g.Role.SPOUSE, g.Role.DIVORCED_SPOUSE):
        result = _family(
            _state(_worker(months)), (_spouse(months, role=role),), params
        )
        row = result.by_id()["s"]
        assert result.worker_benefit == worker
        assert result.worker_age_reduction_factor == F(worker, 1000)
        assert row.auxiliary_payable == spouse
        assert row.age_reduction_factor == F(spouse, 500)
        assert result.record_total == worker + spouse
        with pytest.raises(g.InvalidFamilyInput, match="between 0 and"):
            _family(_state(_worker(months + 1)), (), params)
        with pytest.raises(g.InvalidFamilyInput, match="between 0 and"):
            _family(_state(), (_spouse(months + 1, role=role),), params)


def test_a_spouse_with_an_own_benefit_at_an_fra_of_69():
    """Own PIA $200 pays $120. The excess over it is 500 - 200 = 300.

    Own benefit first: 55 percent of $300 is $165. Spouse's benefit first:
    $275 less the $120 own benefit is $155.
    """
    for first, payable in ((True, 165), (False, 155)):
        member = _spouse(
            84, own_benefit=_worker(84, pia=200), own_benefit_first=first
        )
        row = _family(_state(), (member,), LAWS[828]).by_id()["s"]
        assert (row.own_benefit, row.auxiliary_payable) == (120, payable)


def test_each_persons_own_cohort_sets_the_limit():
    """FRA 67 for cohort 1960 and 69 for 1962: 60 and 84 months at 62."""
    schedule = [*FULL_RETIREMENT_AGE_SCHEDULE, (1962, 828)]
    params = ssa_params(fra_months_by_birth_year=schedule)
    result = _family(_state(_worker(60, 1960)), (_spouse(84, 1962),), params)
    assert result.worker_benefit == 700
    assert result.by_id()["s"].auxiliary_payable == 275
    younger = replace(_state(_worker(84, 1962)), eligibility_year=2024)
    result = _family(younger, (_spouse(60, 1960),), params)
    assert result.worker_benefit == 600
    assert result.by_id()["s"].auxiliary_payable == 325
    with pytest.raises(g.InvalidFamilyInput, match="between 0 and 60$"):
        _family(younger, (_spouse(84, 1960),), params)


def test_the_spouses_own_cohort_reduces_an_excess():
    """The worker's FRA is 67 and the spouse's 69, with a PIA of $200.

    55 percent of the excess of 500 - 200 = 300 is $165. With two children
    the maximum leaves 750, 250 each. The spouse's excess is then $50 and
    pays $27.50, and each child gets (750 - 50) / 2 = 350.
    """
    schedule = [*FULL_RETIREMENT_AGE_SCHEDULE, (1962, 828)]
    params = ssa_params(fra_months_by_birth_year=schedule)
    spouse = _spouse(
        84,
        1962,
        own_benefit=_worker(84, 1962, pia=200),
        own_benefit_first=True,
    )
    state = _state(_worker(60, 1960))
    alone = _family(state, (spouse,), params).by_id()
    assert alone["s"].auxiliary_payable == 165
    children = [g.Beneficiary(name, g.Role.CHILD) for name in ("c1", "c2")]
    rows = _family(state, (spouse, *children), params).by_id()
    assert rows["s"].auxiliary_payable == F(55, 2)
    assert [rows[c].auxiliary_payable for c in ("c1", "c2")] == [350, 350]


def test_no_months_early_needs_no_fra():
    """A spouse with a child in care, born before the schedule's first year.

    The role is never reduced for age. The maximum leaves 750 for two.
    """
    members = (
        _spouse(0, 1890, g.Role.SPOUSE_CHILD_IN_CARE),
        g.Beneficiary("c", g.Role.CHILD),
    )
    rows = _family(_state(), members, TODAY).by_id()
    assert [rows[k].auxiliary_payable for k in ("s", "c")] == [375, 375]
    g.check_household_records(_records(_state(), members), params=TODAY)
    paid = _household(_state(), members, TODAY)
    assert paid.records["record"].by_id()["s"].auxiliary_payable == 375


def test_an_earlier_cohort_keeps_its_lower_limit():
    """Cohort 1940 has an FRA of 65 years 6 months, 42 months after 62."""
    worker = F(36 * 5, 900) + F(6 * 5, 1200)
    spouse = F(36 * 25, 3600) + F(6 * 5, 1200)
    for compute, reduction in (
        (g.worker_reduction_fraction, worker),
        (g.spouse_reduction_fraction, spouse),
    ):
        assert compute(42, TODAY, birth_year=1940) == reduction
        with pytest.raises(g.InvalidFamilyInput, match="between 0 and 42$"):
            compute(43, TODAY, birth_year=1940)
    with pytest.raises(g.InvalidFamilyInput, match="between 0 and 42$"):
        g.own_monthly_benefit(_worker(43, 1940), TODAY)


def test_the_family_maximum_counts_a_reduced_excess_at_an_fra_of_69():
    """The maximum leaves 1750 - 1000 = 750 for three people: 250 each.

    The spouse's excess over the own PIA of $200 is $50, and 55 percent of
    it is $27.50. The $50 counts, so each child gets (750 - 50) / 2 = 350.
    """
    spouse = _spouse(
        84, own_benefit=_worker(84, pia=200), own_benefit_first=True
    )
    children = [g.Beneficiary(name, g.Role.CHILD) for name in ("c1", "c2")]
    rows = _family(_state(), (spouse, *children), LAWS[828]).by_id()
    assert rows["s"].auxiliary_payable == F(55, 2)
    assert [rows[c].auxiliary_payable for c in ("c1", "c2")] == [350, 350]


def test_the_no_child_in_care_deduction_follows_the_schedule():
    """Cohort 1957 reaches 69 in 2026, and 66 and 6 months by mid-2024."""

    def paid(month, params):
        result = g.family_benefits_after_deductions(
            replace(_state(_worker(year=1957)), eligibility_year=2019),
            (
                g.Beneficiary(
                    "s", g.Role.SPOUSE_CHILD_IN_CARE, birth_year=1957
                ),
            ),
            payment_month=month,
            params=params,
            deductions={
                "s": g.BenefitDeduction(
                    g.DeductionReason.NO_CHILD_IN_CARE, F(0)
                )
            },
            households={"s": "home"},
            standalone=True,
        )
        return result.by_id()["s"].auxiliary_payable

    before, after = g.YearMonth(2025, 12), g.YearMonth(2026, 12)
    assert paid(before, LAWS[828]) == 0
    for month, params in ((after, LAWS[828]), (before, TODAY)):
        with pytest.raises(g.InvalidFamilyInput, match="No-child-in-care"):
            paid(month, params)


@pytest.mark.parametrize(
    "fra,window,with_credits",
    [(804, 36, 1240), (828, 12, 1080), (840, 0, 1000)],
)
def test_a_higher_fra_shortens_the_delayed_credit_window(
    fra, window, with_credits
):
    """8 percent a year for cohort 1960: 1000 x 12 x 2/3 of 1 percent = 80."""
    params = LAWS[fra]
    assert g.delayed_credit_window_months(COHORT, params) == window
    paid = _family(_state(_worker(credits=window)), (), params)
    assert paid.worker_benefit == with_credits

    def record(credits):
        return g.WorkerRecord(
            g.FamilyKind.RETIREMENT,
            2022,
            F(1000),
            worker_delayed_credit_months=credits,
            worker_birth_year=COHORT,
        )

    g.record_state(record(window), params)
    late = window + 1
    for call in (
        lambda: g.worker_age_adjusted(F(1000), 0, late, COHORT, params),
        lambda: g.own_monthly_benefit(_worker(credits=late), params),
        lambda: _family(_state(_worker(credits=late)), (), params),
        lambda: g.record_state(record(late), params),
    ):
        with pytest.raises(g.InvalidFamilyInput, match=f"and {window} for"):
            call()


# ---------------------------------------------------------------------------
# The schedule and the bracket months
# ---------------------------------------------------------------------------
def test_the_schedule_takes_an_fra_up_to_70():
    for fra in (755, 841):
        with pytest.raises(g.InvalidFamilyInput, match=r"756\.\.840$"):
            g.statutory_rates(law(fra))
        with pytest.raises(g.InvalidFamilyInput, match=r"756\.\.840$"):
            g.worker_reduction_fraction(1, law(fra), birth_year=COHORT)
    for fra in (756, 840):
        g.statutory_rates(law(fra))


@pytest.mark.parametrize(
    "name", ["worker_bracket_months", "spouse_bracket_months"]
)
def test_the_bracket_range_stays_at_60(name):
    rates = g.statutory_rates(TODAY)
    replace(rates, **{name: 60})
    with pytest.raises(g.InvalidFamilyInput, match="between 1 and 60$"):
        replace(rates, **{name: 61})


def test_eligibility_stays_at_62_under_a_higher_fra():
    record = g.WorkerRecord(
        g.FamilyKind.RETIREMENT, 2023, F(1000), worker_birth_year=COHORT
    )
    with pytest.raises(g.InvalidFamilyInput, match="birth year \\+ 62"):
        g.record_state(record, LAWS[828])


# ---------------------------------------------------------------------------
# RET and R3
# ---------------------------------------------------------------------------
def test_ret_runs_a_worker_and_a_spouse_for_a_year_at_an_fra_of_69():
    """Cohort 1958 is past FRA in 2026 today, and below 69 all year.

    The worker earns $1,750 above the 2026 exempt amount of $24,480. Half,
    $875, is one month of $600 and $275, so January is withheld.
    """
    state = _state(_worker(84, 1958))
    state = replace(state, eligibility_year=2020)
    members = (_spouse(84, 1958),)
    amounts = dict(nh=600, spouse=275, earnings=24480 + 1750)
    ledger = _ret_year(state, members, LAWS[828], **amounts)
    due = {(row.beneficiary_id, row.month): row for row in ledger.months}
    for month in range(1, 13):
        for person, rate in (("nh", 600), ("s", 275)):
            row = due[person, month]
            assert row.net_due == (0 if month == 1 else rate)
    with pytest.raises(g.InvalidFamilyInput, match="FRA declaration"):
        _ret_year(state, members, LAWS[828], fra=0, **amounts)
    with pytest.raises(g.InvalidFamilyInput, match="FRA declaration"):
        _ret_year(state, members, TODAY, **amounts)


def test_ret_exempts_a_widow_entitled_before_60_until_the_old_age_fra():
    """Declared as DWB, she is never charged for her own work (203(f)(1)(D)).

    Cohort 1958 has a survivor FRA of 66 and 4 months, before 2026, and here
    an old-age FRA of 69, after it. Twelve months of $715 are $8,580. Half of
    the wages above the exempt amount is more, so WIDOW months lose it all.

    From the survivor FRA, credited months leave the disabled role: 285 x
    70/76 = 262.50. With no month left it can't hold her, and she is due
    $1,000 as DWB without a G context.
    """

    def withheld(kind, rate, role=None, months=76):
        family_months = {}
        if role is not None:
            state = g.RecordState(
                g.FamilyKind.SURVIVOR,
                F(1000),
                F(1750),
                eligibility_year=2010,
                insured_at_death=g.InsuredAtDeath.FULLY,
                widow_drc_savings_clause=False,
            )
            widow = g.Beneficiary(
                "w",
                role,
                reduction_months=months,
                reduction_period_months=76,
                birth_year=1958,
            )
            context = r.RETFamilyMonth(
                state, (widow,), LAWS[828], {"w": "home"}
            )
            family_months = dict.fromkeys(range(1, 13), context)
        person = r.RETBeneficiary(
            "w",
            (kind,) * 12,
            frozenset(range(1, 13)),
            (F(rate),) * 12,
            (F(1000),) * 12,
            earnings=r.WorkEarnings((F(5000),) * 12),
        )
        record = r.RecordYear(
            2026,
            "nh",
            kind=r.RecordKind.DECEASED,
            beneficiaries=(person,),
            family_months=family_months,
        )
        ledger = r.apply_ret_year(record, RET_PARAMS)
        return sum(row.deduction for row in ledger.months)

    disabled = g.Role.DISABLED_WIDOW
    assert withheld(T.DWB, 715, disabled) == 0
    assert withheld(T.DWB, F(7375, 10), disabled, months=70) == 0
    assert withheld(T.WIDOW, 715, g.Role.WIDOW) == 8580
    with pytest.raises(g.InvalidFamilyInput, match="at least one"):
        withheld(T.DWB, 1000, disabled, months=0)
    assert withheld(T.DWB, 1000) == 0
    assert withheld(T.WIDOW, 1000, g.Role.WIDOW, months=0) == 12000


@pytest.mark.parametrize(
    "kind,unreduced,at_828,at_840",
    [
        (a.ARFBenefitKind.RIB, 1000, 600, 550),
        (a.ARFBenefitKind.SPOUSE, 500, 275, 250),
    ],
)
def test_r3_reduces_a_claim_at_62_under_a_higher_fra(
    kind, unreduced, at_828, at_840
):
    """Born January 2, 1960, the person attains 62 in January 2022."""

    def paid(first, params, credits=()):
        claim = a.ARFClaim(
            kind,
            date(1960, 1, 2),
            first,
            unreduced,
            full_work_deduction_months=frozenset(credits),
        )
        return a.apply_arf(claim, payment_month=(2030, 1), params=params)

    first = g.YearMonth(2022, 1)
    for fra, months, benefit in ((828, 84, at_828), (840, 96, at_840)):
        result = paid(first, LAWS[fra])
        assert result.original_reduction_months == months
        assert result.benefit == benefit
        with pytest.raises(g.InvalidFamilyInput, match="minimum age"):
            paid(g.YearMonth(2021, 12), LAWS[fra])
    # Twelve credited months leave 72, so 12 x 5/12 = 5 percent comes back.
    credits = [g.YearMonth(2022, month) for month in range(1, 13)]
    credited = paid(first, LAWS[828], credits)
    assert credited.adjusted_reduction_months == 72
    assert credited.benefit == at_828 + F(unreduced, 20)


def test_r3_puts_a_january_1_birth_in_the_cohort_before():
    """Born January 1, 1960, the person has cohort 1959's FRA of 66 and 10.

    The person attains 62 on December 31, 2021, so January 2022 is the first
    full month. The FRA month is October 2026, 57 months later. 36 months
    cost 20 percent and 21 months 8.75 percent.
    """
    claim = a.ARFClaim(
        a.ARFBenefitKind.RIB, date(1960, 1, 1), g.YearMonth(2022, 1), 1000
    )
    result = a.apply_arf(claim, payment_month=(2030, 1), params=TODAY)
    assert result.original_reduction_months == 57
    assert result.benefit == F(7125, 10)


# ---------------------------------------------------------------------------
# Survivors keep today's period
# ---------------------------------------------------------------------------
WIDOWS = (
    g.Role.WIDOW,
    g.Role.SURVIVING_DIVORCED_SPOUSE,
    g.Role.DISABLED_WIDOW,
)


def _widow_family(role, months, period, params, **values):
    state = g.RecordState(
        g.FamilyKind.SURVIVOR,
        F(1000),
        F(1750),
        eligibility_year=2022,
        insured_at_death=g.InsuredAtDeath.FULLY,
        widow_drc_savings_clause=False,
    )
    member = g.Beneficiary(
        "w",
        role,
        reduction_months=months,
        reduction_period_months=period,
        birth_year=COHORT,
        **values,
    )
    return _family(state, (member,), params)


@pytest.mark.parametrize("fra", [828, 840])
@pytest.mark.parametrize("role", WIDOWS)
def test_a_widow_keeps_todays_period_under_a_higher_fra(role, fra):
    """Cohort 1960 has 80 months, from 60 to 66 and 8 months."""
    for months in (20, 50, 80):
        today = _widow_family(role, months, 80, TODAY)
        assert _widow_family(role, months, 80, LAWS[fra]) == today
    assert today.by_id()["w"].auxiliary_payable == 715
    for months, period in ((80, 84), (81, 80), (84, 108), (85, 80)):
        with pytest.raises(g.InvalidFamilyInput):
            _widow_family(role, months, period, LAWS[fra])


def test_a_widows_own_benefit_follows_the_schedule():
    """Own PIA $400 at 84 months pays $240, and 715 - 240 = 475."""
    own = _worker(84, pia=400)
    result = _widow_family(g.Role.WIDOW, 80, 80, LAWS[828], own_benefit=own)
    row = result.by_id()["w"]
    assert (row.own_benefit, row.auxiliary_payable) == (240, 475)
    with pytest.raises(g.InvalidFamilyInput, match="between 0 and 60$"):
        _widow_family(g.Role.WIDOW, 80, 80, TODAY, own_benefit=own)


def test_the_survivor_functions_ignore_the_schedule():
    for params in LAWS.values():
        assert g.survivor_reduction_fraction(84, 84, params) == F(285, 1000)
        assert g.survivor_age_reduced(F(1000), 84, 84, params) == 715
        with pytest.raises(g.InvalidFamilyInput, match="60, 62, ..., 84"):
            g.survivor_reduction_fraction(84, 108, params)


def test_r3_keeps_a_widows_period_under_a_higher_fra():
    claim = a.ARFClaim(
        a.ARFBenefitKind.WIDOW, date(1960, 1, 2), g.YearMonth(2020, 1), 1000
    )
    results = [
        a.apply_arf(claim, payment_month=(2030, 1), params=params)
        for params in LAWS.values()
    ]
    assert results[0] == results[1] == results[2]
    assert (results[0].original_reduction_months, results[0].benefit) == (
        80,
        715,
    )
