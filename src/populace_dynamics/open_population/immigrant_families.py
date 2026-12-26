"""Turn American Community Survey years into families of immigrants.

Implement docs/design/open_population.md §3.1 (immigrant entry) and §5.4
(links between the arrivals of one cohort). One or more survey years give
donors for the sized schedules of inflow_controls.py. Those schedules drop
every column that they don't know, so link_families adds the ties, households
and unknowns of the same people to a finished schedule.

The survey records each member's relationship to one reference person.
A family here is all recent immigrants whom the spouse, partner and parent
links connect, also through somebody who isn't a recent immigrant. It
follows ties, not shared homes: the immigrant child of two natives gets a
household alone. Ties are the interview's, not the arrival's.

A donor stands for somebody who arrives in the survey year, even one who
reports an earlier entry. engine/entrant_schedule.py wants the age on 31
December before the arrival. So the age rule has to move ages to 31 December
before the survey year, and nobody is older on that day than at a later
interview. (national_start.py uses the same rule type for the 31 December
after the interviews.) The draw can make people who entered earlier a year
younger, unless that would put their birth after the entry that they
reported (entry_ages.py). Whoever comes out at -1 was born in the survey
year. ``infants`` lists these people, and donor_rows hands
them on with that age, so that whoever sizes the arrivals can set their part
of the total aside.

docs/design/open_population_op0_1.md leaves the entry window and the
arrival unit open, so ArrivalRule has no defaults. A schedule built for
production needs both rules frozen. Parity stays missing for whoever has
no given count, so that live fertility refuses these people.

link_families also refuses a cohort whose weights aren't the donors' times
one factor for each survey year, the same for ``weight`` and
``start_weight``. Ties go by person, so with swapped weights
they would join people who stand for another number.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from enum import Enum
from itertools import pairwise
from numbers import Integral
from typing import Any

import numpy as np
import pandas as pd
from pandas.api.types import is_float_dtype, is_integer_dtype
from scipy.sparse import coo_array
from scipy.sparse.csgraph import connected_components

from populace_dynamics.engine.entrant_schedule import EntrantSchedule
from populace_dynamics.open_population.acs_bridge import (
    AttainedAgeRule,
    LinkStatus,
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
from populace_dynamics.open_population.entry_ages import entry_ages
from populace_dynamics.open_population.errors import OpenPopulationError

#: The status of a tie that the survey shows and the family rule cuts.
OUTSIDE_FAMILY = "outside_family"
LEFT_OUT_REASONS = (
    "native_recent_entry",
    "native",
    "entry_year_unknown",
    "arrived_earlier",
    "not_born_at_reference_date",
)
_IMMIGRANT = ""
_INFANT = "not_born_at_reference_date"
_SEXES = ("female", "male")
_NATIVITIES = ("native", "foreign_born")
_CITIZENSHIP_NATIVITY = {
    "citizen_by_birth": "native",
    "naturalized": "foreign_born",
    "not_a_citizen": "foreign_born",
}
_LINKS = ("spouse", "partner", "parent", "second_parent")
_TIES = ("spouse", "partner", "parent")
_COHORT_WEIGHTS = ("weight", "start_weight")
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
#: Room for rounding: weights are divided by two sums and then multiplied.
_ROUNDING = 1e-12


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


class Pooling(Enum):
    """Say how the survey years combine into one pool of donors.

    The names and words are those of immigration_gate_cells.py.
    """

    SUM_OF_WEIGHTS = "sum_of_weights"
    EQUAL_YEARS = "equal_years"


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
    ``infants`` one for each person whom ``left_out`` counts under
    ``not_born_at_reference_date``. ``left_out`` counts everybody but the
    immigrants by reason, and ``ties`` counts the immigrants by link and
    status. Both hold a row for every zero.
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
    persons: pd.DataFrame, ages: np.ndarray, first_year: int
) -> np.ndarray:
    """Give each person the first reason that fits, or none."""
    native = persons["nativity"].eq("native").to_numpy(dtype=bool)
    entry = persons["entry_year"]
    unknown = entry.isna().to_numpy(dtype=bool)
    recent = entry.ge(first_year).fillna(False).to_numpy(dtype=bool)
    conditions = (native & recent, native, unknown, ~recent, ages < 0)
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
    if type(age_rule) is AttainedAgeRule and (
        (age_rule.month, age_rule.day) != (12, 31) or age_rule.older_share > 0
    ):
        raise InvalidArrivalRule(
            "entry ages are those of 31 December before the survey year"
        )
    ages = entry_ages(everybody, age_rule, year=acs.year, seed=seed)
    _check_records(everybody, acs.year)

    reasons = _reasons(everybody, ages, acs.year - rule.years_back)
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
        "entry_age": ages[rows],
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
            "weight": infants["person_weight"],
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


def _survey_years(
    families: tuple[ImmigrantFamilies, ...],
) -> list[ImmigrantFamilies]:
    """Return the survey years in order, once they can form one pool."""
    if (
        type(families) is not tuple
        or not families
        or not all(type(one) is ImmigrantFamilies for one in families)
    ):
        raise InvalidImmigrantRecords("supply a tuple of ImmigrantFamilies")
    years = sorted(families, key=lambda one: one.year)
    for one in years:
        if one.year in ACS_HOLDOUT_YEARS:
            raise HoldoutReadRefused("a held-out year cannot supply donors")
        if one.persons.empty:
            raise InvalidImmigrantRecords(
                f"no recent immigrant of {one.year} to supply donors"
            )
    if any(a.year == b.year for a, b in pairwise(years)):
        raise InvalidImmigrantRecords("supply each survey year once")
    if any(one.rule != years[0].rule for one in years):
        raise InvalidArrivalRule("the survey years need one arrival rule")
    if any(one.age_rule != years[0].age_rule for one in years):
        raise InvalidArrivalRule("the survey years need one age rule")
    return years


def _check_pooling(pooling: object) -> None:
    if type(pooling) is not Pooling:
        raise InvalidArrivalRule("supply a Pooling")


def donor_rows(
    families: tuple[ImmigrantFamilies, ...], *, pooling: Pooling
) -> pd.DataFrame:
    """Return the donor columns of engine/entrant_schedule.py.

    ``families`` holds one or more survey years, all under the same rules.
    ``SUM_OF_WEIGHTS`` keeps the weights. ``EQUAL_YEARS`` divides each
    year's by their sum over the immigrants, so infants don't count in it,
    but are divided by it too. The immigrants come first, by year, then the
    ``infants`` with the entry age -1.

    ``peinusyr``, ``prcitshp`` and ``penatvty`` hold another survey's codes,
    so this survey's values carry the prefix ``acs:``.
    """
    years = _survey_years(families)
    _check_pooling(pooling)
    immigrants, infants = [], []
    for one in years:
        whole = 1.0
        if pooling is Pooling.EQUAL_YEARS:
            whole = math.fsum(one.persons["weight"])
        for people, rows in (
            (one.persons, immigrants),
            (one.infants.assign(entry_age=-1), infants),
        ):
            weight = people["weight"] / whole
            if not people.empty:
                rows.append(_donors(people.assign(weight=weight), one.year))
    return pd.concat([*immigrants, *infants], ignore_index=True)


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


def _check_cohort(frame: pd.DataFrame, names: list[str], year: int) -> None:
    """Require the donor columns, usable entrant IDs and usable weights."""
    needed = ["person_id", *_COHORT_WEIGHTS, *names]
    if not set(needed).issubset(frame.columns):
        raise InvalidLinkedSchedule(f"cohort {year} lacks donor columns")
    # A missing value has no truth value to compare by.
    if frame[needed].isna().any(axis=None):
        raise InvalidLinkedSchedule(f"cohort {year} has a missing donor field")
    # The column types come first. NumPy would turn 6.5 into the ID 6, and
    # read the text "10" as a number that then adds up as text.
    if not is_integer_dtype(frame["person_id"].dtype):
        raise InvalidLinkedSchedule(
            f"the person_id of cohort {year} isn't a column of whole numbers"
        )
    if frame["person_id"].duplicated().any():
        raise InvalidLinkedSchedule(f"cohort {year} has a person_id twice")
    weights = []
    for name in _COHORT_WEIGHTS:
        dtype = frame[name].dtype
        if not (is_integer_dtype(dtype) or is_float_dtype(dtype)):
            raise InvalidLinkedSchedule(
                f"the {name} of cohort {year} isn't a column of numbers"
            )
        values = frame[name].to_numpy(dtype=np.float64)
        if not ((values > 0) & (values < math.inf)).all():
            raise InvalidLinkedSchedule(
                f"the {name} of cohort {year} must be positive and finite"
            )
        weights.append(values)
    if not np.array_equal(*weights):
        raise InvalidLinkedSchedule(
            f"the weight and start_weight of cohort {year} differ"
        )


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
    _check_cohort(frame, [*expected], year)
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


def _check_weights(
    frame: pd.DataFrame, donors: pd.DataFrame, year: int
) -> None:
    """Require one factor between the donors' and the cohort's weights.

    ``donors`` come in the cohort's order. The factor may differ between
    their survey years, because ``EQUAL_YEARS`` divides each by its own sum.
    ``start_weight`` equals ``weight`` here, as _check_cohort requires.
    """
    source_years = donors["source_year"].to_numpy()
    given = donors["weight"].to_numpy(dtype=np.float64)
    weights = frame["weight"].to_numpy(dtype=np.float64)
    with np.errstate(over="ignore"):
        factors = weights / given
    for source_year in np.unique(source_years):
        held = factors[source_years == source_year]
        low, high = held.min(), held.max()
        if not (0 < low <= high < math.inf and high - low <= _ROUNDING * high):
            raise InvalidLinkedSchedule(
                f"the weights of cohort {year} don't have one factor "
                f"for the donors of {source_year}"
            )


def _births(
    parity: Mapping[int, int] | None, person_ids: pd.Series
) -> pd.Series:
    """Look up earlier births by donor, and keep the others missing."""
    given = {} if parity is None else parity
    if not isinstance(given, Mapping):
        raise InvalidLinkedSchedule("parity is None or maps donors to births")
    known = set(person_ids)
    for person, count in given.items():
        if not _whole(person) or person not in known:
            raise InvalidLinkedSchedule("parity names an unknown donor")
        if not _whole(count) or not 0 <= count <= _INT64_MAX:
            raise InvalidLinkedSchedule("a count of births must be whole")
    counts = [given.get(person, pd.NA) for person in person_ids]
    return pd.Series(counts, index=person_ids.index, dtype="Int64")


def _source(source: ConventionSource) -> dict[str, str]:
    return {"record": source.record, "status": source.status.value}


def _entered(families: ImmigrantFamilies) -> list[dict[str, Any]]:
    """Count the immigrants by survey year less reported entry year."""
    entry = families.persons["reported_entry_year"].to_numpy(dtype=np.int64)
    before = families.year - entry
    found = np.unique(before)
    chosen = (before == number for number in found)
    counts = _summary(families.persons["weight"], chosen)
    table = pd.DataFrame({"years_before_survey": found, **counts})
    return table.to_dict("records")


def _record(families: ImmigrantFamilies) -> dict[str, Any]:
    """Describe one survey year in values that json.dumps can write."""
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
        "entered": _entered(families),
        "left_out": families.left_out.to_dict("records"),
        "ties": families.ties.to_dict("records"),
    }


def link_families(
    schedule: EntrantSchedule,
    families: tuple[ImmigrantFamilies, ...],
    *,
    pooling: Pooling,
    largest_household_id: int,
    parity: Mapping[int, int] | None,
) -> EntrantSchedule:
    """Add ties, households and unknowns to each cohort of a schedule.

    Pass the schedule that a builder from ``inflow_schedule_builder`` made
    of ``donor_rows(families, ...)``. Its cohorts hold every donor but the
    infants. Each entrant needs a ``person_id`` of its own in a column of
    whole numbers. ``weight`` and ``start_weight`` have to be columns of
    positive numbers and equal in every row, as they are in a new schedule.
    The new schedule keeps its person IDs and weights. Each family
    gets one new household number a year, above ``largest_household_id``.
    Ties lead to people of the same cohort. ``entry_year`` stays the
    activation year, and ``donor_entry_year`` is the one that the survey
    reports.

    ``parity`` maps a donor's person ID to her earlier births. Whoever isn't
    in it keeps a missing count, and with ``None`` that's everybody. A cohort
    that already has one of the new columns is refused, because its values
    would be lost.

    Name the ``pooling`` that ``donor_rows`` had. ``provenance["pooling"]``
    records it as the caller's word. The weights are held to one factor
    within each survey year, and not compared with it between the years.
    ``provenance["families"]`` lists a record for each survey year.
    """
    years = _survey_years(families)
    _check_pooling(pooling)
    if _production(schedule):
        for source, what in (
            (years[0].rule.source, "the arrival rule"),
            (years[0].age_rule.source, "the attained-age rule"),
        ):
            source.require_frozen(InvalidArrivalRule, what)
    if not _whole(largest_household_id) or largest_household_id < 0:
        raise InvalidLinkedSchedule(
            "the largest household number must be a whole number"
        )
    persons = pd.concat([one.persons for one in years], ignore_index=True)
    donors = pd.concat(
        [_donors(one.persons, one.year) for one in years], ignore_index=True
    )
    births = _births(parity, persons["person_id"])
    # Family IDs rise with their first person, so ranks follow family_id.
    numbers, rank = np.unique(persons["family_id"], return_inverse=True)
    household = int(largest_household_id)
    if household + len(numbers) * len(schedule.frames) > _INT64_MAX:
        raise InvalidLinkedSchedule("not enough household numbers")

    frames = {}
    entrants: set[int] = set()
    for year in sorted(schedule.frames):
        frame = schedule.frames[year].copy(deep=True)
        positions = _donor_positions(frame, donors, year)
        _check_weights(frame, donors.iloc[positions], year)
        ids = np.empty(len(donors), dtype=np.int64)
        ids[positions] = frame["person_id"].to_numpy(dtype=np.int64)
        if not entrants.isdisjoint(ids.tolist()):
            raise InvalidLinkedSchedule(
                f"cohort {year} has a person_id of an earlier cohort"
            )
        entrants.update(ids.tolist())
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
        taken = [name for name in added if name in frame]
        if taken:
            raise InvalidLinkedSchedule(f"cohort {year} already has {taken}")
        for name, values in added.items():
            frame[name] = values.iloc[positions].array
        frames[year] = frame
        household += len(numbers)
    provenance = deepcopy(schedule.provenance)
    provenance["pooling"] = pooling.value
    provenance["families"] = [_record(one) for one in years]
    return EntrantSchedule(frames, deepcopy(schedule.alignment), provenance)
