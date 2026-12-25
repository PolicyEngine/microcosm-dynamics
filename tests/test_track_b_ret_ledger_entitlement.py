"""Who must be entitled, listed or in the family on an invented RET record.

Every expected amount comes from the statute's shares or from arithmetic shown
beside it. The usual family has a $1,000 PIA and a $1,500 family maximum, which
leaves $500 a month for auxiliaries of a living worker (Act 203(a)(1)). One
$500 child fits. Two people at $500 each don't, and get $250 each.
"""

import dataclasses

import pytest

from populace_dynamics.track_b import gross_benefits as g
from populace_dynamics.track_b import ret_ledger as r
from populace_dynamics.track_b.ret_grace import BenefitType as T
from tests.test_track_b_ret_ledger import (
    MONTHS,
    earnings,
    lower_earnings_for_excess,
    record,
    worker,
)
from tests.track_b_gross_benefit_support import ssa_params

PARAMS = ssa_params()
LIVING = (r.RecordKind.RETIREMENT, r.RecordKind.DISABILITY)
DECEASED = r.RecordKind.DECEASED
REASON = r.UnsupportedReason
JANUARY_TO_MAY = frozenset(range(1, 6))
JUNE_ON = MONTHS - JANUARY_TO_MAY
DEEMED = {"deemed_entitled": True, "deemed_married_to_nh": True}


def person(key, *spells, **kwargs):
    """Each spell gives a type, its months, a rate and an optional OB."""
    types, rates, originals = [T.CHILD] * 12, [0] * 12, [0] * 12
    entitled = set()
    for benefit, months, rate, *original in spells:
        entitled |= set(months)
        for m in months:
            types[m - 1], rates[m - 1] = benefit, rate
            originals[m - 1] = original[0] if original else rate
    return r.RETBeneficiary(
        key,
        tuple(types),
        frozenset(entitled),
        tuple(rates),
        tuple(originals),
        **kwargs,
    )


def excess(amount):
    """Wages that give an annual excess of exactly this many dollars."""
    return {"earnings": earnings(lower_earnings_for_excess(amount))}


def nh(months=MONTHS, *, rate=1000, benefit=T.RIB, **kwargs):
    return person("nh", (benefit, months, rate, 1000), **kwargs)


def child(rate=500, months=MONTHS, *, key="child", benefit=T.CHILD, **kwargs):
    return person(key, (benefit, months, rate, 500), **kwargs)


def deemed(benefit=T.CDB, rate=500, months=MONTHS, *, key="deemed", **kwargs):
    return person(key, (benefit, months, rate), **DEEMED, **kwargs)


def mother(months=MONTHS, *, key="mother", **kwargs):
    # 3/4 of the $1,000 PIA (Act 202(g)(2)).
    return person(key, (T.MOTHER_FATHER, months, 750), **kwargs)


def survivor_child(months=MONTHS, rate=750, *, key="child", benefit=T.CHILD):
    # 3/4 of the $1,000 PIA (Act 202(d)(2)).
    return person(key, (benefit, months, rate, 750))


def context(*roles, kind=g.FamilyKind.RETIREMENT, **state):
    """The usual family in G, everybody in one household."""
    if kind is g.FamilyKind.RETIREMENT:
        state.setdefault(
            "worker", g.OwnBenefit(g.OwnBenefitKind.OLD_AGE, 1000)
        )
    elif kind is g.FamilyKind.SURVIVOR:
        state["insured_at_death"] = g.InsuredAtDeath.FULLY
        state["widow_drc_savings_clause"] = False
    members = tuple(g.Beneficiary(key, role) for key, role in roles)
    return r.RETFamilyMonth(
        g.RecordState(kind, 1000, 1500, **state),
        members,
        PARAMS,
        {b.beneficiary_id: "home" for b in members},
    )


CHILD_ROLE = ("child", g.Role.CHILD)


def paid(result, key):
    """Twelve monthly payments."""
    return [m.payment for m in result.for_beneficiary(key)]


def year(before, june_on):
    return [before] * 5 + [june_on] * 7


# The worker's entitlement behind a spouse's or child's benefit.


@pytest.mark.parametrize("kind", LIVING)
@pytest.mark.parametrize("benefit", [T.SPOUSE, T.CHILD, T.CDB])
def test_a_living_workers_family_waits_for_the_workers_entitlement(
    kind, benefit
):
    own = T.RIB if kind is r.RecordKind.RETIREMENT else T.DIB
    with pytest.raises(
        g.InvalidFamilyInput,
        match=f"receive {benefit.value} in month 5 without the living NH's",
    ):
        record(
            nh(JUNE_ON, benefit=own),
            child(months=MONTHS - set(range(1, 5)), benefit=benefit),
            kind=kind,
        )
    with pytest.raises(
        g.InvalidFamilyInput,
        match=f"receive {benefit.value} in month 1 without the living NH's",
    ):
        record(nh(()), child(benefit=benefit), kind=kind)
    result = r.apply_ret_year(
        record(
            nh(JUNE_ON, benefit=own),
            child(months=JUNE_ON, benefit=benefit),
            kind=kind,
        )
    )
    assert paid(result, "child") == year(0, 500)


@pytest.mark.parametrize("kind", LIVING)
@pytest.mark.parametrize("benefit", [T.SPOUSE, T.CHILD, T.CDB])
def test_a_living_workers_family_stops_with_the_workers_entitlement(
    kind, benefit
):
    """The worker's DIB ends in March (404.332(b)(5), .352(b)(5))."""
    worker_ = nh(range(1, 4), benefit=T.DIB)
    with pytest.raises(
        g.InvalidFamilyInput,
        match=f"receive {benefit.value} in month 4 without the living NH's",
    ):
        record(worker_, child(months=range(1, 5), benefit=benefit), kind=kind)
    result = r.apply_ret_year(
        record(worker_, child(months=range(1, 4), benefit=benefit), kind=kind)
    )
    assert paid(result, "child") == [500] * 3 + [0] * 9


@pytest.mark.parametrize("gap", [1, 7, 12])
def test_a_gap_in_the_workers_entitlement_is_a_gap_for_the_family(gap):
    worker_ = nh(MONTHS - {gap})
    with pytest.raises(
        g.InvalidFamilyInput, match=f"child in month {gap} without"
    ):
        record(worker_, child())
    result = r.apply_ret_year(record(worker_, child(months=MONTHS - {gap})))
    assert paid(result, "child") == [500 * (m != gap) for m in range(1, 13)]


@pytest.mark.parametrize("benefit", [T.SPOUSE, T.CHILD, T.CDB])
def test_a_zero_rate_needs_the_worker_too(benefit):
    with pytest.raises(g.InvalidFamilyInput, match="in month 5 without"):
        record(nh(JUNE_ON), child(0, MONTHS - {1, 2, 3, 4}, benefit=benefit))


@pytest.mark.parametrize("kind", LIVING)
def test_a_divorced_spouse_needs_no_entitled_worker(kind):
    # The divorce is at least two years old in every month (404.331(f)).
    divorced = child(
        key="divorced", benefit=T.DIVORCED_SPOUSE, divorced_months=MONTHS
    )
    result = r.apply_ret_year(record(nh(()), divorced, kind=kind))
    assert paid(result, "divorced") == [500] * 12


@pytest.mark.parametrize("own", [T.RIB, T.DIB])
def test_a_deemed_benefit_still_needs_the_workers_rib(own):
    worker_ = person("nh", (own, range(1, 6), 1000), (T.RIB, JUNE_ON, 1000))
    if own is T.RIB:
        worker_ = nh(JUNE_ON)
    with pytest.raises(g.InvalidFamilyInput, match="NH's RIB entitlement"):
        record(worker_, deemed(months=MONTHS - set(range(1, 5))))


def test_a_survivors_benefit_needs_no_entitled_worker():
    january = r.apply_ret_year(record(nh((), death_month=1), survivor_child()))
    assert paid(january, "child") == [750] * 12
    june = r.apply_ret_year(
        record(nh((), death_month=6), survivor_child(JUNE_ON))
    )
    assert paid(june, "child") == year(0, 750)
    with pytest.raises(g.InvalidFamilyInput, match="child in month 5 without"):
        record(nh((), death_month=6), survivor_child(range(5, 13)))


def test_the_first_bad_month_wins_and_its_type_comes_first():
    def widow(month):
        return person("widow", (T.WIDOW, [month], 500))

    february = child(months=[2])
    for people in ((february, widow(3)), (widow(3), february)):
        with pytest.raises(g.InvalidFamilyInput, match="child in month 2"):
            record(nh(()), *people)
    for month in (1, 2):
        for people in ((february, widow(month)), (widow(month), february)):
            with pytest.raises(
                g.InvalidFamilyInput,
                match=f"widow on a retirement record in month {month}$",
            ):
                record(nh(()), *people)


# A mother's or father's benefit and the child behind it.


def refusal(case):
    with pytest.raises(r.RETConfigurationUnsupported) as caught:
        r.apply_ret_year(case)
    return caught.value


@pytest.mark.parametrize("ret_year", [2000, 2026])
@pytest.mark.parametrize("with_context", [False, True])
def test_a_mother_without_a_listed_child_is_refused(ret_year, with_context):
    contexts = {}
    if with_context:
        contexts[1] = context(
            ("mother", g.Role.MOTHER_FATHER), kind=g.FamilyKind.SURVIVOR
        )
    error = refusal(
        record(mother(), kind=DECEASED, year=ret_year, family_months=contexts)
    )
    assert error.reason is REASON.PARENT_WITHOUT_LISTED_CHILD
    assert error.beneficiary_id == "mother"
    assert "month 1 lists none. List the child" in str(error)
    assert "zero rate counts where no G context is supplied" in str(error)


def test_earlier_refusals_come_before_the_mothers():
    for change, reason in (
        ({"year": 1999}, REASON.YEAR_BEFORE_2000),
        ({"fiscal_year": True}, REASON.FISCAL_YEAR),
        ({"foreign_work": True}, REASON.FOREIGN_WORK),
    ):
        error = refusal(record(mother(), kind=DECEASED, **change))
        assert error.reason is reason


def test_a_refused_mother_keeps_her_row_and_weight():
    alone = record(mother(), kind=DECEASED)
    beside = record(mother(), survivor_child(), kind=DECEASED)
    outcomes = [
        r.evaluate_ret("alone", 3, lambda: r.apply_ret_year(alone)),
        r.evaluate_ret("beside", 2, lambda: r.apply_ret_year(beside)),
    ]
    assert [o.supported for o in outcomes] == [False, True]
    count = r.count_ret_outcomes(outcomes)
    assert (count.rows, count.unsupported_rows) == (2, 1)
    assert (count.weight, count.unsupported_weight) == (5, 3)
    assert count.unsupported_by_reason == {
        REASON.PARENT_WITHOUT_LISTED_CHILD: (1, 3)
    }


@pytest.mark.parametrize("benefit", [T.CHILD, T.CDB])
@pytest.mark.parametrize("rate", [750, 0])
def test_a_listed_child_supports_the_mother_at_any_rate(benefit, rate):
    case = record(
        mother(), survivor_child(rate=rate, benefit=benefit), kind=DECEASED
    )
    result = r.apply_ret_year(case)
    assert paid(result, "mother") == [750] * 12
    assert paid(result, "child") == [rate] * 12


def test_a_child_paid_elsewhere_beside_a_g_context():
    roles = (("mother", g.Role.MOTHER_FATHER), CHILD_ROLE)
    plain = context(*roles, kind=g.FamilyKind.SURVIVOR)
    case = record(
        mother(),
        survivor_child(rate=0),
        kind=DECEASED,
        family_months={1: plain},
    )
    with pytest.raises(g.InvalidFamilyInput, match="does not match RET"):
        r.apply_ret_year(case)
    own_family, listed = plain.beneficiaries
    listed = dataclasses.replace(
        listed, conditions={g.BeneficiaryCondition.ENTITLED_ON_ANOTHER_RECORD}
    )
    declared = dataclasses.replace(plain, beneficiaries=(own_family, listed))
    case = dataclasses.replace(case, family_months={1: declared})
    outcome = r.evaluate_ret("case", 3, lambda: r.apply_ret_year(case))
    assert outcome.unsupported.reason is (
        g.UnsupportedReason.COMBINED_FAMILY_MAXIMUM
    )
    assert r.count_ret_outcomes([outcome]).unsupported_weight == 3


def test_the_child_must_be_listed_in_each_of_the_mothers_months():
    error = refusal(
        record(mother(), survivor_child(JANUARY_TO_MAY), kind=DECEASED)
    )
    assert error.reason is REASON.PARENT_WITHOUT_LISTED_CHILD
    assert "month 6 lists none" in str(error)
    result = r.apply_ret_year(
        record(
            mother(),
            survivor_child(JANUARY_TO_MAY),
            survivor_child(JUNE_ON, key="second"),
            kind=DECEASED,
        )
    )
    assert paid(result, "mother") == [750] * 12


def test_a_mother_in_december_alone_needs_the_child_then():
    error = refusal(
        record(mother([12]), survivor_child(range(1, 12)), kind=DECEASED)
    )
    assert error.reason is REASON.PARENT_WITHOUT_LISTED_CHILD
    assert "month 12 lists none" in str(error)


def test_another_parent_or_widow_is_no_child():
    for other in (
        mother(key="other"),
        person("other", (T.WIDOW, MONTHS, 1000)),
    ):
        error = refusal(record(mother(), other, kind=DECEASED))
        assert error.reason is REASON.PARENT_WITHOUT_LISTED_CHILD
        assert error.beneficiary_id == "mother"


def test_a_deemed_parent_needs_no_child_on_this_record():
    result = r.apply_ret_year(record(nh(), deemed(T.MOTHER_FATHER, 750)))
    assert paid(result, "deemed") == [750] * 12


def test_a_deemed_parent_needs_a_child_once_the_worker_dies():
    """Paid on an earlier record to May, then as this worker's widow."""
    parent = person(
        "parent",
        (T.MOTHER_FATHER, MONTHS, 750),
        **DEEMED,
        deemed_months=JANUARY_TO_MAY,
    )
    worker_ = nh(JANUARY_TO_MAY, death_month=6)
    error = refusal(record(worker_, parent))
    assert error.reason is REASON.PARENT_WITHOUT_LISTED_CHILD
    assert error.beneficiary_id == "parent"
    assert "month 6 lists none" in str(error)
    result = r.apply_ret_year(record(worker_, parent, survivor_child(JUNE_ON)))
    assert paid(result, "parent") == [750] * 12


@pytest.mark.parametrize("benefit", [T.CHILD, T.CDB])
def test_a_mothers_refusal_comes_before_a_deemed_childs(benefit):
    # The worker dies in June. An ordinary child who is deemed has a refusal
    # of their own, and the mother's comes first.
    facts = {"deemed_child_age_18_months": JANUARY_TO_MAY}
    if benefit is T.CDB:
        facts = {}
    error = refusal(
        record(
            nh(JANUARY_TO_MAY, death_month=6),
            deemed(benefit, months=JANUARY_TO_MAY, **facts),
            mother(JUNE_ON),
        )
    )
    assert error.reason is REASON.PARENT_WITHOUT_LISTED_CHILD
    assert error.beneficiary_id == "mother"


# A deemed recipient and this family's maximum.


@pytest.mark.parametrize(
    "benefit,rate", [(T.CDB, 500), (T.MOTHER_FATHER, 750)]
)
def test_a_g_context_names_everybody_but_the_deemed(benefit, rate):
    people = (nh(), child(), deemed(benefit, rate))
    result = r.apply_ret_year(
        record(*people, family_months={1: context(CHILD_ROLE)})
    )
    # The child's $500 fits under the maximum, which doesn't count the
    # deemed benefit. The record that pays that benefit has its own.
    assert paid(result, "child") == [500] * 12
    assert paid(result, "deemed") == [rate] * 12
    named = context(CHILD_ROLE, ("deemed", g.Role.CHILD))
    for wrong in (named, context(("deemed", g.Role.CHILD)), context()):
        with pytest.raises(g.InvalidFamilyInput, match="except a deemed one"):
            record(*people, family_months={1: wrong})


@pytest.mark.parametrize("with_context", [False, True])
def test_the_workers_excess_still_reaches_a_deemed_benefit(with_context):
    contexts = {}
    if with_context:
        contexts = {m: context(CHILD_ROLE) for m in (1, 2, 3)}
    result = r.apply_ret_year(
        record(nh(**excess(3000)), child(), deemed(), family_months=contexts)
    )
    # January takes 1,000 + 500 + 500 = 2,000. February takes the other
    # 1,000 and leaves 1,000, shared 1,000:500:500 (20 CFR 404.439).
    assert paid(result, "nh")[:3] == [0, 500, 1000]
    assert paid(result, "child")[:3] == [0, 250, 500]
    assert paid(result, "deemed")[:3] == [0, 250, 500]
    assert worker(result).charged == 3000


def test_a_deemed_recipient_can_be_the_only_auxiliary():
    result = r.apply_ret_year(
        record(nh(), deemed(), family_months={1: context()})
    )
    assert paid(result, "deemed") == [500] * 12


def test_a_deemed_persons_own_record_needs_the_flag():
    """No context names her, so only the flag can say she has a RIB too."""

    def case(flag):
        parent = deemed(
            T.MOTHER_FATHER, 750, **excess(1000), two_record_entitlement=flag
        )
        contexts = {1: context(CHILD_ROLE)}
        return record(nh(), child(), parent, family_months=contexts)

    error = refusal(case(True))
    assert error.reason is REASON.TWO_RECORD_EARNINGS
    assert error.beneficiary_id == "deemed"
    for flag in (None, False):
        result = r.apply_ret_year(case(flag))
        assert paid(result, "deemed")[:3] == [0, 500, 750]


def test_an_own_benefit_held_only_in_deemed_months():
    """A disabled child on a third record, then the worker's own wife.

    To May she has $100 of her own DIB and $400 of a $500 CDB. She recovers in
    March, and both run through May, the second month after (404.316(b)(3),
    .352(b)(2)). From June she and the child share $500.
    """

    def case(flag, wages=0, own=None):
        # An own $100 from June leaves her 150 of the 250, and the child
        # takes the $100 (402(k)(3)(A); the maximum is still $500).
        hers, childs = (250, 250) if own is None else (150, 350)
        wife = person(
            "wife",
            (T.CDB, JANUARY_TO_MAY, 400, 500),
            (T.SPOUSE, JUNE_ON, hers, 500),
            **DEEMED,
            deemed_months=JANUARY_TO_MAY,
            two_record_entitlement=flag,
            **(excess(wages) if wages else {}),
        )
        young = person(
            "child",
            (T.CHILD, JANUARY_TO_MAY, 500),
            (T.CHILD, JUNE_ON, childs, 500),
        )
        june = context(CHILD_ROLE, ("wife", g.Role.SPOUSE_CHILD_IN_CARE))
        if own is not None:
            listed, wife_ = june.beneficiaries
            wife_ = dataclasses.replace(wife_, own_benefit=own)
            june = dataclasses.replace(june, beneficiaries=(listed, wife_))
        return record(
            nh(),
            young,
            wife,
            family_maximum_binding_months=JUNE_ON,
            family_months=dict.fromkeys(JUNE_ON, june),
        )

    for flag in (None, False, True):
        result = r.apply_ret_year(case(flag))
        assert paid(result, "wife") == year(400, 250)
        assert paid(result, "child") == year(500, 250)
    # Two records with excess earnings are refused, and the row stays. Unset,
    # nobody has told RET. No excess is charged to a disabled child's month
    # (404.435(a)(5)), so June takes the $100 and pays her 150 and the child
    # 350.
    result = r.apply_ret_year(case(None, wages=100))
    assert (paid(result, "wife")[5], paid(result, "child")[5]) == (150, 350)
    error = refusal(case(True, wages=100))
    assert error.reason is REASON.TWO_RECORD_EARNINGS
    assert error.beneficiary_id == "wife"
    # Only a context can show that False is wrong.
    dib = g.OwnBenefit(g.OwnBenefitKind.DISABILITY, 100)
    with pytest.raises(g.InvalidFamilyInput, match="two-record entitlement"):
        case(False, own=dib)
    assert refusal(case(None, wages=100, own=dib)).reason is (
        REASON.TWO_RECORD_EARNINGS
    )


@pytest.mark.parametrize("others", [(), (deemed(),)])
def test_true_without_a_deemed_month_still_contradicts_the_contexts(others):
    """Somebody else's deemed months don't excuse the child's flag."""
    case = record(
        nh(), child(), *others, family_months={1: context(CHILD_ROLE)}
    )
    worker_, listed, *rest = case.beneficiaries
    listed = dataclasses.replace(listed, two_record_entitlement=True)
    with pytest.raises(g.InvalidFamilyInput, match="two-record entitlement"):
        dataclasses.replace(case, beneficiaries=(worker_, listed, *rest))


def two_children(**kwargs):
    return child(250, key="c1", **kwargs), child(250, key="c2")


TWO_CHILDREN = (("c1", g.Role.CHILD), ("c2", g.Role.CHILD))


@pytest.mark.parametrize("with_context", [False, True])
def test_a_deemed_parents_deduction_frees_nothing_for_the_children(
    with_context,
):
    contexts = {}
    if with_context:
        contexts = {m: context(*TWO_CHILDREN) for m in MONTHS}
    result = r.apply_ret_year(
        record(
            nh(),
            *two_children(),
            deemed(T.MOTHER_FATHER, 750, **excess(1000)),
            family_maximum_binding_months=MONTHS,
            family_months=contexts,
        )
    )
    # Her $1,000 takes January's 750 and 250 of February's.
    assert paid(result, "deemed")[:3] == [0, 500, 750]
    for key in ("c1", "c2"):
        assert paid(result, key) == [250] * 12


def test_a_childs_deduction_goes_to_the_other_child_and_not_the_deemed():
    people = (
        nh(),
        *two_children(**excess(250)),
        deemed(T.MOTHER_FATHER, 750),
    )
    result = r.apply_ret_year(
        record(
            *people,
            family_maximum_binding_months=MONTHS,
            family_months={1: context(*TWO_CHILDREN)},
        )
    )
    # January's full deduction comes before the reduction for the maximum
    # (Act 203(a)(4)), so the other child has the family's whole $500.
    assert paid(result, "c1")[:2] == [0, 250]
    assert paid(result, "c2")[:2] == [500, 250]
    assert paid(result, "deemed") == [750] * 12
    error = refusal(record(*people, family_maximum_binding_months=MONTHS))
    assert error.reason is REASON.FAMILY_CONTEXT_REQUIRED


def test_the_workers_partial_month_beside_a_childs_own_excess():
    result = r.apply_ret_year(
        record(
            nh(**excess(1700)),
            *two_children(**excess(40)),
            deemed(T.MOTHER_FATHER, 750),
            family_maximum_binding_months=MONTHS,
            # The provisional run withholds all of January, and the child's
            # own excess then takes February.
            family_months=dict.fromkeys((1, 2), context(*TWO_CHILDREN)),
        )
    )
    # January's 1,000 + 250 + 250 + 750 = 2,250 less 1,700 leaves 550, shared
    # 1,000:500:500:750 as 200, 100, 100 and 150 (20 CFR 404.439). The first
    # child's own $40 then goes to the other child and to nobody else.
    january = [paid(result, k)[0] for k in ("nh", "c1", "c2", "deemed")]
    assert january == [200, 60, 140, 150]


def test_a_deemed_recipient_is_nobody_who_could_gain():
    # A worker declared at zero leaves the deemed parent as the only other
    # person paid. She can't gain, so no G context is needed.
    result = r.apply_ret_year(
        record(
            person("nh", (T.RIB, MONTHS, 0)),
            child(250, **excess(250)),
            deemed(T.MOTHER_FATHER, 750),
            family_maximum_binding_months=MONTHS,
        )
    )
    assert paid(result, "child")[:2] == [0, 250]
    assert paid(result, "deemed") == [750] * 12


def test_a_person_deemed_for_part_of_the_year():
    """A mother on a third record, then the worker's own wife from June."""

    def case(
        june_role=g.Role.SPOUSE_CHILD_IN_CARE, january=(), wages=0, june=250
    ):
        wife = person(
            "wife",
            (T.MOTHER_FATHER, JANUARY_TO_MAY, 750),
            (T.SPOUSE, JUNE_ON, june, 500),
            **DEEMED,
            deemed_months=JANUARY_TO_MAY,
            **(excess(wages) if wages else {}),
        )
        joint = [CHILD_ROLE] + ([("wife", june_role)] if june_role else [])
        before = context(CHILD_ROLE, *january)
        contexts = dict.fromkeys(JANUARY_TO_MAY, before)
        contexts |= dict.fromkeys(JUNE_ON, context(*joint))
        own_child = person(
            "child",
            (T.CHILD, JANUARY_TO_MAY, 500),
            (T.CHILD, JUNE_ON, 250, 500),
        )
        return record(
            nh(),
            own_child,
            wife,
            family_maximum_binding_months=JUNE_ON,
            family_months=contexts,
        )

    result = r.apply_ret_year(case())
    assert paid(result, "child") == year(500, 250)
    assert paid(result, "wife") == year(750, 250)
    with pytest.raises(g.InvalidFamilyInput, match="except a deemed one"):
        case(june_role=None)
    with pytest.raises(g.InvalidFamilyInput, match="except a deemed one"):
        case(january=(("wife", g.Role.SPOUSE_CHILD_IN_CARE),))
    with pytest.raises(g.InvalidFamilyInput, match="does not match RET"):
        r.apply_ret_year(case(june=240))
    # Her excess of 5 x 750 + 250 = 4,000 takes January to June. Only June's
    # deduction is this family's, so only June's gives the child her share.
    result = r.apply_ret_year(case(wages=4000))
    assert paid(result, "wife") == [0] * 6 + [250] * 6
    assert paid(result, "child") == [500] * 6 + [250] * 6
    # The payments made before the year's final figures say the same.
    june = result.for_beneficiary("child")[5]
    assert (june.payment, june.provisional_payment) == (500, 500)
    assert result.reconciliation["child"] == 0


# A worker who moves from DIB to RIB.


def dib_then_rib(rib=800, dib=1000, **kwargs):
    # A RIB 36 months early loses 36 x 5/9 of 1% = 20% (Act 202(q)(1)).
    return person(
        "nh",
        (T.DIB, JANUARY_TO_MAY, dib, 1000),
        (T.RIB, JUNE_ON, rib, 1000),
        **kwargs,
    )


def dib_month(*roles):
    return context(*roles or (CHILD_ROLE,), kind=g.FamilyKind.DISABILITY)


def rib_month(*roles, reduction_months=36):
    own = g.OwnBenefit(
        g.OwnBenefitKind.OLD_AGE, 1000, reduction_months=reduction_months
    )
    return context(*roles or (CHILD_ROLE,), worker=own)


@pytest.mark.parametrize("kind", LIVING)
def test_each_months_context_follows_the_workers_benefit(kind):
    both = {1: dib_month(), 6: rib_month()}
    result = r.apply_ret_year(
        record(dib_then_rib(), child(), kind=kind, family_months=both)
    )
    assert paid(result, "nh") == year(1000, 800)
    assert paid(result, "child") == [500] * 12
    for wrong in ({1: rib_month()}, {5: rib_month()}, {6: dib_month()}):
        with pytest.raises(g.InvalidFamilyInput, match="does not fit the NH"):
            record(dib_then_rib(), child(), kind=kind, family_months=wrong)
    # Each context also checks the worker's rate that month.
    for own in (dib_then_rib(dib=900), dib_then_rib(rib=1000)):
        with pytest.raises(g.InvalidFamilyInput, match="does not match RET"):
            r.apply_ret_year(
                record(own, child(), kind=kind, family_months=both)
            )


@pytest.mark.parametrize("kind", LIVING)
def test_an_unentitled_workers_month_takes_a_retirement_context(kind):
    roles = (("divorced", g.Role.DIVORCED_SPOUSE),)
    own = T.RIB if kind is r.RecordKind.RETIREMENT else T.DIB
    case = record(
        dataclasses.replace(nh(()), benefit_types=(own,) * 12),
        child(
            key="divorced",
            benefit=T.DIVORCED_SPOUSE,
            divorced_months=MONTHS,
        ),
        kind=kind,
        family_months={
            1: context(
                *roles,
                worker=None,
                conditions={g.RecordCondition.WORKER_NOT_ENTITLED},
            )
        },
    )
    assert paid(r.apply_ret_year(case), "divorced") == [500] * 12
    with pytest.raises(g.InvalidFamilyInput, match="does not fit the NH"):
        dataclasses.replace(case, family_months={1: dib_month(*roles)})


@pytest.mark.parametrize("kind", LIVING)
def test_a_deemed_benefit_starts_with_the_workers_rib(kind):
    result = r.apply_ret_year(
        record(
            dib_then_rib(),
            child(),
            deemed(T.MOTHER_FATHER, 750, JUNE_ON),
            kind=kind,
            family_months={1: dib_month(), 6: rib_month()},
        )
    )
    assert paid(result, "deemed") == year(0, 750)
    with pytest.raises(g.InvalidFamilyInput, match="NH's RIB entitlement"):
        record(
            dib_then_rib(),
            deemed(T.MOTHER_FATHER, 750, range(5, 13)),
            kind=kind,
        )


def test_a_deemed_benefit_needs_a_living_worker_and_another_person():
    match = "living NH other than the deemed person"
    with pytest.raises(g.InvalidFamilyInput, match=match):
        record(deemed(), kind=DECEASED)
    with pytest.raises(g.InvalidFamilyInput, match=match):
        record(deemed(key="nh"))


@pytest.mark.parametrize("kind", LIVING)
@pytest.mark.parametrize("with_context", [False, True])
def test_the_workers_excess_skips_the_dib_months(kind, with_context):
    contexts = {}
    if with_context:
        contexts = dict.fromkeys(JANUARY_TO_MAY, dib_month())
        contexts |= dict.fromkeys(JUNE_ON, rib_month())
    result = r.apply_ret_year(
        record(
            dib_then_rib(**excess(2000)),
            child(),
            kind=kind,
            family_months=contexts,
        )
    )
    # June takes 800 + 500 = 1,300. July takes the other 700 and leaves 600,
    # shared 1,000:500 by original benefit.
    assert paid(result, "nh") == [1000] * 5 + [0, 400] + [800] * 5
    assert paid(result, "child") == [500] * 5 + [0, 200] + [500] * 5


def test_a_rib_from_full_retirement_age_is_never_charged():
    # DIB becomes a RIB in June, the month of full retirement age. January's
    # wages of 65,160 + 3 x 1,000 give $1,000 of excess at the higher limit.
    result = r.apply_ret_year(
        record(
            dib_then_rib(1000, earnings=earnings(68160), fra_month=6), child()
        )
    )
    assert paid(result, "nh") == [1000] * 12
    assert paid(result, "child") == [500] * 12
    assert (worker(result).charged, worker(result).uncharged) == (0, 1000)


def test_a_reduced_rib_before_the_dib_is_charged():
    """A reduced RIB, then a DIB in July, then a RIB again in October.

    The worker reaches full retirement age in October. The three monthly rates
    are given, and RET doesn't check them without a G context. DIB months are
    exempt, and the RIB months before them aren't (RS 02501.021B.5.a).
    """
    own = person(
        "nh",
        (T.RIB, range(1, 7), 1710, 1800),
        (T.DIB, range(7, 10), 1740, 1800),
        (T.RIB, range(10, 13), 1750, 1800),
        fra_month=10,
        earnings=earnings(68160),
    )
    result = r.apply_ret_year(record(own))
    # 68,160 - 65,160 = 3,000, and a third of it is charged to January.
    assert paid(result, "nh") == ([710] + [1710] * 5 + [1740] * 3 + [1750] * 3)
    assert (worker(result).charged, worker(result).uncharged) == (1000, 0)


def test_the_workers_excess_ends_with_the_entitlement():
    """The worker dies in June, and the child's survivor benefit is $750."""
    young = person(
        "child", (T.CHILD, JANUARY_TO_MAY, 500), (T.CHILD, JUNE_ON, 750)
    )
    result = r.apply_ret_year(
        record(nh(JANUARY_TO_MAY, death_month=6, **excess(10000)), young)
    )
    # Five months at 1,000 + 500 take 7,500. The other 2,500 is never charged.
    assert paid(result, "nh") == [0] * 12
    assert paid(result, "child") == year(0, 750)
    assert (worker(result).charged, worker(result).uncharged) == (7500, 2500)
