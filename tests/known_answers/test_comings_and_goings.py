"""Births, arrivals and departures, against known answers."""

from fractions import Fraction

import pytest

from populace_dynamics.ss import benefits, statutory_aime
from populace_dynamics.track_b import gross_benefits as gross
from tests.known_answers import feed

known = feed.known("comings_and_goings.json")


@pytest.fixture(scope="module")
def flat():
    """The wage tables that the cases share, with no increases."""
    given = known.shared["wage_tables"]
    params = feed.parameters(given["wage_index"], given["taxable_maximum"])
    return feed.law(params, feed.increases({}, after=given["increases"]))


@known("5.6c")
def test_years_abroad_count_in_the_average(case, check, flat):
    params = flat.params
    (row,) = (r for r in feed.rows(case["people"]) if r["name"] == "Omar")
    text = "30,000 in 2027, 60,000 a year 2028 to 2048"
    assert row["pay_here"] == text
    pay = {2027: 30_000} | dict.fromkeys(range(2028, 2049), 60_000)
    born = feed.year_and_month(row["born"])[0]
    average = statutory_aime.aime(pay, born, params)
    got = {
        "average": average,
        "pia": benefits.pia(average, born + 62, params),
        "bend_points_2049": params.bend_points(2049),
    }
    assert feed.near(got, {name: case["expected"][name] for name in got})


def _family_5_10(average, pia, *children):
    """Tess, and children from the month after birth to the one before 18."""
    first_benefit = "2030-12"
    return {
        "records": {
            "columns": feed.RECORD,
            "rows": [
                [
                    "Tess",
                    "disability",
                    first_benefit,
                    None,
                    pia,
                    2030,
                    2000,
                    0,
                    0,
                    average,
                    None,
                ]
            ],
        },
        "beneficiaries": {
            "columns": feed.ROW,
            "rows": [
                [name, "Tess", "child", first, last, 0, None, None]
                for name, first, last in children
            ],
        },
    }


@known("5.10a")
def test_children_of_a_disabled_worker(case, check, flat):
    params, expected = flat.params, case["expected"]
    pay = dict.fromkeys(range(2022, 2030), 36_000)
    average = statutory_aime.aime(pay, 2000, params, disability_year=2030)
    pia = benefits.pia(average, 2030, params)
    assert feed.near(average, expected["average"])
    assert feed.near(pia, expected["pia"])
    assert feed.near(
        gross.disability_family_maximum(Fraction(str(pia)), average),
        expected["family_maximum"],
    )
    first = ("first child", expected["first_month"], expected["last_month"])
    # Born in March 2035, so the first whole month of life is April.
    second = ("second child", "2035-04", "2053-02")
    one = _family_5_10(average, pia, first)
    two = _family_5_10(average, pia, first, second)
    paid = {
        payment.person: payment.dollars
        for payment in feed.family_month(two, "2035-04", flat)
    }
    each = expected["child_a_month"]["two, each from 2035-04"]
    alone = expected["Tess_a_month_from_2030_12"]
    assert feed.near(
        paid, {"Tess": alone, "first child": each, "second child": each}
    )
    (before,) = feed.family_month(one, "2030-12", flat)
    assert feed.near(before.dollars, alone)
    got = {"Tess": [], "children": []}
    for family, year in (
        (one, 2032),
        (one, 2033),
        (one, 2034),
        (one, 2035),
        (two, 2035),
    ):
        sums = feed.family_sums(family, feed.months_of(year), flat, "person")
        got["Tess"].append(sums.pop("Tess"))
        got["children"].append(sum(sums.values()))
    for row in expected["by_year"]["rows"]:
        assert feed.near(got[row[0]], row[1:], at=row[0])
    months = [
        payment.dollars
        for month in feed.months("2032-01", "2050-12")
        for payment in feed.family_month(one, month, flat)
        if payment.person == "first child"
    ]
    assert set(months) == {expected["child_a_month"]["one"]}
    assert feed.near(len(months), expected["first_child_months"])
    assert feed.near(sum(months), expected["first_child_all"])


test_the_rest = known.the_rest()
