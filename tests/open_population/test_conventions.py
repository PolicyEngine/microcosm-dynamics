"""Invented conventions for the demographic phase's shared inputs (§§5.4, 8)."""

import math
from decimal import Decimal, localcontext
from types import MappingProxyType

import numpy as np
import pandas as pd
import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st

from populace_dynamics.baselines.fertility import ASFR_STREAM_TAG
from populace_dynamics.engine.entrant_schedule import build_entrant_schedule
from populace_dynamics.engine.loop import SyntheticPersonIdAllocator
from populace_dynamics.engine.rng import (
    ProjectionModule,
    ProjectionRNGRegistry,
)
from populace_dynamics.open_population.conventions import (
    BIRTH_ORDER_COLUMN,
    FOREIGN_BORN_COLUMN,
    LIVE_FERTILITY_STREAM_TAG,
    NEWBORN_SEX_STREAM_TAG,
    OUT_OF_DOMAIN_COLUMNS,
    PARITY_COLUMN,
    SECOND_PARENT_COLUMN,
    SECOND_PARENT_UNLINKED_COLUMN,
    SPOUSE_ABROAD_COLUMN,
    SPOUSE_ABROAD_YEAR_COLUMN,
    ComponentControls,
    ControlDirection,
    ControlUniverse,
    ConventionSource,
    ConventionStatus,
    ExitTimingConvention,
)
from populace_dynamics.open_population.errors import (
    ControlSourceUnavailable,
    TimingBridgeUnresolved,
    UniverseBridgeUnresolved,
)
from populace_dynamics.open_population.exits import EMIGRATION_STREAM_TAG
from populace_dynamics.open_population.streams import DirectRNGStreams

INVENTED = ConventionSource("invented fixture", ConventionStatus.INVENTED)
_AMOUNT = st.floats(min_value=0, max_value=1e6, allow_nan=False)
_PROBABILITY = st.floats(min_value=0, max_value=1, allow_nan=False)


def _controls(thousands, universe=ControlUniverse.RESIDENT_ROSTER):
    return ComponentControls(
        thousands, ControlDirection.OUTFLOW, universe, INVENTED
    )


@pytest.mark.parametrize("record", ("", "  ", 3, None))
def test_source_needs_a_named_record(record):
    with pytest.raises(ValueError, match="named source"):
        ConventionSource(record, ConventionStatus.PROPOSED)


def test_source_status_is_the_enum_and_not_its_text():
    with pytest.raises(TypeError, match="ConventionStatus"):
        ConventionSource("a record", "frozen")


@pytest.mark.parametrize(
    "status", (ConventionStatus.INVENTED, ConventionStatus.PROPOSED)
)
def test_only_a_frozen_source_passes(status):
    source = ConventionSource("a record", status)
    with pytest.raises(
        TimingBridgeUnresolved,
        match=rf"^TIMING_BRIDGE_UNRESOLVED: the bridge stays {status.value}",
    ):
        source.require_frozen(TimingBridgeUnresolved, "the bridge")
    ConventionSource("a record", ConventionStatus.FROZEN).require_frozen(
        TimingBridgeUnresolved, "the bridge"
    )


@pytest.mark.parametrize(
    "thousands",
    (
        {},
        {2030: 1.0},
        {(2030, "a", "b"): 1.0},
        {(True, "a"): 1.0},
        {(2030.0, "a"): 1.0},
        {(2030, ""): 1.0},
        {(2030, 7): 1.0},
        {(2030, "a"): -1.0},
        {(2030, "a"): math.nan},
        {(2030, "a"): math.inf},
        {(2030, "a"): True},
        {(2030, "a"): "1"},
    ),
)
def test_controls_refuse_a_malformed_table(thousands):
    with pytest.raises(ValueError):
        _controls(thousands)


@pytest.mark.parametrize(
    "bad",
    (
        {"direction": "outflow"},
        {"universe": "resident_roster"},
        {"source": "a record"},
    ),
)
def test_controls_refuse_untyped_labels(bad):
    fields = {
        "thousands": {(2030, "a"): 1.0},
        "direction": ControlDirection.OUTFLOW,
        "universe": ControlUniverse.RESIDENT_ROSTER,
        "source": INVENTED,
    }
    with pytest.raises(TypeError):
        ComponentControls(**{**fields, **bad})


def test_controls_copy_their_table():
    table = {(np.int64(2031), "b"): 2.0, (2030, "b"): 1.0}
    controls = _controls(table)
    table[(2030, "b")] = 9.0
    assert isinstance(controls.thousands, MappingProxyType)
    assert list(controls.thousands.items()) == [
        ((2030, "b"), 1.0),
        ((2031, "b"), 2.0),
    ]
    assert all(type(year) is int for year, _ in controls.thousands)


def test_a_known_zero_differs_from_a_missing_row():
    controls = _controls(
        {(2030, "a"): 0.0, (2030, "b"): 1.0, (2031, "b"): 1.0}
    )
    assert controls.for_year(2030) == {"a": 0.0, "b": 1.0}
    with pytest.raises(
        ControlSourceUnavailable,
        match=r"^CONTROL_SOURCE_UNAVAILABLE: no control for \['a'\] in 2031",
    ):
        controls.for_year(2031)
    with pytest.raises(ControlSourceUnavailable, match=r"\['a', 'b'\]"):
        controls.total(2032)


def test_controls_refuse_another_universe_by_name():
    area = _controls(
        {(2030, "a"): 1.0}, universe=ControlUniverse.SOCIAL_SECURITY_AREA
    )
    area.require_universe(ControlUniverse.SOCIAL_SECURITY_AREA)
    with pytest.raises(
        UniverseBridgeUnresolved,
        match=r"^UNIVERSE_BRIDGE_UNRESOLVED: these controls count social",
    ):
        area.require_universe(ControlUniverse.RESIDENT_ROSTER)


@settings(max_examples=60, deadline=None)
@given(
    amounts=st.dictionaries(
        st.tuples(st.integers(1940, 2100), st.sampled_from("abc")),
        _AMOUNT,
        min_size=1,
        max_size=12,
    ),
    factor=st.floats(min_value=0.25, max_value=4),
)
def test_a_complete_year_totals_its_components_and_scales(amounts, factor):
    """Any table round-trips, and scaling its rows scales each total."""
    controls = _controls(amounts)
    assert set(controls.thousands) == set(amounts)
    scaled = _controls({key: value * factor for key, value in amounts.items()})
    for year in controls.years():
        names = controls.components()
        assume(all((year, name) in amounts for name in names))
        assert controls.total(year) == math.fsum(
            amounts[(year, name)] for name in names
        )
        assert scaled.total(year) == pytest.approx(
            controls.total(year) * factor, rel=1e-12, abs=1e-12
        )


def test_a_total_rounds_the_exact_sum_once():
    """Just past a tie, the exact sum rounds up where a running total stops."""
    controls = _controls(
        {(2030, "a"): 1.0, (2030, "b"): 2.0**-53, (2030, "c"): 2.0**-120}
    )
    assert controls.total(2030) == 1.0 + 2.0**-52


@pytest.mark.parametrize("share", (-0.1, 1.1, math.nan, math.inf, True, "1"))
def test_exit_share_lies_in_the_unit_interval(share):
    with pytest.raises(ValueError):
        ExitTimingConvention(share, INVENTED)


@pytest.mark.parametrize("share", (1, np.float32(0.5), np.float64(0.25)))
def test_exit_share_reads_as_a_plain_float(share):
    convention = ExitTimingConvention(share, INVENTED)
    assert type(convention.entry_year_exit_share) is float
    assert convention.entry_year_exit_share == float(share)


def test_exit_convention_needs_a_source():
    with pytest.raises(TypeError, match="ConventionSource"):
        ExitTimingConvention(0.5, "a record")


@pytest.mark.parametrize(
    "annual", ([-0.1], [1.1], [math.nan], [math.inf]), ids=str
)
def test_entry_year_probability_refuses_an_annual_outside_the_interval(annual):
    with pytest.raises(ValueError, match="annual exit"):
        ExitTimingConvention(0.5, INVENTED).entry_year_probability(annual)


@settings(max_examples=100, deadline=None)
@given(annual=st.lists(_PROBABILITY, min_size=1, max_size=20))
def test_share_ends_give_no_risk_and_the_full_year(annual):
    """Each end returns its exact value, a certainty included."""
    probabilities = np.asarray(annual)
    none = ExitTimingConvention(0, INVENTED)
    full = ExitTimingConvention(1, INVENTED)
    assert (none.entry_year_probability(probabilities) == 0).all()
    assert (full.entry_year_probability(probabilities) == probabilities).all()


@settings(max_examples=150, deadline=None)
@given(
    low=_PROBABILITY,
    high=_PROBABILITY,
    small=_PROBABILITY,
    large=_PROBABILITY,
)
def test_entry_year_probability_stays_bounded_and_monotone(
    low, high, small, large
):
    """It never tops the annual figure, and rises with annual and share."""
    low, high = sorted((low, high))
    small, large = sorted((small, large))
    less = ExitTimingConvention(small, INVENTED)
    more = ExitTimingConvention(large, INVENTED)
    results = less.entry_year_probability(np.asarray([low, high]))
    assert ((results >= 0) & (results <= [low, high])).all()
    # One unit of rounding is all the composed exp and log functions can lose.
    assert results[0] <= results[1] + 1e-15
    assert results[1] <= more.entry_year_probability([high])[0] + 1e-15


def test_a_platform_rounding_high_cannot_lift_a_result_past_the_annual(
    monkeypatch,
):
    """The annual figure caps the result, whatever ``expm1`` rounds to."""
    exact = np.expm1
    monkeypatch.setattr(
        np, "expm1", lambda value: np.nextafter(exact(value), -np.inf)
    )
    convention = ExitTimingConvention(1 - 2.0**-53, INVENTED)
    assert convention.entry_year_probability([0.7])[0] == 0.7


@pytest.mark.parametrize("share", (2.0**-1074, 2.0**-100, 0.25, 1 - 2.0**-53))
def test_a_certain_exit_stays_certain_at_any_positive_share(share):
    convention = ExitTimingConvention(share, INVENTED)
    with np.errstate(all="raise"):
        assert convention.entry_year_probability([1.0])[0] == 1.0


def test_entry_year_probability_reads_a_constant_hazard():
    """Exposure over half a year, twice over, gives the annual risk back."""
    half = ExitTimingConvention(0.5, INVENTED)
    once = half.entry_year_probability([0.36])[0]
    assert once == pytest.approx(0.2)
    assert 1 - (1 - once) ** 2 == pytest.approx(0.36)


def _decimal_entry_year_probability(annual, share, digits=200):
    """Return ``1 - (1 - annual) ** share`` from ``digits``-digit arithmetic.

    Both floats convert to decimals exactly, so the only rounding of note is
    the final conversion back to a float, which Python rounds correctly, as
    long as ``digits`` leaves enough significant digits in both ``1 - annual``
    and ``1 - exp(hazard)``. Either subtraction can cancel.
    """
    with localcontext() as context:
        context.prec = digits
        hazard = (1 - Decimal(annual)).ln() * Decimal(share)
        return float(1 - hazard.exp())


def test_a_tiny_annual_risk_keeps_its_exact_share():
    """Half of a tiny risk rounds exactly to half, with no cancellation."""
    half = ExitTimingConvention(0.5, INVENTED)
    with np.errstate(all="raise"):
        result = half.entry_year_probability([2.0**-100])[0]
    assert result == 2.0**-101
    assert _decimal_entry_year_probability(2.0**-100, 0.5) == 2.0**-101


def test_a_tiny_share_keeps_the_hazard_formula_accurate():
    """A tiny share of an ordinary risk stays within one unit of rounding."""
    tiny = ExitTimingConvention(2.0**-100, INVENTED)
    result = tiny.entry_year_probability([0.36])[0]
    expected = _decimal_entry_year_probability(0.36, 2.0**-100)
    assert 0 < expected < 2.0**-100
    assert abs(result - expected) <= math.ulp(expected)


# The host's worst error over this grid is two units of rounding. Eight leaves
# room for another platform's ``log1p`` and ``expm1``. An approximation that
# drops the curvature for small risks, or the cancellation near one, misses by
# a million units or more.
_GRID_ULPS = 8
_GRID_ANNUAL = tuple(
    sorted(
        {2.0**-k for k in range(1, 61)}
        | {1 - 2.0**-k for k in range(1, 54)}
        | {0.01, 0.1, 0.2, 0.36, 0.75, 0.9, 0.99}
    )
)
_GRID_SHARES = tuple(
    sorted(
        {2.0**-k for k in (100, 80, 60, 40, 30, 20, 10, 5, 3, 2, 1)}
        | {1 - 2.0**-k for k in (2, 5, 10, 20, 30, 40, 53)}
        | {0.01, 0.1, 0.36, 0.75}
    )
)


@pytest.mark.parametrize("share", _GRID_SHARES, ids=float.hex)
def test_entry_year_probability_tracks_the_formula_across_a_grid(share):
    """Every invented pair on the grid stays within a few units of rounding."""
    convention = ExitTimingConvention(share, INVENTED)
    results = convention.entry_year_probability(_GRID_ANNUAL)
    misses = []
    for annual, result in zip(_GRID_ANNUAL, results, strict=True):
        expected = _decimal_entry_year_probability(annual, share)
        error = abs(float(result) - expected) / math.ulp(expected)
        # A NaN error fails ``<=``, so a NaN result counts as a miss.
        if not error <= _GRID_ULPS:
            misses.append((annual.hex(), float(result).hex(), expected.hex()))
    assert misses == []


# Each pair sits where a shortcut for one region would escape the grid and the
# checks above. Two shares lie between the grid's two nearest to one, the
# second only 3 * 2**-51 short of one. Two annual risks lie below the grid's
# smallest, one of them subnormal, and two shares below its smallest. The
# grid's small values are powers of two, which survive a cast to float32, so
# one risk and one share sit a part in 2**28 off a power of two. Resolving
# ``1 - 2**-1000``, or ``1 - exp(hazard)`` at a share of 2**-1000, takes over
# 300 digits, so the oracle uses 1,100. The last five, from review shared-r5,
# catch shortcuts in combinations the others miss: an ordinary share between
# 1/8 and 1/4, a band with no grid share; a subnormal share; a normal risk
# whose result is subnormal; a risk and a share both far below the grid's
# smallest; and a high risk with a tiny share.
@pytest.mark.parametrize(
    "annual, share",
    (
        (2.0**-30, 1 - 2.0**-48),
        (2.0**-30, 1 - 3 * 2.0**-51),
        (2.0**-1000, 0.5),
        (2.0**-1023, 0.5),
        (0.36, 2.0**-150),
        (0.5, 2.0**-1000),
        (0.36, 2.0**-70 * (1 + 2.0**-28)),
        (2.0**-30 * (1 + 2.0**-28), 0.5),
        (0.36, 0.2),
        (0.5, 2.0**-1023),
        (2.0**-1022, 0.5),
        (2.0**-100, 2.0**-150),
        (0.75, 2.0**-150),
    ),
    ids=(
        "share-near-one",
        "share-nearer-one",
        "annual-below-grid",
        "annual-subnormal",
        "share-below-grid",
        "share-far-below-grid",
        "share-off-a-power-of-two",
        "annual-off-a-power-of-two",
        "share-ordinary-band",
        "share-subnormal",
        "result-subnormal",
        "both-far-below-grid",
        "high-risk-tiny-share",
    ),
)
def test_entry_year_probability_holds_off_the_grid(annual, share):
    """Off-grid regions keep the formula's accuracy, not a shortcut's."""
    convention = ExitTimingConvention(share, INVENTED)
    result = float(convention.entry_year_probability([annual])[0])
    expected = _decimal_entry_year_probability(annual, share, digits=1100)
    assert expected > 0
    assert abs(result - expected) <= _GRID_ULPS * math.ulp(expected)


@pytest.mark.parametrize("annual", (2.0**-30, 1 - 2.0**-53), ids=float.hex)
def test_half_share_matches_the_square_root(annual):
    """At share one-half the formula is ``1 - sqrt(1 - annual)``."""
    half = ExitTimingConvention(0.5, INVENTED)
    result = half.entry_year_probability([annual])[0]
    with localcontext() as context:
        context.prec = 200
        expected = float(1 - (1 - Decimal(annual)).sqrt())
    assert abs(float(result) - expected) <= _GRID_ULPS * math.ulp(expected)


def test_shared_columns_are_distinct():
    columns = (
        PARITY_COLUMN,
        BIRTH_ORDER_COLUMN,
        SECOND_PARENT_COLUMN,
        SECOND_PARENT_UNLINKED_COLUMN,
        SPOUSE_ABROAD_COLUMN,
        SPOUSE_ABROAD_YEAR_COLUMN,
        FOREIGN_BORN_COLUMN,
        *OUT_OF_DOMAIN_COLUMNS.values(),
    )
    assert len(set(columns)) == len(columns)
    assert set(OUT_OF_DOMAIN_COLUMNS) == {
        "marital",
        "fertility",
        "disability",
        "earnings",
        "claiming",
    }


def test_foreign_born_column_is_the_one_a_schedule_carries():
    """OP4's law reads the name the sealed schedule writes on entrants."""
    donor = pd.DataFrame(
        {
            "person_id": [1, 2],
            "weight": [1.0, 3.0],
            "entry_age": [30, 40],
            "is_female": [True, False],
            "source_year": [2012, 2012],
            "peinusyr": [1, 2],
            "prcitshp": [1, 2],
            "penatvty": [1, 2],
            "foreign_born": [True, False],
        }
    )
    schedule = build_entrant_schedule(
        donor, {2030: 1.0}, allocator=SyntheticPersonIdAllocator(100)
    )
    assert schedule.frames[2030][FOREIGN_BORN_COLUMN].tolist() == [True, False]


def test_stream_tags_are_distinct():
    tags = (
        ASFR_STREAM_TAG,
        EMIGRATION_STREAM_TAG,
        NEWBORN_SEX_STREAM_TAG,
        LIVE_FERTILITY_STREAM_TAG,
    )
    assert len(set(tags)) == len(tags)


@pytest.mark.parametrize(
    "tag", (NEWBORN_SEX_STREAM_TAG, LIVE_FERTILITY_STREAM_TAG)
)
def test_both_stream_classes_serve_a_shared_tag_alike(tag):
    """The sealed registry and OP1's direct class draw the same numbers."""
    registry = ProjectionRNGRegistry(0, 3)
    direct = DirectRNGStreams(0, 3)
    for ordinal in (0, 7):
        expected = registry.tagged_child_generator(
            2, ProjectionModule.FERTILITY, tag, ordinal
        ).random(3)
        actual = direct.tagged_child_generator(
            2, ProjectionModule.FERTILITY, tag, ordinal
        ).random(3)
        assert (expected == actual).all()
