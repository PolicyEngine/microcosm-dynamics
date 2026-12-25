"""Check OP4's relational updates on invented rosters and exit events."""

from __future__ import annotations

from dataclasses import replace
from functools import partial
from unittest.mock import Mock, patch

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
from populace_dynamics.engine.entrant_schedule import (
    _OWNED_COLUMNS,
    ENTRY_KIND_IMMIGRANT,
    EntrantSchedule,
    build_entrant_schedule,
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
from populace_dynamics.engine.steps import materialize_maternal_births
from populace_dynamics.open_population.conventions import (
    SPOUSE_ABROAD_COLUMN as ABROAD,
)
from populace_dynamics.open_population.conventions import (
    SPOUSE_ABROAD_YEAR_COLUMN as SINCE,
)
from populace_dynamics.open_population.errors import (
    EmigrationMaritalIncompatibility,
    IdOrStreamCollision,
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
    exact_links,
)
from populace_dynamics.open_population.schedule import (
    prepare_scheduled_entries,
)

START = 2030
BIG = 2**53 + 1
LINK = "spouse_person_id"
LATE = "late_spouse_person_id"
WIDOWED = "widowhood_year"
LINK_FIELDS = (LINK, LATE, WIDOWED, ABROAD, SINCE)
LINK_DTYPES = ("Int64", "int64", "UInt64", "uint64", "object", "float64")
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
@example(links=[0, None, 20], emigrants={0}, year=START)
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


@pytest.mark.parametrize("dtype", ["Int64", "UInt64"])
def test_an_all_missing_link_column_matches_nobody(dtype):
    frame = _roster({1: None, 2: None})
    frame[LINK] = pd.array([None, None], dtype=dtype)
    out = apply_spouse_abroad(frame, emigrant_ids={1}, year=START)
    assert_frame_equal(out, frame, check_exact=True)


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
        reserved_real_ids=(),
    )


def _couples():
    return _roster(
        {1: 2, 2: 1, 3: 4, 4: 3, 5: 6, 6: 5, 7: 8, 8: 7, 9: 99, 10: None}
    )


def _check_history(frame, exits, stored=None):
    """Derive expected state from opening links and exit dates independently.

    Run the same roster in other storage if the caller supplies one.
    """
    result = _run(frame if stored is None else stored, exits)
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


def _sparse(values, dtype, fill=np.nan):
    cells = [fill if pd.isna(value) else value for value in values]
    return pd.Series(
        np.array(cells, dtype=object), dtype=pd.SparseDtype(dtype, fill)
    )


@pytest.mark.parametrize("dtype", ["int64", "uint64"])
@pytest.mark.parametrize("causes", [(DEATH, MOVE), (MOVE, DEATH)])
def test_sparse_links_keep_adjacent_large_spouses_apart(dtype, causes):
    frame = _roster({1: BIG, 2: BIG - 1, 3: None, BIG - 1: 2, BIG: 1})
    stored = frame.assign(spouse_person_id=_sparse(frame[LINK], dtype))
    assert _integer(stored.at[0, LINK]) == BIG
    exits = {
        BIG - 1: (START + 1, causes[0]),
        BIG: (START + 1, causes[1]),
    }
    _check_history(frame, exits, stored)
    moved = apply_spouse_abroad(stored, emigrant_ids=[BIG], year=START)
    assert moved[ABROAD].dropna().tolist() == [BIG]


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
        reserved_real_ids=(),
        marital_step_handles_arrivals=True,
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


def _integer(value):
    """Compare large IDs as Python integers, never through a float."""
    assert isinstance(value, (int, np.integer)) and not isinstance(value, bool)
    return int(value)


@settings(max_examples=12, deadline=None, derandomize=True)
@given(dtype=st.sampled_from(LINK_DTYPES), value=st.integers(0, 2**63 - 1))
@example(dtype="uint64", value=BIG)
@example(dtype="object", value=2**63 - 1)
@example(dtype="float64", value=0)
def test_exact_links_checks_a_private_copy_without_adding_fields(dtype, value):
    cell = np.nan if dtype == "float64" else value
    for field in LINK_FIELDS:
        frame = pd.DataFrame({field: pd.Series([cell], dtype=dtype)})
        before = frame.copy()
        out = exact_links(frame)
        assert out is not frame
        assert_frame_equal(frame, before, check_exact=True)
        expected = before if dtype == "object" else before.astype("Int64")
        assert_frame_equal(out, expected, check_exact=True)


@settings(max_examples=12, deadline=None, derandomize=True)
@given(
    dtype=st.sampled_from(["int64", "uint64"]),
    value=st.integers(2**53, 2**63 - 1),
)
@example(dtype="int64", value=BIG)
@example(dtype="uint64", value=BIG)
def test_exact_links_keeps_sparse_histories_exact(dtype, value):
    for field in LINK_FIELDS:
        frame = pd.DataFrame({field: _sparse([value, None, 0], dtype)})
        before = frame.copy()
        out = exact_links(frame)[field]
        assert_frame_equal(frame, before, check_exact=True)
        assert out.dtype == pd.Int64Dtype()
        assert [None if pd.isna(v) else _integer(v) for v in out] == [
            value,
            None,
            0,
        ]


def test_a_float_fill_in_a_sparse_link_is_refused():
    # pandas calls this dtype an integer, yet the filled cell is a float.
    frame = _roster({1: 2, 2: 1})
    frame[LINK] = _sparse([2, 1.0], "int64", 1.0)
    assert isinstance(frame.at[1, LINK], float)
    _refused_before_projection(
        frame,
        ExitAwareMaritalStep(_bare(frame)),
        None,
        InvalidRelationalInput,
        LINK,
    )


def test_exact_links_requires_a_frame_with_unique_string_columns():
    for malformed in (
        None,
        pd.DataFrame(columns=[1]),
        pd.DataFrame(columns=[LINK, LINK]),
    ):
        with pytest.raises(InvalidRelationalInput, match="unique columns"):
            exact_links(malformed)


@pytest.mark.parametrize("dtype", ["int64", "uint64"])
@pytest.mark.parametrize("entrance", ["opening", "frames", "builder", "built"])
def test_sparse_links_stay_exact_when_rows_need_sorting(entrance, dtype):
    """Pandas can turn a sparse column into floats as it reorders rows."""
    low = BIG - 1
    people = _roster(
        {low: low + 2, BIG: BIG + 2, low + 2: low, BIG + 2: BIG, BIG + 3: None}
    )
    plain = people.iloc[::-1].reset_index(drop=True).assign(year=START + 1)
    stored = plain.assign(spouse_person_id=_sparse(plain[LINK], dtype))
    original = stored.copy()
    # Frames without a record let nobody leave in the year of arrival.
    exits = {low: (START + 2, DEATH), BIG: (START + 3, MOVE)}
    single = _roster({low - 1: None})

    def project(frame):
        if entrance == "opening":
            return _run(frame.assign(year=START), exits)
        frames = {START + 2: frame}

        def build(allocator):
            assert set(allocator.allocate(5)) == set(frame["person_id"])
            if entrance == "builder":
                return frames
            return EntrantSchedule(frames, {}, {})

        return run_gate(
            single,
            _modules(pd.concat([single, frame[["person_id"]]]), exits),
            GateRunRequest(START + 3),
            emigration_hazard=_hazard(exits),
            **(
                {"scheduled_entries": frames}
                if entrance == "frames"
                else {"schedule_builder": build}
            ),
            marital_step_handles_arrivals=True,
            reserved_real_ids=(),
        )

    expected, actual = project(plain), project(stored)
    assert actual.events == expected.events
    for left, right in zip(
        actual.projection.slices, expected.projection.slices, strict=True
    ):
        assert _link_values(left) == _link_values(right)
    held = actual.projection.slices[-1].set_index("person_id")
    assert _integer(held.at[low + 2, LATE]) == low
    assert _integer(held.at[BIG + 2, ABROAD]) == BIG
    assert_frame_equal(stored, original, check_exact=True)


@pytest.mark.parametrize("entries", [[], {START + 1: "not a frame"}])
def test_malformed_schedules_keep_their_own_refusals(entries):
    frame = _roster({1: 2, 2: 1})
    for given_as in (
        {"scheduled_entries": entries},
        {"schedule_builder": lambda allocator: entries},
    ):
        with pytest.raises(TypeError, match="scheduled entries must be"):
            run_gate(
                frame,
                _modules(frame, {}),
                GateRunRequest(START + 1),
                **given_as,
                reserved_real_ids=(),
                marital_step_handles_arrivals=True,
            )
    with pytest.raises(TypeError, match="scheduled entries must be"):
        run_gate(
            frame,
            _modules(frame, {}),
            GateRunRequest(START + 1),
            scheduled_entries=EntrantSchedule({}, {}, {}),
            reserved_real_ids=(),
            marital_step_handles_arrivals=True,
        )


def test_cohort_frames_get_the_link_check_first():
    """A frame with two person_id columns stops at the link check."""
    frame = _roster({1: 2, 2: 1})
    cohort = _roster({13: None})
    twice = pd.concat([cohort, cohort[["person_id"]]], axis=1)
    modules = _modules(frame, {})
    for core, refusal in (
        (modules.marital_core.inner, IdOrStreamCollision),
        (modules.marital_core, InvalidRelationalInput),
    ):
        for given_as in (
            {"scheduled_entries": {START + 1: twice}},
            {"schedule_builder": lambda allocator: {START + 1: twice}},
        ):
            with pytest.raises(refusal):
                run_gate(
                    frame,
                    replace(modules, marital_core=core),
                    GateRunRequest(START + 1),
                    **given_as,
                    reserved_real_ids=(),
                    marital_step_handles_arrivals=True,
                )


def _neighbors(live=BIG):
    return _roster({1: live, 2: live - 1, 5: 6, 6: 5, live - 1: 2, live: 1})


def _one_widow(stock, year, live=BIG):
    held = stock.set_index("person_id")
    assert held.index[held[STATUS] == "widowed"].tolist() == [2]
    assert _integer(held.at[2, LATE]) == live - 1
    assert _integer(held.at[2, WIDOWED]) == year
    assert pd.isna(held.at[2, LINK])
    assert held.at[1, STATUS] == "married"
    assert _integer(held.at[1, LINK]) == live
    assert pd.isna(held.at[1, LATE])


@settings(max_examples=4, deadline=None, derandomize=True)
@given(block=st.integers(0, 2**20))
@example(block=0)
@example(block=1)
def test_unsigned_couple_after_a_move_cannot_widow_a_second_partner(block):
    # Both neighbors round to the lower ID if a join promotes them to float.
    live = BIG + 4 * block
    frame = _neighbors(live).astype({LINK: "UInt64"})
    pair = _roster({13: 14, 14: 13}).astype({LINK: "UInt64"})
    exits = {6: (START + 1, MOVE), live - 1: (START + 2, DEATH)}
    result = run_gate(
        frame,
        _modules(pd.concat([frame, pair]), exits),
        GateRunRequest(START + 3),
        scheduled_entries={START + 2: pair.assign(year=START + 1)},
        emigration_hazard=_hazard(exits),
        reserved_real_ids=(),
        marital_step_handles_arrivals=True,
    )
    for trace, stock in zip(
        result.projection.traces[1:], result.projection.slices[2:], strict=True
    ):
        _one_widow(
            trace.authoritative_marital_state.sim_years, START + 2, live
        )
        _one_widow(stock, START + 2, live)
        held = stock.set_index("person_id")
        assert _integer(held.at[5, ABROAD]) == 6
        assert _integer(held.at[13, LINK]) == 14
        assert _integer(held.at[14, LINK]) == 13


@pytest.mark.parametrize("dtype", ["UInt64", "float64", "object"])
def test_entrant_placeholders_preserve_both_histories(dtype):
    frame = _roster({1: BIG, BIG: 1, 2: BIG + 2, BIG + 2: 2})
    exits = {BIG: (START + 1, MOVE), BIG + 2: (START + 1, DEATH)}
    entrant = _roster({13: None}).assign(year=START + 1)
    for field in (ABROAD, SINCE, LATE, WIDOWED):
        entrant[field] = pd.Series([np.nan], dtype=dtype)
    result = run_gate(
        frame,
        _modules(frame, exits),
        GateRunRequest(START + 3),
        scheduled_entries={START + 2: entrant},
        emigration_hazard=_hazard(exits),
        reserved_real_ids=(),
        marital_step_handles_arrivals=True,
    )
    for stock in result.projection.slices[1:]:
        held = stock.set_index("person_id")
        assert _integer(held.at[1, ABROAD]) == BIG
        assert _integer(held.at[1, SINCE]) == START + 1
        assert _integer(held.at[2, LATE]) == BIG + 2
        assert _integer(held.at[2, WIDOWED]) == START + 1


def test_plain_integer_links_survive_entrants_without_links():
    frame = _neighbors().astype({LINK: "int64"})
    entrant = _roster({13: None}).drop(columns=LINK)
    result = run_gate(
        frame,
        _modules(frame, {BIG - 1: (START + 1, DEATH)}),
        GateRunRequest(START + 1),
        scheduled_entries={START + 1: entrant},
        reserved_real_ids=(),
        marital_step_handles_arrivals=True,
    )
    _one_widow(result.projection.slices[-1], START + 1)


@pytest.mark.parametrize("cause", [DEATH, MOVE, None])
def test_missing_float_entrant_link_preserves_the_live_spouse(cause):
    frame = _neighbors()
    entrant = _roster({13: None}).assign(spouse_person_id=np.nan)
    exits = {} if cause is None else {BIG - 1: (START + 1, cause)}
    result = run_gate(
        frame,
        _modules(frame, exits),
        GateRunRequest(START + 1),
        scheduled_entries={START + 1: entrant},
        emigration_hazard=_hazard(exits),
        reserved_real_ids=(),
        marital_step_handles_arrivals=True,
    )
    stock = result.projection.slices[-1]
    held = stock.set_index("person_id")
    assert _integer(held.at[1, LINK]) == BIG
    if cause == DEATH:
        _one_widow(stock, START + 1)
    elif cause == MOVE:
        assert _integer(held.at[2, ABROAD]) == BIG - 1
        assert held.at[2, STATUS] == "married"
    else:
        assert _integer(held.at[2, LINK]) == BIG - 1


def _typed_pair(person, partner, dtype):
    links = {person: partner, partner: person}
    if dtype == "float64":
        links = {person: None, partner: None}
    pair = _roster(links)
    pair[LINK] = pair[LINK].astype(dtype)
    # Plain integers can carry the full links but need nullable history.
    nullable = {"int64": "Int64", "uint64": "UInt64"}.get(dtype, dtype)
    for name in (LATE, WIDOWED, ABROAD, SINCE):
        pair[name] = pd.Series([np.nan, np.nan], dtype=nullable)
    return pair


def _link_values(stock):
    return {
        name: [None if pd.isna(v) else _integer(v) for v in stock[name]]
        for name in ("person_id", "year", *LINK_FIELDS)
        if name in stock
    }


@settings(max_examples=36, deadline=None, derandomize=True)
@given(
    opening=st.sampled_from(LINK_DTYPES), arriving=st.sampled_from(LINK_DTYPES)
)
@example(opening="uint64", arriving="Int64")
@example(opening="int64", arriving="object")
@example(opening="UInt64", arriving="float64")
@example(opening="float64", arriving="uint64")
def test_join_dtypes_match_nullable_integer_history(opening, arriving):
    frame = _typed_pair(1, BIG, opening)
    entrant = _typed_pair(2, BIG + 2, arriving).assign(year=START + 1)
    schedule = {START + 2: entrant}
    original, cohort = frame.copy(), entrant.copy()
    exits = {BIG: (START + 1, MOVE), BIG + 2: (START + 2, DEATH)}
    people = pd.concat([frame[["person_id"]], entrant[["person_id"]]])
    modules = _modules(people, exits)

    def project(initial, entries):
        return run_gate(
            initial,
            modules,
            GateRunRequest(START + 2),
            scheduled_entries=entries,
            emigration_hazard=_hazard(exits),
            reserved_real_ids=(),
            marital_step_handles_arrivals=True,
        )

    types = dict.fromkeys(LINK_FIELDS, "Int64")
    expected = project(frame.astype(types), {START + 2: entrant.astype(types)})
    actual = project(frame, schedule)
    assert actual.events == expected.events
    for left, right in zip(
        actual.projection.slices, expected.projection.slices, strict=True
    ):
        assert _link_values(left) == _link_values(right)
    assert_frame_equal(frame, original, check_exact=True)
    assert list(schedule) == [START + 2]
    assert schedule[START + 2] is entrant
    assert_frame_equal(entrant, cohort, check_exact=True)


def _birth(frame, context, marital, rng):
    current = adopt_marital_state(frame, context, marital, rng)
    if context.year != START + 1:
        return current
    births = pd.DataFrame({"parent_person_id": [1], "birth_year": [START + 1]})
    return materialize_maternal_births(current, births, context, rng)


def test_materialized_birth_keeps_every_live_link_exact():
    frame = _neighbors().assign(age=30, sex="female")
    exits = {BIG - 1: (START + 2, DEATH)}
    result = run_gate(
        frame,
        replace(_modules(frame, exits), fertility=_birth),
        GateRunRequest(START + 2),
        reserved_real_ids=(),
    )
    after_birth = result.projection.slices[1].set_index("person_id")
    assert pd.isna(after_birth.at[BIG + 1, LINK])
    for pid, link in frame.set_index("person_id")[LINK].items():
        assert _integer(after_birth.at[pid, LINK]) == _integer(link)
    _one_widow(result.projection.slices[-1], START + 2)


@pytest.mark.parametrize("periods", [1, 2])
@pytest.mark.parametrize("dtype", ["UInt64", "float64"])
def test_rounded_newborn_join_stops_in_the_birth_year(dtype, periods):
    frame = _neighbors().assign(age=30, sex="female")
    seen = []

    def join(current, context, marital, rng):
        seen.append(context.year)
        out = _birth(current, context, marital, rng)
        newborn = ~out["person_id"].isin(current["person_id"])
        adults = out.loc[~newborn].astype({LINK: "Int64"})
        child = out.loc[newborn].astype({LINK: dtype})
        return pd.concat([adults, child], ignore_index=True)

    modules = replace(_modules(frame, {}), fertility=join)
    with pytest.raises(InvalidRelationalInput, match=LINK):
        run_gate(
            frame,
            modules,
            GateRunRequest(START + periods),
            reserved_real_ids=(),
        )
    assert seen == [START + 1]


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


@settings(max_examples=4, deadline=None, derandomize=True)
@given(dtype=st.sampled_from(["object", "Int64"]), draw=st.integers(0, 50))
@example(dtype="Int64", draw=1)
@example(dtype="object", draw=2)
def test_off_and_zero_match_closed_with_both_sealed_builders(dtype, draw):
    frame = _neighbors().assign(age=30, sex="female")
    frame[ABROAD] = frame[SINCE] = pd.NA
    frame = frame.astype(dict.fromkeys(LINK_FIELDS, dtype))
    # Fill the builder's donor metadata with invented codes. See
    # engine/entrant_schedule.py:99–117,315–320 for the output names.
    codes = {
        name.removeprefix("donor_"): [11]
        for name in _OWNED_COLUMNS
        if name.startswith("donor_")
    }
    donor = pd.DataFrame(codes).assign(
        weight=1.0, entry_age=22, is_female=False, foreign_born=True
    )

    def schedule(allocator):
        return build_entrant_schedule(
            donor,
            {START + 2: 0.001},
            allocator=allocator,
            roster_columns=frame.columns,
        )

    modules = replace(
        _modules(frame, {BIG - 1: (START + 2, DEATH)}), fertility=_birth
    )
    request = GateRunRequest(START + 2, draw_index=draw)
    closed = run_gate(
        frame,
        replace(modules, marital_core=_bare(frame)),
        request,
        schedule_builder=schedule,
        reserved_real_ids=(),
        marital_step_handles_arrivals=True,
    )
    assert [event.kind for event in closed.events] == [
        PopulationEventKind.BIRTH,
        PopulationEventKind.SCHEDULED_ENTRY,
        DEATH,
    ]
    for hazard in (None, _hazard({})):
        wrapped = run_gate(
            frame,
            modules,
            request,
            schedule_builder=schedule,
            emigration_hazard=hazard,
            reserved_real_ids=(),
            marital_step_handles_arrivals=True,
        )
        _assert_same(closed, wrapped)
        _one_widow(wrapped.projection.slices[-1], START + 2)


@pytest.mark.parametrize("step", ["noop", "bare", "subclass"])
def test_other_marital_steps_keep_the_sealed_loops_dtypes(step):
    frame = _neighbors().astype({LINK: "uint64"})
    pair = _roster({13: 14, 14: 13}).astype({LINK: "UInt64"})
    entries = {START + 1: pair}
    noop = step == "noop"
    core = no_marital_transitions if noop else _bare(frame)
    if step == "subclass":
        core = _Passthrough(core)
    modules = replace(
        _modules(frame, {}),
        marital_core=core,
        fertility=_unchanged if noop else adopt_marital_state,
    )
    sealed = ProjectionEngine(modules).project(
        frame,
        end_year=START + 1,
        draw_index=0,
        metadata=prepare_scheduled_entries(
            frame, frames=entries, reserved_real_ids=()
        ),
    )
    result = run_gate(
        frame,
        modules,
        GateRunRequest(START + 1),
        scheduled_entries=entries,
        emigration_hazard=_hazard({}) if noop else None,
        reserved_real_ids=(),
        marital_step_handles_arrivals=True,
    )
    for actual, expected in zip(
        result.projection.slices, sealed.slices, strict=True
    ):
        assert_frame_equal(actual, expected, check_exact=True)


@settings(max_examples=6, deadline=None, derandomize=True)
@given(deaths=st.sets(st.integers(1, 10)), draw=st.integers(0, 50))
@example(deaths={2, 3, 4}, draw=0)
def test_off_and_zero_match_bare_closed_run(deaths, draw):
    frame = _couples()
    plan = {p: (START + 1, DEATH) for p in deaths}
    modules = _modules(frame, plan)
    request = GateRunRequest(START + 2, draw_index=draw)
    closed = run_gate(
        frame,
        replace(modules, marital_core=_bare(frame)),
        request,
        reserved_real_ids=(),
    )
    for hazard in (None, _hazard({})):
        opened = run_gate(
            frame,
            modules,
            request,
            emigration_hazard=hazard,
            reserved_real_ids=(),
        )
        _assert_same(closed, opened)
        for stock in opened.projection.slices:
            assert ABROAD not in stock and SINCE not in stock


@settings(max_examples=6, deadline=None, derandomize=True)
@given(
    order=st.permutations(range(10)),
    draw=st.integers(0, 100),
    sparse=st.booleans(),
)
@example(order=list(reversed(range(10))), draw=11, sparse=False)
@example(order=list(reversed(range(10))), draw=11, sparse=True)
def test_same_draw_replays_after_permutation(order, draw, sparse):
    frame = _couples()
    modules = _modules(frame, {2: (START + 1, DEATH)})

    def project(initial):
        return run_gate(
            initial,
            modules,
            GateRunRequest(START + 2, draw_index=draw),
            emigration_hazard=lambda f, c: np.full(len(f), 0.4),
            reserved_real_ids=(),
        )

    first = project(frame)
    _assert_same(first, project(frame))
    moved = frame.iloc[list(order)].reset_index(drop=True)
    if sparse:
        moved[LINK] = _sparse(moved[LINK], "int64")
    _assert_same(first, project(moved))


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
        reserved_real_ids=(),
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
    assert_frame_equal(
        adopt(frame, context, result, fertility_rng),
        returned,
        check_exact=True,
    )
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
    result = run_gate(
        frame, modules, GateRunRequest(START + 1), reserved_real_ids=()
    )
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
            reserved_real_ids=(),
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


def _refused_before_projection(
    frame, core, hazard, error, match, entries=None
):
    first = Mock(side_effect=AssertionError("mortality ran"))
    modules = replace(_modules(frame, {}), mortality=first, marital_core=core)
    with patch.object(ProjectionRNGRegistry, "generator") as draw:
        with pytest.raises(error, match=match):
            run_gate(
                frame,
                modules,
                GateRunRequest(START + 2),
                scheduled_entries=entries,
                emigration_hazard=hazard,
                reserved_real_ids=(),
                marital_step_handles_arrivals=True,
            )
        draw.assert_not_called()
    first.assert_not_called()


@pytest.mark.parametrize("field", LINK_FIELDS)
@pytest.mark.parametrize("entrant", [False, True])
@pytest.mark.parametrize(
    "dtype,value",
    [
        ("object", 1.0),
        ("object", True),
        ("object", "1"),
        ("object", 2**63),
        ("object", -(2**63) - 1),
        ("float64", 1.0),
        ("UInt64", 2**63),
    ],
)
def test_bad_link_fields_stop_before_any_slot_or_draw(
    field, entrant, dtype, value
):
    frame = _roster({1: 2, 2: 1})
    later = _roster({5: 6, 6: 5}).assign(year=START + 1)
    target = later if entrant else frame
    target[field] = pd.Series([None, value], dtype=dtype)
    schedule = {START + 1: _roster({3: 4, 4: 3}), START + 2: later}
    _refused_before_projection(
        frame,
        ExitAwareMaritalStep(_bare(frame)),
        _hazard({}) if entrant else None,
        InvalidRelationalInput,
        field,
        schedule,
    )


@settings(max_examples=6, deadline=None, derandomize=True)
@given(field=st.sampled_from(LINK_FIELDS), value=st.floats(allow_nan=False))
@example(field=LINK, value=2.0)
def test_check_the_initialized_roster_even_without_a_hazard(field, value):
    frame = _roster({1: 2, 2: 1})

    def initialize(current):
        current[field] = [np.nan, value]
        return current

    modules = replace(_modules(frame, {}), initialize=initialize)
    with patch.object(ProjectionRNGRegistry, "generator") as draw:
        with pytest.raises(InvalidRelationalInput, match=field):
            run_gate(
                frame, modules, GateRunRequest(START + 1), reserved_real_ids=()
            )
        draw.assert_not_called()


class _Inherited(ExitAwareMaritalStep):
    pass


class _Passthrough(ExitAwareMaritalStep):
    def __call__(self, frame, context, rng):
        return self.inner(frame, context, rng)


@settings(max_examples=3, deadline=None, derandomize=True)
@given(probability=st.floats(0, 1))
@example(probability=0.0)
@example(probability=1.0)
def test_subclasses_refused_before_any_slot_or_draw(probability):
    frame = _roster({1: 2, 2: 1})
    for subclass in (_Inherited, _Passthrough):
        _refused_before_projection(
            frame,
            subclass(_bare(frame)),
            lambda f, c: np.full(len(f), probability),
            EmigrationMaritalIncompatibility,
            "ExitAwareMaritalStep itself",
        )


def test_harness_binds_every_step_that_has_bind():
    frame = _roster({1: 2, 2: 1})
    modules = replace(
        _modules(frame, {}), marital_core=_Inherited(_bare(frame))
    )
    run_gate(frame, modules, GateRunRequest(START + 1), reserved_real_ids=())

    class Empty(ExitAwareMaritalStep):
        def bind(self, ledger):
            return None

    with pytest.raises(UnboundMaritalStep):
        run_gate(
            frame,
            replace(modules, marital_core=Empty(_bare(frame))),
            GateRunRequest(START + 1),
            reserved_real_ids=(),
        )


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
