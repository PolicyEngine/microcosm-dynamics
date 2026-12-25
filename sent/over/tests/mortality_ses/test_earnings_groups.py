"""Sorting invented people into invented earnings groups."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.mortality_ses.earnings_groups import (
    IN_A_GROUP,
    REASONS,
    coverage,
    earnings_categories,
    rank_people,
    statements,
)

#: Invented wages by year that double about every ten years.
WAGES = {year: 1000 * 1.07 ** (year - 1970) for year in range(1970, 2101)}


def sizes_of(by_year, sexes=("female", "male")):
    """Printed sizes, ``{year: (lowest group, ...)}``, the same by sex."""
    return pd.DataFrame(
        [
            (year, sex, str(group), size)
            for sex in sexes
            for year, sizes in by_year.items()
            for group, size in enumerate(sizes, 1)
        ],
        columns=["year", "sex", "group", "size"],
    )


HALVES = sizes_of({2010: (0.5, 0.5)})
FIFTHS = sizes_of({2010: (0.2,) * 5})


def people(aime, *, birth_year=1948, first_id=1, **columns):
    """Women who could be ranked, unless ``columns`` says otherwise."""
    count = len(aime)
    table = {
        "person_id": range(first_id, first_id + count),
        "birth_year": birth_year,
        "sex": "female",
        "aime": aime,
        "insured": True,
        "disability": False,
        "weight": 1.0,
        "alive": True,
    }
    return pd.DataFrame(table | columns)


def crowd(count, *, birth_year=1948, first_id=1, lowest=100.0, **columns):
    """``count`` people whose AIME rises by 1 with the person number."""
    aime = lowest + np.arange(count, dtype=float)
    return people(aime, birth_year=birth_year, first_id=first_id, **columns)


def rank(table, year=2011, sizes=HALVES, before=None, wages=WAGES):
    return rank_people(table, year, sizes=sizes, wages=wages, before=before)


def group(groups, person_id):
    return groups.assigned.loc[person_id, "group"]


# -- The place and the cuts ------------------------------------------------


def test_a_place_is_the_weight_below_plus_half_ones_own():
    table = people([300.0, 100.0, 200.0], weight=[1.0, 2.0, 5.0])
    groups = rank(table)
    ranked = groups.lists[1948, "female"]
    assert list(ranked.person_id) == [2, 3, 1]
    np.testing.assert_allclose(ranked.places(), [1 / 8, 4.5 / 8, 7.5 / 8])
    assert [group(groups, i) for i in (2, 3, 1)] == ["1", "2", "2"]


def test_equal_earnings_go_by_person_number():
    table = people([500.0] * 4, person_id=[40, 10, 30, 20])
    groups = rank(table)
    assert list(groups.lists[1948, "female"].person_id) == [10, 20, 30, 40]
    assert [group(groups, i) for i in (10, 20, 30, 40)] == list("1122")


def test_a_place_on_a_cut_belongs_to_the_higher_group():
    # Five equal weights stand at 0.1, 0.3, 0.5, 0.7 and 0.9. Added up in
    # floating point, two of the cuts lie a hair above the places on them.
    sizes = sizes_of({2010: (0.1, 0.2, 0.2, 0.2, 0.3)})
    assert np.cumsum([0.1, 0.2])[1] > 0.3
    groups = rank(people([1.0, 2.0, 3.0, 4.0, 5.0]), sizes=sizes)
    assert [group(groups, i) for i in range(1, 6)] == list("23455")
    # A place clearly below a cut stays below it.
    sizes = sizes_of({2010: (0.5 + 1e-8, 0.5 - 1e-8)})
    groups = rank(people([1.0, 2.0, 3.0]), sizes=sizes)
    assert group(groups, 2) == "1"
    sizes = sizes_of({2010: (0.5 + 1e-10, 0.5 - 1e-10)})
    groups = rank(people([1.0, 2.0, 3.0]), sizes=sizes)
    assert group(groups, 2) == "2"


def test_sizes_come_from_the_print_nearest_to_turning_62():
    printed = {2010: (0.9, 0.1), 2014: (0.1, 0.9), 2020: (0.9, 0.1)}
    # Turned 62 in 2011, in 2012 (as near to 2010 as to 2014) and in 2013.
    tables = [
        crowd(50, birth_year=birth, first_id=birth * 100)
        for birth in (1949, 1950, 1951, 1958)
    ]
    groups = rank(pd.concat(tables), year=2021, sizes=sizes_of(printed))
    middle = [group(groups, birth * 100 + 25) for birth in (1949, 1950)]
    assert middle == ["1", "1"]
    assert group(groups, 1951 * 100 + 25) == "2"
    assert group(groups, 1958 * 100 + 25) == "1"


def test_each_sex_and_birth_year_is_ranked_by_itself():
    women = crowd(50, lowest=100.0)
    men = crowd(50, lowest=9000.0, first_id=101, sex="male")
    older = crowd(50, lowest=50.0, birth_year=1947, first_id=201)
    groups = rank(pd.concat([women, men, older]))
    for first in (1, 101, 201):
        names = [group(groups, first + i) for i in range(50)]
        assert names == ["1"] * 25 + ["2"] * 25


def test_the_order_of_the_rows_changes_nothing():
    rng = np.random.default_rng(5)
    table = pd.concat(
        [
            people(
                rng.integers(1, 9, 30).astype(float),
                birth_year=birth,
                first_id=birth * 100,
                weight=rng.random(30) + 0.1,
            )
            for birth in range(1940, 1949)
        ]
    )
    one = rank(table, sizes=FIFTHS)
    other = rank(table.sample(frac=1, random_state=2), sizes=FIFTHS)
    pd.testing.assert_frame_equal(one.assigned, other.assigned)


# -- Once and for life -----------------------------------------------------


def test_people_are_ranked_at_62_and_keep_their_group():
    table = crowd(60)
    # Born in 1948: aged 61 in 2010 and 62 in 2011.
    before = rank(table, year=2010)
    assert before.assigned.empty and not before.lists
    first = rank(table, year=2011, before=before)
    assert set(first.assigned["year"]) == {2011}
    # The lowest thirty die, and earnings turn around: nobody moves.
    later = table.assign(
        alive=table["person_id"] > 30, aime=table["aime"].to_numpy()[::-1]
    )
    second = rank(later, year=2012, before=first)
    pd.testing.assert_frame_equal(first.assigned, second.assigned)


def test_people_turn_62_and_60_in_their_birth_year_plus_that():
    """Sizes and wages go by those years, not by those in which age is."""
    # Born in 1949, they turn 62 in 2011 and are 62, as we count, in 2012.
    printed = {2009: (0.1, 0.9), 2014: (0.9, 0.1)}
    groups = rank(
        crowd(50, birth_year=1949), year=2012, sizes=sizes_of(printed)
    )
    assert group(groups, 25) == "2"
    # Wages of 2008 and 2009 only: the years in which they turned 60.
    table = pd.concat(
        [
            people([300.0], birth_year=1948, first_id=1),
            people([500.0], birth_year=1949, first_id=2),
        ]
    )
    groups = rank(table, year=2012, wages={2008: 100.0, 2009: 200.0})
    listed = groups.lists[1949, "female"]
    assert list(listed.person_id) == [2, 1]
    np.testing.assert_allclose(listed.earnings, [2.5, 3.0])


def test_the_first_year_ranks_everybody_already_62():
    table = pd.concat([crowd(50), crowd(50, birth_year=1930, first_id=101)])
    groups = rank(table, year=2011)
    assert set(groups.lists) == {(1948, "female"), (1930, "female")}


def test_the_dead_are_neither_ranked_nor_listed():
    table = crowd(60)
    table["alive"] = table["person_id"] > 10
    groups = rank(table)
    assert list(groups.assigned.index) == list(range(11, 61))
    assert len(groups.lists[1948, "female"].person_id) == 50


def test_whoever_joins_later_takes_the_place_in_the_old_list():
    table = people([100.0, 200.0, 300.0, 400.0], weight=[4.0, 1.0, 3.0, 2.0])
    first = rank(table)
    joiners = people(
        [50.0, 200.0, 200.0, 201.0, 999.0],
        person_id=[90, 0, 91, 92, 93],
        weight=100.0,
    )
    second = rank(pd.concat([table, joiners]), year=2012, before=first)
    # Below them stands 0, 4, 5, 5 and 10 of 10, and the cut lies at 5.
    # Their own weight counts for nothing.
    ranked = first.lists[1948, "female"]
    places = [
        ranked.place_of(aime, person)
        for aime, person in zip(
            joiners["aime"], joiners["person_id"], strict=True
        )
    ]
    np.testing.assert_allclose(places, [0, 0.4, 0.5, 0.5, 1])
    got = [group(second, i) for i in (90, 0, 91, 92, 93)]
    assert got == ["1", "1", "2", "2", "2"]
    assert set(second.assigned.loc[[90, 0, 91, 92, 93], "year"]) == {2012}
    # The list stays as it was, whoever joined and whoever died since.
    third = rank(
        pd.concat(
            [
                table.assign(alive=False),
                joiners,
                people([150.0], person_id=[94]),
            ]
        ),
        year=2013,
        before=second,
    )
    assert len(third.lists[1948, "female"].person_id) == 4
    assert group(third, 94) == "1"


def test_a_birth_year_without_a_list_is_ranked_when_somebody_joins():
    first = rank(crowd(50))
    joiner = crowd(50, birth_year=1940, first_id=201)
    second = rank(pd.concat([crowd(50), joiner]), year=2012, before=first)
    assert second.lists[1940, "female"].year == 2012


# -- Small lists -----------------------------------------------------------


def test_the_nearest_whole_birth_years_join_a_small_list():
    table = pd.concat(
        [
            crowd(45, birth_year=1940, first_id=4000),
            crowd(4, birth_year=1939, first_id=3900),
            crowd(4, birth_year=1941, first_id=4100),
            crowd(60, birth_year=1942, first_id=4200),
            crowd(60, birth_year=1939, first_id=9000, sex="male"),
        ]
    )
    groups = rank(table)
    # 1939 and 1941 are equally near; the earlier comes first, and the other
    # is still needed. Nobody comes in part, and the sexes don't mix.
    listed = groups.lists[1940, "female"]
    assert listed.indexed and len(listed.person_id) == 53
    # For 1939 the 45 of 1940 fall short, so 1941 joins as well.
    assert len(groups.lists[1939, "female"].person_id) == 53
    assert not groups.lists[1942, "female"].indexed
    assert not groups.lists[1939, "male"].indexed


def test_the_earlier_of_two_equally_near_years_is_enough():
    table = pd.concat(
        [
            crowd(45, birth_year=1940, first_id=4000),
            crowd(5, birth_year=1939, first_id=3900),
            crowd(5, birth_year=1941, first_id=4100),
        ]
    )
    listed = rank(table).lists[1940, "female"].person_id
    assert len(listed) == 50 and not (listed >= 4100).any()


def test_a_small_list_ranks_earnings_over_the_average_wage():
    # Everybody stands at the same multiple of the wage of their year of
    # turning 60, but for one person of 1948 who earned a little more.
    aime = {birth: 2 * WAGES[birth + 60] for birth in (1947, 1948)}
    table = pd.concat(
        [
            people([aime[1947]] * 9, birth_year=1947, first_id=1),
            people([aime[1948]] * 9, birth_year=1948, first_id=11),
            people([aime[1948] * 1.01], birth_year=1948, first_id=20),
        ]
    )
    groups = rank(table)
    ranked = groups.lists[1948, "female"]
    assert ranked.indexed
    assert list(ranked.person_id) == [*range(1, 10), *range(11, 21)]
    # Undivided, the nine people of 1947 would all stand below 1948.
    listed = groups.lists[1947, "female"]
    np.testing.assert_allclose(listed.earnings[:18], 2.0)
    # Somebody who joins later is divided in the same way.
    joiner = people([aime[1948] * 0.99], first_id=30)
    later = rank(pd.concat([table, joiner]), year=2012, before=groups)
    assert group(later, 30) == "1"
    joiner = people([aime[1948] * 1.02], first_id=31)
    later = rank(pd.concat([table, joiner]), year=2012, before=groups)
    assert group(later, 31) == "2"


def test_neighbors_who_join_keep_their_own_groups_and_must_be_62():
    old = crowd(60, birth_year=1947, first_id=100)
    first = rank(old, year=2010)
    young = crowd(10, birth_year=1948, first_id=200, lowest=1e6)
    not_yet = crowd(60, birth_year=1949, first_id=300)
    dead = old.assign(alive=old["person_id"] >= 110)
    second = rank(pd.concat([dead, young, not_yet]), year=2011, before=first)
    listed = second.lists[1948, "female"].person_id
    # Ten of the older ones have died, and 1949 isn't 62 yet.
    assert len(listed) == 60 and listed.min() == 110 and listed.max() == 209
    pd.testing.assert_frame_equal(second.assigned.loc[100:159], first.assigned)
    # At the top of the longer list, all ten stand in the upper half.
    assert {group(second, i) for i in range(200, 210)} == {"2"}


def test_a_list_without_weight_stops_the_run_unless_neighbors_bring_some():
    alone = crowd(50, weight=0.0)
    small = crowd(9, weight=0.0)
    empty = crowd(40, birth_year=1947, first_id=101, weight=0.0)
    full = crowd(50, birth_year=1947, first_id=101)
    # Fifty people without weight are enough people, so nobody joins them.
    for table in (alone, pd.concat([alone, full]), pd.concat([small, empty])):
        with pytest.raises(ValueError, match="has a weight"):
            rank(table)
    assert group(rank(pd.concat([small, full])), 1) == "1"


def test_alone_one_stands_in_the_middle():
    groups = rank(people([700.0]), sizes=FIFTHS)
    assert group(groups, 1) == "3"


# -- Who is ranked ---------------------------------------------------------


@pytest.mark.parametrize(
    ("columns", "reason"),
    [
        ({"insured": False}, "not insured at 62"),
        ({"disability": True}, "disability benefit by 62"),
        ({"birth_year": 1916}, "born before 1917"),
        ({"uncovered_pension": True}, "pension from uncovered work"),
        ({"totalization": True}, "totalization agreement"),
        ({"aime": np.nan}, "unknown"),
        ({"insured": None}, "unknown"),
        ({"disability": None}, "unknown"),
        # Of several reasons the first counts, in this order: not insured, a
        # disability benefit, born before 1917, something unknown, a
        # totalization agreement, a pension from uncovered work.
        ({"insured": False, "disability": True}, "not insured at 62"),
        ({"disability": True, "birth_year": 1916}, "disability benefit by 62"),
        ({"disability": True, "aime": np.nan}, "disability benefit by 62"),
        ({"birth_year": 1916, "aime": np.nan}, "born before 1917"),
        ({"insured": None, "birth_year": 1916}, "born before 1917"),
        ({"aime": np.nan, "totalization": True}, "unknown"),
        ({"aime": np.nan, "uncovered_pension": True}, "unknown"),
        (
            {"totalization": True, "uncovered_pension": True},
            "totalization agreement",
        ),
    ],
)
def test_everybody_else_is_in_none_and_the_reason_stands_there(
    columns, reason
):
    marks = {"uncovered_pension": False, "totalization": False}
    table = pd.concat(
        [
            crowd(50, **marks),
            people([5e5], first_id=99, **marks)
            .astype({"insured": object, "disability": object})
            .assign(**columns),
        ]
    )
    groups = rank(table)
    assert group(groups, 99) == "none"
    assert groups.assigned.loc[99, "reason"] == reason
    assert 99 not in groups.lists[1948, "female"].person_id
    # Nobody else's place depends on them.
    assert group(groups, 25) == "1" and group(groups, 26) == "2"
    counts = coverage(table, groups)
    assert counts.loc[reason, "people"] == 1
    assert counts.loc[IN_A_GROUP, "people"] == 50


@pytest.mark.parametrize("alive", [True, False])
@pytest.mark.parametrize("other", [{}, {"insured": False}])
def test_an_unknown_year_of_birth_stops_the_run(other, alive):
    """Nobody knows their age, so nobody counts them anywhere."""
    known = crowd(50)
    groups = rank(known)
    stranger = crowd(1, first_id=99, birth_year=np.nan, alive=alive, **other)
    table = pd.concat([known, stranger])
    for work in (
        lambda: rank(table),
        lambda: rank(table, year=2012, before=groups),
        lambda: earnings_categories(table, groups),
        lambda: coverage(table, groups),
    ):
        with pytest.raises(ValueError, match="year of birth isn't known"):
            work()


@pytest.mark.parametrize("mark", ["uncovered_pension", "totalization"])
def test_only_a_mark_sends_people_to_none(mark):
    """Data without the mark, or with a blank, leave people in the list."""
    table = crowd(50)
    marked = pd.Series([None] * 24 + [False] * 25 + [True], dtype=object)
    plain = rank(table)
    assert (plain.assigned["group"] != "none").all()
    with_marks = rank(table.assign(**{mark: marked}))
    in_none = with_marks.assigned["group"] == "none"
    assert list(with_marks.assigned.index[in_none]) == [50]


@pytest.mark.parametrize("birth_year", [1948, 1962, 1970])
def test_the_pension_counts_after_the_repeal_too(birth_year):
    # They turn 62 in 2010, 2024 and 2032; the provision ended in 2025.
    table = crowd(50, birth_year=birth_year).assign(
        uncovered_pension=lambda t: t["person_id"] == 7
    )
    groups = rank(table, year=birth_year + 63)
    assert group(groups, 7) == "none"
    assert (groups.assigned["group"] != "none").sum() == 49


def test_people_born_from_1917_on_are_ranked():
    groups = rank(people([1.0, 2.0], birth_year=1917))
    assert [group(groups, i) for i in (1, 2)] == ["1", "2"]


def test_none_is_for_life_too():
    table = crowd(50).assign(insured=lambda t: t["person_id"] != 7)
    first = rank(table)
    second = rank(table.assign(insured=True), year=2012, before=first)
    assert group(second, 7) == "none"


# -- What the engine and the results get -----------------------------------


def test_categories_for_the_engines_frame():
    table = pd.concat(
        [
            crowd(50),
            crowd(1, birth_year=1949, first_id=60),
        ]
    )
    groups = rank(table)
    frame = table.set_index(pd.Index(range(500, 551)))
    category = earnings_categories(frame, groups)
    assert list(category.index) == list(frame.index)
    # At 61 nobody has a group.
    assert list(category.iloc[[0, 49, 50]]) == ["1", "2", "none"]
    # Somebody of 62 who was never sorted has no category at all.
    stranger = earnings_categories(crowd(1, first_id=77), groups)
    assert stranger.isna().all()


def test_coverage_counts_the_living_from_62_on():
    table = pd.concat(
        [
            crowd(50, weight=2.0),
            crowd(2, first_id=60, insured=False, weight=3.0),
            people([np.nan], first_id=62),
            crowd(9, first_id=70, birth_year=1949),
        ]
    )
    groups = rank(table)
    table["alive"] = table["person_id"] != 1
    counts = coverage(table, groups)
    assert list(counts.index) == [IN_A_GROUP, *REASONS]
    assert counts.loc[IN_A_GROUP].tolist() == [49, 98.0]
    assert counts.loc["not insured at 62"].tolist() == [2, 6.0]
    assert counts.loc["unknown"].tolist() == [1, 1.0]
    said = statements(counts, sexes_ranked_together=False, sizes_by_sex=False)
    assert said == (
        "3 of 52 people of 62 and over are in the category none, 6.7 "
        "percent by weight: 2 not insured at 62, 1 unknown.",
    )
    assert "our groups differ" in " ".join(
        statements(counts, sexes_ranked_together=True, sizes_by_sex=False)
    )
    assert (
        len(statements(counts, sexes_ranked_together=True, sizes_by_sex=True))
        == 1
    )


# -- Refusals --------------------------------------------------------------


@pytest.mark.parametrize(
    ("columns", "message"),
    [
        ({"person_id": 1}, "stands twice"),
        ({"person_id": [1.5, 2]}, "whole number"),
        ({"weight": [1.0, np.nan]}, "weights"),
        ({"weight": [1.0, -1.0]}, "weights"),
        ({"weight": 0.0}, "has a weight"),
        ({"aime": [1.0, -1.0]}, "negative"),
        ({"aime": [1.0, np.inf]}, "finite"),
        ({"sex": "f"}, "sex must"),
        ({"alive": [True, None]}, "alive can't"),
        ({"insured": "yes"}, "insured must"),
        ({"birth_year": 1948.5}, "whole year"),
    ],
)
def test_a_wrong_table_is_refused(columns, message):
    table = people([1.0, 2.0])
    rank(table)
    with pytest.raises(ValueError, match=message):
        rank(table.assign(**columns))


def test_a_missing_column_is_refused():
    with pytest.raises(ValueError, match="lacks"):
        rank(people([1.0]).drop(columns="insured"))


def test_years_run_forward_and_people_stay_the_same():
    table = people([1.0, 2.0])
    groups = rank(table)
    with pytest.raises(ValueError, match="in order"):
        rank(table, year=2011, before=groups)
    with pytest.raises(ValueError, match="birth_year of somebody"):
        rank(table.assign(birth_year=1947), year=2012, before=groups)


def test_a_missing_average_wage_is_refused():
    table = pd.concat([crowd(2), crowd(2, birth_year=1947, first_id=9)])
    with pytest.raises(ValueError, match="no national average wage"):
        rank(table, wages={2008: 1.0})
