"""Between lists of dicts and the shared table, and the module's answers."""

import random

import numpy as np
import pandas as pd

from cases import person
from populace_dynamics.engine.loop import PeriodContext
from populace_dynamics.from_2024 import in_payment

FLOATS = {
    "weight", "earnings", "full_benefit", "claim_factor",
    "partner_full_benefit", "partner_claim_factor",
    "monthly_retirement", "monthly_disability", "monthly_survivors",
    "monthly_dependents",
}  # fmt: skip
WHOLE = {
    "person_id", "household_id", "year", "age", "birth_year", "source_year",
    "support_clone_index",
}  # fmt: skip
FLAGS = {"di_entitled", "di_converted", "reports_disability",
         "two_benefits_possible"}  # fmt: skip
TEXT = {
    "sex", "marital_status", "no_link_reason", "survivor_outcome",
    "family_role", "worker_type", "claim_state", "partner_worker_type",
    "partner_claim_state", "di_event",
}  # fmt: skip
NAMES = list(person(1, 2024, 50))
KINDS = {}
for name in NAMES:
    KINDS[name] = (
        "float64" if name in FLOATS
        else "int64" if name in WHOLE
        else "bool" if name in FLAGS
        else "object" if name in TEXT
        else "Int64"
    )  # fmt: skip


def to_frame(rows, text="object"):
    table = pd.DataFrame(
        {n: pd.array([r[n] for r in rows], dtype=KINDS[n])
         if KINDS[n] == "Int64" else [r[n] for r in rows] for n in NAMES}
    )  # fmt: skip
    return table.astype(
        {n: text if k == "object" else k for n, k in KINDS.items()}
    )


def plain(value):
    if value is None or value is pd.NA:
        return None
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (float, np.floating)):
        return None if value != value else float(value)
    return str(value)


def to_rows(table):
    cols = {n: [plain(v) for v in table[n]] for n in table}
    return [dict(zip(cols, v, strict=True)) for v in zip(*cols.values(), strict=True)]


class NoDraws:
    def __getattr__(self, name):
        raise AssertionError("the random numbers were touched")


def module_step(rows, year, rate, ask, *, text="object", index=None, raw=None):
    """The module's rows, changes and calls, and the checks on its frame."""
    given = to_frame(rows, text)
    if index is not None:
        given.index = index
    copy = given.copy(deep=True)
    calls, changes, years = [], {1999: "kept"}, []

    def new_widow(row):
        calls.append({k: plain(v) for k, v in row.items()})
        return raw(row) if raw else ask(dict(calls[-1]))

    def increase(y):
        years.append(y)
        return rate

    out = in_payment.pay(
        given, PeriodContext(year - 2025, year, 0, {}), NoDraws(),
        increase=increase, new_widow=new_widow, changes=changes,
    )  # fmt: skip
    pd.testing.assert_frame_equal(given, copy)
    assert out.index.equals(given.index)
    assert list(out) == list(given)
    assert (out.dtypes == given.dtypes).all(), out.dtypes[out.dtypes != given.dtypes]
    assert out["person_id"].equals(given["person_id"])
    assert years == [year - 1] and changes[1999] == "kept"
    log = changes[year]
    assert list(changes) == [1999, year]
    assert list(log) == ["person_id", "year", "kind", "reason", "before", "after"]
    rows_of_log = [
        (int(a), int(b), c, d, float(e), float(f))
        for a, b, c, d, e, f in log.itertuples(index=False)
    ]
    return to_rows(out), rows_of_log, calls, out, log


def same(a, b):
    if isinstance(a, float) and isinstance(b, (int, float)):
        return abs(a - b) <= 1e-9 * max(1, abs(a))
    return a == b


def differences(mine, theirs):
    """Between two (rows, changes, calls), as text, by person."""
    out = []
    a, b = ({r["person_id"]: r for r in x[0]} for x in (mine, theirs))
    if [r["person_id"] for r in mine[0]] != [r["person_id"] for r in theirs[0]]:
        out.append("other people or another order")
    for number in a.keys() & b.keys():
        for name in NAMES:
            if not same(a[number][name], b[number][name]):
                out.append(f"person {number} {name}: mine {a[number][name]}, module {b[number][name]}")
    a, b = ({(r[0], r[2]): r for r in x[1]} for x in (mine, theirs))
    if len(b) != len(theirs[1]):
        out.append("two changes of one amount")
    for key in a.keys() | b.keys():
        x, y = a.get(key), b.get(key)
        if x is None or y is None or not all(map(same, x, y)):
            out.append(f"change {key}: mine {x}, module {y}")
    a, b = ({c["person_id"]: c for c in x[2]} for x in (mine, theirs))
    if a.keys() != b.keys() or len(b) != len(theirs[2]):
        out.append(f"asked: mine {sorted(a)}, module {sorted(b)}")
    for number in a.keys() & b.keys():
        # Who cares for whom is settled after the question.
        for name in (n for n in NAMES if n != "care_child_person_id"):
            if not same(a[number][name], b[number][name]):
                out.append(f"asked about {number} {name}: mine {a[number][name]}, module {b[number][name]}")
    return out


def shuffled(rows, seed):
    rows = list(rows)
    random.Random(seed).shuffle(rows)
    return rows
