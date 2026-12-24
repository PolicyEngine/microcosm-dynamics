"""Value retirement accounts for the SSI runner, or refuse them by name.

SSA's manual (POMS SI 01120.210) counts a retirement fund if its owner "has
the option of withdrawing a lump sum", at what can be withdrawn less the
plan's penalty. ``assess_retirement_fund`` holds that rule. This module
gives it the facts about each account and puts the values where the pinned
engine counts them. The engine counts bank, stock and bond assets only, so
a value goes to its owner's ``bank_account_assets``, which nothing but
``ssi_countable_resources`` reads (``inventory.json``).

Invariants: every account has either a value between zero and what can be
withdrawn or one named refusal; a case reaches the runner only if all its
accounts have a value; a fact that nobody knows is never read as zero or
as "no"; the case that comes in stays unchanged.

Only owners aged 65 or over are covered. The section 72(t) additional tax
is zero for them, because 26 U.S.C. 72(t)(2)(A)(i) exempts distributions
"made on or after the date on which the employee attains age 59½". Whether
it's a penalty for younger owners stays open in ``retirement_resources``.

The caller keeps the same money out of the bank, stock and bond inputs, and
puts periodic payments into the income inputs. Nothing here can check that.
Money is in dollars of the case's year.
"""

from __future__ import annotations

import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields, replace
from enum import Enum
from numbers import Real
from typing import Any

import numpy as np
import pandas as pd

from ..retirement_resources import (
    AdditionalTaxTreatment,
    PeriodicPaymentStatus,
    RetirementFundOwner,
    assess_retirement_fund,
)
from .records import Case, Household, Person, Refusal, RetirementAccount


class AccountRefusal(str, Enum):
    """Why an account has no value, in the order of the checks."""

    OWNER_AGE_UNKNOWN = "OWNER_AGE_UNKNOWN"
    OWNER_UNDER_65 = "OWNER_UNDER_65"
    ACCOUNT_FACT_UNKNOWN = "ACCOUNT_FACT_UNKNOWN"
    ACCOUNT_FACTS_CONFLICT = "ACCOUNT_FACTS_CONFLICT"
    PERIODIC_BENEFIT_NOT_SETTLED = "PERIODIC_BENEFIT_NOT_SETTLED"
    ACCOUNT_INPUT_INVALID = "ACCOUNT_INPUT_INVALID"
    BANK_ASSETS_INVALID = "BANK_ASSETS_INVALID"
    WITHDRAWAL_READING_OPEN = "WITHDRAWAL_READING_OPEN"


@dataclass(frozen=True)
class AccountFacts:
    """What the rule needs beside the account; None or NaN is unknown.

    ``withdrawable`` is what the owner can take out now, before penalty and
    tax. For a fund paid only on leaving the job, it and the account's
    ``lump_sum_access`` say what leaving would free.
    """

    withdrawable: float | None
    periodic_status: PeriodicPaymentStatus | None
    separated_from_employer: bool | None


@dataclass(frozen=True)
class AccountValue:
    """A value with the rule's reason, or a refusal with its detail."""

    countable_value: float | None
    reason: str | None
    refusal: AccountRefusal | None
    detail: str


@dataclass(frozen=True)
class ValuedCase:
    """The case for the runner or its refusal, and all of its accounts.

    ``accounts`` follows the household's people and each one's accounts.
    """

    case: Case | None
    refusal: Refusal | None
    accounts: tuple[AccountValue, ...]


def known_age(person: Person) -> Real | None:
    """The input ``age`` if it's a number that the contract accepts."""
    _check_person(person)
    age = _number(person.inputs.get("age"))
    return age if age is not None and 0 <= age <= 125 else None


def value_account(
    person: Person, account: RetirementAccount, facts: AccountFacts
) -> AccountValue:
    """Value one account of ``person``, or give the first refusal."""
    _check_person(person)
    if not isinstance(account, RetirementAccount) or not isinstance(
        facts, AccountFacts
    ):
        raise ValueError("an account and its AccountFacts are required")
    return _value(person, account, facts)


def value_case(
    case: Case, facts: Mapping[str, Sequence[AccountFacts]]
) -> ValuedCase:
    """Move the values of all accounts to their owners' bank assets.

    ``facts`` maps ``person_id`` to one ``AccountFacts`` per account, in the
    order of the accounts. An owner whose facts differ from the accounts in
    number is refused, since nobody can say which fact is about which one.
    The refusal's detail counts people and accounts from 0.
    """
    _check_case(case)
    if not isinstance(facts, Mapping):
        raise ValueError("facts must map person IDs to lists of AccountFacts")
    household = case.household
    if set(facts) - {person.person_id for person in household.people}:
        raise ValueError("facts about somebody who isn't in the case")
    people, accounts, refusals = [], [], []
    for number, person in enumerate(household.people):
        given = facts.get(person.person_id, ())
        if not isinstance(given, (tuple, list)) or not all(
            isinstance(item, AccountFacts) for item in given
        ):
            raise ValueError("facts must be lists of AccountFacts")
        owned = person.retirement_accounts
        if given and not owned:
            refusals.append(
                (
                    AccountRefusal.ACCOUNT_FACTS_CONFLICT,
                    f"person {number}: facts about an account that isn't there",
                )
            )
        matched = given if len(given) == len(owned) else [None] * len(owned)
        values = [
            _value(person, account, item)
            for account, item in zip(owned, matched, strict=True)
        ]
        refusals += [
            (
                value.refusal,
                f"person {number}, account {position}: {value.detail}",
            )
            for position, value in enumerate(values)
            if value.refusal is not None
        ]
        accounts += values
        if values and not refusals:
            person = _with_values(person, values)
        people.append(person)
    if refusals:
        reason, detail = refusals[0]
        refusal = Refusal(
            case.case_id, reason.value, detail, ("retirement_accounts",)
        )
        return ValuedCase(None, refusal, tuple(accounts))
    if accounts:
        household = replace(household, people=tuple(people))
        case = replace(case, household=household)
    return ValuedCase(case, None, tuple(accounts))


def _value(
    person: Person, account: RetirementAccount, facts: AccountFacts | None
) -> AccountValue:
    """``facts`` is None if the owner's facts differ in number."""
    age = known_age(person)
    if age is None:
        return _refused(
            AccountRefusal.OWNER_AGE_UNKNOWN,
            "the owner's age is missing or not a number from 0 to 125",
        )
    if age < 65:
        return _refused(
            AccountRefusal.OWNER_UNDER_65, "the owner is younger than 65"
        )
    given = {
        field.name: _plain(getattr(record, field.name))
        for record in (account, facts)
        if record is not None
        for field in fields(record)
    }
    unknown = [name for name, value in given.items() if _missing(value)]
    if unknown:
        return _refused(
            AccountRefusal.ACCOUNT_FACT_UNKNOWN,
            f"unknown facts: {', '.join(unknown)}",
        )
    conflict = (
        "the owner's facts and accounts differ in number"
        if facts is None
        else _conflict(given)
    )
    if conflict:
        return _refused(AccountRefusal.ACCOUNT_FACTS_CONFLICT, conflict)
    status = given["periodic_status"]
    if status == PeriodicPaymentStatus.ELIGIBLE_ELECTION_UNRESOLVED:
        # The rule would give a fund without access 0. But somebody who
        # doesn't apply for other benefits isn't eligible for SSI (20 CFR
        # 416.210(a)), and this pension is missing from the case's income.
        return _refused(
            AccountRefusal.PERIODIC_BENEFIT_NOT_SETTLED,
            "the owner can have a periodic benefit and hasn't settled it",
        )
    try:
        assessed = assess_retirement_fund(
            balance=given["balance"],
            maximum_lump_sum=given["withdrawable"],
            lump_sum_available=given["lump_sum_access"],
            periodic_payment_status=status,
            owner_age=age,
            separated_from_employer=given["separated_from_employer"],
            withdrawal_requires_separation=given["employment_exit_required"],
            early_withdrawal_penalty=given["withdrawal_penalty"],
            ordinary_taxes_due=given["taxes"],
            additional_tax_amount=0,
            # With no additional tax, both treatments give the same value.
            additional_tax_treatment=AdditionalTaxTreatment.DO_NOT_DEDUCT_TAX,
            owner=RetirementFundOwner.ELIGIBLE_INDIVIDUAL,
        )
    except ValueError as error:
        return _refused(AccountRefusal.ACCOUNT_INPUT_INVALID, str(error))
    if _bank_assets(person) is None:
        return _refused(
            AccountRefusal.BANK_ASSETS_INVALID,
            "the owner's bank_account_assets is missing, below 0 or not a "
            "finite number",
        )
    # The runner refuses missing or invalid distributions by itself.
    if assessed.countable_value > 0 and _above_zero(
        person.inputs.get("retirement_distributions")
    ):
        return _refused(
            AccountRefusal.WITHDRAWAL_READING_OPEN,
            "the engine counts retirement_distributions as income; by 20 CFR "
            "416.1103(c) they may be a resource that changed its form",
        )
    return AccountValue(assessed.countable_value, assessed.reason, None, "")


def _conflict(given: Mapping[str, Any]) -> str:
    """Say which known facts about one account exclude each other."""
    expected = given["periodic_status"] in (
        PeriodicPaymentStatus.RECEIVING,
        PeriodicPaymentStatus.ELIGIBLE_ELECTION_UNRESOLVED,
    )
    # An answer that isn't a Boolean fits no status, and the rule, which
    # never sees this field, couldn't refuse it.
    if given["periodic_payment_eligible"] is not expected:
        return "periodic_payment_eligible doesn't fit periodic_status"
    if given["lump_sum_access"] is False and _above_zero(
        given["withdrawable"]
    ):
        return "money is withdrawable without lump_sum_access"
    return ""


def _with_values(person: Person, values: Sequence[AccountValue]) -> Person:
    # A sum beyond the largest float is infinite, and the runner refuses it.
    total = sum(
        (value.countable_value for value in values), _bank_assets(person)
    )
    return replace(
        person,
        inputs={**person.inputs, "bank_account_assets": total},
        retirement_accounts=(),
    )


def _bank_assets(person: Person) -> Real | None:
    amount = _number(person.inputs.get("bank_account_assets"))
    return amount if amount is not None and amount >= 0 else None


def _refused(refusal: AccountRefusal, detail: str) -> AccountValue:
    return AccountValue(None, None, refusal, detail)


def _plain(value: Any) -> Any:
    """NumPy scalars as Python's own, because the rule refuses them."""
    return value.item() if isinstance(value, np.generic) else value


def _missing(value: Any) -> bool:
    return pd.isna(value) is True


def _number(value: Any) -> Real | None:
    """A finite number, or None for anything else, Booleans included."""
    value = _plain(value)
    if isinstance(value, bool) or not isinstance(value, Real):
        return None
    limit = sys.float_info.max
    return value if -limit <= value <= limit else None


def _above_zero(value: Any) -> bool:
    number = _number(value)
    return number is not None and number > 0


def _check_person(person: Person) -> None:
    if (
        not isinstance(person, Person)
        or not isinstance(person.person_id, str)
        or not isinstance(person.inputs, Mapping)
        or not isinstance(person.retirement_accounts, (tuple, list))
        or not all(
            isinstance(account, RetirementAccount)
            for account in person.retirement_accounts
        )
    ):
        raise ValueError("a person must have the types in records.py")


def _check_case(case: Case) -> None:
    if (
        not isinstance(case, Case)
        or not isinstance(case.case_id, str)
        or not isinstance(case.household, Household)
        or not isinstance(case.household.people, (tuple, list))
    ):
        raise ValueError("a case must have the types in records.py")
    for person in case.household.people:
        _check_person(person)
