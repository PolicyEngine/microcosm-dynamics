"""Family income under four definitions. Every person here is invented."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.income_resources.income_concepts import (
    AMOUNTS,
    CoResidentReadingRequired,
    UnknownIncomeDefinition,
    add_up_income,
)
from tests.barred_imports import barred_attempts, package_sources

COMMON = {"earnings", "social_security", "ssi", "db_pension"}
WELFARE = {"means_tested_cash", "other_cash"}
RECEIVED = {"asset_income", "retirement_account_income"}
# Typed from the brief, so that a slip in the module's own table shows.
TABLE = {
    "money_income": COMMON | WELFARE | RECEIVED,
    "annuitized_assets": COMMON | WELFARE | {"asset_annuity"},
    "mint8_household": COMMON | WELFARE | {"asset_annuity"},
    "dynasim3_total": COMMON | {"asset_annuity", "imputed_rent"},
}
TEN = sorted(TABLE["money_income"] | {"asset_annuity", "imputed_rent"})
CASES = [
    ("money_income", None),
    ("annuitized_assets", None),
    ("mint8_household", "annuity"),
    ("mint8_household", "received"),
    ("dynasim3_total", "annuity"),
    ("dynasim3_total", "received"),
]


def person(person_id, *, household=1, family=1, year=2012, **values):
    row = {
        "person_id": person_id,
        "year": year,
        "household_id": household,
        "family_id": family,
        "spouse_person_id": np.nan,
        "is_householder": False,
        "age": 40.0,
        "weight": 1.0,
        **dict.fromkeys(TEN, 0.0),
    }
    assert set(values) <= set(row)
    return row | values


def frame(*rows):
    return pd.DataFrame(rows)


def couple():
    return frame(
        person(
            1,
            spouse_person_id=2,
            is_householder=True,
            age=70,
            social_security=8000,
            asset_income=700,
            retirement_account_income=800,
            asset_annuity=1300,
            imputed_rent=2000,
        ),
        person(2, spouse_person_id=1, age=70, social_security=4500),
    )


def three_people(**grandson):
    return frame(
        person(
            1, year=2010, is_householder=True, age=67, social_security=12000
        ),
        person(2, year=2010, **{"age": 16, "earnings": 2973} | grandson),
        person(3, year=2010, family=2, age=40, earnings=30000),
    )


def widow_and_son():
    return frame(
        person(
            1,
            is_householder=True,
            age=80,
            social_security=10000,
            asset_income=300,
            asset_annuity=900,
        ),
        person(2, age=50, earnings=20000, asset_income=100, asset_annuity=500),
    )


def drawn_households(seed, households=60):
    """Whole-dollar households of one to three families in two years."""
    rng = np.random.default_rng(seed)
    rows, next_id, next_family = [], 1, 1
    for household in range(1, households + 1):
        year = int(rng.choice([2011, 2012]))
        for _ in range(rng.integers(1, 4)):
            size = int(rng.integers(1, 5))
            ids = list(range(next_id, next_id + size))
            married = size > 1 and rng.random() < 0.5
            for place, person_id in enumerate(ids):
                spouse = np.nan
                if married and place < 2:
                    spouse = ids[1 - place]
                amounts = rng.integers(0, 30000, len(TEN)).astype(float)
                row = person(
                    person_id,
                    household=household,
                    family=next_family,
                    year=year,
                    spouse_person_id=spouse,
                    is_householder=place == 0,
                    age=float(rng.integers(18 if place < 2 else 0, 95)),
                    weight=float(rng.integers(1, 9)),
                    **dict(zip(TEN, amounts, strict=True)),
                )
                for name in ("earnings", "asset_income"):
                    if rng.random() < 0.1:
                        row[name] = -row[name]
                rows.append(row)
            next_id += size
            next_family += 1
    return frame(*rows)


def test_the_ten_amounts():
    assert sorted(AMOUNTS) == TEN
    assert len(TEN) == 10


@pytest.mark.parametrize("choice", ["annuity", "received"])
def test_couple_under_each_definition(choice):
    # Social Security 12,500; received 1,500; annuity 1,300; rent 2,000.
    expected = {
        "money_income": 14000,
        "annuitized_assets": 13800,
        "mint8_household": 13800,
        "dynasim3_total": 15800,
    }
    for definition, amount in expected.items():
        family = definition in ("money_income", "annuitized_assets")
        result = add_up_income(
            couple(),
            definition,
            co_resident_assets=None if family else choice,
        )
        assert result["income"].tolist() == [amount, amount]
        assert result["counted_social_security"].tolist() == [12500, 12500]
        assert result["co_resident_income"].tolist() == [0, 0]
        assert result["status"].tolist() == ["resolved"] * 2
        assert result["reason"].tolist() == ["", ""]
        assert result["definition"].unique().tolist() == [definition]


def test_columns():
    result = add_up_income(couple(), "money_income")
    assert list(result.columns) == [
        "person_id",
        "year",
        "definition",
        "reading",
        "unit_id",
        *(f"counted_{name}" for name in AMOUNTS),
        "co_resident_income",
        "income",
        "not_counted",
        "status",
        "reason",
    ]


@pytest.mark.parametrize(
    ("definition", "choice", "reading"),
    [
        ("money_income", None, "assets as received"),
        ("annuitized_assets", None, "annuity for every relative"),
        ("mint8_household", "annuity", "annuity; co-residents: annuity"),
        ("mint8_household", "received", "annuity; co-residents: received"),
        ("dynasim3_total", "annuity", "annuity; co-residents: annuity"),
        ("dynasim3_total", "received", "annuity; co-residents: received"),
    ],
)
def test_each_result_names_its_reading_of_assets(definition, choice, reading):
    # Nobody lives with this couple, so the amounts can't show the choice.
    result = add_up_income(couple(), definition, co_resident_assets=choice)
    assert result["reading"].tolist() == [reading] * 2


def test_lodger_is_another_family():
    money = add_up_income(three_people(), "money_income")
    assert money["income"].tolist() == [14973, 14973, 30000]
    assert money["unit_id"].tolist() == [1, 1, 2]
    for choice in ("annuity", "received"):
        mint = add_up_income(
            three_people(), "mint8_household", co_resident_assets=choice
        )
        assert mint["income"].tolist() == [44973] * 3
        assert mint["unit_id"].tolist() == [1, 1, 1]
        assert mint["co_resident_income"].tolist() == [32973, 42000, 14973]


def test_unknown_earnings_are_not_zero():
    result = add_up_income(three_people(earnings=np.nan), "money_income")
    assert result["status"].tolist() == [
        "unresolved",
        "unresolved",
        "resolved",
    ]
    assert result["reason"].tolist() == ["unknown:earnings"] * 2 + [""]
    assert result["income"].isna().tolist() == [True, True, False]
    assert result["counted_earnings"].isna().tolist() == [True, True, False]
    assert result["counted_social_security"].tolist() == [12000, 12000, 0]
    assert result["not_counted"].tolist() == [0, 0, 0]


@pytest.mark.parametrize("blank", [None, pd.NA, math.nan])
def test_every_kind_of_blank_is_unknown(blank):
    people = three_people().astype({"earnings": object})
    people.loc[1, "earnings"] = blank
    result = add_up_income(people, "money_income")
    assert result["reason"].tolist() == ["unknown:earnings"] * 2 + [""]


def test_unknown_co_resident_amount():
    result = add_up_income(
        three_people(earnings=np.nan),
        "mint8_household",
        co_resident_assets="annuity",
    )
    assert result["status"].tolist() == ["unresolved"] * 3
    assert result["co_resident_income"].isna().tolist() == [True, False, True]
    assert result["counted_earnings"].isna().tolist() == [False, True, False]


def test_unknown_uncounted_amount_blanks_only_not_counted():
    people = couple()
    people.loc[0, "imputed_rent"] = np.nan
    result = add_up_income(people, "money_income")
    assert result["income"].tolist() == [14000, 14000]
    assert result["counted_imputed_rent"].tolist() == [0, 0]
    assert result["not_counted"].isna().all()
    assert result["status"].tolist() == ["resolved"] * 2


def test_unknown_family_leaves_the_household_unresolved():
    people = three_people()
    people.loc[2, "family_id"] = np.nan
    money = add_up_income(people, "money_income")
    assert money["status"].tolist() == ["unresolved"] * 3
    assert money["reason"].tolist() == ["unknown:family_id"] * 3
    columns = [c for c in money if c.startswith("counted_")]
    columns += ["co_resident_income", "income", "not_counted"]
    assert money[columns].isna().all(axis=None)
    mint = add_up_income(
        people, "mint8_household", co_resident_assets="annuity"
    )
    assert mint["income"].tolist() == [44973] * 3
    assert mint["status"].tolist() == ["resolved"] * 3

    people = couple()
    people.loc[1, "family_id"] = np.nan
    pair = add_up_income(people, "money_income")
    assert pair["reason"].tolist() == ["unknown:family_id"] * 2


def test_reason_names_each_cause_once_and_sorted():
    people = couple()
    people.loc[:, "ssi"] = np.nan
    people.loc[1, "earnings"] = np.nan
    result = add_up_income(people, "money_income")
    assert result["reason"].tolist() == ["unknown:earnings;unknown:ssi"] * 2
    # In the table, earnings stand before pensions.
    people = frame(
        person(1, earnings=np.nan, db_pension=np.nan),
        person(2, earnings=np.nan),
    )
    mint = add_up_income(
        people, "mint8_household", co_resident_assets="annuity"
    )
    assert (
        mint["reason"].tolist() == ["unknown:db_pension;unknown:earnings"] * 2
    )


def test_co_resident_assets_by_either_reading():
    annuity = add_up_income(
        widow_and_son(), "mint8_household", co_resident_assets="annuity"
    )
    assert annuity["income"].tolist() == [31400, 31400]
    received = add_up_income(
        widow_and_son(), "mint8_household", co_resident_assets="received"
    )
    assert received["income"].tolist() == [31000, 30800]


def test_asset_income_and_annuity_are_never_both_counted():
    for definition, choice in CASES:
        result = add_up_income(
            widow_and_son(), definition, co_resident_assets=choice
        )
        both = (result["counted_asset_income"] != 0) & (
            result["counted_asset_annuity"] != 0
        )
        assert not both.any()


def test_spouse_elsewhere_is_not_in_the_unit():
    people = frame(
        person(1, spouse_person_id=2, earnings=100),
        person(2, household=2, family=2, spouse_person_id=1, earnings=7),
    )
    for definition, choice in CASES:
        result = add_up_income(people, definition, co_resident_assets=choice)
        assert result["income"].tolist() == [100, 7]


def test_each_year_stands_alone():
    people = frame(
        person(1, year=2011, earnings=5), person(1, year=2012, earnings=np.nan)
    )
    result = add_up_income(people, "money_income")
    assert result["status"].tolist() == ["resolved", "unresolved"]


def test_a_couple_is_one_in_each_of_two_years():
    people = pd.concat([couple().assign(year=2011), couple()])
    result = add_up_income(
        people, "mint8_household", co_resident_assets="received"
    )
    # A spouse taken for a co-resident would add 1,500 received instead.
    assert result["income"].tolist() == [13800] * 4


def test_a_family_can_move_house_between_two_years():
    people = frame(
        person(1, year=2011, household=1, earnings=5),
        person(2, year=2011, household=1, earnings=6),
        person(1, year=2012, household=2, earnings=7),
        person(2, year=2012, household=2, earnings=8),
    )
    result = add_up_income(people, "money_income")
    assert result["income"].tolist() == [11, 11, 15, 15]


def test_an_unknown_family_leaves_other_years_alone():
    people = frame(
        person(1, year=2011, family=np.nan, earnings=5),
        person(1, year=2012, earnings=7),
    )
    result = add_up_income(people, "money_income")
    assert result["reason"].tolist() == ["unknown:family_id", ""]
    assert result["income"].tolist()[1] == 7


@pytest.mark.parametrize(("definition", "choice"), CASES)
def test_parts_add_up_to_the_unit(definition, choice):
    people = drawn_households(20261224)
    result = add_up_income(people, definition, co_resident_assets=choice)
    counted = result[[f"counted_{name}" for name in TEN]].sum(axis=1)
    counted += result["co_resident_income"]
    pd.testing.assert_series_equal(
        counted, result["income"], check_names=False
    )
    unit = "family_id" if choice is None else "household_id"
    every = people.assign(all_ten=people[TEN].sum(axis=1))
    every = every.groupby(["year", unit])["all_ten"].transform("sum")
    assert (counted + result["not_counted"]).tolist() == every.tolist()

    shuffled = people.sample(frac=1, random_state=3)
    again = add_up_income(shuffled, definition, co_resident_assets=choice)
    keys = ["year", "person_id"]
    pd.testing.assert_frame_equal(
        again.sort_values(keys, ignore_index=True),
        result.sort_values(keys, ignore_index=True),
    )


@pytest.mark.parametrize(("definition", "choice"), CASES)
def test_one_blank_leaves_exactly_its_readers_unresolved(definition, choice):
    people = drawn_households(7, households=12)
    rng = np.random.default_rng(5)
    for name in TEN:
        blank = int(rng.integers(len(people)))
        changed = people.copy()
        changed.loc[blank, name] = np.nan
        result = add_up_income(changed, definition, co_resident_assets=choice)
        assert result["person_id"].tolist() == people["person_id"].tolist()
        source = people.loc[blank]
        expected = set()
        for other in people.itertuples():
            if choice is None:
                if other.family_id != source.family_id:
                    continue
                read = name in TABLE[definition]
            else:
                if other.household_id != source.household_id:
                    continue
                own = source.person_id in (
                    other.person_id,
                    other.spouse_person_id,
                )
                read = name in TABLE[definition]
                if choice == "received" and not own:
                    if name in RECEIVED:
                        read = True
                    if name == "asset_annuity":
                        read = False
            if read:
                expected.add(other.person_id)
        unresolved = result.loc[result["status"] == "unresolved", "person_id"]
        assert set(unresolved) == expected


def test_annuitized_assets_differ_from_money_income_only_by_assets():
    people = drawn_households(11)
    money = add_up_income(people, "money_income")["income"]
    annuitized = add_up_income(people, "annuitized_assets")["income"]
    family = people.groupby("family_id")
    swap = (
        family["asset_annuity"].transform("sum")
        - family["asset_income"].transform("sum")
        - family["retirement_account_income"].transform("sum")
    )
    assert annuitized.tolist() == (money + swap).tolist()


def test_cents_are_added_exactly():
    people = frame(*(person(n, earnings=n / 10) for n in (1, 2, 3)))
    assert people["earnings"].sum() == 0.6000000000000001
    result = add_up_income(people, "money_income")
    assert result["income"].tolist() == [0.6] * 3
    assert result["counted_earnings"].tolist() == [0.6] * 3


def test_input_is_left_alone():
    people = drawn_households(1, households=3)
    before = people.copy()
    add_up_income(people, "money_income")
    pd.testing.assert_frame_equal(people, before)


def test_unknown_definition():
    with pytest.raises(UnknownIncomeDefinition):
        add_up_income(couple(), "resources")


@pytest.mark.parametrize("definition", ["mint8_household", "dynasim3_total"])
def test_household_definition_needs_the_choice(definition):
    with pytest.raises(CoResidentReadingRequired):
        add_up_income(couple(), definition)
    with pytest.raises(ValueError, match="co_resident_assets"):
        add_up_income(couple(), definition, co_resident_assets="both")


@pytest.mark.parametrize("definition", ["money_income", "annuitized_assets"])
@pytest.mark.parametrize("choice", ["annuity", "received"])
def test_family_definition_refuses_the_choice(definition, choice):
    with pytest.raises(ValueError, match="co_resident_assets"):
        add_up_income(couple(), definition, co_resident_assets=choice)


def _set(row, column, value):
    def change(people):
        people = people.astype({column: object})
        people.loc[row, column] = value
        return people

    return change


@pytest.mark.parametrize(
    "change",
    [
        lambda p: p.drop(columns="ssi"),
        lambda p: p.drop(columns="spouse_person_id"),
        _set(0, "person_id", None),
        _set(0, "year", None),
        _set(0, "household_id", None),
        _set(0, "is_householder", None),
        _set(0, "is_householder", "no"),
        _set(0, "weight", None),
        _set(0, "weight", -1.0),
        _set(0, "weight", math.inf),
        _set(0, "age", -1.0),
        _set(0, "spouse_person_id", 9),
        _set(0, "spouse_person_id", None),
        _set(0, "spouse_person_id", 1),
        _set(1, "family_id", 5),
        _set(1, "household_id", 5),
        _set(0, "earnings", math.inf),
        _set(0, "asset_income", -math.inf),
        _set(0, "ssi", -1.0),
        _set(0, "asset_annuity", -1.0),
        _set(0, "earnings", "12"),
        lambda p: pd.concat([p, p.iloc[[0]]]),
    ],
)
def test_refused_people(change):
    with pytest.raises(ValueError):
        add_up_income(change(couple()), "money_income")


@pytest.mark.parametrize("definition, choice", CASES)
def test_refusals_that_a_couple_would_hide(definition, choice):
    # In a couple, another refusal would answer for each of these.
    elsewhere = person(2, household=2, family=2, year=2011)
    for people, words in (
        (frame(person(1, household=None)), "household_id is missing"),
        (frame(person(1, spouse_person_id=9)), "isn't there"),
        (frame(person(1, spouse_person_id=2), elsewhere), "isn't there"),
        (
            frame(
                person(1, spouse_person_id=2),
                person(2, spouse_person_id=3),
                person(3, spouse_person_id=2),
            ),
            "person 1 in 2012 isn't there or doesn't link back",
        ),
    ):
        with pytest.raises(ValueError, match=words):
            add_up_income(people, definition, co_resident_assets=choice)


@pytest.mark.parametrize("name", TEN)
def test_only_earnings_and_asset_income_can_be_a_loss(name):
    people = couple()
    people.loc[1, name] = -1.0
    if name in ("earnings", "asset_income"):
        result = add_up_income(people, "money_income")
        assert result[f"counted_{name}"].tolist() == [people[name].sum()] * 2
    else:
        with pytest.raises(ValueError, match=name):
            add_up_income(people, "money_income")


def test_imports_nothing_barred():
    barred = {
        name
        for package in (
            "populace_dynamics.estimates",
            "populace_dynamics.uniform_cut_track_u",
            "populace_dynamics.uniform_cut_track_u2",
        )
        for name in package_sources(package)
    }
    modules = [
        "populace_dynamics.income_resources.income_concepts",
        "populace_dynamics.income_resources.poverty_status",
    ]
    assert barred_attempts(modules, barred) == []
