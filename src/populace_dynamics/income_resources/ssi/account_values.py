"""Value retirement accounts for the SSI runner, or refuse them by name.

SSA's manual (POMS SI 01120.210) counts a retirement fund if its owner "has
the option of withdrawing a lump sum", at what can be withdrawn less the
plan's penalty. ``assess_retirement_fund`` holds that rule. This module
gives it the facts about each account and puts the values where the pinned
engine counts them. The engine counts bank, stock and bond assets only, so
a value goes to its owner's ``bank_account_assets``, which nothing but
``ssi_countable_resources`` reads (``inventory.json``).

A withdrawal from an account that counts as a resource isn't income:
"Receipts from the sale, exchange, or replacement of a resource are not
income but are resources that have changed their form" (20 CFR
416.1103(c)). So the account's value at the start of the month counts, and
the money taken out of it doesn't. The engine counts all of
``retirement_distributions`` as income. The case for the runner therefore
keeps there only what came out of accounts that don't count.
``AccountFacts.withdrawals`` says which account the money came from, and if
nobody says it, the case is refused. ``WITHDRAWAL_RULE`` names this rule.

Invariants: every account has either a value between zero and what can be
withdrawn or one named refusal; a case reaches the runner only if all its
accounts have a value; a fact that nobody knows is refused and not read as
zero or as "no"; the case that comes in stays unchanged, and later changes
to its mappings and lists don't reach the case for the runner.

Only owners aged 65 or over are covered. The section 72(t) additional tax
is zero for them, because 26 U.S.C. 72(t)(2)(A)(i) exempts distributions
"made on or after the date on which the employee attains age 59½". Whether
it's a penalty for younger owners stays open in ``retirement_resources``.

The caller keeps the same money out of the bank, stock and bond inputs, and
puts periodic payments into ``pension_income``. Nothing here can check that.
One state holds for all twelve months, as in the runner. Money is in dollars
of the case's year, and two amounts less than a cent apart are the same.
"""

from __future__ import annotations

import math
import sys
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, fields, replace
from enum import Enum
from fractions import Fraction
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
from .records import (
    Case,
    Household,
    MaritalUnit,
    Person,
    ProgramAmounts,
    Refusal,
    RetirementAccount,
)
from .year_overrides import YearOverrides

WITHDRAWAL_RULE = "withdrawal_from_counted_account_is_not_income"
CENT = Fraction(1, 100)


class AccountRefusal(str, Enum):
    """Why an account has no value, in the order of the checks."""

    OWNER_AGE_UNKNOWN = "OWNER_AGE_UNKNOWN"
    OWNER_UNDER_65 = "OWNER_UNDER_65"
    ACCOUNT_FACT_UNKNOWN = "ACCOUNT_FACT_UNKNOWN"
    ACCOUNT_FACTS_CONFLICT = "ACCOUNT_FACTS_CONFLICT"
    PERIODIC_BENEFIT_NOT_SETTLED = "PERIODIC_BENEFIT_NOT_SETTLED"
    ACCOUNT_INPUT_INVALID = "ACCOUNT_INPUT_INVALID"
    BANK_ASSETS_INVALID = "BANK_ASSETS_INVALID"
    DISTRIBUTIONS_NEGATIVE = "DISTRIBUTIONS_NEGATIVE"
    WITHDRAWALS_NOT_MATCHED = "WITHDRAWALS_NOT_MATCHED"


@dataclass(frozen=True)
class AccountFacts:
    """What the rule needs beside the account; None or NaN is unknown.

    ``withdrawable`` is what the owner can take out at the start of the
    month, before penalty and tax, and before the withdrawals. For a fund
    paid only on leaving the job, it and the account's ``lump_sum_access``
    say what leaving would free.

    ``withdrawals`` is this account's part of the owner's
    ``retirement_distributions``: what was taken out of it in the case's
    year, before penalty and tax. Periodic payments aren't withdrawals.
    """

    withdrawable: float | None
    periodic_status: PeriodicPaymentStatus | None
    separated_from_employer: bool | None
    withdrawals: float | None


@dataclass(frozen=True)
class AccountValue:
    """A value with the rule's reason, or a refusal with its detail.

    ``not_income`` is what was withdrawn and isn't income because the account
    counts. ``rule`` is ``WITHDRAWAL_RULE`` if that's more than 0.
    """

    countable_value: float | None
    reason: str | None
    refusal: AccountRefusal | None
    detail: str
    rule: str | None
    not_income: float | None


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
    age = finite_number(person.inputs.get("age"))
    return age if age is not None and 0 <= age <= 125 else None


def finite_number(value: Any) -> Real | None:
    """A finite number, or None for anything else, Booleans included."""
    value = _plain(value)
    if isinstance(value, (bool, np.generic)) or not isinstance(value, Real):
        return None
    limit = sys.float_info.max
    return value if -limit <= value <= limit else None


def value_account(
    person: Person, account: RetirementAccount, facts: AccountFacts
) -> AccountValue:
    """Value one account of ``person``, or give the first refusal.

    Only ``value_case`` sees all accounts of an owner. So only there a
    withdrawal that no account explains is refused.
    """
    _check_person(person)
    if not isinstance(account, RetirementAccount) or not isinstance(
        facts, AccountFacts
    ):
        raise ValueError("an account and its AccountFacts are required")
    fault = _withdrawal_fault(person, [facts], every=False)
    return _value(person, account, facts, fault)


def value_case(
    case: Case, facts: Mapping[str, Sequence[AccountFacts]]
) -> ValuedCase:
    """Move the values of all accounts to their owners' bank assets.

    ``facts`` maps ``person_id`` to one ``AccountFacts`` per account, in the
    order of the accounts. An owner whose facts differ from the accounts in
    number is refused, since nobody can say which fact is about which one.
    So is one whose ID somebody else in the household has too.
    The refusal's detail counts people and accounts from 0.

    The new case has Python's own numbers, Booleans and texts instead of
    NumPy's in its year, its inputs and its overrides. The runner can't
    write NumPy's down for the rules engine. A number of another kind, such
    as a ``Fraction``, refuses the case: the runner takes it, and then it
    can't write any case of its batch.
    """
    _check_case(case)
    if not isinstance(facts, Mapping):
        raise ValueError("facts must map person IDs to lists of AccountFacts")
    household = case.household
    times = Counter(person.person_id for person in household.people)
    if set(facts) - set(times):
        raise ValueError("facts about somebody who isn't in the case")
    people, accounts, refusals = [], [], []
    if not all(name.strip() for name in (case.case_id, *times)):
        # The runner refuses an empty ID by this name, but not a blank one.
        refusals.append(
            ("INPUT_CONTRACT_GAP", "case and person IDs can't be blank", ())
        )
    for number, person in enumerate(household.people):
        person = replace(
            person,
            inputs=_plain_inputs(person.inputs),
            retirement_accounts=tuple(person.retirement_accounts),
        )
        given = facts.get(person.person_id, ())
        if not isinstance(given, (tuple, list)) or not all(
            isinstance(item, AccountFacts) for item in given
        ):
            raise ValueError("facts must be lists of AccountFacts")
        owned = person.retirement_accounts
        if len(given) == len(owned) and times[person.person_id] == 1:
            matched = list(given)
        else:
            matched = [None] * len(owned)
        fault = _withdrawal_fault(person, matched, every=True)
        if given and not owned:
            refusals.append(
                (
                    AccountRefusal.ACCOUNT_FACTS_CONFLICT.value,
                    f"person {number}: facts about an account that isn't there",
                    ("retirement_accounts",),
                )
            )
        elif fault and not owned and (known_age(person) or 0) >= 65:
            # The runner refuses the household of anybody else by itself.
            refusals.append(
                (
                    fault[0].value,
                    f"person {number}: {fault[1]}",
                    ("retirement_distributions",),
                )
            )
        values = [
            _value(person, account, item, fault)
            for account, item in zip(owned, matched, strict=True)
        ]
        refusals += [
            (
                value.refusal.value,
                f"person {number}, account {position}: {value.detail}",
                ("retirement_accounts",),
            )
            for position, value in enumerate(values)
            if value.refusal is not None
        ]
        accounts += values
        if values and not refusals:
            person = _with_values(person, matched, values)
        people.append(person)
    odd = _unwritable(case)
    if odd:
        refusals.append(
            ("INPUT_CONTRACT_GAP", "numbers must be an int or a float", odd)
        )
    if refusals:
        refusal = Refusal(case.case_id, *refusals[0])
        return ValuedCase(None, refusal, tuple(accounts))
    return ValuedCase(_plain_case(case, people), None, tuple(accounts))


def _value(
    person: Person,
    account: RetirementAccount,
    facts: AccountFacts | None,
    fault: tuple[AccountRefusal, str] | None,
) -> AccountValue:
    """``facts`` is None if nobody can say which ones are about the account.

    ``fault`` is what ``_withdrawal_fault`` found for the owner.
    """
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
        "the owner's facts and accounts differ in number, or the ID isn't "
        "unique"
        if facts is None
        else _conflict(given)
    )
    if conflict:
        return _refused(AccountRefusal.ACCOUNT_FACTS_CONFLICT, conflict)
    status = given["periodic_status"]
    if _is_status(status, PeriodicPaymentStatus.ELIGIBLE_ELECTION_UNRESOLVED):
        # The rule would give a fund without access 0. But somebody who
        # doesn't apply for other benefits isn't eligible for SSI (20 CFR
        # 416.210(a)), and this pension is missing from the case's income.
        return _refused(
            AccountRefusal.PERIODIC_BENEFIT_NOT_SETTLED,
            "the owner can have a periodic benefit and hasn't settled it",
        )
    taken = finite_number(given["withdrawals"])
    try:
        if taken is None or taken < 0:
            raise ValueError("withdrawals must be finite and nonnegative")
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
    if fault:
        return _refused(*fault)
    # A fund with a lump sum is a resource, even if the penalty takes all of
    # its value. So the reason decides here, and not the value.
    counts = assessed.reason == "available_lump_sum"
    not_income = float(taken) if counts else 0.0
    return AccountValue(
        assessed.countable_value,
        assessed.reason,
        None,
        "",
        WITHDRAWAL_RULE if not_income else None,
        not_income,
    )


def _withdrawal_fault(
    person: Person, facts: Sequence[AccountFacts | None], *, every: bool
) -> tuple[AccountRefusal, str] | None:
    """Compare the accounts' withdrawals with the owner's distributions.

    ``every`` says that ``facts`` covers all accounts of the owner. The
    runner refuses missing or invalid distributions by itself, but takes an
    amount below 0.
    """
    total = finite_number(person.inputs.get("retirement_distributions"))
    if total is None:
        return None
    if total < 0:
        return (
            AccountRefusal.DISTRIBUTIONS_NEGATIVE,
            "the owner's retirement_distributions is below 0",
        )
    taken = [item and finite_number(item.withdrawals) for item in facts]
    if any(amount is None or amount < 0 for amount in taken):
        return None  # That account has a refusal of its own.
    rest = _exact(total) - sum(map(_exact, taken))
    if rest <= -CENT:
        return (
            AccountRefusal.WITHDRAWALS_NOT_MATCHED,
            "the accounts' withdrawals exceed retirement_distributions",
        )
    if every and rest >= CENT:
        return (
            AccountRefusal.WITHDRAWALS_NOT_MATCHED,
            "nobody says which account all of the owner's "
            "retirement_distributions came from",
        )
    return None


def _conflict(given: Mapping[str, Any]) -> str:
    """Say which known facts about one account exclude each other."""
    expected = _is_status(
        given["periodic_status"],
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
    if not _above_zero(given["withdrawals"]):
        return ""
    if (
        given["employment_exit_required"] is True
        and given["separated_from_employer"] is False
    ):
        return "money was withdrawn that only leaving the job would free"
    # Otherwise money would vanish: it's no income, and no value has it.
    most = finite_number(given["withdrawable"])
    if (
        given["lump_sum_access"] is True
        and most is not None
        and most >= 0
        and _exact(given["withdrawals"]) - _exact(most) >= CENT
    ):
        return "the withdrawals exceed what was withdrawable"
    return ""


def _is_status(value: Any, *wanted: PeriodicPaymentStatus) -> bool:
    return isinstance(value, str) and value in wanted


def _with_values(
    person: Person,
    facts: Sequence[AccountFacts],
    values: Sequence[AccountValue],
) -> Person:
    """Count the values, and keep as income what isn't a resource."""
    bank = _sum(
        [_bank_assets(person), *(value.countable_value for value in values)]
    )
    inputs = {**person.inputs, "bank_account_assets": bank}
    known = finite_number(inputs.get("retirement_distributions")) is not None
    if known and any(value.not_income for value in values):
        inputs["retirement_distributions"] = _sum(
            finite_number(item.withdrawals)
            for item, value in zip(facts, values, strict=True)
            if not value.not_income
        )
    return replace(person, inputs=inputs, retirement_accounts=())


def _sum(amounts: Iterable[Real]) -> float:
    """The float nearest to the sum, in whatever order the accounts come."""
    try:
        return math.fsum(amounts)
    except OverflowError:
        return math.inf  # The runner refuses it.


def _exact(amount: Real) -> Fraction:
    """The number as it prints, so that 0.1 and 0.2 make 0.3."""
    return Fraction(str(amount))


def _bank_assets(person: Person) -> Real | None:
    amount = finite_number(person.inputs.get("bank_account_assets"))
    return amount if amount is not None and amount >= 0 else None


def _refused(refusal: AccountRefusal, detail: str) -> AccountValue:
    return AccountValue(None, None, refusal, detail, None, None)


def _plain(value: Any) -> Any:
    """NumPy's numbers, Booleans and texts as Python's own.

    A length of time stays what it is. NumPy takes it for an integer, and a
    nanosecond would turn into a 1.
    """
    if isinstance(value, np.bool_):
        return bool(value)
    if isinstance(value, np.integer) and not isinstance(value, np.timedelta64):
        return int(value)
    if isinstance(value, np.floating):
        return float(value)
    return str(value) if isinstance(value, np.str_) else value


def _plain_inputs(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """A copy with plain values. What isn't a mapping stays as it is, and
    the runner refuses it."""
    if not isinstance(inputs, Mapping):
        return inputs
    return {name: _plain(value) for name, value in inputs.items()}


def _own(value: Any) -> Any:
    """A tuple instead of a list that the caller may still change."""
    return tuple(value) if isinstance(value, list) else value


def _plain_case(case: Case, people: Sequence[Person]) -> Case:
    """A copy of the case with these people and plain values everywhere."""
    household = case.household
    units = household.marital_units
    if isinstance(units, (tuple, list)) and all(
        isinstance(unit, MaritalUnit) for unit in units
    ):
        units = tuple(
            replace(
                unit,
                members=_own(unit.members),
                inputs=_plain_inputs(unit.inputs),
            )
            for unit in units
        )
    links = _plain_inputs(household.tax_units)
    if isinstance(links, dict):
        links = {name: _own(members) for name, members in links.items()}
    household = replace(
        household,
        people=tuple(people),
        marital_units=units,
        tax_units=links,
        inputs=_plain_inputs(household.inputs),
        tax_unit_inputs=_plain_inputs(household.tax_unit_inputs),
        family_inputs=_plain_inputs(household.family_inputs),
        spm_unit_inputs=_plain_inputs(household.spm_unit_inputs),
        # The runner takes nothing but Python's own True for a yes.
        resource_ownership_validated=_plain(
            household.resource_ownership_validated
        ),
    )
    overrides = case.parameter_overrides
    if isinstance(overrides, YearOverrides):
        # The amounts keep their year on the way.
        overrides = YearOverrides(overrides.year, _plain_inputs(overrides))
    elif not isinstance(overrides, ProgramAmounts):
        overrides = _plain_inputs(overrides)
    return replace(
        case,
        period=_plain(case.period),
        household=household,
        parameter_overrides=overrides,
        enabled_assumptions=_own(case.enabled_assumptions),
    )


def _unwritable(case: Case) -> tuple[str, ...]:
    """Name the inputs with a number that JSON can't hold."""
    household = case.household
    groups = [
        household.inputs,
        household.tax_unit_inputs,
        household.family_inputs,
        household.spm_unit_inputs,
        case.parameter_overrides,
        *(person.inputs for person in household.people),
    ]
    if isinstance(household.marital_units, (tuple, list)):
        groups += [
            getattr(unit, "inputs", None) for unit in household.marital_units
        ]
    return tuple(
        sorted(
            {
                str(name)
                for group in groups
                if isinstance(group, Mapping)
                for name, value in group.items()
                if isinstance(_plain(value), Real)
                and not isinstance(_plain(value), (int, float))
            }
        )
    )


def _missing(value: Any) -> bool:
    return value is np.ma.masked or pd.isna(value) is True


def _above_zero(value: Any) -> bool:
    number = finite_number(value)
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
