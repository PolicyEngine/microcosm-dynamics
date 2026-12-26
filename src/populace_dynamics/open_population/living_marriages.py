"""Who loses a spouse in a year in which people also arrive and leave.

:class:`LivingMarriages` fills the yearly loop's slot for marriages, after
the year's deaths and departures and before its births. A spouse without a
row has died, or left, or was never there, and only the run's ledger can say
which. So a recorded death makes a widow and a mere absence never does:

* The spouse died this year: widowed. The spouse left this year: married,
  without a link, for the reason "abroad".
* Somebody arrives whose spouse died or left in an earlier year: the same, as
  of that year.
* Any other link to somebody without a row is refused.

Some married people have a partner who never had a row. These partners die by
chance. Their sex and birth year come from
:func:`~populace_dynamics.cola_track_a.outside_spouses.find_outside_spouses`,
and a death in year Y takes the chance at the age on 31 December of Y - 1, as
for everybody with a row. A partner younger than 15 at that date isn't asked,
and one older than 120 dies, because the chances end there. A spouse who left
the country isn't asked either: nobody draws deaths abroad yet.

Nobody marries or divorces here yet. The step keeps nothing between two
years. Its result has the columns of the roster's groups ``marriage`` and
``couple``, which the births step has to carry on.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from typing import NamedTuple

import numpy as np
import pandas as pd

from populace_dynamics.cola_track_a.outside_spouses import (
    find_outside_spouses,
)
from populace_dynamics.data.transitions import START_AGE
from populace_dynamics.engine.accounting import PopulationEventKind
from populace_dynamics.engine.di_entitlement_rates import MAX_AGE
from populace_dynamics.engine.loop import MaritalStepResult, PeriodContext
from populace_dynamics.joined.lives_book import _table, word
from populace_dynamics.joined.run_calendar import JoinedRunError, plain_int
from populace_dynamics.joined.yearly_table import (
    ROSTER,
    WORDS,
    _bad_ids,
    _bad_words,
    _check_columns,
    _known,
    _refuse,
    _wrong_marriages,
    check_rows,
)
from populace_dynamics.open_population.conventions import ConventionSource
from populace_dynamics.open_population.events import EventLedger

__all__ = [
    "NOBODY_MARRIES_OR_DIVORCES",
    "LivingMarriages",
    "OutsidePartners",
    "open_couples",
]

#: The only word for ``rates`` so far.
NOBODY_MARRIES_OR_DIVORCES = "nobody_marries_or_divorces"

_SEXES = ("female", "male")
_STATE = {**ROSTER["marriage"], **ROSTER["couple"]}
_READ = {
    name: ROSTER["core"][name]
    for name in ("person_id", "year", "birth_year", "sex", "weight")
} | _STATE


def _wrong_input(detail: str) -> JoinedRunError:
    return JoinedRunError("WRONG_INPUT", detail)


@dataclass(frozen=True)
class OutsidePartners:
    """What the run assumes about partners who never had a row.

    ``deaths`` gets a table with ``sex`` and ``age`` and the year, and gives
    a chance for each row. Take the object that the run's own deaths use:
    ``population_mortality(years).probabilities_for_year``.
    ``birth_year_gap`` holds the years to add to a person's birth year to get
    the partner's, by the person's sex. ``source`` says where it's from.
    """

    deaths: Callable[[pd.DataFrame, int], np.ndarray]
    birth_year_gap: Mapping[str, int]
    source: ConventionSource

    def __post_init__(self) -> None:
        if not callable(self.deaths):
            raise _wrong_input("deaths must be a function of table and year")
        gap = self.birth_year_gap
        if not isinstance(gap, Mapping) or set(gap) != set(_SEXES):
            raise _wrong_input("birth_year_gap needs female and male alone")
        if not isinstance(self.source, ConventionSource):
            raise _wrong_input("source must be a ConventionSource")
        # A copy, because the caller can change its own.
        gap = {sex: plain_int(gap[sex], "birth_year_gap") for sex in _SEXES}
        object.__setattr__(self, "birth_year_gap", gap)


@dataclass(frozen=True)
class LivingMarriages:
    """The marriage step of a run whose people arrive, leave and die.

    ``rates`` takes :data:`NOBODY_MARRIES_OR_DIVORCES` alone. The harness
    calls :meth:`bind` with the run's ledger. In a run with departures the
    caller wraps this step in ``ExitAwareMaritalStep``. That class moves the
    links to this year's leavers first, and this step writes the reason.
    """

    outside: OutsidePartners
    rates: str
    seed: int
    ledger: EventLedger | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.outside, OutsidePartners):
            raise _wrong_input("outside must be OutsidePartners")
        if self.rates != NOBODY_MARRIES_OR_DIVORCES:
            raise JoinedRunError(
                "NOT_BUILT",
                "weddings and divorces aren't built: rates takes only "
                f"{NOBODY_MARRIES_OR_DIVORCES!r}",
            )
        plain_int(self.seed, "seed")
        if self.ledger is not None and not isinstance(
            self.ledger, EventLedger
        ):
            raise _wrong_input("ledger must be an EventLedger")

    def bind(self, ledger: EventLedger) -> LivingMarriages:
        """A copy that reads this run's ledger, whatever this one read."""
        if ledger is None:
            raise JoinedRunError("LEDGER_MISSING", "bind needs a ledger")
        return replace(self, ledger=ledger)

    def __call__(
        self,
        frame: pd.DataFrame,
        context: PeriodContext,
        rng: np.random.Generator,
    ) -> MaritalStepResult:
        """The state after this year's losses, for everybody in ``frame``.

        ``frame`` is the loop's after aging. ``panel`` has this year's rows
        of the table ``events`` that only this step knows, the deaths of
        partners without a row. ``exposure`` counts the rows by kind and sex,
        without a row for a count of 0. ``rng`` stays unused.
        """
        del rng
        if self.ledger is None:
            raise JoinedRunError(
                "LEDGER_MISSING", "bind the step to the run's ledger first"
            )
        year = plain_int(context.year, "year")
        draw = plain_int(context.draw_index, "draw")
        people = _checked(frame, year)
        flows = _flows(self.ledger, year)
        came = people["person_id"].isin(flows.came).to_numpy(dtype=bool)
        lost = _lost_spouses(people, came, flows, year)

        state = people[["person_id", "year", *_STATE]].copy()
        _widow(state, lost.died, lost.year)
        abroad, moved = _abroad(state, lost)
        asked = (
            _known(state["marital_status"].isin(["married"]))
            & state["spouse_person_id"].isna().to_numpy()
            & ~abroad
        )
        dies, young = self._partners(people, asked, year, draw)
        _widow(state, dies, year)

        rows = {
            "widowed": lost.died & ~came,
            "spouse_left": moved & ~came,
            "arrived_widowed": lost.died & came,
            "arrived_spouse_abroad": moved & came,
            "partner_died": dies,
            "partner_alive": asked & ~dies & ~young,
            "partner_too_young": young,
            "spouse_abroad": abroad,
        }
        dead = sorted(people.loc[dies, "person_id"].tolist())
        state.index = frame.index
        return MaritalStepResult(
            sim_years=state,
            births=pd.DataFrame(
                {
                    "parent_person_id": pd.Series(dtype="int64"),
                    "birth_year": pd.Series(dtype="int64"),
                }
            ),
            panel=_table(
                "events",
                [
                    (year, None, "partner_death", person, None, "drawn")
                    for person in dead
                ],
            ),
            exposure=_counted(people, rows),
        )

    def _partners(
        self, people: pd.DataFrame, asked: np.ndarray, year: int, draw: int
    ) -> tuple[np.ndarray, np.ndarray]:
        """Whose partner without a row dies this year, and whose is too young.

        ``asked`` are the rows of ``people`` that have such a partner.
        """
        members = people.loc[asked].assign(linked_spouse_birth_year=pd.NA)
        partners = find_outside_spouses(
            members,
            opening_year=year - 1,
            known_dead=(),
            birth_year_gap=self.outside.birth_year_gap,
        ).table
        person = partners["person_id"].to_numpy()
        born = partners["spouse_birth_year"].to_numpy(dtype=np.int64)
        age = year - 1 - born
        old, young = age > MAX_AGE, age < START_AGE
        chance = ~old & ~young
        table = pd.DataFrame(
            {
                "sex": partners["spouse_sex"].to_numpy()[chance],
                "age": age[chance],
            }
        )
        dies = old.copy()
        # Python compares the whole word with the float exactly. Divided by
        # 2**64 the largest words would be 1.0, and a chance of 1 not certain.
        chances = self._chances(table, year)
        dies[chance] = [
            word(self.seed, "partner death chance", one, year=year, draw=draw)
            < limit * 2.0**64
            for one, limit in zip(
                person[chance].tolist(), chances, strict=True
            )
        ]
        return tuple(
            people["person_id"].isin(person[rows]).to_numpy(dtype=bool)
            for rows in (dies, young)
        )

    def _chances(self, table: pd.DataFrame, year: int) -> list[float]:
        """The chance of death for each row of ``table``, checked."""
        size = len(table)
        if not size:
            return []
        given = self.outside.deaths(table, year)
        try:
            chances = np.asarray(given)
        except (TypeError, ValueError):
            chances = np.empty(0, dtype=object)
        if (
            np.ma.isMaskedArray(given)
            or chances.shape != (size,)
            # Neither text nor a yes is a chance.
            or chances.dtype.kind not in "fiu"
            or not ((chances >= 0) & (chances <= 1)).all()
        ):
            raise JoinedRunError(
                "BAD_CHANCE",
                f"{size} partner(s) need a chance each from 0 to 1 in {year}",
            )
        return chances.astype(np.float64).tolist()


# The frame and the ledger


class _Flows(NamedTuple):
    """The ledger up to a year."""

    dead: dict[int, int]
    left: dict[int, int]
    #: Whoever arrives in the year itself.
    came: set[int]


class _Lost(NamedTuple):
    """The rows whose linked spouse died or left, and the event's year."""

    died: np.ndarray
    left: np.ndarray
    year: np.ndarray


def _checked(frame: pd.DataFrame, year: int) -> pd.DataFrame:
    """The columns that the step reads, or a refusal."""
    _check_columns(frame, _READ, only=False)
    people = frame[list(_READ)].reset_index(drop=True)
    _refuse({"REPEATED_PERSON": people["person_id"].duplicated()})
    weight = people["weight"]
    _refuse(
        {
            "WRONG_YEAR": people["year"] != year,
            "BAD_WEIGHT": ~(np.isfinite(weight) & (weight > 0)),
            **_bad_ids(people, _READ),
            **_bad_words(people, _READ, WORDS["roster"]),
        }
    )
    return people


def _flows(ledger: EventLedger, year: int) -> _Flows:
    """Who has died or left by ``year``, and who arrives in it."""
    flows = _Flows({}, {}, set())
    for event in ledger.events:
        when = plain_int(event.year, "an event's year")
        if when > year:
            continue
        person = plain_int(event.person_id, "an event's person id")
        if event.kind is PopulationEventKind.DEATH:
            flows.dead[person] = min(when, flows.dead.get(person, when))
        elif event.kind is PopulationEventKind.EMIGRATION:
            flows.left[person] = min(when, flows.left.get(person, when))
        elif event.kind is PopulationEventKind.SCHEDULED_ENTRY:
            if when == year:
                flows.came.add(person)
    return flows


def _lost_spouses(
    people: pd.DataFrame, came: np.ndarray, flows: _Flows, year: int
) -> _Lost:
    """What the ledger has for each link to somebody without a row.

    Only a newcomer can have missed what happened in an earlier year. If
    somebody else still has such a link, last year's result was lost.
    """
    person, link = people["person_id"], people["spouse_person_id"]
    abroad = people["spouse_abroad_person_id"]
    alone = link.notna().to_numpy() & ~_known(link.isin(person))
    lost = _Lost(
        np.zeros(len(people), dtype=bool),
        np.zeros(len(people), dtype=bool),
        np.zeros(len(people), dtype=np.int64),
    )
    for row in np.flatnonzero(alone):
        spouse = plain_int(link.iloc[row], "a spouse's id")
        for rows, years in ((lost.died, flows.dead), (lost.left, flows.left)):
            when = years.get(spouse)
            if when == year or (when is not None and came[row]):
                rows[row], lost.year[row] = True, when
                break

    faults = _wrong_marriages(people)
    # ``apply_spouse_abroad`` moves a link and gives no reason.
    faults["MARRIED_WITHOUT_LINK_OR_REASON"] &= abroad.isna().to_numpy()
    faults["LINK_TO_NOBODY"] = alone & ~lost.died & ~lost.left
    # Nobody leaves two spouses behind: one of the two links is wrong.
    behind = link.where(alone, abroad)
    faults["ONE_SIDED_LINK"] |= _known(
        behind.notna() & behind.duplicated(keep=False)
    ) | (alone & _known(link.isin(people["late_spouse_person_id"].dropna())))
    still_there = [*flows.dead, *flows.left, *abroad.dropna()]
    _refuse(
        {
            "LEFT_AND_STILL_THERE": person.isin(still_there),
            **faults,
            "COUPLE_DISAGREES": _wrong_couples(people, year),
        }
    )
    return lost


def _wrong_couples(people: pd.DataFrame, year: int) -> np.ndarray:
    """The rows whose cells of the group ``couple`` can't be right."""
    since, spouse, left = (people[name] for name in ROSTER["couple"])
    married = _known(people["marital_status"].isin(["married"]))
    known = [cells.notna().to_numpy() for cells in (since, spouse, left)]
    return (
        (~married & np.logical_or.reduce(known))
        | (known[1] != known[2])
        | (known[1] & people["spouse_person_id"].notna().to_numpy())
        | _known(since > year)
        | _known(left > year)
    )


# The changes


def _widow(
    state: pd.DataFrame, rows: np.ndarray, years: int | np.ndarray
) -> None:
    """Widow these rows in place, each as of its year."""
    if not rows.any():
        return
    years = np.broadcast_to(years, len(state))
    state.loc[rows, "late_spouse_person_id"] = state["spouse_person_id"]
    state.loc[rows, "widowhood_year"] = years[rows]
    state.loc[rows, "marital_status"] = "widowed"
    state.loc[rows, "no_link_reason"] = None
    for name in ("spouse_person_id", *ROSTER["couple"]):
        state.loc[rows, name] = pd.NA


def _abroad(
    state: pd.DataFrame, lost: _Lost
) -> tuple[np.ndarray, np.ndarray]:
    """Whose spouse is abroad, and who gets that reason only now.

    It moves the links in place. An id from another hand counts like one
    that was moved here.
    """
    rows = lost.left
    if rows.any():
        state.loc[rows, "spouse_abroad_person_id"] = state["spouse_person_id"]
        state.loc[rows, "spouse_abroad_year"] = lost.year[rows]
        state.loc[rows, "spouse_person_id"] = pd.NA
    before = _known(state["no_link_reason"].isin(["abroad"]))
    now = before | state["spouse_abroad_person_id"].notna().to_numpy()
    if (now & ~before).any():
        state.loc[now, "no_link_reason"] = "abroad"
    return now, now & ~before


def _counted(
    people: pd.DataFrame, rows: Mapping[str, np.ndarray]
) -> pd.DataFrame:
    """How many people each kind has, by sex, and their weights' sum."""
    found = []
    for kind, chosen in rows.items():
        for sex in _SEXES:
            these = chosen & _known(people["sex"].isin([sex]))
            if these.any():
                # The sum is the same in any order of the rows.
                weight = math.fsum(people.loc[these, "weight"])
                found.append((kind, sex, int(these.sum()), weight))
    table = pd.DataFrame(found, columns=["kind", "sex", "people", "weight"])
    return table.astype(
        {
            "kind": "object",
            "sex": "object",
            "people": "int64",
            "weight": "float64",
        }
    )


# The first roster


def open_couples(
    roster: pd.DataFrame, marriages: pd.DataFrame
) -> pd.DataFrame:
    """The first roster with the group ``couple`` behind its other columns.

    ``marriage_year`` comes from the open rows of the table ``marriages``. A
    guessed month counts as unknown, and so does a marriage without a row
    there. Nobody has a spouse abroad with an id yet. An open row has to be
    the link of its two people, and both of them need one.
    """
    needed = {
        **{name: ROSTER["core"][name] for name in ("person_id", "year")},
        **{
            name: ROSTER["marriage"][name]
            for name in ("marital_status", "spouse_person_id")
        },
    }
    _check_columns(roster, needed, only=False)
    if any(name in roster for name in ROSTER["couple"]):
        raise JoinedRunError(
            "WRONG_COLUMNS", "the roster has the group couple already"
        )
    check_rows("marriages", marriages)
    _refuse({"REPEATED_PERSON": roster["person_id"].duplicated()})
    people = roster.set_index("person_id")
    both = marriages[["person_id", "spouse_person_id"]]
    _refuse({"UNKNOWN_PERSON": ~both.isin(people.index).all(axis=1)})

    rows = marriages[marriages["end_month"].isna()]
    link = people["spouse_person_id"].where(
        _known(people["marital_status"].isin(["married"]))
    )
    link = link.reindex(rows["person_id"]).array
    sides = list(
        rows[
            ["person_id", "spouse_person_id", "start_month", "known"]
        ].itertuples(index=False, name=None)
    )
    turned = {(two, one, *rest) for one, two, *rest in sides}
    year = rows["person_id"].map(people["year"])
    _refuse(
        {
            "MARRIAGES_DISAGREE": rows["person_id"].duplicated()
            | ~_known(rows["spouse_person_id"] == link)
            | np.array([side not in turned for side in sides], dtype=bool),
            "WRONG_ORDER": rows["start_month"] // 12 > year,
        }
    )
    known = rows[rows["known"]].set_index("person_id")["start_month"]
    since = (known // 12).astype("Int64").reindex(people.index)
    out = roster.copy()
    out["marriage_year"] = since.array
    for name in ("spouse_abroad_person_id", "spouse_abroad_year"):
        out[name] = pd.array([pd.NA] * len(out), dtype="Int64")
    return out
