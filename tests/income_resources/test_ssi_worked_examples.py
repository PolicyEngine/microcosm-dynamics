"""The worked SSI examples can be read, matched and re-added exactly.

Every household is invented. Nothing here checks an answer against a
rules engine: these tests cover the two files, their reader, the steps
checker and the description handed to the runner.
"""

import copy
import json
import re
from collections import Counter, defaultdict
from dataclasses import replace
from fractions import Fraction

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from populace_dynamics.income_resources.ssi.records import RetirementAccount
from populace_dynamics.income_resources.ssi.worked_examples import (
    ANSWERS_PATH,
    BALANCES,
    FACTS_PATH,
    ExampleError,
    build_case,
    check_steps,
    evaluate,
    load_examples,
    match_examples,
    read_strict_json,
)

from .ssi_invented import INVENTED_INPUTS

EXAMPLES = load_examples()
FACTS = read_strict_json(FACTS_PATH)
ANSWERS = read_strict_json(ANSWERS_PATH)
BY_KEY = {example.key: example for example in EXAMPLES.examples}
ROW = {row["key"]: row for row in ANSWERS["rows"]}
RAW_FACTS = {item["id"]: item for item in FACTS["households"]}


def test_rows_by_group():
    assert Counter(example.group for example in EXAMPLES.examples) == {
        "A": 17,
        "B": 53,
        "C": 13,
        "D": 13,
        "E": 8,
        "F": 12,
    }
    assert len(FACTS["households"]) == len(ANSWERS["rows"]) == 116


def test_facts_say_the_households_are_invented():
    assert "Every household here is invented" in FACTS["about"][0]


# Words that would name a source, a result, a refusal or a legal
# conclusion. A second reader has to reach those alone.
LEAKS = re.compile(
    r"\b(CFR|POMS|U\.S\.C|416\.\d+|SI \d{5}|FR \d+|PolicyEngine\w*|"
    r"refus\w*|guard\w*|runner|engine|deem\w*|ineligible|eligible|"
    r"countable|presumed|one-third|printed|group|answer\w*|expect\w* to be)"
    r"\b",
    re.IGNORECASE,
)


def leaks(facts):
    """Every leaked word, by the part of the file that holds it."""
    parts = {name: facts[name] for name in facts if name != "households"}
    parts |= {item["id"]: item for item in facts["households"]}
    found = {
        (name, word)
        for name, part in parts.items()
        for word in LEAKS.findall(json.dumps(part))
    }
    # A quantity's meaning has to say what an ineligible person gets.
    return found - {("quantities", "eligible")}


def answers_given_away(facts):
    """Keys of rows whose own words hold one of their answers.

    Zero and one appear by chance, and the rates are facts, so none of
    them counts.
    """
    raw = {item["id"]: item for item in facts["households"]}
    given = set()
    for example in EXAMPLES.examples:
        item = raw[example.example_id]
        words = json.dumps(
            {
                name: value
                for name, value in item.items()
                if name not in ("id", "individual_rate", "couple_rate")
            }
        )
        numbers = {Fraction(n) for n in re.findall(r"\d+(?:\.\d+)?", words)}
        for answer in example.answers:
            if not isinstance(answer.value, bool) and answer.value > 1:
                if numbers & {answer.value, answer.printed}:
                    given.add(example.key)
    return given


def test_facts_hold_no_source_answer_or_expectation():
    assert not leaks(FACTS)
    assert not answers_given_away(FACTS)


@pytest.mark.parametrize(
    "part", ["about", "fields", "quantities", "kinds", "defaults", "B2"]
)
def test_a_planted_leak_is_found_in_every_part(part):
    for words in ("20 CFR 416.1163", "an ineligible spouse", "It refused"):
        facts = copy.deepcopy(FACTS)
        if part == "about":
            facts["about"].append(words)
        elif part == "fields":
            facts["fields"]["home"] += f" {words}"
        elif part == "quantities":
            facts["quantities"]["federal_benefit"] += f" {words}"
        elif part == "kinds":
            facts["kinds"]["monthly_income"]["pension"] += f" {words}"
        elif part == "defaults":
            facts["defaults"]["household"]["home"] += f" {words}"
        else:
            household(facts, part)["circumstances"] = [words]
        assert leaks(facts), words


def test_a_planted_answer_is_found():
    for key, words in (
        ("B2", "SSI pays 514 a month."),
        ("A10", "SSI pays 256.50 a month."),
    ):
        facts = copy.deepcopy(FACTS)
        household(facts, key)["circumstances"] = [words]
        assert answers_given_away(facts) == {key}


# Facts that an answer, or a household that could exist, depends on.
DECIDING_WORDS = {
    "B35": ["p1 receives one tax refund in the year", "the year before"],
    "E7a": ["p1 and p2 receive SNAP together", "p2's pension was counted"],
    "F11": ["counts under SSA's rules for sponsored noncitizens"],
}


def test_deciding_facts_are_stated():
    for key, phrases in DECIDING_WORDS.items():
        words = json.dumps(RAW_FACTS[ROW[key]["id"]])
        assert all(phrase in words for phrase in phrases), key
    assert "tests only their arithmetic" in ROW["F11"]["note"]


def test_household_numbers_hide_the_group_and_the_key():
    ids = [example.example_id for example in EXAMPLES.examples]
    assert ids == [f"household-{n:03d}" for n in range(1, len(ids) + 1)]
    groups = [example.group for example in EXAMPLES.examples]
    # Numbered group by group, the six groups would change five times.
    assert sum(a != b for a, b in zip(groups, groups[1:], strict=False)) > 40
    text = FACTS_PATH.read_text(encoding="utf-8")
    keys = set(re.findall(r"\b[A-G]\d+[a-d]?\b", text))
    assert not keys


def test_every_number_in_a_step_is_a_fact_or_a_plain_divisor():
    """A mistyped fact would otherwise pass the arithmetic."""
    for key, row in ROW.items():
        words = json.dumps(RAW_FACTS[row["id"]])
        facts = {Fraction(n) for n in re.findall(r"\d+(?:\.\d+)?", words)}
        for step in row["steps"]:
            for number in re.findall(
                r"(?<![\w.])\d+(?:\.\d+)?", step["expression"]
            ):
                assert Fraction(number) in facts | {0, 2, 3, 12}, (
                    key,
                    step["expression"],
                )


def test_printed_figures_are_kept_only_where_they_differ():
    printed = {
        example.key: [answer.printed for answer in example.answers]
        for example in EXAMPLES.examples
        if any(answer.printed is not None for answer in example.answers)
    }
    assert printed == {
        "A5": [Fraction("163.34")],
        "A6": [Fraction("183.34")],
        "A10": [Fraction("256.50")],
    }


# The description handed to the runner --------------------------------------

# Rows where the law, or the point of the row, makes the runner's entry
# differ from the plain fact.
ENTERED_DIFFERENTLY = {
    ("A2b", "social_security"),
    ("D19", "bank_account_assets"),
    ("B34a", "bank_account_assets"),
    ("B34b", "bank_account_assets"),
}


def test_plain_facts_reach_the_runner_unchanged():
    differs = set()
    for example in EXAMPLES.examples:
        if example.runner is None:
            continue
        pairs = zip(
            example.facts["people"], example.runner["people"], strict=True
        )
        for facts, described in pairs:
            inputs = {**EXAMPLES.runner_defaults, **described["inputs"]}
            income, held = facts["monthly_income"], facts["balances"]
            expected = {
                "age": facts["age"],
                "is_blind": facts["blind"],
                "meets_ssi_disability_criteria": facts["disabled"],
                "takes_up_ssi_if_eligible": facts["applies_for_ssi"],
                "social_security": income.get("social_security", "0"),
                "pension_income": income.get("pension", "0"),
                "employment_income": income.get("wages", "0"),
                "interest_income": income.get("interest", "0"),
                "bank_account_assets": held.get("bank_account", "0"),
            }
            if facts["work_quarters"] is not None:
                expected["ssi_qualifying_quarters_earnings"] = facts[
                    "work_quarters"
                ]
            differs |= {
                (example.key, name)
                for name, value in expected.items()
                if inputs[name] != value
            }
            assert (inputs["immigration_status"] == "CITIZEN") == (
                facts["immigration"] == "US citizen"
            ), example.key
    assert differs == ENTERED_DIFFERENTLY


def test_couples_share_a_marital_unit_and_nobody_else_does():
    for example in EXAMPLES.examples:
        if example.runner is not None:
            couples = {
                frozenset({person["person"], person["couple_with"]} - {None})
                for person in example.facts["people"]
            }
            units = map(frozenset, example.runner["marital_units"])
            assert set(units) == couples, example.key


ANOTHERS_HOME = {
    "ssi_lives_in_another_persons_household": True,
    "ssi_receives_shelter_from_others_in_household": True,
    "ssi_others_pay_all_meals": True,
    "ssi_receives_food_from_others": True,
}
LIVES_THERE_ONLY = {"ssi_lives_in_another_persons_household": True}
FACILITY = {
    "is_in_medicaid_facility": True,
    "ssi_lives_in_medical_treatment_facility": True,
    "ssi_medicaid_pays_majority_of_care": True,
}
RENT_PAID = {"ssi_receives_outside_shelter_support": True}
FOOD_GIVEN = {"ssi_receives_food_from_others": True}
PERMANENT_RESIDENT = {"immigration_status": "LEGAL_PERMANENT_RESIDENT"}

# Every input that isn't a plain fact or a family tie, by row and person.
# A wrong entry here would later look like an engine error.
ENTERED = {
    "A1": {"p1": {"self_employment_income": "200"}},
    "A5": {"p1": RENT_PAID},
    "A6": {"p1": ANOTHERS_HOME},
    "A12": {"p1": FACILITY},
    "A14": {"p1": FACILITY},
    "A15": {"p1": {**RENT_PAID, "ssi_shelter_support_value": "163/3"}},
    "B7": {"p1": {"self_employment_income": "-100"}},
    "B8": {"p1": {"self_employment_income": "-100"}},
    "B15": {"p1": ANOTHERS_HOME, "p2": ANOTHERS_HOME},
    "B16": {"p1": RENT_PAID, "p2": RENT_PAID},
    "B17": {
        "p1": {**RENT_PAID, "ssi_shelter_support_value": "200"},
        "p2": {**RENT_PAID, "ssi_shelter_support_value": "200"},
    },
    "B18": {"p1": FACILITY, "p2": FACILITY},
    "B19": {"p1": FACILITY, "p2": ANOTHERS_HOME},
    "B20": {"p1": FACILITY, "p2": RENT_PAID},
    "B21": {"p1": ANOTHERS_HOME},
    "B22": {"p1": {**ANOTHERS_HOME, "ssi_others_pay_all_meals": False}},
    "B23": {"p1": {**RENT_PAID, "ssi_shelter_support_value": "200"}},
    "B24": {"p1": FOOD_GIVEN},
    "B26": {"p1": FACILITY},
    "B27": {"p1": {**FACILITY, "ssi_medicaid_pays_majority_of_care": False}},
    "B28a": {"p1": PERMANENT_RESIDENT},
    "B28b": {"p1": PERMANENT_RESIDENT},
    "B28c": {"p1": PERMANENT_RESIDENT},
    "B30": {"p1": {"rental_income": "300"}},
    "B31a": {"p1": LIVES_THERE_ONLY},
    "B31b": {"p1": ANOTHERS_HOME},
    "B32a": {"p1": LIVES_THERE_ONLY},
    "B32b": {"p1": ANOTHERS_HOME},
    "B33": {
        "p1": {
            **ANOTHERS_HOME,
            "ssi_lives_in_another_persons_household": False,
        }
    },
    "B37": {"p1": FACILITY},
    "B38": {"p1": {"immigration_status": "TPS"}},
    "B39": {"p1": {"financial_assistance": "200"}},
    "B41": {"p1": {"self_employment_income": "461.75"}},
    "B44a": {"p1": FACILITY},
    "C2": {"p1": {"rental_income": "-100"}},
    "C3": {"p1": {"veterans_benefits": "300"}},
    "C5a": {"p1": {"immigration_status": "REFUGEE"}},
    "C5b": {"p1": {"immigration_status": "REFUGEE"}},
    "C6": {"p1": {"retirement_distributions": "100"}},
    "C7": {"p1": RENT_PAID},
    "C9": {"p1": FOOD_GIVEN},
    "C10": {"p1": FACILITY},
    "C11": {"p1": {"immigration_status": "PAROLED_ONE_YEAR"}},
    "C12": {"p1": {"immigration_status": "CONDITIONAL_ENTRANT"}},
    "C13": {"p1": FACILITY, "p2": RENT_PAID},
    "D18": {"p2": {"veterans_benefits": "850"}},
    "D22": {"p1": {"is_full_time_college_student": True}},
    "E17": {"p2": {"immigration_status": "TPS"}},
}
# Inputs that the plain-fact test above or the family test below checks.
CHECKED_ELSEWHERE = {
    "age",
    "is_blind",
    "meets_ssi_disability_criteria",
    "takes_up_ssi_if_eligible",
    "social_security",
    "pension_income",
    "employment_income",
    "interest_income",
    "bank_account_assets",
    "ssi_qualifying_quarters_earnings",
    "is_tax_unit_head",
    "is_tax_unit_spouse",
    "own_children_in_household",
}


def beyond_defaults(people):
    """Each person's inputs that differ from the runner defaults."""
    kept = {
        person: {
            name: value
            for name, value in inputs.items()
            if name not in CHECKED_ELSEWHERE
            and value != EXAMPLES.runner_defaults[name]
        }
        for person, inputs in people.items()
    }
    return {person: inputs for person, inputs in kept.items() if inputs}


def test_every_entry_that_reads_the_law_is_the_expected_one():
    for example in EXAMPLES.examples:
        if example.runner is not None:
            entered = {
                person["person"]: person["inputs"]
                for person in example.runner["people"]
            }
            assert beyond_defaults(entered) == beyond_defaults(
                ENTERED.get(example.key, {})
            ), example.key
    assert ENTERED.keys() <= BY_KEY.keys()


def test_family_ties_reach_the_runner():
    """One tax unit for each home, except for adults who aren't married."""
    apart = {"A9", "B29"}
    for example in EXAMPLES.examples:
        if example.runner is None:
            continue
        people = example.facts["people"]
        ids = [person["person"] for person in people]
        adults = [
            person["person"]
            for person in people
            if not person["parents_in_home"]
        ]
        if example.key in apart:
            units, heads = [[name] for name in ids], set(adults)
        else:
            units, heads = [ids], {adults[0]}
        assert example.runner["tax_units"] == units, example.key
        for person in example.runner["people"]:
            name = person["person"]
            inputs = {**EXAMPLES.runner_defaults, **person["inputs"]}
            assert (
                inputs["is_tax_unit_head"],
                inputs["is_tax_unit_spouse"],
                inputs["own_children_in_household"],
            ) == (
                name in heads,
                name in adults and name not in heads,
                sum(name in other["parents_in_home"] for other in people),
            ), (
                example.key,
                name,
            )


def account(balance, *, cash, leave_job):
    return RetirementAccount(
        balance=balance,
        lump_sum_access=cash,
        periodic_payment_eligible=False,
        employment_exit_required=leave_job,
        withdrawal_penalty=0,
        taxes=0,
    )


def test_retirement_accounts_reach_the_case_unscaled():
    built = {
        (example.key, person.person_id): person.retirement_accounts
        for example in EXAMPLES.examples
        if example.runner is not None
        for person in build_case(
            example, EXAMPLES.runner_defaults
        ).household.people
        if person.retirement_accounts
    }
    assert built == {
        ("D19", "p2"): (account(5000, cash=True, leave_job=False),),
        ("E18", "p1"): (account(50000, cash=True, leave_job=False),),
        ("E19", "p1"): (account(5000, cash=False, leave_job=True),),
    }


def test_a_fact_the_record_leaves_out_has_a_note():
    alike = defaultdict(list)
    for example in EXAMPLES.examples:
        if example.runner is None:
            continue
        case = build_case(example, EXAMPLES.runner_defaults)
        household = replace(case.household, household_id="")
        alike[repr((case.period, case.parameter_overrides, household))].append(
            example
        )
    differ = [
        [example.key for example in rows]
        for rows in alike.values()
        if len({example.answers for example in rows}) > 1
    ]
    # The runner sees one household where the law sees two.
    assert sorted(map(sorted, differ)) == [["C5a", "C5b"], ["E7a", "E7b"]]
    for key in ("C5a", "C5b", "C6", "D4", "D7", "D19", "D22", "E7a"):
        assert "runner" in ROW[key]["note"].lower(), key


def test_every_runner_amount_is_a_fact_or_a_step():
    for example in EXAMPLES.examples:
        if example.runner is None:
            continue
        row = ROW[example.key]
        words = json.dumps(RAW_FACTS[example.example_id])
        known = {Fraction(n) for n in re.findall(r"\d+(?:\.\d+)?", words)}
        known |= {
            Fraction(step["value"])
            for step in row["steps"]
            if isinstance(step["value"], str)
        }
        if example.key == "C2":
            known.add(Fraction(-100))  # The rental loss the facts state.
        for person in example.runner["people"]:
            for name, value in person["inputs"].items():
                if isinstance(value, str) and name != "immigration_status":
                    assert Fraction(value) in known, (example.key, name)


def test_runner_defaults_match_the_other_invented_households():
    defaults = {
        name: (
            Fraction(value)
            if isinstance(value, str) and name != "immigration_status"
            else value
        )
        for name, value in EXAMPLES.runner_defaults.items()
    }
    assert defaults == INVENTED_INPUTS


def test_a_case_multiplies_months_but_not_balances():
    assert BALANCES == {"bank_account_assets", "bond_assets", "stock_assets"}
    for example in EXAMPLES.examples:
        if example.runner is None:
            continue
        case = build_case(example, EXAMPLES.runner_defaults)
        assert case.case_id == example.example_id
        assert case.period == example.facts["year"]
        assert {
            name.rsplit(".", 1)[1]: Fraction(value)
            for name, value in case.parameter_overrides.items()
        } == {
            "individual": Fraction(example.facts["individual_rate"]),
            "couple": Fraction(example.facts["couple_rate"]),
        }
        for person, described in zip(
            case.household.people, example.runner["people"], strict=True
        ):
            for name, value in described["inputs"].items():
                if isinstance(value, str) and name != "immigration_status":
                    months = 1 if name in BALANCES else 12
                    assert (
                        Fraction(person.inputs[name])
                        == Fraction(value) * months
                    ), (example.key, name)
                else:
                    assert person.inputs[name] == value


def test_an_amount_a_float_would_round_is_refused():
    """1/3 a month is 4 a year, but a balance of 1/3 has no float."""

    def case_with(name):
        example = copy.deepcopy(BY_KEY["B1"])
        example.runner["people"][0]["inputs"][name] = "1/3"
        return build_case(example, EXAMPLES.runner_defaults)

    held = case_with("pension_income").household.people[0].inputs
    assert held["pension_income"] == 4
    for name in BALANCES:
        with pytest.raises(ExampleError, match="a float would round it"):
            case_with(name)


def test_a_missing_fact_has_no_case():
    with pytest.raises(ExampleError, match="no input holds State"):
        build_case(BY_KEY["F1"], EXAMPLES.runner_defaults)


# The steps checker -----------------------------------------------------------

AMOUNTS = st.fractions(min_value=-5000, max_value=5000, max_denominator=100)


def step(name, expression, value):
    return {
        "name": name,
        "says": "Invented",
        "expression": expression,
        "value": value,
    }


@given(AMOUNTS, AMOUNTS, AMOUNTS.filter(bool))
@settings(deadline=None)
def test_evaluate_is_exact(a, b, c):
    names = {"a": a, "b": b, "c": c}
    assert evaluate("(a - b) / c + 0.1", names) == (a - b) / c + Fraction(
        1, 10
    )
    assert evaluate("max(a, b, c)", names) == max(a, b, c)
    assert evaluate("min(a, -b)", names) == min(a, -b)
    assert evaluate("a <= b", names) is (a <= b)


@given(AMOUNTS, AMOUNTS, AMOUNTS.filter(bool))
@settings(deadline=None)
def test_any_wrong_value_is_refused(a, b, error):
    names = {"a": a, "b": b}
    right = str(a - b)
    assert check_steps([step("x", "a - b", right)], names) == {"x": a - b}
    with pytest.raises(ExampleError, match="states"):
        check_steps([step("x", "a - b", str(a - b + error))], names)


def test_the_checker_knows_no_ssi_rule():
    """Right arithmetic from a wrong reading passes, by design."""
    steps = [step("benefit", "994 - (500 - 85) / 2", "786.5")]
    assert check_steps(steps, {}) == {"benefit": Fraction("786.5")}


@pytest.mark.parametrize(
    ("expression", "message"),
    [
        ("1 / 0", "division by zero"),
        ("later + 1", "no name later"),
        ("(1 < 2) + 1", "only arithmetic"),
        ("1 < 2 < 3", "only arithmetic"),
        ("2 ** 3", "only arithmetic"),
        ("7 // 2", "only arithmetic"),
        ("max(1)", "only arithmetic"),
        ("round(1, 2)", "only arithmetic"),
        ("__import__('os')", "only arithmetic"),
        ("'1'", "isn't an exact amount"),
        ("True", "isn't an exact amount"),
        ("1e3", "isn't an exact amount"),
        ("1 +", "can't be read"),
        ("", "needs an expression"),
    ],
)
def test_only_plain_arithmetic_is_read(expression, message):
    with pytest.raises(ExampleError, match=message):
        check_steps([step("x", expression, "1")], {})


def test_steps_refuse_reuse_and_true_for_one():
    one = step("x", "1", "1")
    with pytest.raises(ExampleError, match="already used"):
        check_steps([one, one], {})
    with pytest.raises(ExampleError, match="states True"):
        check_steps([step("x", "1", True)], {})
    with pytest.raises(ExampleError, match="states 1"):
        check_steps([step("x", "1 < 2", "1")], {})
    with pytest.raises(ExampleError, match="no steps"):
        check_steps([], {})


# Planted faults --------------------------------------------------------------


def household(facts, key):
    wanted = ROW[key]["id"]
    return next(h for h in facts["households"] if h["id"] == wanted)


def answer(answers, key):
    return next(row for row in answers["rows"] if row["key"] == key)


def drop(items, item):
    items.remove(item)


FAULTS = {
    "unknown facts section": (
        lambda f, a: f.update(extra=1),
        "facts: unknown keys",
    ),
    "unknown household key": (
        lambda f, a: household(f, "B1").update(group="B"),
        "unknown keys",
    ),
    "unknown person key": (
        lambda f, a: household(f, "B1")["people"][0].update(pension="1"),
        "unknown keys",
    ),
    "unknown income kind": (
        lambda f, a: household(f, "B2")["people"][0].update(
            monthly_income={"royalties": "500"}
        ),
        "unknown keys",
    ),
    "missing household key": (
        lambda f, a: household(f, "B1").pop("year"),
        "missing keys",
    ),
    "missing default": (
        lambda f, a: f["defaults"]["person"].pop("blind"),
        "facts defaults person: missing keys",
    ),
    "undescribed field": (
        lambda f, a: f["fields"].pop("home"),
        "facts fields: missing keys",
    ),
    "a number for money": (
        lambda f, a: household(f, "B2")["people"][0].update(
            monthly_income={"pension": 500}
        ),
        "dollars and cents",
    ),
    "negative money": (
        lambda f, a: household(f, "B2").update(individual_rate="-994"),
        "dollars and cents",
    ),
    "one-sided couple": (
        lambda f, a: household(f, "B11")["people"][1].update(couple_with=None),
        "name each other",
    ),
    "absent parent": (
        lambda f, a: household(f, "D6")["people"][0].update(
            parents_in_home=["p9"]
        ),
        "parent isn't",
    ),
    "repeated person": (
        lambda f, a: household(f, "B29")["people"][1].update(person="p1"),
        "Duplicate person",
    ),
    "repeated household": (
        lambda f, a: f["households"].append(household(f, "B1")),
        "Duplicate household identifier",
    ),
    "question about nobody": (
        lambda f, a: household(f, "B1")["asked"][0].update(person="p2"),
        "nobody here",
    ),
    "unknown quantity": (
        lambda f, a: household(f, "B1")["asked"][0].update(quantity="tax"),
        "unknown quantity",
    ),
    "facts row missing": (
        lambda f, a: drop(f["households"], household(f, "B1")),
        "only one side",
    ),
    "answers row missing": (
        lambda f, a: drop(a["rows"], answer(a, "B1")),
        "only one side",
    ),
    "repeated answer": (
        lambda f, a: a["rows"].append(answer(a, "B1")),
        "Duplicate answer identifier",
    ),
    "repeated key": (
        lambda f, a: answer(a, "B2").update(key="B1"),
        "Duplicate answer key",
    ),
    "unknown answer key": (
        lambda f, a: answer(a, "B1").update(checked=True),
        "unknown keys",
    ),
    "missing clause": (
        lambda f, a: answer(a, "B1").update(clauses=[]),
        "no clause",
    ),
    "wrong step": (
        lambda f, a: answer(a, "B2")["steps"][-1].update(value="515"),
        "states 515",
    ),
    "wrong answer": (
        lambda f, a: answer(a, "B2")["answers"][0].update(value="515"),
        "isn't step",
    ),
    "answer from another step": (
        lambda f, a: answer(a, "B2")["answers"][0].update(step="countable"),
        "isn't step",
    ),
    "answer to another question": (
        lambda f, a: answer(a, "B2")["answers"][0].update(months="May"),
        "answers and questions differ",
    ),
    "printed figure that agrees": (
        lambda f, a: answer(a, "B2")["answers"][0].update(printed="514"),
        "only where it differs",
    ),
    "changed fact rate": (
        lambda f, a: household(f, "B2").update(individual_rate="995"),
        "states 514",
    ),
    "group against its key": (
        lambda f, a: answer(a, "B1").update(group="A"),
        "key and group differ",
    ),
    "unknown group": (
        lambda f, a: answer(a, "B1").update(group="G", key="G1"),
        "unknown group",
    ),
    "refusal where a number is due": (
        lambda f, a: answer(a, "B1").update(refusal="couple"),
        "expects",
    ),
    "no refusal where one is due": (
        lambda f, a: answer(a, "D1").pop("refusal"),
        "expects",
    ),
    "unnamed refusal": (
        lambda f, a: answer(a, "D1").update(refusal="other"),
        "unknown refusal",
    ),
    "missing fact with a runner entry": (
        lambda f, a: answer(a, "F1").update(runner=answer(a, "B1")["runner"]),
        "describe it to the runner, or name",
    ),
    "question the runner can't answer": (
        lambda f, a: household(f, "B1")["asked"][0].update(months="May"),
        "can't answer this question",
    ),
    "uncontracted runner input": (
        lambda f, a: answer(a, "B1")["runner"]["people"][0]["inputs"].update(
            state="CA"
        ),
        "unknown keys",
    ),
    "missing runner default": (
        lambda f, a: a["runner_defaults"].pop("age"),
        "runner defaults: missing keys",
    ),
    "a number for a runner amount": (
        lambda f, a: a["runner_defaults"].update(pension_income=0),
        "isn't an exact amount",
    ),
    "one for yes": (
        lambda f, a: a["runner_defaults"].update(is_blind=1),
        "yes or no",
    ),
    "person missing from the runner entry": (
        lambda f, a: answer(a, "B11")["runner"]["people"].pop(),
        "people differ",
    ),
    "person in two units": (
        lambda f, a: answer(a, "B11")["runner"].update(
            marital_units=[["p1", "p2"], ["p2"]]
        ),
        "hold each person once",
    ),
    "refusal without a detail": (
        lambda f, a: a["refusals"]["couple"].update(detail=""),
        "detail",
    ),
    "amount without a clause": (
        lambda f, a: a["amounts"]["general_exclusion"].update(clause=""),
        "no clause",
    ),
    "amount that shadows a rate": (
        lambda f, a: a["amounts"].update(
            individual_rate={"amount": "1", "clause": "Invented"}
        ),
        "not a free name",
    ),
}


def test_unplanted_copies_load():
    copied = match_examples(copy.deepcopy(FACTS), copy.deepcopy(ANSWERS))
    assert copied == EXAMPLES


@pytest.mark.parametrize("name", FAULTS)
def test_planted_fault_is_refused(name):
    plant, message = FAULTS[name]
    facts, answers = copy.deepcopy(FACTS), copy.deepcopy(ANSWERS)
    plant(facts, answers)
    with pytest.raises(ExampleError, match=message):
        match_examples(facts, answers)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ('{"a": 1.5}', "Floats"),
        ('{"a": 1e3}', "Floats"),
        ('{"a": NaN}', "Floats"),
        ('{"a": -Infinity}', "Floats"),
        ('{"a": {"b": 1, "b": 2}}', "Duplicate key"),
    ],
)
def test_inexact_or_repeated_json_is_refused(tmp_path, text, message):
    path = tmp_path / "invented.json"
    path.write_text(text)
    with pytest.raises(ExampleError, match=message):
        read_strict_json(path)
