"""Settle arrivals and departures together inside one population run.

Follow ``docs/design/open_population.md`` §§3.1, 5.4 and 7. The arrivals to
schedule depend on how many of them leave in their first year, and that
chance depends on everybody at risk, arrivals included. For one year, in
persons, a donor has a share ``d`` of the donors' weight, a chance ``m`` of
dying and an annual risk ``r`` of leaving. The exit law's scale ``s`` gives an
annual chance ``q = min(1, s * r)``, and this year's arrivals face
``e = 1 - (1 - q) ** h`` with ``h`` the entry-year exit share. ``S`` sums
``d * (1 - m) * (1 - e)`` over the donors, and the weight ``W`` to schedule
sums ``C / S ** (1 - x)`` over the inflow components. More arrivals lower
``s`` and raise ``S``, so at most one ``W`` fits.

A run builds its whole schedule before its first draw, so ``run_joint``
repeats it. Each pass settles the first year whose scheduled weight doesn't
fit the people at risk, keeps that year's chances ``e`` and starts again.
They go to the schedule as they are, because an annual chance can round to
one although ``e`` doesn't. A year stands once the law's chances at the
scheduled weight need that weight, within a relative 1e-9. Every pass covers
the whole horizon, because newborns' stream positions follow
everybody scheduled. No draw may read a weight. Then settled years repeat
exactly, and the years with arrivals, plus one, are passes enough.

The law counts every leaver towards the outflow, even arrivals whom a control
counts only at year-end. Whether the published outflow does so is undecided.
Scheduled net migration exceeds inflow less outflow by ``W - C``, with ``C``
the year's whole inflow control: those who died or left before a control
counted them. The published outflow may not hold those who left, so
``run_joint`` refuses chances of leaving before a later count unless a test
accepts them. Totals are met in expectation; drawn totals differ from them by
luck. Passes before the last are no finished runs.

Donors are sorted by ``person_id`` before anybody gets a number, so the order
of their rows doesn't change a run.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from copy import deepcopy
from dataclasses import dataclass, field, replace
from typing import Any, Literal

import numpy as np
import pandas as pd

from populace_dynamics.engine.accounting import PopulationEventKind
from populace_dynamics.engine.entrant_schedule import (
    _OWNED_COLUMNS,
    EntrantSchedule,
)
from populace_dynamics.engine.loop import (
    PeriodContext,
    PeriodModules,
    SyntheticPersonIdAllocator,
)
from populace_dynamics.open_population.conventions import ComponentControls
from populace_dynamics.open_population.errors import OpenPopulationError
from populace_dynamics.open_population.exit_law import (
    AlignedExitLaw,
    ExitControlBeyondRiskSet,
)
from populace_dynamics.open_population.gates import GateRunRequest, run_gate
from populace_dynamics.open_population.harness import OpenPopulationResult
from populace_dynamics.open_population.inflow_controls import (
    Probability,
    TimingBridge,
    _donor_snapshot,
    _survival,
    inflow_schedule_builder,
)

#: Largest relative gap between a scheduled weight and the one it needs.
_SETTLED = 1e-9
#: Relative gap at which the search for a weight stops.
_SEARCHED = 1e-12
_DOUBLINGS = 64


class JointControlsUnreachable(OpenPopulationError):
    """Refuse a year whose arriving weight isn't shown to meet its controls."""

    code = "JOINT_CONTROLS_UNREACHABLE"


class JointTimingMismatch(OpenPopulationError):
    """Refuse a bridge and a law with different exit-timing conventions."""

    code = "JOINT_TIMING_MISMATCH"


class JointExitUnitUnsupported(OpenPopulationError):
    """Refuse unit averages, from which no arrival's own chance follows."""

    code = "JOINT_EXIT_UNIT_UNSUPPORTED"


class NetMigrationOpen(OpenPopulationError):
    """Refuse totals that count people who arrive and leave only once."""

    code = "NET_MIGRATION_OPEN"


class EntrantColumnRefused(OpenPopulationError):
    """Refuse a column that can't be carried, or a link that changes one."""

    code = "ENTRANT_COLUMN_REFUSED"


class JointRunNotSettled(OpenPopulationError):
    """Refuse a run whose earlier years change between passes."""

    code = "JOINT_RUN_NOT_SETTLED"


class _PassEnded(Exception):
    """Leave a pass whose schedule needs another weight."""


def _carried(donors: pd.DataFrame, column: str) -> pd.Series:
    """Copy one donor column, with integers in nullable storage."""
    values = donors[column].reset_index(drop=True)
    integral = pd.api.types.is_integer_dtype(values.dtype) or (
        values.dtype == object
        and pd.api.types.infer_dtype(values, skipna=True) == "integer"
    )
    if not integral:
        return values
    try:
        return values.astype("Int64")
    except (TypeError, ValueError, OverflowError) as error:
        raise EntrantColumnRefused(
            f"{column} holds integers outside signed int64"
        ) from error


@dataclass(frozen=True, eq=False)
class ArrivalPlan:
    """Name who may arrive, how many the totals count and how they die.

    ``controls`` hold resident inflow in thousands. ``death_chance(donors,
    year)`` gives each donor row the chance at ``entry_age`` that the run's
    own mortality step applies; nothing here can check that. It gets the
    donors sorted by ``person_id``, whatever their order here. Donor columns
    named in ``carried_columns``, such as ``parity``, go onto arrivals. An
    empty tuple carries nothing.

    ``link`` takes the schedule with these columns and returns one that also
    has households, spouses and parents. It may add columns and new entries
    of ``provenance``, but not change a column or an entry that it got, nor
    add something inside such an entry. The survival it finds there isn't
    settled yet. ``None`` means arrivals without households and relatives. The
    schedule's ``provenance["families"]`` then is ``"none"``.
    """

    donors: pd.DataFrame
    controls: ComponentControls
    bridge: TimingBridge
    death_chance: Probability
    carried_columns: tuple[str, ...]
    control_provenance: Mapping[str, Any]
    donor_provenance: Mapping[str, Any]
    link: Callable[[EntrantSchedule], EntrantSchedule] | None

    def __post_init__(self) -> None:
        for value, kind in (
            (self.donors, pd.DataFrame),
            (self.controls, ComponentControls),
            (self.bridge, TimingBridge),
        ):
            if not isinstance(value, kind):
                raise TypeError(f"an arrival plan needs {kind.__name__}")
        if self.link is not None and not callable(self.link):
            raise TypeError("link must be a function or None")
        if isinstance(self.carried_columns, str):
            raise TypeError("carried_columns must be a tuple of names")
        columns = tuple(self.carried_columns)
        for column in columns:
            if column not in self.donors:
                raise EntrantColumnRefused(f"the donors lack {column!r}")
            if column in _OWNED_COLUMNS:
                raise EntrantColumnRefused(f"the schedule writes {column}")
            if column == "household_id" or column.endswith("_person_id"):
                raise EntrantColumnRefused(
                    f"{column} would link an arrival to a donor's household "
                    "or family"
                )
        object.__setattr__(self, "carried_columns", columns)
        object.__setattr__(self, "donors", self.donors.copy(deep=True))


@dataclass(frozen=True, eq=False)
class JointRun:
    """Hold the settled run, its yearly account and its schedule.

    ``schedule`` is ``None`` without arrivals. It's the whole linked
    schedule, with the record of the totals. The
    ``mean_entry_year_survival`` in its ``provenance["timing_bridge"]`` uses
    the chances of leaving that the last pass applied. It's ``None`` for a
    year without arrivals if people can leave, because no arrival's chance is
    known then. Its ``frames`` can serve as a later run's
    ``scheduled_entries``. In ``years``, the columns of a flow that is
    switched off hold missing values, never 0.
    """

    population: OpenPopulationResult
    years: pd.DataFrame
    passes: int
    schedule: EntrantSchedule | None


@dataclass
class _Pass:
    """Hold what one pass scheduled, needed and expected."""

    schedule: EntrantSchedule | None = None
    needed: dict[int, float] = field(default_factory=dict)
    departures: dict[int, float] = field(default_factory=dict)


def _same(before: Any, after: Any) -> bool:
    """Compare two values and their types, down to the cells they hold."""
    if before is after:
        return True
    if isinstance(before, pd.Index) and isinstance(after, pd.Index):
        # A range and a list of the same labels say the same.
        return before.equals(after) and (
            list(map(type, before)) == list(map(type, after))
        )
    if type(before) is not type(after):
        return False
    if isinstance(before, Mapping):
        types = {key: type(key) for key in before}
        return types == {key: type(key) for key in after} and all(
            _same(value, after[key]) for key, value in before.items()
        )
    if isinstance(before, (list, tuple)):
        return len(before) == len(after) and all(map(_same, before, after))
    if isinstance(before, (np.ndarray, pd.api.extensions.ExtensionArray)):
        return (
            before.dtype == after.dtype
            and before.shape == after.shape
            and _same(before.tolist(), after.tolist())
        )
    if isinstance(before, pd.DataFrame):
        return (
            _same(before.columns, after.columns)
            and _same(before.index, after.index)
            and all(
                _same(before.iloc[:, i], after.iloc[:, i])
                for i in range(before.shape[1])
            )
        )
    if isinstance(before, pd.Series):
        if not before.equals(after) or not _same(before.index, after.index):
            return False
        # Values alone would take 1 for True in a column of objects.
        return before.dtype != object or (
            list(map(type, before)) == list(map(type, after))
        )
    try:
        if before == after or (before != before and after != after):
            return True
        told = type(before).__eq__ is not object.__eq__
    except (TypeError, ValueError):
        told = False
    # What can't say whether it's equal is compared by what it holds.
    return not told and _same(
        getattr(before, "__dict__", None), getattr(after, "__dict__", ())
    )


def _linked(
    link: Callable[[EntrantSchedule], EntrantSchedule],
    schedule: EntrantSchedule,
) -> EntrantSchedule:
    """Link a private copy and require all it held to stay as it was."""
    linked = link(deepcopy(schedule))
    if type(linked) is not EntrantSchedule:
        raise TypeError("link must return an EntrantSchedule")
    # The caller may keep what it returned and write to it later.
    linked = deepcopy(linked)
    for name, entry in schedule.provenance.items():
        if name not in linked.provenance or not _same(
            entry, linked.provenance[name]
        ):
            raise EntrantColumnRefused(
                f"link changed the schedule's record of {name!r}"
            )
    same = _same(schedule.alignment, linked.alignment) and (
        linked.frames.keys() == schedule.frames.keys()
    )
    for year, frame in schedule.frames.items() if same else ():
        written = list(frame)
        other = linked.frames[year]
        same = (
            same
            and set(written) <= set(other)
            and _same(frame, other[written])
        )
    if not same:
        raise EntrantColumnRefused(
            "link changed a column, a person or a total of the schedule"
        )
    return linked


@dataclass
class _Arrivals:
    """Schedule arrivals under the chances of leaving kept so far."""

    plan: ArrivalPlan
    years: tuple[int, ...]
    production: bool
    #: Each settled year's chance of leaving in it, in donor order.
    kept: dict[int, np.ndarray] = field(default_factory=dict)

    def __post_init__(self) -> None:
        # Check donors as the base builder does, before reading a column.
        donors = _donor_snapshot(self.plan.donors)
        donors = donors.sort_values("person_id", ignore_index=True)
        self.plan = replace(self.plan, donors=donors)
        # Match the shares that engine/entrant_schedule.py gives donors.
        weight = donors["weight"].to_numpy(dtype=np.float64)
        self.share = pd.Series(
            weight / weight[weight > 0].sum(), donors["person_id"].to_numpy()
        )
        # The kept chances are those of the entry year itself. With a share
        # of 1, the bridge takes a chance as it is.
        bridge = self.plan.bridge
        self.direct = replace(
            bridge, timing=replace(bridge.timing, entry_year_exit_share=1.0)
        )

    def _leaving(self, donors: pd.DataFrame, year: int) -> np.ndarray:
        return self.kept.get(year, np.zeros(len(donors)))

    def builder(
        self, current: _Pass
    ) -> Callable[[SyntheticPersonIdAllocator], EntrantSchedule]:
        """Bind this pass's chances and add the carried columns."""
        plan = self.plan
        build = inflow_schedule_builder(
            plan.donors,
            plan.controls,
            self.years,
            bridge=self.direct,
            mortality_probability=plan.death_chance,
            annual_exit_probability=self._leaving,
            control_provenance=plan.control_provenance,
            donor_provenance=plan.donor_provenance,
            production=self.production,
        )
        carried = pd.DataFrame(
            {
                name: _carried(plan.donors, name)
                for name in plan.carried_columns
            },
            index=range(len(plan.donors)),
        )
        rows = pd.Index(plan.donors["person_id"])

        def scheduled(allocator):
            schedule = build(allocator)
            record = schedule.provenance["timing_bridge"]
            record["entry_year_exit_share"] = (
                plan.bridge.timing.entry_year_exit_share
            )
            for cohort in schedule.frames.values():
                matched = carried.iloc[
                    rows.get_indexer(cohort["donor_person_id"])
                ]
                for name in carried:
                    cohort[name] = matched[name].array.copy()
            if plan.link is None:
                schedule.provenance["families"] = "none"
            else:
                schedule = _linked(plan.link, schedule)
            current.schedule = schedule
            return schedule

        return scheduled

    def needed(self, year: int, leaving: np.ndarray) -> float:
        """Return the arriving persons that these entry-year chances need."""
        return 1000 * self.direct.schedule_thousands(
            self.plan.donors,
            self.plan.controls,
            year,
            mortality_probability=self.plan.death_chance,
            annual_exit_probability=lambda donors, year: leaving,
        )

    def survival(self, year: int, leaving: np.ndarray) -> float:
        """Return the donors' mean chance to be there at the year's end."""
        return _survival(
            self.plan.donors,
            year,
            self.direct.timing,
            self.plan.death_chance,
            lambda donors, year: leaving,
        )

    def deaths(self, year: int) -> np.ndarray:
        """Return each donor's chance of dying in the year of arrival."""
        return np.asarray(
            list(self.plan.death_chance(self.plan.donors.copy(), year)),
            dtype=np.float64,
        )


@dataclass
class _JointHazard:
    """Settle a year's arrivals before the law gives anybody a chance."""

    law: AlignedExitLaw
    arrivals: _Arrivals | None
    current: _Pass

    def __call__(
        self, survivors: pd.DataFrame, context: PeriodContext
    ) -> np.ndarray:
        self._check(survivors, context)
        expected = self.law.expected_exits(survivors, context)
        self.current.departures[context.year] = float(sum(expected.values()))
        return self.law(survivors, context)

    def exit_unit_leads(
        self, survivors: pd.DataFrame, context: PeriodContext
    ) -> np.ndarray:
        """Keep the law's own units."""
        return self.law.exit_unit_leads(survivors, context)

    def validate_empty_risk_set(self, context: PeriodContext) -> None:
        """Settle arrivals who all died, then let the law refuse."""
        self._check(None, context)
        self.law.validate_empty_risk_set(context)
        self.current.departures[context.year] = 0.0

    def _check(
        self, survivors: pd.DataFrame | None, context: PeriodContext
    ) -> None:
        """End the pass unless the schedule holds the weight it needs."""
        if self.arrivals is None:
            return
        year = context.year
        schedule = self.current.schedule
        survival = schedule.provenance["timing_bridge"][
            "mean_entry_year_survival"
        ]
        cohort = schedule.frames.get(year)
        if cohort is None:
            self.current.needed[year] = 0.0
            survival[year] = None
            return
        scheduled = schedule.alignment[year]["target_weighted_persons"]
        if survivors is None:
            trial = None
            leaving = np.zeros(len(self.arrivals.plan.donors))
            needed = self.arrivals.needed(year, leaving)
        else:
            trial = _Trial(self.law, self.arrivals, survivors, cohort, context)
            leaving, needed = trial(scheduled)
        if not _fits(needed, scheduled):
            if trial is not None:
                leaving = self._settle(trial, year)
            self.arrivals.kept[year] = leaving
            raise _PassEnded
        self.current.needed[year] = needed
        # The weight can fit although the schedule was built with other
        # chances, for a control counts people on arrival whether they stay.
        survival[year] = self.arrivals.survival(year, leaving)

    def _settle(self, trial: _Trial, year: int) -> np.ndarray:
        """Find the chances under the least weight that covers its need."""
        nobody = np.zeros(len(self.arrivals.plan.donors))
        low, high = 0.0, self.arrivals.needed(year, nobody)
        for _ in range(_DOUBLINGS + 1):
            leaving, needed = trial(high)
            if needed is not None and needed <= high:
                break
            low, high = high, 2 * high
        else:
            raise JointControlsUnreachable(
                f"no arriving weight meets both controls in {year}"
            )
        while high - needed > _SEARCHED * high:
            middle = low + (high - low) / 2
            if not low < middle < high:
                break
            chances, wanted = trial(middle)
            if wanted is None or wanted > middle:
                low = middle
            else:
                high, leaving, needed = middle, chances, wanted
        if not _fits(needed, high):
            raise JointControlsUnreachable(
                f"the outflow in {year} needs at least {high} arriving "
                f"persons, and their chances of leaving need only {needed}"
            )
        # The schedule gets the needed weight, and the law asks again there.
        again = trial(needed)[1]
        if not _fits(again, needed):
            raise JointControlsUnreachable(
                f"so few arrivals stay in {year} that {needed} arriving "
                f"persons can't be confirmed; their chances need {again}"
            )
        return leaving


def _fits(needed: float | None, weight: float) -> bool:
    """Say whether a weight is the one that its own chances need."""
    return needed is not None and abs(needed - weight) <= _SETTLED * weight


class _Trial:
    """Ask the law for the donors' chances at one arriving weight."""

    def __init__(self, law, arrivals, survivors, cohort, context) -> None:
        self.law, self.arrivals, self.context = law, arrivals, context
        dead = cohort.loc[~cohort["person_id"].isin(survivors["person_id"])]
        # The law answers for a weightless row without counting it.
        table = survivors
        if len(dead):
            table = pd.concat([survivors, dead], ignore_index=True, sort=False)
        self.table = table.reset_index(drop=True)
        donor_of = cohort.set_index("person_id")["donor_person_id"]
        ids = self.table["person_id"]
        #: Table rows of this year's arrivals, living first.
        self.rows = np.flatnonzero(ids.isin(cohort["person_id"]))
        self.donors = donor_of.loc[ids.iloc[self.rows]].to_numpy(np.int64)
        self.living = self.rows < len(survivors)
        self.weights = self.table["weight"].to_numpy(dtype=np.float64).copy()
        self.shares = arrivals.share.loc[self.donors].to_numpy()

        pool = arrivals.plan.donors["person_id"].to_numpy()
        positions = pd.Index(pool).get_indexer(self.donors)
        self.positions = positions
        plan, year = arrivals.plan, context.year
        # Only a component counted after arrival divides by the survival.
        self.needs_stayers = any(
            plan.bridge.arrival_exposure[name] < 1
            for name in plan.controls.components()
        )
        self.can_live = arrivals.deaths(year)[positions] < 1

    def __call__(self, weight: float) -> tuple[np.ndarray, float | None]:
        """Return the donors' chances of leaving and the weight they need.

        ``None`` marks a trial that is too low to say: the outflow exceeds
        everybody at risk, or no arrival would stay.
        """
        leaving = np.zeros(len(self.arrivals.plan.donors))
        weights = self.weights.copy()
        weights[self.rows] = np.where(self.living, weight * self.shares, 0.0)
        try:
            chance = self.law(self.table.assign(weight=weights), self.context)
        except ExitControlBeyondRiskSet:
            return leaving, None
        leaving[self.positions] = chance[self.rows]
        stays = self.can_live & (leaving[self.positions] < 1)
        if self.needs_stayers and not stays.any():
            return leaving, None
        return leaving, self.arrivals.needed(self.context.year, leaving)


def _projected_years(
    initial_slice: pd.DataFrame, request: GateRunRequest
) -> tuple[int, ...]:
    """Read the years to project, by the harness's own rules."""
    if type(request) is not GateRunRequest:
        raise TypeError("run_joint requires a GateRunRequest")
    start = request.start_year
    if len(initial_slice):
        found = set(initial_slice["year"])
        if len(found) != 1 or (start is not None and found != {start}):
            raise ValueError("initial_slice must carry its starting year")
        start = int(found.pop())
    elif start is None:
        raise ValueError("empty initial_slice requires start_year")
    years = tuple(range(start + 1, request.horizon + 1))
    if not years:
        raise ValueError("a joint run requires at least one projected year")
    return years


def _account(
    population: OpenPopulationResult,
    settled: _Pass,
    arrivals: _Arrivals | None,
    law: AlignedExitLaw | None,
) -> pd.DataFrame:
    """Lay the audited flows beside the controls, a row a year."""
    kinds = PopulationEventKind
    died = {
        (event.year, event.person_id): event.weight
        for event in population.events
        if event.kind is kinds.DEATH
    }
    rows = []
    for period in population.accounting.periods:
        year = period.closing_year
        row: dict[str, Any] = {"year": year}
        for name, part, kind in (
            ("opening", None, None),
            ("births", "additions_by_kind", kinds.BIRTH),
            ("arrivals", "additions_by_kind", kinds.SCHEDULED_ENTRY),
            ("deaths", "exits_by_kind", kinds.DEATH),
            ("departures", "exits_by_kind", kinds.EMIGRATION),
            ("closing", None, None),
        ):
            for unit, totals in (
                ("people", period.counts),
                ("weight", period.weights),
            ):
                row[f"{name}_{unit}"] = (
                    getattr(totals, name)
                    if part is None
                    else getattr(totals, part)[kind.value]
                )
        missing = float("nan")
        row["inflow_control"] = row["outflow_control"] = missing
        row["arriving_weight_needed"] = row["expected_departures"] = missing
        row["arrival_deaths_expected"] = missing
        row["arrival_deaths_drawn"] = missing
        if law is not None:
            row["outflow_control"] = 1000 * law.controls.total(year)
            row["expected_departures"] = settled.departures[year]
        if arrivals is not None:
            schedule = settled.schedule
            row["inflow_control"] = 1000 * arrivals.plan.controls.total(year)
            # Without departures, deaths alone set the scheduled weight.
            row["arriving_weight_needed"] = settled.needed.get(
                year, schedule.alignment[year]["target_weighted_persons"]
            )
            expected = drawn = 0.0
            cohort = schedule.frames.get(year)
            if cohort is not None:
                chances = pd.Series(
                    arrivals.deaths(year),
                    arrivals.plan.donors["person_id"].to_numpy(),
                )
                expected = float(
                    (
                        cohort["weight"].to_numpy(dtype=np.float64)
                        * chances.loc[
                            cohort["donor_person_id"].to_numpy(np.int64)
                        ].to_numpy()
                    ).sum()
                )
                drawn = float(
                    sum(
                        died.get((year, person), 0.0)
                        for person in cohort["person_id"]
                    )
                )
            row["arrival_deaths_expected"] = expected
            row["arrival_deaths_drawn"] = drawn
        rows.append(row)
    return pd.DataFrame(rows)


def run_joint(
    initial_slice: pd.DataFrame,
    make_modules: Callable[[], PeriodModules],
    request: GateRunRequest,
    *,
    arrivals: ArrivalPlan | None,
    exit_law: AlignedExitLaw | None,
    production: bool,
    reserved_real_ids: Iterable[int],
    net_migration_open: Literal["accepted_for_a_test"] | None = None,
    metadata: Mapping[str, Any] | None = None,
    rng_streams: Literal["registry", "direct"] = "direct",
) -> JointRun:
    """Run births, deaths, arrivals and departures to both migration totals.

    ``make_modules()`` must return fresh modules for each pass, because a step
    can keep state. ``None`` for ``arrivals`` or ``exit_law`` switches that
    flow off. The controls must hold every projected year.

    ``production`` requires frozen sources behind both flows. Pass every id of
    the source file as ``reserved_real_ids``, or ``()`` if nobody was left out.
    ``net_migration_open="accepted_for_a_test"`` lets arrivals face the entry
    year's exit although a control counts them only later. A production run
    can't accept that.
    """
    if type(production) is not bool:
        raise TypeError("production must be a bool")
    if arrivals is not None and type(arrivals) is not ArrivalPlan:
        raise TypeError("arrivals must be an ArrivalPlan or None")
    if exit_law is not None and not isinstance(exit_law, AlignedExitLaw):
        raise TypeError("exit_law must be an AlignedExitLaw or None")
    years = _projected_years(initial_slice, request)
    for part in (arrivals, exit_law):
        if part is not None:
            for year in years:
                part.controls.for_year(year)
    passes = 1
    if arrivals is not None and exit_law is not None:
        if arrivals.bridge.timing != exit_law.timing:
            raise JointTimingMismatch(
                "the timing bridge and the exit law hold different "
                "exit-timing conventions"
            )
        if (
            exit_law.units.unit_column is not None
            and exit_law.timing.entry_year_exit_share > 0
        ):
            raise JointExitUnitUnsupported(
                "a unit's average hides the chance of each arrival in it"
            )
        late = sorted(
            name
            for name in arrivals.controls.components()
            if arrivals.bridge.arrival_exposure.get(name, 1) < 1
        )
        accepted = not production and (
            net_migration_open == "accepted_for_a_test"
        )
        if late and exit_law.timing.entry_year_exit_share > 0 and not accepted:
            raise NetMigrationOpen(
                f"{late} count people after arrival, while the outflow also "
                "counts those who left before; net migration would exceed "
                "inflow less outflow"
            )
        passes += sum(arrivals.controls.total(year) > 0 for year in years)

    if production and exit_law is not None:
        exit_law.require_frozen()

    # An iterator would be empty from the second pass on.
    reserved = tuple(reserved_real_ids)
    plan = None if arrivals is None else _Arrivals(arrivals, years, production)
    for number in range(1, passes + 1):
        current = _Pass()
        try:
            population = run_gate(
                initial_slice,
                make_modules(),
                request,
                schedule_builder=(
                    None if plan is None else plan.builder(current)
                ),
                emigration_hazard=(
                    None
                    if exit_law is None
                    else _JointHazard(exit_law, plan, current)
                ),
                reserved_real_ids=reserved,
                metadata=metadata,
                rng_streams=rng_streams,
            )
        except _PassEnded:
            continue
        return JointRun(
            population=population,
            years=_account(population, current, plan, exit_law),
            passes=number,
            schedule=current.schedule,
        )
    raise JointRunNotSettled(
        f"{passes} passes left a year unsettled, so earlier years changed "
        "between passes; no draw may read a weight"
    )
