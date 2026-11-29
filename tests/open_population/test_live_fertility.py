"""Pin live-roster fertility invariants using only invented data.

The differential follows design §7 and the maternal kernel at
``engine/marital.py:338–404``. No fitted component or observed panel is read.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from types import SimpleNamespace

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
from populace_dynamics.engine.rng import ProjectionModule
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
    LIVE_FERTILITY_STREAM_TAG,
    OUT_OF_DOMAIN_COLUMNS,
    PARITY_COLUMN,
    ConventionSource,
    ConventionStatus,
)
from populace_dynamics.open_population.errors import (
    ExtrapolationUndeclared,
    IdOrStreamCollision,
)
from populace_dynamics.open_population.exits import no_marital_transitions
from populace_dynamics.open_population.gates import GateRunRequest, run_gate
from populace_dynamics.open_population.live_fertility import (
    PARITY_SEED_METHODS,
    BirthDecadeRule,
    BirthDecadeRuleInvalid,
    FertilityDrawInvalid,
    FertilityInputInvalid,
    LiveRosterFertility,
    ParitySeed,
    ParitySeedMissing,
)
from populace_dynamics.open_population.streams import DirectRNGStreams

START = 2025
FERTILITY_MARKER = OUT_OF_DOMAIN_COLUMNS["fertility"]
METHODS = ["own_children_in_household", "cps_june_children_ever_born"]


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


def _capture(calls):
    def materialize(frame, births, context, marital, rng):
        calls.append((frame, births.copy(), context, marital, rng))
        return frame

    return materialize


def _step(table=None, *, rule=None, draws=None, materialize=None):
    return LiveRosterFertility(
        _components(table),
        (
            BirthDecadeRule("zero_outside_fit", _source())
            if rule is None
            else rule
        ),
        _unchanged if materialize is None else materialize,
        draws=draws,
    )


def _once(frame, *, table=None, rule=None, draws=None, context=None):
    calls = []
    step = _step(table, rule=rule, draws=draws, materialize=_capture(calls))
    output = step(
        frame,
        _context(frame) if context is None else context,
        _marital(),
        np.random.default_rng(123),
    )
    assert len(calls) == 1
    return output, calls[0][1]


def _materializer(records):
    def materialize(frame, births, context, marital, rng):
        records.append((context.year, births.copy()))
        output = materialize_maternal_births(frame, births, context, rng)
        children = ~output["person_id"].isin(frame["person_id"])
        if children.any():
            if FERTILITY_MARKER not in output:
                output[FERTILITY_MARKER] = False
            output.loc[children, FERTILITY_MARKER] = True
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


@pytest.mark.parametrize("value", [-1, 1.0, 1.5, True, pd.NA, "2"])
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


@pytest.mark.parametrize("person", [True, 17.0, "17", 2**63, -(2**63) - 1])
def test_step_refuses_noninteger_or_out_of_range_roster_ids(person):
    frame = _roster((17,))
    frame["person_id"] = pd.Series([person], dtype=object)
    with pytest.raises(IdOrStreamCollision, match="ID_OR_STREAM_COLLISION"):
        _step()(frame, _context(_roster((17,))), _marital(), None)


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
        LiveRosterFertility(_components(), materialize=_unchanged)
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
        LiveRosterFertility(_components(), rule, _unchanged)


@pytest.mark.parametrize(
    "components", [None, SimpleNamespace(), SimpleNamespace(fertility=[])]
)
def test_step_refuses_a_missing_or_nonmapping_fit(components):
    with pytest.raises(FertilityInputInvalid, match="FERTILITY_INPUT_INVALID"):
        LiveRosterFertility(
            components, BirthDecadeRule("refuse", _source()), _unchanged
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
    assert output[PARITY_COLUMN].tolist() == [1, 1, 1]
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
        _unchanged,
        draws=lambda ids, context: np.ones(ids.size) * 0.9,
    )
    for year in (START + 1, START + 2):
        step(_roster(), _context(_roster(), year=year), _marital(), None)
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


@pytest.mark.parametrize("value", [pd.NA, -1, 1.0, 1.5, True, "1"])
def test_at_risk_parity_refuses_missing_or_noninteger_values(value):
    frame = _roster((17,))
    frame[PARITY_COLUMN] = pd.Series([value], dtype=object)
    with pytest.raises(ParitySeedMissing, match="PARITY_SEED_MISSING"):
        _once(frame)


def test_at_risk_parity_refuses_absent_column():
    with pytest.raises(ParitySeedMissing, match="PARITY_SEED_MISSING"):
        _once(_roster().drop(columns=PARITY_COLUMN))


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


def test_out_of_domain_woman_has_no_draw_birth_or_parity_check():
    frame = _roster((17,))
    frame[FERTILITY_MARKER] = True
    frame[PARITY_COLUMN] = pd.NA
    frame["birth_year"] = pd.NA
    context = replace(_context(frame), rng_registry=None, person_ordinals={})

    def no_draws(*args):
        raise AssertionError("an excluded woman must not draw")

    output, births = _once(frame, context=context, draws=no_draws)
    assert_frame_equal(output, frame)
    assert output is not frame
    assert births.empty


@settings(max_examples=10, deadline=None, derandomize=True)
@given(
    age=st.integers(FERTILITY_AGE_LO, FERTILITY_AGE_HI),
    parity=st.integers(0, 12),
)
def test_out_of_domain_property_excludes_only_the_marked_woman(age, parity):
    frame = _roster((17, 4))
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
    assert_frame_equal(updated, frame)
    assert served_context is context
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
    frame[PARITY_COLUMN] = pd.array([parity] * len(frame), dtype="Int64")
    table = _table(probability, decades=(1990,))
    copied = dict(table)
    copied.update(
        {(age, p, 2000): value for (age, p, _), value in table.items()}
    )
    values = np.random.default_rng(seed).random(len(frame))
    continued, continued_births = _once(
        frame,
        table=table,
        rule=BirthDecadeRule("continue_from", _source(), 1990),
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


def test_continuation_still_refuses_an_earlier_outside_decade():
    frame = _roster((17,))
    frame["birth_year"] = pd.array([1981], dtype="Int64")
    with pytest.raises(ExtrapolationUndeclared, match="1980"):
        _once(
            frame,
            table=_table(decades=(1990,)),
            rule=BirthDecadeRule("continue_from", _source(), 1990),
        )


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
    assert output[PARITY_COLUMN].tolist() == [1, 1, 0]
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
    with pytest.raises(FertilityDrawInvalid, match="FERTILITY_DRAW_INVALID"):
        _once(_roster(), draws=lambda ids, context: values)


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


@settings(max_examples=10, deadline=None, derandomize=True)
@given(seed=st.integers(0, 1000), removed=st.sampled_from([4, 17, 31]))
def test_mortality_removal_preserves_every_other_persons_draw(seed, removed):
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
            run_gate(
                frame,
                _modules(_step(_table(0.45)), mortality=mortality_step),
                GateRunRequest(START + 1, draw_index=seed),
            )
    assert contexts
    assert seen[1] == {
        person: value for person, value in seen[0].items() if person != removed
    }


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


@settings(max_examples=8, deadline=None, derandomize=True)
@given(draw=st.integers(0, 30))
def test_no_at_risk_woman_matches_a_closed_run_slice_by_slice(draw):
    # Start both paths in the order open_population/harness.py:305–308 uses.
    frame = _canonical(_roster())
    frame["sex"] = "male"
    frame = frame.drop(columns=PARITY_COLUMN)
    seed = ParitySeed({}, METHODS[0], _source())
    modules = _modules(
        _step(
            rule=BirthDecadeRule("refuse", _source()),
            materialize=_materializer([]),
        ),
        initialize=seed.seed,
    )
    closed = ProjectionEngine(replace(modules, fertility=_unchanged)).project(
        frame, end_year=START + 3, draw_index=draw
    )
    actual = run_gate(
        frame, modules, GateRunRequest(START + 3, draw_index=draw)
    )
    assert not actual.events
    for expected, observed in zip(
        closed.slices, actual.projection.slices, strict=True
    ):
        assert_frame_equal(observed, expected)
    assert all(
        period.count_residual == 0 and period.weight_residual == 0
        for period in actual.accounting.periods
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
    records = []
    step = LiveRosterFertility(
        components,
        BirthDecadeRule("zero_outside_fit", _source()),
        _capture(records),
        draws=lambda ids, context: live_rng.random(ids.size),
    )
    frame = _roster(tuple(attrs["person_id"]))
    for column in ("birth_year", "sex"):
        frame[column] = attrs[column].to_numpy()
    frame = ParitySeed(
        {int(person): 0 for person in attrs["person_id"]},
        METHODS[0],
        _source(),
    ).seed(frame)
    for year in range(START + 1, int(attrs["censor_year"].max()) + 1):
        active = set(attrs.loc[attrs["censor_year"] >= year, "person_id"])
        frame = frame.loc[frame["person_id"].isin(active)].copy()
        frame = step(frame, _context(frame, year=year), _marital(), None)
    actual = pd.concat([call[1] for call in records], ignore_index=True)
    assert_frame_equal(actual, expected)
    assert live_rng.bit_generator.state == kernel_rng.bit_generator.state
