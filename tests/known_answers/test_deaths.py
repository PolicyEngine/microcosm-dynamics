"""Deaths, chances of death and survivors, against known answers."""

import pandas as pd

from tests.known_answers import feed

known = feed.Known("deaths.json")


@known("1.6b")
def test_everybody_ages_half_a_year_on_average_in_a_year(case, check):
    """A table goes by exact age, and birthdays spread over the year."""
    # The case's formula: one in (top - x), and certain death at the end.
    top = {"male": 100, "female": 110}
    baseline = feed.InventedBaseline(
        table=lambda year: {
            sex: [1 / (end - x) if x < end - 1 else 1.0 for x in range(121)]
            for sex, end in top.items()
        }
    )
    ages = {
        sex: [*range(case["tolerance"]["chance_up_to_age"][sex] + 1), end - 1]
        for sex, end in top.items()
    }
    # The rule in the case's ``expected``: 1/(99.5 - x) and 1/(109.5 - x).
    expected = {
        f"{sex} {x}": 1 / (end - 0.5 - x) if x < end - 1 else 1.0
        for sex, end in top.items()
        for x in ages[sex]
    }
    for year in case["expected"]["years"]:
        people = pd.DataFrame(
            {"sex": sex, "birth_year": year - 1 - x}
            for sex in top
            for x in ages[sex]
        )
        got = feed.chances_of_death(baseline, people, year)
        assert feed.near(
            dict(zip(expected, got, strict=True)),
            expected,
            case["tolerance"]["chance"],
        )


@known("1.8a")
def test_the_published_table_gives_each_group_its_chance(case, check):
    groups = {group["name"]: group for group in case["people"]["groups"]}
    years = case["tables"]["years"]
    cells = case["tables"]["q_at_the_age_on_31_december_before_and_one_higher"]

    def table(year):
        chances = {"male": [0.0] * 121, "female": [0.0] * 121}
        for name, group in groups.items():
            age = year - 1 - group["born"]
            pair = cells[name][years.index(year)]
            chances[group["sex"]][age : age + 2] = pair
        return chances

    baseline = feed.InventedBaseline(table=table)
    people = pd.DataFrame(
        {"sex": group["sex"], "birth_year": group["born"]}
        for group in groups.values()
    )
    by_year = [
        feed.chances_of_death(baseline, people, year)
        for year in case["expected"]["years"]
    ]
    got = {
        name: [chances[row] for chances in by_year]
        for row, name in enumerate(groups)
    }
    assert feed.near(
        got, case["expected"]["chance"], case["tolerance"]["chance"]
    )


test_the_rest = known.the_rest()
