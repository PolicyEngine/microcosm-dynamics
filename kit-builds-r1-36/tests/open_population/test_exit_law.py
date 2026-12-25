"""Check OP4 sizing and design §7 coupling on invented tables and rosters."""

from __future__ import annotations

import math
from dataclasses import fields, replace
from decimal import Decimal, localcontext
from enum import Enum
from fractions import Fraction
from unittest.mock import Mock, patch

import numpy as np
import pandas as pd
import pytest
from hypothesis import example, given, settings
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
from populace_dynamics.engine.rng import (
    ProjectionModule,
    ProjectionRNGRegistry,
)
from populace_dynamics.engine.steps import advance_age
from populace_dynamics.open_population import exit_law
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
from populace_dynamics.open_population.events import EventLedger
from populace_dynamics.open_population.exit_law import (
    AlignedExitLaw,
    ExitBracketInvalid,
    ExitCategoryInvalid,
    ExitCategoryRule,
    ExitControlBeyondRiskSet,
    ExitDirectionInvalid,
    ExitLawShape,
    ExitPrecisionUnavailable,
    ExitShapeInvalid,
    ExitUnitInvalid,
    ExitUnitRule,
    ExitUnitSplit,
    ExitWeightInvalid,
)
from populace_dynamics.open_population.exits import (
    EMIGRATION_STREAM_TAG,
    ExitLeadInvalid,
    _ExitAdapter,
    no_marital_transitions,
)
from populace_dynamics.open_population.gates import GateRunRequest, run_gate
from populace_dynamics.open_population.streams import DirectRNGStreams
from tests.open_population.recorded import recorded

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
        actual = sum(
            Fraction(w) * Fraction(q)
            for w, q in zip(frame.weight[selected], p[selected], strict=True)
        )
        goal = Fraction(1000 * thousands)
        assert expected[color] == float(actual)
        assert abs(actual - goal) * 10**12 <= goal
        if thousands == 0:
            assert not p[selected].any()
    if law.units.unit_column is None:
        np.testing.assert_array_equal(leads, frame.person_id)
    else:
        excluded = (
            frame.entry_kind.eq(ENTRY_KIND_IMMIGRANT).fillna(False)
            & frame.entry_year.eq(YEAR).fillna(False)
            & (law.timing.entry_year_exit_share == 0)
        ).to_numpy(dtype=bool)
        assert not p[excluded].any()
        np.testing.assert_array_equal(
            leads[excluded], frame.person_id[excluded]
        )
        for family in frame.family[~excluded].unique():
            members = (frame.family == family).to_numpy() & ~excluded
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
    pair = expected[3:5]
    if share > 0:
        pair = np.repeat(np.average(pair, weights=[4, 1]), 2)
    np.testing.assert_allclose(grouped(frame, context)[3:5], pair, rtol=1e-12)
    assert grouped.expected_exits(frame, context)["pooled"] == pytest.approx(
        target, rel=1e-12
    )


@settings(max_examples=8, deadline=None, derandomize=True)
@given(annual=st.floats(0, 1), share=st.sampled_from([0.25, 0.5, 0.75]))
@example(annual=1.0, share=0.5)
@example(annual=math.nextafter(1.0, 0.0), share=0.5)
@example(annual=1e-300, share=0.5)
@example(annual=1e-320, share=0.5)
@example(annual=0.0, share=0.5)
def test_entry_year_probability_agrees_at_the_edges(annual, share):
    """Let the incumbent alone set scale one for a weightless arrival."""
    frame = _roster().iloc[:2].assign(weight=[1000.0, 0.0])
    frame.loc[1, ["entry_kind", "entry_year"]] = [ENTRY_KIND_IMMIGRANT, YEAR]
    timing = ExitTimingConvention(share, SOURCE)
    law = replace(_pair_law([0.5, annual], 0.5), timing=timing)
    incumbent, entrant = law(frame, _context())
    assert incumbent == 0.5
    shared = timing.entry_year_probability(np.array([annual])).item()
    if annual in (0, 1):
        assert shared == entrant == annual
    else:
        # Allow one step only for subnormal results (conventions.py:244–246).
        step = math.ulp(0.0) if entrant < np.finfo(float).tiny else 0.0
        assert math.isclose(entrant, shared, rel_tol=1e-12, abs_tol=step)


@pytest.mark.parametrize("share", [0.0, 1.0])
def test_entry_year_endpoints_and_kind(share):
    frame = _roster()
    frame.loc[2, "entry_kind"] = ENTRY_KIND_BIRTH
    frame.loc[5, "entry_year"] = YEAR
    law = _law(1.875, 0.6875 + 3 * share, share=share)
    expected = ANNUAL.copy()
    expected[3] *= share
    np.testing.assert_allclose(law(frame, _context()), expected, rtol=1e-12)


def test_timing_applies_only_to_this_years_immigrants():
    frame, context = _roster(), _context()
    law = _law(share=0.5)
    full = replace(law, timing=ExitTimingConvention(1, SOURCE))
    earlier = frame.assign(entry_year=YEAR - 1)
    np.testing.assert_array_equal(
        law(earlier, context), full(earlier, context)
    )
    assert not np.array_equal(law(frame, context), full(frame, context))


@settings(max_examples=6, deadline=None, derandomize=True)
@given(years=st.integers(1, 10), share=st.floats(0, 1))
@example(years=1, share=0.0)
def test_prior_native_born_immigrants_face_full_exposure(years, share):
    """Apply entry-year timing only in the year of arrival (design §5.4)."""
    frame = _roster().iloc[:2].assign(weight=1000.0)
    frame.loc[1, ["entry_kind", "entry_year"]] = [
        ENTRY_KIND_IMMIGRANT,
        YEAR - years,
    ]
    law = _law(0, 0.375, share=share)
    np.testing.assert_array_equal(law(frame, _context()), [0.125, 0.25])


def test_fractional_exposure_close_to_the_cap():
    frame = _roster().iloc[[3]]
    law = _law(0, 3.996, share=0.125)
    np.testing.assert_allclose(law(frame, _context()), [0.999], rtol=1e-12)


def _adjacent_risks(q):
    frame = (
        _roster()
        .iloc[[3, 5]]
        .assign(
            entry_year=YEAR, entry_kind=ENTRY_KIND_IMMIGRANT, weight=1000.0
        )
    )
    table = _table()
    table.loc[[3, 5], "probability"] = [q, math.nextafter(q, 0)]
    law = replace(_law(0, 1.2, share=0.01), shape=ExitLawShape(table, SOURCE))
    return frame, law


def _decimal_pair(q):
    """Solve the two-entrant problem independently in base ten."""
    with localcontext() as ctx:
        ctx.prec = 130
        risks = Decimal(q), Decimal(math.nextafter(q, 0))
        share = Decimal(0.01)
        low, high = Decimal(0), Decimal(2)
        for _ in range(405):
            mid = (low + high) / 2
            p = [1 - (1 - min(1, risk * mid)) ** share for risk in risks]
            if 1000 * sum(p) < 1200:
                low = mid
            else:
                high = mid
        return [float(value) for value in p]


@settings(max_examples=5, deadline=None, derandomize=True)
@given(q=st.floats(0.5, 1.0))
@example(q=1.0)
@example(q=0.9)
@example(q=0.75)
def test_distinct_risks_one_bit_apart_at_the_cap(q):
    """Resolve each probability even when both annual risks round to one."""
    frame, law = _adjacent_risks(q)
    np.testing.assert_allclose(
        law(frame, _context()), _decimal_pair(q), rtol=1e-12, atol=0
    )


@pytest.mark.parametrize("mode", ["direct", "registry"])
def test_adjacent_caps_select_the_correct_emigrant(mode):
    frame, law = _adjacent_risks(0.9)
    result = run_gate(
        frame,
        _modules(_unchanged),
        GateRunRequest(YEAR, 5),
        emigration_hazard=law,
        rng_streams=mode,
        reserved_real_ids=(),
    )
    assert _exits(result, PopulationEventKind.EMIGRATION) == {19}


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
        [0.1875, 0.1875, 0.5, 0, 0.375, 0.0625],
        rtol=1e-12,
    )
    full = _law(2, 0.0, column="family", share=0)
    np.testing.assert_array_equal(
        full(frame, _context()), [0.5, 0.5, 1, 0, 1, 1 / 6]
    )


@settings(max_examples=4, deadline=None, derandomize=True)
@given(copies=st.integers(2, 5))
@example(copies=2)
def test_splitting_a_weightless_family_member_changes_the_plain_mean(copies):
    frame = _roster().iloc[:3].assign(weight=[0.0, 0.0, 1000.0])
    law = _law(0, 0.5, column="family")
    split = frame.iloc[[0] * copies + [1, 2]].assign(
        person_id=range(copies + 2)
    )
    np.testing.assert_array_equal(
        law(frame, _context()), [0.1875, 0.1875, 0.5]
    )
    mean = (copies * 0.125 + 0.25) / (copies + 1)
    np.testing.assert_array_equal(
        law(split, _context()), [mean] * (copies + 1) + [0.5]
    )


def test_full_control_saturates_the_smallest_positive_risk():
    law = _pair_law([math.ulp(0.0), 0], 1)
    np.testing.assert_array_equal(law(_roster().iloc[:1], _context()), [1])


def test_tiny_risks_and_controls_still_use_relative_tolerance():
    law = _law(0.25, 0)
    shape = ExitLawShape(_table().assign(probability=1e-310), SOURCE)
    frame = _roster().iloc[:1].drop(columns=["entry_kind", "entry_year"])
    np.testing.assert_allclose(
        replace(law, shape=shape)(frame, _context()), [0.25], rtol=1e-12
    )
    tiny = _law(1e-23, 0.0)
    np.testing.assert_allclose(tiny(frame, _context()), [1e-23], rtol=1e-12)


def _pair_law(risks, thousands, column=None):
    table = _table()
    table.loc[[0, 1], "probability"] = risks
    return replace(
        _law(0, thousands, column=column), shape=ExitLawShape(table, SOURCE)
    )


def _within_one_ulp(values, reference):
    """Measure errors against the high-precision values before rounding."""
    for actual, exact in zip(values, reference, strict=True):
        error = abs(Fraction(actual) - Fraction(exact))
        assert error <= Fraction(math.ulp(float(exact)))


def _mixed_reference(w, target, share):
    """Solve directly for the entrant's probability on invented pairs.

    The incumbent alone meets the target at the entrant's cap. If the
    entrant exits with probability p, its annual survival must be w*p/T.
    """
    with localcontext() as ctx:
        ctx.prec = 100
        ratio = Decimal(w) / Decimal(target)
        low, high = Decimal(0), Decimal(1)
        for _ in range(180):
            p = (low + high) / 2
            if p < 1 - (ratio * p) ** Decimal(share):
                low = p
            else:
                high = p
        return p, ratio * p


@pytest.mark.parametrize(
    "risks,weights,share,target,draw",
    [
        ((0.375, 0.75), (1000.0, 1e-17), 0.01, 500.0, 2),
        ((0.4375, 0.875), (1000.0, 0.0), 0.01, 500.0, 2),
        ((0.375, 0.75), (1000.0, 1e-17), 0.5, 500.0, None),
        ((1.0, 1.0), (1e16, 1.0), 0.01, 1e16, 677),
        ((0.5, 0.5), (1000.0, 1000.0), 1e-20, 1000.0, None),
        ((0.5, 0.5), (1000.0, 1000.0), 1e-7, 1000.0, None),
        ((1.0, 1.0), (1e308, 1e-304), 0.0001, 1e308, None),
    ],
)
def test_mixed_exposure_at_the_entrant_cap(
    risks, weights, share, target, draw
):
    frame = _roster().iloc[:2].assign(weight=list(weights))
    frame.loc[1, ["entry_kind", "entry_year"]] = [ENTRY_KIND_IMMIGRANT, YEAR]
    law = replace(
        _pair_law(risks, target / 1000),
        timing=ExitTimingConvention(share, SOURCE),
    )
    p, survival = _mixed_reference(weights[1], target, share)
    expected = [(1 - Fraction(survival)) * Fraction(risks[0] / risks[1]), p]
    _within_one_ulp(law(frame, _context()), expected)
    if draw is not None:
        result = run_gate(
            frame.iloc[:1],
            _modules(_unchanged),
            GateRunRequest(YEAR, draw),
            schedule_builder=recorded(
                {YEAR: frame.iloc[1:]}, law(frame, _context())[1]
            ),
            emigration_hazard=law,
            reserved_real_ids=[12],
        )
        assert _exits(result, PopulationEventKind.EMIGRATION) == {11, 13}


def test_fractional_capacity_stops_at_the_last_weighted_cap():
    frame = (
        _roster()
        .iloc[:2]
        .assign(
            weight=[1000.0, 0.0],
            entry_year=YEAR,
            entry_kind=ENTRY_KIND_IMMIGRANT,
        )
    )
    law = replace(
        _pair_law([0.5, 0.375], 1.0), timing=ExitTimingConvention(0.5, SOURCE)
    )
    np.testing.assert_array_equal(law(frame, _context()), [1.0, 0.5])


@pytest.mark.parametrize("share", [math.ulp(0.0), 1e-80, 1e-5])
def test_common_cap_resolves_even_at_a_tiny_share(share):
    frame, _ = _adjacent_risks(0.9)
    law = replace(
        _law(0, 0.25, share=share),
        shape=ExitLawShape(_table().assign(probability=0.75), SOURCE),
    )
    np.testing.assert_array_equal(law(frame, _context()), [0.125, 0.125])


@pytest.mark.parametrize("risk", [1e-40, 1e-100, 1e-200, 1e-310])
def test_tiny_product_beside_a_full_target(risk):
    frame = _roster().iloc[:2].assign(weight=[1e308, 1e-304])
    law = _pair_law([0.75, risk], 1e305)
    scale = Fraction(1e308) / (
        Fraction(1e308) * Fraction(0.75) + Fraction(1e-304) * Fraction(risk)
    )
    assert scale < Fraction(4, 3)
    np.testing.assert_array_equal(
        law(frame, _context()),
        [float(scale * r) for r in map(Fraction, [0.75, risk])],
    )


def test_cell_weight_keeps_a_single_person_beside_a_large_weight():
    frame = (
        _roster()
        .iloc[[0, 0, 1]]
        .assign(person_id=[11, 12, 13], weight=[1e16, 1.0, 8.0])
    )
    law = _pair_law([1.0, 0.125], (1e16 + 2) / 1000)
    np.testing.assert_array_equal(law(frame, _context()), [1.0, 1.0, 0.125])


def test_report_rounds_only_once():
    frame = _roster().iloc[:2].assign(weight=[1.0, 5.0])
    law = _pair_law([0.5, 0.5], 0.001)
    p = law(frame, _context())
    np.testing.assert_array_equal(p, [1 / 6, 1 / 6])
    assert math.fsum(frame.weight * p) < 1
    assert law.expected_exits(frame, _context()) == {"pooled": 1.0}


@pytest.mark.parametrize(
    "j,weight", [(2, 1845043342217373.5), (10, 1846519081595520.8)]
)
def test_final_tolerance_uses_exact_products(j, weight):
    thousands = math.ldexp(10000 + j, -1010)
    goal = Fraction(thousands) * 1000
    nearest = float(goal / Fraction(weight))
    actual = Fraction(weight) * Fraction(nearest)
    assert (abs(actual - goal) * 10**12 <= goal) == (j == 2)
    frame = _roster().iloc[:1].assign(weight=weight)
    law = _law(0, thousands)
    if j == 2:
        np.testing.assert_array_equal(law(frame, _context()), [nearest])
        assert law.expected_exits(frame, _context()) == {
            "pooled": float(actual)
        }
    else:
        with pytest.raises(ExitPrecisionUnavailable, match="1e-12"):
            law(frame, _context())


def _sized(risks, weights, arriving, share, target):
    """Size one invented category straight from its cells."""
    return exit_law._size(
        "invented",
        target,
        np.array(weights, dtype=float),
        np.array(risks),
        np.array(arriving, dtype=bool),
        ExitTimingConvention(share, SOURCE),
    )


@settings(max_examples=60, deadline=None, derandomize=True)
@given(
    cells=st.lists(
        st.tuples(
            st.integers(1, 1000),
            st.sampled_from([0, 1, 5, 1000]),
            st.booleans(),
        ),
        min_size=1,
        max_size=4,
    ),
    share=st.sampled_from([0.1, 0.3, 0.5, 0.9]),
    part=st.sampled_from([0.001, 0.1, 0.5, 0.9, 0.99]),
)
@example(cells=[(500, 1, True)], share=0.1, part=0.001)
@example(cells=[(500, 1, True)], share=0.3, part=0.1)
def test_the_first_precision_never_changes_an_answer(cells, share, part):
    """Force uncertain trials at two digits before refining the bounds."""
    risks, weights, arriving = zip(*cells, strict=True)
    risks = [r / 1000 for r in risks]
    target = part * sum(weights)
    if not target:
        return
    usual = _sized(risks, weights, arriving, share, target)
    with patch.object(exit_law, "_PRECISIONS", (2, 4, 8, 16, 40, 80, 160)):
        coarse = _sized(risks, weights, arriving, share, target)
    np.testing.assert_array_equal(coarse, usual)


@pytest.mark.parametrize("share", [0.3, 0.5])
def test_a_weightless_arrival_keeps_its_part_year_exposure(share):
    """Size the category on others alone, then time the arrival's own risk."""
    p = _sized([0.5, 0.25], [1000, 0], [False, True], share, 500.0)
    assert p[0] == 0.5
    _within_one_ulp(p[1:], [1 - Decimal("0.75") ** Decimal(share)])


def test_full_exposure_takes_the_exact_linear_path():
    """A share of one leaves no fractional cell, so no search may run."""
    with patch.object(exit_law, "_fractional", side_effect=AssertionError):
        p = _sized([0.5, 0.25], [1000, 1000], [False, True], 1.0, 375.0)
    np.testing.assert_array_equal(p, [0.25, 0.125])


def test_two_tiny_exposures_keep_the_root_inside_the_bracket():
    """At this share the terms beyond first order are negligible."""
    share = 1e-60
    p = _sized([0.5, 1.0], [1000, 1000], [True, True], share, 5e-58)
    # The product of the annual survivals equals exp(-0.5) to first order.
    scale = 1.5 - math.sqrt(0.25 + 2 * math.exp(-0.5))
    expected = [-share * math.log1p(-r * scale) for r in (0.5, 1.0)]
    np.testing.assert_allclose(p, expected, rtol=1e-12, atol=0)


def test_weightless_arrival_at_an_incumbents_cap():
    p = _sized([0.5, 0.375], [1000, 0], [False, True], 0.5, 1000.0)
    np.testing.assert_array_equal(p, [1, 0.5])


def test_full_exposure_rounds_the_exact_linear_solution():
    risks, weights = [1.0, 0.75, 0.55], [1024, 1e-40, 1e-40]
    target = math.nextafter(512.0, math.inf)
    p = _sized(risks, weights, [False, True, False], 1.0, target)
    scale = Fraction(target) / sum(
        Fraction(r) * Fraction(w) for r, w in zip(risks, weights, strict=True)
    )
    np.testing.assert_array_equal(
        p, [float(scale * Fraction(r)) for r in risks]
    )


def _pair_reference(risks, weights, target, share):
    """Solve two invented rows independently, with the second arriving."""
    if share == 1:
        # The sum of two minima is the minimum of four linear forms.
        # Below capacity all three nonconstant forms must reach the goal.
        a, b = map(Fraction, risks)
        u, v = map(Fraction, weights)
        goal = Fraction(target)
        scale = max(
            goal / (u * a + v * b), (goal - u) / (v * b), (goal - v) / (u * a)
        )
        return [float(min(1, r * scale)) for r in (a, b)]
    with localcontext() as ctx:
        ctx.prec = 90
        a, b = map(Decimal, risks)
        u, v = map(Decimal, weights)
        low, high = Decimal(0), 1 / min(a, b)
        for _ in range(200):
            scale = (low + high) / 2
            p = min(Decimal(1), a * scale)
            q = 1 - max(Decimal(0), 1 - b * scale) ** Decimal(share)
            if u * p + v * q < Decimal(target):
                low = scale
            else:
                high = scale
        return [p, q]


@settings(max_examples=24, deadline=None, derandomize=True)
@given(
    risks=st.tuples(*[st.floats(0.0625, 1)] * 2),
    weights=st.tuples(*[st.integers(1, 32)] * 2),
    share=st.sampled_from([1.0, 0.25, 0.5, 0.875]),
    part=st.integers(1, 15),
    power=st.integers(-960, 960),
)
@example(risks=(0.75, 0.125), weights=(1, 4), share=1.0, part=14, power=-900)
@example(risks=(0.125, 0.75), weights=(3, 1), share=0.5, part=8, power=900)
@example(risks=(1.0, 1.0), weights=(1, 1), share=0.5, part=10, power=1)
def test_pair_accuracy_monotonicity_scaling_and_splitting(
    risks, weights, share, part, power
):
    weights = [1000.0 * w for w in weights]
    frame = _roster().iloc[:2].assign(weight=weights)
    frame.loc[1, ["entry_kind", "entry_year"]] = [ENTRY_KIND_IMMIGRANT, YEAR]
    step = sum(weights) / 16
    target = part * step

    def sized(rows, goal):
        law = replace(
            _pair_law(list(risks), goal / 1000),
            timing=ExitTimingConvention(share, SOURCE),
        )
        return law(rows, _context())

    p = sized(frame, target)
    reference = _pair_reference(risks, weights, target, share)
    if share == 1:
        np.testing.assert_array_equal(p, reference)
    else:
        _within_one_ulp(p, reference)
    actual = sum(
        Fraction(w) * Fraction(q) for w, q in zip(weights, p, strict=True)
    )
    assert abs(actual - Fraction(target)) * 10**12 <= Fraction(target)
    assert np.all(p <= sized(frame, target + step))
    scaled = frame.assign(weight=np.ldexp(weights, power))
    np.testing.assert_array_equal(sized(scaled, math.ldexp(target, power)), p)
    split = frame.iloc[[0, 1, 1]].assign(
        person_id=[11, 13, 17],
        weight=[weights[0], weights[1] / 4, 3 * weights[1] / 4],
    )
    np.testing.assert_array_equal(sized(split, target), p[[0, 1, 1]])


@settings(max_examples=18, deadline=None, derandomize=True)
@given(
    weights=st.lists(st.floats(0, 1e308), min_size=3, max_size=3),
    p=st.lists(st.floats(0, 1), min_size=3, max_size=3),
)
@example(weights=[0.0, 0.0, 0.0], p=[0.9, 0.1, 0.5])
@example(weights=[math.ulp(0.0), 0.0, 0.0], p=[0.25, 0.75, 0.0])
@example(weights=[1e308, 1e308, 1e-304], p=[0.1, 0.2, 0.9])
@example(weights=[0.1, 0.7, 0.9], p=[0.3, 0.3, 0.3])
def test_unit_mean_rounds_only_once(weights, p):
    mass = list(map(Fraction, weights)) if any(weights) else [1] * 3
    exact = sum(w * Fraction(q) for w, q in zip(mass, p, strict=True))
    expected = float(exact / sum(mass))
    got = exit_law._unit_means(
        np.zeros(3, int), np.array(weights), np.array(p)
    )
    np.testing.assert_array_equal(got, [expected] * 3)


@settings(max_examples=8, deadline=None, derandomize=True)
@given(small=st.integers(1, 2000), extra=st.integers(0, 100))
@example(small=1, extra=0)
@example(small=1000, extra=200)
def test_small_unit_resolves_the_scale_beside_a_large_unit(small, extra):
    """Compare with the two linear pieces on either side of the first cap."""
    frame = _roster().iloc[:2].assign(weight=[1e16, small], family=[1, 2])
    thousands = (1e16 + min(extra, small // 2)) / 1000
    target = thousands * 1000
    law = _pair_law([1, 0.125], thousands, "family")
    with localcontext() as ctx:
        ctx.prec = 60
        remaining = Decimal(target) - Decimal(10**16)
        if 8 * remaining > small:
            expected = [1, float(remaining / small)]
        else:
            scale = Decimal(target) / (Decimal(10**16) + Decimal(small) / 8)
            expected = [float(scale), float(scale / 8)]
    np.testing.assert_allclose(law(frame, _context()), expected, rtol=1e-12)


def test_large_unit_half_target_is_below_the_first_cap():
    frame = _roster().iloc[:2].assign(weight=[1e16, 1], family=[1, 2])
    law = _pair_law([1, 0.125], 5e12, "family")
    np.testing.assert_allclose(
        law(frame, _context()), [0.5, 0.0625], rtol=1e-12
    )


@pytest.mark.parametrize("column", [None, "family"])
def test_huge_weights_allow_a_representable_target(column):
    frame = _roster().iloc[:2].assign(weight=1e308)
    law = _pair_law([0.125, 0.25], 1e304, column)
    expected = [1 / 30, 1 / 15] if column is None else [0.05, 0.05]
    p = law(frame, _context())
    np.testing.assert_allclose(p, expected, rtol=1e-12)
    assert math.isclose(math.fsum(frame.weight * p), 1e307, rel_tol=1e-12)
    assert law.expected_exits(frame, _context())["pooled"] == pytest.approx(
        1e307, rel=1e-12
    )


@settings(max_examples=6, deadline=None, derandomize=True)
@given(power=st.integers(16, 60))
@example(power=16)
def test_refuse_unrepresentable_individual_and_family_means(power):
    """A positive target below half a probability step cannot round to zero."""
    heavy = 10.0**power
    frame = _roster().iloc[:2].assign(weight=[1.0, heavy])
    law = _pair_law([1, 0], 1e-311, "family")
    personal = _pair_law([1, 1], 1e-311)
    assert math.isclose(
        personal(frame.iloc[:1], _context())[0], 1e-311 * 1000, rel_tol=1e-12
    )
    for candidate, rows in ((personal, frame.iloc[1:]), (law, frame)):
        with pytest.raises(
            ExitPrecisionUnavailable, match="EXIT_PRECISION_UNAVAILABLE"
        ):
            candidate(rows, _context())
        with pytest.raises(ExitPrecisionUnavailable):
            candidate.expected_exits(rows, _context())


def test_normalization_preserves_subnormal_inputs_beside_huge_weights():
    tiny = math.ulp(0.0)
    frame = _roster().iloc[:2].assign(weight=[1.0, 1e308])
    law = _pair_law([1, 0], tiny)
    np.testing.assert_array_equal(law(frame, _context()), [1000 * tiny, 0])
    assert law.expected_exits(frame, _context())["pooled"] == 1000 * tiny
    frame["weight"] = [1e308, tiny]
    law = _pair_law([1, 0.125], 1e305)
    np.testing.assert_array_equal(law(frame, _context()), [1, 0.125])


def test_refuse_overflow_in_reported_persons_even_with_small_relative_error():
    largest = float(np.finfo(float).max)
    with pytest.raises(ExitPrecisionUnavailable, match="expected exits"):
        exit_law._expected(
            "pooled",
            np.array([largest, largest]),
            np.array([1.0, 2.0**-53]),
            largest,
        )


def test_refuse_nonzero_rounding_error_outside_relative_bound():
    frame = _roster().iloc[:1].assign(weight=1e16)
    with pytest.raises(ExitPrecisionUnavailable, match="1e-12"):
        _law(0, 1e-310)(frame, _context())


@pytest.mark.parametrize("parts", [(0, 1e308), (1e308, 1e308)])
def test_refuse_unrepresentable_person_control(parts):
    law = _law()
    controls = replace(
        law.controls,
        thousands={
            (YEAR, "fir"): parts[0],
            (YEAR, "elm"): 0,
            (YEAR, "ash"): parts[1],
        },
    )
    with pytest.raises(ExitPrecisionUnavailable):
        replace(law, controls=controls)(_roster(), _context())


@pytest.mark.parametrize("invalid", [-1.0, np.nan, np.inf, 1.5])
def test_invalid_risks_cannot_start_a_scale_search(invalid):
    with pytest.raises(ExitBracketInvalid, match="EXIT_BRACKET_INVALID"):
        exit_law._size(
            "pooled",
            375,
            np.array([1000.0, 1000.0]),
            np.array([1.0, invalid]),
            np.array([False, False]),
            _law().timing,
        )


def test_raise_precision_or_refuse_a_tiny_share():
    frame = _roster().iloc[:2].assign(weight=1000.0)
    frame.loc[1, ["entry_kind", "entry_year"]] = [ENTRY_KIND_IMMIGRANT, YEAR]
    law = replace(
        _law(0, 0.25, share=1e-60),
        shape=ExitLawShape(_table().assign(probability=0.5), SOURCE),
    )
    with patch.object(exit_law, "_PRECISIONS", (40,)):
        with pytest.raises(ExitPrecisionUnavailable, match="certify"):
            law(frame, _context())
    # At this share the change in annual risk is below 1e-60.
    with localcontext() as ctx:
        ctx.prec = 110
        entrant = 1 - Decimal("0.75") ** Decimal(1e-60)
    _within_one_ulp(law(frame, _context()), [0.25, entrant])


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


def _gate(frame, law):
    return run_gate(
        frame,
        _modules(_unchanged),
        GateRunRequest(YEAR, 2),
        emigration_hazard=law,
        reserved_real_ids=(),
    )


def _refuses_before_draw(frame, law, error, match):
    with patch.object(
        DirectRNGStreams,
        "tagged_child_generator",
        autospec=True,
        side_effect=DirectRNGStreams.tagged_child_generator,
    ) as draw:
        with pytest.raises(error, match=match):
            _gate(frame, law)
        draw.assert_not_called()


class C(str, Enum):
    A = "red"
    B = "blue"
    FIR = "fir"


class _Alias(str):
    """Give distinct keys the same string value."""

    __hash__ = str.__hash__

    def __eq__(self, other):
        return self is other


@pytest.mark.parametrize("reverse", [False, True])
def test_enum_value_and_display_name_get_separate_exits(reverse):
    frame = _roster().iloc[:2].assign(weight=1000.0)
    groups = [(C.A, ("fir", "elm")), ("C.A", ("ash",))]
    labels = ["red", "C.A"]
    if reverse:
        groups.reverse()
    rule = ExitCategoryRule(dict(groups), lambda f, c: labels, SOURCE)
    law = replace(_law(0.5, 0.5), categories=rule)
    p = law(frame, _context())
    totals = dict(zip(labels, frame.weight * p, strict=True))
    assert totals == {"red": 500, "C.A": 500}
    assert law.expected_exits(frame, _context()) == totals
    with patch.object(DirectRNGStreams, "tagged_child_generator") as draw:
        draw.return_value.random.return_value = 0.25
        result = _gate(frame, law)
    assert _exits(result, PopulationEventKind.EMIGRATION) == {11, 13}


@settings(max_examples=8, deadline=None, derandomize=True)
@given(keys=st.booleans(), labels=st.booleans(), reverse=st.booleans())
def test_category_and_component_names_use_string_values(keys, labels, reverse):
    frame = _roster().iloc[:2].assign(weight=1000.0, color=["red", "blue"])
    if reverse:
        frame = frame.iloc[::-1]
    base = _law(0.25, 0.5, pooled=False)
    groups = base.categories.components_by_category
    names = {C.A: (C.FIR, "elm"), C.B: ("ash",)} if keys else groups
    values = [C.A, C.B] if labels else ["red", "blue"]
    rule = ExitCategoryRule(names, lambda f, c: values, SOURCE)
    law = replace(base, categories=rule)
    stored = rule.components_by_category
    assert stored == groups
    for key, components in stored.items():
        assert all(type(name) is str for name in (key, *components))
    np.testing.assert_array_equal(
        law(frame, _context()), base(frame, _context())
    )
    assert law.expected_exits(frame, _context()) == {"red": 250, "blue": 500}


def test_duplicate_string_values_refuse_even_for_distinct_keys():
    groups = {_Alias("red"): ("fir", "elm"), _Alias("red"): ("ash",)}
    assert len(groups) == 2
    with pytest.raises(ExitCategoryInvalid):
        ExitCategoryRule(groups, lambda f, c: [], SOURCE)


def test_unit_members_share_the_category_of_their_string_value():
    frame = _roster().iloc[:2].assign(weight=1000.0)
    rule = ExitCategoryRule(
        {"red": COMPONENTS}, lambda f, c: ["red", _Alias("red")], SOURCE
    )
    # Neither row can meet the control alone, even before family averaging.
    law = replace(_law(1.5, 0, column="family"), categories=rule)
    np.testing.assert_array_equal(law(frame, _context()), [0.75, 0.75])
    assert law.expected_exits(frame, _context()) == {"red": 1500}


@settings(max_examples=8, deadline=None, derandomize=True)
@given(
    hidden=st.sampled_from(["red", "blue"]),
    column=st.sampled_from([None, "family"]),
    index=st.integers(0, 1),
)
@example(hidden="red", column=None, index=1)
@example(hidden="blue", column=None, index=1)
@example(hidden="red", column="family", index=1)
@example(hidden="blue", column="family", index=1)
def test_masked_categories_refuse_before_drawing(hidden, column, index):
    frame = _roster().iloc[:2].assign(weight=1000.0)
    raw = np.ma.array(["red", "red"], mask=False)
    raw[index] = hidden
    raw.mask[index] = True
    law = (
        _law(1, 0, column=column, pooled=False)
        if column
        else _law(0, 1, pooled=False)
    )
    rule = replace(law.categories, category_of=lambda f, c: raw)
    _refuses_before_draw(
        frame,
        replace(law, categories=rule),
        ExitCategoryInvalid,
        "per survivor",
    )


def test_clear_category_mask_preserves_assignments():
    frame = _roster().iloc[:2].assign(weight=1000.0)
    raw = np.ma.array(["red", "blue"], mask=False)
    law = _law(0, 1, pooled=False)
    rule = replace(law.categories, category_of=lambda f, c: raw)
    result = _gate(frame, replace(law, categories=rule))
    assert _exits(result, PopulationEventKind.EMIGRATION) == {13}


@pytest.mark.parametrize(
    "raw",
    [
        "ab",
        {"a": 0, "b": 1},
        np.array([["a"], ["b"]]),
        pd.DataFrame(columns=["a", "b"]),
        ["a", None],
        ["a", np.nan],
        ["a", pd.NA],
        ["a", "unknown"],
    ],
)
def test_categories_require_one_declared_string_per_survivor(raw):
    rule = ExitCategoryRule(
        {"a": ("fir", "elm"), "b": ("ash",)}, lambda f, c: raw, SOURCE
    )
    with pytest.raises(ExitCategoryInvalid, match="per survivor"):
        replace(_law(0, 0), categories=rule)(_roster().iloc[:2], _context())


@pytest.mark.parametrize("reverse", [False, True])
def test_a_series_of_labels_must_keep_the_survivors_index(reverse):
    """Sorting by label once sent the wrong survivor abroad."""
    frame = _roster().iloc[:2].assign(weight=1000.0, color=["blue", "red"])
    law = _law(0, 1, pooled=False)

    def ruled(category_of):
        rule = replace(law.categories, category_of=category_of)
        return replace(law, categories=rule)

    given = frame.iloc[::-1] if reverse else frame
    kept = ruled(lambda f, c: f["color"])(given, _context())
    np.testing.assert_array_equal(kept, [0, 1] if reverse else [1, 0])
    for other in (
        lambda f, c: f.sort_values("color", ascending=False)["color"],
        lambda f, c: f.set_index("person_id")["color"],
    ):
        _refuses_before_draw(given, ruled(other), ExitCategoryInvalid, "index")


@pytest.mark.parametrize("column", [None, "family"])
@settings(max_examples=2, deadline=None, derandomize=True)
@given(dtype=st.sampled_from([float, object]))
@example(dtype=bool)
def test_category_series_requires_integer_positions(column, dtype):
    frame = (
        _roster()
        .iloc[[3, 0]]
        .assign(person_id=[11, 13], weight=1000.0, family=[1, 2])
    )
    law = _law(0, 1, column=column, pooled=False)

    def bad(f, context):
        if dtype is bool:
            return f.set_index("foreign_born").sort_index().color
        return f.color.set_axis(pd.Index([0, 1], dtype=dtype))

    def ruled(callback):
        return replace(
            law, categories=replace(law.categories, category_of=callback)
        )

    for good in (
        lambda f, c: f.color.to_numpy(),
        lambda f, c: f.color.set_axis(pd.Index([0, 1], dtype="int32")),
    ):
        np.testing.assert_array_equal(ruled(good)(frame, _context()), [1, 0])
    _refuses_before_draw(frame, ruled(bad), ExitCategoryInvalid, "index")


def test_family_categories_refuse_a_reordered_series_before_drawing():
    frame = (
        _roster()
        .iloc[:2]
        .assign(weight=1000.0, family=[1, 2], color=["red", "blue"])
    )
    law = _law(0, 1, column="family", pooled=False)
    rule = replace(
        law.categories, category_of=lambda f, c: f.sort_values("color").color
    )
    _refuses_before_draw(
        frame, replace(law, categories=rule), ExitCategoryInvalid, "index"
    )


@pytest.mark.parametrize("last", [0, 1])
def test_inexact_capacity_weight_refuses_before_drawing(last):
    frame = (
        _roster().iloc[:2].assign(weight=np.array([10**16 - 1, last], "int64"))
    )
    law = _pair_law([0.75, 0.125], 1e13)
    _refuses_before_draw(frame, law, ExitWeightInvalid, "binary64")


@pytest.mark.parametrize("mode", ["direct", "registry"])
def test_zero_exposure_excludes_scheduled_member_from_family(mode):
    frame = _roster().iloc[[3, 4]].assign(weight=1000.0)
    law = _law(0, 1, column="family", share=0)
    np.testing.assert_array_equal(law(frame, _context()), [0, 1])
    np.testing.assert_array_equal(
        law.exit_unit_leads(frame, _context()), [19, 23]
    )
    result = run_gate(
        frame.iloc[1:],
        _modules(_unchanged),
        GateRunRequest(YEAR, 2),
        scheduled_entries={YEAR: frame.iloc[:1]},
        emigration_hazard=law,
        rng_streams=mode,
        reserved_real_ids=(),
    )
    assert _exits(result, PopulationEventKind.SCHEDULED_ENTRY) == {19}
    assert _exits(result, PopulationEventKind.EMIGRATION) == {23}
    assert result.projection.slices[-1].person_id.tolist() == [19]
    with pytest.raises(ExitControlBeyondRiskSet):
        _law(0, 1.001, column="family", share=0)(frame, _context())


def test_excluded_relatives_each_keep_their_own_lead():
    frame = (
        _roster()
        .iloc[[0, 3, 5]]
        .assign(weight=1000.0, family=12, color=["red", "blue", "red"])
    )
    frame.loc[5, ["entry_kind", "entry_year"]] = [ENTRY_KIND_IMMIGRANT, YEAR]
    law = _law(0.125, 0, column="family", pooled=False, share=0)
    np.testing.assert_array_equal(law(frame, _context()), [0.125, 0, 0])
    np.testing.assert_array_equal(
        law.exit_unit_leads(frame, _context()), frame.person_id
    )


@pytest.mark.parametrize("mode", ["direct", "registry"])
@pytest.mark.parametrize("share", [0.0, 0.5])
def test_native_born_scheduled_immigrant_faces_entry_year_timing(mode, share):
    frame = _roster().iloc[:2].assign(weight=1000.0)
    frame.loc[1, ["entry_kind", "entry_year"]] = [ENTRY_KIND_IMMIGRANT, YEAR]
    entrant = 1 - 0.75**share
    law = _law(0, 0.125 + entrant, share=share)
    np.testing.assert_allclose(
        law(frame, _context()), [0.125, entrant], rtol=1e-12, atol=0
    )
    result = run_gate(
        frame.iloc[:1],
        _modules(_unchanged),
        GateRunRequest(YEAR, 0),
        schedule_builder=recorded({YEAR: frame.iloc[1:]}, entrant),
        emigration_hazard=law,
        rng_streams=mode,
        reserved_real_ids=[12],
    )
    assert _exits(result, PopulationEventKind.SCHEDULED_ENTRY) == {13}
    # Draw zero puts the second uniform between zero and the half-year risk.
    assert _exits(result, PopulationEventKind.EMIGRATION) == (
        {13} if share else set()
    )


@settings(max_examples=8, deadline=None, derandomize=True)
@given(share=st.floats(0, 1), period=st.integers(1, 5))
@example(share=0.0, period=2)
@example(share=0.5, period=2)
def test_current_immigrant_exposure_is_independent_of_nativity(share, period):
    frame = _roster().iloc[[0, 1, 3]].assign(weight=1000.0)
    frame.loc[1, ["entry_kind", "entry_year"]] = [ENTRY_KIND_IMMIGRANT, YEAR]
    table = _table().assign(probability=0.5)
    exposed = -math.expm1(share * math.log(0.5))
    law = replace(
        _law(0, 0.5 + 2 * exposed, share=share),
        shape=ExitLawShape(table, SOURCE),
    )
    p = law(frame, replace(_context(), period_index=period))
    np.testing.assert_allclose(p, [0.5, exposed, exposed], rtol=1e-12, atol=0)


def _all_die(frame, *args):
    return frame.iloc[:0].copy()


@pytest.mark.parametrize("mode", ["direct", "registry"])
def test_empty_gate_checks_controls_and_skips_plain_hazards(mode):
    frame = _roster()

    def run(hazard):
        return run_gate(
            frame,
            _modules(_all_die),
            GateRunRequest(YEAR),
            emigration_hazard=hazard,
            rng_streams=mode,
            reserved_real_ids=(),
        )

    zero = _law(0, 0)
    missing = replace(
        zero,
        controls=replace(
            zero.controls,
            thousands={(YEAR + 1, name): 0 for name in COMPONENTS},
        ),
    )
    plain = Mock(side_effect=AssertionError("empty hazard called"))
    with patch.object(DirectRNGStreams, "tagged_child_generator") as draw:
        with pytest.raises(ControlSourceUnavailable, match=str(YEAR)):
            run(missing)
        with pytest.raises(ExitControlBeyondRiskSet):
            run(_law(0, 0.001, pooled=False))
        result = run(zero)
        assert _exits(result, PopulationEventKind.DEATH) == set(
            frame.person_id
        )
        assert result.projection.slices[-1].empty
        assert result.events == run(plain).events
        plain.assert_not_called()
        assert not plain.method_calls
        draw.assert_not_called()


@pytest.mark.parametrize("mode", ["direct", "registry"])
def test_mock_is_a_plain_hazard(mode):
    plain = Mock(return_value=[0.0] * 6)
    result = run_gate(
        _roster(),
        _modules(_unchanged),
        GateRunRequest(YEAR),
        emigration_hazard=plain,
        rng_streams=mode,
        reserved_real_ids=(),
    )
    plain.assert_called_once()
    assert not plain.method_calls
    assert not result.events


@settings(max_examples=4, deadline=None, derandomize=True)
@given(ages=st.permutations([15, 22, 31, 26]).filter(lambda a: a != sorted(a)))
@example(ages=[15, 22, 31, 26])
def test_lead_series_must_follow_survivor_order(ages):
    """Keep each family together even when both have the same probability."""
    frame = (
        _roster().iloc[:4].assign(weight=1000.0, family=[2, 1, 2, 1], age=ages)
    )

    class Hazard:
        def __init__(self, kind):
            self.kind = kind

        def __call__(self, f, context):
            return np.repeat(0.5, len(f))

        def exit_unit_leads(self, f, context):
            if self.kind in ("sorted", "restored"):
                f = f.sort_values("age")
            leads = f.groupby("family").person_id.transform("min")
            if self.kind == "restored":
                leads = leads.sort_index()
            elif self.kind == "named":
                leads = leads.rename_axis("row")
            elif self.kind == "float":
                leads = leads.set_axis(leads.index.astype(float))
            return leads.to_numpy() if self.kind == "array" else leads

    # Same labels in the same order pass, whatever the index's class or name.
    for kind in ("simple", "array", "restored", "named"):
        result = run_gate(
            frame,
            _modules(_unchanged),
            GateRunRequest(YEAR, 0),
            emigration_hazard=Hazard(kind),
            reserved_real_ids=(),
        )
        assert _exits(result, PopulationEventKind.EMIGRATION) == {13, 19}
    _refuses_before_draw(frame, Hazard("sorted"), ExitLeadInvalid, "index")
    # Float labels equal to the positions still name no survivor.
    _refuses_before_draw(frame, Hazard("float"), ExitLeadInvalid, "index")


@pytest.mark.parametrize("mode", ["direct", "registry"])
@pytest.mark.parametrize(
    "leads, probabilities, refusal",
    [
        ([11, 11], [1, 0], ExitLeadInvalid),
        ([11], [1, 1], ExitLeadInvalid),
        ([[11], [11]], [1, 1], ExitLeadInvalid),
        ([13, 11], [1, 1], ExitLeadInvalid),
        ([11, 17], [1, 1], IdOrStreamCollision),
        ([11, 11.0], [1, 1], ExitLeadInvalid),
        ([11, True], [1, 1], ExitLeadInvalid),
        ([13, pd.NA], [1, 1], ExitLeadInvalid),
        (np.ma.array([11, 13], mask=[0, 1]), [0.5, 0.5], ExitLeadInvalid),
        (np.ma.array([11, 11], mask=True), [0.5, 0.5], ExitLeadInvalid),
        (np.ma.array([11, 11], mask=False), [0.5, 0.5], ExitLeadInvalid),
        (pd.array([11, None], dtype="Int64"), [0.5, 0.5], ExitLeadInvalid),
        ([11, 11], [0.5, math.nextafter(0.5, 0)], ExitLeadInvalid),
    ],
)
def test_invalid_leads_refuse_before_drawing(
    mode, leads, probabilities, refusal
):
    class Hazard:
        def __call__(self, frame, context):
            return probabilities

        def exit_unit_leads(self, frame, context):
            return leads

    with patch.object(DirectRNGStreams, "tagged_child_generator") as draw:
        with pytest.raises(refusal, match=refusal.code):
            run_gate(
                _roster().iloc[:3],
                _modules(lambda f, *_: f.iloc[:2]),
                GateRunRequest(YEAR),
                emigration_hazard=Hazard(),
                rng_streams=mode,
                reserved_real_ids=(),
            )
        draw.assert_not_called()


@pytest.mark.parametrize("mode", ["direct", "registry"])
def test_noncallable_lead_declaration_refuses(mode):
    hazard = Mock(return_value=[0.0] * 6)
    hazard.exit_unit_leads = True
    with pytest.raises(ExitLeadInvalid, match="callable"):
        run_gate(
            _roster(),
            _modules(_unchanged),
            GateRunRequest(YEAR),
            emigration_hazard=hazard,
            rng_streams=mode,
            reserved_real_ids=(),
        )


@settings(max_examples=8, deadline=None, derandomize=True)
@given(draw=st.integers(0, 100), share=st.sampled_from([0.0, 0.375, 1.0]))
def test_individual_draws_match_plain_hazard_through_gate(draw, share):
    """Use OP1's own person draws even with a scheduled arrival."""
    frame = _roster()
    # The projection's allocator numbers an arrival above the roster.
    frame.loc[3, "person_id"] = 31
    frame = frame.sort_values("person_id", ignore_index=True)
    initial = frame.iloc[:5]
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
            schedule_builder=recorded(
                {YEAR: frame.iloc[5:]}, probabilities[5]
            ),
            emigration_hazard=hazard,
            reserved_real_ids=[30],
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
            reserved_real_ids=(),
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
    disabled = run_gate(frame, modules, request, reserved_real_ids=())
    assert_frame_equal(disabled.projection.slices[-1], closed.slices[-1])
    calls = []
    tagged = DirectRNGStreams.tagged_child_generator

    def record(streams, period, module, tag, ordinal):
        calls.append((period, module, tag, ordinal))
        return tagged(streams, period, module, tag, ordinal)

    with patch.object(DirectRNGStreams, "tagged_child_generator", record):
        enabled = run_gate(
            frame,
            modules,
            request,
            emigration_hazard=_law(column="family"),
            reserved_real_ids=(),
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
            reserved_real_ids=(),
        )

    result = run()
    np.testing.assert_array_equal(
        result.projection.slices[-1].age, frame.age + 1
    )
    hazard.exit_unit_leads = lambda frame, context: [999] * len(frame)
    with pytest.raises(IdOrStreamCollision, match="ID_OR_STREAM_COLLISION"):
        run()


def test_plain_hazard_refuses_a_missing_ordinal_before_drawing():
    ledger = EventLedger()
    adapter = _ExitAdapter(_unchanged, ledger, Mock(return_value=[1.0] * 6))
    context = _context()
    ordinals = dict(context.person_ordinals)
    del ordinals[29]
    context = replace(
        context,
        person_ordinals=ordinals,
        rng_registry=ProjectionRNGRegistry(0, 1),
    )
    with patch.object(DirectRNGStreams, "tagged_child_generator") as draw:
        with pytest.raises(IdOrStreamCollision, match="no projection RNG"):
            adapter(_roster(), context, np.random.default_rng(1))
        draw.assert_not_called()
    assert not ledger.events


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


def test_category_callback_cannot_expand_the_roster():
    def label(frame, context):
        frame.loc[len(frame)] = frame.iloc[0]
        return ["pooled"] * len(frame)

    law = _law()
    with pytest.raises(ExitCategoryInvalid, match="per survivor"):
        replace(law, categories=replace(law.categories, category_of=label))(
            _roster(), _context()
        )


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


def _check_weight(column, value):
    """Compare against the original Python number before NumPy coercion."""
    frame = _roster().iloc[:2].assign(weight=column)
    law = _law(0, 0.25)
    if value != float(value):
        with pytest.raises(ExitWeightInvalid, match="binary64"):
            law(frame, _context())
    else:
        binary = frame.assign(weight=[float(value), 1000.0])
        np.testing.assert_array_equal(
            law(frame, _context()), law(binary, _context())
        )


@settings(max_examples=14, deadline=None, derandomize=True)
@given(power=st.sampled_from([53, 63]), offset=st.integers(-4096, 4096))
@example(power=53, offset=1)
@example(power=53, offset=2)
@example(power=63, offset=-1)
@example(power=63, offset=0)
@example(power=63, offset=1)
def test_integer_weights_require_exact_binary64_in_every_storage(
    power, offset
):
    value = 2**power + offset
    signed = value < 2**63
    plain = np.array([value, 1000], "int64" if signed else "uint64")
    nullable = pd.array(plain, dtype="Int64" if signed else "UInt64")
    for column in (plain, nullable, pd.Series(list(plain), dtype=object)):
        _check_weight(column, value)


@settings(max_examples=12, deadline=None, derandomize=True)
@given(value=st.fractions(0, 1, max_denominator=256))
@example(value=Fraction(1, 4))
@example(value=Fraction(1, 3))
@example(value=Fraction(1, 2**1075))
@example(value=Decimal("0.25"))
@example(value=Decimal("0.1"))
@pytest.mark.parametrize("field", ["weight", "probability"])
def test_fractional_weights_and_risks_require_exact_binary64(field, value):
    if field == "weight":
        _check_weight(pd.Series([value, 1000], dtype=object), value)
        return
    table = (
        _table().iloc[:1].assign(probability=pd.Series([value], dtype=object))
    )
    if value == float(value):
        shape = ExitLawShape(table, SOURCE)
        assert shape.table.probability.item() == float(value)
    else:
        with pytest.raises(ExitShapeInvalid, match="binary64"):
            ExitLawShape(table, SOURCE)


@pytest.mark.parametrize("dtype", ["float32", "Float32", "Float64", object])
def test_exact_float_weights_and_risks_keep_their_values(dtype):
    value = np.float32(0.3)
    _check_weight(pd.Series([value, 1000], dtype=dtype), float(value))
    table = (
        _table().iloc[:1].assign(probability=pd.Series([value], dtype=dtype))
    )
    assert ExitLawShape(table, SOURCE).table.probability.item() == float(value)


@pytest.mark.parametrize("field", ["weight", "probability"])
def test_overflow_has_a_named_refusal(field):
    huge = pd.Series([10**400], dtype=object)
    if field == "weight":
        with pytest.raises(ExitWeightInvalid, match="binary64"):
            _law()(_roster().iloc[:1].assign(weight=huge), _context())
    else:
        with pytest.raises(ExitShapeInvalid, match="binary64"):
            ExitLawShape(_table().iloc[:1].assign(probability=huge), SOURCE)


@pytest.mark.parametrize(
    "value", [np.timedelta64(20, "ns"), 10**400], ids=["duration", "huge"]
)
@pytest.mark.parametrize(
    "field", ["age", "entry_year", "age_hi", "years_since_entry_hi"]
)
def test_durations_and_huge_integers_have_named_refusals(field, value):
    """NumPy counts a duration as an integer and 10**400 has no float."""
    table, frame = _table(), _roster()
    source = table if field in table else frame
    column = source[field].astype(object)
    # The law reads entry years and duration bounds only for immigrants.
    column.iloc[np.flatnonzero(source["foreign_born"])[0]] = value
    if source is table:
        with pytest.raises(ExitShapeInvalid):
            ExitLawShape(table.assign(**{field: column}), SOURCE)
    else:
        with pytest.raises(ExtrapolationUndeclared, match="invalid"):
            _law()(frame.assign(**{field: column}), _context())


def test_a_duration_is_not_a_weight_or_a_risk():
    """One nanosecond would otherwise read as a certain exit."""
    cell = pd.Series([np.timedelta64(1, "ns")], dtype=object)
    with pytest.raises(ExitWeightInvalid, match="binary64"):
        _law()(_roster().iloc[:1].assign(weight=cell), _context())
    with pytest.raises(ExitShapeInvalid, match="binary64"):
        ExitLawShape(_table().iloc[:1].assign(probability=cell), SOURCE)


@settings(max_examples=4, deadline=None, derandomize=True)
@given(offset=st.integers(0, 1024))
@example(offset=0)
def test_age_bound_refuses_an_inexact_finite_integer(offset):
    table = _table().iloc[:1].assign(age_hi=2**53 + 2 * offset + 1)
    with pytest.raises(ExitShapeInvalid):
        ExitLawShape(table, SOURCE)


@settings(max_examples=4, deadline=None, derandomize=True)
@given(end=st.integers(20, 4096))
@example(end=2048)
def test_integer_ages_stay_in_their_original_band(end):
    frame = _roster().iloc[:2].assign(weight=1000.0, age=[end, 2])
    table = (
        _table().iloc[:2].assign(age_lo=[0, end + 1], age_hi=[end, end + 2])
    )
    law = replace(_law(0, 0.375), shape=ExitLawShape(table, SOURCE))
    np.testing.assert_array_equal(law(frame, _context()), [0.1875, 0.1875])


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


def test_enum_label_keeps_its_value_through_lookup_and_replacement():
    class Sex(str, Enum):
        A = "a"

    table = _table()
    table["sex"] = pd.Series([Sex.A, "a", "b", "a", "a", "b"], dtype=object)
    frame = _roster().iloc[:2].assign(weight=1000.0)
    base = _law(0, 0.375)
    shape = ExitLawShape(table, SOURCE)
    assert shape.table.sex.iloc[0] == "a"
    np.testing.assert_array_equal(
        replace(base, shape=shape)(frame, _context()), [0.125, 0.25]
    )
    extra = table.iloc[:1].assign(sex="Sex.A", probability=1.0)
    combined = pd.concat([table, extra], ignore_index=True)
    frame["sex"] = pd.Series(["Sex.A", Sex.A], dtype=object)
    for ordered in (combined, combined.iloc[::-1]):
        shape = ExitLawShape(ordered, SOURCE)
        for candidate in (shape, replace(shape)):
            np.testing.assert_array_equal(
                replace(base, shape=candidate)(frame, _context()), [0.3, 0.075]
            )
        with pytest.raises(ExitShapeInvalid, match="overlapping"):
            ExitLawShape(pd.concat([ordered, extra.assign(sex="a")]), SOURCE)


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


@settings(max_examples=8, deadline=None, derandomize=True)
@given(
    age=st.integers(1, 48),
    indices=st.lists(st.integers(-9, 9), min_size=2, max_size=2),
)
@example(age=19, indices=[9, 9])
def test_tied_age_ranks_use_canonical_rows_and_a_fresh_index(age, indices):
    def label(frame, context):
        assert frame.index.equals(pd.RangeIndex(2))
        return np.where(frame.age.rank(method="first") == 1, "red", "blue")

    frame = _roster().iloc[:2].assign(weight=1000.0, age=age)
    frame.index = indices
    law = _law(0.25, 0.5, pooled=False)
    law = replace(law, categories=replace(law.categories, category_of=label))
    np.testing.assert_array_equal(law(frame, _context()), [0.25, 0.5])
    np.testing.assert_array_equal(
        law(frame.iloc[::-1], _context()), [0.5, 0.25]
    )


@settings(max_examples=5, deadline=None, derandomize=True)
@given(overlap=st.integers(0, 19))
@example(overlap=19)
def test_frozen_law_isolates_returned_cells(overlap):
    frozen = ConventionSource("invented lock", ConventionStatus.FROZEN)
    base = _law(0.375, 0)
    law = AlignedExitLaw(
        **{
            item.name: replace(getattr(base, item.name), source=frozen)
            for item in fields(base)
        }
    )
    frame = _roster().iloc[:2].assign(weight=1000.0)
    law.require_frozen()
    np.testing.assert_array_equal(law(frame, _context()), [0.125, 0.25])
    edited = law.shape.table
    edited.loc[1, "age_lo"] = overlap
    law.require_frozen()
    np.testing.assert_array_equal(law(frame, _context()), [0.125, 0.25])
    edited.loc[[0, 1], "probability"] = [1.0, -1.0]
    law.require_frozen()
    assert_frame_equal(law.shape.table, _table())
    np.testing.assert_array_equal(law(frame, _context()), [0.125, 0.25])
