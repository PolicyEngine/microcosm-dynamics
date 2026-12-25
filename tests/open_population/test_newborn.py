"""Invented newborn packets, parent states and design §7 properties."""

from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from dataclasses import fields, replace
from fractions import Fraction
from functools import partial
from inspect import signature
from types import MappingProxyType

import numpy as np
import pandas as pd
import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st
from pandas.testing import assert_frame_equal

from populace_dynamics.cola_track_a.adapters import widowhood_marital_step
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
    ControlSourceUnavailable,
    IdOrStreamCollision,
)
from populace_dynamics.open_population.events import EventLedger
from populace_dynamics.open_population.gates import GateRunRequest, run_gate
from populace_dynamics.open_population.newborn import (
    DECEASED_PARENT_COLUMN,
    NEWBORN_G_FIELDS,
    NEWBORN_G_WORKER_LINKS,
    UNLINKED_PARTNER_DIED,
    UNLINKED_PARTNER_OUTSIDE_ROSTER,
    UNLINKED_PARTNER_UNKNOWN,
    UNLINKED_REASONS,
    UNLINKED_UNPARTNERED,
    NewbornPacketRefused,
    NewbornPacketStep,
    SexRatioPin,
    _integers,
    append_newborn_packet,
    read_second_parents,
)
from populace_dynamics.open_population.schedule import ScheduleIntegerLoss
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


_DEFAULT_PIN = _pin()


def _append(
    frame=None,
    births=None,
    context=None,
    marital=None,
    *,
    sex_ratio=_DEFAULT_PIN,
):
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
        sex_ratio=sex_ratio,
    )


def _with_allocator(allocator):
    return replace(_context(), metadata={"synthetic_id_allocator": allocator})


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


def _packet_step(frame, context, marital, rng):
    """The packet alone, for INVENTED marital results that name mothers only.

    NewbornPacketStep first needs the result to cover the whole roster
    (test_marital_merge.py).
    """
    return append_newborn_packet(
        frame, marital.births, context, marital, rng, sex_ratio=_pin()
    )


def _adapt(frame, context, births=None, state=None):
    step = BirthEntryAdapter(_packet_step, EventLedger())
    return step(
        frame, context, _marital(births, state), np.random.default_rng(0)
    )


# Conventions and the materializer interface.


def test_registered_unlinked_reasons_and_g_field_contract():
    from populace_dynamics.track_b.gross_benefits import Beneficiary, Role

    assert UNLINKED_REASONS == frozenset(
        {
            "unpartnered_mother",
            "partner_outside_roster",
            "partner_unknown",
            "partner_died_in_birth_year",
        }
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
        10**400,
        "0.4",
        None,
    ],
)
def test_sex_ratio_refuses_invalid_shares(share):
    with pytest.raises(NewbornPacketRefused):
        SexRatioPin(share, _source())


@pytest.mark.parametrize("source", [None, "invented", object()])
def test_sex_ratio_requires_a_convention_source(source):
    with pytest.raises(TypeError) as caught:
        SexRatioPin(0.37, source)
    assert isinstance(caught.value, NewbornPacketRefused)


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
    with pytest.raises(TypeError) as caught:
        NewbornPacketStep(None)
    assert isinstance(caught.value, NewbornPacketRefused)
    for births in (_births(), pd.DataFrame()):
        with pytest.raises(TypeError) as caught:
            _append(births=births, context=context, sex_ratio=None)
        assert isinstance(caught.value, NewbornPacketRefused)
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


def test_callable_step_reads_marital_births_and_supports_materializer_partial():
    births = _births([22])
    state = _state().set_index("person_id").reindex(PERSONS).reset_index()
    state = state.astype({"person_id": "Int64"}).assign(year=YEAR)
    marital = _marital(births, state)
    frame = _frame().assign(
        **{
            name: state[name]
            for name in state
            if name not in ("person_id", "year")
        }
    )
    step = NewbornPacketStep(_pin())
    actual = step(frame, _context(), marital, np.random.default_rng(5))
    materializer = partial(append_newborn_packet, sex_ratio=_pin())
    assert list(signature(append_newborn_packet).parameters) == [
        "frame",
        "births",
        "context",
        "marital",
        "rng",
        "sex_ratio",
    ]
    assert [field.name for field in fields(NewbornPacketStep)] == ["sex_ratio"]
    expected = materializer(
        frame, births, _context(), marital, np.random.default_rng(5)
    )
    assert_frame_equal(actual, expected)
    assert _children(actual)["parent_person_id"].tolist() == [22]


# Authoritative parent links and unlinked reasons.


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


@settings(max_examples=4, deadline=None, derandomize=True)
@given(spouse=st.integers(0, 10))
@example(spouse=0)
def test_packet_links_a_resident_spouse_even_with_id_zero(spouse):
    """Keep the resident spouse link (open_population.md:361,447)."""
    frame, state = _frame(), _state()
    frame.at[3, "person_id"] = spouse
    state.at[0, "spouse_person_id"] = spouse
    packet = _append(frame, marital=_marital(state=state))
    children = _children(packet).set_index("parent_person_id")
    link = children.at[11, SECOND_PARENT_COLUMN]
    assert pd.notna(link)
    assert link == spouse
    assert pd.isna(children.at[11, SECOND_PARENT_UNLINKED_COLUMN])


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
    _assert_parent(result, 22, reason=UNLINKED_PARTNER_DIED)
    _assert_parent(result, 33, reason=UNLINKED_PARTNER_OUTSIDE_ROSTER)
    _assert_parent(result, 55, reason=UNLINKED_UNPARTNERED)

    packet = _append(frame, _births([11]), marital=marital)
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
            "marital_status": ["never_married"],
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
            "marital_status": ["never_married"],
            SPOUSE_ABROAD_COLUMN: [pd.NA],
        }
    )
    result = read_second_parents(frame, [11], _marital(state=state))
    _assert_parent(result, 11, reason=UNLINKED_UNPARTNERED)


@pytest.mark.parametrize("dated", [True, False])
@pytest.mark.parametrize(
    "status,reason",
    [
        ("never_married", UNLINKED_UNPARTNERED),
        ("divorced", UNLINKED_UNPARTNERED),
        ("widowed", UNLINKED_UNPARTNERED),
        ("married", UNLINKED_PARTNER_UNKNOWN),
        ("partnered", UNLINKED_PARTNER_UNKNOWN),
        ("invented_status", UNLINKED_PARTNER_UNKNOWN),
        (pd.NA, UNLINKED_PARTNER_UNKNOWN),
    ],
)
def test_only_known_unpartnered_statuses_explain_a_missing_link(
    dated, status, reason
):
    state = pd.DataFrame({"person_id": [11], "marital_status": [status]})
    if dated:
        state["year"] = YEAR
    result = read_second_parents(_frame(), [11], _marital(state=state))
    _assert_parent(result, 11, reason=reason)


@pytest.mark.parametrize("dated", [True, False])
@pytest.mark.parametrize(
    "widowed,late,reason",
    [
        (YEAR, 55, UNLINKED_PARTNER_DIED),
        (YEAR - 1, 55, UNLINKED_UNPARTNERED),
        (YEAR, pd.NA, UNLINKED_UNPARTNERED),
        (pd.NA, 55, UNLINKED_UNPARTNERED),
    ],
)
def test_only_a_known_spouse_who_died_in_the_birth_year_explains_the_gap(
    dated, widowed, late, reason
):
    state = pd.DataFrame(
        {
            "person_id": [11],
            "marital_status": ["widowed"],
            "widowhood_year": pd.array([widowed], dtype="Int64"),
            "late_spouse_person_id": pd.array([late], dtype="Int64"),
        }
    )
    if dated:
        state["year"] = YEAR
    marital = _marital(_births([11]), state)
    _assert_parent(
        read_second_parents(_frame(), [11], marital), 11, reason=reason
    )
    (child,) = _children(
        _append(births=_births([11]), marital=marital)
    ).itertuples()
    assert pd.isna(child.second_parent_person_id)
    if reason == UNLINKED_PARTNER_DIED:
        assert child.deceased_parent_person_id == 55
    else:
        assert pd.isna(child.deceased_parent_person_id)


@settings(max_examples=6, deadline=None, derandomize=True)
@given(
    word=st.text(max_size=12).filter(
        lambda w: w not in ("never_married", "divorced", "widowed")
    ),
    dated=st.booleans(),
)
@example(word="partnered", dated=True)
def test_unrecognized_status_never_establishes_that_a_mother_has_no_partner(
    word, dated
):
    state = _state()
    state.loc[1, "partner_person_id"] = pd.NA
    state.loc[1, "marital_status"] = word
    if dated:
        state["year"] = YEAR
    child = _append(births=_births([22]), marital=_marital(state=state))
    assert (
        child[SECOND_PARENT_UNLINKED_COLUMN].iat[-1]
        == UNLINKED_PARTNER_UNKNOWN
    )


@settings(max_examples=4, deadline=None, derandomize=True)
@given(abroad=st.integers(101, 2**63 - 1))
@example(abroad=999)
def test_absent_state_row_is_unknown_even_with_a_roster_abroad_marker(abroad):
    frame = _frame()
    frame[SPOUSE_ABROAD_COLUMN] = abroad
    state = _state().iloc[1:]
    result = read_second_parents(frame, [11], _marital(state=state))
    _assert_parent(result, 11, reason=UNLINKED_PARTNER_UNKNOWN)


def test_parent_reader_requires_identifiers_on_nonempty_authoritative_state():
    marital = _marital(state=pd.DataFrame({"status": ["never_married"]}))
    with pytest.raises(NewbornPacketRefused):
        read_second_parents(_frame(), [11], marital)
    _assert_packet_refused(births=_births([11]), marital=marital)


def test_marital_person_ids_cannot_be_missing():
    state = _state()
    state.loc[1, "person_id"] = pd.NA
    _assert_packet_refused(
        marital=_marital(state=state), match="nonmissing IDs"
    )


@pytest.mark.parametrize("location", ["roster", "linked", "unlinked"])
@pytest.mark.parametrize(
    "bad", [["bad", "status"], 1, np.ma.array("married", mask=False)]
)
def test_marital_status_requires_a_scalar_even_beside_a_link(location, bad):
    frame, state = _frame(), _state()
    target = frame if location == "roster" else state
    target["marital_status"] = pd.Series([None] * len(target), dtype=object)
    target.at[2 if location == "unlinked" else 0, "marital_status"] = bad
    _assert_packet_refused(
        frame, marital=_marital(state=state), match="scalar"
    )


@pytest.mark.parametrize("column", ["spouse_person_id", "partner_person_id"])
@pytest.mark.parametrize(
    "value",
    [
        True,
        np.True_,
        "44",
        44.5,
        np.inf,
        float(2**53),
        np.timedelta64(44, "ns"),
        np.datetime64(44, "ns"),
    ],
)
def test_authoritative_link_scalars_are_validated_before_allocation(
    column, value
):
    state = pd.DataFrame(
        {"person_id": [11], column: pd.Series([value], dtype=object)}
    )
    _assert_packet_refused(births=_births([11]), marital=_marital(state=state))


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
    _assert_packet_refused(frame, _births([11]), marital=_marital(state=state))


def test_missing_state_year_cannot_hide_or_replace_the_current_link():
    state = pd.DataFrame(
        {
            "person_id": [11, 11, 22],
            "year": pd.array([None, YEAR, None], dtype="Int64"),
            "spouse_person_id": [55, 44, 55],
        }
    )
    result = read_second_parents(_frame(), [11, 22], _marital(state=state))
    _assert_parent(result, 11, link=44)
    _assert_parent(result, 22, reason=UNLINKED_PARTNER_UNKNOWN)


def test_only_the_mothers_year_must_be_unique():
    state = pd.DataFrame(
        {
            "person_id": [11, 11, 11, 22, 22],
            "year": [YEAR, YEAR - 1, YEAR - 1, YEAR, YEAR],
            "partner_person_id": [44, 55, 44, 55, 44],
        },
        index=[0] * 5,
    )
    _assert_parent(
        read_second_parents(_frame(), [11], _marital(state=state)), 11, link=44
    )


# Packet contents, carries and order invariance.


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
    assert set(actual) - set(frame) == {
        "parent_person_id",
        SECOND_PARENT_COLUMN,
        SECOND_PARENT_UNLINKED_COLUMN,
        DECEASED_PARENT_COLUMN,
        BIRTH_ORDER_COLUMN,
        PARITY_COLUMN,
        FOREIGN_BORN_COLUMN,
        "synthetic_entry",
        *OUT_OF_DOMAIN_COLUMNS.values(),
    }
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
        assert all(
            isinstance(flag, (bool, np.bool_)) and not flag
            for flag in incumbents[column]
        )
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


def test_packet_leaves_its_inputs_unchanged():
    frame, births = _frame(), _births()
    frame_before, births_before = frame.copy(), births.copy()
    state = _state()
    before = state.copy()
    _append(frame, births, marital=_marital(births, state))
    assert_frame_equal(state, before)
    assert_frame_equal(frame, frame_before)
    assert_frame_equal(births, births_before)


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
    frame = (
        _frame()
        .drop(columns="weight")
        .astype({"person_id": "UInt16", "age": "int8"})
    )
    context = replace(_context(), rng_registry=None, person_ordinals={})
    births = pd.DataFrame() if empty else _births([999], year=year)
    actual = _append(frame, births, context)
    assert actual is not frame
    assert_frame_equal(actual, frame)
    assert context.synthetic_id_allocator.next_id == 100


@settings(max_examples=4, deadline=None, derandomize=True)
@given(other=st.sampled_from([None, YEAR - 1, YEAR, YEAR + 1]))
@example(other=None)
@example(other=YEAR)
def test_each_birth_needs_a_year_before_filtering(other):
    births = _births([11], year=pd.NA)
    if other is not None:
        births = pd.concat(
            [_births([22], year=other), births], ignore_index=True
        )
    _assert_packet_refused(births=births, match="birth_year")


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


@settings(max_examples=4, deadline=None, derandomize=True)
@given(previous=st.integers(1, 8), current=st.integers(1, 8))
@example(previous=7, current=2)
def test_birth_order_follows_the_current_birth_after_a_prior_birth(
    previous, current
):
    """Take the order from this year's birth (open_population.md:162)."""
    births = pd.concat(
        [
            _births([22], year=YEAR - 1, orders=[previous]),
            _births([11], orders=[current]),
        ],
        ignore_index=True,
    )
    children = _children(_append(births=births))
    assert children["parent_person_id"].tolist() == [11]
    assert children[BIRTH_ORDER_COLUMN].tolist() == [current]


_INTEGER_STORAGE = [
    f"{sign}{bits}"
    for sign in ("int", "Int", "uint", "UInt")
    for bits in (8, 16, 32, 64)
]


@settings(max_examples=28, deadline=None, derandomize=True)
@given(
    ids=st.sampled_from([*_INTEGER_STORAGE, "object"]),
    link=st.sampled_from([*_INTEGER_STORAGE, "object"]),
    carry=st.sampled_from([*_INTEGER_STORAGE, "object", "float64", "Float64"]),
    flag=st.sampled_from(["bool", "boolean", "object"]),
    offset=st.integers(0, 100),
    roster_order=st.permutations(range(5)),
    birth_order=st.permutations(range(3)),
    state_order=st.permutations(range(3)),
)
def test_exact_incumbents_and_children_under_independent_permutations(
    ids, link, carry, flag, offset, roster_order, birth_order, state_order
):
    frame = _frame().astype(
        {
            "person_id": ids,
            "age": "uint8",
            "year": "UInt16",
            "birth_year": "uint32",
        }
    )
    wide = 2**53 + 2 * offset + 1
    base = (
        wide
        if carry in ("int64", "Int64", "uint64", "UInt64", "object")
        else 60
    )
    for name in ("weight", "start_weight", "household_id"):
        storage = (
            "Int64"
            if name == "household_id" and carry in ("float64", "Float64")
            else carry
        )
        frame[name] = pd.Series(range(base, base + 5), dtype=storage)
    for name in (
        "parent_person_id",
        SECOND_PARENT_COLUMN,
        BIRTH_ORDER_COLUMN,
        PARITY_COLUMN,
    ):
        frame[name] = pd.Series([10, 2, 3, 4, 5], dtype=link)
    frame[FOREIGN_BORN_COLUMN] = pd.Series(
        [False, True, False, True, True], dtype=flag
    )
    frame["other"] = pd.Series([2**63 + 1, 3, 4, 5, 6], dtype="uint64")
    frame["date"] = pd.date_range("2020-01-01", periods=5)
    frame["notes"] = pd.Series([["a"], None, 1.25, wide, "text"], dtype=object)
    frame["amount"] = pd.Series([1.5, 2, 3, 4, 5], dtype="float32")
    births = _births(orders=[2, 3, 1])
    state = _state().assign(year=YEAR)
    expected = _append(frame, births, marital=_marital(births, state))
    actual = _append(
        frame.iloc[list(roster_order)],
        births.iloc[list(birth_order)],
        marital=_marital(state=state.iloc[list(state_order)]),
    )
    assert_frame_equal(
        _canonical(actual), _canonical(expected), check_exact=True
    )
    assert_frame_equal(
        expected.loc[:4, frame.columns],
        frame,
        check_dtype=False,
        check_exact=True,
    )
    for name in frame:
        if pd.api.types.is_integer_dtype(frame[name].dtype):
            target = (
                "UInt64"
                if pd.api.types.is_unsigned_integer_dtype(frame[name].dtype)
                else "Int64"
            )
            assert str(actual[name].dtype) == target
            assert [int(x) for x in expected[name][:5]] == [
                int(x) for x in frame[name]
            ]
    for name in ("date", "notes", "amount", "invented_state"):
        assert expected[name].dtype == frame[name].dtype
    children = _children(actual)
    assert children["parent_person_id"].tolist() == list(MOTHERS)
    assert children[SECOND_PARENT_COLUMN].iloc[:2].tolist() == [44, 55]
    assert pd.isna(children[SECOND_PARENT_COLUMN].iat[2])
    assert children[BIRTH_ORDER_COLUMN].tolist() == [2, 3, 1]
    for name in ("weight", "start_weight", "household_id"):
        assert [int(x) for x in children[name]] == [base, base + 1, base + 2]


# Frame labels and required columns.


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


def test_a_partial_column_key_cannot_identify_the_marital_person():
    state = _state()
    state.columns = pd.MultiIndex.from_tuples([(key, 0) for key in state])
    _assert_packet_refused(
        marital=_marital(state=state), match="string labels"
    )


@pytest.mark.parametrize("location", ["roster", "births", "state"])
@pytest.mark.parametrize("label", [[], pd.NA, 1])
def test_labels_must_be_strings_even_when_unused(location, label):
    frame, births, state = _frame(), _births(), _state()
    target = {"roster": frame, "births": births, "state": state}[location]
    target["extra"] = True
    target.columns = pd.Index([*target.columns[:-1], label], dtype=object)
    _assert_packet_refused(
        frame, births, marital=_marital(births, state), match="string labels"
    )


@pytest.mark.parametrize("where", ["roster", "births", "state"])
def test_label_rule_precedes_the_no_birth_copy(where):
    frame, births, state = _frame(), _births([]), _state()
    target = {"roster": frame, "births": births, "state": state}[where]
    target[1] = True
    _assert_packet_refused(
        frame, births, marital=_marital(births, state), match="string labels"
    )


def test_a_row_without_columns_is_not_an_empty_input():
    malformed = pd.DataFrame(index=[0])
    _assert_packet_refused(births=malformed, match="births need")
    _assert_packet_refused(
        marital=_marital(state=malformed), match="needs person_id"
    )


@pytest.mark.parametrize(
    "column", ["parent_person_id", "birth_year", "birth_order"]
)
def test_nonempty_births_require_the_packet_schema(column):
    _assert_packet_refused(births=_births([11]).drop(columns=[column]))


@pytest.mark.parametrize("mothers", [[999], [55], [11, 11]])
def test_invalid_mother_births_are_refused_before_ids_are_allocated(mothers):
    _assert_packet_refused(births=_births(mothers))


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


@pytest.mark.parametrize(
    "column", ["person_id", "year", "age", "sex", "weight"]
)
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


@pytest.mark.parametrize(
    "bad",
    [
        np.array(["female"]),
        np.array(["female", "male"]),
        np.ma.array(["female"], mask=False),
        np.ma.masked,
    ],
)
def test_array_sex_is_never_a_maternal_string(bad):
    frame, context = _frame(), _context()
    frame["sex"] = frame["sex"].astype(object)
    frame.at[0, "sex"] = bad
    with pytest.raises(NewbornPacketRefused, match="sex female"):
        _adapt(frame, context)
    assert context.synthetic_id_allocator.next_id == 100


def test_categorical_sex_preserves_values_and_admits_both_child_labels():
    frame = _frame().astype({"sex": "category"})
    actual = _append(frame)
    assert isinstance(actual["sex"].dtype, pd.StringDtype)
    assert actual["sex"].tolist() == _append()["sex"].tolist()


# Maternal weight and optional carries.


@pytest.mark.parametrize("carried", ["household_id", "start_weight"])
def test_optional_maternal_columns_are_not_created_when_absent(carried):
    frame = _frame().drop(columns=[carried])
    actual = _append(frame, _births([11]))
    assert carried not in actual


@pytest.mark.parametrize(
    "bad",
    [
        np.ma.array(5, mask=False),
        None,
        pd.NA,
        np.nan,
        np.inf,
        -np.inf,
        -1,
        "1",
        True,
        np.bool_(False),
        [2],
        1 + 2j,
        Fraction(1, 2),
        10**400,
        np.timedelta64(1, "s"),
    ],
)
def test_bad_maternal_weights_stop_before_the_adapter_allocates(bad):
    frame, context = _frame(), _context()
    frame["weight"] = pd.Series([1, bad, 3, 4, 5], dtype=object)
    with pytest.raises(NewbornPacketRefused, match="weight"):
        _adapt(frame, context)
    assert context.synthetic_id_allocator.next_id == 100


def test_exact_object_weights_and_unsigned_households_reach_the_adapter():
    frame = _frame()
    frame["weight"] = pd.Series([2**63, 2**53 + 1, 2, 3, 4], dtype=object)
    frame["household_id"] = pd.Series(
        [2**64 - 1, 2**53 + 1, 3, 4, 5], dtype="UInt64"
    )
    children = _children(_adapt(frame, _context(), _births([22, 11])))
    assert children["weight"].tolist() == [2**63, 2**53 + 1]
    assert [int(h) for h in children["household_id"]] == [2**64 - 1, 2**53 + 1]


def test_zero_weight_and_missing_optional_carries_are_valid():
    frame = _frame()
    frame.loc[0, "weight"] = 0
    frame.loc[0, ["household_id", "start_weight"]] = pd.NA
    actual = _adapt(frame, _context(), _births([11]))
    assert actual["weight"].iat[-1] == 0
    assert pd.isna(actual["household_id"].iat[-1])
    assert pd.isna(actual["start_weight"].iat[-1])


@settings(max_examples=5, deadline=None, derandomize=True)
@given(offset=st.integers(0, 1000))
def test_unsigned_carries_preserve_distinct_large_values(offset):
    frame = _frame()
    large = 2**63 + 2 * offset + 1
    for i, column in enumerate(("weight", "start_weight", "household_id")):
        frame[column] = pd.Series([large + i, 2, 3, 4, 5], dtype="uint64")
    actual = _append(frame, _births([11]))
    for i, column in enumerate(("weight", "start_weight", "household_id")):
        assert int(actual[column].iloc[0]) == large + i
        assert int(actual[column].iloc[-1]) == large + i


@pytest.mark.parametrize(
    "column", ["person_id", "household_id", "weight", "start_weight", "age"]
)
@pytest.mark.parametrize("dtype", ["category", pd.SparseDtype("int64", 0)])
def test_packet_numbers_refuse_categorical_and_sparse_storage(column, dtype):
    frame = _frame()
    frame[column] = pd.Series([11, 22, 33, 44, 55], dtype=dtype)
    _assert_packet_refused(frame)


@pytest.mark.parametrize(
    "column", ["sex", FOREIGN_BORN_COLUMN, SECOND_PARENT_UNLINKED_COLUMN]
)
def test_sparse_packet_fields_refuse_before_allocation(column):
    frame = _frame()
    values = frame["sex"].tolist() if column == "sex" else [False] * 5
    frame[column] = pd.arrays.SparseArray(values)
    _assert_packet_refused(frame, match=column)


@settings(max_examples=4, deadline=None, derandomize=True)
@given(start=st.integers(1, 100))
@example(start=1)
def test_adapter_keeps_unrelated_non_native_values(start):
    frame = _frame()
    dtype = np.dtype("f8").newbyteorder("S")
    frame["extra"] = np.arange(start, start + len(frame), dtype=dtype)
    packet = _append(frame, _births([11]))
    actual = _adapt(frame, _context(), _births([11]))
    for result in (packet, actual):
        assert result["extra"].tolist()[:-1] == list(
            range(start, start + len(frame))
        )
        assert pd.isna(result["extra"].iat[-1])
    assert_frame_equal(_append(frame, _births([])), frame, check_exact=True)


@pytest.mark.parametrize(
    "column,kind",
    [("extra", "f8"), ("parent_person_id", "i8"), (BIRTH_ORDER_COLUMN, "i8")],
)
def test_non_native_births_beside_another_year_give_the_same_packet(
    column, kind
):
    births = pd.concat(
        [_births([22]), _births([11], year=YEAR - 1)], ignore_index=True
    )
    births["extra"] = [1, 2]
    dtype = np.dtype(kind).newbyteorder("S")
    births[column] = births[column].to_numpy(dtype=kind).astype(dtype)
    assert births[column].dtype == dtype
    assert_frame_equal(
        _append(births=births), _append(births=_births([22])), check_exact=True
    )


@pytest.mark.parametrize(
    "column,kind",
    [("weight", "f8"), ("start_weight", "f8"), ("household_id", "i8")],
)
def test_adapter_refuses_non_native_carries_before_allocation(column, kind):
    frame, context = _frame(), _context()
    dtype = np.dtype(kind).newbyteorder("S")
    frame[column] = np.arange(1, 6, dtype=dtype)
    with pytest.raises(NewbornPacketRefused, match=rf"{column}.*{dtype}"):
        _adapt(frame, context, _births([11]))
    assert context.synthetic_id_allocator.next_id == 100


@settings(max_examples=4, deadline=None, derandomize=True)
@given(start=st.integers(0, 2**60), floating=st.booleans())
@example(start=2**53, floating=False)
@example(start=0, floating=True)
def test_interval_storage_survives_quiet_years_and_refuses_births(
    start, floating
):
    frame = _frame()
    breaks = np.arange(start, start + 6, dtype="int64")
    if floating:
        breaks = breaks.astype("float64")
    frame["band"] = pd.arrays.IntervalArray.from_breaks(breaks)
    quiet = _append(frame, _births([11], year=YEAR - 1))
    assert quiet is not frame
    assert_frame_equal(quiet, frame, check_exact=True)
    _assert_packet_refused(frame, match="band.*interval")


# Boolean flags.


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


def test_flag_conversion_errors_refuse_before_allocation(monkeypatch):
    def fail(values):
        raise TypeError("invented flag conversion failure")

    monkeypatch.setattr(newborn_module, "_flags", fail)
    frame = _frame()
    frame["synthetic_entry"] = False
    _assert_packet_refused(frame, match="invalid roster storage")


@pytest.mark.parametrize(
    "column",
    ["synthetic_entry", FOREIGN_BORN_COLUMN, *OUT_OF_DOMAIN_COLUMNS.values()],
)
@pytest.mark.parametrize("invalid", ["false", 2, 1.0, 0, 1])
def test_flags_refuse_nonboolean_values_before_allocation(column, invalid):
    frame = _frame()
    frame[column] = invalid
    _assert_packet_refused(frame, match="boolean flags")


@settings(max_examples=6, deadline=None, derandomize=True)
@given(
    values=st.lists(st.booleans(), min_size=5, max_size=5),
    dtype=st.sampled_from(["object", "boolean", "bool"]),
)
def test_boolean_flags_retain_their_values(values, dtype):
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


@pytest.mark.parametrize(
    "value", [0, 1, np.uint64(1), np.ma.array(True, mask=False)]
)
def test_object_flags_do_not_coerce_numbers_or_arrays(value):
    frame = _frame()
    frame["synthetic_entry"] = pd.Series(
        [value, None, True, False, pd.NA], dtype=object
    )
    _assert_packet_refused(frame, match="boolean flags")


# Identity, year and count domains.


@pytest.mark.parametrize("location", ["roster", "births", "state"])
def test_identity_columns_refuse_categorical_storage(location):
    frame, births, state = _frame(), _births(), _state()
    target = {"roster": frame, "births": births, "state": state}[location]
    column = "parent_person_id" if location == "births" else "person_id"
    target[column] = target[column].astype("category")
    _assert_packet_refused(
        frame, births, marital=_marital(births, state), match="integer IDs"
    )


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


_STATE_LINKS = (
    "spouse_person_id",
    "partner_person_id",
    SPOUSE_ABROAD_COLUMN,
    "late_spouse_person_id",
)
_ROSTER_LINKS = (
    *_STATE_LINKS,
    "parent_person_id",
    SECOND_PARENT_COLUMN,
    DECEASED_PARENT_COLUMN,
)
_STATE_NUMBERS = (
    "person_id",
    "year",
    "spouse_abroad_year",
    "widowhood_year",
    *_STATE_LINKS,
)


@pytest.mark.parametrize(
    "location,column",
    [("state", name) for name in _STATE_NUMBERS]
    + [
        ("births", name)
        for name in ("parent_person_id", "birth_year", BIRTH_ORDER_COLUMN)
    ]
    + [
        ("roster", name)
        for name in (
            *_STATE_NUMBERS,
            "age",
            "birth_year",
            "household_id",
            "parent_person_id",
            SECOND_PARENT_COLUMN,
            BIRTH_ORDER_COLUMN,
            PARITY_COLUMN,
        )
    ],
)
@settings(max_examples=3, deadline=None, derandomize=True)
@given(dtype=st.sampled_from(["float64", "Float64", "object"]))
def test_every_integer_field_refuses_whole_floats(location, column, dtype):
    frame, births, state = _frame(), _births([11]), _state().assign(year=YEAR)
    target = {"roster": frame, "births": births, "state": state}[location]
    if column not in target:
        target[column] = 7
    values = target[column].astype("float64")
    target[column] = values.astype(dtype)
    _assert_packet_refused(
        frame,
        births,
        marital=_marital(births, state),
        match=rf"{column}.*{dtype}",
    )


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
        ("order", "1"),
        ("order", True),
        ("order", np.True_),
        ("order", np.timedelta64(11, "ns")),
        ("order", np.datetime64(11, "ns")),
    ],
)
def test_identity_and_birth_order_scalars_refuse_invalid_types(
    location, value
):
    frame, births = _frame(), _births([11])
    if location == "roster":
        frame["person_id"] = frame["person_id"].astype(object)
        frame.loc[0, "person_id"] = value
    else:
        column = "parent_person_id" if location == "mother" else "birth_order"
        births[column] = pd.Series([value], dtype=object)
    _assert_packet_refused(frame, births)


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
        pd.NaT,
        object(),
        101.5,
        np.inf,
        -np.inf,
        float(2**53),
        -float(2**53),
    ],
)
def test_household_id_scalars_refuse_inexact_or_nonnumeric_values(value):
    frame = _frame()
    frame["household_id"] = frame["household_id"].astype(object)
    frame.loc[0, "household_id"] = value
    _assert_packet_refused(frame, _births([11]))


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
    frame = _frame()
    if column not in frame:
        frame[column] = pd.Series([pd.NA] * len(frame), dtype=object)
    else:
        frame[column] = frame[column].astype(object)
    frame.loc[3, column] = value
    _assert_packet_refused(frame, _births([11]))


@pytest.mark.parametrize("missing", [None, np.nan, pd.NA])
def test_missing_object_integers_survive_until_aging(missing):
    frame = _frame()
    frame["age"] = pd.Series([missing, 31, 35, 29, 34], dtype=object)
    frame["household_id"] = pd.Series([missing, 2, 3, 4, 5], dtype=object)
    packet = _append(frame, _births([11]))
    assert pd.isna(packet["age"].iat[0])
    assert pd.isna(packet["household_id"].iat[-1])
    with pytest.raises(ValueError):
        advance_age(
            packet,
            replace(_context(), year=YEAR + 1),
            np.random.default_rng(0),
        )


def test_a_birth_without_a_mother_is_refused_as_such():
    births = _births([11])
    births["parent_person_id"] = pd.Series([pd.NA], dtype="Int64")
    _assert_packet_refused(births=births, match="a birth needs a mother")


@pytest.mark.parametrize("year", [YEAR - 1, pd.NA])
def test_mother_must_be_present_in_the_birth_year(year):
    frame = _frame()
    frame.loc[0, "year"] = year
    _assert_packet_refused(frame, _births([11]))


@pytest.mark.parametrize(
    "column",
    ["parent_person_id", BIRTH_ORDER_COLUMN, "household_id", "person_id"],
)
@pytest.mark.parametrize("bad", [2**63, -(2**63) - 1])
def test_object_overflow_cannot_alias_a_neighbor_through_the_adapter(
    column, bad
):
    frame = _frame()
    births, context = _births([11, 22]), _context()
    if column in births:
        births[column] = pd.Series([bad, 22], dtype=object)
        if column == "parent_person_id":
            frame.loc[0, "person_id"] = 2**63 - 1
            context = replace(context, person_ordinals={2**63 - 1: 0, 22: 1})
    else:
        frame[column] = pd.Series([11, 22, 2**53 + 1, 44, bad], dtype=object)
    with pytest.raises(NewbornPacketRefused, match="must hold"):
        _adapt(frame, context, births)
    assert context.synthetic_id_allocator.next_id == 100


@pytest.mark.parametrize(
    "column", ["person_id", "spouse_person_id", PARITY_COLUMN]
)
def test_unsigned_storage_does_not_expand_signed_id_or_count_domains(column):
    frame = _frame()
    frame[column] = pd.Series([11, 22, 33, 44, 2**63], dtype="UInt64")
    _assert_packet_refused(frame, match="must hold")


@pytest.mark.parametrize("column", ["parent_person_id", SECOND_PARENT_COLUMN])
def test_negative_links_cannot_wrap_in_unsigned_columns(column):
    frame, state, births = _frame(), _state(), _births([11])
    frame[column] = pd.Series([1, 2, 3, 4, 5], dtype="UInt16")
    if column == "parent_person_id":
        frame.loc[0, "person_id"] = -11
        births = _births([-11])
    else:
        state.loc[0, "spouse_person_id"] = -44
        frame.loc[3, "person_id"] = -44
    context = replace(_context(), person_ordinals={-11: 0, 11: 1})
    with pytest.raises(NewbornPacketRefused, match=column):
        _append(frame, births, context, _marital(births, state))
    assert context.synthetic_id_allocator.next_id == 100


# Sex streams and projection coordinates.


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


def _expected_sexes(context, period, ordinals):
    return [
        (
            "male"
            if context.rng_registry.tagged_child_generator(
                period,
                ProjectionModule.FERTILITY,
                NEWBORN_SEX_STREAM_TAG,
                ordinal,
            ).random()
            < _pin().share_male
            else "female"
        )
        for ordinal in ordinals
    ]


@pytest.mark.parametrize("period,ordinals", [(1, (2, 1, 0)), (2, (0, 1, 2))])
@settings(max_examples=2, deadline=None, derandomize=True)
@given(extra_draw=st.integers(2, 20))
def test_sex_follows_each_mothers_ordinal_and_current_period(
    period, ordinals, extra_draw
):
    mapping = MappingProxyType(dict(zip(MOTHERS, ordinals, strict=True)))
    distinguished = False
    for draw in (0, 1, extra_draw):
        context = replace(
            _context(draw=draw), period_index=period, person_ordinals=mapping
        )
        children = _children(_append(context=context)).set_index(
            "parent_person_id"
        )
        expected = _expected_sexes(context, period, ordinals)
        assert [children.at[m, "sex"] for m in MOTHERS] == expected
        distinguished |= expected != _expected_sexes(
            context, 1, sorted(ordinals)
        )
    assert distinguished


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


def test_read_only_ordinals_work_without_changing_context():
    ordinals = MappingProxyType({11: np.uint32(0), 22: 1, 33: 2})
    context = replace(_context(), person_ordinals=ordinals)
    assert_frame_equal(_append(context=context), _append())
    assert context.person_ordinals is ordinals
    assert dict(ordinals) == {11: 0, 22: 1, 33: 2}


@pytest.mark.parametrize(
    "invalid",
    [
        defaultdict(int, {11: 0}),
        {11: 0, 22: 0},
        {11: 0, 22: -1},
        {11: 0, 22: None},
        {11: 0, 22: 1.0},
        {11: 0, 22: True},
        {11: 0, 22: np.timedelta64(1, "s")},
        [11, 22],
    ],
)
def test_invalid_ordinals_refuse_before_any_draw_or_allocation(invalid):
    calls = []

    class Streams:
        def tagged_child_generator(self, *args):
            calls.append(args)
            return np.random.default_rng(0)

    context = replace(
        _context(), person_ordinals=invalid, rng_registry=Streams()
    )
    before = invalid.copy()
    with pytest.raises(IdOrStreamCollision):
        _adapt(_frame(), context, _births([11, 22]))
    assert calls == []
    assert invalid == before
    assert context.synthetic_id_allocator.next_id == 100


def test_stream_refusal_on_the_last_coordinate_precedes_all_draws():
    draws = []

    class Streams:
        def tagged_child_generator(self, period, module, tag, ordinal):
            if ordinal == 2:
                raise ValueError("invented coordinate refusal")
            return self

        def random(self):
            draws.append(1)
            return 0.5

    context = replace(_context(), rng_registry=Streams())
    with pytest.raises(IdOrStreamCollision) as caught:
        _append(context=context)
    assert type(caught.value.__cause__) is ValueError
    assert not draws
    assert context.synthetic_id_allocator.next_id == 100


def test_invalid_period_is_a_named_stream_refusal():
    context = replace(_context(), period_index=4)
    with pytest.raises(IdOrStreamCollision):
        _append(context=context)
    assert context.synthetic_id_allocator.next_id == 100


# Allocator freshness, shape and cursor.


@pytest.mark.parametrize("start", [-(2**63) - 1, 2**63])
def test_python_cursor_outside_the_namespace_refuses_before_allocation(start):
    calls = []

    class RecordingAllocator(SyntheticPersonIdAllocator):
        def allocate(self, count):
            calls.append(count)
            return super().allocate(count)

    allocator = RecordingAllocator(start)
    context = _with_allocator(allocator)
    with pytest.raises(IdOrStreamCollision, match="exceed the namespace"):
        _append(births=_births([11]), context=context)
    assert calls == []
    assert allocator.next_id == start


@settings(max_examples=3, deadline=None, derandomize=True)
@given(start=st.integers(-(2**63), -3))
@example(start=-(2**63))
def test_signed_allocation_includes_the_minimum_id(start):
    context = _context(start=start)
    children = _children(_append(context=context))
    assert children["person_id"].tolist() == [start, start + 1, start + 2]
    assert context.synthetic_id_allocator.next_id == start + 3


def test_negative_child_id_requires_a_signed_roster():
    context = _context(start=-1)
    frame = _frame().astype({"person_id": "UInt32"})
    with pytest.raises(IdOrStreamCollision):
        _append(frame, _births([11]), context)
    assert context.synthetic_id_allocator.next_id == -1
    assert _append(_frame(), _births([11]), context)["person_id"].iat[-1] == -1


@pytest.mark.parametrize("kind", [list, tuple])
def test_ordered_integer_sequences_match_the_sealed_vector(kind):
    class SequenceIds(SyntheticPersonIdAllocator):
        def allocate(self, count):
            return kind(super().allocate(count))

    allocator = SequenceIds(2**53 + 1)
    context = _with_allocator(allocator)
    assert _children(_append(context=context))["person_id"].tolist() == list(
        range(2**53 + 1, 2**53 + 4)
    )
    assert allocator.next_id == 2**53 + 4


@pytest.mark.parametrize(
    "result",
    [
        {100: "bad"},
        {100},
        bytes([100]),
        np.array([100], dtype=np.uint64),
        np.array([100], dtype=np.int32),
        np.array([100], dtype=object),
        np.array([[100]], dtype=np.int64),
        np.ma.array([100], dtype=np.int64, mask=False),
        pd.Series([100]),
    ],
)
def test_allocator_rejects_nonvectors_even_with_the_right_first_id(result):
    _assert_bad_vector(result)


def _assert_bad_vector(result, match="shape"):
    """Check the adapter and cursor after a faulty allocator advances."""

    class FaultyVector(SyntheticPersonIdAllocator):
        def allocate(self, count):
            super().allocate(count)
            return result

    allocator = FaultyVector(100)
    with pytest.raises(IdOrStreamCollision, match=match):
        _adapt(_frame(), _with_allocator(allocator), _births([11]))
    assert allocator.next_id == 101


@pytest.mark.parametrize(
    "start",
    [
        100.0,
        100.5,
        False,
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
    context = _with_allocator(allocator)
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
    _assert_bad_vector(returned, "ID_OR_STREAM_COLLISION")


@pytest.mark.parametrize("width", [1, 2])
def test_allocator_must_return_a_vector_after_advancing(width):
    _assert_bad_vector(
        pd.array([100] * width, dtype="Int64").reshape(1, width)
    )


@pytest.mark.parametrize("extra", [False, True])
def test_allocator_checks_both_advertised_and_converted_shape(extra):
    class MisleadingIds(list):
        shape = (1,) if extra else (1, 1)

    _assert_bad_vector(MisleadingIds([100, 100] if extra else [100]))


@pytest.mark.parametrize("error", [KeyError, IndexError, ArithmeticError])
def test_allocator_failure_names_the_collision(error):
    class FailedLookup(SyntheticPersonIdAllocator):
        def allocate(self, count):
            raise error("missing allocator key")

    allocator = FailedLookup(100)
    context = _with_allocator(allocator)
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


@pytest.mark.parametrize(
    "location,column",
    [("roster", name) for name in _ROSTER_LINKS]
    + [("state", name) for name in ("person_id", *_STATE_LINKS)],
)
@pytest.mark.parametrize("dtype", ["Int64", "UInt64"])
@settings(max_examples=4, deadline=None, derandomize=True)
@given(offset=st.sampled_from([-1, 0, 2, 3]))
def test_links_exclude_exactly_the_predicted_range(
    location, column, dtype, offset
):
    """Refuse an ID that a link names or that has a marital row."""
    start = 2**53 + 1
    stop = start + len(MOTHERS)
    link = start + offset
    frame, context = _frame(), _context(start=start)
    state = pd.DataFrame({"person_id": [11, 55], "year": [YEAR, YEAR + 1]})
    target = frame if location == "roster" else state
    other = 11 if column == "person_id" else None
    target[column] = pd.array(
        [other] * (len(target) - 1) + [link], dtype=dtype
    )
    marital = _marital(state=state)
    if start <= link < stop:
        with pytest.raises(
            IdOrStreamCollision, match="ID_OR_STREAM_COLLISION"
        ):
            _append(frame, context=context, marital=marital)
        assert context.synthetic_id_allocator.next_id == start
    else:
        actual = _append(frame, context=context, marital=marital)
        assert _children(actual)["person_id"].tolist() == list(
            range(start, stop)
        )
        assert context.synthetic_id_allocator.next_id == stop


def _assert_marital_id_collision(state, start, column):
    """Refuse ID reuse (open_population.md:470) before engine/loop.py:63."""
    context = _context(start=start)
    with pytest.raises(IdOrStreamCollision, match=f"overlap {column}"):
        _append(context=context, marital=_marital(state=state))
    assert context.synthetic_id_allocator.next_id == start


@settings(max_examples=4, deadline=None, derandomize=True)
@given(start=st.integers(100, 2**63 - 3))
@example(start=100)
def test_prior_marital_row_blocks_the_middle_of_three_newborn_ids(start):
    state = pd.DataFrame(
        {
            "person_id": pd.array([11, start + 1], dtype="UInt64"),
            "year": pd.array([YEAR, YEAR - 1], dtype="Int64"),
        }
    )
    _assert_marital_id_collision(state, start, "person_id")


@settings(max_examples=4, deadline=None, derandomize=True)
@given(start=st.integers(100, 2**63 - 3))
@example(start=100)
def test_undated_partner_link_blocks_the_first_newborn_id(start):
    state = pd.DataFrame(
        {
            "person_id": [11, 22],
            "year": pd.array([YEAR, None], dtype="Int64"),
            "partner_person_id": pd.array([None, start], dtype="UInt64"),
        }
    )
    _assert_marital_id_collision(state, start, "partner_person_id")


@pytest.mark.parametrize("dtype", ["Int64", "UInt64"])
def test_link_at_the_signed_maximum_blocks_the_last_child(dtype):
    frame = _frame()
    frame["late_spouse_person_id"] = pd.array(
        [None] * 4 + [2**63 - 1], dtype=dtype
    )
    context = _context(start=2**63 - 3)
    with pytest.raises(IdOrStreamCollision):
        _append(frame, context=context)
    assert context.synthetic_id_allocator.next_id == 2**63 - 3


@pytest.mark.parametrize("suffix", [100, 102])
def test_correct_first_id_cannot_hide_a_corrupt_suffix(suffix):
    class BadSuffix(SyntheticPersonIdAllocator):
        def allocate(self, count):
            ids = super().allocate(count)
            ids[-1] = suffix
            return ids

    allocator = BadSuffix(100)
    context = _with_allocator(allocator)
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
    context = _with_allocator(allocator)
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
    context = _with_allocator(allocator)
    with pytest.raises(IdOrStreamCollision, match="incorrect cursor"):
        _append(births=_births([11]), context=context)
    assert allocator.next_id is end


# Scalar integer conversion, float precision and masks.


@pytest.mark.parametrize(
    "error", [AttributeError, TypeError, ValueError, OverflowError]
)
def test_every_conversion_failure_becomes_a_named_refusal(monkeypatch, error):
    """A conversion that fails in any of these ways is refused by name."""

    def fail(*arguments):
        raise error("an invented conversion failure")

    monkeypatch.setattr(newborn_module, "_integer", fail)
    with pytest.raises(
        NewbornPacketRefused, match="invented field must hold"
    ) as caught:
        _integers(pd.Series([1], dtype=object), "invented field")
    assert type(caught.value.__cause__) is error
    _assert_packet_refused(
        births=_births([11]), match="birth_year.*Int64.*must hold"
    )


@pytest.mark.parametrize("mask", [[True, False], [False, False]])
def test_masked_arrays_refuse_in_conversion_and_at_allocation(mask):
    values = np.ma.array([1, 2], dtype="uint64", mask=mask)

    class MaskedIds(SyntheticPersonIdAllocator):
        def allocate(self, count):
            return values

    allocator = MaskedIds(1)
    context = _with_allocator(allocator)
    with pytest.raises(NewbornPacketRefused, match="invented field"):
        _integers(values, "invented field")
    with pytest.raises(IdOrStreamCollision, match="shape"):
        _append(births=_births([11, 22]), context=context)
    assert allocator.next_id == 1


@pytest.mark.parametrize(
    "values,expected",
    [
        ([-(2**63), 2**63 - 1, 2**53 + 1], [-(2**63), 2**63 - 1, 2**53 + 1]),
        (np.array([5], dtype=np.uint64), [5]),
        (np.array([1, 2**62]), [1, 2**62]),
        (pd.array([1, pd.NA], dtype="Int64"), [1, None]),
        (np.array([-128, 127], dtype=np.int8), [-128, 127]),
        (
            pd.Series([1, np.nan, None, pd.NA], dtype=object),
            [1, None, None, None],
        ),
    ],
)
def test_integer_conversion_keeps_signed_edges_and_missing_cells(
    values, expected
):
    actual = _integers(values, "invented field")
    assert [None if pd.isna(x) else int(x) for x in actual] == expected


@pytest.mark.parametrize(
    "values",
    [
        np.array([2**63], dtype=np.uint64),
        pd.array([2**63], dtype="UInt64"),
        np.array([True, False]),
        pd.array([True, pd.NA], dtype="boolean"),
        pd.Series([1, 2.0, None], dtype=object),
        pd.Series([True], dtype=object),
        pd.Series(["1"], dtype=object),
        pd.Series([np.float32(1)], dtype=object),
    ],
)
def test_integer_conversion_refuses_overflow_and_other_scalar_types(values):
    with pytest.raises(NewbornPacketRefused, match="invented field"):
        _integers(values, "invented field")


def test_whole_sparse_households_refuse_before_allocation():
    frame = _frame()
    frame["household_id"] = pd.Series(
        [101.0, 102.0, 103.0, 101.0, 102.0], dtype=pd.SparseDtype("float64")
    )
    _assert_packet_refused(frame, match="household_id")
    frame["person_id"] = frame["household_id"]
    _assert_packet_refused(frame, match="person_id.*Sparse")


@settings(max_examples=12, deadline=None, derandomize=True)
@given(
    dtype=st.sampled_from(["float32", "float64"]),
    data=st.lists(
        st.sampled_from([1.0, 0.5, np.nan, np.inf, -np.inf]),
        min_size=5,
        max_size=5,
    ),
    mask=st.lists(st.booleans(), min_size=5, max_size=5),
)
@example(dtype="float32", data=[np.nan, 1.0, 2.0, 3.0, 4.0], mask=[False] * 5)
@example(dtype="float64", data=[1.0] * 5, mask=[True] * 5)
def test_nullable_float_storage_refuses_regardless_of_mask(dtype, data, mask):
    frame = _frame()
    frame["household_id"] = pd.arrays.FloatingArray(
        np.array(data, dtype=dtype), np.array(mask)
    )
    with np.errstate(invalid="raise"):
        _assert_packet_refused(
            frame, match=rf"household_id.*{dtype.capitalize()}"
        )


@settings(max_examples=12, deadline=None, derandomize=True)
@given(value=st.floats(allow_nan=False))
@example(value=-0.0)
@example(value=2**53 - 1.0)
@example(value=-(2**53 - 1.0))
def test_object_cells_refuse_every_non_nan_float(value):
    births = _births([11])
    births["birth_order"] = pd.Series([value], dtype=object)
    _assert_packet_refused(births=births, match="birth_order.*object")


@pytest.mark.skipif(
    np.finfo(np.longdouble).nmant <= 52,
    reason="long double is float64 on this platform",
)
def test_a_wide_float_keeps_a_fraction_float64_would_round_away():
    """Reject a fraction even when float64 would round it to an integer."""
    values = np.array([np.longdouble(2**52) + np.longdouble(0.5)])
    assert values[0] != np.trunc(values[0])
    with pytest.raises(NewbornPacketRefused):
        _integers(values, "invented field")
    frame = _frame().iloc[:1].copy()
    frame["household_id"] = values
    _assert_packet_refused(frame, _births([11]))


# Sealed steps, adapter and projection panel.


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
    """Compare sorted births in storage both fillers can preserve.

    Check the shared columns from engine/steps.py:451–507 except sex.
    """
    frame = _frame()
    births = _births(sorted(mothers))
    expected = materialize_maternal_births(
        frame, births, _context(draw=draw), np.random.default_rng(91)
    )
    actual = _append(frame, births, _context(draw=draw))
    columns = [column for column in expected.columns if column != "sex"]
    assert_frame_equal(actual[columns], expected[columns], check_dtype=False)


@settings(max_examples=3, deadline=None, derandomize=True)
@given(offset=st.integers(0, 100))
@example(offset=0)
def test_sealed_filler_merges_adjacent_unsigned_ids_that_packet_preserves(
    offset,
):
    incumbent = 2**53 + 3 + 4 * offset
    frame = _frame().astype({"person_id": "UInt64"})
    frame.at[4, "person_id"] = incumbent
    births = _births([11])
    sealed = materialize_maternal_births(
        frame, births, _context(start=incumbent + 1), np.random.default_rng(1)
    )
    packet = _append(frame, births, _context(start=incumbent + 1))
    assert [int(i) for i in sealed["person_id"].tail(2)] == [incumbent + 1] * 2
    assert [int(i) for i in packet["person_id"].tail(2)] == [
        incumbent,
        incumbent + 1,
    ]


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
        fertility=_packet_step,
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
        reserved_real_ids=(),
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


def _gate_with_births(initial, marital, allocators, **kwargs):
    """Observe the same allocator the sealed loop passes to fertility."""

    def record(frame, context, rng):
        allocators.append(context.synthetic_id_allocator)
        return marital(frame, context, rng)

    modules = replace(
        _gate_modules([]),
        mortality=lambda frame, *args: frame,
        marital_core=record,
    )
    return run_gate(
        initial,
        modules,
        GateRunRequest(horizon=YEAR + 1, draw_index=0),
        **{"reserved_real_ids": (), **kwargs},
        marital_step_handles_arrivals=True,
    )


def test_gate_protects_an_external_spouse_across_two_birth_years():
    initial = _frame().assign(
        year=YEAR - 1,
        marital_status=["married"] + ["never_married"] * 4,
        spouse_person_id=pd.array([56, None, None, None, None], dtype="Int64"),
        widowhood_year=pd.array([None] * 5, dtype="Int64"),
        late_spouse_person_id=pd.array([None] * 5, dtype="Int64"),
        widowed_in_projection=False,
    )

    def marital(frame, context, rng):
        state = widowhood_marital_step(
            frame, context, rng, roster_ids=frozenset(PERSONS)
        )
        births = _births(
            [11], year=context.year, orders=[context.period_index]
        )
        return replace(state, births=births)

    seen = []
    with pytest.raises(IdOrStreamCollision):
        _gate_with_births(initial, marital, seen)
    assert [allocator.next_id for allocator in seen] == [56]
    result = _gate_with_births(initial, marital, [], reserved_real_ids=[56])
    children = _children(result.projection.slices[-1])
    assert children["person_id"].tolist() == [57, 58]
    assert children[SECOND_PARENT_COLUMN].isna().all()
    assert (
        children[SECOND_PARENT_UNLINKED_COLUMN].tolist()
        == [UNLINKED_PARTNER_OUTSIDE_ROSTER] * 2
    )


@pytest.mark.parametrize("dtype", ["float64", "Float64", "Int64"])
def test_gate_protects_both_panel_links_from_missing_opening_columns(dtype):
    base = 2**53
    initial = _frame().assign(year=YEAR - 1)
    initial["person_id"] = pd.array(
        [base + i for i in (1, 0, 2, 3, 4)], dtype="Int64"
    )
    for column in ("parent_person_id", SECOND_PARENT_COLUMN):
        initial[column] = pd.Series([np.nan] * 5, dtype=dtype)

    def marital(frame, context, rng):
        births = _births(
            [base + 1], year=context.year, orders=[context.period_index]
        )
        state = pd.DataFrame(
            {
                "person_id": [base + 1],
                "year": [context.year],
                "partner_person_id": [base + 3],
            }
        )
        return _marital(births, state)

    seen = []
    if dtype != "Int64":
        with pytest.raises(
            NewbornPacketRefused, match=rf"parent_person_id.*{dtype}"
        ):
            _gate_with_births(initial, marital, seen)
        assert [allocator.next_id for allocator in seen] == [base + 5]
        return
    projection = _gate_with_births(initial, marital, seen).projection
    panel = projection.panel
    assert len(projection.traces) == 2
    for index, trace in enumerate(projection.traces):
        state = trace.authoritative_marital_state
        mother = int(state.births["parent_person_id"].iat[0])
        partner = int(
            state.sim_years.set_index("person_id").at[
                mother, "partner_person_id"
            ]
        )
        child = panel.loc[panel["person_id"] == base + 5 + index]
        assert len(child) == 2 - index
        for column, expected in (
            ("parent_person_id", mother),
            (SECOND_PARENT_COLUMN, partner),
        ):
            assert str(panel[column].dtype) == "Int64"
            assert [int(i) for i in child[column]] == [expected] * len(child)


@settings(max_examples=3, deadline=None, derandomize=True)
@given(household=st.integers(1, 2**63 - 1))
@example(household=101)
@example(household=2**53 + 1)
def test_gate_refuses_a_plain_household_column_floated_by_an_entrant(
    household,
):
    initial = _frame().assign(year=YEAR - 1)
    initial["household_id"] = pd.Series([household, 2, 3, 4, 5], dtype="int64")
    entrant = (
        initial.iloc[[0]].drop(columns="household_id").assign(person_id=66)
    )
    seen = []
    if int(float(household)) == household:
        refusal, message = NewbornPacketRefused, "household_id.*float64"
        cursors = [67]
    else:  # The schedule refuses a join that would round before any draw.
        refusal, message = (
            ScheduleIntegerLoss,
            "household_id changes person 11",
        )
        cursors = []
    with pytest.raises(refusal, match=message):
        _gate_with_births(
            initial,
            _gate_modules([]).marital_core,
            seen,
            scheduled_entries={YEAR: entrant},
        )
    assert [allocator.next_id for allocator in seen] == cursors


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
            reserved_real_ids=(),
        )
    assert [allocator.next_id for allocator in rewound] == [56]


def test_gate_refuses_mixed_object_overflow_before_it_can_change_a_spouse():
    initial = _frame()
    initial["year"] = YEAR - 1
    initial.loc[4, "person_id"] = 2**53
    state = pd.DataFrame(
        {
            "person_id": [11, 22],
            "spouse_person_id": pd.Series([2**63, 2**53 + 1], dtype=object),
        }
    )
    seen = []

    def marital(frame, context, rng):
        seen.append(context.synthetic_id_allocator)
        return _marital(_births([22]), state)

    with pytest.raises(NewbornPacketRefused, match="spouse_person_id"):
        run_gate(
            initial,
            replace(
                _gate_modules([]),
                mortality=lambda frame, *args: frame,
                marital_core=marital,
            ),
            GateRunRequest(horizon=YEAR, draw_index=0),
            reserved_real_ids=[2**53 + 1],
        )
    assert [allocator.next_id for allocator in seen] == [2**53 + 2]


@pytest.mark.parametrize(
    "dtype,entrant",
    [
        (dtype, entrant)
        for dtype in ("uint64", "UInt64")
        for entrant in (66, 2**53 + 1, 2**53 + 3)
    ]
    + [(dtype, 66) for dtype in ("Int16", "Int32", "UInt32")],
)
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
        reserved_real_ids=(),
        marital_step_handles_arrivals=True,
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

    panel = result.projection.panel
    assert not panel.duplicated(["person_id", "year"]).any()
    assert [int(i) for i in panel["person_id"]] == [
        *PERSONS,
        *PERSONS,
        entrant,
        entrant + 1,
    ]
    target = "UInt64" if dtype.lower().startswith("u") else "Int64"
    assert str(closing["person_id"].dtype) == target


def test_panel_preserves_unsigned_household_and_unrelated_full_width_column():
    initial = _frame()
    initial["year"] = YEAR - 1
    initial["household_id"] = pd.Series(
        [2**53 + 1, 22, 33, 44, 55], dtype="uint64"
    )
    initial["tag"] = pd.Series([2**63 + 1, 2, 3, 4, 5], dtype="uint64")
    result = run_gate(
        initial,
        _gate_modules([]),
        GateRunRequest(horizon=YEAR, draw_index=0),
        reserved_real_ids=(),
    )
    panel = result.projection.panel
    for column, value in (("household_id", 2**53 + 1), ("tag", 2**63 + 1)):
        assert str(panel[column].dtype) == "UInt64"
        assert [int(panel[column].iat[i]) for i in (0, 5)] == [value, value]
    assert pd.isna(panel["tag"].iat[-1])
    assert int(panel["household_id"].iat[-1]) == 2**53 + 1


@pytest.mark.parametrize("dtype", ["int64", "Int64", "uint64", "UInt64"])
def test_like_signed_cohorts_before_and_after_a_birth_stay_exact(dtype):
    initial = _frame()
    initial["year"] = YEAR - 1
    initial["person_id"] = initial["person_id"].astype(dtype)
    large = 2**53 + 1
    carries = ("weight", "start_weight", "household_id")
    for name in carries:
        initial[name] = pd.Series([large, large, 3, 4, 5], dtype=dtype)
    entries = {}
    for offset in (0, 1):
        cohort = initial.iloc[[0]].copy()
        cohort["year"] = YEAR - 1 + offset
        cohort["person_id"] = pd.Series([66 + offset], dtype=dtype)
        for name in carries:
            cohort[name] = pd.Series([2], dtype=dtype)
        entries[YEAR + offset] = cohort
    result = run_gate(
        initial,
        replace(_gate_modules([]), mortality=lambda frame, *args: frame),
        GateRunRequest(horizon=YEAR + 1, draw_index=0),
        scheduled_entries=entries,
        reserved_real_ids=(),
        marital_step_handles_arrivals=True,
    )
    panel = result.projection.panel
    assert not panel.duplicated(["person_id", "year"]).any()
    assert [int(x) for x in panel["person_id"]] == [
        *PERSONS,
        *PERSONS,
        66,
        68,
        *PERSONS,
        66,
        67,
        68,
        69,
    ]
    events = [e for e in result.events if e.kind == PopulationEventKind.BIRTH]
    assert [(int(e.person_id), int(e.weight)) for e in events] == [
        (68, large),
        (69, large),
    ]
    for name in carries:
        assert [
            int(x)
            for x in panel.loc[panel["person_id"].isin([11, 22, 68, 69]), name]
        ] == [large] * 9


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

    with pytest.raises(
        NewbornPacketRefused, match="person_id.*[fF]loat64.*must hold"
    ):
        run_gate(
            initial,
            replace(
                modules,
                mortality=lambda frame, *args: frame,
                fertility=fertility,
            ),
            GateRunRequest(horizon=YEAR, draw_index=0),
            scheduled_entries={YEAR: cohort},
            reserved_real_ids=(),
            marital_step_handles_arrivals=True,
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
    first = run_gate(
        initial, _gate_modules(first_seen), request, reserved_real_ids=()
    )
    second = run_gate(
        initial, _gate_modules(second_seen), request, reserved_real_ids=()
    )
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
