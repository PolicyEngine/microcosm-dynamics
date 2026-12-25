"""Retirement accounts valued for SSI, on invented people only.

The $4,000 balance is from the example in SSA's manual, SI 01120.210 F.
Every other amount, age and fact is invented.
"""

import itertools
from dataclasses import fields, replace

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.income_resources.retirement_resources import (
    PeriodicPaymentStatus,
)
from populace_dynamics.income_resources.ssi.account_values import (
    AccountFacts,
    AccountRefusal,
    value_account,
    value_case,
)
from populace_dynamics.income_resources.ssi.records import RetirementAccount
from populace_dynamics.income_resources.ssi.runner import prepare

from .ssi_invented import invented_case

NOT_ELIGIBLE = PeriodicPaymentStatus.NOT_ELIGIBLE
UNRESOLVED = PeriodicPaymentStatus.ELIGIBLE_ELECTION_UNRESOLVED
RECEIVING = PeriodicPaymentStatus.RECEIVING
DENIED = PeriodicPaymentStatus.DENIED
MISSING = object()


def an_account(balance, **changes):
    """An account that its owner can take out at once, without penalty."""
    return replace(
        RetirementAccount(balance, True, False, False, 0, 0), **changes
    )


def the_facts(withdrawable, status=NOT_ELIGIBLE, separated=False):
    return AccountFacts(withdrawable, status, separated)


def with_accounts(case, *accounts, position=0):
    people = list(case.household.people)
    people[position] = replace(people[position], retirement_accounts=accounts)
    household = replace(case.household, people=tuple(people))
    return replace(case, household=household)


def owner(**inputs):
    return invented_case(**inputs).household.people[0]


def refusal_of(person, account, facts):
    value = value_account(person, account, facts)
    assert value.countable_value is None
    assert value.reason is None
    assert value.detail
    return value.refusal


def test_plan_penalty_is_deducted_and_ordinary_taxes_are_not():
    account = an_account(4_000, withdrawal_penalty=200, taxes=600)
    case = with_accounts(
        invented_case(age=65, bank_account_assets=500), account
    )
    valued = value_case(case, {"INVENTED_P": [the_facts(4_000)]})
    assert valued.refusal is None
    (value,) = valued.accounts
    assert value.countable_value == 3_800
    assert value.reason == "available_lump_sum"
    assert value.refusal is None
    person = valued.case.household.people[0]
    assert person.inputs["bank_account_assets"] == 4_300
    assert person.retirement_accounts == ()
    by_hand = invented_case(age=65, bank_account_assets=4_300)
    assert prepare(valued.case) == prepare(by_hand)


@pytest.mark.parametrize(
    "bank",
    [-500, None, MISSING, True, float("nan"), float("inf"), "500", 10**400],
)
def test_invalid_bank_assets_are_not_hidden_by_a_value(bank):
    person = owner(age=65, bank_account_assets=bank)
    if bank is MISSING:
        inputs = dict(person.inputs)
        del inputs["bank_account_assets"]
        person = replace(person, inputs=inputs)
    account = an_account(4_000, withdrawal_penalty=200)
    assert (
        refusal_of(person, account, the_facts(4_000))
        == AccountRefusal.BANK_ASSETS_INVALID
    )


def test_invalid_bank_assets_are_refused_beside_an_account_worth_nothing():
    account = an_account(4_000, lump_sum_access=False)
    person = owner(age=65, bank_account_assets=-500)
    assert (
        refusal_of(person, account, the_facts(0))
        == AccountRefusal.BANK_ASSETS_INVALID
    )


@pytest.mark.parametrize(
    ("age", "expected"),
    [
        (64, AccountRefusal.OWNER_UNDER_65),
        (64.99, AccountRefusal.OWNER_UNDER_65),
        (0, AccountRefusal.OWNER_UNDER_65),
        (65, None),
        (np.int64(65), None),
        (120, None),
        # The runner accepts ages to 125, the rule only to 120.
        (121, AccountRefusal.ACCOUNT_INPUT_INVALID),
        (126, AccountRefusal.OWNER_AGE_UNKNOWN),
        (-1, AccountRefusal.OWNER_AGE_UNKNOWN),
        (None, AccountRefusal.OWNER_AGE_UNKNOWN),
        (True, AccountRefusal.OWNER_AGE_UNKNOWN),
        (float("nan"), AccountRefusal.OWNER_AGE_UNKNOWN),
        (float("inf"), AccountRefusal.OWNER_AGE_UNKNOWN),
        ("70", AccountRefusal.OWNER_AGE_UNKNOWN),
    ],
)
def test_owner_age_decides_before_the_account(age, expected):
    value = value_account(owner(age=age), an_account(4_000), the_facts(4_000))
    assert value.refusal == expected
    assert value.countable_value == (4_000 if expected is None else None)


def test_only_what_can_be_withdrawn_now_counts():
    accounts = (
        an_account(10_000, withdrawal_penalty=100),
        an_account(5_000, employment_exit_required=True),
        an_account(7_000, lump_sum_access=False),
    )
    facts = {"INVENTED_P": [the_facts(1_000), the_facts(5_000), the_facts(0)]}
    case = with_accounts(
        invented_case(age=68, bank_account_assets=600), *accounts
    )
    valued = value_case(case, facts)
    assert [value.countable_value for value in valued.accounts] == [900, 0, 0]
    assert [value.reason for value in valued.accounts] == [
        "available_lump_sum",
        "requires_termination_of_current_employment",
        "no_current_lump_sum_access",
    ]
    by_hand = invented_case(age=68, bank_account_assets=1_500)
    assert prepare(valued.case) == prepare(by_hand)


def test_all_counted_accounts_of_one_owner_reach_the_bank():
    accounts = (an_account(900), an_account(40), an_account(3))
    facts = {"INVENTED_P": [the_facts(900), the_facts(40), the_facts(3)]}
    case = with_accounts(invented_case(bank_account_assets=5_000), *accounts)
    (person,) = value_case(case, facts).case.household.people
    assert person.inputs["bank_account_assets"] == 5_943


def test_a_value_keeps_its_cents():
    account = an_account(4_000, withdrawal_penalty=100.5)
    value = value_account(owner(), account, the_facts(1_000.75))
    assert value.countable_value == 900.25


@pytest.mark.parametrize("status", [RECEIVING, DENIED])
def test_a_settled_periodic_benefit_leaves_the_lump_sum_counted(status):
    account = an_account(1_500, periodic_payment_eligible=status == RECEIVING)
    value = value_account(owner(age=72), account, the_facts(1_500, status))
    assert value.countable_value == 1_500


@pytest.mark.parametrize("access", [True, False])
def test_an_unresolved_election_is_refused_with_or_without_access(access):
    account = an_account(
        1_500, lump_sum_access=access, periodic_payment_eligible=True
    )
    facts = the_facts(1_500 if access else 0, UNRESOLVED)
    assert (
        refusal_of(owner(age=72), account, facts)
        == AccountRefusal.PERIODIC_BENEFIT_NOT_SETTLED
    )


def test_withdrawals_beside_a_counted_account_are_refused():
    person = owner(age=72, retirement_distributions=1_200)
    assert (
        refusal_of(person, an_account(1_500), the_facts(1_500))
        == AccountRefusal.WITHDRAWAL_READING_OPEN
    )
    # An account worth nothing raises no question about the withdrawals.
    locked = an_account(1_500, lump_sum_access=False)
    assert value_account(person, locked, the_facts(0)).countable_value == 0


@pytest.mark.parametrize("distributions", [None, float("nan"), "1200"])
def test_the_runner_refuses_invalid_withdrawals_itself(distributions):
    case = with_accounts(
        invented_case(age=72, retirement_distributions=distributions),
        an_account(1_500),
    )
    valued = value_case(case, {"INVENTED_P": [the_facts(1_500)]})
    assert valued.refusal is None
    with pytest.raises(ValueError, match="retirement_distributions"):
        prepare(valued.case)


def expected_by_the_words(status, access, job_exit, separated):
    """The manual's words as this file reads them, without the rule."""
    if status == UNRESOLVED:
        return "refused"
    if job_exit and not separated:
        return 0
    return 2_900 if access else 0


@pytest.mark.parametrize(
    ("status", "access", "job_exit", "separated"),
    list(
        itertools.product(
            PeriodicPaymentStatus, *itertools.repeat([True, False], 3)
        )
    ),
)
def test_every_combination_of_facts(status, access, job_exit, separated):
    account = RetirementAccount(
        balance=5_000,
        lump_sum_access=access,
        periodic_payment_eligible=status in (RECEIVING, UNRESOLVED),
        employment_exit_required=job_exit,
        withdrawal_penalty=100,
        taxes=0,
    )
    facts = the_facts(3_000 if access else 0, status, separated)
    value = value_account(owner(age=70), account, facts)
    expected = expected_by_the_words(status, access, job_exit, separated)
    if expected == "refused":
        assert value.refusal == AccountRefusal.PERIODIC_BENEFIT_NOT_SETTLED
        assert value.countable_value is None
    else:
        assert value.refusal is None
        assert value.countable_value == expected


@pytest.mark.parametrize("unknown", [None, float("nan"), pd.NA])
@pytest.mark.parametrize(
    "name",
    [
        field.name
        for record in (RetirementAccount, AccountFacts)
        for field in fields(record)
    ],
)
def test_each_unknown_fact_is_named(name, unknown):
    account, facts = an_account(4_000), the_facts(4_000)
    if hasattr(account, name):
        account = replace(account, **{name: unknown})
    else:
        facts = replace(facts, **{name: unknown})
    value = value_account(owner(), account, facts)
    assert value.refusal == AccountRefusal.ACCOUNT_FACT_UNKNOWN
    assert value.countable_value is None
    assert value.detail.split(": ")[1] == name


def test_all_unknown_facts_are_named_together():
    account = an_account(None, taxes=float("nan"))
    value = value_account(owner(), account, AccountFacts(None, None, False))
    assert value.detail.split(": ")[1] == (
        "balance, taxes, withdrawable, periodic_status"
    )


@pytest.mark.parametrize("status", PeriodicPaymentStatus)
@pytest.mark.parametrize("eligible", [True, False, "yes"])
def test_the_two_periodic_facts_have_to_agree(status, eligible):
    account = an_account(4_000, periodic_payment_eligible=eligible)
    value = value_account(owner(), account, the_facts(4_000, status))
    agree = eligible is (status in (RECEIVING, UNRESOLVED))
    assert (value.refusal == AccountRefusal.ACCOUNT_FACTS_CONFLICT) is (
        not agree
    )


def test_money_cannot_be_withdrawable_without_access():
    account = an_account(4_000, lump_sum_access=False)
    assert (
        refusal_of(owner(), account, the_facts(1))
        == AccountRefusal.ACCOUNT_FACTS_CONFLICT
    )


@pytest.mark.parametrize("count", [0, 1, 3])
def test_a_wrong_number_of_facts_refuses_all_of_the_owners_accounts(count):
    case = with_accounts(invented_case(), an_account(4_000), an_account(50))
    valued = value_case(case, {"INVENTED_P": [the_facts(50)] * count})
    assert valued.case is None
    assert valued.refusal.condition == "ACCOUNT_FACTS_CONFLICT"
    assert [value.refusal for value in valued.accounts] == [
        AccountRefusal.ACCOUNT_FACTS_CONFLICT
    ] * 2


def test_an_unknown_fact_comes_before_a_wrong_number_of_facts():
    case = with_accounts(invented_case(), an_account(None), an_account(50))
    valued = value_case(case, {"INVENTED_P": [the_facts(50)]})
    assert valued.refusal.condition == "ACCOUNT_FACT_UNKNOWN"
    assert [value.refusal for value in valued.accounts] == [
        AccountRefusal.ACCOUNT_FACT_UNKNOWN,
        AccountRefusal.ACCOUNT_FACTS_CONFLICT,
    ]


def test_facts_about_an_account_that_is_not_there_refuse_the_case():
    valued = value_case(invented_case(), {"INVENTED_P": [the_facts(4_000)]})
    assert valued.case is None
    assert valued.refusal.condition == "ACCOUNT_FACTS_CONFLICT"
    assert valued.accounts == ()


@pytest.mark.parametrize(
    ("account", "facts"),
    [
        (an_account(4_000), the_facts(4_001)),
        (an_account(4_000), the_facts(-1)),
        (an_account(-1), the_facts(0)),
        (an_account(4_000, withdrawal_penalty=-1), the_facts(4_000)),
        (an_account(4_000, taxes=-1), the_facts(4_000)),
        (an_account(4_000), the_facts(float("inf"))),
        (an_account(4_000), the_facts("4000")),
        (an_account(4_000), the_facts(True)),
        (an_account(4_000, lump_sum_access=1), the_facts(4_000)),
        (an_account(4_000), the_facts(4_000, separated="no")),
        (an_account(4_000), the_facts(4_000, "sometimes")),
    ],
)
def test_what_the_rule_refuses_is_refused_by_name(account, facts):
    assert (
        refusal_of(owner(), account, facts)
        == AccountRefusal.ACCOUNT_INPUT_INVALID
    )


def test_numpy_facts_count_like_plain_ones():
    account = RetirementAccount(
        np.int64(4_000),
        np.bool_(True),
        np.bool_(False),
        np.bool_(False),
        np.float32(200),
        np.float64(600),
    )
    facts = AccountFacts(np.float64(4_000), NOT_ELIGIBLE, np.bool_(False))
    person = owner(
        age=np.int64(70),
        bank_account_assets=np.float64(500),
        retirement_distributions=np.int64(0),
    )
    value = value_account(person, account, facts)
    assert value.countable_value == 3_800
    assert type(value.countable_value) is float


def test_refusals_come_in_the_stated_order():
    """Each step repairs the first fault and leaves all later ones."""
    account = RetirementAccount(4_000, True, False, False, -1, None)
    facts = AccountFacts(4_000, UNRESOLVED, False)
    inputs = {
        "age": None,
        "bank_account_assets": -500,
        "retirement_distributions": 1_200,
    }
    seen = [refusal_of(owner(**inputs), account, facts)]
    for repair in (
        {"age": 64},
        {"age": 65},
        {"taxes": 0},
        {"periodic_payment_eligible": True},
        {"periodic_payment_eligible": False, "status": NOT_ELIGIBLE},
        {"withdrawal_penalty": 0},
        {"bank_account_assets": 500},
    ):
        for name, value in repair.items():
            if name in inputs:
                inputs[name] = value
            elif name == "status":
                facts = replace(facts, periodic_status=value)
            else:
                account = replace(account, **{name: value})
        seen.append(refusal_of(owner(**inputs), account, facts))
    assert seen == list(AccountRefusal)
    assert [item.value for item in AccountRefusal] == [
        item.name for item in AccountRefusal
    ]


def test_the_first_reason_refuses_the_case_and_all_accounts_are_listed():
    case = with_accounts(
        invented_case("INVENTED_TWO", couple=True),
        an_account(4_000),
        an_account(None),
    )
    case = with_accounts(
        case, an_account(900, lump_sum_access=False), position=1
    )
    valued = value_case(
        case,
        {
            "INVENTED_P": (the_facts(4_000), the_facts(10)),
            "INVENTED_S": (the_facts(900),),
        },
    )
    assert valued.case is None
    assert valued.refusal.case_id == "INVENTED_TWO"
    assert valued.refusal.condition == "ACCOUNT_FACT_UNKNOWN"
    assert type(valued.refusal.condition) is str
    assert valued.refusal.detail == (
        "person 0, account 1: unknown facts: balance"
    )
    assert [value.countable_value for value in valued.accounts] == [
        4_000,
        None,
        None,
    ]
    assert [value.refusal for value in valued.accounts] == [
        None,
        AccountRefusal.ACCOUNT_FACT_UNKNOWN,
        AccountRefusal.ACCOUNT_FACTS_CONFLICT,
    ]


def test_each_owner_keeps_the_value_of_their_own_account():
    case = with_accounts(
        invented_case(couple=True, bank_account_assets=600),
        an_account(300),
        position=1,
    )
    valued = value_case(case, {"INVENTED_S": [the_facts(300)]})
    banks = [
        person.inputs["bank_account_assets"]
        for person in valued.case.household.people
    ]
    assert banks == [600, 300]
    # The case that came in is still as it was.
    assert case.household.people[1].inputs["bank_account_assets"] == 0
    assert len(case.household.people[1].retirement_accounts) == 1


def test_a_sum_beyond_the_largest_float_is_left_to_the_runner():
    case = with_accounts(
        invented_case(bank_account_assets=1.5e308), an_account(1.5e308)
    )
    valued = value_case(case, {"INVENTED_P": [the_facts(1.5e308)]})
    with pytest.raises(ValueError, match="bank_account_assets"):
        prepare(valued.case)


def test_a_case_without_accounts_stays_as_it_is():
    case = invented_case()
    for facts in ({}, {"INVENTED_P": []}):
        valued = value_case(case, facts)
        assert valued.case == case
        assert (valued.refusal, valued.accounts) == (None, ())


def test_records_of_another_type_stop_everything():
    case = with_accounts(invented_case(), an_account(4_000))
    person = case.household.people[0]
    facts = {"INVENTED_P": [the_facts(4_000)]}

    def with_person(changed):
        household = replace(case.household, people=(changed,))
        return replace(case, household=household)

    for wrong_case, wrong_facts in [
        (case, {**facts, "INVENTED_NOBODY": []}),
        (case, [the_facts(4_000)]),
        (case, {"INVENTED_P": the_facts(4_000)}),
        (case, {"INVENTED_P": [4_000]}),
        (None, facts),
        (replace(case, case_id=1), facts),
        (replace(case, household=None), facts),
        (replace(case, household=replace(case.household, people=None)), {}),
        (with_person(None), facts),
        (with_person(replace(person, person_id=1)), {}),
        (with_person(replace(person, inputs=None)), facts),
        (with_person(replace(person, retirement_accounts=None)), facts),
        (with_person(replace(person, retirement_accounts=(4_000,))), facts),
    ]:
        with pytest.raises(ValueError):
            value_case(wrong_case, wrong_facts)
    for person_, account, fact in [
        (None, an_account(4_000), the_facts(4_000)),
        (person, 4_000, the_facts(4_000)),
        (person, an_account(4_000), 4_000),
    ]:
        with pytest.raises(ValueError):
            value_account(person_, account, fact)


def test_drawn_values_stay_within_what_can_be_withdrawn():
    draw = np.random.default_rng(20_261_224)
    counted = 0
    for _ in range(500):
        balance = float(draw.integers(0, 20_000))
        access = bool(draw.random() < 0.8)
        withdrawable = float(np.floor(balance * draw.random()))
        status = [NOT_ELIGIBLE, RECEIVING, DENIED][draw.integers(3)]
        account = RetirementAccount(
            balance,
            access,
            status == RECEIVING,
            bool(draw.random() < 0.3),
            float(draw.integers(0, 2_000)),
            float(draw.integers(0, 2_000)),
        )
        facts = the_facts(
            withdrawable if access else 0.0, status, bool(draw.random() < 0.5)
        )
        person = owner(age=int(draw.integers(65, 100)))
        value = value_account(person, account, facts)
        assert value.refusal is None
        assert 0 <= value.countable_value <= facts.withdrawable
        richer = replace(account, balance=balance + 5_000)
        assert value_account(person, richer, facts) == value
        counted += value.countable_value > 0
    assert 100 < counted < 500
