"""Cases of my own for the year store. Made-up people only."""
import datetime as dt
import shutil
from collections import defaultdict

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.engine.loop import SyntheticPersonIdAllocator
from populace_dynamics.joined import year_store as ys
from tests.joined import test_year_store as v
from tests.open_population import test_inflow_controls as inflow

N = float("nan")


def told(x):
    return type(x).__name__, repr(x)


TABLES = {
    "nan in Float64": pd.DataFrame({"a": pd.arrays.FloatingArray(np.array([N, 1.0]), np.array([False, True]))}),
    "big-endian": pd.DataFrame({"a": np.array([1, 2], dtype=">i8")}),
    "float16": pd.DataFrame({"a": np.array([1, N], dtype="float16")}),
    "bool index": pd.DataFrame({"a": [1, 2]}, index=pd.Index([True, False])),
    "object names": pd.DataFrame([[1, 2, 3, 4]], columns=pd.Index([None, N, pd.NA, dt.date(2026, 1, 2)], dtype=object)),
    "twice": pd.DataFrame([[1, 2.0]], columns=["a", "a"]),
    "object index": pd.DataFrame({"a": [1, 2]}, index=pd.Index([1, "1"], dtype=object)),
    "Int64 index": pd.DataFrame({"a": [1, 2]}, index=pd.Index([1, None], dtype="Int64")),
    "date column": pd.DataFrame({"a": pd.Series([dt.date(1, 1, 1), None], dtype=object)}),
    "bools": pd.DataFrame({"a": pd.Series([True, False, 1, 0, 1.0, 0.0, -0.0], dtype=object)}),
    "slice": pd.DataFrame(np.arange(12.0).reshape(3, 4)).iloc[::2, ::2],
    "no rows": pd.DataFrame({"a": pd.Series([], dtype="string"), "b": pd.Series([], dtype=object)}),
    "only names": pd.DataFrame(columns=["a", "b"]),
    "words": pd.DataFrame({"a": pd.Series(["none", "NA", "nan", "None", "", "a\u0000b", "\u00e9", "e\u0301"], dtype=object)}),
    "str nan": pd.DataFrame({"a": pd.array(["nan", None, "x"], dtype="str")}),
    "ints": pd.DataFrame({"a": np.array([255, 0], dtype="uint8"), "b": np.array([-128, 127], dtype="int8")}),
}


@pytest.mark.parametrize("name", TABLES)
def test_table(name, tmp_path):
    table = TABLES[name]
    digest = ys.write_table(table, tmp_path / "t.npz")
    back = ys.read_table(tmp_path / "t.npz")
    assert back.dtypes.tolist() == table.dtypes.tolist()
    assert type(back.index) is type(table.index)
    assert type(back.columns) is type(table.columns)
    assert back.columns.dtype == table.columns.dtype
    assert [told(x) for x in back.columns] == [told(x) for x in table.columns]
    assert [told(x) for x in back.index] == [told(x) for x in table.index]
    for k in range(table.shape[1]):
        assert [told(x) for x in back.iloc[:, k]] == [told(x) for x in table.iloc[:, k]]
    assert digest == ys.table_digest(table) == ys.table_digest(back)


def test_real_record():
    donor = inflow._donor().assign(
        person_id=np.arange(501, 504), source_year=2024
    )
    for name in donor.columns:
        if donor[name].dtype == np.uint64:
            donor[name] = 7
    built = inflow._builder(donor, inflow._controls(), inflow._bridge())(
        SyntheticPersonIdAllocator(10)
    )
    tree = ys._tree(built.provenance, ys._no_table)
    assert ys._value(ys.json.loads(ys._json(tree))) == built.provenance
    for frame in built.frames.values():
        print(frame.dtypes.to_dict())
        ys.table_digest(frame)


def test_caller_changes_inputs(tmp_path):
    whole = v.run(tmp_path / "whole")
    first, given, tables = v.start(), v.arrivals(), {"events": v.NOTHING_YET.copy()}
    people = v.Village()
    keeps = people.keeps()

    def close(frame, context, marital, flows):
        out = people.close_year(frame, context, marital, flows)
        frame.loc[:, "weight"] = 0.0
        return out

    runner = v.begin(tmp_path / "x", people, start=first, scheduled_entries=given, first_tables=tables, keeps=keeps, close_year=close)
    first.loc[:, "weight"] = 1.0
    for one in given.values():
        one.loc[:, "weight"] = 1.0
    given.clear(), keeps.clear(), tables.clear()
    while runner.year < v.END:
        runner.step().drop(columns=["weight"], inplace=True)
    ys.same_run(whole, tmp_path / "x")
    again = v.run(tmp_path / "y")
    ys.same_run(whole, again)


def test_trial_after_resume_with_record_and_reserved(tmp_path):
    seen = {}

    def hazard(frame, context):
        seen.setdefault(context.year, []).append((frame["person_id"].tolist(), frame["weight"].sum(), context.person_ordinals[8]))
        raise v.Enough

    first = {"reserved_real_ids": range(1, 9), "scheduled_entries": None, "schedule_builder": v.heavier(1)}
    folder = tmp_path / "r"
    runner = v.begin(folder, **first)
    runner.reschedule(v.heavier(2))
    while runner.year < v.END:
        people = v.Village()
        extra = {"schedule_builder": v.heavier(2)} if runner.year % 2 or runner.year == 2030 else {}
        runner = v.again(folder, people, **extra)
        if not extra and runner.year + 1 not in (2028, 2031):
            runner.reschedule(v.heavier(2))

        def deaths(frame, context, rng, people=people):
            frame.loc[:, "sex"] = "x"
            return people.mortality(frame, context, rng)

        for _ in range(2):
            with pytest.raises(v.Enough):
                runner.try_deaths(deaths, hazard)
        runner.step()
    print(seen[2028], seen[2031])
    assert all(a == b for a, b in seen.values())
    assert seen[2031][0][0] == [3, 4, 5, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16]
    # 750 + 70 + 30 + 300 + 50 + two children of 250
    assert seen[2031][0][1] == 1700.0
    straight = v.begin(tmp_path / "s", **first)
    straight.reschedule(v.heavier(2))
    while straight.year < v.END:
        straight.step()
    ys.same_run(folder, tmp_path / "s")


def test_default_dict_and_numpy_years(tmp_path):
    class Other(v.Village):
        def __init__(self):
            super().__init__()
            self.deaths = defaultdict(list)

        def mortality(self, frame, context, rng):
            out = super().mortality(frame, context, rng)
            table = self.deaths.pop(context.year)
            if context.year % 2:
                self.deaths[np.int64(context.year)] = [table, (True, 1, 1.0, None, N, pd.NA)]
            return out

    whole, folder = tmp_path / "w", tmp_path / "s"
    a = v.begin(whole, Other())
    while a.year < v.END:
        a.step()
    b = v.begin(folder, Other())
    while b.year < v.END:
        b = v.again(folder, Other())
        b.step()
    ys.same_run(whole, folder)


def test_a_child_who_draws_later(tmp_path):
    """Two births in one year, and the children draw at 15: the same as the gate."""
    first = v.people(2025, (1, 1995, "female", 10), (2, 1996, "female", 20), (3, 1997, "female", 5))
    coming = {2027: v.people(2026, (4, 1990, "male", 7))}

    class Twins(v.Village):
        def mortality(self, frame, context, rng):
            return frame

        def births(self, frame, context, marital, rng):
            if context.year != 2026:
                return frame
            ids = context.synthetic_id_allocator.allocate(3).tolist()
            new = v.people(2026, *[(i, 2026, "male", w) for i, w in zip(ids[::-1], (5, 20, 10))])
            new["mother"] = pd.array([3, 2, 1], dtype="Int64")
            return pd.concat([new, frame], ignore_index=True)

    def nobody(frame, context):
        return np.zeros(len(frame))

    end = 2043
    given = {"card": v.card(end_year=end), "emigration_hazard": nobody}
    whole = v.begin(tmp_path / "w", Twins(), start=first, scheduled_entries=coming, **given)
    stop = v.begin(tmp_path / "s", Twins(), start=first, scheduled_entries=coming, **given)
    while whole.year < end:
        whole.step()
        if stop.year in (2026, 2040):
            stop = v.again(tmp_path / "s", Twins(), **given)
        stop.step()
    ys.same_run(tmp_path / "w", tmp_path / "s")
    gate = v.run_gate(first, Twins().modules(), v.GateRunRequest(horizon=end), scheduled_entries=coming, emigration_hazard=nobody, reserved_real_ids=())
    for year, frame in enumerate(gate.projection.slices, start=2025):
        assert ys.table_digest(frame) == ys.table_digest(ys.read_year(tmp_path / "w", year))
    last = ys.read_year(tmp_path / "s", 2042).set_index("person_id")
    for child, place in ((5, 4), (6, 5), (7, 6)):
        assert last.loc[child, "pay"] == v.pay_of(place, 17, 18)


def test_folder_as_text_and_empty(tmp_path):
    folder = str(tmp_path / "deep" / "er")
    v.run(folder, 2026)
    assert ys.years_done(folder)[-1] == v.END
    none = v.start().iloc[:0]
    runner = v.begin(tmp_path / "none", start=none, scheduled_entries=None)
    while runner.year < v.END:
        assert runner.step().empty
        runner = v.again(tmp_path / "none")
