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
ROLE_TYPES = {
    g.Role.SPOUSE: {T.SPOUSE},
    g.Role.SPOUSE_CHILD_IN_CARE: {T.SPOUSE},
    g.Role.DIVORCED_SPOUSE: {T.DIVORCED_SPOUSE},
    g.Role.CHILD: {T.CHILD, T.CDB},
    g.Role.WIDOW: {T.WIDOW},
    g.Role.SURVIVING_DIVORCED_SPOUSE: {T.WIDOW},
    g.Role.MOTHER_FATHER: {T.MOTHER_FATHER},
    g.Role.DISABLED_WIDOW: {T.DWB},
    g.Role.DISABLED_SURVIVING_DIVORCED_SPOUSE: {T.DWB},
}
LIVING_ROLES = "SPOUSE SPOUSE_CHILD_IN_CARE DIVORCED_SPOUSE CHILD"
ROLE_NAMES = {
    r.RecordKind.RETIREMENT: LIVING_ROLES,
    r.RecordKind.DISABILITY: LIVING_ROLES,
    r.RecordKind.DECEASED: (
        "CHILD WIDOW SURVIVING_DIVORCED_SPOUSE MOTHER_FATHER DISABLED_WIDOW "
        "DISABLED_SURVIVING_DIVORCED_SPOUSE PARENT"
    ),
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
    people = [_person("a", benefit, entitled=(1,))]
    if benefit is T.MOTHER_FATHER:
        people.append(_person("b", T.CHILD, entitled=(1,)))
    record = _record(kind, *people)
    rows = r.apply_ret_year(record).for_beneficiary("a")
    assert [(m.month, m.payment) for m in rows if m.payment] == [(1, 500)]


@pytest.mark.parametrize("kind,bad", REFUSED)
def test_unentitled_month_ignores_type(kind, bad):
    _record(kind, _person("a", bad, entitled=(2,)))


@pytest.mark.parametrize("kind,bad", REFUSED)
@pytest.mark.parametrize("case", ["December", "no rate", "fiscal year"])
def test_nothing_else_excuses_a_type(kind, bad, case):
    month = 12 if case == "December" else 1
    person = _person("a", bad, entitled=(month,))
    person = dataclasses.replace(person, benefit_types=(bad,) * 12)
    if case == "no rate":
        person = dataclasses.replace(
            person, gross_rates=(0,) * 12, original_rates=(0,) * 12
        )
    with pytest.raises(
        g.InvalidFamilyInput, match=f"receive {bad.value} .* month {month}$"
    ):
        _record(kind, person, fiscal_year=case == "fiscal year")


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
    """RET takes no type for a parent, whom G admits on a survivor record."""
    roles = {
        role
        for role, rule in g._ROLE_COMPATIBILITY.items()
        if FAMILY_KIND[kind] in rule.record_kinds
    }
    assert {role.name for role in roles} == set(ROLE_NAMES[kind].split())
    accepted = set()
    for role in roles:
        contexts = {1: _context(kind, role)}
        by_role = set()
        for benefit in T:
            person = _person("a", benefit, entitled=(1,))
            try:
                _record(kind, person, family_months=contexts)
            except g.InvalidFamilyInput as error:
                assert str(error) == "G and RET benefit types differ"
            else:
                by_role.add(benefit)
        assert by_role == ROLE_TYPES.get(role, set())
        accepted |= by_role
    assert accepted == ALLOWED[kind]


LIVING_KINDS = [r.RecordKind.RETIREMENT, r.RecordKind.DISABILITY]
SPOUSES = [T.SPOUSE, T.DIVORCED_SPOUSE]
SURVIVORS = [T.WIDOW, T.MOTHER_FATHER, T.DWB]


def _death_year(kind, *auxiliaries, death=6, nh_first=False, **kwargs):
    """A 2026 record whose number holder dies in the given month."""
    own = T.RIB if kind is r.RecordKind.RETIREMENT else T.DIB
    nh = beneficiary("nh", 1000, benefit_type=own, entitled=range(1, death))
    nh = dataclasses.replace(nh, death_month=death)
    people = (nh, *auxiliaries) if nh_first else (*auxiliaries, nh)
    return r.RecordYear(2026, "nh", kind, people, **kwargs)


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
@pytest.mark.parametrize("death", [1, 2, 6, 12])
@pytest.mark.parametrize("nh_first", [True, False])
def test_survivors_types_start_in_the_month_of_death(
    kind, before, after, death, nh_first
):
    people = [_changes(before, after, first_after=death)]
    if after is T.MOTHER_FATHER:
        months = range(death, 13)
        people.append(
            beneficiary("c", 500, benefit_type=T.CHILD, entitled=months)
        )
    record = _death_year(kind, *people, death=death, nh_first=nh_first)
    assert _payments(record) == [500] * (death - 1) + [1000] * (13 - death)


@pytest.mark.parametrize("kind", LIVING_KINDS)
@pytest.mark.parametrize("before", SPOUSES)
def test_a_spouses_types_end_with_a_january_death(kind, before):
    spouse = _changes(before, before, first_after=2)
    with pytest.raises(
        g.InvalidFamilyInput, match=f"receive {before.value} .* month 1$"
    ):
        _death_year(kind, spouse, death=1)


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


def _excess(amount):
    return earnings(lower_earnings_for_excess(amount)) if amount else None


def _survivor_and_two_children(
    kind, benefit, rate, month, *, child=750, own=0, estimate=0
):
    """A survivor and two children with a $750 share each, on a $1,000 PIA.

    ``child`` and ``own`` are one child's and the survivor's own excess.
    ``estimate`` is the child's estimated excess. It is zero unless given,
    so that the loss can come from actual earnings alone.
    If a surviving divorced caregiver has no deduction of their own, G
    raises them from $715 to $750 when that child loses the whole $750, and
    refuses after a partial loss. A caregiver with a deduction keeps the
    ordinary minimum.
    """
    options = {"entitled": (month,)}
    survivor = beneficiary(
        "a",
        rate,
        benefit_type=benefit,
        original_rate=1000,
        work=_excess(own),
        **options,
    )
    options["benefit_type"] = T.CHILD
    working = beneficiary(
        "b",
        750,
        work=_excess(child),
        estimate=_excess(estimate) or earnings(0),
        **options,
    )
    people = (survivor, working, beneficiary("c", 750, **options))
    if kind is r.RecordKind.DECEASED:
        return _record(kind, *people)
    return _death_year(kind, *people)


def _assert_needs_family_facts(record):
    with pytest.raises(r.RETConfigurationUnsupported) as caught:
        r.apply_ret_year(record)
    assert caught.value.reason is r.UnsupportedReason.FAMILY_CONTEXT_REQUIRED


@pytest.mark.parametrize("kind", r.RecordKind)
@pytest.mark.parametrize("benefit", [T.WIDOW, T.DWB])
@pytest.mark.parametrize("month", [6, 7])
@pytest.mark.parametrize(
    "work", [{"child": 750}, {"child": 100}, {"child": 0, "estimate": 750}]
)
def test_a_reduced_widow_after_the_death_needs_family_facts(
    kind, benefit, month, work
):
    _assert_needs_family_facts(
        _survivor_and_two_children(kind, benefit, 715, month, **work)
    )


@pytest.mark.parametrize("kind", r.RecordKind)
@pytest.mark.parametrize("child", [100, 750])
def test_a_childs_deduction_cannot_raise_a_deducted_widows_minimum(
    kind, child
):
    """The widow(er)'s rate stays $715, and their own work takes $100 of it.

    A disabled widow(er)'s own work takes no deduction, so the child's can
    still raise that minimum, and the record needs the family facts.
    """
    work = {"child": child, "own": 100}
    record = _survivor_and_two_children(kind, T.WIDOW, 715, 7, **work)
    july = [
        r.apply_ret_year(record).for_beneficiary(key)[6].payment
        for key in ("a", "b")
    ]
    assert july == [615, 750 - child]
    _assert_needs_family_facts(
        _survivor_and_two_children(kind, T.DWB, 715, 7, **work)
    )


@pytest.mark.parametrize("kind", r.RecordKind)
@pytest.mark.parametrize("benefit", [T.WIDOW, T.DWB])
def test_a_widow_at_the_childs_rate_needs_no_family_facts(kind, benefit):
    record = _survivor_and_two_children(kind, benefit, 750, 6)
    assert _payments(record)[5] == 750


@pytest.mark.parametrize("described_as", r.RecordKind)
def test_a_survivors_month_takes_no_context_on_a_living_record(described_as):
    """A living record's contexts describe a living number holder."""
    child = _person("a", T.CHILD, entitled=(7,))
    contexts = {7: _context(described_as, g.Role.CHILD)}
    match = "does not fit the NH|NH entitlement facts differ"
    with pytest.raises(g.InvalidFamilyInput, match=match):
        r.apply_ret_year(
            _death_year(r.RecordKind.RETIREMENT, child, family_months=contexts)
        )


def _deemed_parent(*, death, nh_first, work=None, entitled=(1,), **kwargs):
    """A mother who married the retired worker, paid on an earlier record."""
    mother = beneficiary(
        "a",
        750,
        benefit_type=T.MOTHER_FATHER,
        entitled=entitled,
        deemed_entitled=True,
        deemed_married_to_nh=True,
    )
    nh = beneficiary("nh", 700, entitled=range(1, death), work=work)
    if death <= 12:
        nh = dataclasses.replace(nh, death_month=death)
    people = (nh, mother) if nh_first else (mother, nh)
    return r.RecordYear(2026, "nh", r.RecordKind.RETIREMENT, people, **kwargs)


@pytest.mark.parametrize("death", [2, 13])
@pytest.mark.parametrize("nh_first", [True, False])
def test_a_deemed_parent_stays_on_the_new_spouses_ledger(death, nh_first):
    """A $1,450 excess takes the worker's $700 and the mother's $750."""
    options = {"death": death, "nh_first": nh_first}
    assert _payments(_deemed_parent(**options))[0] == 750
    work = earnings(lower_earnings_for_excess(1450))
    ledger = r.apply_ret_year(_deemed_parent(**options, work=work))
    worker, mother = (ledger.for_beneficiary(k)[0] for k in ("nh", "a"))
    assert (worker.payment, mother.payment) == (0, 0)
    assert (worker.nh_deduction, mother.nh_deduction) == (700, 750)


@pytest.mark.parametrize(
    "declared,reason",
    [
        ({"fiscal_year": True}, r.UnsupportedReason.FISCAL_YEAR),
        (
            {"other_deduction_months": frozenset({1})},
            r.UnsupportedReason.OTHER_DEDUCTION,
        ),
    ],
)
def test_a_deemed_parent_keeps_coverage_refusals(declared, reason):
    work = earnings(lower_earnings_for_excess(1450))
    record = _deemed_parent(death=2, nh_first=True, work=work, **declared)
    with pytest.raises(r.RETConfigurationUnsupported) as caught:
        r.apply_ret_year(record)
    assert caught.value.reason is reason


def test_no_deemed_month_follows_the_death():
    with pytest.raises(g.InvalidFamilyInput, match="NH's RIB entitlement"):
        _deemed_parent(death=2, nh_first=True, entitled=(1, 2))


@pytest.mark.parametrize(
    "benefit,july", [(T.MOTHER_FATHER, 650), (T.CDB, 750)]
)
def test_a_deemed_recipients_own_work(benefit, july):
    """A mother's own work takes $100. A disabled child's takes nothing."""
    record = _deemed_parent(death=8, nh_first=True, entitled=(7,))
    nh, mother = record.beneficiaries
    recipient = dataclasses.replace(
        mother, benefit_types=(benefit,) * 12, earnings=_excess(100)
    )
    record = dataclasses.replace(record, beneficiaries=(nh, recipient))
    assert _payments(record)[6] == july


def _deemed_then(benefit, rate, *, death=13, work=None, **deemed):
    """$750 a month on an earlier record to May, then this record's benefit."""
    nh = beneficiary("nh", 1000, entitled=range(1, death))
    if death <= 12:
        nh = dataclasses.replace(nh, death_month=death)
    person = beneficiary("a", (750,) * 5 + (rate,) * 7, work=work)
    person = dataclasses.replace(
        person,
        benefit_types=(T.MOTHER_FATHER,) * 5 + (benefit,) * 7,
        **deemed,
    )
    people = (nh, person)
    if benefit is T.MOTHER_FATHER:
        # That benefit needs an entitled child of this worker.
        months = range(6, 13)
        people += (
            beneficiary("c", 500, benefit_type=T.CHILD, entitled=months),
        )
    return r.RecordYear(2026, "nh", r.RecordKind.RETIREMENT, people)


DEEMED = {"deemed_entitled": True, "deemed_married_to_nh": True}


@pytest.mark.parametrize(
    "benefit,rate,death",
    [(T.WIDOW, 1000, 6), (T.MOTHER_FATHER, 800, 6), (T.SPOUSE, 500, 13)],
)
def test_a_deemed_parent_moves_to_a_benefit_on_this_record(
    benefit, rate, death
):
    options = {**DEEMED, "deemed_months": frozenset(range(1, 6))}
    record = _deemed_then(benefit, rate, death=death, **options)
    assert _payments(record) == [750] * 5 + [rate] * 7
    # One $4,000 excess takes five $750 months and $250 of June.
    work = _excess(4000)
    record = _deemed_then(benefit, rate, death=death, work=work, **options)
    assert _payments(record) == [0] * 5 + [rate - 250] + [rate] * 6


@pytest.mark.parametrize(
    "deemed,message",
    [
        ({}, "receive mother_father .* month 1$"),
        (
            {**DEEMED, "deemed_months": frozenset({1, 2, 3, 4})},
            "receive mother_father .* month 5$",
        ),
        (DEEMED, "child or mother/father"),
        (
            {**DEEMED, "deemed_months": frozenset({5, 6})},
            "child or mother/father",
        ),
        ({"deemed_months": frozenset({1})}, "require deemed_entitled=True"),
        (
            {**DEEMED, "deemed_months": frozenset()},
            "at least one deemed month",
        ),
        ({**DEEMED, "deemed_months": (1, True)}, "deemed_months"),
        ({**DEEMED, "deemed_months": 1}, "deemed_months"),
    ],
)
def test_deemed_months_are_declared_exactly(deemed, message):
    with pytest.raises(g.InvalidFamilyInput, match=message):
        _deemed_then(T.WIDOW, 1000, death=6, **deemed)


def test_only_the_named_months_are_deemed_while_the_worker_lives():
    """The worker is alive all year, so an ordinary parent has no benefit."""
    named = {**DEEMED, "deemed_months": frozenset(range(1, 6))}
    with pytest.raises(g.InvalidFamilyInput, match="mother_father .*month 6$"):
        _deemed_then(T.MOTHER_FATHER, 750, **named)


@pytest.mark.parametrize(
    "deemed,own",
    [(T.MOTHER_FATHER, [0, 250, 150, 0]), (T.CDB, [0, 250, 0, 150])],
)
def test_deemed_months_need_not_run_together(deemed, own):
    """January and March are deemed, February and April a spouse's.

    The worker's $2,500 excess takes both January benefits and half of
    February's $1,500. The other person's own $400 then takes the $250 left
    of February. The last $150 comes from March, or from April where March
    is a disabled child's month, which own work can't reduce.
    """
    nh = beneficiary("nh", 1000, work=_excess(2500))
    person = beneficiary(
        "a",
        (750, 500, 750, 500) + (0,) * 8,
        entitled=range(1, 5),
        work=_excess(400),
    )
    person = dataclasses.replace(
        person,
        benefit_types=(deemed, T.SPOUSE, deemed) + (T.SPOUSE,) * 9,
        **DEEMED,
        deemed_months=frozenset({1, 3}),
    )
    record = r.RecordYear(2026, "nh", r.RecordKind.RETIREMENT, (person, nh))
    rows = r.apply_ret_year(record).for_beneficiary("a")[:4]
    assert [row.nh_deduction for row in rows] == [750, 250, 0, 0]
    assert [row.own_deduction for row in rows] == own


def test_a_named_deemed_month_needs_the_workers_benefit_too():
    """The worker's own benefit stops with the June death."""
    named = {**DEEMED, "deemed_months": frozenset(range(1, 7))}
    with pytest.raises(g.InvalidFamilyInput, match="NH's RIB entitlement"):
        _deemed_then(T.MOTHER_FATHER, 750, death=6, **named)


@pytest.mark.parametrize("age_facts", [frozenset(), frozenset({2})])
def test_an_ordinary_child_month_needs_no_deemed_childs_facts(age_facts):
    """Only January is deemed, so the age facts are not read for February."""
    person = dataclasses.replace(
        beneficiary("a", 500, entitled=(1, 2)),
        benefit_types=(T.CDB,) + (T.CHILD,) * 11,
        **DEEMED,
        deemed_months=frozenset({1}),
        deemed_child_age_18_months=age_facts,
    )
    record = _record(r.RecordKind.RETIREMENT, person)
    assert _payments(record)[:2] == [500, 500]


def test_deemed_months_must_be_entitled_months():
    record = _deemed_parent(death=13, nh_first=True)
    with pytest.raises(g.InvalidFamilyInput, match="be an entitled month"):
        dataclasses.replace(
            record.beneficiaries[1], deemed_months=frozenset({1, 2})
        )


def test_a_deemed_benefit_needs_the_workers_rib():
    _, mother = _deemed_parent(death=13, nh_first=True).beneficiaries
    with pytest.raises(g.InvalidFamilyInput, match="NH's RIB entitlement"):
        _record(r.RecordKind.DISABILITY, mother)
