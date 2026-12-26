"""Test the national start on invented survey files only.

The files use the survey's column names. Their codes are invented, not the
public file's, and so is every person in them.
"""

from __future__ import annotations

import csv
import hashlib
import io
import math
from collections import Counter, defaultdict
from dataclasses import FrozenInstanceError, replace
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from pandas.testing import assert_frame_equal

from populace_dynamics.engine.loop import PeriodModules
from populace_dynamics.engine.steps import advance_age
from populace_dynamics.open_population.acs_bridge import (
    AttainedAgeRule,
    InvalidAttainedAges,
    InvalidHousehold,
    attained_ages,
)
from populace_dynamics.open_population.acs_reader import (
    AcsYear,
    ConceptMap,
    ReplicateDesign,
    read_acs_year,
)
from populace_dynamics.open_population.conventions import (
    ConventionSource,
    ConventionStatus,
)
from populace_dynamics.open_population.errors import (
    IdOrStreamCollision,
    OpenPopulationError,
)
from populace_dynamics.open_population.exits import no_marital_transitions
from populace_dynamics.open_population.gates import GateRunRequest, run_gate
from populace_dynamics.open_population.national_start import (
    InvalidStartConcept,
    NationalStart,
    StartDateRefused,
    StartNotReproduced,
    StartYearRefused,
    UnbornPersonHoldsTie,
    build_national_start,
    check_reproduction,
    later_refusals,
    link_coverage,
)
from populace_dynamics.open_population.relational import ExitAwareMaritalStep
from populace_dynamics.open_population.schedule import (
    prepare_scheduled_entries,
)

_SOURCE = ConventionSource("invented record", ConventionStatus.INVENTED)
_COLUMNS = {
    "household": "SERIALNO",
    "person_number": "SPORDER",
    "person_weight": "PWGTP",
    "age": "AGEP",
    "sex": "SEX",
    "nativity": "NATIVITY",
    "citizenship": "CIT",
    "entry_year": "YOEP",
    "relationship": "RELP",
    "marital_status": "MAR",
}
_REPLICATES = ("PWGTP1", "PWGTP2")
_CODES = {
    "sex": {"w": "female", "m": "male"},
    "nativity": {"n": "native", "f": "foreign_born"},
    "citizenship": {
        "b": "citizen_by_birth",
        "z": "naturalized",
        "x": "not_a_citizen",
    },
    "entry_year": {"": ""}
    | {str(year): str(year) for year in range(1900, 2016)},
    "relationship": {
        "R": "reference_person",
        "S": "spouse",
        "U": "unmarried_partner",
        "C": "child",
        "P": "parent",
        "O": "other_member",
        "I": "institutional_resident",
        "N": "noninstitutional_resident",
    },
    "marital_status": {
        "M": "married",
        "W": "widowed",
        "D": "divorced",
        "E": "never_married",
    },
}
_FIELDS = (*_COLUMNS.values(), *_REPLICATES)
#: Record, weight, age, sex, nativity, citizenship, entry, role, marital.
_TEN = """
101-1 20 30 m n b . R M
101-2 21 29 w n b . U D
101-3 22  0 m n b . C E
101-4  8 45 w n b . O M
102-1 10 40 w f x 1995 R M
102-2 11 42 m n b . S M
102-3 12 10 w n b . C E
102-4  9 70 w n b . P W
103-1 30 85 w n b . I W
104-1  5 19 m f x . N E
"""
_TIES = ("spouse", "partner", "parent")
_LINKS = (*_TIES, "second_parent")
_MARGINS = (
    *("all", "interview_age", "sex", "nativity", "citizenship"),
    *("marital_status", "relationship", "entry_year"),
)


def _rule(younger=0.0, older=0.0) -> AttainedAgeRule:
    return AttainedAgeRule(12, 31, younger, older, _SOURCE)


def _records(text: str) -> list[dict[str, str]]:
    rows = []
    for line in text.strip().splitlines():
        key, weight, age, sex, nativity, cit, entry, role, mar = line.split()
        household, number = key.split("-")
        rows.append(
            {
                "SERIALNO": household,
                "SPORDER": number,
                "PWGTP": weight,
                "AGEP": age,
                "SEX": sex,
                "NATIVITY": nativity,
                "CIT": cit,
                "YOEP": entry.replace(".", ""),
                "RELP": role,
                "MAR": mar,
                "PWGTP1": weight,
                "PWGTP2": weight,
            }
        )
    return rows


def _csv(rows: list[dict[str, str]]) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, _FIELDS)
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def _read(folder: Path, text: str, year: int = 2013) -> AcsYear:
    content = text.encode()
    path = folder / "invented.csv"
    path.write_bytes(content)
    return read_acs_year(
        path,
        year=year,
        file_kind="one_year",
        concept_map=ConceptMap(year, _COLUMNS, _CODES, _REPLICATES, _SOURCE),
        design=ReplicateDesign(2, 0.5, _SOURCE),
        expected_sha256=hashlib.sha256(content).hexdigest(),
    )


@pytest.fixture
def ten(tmp_path) -> AcsYear:
    return _read(tmp_path, _csv(_records(_TEN)))


def _start(acs, younger=0.0, older=0.0, seed=3) -> NationalStart:
    return build_national_start(acs, _rule(younger, older), seed=seed)


def _links(roster: pd.DataFrame, name: str) -> dict[int, int]:
    held = roster[roster[f"{name}_person_id"].notna()]
    return dict(
        zip(
            held["person_id"].tolist(),
            held[f"{name}_person_id"].tolist(),
            strict=True,
        )
    )


def _year(persons: pd.DataFrame, year: int = 2013) -> AcsYear:
    return AcsYear(
        year,
        persons,
        np.zeros((len(persons), 1)),
        ReplicateDesign(1, 0.5, _SOURCE),
    )


# The worked cases.


def test_the_ten_people_stay_when_nobody_changes_age(ten):
    start = _start(ten)
    roster = start.roster
    assert roster["person_id"].tolist() == list(range(1, 11))
    assert roster["weight"].sum() == 148
    assert roster.groupby("sex")["weight"].sum().to_dict() == {
        "female": 90,
        "male": 58,
    }
    assert roster.groupby("foreign_born")["weight"].sum().to_dict() == {
        False: 133,
        True: 15,
    }
    assert _links(roster, "partner") == {1: 2, 2: 1}
    assert _links(roster, "spouse") == {5: 6, 6: 5}
    assert _links(roster, "parent") == {3: 1, 5: 8, 7: 5}
    assert _links(roster, "second_parent") == {}
    assert roster["birth_year"].tolist()[6] == 2003
    assert roster["household_id"].tolist() == [1] * 4 + [2] * 4 + [3, 4]
    assert roster["stratum"].tolist() == ["household"] * 8 + [
        *("institutional", "noninstitutional")
    ]
    assert start.origin["person_id"].tolist() == list(range(1, 11))


def test_everybody_a_year_younger_sets_the_boy_aside(ten):
    start = _start(ten, younger=1.0)
    roster, origin = start.roster, start.origin
    aside = origin[origin["person_id"].isna()]
    assert aside[["household", "person_number"]].values.tolist() == [[101, 3]]
    assert aside["weight"].tolist() == [22]
    assert len(roster) == 9
    assert roster["weight"].sum() == 126
    assert _links(roster, "spouse") == {4: 5, 5: 4}
    assert _links(roster, "parent") == {4: 7, 6: 4}
    assert roster["birth_year"].tolist()[5] == 2004


def test_a_birthday_after_the_interview_moves_the_age_not_the_birth(ten):
    """Somebody of 30 who turns 31 by 31 December was born in 1982."""
    roster = _start(ten, older=1.0).roster
    ages = [31, 30, 1, 46, 41, 43, 11, 71, 86, 20]
    births = [1982, 1983, 2012, 1967, 1972, 1970, 2002, 1942, 1927, 1993]
    assert roster["age"].tolist() == ages
    assert roster["birth_year"].tolist() == births
    assert births == [2013 - age for age in ages]


def test_coverage_of_the_ten_people(ten):
    coverage = link_coverage(_start(ten))
    assert list(coverage) == ["tie", "stratum", "status", "people", "weight"]
    assert len(coverage) == 36
    assert not coverage.duplicated(["tie", "stratum", "status"]).any()
    totals = coverage.groupby(["tie", "status"])[["weight", "people"]].sum()
    held = {
        key: tuple(row)
        for key, row in zip(totals.index, totals.to_numpy(), strict=True)
        if row[1]
    }
    assert held == {
        ("spouse", "linked"): (21, 2),
        ("spouse", "not_in_household"): (20, 1),
        ("spouse", "unknown"): (8, 1),
        ("spouse", "no_relation"): (99, 6),
        ("partner", "linked"): (41, 2),
        ("partner", "unknown"): (97, 7),
        ("partner", "no_relation"): (10, 1),
        ("parent", "linked"): (44, 3),
        ("parent", "not_in_household"): (20, 1),
        ("parent", "unknown"): (84, 6),
    }
    resident = coverage[coverage["stratum"] == "institutional"]
    assert resident.groupby("tie")["weight"].sum().tolist() == [30, 30, 30]


def _refused_later(start) -> dict[str, tuple[int, float]]:
    table = later_refusals(start)
    assert list(table) == ["reason", "people", "weight"]
    return {
        row.reason: (row.people, row.weight)
        for row in table.itertuples(index=False)
    }


def test_whom_later_steps_will_refuse(ten):
    assert _refused_later(_start(ten)) == {
        "parity_missing": (3, 39),
        "foreign_born_without_entry_year": (1, 5),
        "spouse_and_partner": (0, 0),
    }


def test_women_of_14_to_48_are_asked_for_their_parity(tmp_path):
    """They are 15 to 49 at the end of the first year."""
    text = """
    1-1 1 13 w n b . I E
    2-1 2 14 w n b . I E
    3-1 4 48 w n b . I E
    4-1 8 49 w n b . I E
    5-1 16 30 m n b . I E
    """
    start = _start(_read(tmp_path, _csv(_records(text))))
    assert _refused_later(start)["parity_missing"] == (2, 6)


@pytest.mark.parametrize(
    ("head", "others", "expected"), [("w", "m", (1, 10)), ("m", "w", (0, 0))]
)
def test_only_a_woman_linked_to_both_is_counted(
    tmp_path, head, others, expected
):
    text = f"""
    1-1 10 60 {head} n b . R M
    1-2 11 60 {others} n b . S M
    1-3 12 60 {others} n b . U E
    """
    start = _start(_read(tmp_path, _csv(_records(text))))
    assert _links(start.roster, "spouse") == {1: 2, 2: 1}
    assert _links(start.roster, "partner") == {1: 3, 3: 1}
    assert _refused_later(start)["spouse_and_partner"] == expected


def test_a_run_starts_from_the_roster(ten):
    def same(frame, context, *args):
        return frame

    def leave(frame, context):
        return frame["person_id"].eq(6).astype(float).to_numpy()

    result = run_gate(
        _start(ten).roster,
        PeriodModules(
            mortality=same,
            aging=advance_age,
            marital_core=ExitAwareMaritalStep(no_marital_transitions),
            fertility=same,
            disability=same,
            earnings=same,
            claiming=same,
            household_composition=same,
        ),
        GateRunRequest(2014),
        emigration_hazard=leave,
        reserved_real_ids=(),  # Nobody was left out.
    )
    closing = result.projection.slices[-1].set_index("person_id")
    assert closing["weight"].sum() == 137
    assert 6 not in closing.index
    assert closing.loc[5, "marital_status"] == "married"
    assert closing.loc[5, "spouse_abroad_person_id"] == 6
    assert pd.isna(closing.loc[5, "spouse_person_id"])
    assert closing.loc[7, "age"] == 11


def test_a_number_left_out_of_a_run_is_never_given_again(ten):
    """Whoever runs a part of the roster reserves every number of it."""
    roster = _start(ten).roster
    part = roster[roster["person_id"] != 10]
    metadata = prepare_scheduled_entries(
        part, reserved_real_ids=roster["person_id"]
    )
    allocator = metadata["synthetic_id_allocator"]
    assert allocator.reserved_real_ids == frozenset(range(1, 11))
    assert allocator.next_id == 11


# Drawn files.


def _drawn(rng: np.random.Generator) -> list[dict[str, str]]:
    """Draw ten households, some with contradictory or unclear ties."""
    rows = []
    for home in range(1, 11):
        if rng.random() < 0.2:
            roles = [str(rng.choice(["I", "N"]))]
        else:
            roles = ["R"]
            roles += ["S"] * int(rng.choice([0, 1, 2], p=[0.4, 0.55, 0.05]))
            roles += ["U"] * int(rng.choice([0, 1, 2], p=[0.7, 0.25, 0.05]))
            roles += ["C"] * int(rng.integers(0, 3))
            roles += ["P"] * int(
                rng.choice([0, 1, 2, 3], p=[0.6, *[0.2, 0.15, 0.05]])
            )
            roles += ["O"] * int(rng.integers(0, 2))
            roles = [roles[i] for i in rng.permutation(len(roles))]
        for number, role in enumerate(roles, start=1):
            grown = role in "RSUP"
            native = rng.random() < 0.6
            weight = f"{rng.integers(1, 4000) / 10}"
            asked = not native or rng.random() < 0.1
            entry = str(rng.integers(1990, 2014)) if asked else ""
            rows.append(
                {
                    "SERIALNO": str(home * 7),
                    "SPORDER": str(number),
                    "PWGTP": weight,
                    "AGEP": str(
                        rng.integers(16, 95)
                        if grown
                        else rng.choice([0, 0, 1, 5, 40])
                    ),
                    "SEX": str(rng.choice(["w", "m"])),
                    "NATIVITY": "n" if native else "f",
                    "CIT": "b" if native else str(rng.choice(["z", "x"])),
                    "YOEP": "" if rng.random() < 0.1 else entry,
                    "RELP": role,
                    "MAR": (
                        "M"
                        if role == "S" and rng.random() < 0.9
                        else str(rng.choice(["M", "M", "W", "D", "E"]))
                    ),
                    "PWGTP1": weight,
                    "PWGTP2": weight,
                }
            )
    return rows


def _fifty() -> list[list[dict[str, str]]]:
    rng = np.random.default_rng(20131224)
    return [_drawn(rng) for _ in range(50)]


def _by_record(start: NationalStart) -> pd.DataFrame:
    """Index the roster by its record and turn links into records."""
    alive = start.origin[start.origin["person_id"].notna()]
    keys = list(zip(alive["household"], alive["person_number"], strict=True))
    record = dict(zip(alive["person_id"], keys, strict=True))
    roster = start.roster.copy()
    for name in _LINKS:
        roster[f"{name}_person_id"] = [
            None if pd.isna(person) else record[person]
            for person in roster[f"{name}_person_id"]
        ]
    roster.index = pd.Index(keys, tupleize_cols=False)
    return roster.drop(columns=["person_id", "age", "birth_year"])


def test_drawn_files_keep_their_weights_and_couples(tmp_path):
    aside = second = 0
    for rows in _fifty():
        acs = _read(tmp_path, _csv(rows))
        start = _start(acs, 0.125, 0.125)
        roster = start.roster
        assert start.origin["weight"].equals(acs.persons["person_weight"])
        assert roster["weight"].equals(roster["start_weight"])
        report = check_reproduction(acs, start)
        assert tuple(report["margin"].unique()) == _MARGINS
        assert (
            report["file_people"]
            .eq(report["roster_people"] + report["set_aside_people"])
            .all()
        )
        for margin in _MARGINS:
            cells = report[report["margin"] == margin]
            assert cells["file_people"].sum() == len(rows)
        coverage = link_coverage(start).groupby("tie")["people"].sum()
        assert coverage.tolist() == [len(roster)] * 3
        home = roster.set_index("person_id")["household_id"]
        for name in _LINKS:
            links = _links(roster, name)
            assert all(home[a] == home[b] for a, b in links.items())
            if name in ("spouse", "partner"):
                assert {b: a for a, b in links.items()} == links
        aside += start.origin["person_id"].isna().sum()
        second += roster["second_parent_person_id"].notna().sum()
    assert aside and second


def test_ages_take_every_row_from_the_stream_of_2013(tmp_path):
    acs = _read(tmp_path, _csv(_fifty()[0]))
    rule = _rule(0.25, 0.25)
    ages = attained_ages(acs.persons["age"], rule, year=2013, seed=8)
    start = build_national_start(acs, rule, seed=8)
    assert start.origin["attained_age"].tolist() == ages.tolist()
    alive = ages[ages >= 0].tolist()
    assert start.roster["age"].tolist() == alive


def test_neither_line_order_nor_the_seed_moves_anything_else(tmp_path):
    rng = np.random.default_rng(5)
    changed = 0
    for rows in _fifty():
        start = _start(_read(tmp_path, _csv(rows)), 0.125, 0.125)
        mixed = [rows[i] for i in rng.permutation(len(rows))]
        again = _start(_read(tmp_path, _csv(mixed)), 0.125, 0.125)
        assert_frame_equal(again.roster, start.roster)
        assert_frame_equal(again.origin, start.origin)

        other = _start(_read(tmp_path, _csv(rows)), 0.125, 0.125, seed=4)
        kept = ["household", "person_number", "weight", "interview_age"]
        assert_frame_equal(other.origin[kept], start.origin[kept])
        one, two = _by_record(start), _by_record(other)
        both = [key for key in one.index if key in set(two.index)]
        assert_frame_equal(one.loc[both], two.loc[both])
        changed += not other.origin["attained_age"].equals(
            start.origin["attained_age"]
        )
    assert changed


# An independent recount from the text. It calls nothing from the package.

_WORDS = {
    "SEX": ("sex", {"w": "female", "m": "male"}),
    "NATIVITY": ("nativity", {"n": "native", "f": "foreign_born"}),
    "CIT": (
        "citizenship",
        {"b": "citizen_by_birth", "z": "naturalized", "x": "not_a_citizen"},
    ),
    "MAR": (
        "marital_status",
        {
            "M": "married",
            "W": "widowed",
            "D": "divorced",
            "E": "never_married",
        },
    ),
    "RELP": (
        "relationship",
        {
            "R": "reference_person",
            "S": "spouse",
            "U": "unmarried_partner",
            "C": "child",
            "P": "parent",
            "O": "other_member",
            "I": "institutional_resident",
            "N": "noninstitutional_resident",
        },
    ),
}


def _recount(text: str, unborn: bool):
    """Return margins as weights by side and cell, and ties as records."""
    homes = defaultdict(list)
    margins = defaultdict(list)
    for row in csv.DictReader(io.StringIO(text)):
        homes[row["SERIALNO"]].append(row)
        side = "aside" if unborn and row["AGEP"] == "0" else "roster"
        cells = [("all", "all"), ("interview_age", row["AGEP"])]
        cells.append(("entry_year", row["YOEP"] or "missing"))
        cells += [(n, words[row[c]]) for c, (n, words) in _WORDS.items()]
        for cell in cells:
            margins[(side, *cell)].append(float(row["PWGTP"]))
    ties = {name: {} for name in _LINKS}
    for home in homes.values():
        role = defaultdict(list)
        for row in home:
            role[row["RELP"]].append(row)

        def key(row):
            return int(row["SERIALNO"]), int(row["SPORDER"])

        for head in role["R"]:
            for name, code in (("spouse", "S"), ("partner", "U")):
                if len(role[code]) != 1:
                    continue
                mate = role[code][0]
                if code == "S" and {head["MAR"], mate["MAR"]} != {"M"}:
                    continue
                ties[name][key(head)] = key(mate)
                ties[name][key(mate)] = key(head)
            for child in role["C"]:
                if not (unborn and child["AGEP"] == "0"):
                    ties["parent"][key(child)] = key(head)
            if len(role["P"]) in (1, 2):
                parents = sorted(map(key, role["P"]))
                ties["parent"][key(head)] = parents[0]
                if len(parents) == 2:
                    ties["second_parent"][key(head)] = parents[1]
    return margins, ties


@pytest.mark.parametrize("younger", [0.0, 1.0])
def test_recount_from_the_text(tmp_path, younger):
    contradictions = 0
    for rows in [_records(_TEN), *_fifty()]:
        text = _csv(rows)
        acs = _read(tmp_path, text)
        start = _start(acs, younger=younger)
        margins, ties = _recount(text, unborn=younger == 1)
        report = check_reproduction(acs, start)
        found = {}
        for row in report.itertuples(index=False):
            for side in ("roster", "set_aside"):
                people = getattr(row, f"{side}_people")
                if people:
                    key = (side.removeprefix("set_"), row.margin, row.cell)
                    found[key] = (people, getattr(row, f"{side}_weight"))
            whole = [
                weight
                for side in ("roster", "aside")
                for weight in margins.get((side, row.margin, row.cell), [])
            ]
            assert row.file_people == len(whole)
            assert row.file_weight == math.fsum(whole)
        assert found == {
            key: (len(weights), math.fsum(weights))
            for key, weights in margins.items()
        }

        by_record = _by_record(start)
        weight_of = {
            (int(row["SERIALNO"]), int(row["SPORDER"])): float(row["PWGTP"])
            for row in rows
        }
        coverage = link_coverage(start)
        for name in _LINKS:
            links = by_record[f"{name}_person_id"].dropna().to_dict()
            assert links == ties[name]
            if name in _TIES:
                linked = coverage[
                    (coverage["tie"] == name)
                    & (coverage["status"] == "linked")
                    & (coverage["stratum"] == "household")
                ]
                assert linked["people"].tolist() == [len(links)]
                assert linked["weight"].tolist() == [
                    math.fsum(weight_of[person] for person in links)
                ]
        roles = Counter((row["SERIALNO"], row["RELP"]) for row in rows)
        contradictions += any(
            count > 1 and role in "SU" for (_, role), count in roles.items()
        )
    assert contradictions


# The planted faults, a test each. The recount above catches the fifth.


def test_links_follow_the_new_numbers(ten):
    roster = _start(ten, younger=1.0).roster
    mother = roster.set_index("person_id").loc[4]
    assert (mother["household_id"], mother["birth_year"]) == (2, 1974)
    assert _links(roster, "parent")[6] == 4


def test_unborn_are_set_aside_and_counted(ten):
    start = _start(ten, younger=1.0)
    assert start.origin["attained_age"].tolist().count(-1) == 1
    assert start.roster["age"].min() == 9
    report = check_reproduction(ten, start).set_index(["margin", "cell"])
    assert report.loc[("all", "all")].tolist() == [10, 148, 9, 126, 1, 22]
    assert report.loc[("interview_age", "0")].tolist() == [
        *(1, 22),
        *(0, 0),
        *(1, 22),
    ]


def test_unknown_entry_year_stays_missing(ten):
    start = _start(ten)
    entry = start.roster["entry_year"]
    assert entry.dtype == pd.Int64Dtype()
    assert entry.fillna(-1).tolist() == [-1] * 4 + [1995] + [-1] * 5
    cells = check_reproduction(ten, start)
    cells = cells[cells["margin"] == "entry_year"]
    assert cells[["cell", "file_people"]].values.tolist() == [
        ["1995", 1],
        ["missing", 9],
    ]


def test_only_the_unborn_are_set_aside(ten):
    start = _start(ten, younger=1.0)
    alive = start.origin["person_id"].notna()
    assert alive.eq(start.origin["attained_age"] >= 0).all()
    assert start.roster["stratum"].tolist()[-2:] == [
        "institutional",
        "noninstitutional",
    ]


@pytest.mark.parametrize("order", [("0", "60"), ("60", "0")])
def test_unborn_parent_is_refused(tmp_path, order):
    text = f"""
    1-1 10 30 m n b . R E
    1-2 11 {order[0]} w n b . P W
    1-3 12 {order[1]} m n b . P W
    """
    acs = _read(tmp_path, _csv(_records(text)))
    # The status alone would still say that a parent is linked.
    with pytest.raises(UnbornPersonHoldsTie):
        _start(acs, younger=1.0)
    assert len(_start(acs).roster) == 3


@pytest.mark.parametrize(
    "people",
    [
        ("30 m n b . R M", "0 w n b . S M"),
        ("30 m n b . R E", "0 w n b . U E"),
        ("0 m n b . R E", "5 w n b . C E"),
    ],
)
def test_every_tie_to_the_unborn_is_refused(tmp_path, people):
    text = "\n".join(f"1-{i} 10 {line}" for i, line in enumerate(people, 1))
    acs = _read(tmp_path, _csv(_records(text)))
    with pytest.raises(UnbornPersonHoldsTie, match="1 living"):
        _start(acs, younger=1.0)
    assert len(_start(acs).roster) == 2


# Schema.


def test_the_roster_and_origin_keep_their_types(ten):
    start = _start(ten)
    roster = start.roster
    assert list(roster) == [
        *("person_id", "year", "age", "birth_year", "sex"),
        *("marital_status", "citizenship", "stratum", "weight"),
        *("start_weight", "household_id", "spouse_person_id"),
        *("partner_person_id", "parent_person_id"),
        *("second_parent_person_id", "spouse_link", "partner_link"),
        *("parent_link", "foreign_born", "entry_year", "entry_kind"),
    ]
    for name in ("person_id", "year", "age", "birth_year"):
        assert roster[name].dtype == np.int64
    for name in (
        "household_id",
        "entry_year",
        *(f"{n}_person_id" for n in _LINKS),
    ):
        assert roster[name].dtype == pd.Int64Dtype()
    assert roster["weight"].dtype == roster["start_weight"].dtype == np.float64
    assert roster["foreign_born"].dtype == np.bool_
    assert set(roster["entry_kind"]) == {"incumbent"}
    assert set(roster["year"]) == {2013}
    assert list(start.origin) == [
        *("household", "person_number", "person_id", "weight"),
        *("interview_age", "attained_age", "relationship"),
    ]
    assert (start.year, start.seed, start.rule) == (2013, 3, _rule())
    assert isinstance(hash(start), int)
    with pytest.raises(FrozenInstanceError):
        start.year = 2012


def test_natives_keep_a_reported_entry_year(ten):
    persons = ten.persons
    persons.loc[0, "entry_year"] = 1990
    roster = _start(_year(persons)).roster
    assert roster["entry_year"].tolist()[0] == 1990
    assert not roster["foreign_born"].tolist()[0]


def test_foreign_born_follows_nativity_and_not_citizenship(ten):
    persons = ten.persons
    persons.loc[1, "citizenship"] = "born_abroad_to_citizens"
    roster = _start(_year(persons)).roster
    assert roster["foreign_born"].tolist() == [False] * 4 + [
        *(True, False, False, False, False, True)
    ]


# Refusals.


@pytest.mark.parametrize(("month", "day"), [(7, 1), (12, 30), (1, 1)])
def test_only_31_december_after_the_interviews_is_a_start(ten, month, day):
    rule = AttainedAgeRule(month, day, 0, 0, _SOURCE)
    with pytest.raises(StartDateRefused, match="as 31 December 2013"):
        build_national_start(ten, rule, seed=3)


@pytest.mark.parametrize("year", [2012, 2014])
def test_only_the_survey_of_2013_is_taken(ten, year):
    other = _year(ten.persons, year)
    for wrong in (other, ten.persons, None):
        with pytest.raises(StartYearRefused):
            _start(wrong)
        with pytest.raises(StartYearRefused):
            check_reproduction(wrong, _start(ten))


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("sex", "woman"),
        ("nativity", "born abroad"),
        ("entry_year", 2014),
        ("relationship", None),
        ("marital_status", None),
    ],
)
def test_an_invalid_concept_is_refused(ten, column, value):
    persons = ten.persons
    if value is None:
        persons = persons.drop(columns=column)
    else:
        persons.loc[0, column] = value
    with pytest.raises(InvalidStartConcept):
        _start(_year(persons))


@pytest.mark.parametrize("column", ["relationship", "marital_status"])
def test_the_check_needs_the_same_columns_as_the_build(ten, column):
    bare = _year(ten.persons.drop(columns=column))
    with pytest.raises(InvalidStartConcept, match=column):
        check_reproduction(bare, _start(ten))


def test_an_empty_file_is_refused(ten):
    with pytest.raises(InvalidStartConcept):
        _start(_year(ten.persons.iloc[:0]))


def test_refusals_of_called_functions_pass_through(ten):
    persons = ten.persons
    persons.loc[0, "relationship"] = "child"
    with pytest.raises(InvalidHousehold):
        _start(_year(persons))
    with pytest.raises(InvalidAttainedAges):
        _start(ten, seed=-1)


@pytest.mark.parametrize(
    ("column", "value", "names"),
    [
        ("weight", 20.5, "margin all, cell all"),
        ("sex", "female", "margin sex, cell female"),
        ("foreign_born", True, "margin nativity, cell foreign_born"),
        ("citizenship", "naturalized", "margin citizenship, cell citizen_"),
        ("marital_status", "divorced", "margin marital_status, cell divorced"),
        ("entry_year", 1995, "margin entry_year, cell 1995"),
    ],
)
def test_a_changed_roster_is_not_reproduced(ten, column, value, names):
    start = _start(ten)
    roster = start.roster.copy()
    roster.loc[0, column] = value
    with pytest.raises(StartNotReproduced, match=names):
        check_reproduction(ten, replace(start, roster=roster))


@pytest.mark.parametrize(
    ("side", "column", "value"),
    [
        ("roster", "age", 1),
        ("roster", "birth_year", 2012),
        ("roster", "year", 2012),
        ("roster", "stratum", "institutional"),
        ("roster", "start_weight", 1.0),
        ("roster", "household_id", 2),
        ("roster", "parent_person_id", 2),
        ("roster", "parent_person_id", pd.NA),
        ("roster", "second_parent_person_id", 2),
        ("roster", "spouse_person_id", 4),
        ("roster", "partner_person_id", 4),
        ("roster", "parent_link", "unknown"),
        ("roster", "entry_kind", "maternal_birth"),
        ("origin", "attained_age", 1),
    ],
)
def test_what_no_margin_counts_is_checked_too(ten, side, column, value):
    """The boy is person 3 of household 101, and his father is person 1."""
    start = _start(ten)
    frame = getattr(start, side).copy()
    frame.loc[2, column] = value
    names = f"{side}'s {column} .* first for person 3 of household 101"
    with pytest.raises(StartNotReproduced, match=names):
        check_reproduction(ten, replace(start, **{side: frame}))


def test_a_column_too_few_or_too_many_is_not_reproduced(ten):
    start = _start(ten)
    for roster, name in (
        (start.roster.drop(columns="stratum"), "stratum"),
        (start.roster.assign(parity=0), "parity"),
    ):
        with pytest.raises(StartNotReproduced, match=name):
            check_reproduction(ten, replace(start, roster=roster))


@pytest.mark.parametrize("side", ["roster", "origin"])
def test_every_column_must_be_there_once(ten, side):
    """Each lost or doubled name is refused before a cell is read."""
    start = _start(ten)
    frame = getattr(start, side)
    for name in frame:
        doubled = pd.concat([frame, frame[[name]]], axis=1)
        for changed in (frame.drop(columns=name), doubled):
            with pytest.raises(StartNotReproduced, match=f"'{name}'"):
                check_reproduction(ten, replace(start, **{side: changed}))
    for wrong in (None, frame.to_dict()):
        with pytest.raises(StartNotReproduced, match="pandas frame"):
            check_reproduction(ten, replace(start, **{side: wrong}))


_IDS = ("person_id", *(f"{name}_person_id" for name in _LINKS))


def _wrong_ids(column):
    """Write one ID as true, and all of them as floats and as text."""
    first = column.first_valid_index()
    one = column.astype(object)
    one[first] = True
    return (
        one,
        column.astype("Float64"),
        column.astype(float),
        column.astype(object).where(column.isna(), column.astype(str)),
    )


@pytest.mark.parametrize("name", _IDS)
def test_a_persons_number_is_a_whole_number(tmp_path, name):
    """Somebody in the first home has each kind of tie but the partner."""
    text = """
    1-1 3 60 w n b . P W
    1-2 5 62 m n b . P W
    1-3 7 30 m n b . R M
    1-4 9 30 w n b . S M
    1-5 11 5 w n b . C E
    2-1 13 40 w n b . R E
    2-2 15 40 m n b . U E
    """
    acs = _read(tmp_path, _csv(_records(text)))
    start = _start(acs)
    for wrong in _wrong_ids(start.roster[name]):
        roster = start.roster.assign(**{name: wrong})
        with pytest.raises(IdOrStreamCollision, match=f"roster's {name}"):
            check_reproduction(acs, replace(start, roster=roster))
        if name == "person_id":
            with pytest.raises(IdOrStreamCollision):
                prepare_scheduled_entries(roster)
    if name == "person_id":
        for wrong in _wrong_ids(start.origin[name]):
            origin = start.origin.assign(person_id=wrong)
            with pytest.raises(IdOrStreamCollision, match="origin's"):
                check_reproduction(acs, replace(start, origin=origin))


def test_whole_numbers_pass_in_any_integer_storage(ten):
    start = _start(ten)
    expected = check_reproduction(ten, start)
    for kind in ("Int64", "Int32", object):
        roster = start.roster.astype(dict.fromkeys(_IDS, kind))
        found = check_reproduction(ten, replace(start, roster=roster))
        assert_frame_equal(found, expected)
        prepare_scheduled_entries(roster)
    # Nobody here has a second parent, so an empty column says the same.
    empty = start.roster.assign(second_parent_person_id=np.nan)
    check_reproduction(ten, replace(start, roster=empty))


@pytest.mark.parametrize(
    ("side", "column", "kind"),
    [
        ("roster", "foreign_born", int),
        ("roster", "foreign_born", float),
        ("roster", "year", float),
        ("roster", "age", float),
        ("roster", "birth_year", float),
        ("roster", "household_id", float),
        ("roster", "entry_year", float),
        ("origin", "household", float),
        ("origin", "attained_age", float),
        ("origin", "interview_age", float),
    ],
)
def test_equal_numbers_of_another_kind_are_refused(ten, side, column, kind):
    """The exit law takes no 1 for true, and a year is no float."""
    start = _start(ten)
    frame = getattr(start, side)
    changed = frame.assign(**{column: frame[column].astype(kind)})
    with pytest.raises(StartNotReproduced, match=f"{side}'s {column} holds"):
        check_reproduction(ten, replace(start, **{side: changed}))


def test_true_is_no_weight(tmp_path):
    acs = _read(tmp_path, _csv(_records("1-1 1 30 m n b . R E")))
    start = _start(acs)
    whole = start.roster.astype({"weight": int})
    check_reproduction(acs, replace(start, roster=whole))
    for name in ("weight", "start_weight"):
        roster = start.roster.astype({name: bool})
        with pytest.raises(StartNotReproduced, match=f"{name} holds"):
            check_reproduction(acs, replace(start, roster=roster))


@pytest.mark.parametrize("year", [2012, 2014, 2013.0, "2013", None])
def test_the_start_says_the_year_of_its_file(ten, year):
    start = _start(ten)
    check_reproduction(ten, replace(start, year=np.int64(2013)))
    with pytest.raises(StartNotReproduced, match="the start says"):
        check_reproduction(ten, replace(start, year=year))
    roster = start.roster.assign(year=2014)
    with pytest.raises(StartNotReproduced, match="roster's year"):
        check_reproduction(ten, replace(start, roster=roster))


def test_the_code_map_translates_separated_and_not_citizenship(ten):
    persons = ten.persons
    persons.loc[4, "marital_status"] = "separated"
    with pytest.raises(InvalidHousehold):
        _start(_year(persons))
    persons = ten.persons
    persons.loc[4, "citizenship"] = "unknown"
    acs = _year(persons)
    start = _start(acs)
    assert start.roster["citizenship"].tolist()[4] == "unknown"
    check_reproduction(acs, start)


def test_a_start_names_the_seed_and_rule_that_made_it(ten):
    start = _start(ten, older=0.5)
    check_reproduction(ten, start)
    for other in (
        replace(start, seed=4),
        replace(start, rule=_rule(older=0.0)),
    ):
        with pytest.raises(StartNotReproduced, match="origin's attained_age"):
            check_reproduction(ten, other)


def test_a_person_without_weight_counts_too(ten):
    persons = ten.persons
    persons.loc[0, "person_weight"] = 0.0
    acs = _year(persons)
    start = _start(acs)
    roster = start.roster.copy()
    roster.loc[0, "sex"] = "female"
    with pytest.raises(StartNotReproduced, match="sex"):
        check_reproduction(acs, replace(start, roster=roster))
    coverage = link_coverage(start)
    assert coverage.groupby("tie")["people"].sum().tolist() == [10] * 3


def test_a_tiny_weight_change_is_not_tolerated(ten):
    start = _start(ten)
    roster = start.roster.copy()
    roster.loc[8, "weight"] = np.nextafter(30.0, 31.0)
    with pytest.raises(StartNotReproduced):
        check_reproduction(ten, replace(start, roster=roster))


@pytest.mark.parametrize("younger", [0.0, 1.0])
def test_a_changed_origin_is_not_reproduced(ten, younger):
    start = _start(ten, younger=younger)
    origin = start.origin
    wrong = [
        origin.iloc[::-1].reset_index(drop=True),
        origin.iloc[1:].reset_index(drop=True),
        origin.assign(household=origin["household"] + 1),
        origin.assign(person_number=origin["person_number"] + 1),
        origin.assign(weight=origin["weight"] + 1),
        origin.assign(person_id=origin["person_id"] + 1),
        origin.assign(person_id=origin["person_id"].mask(origin.index == 0)),
        origin.assign(
            attained_age=origin["attained_age"].mask(origin.index == 5, -1)
        ),
        origin.assign(interview_age=origin["interview_age"] + 1),
        origin.assign(relationship="other_member"),
    ]
    for changed in wrong:
        with pytest.raises(StartNotReproduced):
            check_reproduction(ten, replace(start, origin=changed))


@pytest.mark.parametrize(
    ("column", "value"), [("interview_age", 55), ("relationship", "spouse")]
)
def test_origin_holds_the_files_record_of_the_unborn(ten, column, value):
    # The boy is set aside, so no margin reads his row of origin.
    start = _start(ten, younger=1.0)
    origin = start.origin.copy()
    origin.loc[2, column] = value
    with pytest.raises(StartNotReproduced, match=column):
        check_reproduction(ten, replace(start, origin=origin))


def test_equal_values_in_other_column_types_are_reproduced(ten):
    start = _start(ten, younger=1.0)
    other = replace(
        start,
        roster=start.roster.convert_dtypes(),
        origin=start.origin.convert_dtypes(),
    )
    assert other.origin["attained_age"].dtype == pd.Int64Dtype()
    assert_frame_equal(
        check_reproduction(ten, other), check_reproduction(ten, start)
    )


@pytest.mark.parametrize(
    ("side", "column"),
    [
        *(("origin", name) for name in ("household", "weight", "person_id")),
        *(("origin", name) for name in ("attained_age", "interview_age")),
        *(("roster", name) for name in ("person_id", "weight", "sex")),
    ],
)
def test_a_missing_cell_is_not_reproduced(ten, side, column):
    start = _start(ten)
    frame = getattr(start, side).astype({column: object})
    frame.loc[1, column] = pd.NA
    with pytest.raises(StartNotReproduced):
        check_reproduction(ten, replace(start, **{side: frame}))


def test_two_people_alike_cannot_change_places(tmp_path):
    text = "1-1 10 30 m n b . R E\n2-1 10 30 m n b . R E"
    acs = _read(tmp_path, _csv(_records(text)))
    start = _start(acs)
    turned = start.roster.iloc[::-1].reset_index(drop=True)
    with pytest.raises(StartNotReproduced, match="another order"):
        check_reproduction(acs, replace(start, roster=turned))


def test_a_refusal_names_the_first_person_who_differs(ten):
    start = _start(ten, younger=1.0)
    weight = start.origin.copy()
    weight.loc[5, "weight"] = 1.0
    unborn = start.origin.copy()
    unborn.loc[7, "person_id"] = pd.NA
    # The same people in another order: 5 and 6 are 102-2 and 102-3.
    order = start.roster.iloc[[0, 1, 2, 3, 5, 4, 6, 7, 8]]
    for changed, person in (
        ({"origin": weight}, "person 2 of household 102"),
        ({"origin": unborn}, "person 4 of household 102"),
        ({"roster": order}, "person 2 of household 102"),
    ):
        with pytest.raises(StartNotReproduced, match=person):
            check_reproduction(ten, replace(start, **changed))


def test_a_lost_or_doubled_person_is_not_reproduced(ten):
    start = _start(ten)
    roster = start.roster
    for changed in (roster.iloc[1:], pd.concat([roster, roster.iloc[:1]])):
        with pytest.raises(StartNotReproduced):
            check_reproduction(ten, replace(start, roster=changed))


def test_each_refusal_has_its_own_code():
    refusals = (
        StartYearRefused,
        StartDateRefused,
        InvalidStartConcept,
        UnbornPersonHoldsTie,
        StartNotReproduced,
    )
    assert all(issubclass(r, OpenPopulationError) for r in refusals)
    assert len({r.code for r in (OpenPopulationError, *refusals)}) == 6
