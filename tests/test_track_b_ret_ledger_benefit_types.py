"""Auxiliary benefit types on invented living and deceased RET records."""

import dataclasses

import pytest

from populace_dynamics.track_b import gross_benefits as g
from populace_dynamics.track_b import ret_ledger as r
from populace_dynamics.track_b.ret_grace import BenefitType as T
from tests.test_track_b_ret_ledger import (
    beneficiary,
    earnings,
    lower_earnings_for_excess,
)
from tests.track_b_gross_benefit_support import ssa_params

PARAMS = ssa_params()
FAMILY_KIND = {
    r.RecordKind.RETIREMENT: g.FamilyKind.RETIREMENT,
    r.RecordKind.DISABILITY: g.FamilyKind.DISABILITY,
    r.RecordKind.DECEASED: g.FamilyKind.SURVIVOR,
}
LIVING = {T.SPOUSE, T.DIVORCED_SPOUSE, T.CHILD, T.CDB}
ALLOWED = {
    r.RecordKind.RETIREMENT: LIVING,
    r.RecordKind.DISABILITY: LIVING,
    r.RecordKind.DECEASED: {T.CHILD, T.CDB, T.WIDOW, T.MOTHER_FATHER, T.DWB},
}
REFUSED = [(k, t) for k in r.RecordKind for t in T if t not in ALLOWED[k]]


def _person(key, january, february=T.CHILD, *, entitled=(1, 2)):
    rates = tuple(500 if m in entitled else 0 for m in range(1, 13))
    return r.RETBeneficiary(
        key,
        (january, february) + (T.CHILD,) * 10,
        frozenset(entitled),
        rates,
        rates,
    )


def _record(kind, *auxiliaries, **kwargs):
    people = list(auxiliaries)
    if kind is not r.RecordKind.DECEASED:
        own = T.RIB if kind is r.RecordKind.RETIREMENT else T.DIB
        people.insert(1, _person("nh", own, own))
    return r.RecordYear(2026, "nh", kind, tuple(people), **kwargs)


def _context(kind, role):
    fields = {}
    if kind is r.RecordKind.RETIREMENT:
        fields["worker"] = g.OwnBenefit(g.OwnBenefitKind.OLD_AGE, 1000)
    elif kind is r.RecordKind.DECEASED:
        fields["insured_at_death"] = g.InsuredAtDeath.FULLY
    state = g.RecordState(FAMILY_KIND[kind], 1000, 1500, **fields)
    return r.RETFamilyMonth(
        state, (g.Beneficiary("a", role),), PARAMS, {"a": "home"}
    )


@pytest.mark.parametrize("kind,bad", REFUSED)
@pytest.mark.parametrize("bad_month", [1, 2])
@pytest.mark.parametrize("bad_first", [True, False])
def test_each_entitled_month_of_each_auxiliary(
    kind, bad, bad_month, bad_first
):
    types = (bad, T.CHILD) if bad_month == 1 else (T.CHILD, bad)
    people = (_person("a", *types), _person("b", T.CHILD))
    if not bad_first:
        people = people[::-1]
    with pytest.raises(
        g.InvalidFamilyInput, match=f"{bad.value}.*{kind.value}"
    ):
        _record(kind, *people)


@pytest.mark.parametrize("kind,bad", REFUSED)
@pytest.mark.parametrize("context_month", [1, 2])
def test_bad_month_beside_g_context(kind, bad, context_month):
    types = (T.CHILD, bad) if context_month == 1 else (bad, T.CHILD)
    contexts = {context_month: _context(kind, g.Role.CHILD)}
    with pytest.raises(
        g.InvalidFamilyInput, match=f"{bad.value}.*{kind.value}"
    ):
        _record(kind, _person("a", *types), family_months=contexts)


@pytest.mark.parametrize(
    "kind,benefit",
    [(k, t) for k in r.RecordKind for t in T if t in ALLOWED[k]],
)
def test_ledger_pays_allowed_type(kind, benefit):
    record = _record(kind, _person("a", benefit, entitled=(1,)))
    rows = r.apply_ret_year(record).for_beneficiary("a")
    assert [(m.month, m.payment) for m in rows if m.payment] == [(1, 500)]


@pytest.mark.parametrize("kind,bad", REFUSED)
def test_unentitled_month_ignores_type(kind, bad):
    _record(kind, _person("a", bad, entitled=(2,)))


def test_first_bad_month_in_calendar_order():
    february = _person("a", T.CHILD, T.RIB)
    january = _person("b", T.SPOUSE)
    with pytest.raises(g.InvalidFamilyInput, match="spouse.*deceased"):
        _record(r.RecordKind.DECEASED, february, january)


def test_g_type_error_comes_first():
    kind = r.RecordKind.DECEASED
    contexts = {2: _context(kind, g.Role.CHILD)}
    with pytest.raises(
        g.InvalidFamilyInput, match="G and RET benefit types differ"
    ):
        _record(kind, _person("a", T.RIB, T.SPOUSE), family_months=contexts)


@pytest.mark.parametrize("kind", r.RecordKind)
def test_allowed_types_follow_g_roles(kind):
    """Ask RET which types each compatible G role accepts, including parent."""
    accepted = set()
    for role, rule in g._ROLE_COMPATIBILITY.items():
        if FAMILY_KIND[kind] not in rule.record_kinds:
            continue
        contexts = {1: _context(kind, role)}
        for benefit in T:
            person = _person("a", benefit, entitled=(1,))
            try:
                _record(kind, person, family_months=contexts)
            except g.InvalidFamilyInput as error:
                assert str(error) == "G and RET benefit types differ"
            else:
                accepted.add(benefit)
    assert accepted == ALLOWED[kind]


LIVING_KINDS = [r.RecordKind.RETIREMENT, r.RecordKind.DISABILITY]
SPOUSES = [T.SPOUSE, T.DIVORCED_SPOUSE]
SURVIVORS = [T.WIDOW, T.MOTHER_FATHER, T.DWB]


def _death_year(kind, *auxiliaries, death=6, **kwargs):
    """A 2026 record whose number holder dies in the given month."""
    own = T.RIB if kind is r.RecordKind.RETIREMENT else T.DIB
    nh = beneficiary("nh", 1000, benefit_type=own, entitled=range(1, death))
    nh = dataclasses.replace(nh, death_month=death)
    return r.RecordYear(2026, "nh", kind, (*auxiliaries, nh), **kwargs)


def _changes(before, after, *, first_after, work=None):
    """$500 a month of one type, then $1,000 a month of another."""
    count = first_after - 1
    person = beneficiary(
        "a", (500,) * count + (1000,) * (12 - count), work=work
    )
    return dataclasses.replace(
        person, benefit_types=(before,) * count + (after,) * (12 - count)
    )


def _payments(record):
    rows = r.apply_ret_year(record).for_beneficiary("a")
    return [row.payment for row in rows]


@pytest.mark.parametrize("kind", LIVING_KINDS)
@pytest.mark.parametrize("before", [*SPOUSES, T.CHILD, T.CDB])
@pytest.mark.parametrize("after", [*SURVIVORS, T.CHILD, T.CDB])
@pytest.mark.parametrize("death", [2, 6, 12])
def test_survivors_types_start_in_the_month_of_death(
    kind, before, after, death
):
    person = _changes(before, after, first_after=death)
    assert _payments(_death_year(kind, person, death=death)) == (
        [500] * (death - 1) + [1000] * (13 - death)
    )


@pytest.mark.parametrize("kind", LIVING_KINDS)
@pytest.mark.parametrize("before", SPOUSES)
@pytest.mark.parametrize("after", SURVIVORS)
def test_types_change_neither_before_nor_after_the_month_of_death(
    kind, before, after
):
    early = _changes(before, after, first_after=5)
    with pytest.raises(
        g.InvalidFamilyInput, match=f"receive {after.value} .* month 5$"
    ):
        _death_year(kind, early)
    late = _changes(before, after, first_after=7)
    with pytest.raises(
        g.InvalidFamilyInput, match=f"receive {before.value} .* month 6$"
    ):
        _death_year(kind, late)


def test_an_auxiliarys_death_changes_no_ones_type():
    child = _person("b", T.CHILD, entitled=(1,))
    child = dataclasses.replace(child, death_month=2)
    widow = _person("a", T.WIDOW, entitled=(3,))
    widow = dataclasses.replace(widow, benefit_types=(T.WIDOW,) * 12)
    with pytest.raises(g.InvalidFamilyInput, match="receive widow"):
        _record(r.RecordKind.RETIREMENT, child, widow)


def test_own_excess_runs_across_the_month_of_death():
    """$4,000 takes five $500 months, June's $1,000 and $500 of July's."""
    person = _changes(
        T.SPOUSE,
        T.WIDOW,
        first_after=6,
        work=earnings(lower_earnings_for_excess(4000)),
    )
    record = _death_year(r.RecordKind.RETIREMENT, person)
    assert _payments(record) == [0] * 6 + [500] + [1000] * 5


@pytest.mark.parametrize("kind", r.RecordKind)
def test_a_reduced_widow_after_the_death_needs_family_facts(kind):
    """A working child can move the widow's child-in-care minimum.

    The widow gets $715 of $1,000, below the child's $750. Only months from
    the death on ask for the facts, whichever kind of record holds them.
    """
    widow = _person("a", T.WIDOW, entitled=(6,))
    rates = tuple(715 if m == 6 else 0 for m in range(1, 13))
    widow = dataclasses.replace(
        widow,
        benefit_types=(T.WIDOW,) * 12,
        gross_rates=rates,
        original_rates=tuple(1000 if rate else 0 for rate in rates),
    )
    child = beneficiary(
        "b",
        750,
        benefit_type=T.CHILD,
        entitled=(6,),
        work=earnings(lower_earnings_for_excess(100)),
    )
    if kind is r.RecordKind.DECEASED:
        record = _record(kind, widow, child)
    else:
        record = _death_year(kind, widow, child)
    with pytest.raises(r.RETConfigurationUnsupported) as caught:
        r.apply_ret_year(record)
    assert caught.value.reason is r.UnsupportedReason.FAMILY_CONTEXT_REQUIRED


@pytest.mark.parametrize("described_as", r.RecordKind)
def test_a_record_takes_no_context_after_the_death(described_as):
    """A living record's contexts describe a living number holder."""
    child = _person("a", T.CHILD, entitled=(7,))
    contexts = {7: _context(described_as, g.Role.CHILD)}
    with pytest.raises(g.InvalidFamilyInput, match="G and RET"):
        r.apply_ret_year(
            _death_year(r.RecordKind.RETIREMENT, child, family_months=contexts)
        )
