"""The worked SSI examples can be read, matched and re-added exactly.

Every household is invented. Nothing here checks an answer against a
rules engine: these tests cover the two files, their reader, the steps
checker and the description handed to the runner.
"""

import ast
import copy
import hashlib
import json
import math
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import replace
from fractions import Fraction
from functools import cache

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from populace_dynamics.income_resources.ssi.records import RetirementAccount
from populace_dynamics.income_resources.ssi.worked_examples import (
    ANSWERS_PATH,
    BALANCES,
    BLIND_READINGS,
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


def test_every_household_loads_as_the_two_files_say():
    """The defaults fill only what a household leaves out."""
    defaults = FACTS["defaults"]
    rows = {row["id"]: row for row in ANSWERS["rows"]}
    for example in EXAMPLES.examples:
        raw, row = RAW_FACTS[example.example_id], rows[example.example_id]
        people = [defaults["person"] | person for person in raw["people"]]
        assert example.facts == defaults["household"] | raw | {
            "people": people
        }
        for name in ("key", "group", "configuration", "missing_fact"):
            assert getattr(example, name) == row.get(name)
        assert example.runner == row.get("runner")
        assert list(example.clauses) == row["clauses"]
        assert (example.refusal and example.refusal.name) == row.get("refusal")
        assert [
            (item.person, item.quantity, item.months, item.value)
            for item in example.answers
        ] == [
            (
                item["person"],
                item["quantity"],
                item["months"],
                Fraction(item["value"]),
            )
            for item in row["answers"]
        ]


# Both files are fixed on purpose. The tests below check what each part
# says. This one notices any other change.
FILE_HASHES = {
    "worked_example_facts.json": "b907d249d923a632f2cd41b8dd4eed9926d0e06dee9022ffa41d71313e4cc617",
    "worked_example_answers.json": "1c29007321cf1661f8b96875774c7c7016579a5326ec1afe7ebd8d5fc62baf38",
}


@pytest.mark.parametrize("path", [FACTS_PATH, ANSWERS_PATH])
def test_neither_file_changes_unnoticed(path):
    found = hashlib.sha256(path.read_bytes()).hexdigest()
    assert found == FILE_HASHES[path.name], (
        f"{path.name} has changed. If you meant that, check the change "
        "against the law and the other tests in this module. Then set its "
        f"hash in FILE_HASHES to {found}."
    )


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


# Names that hold a digit without stating an amount.
NAMES = re.compile(r"\bp[1-9]\b|\bhousehold-\d{3}\b|\bForm I-(?:134|864)\b")
WHOLE = r"(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)"
# "$1,988 / 3", "662 and 2/3", "5 dollars and 50 cents", "-$.50", "50 cents".
FIGURE = re.compile(
    rf"""
    (?<![\w.,/$%+-])
    (?P<sign>[+-]?)(?:\$\s?(?P<inner_sign>[+-]?))?
    (?:
        (?:(?P<whole>{WHOLE})(?:\s+and\s+|[\s-]+))?
        (?P<top>{WHOLE})\s*/\s*(?P<bottom>[1-9][0-9]*)
    |
        (?P<dollars>{WHOLE})\s+dollars?,?(?:\s+and)?
        \s+(?P<and_cents>[0-9]{{1,2}})\s+cents?\b
    |
        (?P<plain>{WHOLE}(?:\.[0-9]+)?|\.[0-9]+)
        (?P<cents>\s?\N{{CENT SIGN}}|\s+cents?\b)?
    )
    (?![\w/]|[.,-][0-9]|\s*/\s*[0-9])
    (?!\s+(?:hundred|thousand|million|billion|dozen)\b)
    """,
    re.IGNORECASE | re.VERBOSE,
)


def spelled_out(character):
    """A character such as "\N{VULGAR FRACTION TWO THIRDS}" as " 2/3"."""
    if unicodedata.decomposition(character).startswith("<fraction>"):
        character = " " + unicodedata.normalize("NFKC", character)
    return character.replace("\N{FRACTION SLASH}", "/").replace(
        "\N{MINUS SIGN}", "-"
    )


def figures(words):
    """Each amount written in figures, in order, with the parts it holds.

    A digit that belongs to no amount and no known name is an error, so
    none is skipped. An amount written in words isn't read.
    """
    found = []

    def read(match):
        def part(name):
            return Fraction((match[name] or "0").replace(",", ""))

        if match["top"]:
            share = part("top") / part("bottom")
            amount = part("whole") + share
            parts = {part("whole"), part("top"), part("bottom"), share}
        elif match["dollars"]:
            amount = part("dollars") + part("and_cents") / 100
            parts = {part("dollars"), part("and_cents") / 100}
        else:
            amount = part("plain") / (100 if match["cents"] else 1)
            parts = {part("plain")}
        minus = "-" in (match["sign"], match["inner_sign"])
        found.append((-amount if minus else amount, parts | {amount}))
        return " "

    plain = NAMES.sub("name", "".join(map(spelled_out, words)))
    left = FIGURE.sub(read, plain)
    if any(character.isnumeric() for character in left):
        raise ValueError(f"a digit in {words!r} is part of no amount")
    return found


@cache
def numbers_in(words):
    """Every number that the words hold, parts of an amount included."""
    return frozenset().union(*(parts for _, parts in figures(words)))


def answers_given_away(facts):
    """Keys of rows whose own words hold one of their dollar answers.

    A figure counts whether exact or rounded to a cent, up or down. Zero
    and one appear by chance, and the rates are facts, so none of them
    counts.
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
            },
            ensure_ascii=False,
        )
        numbers = numbers_in(words)
        for answer in example.answers:
            if not isinstance(answer.value, bool) and answer.value > 1:
                figures = {
                    answer.value,
                    Fraction(math.floor(answer.value * 100), 100),
                    Fraction(math.ceil(answer.value * 100), 100),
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


ONE_CHARACTER = {
    Fraction(1, 2): "\N{VULGAR FRACTION ONE HALF}",
    Fraction(1, 3): "\N{VULGAR FRACTION ONE THIRD}",
    Fraction(2, 3): "\N{VULGAR FRACTION TWO THIRDS}",
}


def ways_to_write(amount):
    """An amount as a fraction, a mixed number and dollars and cents."""
    whole, rest = divmod(amount, 1)
    yield str(amount)
    if rest:
        top, bottom = f"{amount.numerator:,}", amount.denominator
        yield f"{top}/{bottom}"
        yield f"{top} / {bottom}"
        yield f"{top}\N{FRACTION SLASH}{bottom}"
        yield f"{whole} {rest}"
        yield f"{whole}-{rest}"
        yield f"{whole} and {rest}"
        yield f"{whole} and {rest.numerator} / {rest.denominator}"
    if rest in ONE_CHARACTER:
        yield f"{whole}{ONE_CHARACTER[rest]}"
        yield f"{whole} {ONE_CHARACTER[rest]}"
        yield f"{whole} and {ONE_CHARACTER[rest]}"
    for cents in {math.floor(amount * 100), math.ceil(amount * 100)}:
        dollars, cents_left = divmod(cents, 100)
        yield f"{dollars}.{cents_left:02d}"
        yield f"${dollars:,}.{cents_left:02d}"
        yield f"{dollars} dollars and {cents_left} cents"
        yield f"{cents:,} cents"


def test_a_planted_answer_is_found_however_it_is_written():
    planted = {
        (example.key, words)
        for example in EXAMPLES.examples
        for answer in example.answers
        if not isinstance(answer.value, bool) and answer.value > 1
        for amount in {answer.value, answer.printed} - {None}
        for words in ways_to_write(amount)
    }
    assert {
        ("A10", "256.50"),
        ("B32b", "1988/3"),
        ("B32b", "1,988 / 3"),
        ("B32b", "662 and 2/3"),
        ("B32b", "662\N{VULGAR FRACTION TWO THIRDS}"),
        ("B41", "805.63"),
        ("B41", "$805.63"),
        ("B41", "805 dollars and 63 cents"),
        ("B41", "80,563 cents"),
    } < planted
    facts = copy.deepcopy(FACTS)
    for key, words in planted:
        item = household(facts, key)
        kept = item.get("circumstances", [])
        item["circumstances"] = [*kept, f"The monthly amount is {words}."]
        assert answers_given_away(facts) == {key}, (key, words)
        item["circumstances"] = kept


@pytest.mark.parametrize(
    ("words", "amounts"),
    [
        ("A friend gives p1 $.50 a month.", ["1/2"]),
        ("It costs .5 or 0.50.", ["1/2", "1/2"]),
        ("It costs 50 cents or 50\N{CENT SIGN}.", ["1/2", "1/2"]),
        ("It costs 5 dollars and 50 cents.", ["11/2"]),
        ("It costs $1,250.50, or $ 1,250.", ["2501/2", "1250"]),
        ("It changed by -$50, $-50 or \N{MINUS SIGN}50.", ["-50"] * 3),
        ("It changed by +50 (then 1,234,567).", ["50", "1234567"]),
        ("It costs 1,988 / 3 or $662 and 2/3.", ["1988/3", "1988/3"]),
        ("It costs 12\N{VULGAR FRACTION ONE HALF}.", ["25/2"]),
        ("p1 signed Form I-134 in 2024, as household-016 did.", ["2024"]),
    ],
)
def test_an_amount_in_figures_is_read_whole(words, amounts):
    assert [amount for amount, _ in figures(words)] == [
        Fraction(amount) for amount in amounts
    ]


@pytest.mark.parametrize(
    "words",
    [
        "US$50",
        "50USD",
        "1,25",
        "1,2500",
        "1.2.3",
        "10-20",
        "1e3",
        "2 thousand",
        "5/0",
        "p12",
        "Form I-135",
        "3\N{SUPERSCRIPT TWO}",
        "\N{ARABIC-INDIC DIGIT FIVE}",
        "\N{ROMAN NUMERAL FIVE}",
    ],
)
def test_a_digit_that_cant_be_placed_is_an_error(words):
    with pytest.raises(ValueError, match="is part of no amount"):
        figures(f"A friend gives p1 {words} a month.")


# Words that more than one household uses.
NOTHING_MORE = (
    "p1 owns nothing else of value beyond the home and everyday household "
    "goods."
)
NO_OTHER_AID = (
    "Nobody in the home receives any other payment based on need.",
    "Only the people listed as applying might receive SSI.",
)
CLEARED = (
    "p1 has never served in the armed forces, nor has any spouse or parent.",
    "p1 wasn't receiving SSI in August 1996.",
)
NO_AIDED_QUARTER = (
    "p1 earned no work quarter while receiving a federal benefit based on "
    "need."
)
RESIDENT_SINCE_1990 = "Lawful permanent resident since 1990"
PROTECTED = "Temporary protected status since 2015, and no other status"
SPONSORED = (
    "p2 sponsors one noncitizen, who isn't listed here or related to anyone "
    "listed.",
    "p2 signed the older affidavit of support, Form I-134, as a condition "
    "of that person's admission.",
    "p2 never signed the newer one, Form I-864.",
    "That person has no other sponsor.",
    "The sponsored person was admitted for permanent residence in March "
    "2024 and first claimed SSI after that.",
    "The person is 70, isn't blind or disabled, and has never been a "
    "refugee or been granted asylum.",
    "The person's late husband, a US soldier, died on active duty after ten "
    "years of marriage, and she hasn't remarried.",
    "The sponsored person lives elsewhere, receives SSI and has no other "
    "income.",
)
NOT_THEIRS = "p1 neither owns nor rents it."
WITH_A_SISTER = (
    "p1 lives in the home of a sister, who owns it and isn't listed here.",
    NOT_THEIRS,
    "The sister gives p1 housing and every meal, and p1 pays nothing.",
)
WITH_FRIENDS = (
    "p1 lives with two friends, who aren't listed here, in a home that one "
    "of them owns.",
    NOT_THEIRS,
    "The household's housing costs are 900 a month.",
)
FRIENDS_GIVE_MEALS = (
    "The friends buy all the food and provide every meal p1 eats.",
    "The friend who owns the home has confirmed these amounts to SSA.",
)
SPOUSE_AT_HOME = (
    "p1 and p2 own a home.",
    "p2 lives there alone while p1 is away, pays all the housing costs and "
    "buys all the food.",
)
SON_PAYS_SPOUSES_RENT = (
    "p1 and p2 rent the home at the market rent from someone who isn't a "
    "relative.",
    "p2 lives there alone while p1 is away, pays the other housing costs "
    "and buys all the food.",
    "A son who lives elsewhere pays all the rent of 900 a month.",
)
MARKET_RENT = (
    "The people listed rent the home at the market rent from someone who "
    "isn't a relative.",
    "Nobody else lives there.",
    "They buy all their own food.",
)
SON_PAYS_RENT = (
    *MARKET_RENT,
    "Their son, who lives elsewhere, pays all the rent of 900 a month.",
    "They pay the other housing costs.",
)
RENTS_ALONE = (
    "p1 rents a home alone at the market rent from someone who isn't a "
    "relative, pays all the housing costs and buys all the food.",
)
SEPARATED = "p1 is married but separated in the spring of the year before."
APART_FOR_GOOD = "They don't intend to live together again."
WITHHELD = (
    "Social Security withholds 20 of p1's benefit each month to recover an "
    "old overpayment, and pays the other 180."
)
FED_BY_NEIGHBOUR = (
    "p1 owns a home, lives there alone and pays all the housing costs.",
    "A neighbour gives p1 all the food p1 eats.",
)
LODGER = (
    "p1 owns the home and lets one room to a lodger, who isn't a relative "
    "or listed here and buys their own food.",
    "p1 pays all the housing costs and buys all p1's food.",
)
NO_OTHER_EXPENSE = "There is no other expense."
JOINT_ACCOUNT = (
    "p1 and p1's brother, who lives elsewhere, both own a bank account "
    "holding 3000 at the start of every month.",
    "Either may withdraw all of it.",
    "Nobody has shown whose money it is.",
)
FORMER_HOME = "p1 gave up the former home on entering the facility."
LOSS = (
    "p1 is also self-employed.",
    "The business makes a net loss of 1200 for the year, spread evenly over "
    "the months.",
)
NO_REGULAR_PAYMENTS = "It offers no regular payments."
IN_CALIFORNIA = (
    "p1 lives in California all year, on their own and with cooking "
    "facilities.",
    "p1 isn't in a prison or other public institution.",
)
SUPPLEMENT = (
    "california_aged_supplement is the full monthly supplement for an aged "
    "person living this way."
)
# Every word that a household adds to the defaults, sentence by sentence. The
# words on timing and on stays in a facility have tables of their own below.
OWN_WORDS = {
    "A1": {
        "circumstances": (
            "p1 is self-employed.",
            "Net earnings from self-employment, as defined for Social "
            "Security tax, are 2400 for the year, the same in every month.",
        ),
    },
    "A2a": {
        "circumstances": (
            WITHHELD,
            "p1 wasn't on SSI when the overpayment arose.",
        ),
    },
    "A2b": {
        "circumstances": (
            WITHHELD,
            "p1 was on SSI when the overpayment arose, and SSI counted the "
            "overpaid amount as income then.",
        ),
    },
    "A5": {
        "home": (
            "p1 rents a home alone at the market rent of 700 from someone "
            "who isn't a relative.",
            "A relative who lives elsewhere pays all the rent.",
            "p1 pays the other housing costs and buys all the food.",
        ),
    },
    "A6": {
        "home": (
            "p1 lives in the home of a cousin, who owns it and isn't listed "
            "here.",
            NOT_THEIRS,
            "The cousin gives p1 housing and every meal, and p1 pays nothing.",
        ),
    },
    "A8a": {
        "circumstances": (
            SEPARATED,
            "The spouse lives in another home, has Social Security of 250 a "
            "month and claims SSI separately.",
        ),
        "home": RENTS_ALONE,
    },
    "A8b": {
        "circumstances": (
            SEPARATED,
            "The spouse lives in another home, has Social Security of 500 a "
            "month and claims SSI separately.",
        ),
        "home": RENTS_ALONE,
    },
    "A9": {
        "circumstances": (
            "p1 is a man and p2 is a woman.",
            "They aren't legally married.",
            "They aren't related.",
            "They live together and present themselves to their community "
            "as married.",
        ),
    },
    "A10": {
        "circumstances": (
            "p1's spouse died in the spring of the year before.",
        ),
    },
    "A12": {
        "home": ("p1 gave up the former home on entering the nursing home.",),
    },
    "A14": {
        "home": SPOUSE_AT_HOME,
    },
    "A15": {
        "home": (
            "p1 rents a home alone from p1's child, who lives elsewhere.",
            "The rent is 280 a month and the market rent is 410.",
            "The child charges less because they are family.",
            "p1 pays all the other housing costs and buys all the food.",
        ),
    },
    "B7": {
        "circumstances": LOSS,
    },
    "B8": {
        "circumstances": LOSS,
    },
    "B15": {
        "home": (
            "p1 and p2 live in the home of a cousin, who owns it and isn't "
            "listed here.",
            "They neither own nor rent it.",
            "The cousin gives both of them housing and every meal, and they "
            "pay nothing.",
        ),
    },
    "B16": {
        "home": SON_PAYS_RENT,
    },
    "B17": {
        "home": (
            *MARKET_RENT,
            "Their son, who lives elsewhere, pays all the rent of 200 a "
            "month, and they have shown SSA the rent receipts.",
            "They pay the other housing costs.",
        ),
    },
    "B18": {
        "home": (
            "p1 and p2 own a home, keep it while they are away, and pay its "
            "costs.",
            "Nobody else lives there.",
        ),
    },
    "B19": {
        "home": (
            "p2 lives in the home of p2's sister, who owns it and isn't "
            "listed here, as p1 did before the nursing home.",
            "Neither p1 nor p2 owns or rents it.",
            "The sister gives p2 housing and every meal, and p2 pays nothing.",
        ),
    },
    "B20": {
        "home": SON_PAYS_SPOUSES_RENT,
    },
    "B21": {
        "home": WITH_A_SISTER,
    },
    "B22": {
        "home": (
            "p1 lives in the home of a sister, who owns it and isn't listed "
            "here.",
            NOT_THEIRS,
            "The sister gives p1 housing, worth 600 a month as p1's share "
            "of the costs, and some meals.",
            "p1 pays nothing for housing but buys the other meals.",
        ),
    },
    "B23": {
        "home": (
            "p1 owns a home and lives there alone.",
            "A daughter who lives elsewhere pays the heating bills of 200 a "
            "month, and p1 has shown SSA the bills.",
            "p1 pays the other housing costs and buys all the food.",
        ),
    },
    "B24": {
        "home": FED_BY_NEIGHBOUR,
    },
    "B25": {
        "home": (
            "p1 rents a home alone from a daughter, who lives elsewhere.",
            "The rent is 352 a month and the market rent is 700.",
            "p1 pays the rent, all the other housing costs and all the food.",
        ),
    },
    "B26": {
        "home": (FORMER_HOME,),
    },
    "B27": {
        "home": (FORMER_HOME,),
    },
    "B28a": {
        "circumstances": (
            *CLEARED,
            NO_AIDED_QUARTER,
        ),
        "p1 immigration": (RESIDENT_SINCE_1990,),
    },
    "B28b": {
        "circumstances": (
            *CLEARED,
            NO_AIDED_QUARTER,
            "p1 has no quarters from a spouse's or parent's work.",
        ),
        "p1 immigration": (RESIDENT_SINCE_1990,),
    },
    "B28c": {
        "circumstances": (
            *CLEARED,
            NO_AIDED_QUARTER,
        ),
        "p1 immigration": ("Entered as a lawful permanent resident in 2010",),
    },
    "B29": {
        "circumstances": (
            "p1 and p2 are friends.",
            "They have never been a couple or presented themselves as one.",
        ),
        "home": (
            "p1 and p2 own the home together and split all housing costs "
            "equally.",
            "Each buys their own food.",
            "Nobody else lives there.",
        ),
    },
    "B30": {
        "circumstances": (
            "The lodger pays rent of 500 a month.",
            "For the rented room, p1 pays mortgage interest of 200 a month "
            "and claims depreciation of 100 a month on the tax return.",
            NO_OTHER_EXPENSE,
        ),
        "home": LODGER,
    },
    "B31a": {
        "home": (
            *WITH_FRIENDS,
            "p1 pays 300 a month toward them, and the friends pay the rest.",
            *FRIENDS_GIVE_MEALS,
        ),
    },
    "B31b": {
        "home": (
            *WITH_FRIENDS,
            "p1 pays 200 a month toward them, and the friends pay the rest.",
            *FRIENDS_GIVE_MEALS,
        ),
    },
    "B32a": {
        "home": WITH_A_SISTER,
        "public_assistance": (
            "p1 and the sister both receive SNAP.",
            *NO_OTHER_AID,
        ),
    },
    "B32b": {
        "home": WITH_A_SISTER,
    },
    "B33": {
        "home": (
            "p1 owns the home.",
            "A son, who isn't listed here, lives there too.",
            "The son pays all the housing costs of 900 a month and provides "
            "every meal.",
            "p1 pays nothing.",
        ),
    },
    "B34a": {
        "property": (
            *JOINT_ACCOUNT,
            "The brother neither receives nor claims SSI.",
            NOTHING_MORE,
        ),
    },
    "B34b": {
        "property": (
            *JOINT_ACCOUNT,
            "The brother also claims SSI.",
            NOTHING_MORE,
        ),
    },
    "B35": {
        "circumstances": (
            "In March p1 receives a federal income tax refund of 300.",
            "All of it comes from the earned income tax credit, for wages "
            "from a job p1 had the year before.",
            "p1 stopped work in June of that year and hasn't worked since.",
            "A public child placement agency pays p1 600 a month for "
            "fostering the child, whom it placed there three years before.",
            "The Department of Housing and Urban Development pays 400 a "
            "month of the rent under the United States Housing Act of 1937.",
            "p1 spends all of this money in the month it arrives.",
        ),
        "home": (
            "p1 rents a home from a private landlord.",
            "The only other person there is a foster child of 8, who isn't "
            "listed here and doesn't claim SSI.",
            "p1 pays the rent that the housing subsidy doesn't cover, all "
            "other housing costs and all the food.",
        ),
        "public_assistance": (
            "The housing subsidy described in this row is the only help "
            "based on need that anyone in the home receives.",
        ),
    },
    "B36": {
        "property": (
            "p1 owns the home, worth 400000, and one car, worth 30000 and "
            "used for daily transport.",
            "p1 owns nothing else of value beyond everyday household goods "
            "and the balance listed.",
        ),
    },
    "B37": {
        "home": SPOUSE_AT_HOME,
    },
    "B38": {
        "circumstances": (
            *CLEARED,
            "p1 isn't a citizen of Cuba or Haiti.",
        ),
        "p1 immigration": (PROTECTED,),
    },
    "B39": {
        "circumstances": (
            "A daughter who lives elsewhere gives p1 200 in cash every month.",
            "p1 may spend it on anything.",
        ),
    },
    "B40": {
        "circumstances": (
            "Social Security withholds 200 of p1's benefit each month for "
            "Medicare premiums, and pays the other 700.",
        ),
    },
    "B41": {
        "circumstances": (
            "p1 is self-employed.",
            "The business makes a net profit of 6000 for the year after its "
            "expenses, the same in every month.",
            "p1 files the tax return that is due and pays Social Security "
            "tax on the profit.",
            "The 6000 hasn't been reduced for that tax.",
        ),
    },
    "B42": {
        "circumstances": (
            "A brother who lives elsewhere pays a lawn service 60 a month "
            "to mow p1's lawn.",
            "He pays the service directly.",
        ),
    },
    "B43": {
        "circumstances": (
            "p1 borrows 800 a month from a bank against the home, under a "
            "loan that must be repaid, and spends it in the month it "
            "arrives.",
        ),
    },
    "B44a": {
        "circumstances": (
            "p1 is married.",
            "The spouse still lives in the couple's home, has no income, "
            "and has a bank account of 1900.",
            APART_FOR_GOOD,
        ),
        "home": (
            "p1 moved out of the couple's home for good and pays nothing "
            "toward it.",
        ),
    },
    "B44b": {
        "circumstances": (
            "p1 is married.",
            "In the summer of the year before, the spouse moved for good to "
            "a nursing home, where Medicaid pays most of the cost, and has "
            "no income and a bank account of 1900.",
            APART_FOR_GOOD,
        ),
    },
    "C2": {
        "circumstances": (
            "The lodger pays rent of 50 a month.",
            "For the rented room, p1 pays mortgage interest of 150 a month.",
            NO_OTHER_EXPENSE,
        ),
        "home": LODGER,
    },
    "C3": {
        "circumstances": (
            "p1 served in the armed forces and has no dependants.",
        ),
        "public_assistance": (
            "p1 receives a veterans pension of 300 a month from the "
            "Department of Veterans Affairs.",
            "It is based on need and paid for by the federal government.",
            *NO_OTHER_AID,
        ),
    },
    "C5a": {
        "circumstances": CLEARED,
        "p1 immigration": (
            "Admitted as a refugee in January 2018, and still a refugee",
        ),
    },
    "C5b": {
        "circumstances": CLEARED,
        "p1 immigration": (
            "Admitted as a refugee in January 2023, and still a refugee",
        ),
    },
    "C6": {
        "property": (
            "p1 owns an individual retirement account, which p1 can cash at "
            "any time without a penalty.",
            NO_REGULAR_PAYMENTS,
            "It held 1900 until January.",
            "From January, p1 withdraws 100 every month and spends it that "
            "month.",
            NOTHING_MORE,
        ),
    },
    "C7": {
        "home": SON_PAYS_RENT,
    },
    "C8": {
        "circumstances": ("p1 gets no state supplement.",),
    },
    "C9": {
        "home": (
            *FED_BY_NEIGHBOUR,
            "The food would cost 400 a month.",
        ),
    },
    "C10": {
        "home": SPOUSE_AT_HOME,
    },
    "C11": {
        "circumstances": (
            *CLEARED,
            "p1 is a citizen of Brazil and of no other country, and was "
            "paroled in to see a sick relative.",
        ),
        "p1 immigration": (
            "Paroled into the United States in March 2025 for two years, "
            "and no other status",
        ),
    },
    "C12": {
        "circumstances": CLEARED,
        "p1 immigration": (
            "Conditional entrant since 1979, and no other status",
        ),
    },
    "C13": {
        "home": SON_PAYS_SPOUSES_RENT,
    },
    "D4": {
        "circumstances": SPONSORED,
    },
    "D7": {
        "circumstances": SPONSORED,
    },
    "D18": {
        "public_assistance": (
            "p2 receives a veterans pension of 850 a month from the "
            "Department of Veterans Affairs, based on need.",
            "The pension includes no amount for p1.",
            *NO_OTHER_AID,
        ),
    },
    "D19": {
        "property": (
            "p1 and p2 own a joint bank account of 1000 at the start of "
            "every month and two burial plots worth 500 each, meant for "
            "themselves.",
            "p2's employer runs a pension fund that holds 5000 for p2, who "
            "can withdraw it at any time.",
            "They own nothing else of value beyond the home and everyday "
            "household goods.",
        ),
    },
    "D22": {
        "circumstances": (
            "p1 attends college full time.",
            "Classes stop from June to August, and p1 goes back in September.",
            "p1 earns 2540 a month in June, July and August, 1270 a month "
            "in September and October, and nothing in the other months.",
            "p1 is paid each month's wages in that month and can't get at "
            "them sooner.",
            "student_month and student_year are the monthly and yearly "
            "amounts that SSA published for students for this year.",
        ),
        "home": (
            "p1 lives with grandparents, who aren't listed here.",
            "p1 pays an equal share of all housing and food costs.",
            "p1's parents live elsewhere.",
        ),
    },
    "E7a": {
        "public_assistance": (
            "p1 and p2 receive SNAP together, as one SNAP household, and "
            "p2's pension was counted in setting the amount.",
            *NO_OTHER_AID,
        ),
    },
    "E17": {
        "circumstances": (
            "p2 has never served in the armed forces, nor has p1 or any "
            "parent of p2.",
            "p2 wasn't receiving SSI in August 1996.",
            "p2 isn't a citizen of Cuba or Haiti.",
        ),
        "p2 immigration": (PROTECTED,),
    },
    "E18": {
        "property": (
            "p1 owns an individual retirement account holding 50000, which "
            "p1 can cash at any time without a penalty.",
            NO_REGULAR_PAYMENTS,
            NOTHING_MORE,
        ),
    },
    "E19": {
        "circumstances": (
            "p1 is still employed there, on unpaid leave all year.",
        ),
        "property": (
            "p1 has 5000 in a retirement fund at work.",
            "p1 could get at it only by leaving the job, and it offers no "
            "regular payments.",
            NOTHING_MORE,
        ),
    },
    "F1": {
        "circumstances": (SUPPLEMENT,),
        "residence": IN_CALIFORNIA,
    },
    "F2": {
        "circumstances": (SUPPLEMENT,),
        "residence": IN_CALIFORNIA,
    },
    "F8": {
        "circumstances": (
            "The disability keeps p1 from driving and from using public "
            "transport.",
            "Each month p1 pays 100 in money, from wages earned and paid in "
            "that month, for that month's taxi rides to and from work.",
            "p1 needs the rides to work, and they cost the ordinary local "
            "fare.",
            "No other source pays or could repay any of it.",
            "p1 isn't blind.",
        ),
    },
    "F11": {
        "circumstances": (
            "Suppose that p1's immigration status allows SSI, and that SSA "
            "counts the sponsor's income under its older sponsor rules, "
            "with no exception.",
            "p1's sponsor is p1's child, who lives elsewhere with a spouse.",
            "The sponsor has 1919.50 a month.",
            "The spouse has no income and isn't a sponsor, and the sponsor "
            "may claim the spouse as a dependent for federal income tax.",
            "Nobody else depends on them, and they give p1 nothing.",
        ),
        "p1 immigration": (
            "Lawful permanent resident with a sponsor.",
            "See the row's premise.",
        ),
    },
    "F13": {
        "home": ("p1 has no home outside the prison.",),
        "residence": ("p1 is in a state prison all year.",),
    },
    "F16": {
        "residence": (
            "p1 lives in Puerto Rico all year, and has never lived elsewhere.",
            "p1 isn't in a prison or other public institution.",
        ),
    },
    "F17": {
        "property": (
            "p1 owns two cars.",
            "One is used for daily transport.",
            "The other could be sold for 2500, with nothing owed on it, and "
            "p1 doesn't need it.",
            NOTHING_MORE,
        ),
    },
    "F23": {
        "circumstances": (
            "p1 earns wages of 4000 a month from January to June and "
            "nothing from July to December.",
            "p1 is paid each month's wages in that month, can't get at them "
            "sooner, and spends them in that month.",
        ),
    },
    "F30": {
        "circumstances": (
            "In July, long before anything is due, the friend repays the "
            "500 that p1 had lent, with 50 in interest.",
            "In August the same friend gives p1 football tickets that p1 "
            "could sell for 100.",
            "The friend gives or pays p1 nothing else in the year, and p1 "
            "couldn't have expected either receipt.",
        ),
        "property": (
            "Until July a friend owed p1 500 under a loan agreement.",
            "They made it when p1 lent the money.",
            "It legally binds the friend to repay the 500 with interest, as "
            "both of them acknowledge, and p1 could have sold it to someone "
            "else.",
            "The friend was to repay from wages on a set schedule that the "
            "friend could afford, with nothing due before the next year.",
            "Nobody owns anything else of value beyond the home and "
            "everyday household goods.",
        ),
    },
    "F31": {
        "public_assistance": (
            "p1 receives 200 a month from a state program that is based on "
            "need and paid for wholly by the state.",
            "It isn't a supplement to SSI.",
            *NO_OTHER_AID,
        ),
    },
    "F32": {
        "circumstances": (
            *CLEARED,
            NO_AIDED_QUARTER,
        ),
        "p1 immigration": (
            "Lawful permanent resident since January 2023.",
            "Lived and worked here on temporary work visas from 2005 until "
            "then.",
        ),
    },
    "F33": {
        "circumstances": CLEARED,
        "p1 immigration": (
            "Admitted as a refugee in January 2023.",
            "Lawful permanent resident since January 2025.",
        ),
    },
}


def sentences(text):
    """The sentences of a text whose full stops all end one."""
    return re.split(r"(?<=\.)\s+", text)


# Every field that holds words, but for the two with tables of their own.
WORDED = {
    name
    for part in FACTS["defaults"].values()
    for name, value in part.items()
    if isinstance(value, str)
} - {"timing", "medical_facility"} | {"circumstances"}


def own_words(item):
    """The words that a household adds to the defaults, by field."""
    found = {}
    for holder in (item, *item["people"]):
        who = f"{holder['person']} " if "person" in holder else ""
        for name in WORDED:
            if name in holder:
                words = holder[name]
                found[who + name] = tuple(
                    sentence
                    for text in ([words] if isinstance(words, str) else words)
                    for sentence in sentences(text)
                )
    return found


def rows_worded_otherwise(facts):
    """Rows whose own words aren't, from end to end, the ones above."""
    raw = {item["id"]: item for item in facts["households"]}
    return {
        key
        for key, row in ROW.items()
        if own_words(raw[row["id"]]) != OWN_WORDS.get(key, {})
    }


def test_every_row_says_what_its_answer_rests_on():
    assert not rows_worded_otherwise(FACTS)
    assert OWN_WORDS.keys() <= ROW.keys()


@pytest.mark.parametrize(
    ("key", "old", "new"),
    [
        ("A9", "together and present", "together and do not present"),
        ("A9", "as married", "as roommates"),
        ("A9", "p2 is a woman", "p2 is a man"),
        ("B31a", "pays 300 a month", "pays 285 a month"),
        ("D22", "in that month and", "a month later and"),
        ("F8", "could repay any of it", "could repay any of it but Medicaid"),
        ("F11", "may claim the spouse", "can't claim the spouse"),
        ("F23", "in that month, can't", "a month later, can't"),
        ("F30", "p1 could have sold", "p1 couldn't have sold"),
        # The first words of each fact stay as they are in these.
        ("B27", "p1 gave up", "The nursing home denies that p1 gave up"),
        ("B29", "They have never been", "Few believe they have never been"),
        ("B39", "p1 may spend", "The daughter doubts that p1 may spend"),
        ("C11", "of Brazil and of no", "of Brazil and, p1 says, of no"),
        ("C12", "since 1979, and", "since 1979, it is claimed, and"),
        ("D18", "The pension includes", "p2 denies that the pension includes"),
        ("F13", "prison all year", "prison all year, except in May"),
        # No figure changes in these.
        ("B41", "The 6000 hasn't been", "The 6000 has already been"),
        ("B16", "They pay the other", "The son pays the other"),
        ("B34a", "p1 owns nothing else", "p1 owns something else"),
        ("B44a", "has no income", "has an income"),
        ("C6", "It offers no regular", "It offers regular"),
        ("E18", "It offers no regular", "It offers regular"),
        # Nor in these, which add a sentence.
        ("B24", "all the food p1 eats.", "all the food p1 eats. Not in May."),
        ("B40", "the other 700.", "the other 700. A friend gives p1 fifty."),
    ],
)
def test_a_changed_fact_is_noticed(key, old, new):
    facts = copy.deepcopy(FACTS)
    text = json.dumps(household(facts, key))
    assert text.count(old) == 1
    household(facts, key).update(json.loads(text.replace(old, new)))
    assert rows_worded_otherwise(facts) == {key}


def test_words_added_to_a_row_with_none_are_noticed():
    for field in ("circumstances", "home", "other_income_and_help"):
        facts = copy.deepcopy(FACTS)
        household(facts, "B1")[field] = "A friend pays the rent."
        assert rows_worded_otherwise(facts) == {"B1"}


def test_a_sentence_denied_left_out_or_added_is_noticed_in_every_row():
    changed = 0
    facts = copy.deepcopy(FACTS)
    for key in OWN_WORDS:
        item = household(facts, key)
        for holder in (item, *item["people"]):
            for name in WORDED:
                if name not in holder:
                    continue
                kept = holder[name]
                said = sentences(
                    kept if isinstance(kept, str) else " ".join(kept)
                )
                for n, fact in enumerate(said):
                    before, after = said[:n], said[n + 1 :]
                    for new in (
                        [f"It isn't true that {fact}"],
                        [],
                        [fact, "That isn't so."],
                    ):
                        holder[name] = " ".join([*before, *new, *after])
                        assert rows_worded_otherwise(facts) == {key}, fact
                    changed += 1
                holder[name] = kept
    assert changed == sum(
        len(said) for words in OWN_WORDS.values() for said in words.values()
    )


# Who has which facts and amounts in every household of two or more. If two
# people traded some in both files, a recorded answer could belong to the wrong
# person. Each stay follows below, and each household's own words stand above.
PEOPLE = {
    "A4": "p1 70, social_security 320; p2 70, social_security 151",
    "A7": "p1 70, pension 225; p2 70",
    "A9": "p1 70, social_security 400; p2 70",
    "A11": "p1 70, social_security 400; p2 70, pension 200",
    "A13": "p1 70, social_security 400; p2 70, social_security 200",
    "A14": "p1 70, social_security 400; p2 70, social_security 200",
    "B11": "p1 70; p2 70",
    "B12": "p1 70, social_security 500; p2 70, social_security 300",
    "B13": "p1 70, wages 285; p2 70, wages 285",
    "B14a": "p1 70, bank_account 1500; p2 70, bank_account 1500",
    "B14b": "p1 70, bank_account 1500; p2 70, bank_account 1501",
    "B15": "p1 70, pension 120; p2 70",
    "B16": "p1 70, pension 120; p2 70",
    "B17": "p1 70, pension 120; p2 70",
    "B18": "p1 70, pension 50; p2 70",
    "B19": "p1 70; p2 70",
    "B20": "p1 70; p2 70, pension 120",
    "B29": "p1 70, social_security 500; p2 70",
    "B37": "p1 70, social_security 1510; p2 70",
    "C7": "p1 70; p2 70",
    "C10": "p1 70, social_security 1600; p2 70",
    "C13": "p1 70, social_security 1300; p2 70",
    "D1": (
        "p1 70; p2 60, not applying, pension 252; p3 10, child, not applying"
    ),
    "D2": (
        "p1 50, disabled; p2 60, not applying, wages 401, pension 252; "
        "p3 10, child, not applying"
    ),
    "D3": "p1 50, disabled, pension 100; p2 60, not applying, wages 201",
    "D4": "p1 50, disabled, pension 100; p2 60, not applying, wages 405",
    "D5": (
        "p1 10, child, disabled; p2 40, not applying, pension 365; "
        "p3 42, not applying, wages 1165; p4 12, child, not applying"
    ),
    "D6": (
        "p1 10, child, disabled; p2 40, not applying, pension 542; "
        "p3 8, child, disabled"
    ),
    "D7": (
        "p1 10, child, disabled; p2 40, not applying, pension 924; "
        "p3 8, child, disabled"
    ),
    "D8": (
        "p1 10, child, disabled; p2 40, not applying, pension 350; "
        "p3 42, not applying, wages 1525; p4 12, child, not applying; "
        "p5 8, child, not applying"
    ),
    "D9": (
        "p1 45, blind; p2 45, not applying, wages 605; p3 10, child, disabled"
    ),
    "D10": (
        "p1 45, disabled; p2 45, not applying, wages 1065; "
        "p3 10, child, disabled"
    ),
    "D18": "p1 70; p2 60, not applying",
    "D19": "p1 50, disabled; p2 60, not applying",
    "E7a": "p1 70; p2 60, not applying, pension 1500",
    "E7b": "p1 70; p2 60, not applying, pension 1500",
    "E17": "p1 70, social_security 500; p2 70, 0 work quarters",
    "E26": "p1 70, social_security 500; p2 50, disabled",
}


def in_short(person):
    """One person's facts and amounts, such as "p1 45, disabled, wages 65"."""
    said = [f"{person['person']} {person['age']}"]
    if person["parents_in_home"]:
        said.append("child")
    said += [flag for flag in ("blind", "disabled", "student") if person[flag]]
    if not person["applies_for_ssi"]:
        said.append("not applying")
    for amounts in (person["monthly_income"], person["balances"]):
        said += [f"{kind} {amount}" for kind, amount in amounts.items()]
    if person["work_quarters"] is not None:
        said.append(f"{person['work_quarters']} work quarters")
    return ", ".join(said)


def test_who_has_what_in_every_household_of_two_or_more():
    assert PEOPLE == {
        example.key: "; ".join(map(in_short, example.facts["people"]))
        for example in EXAMPLES.examples
        if len(example.facts["people"]) > 1
    }


IN_CARE = (
    "In a nursing home since the summer before, for every whole month of the "
    "year. Medicaid pays 80 percent of the cost of care. "
)
STAYING = IN_CARE + "The person doesn't expect to leave."
RETURNING = (
    IN_CARE + "The stay is meant to end, and the person intends to return to "
    "the shared home. SSA had no word, from a doctor or anyone else, that the "
    "stay was likely to last three months or less. The person had no earnings "
    "in the year before the stay or during it."
)
# Each stay in a facility, person by person. A stay that is meant to end is
# temporary (20 CFR 416.1149(c)(1)(i)) only if it brought no full benefits
# under 416.212. Those need earnings, or a doctor's word that the stay will be
# short. 42 U.S.C. 1382(e)(1)(J) lets a data match stand in for that word. The
# other stays are for good, or Medicaid pays only half.
STAYS = {
    "A12": {"p1": STAYING},
    "A14": {"p1": RETURNING},
    "B18": {"p1": RETURNING, "p2": RETURNING},
    "B19": {"p1": RETURNING},
    "B20": {"p1": RETURNING},
    "B26": {"p1": STAYING},
    "B27": {
        "p1": (
            "In a private nursing home since the summer before, for every "
            "whole month of the year. Medicaid pays exactly 50 percent of the "
            "cost of care. A charity pays the nursing home the other 50 "
            "percent."
        )
    },
    "B37": {"p1": RETURNING},
    "B44a": {"p1": STAYING},
    "C10": {"p1": RETURNING},
    "C13": {"p1": RETURNING},
}


def stays_in(facts):
    """Each person's stay, by household."""
    stays = {}
    for key in ROW:
        for person in household(facts, key)["people"]:
            if "medical_facility" in person:
                stays.setdefault(key, {})[person["person"]] = person[
                    "medical_facility"
                ]
    return stays


def test_each_stay_says_who_pays_and_how_long_it_lasts():
    assert stays_in(FACTS) == STAYS


def test_a_stay_moved_to_the_other_spouse_is_noticed():
    moved = set()
    for key, stays in STAYS.items():
        facts = copy.deepcopy(FACTS)
        people = household(facts, key)["people"]
        if len(people) == 2 and len(stays) == 1:
            p1, p2 = people
            p2["medical_facility"] = p1.pop("medical_facility")
            assert stays_in(facts) == STAYS | {key: {"p2": stays["p1"]}}
            moved.add(key)
    assert moved == {"A14", "B19", "B20", "B37", "C10", "C13"}


NO_WORD = (
    " SSA had no word, from a doctor or anyone else, that the stay was likely "
    "to last three months or less."
)
NO_EARNINGS = (
    " The person had no earnings in the year before the stay or during it."
)


@pytest.mark.parametrize(
    "key", [key for key in STAYS if RETURNING in STAYS[key].values()]
)
@pytest.mark.parametrize(
    ("old", "new"),
    [
        (NO_WORD, ""),
        (NO_EARNINGS, ""),
        (NO_WORD + NO_EARNINGS, ""),
        ("SSA had no word,", "SSA had word,"),
        (" or anyone else", ""),
        ("three months or less", "more than three months"),
        ("had no earnings", "had earnings"),
        (" or during it", ""),
    ],
)
def test_a_stay_that_may_have_brought_full_benefits_is_noticed(key, old, new):
    """In B18, that is so when only one of the two spouses has the words."""
    for name, stay in STAYS[key].items():
        assert stay.count(old) == 1
        changed = stay.replace(old, new)
        facts = copy.deepcopy(FACTS)
        for person in household(facts, key)["people"]:
            if person["person"] == name:
                person["medical_facility"] = changed
        assert stays_in(facts) == STAYS | {key: STAYS[key] | {name: changed}}


TEMPORARY_STAY = {"20 CFR 416.1149(c)(1)(i)", "20 CFR 416.212"}
# What the two would get if the stay weren't temporary and so ended the
# couple. The other stays that are meant to end give the same answers then.
IF_NOT_A_COUPLE = {
    "B18": ("0", "30"),
    "C10": ("0", "994"),
    "C13": ("0", "1988/3"),
}


def rows_silent_on_the_stay(answers):
    """Rows that turn on a temporary stay without the law or a note on it."""
    silent = set()
    for key, (away, other) in IF_NOT_A_COUPLE.items():
        row = answer(answers, key)
        said = f"If they weren't a couple, p1 would get {away} and p2 would "
        if (
            not TEMPORARY_STAY <= set(row["clauses"])
            or f"{said}get {other}." not in row["note"]
        ):
            silent.add(key)
    return silent


def test_each_answer_that_turns_on_a_temporary_stay_says_so():
    assert not rows_silent_on_the_stay(ANSWERS)
    for key in STAYS:
        cited = " ".join(ROW[key]["clauses"])
        assert ("416.212" in cited) == (key in IF_NOT_A_COUPLE)
        if RETURNING in STAYS[key].values():
            assert "20 CFR 416.1149(c)(1)(i)" in cited
    for key, others in IF_NOT_A_COUPLE.items():
        assert [item["value"] for item in ROW[key]["answers"]] != list(others)


@pytest.mark.parametrize("key", IF_NOT_A_COUPLE)
def test_a_row_silent_on_its_temporary_stay_is_noticed(key):
    for rule in TEMPORARY_STAY:
        answers = copy.deepcopy(ANSWERS)
        answer(answers, key)["clauses"].remove(rule)
        assert rows_silent_on_the_stay(answers) == {key}
    answers = copy.deepcopy(ANSWERS)
    row = answer(answers, key)
    row["note"] = row["note"].replace("If they weren't", "If they were")
    assert rows_silent_on_the_stay(answers) == {key}


# How the year began, word for word. January and February are paid on the
# income of the two months before. Self-employment is spread over its
# taxable year. Housing costs are averaged over twelve months, so an average
# that ends in the November before can reach back to the December of the year
# before that. Two whole years cover every average that a payment uses.
NOBODY_NEW = (
    "p1 had applied well before then, so no month is a first month. "
    "Nobody was self-employed in the year or in the taxable year before. "
    "Housing costs, and what each person paid toward them, were the same for "
    "the two years before."
)
NOTHING_ELSE = (
    "Nothing else changes in the year, and nothing else was different in the "
    "two months before it. "
)
TIMING = {
    "default": "Nothing changes during the year. In the two months before the "
    "year, everyone's income, help, property, relationships and living "
    "arrangements were the same as in the year. Everyone who applies had "
    "applied well before then, so no month is a first month. Results from "
    "self-employment, the tax returns filed and the tax paid were the same in "
    "the taxable year before. Housing costs, and what each person paid toward "
    "them, were the same for the two years before, unless the row dates a "
    "change then.",
    "B35": "p1 receives one tax refund in the year, as stated. "
    + NOTHING_ELSE
    + NOBODY_NEW,
    "C6": "The retirement account shrinks from January, as stated. "
    + NOTHING_ELSE
    + NOBODY_NEW,
    "D22": "p1's wages change during the year, as stated. Nothing else "
    "changes in the year. p1 had no wages in the two months before it, and "
    "nothing else was different then. " + NOBODY_NEW,
    "F23": "p1's wages start in January and stop halfway through the year, as "
    "stated. Nothing else changes. p1 had no income in the year before and had "
    "applied for SSI well before then. " + NOBODY_NEW.partition("month. ")[2],
    "F30": "p1 has two receipts in the year, as stated. "
    + NOTHING_ELSE
    + NOBODY_NEW,
}


def test_every_row_says_how_things_stood_before_the_year():
    timing = {
        key: RAW_FACTS[row["id"]]["timing"]
        for key, row in ROW.items()
        if "timing" in RAW_FACTS[row["id"]]
    }
    timing["default"] = FACTS["defaults"]["household"]["timing"]
    assert timing == TIMING


# What the facts file says for every row: what each field means, then defaults.
SHARED_WORDS = {
    "about": [
        (
            "Every household here is invented. None describes a real "
            "person, and none comes from a survey or a case file."
        ),
        (
            "Each row asks what federal law gives an invented household. "
            "Its own words, plus the defaults below for every field it "
            "leaves out, are all the facts there are."
        ),
        (
            "A sentence that begins with 'Suppose' states a premise. Take "
            "it as given and work out the amount from there. The file also "
            "takes as given whether a person meets SSI's definitions of "
            "blindness and disability."
        ),
        (
            "The numbers hide the order the rows were written in and the "
            "result each should have, and nothing more. Some rows use the "
            "benefit rates of an earlier year. A reader who knows SSA's "
            "published examples could recognise those rows by their rates. "
            "In this set, seven pairs of rates belong only to rows based on "
            "SSA's examples."
        ),
        "All amounts are dollars, written as strings so that they stay exact.",
    ],
    "fields": {
        "id": (
            "The household's number. It hides the order the rows were "
            "written in and the result each should have."
        ),
        "year": "The calendar year whose rules apply.",
        "individual_rate": (
            "The monthly federal benefit rate for one person. Use it in "
            "every month, in place of the published rate for the year."
        ),
        "couple_rate": (
            "The monthly federal benefit rate for a couple. Use it in every "
            "month, in place of the published rate for the year."
        ),
        "people": (
            "The people whose income, property or claim matters. Others are "
            "described in the row's words."
        ),
        "asked": (
            "Whose figure is wanted, which quantity, and for which months."
        ),
        "timing": (
            "Whether anything changes during the year, and how things stood "
            "before it."
        ),
        "residence": (
            "Where the people live, and whether anyone is in a public "
            "institution."
        ),
        "home": (
            "Who owns or rents the home, who lives there, and who pays for "
            "housing and food."
        ),
        "public_assistance": (
            "Payments based on need that anyone in the home receives."
        ),
        "property": "What the people own beyond the balances listed.",
        "other_income_and_help": (
            "Whether there is income or help that this row doesn't state."
        ),
        "published_amounts": "Other official dollar amounts for the year.",
        "circumstances": "Further facts about this household.",
        "person": "The person's name in this row.",
        "age": "Age in years, the same all year.",
        "applies_for_ssi": "Whether the person claims SSI.",
        "blind": "Whether the person meets SSI's definition of blindness.",
        "disabled": "Whether the person meets SSI's definition of disability.",
        "student": "Whether the person regularly attends school.",
        "couple_with": (
            "The person listed whom this person is married to, or presents "
            "as a spouse, and lives with. Null means neither."
        ),
        "parents_in_home": "The person's parents among the people listed.",
        "immigration": (
            "Citizenship or immigration status, with dates where they "
            "matter."
        ),
        "work_quarters": (
            "Social Security quarters of coverage from the person's own "
            "work, by the start of the year. Null means the row leaves it "
            "out because the person is a citizen or the count can't matter."
        ),
        "medical_facility": (
            "Any stay in a hospital or nursing home, and who pays for it."
        ),
        "monthly_income": (
            "Dollars received in every month of the year, by kind."
        ),
        "balances": (
            "Dollars held at the start of every month, by kind. These are "
            "not monthly income."
        ),
    },
    "quantities": {
        "federal_benefit": (
            "The person's monthly federal SSI payment in dollars, without "
            "any state supplement. Zero if the person isn't eligible."
        ),
        "federal_benefit_by_income_month": (
            "The monthly federal SSI payment worked out from the income of "
            "the months named. Don't assign it a payment date."
        ),
        "federal_and_state_benefit": (
            "The person's monthly federal SSI payment plus the state "
            "supplement that SSA pays with it, in dollars."
        ),
        "within_resource_limit": (
            "Whether the person meets the SSI limit on resources: true or "
            "false."
        ),
        "countable_earned_income": (
            "The person's monthly earned income in dollars after every "
            "exclusion that applies, the general one included."
        ),
        "unearned_income_before_general_exclusion": (
            "Unearned income in dollars over the months named, after every "
            "exclusion that applies except the monthly general one."
        ),
    },
    "kinds": {
        "monthly_income": {
            "social_security": (
                "Social Security benefit before anything is withheld from it"
            ),
            "pension": (
                "Private, union or government pension that isn't based on "
                "need"
            ),
            "wages": "Gross wages",
            "interest": "Interest paid on the balances listed",
        },
        "balances": {
            "bank_account": (
                "Money in a bank account the person owns alone, at the "
                "start of every month"
            ),
        },
    },
    "defaults": {
        "household": {
            "timing": TIMING["default"],
            "residence": (
                "Everyone lives in one of the 50 states all year, and "
                "nobody is in a prison or other public institution."
            ),
            "home": (
                "The people listed live together in a home that one of the "
                "adults listed owns. Nobody else lives there. They pay all "
                "their own housing costs and buy all their own food."
            ),
            "public_assistance": (
                "Nobody in the home receives SNAP, TANF or any other "
                "payment based on need. Only the people listed as applying "
                "might receive SSI."
            ),
            "property": (
                "Nobody owns anything of value beyond any home they are "
                "said to own, everyday household goods and the balances "
                "listed."
            ),
            "other_income_and_help": (
                "Nobody has any income, gift, loan or help beyond what this "
                "row states."
            ),
            "published_amounts": {},
            "circumstances": [],
        },
        "person": {
            "applies_for_ssi": True,
            "blind": False,
            "disabled": False,
            "student": False,
            "couple_with": None,
            "parents_in_home": [],
            "immigration": "US citizen",
            "work_quarters": None,
            "medical_facility": "Not in one at any time in the year.",
            "monthly_income": {},
            "balances": {},
        },
    },
}


def shared_words(facts):
    return {name: facts[name] for name in facts if name != "households"}


def test_what_the_file_says_for_every_row_is_pinned():
    assert shared_words(FACTS) == SHARED_WORDS


@pytest.mark.parametrize(
    ("place", "old", "new"),
    [
        (
            ("defaults", "household", "other_income_and_help"),
            "this row states.",
            "this row states. Everybody gets a gift of 100 a month.",
        ),
        (
            ("defaults", "household", "home"),
            "They pay all their own",
            "Friends pay all their",
        ),
        (("defaults", "household", "property"), "Nobody owns", "All own"),
        (("defaults", "person", "medical_facility"), "Not in one", "In one"),
        (("fields", "monthly_income"), "every month", "one month"),
    ],
)
def test_a_change_to_what_every_row_shares_is_noticed(place, old, new):
    facts = copy.deepcopy(FACTS)
    *outer, name = place
    part = facts
    for holder in outer:
        part = part[holder]
    assert part[name].count(old) == 1
    part[name] = part[name].replace(old, new)
    assert shared_words(facts) != SHARED_WORDS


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


# Pairs of rates that only one group uses, so that they show the group.
RATES_OF_ONE_GROUP = {
    "A": {"512/769", "545/817", "579/869", "674/1011"},
    "D": {"314/472", "336/504", "422/633"},
}


def test_the_files_say_which_rates_show_a_group():
    groups = defaultdict(set)
    rows = Counter()
    for example in EXAMPLES.examples:
        facts = example.facts
        rates = f"{facts['individual_rate']}/{facts['couple_rate']}"
        groups[rates].add(example.group)
        rows[rates] += 1
    alone = defaultdict(set)
    for rates, used_by in groups.items():
        if len(used_by) == 1:
            alone[min(used_by)].add(rates)
    assert alone == RATES_OF_ONE_GROUP
    shown = set().union(*alone.values())
    assert len(shown) == 7 and sum(rows[rates] for rates in shown) == 23
    assert (
        "In this set, seven pairs of rates belong only to rows based on SSA's "
        "examples."
    ) in [said for text in FACTS["about"] for said in sentences(text)]


def listed(group):
    *others, last = sorted(RATES_OF_ONE_GROUP[group])
    return f"{', '.join(others)} and {last}"


ANSWERS_ABOUT = [
    (
        "The law's answers for the invented households in "
        "worked_example_facts.json, with the clause and the arithmetic. "
        "Anyone answering those households independently must not see this "
        "file."
    ),
    (
        "Amounts are exact: a decimal, or a fraction such as 994/3. A step "
        "may use the rates and published amounts of its household, the named "
        "amounts below, and the steps before it."
    ),
    (
        "SSA's printed figure is kept only where it differs from the exact "
        "answer."
    ),
    (
        "Groups: A, based on SSA's printed examples, and B, invented, should "
        "give a number. C is refused today too: the pinned engine is known to "
        "get such a household wrong, or no input holds a fact that its answer "
        "needs. C8, C10 and C13 are refused only after a calculation. D, "
        "based on the examples of SSA or its regulations, and E, invented, "
        "are refused today. F needs a fact that no input holds. In this set, "
        f"seven pairs of rates show the group: {listed('A')} appear only in "
        f"A, and {listed('D')} only in D."
    ),
    (
        "A row whose facts begin with 'Suppose' tests only the arithmetic "
        "that follows from its premise."
    ),
    (
        "Two blind readings were made, one after the other. In each, a "
        "reader answered every household from the facts and the law, without "
        "seeing this file. Where that reader's answer differed, or the "
        "reader found the question not settled, first_blind_reading or "
        "second_blind_reading keeps the reader's answer, the difference, and "
        "the clause or the changed fact that settled it. Each reader worked "
        "from the facts as they stood before that change."
    ),
    (
        "A note says what the runner entry leaves out, adds or settles. "
        "Where a point rests on SSA's manual, the note says so."
    ),
    (
        "SSA's manual (POMS) was read as Axiom's library captured it on 10 "
        "September 2026. Most of the sections cited here aren't in this "
        "repository, so they are cited by number."
    ),
    (
        "A runner entry gives each person's inputs where they differ from "
        "the runner defaults. Income and shelter values are monthly there. "
        "Balances are not."
    ),
]


def test_what_the_answers_file_says_of_itself_is_pinned():
    """From end to end, so that nothing added can contradict it."""
    assert ANSWERS["about"] == ANSWERS_ABOUT


# Words in quotation marks, with the source each is quoted from.
QUOTED = {
    "Suppose": "the facts file itself",
    "dependents": "42 U.S.C. 1382j(b)(1)(B)",
    "have been sponsored by and have income deemed from": "20 CFR 416.1165(c)",
    "who is sponsored by and who has income deemed from": (
        "20 CFR 416.1163(c)(1)"
    ),
}


# The only rows that cite SSA's manual, each with the section and with what the
# note says rests on it. The rest stand on statutes and regulations alone.
ON_THE_MANUAL = {
    "A5": ("SI 02005.010 D.5", "Only that figure rests on the manual."),
    "A6": ("SI 02005.010 D.6", "Only that figure rests on the manual."),
    "A10": (
        "SI 02005.030 E, example 2",
        "Only that figure rests on the manual.",
    ),
    "A14": ("SI 02005.050 D.1, July", "p2's answer rests on that."),
    "E19": ("SI 01120.210 C.1", "the answer rests on that."),
    "F1": ("SI 01415.058 B.2.a", "Only that amount rests on the manual."),
    "F2": ("SI 01415.058 B.2.a", "the answer rests on that too."),
    "F30": ("SI 00810.410 F.1", "the answer rests on that."),
}
# Rows whose note names a section that their answer doesn't rest on.
ONLY_IN_A_NOTE = {
    "B15": "SI 00835.130 G.1.b",
    "B19": "SI 00835.130 G.1.b",
    "C10": "SI 02005.050 B.3",
    "C13": "SI 02005.050 B.3",
}


def rows_that_misuse_the_manual(answers):
    """Rows that lean on the manual otherwise than the two tables say."""
    wrong = {
        name
        for name, amount in answers["amounts"].items()
        if "POMS" in amount["clause"]
    }
    for row in answers["rows"]:
        key, clauses, note = row["key"], row["clauses"], row.get("note", "")
        section, rests = ON_THE_MANUAL.get(key, (None, ""))
        cited = [clause for clause in clauses if "POMS" in clause]
        # The law comes first, and the manual last.
        if cited != ([f"POMS {section}"] if section else []) or (
            section and (len(clauses) < 2 or clauses[-1] != cited[0])
        ):
            wrong.add(key)
        named = section or ONLY_IN_A_NOTE.get(key)
        if note.count("SSA's manual") != (1 if named else 0) or (
            named and f"SSA's manual, {named}, " not in note
        ):
            wrong.add(key)
        if rests not in note:
            wrong.add(key)
        if key in ONLY_IN_A_NOTE and "no answer here rests on it" not in note:
            wrong.add(key)
    return wrong


def test_the_manual_is_cited_only_where_a_point_rests_on_it():
    assert not rows_that_misuse_the_manual(ANSWERS)


@pytest.mark.parametrize(
    ("key", "place", "old", "new"),
    [
        ("A14", "note", "p2's answer rests", "nothing here rests"),
        ("A14", "note", "02005.050 D.1", "02005.050 D.2"),
        ("B15", "note", "but no answer here", "and each answer here"),
        ("C13", "note", "02005.050 B.3", "02005.050 B.1"),
        ("E19", "note", "SSA's manual, SI 01120.210 C.1,", "SSA"),
        ("F30", "clauses", "00810.410 F.1", "00810.410 F.2"),
        ("F2", "clauses", "POMS SI 01415.058 B.2.a", "20 CFR 416.2025(a)"),
        ("B27", "clauses", "20 CFR 416.1103(a)(2)", "POMS SI 00520.011 C.1"),
        ("C8", "note", "With one,", "SSA's manual agrees. With one,"),
    ],
)
def test_a_misuse_of_the_manual_is_noticed(key, place, old, new):
    answers = copy.deepcopy(ANSWERS)
    row = answer(answers, key)
    text = json.dumps(row[place])
    assert text.count(old) == 1
    row[place] = json.loads(text.replace(old, new))
    assert rows_that_misuse_the_manual(answers) == {key}


def test_the_manual_put_before_the_law_or_behind_an_amount_is_noticed():
    answers = copy.deepcopy(ANSWERS)
    answer(answers, "A5")["clauses"].reverse()
    assert rows_that_misuse_the_manual(answers) == {"A5"}
    answers = copy.deepcopy(ANSWERS)
    share = answers["amounts"]["self_employment_share"]
    assert share["clause"] == "42 U.S.C. 411(a)(11) with 26 U.S.C. 1401"
    share["clause"] = "POMS SI 00820.210 A.3"
    assert rows_that_misuse_the_manual(answers) == {"self_employment_share"}


def test_the_manual_is_cited_and_never_quoted():
    texts = [*strings(FACTS), *strings(ANSWERS)]
    assert not [text for text in texts if set(text) & set('"\u201c\u201d')]
    quoted = {
        words
        for text in texts
        for words in re.findall(r"(?<!\w)'([^']+)'(?!\w)", text)
    }
    assert quoted == QUOTED.keys()


# The amounts a step takes from a household's sentences, and the field that
# states them. Income and balances have fields of their own.
FROM_WORDS = {
    "A1": ("circumstances", "2400"),
    "A2b": ("circumstances", "20"),
    "A15": ("home", "280", "410"),
    "B7": ("circumstances", "1200"),
    "B8": ("circumstances", "1200"),
    "B17": ("home", "200"),
    "B23": ("home", "200"),
    "B25": ("home", "352"),
    "B30": ("circumstances", "500", "200"),
    "B31a": ("home", "900", "300"),
    "B31b": ("home", "900", "200"),
    "B34a": ("property", "3000"),
    "B34b": ("property", "3000"),
    "B39": ("circumstances", "200"),
    "B41": ("circumstances", "6000"),
    "C2": ("circumstances", "50", "150"),
    "C3": ("public_assistance", "300"),
    "C6": ("property", "1900"),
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
}
# The year a status began or a sponsored person was admitted, and a share.
DATES = {
    "B28c": ("immigration", "2010"),
    "C5a": ("immigration", "2018"),
    "C5b": ("immigration", "2023"),
    "D4": ("circumstances", "2024"),
    "D7": ("circumstances", "2024"),
    "F32": ("immigration", "2023"),
    "F33": ("immigration", "2023"),
}
PERCENTS = {"B27": ("medical_facility", "50")}
# Limits that aren't money: the unit, the comparison and the rows of each. A
# limit may stand only on the right of its own comparison, against a count of
# its own unit.
LIMITS = {
    "bar_years": ("years", ast.GtE, {"B28c", "F32"}),
    "refugee_years": ("years", ast.Lt, {"C5a", "C5b", "F33"}),
    "sponsor_years": ("years", ast.Lt, {"D4", "D7"}),
    "quarters_needed": (
        "quarters",
        ast.GtE,
        {"B28a", "B28b", "B28c", "F32", "F33"},
    ),
    "facility_percent": ("percent", ast.Gt, {"B27"}),
}
# Every place in an expression where dollars may stand.
DOLLAR_PLACES = {
    "alone",  # the whole expression, or a choice in max or min
    "start",  # what something is taken off
    "taken off",
    "added",
    "multiplier",
    "multiplied",
    "divided",
    "compared",  # the left of a comparison with dollars
}
# Every other name that a step may use, and every place where each may stand.
# A name or a place that isn't here is refused.
RATE_PLACES = {"alone", "start", "taken off", "divided", "compared with"}
NAME_PLACES = {
    "individual_rate": RATE_PLACES,
    "couple_rate": RATE_PLACES,
    "general_exclusion": {"start", "taken off", "added"},
    "earned_exclusion": {"taken off"},
    "infrequent_exclusion": {"taken off"},
    "facility_rate": {"alone", "start"},
    "facility_couple_rate": {"start"},
    "self_employment_share": {"multiplied"},
    "minimum_payment": {"alone"},
    "resource_limit": {"compared with"},
    "couple_resource_limit": {"compared with"},
    "student_month": {"alone"},
    "student_year": {"start"},
    "california_aged_supplement": {"start", "added"},
}
EARLIER_STEP = (DOLLAR_PLACES - {"multiplier"}) | {"compared with"}
# Counts of children who claim no SSI, and of summer months.
MULTIPLIERS = {"D8": {2}, "D22": {3}}
# C1 states the balance that earns the interest. Its steps don't need it.
AMOUNT_NO_STEP_USES = {("C1", Fraction(1500))}


def terms_by_place(expression):
    """Each number and name in an expression, with where it stands."""

    def walk(node, place):
        if isinstance(node, ast.Constant):
            yield Fraction(ast.get_source_segment(expression, node)), place
        elif isinstance(node, ast.Name):
            yield node.id, place
        elif isinstance(node, ast.BinOp):
            left, right = {
                ast.Add: ("added", "added"),
                ast.Sub: ("start", "taken off"),
                ast.Mult: ("multiplier", "multiplied"),
                ast.Div: ("divided", "divisor"),
            }[type(node.op)]
            yield from walk(node.left, left)
            yield from walk(node.right, right)
        elif isinstance(node, ast.UnaryOp):
            yield from walk(node.operand, "taken off")
        elif isinstance(node, ast.Call):
            for item in node.args:
                yield from walk(item, "alone")
        else:
            left, (sign,), (right,) = node.left, node.ops, node.comparators
            limit = getattr(right, "id", None)
            if limit not in LIMITS:
                yield from walk(left, "compared")
                yield from walk(right, "compared with")
                return
            unit, own_sign, _ = LIMITS[limit]
            own = isinstance(sign, own_sign)
            yield limit, "its own comparison" if own else "another's"
            if (
                unit == "years"
                and isinstance(left, ast.BinOp)
                and isinstance(left.op, ast.Sub)
            ):
                yield from walk(left.left, "this year")
                yield from walk(left.right, "date")
            else:
                yield from walk(left, unit)

    yield from walk(ast.parse(expression, mode="eval").body, "alone")


def places_for(name, row, item, earlier):
    """Where a row's step may use a name: nowhere, if it's unknown."""
    if name in LIMITS:
        return {"its own comparison"} if row["key"] in LIMITS[name][2] else ()
    if name in earlier:
        # A yes or no is an answer, never a term.
        return () if isinstance(earlier[name], bool) else EARLIER_STEP
    known = {
        "individual_rate",
        "couple_rate",
        *ANSWERS["amounts"],
        *item.get("published_amounts", {}),
    }
    return NAME_PLACES[name] if name in known & NAME_PLACES.keys() else ()


def stated_in(item, field):
    """The amounts in one field's words, in order."""
    return [
        amount
        for holder in (item, *item["people"])
        if field in holder
        for text in strings(holder[field])
        for amount, _ in figures(text)
    ]


def unsupported_terms(facts, answers):
    """Terms of a step out of their place, and given numbers no step uses.

    A number in a step has to be a fact, and a name one of those above.
    """
    raw = {item["id"]: item for item in facts["households"]}
    wrong = {
        (key, number)
        for table in (FROM_WORDS, DATES, PERCENTS)
        for key, (field, *numbers) in table.items()
        for number in map(Fraction, numbers)
        if number not in stated_in(raw[ROW[key]["id"]], field)
    }

    def said(table, key):
        return set(map(Fraction, table.get(key, ())[1:]))

    for row in answers["rows"]:
        key, item = row["key"], raw[row["id"]]
        dollars = said(FROM_WORDS, key) | {
            Fraction(amount)
            for person in item["people"]
            for name in ("monthly_income", "balances")
            for amount in person.get(name, {}).values()
        }
        measured = {
            "date": said(DATES, key),
            "percent": said(PERCENTS, key),
            "this year": {Fraction(item["year"])},
            "quarters": {
                Fraction(person["work_quarters"])
                for person in item["people"]
                if person.get("work_quarters") is not None
            },
        }
        plain = {
            "alone": {0},
            "multiplier": MULTIPLIERS.get(key, set()),
        }
        used = defaultdict(set)
        earlier = {}
        for step in row["steps"]:
            for term, place in terms_by_place(step["expression"]):
                if isinstance(term, str):
                    if place not in places_for(term, row, item, earlier):
                        wrong.add((key, term))
                    continue
                if place in measured:
                    allowed = measured[place]
                    used[place].add(term)
                elif place in DOLLAR_PLACES:
                    allowed = dollars | plain.get(place, set())
                    used["dollars"].add(term)
                else:
                    allowed = {2, 3, 12} if place == "divisor" else ()
                if term not in allowed:
                    wrong.add((key, term))
            earlier[step["name"]] = step["value"]
        unused = dollars - used["dollars"]
        for place in ("date", "percent"):
            unused |= measured[place] - used[place]
        wrong |= {(key, number) for number in unused}
    return wrong - AMOUNT_NO_STEP_USES


def test_every_term_of_a_step_stands_in_its_place():
    """A mistyped fact would otherwise pass the arithmetic."""
    assert not unsupported_terms(FACTS, ANSWERS)


def test_no_name_is_allowed_in_a_place_it_never_takes():
    used = defaultdict(set)
    rows = defaultdict(set)
    for row in ANSWERS["rows"]:
        steps = {step["name"] for step in row["steps"]}
        for step in row["steps"]:
            for term, place in terms_by_place(step["expression"]):
                if isinstance(term, str) and term not in steps:
                    used[term].add(place)
                    rows[term].add(row["key"])
    rates = used.pop("individual_rate") | used.pop("couple_rate")
    assert rates == RATE_PLACES
    assert {name: used[name] for name in used.keys() - LIMITS.keys()} == {
        name: places
        for name, places in NAME_PLACES.items()
        if places is not RATE_PLACES
    }
    assert {name: rows[name] for name in LIMITS} == {
        name: limited for name, (_, _, limited) in LIMITS.items()
    }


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
        # A year, a count of quarters or a percent among the dollars.
        ("B3", "max(15 - general_exclusion", "max(15 - 2026"),
        ("B28a", "individual_rate", "individual_rate - 40"),
        ("C5b", "individual_rate", "individual_rate - 2023"),
        ("D4", "405 - allocation", "405 - (2026 - 2024)"),
        # And one of them where another belongs.
        ("B28a", "40 >=", "2026 >="),
        ("B28c", "2026 - 2010", "2026 - 40"),
        ("B28c", "2026 - 2010", "2010 - 2010"),
        ("B27", "50 >", "2026 >"),
        # Each limit that isn't money, taken off dollars.
        ("B3", "exclusion, 0", "exclusion - quarters_needed, 0"),
        ("B28c", "individual_rate", "individual_rate - bar_years"),
        ("C5b", "individual_rate", "individual_rate - refugee_years"),
        ("D4", "405 - allocation", "405 - allocation - sponsor_years"),
        ("B27", "individual_rate", "individual_rate - facility_percent"),
        # One in its own place, but against dollars or a sum.
        ("B28a", "40 >=", "individual_rate >="),
        ("F33", "8 >=", "8 + 0 >="),
        # Another limit of the same unit, and a comparison turned round.
        ("D4", "< sponsor_years", "< refugee_years"),
        ("B28a", "40 >= quarters_needed", "quarters_needed <= 40"),
        # Money named in a place that isn't its own.
        ("B3", "general_exclusion", "resource_limit"),
        ("B3", "general_exclusion", "facility_rate"),
        ("B3", "exclusion, 0", "exclusion - minimum_payment, 0"),
        ("B14a", "couple_rate / 2", "couple_rate / earned_exclusion"),
        # A name that nothing defines there, and a yes or no.
        ("B3", "exclusion, 0", "exclusion - student_month, 0"),
        ("B28a", "individual_rate", "individual_rate - enough_quarters"),
    ],
)
def test_a_term_out_of_its_place_is_found(key, old, new):
    answers = copy.deepcopy(ANSWERS)
    row = answer(answers, key)
    changed = [item for item in row["steps"] if old in item["expression"]]
    assert len(changed) == 1
    changed[0]["expression"] = changed[0]["expression"].replace(old, new)
    assert {found for found, _ in unsupported_terms(FACTS, answers)} == {key}


# Numbers that a row's sentences state and its steps don't use: a date, an
# age, a total, a second mention, or an amount that changes nothing. Timing
# and stays are pinned word for word above.
LEFT_OVER = {
    "A2a": "20 180",
    "A2b": "180",
    "A5": "700",
    "A8a": "250",
    "A8b": "500",
    "B16": "900",
    "B20": "900",
    "B22": "600",
    "B25": "700",
    "B28a": "1990 1996",
    "B28b": "1990 1996",
    "B28c": "1996",
    "B30": "100",
    "B33": "900",
    "B35": "8 300 400 600 1937",
    "B36": "30000 400000",
    "B38": "1996 2015",
    "B40": "200 700",
    "B41": "6000",
    "B42": "60",
    "B43": "800",
    "B44a": "1900",
    "B44b": "1900",
    "C5a": "1996",
    "C5b": "1996",
    "C6": "100",
    "C7": "900",
    "C9": "400",
    "C11": "1996 2025",
    "C12": "1979 1996",
    "C13": "900",
    "D4": "70",
    "D7": "70",
    "D18": "850",
    "D19": "500 5000",
    "E17": "1996 2015",
    "F30": "500 500 500",
    "F32": "1996 2005",
    "F33": "1996 2025",
}


def numbers_left_over(facts):
    """Each number in a row's sentences beyond those that its steps use."""
    raw = {item["id"]: item for item in facts["households"]}
    left = {}
    for key, row in ROW.items():
        item = raw[row["id"]]
        stated = Counter(
            number
            for field in (
                "circumstances",
                "home",
                "immigration",
                "other_income_and_help",
                "property",
                "public_assistance",
                "residence",
            )
            for number in stated_in(item, field)
        )
        for table in (FROM_WORDS, DATES):
            stated -= Counter(map(Fraction, table.get(key, ())[1:]))
        if stated:
            left[key] = " ".join(map(str, sorted(stated.elements())))
    return left


def test_every_number_in_a_sentence_is_used_or_known_to_be_left_over():
    assert numbers_left_over(FACTS) == LEFT_OVER


@pytest.mark.parametrize(
    ("key", "words"),
    [
        ("B1", "A friend gives p1 100 a month."),
        ("B40", "A friend gives p1 100 a month."),
        ("B40", "A friend gives p1 200 a month."),
        ("B40", "A friend gives p1 $.50 a month."),
        ("B40", "A friend gives p1 $0.50 a month."),
        ("B40", "A friend gives p1 .5 dollars a month."),
        ("B40", "A friend gives p1 50 cents a month."),
        ("B40", "A friend gives p1 50\N{CENT SIGN} a month."),
        ("B40", "A friend gives p1 +50 a month."),
        ("B40", "A friend takes p1's -$50 a month."),
        ("B40", "A friend gives p1 $ 1,250 a month."),
        ("B40", "A friend gives p1 12\N{VULGAR FRACTION ONE HALF} a month."),
        ("B41", "A friend gives p1 $1,250.50 a month."),
    ],
)
def test_an_amount_added_to_a_row_is_noticed(key, words):
    facts = copy.deepcopy(FACTS)
    household(facts, key).setdefault("circumstances", []).append(words)
    found = numbers_left_over(facts).items() ^ LEFT_OVER.items()
    assert {changed for changed, _ in found} == {key}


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


MONTHLY = ("federal_benefit", "every month")
# Each blind reader's answers that weren't ours, whole: the person, the
# quantity, the months as the question then put them, and the answer.
BLIND_ANSWERS = {
    "first_blind_reading": {
        "A9": [("p1", *MONTHLY, NOT_SETTLED), ("p2", *MONTHLY, NOT_SETTLED)],
        "B15": [("p1", *MONTHLY, "1391/2"), ("p2", *MONTHLY, "1391/2")],
        "B19": [("p2", *MONTHLY, "994")],
        "B27": [("p1", *MONTHLY, "30")],
        "B31a": [("p1", *MONTHLY, NOT_SETTLED)],
        "B31b": [("p1", *MONTHLY, NOT_SETTLED)],
        "C9": [
            (
                "p1",
                "federal_benefit_by_income_month",
                "January to September",
                NOT_SETTLED,
            )
        ],
        "D4": [("p1", *MONTHLY, NOT_SETTLED)],
        "D7": [("p1", *MONTHLY, NOT_SETTLED), ("p3", *MONTHLY, NOT_SETTLED)],
        "F8": [("p1", *MONTHLY, NOT_SETTLED)],
        "F11": [("p1", *MONTHLY, NOT_SETTLED)],
        "F30": [
            (
                "p1",
                "unearned_income_before_general_exclusion",
                "July and August together",
                NOT_SETTLED,
            )
        ],
    },
    "second_blind_reading": {
        "A9": [("p1", *MONTHLY, NOT_SETTLED), ("p2", *MONTHLY, NOT_SETTLED)],
        "B27": [("p1", *MONTHLY, "30")],
        "B31a": [("p1", *MONTHLY, "1988/3")],
        "F11": [("p1", *MONTHLY, NOT_SETTLED)],
    },
}


def test_every_answer_a_blind_reader_gave_otherwise_is_kept_whole():
    assert BLIND_ANSWERS.keys() == set(BLIND_READINGS)
    counts = {}
    for reading, expected in BLIND_ANSWERS.items():
        kept = {
            key: [
                (
                    item["person"],
                    item["quantity"],
                    item["months"],
                    item["answer"],
                )
                for item in row[reading]["answers"]
            ]
            for key, row in ROW.items()
            if reading in row
        }
        assert kept == expected
        given = [item[-1] for items in kept.values() for item in items]
        counts[reading] = (len(given), given.count(NOT_SETTLED))
    assert counts == {
        "first_blind_reading": (15, 11),
        "second_blind_reading": (5, 3),
    }
    assert not any(name in json.dumps(FACTS) for name in BLIND_READINGS)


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


# Words that more than one note uses.
PAYS_MOST = (
    "The runner's record says that Medicaid pays most of the cost. It has "
    "no input for the share or for how long the stay lasts."
)
HOSTED = (
    "The runner's record puts p1 in another person's household, with "
    "shelter and all meals from there. It has no input for the host."
)
APART = (
    "The runner's record leaves out the spouse, who no longer lives with p1."
)
RENTED = (
    "The runner's record flags help with shelter from outside the home and "
    "shows no value for it. It has no input for the rent."
)
SHARE = "The share follows 416.1133(c), which counts shelter alone."
RENT_FLAGGED = (
    "It flags p2's help with shelter from outside the home and has no input "
    "for the rent."
)
IN_2023 = (
    "The year is 2023 on purpose. Since 30 September 2024, someone on SSI "
    "and at least one other member on a listed payment make a public "
    "assistance household (20 CFR 416.1142(a)). SSI is on that list, and "
    "416.1142(b) then leaves out help from inside the household. For two "
    "spouses on SSI who live together, that points to no one-third "
    "reduction. SSA's manual, SI 00835.130 G.1.b, points the same way, but no "
    "answer here rests on it. 20 CFR 416.1147 still states the reduction for "
    "a couple."
)


def turns_on(stay, away, other):
    """What a note says where the answer turns on a stay being temporary."""
    return (
        f"The answer turns on the {stay} being temporary under 20 CFR "
        "416.1149(c)(1)(i), because that keeps the two a couple. The facts "
        "on the doctor and on earnings rule out full benefits under 416.212 "
        f"during the {stay}, which would leave that open. If they weren't a "
        f"couple, p1 would get {away} and p2 would get {other}."
    )


OUR_READING = (
    "That the two are still a couple, though p1's own income is over the rate "
    "for one person, is our reading. 42 U.S.C. 1382c(b) asks that both "
    "spouses be aged, blind or disabled and that they live together. It "
    "doesn't ask that either be eligible. But 20 CFR 416.1149(c)(1)(i) speaks "
    "of a person who is eligible for the reduced benefits, and 416.1801(c) of "
    "a spouse who is eligible for SSI. Taken at their word, those would make "
    "p1's stay not temporary, and the two not a couple. SSA's manual, SI "
    "02005.050 B.3, points the same way as our reading, but no answer here "
    "rests on it. SI 00835.043 E.2 says that an ineligible person's absence "
    "of more than a month can't be temporary. E.1 limits that to a person who "
    "neither gets SSI nor files for it, so it doesn't settle this."
)


# Every other note, word for word: what the runner's record holds, leaves out
# or changes, and what rests on SSA's manual.
NOTES = {
    "A1": (
        "The runner's record holds net earnings by the month, already "
        "divided by twelve."
    ),
    "A2a": (
        "The runner's record holds the 200 before withholding. It has no "
        "input for the overpayment."
    ),
    "A2b": (
        "The runner's record holds 180, the amount that counts, in place of "
        "the 200 benefit. It has no input for the overpayment, so this row "
        "can't test that rule."
    ),
    "A5": " ".join(
        [
            "SSA's manual, SI 02005.010 D.5, prints 163.34. Only that figure "
            "rests on the manual.",
            RENTED,
        ]
    ),
    "A6": " ".join(
        [
            "SSA's manual, SI 02005.010 D.6, prints 183.34. Only that figure "
            "rests on the manual.",
            HOSTED,
        ]
    ),
    "A8a": APART,
    "A8b": APART,
    "A9": (
        "The facts give their sexes because the statute and the regulation "
        "speak of the opposite sex. The runner's record gives them one "
        "marital unit and two tax units, because they aren't legally "
        "married."
    ),
    "A10": (
        "SSA's manual, SI 02005.030 E, example 2, prints 256.50. Only that "
        "figure rests on the manual. The example first gives Social Security "
        "of 240 and later uses 220. The printed amount is what a second "
        "general exclusion would give."
    ),
    "A12": PAYS_MOST,
    "A14": " ".join(
        [
            "20 CFR 416.414(b)(3) takes off each spouse's own countable "
            "income. It doesn't say whether each of them gets a general "
            "exclusion. SSA's manual, SI 02005.050 D.1, July, gives one to "
            "each, and p2's answer rests on that.",
            PAYS_MOST,
        ]
    ),
    "A15": (
        "The runner's record holds the subsidy worked out from the two "
        "rents. It has no input for either rent."
    ),
    "B7": "The runner's record holds the loss by the month.",
    "B8": "The runner's record holds the loss by the month.",
    "B15": " ".join(
        [
            IN_2023,
            "The runner's record puts both spouses in another person's "
            "household, with shelter and all meals from there. It has no "
            "input for the host.",
        ]
    ),
    "B16": RENTED,
    "B17": (
        "The runner's record puts the couple's 200 on both spouses. It has "
        "no input for the rent receipts."
    ),
    "B18": " ".join([turns_on("stays", "0", "30"), PAYS_MOST]),
    "B19": " ".join(
        [
            IN_2023,
            "Whether a spouse in a nursing home still counts as a member is "
            "a separate question.",
            PAYS_MOST,
            "It puts p2 in another person's household, with shelter and all "
            "meals from there, and has no input for the sister.",
        ]
    ),
    "B20": " ".join(
        [
            PAYS_MOST,
            RENT_FLAGGED,
        ]
    ),
    "B21": HOSTED,
    "B22": (
        "The runner's record puts p1 in another person's household, with "
        "shelter and some meals from there. It has no input for the sister "
        "or for the 600."
    ),
    "B23": (
        "The runner's record holds the 200 as the value shown. It has no "
        "input for the bills."
    ),
    "B25": (
        "The runner's record shows no help with shelter. It has no input "
        "for the rent, so the finding that this is a business arrangement "
        "is made outside it."
    ),
    "B26": PAYS_MOST,
    "B27": (
        "The runner's record says that Medicaid doesn't pay most of the "
        "cost. It has no input for the exact share or for the charity's "
        "payment. The texts differ on the share. The regulation, 20 CFR "
        "416.414(a), asks for more than 50 percent, and this answer follows "
        "it. The statute, 42 U.S.C. 1382(e)(1)(B), names no share, and both "
        "blind readers followed it to 30."
    ),
    "B30": (
        "The runner's record holds the net rent of 300. It has no input for "
        "the rent, the interest or the depreciation."
    ),
    "B31a": " ".join(
        [
            SHARE,
            "The runner's record puts p1 in p1's own household with no help "
            "with shelter, because p1 pays the whole share. It has no input "
            "for the costs or the payment.",
        ]
    ),
    "B31b": " ".join(
        [
            "The payment misses the share.",
            SHARE,
            "The runner's record puts p1 in another person's household, "
            "with shelter and all meals from there. It has no input for the "
            "costs or the payment.",
        ]
    ),
    "B32a": (
        "The runner's record puts p1 in p1's own household with no help "
        "with shelter, because the law disregards help from inside a public "
        "assistance household. It has no input for SNAP or for the sister."
    ),
    "B32b": HOSTED,
    "B33": (
        "The runner's record flags shelter and all meals from inside a home "
        "that isn't another person's. It has no input for the son or for "
        "the costs he pays."
    ),
    "B34a": (
        "The runner's record holds the whole account as p1's. It has no "
        "input for the brother or for the rule on who owns a joint account."
    ),
    "B34b": (
        "The runner's record holds p1's half of the account. It has no "
        "input for the brother, his claim, or the rule on who owns a joint "
        "account."
    ),
    "B35": (
        "The runner's record leaves out the tax refund, the foster payments "
        "and the housing subsidy, because the law doesn't count them. It "
        "has no input for the foster child."
    ),
    "B36": (
        "The runner's record leaves out the home and the car, because the "
        "law doesn't count them."
    ),
    "B37": PAYS_MOST,
    "B39": "The runner's record enters the gift as financial assistance.",
    "B40": (
        "The runner's record holds the 900 before withholding. It has no "
        "input for the premiums."
    ),
    "B41": (
        "The runner's record holds net earnings after the 7.65 percent "
        "adjustment. It has no input for the profit, the tax or the return."
    ),
    "B42": (
        "The runner's record leaves out the lawn service, because the law "
        "doesn't count it."
    ),
    "B43": (
        "The runner's record leaves out the loan, because the law doesn't "
        "count it."
    ),
    "B44a": " ".join(
        [
            "p1 doesn't mean to return, so the stay isn't temporary under 20 "
            "CFR 416.1149(c)(1)(i), and the two are no longer a couple.",
            APART,
            "It says that Medicaid pays most of the cost, and has no input "
            "for the share.",
        ]
    ),
    "B44b": APART,
    "C2": (
        "The runner's record holds the loss of 100. It has no input for the "
        "rent or the interest."
    ),
    "C3": (
        "The runner's record holds the amount of the pension. It has no "
        "input for the need test or the federal funding, on which the "
        "answer turns. With a pension not based on need, the general "
        "exclusion would apply and p1 would get 714."
    ),
    "C6": (
        "Neither 20 CFR 416.1103(c) nor 416.1207(e) names a withdrawal from "
        "an account that p1 can already cash. That a withdrawal only changes "
        "the form of a resource, and isn't income, is our reading of them. "
        "The runner's record leaves the account out, which is why it accepts "
        "the household."
    ),
    "C7": (
        "The runner's record sets the shelter input for one spouse only, on "
        "purpose. It has no input for the rent of 900 or for the son who "
        "pays it."
    ),
    "C8": (
        "The runner's record has no input for a state supplement. With one, "
        "the minimum might not apply."
    ),
    "C9": (
        "The runner's record flags the food for the whole year. It has no "
        "input for its value or for a rule that changes within the year."
    ),
    "C10": " ".join([turns_on("stay", "0", "994"), OUR_READING, PAYS_MOST]),
    "C13": " ".join(
        [
            turns_on("stay", "0", "1988/3"),
            "The couple's presumed value would also put them over the "
            "couple rate.",
            OUR_READING,
            PAYS_MOST,
            RENT_FLAGGED,
        ]
    ),
    "D4": (
        "The runner's record can't hold the person whose stay the spouse "
        "sponsors, so the allocation for that person has no input."
    ),
    "D7": (
        "The runner's record can't hold the person whose stay the parent "
        "sponsors, so the allocation for that person has no input."
    ),
    "D18": (
        "The runner's record holds the amount of p2's pension. It has no "
        "input for the need test, which is why the pension isn't deemed. It "
        "also takes none of the 850 to be a dependent's portion for p1, and "
        "has no input for one."
    ),
    "D19": (
        "The runner's record puts the joint account on one spouse. Either "
        "way the pair is refused first. It leaves out the burial plots, "
        "because the law doesn't count them."
    ),
    "D22": (
        "The runner takes one annual amount and can't hold wages that "
        "change. This record leaves them out, and the household is refused "
        "for age."
    ),
    "E7a": (
        "The runner's record can't say that the couple gets SNAP, so it "
        "matches the record of the same couple without it."
    ),
    "E19": (
        "The regulation counts property that p1 has the right, authority or "
        "power to liquidate. It doesn't say whether that covers a fund that "
        "p1 could reach only by leaving the job. SSA's manual, SI 01120.210 "
        "C.1, says that such a fund isn't a resource, and the answer rests "
        "on that."
    ),
    "F1": (
        "SSA's manual, SI 01415.058 B.2.a, gives the amount of the "
        "supplement. Only that amount rests on the manual."
    ),
    "F2": (
        "SSA's manual, SI 01415.058 B.2.a, gives the amount of the "
        "supplement. 20 CFR 416.2025(c) lets a state leave out more income. "
        "The section on California names no such exclusion, and the answer "
        "rests on that too."
    ),
    "F30": (
        "20 CFR 416.1103(j) and 416.1216(b) leave open whether the tickets "
        "are income, or personal effects that don't count. SSA's manual, SI "
        "00810.410 F.1, counts them, and the answer rests on that."
    ),
    "F11": (
        "The facts state as a premise that SSA's older sponsor rules apply, "
        "so this row tests only their arithmetic. 20 CFR 416.1166a(e), "
        "examples 1 and 2, gives a sponsor's wife half of the individual "
        "rate. That the sponsor may claim the spouse for tax is a premise "
        "too, so that the statute's word 'dependents' also fits. It isn't a "
        "finding about tax law. The row doesn't settle newer affidavits of "
        "support, where 8 U.S.C. 1631(a) attributes the sponsor's income "
        "and names no allowance."
    ),
}
# The notes on a noncitizen's status, word for word: what the record holds,
# then what it can't. It can't show that neither exception applies.
STATUS = (
    "The runner's record holds the status and the count of work quarters. It "
    "has no input for "
)
ADMISSION = (
    "The runner's record holds the status but not the date of admission, "
    "which decides the answer. It has no input for "
)
EXCEPTIONS = "military service in the family or SSI receipt in August 1996."
STATUS_NOTES = {
    "B28a": STATUS + "the date, how the quarters were earned, " + EXCEPTIONS,
    "B28b": STATUS
    + "the date, a spouse's or parent's quarters, "
    + EXCEPTIONS,
    "B28c": STATUS
    + "the date of entry, on which the five-year bar turns, how "
    "the quarters were earned, " + EXCEPTIONS,
    "B38": STATUS + "citizenship, the date, " + EXCEPTIONS,
    "C5a": ADMISSION + EXCEPTIONS,
    "C5b": ADMISSION + EXCEPTIONS,
    "C11": "The runner's record holds parole of at least one year and the "
    "count of work quarters. It has no input for the dates, the country of "
    "citizenship, " + EXCEPTIONS,
    "C12": STATUS + "the date, " + EXCEPTIONS,
    "E17": STATUS + "citizenship, the date, " + EXCEPTIONS,
}
# These need no note: the runner's record holds every fact that their answers
# turn on, and none of them rests on SSA's manual.
RECORD_IS_WHOLE = set(
    "A3 A4 A7 A11 A13 B1 B2 B3 B4 B5 B6 B9a B9b B10a B10b B11 B12 B13 B14a "
    "B14b B24 B29 C1 D1 D2 D3 D5 D6 D8 D9 D10 E1 E2 E7b E18 E26".split()
)


def notes_worded_otherwise(answers):
    """Rows whose note isn't, from end to end, the one above."""
    expected = NOTES | STATUS_NOTES
    return {
        row["key"]
        for row in answers["rows"]
        if row.get("note") != expected.get(row["key"])
    }


def test_each_note_says_what_the_record_leaves_out_or_changes():
    assert not NOTES.keys() & STATUS_NOTES.keys()
    assert not notes_worded_otherwise(ANSWERS)
    noted = {key for key, row in ROW.items() if "note" in row}
    described = {key for key, row in ROW.items() if "runner" in row}
    assert noted == NOTES.keys() | STATUS_NOTES.keys()
    assert described - noted == RECORD_IS_WHOLE


@pytest.mark.parametrize(
    ("key", "old", "new"),
    [
        ("B26", "says that Medicaid", "doesn't say that Medicaid"),
        ("B15", "one-third reduction.", "one-third reduction. It doesn't."),
        ("B31b", "misses the share.", "misses the share. That isn't so."),
        ("B19", "is a separate question", "isn't a separate question"),
        ("C8", "might not apply", "always applies"),
        ("F11", "half of the individual", "all of the individual"),
        ("C12", "the date, military", "military"),
        ("C10", "is our reading. 42", "is settled law. 42"),
        ("C13", "doesn't ask that either", "asks that either"),
        ("B44a", "the stay isn't temporary", "the stay is temporary"),
    ],
)
def test_a_changed_note_is_noticed(key, old, new):
    answers = copy.deepcopy(ANSWERS)
    row = answer(answers, key)
    assert row["note"].count(old) == 1
    row["note"] = row["note"].replace(old, new)
    assert notes_worded_otherwise(answers) == {key}


# The law that settles F11, and how it settled each blind reading. The
# regulation's own examples come first.
SPONSOR_LAW = {
    "clauses": [
        "20 CFR 416.1166a(e) examples 1 and 2",
        "20 CFR 416.1166a",
        "20 CFR 416.1160(d), Dependent",
        "42 U.S.C. 1382j(b)(1)",
    ],
    "first_blind_reading": {
        "difference": (
            "The reader reached 518 under the older sponsor rules, but left "
            "the answer open because the spouse might be a second sponsor "
            "and a newer affidavit has an exception for hardship. Either "
            "would give 967."
        ),
        "clause": (
            "20 CFR 416.1166a(e), examples 1 and 2, gives a sponsor's wife "
            "half of the individual rate."
        ),
        "changed_fact": (
            "The row now says openly that it supposes the older rules with "
            "no exception, and that the spouse isn't a sponsor."
        ),
    },
    "second_blind_reading": {
        "difference": (
            "The reader left the answer open, because the facts didn't say "
            "whether the sponsor may claim the spouse as a dependent for "
            "tax: 518 if so, 34.50 if not."
        ),
        "clause": (
            "20 CFR 416.1166a(e), examples 1 and 2, gives a sponsor's wife "
            "half of the individual rate. 42 U.S.C. 1382j(b)(1)(B) gives it "
            "for each dependent, and 20 CFR 416.1160(d) defines a dependent "
            "by federal income tax."
        ),
        "changed_fact": (
            "The facts now say, as a premise, that the sponsor may claim "
            "the spouse, who has no income."
        ),
    },
}


def sponsor_law(answers):
    row = answer(answers, "F11")
    settled = {
        reading: {
            name: words
            for name, words in row[reading].items()
            if name != "answers"
        }
        for reading in BLIND_READINGS
    }
    return {"clauses": row["clauses"], **settled}


def test_the_sponsor_row_rests_on_the_regulations_examples():
    assert sponsor_law(ANSWERS) == SPONSOR_LAW


@pytest.mark.parametrize(
    ("place", "old", "new"),
    [
        (("first_blind_reading", "clause"), "wife half of", "wife all of"),
        (("second_blind_reading", "clause"), "wife half of", "wife all of"),
        (("second_blind_reading", "difference"), "518 if so", "518 if not"),
        (("first_blind_reading", "changed_fact"), "isn't", "is"),
        (("clauses", 0), "(e) examples 1 and 2", "(a)"),
    ],
)
def test_a_change_to_the_sponsor_rows_law_is_noticed(place, old, new):
    answers = copy.deepcopy(ANSWERS)
    outer, name = place
    part = answer(answers, "F11")[outer]
    assert part[name].count(old) == 1
    part[name] = part[name].replace(old, new)
    assert sponsor_law(answers) != SPONSOR_LAW


# What each row's answer rests on, whole and in order.
CLAUSES = {
    "A1": "20 CFR 416.1111(b); 20 CFR 416.1112(c); 20 CFR 416.410",
    "A2a": "20 CFR 416.1123(b)(1); 20 CFR 416.1124(c)(12)",
    "A2b": "20 CFR 416.1123(b)(1), exception; 20 CFR 416.1124(c)(12)",
    "A3": "20 CFR 416.410; 20 CFR 416.1124(c)(12)",
    "A4": "20 CFR 416.412; 42 U.S.C. 1382a(b)(2)(A); 20 CFR 416.502",
    "A5": (
        "20 CFR 416.1130(b)(1); 20 CFR 416.1140(a)(1); 20 CFR 416.1141(b); 20 "
        "CFR 416.1124(c)(12); POMS SI 02005.010 D.5"
    ),
    "A6": (
        "20 CFR 416.1131(a); 20 CFR 416.1131(b); 20 CFR 416.1124(c)(12); POMS "
        "SI 02005.010 D.6"
    ),
    "A7": "20 CFR 416.412; 42 U.S.C. 1382a(b)(2)(A); 20 CFR 416.502",
    "A8a": (
        "20 CFR 416.1830(a); 20 CFR 416.1801(c); 20 CFR 416.410; 20 CFR "
        "416.1124(c)(12)"
    ),
    "A8b": (
        "20 CFR 416.1830(a); 20 CFR 416.1801(c); 20 CFR 416.410; 20 CFR "
        "416.1124(c)(12)"
    ),
    "A9": (
        "20 CFR 416.1806(a)(3); 42 U.S.C. 1382c(d)(2); 20 CFR 416.412; 42 "
        "U.S.C. 1382a(b)(2)(A); 20 CFR 416.502"
    ),
    "A10": (
        "20 CFR 416.1832(a); 20 CFR 416.1112(c); 20 CFR 416.1124(c)(12); POMS "
        "SI 02005.030 E, example 2"
    ),
    "A11": "20 CFR 416.412; 42 U.S.C. 1382a(b)(2)(A); 20 CFR 416.502",
    "A12": (
        "42 U.S.C. 1382(a)(1)(A); 20 CFR 416.414(b)(1); 20 CFR "
        "416.1124(c)(12)"
    ),
    "A13": "20 CFR 416.412; 42 U.S.C. 1382a(b)(2)(A); 20 CFR 416.502",
    "A14": (
        "42 U.S.C. 1382(a)(2)(A); 42 U.S.C. 1382c(b); 20 CFR "
        "416.1149(c)(1)(i); 20 CFR 416.414(b)(3); POMS SI 02005.050 D.1, July"
    ),
    "A15": "20 CFR 416.1130(b)(1); 20 CFR 416.1140(a)(1)",
    "B1": "20 CFR 416.410",
    "B2": "20 CFR 416.1124(c)(12)",
    "B3": "20 CFR 416.1124(a)",
    "B4": (
        "20 CFR 416.1112(c)(4); 20 CFR 416.1112(c)(5); 20 CFR 416.1112(c)(7)"
    ),
    "B5": "20 CFR 416.1112(a); 20 CFR 416.1124(c)(12)",
    "B6": (
        "20 CFR 416.1112(c)(4); 20 CFR 416.1112(c)(5); 20 CFR 416.1112(c)(7)"
    ),
    "B7": "20 CFR 416.1111(b)",
    "B8": "20 CFR 416.1111(b)",
    "B9a": "20 CFR 416.410",
    "B9b": "20 CFR 416.410",
    "B10a": "20 CFR 416.1205(a); 20 CFR 416.1205(c)",
    "B10b": "20 CFR 416.1205(a); 20 CFR 416.1205(c)",
    "B11": "20 CFR 416.412; 20 CFR 416.502",
    "B12": "20 CFR 416.412; 20 CFR 416.1124(c)(12)",
    "B13": "20 CFR 416.1112(c)",
    "B14a": "20 CFR 416.1205(b); 20 CFR 416.1205(c)",
    "B14b": "20 CFR 416.1205(b); 20 CFR 416.1205(c)",
    "B15": (
        "20 CFR 416.1147(a), as in effect before 30 September 2024; 20 CFR "
        "416.1131, as in effect before 30 September 2024; 20 CFR 416.1142(a), "
        "as in effect before 30 September 2024"
    ),
    "B16": "20 CFR 416.1147(c)",
    "B17": "20 CFR 416.1147(c); 20 CFR 416.1140(a)(2)",
    "B18": (
        "20 CFR 416.414(b)(2); 20 CFR 416.1801(c); 20 CFR 416.1149(c)(1)(i); "
        "20 CFR 416.212"
    ),
    "B19": (
        "20 CFR 416.1147(b)(1), as in effect before 30 September 2024; 20 CFR "
        "416.1142(a), as in effect before 30 September 2024; 20 CFR "
        "416.1149(c)(1)(i), as in effect before 30 September 2024; 20 CFR "
        "416.414(b)(3)"
    ),
    "B20": (
        "42 U.S.C. 1382(a)(2)(A); 42 U.S.C. 1382c(b); 20 CFR "
        "416.1149(c)(1)(i); 20 CFR 416.1147(d)(1); 20 CFR 416.414(b)(3)"
    ),
    "B21": "20 CFR 416.1131(a); 20 CFR 416.1131(b)",
    "B22": "20 CFR 416.1131(a)(3); 20 CFR 416.1140(a)(1)",
    "B23": "20 CFR 416.1140(a)(2)",
    "B24": "20 CFR 416.1130(b)(1)",
    "B25": "20 CFR 416.1130(b)(1)",
    "B26": "20 CFR 416.414(b)(1)",
    "B27": "20 CFR 416.414(a); 20 CFR 416.1103(a)(1); 20 CFR 416.1103(a)(2)",
    "B28a": "8 U.S.C. 1612(a)(2)(B)",
    "B28b": "8 U.S.C. 1612(a)(1); 8 U.S.C. 1612(a)(2)(B)",
    "B28c": "8 U.S.C. 1612(a)(2)(B); 8 U.S.C. 1613(a)",
    "B29": "20 CFR 416.1806(a)(3)",
    "B30": "20 CFR 416.1121(d)",
    "B31a": "20 CFR 416.1133; 20 CFR 416.1132(c)(4)",
    "B31b": "20 CFR 416.1132(c)(4); 20 CFR 416.1133; 20 CFR 416.1131",
    "B32a": "20 CFR 416.1142",
    "B32b": "20 CFR 416.1131; 20 CFR 416.1142",
    "B33": "20 CFR 416.1132(c)(1); 20 CFR 416.1141",
    "B34a": "20 CFR 416.1208(c)(1)",
    "B34b": "20 CFR 416.1208(c)(1)",
    "B35": (
        "20 CFR 416.1112(c)(1); 20 CFR 416.1124(c)(8); 20 CFR 416.1124(c)(14)"
    ),
    "B36": "20 CFR 416.1212; 20 CFR 416.1218(b)(1)",
    "B37": (
        "42 U.S.C. 1382(a)(2)(A); 42 U.S.C. 1382c(b); 20 CFR "
        "416.1149(c)(1)(i); 20 CFR 416.414(b)(3)"
    ),
    "B38": "8 U.S.C. 1611(a); 8 U.S.C. 1641(b)",
    "B39": "20 CFR 416.1121(g)",
    "B40": "20 CFR 416.1123(b)(2)",
    "B41": (
        "42 U.S.C. 1382a(a)(1)(B); 42 U.S.C. 411(a)(11); 26 U.S.C. 1401(a); "
        "26 U.S.C. 1401(b)(1); 20 CFR 416.1111(b)"
    ),
    "B42": "20 CFR 416.1103(g)",
    "B43": "20 CFR 416.1103(f)",
    "B44a": (
        "20 CFR 416.1830(a); 20 CFR 416.1801(c); 20 CFR 416.1149(c)(1)(i); 20 "
        "CFR 416.414(b)(1); 20 CFR 416.1205(c)"
    ),
    "B44b": "20 CFR 416.1830(a); 20 CFR 416.410",
    "C1": "20 CFR 416.1124(c)(22)",
    "C2": "20 CFR 416.1121(d); 20 CFR 416.1124(a); 20 CFR 416.1112(c)",
    "C3": "20 CFR 416.1124(c)(12)",
    "C5a": "8 U.S.C. 1612(a)(1); 8 U.S.C. 1612(a)(2)(A)(i)",
    "C5b": "8 U.S.C. 1612(a)(2)(A)(i); 8 U.S.C. 1613(b)(1)(A)",
    "C6": "20 CFR 416.1201(a)(1); 20 CFR 416.1103(c); 20 CFR 416.1207(e)",
    "C7": "20 CFR 416.1147(c)",
    "C8": "20 CFR 416.503",
    "C9": (
        "89 FR 21199; 20 CFR 416.1130(b), as in effect before 30 September "
        "2024; 20 CFR 416.1140(a)(1), as in effect before 30 September 2024; "
        "20 CFR 416.1130(b)(1)"
    ),
    "C10": (
        "42 U.S.C. 1382(a)(2)(A); 42 U.S.C. 1382c(b); 20 CFR 416.1801(c); 20 "
        "CFR 416.1149(c)(1)(i); 20 CFR 416.212"
    ),
    "C11": "8 U.S.C. 1612(a)(1); 8 U.S.C. 1641(b)(4)",
    "C12": "8 U.S.C. 1612(a)(1); 8 U.S.C. 1641(b)(6)",
    "C13": (
        "42 U.S.C. 1382(a)(2)(A); 42 U.S.C. 1382c(b); 20 CFR 416.1801(c); 20 "
        "CFR 416.1149(c)(1)(i); 20 CFR 416.212; 20 CFR 416.1147(d)(1)"
    ),
    "D1": "20 CFR 416.1163(b); 20 CFR 416.1163(g) example 1",
    "D2": "20 CFR 416.1163(d)(2); 20 CFR 416.1163(g) example 2",
    "D3": "20 CFR 416.1163(e)(2); 20 CFR 416.1163(g) example 3",
    "D4": (
        "20 CFR 416.1160(a)(3); 20 CFR 416.1160(c)(2); 20 CFR 416.1163(c); 20 "
        "CFR 416.1163(e)(2); 20 CFR 416.1163(g) example 4"
    ),
    "D5": "20 CFR 416.1165; 20 CFR 416.1165(h) example 1",
    "D6": "20 CFR 416.1165(e); 20 CFR 416.1165(h) example 2",
    "D7": (
        "20 CFR 416.1160(a)(3); 20 CFR 416.1160(c)(2); 20 CFR 416.1165(c); 20 "
        "CFR 416.1165(e); 20 CFR 416.1165(h) example 3"
    ),
    "D8": "20 CFR 416.1165; 20 CFR 416.1165(h) example 4",
    "D9": "20 CFR 416.1166; 20 CFR 416.1166(f) example 1",
    "D10": "20 CFR 416.1166; 20 CFR 416.1166(f) example 2",
    "D18": (
        "20 CFR 416.1161(a)(2); 20 CFR 416.1142(a)(7); 20 CFR 416.1163(d)(1)"
    ),
    "D19": "20 CFR 416.1202(a)(1); 20 CFR 416.1231(a); 20 CFR 416.1205(c)",
    "D22": (
        "20 CFR 416.1111(a); 20 CFR 416.1112(a); 20 CFR 416.1112(c); 20 CFR "
        "416.1861(a)(1); 20 CFR 416.1861(d)(1)"
    ),
    "E1": "20 CFR 416.202(a)",
    "E2": "20 CFR 416.202(a); 20 CFR 416.410",
    "E7a": "20 CFR 416.1161(a)(2); 20 CFR 416.1142(a)(8)",
    "E7b": "20 CFR 416.1161(a)(2); 20 CFR 416.1163(d)(2)",
    "E17": (
        "20 CFR 416.1160(d); 20 CFR 416.1163(d)(1); 20 CFR 416.1801(c); 8 "
        "U.S.C. 1611(a); 8 U.S.C. 1641(b)"
    ),
    "E18": "20 CFR 416.1201(a)(1); 20 CFR 416.1210; 20 CFR 416.1205(c)",
    "E19": "20 CFR 416.1201(a)(1); POMS SI 01120.210 C.1",
    "E26": "20 CFR 416.412; 20 CFR 416.1801(c)",
    "F1": (
        "20 CFR 416.2025(b)(1); 20 CFR 416.2025(b)(2); POMS SI 01415.058 "
        "B.2.a"
    ),
    "F2": (
        "20 CFR 416.2025(b)(1); 20 CFR 416.2025(b)(3); 20 CFR 416.2025(c); "
        "POMS SI 01415.058 B.2.a"
    ),
    "F8": (
        "20 CFR 416.1112(c)(6); 20 CFR 416.1112(c)(7); 20 CFR 416.976(b); 20 "
        "CFR 416.976(c)(6)(iii)(B); 20 CFR 416.976(d)(2)"
    ),
    "F13": "20 CFR 416.211(a)",
    "F16": "20 CFR 416.202(b); 20 CFR 416.1603",
    "F17": "20 CFR 416.1218(b)(2); 20 CFR 416.1205(c)",
    "F23": "42 U.S.C. 1382(c)(1); 20 CFR 416.1111(a); 20 CFR 416.1112(c)",
    "F30": (
        "20 CFR 416.1103(f); 20 CFR 416.1124(a); 20 CFR 416.1124(c)(6); 20 "
        "CFR 416.1124(c)(22); POMS SI 00810.410 F.1"
    ),
    "F31": "20 CFR 416.1124(c)(2)",
    "F32": "8 U.S.C. 1613(a); 62 FR 45284",
    "F33": (
        "8 U.S.C. 1612(a)(2)(A)(i); 8 U.S.C. 1613(b)(1)(A); 8 U.S.C. "
        "1641(b)(1)"
    ),
}
# The law behind each named amount.
AMOUNT_LAW = {
    "general_exclusion": ("20", "20 CFR 416.1124(c)(12)"),
    "earned_exclusion": ("65", "20 CFR 416.1112(c)(5)"),
    "facility_rate": ("30", "20 CFR 416.414(b)(1)"),
    "facility_couple_rate": ("60", "20 CFR 416.414(b)(2)"),
    "facility_percent": ("50", "20 CFR 416.414(a)"),
    "resource_limit": ("2000", "20 CFR 416.1205(c)"),
    "couple_resource_limit": ("3000", "20 CFR 416.1205(c)"),
    "minimum_payment": ("1", "20 CFR 416.503"),
    "infrequent_exclusion": ("60", "20 CFR 416.1124(c)(6)"),
    "self_employment_share": (
        "0.9235",
        "42 U.S.C. 411(a)(11) with 26 U.S.C. 1401",
    ),
    "quarters_needed": ("40", "8 U.S.C. 1612(a)(2)(B)"),
    "refugee_years": ("7", "8 U.S.C. 1612(a)(2)(A)(i)"),
    "bar_years": ("5", "8 U.S.C. 1613(a)"),
    "sponsor_years": ("3", "20 CFR 416.1160(a)(3)"),
}
# What each step is called and says, with the rows that have such a step.
STEP_WORDS = {
    ("month", "Net earnings a month"): "A1",
    ("countable", "Earned income after both exclusions, then half"): (
        "A1 B6 B8 B13 B41 C2 D9 D10 F23"
    ),
    ("benefit", "Benefit for one person"): (
        "A1 A2a A2b A3 A5 A6 A8a A8b A10 A15 B2 B3 B4 B5 B6 B7 B8 B9a B9b B21 "
        "B22 B23 B24 B25 B30 B31b B32b B33 B39 B40 B41 C1 C2 C6 D5 D6 D7 D8 "
        "E7a E17 F8 F11 F31"
    ),
    ("countable", "Unearned income after the general exclusion"): (
        "A2a A2b A3 A4 A5 A7 A8a A8b A9 A10 A11 A12 A13 A15 B2 B5 B7 B9a B9b "
        "B12 B16 B17 B18 B22 B23 B24 B25 B26 B30 B33 B39 B40 C1 C6 C7 C8 C9 "
        "E7b E17 E26 F1 F2"
    ),
    ("received", "Social Security that counts"): "A2b",
    ("couple_benefit", "Benefit for the couple"): (
        "A4 A7 A9 A11 A13 B12 B13 B15 B16 B17 B18 C7 E26"
    ),
    ("benefit", "Half for each"): (
        "A4 A7 A9 A11 A13 B12 B13 B15 B16 B17 B18 C7 E26"
    ),
    (
        "presumed",
        "Presumed value: one-third of the rate plus the general exclusion",
    ): ("A5 A15 B20 B22 B23 B25 B33 C9 C13"),
    ("reduction", "One-third reduction"): "A6 B19 B21 B31b B32b",
    ("countable", "Pension after the general exclusion, plus the reduction"): (
        "A6 B15 B21"
    ),
    ("earned", "Earned income after its exclusion, then half"): (
        "A10 D2 D3 D4"
    ),
    ("eligible", "Still eligible, because the full rate is the test"): "A12",
    ("benefit", "Never below zero"): "A12",
    ("joint", "Joint income after the general exclusion"): (
        "A14 B20 B37 C10 C13"
    ),
    ("eligible", "Joint income is within the couple rate"): (
        "A14 B20 B37 C10 C13"
    ),
    ("facility_benefit", "The spouse in the facility, never below zero"): (
        "A14 B37"
    ),
    ("home_benefit", "The spouse at home"): "A14 B19 B20 B37",
    (
        "subsidy",
        "Rent below the lower of the presumed value and the market rent",
    ): ("A15"),
    ("benefit", "Nothing counts, so the full rate is paid"): (
        "B1 B10a B27 B28a B28c B31a B34b B35 B36 B42 B43 B44b C5b D1 E2 E19 "
        "F33"
    ),
    ("countable", "Unearned income never falls below zero"): "B3",
    ("unused", "General exclusion the pension leaves unused"): "B4",
    (
        "countable",
        (
            "Earned income after what is left of it, the earned exclusion, "
            "then half"
        ),
    ): ("B4"),
    ("earned", "Earned income never falls below zero"): "B5",
    ("loss", "Loss a month, which reduces only earned income"): "B7",
    ("loss", "Loss a month"): "B8",
    ("within_limit", "Resources don't exceed the limit"): (
        "B10a B10b B14a B14b B34a B34b B36 B44a B44b C6 D19 E18 E19 F17"
    ),
    ("benefit", "Over the limit, so nothing is paid"): (
        "B10b B14b B34a E18 F17"
    ),
    ("benefit", "Half of the couple rate for each"): "B11 B14a",
    ("reduction", "One-third reduction for a couple"): "B15",
    (
        "presumed",
        (
            "Presumed value: one-third of the couple rate plus the general "
            "exclusion"
        ),
    ): ("B16 B17 C7"),
    ("facility_benefit", "The spouse in the facility"): "B19 B20",
    (
        "business",
        (
            "The rent is at least the presumed value, so it is a business "
            "arrangement"
        ),
    ): ("B25"),
    ("benefit", "Benefit at the facility rate"): "B26",
    ("reduced", "More than half would be needed for the lower rate"): "B27",
    ("enough_quarters", "Work quarters reach the number needed"): (
        "B28a B28b B28c F32 F33"
    ),
    ("benefit", "Too few quarters and no other exception"): "B28b",
    ("bar_over", "Years since entry reach the bar's length"): "B28c",
    ("p1_benefit", "The person with Social Security"): "B29",
    ("p2_benefit", "The person with no income"): "B29",
    ("net_rent", "Rent less the interest; depreciation doesn't come off"): (
        "B30"
    ),
    ("share", "An equal share of the household's housing costs"): "B31a B31b",
    ("sharing", "The payment covers the share"): "B31a",
    ("short", "The payment misses the share"): "B31b",
    ("benefit", "Help from inside such a home doesn't count"): "B32a",
    ("owned", "All of it is taken to be the claimant's"): "B34a",
    ("owned", "An equal share, because both claim"): "B34b",
    ("benefit", "The status isn't on the list of qualified ones"): "B38",
    ("net_earnings", "Net earnings a month, from the profit for the year"): (
        "B41"
    ),
    ("benefit", "The facility rate"): "B44a",
    ("interest", "Interest on a countable account doesn't count"): "C1",
    ("net_rent", "Rent less the interest"): "C2",
    (
        "unearned",
        (
            "Unearned income never falls below zero, and the loss doesn't "
            "come off wages"
        ),
    ): ("C2"),
    ("benefit", "The general exclusion doesn't apply to it"): "C3",
    ("within", "Years since admission are within the limit"): "C5a C5b",
    ("benefit", "The exception has ended"): "C5a",
    ("unrounded", "Benefit before the minimum"): "C8",
    ("benefit", "Raised to the minimum"): "C8",
    ("before", "While food counted"): "C9",
    ("after", "Once food stopped counting"): "C9",
    ("benefit", "Neither is eligible"): "C10 C13",
    ("benefit", "Qualified, but parole isn't among the exceptions"): "C11",
    ("benefit", "Qualified, but not among the exceptions"): "C12",
    ("allocation", "Couple rate less individual rate"): "D1 D2 D4 D5 D7 D8",
    ("left", "Spouse's income after the child's allocation"): "D1",
    (
        "too_little",
        "What is left doesn't exceed the threshold, so nothing is deemed",
    ): ("D1"),
    (
        "unearned",
        "Unearned income after the allocation and general exclusion",
    ): ("D2"),
    (
        "benefit",
        (
            "Benefit at the couple rate, but no more than without the "
            "spouse's income"
        ),
    ): ("D2 D3 D4"),
    ("unearned", "Unearned income after the general exclusion"): "D3 D4",
    (
        "within",
        (
            "The sponsored person is still subject to sponsor deeming, so "
            "there is an allocation"
        ),
    ): ("D4 D7"),
    ("left", "Spouse's wages after the sponsored person's allocation"): "D4",
    (
        "unearned",
        (
            "Parents' unearned income after the brother's allocation and "
            "general exclusion"
        ),
    ): ("D5"),
    ("earned", "Parents' earned income after its exclusion, then half"): "D5",
    ("deemed", "What passes to the child"): "D5 D6 D7 D8 D10",
    ("countable", "After the child's own general exclusion"): "D5 D6 D7 D8",
    (
        "left",
        (
            "Parent's income after the general exclusion and the parent's "
            "allocation"
        ),
    ): ("D6"),
    (
        "left",
        "Parent's income after both allocations and the general exclusion",
    ): ("D7"),
    ("unearned", "Parents' unearned income after two allocations"): "D8",
    ("left", "Parents' wages after the rest of the allocations"): "D8",
    ("earned", "After both exclusions, then half"): "D8",
    ("spouse_benefit", "The blind spouse"): "D9",
    (
        "child_benefit",
        "The spouse stays eligible, so nothing passes to the child",
    ): ("D9"),
    ("spouse_benefit", "The disabled spouse, never below zero"): "D10",
    ("child_countable", "After the child's general exclusion"): "D10",
    ("child_benefit", "The child"): "D10",
    ("benefit", "The spouse's pension isn't deemed"): "D18",
    ("summer_excluded", "Student exclusion in each summer month"): "D22",
    ("summer", "June to August: the rest after both exclusions, then half"): (
        "D22"
    ),
    ("september_excluded", "September, with room left in the year"): "D22",
    ("september", "Nothing is left to count"): "D22",
    ("october_excluded", "October, up to the yearly limit"): "D22",
    ("october", "The rest after both exclusions, then half"): "D22",
    ("benefit", "Neither aged, blind nor disabled"): "E1",
    ("deemed", "Income counted for SNAP isn't deemed"): "E7a",
    (
        "benefit",
        "Benefit at the couple rate, but no more than the individual rate",
    ): ("E7b"),
    ("fund", "A fund reachable only by leaving the job isn't a resource"): (
        "E19"
    ),
    ("federal", "Federal benefit"): "F1",
    ("total", "With the full supplement"): "F1",
    ("excess", "Income above the federal rate"): "F2",
    ("total", "The excess comes off the supplement"): "F2",
    (
        "countable",
        "Earned income after the exclusions and the work expense, then half",
    ): ("F8"),
    (
        "deemed",
        "Sponsor's income after the sponsor's and spouse's allocations",
    ): ("F11"),
    ("countable", "After the general exclusion"): "F11",
    ("benefit", "Not eligible while in a public institution"): "F13",
    ("benefit", "Not resident in the United States for SSI"): "F16",
    ("working", "Never below zero"): "F23",
    ("after", "Months without wages"): "F23",
    ("counted", "Both receipts less the exclusion for the quarter"): "F30",
    ("aid", "The aid is excluded whole"): "F31",
    (
        "bar_over",
        "Years since becoming a permanent resident reach the bar's length",
    ): ("F32"),
    ("benefit", "The five-year bar still applies"): "F32",
    ("within", "Years since admission as a refugee are within the limit"): (
        "F33"
    ),
}
# Every step's name and expression, with its rows. A row takes its steps in the
# order of this table. In some rows the arithmetic would still pass if two
# steps traded names or expressions.
EXPRESSIONS = {
    ("month", "2400 / 12"): "A1",
    ("received", "200 - 20"): "A2b",
    ("presumed", "individual_rate / 3 + general_exclusion"): (
        "A5 A15 B20 B22 B23 B25 B33 C9 C13"
    ),
    ("presumed", "couple_rate / 3 + general_exclusion"): "B16 B17 C7",
    ("joint", "400 + 200 - general_exclusion"): "A14",
    ("joint", "120 + presumed - general_exclusion"): "B20",
    ("joint", "1510 - general_exclusion"): "B37",
    ("joint", "1600 - general_exclusion"): "C10",
    ("joint", "1300 + presumed - general_exclusion"): "C13",
    ("subsidy", "min(presumed, 410) - 280"): "A15",
    ("unused", "general_exclusion - 12"): "B4",
    ("loss", "-1200 / 12"): "B7 B8",
    ("business", "352 >= presumed"): "B25",
    ("reduced", "50 > facility_percent"): "B27",
    ("enough_quarters", "40 >= quarters_needed"): "B28a B28c F32",
    ("enough_quarters", "39 >= quarters_needed"): "B28b",
    ("enough_quarters", "8 >= quarters_needed"): "F33",
    ("bar_over", "2026 - 2010 >= bar_years"): "B28c",
    ("bar_over", "2026 - 2023 >= bar_years"): "F32",
    ("net_rent", "500 - 200"): "B30",
    ("net_rent", "50 - 150"): "C2",
    ("share", "900 / 3"): "B31a B31b",
    ("sharing", "300 >= share"): "B31a",
    ("short", "200 < share"): "B31b",
    ("owned", "3000"): "B34a",
    ("owned", "3000 / 2"): "B34b",
    ("net_earnings", "6000 * self_employment_share / 12"): "B41",
    ("interest", "5 - 5"): "C1",
    ("within", "2026 - 2018 < refugee_years"): "C5a",
    ("within", "2026 - 2023 < refugee_years"): "C5b F33",
    ("within", "2026 - 2024 < sponsor_years"): "D4 D7",
    ("allocation", "couple_rate - individual_rate"): "D1 D2 D4 D5 D7 D8",
    ("summer_excluded", "min(2540, student_month)"): "D22",
    (
        "summer",
        "(2540 - summer_excluded - general_exclusion - earned_exclusion) / 2",
    ): "D22",
    (
        "september_excluded",
        "min(1270, student_month, student_year - 3 * summer_excluded)",
    ): "D22",
    (
        "september",
        (
            "max(1270 - september_excluded - general_exclusion - "
            "earned_exclusion, 0) / 2"
        ),
    ): "D22",
    (
        "october_excluded",
        (
            "min(1270, student_month, student_year - 3 * summer_excluded - "
            "september_excluded)"
        ),
    ): "D22",
    (
        "october",
        "(1270 - october_excluded - general_exclusion - earned_exclusion) / 2",
    ): "D22",
    ("fund", "5000 - 5000"): "E19",
    ("within_limit", "2000 <= resource_limit"): "B10a",
    ("within_limit", "2001 <= resource_limit"): "B10b",
    ("within_limit", "1500 + 1500 <= couple_resource_limit"): "B14a",
    ("within_limit", "1500 + 1501 <= couple_resource_limit"): "B14b",
    ("within_limit", "owned <= resource_limit"): "B34a B34b",
    ("within_limit", "1500 <= resource_limit"): "B36",
    ("within_limit", "1900 <= resource_limit"): "B44a B44b C6",
    ("within_limit", "1000 <= couple_resource_limit"): "D19",
    ("within_limit", "50000 <= resource_limit"): "E18",
    ("within_limit", "fund <= resource_limit"): "E19",
    ("within_limit", "2500 <= resource_limit"): "F17",
    ("counted", "50 + 100 - infrequent_exclusion"): "F30",
    ("aid", "200 - 200"): "F31",
    ("p1_benefit", "individual_rate - (500 - general_exclusion)"): "B29",
    ("p2_benefit", "individual_rate"): "B29",
    ("countable", "(month - general_exclusion - earned_exclusion) / 2"): "A1",
    ("countable", "200 - general_exclusion"): "A2a B39",
    ("countable", "received - general_exclusion"): "A2b",
    ("countable", "205 - general_exclusion"): "A3",
    ("countable", "320 + 151 - general_exclusion"): "A4",
    ("countable", "200 + presumed - general_exclusion"): "A5",
    ("countable", "225 - general_exclusion"): "A7",
    ("countable", "500 - general_exclusion"): "A8a B2 E17 E26",
    ("countable", "250 - general_exclusion"): "A8b",
    ("countable", "400 - general_exclusion"): "A9",
    ("countable", "240 - general_exclusion"): "A10 A12",
    ("countable", "400 + 200 - general_exclusion"): "A11 A13",
    ("countable", "subsidy - general_exclusion"): "A15",
    ("countable", "max(15 - general_exclusion, 0)"): "B3",
    ("countable", "(400 - unused - earned_exclusion) / 2"): "B4",
    ("countable", "(485 - general_exclusion - earned_exclusion) / 2"): "B6",
    ("countable", "320 - general_exclusion"): "B7",
    ("countable", "(485 + loss - general_exclusion - earned_exclusion) / 2"): (
        "B8"
    ),
    ("countable", "1012 - general_exclusion"): "B9a",
    ("countable", "1014 - general_exclusion"): "B9b",
    ("countable", "500 + 300 - general_exclusion"): "B12",
    ("countable", "(285 + 285 - general_exclusion - earned_exclusion) / 2"): (
        "B13"
    ),
    ("countable", "120 + presumed - general_exclusion"): "B16 B22 B33",
    ("countable", "120 + min(presumed, 200) - general_exclusion"): "B17 B23",
    ("countable", "50 - general_exclusion"): "B18",
    ("countable", "120 - general_exclusion"): "B24 B25 C6",
    ("countable", "40 - general_exclusion"): "B26",
    ("countable", "net_rent - general_exclusion"): "B30",
    ("countable", "900 - general_exclusion"): "B40",
    (
        "countable",
        "(net_earnings - general_exclusion - earned_exclusion) / 2",
    ): "B41",
    ("countable", "120 + interest - general_exclusion"): "C1",
    ("countable", "presumed - general_exclusion"): "C7 C9",
    ("countable", "1013.50 - general_exclusion"): "C8",
    ("countable", "(605 - general_exclusion - earned_exclusion) / 2"): "D9",
    ("countable", "(1065 - general_exclusion - earned_exclusion) / 2"): "D10",
    ("countable", "1500 - general_exclusion"): "E7b",
    ("countable", "1013 - general_exclusion"): "F1",
    ("countable", "1120 - general_exclusion"): "F2",
    ("countable", "(885 - general_exclusion - earned_exclusion - 100) / 2"): (
        "F8"
    ),
    ("countable", "(4000 - general_exclusion - earned_exclusion) / 2"): "F23",
    ("eligible", "countable <= individual_rate"): "A12",
    ("eligible", "joint <= couple_rate"): "A14 B20 B37 C10 C13",
    ("unrounded", "individual_rate - countable"): "C8",
    ("before", "individual_rate - countable"): "C9",
    ("federal", "individual_rate - countable"): "F1",
    ("excess", "countable - individual_rate"): "F2",
    ("total", "federal + california_aged_supplement"): "F1",
    ("total", "california_aged_supplement - excess"): "F2",
    ("working", "max(individual_rate - countable, 0)"): "F23",
    ("after", "individual_rate"): "C9 F23",
    (
        "facility_benefit",
        "max(facility_rate - (400 - general_exclusion), 0)",
    ): "A14",
    ("facility_benefit", "facility_rate"): "B19 B20",
    ("facility_benefit", "max(facility_rate - joint, 0)"): "B37",
    ("reduction", "individual_rate / 3"): "A6 B19 B21 B31b B32b",
    ("reduction", "couple_rate / 3"): "B15",
    ("home_benefit", "individual_rate - (200 - general_exclusion)"): "A14",
    ("home_benefit", "individual_rate - reduction"): "B19",
    ("home_benefit", "individual_rate - joint"): "B20",
    ("home_benefit", "individual_rate"): "B37",
    ("spouse_benefit", "min(couple_rate - countable, individual_rate)"): "D9",
    ("spouse_benefit", "max(couple_rate - countable, 0)"): "D10",
    ("countable", "200 - general_exclusion + reduction"): "A6",
    ("countable", "120 - general_exclusion + reduction"): "B15 B21",
    ("couple_benefit", "couple_rate - countable"): (
        "A4 A7 A9 A11 A13 B12 B13 B15 B16 B17 C7 E26"
    ),
    ("couple_benefit", "facility_couple_rate - countable"): "B18",
    ("earned", "(500 - earned_exclusion) / 2"): "A10",
    ("earned", "max(40 - earned_exclusion, 0) / 2"): "B5",
    ("countable", "600 - general_exclusion"): "B5",
    ("unearned", "max(net_rent, 0)"): "C2",
    ("unearned", "252 - allocation - general_exclusion"): "D2",
    ("unearned", "365 - allocation - general_exclusion"): "D5",
    ("unearned", "max(350 - 2 * allocation, 0)"): "D8",
    ("left", "252 - allocation"): "D1",
    ("left", "405 - allocation"): "D4",
    ("left", "542 - general_exclusion - individual_rate"): "D6",
    ("left", "924 - allocation - general_exclusion - individual_rate"): "D7",
    ("left", "1525 - (2 * allocation - 350)"): "D8",
    ("too_little", "left <= allocation"): "D1",
    ("unearned", "100 - general_exclusion"): "D3 D4",
    ("earned", "(401 - earned_exclusion) / 2"): "D2",
    ("earned", "(201 - earned_exclusion) / 2"): "D3",
    ("earned", "(left - earned_exclusion) / 2"): "D4",
    ("earned", "(1165 - earned_exclusion) / 2"): "D5",
    ("earned", "(left - general_exclusion - earned_exclusion) / 2"): "D8",
    ("deemed", "unearned + earned - couple_rate"): "D5 D8",
    ("deemed", "left / 2"): "D6 D7",
    ("deemed", "countable - couple_rate"): "D10",
    ("deemed", "1500 - 1500"): "E7a",
    ("deemed", "1919.50 - individual_rate - individual_rate / 2"): "F11",
    ("countable", "(1000 - general_exclusion - earned_exclusion) / 2"): "C2",
    ("countable", "deemed - general_exclusion"): "D5 D6 D7 D8 F11",
    ("child_countable", "max(deemed - general_exclusion, 0)"): "D10",
    ("benefit", "individual_rate - countable"): (
        "A1 A2a A2b A3 A5 A6 A8a A8b A15 B2 B3 B4 B6 B7 B8 B9a B9b B21 B22 "
        "B23 B24 B25 B30 B33 B39 B40 B41 C1 C2 C6 D5 D6 D7 D8 E17 F8 F11"
    ),
    ("benefit", "couple_benefit / 2"): (
        "A4 A7 A9 A11 A13 B12 B13 B15 B16 B17 B18 C7 E26"
    ),
    ("benefit", "individual_rate - countable - earned"): "A10 B5",
    ("benefit", "max(facility_rate - countable, 0)"): "A12",
    ("benefit", "individual_rate"): (
        "B1 B10a B27 B28a B28c B31a B32a B34b B35 B36 B42 B43 B44b C5b D1 "
        "D18 E2 E19 F33"
    ),
    ("benefit", "0"): (
        "B10b B14b B28b B34a B38 C5a C10 C11 C12 C13 E1 E18 F13 F16 F17 F32"
    ),
    ("benefit", "couple_rate / 2"): "B11 B14a",
    ("benefit", "facility_rate - countable"): "B26",
    ("benefit", "individual_rate - reduction"): "B31b B32b",
    ("benefit", "facility_rate"): "B44a",
    ("benefit", "individual_rate - 300"): "C3",
    ("benefit", "max(unrounded, minimum_payment)"): "C8",
    ("benefit", "min(couple_rate - unearned - earned, individual_rate)"): "D2",
    (
        "benefit",
        "min(couple_rate - unearned - earned, individual_rate - unearned)",
    ): "D3 D4",
    ("benefit", "individual_rate - deemed"): "E7a",
    ("benefit", "min(couple_rate - countable, individual_rate)"): "E7b",
    ("benefit", "individual_rate - aid"): "F31",
    ("child_benefit", "individual_rate"): "D9",
    ("child_benefit", "individual_rate - child_countable"): "D10",
}
# How each blind reader's answer differed, and what settled it.
READINGS = {
    "first_blind_reading": {
        "A9": {
            "difference": (
                "The reader left open whether the two are a couple, because "
                "their sexes and kinship weren't given: 315.50 each if they "
                "are, 294 and 674 if they aren't."
            ),
            "clause": "20 CFR 416.1806(a)(3)",
            "changed_fact": (
                "The facts now say that the two aren't related, and that one "
                "is a man and the other a woman."
            ),
        },
        "B15": {
            "difference": (
                "The reader treated the couple as a public assistance "
                "household of their own, because each spouse lives with "
                "someone else on SSI. That ends the one-third reduction."
            ),
            "clause": (
                "20 CFR 416.1142(a), as in effect before 30 September 2024: "
                "every member had to receive a listed payment, and the cousin "
                "receives none."
            ),
            "changed_fact": "The year is now 2023. It was 2026.",
        },
        "B19": {
            "difference": (
                "The reader treated the sister's home as a public assistance "
                "household, because p1 is on SSI and only temporarily away. "
                "That ends p2's one-third reduction."
            ),
            "clause": (
                "20 CFR 416.1142(a), as in effect before 30 September 2024: "
                "every member had to receive a listed payment, and the sister "
                "receives none."
            ),
            "changed_fact": "The year is now 2023. It was 2026.",
        },
        "B27": {
            "difference": (
                "The reader followed the statute, which names no share, over "
                "the regulation, which asks for more than 50 percent."
            ),
            "clause": "20 CFR 416.414(a)",
            "changed_fact": (
                "A charity now pays the other half. Before, the nursing home "
                "wrote it off, which left Medicaid as the only payer."
            ),
        },
        "B31a": {
            "difference": (
                "The reader left the answer open, because the costs mixed "
                "housing with food and the facts didn't say who provided the "
                "meals."
            ),
            "clause": "20 CFR 416.1133(c) counts shelter costs only.",
            "changed_fact": (
                "The facts now give the housing costs alone, p1's payment "
                "toward them, and who provides the meals."
            ),
        },
        "B31b": {
            "difference": (
                "The reader left the answer open, because the costs mixed "
                "housing with food and the facts didn't say who provided the "
                "meals: 994 if p1 pays a full share of the housing, 1988/3 if "
                "not and the friends provide every meal, and otherwise a "
                "figure that depends on the shortfall."
            ),
            "clause": "20 CFR 416.1133(c) counts shelter costs only.",
            "changed_fact": (
                "The facts now give the housing costs alone, p1's payment "
                "toward them, and who provides the meals."
            ),
        },
        "C9": {
            "difference": (
                "The reader agreed on January to August and left September "
                "open, because the rule changed on its last day."
            ),
            "changed_fact": (
                "The question now leaves September out. No SSA text we found "
                "settles it."
            ),
        },
        "D4": {
            "difference": (
                "The reader left open whether the sponsored person is subject "
                "to sponsor deeming, and so whether there is an allocation: "
                "256 with one, 254 without."
            ),
            "clause": (
                "20 CFR 416.1163(c)(1) gives the allocation for a person 'who "
                "is sponsored by and who has income deemed from' the spouse. "
                "Those words don't say what happens when nothing is deemed. "
                "Example 4 in 416.1163(g) has the same incomes and makes the "
                "allocation without asking."
            ),
            "changed_fact": (
                "The facts now give the affidavit, the admission date and the "
                "absence of any exception."
            ),
        },
        "D7": {
            "difference": (
                "The reader left open whether the sponsored person is subject "
                "to sponsor deeming, and so whether there is an allocation: "
                "306.50 each with one, 201 each without."
            ),
            "clause": (
                "20 CFR 416.1165(c) gives the allocation for people who 'have "
                "been sponsored by and have income deemed from' the parent. "
                "Those words don't say what happens when nothing is deemed. "
                "Example 3 in 416.1165(h) has the same income and makes the "
                "allocation without asking."
            ),
            "changed_fact": (
                "The facts now give the affidavit, the admission date and the "
                "absence of any exception."
            ),
        },
        "F8": {
            "difference": (
                "The reader left the answer open, because the facts didn't "
                "name the transport: 644 for a hired ride, 594 if the cost "
                "doesn't qualify, and another figure for a mileage allowance."
            ),
            "clause": "20 CFR 416.976(c)(6)(iii)(B)",
            "changed_fact": (
                "The facts now say that p1 pays for taxi rides and why."
            ),
        },
        "F30": {
            "difference": (
                "The reader left the answer open: 40 if the interest is first "
                "excluded as interest on a countable resource, 90 if it "
                "isn't, and 0 if the tickets are personal effects."
            ),
            "clause": (
                "20 CFR 416.1124(a) applies the exclusions in the order "
                "listed, and (c)(6) comes before (c)(22). POMS SI 00810.410 "
                "H.1 applies the exclusion only to income that no other "
                "exclusion covers, which gives 40. Example F.1 in the same "
                "section has these receipts and prints 90, and it counts the "
                "tickets."
            ),
            "changed_fact": (
                "The facts now give the amount lent and say that p1 held the "
                "loan until July."
            ),
        },
    },
    "second_blind_reading": {
        "A9": {
            "difference": (
                "The reader left open whether the two are a couple, because "
                "their sexes weren't given. The statute and the regulation "
                "speak of the opposite sex, and the manual covers any couple: "
                "315.50 each as a couple, 294 and 674 if they aren't one."
            ),
            "clause": "20 CFR 416.1806(a)(3)",
            "changed_fact": (
                "The facts now say that p1 is a man and p2 is a woman."
            ),
        },
        "B27": {
            "difference": (
                "The reader followed the statute, which names no share, over "
                "the regulation, which asks for more than 50 percent. The "
                "reader noted that the regulation gives 994."
            ),
            "clause": (
                "20 CFR 416.414(a) asks for more than 50 percent, and our "
                "answer follows it. 42 U.S.C. 1382(e)(1)(B) can also be read "
                "the reader's way. The facts didn't change."
            ),
        },
        "B31a": {
            "difference": (
                "p1 then paid 285 toward a share of 300. The reader followed "
                "the regulation, which asks for the whole share, over the "
                "manual, which accepts a payment within 20 dollars of it."
            ),
            "clause": "20 CFR 416.1133(a)",
            "changed_fact": "p1 now pays the whole share, 300.",
        },
    },
}


def texts_in(answers):
    """What each row says of the law, its steps and the blind readings."""
    return {
        row["key"]: {
            "clauses": row["clauses"],
            "steps": {(step["name"], step["says"]) for step in row["steps"]},
            "expressions": [
                (step["name"], step["expression"]) for step in row["steps"]
            ],
            "readings": {
                reading: {
                    name: words
                    for name, words in row[reading].items()
                    if name != "answers"
                }
                for reading in BLIND_READINGS
                if reading in row
            },
        }
        for row in answers["rows"]
    }


def texts_expected():
    """The same, from the tables above and the law of the sponsor row."""
    clauses = {key: law.split("; ") for key, law in CLAUSES.items()}
    expected = {
        key: {
            "clauses": law,
            "steps": set(),
            "expressions": [],
            "readings": {},
        }
        for key, law in (clauses | {"F11": SPONSOR_LAW["clauses"]}).items()
    }
    for said, keys in STEP_WORDS.items():
        for key in keys.split():
            expected[key]["steps"].add(said)
    for said, keys in EXPRESSIONS.items():
        for key in keys.split():
            expected[key]["expressions"].append(said)
    for reading, rows in READINGS.items():
        for key, words in (rows | {"F11": SPONSOR_LAW[reading]}).items():
            expected[key]["readings"][reading] = words
    return expected


def rows_saying_otherwise(answers):
    found, expected = texts_in(answers), texts_expected()
    assert found.keys() == expected.keys()
    return {key for key, said in found.items() if said != expected[key]}


OLDER = ", as in effect before 30 September 2024"


def test_the_law_the_steps_and_the_readings_are_worded_as_above():
    assert not rows_saying_otherwise(ANSWERS)
    assert AMOUNT_LAW == {
        name: (amount["amount"], amount["clause"])
        for name, amount in ANSWERS["amounts"].items()
    }


@pytest.mark.parametrize(
    ("key", "place", "old", "new"),
    [
        ("C10", "clauses", "416.1801(c)", "416.1801(a)"),
        ("B19", "clauses", f"1149(c)(1)(i){OLDER}", "1149(c)(1)(i)"),
        ("B41", "clauses", "411(a)(11)", "411(a)(12)"),
        ("F2", "clauses", ', "20 CFR 416.2025(c)"', ""),
        ("F32", "clauses", "62 FR 45284", "62 FR 45248"),
        ("A11", "clauses", ', "20 CFR 416.502"', ""),
        ("B44a", "clauses", ', "20 CFR 416.1149(c)(1)(i)"', ""),
        ("A8b", "clauses", "416.1830(a)", "416.1830(b)"),
        ("D4", "steps", "an allocation", "an allocation, even if none"),
        ("D7", "steps", "still subject", "no longer subject"),
        ("C13", "steps", "Neither is eligible", "Only p2 is eligible"),
        ("B31b", "steps", "200 < share", "200 <= share"),
        ("B10a", "steps", "2000 <= resource", "2000 < resource"),
        ("B27", "second_blind_reading", "follows it.", "follows the manual."),
        ("D7", "first_blind_reading", "Example 3 in", "Example 4 in"),
        ("C9", "first_blind_reading", "leaves September", "keeps September"),
    ],
)
def test_a_change_to_the_law_a_step_or_a_reading_is_noticed(
    key, place, old, new
):
    answers = copy.deepcopy(ANSWERS)
    row = answer(answers, key)
    text = json.dumps(row[place])
    assert text.count(old) == 1
    row[place] = json.loads(text.replace(old, new))
    assert rows_saying_otherwise(answers) == {key}


# Which step answers each question, in the rows that need more than one. The
# loader would accept the answers of two people, or of two periods, exchanged.
ANSWERED_BY = {
    "A14": {
        "p1 every month": "facility_benefit",
        "p2 every month": "home_benefit",
    },
    "B19": {
        "p1 every month": "facility_benefit",
        "p2 every month": "home_benefit",
    },
    "B20": {
        "p1 every month": "facility_benefit",
        "p2 every month": "home_benefit",
    },
    "B29": {"p1 every month": "p1_benefit", "p2 every month": "p2_benefit"},
    "B37": {
        "p1 every month": "facility_benefit",
        "p2 every month": "home_benefit",
    },
    "C9": {
        "p1 January to August": "before",
        "p1 October to December": "after",
    },
    "D9": {
        "p1 every month": "spouse_benefit",
        "p3 every month": "child_benefit",
    },
    "D10": {
        "p1 every month": "spouse_benefit",
        "p3 every month": "child_benefit",
    },
    "D22": {
        "p1 June to August": "summer",
        "p1 September": "september",
        "p1 October": "october",
    },
    "F23": {"p1 January to June": "working", "p1 July to December": "after"},
}


def test_each_answer_goes_to_its_own_person_and_months():
    steps = {
        key: {
            f"{item['person']} {item['months']}": item["step"]
            for item in row["answers"]
        }
        for key, row in ROW.items()
    }
    assert {
        key: said for key, said in steps.items() if len(set(said.values())) > 1
    } == ANSWERED_BY


def test_each_note_on_a_noncitizen_names_the_exceptions_ruled_out():
    ruled_out = {
        key
        for key, row in ROW.items()
        if "runner" in row and "August 1996" in str(BY_KEY[key].facts)
    }
    noncitizens = {
        key
        for key, row in ROW.items()
        if "runner" in row
        for person in row["runner"]["people"]
        if "immigration_status" in person["inputs"]
    }
    assert ruled_out == noncitizens
    assert {key: ROW[key]["note"] for key in ruled_out} == STATUS_NOTES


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
    "blind reading of false for dollars": (
        lambda f, a: answer(a, "B27")["first_blind_reading"]["answers"][
            0
        ].update(answer=False),
        "isn't an exact amount",
    ),
    "blind reading that agrees": (
        lambda f, a: answer(a, "B27")["first_blind_reading"]["answers"][
            0
        ].update(answer="994"),
        "only where it differs",
    ),
    "blind reading with nothing to settle it": (
        lambda f, a: [
            answer(a, "B27")["first_blind_reading"].pop(name)
            for name in ("clause", "changed_fact")
        ],
        "what settled the difference",
    ),
    "blind reading of another question": (
        lambda f, a: answer(a, "B27")["first_blind_reading"]["answers"][
            0
        ].update(person="p2"),
        "doesn't ask",
    ),
    "blind reading given twice": (
        lambda f, a: answer(a, "B27")["first_blind_reading"]["answers"].append(
            dict(answer(a, "B27")["first_blind_reading"]["answers"][0])
        ),
        "Duplicate answer",
    ),
    "second blind reading that agrees": (
        lambda f, a: answer(a, "B27")["second_blind_reading"]["answers"][
            0
        ].update(answer="994"),
        "only where it differs",
    ),
    "blind reading hidden by a space": (
        lambda f, a: answer(a, "B27")["first_blind_reading"]["answers"][
            0
        ].update(months="every month ", answer="994"),
        "a question needs words",
    ),
    "blind reading of a question reworded without a word": (
        lambda f, a: (
            answer(a, "C9")["first_blind_reading"].pop("changed_fact"),
            answer(a, "C9")["first_blind_reading"].update(clause="Invented"),
        ),
        "what changed the question",
    ),
    "clause given twice": (
        lambda f, a: answer(a, "B1")["clauses"].append(
            answer(a, "B1")["clauses"][0]
        ),
        "Duplicate clause",
    ),
    "refusal that names an input twice": (
        lambda f, a: a["refusals"]["interest"]["inputs"].append(
            "interest_income"
        ),
        "Duplicate input in refusal interest",
    ),
    "refusal with no name": (
        lambda f, a: a["refusals"].update({"": a["refusals"]["interest"]}),
        "needs a name",
    ),
    "kind of income with no name": (
        lambda f, a: f["kinds"]["monthly_income"].update({"": "Invented"}),
        "isn't a name",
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
# A row may state none of these, each with its own kind of nothing.
MAY_BE_EMPTY = {
    ("balances", "{}"),
    ("circumstances", "[]"),
    ("inputs", "{}"),
    ("monthly_income", "{}"),
    ("retirement_accounts", "[]"),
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
    assert allowed - {("work_quarters", "7")} <= MAY_BE_EMPTY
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
