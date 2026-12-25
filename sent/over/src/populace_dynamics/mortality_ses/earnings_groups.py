"""Sort people into the study's earnings groups, once and for life.

People are ranked by average indexed monthly earnings (AIME) within their
year of birth and sex, in the first year of a run in which they're 62 or
older, and keep their group. The study's sizes cut the ranking into groups.
Everybody else is in the category ``none`` and dies at the average for their
age and sex.

Who is ranked: people who are fully insured at 62, had no disability benefit
up to the end of the year they turn 62, were born in 1917 or later, and for
whom the run's benefit calculation gives AIME as if they claimed at 62. They
have a group before they claim, too. Whoever the data mark as one of two
kinds of people is left out: those with a pension of their own from work that
Social Security didn't cover, and those under a totalization agreement. Their
covered earnings don't show their whole career.

The caller passes one table with a row for each person and these columns:

==============  ============================================================
``person_id``   whole number, unique
``birth_year``  year of birth
``sex``         ``female`` or ``male``
``aime``        AIME as if claimed at 62; missing where it isn't known
``insured``     fully insured at 62: true, false or missing
``disability``  had a disability benefit by the end of the year they turn
                62: true, false or missing
``weight``      weight in this year
``alive``       alive at the start of the year
==============  ============================================================

Two marks may stand beside them, ``uncovered_pension`` and ``totalization``:
true, false or missing. The first is for a pension of the kind that the
windfall elimination provision counted, in every year: its repeal in 2025
changed the benefit, not what covered earnings can show. Only a mark that is
true sends somebody to ``none``. Everything here is a fact as of age 62, so it
doesn't change from year to year.

Age is ``year - 1 - birth_year``, as in the engine, and people turn 62 in
``birth_year + 62``. Call :func:`rank_people` once for every year of the run,
in order, and hand it the result for the year before.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

import numpy as np
import pandas as pd

from .earnings_ratios import FIRST_AGE, NONE
from .specification import SEXES

__all__ = [
    "FIRST_BIRTH_YEAR",
    "IN_A_GROUP",
    "MINIMUM_PEOPLE",
    "REASONS",
    "EarningsGroups",
    "RankedList",
    "coverage",
    "earnings_categories",
    "rank_people",
    "statements",
]

#: The AIME formula is for people who turn 62 after 1978.
FIRST_BIRTH_YEAR = 1917
#: With fewer people in a list, the nearest birth years join it.
MINIMUM_PEOPLE = 50
#: A place this close to a cut stands on it and belongs to the higher group.
#: Without it, rounding decides, and two right programs can differ.
_ON_A_CUT = 1e-9
#: The law indexes earnings to the average wage of the year of turning 60.
_INDEXING_AGE = 60

#: Why somebody of 62 or more is in ``none``. Whoever has several reasons
#: counts under the first; ``unknown`` (the birth year, AIME, whether they
#: were insured or had a disability benefit) applies only where no other does.
REASONS = (
    "not insured at 62",
    "disability benefit by 62",
    "born before 1917",
    "pension from uncovered work",
    "totalization agreement",
    "unknown",
)
IN_A_GROUP = "in a group"
_MARKS = ("uncovered_pension", "totalization")
_REQUIRED = (
    "person_id",
    "birth_year",
    "sex",
    "aime",
    "insured",
    "disability",
    "weight",
    "alive",
)
_ASSIGNED = ("birth_year", "sex", "group", "reason", "year", "weight")


@dataclass(frozen=True)
class RankedList:
    """One ranking, kept so that people who join later can be placed in it.

    ``person_id``, ``earnings`` and ``weight`` run from the lowest place to
    the highest. ``indexed`` says that other birth years joined the list, so
    that ``earnings`` is AIME over the average wage of the year in which each
    person turned 60.
    """

    birth_year: int
    sex: str
    year: int
    indexed: bool
    person_id: np.ndarray
    earnings: np.ndarray
    weight: np.ndarray

    def places(self) -> np.ndarray:
        """Each member's place: weight below plus half their own, over all."""
        return (np.cumsum(self.weight) - self.weight / 2) / self._total()

    def place_of(self, earnings: float, person_id: int) -> float:
        """The place that somebody outside the list would have had in it."""
        below = (self.earnings < earnings) | (
            (self.earnings == earnings) & (self.person_id < person_id)
        )
        return float(self.weight[below].sum() / self._total())

    def _total(self) -> float:
        return float(self.weight.sum())


@dataclass(frozen=True)
class EarningsGroups:
    """Everybody's category so far, and the lists that it came from.

    ``assigned`` is indexed by person number and has a row for everybody who
    has been 62 or older in the run: ``group``, ``reason`` (empty for people
    in a group), and the ``year`` and ``weight`` of the ranking. ``lists`` is
    keyed by year of birth and sex.
    """

    year: int
    assigned: pd.DataFrame
    lists: Mapping[tuple[int, str], RankedList]


def rank_people(
    people: pd.DataFrame,
    year: int,
    *,
    sizes: pd.DataFrame,
    wages: Mapping[int, float],
    before: EarningsGroups | None = None,
) -> EarningsGroups:
    """Give everybody who is 62 or older for the first time their category.

    ``sizes`` comes from
    :func:`~populace_dynamics.mortality_ses.earnings_ratios.sorting_sizes`,
    ``wages`` is the national average wage by year, and ``before`` is the
    result for the year before, or ``None`` in the first year of the run.
    Whoever has a category keeps it.
    """
    if before is None:
        before = EarningsGroups(year, _no_one(), {})
    elif year <= before.year:
        raise ValueError("rank each year of the run once, in order")
    table = _checked(people)
    printed = _printed_sizes(sizes)
    known = before.assigned.reindex(table["person_id"])
    seen = known["group"].notna().to_numpy()
    _refuse_other_people(table, known, seen)

    old_enough = (year - 1 - table["birth_year"] >= FIRST_AGE).to_numpy()
    present = table["alive"].to_numpy() & old_enough
    new = present & ~seen
    ranks = table["reason"].eq("").to_numpy()
    in_none = known["group"].eq(NONE).to_numpy()
    # Everybody alive who can stand in a list, with or without a group.
    listed = table.loc[present & ranks & ~in_none]
    lists = dict(before.lists)
    group = pd.Series(NONE, index=table.index, dtype=object)
    for key, members in table.loc[new & ranks].groupby(["birth_year", "sex"]):
        birth_year, sex = int(key[0]), str(key[1])
        cuts = _cuts(printed[sex], birth_year)
        if (birth_year, sex) in lists:
            # Their birth year was ranked before they joined the model.
            ranked = lists[birth_year, sex]
            earnings = _earnings(members, ranked.indexed, wages)
            place = [
                ranked.place_of(value, person)
                for value, person in zip(
                    earnings, members["person_id"], strict=True
                )
            ]
            group[members.index] = _group_names(np.array(place), cuts)
        else:
            ranked = _ranked_list(listed, birth_year, sex, year, wages)
            lists[birth_year, sex] = ranked
            names = pd.Series(
                _group_names(ranked.places(), cuts), index=ranked.person_id
            )
            group[members.index] = names.loc[members["person_id"]].to_numpy()
    added = table.loc[new].assign(group=group[new], year=year)
    added = added.set_index("person_id")[list(_ASSIGNED)]
    added = added.astype(_no_one().dtypes.to_dict())
    assigned = pd.concat([before.assigned, added]).sort_index()
    return EarningsGroups(year, assigned, MappingProxyType(lists))


def _no_one() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "birth_year": pd.Series(dtype="int64"),
            "sex": pd.Series(dtype=object),
            "group": pd.Series(dtype=object),
            "reason": pd.Series(dtype=object),
            "year": pd.Series(dtype="int64"),
            "weight": pd.Series(dtype="float64"),
        },
        index=pd.Index([], dtype="int64", name="person_id"),
    )


# -- Reading the caller's table --------------------------------------------


def _checked(people: pd.DataFrame) -> pd.DataFrame:
    """The table with plain types and the reason why somebody isn't ranked."""
    missing = set(_REQUIRED) - set(people.columns)
    if missing:
        raise ValueError(f"the people table lacks {sorted(missing)}")
    number = _numbers(people["person_id"], "person_id")
    if np.isnan(number).any() or (number != np.floor(number)).any():
        raise ValueError("person_id must be a whole number")
    birth_year = _numbers(people["birth_year"], "birth_year")
    if (birth_year != np.floor(birth_year))[~np.isnan(birth_year)].any():
        raise ValueError("birth_year must be a whole year")
    weight = _numbers(people["weight"], "weight")
    if not (weight >= 0).all():
        raise ValueError("weights must be finite and at least 0")
    aime = _numbers(people["aime"], "aime")
    if (aime < 0).any():
        raise ValueError("AIME can't be negative")
    if not people["sex"].isin(SEXES).all():
        raise ValueError(f"sex must be one of {SEXES}")
    alive, alive_known = _yes_or_no(people["alive"], "alive")
    if not alive_known.all():
        raise ValueError("alive can't be missing")
    table = pd.DataFrame(
        {
            "person_id": people["person_id"].to_numpy().astype("int64"),
            "birth_year": birth_year,
            "sex": people["sex"].astype(str).to_numpy(dtype=object),
            "aime": aime,
            "weight": weight,
            "alive": alive,
        }
    )
    if table["person_id"].duplicated().any():
        raise ValueError("a person stands twice in the people table")
    insured, insured_known = _yes_or_no(people["insured"], "insured")
    disabled, disabled_known = _yes_or_no(people["disability"], "disability")
    known = ~np.isnan(aime) & ~np.isnan(birth_year)
    known &= insured_known & disabled_known
    # Data that don't mark somebody say nothing against ranking them.
    marked = [
        (
            _yes_or_no(people[name], name)[0]
            if name in people
            else np.zeros(len(table), dtype=bool)
        )
        for name in _MARKS
    ]
    table["reason"] = np.select(
        [
            insured_known & ~insured,
            disabled,
            birth_year < FIRST_BIRTH_YEAR,
            *marked,
            ~known,
        ],
        REASONS,
        default="",
    ).astype(object)
    return table


def _numbers(column: pd.Series, name: str) -> np.ndarray:
    try:
        values = column.to_numpy(dtype="float64", na_value=np.nan)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{name} must be a number") from error
    if np.isinf(values).any():
        raise ValueError(f"{name} must be finite")
    return values


def _yes_or_no(column: pd.Series, name: str) -> tuple[np.ndarray, np.ndarray]:
    """Whether each value is true, and whether it's there at all."""
    there = column.notna().to_numpy()
    if not column[there].isin([True, False]).all():
        raise ValueError(f"{name} must be true, false or missing")
    return column.eq(True).fillna(False).to_numpy(dtype=bool), there


def _refuse_other_people(
    table: pd.DataFrame, known: pd.DataFrame, seen: np.ndarray
) -> None:
    """A person number must mean the same person throughout the run."""
    for name in ("birth_year", "sex"):
        now, then = table[name].to_numpy()[seen], known[name].to_numpy()[seen]
        if (now != then).any():
            raise ValueError(f"{name} of somebody already sorted has changed")


# -- Ranking ---------------------------------------------------------------


def _earnings(
    people: pd.DataFrame, indexed: bool, wages: Mapping[int, float]
) -> np.ndarray:
    """What people are ranked by: AIME, over the average wage if indexed."""
    earnings = people["aime"].to_numpy(dtype="float64")
    if not indexed:
        return earnings
    years = people["birth_year"].astype("int64") + _INDEXING_AGE
    missing = sorted(set(years) - set(wages))
    if missing:
        raise ValueError(f"no national average wage for {missing}")
    return earnings / years.map(wages).to_numpy(dtype="float64")


def _ranked_list(
    listed: pd.DataFrame,
    birth_year: int,
    sex: str,
    year: int,
    wages: Mapping[int, float],
) -> RankedList:
    """Rank one birth year and sex, with its neighbors if it's small.

    Below 50 people, the nearest whole birth years of that sex that are
    already 62 join one after the other, the earlier of two equally near
    first, until there are 50 or nobody is left.
    """
    same_sex = listed.loc[listed["sex"].eq(sex)]
    born = same_sex["birth_year"].astype("int64")
    counts = born.value_counts()
    joined, people = [birth_year], int(counts[birth_year])
    for other in sorted(counts.index, key=lambda b: (abs(b - birth_year), b)):
        if people >= MINIMUM_PEOPLE:
            break
        if other != birth_year:
            joined.append(int(other))
            people += int(counts[other])
    members = same_sex.loc[born.isin(joined)]
    indexed = len(joined) > 1
    earnings = _earnings(members, indexed, wages)
    person_id = members["person_id"].to_numpy()
    order = np.lexsort((person_id, earnings))
    weight = members["weight"].to_numpy()[order]
    if not weight.sum() > 0:
        raise ValueError(
            f"nobody ranked with {sex}, born {birth_year}, has a weight"
        )
    return RankedList(
        birth_year,
        sex,
        year,
        indexed,
        person_id[order],
        earnings[order],
        weight,
    )


def _printed_sizes(sizes: pd.DataFrame) -> dict[str, dict[int, np.ndarray]]:
    """The study's sizes by sex and printed year, from the lowest group up."""
    out: dict[str, dict[int, np.ndarray]] = {sex: {} for sex in SEXES}
    for (sex, year), rows in sizes.groupby(["sex", "year"]):
        by_group = rows.set_index(rows["group"].astype(int))["size"]
        by_group = by_group.sort_index()
        if list(by_group.index) != list(range(1, len(by_group) + 1)):
            raise ValueError("sizes must cover groups 1, 2 and so on")
        values = by_group.to_numpy(dtype="float64")
        if not (values >= 0).all() or not 0 < values.sum() < np.inf:
            raise ValueError("sizes must be at least 0 and add to more")
        out[str(sex)][int(year)] = values
    if not all(out[sex] for sex in SEXES):
        raise ValueError("both sexes need sizes")
    return out


def _cuts(printed: Mapping[int, np.ndarray], birth_year: int) -> np.ndarray:
    """Where the groups of a birth year end, as places from 0 to 1.

    They come from the printed year nearest to the year in which these people
    turned 62, the earlier of two equally near. Several years printed
    together count from their first.
    """
    turned = birth_year + FIRST_AGE
    nearest = min(printed, key=lambda year: (abs(year - turned), year))
    sizes = printed[nearest]
    return np.cumsum(sizes)[:-1] / sizes.sum()


def _group_names(places: np.ndarray, cuts: np.ndarray) -> np.ndarray:
    """The group at each place; one on a cut belongs to the higher group."""
    index = np.searchsorted(cuts - _ON_A_CUT, places, side="right")
    return (index + 1).astype(str).astype(object)


# -- What a run and its results need ---------------------------------------


def earnings_categories(
    people: pd.DataFrame, groups: EarningsGroups
) -> pd.Series:
    """Everybody's category in ``groups.year``, on the index of ``people``.

    ``people`` needs ``person_id`` and ``birth_year``. People under 62, and
    those whose year of birth isn't known, are in ``none``. The category of
    somebody of 62 or more who was never sorted stays missing, and the engine
    then stops.
    """
    category = groups.assigned["group"].reindex(people["person_id"])
    birth_year = _numbers(people["birth_year"], "birth_year")
    sorted_by_now = groups.year - 1 - birth_year >= FIRST_AGE
    return pd.Series(
        np.where(sorted_by_now, category.to_numpy(dtype=object), NONE),
        index=people.index,
        dtype=object,
        name="earnings_group",
    )


def coverage(people: pd.DataFrame, groups: EarningsGroups) -> pd.DataFrame:
    """How many living people of 62 or more have a group, and who has none.

    One row for people in a group and one for each of :data:`REASONS`, with
    the number of people and their weight in this year. People whose year of
    birth isn't known count as unknown.
    """
    table = _checked(people)
    age = groups.year - 1 - table["birth_year"]
    table = table.loc[table["alive"] & ~(age < FIRST_AGE)]
    reason = groups.assigned["reason"].reindex(table["person_id"])
    reason = reason.where(
        table["birth_year"].notna().to_numpy(), "unknown"
    ).replace("", IN_A_GROUP)
    if reason.isna().any():
        raise ValueError("somebody of 62 or more was never sorted")
    rows = table["weight"].groupby(reason.to_numpy()).agg(["size", "sum"])
    rows = rows.reindex([IN_A_GROUP, *REASONS], fill_value=0)
    rows.columns = ["people", "weight"]
    return rows.rename_axis("standing").astype(
        {"people": "int64", "weight": "float64"}
    )


def statements(
    counts: pd.DataFrame,
    *,
    sexes_ranked_together: bool,
    sizes_by_sex: bool,
) -> tuple[str, ...]:
    """The sentences that every result of the run has to carry.

    ``counts`` comes from :func:`coverage`. The other two say what the study
    does: whether it ranks women and men in one list, and whether it prints
    sizes for each sex.
    """
    none = counts.loc[list(REASONS)]
    total = counts["weight"].sum()
    share = none["weight"].sum() / total * 100 if total > 0 else 0.0
    why = ", ".join(
        f"{int(row.people)} {reason}"
        for reason, row in none.iterrows()
        if row.people
    )
    out = [
        f"{int(none['people'].sum())} of {int(counts['people'].sum())} "
        f"people of 62 and over are in the category none, {share:.1f} "
        f"percent by weight{': ' + why if why else ''}."
    ]
    if sexes_ranked_together and not sizes_by_sex:
        out.append(
            "The study ranks women and men together and prints no sizes by "
            "sex. We rank each sex by itself, so our groups differ from the "
            "study's."
        )
    return tuple(out)
