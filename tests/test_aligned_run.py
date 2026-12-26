"""Check the aligned run beside the unaligned one, on invented people only.

Follow ``docs/design/open_population.md`` §§5.3, 5.4, 6.4 and 7. Four cases
are worked by hand from the published stream coordinates. The properties draw
rosters, set targets one choice at a time in the order in which the run makes
them, and compare with plain production runs.
"""

from __future__ import annotations

import math
from dataclasses import replace
from fractions import Fraction
from functools import partial

import numpy as np
import pandas as pd
import pytest

from populace_dynamics import aligned_run
from populace_dynamics.aligned_run import (
    AlignmentCoverage,
    CategoriesDiffer,
    CertainBirthWithheld,
    LaterGirlsNotAsked,
    MarginNotAlignable,
    MarginReadout,
    ReplayInputsDiffer,
    RunInputs,
    StratumChanged,
    UnitSpansStrata,
    margin_totals,
    run_aligned,
)
from populace_dynamics.cola_track_a.adapters import (
    adopt_marital_state,
    widowhood_marital_step,
)
from populace_dynamics.engine.accounting import PopulationEventKind
from populace_dynamics.engine.loop import (
    MaritalStepResult,
    PeriodContext,
    PeriodModules,
)
from populace_dynamics.engine.rng import (
    ProjectionModule,
    ProjectionRNGRegistry,
)
from populace_dynamics.engine.steps import advance_age, apply_mortality
from populace_dynamics.open_population.alignment import (
    Target,
    TargetAboveMaximum,
    TargetBundle,
)
from populace_dynamics.open_population.conventions import (
    OUT_OF_DOMAIN_COLUMNS,
    ComponentControls,
    ControlDirection,
    ControlUniverse,
    ConventionSource,
    ConventionStatus,
    ExitTimingConvention,
)
from populace_dynamics.open_population.errors import (
    ControlSourceUnavailable,
)
from populace_dynamics.open_population.exit_law import (
    AlignedExitLaw,
    ExitCategoryInvalid,
    ExitCategoryRule,
    ExitLawShape,
    ExitUnitRule,
)
from populace_dynamics.open_population.exits import (
    EMIGRATION_STREAM_TAG,
    no_marital_transitions,
)
from populace_dynamics.open_population.harness import (
    EntryYearExitsDiffer,
    ProductionRequest,
    run_production,
)
from populace_dynamics.open_population.live_fertility import (
    BirthDecadeRule,
    LaterGenerationUndefined,
    LiveRosterFertility,
)
from populace_dynamics.open_population.relational import ExitAwareMaritalStep
from tests.open_population.recorded import recorded
from tests.open_population.test_live_fertility import (
    _components,
    _materializer,
    _table,
)

START = 2025
SOURCE = ConventionSource("invented targets", ConventionStatus.INVENTED)
MARGINS = ("births", "deaths", "emigration", "immigration")
KIND = PopulationEventKind


@pytest.fixture(autouse=True)
def _invented_horizons(monkeypatch):
    from populace_dynamics.open_population import harness

    original = harness._registered_horizon
    monkeypatch.setattr(
        harness,
        "_registered_horizon",
        lambda name: (
            int(name.removeprefix("invented_"))
            if name.startswith("invented_")
            else original(name)
        ),
    )


def _request(end, draw=0):
    return ProductionRequest(f"invented_{end}", draw_index=draw)


def _roster(weights, **columns):
    size = len(weights)
    frame = pd.DataFrame(
        {
            "person_id": np.arange(1, size + 1, dtype=np.int64),
            "year": START,
            "age": 25,
            "sex": "female",
            "birth_year": pd.Series([START - 25] * size, dtype="Int64"),
            "weight": np.asarray(weights, dtype=float),
            "parity": pd.Series([0] * size, dtype="Int64"),
        }
    )
    return frame.assign(**columns)


def _unchanged(frame, *args):
    return frame


def _modules(**slots):
    return PeriodModules(
        **{
            "mortality": _unchanged,
            "aging": advance_age,
            "marital_core": no_marital_transitions,
            "fertility": _unchanged,
            "disability": _unchanged,
            "earnings": _unchanged,
            "claiming": _unchanged,
            "household_composition": _unchanged,
            **slots,
        }
    )


def _inputs(initial_slice, modules, **values):
    given = {
        "reserved_real_ids": (),
        "invented_sources": True,
        "families": "none",
    } | values
    return RunInputs(initial_slice, modules, **given)


def _fertility(chance, draws=None):
    return LiveRosterFertility(
        _components(_table(chance, decades=(1980, 1990, 2000))),
        BirthDecadeRule("zero_outside_fit", SOURCE),
        _materializer([]),
        draws=draws,
    )


class Hazard:
    """Give each person a fixed chance, with whole units if asked."""

    def __init__(self, chances, leads=None):
        self.chances, self.leads = chances, leads or {}

    def __call__(self, frame, context):
        return np.array(
            [self.chances.get(int(i), 0.0) for i in frame["person_id"]]
        )

    def exit_unit_leads(self, frame, context):
        return np.array(
            [self.leads.get(int(i), int(i)) for i in frame["person_id"]]
        )


def _all(rows, year):
    return ["all"] * len(rows)


def _rules(**rules):
    return {margin: rules.get(margin, _all) for margin in MARGINS}


def _grid(end, **strata):
    return pd.DataFrame(
        [
            (margin, year, label, True, None)
            for margin in MARGINS
            for year in range(START + 1, end + 1)
            for label in strata.get(margin, ("all",))
        ],
        columns=["margin", "year", "stratum", "available", "reason"],
    )


def _bundle(*targets, tolerance=0.0):
    return TargetBundle(
        [Target(*target, tolerance, unit="persons") for target in targets],
        SOURCE,
    )


def _aligned(make_inputs, end, *targets, rules=None, grid=None, **kwargs):
    return run_aligned(
        make_inputs,
        kwargs.pop("request", _request(end)),
        bundle=kwargs.pop("bundle", _bundle(*targets)),
        rules=_rules() if rules is None else rules,
        grid=_grid(end) if grid is None else grid,
        **kwargs,
    )


def _people(result, kind, year):
    return [
        event.person_id
        for event in result.events
        if event.kind is kind and event.year == year
    ]


def _moves(pair, margin):
    record = pair.displacement[margin]["displacement"]
    return {row["year"]: row["maximum"] for row in record["per_year_maximum"]}


def _cell(table, margin, year, stratum="all"):
    row = table.loc[
        table["margin"].eq(margin)
        & table["year"].eq(year)
        & table["stratum"].eq(stratum),
        "total",
    ]
    assert len(row) == 1
    return row.iloc[0]


# ---- cases worked by hand -------------------------------------------------


def _birth_inputs(draws=(0.2, 0.6, 0.9), chance=0.5):
    return _inputs(
        initial_slice=_roster([1, 2, 4]),
        modules=_modules(
            fertility=_fertility(chance, lambda ids, context: list(draws))
        ),
    )


@pytest.mark.parametrize("margin", ["deaths", "emigration"])
def test_arrival_year_exit_counts_the_wife_as_widowed(margin):
    from populace_dynamics.open_population.relational import (
        RecordedDeathMaritalStep,
    )

    family = _couple().assign(
        person_id=[1, 3, 2],
        spouse_person_id=pd.array([3, 1, pd.NA], dtype="Int64"),
    )
    opening = family.iloc[[0, 2]]
    wife = family.iloc[[1]].assign(year=2026, weight=2.5)
    chance = float(margin == "emigration")

    def mortality(frame, context, rng):
        if context.year == 2026:
            return frame.loc[frame["person_id"].ne(1)].copy()
        assert (
            frame.set_index("person_id").at[3, "marital_status"] == "widowed"
        )
        if margin == "deaths":
            return frame.loc[frame["person_id"].ne(3)].copy()
        # Mortality need not hand the schedule columns to the hazard.
        return frame.drop(columns="entry_year")

    def inputs():
        return _inputs(
            initial_slice=opening.copy(),
            modules=_modules(
                mortality=mortality,
                marital_core=ExitAwareMaritalStep(RecordedDeathMaritalStep()),
                fertility=adopt_marital_state,
            ),
            emigration_hazard=Hazard({3: chance}),
            schedule_builder=recorded({2027: wife}, chance),
        )

    rules = _rules(**{margin: lambda rows, year: rows["marital_status"]})
    pair = _aligned(
        inputs,
        2027,
        rules=rules,
        grid=_grid(2027, **{margin: ("married", "widowed", "single")}),
    )
    for result, table in (
        (pair.unaligned, pair.unaligned_table),
        (pair.aligned, pair.aligned_table),
    ):
        assert _cell(table, margin, 2027, "widowed") == 2.5
        assert _cell(table, margin, 2027, "married") == 0.0
        direct = margin_totals(result, {2027: wife}, rules)
        assert _cell(direct, margin, 2027, "widowed") == 2.5


def test_births_reach_the_nearest_prefix():
    pair = _aligned(_birth_inputs, 2026, ("births", 2026, "all", 3.0))
    before = pair.unaligned.projection.slices[-1].set_index("person_id")
    after = pair.aligned.projection.slices[-1].set_index("person_id")
    assert before.loc[[1, 2, 3], "parity"].tolist() == [1, 0, 0]
    assert after.loc[[1, 2, 3], "parity"].tolist() == [1, 1, 0]
    children = after.loc[after["parent_person_id"].notna()]
    assert children["parent_person_id"].tolist() == [1, 2]
    assert children["weight"].tolist() == [1.0, 2.0]
    assert _cell(pair.unaligned_table, "births", 2026) == 1.0
    assert _cell(pair.aligned_table, "births", 2026) == 3.0
    assert _moves(pair, "births") == {2026: 2.0}
    assert pair.displaced.to_dict("records") == [
        {
            "margin": "births",
            "year": 2026,
            "person_id": 2,
            "unit_id": 2,
            "stratum": "all",
            "weight": 2.0,
            "direction": "added",
        }
    ]
    checked = pair.fidelity["births", 2026]
    assert checked["status"].tolist() == ["checked"]
    assert checked["total"].tolist() == [3.0]
    assert pair.displacement["births"]["corridor_status"] == "not_available"


def _parity(rows, year):
    return [f"parity {n}" for n in rows["parity"]]


def _by_parity(make_inputs, end, *targets, **kwargs):
    """Label births by the mother's number of births, up to eight."""
    labels = [f"parity {n}" for n in range(9)]
    return _aligned(
        make_inputs,
        end,
        *targets,
        rules=_rules(births=_parity),
        grid=_grid(end, births=labels),
        **kwargs,
    )


def _yearly_birth_inputs(hazard=None):
    """Each year women 1 to 3 draw 0.2, 0.6 and 0.9 beside a chance of 0.5."""

    def draws(ids, context):
        return [{1: 0.2, 2: 0.6}.get(i, 0.9) for i in ids.tolist()]

    return _inputs(
        initial_slice=_roster([1, 2, 4]),
        modules=_modules(fertility=_fertility(0.5, draws)),
        emigration_hazard=hazard,
    )


#: Woman 1 of weight 1 has her first child in 2026.
ONE_CHANGE = {
    "margin": "births",
    "year": 2026,
    "chosen_as": "parity 0",
    "finished_as": "parity 1",
    "people": 1,
    "total": 1.0,
}


def test_a_birth_rule_by_parity_changes_the_label():
    with pytest.raises(StratumChanged, match="another label") as caught:
        _by_parity(_birth_inputs, 2026, ("births", 2026, "parity 0", 3.0))
    assert caught.value.code == "STRATUM_CHANGED"


def test_without_a_target_the_changed_label_is_counted():
    pair = _by_parity(_birth_inputs, 2026)
    assert pair.stratum_changes.to_dict("records") == [ONE_CHANGE]
    for result, table in (
        (pair.unaligned, pair.unaligned_table),
        (pair.aligned, pair.aligned_table),
    ):
        assert _people(result, KIND.BIRTH, 2026) == [4]
        assert _cell(table, "births", 2026, "parity 0") == 0.0
        assert _cell(table, "births", 2026, "parity 1") == 1.0


def test_a_target_of_another_year_leaves_the_change_counted():
    """Woman 1 would have a second child in 2027; the target withholds it."""
    pair = _by_parity(
        _yearly_birth_inputs,
        2027,
        ("births", 2027, "parity 0", 0.0),
        ("births", 2027, "parity 1", 0.0),
    )
    assert len(_people(pair.unaligned, KIND.BIRTH, 2027)) == 1
    assert _people(pair.aligned, KIND.BIRTH, 2027) == []
    assert pair.stratum_changes.to_dict("records") == [ONE_CHANGE]


def test_a_target_of_another_margin_leaves_the_change_counted():
    """Woman 3 would leave in 2026; the target for departures keeps her."""
    pair = _by_parity(
        partial(_yearly_birth_inputs, Hazard({3: 0.5})),
        2026,
        ("emigration", 2026, "all", 0.0),
    )
    assert _people(pair.unaligned, KIND.EMIGRATION, 2026) == [3]
    assert _people(pair.aligned, KIND.EMIGRATION, 2026) == []
    assert pair.stratum_changes.to_dict("records") == [ONE_CHANGE]


def test_an_unavailable_target_leaves_the_change_counted():
    unknown = Target(
        "births", 2026, "parity 0", None, None, "unread", unit="persons"
    )
    pair = _by_parity(
        _birth_inputs, 2026, bundle=TargetBundle([unknown], SOURCE)
    )
    assert pair.stratum_changes.to_dict("records") == [ONE_CHANGE]


def test_labels_that_stay_leave_an_empty_table():
    pair = _aligned(_birth_inputs, 2026, ("births", 2026, "all", 3.0))
    assert list(pair.stratum_changes) == list(ONE_CHANGE)
    assert pair.stratum_changes.empty


def test_a_chosen_event_that_the_run_lacks_is_refused_in_every_year(
    monkeypatch,
):
    read = aligned_run._readout
    monkeypatch.setattr(
        aligned_run,
        "_readout",
        lambda *args: [e for e in read(*args) if e.margin != "births"],
    )
    with pytest.raises(StratumChanged, match="lacks") as caught:
        _aligned(_birth_inputs, 2026)
    assert caught.value.code == "STRATUM_CHANGED"


@pytest.mark.parametrize("status", list(ConventionStatus))
@pytest.mark.parametrize("invented", [True, False])
def test_targets_are_frozen_unless_the_sources_are_invented(status, invented):
    bundle = TargetBundle(
        [Target("births", 2026, "all", 3.0, 0.0, unit="persons")],
        ConventionSource("a table of targets", status),
    )
    seen = []

    def inputs():
        def draws(ids, context):
            seen.append(context.year)
            return [0.2, 0.6, 0.9]

        return _inputs(
            initial_slice=_roster([1, 2, 4]),
            modules=_modules(fertility=_fertility(0.5, draws)),
            invented_sources=invented,
        )

    if invented or status is ConventionStatus.FROZEN:
        pair = _aligned(inputs, 2026, bundle=bundle)
        assert _cell(pair.aligned_table, "births", 2026) == 3.0
        assert pair.rehearsal is invented
        return
    with pytest.raises(ControlSourceUnavailable, match=status.value) as caught:
        _aligned(inputs, 2026, bundle=bundle)
    assert caught.value.code == "CONTROL_SOURCE_UNAVAILABLE"
    assert seen == []


def _couple():
    link = pd.array([2, 1, pd.NA], dtype="Int64")
    none = pd.array([pd.NA] * 3, dtype="Int64")
    return _roster(
        [1.5, 1.25, 2],
        sex=["male", "female", "male"],
        marital_status=["married", "married", "single"],
        spouse_person_id=link,
        widowhood_year=none,
        late_spouse_person_id=none,
        widowed_in_projection=False,
    )


def _couple_inputs():
    def mortality(frame, context, rng):
        gone = frame["person_id"].eq(1) & (context.year == 2027)
        return frame.loc[~gone].copy()

    roster = _couple()
    return _inputs(
        initial_slice=roster,
        modules=_modules(
            mortality=mortality,
            marital_core=ExitAwareMaritalStep(
                partial(
                    widowhood_marital_step,
                    roster_ids=frozenset(roster["person_id"]),
                )
            ),
            fertility=adopt_marital_state,
        ),
        emigration_hazard=Hazard({1: 0.25, 3: 0.5}),
    )


def test_a_departed_husband_leaves_no_widow():
    pair = _aligned(_couple_inputs, 2027, ("emigration", 2026, "all", 3.5))
    assert _people(pair.unaligned, KIND.EMIGRATION, 2026) == [3]
    assert _people(pair.aligned, KIND.EMIGRATION, 2026) == [1, 3]
    assert _people(pair.aligned, KIND.DEATH, 2026) == []
    wife = pair.unaligned.projection.slices[-1].set_index("person_id").loc[2]
    assert wife["marital_status"] == "widowed"
    wife = pair.aligned.projection.slices[-1].set_index("person_id").loc[2]
    assert wife["marital_status"] == "married"
    assert wife["spouse_abroad_person_id"] == 1
    assert wife["spouse_abroad_year"] == 2026
    assert _moves(pair, "emigration") == {2026: 1.5, 2027: 0.0}
    assert _moves(pair, "deaths") == {2026: 0.0, 2027: 1.5}
    assert pair.displaced[["person_id", "direction"]].values.tolist() == [
        [1, "added"]
    ]


def _unit_inputs():
    return _inputs(
        initial_slice=_roster([1.5, 1.25, 2, 1], home=["A", "A", "B", "B"]),
        modules=_modules(),
        emigration_hazard=Hazard({1: 0.5, 2: 0.5, 3: 0.5, 4: 0.9}, {2: 1}),
    )


def _home(rows, year):
    return rows["home"].tolist()


UNIT_TARGETS = (
    ("emigration", 2026, "A", 2.75),
    ("emigration", 2026, "B", 2.0),
)


def test_units_move_whole_and_moves_are_not_netted():
    pair = _aligned(
        _unit_inputs,
        2026,
        *UNIT_TARGETS,
        rules=_rules(emigration=_home),
        grid=_grid(2026, emigration=("A", "B")),
    )
    assert _people(pair.unaligned, KIND.EMIGRATION, 2026) == [3, 4]
    assert _people(pair.aligned, KIND.EMIGRATION, 2026) == [1, 2, 3]
    for table, a, b in (
        (pair.unaligned_table, 0, 3),
        (pair.aligned_table, 2.75, 2),
    ):
        assert _cell(table, "emigration", 2026, "A") == a
        assert _cell(table, "emigration", 2026, "B") == b
    assert _moves(pair, "emigration") == {2026: 2.75}
    assert pair.displaced.values.tolist() == [
        ["emigration", 2026, 1, 1, "A", 1.5, "added"],
        ["emigration", 2026, 2, 1, "A", 1.25, "added"],
        ["emigration", 2026, 4, 4, "B", 1.0, "removed"],
    ]
    cells = pair.choices["emigration", 2026].cells.set_index("stratum")
    assert cells["added_weight"].to_dict() == {"A": 2.75, "B": 0.0}
    assert cells["removed_weight"].to_dict() == {"A": 0.0, "B": 1.0}


def test_entrants_get_their_year_of_entry():
    def by_entry(rows, year):
        entered = rows["entry_year"].eq(year).fillna(False)
        return ["arrived" if new else "settled" for new in entered]

    def inputs():
        cohort = _roster([4, 8], person_id=[3, 4])
        return _inputs(
            initial_slice=_roster([1, 2]),
            modules=_modules(),
            emigration_hazard=Hazard(dict.fromkeys((1, 2, 3, 4), 0.5)),
            schedule_builder=recorded({2026: cohort}, 0.5),
        )

    pair = _aligned(
        inputs,
        2026,
        rules=_rules(emigration=by_entry),
        grid=_grid(2026, emigration=("settled", "arrived")),
    )
    for result, table in (
        (pair.unaligned, pair.unaligned_table),
        (pair.aligned, pair.aligned_table),
    ):
        assert _people(result, KIND.EMIGRATION, 2026) == [2, 3]
        assert _cell(table, "emigration", 2026, "settled") == 2.0
        assert _cell(table, "emigration", 2026, "arrived") == 4.0
        assert _cell(table, "immigration", 2026) == 12.0
    direct = margin_totals(
        pair.unaligned,
        {2026: _roster([4, 8], person_id=[3, 4])},
        _rules(emigration=by_entry),
    )
    assert direct.values.tolist() == [
        ["emigration", 2026, "arrived", 4.0],
        ["emigration", 2026, "settled", 2.0],
        ["immigration", 2026, "all", 12.0],
    ]


def _birth_and_death_inputs():
    """Women 1 to 3 may give birth in 2026; 2027 takes woman 3 and babies."""

    def mortality(frame, context, rng):
        if context.year == 2026:
            return frame.copy()
        baby = frame["birth_year"].eq(2026)
        return frame.loc[~(baby | frame["person_id"].eq(3))].copy()

    def draws(ids, context):
        first = {1: 0.2, 2: 0.6, 3: 0.9}
        return [
            first[i] if context.year == 2026 else 0.99 for i in ids.tolist()
        ]

    return _inputs(
        initial_slice=_roster([1, 2, 4]),
        modules=_modules(
            mortality=mortality, fertility=_fertility(0.5, draws)
        ),
    )


def test_deaths_of_children_born_in_a_run_are_shown_apart():
    """One child dies as drawn, two as aligned, and woman 3 in both."""
    pair = _aligned(
        _birth_and_death_inputs, 2027, ("births", 2026, "all", 3.0)
    )
    assert _people(pair.unaligned, KIND.DEATH, 2027) == [3, 4]
    assert _people(pair.aligned, KIND.DEATH, 2027) == [3, 4, 5]
    # The complete tables still hold every death.
    assert _cell(pair.unaligned_table, "deaths", 2027) == 4.0 + 1.0
    assert _cell(pair.aligned_table, "deaths", 2027) == 4.0 + 3.0
    assert pair.child_deaths.to_dict("records") == [
        {
            "run": run,
            "year": 2027,
            "stratum": "all",
            "people": people,
            "total": total,
        }
        for run, people, total in (("unaligned", 1, 1.0), ("aligned", 2, 3.0))
    ]
    # Net of them, the deaths didn't move at all.
    assert _moves(pair, "deaths") == {2026: 0.0, 2027: 2.0}


def test_no_child_deaths_leave_an_empty_table():
    pair = _aligned(_couple_inputs, 2027)
    assert len(_people(pair.unaligned, KIND.DEATH, 2027)) == 1
    assert list(pair.child_deaths) == [
        *("run", "year", "stratum", "people", "total")
    ]
    assert pair.child_deaths.empty


@pytest.mark.parametrize("invented", [True, False])
def test_invented_sources_make_all_three_results_a_rehearsal(invented):
    def inputs():
        return _inputs(_roster([1]), _modules(), invented_sources=invented)

    pair = _aligned(inputs, 2026)
    assert pair.rehearsal is invented
    kind = "rehearsal" if invented else "production"
    assert (pair.unaligned.kind, pair.aligned.kind) == (kind, kind)


def test_run_inputs_must_name_reserved_ids_and_sources():
    with pytest.raises(TypeError, match="reserved_real_ids"):
        RunInputs(_roster([1]), _modules(), invented_sources=True)
    with pytest.raises(TypeError, match="invented_sources"):
        RunInputs(_roster([1]), _modules(), reserved_real_ids=())
    with pytest.raises(TypeError, match="invented_sources"):
        _aligned(
            lambda: _inputs(_roster([1]), _modules(), invented_sources=1),
            2026,
        )


# ---- refusals -------------------------------------------------------------


def test_targets_need_a_step_that_can_be_aligned():
    def nothing():
        return _inputs(initial_slice=_roster([1, 2]), modules=_modules())

    for margin in ("births", "emigration"):
        with pytest.raises(MarginNotAlignable) as caught:
            _aligned(nothing, 2026, (margin, 2026, "all", 0.0))
        assert caught.value.code == "MARGIN_NOT_ALIGNABLE"


@pytest.mark.parametrize("fault", ["target", "grid", "cell", "margin"])
def test_targets_and_grid_must_cover_the_run(fault):
    grid = _grid(2026)
    targets = [("births", 2026, "all", 3.0)]
    if fault == "target":
        targets = [("births", 2027, "all", 3.0)]
        grid = _grid(2027)
        grid = grid.loc[
            grid["year"].eq(2026) | grid["margin"].eq("births")
        ].reset_index(drop=True)
    elif fault == "grid":
        grid = _grid(2027)
    elif fault == "cell":
        targets.append(("births", 2026, "other", 0.0))
    else:
        grid = grid.loc[grid["margin"].ne("deaths")]
    with pytest.raises(AlignmentCoverage) as caught:
        _aligned(_birth_inputs, 2026, *targets, grid=grid)
    assert caught.value.code == "ALIGNMENT_COVERAGE"


def test_a_target_year_outside_the_run_is_refused_whatever_the_grid():
    with pytest.raises(AlignmentCoverage, match="2031"):
        _aligned(_birth_inputs, 2026, ("births", 2031, "all", 3.0))


@pytest.mark.parametrize("total", [0.0, 3.0])
def test_a_known_target_needs_an_available_cell(total):
    grid = _grid(2026)
    grid["reason"] = grid["reason"].astype(object)
    row = grid["margin"].eq("births")
    grid.loc[row, "available"] = False
    grid.loc[row, "reason"] = "not published"
    with pytest.raises(AlignmentCoverage, match="unavailable"):
        _aligned(
            _birth_inputs, 2026, ("births", 2026, "all", total), grid=grid
        )


def test_a_unit_needs_one_label():
    with pytest.raises(UnitSpansStrata) as caught:
        _aligned(
            _unit_inputs,
            2026,
            rules=_rules(
                emigration=lambda rows, year: [
                    str(i) for i in rows["person_id"]
                ]
            ),
        )
    assert caught.value.code == "UNIT_SPANS_STRATA"


def test_a_certain_birth_cannot_be_withheld():
    with pytest.raises(CertainBirthWithheld) as caught:
        _aligned(
            partial(_birth_inputs, chance=1.0),
            2026,
            ("births", 2026, "all", 3.0),
        )
    assert caught.value.code == "CERTAIN_BIRTH_WITHHELD"
    pair = _aligned(
        partial(_birth_inputs, chance=1.0), 2026, ("births", 2026, "all", 7.0)
    )
    assert _cell(pair.aligned_table, "births", 2026) == 7.0


class _Alternating:
    """Keep state: nobody dies in the first year seen, person 1 later."""

    def __init__(self):
        self.calls = 0

    def __call__(self, frame, context, rng):
        self.calls += 1
        if self.calls == 1:
            return frame.copy()
        return frame.loc[frame["person_id"].ne(1)].copy()


@pytest.mark.parametrize("targeted", [True, False])
def test_a_stateful_step_shared_by_both_runs_is_refused(targeted):
    hazard = Hazard({2: 0.5, 3: 0.5})
    targets = [("emigration", 2026, "all", 2.0)] if targeted else []

    def inputs(step):
        return _inputs(
            initial_slice=_roster([1, 2, 4]),
            modules=_modules(mortality=step()),
            emigration_hazard=hazard,
        )

    shared = _Alternating()
    with pytest.raises(ReplayInputsDiffer) as caught:
        _aligned(lambda: inputs(lambda: shared), 2026, *targets)
    assert caught.value.code == "REPLAY_INPUTS_DIFFER"
    _aligned(lambda: inputs(_Alternating), 2026, *targets)


def test_another_cause_before_the_first_target_is_refused():
    """Person 1 dies in one run and departs in the other: equal slices."""
    calls = []

    def inputs():
        calls.append(None)
        dies = len(calls) == 1

        def mortality(frame, context, rng):
            gone = frame["person_id"].eq(1) & dies
            return frame.loc[~gone].copy()

        return _inputs(
            initial_slice=_roster([1, 2, 4]),
            modules=_modules(mortality=mortality),
            emigration_hazard=Hazard({1: 1.0}),
        )

    with pytest.raises(ReplayInputsDiffer):
        _aligned(inputs, 2027, ("emigration", 2027, "all", 0.0))


@pytest.mark.parametrize(
    "part", ["opening", "entrants", "reserved", "sources"]
)
def test_inputs_must_repeat(part):
    calls = []

    def inputs():
        calls.append(None)
        n = len(calls)
        cohort = _roster([4.0 + n * (part == "entrants")], person_id=[90])
        return _inputs(
            initial_slice=_roster([1, 2 + n * (part == "opening")]),
            modules=_modules(),
            scheduled_entries={2026: cohort},
            reserved_real_ids=iter([7 + n * (part == "reserved")]),
            invented_sources=n == 1 or part != "sources",
        )

    with pytest.raises(ReplayInputsDiffer):
        _aligned(inputs, 2026)


def test_readout_refuses_events_without_rows_or_labels():
    pair = _aligned(_birth_inputs, 2026)
    result = pair.unaligned
    lost = replace(
        result,
        projection=replace(
            result.projection,
            slices=(
                result.projection.slices[0],
                result.projection.slices[1].iloc[1:],
            ),
        ),
    )
    with pytest.raises(MarginReadout) as caught:
        margin_totals(lost, {}, _rules())
    assert caught.value.code == "MARGIN_READOUT"
    for bad in (
        lambda rows, year: "all",
        lambda rows, year: [],
        lambda rows, year: [None] * len(rows),
        lambda rows, year: [" "] * len(rows),
    ):
        with pytest.raises(MarginReadout):
            margin_totals(result, {}, _rules(births=bad))
    missing = _rules()
    del missing["births"]
    with pytest.raises(MarginReadout):
        margin_totals(result, {}, missing)


def test_existing_refusals_pass_through():
    with pytest.raises(TargetAboveMaximum):
        _aligned(_birth_inputs, 2026, ("births", 2026, "all", 8.0))
    with pytest.raises(ControlSourceUnavailable, match="missing target"):
        _aligned(
            _unit_inputs,
            2026,
            UNIT_TARGETS[0],
            rules=_rules(emigration=_home),
            grid=_grid(2026, emigration=("A", "B")),
        )


def test_nobody_left_still_refuses_a_positive_target():
    def inputs():
        return _inputs(
            initial_slice=_roster([1, 2]),
            modules=_modules(mortality=lambda f, c, r: f.iloc[:0].copy()),
            emigration_hazard=Hazard({1: 0.5}),
        )

    with pytest.raises(TargetAboveMaximum):
        _aligned(inputs, 2026, ("emigration", 2026, "all", 1.0))
    pair = _aligned(inputs, 2026, ("emigration", 2026, "all", 0.0))
    assert pair.fidelity["emigration", 2026]["total"].tolist() == [0.0]


# ---- properties on drawn rosters ------------------------------------------


class _Constant:
    def probabilities(self, frame):
        return np.full(len(frame), 0.12)


END = 2028
SEXES = ("female", "male")


def _sexes(rows, year):
    return rows["sex"].tolist()


def _halves(rows, year):
    return ["odd" if i % 2 else "even" for i in rows["person_id"]]


PROPERTY_RULES = _rules(births=_halves, emigration=_sexes, deaths=_sexes)
PROPERTY_GRID = _grid(
    END, births=("odd", "even"), emigration=SEXES, deaths=SEXES
)
LABELS = {"births": ("odd", "even"), "emigration": SEXES}


def _world(seed, first_year=True):
    """Draw a roster, a cohort a year, chances and pairs of one sex.

    Without ``first_year`` nobody leaves in the year of their arrival, as
    under an exit law whose share of that year is 0.
    """
    rng = np.random.default_rng([20261224, seed])
    size = int(rng.integers(6, 16))
    roster = _roster(
        np.round(rng.uniform(0.5, 4, size), 3),
        age=(ages := rng.integers(16, 45, size)),
        birth_year=pd.array(START - ages, dtype="Int64"),
        sex=rng.choice(SEXES, size, p=[0.7, 0.3]),
    )
    frames, first = {}, size + 1
    for year in (2026, 2028):
        count = int(rng.integers(1, 4))
        ages = rng.integers(16, 45, count)
        frames[year] = _roster(
            np.round(rng.uniform(0.5, 4, count), 3),
            person_id=np.arange(first, first + count),
            year=year - 1,
            age=ages,
            birth_year=pd.array(year - 1 - ages, dtype="Int64"),
            sex=rng.choice(SEXES, count),
        )
        first += count
    chance = {i: float(rng.uniform(0.05, 0.6)) for i in range(1, first)}
    leads = {}
    for sex in SEXES:
        ids = roster.loc[roster["sex"].eq(sex), "person_id"].tolist()
        for lead, other in zip(ids[::2], ids[1::2], strict=False):
            leads[other] = lead
            chance[other] = chance[lead]

    def leading(frame):
        present = set(frame["person_id"])
        return {k: v for k, v in leads.items() if v in present}

    class Units(Hazard):
        def __call__(self, frame, context):
            chances = super().__call__(frame, context)
            if first_year:
                return chances
            arrived = frame["entry_year"].eq(context.year).fillna(False)
            return np.where(arrived, 0.0, chances)

        def exit_unit_leads(self, frame, context):
            self.leads = leading(frame)
            return super().exit_unit_leads(frame, context)

    def inputs():
        return _inputs(
            initial_slice=roster.copy(),
            modules=_modules(
                mortality=partial(apply_mortality, model=_Constant()),
                fertility=_fertility(0.35),
            ),
            emigration_hazard=Units(chance),
            schedule_builder=recorded(frames, chance if first_year else 0.0),
        )

    return inputs, frames, int(rng.integers(1000))


def _plain(inputs, draw):
    made = inputs()
    return run_production(
        made.initial_slice,
        made.modules,
        _request(END, draw),
        emigration_hazard=made.emigration_hazard,
        schedule_builder=made.schedule_builder,
        reserved_real_ids=(),
        invented_sources=True,
        families="none",
    )


def _same(left, right):
    assert left.events == right.events
    for one, other in zip(
        left.projection.slices, right.projection.slices, strict=True
    ):
        pd.testing.assert_frame_equal(one, other, check_exact=True)


def _property(inputs, draw, *targets):
    return _aligned(
        inputs,
        END,
        *targets,
        rules=PROPERTY_RULES,
        grid=PROPERTY_GRID,
        request=_request(END, draw),
    )


@pytest.mark.parametrize("seed", range(8))
def test_an_empty_bundle_changes_nothing(seed):
    inputs, _, draw = _world(seed)
    pair = _property(inputs, draw)
    plain = _plain(inputs, draw)
    _same(pair.unaligned, plain)
    _same(pair.aligned, plain)
    assert pair.displaced.empty
    pd.testing.assert_frame_equal(pair.unaligned_table, pair.aligned_table)


@pytest.mark.parametrize("seed", range(8))
def test_every_birth_by_parity_is_one_counted_change(seed):
    """Work the table out again from the slices and events of the run."""
    inputs, _, draw = _world(seed)
    pair = _by_parity(inputs, END, request=_request(END, draw))
    expected = {}
    for year in range(START + 1, END + 1):
        people = pair.aligned.projection.slices[year - START]
        people = people.set_index("person_id")
        for child in _people(pair.aligned, KIND.BIRTH, year):
            mother = people.loc[people.loc[child, "parent_person_id"]]
            key = year, int(mother["parity"])
            expected.setdefault(key, []).append(mother["weight"])
    assert expected
    assert pair.stratum_changes.values.tolist() == [
        [
            *("births", year, f"parity {n - 1}", f"parity {n}"),
            *(len(weights), math.fsum(weights)),
        ]
        for (year, n), weights in sorted(expected.items())
    ]


def _context(result, frames, year, draw):
    """Number people as the loop does (engine/loop.py:263-266, 358-360)."""
    slices = result.projection.slices
    known = sorted(
        set(slices[0]["person_id"]).union(*(f["person_id"] for f in frames))
    )
    ordinals = {person: i for i, person in enumerate(known)}
    for frame in slices[1:]:
        for person in sorted(frame["person_id"]):
            ordinals.setdefault(person, len(ordinals))
    return PeriodContext(
        year - START,
        year,
        draw,
        {},
        ProjectionRNGRegistry(draw, END - START),
        ordinals,
    )


@pytest.mark.parametrize("seed", range(8))
def test_targets_set_one_choice_at_a_time_are_met(seed):
    inputs, frames, draw = _world(seed, first_year=False)
    rng = np.random.default_rng([7, seed])
    years = [[2026, 2027], [2026, 2028], [2027, 2028]][seed % 3]
    targets = []
    for year in years:
        for margin in ("emigration", "births"):
            pair = _property(inputs, draw, *targets)
            cells = pair.choices[margin, year].cells.set_index("stratum")
            targets += [
                (
                    margin,
                    year,
                    label,
                    (
                        float(rng.uniform(0, cells.loc[label, "maximum"]))
                        if label in cells.index
                        else 0.0
                    ),
                )
                for label in LABELS[margin]
            ]
    pair = _property(inputs, draw, *targets)
    _same(pair.unaligned, _plain(inputs, draw))
    for margin, year, label, total in targets:
        checked = pair.fidelity[margin, year].set_index("stratum").loc[label]
        cell = pair.choices[margin, year].cells.set_index("stratum")
        assert checked["status"] == "checked"
        assert abs(checked["total"] - total) <= cell.loc[label, "floor"] * (
            1 + 1e-12
        )
    for year in range(START + 1, END + 1):
        arrived = [
            _people(each, KIND.SCHEDULED_ENTRY, year)
            for each in (pair.unaligned, pair.aligned)
        ]
        assert arrived[0] == arrived[1]
        opening = pair.aligned.projection.slices[year - START - 1]
        if year in frames:
            opening = pd.concat([opening, frames[year]], ignore_index=True)
        context = _context(pair.aligned, frames.values(), year, draw)
        alive = apply_mortality(opening, context, None, model=_Constant())
        dead = set(opening["person_id"]) - set(alive["person_id"])
        assert dead == set(_people(pair.aligned, KIND.DEATH, year))
    moved = pair.displaced
    switched = {
        (margin, year, unit)
        for (margin, year), choice in pair.choices.items()
        for unit in choice.displaced["unit_id"]
    }
    assert (
        set(moved[["margin", "year", "unit_id"]].itertuples(index=False))
        == switched
    )


@pytest.mark.parametrize("seed", range(12))
def test_departures_match_an_independent_ranking(seed):
    """Rank one year's units by hand and take the best prefix."""
    rng = np.random.default_rng([11, seed])
    size = int(rng.integers(4, 12))
    weights = [float(w) for w in rng.integers(0, 9, size) / 4]
    chance = {i + 1: float(rng.choice([0, 0.2, 0.6])) for i in range(size)}
    leads = {i: i - 1 for i in range(2, size + 1, 3)}
    for member, lead in leads.items():
        chance[member] = chance[lead]
    draw = int(rng.integers(1000))

    def inputs():
        return _inputs(
            initial_slice=_roster(weights),
            modules=_modules(),
            emigration_hazard=Hazard(chance, leads),
        )

    registry = ProjectionRNGRegistry(draw, 1)
    units = {}
    for person in range(1, size + 1):
        units.setdefault(leads.get(person, person), []).append(person)
    ranked, fixed = [], []
    for lead, members in units.items():
        uniform = registry.tagged_child_generator(
            1, ProjectionModule.MORTALITY, EMIGRATION_STREAM_TAG, lead - 1
        ).random()
        mass = sum(Fraction(weights[m - 1]) for m in members)
        if chance[lead] > 0 and mass > 0:
            gap = Fraction(chance[lead]) - Fraction(uniform)
            ranked.append((-gap, members, mass))
        elif uniform < chance[lead]:
            # A weightless unit can't help a target, so its own draw stands.
            fixed += members
    ranked.sort(key=lambda row: row[0])
    maximum = sum(row[2] for row in ranked)
    target = float(maximum) * float(rng.choice([0, 0.25, 0.5, 0.8, 1]))
    baseline = sum(row[0] < 0 for row in ranked)
    best = min(
        range(len(ranked) + 1),
        key=lambda k: (
            abs((s := sum(row[2] for row in ranked[:k])) - Fraction(target)),
            abs(k - baseline),
            s > Fraction(target),
            k,
        ),
    )
    chosen = fixed + [m for row in ranked[:best] for m in row[1]]
    pair = _aligned(
        inputs,
        2026,
        ("emigration", 2026, "all", target),
        request=_request(2026, draw),
    )
    assert _people(pair.aligned, KIND.EMIGRATION, 2026) == sorted(chosen)


def test_hand_uniforms_come_from_the_leads_stream():
    registry = ProjectionRNGRegistry(0, 1)
    uniforms = [
        registry.tagged_child_generator(
            1, ProjectionModule.MORTALITY, EMIGRATION_STREAM_TAG, i
        ).random()
        for i in range(4)
    ]
    assert uniforms == pytest.approx(
        [0.6745, 0.1267, 0.2001, 0.6736], abs=5e-5
    )
    pair = _aligned(_unit_inputs, 2026)
    used = pair.choices["emigration", 2026].outcomes
    assert used["unit_id"].tolist() == [1, 3, 4]
    assert used["unaligned"].tolist() == [False, True, True]


def test_schedule_builder_frames_become_cohorts():
    from populace_dynamics.open_population.schedule import _frames

    def inputs():
        def build(allocator):
            ids = allocator.allocate(2)
            return {2026: _roster([4, 8], person_id=ids)}

        return _inputs(
            initial_slice=_roster([1, 2]),
            modules=_modules(),
            schedule_builder=build,
            reserved_real_ids=(50,),
        )

    pair = _aligned(inputs, 2026)
    assert _cell(pair.aligned_table, "immigration", 2026) == 12.0
    cohort = _frames({2026: _roster([4, 8], person_id=[51, 52])})
    assert margin_totals(pair.aligned, cohort, _rules())["total"].tolist() == [
        math.fsum([4, 8])
    ]


@pytest.mark.parametrize("seed", range(3))
def test_both_kinds_of_streams_give_the_same_pair(seed):
    inputs, _, draw = _world(seed, first_year=False)
    first, second = (
        run_aligned(
            inputs,
            _request(END, draw),
            bundle=_bundle(
                *(("emigration", 2027, label, 0.0) for label in SEXES)
            ),
            rules=PROPERTY_RULES,
            grid=PROPERTY_GRID,
            rng_streams=streams,
        )
        for streams in ("registry", "direct")
    )
    _same(first.unaligned, second.unaligned)
    _same(first.aligned, second.aligned)
    assert first.aligned.rng_stream_class != second.aligned.rng_stream_class


# ---- what the outside review found ------------------------------------------


def test_a_moved_newcomer_is_refused_by_the_schedules_record():
    """The cohort was sized for a chance of 0.5 to leave in its first year."""

    def inputs():
        cohort = _roster([4, 8], person_id=[3, 4])
        return _inputs(
            initial_slice=_roster([1, 2]),
            modules=_modules(),
            emigration_hazard=Hazard({3: 0.5, 4: 0.5}),
            schedule_builder=recorded({2026: cohort}, 0.5),
        )

    # As drawn, 3 leaves; both keep the chance that sized them.
    assert _people(_aligned(inputs, 2026).aligned, KIND.EMIGRATION, 2026) == [
        3
    ]
    with pytest.raises(EntryYearExitsDiffer):
        _aligned(inputs, 2026, ("emigration", 2026, "all", 12.0))


def _long_inputs(step, invented=False):
    return _inputs(
        initial_slice=_roster([1, 2, 4]),
        modules=_modules(fertility=step()),
        invented_sources=invented,
    )


def _asking(last_decade, draws=None, chance=0.0):
    """The step with a table that ends with the birth decade given."""
    decades = tuple(range(1990, last_decade + 1, 10))
    return LiveRosterFertility(
        _components(_table(chance, decades=decades)),
        BirthDecadeRule("zero_outside_fit", SOURCE),
        _materializer([]),
        draws=draws,
    )


def test_a_long_run_with_births_is_refused_before_it_starts():
    """The first girl is born in 2026 at the earliest and is 15 in 2041."""
    seen = []

    def draws(ids, context):
        seen.append(context.year)
        return [0.9] * len(ids)

    inputs = partial(_long_inputs, partial(_asking, 2010, draws))
    with pytest.raises(LaterGirlsNotAsked, match="2026.*2041") as caught:
        _aligned(inputs, 2041)
    assert caught.value.code == "LATER_GIRLS_NOT_ASKED"
    # The step itself said so, and nobody else keeps a rule about her.
    assert isinstance(caught.value.__cause__, LaterGenerationUndefined)
    assert seen == []
    assert _aligned(inputs, 2040).aligned.kind == "production"


def test_a_step_that_asks_later_girls_lifts_the_refusal():
    """The table ends with births of 2029; a girl of 2030 is 15 in 2045."""
    inputs = partial(_long_inputs, partial(_asking, 2020))
    assert _aligned(inputs, 2044).aligned.kind == "production"
    with pytest.raises(LaterGirlsNotAsked, match="2030.*2045"):
        _aligned(inputs, 2045)


def test_a_rehearsal_stops_at_a_birth_that_the_table_cannot_follow():
    """No girl is asked about in advance; the first one born stops it."""
    step = partial(_asking, 2010, lambda ids, context: [0.0] * len(ids), 0.5)
    inputs = partial(_long_inputs, step, invented=True)
    with pytest.raises(LaterGenerationUndefined, match="2026.*2041"):
        _aligned(inputs, 2041)
    assert _aligned(inputs, 2030).aligned.kind == "rehearsal"


def test_a_long_run_without_live_births_goes_on():
    def inputs():
        return _inputs(_roster([1]), _modules(), invented_sources=False)

    assert _aligned(inputs, 2045).aligned.horizon == 2045


def test_a_rehearsal_asks_girls_at_15():
    """Daughters born in 2026 give birth in 2041, and theirs in 2056."""
    asked = {}
    grow = _materializer([])

    def childless(*args):
        """Give newborns no children yet, as the real birth packet does."""
        frame = grow(*args)
        return frame.assign(parity=frame["parity"].fillna(0))

    def draws(ids, context):
        asked.setdefault(context.year, set()).update(ids.tolist())
        born = context.year in (2026, 2041, 2056)
        return [0.2 if born else 0.9] * len(ids)

    def step():
        return LiveRosterFertility(
            _components(_table(0.5, decades=(1980, 1990, 2000))),
            BirthDecadeRule("continue_from", SOURCE, 2000),
            childless,
            draws=draws,
        )

    pair = _aligned(partial(_long_inputs, step, invented=True), 2057)
    for result in (pair.unaligned, pair.aligned):
        slices = result.projection.slices
        frame = slices[2026 - START]
        girls = set(
            frame.loc[
                frame["birth_year"].eq(2026) & frame["sex"].eq("female"),
                "person_id",
            ]
        )
        assert girls and girls.isdisjoint(asked[2040])
        for year in (2041, 2042):
            assert girls <= asked[year]
            frame = slices[year - START].set_index("person_id")
            assert not frame.loc[
                list(girls), OUT_OF_DOMAIN_COLUMNS["fertility"]
            ].any()
        births = slices[-1].loc[lambda rows: rows["birth_year"].gt(START)]
        assert set(births["birth_year"]) == {2026, 2041, 2056}
        born = births.set_index("person_id")["birth_year"]
        for year in (2041, 2056):
            mothers = births.loc[births["birth_year"].eq(year)]
            mothers = mothers["parent_person_id"].map(born)
            assert mothers.eq(year - 15).any()


SHAPE = pd.DataFrame(
    {
        "age_lo": [0],
        "age_hi": [130],
        "sex": ["female"],
        "foreign_born": [False],
        "years_since_entry_lo": [None],
        "years_since_entry_hi": [None],
        "probability": [0.5],
    }
)


def _law(thousands, source=SOURCE, unit_column=None):
    groups = {name: (name,) for _, name in thousands}
    return AlignedExitLaw(
        ExitLawShape(SHAPE, source),
        ComponentControls(
            thousands,
            ControlDirection.OUTFLOW,
            ControlUniverse.RESIDENT_ROSTER,
            source,
        ),
        ExitUnitRule(unit_column, source),
        ExitCategoryRule(
            groups, lambda frame, context: frame["group"], source
        ),
        ExitTimingConvention(0.5, source),
    )


def _group(rows, year):
    return rows["group"].tolist()


def _other_group(rows, year):
    return rows["group"].map({"A": "B", "B": "A"}).tolist()


def _law_pair(rule=_group, bundle=None, source=SOURCE, order=1, provider=None):
    """Three people each in A and B; one of A leaves, and two of B."""
    law = _law({(2026, "A"): 0.001, (2026, "B"): 0.002}, source)
    roster = _roster([1.0] * 6, group=list("AABBAB"), foreign_born=False)

    def inputs():
        hazard = law
        if provider is not None:
            categories = replace(law.categories, category_of=provider())
            hazard = replace(law, categories=categories)
        return _inputs(
            initial_slice=roster.iloc[::order],
            # A step may hand its rows on in any order.
            modules=_modules(mortality=lambda f, c, r: f.iloc[::order].copy()),
            emigration_hazard=hazard,
            invented_sources=source is SOURCE,
        )

    return _aligned(
        inputs,
        2026,
        bundle=bundle
        or TargetBundle.from_controls(
            law.controls,
            categories=law.categories,
            margin="emigration",
            years=[2026],
            tolerance=0.0,
        ),
        rules=_rules(emigration=rule),
        grid=_grid(2026, emigration=("A", "B")),
    )


@pytest.mark.parametrize("order", [1, -1])
def test_departures_are_counted_in_the_exit_laws_own_categories(order):
    pair = _law_pair(order=order)
    lost = _people(pair.aligned, KIND.EMIGRATION, 2026)
    assert len({1, 2, 5} & set(lost)) == 1
    assert len({3, 4, 6} & set(lost)) == 2
    checked = pair.fidelity["emigration", 2026].set_index("stratum")
    assert checked["total"].to_dict() == {"A": 1.0, "B": 2.0}
    assert set(checked["status"]) == {"checked"}


@pytest.mark.parametrize("bundle", [None, _bundle()])
def test_reversed_labels_are_refused_before_anything_is_chosen(
    bundle, monkeypatch
):
    chosen = []
    choose = aligned_run.select_units
    monkeypatch.setattr(
        aligned_run,
        "select_units",
        lambda *args, **kwargs: chosen.append(1) or choose(*args, **kwargs),
    )
    with pytest.raises(CategoriesDiffer, match="person 1 ") as caught:
        _law_pair(_other_group, bundle)
    assert caught.value.code == "CATEGORIES_DIFFER"
    assert chosen == []


@pytest.mark.parametrize(
    "targets",
    [
        (("A", 2.0), ("B", 1.0)),
        (("A", 1.0), ("B", 2.0 + 1e-9)),
        (("A", 1.0), ("B", 2.0), ("C", 0.0)),
    ],
)
def test_targets_beside_an_exit_law_are_its_own_controls(targets):
    bundle = _bundle(*(("emigration", 2026, *each) for each in targets))
    grid = _grid(2026, emigration=("A", "B", "C"))
    law = _law({(2026, "A"): 0.001, (2026, "B"): 0.002})
    ran = []

    def inputs():
        return _inputs(
            initial_slice=_roster([1.0] * 6, group="A", foreign_born=False),
            modules=_modules(mortality=lambda f, c, r: ran.append(1) or f),
            emigration_hazard=law,
        )

    with pytest.raises(CategoriesDiffer):
        _aligned(
            inputs,
            2026,
            bundle=bundle,
            rules=_rules(emigration=_group),
            grid=grid,
        )
    assert ran == []


def test_an_unread_target_beside_an_exit_law_is_allowed():
    unread = [
        Target("emigration", 2026, name, None, None, "unread", unit="persons")
        for name in ("A", "B")
    ]
    pair = _law_pair(bundle=TargetBundle(unread, SOURCE))
    _same(pair.unaligned, pair.aligned)


def test_a_production_run_keeps_the_exit_laws_frozen_sources():
    frozen = ConventionSource("a published table", ConventionStatus.FROZEN)
    pair = _law_pair(source=frozen)
    assert pair.aligned.kind == pair.unaligned.kind == "production"
    assert pair.aligned.sources == pair.unaligned.sources
    assert pair.aligned.sources["exit_law"]["controls"]["status"] == "frozen"


def test_the_units_are_asked_once_a_year():
    """Fresh providers alternate between a couple and two single people."""
    asked = []

    class Alternating(Hazard):
        def __init__(self):
            super().__init__({}, {})
            self.calls = 0

        def __call__(self, frame, context):
            chance = 0.5 if context.year == 2026 else 0.8
            return np.full(len(frame), chance)

        def exit_unit_leads(self, frame, context):
            asked.append(context.year)
            self.calls += 1
            ids = frame["person_id"].to_numpy()
            return np.full(len(ids), ids[0]) if self.calls % 2 else ids

    def inputs():
        return _inputs(
            initial_slice=_roster([1, 1]),
            modules=_modules(),
            emigration_hazard=Alternating(),
        )

    pair = _aligned(inputs, 2027, ("emigration", 2026, "all", 0.0))
    assert asked == [2026, 2027, 2026, 2027]
    _same(pair.unaligned, pair.aligned)
    assert len(_people(pair.aligned, KIND.EMIGRATION, 2027)) == 1


def test_a_fertility_step_keeps_the_chances_it_was_built_with():
    """The source says 1 after the step was built with 0.5; all draw 0.9."""

    def inputs():
        table = _table(0.5, decades=(1990, 2000))
        step = LiveRosterFertility(
            _components(table),
            BirthDecadeRule("zero_outside_fit", SOURCE),
            _materializer([]),
            draws=lambda ids, context: [0.9] * len(ids),
        )
        table.update(dict.fromkeys(table, 1.0))
        return _inputs(_roster([1, 2, 4]), _modules(fertility=step))

    pair = _aligned(inputs, 2027, ("births", 2026, "all", 0.0))
    for result in (pair.unaligned, pair.aligned):
        for year in (2026, 2027):
            assert _people(result, KIND.BIRTH, year) == []


@pytest.mark.parametrize("later", [False, True])
def test_departures_before_the_first_birth_choice_must_repeat(later):
    """A shared hazard says 0 and then 1 for person 1, births come after."""
    calls = []

    def hazard(frame, context):
        calls.append(None)
        first = 0.0 if len(calls) == 1 else 1.0
        return np.where(frame["person_id"].eq(1), first, 0.0)

    targets = [("births", 2026, "all", 0.0)]
    if later:
        # A target of another year doesn't speak for the departures of 2026.
        targets.append(("emigration", 2027, "all", 0.0))

    def inputs():
        made = _birth_inputs(draws=(0.9, 0.9, 0.9))
        step = _fertility(0.5, lambda ids, context: [0.9] * len(ids))
        return replace(
            made, modules=_modules(fertility=step), emigration_hazard=hazard
        )

    with pytest.raises(ReplayInputsDiffer):
        _aligned(inputs, 2027 if later else 2026, *targets)


def test_the_order_of_rows_is_no_difference_between_the_starts():
    calls = []

    def inputs():
        calls.append(None)
        made = _birth_inputs()
        rows = made.initial_slice.iloc[:: 1 if len(calls) == 1 else -1]
        return replace(made, initial_slice=rows)

    target = ("births", 2026, "all", 3.0)
    pair = _aligned(inputs, 2026, target)
    assert len(calls) == 2
    _same(pair.aligned, _aligned(_birth_inputs, 2026, target).aligned)


def test_uniforms_follow_a_persons_place_and_not_their_number():
    """Persons 2 and 3 have places 0 and 1: uniforms 0.6745 and 0.1267."""

    def inputs():
        return _inputs(
            initial_slice=_roster([1, 1], person_id=[2, 3]),
            modules=_modules(),
            emigration_hazard=Hazard({2: 0.5, 3: 0.5}),
        )

    pair = _aligned(inputs, 2026, ("emigration", 2026, "all", 1.0))
    assert _people(pair.aligned, KIND.EMIGRATION, 2026) == [3]
    used = pair.choices["emigration", 2026].outcomes.set_index("unit_id")
    assert used["aligned"].to_dict() == {2: False, 3: True}


def test_departures_are_added_up_by_unit_first():
    """0.1 + 0.2 is 0.30000000000000004, and 0.3 more is not 0.6."""

    def inputs():
        return _inputs(
            initial_slice=_roster([0.1, 0.2, 0.3, 1.0]),
            modules=_modules(),
            emigration_hazard=Hazard({1: 0.5, 2: 0.5, 3: 0.5, 4: 0.1}, {2: 1}),
        )

    pair = _aligned(inputs, 2026, ("emigration", 2026, "all", 0.61))
    assert _people(pair.aligned, KIND.EMIGRATION, 2026) == [1, 2, 3]
    checked = pair.fidelity["emigration", 2026]
    assert checked["total"].tolist() == [0.6000000000000001]
    assert checked["status"].tolist() == ["checked"]


def test_chances_follow_the_number_of_earlier_births():
    """0.2 for a first child and 0.8 for a second; draws of 0.1 and 0.4."""
    table = {
        key: 0.8 if key[1] else 0.2 for key in _table(1.0, decades=(2000,))
    }

    def inputs():
        step = LiveRosterFertility(
            _components(table),
            BirthDecadeRule("zero_outside_fit", SOURCE),
            _materializer([]),
            draws=lambda ids, context: [0.1, 0.4],
        )
        roster = _roster([1, 1], parity=pd.array([0, 1], dtype="Int64"))
        return _inputs(roster, _modules(fertility=step))

    pair = _aligned(inputs, 2026, ("births", 2026, "all", 1.0))
    after = pair.aligned.projection.slices[-1].set_index("person_id")
    assert after.loc[[1, 2], "parity"].tolist() == [0, 2]


def test_a_wedding_of_the_year_is_in_the_mothers_label():
    """Everybody marries in 2026, before the births of that year."""

    def wedding(frame, context, rng):
        return MaritalStepResult(
            frame.assign(marital_status="married"),
            no_marital_transitions(frame, context, rng).births,
        )

    def inputs():
        made = _birth_inputs()
        return replace(
            made,
            initial_slice=made.initial_slice.assign(marital_status="single"),
            modules=replace(made.modules, marital_core=wedding),
        )

    pair = _aligned(
        inputs,
        2026,
        ("births", 2026, "married", 3.0),
        rules=_rules(births=lambda rows, year: rows["marital_status"]),
        grid=_grid(2026, births=("single", "married")),
    )
    assert _cell(pair.aligned_table, "births", 2026, "married") == 3.0
    assert pair.stratum_changes.empty


def test_categories_are_asked_again_in_the_next_year():
    """Everybody changes groups in 2027. One of A leaves a year, two of B."""

    def groups(rows, year):
        return (_group if year == 2026 else _other_group)(rows, year)

    controls = {}
    for year in (2026, 2027):
        controls |= {(year, "A"): 0.001, (year, "B"): 0.002}
    law = _law(controls)
    law = replace(
        law,
        categories=replace(
            law.categories,
            category_of=lambda rows, context: groups(rows, context.year),
        ),
    )
    roster = _roster([1.0] * 10, group=list("AABBABABAB"), foreign_born=False)
    pair = _aligned(
        lambda: _inputs(roster, _modules(), emigration_hazard=law),
        2027,
        bundle=TargetBundle.from_controls(
            law.controls,
            categories=law.categories,
            margin="emigration",
            years=[2026, 2027],
            tolerance=0.0,
        ),
        rules=_rules(emigration=groups),
        grid=_grid(2027, emigration=("A", "B")),
    )
    of_a = {1, 2, 5, 7, 9}
    for year, expected in ((2026, 1), (2027, 2)):
        lost = set(_people(pair.aligned, KIND.EMIGRATION, year))
        assert len(lost) == 3
        assert len(lost & of_a) == expected


def test_a_refused_run_leaves_no_line_in_the_steps_log():
    """The table ends with births of 2029, so girls of 2026 are asked."""
    log = {}
    step = partial(replace, _asking(2020), entry_year_log=log)
    with pytest.raises(LaterGirlsNotAsked, match="2030.*2045"):
        _aligned(partial(_long_inputs, step), 2045)
    assert log == {}


def test_changing_categories_use_the_first_answer():
    calls = []

    def provider():
        years = []
        calls.append(years)

        def label(rows, context):
            years.append(context.year)
            return (_group if len(years) == 1 else _other_group)(
                rows, context.year
            )

        return label

    pair = _law_pair(provider=provider, order=-1)
    lost = set(_people(pair.aligned, KIND.EMIGRATION, 2026))
    assert len({1, 2, 5} & lost) == 1
    assert len({3, 4, 6} & lost) == 2
    checked = pair.fidelity["emigration", 2026].set_index("stratum")
    assert checked["total"].to_dict() == {"A": 1.0, "B": 2.0}
    assert calls == [[2026], [2026]]
    with pytest.raises(CategoriesDiffer):
        _law_pair(rule=_other_group, provider=provider)


@pytest.mark.parametrize(
    "answer",
    [
        lambda rows: rows["group"].iloc[::-1],
        lambda rows: rows["group"].iloc[:-1].tolist(),
        lambda rows: [*rows["group"].iloc[:-1], "C"],
        lambda rows: "AABBAB",
        lambda rows: iter(rows["group"].tolist()),
    ],
    ids=["another order", "one too few", "unknown", "one text", "once"],
)
@pytest.mark.parametrize("broken", [0, 1])
def test_a_broken_answer_on_categories_is_refused(answer, broken):
    """In the run as drawn and, if only that one breaks, in the aligned one."""
    asked = []

    def provider():
        run = len(asked)
        asked.append(None)
        return lambda rows, context: (
            answer(rows) if run == broken else rows["group"].tolist()
        )

    with pytest.raises(ExitCategoryInvalid):
        _law_pair(provider=provider)


def test_category_request_for_other_people_in_the_same_year_is_refused():
    choices = aligned_run._Choices(_rules(emigration=_group), _bundle())
    hazard = aligned_run._AlignedHazard(_law({(2026, "A"): 0.001}), choices)
    rows = _roster([1.0, 1.0], group="A", foreign_born=False)
    context = PeriodContext(1, 2026, 0, {})
    hazard.inner(rows, context)
    with pytest.raises(CategoriesDiffer):
        hazard.inner(rows.assign(person_id=[1, 3]), context)
