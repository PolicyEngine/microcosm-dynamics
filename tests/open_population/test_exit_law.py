"""Check OP4 sizing and design §7 coupling on invented tables and rosters."""

from __future__ import annotations

import math
from dataclasses import fields, replace
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pandas.testing import assert_frame_equal

from populace_dynamics.engine.accounting import PopulationEventKind
from populace_dynamics.engine.entrant_schedule import (
    ENTRY_KIND_BIRTH,
    ENTRY_KIND_IMMIGRANT,
)
from populace_dynamics.engine.loop import (
    PeriodContext,
    PeriodModules,
    ProjectionEngine,
)
from populace_dynamics.engine.rng import ProjectionModule
from populace_dynamics.engine.steps import advance_age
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
    ExtrapolationUndeclared,
    IdOrStreamCollision,
    UniverseBridgeUnresolved,
)
from populace_dynamics.open_population.exit_law import (
    AlignedExitLaw,
    ExitCategoryInvalid,
    ExitCategoryRule,
    ExitControlBeyondRiskSet,
    ExitDirectionInvalid,
    ExitLawShape,
    ExitShapeInvalid,
    ExitUnitInvalid,
    ExitUnitRule,
    ExitUnitSplit,
    ExitWeightInvalid,
)
from populace_dynamics.open_population.exits import (
    EMIGRATION_STREAM_TAG,
    no_marital_transitions,
)
from populace_dynamics.open_population.gates import GateRunRequest, run_gate
from populace_dynamics.open_population.streams import DirectRNGStreams

YEAR = 2042
SOURCE = ConventionSource("invented", ConventionStatus.INVENTED)
ANNUAL = np.array([0.125, 0.25, 0.5, 0.75, 0.375, 0.0625])
COMPONENTS = ("fir", "elm", "ash")


def _table():
    return pd.DataFrame(
        {
            "age_lo": [0, 20, 0, 0, 0, 0],
            "age_hi": [19, 49, 49, 49, 49, 49],
            "sex": ["a", "a", "b", "a", "a", "b"],
            "foreign_born": [False, False, False, True, True, True],
            "years_since_entry_lo": [None, None, None, 0, 3, 0],
            "years_since_entry_hi": [None, None, None, 2, 6, 6],
            "probability": ANNUAL,
        }
    )


def _roster():
    return pd.DataFrame(
        {
            "person_id": [11, 13, 17, 19, 23, 29],
            "year": YEAR - 1,
            "age": [19, 20, 0, 28, 28, 49],
            "sex": ["a", "a", "b", "a", "a", "b"],
            "foreign_born": [False, False, False, True, True, True],
            "entry_kind": [
                None,
                None,
                ENTRY_KIND_BIRTH,
                ENTRY_KIND_IMMIGRANT,
                ENTRY_KIND_IMMIGRANT,
                None,
            ],
            "entry_year": pd.array(
                [None, None, YEAR, YEAR, YEAR - 3, YEAR - 6], dtype="Int64"
            ),
            "weight": [1000.0, 3000.0, 2000.0, 4000.0, 1000.0, 5000.0],
            "family": [10, 10, 11, 12, 12, 13],
            "color": ["red"] * 3 + ["blue"] * 3,
        }
    )


def _context():
    return PeriodContext(
        1,
        YEAR,
        0,
        {},
        person_ordinals={11: 5, 13: 2, 17: 1, 19: 0, 23: 4, 29: 3},
    )


def _law(red=1.875, blue=3.6875, *, column=None, pooled=True, share=1.0):
    controls = ComponentControls(
        {
            (YEAR, "fir"): red / 4,
            (YEAR, "elm"): red * 3 / 4,
            (YEAR, "ash"): blue,
        },
        ControlDirection.OUTFLOW,
        ControlUniverse.RESIDENT_ROSTER,
        SOURCE,
    )
    categories = (
        ExitCategoryRule.pooled(COMPONENTS, SOURCE)
        if pooled
        else ExitCategoryRule(
            {"red": ("fir", "elm"), "blue": ("ash",)},
            lambda frame, context: frame["color"],
            SOURCE,
        )
    )
    return AlignedExitLaw(
        ExitLawShape(_table(), SOURCE),
        controls,
        ExitUnitRule(column, SOURCE),
        categories,
        ExitTimingConvention(share, SOURCE),
    )


def test_closed_intervals_and_category_scales():
    frame, context = _roster(), _context()
    pooled = _law()
    np.testing.assert_allclose(pooled(frame, context), ANNUAL, rtol=1e-12)
    assert pooled.expected_exits(frame, context) == pytest.approx(
        {"pooled": 5562.5}, rel=1e-12
    )
    separate = _law(red=0.9375, blue=7.5, pooled=False)
    # Red uses scale 1/2. Blue uses 8, with two capped risks.
    np.testing.assert_allclose(
        separate(frame, context), [0.0625, 0.125, 0.25, 1, 1, 0.5], rtol=1e-12
    )
    assert separate.expected_exits(frame, context) == pytest.approx(
        {"red": 937.5, "blue": 7500}, rel=1e-12
    )


@st.composite
def _cases(draw):
    """Make reachable controls independently of the solver and unit averages."""
    size = draw(st.integers(1, 16))
    cells = draw(st.lists(st.integers(0, 5), min_size=size, max_size=size))
    frame = _roster().iloc[cells].copy()
    frame["person_id"] = np.arange(size) + 31
    frame["family"] = draw(
        st.lists(st.integers(0, 5), min_size=size, max_size=size)
    )
    frame["color"] = np.where(frame["family"] % 2, "red", "blue")
    frame["weight"] = 1000.0 * np.array(
        draw(st.lists(st.integers(0, 7), min_size=size, max_size=size))
    )
    q = (
        np.array(draw(st.lists(st.integers(0, 16), min_size=6, max_size=6)))
        / 16
    )
    share = draw(st.sampled_from([0.0, 0.125, 0.5, 1.0]))
    eligible = q[cells] > 0
    if share == 0:
        eligible &= np.array(cells) != 3
    controls = {}
    for color in ("red", "blue"):
        capacity = frame.loc[eligible & (frame.color == color), "weight"].sum()
        controls[color] = capacity / 1000 * draw(st.integers(0, 8)) / 8
    law = _law(
        **controls,
        column=draw(st.sampled_from([None, "family"])),
        pooled=draw(st.booleans()),
        share=share,
    )
    law = replace(
        law, shape=ExitLawShape(_table().assign(probability=q), SOURCE)
    )
    if "pooled" in law.categories.components_by_category:
        controls = {"pooled": sum(controls.values())}
    context = replace(
        _context(),
        person_ordinals={
            person: size - i for i, person in enumerate(frame.person_id)
        },
    )
    return (
        law,
        frame,
        context,
        controls,
        draw(st.permutations(tuple(range(size)))),
    )


@settings(max_examples=60, deadline=None, derandomize=True)
@given(case=_cases())
def test_expected_exits_and_order_invariance(case):
    """Meet every control in persons and preserve each row's risk and lead."""
    law, frame, context, controls, order = case
    original = frame.copy(deep=True)
    p = law(frame, context)
    leads = law.exit_unit_leads(frame, context)
    expected = law.expected_exits(frame, context)
    assert set(expected) == set(controls)
    assert p.shape == leads.shape == (len(frame),)
    assert np.all((0 <= p) & (p <= 1))
    for color, thousands in controls.items():
        selected = (
            (frame.color == color).to_numpy()
            if color != "pooled"
            else np.ones(len(frame), bool)
        )
        actual = math.fsum(frame.weight.to_numpy()[selected] * p[selected])
        assert expected[color] == actual
        assert math.isclose(actual, 1000 * thousands, rel_tol=1e-12)
        if thousands == 0:
            assert not p[selected].any()
    if law.units.unit_column is None:
        np.testing.assert_array_equal(leads, frame.person_id)
    else:
        for family in frame.family.unique():
            members = (frame.family == family).to_numpy()
            leader = min(
                frame.person_id[members], key=context.person_ordinals.get
            )
            assert np.all(leads[members] == leader)
            assert len(set(p[members])) == 1

    shuffled = frame.iloc[order]
    assert p.tobytes() == law(frame, context).tobytes()
    assert p[order].tobytes() == law(shuffled, context).tobytes()
    np.testing.assert_array_equal(
        leads[order], law.exit_unit_leads(shuffled, context)
    )
    assert expected == law.expected_exits(shuffled, context)
    assert_frame_equal(frame, original)


@settings(max_examples=18, deadline=None, derandomize=True)
@given(
    factor=st.floats(min_value=0.01, max_value=1.3),
    pooled=st.booleans(),
)
def test_linear_scaling_and_weighted_unit_means_below_cap(factor, pooled):
    frame, context = _roster(), _context()
    base = _law(pooled=pooled)
    scaled = _law(1.875 * factor, 3.6875 * factor, pooled=pooled)
    grouped = replace(scaled, units=ExitUnitRule("family", SOURCE))
    grouped_base = replace(base, units=grouped.units)
    personal = scaled(frame, context)
    family = grouped(frame, context)
    np.testing.assert_allclose(personal, factor * ANNUAL, rtol=1e-12)
    np.testing.assert_allclose(
        family, factor * grouped_base(frame, context), rtol=1e-12
    )
    for _, members in frame.groupby("family"):
        mean = np.average(personal[members.index], weights=members.weight)
        np.testing.assert_allclose(family[members.index], mean, rtol=1e-12)
    assert grouped.expected_exits(frame, context) == pytest.approx(
        scaled.expected_exits(frame, context), rel=1e-12
    )


@settings(max_examples=16, deadline=None, derandomize=True)
@given(share=st.floats(0, 1), scale=st.floats(0.01, 1.25))
def test_timing_precedes_unit_averaging_and_sizing(share, scale):
    frame, context = _roster(), _context()
    annual = ANNUAL * scale
    expected = annual.copy()
    convention = ExitTimingConvention(share, SOURCE)
    expected[3:4] = convention.entry_year_probability(annual[3:4])
    target = math.fsum(expected * frame.weight)
    law = _law(target / 1000, 0, share=share)
    np.testing.assert_allclose(
        law(frame, context), expected, rtol=1e-12, atol=1e-15
    )
    grouped = replace(law, units=ExitUnitRule("family", SOURCE))
    mean = np.average(expected[3:5], weights=[4, 1])
    np.testing.assert_allclose(grouped(frame, context)[3:5], mean, rtol=1e-12)
    assert grouped.expected_exits(frame, context)["pooled"] == pytest.approx(
        target, rel=1e-12
    )


@pytest.mark.parametrize("share", [0.0, 1.0])
def test_entry_year_endpoints_and_kind(share):
    frame = _roster()
    frame.loc[2, "entry_kind"] = ENTRY_KIND_BIRTH
    frame.loc[5, "entry_year"] = YEAR
    law = _law(1.875, 0.6875 + 3 * share, share=share)
    expected = ANNUAL.copy()
    expected[3] *= share
    np.testing.assert_allclose(law(frame, _context()), expected, rtol=1e-12)


def test_only_current_immigrants_read_the_shared_method():
    frame = _roster()
    law = _law(share=0.5)
    method = ExitTimingConvention.entry_year_probability
    with patch.object(
        ExitTimingConvention,
        "entry_year_probability",
        autospec=True,
        side_effect=method,
    ) as read:
        law(frame.assign(entry_year=YEAR - 1), _context())
        read.assert_not_called()
        law(frame, _context())
        assert read.called
        for call in read.call_args_list:
            convention, probabilities = call.args
            assert convention is law.timing
            assert probabilities.shape == (1,)


def test_fractional_exposure_close_to_the_cap():
    frame = _roster().iloc[[3]]
    law = _law(0, 3.996, share=0.125)
    np.testing.assert_allclose(law(frame, _context()), [0.999], rtol=1e-12)


def test_distinct_risks_one_bit_apart_at_the_cap():
    frame = (
        _roster()
        .iloc[[3, 5]]
        .assign(
            entry_year=YEAR, entry_kind=ENTRY_KIND_IMMIGRANT, weight=1000.0
        )
    )
    table = _table()
    table.loc[3, "probability"] = 1.0
    table.loc[5, "probability"] = np.nextafter(1.0, 0.0)
    law = replace(_law(1.2, 0, share=0.01), shape=ExitLawShape(table, SOURCE))
    # The scale rounds to one. Only the first risk reaches the singularity.
    second = law.timing.entry_year_probability(
        table.loc[[5], "probability"].to_numpy()
    )[0]
    np.testing.assert_allclose(
        law(frame, _context()), [1.2 - second, second], rtol=1e-12
    )


def test_unit_mean_retains_small_weights_beside_one_large_weight():
    count = 50_000
    frame = _roster().iloc[[1] + [2] * count].copy()
    frame["person_id"] = np.arange(count + 1)
    frame["weight"] = [1e16] + [1.0] * count
    frame["family"] = 1
    table = _table()
    table.loc[2, "probability"] = 1.0
    target = 0.25 * 1e16 + count
    law = replace(
        _law(target / 1000, 0, column="family"),
        shape=ExitLawShape(table, SOURCE),
    )
    p = law(frame, _context())
    assert np.all(p == p[0])
    assert math.isclose(math.fsum(frame.weight * p), target, rel_tol=1e-12)


def test_zero_and_full_controls_include_zero_weight_units():
    frame = _roster().assign(weight=[0.0, 0.0, 1000.0, 4000.0, 1000.0, 0.0])
    law = _law(0.0, 0.0, column="family", share=0)
    assert not law(frame, _context()).any()
    assert law.expected_exits(frame.iloc[:0], _context()) == {"pooled": 0}
    half = _law(0.875, 0.0, column="family", share=0)
    np.testing.assert_allclose(
        half(frame, _context()),
        [0.1875, 0.1875, 0.5, 0.075, 0.075, 0.0625],
        rtol=1e-12,
    )
    full = _law(2, 0.0, column="family", share=0)
    np.testing.assert_array_equal(
        full(frame, _context()), [1, 1, 1, 0.2, 0.2, 1]
    )


def test_tiny_risks_and_controls_still_use_relative_tolerance():
    law = _law(0.25, 0)
    shape = ExitLawShape(_table().assign(probability=1e-310), SOURCE)
    frame = _roster().iloc[:1].drop(columns=["entry_kind", "entry_year"])
    np.testing.assert_allclose(
        replace(law, shape=shape)(frame, _context()), [0.25], rtol=1e-12
    )
    tiny = _law(1e-23, 0.0)
    np.testing.assert_allclose(tiny(frame, _context()), [1e-23], rtol=1e-12)


def _unchanged(frame, *args):
    return frame


def _modules(mortality):
    return PeriodModules(
        mortality=mortality,
        aging=advance_age,
        marital_core=no_marital_transitions,
        fertility=_unchanged,
        disability=_unchanged,
        earnings=_unchanged,
        claiming=_unchanged,
        household_composition=_unchanged,
    )


def _exits(result, kind):
    return {event.person_id for event in result.events if event.kind is kind}


@settings(max_examples=8, deadline=None, derandomize=True)
@given(draw=st.integers(0, 100), share=st.sampled_from([0.0, 0.375, 1.0]))
def test_individual_draws_match_plain_hazard_through_gate(draw, share):
    """Use OP1's own person draws even with a scheduled arrival."""
    frame = _roster()
    initial = frame.drop(index=3).reset_index(drop=True)
    law = _law(share=share)
    probabilities = law(frame, _context())

    def plain(survivors, context):
        assert survivors.person_id.tolist() == frame.person_id.tolist()
        return probabilities

    def run(hazard):
        return run_gate(
            initial,
            _modules(_unchanged),
            GateRunRequest(YEAR, draw),
            scheduled_entries={YEAR: frame.iloc[[3]]},
            emigration_hazard=hazard,
        )

    observed, reference = run(law), run(plain)
    assert observed.events == reference.events
    assert_frame_equal(
        observed.projection.slices[-1], reference.projection.slices[-1]
    )


@settings(max_examples=10, deadline=None, derandomize=True)
@given(
    draw=st.integers(0, 100),
    low=st.integers(0, 5),
    increase=st.integers(0, 5),
    column=st.sampled_from(["family", None]),
)
def test_fixed_risk_set_coupling_whole_units_and_weights(
    draw, low, increase, column
):
    """Increasing a control preserves same-year exits for coupled draws (§7)."""
    frame = _roster()
    context = _context()
    streams = DirectRNGStreams(draw, 1)
    request = GateRunRequest(YEAR, draw)
    selected = []
    for target in (low, low + increase):
        law = _law(1.0, target, column=column, pooled=False)
        result = run_gate(
            frame.iloc[::-1],
            _modules(_unchanged),
            request,
            emigration_hazard=law,
        )
        emigrants = _exits(result, PopulationEventKind.EMIGRATION)
        selected.append(emigrants)
        p = law(frame, context)
        for _, members in frame.groupby(column or "person_id"):
            lead = members.index.min()
            uniform = streams.tagged_child_generator(
                1, ProjectionModule.MORTALITY, EMIGRATION_STREAM_TAG, int(lead)
            ).random()
            expected = set(members.person_id) if uniform < p[lead] else set()
            assert emigrants & set(members.person_id) == expected
        closing = result.projection.slices[-1]
        weights = dict(zip(closing.person_id, closing.weight, strict=True))
        weights.update({e.person_id: e.weight for e in result.events})
        assert weights == frame.set_index("person_id").weight.to_dict()
    assert selected[0] <= selected[1]


@settings(max_examples=6, deadline=None, derandomize=True)
@given(draw=st.integers(0, 100))
def test_mortality_precedes_emigration_and_keeps_its_draws(draw):
    """Compare the closed, disabled and enabled transitions on the same draw."""
    frame = _roster()
    # The first member would fail support and lead its family if still present.
    frame.loc[0, "age"] = 77
    seen = []

    def mortality(opening, context, rng):
        seen.append(rng.random(len(opening)))
        return opening.iloc[1:].copy()

    modules = _modules(mortality)
    closed = ProjectionEngine(modules).project(
        frame, end_year=YEAR, draw_index=draw
    )
    request = GateRunRequest(YEAR, draw)
    disabled = run_gate(frame, modules, request)
    assert_frame_equal(disabled.projection.slices[-1], closed.slices[-1])
    calls = []
    tagged = DirectRNGStreams.tagged_child_generator

    def record(streams, period, module, tag, ordinal):
        calls.append((period, module, tag, ordinal))
        return tagged(streams, period, module, tag, ordinal)

    with patch.object(DirectRNGStreams, "tagged_child_generator", record):
        enabled = run_gate(
            frame, modules, request, emigration_hazard=_law(column="family")
        )
    assert calls == [
        (1, ProjectionModule.MORTALITY, EMIGRATION_STREAM_TAG, ordinal)
        for ordinal in (1, 2, 3, 3, 5)
    ]
    assert len(seen) == 3
    for draws in seen[1:]:
        np.testing.assert_array_equal(seen[0], draws)
    deaths = _exits(enabled, PopulationEventKind.DEATH)
    assert deaths == _exits(disabled, PopulationEventKind.DEATH) == {11}
    assert deaths.isdisjoint(_exits(enabled, PopulationEventKind.EMIGRATION))


def test_adapter_isolates_lead_input_and_refuses_unknown_lead():
    class Hazard:
        def __call__(self, frame, context):
            return np.zeros(len(frame))

        def exit_unit_leads(self, frame, context):
            frame.loc[:, "age"] = 88
            return frame.person_id.to_numpy()

    hazard = Hazard()
    frame = _roster()

    def run():
        return run_gate(
            frame,
            _modules(_unchanged),
            GateRunRequest(YEAR),
            emigration_hazard=hazard,
        )

    result = run()
    np.testing.assert_array_equal(
        result.projection.slices[-1].age, frame.age + 1
    )
    hazard.exit_unit_leads = lambda frame, context: [999] * len(frame)
    with pytest.raises(IdOrStreamCollision, match="ID_OR_STREAM_COLLISION"):
        run()


def test_leads_use_surviving_ordinals_instead_of_id_order():
    frame = _roster().iloc[::-1]
    law = _law(column="family")
    np.testing.assert_array_equal(
        law.exit_unit_leads(frame, _context()), [29, 19, 19, 17, 13, 13]
    )
    with pytest.raises(IdOrStreamCollision):
        law.exit_unit_leads(frame, replace(_context(), person_ordinals={}))


def test_refuse_inflow_and_unbridged_universe():
    law = _law()
    with pytest.raises(ExitDirectionInvalid, match="EXIT_DIRECTION_INVALID"):
        replace(
            law,
            controls=replace(law.controls, direction=ControlDirection.INFLOW),
        )
    with pytest.raises(UniverseBridgeUnresolved):
        replace(
            law,
            controls=replace(
                law.controls, universe=ControlUniverse.SOCIAL_SECURITY_AREA
            ),
        )


@pytest.mark.parametrize("partial", [False, True])
def test_missing_control_is_not_zero(partial):
    law = _law()
    if partial:
        rows = dict(law.controls.thousands)
        rows[YEAR + 1, "fir"] = 0.0
        law = replace(law, controls=replace(law.controls, thousands=rows))
    with pytest.raises(ControlSourceUnavailable, match="2043"):
        law(_roster(), replace(_context(), year=YEAR + 1))


@pytest.mark.parametrize(
    "names",
    [
        ("fir", "elm"),
        ("fir", "elm", "unknown"),
        (*COMPONENTS, "fir"),
    ],
)
def test_components_must_partition_controls(names):
    with pytest.raises(ExitCategoryInvalid, match="exactly once"):
        replace(_law(), categories=ExitCategoryRule.pooled(names, SOURCE))


@pytest.mark.parametrize(
    "labels", [[], ["red"] * 5, ["green"] * 6, [None] * 6]
)
def test_refuse_missing_or_unknown_row_categories(labels):
    law = _law(pooled=False)
    rule = replace(law.categories, category_of=lambda frame, context: labels)
    with pytest.raises(ExitCategoryInvalid, match="per survivor"):
        replace(law, categories=rule)(_roster(), _context())


def test_refuse_unnamed_empty_or_non_callable_rules():
    for groups in ({}, {" ": COMPONENTS}, {"red": ()}, {"red": ("",)}):
        with pytest.raises(ExitCategoryInvalid):
            ExitCategoryRule(groups, lambda frame, context: [], SOURCE)
    with pytest.raises(ExitCategoryInvalid):
        ExitCategoryRule({"red": COMPONENTS}, None, SOURCE)
    with pytest.raises(ExitUnitInvalid):
        ExitUnitRule(" ", SOURCE)


def test_refuse_a_unit_split_across_categories_even_with_zero_targets():
    law = _law(0, 0, column="family", pooled=False)
    frame = _roster()
    frame.loc[0, "color"] = "blue"
    with pytest.raises(ExitUnitSplit, match="EXIT_UNIT_SPLIT"):
        law(frame, _context())


@pytest.mark.parametrize(
    "column", ["sex", "foreign_born", "age", "entry_year"]
)
@pytest.mark.parametrize("absent", [True, False])
def test_refuse_missing_values_at_risk(column, absent):
    frame = _roster()
    if absent:
        frame = frame.drop(columns=column)
    else:
        frame[column] = frame[column].astype(object)
        frame.loc[3, column] = pd.NA
    with pytest.raises(ExtrapolationUndeclared, match=column):
        _law()(frame, _context())


@pytest.mark.parametrize(
    "change, match",
    [
        ({"age": 50}, "age=50"),
        ({"sex": "c"}, "sex=c"),
        ({"entry_year": YEAR - 7}, "years_since_entry=7"),
        ({"entry_year": YEAR + 1}, "entry_year"),
        ({"age": 5.5}, "age"),
        ({"foreign_born": "no"}, "foreign_born"),
    ],
)
def test_refuse_outside_support_even_at_zero_control(change, match):
    with pytest.raises(ExtrapolationUndeclared, match=match):
        _law(0, 0)(_roster().iloc[[3]].assign(**change), _context())


@settings(max_examples=8, deadline=None, derandomize=True)
@given(duration=st.integers(7, 120))
def test_no_extrapolation_past_the_last_duration(duration):
    frame = _roster().iloc[[4]].assign(entry_year=YEAR - duration)
    with pytest.raises(
        ExtrapolationUndeclared, match=f"years_since_entry={duration}"
    ):
        _law()(frame, _context())


@pytest.mark.parametrize("absent", [True, False])
def test_refuse_missing_unit(absent):
    frame = _roster()
    if absent:
        frame = frame.drop(columns="family")
    else:
        frame.loc[1, "family"] = np.nan
    law = _law(column="family")
    for method in (law, law.exit_unit_leads):
        with pytest.raises(ExitUnitInvalid, match="family"):
            method(frame, _context())


@pytest.mark.parametrize("weight", [-1, True, np.inf, np.nan, "2"])
def test_refuse_invalid_weights(weight):
    with pytest.raises(ExitWeightInvalid, match="EXIT_WEIGHT_INVALID"):
        _law()(_roster().assign(weight=weight), _context())


def test_refuse_beyond_risk_set_by_category_and_after_timing():
    frame = _roster()
    with pytest.raises(ExitControlBeyondRiskSet, match="red"):
        _law(6.001, 0, pooled=False)(frame, _context())
    with pytest.raises(ExitControlBeyondRiskSet, match="blue"):
        _law(0, 6.001, column="family", pooled=False, share=0)(
            frame, _context()
        )
    with pytest.raises(
        ExitControlBeyondRiskSet, match="EXIT_CONTROL_BEYOND_RISK_SET"
    ):
        _law()(frame.iloc[:0], _context())
    zero = ExitLawShape(_table().assign(probability=0), SOURCE)
    with pytest.raises(ExitControlBeyondRiskSet):
        replace(_law(), shape=zero)(frame, _context())


@pytest.mark.parametrize(
    "column, value",
    [
        ("probability", -0.1),
        ("probability", 1.01),
        ("probability", True),
        ("probability", np.nan),
        ("probability", np.inf),
        ("age_lo", -1),
        ("age_hi", 3.5),
        ("age_lo", 60),
        ("sex", " "),
        ("foreign_born", "yes"),
        ("years_since_entry_lo", -2),
        ("years_since_entry_lo", 3),
        ("years_since_entry_lo", np.nan),
        ("years_since_entry_hi", np.nan),
    ],
)
def test_refuse_malformed_cells(column, value):
    with pytest.raises(ExitShapeInvalid, match="EXIT_SHAPE_INVALID"):
        ExitLawShape(_table().iloc[[3]].assign(**{column: value}), SOURCE)


def test_refuse_missing_or_duplicate_columns_empty_table_and_native_duration():
    table = _table()
    for bad in (
        table.iloc[:0],
        table.drop(columns="age_hi"),
        pd.concat([table, table[["sex"]]], axis=1),
        table.iloc[:1].assign(years_since_entry_hi=0),
        table.iloc[:1].assign(years_since_entry_lo=0),
    ):
        with pytest.raises(ExitShapeInvalid):
            ExitLawShape(bad, SOURCE)


@pytest.mark.parametrize(
    "index, column, value",
    [
        (0, "age_hi", 20),
        (3, "years_since_entry_hi", 3),
        (4, "years_since_entry_lo", 0),
    ],
)
def test_refuse_overlap_including_a_shared_endpoint(index, column, value):
    table = _table()
    table.loc[index, column] = value
    with pytest.raises(ExitShapeInvalid, match="overlapping"):
        ExitLawShape(table.iloc[::-1], SOURCE)


def test_freeze_checks_every_source_and_accepts_only_a_fully_frozen_set():
    law = _law()
    frozen = ConventionSource("invented lock", ConventionStatus.FROZEN)
    parts = {
        field.name: replace(getattr(law, field.name), source=frozen)
        for field in fields(law)
    }
    locked = AlignedExitLaw(**parts)
    locked.require_frozen()
    for name, part in parts.items():
        for status in (ConventionStatus.INVENTED, ConventionStatus.PROPOSED):
            source = ConventionSource(name, status)
            candidate = replace(locked, **{name: replace(part, source=source)})
            with pytest.raises(ControlSourceUnavailable, match=name):
                candidate.require_frozen()


def test_all_law_arguments_and_convention_sources_are_required():
    law = _law()
    parts = {field.name: getattr(law, field.name) for field in fields(law)}
    for name, part in parts.items():
        with pytest.raises(TypeError):
            AlignedExitLaw(**{k: v for k, v in parts.items() if k != name})
        with pytest.raises(TypeError):
            replace(law, **{name: None})
        with pytest.raises(TypeError):
            replace(part, source=None)
        for field in fields(part):
            kwargs = {
                f.name: getattr(part, f.name)
                for f in fields(part)
                if f.init and f != field
            }
            with pytest.raises(TypeError):
                type(part)(**kwargs)
    with pytest.raises(TypeError):
        ExitCategoryRule.pooled(COMPONENTS)


def test_input_edits_do_not_change_conventions():
    table = _table()
    groups = {"one": COMPONENTS}
    law = replace(
        _law(),
        shape=ExitLawShape(table, SOURCE),
        categories=ExitCategoryRule(
            groups, lambda f, c: ["one"] * len(f), SOURCE
        ),
    )
    groups.clear()
    table.loc[:, "probability"] = 0.0
    np.testing.assert_allclose(law(_roster(), _context()), ANNUAL, rtol=1e-12)
