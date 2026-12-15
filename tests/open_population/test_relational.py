"""Check OP4's relational updates on invented rosters and exit events."""

from __future__ import annotations

from dataclasses import replace
from functools import partial

import numpy as np
import pandas as pd
import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st
from pandas.testing import assert_frame_equal

from populace_dynamics.cola_track_a.adapters import (
    adopt_marital_state,
    widowhood_marital_step,
)
from populace_dynamics.cola_track_a.opening import MARITAL_COLUMNS
from populace_dynamics.engine.accounting import PopulationEventKind
from populace_dynamics.engine.entrant_schedule import ENTRY_KIND_IMMIGRANT
from populace_dynamics.engine.loop import (
    PeriodContext,
    PeriodModules,
)
from populace_dynamics.engine.rng import (
    ProjectionModule,
    ProjectionRNGRegistry,
)
from populace_dynamics.open_population.conventions import (
    SPOUSE_ABROAD_COLUMN as ABROAD,
)
from populace_dynamics.open_population.conventions import (
    SPOUSE_ABROAD_YEAR_COLUMN as SINCE,
)
from populace_dynamics.open_population.errors import (
    EmigrationMaritalIncompatibility,
)
from populace_dynamics.open_population.events import EventLedger
from populace_dynamics.open_population.exits import no_marital_transitions
from populace_dynamics.open_population.gates import GateRunRequest, run_gate
from populace_dynamics.open_population.relational import (
    ExitAwareMaritalStep,
    InvalidRelationalInput,
    SpouseAlreadyAbroad,
    UnboundMaritalStep,
    apply_spouse_abroad,
)

START = 2030
BIG = 2**53 + 1
LINK = "spouse_person_id"
STATUS = "marital_status"
DEATH = PopulationEventKind.DEATH
MOVE = PopulationEventKind.EMIGRATION


def _roster(links):
    size = len(links)
    return pd.DataFrame(
        {
            "person_id": list(links),
            "year": START,
            "weight": np.arange(size) + 0.5,
            STATUS: [
                "single" if p is None else "married" for p in links.values()
            ],
            LINK: pd.array(list(links.values()), dtype="Int64"),
            "widowhood_year": pd.array([pd.NA] * size, dtype="Int64"),
            "late_spouse_person_id": pd.array([pd.NA] * size, dtype="Int64"),
            "widowed_in_projection": False,
        }
    )


def test_track_a_marital_schema():
    assert set(MARITAL_COLUMNS) == {
        STATUS,
        LINK,
        "widowhood_year",
        "late_spouse_person_id",
        "widowed_in_projection",
    }
    assert ABROAD not in MARITAL_COLUMNS and SINCE not in MARITAL_COLUMNS


def test_exact_mixed_signedness_and_existing_history():
    frame = _roster({1: BIG, 2: BIG - 1, 3: None})
    frame[LINK] = pd.Series(
        [np.uint64(BIG), np.int64(BIG - 1), None], dtype=object
    )
    frame.loc[0, ["widowhood_year", "late_spouse_person_id"]] = [12, 27]
    frame.loc[0, "widowed_in_projection"] = True
    frame[ABROAD] = pd.array([None, None, BIG + 2], dtype="UInt64")
    frame[SINCE] = pd.array([None, None, BIG - 2], dtype="Int64")
    frame.index = [5, 5, -1]
    before = frame.copy()
    out = apply_spouse_abroad(
        frame, emigrant_ids=[np.uint64(BIG)], year=np.uint64(BIG + 4)
    )
    expected = before.copy()
    expected[LINK] = pd.array([None, BIG - 1, None], dtype="Int64")
    expected[ABROAD] = pd.array([BIG, None, BIG + 2], dtype="Int64")
    expected[SINCE] = pd.array([BIG + 4, None, BIG - 2], dtype="Int64")
    assert_frame_equal(out, expected, check_exact=True)
    assert_frame_equal(
        apply_spouse_abroad(out, emigrant_ids=[BIG], year=BIG + 5),
        expected,
        check_exact=True,
    )
    out.iloc[0, out.columns.get_loc(ABROAD)] = 0
    assert_frame_equal(frame, before, check_exact=True)


@settings(max_examples=30, deadline=None, derandomize=True)
@given(
    links=st.lists(st.sampled_from([None, 20, 21, BIG - 1, BIG]), max_size=9),
    emigrants=st.sets(st.sampled_from([20, 21, BIG - 1, BIG])),
    year=st.integers(-(2**63), 2**63 - 1),
)
@example(links=[None, 21, 20, BIG], emigrants={21, BIG}, year=2**63 - 1)
@example(links=[BIG], emigrants={BIG - 1}, year=START)
def test_pure_idempotent_and_only_matching_links(links, emigrants, year):
    frame = _roster(dict(enumerate(links)))
    frame.index = frame.index[::-1]
    before = frame.copy()
    out = apply_spouse_abroad(frame, emigrant_ids=emigrants, year=year)
    assert out is not frame
    assert_frame_equal(frame, before, check_exact=True)
    repeated = apply_spouse_abroad(out, emigrant_ids=emigrants, year=year)
    assert_frame_equal(out, repeated, check_exact=True)
    matches = [link in emigrants for link in links]
    expected = before.copy()
    if any(matches):
        expected.loc[matches, LINK] = pd.NA
        expected[ABROAD] = pd.array(
            [p if p in emigrants else None for p in links], dtype="Int64"
        )
        expected[SINCE] = pd.array(
            [year if hit else None for hit in matches], dtype="Int64"
        )
    assert_frame_equal(out, expected, check_exact=True)
    out["weight"] = 0
    assert_frame_equal(frame, before, check_exact=True)


def test_no_emigrants_need_no_marital_schema():
    frame = pd.DataFrame({"other": [1]})
    out = apply_spouse_abroad(frame, emigrant_ids=(), year=START)
    assert out is not frame
    assert_frame_equal(out, frame, check_exact=True)


@pytest.mark.parametrize("dtype", ["int64", "uint64", "UInt64"])
def test_minimal_frame_keeps_unmatched_integer_at_full_precision(dtype):
    frame = pd.DataFrame(
        {
            LINK: pd.Series([2**63 - 1, BIG], dtype=dtype),
            STATUS: "married",
        }
    )
    out = apply_spouse_abroad(
        frame, emigrant_ids=[np.uint64(2**63 - 1)], year=-(2**63)
    )
    assert out.at[0, ABROAD] == 2**63 - 1
    assert out.at[0, SINCE] == -(2**63)
    assert pd.isna(out.at[0, LINK])
    assert out.at[1, LINK] == BIG
    assert str(out[LINK].dtype) == "Int64"


def test_unsigned_overflow_cannot_wrap_into_a_matching_negative_link():
    frame = _roster({1: None, 2: None})
    frame[LINK] = pd.array([1, 2**64 - 1], dtype="UInt64")
    frame[STATUS] = "married"
    with pytest.raises(InvalidRelationalInput, match=LINK):
        apply_spouse_abroad(frame, emigrant_ids={-1}, year=START)


def test_a_second_departure_cannot_overwrite_the_first():
    first = apply_spouse_abroad(_roster({1: 2}), emigrant_ids={2}, year=START)
    first.loc[0, LINK] = 3
    before = first.copy()
    with pytest.raises(SpouseAlreadyAbroad, match="SPOUSE_ALREADY_ABROAD"):
        apply_spouse_abroad(first, emigrant_ids={3}, year=START + 1)
    assert_frame_equal(first, before)


@pytest.mark.parametrize(
    "value",
    [
        True,
        np.bool_(False),
        "1",
        1.0,
        np.timedelta64(1, "D"),
        2**63,
        -(2**63) - 1,
    ],
)
def test_refuse_nonintegers_and_overflow(value):
    frame = _roster({1: 2})
    with pytest.raises(InvalidRelationalInput, match="year"):
        apply_spouse_abroad(frame, emigrant_ids={2}, year=value)
    with pytest.raises(InvalidRelationalInput, match="emigrant ID"):
        apply_spouse_abroad(frame, emigrant_ids=[value], year=START)
    for name in ("person_id", LINK, ABROAD, SINCE):
        malformed = frame.copy()
        malformed[ABROAD], malformed[SINCE] = [17], [START - 1]
        malformed[name] = [value]
        with pytest.raises(InvalidRelationalInput, match=name):
            apply_spouse_abroad(malformed, emigrant_ids={4}, year=START)


@pytest.mark.parametrize("missing", [None, np.nan, pd.NA])
def test_refuse_missing_keys_and_year(missing):
    frame = _roster({1: 2})
    with pytest.raises(InvalidRelationalInput, match="year"):
        apply_spouse_abroad(frame, emigrant_ids=[], year=missing)
    with pytest.raises(InvalidRelationalInput, match="emigrant ID"):
        apply_spouse_abroad(frame, emigrant_ids=[missing], year=START)
    frame["person_id"] = [missing]
    with pytest.raises(InvalidRelationalInput, match="person_id"):
        apply_spouse_abroad(frame, emigrant_ids={2}, year=START)


@pytest.mark.parametrize(
    "ids", [None, 1, "", b"1", {}, pd.DataFrame(), [1, 1]]
)
def test_refuse_malformed_or_duplicate_emigrant_ids(ids):
    with pytest.raises(
        InvalidRelationalInput, match="INVALID_RELATIONAL_INPUT"
    ):
        apply_spouse_abroad(_roster({1: 2}), emigrant_ids=ids, year=START)


def test_refuse_invalid_frame_and_duplicate_keys():
    frame = _roster({1: 3, 2: 4})
    for malformed in (
        None,
        frame.rename(columns={LINK: 5}),
        pd.concat([frame, frame[[LINK]]], axis=1),
        frame.assign(person_id=[1, 1]),
    ):
        with pytest.raises(InvalidRelationalInput):
            apply_spouse_abroad(malformed, emigrant_ids={3}, year=START)


@pytest.mark.parametrize("name", [ABROAD, SINCE])
def test_refuse_half_an_abroad_record(name):
    frame = _roster({1: None})
    frame[name] = 5
    with pytest.raises(InvalidRelationalInput, match="both"):
        apply_spouse_abroad(frame, emigrant_ids={9}, year=START)
    frame[SINCE if name == ABROAD else ABROAD] = pd.NA
    with pytest.raises(InvalidRelationalInput, match="incomplete"):
        apply_spouse_abroad(frame, emigrant_ids={9}, year=START)


@pytest.mark.parametrize("status", ["single", pd.NA, True])
def test_refuse_departure_without_married_status(status):
    frame = _roster({1: 2}).assign(marital_status=[status])
    with pytest.raises(EmigrationMaritalIncompatibility, match=STATUS):
        apply_spouse_abroad(frame, emigrant_ids={2}, year=START)


def _unchanged(frame, *args):
    return frame


def _bare(frame):
    return partial(
        widowhood_marital_step, roster_ids=frozenset(frame["person_id"])
    )


def _modules(frame, exits):
    def mortality(current, context, rng):
        keep = [
            exits.get(pid) != (context.year, DEATH)
            for pid in current["person_id"]
        ]
        return current.loc[keep].copy()

    return PeriodModules(
        mortality=mortality,
        aging=lambda f, c, r: f.assign(year=c.year),
        marital_core=ExitAwareMaritalStep(_bare(frame)),
        fertility=adopt_marital_state,
        disability=_unchanged,
        earnings=_unchanged,
        claiming=_unchanged,
        household_composition=_unchanged,
    )


def _hazard(exits):
    def hazard(frame, context):
        return [
            float(exits.get(pid) == (context.year, MOVE))
            for pid in frame["person_id"]
        ]

    return hazard


def _run(frame, exits, **overrides):
    return run_gate(
        frame,
        replace(_modules(frame, exits), **overrides),
        GateRunRequest(START + 3),
        emigration_hazard=_hazard(exits),
    )


def _couples():
    return _roster(
        {1: 2, 2: 1, 3: 4, 4: 3, 5: 6, 6: 5, 7: 8, 8: 7, 9: 99, 10: None}
    )


def _check_history(frame, exits):
    """Derive expected state from opening links and exit dates independently."""
    result = _run(frame, exits)
    assert sorted((e.person_id, e.year, e.kind) for e in result.events) == [
        (pid, *exits[pid]) for pid in sorted(exits)
    ]
    projection = result.projection
    assert len(projection.traces) == 3
    abroad_seen = False
    for trace, closing in zip(
        projection.traces, projection.slices[1:], strict=True
    ):
        year = trace.year
        gone = {p for p, (when, _) in exits.items() if when <= year}
        expected = frame.loc[~frame["person_id"].isin(gone)].copy()
        expected["year"] = year
        # Start afresh each year so a repeated widowhood or a changed date
        # disagrees with the original spouse's one exit.
        abroad = {}
        for index, spouse in expected[LINK].items():
            if pd.isna(spouse) or spouse not in gone:
                continue
            when, cause = exits[spouse]
            expected.at[index, LINK] = pd.NA
            if cause == DEATH:
                expected.at[index, STATUS] = "widowed"
                expected.at[index, "widowhood_year"] = when
                expected.at[index, "late_spouse_person_id"] = spouse
                expected.at[index, "widowed_in_projection"] = True
            else:
                abroad[index] = (spouse, when)
        state = trace.authoritative_marital_state.sim_years
        assert_frame_equal(
            state,
            expected[["person_id", "year", *MARITAL_COLUMNS]],
            check_exact=True,
        )
        abroad_seen |= bool(abroad)
        if abroad_seen:
            for position, column in enumerate((ABROAD, SINCE)):
                expected[column] = pd.array(
                    [
                        abroad[i][position] if i in abroad else None
                        for i in expected.index
                    ],
                    dtype="Int64",
                )
        assert_frame_equal(closing, expected, check_exact=True)


_exit = st.tuples(
    st.integers(START + 1, START + 3), st.sampled_from([MOVE, DEATH])
)


@settings(max_examples=12, deadline=None, derandomize=True)
@given(exits=st.dictionaries(st.integers(1, 10), _exit))
@example(exits={1: (START + 1, MOVE), 2: (START + 2, DEATH)})
@example(
    exits={1: (START + 2, DEATH), 3: (START + 1, MOVE), 6: (START + 2, MOVE)}
)
def test_each_widowhood_traces_to_one_death_and_abroad_persists(exits):
    """Design §7 requires the correct cause for every surviving partner."""
    _check_history(_couples(), exits)


@pytest.mark.parametrize("reverse", [False, True])
def test_mixed_exits_both_spouses_gone_and_outside_link(reverse):
    # Both die, one of each exits, one stayer loses a spouse to death,
    # another to emigration, and the outside link stays as it was.
    exits = {
        1: (START + 1, DEATH),
        2: (START + 1, DEATH),
        3: (START + 1, DEATH),
        4: (START + 1, MOVE),
        5: (START + 1, DEATH),
        7: (START + 1, MOVE),
    }
    if reverse:
        exits = {p + (1 if p % 2 else -1): event for p, event in exits.items()}
    _check_history(_couples(), exits)


def test_adjacent_large_spouses_leave_for_different_reasons():
    _check_history(
        _roster({1: BIG, 2: BIG - 1, BIG - 1: 2, BIG: 1}),
        {BIG - 1: (START + 1, DEATH), BIG: (START + 1, MOVE)},
    )


@pytest.mark.parametrize("cause", [DEATH, MOVE])
def test_no_stayer_means_no_widowhood_or_new_column(cause):
    _check_history(
        _roster({1: 2, 2: 1}),
        {1: (START + 1, DEATH), 2: (START + 1, cause)},
    )


def test_entrants_leave_departure_records_exact_and_gain_their_own():
    """Entrants join by concatenation, some without marital columns."""
    frame = _couples()
    pair = _roster({BIG + 2: BIG + 3, BIG + 3: BIG + 2})
    single = pd.DataFrame({"person_id": [BIG], "weight": [1.0]})
    entrants = pd.concat([pair, single], ignore_index=True)
    exits = {1: (START + 1, MOVE), BIG + 3: (START + 3, MOVE)}
    result = run_gate(
        frame,
        _modules(frame, exits),
        GateRunRequest(START + 3),
        scheduled_entries={START + 2: entrants.assign(year=START + 1)},
        emigration_hazard=_hazard(exits),
    )
    expected = {2: (1, START + 1), BIG + 2: (BIG + 3, START + 3)}
    for stock in result.projection.slices[2:]:
        year = stock["year"].iloc[0]
        gone = {k: v for k, v in expected.items() if v[1] <= year}
        assert BIG in set(stock["person_id"])
        held = stock.set_index("person_id")
        for name in (LINK, ABROAD, SINCE):
            assert str(held[name].dtype) == "Int64"
        records = held.loc[held[ABROAD].notna()]
        assert {
            person: (row[ABROAD], row[SINCE])
            for person, row in records.iterrows()
        } == gone
        assert records[LINK].isna().all()
        assert (records[STATUS] == "married").all()
        assert not records["widowed_in_projection"].any()
        if year < START + 3:
            assert held.at[BIG + 2, LINK] == BIG + 3


def _assert_same(left, right):
    assert left.events == right.events
    assert left.projection.draw_index == right.projection.draw_index
    for a, b in zip(
        left.projection.slices, right.projection.slices, strict=True
    ):
        a, b = a.sort_values("person_id"), b.sort_values("person_id")
        assert_frame_equal(a, b, check_exact=True)
        assert a.to_csv() == b.to_csv()
    for a, b in zip(
        left.projection.traces, right.projection.traces, strict=True
    ):
        assert (a.year, a.steps) == (b.year, b.steps)
        for field in ("sim_years", "births"):
            assert_frame_equal(
                getattr(a.authoritative_marital_state, field),
                getattr(b.authoritative_marital_state, field),
                check_exact=True,
            )


@settings(max_examples=6, deadline=None, derandomize=True)
@given(deaths=st.sets(st.integers(1, 10)), draw=st.integers(0, 50))
@example(deaths={2, 3, 4}, draw=0)
def test_off_and_zero_match_bare_closed_run(deaths, draw):
    frame = _couples()
    plan = {p: (START + 1, DEATH) for p in deaths}
    modules = _modules(frame, plan)
    request = GateRunRequest(START + 2, draw_index=draw)
    closed = run_gate(
        frame, replace(modules, marital_core=_bare(frame)), request
    )
    for hazard in (None, _hazard({})):
        opened = run_gate(frame, modules, request, emigration_hazard=hazard)
        _assert_same(closed, opened)
        for stock in opened.projection.slices:
            assert ABROAD not in stock and SINCE not in stock


@settings(max_examples=6, deadline=None, derandomize=True)
@given(order=st.permutations(range(10)), draw=st.integers(0, 100))
@example(order=list(reversed(range(10))), draw=11)
def test_same_draw_replays_after_permutation(order, draw):
    frame = _couples()
    modules = _modules(frame, {2: (START + 1, DEATH)})

    def project(initial):
        return run_gate(
            initial,
            modules,
            GateRunRequest(START + 2, draw_index=draw),
            emigration_hazard=lambda f, c: np.full(len(f), 0.4),
        )

    first = project(frame)
    _assert_same(first, project(frame))
    _assert_same(first, project(frame.iloc[list(order)]))


@settings(max_examples=6, deadline=None, derandomize=True)
@given(when=st.integers(START + 1, START + 3), reverse=st.booleans())
def test_fertility_sees_departure_before_it_adopts_the_state(when, reverse):
    frame = _roster({1: 2, 2: 1})
    leaving = 1 if reverse else 2
    seen = []

    def observe(current, context, marital, rng):
        seen.append((current.copy(), marital))
        return adopt_marital_state(current, context, marital, rng)

    result = _run(frame, {leaving: (when, MOVE)}, fertility=observe)
    assert len(seen) == 3
    for (actual, marital), trace in zip(
        seen, result.projection.traces, strict=True
    ):
        assert marital is trace.authoritative_marital_state
        if trace.year < when:
            assert ABROAD not in actual and SINCE not in actual
            continue
        assert actual[LINK].isna().all()
        assert actual[ABROAD].tolist() == [leaving]
        assert actual[SINCE].tolist() == [when]
        assert actual[STATUS].tolist() == ["married"]
        assert marital.sim_years[LINK].isna().all()
        assert not marital.sim_years["widowed_in_projection"].any()


@settings(max_examples=4, deadline=None, derandomize=True)
@given(draw=st.integers(0, 99))
def test_marital_slot_preserves_stock_and_module_stream(draw):
    frame = _couples()
    stock = frame.drop(index=[0, 2])[["person_id", "weight"]]
    bare = _bare(frame)
    streams = ProjectionRNGRegistry(draw, 1)
    expected = streams.generator(1, ProjectionModule.MARITAL_CORE)
    seen = []

    def observe(current, context, rng):
        assert rng.bit_generator.state == expected.bit_generator.state
        seen.append(rng)
        assert_frame_equal(
            current[["person_id", "weight"]], stock, check_exact=True
        )
        result = bare(current, context, rng)
        # Only the private copy should reflect changes by the inner step.
        current["person_id"] = -1
        current["weight"] = 0.0
        return result

    modules = replace(
        _modules(frame, {1: (START + 1, DEATH)}),
        marital_core=ExitAwareMaritalStep(observe),
    )
    result = run_gate(
        frame,
        modules,
        GateRunRequest(START + 1, draw_index=draw),
        emigration_hazard=_hazard({3: (START + 1, MOVE)}),
    )
    assert len(seen) == 1
    assert seen[0].bit_generator.state == expected.bit_generator.state
    assert_frame_equal(
        result.projection.slices[-1][["person_id", "weight"]],
        stock,
        check_exact=True,
    )


def test_slots_use_current_emigrations_and_delegate_once_without_draws():
    frame = _roster({1: 6, 2: 7, 3: 8, 4: 9, 5: 10, 10: 5})
    ledger = EventLedger()
    original = frame.copy()
    context = PeriodContext(1, START, 0, {})
    marital_rng = np.random.default_rng(7)
    fertility_rng = np.random.default_rng(8)
    calls = []
    result = no_marital_transitions(frame, context, marital_rng)
    returned = frame.copy()

    def check(actual, coordinates):
        assert coordinates is context
        assert actual is not frame
        assert actual[LINK].iloc[:3].tolist() == [6, 7, 8]
        assert pd.isna(actual[LINK].iloc[3])
        assert actual[LINK].iloc[4:].tolist() == [10, 5]
        assert actual[ABROAD].dropna().tolist() == [9]
        assert actual[SINCE].dropna().tolist() == [START]

    def inner(actual, coordinates, rng):
        check(actual, coordinates)
        assert rng is marital_rng
        calls.append("marital")
        return result

    def fertility(actual, coordinates, marital, rng):
        check(actual, coordinates)
        assert rng is fertility_rng
        assert marital is result
        calls.append("fertility")
        return returned

    template = ExitAwareMaritalStep(inner)
    bound = template.bind(ledger)
    assert template.ledger is None
    assert bound.ledger is ledger
    adopt = bound.adopting(fertility)
    ledger.record(
        frame.iloc[-1:],
        year=START,
        kind=PopulationEventKind.SCHEDULED_ENTRY,
        entry_kind=ENTRY_KIND_IMMIGRANT,
    )
    for pid, year, kind in (
        (6, START - 1, MOVE),
        (7, START + 1, MOVE),
        (8, START, DEATH),
        (9, START, MOVE),
    ):
        ledger.record(_roster({pid: None}), year=year, kind=kind)
    before = tuple(ledger.events)
    assert bound(frame, context, marital_rng) is result
    assert adopt(frame, context, result, fertility_rng) is returned
    assert calls == ["marital", "fertility"]
    assert marital_rng.random() == np.random.default_rng(7).random()
    assert fertility_rng.random() == np.random.default_rng(8).random()
    assert tuple(ledger.events) == before
    assert_frame_equal(frame, original, check_exact=True)


def test_harness_rebinds_both_slots_even_with_hazard_off():
    frame = _roster({1: 2, 2: 1})
    stale = EventLedger()
    stale.record(frame, year=START + 1, kind=MOVE)
    modules = replace(
        _modules(frame, {}),
        marital_core=ExitAwareMaritalStep(_bare(frame), stale),
    )
    result = run_gate(frame, modules, GateRunRequest(START + 1))
    assert modules.marital_core.ledger is stale
    assert not result.events
    assert_frame_equal(
        result.projection.slices[-1], frame.assign(year=START + 1)
    )
    assert result.projection.traces[0].authoritative_marital_state.sim_years[
        LINK
    ].tolist() == [2, 1]


@pytest.mark.parametrize("column", [STATUS, LINK])
def test_missing_marital_column_refuses_by_name_even_without_match(column):
    frame = _couples().drop(columns=column)
    with pytest.raises(EmigrationMaritalIncompatibility, match=column):
        _run(frame, {10: (START + 1, MOVE)})


@settings(max_examples=4, deadline=None, derandomize=True)
@given(probability=st.floats(0, 1))
@example(probability=0.0)
@example(probability=1.0)
def test_non_null_hazard_requires_explicit_adapter(probability):
    frame = _couples()
    modules = _modules(frame, {})

    def project(core):
        return run_gate(
            frame,
            replace(modules, marital_core=core, fertility=_unchanged),
            GateRunRequest(START + 1),
            emigration_hazard=lambda f, c: np.full(len(f), probability),
        )

    for core in (
        widowhood_marital_step,
        _bare(frame),
        lambda f, c, r: no_marital_transitions(f, c, r),
        partial(modules.marital_core),
    ):
        with pytest.raises(
            EmigrationMaritalIncompatibility,
            match="no_marital_transitions or ExitAwareMaritalStep",
        ):
            project(core)
    assert project(no_marital_transitions).horizon == START + 1


def test_unbound_step_refuses_in_either_slot():
    step = ExitAwareMaritalStep(no_marital_transitions)
    frame = _couples()
    context = PeriodContext(1, START, 0, {})
    rng = np.random.default_rng(0)
    with pytest.raises(UnboundMaritalStep, match="MARITAL_STEP_UNBOUND"):
        step(frame, context, rng)
    with pytest.raises(UnboundMaritalStep):
        step.adopting(_unchanged)(frame, context, None, rng)
    with pytest.raises(UnboundMaritalStep):
        step.bind(None)


def test_refuse_bad_bindings_and_noncallables():
    step = ExitAwareMaritalStep(no_marital_transitions)
    with pytest.raises(InvalidRelationalInput, match="marital step"):
        ExitAwareMaritalStep(None)
    with pytest.raises(InvalidRelationalInput, match="fertility step"):
        step.adopting(None)
    with pytest.raises(InvalidRelationalInput, match="EventLedger"):
        step.bind([])
    with pytest.raises(InvalidRelationalInput, match="year"):
        step.bind(EventLedger())(_couples(), PeriodContext(1, [], 0, {}), None)
