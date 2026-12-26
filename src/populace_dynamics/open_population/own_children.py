"""Count each woman's own children at home in one survey year.

Implement the ``own_children_in_household`` method of
docs/design/open_population.md §3.1 (OP2) and §5.4. Live fertility
(live_fertility.py) draws births by a woman's number of earlier births and
stops without it. The relationship item ties a child only to the reference
person, and that person to her or his own parents. So a woman gets either
the number of her children at home or a named reason why it stays unknown.

A child here is anybody whose start age is 0 or more, and a woman can be
the mother of somebody at least FERTILITY_AGE_LO years younger. The gap
has no upper limit. A woman past the birth ages can still be the mother
and so settle whose child it is.

Pass a whole survey year, before anybody is dropped, with the start ages
that build the roster, by position. An immigrant's child born here is hers
too. The count is of children at home, never of children ever born: ``gaps``
names what it misses and in which direction, without sizes. The rule names
the last age up to which it stands for all births so far. Above that age a
woman's children may have left home, so her number is unknown.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType

import numpy as np
import pandas as pd

from populace_dynamics.models.family_transitions.components.fertility import (
    FERTILITY_AGE_HI,
    FERTILITY_AGE_LO,
)
from populace_dynamics.open_population.acs_bridge import (
    InvalidHousehold,
    LinkStatus,
    _columns,
    _integers,
    _key,
    _vector,
    _vocabulary,
    household_links,
)
from populace_dynamics.open_population.conventions import ConventionSource
from populace_dynamics.open_population.errors import OpenPopulationError
from populace_dynamics.open_population.live_fertility import ParitySeed

__all__ = [
    "OWN_CHILDREN_GAPS",
    "CoupleChildren",
    "InvalidOwnChildrenInput",
    "InvalidOwnChildrenRule",
    "OwnChildren",
    "OwnChildrenGap",
    "OwnChildrenRule",
    "count_own_children",
    "coverage",
    "own_children_seed",
]

_PERSON_COLUMNS = (
    "household",
    "person_number",
    "sex",
    "person_weight",
    "relationship",
    "marital_status",
)
#: Every status a woman can have, in the order of the coverage table.
_WOMENS_STATUSES = (
    "not_yet_born",
    "past_birth_ages",
    "under_birth_ages",
    "group_quarters",
    "two_possible_mothers",
    "possible_child",
    "children_may_have_left",
    "counted",
)
_WITH_COUNT = ("under_birth_ages", "counted")
_AGE_GROUPS = (
    "unborn",
    "under_15",
    *(f"{age}_{age + 4}" for age in range(15, 50, 5)),
    "50_and_over",
)
_AGE_GROUP_STARTS = (0, *range(15, 51, 5))


class InvalidOwnChildrenRule(OpenPopulationError):
    """Reject a rule without a couple convention, a last age or a source."""

    code = "INVALID_OWN_CHILDREN_RULE"


class InvalidOwnChildrenInput(OpenPopulationError):
    """Reject people, start ages or IDs that can't be counted."""

    code = "INVALID_OWN_CHILDREN_INPUT"


class CoupleChildren(str, Enum):
    """Say whose child it is if only a parent's wife or partner can be it."""

    #: Leave her count unknown.
    RECORDED_PARENT_ONLY = "recorded_parent_only"
    #: Give her the child.
    WOMAN_OF_THE_COUPLE = "woman_of_the_couple"


@dataclass(frozen=True, slots=True)
class OwnChildrenRule:
    """Record the convention for couples, the last age and their source.

    ``counts_to`` is the last age, from 15 to 49, up to which a woman's
    children at home stand for all her births so far.
    """

    couples: CoupleChildren
    source: ConventionSource
    counts_to: int

    def __post_init__(self) -> None:
        if type(self.couples) is not CoupleChildren:
            raise InvalidOwnChildrenRule("supply a CoupleChildren")
        if type(self.source) is not ConventionSource:
            raise InvalidOwnChildrenRule("supply a ConventionSource")
        if type(self.counts_to) is not int or not (
            FERTILITY_AGE_LO <= self.counts_to <= FERTILITY_AGE_HI
        ):
            raise InvalidOwnChildrenRule(
                f"counts_to is a whole number from {FERTILITY_AGE_LO} to "
                f"{FERTILITY_AGE_HI}"
            )


@dataclass(frozen=True, slots=True)
class OwnChildrenGap:
    """One way the count differs from births, and in which direction."""

    direction: str
    sentence: str


OWN_CHILDREN_GAPS: Mapping[str, OwnChildrenGap] = MappingProxyType(
    {
        "left_home": OwnChildrenGap(
            "too_low", "Children who have moved out aren't counted."
        ),
        "died": OwnChildrenGap(
            "too_low", "Children who have died aren't counted."
        ),
        "lives_elsewhere": OwnChildrenGap(
            "too_low",
            "Young children who live in another household aren't counted.",
        ),
        "birth_before_15": OwnChildrenGap(
            "too_low",
            "A child less than 15 years younger than the woman isn't "
            "counted, even if she gave birth to it.",
        ),
        "step_or_adopted": OwnChildrenGap(
            "too_high",
            "A stepchild or adopted child at least 15 years younger counts "
            "as a birth, because the survey records it as a child.",
        ),
        "couple_rule": OwnChildrenGap(
            "either",
            "If only a parent's wife or partner can be the mother, the rule "
            "for couples decides whether the child is hers.",
        ),
    }
)


@dataclass(frozen=True)
class OwnChildren:
    """One row per person in the survey's order, with the rule used."""

    people: pd.DataFrame
    rule: OwnChildrenRule
    gaps: Mapping[str, OwnChildrenGap] = OWN_CHILDREN_GAPS


def _sexes(column) -> np.ndarray:
    # Compare the original text. A fixed-width NumPy string would drop a NUL
    # at the end, and "female\0" would pass and then count as a man.
    return (
        _vocabulary(column, ("female", "male"), InvalidOwnChildrenInput)
        == "female"
    )


def _weights(column) -> np.ndarray:
    values = _vector(column, InvalidOwnChildrenInput)
    kind = pd.api.types.infer_dtype(values, skipna=False)
    if len(values) and kind not in (
        "integer",
        "floating",
        "mixed-integer-float",
    ):
        raise InvalidOwnChildrenInput("weights must be numbers")
    weights = values.astype(np.float64)
    if not np.isfinite(weights).all() or (weights < 0).any():
        raise InvalidOwnChildrenInput("weights must be finite and not below 0")
    return weights


def _start_ages(start_ages, size: int) -> np.ndarray:
    values = _integers(
        _vector(start_ages, InvalidOwnChildrenInput), InvalidOwnChildrenInput
    )
    if len(values) != size:
        raise InvalidOwnChildrenInput("supply one start age per person")
    if (values < -1).any() or (values > np.iinfo(np.int64).max).any():
        raise InvalidOwnChildrenInput("start ages run from -1 up")
    return values.astype(np.int64)


def _positions(column: pd.Series) -> np.ndarray:
    """Read a link as a position, with -1 for none."""
    return column.to_numpy(dtype=np.int64, na_value=-1)


def _follow(rows: np.ndarray, at: np.ndarray) -> np.ndarray:
    """``rows[at]``, where a link that's missing leads nowhere."""
    if not len(rows):
        return at
    return np.where(at >= 0, rows[at], -1)


def _ties(
    parents: tuple[np.ndarray, ...], couples: tuple[np.ndarray, ...]
) -> pd.DataFrame:
    """Every person with a linked parent, or that parent's linked partner."""
    everybody = np.arange(len(parents[0]))
    blocks = []
    for parent in parents:
        for adult, recorded in (
            (parent, True),
            *((_follow(couple, parent), False) for couple in couples),
        ):
            tied = adult >= 0
            blocks.append(
                pd.DataFrame(
                    {
                        "child": everybody[tied],
                        "adult": adult[tied],
                        "recorded": recorded,
                    }
                )
            )
    # Somebody tied in two ways counts once, as the recorded parent if so.
    return (
        pd.concat(blocks, ignore_index=True)
        .sort_values("recorded", ascending=False, kind="stable")
        .drop_duplicates(["child", "adult"], ignore_index=True)
    )


def _unclear_couples(
    single: pd.DataFrame,
    home: np.ndarray,
    role: np.ndarray,
    female: np.ndarray,
    links: pd.DataFrame,
    age: np.ndarray,
) -> pd.DataFrame:
    """Women recorded as a mother's spouse or partner by an unclear link."""
    blocks = []
    for name in ("spouse", "unmarried_partner"):
        status = links[
            "spouse_link" if name == "spouse" else "partner_link"
        ].to_numpy()
        unclear = status == LinkStatus.UNKNOWN.value
        # Only the reference person has recorded spouses and partners.
        mothers = single[
            unclear[single["adult"]]
            & (role[single["adult"]] == "reference_person")
        ]
        women = np.flatnonzero((role == name) & female & unclear)
        blocks.append(
            pd.DataFrame(
                {
                    "child": mothers["child"],
                    "adult": mothers["adult"],
                    "home": home[mothers["child"]],
                }
            ).merge(pd.DataFrame({"home": home[women], "other": women}))
        )
    pairs = pd.concat(blocks, ignore_index=True)
    gap = age[pairs["other"]] - age[pairs["child"]]
    return pairs[gap >= FERTILITY_AGE_LO]


def _other_women(
    open_children: np.ndarray,
    home: np.ndarray,
    women: np.ndarray,
    age: np.ndarray,
    parents: tuple[np.ndarray, ...],
    couples: tuple[np.ndarray, ...],
) -> np.ndarray:
    """Women who may be the mother of a child that nobody settles."""
    pairs = pd.DataFrame(
        {"home": home[open_children], "child": open_children}
    ).merge(pd.DataFrame({"home": home[women], "woman": women}))
    child = pairs["child"].to_numpy()
    woman = pairs["woman"].to_numpy()
    possible = age[woman] - age[child] >= FERTILITY_AGE_LO
    for couple in couples:
        # Her own spouse or partner, or her child's.
        mate = _follow(couple, child)
        possible &= mate != woman
        for parent in parents:
            possible &= _follow(parent, mate) != woman
    for parent in parents:
        above = _follow(parent, child)
        for other in parents:
            # Her child's child, or somebody who shares a parent with her.
            possible &= _follow(other, above) != woman
            possible &= (above < 0) | (_follow(other, woman) != above)
    return woman[possible]


def _tally(rows, size: int) -> np.ndarray:
    return np.bincount(np.asarray(rows, dtype=np.int64), minlength=size)


def count_own_children(
    persons: pd.DataFrame, start_ages, rule: OwnChildrenRule
) -> OwnChildren:
    """Count each woman's own children at home, or say why it's unknown.

    ``persons`` is a whole survey year and ``start_ages`` each row's age
    from ``attained_ages``, by position, with -1 for not yet born.
    """
    if type(rule) is not OwnChildrenRule:
        raise InvalidOwnChildrenRule("supply an OwnChildrenRule")
    _columns(persons, _PERSON_COLUMNS, InvalidOwnChildrenInput)
    female = _sexes(persons["sex"])
    weight = _weights(persons["person_weight"])
    age = _start_ages(start_ages, len(persons))
    links = household_links(persons)

    size = len(persons)
    home, _ = pd.factorize(_keys(persons)[0])
    role = _vector(persons["relationship"], InvalidOwnChildrenInput)
    in_household = (links["stratum"] == "household").to_numpy()
    parents = (
        _positions(links["parent_row"]),
        _positions(links["second_parent_row"]),
    )
    couples = (
        _positions(links["spouse_row"]),
        _positions(links["partner_row"]),
    )

    ties = _ties(parents, couples)
    child, adult = ties["child"].to_numpy(), ties["adult"].to_numpy()
    born = age[child] >= 0
    near = born & (age[adult] - age[child] < FERTILITY_AGE_LO)
    unborn_ties = _tally(adult[~born], size)
    close_ties = _tally(adult[near], size)

    mothers = ties[born & ~near & female[adult]]
    candidates = _tally(mothers["child"], size)
    alone = candidates[mothers["child"]] == 1
    two = np.zeros(size, dtype=bool)
    two[mothers["adult"][~alone]] = True

    recorded = mothers["recorded"].to_numpy()
    single = mothers[alone & recorded]
    unclear = _unclear_couples(single, home, role, female, links, age)
    two[unclear["adult"]] = True
    two[unclear["other"]] = True
    # A mother with an unclear couple is unknown whatever her tally says.
    own = _tally(single["adult"], size)

    in_couple = mothers[alone & ~recorded]
    possible = np.zeros(size, dtype=bool)
    settled = candidates > 0
    if rule.couples is CoupleChildren.WOMAN_OF_THE_COUPLE:
        own += _tally(in_couple["adult"], size)
    else:
        possible[in_couple["adult"]] = True
        settled[in_couple["child"]] = False

    # The item lists the children of the reference person and of a linked
    # spouse, so an unsettled child can't be theirs.
    exempt = (role == "reference_person") | (
        (role == "spouse") & (couples[0] >= 0)
    )
    absent = links["parent_link"] == LinkStatus.NOT_IN_HOUSEHOLD.value
    possible[
        _other_women(
            np.flatnonzero(
                in_household & (age >= 0) & ~settled & ~absent.to_numpy()
            ),
            home,
            np.flatnonzero(
                in_household & female & ~exempt & (age >= FERTILITY_AGE_LO)
            ),
            age,
            parents,
            couples,
        )
    ] = True

    status = np.select(
        [
            ~female,
            age < 0,
            age > FERTILITY_AGE_HI,
            age < FERTILITY_AGE_LO,
            ~in_household,
            two,
            possible,
            age > rule.counts_to,
        ],
        [
            "male",
            "not_yet_born",
            "past_birth_ages",
            "under_birth_ages",
            "group_quarters",
            "two_possible_mothers",
            "possible_child",
            "children_may_have_left",
        ],
        default="counted",
    ).astype(object)
    own[status == "under_birth_ages"] = 0
    return OwnChildren(
        people=pd.DataFrame(
            {
                "household": persons["household"].array,
                "person_number": persons["person_number"].array,
                "person_weight": weight,
                "start_age": age,
                "status": status,
                "own_children": pd.arrays.IntegerArray(
                    own.astype(np.int64), ~np.isin(status, _WITH_COUNT)
                ),
                "ties_not_yet_born": pd.arrays.IntegerArray(
                    unborn_ties.astype(np.int64), ~female
                ),
                "ties_too_close": pd.arrays.IntegerArray(
                    close_ties.astype(np.int64), ~female
                ),
            }
        ),
        rule=rule,
    )


def _checked(counts: OwnChildren) -> pd.DataFrame:
    if type(counts) is not OwnChildren:
        raise InvalidOwnChildrenInput("supply the result of the count")
    return counts.people


def coverage(counts: OwnChildren) -> pd.DataFrame:
    """Women, weight and weighted children by status and age group.

    ``weighted_children`` is missing for a status that gives no count. The
    sums of weights don't depend on the order of the rows.
    """
    people = _checked(counts)
    women = people[people["status"] != "male"]
    group = np.searchsorted(
        _AGE_GROUP_STARTS, women["start_age"].to_numpy(), side="right"
    )
    weight = women["person_weight"]
    children = women["own_children"].fillna(0).astype(np.float64)
    cells = pd.DataFrame(
        {
            "status": women["status"],
            "age_group": np.array(_AGE_GROUPS, dtype=object)[group],
            "women": 1,
            "weight": weight,
            "weighted_children": weight * children,
        }
    )
    table = (
        cells.groupby(["status", "age_group"])
        .agg(
            {
                "women": "sum",
                "weight": math.fsum,
                "weighted_children": math.fsum,
            }
        )
        .reindex(
            pd.MultiIndex.from_product(
                [_WOMENS_STATUSES, _AGE_GROUPS],
                names=["status", "age_group"],
            ),
            fill_value=0,
        )
        .reset_index()
    )
    unknown = ~table["status"].isin(_WITH_COUNT)
    table["weighted_children"] = (
        table["weighted_children"].astype("Float64").mask(unknown)
    )
    return table


def _keys(frame: pd.DataFrame) -> list[np.ndarray]:
    """Read household and person number by the survey's own check.

    Pandas would find household 1 for the key ``True``. Some versions also
    take "B" and "B" with a NUL at the end for one household, so no key may
    hold a NUL.
    """
    keys = []
    for name in ("household", "person_number"):
        try:
            key = _key(frame[name])
        except InvalidHousehold as error:
            raise InvalidOwnChildrenInput(
                f"every {name} must be a whole number, or every one text "
                "that isn't blank"
            ) from error
        if key.dtype == object and any("\0" in cell for cell in key):
            raise InvalidOwnChildrenInput(f"a {name} holds a NUL character")
        keys.append(key)
    return keys


def _index(frame: pd.DataFrame) -> pd.MultiIndex:
    """Index people by household and number, each person once."""
    index = pd.MultiIndex.from_arrays(_keys(frame))
    if index.has_duplicates:
        raise InvalidOwnChildrenInput("a person appears twice")
    return index


def own_children_seed(
    counts: OwnChildren, person_ids: pd.DataFrame
) -> ParitySeed:
    """Give the counts to the roster's people, for live fertility.

    ``person_ids`` ties ``household`` and ``person_number`` to a
    ``person_id``, in any order. The two keys follow the survey's rules:
    whole numbers stored as integers, or text. People without an ID or a
    count are left out, so live fertility stops for a woman whose count is
    unknown. Store IDs with missing values as pandas' nullable ``Int64``.
    """
    people = _checked(counts)
    _columns(
        person_ids,
        ("household", "person_number", "person_id"),
        InvalidOwnChildrenInput,
    )
    rows = _index(people).get_indexer(_index(person_ids))
    if (rows < 0).any():
        raise InvalidOwnChildrenInput("somebody isn't among the people")
    ids = _vector(person_ids["person_id"], InvalidOwnChildrenInput)
    has_id = pd.notna(ids)
    ids = _integers(ids[has_id], InvalidOwnChildrenInput)
    if len(np.unique(ids)) != len(ids):
        raise InvalidOwnChildrenInput("a person ID appears twice")
    own = people["own_children"].iloc[rows[has_id]]
    known = own.notna().to_numpy()
    return ParitySeed(
        parity=dict(
            zip(
                ids[known].tolist(),
                own[known].astype(np.int64).tolist(),
                strict=True,
            )
        ),
        method="own_children_in_household",
        source=counts.rule.source,
    )
