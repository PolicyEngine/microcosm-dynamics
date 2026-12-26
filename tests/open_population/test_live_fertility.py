"""Pin live-roster fertility invariants using only invented data.

The differential follows design §7 (``docs/design/open_population.md:448``)
and the maternal kernel at ``engine/marital.py:338–402``. We use no observed
panel or fitted component.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
from decimal import Decimal
from fractions import Fraction
from types import MappingProxyType, SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st
from pandas.testing import assert_frame_equal

from populace_dynamics.engine.accounting import PopulationEventKind
from populace_dynamics.engine.loop import (
    MaritalStepResult,
    PeriodContext,
    PeriodModules,
    ProjectionEngine,
    SyntheticPersonIdAllocator,
)
from populace_dynamics.engine.marital import simulate_maternal_births
from populace_dynamics.engine.rng import (
    ProjectionModule,
    ProjectionRNGRegistry,
)
from populace_dynamics.engine.steps import (
    advance_age,
    materialize_maternal_births,
)
from populace_dynamics.models.family_transitions import simulator as ft_sim
from populace_dynamics.models.family_transitions.components.fertility import (
    FERTILITY_AGE_HI,
    FERTILITY_AGE_LO,
    build_fertility_lookup,
)
from populace_dynamics.open_population.conventions import (
    FOREIGN_BORN_COLUMN,
    LIVE_FERTILITY_STREAM_TAG,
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
    ExtrapolationUndeclared,
    IdOrStreamCollision,
)
from populace_dynamics.open_population.events import FlowEvent
from populace_dynamics.open_population.exits import no_marital_transitions
from populace_dynamics.open_population.gates import GateRunRequest, run_gate
from populace_dynamics.open_population.live_fertility import (
    PARITY_SEED_METHODS,
    BirthDecadeRule,
    BirthDecadeRuleInvalid,
    FertilityDrawInvalid,
    FertilityInputInvalid,
    LaterGenerationUndefined,
    LiveRosterFertility,
    ParitySeed,
    ParitySeedMissing,
)
from populace_dynamics.open_population.schedule import ScheduleIntegerLoss
from populace_dynamics.open_population.streams import DirectRNGStreams

START = 2025
FERTILITY_MARKER = OUT_OF_DOMAIN_COLUMNS["fertility"]
METHODS = ["own_children_in_household", "cps_june_children_ever_born"]
PACKET_COLUMNS = (
    "parent_person_id",
    SECOND_PARENT_COLUMN,
    SECOND_PARENT_UNLINKED_COLUMN,
    "birth_order",
    FOREIGN_BORN_COLUMN,
    "synthetic_entry",
    *OUT_OF_DOMAIN_COLUMNS.values(),
)


def _source(status=ConventionStatus.INVENTED):
    return ConventionSource("invented fertility convention", status)


def _table(probability=1.0, decades=(1990, 2000)):
    return {
        (age, parity, decade): probability
        for age in range(FERTILITY_AGE_LO, FERTILITY_AGE_HI + 1)
        for parity in range(4)
        for decade in decades
    }


def _components(table=None):
    return SimpleNamespace(
        fertility=_table() if table is None else table,
        remarriage={},
    )


def _roster(ids=(17, 4, 31)):
    size = len(ids)
    return pd.DataFrame(
        {
            "person_id": pd.Series(ids, dtype="int64"),
            "year": START,
            "birth_year": pd.Series([2001] * size, dtype="Int64"),
            "age": 999,
            "sex": "female",
            "weight": 1.25,
            "household_id": np.arange(size) + 400,
            PARITY_COLUMN: pd.Series([0] * size, dtype="Int64"),
        }
    )


def _context(frame, *, year=START + 1, draw=0, registry=None):
    return PeriodContext(
        period_index=year - START,
        year=year,
        draw_index=draw,
        metadata={"synthetic_id_allocator": SyntheticPersonIdAllocator(900)},
        rng_registry=(
            DirectRNGStreams(draw, 5) if registry is None else registry
        ),
        person_ordinals={
            person: ordinal
            for ordinal, person in enumerate(sorted(frame["person_id"]))
        },
    )


def _marital():
    return MaritalStepResult(pd.DataFrame(), pd.DataFrame())


def _unchanged(frame, *args):
    return frame


def _unexpected(*args):
    pytest.fail("The step should refuse before calling this adapter.")


def _capture(calls):
    def materialize(frame, births, context, marital, rng):
        calls.append((frame, births.copy(), context, marital, rng))
        if births.empty:
            return frame
        # Keep the supplied generator untouched for the stream checks.
        children = births[
            ["parent_person_id", "birth_year", "birth_order"]
        ].copy()
        children["person_id"] = context.synthetic_id_allocator.allocate(
            len(births)
        )
        children["parent_person_id"] = children["parent_person_id"].astype(
            "Int64"
        )
        if "year" in frame:
            children["year"] = context.year
        if "age" in frame:
            children["age"] = 0
        if FERTILITY_MARKER in frame:
            children[FERTILITY_MARKER] = True
        parents = frame.set_index("person_id")
        for name in ("weight", "household_id", "start_weight"):
            if name in frame:
                children[name] = births["parent_person_id"].map(parents[name])
        return pd.concat([frame, children], ignore_index=True)

    return materialize


def _step(table=None, *, rule=None, draws=None, materialize=None):
    return LiveRosterFertility(
        _components(table),
        (
            BirthDecadeRule("zero_outside_fit", _source())
            if rule is None
            else rule
        ),
        _materializer([]) if materialize is None else materialize,
        draws=draws,
    )


def _once(frame, *, table=None, rule=None, draws=None, context=None):
    step = _step(table, rule=rule, draws=draws, materialize=_unexpected)
    return step.generate_events(
        frame, _context(frame) if context is None else context
    )


def _prepare_ids(frame):
    """Keep the concat at engine/steps.py:507 exact, even for empty links."""
    frame = frame.copy()
    for name in ("person_id", "parent_person_id"):
        values = frame[name] if name in frame else [pd.NA] * len(frame)
        exact = []
        for value in values:
            if name == "parent_person_id" and pd.isna(value):
                exact.append(pd.NA)
            elif (
                type(value) is int
                or isinstance(value, np.integer)
                and value.dtype.kind in "iu"
            ) and -(2**63) <= int(value) < 2**63:
                exact.append(int(value))
            else:
                raise FertilityInputInvalid(f"invalid {name}")
        dtype = "int64" if name == "person_id" else "Int64"
        frame[name] = pd.array(exact, dtype=dtype)
    return frame


def _materializer(records):
    def materialize(frame, births, context, marital, rng):
        records.append((context.year, births.copy()))
        current = births.loc[births["birth_year"] == context.year]
        if current.empty:
            return frame.copy()
        frame = _prepare_ids(frame)
        output = materialize_maternal_births(frame, current, context, rng)
        children = ~output["person_id"].isin(frame["person_id"])
        if "birth_order" in frame:
            # The sealed append allocates in event order (engine/steps.py:485–507).
            rows = output.loc[children, "person_id"].sort_values().index
            output.loc[rows, "birth_order"] = current["birth_order"].to_numpy(
                dtype="int64"
            )
        if FERTILITY_MARKER not in output:
            output[FERTILITY_MARKER] = False
        output.loc[children, FERTILITY_MARKER] = True
        # The blank child columns start as objects (engine/steps.py:485–487).
        for name, dtype in frame.dtypes.items():
            if output[name].dtype == dtype:
                continue
            if output[name].isna().any():
                if pd.api.types.is_integer_dtype(dtype):
                    dtype = (
                        "UInt64"
                        if pd.api.types.is_unsigned_integer_dtype(dtype)
                        else "Int64"
                    )
                elif pd.api.types.is_bool_dtype(dtype):
                    dtype = "boolean"
            output[name] = output[name].astype(dtype)
        return output

    return materialize


def _modules(step, *, initialize=None, mortality=_unchanged):
    return PeriodModules(
        mortality=mortality,
        aging=advance_age,
        marital_core=no_marital_transitions,
        fertility=step,
        disability=_unchanged,
        earnings=_unchanged,
        claiming=_unchanged,
        household_composition=_unchanged,
        initialize=initialize,
    )


def _canonical(frame):
    return frame.sort_values("person_id").reset_index(drop=True)


@pytest.mark.parametrize("method", METHODS)
def test_parity_seed_has_required_conventions_and_preserves_unseeded_rows(
    method,
):
    frame = _roster()
    frame = frame.drop(columns=PARITY_COLUMN)
    before = frame.copy(deep=True)
    mapping = {17: 6, 4: 0}
    seed = ParitySeed(mapping, method, _source())
    actual = seed.seed(frame)
    assert PARITY_SEED_METHODS == frozenset(METHODS)
    assert_frame_equal(frame, before)
    assert_frame_equal(actual.drop(columns=PARITY_COLUMN), before)
    assert actual[PARITY_COLUMN].dtype == pd.Int64Dtype()
    assert actual[PARITY_COLUMN].tolist()[:2] == [6, 0]
    assert pd.isna(actual.loc[2, PARITY_COLUMN])
    with pytest.raises(TypeError):
        ParitySeed(mapping, method)
    with pytest.raises(TypeError):
        ParitySeed(mapping, source=_source())


@settings(max_examples=12, deadline=None, derandomize=True)
@given(
    parity=st.lists(st.integers(0, 12), min_size=1, max_size=6),
    method=st.sampled_from(METHODS),
)
def test_seed_property_preserves_ids_order_and_exact_counts(parity, method):
    ids = list(range(21, 21 + len(parity)))
    frame = _roster(tuple(reversed(ids)))
    mapping = dict(zip(ids, parity, strict=True))
    output = ParitySeed(mapping, method, _source()).seed(frame)
    assert output["person_id"].tolist() == frame["person_id"].tolist()
    assert output[PARITY_COLUMN].tolist() == [
        mapping[i] for i in reversed(ids)
    ]


@pytest.mark.parametrize("value", [-1, 1.0, 1.5, True, pd.NA, "2", 2**63])
def test_seed_refuses_invalid_parity_values(value):
    with pytest.raises(ParitySeedMissing, match="PARITY_SEED_MISSING"):
        ParitySeed({17: value}, METHODS[0], _source()).seed(_roster())


@pytest.mark.parametrize("person", [999, 17.0, True, "17"])
def test_seed_refuses_off_roster_or_noninteger_ids(person):
    with pytest.raises(ParitySeedMissing, match="PARITY_SEED_MISSING"):
        ParitySeed({person: 0}, METHODS[0], _source()).seed(_roster())


@pytest.mark.parametrize(
    "method,source", [("unknown", _source()), (METHODS[0], None)]
)
def test_seed_refuses_unknown_method_or_non_source(method, source):
    with pytest.raises(ParitySeedMissing, match="PARITY_SEED_MISSING"):
        ParitySeed({}, method, source)


def test_seed_and_step_refuse_duplicate_roster_ids():
    frame = _roster((17, 17))
    with pytest.raises(IdOrStreamCollision, match="ID_OR_STREAM_COLLISION"):
        ParitySeed({17: 0}, METHODS[0], _source()).seed(frame)
    with pytest.raises(IdOrStreamCollision, match="ID_OR_STREAM_COLLISION"):
        _once(frame)


@example(column="person_id")
@example(column=PARITY_COLUMN)
@example(column="birth_year")
@example(column="sex")
@example(column=FERTILITY_MARKER)
@settings(max_examples=4, deadline=None, derandomize=True)
@given(column=st.sampled_from(["weight", "year", "age", "household_id"]))
def test_seed_and_step_refuse_duplicate_columns_before_selection(column):
    frame = _roster((4,))
    frame[FERTILITY_MARKER] = False
    context = _context(frame)
    duplicate = pd.concat([frame, frame[[column]]], axis=1)
    refusal = (
        IdOrStreamCollision if column == "person_id" else FertilityInputInvalid
    )
    with pytest.raises(refusal, match=column):
        ParitySeed({4: 0}, METHODS[0], _source()).seed(duplicate)
    step = _step(draws=_unexpected, materialize=_unexpected)
    with pytest.raises(refusal, match=column):
        step.generate_events(duplicate, context)
    with pytest.raises(refusal, match=column):
        step(duplicate, context, _marital(), None)


def test_multilevel_labels_cannot_select_roster_series():
    frame = _roster((4,))
    context = _context(frame)
    frame.columns = pd.MultiIndex.from_product([frame.columns, ["value"]])
    with pytest.raises(FertilityInputInvalid, match="columns"):
        _once(frame, context=context, draws=_unexpected)


@pytest.mark.parametrize("person", [True, 17.0, "17", 2**63, -(2**63) - 1])
def test_step_refuses_noninteger_or_out_of_range_roster_ids(person):
    frame = _roster((17,))
    frame["person_id"] = pd.Series([person], dtype=object)
    with pytest.raises(IdOrStreamCollision, match="ID_OR_STREAM_COLLISION"):
        _step()(frame, _context(_roster((17,))), _marital(), None)


@example(column="person_id", dtype="uint64")
@example(column="person_id", dtype="float64")
@example(column="parent_person_id", dtype="float64")
@example(column="birth_order", dtype="Int8")
@settings(max_examples=8, deadline=None, derandomize=True)
@given(
    column=st.sampled_from(["person_id", "parent_person_id", "birth_order"]),
    dtype=st.sampled_from(["uint64", "UInt64", "float64", "int32", "Int8"]),
)
def test_step_refuses_inexact_roster_storage_before_draws(column, dtype):
    frame = _roster((17,))
    frame[column] = pd.Series([17], dtype=dtype)
    step = _step(draws=_unexpected, materialize=_unexpected)
    refusal = (
        IdOrStreamCollision if column == "person_id" else FertilityInputInvalid
    )
    with pytest.raises(refusal, match=column):
        step(frame, _context(frame), _marital(), None)


def test_nullable_ids_require_a_value_and_links_may_be_plain_signed():
    frame = _roster((17,))
    context = _context(frame)
    frame["person_id"] = pd.array([pd.NA], dtype="Int64")
    with pytest.raises(IdOrStreamCollision, match="person_id"):
        _once(frame, draws=_unexpected, context=context)
    frame["person_id"] = pd.array([17], dtype="Int64")
    frame["parent_person_id"] = np.array([9], dtype="int64")
    _, births = _once(frame, context=context)
    assert births["parent_person_id"].tolist() == [17]


@example(column="parity", dtype="float64")
@example(column="parity", dtype="Int8")
@example(column="parity", dtype="object")
@example(column="parent_person_id", dtype="float64")
@example(column="person_id", dtype="float64")
@example(column="person_id", dtype="uint64")
@example(column="birth_order", dtype="object")
@example(column="birth_order", dtype="float64")
@settings(max_examples=6, deadline=None, derandomize=True)
@given(
    column=st.sampled_from(
        ["person_id", "parent_person_id", "parity", "birth_order"]
    ),
    dtype=st.sampled_from(["Float64", "float64", "object", "Int32"]),
)
def test_refuse_unusable_return_storage_in_the_current_year(column, dtype):
    frame = _roster((17,))

    def wrong_storage(*args):
        out = _capture([])(*args)
        values = out[column]
        if dtype == "object":
            values = values.astype(float)
        out[column] = values.astype(dtype)
        return out

    with pytest.raises(AccountingIdentityError, match=column):
        _step(materialize=wrong_storage)(
            frame, _context(frame), _marital(), None
        )


@example(value=np.timedelta64(1, "ns"))
@example(value=np.timedelta64(1, "D"))
@example(value=np.datetime64("2000-01-01"))
@settings(max_examples=4, deadline=None, derandomize=True)
@given(value=st.integers(0, 100).map(lambda n: np.timedelta64(n, "ns")))
def test_temporal_values_never_supply_counts_or_seed_ids(value):
    frame = _roster((4, 17))
    context = _context(frame)
    frame[PARITY_COLUMN] = pd.Series([0, value], dtype=object)
    step = _step(draws=_unexpected, materialize=_unexpected)
    with pytest.raises(ParitySeedMissing):
        step.generate_events(frame, context)
    with pytest.raises(ParitySeedMissing):
        step(frame, context, _marital(), None)
    with pytest.raises(ParitySeedMissing):
        ParitySeed({4: value}, METHODS[0], _source())
    with pytest.raises(ParitySeedMissing):
        ParitySeed({value: 0}, METHODS[0], _source())
    frame[PARITY_COLUMN] = 0
    frame["birth_order"] = pd.Series([pd.NA, value], dtype=object)
    with pytest.raises(FertilityInputInvalid, match="birth_order"):
        step(frame, context, _marital(), None)


@example(value="-")
@example(value=np.timedelta64(1, "D"))
@example(value=0.5)
@example(value=pd.NA)
@example(value=2**53 + 1)
@settings(max_examples=4, deadline=None, derandomize=True)
@given(value=st.text(max_size=8) | st.integers(1, 10))
def test_excluded_parity_must_fit_nullable_storage(value):
    frame = _roster((4, 17))
    frame[FERTILITY_MARKER] = [True, False]
    frame.loc[0, "birth_year"] = START - 60
    frame[PARITY_COLUMN] = pd.Series([value, np.uint64(7)], dtype=object)
    if value is not pd.NA and type(value) is not int:
        with pytest.raises(ParitySeedMissing, match="4.*parity"):
            _step(draws=_unexpected, materialize=_unexpected)(
                frame, _context(frame), _marital(), None
            )
        return
    step = _step(materialize=_capture([]))
    out = step(frame, _context(frame), _marital(), None)
    assert_frame_equal(
        out.iloc[:1][frame.columns],
        frame.iloc[:1].astype({PARITY_COLUMN: "Int64"}),
        check_dtype=False,
        check_exact=True,
    )
    assert out[PARITY_COLUMN].dtype == pd.Int64Dtype()
    assert out["parent_person_id"].dropna().tolist() == [17]
    assert out[PARITY_COLUMN].iat[1] == 8

    def change(updated, *args):
        updated.loc[0, PARITY_COLUMN] = 0
        return _capture([])(updated, *args)

    with pytest.raises(AccountingIdentityError, match="4.*parity"):
        _step(materialize=change)(frame, _context(frame), _marital(), None)


def test_seed_refuses_non_mapping_and_snapshots_the_supplied_mapping():
    with pytest.raises(ParitySeedMissing, match="PARITY_SEED_MISSING"):
        ParitySeed([], METHODS[0], _source())
    mapping = {17: 2}
    seed = ParitySeed(mapping, METHODS[0], _source())
    mapping[17] = 9
    assert seed.seed(_roster((17,)))[PARITY_COLUMN].tolist() == [2]


@pytest.mark.parametrize("status", list(ConventionStatus))
def test_convention_freeze_checks_accept_only_frozen_sources(status):
    source = _source(status)
    seed = ParitySeed({17: 0}, METHODS[0], source)
    step = _step(rule=BirthDecadeRule("refuse", source))
    if status is ConventionStatus.FROZEN:
        assert seed.require_frozen() is None
        assert step.require_frozen() is None
    else:
        with pytest.raises(ParitySeedMissing, match=source.record):
            seed.require_frozen()
        with pytest.raises(ExtrapolationUndeclared, match=source.record):
            step.require_frozen()


@pytest.mark.parametrize(
    "kind,continuation,source",
    [
        ("unknown", None, _source()),
        ("continue_from", None, _source()),
        ("continue_from", 1990.0, _source()),
        ("continue_from", True, _source()),
        ("refuse", 1990, _source()),
        ("zero_outside_fit", 1990, _source()),
        ("refuse", None, None),
    ],
)
def test_decade_rule_refuses_invalid_declarations(kind, continuation, source):
    with pytest.raises(
        BirthDecadeRuleInvalid, match="BIRTH_DECADE_RULE_INVALID"
    ):
        BirthDecadeRule(kind, source, continuation)


def test_continuation_must_name_a_decade_in_the_fit():
    with pytest.raises(ExtrapolationUndeclared, match="absent from the fit"):
        _step(rule=BirthDecadeRule("continue_from", _source(), 1980))


def test_live_step_requires_rule_and_materializer():
    with pytest.raises(TypeError):
        LiveRosterFertility(_components(), materialize=_unexpected)
    with pytest.raises(TypeError):
        LiveRosterFertility(
            _components(), BirthDecadeRule("refuse", _source())
        )
    with pytest.raises(TypeError):
        BirthDecadeRule("refuse")


@pytest.mark.parametrize("keyword", ["materialize", "draws"])
def test_step_refuses_noncallable_adapters(keyword):
    with pytest.raises(FertilityInputInvalid, match="FERTILITY_INPUT_INVALID"):
        _step(**{keyword: 7})


@pytest.mark.parametrize("rule", [None, "refuse", _source()])
def test_step_refuses_nonrule_declarations(rule):
    with pytest.raises(
        BirthDecadeRuleInvalid, match="BIRTH_DECADE_RULE_INVALID"
    ):
        LiveRosterFertility(_components(), rule, _unexpected)


@pytest.mark.parametrize(
    "components", [None, SimpleNamespace(), SimpleNamespace(fertility=[])]
)
def test_step_refuses_a_missing_or_nonmapping_fit(components):
    with pytest.raises(FertilityInputInvalid, match="FERTILITY_INPUT_INVALID"):
        LiveRosterFertility(
            components, BirthDecadeRule("refuse", _source()), _unexpected
        )


@pytest.mark.parametrize(
    "key,value",
    [
        ("invalid", 0.5),
        ((FERTILITY_AGE_LO, 0), 0.5),
        ((float(FERTILITY_AGE_LO), 0, 2000), 0.5),
        ((FERTILITY_AGE_LO - 1, 0, 2000), 0.5),
        ((FERTILITY_AGE_HI + 1, 0, 2000), 0.5),
        ((FERTILITY_AGE_LO, -1, 2000), 0.5),
        ((FERTILITY_AGE_LO, 4, 2000), 0.5),
        ((FERTILITY_AGE_LO, True, 2000), 0.5),
        ((FERTILITY_AGE_LO, 0, 2001), 0.5),
        ((FERTILITY_AGE_LO, 0, 2000), True),
        ((FERTILITY_AGE_LO, 0, 2000), "0.5"),
        ((FERTILITY_AGE_LO, 0, 2000), np.nan),
        ((FERTILITY_AGE_LO, 0, 2000), np.inf),
        ((FERTILITY_AGE_LO, 0, 2000), -0.1),
        ((FERTILITY_AGE_LO, 0, 2000), 1.1),
    ],
)
def test_step_refuses_malformed_fitted_cells(key, value):
    with pytest.raises(FertilityInputInvalid, match="FERTILITY_INPUT_INVALID"):
        _step({key: value})


def test_lookup_snapshot_does_not_follow_later_component_mutation():
    table = _table(1.0)
    calls = []
    step = _step(table, materialize=_capture(calls))
    table.clear()
    frame = _roster()
    output = step(frame, _context(frame), _marital(), None)
    assert len(calls) == 1
    assert len(output) == 2 * len(frame)
    assert calls[0][0][PARITY_COLUMN].tolist() == [1, 1, 1]
    assert len(calls[0][1]) == 3


def test_lookup_builds_once_and_matches_the_kernel(monkeypatch):
    from populace_dynamics.open_population import live_fertility

    components = _components(_table(0.37))
    expected = ft_sim._build_lookups(components)
    calls = []

    def build(table):
        actual = build_fertility_lookup(table)
        calls.append(actual)
        return actual

    monkeypatch.setattr(live_fertility, "build_fertility_lookup", build)
    step = LiveRosterFertility(
        components,
        BirthDecadeRule("refuse", _source()),
        _unexpected,
        draws=lambda ids, context: np.ones(ids.size) * 0.9,
    )
    for year in (START + 1, START + 2):
        step.generate_events(_roster(), _context(_roster(), year=year))
    assert len(calls) == 1
    np.testing.assert_array_equal(calls[0][0], expected.fertility)
    assert calls[0][1] == expected.fertility_decade


def test_risk_set_uses_birth_year_and_inclusive_kernel_age_limits():
    frame = _roster(tuple(range(10, 18)))
    ages = [
        FERTILITY_AGE_LO - 1,
        FERTILITY_AGE_LO,
        FERTILITY_AGE_HI,
        FERTILITY_AGE_HI + 1,
        FERTILITY_AGE_LO,
        FERTILITY_AGE_LO,
        FERTILITY_AGE_LO,
        FERTILITY_AGE_LO,
    ]
    frame["birth_year"] = pd.array(
        [START + 1 - age for age in ages], dtype="Int64"
    )
    frame.loc[4, "sex"] = "male"
    # A marked woman of these ages would stop the run, so this one is 14.
    frame.loc[5, "birth_year"] = START + 1 - (FERTILITY_AGE_LO - 1)
    frame[FERTILITY_MARKER] = pd.Series(
        [False, False, False, False, False, True, pd.NA, False],
        dtype="boolean",
    )
    frame.loc[[0, 3, 4, 5], PARITY_COLUMN] = pd.NA
    draws = []

    def source(ids, context):
        draws.extend(ids.tolist())
        return np.zeros(ids.size)

    decades = tuple(sorted(set(frame["birth_year"] // 10 * 10)))
    output, births = _once(frame, table=_table(decades=decades), draws=source)
    assert draws == [11, 12, 16, 17]
    assert births["parent_person_id"].tolist() == draws
    assert output.loc[[1, 2, 6, 7], PARITY_COLUMN].tolist() == [1] * 4
    assert output.loc[[0, 3, 4, 5], PARITY_COLUMN].isna().all()
    assert frame[PARITY_COLUMN].fillna(0).eq(0).all()


@pytest.mark.parametrize("value", [pd.NA, -1, 1.0, 1.5, True, "1", 2**63])
def test_at_risk_parity_refuses_missing_or_noninteger_values(value):
    frame = _roster((17,))
    frame[PARITY_COLUMN] = pd.Series([value], dtype=object)
    with pytest.raises(ParitySeedMissing, match="PARITY_SEED_MISSING"):
        _once(frame)


def test_at_risk_parity_refuses_absent_column():
    with pytest.raises(ParitySeedMissing, match="PARITY_SEED_MISSING"):
        _once(_roster().drop(columns=PARITY_COLUMN))


@example(dtype="category", parity=0)
@example(dtype="Int8", parity=127)
@example(dtype="int32", parity=0)
@example(dtype="float64", parity=0)
@settings(max_examples=6, deadline=None, derandomize=True)
@given(
    dtype=st.sampled_from(["category", "Int8", "int32", "uint64", "Float64"]),
    parity=st.integers(0, 127),
)
def test_unsupported_parity_storage_refuses_before_drawing(dtype, parity):
    frame = _roster((17,))
    frame[PARITY_COLUMN] = pd.Series([parity], dtype=dtype)
    with pytest.raises(ParitySeedMissing, match="storage"):
        _step(draws=_unexpected, materialize=_unexpected)(
            frame, _context(frame), _marital(), None
        )


@pytest.mark.parametrize("dtype", ["int64", "Int64", "object"])
def test_sealed_object_parity_can_advance_another_year(dtype):
    frame = _prepare_ids(_roster((17,)))
    frame[PARITY_COLUMN] = pd.Series([127], dtype=dtype)
    context = _context(frame)
    rng = np.random.default_rng(3)

    def append(updated, births, context, marital, rng):
        out = materialize_maternal_births(updated, births, context, rng)
        assert out[PARITY_COLUMN].dtype == np.dtype("object")
        return out

    step = _step(materialize=append)
    first = step(frame, context, _marital(), rng)
    assert first[PARITY_COLUMN].dtype == pd.Int64Dtype()
    assert first[PARITY_COLUMN].iat[0] == 128
    second = step(
        first,
        replace(context, year=START + 2, period_index=2),
        _marital(),
        rng,
    )
    assert second[PARITY_COLUMN].dtype == pd.Int64Dtype()
    assert second[PARITY_COLUMN].iat[0] == 129
    assert second["parent_person_id"].dropna().tolist() == [17, 17]


@example(offset=0)
@settings(max_examples=5, deadline=None, derandomize=True)
@given(offset=st.integers(0, 128))
def test_object_parity_preserves_odd_counts_above_float_precision(offset):
    initial = 2**53 + 2 * offset + 1
    frame = _roster((4, 17))
    frame[PARITY_COLUMN] = pd.Series([initial, 0], dtype=object)
    updated, births = _once(frame)
    assert updated[PARITY_COLUMN].tolist() == [initial + 1, 1]
    assert births["birth_order"].tolist() == [initial + 1, 1]


def test_birth_refuses_persistent_parity_overflow():
    frame = _roster((17,))
    frame[PARITY_COLUMN] = pd.array([np.iinfo(np.int64).max], dtype="Int64")
    with pytest.raises(ParitySeedMissing, match="overflow"):
        _once(frame)
    assert frame[PARITY_COLUMN].tolist() == [np.iinfo(np.int64).max]


@pytest.mark.parametrize("value", [pd.NA, 2001.5, True, "2001"])
def test_female_birth_year_refuses_missing_or_noninteger_values(value):
    frame = _roster((17,))
    frame["birth_year"] = pd.Series([value], dtype=object)
    with pytest.raises(FertilityInputInvalid, match="FERTILITY_INPUT_INVALID"):
        _once(frame)


def test_integral_float_birth_year_matches_nullable_integer_birth_year():
    frame = _roster()
    expected, expected_births = _once(frame)
    frame["birth_year"] = frame["birth_year"].astype(float)
    actual, actual_births = _once(frame)
    assert_frame_equal(actual_births, expected_births)
    assert actual[PARITY_COLUMN].tolist() == expected[PARITY_COLUMN].tolist()


@pytest.mark.parametrize("column", ["person_id", "birth_year", "sex"])
def test_risk_set_refuses_absent_required_columns(column):
    frame = _roster((17,)).drop(columns=column)
    with pytest.raises((FertilityInputInvalid, IdOrStreamCollision)):
        _step()(frame, _context(_roster((17,))), _marital(), None)


@pytest.mark.parametrize("age", [15, 28, 49])
def test_marked_woman_of_fertile_age_without_birth_year_stops_run(age):
    frame = _roster((17,)).assign(age=age, birth_year=pd.NA)
    frame[FERTILITY_MARKER] = True
    with pytest.raises(LaterGenerationUndefined) as caught:
        _once(frame)
    assert caught.value.code == "LATER_GENERATION_UNDEFINED"


@pytest.mark.parametrize("age", [None, pd.NA, np.nan, 28.5, -1, "28", True])
def test_marked_woman_needs_birth_year_or_whole_age(age):
    frame = _roster((17, 4))
    frame["age"] = pd.Series([age, 28], dtype=object)
    frame["birth_year"] = pd.array([pd.NA, 2001], dtype="Int64")
    frame[FERTILITY_MARKER] = [True, False]
    for people in (frame, frame.drop(columns="age")):
        with pytest.raises(FertilityInputInvalid, match="woman 17") as caught:
            _once(people)
        assert caught.value.code == "FERTILITY_INPUT_INVALID"
    # The same gaps in a man stop nobody.
    frame.loc[0, "sex"] = "male"
    updated, _ = _once(frame, draws=lambda ids, context: [0.9] * len(ids))
    assert updated[FERTILITY_MARKER].tolist() == [True, False]


@pytest.mark.parametrize("birth_year", [2001.5, "2001", np.inf])
def test_marked_woman_needs_a_whole_birth_year(birth_year):
    frame = _roster((17,)).assign(age=60)
    frame["birth_year"] = pd.Series([birth_year], dtype=object)
    frame[FERTILITY_MARKER] = True
    with pytest.raises(FertilityInputInvalid, match="known integers"):
        _once(frame)


def test_a_marked_womans_birth_year_goes_before_her_age():
    frame = _roster((17,)).assign(age=28, birth_year=START + 1 - 50)
    frame[FERTILITY_MARKER] = True
    assert _once(frame)[1].empty
    frame = frame.assign(age=50, birth_year=START + 1 - 28)
    with pytest.raises(LaterGenerationUndefined, match=str(START + 1 - 28)):
        _once(frame)


def test_a_daughter_of_15_without_a_birth_year_is_refused():
    """She joins by her age, and the table then needs her birth decade."""
    frame = _roster((17,)).assign(age=15, birth_year=pd.NA)
    frame["entry_kind"] = "maternal_birth"
    frame[FERTILITY_MARKER] = True
    decade = (START + 1 - 15) // 10 * 10
    with pytest.raises(FertilityInputInvalid, match="known integers"):
        _once(frame, table=_table(decades=(decade,)))


@pytest.mark.parametrize("arriving", [False, True])
@pytest.mark.parametrize("known", ["age", "birth_year"])
def test_the_log_names_a_marked_woman_of_fertile_age_who_left(arriving, known):
    """Frames from before the year's aging: 14 there is 15 in the year."""
    year = START + 1

    def leave(age):
        gone = _roster((17,)).assign(
            age=age if known == "age" else pd.NA,
            birth_year=START - age if known == "birth_year" else pd.NA,
        )
        gone[FERTILITY_MARKER] = True
        none = gone.iloc[:0]
        log = {}
        replace(_step(), entry_year_log=log).log_leavers(
            [none if arriving else gone, none],
            [FlowEvent(17, year, PopulationEventKind.EMIGRATION, 1.25)],
            scheduled_entries={year: gone} if arriving else {},
        )
        return log[year]

    for age in (13, 49):
        assert set(leave(age).values()) == {0}
    for age in (14, 48):
        entry = leave(age)
        assert entry["chance_unknown"] == 1
        assert entry["chance_unknown_weight"] == entry["left_women"] == 1.25
        assert np.isnan(entry["left_births_missing"])


@pytest.mark.parametrize("order", [[0, 1, 2], [2, 1, 0], [1, 0, 2]])
def test_the_log_gives_the_unknown_her_own_weight(order):
    """Three women of 28 leave; the marked one weighs 2.5 of 7.5."""
    gone = _roster((3, 9, 5)).assign(
        birth_year=START + 1 - 28, age=27, weight=[2.5, 1.0, 4.0]
    )
    gone[FERTILITY_MARKER] = [True, False, False]
    gone = gone.iloc[order]
    log = {}
    replace(_step(), entry_year_log=log).log_leavers(
        [gone, gone.iloc[:0]],
        [
            FlowEvent(person, START + 1, PopulationEventKind.EMIGRATION, 1.0)
            for person in (3, 5, 9)
        ],
    )
    entry = log[START + 1]
    assert entry["left_women"] == 7.5
    assert entry["chance_unknown"] == 1
    assert entry["chance_unknown_weight"] == 2.5


def test_a_leaver_without_birth_year_and_age_stops_the_log():
    gone = _roster((17,)).assign(birth_year=pd.NA, age=None)
    gone[FERTILITY_MARKER] = True
    left = FlowEvent(17, START + 1, PopulationEventKind.EMIGRATION, 1.0)
    with pytest.raises(FertilityInputInvalid, match="woman 17"):
        replace(_step(), entry_year_log={}).log_leavers(
            [gone, gone.iloc[:0]], [left]
        )


@pytest.mark.parametrize("age", [14, 50])
def test_out_of_domain_woman_has_no_draw_birth_or_parity_check(age):
    frame = _roster((17,))
    frame["age"] = age
    frame[FERTILITY_MARKER] = True
    frame[PARITY_COLUMN] = pd.NA
    frame["birth_year"] = pd.NA
    context = replace(_context(frame), rng_registry=None, person_ordinals={})

    def no_draws(*args):
        raise AssertionError("an excluded woman must not draw")

    output, births = _once(frame, context=context, draws=no_draws)
    assert_frame_equal(output, frame.astype({PARITY_COLUMN: "Int64"}))
    assert output is not frame
    assert births.empty


@settings(max_examples=10, deadline=None, derandomize=True)
@given(
    age=st.integers(FERTILITY_AGE_LO, FERTILITY_AGE_HI),
    parity=st.integers(0, 12),
)
def test_out_of_domain_property_excludes_only_the_marked_woman(age, parity):
    frame = _roster((17, 4))
    frame.loc[0, "age"] = 14
    frame["birth_year"] = pd.array([pd.NA, START + 1 - age], dtype="Int64")
    frame[PARITY_COLUMN] = pd.array([pd.NA, parity], dtype="Int64")
    frame[FERTILITY_MARKER] = [True, False]
    seen = []

    def draws(ids, context):
        seen.extend(ids.tolist())
        return np.zeros(ids.size)

    decade = (START + 1 - age) // 10 * 10
    output, births = _once(frame, table=_table(decades=(decade,)), draws=draws)
    assert seen == [4]
    assert births["parent_person_id"].tolist() == [4]
    assert pd.isna(output.iloc[0][PARITY_COLUMN])
    assert output.iloc[1][PARITY_COLUMN] == parity + 1
    assert_frame_equal(output.iloc[:1], frame.iloc[:1])


@pytest.mark.parametrize("empty", [False, True])
def test_empty_risk_calls_materializer_once_with_typed_births(empty):
    frame = _roster((17,))
    frame["sex"] = "male"
    frame = frame.drop(columns=PARITY_COLUMN)
    if empty:
        frame = frame.iloc[:0]
    context = replace(_context(frame), rng_registry=None, person_ordinals={})
    calls = []
    marital, rng = _marital(), np.random.default_rng(4)
    output = _step(materialize=_capture(calls))(frame, context, marital, rng)
    assert len(calls) == 1
    updated, births, served_context, served_marital, served_rng = calls[0]
    assert output is updated
    assert updated is not frame
    expected = frame.astype({"person_id": "Int64"}) if empty else frame
    assert_frame_equal(updated, expected)
    assert served_context == context
    assert served_context.metadata is context.metadata
    assert (
        served_context.synthetic_id_allocator is context.synthetic_id_allocator
    )
    assert served_context.rng_registry is None
    with pytest.raises(TypeError):
        served_context.person_ordinals[17] = 1
    assert served_marital is marital
    assert served_rng is rng
    assert births.empty
    assert births.dtypes.astype(str).to_dict() == {
        "parent_person_id": "int64",
        "birth_year": "Int64",
        "birth_order": "Int64",
        "record_type": "string",
        "is_event": "bool",
    }


@example(action="ignore", size=1)
@example(action="reset", size=1)
@example(action="twice", size=1)
@example(action="links", size=2)
@settings(max_examples=6, deadline=None, derandomize=True)
@given(
    action=st.sampled_from(["ignore", "reset", "twice", "links"]),
    size=st.integers(2, 5),
)
def test_materializer_must_account_for_each_generated_birth(action, size):
    frame = _roster(tuple(range(17, 17 + size)))
    frame[PARITY_COLUMN] = pd.array([1] * size, dtype="Int64")
    calls = []

    def broken(updated, births, context, marital, rng):
        calls.append(births["birth_order"].tolist())
        if action == "ignore":
            return updated
        if action == "reset":
            updated.loc[0, PARITY_COLUMN] = 1
            births.loc[0, "birth_order"] = 1
        result = materialize_maternal_births(
            _prepare_ids(updated), births, context, rng
        )
        if action == "twice":
            return materialize_maternal_births(result, births, context, rng)
        if action == "links":
            result.loc[result["person_id"] >= 900, "parent_person_id"] = 17
        return result

    with pytest.raises(
        AccountingIdentityError, match="ACCOUNTING_IDENTITY_FAIL"
    ):
        _step(materialize=broken)(
            frame, _context(frame), _marital(), np.random.default_rng(7)
        )
    assert calls == [[2] * size]


@pytest.mark.parametrize(
    "change",
    [
        lambda out: None,
        lambda out: out.drop(columns="person_id"),
        lambda out: out.drop(columns=PARITY_COLUMN),
        lambda out: out.drop(columns="parent_person_id"),
        lambda out: out.rename(columns={"age": "person_id"}),
        lambda out: out.rename(columns={"age": PARITY_COLUMN}),
        lambda out: out.iloc[1:],
        lambda out: pd.concat([out, out.iloc[:1]]),
        lambda out: out.assign(person_id=[17, 4, 900, 900]),
        lambda out: out.assign(person_id=[17, 4, 900, np.nan]),
        lambda out: out.assign(person_id=[17, 4, 900, 901.5]),
        lambda out: out.assign(parity=[1, 1.5, None, None]),
        lambda out: out.assign(parent_person_id=[None, None, 4, 4]),
        lambda out: out.assign(parent_person_id=[None, None, 4, 17.5]),
        lambda out: out.assign(parent_person_id=[None, None, 4, np.inf]),
        lambda out: out.assign(parent_person_id=[None, None, 4, pd.NA]),
        lambda out: out.assign(parent_person_id=[None, None, 4, "17"]),
    ],
)
def test_materializer_refuses_malformed_results(change):
    frame = _roster((17, 4))

    def broken(*args):
        return change(_capture([])(*args))

    with pytest.raises(AccountingIdentityError):
        _step(materialize=broken)(frame, _context(frame), _marital(), None)


@example(permutation=(3, 2, 1, 0), swap=True)
@example(permutation=(3, 2, 1, 0), swap=False)
@settings(max_examples=5, deadline=None, derandomize=True)
@given(permutation=st.permutations(range(4)), swap=st.booleans())
def test_children_match_events_in_mother_order_after_permutation(
    permutation, swap
):
    frame = _roster((4, 17))
    frame[PARITY_COLUMN] = pd.array([0, 5], dtype="Int64")
    frame["weight"] = [1.0, 2.0]
    frame["age"] = START - frame["birth_year"]

    def append(*args):
        out = _materializer([])(*args)
        out["birth_order"] = pd.array([pd.NA, pd.NA, 1, 6], dtype="Int64")
        assert out["person_id"].tolist() == [4, 17, 18, 19]
        if swap:
            out.loc[2:, "parent_person_id"] = pd.array([17, 4], dtype="Int64")
        return out.iloc[list(permutation)]

    modules = _modules(_step(materialize=append))
    request = GateRunRequest(START + 1)
    if swap:
        with pytest.raises(
            AccountingIdentityError, match="18.*parent_person_id"
        ):
            run_gate(frame, modules, request, reserved_real_ids=())
    else:
        run = run_gate(frame, modules, request, reserved_real_ids=())
        children = _canonical(run.projection.slices[-1]).iloc[2:]
        assert children["parent_person_id"].tolist() == [4, 17]
        assert children["birth_order"].tolist() == [1, 6]
        assert children["weight"].tolist() == [1.0, 2.0]


@example(field="birth_order", rewrite=False)
@example(field="birth_order", rewrite=True)
@example(field="parent_person_id", rewrite=True)
@example(field="birth_year", rewrite=True)
@example(field="age", rewrite=False)
@example(field="weight", rewrite=False)
@example(field="household_id", rewrite=False)
@example(field="start_weight", rewrite=False)
@settings(max_examples=6, deadline=None, derandomize=True)
@given(
    field=st.sampled_from(
        [
            "parent_person_id",
            "birth_order",
            "birth_year",
            "age",
            "weight",
            "household_id",
            "start_weight",
        ]
    ),
    rewrite=st.booleans(),
)
def test_child_fields_match_events_before_callback_edits(field, rewrite):
    frame = _roster((4, 17))
    frame.loc[1, "sex"] = "male"
    frame["start_weight"] = [3.5, 3.5]
    frame["household_id"] = [2**53 + 1, 2**53 + 1]
    wrong = {
        "parent_person_id": 17,
        "birth_order": 37,
        "birth_year": START,
        "age": 1,
        "weight": 2.5,
        "household_id": 2**53,
        "start_weight": 1.25,
    }

    def alter(updated, births, *args):
        if rewrite and field in births:
            births.loc[0, field] = wrong[field]
        out = _capture([])(updated, births, *args)
        out.loc[out["person_id"] == 900, field] = wrong[field]
        return out

    with pytest.raises(AccountingIdentityError, match=f"900.*{field}"):
        _step(materialize=alter)(frame, _context(frame), _marital(), None)


def test_child_needs_only_the_fields_the_roster_supplies():
    frame = _roster((17,)).drop(columns=["weight", "household_id", "age"])
    out = _step(materialize=_capture([]))(
        frame, _context(frame), _marital(), None
    )
    assert out["parent_person_id"].iat[-1] == 17
    assert out["birth_year"].iat[-1] == START + 1


@example(field="birth_year", parity=0)
@example(field="sex", parity=0)
@example(field=FERTILITY_MARKER, parity=0)
@example(field="note", parity=0)
@settings(max_examples=4, deadline=None, derandomize=True)
@given(
    field=st.sampled_from(["birth_year", "sex", FERTILITY_MARKER, "note"]),
    parity=st.integers(0, 8),
)
def test_materializer_cannot_edit_incumbents_in_place(field, parity):
    frame = _roster((4,))
    frame.loc[0, PARITY_COLUMN] = parity
    frame["age"] = START - frame["birth_year"]
    frame[FERTILITY_MARKER] = False
    frame["note"] = "original"
    changes = {
        "birth_year": 1900,
        "sex": "male",
        FERTILITY_MARKER: True,
        "note": "changed",
    }
    records = []

    def alter(updated, *args):
        updated.loc[0, field] = changes[field]
        return _materializer(records)(updated, *args)

    with pytest.raises(AccountingIdentityError, match=f"4.*{field}"):
        run_gate(
            frame,
            _modules(_step(materialize=alter)),
            GateRunRequest(START + 2),
            reserved_real_ids=(),
        )
    assert len(records) == 1
    assert records[0][1]["birth_order"].tolist() == [parity + 1]


def test_adding_a_marker_cannot_exclude_an_incumbent():
    frame = _roster((4,))
    frame["age"] = START - frame["birth_year"]

    def exclude(updated, *args):
        updated.loc[0, FERTILITY_MARKER] = True
        return _materializer([])(updated, *args)

    with pytest.raises(
        AccountingIdentityError, match=f"4.*{FERTILITY_MARKER}"
    ):
        run_gate(
            frame,
            _modules(_step(materialize=exclude)),
            GateRunRequest(START + 2),
            reserved_real_ids=(),
        )


@example(column=PARITY_COLUMN, value=0)
@example(column="parent_person_id", value=17)
@example(column="birth_order", value=1)
@settings(max_examples=6, deadline=None, derandomize=True)
@given(
    column=st.sampled_from([PARITY_COLUMN, "parent_person_id", "birth_order"]),
    value=st.integers(0, 8),
)
def test_added_counts_and_links_must_stay_missing_for_incumbents(
    column, value
):
    # Neither girl is at risk, so the roster needs no parity column yet.
    frame = _roster((17, 4)).drop(columns=PARITY_COLUMN)
    frame["birth_year"] = START - 9

    def add(number):
        def append(updated, births, *args):
            assert births.empty
            updated[column] = pd.array([pd.NA, number], dtype="Int64")
            return updated.iloc[::-1]

        return _step(draws=_unexpected, materialize=append)

    if column == PARITY_COLUMN:
        for cell in (pd.NA, value):
            with pytest.raises(AccountingIdentityError, match=column):
                add(cell)(frame, _context(frame), _marital(), None)
        return
    out = add(pd.NA)(frame, _context(frame), _marital(), None)
    assert out[column].isna().all()
    with pytest.raises(AccountingIdentityError, match=f"4.*{column}"):
        add(value)(frame, _context(frame), _marital(), None)


def test_named_refusal_from_the_materializer_propagates_unchanged():
    frame = _roster((4,))
    refusal = IdOrStreamCollision("the packet refused this child")

    def refuse(*args):
        raise refusal

    with pytest.raises(IdOrStreamCollision) as caught:
        _step(materialize=refuse)(frame, _context(frame), _marital(), None)
    assert caught.value is refusal


def test_year_two_preserves_the_first_childs_link():
    frame = _roster((4,))
    frame["age"] = START - frame["birth_year"]
    records = []

    def alter(updated, births, context, *args):
        if context.period_index == 2:
            updated.loc[updated["person_id"] == 5, "parent_person_id"] = 17
        return _materializer(records)(updated, births, context, *args)

    with pytest.raises(AccountingIdentityError, match="5.*parent_person_id"):
        run_gate(
            frame,
            _modules(_step(materialize=alter)),
            GateRunRequest(START + 2),
            reserved_real_ids=(),
        )
    assert [b["birth_order"].tolist() for _, b in records] == [[1], [2]]


@example(permutation=(2, 1, 0))
@settings(max_examples=4, deadline=None, derandomize=True)
@given(permutation=st.permutations(range(3)))
def test_added_columns_nullable_fields_and_permuted_rows_are_allowed(
    permutation,
):
    extra = SECOND_PARENT_COLUMN
    frame = _roster((17, 4))
    frame.loc[1, "sex"] = "male"
    frame["note"] = pd.Series([pd.NA, 7], dtype=object)

    def permute(*args):
        out = _capture([])(*args)
        out[extra] = pd.array([pd.NA, pd.NA, 42], dtype="Int64")
        out["note"] = out["note"].astype("Int64")
        out["person_id"] = out["person_id"].astype("Int64")
        return out.iloc[list(permutation)]

    out = _step(materialize=permute)(frame, _context(frame), _marital(), None)
    assert out.loc[out.person_id != 900, extra].isna().all()
    assert out.loc[out.person_id == 900, extra].tolist() == [42]
    assert out["person_id"].tolist() == [[17, 4, 900][i] for i in permutation]


@example(value=np.timedelta64(1, "D"))
@example(value=np.timedelta64(1, "ns"))
@example(value=10**400)
@settings(max_examples=3, deadline=None, derandomize=True)
@given(value=st.integers(0, 1).map(lambda n: np.timedelta64(n, "ns")))
def test_invalid_numeric_inputs_raise_named_refusals(value):
    frame = _roster((4,))
    frame["birth_year"] = pd.Series([value], dtype=object)
    with pytest.raises(FertilityInputInvalid, match="birth years"):
        _once(frame, draws=_unexpected)
    with pytest.raises(FertilityInputInvalid, match="cell"):
        _step({(25, 0, 2000): value})


@example(field="age", value=np.timedelta64(0, "ns"))
@example(field="age", value=np.array([0]))
@example(field="age", value=False)
@example(field="household_id", value=np.timedelta64(400, "D"))
@example(field="household_id", value=float(2**53))
@example(field="parity", value=0.0)
@settings(max_examples=3, deadline=None, derandomize=True)
@given(field=st.just("parity"), value=st.integers(-8, -1))
def test_child_values_require_exact_scalar_storage(field, value):
    frame = _roster((4,))
    if type(value) is float and field == "household_id":
        frame["household_id"] = 2**53 + 1
    if field != PARITY_COLUMN:
        frame[field] = frame[field].astype(object)

    def alter(*args):
        out = _capture([])(*args)
        out[field] = out[field].astype(object)
        out.at[1, field] = value
        return out

    with pytest.raises(AccountingIdentityError, match=f"900.*{field}"):
        _step(materialize=alter)(frame, _context(frame), _marital(), None)


@example(action="drop")
@example(action="edit")
@example(action="keep")
@example(action="bool")
@settings(max_examples=3, deadline=None, derandomize=True)
@given(action=st.sampled_from(["drop", "edit", "keep"]))
def test_incumbent_snapshot_keeps_object_columns_and_their_contents(action):
    frame = _roster((4,))
    frame["note"] = pd.Series(
        [1 if action == "bool" else 2**53 + 1], dtype=object
    )

    def alter(updated, *args):
        if action == "drop":
            return updated.drop(columns="note")
        if action == "edit":
            updated.at[0, "note"] = float(2**53)
        if action == "bool":
            updated.at[0, "note"] = True
        return updated

    step = _step(_table(0.0), materialize=alter)
    if action == "keep":
        assert_frame_equal(
            step(frame, _context(frame), _marital(), None), frame
        )
    else:
        with pytest.raises(AccountingIdentityError, match="4.*note"):
            step(frame, _context(frame), _marital(), None)


def test_parity_update_must_agree_with_births_before_delegation(monkeypatch):
    frame = _roster((4,))
    updated, births = _once(frame)
    updated.loc[0, PARITY_COLUMN] = 0
    monkeypatch.setattr(
        LiveRosterFertility, "generate_events", lambda *args: (updated, births)
    )
    with pytest.raises(AccountingIdentityError, match="4.*parity"):
        _step(materialize=_unexpected)(
            frame, _context(frame), _marital(), None
        )


def test_callback_conversion_errors_name_the_affected_roster():
    frame = _roster((4,))

    def cannot_convert(updated, *args):
        return updated.astype({"sex": "int64"})

    with pytest.raises(AccountingIdentityError, match="person_id 4"):
        _step(materialize=cannot_convert)(
            frame, _context(frame), _marital(), None
        )


def test_materializer_cannot_rewrite_events_to_match_wrong_links():
    frame = _roster((17, 4))
    frame.loc[1, "sex"] = "male"

    def broken(updated, births, *args):
        births.loc[0, "parent_person_id"] = 4
        updated[PARITY_COLUMN] = pd.array([0, 1], dtype="Int64")
        return _capture([])(updated, births, *args)

    with pytest.raises(AccountingIdentityError):
        _step(materialize=broken)(frame, _context(frame), _marital(), None)


@example(initial=0, change="missing")
@example(initial=1, change="nonmother")
@example(initial=2**53 + 1, change="round")
@example(initial=2**53, change="none")
@settings(max_examples=6, deadline=None, derandomize=True)
@given(
    initial=st.integers(0, 100),
    change=st.sampled_from(["missing", "nonmother", "none"]),
)
def test_materializer_preserves_incumbent_parity_by_id(initial, change):
    frame = _roster()
    frame[PARITY_COLUMN] = pd.array([initial, initial, pd.NA], dtype="Int64")
    frame.loc[1:, "sex"] = "male"

    def reorder(updated, births, *args):
        if change == "missing":
            updated.loc[2, PARITY_COLUMN] = 0
        elif change == "nonmother":
            updated.loc[1, PARITY_COLUMN] = initial + 1
        elif change == "round":
            updated[PARITY_COLUMN] = updated[PARITY_COLUMN].astype(float)
        return _capture([])(updated, births, *args).iloc[::-1]

    step = _step(materialize=reorder)
    if change == "none":
        result = step(frame, _context(frame), _marital(), None)
        assert result["person_id"].tolist() == [900, 31, 4, 17]
    else:
        with pytest.raises(AccountingIdentityError):
            step(frame, _context(frame), _marital(), None)


@pytest.mark.parametrize(
    "change",
    [
        lambda out: out.iloc[:0],
        lambda out: pd.concat([out, out]),
        lambda out: pd.concat([out, out.assign(person_id=2)]),
        lambda out: out.assign(person_id=True),
    ],
)
def test_empty_year_still_checks_ids_and_additions(change):
    frame = _roster((1,)).drop(columns=PARITY_COLUMN)
    frame["sex"] = "male"
    step = _step(materialize=lambda updated, *args: change(updated))
    with pytest.raises(AccountingIdentityError):
        step(frame, _context(frame), _marital(), None)


@example(initial=4)
@settings(max_examples=4, deadline=None, derandomize=True)
@given(initial=st.integers(1, 20))
def test_birthless_year_must_preserve_known_parity(initial):
    frame = _roster((4, 17))
    frame["sex"] = "male"
    frame[PARITY_COLUMN] = pd.array([initial, 2], dtype="Int64")

    def reset(updated, births, *args):
        assert births.empty
        updated.loc[0, PARITY_COLUMN] = 0
        return updated

    with pytest.raises(AccountingIdentityError, match="4.*parity"):
        _step(draws=_unexpected, materialize=reset)(
            frame, _context(frame), _marital(), None
        )


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        ("drop", "missing incumbent person_id 4"),
        ("add", "unexpected child person_id 900"),
    ],
)
def test_birthless_year_names_a_dropped_or_added_person(edit, message):
    """Name the person a birthless year's materializer drops or adds."""
    frame = _roster((4, 17))
    frame["sex"] = "male"

    def change(updated, births, *args):
        assert births.empty
        if edit == "drop":
            return updated[updated.person_id != 4]
        added = updated.iloc[[1]].assign(person_id=900)
        return pd.concat([updated, added], ignore_index=True)

    with pytest.raises(AccountingIdentityError, match=message):
        _step(draws=_unexpected, materialize=change)(
            frame, _context(frame), _marital(), None
        )


@settings(max_examples=12, deadline=None, derandomize=True)
@given(parity=st.integers(4, 30))
def test_parity_keeps_counting_above_the_probability_cap(parity):
    frame = _roster((17,))
    frame[PARITY_COLUMN] = pd.array([parity], dtype="Int64")
    table = _table(0.0)
    for age in range(FERTILITY_AGE_LO, FERTILITY_AGE_HI + 1):
        table[(age, 3, 2000)] = 1.0
    output, births = _once(
        frame, table=table, draws=lambda ids, c: np.zeros(ids.size)
    )
    assert output[PARITY_COLUMN].tolist() == [parity + 1]
    assert births["birth_order"].tolist() == [parity + 1]


def test_updates_use_positions_with_duplicate_dataframe_index_labels():
    frame = _roster((17, 4))
    frame.index = [8, 8]
    output, births = _once(
        frame,
        draws=lambda ids, context: np.array([0.0, 0.9]),
        table=_table(0.5),
    )
    assert births["parent_person_id"].tolist() == [4]
    assert output[PARITY_COLUMN].tolist() == [0, 1]


@pytest.mark.parametrize("risk", [False, True])
def test_refuse_rule_applies_only_to_decades_on_the_risk_set(risk):
    frame = _roster((17,))
    frame["birth_year"] = pd.array([1981 if risk else 1901], dtype="Int64")
    rule = BirthDecadeRule("refuse", _source())
    if risk:
        with pytest.raises(
            ExtrapolationUndeclared, match="1980.*invented fertility"
        ):
            _once(frame, table=_table(decades=(1990,)), rule=rule)
    else:
        output, births = _once(frame, table=_table(decades=(1990,)), rule=rule)
        assert births.empty
        assert_frame_equal(output, frame)


@example(probability=1.0, seed=0, parity=0)
@settings(max_examples=10, deadline=None, derandomize=True)
@given(
    probability=st.sampled_from([0.0, 0.23, 0.71, 1.0]),
    seed=st.integers(0, 1000),
    parity=st.integers(0, 8),
)
def test_continuation_matches_an_explicit_copied_decade(
    probability, seed, parity
):
    frame = _roster()
    frame["birth_year"] = pd.array([2001, 1991, 1981], dtype="Int64")
    frame[PARITY_COLUMN] = pd.array([parity] * len(frame), dtype="Int64")
    earlier = _table(probability, decades=(1980,))
    table = earlier | _table(1.0 - probability, decades=(1990,))
    copied = dict(table)
    copied.update(
        {(age, p, 2000): value for (age, p, _), value in earlier.items()}
    )
    values = np.random.default_rng(seed).random(len(frame))
    continued, continued_births = _once(
        frame,
        table=table,
        rule=BirthDecadeRule("continue_from", _source(), 1980),
        draws=lambda ids, context: values,
    )
    explicit, explicit_births = _once(
        frame,
        table=copied,
        rule=BirthDecadeRule("refuse", _source()),
        draws=lambda ids, context: values,
    )
    assert_frame_equal(continued, explicit)
    assert_frame_equal(continued_births, explicit_births)
    if probability == 1.0:
        assert continued_births["parent_person_id"].tolist() == [17, 31]


@example(seed=0)
@settings(max_examples=4, deadline=None, derandomize=True)
@given(seed=st.integers(0, 100))
def test_continuation_can_select_the_later_fitted_decade(seed):
    frame = _roster((4, 17))
    table = _table(0.0, (1980,)) | _table(1.0, (1990,))
    _, births = _once(
        frame,
        table=table,
        rule=BirthDecadeRule("continue_from", _source(), 1990),
        context=_context(frame, draw=seed),
    )
    assert births["parent_person_id"].tolist() == [4, 17]


def test_continuation_still_refuses_an_earlier_outside_decade():
    frame = _roster((17,))
    frame["birth_year"] = pd.array([1981], dtype="Int64")
    with pytest.raises(ExtrapolationUndeclared, match="1980"):
        _once(
            frame,
            table=_table(decades=(1990,)),
            rule=BirthDecadeRule("continue_from", _source(), 1990),
        )


@example(kind="refuse", age=25, parity=0, later=False)
@example(kind="zero_outside_fit", age=25, parity=0, later=False)
@example(kind="continue_from", age=25, parity=0, later=False)
@example(kind="continue_from", age=25, parity=0, later=True)
@example(kind="continue_from", age=25, parity=8, later=True)
@settings(max_examples=8, deadline=None, derandomize=True)
@given(
    kind=st.sampled_from(["refuse", "zero_outside_fit", "continue_from"]),
    age=st.integers(FERTILITY_AGE_LO, FERTILITY_AGE_HI),
    parity=st.integers(0, 12),
    later=st.booleans(),
)
def test_missing_cell_refuses_before_draw_but_explicit_zero_draws(
    kind, age, parity, later
):
    frame = _roster((17,))
    year = START + 1 + (10 if kind == "continue_from" and later else 0)
    birth_year = year - age
    frame.loc[0, "birth_year"] = birth_year
    frame.loc[0, PARITY_COLUMN] = parity
    context = _context(frame, year=year)
    decade = birth_year // 10 * 10
    continuation = None
    if kind == "continue_from":
        if later:
            decade -= 10
        continuation = decade
    rule = BirthDecadeRule(kind, _source(), continuation)
    table = _table(decades=(decade,))
    cell = (age, min(parity, 3), decade)
    del table[cell]
    step = _step(table, rule=rule, draws=_unexpected, materialize=_unexpected)
    table[cell] = 0.0
    with pytest.raises(
        ExtrapolationUndeclared, match=rule.source.record
    ) as exc:
        step(frame, context, _marital(), None)
    assert str(cell) in str(exc.value)

    seen = []

    def draws(ids, context):
        seen.extend(ids.tolist())
        return np.zeros(ids.size)

    output, births = _once(
        frame, table=table, rule=rule, draws=draws, context=context
    )
    assert seen == [17]
    assert births.empty
    assert_frame_equal(output, frame)


@example(first_year=1991, parity=0)
@example(first_year=1981, parity=0)
@settings(max_examples=6, deadline=None, derandomize=True)
@given(first_year=st.sampled_from([1991, 1981]), parity=st.integers(0, 8))
def test_second_missing_cell_refuses_after_support_or_outside_zero(
    first_year, parity
):
    frame = _roster((4, 17))
    frame["birth_year"] = pd.array([first_year, 2001], dtype="Int64")
    frame.loc[1, PARITY_COLUMN] = parity
    table = _table()
    missing = (25, min(parity, 3), 2000)
    del table[missing]
    with pytest.raises(ExtrapolationUndeclared, match=_source().record) as exc:
        _once(frame, table=table, draws=_unexpected)
    assert str(missing) in str(exc.value)


def test_zero_outside_fit_draws_but_never_gives_an_outside_decade_birth():
    frame = _roster((17, 4))
    frame["birth_year"] = pd.array([2001, 1981], dtype="Int64")
    calls = []

    def draws(ids, context):
        calls.extend(ids.tolist())
        return np.zeros(ids.size)

    output, births = _once(frame, table=_table(decades=(1990,)), draws=draws)
    assert calls == [4, 17]
    assert births.empty
    assert_frame_equal(output, frame)


@settings(max_examples=10, deadline=None, derandomize=True)
@given(
    kind=st.sampled_from(["refuse", "zero_outside_fit"]),
    birth_year=st.sampled_from([1981, 2001]),
    at_risk=st.booleans(),
)
def test_outside_decade_property_obeys_the_declared_rule(
    kind, birth_year, at_risk
):
    frame = _roster((17,))
    frame["birth_year"] = pd.array(
        [birth_year if at_risk else 1901], dtype="Int64"
    )
    rule = BirthDecadeRule(kind, _source())
    if kind == "refuse" and at_risk:
        with pytest.raises(ExtrapolationUndeclared, match=rule.source.record):
            _once(frame, table=_table(decades=(1990,)), rule=rule)
    else:
        output, births = _once(frame, table=_table(decades=(1990,)), rule=rule)
        assert births.empty
        assert_frame_equal(output, frame)


@pytest.mark.parametrize("missing", ["registry", "ordinal"])
def test_default_draws_refuse_missing_stream_coordinates(missing):
    frame = _roster((17,))
    context = _context(frame)
    context = replace(
        context,
        **(
            {"rng_registry": None}
            if missing == "registry"
            else {"person_ordinals": {}}
        ),
    )
    with pytest.raises(IdOrStreamCollision, match="ID_OR_STREAM_COLLISION"):
        _once(frame, context=context)


@pytest.mark.parametrize(
    "ordinals",
    [{17: -1, 4: 1}, {17: 1.0, 4: 0}, {17: True, 4: 0}, {17: 0, 4: 0}],
)
def test_default_draws_refuse_invalid_or_colliding_ordinals(ordinals):
    frame = _roster((17, 4))
    context = replace(_context(frame), person_ordinals=ordinals)
    with pytest.raises(IdOrStreamCollision, match="ID_OR_STREAM_COLLISION"):
        _once(frame, context=context)


def test_default_draws_use_exact_tagged_addresses_and_leave_module_rng_untouched():
    frame = _roster()
    frame.loc[2, "sex"] = "male"
    addresses = []

    @dataclass(frozen=True)
    class Streams:
        def tagged_child_generator(self, *address):
            addresses.append(address)
            return np.random.default_rng(address[-1])

    context = _context(frame, registry=Streams())
    calls = []
    rng = np.random.default_rng(8)
    expected_rng = np.random.default_rng(8)
    output = _step(materialize=_capture(calls))(
        frame, context, _marital(), rng
    )
    assert addresses == [
        (1, ProjectionModule.FERTILITY, LIVE_FERTILITY_STREAM_TAG, 0),
        (1, ProjectionModule.FERTILITY, LIVE_FERTILITY_STREAM_TAG, 1),
    ]
    assert len(calls) == 1
    assert len(output) == len(frame) + 2
    assert calls[0][0][PARITY_COLUMN].tolist() == [1, 1, 0]
    assert calls[0][4] is rng
    assert rng.bit_generator.state == expected_rng.bit_generator.state


@settings(max_examples=10, deadline=None, derandomize=True)
@given(
    seed=st.integers(0, 1000),
    probability=st.sampled_from([0.0, 0.29, 0.83, 1.0]),
    parity=st.integers(0, 12),
)
def test_module_generator_property_preserves_state_for_every_birth_outcome(
    seed, probability, parity
):
    frame = _roster()
    frame[PARITY_COLUMN] = pd.array([parity] * len(frame), dtype="Int64")
    calls = []
    rng, expected = np.random.default_rng(seed), np.random.default_rng(seed)
    step = _step(_table(probability), materialize=_capture(calls))
    step(frame, _context(frame, draw=seed), _marital(), rng)
    assert len(calls) == 1
    assert calls[0][4] is rng
    assert rng.bit_generator.state == expected.bit_generator.state


@pytest.mark.parametrize(
    "values",
    [
        0.5,
        [0.5],
        [[0.5, 0.5, 0.5]],
        [0.0, 0.5, 1.0],
        [0.0, -0.1, 0.5],
        [0.0, np.nan, 0.5],
        [0.0, np.inf, 0.5],
        ["invalid", "invalid", "invalid"],
    ],
)
def test_override_draws_refuse_wrong_shape_or_invalid_uniforms(values):
    frame = _roster()
    with pytest.raises(FertilityDrawInvalid, match="FERTILITY_DRAW_INVALID"):
        _step(draws=lambda ids, context: values, materialize=_unexpected)(
            frame, _context(frame), _marital(), None
        )


@pytest.mark.parametrize("callback", ["draws", "materialize"])
@example(error=KeyError)
@example(error=RuntimeError)
@example(error=IdOrStreamCollision)
@settings(max_examples=4, deadline=None, derandomize=True)
@given(
    error=st.sampled_from(
        [AttributeError, OverflowError, TypeError, ValueError]
    )
)
def test_callback_errors_keep_named_refusals_and_chain_conversions(
    callback, error
):
    failure = error("invented")

    def fail(*args):
        raise failure

    frame = _roster()
    step = _step(**{callback: fail})
    wrapped = error not in (RuntimeError, IdOrStreamCollision)
    refusal = (
        FertilityDrawInvalid
        if callback == "draws"
        else AccountingIdentityError
    )
    with pytest.raises(refusal if wrapped else error) as caught:
        step(frame, _context(frame), _marital(), None)
    if wrapped:
        assert caught.value.__cause__ is failure
        assert (
            "invalid replacement" if callback == "draws" else "person_id"
        ) in str(caught.value)
    else:
        assert caught.value is failure


@example(values=[False])
@example(values=np.ma.array([0.1], mask=[True]))
@example(values=np.ma.array([0.7], mask=[True]))
@example(values=np.ma.array([0.2], mask=False))
@example(values=[Fraction(2**54 - 1, 2**55)])
@example(values=[Fraction(-1, 10**400)])
@example(values=[Decimal("0.25")])
@example(values=np.array([0.5], dtype="float32"))
@example(values=[0.5, 1])
@example(values=[0, 0.5])
@example(values=(0, np.float32(0.5)))
@example(values=(0.0, np.float32(0.5)))
@example(values=np.array([0, 0], dtype="int32"))
@example(values=np.array([[0.5]]))
@example(values=np.array([np.nan]))
@example(values=np.array([-0.1]))
@example(values=np.array([1.0]))
@example(values=["0.3"])
@example(values=np.array([0.2 + 0.7j]))
@example(values=[True, 0.5])
@example(values=np.array([False]))
@example(values=np.array([0.2], dtype=object))
@example(values=np.array([np.timedelta64(0, "s")]))
@example(values=[np.timedelta64(0, "s")])
@example(values=[np.bool_(False)])
@example(values=[10**400])
@settings(max_examples=8, deadline=None, derandomize=True)
@given(
    values=st.tuples(
        st.floats(min_value=0, max_value=0.9),
        st.sampled_from([False, True, "0.1", np.bool_(False), 0.2j]),
    )
)
def test_override_validates_types_before_converting_to_float(values):
    frame = _roster(tuple(range(len(values))))
    step = _step(draws=lambda ids, context: values, materialize=_unexpected)
    with pytest.raises(FertilityDrawInvalid):
        step(frame, _context(frame), _marital(), None)


@pytest.mark.parametrize(
    "values",
    [[0.0, 0.5], (np.float64(0.0), 0.5), np.array([0.0, 0.0])],
)
def test_override_accepts_exact_float64_draws(values):
    _, births = _once(
        _roster((17, 4)), table=_table(0.5), draws=lambda ids, context: values
    )
    assert births["parent_person_id"].tolist() == [
        person
        for person, value in zip([4, 17], values, strict=True)
        if value < 0.5
    ]


@example(value=np.nextafter(0.5, 0.0))
@example(value=0.5)
@settings(max_examples=5, deadline=None, derandomize=True)
@given(value=st.floats(min_value=0.0, max_value=1.0, exclude_max=True))
def test_float64_draw_forms_agree_on_the_strict_threshold(value):
    frame = _roster((4,))
    for values in ([float(value)], (np.float64(value),), np.array([value])):
        _, births = _once(
            frame,
            table=_table(0.5),
            draws=lambda ids, context, batch=values: batch,
        )
        assert len(births) == int(value < 0.5)


def test_birth_comparison_uses_strict_less_than_and_emits_the_kernel_schema():
    frame = _roster((17, 4, 31))
    frame[PARITY_COLUMN] = pd.array([2, 7, 1], dtype="Int64")
    output, births = _once(
        frame,
        table=_table(0.5),
        draws=lambda ids, context: np.array([0.5, 0.49, 0.51]),
    )
    expected = pd.DataFrame(
        {
            "parent_person_id": pd.Series([17], dtype="int64"),
            "birth_year": pd.Series([START + 1], dtype="Int64"),
            "birth_order": pd.Series([3], dtype="Int64"),
            "record_type": pd.Series(["birth"], dtype="string"),
            "is_event": pd.Series([True], dtype="bool"),
        }
    )
    assert_frame_equal(births, expected)
    assert output[PARITY_COLUMN].tolist() == [3, 7, 1]


@settings(max_examples=12, deadline=None, derandomize=True)
@given(
    lower=st.integers(0, 100),
    increment=st.integers(0, 100),
    seed=st.integers(0, 1000),
    parity=st.integers(0, 8),
)
def test_higher_probabilities_cannot_remove_a_birth_under_coupled_draws(
    lower, increment, seed, parity
):
    """Fix the roster and draws for one year. Later parity can differ."""
    lower = lower / 100
    upper = min(1.0, lower + increment / 100)
    frame = _roster()
    frame[PARITY_COLUMN] = pd.array([parity] * len(frame), dtype="Int64")
    values = np.random.default_rng(seed).random(len(frame))
    _, low_births = _once(
        frame, table=_table(lower), draws=lambda ids, context: values
    )
    _, high_births = _once(
        frame, table=_table(upper), draws=lambda ids, context: values
    )
    assert set(low_births["parent_person_id"]) <= set(
        high_births["parent_person_id"]
    )


@example(seed=0, period=2)
@settings(max_examples=5, deadline=None, derandomize=True)
@given(seed=st.integers(0, 100), period=st.integers(2, 5))
def test_later_period_draws_match_that_periods_registry(seed, period):
    frame = _roster((4, 17))
    context = _context(frame, draw=seed, year=START + period)
    registry = ProjectionRNGRegistry(seed, period)
    expected = [
        person
        for person, ordinal in context.person_ordinals.items()
        if registry.tagged_child_generator(
            period,
            ProjectionModule.FERTILITY,
            LIVE_FERTILITY_STREAM_TAG,
            ordinal,
        ).random()
        < 0.5
    ]
    _, births = _once(frame, table=_table(0.5), context=context)
    assert births["parent_person_id"].tolist() == expected
    if seed == 0 and period == 2:
        assert expected == [4]


@example(seed=0, removed=31)
@settings(max_examples=8, deadline=None, derandomize=True)
@given(seed=st.integers(0, 1000), removed=st.sampled_from([4, 17, 31]))
def test_each_mother_gets_her_own_tagged_draw_before_and_after_removal(
    seed, removed
):
    """Hold ordinals fixed. Removing someone before numbering can shift them."""
    ordinals = {4: 8, 17: 1, 31: 5}
    registry = ProjectionRNGRegistry(seed, 1)
    expected = {
        person
        for person, ordinal in ordinals.items()
        if registry.tagged_child_generator(
            1, ProjectionModule.FERTILITY, LIVE_FERTILITY_STREAM_TAG, ordinal
        ).random()
        < 0.5
    }
    frame = _roster()
    context = replace(_context(frame, draw=seed), person_ordinals=ordinals)
    for roster in (frame, frame.loc[frame["person_id"] != removed]):
        _, births = _once(roster, table=_table(0.5), context=context)
        actual = births["parent_person_id"].tolist()
        assert actual == sorted(expected.intersection(roster["person_id"]))
    if seed == 0 and removed == 31:
        assert actual == [17]


@settings(max_examples=10, deadline=None, derandomize=True)
@given(seed=st.integers(0, 1000), removed=st.sampled_from([4, 17, 31]))
def test_mortality_removal_preserves_every_other_persons_draw(seed, removed):
    """Remove a person after the loop fixes everyone's ordinal."""
    frame = _roster()
    contexts, seen = [], []
    ids_by_ordinal = dict(enumerate(sorted(frame["person_id"])))
    original = DirectRNGStreams.tagged_child_generator

    def capture(streams, period, module, tag, ordinal):
        generator = original(streams, period, module, tag, ordinal)
        value = generator.random()
        assert module is ProjectionModule.FERTILITY
        assert tag == LIVE_FERTILITY_STREAM_TAG
        seen[-1][ids_by_ordinal[ordinal]] = value
        return SimpleNamespace(random=lambda: value)

    def mortality(roster, context, rng):
        contexts.append(context)
        return roster.loc[roster["person_id"] != removed].copy()

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(DirectRNGStreams, "tagged_child_generator", capture)
        for mortality_step in (_unchanged, mortality):
            seen.append({})
            records = []
            step = _step(_table(0.45), materialize=_materializer(records))
            run_gate(
                frame,
                _modules(step, mortality=mortality_step),
                GateRunRequest(START + 1, draw_index=seed),
                reserved_real_ids=(),
            )
            assert records[0][1]["parent_person_id"].tolist() == sorted(
                person for person, value in seen[-1].items() if value < 0.45
            )
    assert contexts
    assert seen[1] == {
        person: value for person, value in seen[0].items() if person != removed
    }


@example(dtype="float64", empty=False, offset=0)
@example(dtype="object", empty=True, offset=0)
@settings(max_examples=5, deadline=None, derandomize=True)
@given(
    dtype=st.sampled_from(["object", "float64", "Int64"]),
    empty=st.booleans(),
    offset=st.integers(0, 20),
)
def test_adapter_prepares_existing_empty_or_all_missing_links(
    dtype, empty, offset
):
    mother = 2**53 + 2 * offset + 1
    frame = _roster(() if empty else (mother,))
    frame["person_id"] = frame["person_id"].astype("uint64")
    frame["parent_person_id"] = pd.Series([None] * len(frame), dtype=dtype)
    context = _context(frame)
    updated, births = _once(_prepare_ids(frame), context=context)
    updated["person_id"] = frame["person_id"]
    updated["parent_person_id"] = frame["parent_person_id"]
    out = _materializer([])(
        updated, births, context, _marital(), np.random.default_rng(4)
    )
    if empty:
        assert out is not updated
        assert_frame_equal(out, updated)
        return
    assert out["person_id"].dtype == np.dtype("int64")
    assert out["parent_person_id"].dtype == pd.Int64Dtype()
    assert out["parent_person_id"].dropna().tolist() == [mother]


@pytest.mark.parametrize("column", ["person_id", "parent_person_id"])
@pytest.mark.parametrize("value", [2.5, True, 2**63, np.timedelta64(1, "ns")])
def test_adapter_will_not_round_or_overflow_ids(column, value):
    frame = _roster((4,))
    frame[column] = pd.Series([value], dtype=object)
    with pytest.raises(FertilityInputInvalid, match=column):
        _prepare_ids(frame)


def test_sealed_materializer_without_nullable_links_rounds_an_odd_id():
    mother = 2**53 + 1
    frame = _roster((mother,))

    def untyped(updated, births, context, marital, rng):
        result = materialize_maternal_births(updated, births, context, rng)
        assert result["parent_person_id"].dtype == np.dtype("float64")
        assert int(result["parent_person_id"].iat[-1]) == mother - 1
        return result

    with pytest.raises(
        AccountingIdentityError, match="person_id 900 .*parent_person_id"
    ):
        _step(materialize=untyped)(
            frame, _context(frame), _marital(), np.random.default_rng(7)
        )


@example(id_offset=0, order_offset=0)
@settings(max_examples=4, deadline=None, derandomize=True)
@given(id_offset=st.integers(0, 64), order_offset=st.integers(0, 64))
def test_sealed_adapter_preserves_exact_ids_and_orders_for_two_years(
    id_offset, order_offset
):
    mother = 2**53 + 2 * id_offset + 1
    initial = 2**53 + 2 * order_offset
    frame = _roster((mother,))
    frame["age"] = START - frame["birth_year"]
    seed = ParitySeed({mother: initial}, METHODS[0], _source())
    records = []
    run = run_gate(
        frame,
        _modules(
            _step(materialize=_materializer(records)), initialize=seed.seed
        ),
        GateRunRequest(START + 2, draw_index=0),
        reserved_real_ids=(),
    )
    assert len(records) == 2
    for i, (year, births) in enumerate(records, 1):
        assert year == START + i
        assert births["parent_person_id"].dtype == np.dtype("int64")
        assert births["birth_order"].dtype == pd.Int64Dtype()
        assert births["parent_person_id"].tolist() == [mother]
        assert births["birth_order"].tolist() == [initial + i]
        roster = run.projection.slices[i]
        assert roster["person_id"].dtype == np.dtype("int64")
        assert roster["parent_person_id"].dtype == pd.Int64Dtype()
        assert roster[PARITY_COLUMN].dtype == pd.Int64Dtype()
        assert int(roster["person_id"].iat[0]) == mother
        assert int(roster[PARITY_COLUMN].iat[0]) == initial + i
        assert roster[PARITY_COLUMN].iloc[1:].isna().all()
        assert pd.isna(roster["parent_person_id"].iat[0])
        assert roster["parent_person_id"].iloc[1:].tolist() == [mother] * i


@settings(max_examples=10, deadline=None, derandomize=True)
@given(
    initial=st.lists(st.integers(0, 9), min_size=1, max_size=4),
    years=st.integers(1, 4),
    draw=st.integers(0, 20),
)
def test_gate_persists_parity_and_reconciles_every_birth(initial, years, draw):
    frame = _roster(tuple(range(10, 10 + len(initial))))
    frame["age"] = START - frame["birth_year"]
    frame.loc[0, "birth_year"] = START + 1 - FERTILITY_AGE_HI
    frame.loc[0, "age"] = FERTILITY_AGE_HI - 1
    records = []
    seed = ParitySeed(
        dict(zip(frame["person_id"], initial, strict=True)),
        METHODS[0],
        _source(),
    )
    table = _table(decades=tuple(sorted(set(frame["birth_year"] // 10 * 10))))
    result = run_gate(
        frame,
        _modules(
            _step(table, materialize=_materializer(records)),
            initialize=seed.seed,
        ),
        GateRunRequest(START + years, draw_index=draw),
        reserved_real_ids=(),
    )
    births = pd.concat([record for _, record in records], ignore_index=True)
    counts = Counter(births["parent_person_id"])
    previous = dict(zip(frame["person_id"], initial, strict=True))
    for index, snapshot in enumerate(result.projection.slices):
        incumbents = snapshot.set_index("person_id").loc[frame["person_id"]]
        for person, parity in incumbents[PARITY_COLUMN].items():
            assert parity >= previous[person]
            if index:
                year_births = records[index - 1][1]
                assert parity - previous[person] == int(
                    person in set(year_births["parent_person_id"])
                )
            previous[person] = parity
    final = result.projection.slices[-1].set_index("person_id")
    for person, value in zip(frame["person_id"], initial, strict=True):
        assert final.loc[person, PARITY_COLUMN] == value + counts[person]
    assert len(result.events) == len(births)
    assert all(
        event.kind is PopulationEventKind.BIRTH for event in result.events
    )
    ledger_children = final.loc[[event.person_id for event in result.events]]
    assert Counter(ledger_children["parent_person_id"]) == counts
    for account in result.accounting.periods:
        assert account.count_residual == 0
        assert account.weight_residual == 0
    ages = births["birth_year"] - births["parent_person_id"].map(
        frame.set_index("person_id")["birth_year"]
    )
    assert ages.between(FERTILITY_AGE_LO, FERTILITY_AGE_HI).all()


@settings(max_examples=8, deadline=None, derandomize=True)
@given(
    draw=st.integers(0, 30),
    probability=st.sampled_from([0.0, 0.31, 0.79, 1.0]),
)
def test_gate_determinism_permutations_prefixes_and_stream_classes(
    draw, probability
):
    """Keep the opening roster and full schedule fixed across horizons.

    The loop numbers even later cohorts up front (engine/loop.py:242–266).
    """
    frame = _roster()
    frame["age"] = START - frame["birth_year"]
    seed = ParitySeed({4: 1, 17: 5, 31: 0}, METHODS[1], _source())

    def run(roster, horizon, mode="direct"):
        return run_gate(
            roster,
            _modules(
                _step(_table(probability), materialize=_materializer([])),
                initialize=seed.seed,
            ),
            GateRunRequest(horizon, draw_index=draw),
            rng_streams=mode,
            reserved_real_ids=(),
        )

    first = run(frame, START + 3)
    others = [
        run(frame, START + 3),
        run(frame.iloc[::-1].reset_index(drop=True), START + 3),
        run(frame, START + 3, "registry"),
    ]
    for other in others:
        assert first.events == other.events
        for expected, actual in zip(
            first.projection.slices, other.projection.slices, strict=True
        ):
            assert_frame_equal(_canonical(expected), _canonical(actual))
    shorter = run(frame, START + 1)
    prefix = first.read_prefix(START + 1)
    for expected, actual in zip(
        shorter.projection.slices, prefix.slices, strict=True
    ):
        assert_frame_equal(expected, actual)


@example(draw=0, storage="seed")
@example(draw=0, storage="nullable")
@example(draw=0, storage="plain")
@settings(max_examples=8, deadline=None, derandomize=True)
@given(
    draw=st.integers(0, 30),
    storage=st.sampled_from(["seed", "nullable", "plain", "object"]),
)
def test_no_at_risk_woman_matches_a_closed_run_slice_by_slice(draw, storage):
    """Match every value and all storage except the three nullable fields."""
    # Start both paths in the order open_population/harness.py:305–308 uses.
    frame = _canonical(_roster())
    frame["sex"] = "male"
    initialize = None
    if storage == "seed":
        frame = frame.drop(columns=PARITY_COLUMN)
        initialize = ParitySeed({}, METHODS[0], _source()).seed
    elif storage == "nullable":
        frame["person_id"] = frame.person_id.astype("Int64")
        frame["parent_person_id"] = pd.array(
            [pd.NA] * len(frame), dtype="Int64"
        )
    else:
        for name in (PARITY_COLUMN, "birth_order", "parent_person_id"):
            frame[name] = pd.Series(
                [2**53 + 1] * len(frame),
                dtype="int64" if storage == "plain" else object,
            )
    modules = _modules(
        _step(
            rule=BirthDecadeRule("refuse", _source()),
            materialize=_materializer([]),
        ),
        initialize=initialize,
    )
    closed = ProjectionEngine(replace(modules, fertility=_unchanged)).project(
        frame, end_year=START + 3, draw_index=draw
    )
    actual = run_gate(
        frame,
        modules,
        GateRunRequest(START + 3, draw_index=draw),
        reserved_real_ids=(),
    )
    assert not actual.events
    for expected, observed in zip(
        closed.slices, actual.projection.slices, strict=True
    ):
        if expected["year"].iat[0] != START:
            for name in (PARITY_COLUMN, "birth_order", "parent_person_id"):
                if name in expected:
                    expected[name] = expected[name].astype("Int64")
        assert_frame_equal(observed, expected, check_exact=True)
    assert all(
        period.count_residual == 0 and period.weight_residual == 0
        for period in actual.accounting.periods
    )


# The first woman gives birth twice. Only the outside cohort remains in year 3.
@example(
    population=[(35, True, 1), (25, True, 2)],
    probabilities=[100] * 12,
    seed=0,
)
@example(
    population=[(25, True, 2), (35, True, 1), (21, False, 2)],
    probabilities=[75] * 12,
    seed=19,
)
@settings(max_examples=15, deadline=None, derandomize=True)
@given(
    population=st.lists(
        st.tuples(
            st.integers(FERTILITY_AGE_LO - 2, FERTILITY_AGE_HI + 2),
            st.booleans(),
            st.integers(0, 2),
        ),
        min_size=1,
        max_size=6,
    ),
    probabilities=st.lists(st.integers(0, 100), min_size=12, max_size=12),
    seed=st.integers(0, 1000),
)
def test_live_years_equal_one_maternal_kernel_invocation(
    population, probabilities, seed
):
    attrs = pd.DataFrame(
        {
            "person_id": np.arange(21, 21 + len(population), dtype=np.int64),
            "birth_year": [START + 1 - age for age, _, _ in population],
            "sex": [
                "female" if female else "male" for _, female, _ in population
            ],
            "start_exposure_year": START + 1,
            "censor_year": [
                START + 1 + duration for _, _, duration in population
            ],
        }
    )
    # Omit one represented decade so the kernel's outside-fit zero is covered.
    represented = sorted(set(attrs["birth_year"] // 10 * 10))
    fitted = represented[:-1] or [represented[0] - 10]
    table = {
        (age, parity, decade): probabilities[
            (age - FERTILITY_AGE_LO + 3 * parity + decade // 10) % 12
        ]
        / 100
        for age in range(FERTILITY_AGE_LO, FERTILITY_AGE_HI + 1)
        for parity in range(4)
        for decade in fitted
    }
    components = _components(table)
    kernel_rng = np.random.default_rng(seed)
    expected = simulate_maternal_births(
        SimpleNamespace(attrs=attrs),
        set(attrs["person_id"]),
        components,
        kernel_rng,
    )
    live_rng = np.random.default_rng(seed)
    callback_rng = np.random.default_rng(seed)
    calls = []
    step = LiveRosterFertility(
        components,
        BirthDecadeRule("zero_outside_fit", _source()),
        _unexpected,
        draws=lambda ids, context: live_rng.random(ids.size),
    )
    projection = replace(
        step,
        materialize=_capture(calls),
        draws=lambda ids, context: callback_rng.random(ids.size),
    )
    frame = _roster(tuple(attrs["person_id"]))
    for column in ("birth_year", "sex"):
        frame[column] = attrs[column].to_numpy()
    frame = ParitySeed(
        {int(person): 0 for person in attrs["person_id"]},
        METHODS[0],
        _source(),
    ).seed(frame)
    projected = frame.copy()
    for year in range(START + 1, int(attrs["censor_year"].max()) + 1):
        active = set(attrs.loc[attrs["censor_year"] >= year, "person_id"])
        frame = frame.loc[frame["person_id"].isin(active)].copy()
        frame, births = step.generate_events(frame, _context(frame, year=year))
        projected = projected.loc[projected["person_id"].isin(active)].copy()
        projected = projection(
            projected, _context(projected, year=year), _marital(), None
        )
        assert len(calls) == year - START
        assert calls[-1][2].year == year
        annual = expected.loc[expected["birth_year"] == year]
        for observed in (births, calls[-1][1]):
            assert_frame_equal(
                observed.reset_index(drop=True),
                annual.reset_index(drop=True),
                check_dtype=True,
                check_like=False,
                check_exact=True,
            )
    assert live_rng.bit_generator.state == kernel_rng.bit_generator.state
    assert callback_rng.bit_generator.state == kernel_rng.bit_generator.state


def _gate(frame, mode, years=1, scheduled=None, **step):
    return run_gate(
        frame.assign(age=START - frame["birth_year"]),
        _modules(_step(**step)),
        GateRunRequest(START + years, start_year=START),
        scheduled_entries=scheduled,
        rng_streams=mode,
        reserved_real_ids=(),
    )


@pytest.mark.parametrize("mode", ["direct", "registry"])
@example(cell=np.array([(17,)], dtype=[("partner", "i8")])[0])
@example(cell=np.array([1.0, np.nan]))
@example(cell=np.array([1, 2]))
@example(cell=np.array([pd.NA], dtype=object))
@example(cell=np.array([2**53 + 1]))
@example(cell=np.array([1]))
@example(cell={"flags": np.array([1, 2])})
@example(cell=MappingProxyType({"x": 1}))
@example(cell=memoryview(b"abc"))
@example(cell=[np.nan])
@settings(max_examples=4, deadline=None, derandomize=True)
@given(cell=st.lists(st.integers(), max_size=3).map(tuple))
def test_gate_rejects_container_cells_before_draws(mode, cell):
    frame = _roster((4,))
    frame["history"] = pd.Series([cell], dtype=object)
    with pytest.raises(FertilityInputInvalid, match="history"):
        _gate(frame, mode, draws=_unexpected, materialize=_unexpected)


@pytest.mark.parametrize("mode", ["direct", "registry"])
@example(value=np.timedelta64(1, "ns"))
@example(value=1)
@example(value=1.0)
@example(value=np.array([0, 1]))
@example(value="True")
@example(value=None)
@example(value=np.bool_(False))
@example(value=np.bool_(True))
@example(value=pd.NA)
@settings(max_examples=5, deadline=None, derandomize=True)
@given(value=st.booleans() | st.integers() | st.text(max_size=4))
def test_gate_checks_markers_before_selection(mode, value):
    frame = _roster((4,))
    frame[FERTILITY_MARKER] = pd.Series([value], dtype=object)
    if value is None or value is pd.NA or isinstance(value, (bool, np.bool_)):
        if value is not None and value is not pd.NA and value:
            with pytest.raises(LaterGenerationUndefined, match="2001"):
                _gate(frame, mode)
            return
        run = _gate(frame, mode)
        assert len(run.events) == 1
    else:
        with pytest.raises(FertilityInputInvalid, match=FERTILITY_MARKER):
            _gate(frame, mode, draws=_unexpected, materialize=_unexpected)


@example(label=2)
@settings(max_examples=3, deadline=None, derandomize=True)
@given(label=st.integers() | st.tuples(st.text(max_size=3)))
def test_roster_labels_are_strings(label):
    frame = _roster((4,))
    frame[label] = 1
    with pytest.raises(FertilityInputInvalid, match="columns"):
        _once(frame, draws=_unexpected)


@example(roster=None)
@settings(max_examples=3, deadline=None, derandomize=True)
@given(roster=st.lists(st.integers(), max_size=2))
def test_roster_requires_a_frame_before_draws(roster):
    with pytest.raises(FertilityInputInvalid, match="roster"):
        _once(roster, context=_context(_roster()), draws=_unexpected)


@pytest.mark.parametrize("mode", ["direct", "registry"])
@example(dtype="object")
@example(dtype="float64")
@settings(max_examples=3, deadline=None, derandomize=True)
@given(dtype=st.sampled_from(["string", "uint64", "Int64"]))
def test_empty_gate_accepts_any_id_count_and_link_storage(mode, dtype):
    counts = [PARITY_COLUMN, "birth_order", "parent_person_id"]
    frame = _roster(())
    frame[counts] = None
    frame = frame.astype(dict.fromkeys(["person_id", *counts], dtype))
    run = _gate(frame, mode, years=2, draws=_unexpected)
    assert not run.events
    opening = run.projection.slices[0]
    assert opening.empty and opening.person_id.dtype == frame.person_id.dtype
    for roster in run.projection.slices[1:]:
        assert roster.empty and roster.person_id.dtype == pd.Int64Dtype()
        assert set(roster[counts].dtypes.astype(str)) == {"Int64"}
    for period in run.accounting.periods:
        assert period.weight_residual == period.count_residual == 0


@pytest.mark.parametrize("mode", ["direct", "registry"])
@pytest.mark.parametrize("dtype", ["float64", "boolean", "string", "uint64"])
def test_empty_roster_may_come_back_with_any_count_and_link_storage(
    mode, dtype
):
    """Convert, not refuse, empty counts and links the materializer recasts."""
    counts = [PARITY_COLUMN, "birth_order", "parent_person_id"]
    frame = _roster(())
    frame[counts] = None
    frame = frame.astype(dict.fromkeys(counts, "Int64"))

    def recast(roster, *args):
        return roster.astype(dict.fromkeys(counts, dtype))

    run = _gate(frame, mode, years=2, draws=_unexpected, materialize=recast)
    assert not run.events
    for roster in run.projection.slices[1:]:
        assert roster.empty and roster.person_id.dtype == pd.Int64Dtype()
        assert set(roster[counts].dtypes.astype(str)) == {"Int64"}


@example(name=SECOND_PARENT_COLUMN, row=1, value=0, born=True)
@example(name=SECOND_PARENT_COLUMN, row=1, value=False, born=False)
@example(name=SECOND_PARENT_UNLINKED_COLUMN, row=0, value=False, born=True)
@example(name="synthetic_entry", row=0, value=False, born=False)
@example(name="synthetic_entry", row=0, value=0, born=False)
@example(name="synthetic_entry", row=0, value=True, born=False)
@example(name=FERTILITY_MARKER, row=1, value=np.bool_(False), born=True)
@example(name=FOREIGN_BORN_COLUMN, row=2, value=np.bool_(False), born=True)
@example(name=FERTILITY_MARKER, row=1, value=np.bool_(True), born=False)
@example(name=SECOND_PARENT_UNLINKED_COLUMN, row=0, value=pd.NaT, born=True)
@example(
    name=SECOND_PARENT_COLUMN, row=2, value=np.timedelta64(0, "ns"), born=False
)
@settings(max_examples=32, deadline=None, derandomize=True)
@given(
    name=st.sampled_from(PACKET_COLUMNS),
    row=st.integers(0, 2),
    value=(
        st.none()
        | st.booleans()
        | st.integers()
        | st.floats()
        | st.text(max_size=8)
        | st.binary(max_size=4)
        | st.dates()
        | st.decimals(allow_nan=False)
        | st.just(pd.NA)
    ),
    born=st.booleans(),
)
def test_added_column_is_empty_for_every_incumbent(name, row, value, born):
    frame = _roster()

    def add(*args):
        out = _capture([])(*args)
        if name not in out:
            out[name] = pd.NA
        out[name] = out[name].astype(object)
        out.at[row, name] = value
        return out.iloc[::-1]

    step = _step(_table(float(born)), materialize=add)
    flag = isinstance(value, (bool, np.bool_)) and not value
    flags = ("synthetic_entry", *OUT_OF_DOMAIN_COLUMNS.values())
    if pd.isna(value) or (flag and name in flags):
        assert name in step(frame, _context(frame), _marital(), None)
    else:
        with pytest.raises(
            AccountingIdentityError, match=str(frame.person_id.iat[row])
        ):
            step(frame, _context(frame), _marital(), None)


_ROSTER_COLUMNS = set(_roster().columns)


@pytest.mark.parametrize("mode", ["direct", "registry"])
@example(name="nawi")
@example(name="taxable_max")
@example(name="future")
@example(name="out_of_domain_retirement")
@settings(max_examples=5, deadline=None, derandomize=True)
@given(
    name=st.text(max_size=32).filter(
        lambda name: name not in PACKET_COLUMNS and name not in _ROSTER_COLUMNS
    )
)
def test_gate_rejects_other_new_columns_even_when_missing(mode, name):
    records = []

    def add(*args):
        out = _materializer(records)(*args)
        out[name] = None
        return out

    with pytest.raises(AccountingIdentityError) as caught:
        _gate(_roster((4,)), mode, years=2, materialize=add)
    assert name in str(caught.value)
    assert [year for year, _ in records] == [START + 1]


@pytest.mark.parametrize("mode", ["direct", "registry"])
@example(column=SECOND_PARENT_COLUMN, value=17)
@example(column=SPOUSE_ABROAD_COLUMN, value=77)
@settings(max_examples=3, deadline=None, derandomize=True)
@given(
    column=st.sampled_from([SECOND_PARENT_COLUMN, SPOUSE_ABROAD_COLUMN]),
    value=st.integers(0, 100),
)
def test_gate_refuses_invented_incumbent_links(mode, column, value):
    frame = _roster((4, 6, 17))
    frame.loc[1, "birth_year"] = START - 1
    frame.loc[2, "sex"] = "male"
    frame.loc[0, PARITY_COLUMN] = 1
    frame["parent_person_id"] = pd.array([pd.NA, 4, pd.NA], dtype="Int64")
    person = 6 if column == SECOND_PARENT_COLUMN else 4

    def invent(*args):
        out = _materializer([])(*args)
        out[column] = pd.array([pd.NA] * len(out), dtype="Int64")
        out.loc[out.person_id == person, column] = value
        return out

    with pytest.raises(AccountingIdentityError, match=f"{person}.*{column}"):
        _gate(frame, mode, materialize=invent)


@pytest.mark.parametrize("mode", ["direct", "registry"])
@example(value=False)
@example(value=np.bool_(False))
@example(value=0)
@example(value=None)
@settings(max_examples=3, deadline=None, derandomize=True)
@given(value=st.integers(-10, 10) | st.just(pd.NA))
def test_new_second_parent_cannot_link_a_prior_child_to_zero(mode, value):
    frame = _roster((0, 4))
    frame.loc[0, "sex"] = "male"
    frame["household_id"] = pd.array([90, 10], dtype="Int64")
    table = _table(0.0)
    table[(25, 0, 2000)] = 1.0

    def packet(updated, births, context, *args):
        out = _materializer([])(updated, births, context, *args)
        if context.period_index == 2:
            assert births.empty
            assert out.person_id.tolist() == [0, 4, 5]
            out[SECOND_PARENT_COLUMN] = pd.Series(
                [None, None, value], dtype=object
            )
        return out

    def run():
        return _gate(frame, mode, years=2, table=table, materialize=packet)

    if pd.isna(value):
        final = run().projection.slices[-1].set_index("person_id")
        assert final.at[5, "parent_person_id"] == 4
        assert final[SECOND_PARENT_COLUMN].isna().all()
        assert final[SECOND_PARENT_COLUMN].dtype == pd.Int64Dtype()
    else:
        with pytest.raises(
            AccountingIdentityError, match=f"5.*{SECOND_PARENT_COLUMN}"
        ):
            run()


@example(label="entry_kind", dtype="string", born=True)
@example(label="entry_year", dtype="string", born=True)
@example(label="entry_year", dtype="Int8", born=True)
@settings(max_examples=5, deadline=None, derandomize=True)
@given(
    label=st.sampled_from(["entry_kind", "entry_year"]),
    dtype=st.sampled_from(["object", "Int64"]),
    born=st.booleans(),
)
def test_gate_reserves_entry_labels(label, dtype, born):
    def add(*args):
        out = _materializer([])(*args)
        out[label] = pd.array([pd.NA] * len(out), dtype=dtype)
        return out

    with pytest.raises(AccountingIdentityError, match=label):
        _gate(
            _roster((4,)), "direct", table=_table(float(born)), materialize=add
        )


@example(parity=7)
@example(parity=0)
@example(parity=None)
@example(parity=False)
@example(parity=0.0)
@settings(max_examples=5, deadline=None, derandomize=True)
@given(parity=st.integers(0, 100))
def test_gate_checks_newborn_parity(parity):
    def add(updated, *args):
        out = _materializer([])(updated, *args)
        out[PARITY_COLUMN] = out[PARITY_COLUMN].astype(object)
        out.at[len(updated), PARITY_COLUMN] = parity
        return out

    frame = _roster((4,))
    if parity is None or (type(parity) is int and parity == 0):
        run = _gate(frame, "direct", years=2, materialize=add)
        assert len(run.events) == 2
    else:
        with pytest.raises(AccountingIdentityError, match="5.*parity"):
            _gate(frame, "direct", years=2, materialize=add)


@pytest.mark.parametrize("mode", ["direct", "registry"])
@example(callback="materialize", period=1)
@example(callback="draws", period=1)
@settings(max_examples=4, deadline=None, derandomize=True)
@given(
    callback=st.sampled_from(["draws", "materialize"]),
    period=st.integers(1, 2),
)
def test_callbacks_cannot_swap_ordinals(mode, callback, period):
    frame = _roster((4, 17))
    table = _table(0.5)
    control = _gate(frame, mode, years=2, table=table)
    final = control.projection.slices[-1]
    assert final.parent_person_id.dropna().tolist() == [17, 4]

    def swap(context):
        if context.period_index == period:
            d = context.person_ordinals
            d[4], d[17] = d[17], d[4]

    def draws(ids, context):
        swap(context)
        return np.zeros(len(ids))

    def materialize(updated, births, context, marital, rng):
        out = _materializer([])(updated, births, context, marital, rng)
        swap(context)
        return out

    refusal = (
        FertilityDrawInvalid
        if callback == "draws"
        else AccountingIdentityError
    )
    with pytest.raises(refusal) as caught:
        _gate(
            frame,
            mode,
            years=2,
            table=table,
            **{callback: draws if callback == "draws" else materialize},
        )
    assert isinstance(caught.value.__cause__, TypeError)


@settings(max_examples=3, deadline=None, derandomize=True)
@given(ordinal=st.integers(1, 100))
def test_callback_views_follow_the_run_mapping_and_share_the_allocator(
    ordinal,
):
    frame = _roster((4,))
    ordinals = {4: 0}
    context = replace(
        _context(frame), person_ordinals=MappingProxyType(ordinals)
    )
    calls, seen = [], []

    def draws(ids, served):
        seen.append(served)
        return np.zeros(len(ids))

    step = _step(draws=draws, materialize=_capture(calls))
    step(frame, context, _marital(), None)
    ordinals[900] = ordinal
    assert seen[0].rng_registry is not calls[0][2].rng_registry
    for served in (seen[0], calls[0][2]):
        assert served.person_ordinals[900] == ordinal
        assert served.synthetic_id_allocator is context.synthetic_id_allocator
        assert served.rng_registry == context.rng_registry
        assert served.rng_registry is not context.rng_registry
        assert served.metadata is context.metadata


@example(name="extra", value=[1])
@example(
    name=FOREIGN_BORN_COLUMN,
    value=np.array([(17,)], dtype=[("partner", "i8")])[0],
)
@example(name=FERTILITY_MARKER, value=1)
@settings(max_examples=3, deadline=None, derandomize=True)
@given(name=st.just("extra"), value=st.lists(st.integers(), max_size=2))
def test_newborn_cells_obey_the_roster_contract(name, value):
    frame = _roster((4,))

    def alter(*args):
        out = _capture([])(*args)
        out[name] = pd.Series([False, value], dtype=object)
        return out

    with pytest.raises(AccountingIdentityError, match=f"900.*{name}"):
        _step(materialize=alter)(frame, _context(frame), _marital(), None)


@example(column="parity", dtype="int64")
@example(column="parent_person_id", dtype="int64")
@example(column="birth_order", dtype="int64")
@settings(max_examples=5, deadline=None, derandomize=True)
@given(
    column=st.sampled_from(["parity", "parent_person_id", "birth_order"]),
    dtype=st.sampled_from(["int64", "object"]),
)
def test_scheduled_arrival_after_birthless_year(column, dtype):
    frame = _roster((4,))
    value = 0 if column == PARITY_COLUMN else 2**53 + 1
    frame[column] = pd.Series([value], dtype=dtype)
    entrant = _roster((20,)).drop(columns=[column], errors="ignore")
    entrant["year"] = START + 1
    entrant["sex"] = "male"
    entrant[FERTILITY_MARKER] = True
    table = _table(0.0)
    table[(26, 0, 2000)] = 1.0
    if dtype == "int64" and value:
        # The schedule refuses a join that would round before any draw.
        with pytest.raises(
            ScheduleIntegerLoss, match=f"{column} changes person 4"
        ):
            _gate(
                frame,
                "direct",
                years=2,
                scheduled={START + 2: entrant},
                table=table,
                draws=_unexpected,
                materialize=_unexpected,
            )
        return
    run = _gate(
        frame, "direct", years=2, scheduled={START + 2: entrant}, table=table
    )
    first, final = run.projection.slices[1:]
    assert first[column].dtype == final[column].dtype == pd.Int64Dtype()
    assert first[column].iat[0] == value
    assert final.person_id.tolist() == [4, 20, 21]
    assert pd.isna(final[column].iat[1])
    assert final.parent_person_id.iat[2] == 4
    assert final.parity.iat[0] == 1
    if column != PARITY_COLUMN:
        assert final[column].iat[0] == value


@example(prior=True, initial=1)
@example(prior=False, initial=0)
@example(prior=True, initial=2**53)
@settings(max_examples=4, deadline=None, derandomize=True)
@given(prior=st.booleans(), initial=st.integers(1, 8))
def test_existing_orders_follow_allocated_ids(prior, initial):
    frame = _roster((4, 6, 17))
    frame.loc[1, "birth_year"] = START - 1
    frame[PARITY_COLUMN] = pd.array([initial, pd.NA, 3], dtype="Int64")
    frame["parent_person_id"] = pd.array([pd.NA, 4, pd.NA], dtype="Int64")
    frame["birth_order"] = pd.array(
        [pd.NA, 1 if prior else pd.NA, pd.NA], dtype="Int64"
    )
    run = _gate(frame, "direct", years=2)
    final = _canonical(run.projection.slices[-1])
    assert final.birth_order.dtype == pd.Int64Dtype()
    assert final.birth_order.iloc[3:].tolist() == [
        initial + 1,
        4,
        initial + 2,
        5,
    ]
    assert final.parent_person_id.iloc[3:].tolist() == [4, 17, 4, 17]


@example(year=1991)
@settings(max_examples=4, deadline=None, derandomize=True)
@given(year=st.integers(1990, 1999))
def test_refuse_interior_decade_gap(year):
    frame = _roster((4, 17)).assign(birth_year=year)
    with pytest.raises(ExtrapolationUndeclared, match="1990"):
        _gate(
            frame,
            "direct",
            table=_table(1.0, (1980, 2000)),
            rule=BirthDecadeRule("continue_from", _source(), 1980),
            draws=_unexpected,
            materialize=_unexpected,
        )


@pytest.mark.parametrize(
    "field,person",
    [("weight", 19), ("parent_person_id", 4), (FERTILITY_MARKER, 17)],
)
@example(value=88)
@example(value=66)
@settings(max_examples=3, deadline=None, derandomize=True)
@given(value=st.integers(43, 100))
def test_gate_checks_second_child_and_birthless_incumbents(
    field, person, value
):
    frame = _roster((4, 17))
    if field == "parent_person_id":
        frame[field] = pd.array([42, 42], dtype="Int64")

    def change(updated, births, *args):
        assert len(births) == (2 if field == "weight" else 0)
        out = _materializer([])(updated, births, *args)
        if field == FERTILITY_MARKER:
            out[field] = [False, True]
        else:
            out.loc[out.person_id == person, field] = value
        return out

    with pytest.raises(AccountingIdentityError, match=f"{person}.*{field}"):
        _gate(
            frame,
            "direct",
            table=_table(float(field == "weight")),
            materialize=change,
        )


@pytest.mark.parametrize("mode", ["direct", "registry"])
@example(initial=0)
@settings(max_examples=3, deadline=None, derandomize=True)
@given(initial=st.integers(0, 12))
def test_packet_shape_over_two_birth_years(mode, initial):
    frame = _roster((4, 17))
    frame.loc[1, "sex"] = "male"
    frame.loc[0, PARITY_COLUMN] = initial
    flags = ["synthetic_entry", *OUT_OF_DOMAIN_COLUMNS.values()]

    def packet(updated, births, context, marital, rng):
        assert context.person_ordinals[4] == 0
        out = _capture([])(updated, births, context, marital, rng)
        child = ~out.person_id.isin(updated.person_id)
        out.loc[child, "sex"] = "female"
        out.loc[child, PARITY_COLUMN] = 0
        for name, dtype, value in [
            (SECOND_PARENT_COLUMN, "Int64", 17),
            (SECOND_PARENT_UNLINKED_COLUMN, "string", pd.NA),
            (FOREIGN_BORN_COLUMN, "boolean", False),
        ]:
            if name not in out:
                out[name] = pd.array([pd.NA] * len(out), dtype=dtype)
            out.loc[child, name] = value
        for name in flags:
            if name not in out:
                out[name] = False
            out.loc[child, name] = True
            out[name] = out[name].astype("boolean")
        for name in [
            *updated.select_dtypes(include="integer"),
            "parent_person_id",
            "birth_order",
        ]:
            out[name] = out[name].astype("Int64")
        return out

    run = _gate(frame, mode, years=2, materialize=packet)
    final = _canonical(run.projection.slices[-1])
    assert len(run.events) == 2
    assert len(PACKET_COLUMNS) == 11
    for roster in run.projection.slices[1:]:
        assert set(PACKET_COLUMNS) <= set(roster)
    assert final.person_id.tolist() == [4, 17, 18, 19]
    assert final.birth_order.dropna().tolist() == [initial + 1, initial + 2]
    assert final[SECOND_PARENT_COLUMN].dropna().tolist() == [17, 17]
    assert final.parity.tolist() == [initial + 2, 0, 0, 0]
    assert final[flags].all(axis=1).tolist() == [False, False, True, True]
    assert final.entry_year.dropna().tolist() == [START + 1, START + 2]


@pytest.mark.parametrize("mode", ["direct", "registry"])
@pytest.mark.parametrize("entrant_dtype", ["float64", "UInt64", None])
@example(link=2**53 + 1)
@example(link=2**53 - 1)
@settings(max_examples=2, deadline=None, derandomize=True)
@given(link=st.integers(100, 2**53 - 1))
def test_gate_checks_links_in_year_of_scheduled_join(
    mode, entrant_dtype, link
):
    household = entrant_dtype is None
    column = "household_id" if household else SECOND_PARENT_COLUMN
    frame = _roster((4, 17) if household else (4, link - 1, link))
    frame.loc[1:, "sex"] = "male"
    entrant = _roster((20,)).assign(year=START + 1, age=25, sex="male")
    if household:
        frame[column] = pd.Series([link, link - 1], dtype="int64")
        entrant = entrant.drop(columns=column)
        person = 4
    else:
        entrant[column] = pd.Series([None], dtype=entrant_dtype)
        person = link + 1

    table = _table(0.0)
    table[(26 if household else 25, 0, 2000)] = 1.0
    drawn = []

    def draws(ids, context):
        drawn.append(context.year)
        return np.zeros(len(ids))

    def packet(updated, births, *args):
        out = _materializer([])(updated, births, *args)
        if not household and not births.empty:
            out[column] = pd.array(
                [pd.NA] * len(updated) + [link], dtype="Int64"
            )
        return out

    def run():
        return _gate(
            frame,
            mode,
            years=2,
            scheduled={START + 2: entrant},
            table=table,
            draws=draws,
            materialize=packet,
        )

    if link >= 2**53:
        if household:  # The schedule refuses this join before any draw.
            refusal, years = ScheduleIntegerLoss, []
            message = f"{column} changes person {person}"
        else:
            refusal, years = IdOrStreamCollision, [START + 1]
            message = f"{person}.*{column}"
        with pytest.raises(refusal, match=message):
            run()
        assert drawn == years
        return
    first, last = run().projection.slices[1:]
    for roster in (first, last):
        assert int(roster.set_index("person_id").at[person, column]) == link
    if household:
        assert first.person_id.tolist() == [4, 17]
        assert first[column].tolist() == [link, link - 1]
        assert [int(value) for value in last[column].dropna()] == [
            link,
            link - 1,
            link,
        ]
        assert last.person_id.tolist() == [4, 17, 20, 21]
    else:
        assert first.person_id.tolist() == [4, link - 1, link, person]
        assert last.person_id.tolist() == [4, 20, link - 1, link, person]
        assert last[column].dropna().tolist() == [link]
    assert last.parent_person_id.dropna().tolist() == [4]


@example(value=-float(2**53))
@example(value=np.float64(2**53))
@example(value=np.float32(-(2**53)))
@example(value=float(2**53 - 1))
@example(value=2**53 + 1)
@settings(max_examples=8, deadline=None, derandomize=True)
@given(value=st.integers(-(2**54), 2**54).map(float))
def test_link_precision_depends_on_each_cell_in_object_storage(value):
    frame = _roster((4, 17))
    frame["other_id"] = pd.Series([1, value], dtype=object)
    if isinstance(value, (float, np.floating)) and abs(value) >= 2**53:
        with pytest.raises(IdOrStreamCollision, match="17.*other_id"):
            _once(frame, draws=_unexpected)
    else:
        updated, _ = _once(frame)
        assert_frame_equal(updated[["other_id"]], frame[["other_id"]])


@pytest.mark.parametrize("mode", ["direct", "registry"])
@example(link=2**53 + 1)
@settings(max_examples=3, deadline=None, derandomize=True)
@given(link=st.integers(2**53, 2**54))
def test_gate_refuses_rounded_link_on_return(mode, link):
    def packet(*args):
        out = _capture([])(*args)
        out[SECOND_PARENT_COLUMN] = pd.Series(
            [None, float(link)], dtype=object
        )
        return out

    with pytest.raises(
        AccountingIdentityError, match=f"5.*{SECOND_PARENT_COLUMN}"
    ) as caught:
        _gate(_roster((4,)), mode, materialize=packet)
    assert isinstance(caught.value.__cause__, IdOrStreamCollision)


@pytest.mark.parametrize("mode", ["direct", "registry"])
@pytest.mark.parametrize(
    "dtype,limit", [("float32", 2**24), ("float64", 2**53)]
)
@example(sign=-1, offset=-1)
@example(sign=1, offset=-1)
@example(sign=-1, offset=0)
@example(sign=1, offset=0)
@example(sign=-1, offset=1)
@example(sign=1, offset=1)
@example(sign=-1, offset=2)
@example(sign=1, offset=2)
@settings(max_examples=3, deadline=None, derandomize=True)
@given(sign=st.sampled_from([-1, 1]), offset=st.integers(-32, 32))
def test_gate_checks_returned_second_parent_precision(
    mode, dtype, limit, sign, offset
):
    partner = sign * (limit + offset)
    frame = _roster((4, partner - sign, partner))
    frame.loc[1:, "sex"] = "male"
    frame["spouse_person_id"] = pd.array([partner, pd.NA, 4], dtype="Int64")

    def packet(updated, births, *args):
        out = _materializer([])(updated, births, *args)
        link = updated.set_index("person_id").at[4, "spouse_person_id"]
        out[SECOND_PARENT_COLUMN] = pd.Series(
            [None] * len(updated) + [int(link)], dtype=dtype
        )
        if offset == 1:
            assert int(out[SECOND_PARENT_COLUMN].iat[-1]) == partner - sign
        return out

    if offset >= 0:
        with pytest.raises(
            AccountingIdentityError, match=f"rounded {SECOND_PARENT_COLUMN}"
        ):
            _gate(frame, mode, materialize=packet)
    else:
        final = _gate(frame, mode, materialize=packet).projection.slices[-1]
        assert final[SECOND_PARENT_COLUMN].dtype == pd.Int64Dtype()
        assert final[SECOND_PARENT_COLUMN].iloc[:-1].isna().all()
        assert int(final[SECOND_PARENT_COLUMN].iat[-1]) == partner


@example(value=np.float32(2**24), dtype="object", valid=False)
@example(value=-(2**24), dtype="Float32", valid=False)
@example(value=np.float32(2**24 - 1), dtype="object", valid=True)
@example(value=4.5, dtype="float64", valid=False)
@example(value=4 + 0j, dtype="complex128", valid=False)
@example(value=4 + 0j, dtype="object", valid=False)
@example(value=np.complex64(4 + 1j), dtype="object", valid=False)
@example(value=complex(4, np.nan), dtype="object", valid=False)
@example(value=False, dtype="object", valid=False)
@example(value="4", dtype="object", valid=False)
@example(value=2**63, dtype="object", valid=False)
@example(value=-(2**63) - 1, dtype="object", valid=False)
@example(value=2**63 - 1, dtype="object", valid=True)
@example(value=-(2**63), dtype="object", valid=True)
@settings(max_examples=5, deadline=None, derandomize=True)
@given(
    value=st.integers(-(2**63), 2**63 - 1),
    dtype=st.just("object"),
    valid=st.just(True),
)
def test_second_parent_requires_an_exact_signed_id(value, dtype, valid):
    frame = _roster((4,))

    def packet(*args):
        out = _capture([])(*args)
        out[SECOND_PARENT_COLUMN] = pd.Series([None, value], dtype=dtype)
        return out

    step = _step(materialize=packet)
    if valid:
        links = step(frame, _context(frame), _marital(), None)[
            SECOND_PARENT_COLUMN
        ]
        assert links.dtype == pd.Int64Dtype()
        assert pd.isna(links.iat[0])
        assert int(links.iat[1]) == int(value)
    else:
        # A complex column also represents the incumbent's None as complex.
        person = 4 if dtype == "complex128" else 900
        with pytest.raises(
            AccountingIdentityError, match=f"{person}.*{SECOND_PARENT_COLUMN}"
        ):
            step(frame, _context(frame), _marital(), None)


@pytest.mark.parametrize("streams", [DirectRNGStreams, ProjectionRNGRegistry])
@example(draw=2, period=2)
@settings(max_examples=4, deadline=None, derandomize=True)
@given(draw=st.integers(1, 30), period=st.integers(1, 4))
def test_both_callbacks_replay_the_original_nonzero_draw(
    streams, draw, period
):
    frame = _roster((4, 17))
    original = streams(draw, 4)
    context = replace(
        _context(frame, year=START + period, draw=draw, registry=original),
        person_ordinals={4: 1, 17: 0},
    )

    def uniforms(registry, index, ordinals):
        return [
            registry.tagged_child_generator(
                index,
                ProjectionModule.FERTILITY,
                LIVE_FERTILITY_STREAM_TAG,
                ordinal,
            ).random()
            for ordinal in ordinals
        ]

    expected = uniforms(original, period, [1, 0])
    observed = []

    def record(served):
        values = uniforms(
            served.rng_registry,
            served.period_index,
            [served.person_ordinals[i] for i in (4, 17)],
        )
        observed.append(values)
        return values

    def packet(updated, births, served, *args):
        record(served)
        return updated

    step = _step(
        _table(0.0),
        draws=lambda ids, served: record(served),
        materialize=packet,
    )
    step(frame, context, _marital(), None)
    assert observed == [expected, expected]


@pytest.mark.parametrize("mode", ["direct", "registry"])
@example(callback="draws", change=2)
@example(callback="materialize", change=2)
@settings(max_examples=2, deadline=None, derandomize=True)
@given(
    callback=st.sampled_from(["draws", "materialize"]),
    change=st.integers(1, 30),
)
def test_callback_stream_writes_cannot_change_next_year(
    mode, callback, change
):
    frame = _roster((4, 17))
    default = _step(_table(0.5))

    def run(rewrite):
        uniforms = []

        def record(ids, context):
            values = default._uniforms(ids, context)
            uniforms.append((context.year, values.tolist()))
            if rewrite and context.year == START + 1:
                vars(context.rng_registry).update(draw_index=change)
            return values

        def packet(updated, births, context, *args):
            if callback == "materialize":
                record(np.array([4, 17]), context)
            return _materializer([])(updated, births, context, *args)

        result = _gate(
            frame,
            mode,
            years=2,
            table=_table(0.5),
            materialize=packet,
            draws=record if callback == "draws" else None,
        )
        return (
            uniforms,
            result.projection.slices[-1].parent_person_id.dropna().tolist(),
        )

    control = run(False)
    assert [year for year, _ in control[0]] == [START + 1, START + 2]
    assert control[1] == [17, 4]
    assert run(True) == control


@pytest.mark.parametrize("mode", ["direct", "registry"])
@example(dtype="object")
@example(dtype="Int64")
@settings(max_examples=3, deadline=None, derandomize=True)
@given(dtype=st.sampled_from(["float64", "string", "int64"]))
def test_empty_seed_prepares_for_a_first_year_arrival(mode, dtype):
    columns = [
        "person_id",
        PARITY_COLUMN,
        "birth_order",
        "parent_person_id",
        SECOND_PARENT_COLUMN,
    ]
    opening = _roster(())
    opening[columns] = None
    opening = opening.astype(dict.fromkeys(columns, dtype))
    original = opening.copy()
    entrant = _roster((4,)).assign(age=24)
    seed = ParitySeed({}, METHODS[0], _source())

    def run(frame, fertility):
        return run_gate(
            frame,
            _modules(fertility, initialize=seed.seed),
            GateRunRequest(START + 1, start_year=START),
            scheduled_entries={START + 1: entrant},
            rng_streams=mode,
            reserved_real_ids=(),
        )

    closed = run(opening, _unchanged)
    assert closed.projection.slices[-1].person_id.tolist() == [4]
    live = run(opening, _step())
    first, last = live.projection.slices
    assert first.empty and set(first[columns].dtypes.astype(str)) == {"Int64"}
    assert last.person_id.tolist() == [4, 5]
    assert last.parent_person_id.dropna().tolist() == [4]
    assert last.parity.iat[0] == last.birth_order.iat[1] == 1
    assert last[SECOND_PARENT_COLUMN].isna().all()
    assert_frame_equal(opening, original)
    for populated in ("object", "float64"):
        with pytest.raises(IdOrStreamCollision, match="person_id"):
            run(_roster((1,)).astype({"person_id": populated}), _step())


@pytest.mark.parametrize("mode", ["direct", "registry"])
@example(dtype="object", retype=False)
@example(dtype="Int64", retype=True)
@settings(max_examples=3, deadline=None, derandomize=True)
@given(
    dtype=st.sampled_from(["float64", "string", "int64"]), retype=st.booleans()
)
def test_empty_year_prepares_for_first_scheduled_birth(mode, dtype, retype):
    frame = _roster(()).astype({"person_id": dtype})
    entrant = _roster((4,)).assign(year=START + 1, age=25)
    seen = []

    def packet(updated, births, context, *args):
        seen.append(context.year)
        if updated.empty:
            assert updated.person_id.dtype == pd.Int64Dtype()
            if retype:
                return updated.astype({"person_id": object})
        return _materializer([])(updated, births, context, *args)

    def run():
        return _gate(
            frame,
            mode,
            years=2,
            scheduled={START + 2: entrant},
            materialize=packet,
        )

    if retype:
        with pytest.raises(AccountingIdentityError, match="person_id"):
            run()
        assert seen == [START + 1]
    else:
        first, last = run().projection.slices[1:]
        assert first.empty and first.person_id.dtype == pd.Int64Dtype()
        assert last.person_id.tolist() == [4, 5]
        assert last.parent_person_id.dropna().tolist() == [4]


@pytest.mark.parametrize("mode", ["direct", "registry"])
@settings(max_examples=3, deadline=None, derandomize=True)
@given(dtype=st.sampled_from(["category", "string", "Int8"]))
def test_gate_refuses_reencoded_entry_year_before_labeling(mode, dtype):
    frame = _roster((4,))
    # A prior year fits a category. The other two casts need missing cells.
    years = 2 if dtype == "category" else 1
    if years == 1:
        frame["entry_year"] = pd.array([pd.NA], dtype="Int64")
    records = []

    def packet(updated, births, context, *args):
        out = _materializer(records)(updated, births, context, *args)
        if context.period_index == years:
            out["entry_year"] = out.entry_year.astype(dtype)
        return out

    with pytest.raises(AccountingIdentityError, match="entry_year"):
        _gate(frame, mode, years=years, materialize=packet)
    assert len(records) == years


# All pairs can represent the same missing cell. Each row lists the allowed
# alternatives to retaining the handed-over dtype.
_OTHER = ("Int64", "UInt64", "boolean", "object", "string")
_FLOAT = ("float64", "Float64", "Int64", "UInt64")
_STORAGE = {
    "Int8": ("Int64",),
    "Int64": ("Int64",),
    "UInt8": ("UInt64",),
    "UInt64": ("UInt64",),
    "boolean": ("boolean",),
    "float32": _FLOAT,
    "float64": _FLOAT,
    "Float64": _FLOAT,
    "object": _OTHER,
    "string": _OTHER,
    pd.CategoricalDtype([False, True]): _OTHER,
    pd.SparseDtype("int64", np.nan): _OTHER,
}


@settings(max_examples=len(_STORAGE), deadline=None, derandomize=True)
@given(before=st.sampled_from(tuple(_STORAGE)))
def test_storage_accepts_exactly_the_permitted_pairs(before):
    frame = _roster((4,)).assign(sex="male")
    frame["note"] = pd.Series([np.nan], dtype=before)
    assert frame.note.dtype == before
    context = _context(frame)

    for after in _STORAGE:

        def recode(updated, *args, after=after):
            updated["note"] = pd.Series([np.nan], dtype=after)
            assert updated.note.dtype == after
            return updated

        step = _step({}, materialize=recode)
        if after == before or after in _STORAGE[before]:
            assert step(frame, context, _marital(), None).note.isna().all()
        else:
            with pytest.raises(AccountingIdentityError, match="note"):
                step(frame, context, _marital(), None)


@example(value=7)
@settings(max_examples=3, deadline=None, derandomize=True)
@given(value=st.integers(0, 127))
def test_packet_can_promote_exact_values_and_convert_categorical_sex(value):
    frame = _roster((4,)).astype({"sex": "category"})
    frame["signed"] = np.int8(value)
    frame["unsigned"] = np.uint8(value)
    frame["flag"] = bool(value)
    frame["number"] = np.float32(value)
    types = {
        "sex": "str",
        "signed": "Int64",
        "unsigned": "UInt64",
        "flag": "boolean",
        "number": "Int64",
    }

    def packet(updated, *args):
        return _capture([])(updated.astype(types), *args)

    out = _step(materialize=packet)(frame, _context(frame), _marital(), None)
    expected = frame.astype(types)
    assert_frame_equal(
        out.loc[:0, list(types)], expected[list(types)], check_exact=True
    )


def test_a_daughter_enters_the_draw_at_15():
    born = START + 1 - 15
    frame = _roster((17,)).assign(
        birth_year=born, age=15, entry_kind="maternal_birth", entry_year=born
    )
    frame[FERTILITY_MARKER] = True
    updated, births = _once(frame, table=_table(decades=(born // 10 * 10,)))
    assert births["parent_person_id"].tolist() == [17]
    assert not updated[FERTILITY_MARKER].item()
    assert updated[PARITY_COLUMN].item() == 1
    assert frame[FERTILITY_MARKER].item()
