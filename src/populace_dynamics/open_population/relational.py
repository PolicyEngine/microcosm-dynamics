"""Keep an emigrant's partner married without a live roster link.

Implement OP4 in ``docs/design/open_population.md`` §§3.1, 5.4 and 7.
Track A infers death from absence for linked opening-roster spouses
(``cola_track_a/adapters.py:104–117``). Clear emigrants' links before that
test. The loop carries fertility's frame forward (``engine/loop.py:309–322``),
so give fertility the same update before it reads the roster.

For ExitAwareMaritalStep itself, check marital IDs and years on the opening
roster and every entrant before the harness sorts their rows and the loop
joins them (engine/loop.py:281–286).
Check fertility's result in the birth year too. Refuse nonmissing floats
and other invalid values even without a hazard or any departures. OP1
already rejects float person_id values (engine/accounting.py:560–606).

With the hazard off or zero, the wrapped run equals the bare closed run,
dtypes included, for Int64 and object inputs as our producers supply them
(cola_track_a/opening.py:421–429, engine/entrant_schedule.py:323–330,
engine/steps.py:485–507). Convert other numeric inputs to nullable Int64,
preserving values wherever the bare run was exact. For other marital steps
the harness leaves the loop's dtypes alone.

For direct calls to apply_spouse_abroad, the following contract applies.
Accept pandas frames with unique string column names and scalar cells.
Supply the year's distinct emigrant IDs as a finite iterable of integers,
excluding text, bytes, mappings and frames. IDs and the departure year must
fit signed int64 (``engine/accounting.py:212–238``). With no emigrants the
frame needs no marital schema. Otherwise supply marital_status and nullable
spouse_person_id, unique non-null person_id if present, and both abroad
fields or neither. The abroad values are jointly present or jointly missing.
A match requires married status and promotes the link and abroad columns
to nullable Int64. Refuse a second emigrating spouse for the same stayer
to preserve the first record until forward marriage formation defines a rule.

Use the engine's slot signatures, a complete run-local EventLedger and
consistent links. The marital callable must honor cleared links and cover
the spouses it tracks. Fertility must retain the abroad fields and honor
the marital result. We trust the ledger, the other adapters' schemas and
these callable contracts. We do not validate kinship, infer deaths, track
events abroad or intercept errors inside delegated calls.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from typing import Literal

import numpy as np
import pandas as pd

from populace_dynamics.engine.accounting import PopulationEventKind
from populace_dynamics.engine.loop import (
    MaritalReaderStep,
    MaritalStep,
    MaritalStepResult,
    PeriodContext,
)
from populace_dynamics.open_population.conventions import (
    SPOUSE_ABROAD_COLUMN,
    SPOUSE_ABROAD_YEAR_COLUMN,
)
from populace_dynamics.open_population.errors import (
    EmigrationMaritalIncompatibility,
    OpenPopulationError,
)
from populace_dynamics.open_population.events import EventLedger

_STATUS = "marital_status"
_LINK = "spouse_person_id"
_WIDOWHOOD = (
    _STATUS,
    _LINK,
    "widowhood_year",
    "late_spouse_person_id",
    "widowed_in_projection",
)
_ABROAD = (SPOUSE_ABROAD_COLUMN, SPOUSE_ABROAD_YEAR_COLUMN)


class InvalidRelationalInput(OpenPopulationError):
    """Refuse malformed relational inputs before comparing IDs."""

    code = "INVALID_RELATIONAL_INPUT"


class SpouseAlreadyAbroad(OpenPopulationError):
    """Refuse to overwrite a spouse's recorded departure."""

    code = "SPOUSE_ALREADY_ABROAD"


class UnboundMaritalStep(EmigrationMaritalIncompatibility):
    """Refuse to infer exit causes without this run's ledger."""

    code = "MARITAL_STEP_UNBOUND"


class ArrivalSpouseUnknown(OpenPopulationError):
    """Refuse a schedule that links a newcomer to nobody in the run."""

    code = "ARRIVAL_SPOUSE_UNKNOWN"


@dataclass(frozen=True)
class ArrivalWithoutSpouse:
    """A newcomer whose spouse died or left in an earlier year of the run."""

    person_id: int
    year: int
    outcome: Literal["widowed", "spouse_abroad"]
    weight: float


def _integer(value: object, name: str) -> int:
    if (
        isinstance(value, (bool, np.timedelta64))
        or not isinstance(value, (int, np.integer))
        or not -(2**63) <= int(value) < 2**63
    ):
        raise InvalidRelationalInput(f"{name} needs a signed 64-bit integer")
    return int(value)


def _ids(emigrant_ids: Iterable[int]) -> set[int]:
    if isinstance(emigrant_ids, (str, bytes, Mapping, pd.DataFrame)):
        raise InvalidRelationalInput("supply an iterable of emigrant IDs")
    try:
        values = iter(emigrant_ids)
    except TypeError as error:
        raise InvalidRelationalInput("expected emigrant IDs") from error
    ids = set()
    for value in values:
        person = _integer(value, "emigrant ID")
        if person in ids:
            raise InvalidRelationalInput("duplicate emigrant ID")
        ids.add(person)
    return ids


def _integers(column: pd.Series) -> pd.Series:
    """Keep nullable IDs exact even for mixed signed and unsigned scalars.

    Cast only dense NumPy and nullable integers. Read any other storage cell
    by cell, because casting a sparse column can round IDs above 2**53.
    """
    if isinstance(column.array, pd.arrays.IntegerArray) or (
        isinstance(column.dtype, np.dtype) and column.dtype.kind in "iu"
    ):
        if pd.api.types.is_unsigned_integer_dtype(column.dtype):
            largest = column.max()
            if not pd.isna(largest):
                _integer(largest, column.name)
        return column.astype("Int64")
    values = [
        (
            pd.NA
            if pd.api.types.is_scalar(value) and pd.isna(value)
            else _integer(value, column.name)
        )
        for value in column
    ]
    return pd.Series(values, index=column.index, dtype="Int64")


def _check_frame(frame: pd.DataFrame) -> None:
    if (
        not isinstance(frame, pd.DataFrame)
        or not all(isinstance(name, str) for name in frame.columns)
        or not frame.columns.is_unique
    ):
        raise InvalidRelationalInput("expected a frame with unique columns")


def exact_links(frame: pd.DataFrame) -> pd.DataFrame:
    """Keep joins from promoting marital IDs and years to floats.

    Check all five fields that are present. Leave object columns as objects
    and store the rest as nullable Int64.
    """
    _check_frame(frame)
    prepared = frame.copy()
    for name in (_LINK, "late_spouse_person_id", "widowhood_year", *_ABROAD):
        if name in frame:
            values = _integers(frame[name])
            if frame[name].dtype != object:
                prepared[name] = values
    return prepared


def apply_spouse_abroad(
    frame: pd.DataFrame, *, emigrant_ids: Iterable[int], year: int
) -> pd.DataFrame:
    """Copy the frame and move matching links to permanent abroad records."""
    _check_frame(frame)
    year = _integer(year, "year")
    ids = _ids(emigrant_ids)
    if not ids:
        return frame.copy()

    missing = {_STATUS, _LINK} - set(frame.columns)
    if missing:
        raise EmigrationMaritalIncompatibility(
            f"emigration needs marital columns {sorted(missing)}"
        )
    if "person_id" in frame:
        people = _integers(frame["person_id"])
        if people.hasnans or not people.is_unique:
            raise InvalidRelationalInput("expected unique non-null person_id")

    links = _integers(frame[_LINK])
    departed = links.isin(ids)
    if any(
        not isinstance(status, str) or status != "married"
        for status in frame.loc[departed, _STATUS]
    ):
        raise EmigrationMaritalIncompatibility(
            "an emigrant's partner needs married marital_status"
        )

    if any(name in frame for name in _ABROAD):
        if not all(name in frame for name in _ABROAD):
            raise InvalidRelationalInput("supply both spouse abroad columns")
        abroad, years = (_integers(frame[name]) for name in _ABROAD)
        if not abroad.isna().equals(years.isna()):
            raise InvalidRelationalInput("incomplete spouse abroad record")
        if (departed & abroad.notna()).any():
            raise SpouseAlreadyAbroad("cannot replace a departure")
    else:
        abroad = pd.Series(pd.NA, index=frame.index, dtype="Int64")
        years = abroad.copy()

    out = frame.copy()
    if departed.any():
        out[_LINK] = links.mask(departed)
        out[SPOUSE_ABROAD_COLUMN] = abroad.mask(departed, links)
        out[SPOUSE_ABROAD_YEAR_COLUMN] = years.mask(departed, year)
    return out


def _married_links(frame: pd.DataFrame) -> pd.Series:
    """The links of married people; empty without the two columns."""
    if not {_STATUS, _LINK} <= set(frame.columns):
        return pd.Series(dtype="Int64")
    married = frame[_STATUS].eq("married").to_numpy(dtype=bool, na_value=False)
    # A yes or 1.0 equals the number 1, so read the links before comparing.
    return _integers(frame.loc[married, _LINK].dropna())


def require_known_spouses(
    cohorts: Mapping[int, pd.DataFrame], opening_ids: Iterable[int]
) -> None:
    """Refuse a married newcomer whose spouse the run will never have had.

    A spouse of the opening roster or of any cohort is known: whoever isn't
    there when the newcomer arrives has a recorded death or departure, or is
    still to come.  Anybody else is a fault in the schedule, and so are a
    newcomer married to themselves and a link without a marital status: a
    later death would widow nobody, without a word.
    """
    known = set(opening_ids)
    for cohort in cohorts.values():
        known.update(cohort["person_id"])
    for year, cohort in sorted(cohorts.items()):
        if _LINK in cohort:
            linked = cohort[_LINK].notna().to_numpy()
            silent = (
                cohort[_STATUS].isna().to_numpy()
                if _STATUS in cohort
                else np.ones(len(cohort), dtype=bool)
            )
            if (linked & silent).any():
                raise InvalidRelationalInput(
                    f"{int((linked & silent).sum())} who arrive in {year} "
                    "have a spouse and no marital_status"
                )
        links = _married_links(cohort)
        own = cohort.loc[links.index, "person_id"]
        strangers = links.index[
            [
                link not in known or link == person
                for link, person in zip(links, own, strict=True)
            ]
        ]
        if len(strangers):
            people = sorted(int(i) for i in cohort.loc[strangers, "person_id"])
            raise ArrivalSpouseUnknown(
                f"the schedule marries {people[:10]}, who arrive in {year}, "
                "to somebody who isn't in the run and has neither a recorded "
                f"death nor a recorded departure ({len(people)} in all)"
            )


def settle_arrivals(
    frame: pd.DataFrame,
    *,
    arrivals: Iterable[int],
    ledger: EventLedger,
    year: int,
    widowing: bool,
    departures: bool,
) -> tuple[pd.DataFrame, tuple[ArrivalWithoutSpouse, ...]]:
    """Bring this year's newcomers up to date with their spouses' records.

    A schedule is written before the run, so a spouse can die or leave before
    the newcomer arrives.  A death recorded in an earlier year widows the
    newcomer as of that year.  After a departure the newcomer is married to
    somebody abroad, as of the year of the departure.  A spouse who is only
    absent changes nothing.  ``widowing`` and ``departures`` say which of the
    two the run's marital step does for residents.
    """
    if not (widowing or departures):
        return frame, ()
    # Work on labels that name one row each, and give the caller's back.
    labels = frame.index
    frame, given = frame.reset_index(drop=True), frame
    newcomers = frame.loc[frame["person_id"].isin(set(arrivals))]
    links = _married_links(newcomers)
    absent = set(links[~links.isin(frame["person_id"])])
    if not absent:
        return given, ()
    gone = {
        event.person_id: event
        for event in ledger.events
        if event.person_id in absent
        and event.year < year
        and event.kind
        in (PopulationEventKind.DEATH, PopulationEventKind.EMIGRATION)
    }
    dead: dict[int, list] = {}
    left: dict[int, set[int]] = {}
    log = []
    for index, link in links.items():
        event = gone.get(link)
        if event is None:
            continue
        if event.kind is PopulationEventKind.DEATH:
            if not widowing:
                continue
            dead.setdefault(event.year, []).append(index)
        else:
            if not departures:
                continue
            left.setdefault(event.year, set()).add(int(link))
        log.append(
            ArrivalWithoutSpouse(
                person_id=int(frame.at[index, "person_id"]),
                year=year,
                outcome=(
                    "widowed"
                    if event.kind is PopulationEventKind.DEATH
                    else "spouse_abroad"
                ),
                weight=float(frame.at[index, "weight"]),
            )
        )
    settled = frame.copy()
    for death_year, rows in sorted(dead.items()):
        _widow(settled, frame.index.isin(rows), death_year)
    for departure_year, spouses in sorted(left.items()):
        settled = apply_spouse_abroad(
            settled, emigrant_ids=spouses, year=departure_year
        )
    settled.index = labels
    return settled, tuple(sorted(log, key=lambda line: line.person_id))


def _widow(state: pd.DataFrame, rows: np.ndarray, year: int) -> None:
    """Widow these rows in place as of ``year``, the year of the death."""
    missing = sorted(set(_WIDOWHOOD) - set(state.columns))
    if missing:
        raise InvalidRelationalInput(f"widowhood needs columns {missing}")
    links = _integers(state[_LINK])
    state.loc[rows, _STATUS] = "widowed"
    state.loc[rows, "widowhood_year"] = year
    state.loc[rows, "late_spouse_person_id"] = links[rows]
    state.loc[rows, _LINK] = pd.NA
    state.loc[rows, "widowed_in_projection"] = True


@dataclass(frozen=True)
class RecordedDeathMaritalStep:
    """Widow a married person in the year their spouse's death is recorded.

    Track A infers a death from a linked spouse's absence
    (``cola_track_a/adapters.py:85–121``), which holds only for its closed
    roster.  In an open run a spouse can also be scheduled for a later year,
    be abroad or never have been on the roster.  None of those widows
    anybody: this step reads the run's own ``DEATH`` events.  Its result has
    the same columns as Track A's.  It draws no random numbers.  Deaths before
    a newcomer's arrival are :func:`settle_arrivals`'s, which the harness
    calls when the newcomer joins.
    """

    ledger: EventLedger | None = None

    def __post_init__(self) -> None:
        if self.ledger is not None and not isinstance(
            self.ledger, EventLedger
        ):
            raise InvalidRelationalInput("expected an EventLedger")

    def bind(self, ledger: EventLedger) -> RecordedDeathMaritalStep:
        """Return a new binding even if a previous run supplied a ledger."""
        if ledger is None:
            raise UnboundMaritalStep("bind requires an EventLedger")
        return replace(self, ledger=ledger)

    def __call__(
        self,
        frame: pd.DataFrame,
        context: PeriodContext,
        rng: np.random.Generator,
    ) -> MaritalStepResult:
        """Return the year's marital columns for the people still here."""
        del rng
        if self.ledger is None:
            raise UnboundMaritalStep("bind the step to the run's EventLedger")
        _check_frame(frame)
        columns = ["person_id", "year", *_WIDOWHOOD]
        missing = sorted(set(columns) - set(frame.columns))
        if missing:
            raise InvalidRelationalInput(f"widowhood needs columns {missing}")
        year = _integer(getattr(context, "year", None), "year")
        died = {
            event.person_id
            for event in self.ledger.events_for_year(year)
            if event.kind is PopulationEventKind.DEATH
        }
        state = frame[columns].copy()
        links = _integers(state[_LINK])
        widowed = (
            state[_STATUS].eq("married").to_numpy(dtype=bool, na_value=False)
            & links.isin(died).to_numpy(dtype=bool)
            & ~state["person_id"].isin(died).to_numpy(dtype=bool)
        )
        if widowed.any():
            _widow(state, widowed, year)
        births = pd.DataFrame(
            {
                "parent_person_id": pd.Series(dtype="int64"),
                "birth_year": pd.Series(dtype="int64"),
            }
        )
        return MaritalStepResult(sim_years=state, births=births)


@dataclass(frozen=True)
class ExitAwareMaritalStep:
    """Read this run's live exit ledger in both slots without any draws."""

    inner: MaritalStep
    ledger: EventLedger | None = None

    def __post_init__(self) -> None:
        if not callable(self.inner):
            raise InvalidRelationalInput("expected a callable marital step")
        if self.ledger is not None and not isinstance(
            self.ledger, EventLedger
        ):
            raise InvalidRelationalInput("expected an EventLedger")

    def bind(self, ledger: EventLedger) -> ExitAwareMaritalStep:
        """Bind this step, and an inner step that reads the ledger too.

        Return a new binding even if a previous run supplied a ledger.
        """
        if ledger is None:
            raise UnboundMaritalStep("bind requires an EventLedger")
        inner = self.inner
        if callable(getattr(inner, "bind", None)):
            inner = inner.bind(ledger)
        return replace(self, inner=inner, ledger=ledger)

    def _updated(
        self, frame: pd.DataFrame, context: PeriodContext
    ) -> pd.DataFrame:
        if self.ledger is None:
            raise UnboundMaritalStep("bind the step to the run's EventLedger")
        year = _integer(getattr(context, "year", None), "year")
        return apply_spouse_abroad(
            frame,
            emigrant_ids=(
                event.person_id
                for event in self.ledger.events_for_year(year)
                if event.kind is PopulationEventKind.EMIGRATION
            ),
            year=year,
        )

    def __call__(
        self,
        frame: pd.DataFrame,
        context: PeriodContext,
        rng: np.random.Generator,
    ) -> MaritalStepResult:
        """Give the inner step a private roster with emigrants unlinked."""
        return self.inner(self._updated(frame, context), context, rng)

    def adopting(self, step: MaritalReaderStep) -> MaritalReaderStep:
        """Apply departures before fertility and check the resulting joins."""
        if not callable(step):
            raise InvalidRelationalInput("expected a callable fertility step")

        def adopt(frame, context, marital, rng):
            result = step(self._updated(frame, context), context, marital, rng)
            return exact_links(result)

        return adopt
