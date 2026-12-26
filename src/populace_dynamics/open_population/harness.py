"""Run OP1 around the sealed annual loop with declared stock-flow checks.

Implement ``docs/design/open_population.md`` §§2.1, 2.9–2.10, 3.1 (OP1),
5.4 and 7–8, approved in ruling d1925. ``engine/loop.py:271–286`` appends
scheduled entries before mortality; ``:297–350`` fixes the eight adapter
slots. Wrappers declare causes at those boundaries without changing draws.
``engine/accounting.py:1044–1086`` reports revaluations separately from
summation residuals; OP1 refuses revaluation because its identity fixes weights.
``engine/accounting_history.py:172–187`` supplies the single-presence contract.

The loop builds one registry per run (``engine/loop.py:216–217``) and puts it
on each period's context (``:287–294``). By default every slot here receives
that context with ``DirectRNGStreams`` in its place, so the adapters' person
and tagged draws avoid the registry's horizon-proportional spawn
(``engine/rng.py:61–67``) and stay identical (design §§2.1, 5.4). The module
generators the loop passes positionally stay on its registry.

One sealed step checks the registry's type: ``observe_mortality`` refuses any
registry that is not exactly a ``ProjectionRNGRegistry``
(``mortality_observer.py:381``) before it draws. A run that composes it must
pass ``rng_streams="registry"``; under the default its refusal is re-raised as
an OP1 refusal that says so.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from copy import deepcopy
from dataclasses import dataclass, replace
from functools import wraps
from types import MappingProxyType
from typing import Any, Literal

import numpy as np
import pandas as pd

from populace_dynamics.engine.accounting import (
    ADDITION_KINDS,
    PopulationAccountingError,
    PopulationEventKind,
    reconcile_period,
)
from populace_dynamics.engine.accounting_history import (
    SINGLE_PRESENCE_EPISODE,
    AnnualTransition,
    HistoryAccount,
    reconcile_history,
)
from populace_dynamics.engine.entrant_schedule import (
    ENTRY_KIND_IMMIGRANT,
    EntrantSchedule,
)
from populace_dynamics.engine.loop import (
    SCHEDULED_ENTRIES_KEY,
    PeriodContext,
    PeriodModules,
    ProjectionEngine,
    ProjectionResult,
    SyntheticPersonIdAllocator,
)
from populace_dynamics.open_population.births import BirthEntryAdapter
from populace_dynamics.open_population.errors import (
    AccountingIdentityError,
    IdOrStreamCollision,
    OpenPopulationError,
)
from populace_dynamics.open_population.events import EventLedger, FlowEvent
from populace_dynamics.open_population.exits import (
    EmigrationHazard,
    _ExitAdapter,
    no_marital_transitions,
    require_emigration_compatible,
)
from populace_dynamics.open_population.marital_merge import _same
from populace_dynamics.open_population.relational import (
    ArrivalWithoutSpouse,
    ExitAwareMaritalStep,
    RecordedDeathMaritalStep,
    UnboundMaritalStep,
    exact_links,
    require_known_spouses,
    settle_arrivals,
)
from populace_dynamics.open_population.schedule import (
    SCHEDULE_PROVENANCE_KEY,
    prepare_scheduled_entries,
)
from populace_dynamics.open_population.streams import DirectRNGStreams

REGISTERED_PRODUCTION_HORIZONS = MappingProxyType(
    {"tr2026_intermediate": 2100}
)
RNG_STREAM_MODES = ("registry", "direct")
RNGStreamMode = Literal["registry", "direct"]
# observe_mortality's refusal of any other registry class
# (mortality_observer.py:381–382), raised before it draws.
SEALED_REGISTRY_REFUSAL = "existing RNG registry required"
#: How far a cohort's assumed and applied entry-year exits may differ.
ENTRY_YEAR_EXIT_TOLERANCE = 1e-6
#: What the births slot has to carry on from the marriage slot.
_CARRIED = ("marital_status", "spouse_person_id")
RunKind = Literal["production", "rehearsal", "gate"]


class MaritalStepForClosedRoster(OpenPopulationError):
    """Refuse a marital step that may read an absent spouse as dead."""

    code = "MARITAL_STEP_FOR_CLOSED_ROSTER"


class MaritalResultLost(OpenPopulationError):
    """Refuse a births step that forgets the year's marital result."""

    code = "MARITAL_RESULT_LOST"


class EntryYearExitsDiffer(OpenPopulationError):
    """Refuse a cohort sized for exits that the run doesn't apply."""

    code = "ENTRY_YEAR_EXITS_DIFFER"


class EntryYearExitsUnstated(OpenPopulationError):
    """Refuse first-year exits that the schedule's record doesn't name."""

    code = "ENTRY_YEAR_EXITS_UNSTATED"


class SourcesNotFrozen(OpenPopulationError):
    """Refuse a production run on sources that nobody has admitted."""

    code = "SOURCES_NOT_FROZEN"


class FamiliesUnstated(OpenPopulationError):
    """Refuse arrivals if nobody says what became of their families."""

    code = "FAMILIES_UNSTATED"


def _registered_horizon(scenario: str) -> int:
    """Resolve the single production horizon from design §2.9."""
    try:
        return REGISTERED_PRODUCTION_HORIZONS[scenario]
    except KeyError as error:
        raise IdOrStreamCollision(
            f"unknown production scenario {scenario!r}"
        ) from error


@dataclass(frozen=True, slots=True)
class ProductionRequest:
    """Bind production to a scenario's horizon (design §§2.9, 7)."""

    scenario: str
    draw_index: int = 0
    start_year: int | None = None

    def __post_init__(self) -> None:
        if type(self.scenario) is not str:
            raise TypeError("production scenario must be a string")
        if type(self.draw_index) is not int:
            raise TypeError("production draw_index must be an integer")
        if self.start_year is not None and type(self.start_year) is not int:
            raise TypeError("production start_year must be an integer or None")
        _registered_horizon(self.scenario)

    @property
    def end_year(self) -> int:
        """Read the scenario horizon; callers cannot supply it (§2.9)."""
        return _registered_horizon(self.scenario)


@dataclass(frozen=True)
class OpenPopulationResult:
    """Expose accounted slices and declarations from one completed run.

    ``sources["schedule"]`` is the schedule's own record, or None if frames
    came without one. ``sources["exit_law"]`` names the source of each input
    of the exit law. It is None without a law, and ``"unstated"`` for a
    law that doesn't name its sources.

    ``arrivals_without_spouse`` has a line for each newcomer whose spouse
    died or left the country in an earlier year of the run: the number, the
    year of arrival, which of the two, and the weight.
    """

    projection: ProjectionResult
    accounting: HistoryAccount
    events: tuple[FlowEvent, ...]
    start_year: int
    horizon: int
    kind: RunKind
    scenario: str | None
    rng_streams: RNGStreamMode
    rng_stream_class: str
    sources: Mapping[str, Any]
    arrivals_without_spouse: tuple[ArrivalWithoutSpouse, ...] = ()

    def read_prefix(self, end_year: int) -> ProjectionResult:
        """Copy a prefix of this run without scheduling or simulating again."""
        if type(end_year) is not int or not (
            self.start_year <= end_year <= self.horizon
        ):
            raise ValueError("prefix end_year lies outside this run")
        length = end_year - self.start_year
        return ProjectionResult(
            slices=tuple(
                frame.copy() for frame in self.projection.slices[: length + 1]
            ),
            traces=self.projection.traces[:length],
            draw_index=self.projection.draw_index,
        )


def _stock(frame: pd.DataFrame) -> pd.Series:
    if not isinstance(frame, pd.DataFrame) or {"person_id", "weight"} - set(
        frame.columns
    ):
        raise AccountingIdentityError(
            "adapter returned a malformed stock frame"
        )
    if frame["person_id"].duplicated().any():
        raise AccountingIdentityError("adapter produced duplicate IDs")
    return frame.set_index("person_id")["weight"].sort_index().copy()


def _fixed_stock(step: Callable, *, marital: bool = False) -> Callable:
    """Check slots that cannot declare arrivals, exits or weight changes."""

    @wraps(step)
    def checked(frame, *args):
        before = _stock(frame)
        result = step(frame, *args)
        after = _stock(frame if marital else result)
        if (
            not before.index.equals(after.index)
            or not (before.to_numpy() == after.to_numpy()).all()
        ):
            raise AccountingIdentityError(
                "a non-flow adapter changed person IDs or fixed weights"
            )
        return result

    return checked


class _AdapterStreams:
    """Serve every slot's context draws from one stream class (§§2.1, 5.4).

    ``"direct"`` replaces the loop's registry on the context with one
    ``DirectRNGStreams`` of the same draw and horizon, built at the first
    period. ``"registry"`` passes the loop's context through unchanged. Both
    refuse a run whose loop changes registry between periods, since the
    direct instance is built once (``engine/loop.py:217``, ``:292``).
    """

    def __init__(self, mode: RNGStreamMode) -> None:
        if type(mode) is not str or mode not in RNG_STREAM_MODES:
            raise ValueError(
                f"rng_streams must be one of {RNG_STREAM_MODES}, got {mode!r}"
            )
        self.mode = mode
        self.loop_registry = None
        self.streams = None
        self._bound: tuple[PeriodContext, PeriodContext] | None = None

    @property
    def stream_class(self) -> str:
        """Name the class that served the adapters' context draws."""
        if self.streams is None:
            raise IdOrStreamCollision("no period bound the run's streams")
        cls = type(self.streams)
        return f"{cls.__module__}.{cls.__qualname__}"

    def bind(self, context: PeriodContext) -> PeriodContext:
        """Return the context every slot of this period receives."""
        registry = context.rng_registry
        if registry is None:
            raise IdOrStreamCollision(
                "OP1 slots need the projection's person-keyed RNG registry"
            )
        if self.loop_registry is None:
            self.loop_registry = registry
            self.streams = (
                registry
                if self.mode == "registry"
                else DirectRNGStreams(registry.draw_index, registry.n_periods)
            )
        elif registry is not self.loop_registry:
            raise IdOrStreamCollision(
                "the sealed loop changed its RNG registry between periods"
            )
        if self.mode == "registry":
            return context
        # The loop gives all eight slots one context per period; so does this.
        if self._bound is None or self._bound[0] is not context:
            self._bound = (
                context,
                replace(context, rng_registry=self.streams),
            )
        return self._bound[1]

    def wrap(self, step: Callable) -> Callable:
        """Call ``step`` with this period's bound context, other args as-is.

        Under ``"direct"``, the sealed observer's refusal of the direct class
        is re-raised as ``IdOrStreamCollision`` naming the fix, chained from
        the original. Every other error passes through unchanged.
        """

        @wraps(step)
        def bound(frame, context, *args):
            served = self.bind(context)
            try:
                return step(frame, served, *args)
            except ValueError as error:
                if (
                    self.mode == "direct"
                    and type(error) is ValueError
                    and error.args == (SEALED_REGISTRY_REFUSAL,)
                ):
                    raise IdOrStreamCollision(
                        "a composed step requires the projection's own "
                        "ProjectionRNGRegistry (observe_mortality does, "
                        "mortality_observer.py:381); pass "
                        'rng_streams="registry"'
                    ) from error
                raise

        return bound


def _exact_cohorts(frames: object) -> object:
    """Prepare each cohort's links before schedule.py sorts its rows.

    Leave a value that isn't a mapping, and any cohort that isn't a frame,
    unchanged. schedule.py can report them only if every frame's link check
    completes. Each frame's links are checked here first, so a frame that
    schedule.py would also refuse, such as one with two person_id columns,
    can get the link check's refusal instead, even beside a cohort that
    isn't a frame.
    """
    if not isinstance(frames, Mapping):
        return frames
    return {
        year: exact_links(frame) if isinstance(frame, pd.DataFrame) else frame
        for year, frame in frames.items()
    }


def _exact_builder(build: Callable) -> Callable:
    """Prepare the cohorts of either schedule a builder can return."""

    def prepared(allocator):
        built = build(allocator)
        if isinstance(built, EntrantSchedule):
            # Keep the record of the sources beside the prepared frames.
            return replace(built, frames=_exact_cohorts(built.frames))
        return _exact_cohorts(built)

    return prepared


def _require_open_roster_step(step: Callable) -> None:
    """Admit beside arrivals only steps that never read absence as death."""
    inner = step.inner if type(step) is ExitAwareMaritalStep else step
    if (
        inner is not no_marital_transitions
        and type(inner) is not RecordedDeathMaritalStep
    ):
        raise MaritalStepForClosedRoster(
            "beside scheduled entries use no_marital_transitions or "
            "RecordedDeathMaritalStep, or an ExitAwareMaritalStep around "
            "one of them; for a step of your own that handles arrivals pass "
            "marital_step_handles_arrivals=True"
        )


def _bound(step: Callable, ledger: EventLedger) -> Callable:
    """Give the run's ledger to every marital step that can take one."""
    bind = getattr(step, "bind", None)
    if not callable(bind):
        return step
    bound = bind(ledger)
    if not callable(bound):
        raise UnboundMaritalStep("bind returned no marital step")
    return bound


def _keeping_marriages(step: Callable) -> Callable:
    """Check that the births slot carries on what the marriage slot said.

    The loop keeps only the births slot's frame (``engine/loop.py:309–322``).
    """

    @wraps(step)
    def checked(frame, context, marital, rng):
        said = getattr(marital, "sim_years", None)
        if isinstance(said, pd.DataFrame) and {"person_id", "year"} <= set(
            said.columns
        ):
            now = said["year"].eq(context.year)
            said = said.loc[now.to_numpy(dtype=bool, na_value=False)]
            # Copy, because the step may change its inputs in place.
            said = said[
                [
                    name
                    for name in ("person_id", *_CARRIED)
                    if name in said.columns
                ]
            ].copy()
        else:
            said = None
        result = step(frame, context, marital, rng)
        if said is None or said.empty:
            return result
        at = pd.Index(result["person_id"]).get_indexer(said["person_id"])
        for name in _CARRIED:
            if name not in said:
                continue
            if (
                (at < 0).any()
                or name not in result
                or not _same(said[name], result[name].iloc[at])
            ):
                raise MaritalResultLost(
                    f"the births step of {context.year} returned another "
                    f"{name} than the marriage step; call "
                    "settle_marital_state first"
                )
        return result

    return checked


def _entry_year_check(
    record: Mapping[str, Any] | None, cohorts: Mapping[int, pd.DataFrame]
) -> Callable:
    """Compare applied first-year exits with those that sized the cohort.

    Only scheduled people count. The opening roster may hold somebody with
    the same entry year, whom no control sized.
    """
    bridge = (record or {}).get("timing_bridge") or {}
    by_year = bridge.get("entry_year_exit_by_donor") or {}

    def check(arrived: pd.DataFrame, applied: np.ndarray, year: int) -> None:
        if year not in cohorts:
            return
        ours = (
            arrived["person_id"]
            .isin(cohorts[year]["person_id"])
            .to_numpy(dtype=bool)
        )
        if not ours.any():
            return
        arrived, applied = arrived.loc[ours], applied[ours]
        named = by_year.get(year)
        if named is None or "donor_person_id" not in arrived:
            assumed = np.full(len(arrived), np.nan)
        else:
            assumed = np.array(
                [
                    np.nan if pd.isna(donor) else named.get(donor, np.nan)
                    for donor in arrived["donor_person_id"]
                ],
                dtype=np.float64,
            )
        unstated = np.isnan(assumed)
        if (applied[unstated] > 0).any():
            raise EntryYearExitsUnstated(
                f"the exit law lets arrivals of {year} leave in that year, "
                "and the schedule's record doesn't say with which chance"
            )
        apart = np.where(unstated, 0.0, np.abs(applied - assumed))
        worst = int(apart.argmax())
        if apart[worst] > ENTRY_YEAR_EXIT_TOLERANCE:
            raise EntryYearExitsDiffer(
                f"the arrivals of {year} were sized for a first-year exit "
                f"chance of {assumed[worst]:.6g}, and the run applies "
                f"{applied[worst]:.6g}"
            )

    return check


def _exit_law_sources(hazard: EmigrationHazard | None) -> Any:
    if hazard is None:
        return None
    sources = getattr(hazard, "sources", None)
    return "unstated" if sources is None else deepcopy(sources)


def _require_frozen_hazard(hazard: EmigrationHazard | None) -> None:
    """Refuse an exit law whose sources aren't frozen, or that can't say."""
    if hazard is None:
        return
    require = getattr(hazard, "require_frozen", None)
    if not callable(require):
        raise SourcesNotFrozen("the exit law doesn't name its sources")
    try:
        require()
    except OpenPopulationError as error:
        raise SourcesNotFrozen(f"exit law: {error}") from error


def _require_schedule_record(
    record: Mapping[str, Any] | None,
    *,
    scheduled: bool,
    kind: RunKind,
    families: str | None,
) -> None:
    """Check what a production run or a rehearsal knows of its arrivals."""
    if kind == "gate" or not scheduled:
        return
    record = record or {}
    if (
        kind == "production"
        and (record.get("timing_bridge") or {}).get("production") is not True
    ):
        raise SourcesNotFrozen(
            "the schedule's record is missing or says production: False"
        )
    if record.get("families") is None and families != "none":
        raise FamiliesUnstated(
            "the schedule's record doesn't say what became of the arrivals' "
            'families; link them, or pass families="none"'
        )


@dataclass
class Assembled:
    """A run that is ready for the loop: all that changes from year to year.

    ``shared`` is the metadata with the schedule, its record and the counter
    for new numbers, and ``modules`` are the eight wrapped slots. The last
    slot reconciles its year: it reads the opening people and weights from
    ``stock``, puts the closing ones there and adds to ``transitions``.
    ``without_spouse`` collects the lines of the newcomers without a spouse.
    """

    frame: pd.DataFrame
    start_year: int
    shared: dict[str, Any]
    ledger: EventLedger
    modules: PeriodModules
    stock: pd.DataFrame
    transitions: list[AnnualTransition]
    without_spouse: list[ArrivalWithoutSpouse]
    streams: _AdapterStreams


def assemble(
    initial_slice: pd.DataFrame,
    modules: PeriodModules,
    *,
    end_year: int,
    draw_index: int,
    start_year: int | None = None,
    scheduled_entries: Mapping[int, pd.DataFrame] | None = None,
    schedule_builder: (
        Callable[
            [SyntheticPersonIdAllocator],
            EntrantSchedule | Mapping[int, pd.DataFrame],
        ]
        | None
    ) = None,
    metadata: Mapping[str, Any] | None = None,
    emigration_hazard: EmigrationHazard | None = None,
    reserved_real_ids: Iterable[int] | None = None,
    marital_step_handles_arrivals: bool = False,
    families: str | None = None,
    kind: RunKind,
    scenario: str | None,
    rng_streams: RNGStreamMode = "direct",
    ledger: EventLedger | None = None,
) -> Assembled:
    """Prepare a run: check its people, wrap its slots (design §§5.4, 7).

    Every marital step with a ``bind`` gets the run's ledger. Only
    ExitAwareMaritalStep and RecordedDeathMaritalStep themselves get link
    preparation. Prepare links before any sort or join, because pandas can
    turn a reordered sparse column into floats. A hazard requires
    ExitAwareMaritalStep itself or no_marital_transitions, and scheduled
    entries require a step that never reads absence as death.

    ``rng_streams`` picks the class behind every slot's
    ``context.rng_registry``; the projection is identical either way.
    Composing ``observe_mortality`` needs ``rng_streams="registry"``.

    A run that goes on hands in the ``ledger`` with the events so far. The
    loop takes ``draw_index``, and ``scenario`` only names the result.
    """
    del draw_index, scenario
    adapter_streams = _AdapterStreams(rng_streams)
    require_emigration_compatible(modules.marital_core, emigration_hazard)
    ProjectionEngine._validate_slice(initial_slice, "initial_slice")
    # Run the initializer exactly once, before constructing allocator metadata.
    # The sealed loop does the same before any RNG draw (loop.py:203–217).
    current = initial_slice.copy()
    if modules.initialize is not None:
        current = modules.initialize(current)
    ProjectionEngine._validate_slice(current, "initialized initial_slice")
    if set(current["person_id"]) != set(initial_slice["person_id"]):
        raise AccountingIdentityError("initializer changed the starting IDs")
    if type(marital_step_handles_arrivals) is not bool:
        raise TypeError("marital_step_handles_arrivals must be a boolean")
    exact = type(modules.marital_core) in (
        ExitAwareMaritalStep,
        RecordedDeathMaritalStep,
    )
    if exact:
        current = exact_links(current)
        scheduled_entries = _exact_cohorts(scheduled_entries)
        if schedule_builder is not None:
            schedule_builder = _exact_builder(schedule_builder)
    # Match engine/loop.py:284–286, which canonicalizes years with entrants.
    current = current.sort_values("person_id", kind="stable").reset_index(
        drop=True
    )
    if current.empty:
        if start_year is None:
            raise ValueError("empty initial_slice requires start_year")
    else:
        years = current["year"].unique()
        if len(years) != 1 or (
            start_year is not None and years[0] != start_year
        ):
            raise ValueError("initial_slice must carry its starting year")
        start_year = int(years[0])
        if set(initial_slice["year"].unique()) != {start_year}:
            raise AccountingIdentityError(
                "initializer changed the starting year"
            )
    if end_year <= start_year:
        raise ValueError("OP1 requires at least one projected year")

    shared = prepare_scheduled_entries(
        current,
        frames=scheduled_entries,
        schedule_builder=schedule_builder,
        metadata=metadata,
        reserved_real_ids=reserved_real_ids,
    )
    record = shared[SCHEDULE_PROVENANCE_KEY]
    scheduled = bool(shared[SCHEDULED_ENTRIES_KEY])
    _require_schedule_record(
        record, scheduled=scheduled, kind=kind, families=families
    )
    if scheduled and not marital_step_handles_arrivals:
        _require_open_roster_step(modules.marital_core)
    require_known_spouses(shared[SCHEDULED_ENTRIES_KEY], current["person_id"])
    ledger = EventLedger() if ledger is None else ledger
    exit_step = _ExitAdapter(
        modules.mortality,
        ledger,
        emigration_hazard,
        _entry_year_check(record, shared[SCHEDULED_ENTRIES_KEY]),
    )
    marital_core = _bound(modules.marital_core, ledger)
    # Newcomers get what the marital step gives residents: a run whose step
    # widows nobody, or never reads departures, leaves them as scheduled.
    departures = type(marital_core) is ExitAwareMaritalStep
    inner = marital_core.inner if departures else marital_core
    widowing = type(inner) is RecordedDeathMaritalStep
    fertility = modules.fertility
    if type(marital_core) is ExitAwareMaritalStep:
        fertility = marital_core.adopting(fertility)
    # The accountants read only these columns (accounting.py:690–703;
    # accounting_history.py:152–159). Retain only their stock snapshots.
    stock_columns = ["person_id", "year", "weight"]
    run = Assembled(
        frame=current,
        start_year=start_year,
        shared=shared,
        ledger=ledger,
        modules=modules,
        stock=current[stock_columns].copy(),
        transitions=[],
        without_spouse=[],
        streams=adapter_streams,
    )

    def mortality(frame, context, rng):
        entries = shared[SCHEDULED_ENTRIES_KEY].get(context.year)
        if entries is not None:
            ledger.record(
                entries,
                year=context.year,
                kind=PopulationEventKind.SCHEDULED_ENTRY,
                entry_kind=ENTRY_KIND_IMMIGRANT,
            )
            frame, lines = settle_arrivals(
                frame,
                arrivals=entries["person_id"],
                ledger=ledger,
                year=context.year,
                widowing=widowing,
                departures=departures,
            )
            run.without_spouse.extend(lines)
        return exit_step(frame, context, rng)

    household_step = _fixed_stock(modules.household_composition)

    def close_period(frame, context, marital, rng):
        closing = household_step(frame, context, marital, rng)
        events = ledger.events_for_year(context.year)
        transition = AnnualTransition(
            opening_year=context.year - 1,
            closing_year=context.year,
            opening=run.stock,
            closing=closing[stock_columns].copy(),
            additions=tuple(
                event.as_accounting_event()
                for event in events
                if event.kind in ADDITION_KINDS
            ),
            exits=tuple(
                event.as_accounting_event()
                for event in events
                if event.kind not in ADDITION_KINDS
            ),
        )
        try:
            account = reconcile_period(
                run.stock,
                closing,
                opening_year=transition.opening_year,
                closing_year=transition.closing_year,
                additions=transition.additions,
                exits=transition.exits,
            )
        except PopulationAccountingError as error:
            raise AccountingIdentityError(str(error)) from error
        if account.weights.revaluation.total != 0:
            raise AccountingIdentityError("fixed person weights changed")
        run.transitions.append(transition)
        run.stock = transition.closing
        return closing

    # Every slot, the exit and birth adapters included, reads its context
    # through the run's stream binding; the loop's generators pass unchanged.
    streamed = adapter_streams.wrap
    run.modules = replace(
        modules,
        initialize=None,
        mortality=streamed(mortality),
        aging=streamed(_fixed_stock(modules.aging)),
        marital_core=streamed(_fixed_stock(marital_core, marital=True)),
        fertility=streamed(
            _keeping_marriages(BirthEntryAdapter(fertility, ledger))
        ),
        disability=streamed(_fixed_stock(modules.disability)),
        earnings=streamed(_fixed_stock(modules.earnings)),
        claiming=streamed(_fixed_stock(modules.claiming)),
        household_composition=streamed(close_period),
    )
    return run


def _project(
    initial_slice: pd.DataFrame,
    modules: PeriodModules,
    *,
    end_year: int,
    draw_index: int,
    start_year: int | None = None,
    scheduled_entries: Mapping[int, pd.DataFrame] | None = None,
    schedule_builder: (
        Callable[
            [SyntheticPersonIdAllocator],
            EntrantSchedule | Mapping[int, pd.DataFrame],
        ]
        | None
    ) = None,
    metadata: Mapping[str, Any] | None = None,
    emigration_hazard: EmigrationHazard | None = None,
    reserved_real_ids: Iterable[int] | None = None,
    marital_step_handles_arrivals: bool = False,
    families: str | None = None,
    kind: RunKind,
    scenario: str | None,
    rng_streams: RNGStreamMode = "direct",
) -> OpenPopulationResult:
    """Run the sealed loop and add up all years (design §§5.4, 7).

    :func:`assemble` prepares the run and says what it asks of the steps.
    """
    run = assemble(
        initial_slice,
        modules,
        end_year=end_year,
        draw_index=draw_index,
        start_year=start_year,
        scheduled_entries=scheduled_entries,
        schedule_builder=schedule_builder,
        metadata=metadata,
        emigration_hazard=emigration_hazard,
        reserved_real_ids=reserved_real_ids,
        marital_step_handles_arrivals=marital_step_handles_arrivals,
        families=families,
        kind=kind,
        scenario=scenario,
        rng_streams=rng_streams,
    )
    try:
        projection = ProjectionEngine(run.modules).project(
            run.frame,
            end_year=end_year,
            draw_index=draw_index,
            start_year=run.start_year,
            metadata=run.shared,
        )
        history = reconcile_history(
            run.transitions, identity_contract=SINGLE_PRESENCE_EPISODE
        )
    except PopulationAccountingError as error:
        raise AccountingIdentityError(str(error)) from error
    return OpenPopulationResult(
        projection=projection,
        accounting=history,
        events=tuple(run.ledger.events),
        start_year=run.start_year,
        horizon=end_year,
        kind=kind,
        scenario=scenario,
        rng_streams=run.streams.mode,
        rng_stream_class=run.streams.stream_class,
        sources={
            "schedule": deepcopy(run.shared[SCHEDULE_PROVENANCE_KEY]),
            "exit_law": _exit_law_sources(emigration_hazard),
        },
        arrivals_without_spouse=tuple(run.without_spouse),
    )


def run_production(
    initial_slice: pd.DataFrame,
    modules: PeriodModules,
    request: ProductionRequest,
    *,
    rng_streams: RNGStreamMode = "direct",
    invented_sources: bool = False,
    families: Literal["none"] | None = None,
    emigration_hazard: EmigrationHazard | None = None,
    reserved_real_ids: Iterable[int] | None = None,
    **kwargs: Any,
) -> OpenPopulationResult:
    """Execute the registered production horizon through the sealed loop.

    Every source has to be frozen: the exit law's, and the schedule's by its
    own record. ``invented_sources=True`` skips that check for tests and
    makes the result a ``"rehearsal"``. A schedule also has to say what
    became of the arrivals' families, unless ``families="none"`` says that
    they come without any. ``reserved_real_ids`` has no default: pass every
    ID of the source file, or ``()`` if nobody was left out.

    ``rng_streams="registry"`` serves the adapters from the loop's own
    registry, for differential checks; the default is identical and faster.
    A run that composes ``observe_mortality`` must pass
    ``rng_streams="registry"``: the observer refuses any other registry class
    (``mortality_observer.py:381``), and under the default that refusal is
    re-raised as ``IdOrStreamCollision``.
    """
    if type(request) is not ProductionRequest:
        raise TypeError("run_production requires a ProductionRequest")
    if type(invented_sources) is not bool:
        raise TypeError("invented_sources must be a boolean")
    if families not in (None, "none"):
        raise FamiliesUnstated('families must be "none" or left out')
    if not invented_sources:
        _require_frozen_hazard(emigration_hazard)
    return _project(
        initial_slice,
        modules,
        end_year=request.end_year,
        draw_index=request.draw_index,
        start_year=request.start_year,
        kind="rehearsal" if invented_sources else "production",
        scenario=request.scenario,
        rng_streams=rng_streams,
        families=families,
        emigration_hazard=emigration_hazard,
        reserved_real_ids=reserved_real_ids,
        **kwargs,
    )
