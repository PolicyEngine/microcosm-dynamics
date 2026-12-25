"""Answers worked out by hand from the law, apart from the cases' files."""

import json
import math
from fractions import Fraction

import numpy as np
import pandas as pd
import pytest

from populace_dynamics import claiming
from populace_dynamics.ss import benefits, statutory_aime
from tests.known_answers import feed

PAY = feed.known("pay.json")
FAMILIES = feed.known("families.json")


def table_t():
    given = PAY.shared["table_T"]
    index = feed.by_year(given["wage_index_published"])
    index |= {year: 2_500.0 * (year - 1996) for year in range(2025, 2061)}
    percents = {2025: 2.8} | {y: 2 + y % 2 for y in range(2026, 2101)}
    params = feed.parameters(
        index, given["taxable_maximum_to_hand_in"], percents
    )
    return params, percents


def test_case_3_10_disabled_worker_by_hand():
    # 2012 to 2034 are 23 years; one in five drops out, 4: 19 count.
    # The index of 2033 is 92,500; 2034 stays at 95,000.
    total = 95_000 + 18 * 92_500
    average = total // (19 * 12)
    first, second = round(180 * 92_500 / 9779.44), round(
        1085 * 92_500 / 9779.44
    )
    tenths = Fraction(9, 10) * first + Fraction(32, 100) * (average - first)
    by_hand = math.floor(tenths * 10) / 10
    assert (average, first, second, by_hand) == (7719, 1703, 10263, 3457.8)
    params, _ = table_t()
    pay = {year: params.nawi[year] for year in range(2012, 2035)}
    got = statutory_aime.aime(pay, 1990, params, disability_year=2035)
    assert got == average
    assert benefits.pia(got, 2035, params) == by_hand


def test_a_family_that_no_case_has():
    # A PIA of 2,000 has a family maximum of 3,000. A wife and a child, each
    # with 1,000 before it, share the room of 1,000: 500 each.
    params = feed.parameters(
        FAMILIES.shared["wage_index"], FAMILIES.shared["taxable_maximum"]
    )
    rules = feed.law(params, feed.increases({}, after=0))
    he = ["he", "retirement", "2032-01", None, 2000, 2027, 1965]
    family = {
        "records": {"columns": feed.RECORD, "rows": [he + [0, 0, None, None]]},
        "beneficiaries": {
            "columns": feed.ROW,
            "rows": [
                ["wife", "he", "spouse", "2032-01", None, 0, None, None],
                ["child", "he", "child", "2032-01", None, 0, None, None],
            ],
        },
    }
    paid = {
        payment.person: payment.dollars
        for payment in feed.family_month(family, "2033-05", rules)
    }
    assert paid == {"he": 2000, "wife": 500, "child": 500}


def test_an_ordinary_worker_by_hand():
    # Born in June 1970, half the index from 22 to 61. Indexed to 2030
    # (85,000): 43,750 for 2031 and 34 years at 42,500.
    average = (43_750 + 34 * 42_500) // 420
    first = round(180 * 85_000 / 9779.44)
    amount = Fraction(9, 10) * first + Fraction(32, 100) * (average - first)
    assert (average, first) == (3544, 1565)
    level = Fraction(math.floor(amount * 10), 10)
    # 2, 3, 2, 3 and 2 percent from December 2032 to December 2036.
    for percent in (2, 3, 2, 3, 2):
        level = Fraction(math.floor(level * (100 + percent) / 10), 10)
    assert level == Fraction("2298.3")
    params, percents = table_t()
    pay = {year: params.nawi[year] / 2 for year in range(1992, 2032)}
    person = feed.Person("one", "1970-06-15", pay, claims_in="2037-06")
    got = feed.yearly_reader([person], 2037, params, percents)
    assert feed.near(got.monthly("one"), float(level))


def test_credits_stop_at_seventy():
    # Number 15 of case 2.3: full age in January 2027, claims in June 2030,
    # 41 months later; the 70th birthday is after 36.
    params, _ = table_t()
    got = [claiming.benefit_factor(804 + n, 1960, params) for n in (36, 41)]
    assert feed.near(got, [1.24, 1.24], 1e-9)


def test_near_at_its_edge():
    assert feed.near(110, 100, 10) and not feed.near(110.001, 100, 10)
    assert feed.near(28, 100, 6, 4) and not feed.near(28.001, 100, 6, 4)
    assert not feed.near({"a": 1, "b": 2}, {"a": 1})
    assert not feed.near(True, None) and not feed.near("1", 2)


def test_near_and_within_on_drawn_numbers():
    rng = np.random.default_rng(11)
    for _ in range(300):
        aim, tolerance = rng.uniform(-1e5, 1e5), rng.uniform(0, 1e3)
        c = int(rng.integers(1, 17))
        band = tolerance / math.sqrt(c)
        off = rng.uniform(-2, 2) * band
        good = bool(feed.near(aim / c + off, aim, tolerance, c))
        assert good == (abs(off) <= band), (aim, tolerance, c, off)
        low, high = sorted(int(n) for n in rng.integers(0, 60, 2))
        count = int(rng.integers(0, 60))
        assert bool(feed.within([count], [[low, high]])) == (
            low <= count <= high
        )


def test_each_chance_goes_to_its_sex_and_year():
    rng = np.random.default_rng(12)
    chance = {
        (sex, year): float(rng.uniform(0, 1))
        for sex in ("female", "male")
        for year in range(2026, 2046)
    }
    baseline = feed.InventedBaseline(
        table=lambda year: {
            sex: [chance[sex, year]] * 121 for sex in ("female", "male")
        }
    )
    for year in range(2026, 2046):
        people = pd.DataFrame(
            {
                "sex": rng.choice(["female", "male"], 15),
                "birth_year": rng.integers(year - 119, year - 1, 15),
            }
        )
        got = feed.chances_of_death(baseline, people, year)
        wanted = [chance[sex, year] for sex in people["sex"]]
        assert feed.near(list(got), wanted, 1e-9)


def test_moving_a_case_changes_no_award():
    """``first_award`` against the formula at the case's own dates."""
    params, percents = table_t()
    rng = np.random.default_rng(13)
    for _ in range(60):
        born = int(rng.integers(1965, 1999))
        claim = min(born + int(rng.integers(62, 68)), 2060)
        pay = {
            year: round(float(rng.uniform(0, 1.5)) * params.nawi[year], 2)
            for year in range(born + 22, claim + 1)
        }
        # The career table fills the year that lands on 2013 by itself.
        middle = 2013 + claim - 2019
        pay[middle] = (pay[middle - 1] + pay[middle + 1]) / 2
        person = feed.Person(
            "one", f"{born}-01-02", pay, claims_in=f"{claim}-01"
        )
        award = feed.first_award(person, params, percents)
        # The estimates count pay of the claim year (fault 52).
        average = statutory_aime.aime(pay, born, params)
        assert abs(award.aime - average) <= 1, (born, claim)
        amount = benefits.pia(award.aime, born + 62, params)
        assert feed.near(award.eligibility_pia, amount), (born, claim)


def _content(**check):
    base = {"id": "1", "step": 1, "today": "pass", "because": "", "new": []}
    checks = [base | {"fault": []} | check]
    return {"shared": {}, "cases": [{"id": "a", "checks": checks}]}


def test_what_the_brief_wants_refused():
    refused = pytest.raises(feed.KnownAnswerError)
    with refused:
        feed.Known("x", _content(today="maybe"))
    known = feed.Known("x", _content())
    with pytest.raises(feed.KnownAnswerError):
        known("2")
    known("1")
    with pytest.raises(feed.KnownAnswerError):
        known("1")
    forgotten = feed.Known("x", _content(today="fail", fault=[1]))
    with pytest.raises(AssertionError):
        forgotten.the_rest()(None)
    with pytest.raises(feed.KnownAnswerError):
        feed.people(2026, {"sex": "male", "birth_year": [1965], "pay": 1})
    with pytest.raises(feed.KnownAnswerError):
        feed.deaths_by([{"sex": "male", "year": 1, "ages": [1, 2]}])


def test_the_numbers_of_checks():
    count = {}
    for path in sorted(feed.CASES.glob("*.json")):
        for case in json.loads(path.read_text())["cases"]:
            for check in case["checks"]:
                count[check["today"]] = count.get(check["today"], 0) + 1
    print(count)
    assert sum(count.values()) == 161
