"""The worked SSI examples can be read, matched and re-added exactly.

Every household is invented. Nothing here checks an answer against a
rules engine: these tests cover the two files, their reader, the steps
checker and the description handed to the runner.
"""

import ast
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
    NOT_SETTLED,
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
    r"\b(CFR|POMS|U\.S\.C|416\.\d+|SI \d{5}|FR \d+|manual|regulations?|"
    r"statutes?|laws?|rules?|PolicyEngine\w*|"
    r"refus\w*|guard\w*|runner|engine|deem\w*|ineligible|eligible|"
    r"countable|counts|counted|presumed|one-third|printed|group|answer\w*|"
    r"expect\w* to be|allows?|deductible|disregard\w*|exclu\w*|exempt\w*|"
    r"entitled|payable|qualif\w*|zero|true|false|"
    r"full (?:individual |couple )?rate|"
    r"SSI (?:pays|gives|owes|ignores|leaves)|"
    r"gets (?:nothing|no SSI)|(?:over|under|within) the limit)\b",
    re.IGNORECASE,
)
# Uses that give nothing away, counted by part or household. A quantity's
# meaning has to say what it leaves out, and F11 states its premise openly.
INNOCENT = Counter(
    {
        ("about", "law"): 1,
        ("fields", "rules"): 1,
        ("quantities", "eligible"): 1,
        ("quantities", "exclusion"): 2,
        ("quantities", "zero"): 1,
        ("quantities", "true"): 1,
        ("quantities", "false"): 1,
        ("A2b", "counted"): 1,
        ("E7a", "counted"): 1,
        ("F11", "allows"): 1,
        ("F11", "counts"): 1,
        ("F11", "rules"): 1,
    }
)


def strings(value):
    """Every string in a JSON value, keys included."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for name, item in value.items():
            yield name
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


def leaks(facts):
    """Each leaked word with its count, by the part or household it's in.

    This screen knows only the words listed above. It can't tell whether
    a sentence gives an answer away in other words, so somebody still has
    to read the facts.
    """
    key_of = {row["id"]: key for key, row in ROW.items()}
    parts = {name: facts[name] for name in facts if name != "households"}
    parts |= {key_of[item["id"]]: item for item in facts["households"]}
    found = Counter(
        (name, word.group().lower())
        for name, part in parts.items()
        for text in strings(part)
        for word in LEAKS.finditer(text)
    )
    return found - INNOCENT


def answers_given_away(facts):
    """Keys of rows whose own words hold one of their dollar answers.

    A figure counts whether exact or rounded to the cent. Zero and one
    appear by chance, and the rates are facts, so none of them counts.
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
                figures = {
                    answer.value,
                    round(answer.value, 2),
                    answer.printed,
                }
                if numbers & figures:
                    given.add(example.key)
    return given


def test_facts_hold_no_listed_word_and_no_dollar_answer():
    assert not leaks(FACTS)
    assert not answers_given_away(FACTS)


GIVEAWAYS = (
    "20 CFR 416.1163",
    "See the SSA manual.",
    "an ineligible spouse",
    "It refused",
    "SSI pays the full individual rate.",
    "p1 gets nothing.",
    "The amount is zero.",
    "The reply is false.",
    "p1 meets every immigration rule.",
    "That leaves 150 a month of deductible expenses.",
    "No law on one country or event applies.",
)


@pytest.mark.parametrize(
    "part", ["about", "fields", "quantities", "kinds", "defaults", "B2"]
)
def test_a_planted_leak_is_found_in_every_part(part):
    for words in GIVEAWAYS:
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
        ("B32b", "SSI pays 662.67 a month."),
    ):
        facts = copy.deepcopy(FACTS)
        household(facts, key)["circumstances"] = [words]
        assert answers_given_away(facts) == {key}


# Facts that an answer, or a household that could exist, depends on.
SPONSORED = (
    "Form I-134, as a condition of that person's admission",
    "never signed the newer one, Form I-864",
    "admitted for permanent residence in March 2024",
    "has never been a refugee or been granted asylum",
    "receives SSI and has no other income",
)
CLEARED = (
    "never served in the armed forces, nor has any spouse or parent",
    "wasn't receiving SSI in August 1996",
)
HOUSING_ONLY = (
    "The household's housing costs are 900 a month",
    "The friends buy all the food and provide every meal p1 eats",
    "has confirmed these amounts to SSA",
)
NO_AID = "Nobody in the home receives SNAP, TANF or any other payment"
HOSTED_FREE = (
    "p1 neither owns nor rents it",
    "gives p1 housing and every meal, and p1 pays nothing",
)
APART_FOR_GOOD = "They don't intend to live together again"
SEPARATED = (
    "separated in the spring of the year before",
    "The spouse lives in another home",
    "claims SSI separately",
    "p1 rents a home alone at the market rent",
)
SPOUSE_AT_HOME = (
    "p1 and p2 own a home",
    "p2 lives there alone while p1 is away, pays all the housing costs",
)
SON_PAYS_RENT = (
    "Nobody else lives there. They buy all their own food",
    "Their son, who lives elsewhere, pays all the rent",
)
SON_PAYS_SPOUSES_RENT = (
    "p2 lives there alone while p1 is away",
    "A son who lives elsewhere pays all the rent",
)
FED_BY_NEIGHBOUR = (
    "p1 owns a home, lives there alone and pays all the housing costs",
    "A neighbour gives p1 all the food p1 eats",
)
LODGER = (
    "a lodger, who isn't a relative",
    "There is no other expense",
)
JOINT_ACCOUNT = (
    "Either may withdraw all of it",
    "Nobody has shown whose money it is",
)
NO_AIDED_QUARTER = "earned no work quarter while receiving a federal benefit"
PROTECTED = "Temporary protected status since 2015, and no other status"
IN_CALIFORNIA = (
    "p1 lives in California all year, on their own and with cooking",
)
# Every row that adds words of its own to the defaults.
DECIDING_WORDS = {
    "A1": ("Net earnings from self-employment, as defined for Social Secur",),
    "A2a": ("p1 wasn't on SSI when the overpayment arose",),
    "A2b": (
        "p1 was on SSI when the overpayment arose",
        "SSI counted the overpaid amount as income then",
    ),
    "A5": (
        "at the market rent of 700 from someone who isn't a relative",
        "A relative who lives elsewhere pays all the rent",
    ),
    "A6": (*HOSTED_FREE, NO_AID),
    "A8a": SEPARATED,
    "A8b": SEPARATED,
    "A9": ("They aren't related", "present themselves to their community"),
    "A10": ("died in the spring of the year before",),
    "A12": ("p1 gave up the former home",),
    "A14": SPOUSE_AT_HOME,
    "A15": (
        "from p1's child, who lives elsewhere",
        "The child charges less because they are family",
    ),
    "B7": ("a net loss of 1200 for the year",),
    "B8": ("a net loss of 1200 for the year",),
    "B15": (
        "They neither own nor rent it",
        "both of them housing and every meal",
        "they pay nothing",
        NO_AID,
    ),
    "B16": SON_PAYS_RENT,
    "B17": (*SON_PAYS_RENT, "they have shown SSA the rent receipts"),
    "B18": ("keep it while they are away, and pay its costs",),
    "B19": (
        "Neither p1 nor p2 owns or rents it",
        "The sister gives p2 housing and every meal, and p2 pays nothing",
        NO_AID,
    ),
    "B20": SON_PAYS_SPOUSES_RENT,
    "B21": (*HOSTED_FREE, NO_AID),
    "B22": (
        "p1 neither owns nor rents it",
        "and some meals",
        "p1 pays nothing for housing but buys the other meals",
        NO_AID,
    ),
    "B23": (
        "p1 owns a home and lives there alone",
        "A daughter who lives elsewhere pays the heating bills",
        "p1 has shown SSA the bills",
    ),
    "B24": FED_BY_NEIGHBOUR,
    "B25": (
        "from a daughter, who lives elsewhere",
        "The rent is 352 a month and the market rent is 700",
        "p1 pays the rent, all the other housing costs and all the food",
    ),
    "B26": ("p1 gave up the former home",),
    "B27": ("p1 gave up the former home",),
    "B28a": (
        *CLEARED,
        NO_AIDED_QUARTER,
        "Lawful permanent resident since 1990",
    ),
    "B28b": (
        *CLEARED,
        NO_AIDED_QUARTER,
        "Lawful permanent resident since 1990",
        "no quarters from a spouse's or parent's work",
    ),
    "B28c": (
        *CLEARED,
        NO_AIDED_QUARTER,
        "Entered as a lawful permanent resident in 2010",
    ),
    "B29": (
        "split all housing costs equally. Each buys their own food",
        "never been a couple or presented themselves as one",
    ),
    "B30": (*LODGER, "mortgage interest of 200", "depreciation of 100"),
    "B31a": (*HOUSING_ONLY, "p1 pays 285 a month toward them", NO_AID),
    "B31b": (*HOUSING_ONLY, "p1 pays 200 a month toward them", NO_AID),
    "B32a": (*HOSTED_FREE, "p1 and the sister both receive SNAP"),
    "B32b": (*HOSTED_FREE, NO_AID),
    "B33": (
        "p1 owns the home",
        "The son pays all the housing costs of 900 a month and provides every",
        "p1 pays nothing",
        NO_AID,
    ),
    "B34a": (*JOINT_ACCOUNT, "The brother neither receives nor claims SSI"),
    "B34b": (*JOINT_ACCOUNT, "The brother also claims SSI"),
    "B35": (
        "p1 receives one tax refund in the year",
        "All of it comes from the earned income tax credit",
        "p1 stopped work in June of that year",
        "A public child placement agency pays p1 600 a month for fostering",
        "under the United States Housing Act of 1937",
    ),
    "B36": ("p1 owns the home", "used for daily transport"),
    "B37": SPOUSE_AT_HOME,
    "B38": (*CLEARED, PROTECTED, "isn't a citizen of Cuba or Haiti"),
    "B39": ("200 in cash every month", "p1 may spend it on anything"),
    "B40": ("withholds 200 of p1's benefit each month for Medicare",),
    "B41": ("files the tax return", "pays Social Security tax on the profit"),
    "B42": ("to mow p1's lawn", "He pays the service directly"),
    "B43": ("a loan that must be repaid", "spends it in the month it arrives"),
    "B44a": (
        "p1 moved out of the couple's home for good",
        APART_FOR_GOOD,
    ),
    "B44b": (
        "In the summer of the year before, the spouse moved for good",
        APART_FOR_GOOD,
    ),
    "C2": (*LODGER, "mortgage interest of 150"),
    "C3": (
        "based on need and paid for by the federal government",
        "p1 served in the armed forces and has no dependants",
    ),
    "C5a": (*CLEARED, "refugee in January 2018, and still a refugee"),
    "C5b": (*CLEARED, "refugee in January 2023, and still a refugee"),
    "C6": (
        "p1 can cash at any time without a penalty",
        "It held 1900 until January",
        "p1 withdraws 100 every month and spends it that month",
    ),
    "C7": SON_PAYS_RENT,
    "C8": ("p1 gets no state supplement",),
    "C9": FED_BY_NEIGHBOUR,
    "C10": SPOUSE_AT_HOME,
    "C11": (
        *CLEARED,
        "Paroled into the United States in March 2025 for two years, and no",
        "a citizen of Brazil and of no other country",
    ),
    "C12": (*CLEARED, "Conditional entrant since 1979, and no other status"),
    "C13": SON_PAYS_SPOUSES_RENT,
    "D4": SPONSORED,
    "D7": SPONSORED,
    "D18": (
        "Department of Veterans Affairs, based on need",
        "The pension includes no amount for p1",
    ),
    "D19": (
        "p1 and p2 own a joint bank account",
        "two burial plots worth 500 each, meant for themselves",
        "a pension fund that holds 5000 for p2, who can withdraw it at any",
    ),
    "D22": (
        "p1 attends college full time",
        "Classes stop from June to August, and p1 goes back in September",
        "p1 pays an equal share of all housing and food costs",
        "p1's parents live elsewhere",
    ),
    "E7a": ("p1 and p2 receive SNAP together", "p2's pension was counted"),
    "E17": (
        "p2 has never served in the armed forces, nor has p1 or any parent",
        "p2 wasn't receiving SSI in August 1996",
        PROTECTED,
        "p2 isn't a citizen of Cuba or Haiti",
    ),
    "E18": ("p1 can cash at any time without a penalty",),
    "E19": (
        "p1 could get at it only by leaving the job",
        "it offers no regular payments",
        "p1 is still employed there",
    ),
    "F1": IN_CALIFORNIA,
    "F2": IN_CALIFORNIA,
    "F8": (
        "taxi rides to and from work, and needs them to work",
        "keeps p1 from driving and from using public transport",
        "Nobody repays it",
        "p1 isn't blind",
    ),
    "F11": (
        "Suppose that",
        "SSA counts the sponsor's income under its older sponsor rules",
        "The spouse isn't a sponsor",
        "nobody else depends on them, and they give p1 nothing",
    ),
    "F13": ("p1 is in a state prison all year",),
    "F16": ("p1 lives in Puerto Rico all year",),
    "F17": (
        "One is used for daily transport",
        "with nothing owed on it, and p1 doesn't need it",
    ),
    "F23": (
        "p1 had no income in the year before",
        "from January to June and nothing from July to December",
    ),
    "F30": (
        "the friend repays the 500 that p1 had lent",
        "gives p1 football tickets that p1 could sell for 100",
        "p1 couldn't have expected either receipt",
    ),
    "F31": (
        "based on need and paid for wholly by the state",
        "It isn't a supplement to SSI",
    ),
    "F32": (
        *CLEARED,
        "Lawful permanent resident since January 2023",
        "Lived and worked here on temporary work visas",
    ),
    "F33": (
        *CLEARED,
        "Admitted as a refugee in January 2023",
        "Lawful permanent resident since January 2025",
    ),
}


def test_deciding_facts_are_stated():
    for key, phrases in DECIDING_WORDS.items():
        words = " ".join(strings(BY_KEY[key].facts))
        missing = [phrase for phrase in phrases if phrase not in words]
        assert not missing, key


def test_every_row_with_words_of_its_own_has_its_deciding_facts_listed():
    said = {
        name
        for name, value in FACTS["defaults"]["household"].items()
        if isinstance(value, str)
    } | {"circumstances", "immigration"}
    own = {
        key
        for key, row in ROW.items()
        for item in [RAW_FACTS[row["id"]]]
        if any(said & holder.keys() for holder in (item, *item["people"]))
    }
    assert own == DECIDING_WORDS.keys()


IN_CARE = (
    "In a nursing home since the summer before, for every whole month of the "
    "year. Medicaid pays 80 percent of the cost of care. "
)
STAYING = IN_CARE + "The person doesn't expect to leave."
RETURNING = (
    IN_CARE + "The stay is meant to end, and the person intends to return to "
    "the shared home."
)
# Each stay in a facility, person by person.
STAYS = {
    "A12": [STAYING],
    "A14": [RETURNING],
    "B18": [RETURNING, RETURNING],
    "B19": [RETURNING],
    "B20": [RETURNING],
    "B26": [STAYING],
    "B27": [
        "In a private nursing home since the summer before, for every whole "
        "month of the year. Medicaid pays exactly 50 percent of the cost of "
        "care. A charity pays the nursing home the other 50 percent."
    ],
    "B37": [RETURNING],
    "B44a": [STAYING],
    "C10": [RETURNING],
    "C13": [RETURNING],
}


def test_each_stay_says_who_pays_and_how_long_it_lasts():
    stays = defaultdict(list)
    for key, row in ROW.items():
        for person in RAW_FACTS[row["id"]]["people"]:
            if "medical_facility" in person:
                stays[key].append(person["medical_facility"])
    assert stays == STAYS


# Rows whose own words say what changes, and how the year began.
OWN_TIMING = {"B35", "C6", "D22", "F23", "F30"}


def test_every_row_says_how_the_two_months_before_the_year_stood():
    timing = {
        key: BY_KEY[key].facts["timing"]
        for key in ROW
        if "timing" in RAW_FACTS[ROW[key]["id"]]
    }
    assert timing.keys() == OWN_TIMING
    timing["default"] = FACTS["defaults"]["household"]["timing"]
    for key, words in timing.items():
        assert "two months before" in words or "year before" in words, key


# The rule on public assistance households changed in September 2024, and so
# did the one on food. These rows sit in the year their answers need.
YEARS = {"B15": 2023, "B19": 2023, "C9": 2024, "D22": 2025}


def test_each_row_is_in_the_year_its_answer_needs():
    years = {example.key: example.facts["year"] for example in BY_KEY.values()}
    assert {key: year for key, year in years.items() if year != 2026} == YEARS


def test_only_the_sponsor_row_supposes_a_premise():
    supposes = {
        key
        for key, row in ROW.items()
        if any(
            "suppose" in text.lower() for text in strings(RAW_FACTS[row["id"]])
        )
    }
    assert supposes == {"F11"}
    assert any("'Suppose' states a premise" in text for text in FACTS["about"])


def test_household_numbers_hide_the_order_and_the_key():
    """They hide no more: old rates can still show SSA's own examples."""
    ids = [example.example_id for example in EXAMPLES.examples]
    assert ids == [f"household-{n:03d}" for n in range(1, len(ids) + 1)]
    groups = [example.group for example in EXAMPLES.examples]
    # Numbered group by group, the six groups would change five times.
    assert sum(a != b for a, b in zip(groups, groups[1:], strict=False)) > 40
    text = FACTS_PATH.read_text(encoding="utf-8")
    assert not re.findall(r"\b[A-G]\d+[a-d]?\b", text)
    assert "could recognise those rows by their rates" in " ".join(
        FACTS["about"]
    )


# The numbers a step takes from a household's sentences, and the field that
# states them. Income, balances, work quarters and the year have fields of
# their own.
FROM_WORDS = {
    "A1": ("circumstances", "2400"),
    "A2b": ("circumstances", "20"),
    "A15": ("home", "280", "410"),
    "B7": ("circumstances", "1200"),
    "B8": ("circumstances", "1200"),
    "B17": ("home", "200"),
    "B23": ("home", "200"),
    "B25": ("home", "352"),
    "B27": ("medical_facility", "50"),
    "B28c": ("immigration", "2010"),
    "B30": ("circumstances", "500", "200"),
    "B31a": ("home", "900", "285"),
    "B31b": ("home", "900", "200"),
    "B34a": ("property", "3000"),
    "B34b": ("property", "3000"),
    "B39": ("circumstances", "200"),
    "B41": ("circumstances", "6000"),
    "C2": ("circumstances", "50", "150"),
    "C3": ("public_assistance", "300"),
    "C5a": ("immigration", "2018"),
    "C5b": ("immigration", "2023"),
    "C6": ("property", "1900"),
    "D4": ("circumstances", "2024"),
    "D7": ("circumstances", "2024"),
    "D19": ("property", "1000"),
    "D22": ("circumstances", "2540", "1270"),
    "E18": ("property", "50000"),
    "E19": ("property", "5000"),
    "F8": ("circumstances", "100"),
    "F11": ("circumstances", "1919.50"),
    "F17": ("property", "2500"),
    "F23": ("circumstances", "4000"),
    "F30": ("circumstances", "50", "100"),
    "F31": ("public_assistance", "200"),
    "F32": ("immigration", "2023"),
    "F33": ("immigration", "2023"),
}
# Counts of children who claim no SSI, and of summer months.
MULTIPLIERS = {"D8": {2}, "D22": {3}}
# C1 states the balance that earns the interest. Its steps don't need it.
AMOUNT_NO_STEP_USES = {("C1", Fraction(1500))}


def numbers_by_place(expression):
    """Each number written in an expression, with where it stands."""

    def walk(node, place):
        if isinstance(node, ast.Constant):
            text = ast.get_source_segment(expression, node)
            yield Fraction(text), place
        elif isinstance(node, ast.BinOp):
            divides = isinstance(node.op, ast.Div)
            multiplies = isinstance(node.op, ast.Mult)
            yield from walk(node.left, "multiplier" if multiplies else "")
            yield from walk(node.right, "divisor" if divides else "")
        elif isinstance(node, ast.Call):
            for item in node.args:
                yield from walk(item, "bound")
        else:
            for item in ast.iter_child_nodes(node):
                yield from walk(item, "")

    yield from walk(ast.parse(expression, mode="eval").body, "bound")


def stated_in(item, field):
    """The whole numbers and decimals in one field's words."""
    holders = (item, *item["people"])
    words = " ".join(
        text
        for holder in holders
        if field in holder
        for text in strings(holder[field])
    )
    # Neither "p1" nor "household-016" holds a number.
    return {
        Fraction(n)
        for n in re.findall(r"(?<![\w.-])\d+(?:\.\d+)?(?!\w)", words)
    }


def unsupported_numbers(facts, answers):
    """Step numbers that no fact gives, and given amounts no step uses."""
    raw = {item["id"]: item for item in facts["households"]}
    wrong = set()
    for row in answers["rows"]:
        key, item = row["key"], raw[row["id"]]
        amounts = {
            Fraction(amount)
            for person in item["people"]
            for name in ("monthly_income", "balances")
            for amount in person.get(name, {}).values()
        }
        field, *said = FROM_WORDS.get(key, ("circumstances",))
        said = set(map(Fraction, said))
        wrong |= {(key, number) for number in said - stated_in(item, field)}
        counts = {
            Fraction(person["work_quarters"])
            for person in item["people"]
            if "work_quarters" in person
        }
        used = set()
        for step in row["steps"]:
            for number, place in numbers_by_place(step["expression"]):
                if number in amounts | said:
                    used.add(number)
                elif not (
                    number in counts | {item["year"]}
                    or (place == "bound" and number == 0)
                    or (place == "divisor" and number in (2, 3, 12))
                    or (
                        place == "multiplier"
                        and number in MULTIPLIERS.get(key, ())
                    )
                ):
                    wrong.add((key, number))
        wrong |= {(key, number) for number in (amounts | said) - used}
    return wrong - AMOUNT_NO_STEP_USES


def test_every_number_in_a_step_is_a_fact_or_a_plain_divisor():
    """A mistyped fact would otherwise pass the arithmetic."""
    assert not unsupported_numbers(FACTS, ANSWERS)


@pytest.mark.parametrize(
    ("key", "old", "new"),
    [
        # The only 16 in this household is in its own number.
        ("B3", "max(15 -", "max(16 -"),
        # 3 is a divisor here, never an amount to subtract.
        ("B3", "max(15 -", "max(3 -"),
        # The person's age, and the price of a burial plot.
        ("D19", "1000 <=", "70 <="),
        ("D19", "1000 <=", "500 <="),
        # One spouse's income twice, and the other's not at all.
        ("B12", "500 + 300", "500 + 500"),
        ("B28b", "39 >=", "38 >="),
        ("D8", "2 * allocation, 0", "3 * allocation, 0"),
    ],
)
def test_a_number_from_nowhere_is_found(key, old, new):
    answers = copy.deepcopy(ANSWERS)
    row = answer(answers, key)
    changed = [item for item in row["steps"] if old in item["expression"]]
    assert len(changed) == 1
    changed[0]["expression"] = changed[0]["expression"].replace(old, new)
    assert {found for found, _ in unsupported_numbers(FACTS, answers)} == {key}


def test_every_named_amount_is_used():
    words = " ".join(
        step["expression"] for row in ANSWERS["rows"] for step in row["steps"]
    )
    assert ANSWERS["amounts"].keys() <= set(re.findall(r"\w+", words))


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


def test_second_readings_are_kept_where_they_differed():
    kept = {
        key: {item["answer"] for item in row["second_reading"]["answers"]}
        for key, row in ROW.items()
        if "second_reading" in row
    }
    open_rows = ("A9", "B31a", "B31b", "C9", "D4", "D7", "F8", "F11", "F30")
    assert kept == {
        **{key: {NOT_SETTLED} for key in open_rows},
        "B15": {"1391/2"},
        "B19": {"994"},
        "B27": {"30"},
    }
    assert "second_reading" not in json.dumps(FACTS)


# The description handed to the runner --------------------------------------

# Rows where the law, or the point of the row, makes the runner's entry
# differ from the plain fact, with the amount entered.
ENTERED_DIFFERENTLY = {
    ("A2b", "p1", "social_security"): "180",
    ("D19", "p1", "bank_account_assets"): "1000",
    ("B34a", "p1", "bank_account_assets"): "3000",
    ("B34b", "p1", "bank_account_assets"): "1500",
}


def test_plain_facts_reach_the_runner_unchanged():
    # A new kind of income or balance needs a line in ``expected`` below.
    assert {name: set(kinds) for name, kinds in FACTS["kinds"].items()} == {
        "monthly_income": {"social_security", "pension", "wages", "interest"},
        "balances": {"bank_account"},
    }
    differs = {}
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
                (example.key, facts["person"], name): inputs[name]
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
MEALS_GIVEN = {
    "ssi_others_pay_all_meals": True,
    "ssi_receives_food_from_others": True,
}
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
    "B31a": {"p1": MEALS_GIVEN},
    "B31b": {"p1": ANOTHERS_HOME},
    "B32a": {"p1": MEALS_GIVEN},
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


def test_two_pairs_look_alike_to_the_runner():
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


IN_A_FACILITY = ("Medicaid pays most of the cost", "how long the stay lasts")
HOSTED = ("another person's household", "no input for the host")
APART = ("leaves out the spouse, who no longer lives with p1",)
RENTED = ("shelter from outside the home", "no input for the rent")
SHARED = ("no input for the costs or the payment", "20 dollar tolerance")
IN_2023 = (
    "SI 00835.130 G.1.b and SI 01415.059 B, then point to no one-third",
    "20 CFR 416.1147 and the older SI 00835.200 A.1 still state one for a",
    "No SSA text we found reconciles them",
)
# What each note has to say, by row: the fact that the runner's record
# leaves out or changes. A10's and F11's notes are about SSA's text.
NOTES_SAY = {
    "A1": ("net earnings by the month",),
    "A2a": ("before withholding", "no input for the overpayment"),
    "A2b": ("in place of the 200", "no input for the overpayment"),
    "A5": RENTED,
    "A6": HOSTED,
    "A8a": APART,
    "A8b": APART,
    "A9": ("one marital unit and two tax units",),
    "A10": ("SSA prints 256.50", "second general exclusion"),
    "A12": IN_A_FACILITY,
    "A14": IN_A_FACILITY,
    "A15": ("holds the subsidy", "no input for either rent"),
    "B7": ("the loss by the month",),
    "B8": ("the loss by the month",),
    "B15": (*IN_2023, *HOSTED),
    "B16": RENTED,
    "B17": ("200 on both spouses", "no input for the rent receipts"),
    "B18": IN_A_FACILITY,
    "B19": (*IN_2023, *IN_A_FACILITY, "no input for the sister"),
    "B20": (*IN_A_FACILITY, *RENTED),
    "B21": HOSTED,
    "B22": ("some meals", "no input for the sister or for the 600"),
    "B23": ("the 200 as the value shown", "no input for the bills"),
    "B25": ("no help with shelter", "no input for the rent"),
    "B26": IN_A_FACILITY,
    "B27": ("Medicaid doesn't pay most", "exact share", "charity"),
    "B28a": ("no input for the date", "how the quarters were earned"),
    "B28b": ("no input for the date", "a spouse's or parent's quarters"),
    "B28c": ("no input for the date of entry", "five-year bar"),
    "B30": ("holds the net rent", "the rent, the interest or the deprec"),
    "B31a": (*SHARED, "p1's own household"),
    "B31b": (*SHARED, "another person's household"),
    "B32a": ("p1's own household", "no input for SNAP or for the sister"),
    "B32b": HOSTED,
    "B33": ("isn't another person's", "no input for the son"),
    "B34a": ("the whole account as p1's", "no input for the brother"),
    "B34b": ("p1's half of the account", "no input for the brother"),
    "B35": ("tax refund, the foster payments and the housing subsidy",),
    "B36": ("leaves out the home and the car",),
    "B37": IN_A_FACILITY,
    "B38": ("no input for citizenship or the date",),
    "B39": ("the gift as financial assistance",),
    "B40": ("before withholding", "no input for the premiums"),
    "B41": ("7.65 percent", "no input for the profit"),
    "B42": ("leaves out the lawn service",),
    "B43": ("leaves out the loan",),
    "B44a": (*APART, "no input for the share"),
    "B44b": APART,
    "C2": ("the loss of 100", "no input for the rent or the interest"),
    "C3": ("no input for the need test or the federal funding",),
    "C5a": ("not the date of admission",),
    "C5b": ("not the date of admission",),
    "C6": ("leaves the account out",),
    "C7": ("the shelter input for one spouse only",),
    "C8": ("no input for a state supplement",),
    "C9": ("for the whole year", "a rule that changes within the year"),
    "C10": IN_A_FACILITY,
    "C11": ("no input for the date, the length of the parole or citizen",),
    "C12": ("no input for the date or for any exception",),
    "C13": (*IN_A_FACILITY, *RENTED),
    "D4": ("can't hold the person whose stay the spouse sponsors",),
    "D7": ("can't hold the person whose stay the parent sponsors",),
    "D18": ("no input for the need test",),
    "D19": ("the joint account on one spouse", "leaves out the burial plots"),
    "D22": ("can't hold wages that change", "leaves them out"),
    "E7a": ("can't say that the couple gets SNAP",),
    "E17": ("no input for citizenship, the date or military service",),
    "F11": ("as a premise", "tests only their arithmetic"),
}
# The runner's record of these holds every fact that their answers turn on.
RECORD_IS_WHOLE = set(
    "A3 A4 A7 A11 A13 B1 B2 B3 B4 B5 B6 B9a B9b B10a B10b B11 B12 B13 B14a "
    "B14b B24 B29 C1 D1 D2 D3 D5 D6 D8 D9 D10 E1 E2 E7b E18 E19 E26".split()
)


def test_each_note_says_what_the_record_leaves_out_or_changes():
    notes = {key: row["note"] for key, row in ROW.items() if "note" in row}
    assert notes.keys() == NOTES_SAY.keys()
    for key, phrases in NOTES_SAY.items():
        assert phrases and all(phrase in notes[key] for phrase in phrases), key
    described = {key for key, row in ROW.items() if "runner" in row}
    assert described - notes.keys() == RECORD_IS_WHOLE


def test_every_runner_amount_is_stated_or_worked_out():
    fields = ("home", "public_assistance", "property", "circumstances")
    for example in EXAMPLES.examples:
        if example.runner is None:
            continue
        item = RAW_FACTS[example.example_id]
        known = set().union(
            *(stated_in(item, field) for field in fields),
            (
                Fraction(amount)
                for person in example.facts["people"]
                for name in ("monthly_income", "balances")
                for amount in person[name].values()
            ),
            (
                Fraction(step["value"])
                for step in ROW[example.key]["steps"]
                if isinstance(step["value"], str)
            ),
        )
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
            entered = {**EXAMPLES.runner_defaults, **described["inputs"]}
            assert person.inputs.keys() == entered.keys()
            for name, value in entered.items():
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
    assert evaluate("-a * (b + c)", names) == -a * (b + c)
    assert evaluate("max(a, b, c)", names) == max(a, b, c)
    assert evaluate("min(a, -b)", names) == min(a, -b)
    assert evaluate("a <= b", names) is (a <= b)
    assert evaluate("a < b", names) is (a < b)
    assert evaluate("a >= b", names) is (a >= b)
    assert evaluate("a > b", names) is (a > b)


@given(AMOUNTS, AMOUNTS, AMOUNTS.filter(bool))
@settings(deadline=None)
def test_any_wrong_value_is_refused(a, b, error):
    names = {"a": a, "b": b}
    right = str(a - b)
    assert check_steps([step("x", "a - b", right)], names) == {"x": a - b}
    with pytest.raises(ExampleError, match="states"):
        check_steps([step("x", "a - b", str(a - b + error))], names)


def test_the_checker_knows_no_ssi_rule():
    """Right arithmetic from a wrong reading passes, by design.

    This version of B2 ignores a pension that the facts still state.
    """
    answers = copy.deepcopy(ANSWERS)
    row = answer(answers, "B2")
    row["steps"][-1].update(expression="individual_rate", value="994")
    row["answers"][0].update(value="994")
    read = match_examples(copy.deepcopy(FACTS), answers)
    wrong = {example.key: example for example in read.examples}["B2"]
    assert wrong.answers[0].value == 994 != BY_KEY["B2"].answers[0].value
    assert wrong.facts == BY_KEY["B2"].facts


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
        ("'1'", "only arithmetic"),
        ("1 # + 4", "only arithmetic"),
        ("1 +\\\n 0", "only arithmetic"),
        ("\uff41 + 1", "only arithmetic"),
        ("1_0", "isn't an exact amount"),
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
    with pytest.raises(ExampleError, match="flag isn't a number"):
        check_steps([step("x", "flag + 1", "2")], {"flag": True})
    with pytest.raises(ExampleError, match="isn't a step name"):
        check_steps([step("One", "1", "1")], {})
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
    "an object for a default's words": (
        lambda f, a: f["defaults"]["household"].update(
            home={"estate": "house"}
        ),
        "facts defaults: home needs words",
    ),
    "an object for a person's default": (
        lambda f, a: f["defaults"]["person"].update(
            medical_facility={"kind": "hospital"}
        ),
        "facts defaults: medical_facility needs words",
    ),
    "an object for a field's description": (
        lambda f, a: f["fields"].update(age={"group": "A"}),
        "facts fields: age needs words",
    ),
    "an object for a kind's description": (
        lambda f, a: f["kinds"]["balances"].update(
            bank_account={"units": "USD"}
        ),
        "facts kinds balances: bank_account needs words",
    ),
    "an object for a quantity's description": (
        lambda f, a: f["quantities"].update(
            federal_benefit={"answer": "none"}
        ),
        "facts quantities: federal_benefit needs words",
    ),
    "a quantity with no answer type": (
        lambda f, a: f["quantities"].update(tax="Tax"),
        "facts quantities: unknown keys",
    ),
    "nothing about the facts": (
        lambda f, a: f.update(about=[]),
        "about needs words",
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
    "year before SSI began": (
        lambda f, a: household(f, "B1").update(year=1973),
        "must be a calendar year",
    ),
    "year far ahead": (
        lambda f, a: household(f, "B1").update(year=2101),
        "must be a calendar year",
    ),
    "a person as their own partner": (
        lambda f, a: household(f, "B1")["people"][0].update(couple_with="p1"),
        "name each other",
    ),
    "a person as their own parent": (
        lambda f, a: household(f, "B1")["people"][0].update(
            parents_in_home=["p1"]
        ),
        "a parent isn't in the household",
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
    "repeated parent": (
        lambda f, a: household(f, "D6")["people"][0].update(
            parents_in_home=["p2", "p2"]
        ),
        "Duplicate parent",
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
    "repeated question": (
        lambda f, a: household(f, "B1")["asked"].append(
            dict(household(f, "B1")["asked"][0])
        ),
        "Duplicate question",
    ),
    "published amount with a name in use": (
        lambda f, a: household(f, "B1").update(
            published_amounts={"general_exclusion": "20"}
        ),
        "general_exclusion is already used",
    ),
    "published amount with no plain name": (
        lambda f, a: household(f, "B1").update(
            published_amounts={"State supplement": "20"}
        ),
        "isn't a name",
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
    "false for no dollars": (
        lambda f, a: answer(a, "B10b")["answers"][0].update(
            step="within_limit", value=False
        ),
        "isn't an exact amount",
    ),
    "true for one dollar": (
        lambda f, a: (
            answer(a, "C8")["steps"].append(step("one", "1 <= 1", True)),
            answer(a, "C8")["answers"][0].update(step="one", value=True),
        ),
        "isn't an exact amount",
    ),
    "one for true": (
        lambda f, a: (
            answer(a, "D19")["steps"].append(step("one", "1", "1")),
            answer(a, "D19")["answers"][0].update(step="one", value="1"),
        ),
        "within_resource_limit is yes or no",
    ),
    "printed figure for a yes or no": (
        lambda f, a: answer(a, "D19")["answers"][0].update(printed="2"),
        "no printed figure",
    ),
    "no printed figure, written out": (
        lambda f, a: answer(a, "B2")["answers"][0].update(printed=None),
        "dollars and cents",
    ),
    "answer of an unknown quantity": (
        lambda f, a: answer(a, "B2")["answers"][0].update(quantity="tax"),
        "unknown quantity",
    ),
    "answer given twice": (
        lambda f, a: answer(a, "B2")["answers"].append(
            dict(answer(a, "B2")["answers"][0])
        ),
        "Duplicate answer",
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
    "one for an account's yes": (
        lambda f, a: answer(a, "E18")["runner"]["people"][0][
            "retirement_accounts"
        ][0].update(lump_sum_access=1),
        "lump_sum_access is yes or no",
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
    "tax unit with nobody in it": (
        lambda f, a: answer(a, "B1")["runner"].update(tax_units=[["p1"], []]),
        "tax_units holds an empty unit",
    ),
    "marital unit with nobody in it": (
        lambda f, a: answer(a, "B11")["runner"].update(
            marital_units=[[], ["p1", "p2"]]
        ),
        "marital_units holds an empty unit",
    ),
    "second reading of false for dollars": (
        lambda f, a: answer(a, "B27")["second_reading"]["answers"][0].update(
            answer=False
        ),
        "isn't an exact amount",
    ),
    "second reading that agrees": (
        lambda f, a: answer(a, "B27")["second_reading"]["answers"][0].update(
            answer="994"
        ),
        "only where it differs",
    ),
    "second reading with nothing to settle it": (
        lambda f, a: [
            answer(a, "B27")["second_reading"].pop(name)
            for name in ("clause", "changed_fact")
        ],
        "what settled the difference",
    ),
    "second reading of another question": (
        lambda f, a: answer(a, "B27")["second_reading"]["answers"][0].update(
            person="p2"
        ),
        "doesn't ask",
    ),
    "second reading given twice": (
        lambda f, a: answer(a, "B27")["second_reading"]["answers"].append(
            dict(answer(a, "B27")["second_reading"]["answers"][0])
        ),
        "Duplicate answer",
    ),
    "refusal without a detail": (
        lambda f, a: a["refusals"]["couple"].update(detail=""),
        "detail",
    ),
    "a list for the named amounts": (
        lambda f, a: a.update(amounts=[]),
        "amounts need names",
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


# Six rows that hold every kind of record between them.
VARIED = ("A5", "B11", "B27", "D19", "E18", "F1")
OTHER_VALUES = (None, True, 7, -7, "", "x", [], {})
# A row may state none of these.
MAY_BE_EMPTY = {
    "balances",
    "circumstances",
    "inputs",
    "monthly_income",
    "retirement_accounts",
}


def places(value):
    """Each object or list in a JSON value, with each name or index in it."""
    if isinstance(value, dict | list):
        names = list(value if isinstance(value, dict) else range(len(value)))
        for name in names:
            yield value, name
            yield from places(value[name])


def varied_files():
    """Copies of the two files that hold only the varied rows."""
    facts, answers = copy.deepcopy(FACTS), copy.deepcopy(ANSWERS)
    ids = {ROW[key]["id"] for key in VARIED}
    for document, name in ((facts, "households"), (answers, "rows")):
        document[name] = [row for row in document[name] if row["id"] in ids]
    return facts, answers


def accepted(facts, answers):
    """Whether a pair loads. Any error but the reader's own gets out."""
    try:
        match_examples(facts, answers)
    except ExampleError:
        return False
    return True


def test_a_value_of_another_type_is_refused_everywhere():
    facts, answers = varied_files()
    assert accepted(facts, answers)
    allowed = set()
    for holder, name in [*places(facts), *places(answers)]:
        kept = holder[name]
        for other in OTHER_VALUES:
            # Of its own type, only a new empty or negative value is wrong.
            if type(other) is type(kept) and (
                other == kept or other not in ("", [], {}, -7)
            ):
                continue
            holder[name] = other
            if accepted(facts, answers):
                allowed.add((name, repr(other)))
        holder[name] = kept
    # The default gives no count of work quarters. A number is fine there.
    assert allowed - {("work_quarters", "7")} <= {
        (name, empty) for name in MAY_BE_EMPTY for empty in ("[]", "{}")
    }
    assert accepted(facts, answers)


def test_an_unknown_key_is_refused_in_every_object():
    facts, answers = varied_files()
    # A kind of income or balance needs only a name and a description.
    kinds = facts["kinds"].values()
    objects = [facts, answers]
    for holder, name in [*places(facts), *places(answers)]:
        if isinstance(holder[name], dict):
            objects.append(holder[name])
    for item in objects:
        item["unplanned"] = "x"
        assert accepted(facts, answers) == any(item is kind for kind in kinds)
        del item["unplanned"]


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


@pytest.mark.parametrize("side", ["facts", "answers"])
@pytest.mark.parametrize(
    ("line", "message"),
    [
        ('"about": [],', "Duplicate key"),
        ('"weight": 1.5,', "Floats"),
    ],
)
def test_the_loader_reads_both_files_strictly(tmp_path, side, line, message):
    paths = {"facts": FACTS_PATH, "answers": ANSWERS_PATH}
    text = paths[side].read_text(encoding="utf-8")
    assert text.startswith("{")
    paths[side] = tmp_path / "invented.json"
    paths[side].write_text("{" + line + text[1:], encoding="utf-8")
    with pytest.raises(ExampleError, match=message):
        load_examples(paths["facts"], paths["answers"])
