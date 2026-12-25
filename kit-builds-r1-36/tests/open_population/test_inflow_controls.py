"""Check OP3 controls and design §7 invariants on invented data only."""

from __future__ import annotations

import hashlib
import inspect
import json
import math
import sys
from collections import UserDict
from dataclasses import FrozenInstanceError
from fractions import Fraction
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st
from pandas.testing import assert_frame_equal

from populace_dynamics.engine.accounting import PopulationEventKind
from populace_dynamics.engine.entrant_schedule import (
    _OWNED_COLUMNS,
    ENTRY_KIND_IMMIGRANT,
    build_entrant_schedule,
)
from populace_dynamics.engine.loop import (
    SCHEDULED_ENTRIES_KEY,
    PeriodModules,
    SyntheticPersonIdAllocator,
)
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
    IdOrStreamCollision,
    TimingBridgeUnresolved,
    UniverseBridgeUnresolved,
)
from populace_dynamics.open_population.exits import no_marital_transitions
from populace_dynamics.open_population.gates import GateRunRequest, run_gate
from populace_dynamics.open_population.inflow_controls import (
    VA2_ALTERNATIVES,
    VA2_INFLOW_COMPONENTS,
    InvalidInflowDonor,
    InvalidInflowSchedule,
    TimingBridge,
    UniverseBridge,
    VA2Table,
    inflow_schedule_builder,
    read_va2,
)
from populace_dynamics.open_population.schedule import ScheduleIntegerLoss

YEAR = 3210
BIG = 2**53 + 1
TINY = float.fromhex("0x1p-1074")
NORMAL = sys.float_info.min
HUGE = sys.float_info.max
# This value rounds to one but lies above it.
ABOVE_ONE = 1 + Fraction(1, 2**60)
CODES = ("peinusyr", "prcitshp", "penatvty")
LPR, OTHER = "lpr", "temporary_or_unlawfully_present"
AREA = ControlUniverse.SOCIAL_SECURITY_AREA
ROSTER = ControlUniverse.RESIDENT_ROSTER
IN = ControlDirection.INFLOW
OUT = ControlDirection.OUTFLOW
INVENTED, PROPOSED, FROZEN = (
    ConventionStatus.INVENTED,
    ConventionStatus.PROPOSED,
    ConventionStatus.FROZEN,
)
SOURCE = ConventionSource("invented table", INVENTED)
HEADER = (
    "year,alternative,lpr_inflow,lpr_outflow,lpr_adjustments,lpr_net,"
    "other_inflow,other_outflow,other_adjustments,other_net,total_net"
)
ROW = "3210,history,2.5,3,-5,-6,7,8,-9,-10,-11"
INVALID = [
    True,
    np.bool_(False),
    "0",
    None,
    pd.NA,
    np.nan,
    np.inf,
    -np.inf,
    10**400,
]


def _digest(content):
    return hashlib.sha256(content).hexdigest()


def _read(tmp_path, content, **overrides):
    path = tmp_path / "invented.csv"
    path.write_bytes(content)
    kwargs = dict(
        alternative="history", expected_sha256=_digest(content), source=SOURCE
    )
    return read_va2(path, **(kwargs | overrides))


@pytest.mark.parametrize(
    "header,row",
    [
        (HEADER, ROW),
        (
            "year,alternative,other_outflow,other_inflow,total_net,other_net,"
            "lpr_outflow,lpr_inflow,lpr_net,lpr_adjustments,other_adjustments",
            "3210,history,8,7,-11,-10,3,2.5,-6,-5,-9",
        ),
    ],
)
def test_reader_pins_once_and_keeps_reporting_columns(
    tmp_path, monkeypatch, header, row
):
    """Round-trip independent columns without assuming a net identity."""
    content = (
        f"{header}\r\n{row}\r\n{row.replace('3210', '3211')}\r\n".encode()
    )
    original = Path.read_bytes
    calls = []

    def read(path):
        calls.append(path)
        return original(path)

    monkeypatch.setattr(Path, "read_bytes", read)
    table = _read(tmp_path, content)
    assert calls == [tmp_path / "invented.csv"]
    assert table.sha256 == _digest(content)
    assert table.alternative == "history"
    assert table.source == SOURCE
    assert tuple(table.rows) == (YEAR, YEAR + 1)
    assert dict(table.rows[YEAR]) == dict(
        zip(
            HEADER.split(",")[2:],
            [2.5, 3, -5, -6, 7, 8, -9, -10, -11],
            strict=True,
        )
    )
    assert table.rows[YEAR + 1] == table.rows[YEAR]
    with pytest.raises(TypeError):
        table.rows[YEAR]["other_inflow"] = 100
    with pytest.raises(TypeError):
        table.rows[YEAR] = {}
    with pytest.raises(FrozenInstanceError):
        table.alternative = "high_cost"
    with pytest.raises(
        ControlSourceUnavailable, match="CONTROL_SOURCE_UNAVAILABLE"
    ):
        table.outflow().for_year(YEAR + 2)


def test_hash_precedes_decoding_and_parsing(tmp_path):
    with pytest.raises(ControlSourceUnavailable, match="SHA-256"):
        _read(tmp_path, b"\xff", expected_sha256=_digest(b""))
    with pytest.raises(ControlSourceUnavailable):
        read_va2(
            tmp_path / "absent",
            alternative="history",
            expected_sha256="",
            source=SOURCE,
        )


@pytest.mark.parametrize(
    "alternative", ["history", "intermediate", "low_cost", "high_cost"]
)
def test_selects_only_requested_rows_and_keeps_integer_years(
    tmp_path, alternative
):
    labels = ("history", "intermediate", "low_cost", "high_cost")
    assert VA2_ALTERNATIVES == labels
    assert VA2_INFLOW_COMPONENTS == (LPR, OTHER)
    rows = [
        f"{BIG},{label},{i},3,4,5,6,7,8,9,10" for i, label in enumerate(labels)
    ]
    content = "\n".join([HEADER, *rows]).encode()
    table = _read(tmp_path, content, alternative=alternative)
    assert table.inflow().years() == (BIG,)
    assert table.inflow().for_year(BIG) == {
        LPR: labels.index(alternative),
        OTHER: 6,
    }
    assert table.outflow().for_year(BIG) == {LPR: 3, OTHER: 7}


@settings(max_examples=20, deadline=None, derandomize=True)
@given(
    flows=st.lists(st.integers(0, 500), min_size=4, max_size=4),
    reports=st.lists(st.integers(-300, 300), min_size=5, max_size=5),
    order=st.permutations(range(11)),
)
def test_only_the_requested_flow_columns_size_each_component(
    flows, reports, order
):
    def reorder(fields):
        return ",".join(str(fields[i]) for i in order)

    a, b, c, d = flows
    amounts = [a, b, *reports[:2], c, d, *reports[2:]]
    header = reorder(HEADER.split(","))
    row = reorder([YEAR, "history", *amounts])
    content = f"{header}\n{row}".encode()
    table = VA2Table(content, "history", _digest(content), SOURCE)
    assert list(table.rows[YEAR].values()) == amounts
    assert table.inflow() == ComponentControls(
        {(YEAR, LPR): a, (YEAR, OTHER): c}, IN, AREA, SOURCE
    )
    assert table.outflow() == ComponentControls(
        {(YEAR, LPR): b, (YEAR, OTHER): d}, OUT, AREA, SOURCE
    )


@pytest.mark.parametrize(
    "content",
    [
        b"\xff",
        b"",
        HEADER.encode(),
        f"{HEADER}\n{ROW},5".encode(),
        f"{HEADER}\n{ROW.rsplit(',', 1)[0]}".encode(),
        f"{HEADER}\n{ROW}\n{ROW}".encode(),
        f"{HEADER}\n{ROW}\n{ROW.replace('history', 'future')}".encode(),
        f"{HEADER}\n{ROW}\n{ROW.replace('history', 'low_cost').replace('2.5', '-1')}".encode(),
        f"{HEADER.replace('lpr_net,', '')}\n{ROW}".encode(),
        f"{HEADER.replace('total_net', 'lpr_net')}\n{ROW}".encode(),
        f"{HEADER},extra\n{ROW},0".encode(),
        f'{HEADER}\n"unterminated'.encode(),
    ],
)
def test_malformed_transcription_refuses_even_in_unselected_rows(
    tmp_path, content
):
    with pytest.raises(ControlSourceUnavailable):
        _read(tmp_path, content)


@pytest.mark.parametrize("row", [ROW.rsplit(",", 1)[0], ROW + ",0"])
def test_reader_names_ragged_rows_even_in_another_alternative(tmp_path, row):
    other = row.replace("history", "low_cost")
    with pytest.raises(
        ControlSourceUnavailable, match="wrong V.A2 row length"
    ):
        _read(tmp_path, f"{HEADER}\n{ROW}\n{other}".encode())


@pytest.mark.parametrize(
    "column, value",
    [
        ("year", "3210.0"),
        ("year", "True"),
        ("year", ""),
        ("year", str(2**63)),
        ("lpr_net", "NaN"),
        ("other_net", "-inf"),
        ("total_net", "1e500"),
        ("lpr_adjustments", "True"),
        ("other_adjustments", ""),
        ("lpr_inflow", "-1"),
        ("lpr_outflow", "-2"),
        ("other_inflow", "-3"),
        ("other_outflow", "-4"),
        ("other_inflow", "1e-500"),
        ("lpr_outflow", "1_2"),
    ],
)
def test_reader_rejects_bad_cells(tmp_path, column, value):
    fields = ROW.split(",")
    fields[HEADER.split(",").index(column)] = value
    with pytest.raises(ControlSourceUnavailable):
        _read(tmp_path, (HEADER + "\n" + ",".join(fields)).encode())


@pytest.mark.parametrize(
    "override",
    [
        {"alternative": "typo"},
        {"alternative": "high_cost"},
        {"alternative": pd.NA},
        {"source": None},
        {"expected_sha256": None},
    ],
)
def test_reader_requires_known_available_alternative_pin_and_source(
    tmp_path, override
):
    with pytest.raises(ControlSourceUnavailable):
        _read(tmp_path, f"{HEADER}\n{ROW}".encode(), **override)


@settings(max_examples=24, deadline=None, derandomize=True)
@given(
    amounts=st.lists(st.integers(0, 100), min_size=4, max_size=4),
    factors=st.lists(st.integers(0, 50), min_size=4, max_size=4),
    direction=st.sampled_from((IN, OUT)),
)
def test_universe_multiplies_by_year_and_component_without_changing_direction(
    amounts, factors, direction
):
    keys = [(year, name) for year in (BIG, BIG + 1) for name in (LPR, OTHER)]
    controls = ComponentControls(
        dict(zip(keys, amounts, strict=True)), direction, AREA, SOURCE
    )
    given_factors = {
        key: factor / 8 for key, factor in zip(keys, factors, strict=True)
    }
    bridge = UniverseBridge(given_factors, SOURCE)
    given_factors.clear()
    result = bridge.apply(controls)
    assert result.direction is direction
    assert result.universe is ROSTER
    assert result.thousands == {
        key: amount * factor / 8
        for key, amount, factor in zip(keys, amounts, factors, strict=True)
    }
    assert controls.universe is AREA
    with pytest.raises(TypeError):
        bridge.factors[keys[0]] = 10
    with pytest.raises(UniverseBridgeUnresolved):
        bridge.apply(result)


@pytest.mark.parametrize("left", [INVENTED, PROPOSED, FROZEN])
@pytest.mark.parametrize("right", [INVENTED, PROPOSED, FROZEN])
def test_universe_names_both_records_and_preserves_weaker_status(left, right):
    key = (YEAR, LPR)
    source = ConventionSource("area record", left)
    controls = ComponentControls({key: 4}, OUT, AREA, source)
    bridge = UniverseBridge(
        {key: 0.25}, ConventionSource("factor record", right)
    )
    result = bridge.apply(controls)
    assert "area record" in result.source.record
    assert "factor record" in result.source.record
    expected = next(
        s for s in (INVENTED, PROPOSED, FROZEN) if s in (left, right)
    )
    assert result.source.status is expected
    if right is FROZEN:
        bridge.require_frozen()
    else:
        with pytest.raises(
            UniverseBridgeUnresolved, match="UNIVERSE_BRIDGE_UNRESOLVED"
        ):
            bridge.require_frozen()


class _Repeated(UserDict):
    """Expose duplicate items before conversion to a dictionary."""

    def items(self):
        return list(super().items()) * 2


@pytest.mark.parametrize(
    "factors",
    [
        None,
        [],
        {"bad": 1},
        {(YEAR,): 1},
        {(True, LPR): 1},
        {(1.0, LPR): 1},
        {(YEAR, ""): 1},
        {(YEAR, 4): 1},
        _Repeated({(YEAR, LPR): 1}),
        *({(YEAR, LPR): item} for item in [*INVALID, -1]),
    ],
)
def test_universe_rejects_invalid_factor_mapping(factors):
    with pytest.raises(UniverseBridgeUnresolved):
        UniverseBridge(factors, SOURCE)


def test_universe_requires_source_and_every_factor_including_known_zero():
    key = (YEAR, LPR)
    with pytest.raises(UniverseBridgeUnresolved):
        UniverseBridge({key: 1}, None)
    bridge = UniverseBridge({key: 1}, SOURCE)
    controls = ComponentControls({key: 3, (YEAR, OTHER): 0}, IN, AREA, SOURCE)
    with pytest.raises(UniverseBridgeUnresolved, match="no universe factor"):
        bridge.apply(controls)
    with pytest.raises(ControlSourceUnavailable):
        bridge.apply(None)


@pytest.mark.parametrize(
    "amount,factor", [(HUGE, 2), (NORMAL, 0.25), (NORMAL, NORMAL)]
)
def test_universe_refuses_overflow_or_loss_of_positive_control(amount, factor):
    key = (YEAR, LPR)
    controls = ComponentControls({key: amount}, IN, AREA, SOURCE)
    with pytest.raises(UniverseBridgeUnresolved):
        UniverseBridge({key: factor}, SOURCE).apply(controls)
    assert (
        UniverseBridge({key: 1}, SOURCE).apply(controls).thousands[key]
        == amount
    )
    assert UniverseBridge({key: 0}, SOURCE).apply(controls).thousands[key] == 0


@settings(max_examples=6, deadline=None, derandomize=True)
@given(tiny=st.floats(TINY, math.nextafter(NORMAL, 0)))
@example(tiny=TINY)
@example(tiny=math.nextafter(NORMAL, 0))
def test_subnormal_inputs_refuse_even_if_scaling_would_hide_them(tiny):
    key = (YEAR, LPR)
    for index in (2, 3, 6, 7):
        fields = ROW.split(",")
        fields[index] = str(tiny)
        content = (HEADER + "\n" + ",".join(fields)).encode()
        with pytest.raises(
            ControlSourceUnavailable, match=HEADER.split(",")[index]
        ):
            VA2Table(content, "history", _digest(content), SOURCE)
    with pytest.raises(UniverseBridgeUnresolved, match="factor"):
        UniverseBridge({key: tiny}, SOURCE)
    area = ComponentControls({key: tiny}, OUT, AREA, SOURCE)
    with pytest.raises(ControlSourceUnavailable, match="control"):
        UniverseBridge({key: HUGE}, SOURCE).apply(area)
    for function in (_size, _builder):
        with pytest.raises(ControlSourceUnavailable, match="control"):
            function(_donor(), _controls(tiny, 1), _bridge())
        with pytest.raises(InvalidInflowDonor, match="weight"):
            function(_donor([(tiny, 0, 0)]), _controls(), _bridge())


@settings(max_examples=6, deadline=None, derandomize=True)
@given(weights=st.permutations([NORMAL / 2, NORMAL, 0]))
@example(weights=[NORMAL / 2, NORMAL, 0])
def test_a_normal_maximum_cannot_hide_a_subnormal_donor_weight(weights):
    donor = _donor([(w, 0, 0) for w in weights])
    with pytest.raises(InvalidInflowDonor, match="donor weight"):
        _builder(donor, _controls(0.0001), _bridge(share=1))


def test_exact_normal_boundary_and_zero_are_valid_amounts():
    content = (HEADER + "\n" + ROW.replace("2.5", str(NORMAL))).encode()
    assert (
        VA2Table(content, "history", _digest(content), SOURCE)
        .inflow()
        .for_year(YEAR)[LPR]
        == NORMAL
    )
    key = (YEAR, LPR)
    controls = ComponentControls({key: 1}, IN, AREA, SOURCE)
    resident = UniverseBridge({key: NORMAL}, SOURCE).apply(controls)
    donor = _donor([(NORMAL, 1e-310, 0), (0, 1, 0)])
    assert _frame(donor, resident, _bridge()).weight.tolist() == [
        1000 * NORMAL
    ]
    # Both the smallest share and its survival term hit the bound.
    donor = _donor([(NORMAL, 0, 0), (1, 1, 0)])
    assert _size(donor, _controls(NORMAL), _bridge()) == 1


def _donor(rows=((1, 0.25, 0.5), (2, 0.5, 0.125), (0, 1, 1))):
    """Fill engine/entrant_schedule.py:111–115 with invented donor codes."""
    weights, deaths, exits = zip(*rows, strict=True)
    codes = {
        name.removeprefix("donor_"): 17
        for name in _OWNED_COLUMNS
        if name.startswith("donor_")
    }
    n = len(rows)
    return pd.DataFrame(
        {
            **codes,
            "person_id": np.arange(BIG, BIG + n, dtype=np.uint64),
            "weight": weights,
            "entry_age": np.arange(8, 8 + n),
            "is_female": [i % 2 == 0 for i in range(n)],
            "source_year": BIG,
            "foreign_born": True,
            "invented_death": deaths,
            "invented_exit": exits,
        },
        index=np.arange(10, 10 + n),
    )


def _controls(amount=1.0, other=0.0, **kwargs):
    return ComponentControls(
        {(YEAR, LPR): amount, (YEAR, OTHER): other},
        **(dict(direction=IN, universe=ROSTER, source=SOURCE) | kwargs),
    )


def _bridge(x=0.0, y=1.0, share=0.5):
    return TimingBridge(
        {LPR: x, OTHER: y}, ExitTimingConvention(share, SOURCE), SOURCE
    )


def _mortality(donor, year):
    return donor["invented_death"]


def _exit(donor, year):
    return donor["invented_exit"].to_numpy()


def _size(donor, controls, bridge, **overrides):
    kwargs = dict(
        year=YEAR,
        mortality_probability=_mortality,
        annual_exit_probability=_exit,
    )
    return bridge.schedule_thousands(donor, controls, **(kwargs | overrides))


def _builder(donor, controls, bridge, **overrides):
    kwargs = dict(
        years=[YEAR],
        bridge=bridge,
        mortality_probability=_mortality,
        annual_exit_probability=_exit,
        control_provenance={"table": "invented"},
        donor_provenance={"pool": "invented"},
        production=False,
        entry_age_as_of="december_31_before_arrival",
        net_migration_open="accepted_for_a_test",
    )
    return inflow_schedule_builder(donor, controls, **(kwargs | overrides))


def _frame(donor, controls, bridge):
    return _builder(donor, controls, bridge)(
        SyntheticPersonIdAllocator(10)
    ).frames[YEAR]


@st.composite
def _pools(draw):
    """Vary risks independently and guarantee one positive surviving donor."""
    rows = draw(
        st.lists(
            st.tuples(
                st.integers(0, 50), st.integers(0, 16), st.integers(0, 16)
            ),
            max_size=6,
        )
    )
    rows.append(
        (
            draw(st.integers(1, 50)),
            draw(st.integers(1, 15)),
            draw(st.integers(0, 15)),
        )
    )
    return _donor([(w, q / 16, p / 16) for w, q, p in rows])


_AMOUNTS = st.integers(1, 500).map(lambda x: x / 32)
_SHARES = st.integers(0, 16).map(lambda x: x / 16)


def _survival_by_id(donor, share):
    """Use the hazard identity independently of the production conversion."""
    return {
        row.person_id: (1 - row.invented_death)
        * (1 - row.invented_exit) ** share
        for row in donor.itertuples()
    }


def _year_end(frame, donor, share):
    survival = _survival_by_id(donor, share)
    return (
        math.fsum(
            row.weight * survival[row.donor_person_id]
            for row in frame.itertuples()
        )
        / 1000
    )


@settings(max_examples=20, deadline=None, derandomize=True)
@given(donor=_pools(), amount=_AMOUNTS, share=_SHARES)
def test_stayer_control_survives_exactly_once(donor, amount, share):
    """Design §7 requires expected surviving thousands to equal the control."""
    controls = _controls(0, amount)
    frame = _frame(donor, controls, _bridge(1, 0, share))
    assert _year_end(frame, donor, share) == pytest.approx(amount, rel=2e-13)


@settings(max_examples=32, deadline=None, derandomize=True)
@given(
    largest=st.floats(NORMAL, HUGE),
    gap=st.integers(0, 900),
    risks=st.lists(st.integers(0, 15), min_size=4, max_size=4),
    share=_SHARES,
)
@example(largest=NORMAL, gap=0, risks=[15, 15, 0, 15], share=1)
@example(largest=HUGE, gap=900, risks=[15, 15, 15, 0], share=0.5)
def test_normal_stayer_weights_match_the_control_in_exact_arithmetic(
    largest, gap, risks, share
):
    """Check design §7 at open_population.md:449 using the applied risks."""
    # Keep the sum finite and leave room for two survival factors and
    # scaling even when the largest donor hits a binary64 endpoint.
    if largest > HUGE / 2:
        gap = max(gap, 55)
    smaller = max(NORMAL, math.ldexp(largest, -gap))
    q, p, r, s = [value / 16 for value in risks]
    donor = _donor([(largest, q, p), (smaller, r, s)])
    bridge = _bridge(0, 0, share)
    controls = _controls(2.0**-19, 2.0**-19)
    frame = _frame(donor, controls, bridge)
    exits = bridge.timing.entry_year_probability(_exit(donor, YEAR))
    expected = sum(
        Fraction(w) * (1 - Fraction(death)) * (1 - Fraction(float(exit_risk)))
        for w, death, exit_risk in zip(
            frame.weight, donor.invented_death, exits, strict=True
        )
    )
    target = 1000 * Fraction(controls.total(YEAR))
    assert abs(expected - target) * 10**12 <= target


def test_exit_risks_apply_to_the_corresponding_donors():
    donor = _donor([(1, 0.5, 0), (3, 0, 0.5), (0, 1, 0)])
    assert _size(donor, _controls(), _bridge(share=1)) == 2


@settings(max_examples=20, deadline=None, derandomize=True)
@given(donor=_pools(), amount=_AMOUNTS, share=_SHARES)
def test_raw_positive_stayer_control_undercounts_below_unit_survival(
    donor, amount, share
):
    """Use a positive control and a pool with mean survival below one."""
    raw = build_entrant_schedule(
        donor, {YEAR: amount}, allocator=SyntheticPersonIdAllocator(10)
    )
    observed = _year_end(raw.frames[YEAR], donor, share)
    assert observed < amount
    assert observed != pytest.approx(amount, rel=2e-13)


@settings(max_examples=20, deadline=None, derandomize=True)
@given(
    donor=_pools(), a=_AMOUNTS, b=_AMOUNTS, x=_SHARES, y=_SHARES, share=_SHARES
)
def test_mixed_exposure_uses_weighted_joint_survival(donor, a, b, x, y, share):
    survival = _survival_by_id(donor, share)
    mean = math.fsum(
        r.weight * survival[r.person_id] for r in donor.itertuples()
    ) / sum(donor["weight"])
    controls = _controls(a, b)
    bridge = _bridge(x, y, share)
    frame = _frame(donor, controls, bridge)
    expected = a * mean**x + b * mean**y
    assert _year_end(frame, donor, share) == pytest.approx(expected, rel=2e-13)
    assert _size(donor, controls, bridge) == pytest.approx(
        expected / mean, rel=2e-13
    )


@settings(max_examples=16, deadline=None, derandomize=True)
@given(
    donor=_pools(), a=_AMOUNTS, b=_AMOUNTS, x=_SHARES, y=_SHARES, share=_SHARES
)
def test_schedule_is_nonincreasing_in_exposure_and_raw_at_full_exposure(
    donor, a, b, x, y, share
):
    """Positive controls and mean survival below one give a strict drop here."""
    controls = _controls(a, b)
    assert _size(donor, controls, _bridge(1, 1, share)) == controls.total(YEAR)
    lower, upper = sorted((x, y))
    high = _size(donor, controls, _bridge(lower, 1, share))
    low = _size(donor, controls, _bridge(upper, 1, share))
    assert high >= low >= a + b
    if lower < upper:
        assert high > low


@settings(max_examples=6, deadline=None, derandomize=True)
@given(x=_SHARES)
@example(x=0)
@example(x=0.25)
@example(x=1)
def test_unit_survival_keeps_the_raw_control_at_every_exposure(x):
    donor = _donor([(1, 0, 0)])
    frame = _frame(donor, _controls(), _bridge(x))
    assert frame.weight.tolist() == [1000]
    assert _year_end(frame, donor, 0.5) == 1


@settings(max_examples=12, deadline=None, derandomize=True)
@given(donor=_pools(), amount=_AMOUNTS, x=_SHARES)
def test_zero_exit_share_removes_even_certain_annual_exits(donor, amount, x):
    bridge = _bridge(x, 1, 0)
    controls = _controls(amount)
    assert _size(donor.assign(invented_exit=1), controls, bridge) == _size(
        donor.assign(invented_exit=0), controls, bridge
    )


def test_timing_calls_the_shared_method_with_annual_probabilities(monkeypatch):
    calls = []

    def conversion(self, annual):
        calls.append((self, annual.tolist()))
        return np.full(len(annual), 0.75)

    monkeypatch.setattr(
        ExitTimingConvention, "entry_year_probability", conversion
    )
    bridge = _bridge()
    donor = _donor().assign(invented_death=0)
    assert _size(donor, _controls(2), bridge) == 8
    assert calls == [(bridge.timing, [0.5, 0.125, 1])]


@settings(max_examples=15, deadline=None, derandomize=True)
@given(donor=_pools(), a=_AMOUNTS, b=_AMOUNTS, factor=_AMOUNTS, share=_SHARES)
def test_scaling_preserves_every_donor_share_and_scales_every_weight(
    donor, a, b, factor, share
):
    bridge = _bridge(0, 0.5, share)
    base = _frame(donor, _controls(a, b), bridge)
    scaled = _frame(donor, _controls(a * factor, b * factor), bridge)
    positive = donor.loc[donor.weight > 0]
    assert base.donor_person_id.tolist() == positive.person_id.tolist()
    assert scaled.donor_person_id.tolist() == base.donor_person_id.tolist()
    np.testing.assert_allclose(
        base.weight / base.weight.sum(),
        positive.weight / positive.weight.sum(),
        rtol=2e-14,
    )
    np.testing.assert_allclose(scaled.weight, base.weight * factor, rtol=2e-14)


@settings(max_examples=12, deadline=None, derandomize=True)
@given(donor=_pools(), amount=_AMOUNTS)
def test_zero_control_omits_frame_and_leaves_all_ids_for_next_year(
    donor, amount
):
    controls = ComponentControls(
        {(YEAR - 1, LPR): 0, (YEAR, LPR): amount}, IN, ROSTER, SOURCE
    )
    allocator = SyntheticPersonIdAllocator(BIG)
    build = _builder(donor, controls, _bridge(), years=[YEAR, YEAR - 1])
    schedule = build(allocator)
    assert list(schedule.frames) == [YEAR]
    assert schedule.alignment[YEAR - 1]["n_rows"] == 0
    assert schedule.provenance["zero_inflow_years"] == [YEAR - 1]
    count = int((donor.weight > 0).sum())
    assert schedule.frames[YEAR].person_id.tolist() == list(
        range(BIG, BIG + count)
    )
    assert allocator.next_id == BIG + count


@settings(max_examples=12, deadline=None, derandomize=True)
@given(donor=_pools(), amount=_AMOUNTS, share=_SHARES, data=st.data())
def test_order_determines_ids_but_permutation_preserves_composition(
    donor, amount, share, data
):
    controls = _controls(amount, 2)
    bridge = _bridge(0.5, 0, share)
    first = _frame(donor, controls, bridge)
    assert_frame_equal(
        first, _frame(donor, controls, bridge), check_exact=True
    )
    shuffled = donor.iloc[data.draw(st.permutations(range(len(donor))))].copy()
    second = _frame(shuffled, controls, bridge)
    assert (
        second.donor_person_id.tolist()
        == shuffled.loc[shuffled.weight > 0, "person_id"].tolist()
    )
    assert_frame_equal(
        first.drop(columns="person_id")
        .sort_values("donor_person_id")
        .reset_index(drop=True),
        second.drop(columns="person_id")
        .sort_values("donor_person_id")
        .reset_index(drop=True),
        rtol=2e-14,
        atol=0,
    )


@pytest.mark.parametrize(
    "constructor, names",
    [
        (read_va2, ("alternative", "expected_sha256", "source")),
        (UniverseBridge, ("factors", "source")),
        (TimingBridge, ("arrival_exposure", "timing", "source")),
        (
            TimingBridge.schedule_thousands,
            ("mortality_probability", "annual_exit_probability"),
        ),
        (
            inflow_schedule_builder,
            (
                "production",
                "bridge",
                "mortality_probability",
                "annual_exit_probability",
            ),
        ),
    ],
)
def test_conventions_have_no_defaults(constructor, names):
    parameters = inspect.signature(constructor).parameters
    for name in names:
        assert parameters[name].default is inspect.Parameter.empty


@pytest.mark.parametrize(
    "values",
    [
        None,
        [],
        {"": 0},
        {False: 0},
        _Repeated({LPR: 1}),
        *({LPR: item} for item in [*INVALID, -TINY, 1.001, ABOVE_ONE]),
    ],
)
def test_timing_rejects_invalid_exposures(values):
    with pytest.raises(TimingBridgeUnresolved):
        TimingBridge(values, _bridge().timing, SOURCE)


def test_timing_needs_a_source_exit_convention_and_each_component():
    for timing, source in [(None, SOURCE), (_bridge().timing, None)]:
        with pytest.raises(TimingBridgeUnresolved):
            TimingBridge({LPR: 0}, timing, source)
    exposures = {LPR: 1}
    bridge = TimingBridge(exposures, _bridge().timing, SOURCE)
    exposures[OTHER] = 1
    with pytest.raises(TypeError):
        bridge.arrival_exposure[LPR] = 0
    with pytest.raises(TimingBridgeUnresolved, match="missing exposure"):
        _size(_donor(), _controls(1, 0), bridge)
    with pytest.raises(
        TimingBridgeUnresolved, match="TIMING_BRIDGE_UNRESOLVED"
    ):
        _builder(_donor(), _controls(), None)


@pytest.mark.parametrize(
    "name", ["mortality_probability", "annual_exit_probability"]
)
@pytest.mark.parametrize(
    "value",
    [
        None,
        0.5,
        [0],
        [0, 0],
        [0, 0, 0, 0],
        np.array(0),
        np.zeros((3, 1)),
        range(2**80),
        pd.DataFrame({"p": [0, 0, 0]}),
        {0: 0, 1: 0, 2: 0},
        {0.0: 0, 0.5: 0, 1.0: 0},
        {0.0, 0.5, 1.0},
        "000",
        b"000",
        np.ma.array([0, 0, 0], mask=[False, False, True]),
        *(
            [0, 0.5, item]
            for item in [*INVALID, -TINY, 1.001, ABOVE_ONE, 1j, [0]]
        ),
    ],
)
def test_probabilities_require_one_real_unit_value_per_donor(name, value):
    # Even full arrival exposure and no entry-year exits require valid inputs.
    with pytest.raises(TimingBridgeUnresolved):
        _size(
            _donor(), _controls(), _bridge(1, 1, 0), **{name: lambda *_: value}
        )


def test_series_risks_follow_donor_order_regardless_of_index():
    donor = _donor().assign(invented_exit=0)
    risks = pd.Series([0, 1, 1], index=[2, 1, 0])
    assert (
        _size(
            donor,
            _controls(),
            _bridge(),
            mortality_probability=lambda *_: risks,
        )
        == 3
    )


@pytest.mark.parametrize(
    "name", ["mortality_probability", "annual_exit_probability"]
)
@pytest.mark.parametrize(
    "callback", [None, 0, lambda: [0], lambda frame, year: frame["absent"]]
)
def test_probability_callbacks_are_required_and_fail_by_name(name, callback):
    with pytest.raises(TimingBridgeUnresolved):
        _builder(_donor(), _controls(), _bridge(), **{name: callback})


@pytest.mark.parametrize("column", ["invented_death", "invented_exit"])
def test_zero_survival_only_supports_full_exposure(column):
    donor = _donor().assign(**{column: 1.0})
    assert _size(donor, _controls(1, 2), _bridge(1, 1, 1)) == 3
    with pytest.raises(TimingBridgeUnresolved, match="zero survival"):
        _size(donor, _controls(1, 0), _bridge(1, 0.75, 1))


def test_zero_risks_do_not_magnify_roundoff_in_donor_proportions():
    donor = _donor([(1, 0, 0), (6, 0, 0), (15, 0, 0), (0, 1, 1)])
    assert _size(donor, _controls(HUGE), _bridge()) == HUGE


def test_a_rounded_total_weight_cannot_lift_survival_above_one():
    weights = np.array([2.0**53, 1.0, 1.0, 1.0])
    assert math.fsum(weights / weights.sum()) > 1
    donor = _donor([(2**53, TINY, 0), (1, 0, 0), (1, 0, 0), (1, 0, 0)])
    assert _size(donor, _controls(HUGE), _bridge()) == HUGE


def test_ordinary_survival_uses_the_sealed_donor_proportions():
    donor = _donor([(1, 0.5, 0), (2, 0, 0)])
    schedule = _builder(donor, _controls(), _bridge())(
        SyntheticPersonIdAllocator(1)
    )
    record = schedule.provenance["timing_bridge"]
    expected = math.fsum([1 / 6, 2 / 3])
    assert expected != 5 / 6
    assert record["mean_entry_year_survival"][YEAR] == expected


@pytest.mark.parametrize(
    "rows",
    [
        [(NORMAL, 0, 0)] * 3 + [(1.5 * 2**52, 1, 0)],
        [(3 * NORMAL, 0.5, 0), (2.0**52, 1, 0)],
    ],
)
def test_stayer_examples_refuse_subnormal_shares(rows):
    with pytest.raises(TimingBridgeUnresolved, match="share"):
        _builder(_donor(rows), _controls(1e-20), _bridge(0, 0))


@settings(max_examples=6, deadline=None, derandomize=True)
@given(x=_SHARES)
@example(x=0)
@example(x=1)
def test_small_shares_and_terms_refuse_even_at_full_exposure(x):
    bridge = _bridge(x, 1, 1)
    for large in (2, HUGE):
        pool = _donor([(NORMAL, 0, 0), (large, 0, 0)])
        with pytest.raises(TimingBridgeUnresolved, match="share"):
            _size(pool, _controls(), bridge)
    almost = math.nextafter(1.0, 0)
    for death, exit_risk in [(0.5, 0), (0, 0.5), (almost, almost)]:
        pool = _donor([(NORMAL, death, exit_risk), (1, 0, 0)])
        with pytest.raises(TimingBridgeUnresolved, match="term"):
            _size(pool, _controls(), bridge)
    extinct = _donor([(NORMAL, almost, 1), (1, 0, 0)])
    assert _size(extinct, _controls(), bridge) == 1


@settings(max_examples=4, deadline=None, derandomize=True)
@given(order=st.permutations(range(4)))
@example(order=[0, 1, 2, 3])
def test_survival_uses_the_smallest_normal_share_without_rescaling(order):
    """Keep the donor proportions from engine/entrant_schedule.py:253–255."""
    # In the original order the shares sum to just over one. Dividing by
    # that sum again would push the first share below NORMAL.
    donor = _donor([(28 * NORMAL, 0, 0), (9, 0.5, 0), (18, 0, 0), (1, 0, 0)])
    expected = [
        2.6511518314128356e-308,
        0.3829787234042553,
        0.7659574468085106,
        0.0425531914893617,
    ]
    frame = _frame(donor.iloc[order], _controls(0.001), _bridge(share=1))
    assert frame.weight.tolist() == [expected[i] for i in order]


def test_sealed_scaling_cannot_issue_a_subnormal_entrant():
    donor = _donor([(1, 0, 0), (1999, 0, 0)])
    with pytest.raises(InvalidInflowSchedule, match="weight"):
        _frame(donor, _controls(NORMAL), _bridge())
    exact = _frame(donor, _controls(2 * NORMAL), _bridge())
    assert exact.weight.iloc[0] == exact.start_weight.iloc[0] == NORMAL


@pytest.mark.parametrize("name", ["weight", "start_weight"])
def test_each_returned_weight_column_must_be_normal(monkeypatch, name):
    def sealed(*args, **kwargs):
        schedule = build_entrant_schedule(*args, **kwargs)
        schedule.frames[YEAR].at[0, name] = NORMAL / 2
        return schedule

    monkeypatch.setattr(
        "populace_dynamics.open_population.inflow_controls.build_entrant_schedule",
        sealed,
    )
    with pytest.raises(InvalidInflowSchedule, match=name):
        _frame(_donor(), _controls(), _bridge())


def test_extreme_survival_and_amounts_preserve_mass_or_refuse():
    donor = _donor([(1, 0.5, 0.0)])
    assert _size(donor, _controls(NORMAL), _bridge()) == NORMAL * 2
    assert _size(donor, _controls(HUGE), _bridge(1, 1)) == HUGE
    with pytest.raises(TimingBridgeUnresolved):
        _size(donor, _controls(HUGE), _bridge())
    with pytest.raises(TimingBridgeUnresolved):
        _size(donor, _controls(HUGE, HUGE), _bridge(1, 1))
    with pytest.raises(TimingBridgeUnresolved):
        _size(_donor([(NORMAL, 0, 0), (HUGE, 1, 0)]), _controls(), _bridge())
    with pytest.raises(TimingBridgeUnresolved):
        _size(_donor([(1, 0, TINY)]), _controls(), _bridge(0, 1, TINY))


@pytest.mark.parametrize(
    "direction, universe, refusal",
    [
        (OUT, ROSTER, InvalidInflowSchedule),
        (IN, AREA, UniverseBridgeUnresolved),
    ],
)
def test_both_paths_require_resident_inflow(direction, universe, refusal):
    controls = _controls(direction=direction, universe=universe)
    for function in (_size, _builder):
        with pytest.raises(refusal):
            function(_donor(), controls, _bridge())


def test_both_paths_require_complete_controls():
    partial = ComponentControls(
        {(YEAR, LPR): 0, (YEAR + 1, OTHER): 1}, IN, ROSTER, SOURCE
    )
    for function in (_size, _builder):
        for controls in (None, partial):
            with pytest.raises(ControlSourceUnavailable):
                function(_donor(), controls, _bridge())
    with pytest.raises(ControlSourceUnavailable):
        _builder(_donor(), _controls(), _bridge(), years=[YEAR + 1])


@pytest.mark.parametrize(
    "argument", ["table", "universe", "exposure", "timing"]
)
@pytest.mark.parametrize("status", [INVENTED, PROPOSED, FROZEN])
def test_production_checks_every_source_before_scheduling(argument, status):
    def source(name):
        return ConventionSource(name, status if argument == name else FROZEN)

    controls = _controls(universe=AREA, source=source("table"))
    resident = UniverseBridge(
        {(YEAR, LPR): 0.75, (YEAR, OTHER): 1}, source("universe")
    ).apply(controls)
    bridge = TimingBridge(
        {LPR: 1, OTHER: 0},
        ExitTimingConvention(0.25, source("timing")),
        source("exposure"),
    )
    gate = _builder(_donor(), resident, bridge)
    assert gate(SyntheticPersonIdAllocator(3)).total_weight() == 750
    if status is FROZEN:
        build = _builder(_donor(), resident, bridge, production=True)
        assert build(SyntheticPersonIdAllocator(3)).total_weight() == 750
    else:
        with pytest.raises(TimingBridgeUnresolved, match=argument):
            _builder(_donor(), resident, bridge, production=True)


@pytest.mark.parametrize(
    "changes",
    [
        {"years": None},
        {"years": b"y"},
        {"years": []},
        {"years": [YEAR, np.uint64(YEAR)]},
        *(
            {"years": [value]}
            for value in (True, np.bool_(True), float(YEAR), "3210", 2**63)
        ),
        *({"production": v} for v in (None, 0, 1, "false", np.bool_(False))),
        {"control_provenance": None},
        {"donor_provenance": {1: 1}},
        {"control_provenance": _Repeated({"same": 1})},
    ],
)
def test_invalid_schedule_request_refuses(changes):
    with pytest.raises(InvalidInflowSchedule, match="INVALID_INFLOW_SCHEDULE"):
        _builder(_donor(), _controls(), _bridge(), **changes)


def test_years_do_not_round_or_wrap():
    controls = ComponentControls({(BIG, LPR): 5}, IN, ROSTER, SOURCE)
    build = _builder(_donor(), controls, _bridge(1), years=[np.uint64(BIG)])
    frame = build(SyntheticPersonIdAllocator(BIG)).frames[BIG]
    assert frame.entry_year.tolist() == [BIG, BIG]
    assert frame.year.tolist() == [BIG - 1] * 2
    assert frame.birth_year.tolist() == [BIG - 9, BIG - 10]
    assert frame.donor_person_id.tolist() == [BIG, BIG + 1]
    assert frame.donor_source_year.tolist() == [BIG] * 2
    assert frame.person_id.tolist() == [BIG, BIG + 1]
    with pytest.raises(InvalidInflowSchedule):
        _size(_donor(), controls, _bridge(), year=True)
    first = -(2**63)
    with pytest.raises(InvalidInflowSchedule, match="birth year"):
        _builder(
            _donor(),
            ComponentControls({(first + 1, LPR): 1}, IN, ROSTER, SOURCE),
            _bridge(),
            years=[first + 1],
        )


@settings(max_examples=8, deadline=None, derandomize=True)
@given(
    oldest=st.integers(3, 100),
    skip_oldest=st.booleans(),
    margin=st.integers(0, 10),
)
@example(oldest=3, skip_oldest=False, margin=6)
@example(oldest=3, skip_oldest=True, margin=0)
def test_birth_year_checks_only_emitted_rows(oldest, skip_oldest, margin):
    """Check the first safe year and refuse actual overflow before allocation."""
    first = -(2**63)
    ages = [oldest - 2, oldest - 1, oldest]
    weights = [1, 2, 0 if skip_oldest else 1]
    donor = _donor().assign(entry_age=ages, weight=weights)

    def build(year):
        amounts = {(year, LPR): 1}
        if not skip_oldest:
            amounts[first, LPR] = 0
        controls = ComponentControls(amounts, IN, ROSTER, SOURCE)
        return _builder(donor, controls, _bridge(1), years=controls.years())

    emitted = ages[:2] if skip_oldest else ages
    earliest = first + 1 + max(emitted)
    year = earliest + margin
    schedule = build(year)(SyntheticPersonIdAllocator(1))
    assert list(schedule.frames) == [year]
    assert schedule.frames[year].birth_year.tolist() == [
        year - 1 - age for age in emitted
    ]
    with pytest.raises(InvalidInflowSchedule, match="birth year"):
        build(earliest - 1)


def test_birth_year_checks_the_earliest_of_two_active_years():
    donor = _donor().assign(entry_age=[1, 2, 3], weight=1)
    years = [YEAR, -(2**63) + 3]
    controls = ComponentControls(
        {(year, LPR): 1 for year in years}, IN, ROSTER, SOURCE
    )
    with pytest.raises(InvalidInflowSchedule, match="birth year"):
        _builder(donor, controls, _bridge(1), years=years)


@pytest.mark.parametrize(
    "field, value",
    [
        ("person_id", BIG + 1),
        ("source_year", True),
        ("person_id", 2**63),
        ("person_id", 1.0),
        ("entry_age", 1.5),
        ("entry_age", -1),
        ("entry_age", "3"),
        ("is_female", 1),
        ("foreign_born", "True"),
        ("foreign_born", pd.NA),
        ("source_year", [1]),
        ("extra", [1]),
        *(("weight", value) for value in [*INVALID, -1]),
    ],
)
def test_malformed_donor_fields_refuse_before_conversion(field, value):
    donor = _donor().assign(extra=1).astype({field: object})
    donor.at[10, field] = value
    with pytest.raises(InvalidInflowDonor, match="INVALID_INFLOW_DONOR"):
        _size(donor, _controls(), _bridge())


@settings(max_examples=9, deadline=None, derandomize=True)
@given(code=st.sampled_from(CODES), row=st.integers(0, 2))
@example(code=CODES[2], row=1)
@example(code=CODES[0], row=2)
def test_donor_cells_are_checked_before_either_callback(code, row):
    """Check nullable arrays and categoricals even on the zero-weight row."""
    values = np.array([1.0, 3.0, 2.0])
    values[row] = np.nan
    unmasked = pd.arrays.FloatingArray(values, np.zeros(3, dtype=bool))
    assert not unmasked.isna().any()
    tuples = pd.Categorical([(1, 2), (3, 4), (5, 6)])

    def unexpected(*args):
        pytest.fail("a callback received an invalid donor")

    for name, column in (
        (code, unmasked),
        (code, values),
        (code, tuples),
        ("extra", tuples),
    ):
        with pytest.raises(InvalidInflowDonor, match=name):
            _builder(
                _donor().assign(**{name: column}),
                _controls(),
                _bridge(),
                mortality_probability=unexpected,
                annual_exit_probability=unexpected,
            )


@pytest.mark.parametrize("name", [*CODES, "extra"])
def test_void_donor_scalars_refuse_before_callbacks(name):
    def unexpected(*args):
        pytest.fail("a callback received a mutable scalar")

    value = np.array([(7,)], dtype=[("k", "i8")])[0]
    donor = _donor().assign(**{name: np.array([value, 1, 2], dtype=object)})
    with pytest.raises(InvalidInflowDonor, match=name):
        _builder(
            donor, _controls(), _bridge(), mortality_probability=unexpected
        )


@settings(max_examples=4, deadline=None, derandomize=True)
@given(code=st.sampled_from(CODES), offset=st.integers(0, 20))
@example(code=CODES[0], offset=1)
@example(code=CODES[1], offset=2)
@example(code="penatvty", offset=0)
def test_codes_keep_values_on_schedule_and_closing_roster(code, offset):
    signed = BIG + 2 * offset
    unsigned = 2**63 + 1 + 2 * offset
    donor = _donor([(1, 0, 0)] * 3)
    opening = pd.DataFrame(
        {"person_id": [1], "year": YEAR - 1, "age": 9, "weight": 2.0}
    )
    for values, dtype in (
        (
            pd.arrays.SparseArray(
                np.array([signed, 0, signed + 2], dtype="uint64")
            ),
            "Int64",
        ),
        (
            pd.arrays.SparseArray(
                np.array([-signed, 0, signed], dtype="int64")
            ),
            "Int64",
        ),
        (
            pd.arrays.SparseArray(
                np.array([-signed, 0, signed], dtype="int64"), fill_value=0.0
            ),
            "object",
        ),
        (
            pd.arrays.SparseArray(
                np.array([unsigned, 0, unsigned + 2], dtype="uint64")
            ),
            "UInt64",
        ),
        (pd.Categorical([signed, 3, -signed]), "Int64"),
        (np.array([signed, 1, 2], dtype="int64"), "Int64"),
        (np.array([-signed, unsigned, 0], dtype=object), "object"),
        (np.array([-(2**65), 2**67, 0], dtype=object), "object"),
        (np.array([False, signed, True], dtype=object), "object"),
        (["east", "west", "north"], None),
    ):

        def mortality(snapshot, year, expected_dtype=dtype):
            if expected_dtype is not None:
                assert snapshot[code].dtype == expected_dtype.lower()
            return _mortality(snapshot, year)

        builder = _builder(
            donor.assign(**{code: values}),
            _controls(),
            _bridge(),
            mortality_probability=mortality,
        )
        scheduled = builder(SyntheticPersonIdAllocator(2)).frames[YEAR]
        result = run_gate(
            opening,
            _modules(_unchanged),
            GateRunRequest(YEAR),
            schedule_builder=builder,
            reserved_real_ids=(),
        )
        closing = result.projection.slices[-1].iloc[1:]
        for frame in (scheduled, closing):
            column = frame[f"donor_{code}"]
            if dtype is not None:
                assert column.dtype == dtype
            for actual, expected in zip(column, values, strict=True):
                if pd.api.types.is_integer(expected):
                    assert pd.api.types.is_integer(actual)
                    assert int(actual) == int(expected)
                elif isinstance(expected, bool):
                    assert actual is expected
                else:
                    assert actual == expected


@settings(max_examples=4, deadline=None, derandomize=True)
@given(code=st.sampled_from(CODES), low=st.integers(-(2**66), -(2**63) - 1))
@example(code=CODES[1], low=-(2**65))
def test_donor_codes_below_signed_int64_keep_exact_integers(code, low):
    values = [low, 1, 2]
    donor = _donor([(1, 0, 0)] * 3).assign(
        **{code: np.array(values, dtype=object)}
    )
    frame = _frame(donor, _controls(0.0001), _bridge(share=1))
    actual = frame[f"donor_{code}"]
    assert all(pd.api.types.is_integer(value) for value in actual)
    assert actual.tolist() == values


def test_only_columns_the_schedule_never_reads_may_hold_missing_cells():
    """An extra donor column may have gaps."""
    donor = _donor()
    extra = donor.assign(
        jobs=pd.array([1, pd.NA, 2], dtype="Int64"), partner=[None, 5, "a"]
    )
    seen = []

    def mortality(frame, year):
        seen.append(frame)
        return _mortality(frame, year)

    controls, bridge = _controls(2, 3), _bridge(0.5, 0)
    size = _size(extra, controls, bridge, mortality_probability=mortality)
    assert size == _size(donor, controls, bridge)
    assert_frame_equal(seen[0][["jobs", "partner"]], extra.iloc[:, -2:])
    assert_frame_equal(
        _frame(extra, controls, bridge),
        _frame(donor, controls, bridge),
        check_exact=True,
    )
    for code in CODES:
        with pytest.raises(InvalidInflowDonor, match=code):
            _size(donor.assign(**{code: [1, None, 2]}), controls, bridge)


@pytest.mark.parametrize(
    "values",
    [
        np.array([False, True, False]),
        np.array([1.5, 2.0, 3.0], dtype="float32"),
        pd.array([1.5, 2.0, 3.0], dtype="Float64"),
        pd.array([True, False, True], dtype="boolean"),
    ],
)
def test_noninteger_codes_and_flags_keep_the_sealed_builder_dtypes(values):
    donor = _donor().assign(
        **{
            CODES[0]: pd.Categorical(["a", "b", "c"]),
            CODES[1]: np.array([1, "x", 2], dtype=object),
            CODES[2]: values,
        }
    )
    raw = build_entrant_schedule(
        donor, {YEAR: 1}, allocator=SyntheticPersonIdAllocator(10)
    )
    frame = _frame(donor, _controls(), _bridge(1))
    names = ["foreign_born", "synthetic_entry", *(f"donor_{c}" for c in CODES)]
    assert_frame_equal(frame[names], raw.frames[YEAR][names], check_exact=True)


def test_invalid_donor_shape_or_total_refuses():
    donor = _donor()
    duplicate = pd.concat([donor, donor[["weight"]]], axis=1)
    for bad in [
        None,
        donor.iloc[0:0],
        duplicate,
        donor.drop(columns="is_female"),
        donor.drop(columns="weight"),
        donor.assign(weight=0),
        donor.assign(weight=HUGE),
    ]:
        with pytest.raises(InvalidInflowDonor):
            _builder(bad, _controls(), _bridge())


@pytest.mark.parametrize(
    "allocator",
    [
        None,
        SyntheticPersonIdAllocator(True),
        SyntheticPersonIdAllocator(2**63 - 1),
        SyntheticPersonIdAllocator(2, frozenset({3})),
    ],
)
def test_schedule_names_allocator_collisions(allocator):
    with pytest.raises(IdOrStreamCollision):
        _builder(_donor(), _controls(), _bridge())(allocator)


@settings(max_examples=8, deadline=None, derandomize=True)
@given(
    start=st.integers(0, 2**63 - 2),
    dtype=st.sampled_from([np.int64, np.uint64]),
)
@example(start=11, dtype=np.int64)
@example(start=2**63 - 2, dtype=np.int64)
@example(start=2**63 - 2, dtype=np.uint64)
def test_numpy_cursor_allocates_in_python_integers(start, dtype):
    allocator = SyntheticPersonIdAllocator(dtype(start))
    schedule = _builder(_donor(), _controls(), _bridge())(allocator)
    assert schedule.frames[YEAR].person_id.tolist() == [start, start + 1]
    assert type(allocator.next_id) is int
    assert allocator.next_id == start + 2
    if start == 2**63 - 2:
        assert not _builder(_donor(), _controls(0), _bridge())(
            allocator
        ).frames
        assert allocator.next_id == 2**63


@settings(max_examples=4, deadline=None, derandomize=True)
@given(start=st.integers(-(2**63), -1))
@example(start=-3)
@example(start=-(2**63))
def test_negative_numpy_cursor_issues_consecutive_signed_ids(start):
    allocator = SyntheticPersonIdAllocator(np.int64(start))
    donor = _donor([(1, 0, 0)] * 3)
    schedule = _builder(donor, _controls(0.0001), _bridge(share=1))(allocator)
    assert schedule.frames[YEAR].person_id.tolist() == list(
        range(start, start + 3)
    )
    assert allocator.next_id == start + 3


def test_a_zero_year_needs_no_ids():
    allocator = SyntheticPersonIdAllocator(2**63 - 1)
    schedule = _builder(_donor(), _controls(0), _bridge())(allocator)
    assert not schedule.frames
    assert allocator.next_id == 2**63 - 1


def test_no_birth_year_is_needed_for_an_empty_schedule():
    first = -(2**63)
    controls = ComponentControls({(first, LPR): 0}, IN, ROSTER, SOURCE)
    build = _builder(_donor(), controls, _bridge(), years=[first])
    assert not build(SyntheticPersonIdAllocator(1)).frames


@settings(max_examples=4, deadline=None, derandomize=True)
@given(n=st.integers(1, 4))
@example(n=1)
def test_only_emitted_donors_need_signed_ids(n):
    years = range(YEAR, YEAR + n)
    controls = ComponentControls(
        {(year, LPR): 1 for year in years}, IN, ROSTER, SOURCE
    )
    # Two positive donors and one zero-weight donor per year.
    build = _builder(_donor(), controls, _bridge(), years=years)
    start = 2**63 - 2 * n
    exact = SyntheticPersonIdAllocator(start)
    schedule = build(exact)
    assert schedule.frames[years[-1]].person_id.tolist() == [
        2**63 - 2,
        2**63 - 1,
    ]
    assert exact.next_id == 2**63
    short = SyntheticPersonIdAllocator(start + 1)
    with pytest.raises(IdOrStreamCollision):
        build(short)
    assert short.next_id == start + 1


@pytest.mark.parametrize(
    "weight,amount", [(1, HUGE), (NORMAL, 1), (HUGE, NORMAL)]
)
def test_unrepresentable_sealed_weights_refuse_before_allocation(
    weight, amount
):
    allocator = SyntheticPersonIdAllocator(9)
    build = _builder(_donor([(weight, 0, 0)]), _controls(amount), _bridge())
    with pytest.raises(InvalidInflowSchedule):
        build(allocator)
    assert allocator.next_id == 9


def test_builder_owns_inputs_and_calls_each_risk_once_per_year():
    donor = _donor()
    records = {"names": ["before"]}
    exposures = {LPR: 0}
    bridge = TimingBridge(exposures, _bridge(share=1).timing, SOURCE)
    exposures.clear()
    controls = ComponentControls(
        {(YEAR, LPR): 1, (YEAR + 1, LPR): 2}, IN, ROSTER, SOURCE
    )
    calls = []

    def mortality(frame, year):
        calls.append(("mortality", year))
        assert frame.person_id.tolist() == [BIG, BIG + 1, BIG + 2]
        frame["weight"] = 0
        return [0 if year == YEAR else 0.5] * len(frame)

    def annual(frame, year):
        calls.append(("exit", year))
        assert frame.weight.tolist() == [1, 2, 0]
        return [0.5] * len(frame)

    build = _builder(
        donor,
        controls,
        bridge,
        years=iter([YEAR + 1, YEAR]),
        mortality_probability=mortality,
        annual_exit_probability=annual,
        control_provenance=records,
        donor_provenance=records,
    )
    assert donor.weight.tolist() == [1, 2, 0]
    records["names"].append("after")
    donor["weight"] = 0
    donor["entry_age"] = 0
    for _ in range(2):
        schedule = build(SyntheticPersonIdAllocator(1))
        for name in ("control", "donor"):
            assert schedule.provenance[name] == {"names": ["before"]}
            schedule.provenance[name]["names"].clear()
        assert schedule.frames[YEAR].age.tolist() == [8, 9]
        assert schedule.alignment[YEAR]["control_inflow_thousands"] == 2
        assert schedule.alignment[YEAR + 1]["control_inflow_thousands"] == 8
        schedule.frames[YEAR]["age"] = 0
    assert calls == [
        ("mortality", YEAR),
        ("exit", YEAR),
        ("mortality", YEAR + 1),
        ("exit", YEAR + 1),
    ]


@settings(max_examples=6, deadline=None, derandomize=True)
@given(statuses=st.permutations([PROPOSED, FROZEN, INVENTED]))
@example(statuses=[PROPOSED, FROZEN, INVENTED])
def test_timing_record_tracks_each_source_and_year_outside_production(
    statuses,
):
    def mortality(frame, year):
        return [0.5 * (year - YEAR)] * len(frame)

    years = [YEAR, YEAR + 1]
    controls = ComponentControls(
        {(year, LPR): 1 for year in years},
        IN,
        ROSTER,
        ConventionSource("controls", statuses[0]),
    )
    bridge = TimingBridge(
        {LPR: 0},
        ExitTimingConvention(0.5, ConventionSource("exits", statuses[2])),
        ConventionSource("exposures", statuses[1]),
    )
    build = _builder(
        _donor().assign(invented_exit=0.75),
        controls,
        bridge,
        years=reversed(years),
        mortality_probability=mortality,
        production=False,
    )
    record = build(SyntheticPersonIdAllocator(1)).provenance["timing_bridge"]
    assert record["production"] is False
    assert record["entry_year_exit_share"] == 0.5
    assert record["mean_entry_year_survival"] == {YEAR: 0.5, YEAR + 1: 0.25}
    assert record["scheduled_thousands"] == {YEAR: 2, YEAR + 1: 4}
    assert {k: v["status"] for k, v in record["sources"].items()} == {
        "resident_controls": statuses[0].value,
        "arrival_exposure": statuses[1].value,
        "exit_timing": statuses[2].value,
    }


@pytest.mark.parametrize("production", [False, True])
def test_schedule_records_the_resident_control_behind_each_bridged_amount(
    production,
):
    """The sealed record alone would call the bridged amount the control."""

    def source(name):
        return ConventionSource(name, FROZEN if production else PROPOSED)

    controls = ComponentControls(
        {
            (YEAR, LPR): 3,
            (YEAR, OTHER): 1,
            (YEAR + 1, LPR): 0,
            (YEAR + 1, OTHER): 0,
        },
        IN,
        ROSTER,
        source("controls"),
    )
    # Leavers who are replaced and counted too are refused in production.
    share, survival, scheduled = (0, 0.5, 5) if production else (1, 0.25, 7)
    bridge = TimingBridge(
        {LPR: 1, OTHER: 0},
        ExitTimingConvention(share, source("exits")),
        source("exposures"),
    )
    donor = _donor([(1, 0.5, 0.5), (1, 0.5, 0.5)])
    build = _builder(
        donor,
        controls,
        bridge,
        years=[np.int64(YEAR + 1), YEAR],
        production=production,
        net_migration_open=None if production else "accepted_for_a_test",
    )
    expected = {
        "resident_control_thousands": {
            YEAR: {LPR: 3, OTHER: 1},
            YEAR + 1: {LPR: 0, OTHER: 0},
        },
        "mean_entry_year_survival": {YEAR: survival, YEAR + 1: survival},
        "scheduled_thousands": {YEAR: scheduled, YEAR + 1: 0},
        "arrival_exposure": {LPR: 1, OTHER: 0},
        "entry_year_exit_share": share,
        "entry_year_exit_by_donor": {
            year: {BIG: 0.5 * share, BIG + 1: 0.5 * share}
            for year in (YEAR, YEAR + 1)
        },
        "entry_age_as_of": "december_31_before_arrival",
        "infants_left_out_thousands": {YEAR: 0, YEAR + 1: 0},
        "net_migration_open": None if production else "accepted_for_a_test",
        "sources": {
            name: {"record": record, "status": source("x").status.value}
            for name, record in (
                ("resident_controls", "controls"),
                ("arrival_exposure", "exposures"),
                ("exit_timing", "exits"),
            )
        },
        "production": production,
    }
    for _ in range(2):
        schedule = build(SyntheticPersonIdAllocator(1))
        record = schedule.provenance["timing_bridge"]
        assert record == expected
        written = json.loads(json.dumps(schedule.provenance))["timing_bridge"]
        assert written["production"] is production
        assert (
            schedule.alignment[YEAR]["control_inflow_thousands"] == scheduled
        )
        record["resident_control_thousands"][YEAR].clear()
        record["scheduled_thousands"][YEAR] = 0
        record["sources"].clear()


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


@pytest.mark.parametrize(
    "column",
    ["donor_person_id", "donor_prcitshp", "person_id", "year", "age", "tag"],
)
def test_gate_refuses_lossy_builder_joins_before_mortality(column):
    def unexpected(*args):
        pytest.fail("mortality saw a lossy join")

    year = BIG + 1 if column == "year" else YEAR
    opening = pd.DataFrame(
        {"person_id": [1], "year": year - 1, "age": 7, "weight": 1.0}
    )
    donor = _donor([(1, 0, 0)]).assign(
        entry_age=BIG, prcitshp=np.uint64(2**63 + 1)
    )
    if column in ("person_id", "year", "age"):
        opening = opening.astype({column: "uint64"})
    else:
        opening[column] = {
            "donor_person_id": np.nan,
            "donor_prcitshp": 1,
            "tag": BIG,
        }[column]
    controls = ComponentControls({(year, LPR): 1}, IN, ROSTER, SOURCE)
    builder = _builder(donor, controls, _bridge(), years=[year])
    with pytest.raises(
        ScheduleIntegerLoss, match=f"SCHEDULE_INTEGER_LOSS.*{column}"
    ):
        run_gate(
            opening,
            _modules(unexpected),
            GateRunRequest(year),
            schedule_builder=builder,
            reserved_real_ids=[BIG - 1],
        )


@settings(max_examples=4, deadline=None, derandomize=True)
@given(first=st.integers(YEAR, BIG + 100))
@example(first=YEAR)
@example(first=BIG + 2)
def test_integer_columns_survive_both_gate_joins(first):
    """Keep optional coordinates exact across engine/loop.py:281–283."""
    years = [first, first + 1]
    controls = ComponentControls(
        {(year, LPR): 1 for year in years}, IN, ROSTER, SOURCE
    )
    donor = _donor([(1, 0, 0)]).assign(entry_age=1)
    codes = dict(zip(CODES, [-BIG, np.uint64(2**63 + 1), 17], strict=True))
    builder = _builder(donor.assign(**codes), controls, _bridge(), years=years)
    initial = pd.DataFrame(
        {"person_id": [1], "year": first - 1, "age": 3, "weight": 4.0}
    )
    result = run_gate(
        initial,
        _modules(_unchanged),
        GateRunRequest(years[-1]),
        schedule_builder=builder,
        reserved_real_ids=(),
    )
    expected = {
        "birth_year": [year - 2 for year in years],
        "entry_year": years,
        "entry_age": [1, 1],
        "donor_person_id": [BIG, BIG],
        "donor_source_year": [BIG, BIG],
        **{f"donor_{key}": [int(value)] * 2 for key, value in codes.items()},
    }
    for n, frame in enumerate(result.projection.slices[1:], start=1):
        for name, values in expected.items():
            dtype = "UInt64" if name == f"donor_{CODES[1]}" else "Int64"
            assert frame[name].dtype == dtype
            assert pd.isna(frame[name].iloc[0])
            assert frame[name].iloc[1:].tolist() == values[:n]
        for name in ("person_id", "year", "age"):
            assert frame[name].dtype == np.dtype("int64")
        assert frame.person_id.tolist() == list(range(1, n + 2))
        assert frame.year.tolist() == [years[n - 1]] * (n + 1)
        assert frame.age.tolist() == [3 + n, *range(n + 1, 1, -1)]
    # The harness replaces entry_year, so check the builder's own dtype too.
    for cohort in builder(SyntheticPersonIdAllocator(2)).frames.values():
        assert cohort.entry_year.dtype == "Int64"


@settings(max_examples=4, deadline=None, derandomize=True)
@given(amount=_AMOUNTS, reserved=st.integers(BIG, BIG + 100))
def test_gate_activates_from_its_allocator_and_reconciles_repeated_runs(
    amount, reserved
):
    """Check the real schedule seam, pre-draw frame and both annual accounts."""
    donor = _donor().assign(invented_death=0, invented_exit=0)
    builder = _builder(donor, _controls(0, amount), _bridge(1, 0))
    initial = pd.DataFrame(
        {"person_id": [1], "year": YEAR - 2, "age": 3, "weight": 4.0}
    )
    ids = [reserved + 1, reserved + 2]
    allocators = []

    def build(allocator):
        allocators.append(allocator)
        assert allocator.next_id == ids[0]
        schedule = builder(allocator)
        assert schedule.provenance["entry_kind"] == ENTRY_KIND_IMMIGRANT
        assert schedule.provenance["control"] == {"table": "invented"}
        assert schedule.provenance["donor"] == {"pool": "invented"}
        assert schedule.frames[YEAR].year.tolist() == [YEAR - 1, YEAR - 1]
        assert schedule.frames[YEAR].person_id.tolist() == ids
        return schedule

    def mortality(frame, context, rng):
        assert context.synthetic_id_allocator is allocators[-1]
        assert context.synthetic_id_allocator.next_id == ids[-1] + 1
        assert set(context.metadata[SCHEDULED_ENTRIES_KEY]) == {YEAR}
        if context.year < YEAR:
            assert frame.person_id.tolist() == [1]
        else:
            entrants = frame.loc[frame.person_id != 1]
            assert entrants.person_id.tolist() == ids
            assert entrants.age.tolist() == [8, 9]
            assert entrants.year.tolist() == [YEAR - 1] * 2
            assert entrants.donor_person_id.tolist() == [BIG, BIG + 1]
            assert entrants.donor_source_year.tolist() == [BIG, BIG]
        return frame

    modules = _modules(mortality)

    def run():
        return run_gate(
            initial,
            modules,
            GateRunRequest(YEAR),
            reserved_real_ids=[reserved],
            schedule_builder=build,
        )

    first, second = run(), run()
    assert allocators[0] is not allocators[1]
    assert first.events == second.events
    assert first.accounting == second.accounting
    for left, right in zip(
        first.projection.slices, second.projection.slices, strict=True
    ):
        assert_frame_equal(left, right, check_exact=True)
    assert [event.person_id for event in first.events] == ids
    assert all(
        event.kind is PopulationEventKind.SCHEDULED_ENTRY
        and event.year == YEAR
        and event.entry_kind == ENTRY_KIND_IMMIGRANT
        for event in first.events
    )
    opening, closing = first.accounting.periods
    assert opening.counts.additions_total == 0
    assert closing.counts.additions_total == 2
    assert closing.counts.closing == 3
    assert closing.weights.additions_total == pytest.approx(1000 * amount)
    assert closing.weights.closing == pytest.approx(4 + 1000 * amount)
    assert closing.count_residual == 0
    assert abs(closing.weight_residual) <= math.ulp(closing.weights.closing)
    final = first.projection.slices[-1]
    assert final.year.tolist() == [YEAR] * 3
    assert final.age.tolist() == [5, 9, 10]
