"""Invented schedule ownership examples and design §7 identity properties."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st
from pandas.testing import assert_frame_equal

from populace_dynamics.engine.entrant_schedule import (
    build_entrant_schedule,
    validate_projection_allocator,
)
from populace_dynamics.engine.loop import (
    SCHEDULED_ENTRIES_KEY,
    PeriodModules,
    SyntheticPersonIdAllocator,
)
from populace_dynamics.engine.steps import advance_age
from populace_dynamics.open_population.errors import IdOrStreamCollision
from populace_dynamics.open_population.exits import no_marital_transitions
from populace_dynamics.open_population.gates import GateRunRequest, run_gate
from populace_dynamics.open_population.schedule import (
    ScheduleIntegerLoss,
    _check_integers,
    prepare_scheduled_entries,
)


def _initial():
    return pd.DataFrame({"person_id": [1, 2], "year": 2025, "weight": 1.0})


def _donor():
    return pd.DataFrame(
        {
            "person_id": [701, 702],
            "weight": [1.0, 3.0],
            "entry_age": [25, 30],
            "is_female": [True, False],
            "source_year": 2024,
            "peinusyr": 1,
            "prcitshp": 4,
            "penatvty": 100,
            "foreign_born": [True, True],
        }
    )


@settings(max_examples=20, deadline=None)
@given(controls=st.lists(st.integers(0, 5), min_size=1, max_size=5))
def test_schedule_uses_the_exact_owned_allocator_without_reusing_ids(controls):
    """Design §§2.3 and 7: all future additions precede the birth cursor."""
    given_allocator = []

    def build(allocator):
        given_allocator.append(allocator)
        return build_entrant_schedule(
            _donor(),
            {
                2026 + index: control / 1000
                for index, control in enumerate(controls)
            },
            allocator=allocator,
        )

    metadata = prepare_scheduled_entries(
        _initial(), schedule_builder=build, reserved_real_ids=[900]
    )
    allocator = metadata["synthetic_id_allocator"]
    assert given_allocator == [allocator]
    assert allocator.reserved_real_ids == frozenset({900})
    validate_projection_allocator(_initial()["person_id"], metadata)
    scheduled = metadata[SCHEDULED_ENTRIES_KEY]
    ids = []
    for year, cohort in scheduled.items():
        ids.extend(cohort["person_id"])
        assert set(cohort["entry_kind"]) == {"immigrant_cohort"}
        assert set(cohort["entry_year"]) == {year}
        assert set(cohort["year"]) == {year - 1}
    assert len(ids) == 2 * sum(control > 0 for control in controls)
    assert len(set(ids)) == len(ids)
    assert set(allocator.allocate(3)).isdisjoint({1, 2, *ids})


def test_prebuilt_frames_are_copied_and_the_birth_cursor_skips_them():
    frame = pd.DataFrame(
        {"person_id": [101, 100], "year": 2025, "weight": 2.0}
    )
    before = frame.copy(deep=True)
    metadata = prepare_scheduled_entries(
        _initial(), frames={2026: frame}, reserved_real_ids=()
    )
    assert_frame_equal(frame, before)
    assert metadata["synthetic_id_allocator"].next_id == 102
    cohort = metadata[SCHEDULED_ENTRIES_KEY][2026]
    assert cohort["person_id"].tolist() == [100, 101]
    assert cohort["entry_kind"].tolist() == ["immigrant_cohort"] * 2
    assert cohort["entry_year"].tolist() == [2026] * 2


def test_validator_receives_the_exact_returned_metadata(monkeypatch):
    calls = []

    def validate(ids, metadata):
        calls.append(metadata)
        validate_projection_allocator(ids, metadata)

    monkeypatch.setattr(
        "populace_dynamics.open_population.schedule.validate_projection_allocator",
        validate,
    )
    original = {"scenario": "invented"}
    metadata = prepare_scheduled_entries(
        _initial(), metadata=original, reserved_real_ids=()
    )
    assert calls[0] is metadata
    assert original == {"scenario": "invented"}


@pytest.mark.parametrize(
    "key", [SCHEDULED_ENTRIES_KEY, "synthetic_id_allocator"]
)
def test_metadata_cannot_smuggle_a_separate_schedule_or_allocator(key):
    with pytest.raises(IdOrStreamCollision, match="ID_OR_STREAM_COLLISION"):
        prepare_scheduled_entries(
            _initial(), metadata={key: None}, reserved_real_ids=()
        )


def test_builder_cannot_substitute_a_separate_allocator():
    def build(allocator):
        separate = SyntheticPersonIdAllocator(3)
        return build_entrant_schedule(
            _donor(), {2026: 0.001}, allocator=separate
        )

    with pytest.raises(IdOrStreamCollision, match="projection allocator"):
        prepare_scheduled_entries(
            _initial(), schedule_builder=build, reserved_real_ids=()
        )


@pytest.mark.parametrize("ids", [[1], [3, 3]])
def test_repeated_initial_or_scheduled_ids_are_named_collisions(ids):
    frames = {
        2026: pd.DataFrame({"person_id": ids, "year": 2025, "weight": 1.0})
    }
    with pytest.raises(IdOrStreamCollision, match="ID_OR_STREAM_COLLISION"):
        prepare_scheduled_entries(
            _initial(), frames=frames, reserved_real_ids=()
        )


def test_prebuilt_entrant_cannot_take_a_reserved_real_id():
    frame = pd.DataFrame({"person_id": [100], "year": 2025, "weight": 1.0})
    with pytest.raises(IdOrStreamCollision, match="reserved real IDs"):
        prepare_scheduled_entries(
            _initial(), frames={2026: frame}, reserved_real_ids=[100]
        )


def _gate(opening, frames, *, refuse=False):
    def unchanged(frame, *args):
        if refuse:
            pytest.fail("projection started before the join check")
        return frame

    modules = PeriodModules(
        unchanged, advance_age, no_marital_transitions, *[unchanged] * 5
    )
    return run_gate(
        opening,
        modules,
        GateRunRequest(max(frames)),
        scheduled_entries=frames,
        reserved_real_ids=(),
    ).projection.panel


@pytest.mark.parametrize("later_object", [False, True])
def test_later_cohort_can_round_an_earlier_entrants_integer(later_object):
    opening = _initial().assign(age=8, tag=1)
    first = opening.iloc[:1].assign(person_id=3, tag=2**53 + 1)
    second = first.assign(person_id=4, year=2026).drop(columns="tag")
    frames = {2027: second, 2026: first}
    if later_object:
        frames[2028] = first.assign(
            person_id=5, year=2027, tag=pd.Series(["text"], dtype=object)
        )
    with pytest.raises(
        ScheduleIntegerLoss, match="SCHEDULE_INTEGER_LOSS.*tag.*3"
    ):
        _gate(opening, frames, refuse=True)


def test_object_integer_check_uses_exact_values():
    """Keep the original integer boxed even if pandas boxes the result too."""
    original = _initial()
    original["tag"] = pd.Series([None, np.uint64(2**63 + 1)], dtype=object)
    rounded = original.astype({"tag": "float64"}).astype({"tag": object})
    with pytest.raises(ScheduleIntegerLoss, match="tag.*2"):
        _check_integers(original, rounded)


@st.composite
def _stored_value(draw):
    dtype = draw(
        st.sampled_from(
            [
                None,
                "int64",
                "Int64",
                "uint64",
                "UInt64",
                "float64",
                "Float64",
                "object",
            ]
        )
    )
    if dtype is None:
        return None
    limit = 2**63 - 1 if dtype in ("int64", "Int64") else 2**63 + 3
    center = draw(st.sampled_from([2, 2**53, 2**63]))
    return dtype, draw(st.integers(center - 2, min(center + 3, limit)))


@settings(max_examples=36, deadline=None, derandomize=True)
@given(left=_stored_value(), right=_stored_value())
@example(left=("int64", 2**53 + 1), right=None)
@example(left=("int64", 7), right=None)
@example(left=None, right=("Int64", 2**53 + 1))
@example(left=("uint64", 2**63 + 1), right=("Int64", 3))
@example(left=("object", 2**63 + 1), right=("float64", 1))
@example(left=("Float64", 1), right=("UInt64", 2**63 + 1))
def test_gate_preserves_integers_or_refuses_a_lossy_join(left, right):
    """Compare both sides with the actual join at engine/loop.py:281–283."""
    opening = _initial().iloc[:1].assign(age=8)
    entrant = opening.assign(person_id=2)
    integers = {}
    for frame, stored in ((opening, left), (entrant, right)):
        if stored is not None:
            dtype, value = stored
            frame["tag"] = pd.Series([value], dtype=dtype)
            if "float" not in dtype.lower():
                integers[int(frame.person_id.iloc[0])] = value
    joined = pd.concat([opening, entrant], ignore_index=True, sort=False)
    if any(int(joined.tag.iloc[i - 1]) != v for i, v in integers.items()):
        with pytest.raises(
            ScheduleIntegerLoss, match="SCHEDULE_INTEGER_LOSS.*tag"
        ):
            _gate(opening, {2026: entrant}, refuse=True)
    else:
        panel = _gate(opening, {2026: entrant})
        assert panel.person_id.tolist() == [1, 1, 2]
        for person, value in integers.items():
            assert all(
                int(v) == value
                for v in panel.loc[panel.person_id == person, "tag"]
            )
