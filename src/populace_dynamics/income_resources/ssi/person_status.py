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

``potential_ssi`` is SSI if the person takes it up, in dollars of the case's
year. Nobody here is said to receive SSI.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from typing import Any, Protocol

import pandas as pd

from .account_values import AccountFacts, known_age, value_case
from .records import BatchResult, Case, Person, Refusal, SSIResult

_PEOPLE = {
    "case_index": "int64",
    "case_id": "object",
    "person_id": "object",
    "status": "object",
    "outcome": "object",
    "condition": "object",
    "potential_ssi": "float64",
}
_ACCOUNTS = {
    "case_index": "int64",
    "person_id": "object",
    "account": "int64",
    "countable_value": "float64",
    "reason": "object",
    "refusal": "object",
    "detail": "object",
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
    for index, outcome in zip(handed, returned, strict=True):
        outcomes[index] = outcome

    people, accounts = [], []
    for index, case in enumerate(cases):
        members = case.household.people
        people += _people_rows(index, case, outcomes[index])
        places = [
            (person.person_id, position)
            for person in members
            for position in range(len(person.retirement_accounts))
        ]
        accounts += [
            (
                index,
                *place,
                value.countable_value,
                value.reason,
                value.refusal and value.refusal.value,
                value.detail,
            )
            for place, value in zip(
                places, valued[index].accounts, strict=True
            )
        ]
    return CountedRun(
        BatchResult(tuple(outcomes)),
        _table(people, _PEOPLE),
        _table(accounts, _ACCOUNTS),
    )


def count_people(people: pd.DataFrame) -> pd.DataFrame:
    """Count ``CountedRun.people`` by status, outcome and condition."""
    keys = ["status", "outcome", "condition"]
    # Computed people have no condition. groupby would drop them by default.
    counts = people.groupby(keys, dropna=False).size()
    return counts.reset_index(name="people")


def _people_rows(
    index: int, case: Case, outcome: SSIResult | Refusal
) -> list[tuple]:
    members = case.household.people
    if isinstance(outcome, Refusal):
        result = "refused"
        condition = outcome.condition
        amounts = (None,) * len(members)
    else:
        result = "computed"
        condition = None
        amounts = outcome.potential_federal_ssi
    return [
        (
            index,
            case.case_id,
            person.person_id,
            age_status(person).value,
            result,
            condition,
            amount,
        )
        for person, amount in zip(members, amounts, strict=True)
    ]


def _run(cases: list[Case], runner: Runner) -> tuple[Any, ...]:
    """Run the cases, and check that each outcome belongs to its case."""
    outcomes = runner.run_many(cases).outcomes
    if len(outcomes) != len(cases):
        raise ValueError("the runner's outcomes differ in number")
    for case, outcome in zip(cases, outcomes, strict=True):
        if not isinstance(outcome, (SSIResult, Refusal)):
            raise ValueError("an outcome isn't an SSIResult or a Refusal")
        if outcome.case_id != case.case_id:
            raise ValueError("an outcome belongs to another case")
        if isinstance(outcome, Refusal):
            continue
        ids = tuple(person.person_id for person in case.household.people)
        if tuple(outcome.person_ids) != ids:
            raise ValueError("an outcome's person_ids differ from its case")
        amounts = outcome.potential_federal_ssi
        if len(amounts) != len(ids) or not all(map(math.isfinite, amounts)):
            raise ValueError("an outcome needs one finite amount per person")
    return tuple(outcomes)


def _table(rows: list[tuple], types: Mapping[str, str]) -> pd.DataFrame:
    # Text as objects, so that missing stays None in every pandas version.
    table = pd.DataFrame(rows, columns=list(types), dtype="object")
    return table.astype(dict(types))
