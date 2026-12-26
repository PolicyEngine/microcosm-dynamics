"""Everybody in the SSI cases is counted, on invented people only."""

import functools
import json
import math
from collections import Counter
from dataclasses import replace
from fractions import Fraction

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.income_resources.retirement_resources import (
    PeriodicPaymentStatus,
)
from populace_dynamics.income_resources.ssi import contract, parameters
from populace_dynamics.income_resources.ssi.account_values import (
    WITHDRAWAL_RULE,
    AccountFacts,
)
from populace_dynamics.income_resources.ssi.person_status import (
    AgeStatus,
    age_status,
    count_people,
    count_rules,
    run_counted,
)
from populace_dynamics.income_resources.ssi.records import (
    BatchResult,
    Case,
    MaritalUnit,
    Refusal,
    RetirementAccount,
    SSIResult,
)
from populace_dynamics.income_resources.ssi.runner import SSIRunner, prepare
from populace_dynamics.income_resources.ssi.year_overrides import (
    year_overrides,
)

from .ssi_invented import invented_case

NOT_ELIGIBLE = PeriodicPaymentStatus.NOT_ELIGIBLE
POTENTIAL = (1_200.0, 0.0, 36.0)
# Four in five drawn people are 65 or over.
DRAWN_AGES = [66, 70, 75, 81] * 3 + [40, 9, None]


class InventedRunner:
    """Refuses what ``prepare`` refuses and pays the others.

    Nobody takes the potential amount up, so the two amounts differ.
    """

    def __init__(self):
        self.calls = []

    def run_many(self, cases):
        self.calls.append(list(cases))
        return BatchResult(tuple(self.outcome(case) for case in cases))

    @property
    def case_ids(self):
        return [[case.case_id for case in call] for call in self.calls]

    @staticmethod
    def outcome(case):
        try:
            prepare(case)
        except ValueError as error:
            condition = getattr(error, "condition", "INPUT_CONTRACT_GAP")
            return Refusal(case.case_id, condition, str(error))
        ids = tuple(person.person_id for person in case.household.people)
        return SSIResult(
            case.case_id,
            case.period,
            ids,
            (0.0,) * len(ids),
            {"ssi_if_takes_up": POTENTIAL[: len(ids)]},
            (),
            {},
        )


@pytest.fixture
def contract_read_once(monkeypatch):
    """``prepare`` reads the contract's file about nine times a case."""
    monkeypatch.setattr(
        contract, "load_contract", functools.cache(contract.load_contract)
    )


def an_account(balance, **changes):
    return replace(
        RetirementAccount(balance, True, False, False, 0, 0), **changes
    )


def the_facts(withdrawable, withdrawals=0):
    return AccountFacts(withdrawable, NOT_ELIGIBLE, False, withdrawals)


def with_accounts(case, *accounts):
    first, *others = case.household.people
    first = replace(first, retirement_accounts=accounts)
    household = replace(case.household, people=(first, *others))
    return replace(case, household=household)


def one_home(case_id, *ages, accounts=()):
    """People in one tax unit, none of them married to another."""
    case = invented_case(case_id)
    first = case.household.people[0]
    people = tuple(
        replace(
            first,
            person_id=f"INVENTED_{position}",
            marital_unit_id=f"INVENTED_M{position}",
            inputs={
                **first.inputs,
                "age": age,
                "is_tax_unit_head": position == 0,
            },
            retirement_accounts=tuple(accounts) if position == 0 else (),
        )
        for position, age in enumerate(ages)
    )
    household = replace(
        case.household,
        people=people,
        marital_units=tuple(
            MaritalUnit(person.marital_unit_id, (person.person_id,), {})
            for person in people
        ),
        tax_units={"INVENTED_T": tuple(person.person_id for person in people)},
    )
    return replace(case, household=household)


@pytest.mark.parametrize(
    ("age", "expected"),
    [
        (65, "aged_65_or_over"),
        (np.float64(65), "aged_65_or_over"),
        (125, "aged_65_or_over"),
        (64.99, "under_65_unsupported"),
        (0, "under_65_unsupported"),
        (-0.5, "age_unknown"),
        (125.5, "age_unknown"),
        (None, "age_unknown"),
        (True, "age_unknown"),
        (np.bool_(True), "age_unknown"),
        (float("nan"), "age_unknown"),
        (float("inf"), "age_unknown"),
        (10**400, "age_unknown"),
        ("70", "age_unknown"),
        (np.timedelta64(70, "ns"), "age_unknown"),
        (np.ma.masked, "age_unknown"),
    ],
)
def test_age_status(age, expected):
    person = invented_case(age=age).household.people[0]
    assert age_status(person) == AgeStatus(expected)


def test_a_missing_age_is_unknown():
    person = invented_case().household.people[0]
    inputs = dict(person.inputs)
    del inputs["age"]
    status = age_status(replace(person, inputs=inputs))
    assert status is AgeStatus.AGE_UNKNOWN


@pytest.mark.parametrize("name", ["is_blind", "meets_ssi_disability_criteria"])
def test_blindness_and_disability_change_nothing(name):
    person = invented_case(age=40, **{name: True}).household.people[0]
    assert age_status(person) is AgeStatus.UNDER_65_UNSUPPORTED


def test_everybody_is_counted_once():
    cases = [
        invented_case("INVENTED_COUPLE", couple=True),
        with_accounts(invented_case("INVENTED_75", age=75), an_account(4_000)),
        one_home("INVENTED_HOME", 80, 40, 10),
        invented_case("INVENTED_NO_AGE", age=None),
    ]
    runner = InventedRunner()
    run = run_counted(
        cases, [{}, {"INVENTED_P": [the_facts(None)]}, {}, {}], runner
    )
    assert runner.case_ids == [
        ["INVENTED_COUPLE", "INVENTED_HOME", "INVENTED_NO_AGE"]
    ]
    assert run.batch.denominator == 4
    assert run.batch.refusal_counts == {
        "ACCOUNT_FACT_UNKNOWN": 1,
        "RULES_ENGINE_GAP": 1,
        "INPUT_CONTRACT_GAP": 1,
    }
    assert [outcome.case_id for outcome in run.batch.outcomes] == [
        case.case_id for case in cases
    ]

    people = run.people
    assert list(people.columns) == [
        "case_index",
        "case_id",
        "person_id",
        "status",
        "outcome",
        "condition",
        "potential_ssi",
        "rule",
        "not_income",
    ]
    assert people["not_income"].isna().tolist() == [False] * 2 + [True] * 5
    assert people["case_index"].tolist() == [0, 0, 1, 2, 2, 2, 3]
    assert people["outcome"].tolist() == ["computed"] * 2 + ["refused"] * 5
    assert people["potential_ssi"].tolist()[:2] == [1_200, 0]
    assert people["potential_ssi"].isna().tolist() == [False] * 2 + [True] * 5
    assert people["condition"].isna().tolist() == [True] * 2 + [False] * 5

    counts = count_people(people)
    assert list(counts.columns) == ["status", "outcome", "condition", "people"]
    assert counts["people"].sum() == 7
    found = {
        (status, outcome, None if pd.isna(condition) else condition): number
        for status, outcome, condition, number in counts.itertuples(
            index=False, name=None
        )
    }
    assert found == {
        ("aged_65_or_over", "computed", None): 2,
        ("aged_65_or_over", "refused", "ACCOUNT_FACT_UNKNOWN"): 1,
        ("aged_65_or_over", "refused", "RULES_ENGINE_GAP"): 1,
        ("under_65_unsupported", "refused", "RULES_ENGINE_GAP"): 2,
        ("age_unknown", "refused", "INPUT_CONTRACT_GAP"): 1,
    }

    assert list(run.accounts.columns) == [
        "case_index",
        "person_id",
        "account",
        "countable_value",
        "reason",
        "refusal",
        "detail",
        "rule",
        "not_income",
    ]
    (row,) = run.accounts.itertuples(index=False)
    assert (row.case_index, row.person_id, row.account) == (1, "INVENTED_P", 0)
    assert row.refusal == "ACCOUNT_FACT_UNKNOWN"
    assert pd.isna(row.countable_value) and pd.isna(row.reason)
    assert "withdrawable" in row.detail


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
def test_a_twin_is_refused_although_its_double_never_reaches_the_runner(order):
    twins = [
        (with_accounts(invented_case("INVENTED_TWIN"), an_account(900)), 900),
        (with_accounts(invented_case("INVENTED_TWIN"), an_account(900)), None),
    ]
    twins = [twins[position] for position in order]
    alone = (
        with_accounts(invented_case("INVENTED_ALONE"), an_account(70)),
        70,
    )
    cases, withdrawable = zip(*twins, alone, strict=True)
    runner = InventedRunner()
    run = run_counted(
        cases,
        [{"INVENTED_P": [the_facts(amount)]} for amount in withdrawable],
        runner,
    )
    assert runner.case_ids == [["INVENTED_ALONE"]]
    assert run.batch.refusal_counts == {"INPUT_CONTRACT_GAP": 2}
    assert run.people["outcome"].tolist() == ["refused"] * 2 + ["computed"]
    known, unknown = order.index(0), order.index(1)
    assert run.accounts["countable_value"][known] == 900
    assert run.accounts["refusal"][unknown] == "ACCOUNT_FACT_UNKNOWN"


def test_the_runner_gets_the_value_and_not_the_account():
    runner = InventedRunner()
    case = with_accounts(
        invented_case(bank_account_assets=500), an_account(4_000)
    )
    run = run_counted([case], [{"INVENTED_P": [the_facts(3_000)]}], runner)
    ((handed,),) = runner.calls
    (person,) = handed.household.people
    assert person.inputs["bank_account_assets"] == 3_500
    assert person.retirement_accounts == ()
    assert run.accounts["countable_value"].tolist() == [3_000]
    assert run.accounts["reason"].tolist() == ["available_lump_sum"]
    assert run.accounts["refusal"].isna().all()


def amounts_of(year):
    """INVENTED monthly amounts that carry their year."""
    return year_overrides(
        parameters.ProjectedParameters(
            year,
            parameters.annual_amount(12 * 1_043),
            parameters.annual_amount(12 * 1_565),
            parameters.annual_amount(6_000),
        )
    )


def test_a_case_runs_with_the_amounts_of_its_own_year_only():
    """Three homes of 2028, each with an account of 900."""
    given = {
        "INVENTED_2028": amounts_of(2028),
        "INVENTED_2027": amounts_of(2027),
        "INVENTED_PLAIN": dict(amounts_of(2028)),
    }
    cases = [
        replace(
            with_accounts(invented_case(case_id), an_account(900)),
            period=2028,
            parameter_overrides=overrides,
        )
        for case_id, overrides in given.items()
    ]
    facts = [{"INVENTED_P": [the_facts(900)]}] * 3
    runner = InventedRunner()
    run = run_counted(cases, facts, runner)
    people = run.people
    assert people["outcome"].tolist() == ["computed", "refused", "refused"]
    assert people["condition"].tolist()[1:] == [
        "AMOUNTS_OF_ANOTHER_YEAR",
        "AMOUNTS_WITHOUT_YEAR",
    ]
    assert people["potential_ssi"].isna().tolist() == [False, True, True]
    assert count_people(people)["people"].sum() == 3
    # The value moves, and the amounts keep their year on the way.
    handed = runner.calls[0][0]
    assert handed.parameter_overrides.year == 2028
    job = prepare(handed)[0]
    assert job["year"] == 2028
    assert job["reform"]["gov.ssa.ssi.amount.individual"] == 1_043


def test_a_case_without_amounts_still_asks_for_the_programs_own():
    given = invented_case()
    case = Case(
        given.case_id,
        given.population,
        2028,
        given.household,
        given.timing,
        enabled_assumptions=given.enabled_assumptions,
    )
    case = with_accounts(case, an_account(900))
    runner = InventedRunner()
    run = run_counted([case], [{"INVENTED_P": [the_facts(900)]}], runner)
    assert run.people["outcome"].tolist() == ["computed"]
    assert prepare(runner.calls[0][0])[0]["reform"] == {}


def test_accounts_are_listed_with_their_own_owner():
    case = one_home("INVENTED_HOME", 80, 70, 66)
    people = tuple(
        replace(
            person,
            retirement_accounts=(an_account(balance),) * count,
            inputs={**person.inputs, "retirement_distributions": taken},
        )
        for person, balance, count, taken in zip(
            case.household.people,
            (900, 40, 3),
            (1, 0, 2),
            (90, 0, 4),
            strict=True,
        )
    )
    case = replace(case, household=replace(case.household, people=people))
    facts = {
        "INVENTED_0": [the_facts(900, 90)],
        "INVENTED_2": [the_facts(3, 3), the_facts(2, 1)],
    }
    run = run_counted([case], [facts], InventedRunner())
    columns = ["person_id", "account", "countable_value", "not_income"]
    assert list(run.accounts[columns].itertuples(index=False, name=None)) == [
        ("INVENTED_0", 0, 900, 90),
        ("INVENTED_2", 0, 3, 3),
        ("INVENTED_2", 1, 2, 1),
    ]
    assert run.accounts["rule"].tolist() == [WITHDRAWAL_RULE] * 3
    assert run.people["not_income"].tolist() == [90, 0, 4]
    assert run.people["rule"].tolist() == [
        WITHDRAWAL_RULE,
        None,
        WITHDRAWAL_RULE,
    ]


def withdrawing(case_id, taken, accounts_say, **inputs):
    """Somebody who took money out of an account of 900."""
    case = invented_case(case_id, retirement_distributions=taken, **inputs)
    facts = {"INVENTED_P": [the_facts(900, accounts_say)]}
    return with_accounts(case, an_account(900)), facts


def test_the_run_counts_whom_the_withdrawal_rule_touches():
    """Two of four people: 300 + 45 dollars are no income."""
    pairs = [
        withdrawing("INVENTED_1", 300, 300),
        withdrawing("INVENTED_2", 45, 45),
        withdrawing("INVENTED_NONE", 0, 0),
        withdrawing("INVENTED_UNSOURCED", 80, 0),
        # The rule applies to the account, but the runner refuses the case.
        withdrawing("INVENTED_STOCKS", 70, 70, stock_assets=-1),
    ]
    cases, facts = zip(*pairs, strict=True)
    runner = InventedRunner()
    run = run_counted(cases, facts, runner)
    handed = [
        case.household.people[0].inputs["retirement_distributions"]
        for case in runner.calls[0]
    ]
    assert handed == [0, 0, 0, 0]
    assert run.people["condition"].tolist() == [
        None,
        None,
        None,
        "WITHDRAWALS_NOT_MATCHED",
        "INPUT_CONTRACT_GAP",
    ]
    rule = WITHDRAWAL_RULE
    assert run.people["rule"].tolist() == [rule, rule, None, None, None]
    assert run.accounts["rule"].tolist() == [rule, rule, None, None, rule]
    counted = count_rules(run.people)
    assert counted.to_dict("records") == [
        {"rule": rule, "people": 2, "not_income": 345}
    ]
    nobody = count_rules(run.people[2:])
    assert nobody.to_dict("records") == [
        {"rule": rule, "people": 0, "not_income": 0}
    ]


def test_the_project_runner_fits():
    """Without its interpreter it refuses the case that it would work out."""
    runner = SSIRunner("/INVENTED_ABSENT_INTERPRETER")
    cases = [invented_case("INVENTED_70"), one_home("INVENTED_40", 40)]
    run = run_counted(cases, [{}, {}], runner)
    assert run.batch.refusal_counts == {"RULES_ENGINE_GAP": 2}
    assert runner.accounting.attempted == 2
    assert run.people["potential_ssi"].isna().all()


@pytest.mark.parametrize("cases", [[], [one_home("INVENTED_EMPTY")]])
def test_nobody_gives_empty_tables_with_every_column(cases):
    run = run_counted(cases, [{} for _ in cases], InventedRunner())
    assert run.batch.denominator == len(cases)
    assert (len(run.people), run.people.shape[1]) == (0, 9)
    assert (len(run.accounts), run.accounts.shape[1]) == (0, 9)
    counts = count_people(run.people)
    assert list(counts.columns) == ["status", "outcome", "condition", "people"]
    assert len(counts) == 0


@pytest.mark.parametrize("facts", [[], [{}, {}, {}]])
def test_cases_and_facts_of_unequal_length_stop_everything(facts):
    cases = [invented_case("INVENTED_1"), invented_case("INVENTED_2")]
    runner = InventedRunner()
    with pytest.raises(ValueError, match="one mapping of facts per case"):
        run_counted(cases, facts, runner)
    assert runner.calls == []


# Each mistake, with the words of the check that has to catch it.
MISMATCHES = {
    "one_too_few": ("differ in number", lambda first, second: (first,)),
    "one_too_many": (
        "differ in number",
        lambda first, second: (first, second, first),
    ),
    "another_order": (
        "belongs to another case",
        lambda first, second: (second, first),
    ),
    "a_refusal_of_another_case": (
        "belongs to another case",
        lambda first, second: (
            first,
            Refusal(first.case_id, "INPUT_CONTRACT_GAP", "invented"),
        ),
    ),
    "no_outcome": (
        "isn't an SSIResult or a Refusal",
        lambda first, second: (None, second),
    ),
    "people_swapped": (
        "person_ids differ",
        lambda first, second: (
            replace(first, person_ids=first.person_ids[::-1]),
            second,
        ),
    ),
    "an_amount_missing": (
        "one finite amount per person",
        lambda first, second: (
            replace(first, intermediate={"ssi_if_takes_up": (1.0,)}),
            second,
        ),
    ),
    "an_amount_not_a_number": (
        "one finite amount per person",
        lambda first, second: (
            replace(first, intermediate={"ssi_if_takes_up": (1.0, math.nan)}),
            second,
        ),
    ),
    "no_amounts": (
        "one finite amount per person",
        lambda first, second: (replace(first, intermediate={}), second),
    ),
    "another_year": (
        "for another year",
        lambda first, second: (first, replace(second, period=2027)),
    ),
    **{
        f"an_amount_of_{amount!r}": (
            "one finite amount per person",
            lambda first, second, amount=amount: (
                replace(
                    first, intermediate={"ssi_if_takes_up": (1.0, amount)}
                ),
                second,
            ),
        )
        for amount in (None, "36", -0.01, True)
    },
    **{
        f"a_refusal_because_of_{condition!r}": (
            "a refusal needs a condition",
            lambda first, second, condition=condition: (
                Refusal(first.case_id, condition, "invented"),
                second,
            ),
        )
        for condition in (None, "", " ")
    },
}


@pytest.mark.parametrize("mismatch", MISMATCHES)
def test_outcomes_that_do_not_match_the_cases_stop_everything(mismatch):
    words, change = MISMATCHES[mismatch]

    class Mistaken(InventedRunner):
        def run_many(self, cases):
            return BatchResult(change(*super().run_many(cases).outcomes))

    # The two couples have the same person IDs, so only the case IDs can
    # tell that their outcomes changed places.
    cases = [
        invented_case("INVENTED_1", couple=True),
        invented_case("INVENTED_2", couple=True),
    ]
    with pytest.raises(ValueError, match=words):
        run_counted(cases, [{}, {}], Mistaken())


def test_a_runner_has_to_return_a_batch():
    class Silent(InventedRunner):
        def run_many(self, cases):
            return None

    with pytest.raises(ValueError, match="BatchResult"):
        run_counted([invented_case()], [{}], Silent())


def test_amounts_are_read_once():
    """A runner may hand over amounts that can be read only once."""

    class Once(InventedRunner):
        def run_many(self, cases):
            (outcome,) = super().run_many(cases).outcomes
            amounts = {"ssi_if_takes_up": iter((1_200.0, 36.0))}
            return BatchResult((replace(outcome, intermediate=amounts),))

    run = run_counted([invented_case(couple=True)], [{}], Once())
    assert run.people["potential_ssi"].tolist() == [1_200, 36]


def test_a_runner_may_use_up_its_list_of_cases():
    class Emptying(InventedRunner):
        def run_many(self, cases):
            batch = super().run_many(cases)
            cases.clear()
            return batch

    cases = [invented_case("INVENTED_1"), invented_case("INVENTED_2")]
    run = run_counted(cases, [{}, {}], Emptying())
    assert run.people["outcome"].tolist() == ["computed"] * 2


def test_a_number_that_json_cannot_hold_stops_nobody_else():
    """The project's runner writes all cases of a batch in one go."""

    class Writing(InventedRunner):
        def run_many(self, cases):
            json.dumps([prepare(case)[0] for case in cases])
            return super().run_many(cases)

    cases = [
        invented_case("INVENTED_1", social_security=Fraction(1_200)),
        invented_case("INVENTED_2", social_security=1_200),
    ]
    run = run_counted(cases, [{}, {}], Writing())
    assert run.people["condition"].tolist() == ["INPUT_CONTRACT_GAP", None]
    assert run.people["outcome"].tolist() == ["refused", "computed"]


def test_only_the_people_table_can_be_counted():
    run = run_counted([invented_case()], [{}], InventedRunner())
    for count, wrong in (
        (count_people, run),
        (count_people, run.accounts),
        (count_rules, run),
        (count_rules, count_people(run.people)),
    ):
        with pytest.raises(ValueError, match="CountedRun.people"):
            count(wrong)


def drawn_case(draw, number):
    """Some repeated case IDs, unknown ages and facts, and young people."""
    ages = [
        DRAWN_AGES[draw.integers(len(DRAWN_AGES))]
        for _ in range(draw.integers(1, 4))
    ]
    balances = draw.integers(1, 9_000, size=draw.integers(0, 4))
    taken = [int(balance) // draw.integers(2, 9) for balance in balances]
    facts = [
        the_facts(
            None if draw.random() < 0.1 else int(balance) // 2, withdrawals
        )
        for balance, withdrawals in zip(balances, taken, strict=True)
    ]
    if draw.random() < 0.1:
        number = 0
    case = one_home(
        f"INVENTED_{number}",
        *ages,
        accounts=[an_account(int(balance)) for balance in balances],
    )
    first, *others = case.household.people
    first = replace(
        first, inputs={**first.inputs, "retirement_distributions": sum(taken)}
    )
    household = replace(case.household, people=(first, *others))
    case = replace(case, household=household)
    return case, {"INVENTED_0": facts}


def test_drawn_cases_lose_nobody_in_any_order(contract_read_once):
    draw = np.random.default_rng(20_261_224)
    cases, facts = zip(
        *(drawn_case(draw, number) for number in range(500)), strict=True
    )
    run = run_counted(cases, facts, InventedRunner())
    people = [
        (index, person.person_id)
        for index, case in enumerate(cases)
        for person in case.household.people
    ]
    accounts = [
        (index, person.person_id, position)
        for index, case in enumerate(cases)
        for person in case.household.people
        for position in range(len(person.retirement_accounts))
    ]
    keys = ["case_index", "person_id"]
    assert list(run.people[keys].itertuples(index=False, name=None)) == people
    keys.append("account")
    assert (
        list(run.accounts[keys].itertuples(index=False, name=None)) == accounts
    )
    assert run.batch.denominator == 500
    refused = run.people["outcome"] == "refused"
    assert 100 < refused.sum() < len(people) - 100
    assert (run.people["potential_ssi"].isna() == refused).all()
    assert (run.people["condition"].notna() == refused).all()
    assert (run.people["not_income"].isna() == refused).all()
    assert 50 < count_rules(run.people)["people"][0] < (~refused).sum()
    counts = count_people(run.people)
    assert counts["people"].sum() == len(people)
    assert counts.groupby("status")["people"].sum().to_dict() == Counter(
        run.people["status"]
    )

    order = draw.permutation(500)
    shuffled = run_counted(
        [cases[index] for index in order],
        [facts[index] for index in order],
        InventedRunner(),
    )
    for name in ("people", "accounts"):
        table = getattr(shuffled, name)
        table = (
            table.assign(case_index=order[table["case_index"]])
            .sort_values("case_index", kind="stable")
            .reset_index(drop=True)
        )
        pd.testing.assert_frame_equal(table, getattr(run, name))
    pd.testing.assert_frame_equal(count_people(shuffled.people), counts)


def test_a_runner_without_outcomes_or_person_ids_is_refused_by_name():
    class Nameless(InventedRunner):
        def run_many(self, cases):
            (outcome,) = super().run_many(cases).outcomes
            return BatchResult((replace(outcome, person_ids=None),))

    class Empty(InventedRunner):
        def run_many(self, cases):
            return BatchResult(None)

    for runner, words in (
        (Nameless(), "person_ids differ"),
        (Empty(), "BatchResult"),
    ):
        with pytest.raises(ValueError, match=words):
            run_counted([invented_case()], [{}], runner)
