"""Poverty status and rates. Every person here is invented."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.data.cbo2026 import cpiu_index
from populace_dynamics.income_resources import poverty_status as module
from populace_dynamics.income_resources.income_concepts import (
    UnknownIncomeDefinition,
    add_up_income,
)
from populace_dynamics.income_resources.poverty_status import (
    PovertyIncomeNotDefined,
    ThresholdTable,
    extend_thresholds,
    load_thresholds,
    poverty_rates,
    poverty_status,
)
from populace_dynamics.min_benefit_track_m.thresholds import (
    ThresholdYearMissingError,
)
from tests.income_resources.test_income_concepts import (
    couple,
    drawn_households,
    frame,
    person,
    three_people,
)

RULES = ["matrix", "weighted_average_65_plus"]
WEIGHTED = "weighted_average_65_plus"
MADE_BY = {
    "definition": "money_income",
    "rule": "matrix",
    "threshold_source": "invented",
}


@pytest.fixture(scope="module")
def table():
    return load_thresholds()


def judge(people, table, *, rule="matrix", definition="money_income"):
    return poverty_status(
        people, add_up_income(people, definition), table, rule=rule
    )


def family(size, *, year=2012, earnings=0.0, ages=(), **first):
    """A householder and relatives; ages are the relatives' ages."""
    ages = list(ages) + [40] * (size - 1 - len(ages))
    head = {"age": 50, "is_householder": True, "earnings": earnings} | first
    rows = [person(1, year=year, **head)]
    rows += [person(n, year=year, age=a) for n, a in enumerate(ages, 2)]
    return frame(*rows)


def test_table_keys(table):
    assert table.matrix[2012]["two_65_plus"] == {0: 13878, 1: 15765}
    assert table.weighted_average[2012]["two_65_plus"] == 13892
    assert "Census" in table.source


def test_couple_poor_on_annuitized_assets_only(table):
    # The weighted line for two aged 65 and over in 2012 is 13,892.
    poor = judge(
        couple(), table, rule=WEIGHTED, definition="annuitized_assets"
    )
    assert poor["threshold"].tolist() == [13892, 13892]
    assert poor["status"].tolist() == ["poor", "poor"]
    money = judge(couple(), table, rule=WEIGHTED)
    assert money["status"].tolist() == ["not_poor", "not_poor"]


def test_income_at_the_line_is_not_poor(table):
    at = judge(three_people(), table)
    assert at["income"].tolist() == [14973, 14973, 30000]
    assert at["threshold"].tolist()[:2] == [14973, 14973]
    assert at["status"].tolist() == ["not_poor"] * 3
    assert at["family_size"].tolist() == [2, 2, 1]
    assert at["children"].tolist() == [1, 1, 0]
    below = judge(three_people(earnings=2972), table)
    assert below["status"].tolist() == ["poor", "poor", "not_poor"]


def test_lodger_unaffected_by_an_unknown_in_the_other_family(table):
    result = judge(three_people(earnings=np.nan), table)
    assert result["status"].tolist() == [
        "unresolved",
        "unresolved",
        "not_poor",
    ]
    assert result["reason"].tolist() == ["unknown:earnings"] * 2 + [""]


def test_unknown_family_of_the_lodger(table):
    people = three_people()
    people.loc[2, "family_id"] = np.nan
    result = judge(people, table)
    assert result["status"].tolist() == ["unresolved"] * 3
    assert result["reason"].tolist() == ["unknown:family_id"] * 3
    for column in ("family_size", "children", "threshold", "income"):
        assert result[column].isna().all()


def test_rates_keep_the_unresolved_in_view():
    status = pd.DataFrame(
        {
            "person_id": [1, 2, 3, 4],
            "year": 2012,
            "weight": [1.0, 2.0, 3.0, 4.0],
            "status": ["poor", "not_poor", "not_poor", "unresolved"],
            **MADE_BY,
        }
    )
    rates = poverty_rates(status)
    assert rates.to_dict("records") == [
        {
            "year": 2012,
            "people": 4,
            "people_unresolved": 1,
            "weight": 10,
            "weight_unresolved": 4,
            "weight_poor": 1,
            "rate": 1 / 6,
            **MADE_BY,
        }
    ]


@pytest.mark.parametrize("rule", RULES)
@pytest.mark.parametrize("definition", ["money_income", "annuitized_assets"])
def test_statuses_and_rates_say_how_they_were_made(table, rule, definition):
    result = judge(three_people(), table, rule=rule, definition=definition)
    assert list(result.columns) == [
        *("person_id", "year", "weight", "income", "family_size", "children"),
        *("threshold", "status", "reason"),
        *("definition", "rule", "threshold_source"),
    ]
    rates = poverty_rates(result)
    assert list(rates.columns) == [
        *("year", "people", "people_unresolved", "weight"),
        *("weight_unresolved", "weight_poor", "rate"),
        *("definition", "rule", "threshold_source"),
    ]
    for name, word in (
        ("definition", definition),
        ("rule", rule),
        ("threshold_source", table.source),
    ):
        assert result[name].tolist() == [word] * 3
        assert rates[name].tolist() == [word]


def test_an_extended_threshold_cannot_pass_for_a_published_one(table):
    moved = extend_thresholds(
        table,
        base_year=2022,
        years=[2030],
        price_index={2022: 100.0, 2030: 120.0},
        index_name="invented",
    )
    result = judge(family(2, year=2030), moved)
    rates = poverty_rates(result)
    for source in (*result["threshold_source"], *rates["threshold_source"]):
        assert source.endswith("; 2022 moved by invented")
    assert len(rates) == 1


def one_family_each(first, **second):
    """Two people of 2012 who live apart, the second judged in another way."""
    people = frame(person(1), person(2, household=2, family=2))
    second = {"table": first} | second
    results = judge(people, first), judge(people, **second)
    return pd.concat([results[0].iloc[[0]], results[1].iloc[[1]]])


def test_rates_refuse_a_year_judged_in_two_ways(table):
    moved = extend_thresholds(
        table,
        base_year=2022,
        years=[2012],
        price_index={2022: 100.0, 2012: 80.0},
        index_name="invented",
    )
    assert poverty_rates(one_family_each(table))["people"].tolist() == [2]
    for name, second in (
        ("rule", {"rule": WEIGHTED}),
        ("definition", {"definition": "annuitized_assets"}),
        ("threshold_source", {"table": moved}),
    ):
        blend = one_family_each(table, **second)
        for order in (blend, blend.iloc[::-1]):
            with pytest.raises(ValueError, match=f"2012 .* one {name}:"):
                poverty_rates(order)


def test_each_year_names_its_own_rule(table):
    people = frame(person(1, year=2011), person(1, year=2012))
    result = pd.concat(
        [
            judge(people, table).iloc[[0]],
            judge(people, table, rule=WEIGHTED).iloc[[1]],
        ]
    )
    assert poverty_rates(result)["rule"].tolist() == RULES


@pytest.mark.parametrize("name", list(MADE_BY))
def test_rates_need_to_know_how_a_status_was_made(table, name):
    result = judge(three_people(), table)
    with pytest.raises(ValueError, match=name):
        poverty_rates(result.drop(columns=name))
    with pytest.raises(ValueError, match=f"{name} is missing"):
        poverty_rates(result.assign(**{name: [None, "a", "a"]}))


def test_rates_refuse_a_person_counted_twice(table):
    # Two results put together would give a blend of their rates.
    results = [
        judge(couple(), table, rule=WEIGHTED, definition=definition)
        for definition in ("money_income", "annuitized_assets")
    ]
    assert [poverty_rates(one)["rate"][0] for one in results] == [0, 1]
    with pytest.raises(ValueError, match="repeated"):
        poverty_rates(pd.concat(results))
    with pytest.raises(ValueError, match="person_id"):
        poverty_rates(results[0].drop(columns="person_id"))


def test_rate_with_nobody_resolved_is_unknown():
    status = pd.DataFrame(
        {
            "person_id": 1,
            "year": [2011, 2012],
            "weight": [1.0, 2.0],
            "status": ["unresolved", "poor"],
            **MADE_BY,
        }
    )
    rates = poverty_rates(status)
    assert rates["year"].tolist() == [2011, 2012]
    assert math.isnan(rates["rate"][0]) and rates["rate"][1] == 1
    assert poverty_rates(status.iloc[::-1])["year"].tolist() == [2011, 2012]
    with pytest.raises(ValueError):
        poverty_rates(status.assign(status="rich"))
    with pytest.raises(ValueError, match="weight"):
        poverty_rates(status.assign(weight=[1.0, np.nan]))


def test_eleven_people_take_the_nine_plus_line(table):
    result = judge(family(11, year=2008), table, rule=WEIGHTED)
    assert result["threshold"].tolist() == [44346] * 11
    assert result["family_size"].tolist() == [11] * 11


def test_children_leave_out_householder_and_spouse(table):
    people = family(4, ages=[17, 17, 18], age=17, spouse_person_id=2)
    people.loc[1, "spouse_person_id"] = 1
    result = judge(people, table)
    # The spouse is 17 and doesn't count; one other person of 17 does.
    assert result["children"].tolist() == [1] * 4
    assert result["threshold"].tolist() == [24069] * 4


def test_a_married_relative_of_17_is_a_child(table):
    people = family(3, ages=[17, 20])
    people.loc[[1, 2], "spouse_person_id"] = [3, 2]
    result = judge(people, table)
    assert result["children"].tolist() == [1] * 3
    assert result["threshold"].tolist() == [18480] * 3


def test_nine_children_use_the_last_column(table):
    result = judge(family(10, ages=[5] * 9), table)
    assert result["children"].tolist() == [9] * 10
    assert result["threshold"].tolist() == [44387] * 10


@pytest.mark.parametrize(
    ("size", "matrix", "weighted"),
    [
        (3, 17959, 18284),
        (4, 23681, 23492),
        (5, 28558, 27827),
        (6, 32847, 31471),
        (7, 37795, 35743),
        (8, 42271, 39688),
        (9, 50849, 47297),
        (10, 50849, 47297),
    ],
)
def test_each_size_has_its_own_line(table, size, matrix, weighted):
    # Census, 2012: no children, and the weighted average.
    people = family(size)
    for rule, line in (("matrix", matrix), (WEIGHTED, weighted)):
        result = judge(people, table, rule=rule)
        assert result["threshold"].tolist() == [line] * size


@pytest.mark.parametrize(
    ("age", "one", "two"), [(64, 11945, 15374), (65, 11011, 13878)]
)
def test_householder_age_picks_the_row(table, age, one, two):
    assert judge(family(1, age=age), table)["threshold"][0] == one
    # The relative's age doesn't matter.
    pair = judge(family(2, age=age, ages=[90]), table)
    assert pair["threshold"].tolist() == [two, two]


def test_weighted_rule_ignores_age(table):
    assert judge(family(1), table, rule=WEIGHTED)["threshold"][0] == 11011
    assert judge(family(2), table, rule=WEIGHTED)["threshold"][0] == 13892


def test_unknown_age(table):
    people = family(3)
    people.loc[2, "age"] = np.nan
    matrix = judge(people, table)
    assert matrix["reason"].tolist() == ["unknown:age"] * 3
    assert matrix["threshold"].isna().all()
    weighted = judge(people, table, rule=WEIGHTED)
    assert weighted["status"].tolist() == ["poor"] * 3
    assert weighted["children"].isna().all()
    alone = family(1, age=np.nan)
    for rule in RULES:
        assert judge(alone, table, rule=rule)["reason"][0] == "unknown:age"


@pytest.mark.parametrize("who", ["householder", "spouse", "relative"])
@pytest.mark.parametrize("size", [2, 3])
def test_nobodys_unknown_age_is_guessed(table, size, who):
    people = family(size, age=70, ages=[70] * (size - 1))
    if who == "spouse":
        people.loc[[0, 1], "spouse_person_id"] = [2, 1]
    people.loc[0 if who == "householder" else 1, "age"] = np.nan
    matrix = judge(people, table)
    assert matrix["reason"].tolist() == ["unknown:age"] * size
    assert matrix["threshold"].isna().all()
    weighted = judge(people, table, rule=WEIGHTED)
    assert weighted["status"].tolist() == ["poor"] * size


@pytest.mark.parametrize("rule", RULES)
def test_somebody_alone_under_15(table, rule):
    young = judge(family(1, age=14), table, rule=rule)
    assert young["status"][0] == "unresolved"
    assert young["reason"][0] == "alone_under_15"
    assert judge(family(1, age=15), table, rule=rule)["status"][0] == "poor"


def test_householders_in_larger_families(table):
    for size in (2, 3):
        for mark in (False, True):
            people = family(size).assign(is_householder=mark)
            matrix = judge(people, table)
            assert matrix["reason"].tolist() == ["not_one_householder"] * size
            weighted = judge(people, table, rule=WEIGHTED)
            assert weighted["status"].tolist() == ["poor"] * size


def test_somebody_alone_needs_no_householder_mark(table):
    result = judge(family(1, is_householder=False), table)
    assert result["status"][0] == "poor"


def test_causes_of_income_and_size_are_joined(table):
    people = family(2, earnings=np.nan)
    people.loc[1, "age"] = np.nan
    result = judge(people, table)
    assert result["reason"].tolist() == ["unknown:age;unknown:earnings"] * 2


def test_each_year_is_judged_by_its_own_income(table):
    people = frame(person(1, year=2011), person(1, year=2012, earnings=90000))
    result = judge(people, table)
    assert result["income"].tolist() == [0, 90000]
    assert result["status"].tolist() == ["poor", "not_poor"]


def test_a_family_seen_in_two_years_is_sized_in_each(table):
    people = pd.concat([family(2, year=2011), family(3, year=2012)])
    result = judge(people, table)
    assert result["family_size"].tolist() == [2, 2, 3, 3, 3]
    lines = [table.matrix[2011]["two_under_65"][0]] * 2
    lines += [table.matrix[2012]["three"][0]] * 3
    assert result["threshold"].tolist() == lines


@pytest.mark.parametrize("rule", RULES)
def test_nobody_disappears_and_order_changes_nothing(table, rule):
    people = drawn_households(20261224)
    people.loc[::17, "ssi"] = np.nan
    incomes = add_up_income(people, "money_income")
    result = poverty_status(people, incomes, table, rule=rule)
    assert result["person_id"].tolist() == people["person_id"].tolist()
    keys = ["year", "person_id"]
    other = poverty_status(
        people.sample(frac=1, random_state=1),
        incomes.sample(frac=1, random_state=2),
        table,
        rule=rule,
    )
    pd.testing.assert_frame_equal(
        other.sort_values(keys, ignore_index=True),
        result.sort_values(keys, ignore_index=True),
    )
    rates = poverty_rates(result)
    assert rates["people"].sum() == len(people)
    assert rates["weight"].sum() == people["weight"].sum()
    assert rates["people_unresolved"].sum() > 0


def test_bls_index_moves_2004_to_2012(table):
    # BLS annual average CPI-U, 1982-84=100: 188.9 and 229.594.
    moved = extend_thresholds(
        table,
        base_year=2004,
        years=[2012],
        price_index={2004: 188.9, 2012: 229.594},
        index_name="CPI-U",
    )
    assert set(moved.matrix) == set(moved.weighted_average) == {2012}
    assert "CPI-U" in moved.source
    gaps = [
        abs(cell - table.matrix[2012][row][children])
        for row, cells in moved.matrix[2012].items()
        for children, cell in cells.items()
    ]
    assert len(gaps) == 48
    assert max(gaps) <= 2


def test_extension_is_unrounded(table):
    index = {year: cpiu_index(year) for year in (2022, 2050)}
    moved = extend_thresholds(
        table,
        base_year=2022,
        years=range(2050, 2051),
        price_index=index,
        index_name="CBO CPI-U",
    )
    ratio = index[2050] / index[2022]
    for row, value in table.weighted_average[2022].items():
        expected = pytest.approx(value * ratio, rel=1e-12)
        assert moved.weighted_average[2050][row] == expected
    for row, cells in table.matrix[2022].items():
        assert set(moved.matrix[2050][row]) == set(cells)
        for children, value in cells.items():
            expected = pytest.approx(value * ratio, rel=1e-12)
            assert moved.matrix[2050][row][children] == expected
    assert judge(family(1, year=2050), moved)["status"][0] == "poor"


@pytest.mark.parametrize("value", [None, 0.0, -1.0, math.nan, math.inf])
@pytest.mark.parametrize("year", [2022, 2023])
def test_index_refusals(table, year, value):
    index = {2022: 100.0, 2023: 104.0}
    if value is None:
        del index[year]
    else:
        index[year] = value
    with pytest.raises(ValueError, match="index"):
        extend_thresholds(
            table,
            base_year=2022,
            years=[2023],
            price_index=index,
            index_name="invented",
        )


@pytest.mark.parametrize("blank", [None, pd.NA])
def test_a_blank_index_level_is_a_missing_one(table, blank):
    with pytest.raises(ValueError, match="no level above zero for 2023"):
        extend_thresholds(
            table,
            base_year=2022,
            years=[2023],
            price_index={2022: 100.0, 2023: blank},
            index_name="invented",
        )


def test_missing_years(table):
    for year in (1993, 2023):
        with pytest.raises(ThresholdYearMissingError):
            judge(family(1, year=year), table)
        with pytest.raises(ThresholdYearMissingError):
            extend_thresholds(
                table,
                base_year=year,
                years=[2024],
                price_index={year: 1.0, 2024: 1.0},
                index_name="invented",
            )


def test_another_file_is_refused(tmp_path, monkeypatch):
    path = tmp_path / "thresholds.json"
    path.write_bytes(module.TRACK_M_THRESHOLDS_PATH.read_bytes() + b"\n")
    monkeypatch.setattr(module, "TRACK_M_THRESHOLDS_PATH", path)
    with pytest.raises(ValueError, match="SHA-256"):
        load_thresholds()


@pytest.mark.parametrize("definition", ["mint8_household", "dynasim3_total"])
def test_household_definitions_have_no_poverty_line(table, definition):
    people = couple()
    incomes = add_up_income(people, definition, co_resident_assets="annuity")
    for rule in RULES:
        with pytest.raises(PovertyIncomeNotDefined):
            poverty_status(people, incomes, table, rule=rule)


@pytest.mark.parametrize(
    "change",
    [
        lambda i: i.iloc[:1],
        lambda i: pd.concat([i, i.iloc[[0]]]),
        lambda i: i.assign(year=2011),
        lambda i: i.assign(person_id=[1, 3]),
        lambda i: pd.concat([i, i.iloc[[0]].assign(person_id=3)]),
        lambda i: i.assign(definition=["money_income", "annuitized_assets"]),
        lambda i: i.drop(columns="reason"),
        lambda i: i.assign(income=math.inf),
    ],
)
def test_incomes_that_do_not_fit(table, change):
    people = couple()
    incomes = change(add_up_income(people, "money_income"))
    with pytest.raises(ValueError):
        poverty_status(people, incomes, table, rule="matrix")


def test_other_refusals(table):
    people = couple()
    incomes = add_up_income(people, "money_income")
    with pytest.raises(ValueError, match="rule"):
        poverty_status(people, incomes, table, rule="weighted")
    with pytest.raises(UnknownIncomeDefinition):
        poverty_status(
            people, incomes.assign(definition="x"), table, rule="matrix"
        )
    with pytest.raises(ValueError):
        poverty_status(
            people.drop(columns="weight"), incomes, table, rule="matrix"
        )


def test_a_blank_income_marked_resolved_is_not_judged(table):
    people = couple()
    incomes = add_up_income(people, "money_income").assign(income=np.nan)
    result = poverty_status(people, incomes, table, rule="matrix")
    assert result["reason"].tolist() == ["unknown:income"] * 2


def test_table_is_read_only(table):
    with pytest.raises(TypeError):
        table.matrix[2012]["three"][0] = 0
    assert isinstance(table, ThresholdTable)
