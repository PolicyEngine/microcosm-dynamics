"""The kinds of fault, one after another."""
import random
from dataclasses import replace
import numpy as np, pandas as pd, pytest
from populace_dynamics.joined import year_store as ys
from populace_dynamics.joined.year_store import *
from populace_dynamics.joined.run_calendar import JoinedRunError
from tests.joined.test_year_store import *
from tests.joined.test_year_store import whole, copy
import tests.joined.test_year_store as T

for name in list(globals()):
    if name.startswith("test_"):
        del globals()[name]


def outcome(function, *a, **k):
    try:
        function(*a, **k)
    except Exception as e:
        return type(e).__name__, str(e)[:120]
    return "ok", ""


def test_1_ids(tmp_path):
    for i, bad in enumerate([True, 1.0, 1.5, "1", None, float("nan"), pd.NA, " "]):
        first = start()
        ids = first["person_id"].astype(object)
        ids.iloc[0] = bad
        kind, said = outcome(begin, tmp_path / str(i), start=first.assign(person_id=ids))
        print(repr(bad), kind, said)
        assert kind != "ok"
    twice = start()
    twice.loc[0, "person_id"] = 2
    print("twice", outcome(begin, tmp_path / "t", start=twice))
    print("reserved", outcome(begin, tmp_path / "r", reserved_real_ids=None), outcome(begin, tmp_path / "r2", reserved_real_ids=[True]))


def test_2_narrow(tmp_path, whole):
    first = start().astype({"person_id": "int16", "weight": "float32", "age": "int8"})
    folder = tmp_path / "n"
    runner = begin(folder, start=first)
    while runner.year < 2035:
        if runner.year in (2026, 2031):
            runner = again(folder)
        runner.step()
    other = run(tmp_path / "o", start=first)
    same_run(folder, other)
    nullable = start().astype({"weight": "Float64", "age": "Int16", "birth_year": "Int64", "sex": "string", "pay": "Float32"})
    a = run(tmp_path / "p", start=nullable)
    b = run(tmp_path / "q", 2025, 2029, 2031, 2034, start=nullable)
    same_run(a, b)
    print(read_year(b, 2035).dtypes.to_dict())


def test_5_masks():
    kept = Repeated(Tally(), ("add",))
    for bad in (np.ma.array([1], mask=[True]), np.ma.masked, np.array([1]), pd.Series([1]), {1, 2}, iter([1]), pd.Timestamp("2026-01-01"), np.datetime64("2026"), np.timedelta64(1, "D"), 1j, b"x", object):
        refused("CANNOT_STORE", kept.add, 2026, bad)
    assert kept.told == ()


def test_6_zero_weights(tmp_path):
    first = start().assign(weight=0.0)
    same_run(run(tmp_path / "a", start=first), run(tmp_path / "b", 2030, start=first))


def test_8_changed_later(tmp_path, whole):
    people = Village()
    first, cohorts, keeps, reserved = start(), arrivals(), people.keeps(), []
    inputs = {"people": "a1"}
    tables = {"events": NOTHING_YET.copy()}
    runner = begin(tmp_path / "a", people, start=first, scheduled_entries=cohorts, keeps=keeps, reserved_real_ids=reserved, first_tables=tables, card=card(inputs=inputs))
    first.loc[:, "weight"] = 9.0
    for c in cohorts.values():
        c.loc[:, "weight"] = 9.0
    keeps.clear(); reserved.append(5); inputs.clear(); tables.clear()

    def close(frame, context, marital, flows):
        answer = people.close_year(frame, context, marital, flows)
        frame.loc[:, "weight"] = 7.0
        frame["new"] = 1
        return answer

    runner._close_year = close
    while runner.year < 2035:
        got = runner.step()
        got["extra"] = 3
    same_run(whole, tmp_path / "a")


def test_9_order_of_keeps(tmp_path, whole):
    people = Village()
    keeps = dict(reversed(people.keeps().items()))
    runner = begin(tmp_path / "a", people, keeps=keeps)
    while runner.year < 2030:
        runner.step()
    later = Village()
    runner = again(tmp_path / "a", later)
    while runner.year < 2035:
        runner.step()
    same_run(whole, tmp_path / "a")


def test_11_edges(tmp_path):
    none = start().iloc[:0]
    a = run(tmp_path / "a", start=none, scheduled_entries=None)
    b = run(tmp_path / "b", 2025, 2030, start=none, scheduled_entries=None)
    same_run(a, b)
    assert len(read_year(b, 2035)) == 0
    a = run(tmp_path / "c", start=none)
    b = run(tmp_path / "d", 2025, 2027, 2030, start=none)
    same_run(a, b)
    print(len(read_year(b, 2031)))
    one = start().iloc[:1]
    same_run(run(tmp_path / "e", start=one, scheduled_entries=None), run(tmp_path / "f", 2026, 2027, start=one, scheduled_entries=None))
    short = card(end_year=2026)
    runner = begin(tmp_path / "g", card=short, scheduled_entries=None)
    runner.step()
    refused("RUN_FINISHED", runner.step)
    refused("RUN_FINISHED", again(tmp_path / "g", card=short).step)


def test_12_once(tmp_path):
    calls = []

    def build(allocator):
        calls.append("build")
        return heavier(1)(allocator)

    def initialize(frame):
        calls.append("initialize")
        return frame.assign(weight=frame["weight"] + 1)

    people = Village()

    def left(frame, context):
        calls.append(context.year)
        return leave(frame, context)

    modules = replace(people.modules(), initialize=initialize)
    runner = begin(tmp_path / "a", people, modules=modules, scheduled_entries=None, schedule_builder=build, emigration_hazard=left)
    runner.step()
    runner = again(tmp_path / "a", (p := Village()), modules=replace(p.modules(), initialize=initialize), emigration_hazard=left)
    runner.step()
    assert calls == ["initialize", "build", 2026, 2027]
    assert read_year(tmp_path / "a", 2027)["weight"].tolist()[0] == 101.0


def test_13_same_year(tmp_path):
    # Number 14 arrives and dies in 2031, a mother dies in the year after a birth.
    old = dict(T.DEATHS)
    T.DEATHS[14] = 2031
    try:
        same_run(run(tmp_path / "a"), run(tmp_path / "b", 2030, 2031))
        flows = read_year(tmp_path / "b", 2031, "flows")
        assert flows.loc[flows["person_id"] == 14, "kind"].tolist() == ["scheduled_entry", "death"]
    finally:
        T.DEATHS.clear(); T.DEATHS.update(old)


def test_15_errors(tmp_path, copy):
    folder = copy(2027)
    print(outcome(again, folder, keeps=None), outcome(again, folder, modules=None))
    (folder / "card.json").write_text("[]")
    print(outcome(again, folder))
    (folder / "card.json").write_text('{"run": {"start_year": 2025}}')
    print(outcome(again, folder))
    (folder / "2026" / "year.json").write_text("null")
    print(outcome(read_year, folder, 2026))
    print(outcome(read_year, folder, 2026, "../2025/frame"))
    print(outcome(begin, tmp_path / "x", start=start().assign(year=2024)))
    print(outcome(begin, tmp_path / "x", start=None))
