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
    CertainBirthWithheld,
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
from populace_dynamics.engine.loop import PeriodContext, PeriodModules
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
    ConventionSource,
    ConventionStatus,
)
from populace_dynamics.open_population.errors import (
    ControlSourceUnavailable,
)
from populace_dynamics.open_population.exits import (
    EMIGRATION_STREAM_TAG,
    no_marital_transitions,
)
from populace_dynamics.open_population.harness import (
    ProductionRequest,
    run_production,
)
from populace_dynamics.open_population.live_fertility import (
    BirthDecadeRule,
    LiveRosterFertility,
)
from populace_dynamics.open_population.relational import ExitAwareMaritalStep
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
    given = {"reserved_real_ids": (), "invented_sources": True} | values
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
            scheduled_entries={2026: cohort},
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
        {2026: inputs().scheduled_entries[2026]},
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
def test_a_pair_from_invented_sources_is_a_rehearsal(invented):
    def inputs():
        return _inputs(_roster([1]), _modules(), invented_sources=invented)

    assert _aligned(inputs, 2026).rehearsal is invented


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


def test_a_known_target_needs_an_available_cell():
    grid = _grid(2026)
    grid["reason"] = grid["reason"].astype(object)
    row = grid["margin"].eq("births")
    grid.loc[row, "available"] = False
    grid.loc[row, "reason"] = "not published"
    with pytest.raises(AlignmentCoverage):
        _aligned(_birth_inputs, 2026, ("births", 2026, "all", 3.0), grid=grid)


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


def _world(seed):
    """Draw a roster, a cohort a year, chances and pairs of one sex."""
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
            scheduled_entries={y: f.copy() for y, f in frames.items()},
        )

    return inputs, frames, int(rng.integers(1000))


def _plain(inputs, draw):
    made = inputs()
    return run_production(
        made.initial_slice,
        made.modules,
        _request(END, draw),
        emigration_hazard=made.emigration_hazard,
        scheduled_entries=made.scheduled_entries,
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
    inputs, frames, draw = _world(seed)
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
