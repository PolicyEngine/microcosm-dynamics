"""Hand cases of a second reader. INVENTED people and chances only."""
import copy
import pickle
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from populace_dynamics import aligned_run
from populace_dynamics.baselines.base import last_birthday_chance
from populace_dynamics.engine.accounting import PopulationEventKind as K
from populace_dynamics.income_resources.ssi.records import ProgramAmounts
from populace_dynamics.income_resources.ssi.year_overrides import YearOverrides
from populace_dynamics.open_population.errors import OpenPopulationError
from populace_dynamics.open_population.events import FlowEvent
from populace_dynamics.open_population.exit_law import ExitCategoryInvalid
from populace_dynamics.open_population.live_fertility import (
    FertilityInputInvalid,
    LaterGenerationUndefined,
    ParitySeedMissing,
)
from tests import test_aligned_run as run
from tests.open_population import test_live_fertility as live
from tests.open_population.recorded import recorded
from tests.test_aligned_run import _invented_horizons  # noqa: F401

M = live.FERTILITY_MARKER
P = live.PARITY_COLUMN


# --- amounts of a year -----------------------------------------------------
def test_amounts():
    a = YearOverrides(2028, {"x": 1.0})
    for b in (copy.copy(a), copy.deepcopy(a), pickle.loads(pickle.dumps(a)), YearOverrides(2028, a), YearOverrides(2028, {"x": 1})):
        assert a == b and not a != b
    for b in (YearOverrides(2029, {"x": 1.0}), YearOverrides(2028, {"x": 2}), YearOverrides(2028, {}), {"x": 1.0}, None, 2028, ProgramAmounts()):
        assert a != b and b != a
    assert ProgramAmounts() == ProgramAmounts() != YearOverrides(2028, {})
    given = {"x": 1.0}
    c = YearOverrides(2028, given)
    given["x"] = 5
    assert c["x"] == 1.0
    for year in (True, 2028.0, np.int64(2028), "2028", None):
        with pytest.raises(Exception) as e:
            YearOverrides(year, a)
        print("year", repr(year), type(e.value).__name__, getattr(e.value, "condition", ""))


# --- one answer on categories ----------------------------------------------
@pytest.mark.parametrize("kind", [
    lambda s: s.to_numpy(), lambda s: pd.Categorical(s), lambda s: s.astype("category"),
    lambda s: s.astype("string"), lambda s: tuple(s), lambda s: pd.Index(s), lambda s: [np.str_(v) for v in s],
])
def test_kinds_of_answers(kind):
    pair = run._law_pair(provider=lambda: lambda rows, context: kind(rows["group"]))
    checked = pair.fidelity["emigration", 2026].set_index("stratum")
    assert checked["total"].to_dict() == {"A": 1.0, "B": 2.0}


@pytest.mark.parametrize("bad", [None, np.nan, pd.NA, True, 1, "", b"A"])
def test_broken_labels(bad):
    with pytest.raises(ExitCategoryInvalid):
        run._law_pair(provider=lambda: lambda rows, context: [bad, *rows["group"].tolist()[1:]])


def test_a_list_changed_afterwards_and_rows_changed_by_the_rule():
    kept = []

    def provider():
        def label(rows, context):
            out = rows["group"].tolist()
            for old in kept:
                old.reverse()
            kept.append(out)
            rows["group"] = "C"
            return out
        return label
    pair = run._law_pair(provider=provider)
    checked = pair.fidelity["emigration", 2026].set_index("stratum")
    assert checked["total"].to_dict() == {"A": 1.0, "B": 2.0}


# --- state at arrival --------------------------------------------------------
def test_three_arrivals_in_one_year():
    """1 dies in 2026. His wife 3 arrives and dies in 2027: widowed, 2.5.

    4 and 5 arrive together; 4 dies and 5 leaves in 2027. Nobody has told 5
    by then, so both count as married: 1.0 and 0.5. Resident 2 is single.
    """
    from populace_dynamics.open_population.live_fertility import adopt_marital_state
    from populace_dynamics.open_population.relational import ExitAwareMaritalStep, RecordedDeathMaritalStep

    na = pd.NA
    everybody = run._roster(
        [1.5, 2.0, 2.5, 1.0, 0.5], sex=["male", "male", "female", "male", "female"],
        marital_status=["married", "single", "married", "married", "married"],
        spouse_person_id=pd.array([3, na, 1, 5, 4], dtype="Int64"),
        widowhood_year=pd.array([na] * 5, dtype="Int64"),
        late_spouse_person_id=pd.array([na] * 5, dtype="Int64"), widowed_in_projection=False,
    )
    late = everybody.iloc[[4, 2, 3]].assign(year=2026)
    chance = {3: 0.0, 4: 0.0, 5: 1.0}

    def mortality(frame, context, rng):
        gone = [1] if context.year == 2026 else [3, 4]
        return frame.loc[~frame["person_id"].isin(gone)].copy()

    def inputs():
        return run._inputs(
            everybody.iloc[[1, 0]],
            run._modules(mortality=mortality, marital_core=ExitAwareMaritalStep(RecordedDeathMaritalStep()), fertility=adopt_marital_state),
            emigration_hazard=run.Hazard({5: 1.0}), schedule_builder=recorded({2027: late}, chance), families="recorded" if False else "none",
        )
    by = lambda rows, year: rows["marital_status"]  # noqa: E731
    states = ("married", "widowed", "single")
    pair = run._aligned(inputs, 2028, ("emigration", 2027, "married", 0.5), rules=run._rules(deaths=by, emigration=by), grid=run._grid(2028, deaths=states, emigration=states))
    for table in (pair.unaligned_table, pair.aligned_table):
        got = {(m, s): run._cell(table, m, 2027, s) for m in ("deaths", "emigration") for s in states}
        print(got)
        assert got == {("deaths", "married"): 1.0, ("deaths", "widowed"): 2.5, ("deaths", "single"): 0.0, ("emigration", "married"): 0.5, ("emigration", "widowed"): 0.0, ("emigration", "single"): 0.0}
        assert run._cell(table, "deaths", 2026, "married") == 1.5
    assert set(pair.aligned.arrivals_at_exit) == {(2027, K.DEATH), (2027, K.EMIGRATION)}


# --- births ------------------------------------------------------------------
def _girls(ids, born, marked, children, **more):
    frame = live._roster(ids)
    frame["birth_year"] = pd.array(born, dtype="Int64")
    frame["age"] = [live.START + 1 - b if not pd.isna(b) else 28 for b in born]
    frame[M] = marked
    frame[P] = pd.array(children, dtype="Int64")
    frame["entry_kind"] = "maternal_birth"
    return frame.assign(**more)


@pytest.mark.parametrize("kind", [bool, "boolean", object])
def test_only_the_girl_of_15_loses_her_marker(kind):
    y = live.START + 1
    frame = _girls((9, 3, 5, 7), [y - 14, y - 15, y - 50, y - 15], [True] * 4, [0, 0, 2, 0])
    frame[M] = frame[M].astype(kind)
    frame.index = [0, 0, 1, 1]
    before = frame.copy(deep=True)
    for _ in range(2):
        updated, births = live._once(frame, table=live._table(decades=(2010,)))
        assert updated[M].tolist() == [True, False, True, False]
        assert births["parent_person_id"].tolist() == [3, 7]
        assert updated[P].tolist() == [0, 1, 2, 1]
        pd.testing.assert_frame_equal(frame, before)


@pytest.mark.parametrize("how", ["Int64", "float64", object])
def test_missing_birth_years_of_each_kind(how):
    frame = live._roster((17, 4)).assign(age=[28, 28])
    frame[M] = [True, False]
    missing = {"Int64": pd.NA, "float64": np.nan, object: None}[how]
    frame["birth_year"] = pd.Series([missing, 2001], dtype=how)
    with pytest.raises(LaterGenerationUndefined, match=str(live.START + 1 - 28)):
        live._once(frame)
    frame["age"] = pd.array([50, 28], dtype="Int64")
    assert live._once(frame)[1]["parent_person_id"].tolist() == [4]
    frame["age"] = pd.Series([pd.NaT, 28], dtype=object)
    with pytest.raises(FertilityInputInvalid, match="woman 17"):
        live._once(frame)
    frame["age"] = pd.Series([np.True_, 28], dtype=object)
    with pytest.raises(FertilityInputInvalid, match="woman 17"):
        live._once(frame)


def _log(frame, table, times=1, who=None):
    log = {}
    y = live.START + 1
    step = replace(live._step(table), entry_year_log=log)
    events = [FlowEvent(int(p), y, K.EMIGRATION, float(w)) for p, w in zip(frame["person_id"], frame["weight"])]
    for _ in range(times):
        step.log_leavers(iter([frame, frame.iloc[:0]]), iter(events))
    return log[y]


def _three(marked):
    y = live.START + 1
    frame = _girls((3, 9, 5), [y - 28, y - 30, y - 30], [marked, False, False], [0, 0, 2])
    frame["age"] -= 1
    frame["weight"] = [2.5, 1.0, 4.0]
    table = {c: 0.25 if c[1] == 2 else 0.5 for c in live._table()}
    return frame, table


def test_the_log_by_hand():
    """Half of 0.5*2.5 + 0.5*1 + 0.25*4 = 2.75 is 1.375."""
    frame, table = _three(False)
    for order in ([0, 1, 2], [2, 1, 0], [1, 0, 2]):
        entry = _log(frame.iloc[order], table, times=2)
        assert entry == {"left_women": 7.5, "left_births_missing": 1.375, "chance_unknown": 0, "chance_unknown_weight": 0}


def test_the_log_gives_the_unknown_her_own_weight():
    frame, table = _three(True)
    for order in ([0, 1, 2], [2, 1, 0], [1, 0, 2]):
        entry = _log(frame.iloc[order], table)
        assert entry["left_women"] == 7.5 and entry["chance_unknown"] == 1
        assert entry["chance_unknown_weight"] == 2.5
        assert np.isnan(entry["left_births_missing"])


def test_what_stops_the_log():
    y = live.START + 1
    none = _girls((3,), [pd.NA], [True], [0]).assign(age=None)
    with pytest.raises(FertilityInputInvalid, match="woman 3"):
        _log(none, live._table())
    mother = _girls((3,), [y - 15], [True], [1])
    with pytest.raises(ParitySeedMissing, match="1 girls"):
        _log(mother, live._table(decades=(2010,)))


def test_last_birthday():
    q = np.zeros(121)
    q[31], q[50], q[60:64], q[70], q[71] = 1.0, 1.0, 0.25, 1e-20, 1e-20
    out = last_birthday_chance(q)
    assert out[30] == 0.5 and out[31] == 1.0 and out[50] == 1.0
    assert out[61] == 0.25 and out[70] == 1e-20
    for kind in ("float64", "Float64"):
        try:
            got = last_birthday_chance(pd.Series(q, dtype=kind))
            print(kind, "same", bool((got == out).all()))
        except Exception as error:
            print(kind, type(error).__name__, str(error)[:90])


def test_a_production_probe_writes_no_log():
    from functools import partial
    log = {}
    make = lambda: replace(run._asking(2020), entry_year_log=log)  # noqa: E731
    pair = run._aligned(partial(run._long_inputs, make), 2042)
    assert pair.aligned.kind == "production"
    assert min(log) == 2026 and max(log) == 2042
    print("log women", log[2041])
    assert all(entry["arrived_women"] == 0 for entry in log.values())
