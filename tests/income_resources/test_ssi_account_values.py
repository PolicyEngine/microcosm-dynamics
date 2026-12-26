"""Retirement accounts valued for SSI, on invented people only.

The $4,000 balance is from the example in SSA's manual, SI 01120.210 F.
Every other amount, age and fact is invented.
"""

import itertools
import json
from dataclasses import fields, replace
from fractions import Fraction

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.income_resources.retirement_resources import (
    PeriodicPaymentStatus,
)
from populace_dynamics.income_resources.ssi.account_values import (
    WITHDRAWAL_RULE,
    AccountFacts,
    AccountRefusal,
    value_account,
    value_case,
)
from populace_dynamics.income_resources.ssi.records import RetirementAccount
from populace_dynamics.income_resources.ssi.runner import prepare
from populace_dynamics.income_resources.ssi.year_overrides import (
    YearOverrides,
)

from .ssi_invented import INVENTED_POLICY, invented_case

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


def the_facts(
    withdrawable, status=NOT_ELIGIBLE, separated=False, withdrawals=0
):
    return AccountFacts(withdrawable, status, separated, withdrawals)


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
    [
        -500,
        None,
        MISSING,
        True,
        float("nan"),
        float("inf"),
        "500",
        10**400,
        np.timedelta64(500, "ns"),
        np.ma.masked,
    ],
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
        # NumPy takes a length of time for an integer.
        (np.timedelta64(70, "ns"), AccountRefusal.OWNER_AGE_UNKNOWN),
        (np.ma.masked, AccountRefusal.OWNER_AGE_UNKNOWN),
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


def test_a_withdrawal_from_a_counted_account_is_no_income():
    """20 CFR 416.1103(c): 4,000 - 200 = 3,800 count, the 1,200 don't."""
    case = with_accounts(
        invented_case(bank_account_assets=500, retirement_distributions=1_200),
        an_account(4_000, withdrawal_penalty=200),
    )
    facts = {"INVENTED_P": [the_facts(4_000, withdrawals=1_200)]}
    valued = value_case(case, facts)
    (value,) = valued.accounts
    assert value.countable_value == 3_800
    assert WITHDRAWAL_RULE == "withdrawal_from_counted_account_is_not_income"
    assert (value.rule, value.not_income) == (WITHDRAWAL_RULE, 1_200)
    by_hand = invented_case(
        bank_account_assets=4_300, retirement_distributions=0
    )
    assert prepare(valued.case) == prepare(by_hand)


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
def test_a_withdrawal_from_an_account_that_does_not_count_stays_income(order):
    """1,200 come from a counted account and 300 from one without access."""
    accounts = (
        an_account(1_500),
        an_account(7_000, lump_sum_access=False),
    )
    facts = (
        the_facts(1_500, withdrawals=1_200),
        the_facts(0, withdrawals=300),
    )
    case = with_accounts(
        invented_case(bank_account_assets=600, retirement_distributions=1_500),
        *(accounts[place] for place in order),
    )
    valued = value_case(
        case, {"INVENTED_P": [facts[place] for place in order]}
    )
    by_hand = invented_case(
        bank_account_assets=2_100, retirement_distributions=300
    )
    assert prepare(valued.case) == prepare(by_hand)
    found = [(value.rule, value.not_income) for value in valued.accounts]
    assert [found[place] for place in order] == [
        (WITHDRAWAL_RULE, 1_200),
        (None, 0),
    ]


def test_a_penalty_above_the_lump_sum_leaves_a_resource_of_0():
    case = with_accounts(
        invented_case(retirement_distributions=60),
        an_account(100, withdrawal_penalty=150),
    )
    valued = value_case(case, {"INVENTED_P": [the_facts(100, withdrawals=60)]})
    (value,) = valued.accounts
    assert (value.countable_value, value.not_income) == (0, 60)
    assert prepare(valued.case) == prepare(invented_case())


def test_without_a_withdrawal_the_rule_touches_nobody():
    value = value_account(owner(), an_account(900), the_facts(900))
    assert (value.rule, value.not_income) == (None, 0)


@pytest.mark.parametrize(
    ("distributions", "withdrawals"),
    [
        (1_200, [0]),
        (1_200, [1_199.99]),
        (1_200, [1_200.01]),
        (1_200, [700, 499]),
        (0, [5]),
        (1_200, []),
        (0.01, []),
    ],
)
def test_withdrawals_without_a_source_are_refused(distributions, withdrawals):
    """The withdrawals of the accounts have to add up to the input."""
    case = with_accounts(
        invented_case(retirement_distributions=distributions),
        *(an_account(4_000) for _ in withdrawals),
    )
    prepare(with_accounts(case))  # The runner would let the money through.
    facts = [the_facts(4_000, withdrawals=amount) for amount in withdrawals]
    valued = value_case(case, {"INVENTED_P": facts})
    assert valued.case is None
    assert valued.refusal.condition == "WITHDRAWALS_NOT_MATCHED"
    assert [value.refusal for value in valued.accounts] == [
        AccountRefusal.WITHDRAWALS_NOT_MATCHED
    ] * len(withdrawals)
    assert [value.not_income for value in valued.accounts] == [None] * len(
        withdrawals
    )


@pytest.mark.parametrize(
    ("distributions", "withdrawals"),
    [
        (0.3, [0.1, 0.2]),
        (0.1 + 0.2, [0.3]),
        (1_200, [1_199.991]),
        (1_200, [1_200.009]),
        (1_200, [600, 600]),
    ],
)
def test_amounts_less_than_a_cent_apart_are_the_same(
    distributions, withdrawals
):
    case = with_accounts(
        invented_case(retirement_distributions=distributions),
        *(an_account(4_000) for _ in withdrawals),
    )
    facts = [the_facts(4_000, withdrawals=amount) for amount in withdrawals]
    (person,) = value_case(case, {"INVENTED_P": facts}).case.household.people
    assert person.inputs["retirement_distributions"] == 0


def test_one_account_cannot_give_more_than_the_owner_received():
    person = owner(retirement_distributions=1_200)
    account = an_account(4_000)
    more = the_facts(4_000, withdrawals=1_201)
    assert (
        refusal_of(person, account, more)
        == AccountRefusal.WITHDRAWALS_NOT_MATCHED
    )
    # The rest may come from an account that this function can't see.
    less = the_facts(4_000, withdrawals=700)
    assert value_account(person, account, less).not_income == 700


def test_withdrawals_belong_to_their_own_owner():
    """His 1,200 don't explain her 1,200."""
    case = invented_case(couple=True, retirement_distributions=1_200)
    case = with_accounts(case, an_account(4_000), position=1)
    facts = {"INVENTED_S": [the_facts(4_000, withdrawals=1_200)]}
    valued = value_case(case, facts)
    assert valued.refusal.condition == "WITHDRAWALS_NOT_MATCHED"
    assert valued.refusal.inputs == ("retirement_distributions",)
    assert valued.accounts[0].refusal == AccountRefusal.WITHDRAWALS_NOT_MATCHED


def test_the_runner_refuses_younger_people_itself():
    case = invented_case(age=64, retirement_distributions=1_200)
    valued = value_case(case, {})
    assert valued.refusal is None
    with pytest.raises(ValueError, match="RULES_ENGINE_GAP"):
        prepare(valued.case)


@pytest.mark.parametrize(
    ("account", "facts"),
    [
        # Only leaving the job frees this money, and the owner still works.
        (
            an_account(4_000, employment_exit_required=True),
            the_facts(4_000, withdrawals=5),
        ),
        # Otherwise 4,000 would neither count nor be income.
        (an_account(5_000), the_facts(1_000, withdrawals=5_000)),
        (an_account(5_000), the_facts(0, withdrawals=5)),
        (an_account(5_000), the_facts(5, withdrawals=5.01)),
    ],
)
def test_withdrawals_that_the_account_could_not_give_conflict(account, facts):
    person = owner(retirement_distributions=facts.withdrawals)
    assert (
        refusal_of(person, account, facts)
        == AccountRefusal.ACCOUNT_FACTS_CONFLICT
    )


def test_all_of_an_account_may_be_withdrawn():
    person = owner(retirement_distributions=5_000)
    account = an_account(5_000, employment_exit_required=True)
    facts = the_facts(5_000, separated=True, withdrawals=5_000)
    value = value_account(person, account, facts)
    assert (value.countable_value, value.not_income) == (5_000, 5_000)


@pytest.mark.parametrize("distributions", [None, float("nan"), "1200"])
def test_the_runner_refuses_invalid_withdrawals_itself(distributions):
    case = with_accounts(
        invented_case(age=72, retirement_distributions=distributions),
        an_account(1_500),
    )
    facts = {"INVENTED_P": [the_facts(1_500, withdrawals=1_200)]}
    valued = value_case(case, facts)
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


@pytest.mark.parametrize("unknown", [None, float("nan"), pd.NA, np.ma.masked])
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
    facts = AccountFacts(None, None, False, None)
    value = value_account(owner(), account, facts)
    assert value.detail.split(": ")[1] == (
        "balance, taxes, withdrawable, periodic_status, withdrawals"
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
        (an_account(4_000), the_facts(4_000, ["receiving"])),
        (
            an_account(4_000),
            the_facts(4_000, np.array(["receiving", "denied"])),
        ),
        (an_account(np.timedelta64(4_000, "ns")), the_facts(4_000)),
        *(
            (an_account(4_000), the_facts(4_000, withdrawals=amount))
            for amount in (
                -1,
                True,
                "5",
                float("inf"),
                np.timedelta64(5, "ns"),
            )
        ),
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
    facts = AccountFacts(
        np.float64(4_000), NOT_ELIGIBLE, np.bool_(False), np.int16(1_200)
    )
    person = owner(
        age=np.int64(70),
        bank_account_assets=np.float64(500),
        retirement_distributions=np.float32(1_200),
    )
    value = value_account(person, account, facts)
    assert (value.countable_value, value.not_income) == (3_800, 1_200)
    assert type(value.countable_value) is type(value.not_income) is float


def test_numpy_inputs_reach_the_runner_as_pythons_own():
    """The runner writes its jobs as JSON, and one NumPy integer in one
    case would refuse the whole batch."""
    given = invented_case(
        age=np.int64(70),
        bank_account_assets=np.float32(0.5),
        social_security=np.int16(12_000),
        is_blind=np.bool_(False),
        immigration_status=np.str_("CITIZEN"),
    )
    given = replace(
        given,
        parameter_overrides={
            name: np.float64(value) if value == 0.5 else np.int64(value)
            for name, value in INVENTED_POLICY.items()
        },
    )
    by_hand = invented_case(bank_account_assets=0.5, social_security=12_000)
    job = prepare(value_case(given, {}).case)
    assert json.dumps(job) == json.dumps(prepare(by_hand))


def test_no_record_of_a_case_keeps_a_numpy_number():
    case = invented_case()
    odd = {"INVENTED": np.int64(3), "INVENTED_YES": np.bool_(True)}
    household = case.household
    units = tuple(replace(u, inputs=odd) for u in household.marital_units)
    names = (
        "inputs",
        "tax_unit_inputs",
        "family_inputs",
        "spm_unit_inputs",
    )
    household = replace(
        household, marital_units=units, **dict.fromkeys(names, odd)
    )
    overrides = YearOverrides(2026, odd)
    case = replace(case, household=household, parameter_overrides=overrides)
    valued = value_case(case, {}).case
    found = [getattr(valued.household, name) for name in names]
    found += [valued.household.marital_units[0].inputs]
    found += [dict(valued.parameter_overrides)]
    assert found == [{"INVENTED": 3, "INVENTED_YES": True}] * 6
    assert {type(x) for each in found for x in each.values()} == {int, bool}
    assert valued.parameter_overrides.year == 2026


@pytest.mark.parametrize("odd", [Fraction(1_200), np.timedelta64(5, "ns")])
def test_a_number_that_json_cannot_hold_refuses_only_its_own_case(odd):
    """The runner takes it, and then it can't write any job of the batch."""
    case = invented_case(couple=True)
    first, second = case.household.people
    second = replace(second, inputs={**second.inputs, "social_security": odd})
    household = replace(case.household, people=(first, second))
    name = "gov.ssa.ssi.amount.individual"
    overrides = {**INVENTED_POLICY, name: odd}
    for wrong, inputs in (
        (replace(case, household=household), ("social_security",)),
        (replace(case, parameter_overrides=overrides), (name,)),
    ):
        with pytest.raises(TypeError, match="not JSON serializable"):
            json.dumps(prepare(wrong)[0])
        valued = value_case(wrong, {})
        assert valued.case is None
        assert valued.refusal.condition == "INPUT_CONTRACT_GAP"
        assert valued.refusal.inputs == inputs


def test_every_record_of_a_case_is_searched_for_such_numbers():
    case = invented_case()
    names = tuple(f"INVENTED_{number}" for number in range(8))
    odd = {name: Fraction(1, 2) for name in reversed(names)}
    units = tuple(replace(u, inputs=odd) for u in case.household.marital_units)
    for name, value in (
        ("marital_units", units),
        ("inputs", odd),
        ("tax_unit_inputs", odd),
        ("family_inputs", odd),
        ("spm_unit_inputs", odd),
    ):
        household = replace(case.household, **{name: value})
        refusal = value_case(replace(case, household=household), {}).refusal
        assert refusal.condition == "INPUT_CONTRACT_GAP"
        # In one order, whatever the order of the inputs.
        assert refusal.inputs == names


@pytest.mark.parametrize(
    "name",
    [
        "marital_units",
        "tax_units",
        "inputs",
        "tax_unit_inputs",
        "family_inputs",
        "spm_unit_inputs",
        "parameter_overrides",
    ],
)
@pytest.mark.parametrize("wrong", [None, 5, [None]])
def test_the_runner_refuses_records_of_another_type_itself(name, wrong):
    case = with_accounts(invented_case(), an_account(900))
    if name == "parameter_overrides":
        case = replace(case, parameter_overrides=wrong)
    else:
        household = replace(case.household, **{name: wrong})
        case = replace(case, household=household)
    valued = value_case(case, {"INVENTED_P": [the_facts(900)]})
    assert valued.refusal is None
    with pytest.raises(ValueError, match="INPUT_CONTRACT_GAP"):
        prepare(valued.case)


def test_later_changes_of_the_caller_do_not_reach_the_valued_case():
    case = with_accounts(invented_case(couple=True), an_account(900))
    overrides = dict(INVENTED_POLICY)
    case = replace(case, parameter_overrides=overrides)
    facts = {"INVENTED_P": [the_facts(900)]}
    valued = value_case(case, facts).case
    before = prepare(valued)
    for person in case.household.people:
        person.inputs["bank_account_assets"] = 7
    overrides["gov.ssa.ssi.amount.individual"] = 7
    case.household.tax_units.clear()
    for name in (
        "inputs",
        "tax_unit_inputs",
        "family_inputs",
        "spm_unit_inputs",
    ):
        getattr(case.household, name)["INVENTED"] = 7
    case.household.marital_units[0].inputs["INVENTED"] = 7
    facts["INVENTED_P"].clear()
    assert prepare(valued) == before


@pytest.mark.parametrize(
    "account",
    [None, an_account(1_500), an_account(1_500, lump_sum_access=False)],
)
def test_negative_withdrawals_are_refused(account):
    """The runner takes them, and they'd lower the income."""
    case = invented_case(retirement_distributions=-1_200)
    prepare(case)
    facts = {}
    if account is not None:
        case = with_accounts(case, account)
        able = 1_500 if account.lump_sum_access else 0
        facts = {"INVENTED_P": [the_facts(able)]}
    valued = value_case(case, facts)
    assert valued.case is None
    assert valued.refusal.condition == "DISTRIBUTIONS_NEGATIVE"
    assert [value.refusal for value in valued.accounts] == [
        AccountRefusal.DISTRIBUTIONS_NEGATIVE
    ] * len(facts)


def test_two_people_with_one_id_get_no_values():
    """Nobody can say about whose account the facts are."""
    case = invented_case(couple=True)
    first, second = case.household.people
    people = tuple(
        replace(
            person,
            person_id="INVENTED_P",
            retirement_accounts=(an_account(balance),),
        )
        for person, balance in ((first, 100), (second, 300))
    )
    case = replace(case, household=replace(case.household, people=people))
    valued = value_case(case, {"INVENTED_P": [the_facts(100)]})
    assert valued.refusal.condition == "ACCOUNT_FACTS_CONFLICT"
    assert [value.countable_value for value in valued.accounts] == [None] * 2


@pytest.mark.parametrize("blank", ["", " ", "\t"])
def test_blank_ids_are_refused(blank):
    case = with_accounts(invented_case(), an_account(900))
    facts = [the_facts(900)]
    person = replace(case.household.people[0], person_id=blank)
    nameless = replace(
        case, household=replace(case.household, people=(person,))
    )
    for given, owner_id in (
        (replace(case, case_id=blank), "INVENTED_P"),
        (nameless, blank),
    ):
        valued = value_case(given, {owner_id: facts})
        assert valued.case is None
        assert valued.refusal.condition == "INPUT_CONTRACT_GAP"
        assert [value.countable_value for value in valued.accounts] == [900]


def test_refusals_come_in_the_stated_order():
    """Each step repairs the first fault and leaves all later ones."""
    account = RetirementAccount(4_000, True, False, False, -1, None)
    facts = AccountFacts(4_000, UNRESOLVED, False, 1_200)
    inputs = {
        "age": None,
        "bank_account_assets": -500,
        "retirement_distributions": -1_200,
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
        {"retirement_distributions": 1_000},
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


def test_drawn_withdrawals_are_either_income_or_not():
    """No dollar gets lost, in whatever order the accounts come."""
    draw = np.random.default_rng(20_261_225)
    touched = 0
    for _ in range(300):
        pairs = []
        for _ in range(draw.integers(1, 4)):
            most = int(draw.integers(100, 9_000)) / 10
            access = bool(draw.random() < 0.7)
            taken = (
                int(draw.integers(0, 1_000)) / 10 if draw.random() < 0.6 else 0
            )
            pairs.append(
                (
                    an_account(most, lump_sum_access=access),
                    the_facts(
                        most if access else 0,
                        withdrawals=min(taken, most),
                    ),
                )
            )
        total = sum(facts.withdrawals for _, facts in pairs)
        case = invented_case(
            bank_account_assets=0.1, retirement_distributions=total
        )
        found = []
        for each in (pairs, pairs[::-1]):
            valued = value_case(
                with_accounts(case, *(account for account, _ in each)),
                {"INVENTED_P": [facts for _, facts in each]},
            )
            assert valued.refusal is None
            inputs = valued.case.household.people[0].inputs
            found.append(
                (
                    inputs["bank_account_assets"],
                    inputs["retirement_distributions"],
                )
            )
        assert found[0] == found[1]
        kept = sum(
            facts.withdrawals
            for account, facts in pairs
            if not account.lump_sum_access
        )
        assert found[0][1] == pytest.approx(kept, abs=1e-9)
        removed = sum(value.not_income for value in valued.accounts)
        assert removed + kept == pytest.approx(total, abs=1e-9)
        touched += removed > 0
    assert 100 < touched < 300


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


def test_a_numpy_year_and_ownership_flag_reach_the_runner_as_plain_ones():
    """The runner takes no NumPy Boolean for a yes."""
    plain = invented_case()
    for yes, year in ((True, np.int64(2026)), (False, np.str_("2026"))):
        household = replace(
            plain.household, resource_ownership_validated=np.bool_(yes)
        )
        case = replace(plain, household=household, period=year)
        valued = value_case(case, {}).case
        assert type(valued.period) in (int, str)
        assert valued.household.resource_ownership_validated is yes
        if yes:
            assert prepare(valued) == prepare(plain)
        else:
            with pytest.raises(ValueError, match="INPUT_CONTRACT_GAP"):
                prepare(valued)


def test_later_changes_to_lists_in_the_case_do_not_reach_the_valued_case():
    case = invented_case(couple=True)
    ids = [person.person_id for person in case.household.people]
    members, taxed, owned = list(ids), list(ids), []
    assumptions = list(case.enabled_assumptions)
    (unit,) = case.household.marital_units
    household = replace(
        case.household,
        people=[
            replace(person, retirement_accounts=owned)
            for person in case.household.people
        ],
        marital_units=[replace(unit, members=members)],
        tax_units={"INVENTED_T": taxed},
    )
    given = replace(case, household=household, enabled_assumptions=assumptions)
    valued = value_case(given, {}).case
    assert prepare(valued) == prepare(case)
    for changed in (members, taxed, owned, assumptions):
        changed.append("INVENTED_LATER")
    assert prepare(valued) == prepare(case)
