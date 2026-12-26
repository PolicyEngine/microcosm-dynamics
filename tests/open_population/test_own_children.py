"""Pin the count of each woman's own children at home on invented people."""

from __future__ import annotations

from dataclasses import FrozenInstanceError, replace
from fractions import Fraction
from functools import cache
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.engine.loop import (
    PeriodContext,
    SyntheticPersonIdAllocator,
)
from populace_dynamics.open_population.acs_bridge import InvalidHousehold
from populace_dynamics.open_population.conventions import (
    OUT_OF_DOMAIN_COLUMNS,
    ConventionSource,
    ConventionStatus,
)
from populace_dynamics.open_population.errors import OpenPopulationError
from populace_dynamics.open_population.live_fertility import (
    BirthDecadeRule,
    LiveRosterFertility,
    ParitySeedMissing,
)
from populace_dynamics.open_population.own_children import (
    OWN_CHILDREN_GAPS,
    CoupleChildren,
    InvalidOwnChildrenInput,
    InvalidOwnChildrenRule,
    OwnChildrenRule,
    count_own_children,
    coverage,
    own_children_seed,
)

SOURCE = ConventionSource("invented rule", ConventionStatus.INVENTED)
PARENT_ONLY = OwnChildrenRule(CoupleChildren.RECORDED_PARENT_ONLY, SOURCE, 49)
OF_THE_COUPLE = OwnChildrenRule(CoupleChildren.WOMAN_OF_THE_COUPLE, SOURCE, 49)
ROLES = {
    "R": "reference_person",
    "S": "spouse",
    "P": "unmarried_partner",
    "C": "child",
    "T": "parent",
    "O": "other_member",
    "N": "noninstitutional_resident",
}
SEXES = {"F": "female", "M": "male"}
CASES = """
A1 R F34 100   A2 S M36 90   A3 C F7 80   A4 C M0 70
B1 R M50 60    B2 S F41 50   B3 C M12 40  B4 C M30 45
C1 R F48 30    C2 C F20 35   C3 O F1 25
D1 R M30 20    D2 P F29 22   D3 C M3 24   D4 O M6 26
E1 R F35 10    E2 S F33 11   E3 C M5 12
F1 N F19 5
G1 R F45 15    G2 O M22 16   G3 C F-1 17
H1 R F60 8
J1 R M25 6     J2 S F24 42   J3 T F48 44
K1 R M45 9     K2 C F20 7    K3 C M3 4
"""


def people_of(text, married=()):
    """Read persons and start ages; the couples of ``married`` are wed."""
    cells = text.split()
    rows = []
    for name, role, person, weight in zip(*[iter(cells)] * 4, strict=True):
        wed = name[0] in married and role in "RS"
        rows.append(
            {
                "household": name[0],
                "person_number": int(name[1:]),
                "sex": SEXES[person[0]],
                "person_weight": float(weight),
                "relationship": ROLES[role],
                "marital_status": "married" if wed else "never_married",
                "start_age": int(person[1:]),
            }
        )
    persons = pd.DataFrame(rows)
    return persons, persons.pop("start_age").to_numpy()


def cases():
    return people_of(CASES, married="ABEJ")


def by_name(counts):
    people = counts.people
    return people.set_index(
        people["household"].astype(str) + people["person_number"].astype(str)
    )


def known(counts):
    """Counts of the women who have one."""
    column = by_name(counts)["own_children"].dropna()
    return {name: int(value) for name, value in column.items()}


def named(counts, status):
    people = by_name(counts)
    return set(people.index[people["status"] == status])


def count(text, rule=OF_THE_COUPLE, married=()):
    return count_own_children(*people_of(text, married), rule)


# --- the worked households --------------------------------------------------


def test_recorded_parent_only():
    counts = count_own_children(*cases(), PARENT_ONLY)
    women = {"A1": 2, "C1": 1, "J3": 1, "G1": 0, "J2": 0, "K2": 0}
    assert known(counts) == {**women, "A3": 0, "C3": 0}
    assert named(counts, "counted") == set(women)
    assert named(counts, "under_birth_ages") == {"A3", "C3"}
    assert named(counts, "possible_child") == {"B2", "C2", "D2"}
    assert named(counts, "two_possible_mothers") == {"E1", "E2"}
    assert named(counts, "group_quarters") == {"F1"}
    assert named(counts, "past_birth_ages") == {"H1"}
    assert named(counts, "not_yet_born") == {"G3"}
    assert counts.rule is PARENT_ONLY
    table = coverage(counts).groupby("status")[
        ["women", "weight", "weighted_children"]
    ]
    totals = table.sum()
    assert totals.loc["counted"].tolist() == [6, 238, 274]
    assert totals.loc["possible_child", ["women", "weight"]].tolist() == [
        *(3, 107)
    ]


def test_woman_of_the_couple():
    counts = count_own_children(*cases(), OF_THE_COUPLE)
    people = by_name(counts)
    assert people.loc["B2", "own_children"] == 1
    assert people.loc["B2", "ties_too_close"] == 1
    assert named(counts, "possible_child") == {"C2", "D2"}
    assert named(counts, "two_possible_mothers") == {"E1", "E2"}
    totals = (
        coverage(counts)
        .groupby("status")[["women", "weight", "weighted_children"]]
        .sum()
    )
    assert totals.loc["counted"].tolist() == [7, 288, 324]
    assert totals.loc["possible_child", ["women", "weight"]].tolist() == [
        *(2, 57)
    ]


@pytest.mark.parametrize("rule", [PARENT_ONLY, OF_THE_COUPLE])
def test_two_women_stay_unknown_if_one_is_recorded_as_never_married(rule):
    persons, ages = cases()
    second = (persons["household"] == "E") & (persons["person_number"] == 2)
    persons.loc[second, "marital_status"] = "never_married"
    counts = count_own_children(persons, ages, rule)
    assert named(counts, "two_possible_mothers") == {"E1", "E2"}


@pytest.mark.parametrize(
    ("rule", "counts_to", "left", "weights"),
    [
        (PARENT_ONLY, 40, {"C1", "J3", "G1"}, {"45_49": 89}),
        # Of these, B2 is 41 and weighs 50.
        (
            OF_THE_COUPLE,
            40,
            {"B2", "C1", "J3", "G1"},
            {"40_44": 50, "45_49": 89},
        ),
        # G1 is exactly 45, C1 and J3 are 48.
        (PARENT_ONLY, 45, {"C1", "J3"}, {"45_49": 74}),
    ],
)
def test_children_at_home_count_only_up_to_the_rule_s_age(
    rule, counts_to, left, weights
):
    whole = count_own_children(*cases(), rule)
    counts = count_own_children(*cases(), replace(rule, counts_to=counts_to))
    assert named(counts, "children_may_have_left") == left
    assert left <= named(whole, "counted")
    assert known(counts) == {
        name: number
        for name, number in known(whole).items()
        if name not in left
    }
    # Nobody else changes.
    others = ~by_name(whole).index.isin(left)
    pd.testing.assert_frame_equal(
        by_name(counts)[others], by_name(whole)[others]
    )
    rows = coverage(counts).set_index("status").loc["children_may_have_left"]
    assert rows["weighted_children"].isna().all()
    assert rows["women"].sum() == len(left)
    found = rows[rows["women"] > 0].set_index("age_group")["weight"]
    assert found.to_dict() == weights


def test_an_older_woman_keeps_the_reason_that_she_has_already():
    rule = replace(OF_THE_COUPLE, counts_to=40)
    counts = count("Z1 R M50 1 Z2 O F48 1 Z3 C F9 1", rule)
    assert named(counts, "possible_child") == {"Z2"}
    counts = count("Z1 R M50 1 Z2 O F48 1", rule)
    assert named(counts, "children_may_have_left") == {"Z2"}


def test_ties_that_are_no_earlier_births():
    people = by_name(count_own_children(*cases(), OF_THE_COUPLE))
    unborn = people["ties_not_yet_born"].dropna()
    close = people["ties_too_close"].dropna()
    assert unborn[unborn > 0].to_dict() == {"G1": 1}
    assert close[close > 0].to_dict() == {"B2": 1}
    persons, _ = cases()
    men = (persons["sex"] == "male").to_numpy()
    assert people["ties_not_yet_born"].isna().to_numpy().tolist() == (
        men.tolist()
    )
    assert people["ties_too_close"].isna().to_numpy().tolist() == men.tolist()
    assert people["own_children"].dtype == pd.Int64Dtype()
    # The woman herself, 14 years older than the first child.
    counts = count("Z1 R F30 1 Z2 C M16 1 Z3 C M15 1 Z4 C F-1 1")
    row = by_name(counts).loc["Z1"]
    assert row[
        ["own_children", "ties_not_yet_born", "ties_too_close"]
    ].tolist() == [1, 1, 1]


def test_who_can_still_be_a_mother():
    # The reference person's mother isn't the mother of her son's child,
    # but may be the mother of somebody else in the household.
    alone = "Z1 R M25 1 Z2 T F48 1 Z3 C F2 1"
    assert known(count(alone))["Z2"] == 1
    assert named(count(alone + " Z4 O F9 1"), "possible_child") == {"Z2"}
    # A child of the reference person whose mother is unclear may be any
    # other woman's: here a sister, recorded as another member.
    aunt = "Z1 R M40 1 Z2 O F38 1 Z3 C F9 1"
    assert named(count(aunt), "possible_child") == {"Z2"}
    # A recorded mother settles it.
    settled = "Z1 R F40 1 Z2 O F38 1 Z3 C F9 1"
    assert known(count(settled)) == {"Z1": 1, "Z2": 0, "Z3": 0}
    # So does the rule for couples, if it names the wife.
    wife = "Z1 R M40 1 Z2 S F39 1 Z3 O F38 1 Z4 C F9 1"
    assert known(count(wife, married="Z")) == {"Z2": 1, "Z3": 0, "Z4": 0}
    assert named(count(wife, PARENT_ONLY, "Z"), "possible_child") == {
        *("Z2", "Z3")
    }
    # A reference person without parents at home has no mother there.
    assert known(count("Z1 R M20 1 Z2 O F45 1")) == {"Z2": 0}
    # With an unclear marriage, she isn't exempt as a linked spouse is.
    unclear = "Z1 R M40 1 Z2 S F39 1 Z3 C F9 1"
    assert named(count(unclear), "possible_child") == {"Z2"}
    # An unmarried partner isn't her partner's mother, however old.
    couple = "Z1 R M20 1 Z2 P F45 1 Z3 T M50 1 Z4 T M51 1 Z5 T M52 1"
    assert known(count(couple)) == {"Z2": 0}


@pytest.mark.parametrize("rule", [PARENT_ONLY, OF_THE_COUPLE])
@pytest.mark.parametrize("roles", ["RS", "SR"])
def test_a_woman_over_49_can_be_a_childs_mother(rule, roles):
    """Two wives of 53 and 38 with a child of 10, either one listed first."""
    older, younger = roles
    home = f"Z1 {older} F53 1 Z2 {younger} F38 1 Z3 C F10 1"
    counts = count(home, rule, married="Z")
    assert named(counts, "past_birth_ages") == {"Z1"}
    assert named(counts, "two_possible_mothers") == {"Z2"}
    assert known(counts) == {"Z3": 0}


def test_a_gap_of_exactly_15_leaves_another_woman_open():
    assert named(count("Z1 R M40 1 Z2 O F24 1 Z3 C F9 1"), "possible_child")
    assert known(count("Z1 R M40 1 Z2 O F23 1 Z3 C F9 1"))["Z2"] == 0


def test_a_grandmother_recorded_second_isnt_the_mother():
    """Both parents of the reference person live there, the man first."""
    counts = count("Z1 R M25 1 Z2 T M50 1 Z3 T F48 1 Z4 C F2 1")
    assert known(counts) == {"Z3": 1, "Z4": 0}


def test_an_unclear_couple_needs_a_second_possible_mother():
    # Nobody is recorded as married, so the wife's link is unclear.
    counts = count("Z1 R F40 1 Z2 S F24 1 Z3 C F9 1")
    assert named(counts, "two_possible_mothers") == {"Z1", "Z2"}
    counts = count("Z1 R F40 1 Z2 S F23 1 Z3 C F9 1")
    assert known(counts) == {"Z1": 1, "Z2": 0, "Z3": 0}


def test_two_recorded_partners_are_unclear_too():
    counts = count("Z1 R F35 1 Z2 P F33 1 Z3 P F34 1 Z4 C M5 1")
    assert named(counts, "two_possible_mothers") == {"Z1", "Z2", "Z3"}


def test_two_women_as_the_reference_persons_parents():
    counts = count("Z1 R M20 1 Z2 T F45 1 Z3 T F46 1")
    assert named(counts, "two_possible_mothers") == {"Z2", "Z3"}


def test_ages_at_the_edges():
    counts = count(
        "Y1 R F49 1 Y2 C F34 1 X1 R F50 1 W1 R F15 1 W2 C F0 1 V1 R F14 1"
    )
    assert known(counts) == {"Y1": 1, "Y2": 0, "W1": 1, "W2": 0, "V1": 0}
    assert named(counts, "past_birth_ages") == {"X1"}
    assert named(counts, "under_birth_ages") == {"W2", "V1"}


def test_coverage_has_every_cell_and_never_reads_an_unknown_as_zero():
    counts = count_own_children(*cases(), PARENT_ONLY)
    table = coverage(counts)
    statuses = [
        *("not_yet_born", "past_birth_ages", "under_birth_ages"),
        *("group_quarters", "two_possible_mothers", "possible_child"),
        *("children_may_have_left", "counted"),
    ]
    groups = [
        *("unborn", "under_15", "15_19", "20_24", "25_29", "30_34"),
        *("35_39", "40_44", "45_49", "50_and_over"),
    ]
    assert list(zip(table["status"], table["age_group"], strict=True)) == [
        (status, group) for status in statuses for group in groups
    ]
    persons, _ = cases()
    women = persons["sex"] == "female"
    assert table["women"].sum() == women.sum()
    assert table["weight"].sum() == persons.loc[women, "person_weight"].sum()
    gives_count = table["status"].isin(["counted", "under_birth_ages"])
    assert table["weighted_children"].notna().equals(gives_count)
    cell = table.set_index(["status", "age_group"])
    assert cell.loc[("counted", "30_34")].tolist() == [1, 100, 200]
    assert cell.loc[("counted", "25_29")].tolist() == [0, 0, 0]
    assert cell.loc[("past_birth_ages", "50_and_over"), "women"] == 1
    assert cell.loc[("not_yet_born", "unborn"), "weight"] == 17


def test_sums_of_weights_do_not_depend_on_the_order_of_rows():
    """A running sum loses the small weights beside the large one."""
    weights = [1e16, 1.0, 1.0, 1.0, 0.1, 0.2, 0.3]
    persons, ages = people_of(
        " ".join(
            f"{home}1 R F30 {weight!r} {home}2 C M5 1"
            for home, weight in zip("ABCDEFG", weights, strict=True)
        )
    )
    exact = float(sum(map(Fraction, weights)))
    rng = np.random.default_rng(20261225)
    for _ in range(50):
        order = rng.permutation(len(persons))
        table = coverage(
            count_own_children(persons.iloc[order], ages[order], PARENT_ONLY)
        ).set_index(["status", "age_group"])
        row = table.loc[("counted", "30_34")]
        assert row["weight"] == exact
        assert row["weighted_children"] == exact


def test_gaps_name_their_direction():
    counts = count_own_children(*cases(), PARENT_ONLY)
    assert counts.gaps is OWN_CHILDREN_GAPS
    assert {name: gap.direction for name, gap in counts.gaps.items()} == {
        "left_home": "too_low",
        "died": "too_low",
        "lives_elsewhere": "too_low",
        "birth_before_15": "too_low",
        "step_or_adopted": "too_high",
        "couple_rule": "either",
    }
    assert all(gap.sentence.endswith(".") for gap in counts.gaps.values())
    with pytest.raises(FrozenInstanceError):
        counts.rule = OF_THE_COUPLE


# --- the seed ----------------------------------------------------------------


def identifiers(without=("A4", "G3")):
    persons, ages = cases()
    names = persons["household"] + persons["person_number"].astype(str)
    ids = pd.array(range(100, 100 + len(persons)), dtype="Int64")
    ids[names.isin(without).to_numpy()] = pd.NA
    table = persons[["household", "person_number"]].assign(person_id=ids)
    return table, names, persons, ages


def seeded_births(rule, outside=()):
    """The seed by name, and birth orders if every woman has a birth.

    ``outside`` are the women whom live fertility has to leave out.
    """
    table, names, persons, ages = identifiers()
    seed = own_children_seed(count_own_children(persons, ages, rule), table)
    assert seed.method == "own_children_in_household"
    assert seed.source is SOURCE
    name_of = dict(zip(table["person_id"], names, strict=True))
    here = table["person_id"].notna().to_numpy()
    roster = seed.seed(
        pd.DataFrame(
            {
                "person_id": table["person_id"][here].astype("int64"),
                "sex": persons["sex"][here],
                "birth_year": 2013 - ages[here],
            }
        ).reset_index(drop=True)
    )
    chances = {
        (age, parity, decade): 1.0
        for age in range(15, 50)
        for parity in range(4)
        for decade in (1960, 1970, 1980, 1990)
    }
    step = LiveRosterFertility(
        SimpleNamespace(fertility=chances),
        BirthDecadeRule("refuse", SOURCE),
        materialize=lambda *args: pytest.fail("not needed"),
        draws=lambda ids, context: np.full(len(ids), 0.5),
    )
    context = PeriodContext(
        period_index=1,
        year=2014,
        draw_index=0,
        metadata={"synthetic_id_allocator": SyntheticPersonIdAllocator(900)},
        rng_registry=None,
        person_ordinals={},
    )
    parity = {name_of[key]: value for key, value in seed.parity.items()}
    if outside:
        roster[OUT_OF_DOMAIN_COLUMNS["fertility"]] = (
            roster["person_id"].map(name_of).isin(outside)
        )
    _, births = step.generate_events(roster, context)
    mothers = births["parent_person_id"].map(name_of)
    return parity, dict(zip(mothers, births["birth_order"], strict=True))


def test_seed_lets_live_fertility_draw_the_next_birth():
    with pytest.raises(ParitySeedMissing):
        seeded_births(OF_THE_COUPLE)
    parity, orders = seeded_births(
        OF_THE_COUPLE, ["C2", "D2", "E1", "E2", "F1"]
    )
    assert parity == {
        **{"A1": 2, "B2": 1, "C1": 1, "J3": 1, "G1": 0, "J2": 0, "K2": 0},
        **{"A3": 0, "C3": 0},
    }
    second = dict.fromkeys(("B2", "C1", "J3"), 2)
    assert orders == {"A1": 3, **second, "G1": 1, "J2": 1, "K2": 1}


@pytest.mark.parametrize("step", [-1, 5])
def test_a_count_belongs_to_the_person_and_not_to_the_place(step):
    """The table of IDs names the people in another order than the survey."""
    text = "Z1 R F40 1 Z2 C F9 1 Z3 C F8 1 Z4 C F7 1 Y1 R F30 1 Y2 C F3 1"
    persons, ages = people_of(text + " X1 R F20 1")
    table = persons[["household", "person_number"]].assign(
        person_id=[70, 10, 60, 20, 50, 30, 40]
    )
    order = [place * step % 7 for place in range(7)]
    assert order != list(range(7))
    counts = count_own_children(persons, ages, PARENT_ONLY)
    seed = own_children_seed(counts, table.iloc[order])
    girls = dict.fromkeys((10, 60, 20, 30), 0)
    assert dict(seed.parity) == {70: 3, 50: 1, 40: 0, **girls}


def test_ids_with_missing_values_are_stored_as_nullable_integers():
    persons, ages = people_of("Z1 R F40 1 Z2 C F9 1")
    counts = count_own_children(persons, ages, PARENT_ONLY)
    table = persons[["household", "person_number"]]
    ids = pd.Series([2**53 + 1, None], dtype="Int64")
    seed = own_children_seed(counts, table.assign(person_id=ids))
    assert dict(seed.parity) == {2**53 + 1: 1}
    # As floats, this ID would already be another person's.
    with pytest.raises(InvalidOwnChildrenInput):
        own_children_seed(counts, table.assign(person_id=[7.0, np.nan]))
    assert "nullable ``Int64``" in own_children_seed.__doc__


def test_live_fertility_stops_for_women_above_the_rule_s_age():
    rule = replace(OF_THE_COUPLE, counts_to=40)
    unknown = ["C2", "D2", "E1", "E2", "F1", "B2", "C1", "J3"]
    with pytest.raises(ParitySeedMissing):
        seeded_births(rule, unknown)  # G1 is still in.
    parity, orders = seeded_births(rule, [*unknown, "G1"])
    assert parity == {"A1": 2, "J2": 0, "K2": 0, "A3": 0, "C3": 0}
    assert orders == {"A1": 3, "J2": 1, "K2": 1}


def test_seed_refuses_people_it_cannot_place():
    table, _, persons, ages = identifiers()
    counts = count_own_children(persons, ages, OF_THE_COUPLE)
    twice = pd.concat([table, table.iloc[:1].assign(person_id=999)])
    same_id = table.assign(person_id=pd.array([7] * len(table), "Int64"))
    strangers = table.assign(household="Z")
    # Without a refusal, the one stranger would get the last person's count.
    stranger = table.assign(household=["Z", *table["household"].iloc[1:]])
    numbers = table.assign(household=range(len(table)))
    unnamed = table.drop(columns="person_id")
    floats = table.assign(person_id=np.arange(len(table), dtype=float))
    for bad in (
        *(twice, same_id, strangers, stranger, numbers, unnamed, floats),
        None,
    ):
        with pytest.raises(InvalidOwnChildrenInput):
            own_children_seed(counts, bad)
    with pytest.raises(InvalidOwnChildrenInput):
        own_children_seed(counts.people, table)
    empty = own_children_seed(counts, table.iloc[:0])
    assert dict(empty.parity) == {}


def two_numbered_homes():
    """Homes 0 and 1. Person 0 is the mother, of one child or of two."""
    text = "Y0 R F30 1 Y1 C F3 1 Z0 R F40 1 Z1 C F9 1 Z2 C F8 1"
    persons, ages = people_of(text)
    persons["household"] = persons["household"].map({"Y": 0, "Z": 1})
    table = persons[["household", "person_number"]].astype(object)
    table["person_id"] = [31, 32, 33, 34, 35]
    return count_own_children(persons, ages, PARENT_ONLY), table


def with_key(table, column, key, other):
    """The table with ``other`` wherever ``column`` holds ``key``."""
    cells = [other if cell == key else cell for cell in table[column]]
    return table.assign(
        **{column: pd.Series(cells, index=table.index, dtype=object)}
    )


@pytest.mark.parametrize("column", ("household", "person_number"))
@pytest.mark.parametrize(
    "same",
    (
        *(bool, np.bool_, float, np.float64, Fraction, str),
        *(lambda key: np.timedelta64(key, "ns"), lambda key: None),
        *(lambda key: np.nan, lambda key: pd.NA),
    ),
)
def test_a_seed_key_is_one_that_the_survey_could_hold(same, column):
    """``True`` equals 1 and ``False`` 0, alone and beside whole numbers."""
    counts, table = two_numbered_homes()
    for key, rows in (
        *((0, rows) for rows in ([0, 1, 2, 3, 4], [1, 0], [0])),
        *((1, rows) for rows in ([0, 1, 2, 3, 4], [0, 3], [3])),
    ):
        some = with_key(table.iloc[rows], column, key, same(key))
        with pytest.raises(InvalidOwnChildrenInput):
            own_children_seed(counts, some)


@pytest.mark.parametrize("column", ("household", "person_number"))
def test_counted_people_need_the_survey_s_keys_too(column):
    counts, table = two_numbered_homes()
    for key in (0, 1):
        people = with_key(counts.people, column, key, bool(key))
        with pytest.raises(InvalidOwnChildrenInput, match=column):
            own_children_seed(replace(counts, people=people), table)


def test_whole_keys_read_the_same_in_any_type():
    counts, table = two_numbered_homes()
    seed = dict(own_children_seed(counts, table).parity)
    assert seed == {31: 1, 32: 0, 33: 2, 34: 0, 35: 0}
    for dtype in ("int8", "uint64", ">i4", "Int64", "category", object):
        columns = dict.fromkeys(("household", "person_number"), dtype)
        same = own_children_seed(counts, table.astype(columns))
        assert dict(same.parity) == seed


@pytest.mark.parametrize(
    ("column", "rows"), (("household", [3, 2]), ("person_number", [0, 2]))
)
def test_a_text_key_is_compared_whole(column, rows):
    """Some versions of pandas take "1" with a NUL at the end for "1"."""
    counts, table = two_numbered_homes()
    texts = dict.fromkeys(("household", "person_number"), str)
    counts = replace(counts, people=counts.people.astype(texts))
    some = table.iloc[rows].astype(texts)
    assert own_children_seed(counts, some).parity[33] == 2
    key = some[column].iloc[0]
    for tail in ("\0", "\0x"):
        some[column] = [key, key + tail]
        for each in (some, some.iloc[::-1], some.iloc[1:]):
            with pytest.raises(InvalidOwnChildrenInput, match="holds a NUL"):
                own_children_seed(counts, each)


@pytest.mark.parametrize(
    ("column", "rows"),
    (("household", [2, 3]), ("household", [1]), ("person_number", [1])),
)
def test_a_survey_key_holds_no_nul_character(column, rows):
    """The link code may refuse first, by how pandas compares the keys."""
    persons, ages = people_of("Y0 R F30 1 Y1 C F3 1 Z0 R F40 1 Z1 C F9 1")
    persons = persons.astype({"person_number": str})
    counts = count_own_children(persons, ages, PARENT_ONLY)
    assert known(counts) == {"Y0": 1, "Y1": 0, "Z0": 1, "Z1": 0}
    key = "Y" if column == "household" else "1"
    persons.loc[rows, column] = key + "\0"
    with pytest.raises((InvalidOwnChildrenInput, InvalidHousehold)):
        count_own_children(persons, ages, PARENT_ONLY)


@pytest.mark.parametrize("value", (True, np.True_, 31.0, "31", 31.5))
def test_a_person_id_is_a_whole_number(value):
    counts, table = two_numbered_homes()
    for rest in ([32, 33, 34, 35], [None] * 4):
        ids = pd.Series([value, *rest], dtype=object)
        with pytest.raises(InvalidOwnChildrenInput):
            own_children_seed(counts, table.assign(person_id=ids))


# --- refusals ----------------------------------------------------------------


def test_rule_needs_all_three_parts():
    for couples, source in (
        ("recorded_parent_only", SOURCE),
        (None, SOURCE),
        (CoupleChildren.WOMAN_OF_THE_COUPLE, "a source"),
        (CoupleChildren.WOMAN_OF_THE_COUPLE, None),
    ):
        with pytest.raises(InvalidOwnChildrenRule):
            OwnChildrenRule(couples, source, 49)
    for counts_to in (14, 50, 40.0, "40", True, None):
        with pytest.raises(InvalidOwnChildrenRule):
            OwnChildrenRule(
                CoupleChildren.WOMAN_OF_THE_COUPLE, SOURCE, counts_to
            )
    for counts_to in (15, 49):
        assert replace(PARENT_ONLY, counts_to=counts_to).counts_to == counts_to
    with pytest.raises(TypeError):
        OwnChildrenRule(CoupleChildren.WOMAN_OF_THE_COUPLE, SOURCE)
    with pytest.raises(InvalidOwnChildrenRule):
        count_own_children(*cases(), "woman_of_the_couple")
    assert issubclass(InvalidOwnChildrenRule, OpenPopulationError)
    assert InvalidOwnChildrenRule.code != InvalidOwnChildrenInput.code


@pytest.mark.parametrize(
    "column",
    [
        *("household", "person_number", "sex", "person_weight"),
        *("relationship", "marital_status"),
    ],
)
def test_every_column_is_needed(column):
    persons, ages = cases()
    with pytest.raises(InvalidOwnChildrenInput):
        count_own_children(persons.drop(columns=column), ages, PARENT_ONLY)


@pytest.mark.parametrize(
    "column, value",
    [
        *(
            ("sex", value)
            for value in (
                *("Female", "unknown", None, 2, "", " male"),
                *("female\x00", "male\x00", "female\x00male"),
            )
        ),
        *(
            ("person_weight", value)
            for value in (-1.0, np.nan, np.inf, "9", None, True)
        ),
    ],
)
def test_unusable_cells_are_refused(column, value):
    persons, ages = cases()
    persons[column] = persons[column].astype(object)
    persons.loc[3, column] = value
    with pytest.raises(InvalidOwnChildrenInput):
        count_own_children(persons, ages, PARENT_ONLY)


def test_start_ages_have_to_be_whole_numbers_for_everybody():
    persons, ages = cases()
    for bad in (
        ages[:-1],
        np.append(ages, 3),
        np.where(ages == 0, -2, ages),
        ages + 0.5,
        ages.astype(str),
        [None, *ages[1:].tolist()],
        [True, *ages[1:].tolist()],
        5,
        None,
    ):
        with pytest.raises(InvalidOwnChildrenInput):
            count_own_children(persons, bad, PARENT_ONLY)
    assert known(count_own_children(persons, ages.tolist(), PARENT_ONLY))


def test_a_broken_household_passes_through():
    persons, ages = cases()
    persons.loc[1, "relationship"] = "reference_person"
    with pytest.raises(InvalidHousehold):
        count_own_children(persons, ages, PARENT_ONLY)


def test_an_empty_year_has_no_counts():
    persons, ages = cases()
    counts = count_own_children(persons.iloc[:0], ages[:0], PARENT_ONLY)
    assert len(counts.people) == 0
    assert coverage(counts)["women"].sum() == 0


# --- properties on drawn households ------------------------------------------


@cache
def drawn_files():
    """200 files of eight households with any mix of roles and ages."""
    rng = np.random.default_rng(20261224)
    files = []
    for _ in range(200):
        rows = []
        for household in range(8):
            roles = ["R"]
            roles += ["S"] * int(rng.random() < 0.4)
            roles += ["P"] * int(rng.choice([0, 1, 2], p=[0.7, 0.25, 0.05]))
            roles += ["T"] * int(rng.integers(0, 4) * (rng.random() < 0.3))
            roles += ["C"] * int(rng.integers(0, 4))
            roles += ["O"] * int(rng.integers(0, 3) * (rng.random() < 0.5))
            if rng.random() < 0.1:
                roles = ["N"]
            wed = rng.random() < 0.8
            for number, role in enumerate(roles):
                spans = {"C": (-1, 30), "O": (-1, 50), "T": (35, 70)}
                low, high = spans.get(role, (15, 55))
                rows.append(
                    {
                        "household": household,
                        "person_number": number,
                        "sex": str(rng.choice(["female", "male"])),
                        "person_weight": float(rng.integers(1, 200)),
                        "relationship": ROLES[role],
                        "marital_status": (
                            "married"
                            if role in "RS" and wed and "S" in roles
                            else "never_married"
                        ),
                        "start_age": int(rng.integers(low, high + 1)),
                    }
                )
        persons = pd.DataFrame(rows)
        files.append((persons, persons.pop("start_age").to_numpy()))
    return files


def test_a_count_known_without_the_couple_rule_stays_the_same():
    settled = 0
    for persons, ages in drawn_files():
        first = count_own_children(persons, ages, PARENT_ONLY).people
        second = count_own_children(persons, ages, OF_THE_COUPLE).people
        has = first["own_children"].notna()
        assert (
            first.loc[has, "own_children"]
            .astype(int)
            .equals(second.loc[has, "own_children"].astype(int))
        )
        settled += int(second["own_children"].notna().sum() - has.sum())
    assert settled > 50


@pytest.mark.parametrize("rule", [PARENT_ONLY, OF_THE_COUPLE])
def test_a_lower_age_only_opens_the_older_women_s_counts(rule):
    opened = 0
    for number, (persons, ages) in enumerate(drawn_files()):
        counts_to = 15 + number % 35
        whole = count_own_children(persons, ages, rule).people
        part = count_own_children(
            persons, ages, replace(rule, counts_to=counts_to)
        ).people
        older = (whole["status"] == "counted") & (ages > counts_to)
        assert (part.loc[older, "status"] == "children_may_have_left").all()
        assert part.loc[older, "own_children"].isna().all()
        pd.testing.assert_frame_equal(part[~older], whole[~older])
        opened += int(older.sum())
    assert opened > 100


def test_counts_never_exceed_the_people_with_a_linked_parent():
    total = 0
    for persons, ages in drawn_files():
        # Tied people: children, and a reference person with one or two
        # parents at home. Worked out without the package's links.
        role = persons["relationship"]
        parents = role.eq("parent").groupby(persons["household"]).sum()
        tied = role.eq("child") | (
            role.eq("reference_person")
            & persons["household"].map(parents).isin([1, 2])
        )
        most = tied.groupby(persons["household"]).sum()
        counts = count_own_children(persons, ages, OF_THE_COUPLE).people
        made = counts.groupby("household")["own_children"].sum()
        assert (made <= most).all()
        total += int(made.sum())
    assert total > 500


def test_the_order_of_rows_does_not_matter():
    rng = np.random.default_rng(20261224)
    key = ["household", "person_number"]
    for persons, ages in drawn_files():
        order = rng.permutation(len(persons))
        shuffled = count_own_children(
            persons.iloc[order], ages[order], OF_THE_COUPLE
        ).people
        assert shuffled["person_number"].tolist() == (
            persons["person_number"].iloc[order].tolist()
        )
        pd.testing.assert_frame_equal(
            shuffled.sort_values(key, ignore_index=True),
            count_own_children(persons, ages, OF_THE_COUPLE).people,
        )


@pytest.mark.parametrize("rule", [PARENT_ONLY, OF_THE_COUPLE])
def test_an_added_baby_only_leaves_counts_open(rule):
    opened = 0
    for persons, ages in drawn_files():
        homes = persons.loc[
            persons["relationship"] == "reference_person", "household"
        ]
        if homes.empty:
            continue
        baby = {
            "household": homes.iloc[0],
            "person_number": 99,
            "sex": "female",
            "person_weight": 1.0,
            "relationship": "other_member",
            "marital_status": "never_married",
        }
        more = pd.concat([persons, pd.DataFrame([baby])], ignore_index=True)
        before = count_own_children(persons, ages, rule).people
        after = count_own_children(more, np.append(ages, 0), rule).people
        after = after.iloc[:-1]
        changed = (before["status"] != after["status"]).to_numpy()
        assert (before.loc[changed, "status"] == "counted").all()
        assert (after.loc[changed, "status"] == "possible_child").all()
        wed = (persons["marital_status"] == "married").to_numpy()
        role = persons["relationship"].to_numpy()
        safe = (role == "reference_person") | ((role == "spouse") & wed)
        # Two spouses can't occur here, so a married one is linked.
        assert not (changed & safe).any()
        pd.testing.assert_frame_equal(before[~changed], after[~changed])
        opened += int(changed.sum())
    assert opened > 20


# --- births and fates, drawn without the package ------------------------------


class Home:
    """One invented household: what's written, and what's true."""

    def __init__(self, number):
        self.number = number
        self.rows = []
        self.truth = {}

    def add(self, role, sex, age, married=False):
        self.rows.append(
            {
                "household": self.number,
                "person_number": len(self.rows) + 1,
                "sex": SEXES[sex],
                "person_weight": 1.0,
                "relationship": ROLES[role],
                "marital_status": "married" if married else "divorced",
                "start_age": age,
            }
        )
        return len(self.rows)

    def woman(self, person, *, fates=(), at_home=0, step=0, open_=False):
        """Births less those gone, plus stepchildren 15 or more younger."""
        births = at_home + len(fates)
        gone = sum(fates.count(f) for f in ("left", "died", "elsewhere"))
        assert gone == len(fates)
        self.truth[person] = None if open_ else births - gone + step


def drawn_births(rng, age, youngest=0, oldest=99):
    """Ages of living children at home, and the fates of the others."""
    top = min(age - 15, oldest)
    home, gone = [], []
    for _ in range(int(rng.integers(0, 4))):
        if top < youngest:
            break
        child = int(rng.integers(youngest, top + 1))
        fate = str(
            rng.choice(
                ["home", "left", "died", "elsewhere"], p=[0.6, 0.2, 0.05, 0.15]
            )
        )
        if fate == "home":
            home.append(child)
        else:
            gone.append(fate)
    return home, tuple(gone)


def draw_home(rng, number):
    home = Home(number)
    kind = int(rng.integers(0, 6))

    def children(ages, role="C"):
        for age in ages:
            who = home.add(role, "F" if rng.random() < 0.5 else "M", age)
            if home.rows[-1]["sex"] == "female" and 15 <= age <= 49:
                home.woman(who)

    if kind in (0, 1):
        # A mother alone, or a man and his wife. Everybody else is tied to
        # the reference person, so nothing is left open.
        age = int(rng.integers(18, 50))
        if kind == 0:
            mother = home.add("R", "F", age)
        else:
            home.add("R", "M", int(rng.integers(20, 70)), married=True)
            mother = home.add("S", "F", age, married=True)
        at_home, fates = drawn_births(rng, age)
        steps = rng.integers(0, 30, int(rng.integers(0, 3))).tolist()
        near = sum(age - step >= 15 for step in steps)
        home.woman(mother, fates=fates, at_home=len(at_home), step=near)
        children([*at_home, *steps])
        if rng.random() < 0.2:
            home.add("C", "F", -1)
    elif kind == 2:
        # A man and his partner. Her children from before aren't his, so
        # the survey calls them other members and leaves her open.
        home.add("R", "M", int(rng.integers(25, 60)))
        age = int(rng.integers(30, 50))
        mother = home.add("P", "F", age)
        shared, fates = drawn_births(rng, age, oldest=14)
        before = rng.integers(0, 15, int(rng.integers(0, 2))).tolist()
        home.woman(
            mother, fates=fates, at_home=len(shared), open_=bool(before)
        )
        children(shared)
        children(before, "O")
    elif kind == 3:
        # Two women, both 15 or more years older than every child.
        ages = rng.integers(30, 50, 2).tolist()
        wed = bool(rng.random() < 0.5)
        first = home.add("R", "F", ages[0], married=wed)
        second = home.add("S" if wed else "P", "F", ages[1], married=wed)
        at_home, fates = drawn_births(rng, ages[0], oldest=14)
        home.woman(
            first, fates=fates, at_home=len(at_home), open_=bool(at_home)
        )
        home.woman(second, open_=bool(at_home))
        children(at_home)
    elif kind == 4:
        # The reference person's mother lives there too, with or without
        # the reference person's wife. A brother or sister is another
        # member and may be the mother's child.
        young = int(rng.integers(18, 26))
        age = int(rng.integers(young + 15, 50))
        wife = bool(rng.random() < 0.5)
        who = home.add("R", "M" if wife else "F", young, married=wife)
        if wife:
            who = home.add("S", "F", int(rng.integers(18, 30)), married=True)
        mother = home.add("T", "F", age)
        siblings = rng.integers(0, 15, int(rng.integers(0, 2))).tolist()
        _, fates = drawn_births(rng, age)
        home.woman(
            mother,
            fates=fates,
            at_home=1 + len(siblings),
            open_=bool(siblings),
        )
        grandchildren, gone = drawn_births(rng, 18, oldest=3)
        home.woman(who, fates=gone, at_home=len(grandchildren))
        children(grandchildren)
        children(siblings, "O")
    else:
        # A grown daughter at home. Her own child is the reference
        # person's grandchild, another member, and leaves her open.
        age = int(rng.integers(45, 50))
        mother = home.add("R", "F", age)
        daughters = rng.integers(20, 26, int(rng.integers(1, 3))).tolist()
        _, fates = drawn_births(rng, age)
        home.woman(mother, fates=fates, at_home=len(daughters))
        babies, gone = drawn_births(rng, 20, oldest=4)
        for position, daughter in enumerate(daughters):
            who = home.add("C", "F", daughter)
            home.woman(
                who,
                fates=gone if position == 0 else (),
                at_home=len(babies) if position == 0 else 0,
                open_=bool(babies),
            )
        children(babies, "O")
    return home


def test_counts_equal_births_less_the_children_who_are_gone():
    rng = np.random.default_rng(20261224)
    counted = unknown = 0
    for _ in range(200):
        homes = [draw_home(rng, number) for number in range(8)]
        persons = pd.DataFrame([row for home in homes for row in home.rows])
        ages = persons.pop("start_age").to_numpy()
        people = count_own_children(persons, ages, OF_THE_COUPLE).people
        for person in people[persons["sex"] == "female"].itertuples():
            if not 15 <= person.start_age <= 49:
                continue
            truth = homes[person.household].truth[person.person_number]
            if truth is None:
                assert person.own_children is pd.NA, person
                unknown += 1
            else:
                assert person.own_children == truth, person
                counted += 1
    assert counted >= 200
    assert unknown >= 100
