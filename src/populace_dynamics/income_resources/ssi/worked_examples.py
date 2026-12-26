"""Read invented SSI households, the law's answers, and their steps.

Invariants: facts and answers match one for one; unknown keys, duplicate
keys or identifiers, and floats all refuse; every figure is an exact
fraction; each answer equals the step it names and has its quantity's
type, dollars or true/false. The steps checker redoes arithmetic only. It
knows no SSI rule, so a wrong reading of the law with right arithmetic
passes it.

The facts file states that its households are invented, and it has no key
for an answer, source, group or expected refusal. The reader checks keys
and structure. It can't tell whether a sentence is invented or gives an
answer away. Household numbers hide the order the rows were written in
and the result each should have, and nothing more: someone who knows
SSA's published examples could recognise some rows by their old benefit
rates, and in this set seven pairs of rates show a row's group. A row
whose facts begin with "Suppose" states a premise, and its answer tests
only the arithmetic that follows.

Two readers in turn answered every household from the facts and the law
alone. Where an answer differed from ours, ``first_blind_reading`` or
``second_blind_reading`` keeps it beside ours, with what settled the
difference. The reader checks each record's form. Neither is part of an
``Example``.

Each row's ``runner`` entry says how the household is described to
``SSIRunner``. Choosing that description can take a reading of the law
(net rent, say), so it sits with the answers, never with the facts.
``build_case`` copies it and adds the row's benefit rates. It multiplies
monthly income and shelter values by twelve, and leaves balances alone.
"""

from __future__ import annotations

import ast
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any

from .contract import load_contract
from .records import (
    Case,
    Household,
    MaritalUnit,
    Person,
    RetirementAccount,
)

FACTS_PATH = Path(__file__).with_name("worked_example_facts.json")
ANSWERS_PATH = Path(__file__).with_name("worked_example_answers.json")

# What each group's rows expect of the runner.
NUMBER_GROUPS = frozenset("AB")
REFUSAL_GROUPS = frozenset("CDE")
MISSING_FACT_GROUPS = frozenset("F")
# What a quantity's answer is: dollars, or true or false.
ANSWER_TYPES = {
    "federal_benefit": Fraction,
    "federal_benefit_by_income_month": Fraction,
    "federal_and_state_benefit": Fraction,
    "within_resource_limit": bool,
    "countable_earned_income": Fraction,
    "unearned_income_before_general_exclusion": Fraction,
}
# The only question the runner's steady year can answer.
RUNNER_QUESTION = ("federal_benefit", "every month")

BALANCES = frozenset({"bank_account_assets", "bond_assets", "stock_assets"})
RATE_OVERRIDES = {
    "individual_rate": "gov.ssa.ssi.amount.individual",
    "couple_rate": "gov.ssa.ssi.amount.couple",
}

_HOUSEHOLD_REQUIRED = frozenset(
    {"id", "year", "individual_rate", "couple_rate", "people", "asked"}
)
_PERSON_REQUIRED = frozenset({"person", "age"})
# The facts a row may leave to the file's own defaults, words first.
_HOUSEHOLD_WORDS = frozenset(
    {
        "timing",
        "residence",
        "home",
        "public_assistance",
        "property",
        "other_income_and_help",
    }
)
_HOUSEHOLD_DEFAULTED = _HOUSEHOLD_WORDS | {
    "published_amounts",
    "circumstances",
}
_PERSON_DEFAULTED = frozenset(
    {
        "applies_for_ssi",
        "blind",
        "disabled",
        "student",
        "couple_with",
        "parents_in_home",
        "immigration",
        "work_quarters",
        "medical_facility",
        "monthly_income",
        "balances",
    }
)
_ANSWER_REQUIRED = frozenset(
    {"id", "key", "group", "configuration", "clauses", "steps", "answers"}
)
_ANSWER_OPTIONAL = frozenset({"refusal", "missing_fact", "runner", "note"})
# The answers of two readers who saw only the facts and the law.
BLIND_READINGS = ("first_blind_reading", "second_blind_reading")
# A blind reader's answer where the question had none.
NOT_SETTLED = "not settled"
_ACCOUNT_AMOUNTS = ("balance", "withdrawal_penalty", "taxes")
_ACCOUNT_FACTS = (
    "lump_sum_access",
    "periodic_payment_eligible",
    "employment_exit_required",
)
_MONEY = re.compile(r"(0|[1-9]\d*)(\.\d{1,2})?")
_EXACT = re.compile(r"-?(0|[1-9]\d*)(\.\d+|/[1-9]\d*)?")
_NAME = re.compile(r"[a-z][a-z0-9_]*")
# Python drops comments as it parses, so a step's characters are checked.
_EXPRESSION = re.compile(r"[A-Za-z0-9_+\-*/(),.<>= ]+")


class ExampleError(ValueError):
    """A worked example that can't be read, or whose arithmetic is wrong."""


@dataclass(frozen=True)
class Answer:
    """One answer; ``printed`` is SSA's own figure where it differs."""

    person: str
    quantity: str
    months: str
    value: Fraction | bool
    printed: Fraction | None


@dataclass(frozen=True)
class ExpectedRefusal:
    """The refusal a row names; ``in_runner`` is false until it exists."""

    name: str
    condition: str
    inputs: tuple[str, ...]
    detail: str
    in_runner: bool


@dataclass(frozen=True)
class Example:
    """One invented household: its facts, answers and expectation."""

    example_id: str
    key: str
    group: str
    configuration: str
    facts: Mapping[str, Any]
    clauses: tuple[str, ...]
    answers: tuple[Answer, ...]
    refusal: ExpectedRefusal | None
    missing_fact: str | None
    runner: Mapping[str, Any] | None


def _require(condition: Any, message: str) -> None:
    if not condition:
        raise ExampleError(message)


def _is_text(value: Any) -> bool:
    """Words, with no stray space that would hide a repeated value."""
    return (
        isinstance(value, str)
        and bool(value)
        and value == " ".join(value.split())
    )


def _is_count(value: Any) -> bool:
    return type(value) is int and value >= 0


def _is_list_of(value: Any, test: Any) -> bool:
    return isinstance(value, list) and all(test(item) for item in value)


def _check_words(raw: Any, where: str) -> None:
    """Every name in the object is described by a string of words."""
    _require(isinstance(raw, dict), f"{where}: expected an object")
    for name, value in raw.items():
        _require(_is_text(name), f"{where}: {name!r} isn't a name")
        _require(_is_text(value), f"{where}: {name} needs words")


def _keys(
    value: Any,
    required: Iterable[str],
    optional: Iterable[str],
    where: str,
) -> None:
    """Refuse a missing or unknown key rather than ignore it."""
    _require(isinstance(value, dict), f"{where}: expected an object")
    required = set(required)
    missing = required - value.keys()
    unknown = value.keys() - required - set(optional)
    _require(not missing, f"{where}: missing keys {sorted(missing)}")
    _require(not unknown, f"{where}: unknown keys {sorted(unknown)}")


def _unique(values: Iterable[Any], what: str) -> None:
    seen = set()
    for value in values:
        _require(value not in seen, f"Duplicate {what}: {value}")
        seen.add(value)


def _no_float(text: str) -> None:
    raise ExampleError(f"Floats aren't exact; write {text} as a string")


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict:
    _unique((name for name, _ in pairs), "key")
    return dict(pairs)


def read_strict_json(path: Path) -> Any:
    """Read JSON, refusing floats, NaN, infinities and repeated keys."""
    return json.loads(
        path.read_text(encoding="utf-8"),
        parse_float=_no_float,
        parse_constant=_no_float,
        object_pairs_hook=_no_duplicate_keys,
    )


def exact(text: Any, where: str = "amount") -> Fraction:
    """Read "994", "-100", "57.5" or "994/3" as an exact fraction."""
    _require(
        isinstance(text, str) and _EXACT.fullmatch(text),
        f"{where}: {text!r} isn't an exact amount in a string",
    )
    return Fraction(text)


def _money(value: Any, where: str) -> None:
    _require(
        isinstance(value, str) and _MONEY.fullmatch(value),
        f"{where}: {value!r} isn't dollars and cents in a string",
    )


# Arithmetic ---------------------------------------------------------------

_ARITHMETIC = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.Div: lambda a, b: a / b,
}
_COMPARISONS = {
    ast.Lt: lambda a, b: a < b,
    ast.LtE: lambda a, b: a <= b,
    ast.Gt: lambda a, b: a > b,
    ast.GtE: lambda a, b: a >= b,
}
_FUNCTIONS = {"min": min, "max": max}


def evaluate(
    expression: str, names: Mapping[str, Fraction | bool]
) -> Fraction | bool:
    """Work out one expression in exact fractions.

    It allows + - * /, one comparison, ``min``, ``max``, parentheses,
    decimal numbers and the names it is given. Anything else refuses, a
    comment included.
    """

    def number(node: ast.expr) -> Fraction:
        if isinstance(node, ast.Constant):
            # The source text is exact where Python's float isn't.
            text = ast.get_source_segment(expression, node)
            return exact(text, expression)
        if isinstance(node, ast.Name):
            _require(node.id in names, f"{expression}: no name {node.id}")
            value = names[node.id]
            _require(
                isinstance(value, Fraction),
                f"{expression}: {node.id} isn't a number",
            )
            return value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return -number(node.operand)
        if isinstance(node, ast.BinOp) and type(node.op) in _ARITHMETIC:
            left, right = number(node.left), number(node.right)
            _require(
                not isinstance(node.op, ast.Div) or right != 0,
                f"{expression}: division by zero",
            )
            return _ARITHMETIC[type(node.op)](left, right)
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in _FUNCTIONS
            and len(node.args) > 1
            and not node.keywords
        ):
            return _FUNCTIONS[node.func.id](number(arg) for arg in node.args)
        raise ExampleError(f"{expression}: only arithmetic is allowed")

    _require(
        isinstance(expression, str) and expression.strip(),
        "A step needs an expression",
    )
    _require(
        _EXPRESSION.fullmatch(expression),
        f"{expression}: only arithmetic is allowed",
    )
    try:
        body = ast.parse(expression, mode="eval").body
    except SyntaxError as error:
        raise ExampleError(f"{expression}: can't be read") from error
    if (
        isinstance(body, ast.Compare)
        and len(body.ops) == 1
        and type(body.ops[0]) in _COMPARISONS
    ):
        return _COMPARISONS[type(body.ops[0])](
            number(body.left), number(body.comparators[0])
        )
    return number(body)


def check_steps(
    steps: Any, names: Mapping[str, Fraction | bool], where: str = "steps"
) -> dict[str, Fraction | bool]:
    """Redo each step from the ones before it; refuse any wrong value."""
    _require(isinstance(steps, list) and steps, f"{where}: no steps")
    known = dict(names)
    results: dict[str, Fraction | bool] = {}
    for step in steps:
        _keys(step, ("name", "says", "expression", "value"), (), where)
        name = step["name"]
        _require(
            isinstance(name, str) and _NAME.fullmatch(name),
            f"{where}: {name!r} isn't a step name",
        )
        _require(name not in known, f"{where}: {name} is already used")
        _require(_is_text(step["says"]), f"{where}: {name} says nothing")
        stated = step["value"]
        if not isinstance(stated, bool):
            stated = exact(stated, f"{where}: {name}")
        actual = evaluate(step["expression"], known)
        _require(
            type(actual) is type(stated) and actual == stated,
            f"{where}: {name} states {step['value']}, but "
            f"{step['expression']} is {actual}",
        )
        known[name] = results[name] = actual
    return results


# Facts ----------------------------------------------------------------------


def _check_person_facts(person: Mapping, kinds: Mapping, where: str) -> None:
    """Check the facts that a person may leave to the defaults."""
    for name in ("applies_for_ssi", "blind", "disabled", "student"):
        _require(
            isinstance(person[name], bool), f"{where}: {name} is yes or no"
        )
    for name in ("immigration", "medical_facility"):
        _require(_is_text(person[name]), f"{where}: {name} needs words")
    _require(
        person["work_quarters"] is None or _is_count(person["work_quarters"]),
        f"{where}: work_quarters must be a whole number or null",
    )
    _require(
        person["couple_with"] is None or _is_text(person["couple_with"]),
        f"{where}: couple_with names a person or is null",
    )
    _require(
        _is_list_of(person["parents_in_home"], _is_text),
        f"{where}: parents_in_home lists people",
    )
    _unique(person["parents_in_home"], f"parent in {where}")
    for name in ("monthly_income", "balances"):
        _keys(person[name], (), kinds[name], f"{where} {name}")
        for kind, amount in person[name].items():
            _money(amount, f"{where} {name} {kind}")


def _read_person(
    raw: Any, defaults: Mapping, kinds: Mapping, where: str
) -> dict:
    _keys(raw, _PERSON_REQUIRED, defaults, where)
    person = {**defaults, **raw}
    _require(_is_text(person["person"]), f"{where}: a person needs a name")
    _require(_is_count(person["age"]), f"{where}: age must be a whole number")
    _check_person_facts(person, kinds, where)
    return person


def _check_household_facts(household: Mapping, where: str) -> None:
    """Check the facts that a household may leave to the defaults."""
    for name in sorted(_HOUSEHOLD_WORDS):
        _require(_is_text(household[name]), f"{where}: {name} needs words")
    _require(
        _is_list_of(household["circumstances"], _is_text),
        f"{where}: circumstances must be sentences",
    )
    _require(
        isinstance(household["published_amounts"], dict),
        f"{where}: published_amounts needs names",
    )
    for name, amount in household["published_amounts"].items():
        _require(_NAME.fullmatch(name), f"{where}: {name!r} isn't a name")
        _money(amount, f"{where} {name}")


def _read_household(raw: Any, header: Mapping) -> dict:
    defaults = header["defaults"]["household"]
    where = str(raw.get("id")) if isinstance(raw, dict) else "household"
    _keys(raw, _HOUSEHOLD_REQUIRED, defaults, where)
    household = {**defaults, **raw}
    _require(_is_text(household["id"]), f"{where}: needs an identifier")
    _require(
        type(household["year"]) is int and 1974 <= household["year"] <= 2100,
        f"{where}: year must be a calendar year",
    )
    for name in RATE_OVERRIDES:
        _money(household[name], f"{where} {name}")
    _check_household_facts(household, where)
    _require(
        isinstance(household["people"], list) and household["people"],
        f"{where}: no people",
    )
    people = [
        _read_person(
            person,
            header["defaults"]["person"],
            header["kinds"],
            f"{where} person",
        )
        for person in household["people"]
    ]
    household["people"] = people
    ids = [person["person"] for person in people]
    _unique(ids, f"person in {where}")
    couples = {person["person"]: person["couple_with"] for person in people}
    for name, partner in couples.items():
        _require(
            partner is None
            or (partner != name and couples.get(partner) == name),
            f"{where}: {name}'s couple must name each other",
        )
    for person in people:
        _require(
            set(person["parents_in_home"]) <= set(ids) - {person["person"]},
            f"{where}: a parent isn't in the household",
        )
    _require(
        isinstance(household["asked"], list) and household["asked"],
        f"{where}: nothing is asked",
    )
    for asked in household["asked"]:
        _keys(asked, ("person", "quantity", "months"), (), f"{where} asked")
        _require(
            all(_is_text(value) for value in asked.values()),
            f"{where}: a question needs words",
        )
        _require(asked["person"] in ids, f"{where}: asks about nobody here")
        _require(
            asked["quantity"] in header["quantities"],
            f"{where}: unknown quantity {asked['quantity']!r}",
        )
    _unique(map(_question, household["asked"]), f"question in {where}")
    return household


def _question(item: Mapping) -> tuple[str, str, str]:
    return item["person"], item["quantity"], item["months"]


def read_facts(raw: Any) -> dict[str, dict]:
    """Check the facts file and write its defaults into every household."""
    _keys(
        raw,
        ("about", "fields", "quantities", "kinds", "defaults", "households"),
        (),
        "facts",
    )
    _require(
        _is_list_of(raw["about"], _is_text) and raw["about"],
        "facts: about needs words",
    )
    _keys(raw["defaults"], ("household", "person"), (), "facts defaults")
    for part, names in (
        ("household", _HOUSEHOLD_DEFAULTED),
        ("person", _PERSON_DEFAULTED),
    ):
        _keys(raw["defaults"][part], names, (), f"facts defaults {part}")
    _keys(raw["kinds"], ("monthly_income", "balances"), (), "facts kinds")
    for name, kinds in raw["kinds"].items():
        _check_words(kinds, f"facts kinds {name}")
    _check_household_facts(raw["defaults"]["household"], "facts defaults")
    _check_person_facts(
        raw["defaults"]["person"], raw["kinds"], "facts defaults"
    )
    _keys(raw["quantities"], ANSWER_TYPES, (), "facts quantities")
    _check_words(raw["quantities"], "facts quantities")
    described = (
        _HOUSEHOLD_REQUIRED
        | _HOUSEHOLD_DEFAULTED
        | _PERSON_REQUIRED
        | _PERSON_DEFAULTED
    )
    _keys(raw["fields"], described, (), "facts fields")
    _check_words(raw["fields"], "facts fields")
    _require(isinstance(raw["households"], list), "facts: no households")
    households = [_read_household(item, raw) for item in raw["households"]]
    _unique((item["id"] for item in households), "household identifier")
    return {item["id"]: item for item in households}


# Answers --------------------------------------------------------------------


def _read_refusals(raw: Any) -> dict[str, ExpectedRefusal]:
    _require(isinstance(raw, dict), "answers: refusals need names")
    refusals = {}
    for name, item in raw.items():
        where = f"refusal {name}"
        _require(_is_text(name), f"{where}: needs a name")
        _keys(
            item,
            ("condition", "inputs", "detail", "in_runner", "stops"),
            (),
            where,
        )
        _require(
            _is_text(item["condition"])
            and _is_text(item["detail"])
            and _is_text(item["stops"])
            and _is_list_of(item["inputs"], _is_text)
            and item["inputs"]
            and isinstance(item["in_runner"], bool),
            f"{where}: condition, inputs, detail and in_runner are needed",
        )
        _unique(item["inputs"], f"input in {where}")
        refusals[name] = ExpectedRefusal(
            name,
            item["condition"],
            tuple(item["inputs"]),
            item["detail"],
            item["in_runner"],
        )
    return refusals


def _person_input_types() -> dict[str, str]:
    return {
        row["name"]: row["value_type"]
        for row in load_contract()["rows"]
        if row["entity"] == "Person"
    }


def _read_runner_inputs(raw: Any, types: Mapping, where: str) -> None:
    """Amounts are exact strings; counts, switches and names are plain."""
    _keys(raw, (), types, where)
    for name, value in raw.items():
        kind = types[name]
        if kind == "float" and name != "age":
            exact(value, f"{where} {name}")
        elif kind == "bool":
            _require(isinstance(value, bool), f"{where}: {name} is yes or no")
        elif kind == "Enum":
            _require(_is_text(value), f"{where}: {name} needs a name")
        else:
            _require(_is_count(value), f"{where}: {name} is a whole number")


def _read_runner(raw: Any, facts: Mapping, types: Mapping, where: str) -> None:
    _keys(raw, ("people", "marital_units", "tax_units"), (), where)
    _require(isinstance(raw["people"], list), f"{where}: no people")
    ids = [person["person"] for person in facts["people"]]
    for person in raw["people"]:
        _keys(person, ("person", "inputs"), ("retirement_accounts",), where)
        _read_runner_inputs(person["inputs"], types, where)
        accounts = person.get("retirement_accounts", [])
        _require(isinstance(accounts, list), f"{where}: accounts are a list")
        for account in accounts:
            _keys(account, (*_ACCOUNT_AMOUNTS, *_ACCOUNT_FACTS), (), where)
            for name in _ACCOUNT_AMOUNTS:
                exact(account[name], f"{where} {name}")
            for name in _ACCOUNT_FACTS:
                _require(
                    isinstance(account[name], bool),
                    f"{where}: {name} is yes or no",
                )
    _require(
        [person["person"] for person in raw["people"]] == ids,
        f"{where}: people differ from the facts",
    )
    for name in ("marital_units", "tax_units"):
        units = raw[name]
        _require(
            _is_list_of(units, lambda unit: _is_list_of(unit, _is_text))
            and sorted(pid for unit in units for pid in unit) == sorted(ids),
            f"{where}: {name} must hold each person once",
        )
        _require(all(units), f"{where}: {name} holds an empty unit")


def _read_value(raw: Any, quantity: str, where: str) -> Fraction | bool:
    """Read an answer of its quantity's own type.

    Python counts ``True`` as 1, so a dollar answer must never be one.
    """
    if ANSWER_TYPES[quantity] is bool:
        _require(isinstance(raw, bool), f"{where}: {quantity} is yes or no")
        return raw
    return exact(raw, f"{where}: {quantity}")


def _read_answers(
    raw: Any, facts: Mapping, results: Mapping, where: str
) -> tuple[Answer, ...]:
    _require(isinstance(raw, list), f"{where}: no answers")
    answers = []
    for item in raw:
        _keys(
            item,
            ("person", "quantity", "months", "step", "value"),
            ("printed",),
            f"{where} answer",
        )
        _require(
            all(_is_text(item[name]) for name in ("months", "step"))
            and all(_is_text(value) for value in _question(item)),
            f"{where}: an answer needs words",
        )
        _require(
            item["quantity"] in ANSWER_TYPES,
            f"{where}: unknown quantity {item['quantity']!r}",
        )
        value = _read_value(item["value"], item["quantity"], where)
        step = results.get(item["step"])
        _require(
            type(step) is type(value) and step == value,
            f"{where}: the answer {item['value']} isn't step {item['step']!r}",
        )
        printed = item.get("printed")
        if "printed" in item:
            _require(
                isinstance(value, Fraction),
                f"{where}: a yes or no has no printed figure",
            )
            _money(printed, f"{where} printed")
            printed = Fraction(printed)
            _require(
                printed != value,
                f"{where}: record a printed figure only where it differs",
            )
        answers.append(Answer(*_question(item), value, printed))
    _unique(map(_question, raw), f"answer in {where}")
    _require(
        {_question(item) for item in raw}
        == {_question(item) for item in facts["asked"]},
        f"{where}: answers and questions differ",
    )
    return tuple(answers)


def _read_blind_reading(
    raw: Any, facts: Mapping, answers: Iterable[Answer], where: str
) -> None:
    """Check the record of a reader who answered otherwise.

    It holds that reader's answers, what the difference was, and the
    clause or the changed fact that settled it. A question may have been
    reworded since, so its months needn't match one the row asks now, but
    then the record has to say what changed.
    """
    _keys(raw, ("answers", "difference"), ("clause", "changed_fact"), where)
    _require(
        "clause" in raw or "changed_fact" in raw,
        f"{where}: what settled the difference?",
    )
    for name in ("difference", "clause", "changed_fact"):
        _require(
            name not in raw or _is_text(raw[name]),
            f"{where}: {name} needs words",
        )
    _require(
        isinstance(raw["answers"], list) and raw["answers"],
        f"{where}: no answers",
    )
    asked = set(map(_question, facts["asked"]))
    ours = {
        (item.person, item.quantity, item.months): item.value
        for item in answers
    }
    for item in raw["answers"]:
        _keys(item, ("person", "quantity", "months", "answer"), (), where)
        _require(
            all(_is_text(value) for value in _question(item)),
            f"{where}: a question needs words",
        )
        _require(
            _question(item)[:2] in {question[:2] for question in asked},
            f"{where}: answers a question the row doesn't ask",
        )
        _require(
            _question(item) in asked or "changed_fact" in raw,
            f"{where}: what changed the question?",
        )
        value = item["answer"]
        if value != NOT_SETTLED:
            value = _read_value(value, item["quantity"], where)
        same = ours.get(_question(item))
        _require(
            type(value) is not type(same) or value != same,
            f"{where}: record an answer only where it differs",
        )
    _unique(map(_question, raw["answers"]), f"answer in {where}")


def _read_example(
    raw: Mapping,
    facts: Mapping,
    amounts: Mapping[str, Fraction],
    refusals: Mapping[str, ExpectedRefusal],
    types: Mapping[str, str],
) -> Example:
    where = str(raw["id"])
    _require(
        _is_list_of(raw["clauses"], _is_text) and raw["clauses"],
        f"{where}: no clause",
    )
    _unique(raw["clauses"], f"clause in {where}")
    group = raw["group"]
    _require(raw["key"][0] == group, f"{where}: key and group differ")
    expects = {name for name in ("refusal", "missing_fact") if name in raw}
    if group in NUMBER_GROUPS:
        wanted: set[str] = set()
        _require(
            all(
                _question(asked)[1:] == RUNNER_QUESTION
                for asked in facts["asked"]
            ),
            f"{where}: the runner can't answer this question",
        )
    elif group in REFUSAL_GROUPS:
        wanted = {"refusal"}
    elif group in MISSING_FACT_GROUPS:
        wanted = {"missing_fact"}
    else:
        raise ExampleError(f"{where}: unknown group {group!r}")
    _require(
        expects == wanted,
        f"{where}: a group {group} row expects {sorted(wanted)}",
    )
    _require(
        ("runner" in raw) != ("missing_fact" in raw),
        f"{where}: describe it to the runner, or name the missing fact",
    )
    if "refusal" in raw:
        _require(raw["refusal"] in refusals, f"{where}: unknown refusal")
    if "missing_fact" in raw:
        _require(_is_text(raw["missing_fact"]), f"{where}: which fact?")
    if "runner" in raw:
        _read_runner(raw["runner"], facts, types, where)
    names = {
        **amounts,
        **{name: Fraction(facts[name]) for name in RATE_OVERRIDES},
    }
    for name, amount in facts["published_amounts"].items():
        _require(name not in names, f"{where}: {name} is already used")
        names[name] = Fraction(amount)
    results = check_steps(raw["steps"], names, where)
    answers = _read_answers(raw["answers"], facts, results, where)
    for name in BLIND_READINGS:
        if name in raw:
            _read_blind_reading(raw[name], facts, answers, f"{where} {name}")
    return Example(
        example_id=raw["id"],
        key=raw["key"],
        group=group,
        configuration=raw["configuration"],
        facts=facts,
        clauses=tuple(raw["clauses"]),
        answers=answers,
        refusal=refusals.get(raw.get("refusal")),
        missing_fact=raw.get("missing_fact"),
        runner=raw.get("runner"),
    )


@dataclass(frozen=True)
class ExampleSet:
    """Every example, with the runner's inputs that rows leave unsaid."""

    examples: tuple[Example, ...]
    runner_defaults: Mapping[str, Any]


def match_examples(facts_raw: Any, answers_raw: Any) -> ExampleSet:
    """Join parsed facts and answers; refuse a row missing on either side."""
    facts = read_facts(facts_raw)
    _keys(
        answers_raw,
        ("about", "amounts", "refusals", "runner_defaults", "rows"),
        (),
        "answers",
    )
    _require(
        _is_list_of(answers_raw["about"], _is_text) and answers_raw["about"],
        "answers: about needs words",
    )
    _require(
        isinstance(answers_raw["amounts"], dict),
        "answers: amounts need names",
    )
    amounts = {}
    for name, item in answers_raw["amounts"].items():
        _keys(item, ("amount", "clause"), (), f"amount {name}")
        _require(
            _NAME.fullmatch(name) and name not in RATE_OVERRIDES,
            f"amount {name}: not a free name",
        )
        _require(_is_text(item["clause"]), f"amount {name}: no clause")
        amounts[name] = exact(item["amount"], f"amount {name}")
    refusals = _read_refusals(answers_raw["refusals"])
    types = _person_input_types()
    defaults = answers_raw["runner_defaults"]
    _keys(defaults, types, (), "runner defaults")
    _read_runner_inputs(defaults, types, "runner defaults")
    rows = answers_raw["rows"]
    _require(isinstance(rows, list), "answers: no rows")
    for row in rows:
        where = row.get("id") if isinstance(row, dict) else None
        _keys(
            row,
            _ANSWER_REQUIRED,
            {*_ANSWER_OPTIONAL, *BLIND_READINGS},
            f"answer {where}",
        )
        for name in (
            "id",
            "key",
            "group",
            "configuration",
            "refusal",
            "missing_fact",
            "note",
        ):
            _require(
                name not in row or _is_text(row[name]),
                f"answer {where}: {name} needs words",
            )
    _unique((row["id"] for row in rows), "answer identifier")
    _unique((row["key"] for row in rows), "answer key")
    by_id = {row["id"]: row for row in rows}
    _require(
        by_id.keys() == facts.keys(),
        "Facts and answers must hold the same households; only one side has "
        f"{sorted(by_id.keys() ^ facts.keys())}",
    )
    return ExampleSet(
        tuple(
            _read_example(by_id[name], household, amounts, refusals, types)
            for name, household in facts.items()
        ),
        defaults,
    )


def load_examples(
    facts_path: Path = FACTS_PATH, answers_path: Path = ANSWERS_PATH
) -> ExampleSet:
    """Read both files, match them and redo every step."""
    return match_examples(
        read_strict_json(facts_path), read_strict_json(answers_path)
    )


# The runner's description ---------------------------------------------------


def _plain(amount: Fraction, where: str) -> int | float:
    """The runner sends JSON numbers; refuse one a float can't hold."""
    if amount.denominator == 1:
        return int(amount)
    value = float(amount)
    _require(Fraction(value) == amount, f"{where}: a float would round it")
    return value


def _annual_inputs(
    inputs: Mapping[str, Any], types: Mapping[str, str], where: str
) -> dict:
    values = {}
    for name, value in inputs.items():
        if types[name] == "float" and name != "age":
            months = 1 if name in BALANCES else 12
            value = _plain(exact(value, name) * months, f"{where} {name}")
        values[name] = value
    return values


def build_case(example: Example, runner_defaults: Mapping[str, Any]) -> Case:
    """Describe one household to the runner, exactly as its row says.

    The runner has no name for an invented population, so the case
    borrows "PSID", as the other invented cases do. It holds no survey
    record.
    """
    _require(
        example.runner is not None,
        f"{example.example_id}: no input holds {example.missing_fact}",
    )
    types = _person_input_types()
    marital = {
        f"m{number}": tuple(unit)
        for number, unit in enumerate(example.runner["marital_units"], 1)
    }
    tax = {
        f"t{number}": tuple(unit)
        for number, unit in enumerate(example.runner["tax_units"], 1)
    }

    def unit_of(units: Mapping[str, tuple[str, ...]], person: str) -> str:
        return next(name for name, ids in units.items() if person in ids)

    people = tuple(
        Person(
            person["person"],
            unit_of(marital, person["person"]),
            unit_of(tax, person["person"]),
            _annual_inputs(
                {**runner_defaults, **person["inputs"]},
                types,
                example.example_id,
            ),
            tuple(
                RetirementAccount(
                    **{
                        name: _plain(exact(account[name]), name)
                        for name in _ACCOUNT_AMOUNTS
                    },
                    **{name: account[name] for name in _ACCOUNT_FACTS},
                )
                for account in person.get("retirement_accounts", ())
            ),
        )
        for person in example.runner["people"]
    )
    return Case(
        case_id=example.example_id,
        population="PSID",
        period=example.facts["year"],
        household=Household(
            household_id=example.example_id,
            people=people,
            marital_units=tuple(
                MaritalUnit(name, ids, {}) for name, ids in marital.items()
            ),
            tax_units=tax,
            inputs={},
            tax_unit_inputs={},
            family_inputs={},
            spm_unit_inputs={},
            resource_ownership_validated=True,
        ),
        timing="frozen_annual_state_equal_twelfths",
        parameter_overrides={
            path: _plain(Fraction(example.facts[name]), name)
            for name, path in RATE_OVERRIDES.items()
        },
        enabled_assumptions=("INTERFACE_NATIONAL_GEOGRAPHY",),
    )
