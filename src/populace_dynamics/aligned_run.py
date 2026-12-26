"""Run the same people twice: as drawn, and moved towards outside totals.

Follow ``docs/design/open_population.md`` §§3.1, 5.3, 5.4, 6.4 and 7. The
unaligned run is a plain production run, and gates keep scoring it. The
aligned run replaces two steps. ``open_population/alignment.py`` chooses who
leaves and who gives birth, by whole units at fixed weights, from the model's
own chances and uniforms. It moves births and departures to the closest
attainable ranked prefix, which can miss a total by part of a unit. Deaths and arrivals are never chosen, but they can
differ after the first year with a target, because other people are then
alive. A chosen departure stays a departure, so it makes nobody a widow.

This module isn't part of the gate's import closure. It publishes both runs'
totals, every choice and every person whose event a choice changed. It sets
no limit on how far a run may move and claims no agreement with an official
total. Targets here count weighted persons.

A newborn's draws follow their place in the list of IDs, so one birth more
can change whether another newborn dies. ``child_deaths`` shows the deaths
of children born in either run apart, for that reason.

An event can change its own label, as a birth changes the mother's number of
births. A year with a target for the margin refuses that, because the target
counts one label and the finished run shows another. Every other year counts
it in ``stratum_changes``.

Departures drawn from ``AlignedExitLaw`` already meet that law's controls in
expectation, category by category. So the emigration rule has to give the
law's own category for everybody at risk, and a known target has to be the
law's own control. Otherwise a cell could pass its check with the people of
another category. Both are refused by name.

Before production starts, the runner asks a ``LiveRosterFertility`` about
each cohort of girls who will turn 15 in the run, and refuses a step that
skips one. In a rehearsal only the step's own refusals count.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from copy import copy
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import Any, Literal, NamedTuple

import numpy as np
import pandas as pd

from populace_dynamics.engine.accounting import PopulationEventKind
from populace_dynamics.engine.entrant_schedule import (
    ENTRY_KIND_BIRTH,
    ENTRY_KIND_COLUMN,
    EntrantSchedule,
)
from populace_dynamics.engine.loop import (
    MaritalStepResult,
    PeriodContext,
    PeriodModules,
)
from populace_dynamics.engine.rng import ProjectionModule
from populace_dynamics.models.family_transitions.components.fertility import (
    FERTILITY_AGE_LO,
)
from populace_dynamics.open_population.alignment import (
    TargetBundle,
    _Selection,
    check_fidelity,
    compare_tables,
    complete_table,
    select_units,
)
from populace_dynamics.open_population.conventions import (
    OUT_OF_DOMAIN_COLUMNS,
    PARITY_COLUMN,
)
from populace_dynamics.open_population.errors import (
    IdOrStreamCollision,
    OpenPopulationError,
)
from populace_dynamics.open_population.exit_law import (
    AlignedExitLaw,
    ExitCategoryInvalid,
    _label,
)
from populace_dynamics.open_population.exits import (
    EMIGRATION_STREAM_TAG,
    EmigrationHazard,
    _draw_ids,
)
from populace_dynamics.open_population.harness import (
    OpenPopulationResult,
    ProductionRequest,
    SourcesNotFrozen,
    run_production,
)
from populace_dynamics.open_population.live_fertility import (
    LiveRosterFertility,
)
from populace_dynamics.open_population.marital_merge import (
    settle_marital_state,
)
from populace_dynamics.open_population.schedule import (
    ScheduleBuilder,
    _frames,
)
from populace_dynamics.open_population.streams import DirectRNGStreams

#: Each margin and the event that counts towards it.
_KINDS = {
    "births": PopulationEventKind.BIRTH,
    "emigration": PopulationEventKind.EMIGRATION,
    "deaths": PopulationEventKind.DEATH,
    "immigration": PopulationEventKind.SCHEDULED_ENTRY,
}
_MARGIN_OF = {kind: margin for margin, kind in _KINDS.items()}
_TOTALS = ("margin", "year", "stratum", "total")
_CANDIDATES = (
    "unit_id",
    "stratum",
    "weight",
    "contribution",
    "probability",
    "uniform",
)
_DISPLACED = (
    "margin",
    "year",
    "person_id",
    "unit_id",
    "stratum",
    "weight",
    "direction",
)
_CHILD_DEATHS = ("run", "year", "stratum", "people", "total")
_NOT_ASKED = OUT_OF_DOMAIN_COLUMNS["fertility"]
_STRATUM_CHANGES = (
    "margin",
    "year",
    "chosen_as",
    "finished_as",
    "people",
    "total",
)
#: The largest uniform. No chance below 1 exceeds it.
_NEVER = float(np.nextafter(1.0, 0.0))

Rule = Callable[[pd.DataFrame, int], Sequence[str]]


class MarginNotAlignable(OpenPopulationError):
    """Refuse a target for a step that this run can't choose in."""

    code = "MARGIN_NOT_ALIGNABLE"


class AlignmentCoverage(OpenPopulationError):
    """Refuse targets or a grid that don't cover the projected years."""

    code = "ALIGNMENT_COVERAGE"


class UnitSpansStrata(OpenPopulationError):
    """Refuse a unit whose members have different labels."""

    code = "UNIT_SPANS_STRATA"


class StratumChanged(OpenPopulationError):
    """Refuse a targeted event that changes its label, or one that's lost."""

    code = "STRATUM_CHANGED"


class CategoriesDiffer(OpenPopulationError):
    """Refuse labels or targets that aren't the exit law's own."""

    code = "CATEGORIES_DIFFER"


class LaterGirlsNotAsked(OpenPopulationError):
    """Refuse a run whose own girls grow up and can't have children."""

    code = "LATER_GIRLS_NOT_ASKED"


class CertainBirthWithheld(OpenPopulationError):
    """Refuse to withhold a birth of probability 1."""

    code = "CERTAIN_BIRTH_WITHHELD"


class ReplayInputsDiffer(OpenPopulationError):
    """Refuse two runs that differ before any choice could move them."""

    code = "REPLAY_INPUTS_DIFFER"


class MarginReadout(OpenPopulationError):
    """Refuse an event without a row, or rows without a label each."""

    code = "MARGIN_READOUT"


@dataclass(frozen=True, eq=False)
class RunInputs:
    """Hold what one production run takes besides its request.

    ``reserved_real_ids`` holds every ID of the source file, or ``()`` if
    nobody was left out. ``invented_sources`` says whether the sources are
    invented, which makes both results and the pair a rehearsal. If they
    aren't, targets have to come from a frozen source. ``families`` and
    ``marital_step_handles_arrivals`` go to ``run_production`` as they are.
    """

    initial_slice: pd.DataFrame
    modules: PeriodModules
    reserved_real_ids: Iterable[int]
    invented_sources: bool
    emigration_hazard: EmigrationHazard | None = None
    scheduled_entries: Mapping[int, pd.DataFrame] | None = None
    schedule_builder: ScheduleBuilder | None = None
    metadata: Mapping[str, Any] | None = None
    families: Literal["none"] | None = None
    marital_step_handles_arrivals: bool = False


@dataclass(frozen=True, eq=False)
class AlignedPair:
    """Publish both runs, the choices between them and what moved.

    ``choices`` and ``fidelity`` are keyed by margin and year. Both tables
    count every death, and ``child_deaths`` repeats those of children born
    in the same run. ``stratum_changes`` counts the aligned run's chosen
    events that have another label in the finished run, with ``total`` in
    weighted persons. ``rehearsal`` is true if the sources are invented.
    """

    unaligned: OpenPopulationResult
    aligned: OpenPopulationResult
    choices: Mapping[tuple[str, int], _Selection]
    unaligned_table: pd.DataFrame
    aligned_table: pd.DataFrame
    displacement: Mapping[str, Any]
    fidelity: Mapping[tuple[str, int], pd.DataFrame]
    displaced: pd.DataFrame
    child_deaths: pd.DataFrame
    stratum_changes: pd.DataFrame
    rehearsal: bool


def _labels(
    rules: Mapping[str, Rule], margin: str, rows: pd.DataFrame, year: int
) -> list[str]:
    """Apply one rule to a private copy and require a label a row."""
    rule = rules.get(margin)
    if not callable(rule):
        raise MarginReadout(f"no rule for {margin}")
    rows = rows.reset_index(drop=True).copy(deep=True)
    raw = rule(rows.copy(deep=True), year)
    if (
        isinstance(raw, (str, bytes, Mapping))
        or not (isinstance(raw, Sequence) or getattr(raw, "ndim", None) == 1)
        or len(raw) != len(rows)
        or (isinstance(raw, pd.Series) and not raw.index.equals(rows.index))
    ):
        raise MarginReadout(f"the {margin} rule needs one label a row")
    labels = list(raw)
    if not all(isinstance(each, str) and each.strip() for each in labels):
        raise MarginReadout(f"the {margin} rule gave a label without text")
    return [str(each) for each in labels]


class _Event(NamedTuple):
    margin: str
    year: int
    stratum: str
    weight: float
    #: The mother for a birth, otherwise the person who enters or leaves.
    person: int


def _join(opening: pd.DataFrame, cohort: pd.DataFrame | None) -> pd.DataFrame:
    """Append a year's entrants as engine/loop.py:271-286 does."""
    if cohort is None:
        return opening
    joined = pd.concat([opening, cohort], ignore_index=True, sort=False)
    return joined.sort_values("person_id", kind="stable")


def _readout(
    result: OpenPopulationResult,
    cohorts: Mapping[int, pd.DataFrame],
    rules: Mapping[str, Rule],
) -> list[_Event]:
    """Label each declared event by the row that it happened to."""
    entrants = _frames(cohorts)
    slices = result.projection.slices
    grouped: dict[tuple[int, str], list] = {}
    for event in result.events:
        margin = _MARGIN_OF.get(event.kind)
        if margin is None:
            raise MarginReadout(f"no margin counts {event.kind.value}")
        grouped.setdefault((event.year, margin), []).append(event)
    read = []
    for (year, margin), events in sorted(grouped.items()):
        i = year - result.start_year
        if margin == "births":
            rows = slices[i]
            parents = rows.get("parent_person_id")
            if parents is None:
                raise MarginReadout("the closing slice names no mothers")
            mother_of = dict(zip(rows["person_id"], parents, strict=True))
            people = [mother_of.get(event.person_id) for event in events]
            rows = rows.loc[rows["person_id"].isin(set(_known(people)))]
        else:
            cohort = result.arrivals_at_exit.get(
                (year, _KINDS[margin]), entrants.get(year)
            )
            rows = _join(slices[i - 1], cohort)
            people = [event.person_id for event in events]
        label = dict(
            zip(
                rows["person_id"],
                _labels(rules, margin, rows, year),
                strict=True,
            )
        )
        for event, person in zip(events, people, strict=True):
            if pd.isna(person) or person not in label:
                raise MarginReadout(
                    f"a {margin} event in {year} has no row to label"
                )
            read.append(
                _Event(margin, year, label[person], event.weight, int(person))
            )
    return read


def _known(people: Iterable[object]) -> list[object]:
    return [person for person in people if not pd.isna(person)]


def _sum(events: Iterable[_Event]) -> pd.DataFrame:
    """Add each cell's weights once, correctly rounded."""
    cells: dict[tuple[str, int, str], list[float]] = {}
    for event in events:
        cells.setdefault(event[:3], []).append(event.weight)
    return pd.DataFrame(
        [(*key, math.fsum(cells[key])) for key in sorted(cells)],
        columns=list(_TOTALS),
    )


def margin_totals(
    result: OpenPopulationResult,
    cohorts: Mapping[int, pd.DataFrame],
    rules: Mapping[str, Rule],
) -> pd.DataFrame:
    """Return margin, year, stratum and total in weighted persons.

    Causes and weights come from the run's declared events. ``cohorts`` hold
    each year's entrants. A rule labels the year's opening slice with its
    entrants as each exit step saw them. Births use the mothers in the
    closing slice. The table omits cells without events.
    ``complete_table`` fills those cells.
    """
    return _sum(_readout(result, cohorts, rules))


class _Member(NamedTuple):
    """Hold one person whom a choice could move, with the unit's outcome."""

    person: int
    unit: int
    stratum: str
    weight: float


@dataclass
class _Choices:
    """Collect one run's choices with the people behind each unit."""

    rules: Mapping[str, Rule]
    bundle: TargetBundle
    selections: dict[tuple[str, int], _Selection] = field(default_factory=dict)
    members: dict[tuple[str, int], list[_Member]] = field(default_factory=dict)

    def choose(
        self,
        margin: str,
        context: PeriodContext,
        members: list[_Member],
        chances: Mapping[int, tuple[float, float]],
    ) -> set[int]:
        """Return the chosen units, given each unit's chance and uniform."""
        units: dict[int, list[_Member]] = {}
        for member in members:
            units.setdefault(member.unit, []).append(member)
        rows = []
        for unit, people in units.items():
            weight = math.fsum(person.weight for person in people)
            rows.append(
                (unit, people[0].stratum, weight, weight, *chances[unit])
            )
        key = margin, context.year
        selection = select_units(
            pd.DataFrame(rows, columns=list(_CANDIDATES)),
            margin=margin,
            year=context.year,
            draw_index=context.draw_index,
            bundle=self.bundle,
        )
        self.selections[key], self.members[key] = selection, members
        outcomes = selection.outcomes
        return set(outcomes.loc[outcomes["aligned"], "unit_id"])


def _with_fixed_categories(law: AlignedExitLaw) -> AlignedExitLaw:
    """Give the law and its check the same answer for each year's roster.

    Both callers pass rows in person ID order. Freeze the labels before
    handing them back, keeping the exit law's index and shape checks.
    """
    rule = law.categories
    answers: dict[int, tuple[tuple[int, ...], tuple[str, ...]]] = {}

    def categories(
        rows: pd.DataFrame, context: PeriodContext
    ) -> tuple[str, ...]:
        year = context.year
        people = tuple(rows["person_id"])
        if year in answers:
            previous, labels = answers[year]
            if people != previous:
                raise CategoriesDiffer(f"different people at risk in {year}")
            return labels

        raw = rule.category_of(rows.copy(deep=True), context)
        if isinstance(raw, (str, Mapping)) or not (
            isinstance(raw, Sequence) or getattr(raw, "ndim", None) == 1
        ):
            raise ExitCategoryInvalid("supply one label per survivor")
        if isinstance(raw, pd.Series) and (
            not pd.api.types.is_integer_dtype(raw.index.dtype)
            or not raw.index.equals(rows.index)
        ):
            raise ExitCategoryInvalid("keep the ordered integer index")
        labels = tuple(_label(value) for value in raw)
        if len(labels) != len(people) or any(
            label not in rule.components_by_category for label in labels
        ):
            raise ExitCategoryInvalid("need one declared label per survivor")
        answers[year] = people, labels
        return labels

    return replace(law, categories=replace(rule, category_of=categories))


def _check_categories(
    law: AlignedExitLaw,
    survivors: pd.DataFrame,
    labels: list[str],
    context: PeriodContext,
) -> None:
    """Compare the report's labels with the categories that size the law."""
    ids = survivors["person_id"].to_numpy()
    order = np.argsort(ids)
    # The law labels the same rows in the same order (exit_law.py:_solve).
    rows = survivors.iloc[order].reset_index(drop=True)
    own = list(law.categories.category_of(rows, context))
    given = [labels[i] for i in order]
    if len(own) != len(given):
        raise CategoriesDiffer("the exit law's rule lost its rows")
    for person, category, label in zip(ids[order], own, given, strict=True):
        if category != label:
            raise CategoriesDiffer(
                f"person {person} is in {label!r} in the report and in "
                f"{category!r} in the exit law of {context.year}"
            )


@dataclass
class _AlignedHazard:
    """Let whole units leave by choice instead of by draw.

    The inner hazard and its units are asked once a year. The harness asks
    for the units again after the choice and gets the same checked ones.
    """

    inner: EmigrationHazard
    choices: _Choices
    #: The year and people last chosen from, with everybody's lead.
    _asked: tuple[int, list[int], np.ndarray] | None = None

    def __post_init__(self) -> None:
        if isinstance(self.inner, AlignedExitLaw):
            self.inner = _with_fixed_categories(self.inner)

    def require_frozen(self) -> None:
        """Pass on the inner law's own check of its sources."""
        require = getattr(self.inner, "require_frozen", None)
        if not callable(require):
            raise SourcesNotFrozen("the exit law doesn't name its sources")
        require()

    @property
    def sources(self) -> Any:
        """Name the inner law's sources, or None as the harness expects."""
        return getattr(self.inner, "sources", None)

    def __call__(
        self, survivors: pd.DataFrame, context: PeriodContext
    ) -> np.ndarray:
        chance = np.asarray(
            self.inner(survivors.copy(deep=True), context), dtype=np.float64
        )
        if (
            chance.shape != (len(survivors),)
            or not np.isfinite(chance).all()
            or ((chance < 0) | (chance > 1)).any()
        ):
            # The harness refuses these by name (exits.py:_ExitAdapter).
            return chance
        leads = [
            int(lead)
            for lead in _draw_ids(self.inner, survivors, context, chance)
        ]
        self._asked = (
            context.year,
            survivors["person_id"].tolist(),
            np.array(leads, dtype=np.int64),
        )
        labels = _labels(
            self.choices.rules, "emigration", survivors, context.year
        )
        if isinstance(self.inner, AlignedExitLaw):
            _check_categories(self.inner, survivors, labels, context)
        members = [
            _Member(int(person), lead, label, float(weight))
            for person, lead, label, weight in zip(
                survivors["person_id"],
                leads,
                labels,
                survivors["weight"],
                strict=True,
            )
        ]
        label_of: dict[int, str] = {}
        for member in members:
            if label_of.setdefault(member.unit, member.stratum) != (
                member.stratum
            ):
                raise UnitSpansStrata(
                    f"an exit unit in {context.year} has different labels"
                )
        streams = DirectRNGStreams(
            context.rng_registry.draw_index, context.rng_registry.n_periods
        )
        chances = {}
        for lead, probability in zip(leads, chance.tolist(), strict=True):
            if lead in chances:
                continue
            if lead not in context.person_ordinals:
                raise IdOrStreamCollision(
                    "emigration survivor has no projection RNG ordinal"
                )
            uniform = streams.tagged_child_generator(
                context.period_index,
                ProjectionModule.MORTALITY,
                EMIGRATION_STREAM_TAG,
                context.person_ordinals[lead],
            ).random()
            chances[lead] = probability, float(uniform)
        chosen = self.choices.choose("emigration", context, members, chances)
        # Who does what they were drawn to do keeps their own chance: the
        # harness compares newcomers' chances with those of the schedule.
        applied = {}
        for lead, (probability, uniform) in chances.items():
            leaves = lead in chosen
            kept = (uniform < probability) is leaves
            applied[lead] = probability if kept else float(leaves)
        return np.array([applied[lead] for lead in leads])

    def exit_unit_leads(
        self, survivors: pd.DataFrame, context: PeriodContext
    ) -> Sequence[int]:
        """Return the units that this year's choice was made from."""
        year, people, leads = self._asked or (None, [], None)
        if year != context.year or people != survivors["person_id"].tolist():
            raise IdOrStreamCollision(
                f"the units of {context.year} weren't the ones chosen from"
            )
        return leads.copy()

    def validate_empty_risk_set(self, context: PeriodContext) -> None:
        """Choose from nobody, which refuses a positive target."""
        inner = getattr(self.inner, "validate_empty_risk_set", None)
        if inner is not None:
            inner(context)
        self.choices.choose("emigration", context, [], {})


def _with_draws(
    step: LiveRosterFertility, draws: Callable
) -> LiveRosterFertility:
    """Copy a step with other draws and the chances that it was built with.

    ``dataclasses.replace`` would build it again from the source, which
    somebody may have changed since.
    """
    other = copy(step)
    object.__setattr__(other, "draws", draws)
    return other


@dataclass
class _AlignedFertility:
    """Let women give birth by choice instead of by draw."""

    inner: LiveRosterFertility
    choices: _Choices

    def __call__(
        self,
        frame: pd.DataFrame,
        context: PeriodContext,
        marital: MaritalStepResult,
        rng: np.random.Generator,
    ) -> pd.DataFrame:
        step, drawn = self.inner, {}
        # Label the women as the step will leave them, wedding included.
        frame = settle_marital_state(frame, context, marital)

        def watch(ids: np.ndarray, _: PeriodContext) -> np.ndarray:
            uniforms = step._uniforms(ids, context)
            drawn.update(zip(ids.tolist(), uniforms.tolist(), strict=True))
            return uniforms

        _with_draws(step, watch).generate_events(frame, context)
        women = list(drawn)
        chance = dict(
            zip(women, self._chances(frame, context, women), strict=True)
        )
        labels = _labels(self.choices.rules, "births", frame, context.year)
        rows = {
            int(person): (label, float(weight))
            for person, label, weight in zip(
                frame["person_id"], labels, frame["weight"], strict=True
            )
        }
        chosen = self.choices.choose(
            "births",
            context,
            [_Member(woman, woman, *rows[woman]) for woman in women],
            {woman: (chance[woman], drawn[woman]) for woman in women},
        )
        if any(chance[woman] == 1 and woman not in chosen for woman in women):
            raise CertainBirthWithheld(
                f"a target in {context.year} would withhold a certain birth"
            )

        def decide(ids: np.ndarray, _: PeriodContext) -> np.ndarray:
            return np.array(
                [0.0 if int(woman) in chosen else _NEVER for woman in ids],
                dtype=np.float64,
            )

        return _with_draws(step, decide)(frame, context, marital, rng)

    def _chances(
        self, frame: pd.DataFrame, context: PeriodContext, women: list[int]
    ) -> list[float]:
        """Ask the step for its own chances (live_fertility.py)."""
        if not women:
            return []
        rows = frame.set_index("person_id").loc[women]
        born = np.array([int(year) for year in rows["birth_year"]])
        parity = np.array([int(count) for count in rows[PARITY_COLUMN]])
        return self.inner._probabilities(
            context.year - born, parity, born // 10 * 10
        ).tolist()


def _run(
    inputs: RunInputs, request: ProductionRequest, rng_streams: str
) -> tuple[OpenPopulationResult, dict[int, pd.DataFrame]]:
    """Run production and keep the entrants that it scheduled."""
    cohorts = _frames(inputs.scheduled_entries or {})
    builder = inputs.schedule_builder

    def keep(allocator):
        built = builder(allocator)
        frames = built.frames if isinstance(built, EntrantSchedule) else built
        cohorts.update(_frames(frames))
        return built

    result = run_production(
        inputs.initial_slice,
        inputs.modules,
        request,
        rng_streams=rng_streams,
        emigration_hazard=inputs.emigration_hazard,
        scheduled_entries=inputs.scheduled_entries,
        schedule_builder=None if builder is None else keep,
        metadata=inputs.metadata,
        reserved_real_ids=inputs.reserved_real_ids,
        invented_sources=inputs.invented_sources,
        families=inputs.families,
        marital_step_handles_arrivals=inputs.marital_step_handles_arrivals,
    )
    return result, cohorts


def _snapshot(inputs: object) -> RunInputs:
    """Fix the parts of one call that a run or an iterator could use up."""
    if type(inputs) is not RunInputs:
        raise TypeError("make_inputs must return RunInputs")
    if type(inputs.invented_sources) is not bool:
        raise TypeError("invented_sources must be a bool")
    return replace(
        inputs,
        initial_slice=inputs.initial_slice.copy(deep=True),
        reserved_real_ids=tuple(inputs.reserved_real_ids),
    )


def _equal(one: pd.DataFrame, other: pd.DataFrame) -> bool:
    try:
        pd.testing.assert_frame_equal(one, other, check_exact=True)
    except AssertionError:
        return False
    return True


def _by_person(frame: pd.DataFrame) -> pd.DataFrame:
    """Order people as the harness does before it starts."""
    return frame.sort_values("person_id", kind="stable").reset_index(drop=True)


def _start(inputs: RunInputs, request: ProductionRequest) -> int:
    if len(inputs.initial_slice):
        return int(inputs.initial_slice["year"].iloc[0])
    if request.start_year is None:
        raise ValueError("empty initial_slice requires start_year")
    return request.start_year


def _check_coverage(
    inputs: RunInputs,
    request: ProductionRequest,
    bundle: TargetBundle,
    grid: pd.DataFrame,
) -> None:
    """Refuse years, cells and margins outside the run before any draw."""
    years = range(_start(inputs, request) + 1, request.end_year + 1)
    cells = complete_table(grid, _sum([]))
    held = {
        (margin, year, label): available
        for margin, year, label, available in zip(
            cells["margin"],
            cells["year"],
            cells["stratum"],
            cells["available"],
            strict=True,
        )
    }
    for target in bundle.targets:
        if target.year not in years:
            raise AlignmentCoverage(f"target year {target.year} isn't run")
        if target.key not in held:
            raise AlignmentCoverage(f"the grid lacks target {target.key}")
        if target.total is not None and not held[target.key]:
            raise AlignmentCoverage(
                f"the grid marks target {target.key} unavailable"
            )
    outside = sorted({year for _, year, _ in held} - set(years))
    if outside:
        raise AlignmentCoverage(f"grid years {outside} aren't run")
    present = {(margin, year) for margin, year, _ in held}
    for year in years:
        for margin in _KINDS:
            if (margin, year) not in present:
                raise AlignmentCoverage(f"the grid lacks {margin} in {year}")


def _check_steps(inputs: RunInputs, bundle: TargetBundle) -> None:
    for target in bundle.targets:
        if target.margin == "births":
            held = isinstance(inputs.modules.fertility, LiveRosterFertility)
            step = "a LiveRosterFertility step"
        else:
            held = inputs.emigration_hazard is not None
            step = "an emigration hazard"
        if not held:
            raise MarginNotAlignable(f"{target.key} needs {step}")
    if isinstance(inputs.emigration_hazard, AlignedExitLaw):
        _check_controls(inputs.emigration_hazard, bundle)


def _check_controls(law: AlignedExitLaw, bundle: TargetBundle) -> None:
    """Refuse a target for departures that isn't the law's own control."""
    groups = law.categories.components_by_category
    for target in bundle.targets:
        if target.margin != "emigration":
            continue
        if target.stratum not in groups:
            raise CategoriesDiffer(
                f"the exit law has no category {target.stratum!r}"
            )
        if target.total is None:
            continue
        thousands = law.controls.for_year(target.year)
        names = groups[target.stratum]
        own = 1000 * math.fsum(thousands[name] for name in names)
        # Allow for a total that was added up in another order.
        if not math.isclose(target.total, own, rel_tol=1e-12):
            raise CategoriesDiffer(
                f"the target {target.key} is {target.total}, and the exit "
                f"law's control is {own}"
            )


def _check_later_girls(inputs: RunInputs, request: ProductionRequest) -> None:
    """Ask the fertility step about girls born in the run, before it starts.

    For each year of birth that leads to 15 within the run, show the step
    one such girl in that year and see whether it draws for her.
    """
    step = inputs.modules.fertility
    if inputs.invented_sources or not isinstance(step, LiveRosterFertility):
        return
    last = request.end_year - FERTILITY_AGE_LO
    for born in range(_start(inputs, request) + 1, last + 1):
        year, asked = born + FERTILITY_AGE_LO, []

        def watch(ids: np.ndarray, _: PeriodContext) -> np.ndarray:
            asked.extend(ids.tolist())  # noqa: B023
            return np.full(ids.shape, _NEVER)

        probe = _with_draws(step, watch)
        object.__setattr__(probe, "entry_year_log", None)
        girl = pd.DataFrame(
            {
                "person_id": np.array([1], dtype=np.int64),
                "year": year,
                "age": FERTILITY_AGE_LO,
                "sex": "female",
                "birth_year": pd.array([born], dtype="Int64"),
                "weight": 1.0,
                PARITY_COLUMN: pd.array([0], dtype="Int64"),
                _NOT_ASKED: True,
                ENTRY_KIND_COLUMN: ENTRY_KIND_BIRTH,
                "entry_year": pd.array([born], dtype="Int64"),
            }
        )
        context = PeriodContext(1, year, request.draw_index, {}, None, {1: 0})
        refusal = None
        try:
            probe.generate_events(girl, context)
        except OpenPopulationError as error:
            refusal = error
        if not asked:
            raise LaterGirlsNotAsked(
                f"a girl born in {born} turns {FERTILITY_AGE_LO} in {year}, "
                f"the run goes to {request.end_year}, and the fertility "
                "step doesn't ask her"
            ) from refusal


def _check_replay(
    unaligned: OpenPopulationResult,
    aligned: OpenPopulationResult,
    bundle: TargetBundle,
) -> None:
    """Compare everything that no choice can have moved.

    That's every year before the first one with a known target, and in that
    year the deaths, the arrivals and, unless they have a target of their
    own, the departures. A year's departures come before its births.
    """
    known = {(t.margin, t.year) for t in bundle.targets if t.total is not None}
    first = min((year for _, year in known), default=unaligned.horizon + 1)
    before = first - unaligned.start_year
    slices = zip(
        unaligned.projection.slices[:before],
        aligned.projection.slices[:before],
        strict=True,
    )
    fixed = {_KINDS["deaths"], _KINDS["immigration"]}
    if ("emigration", first) not in known:
        fixed.add(_KINDS["emigration"])

    def events(result):
        return [
            event
            for event in result.events
            if event.year < first
            or (event.year == first and event.kind in fixed)
        ]

    if not all(_equal(*pair) for pair in slices) or (
        events(unaligned) != events(aligned)
    ):
        raise ReplayInputsDiffer(
            "the runs differ before any target applies, so a step kept state"
        )


def _check_labels(
    choices: _Choices, read: list[_Event], bundle: TargetBundle
) -> pd.DataFrame:
    """Compare the label of each chosen event with the finished run's.

    Another label is refused where the margin has a known total in that year,
    and counted everywhere else. A chosen event that the finished run lacks
    is refused in every year.
    """
    known = {(t.margin, t.year) for t in bundle.targets if t.total is not None}
    after = {(e.margin, e.year, e.person): e.stratum for e in read}
    cells: dict[tuple[str, int, str, str], list[float]] = {}
    for (margin, year), members in choices.members.items():
        outcomes = choices.selections[margin, year].outcomes
        chosen = set(outcomes.loc[outcomes["aligned"], "unit_id"])
        for member in members:
            if member.unit not in chosen:
                continue
            finished = after.get((margin, year, member.person))
            if finished is None:
                raise StratumChanged(
                    f"the finished run lacks a chosen {margin} event in {year}"
                )
            if finished == member.stratum:
                continue
            if (margin, year) in known:
                raise StratumChanged(
                    f"a chosen {margin} event in {year} has another label "
                    "in the finished run"
                )
            key = margin, year, member.stratum, finished
            cells.setdefault(key, []).append(member.weight)
    return pd.DataFrame(
        [
            (*key, len(cells[key]), math.fsum(cells[key]))
            for key in sorted(cells)
        ],
        columns=list(_STRATUM_CHANGES),
    )


def _fidelity(
    choices: _Choices, read: list[_Event]
) -> dict[tuple[str, int], pd.DataFrame]:
    """Check each choice on the events of the finished run."""
    checked = {}
    for (margin, year), selection in choices.selections.items():
        unit_of = {m.person: m.unit for m in choices.members[margin, year]}
        units: dict[tuple[str, int], list[float]] = {}
        for event in read:
            if (event.margin, event.year) == (margin, year):
                # Every event of a chosen margin has a candidate behind it.
                key = event.stratum, unit_of[event.person]
                units.setdefault(key, []).append(event.weight)
        rows = [
            (
                margin,
                year,
                label,
                math.fsum(
                    math.fsum(weights)
                    for (stratum, _), weights in units.items()
                    if stratum == label
                ),
            )
            for label in selection.cells["stratum"]
        ]
        checked[margin, year] = check_fidelity(
            selection, pd.DataFrame(rows, columns=list(_TOTALS))
        )
    return checked


def _displaced(choices: _Choices) -> pd.DataFrame:
    """List everybody whose event a choice changed, in both directions."""
    rows = []
    for (margin, year), selection in choices.selections.items():
        moved = selection.displaced
        direction = dict(
            zip(moved["unit_id"], moved["direction"], strict=True)
        )
        rows += [
            (
                margin,
                year,
                member.person,
                member.unit,
                member.stratum,
                member.weight,
                direction[member.unit],
            )
            for member in choices.members[margin, year]
            if member.unit in direction
        ]
    return pd.DataFrame(rows, columns=list(_DISPLACED))


def _child_deaths(
    runs: Mapping[str, tuple[OpenPopulationResult, list[_Event]]],
) -> pd.DataFrame:
    """Add up the deaths of children born in the same run, for each run."""
    rows = []
    for run, (result, read) in runs.items():
        born = {
            event.person_id
            for event in result.events
            if event.kind is _KINDS["births"]
        }
        cells: dict[tuple[int, str], list[float]] = {}
        for event in read:
            if event.margin == "deaths" and event.person in born:
                key = event.year, event.stratum
                cells.setdefault(key, []).append(event.weight)
        rows += [
            (run, *key, len(cells[key]), math.fsum(cells[key]))
            for key in sorted(cells)
        ]
    return pd.DataFrame(rows, columns=list(_CHILD_DEATHS))


def run_aligned(
    make_inputs: Callable[[], RunInputs],
    request: ProductionRequest,
    *,
    bundle: TargetBundle,
    rules: Mapping[str, Rule],
    grid: pd.DataFrame,
    rng_streams: Literal["registry", "direct"] = "direct",
) -> AlignedPair:
    """Project the same people as drawn and as moved to the targets.

    ``make_inputs()`` must build fresh steps on each call, because a step can
    keep state. ``rules`` give each margin a ``rule(rows, year)`` with one
    text label a row, and ``grid`` lists every cell of the four margins as
    ``complete_table`` takes them. Unless the sources are invented, targets
    need a frozen source, and the fertility step has to ask girls born in
    the run once they're 15. Both are settled before any draw.
    """
    if type(request) is not ProductionRequest:
        raise TypeError("run_aligned requires a ProductionRequest")
    if type(bundle) is not TargetBundle:
        raise TypeError("run_aligned requires a TargetBundle")
    first = _snapshot(make_inputs())
    if bundle.targets and not first.invented_sources:
        bundle.require_frozen()
    _check_coverage(first, request, bundle, grid)
    _check_steps(first, bundle)
    _check_later_girls(first, request)
    opening = _by_person(first.initial_slice)
    unaligned, cohorts = _run(first, request, rng_streams)

    second = _snapshot(make_inputs())
    _check_steps(second, bundle)
    if not _equal(opening, _by_person(second.initial_slice)):
        raise ReplayInputsDiffer("the opening slices differ")
    if sorted(first.reserved_real_ids) != sorted(second.reserved_real_ids):
        raise ReplayInputsDiffer("the reserved IDs differ")
    if first.invented_sources is not second.invented_sources:
        raise ReplayInputsDiffer("only one call names invented sources")
    choices = _Choices(rules, bundle)
    fertility, hazard = second.modules.fertility, second.emigration_hazard
    if isinstance(fertility, LiveRosterFertility):
        fertility = _AlignedFertility(fertility, choices)
    if hazard is not None:
        hazard = _AlignedHazard(hazard, choices)
    aligned, entrants = _run(
        replace(
            second,
            modules=replace(second.modules, fertility=fertility),
            emigration_hazard=hazard,
        ),
        request,
        rng_streams,
    )
    if cohorts.keys() != entrants.keys() or not all(
        _equal(cohorts[year], entrants[year]) for year in cohorts
    ):
        raise ReplayInputsDiffer("the entrants differ")
    _check_replay(unaligned, aligned, bundle)

    read = _readout(aligned, entrants, rules)
    stratum_changes = _check_labels(choices, read, bundle)
    fidelity = _fidelity(choices, read)
    drawn = _readout(unaligned, cohorts, rules)
    unaligned_table = complete_table(grid, _sum(drawn))
    aligned_table = complete_table(grid, _sum(read))
    return AlignedPair(
        unaligned=unaligned,
        aligned=aligned,
        choices=MappingProxyType(choices.selections),
        unaligned_table=unaligned_table,
        aligned_table=aligned_table,
        displacement=compare_tables(unaligned_table, aligned_table),
        fidelity=MappingProxyType(fidelity),
        displaced=_displaced(choices),
        child_deaths=_child_deaths(
            {"unaligned": (unaligned, drawn), "aligned": (aligned, read)}
        ),
        stratum_changes=stratum_changes,
        rehearsal=first.invented_sources,
    )
