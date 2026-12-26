"""Check that one run meets both migration totals, on invented people only.

Follow ``docs/design/open_population.md`` §§3.1, 5.4 and 7. The worked cases
fix the weight of arrivals by hand. The properties rebuild the people at risk
from the slices, the schedule and the declared events, never from the account
that the run itself returns.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, fields, replace
from functools import partial
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.cola_track_a.adapters import (
    adopt_marital_state,
    widowhood_marital_step,
)
from populace_dynamics.engine.accounting import PopulationEventKind
from populace_dynamics.engine.loop import PeriodContext, PeriodModules
from populace_dynamics.engine.steps import advance_age, apply_mortality
from populace_dynamics.models.family_transitions.components.fertility import (
    FERTILITY_AGE_HI,
    FERTILITY_AGE_LO,
)
from populace_dynamics.open_population.conventions import (
    ComponentControls,
    ControlDirection,
    ControlUniverse,
    ConventionSource,
    ConventionStatus,
    ExitTimingConvention,
)
from populace_dynamics.open_population.errors import (
    ControlSourceUnavailable,
    OpenPopulationError,
    TimingBridgeUnresolved,
)
from populace_dynamics.open_population.exit_law import (
    AlignedExitLaw,
    ExitCategoryRule,
    ExitControlBeyondRiskSet,
    ExitLawShape,
    ExitUnitRule,
)
from populace_dynamics.open_population.exits import no_marital_transitions
from populace_dynamics.open_population.gates import GateRunRequest, run_gate
from populace_dynamics.open_population.inflow_controls import (
    InvalidInflowDonor,
    TimingBridge,
    inflow_schedule_builder,
)
from populace_dynamics.open_population.joint_run import (
    ArrivalPlan,
    EntrantColumnRefused,
    JointControlsUnreachable,
    JointExitUnitUnsupported,
    JointRunNotSettled,
    JointTimingMismatch,
    NetMigrationOpen,
    run_joint,
)
from populace_dynamics.open_population.live_fertility import (
    BirthDecadeRule,
    LiveRosterFertility,
)
from populace_dynamics.open_population.newborn import (
    SexRatioPin,
    append_newborn_packet,
)
from populace_dynamics.open_population.relational import ExitAwareMaritalStep

START = 2025
FIRST = START + 1
SOURCE = ConventionSource("invented convention", ConventionStatus.INVENTED)
FLOWS = ("opening", "births", "arrivals", "deaths", "departures", "closing")
JOINT = (
    "inflow_control",
    "outflow_control",
    "arriving_weight_needed",
    "expected_departures",
    "arrival_deaths_expected",
    "arrival_deaths_drawn",
)
ARRIVAL_COLUMNS = [JOINT[i] for i in (0, 2, 4, 5)]
DEPARTURE_COLUMNS = [JOINT[i] for i in (1, 3)]
WORLDS = 14


def _roster(weights, ages=None):
    size = len(weights)
    ages = [60] * size if ages is None else ages
    return pd.DataFrame(
        {
            "person_id": np.arange(1, size + 1, dtype=np.int64),
            "year": START,
            "age": np.asarray(ages, dtype=np.int64),
            "sex": ["female" if i % 2 else "male" for i in range(size)],
            "birth_year": START - np.asarray(ages, dtype=np.int64),
            "weight": np.asarray(weights, dtype=float),
            "foreign_born": False,
            "parity": pd.array([0] * size, dtype="Int64"),
        }
    )


def _donors(weights=(1.0, 1.0), ages=(30, 31)):
    size = len(weights)
    return pd.DataFrame(
        {
            "person_id": np.arange(501, 501 + size, dtype=np.int64),
            "weight": np.asarray(weights, dtype=float),
            "entry_age": np.asarray(ages, dtype=np.int64),
            "is_female": [i % 2 == 0 for i in range(size)],
            "source_year": 2024,
            "peinusyr": 28,
            "prcitshp": 5,
            "penatvty": 303,
            "foreign_born": True,
            "parity": np.arange(size, dtype=np.int64),
        }
    )


def _shape(risks):
    """Give each age its risk. ``risks`` maps ages, and None maps the rest."""
    rows = []
    for sex in ("female", "male"):
        cells = []
        for age in range(121):
            risk = risks.get((age, sex), risks.get(age, risks[None]))
            if cells and cells[-1][2] == risk:
                cells[-1][1] = age
            else:
                cells.append([age, age, risk])
        for foreign in (False, True):
            for low, high, risk in cells:
                rows.append(
                    {
                        "age_lo": low,
                        "age_hi": high,
                        "sex": sex,
                        "foreign_born": foreign,
                        "years_since_entry_lo": 0 if foreign else None,
                        "years_since_entry_hi": 120 if foreign else None,
                        "probability": risk,
                    }
                )
    return ExitLawShape(pd.DataFrame(rows), SOURCE)


def _controls(persons, direction, start=FIRST):
    """Turn yearly rows of persons by component into thousands."""
    return ComponentControls(
        {
            (start + i, name): value / 1000
            for i, row in enumerate(persons)
            for name, value in row.items()
        },
        direction,
        ControlUniverse.RESIDENT_ROSTER,
        SOURCE,
    )


def _law(outflow, *, share=1.0, risks=None, unit=None):
    return AlignedExitLaw(
        shape=_shape({None: 0.5} if risks is None else risks),
        controls=_controls(
            [{"out": d} for d in outflow], ControlDirection.OUTFLOW
        ),
        units=ExitUnitRule(unit, SOURCE),
        categories=ExitCategoryRule.pooled(("out",), SOURCE),
        timing=ExitTimingConvention(share, SOURCE),
    )


class _Rates:
    """Give the chance of dying by age, or by age and sex."""

    def __init__(self, table=None):
        self.table = {} if table is None else table

    def _one(self, age, sex):
        return self.table.get(
            (int(age), sex),
            self.table.get(int(age), self.table.get(None, 0.0)),
        )

    def probabilities(self, frame):
        return np.array(
            [
                self._one(a, s)
                for a, s in zip(frame["age"], frame["sex"], strict=True)
            ],
            dtype=float,
        )

    def donors(self, donors, year):
        return [
            self._one(a, "female" if f else "male")
            for a, f in zip(
                donors["entry_age"], donors["is_female"], strict=True
            )
        ]


def _plan(
    inflow, *, donors=None, share=1.0, exposure=None, rates=None, link=None
):
    rows = [c if isinstance(c, dict) else {"in": c} for c in inflow]
    exposure = {"in": 0.0} if exposure is None else exposure
    return ArrivalPlan(
        donors=_donors() if donors is None else donors,
        controls=_controls(rows, ControlDirection.INFLOW),
        bridge=TimingBridge(
            exposure, ExitTimingConvention(share, SOURCE), SOURCE
        ),
        death_chance=(_Rates() if rates is None else rates).donors,
        carried_columns=("parity",),
        control_provenance={"table": "invented"},
        donor_provenance={"pool": "invented"},
        link=link,
    )


def _unchanged(frame, *args):
    return frame


def _modules(rates=None, *, fertility=_unchanged, mortality=None):
    if mortality is None:
        mortality = partial(
            apply_mortality, model=_Rates() if rates is None else rates
        )
    return PeriodModules(
        mortality=mortality,
        aging=advance_age,
        marital_core=no_marital_transitions,
        fertility=fertility,
        disability=_unchanged,
        earnings=_unchanged,
        claiming=_unchanged,
        household_composition=_unchanged,
    )


def _fertility(chance):
    return LiveRosterFertility(
        SimpleNamespace(
            fertility={
                (age, parity, decade): chance
                for age in range(FERTILITY_AGE_LO, FERTILITY_AGE_HI + 1)
                for parity in range(4)
                for decade in range(1970, 2030, 10)
            }
        ),
        BirthDecadeRule("zero_outside_fit", SOURCE),
        partial(append_newborn_packet, sex_ratio=SexRatioPin(0.5, SOURCE)),
    )


def _run(roster, plan, law, *, years=1, rates=None, draw=0, **kwargs):
    given = {
        "production": False,
        "reserved_real_ids": (),
        "net_migration_open": "accepted_for_a_test",
    } | kwargs
    make_modules = given.pop("make_modules", lambda: _modules(rates))
    return run_joint(
        roster,
        make_modules,
        GateRunRequest(START + years, draw_index=draw),
        arrivals=plan,
        exit_law=law,
        **given,
    )


def _events(run, kind, year):
    return {
        event.person_id: event.weight
        for event in run.population.events
        if event.kind is kind and event.year == year
    }


def _at_risk(run, year, frames=None):
    """Rebuild the exit law's table, with dead arrivals at weight 0."""
    frame = run.population.projection.slices[year - START - 1]
    if frames is None:
        frames = {} if run.schedule is None else run.schedule.frames
    cohort = frames.get(year)
    arrived = set() if cohort is None else set(cohort["person_id"])
    if cohort is not None:
        frame = pd.concat([frame, cohort], ignore_index=True, sort=False)
    dead = frame["person_id"].isin(
        list(_events(run, PopulationEventKind.DEATH, year))
    )
    arrival = frame["person_id"].isin(list(arrived))
    frame.loc[dead & arrival, "weight"] = 0.0
    keep = ~dead | arrival
    return (
        frame.loc[keep].reset_index(drop=True),
        arrival[keep].to_numpy(),
    )


def _chances(run, law, year, frames=None):
    table, arrival = _at_risk(run, year, frames)
    context = PeriodContext(year - START, year, 0, {})
    return table, arrival, law(table, context)


def _case(others, inflow, outflow, *, share=1.0, exposure=None, **kwargs):
    rates = kwargs.pop("rates", None)
    risks = kwargs.pop("risks", None)
    law = _law([outflow], share=share, risks=risks)
    plan = _plan([inflow], share=share, exposure=exposure, rates=rates)
    return _run(_roster(others), plan, law, rates=rates, **kwargs), law


# ---- cases worked by hand -------------------------------------------------


@pytest.mark.parametrize(
    "others, inflow, outflow, options, annual, weight, fault",
    [
        pytest.param(875, 100, 200, {}, 0.2, 125, 100, id="raw-control"),
        pytest.param(
            875,
            100,
            200,
            {"rates": _Rates({31: 1.0})},
            0.2,
            250,
            127.08,
            id="deaths-in-survival",
        ),
        pytest.param(
            825,
            {"on_arrival": 50, "year_end": 100},
            200,
            {"exposure": {"on_arrival": 1.0, "year_end": 0.0}},
            0.2,
            175,
            186.95,
            id="exposure-by-component",
        ),
        pytest.param(
            1000, 100, 385, {"share": 0.5}, 0.36, 125, 111.91, id="half-year"
        ),
        pytest.param(
            10,
            100,
            115,
            {},
            115 / (10 + 209.7672),
            (205 + math.sqrt(205**2 + 4000)) / 2,
            100,
            id="refused-first-trial",
        ),
    ],
)
def test_one_year_by_hand(
    others, inflow, outflow, options, annual, weight, fault
):
    run, law = _case([others], inflow, outflow, **options)
    row = run.years.iloc[0]
    assert row["arriving_weight_needed"] == pytest.approx(weight, rel=1e-9)
    assert run.schedule.total_weight() == pytest.approx(weight, rel=1e-9)
    assert abs(weight - fault) > 1
    _, arrival, chance = _chances(run, law, FIRST)
    assert chance[~arrival] == pytest.approx(annual, abs=1e-6)
    entry = 1 - (1 - annual) ** options.get("share", 1.0)
    assert chance[arrival] == pytest.approx(entry, abs=1e-6)
    assert row["expected_departures"] == pytest.approx(outflow, rel=1e-9)
    assert run.passes == 2


def test_quadratic_case_has_the_named_root():
    weight = (205 + math.sqrt(205**2 + 4000)) / 2
    assert weight == pytest.approx(209.7672, abs=5e-5)


def test_no_weight_fits_when_one_donor_never_leaves():
    with pytest.raises(JointControlsUnreachable) as caught:
        _case([10], 100, 115, risks={None: 0.5, 31: 0.0})
    assert caught.value.code == "JOINT_CONTROLS_UNREACHABLE"


def test_arrivals_who_all_leave_still_fit_when_counted_on_arrival():
    """The bridge never divides by a survival of zero for exposure 1."""
    run, law = _case(
        [1000], 100, 500, exposure={"in": 1.0}, risks={None: 0.1, 60: 0.05}
    )
    assert run.years["arriving_weight_needed"].tolist() == [100.0]
    # The scale solves 0.1 * s * 100 + 0.05 * s * 1000 = 500.
    _, arrival, chance = _chances(run, law, FIRST)
    assert chance[~arrival] == pytest.approx(25 / 60, rel=1e-12)
    assert chance[arrival] == pytest.approx(50 / 60, rel=1e-12)
    full, law = _case(
        [1000], 100, 900, exposure={"in": 1.0}, risks={None: 0.1, 60: 0.05}
    )
    _, arrival, chance = _chances(full, law, FIRST)
    assert chance[arrival].tolist() == [1.0, 1.0]
    assert chance[~arrival] == pytest.approx(0.8, rel=1e-12)
    assert full.years["arriving_weight_needed"].tolist() == [100.0]


def test_an_annual_chance_that_rounds_to_one_ends_no_search():
    """At weight 100, e is 0.99999 and q is 1 - 1e-20, which rounds to 1."""
    run, law = _case([1000], 100, 1099.999, share=0.25)
    weight = run.years["arriving_weight_needed"].iloc[0]
    _, arrival, chance = _chances(run, law, FIRST)
    assert weight * (1 - chance[arrival][0]) == pytest.approx(100, rel=1e-9)
    assert 1000 * chance[~arrival][0] + weight - 100 == pytest.approx(
        1099.999, rel=1e-9
    )


def test_chances_of_the_entry_year_are_never_made_annual():
    """All 99 leavers come from one donor, so 199 arrive and 100 stay.

    That donor leaves with chance 99 / 99.5. A year's chance would then be
    1 - 0.005025 ** 10, which rounds to one.
    """
    run, law = _case([1000], 100, 99, share=0.1, risks={None: 0.0, 30: 0.5})
    row = run.years.iloc[0]
    assert row["arriving_weight_needed"] == pytest.approx(199, rel=1e-9)
    assert run.schedule.total_weight() == pytest.approx(199, rel=1e-9)
    table, arrival, chance = _chances(run, law, FIRST)
    assert chance[arrival] == pytest.approx([99 / 99.5, 0], rel=1e-9)
    stayers = math.fsum((table["weight"] * (1 - chance))[arrival])
    assert stayers == pytest.approx(100, rel=1e-9)
    assert _bridge(run)["mean_entry_year_survival"] == {
        FIRST: pytest.approx(100 / 199, rel=1e-9)
    }
    assert _bridge(run)["entry_year_exit_share"] == 0.1


@pytest.mark.parametrize("outflow", [100, 300, 500])
def test_few_stayers_among_many_leavers_still_meet_their_control(outflow):
    """Nobody else leaves, so one stayer needs one more than the leavers."""
    run, law = _case([1000], 1, outflow, risks={None: 0.5, 60: 0.0})
    table, arrival, chance = _chances(run, law, FIRST)
    stayers = math.fsum((table["weight"] * (1 - chance))[arrival])
    assert stayers == pytest.approx(1, rel=1e-9)
    assert run.schedule.total_weight() == pytest.approx(outflow + 1)


def test_a_control_too_small_to_confirm_is_refused():
    """A ten-millionth of a person among 1,000 is lost to rounding."""
    with pytest.raises(JointControlsUnreachable) as caught:
        _case([1000], 1e-7, 1000, risks={None: 0.5, 60: 0.0})
    assert caught.value.code == "JOINT_CONTROLS_UNREACHABLE"


def _bridge(run):
    return run.schedule.provenance["timing_bridge"]


def test_the_record_holds_the_survival_that_was_settled():
    """The weight fits at once, and 200 of 1,000 people leave."""
    run, _ = _case([900], 100, 200, exposure={"in": 1.0})
    assert run.passes == 1
    assert run.years["arriving_weight_needed"].tolist() == [100.0]
    record = _bridge(run)
    assert record["mean_entry_year_survival"] == {
        FIRST: pytest.approx(0.8, rel=1e-12)
    }
    assert record["scheduled_thousands"] == {FIRST: 0.1}
    # One of two donors dies, and the other leaves with chance 0.2.
    run, _ = _case(
        [950], 100, 200, exposure={"in": 1.0}, rates=_Rates({31: 1.0})
    )
    assert _bridge(run)["mean_entry_year_survival"][FIRST] == pytest.approx(
        0.4, rel=1e-12
    )


def test_a_year_without_arrivals_records_no_survival():
    """Whoever leaves in it, no arrival had a chance to."""
    rates = _Rates({31: 1.0})
    plan = _plan([100, 0], exposure={"in": 1.0}, rates=rates)
    settled = _run(
        _roster([100] * 10), plan, _law([200, 1]), years=2, rates=rates
    )
    record = _bridge(settled)["mean_entry_year_survival"]
    assert list(record) == [FIRST, FIRST + 1]
    assert record[FIRST] == pytest.approx(0.5 * (1 - 200 / 1050), rel=1e-12)
    assert record[FIRST + 1] is None
    # Without departures, only deaths count, and those are known.
    alone = _run(_roster([1000]), plan, None, years=2)
    assert _bridge(alone)["mean_entry_year_survival"] == {
        FIRST: 0.5,
        FIRST + 1: 0.5,
    }


@pytest.mark.parametrize("name", ["weight", "person_id"])
def test_donors_are_checked_before_their_shares(name):
    """The builder that makes the schedule uses the same name."""
    donors = _donors()
    plan = _plan([100], donors=donors.drop(columns=name))
    for law in (None, _law([200])):
        with pytest.raises(InvalidInflowDonor) as caught:
            _run(_roster([875]), plan, law)
        assert caught.value.code == "INVALID_INFLOW_DONOR"
    with pytest.raises(InvalidInflowDonor):
        inflow_schedule_builder(
            plan.donors,
            plan.controls,
            [FIRST],
            bridge=plan.bridge,
            mortality_probability=plan.death_chance,
            annual_exit_probability=lambda d, y: [0.0] * len(d),
            control_provenance={},
            donor_provenance={},
            production=False,
        )
    doubled = pd.concat([donors, donors[[name]]], axis=1)
    with pytest.raises(InvalidInflowDonor):
        _run(_roster([875]), _plan([100], donors=doubled), None)


def test_the_order_of_the_donors_changes_nobodys_draw():
    donors = _donors((1.0, 3.0, 2.0), (30, 31, 32))
    rates = _Rates({None: 0.5, 60: 0.0, 32: 0.25})
    closing = set()
    for draw in range(8):
        runs = [
            _run(
                _roster([1000]),
                _plan([100], donors=donors.iloc[order], rates=rates),
                _law([200]),
                rates=rates,
                draw=draw,
            )
            for order in ([0, 1, 2], [2, 1, 0], [1, 2, 0])
        ]
        for other in runs[1:]:
            pd.testing.assert_frame_equal(other.years, runs[0].years)
            pd.testing.assert_frame_equal(
                other.schedule.frames[FIRST], runs[0].schedule.frames[FIRST]
            )
        closing.add(runs[0].years["closing_weight"].iloc[0])
    assert len(closing) > 1


def _left(run, year):
    return set(_events(run, PopulationEventKind.EMIGRATION, year))


def test_a_unit_of_two_stays_or_leaves_together():
    roster = _roster([1, 1]).assign(unit=7)
    left = [
        _left(_run(roster, None, _law([1], unit="unit"), draw=draw), FIRST)
        for draw in range(12)
    ]
    assert left[0] == set()
    assert {frozenset(each) for each in left} == {
        frozenset(),
        frozenset({1, 2}),
    }


def test_two_arrivals_in_one_unit_leave_together_a_year_later():
    roster = _roster([2]).assign(unit=7)
    plan = replace(
        _plan([2, 0], donors=_donors().assign(unit=8), share=0.0),
        carried_columns=("unit",),
    )
    law = _law([0, 2], unit="unit", share=0.0)
    seen = set()
    for draw in range(12):
        run = _run(roster, plan, law, years=2, draw=draw)
        assert _left(run, FIRST) == set()
        seen.add(frozenset(_left(run, FIRST + 1) & {2, 3}))
    assert seen == {frozenset(), frozenset({2, 3})}


def _nobody_leaves_draw():
    for draw in range(500):
        run, _ = _case([875], 100, 200, draw=draw)
        if not _events(run, PopulationEventKind.EMIGRATION, FIRST):
            return draw
    raise AssertionError("no such draw")


def test_a_later_year_waits_until_the_earlier_one_is_settled():
    """The unsettled first pass would face 975 at risk against 990."""
    draw = _nobody_leaves_draw()
    law = _law([200, 990])
    run = _run(_roster([875]), _plan([100, 0]), law, years=2, draw=draw)
    assert run.passes == 2
    _, _, chance = _chances(run, law, FIRST + 1)
    assert chance == pytest.approx(0.99, rel=1e-9)
    assert run.years["arriving_weight_needed"].tolist() == [
        pytest.approx(125, rel=1e-9),
        0.0,
    ]
    unsettled = inflow_schedule_builder(
        _donors(),
        _plan([100, 0]).controls,
        [FIRST, FIRST + 1],
        bridge=_plan([100]).bridge,
        mortality_probability=lambda d, y: [0.0] * len(d),
        annual_exit_probability=lambda d, y: [0.0] * len(d),
        control_provenance={},
        donor_provenance={},
        production=False,
    )
    with pytest.raises(ExitControlBeyondRiskSet):
        run_gate(
            _roster([875]),
            _modules(),
            GateRunRequest(START + 2, draw_index=draw),
            schedule_builder=unsettled,
            emigration_hazard=law,
        )


def test_deaths_that_read_weights_never_settle():
    def mortality(frame, context, rng):
        light = frame.loc[frame["person_id"] > 2, "weight"].sum() < 126
        return frame.loc[~(frame["person_id"].eq(2) & light)].copy()

    with pytest.raises(JointRunNotSettled) as caught:
        _run(
            _roster([775, 100]),
            _plan([100]),
            _law([200]),
            make_modules=lambda: _modules(mortality=mortality),
        )
    assert caught.value.code == "JOINT_RUN_NOT_SETTLED"


def test_each_pass_gets_fresh_modules_and_the_same_reserved_ids():
    class Once:
        def __init__(self):
            self.years = set()

        def __call__(self, frame, context, rng):
            if context.year in self.years:
                raise RuntimeError("a mortality step saw a year twice")
            self.years.add(context.year)
            return frame.copy()

    def run(make_modules):
        return _run(
            _roster([875]),
            _plan([100, 100]),
            _law([200, 200]),
            years=2,
            make_modules=make_modules,
            reserved_real_ids=iter([5000]),
        )

    done = run(lambda: _modules(mortality=Once()))
    assert done.passes == 3
    assert done.schedule.frames[FIRST]["person_id"].tolist() == [5001, 5002]
    shared = _modules(mortality=Once())
    with pytest.raises(RuntimeError, match="twice"):
        run(lambda: shared)


# ---- refusals -------------------------------------------------------------


def test_timing_conventions_must_match():
    with pytest.raises(JointTimingMismatch) as caught:
        _run(_roster([875]), _plan([100], share=0.5), _law([200]))
    assert caught.value.code == "JOINT_TIMING_MISMATCH"


def test_exit_units_need_arrivals_without_entry_year_risk():
    roster = _roster([875]).assign(unit=1)
    with pytest.raises(JointExitUnitUnsupported) as caught:
        _run(roster, _plan([100]), _law([200], unit="unit"))
    assert caught.value.code == "JOINT_EXIT_UNIT_UNSUPPORTED"
    # Without entry-year risk or without arrivals nothing has to be inverted.
    alone = _run(roster, None, _law([200], unit="unit"))
    assert alone.years["expected_departures"].tolist() == [
        pytest.approx(200, rel=1e-9)
    ]
    donors = _donors().assign(unit=[2, 3])
    plan = replace(
        _plan([100], donors=donors, share=0.0),
        carried_columns=("parity", "unit"),
    )
    run = _run(roster, plan, _law([200], unit="unit", share=0.0))
    assert run.years["arriving_weight_needed"].tolist() == [100.0]
    assert run.passes == 1


@pytest.mark.parametrize(
    "column",
    ["missing", "weight", "entry_year", "household_id", "spouse_person_id"],
)
def test_carried_columns_refused(column):
    donors = _donors()
    if column != "missing" and column not in donors:
        donors[column] = 1
    with pytest.raises(EntrantColumnRefused) as caught:
        replace(_plan([100], donors=donors), carried_columns=(column,))
    assert caught.value.code == "ENTRANT_COLUMN_REFUSED"


@pytest.mark.parametrize("flow", ["inflow", "outflow"])
def test_missing_control_year_refused_before_any_draw(flow):
    inflow, outflow = [100, 100], [200, 200]
    (inflow if flow == "inflow" else outflow).pop()

    def never():
        raise AssertionError("a pass began")

    with pytest.raises(ControlSourceUnavailable):
        _run(
            _roster([875]),
            _plan(inflow),
            _law(outflow),
            years=2,
            make_modules=never,
        )


def test_other_refusals_pass_through():
    with pytest.raises(ExitControlBeyondRiskSet):
        _run(_roster([875]), None, _law([876]))
    with pytest.raises(TimingBridgeUnresolved):
        _run(
            _roster([875]),
            _plan([100], rates=_Rates({None: 1.0})),
            _law([200]),
        )
    with pytest.raises(ValueError, match="at least one projected year"):
        _run(_roster([875]), _plan([100]), _law([200]), years=0)
    with pytest.raises(ValueError, match="start_year"):
        _run(_roster([]), _plan([100]), _law([0]))


def test_net_migration_must_be_settled_or_accepted():
    """Inflow less outflow is -100, and the run's net migration is -75."""
    run, law = _case([875], 100, 200)
    row = run.years.iloc[0]
    net = row["arriving_weight_needed"] - row["expected_departures"]
    assert net - (100 - 200) == pytest.approx(100 * 0.2 / 0.8, rel=1e-6)

    def never():
        raise AssertionError("a pass began")

    refused = {"make_modules": never}
    for word in (None, "accepted", True):
        with pytest.raises(NetMigrationOpen) as caught:
            _case([875], 100, 200, net_migration_open=word, **refused)
        assert caught.value.code == "NET_MIGRATION_OPEN"
    mixed = {"on_arrival": 1.0, "year_end": 0.999}
    with pytest.raises(NetMigrationOpen, match="year_end"):
        _case(
            [825],
            {"on_arrival": 50, "year_end": 100},
            200,
            exposure=mixed,
            net_migration_open=None,
            **refused,
        )


def test_scheduled_net_migration_exceeds_the_controls_by_w_less_c():
    """Of 250 arrivals 125 die and 25 leave, so 100 are counted."""
    rates = _Rates({31: 1.0})
    run, law = _case([875], 100, 200, rates=rates)
    row = run.years.iloc[0]
    scheduled = row["arriving_weight_needed"] - row["expected_departures"]
    controlled = row["inflow_control"] - row["outflow_control"]
    assert scheduled - controlled == pytest.approx(150, rel=1e-6)
    assert row["arrival_deaths_expected"] == pytest.approx(125, rel=1e-6)
    table, arrival, chance = _chances(run, law, FIRST)
    leavers = math.fsum((table["weight"] * chance)[arrival])
    assert leavers == pytest.approx(25, rel=1e-6)


def test_net_migration_is_closed_without_an_overlap():
    given = {"net_migration_open": None}
    # Everybody is counted on arrival, or nobody leaves in the entry year.
    _case([875], 100, 200, exposure={"in": 1.0}, **given)
    _case([875], 100, 200, share=0.0, **given)
    _run(_roster([875]), _plan([100]), None, **given)
    _run(_roster([875]), None, _law([200]), **given)


def test_a_production_run_needs_frozen_sources():
    given = {"production": True, "net_migration_open": None}
    closed = _plan([100], exposure={"in": 1.0})
    with pytest.raises(TimingBridgeUnresolved):
        _run(_roster([875]), closed, None, **given)
    with pytest.raises(ControlSourceUnavailable):
        _run(_roster([875]), None, _law([200]), **given)
    # What a test accepts, a production run doesn't.
    with pytest.raises(NetMigrationOpen):
        _case([875], 100, 200, production=True)
    with pytest.raises(TypeError, match="production"):
        _case([875], 100, 200, production=1)


@pytest.mark.parametrize("name", ["production", "reserved_real_ids"])
def test_the_caller_must_say(name):
    given = {"production": False, "reserved_real_ids": ()}
    del given[name]
    with pytest.raises(TypeError, match=name):
        run_joint(
            _roster([875]),
            _modules,
            GateRunRequest(FIRST),
            arrivals=None,
            exit_law=None,
            **given,
        )


# ---- what a run returns ---------------------------------------------------


def test_years_leave_an_absent_flow_missing():
    both, law = _case([875], 100, 200)
    assert list(both.years) == [
        "year",
        *(f"{f}_{unit}" for f in FLOWS for unit in ("people", "weight")),
        *JOINT,
    ]
    assert both.years["inflow_control"].tolist() == [100.0]
    assert both.years["outflow_control"].tolist() == [200.0]
    arrivals = _run(_roster([875]), _plan([100]), None).years
    assert arrivals[DEPARTURE_COLUMNS].isna().all(axis=None)
    assert arrivals["arriving_weight_needed"].tolist() == [100.0]
    assert arrivals["departures_people"].tolist() == [0]
    departures = _run(_roster([875]), None, law)
    assert departures.years[ARRIVAL_COLUMNS].isna().all(axis=None)
    assert departures.schedule is None
    neither = _run(_roster([875]), None, None)
    assert neither.years[list(JOINT)].isna().all(axis=None)
    assert list(neither.years) == list(both.years)
    assert neither.passes == 1


def test_arrival_deaths_expected_and_drawn():
    rates = _Rates({30: 0.25, 31: 1.0})
    run, _ = _case([875], 100, 0, rates=rates)
    # Survival is (0.75 + 0) / 2, so 100 stayers need 800 / 3 arrivals.
    row = run.years.iloc[0]
    weight = 800 / 3
    assert row["arriving_weight_needed"] == pytest.approx(weight)
    assert row["arrival_deaths_expected"] == pytest.approx(0.625 * weight)
    drawn = _events(run, PopulationEventKind.DEATH, FIRST)
    assert row["arrival_deaths_drawn"] == pytest.approx(sum(drawn.values()))
    assert row["arrival_deaths_drawn"] >= weight / 2


def test_arrivals_after_everybody_died_need_no_law():
    rates = _Rates({60: 1.0, None: 1 - 2**-40})
    run, _ = _case([875], 100, 0, rates=rates)
    row = run.years.iloc[0]
    assert row["closing_people"] == 0
    assert row["expected_departures"] == 0
    assert row["arriving_weight_needed"] == pytest.approx(100 * 2**40)


def test_carried_columns_reach_arrivals_and_frames_run_again():
    run, law = _case([875], 100, 200)
    cohort = run.schedule.frames[FIRST]
    assert cohort["parity"].dtype == pd.Int64Dtype()
    assert cohort["parity"].tolist() == [0, 1]
    assert cohort["donor_person_id"].tolist() == [501, 502]
    again = run_gate(
        _roster([875]),
        _modules(),
        GateRunRequest(FIRST),
        scheduled_entries=run.schedule.frames,
        emigration_hazard=law,
    )
    pd.testing.assert_frame_equal(
        again.projection.panel, run.population.projection.panel
    )


def _couples(schedule):
    """Put both donors of each cohort into one household as a couple."""
    for year, frame in schedule.frames.items():
        frame["household_id"] = pd.array([9000 + year] * 2, dtype="Int64")
        frame["spouse_person_id"] = pd.array(
            frame["person_id"].tolist()[::-1], dtype="Int64"
        )
    provenance = schedule.provenance | {"families": {"rule": "invented"}}
    return replace(schedule, provenance=provenance)


def test_a_link_adds_families_and_the_whole_schedule_comes_back():
    plain, _ = _case([875], 100, 200)
    run = _run(
        _roster([875]), _plan([100], link=_couples), _law([200]), years=1
    )
    assert run.schedule.provenance["families"] == {"rule": "invented"}
    assert run.schedule.provenance["timing_bridge"]["production"] is False
    assert run.schedule.alignment == plain.schedule.alignment
    cohort = run.schedule.frames[FIRST]
    assert cohort["person_id"].tolist() == [2, 3]
    assert cohort["spouse_person_id"].tolist() == [3, 2]
    assert cohort["parity"].tolist() == [0, 1]
    closing = run.population.projection.slices[-1].set_index("person_id")
    for person in set(closing.index) & {2, 3}:
        assert closing.loc[person, "household_id"] == 9000 + FIRST
    pd.testing.assert_frame_equal(run.years, plain.years)


def test_a_plan_that_carries_nothing_brings_the_same_arrivals():
    bare = replace(_plan([100]), carried_columns=())
    run = _run(_roster([875]), bare, _law([200]))
    assert run.schedule.total_weight() == pytest.approx(125, rel=1e-9)
    assert "parity" not in run.schedule.frames[FIRST]
    carried, _ = _case([875], 100, 200)
    pd.testing.assert_frame_equal(run.years, carried.years)


def test_a_plan_says_whether_arrivals_have_families():
    plan = _plan([100])
    given = {f.name: getattr(plan, f.name) for f in fields(plan)}
    assert given.pop("link") is None
    with pytest.raises(TypeError, match="link"):
        ArrivalPlan(**given)
    run = _run(_roster([875]), plan, _law([200]))
    assert run.schedule.provenance["families"] == "none"
    assert "household_id" not in run.schedule.frames[FIRST]


def _rewritten(value):
    def link(schedule):
        for frame in schedule.frames.values():
            frame["parity"] = pd.array([value] * len(frame), dtype="Int64")
        return schedule

    return link


def _dropped(schedule):
    frames = {k: v.drop(columns="parity") for k, v in schedule.frames.items()}
    return replace(schedule, frames=frames)


def test_a_link_keeps_the_columns_that_the_plan_carries():
    donors = _donors().assign(parity=[2, 2])
    same = _plan([100], donors=donors, link=_rewritten(2))
    run = _run(_roster([875]), same, _law([200]))
    assert run.schedule.frames[FIRST]["parity"].tolist() == [2, 2]
    for link in (_rewritten(pd.NA), _rewritten(3), _dropped):
        with pytest.raises(EntrantColumnRefused) as caught:
            _run(
                _roster([875]),
                _plan([100], donors=donors, link=link),
                _law([200]),
            )
        assert caught.value.code == "ENTRANT_COLUMN_REFUSED"


def _heavier(schedule):
    schedule.frames[FIRST]["weight"] *= 2
    return schedule


def _reordered(schedule):
    frames = {k: v.iloc[::-1] for k, v in schedule.frames.items()}
    return replace(schedule, frames=frames)


@pytest.mark.parametrize(
    "link",
    [
        _heavier,
        _reordered,
        lambda schedule: replace(schedule, frames={}),
        lambda schedule: replace(schedule, alignment={}),
        lambda schedule: replace(
            schedule,
            frames={
                year: frame.drop(columns="entry_age")
                for year, frame in schedule.frames.items()
            },
        ),
    ],
)
def test_a_link_may_only_add(link):
    with pytest.raises(EntrantColumnRefused):
        _run(_roster([875]), _plan([100], link=link), _law([200]))


class _Plain:
    """Compare by identity, as most objects do."""

    def __init__(self, value):
        self.value = value


@dataclass
class _Table:
    """Compare cell by cell, which gives no single answer."""

    cells: np.ndarray


def _recorded(link):
    return replace(
        _plan([60], link=link),
        control_provenance={
            "table": "invented",
            "rows": [1, {"page": 2}],
            "shares": np.array([0.5, np.nan]),
            "cells": pd.DataFrame({"a": [1.0, np.nan], "b": ["x", None]}),
            "none": float("nan"),
            "plain": _Plain([1, 2]),
            "table_cells": _Table(np.array([1.0, 2.0])),
            "codes": pd.array([1, None], dtype="Int64"),
            "ages": pd.RangeIndex(3),
        },
    )


def _bridged(name, value):
    def link(schedule):
        schedule.provenance["timing_bridge"][name] = value
        return schedule

    return link


def _controlled(change):
    def link(schedule):
        change(schedule.provenance["control"])
        return schedule

    return link


@pytest.mark.parametrize(
    "link",
    [
        _bridged("resident_control_thousands", {FIRST: {"in": 0.003}}),
        _bridged("production", True),
        _bridged("production", 0),
        _bridged("added", "inside"),
        _controlled(lambda c: c.update(table="other")),
        _controlled(lambda c: c["rows"][1].update(page=3)),
        _controlled(lambda c: c["rows"].append(4)),
        _controlled(lambda c: c["shares"].__setitem__(0, 0.25)),
        _controlled(lambda c: c["cells"].__setitem__("a", [1.0, 2.0])),
        _controlled(lambda c: c["cells"].insert(0, "c", 1)),
        _controlled(lambda c: c["plain"].value.append(3)),
        _controlled(lambda c: c["table_cells"].cells.__setitem__(0, 5.0)),
        _controlled(lambda c: c["codes"].__setitem__(1, 7)),
        _controlled(lambda c: c.update(ages=pd.Index([0.0, 1.0, 2.0]))),
        _controlled(lambda c: c.update(ages=pd.Index([0, 1, 3]))),
        _controlled(lambda c: c.pop("none")),
        lambda schedule: replace(schedule, provenance={"families": "all"}),
    ],
)
def test_a_link_changes_no_entry_of_the_record(link):
    with pytest.raises(EntrantColumnRefused, match="record of") as caught:
        _run(_roster([875]), _recorded(link), _law([200]))
    assert caught.value.code == "ENTRANT_COLUMN_REFUSED"


def test_a_link_adds_entries_beside_the_record():
    def link(schedule):
        schedule.provenance["families"] = {"rule": "invented"}
        schedule.provenance["checked"] = [1, 2]
        return schedule

    run = _run(_roster([875]), _recorded(link), _law([200]))
    record = run.schedule.provenance
    assert record["families"] == {"rule": "invented"}
    assert record["checked"] == [1, 2]
    assert record["control"]["rows"] == [1, {"page": 2}]
    assert _bridge(run)["resident_control_thousands"] == {FIRST: {"in": 0.06}}
    assert _bridge(run)["production"] is False


def test_a_link_may_rebuild_the_frames_it_got():
    """Row labels in another storage are still the same labels."""

    def link(schedule):
        frames = {
            year: frame.loc[list(frame.index)].assign(household_id=year)
            for year, frame in schedule.frames.items()
        }
        for frame in frames.values():
            assert type(frame.index) is pd.Index
        return replace(schedule, frames=frames)

    run = _run(_roster([875]), _plan([100], link=link), _law([200]))
    assert run.schedule.total_weight() == pytest.approx(125, rel=1e-9)
    assert run.schedule.frames[FIRST]["household_id"].tolist() == [FIRST] * 2


def test_a_link_cannot_write_one_for_true():
    plan = replace(
        _plan([60], donors=_donors().assign(told=[True, "no"])),
        carried_columns=("told",),
    )

    def link(schedule):
        for frame in schedule.frames.values():
            frame["told"] = pd.Series([1, "no"], dtype=object)
        return schedule

    assert _run(
        _roster([875]), replace(plan, link=lambda s: s), _law([200])
    ).schedule.frames[FIRST]["told"].tolist() == [True, "no"]
    with pytest.raises(EntrantColumnRefused):
        _run(_roster([875]), replace(plan, link=link), _law([200]))


def test_a_link_cannot_write_after_it_returned():
    returned = []

    def link(schedule):
        returned.append(schedule)
        return schedule

    run = _run(_roster([875]), _plan([100], link=link), _law([200]))
    for schedule in returned:
        schedule.frames[FIRST]["weight"] = 0.0
        schedule.alignment.clear()
        schedule.provenance.clear()
    assert run.schedule.total_weight() == pytest.approx(125, rel=1e-9)
    assert list(run.schedule.alignment) == [FIRST]
    assert _bridge(run)["production"] is False


def test_a_link_returns_a_schedule():
    with pytest.raises(TypeError, match="EntrantSchedule"):
        _run(
            _roster([875]),
            _plan([100], link=lambda schedule: schedule.frames),
            _law([200]),
        )
    with pytest.raises(TypeError, match="link"):
        _plan([100], link="families")


def test_only_the_last_pass_finishes_its_years():
    """An earlier pass ends in the year that it settles."""
    passes = []

    def make_modules():
        finished = []
        passes.append(finished)

        def household(frame, context, *args):
            finished.append(context.year)
            return frame

        return replace(_modules(), household_composition=household)

    _run(
        _roster([875]),
        _plan([100, 100]),
        _law([200, 200]),
        years=2,
        make_modules=make_modules,
    )
    assert passes == [[], [FIRST], [FIRST, FIRST + 1]]


def test_a_survivor_is_widowed_once_beside_live_births():
    """The husband dies in the first year; his wife has a child each year."""
    empty = pd.array([pd.NA] * 2, dtype="Int64")
    roster = _roster([500, 500], ages=[30, 30]).assign(
        marital_status="married",
        spouse_person_id=pd.array([2, 1], dtype="Int64"),
        widowhood_year=empty,
        late_spouse_person_id=empty,
        widowed_in_projection=False,
    )
    widowed = []

    def single(schedule):
        for frame in schedule.frames.values():
            frame["marital_status"] = "single"
            for name in ("spouse", "late_spouse"):
                frame[f"{name}_person_id"] = pd.array([pd.NA] * 2, "Int64")
            frame["widowhood_year"] = pd.array([pd.NA] * 2, "Int64")
            frame["widowed_in_projection"] = False
        return schedule

    def mortality(frame, context, rng):
        return frame.loc[frame["person_id"] != 1].copy()

    def make_modules():
        births = _fertility(1.0)

        def marital(frame, context, rng):
            result = widowhood_marital_step(
                frame, context, rng, roster_ids=frozenset({1, 2})
            )
            before = frame.set_index("person_id")["marital_status"]
            after = result.sim_years.set_index("person_id")["marital_status"]
            new = after.eq("widowed") & before.ne("widowed")
            widowed.extend((context.year, int(i)) for i in after.index[new])
            return result

        def fertility(frame, context, state, rng):
            # The birth step doesn't write the marital result itself.
            frame = adopt_marital_state(frame, context, state, rng)
            return births(frame, context, state, rng)

        widowed.clear()
        return replace(
            _modules(mortality=mortality, fertility=fertility),
            marital_core=ExitAwareMaritalStep(marital),
        )

    run = _run(
        roster,
        _plan([10, 10], link=single),
        _law([0, 0]),
        years=2,
        make_modules=make_modules,
    )
    assert widowed == [(FIRST, 2)]
    assert list(_events(run, PopulationEventKind.DEATH, FIRST)) == [1]
    closing = run.population.projection.slices[-1].set_index("person_id")
    wife = closing.loc[2]
    assert wife["marital_status"] == "widowed"
    assert wife["widowhood_year"] == FIRST
    assert wife["late_spouse_person_id"] == 1
    assert (closing["parent_person_id"] == 2).sum() == 2
    assert run.years["births_people"].min() >= 1


def test_registry_streams_give_the_same_run():
    runs = [
        _case([875, 3, 4], 100, 200, rng_streams=mode)[0]
        for mode in ("direct", "registry")
    ]
    pd.testing.assert_frame_equal(runs[0].years, runs[1].years)
    assert runs[1].population.rng_streams == "registry"


# ---- properties on drawn worlds -------------------------------------------


def _world(rng, *, uniform=False):
    """Draw up to 15 people, up to 3 donors and two years of totals."""
    people = int(rng.integers(2, 16))
    donors = int(rng.integers(1, 4))
    share = 1.0 if uniform else float(rng.choice([0.25, 0.5, 1.0]))
    weights = rng.uniform(20, 200, people)
    ages = rng.integers(0, 80, people)
    risks, table = {None: 0.3}, {None: 0.0}
    for sex in ("female", "male"):
        for band in (range(0, 31), range(31, 60), range(60, 121)):
            risk, death = rng.uniform(0.02, 0.6), rng.uniform(0, 0.3)
            for age in band:
                table[age, sex] = float(death)
                if not uniform:
                    risks[age, sex] = float(risk)
    exposure = {"a": 0.0, "b": 0.0 if uniform else float(rng.uniform())}
    inflow = [
        {k: float(rng.uniform(10, 100)) for k in ("a", "b")} for _ in range(2)
    ]
    outflow = [float(rng.uniform(0.02, 0.25) * weights.sum()) for _ in "ab"]
    rates = _Rates(table)
    pool = _donors(
        rng.uniform(0.2, 3, donors), rng.integers(18, 45, donors).tolist()
    )
    return SimpleNamespace(
        roster=_roster(weights, ages),
        plan=_plan(
            inflow, donors=pool, share=share, exposure=exposure, rates=rates
        ),
        law=_law(outflow, share=share, risks=risks),
        rates=rates,
        inflow=inflow,
        outflow=outflow,
        exposure=exposure,
        share=share,
        draw=int(rng.integers(1000)),
    )


def _go(world, *, arrivals=True, departures=True, births=0.4):
    fertility = _fertility(births) if births else _unchanged
    return _run(
        world.roster,
        world.plan if arrivals else None,
        world.law if departures else None,
        years=2,
        draw=world.draw,
        make_modules=lambda: _modules(world.rates, fertility=fertility),
    )


@pytest.fixture(scope="module")
def worlds():
    rng = np.random.default_rng(20261224)
    drawn = [_world(rng) for _ in range(WORLDS)]
    return [(world, _go(world)) for world in drawn]


def test_every_year_closes(worlds):
    seen = dict.fromkeys(FLOWS, 0)
    kinds = {
        "births": PopulationEventKind.BIRTH,
        "arrivals": PopulationEventKind.SCHEDULED_ENTRY,
        "deaths": PopulationEventKind.DEATH,
        "departures": PopulationEventKind.EMIGRATION,
    }
    for _, run in worlds:
        slices = run.population.projection.slices
        for i, row in run.years.iterrows():
            counted = {
                "opening": dict(
                    slices[i][["person_id", "weight"]].to_numpy().tolist()
                ),
                "closing": dict(
                    slices[i + 1][["person_id", "weight"]].to_numpy().tolist()
                ),
                **{
                    name: _events(run, kind, row["year"])
                    for name, kind in kinds.items()
                },
            }
            people = {k: len(v) for k, v in counted.items()}
            weight = {k: math.fsum(v.values()) for k, v in counted.items()}
            for total, exact in ((people, True), (weight, False)):
                closing = (
                    total["opening"]
                    + total["births"]
                    + total["arrivals"]
                    - total["deaths"]
                    - total["departures"]
                )
                if exact:
                    assert closing == total["closing"]
                else:
                    scale = total["opening"] + total["arrivals"]
                    assert abs(closing - total["closing"]) <= 1e-12 * scale
            for name in FLOWS:
                seen[name] += people[name]
                assert row[f"{name}_people"] == people[name]
                assert row[f"{name}_weight"] == pytest.approx(
                    weight[name], rel=1e-12, abs=1e-12
                )
    assert min(seen.values()) > 5


def _totals(world, run, year, frames=None):
    """Return expected leavers and the stayers that each control needs."""
    frames = run.schedule.frames if frames is None else frames
    table, arrival, chance = _chances(run, world.law, year, frames)
    leavers = math.fsum(table["weight"].to_numpy(dtype=float) * chance)
    cohort = frames[year].set_index("person_id")
    entry = pd.Series(chance[arrival], table.loc[arrival, "person_id"])
    deaths = world.rates.probabilities(cohort.reset_index())
    stay = (1 - deaths) * (1 - entry.reindex(cohort.index).to_numpy())
    weight = cohort["weight"].to_numpy(dtype=float)
    return leavers, weight.sum(), math.fsum(weight * stay)


def test_both_totals_are_met_each_year(worlds):
    for world, run in worlds:
        for i, year in enumerate((FIRST, FIRST + 1)):
            leavers, scheduled, stayers = _totals(world, run, year)
            assert leavers == pytest.approx(world.outflow[i], rel=1e-9)
            survival = stayers / scheduled
            needed = math.fsum(
                c / survival ** (1 - world.exposure[k])
                for k, c in world.inflow[i].items()
            )
            assert scheduled == pytest.approx(needed, rel=1e-9)
            record = _bridge(run)
            assert record["mean_entry_year_survival"][year] == pytest.approx(
                survival, rel=1e-9
            )
            assert 1000 * record["scheduled_thousands"][year] == pytest.approx(
                scheduled, rel=1e-12
            )
            assert record["entry_year_exit_share"] == world.share
            if world.exposure["b"] == 0:
                assert stayers == pytest.approx(
                    sum(world.inflow[i].values()), rel=1e-9
                )


def test_year_end_count_is_met_and_an_unsettled_schedule_fails():
    """Count everybody at year-end, so that the stayers sum to C."""
    rng = np.random.default_rng(7)
    missed = 0
    for _ in range(8):
        world = _world(rng)
        world.exposure = {"a": 0.0, "b": 0.0}
        world.plan = replace(
            world.plan,
            bridge=replace(world.plan.bridge, arrival_exposure=world.exposure),
        )
        run = _go(world)
        naive = inflow_schedule_builder(
            world.plan.donors,
            world.plan.controls,
            [FIRST, FIRST + 1],
            bridge=world.plan.bridge,
            mortality_probability=world.rates.donors,
            annual_exit_probability=lambda d, y: [0.0] * len(d),
            control_provenance={},
            donor_provenance={},
            production=False,
        )
        for i, year in enumerate((FIRST, FIRST + 1)):
            target = sum(world.inflow[i].values())
            _, _, stayers = _totals(world, run, year)
            assert stayers == pytest.approx(target, rel=1e-9)
            frames = {k: v.copy() for k, v in run.schedule.frames.items()}
            raw = naive(_allocator(world.roster)).frames[year]
            frames[year]["weight"] = raw["weight"].to_numpy()
            _, _, stayers = _totals(world, run, year, frames)
            missed += abs(stayers / target - 1) > 1e-6
    assert missed == 16


def _allocator(roster):
    from populace_dynamics.engine.loop import SyntheticPersonIdAllocator

    return SyntheticPersonIdAllocator(int(roster["person_id"].max()) + 1)


@pytest.mark.parametrize("off", ["births", "arrivals", "departures"])
def test_switching_a_flow_off_changes_nobodys_death(worlds, off):
    compared = 0
    for world, run in worlds:
        options = {off: 0 if off == "births" else False}
        try:
            other = _go(world, **options)
        except ExitControlBeyondRiskSet:
            # Without arrivals, too few people can be left for the outflow.
            assert off == "arrivals"
            continue
        known = set(world.roster["person_id"]) | {
            person
            for frame in run.schedule.frames.values()
            for person in frame["person_id"]
        }
        for year in (FIRST, FIRST + 1):
            fates = []
            for each in (run, other):
                table, _ = _at_risk(each, year)
                dead = set(_events(each, PopulationEventKind.DEATH, year))
                fates.append((set(table["person_id"]) | dead, dead))
            both = fates[0][0] & fates[1][0] & known
            assert both & fates[0][1] == both & fates[1][1]
            compared += len(both)
    assert compared > 150


def test_each_years_weight_is_the_quadratics_positive_root():
    """One risk for all, a full entry year and every control at year-end."""
    rng = np.random.default_rng(99)
    linear = 0
    for _ in range(30):
        world = _world(rng, uniform=True)
        try:
            run = _go(world)
        except OpenPopulationError as error:
            # Reachable only if some arrival or enough others survive.
            assert isinstance(
                error, (ExitControlBeyondRiskSet, JointControlsUnreachable)
            )
            continue
        for i, year in enumerate((FIRST, FIRST + 1)):
            table, arrival = _at_risk(run, year)
            others = math.fsum(table.loc[~arrival, "weight"])
            cohort = run.schedule.frames[year]
            scheduled = math.fsum(cohort["weight"])
            a = math.fsum(table.loc[arrival, "weight"]) / scheduled
            share = cohort["weight"] / scheduled
            b = 1 - math.fsum(share * world.rates.probabilities(cohort))
            c, d = sum(world.inflow[i].values()), world.outflow[i]
            linear_term = b * (others - d) - a * c
            if a == 0:
                linear += 1
                root = c * others / linear_term
            else:
                root = (
                    -linear_term
                    + math.sqrt(linear_term**2 + 4 * a * b * c * others)
                ) / (2 * a * b)
            assert scheduled == pytest.approx(root, rel=1e-9)
    assert linear > 0


def test_one_seed_gives_one_run(worlds):
    world, run = worlds[0]
    again = _go(world)
    pd.testing.assert_frame_equal(run.years, again.years)
    assert run.population.events == again.population.events
