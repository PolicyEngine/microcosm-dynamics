"""The second check's own tests: written from the brief, on invented people.

``by_the_brief`` holds the refusals in the brief's order and the manual's
words (SI 01120.210), without the rule's code.
"""

import functools
import math
from collections import Counter
from dataclasses import fields, replace

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.income_resources.retirement_resources import (
    PeriodicPaymentStatus as Status,
)
from populace_dynamics.income_resources.ssi import contract
from populace_dynamics.income_resources.ssi.account_values import (
    AccountFacts,
    value_account,
    value_case,
)
from populace_dynamics.income_resources.ssi.person_status import (
    age_status,
    count_people,
    run_counted,
)
from populace_dynamics.income_resources.ssi.records import (
    BatchResult,
    MaritalUnit,
    Refusal,
    RetirementAccount,
    SSIResult,
)
from populace_dynamics.income_resources.ssi.runner import prepare

from .ssi_invented import invented_case

NAN = float("nan")


class PaysEverybody:
    """Refuses what ``prepare`` refuses, pays each person 10, 20, ..."""

    def __init__(self):
        self.cases = []
        self.calls = 0

    def run_many(self, cases):
        self.calls += 1
        self.cases += cases
        return BatchResult(tuple(map(self.one, cases)))

    @staticmethod
    def one(case):
        try:
            prepare(case)
        except ValueError as error:
            condition = getattr(error, "condition", "INPUT_CONTRACT_GAP")
            return Refusal(case.case_id, condition, str(error))
        ids = tuple(person.person_id for person in case.household.people)
        amounts = tuple(10.0 * (n + 1) for n in range(len(ids)))
        return SSIResult(
            case.case_id,
            case.period,
            ids,
            (0.0,) * len(ids),
            {"ssi_if_takes_up": amounts},
            (),
            {},
        )


@pytest.fixture(autouse=True)
def contract_read_once(monkeypatch):
    monkeypatch.setattr(
        contract, "load_contract", functools.cache(contract.load_contract)
    )


def singles(case_id, *people):
    """One tax unit of unmarried people: (inputs, accounts) for each."""
    case = invented_case(case_id)
    first = case.household.people[0]
    made = tuple(
        replace(
            first,
            person_id=f"P{n}",
            marital_unit_id=f"M{n}",
            inputs={**first.inputs, "is_tax_unit_head": n == 0, **inputs},
            retirement_accounts=tuple(accounts),
        )
        for n, (inputs, accounts) in enumerate(people)
    )
    return replace(
        case,
        household=replace(
            case.household,
            people=made,
            marital_units=tuple(
                MaritalUnit(p.marital_unit_id, (p.person_id,), {})
                for p in made
            ),
            tax_units={"INVENTED_T": tuple(p.person_id for p in made)},
        ),
    )


def banks(case):
    return [p.inputs["bank_account_assets"] for p in case.household.people]


# --- two worked cases, worked out again by hand
def test_worked_case_one():
    # 4,000 can be withdrawn less the plan's 200; the 600 of taxes don't
    # count: 3,800. With 500 in the bank: 4,300.
    account = RetirementAccount(4_000, True, False, False, 200, 600)
    facts = {"P0": [AccountFacts(4_000, Status.NOT_ELIGIBLE, False)]}
    case = singles("A", ({"age": 65, "bank_account_assets": 500}, [account]))
    valued = value_case(case, facts)
    assert banks(valued.case) == [4_300]
    by_hand = singles("A", ({"age": 65, "bank_account_assets": 4_300}, []))
    assert prepare(valued.case) == prepare(by_hand)
    for change, name in (
        ({"age": 64}, "OWNER_UNDER_65"),
        ({"bank_account_assets": -500}, "BANK_ASSETS_INVALID"),
    ):
        inputs = {"age": 65, "bank_account_assets": 500, **change}
        refused = value_case(singles("A", (inputs, [account])), facts)
        assert refused.case is None
        assert refused.refusal.condition == name


def test_worked_case_two():
    # 1,000 - 100 = 900; 0 while still in the job; 0 without access.
    accounts = [
        RetirementAccount(10_000, True, False, False, 100, 0),
        RetirementAccount(5_000, True, False, True, 0, 0),
        RetirementAccount(7_000, False, False, False, 0, 0),
    ]
    facts = [
        AccountFacts(amount, Status.NOT_ELIGIBLE, False)
        for amount in (1_000, 5_000, 0)
    ]
    case = singles("A", ({"age": 68, "bank_account_assets": 600}, accounts))
    valued = value_case(case, {"P0": facts})
    assert [value.countable_value for value in valued.accounts] == [900, 0, 0]
    assert banks(valued.case) == [1_500]


# --- an ordinary case that the brief doesn't name
def test_two_owners_in_one_home_keep_their_own_accounts():
    owned = [
        RetirementAccount(800, True, False, False, 50, 0),
        RetirementAccount(300, True, True, False, 0, 30),
        RetirementAccount(900, True, False, True, 100, 0),
    ]
    facts = {
        "P1": [
            AccountFacts(800, Status.DENIED, True),
            AccountFacts(250, Status.RECEIVING, True),
        ],
        "P2": [AccountFacts(900, Status.NOT_ELIGIBLE, True)],
    }
    case = singles(
        "A",
        ({"age": 90, "bank_account_assets": 7}, []),
        ({"age": 67, "bank_account_assets": 100}, owned[:2]),
        ({"age": 71, "bank_account_assets": 200}, owned[2:]),
    )
    runner = PaysEverybody()
    run = run_counted([case], [facts], runner)
    assert banks(runner.cases[0]) == [7, 100 + 750 + 250, 200 + 800]
    rows = run.accounts[["person_id", "account", "countable_value"]]
    assert list(rows.itertuples(index=False, name=None)) == [
        ("P1", 0, 750.0),
        ("P1", 1, 250.0),
        ("P2", 0, 800.0),
    ]
    assert run.people["potential_ssi"].tolist() == [10, 20, 30]


# --- boundaries
@pytest.mark.parametrize(
    ("age", "penalty", "distributions", "expected"),
    [
        (65, 100, 0, 0),
        (65, 99.75, 0, 0.25),
        (65, 101, 0, 0),
        (math.nextafter(65, 0), 0, 0, "OWNER_UNDER_65"),
        (120, 0, 0, 100),
        (125, 0, 0, "ACCOUNT_INPUT_INVALID"),
        (math.nextafter(125, 200), 0, 0, "OWNER_AGE_UNKNOWN"),
        (65, 100, 0.01, 0),
        (65, 99.75, 0.01, "WITHDRAWAL_READING_OPEN"),
    ],
)
def test_boundaries(age, penalty, distributions, expected):
    account = RetirementAccount(100, True, False, False, penalty, 0)
    inputs = {"age": age, "retirement_distributions": distributions}
    person = singles("A", (inputs, [account])).household.people[0]
    facts = AccountFacts(100, Status.NOT_ELIGIBLE, False)
    value = value_account(person, account, facts)
    if isinstance(expected, str):
        assert (value.countable_value, value.refusal) == (None, expected)
    else:
        assert (value.countable_value, value.refusal) == (expected, None)


# --- counts
def test_counts_when_nobody_or_everybody_is_refused():
    good = singles("A", ({"age": 70}, []), ({"age": 80}, []))
    young = singles("B", ({"age": 30}, []), ({"age": 80}, []))
    for cases, conditions in (
        ([good], {None}),
        ([young], {"RULES_ENGINE_GAP"}),
        ([good, young], {None, "RULES_ENGINE_GAP"}),
    ):
        run = run_counted(cases, [{}] * len(cases), PaysEverybody())
        counts = count_people(run.people)
        assert counts["people"].sum() == 2 * len(cases)
        assert {
            None if pd.isna(c) else c for c in counts["condition"]
        } == conditions
    both = count_people(pd.concat([run.people, run.people]))
    assert both["people"].sum() == 8


# --- the property: an oracle from the brief's words
def unknown(value):
    return value is None or value is pd.NA or value != value


def number(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def by_the_brief(inputs, account, facts):
    age = inputs.get("age")
    if not number(age) or not 0 <= age <= 125:
        return "OWNER_AGE_UNKNOWN"
    if age < 65:
        return "OWNER_UNDER_65"
    a, f = account, facts
    known = [getattr(a, field.name) for field in fields(a)]
    if f is not None:
        known += [f.withdrawable, f.periodic_status, f.separated_from_employer]
    if any(map(unknown, known)):
        return "ACCOUNT_FACT_UNKNOWN"
    if f is None:
        return "ACCOUNT_FACTS_CONFLICT"
    entitled = f.periodic_status in (
        Status.RECEIVING,
        Status.ELIGIBLE_ELECTION_UNRESOLVED,
    )
    if a.periodic_payment_eligible != entitled:
        return "ACCOUNT_FACTS_CONFLICT"
    if f.withdrawable > 0 and not a.lump_sum_access:
        return "ACCOUNT_FACTS_CONFLICT"
    if f.periodic_status == Status.ELIGIBLE_ELECTION_UNRESOLVED:
        return "PERIODIC_BENEFIT_NOT_SETTLED"
    amounts = (a.balance, a.withdrawal_penalty, a.taxes, f.withdrawable)
    if (
        not all(number(x) and x >= 0 for x in amounts)
        or f.withdrawable > a.balance
        or age > 120
    ):
        return "ACCOUNT_INPUT_INVALID"
    bank = inputs.get("bank_account_assets")
    if not number(bank) or bank < 0:
        return "BANK_ASSETS_INVALID"
    bound = a.employment_exit_required and not f.separated_from_employer
    value = 0
    if a.lump_sum_access and not bound:
        value = max(f.withdrawable - a.withdrawal_penalty, 0)
    paid = inputs.get("retirement_distributions")
    if value > 0 and number(paid) and paid > 0:
        return "WITHDRAWAL_READING_OPEN"
    return value


def drawn(draw, number_of_case):
    def one_of(usual, *odd):
        """Usually a usual answer; one time in thirty an odd one."""
        pick = odd if odd and draw.random() < 1 / 30 else usual
        return pick[draw.integers(len(pick))]

    people, facts = [], {}
    for n in range(int(draw.integers(1, 4))):
        inputs = {
            "age": one_of([65, 66.5, 70, 80, 120], 64, 9, None, NAN, 123, 130),
            "bank_account_assets": one_of([0, 500, 80.5], -1, None, NAN, True),
            "retirement_distributions": one_of([0, 0, 0, 40], None, NAN),
        }
        accounts, given = [], []
        for _ in range(int(draw.integers(0, 4))):
            balance = int(draw.integers(0, 5_000))
            access = bool(draw.random() < 0.8)
            status = one_of(
                [Status.NOT_ELIGIBLE, Status.RECEIVING, Status.DENIED],
                Status.ELIGIBLE_ELECTION_UNRESOLVED,
                None,
            )
            entitled = status in (
                Status.RECEIVING,
                Status.ELIGIBLE_ELECTION_UNRESOLVED,
            )
            accounts.append(
                RetirementAccount(
                    one_of([balance], None, -1, NAN),
                    one_of([access], None),
                    one_of([entitled], not entitled, None),
                    one_of([True, False], None),
                    one_of([0, 100, 700.25], None, -1, NAN),
                    one_of([0, 60], None, -1, NAN),
                )
            )
            part = int(balance * draw.random()) if access else 0
            given.append(
                AccountFacts(
                    one_of([part], None, NAN, 6_000, 1, -1),
                    status,
                    one_of([True, False], None),
                )
            )
        if draw.random() < 1 / 30:
            given = given[1:]
        people.append((inputs, accounts))
        facts[f"P{n}"] = given
    name = f"C{number_of_case}" if draw.random() < 0.95 else "C_TWIN"
    return singles(name, *people), facts


def test_drawn_cases_follow_the_brief():
    draw = np.random.default_rng(65_01120_210)
    cases, facts = zip(*(drawn(draw, n) for n in range(400)), strict=True)
    runner = PaysEverybody()
    run = run_counted(cases, facts, runner)
    assert runner.calls == 1
    twins = Counter(case.case_id for case in cases)
    handed = {case.case_id: case for case in runner.cases}
    assert len(handed) == len(runner.cases)
    accounts, people, seen = [], [], Counter()
    for index, (case, given) in enumerate(zip(cases, facts, strict=True)):
        reasons, sums = [], []
        for person in case.household.people:
            owned, known = person.retirement_accounts, given[person.person_id]
            matched = known
            if len(known) != len(owned):
                matched = [None] * len(owned)
            total = person.inputs["bank_account_assets"]
            for position, (account, fact) in enumerate(
                zip(owned, matched, strict=True)
            ):
                got = by_the_brief(person.inputs, account, fact)
                refused = isinstance(got, str)
                seen[got if refused else "value"] += 1
                accounts.append(
                    (
                        index,
                        person.person_id,
                        position,
                        None if refused else got,
                        got if refused else None,
                    )
                )
                if refused:
                    reasons.append(got)
                else:
                    total += got
            sums.append(total)
        if twins[case.case_id] > 1:
            condition = "INPUT_CONTRACT_GAP"
            assert case.case_id not in handed
        elif reasons:
            condition = reasons[0]
            assert case.case_id not in handed
        else:
            sent = handed[case.case_id]
            for bank, total in zip(banks(sent), sums, strict=True):
                assert bank == total or unknown(total) and unknown(bank)
            assert not any(
                p.retirement_accounts for p in sent.household.people
            )
            outcome = PaysEverybody.one(sent)
            condition = getattr(outcome, "condition", None)
        for n, person in enumerate(case.household.people):
            people.append(
                (
                    index,
                    case.case_id,
                    person.person_id,
                    age_status(person).value,
                    "computed" if condition is None else "refused",
                    condition,
                    10.0 * (n + 1) if condition is None else None,
                )
            )

    def plain(table):
        return [
            tuple(None if pd.isna(x) else x for x in row)
            for row in table.itertuples(index=False, name=None)
        ]

    columns = ["case_index", "person_id", "account"]
    columns += ["countable_value", "refusal"]
    assert plain(run.accounts[columns]) == accounts
    assert plain(run.people) == people
    assert count_people(run.people)["people"].sum() == len(people)
    assert len(seen) == 9, seen
    computed = sum(row[4] == "computed" for row in people)
    assert 100 < computed < len(people) - 100
