"""Households that the pinned engine gets wrong end in a refusal.

Every household is invented and no rules engine runs. Where a test needs an
engine's result, it hands the runner an invented one. What each check should
stop is written out here, apart from the runner's own conditions, so that a
check that is too wide shows as well as one that is too narrow.
"""

import json
import sys
from collections import Counter
from contextlib import contextmanager
from dataclasses import replace
from fractions import Fraction
from itertools import combinations, product
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from populace_dynamics.income_resources.ssi import runner as runner_module
from populace_dynamics.income_resources.ssi.contract import (
    CONTRACT_PATH,
    ContractRefusal,
    load_contract,
)
from populace_dynamics.income_resources.ssi.example_outcomes import (
    MonthlyAmounts,
    Outcome,
    Refused,
    read_engine_result,
    tally,
)
from populace_dynamics.income_resources.ssi.pinning import load_pin
from populace_dynamics.income_resources.ssi.records import (
    Accounting,
    CountedRefusal,
    MaritalUnit,
    Person,
    Refusal,
    RetirementAccount,
    SSIResult,
)
from populace_dynamics.income_resources.ssi.runner import (
    OUTPUTS,
    SSIRunner,
    prepare,
)
from populace_dynamics.income_resources.ssi.worked_examples import (
    build_case,
    load_examples,
)

from .ssi_invented import INVENTED_INPUTS, invented_case

CONTRACT = load_contract()
PERSON_ROWS = {
    row["name"]: row for row in CONTRACT["rows"] if row["entity"] == "Person"
}
EXAMPLES = load_examples()
BY_KEY = {example.key: example for example in EXAMPLES.examples}

# Each check's text, by the name that the worked examples give it.
TEXT = {
    "immigration": "Immigration status needs facts the contract lacks",
    "negative_income": "Negative unearned income unsupported",
    "interest": "Interest and dividend exclusion absent",
    "veterans_benefits": "Veterans benefit basis unrecorded",
    "withdrawal": "Retirement withdrawal source unrecorded",
    "food_2024": "Food rule changes during 2024",
    "shelter_inputs": "Spouses' shelter inputs differ",
    "joint_income": "Joint income test absent with one spouse in a facility",
    "minimum": "Positive benefit below the one-dollar minimum",
}
LATE = ("joint_income", "minimum")
EARLY = tuple(name for name in TEXT if name not in LATE)
# The worked examples that each check stops.
STOPS = {
    "immigration": {"C5a", "C5b", "C11", "C12"},
    "negative_income": {"C2"},
    "interest": {"C1"},
    "veterans_benefits": {"C3"},
    "withdrawal": {"C6"},
    "food_2024": {"C9"},
    "shelter_inputs": {"C7"},
    "joint_income": {"C10", "C13"},
    "minimum": {"C8"},
}
# The version of policyengine-us that repairs the fault behind a refusal.
# No released version is known to repair the others.
#
# The two repairs need care when the pin moves. The one for food goes by the
# month of payment, while C9's answers go by the month of the income.
REPAIRED_IN = {"interest": "2.185.1", "food_2024": "2.116.21"}

FACILITY = "ssi_lives_in_medical_treatment_facility"
MEDICAID_PAYS = "ssi_medicaid_pays_majority_of_care"
FACILITY_RATE = {FACILITY: True, MEDICAID_PAYS: True}
IN_FACILITY = FACILITY_RATE | {"is_in_medicaid_facility": True}
FOOD = "ssi_receives_food_from_others"
MEALS = "ssi_others_pay_all_meals"
UNEARNED = (
    "alimony_income",
    "child_support_received",
    "disability_benefits",
    "dividend_income",
    "financial_assistance",
    "gi_cash_assistance",
    "interest_income",
    "pension_income",
    "rental_income",
    "retirement_distributions",
    "social_security",
    "survivor_benefits",
    "unemployment_compensation",
    "veterans_benefits",
    "workers_compensation",
)
EARNED = (
    "employment_income",
    "self_employment_income",
    "sstb_self_employment_income",
)
# One value for each shelter input that differs from the invented default.
SHELTER = {
    "ssi_lives_in_another_persons_household": True,
    MEALS: True,
    "ssi_receives_outside_shelter_support": True,
    "ssi_receives_shelter_from_others_in_household": True,
    "ssi_shelter_support_value": 1200,
}


@pytest.fixture(autouse=True)
def contract_read_once():
    """The contract is read again for every person; once is enough here."""
    with patch(
        "populace_dynamics.income_resources.ssi.contract.load_contract",
        return_value=CONTRACT,
    ):
        yield


# Invented households --------------------------------------------------------


def household(people, units, tax_units=None, *, year=2026, name="INVENTED"):
    """A case of people, given as changed inputs, by marital unit.

    ``units`` and ``tax_units`` hold positions in ``people``. A tax unit's
    first member heads it, and its second is the spouse.
    """
    tax_units = units if tax_units is None else tax_units

    def group_of(groups, position):
        return next(n for n, unit in enumerate(groups) if position in unit)

    members = tuple(
        Person(
            f"P{position}",
            f"M{group_of(units, position)}",
            f"T{group_of(tax_units, position)}",
            {
                **INVENTED_INPUTS,
                "is_tax_unit_head": any(
                    unit[0] == position for unit in tax_units
                ),
                "is_tax_unit_spouse": any(
                    position in unit[1:] for unit in tax_units
                ),
                **inputs,
            },
            (),
        )
        for position, inputs in enumerate(people)
    )
    base = invented_case(name)
    return replace(
        base,
        period=year,
        household=replace(
            base.household,
            people=members,
            marital_units=tuple(
                MaritalUnit(f"M{n}", tuple(f"P{p}" for p in unit), {})
                for n, unit in enumerate(units)
            ),
            tax_units={
                f"T{n}": tuple(f"P{p}" for p in unit)
                for n, unit in enumerate(tax_units)
            },
        ),
    )


def single(year=2026, **inputs):
    return household([inputs], [(0,)], year=year)


def couple(first, second, year=2026):
    return household([first, second], [(0, 1)], year=year)


def refusal_of(case):
    """The condition, inputs and text of a refusal, or None."""
    try:
        prepare(case)
    except ContractRefusal as error:
        return error.condition, error.inputs, error.detail
    return None


def refused(name, *inputs):
    """What ``refusal_of`` gives when the named check fires."""
    return "RULES_ENGINE_GAP", inputs, TEXT[name]


def without_checks(*names, table="EARLY_CHECKS"):
    """The runner without the named checks; without any, if none is named."""
    texts = {TEXT[name] for name in names}
    kept = tuple(
        check
        for check in getattr(runner_module, table)
        if names and check[0] not in texts
    )
    return patch.object(runner_module, table, kept)


# Before any calculation -----------------------------------------------------

# A couple and a single person, so that every early check can be met by
# someone whom the older checks let through.
TRIGGERS = {
    "immigration": ({}, {"immigration_status": "REFUGEE"}, 2026),
    "negative_income": ({}, {"rental_income": -1200}, 2026),
    "interest": ({}, {"interest_income": 60}, 2026),
    "veterans_benefits": ({}, {"veterans_benefits": 2400}, 2026),
    "withdrawal": ({}, {"retirement_distributions": 1200}, 2026),
    "food_2024": ({}, {FOOD: True}, 2024),
    "shelter_inputs": (
        {"ssi_receives_outside_shelter_support": True},
        {},
        2026,
    ),
}
NAMED = {
    "immigration": ("immigration_status",),
    "negative_income": ("rental_income",),
    "interest": ("interest_income", "dividend_income"),
    "veterans_benefits": ("veterans_benefits",),
    "withdrawal": ("retirement_distributions",),
    "food_2024": (FOOD,),
    "shelter_inputs": ("ssi_receives_outside_shelter_support",),
}


def triggered(name):
    spouse, other, year = TRIGGERS[name]
    return household([{}, spouse, other], [(0, 1), (2,)], year=year)


def _edit(case, **changes):
    return replace(case, household=replace(case.household, **changes))


def _edit_person(case, position, *, drop=None, accounts=None, **inputs):
    people = list(case.household.people)
    person = people[position]
    values = {**person.inputs, **inputs}
    values.pop(drop, None)
    people[position] = replace(
        person,
        inputs=values,
        retirement_accounts=(
            person.retirement_accounts if accounts is None else accounts
        ),
    )
    return _edit(case, people=tuple(people))


def _edit_units(case, *units):
    """Other marital units, by position; the tax units stay."""
    people = list(case.household.people)
    for n, unit in enumerate(units):
        for p in unit:
            people[p] = replace(people[p], marital_unit_id=f"M{n}")
    return _edit(
        case,
        people=tuple(people),
        marital_units=tuple(
            MaritalUnit(f"M{n}", tuple(f"P{p}" for p in unit), {})
            for n, unit in enumerate(units)
        ),
    )


# Every ``ContractRefusal`` that ``prepare`` could end in before the early
# checks, each as a change to a household that would meet a new check. Only
# "Non-finite inputs" is absent: the checks of each value come before it.
OLDER = {
    "no case ID": lambda c: replace(c, case_id=""),
    "no population": lambda c: replace(c, population=" "),
    "a month": lambda c: replace(c, period="2026-01"),
    "another timing": lambda c: replace(c, timing="monthly"),
    "overrides not a mapping": lambda c: replace(c, parameter_overrides=()),
    "another parameter": lambda c: replace(
        c, parameter_overrides={"gov.irs.invented": 1}
    ),
    "a negative override": lambda c: replace(
        c, parameter_overrides={"gov.ssa.ssi.amount.individual": -1}
    ),
    "a share above one": lambda c: replace(
        c,
        parameter_overrides={
            "gov.ssa.ssi.income.exclusions.earned_share": 1.5
        },
    ),
    "no household": lambda c: replace(c, household=None),
    "an untyped person": lambda c: _edit(c, people=(None,)),
    "inputs not a mapping": lambda c: _edit(c, inputs=None),
    "an untyped account": lambda c: _edit_person(c, 2, accounts=(None,)),
    "a repeated person": lambda c: _edit(
        c, people=(*c.household.people, c.household.people[0])
    ),
    "unvalidated resources": lambda c: _edit(
        c, resource_ownership_validated=False
    ),
    "a repeated unit": lambda c: _edit(
        c,
        marital_units=(
            *c.household.marital_units,
            c.household.marital_units[0],
        ),
    ),
    "a person in no tax unit": lambda c: _edit(
        c, tax_units={"T0": ("P0", "P1")}
    ),
    "no household ID": lambda c: _edit(c, household_id=""),
    "a marital unit of three": lambda c: _edit_units(c, (0, 1, 2)),
    "tax spouses in two marital units": lambda c: _edit_units(
        c, (0,), (1,), (2,)
    ),
    "a missing input": lambda c: _edit_person(c, 0, drop="social_security"),
    "an unknown input": lambda c: _edit_person(c, 0, invented_input=1),
    "a wrong type": lambda c: _edit_person(c, 0, is_blind="no"),
    "a young spouse": lambda c: _edit_person(c, 0, age=50),
    "a noncitizen spouse": lambda c: _edit_person(
        c, 0, immigration_status="REFUGEE"
    ),
    "a spouse who takes up nothing": lambda c: _edit_person(
        c, 0, takes_up_ssi_if_eligible=False
    ),
    "a dependent spouse": lambda c: _edit_person(
        c, 1, is_tax_unit_spouse=False
    ),
    "a tax unit with no head": lambda c: _edit_person(
        c, 2, is_tax_unit_head=False
    ),
    "someone under 65": lambda c: _edit_person(c, 2, age=64),
    "an account with no status": lambda c: _edit_person(
        c, 2, accounts=(RetirementAccount(0, None, False, False, 0, 0),)
    ),
    "an account below zero": lambda c: _edit_person(
        c, 2, accounts=(RetirementAccount(-1, True, False, False, 0, 0),)
    ),
    "an account with a balance": lambda c: _edit_person(
        c, 2, accounts=(RetirementAccount(900, True, False, False, 0, 0),)
    ),
}


@pytest.mark.parametrize("name", EARLY)
def test_an_older_refusal_keeps_its_own_reason(name):
    case = triggered(name)
    assert refusal_of(case) == refused(name, *NAMED[name])
    for what, change in OLDER.items():
        both = change(case)
        with without_checks():
            alone = refusal_of(both)
        assert alone is not None, what
        assert alone[2] not in TEXT.values(), what
        assert refusal_of(both) == alone, what


def test_the_household_with_a_young_spouse_keeps_the_couples_reason():
    """D18 has veterans benefits too, but must meet the older check."""
    example = BY_KEY["D18"]
    case = build_case(example, EXAMPLES.runner_defaults)
    assert any(
        person.inputs["veterans_benefits"] > 0
        for person in case.household.people
    )
    named = example.refusal
    assert named.name == "couple"
    assert refusal_of(case) == (named.condition, named.inputs, named.detail)


# A value of each kind that an input can take. Other values of the inputs in
# ``OWN_KINDS`` never get past the older checks.
AMOUNTS = {"below": (-1200, -0.01), "zero": (0, 0.0, -0.0), "above": (0.01, 1)}
KINDS = {
    "float": AMOUNTS,
    "bool": {"no": (False,), "yes": (True,)},
    "int": {"zero": (0,), "above": (1, 40)},
}
OWN_KINDS = {
    "age": {"above": (65, 70.5, 125)},
    "bank_account_assets": {"zero": (0,), "above": (0.01, 3000)},
    "bond_assets": {"zero": (0,), "above": (0.01, 3000)},
    "stock_assets": {"zero": (0,), "above": (0.01, 3000)},
    "is_tax_unit_head": {"yes": (True,)},
    "is_tax_unit_spouse": {"no": (False,)},
    "immigration_status": {
        status: (status,)
        for status in (
            "CITIZEN",
            "LEGAL_PERMANENT_RESIDENT",
            "REFUGEE",
            "ASYLEE",
            "DEPORTATION_WITHHELD",
            "CUBAN_HAITIAN_ENTRANT",
            "CONDITIONAL_ENTRANT",
            "PAROLED_ONE_YEAR",
            "UNDOCUMENTED",
            "DACA",
            "TPS",
        )
    },
}
YEARS = ALWAYS = (2023, 2024, 2025, 2026)
IN_2024 = (2024,)
# Which values of which input meet a check, for a person who lives alone.
# Every input that isn't here meets none.
MEETS = {
    **{(name, "below"): ("negative_income", ALWAYS) for name in UNEARNED},
    ("interest_income", "above"): ("interest", ALWAYS),
    ("dividend_income", "above"): ("interest", ALWAYS),
    ("veterans_benefits", "above"): ("veterans_benefits", ALWAYS),
    ("retirement_distributions", "above"): ("withdrawal", ALWAYS),
    ("immigration_status", "REFUGEE"): ("immigration", ALWAYS),
    ("immigration_status", "ASYLEE"): ("immigration", ALWAYS),
    ("immigration_status", "DEPORTATION_WITHHELD"): ("immigration", ALWAYS),
    ("immigration_status", "CUBAN_HAITIAN_ENTRANT"): ("immigration", ALWAYS),
    ("immigration_status", "CONDITIONAL_ENTRANT"): ("immigration", ALWAYS),
    ("immigration_status", "PAROLED_ONE_YEAR"): ("immigration", ALWAYS),
    (FOOD, "yes"): ("food_2024", IN_2024),
    (MEALS, "yes"): ("food_2024", IN_2024),
}


def kinds_of(name):
    return OWN_KINDS.get(name) or KINDS[PERSON_ROWS[name]["value_type"]]


def test_each_input_meets_the_check_that_the_table_gives_it():
    assert set(PERSON_ROWS) == set(INVENTED_INPUTS)
    met = Counter()
    for name in PERSON_ROWS:
        for kind, values in kinds_of(name).items():
            check, years = MEETS.get((name, kind), (None, ()))
            for value, year in product(values, YEARS):
                found = refusal_of(single(year, **{name: value}))
                if year not in years:
                    assert found is None, (name, value, year)
                    continue
                named = (
                    ("interest_income", "dividend_income")
                    if check == "interest"
                    else (name,)
                )
                assert found == refused(check, *named), (name, value, year)
                met[check] += 1
    assert set(met) == set(EARLY) - {"shelter_inputs"}
    assert MEETS.keys() <= {
        (name, kind) for name in PERSON_ROWS for kind in kinds_of(name)
    }


@st.composite
def quiet_inputs(draw, year):
    """Inputs that the table above lets through."""
    inputs = {}
    for name in draw(
        st.lists(st.sampled_from(sorted(PERSON_ROWS)), max_size=12)
    ):
        values = [
            value
            for kind, some in kinds_of(name).items()
            if year not in MEETS.get((name, kind), (None, ()))[1]
            for value in some
        ]
        inputs[name] = draw(st.sampled_from(values))
    return inputs


@given(st.data())
@settings(deadline=None, max_examples=60)
def test_a_household_that_meets_no_check_is_sent_as_before(data):
    year = data.draw(st.sampled_from(YEARS))
    people = [data.draw(quiet_inputs(year)) for _ in range(2)]
    case = household(people, [(0,), (1,)], year=year)
    with without_checks():
        before = prepare(case)
    assert prepare(case) == before


def test_every_worked_example_still_accepted_is_sent_as_before():
    same = 0
    for example in EXAMPLES.examples:
        if example.missing_fact is not None:
            continue
        case = build_case(example, EXAMPLES.runner_defaults)
        with without_checks():
            before = refusal_of(case)
            job = None if before else prepare(case)
        if before:
            assert refusal_of(case) == before, example.key
        elif example.key not in set().union(*map(STOPS.get, EARLY)):
            assert prepare(case) == job, example.key
            same += 1
    assert same == 73


POSITIVE = st.floats(min_value=0, max_value=1e9, exclude_min=True)


@given(
    st.sampled_from(
        [
            "interest_income",
            "dividend_income",
            "veterans_benefits",
            "retirement_distributions",
        ]
    ),
    POSITIVE,
)
@settings(deadline=None, max_examples=60)
def test_any_amount_above_zero_is_refused(name, amount):
    check = MEETS[name, "above"][0]
    assert refusal_of(single(**{name: amount})) == refused(
        check, *NAMED[check]
    )
    for nothing in (0, 0.0, -0.0):
        assert refusal_of(single(**{name: nothing})) is None


def test_every_unearned_input_below_zero_is_refused_and_named():
    inventory = json.loads(
        CONTRACT_PATH.with_name("inventory.json").read_text()
    )
    lists = inventory["source_lists"]
    assert set(UNEARNED) == set(lists["gov.ssa.ssi.income.sources.unearned"])
    assert set(EARNED) == set(lists["gov.ssa.ssi.income.sources.earned"])
    assert runner_module.UNEARNED_INPUTS == UNEARNED
    for name in UNEARNED:
        assert refusal_of(single(**{name: -0.01})) == refused(
            "negative_income", name
        )
    for name in EARNED:
        assert refusal_of(single(**{name: -1200})) is None


def test_a_loss_is_refused_even_where_other_income_covers_it():
    """Each input is tested, not the total."""
    case = single(rental_income=-1200, pension_income=6000)
    assert refusal_of(case) == refused("negative_income", "rental_income")


def test_input_names_come_in_the_contracts_order():
    order = list(PERSON_ROWS)
    several = household(
        [
            {"workers_compensation": -1, "rental_income": -1},
            {"alimony_income": -1, "rental_income": -1},
        ],
        [(0,), (1,)],
    )
    assert refusal_of(several) == refused(
        "negative_income",
        "alimony_income",
        "rental_income",
        "workers_compensation",
    )
    for names in (
        runner_module.UNEARNED_INPUTS,
        runner_module.FOOD_INPUTS,
        runner_module.SHELTER_INPUTS,
    ):
        assert list(names) == sorted(names, key=order.index)


def test_every_immigration_status_is_sorted():
    """A status that the engine adds has to be put in the tables above."""
    statuses = PERSON_ROWS["immigration_status"]["enum_members"]
    assert set(statuses) == set(OWN_KINDS["immigration_status"])
    assert len(statuses) == 11
    refused_ones = [
        kind for name, kind in MEETS if name == "immigration_status"
    ]
    assert len(refused_ones) == 6


SOME_INPUTS = st.fixed_dictionaries(
    {},
    optional={
        "rental_income": st.sampled_from([-1200, 0, 1200]),
        "alimony_income": st.sampled_from([-600, 0]),
        "interest_income": st.sampled_from([0, 60]),
        "dividend_income": st.sampled_from([0, 60]),
        "veterans_benefits": st.sampled_from([0, 2400]),
        FOOD: st.booleans(),
        MEALS: st.booleans(),
        "ssi_receives_outside_shelter_support": st.booleans(),
        "ssi_shelter_support_value": st.sampled_from([0, 1200]),
        FACILITY: st.booleans(),
        MEDICAID_PAYS: st.booleans(),
    },
)


def reordered(case, people, units, flipped):
    """The same household written down in another order."""
    home = case.household
    return _edit(
        case,
        people=tuple(home.people[n] for n in people),
        marital_units=tuple(
            replace(
                home.marital_units[n],
                members=home.marital_units[n].members[:: -1 if flipped else 1],
            )
            for n in units
        ),
        tax_units={
            name: home.tax_units[name][:: -1 if flipped else 1]
            for name in (f"T{n}" for n in units)
        },
    )


@given(
    st.lists(SOME_INPUTS, min_size=5, max_size=5),
    st.sampled_from(["CITIZEN", "ASYLEE"]),
    st.sampled_from([2023, 2024, 2026]),
    st.permutations(range(5)),
    st.permutations(range(3)),
    st.booleans(),
)
@settings(deadline=None, max_examples=60)
def test_order_changes_no_refusal(
    inputs, status, year, people, units, flipped
):
    inputs[4] = {**inputs[4], "immigration_status": status}
    case = household(inputs, [(0, 1), (2, 3), (4,)], year=year)
    assert refusal_of(reordered(case, people, units, flipped)) == refusal_of(
        case
    )


# Who lives with whom: marital units, tax units, and the pairs that are
# married, by position.
ARRANGEMENTS = {
    "two single people": ([(0,), (1,)], None, ()),
    "a couple": ([(0, 1)], None, ((0, 1),)),
    "spouses in two tax units": ([(0, 1)], [(0,), (1,)], ((0, 1),)),
    "two couples": ([(0, 1), (2, 3)], None, ((0, 1), (2, 3))),
}


@pytest.mark.parametrize("arrangement", ARRANGEMENTS)
def test_shelter_inputs_are_compared_between_spouses_only(arrangement):
    units, tax_units, married = ARRANGEMENTS[arrangement]
    count = sum(map(len, units))
    for (name, value), year in product(
        {**SHELTER, FOOD: True}.items(), (2023, 2026)
    ):
        # From October 2024, food from others makes no difference.
        counts = name != FOOD or year == 2023
        for changed in range(1, 2**count):
            has = [bool(changed >> n & 1) for n in range(count)]
            people = [{name: value} if there else {} for there in has]
            case = household(people, units, tax_units, year=year)
            differ = any(has[a] != has[b] for a, b in married)
            assert refusal_of(case) == (
                refused("shelter_inputs", name) if differ and counts else None
            ), (name, year, has)


def test_only_the_shelter_inputs_that_differ_are_named():
    same = {"ssi_receives_shelter_from_others_in_household": True}
    case = couple(
        {**same, "ssi_shelter_support_value": 1200},
        {**same, "ssi_receives_outside_shelter_support": True},
    )
    assert refusal_of(case) == refused(
        "shelter_inputs",
        "ssi_receives_outside_shelter_support",
        "ssi_shelter_support_value",
    )


def test_two_different_amounts_of_shelter_help_are_refused():
    """Both above zero, so a test for some help alone would pass them."""
    helped = {"ssi_receives_outside_shelter_support": True}
    name = "ssi_shelter_support_value"
    for amounts in ((1200, 2400), (2400, 1200), (1200, 1200.01)):
        case = couple(*({**helped, name: amount} for amount in amounts))
        assert refusal_of(case) == refused("shelter_inputs", name)
    same = {**helped, name: 1200}
    assert refusal_of(couple(same, same)) is None


def test_spouses_may_differ_when_both_are_on_the_facility_rate():
    for name, value in SHELTER.items():
        case = couple({**IN_FACILITY, name: value}, dict(IN_FACILITY))
        assert refusal_of(case) is None
        batch, _, sent = run([case], lambda job, second: paid(30, 30))
        assert len(sent[0]) == 1
        assert isinstance(batch.outcomes[0], SSIResult)


@pytest.mark.parametrize("position", [0, 1])
def test_spouses_may_differ_when_one_is_on_the_facility_rate(position):
    for name, value in SHELTER.items():
        people = [{name: value}, {}]
        people[position] = people[position] | FACILITY_RATE
        assert refusal_of(couple(*people)) is None
        # Either fact alone doesn't bring the facility rate.
        for part in FACILITY_RATE:
            people = [{name: value}, {}]
            people[position] = people[position] | {part: True}
            assert refusal_of(couple(*people)) == refused(
                "shelter_inputs", name
            )


@pytest.mark.parametrize("year", [2022, 2023, 2024, 2025, 2026])
@pytest.mark.parametrize("as_written", [int, str])
def test_food_is_refused_in_2024_only(year, as_written):
    for names in ((FOOD,), (MEALS,), (MEALS, FOOD)):
        case = single(as_written(year), **dict.fromkeys(names, True))
        assert refusal_of(case) == (
            refused("food_2024", *names) if year == 2024 else None
        )


# After a calculation --------------------------------------------------------


def paid(*monthly, single_precision=False, takes_up=True):
    """An invented result: dollars a month for each person, as annual ones."""
    people = []
    for amount in monthly:
        annual = float(Fraction(amount) * 12)
        if single_precision:
            annual = float(np.float32(annual))
        person = dict.fromkeys(OUTPUTS, 0.0)
        person.update(
            ssi=annual if takes_up else 0.0,
            ssi_if_takes_up=annual,
            ssi_amount_if_eligible=max(annual, 12000.0),
        )
        people.append(person)
    return {"person": people}


@contextmanager
def invented_engine(answer, /, **reply):
    """Answer each request with ``answer(job, second)``; keep what was sent.

    ``second`` is true for a request that repeats an earlier one's case.
    ``reply`` replaces parts of the whole reply.
    """
    sent = []

    def interpreter(command, *, input, **kwargs):
        jobs = json.loads(input)["cases"]
        sent.append(jobs)
        seen = set()
        results = []
        for job in jobs:
            results.append(answer(job, job["case_id"] in seen))
            seen.add(job["case_id"])
        payload = {"versions": {"invented": "1"}, "cases": results}
        payload = {
            key: value
            for key, value in {**payload, **reply}.items()
            if value is not None
        }
        return SimpleNamespace(returncode=0, stdout=json.dumps(payload))

    with patch(
        "populace_dynamics.income_resources.ssi.runner.subprocess.run",
        side_effect=interpreter,
    ):
        yield sent


def run(cases, answer, /, **reply):
    """Outcomes, the runner, and the requests that the engine was sent."""
    runner = SSIRunner(sys.executable)
    with invented_engine(answer, **reply) as sent:
        batch = runner.run_many(cases)
    return batch, runner, sent


def late_refusal(case_id, name, *inputs):
    """What the runner records for a refusal made after a result."""
    return Refusal(
        case_id,
        "RULES_ENGINE_GAP",
        f"RULES_ENGINE_GAP: {', '.join(inputs)}: {TEXT[name]}",
        inputs,
        after_result=True,
    )


@pytest.mark.parametrize("single_precision", [False, True])
@pytest.mark.parametrize("takes_up", [False, True])
def test_a_benefit_of_1_to_99_cents_is_refused(single_precision, takes_up):
    for cents in (0, 1, 2, 50, 98, 99, 100, 101, 99400):
        case = household([{}], [(0,)], name=f"INVENTED_{cents}")
        result = paid(
            Fraction(cents, 100),
            single_precision=single_precision,
            takes_up=takes_up,
        )
        batch, runner, _ = run([case], lambda job, second, r=result: r)
        (outcome,) = batch.outcomes
        if 1 <= cents <= 99:
            assert outcome == late_refusal(case.case_id, "minimum", "ssi")
            assert runner.accounting.refusals == {"RULES_ENGINE_GAP": 1}
            assert runner.accounting.accepted == 0
        else:
            assert isinstance(outcome, SSIResult), cents
            assert runner.accounting.accepted == 1


@given(st.lists(st.integers(0, 300), min_size=1, max_size=3))
@settings(deadline=None, max_examples=60)
def test_one_small_benefit_refuses_the_whole_household(cents):
    case = household([{}] * len(cents), [(n,) for n in range(len(cents))])
    result = paid(*(Fraction(item, 100) for item in cents))
    batch, _, sent = run([case], lambda job, second: result)
    small = any(1 <= item <= 99 for item in cents)
    assert isinstance(batch.outcomes[0], Refusal) == small
    assert [len(jobs) for jobs in sent] == [1]


def test_a_refusal_after_a_result_is_raised_with_its_inputs():
    with invented_engine(lambda job, second: paid("0.5")):
        with pytest.raises(CountedRefusal) as error:
            SSIRunner(sys.executable).run(single())
    assert error.value.refusal == late_refusal("INVENTED", "minimum", "ssi")


# The five shelter inputs, and food as the sixth.
SIX = (*SHELTER, FOOD)
ANY_SHELTER = st.fixed_dictionaries(
    {
        name: (
            st.sampled_from([0, 1200, 2400.5])
            if name == "ssi_shelter_support_value"
            else st.booleans()
        )
        for name in SIX
    }
)


@given(
    st.lists(ANY_SHELTER, min_size=2, max_size=2),
    st.sampled_from([0, 1]),
    st.booleans(),
    st.sampled_from([2023, 2025, 2026]),
    st.booleans(),
)
@settings(deadline=None, max_examples=60)
def test_the_second_request_brings_the_absent_spouse_home(
    shelter, away, medicaid_facility, year, two_tax_units
):
    """Nothing else may change, not even an input that is off already."""
    people = [{"social_security": 9600, **item} for item in shelter]
    people[away] |= FACILITY_RATE
    people[away]["is_in_medicaid_facility"] = medicaid_facility
    case = household(
        people,
        [(0, 1)],
        [(0,), (1,)] if two_tax_units else None,
        year=year,
    )
    _, _, sent = run([case], lambda job, second: paid(500, 500))
    ((first, second),) = sent
    assert first == json.loads(json.dumps(prepare(case)[0]))
    expected = json.loads(json.dumps(first))
    expected["people"][away] |= {
        FACILITY: False,
        MEDICAID_PAYS: False,
        "is_in_medicaid_facility": False,
        **shelter[1 - away],
    }
    assert second == expected


@pytest.mark.parametrize("over_the_limit", [0, 1])
def test_each_of_two_couples_is_calculated_at_home(over_the_limit):
    """Either couple's joint income can be the one that is too high."""
    case = household(
        [dict(IN_FACILITY), {}, {}, dict(IN_FACILITY)], [(0, 1), (2, 3)]
    )

    def answer(job, second):
        amounts = []
        for n in (0, 1):
            pair = job["people"][2 * n : 2 * n + 2]
            one_is_away = any(person[FACILITY] for person in pair)
            due = one_is_away or n != over_the_limit
            amounts += [497, 497] if due else [0, 0]
        return paid(*amounts)

    batch, _, sent = run([case], answer)
    assert len(sent[0]) == 2
    assert batch.outcomes == (
        late_refusal("INVENTED", "joint_income", FACILITY),
    )


def test_shelter_help_of_a_spouse_at_home_reaches_the_second_request():
    """C13's joint income is too high only with the help counted."""
    case = build_case(BY_KEY["C13"], EXAMPLES.runner_defaults)
    _, _, sent = run([case], lambda job, second: paid(0, 0))
    ((first, second),) = sent
    away, home = first["people"]
    assert away[FACILITY] and not home[FACILITY]
    assert any(home[name] != away[name] for name in SHELTER)
    assert all(second["people"][0][name] == home[name] for name in SIX)
    assert second["people"][1] == home


# Dollars a month that a calculation gives one person.
PAYMENTS = st.sampled_from(["0", "0.004", "0.01", "0.5", "1", "497", "994"])
PAIRS = st.tuples(PAYMENTS, PAYMENTS)


@given(
    st.lists(
        st.tuples(
            st.sampled_from([(), (0,), (1,), (0, 1)]),
            PAIRS,
            PAIRS,
        ),
        min_size=1,
        max_size=3,
    )
)
@settings(deadline=None, max_examples=100)
def test_the_joint_check_goes_pair_by_pair(pairs):
    people = [
        dict(IN_FACILITY) if n in away else {}
        for away, _, _ in pairs
        for n in (0, 1)
    ]
    case = household(
        people, [(2 * n, 2 * n + 1) for n in range(len(pairs))], year=2026
    )
    first = paid(*(amount for _, pair, _ in pairs for amount in pair))
    again = paid(*(amount for _, _, pair in pairs for amount in pair))
    batch, _, sent = run(
        [case], lambda job, second: again if second else first
    )
    one_away = [len(away) == 1 for away, _, _ in pairs]
    assert len(sent[0]) == (2 if any(one_away) else 1)

    def dollars(pair):
        return sum(map(Fraction, pair))

    # Amounts are read to the nearest cent.
    cent, half = Fraction(1, 100), Fraction(1, 200)
    joint = any(
        one and dollars(before) > half and dollars(after) < half
        for one, (_, before, after) in zip(one_away, pairs, strict=True)
    )
    small = any(
        cent <= Fraction(amount) < 1 - half
        for _, before, _ in pairs
        for amount in before
    )
    (outcome,) = batch.outcomes
    if joint:
        assert outcome == late_refusal("INVENTED", "joint_income", FACILITY)
    elif small:
        assert outcome == late_refusal("INVENTED", "minimum", "ssi")
    else:
        assert isinstance(outcome, SSIResult)
        assert outcome.federal_ssi == tuple(
            person["ssi"] for person in first["person"]
        )


def test_a_single_person_in_a_facility_is_sent_once():
    case = household([dict(IN_FACILITY), {}], [(0,), (1,)])
    batch, _, sent = run([case], lambda job, second: paid(30, 994))
    assert [len(jobs) for jobs in sent] == [1]
    assert isinstance(batch.outcomes[0], SSIResult)


MARK = "INVENTED_ONLY_IN_A_SECOND_RESULT"


def one_away(name):
    return replace(couple(dict(IN_FACILITY), {}), case_id=name)


@given(st.lists(st.sampled_from(["one away", "alone", "early"]), max_size=7))
@settings(deadline=None, max_examples=60)
def test_a_second_calculation_is_never_counted(kinds):
    build = {
        "one away": one_away,
        "alone": lambda name: replace(single(), case_id=name),
        "early": lambda name: replace(
            single(interest_income=60), case_id=name
        ),
    }
    cases = [build[kind](f"CASE_{n}") for n, kind in enumerate(kinds)]

    def answer(job, second):
        # The amount says which case a result belongs to.
        amount = 100 + int(job["case_id"].removeprefix("CASE_"))
        result = paid(*[amount] * len(job["people"]))
        if second:
            result["person"][0]["ssi_countable_income"] = MARK
        return result

    batch, runner, sent = run(cases, answer)
    real = [n for n, kind in enumerate(kinds) if kind != "early"]
    again = [n for n, kind in enumerate(kinds) if kind == "one away"]
    # The second requests come after every case's own.
    assert [job["case_id"] for jobs in sent for job in jobs] == [
        f"CASE_{n}" for n in real + again
    ]
    assert [item.case_id for item in batch.outcomes] == [
        case.case_id for case in cases
    ]
    assert batch.denominator == runner.accounting.attempted == len(cases)
    assert runner.accounting.accepted == len(real)
    assert runner.accounting.refused == len(cases) - len(real)
    for n in real:
        assert set(batch.outcomes[n].federal_ssi) == {12.0 * (100 + n)}


def test_a_second_calculation_is_never_written_out(
    tmp_path, monkeypatch, capfd, caplog, recwarn
):
    """The runner leaves what it would leave if it asked only once.

    That covers every outcome with its message and versions, the counts, the
    runner itself, printed text, logs, warnings and files. Only a refusal or
    a failure that comes from the second calculation differs, and its message
    is the one that any household would get.
    """
    monkeypatch.chdir(tmp_path)
    caplog.set_level(0)
    failed = {"error": "ValueError: Invented"}

    def answer(job, second):
        name = job["case_id"]
        if name == "FAILED" or (second and name == "FAILED_LATER"):
            return failed
        result = paid(0, 0 if second and name == "STOPPED" else 994)
        if second:
            result["person"][0]["ssi_countable_income"] = MARK
        return result

    names = ("KEPT", "STOPPED", "FAILED", "FAILED_LATER")
    cases = [one_away(name) for name in names]
    batch, runner, sent = run(cases, answer)
    incomplete, _, _ = run(cases, answer, cases=[])
    with patch.object(runner_module, "_both_at_home", return_value=None):
        once, _, sent_once = run(cases, answer)
        incomplete_once, _, _ = run(cases, answer, cases=[])
    assert [len(sent[0]), len(sent_once[0])] == [8, 4]

    def failure(name):
        return Refusal(name, "RULES_ENGINE_GAP", failed["error"])

    assert isinstance(once.outcomes[0], SSIResult)
    assert batch.outcomes == (
        once.outcomes[0],
        late_refusal("STOPPED", "joint_income", FACILITY),
        failure("FAILED"),
        failure("FAILED_LATER"),
    )
    assert once.outcomes[2] == failure("FAILED")
    assert incomplete == incomplete_once
    assert batch.denominator == 4
    assert vars(runner) == {
        "python": Path(sys.executable),
        "timeout": 1800,
        "accounting": Accounting(4, 1, Counter(RULES_ENGINE_GAP=3)),
    }
    assert tuple(capfd.readouterr()) == ("", "")
    assert not caplog.records
    assert not recwarn.list
    assert not list(tmp_path.iterdir())


# What the engine would answer, by hand, for the couples among the worked
# examples with one spouse in a facility: each spouse's dollars a month if
# both were at home.
BOTH_AT_HOME = {
    "A14": "94.5",
    "B19": "497",
    "B20": "437",
    "B37": "0.5",
    "C10": "0",
    "C13": "0",
}
# The first calculation for the households that no answer covers.
AS_THE_ENGINE_PAYS = {
    "C8": ("0.5",),
    "C10": ("0", "994"),
    "C13": ("0", "1988/3"),
}
SENT = [
    example
    for example in EXAMPLES.examples
    if example.group in "AB" or example.key in AS_THE_ENGINE_PAYS
]
KEY_OF = {example.example_id: example.key for example in EXAMPLES.examples}


def as_worked_out(job, second):
    key = KEY_OF[job["case_id"]]
    if second:
        return paid(BOTH_AT_HOME[key], BOTH_AT_HOME[key])
    if key in AS_THE_ENGINE_PAYS:
        return paid(*AS_THE_ENGINE_PAYS[key])
    return paid(*(answer.value for answer in BY_KEY[key].answers))


def run_examples(examples, answer, /, **reply):
    cases = [build_case(item, EXAMPLES.runner_defaults) for item in examples]
    batch, runner, sent = run(cases, answer, **reply)
    counted = tally(
        examples,
        {item.case_id: read_engine_result(item) for item in batch.outcomes},
    )
    return counted, runner, sent


def test_each_household_sent_is_counted_once_in_the_line():
    counted, runner, sent = run_examples(SENT, as_worked_out)
    assert counted.counts == {
        Outcome.AGREES: 70,
        Outcome.REFUSED_AS_EXPECTED: 3,
    }
    assert set(counted.keys(Outcome.REFUSED_AS_EXPECTED)) == {
        "C8",
        "C10",
        "C13",
    }
    assert len(sent[0]) == 73 + 6
    assert runner.accounting.attempted == counted.sent_to_engine == 73
    assert counted.sent_line() == (
        "70 agree, 0 disagree, 3 refused after a calculation, 0 failed, "
        "of 73 sent"
    )


def wrong_count(job, second):
    return paid(0) if second else as_worked_out(job, second)


def error_on_second(job, second):
    if second:
        return {"error": "ValueError: Invented"}
    return as_worked_out(job, second)


def out_of_bounds_on_second(job, second):
    result = as_worked_out(job, second)
    if second:
        result["person"][0]["ssi"] = -1.0
    return result


def malformed_on_second(job, second):
    return None if second else as_worked_out(job, second)


def not_a_number_on_second(job, second):
    result = as_worked_out(job, second)
    if second:
        result["person"][1]["ssi_if_takes_up"] = float("nan")
    return result


def repeats_the_text(job, second):
    named = BY_KEY[KEY_OF[job["case_id"]]].refusal
    return {"error": named.detail}


def repeats_the_record(job, second):
    named = BY_KEY[KEY_OF[job["case_id"]]].refusal
    return {
        "error": f"{named.condition}: {', '.join(named.inputs)}: "
        f"{named.detail}"
    }


LATE_ROWS = [BY_KEY[key] for key in ("C8", "C10", "C13")]


@pytest.mark.parametrize(
    ("answer", "reply", "rows"),
    [
        (as_worked_out, {"versions": None}, LATE_ROWS),
        (as_worked_out, {"cases": []}, LATE_ROWS),
        (as_worked_out, {"cases": {"a": 1, "b": 2, "c": 3}}, LATE_ROWS),
        (as_worked_out, {"cases": {str(n): n for n in range(5)}}, LATE_ROWS),
        (as_worked_out, {"cases": "abcde"}, LATE_ROWS),
        (repeats_the_text, {}, LATE_ROWS),
        (repeats_the_record, {}, LATE_ROWS),
        (wrong_count, {}, LATE_ROWS[1:]),
        (error_on_second, {}, LATE_ROWS[1:]),
        (out_of_bounds_on_second, {}, LATE_ROWS[1:]),
        (malformed_on_second, {}, LATE_ROWS[1:]),
        (not_a_number_on_second, {}, LATE_ROWS[1:]),
    ],
)
def test_a_failure_is_never_a_refusal_after_a_result(answer, reply, rows):
    counted, runner, _ = run_examples(rows, answer, **reply)
    assert counted.counts == {Outcome.ENGINE_FAILED: len(rows)}
    assert runner.accounting.attempted == runner.accounting.refused
    assert counted.sent_line() == (
        "0 agree, 0 disagree, 0 refused after a calculation, "
        f"{len(rows)} failed, of {len(rows)} sent"
    )


def test_one_failed_second_calculation_fails_its_own_household_only():
    def answer(job, second):
        if second and KEY_OF[job["case_id"]] == "A14":
            return {"error": "ValueError: Invented"}
        return as_worked_out(job, second)

    counted, _, _ = run_examples(SENT, answer)
    assert counted.keys(Outcome.ENGINE_FAILED) == ("A14",)
    assert counted.counts[Outcome.AGREES] == 69
    assert counted.counts[Outcome.REFUSED_AS_EXPECTED] == 3


@pytest.mark.parametrize("how", ["missing", "crashed"])
def test_a_missing_or_crashed_interpreter_is_a_failure(how, tmp_path):
    python = tmp_path / "none" if how == "missing" else sys.executable
    cases = [build_case(item, EXAMPLES.runner_defaults) for item in LATE_ROWS]
    with patch(
        "populace_dynamics.income_resources.ssi.runner.subprocess.run",
        return_value=SimpleNamespace(returncode=1, stdout=""),
    ):
        batch = SSIRunner(python).run_many(cases)
    # Two of the three are asked about twice, which the message doesn't say.
    message = {
        "missing": f"Rules interpreter absent: {python}",
        "crashed": "Separate rules interpreter failed",
    }[how]
    assert batch.outcomes == tuple(
        Refusal(case.case_id, "RULES_ENGINE_GAP", message) for case in cases
    )
    counted = tally(
        LATE_ROWS,
        {item.case_id: read_engine_result(item) for item in batch.outcomes},
    )
    assert counted.counts == {Outcome.ENGINE_FAILED: 3}


def test_a_refusal_after_a_result_is_read_without_its_prefix():
    record = late_refusal("INVENTED", "joint_income", FACILITY)
    assert read_engine_result(record) == Refused(
        "RULES_ENGINE_GAP",
        (FACILITY,),
        TEXT["joint_income"],
        engine_asked=True,
    )


# Every check ----------------------------------------------------------------


@pytest.mark.parametrize("name", EARLY)
def test_each_early_check_stops_its_own_examples_only(name):
    freed = set()
    for example in EXAMPLES.examples:
        if example.missing_fact is not None:
            continue
        case = build_case(example, EXAMPLES.runner_defaults)
        with without_checks(name):
            found = refusal_of(case)
        if found != refusal_of(case):
            assert found is None
            freed.add(example.key)
    assert freed == STOPS[name]


@pytest.mark.parametrize("name", LATE)
def test_each_late_check_stops_its_own_examples_only(name):
    whole, _, _ = run_examples(SENT, as_worked_out)
    with without_checks(name, table="LATE_CHECKS"):
        less, _, _ = run_examples(SENT, as_worked_out)
    freed = {
        new.example.key
        for old, new in zip(whole.outcomes, less.outcomes, strict=True)
        if old != new
    }
    assert freed == STOPS[name]
    assert set(less.keys(Outcome.ACCEPTED_SHOULD_REFUSE)) == freed


def test_no_example_meets_two_checks():
    """So the order of the checks changes no example's reason."""
    for example in EXAMPLES.examples:
        if example.group != "C":
            continue
        case = build_case(example, EXAMPLES.runner_defaults)
        met = set()
        for name in EARLY:
            others = [other for other in EARLY if other != name]
            with without_checks(*others):
                if refusal_of(case):
                    met.add(name)
        assert met == {name for name in EARLY if example.key in STOPS[name]}


def test_the_checks_run_in_a_fixed_order():
    assert [check[0] for check in runner_module.EARLY_CHECKS] == [
        TEXT[name] for name in EARLY
    ]
    assert [check[0] for check in runner_module.LATE_CHECKS] == [
        TEXT[name] for name in LATE
    ]


@pytest.mark.parametrize("pair", list(combinations(EARLY, 2)), ids="-".join)
def test_a_household_that_meets_two_checks_meets_the_first(pair):
    first, second = pair
    spouse, other, year = {}, {}, 2026
    for name in (second, first):
        its_spouse, its_other, its_year = TRIGGERS[name]
        spouse |= its_spouse
        other |= its_other
        year = its_year if its_year != 2026 else year
    case = household([{}, spouse, other], [(0, 1), (2,)], year=year)
    assert refusal_of(case) == refused(first, *NAMED[first])


def test_the_checks_have_the_texts_of_the_worked_examples():
    named = {
        example.refusal.name: example.refusal
        for example in EXAMPLES.examples
        if example.group == "C"
    }
    assert {name: item.detail for name, item in named.items()} == TEXT
    assert all(item.in_runner for item in named.values())
    assert {item.condition for item in named.values()} == {"RULES_ENGINE_GAP"}


def release(version):
    return tuple(map(int, version.split(".")))


@pytest.mark.parametrize("name", TEXT)
def test_a_refusal_stays_until_the_pinned_version_repairs_its_fault(name):
    """Move the pin past a repair, and the refusal has to go."""
    pinned = load_pin()["versions"]["policyengine-us"]
    assert pinned == CONTRACT["certified_policyengine_us_version"]
    checks = runner_module.EARLY_CHECKS + runner_module.LATE_CHECKS
    there = TEXT[name] in {check[0] for check in checks}
    repaired = name in REPAIRED_IN and (
        release(pinned) >= release(REPAIRED_IN[name])
    )
    assert there != repaired


def test_the_contract_says_when_a_stay_may_be_entered_as_a_couples():
    """Nothing can check it, so it stands beside the fields it is about."""
    rows = {row["name"]: row for row in CONTRACT["rows"]}
    links = rows["marital_unit_links"]["detail"]
    for text in (links, rows[FACILITY]["detail"]):
        assert "one spouse on the facility rate" in text
        assert "20 CFR 416.1149(c)(1)(i)" in text
        assert "intends to return" in text
        assert "20 CFR 416.212" in text
        assert "Nothing checks this" in text
    # The rate needs both facts, so the field names the other one.
    assert MEDICAID_PAYS in rows[FACILITY]["detail"]
    assert "separate marital units and separate tax units" in links


def test_spouses_parted_for_good_get_no_joint_check():
    """As B44a and B44b show: two records, or two units of each kind."""
    apart = household([dict(IN_FACILITY), {}], [(0,), (1,)])
    batch, _, sent = run([apart], lambda job, second: paid(0, 994))
    assert len(sent[0]) == 1
    assert isinstance(batch.outcomes[0], SSIResult)
    observed = read_engine_result(batch.outcomes[0])
    assert observed == MonthlyAmounts({"P0": Fraction(0), "P1": Fraction(994)})
