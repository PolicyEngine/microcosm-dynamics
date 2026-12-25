"""Give married members whose spouse isn't in the cohort one who can die.

``adapters.widowhood_marital_step`` widows a member only when another
member dies. A member whose spouse is outside the cohort, or has no
number, would stay married for life. :func:`find_outside_spouses` finds
these members and gives each of them a spouse's sex and birth year, or says
why not. :func:`outside_spouse_step` wraps a marital step, draws the
spouses' deaths, and widows their members. A run without it doesn't change.

A spouse has no row in the frame and no weight. Marriages, divorces and
benefits on the spouse's record aren't modelled here.

A death in year Y takes the chance at age Y - 1 less the birth year, as in
``cola_track_a.mortality``. Every draw has its own stream, by year and
member, so one spouse changes nobody else's draw.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Collection, Mapping, MutableMapping
from dataclasses import dataclass
from numbers import Integral, Real
from typing import Any, Literal

import numpy as np
import pandas as pd

from populace_dynamics.data.transitions import START_AGE
from populace_dynamics.engine.di_entitlement_rates import MAX_AGE
from populace_dynamics.engine.loop import (
    MaritalStep,
    MaritalStepResult,
    PeriodContext,
)
from populace_dynamics.engine.rng import ProjectionModule

__all__ = [
    "OutsideSpouseError",
    "OutsideSpouses",
    "find_outside_spouses",
    "outside_spouse_step",
]

#: The tag of these draws below the marital core's stream: "OUS".
_STREAM_TAG = 0x4F5553
_OTHER_SEX = {"female": "male", "male": "female"}
_MEMBER_COLUMNS = (
    "person_id",
    "sex",
    "birth_year",
    "marital_status",
    "spouse_person_id",
    "linked_spouse_birth_year",
)
#: Why a member gets no spouse, in the order in which they're tried.
_REFUSALS = (
    "named_by_member",
    "spouse_named_twice",
    "spouse_dead_at_opening",
    "spouse_birth_year_unknown",
    "spouse_age_out_of_range",
)

Code = Literal[
    "INPUT_MALFORMED",
    "CHANCE_MALFORMED",
    "LOG_OUT_OF_STEP",
    "MARRIAGE_CHANGED",
    "INNER_DRAWS_WIDOWHOOD",
    "NO_PERSON_STREAMS",
]
#: Gives the chance of death in a year for rows with ``sex`` and ``age``.
DeathProbabilities = Callable[[pd.DataFrame, int], Any]


class OutsideSpouseError(ValueError):
    """An input or a step that the outside spouses can't work with."""

    def __init__(self, code: Code, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


@dataclass(frozen=True)
class OutsideSpouses:
    """The spouses outside the cohort at the end of ``opening_year``.

    ``table`` has a row for each married member whose spouse isn't a
    member. Where ``refusal`` is missing, the spouse can die; the other
    members stay married. ``account`` counts every member. It also says how
    many numbers ``known_dead`` held and, among the spouses who can die, how
    many got the other sex (``sex_assumed``) or a birth year from the gap
    (``birth_year_by_gap``).
    """

    opening_year: int
    table: pd.DataFrame
    account: dict[str, Any]


def _whole(value: object, what: str) -> int:
    """Read a whole number, or raise."""
    if isinstance(value, Integral) and not isinstance(value, bool):
        return int(value)
    if isinstance(value, Real) and float(value).is_integer():
        return int(value)
    raise OutsideSpouseError(
        "INPUT_MALFORMED", f"{what} must be a whole number, not {value!r}"
    )


def _whole_or_none(value: object, what: str) -> int | None:
    if value is None or value is pd.NA or value != value:
        return None
    return _whole(value, what)


def _read_members(members: pd.DataFrame) -> dict[int, dict[str, Any]]:
    """Check the members and return them by number, in order."""
    if not isinstance(members, pd.DataFrame):
        raise OutsideSpouseError("INPUT_MALFORMED", "members must be a frame")
    missing = [name for name in _MEMBER_COLUMNS if name not in members]
    if missing:
        raise OutsideSpouseError(
            "INPUT_MALFORMED", f"members lack the columns {missing}"
        )
    read = {}
    for person, sex, birth, status, spouse, spouse_birth in zip(
        *(members[name] for name in _MEMBER_COLUMNS), strict=True
    ):
        person = _whole(person, "person_id")
        if person in read:
            raise OutsideSpouseError(
                "INPUT_MALFORMED", f"member {person} has two rows"
            )
        if not isinstance(sex, str) or sex not in _OTHER_SEX:
            raise OutsideSpouseError(
                "INPUT_MALFORMED",
                f"member {person} must be female or male, not {sex!r}",
            )
        if not isinstance(status, str) or not status:
            raise OutsideSpouseError(
                "INPUT_MALFORMED", f"member {person} has no marital status"
            )
        spouse = _whole_or_none(spouse, "spouse_person_id")
        if status == "married" and spouse == person:
            raise OutsideSpouseError(
                "INPUT_MALFORMED", f"member {person} is their own spouse"
            )
        read[person] = {
            "sex": sex,
            "birth_year": _whole(birth, "birth_year"),
            "status": status,
            "spouse": spouse,
            "spouse_birth_year": _whole_or_none(
                spouse_birth, "linked_spouse_birth_year"
            ),
        }
    return dict(sorted(read.items()))


def _read_gap(gap: object) -> dict[str, int] | None:
    if gap is None:
        return None
    if not isinstance(gap, Mapping) or set(gap) != set(_OTHER_SEX):
        raise OutsideSpouseError(
            "INPUT_MALFORMED", "birth_year_gap needs both sexes and no more"
        )
    return {sex: _whole(gap[sex], "birth_year_gap") for sex in _OTHER_SEX}


def _read_known_sex(known: Mapping[int, str] | None) -> dict[int, str]:
    if known is None:
        return {}
    read = {_whole(key, "known_sex's key"): sex for key, sex in known.items()}
    if not all(
        isinstance(sex, str) and sex in _OTHER_SEX for sex in read.values()
    ):
        raise OutsideSpouseError(
            "INPUT_MALFORMED", "known_sex must hold female or male"
        )
    return read


def find_outside_spouses(
    members: pd.DataFrame,
    *,
    opening_year: int,
    known_dead: Collection[int],
    birth_year_gap: Mapping[str, int] | None = None,
    known_sex: Mapping[int, str] | None = None,
) -> OutsideSpouses:
    """Find the married members whose spouse isn't a member.

    ``members`` is ``TrackACohort.persons`` with ``marital_status_opening``
    renamed to ``marital_status``, and ``opening_year`` the cohort's
    ``start_year``. A spouse without a recorded birth year gets the
    member's own plus ``birth_year_gap[member's sex]`` years. A spouse
    whose number isn't in ``known_sex`` gets the other sex.

    ``known_dead`` holds the numbers of spouses who were dead by the end of
    the opening year, or is ``()`` if nobody knows of any. Later deaths don't
    belong there: they're drawn.

    A former and a present spouse can both name the same person, so a
    divorced member doesn't count as naming a spouse twice. Anybody else
    does: a widow who names him says that he's dead.
    """
    opening_year = _whole(opening_year, "opening_year")
    people = _read_members(members)
    gap = _read_gap(birth_year_gap)
    sexes = _read_known_sex(known_sex)
    dead = {_whole(person, "known_dead") for person in known_dead}

    by_status: dict[str, int] = {}
    named_by_married = set()
    times_named: dict[int, int] = {}
    for one in people.values():
        by_status[one["status"]] = by_status.get(one["status"], 0) + 1
        if one["spouse"] is not None and one["status"] != "divorced":
            times_named[one["spouse"]] = times_named.get(one["spouse"], 0) + 1
            if one["status"] == "married":
                named_by_married.add(one["spouse"])

    rostered = not_mutual = sex_assumed = birth_year_by_gap = 0
    refused = dict.fromkeys(_REFUSALS, 0)
    rows = []
    for person, one in people.items():
        if one["status"] != "married":
            continue
        spouse = one["spouse"]
        if spouse in people:
            rostered += 1
            not_mutual += people[spouse]["spouse"] != person
            continue
        sex, sex_source = _OTHER_SEX[one["sex"]], "assumed_other"
        if spouse in sexes:
            sex, sex_source = sexes[spouse], "recorded"
        birth, birth_source = one["spouse_birth_year"], "recorded"
        if birth is None and gap is not None:
            birth, birth_source = one["birth_year"] + gap[one["sex"]], "gap"
        if person in named_by_married:
            refusal = "named_by_member"
        elif spouse is not None and times_named[spouse] > 1:
            refusal = "spouse_named_twice"
        elif spouse in dead:
            refusal = "spouse_dead_at_opening"
        elif birth is None:
            refusal = "spouse_birth_year_unknown"
        elif not START_AGE <= opening_year - birth <= MAX_AGE:
            refusal = "spouse_age_out_of_range"
        else:
            refusal = None
        if refusal is not None:
            refused[refusal] += 1
        else:
            sex_assumed += sex_source == "assumed_other"
            birth_year_by_gap += birth_source == "gap"
        rows.append(
            {
                "person_id": person,
                "spouse_person_id": spouse,
                "spouse_sex": sex,
                "sex_source": sex_source,
                "spouse_birth_year": birth,
                "birth_year_source": None if birth is None else birth_source,
                "refusal": refusal,
            }
        )
    dtypes = {
        "person_id": "int64",
        "spouse_person_id": "Int64",
        "spouse_sex": object,
        "sex_source": object,
        "spouse_birth_year": "Int64",
        "birth_year_source": object,
        "refusal": object,
    }
    table = pd.DataFrame(
        {
            name: pd.Series([row[name] for row in rows], dtype=dtype)
            for name, dtype in dtypes.items()
        }
    )
    return OutsideSpouses(
        opening_year=opening_year,
        table=table,
        account={
            "by_status": dict(sorted(by_status.items())),
            "rostered": rostered,
            "not_mutual": not_mutual,
            "outside": len(rows) - sum(refused.values()),
            "refused": refused,
            "known_dead": len(dead),
            "sex_assumed": sex_assumed,
            "birth_year_by_gap": birth_year_by_gap,
        },
    )


def _living(
    first: pd.DataFrame,
    opening_year: int,
    context: PeriodContext,
    log: Mapping[int, pd.DataFrame],
) -> pd.DataFrame:
    """Return the rows of the spouses alive at the start of the year."""
    year = int(context.year)
    if (
        context.period_index < 1
        or opening_year + context.period_index != year
        or set(log) != set(range(opening_year + 1, year))
    ):
        raise OutsideSpouseError(
            "LOG_OUT_OF_STEP",
            f"period {context.period_index} is {year}, the cohort opened in "
            f"{opening_year}, and the log holds {sorted(log)}",
        )
    if year == opening_year + 1:
        return first
    last = log[year - 1]
    alive = last.loc[last["outcome"] == "alive", "person_id"]
    if not alive.isin(first.index).all():
        raise OutsideSpouseError(
            "LOG_OUT_OF_STEP", "the log holds the spouses of another cohort"
        )
    return first.loc[alive]


def _check_marriages(state: pd.DataFrame, living: pd.DataFrame) -> None:
    """Refuse a step that changed the marriage of a living spouse."""
    rows = state.set_index("person_id")[["marital_status", "spouse_person_id"]]
    lost = ~living.index.isin(rows.index)
    if not lost.any():
        rows = rows.loc[living.index]
        # A missing number equals only another missing one.
        links, given = (
            column.astype("Int64").to_numpy(dtype=object, na_value=None)
            for column in (
                rows["spouse_person_id"],
                living["spouse_person_id"],
            )
        )
        lost = (rows["marital_status"] != "married").to_numpy(dtype=bool) | (
            links != given
        )
    if lost.any():
        raise OutsideSpouseError(
            "MARRIAGE_CHANGED",
            "the inner step changed the marriage of members "
            f"{living.index[lost].tolist()[:10]}, whose spouse is alive",
        )


def _chances(
    death_probabilities: DeathProbabilities, asked: pd.DataFrame, year: int
) -> np.ndarray:
    """Ask for the chances of death and check them."""
    if asked.empty:
        return np.empty(0)
    given = death_probabilities(asked.reset_index(drop=True), year)
    try:
        chances = np.asarray(given, dtype=np.float64)
    except (TypeError, ValueError) as error:
        raise OutsideSpouseError(
            "CHANCE_MALFORMED", f"the chances for {year} aren't numbers"
        ) from error
    if chances.shape != (len(asked),):
        raise OutsideSpouseError(
            "CHANCE_MALFORMED",
            f"{len(asked)} spouses in {year} got chances of the shape "
            f"{chances.shape}",
        )
    if not ((chances >= 0) & (chances <= 1)).all():
        raise OutsideSpouseError(
            "CHANCE_MALFORMED",
            f"a chance for {year} is missing or outside 0 to 1",
        )
    return chances


def outside_spouse_step(
    inner: MaritalStep,
    spouses: OutsideSpouses,
    *,
    death_probabilities: DeathProbabilities,
    log: MutableMapping[int, pd.DataFrame],
) -> MaritalStep:
    """Return ``inner`` with the deaths of the spouses outside the cohort.

    ``inner`` is normally ``adapters.widowhood_marital_step``.
    ``death_probabilities`` gets a frame with ``sex`` and ``age`` and the
    year, for example ``Tr2008YearAwareMortality.probabilities_for_year``.
    Ages can pass 120.

    ``log`` belongs to one run and starts empty. ``log[year]`` gets a row
    for each spouse alive at the start of the year, with the ``outcome``
    "alive", "died" or "member_gone": the member isn't in the frame any
    more, so nothing is drawn. The next year starts from its "alive" rows.
    """
    table = spouses.table
    first = table[table["refusal"].isna()].set_index("person_id")
    opening_year = spouses.opening_year

    def step(
        frame: pd.DataFrame,
        context: PeriodContext,
        rng: np.random.Generator,
    ) -> MaritalStepResult:
        if context.rng_registry is None:
            raise OutsideSpouseError(
                "NO_PERSON_STREAMS", "the context has no rng_registry"
            )
        year = int(context.year)
        living = _living(first, opening_year, context, log)
        result = inner(frame, context, rng)
        if result.panel is not None:
            raise OutsideSpouseError(
                "INNER_DRAWS_WIDOWHOOD",
                "the inner step returns a panel, so it already widows by "
                "chance",
            )
        here = living.index.isin(frame["person_id"])
        _check_marriages(result.sim_years, living[here])

        ages = year - 1 - living["spouse_birth_year"].to_numpy(dtype=np.int64)
        asked = pd.DataFrame(
            {
                "sex": living["spouse_sex"].to_numpy(),
                "age": ages,
            }
        )[here]
        chances = _chances(death_probabilities, asked, year)
        draws = np.array(
            [
                context.rng_registry.tagged_child_generator(
                    context.period_index,
                    ProjectionModule.MARITAL_CORE,
                    _STREAM_TAG,
                    context.person_ordinals[person],
                ).random()
                for person in living.index[here]
            ]
        )
        died = draws < chances

        state = result.sim_years.copy()
        widowed = state["person_id"].isin(living.index[here][died])
        if widowed.any():
            late = state.loc[widowed, "spouse_person_id"]
            state.loc[widowed, "marital_status"] = "widowed"
            state.loc[widowed, "widowhood_year"] = year
            state.loc[widowed, "late_spouse_person_id"] = late
            state.loc[widowed, "spouse_person_id"] = pd.NA
            state.loc[widowed, "widowed_in_projection"] = True

        probability = np.full(len(living), np.nan)
        probability[here] = chances
        outcome = np.full(len(living), "member_gone", dtype=object)
        outcome[here] = np.where(died, "died", "alive")
        log[year] = pd.DataFrame(
            {
                "person_id": living.index.to_numpy(dtype=np.int64),
                "age": ages,
                "probability": probability,
                "outcome": pd.Series(outcome, dtype=object),
            }
        )
        return dataclasses.replace(result, sim_years=state)

    return step
