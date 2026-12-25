"""Test spouses outside the cohort, on invented people only.

The one published input is the life table for men of 2010 in
data/external/nchs_life_tables_2010.json.
"""

from __future__ import annotations

import dataclasses
import json
import math
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.cohorts import psid2010
from populace_dynamics.cola_track_a import invented, prepare_track_a_cohort
from populace_dynamics.cola_track_a.adapters import (
    adopt_marital_state,
    build_period_modules,
    claiming_schedule,
    widowhood_marital_step,
)
from populace_dynamics.cola_track_a.opening import MARITAL_COLUMNS
from populace_dynamics.cola_track_a.outside_spouses import (
    OutsideSpouseError,
    OutsideSpouses,
    find_outside_spouses,
    outside_spouse_step,
)
from populace_dynamics.engine.loop import (
    MaritalStepResult,
    PeriodContext,
    PeriodModules,
    ProjectionEngine,
)
from populace_dynamics.engine.rng import ProjectionRNGRegistry
from populace_dynamics.engine.steps import advance_age, apply_mortality
from tests.cola_track_a.test_assembly import (
    CONFIG,
    invented_di_rates,
    invented_mortality,
    invented_params,
)

_GAP = {"male": 3, "female": -3}
_TABLE_COLUMNS = [
    *("person_id", "spouse_person_id", "spouse_sex", "sex_source"),
    *("spouse_birth_year", "birth_year_source", "refusal"),
]
_REASONS = (
    "named_by_member",
    "spouse_named_twice",
    "spouse_dead_at_opening",
    "spouse_birth_year_unknown",
    "spouse_age_out_of_range",
)


def _members(*rows) -> pd.DataFrame:
    """Rows of ID, sex, birth year, status, spouse and spouse's birth."""
    frame = pd.DataFrame(
        rows,
        columns=[
            *("person_id", "sex", "birth_year", "marital_status"),
            *("spouse_person_id", "linked_spouse_birth_year"),
        ],
    )
    return frame.astype(
        {"spouse_person_id": "Int64", "linked_spouse_birth_year": "Int64"}
    )


def _opening(members: pd.DataFrame, year: int = 2010) -> pd.DataFrame:
    """Give the members the opening slice that the marital step needs."""
    missing = pd.array([pd.NA] * len(members), dtype="Int64")
    return (
        pd.DataFrame(
            {
                "person_id": members["person_id"],
                "year": year,
                "age": year - members["birth_year"],
                "sex": members["sex"],
                "birth_year": members["birth_year"],
                "marital_status": members["marital_status"],
                "spouse_person_id": members["spouse_person_id"],
                "widowhood_year": missing.copy(),
                "late_spouse_person_id": missing.copy(),
                "widowed_in_projection": False,
            }
        )
        .sort_values("person_id")
        .reset_index(drop=True)
    )


def _same(frame, context, *args):
    return frame


def _modules(marital, mortality=_same) -> PeriodModules:
    return PeriodModules(
        mortality=mortality,
        aging=advance_age,
        marital_core=marital,
        fertility=adopt_marital_state,
        disability=_same,
        earnings=_same,
        claiming=_same,
        household_composition=_same,
    )


def _inner(members):
    roster = frozenset(map(int, members["person_id"]))
    return partial(widowhood_marital_step, roster_ids=roster)


def _run(members, chances, *, end, mortality=_same, draw=0, **find):
    """Project the members with the step on; return slices and its log."""
    log = {}
    find = {"known_dead": (), **find}
    spouses = find_outside_spouses(members, opening_year=2010, **find)
    step = outside_spouse_step(
        _inner(members), spouses, death_probabilities=chances, log=log
    )
    result = ProjectionEngine(_modules(step, mortality)).project(
        _opening(members), end_year=end, draw_index=draw
    )
    return result.slices, log


def _constant(chance):
    return lambda frame, year: np.full(len(frame), chance)


def _check_log(log, spouses):
    """No spouse is lost: each year starts with last year's living."""
    table = spouses.table
    alive = table.loc[table["refusal"].isna(), "person_id"].tolist()
    assert len(alive) == spouses.account["outside"]
    for year in sorted(log):
        rows = log[year]
        assert list(rows) == ["person_id", "age", "probability", "outcome"]
        assert rows["person_id"].tolist() == alive
        gone = rows["outcome"] == "member_gone"
        assert rows["probability"].isna().equals(gone)
        assert set(rows["outcome"]) <= {"alive", "died", "member_gone"}
        alive = rows.loc[rows["outcome"] == "alive", "person_id"].tolist()


# Worked by hand.


def test_rosa_is_widowed_when_her_husband_reaches_eighty():
    asked = []

    def chances(frame, year):
        asked.append((year, *frame["age"], *frame["sex"]))
        return (frame["age"] >= 80).astype(float)

    rosa = _members((1, "female", 1950, "married", 900, 1932))
    slices, log = _run(rosa, chances, end=2015)
    assert asked == [
        (2011, 78, "male"),
        (2012, 79, "male"),
        (2013, 80, "male"),
    ]
    statuses = [frame["marital_status"].item() for frame in slices]
    assert statuses == ["married"] * 3 + ["widowed"] * 3
    last = slices[-1].iloc[0]
    assert last["widowhood_year"] == 2013
    assert last["late_spouse_person_id"] == 900
    assert pd.isna(last["spouse_person_id"])
    assert last["widowed_in_projection"]
    assert [log[year]["outcome"].tolist() for year in sorted(log)] == [
        *(["alive"], ["alive"], ["died"]),
        *([], []),
    ]
    for before, after in zip(slices, slices[1:], strict=False):
        assert before.dtypes.equals(after.dtypes)


def test_a_spouse_without_a_number_takes_the_gap():
    asked = {}

    def chances(frame, year):
        asked[year] = sorted(zip(frame["age"], frame["sex"], strict=True))
        return np.ones(len(frame))

    members = _members(
        (1, "male", 1950, "married", None, None),
        (2, "female", 1950, "married", None, None),
    )
    spouses = find_outside_spouses(
        members, opening_year=2010, known_dead=(), birth_year_gap=_GAP
    )
    assert spouses.table["spouse_birth_year"].tolist() == [1953, 1947]
    assert spouses.table["birth_year_source"].tolist() == ["gap", "gap"]
    slices, _ = _run(members, chances, end=2011, birth_year_gap=_GAP)
    assert asked == {2011: [(57, "female"), (63, "male")]}
    last = slices[-1]
    assert last["marital_status"].tolist() == ["widowed"] * 2
    assert last["widowhood_year"].tolist() == [2011] * 2
    assert last["late_spouse_person_id"].isna().all()


def _eleven() -> pd.DataFrame:
    return _members(
        (1, "female", 1950, "married", 2, 1949),
        (2, "male", 1949, "married", 1, 1950),
        (3, "female", 1950, "married", 900, 1932),
        (4, "male", 1950, "married", None, None),
        (5, "female", 1960, "married", 901, 1960),
        (6, "male", 1961, "married", 901, 1960),
        (7, "female", 1955, "married", 902, None),
        (8, "male", 1950, "divorced", None, None),
        (9, "female", 1950, "unknown", None, None),
        (10, "female", 1940, "married", None, None),
        (11, "male", 1940, "married", 10, 1940),
    )


def test_eleven_members_are_all_accounted_for():
    found = find_outside_spouses(
        _eleven(), opening_year=2010, known_dead=(), birth_year_gap=_GAP
    )
    assert isinstance(found, OutsideSpouses)
    assert found.opening_year == 2010
    assert list(found.table) == _TABLE_COLUMNS
    assert found.table["person_id"].tolist() == [3, 4, 5, 6, 7, 10]
    for name in ("spouse_person_id", "spouse_birth_year"):
        assert found.table[name].dtype == pd.Int64Dtype()
    table = found.table.set_index("person_id")
    assert table.index[table["refusal"].isna()].tolist() == [3, 4, 7]
    assert table["refusal"].dropna().to_dict() == {
        5: "spouse_named_twice",
        6: "spouse_named_twice",
        10: "named_by_member",
    }
    assert table["spouse_birth_year"].to_dict() == {
        **{3: 1932, 4: 1953, 5: 1960},
        **{6: 1960, 7: 1952, 10: 1937},
    }
    assert table["birth_year_source"].tolist() == [
        *("recorded", "gap", "recorded"),
        *("recorded", "gap", "gap"),
    ]
    assert table["spouse_sex"].tolist() == [
        *("male", "female", "male", "female", "male", "male")
    ]
    assert set(table["sex_source"]) == {"assumed_other"}
    assert found.account == {
        "by_status": {"divorced": 1, "married": 9, "unknown": 1},
        "rostered": 3,
        "not_mutual": 1,
        "outside": 3,
        "refused": {
            **dict.fromkeys(_REASONS, 0),
            "named_by_member": 1,
            "spouse_named_twice": 2,
        },
        "known_dead": 0,
        "sex_assumed": 3,
        "birth_year_by_gap": 2,
    }


def test_only_spouses_who_can_die_count_as_assumed():
    # 4's spouse has no number, so 3's is the only one of a recorded sex.
    # 7's is dead, and takes both counts down by one.
    account = find_outside_spouses(
        _eleven(),
        opening_year=2010,
        known_dead=[902, 77],
        birth_year_gap=_GAP,
        known_sex={900: "male", 901: "male"},
    ).account
    assert account["outside"] == 2
    assert account["refused"]["spouse_dead_at_opening"] == 1
    assert account["known_dead"] == 2
    assert account["sex_assumed"] == 1
    assert account["birth_year_by_gap"] == 1


def test_eleven_members_without_gaps():
    found = find_outside_spouses(_eleven(), opening_year=2010, known_dead=())
    table = found.table.set_index("person_id")
    for person in (4, 7):
        assert table.loc[person, "refusal"] == "spouse_birth_year_unknown"
        assert pd.isna(table.loc[person, "spouse_birth_year"])
        assert pd.isna(table.loc[person, "birth_year_source"])
    account = found.account
    assert (account["rostered"], account["outside"]) == (3, 1)
    assert sum(account["refused"].values()) == 5
    assert (account["sex_assumed"], account["birth_year_by_gap"]) == (1, 0)


def test_row_order_and_a_recorded_sex():
    shuffled = _eleven().sample(frac=1, random_state=1)
    one = find_outside_spouses(
        shuffled,
        opening_year=2010,
        known_dead=(),
        birth_year_gap=_GAP,
        known_sex={900: "female", 1234: "male"},
    ).table.set_index("person_id")
    assert one.index.tolist() == [3, 4, 5, 6, 7, 10]
    assert one.loc[3, "spouse_sex"] == "female"
    assert one.loc[3, "sex_source"] == "recorded"
    assert one.loc[7, "sex_source"] == "assumed_other"


# On drawn data, through the engine.


class _YearChances:
    """Chances of 0 or 1 by year, age and sex, for either mortality step."""

    def __init__(self, rng, share):
        self.dies = rng.random((2, 12, 130)) < share

    def __call__(self, frame, year):
        sex = (frame["sex"] == "male").to_numpy(dtype=int)
        age = frame["age"].to_numpy(dtype=int)
        return self.dies[sex, year - 2010, age].astype(float)

    def probabilities(self, frame):
        # The merged step passes the frame of the year before.
        return self(frame, int(frame["year"].iloc[0]) + 1)


def test_the_merged_step_widows_the_same_members():
    rng = np.random.default_rng(44)
    husband = rng.random(60) < 0.5
    births = rng.integers(1920, 1970, size=(60, 2))
    rows, partners = [], []
    for i in range(60):
        me, other = 2 * i + 1, 2 * i + 2
        sexes = ("male", "female") if husband[i] else ("female", "male")
        mine, theirs = map(int, births[i])
        rows.append((me, sexes[0], mine, "married", other, theirs))
        partners.append((other, sexes[1], theirs, "married", me, mine))
    chances = _YearChances(rng, 0.06)
    mortality = partial(apply_mortality, model=chances)
    outside, log = _run(
        _members(*rows), chances, end=2020, mortality=mortality
    )
    both = _members(*rows, *partners)
    inside = (
        ProjectionEngine(_modules(_inner(both), mortality))
        .project(_opening(both), end_year=2020, draw_index=0)
        .slices
    )
    _check_log(
        log,
        find_outside_spouses(
            _members(*rows), opening_year=2010, known_dead=()
        ),
    )
    seen = set()
    alive = {row[0] for row in (*rows, *partners)}
    for one, two in zip(outside, inside, strict=True):
        ids = set(two["person_id"])
        for me, *_ in rows:
            if {me, me + 1} <= alive:
                seen.add((me in ids, me + 1 in ids))
        alive = ids
        mine = two[two["person_id"] % 2 == 1].reset_index(drop=True)
        columns = ["person_id", "year", *MARITAL_COLUMNS]
        pd.testing.assert_frame_equal(one[columns], mine[columns])
    # A spouse, a member, both in one year, and neither.
    assert len(seen) == 4


@pytest.fixture(scope="module")
def cohort():
    return prepare_track_a_cohort(
        psid2010.build_psid2010_cohort(
            invented.invented_psid2010_inputs(seed=7)
        ),
        data_provenance="invented",
        config=CONFIG,
    )


@pytest.fixture(scope="module")
def broken(cohort):
    """Drop one partner of every second couple from the invented cohort."""
    members = cohort.persons.rename(
        columns={"marital_status_opening": "marital_status"}
    )
    couples = members[members["person_id"] < members["spouse_person_id"]]
    dropped = set(couples.sort_values("person_id")["person_id"].iloc[::2])
    return tuple(
        frame[~frame["person_id"].isin(dropped)].reset_index(drop=True)
        for frame in (members, cohort.initial_slice)
    )


def _project_broken(broken, *, chance=None, known_dead=()):
    members, opening = broken
    params = invented_params()
    modules = build_period_modules(
        roster_ids=frozenset(map(int, opening["person_id"])),
        population_model=invented_mortality(),
        di_rates=invented_di_rates(),
        fra_schedule=params,
        schedule=claiming_schedule(
            invented.invented_claiming_pmf(), max_table_year=2008
        ),
    )
    log = {}
    if chance is not None:
        spouses = find_outside_spouses(
            members, opening_year=2010, known_dead=known_dead
        )
        modules = dataclasses.replace(
            modules,
            marital_core=outside_spouse_step(
                modules.marital_core,
                spouses,
                death_probabilities=_constant(chance),
                log=log,
            ),
        )
        slices = ProjectionEngine(modules).project(
            opening, end_year=2020, draw_index=0
        )
        _check_log(log, spouses)
        return slices.slices, log
    return (
        ProjectionEngine(modules)
        .project(opening, end_year=2020, draw_index=0)
        .slices
    )


def test_the_step_moves_nothing_else(broken):
    members, opening = broken
    account = find_outside_spouses(
        members, opening_year=2010, known_dead=()
    ).account
    assert len(members) == len(opening) == 208
    assert account["by_status"]["married"] == 126
    assert (account["rostered"], account["outside"]) == (84, 42)
    without = _project_broken(broken)
    slices, log = _project_broken(broken, chance=0.3)
    others = [name for name in opening if name not in MARITAL_COLUMNS]
    widowed = 0
    for one, two in zip(without, slices, strict=True):
        pd.testing.assert_frame_equal(one[others], two[others])
        assert one.dtypes.equals(two.dtypes)
        widowed += int((two["marital_status"] == "widowed").sum())
        widowed -= int((one["marital_status"] == "widowed").sum())
    assert widowed > 0
    assert any("member_gone" in set(rows["outcome"]) for rows in log.values())


def test_one_dead_spouse_changes_nobody_elses_draw(broken):
    members, _ = broken
    table = find_outside_spouses(
        members, opening_year=2010, known_dead=()
    ).table
    first = table.iloc[0]
    one, log = _project_broken(broken, chance=0.3)
    two, less = _project_broken(
        broken, chance=0.3, known_dead={int(first["spouse_person_id"])}
    )
    for year in log:
        kept = log[year][log[year]["person_id"] != first["person_id"]]
        pd.testing.assert_frame_equal(kept.reset_index(drop=True), less[year])
    for before, after in zip(one, two, strict=True):
        pd.testing.assert_frame_equal(
            *(
                frame[frame["person_id"] != first["person_id"]]
                for frame in (before, after)
            )
        )


def test_the_same_seed_gives_the_same_deaths(broken):
    one, _ = _project_broken(broken, chance=0.3)
    two, _ = _project_broken(broken, chance=0.3)
    pd.testing.assert_frame_equal(one[-1], two[-1])


def test_ages_match_the_published_life_table():
    path = Path(__file__).parents[2] / "data" / "external"
    rows = json.loads(
        (path / "nchs_life_tables_2010.json").read_text(encoding="utf-8")
    )["tables"]["male"]
    qx = {row["age"]: row["qx"] for row in rows}
    lx = {row["age"]: row["lx"] for row in rows}
    assert round(lx[75], 2) == 63_519.05
    assert round(lx[85], 2) == 34_247.09
    women = _members(
        *(
            (i, "female", 1940, "married", 1000 + i, 1935)
            for i in range(1, 601)
        )
    )
    slices, log = _run(
        women, lambda frame, year: frame["age"].map(qx), end=2020
    )
    logs = pd.concat(log.values())
    lived = logs.groupby("person_id")["probability"].agg(
        ["size", lambda values: math.prod(1 - values)]
    )
    last = slices[-1].set_index("person_id")
    married = last.index[last["marital_status"] == "married"]
    assert (lived.loc[married, "size"] == 10).all()
    np.testing.assert_allclose(
        lived.loc[married].iloc[:, 1], lx[85] / lx[75], atol=5e-5
    )
    assert round(lx[85] / lx[75], 5) == 0.53916
    assert abs(1 - len(married) / 600 - 0.4608) < 0.08


# Refusals in the table.


def _refusal(*rows, **find):
    find = {"opening_year": 2010, "known_dead": (), **find}
    table = find_outside_spouses(_members(*rows), **find).table
    return table.set_index("person_id")["refusal"]


def test_the_caller_must_say_who_was_dead():
    members = _members((1, "female", 1950, "married", 900, 1932))
    with pytest.raises(TypeError, match="known_dead"):
        find_outside_spouses(members, opening_year=2010)
    found = find_outside_spouses(members, opening_year=2010, known_dead=())
    assert (found.account["known_dead"], found.account["outside"]) == (0, 1)


def test_a_dead_spouse_is_refused():
    refusal = _refusal(
        (1, "female", 1950, "married", 900, 1932),
        (2, "female", 1950, "married", 901, 1932),
        known_dead=[900, 77],
    )
    assert refusal[1] == "spouse_dead_at_opening"
    assert pd.isna(refusal[2])


@pytest.mark.parametrize(
    ("age", "refused"), [(14, True), (15, False), (120, False), (121, True)]
)
def test_only_ages_from_15_to_120_are_taken(age, refused):
    refusal = _refusal((1, "female", 1950, "married", 900, 2010 - age))
    assert (refusal[1] == "spouse_age_out_of_range") == refused
    assert pd.isna(refusal[1]) != refused


def test_the_first_reason_counts():
    # Both name 900, who is dead, and a third member names the first.
    refusal = _refusal(
        (1, "female", 1950, "married", 900, None),
        (2, "female", 1950, "married", 900, None),
        (3, "male", 1950, "married", 1, 1950),
        (4, "female", 1950, "married", 901, None),
        known_dead={900, 901},
    )
    assert refusal.to_dict() == {
        1: "named_by_member",
        2: "spouse_named_twice",
        4: "spouse_dead_at_opening",
    }


@pytest.mark.parametrize(
    ("status", "refused"),
    [
        ("divorced", False),
        ("widowed", True),
        ("separated", True),
        ("unknown", True),
    ],
)
def test_an_unmarried_member_can_name_the_same_outsider(status, refused):
    # Only a divorced member raises no doubt: a widow says that he's dead.
    refusal = _refusal(
        (1, "female", 1950, "married", 900, 1932),
        (2, "female", 1950, status, 900, 1932),
    )
    assert refusal.index.tolist() == [1]
    assert (refusal[1] == "spouse_named_twice") == refused
    assert pd.isna(refusal[1]) != refused


def test_only_a_married_member_keeps_another_spouse_away():
    # 2 is divorced and still names 1, who is married to 900.
    refusal = _refusal(
        (1, "female", 1950, "married", 900, 1932),
        (2, "male", 1950, "divorced", 1, 1950),
        (3, "female", 1950, "married", 901, 1932),
        (4, "male", 1950, "married", 3, 1950),
    )
    assert pd.isna(refusal[1])
    assert refusal[3] == "named_by_member"


def test_a_refused_member_stays_married_without_a_draw():
    def never(frame, year):
        raise AssertionError("nobody is left to ask about")

    members = _members((1, "female", 1950, "married", 900, None))
    slices, log = _run(members, never, end=2013)
    assert slices[-1]["marital_status"].tolist() == ["married"]
    assert [len(log[year]) for year in log] == [0, 0, 0]


def test_a_spouse_outlives_age_120():
    asked = []

    def chances(frame, year):
        asked.extend(frame["age"])
        return np.zeros(len(frame))

    members = _members((1, "female", 1920, "married", 900, 1890))
    _run(members, chances, end=2013)
    assert asked == [120, 121, 122]


# Errors with a code.


def _code(code, call, *args, **keywords):
    with pytest.raises(OutsideSpouseError) as caught:
        call(*args, **keywords)
    assert isinstance(caught.value, ValueError)
    assert caught.value.code == code


@pytest.mark.parametrize(
    "change",
    [
        lambda m: m.drop(columns="linked_spouse_birth_year"),
        lambda m: m.assign(marital_status=[None, "married"]),
        lambda m: m.assign(person_id=[1, 1]),
        lambda m: m.assign(person_id=[1.5, 2.0]),
        lambda m: m.assign(sex=["F", "male"]),
        lambda m: m.assign(sex=[None, "male"]),
        lambda m: m.assign(birth_year=pd.array([None, 1950], dtype="Int64")),
        lambda m: m.assign(spouse_person_id=[1, 1]),
        lambda m: m.assign(spouse_person_id=[900.5, 901.0]),
        lambda m: m.to_dict(),
    ],
)
def test_malformed_members_are_errors(change):
    members = _members(
        (1, "female", 1950, "married", 900, 1932),
        (2, "male", 1950, "married", 901, 1955),
    )
    find_outside_spouses(members, opening_year=2010, known_dead=())
    _code(
        "INPUT_MALFORMED",
        find_outside_spouses,
        change(members),
        opening_year=2010,
        known_dead=(),
    )


@pytest.mark.parametrize(
    "find",
    [
        {"birth_year_gap": {"male": 3}},
        {"birth_year_gap": {"male": 3, "female": -2.5}},
        {"birth_year_gap": {"male": 3, "female": None}},
        {"birth_year_gap": 3},
        {"known_sex": {900: "man"}},
        {"known_dead": [900.5]},
        {"opening_year": 2010.5},
    ],
)
def test_malformed_options_are_errors(find):
    members = _members((1, "female", 1950, "married", 900, 1932))
    _code(
        "INPUT_MALFORMED",
        find_outside_spouses,
        members,
        **{"opening_year": 2010, "known_dead": (), **find},
    )


@pytest.mark.parametrize(
    "chances",
    [
        [0.1],
        [0.1, 0.2, 0.3],
        [0.1, float("nan")],
        [0.1, None],
        [0.1, 1.0001],
        [-0.0001, 0.1],
        [[0.1, 0.2]],
        0.1,
        None,
    ],
)
def test_malformed_chances_are_errors(chances):
    members = _members(
        (1, "female", 1950, "married", 900, 1932),
        (2, "male", 1950, "married", 901, 1955),
    )
    _code(
        "CHANCE_MALFORMED",
        _run,
        members,
        lambda frame, year: chances,
        end=2011,
    )


_ROSA = (1, "female", 1950, "married", 900, 1932)


def _call(year=2011, period=1, *, log=None, inner=None, registry=True):
    """Call the step once, without the engine."""
    members = _members(_ROSA)
    log = {} if log is None else log
    step = outside_spouse_step(
        inner or _inner(members),
        find_outside_spouses(members, opening_year=2010, known_dead=()),
        death_probabilities=_constant(0.0),
        log=log,
    )
    frame = _opening(members, year)
    context = PeriodContext(
        period_index=period,
        year=year,
        draw_index=0,
        metadata={},
        rng_registry=ProjectionRNGRegistry(0, 5) if registry else None,
        person_ordinals={1: 0},
    )
    return step(frame, context, np.random.default_rng(0)), log


def test_a_draw_below_the_chance_is_a_death():
    """Rebuild the draw from its address: draw 0, period 1, ordinal 7."""
    members = _members(_ROSA)
    registry = ProjectionRNGRegistry(0, 5)
    draw = registry.tagged_child_generator(
        1, "marital_core", 0x4F5553, 7
    ).random()
    outcomes = []
    for chance in (draw, math.nextafter(draw, 1)):
        log = {}
        step = outside_spouse_step(
            _inner(members),
            find_outside_spouses(members, opening_year=2010, known_dead=()),
            death_probabilities=_constant(chance),
            log=log,
        )
        context = PeriodContext(
            period_index=1,
            year=2011,
            draw_index=0,
            metadata={},
            rng_registry=registry,
            person_ordinals={1: 7},
        )
        step(_opening(members, 2011), context, np.random.default_rng(0))
        outcomes += log[2011]["outcome"].tolist()
    assert outcomes == ["alive", "died"]


def test_a_log_belongs_to_one_run():
    _, log = _call()
    assert list(log) == [2011]
    _call(2012, 2, log=log)
    assert sorted(log) == [2011, 2012]
    _code("LOG_OUT_OF_STEP", _call, log=log)
    _code("LOG_OUT_OF_STEP", _call, 2014, 4, log=log)
    _code("LOG_OUT_OF_STEP", _call, 2012, 2)
    _code("LOG_OUT_OF_STEP", _call, 2012, 1)
    _code("LOG_OUT_OF_STEP", _call, 2011, 2, log=log)
    # The same year again would draw the same spouses twice.
    _code("LOG_OUT_OF_STEP", _call, 2012, 2, log=log)
    assert sorted(log) == [2011, 2012]
    other = {2011: log[2011].assign(person_id=7)}
    _code("LOG_OUT_OF_STEP", _call, 2012, 2, log=other)
    _code("LOG_OUT_OF_STEP", _call, 2010, 0)


@pytest.mark.parametrize(
    "change",
    [
        {"marital_status": "divorced"},
        {"marital_status": "widowed"},
        {"spouse_person_id": 901},
        {"spouse_person_id": pd.NA},
    ],
)
def test_an_inner_step_may_not_change_the_marriage(change):
    members = _members(_ROSA)

    def inner(frame, context, rng):
        result = _inner(members)(frame, context, rng)
        return dataclasses.replace(
            result, sim_years=result.sim_years.assign(**change)
        )

    _code("MARRIAGE_CHANGED", _call, inner=inner)


def test_an_inner_step_may_not_lose_the_member():
    def inner(frame, context, rng):
        result = _inner(frame)(frame, context, rng)
        return dataclasses.replace(result, sim_years=result.sim_years.iloc[:0])

    _code("MARRIAGE_CHANGED", _call, inner=inner)


def test_an_inner_step_may_not_widow_by_chance():
    def inner(frame, context, rng):
        result = _inner(frame)(frame, context, rng)
        return dataclasses.replace(result, panel=SimpleNamespace())

    _code("INNER_DRAWS_WIDOWHOOD", _call, inner=inner)


def test_the_step_needs_a_stream_for_each_person():
    _code("NO_PERSON_STREAMS", _call, registry=False)


def test_the_inner_results_other_parts_stay():
    kept = {}

    def inner(frame, context, rng):
        kept["result"] = dataclasses.replace(
            _inner(frame)(frame, context, rng),
            modifier_check={"kept": True},
        )
        return kept["result"]

    result, _ = _call(inner=inner)
    assert isinstance(result, MaritalStepResult)
    assert result.modifier_check == {"kept": True}
    assert result.births is kept["result"].births
    assert result.sim_years is not kept["result"].sim_years
