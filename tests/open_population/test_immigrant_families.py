"""Test immigrant families on invented survey files only.

The invented files use the public 2010–2014 column names and codes. Nobody
has checked those codes against the public dictionary yet.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
from dataclasses import FrozenInstanceError, replace
from inspect import Parameter, signature
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from pandas.testing import assert_frame_equal

from populace_dynamics.engine.entrant_schedule import (
    EntrantSchedule,
    _validate_donor,
)
from populace_dynamics.engine.loop import SCHEDULED_ENTRIES_KEY
from populace_dynamics.open_population.acs_bridge import (
    AttainedAgeRule,
    InvalidAttainedAges,
    InvalidHousehold,
    attained_ages,
)
from populace_dynamics.open_population.acs_reader import (
    AcsYear,
    ConceptMap,
    HoldoutReadRefused,
    ReplicateDesign,
    read_acs_year,
)
from populace_dynamics.open_population.conventions import (
    ComponentControls,
    ControlDirection,
    ControlUniverse,
    ConventionSource,
    ConventionStatus,
    ExitTimingConvention,
)
from populace_dynamics.open_population.errors import OpenPopulationError
from populace_dynamics.open_population.immigrant_families import (
    ArrivalRule,
    FamilyRule,
    ImmigrantFamilies,
    InvalidArrivalRule,
    InvalidImmigrantRecords,
    InvalidLinkedSchedule,
    Pooling,
    donor_rows,
    immigrant_families,
    link_families,
)
from populace_dynamics.open_population.inflow_controls import (
    InvalidInflowDonor,
    TimingBridge,
    inflow_schedule_builder,
)
from populace_dynamics.open_population.live_fertility import (
    ParitySeedMissing,
    _parities,
)
from populace_dynamics.open_population.schedule import (
    prepare_scheduled_entries,
)

_INVENTED = ConventionSource("invented record", ConventionStatus.INVENTED)
_FROZEN = ConventionSource("invented frozen record", ConventionStatus.FROZEN)
_REPLICATES = tuple(f"PWGTP{i}" for i in range(1, 81))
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
_RELP = {f"{code:02d}": "other_member" for code in range(18)} | {
    "00": "reference_person",
    "01": "spouse",
    "02": "child",
    "03": "child",
    "04": "child",
    "06": "parent",
    "13": "unmarried_partner",
    "16": "institutional_resident",
    "17": "noninstitutional_resident",
}
_CODES = {
    "sex": {"1": "male", "2": "female"},
    "nativity": {"1": "native", "2": "foreign_born"},
    "citizenship": {
        "1": "citizen_by_birth",
        "2": "citizen_by_birth",
        "3": "citizen_by_birth",
        "4": "naturalized",
        "5": "not_a_citizen",
    },
    "entry_year": {"": ""} | {str(y): str(y) for y in range(1950, 2016)},
    "relationship": _RELP,
    "marital_status": {
        "1": "married",
        "2": "widowed",
        "3": "divorced",
        "4": "married",
        "5": "never_married",
    },
}
#: Household and person, weight, age, sex, CIT, YOEP, MAR, RELP.
_SURVEY = """
A1 100 34 F 5 2012 1 00
A2 120 36 M 5 2013 1 01
A3  90  7 M 5 2013 5 02
A4  80  0 F 1  .   5 02
B1 200 50 M 1  .   1 00
B2 150 41 F 5 2013 1 01
B3 130 12 M 5 2013 5 04
B4  70 45 M 4 1999 5 05
C1  25 20 M 5 2013 5 17
D1  10 28 M 2 2013 5 00
D2   5 33 F 5  .   5 12
"""
_LEFT = (
    "native_recent_entry",
    "native",
    "entry_year_unknown",
    "arrived_earlier",
    "not_born_at_reference_date",
)
_TIES = ("spouse", "partner", "parent")
_STATUSES = (
    "linked",
    "outside_family",
    "no_relation",
    "not_in_household",
    "unknown",
)
_BASE = 2013 * 10_000_000
#: The persons' rows of the six immigrants in the invented file.
A1, A2, A3, B2, B3, C1 = (_BASE + row for row in (0, 1, 2, 5, 6, 8))


def _arrivals(family=FamilyRule.LINKED, years_back=1, source=_INVENTED):
    return ArrivalRule(years_back, family, source)


def _ages(younger=0.0, source=_INVENTED):
    return AttainedAgeRule(12, 31, younger, 0.0, source)


def _read(path: Path, text: str = _SURVEY, year: int = 2013) -> AcsYear:
    """Write the file with the survey's columns, then read it by its pin."""
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(
        ["SERIALNO", "SPORDER", "PWGTP", "AGEP", "SEX", "CIT", "NATIVITY"]
        + ["YOEP", "MAR", "RELP", *_REPLICATES]
    )
    for line in text.strip().splitlines():
        key, weight, age, sex, cit, yoep, mar, relp = line.split()
        writer.writerow(
            [f"20130{ord(key[0])}", key[1:], weight, age]
            + [{"M": "1", "F": "2"}[sex], cit, "1" if cit in "123" else "2"]
            + [yoep.replace(".", ""), mar, relp, *[weight] * 80]
        )
    content = out.getvalue().encode()
    path = path / "invented.csv"
    path.write_bytes(content)
    return read_acs_year(
        path,
        year=year,
        file_kind="one_year",
        concept_map=ConceptMap(year, _COLUMNS, _CODES, _REPLICATES, _INVENTED),
        design=ReplicateDesign(80, 0.05, _INVENTED),
        expected_sha256=hashlib.sha256(content).hexdigest(),
    )


def _year(persons: pd.DataFrame, year: int = 2013) -> AcsYear:
    return AcsYear(
        year,
        persons,
        np.zeros((len(persons), 1)),
        ReplicateDesign(1, 0.05, _INVENTED),
    )


def _families(acs, rule=None, age_rule=None, seed=7) -> ImmigrantFamilies:
    return immigrant_families(
        acs, rule or _arrivals(), age_rule=age_rule or _ages(), seed=seed
    )


def _rows(*families, pooling=Pooling.SUM_OF_WEIGHTS) -> pd.DataFrame:
    return donor_rows(families, pooling=pooling)


def _link(
    schedule,
    *families,
    pooling=Pooling.SUM_OF_WEIGHTS,
    largest=3,
    parity=None,
) -> EntrantSchedule:
    return link_families(
        schedule,
        families,
        pooling=pooling,
        largest_household_id=largest,
        parity=parity,
    )


def _counts(table: pd.DataFrame, *keys: str) -> dict:
    """Return {key: (people, weight)} for the rows of a summary table."""
    index = table[list(keys)].itertuples(index=False, name=None)
    values = zip(table["people"], table["weight"], strict=True)
    return {
        key if len(keys) > 1 else key[0]: value
        for key, value in zip(index, values, strict=True)
    }


def _weights(families: ImmigrantFamilies, link: str) -> dict[str, float]:
    """Return one link's weight by status, without the zeros."""
    return {
        status: weight
        for (name, status), (_, weight) in _counts(
            families.ties, "link", "status"
        ).items()
        if name == link and weight
    }


def _groups(families: ImmigrantFamilies) -> set[frozenset[int]]:
    grouped = families.persons.groupby("family_id")["person_id"]
    return {frozenset(map(int, ids)) for _, ids in grouped}


def _dated() -> dict[str, str]:
    """Say when the ages hold, once the builder has the argument."""
    if "entry_age_as_of" in signature(inflow_schedule_builder).parameters:
        return {"entry_age_as_of": "december_31_before_arrival"}
    return {}


def _no_risk(donor, year):
    return np.zeros(len(donor))


def _build(families, controls, *, production=False, donors=None):
    """Return a schedule builder for resident arrivals, in thousands."""
    source = _FROZEN if production else _INVENTED
    return inflow_schedule_builder(
        _rows(families) if donors is None else donors,
        ComponentControls(
            {(year, "all"): value for year, value in controls.items()},
            ControlDirection.INFLOW,
            ControlUniverse.RESIDENT_ROSTER,
            source,
        ),
        list(controls),
        bridge=TimingBridge(
            {"all": 1.0}, ExitTimingConvention(0.0, source), source
        ),
        mortality_probability=_no_risk,
        annual_exit_probability=_no_risk,
        control_provenance={"source": "invented"},
        donor_provenance={"source": "invented"},
        production=production,
        **_dated(),
    )


def _opening() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "person_id": [1, 2, 3, 4, 5],
            "year": 2013,
            "age": [40, 41, 9, 70, 22],
            "sex": ["female", "male", "female", "male", "female"],
            "weight": [10.0, 11.0, 12.0, 13.0, 14.0],
            "household_id": pd.array([1, 1, 1, 2, 3], dtype="Int64"),
        }
    )


def _schedule(families, controls=None, **keywords) -> EntrantSchedule:
    """Build one unlinked schedule outside a projection."""
    held = []

    def build(allocator):
        held.append(
            _build(families, controls or {2014: 1.23}, **keywords)(allocator)
        )
        return held[0]

    # Nobody was left out of the opening roster.
    prepare_scheduled_entries(
        _opening(), schedule_builder=build, reserved_real_ids=()
    )
    return held[0]


@pytest.fixture
def survey(tmp_path) -> AcsYear:
    return _read(tmp_path)


# The four worked cases.


def test_linked_families_of_the_worked_survey(survey):
    result = _families(survey)
    persons = result.persons
    assert persons["person_id"].tolist() == [A1, A2, A3, B2, B3, C1]
    assert persons["weight"].sum() == 615
    assert persons["family_id"].tolist() == [A1, A1, A1, B2, B2, C1]
    sums = persons.groupby("family_id")["weight"].sum()
    assert sums.tolist() == [310, 280, 25]
    assert persons["entry_age"].tolist() == [34, 36, 7, 41, 12, 20]
    assert _counts(result.left_out, "reason") == {
        "native_recent_entry": (1, 10),
        "native": (2, 280),
        "entry_year_unknown": (1, 5),
        "arrived_earlier": (1, 70),
        "not_born_at_reference_date": (0, 0),
    }
    assert _weights(result, "spouse") == {
        "linked": 220,
        "outside_family": 150,
        "no_relation": 245,
    }
    assert _weights(result, "partner") == {"no_relation": 100, "unknown": 515}
    assert _weights(result, "parent") == {
        "linked": 90,
        "outside_family": 130,
        "not_in_household": 100,
        "unknown": 295,
    }
    assert persons["spouse_id"].fillna(0).tolist() == [A2, A1, 0, 0, 0, 0]
    assert persons["parent_id"].fillna(0).tolist() == [0, 0, A1, 0, 0, 0]
    assert persons["partner_id"].isna().all()
    assert persons["second_parent_id"].isna().all()


def test_same_entry_year_splits_a_family(survey):
    result = _families(survey, _arrivals(FamilyRule.LINKED_SAME_ENTRY_YEAR))
    assert _groups(result) == {
        frozenset({A1}),
        frozenset({A2, A3}),
        frozenset({B2, B3}),
        frozenset({C1}),
    }
    assert _weights(result, "spouse") == {
        "outside_family": 370,
        "no_relation": 245,
    }
    assert _weights(result, "parent") == {
        "outside_family": 220,
        "not_in_household": 100,
        "unknown": 295,
    }


def _with_an_infant(path) -> ImmigrantFamilies:
    """Make everybody a year younger, and A3 an infant."""
    text = _SURVEY.replace("A3  90  7", "A3  90  0")
    return _families(_read(path, text), age_rule=_ages(younger=1.0))


def test_everybody_a_year_younger(tmp_path):
    result = _with_an_infant(tmp_path)
    assert result.persons["person_id"].tolist() == [A1, A2, B2, B3, C1]
    assert result.persons["entry_age"].tolist() == [33, 35, 40, 11, 19]
    left = _counts(result.left_out, "reason")
    assert left["not_born_at_reference_date"] == (1, 90)
    assert left["native"] == (2, 280)
    assert result.infants.to_dict("records") == [
        {
            "person_id": A3,
            "weight": 90,
            "sex": "male",
            "citizenship": "not_a_citizen",
            "reported_entry_year": 2013,
        }
    ]


def test_two_cohorts_keep_their_ties(survey):
    families = _families(survey)
    build = _build(families, {2014: 1.23, 2015: 0.615})
    prepared = prepare_scheduled_entries(
        _opening(),
        reserved_real_ids=(),
        schedule_builder=lambda allocator: _link(build(allocator), families),
    )
    cohorts = prepared[SCHEDULED_ENTRIES_KEY]
    assert list(cohorts) == [2014, 2015]
    first, second = cohorts[2014], cohorts[2015]
    np.testing.assert_allclose(
        first["weight"], [200, 240, 180, 300, 260, 50], rtol=1e-12
    )
    assert first["person_id"].tolist() == [6, 7, 8, 9, 10, 11]
    assert first["household_id"].tolist() == [4, 4, 4, 5, 5, 6]
    assert first["spouse_person_id"].fillna(0).tolist() == [7, 6, 0, 0, 0, 0]
    assert first["parent_person_id"].fillna(0).tolist() == [0, 0, 6, 0, 0, 0]
    assert second["person_id"].tolist() == [12, 13, 14, 15, 16, 17]
    assert second["household_id"].tolist() == [7, 7, 7, 8, 8, 9]
    assert second["spouse_person_id"].fillna(0).tolist() == [
        *(13, 12),
        *(0, 0, 0, 0),
    ]
    assert first["entry_year"].tolist() == [2014] * 6
    assert first["donor_entry_year"].tolist() == [2012] + [2013] * 5
    assert first["stratum"].tolist() == ["household"] * 5 + [
        "noninstitutional"
    ]
    assert first["marital_status"].tolist() == [
        *("married", "married", "never_married"),
        *("married", "never_married", "never_married"),
    ]
    assert set(first["citizenship"]) == {"not_a_citizen"}
    assert first["spouse_link"].tolist()[3] == "outside_family"


# Ages, and whoever is born in the survey year.


@pytest.mark.parametrize(
    ("month", "day", "older"),
    [(7, 1, 0), (12, 30, 0), (1, 1, 0), (12, 31, 0.125)],
)
def test_only_31_december_before_the_survey_year_counts(
    survey, month, day, older
):
    rule = AttainedAgeRule(month, day, 0, older, _INVENTED)
    with pytest.raises(InvalidArrivalRule, match="before the survey year"):
        _families(survey, age_rule=rule)


@pytest.mark.parametrize("seed", [0, 1])
@pytest.mark.parametrize("share", [0.5, 1.0])
def test_a_child_who_had_arrived_had_been_born(seed, share):
    """The child of weight 9 entered in the year before the interview."""
    frame = _alone([(9.0, 0, "female", 2011), (30.0, 20, "male", 2011)])
    result = _families(_year(frame, 2012), age_rule=_ages(share), seed=seed)
    assert result.infants.empty
    assert result.persons["weight"].tolist() == [9, 30]
    assert result.persons["entry_age"].tolist()[0] == 0


@pytest.mark.parametrize("seed", [0, 1])
def test_a_child_beside_an_adult_stays_under_every_seed(seed):
    """Unlimited, seed 0 draws this child as unborn, and seed 1 doesn't."""
    frame = _alone([(20.0, 30, "female", 2012), (9.0, 0, "male", 2012)])
    drawn = attained_ages([30, 0], _ages(0.5), year=2013, seed=seed)
    assert drawn[1] == (-1 if seed == 0 else 0)
    result = _families(_year(frame), age_rule=_ages(0.5), seed=seed)
    assert result.persons["weight"].tolist() == [20, 9]
    assert result.persons["entry_age"].tolist()[1] == 0
    assert result.infants.empty


def test_an_earlier_entry_keeps_the_age_of_the_survey(survey):
    """A1 is 34 at the interview and came in 2012, not in 2013."""
    families = _families(survey)
    persons = families.persons.set_index("person_id")
    assert persons.loc[A1, "reported_entry_year"] == 2012
    assert persons.loc[A1, "entry_age"] == 34
    linked = _link(_schedule(families), families)
    assert linked.provenance["families"][0]["entered"] == [
        {"years_before_survey": 0, "people": 5, "weight": 515},
        {"years_before_survey": 1, "people": 1, "weight": 100},
    ]


def test_infants_come_last_among_the_donors(tmp_path):
    donors = _rows(_with_an_infant(tmp_path))
    assert donors["person_id"].tolist() == [A1, A2, B2, B3, C1, A3]
    assert donors["entry_age"].tolist() == [33, 35, 40, 11, 19, -1]
    assert donors["weight"].tolist() == [100, 120, 150, 130, 25, 90]
    assert donors["weight"].sum() == 615


def test_the_schedule_builder_gets_the_infants_too(tmp_path):
    """It has to set their part of the total aside, or refuse them."""
    families = _with_an_infant(tmp_path)
    if not _dated():
        with pytest.raises(InvalidInflowDonor):
            _schedule(families)
        return
    linked = _link(_schedule(families, {2014: 0.615}), families)
    np.testing.assert_allclose(
        linked.frames[2014]["weight"], [100, 120, 150, 130, 25], rtol=1e-12
    )


def test_a_cohort_links_without_the_infants(tmp_path):
    families = _with_an_infant(tmp_path)
    donors = _rows(families)
    schedule = _schedule(families, donors=donors[donors["entry_age"] >= 0])
    frame = _link(schedule, families).frames[2014]
    assert frame["household_id"].tolist() == [4, 4, 5, 5, 6]


# Earlier births.


def test_earlier_births_come_by_donor(survey):
    families = _families(survey)
    schedule = _schedule(families, {2014: 1.23, 2015: 0.615})
    for parity in ({A1: 2}, {np.int64(A1): np.int64(2), B2: 0}):
        linked = _link(schedule, families, parity=parity)
        assert list(linked.frames) == [2014, 2015]
        for frame in linked.frames.values():
            assert frame["parity"].dtype == pd.Int64Dtype()
            held = frame.set_index("donor_person_id")["parity"]
            assert len(held) == 6
            assert held.dropna().to_dict() == parity


@pytest.mark.parametrize(
    "count", [-1, 1.0, 1.5, True, "1", None, pd.NA, 2**63]
)
def test_an_impossible_count_of_births_is_refused(survey, count):
    families = _families(survey)
    schedule = _schedule(families)
    with pytest.raises(InvalidLinkedSchedule, match="must be whole"):
        _link(schedule, families, parity={A1: count})


@pytest.mark.parametrize(
    "parity",
    [[1], 1, pd.Series([1], index=[A1]), {"A1": 1}, {A1: 1, _BASE + 3: 1}],
)
def test_births_that_name_nobody_clearly_are_refused(survey, parity):
    """The last one names A4, who was born here."""
    families = _families(survey)
    schedule = _schedule(families)
    with pytest.raises(InvalidLinkedSchedule, match="parity"):
        _link(schedule, families, parity=parity)


@pytest.mark.parametrize(
    "name", ["parity", "household_id", "marital_status", "parent_link"]
)
def test_a_column_that_would_be_lost_is_refused(survey, name):
    families = _families(survey)
    schedule = _schedule(families)
    frame = schedule.frames[2014].assign(**{name: 2})
    with pytest.raises(InvalidLinkedSchedule, match=name):
        _link(replace(schedule, frames={2014: frame}), families)


def test_a_schedule_is_linked_once(survey):
    families = _families(survey)
    linked = _link(_schedule(families), families)
    with pytest.raises(InvalidLinkedSchedule, match="already has"):
        _link(linked, families)


# Several survey years.


def _alone(people) -> pd.DataFrame:
    """Give each immigrant a household alone."""
    return pd.DataFrame(
        people, columns=["person_weight", "age", "sex", "entry_year"]
    ).assign(
        household=range(1, len(people) + 1),
        person_number=1,
        nativity="foreign_born",
        citizenship="not_a_citizen",
        relationship="reference_person",
        marital_status="never_married",
    )


def _four_people(infant=0.0) -> tuple[ImmigrantFamilies, ...]:
    """Give the worked people of immigration_gate_cells.py, 2010 and 2011.

    Everybody is a year younger on 31 December, so an infant of the second
    year isn't born yet.
    """
    years = {
        2010: [(40.0, 34, "female", 2010), (60.0, 12, "male", 2009)],
        2011: [(150.0, 30, "female", 2010), (50.0, 29, "male", 2011)],
    }
    if infant:
        years[2011].append((infant, 0, "female", 2011))
    return tuple(
        _families(_year(_alone(people), year), age_rule=_ages(1.0))
        for year, people in years.items()
    )


@pytest.mark.parametrize("infant", [0.0, 200.0])
@pytest.mark.parametrize(
    ("pooling", "women"),
    [
        (Pooling.SUM_OF_WEIGHTS, 190 / 300),
        (Pooling.EQUAL_YEARS, (0.4 + 0.75) / 2),
    ],
)
def test_two_survey_years_give_one_cohort(pooling, women, infant):
    families = _four_people(infant)
    donors = _rows(*families, pooling=pooling)
    ages = [33, 11, 29, 28, -1] if infant else [33, 11, 29, 28]
    assert donors["entry_age"].tolist() == ages
    born = donors[donors["entry_age"] >= 0]
    schedule = _schedule(None, donors=born)
    cohort = _link(schedule, *families, pooling=pooling).frames[2014]
    assert cohort["donor_source_year"].tolist() == [2010, 2010, 2011, 2011]
    assert cohort["household_id"].tolist() == [4, 5, 6, 7]
    share = cohort.loc[cohort["sex"] == "female", "weight"].sum()
    assert share / cohort["weight"].sum() == pytest.approx(women, rel=1e-12)


def test_an_infant_is_divided_like_everybody_of_the_year():
    donors = _rows(*_four_people(200.0), pooling=Pooling.EQUAL_YEARS)
    assert donors["weight"].tolist() == [0.4, 0.6, 0.75, 0.25, 1.0]


def _a_year_earlier(survey) -> AcsYear:
    """Move the invented survey and its entries to 2012."""
    persons = survey.persons
    persons["entry_year"] -= 1
    return _year(persons, 2012)


def test_families_of_two_survey_years_stay_apart(survey):
    pool = _families(_a_year_earlier(survey)), _families(survey)
    donors = _rows(*pool)
    assert donors["source_year"].tolist() == [2012] * 6 + [2013] * 6
    linked = _link(
        _schedule(None, donors=donors), *pool, parity={A1 - 10_000_000: 1}
    )
    frame = linked.frames[2014]
    assert frame["person_id"].tolist() == list(range(6, 18))
    assert frame["household_id"].tolist() == [
        *(4, 4, 4, 5, 5, 6),
        *(7, 7, 7, 8, 8, 9),
    ]
    assert frame["spouse_person_id"].fillna(0).tolist() == [
        *(7, 6, 0, 0, 0, 0),
        *(13, 12, 0, 0, 0, 0),
    ]
    assert frame["donor_entry_year"].tolist() == [
        *([2011] + [2012] * 5),
        *([2012] + [2013] * 5),
    ]
    assert frame["parity"].fillna(-1).tolist() == [1] + [-1] * 11
    records = linked.provenance["families"]
    assert [record["year"] for record in records] == [2012, 2013]
    assert records[0]["entered"] == records[1]["entered"]
    # The order of the survey years changes nothing.
    assert_frame_equal(_rows(*pool[::-1]), donors)
    again = _link(_schedule(None, donors=donors), *pool[::-1])
    assert_frame_equal(
        again.frames[2014].drop(columns="parity"),
        frame.drop(columns="parity"),
    )


def test_years_that_form_no_pool_are_refused(survey):
    one = _families(survey)
    earlier = _a_year_earlier(survey)
    # B1 alone, who was born a citizen.
    natives = _families(_year(survey.persons.iloc[4:5], 2011))
    assert natives.persons.empty
    schedule = _schedule(one)
    for pool, refusal in (
        (one, InvalidImmigrantRecords),
        ([one], InvalidImmigrantRecords),
        ((), InvalidImmigrantRecords),
        ((one, None), InvalidImmigrantRecords),
        ((one, one), InvalidImmigrantRecords),
        ((one, natives), InvalidImmigrantRecords),
        ((one, _families(earlier, _arrivals(years_back=2))), None),
        ((one, _families(earlier, _arrivals(source=_FROZEN))), None),
        ((one, _families(earlier, age_rule=_ages(0.5))), None),
    ):
        with pytest.raises(refusal or InvalidArrivalRule):
            donor_rows(pool, pooling=Pooling.EQUAL_YEARS)
        with pytest.raises(refusal or InvalidArrivalRule):
            link_families(
                schedule,
                pool,
                pooling=Pooling.EQUAL_YEARS,
                largest_household_id=3,
                parity=None,
            )


@pytest.mark.parametrize("pooling", ["equal_years", None, FamilyRule.LINKED])
def test_a_pooling_has_to_be_named(survey, pooling):
    families = _families(survey)
    schedule = _schedule(families)
    with pytest.raises(InvalidArrivalRule):
        _rows(families, pooling=pooling)
    with pytest.raises(InvalidArrivalRule):
        _link(schedule, families, pooling=pooling)


@pytest.mark.parametrize("pooling", Pooling)
def test_a_linked_schedule_says_how_the_years_were_pooled(pooling):
    families = _four_people()
    donors = _rows(*families, pooling=pooling)
    schedule = _schedule(None, donors=donors)
    linked = _link(schedule, *families, pooling=pooling)
    provenance = json.loads(json.dumps(linked.provenance))
    assert provenance["pooling"] == pooling.value
    assert "pooling" not in schedule.provenance


def test_choices_that_move_a_result_have_no_default():
    for function, name in (
        (donor_rows, "pooling"),
        (link_families, "pooling"),
        (link_families, "parity"),
    ):
        parameter = signature(function).parameters[name]
        assert parameter.default is Parameter.empty
        assert parameter.kind is Parameter.KEYWORD_ONLY


# Five faults, a test each.


def test_natives_with_a_recent_entry_stay_out(survey):
    result = _families(survey)
    assert _BASE + 9 not in set(result.persons["person_id"])
    left = _counts(result.left_out, "reason")
    assert left["native_recent_entry"] == (1, 10)


def test_a_native_can_connect_a_family(survey):
    # B2 and B3 share a tie only with B1, who was born a citizen.
    assert frozenset({B2, B3}) in _groups(_families(survey))


def test_a_cut_tie_is_not_called_not_in_household(survey):
    persons = _families(survey).persons.set_index("person_id")
    assert persons.loc[B2, "spouse_link"] == "outside_family"
    assert persons.loc[B3, "parent_link"] == "outside_family"
    # The reference person A1 really has no parent in the household.
    assert persons.loc[A1, "parent_link"] == "not_in_household"


def test_a_missing_entry_year_is_not_an_earlier_arrival(survey):
    left = _counts(_families(survey).left_out, "reason")
    assert left["entry_year_unknown"] == (1, 5)
    assert left["arrived_earlier"] == (1, 70)


def test_a_cohort_links_only_its_own_people(survey):
    families = _families(survey)
    linked = _link(
        _schedule(families, {2014: 1.23, 2015: 0.615, 2016: 0.1}), families
    )
    seen = set()
    for frame in linked.frames.values():
        own = set(frame["person_id"])
        for name in ("spouse", "partner", "parent", "second_parent"):
            assert set(frame[f"{name}_person_id"].dropna()) <= own
        assert frame["spouse_person_id"].notna().sum() == 2
        homes = set(frame["household_id"])
        assert not homes & seen
        seen |= homes


# Tables, schemas and the donors.


def test_tables_have_the_promised_columns(survey):
    result = _families(survey)
    assert list(result.persons) == [
        *("person_id", "family_id", "household", "person_number", "weight"),
        *("entry_age", "sex", "citizenship", "reported_entry_year"),
        *("marital_status", "stratum", "spouse_id", "partner_id"),
        *("parent_id", "second_parent_id", "spouse_link", "partner_link"),
        "parent_link",
    ]
    assert result.left_out["reason"].tolist() == list(_LEFT)
    assert list(_counts(result.ties, "link", "status")) == [
        (link, status) for link in _TIES for status in _STATUSES
    ]
    assert list(result.infants) == [
        *("person_id", "weight", "sex", "citizenship"),
        "reported_entry_year",
    ]
    assert (result.year, result.seed) == (2013, 7)
    assert result.rule == _arrivals()
    assert result.age_rule == _ages()
    with pytest.raises(FrozenInstanceError):
        result.year = 2012


def test_donors_name_their_survey(survey):
    donors = _rows(_families(survey))
    _validate_donor(donors)
    assert donors["person_id"].tolist() == [A1, A2, A3, B2, B3, C1]
    assert donors["weight"].tolist() == [100, 120, 90, 150, 130, 25]
    assert donors["entry_age"].tolist() == [34, 36, 7, 41, 12, 20]
    assert donors["is_female"].tolist() == [
        *(True, False, False),
        *(True, False, False),
    ]
    assert donors["source_year"].tolist() == [2013] * 6
    assert donors["peinusyr"].tolist() == ["acs:2012"] + ["acs:2013"] * 5
    assert set(donors["prcitshp"]) == {"acs:not_a_citizen"}
    assert set(donors["penatvty"]) == {"acs:foreign_born"}
    assert donors["foreign_born"].tolist() == [True] * 6


def test_a_recent_naturalized_arrival_counts(tmp_path):
    text = _SURVEY.replace("B4  70 45 M 4 1999", "B4  70 45 M 4 2012")
    result = _families(_read(tmp_path, text))
    donors = _rows(result).set_index("person_id")
    assert donors.loc[_BASE + 7, "prcitshp"] == "acs:naturalized"
    assert _counts(result.left_out, "reason")["arrived_earlier"] == (0, 0)


@pytest.mark.parametrize(
    ("years_back", "people"), [(0, 5), (1, 6), (13, 6), (14, 7), (3000, 7)]
)
def test_the_window_includes_both_ends(survey, years_back, people):
    result = _families(survey, _arrivals(years_back=years_back))
    assert len(result.persons) == people


def test_one_parent_left_is_promoted(tmp_path):
    # The first of two parents is a native, so only the second stays.
    text = """
    A1 10 30 F 5 2013 5 00
    A2 11 60 F 1  .   1 06
    A3 12 61 M 5 2013 1 06
    """
    persons = _families(_read(tmp_path, text)).persons
    assert persons["parent_id"].fillna(0).tolist() == [_BASE + 2, 0]
    assert persons["second_parent_id"].isna().all()
    assert persons["parent_link"].tolist()[0] == "linked"


def test_linking_changes_nothing_but_new_columns(survey):
    families = _families(survey)
    schedule = _schedule(families)
    before = schedule.frames[2014].copy(deep=True)
    linked = _link(schedule, families)
    frame = linked.frames[2014]
    assert_frame_equal(schedule.frames[2014], before)
    assert_frame_equal(frame[list(before)], before)
    assert linked.alignment == schedule.alignment
    assert "families" not in schedule.provenance
    added = [name for name in frame if name not in before]
    assert added == [
        *("household_id", "spouse_person_id", "partner_person_id"),
        *("parent_person_id", "second_parent_person_id", "marital_status"),
        *("citizenship", "stratum", "spouse_link", "partner_link"),
        *("parent_link", "donor_entry_year", "parity"),
    ]
    for name in added:
        if name.endswith(("_id", "_year")) or name == "parity":
            assert frame[name].dtype == pd.Int64Dtype(), name
    assert frame["parity"].isna().all()
    with pytest.raises(ParitySeedMissing):
        _parities(frame["parity"].tolist())


def test_provenance_can_be_written_as_json(survey):
    families = _families(survey, seed=np.int64(7))
    linked = _link(_schedule(families), families, largest=np.int64(3))
    (record,) = json.loads(json.dumps(linked.provenance["families"]))
    assert record["year"] == 2013
    assert record["seed"] == 7
    assert record["rule"] == {
        "years_back": 1,
        "family": "linked",
        "source": {"record": "invented record", "status": "invented"},
    }
    assert record["age_rule"]["younger_share"] == 0
    assert [row["reason"] for row in record["left_out"]] == list(_LEFT)
    assert record["left_out"][1] == {
        "reason": "native",
        "people": 2,
        "weight": 280,
    }
    assert len(record["ties"]) == 15


def test_a_year_without_arrivals_has_no_cohort(survey):
    families = _families(survey)
    linked = _link(
        _schedule(families, {2014: 0.0, 2015: 0.615}), families, largest=0
    )
    assert list(linked.frames) == [2015]
    assert linked.frames[2015]["household_id"].tolist() == [1, 1, 1, 2, 2, 3]


# Properties on drawn files.


def _drawn_file(rng: np.random.Generator) -> pd.DataFrame:
    """Draw households whose roles follow the survey's structure only."""
    rows = []
    for home in range(1, rng.integers(2, 9)):
        if rng.random() < 0.2:
            roles = [
                rng.choice(
                    ["institutional_resident", "noninstitutional_resident"]
                )
            ]
        else:
            members = rng.choice(
                [
                    *("spouse", "unmarried_partner", "child"),
                    *("child", "parent", "other_member"),
                ],
                size=rng.integers(0, 6),
            )
            roles = ["reference_person", *members]
        for number, role in enumerate(roles, start=1):
            native = rng.random() < 0.35
            unknown = rng.random() < (0.8 if native else 0.1)
            rows.append(
                {
                    "household": home,
                    "person_number": number,
                    "person_weight": float(rng.integers(1, 400)),
                    "age": int(rng.choice([0, 1, 9, 30, 64])),
                    "sex": str(rng.choice(["female", "male"])),
                    "nativity": "native" if native else "foreign_born",
                    "citizenship": (
                        "citizen_by_birth"
                        if native
                        else str(rng.choice(["naturalized", "not_a_citizen"]))
                    ),
                    "entry_year": (
                        pd.NA if unknown else int(rng.integers(2009, 2014))
                    ),
                    "relationship": str(role),
                    "marital_status": str(
                        rng.choice(["married", "married", "never_married"])
                    ),
                }
            )
    return pd.DataFrame(rows)


#: Each part is short, so that a slow computer can run them one by one.
_IN_PARTS = pytest.mark.parametrize("part", range(4))


@_IN_PARTS
@pytest.mark.parametrize("family", FamilyRule)
def test_drawn_files_add_up_and_ignore_row_order(family, part):
    rng = np.random.default_rng([20131224, part])
    rule = _arrivals(family, years_back=2)
    ages = _ages(younger=0.5)
    seen = set()
    for seed in range(50 * part, 50 * part + 50):
        frame = _drawn_file(rng)
        result = _families(_year(frame), rule, ages, seed)
        persons, left = result.persons, result.left_out
        assert len(persons) + left["people"].sum() == len(frame)
        assert (
            persons["weight"].sum() + left["weight"].sum()
            == frame["person_weight"].sum()
        )
        infants = result.infants
        assert left["reason"].iloc[-1] == "not_born_at_reference_date"
        assert left["people"].iloc[-1] == len(infants)
        assert left["weight"].iloc[-1] == infants["weight"].sum()
        attained = attained_ages(frame["age"], ages, year=2013, seed=seed)
        for row, (age, entry) in enumerate(
            zip(frame["age"], frame["entry_year"], strict=True)
        ):
            # The birth of somebody a year younger can't follow the entry.
            if entry is not pd.NA and entry < 2013 - age:
                attained[row] = age
        rows = persons["person_id"].to_numpy() - _BASE
        assert persons["entry_age"].tolist() == attained[rows].tolist()
        assert (attained[infants["person_id"].to_numpy() - _BASE] == -1).all()
        for link in _TIES:
            rows = result.ties[result.ties["link"] == link]
            assert rows["people"].sum() == len(persons)
            assert rows["weight"].sum() == persons["weight"].sum()
        family_of = persons.set_index("person_id")["family_id"]
        for name in ("spouse", "partner", "parent", "second_parent"):
            held = persons[persons[f"{name}_id"].notna()]
            others = family_of.loc[held[f"{name}_id"]].tolist()
            assert others == held["family_id"].tolist()
        for name in _TIES:
            linked = persons[f"{name}_link"] == "linked"
            assert linked.eq(persons[f"{name}_id"].notna()).all()
        seen |= {
            r for r, n in zip(left["reason"], left["people"], strict=True) if n
        }

        order = rng.permutation(len(frame))
        again = _families(_year(frame.iloc[order]), rule, ages, seed)
        for name in ("persons", "infants", "left_out", "ties"):
            assert_frame_equal(getattr(again, name), getattr(result, name))
    assert seen == set(_LEFT)


# An independent comparison. True families come first, and the survey
# records only each member's tie to the reference person.


def _true_households(rng):
    """Draw households as people with true roles, without the package."""
    homes = []
    for _ in range(int(rng.integers(3, 9))):
        roles = ["head"]
        couple = rng.choice(["none", "spouse", "partner"])
        if couple != "none":
            roles.append(couple)
        roles += ["child"] * int(rng.integers(0, 4))
        roles += ["parent"] * int(rng.integers(0, 3))
        roles += ["lodger"] * int(rng.integers(0, 2))
        people = []
        for role in roles:
            native = bool(rng.random() < 0.3)
            people.append(
                {
                    "role": role,
                    "native": native,
                    "entry": None if native else int(rng.integers(2012, 2014)),
                    "weight": int(rng.integers(1, 500)),
                }
            )
        # Give the head and the others arbitrary person numbers.
        homes.append([people[i] for i in rng.permutation(len(people))])
    return homes


def _as_survey(homes) -> pd.DataFrame:
    recorded = {
        "head": "reference_person",
        "spouse": "spouse",
        "partner": "unmarried_partner",
        "child": "child",
        "parent": "parent",
        "lodger": "other_member",
    }
    rows = []
    for home, people in enumerate(homes, start=1):
        wed = any(person["role"] == "spouse" for person in people)
        for number, person in enumerate(people, start=1):
            married = person["role"] == "spouse" or (
                person["role"] == "head" and wed
            )
            rows.append(
                {
                    "household": home,
                    "person_number": number,
                    "person_weight": float(person["weight"]),
                    "age": 30,
                    "sex": "female",
                    "nativity": (
                        "native" if person["native"] else "foreign_born"
                    ),
                    "citizenship": (
                        "citizen_by_birth"
                        if person["native"]
                        else "not_a_citizen"
                    ),
                    "entry_year": person["entry"],
                    "relationship": recorded[person["role"]],
                    "marital_status": "married" if married else "divorced",
                }
            )
    # A list with gaps would turn whole years into floats.
    return pd.DataFrame(rows).astype({"entry_year": "Int64"})


def _truth(homes, same_year: bool):
    """Return the true families and their ties, by position in the file."""
    families, ties = {}, set()
    start = 0
    for home, people in enumerate(homes):
        group = {}
        for offset, person in enumerate(people):
            if person["native"]:
                continue
            # Everyone but a lodger is a relative of the head.
            unit = offset if person["role"] == "lodger" else "kin"
            split = person["entry"] if same_year else 0
            group[offset] = (home, unit, split)
            families.setdefault(group[offset], set()).add(start + offset)
        head = [p["role"] for p in people].index("head")
        for offset, person in enumerate(people):
            if offset not in group or group[offset] != group.get(head):
                continue
            me, other = start + offset, start + head
            if person["role"] in ("spouse", "partner"):
                ties |= {(person["role"], me, other)}
                ties |= {(person["role"], other, me)}
            elif person["role"] == "child":
                ties |= {("parent", me, other)}
            elif person["role"] == "parent":
                ties |= {("parent", other, me)}
        start += len(people)
    return set(map(frozenset, families.values())), ties


@_IN_PARTS
@pytest.mark.parametrize("family", FamilyRule)
def test_true_families_come_back(family, part):
    rng = np.random.default_rng([7, part])
    kinds = set()
    two_parents = through_native = 0
    for _ in range(50):
        homes = _true_households(rng)
        same_year = family is FamilyRule.LINKED_SAME_ENTRY_YEAR
        groups, ties = _truth(homes, same_year)
        result = _families(_year(_as_survey(homes)), _arrivals(family))
        assert {
            frozenset(person - _BASE for person in group)
            for group in _groups(result)
        } == groups
        found = set()
        for name in ("spouse", "partner", "parent", "second_parent"):
            held = result.persons[result.persons[f"{name}_id"].notna()]
            found |= {
                (name.removeprefix("second_"), me - _BASE, other - _BASE)
                for me, other in zip(
                    held["person_id"], held[f"{name}_id"], strict=True
                )
            }
        assert found == ties
        flat = [person for people in homes for person in people]
        weight = {
            frozenset(group): sum(flat[i]["weight"] for i in group)
            for group in groups
        }
        table = result.persons.groupby("family_id")
        for _, members in table:
            ids = frozenset(int(i) - _BASE for i in members["person_id"])
            assert members["weight"].sum() == weight[ids]
        for link in _TIES:
            people = {me for kind, me, _ in ties if kind == link}
            assert _counts(result.ties, "link", "status")[link, "linked"] == (
                len(people),
                sum(flat[i]["weight"] for i in people),
            )
        kinds |= {kind for kind, _, _ in ties}
        two_parents += result.persons["second_parent_id"].notna().sum()
        tied = {me for _, me, _ in ties}
        through_native += any(
            len(group) > 1 and not group & tied for group in groups
        )
    assert kinds == set(_TIES)
    assert two_parents and through_native


# Refusals.


@pytest.mark.parametrize("years_back", [-1, 1.0, True, "1", None])
def test_a_malformed_window_is_refused(years_back):
    with pytest.raises(InvalidArrivalRule):
        ArrivalRule(years_back, FamilyRule.LINKED, _INVENTED)


def test_a_malformed_rule_is_refused(survey):
    with pytest.raises(InvalidArrivalRule):
        ArrivalRule(1, "linked", _INVENTED)
    with pytest.raises(InvalidArrivalRule):
        ArrivalRule(1, FamilyRule.LINKED, "a note")
    with pytest.raises(InvalidArrivalRule):
        immigrant_families(survey, 1, age_rule=_ages(), seed=7)
    assert all(
        parameter.default is Parameter.empty
        for parameter in signature(ArrivalRule).parameters.values()
    )


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("sex", "f"),
        ("nativity", "foreign"),
        ("citizenship", "citizen"),
        ("entry_year", 2014),
    ],
)
@pytest.mark.parametrize("row", [0, 4])
def test_a_bad_record_anywhere_is_refused(survey, column, value, row):
    persons = survey.persons
    persons.loc[row, column] = value
    with pytest.raises(InvalidImmigrantRecords):
        _families(_year(persons))


@pytest.mark.parametrize(
    ("row", "citizenship"),
    [
        (0, "citizen_by_birth"),
        (7, "citizen_by_birth"),
        (4, "naturalized"),
        (4, "not_a_citizen"),
    ],
)
def test_nativity_and_citizenship_have_to_agree(survey, row, citizenship):
    persons = survey.persons
    persons.loc[row, "citizenship"] = citizenship
    with pytest.raises(InvalidImmigrantRecords):
        _families(_year(persons))


def test_only_an_immigrant_needs_a_weight(survey):
    persons = survey.persons
    persons.loc[4, "person_weight"] = 0.0
    assert len(_families(_year(persons)).persons) == 6
    persons.loc[2, "person_weight"] = 0.0
    with pytest.raises(InvalidImmigrantRecords):
        _families(_year(persons))


def test_an_empty_file_gives_empty_tables(survey):
    result = _families(_year(survey.persons.iloc[:0]))
    assert result.persons.empty
    assert result.infants.empty
    assert result.left_out["weight"].tolist() == [0] * 5
    assert result.ties["people"].tolist() == [0] * 15


def test_only_a_survey_year_is_read(survey):
    with pytest.raises(InvalidImmigrantRecords):
        _families(survey.persons)


def test_refusals_of_called_functions_pass_through(survey):
    with pytest.raises(InvalidHousehold):
        _families(_year(survey.persons.drop(columns="relationship")))
    with pytest.raises(InvalidAttainedAges):
        _families(survey, seed=-1)


def test_an_empty_pool_gives_no_donors(survey):
    persons = survey.persons
    persons["entry_year"] = pd.array([pd.NA] * len(persons), dtype="Int64")
    result = _families(_year(persons))
    assert result.persons.empty
    assert result.left_out["people"].sum() == 11
    assert len(result.ties) == 15
    with pytest.raises(InvalidImmigrantRecords):
        _rows(result)


@pytest.mark.parametrize("year", [2014, 2018, 2019, 2022])
def test_a_held_out_year_gives_no_donors(survey, year):
    result = _families(_year(survey.persons, year), _arrivals(years_back=30))
    with pytest.raises(HoldoutReadRefused):
        _rows(_families(survey, _arrivals(years_back=30)), result)


@pytest.mark.parametrize("which", ["rule", "age_rule"])
def test_production_needs_two_frozen_rules(survey, which):
    sources = {"rule": _FROZEN, "age_rule": _FROZEN}
    good = _families(survey, _arrivals(source=_FROZEN), _ages(source=_FROZEN))
    schedule = _schedule(good, production=True)
    _link(schedule, good)
    sources[which] = ConventionSource("a proposal", ConventionStatus.PROPOSED)
    loose = _families(
        survey,
        _arrivals(source=sources["rule"]),
        _ages(source=sources["age_rule"]),
    )
    with pytest.raises(InvalidArrivalRule):
        _link(schedule, loose)


@pytest.mark.parametrize(
    "provenance",
    [
        {},
        {"timing_bridge": {}},
        {"timing_bridge": None},
        {"timing_bridge": {"production": "no"}},
    ],
)
def test_a_schedule_needs_its_production_record(survey, provenance):
    families = _families(survey)
    schedule = replace(_schedule(families), provenance=provenance)
    with pytest.raises(InvalidLinkedSchedule):
        _link(schedule, families)


def test_a_cohort_needs_exactly_these_donors(survey):
    families = _families(survey)
    donors = _rows(families)
    schedules = [
        _schedule(families, donors=donors.iloc[1:]),
        _schedule(
            families, donors=donors.assign(person_id=donors["person_id"] + 1)
        ),
        # The same people under another age draw are other donors.
        _schedule(
            families, donors=donors.assign(entry_age=donors["entry_age"] + 1)
        ),
    ]
    whole = _schedule(families)
    frame = whole.frames[2014]
    schedules.append(
        replace(whole, frames={2014: pd.concat([frame, frame.iloc[:1]])})
    )
    schedules.append(
        replace(whole, frames={2014: frame.drop(columns="donor_person_id")})
    )
    schedules.append(whole.frames)
    for schedule in schedules:
        with pytest.raises(InvalidLinkedSchedule):
            _link(schedule, families)


def _changed(schedule, year=2014, **columns) -> EntrantSchedule:
    """Replace columns of one cohort."""
    frame = schedule.frames[year].assign(**columns)
    return replace(schedule, frames={**schedule.frames, year: frame})


def test_swapped_weights_are_refused():
    """The ties would lead to people who stand for another number."""
    frame = _alone([(12.0, 40, "female", 2013), (18.0, 30, "male", 2013)])
    families = _families(_year(frame))
    schedule = _schedule(families, {2014: 0.03, 2015: 0.06})
    linked = _link(schedule, families)
    np.testing.assert_allclose(linked.frames[2014]["weight"], [12, 18])
    np.testing.assert_allclose(linked.frames[2015]["weight"], [24, 36])
    for year, weights in ((2014, [18.0, 12.0]), (2015, [36.0, 24.0])):
        for columns in (
            {"weight": weights, "start_weight": weights},
            {"weight": weights},
            {"start_weight": weights},
        ):
            with pytest.raises(InvalidLinkedSchedule, match="weight"):
                _link(_changed(schedule, year, **columns), families)


def test_a_schedule_of_other_weights_is_refused(tmp_path):
    """The same couple and child, but the couple's weights swapped."""
    text = """
    A1 {} 34 F 5 2012 1 00
    A2 {} 36 M 5 2013 1 01
    A3  5  7 M 5 2013 5 02
    """
    built = _families(_read(tmp_path, text.format(12, 18)))
    other = _families(_read(tmp_path, text.format(18, 12)))
    schedule = _schedule(built, {2014: 0.035})
    np.testing.assert_allclose(
        _link(schedule, built).frames[2014]["weight"], [12, 18, 5]
    )
    with pytest.raises(InvalidLinkedSchedule, match="weight"):
        _link(schedule, other)


@pytest.mark.parametrize("bad", [0.0, -1.0, math.nan, math.inf, "12", pd.NA])
def test_unusable_weights_are_refused(survey, bad):
    families = _families(survey)
    schedule = _schedule(families)
    weights = schedule.frames[2014]["weight"].astype(object)
    for places in (weights.index[:1], weights.index):
        changed = weights.copy()
        changed[places] = bad
        for name in ("weight", "start_weight"):
            with pytest.raises(InvalidLinkedSchedule):
                _link(_changed(schedule, **{name: changed}), families)


def test_one_factor_holds_within_a_year_and_not_across_years():
    families = _four_people()
    schedule = _schedule(
        None, donors=_rows(*families, pooling=Pooling.EQUAL_YEARS)
    )
    weights = schedule.frames[2014]["weight"].to_numpy()
    factors = weights / [40, 60, 150, 50]
    assert factors[0] == pytest.approx(factors[1], rel=1e-12)
    assert factors[2] == pytest.approx(factors[3], rel=1e-12)
    assert factors[0] == pytest.approx(2 * factors[2], rel=1e-12)
    _link(schedule, *families, pooling=Pooling.EQUAL_YEARS)
    # The same total within 2011, but shared out in another way.
    weights = weights + [0, 0, 1, -1]
    changed = _changed(schedule, weight=weights, start_weight=weights)
    with pytest.raises(InvalidLinkedSchedule, match="2011"):
        _link(changed, *families, pooling=Pooling.EQUAL_YEARS)


def _partners(weights=(10.0, 10.0)) -> ImmigrantFamilies:
    """Give an unmarried couple, whose entrants get the numbers 6 and 7."""
    return _families(
        _year(
            _alone([(weight, 30, "female", 2013) for weight in weights])
            .assign(household=1, person_number=[1, 2])
            .assign(relationship=["reference_person", "unmarried_partner"])
        )
    )


@pytest.mark.parametrize(
    "values, dtype",
    [
        (["10", "10"], object),
        (["10", "10"], "string"),
        ([10.0, 10.0], object),
        ([10, 10], object),
        ([True, True], bool),
        ([True, True], "boolean"),
        ([10, 10], complex),
        (["10", "10"], "category"),
    ],
)
def test_weights_have_to_be_columns_of_numbers(values, dtype):
    """Two people weighing "10" would add up to "1010"."""
    families = _partners()
    schedule = _schedule(families, {2014: 0.02})
    column = pd.Series(values, dtype=dtype)
    for names in (
        ["weight", "start_weight"],
        ["weight"],
        ["start_weight"],
    ):
        changed = _changed(schedule, **dict.fromkeys(names, column))
        with pytest.raises(
            InvalidLinkedSchedule,
            match=f"the {names[0]} of cohort 2014 isn't a column of numbers",
        ):
            _link(changed, families)


@pytest.mark.parametrize("dtype", ["int64", "float64", "Int64", "Float64"])
def test_every_column_of_numbers_can_hold_the_weights(dtype):
    families = _partners()
    column = pd.Series([10, 10], dtype=dtype)
    changed = _changed(
        _schedule(families, {2014: 0.02}), weight=column, start_weight=column
    )
    frame = _link(changed, families).frames[2014]
    assert frame["weight"].sum() == frame["start_weight"].sum() == 20


def test_both_weights_need_the_same_factor():
    """Each column has one factor here, 1 and 2, but a new schedule has one."""
    families = _partners((35.0, 15.0))
    schedule = _schedule(families, {2014: 0.05})
    np.testing.assert_allclose(schedule.frames[2014]["weight"], [35, 15])
    once, twice = [35.0, 15.0], [70.0, 30.0]
    for weights in (once, twice):
        same = _changed(schedule, weight=weights, start_weight=weights)
        assert _link(same, families).frames[2014]["weight"].tolist() == weights
    nearly = [35.0, float(np.nextafter(15.0, 16.0))]
    for weight, start in ((once, twice), (twice, once), (once, nearly)):
        changed = _changed(schedule, weight=weight, start_weight=start)
        with pytest.raises(InvalidLinkedSchedule, match="2014 differ"):
            _link(changed, families)


@pytest.mark.parametrize(
    "numbers, dtype, match",
    [
        ([6.5, 7.5], None, "whole numbers"),
        ([6.0, 7.0], None, "whole numbers"),
        ([6.0, 7.0], "Float64", "whole numbers"),
        (["6", "7"], object, "whole numbers"),
        ([6, 7], object, "whole numbers"),
        ([False, True], bool, "whole numbers"),
        ([6, 6], None, "a person_id twice"),
        ([7, 7], "Int64", "a person_id twice"),
    ],
)
def test_entrants_need_whole_numbers_of_their_own(numbers, dtype, match):
    """The ties of 6.5 and 7.5 would lead to 7 and 6, who don't exist."""
    families = _partners()
    changed = _changed(
        _schedule(families, {2014: 0.02}),
        person_id=pd.Series(numbers, dtype=dtype),
    )
    with pytest.raises(InvalidLinkedSchedule, match=match):
        _link(changed, families)


@pytest.mark.parametrize("dtype", ["int64", "Int64"])
def test_partners_get_each_others_number(dtype):
    families = _partners()
    changed = _changed(
        _schedule(families, {2014: 0.02}),
        person_id=pd.Series([70, 20], dtype=dtype),
    )
    frame = _link(changed, families).frames[2014]
    assert frame["partner_person_id"].tolist() == [20, 70]


def test_two_cohorts_cannot_share_a_number():
    families = _partners()
    schedule = _schedule(families, {2014: 0.02, 2015: 0.02})
    assert schedule.frames[2015]["person_id"].tolist() == [8, 9]
    _link(schedule, families)
    with pytest.raises(InvalidLinkedSchedule, match="an earlier cohort"):
        _link(_changed(schedule, 2015, person_id=[7, 8]), families)


@pytest.mark.parametrize("missing", [pd.NA, None, math.nan])
@pytest.mark.parametrize(
    "name",
    [
        *("person_id", "donor_person_id", "donor_source_year", "entry_age"),
        *("sex", "donor_peinusyr", "donor_prcitshp", "donor_penatvty"),
        *("foreign_born", "weight", "start_weight"),
    ],
)
def test_a_missing_donor_field_is_refused(survey, name, missing):
    families = _families(survey)
    schedule = _schedule(families)
    values = schedule.frames[2014][name].astype(object).tolist()
    for place in (0, 5):
        changed = [*values[:place], missing, *values[place + 1 :]]
        column = pd.Series(changed, dtype=object)
        with pytest.raises(InvalidLinkedSchedule):
            _link(_changed(schedule, **{name: column}), families)


def _by_donor(frame: pd.DataFrame) -> dict:
    """Name each entrant's ties by donors and not by entrants."""
    donor = frame.set_index("person_id")["donor_person_id"]
    return {
        int(row["donor_person_id"]): tuple(
            None if pd.isna(row[name]) else int(donor[row[name]])
            for name in (
                *("spouse_person_id", "partner_person_id"),
                *("parent_person_id", "second_parent_person_id"),
            )
        )
        for row in frame.to_dict("records")
    }


#: A person with both parents, a couple with a child, and two partners.
_TWO_PARENTS = """
A1 10 30 F 5 2013 5 00
A2 11 60 F 5 2013 1 06
A3 12 61 M 5 2013 1 06
B1 13 40 M 5 2013 1 00
B2 14 41 F 5 2013 1 01
B3 15  9 F 5 2013 5 02
C1 16 33 M 5 2013 5 00
C2 17 32 F 5 2013 5 13
"""


def test_both_parents_are_linked(tmp_path):
    families = _families(_read(tmp_path, _TWO_PARENTS))
    linked = _link(_schedule(families, {2014: 0.108, 2015: 0.216}), families)
    a1, a2, a3, b1, b2, b3, c1, c2 = range(_BASE, _BASE + 8)
    for frame in linked.frames.values():
        assert _by_donor(frame) == {
            a1: (None, None, a2, a3),
            a2: (None, None, None, None),
            a3: (None, None, None, None),
            b1: (b2, None, None, None),
            b2: (b1, None, None, None),
            b3: (None, None, b1, None),
            c1: (None, c2, None, None),
            c2: (None, c1, None, None),
        }
        assert frame["parent_link"].tolist()[0] == "linked"


def test_a_cohort_in_another_order_has_the_same_ties(tmp_path):
    families = _families(_read(tmp_path, _TWO_PARENTS))
    schedule = _schedule(families, {2014: 0.108})
    births = {_BASE + 1: 3}
    expected = _link(schedule, families, parity=births).frames[2014]
    rng = np.random.default_rng(5)
    frame = schedule.frames[2014]
    backwards = list(range(8))[::-1]
    for order in (backwards, *(rng.permutation(8) for _ in range(9))):
        for moved in (
            frame.iloc[order],
            frame.iloc[order].reset_index(drop=True),
        ):
            linked = _link(
                replace(schedule, frames={2014: moved}),
                families,
                parity=births,
            ).frames[2014]
            assert linked["person_id"].tolist() == [6 + n for n in order]
            # Written out, because ``expected`` comes from the same function.
            ties = linked.set_index("person_id")
            assert ties["partner_person_id"].dropna().to_dict() == {
                12: 13,
                13: 12,
            }
            assert ties["spouse_person_id"].dropna().to_dict() == {
                9: 10,
                10: 9,
            }
            assert ties["parent_person_id"].dropna().to_dict() == {6: 7, 11: 9}
            assert ties["second_parent_person_id"].dropna().to_dict() == {6: 8}
            assert_frame_equal(
                linked.sort_values("person_id").reset_index(drop=True),
                expected,
            )


@pytest.mark.parametrize("largest", [-1, 3.0, 3.5, True, None, 2**63 - 2])
def test_an_invalid_household_number_is_refused(survey, largest):
    families = _families(survey)
    schedule = _schedule(families)
    with pytest.raises(InvalidLinkedSchedule):
        _link(schedule, families, largest=largest)


def test_each_refusal_has_its_own_code():
    refusals = (
        InvalidArrivalRule,
        InvalidImmigrantRecords,
        InvalidLinkedSchedule,
    )
    assert all(issubclass(r, OpenPopulationError) for r in refusals)
    codes = {r.code for r in refusals} | {OpenPopulationError.code}
    assert len(codes) == 4


def test_weights_are_summed_exactly(tmp_path):
    frame = _read(tmp_path).persons
    frame["person_weight"] = [0.1] * len(frame)
    left = _counts(_families(_year(frame)).left_out, "reason")
    assert left["native"] == (2, math.fsum([0.1] * 2))
