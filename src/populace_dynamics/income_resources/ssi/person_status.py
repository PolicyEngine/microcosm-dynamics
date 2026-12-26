"""Give everybody in the SSI cases an age status and one outcome.

The runner accepts households whose members are all 65 or over, and its
refusals count cases, not people. This module values the retirement
accounts, runs what can run, and lists every person and every account, so
that the people left out can be counted.

SSI also covers blind and disabled people (42 U.S.C. 1382c(a)(1)). The model
can't tell who they are, so ``is_blind`` and
``meets_ssi_disability_criteria`` change no status.

Invariants: every person in ``cases`` has one row, whatever happens to the
case; the counts add up to everybody; a refused person has no amount, never
0; the order of the cases changes only ``case_index``.

A withdrawal from an account that counts isn't income (``WITHDRAWAL_RULE`` in
``account_values.py``). ``people`` names that rule where it took money out of
the income, and ``count_rules`` counts these people and their dollars.
``accounts`` names it for each account with such a withdrawal, also where
something else refuses the case.

``potential_ssi`` is SSI if the person takes it up, in dollars of the case's
year. Nobody here is said to receive SSI.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from itertools import islice
from typing import Protocol

import pandas as pd

from .account_values import (
    WITHDRAWAL_RULE,
    AccountFacts,
    AccountValue,
    finite_number,
    known_age,
    value_case,
)
from .records import BatchResult, Case, Person, Refusal, SSIResult

_PEOPLE = {
    "case_index": "int64",
    "case_id": "object",
    "person_id": "object",
    "status": "object",
    "outcome": "object",
    "condition": "object",
    "potential_ssi": "float64",
    "rule": "object",
    "not_income": "float64",
}
_ACCOUNTS = {
    "case_index": "int64",
    "person_id": "object",
    "account": "int64",
    "countable_value": "float64",
    "reason": "object",
    "refusal": "object",
    "detail": "object",
    "rule": "object",
    "not_income": "float64",
}


class AgeStatus(str, Enum):
    """What the age alone says about SSI in this model."""

    AGED_65_OR_OVER = "aged_65_or_over"
    UNDER_65_UNSUPPORTED = "under_65_unsupported"
    AGE_UNKNOWN = "age_unknown"


class Runner(Protocol):
    """``SSIRunner``, or anything with its ``run_many``."""

    def run_many(self, cases: Sequence[Case]) -> BatchResult: ...


@dataclass(frozen=True)
class CountedRun:
    """All outcomes in the order of the cases, and two tables.

    ``people`` has one row per person and ``accounts`` one per retirement
    account; ``case_index`` and ``account`` are positions from 0.
    ``not_income`` is the money that ``rule`` takes out of the income.
    ``batch`` holds the cases refused before the runner too, which
    ``runner.accounting`` misses.
    """

    batch: BatchResult
    people: pd.DataFrame
    accounts: pd.DataFrame


def age_status(person: Person) -> AgeStatus:
    """Tell people of 65 and over from younger ones and unknown ages."""
    age = known_age(person)
    if age is None:
        return AgeStatus.AGE_UNKNOWN
    if age >= 65:
        return AgeStatus.AGED_65_OR_OVER
    return AgeStatus.UNDER_65_UNSUPPORTED


def run_counted(
    cases: Iterable[Case],
    facts: Iterable[Mapping[str, Sequence[AccountFacts]]],
    runner: Runner,
) -> CountedRun:
    """Value the accounts, run the cases that have values, count everybody.

    ``facts`` holds one mapping per case, as ``value_case`` takes it. Every
    case whose ID isn't unique in the whole list is refused here: the runner
    sees only the valued cases, so it would accept a twin whose double was
    refused before.

    From the first year without published amounts on, a case's
    ``parameter_overrides`` come from ``year_overrides``. The project's runner
    refuses the amounts of another year, and those that lost their year.
    """
    cases, facts = list(cases), list(facts)
    if len(cases) != len(facts):
        raise ValueError("run_counted needs one mapping of facts per case")
    valued = [
        value_case(case, given)
        for case, given in zip(cases, facts, strict=True)
    ]
    times = Counter(case.case_id for case in cases)
    outcomes: list[SSIResult | Refusal | None] = []
    for case, item in zip(cases, valued, strict=True):
        if times[case.case_id] > 1:
            outcomes.append(
                Refusal(
                    case.case_id,
                    "INPUT_CONTRACT_GAP",
                    "Case IDs must be unique in a batch",
                )
            )
        else:
            outcomes.append(item.refusal)
    handed = [
        index for index, outcome in enumerate(outcomes) if outcome is None
    ]
    returned = _run([valued[index].case for index in handed], runner)
    paid: dict[int, tuple[float, ...]] = {}
    for index, (outcome, amounts) in zip(handed, returned, strict=True):
        outcomes[index] = outcome
        if amounts is not None:
            paid[index] = amounts

    people, accounts = [], []
    for index, case in enumerate(cases):
        left = iter(valued[index].accounts)
        owned = [
            tuple(islice(left, len(person.retirement_accounts)))
            for person in case.household.people
        ]
        people += _people_rows(
            index, case, outcomes[index], paid.get(index), owned
        )
        accounts += [
            (
                index,
                person.person_id,
                position,
                value.countable_value,
                value.reason,
                value.refusal and value.refusal.value,
                value.detail,
                value.rule,
                value.not_income,
            )
            for person, values in zip(
                case.household.people, owned, strict=True
            )
            for position, value in enumerate(values)
        ]
    return CountedRun(
        BatchResult(tuple(outcomes)),
        _table(people, _PEOPLE),
        _table(accounts, _ACCOUNTS),
    )


def count_people(people: pd.DataFrame) -> pd.DataFrame:
    """Count ``CountedRun.people`` by status, outcome and condition."""
    keys = ["status", "outcome", "condition"]
    _check_people(people, keys)
    # Computed people have no condition. groupby would drop them by default.
    counts = people.groupby(keys, dropna=False).size()
    return counts.reset_index(name="people")


def count_rules(people: pd.DataFrame) -> pd.DataFrame:
    """Count the people of ``CountedRun.people`` whom the rule touched.

    ``not_income`` is their money that the rule took out of the income.
    Refused people aren't in it, because nothing was worked out for them.
    """
    _check_people(people, ["rule", "not_income"])
    touched = people[people["rule"] == WITHDRAWAL_RULE]
    row = (WITHDRAWAL_RULE, len(touched), math.fsum(touched["not_income"]))
    return pd.DataFrame([row], columns=["rule", "people", "not_income"])


def _check_people(people: pd.DataFrame, columns: list[str]) -> None:
    if not isinstance(people, pd.DataFrame) or not set(columns) <= set(
        people.columns
    ):
        raise ValueError("the table must be CountedRun.people")


def _people_rows(
    index: int,
    case: Case,
    outcome: SSIResult | Refusal,
    amounts: tuple[float, ...] | None,
    owned: list[tuple[AccountValue, ...]],
) -> list[tuple]:
    """``amounts`` is None if the case is refused."""
    rows = []
    for position, person in enumerate(case.household.people):
        row = (index, case.case_id, person.person_id, age_status(person).value)
        if amounts is None:
            row += ("refused", outcome.condition, None, None, None)
        else:
            moved = math.fsum(value.not_income for value in owned[position])
            rule = WITHDRAWAL_RULE if moved else None
            row += ("computed", None, amounts[position], rule, moved)
        rows.append(row)
    return rows


def _run(
    cases: list[Case], runner: Runner
) -> list[tuple[SSIResult | Refusal, tuple[float, ...] | None]]:
    """Run the cases, and check that each outcome belongs to its case.

    A computed case comes with one amount per person, and a refusal with
    None. The amounts are read once, so that the table has what was checked.
    """
    # A list of its own, which the runner may change.
    batch = runner.run_many(list(cases))
    if not isinstance(batch, BatchResult) or not isinstance(
        batch.outcomes, (tuple, list)
    ):
        raise ValueError("the runner must return a BatchResult")
    if len(batch.outcomes) != len(cases):
        raise ValueError("the runner's outcomes differ in number")
    checked = []
    for case, outcome in zip(cases, batch.outcomes, strict=True):
        if not isinstance(outcome, (SSIResult, Refusal)):
            raise ValueError("an outcome isn't an SSIResult or a Refusal")
        if outcome.case_id != case.case_id:
            raise ValueError("an outcome belongs to another case")
        if isinstance(outcome, Refusal):
            condition = outcome.condition
            if not isinstance(condition, str) or not condition.strip():
                raise ValueError("a refusal needs a condition")
            checked.append((outcome, None))
            continue
        if str(outcome.period) != str(case.period):
            raise ValueError("an outcome is for another year than its case")
        ids = tuple(person.person_id for person in case.household.people)
        given = outcome.person_ids
        if not isinstance(given, (tuple, list)) or tuple(given) != ids:
            raise ValueError("an outcome's person_ids differ from its case")
        try:
            given = tuple(outcome.potential_federal_ssi)
        except (KeyError, TypeError):
            given = ()
        amounts = tuple(map(finite_number, given))
        if len(amounts) != len(ids) or any(
            amount is None or amount < 0 for amount in amounts
        ):
            raise ValueError(
                "an outcome needs one finite amount per person, 0 or more"
            )
        checked.append((outcome, amounts))
    return checked


def _table(rows: list[tuple], types: Mapping[str, str]) -> pd.DataFrame:
    # Text as objects, so that missing stays None in every pandas version.
    table = pd.DataFrame(rows, columns=list(types), dtype="object")
    return table.astype(dict(types))
