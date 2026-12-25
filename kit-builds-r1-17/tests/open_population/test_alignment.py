"""Check OP6 selection and displacement on invented tables only."""

from __future__ import annotations

import ast
import hashlib
import json
import math
from dataclasses import FrozenInstanceError, replace
from fractions import Fraction
from pathlib import Path
from sys import float_info

import numpy as np
import pandas as pd
import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st
from pandas.testing import assert_frame_equal

from populace_dynamics.open_population import alignment as op
from populace_dynamics.open_population.conventions import (
    ConventionSource,
    ConventionStatus,
)
from populace_dynamics.open_population.errors import ControlSourceUnavailable

_SOURCE = ConventionSource("invented manifest", ConventionStatus.INVENTED)
_KEYS = ["margin", "year", "stratum"]
_COLUMNS = [
    "unit_id",
    "stratum",
    "weight",
    "contribution",
    "probability",
    "uniform",
]
_TINY = math.ulp(0.0)
_BIG = 2**53
_HIGH = 2**63 + 1


def _units(*rows):
    return pd.DataFrame(rows, columns=_COLUMNS, dtype=object)


def _totals(*rows):
    return pd.DataFrame(rows, columns=[*_KEYS, "total"], dtype=object)


def _grid(*rows):
    return pd.DataFrame(
        rows, columns=[*_KEYS, "available", "reason"], dtype=object
    )


def _target(total, label="a", tolerance=0):
    return op.Target("births", 17, label, total, tolerance, unit="persons")


def _select(frame, *targets, year=17, draw_index=3):
    return op.select_units(
        frame,
        margin="births",
        year=year,
        draw_index=draw_index,
        bundle=op.TargetBundle(targets, _SOURCE),
    )


def test_opposite_changes_keep_weights_and_empty_and_unavailable_strata():
    frame = _units(
        (np.uint64(_HIGH), "a", 5, 3, 0.5, 0.5),
        (-2, "b", 5, 3, 1, 0),
        (0, "c", 0, 4, 1, 0),
        (_BIG + 1, "a", 4, 0, 1, 0),
        (3, "a", 7, 5, 0, 0),
    )
    frame.index = [9, 9, 3, 4, 2]
    result = _select(
        frame,
        _target(3),
        _target(0, "b", 0.25),
        op.Target(
            "births", 17, "c", None, None, "no schedule", unit="persons"
        ),
        _target(0, "d"),
    )
    assert result.outcomes.unit_id.tolist() == [_HIGH, -2, 0, _BIG + 1, 3]
    assert all(type(i) is int for i in result.outcomes.unit_id)
    assert result.outcomes.unaligned.tolist() == [
        False,
        True,
        True,
        True,
        False,
    ]
    assert result.outcomes.aligned.tolist() == [True, False, True, True, False]
    assert result.displaced.to_dict("records") == [
        dict(
            unit_id=_HIGH,
            stratum="a",
            weight=5,
            contribution=3,
            direction="added",
        ),
        dict(
            unit_id=-2,
            stratum="b",
            weight=5,
            contribution=3,
            direction="removed",
        ),
    ]
    cells = result.cells
    assert cells.stratum.tolist() == list("abcd")
    assert cells.margin.tolist() == ["births"] * 4
    assert cells.year.tolist() == [17] * 4
    assert cells.candidates.tolist() == [3, 1, 1, 0]
    assert cells.target.tolist() == [3, 0, pd.NA, 0]
    assert cells.tolerance.tolist() == [0, 0.25, pd.NA, 0]
    assert cells.unaligned_total.tolist() == [0, 3, 4, 0]
    assert cells.aligned_total.tolist() == [3, 0, 4, 0]
    assert cells.floor.tolist() == [0, 0, pd.NA, 0]
    assert cells.maximum.tolist() == [3, 3, 4, 0]
    assert cells.added.tolist() == [1, 0, 0, 0]
    assert cells.removed.tolist() == [0, 1, 0, 0]
    assert cells.added_weight.tolist() == [5, 0, 0, 0]
    assert cells.removed_weight.tolist() == [0, 5, 0, 0]
    assert cells.status.tolist() == [
        "aligned",
        "aligned",
        "unavailable",
        "aligned",
    ]
    assert cells.reason.tolist() == [None, None, "no schedule", None]
    checks = op.check_fidelity(
        result,
        _totals(
            ("births", 17, "a", 3),
            ("births", 17, "b", 0.25),
            ("births", 17, "d", 0),
        ),
    )
    assert checks.status.tolist() == [
        "checked",
        "checked",
        "unchecked",
        "checked",
    ]
    assert checks.reason.tolist() == cells.reason.tolist()


def _reference_rank(unit, draw, digest, key):
    """Encode the tie independently, including punctuation inside labels."""
    uid, _, _, _, p, u = unit
    raw = json.dumps(
        [draw, digest, *key, "prefix-v1", uid], separators=(",", ":")
    )
    tie = int(hashlib.sha256(raw.encode("ascii")).hexdigest()[:16], 16)
    return (float(u) - float(p), tie, uid)


def _reference(rows, bundle, draw):
    """Enumerate all prefixes from scratch, with exact rational sums."""
    (target,) = bundle.targets
    goal = Fraction(target.total)
    base = {uid for uid, _, _, _, p, u in rows if u < p}
    ranked = sorted(
        [r for r in rows if r[4] and r[3]],
        key=lambda r: _reference_rank(r, draw, bundle.digest, target.key),
    )
    fixed = base - {r[0] for r in ranked}

    def amount(ids):
        return sum((Fraction(r[3]) for r in rows if r[0] in ids), Fraction())

    choices = []
    for length in range(len(ranked) + 1):
        ids = fixed | {r[0] for r in ranked[:length]}
        total = amount(ids)
        criteria = (abs(total - goal), len(base ^ ids), total > goal, length)
        choices.append((criteria, ids, total))
    best, chosen, total = min(choices)
    return base, chosen, amount(base), total, best[0], choices[-1][2]


@st.composite
def _examples(draw):
    count = draw(st.integers(1, 12))
    amounts = [0, 0.25, 1, 2, 5]
    if draw(st.booleans()):
        amounts = [draw(st.sampled_from(amounts))]
    rows = [
        (
            uid,
            "a",
            draw(st.sampled_from([0, 0.5, 1, 2.25, 1e16])),
            draw(st.sampled_from(amounts)),
            draw(st.sampled_from([0, 0.25, 0.5, 1])),
            draw(st.sampled_from([0, 0.25, 0.5, 0.75])),
        )
        for uid in range(count)
    ]
    # The unaligned outcome is a prefix even when a new digest reorders ties.
    base = float(sum(c for _, _, _, c, p, u in rows if u < p))
    maximum = float(sum(c for _, _, _, c, p, _ in rows if p))
    goal = draw(
        st.sampled_from(
            [
                0.0,
                base,
                maximum,
                maximum / 2,
                math.nextafter(base, maximum),
                math.nextafter(base, 0),
                math.nextafter(maximum, 0),
                draw(st.integers(0, int(maximum * 8))) / 8,
            ]
        )
    )
    return rows, goal, base


@settings(max_examples=60, deadline=None, derandomize=True)
@given(
    case=_examples(),
    draw=st.integers(0, 12),
    margin=st.sampled_from(["births", "emigration"]),
)
def test_every_prefix_by_fraction_and_whole_unit_accounting(
    case, draw, margin
):
    rows, goal, _ = case
    target = op.Target(margin, 17, "a", goal, 0.25, unit="persons")
    bundle = op.TargetBundle([target], _SOURCE)
    base, chosen, initial, total, floor, maximum = _reference(
        rows, bundle, draw
    )
    result = op.select_units(
        _units(*rows), margin=margin, year=17, draw_index=draw, bundle=bundle
    )
    actual = result.outcomes
    assert actual.unit_id.tolist() == [row[0] for row in rows]
    assert actual.weight.tolist() == [row[2] for row in rows]
    assert actual.contribution.tolist() == [row[3] for row in rows]
    assert actual.unaligned.dtype == actual.aligned.dtype == bool
    assert actual.unaligned.tolist() == [r[0] in base for r in rows]
    assert actual.aligned.tolist() == [r[0] in chosen for r in rows]
    assert result.displaced.to_dict("records") == [
        dict(
            unit_id=i,
            stratum="a",
            weight=w,
            contribution=c,
            direction="added" if i in chosen else "removed",
        )
        for i, _, w, c, _, _ in rows
        if i in base ^ chosen
    ]
    (cell,) = result.cells.itertuples(index=False)
    assert cell.candidates == len(rows)
    assert cell.unaligned_total == float(initial)
    assert cell.aligned_total == float(total)
    assert cell.maximum == float(maximum)
    assert cell.floor == float(floor)
    assert cell.added == len(chosen - base)
    assert cell.removed == len(base - chosen)
    assert cell.added_weight == math.fsum(
        r[2] for r in rows if r[0] in chosen - base
    )
    assert cell.removed_weight == math.fsum(
        r[2] for r in rows if r[0] in base - chosen
    )
    assert abs(total - Fraction(goal)) == floor
    checked = op.check_fidelity(
        result, _totals((*target.key, cell.aligned_total))
    )
    assert checked.status.tolist() == ["checked"]
    too_far = math.nextafter(
        float(Fraction(goal) + floor + Fraction(1, 4)), math.inf
    )
    with pytest.raises(
        op.AlignmentFidelityError, match="ALIGNMENT_FIDELITY_FAIL"
    ):
        op.check_fidelity(result, _totals((*target.key, too_far)))


@settings(max_examples=16, deadline=None, derandomize=True)
@given(case=_examples(), year=st.integers(1, 17), draw=st.integers(0, 3))
@example(case=([(1, "s", 1, 3, 0.25, 0.5)], 0, 0), year=1, draw=0)
def test_identity_and_unchecked_cells(case, year, draw):
    rows, _, base = case
    frame = _units(*rows)
    label = rows[0][1]
    maximum = sum(c for _, _, _, c, p, _ in rows if p)
    for targets in [
        (),
        (op.Target("births", year, label, base, 0, unit="persons"),),
        (
            op.Target("emigration", year, label, 9, 1, unit="persons"),
            op.Target("births", year + 1, label, 9, 1, unit="persons"),
        ),
    ]:
        result = _select(frame, *targets, year=year, draw_index=draw)
        actual = result.outcomes
        assert actual.aligned.equals(actual.unaligned)
        assert result.displaced.empty
        if len(targets) != 1:
            cell = result.cells
            assert cell.status.tolist() == ["untargeted"]
            assert cell.target.isna().all() and cell.floor.isna().all()
            assert (
                cell.unaligned_total.tolist()
                == cell.aligned_total.tolist()
                == [base]
            )
            assert op.check_fidelity(result, _totals()).status.tolist() == [
                "unchecked"
            ]
            supplied = _totals(("births", year, label, base))
            checks = op.check_fidelity(result, supplied)
            assert checks.status.tolist() == ["unchecked"]
            assert cell.maximum.tolist() == [maximum]


@settings(max_examples=40, deadline=None, derandomize=True)
@given(case=_examples(), other=_examples())
def test_nesting_and_local_rank_at_fixed_digest(case, other):
    rows, goal, _ = case
    target = _target(goal)
    digest = op.TargetBundle([target], _SOURCE).digest
    candidates = op._candidates(_units(*rows))

    def keys(units):
        return {u.unit_id: op._rank(u, 3, digest, target.key) for u in units}

    original = keys(candidates)
    assert keys(candidates[1:]) == {i: original[i] for i in original if i != 0}
    for row in rows:
        assert original[row[0]] == _reference_rank(row, 3, digest, target.key)
    ranked = sorted(
        [u for u in candidates if u.probability and u.contribution],
        key=lambda u: original[u.unit_id],
    )
    maximum = sum(u.contribution for u in ranked)
    low, high = sorted([goal, min(other[1], maximum)])
    assert op._prefix(ranked, low)[0] <= op._prefix(ranked, high)[0]


@settings(max_examples=16, deadline=None, derandomize=True)
@given(case=_examples(), data=st.data())
def test_order_company_and_independent_storage(case, data):
    rows, goal, _ = case
    frame = _units(*rows)
    saved = frame.copy(deep=True)
    targets = (_target(goal), _target(2, "b"))
    # Give the other stratum a candidate in both calls so its target is feasible.
    companion = (100, "b", 1, 2, 1, 0)
    frame.loc[len(rows)] = companion
    original = frame.copy(deep=True)
    result = _select(frame, *targets)
    assert_frame_equal(frame, original)
    shuffled = list(data.draw(st.permutations(rows)))
    extra = (101, "b", 5, 1, 1, 0)
    changed = _select(_units(extra, *shuffled, companion), *targets)
    left, right = result.outcomes, changed.outcomes
    assert right.unit_id.tolist() == [101, *[r[0] for r in shuffled], 100]
    assert_frame_equal(
        left.iloc[:-1],
        right.iloc[1:-1].sort_values("unit_id").reset_index(drop=True),
    )
    assert_frame_equal(result.cells.iloc[:1], changed.cells.iloc[:1])
    frame["weight"] = -1
    assert result.outcomes.weight.tolist()[:-1] == saved.weight.tolist()
    for name in ("cells", "outcomes", "displaced"):
        snapshot = getattr(result, name)
        expected = snapshot.copy(deep=True)
        snapshot[snapshot.columns[0]] = -3
        assert_frame_equal(getattr(result, name), expected)


def test_zero_contribution_units_never_switch():
    frame = _units(
        (1, "a", 5, 3, 1, 0),
        (2, "a", 5, 0, 0.5, 0.4),
        (3, "a", 5, 0, 0.9, 0.95),
        (4, "a", 5, 3, 0.5, 0.9),
    )
    for total, switched in [(0, 1), (6, 4)]:
        displaced = _select(frame, _target(total)).displaced
        assert displaced.unit_id.tolist() == [switched]


def test_cells_follow_label_order_not_target_or_unit_order():
    frame = _units((1, "b", 5, 3, 1, 0), (2, "a", 5, 3, 1, 0))
    for targets in [(), (_target(3, "b"), _target(3, "a"))]:
        cells = _select(frame, *targets).cells
        assert cells.stratum.tolist() == ["a", "b"]


def test_midpoint_prefers_the_unaligned_prefix_and_never_searches_subsets():
    # The second unit alone hits the target but ranks below the first.
    for p, u, expected in [(1, 0, [True, False]), (0.5, 0.5, [False, False])]:
        frame = _units((2, "a", 1, 4, p, u), (1, "a", 1, 2, 0.25, 0.75))
        result = _select(frame, _target(2))
        assert result.outcomes.aligned.tolist() == expected
        assert result.cells.floor.tolist() == [2]


def test_equal_scores_use_the_hash_then_exact_id(monkeypatch):
    # All three differences round to 0.5 in binary64.
    frame = _units(
        (_HIGH, "a", 1, 1, 0.5, _TINY),
        (9, "a", 1, 1, 1, 0.5),
        (10, "a", 1, 1, 0.5, 0),
    )
    target = _target(1)
    digest = op.TargetBundle([target], _SOURCE).digest
    rows = list(frame.itertuples(index=False, name=None))
    winner = min(rows, key=lambda r: _reference_rank(r, 3, digest, target.key))
    assert _select(frame, target).outcomes.aligned.tolist() == [
        r[0] == winner[0] for r in rows
    ]
    monkeypatch.setattr(op, "_tie_key", lambda *args: 123)
    assert _select(frame, target).outcomes.aligned.tolist() == [
        False,
        True,
        False,
    ]


def test_rounded_prefix_collisions_and_outward_rounding():
    frame = _units((0, "a", 0, _BIG, 1, 0), (1, "a", 1, 1, 1, 0.5))
    result = _select(frame, _target(_BIG))
    assert result.outcomes.aligned.tolist() == [True, False]
    assert result.cells.floor.tolist() == [0]
    frame = _units(
        (0, "a", 1, _BIG - 2, 1, 0),
        (1, "a", 1, 3.25, 1, 0.25),
        (2, "a", 1, 7, 1, 0.5),
    )
    result = _select(frame, _target(_BIG))
    assert result.outcomes.aligned.tolist() == [True, True, False]
    assert result.cells.floor.tolist() == [1.25]
    assert result.cells.aligned_total.tolist() == [_BIG + 2]
    op.check_fidelity(result, _totals(("births", 17, "a", _BIG + 2)))
    with pytest.raises(op.AlignmentFidelityError):
        op.check_fidelity(result, _totals(("births", 17, "a", _BIG - 2)))


@settings(max_examples=12, deadline=None, derandomize=True)
@given(
    first=st.sampled_from([_TINY, 1e-300, 1.0, 1e308, float_info.max]),
    second=st.sampled_from([_TINY, 1e-300, 1.0]),
)
def test_extreme_contributions_preserve_the_exact_prefix(first, second):
    frame = _units((1, "a", 0, first, 1, 0), (2, "a", _TINY, second, 1, 0.25))
    result = _select(frame, _target(first))
    assert result.outcomes.aligned.tolist() == [True, False]
    assert result.cells.floor.tolist() == [0]
    assert result.cells.aligned_total.tolist() == [first]
    assert result.cells.maximum.tolist() == [
        float(Fraction(first) + Fraction(second))
    ]
    assert result.cells.removed_weight.tolist() == [_TINY]


def test_subnormal_decides_a_midpoint_and_maximum_is_exact():
    frame = _units((1, "a", 1, _TINY, 1, 0), (2, "a", 1, 1e308, 1, 0.25))
    result = _select(frame, _target(5e307))
    assert result.outcomes.aligned.tolist() == [True, False]
    assert result.cells.aligned_total.tolist() == [_TINY]
    assert result.cells.maximum.tolist() == [1e308]
    # The maximum rounds up to the requested amount but cannot supply it.
    frame = _units((1, "a", 1, _BIG, 1, 0), (2, "a", 1, 1.75, 1, 0.25))
    with pytest.raises(op.TargetAboveMaximum, match="short by 0.25"):
        _select(frame, _target(_BIG + 2))


def test_mixed_keys_and_amounts_preserve_units_and_signed_weight():
    year = np.uint64(_HIGH)
    frame = _units(
        (np.int64(-1), "a", -0.0, 2**64, np.float32(0.25), np.float16(0.25)),
        (np.uint64(_HIGH), "a", 1, 1, 0, 0),
    )
    target = op.Target("emigration", year, "a", 2**64, 0, unit="persons")
    adjacent = replace(target, year=_HIGH - 1, total=0)
    result = op.select_units(
        frame[_COLUMNS[::-1]],
        margin="emigration",
        year=year,
        draw_index=np.uint64(_HIGH),
        bundle=op.TargetBundle([adjacent, target], _SOURCE),
    )
    assert result.cells.year.tolist() == [_HIGH]
    assert result.outcomes.unit_id.tolist() == [-1, _HIGH]
    assert result.displaced.unit_id.tolist() == [-1]
    assert math.copysign(1, result.displaced.weight.iat[0]) == -1
    assert result.cells.aligned_total.tolist() == [2**64]
    totals = _totals(("emigration", year, "a", 2**64))
    assert op.check_fidelity(result, totals).year.tolist() == [_HIGH]


def test_weight_sum_rounds_once_in_either_order():
    frame = _units(
        *[(i, "a", w, 1, 1, i / 4) for i, w in enumerate([1e16, 1, 1])]
    )
    for units in (frame, frame.iloc[::-1]):
        result = _select(units, _target(0))
        assert result.cells.removed_weight.tolist() == [1e16 + 2]


@pytest.mark.parametrize("field", ["weight", "contribution"])
def test_refuse_when_a_sum_overflows(field):
    frame = _units((0, "a", 1, 1, 1, 0), (1, "a", 1, 1, 1, 0))
    frame[field] = float_info.max
    with pytest.raises(op.AlignmentRangeError, match="ALIGNMENT_RANGE_ERROR"):
        _select(frame, _target(0))


def test_digest_pins_hex_amounts_order_unicode_and_absence():
    first = _target(5, "a|β", 0.25)
    second = op.Target(
        "emigration", 18, "z", None, None, "missing", unit="persons"
    )
    targets = [second, first]
    bundle = op.TargetBundle(targets, _SOURCE)
    targets.clear()
    assert bundle.targets == (first, second)
    assert (
        bundle.digest
        == "7303dbd88108521b1ee5fb25f732ca89dc332ac1f86fb93554d9812dd2ba593c"
    )
    assert bundle == op.TargetBundle([first, second], _SOURCE)
    assert (
        bundle.digest
        == op.TargetBundle(
            [first, second],
            ConventionSource("different", ConventionStatus.FROZEN),
        ).digest
    )
    assert op.TargetBundle(
        [_target(-0.0, tolerance=-0.0)], _SOURCE
    ).digest == (op.TargetBundle([_target(0)], _SOURCE).digest)
    with pytest.raises(FrozenInstanceError):
        first.total = 6


@settings(max_examples=12, deadline=None, derandomize=True)
@given(
    year=st.integers(-10, _HIGH),
    label=st.text(min_size=1, max_size=6).filter(str.strip),
)
@example(year=1, label="x")
@example(year=1, label="x\0")
def test_digest_tracks_each_field(year, label):
    t = op.Target("births", year, label, 1.0, 0.0, unit="persons")
    missing = op.Target(
        "emigration", year, label, None, None, "unknown", unit="persons"
    )
    digest = op.TargetBundle([t, missing], _SOURCE).digest
    assert op.TargetBundle([missing, t], _SOURCE).digest == digest
    longer = replace(t, stratum=label + "\0")
    numpy_label = replace(t, stratum=np.str_(label + "\0"))
    assert op.TargetBundle([longer, missing], _SOURCE).digest == (
        op.TargetBundle([numpy_label, missing], _SOURCE).digest
    )
    for changed in [
        replace(t, year=year + 1),
        replace(t, stratum=label + "!"),
        longer,
        replace(t, total=math.nextafter(1.0, 2.0)),
        replace(t, tolerance=_TINY),
    ]:
        assert op.TargetBundle([changed, missing], _SOURCE).digest != digest
    assert (
        op.TargetBundle([t, replace(missing, reason="other")], _SOURCE).digest
        != digest
    )
    assert (
        op.TargetBundle([t], _SOURCE).digest
        != op.TargetBundle([replace(t, margin="emigration")], _SOURCE).digest
    )


@pytest.mark.parametrize(
    "label", ["x\0", np.str_("x\0")], ids=["python", "numpy"]
)
def test_trailing_nul_keeps_strata_distinct(label):
    frame = _units((1, "x", 1, 1, 1, 0), (2, label, 1, 1, 1, 0))
    with pytest.raises(ControlSourceUnavailable, match="missing target"):
        _select(frame, _target(0, "x"))

    result = _select(frame, _target(0, "x"), _target(1, label))
    assert result.outcomes.stratum.tolist() == ["x", "x\0"]
    assert result.outcomes.aligned.tolist() == [False, True]
    totals = _totals(("births", 17, "x", 0), ("births", 17, label, 1))
    checks = op.check_fidelity(result, totals)
    assert checks.stratum.tolist() == ["x", "x\0"]
    assert checks.status.tolist() == ["checked", "checked"]

    grid = _grid(
        ("births", 17, "x", True, None), ("births", 17, label, True, None)
    )
    before = op.complete_table(grid, _totals())
    after = op.complete_table(grid, totals)
    assert after.stratum.tolist() == ["x", "x\0"]
    assert after.total.tolist() == [0, 1]
    # Supply the caller's spelling directly to the complete-table reader too.
    before.at[1, "stratum"] = label
    record = op.compare_tables(before, after)["births"]["displacement"]
    assert record["n_intervened_rows"] == 1
    with pytest.raises(op.DisplacementGridError, match="different grids"):
        op.compare_tables(before.iloc[:1], before.iloc[1:])


@pytest.mark.parametrize("status", list(ConventionStatus))
def test_only_frozen_sources_satisfy_require_frozen(status):
    bundle = op.TargetBundle([], ConventionSource("made up", status))
    if status is ConventionStatus.FROZEN:
        bundle.require_frozen()
    else:
        with pytest.raises(ControlSourceUnavailable, match=status.value):
            bundle.require_frozen()


def test_require_target_convention_even_if_empty():
    with pytest.raises(ControlSourceUnavailable, match="ConventionSource"):
        op.TargetBundle([], None)
    with pytest.raises(ControlSourceUnavailable, match="target bundle"):
        op.select_units(
            _units(), margin="births", year=17, draw_index=0, bundle=None
        )
    assert _select(_units()).cells.empty
    assert _select(_units()).outcomes.empty


@pytest.mark.parametrize("margin", ["immigration", "deaths"])
def test_refuse_selection_and_even_unavailable_targets_for_reported_margins(
    margin,
):
    for total, reason in [(1, None), (None, "unknown")]:
        with pytest.raises(
            op.MarginNotSelectable, match="MARGIN_NOT_SELECTABLE"
        ):
            op.Target(margin, 17, "a", total, 0, reason, unit="persons")
    with pytest.raises(op.MarginNotSelectable, match=margin):
        op.select_units(
            _units(),
            margin=margin,
            year=17,
            draw_index=0,
            bundle=op.TargetBundle([], _SOURCE),
        )


@pytest.mark.parametrize(
    "edits",
    [
        {"total": -0.01},
        {"total": True},
        {"total": float("inf")},
        {"total": pd.NA},
        {"total": "5"},
        {"total": [0]},
        {"total": None},
        {"total": None, "reason": " "},
        {"total": None, "reason": 1},
        {"total": None, "reason": "missing", "tolerance": -1},
        {"tolerance": None},
        {"tolerance": -1},
        {"tolerance": math.nan},
        {"tolerance": np.bool_(False)},
        {"reason": "still a total"},
        {"stratum": " "},
        {"stratum": "\ud800"},
        {"stratum": np.array(["a"])},
        {"year": 1.0},
        {"year": True},
        {"year": 2**64},
        {"margin": "other"},
        {"margin": []},
    ],
)
def test_refuse_malformed_target(edits):
    with pytest.raises(
        op.InvalidAlignmentInput, match="INVALID_ALIGNMENT_INPUT"
    ):
        replace(_target(1), **edits)


def test_duplicate_target_and_malformed_bundle():
    with pytest.raises(op.InvalidAlignmentInput, match="duplicate target"):
        op.TargetBundle([_target(1), _target(2)], _SOURCE)
    for bad in (None, [None], {"a": 2}, "a"):
        with pytest.raises(op.InvalidAlignmentInput):
            op.TargetBundle(bad, _SOURCE)
    with pytest.raises(op.AlignmentRangeError):
        _target(_BIG + 1)


@pytest.mark.parametrize(
    "field,bad",
    [
        ("draw_index", -1),
        ("draw_index", 1.0),
        ("draw_index", np.bool_(True)),
        ("year", 17.0),
        ("year", pd.NA),
        ("margin", np.array(["births"])),
    ],
)
def test_invalid_coordinates(field, bad):
    kwargs = dict(
        draw_index=3,
        year=17,
        margin="births",
        bundle=op.TargetBundle([], _SOURCE),
    )
    kwargs[field] = bad
    with pytest.raises(op.InvalidAlignmentInput):
        op.select_units(_units(), **kwargs)


@pytest.mark.parametrize(
    "field,bad",
    [
        ("unit_id", 1.0),
        ("unit_id", True),
        ("unit_id", np.timedelta64(1, "D")),
        ("unit_id", -(2**63) - 1),
        ("stratum", " "),
        ("stratum", pd.NA),
        ("weight", False),
        ("weight", -1),
        ("weight", np.nan),
        ("weight", 10**500),
        ("contribution", np.bool_(True)),
        ("contribution", -_TINY),
        ("probability", -_TINY),
        ("probability", math.nextafter(1, math.inf)),
        ("uniform", -_TINY),
        ("uniform", 1.0),
        ("uniform", np.inf),
        ("probability", "0.5"),
        ("contribution", np.array(1)),
        ("uniform", [0]),
        ("weight", pd.NA),
        ("unit_id", None),
        ("stratum", {"a": 1}),
    ],
)
def test_validate_individual_candidate_cells_before_comparing(field, bad):
    frame = _units((1, "a", 1, 1, 1, 0), (2, "b", 1, 1, 1, 0))
    frame.at[1, field] = bad
    with pytest.raises(op.InvalidAlignmentInput):
        _select(frame)


def test_refuse_bad_frame_or_duplicate_unit_even_across_strata():
    frame = _units((1, "a", 1, 1, 1, 0), (np.uint64(1), "b", 1, 1, 1, 0))
    with pytest.raises(op.InvalidAlignmentInput, match="duplicate unit"):
        _select(frame)
    for bad in (
        None,
        frame.drop(columns="weight"),
        frame.assign(unaligned=False),
        frame.rename(columns={"uniform": "probability"}),
        frame.rename(columns={"weight": 5}),
    ):
        with pytest.raises(op.InvalidAlignmentInput, match="columns"):
            _select(bad)
    frame.at[1, "weight"] = _BIG + 1
    with pytest.raises(op.AlignmentRangeError):
        _select(frame)


def test_refuse_uncovered_stratum_or_impossible_target_with_diagnostics():
    frame = _units((1, "a", 1, 9, 0, 0), (2, "a", 1, 2.75, 1, 0))
    with pytest.raises(ControlSourceUnavailable, match="missing target"):
        _select(frame, _target(0, "typo"))
    for units, maximum in [(frame, "2.75"), (_units(), "0.0")]:
        with pytest.raises(op.TargetAboveMaximum) as error:
            _select(units, _target(3.25, tolerance=10))
        assert str(error.value) == (
            "TARGET_ABOVE_MAXIMUM: ('births', 17, 'a') target 3.25 "
            f"exceeds maximum {maximum}"
        )


def test_fidelity_is_inclusive_two_sided_and_requires_complete_targets():
    result = _select(_units((1, "a", 1, 5, 1, 0)), _target(4, tolerance=0.5))
    assert result.cells.floor.tolist() == [1]
    for value in [2.5, 5.5]:
        supplied = _totals(("births", 17, "a", value))
        saved = supplied.copy(deep=True)
        checks = op.check_fidelity(result, supplied)
        assert_frame_equal(saved, supplied)
        supplied["total"] = -1
        assert checks.total.tolist() == [value]
    for value in [math.nextafter(2.5, 0), math.nextafter(5.5, 6)]:
        with pytest.raises(op.AlignmentFidelityError, match="beyond floor"):
            op.check_fidelity(result, _totals(("births", 17, "a", value)))
    with pytest.raises(op.AlignmentFidelityError, match="missing total"):
        op.check_fidelity(result, _totals())
    row = ("births", 17, "a", 4)
    for table in (
        _totals(row, row),
        _totals(row, ("births", 18, "a", 4)),
        _totals(("births", 17, "a", True)),
    ):
        with pytest.raises(op.InvalidAlignmentInput):
            op.check_fidelity(result, table)
    with pytest.raises(op.InvalidAlignmentInput):
        op.check_fidelity(None, _totals())


@settings(max_examples=4, deadline=None, derandomize=True)
@given(tiny=st.floats(min_value=_TINY, max_value=2**-54))
@example(tiny=_TINY)
def test_fidelity_never_rounds_the_limit_up_or_overflows(tiny):
    # The exact floor is 1 minus tiny. Only the published floor rounds to 1.
    frame = _units((1, "s", 1, tiny, 1, 0), (2, "s", 1, 3, 1, 0.5))
    target = op.Target("births", 1, "s", 1, 0, unit="persons")
    result = _select(frame, target, year=1, draw_index=0)
    assert result.cells.floor.tolist() == [1]
    assert result.cells.aligned_total.tolist() == [tiny]
    with pytest.raises(op.AlignmentFidelityError, match="beyond floor"):
        op.check_fidelity(result, _totals((*target.key, 0)))

    # Both sides of the comparison round to 2**53 + 4 in binary64.
    result = _select(_units((1, "a", 1, 10, 1, 0)), _target(3, tolerance=_BIG))
    with pytest.raises(op.AlignmentFidelityError):
        op.check_fidelity(result, _totals(("births", 17, "a", _BIG + 8)))
    frame = _units((1, "a", 1, float_info.max, 1, 0))
    result = _select(frame, _target(1e307, tolerance=float_info.max))
    op.check_fidelity(result, _totals(("births", 17, "a", float_info.max)))


def test_only_available_cells_reach_the_sealed_reporter(monkeypatch):
    grid = _grid(
        ("births", 7, "a", True, None),
        ("births", 7, "b", False, "unknown"),
        ("births", 8, "b", True, None),
        ("deaths", 7, "b", True, None),
        ("emigration", 8, "a", True, None),
        ("immigration", 7, "a", False, "no source"),
    )
    before = op.complete_table(
        grid, _totals(("births", 7, "a", 2), ("emigration", 8, "a", 0))
    )
    after = op.complete_table(
        grid.iloc[::-1],
        _totals(
            ("births", 8, "b", 3),
            ("deaths", 7, "b", 6),
            ("emigration", 8, "a", 8),
        ),
    )
    assert before.known_zero.tolist() == [
        False,
        False,
        True,
        True,
        True,
        False,
    ]
    assert before.total.tolist() == [2, pd.NA, 0, 0, 0, pd.NA]
    assert before.available.tolist() == grid.available.tolist()
    calls = []
    sealed = op.build_alignment_displacement

    def observe(left, right, **kwargs):
        assert tuple(kwargs["key_columns"]) == tuple(_KEYS)
        assert tuple(kwargs["value_columns"]) == ("total",)
        if left is None:
            assert right is None
            calls.append(None)
        else:
            assert_frame_equal(left[_KEYS], right[_KEYS])
            assert left.margin.nunique() == 1
            assert not left.total.isna().any() and not right.total.isna().any()
            calls.append(
                (
                    left.margin.iat[0],
                    left.stratum.tolist(),
                    left.total.tolist(),
                    right.total.tolist(),
                )
            )
        return sealed(left, right, **kwargs)

    monkeypatch.setattr(op, "build_alignment_displacement", observe)
    result = op.compare_tables(before, after)
    assert calls == [
        ("births", ["a", "b"], [2, 0], [0, 3]),
        ("deaths", ["b"], [0], [6]),
        ("emigration", ["a"], [0], [8]),
        None,
    ]
    assert set(result) == set(grid.margin)
    for name, maximum in [
        ("births", 3),
        ("deaths", 6),
        ("emigration", 8),
        ("immigration", None),
    ]:
        records = result[name]
        record = records["displacement"]
        assert records["corridor_status"] == "not_available"
        assert record["gated"] is False
        assert record["scored_path"] == "unaligned"
        assert record["alignment_path"] == "report_only"
        assert record["maximum_alignment_displacement"] == maximum
        unavailable = records["unavailable"]
        expected = before[(before.margin == name) & ~before.available]
        assert_frame_equal(unavailable, expected.reset_index(drop=True))
    assert result["births"]["displacement"]["n_intervened_rows"] == 2
    assert result["births"]["displacement"]["per_year_maximum"] == [
        {"year": 7, "maximum": 2, "by_field": {"total": 2}},
        {"year": 8, "maximum": 3, "by_field": {"total": 3}},
    ]
    assert result["immigration"]["displacement"]["status"] == "not_computed"
    assert result["immigration"]["displacement"]["n_intervened_rows"] is None


@settings(max_examples=12, deadline=None, derandomize=True)
@given(
    cells=st.dictionaries(
        st.integers(0, 6).map(str), st.booleans(), min_size=1
    ),
    amount=st.sampled_from([0.0, _TINY, 2.75, float_info.max]),
    margin=st.sampled_from(["births", "emigration", "immigration", "deaths"]),
    missing=st.sampled_from([None, pd.NA, np.nan]),
)
@example(cells={"s": True}, amount=0, margin="births", missing=np.nan)
def test_known_zeros_and_unavailable_never_mix_or_alias(
    cells, amount, margin, missing
):
    available = list(cells.values())
    grid = _grid(
        *[
            (margin, 1, label, flag, missing if flag else "absent")
            for label, flag in cells.items()
        ]
    )
    totals = _totals(
        *[(margin, 1, label, amount) for label, flag in cells.items() if flag]
    )
    inputs = [grid, totals]
    saved = [t.copy(deep=True) for t in inputs]
    before = op.complete_table(grid, _totals())
    after = op.complete_table(grid, totals)
    assert before.known_zero.tolist() == available
    assert before.total.tolist() == [0 if a else pd.NA for a in available]
    assert after.known_zero.tolist() == [a and amount == 0 for a in available]
    assert after.total.isna().tolist() == [not a for a in available]
    assert before.total.isna().tolist() == [not a for a in available]
    before_copy, after_copy = before.copy(deep=True), after.copy(deep=True)
    report = op.compare_tables(before, after)[margin]
    expected = amount if any(available) else None
    assert report["displacement"]["maximum_alignment_displacement"] == expected
    assert report["unavailable"].stratum.tolist() == sorted(
        label for label, flag in cells.items() if not flag
    )
    assert report["unavailable"].total.isna().all()
    report["unavailable"]["reason"] = "mutated"
    for old, new in zip(saved, inputs, strict=True):
        assert_frame_equal(old, new)
    grid["reason"] = "changed"
    totals["total"] = 42
    assert_frame_equal(before, before_copy)
    assert_frame_equal(after, after_copy)


def test_large_integer_years_survive_the_sealed_merge():
    years = [_HIGH, _HIGH - 1, _BIG + 1, _BIG, -3]
    grid = _grid(*[("deaths", y, "a", True, None) for y in years])
    totals = _totals(*[("deaths", y, "a", i) for i, y in enumerate(years)])
    empty = op.complete_table(grid, _totals())
    filled = op.complete_table(grid.iloc[::-1], totals)
    assert empty.year.tolist() == years
    record = op.compare_tables(empty, filled)["deaths"]["displacement"]
    assert [
        (r["year"], r["maximum"]) for r in record["per_year_maximum"]
    ] == sorted((year, i) for i, year in enumerate(years))
    assert (
        op.compare_tables(
            op.complete_table(_grid(), _totals()),
            op.complete_table(_grid(), _totals()),
        )
        == {}
    )


def test_grid_refuses_duplicate_outside_unavailable_and_malformed_rows():
    cell = ("emigration", 7, "a", False, "missing")
    grid = _grid(cell)
    row = ("emigration", 7, "a", 0)
    for bad in [row, ("emigration", 8, "a", 0)]:
        with pytest.raises(
            op.DisplacementGridError, match="DISPLACEMENT_GRID_ERROR"
        ):
            op.complete_table(grid, _totals(bad))
    with pytest.raises(op.DisplacementGridError, match="duplicate grid"):
        op.complete_table(_grid(cell, cell), _totals())
    with pytest.raises(op.InvalidAlignmentInput, match="duplicate total"):
        op.complete_table(grid, _totals(row, row))
    with pytest.raises(op.DisplacementGridError, match="has a reason"):
        op.complete_table(_grid((*cell[:3], True, "why")), _totals())
    for bad in [
        (*cell[:3], 1, None),
        (*cell[:3], pd.NA, None),
        (*cell[:3], False, None),
        (*cell[:3], False, " "),
        (*cell[:3], False, np.array(["bad"])),
        ("x", *cell[1:]),
        (cell[0], True, *cell[2:]),
        (*cell[:2], [], *cell[3:]),
    ]:
        with pytest.raises(op.InvalidAlignmentInput):
            op.complete_table(_grid(bad), _totals())
    for bad in (-1, True, "0", math.nan, np.inf, pd.NA):
        with pytest.raises(op.InvalidAlignmentInput):
            op.complete_table(grid, _totals((*cell[:3], bad)))


def test_both_complete_tables_must_agree_on_grid_and_reasons():
    grid = _grid(
        ("births", 17, "a", False, "gap"), ("births", 17, "b", True, None)
    )
    table = op.complete_table(grid, _totals())
    changed = grid.copy()
    changed.loc[0, ["available", "reason"]] = [True, None]
    for bad in [
        table.iloc[:1],
        table.assign(year=18),
        table.assign(reason=["different", None]),
        op.complete_table(changed, _totals()),
        pd.concat([table, table], ignore_index=True),
    ]:
        with pytest.raises(op.DisplacementGridError):
            op.compare_tables(table, bad)
        with pytest.raises(op.DisplacementGridError):
            op.compare_tables(bad, table)


@pytest.mark.parametrize(
    "field,values,refusal",
    [
        ("known_zero", [True, True], op.DisplacementGridError),
        ("known_zero", [False, False], op.DisplacementGridError),
        ("known_zero", [0, 1], op.InvalidAlignmentInput),
        ("available", [False, 1], op.InvalidAlignmentInput),
        ("total", [0, 0], op.DisplacementGridError),
        ("total", [None, None], op.InvalidAlignmentInput),
        ("total", [None, 4], op.DisplacementGridError),
        ("total", [None, [0]], op.InvalidAlignmentInput),
    ],
)
def test_complete_table_markers_must_match_values(field, values, refusal):
    table = op.complete_table(
        _grid(
            ("births", 17, "a", False, "gap"), ("births", 17, "b", True, None)
        ),
        _totals(),
    )
    table[field] = pd.Series(values, dtype=object)
    with pytest.raises(refusal):
        op.compare_tables(table, table.copy())


def _imports_alignment(source):
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or "", *(alias.name for alias in node.names)]
        else:
            continue
        if any("alignment" in name.split(".") for name in names):
            return True
    return False


def test_no_other_open_population_module_imports_alignment():
    """Protect the unaligned facade (docs/design/open_population.md:63,460)."""
    module = Path(op.__file__)
    for path in module.parent.iterdir():
        if path.suffix == ".py" and path != module:
            assert not _imports_alignment(
                path.read_text(encoding="utf-8")
            ), path.name
    for source in [
        "import populace_dynamics.open_population.alignment as a",
        "from . import alignment as a",
        "from .alignment import select_units",
        "def run():\n    from populace_dynamics.open_population import alignment",
    ]:
        assert _imports_alignment(source)
