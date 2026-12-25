"""Turn one American Community Survey year into families of immigrants.

Implement docs/design/open_population.md §3.1 (immigrant entry) and §5.4
(links between the arrivals of one cohort). A survey year gives donors for
the sized schedules of inflow_controls.py. Those schedules drop every
column that they don't know, so link_families adds the ties, households
and unknowns of the same people to a finished schedule.

The survey records each member's relationship to one reference person.
A family here is all recent immigrants whom the spouse, partner and parent
links connect, also through somebody who isn't a recent immigrant. It
follows ties, not shared homes: the immigrant child of two natives gets a
household alone. Ties are the interview's, not the arrival's.

An entry age is the age on 31 December of the year before the arrival, as
engine/entrant_schedule.py wants it. So the age rule has to move ages to
31 December of the survey year. Whoever comes out at -1 was born in the
year of arrival and can't enter at the end of the year before it.
``infants`` lists these people, and donor_rows hands them on, because the
schedule has to take their share off the arrivals' control. Below -1 the
drawn age contradicts the entry year; those people are counted only.

docs/design/open_population_op0_1.md leaves the entry window and the
arrival unit open, so ArrivalRule has no defaults. A schedule built for
production needs both rules frozen. Parity stays missing for whoever has
no given count, so that live fertility refuses these people.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from enum import Enum
from numbers import Integral
from typing import Any

import numpy as np
import pandas as pd
from scipy.sparse import coo_array
from scipy.sparse.csgraph import connected_components

from populace_dynamics.engine.entrant_schedule import EntrantSchedule
from populace_dynamics.open_population.acs_bridge import (
    AttainedAgeRule,
    LinkStatus,
    attained_ages,
    household_links,
    restrict_links,
)
from populace_dynamics.open_population.acs_reader import (
    ACS_HOLDOUT_YEARS,
    AcsYear,
    HoldoutReadRefused,
)
from populace_dynamics.open_population.conventions import (
    FOREIGN_BORN_COLUMN,
    PARITY_COLUMN,
    ConventionSource,
)
from populace_dynamics.open_population.errors import OpenPopulationError

#: The status of a tie that the survey shows and the family rule cuts.
OUTSIDE_FAMILY = "outside_family"
LEFT_OUT_REASONS = (
    "native_recent_entry",
    "native",
    "entry_year_unknown",
    "arrived_earlier",
    "not_born_at_reference_date",
    "born_in_year_of_arrival",
    "born_after_arrival",
)
_IMMIGRANT = ""
_INFANT = "born_in_year_of_arrival"
_SEXES = ("female", "male")
_NATIVITIES = ("native", "foreign_born")
_CITIZENSHIP_NATIVITY = {
    "citizen_by_birth": "native",
    "naturalized": "foreign_born",
    "not_a_citizen": "foreign_born",
}
_LINKS = ("spouse", "partner", "parent", "second_parent")
_TIES = ("spouse", "partner", "parent")
_TIE_STATUSES = (
    LinkStatus.LINKED.value,
    OUTSIDE_FAMILY,
    LinkStatus.NO_RELATION.value,
    LinkStatus.NOT_IN_HOUSEHOLD.value,
    LinkStatus.UNKNOWN.value,
)
#: Person IDs are the survey year times this number, plus the row.
_IDS_PER_YEAR = 10_000_000
_INT64_MAX = np.iinfo(np.int64).max


class InvalidArrivalRule(OpenPopulationError):
    """Refuse a malformed rule, or an unfrozen one in production."""

    code = "INVALID_ARRIVAL_RULE"


class InvalidImmigrantRecords(OpenPopulationError):
    """Refuse survey records that cannot give immigrant donors."""

    code = "INVALID_IMMIGRANT_RECORDS"


class InvalidLinkedSchedule(OpenPopulationError):
    """Refuse a schedule that these families did not supply."""

    code = "INVALID_LINKED_SCHEDULE"


def _whole(value: object) -> bool:
    return isinstance(value, Integral) and not isinstance(
        value, (bool, np.bool_, np.timedelta64)
    )


class FamilyRule(str, Enum):
    """Say which immigrants arrive as one family."""

    LINKED = "linked"
    LINKED_SAME_ENTRY_YEAR = "linked_same_entry_year"


@dataclass(frozen=True, slots=True)
class ArrivalRule:
    """Name the recent entry years, the family rule and their record.

    Entry years from the survey year less ``years_back`` through the survey
    year are recent.
    """

    years_back: int
    family: FamilyRule
    source: ConventionSource

    def __post_init__(self) -> None:
        if not _whole(self.years_back) or self.years_back < 0:
            raise InvalidArrivalRule("years_back must be a whole number")
        if type(self.family) is not FamilyRule:
            raise InvalidArrivalRule("supply a FamilyRule")
        if type(self.source) is not ConventionSource:
            raise InvalidArrivalRule("supply a ConventionSource")
        object.__setattr__(self, "years_back", int(self.years_back))


@dataclass(frozen=True, eq=False)
class ImmigrantFamilies:
    """Hold one survey year's recent immigrants and who was left out.

    ``persons`` has a row for each immigrant in the reader's order, and
    ``infants`` one for each person born in the year of arrival.
    ``left_out`` counts everybody else by reason, and ``ties`` counts the
    immigrants by link and status. Both hold a row for every zero.
    """

    year: int
    rule: ArrivalRule
    age_rule: AttainedAgeRule
    seed: int
    persons: pd.DataFrame = field(repr=False)
    infants: pd.DataFrame = field(repr=False)
    left_out: pd.DataFrame = field(repr=False)
    ties: pd.DataFrame = field(repr=False)


def _check_records(persons: pd.DataFrame, year: int) -> None:
    """Check the labels and entry years of the whole file."""
    for name, allowed in (
        ("sex", _SEXES),
        ("nativity", _NATIVITIES),
        ("citizenship", tuple(_CITIZENSHIP_NATIVITY)),
    ):
        if not persons[name].isin(allowed).all():
            raise InvalidImmigrantRecords(f"unknown {name} label")
    expected = persons["citizenship"].map(_CITIZENSHIP_NATIVITY)
    if not persons["nativity"].eq(expected).all():
        raise InvalidImmigrantRecords("nativity and citizenship disagree")
    if persons["entry_year"].gt(year).fillna(False).any():
        raise InvalidImmigrantRecords("an entry after the survey year")
    if len(persons) > _IDS_PER_YEAR:
        raise InvalidImmigrantRecords("more people than person IDs")


def _reasons(
    persons: pd.DataFrame,
    ages: np.ndarray,
    entry_ages: np.ndarray,
    first_year: int,
) -> np.ndarray:
    """Give each person the first reason that fits, or none."""
    native = persons["nativity"].eq("native").to_numpy(dtype=bool)
    entry = persons["entry_year"]
    unknown = entry.isna().to_numpy(dtype=bool)
    recent = entry.ge(first_year).fillna(False).to_numpy(dtype=bool)
    conditions = (
        native & recent,
        native,
        unknown,
        ~recent,
        ages < 0,
        entry_ages == -1,
        entry_ages < -1,
    )
    return np.select(conditions, LEFT_OUT_REASONS, default=_IMMIGRANT)


def _families(
    links: pd.DataFrame,
    immigrant: np.ndarray,
    entry_year: pd.Series,
    rule: FamilyRule,
) -> np.ndarray:
    """Label each immigrant with the first row of its family, others -1."""
    count = len(links)
    sources, targets = [], []
    for name in _LINKS:
        rows = links[f"{name}_row"].to_numpy(dtype=np.int64, na_value=-1)
        held = np.flatnonzero(rows >= 0)
        sources.append(held)
        targets.append(rows[held])
    edges = (np.concatenate(sources), np.concatenate(targets))
    # Everybody can connect, so an immigrant child of a native reference
    # person and that person's immigrant spouse stay together.
    graph = coo_array(
        (np.ones(len(edges[0]), dtype=np.int8), edges), shape=(count, count)
    )
    _, component = connected_components(graph, directed=False)
    rows = np.flatnonzero(immigrant)
    parts = pd.DataFrame({"row": rows, "component": component[rows]})
    keys = ["component"]
    if rule is FamilyRule.LINKED_SAME_ENTRY_YEAR:
        parts["entry_year"] = entry_year.to_numpy(dtype=np.int64, na_value=-1)[
            rows
        ]
        keys.append("entry_year")
    labels = np.full(count, -1, dtype=np.int64)
    labels[rows] = parts.groupby(keys)["row"].transform("min")
    return labels


def _summary(weights: pd.Series, chosen: Iterable[np.ndarray]) -> dict:
    """Count people and sum their weight exactly for each selection."""
    values = weights.to_numpy()
    selections = list(chosen)
    return {
        "people": [int(mask.sum()) for mask in selections],
        "weight": [math.fsum(values[mask]) for mask in selections],
    }


def immigrant_families(
    acs: AcsYear, rule: ArrivalRule, *, age_rule: AttainedAgeRule, seed: int
) -> ImmigrantFamilies:
    """Pick out a survey year's recent immigrants and keep their ties.

    The persons need ``relationship`` and ``marital_status`` beside the
    reader's own concepts. Links and ages use the whole file, so nobody's
    age depends on the arrival rule. A tie that the survey shows and the
    family rule cuts has the status ``outside_family``.
    """
    if type(acs) is not AcsYear:
        raise InvalidImmigrantRecords("supply an AcsYear")
    if type(rule) is not ArrivalRule:
        raise InvalidArrivalRule("supply an ArrivalRule")
    everybody = acs.persons
    links = household_links(everybody)
    ages = attained_ages(everybody["age"], age_rule, year=acs.year, seed=seed)
    if (age_rule.month, age_rule.day) != (12, 31):
        raise InvalidArrivalRule(
            "entry ages need an age rule for 31 December of the survey year"
        )
    _check_records(everybody, acs.year)

    # The birth year is the survey year less the age on 31 December.
    # Unknown entry years count as the survey year and are left out below.
    entry = everybody["entry_year"].to_numpy(dtype=np.int64, na_value=acs.year)
    entry_ages = ages - (acs.year - entry + 1)
    reasons = _reasons(everybody, ages, entry_ages, acs.year - rule.years_back)
    immigrant = reasons == _IMMIGRANT
    if (everybody["person_weight"].to_numpy()[immigrant] == 0).any():
        raise InvalidImmigrantRecords("an immigrant of weight 0")
    labels = _families(links, immigrant, everybody["entry_year"], rule.family)
    # Missing labels drop everybody else and renumber the links.
    kept = restrict_links(links, pd.arrays.IntegerArray(labels, labels < 0))

    rows = np.flatnonzero(immigrant)
    ids = acs.year * _IDS_PER_YEAR + rows
    people = everybody.iloc[rows].reset_index(drop=True)
    columns = {
        "person_id": ids,
        "family_id": acs.year * _IDS_PER_YEAR + labels[rows],
        "household": people["household"],
        "person_number": people["person_number"],
        "weight": people["person_weight"],
        "entry_age": entry_ages[rows],
        "sex": people["sex"],
        "citizenship": people["citizenship"],
        "reported_entry_year": people["entry_year"],
        "marital_status": people["marital_status"],
        "stratum": kept["stratum"],
    }
    for name in _LINKS:
        columns[f"{name}_id"] = _lookup(kept[f"{name}_row"], ids)
    for name in _TIES:
        status = kept[f"{name}_link"].to_numpy(dtype=object, copy=True)
        observed = links[f"{name}_link"].to_numpy(dtype=object)[rows]
        untied = kept[f"{name}_row"].isna().to_numpy(dtype=bool)
        cut = (observed == LinkStatus.LINKED.value) & untied
        status[cut] = OUTSIDE_FAMILY
        columns[f"{name}_link"] = pd.Series(status, dtype=object)
    persons = pd.DataFrame(columns)

    born = np.flatnonzero(reasons == _INFANT)
    infants = everybody.iloc[born].reset_index(drop=True)
    infants = pd.DataFrame(
        {
            "person_id": acs.year * _IDS_PER_YEAR + born,
            "household": infants["household"],
            "person_number": infants["person_number"],
            "weight": infants["person_weight"],
            "entry_age": entry_ages[born],
            "sex": infants["sex"],
            "citizenship": infants["citizenship"],
            "reported_entry_year": infants["entry_year"],
        }
    )

    left_out = pd.DataFrame(
        {
            "reason": LEFT_OUT_REASONS,
            **_summary(
                everybody["person_weight"],
                (reasons == reason for reason in LEFT_OUT_REASONS),
            ),
        }
    )
    pairs = [(name, status) for name in _TIES for status in _TIE_STATUSES]
    ties = pd.DataFrame(
        {
            "link": [name for name, _ in pairs],
            "status": [status for _, status in pairs],
            **_summary(
                persons["weight"],
                (
                    persons[f"{name}_link"].eq(status).to_numpy(dtype=bool)
                    for name, status in pairs
                ),
            ),
        }
    )
    return ImmigrantFamilies(
        acs.year, rule, age_rule, int(seed), persons, infants, left_out, ties
    )


def donor_rows(families: ImmigrantFamilies) -> pd.DataFrame:
    """Return the donor columns of engine/entrant_schedule.py.

    ``peinusyr``, ``prcitshp`` and ``penatvty`` hold another survey's codes,
    so this survey's values carry the prefix ``acs:``. The rows of
    ``infants`` come last, with the entry age -1: the schedule's builder has
    to set them aside and take their share off the control.
    """
    if families.year in ACS_HOLDOUT_YEARS:
        raise HoldoutReadRefused("a held-out year cannot supply donors")
    persons = families.persons
    if persons.empty:
        raise InvalidImmigrantRecords("no recent immigrant to supply donors")
    donors = _donors(persons, families.year)
    if families.infants.empty:
        return donors
    infants = _donors(families.infants, families.year)
    return pd.concat([donors, infants], ignore_index=True)


def _donors(persons: pd.DataFrame, year: int) -> pd.DataFrame:
    count = len(persons)
    return pd.DataFrame(
        {
            "person_id": persons["person_id"],
            "weight": persons["weight"],
            "entry_age": persons["entry_age"],
            "is_female": persons["sex"].eq("female").to_numpy(dtype=bool),
            "source_year": np.full(count, year, dtype=np.int64),
            "peinusyr": [
                f"acs:{entry}" for entry in persons["reported_entry_year"]
            ],
            "prcitshp": [f"acs:{label}" for label in persons["citizenship"]],
            "penatvty": ["acs:foreign_born"] * count,
            FOREIGN_BORN_COLUMN: np.ones(count, dtype=bool),
        }
    )


def _lookup(positions: pd.Series, ids: np.ndarray) -> pd.Series:
    """Replace positions by IDs and keep the gaps."""
    rows = positions.to_numpy(dtype=np.int64, na_value=-1)
    found = np.full(len(rows), -1, dtype=np.int64)
    found[rows >= 0] = ids[rows[rows >= 0]]
    return pd.Series(pd.arrays.IntegerArray(found, rows < 0))


def _production(schedule: EntrantSchedule) -> bool:
    """Read whether inflow_schedule_builder ran for production."""
    if type(schedule) is not EntrantSchedule:
        raise InvalidLinkedSchedule("supply an EntrantSchedule")
    try:
        production = schedule.provenance["timing_bridge"]["production"]
    except (KeyError, TypeError) as error:
        raise InvalidLinkedSchedule("no production record") from error
    if type(production) is not bool:
        raise InvalidLinkedSchedule("the production record isn't a boolean")
    return production


def _donor_positions(
    frame: pd.DataFrame, donors: pd.DataFrame, year: int
) -> np.ndarray:
    """Find each entrant's row among the donors, all of them exactly once."""
    expected = {
        "donor_person_id": donors["person_id"],
        "donor_source_year": donors["source_year"],
        "entry_age": donors["entry_age"],
        "sex": pd.Series(
            np.where(donors["is_female"], "female", "male"), dtype=object
        ),
        "donor_peinusyr": donors["peinusyr"],
        "donor_prcitshp": donors["prcitshp"],
        "donor_penatvty": donors["penatvty"],
        FOREIGN_BORN_COLUMN: donors[FOREIGN_BORN_COLUMN],
    }
    if not {"person_id", *expected}.issubset(frame.columns):
        raise InvalidLinkedSchedule(f"cohort {year} lacks donor columns")
    positions = pd.Index(donors["person_id"]).get_indexer(
        frame["donor_person_id"]
    )
    # Another seed or rule gives the same person IDs with other values.
    if not np.array_equal(
        np.sort(positions), np.arange(len(donors))
    ) or not all(
        frame[name].tolist() == values.iloc[positions].tolist()
        for name, values in expected.items()
    ):
        raise InvalidLinkedSchedule(
            f"the donors of cohort {year} aren't exactly these immigrants"
        )
    return positions


def _births(
    parity: Mapping[int, int] | pd.Series | None, person_ids: pd.Series
) -> pd.Series:
    """Look up earlier births by donor, and keep unknown ones missing."""
    if parity is None:
        parity = {}
    if isinstance(parity, pd.Series):
        if not parity.index.is_unique:
            raise InvalidLinkedSchedule("a donor has two counts of births")
        parity = dict(zip(parity.index, parity, strict=True))
    if not isinstance(parity, Mapping) or not all(map(_whole, parity)):
        raise InvalidLinkedSchedule("parity maps donors' person IDs to counts")
    counts = [parity.get(person, pd.NA) for person in person_ids]
    for count in counts:
        if count is not pd.NA and not (
            _whole(count) and 0 <= count <= _INT64_MAX
        ):
            raise InvalidLinkedSchedule("a count of births must be whole")
    return pd.Series(counts, index=person_ids.index, dtype="Int64")


def _source(source: ConventionSource) -> dict[str, str]:
    return {"record": source.record, "status": source.status.value}


def _record(families: ImmigrantFamilies) -> dict[str, Any]:
    """Describe the families in values that json.dumps can write."""
    rule, ages = families.rule, families.age_rule
    return {
        "year": families.year,
        "seed": families.seed,
        "rule": {
            "years_back": rule.years_back,
            "family": rule.family.value,
            "source": _source(rule.source),
        },
        "age_rule": {
            "month": ages.month,
            "day": ages.day,
            "younger_share": ages.younger_share,
            "older_share": ages.older_share,
            "source": _source(ages.source),
        },
        "left_out": families.left_out.to_dict("records"),
        "ties": families.ties.to_dict("records"),
    }


def link_families(
    schedule: EntrantSchedule,
    families: ImmigrantFamilies,
    *,
    largest_household_id: int,
    parity: Mapping[int, int] | pd.Series | None = None,
) -> EntrantSchedule:
    """Add ties, households and unknowns to each cohort of a schedule.

    Pass the schedule that a builder from ``inflow_schedule_builder`` made
    of ``donor_rows(families)``. The new schedule keeps its person IDs and
    weights. Each family gets one new household number a year, above
    ``largest_household_id``. Ties lead to people of the same cohort.
    ``entry_year`` stays the activation year, and ``donor_entry_year`` is
    the one that the survey reports. ``parity`` holds earlier births by the
    donor's person ID, and whoever isn't in it keeps a missing count.
    """
    if _production(schedule):
        for source, what in (
            (families.rule.source, "the arrival rule"),
            (families.age_rule.source, "the attained-age rule"),
        ):
            source.require_frozen(InvalidArrivalRule, what)
    if not _whole(largest_household_id) or largest_household_id < 0:
        raise InvalidLinkedSchedule(
            "the largest household number must be a whole number"
        )
    donor_rows(families)  # Refuses a held-out year or an empty pool.
    persons = families.persons
    donors = _donors(persons, families.year)
    births = _births(parity, persons["person_id"])
    # Family IDs rise with their first person, so ranks follow family_id.
    numbers, rank = np.unique(persons["family_id"], return_inverse=True)
    household = int(largest_household_id)
    if household + len(numbers) * len(schedule.frames) > _INT64_MAX:
        raise InvalidLinkedSchedule("not enough household numbers")

    frames = {}
    for year in sorted(schedule.frames):
        frame = schedule.frames[year].copy(deep=True)
        positions = _donor_positions(frame, donors, year)
        ids = np.empty(len(donors), dtype=np.int64)
        ids[positions] = frame["person_id"].to_numpy(dtype=np.int64)
        added = {"household_id": pd.Series(household + 1 + rank)}
        for name in _LINKS:
            target = pd.Index(persons["person_id"]).get_indexer(
                persons[f"{name}_id"].fillna(-1)
            )
            added[f"{name}_person_id"] = _lookup(
                pd.Series(pd.arrays.IntegerArray(target, target < 0)), ids
            )
        for name in (
            "marital_status",
            "citizenship",
            "stratum",
            *(f"{tie}_link" for tie in _TIES),
        ):
            added[name] = persons[name]
        added["donor_entry_year"] = persons["reported_entry_year"]
        added[PARITY_COLUMN] = births
        added["household_id"] = added["household_id"].astype("Int64")
        for name, values in added.items():
            frame[name] = values.iloc[positions].array
        frames[year] = frame
        household += len(numbers)
    provenance = deepcopy(schedule.provenance)
    provenance["families"] = _record(families)
    return EntrantSchedule(frames, deepcopy(schedule.alignment), provenance)


# For this run only: the module as it was, with the new functions' arguments.
# It knows one survey year, so it takes the first of the tuple.
class Pooling(Enum):
    SUM_OF_WEIGHTS = "sum_of_weights"
    EQUAL_YEARS = "equal_years"


_rows_of_one, _link_one = donor_rows, link_families


def donor_rows(families, *, pooling=None):
    one = families[0] if type(families) is tuple else families
    return _rows_of_one(one)


def link_families(schedule, families, *, largest_household_id, parity):
    linked = _link_one(
        schedule,
        families[0],
        largest_household_id=largest_household_id,
        parity=parity,
    )
    linked.provenance["families"] = [linked.provenance["families"]]
    return linked
