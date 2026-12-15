"""Invented newborn packets, parent states and design §7 properties."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, fields, replace
from decimal import Decimal
from fractions import Fraction
from functools import partial
from types import MappingProxyType

import numpy as np
import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pandas.testing import assert_frame_equal

from populace_dynamics.cola_track_a.adapters import widowhood_marital_step
from populace_dynamics.data.transitions import MaritalPanel
from populace_dynamics.engine.accounting import PopulationEventKind
from populace_dynamics.engine.loop import (
    MaritalStepResult,
    PeriodContext,
    PeriodModules,
    SyntheticPersonIdAllocator,
)
from populace_dynamics.engine.rng import (
    ProjectionModule,
    ProjectionRNGRegistry,
)
from populace_dynamics.engine.steps import (
    AgeSexMortalityModel,
    advance_age,
    apply_mortality,
    materialize_maternal_births,
)
from populace_dynamics.open_population import newborn as newborn_module
from populace_dynamics.open_population.births import BirthEntryAdapter
from populace_dynamics.open_population.conventions import (
    BIRTH_ORDER_COLUMN,
    FOREIGN_BORN_COLUMN,
    NEWBORN_SEX_STREAM_TAG,
    OUT_OF_DOMAIN_COLUMNS,
    PARITY_COLUMN,
    SECOND_PARENT_COLUMN,
    SECOND_PARENT_UNLINKED_COLUMN,
    SPOUSE_ABROAD_COLUMN,
    ConventionSource,
    ConventionStatus,
)
from populace_dynamics.open_population.errors import (
    AccountingIdentityError,
    ControlSourceUnavailable,
    IdOrStreamCollision,
)
from populace_dynamics.open_population.events import EventLedger
from populace_dynamics.open_population.gates import GateRunRequest, run_gate
from populace_dynamics.open_population.newborn import (
    NEWBORN_G_FIELDS,
    NEWBORN_G_WORKER_LINKS,
    UNLINKED_PARTNER_OUTSIDE_ROSTER,
    UNLINKED_PARTNER_UNKNOWN,
    UNLINKED_REASONS,
    UNLINKED_UNPARTNERED,
    NewbornPacketRefused,
    NewbornPacketStep,
    SexRatioPin,
    _integers,
    _integers_by_value,
    append_newborn_packet,
    read_second_parents,
)
from populace_dynamics.open_population.streams import DirectRNGStreams

YEAR = 2026
MOTHERS = (11, 22, 33)
PERSONS = (*MOTHERS, 44, 55)


def _source(status=ConventionStatus.INVENTED):
    return ConventionSource("invented newborn convention", status)


def _pin(share=0.37, status=ConventionStatus.INVENTED):
    return SexRatioPin(share, _source(status))


def _frame():
    return pd.DataFrame(
        {
            "person_id": pd.Series(PERSONS, dtype="Int64"),
            "year": pd.Series([YEAR] * 5, dtype="Int64"),
            "age": pd.Series([27, 31, 35, 29, 34], dtype="Int64"),
            "birth_year": pd.Series(
                [1999, 1995, 1991, 1997, 1992], dtype="Int64"
            ),
            "sex": ["female", "female", "female", "female", "male"],
            "household_id": pd.Series(
                [101, 102, 103, 101, 102], dtype="Int64"
            ),
            "weight": [1.25, 2.5, 3.75, 1.25, 2.5],
            "start_weight": [1.0, 2.0, 3.0, 1.0, 2.0],
            "invented_state": ["a", "b", "c", "d", "e"],
        }
    )


def _births(mothers=MOTHERS, *, year=YEAR, orders=None):
    mothers = list(mothers)
    return pd.DataFrame(
        {
            "parent_person_id": pd.Series(mothers, dtype="Int64"),
            "birth_year": pd.Series([year] * len(mothers), dtype="Int64"),
            "birth_order": pd.Series(
                orders if orders is not None else [1] * len(mothers),
                dtype="Int64",
            ),
        }
    )


def _state():
    return pd.DataFrame(
        {
            "person_id": pd.Series(MOTHERS, dtype="Int64"),
            "spouse_person_id": pd.Series([44, pd.NA, pd.NA], dtype="Int64"),
            "partner_person_id": pd.Series([pd.NA, 55, pd.NA], dtype="Int64"),
            "marital_status": ["married", "partnered", pd.NA],
        }
    )


def _marital(births=None, state=None):
    return MaritalStepResult(
        sim_years=_state() if state is None else state,
        births=_births() if births is None else births,
    )


def _context(*, draw=0, registry=DirectRNGStreams, start=100):
    return PeriodContext(
        period_index=1,
        year=YEAR,
        draw_index=draw,
        metadata={"synthetic_id_allocator": SyntheticPersonIdAllocator(start)},
        rng_registry=registry(draw, 3),
        person_ordinals={
            person: index for index, person in enumerate(PERSONS)
        },
    )


def _append(frame=None, births=None, context=None, marital=None, **kwargs):
    frame = _frame() if frame is None else frame
    births = _births() if births is None else births
    context = _context() if context is None else context
    marital = _marital(births) if marital is None else marital
    return append_newborn_packet(
        frame,
        births,
        context,
        marital,
        np.random.default_rng(123),
        sex_ratio=kwargs.pop("sex_ratio", _pin()),
        **kwargs,
    )


def _canonical(frame):
    return frame.sort_values("person_id").reset_index(drop=True)


def _assert_packet_refused(
    frame=None, births=None, *, marital=None, match="NEWBORN_PACKET_REFUSED"
):
    """Check the named packet refusal before any child consumes an ID."""
    context = _context()
    with pytest.raises(NewbornPacketRefused, match=match):
        _append(frame, births, context, marital)
    assert context.synthetic_id_allocator.next_id == 100


def _children(frame):
    return frame.loc[frame["synthetic_entry"].fillna(False)].reset_index(
        drop=True
    )


def _assert_parent(result, mother, *, link=None, reason=None):
    actual_link, actual_reason = result[mother]
    if link is None:
        assert pd.isna(actual_link)
        assert actual_reason == reason
    else:
        assert type(actual_link) is int
        assert actual_link == int(link)
        assert pd.isna(actual_reason)


def test_registered_unlinked_reasons_and_g_field_contract():
    from populace_dynamics.track_b.gross_benefits import Beneficiary, Role

    assert UNLINKED_REASONS == frozenset(
        {"unpartnered_mother", "partner_outside_roster", "partner_unknown"}
    )
    assert NEWBORN_G_FIELDS == {
        "person_id": "beneficiary_id",
        "birth_year": "birth_year",
    }
    assert set(NEWBORN_G_FIELDS.values()) <= {
        field.name for field in fields(Beneficiary)
    }
    assert NEWBORN_G_WORKER_LINKS == (
        "parent_person_id",
        SECOND_PARENT_COLUMN,
    )
    assert Role.CHILD.value == "child"


@pytest.mark.parametrize(
    "share",
    [
        0,
        1,
        -0.1,
        1.1,
        np.nan,
        np.inf,
        -np.inf,
        True,
        False,
        np.bool_(True),
        "0.4",
        None,
    ],
)
def test_sex_ratio_refuses_invalid_shares(share):
    with pytest.raises(ValueError):
        SexRatioPin(share, _source())


@pytest.mark.parametrize("source", [None, "invented", object()])
def test_sex_ratio_requires_a_convention_source(source):
    with pytest.raises(TypeError):
        SexRatioPin(0.37, source)


@pytest.mark.parametrize("share", [Fraction(3, 8), np.float32(0.375)])
def test_sex_ratio_stores_an_exact_float(share):
    pin = SexRatioPin(share, _source())
    assert type(pin.share_male) is float
    assert pin.share_male == 0.375


@pytest.mark.parametrize("status", list(ConventionStatus))
def test_each_source_status_can_be_supplied_but_only_frozen_can_be_required(
    status,
):
    step = NewbornPacketStep(_pin(status=status))
    if status is ConventionStatus.FROZEN:
        assert step.require_frozen() is None
    else:
        with pytest.raises(
            ControlSourceUnavailable, match="CONTROL_SOURCE_UNAVAILABLE"
        ):
            step.require_frozen()


def test_pin_is_required_at_both_entry_points():
    context = _context()
    with pytest.raises(TypeError):
        NewbornPacketStep()
    with pytest.raises(TypeError):
        append_newborn_packet(
            _frame(),
            _births(),
            context,
            _marital(),
            np.random.default_rng(0),
        )
    assert context.synthetic_id_allocator.next_id == 100
    with pytest.raises(TypeError):
        NewbornPacketStep(None)
    for births in (_births(), pd.DataFrame()):
        with pytest.raises(TypeError):
            _append(births=births, context=context, sex_ratio=None)
        assert context.synthetic_id_allocator.next_id == 100


@settings(max_examples=10, deadline=None, derandomize=True)
@given(
    share=st.floats(
        min_value=0.001, max_value=0.999, allow_nan=False, allow_infinity=False
    )
)
def test_every_admissible_invented_share_remains_an_explicit_input(share):
    pin = SexRatioPin(share, _source())
    assert pin.share_male == share
    assert NewbornPacketStep(pin).sex_ratio is pin


@pytest.mark.parametrize("kind", ["column", "duplicate"])
def test_parent_reader_needs_a_roster_with_unique_identifiers(kind):
    frame = _frame()
    if kind == "column":
        frame = frame.drop(columns=["person_id"])
    else:
        frame.loc[1, "person_id"] = 11
    with pytest.raises(NewbornPacketRefused, match="NEWBORN_PACKET_REFUSED"):
        read_second_parents(frame, [11], _marital())
    _assert_packet_refused(frame, _births([11]))


def test_parent_reader_refuses_a_mother_off_the_roster():
    with pytest.raises(NewbornPacketRefused, match="NEWBORN_PACKET_REFUSED"):
        read_second_parents(_frame(), [999], _marital())
    _assert_packet_refused(births=_births([999]))


def test_parent_reader_missing_row_and_empty_state_are_unknown():
    frame = _frame()
    result = read_second_parents(
        frame, MOTHERS, _marital(state=pd.DataFrame())
    )
    for mother in MOTHERS:
        _assert_parent(result, mother, reason=UNLINKED_PARTNER_UNKNOWN)
    state = _state().loc[lambda row: row["person_id"] != 11]
    _assert_parent(
        read_second_parents(frame, [11], _marital(state=state)),
        11,
        reason=UNLINKED_PARTNER_UNKNOWN,
    )


@pytest.mark.parametrize(
    "spouse,partner", [(44, pd.NA), (pd.NA, 44), (44, 44)]
)
def test_parent_reader_uses_the_authoritative_spouse_or_partner_of_any_sex(
    spouse, partner
):
    frame = _frame()
    frame["spouse_person_id"] = 55
    state = pd.DataFrame(
        {
            "person_id": [11],
            "spouse_person_id": [spouse],
            "partner_person_id": [partner],
        }
    )
    result = read_second_parents(frame, [11], _marital(state=state))
    _assert_parent(result, 11, link=44)


@pytest.mark.parametrize(
    "kind", ["duplicate", "dated_duplicate", "conflict", "self"]
)
def test_parent_reader_refuses_ambiguous_or_self_parent_state(kind):
    state = pd.DataFrame({"person_id": [11], "spouse_person_id": [44]})
    if kind in {"duplicate", "dated_duplicate"}:
        state = pd.concat([state, state], ignore_index=True)
        if kind == "dated_duplicate":
            state["year"] = YEAR
    elif kind == "conflict":
        state["partner_person_id"] = 55
    else:
        state["spouse_person_id"] = 11
    with pytest.raises(NewbornPacketRefused, match="NEWBORN_PACKET_REFUSED"):
        read_second_parents(_frame(), [11], _marital(state=state))
    _assert_packet_refused(births=_births([11]), marital=_marital(state=state))


def test_parent_reader_counts_only_the_birth_year_of_a_dated_state():
    state = pd.DataFrame(
        {
            "person_id": [11, 11, 22, 33],
            "year": [YEAR - 1, YEAR, YEAR - 1, YEAR + 1],
            "spouse_person_id": pd.Series([55, 44, 55, pd.NA], dtype="Int64"),
        }
    )
    result = read_second_parents(_frame(), [11, 22], _marital(state=state))
    _assert_parent(result, 11, link=44)
    _assert_parent(result, 22, reason=UNLINKED_PARTNER_UNKNOWN)


@settings(max_examples=4, deadline=None, derandomize=True)
@given(future=st.integers(1, 20))
def test_an_unrelated_future_state_row_cannot_hide_a_current_spouse(future):
    state = pd.DataFrame(
        {
            "person_id": pd.Series([11, 22], dtype="Int64"),
            "year": pd.Series([YEAR, YEAR + future], dtype="Int64"),
            "spouse_person_id": pd.Series([44, 55], dtype="Int64"),
        }
    )
    births = _births([11])
    actual = _append(births=births, marital=_marital(births, state))
    assert actual[SECOND_PARENT_COLUMN].iloc[-1] == 44
    assert pd.isna(actual[SECOND_PARENT_UNLINKED_COLUMN].iloc[-1])


def _mixed_numeric_parent_state(dtype, offset=0, column="spouse_person_id"):
    large = 2**53 + offset * 2
    frame = _frame()
    frame["person_id"] = pd.Series([11, 22, 33, large, large + 1], dtype=dtype)
    state = pd.DataFrame(
        {
            "person_id": pd.Series([11], dtype=dtype),
            "year": pd.Series([YEAR], dtype=dtype),
            column: pd.Series([large + 1], dtype=dtype),
            "invented_duration": [0.25],
        }
    )
    return frame, state


@pytest.mark.parametrize("dtype", ["int64", "Int64"])
@pytest.mark.parametrize("column", ["spouse_person_id", "partner_person_id"])
def test_mixed_numeric_state_keeps_the_exact_neighboring_spouse_id(
    dtype, column
):
    frame, state = _mixed_numeric_parent_state(dtype, column=column)
    expected = int(state[column].iloc[0])
    assert expected == 2**53 + 1
    assert frame["person_id"].iloc[-2:].tolist() == [2**53, 2**53 + 1]
    births = _births([11])
    _assert_parent(
        read_second_parents(frame, [11], _marital(births, state)),
        11,
        link=expected,
    )
    actual = _append(frame, births, marital=_marital(births, state))
    assert int(actual[SECOND_PARENT_COLUMN].iloc[-1]) == expected
    assert pd.isna(actual[SECOND_PARENT_UNLINKED_COLUMN].iloc[-1])


@settings(max_examples=6, deadline=None, derandomize=True)
@given(
    dtype=st.sampled_from(["int64", "Int64"]),
    offset=st.integers(0, 1000),
    column=st.sampled_from(["spouse_person_id", "partner_person_id"]),
)
def test_mixed_numeric_state_preserves_exact_spouse_ids_for_every_offset(
    dtype, offset, column
):
    frame, state = _mixed_numeric_parent_state(dtype, offset, column)
    expected = int(state[column].iloc[0])
    births = _births([11])
    _assert_parent(
        read_second_parents(frame, [11], _marital(births, state)),
        11,
        link=expected,
    )
    actual = _append(frame, births, marital=_marital(births, state))
    assert int(actual[SECOND_PARENT_COLUMN].iloc[-1]) == expected


def test_parent_reader_fits_the_sealed_live_roster_marital_state():
    """Read the state ``cola_track_a/adapters.py:83–118`` hands fertility."""
    frame = _frame()
    frame["marital_status"] = [
        "married",
        "married",
        "married",
        "married",
        "never_married",
    ]
    frame["spouse_person_id"] = pd.Series(
        [44, 999, 888, 11, pd.NA], dtype="Int64"
    )
    frame["widowhood_year"] = pd.Series([pd.NA] * 5, dtype="Int64")
    frame["late_spouse_person_id"] = pd.Series([pd.NA] * 5, dtype="Int64")
    frame["widowed_in_projection"] = False
    marital = widowhood_marital_step(
        frame,
        _context(),
        np.random.default_rng(0),
        roster_ids=frozenset({*PERSONS, 999}),
    )
    result = read_second_parents(frame, [11, 22, 33, 55], marital)
    _assert_parent(result, 11, link=44)
    _assert_parent(result, 22, reason=UNLINKED_UNPARTNERED)
    _assert_parent(result, 33, reason=UNLINKED_PARTNER_OUTSIDE_ROSTER)
    _assert_parent(result, 55, reason=UNLINKED_UNPARTNERED)

    def reader(roster, mothers, view):
        assert_frame_equal(roster, frame)
        assert_frame_equal(view.sim_years, marital.sim_years)
        assert_frame_equal(view.births, marital.births)
        assert view.panel is None
        return read_second_parents(roster, mothers, view)

    packet = _append(
        frame, _births([11]), marital=marital, second_parents=reader
    )
    assert packet[SECOND_PARENT_COLUMN].iloc[-1] == 44


def test_parent_reader_links_on_roster_and_marks_an_off_roster_link():
    state = pd.DataFrame(
        {"person_id": [11, 22], "spouse_person_id": [44, 999]}
    )
    result = read_second_parents(_frame(), [11, 22], _marital(state=state))
    _assert_parent(result, 11, link=44)
    _assert_parent(result, 22, reason=UNLINKED_PARTNER_OUTSIDE_ROSTER)


def test_authoritative_on_roster_link_takes_precedence_over_abroad_marker():
    state = pd.DataFrame(
        {
            "person_id": [11],
            "spouse_person_id": [44],
            SPOUSE_ABROAD_COLUMN: [999],
            "marital_status": ["single"],
        }
    )
    result = read_second_parents(_frame(), [11], _marital(state=state))
    _assert_parent(result, 11, link=44)


@pytest.mark.parametrize("location", ["state", "frame"])
def test_parent_reader_marks_a_spouse_abroad_without_a_link(location):
    frame = _frame()
    state = pd.DataFrame({"person_id": [11], "marital_status": ["married"]})
    if location == "state":
        state[SPOUSE_ABROAD_COLUMN] = 999
    else:
        frame[SPOUSE_ABROAD_COLUMN] = pd.Series(
            [999, pd.NA, pd.NA, pd.NA, pd.NA], dtype="Int64"
        )
    result = read_second_parents(frame, [11], _marital(state=state))
    _assert_parent(result, 11, reason=UNLINKED_PARTNER_OUTSIDE_ROSTER)


def test_parent_reader_state_abroad_column_takes_precedence_over_frame():
    frame = _frame()
    frame[SPOUSE_ABROAD_COLUMN] = 999
    state = pd.DataFrame(
        {
            "person_id": [11],
            "marital_status": ["single"],
            SPOUSE_ABROAD_COLUMN: [pd.NA],
        }
    )
    result = read_second_parents(frame, [11], _marital(state=state))
    _assert_parent(result, 11, reason=UNLINKED_UNPARTNERED)


@pytest.mark.parametrize("status", [pd.NA, "married"])
def test_parent_reader_missing_or_married_status_without_link_is_unknown(
    status,
):
    state = pd.DataFrame({"person_id": [11], "marital_status": [status]})
    result = read_second_parents(_frame(), [11], _marital(state=state))
    _assert_parent(result, 11, reason=UNLINKED_PARTNER_UNKNOWN)


@pytest.mark.parametrize("status", ["single", "divorced", "invented_status"])
def test_parent_reader_other_status_without_link_is_unpartnered(status):
    state = pd.DataFrame({"person_id": [11], "marital_status": [status]})
    result = read_second_parents(_frame(), [11], _marital(state=state))
    _assert_parent(result, 11, reason=UNLINKED_UNPARTNERED)


@settings(max_examples=12, deadline=None, derandomize=True)
@given(
    mothers=st.lists(
        st.sampled_from(MOTHERS), unique=True, min_size=1, max_size=3
    ),
    orders=st.lists(st.integers(1, 8), min_size=3, max_size=3),
    draw=st.integers(0, 12),
)
def test_packet_invariants_preserve_mothers_weights_domains_and_parent_exclusivity(
    mothers, orders, draw
):
    frame = _frame()
    births = _births(mothers, orders=orders[: len(mothers)])
    context = _context(draw=draw)
    actual = _append(frame, births, context)
    children = _children(actual)
    assert len(actual) == len(frame) + len(mothers)
    assert context.synthetic_id_allocator.next_id == 100 + len(mothers)
    assert children["person_id"].tolist() == list(
        range(100, 100 + len(mothers))
    )
    assert children["parent_person_id"].tolist() == sorted(mothers)
    assert set(children["year"]) == {YEAR}
    assert set(children["birth_year"]) == {YEAR}
    assert set(children["age"]) == {0}
    assert set(children["sex"]) <= {"male", "female"}
    assert not children[FOREIGN_BORN_COLUMN].any()
    assert children["invented_state"].isna().all()
    assert "entry_kind" not in actual
    assert "entry_year" not in actual
    indexed = frame.set_index("person_id")
    order = births.set_index("parent_person_id")["birth_order"]
    authoritative = read_second_parents(frame, mothers, _marital())
    for _, child in children.iterrows():
        mother = child["parent_person_id"]
        assert mother in indexed.index
        assert indexed.loc[mother, "sex"] == "female"
        for column in ("household_id", "weight", "start_weight"):
            assert child[column] == indexed.loc[mother, column]
        assert child[BIRTH_ORDER_COLUMN] == order.loc[mother]
        link = child[SECOND_PARENT_COLUMN]
        reason = child[SECOND_PARENT_UNLINKED_COLUMN]
        assert pd.isna(link) != pd.isna(reason)
        if pd.notna(link):
            assert link in indexed.index
            assert link != mother
            assert link == authoritative[mother][0]
        else:
            assert reason in UNLINKED_REASONS
        if child["sex"] == "female":
            assert child[PARITY_COLUMN] == 0
        else:
            assert pd.isna(child[PARITY_COLUMN])
        for column in OUT_OF_DOMAIN_COLUMNS.values():
            assert child[column]
    incumbents = actual.iloc[: len(frame)]
    assert_frame_equal(incumbents[frame.columns], frame)
    for column in ("synthetic_entry", *OUT_OF_DOMAIN_COLUMNS.values()):
        assert not incumbents[column].any()
    for column in (
        "parent_person_id",
        SECOND_PARENT_COLUMN,
        SECOND_PARENT_UNLINKED_COLUMN,
        BIRTH_ORDER_COLUMN,
        PARITY_COLUMN,
        FOREIGN_BORN_COLUMN,
    ):
        assert incumbents[column].isna().all()
    for column in (
        "person_id",
        "year",
        "birth_year",
        "age",
        "household_id",
        "parent_person_id",
        SECOND_PARENT_COLUMN,
        BIRTH_ORDER_COLUMN,
        PARITY_COLUMN,
    ):
        assert str(actual[column].dtype) == "Int64"
    for column in (
        "synthetic_entry",
        *OUT_OF_DOMAIN_COLUMNS.values(),
        FOREIGN_BORN_COLUMN,
    ):
        assert str(actual[column].dtype) == "boolean"


def test_existing_packet_columns_preserve_incumbent_values():
    frame = _frame()
    frame["synthetic_entry"] = [False, True, False, False, False]
    for column in OUT_OF_DOMAIN_COLUMNS.values():
        frame[column] = [False, True, False, False, False]
    frame[PARITY_COLUMN] = pd.Series([2, 3, 4, pd.NA, pd.NA], dtype="Int64")
    frame[FOREIGN_BORN_COLUMN] = [True, False, True, False, True]
    frame["parent_person_id"] = pd.Series(
        [70, 71, pd.NA, pd.NA, pd.NA], dtype="Int64"
    )
    actual = _append(frame, _births([11]))
    assert_frame_equal(
        actual.iloc[: len(frame)][frame.columns], frame, check_dtype=False
    )


@settings(max_examples=4, deadline=None, derandomize=True)
@given(mother=st.sampled_from(MOTHERS), draw=st.integers(0, 4))
def test_a_later_birth_keeps_the_entire_earlier_newborn_packet(mother, draw):
    first = _append(context=_context(draw=draw))
    assert first[SECOND_PARENT_COLUMN].iloc[-3:-1].tolist() == [44, 55]
    frame = first.copy()
    frame["year"] = frame["year"] + 1
    frame["age"] = frame["age"] + 1
    before = frame.copy(deep=True)
    births = _births([mother], year=YEAR + 1)
    context = replace(
        _context(draw=draw, start=103), period_index=2, year=YEAR + 1
    )
    actual = _append(frame, births, context, _marital(births))
    assert_frame_equal(actual.iloc[: len(frame)], before)


def test_existing_object_boolean_packet_columns_become_nullable_without_value_changes():
    frame = _frame()
    columns = (
        "synthetic_entry",
        *OUT_OF_DOMAIN_COLUMNS.values(),
        FOREIGN_BORN_COLUMN,
    )
    for column in columns:
        frame[column] = pd.Series(
            [False, pd.NA, True, False, False], dtype=object
        )
    actual = _append(frame, _births([11]))
    assert_frame_equal(
        actual.iloc[: len(frame)][frame.columns], frame, check_dtype=False
    )
    for column in columns:
        assert str(actual[column].dtype) == "boolean"
        assert actual.iloc[-1][column] == (column != FOREIGN_BORN_COLUMN)


@pytest.mark.parametrize("column", ["sex", "weight", "birth_order", "year"])
def test_packet_checks_unique_columns_before_lookup(column):
    frame, births, state = _frame(), _births([11]), _state()
    state["year"] = YEAR
    target = {"birth_order": births, "year": state}.get(column, frame)
    target.insert(0, column, target[column], allow_duplicates=True)
    _assert_packet_refused(
        frame, births, marital=_marital(births, state), match="unique columns"
    )


def test_a_masked_roster_cannot_supply_packet_columns():
    _assert_packet_refused(
        np.ma.array([1], mask=False), match="unique columns"
    )


def test_flag_conversion_errors_refuse_before_allocation(monkeypatch):
    def fail(values):
        raise TypeError("invented flag conversion failure")

    monkeypatch.setattr(newborn_module, "_flags", fail)
    frame = _frame()
    frame["synthetic_entry"] = False
    _assert_packet_refused(frame, match="invalid roster storage")


def test_a_partial_column_key_cannot_identify_the_marital_person():
    state = _state()
    state.columns = pd.MultiIndex.from_tuples([(key, 0) for key in state])
    _assert_packet_refused(
        marital=_marital(state=state), match="needs person_id"
    )


@pytest.mark.parametrize("location", ["roster", "linked", "unlinked"])
def test_marital_status_requires_a_scalar_even_beside_a_link(location):
    frame, state = _frame(), _state()
    target = frame if location == "roster" else state
    target["marital_status"] = pd.Series([None] * len(target), dtype=object)
    target.at[2 if location == "unlinked" else 0, "marital_status"] = [
        "bad",
        "status",
    ]
    _assert_packet_refused(
        frame, marital=_marital(state=state), match="scalar"
    )


@pytest.mark.parametrize(
    "column",
    ["synthetic_entry", FOREIGN_BORN_COLUMN, *OUT_OF_DOMAIN_COLUMNS.values()],
)
@pytest.mark.parametrize("invalid", ["false", 2, 1.0])
def test_flags_refuse_nonboolean_values_before_allocation(column, invalid):
    frame = _frame()
    frame[column] = invalid
    _assert_packet_refused(frame, match="boolean flags")


@settings(max_examples=6, deadline=None, derandomize=True)
@given(
    values=st.lists(st.integers(0, 1), min_size=5, max_size=5),
    dtype=st.sampled_from(["int64", "UInt64", "boolean", "bool"]),
)
def test_boolean_and_binary_integer_flags_retain_their_values(values, dtype):
    frame = _frame()
    columns = (
        "synthetic_entry",
        FOREIGN_BORN_COLUMN,
        *OUT_OF_DOMAIN_COLUMNS.values(),
    )
    for column in columns:
        frame[column] = pd.Series(values, dtype=dtype)
    actual = _append(frame, _births([11]))
    for column in columns:
        assert str(actual[column].dtype) == "boolean"
        assert actual[column].tolist() == [
            *map(bool, values),
            column != FOREIGN_BORN_COLUMN,
        ]


@pytest.mark.parametrize("location", ["roster", "births", "state"])
def test_identity_columns_refuse_categorical_storage(location):
    frame, births, state = _frame(), _births(), _state()
    target = {"roster": frame, "births": births, "state": state}[location]
    column = "parent_person_id" if location == "births" else "person_id"
    target[column] = target[column].astype("category")
    _assert_packet_refused(
        frame, births, marital=_marital(births, state), match="integer IDs"
    )


def test_marital_person_ids_cannot_be_missing():
    state = _state()
    state.loc[1, "person_id"] = pd.NA
    _assert_packet_refused(
        marital=_marital(state=state), match="nonmissing IDs"
    )


def test_packet_leaves_its_inputs_unchanged():
    frame, births = _frame(), _births()
    frame_before, births_before = frame.copy(), births.copy()
    _append(frame, births)
    assert_frame_equal(frame, frame_before)
    assert_frame_equal(births, births_before)


@pytest.mark.parametrize("edit", ["reverse", "duplicate", "frames"])
@settings(max_examples=3, deadline=None, derandomize=True)
@given(draw=st.integers(0, 10))
def test_reader_edits_cannot_reassign_a_birth_or_change_inputs(edit, draw):
    def reader(frame, mothers, marital):
        assert mothers == [11, 22]
        if edit == "reverse":
            mothers.reverse()
            return read_second_parents(frame, mothers, marital)
        result = read_second_parents(frame, mothers, marital)
        if edit == "duplicate":
            mothers[1] = mothers[0]
        else:
            frame.loc[0, "weight"] = 9.0
            frame.loc[1, "household_id"] = 999
            marital.sim_years.loc[0, "spouse_person_id"] = 55
            marital.births.loc[0, BIRTH_ORDER_COLUMN] = 7
            marital.modifier_check["changes"].append(1)
        return result

    frame = _frame()
    births = _births([22, 11], orders=[3, 1])
    marital = replace(
        _marital(births), modifier_check=MappingProxyType({"changes": []})
    )
    expected = _append(frame, births, _context(draw=draw), marital)
    actual = _append(
        frame, births, _context(draw=draw), marital, second_parents=reader
    )
    assert_frame_equal(actual, expected)
    assert_frame_equal(frame, _frame())
    assert_frame_equal(marital.sim_years, _state())
    assert_frame_equal(marital.births, _births([22, 11], orders=[3, 1]))
    assert marital.modifier_check == {"changes": []}


def test_reader_cannot_mutate_objects_inside_frame_cells():
    def reader(frame, mothers, marital):
        for table in (
            frame,
            marital.sim_years,
            marital.births,
            marital.panel,
            marital.weighted_events,
            marital.exposure,
        ):
            table.at[0, "notes"].append("edit")
        return read_second_parents(frame, mothers, marital)

    frame, births, state = _frame(), _births([11]), _state()
    extra = pd.DataFrame({"notes": [["original"]]})
    for table in (frame, births, state):
        table["notes"] = [["original"] for _ in range(len(table))]
    marital = replace(
        _marital(births, state),
        panel=extra,
        weighted_events=extra,
        exposure=extra,
    )
    actual = _append(frame, births, marital=marital, second_parents=reader)
    for table in (frame, births, state, extra, actual):
        assert table.at[0, "notes"] == ["original"]


def test_reader_panel_cache_cannot_change_the_authoritative_spouse():
    marital = _marital(_births([11]))
    cache = pd.Series([marital.sim_years], dtype=object)
    marital = replace(marital, panel={"cache": cache})

    def reader(frame, mothers, view):
        result = read_second_parents(frame, mothers, view)
        view.panel["cache"].iloc[0].at[0, "spouse_person_id"] = 55
        return result

    adapter = BirthEntryAdapter(
        NewbornPacketStep(_pin(), reader), EventLedger()
    )
    actual = adapter(_frame(), _context(), marital, np.random.default_rng(0))
    assert_frame_equal(marital.sim_years, _state())
    assert cache.iloc[0].at[0, "spouse_person_id"] == 44
    assert (
        actual[SECOND_PARENT_COLUMN].iloc[-1]
        == marital.sim_years.at[0, "spouse_person_id"]
    )


@pytest.mark.parametrize(
    "route", ["cell", "attrs", "modifier", "panel", "series_attrs"]
)
def test_nested_frame_edits_do_not_reach_incumbents(route):
    frame = _frame()
    notes = ["clean"]
    frame["notes"] = [notes, None, None, None, None]
    nested = pd.DataFrame({"notes": [notes]})
    marital = _marital()
    if route == "cell":
        frame["nested"] = [nested, None, None, None, None]
    elif route == "attrs":
        frame.attrs["nested"] = nested
    elif route == "modifier":
        marital = replace(marital, modifier_check={"nested": nested})
    elif route == "panel":
        marital = replace(marital, panel={"nested": nested})
    else:
        series = pd.Series([1])
        series.attrs["nested"] = nested
        marital = replace(marital, panel=series)

    def reader(roster, mothers, view):
        if route == "cell":
            target = roster.at[0, "nested"]
        elif route == "attrs":
            target = roster.attrs["nested"]
        elif route == "modifier":
            target = view.modifier_check["nested"]
        elif route == "panel":
            target = view.panel["nested"]
        else:
            target = view.panel.attrs["nested"]
        target.at[0, "notes"].append("edit")
        return read_second_parents(roster, mothers, view)

    actual = _append(frame, marital=marital, second_parents=reader)
    assert notes == ["clean"]
    assert frame.at[0, "notes"] == actual.at[0, "notes"] == ["clean"]


def test_gate_2c_reader_sees_all_fields_and_fresh_axes():
    panel = pd.DataFrame({"label": pd.Categorical(["a", "b"])})
    panel.index = pd.MultiIndex.from_tuples([("a", 1), ("b", 2)])
    events = pd.DataFrame({"count": [2, 3]}, index=[5, 6])
    exposure = pd.DataFrame({"years": [3, 4]})
    scores = pd.Series([Decimal("0.25"), Fraction(1, 2)], name="scores")
    checks = {"group": {"scores": scores, "flags": ({"ok"}, frozenset({1}))}}
    marital = replace(
        _marital(),
        panel=panel,
        weighted_events=events,
        exposure=exposure,
        modifier_check=checks,
    )

    def reader(frame, mothers, view):
        for field in fields(MaritalStepResult):
            original = getattr(marital, field.name)
            copied = getattr(view, field.name)
            assert copied is not original
            if isinstance(original, pd.DataFrame):
                assert_frame_equal(copied, original)
                assert copied.index is not original.index
                assert copied.columns is not original.columns
        group = view.modifier_check["group"]
        pd.testing.assert_series_equal(group["scores"], scores)
        assert group["flags"] == checks["group"]["flags"]
        group["flags"][0].add("changed")
        group["scores"].iloc[0] = 0
        view.weighted_events.at[5, "count"] = 99
        assert not np.shares_memory(
            view.weighted_events.index.values, events.index.values
        )
        assert not np.shares_memory(
            view.exposure.columns.values, exposure.columns.values
        )
        assert not np.shares_memory(
            view.panel.index.codes[0], panel.index.codes[0]
        )
        assert not np.shares_memory(
            view.panel["label"].cat.categories.values,
            panel["label"].cat.categories.values,
        )
        return read_second_parents(frame, mothers, view)

    _append(marital=marital, second_parents=reader)
    assert checks["group"]["flags"][0] == {"ok"}
    assert scores.iloc[0] == Decimal("0.25")
    assert events.at[5, "count"] == 2


def test_reader_gets_a_detached_copy_of_the_sealed_marital_panel():
    """Both sealed producers return this record (engine/marital.py:433–440)."""
    years = pd.DataFrame(
        {
            "person_id": [11, 44],
            "year": pd.array([YEAR, YEAR], dtype="Int64"),
            "marital_state": pd.Series(["married"] * 2, dtype="string"),
        }
    )
    events = pd.DataFrame({"person_id": [11], "transition": ["remarriage"]})
    panel = MaritalPanel(years, events, years[["person_id"]].copy())
    before = [getattr(panel, item.name).copy() for item in fields(panel)]
    marital = replace(_marital(), panel=panel)

    def reader(frame, mothers, view):
        assert type(view.panel) is MaritalPanel
        for item in fields(MaritalPanel):
            copied = getattr(view.panel, item.name)
            original = getattr(panel, item.name)
            assert copied is not original
            assert_frame_equal(copied, original)
            copied.loc[:, "person_id"] = 55
        return read_second_parents(frame, mothers, view)

    actual = _append(marital=marital, second_parents=reader)
    assert_frame_equal(actual, _append())
    for item, original in zip(fields(panel), before, strict=True):
        assert_frame_equal(getattr(panel, item.name), original)


@settings(max_examples=5, deadline=None, derandomize=True)
@given(depth=st.integers(1, 32))
def test_supported_reader_containers_detach_at_every_depth(depth):
    leaf = [
        None,
        False,
        1,
        0.5,
        1j,
        "name",
        b"data",
        np.uint64(3),
        pd.NA,
        pd.NaT,
        pd.Timestamp("2000-01-01"),
        pd.Timedelta(1, "D"),
        Decimal("0.25"),
        Fraction(1, 2),
    ]
    panel = leaf
    for _ in range(depth - 1):
        panel = {"next": panel}

    def reader(frame, mothers, view):
        copied = view.panel
        for _ in range(depth - 1):
            copied = copied["next"]
        assert copied == leaf
        copied.clear()
        return read_second_parents(frame, mothers, view)

    _append(marital=replace(_marital(), panel=panel), second_parents=reader)
    assert len(leaf) == 14


def test_reader_rebuild_includes_a_new_marital_field(monkeypatch):
    @dataclass(frozen=True)
    class ExtendedResult(MaritalStepResult):
        detail: object = None

    monkeypatch.setattr(newborn_module, "MaritalStepResult", ExtendedResult)
    original = ExtendedResult(_state(), _births(), detail={"notes": ["kept"]})

    def reader(frame, mothers, view):
        assert view.detail == original.detail
        view.detail["notes"].clear()
        return read_second_parents(frame, mothers, view)

    _append(marital=original, second_parents=reader)
    assert original.detail == {"notes": ["kept"]}


@pytest.mark.parametrize(
    "route, message",
    [
        ("index", "immutable labels"),
        ("tuple label", "immutable labels"),
        ("attrs", "unsupported reader input"),
        ("object", "unsupported reader input"),
        ("panel cell", "unsupported reader input"),
        ("panel subclass", "unsupported reader input"),
        ("masked", "unsupported reader input"),
        ("structured", "unsupported reader input"),
        ("cycle", "cycle"),
        ("deep", "deeply nested"),
    ],
)
def test_unsafe_reader_inputs_refuse_before_call_or_allocation(route, message):
    class Box:
        def __init__(self):
            self.notes = []

        def __deepcopy__(self, memo):
            pytest.fail("the packet must never invoke arbitrary copy hooks")

    frame, marital, context = _frame(), _marital(), _context()
    if route in ("index", "tuple label"):
        label = Box() if route == "index" else ("id", Box())
        frame.index = pd.Index([label, 1, 2, 3, 4], dtype=object)
    elif route == "attrs":
        frame.attrs["unsafe"] = Box()
    elif route == "object":
        marital = replace(marital, modifier_check={"unknown": Box()})
    elif route == "panel cell":
        years = pd.DataFrame({"note": [Box()]})
        panel = MaritalPanel(years, years.iloc[:0], years.iloc[:0])
        marital = replace(marital, panel=panel)
    elif route == "panel subclass":

        @dataclass(frozen=True)
        class OtherPanel(MaritalPanel):
            extra: object = None

        marital = replace(marital, panel=OtherPanel(frame, frame, frame))
    elif route == "masked":
        marital = replace(marital, panel=np.ma.array([1], mask=False))
    elif route == "structured":
        marital = replace(
            marital, panel=np.array([(1,)], dtype=[("id", "i8")])[0]
        )
    elif route == "cycle":
        frame.attrs["self"] = frame
    else:
        panel = []
        for _ in range(32):
            panel = [panel]
        marital = replace(marital, panel=panel)

    def forbidden(*args):
        pytest.fail("the reader received an unsafe view")

    with pytest.raises(NewbornPacketRefused, match=message):
        _append(
            frame, context=context, marital=marital, second_parents=forbidden
        )
    assert context.synthetic_id_allocator.next_id == 100


def test_duplicate_in_reader_list_cannot_hide_an_omitted_mother():
    def reader(frame, mothers, marital):
        mothers[1] = mothers[0]
        return read_second_parents(frame, mothers, marital)

    context = _context()
    with pytest.raises(NewbornPacketRefused, match="lost a mother"):
        _append(
            births=_births([11, 22], orders=[1, 3]),
            context=context,
            second_parents=reader,
        )
    assert context.synthetic_id_allocator.next_id == 100


def test_plain_integer_and_boolean_columns_stay_exact_beside_a_child():
    large = 2**53 + 101
    known = ("person_id", "year", "age", "birth_year", "household_id")
    frame = _frame()
    for column in known:
        frame[column] = frame[column].astype("int64")
    frame["invented_count"] = np.arange(large, large + 5, dtype=np.int64)
    frame["invented_flag"] = [True, False, True, False, True]
    actual = _append(frame, _births([11]))
    child = actual.iloc[-1]
    assert actual["person_id"].tolist() == [*PERSONS, 100]
    for column in (*known, "invented_count"):
        assert str(actual[column].dtype) == "Int64", column
    counts = actual["invented_count"].iloc[:5].tolist()
    assert counts == list(range(large, large + 5))
    assert pd.isna(child["invented_count"])
    assert str(actual["invented_flag"].dtype) == "boolean"
    flags = actual["invented_flag"].iloc[:5].tolist()
    assert flags == frame["invented_flag"].tolist()
    assert pd.isna(child["invented_flag"])


def test_known_integer_columns_convert_whole_floats_and_refuse_fractions():
    frame = _frame()
    frame["age"] = frame["age"].astype("float64")
    frame["household_id"] = frame["household_id"].astype("float64")
    whole = _append(frame, _births([11]))
    assert str(whole["age"].dtype) == "Int64"
    assert whole["age"].iloc[:5].tolist() == _frame()["age"].tolist()
    assert str(whole["household_id"].dtype) == "Int64"
    assert whole["household_id"].tolist() == [101, 102, 103, 101, 102, 101]
    frame.loc[3, "age"] = 29.5
    _assert_packet_refused(frame, _births([11]))


@settings(max_examples=6, deadline=None, derandomize=True)
@given(
    dtype=st.sampled_from(["float64", "Float64"]), offset=st.integers(0, 20)
)
def test_whole_float_birth_years_normalize_to_nullable_integers(dtype, offset):
    frame = _frame()
    expected = frame["birth_year"] - offset
    frame["birth_year"] = expected.astype(dtype)
    actual = _append(frame, _births([11]))
    assert str(actual["birth_year"].dtype) == "Int64"
    assert (
        actual["birth_year"].iloc[: len(frame)].tolist() == expected.tolist()
    )
    assert actual["birth_year"].iloc[-1] == YEAR


@settings(max_examples=8, deadline=None, derandomize=True)
@given(offset=st.integers(0, 1000))
def test_large_identifiers_and_counts_never_pass_through_float(offset):
    large = 2**53 + 101 + offset * 2
    frame = _frame().iloc[:2].copy()
    frame["person_id"] = pd.Series([large, large + 1], dtype="Int64")
    frame["household_id"] = pd.Series([large + 10, large + 11], dtype="Int64")
    births = _births([large], orders=[large + 20])
    state = pd.DataFrame(
        {
            "person_id": pd.Series([large], dtype="Int64"),
            "spouse_person_id": pd.Series([large + 1], dtype="Int64"),
        }
    )
    context = replace(
        _context(start=large + 100), person_ordinals={large: 0, large + 1: 1}
    )
    actual = _append(frame, births, context, _marital(births, state))
    child = actual.iloc[-1]
    for column, expected in {
        "person_id": large + 100,
        "parent_person_id": large,
        SECOND_PARENT_COLUMN: large + 1,
        "household_id": large + 10,
        BIRTH_ORDER_COLUMN: large + 20,
    }.items():
        assert str(actual[column].dtype) == "Int64"
        assert child[column] == expected


@pytest.mark.parametrize("carried", ["household_id", "weight", "start_weight"])
def test_optional_maternal_columns_are_not_created_when_absent(carried):
    frame = _frame().drop(columns=[carried])
    actual = _append(frame, _births([11]))
    assert carried not in actual


@settings(max_examples=8, deadline=None, derandomize=True)
@given(
    mothers=st.lists(
        st.sampled_from(MOTHERS), unique=True, min_size=1, max_size=3
    ),
    draw=st.integers(0, 6),
)
def test_sealed_materializer_differential_matches_every_filled_column_except_sex(
    mothers, draw
):
    """Compare shared columns for sorted births (engine/steps.py:451–507)."""
    frame = _frame()
    births = _births(sorted(mothers))
    expected = materialize_maternal_births(
        frame, births, _context(draw=draw), np.random.default_rng(91)
    )
    actual = _append(frame, births, _context(draw=draw))
    columns = [column for column in expected.columns if column != "sex"]
    assert_frame_equal(actual[columns], expected[columns], check_dtype=False)


@settings(max_examples=8, deadline=None, derandomize=True)
@given(
    frame_order=st.permutations(tuple(range(5))),
    birth_order=st.permutations(MOTHERS),
    draw=st.integers(0, 8),
)
def test_packet_is_deterministic_and_invariant_to_roster_and_birth_order(
    frame_order, birth_order, draw
):
    expected = _append(context=_context(draw=draw))
    repeated = _append(context=_context(draw=draw))
    actual = _append(
        _frame().iloc[list(frame_order)],
        _births(birth_order),
        _context(draw=draw),
    )
    assert_frame_equal(expected, repeated)
    assert_frame_equal(_canonical(actual), _canonical(expected))


@settings(max_examples=6, deadline=None, derandomize=True)
@given(year=st.sampled_from([2024, 2025, 2027, 2028]), empty=st.booleans())
def test_no_current_births_copy_without_columns_rows_ids_or_stream_access(
    year, empty
):
    frame = _frame()
    context = replace(_context(), rng_registry=None, person_ordinals={})
    births = pd.DataFrame() if empty else _births([999], year=year)
    actual = _append(frame, births, context)
    assert actual is not frame
    assert_frame_equal(actual, frame)
    assert context.synthetic_id_allocator.next_id == 100


def test_only_the_current_year_is_selected_before_parent_checks():
    births = pd.concat(
        [
            _births([11]),
            _births([999], year=YEAR - 1),
            _births([55], year=YEAR + 1),
        ],
        ignore_index=True,
    )
    actual = _append(births=births)
    assert _children(actual)["parent_person_id"].tolist() == [11]


@settings(max_examples=8, deadline=None, derandomize=True)
@given(draw=st.integers(0, 12))
def test_module_generator_is_unconsumed_and_sex_uses_maternal_tagged_stream(
    draw,
):
    context = _context(draw=draw)
    rng = np.random.default_rng(draw)
    before = deepcopy(rng.bit_generator.state)
    actual = append_newborn_packet(
        _frame(), _births(), context, _marital(), rng, sex_ratio=_pin()
    )
    assert rng.bit_generator.state == before
    children = _children(actual).set_index("parent_person_id")
    for mother in MOTHERS:
        uniform = context.rng_registry.tagged_child_generator(
            context.period_index,
            ProjectionModule.FERTILITY,
            NEWBORN_SEX_STREAM_TAG,
            context.person_ordinals[mother],
        ).random()
        expected = "male" if uniform < _pin().share_male else "female"
        assert children.loc[mother, "sex"] == expected


@settings(max_examples=6, deadline=None, derandomize=True)
@given(percentage=st.integers(20, 80))
def test_sex_threshold_is_strict_at_the_supplied_share(percentage):
    share = percentage / 100

    class ScalarDraw:
        def __init__(self, value):
            self.value = value

        def random(self):
            return self.value

    class Streams:
        def tagged_child_generator(self, period, module, tag, ordinal):
            assert (period, module, tag) == (
                1,
                ProjectionModule.FERTILITY,
                NEWBORN_SEX_STREAM_TAG,
            )
            return ScalarDraw([share, share - 0.01, share + 0.01][ordinal])

    context = replace(_context(), rng_registry=Streams())
    children = _children(_append(context=context, sex_ratio=_pin(share)))
    assert children["sex"].tolist() == ["female", "male", "female"]


@settings(max_examples=10, deadline=None, derandomize=True)
@given(
    draw=st.integers(0, 20),
    shares=st.tuples(st.integers(1, 99), st.integers(1, 99)),
    removed=st.sampled_from(MOTHERS),
)
def test_coupled_sex_is_monotone_and_independent_of_other_births(
    draw, shares, removed
):
    low, high = sorted(value / 100 for value in shares)
    low_children = _children(
        _append(context=_context(draw=draw), sex_ratio=_pin(low))
    ).set_index("parent_person_id")
    high_children = _children(
        _append(context=_context(draw=draw), sex_ratio=_pin(high))
    ).set_index("parent_person_id")
    fewer = _children(
        _append(
            births=_births(
                [mother for mother in MOTHERS if mother != removed]
            ),
            context=_context(draw=draw),
            sex_ratio=_pin(low),
        )
    ).set_index("parent_person_id")
    for mother in MOTHERS:
        if low_children.loc[mother, "sex"] == "male":
            assert high_children.loc[mother, "sex"] == "male"
        if mother != removed:
            assert fewer.loc[mother, "sex"] == low_children.loc[mother, "sex"]


@settings(max_examples=6, deadline=None, derandomize=True)
@given(draw=st.integers(0, 10))
def test_direct_and_registry_streams_make_identical_packets(draw):
    direct = _append(context=_context(draw=draw))
    registered = _append(
        context=_context(draw=draw, registry=ProjectionRNGRegistry)
    )
    assert_frame_equal(direct, registered)


@pytest.mark.parametrize(
    "column", ["parent_person_id", "birth_year", "birth_order"]
)
def test_nonempty_births_require_the_packet_schema(column):
    _assert_packet_refused(births=_births([11]).drop(columns=[column]))


@pytest.mark.parametrize("kind", ["absent", "male", "duplicate"])
def test_invalid_mother_births_are_refused_before_ids_are_allocated(kind):
    context = _context()
    births = _births(
        [999] if kind == "absent" else [55] if kind == "male" else [11, 11]
    )
    with pytest.raises(NewbornPacketRefused, match="NEWBORN_PACKET_REFUSED"):
        _append(births=births, context=context)
    assert context.synthetic_id_allocator.next_id == 100


@pytest.mark.parametrize("value", [None, "male", pd.NA])
def test_mother_must_be_explicitly_female(value):
    frame = _frame()
    frame.loc[0, "sex"] = value
    _assert_packet_refused(frame, _births([11]))


def test_mother_with_a_missing_nullable_sex_is_refused():
    frame = _frame()
    frame["sex"] = frame["sex"].astype("string")
    frame.loc[0, "sex"] = pd.NA
    _assert_packet_refused(frame, _births([11]), match="must have sex female")


@pytest.mark.parametrize("column", ["person_id", "year", "age", "sex"])
def test_packet_refuses_a_roster_missing_required_columns(column):
    _assert_packet_refused(_frame().drop(columns=[column]), _births([11]))


@pytest.mark.parametrize("kind", ["duplicate", "missing"])
def test_packet_refuses_nonunique_or_missing_roster_identifiers(kind):
    """The packet names the roster's IDs, before any mother check runs."""
    frame = _frame()
    frame.loc[1, "person_id"] = 11 if kind == "duplicate" else pd.NA
    _assert_packet_refused(frame, _births([11]), match="unique nonmissing IDs")


def test_a_mother_sharing_her_id_with_a_man_is_refused_by_the_id_check():
    """Name the duplicate ID before checking the mother's sex."""
    frame = _frame()
    frame.loc[4, "person_id"] = 11
    _assert_packet_refused(frame, _births([11]), match="unique nonmissing IDs")


def test_parent_reader_requires_identifiers_on_nonempty_authoritative_state():
    marital = _marital(state=pd.DataFrame({"status": ["single"]}))
    with pytest.raises(NewbornPacketRefused):
        read_second_parents(_frame(), [11], marital)
    _assert_packet_refused(births=_births([11]), marital=marital)


@pytest.mark.parametrize("value", [0, -1, pd.NA, 1.5, "invalid", 2**70])
def test_birth_order_must_be_a_positive_integer_count(value):
    births = _births([11])
    births["birth_order"] = [value]
    _assert_packet_refused(births=births)


@pytest.mark.parametrize(
    "column,value",
    [
        ("parent_person_id", pd.NA),
        ("parent_person_id", 11.5),
        ("birth_year", 2026.5),
        ("birth_year", "invalid"),
    ],
)
def test_mother_and_year_fields_require_exact_integer_values(column, value):
    births = _births([11])
    births[column] = [value]
    _assert_packet_refused(births=births)


@pytest.mark.parametrize(
    "location,value",
    [
        ("roster", 11.0),
        ("roster", "11"),
        ("roster", True),
        ("roster", np.timedelta64(11, "ns")),
        ("mother", 11.0),
        ("mother", "11"),
        ("mother", True),
        ("mother", np.timedelta64(11, "ns")),
        ("mother", np.datetime64(11, "ns")),
        ("order", 1.0),
        ("order", "1"),
        ("order", True),
        ("order", np.True_),
        ("order", np.timedelta64(11, "ns")),
        ("order", np.datetime64(11, "ns")),
    ],
)
def test_identity_and_birth_order_scalars_require_integer_types(
    location, value
):
    frame, births, context = _frame(), _births([11]), _context()
    if location == "roster":
        frame["person_id"] = frame["person_id"].astype(object)
        frame.loc[0, "person_id"] = value
    else:
        column = "parent_person_id" if location == "mother" else "birth_order"
        births[column] = pd.Series([value], dtype=object)
    with pytest.raises(NewbornPacketRefused, match="NEWBORN_PACKET_REFUSED"):
        _append(frame, births, context)
    assert context.synthetic_id_allocator.next_id == 100


def test_float_roster_identifiers_are_refused_before_a_parent_lookup():
    frame, context = _frame(), _context()
    frame["person_id"] = frame["person_id"].astype("float64")
    with pytest.raises(NewbornPacketRefused, match="NEWBORN_PACKET_REFUSED"):
        _append(frame, _births([11]), context)
    assert context.synthetic_id_allocator.next_id == 100


def test_a_floated_neighboring_large_mother_id_cannot_select_another_woman():
    large = 2**53
    frame = _frame().iloc[:2].copy()
    frame["person_id"] = pd.Series([large, large + 1], dtype="Int64")
    frame["weight"] = [1.0, 9.0]
    births = _births([large + 1])
    births["parent_person_id"] = births["parent_person_id"].astype("float64")
    assert births["parent_person_id"].iloc[0] == large
    context = replace(_context(), person_ordinals={large: 0, large + 1: 1})
    with pytest.raises(NewbornPacketRefused, match="NEWBORN_PACKET_REFUSED"):
        _append(frame, births, context, _marital(births, pd.DataFrame()))
    assert context.synthetic_id_allocator.next_id == 100


@settings(max_examples=6, deadline=None, derandomize=True)
@given(count=st.integers(1, 100))
def test_whole_floating_birth_counts_are_refused_before_allocation(count):
    births, context = _births([11]), _context()
    births["birth_order"] = pd.Series([float(count)], dtype=object)
    with pytest.raises(NewbornPacketRefused, match="NEWBORN_PACKET_REFUSED"):
        _append(births=births, context=context)
    assert context.synthetic_id_allocator.next_id == 100


@pytest.mark.parametrize(
    "mother,link,reason",
    [
        (11, np.timedelta64(44, "ns"), pd.NA),
        (11, np.datetime64(44, "ns"), pd.NA),
        (33, np.datetime64("NaT", "ns"), UNLINKED_PARTNER_UNKNOWN),
        (33, np.timedelta64("NaT", "ns"), UNLINKED_PARTNER_UNKNOWN),
    ],
)
def test_temporal_callback_links_are_never_identifiers(mother, link, reason):
    context = _context()
    with pytest.raises(NewbornPacketRefused, match="second-parent IDs"):
        _append(
            births=_births([mother]),
            context=context,
            second_parents=lambda *args: {mother: (link, reason)},
        )
    assert context.synthetic_id_allocator.next_id == 100


@settings(max_examples=6, deadline=None, derandomize=True)
@given(
    count=st.integers(1, 100),
    integer_type=st.sampled_from([int, np.int32, np.int64]),
)
def test_object_columns_accept_actual_integer_ids_and_birth_counts(
    count, integer_type
):
    frame = _frame()
    frame["person_id"] = pd.Series(
        [integer_type(person) for person in PERSONS], dtype=object
    )
    births = _births([11])
    births["parent_person_id"] = pd.Series([integer_type(11)], dtype=object)
    births["birth_order"] = pd.Series([integer_type(count)], dtype=object)
    actual = _append(frame, births)
    assert actual["parent_person_id"].iloc[-1] == 11
    assert actual["birth_order"].iloc[-1] == count
    assert str(actual["person_id"].dtype) == "Int64"


@pytest.mark.parametrize(
    "value",
    [
        True,
        np.True_,
        "101",
        object(),
        101.5,
        np.inf,
        -np.inf,
        float(2**53),
        -float(2**53),
    ],
)
def test_household_id_scalars_refuse_inexact_or_nonnumeric_values(value):
    frame, context = _frame(), _context()
    frame["household_id"] = frame["household_id"].astype(object)
    frame.loc[0, "household_id"] = value
    with pytest.raises(NewbornPacketRefused, match="NEWBORN_PACKET_REFUSED"):
        _append(frame, _births([11]), context)
    assert context.synthetic_id_allocator.next_id == 100


@settings(max_examples=12, deadline=None, derandomize=True)
@given(
    column=st.sampled_from(
        ["year", "age", "birth_year", "household_id", PARITY_COLUMN]
    ),
    value=st.sampled_from([True, np.True_, "1", 1.5, np.inf, float(2**53)]),
)
def test_known_integer_packet_columns_refuse_invalid_scalars_before_allocation(
    column, value
):
    frame, context = _frame(), _context()
    if column not in frame:
        frame[column] = pd.Series([pd.NA] * len(frame), dtype=object)
    else:
        frame[column] = frame[column].astype(object)
    frame.loc[3, column] = value
    with pytest.raises(NewbornPacketRefused, match="NEWBORN_PACKET_REFUSED"):
        _append(frame, _births([11]), context)
    assert context.synthetic_id_allocator.next_id == 100


@settings(max_examples=6, deadline=None, derandomize=True)
@given(value=st.integers(-(2**53) + 1, 2**53 - 1))
def test_exact_whole_float_household_ids_and_missing_values_remain_exact(
    value,
):
    frame = _frame()
    frame["household_id"] = pd.Series(
        [float(value), pd.NA, 103.0, 101.0, 102.0], dtype="Float64"
    )
    actual = _append(frame, _births([11]))
    assert str(actual["household_id"].dtype) == "Int64"
    assert actual["household_id"].iloc[0] == value
    assert actual["household_id"].iloc[-1] == value
    assert pd.isna(actual["household_id"].iloc[1])


def test_a_birth_without_a_mother_is_refused_as_such():
    births = _births([11])
    births["parent_person_id"] = pd.Series([pd.NA], dtype="Int64")
    _assert_packet_refused(births=births, match="a birth needs a mother")


@pytest.mark.parametrize("year", [YEAR - 1, pd.NA])
def test_mother_must_be_present_in_the_birth_year(year):
    frame = _frame()
    frame.loc[0, "year"] = year
    _assert_packet_refused(frame, _births([11]))


@pytest.mark.parametrize("start", [-(2**63) - 1, 2**63, 100.5, False])
def test_allocator_cannot_leave_the_nullable_integer_namespace(start):
    context = _context(start=start)
    with pytest.raises(IdOrStreamCollision):
        _append(births=_births([11]), context=context)
    assert context.synthetic_id_allocator.next_id is start


@pytest.mark.parametrize(
    "start",
    [
        100.0,
        "100",
        np.True_,
        True,
        np.timedelta64(100, "ns"),
        np.datetime64(100, "ns"),
        np.int8(127),
        np.int32(2**31 - 1),
        np.int64(2**63 - 1),
        np.uint64(100),
    ],
)
def test_allocator_cursor_requires_an_integer_type_without_consumption(start):
    context = _context(start=start)
    with pytest.raises(
        IdOrStreamCollision, match="cursor must be a Python integer"
    ):
        _append(births=_births([11]), context=context)
    assert context.synthetic_id_allocator.next_id is start


def test_python_cursor_at_the_namespace_boundary_checks_the_last_child():
    context = _context(start=2**63 - 2)
    with pytest.raises(IdOrStreamCollision, match="exceed the namespace"):
        _append(context=context)
    assert context.synthetic_id_allocator.next_id == 2**63 - 2
    actual = _append(births=_births([11, 22]), context=context)
    assert _children(actual)["person_id"].tolist() == [2**63 - 2, 2**63 - 1]
    assert context.synthetic_id_allocator.next_id == 2**63


@pytest.mark.parametrize("value", [100.0, "100", True, np.True_])
def test_allocated_identifiers_require_actual_integer_types(value):
    class InvalidIds(SyntheticPersonIdAllocator):
        def allocate(self, count):
            return [value] * count

    allocator = InvalidIds(100)
    context = replace(
        _context(), metadata={"synthetic_id_allocator": allocator}
    )
    with pytest.raises(
        IdOrStreamCollision, match="ID_OR_STREAM_COLLISION"
    ) as caught:
        _append(births=_births([11]), context=context)
    assert allocator.next_id == 100
    assert isinstance(caught.value.__cause__, NewbornPacketRefused)


@pytest.mark.parametrize(
    "returned",
    [[None], [pd.NA], [np.nan], [11], [101], [100.0], [], [100, 101]],
    ids=(
        "none",
        "NA",
        "nan",
        "incumbent",
        "shifted",
        "float",
        "short",
        "long",
    ),
)
def test_allocator_must_return_the_requested_nonmissing_ids(returned):
    class IncorrectIds(SyntheticPersonIdAllocator):
        def allocate(self, count):
            super().allocate(count)
            return returned

    allocator = IncorrectIds(100)
    context = replace(
        _context(), metadata={"synthetic_id_allocator": allocator}
    )
    with pytest.raises(IdOrStreamCollision, match="ID_OR_STREAM_COLLISION"):
        _append(births=_births([11]), context=context)
    assert allocator.next_id == 101


@pytest.mark.parametrize("width", [1, 2])
def test_allocator_must_return_a_vector_after_advancing(width):
    class MatrixIds(SyntheticPersonIdAllocator):
        def allocate(self, count):
            super().allocate(count)
            return pd.array([100] * width, dtype="Int64").reshape(1, width)

    allocator = MatrixIds(100)
    context = replace(
        _context(), metadata={"synthetic_id_allocator": allocator}
    )
    with pytest.raises(IdOrStreamCollision, match="shape"):
        _append(births=_births([11]), context=context)
    assert allocator.next_id == 101


@pytest.mark.parametrize("extra", [False, True])
def test_allocator_checks_both_advertised_and_converted_shape(extra):
    class MisleadingIds(list):
        shape = (1,) if extra else (1, 1)

    class IncorrectShape(SyntheticPersonIdAllocator):
        def allocate(self, count):
            super().allocate(count)
            return MisleadingIds([100, 100] if extra else [100])

    allocator = IncorrectShape(100)
    context = replace(
        _context(), metadata={"synthetic_id_allocator": allocator}
    )
    with pytest.raises(IdOrStreamCollision, match="shape"):
        _append(births=_births([11]), context=context)
    assert allocator.next_id == 101


@pytest.mark.parametrize("error", [KeyError, IndexError, ArithmeticError])
def test_allocator_failure_names_the_collision(error):
    class FailedLookup(SyntheticPersonIdAllocator):
        def allocate(self, count):
            raise error("missing allocator key")

    allocator = FailedLookup(100)
    context = replace(
        _context(), metadata={"synthetic_id_allocator": allocator}
    )
    with pytest.raises(IdOrStreamCollision) as caught:
        _append(births=_births([11]), context=context)
    assert type(caught.value.__cause__) is error
    assert allocator.next_id == 100


@pytest.mark.parametrize("occupied", ["roster", "ordinal", "reserved"])
@settings(max_examples=3, deadline=None, derandomize=True)
@given(position=st.integers(0, 2))
def test_every_predicted_id_must_be_fresh_before_allocation(
    occupied, position
):
    class ForgetfulAllocator(SyntheticPersonIdAllocator):
        def allocate(self, count):
            self.next_id += count
            return list(range(100, 100 + count))

    candidate = 100 + position
    frame, context = _frame(), _context()
    allocator = ForgetfulAllocator(100)
    ordinals = dict(context.person_ordinals)
    if occupied == "ordinal":
        ordinals[candidate] = len(ordinals)
    elif occupied == "reserved":
        allocator.reserved_real_ids = frozenset({candidate})
    else:
        frame.loc[4, "person_id"] = candidate
    context = replace(
        context,
        person_ordinals=ordinals,
        metadata={"synthetic_id_allocator": allocator},
    )
    with pytest.raises(IdOrStreamCollision, match="overlap"):
        _append(frame=frame, context=context)
    assert allocator.next_id == 100


def test_rewind_after_exit_cannot_reissue_an_ordinal_at_the_gate():
    initial = _frame()
    initial["year"] = YEAR - 1
    modules = _gate_modules([])
    rewound = []

    def rewind(frame, context, rng):
        if context.year == YEAR + 1:
            assert 56 not in set(frame["person_id"])
            assert context.person_ordinals[56] == 5
            allocator = context.synthetic_id_allocator
            assert allocator.next_id == 57
            allocator.next_id = 56
            rewound.append(allocator)
        return modules.marital_core(frame, context, rng)

    with pytest.raises(IdOrStreamCollision, match="overlap"):
        run_gate(
            initial,
            replace(modules, marital_core=rewind),
            GateRunRequest(horizon=YEAR + 1, draw_index=0),
        )
    assert [allocator.next_id for allocator in rewound] == [56]


@pytest.mark.parametrize("suffix", [100, 102])
def test_correct_first_id_cannot_hide_a_corrupt_suffix(suffix):
    class BadSuffix(SyntheticPersonIdAllocator):
        def allocate(self, count):
            ids = super().allocate(count)
            ids[-1] = suffix
            return ids

    allocator = BadSuffix(100)
    context = replace(
        _context(), metadata={"synthetic_id_allocator": allocator}
    )
    with pytest.raises(IdOrStreamCollision, match="requested range"):
        _append(births=_births([11, 22]), context=context)
    assert allocator.next_id == 102


@settings(max_examples=4, deadline=None, derandomize=True)
@given(start=st.integers(100, 2**63 - 3), count=st.integers(2, 3))
def test_allocated_ids_must_follow_the_predicted_order(start, count):
    class ReversedIds(SyntheticPersonIdAllocator):
        def allocate(self, count):
            return super().allocate(count)[::-1]

    allocator = ReversedIds(start)
    context = replace(
        _context(), metadata={"synthetic_id_allocator": allocator}
    )
    with pytest.raises(IdOrStreamCollision, match="requested range"):
        _append(births=_births(MOTHERS[:count]), context=context)
    assert allocator.next_id == start + count


@pytest.mark.parametrize("end", [100, 102, np.int64(101), 101.0])
def test_correct_ids_still_require_the_expected_python_cursor(end):
    class IncorrectCursor(SyntheticPersonIdAllocator):
        def allocate(self, count):
            ids = super().allocate(count)
            self.next_id = end
            return ids

    allocator = IncorrectCursor(100)
    context = replace(
        _context(), metadata={"synthetic_id_allocator": allocator}
    )
    with pytest.raises(IdOrStreamCollision, match="incorrect cursor"):
        _append(births=_births([11]), context=context)
    assert allocator.next_id is end


def test_packet_step_requires_a_callable_parent_reader():
    with pytest.raises(TypeError):
        NewbornPacketStep(_pin(), second_parents=None)


@pytest.mark.parametrize(
    "result",
    [
        {},
        {11: (pd.NA, pd.NA)},
        {11: (44, UNLINKED_PARTNER_UNKNOWN)},
        {11: (pd.NA, "invented_reason")},
        {11: (11, pd.NA)},
        {11: (999, pd.NA)},
        None,
        {11: 44},
        {11: (44,)},
        {11: (44, pd.NA, pd.NA)},
    ],
)
def test_custom_parent_reader_cannot_bypass_packet_parent_guards(result):
    context = _context()
    with pytest.raises(NewbornPacketRefused, match="NEWBORN_PACKET_REFUSED"):
        _append(
            births=_births([11]),
            context=context,
            second_parents=lambda *args: result,
        )
    assert context.synthetic_id_allocator.next_id == 100


@pytest.mark.parametrize(
    "result",
    [
        [None] * 11 + [(44, pd.NA)],
        {11: np.array([44, pd.NA], dtype=object)},
        {11: (np.array([44, 55]), pd.NA)},
        {11: (44, np.array([pd.NA, pd.NA], dtype=object))},
        {11: np.array([[44, 55], [pd.NA, pd.NA]], dtype=object)},
        {11: ([44, 55], pd.NA)},
        {11: (44, [UNLINKED_PARTNER_UNKNOWN])},
    ],
)
def test_malformed_parent_callback_values_raise_a_named_refusal(result):
    context = _context()
    with pytest.raises(NewbornPacketRefused, match="NEWBORN_PACKET_REFUSED"):
        _append(
            births=_births([11]),
            context=context,
            second_parents=lambda *args: result,
        )
    assert context.synthetic_id_allocator.next_id == 100


@pytest.mark.parametrize("error", [AttributeError, TypeError, ValueError])
def test_reader_input_errors_receive_a_named_refusal(error):
    def reader(*args):
        raise error("invented reader failure")

    context = _context()
    with pytest.raises(NewbornPacketRefused, match="reader failed"):
        _append(context=context, second_parents=reader)
    assert context.synthetic_id_allocator.next_id == 100


@pytest.mark.parametrize(
    "reason,message",
    [
        (np.void(b"bad"), "must be a string"),
        (42, "must be a string"),
        ("invented_reason", "not registered"),
    ],
)
def test_unlinked_mother_needs_a_registered_string(reason, message):
    context = _context()
    with pytest.raises(NewbornPacketRefused, match=message):
        _append(
            births=_births([33]),
            context=context,
            second_parents=lambda *args: {33: (pd.NA, reason)},
        )
    assert context.synthetic_id_allocator.next_id == 100


def test_reader_reason_uses_the_plain_string_value():
    class Reason(str):
        __hash__ = None

        def __str__(self):
            return "invented_reason"

    result = {33: (pd.NA, Reason(UNLINKED_PARTNER_UNKNOWN))}
    actual = _append(births=_births([33]), second_parents=lambda *args: result)
    reason = actual[SECOND_PARENT_UNLINKED_COLUMN].iloc[-1]
    assert type(reason) is str
    assert reason == UNLINKED_PARTNER_UNKNOWN


@settings(max_examples=4, deadline=None, derandomize=True)
@given(length=st.integers(2, 5))
def test_any_nonscalar_callback_link_is_refused_before_allocation(length):
    context = _context()
    result = {11: (np.full(length, 44), pd.NA)}
    with pytest.raises(NewbornPacketRefused, match="NEWBORN_PACKET_REFUSED"):
        _append(
            births=_births([11]),
            context=context,
            second_parents=lambda *args: result,
        )
    assert context.synthetic_id_allocator.next_id == 100


@pytest.mark.parametrize(
    "mother,result",
    [
        (11, (55, pd.NA)),
        (11, (pd.NA, UNLINKED_PARTNER_UNKNOWN)),
        (33, (44, pd.NA)),
    ],
)
def test_a_callback_cannot_replace_suppress_or_invent_an_authoritative_link(
    mother, result
):
    context = _context()
    with pytest.raises(NewbornPacketRefused, match="NEWBORN_PACKET_REFUSED"):
        _append(
            births=_births([mother]),
            context=context,
            second_parents=lambda *args: {mother: result},
        )
    assert context.synthetic_id_allocator.next_id == 100


@settings(max_examples=6, deadline=None, derandomize=True)
@given(mother=st.sampled_from([11, 22]), suppress=st.booleans())
def test_every_authoritative_link_survives_an_injected_reader(
    mother, suppress
):
    replacement = (
        (pd.NA, UNLINKED_UNPARTNERED)
        if suppress
        else (55 if mother == 11 else 44, pd.NA)
    )
    context = _context()
    with pytest.raises(NewbornPacketRefused, match="NEWBORN_PACKET_REFUSED"):
        _append(
            births=_births([mother]),
            context=context,
            second_parents=lambda *args: {mother: replacement},
        )
    assert context.synthetic_id_allocator.next_id == 100


@settings(max_examples=6, deadline=None, derandomize=True)
@given(
    reason=st.sampled_from(sorted(UNLINKED_REASONS)), draw=st.integers(0, 4)
)
def test_an_injected_reader_can_change_only_a_canonically_unlinked_reason(
    reason, draw
):
    actual = _append(
        births=_births([33]),
        context=_context(draw=draw),
        second_parents=lambda *args: {33: (pd.NA, reason)},
    )
    assert pd.isna(actual[SECOND_PARENT_COLUMN].iloc[-1])
    assert actual[SECOND_PARENT_UNLINKED_COLUMN].iloc[-1] == reason


@pytest.mark.parametrize("column", ["spouse_person_id", "partner_person_id"])
@pytest.mark.parametrize(
    "value", [True, np.True_, "44", 44.5, np.inf, float(2**53)]
)
def test_authoritative_link_scalars_are_validated_before_allocation(
    column, value
):
    state = pd.DataFrame(
        {"person_id": [11], column: pd.Series([value], dtype=object)}
    )
    births, context = _births([11]), _context()
    with pytest.raises(NewbornPacketRefused, match="NEWBORN_PACKET_REFUSED"):
        _append(
            births=births, context=context, marital=_marital(births, state)
        )
    assert context.synthetic_id_allocator.next_id == 100


@pytest.mark.parametrize(
    "location,column,value",
    [
        ("state", "person_id", "11"),
        ("state", "person_id", True),
        ("state", "year", str(YEAR)),
        ("state", "year", np.True_),
        ("state", SPOUSE_ABROAD_COLUMN, "999"),
        ("state", SPOUSE_ABROAD_COLUMN, float(2**53)),
        ("frame", SPOUSE_ABROAD_COLUMN, "999"),
        ("frame", SPOUSE_ABROAD_COLUMN, True),
    ],
)
def test_parent_lookup_and_abroad_markers_validate_integer_scalars(
    location, column, value
):
    frame = _frame()
    state = pd.DataFrame({"person_id": [11], "year": [YEAR]})
    target = state if location == "state" else frame
    if column not in target:
        target[column] = pd.Series([pd.NA] * len(target), dtype=object)
    else:
        target[column] = target[column].astype(object)
    target.loc[0, column] = value
    births, context = _births([11]), _context()
    with pytest.raises(NewbornPacketRefused, match="NEWBORN_PACKET_REFUSED"):
        _append(frame, births, context, _marital(births, state))
    assert context.synthetic_id_allocator.next_id == 100


@settings(max_examples=6, deadline=None, derandomize=True)
@given(
    column=st.sampled_from(["spouse_person_id", "partner_person_id"]),
    dtype=st.sampled_from(["float64", "Float64", object]),
)
def test_authoritative_links_accept_exact_whole_floats_below_the_limit(
    column, dtype
):
    state = pd.DataFrame(
        {
            "person_id": [11],
            "year": pd.Series([float(YEAR)], dtype=dtype),
            column: pd.Series([44.0], dtype=dtype),
        }
    )
    births = _births([11])
    actual = _append(births=births, marital=_marital(births, state))
    assert actual[SECOND_PARENT_COLUMN].iloc[-1] == 44
    assert str(actual[SECOND_PARENT_COLUMN].dtype) == "Int64"


@pytest.mark.parametrize(
    "missing", ["registry", "ordinal", "allocator", "overlap", "reserved"]
)
def test_missing_or_colliding_ids_and_streams_use_the_named_refusal(missing):
    context = _context()
    if missing == "registry":
        context = replace(context, rng_registry=None)
    elif missing == "ordinal":
        context = replace(context, person_ordinals={})
    elif missing == "allocator":
        context = replace(context, metadata={})
    elif missing == "overlap":
        context = _context(start=11)
    else:
        context = replace(
            context,
            metadata={
                "synthetic_id_allocator": SyntheticPersonIdAllocator(
                    100, frozenset({100})
                )
            },
        )
    with pytest.raises(IdOrStreamCollision, match="ID_OR_STREAM_COLLISION"):
        _append(births=_births([11]), context=context)
    if missing == "allocator":
        assert "synthetic_id_allocator" not in context.metadata
    else:
        assert context.synthetic_id_allocator.next_id == (
            11 if missing == "overlap" else 100
        )


@pytest.mark.parametrize("problem", ["registry", "ordinal", "overlap"])
def test_id_and_stream_refusals_leave_the_allocator_untouched(problem):
    start = 11 if problem == "overlap" else 100
    context = _context(start=start)
    if problem == "registry":
        context = replace(context, rng_registry=None)
    elif problem == "ordinal":
        context = replace(context, person_ordinals={})
    with pytest.raises(IdOrStreamCollision, match="ID_OR_STREAM_COLLISION"):
        _append(births=_births([11]), context=context)
    assert context.synthetic_id_allocator.next_id == start


def test_callable_step_uses_its_injected_parent_reader():
    def reader(frame, mothers, marital):
        return {
            mother: (pd.NA, UNLINKED_PARTNER_OUTSIDE_ROSTER)
            for mother in mothers
        }

    births = _births([33])
    step = NewbornPacketStep(_pin(), second_parents=reader)
    actual = step(
        _frame(), _context(), _marital(births), np.random.default_rng(5)
    )
    child = _children(actual).iloc[0]
    assert pd.isna(child[SECOND_PARENT_COLUMN])
    assert (
        child[SECOND_PARENT_UNLINKED_COLUMN] == UNLINKED_PARTNER_OUTSIDE_ROSTER
    )


def test_callable_step_reads_marital_births_and_supports_materializer_partial():
    births = _births([22])
    marital = _marital(births)
    step = NewbornPacketStep(_pin())
    actual = step(_frame(), _context(), marital, np.random.default_rng(5))
    materializer = partial(append_newborn_packet, sex_ratio=_pin())
    expected = materializer(
        _frame(), births, _context(), marital, np.random.default_rng(5)
    )
    assert_frame_equal(actual, expected)
    assert _children(actual)["parent_person_id"].tolist() == [22]


def test_packet_rows_pass_through_the_sealed_mortality_and_aging_steps():
    """A later year's steps read the packet's nullable columns."""
    bands = ((0, 0), (1, 120))
    model = AgeSexMortalityModel(
        bands,
        {
            (AgeSexMortalityModel.band_label(*band), sex): float(band[0] == 0)
            for band in bands
            for sex in ("female", "male")
        },
    )
    packet = _append()
    ordinals = {
        person: index for index, person in enumerate(packet["person_id"])
    }
    later = replace(
        _context(), period_index=2, year=YEAR + 1, person_ordinals=ordinals
    )
    survivors = apply_mortality(
        packet, later, np.random.default_rng(1), model=model
    )
    assert survivors["person_id"].tolist() == sorted(PERSONS)
    aged = advance_age(packet, later, np.random.default_rng(2))
    assert aged["age"].tolist() == [28, 32, 36, 30, 35, 1, 1, 1]
    assert set(aged["year"]) == {YEAR + 1}


def _gate_modules(seen):
    def unchanged(frame, *args):
        return frame

    def mortality(frame, context, rng):
        for _, person in frame.iterrows():
            context.person_generator(
                ProjectionModule.MORTALITY, person["person_id"]
            ).random()
            seen.append((context.year, person["person_id"], person["age"]))
        return frame.loc[frame["person_id"].isin(PERSONS)].copy()

    def marital(frame, context, rng):
        mother = MOTHERS[context.year - YEAR]
        return _marital(_births([mother], year=context.year))

    return PeriodModules(
        mortality=mortality,
        aging=advance_age,
        marital_core=marital,
        fertility=NewbornPacketStep(_pin()),
        disability=unchanged,
        earnings=unchanged,
        claiming=unchanged,
        household_composition=unchanged,
    )


@pytest.mark.parametrize("dtype", ["int64", "uint64", "Int64", "UInt64"])
def test_two_years_keep_integer_carries_and_ledger_weights_exact(dtype):
    """Exercise BirthEntryAdapter through open_population/harness.py:402."""
    large = 2**53 + 1
    initial = _frame()
    initial["year"] = YEAR - 1
    for column in ("weight", "start_weight"):
        initial[column] = pd.Series([large, large, 3, 4, 5], dtype=dtype)
    result = run_gate(
        initial,
        replace(_gate_modules([]), mortality=lambda frame, *args: frame),
        GateRunRequest(horizon=YEAR + 1, draw_index=0),
    )
    assert len(result.events) == 2
    for offset, event in enumerate(result.events):
        assert event.kind == PopulationEventKind.BIRTH
        assert event.year == YEAR + offset
        assert int(event.weight) == large
        for frame in result.projection.slices[offset + 1 :]:
            rows = frame.set_index("person_id")
            for column in ("weight", "start_weight"):
                assert int(rows.at[MOTHERS[offset], column]) == large
                assert int(rows.at[event.person_id, column]) == large


@settings(max_examples=5, deadline=None, derandomize=True)
@given(offset=st.integers(0, 1000))
def test_unsigned_carries_preserve_distinct_large_values(offset):
    frame = _frame()
    large = 2**63 + 2 * offset + 1
    for i, column in enumerate(("weight", "start_weight")):
        frame[column] = pd.Series([large + i, 2, 3, 4, 5], dtype="uint64")
    actual = _append(frame, _births([11]))
    for i, column in enumerate(("weight", "start_weight")):
        assert int(actual[column].iloc[0]) == large + i
        assert int(actual[column].iloc[-1]) == large + i


@pytest.mark.parametrize("dtype", ["uint64", "UInt64"])
@pytest.mark.parametrize("entrant", [66, 2**53 + 1])
def test_matching_unsigned_ids_survive_scheduling_and_birth(dtype, entrant):
    initial = _frame()
    initial["year"] = YEAR - 1
    initial["person_id"] = initial["person_id"].astype(dtype)
    cohort = initial.iloc[[0]].copy()
    cohort["person_id"] = pd.Series([entrant], dtype=dtype)
    result = run_gate(
        initial,
        replace(_gate_modules([]), mortality=lambda frame, *args: frame),
        GateRunRequest(horizon=YEAR, draw_index=0),
        scheduled_entries={YEAR: cohort},
    )
    closing = result.projection.slices[-1]
    assert [int(person) for person in closing["person_id"]] == [
        *PERSONS,
        entrant,
        entrant + 1,
    ]
    assert {int(event.person_id) for event in result.events} == {
        entrant,
        entrant + 1,
    }


@pytest.mark.parametrize("dtype", ["uint64", "UInt64"])
def test_unsigned_scheduled_entrant_and_birth_refuse_promoted_ids(dtype):
    """Catch the float promotion at ``engine/loop.py:281–283``."""
    initial = _frame()
    initial["year"] = YEAR - 1
    cohort = initial.iloc[[0]].copy()
    cohort["person_id"] = pd.Series([66], dtype=dtype)
    modules = _gate_modules([])
    allocators = []

    def fertility(frame, context, marital, rng):
        assert pd.api.types.is_float_dtype(frame["person_id"])
        assert marital.births["parent_person_id"].tolist() == [11]
        allocators.append(context.synthetic_id_allocator)
        return modules.fertility(frame, context, marital, rng)

    with pytest.raises(NewbornPacketRefused, match="roster IDs must hold"):
        run_gate(
            initial,
            replace(
                modules,
                mortality=lambda frame, *args: frame,
                fertility=fertility,
            ),
            GateRunRequest(horizon=YEAR, draw_index=0),
            scheduled_entries={YEAR: cohort},
        )
    assert [allocator.next_id for allocator in allocators] == [67]


@settings(max_examples=4, deadline=None, derandomize=True)
@given(draw=st.integers(0, 5), horizon=st.sampled_from([2027, 2028]))
def test_gate_accounts_labels_delays_mortality_and_repeats_equal_slices(
    draw, horizon
):
    """Births follow mortality in ``engine/loop.py:297–323``."""
    initial = _frame()
    initial["year"] = YEAR - 1
    first_seen, second_seen = [], []
    request = GateRunRequest(horizon=horizon, draw_index=draw)
    first = run_gate(initial, _gate_modules(first_seen), request)
    second = run_gate(initial, _gate_modules(second_seen), request)
    assert first_seen == second_seen
    for actual, expected in zip(
        first.projection.slices, second.projection.slices, strict=True
    ):
        assert_frame_equal(actual, expected)
    births = [
        event
        for event in first.events
        if event.kind == PopulationEventKind.BIRTH
    ]
    deaths = [
        event
        for event in first.events
        if event.kind == PopulationEventKind.DEATH
    ]
    assert len(births) == horizon - (YEAR - 1)
    assert len(deaths) == len(births) - 1
    for period in first.accounting.periods:
        assert period.count_residual == 0
        assert period.weight_residual == 0
        assert period.weights.revaluation.total == 0
    for event in births:
        child = first.projection.slices[event.year - (YEAR - 1)]
        child = child.set_index("person_id").loc[event.person_id]
        assert child["entry_kind"] == "maternal_birth"
        assert child["entry_year"] == event.year
        assert event.entry_kind == "maternal_birth"
        draws = [
            (year, age)
            for year, person, age in first_seen
            if person == event.person_id
        ]
        assert draws == (
            [] if event.year == horizon else [(event.year + 1, 0)]
        )


@pytest.mark.parametrize("mother", [11, 33], ids=("linked", "unlinked"))
@pytest.mark.parametrize(
    "fault,message",
    [
        ("self", "own parent"),
        ("off roster", "off roster"),
        ("unregistered reason", "not registered"),
    ],
)
def test_an_injected_reader_is_refused_for_the_fault_it_makes(
    mother, fault, message
):
    """Each reader guard names its fault, whatever the canonical link."""
    pair = {
        "self": (mother, pd.NA),
        "off roster": (999, pd.NA),
        "unregistered reason": (pd.NA, "invented_reason"),
    }[fault]
    context = _context()
    with pytest.raises(NewbornPacketRefused, match=message):
        _append(
            births=_births([mother]),
            context=context,
            second_parents=lambda *args: {mother: pair},
        )
    assert context.synthetic_id_allocator.next_id == 100


@pytest.mark.parametrize(
    "result",
    [
        {},
        {11: (44, pd.NA)},
        defaultdict(lambda: (pd.NA, UNLINKED_UNPARTNERED)),
    ],
    ids=("empty", "other", "default"),
)
def test_a_reader_must_answer_for_an_unlinked_mother(result):
    """Require an explicit answer even when the mother has no partner."""
    context = _context()
    with pytest.raises(NewbornPacketRefused, match="lost a mother"):
        _append(
            births=_births([33]),
            context=context,
            second_parents=lambda *args: result,
        )
    assert context.synthetic_id_allocator.next_id == 100
    assert 33 not in result


def test_a_reader_must_enumerate_its_answers_before_any_lookup():
    class AlwaysAnswers(Mapping):
        def __init__(self):
            self.lookups = []

        def __len__(self):
            return 0

        def __iter__(self):
            return iter(())

        def __getitem__(self, key):
            self.lookups.append(key)
            return (None, UNLINKED_PARTNER_UNKNOWN)

    result, context = AlwaysAnswers(), _context()
    with pytest.raises(NewbornPacketRefused, match="lost a mother"):
        _append(
            births=_births([33]),
            context=context,
            second_parents=lambda *args: result,
        )
    assert result.lookups == []
    assert context.synthetic_id_allocator.next_id == 100


def test_an_earlier_lookup_cannot_supply_a_missing_later_key():
    class AddsMother(dict):
        def __getitem__(self, key):
            self[33] = (None, UNLINKED_PARTNER_UNKNOWN)
            return super().__getitem__(key)

    result = AddsMother({11: (44, None)})
    context = _context()
    with pytest.raises(NewbornPacketRefused, match="lost a mother"):
        _append(
            births=_births([11, 33]),
            context=context,
            second_parents=lambda *args: result,
        )
    assert 33 not in result
    assert context.synthetic_id_allocator.next_id == 100


def test_a_mother_indexed_series_is_not_a_reader_mapping():
    result = pd.Series({33: (None, UNLINKED_PARTNER_UNKNOWN)})
    assert 33 in result and result[33] == (None, UNLINKED_PARTNER_UNKNOWN)
    context = _context()
    with pytest.raises(NewbornPacketRefused, match="needs a mapping"):
        _append(
            births=_births([33]),
            context=context,
            second_parents=lambda *args: result,
        )
    assert context.synthetic_id_allocator.next_id == 100


def test_reader_uses_indexing_when_get_disagrees():
    class WrongGet(dict):
        def get(self, key, default=None):
            return (None, UNLINKED_PARTNER_UNKNOWN)

    result = WrongGet({33: (None, UNLINKED_UNPARTNERED)})
    actual = _append(births=_births([33]), second_parents=lambda *args: result)
    assert (
        actual[SECOND_PARENT_UNLINKED_COLUMN].iloc[-1] == UNLINKED_UNPARTNERED
    )


def test_reader_indexes_with_the_enumerated_key():
    key = np.uint64(33)

    class ExactKey(dict):
        def __getitem__(self, actual):
            assert actual is key
            return super().__getitem__(actual)

    result = ExactKey({key: (None, UNLINKED_UNPARTNERED)})
    actual = _append(births=_births([33]), second_parents=lambda *args: result)
    assert (
        actual[SECOND_PARENT_UNLINKED_COLUMN].iloc[-1] == UNLINKED_UNPARTNERED
    )


@pytest.mark.parametrize("stage", ["call", "keys", "lookup"])
def test_reader_accounting_error_propagates_unchanged(stage):
    error = AccountingIdentityError("invented reader failure")
    context = _context()

    class FailedReply(dict):
        def keys(self):
            if stage == "keys":
                raise error
            return super().keys()

        def __getitem__(self, key):
            raise error

    def reader(*args):
        if stage == "call":
            raise error
        return FailedReply.fromkeys(MOTHERS)

    with pytest.raises(AccountingIdentityError) as caught:
        _append(context=context, second_parents=reader)
    assert caught.value is error
    assert context.synthetic_id_allocator.next_id == 100


@pytest.mark.parametrize(
    "error", [AttributeError, TypeError, ValueError, OverflowError]
)
def test_every_conversion_failure_becomes_a_named_refusal(monkeypatch, error):
    """A conversion that fails in any of these ways is refused by name."""

    def fail(*arguments):
        raise error("an invented conversion failure")

    monkeypatch.setattr(newborn_module, "_integers_by_value", fail)
    with pytest.raises(
        NewbornPacketRefused, match="invented field must hold"
    ) as caught:
        _integers(pd.Series([1], dtype=object), "invented field")
    assert type(caught.value.__cause__) is error
    births = _births([11])
    births[BIRTH_ORDER_COLUMN] = births[BIRTH_ORDER_COLUMN].astype(object)
    _assert_packet_refused(births=births, match="birth orders must hold")


def _kept(convert, values, strict):
    """Return what a conversion keeps, with None for missing, or a refusal."""
    try:
        converted = convert(values, strict)
    except (NewbornPacketRefused, TypeError, ValueError, OverflowError):
        return "refused"
    return [None if pd.isna(value) else int(value) for value in converted]


def _by_column(values, strict):
    return _integers(values, "invented field", strict=strict)


@pytest.mark.parametrize("mask", [[True, False], [False, False]])
@pytest.mark.parametrize("strict", [True, False])
def test_masked_arrays_refuse_on_both_paths_and_at_allocation(mask, strict):
    values = np.ma.array([1, 2], dtype="uint64", mask=mask)

    class MaskedIds(SyntheticPersonIdAllocator):
        def allocate(self, count):
            return values

    allocator = MaskedIds(1)
    context = replace(
        _context(), metadata={"synthetic_id_allocator": allocator}
    )
    with pytest.raises(NewbornPacketRefused, match="invented field"):
        _by_column(values, strict)
    assert _kept(_integers_by_value, values, strict) == "refused"
    with pytest.raises(IdOrStreamCollision) as caught:
        _append(births=_births([11, 22]), context=context)
    assert isinstance(caught.value.__cause__, NewbornPacketRefused)
    assert allocator.next_id == 1


_LIMIT = 2**53
_REFUSED = "refused"
# Each case gives what a non-strict and a strict field keep.
_CONVERSION_CASES = {
    "float +2**53": (np.array([float(_LIMIT)]), _REFUSED, _REFUSED),
    "float -2**53": (np.array([-float(_LIMIT)]), _REFUSED, _REFUSED),
    "float +(2**53 - 1)": (
        np.array([float(_LIMIT - 1)]),
        [_LIMIT - 1],
        _REFUSED,
    ),
    "float -(2**53 - 1)": (
        np.array([-float(_LIMIT - 1)]),
        [-(_LIMIT - 1)],
        _REFUSED,
    ),
    "float fraction": (np.array([1.0, 2.5]), _REFUSED, _REFUSED),
    "float +inf": (np.array([np.inf]), _REFUSED, _REFUSED),
    "float -inf": (np.array([-np.inf]), _REFUSED, _REFUSED),
    "float -0.0": (np.array([-0.0]), [0], _REFUSED),
    "float empty": (np.array([], dtype=np.float64), [], []),
    "float all missing": (
        np.array([np.nan, np.nan]),
        [None, None],
        [None, None],
    ),
    "float whole and missing": (
        np.array([1.0, np.nan, 3.0]),
        [1, None, 3],
        _REFUSED,
    ),
    "nullable float with NA": (
        pd.array([1.0, pd.NA], dtype="Float64"),
        [1, None],
        _REFUSED,
    ),
    "float32 whole": (
        np.array([3.0, 16777216.0], dtype=np.float32),
        [3, 16777216],
        _REFUSED,
    ),
    "float32 fraction": (
        np.array([0.5], dtype=np.float32),
        _REFUSED,
        _REFUSED,
    ),
    "uint64 above int64": (
        np.array([2**63], dtype=np.uint64),
        _REFUSED,
        _REFUSED,
    ),
    "uint64 small": (np.array([5], dtype=np.uint64), [5], [5]),
    "nullable uint64 above int64": (
        pd.array([2**63], dtype="UInt64"),
        _REFUSED,
        _REFUSED,
    ),
    "numpy bool": (np.array([True, False]), _REFUSED, _REFUSED),
    "nullable boolean": (
        pd.array([True, pd.NA], dtype="boolean"),
        _REFUSED,
        _REFUSED,
    ),
    "int64": (np.array([1, 2**62]), [1, 2**62], [1, 2**62]),
    "nullable int64 with NA": (
        pd.array([1, pd.NA], dtype="Int64"),
        [1, None],
        [1, None],
    ),
    "int8": (np.array([-128, 127], dtype=np.int8), [-128, 127], [-128, 127]),
    "object ints, floats and None": (
        pd.Series([1, 2.0, None], dtype=object),
        [1, 2, None],
        _REFUSED,
    ),
    "object bool": (pd.Series([True], dtype=object), _REFUSED, _REFUSED),
    "object string": (pd.Series(["1"], dtype=object), _REFUSED, _REFUSED),
}


@pytest.mark.parametrize(
    "values, loose, strict",
    _CONVERSION_CASES.values(),
    ids=list(_CONVERSION_CASES),
)
def test_column_conversion_keeps_the_value_rule_at_its_edges(
    values, loose, strict
):
    """Each column converts as the value rule says, at once or by value."""
    for convert in (_by_column, _integers_by_value):
        assert _kept(convert, values, False) == loose
        assert _kept(convert, values, True) == strict


@pytest.mark.parametrize("dtype", ["sparse", "float32", "float64"])
def test_sparse_and_unmasked_nan_columns_follow_the_scalar_rule(dtype):
    if dtype == "sparse":
        values = pd.Series([np.nan, 1.0], dtype=pd.SparseDtype("float64"))
    else:
        values = pd.arrays.FloatingArray(
            np.array([np.nan, 1.0], dtype=dtype), np.array([False, False])
        )
    with np.errstate(invalid="raise"):
        actual = _integers(values, "household IDs")
    assert actual.equals(pd.array([pd.NA, 1], dtype="Int64"))
    assert actual.equals(_integers_by_value(values, False))
    assert _kept(_integers_by_value, values, True) == _REFUSED
    if dtype != "sparse":
        assert not values.isna().any()
        assert np.isnan(values[0])

    frame = _frame().iloc[:2].copy()
    frame["household_id"] = values
    births = _births([11, 22])
    children = _children(_append(frame, births))
    assert children["household_id"].array.equals(actual)
    births[BIRTH_ORDER_COLUMN] = values
    context = _context()
    with pytest.raises(NewbornPacketRefused, match="birth orders must hold"):
        _append(frame, births, context)
    assert context.synthetic_id_allocator.next_id == 100


def test_whole_sparse_households_carry_to_the_right_children():
    frame = _frame()
    frame["household_id"] = pd.Series(
        [101.0, 102.0, 103.0, 101.0, 102.0], dtype=pd.SparseDtype("float64")
    )
    actual = _append(frame)
    assert actual["household_id"].tolist() == [
        101,
        102,
        103,
        101,
        102,
        101,
        102,
        103,
    ]
    assert str(actual["household_id"].dtype) == "Int64"
    frame["person_id"] = frame["household_id"]
    context = _context()
    with pytest.raises(NewbornPacketRefused, match="roster IDs must hold"):
        _append(frame, context=context)
    assert context.synthetic_id_allocator.next_id == 100


@settings(max_examples=12, deadline=None, derandomize=True)
@given(
    dtype=st.sampled_from(["float32", "float64"]),
    pairs=st.lists(
        st.tuples(
            st.sampled_from([1.0, 0.5, np.nan, np.inf, -np.inf]), st.booleans()
        ),
        min_size=1,
        max_size=6,
    ),
    strict=st.booleans(),
)
def test_nullable_float_data_and_masks_agree_with_scalar_conversion(
    dtype, pairs, strict
):
    data, mask = zip(*pairs, strict=True)
    values = pd.arrays.FloatingArray(
        np.array(data, dtype=dtype), np.array(mask)
    )
    with np.errstate(invalid="raise"):
        assert _kept(_by_column, values, strict) == _kept(
            _integers_by_value, values, strict
        )


@settings(max_examples=60, deadline=None, derandomize=True)
@given(
    values=st.lists(
        st.sampled_from(
            [0.0, -0.0, 1.0, -3.0, 0.5, np.nan, np.inf, -np.inf, 1e300]
            + [float(_LIMIT), float(_LIMIT - 1), -float(_LIMIT)]
        ),
        max_size=12,
    ),
    strict=st.booleans(),
)
def test_float_columns_convert_as_the_value_rule_would(values, strict):
    """A float column at once gives what the same values give one by one."""
    column = np.array(values, dtype=np.float64)
    assert _kept(_by_column, column, strict) == _kept(
        _integers_by_value, list(column), strict
    )


@pytest.mark.parametrize(
    "values",
    (
        np.array([1, 2]),
        pd.array([1, pd.NA], dtype="Int64"),
        np.array([1.0, np.nan]),
        pd.array([2.0, pd.NA], dtype="Float64"),
        np.array([3.0], dtype=np.float32),
    ),
    ids=("int64", "nullable int64", "float64", "nullable float", "float32"),
)
def test_integer_and_float_columns_skip_the_value_loop(monkeypatch, values):
    """Convert supported dense numeric columns as a whole."""

    def refuse(*arguments):
        raise AssertionError("a numeric column went value by value")

    monkeypatch.setattr(newborn_module, "_integers_by_value", refuse)
    assert len(_integers(values, "invented field")) == len(values)


@pytest.mark.skipif(
    np.finfo(np.longdouble).nmant <= 52,
    reason="long double is float64 on this platform",
)
def test_a_wide_float_keeps_a_fraction_float64_would_round_away():
    """A long double fraction is refused, not rounded to a whole float64."""
    values = np.array([np.longdouble(2**52) + np.longdouble(0.5)])
    assert values[0] != np.trunc(values[0])
    with pytest.raises(NewbornPacketRefused):
        _integers(values, "invented field")
    frame = _frame().iloc[:1].copy()
    frame["household_id"] = values
    _assert_packet_refused(frame, _births([11]))
