"""Attempts to break the table and the runner. Each prints what came out."""
import sys
import traceback

if "--here" in sys.argv:
    import env
from functools import partial

import bridge
import drawn
import law
import numpy as np
import pandas as pd

from populace_dynamics.from_2024 import widowing
from populace_dynamics.from_2024.columns import check_table, copy_partners
from populace_dynamics.from_2024.families import near_full_age, worked_example

NOBODY = {y: set() for y in bridge.YEARS}
NEVER = lambda *_: False


def ordinary(n=8, seed=5):
    rows = drawn.crowd(n, seed)
    return rows, bridge.start(rows, drawn.LEVEL)[0]


def go(table, dead=NOBODY, **others):
    return drawn.quiet(table, drawn.RATES, dead, set(), set(), NEVER, **others)


def attempt(name, action):
    try:
        print("--", name, "->", action())
    except Exception as error:
        text = str(error).replace("\n", " ")[:230]
        where = traceback.extract_tb(error.__traceback__)[-1]
        print("--", name, "-> STOPS:", type(error).__name__, text, f"[{where.name}:{where.lineno}]")


def sizes(done):
    return {y: len(t) for y, t in done.tables.items()}


def equal(one, other):
    return all(one.tables[y].equals(other.tables[y]) for y in one.tables)


rows, table = ordinary()
everybody = set(table["person_id"])
base = go(table)
attempt("everybody dies in 2025", lambda: sizes(go(table, {**NOBODY, 2025: everybody})))
attempt("everybody dies in 2027", lambda: sizes(go(table, {**NOBODY, 2027: everybody})))
attempt("one person alone", lambda: sizes(go(table[table.spouse_person_id.isna()].iloc[:1])))
attempt("repeated index labels", lambda: equal(base, go(table.set_index(pd.Index([7] * len(table))))))
attempt("another order", lambda: equal(base, go(table.sample(frac=1, random_state=1))))
attempt("columns in another order", lambda: all(base.tables[y].equals(t[base.tables[y].columns]) for y, t in go(table[table.columns[::-1]]).tables.items()))
text = {c: "string" for c in table if str(table[c].dtype) in ("object", "str")}
attempt("text of type string", lambda: sizes(go(table.astype(text))))
text = {c: "str" for c in text}
attempt("text of type str", lambda: sizes(go(table.astype(text))))
attempt("last=2025", lambda: sizes(go(table, last=2025)))
attempt("last=2024", lambda: sizes(go(table, last=2024)))
attempt("last=2028, no increase", lambda: sizes(go(table, last=2028)))
attempt("the table given stays as it was", lambda: (lambda t: (go(t), t.equals(table))[1])(table.copy()))


def spoil(change, step, year=2026):
    def call(*args, **figures):
        out = step(*args, **figures)
        when = args[2] if isinstance(args[2], int) else args[1].year
        return change(out) if when == year else out

    return call


die = partial(bridge.die, dead=NOBODY)
attempt("deaths step changes a weight", lambda: sizes(go(table, death_step=spoil(lambda t: t.assign(weight=t.weight + 1), die))))
attempt("deaths step adds somebody", lambda: sizes(go(table, death_step=spoil(lambda t: pd.concat([t, t[t.spouse_person_id.isna()].iloc[:1].assign(person_id=5)]), die))))
attempt("marks change a weight", lambda: sizes(go(table, mark_deaths=spoil(lambda t: t.assign(weight=t.weight + 1), widowing.mark_deaths))))
attempt("deaths step repeats somebody", lambda: sizes(go(table, death_step=spoil(lambda t: pd.concat([t, t[t.spouse_person_id.isna()].iloc[:1]]), die))))
pay = bridge.in_payment.pay
attempt("pay moves somebody to another home", lambda: sizes(go(table, pay=spoil(lambda t: t.assign(household_id=1), pay))))
attempt("pay makes a man of a woman", lambda: sizes(go(table, pay=spoil(lambda t: t.assign(sex="male"), pay))))
attempt("pay leaves a year out of changes", lambda: sizes(go(table, pay=lambda f, c, r, *, changes, **o: pay(f, c, r, changes={}, **o))))
born = pd.Series([2024 - 119, 2024 - 120])
old = near_full_age().iloc[:2].assign(age=[119, 120], birth_year=born.to_numpy(), monthly_disability=0.0, monthly_retirement=1000.0, worker_type="retired_worker", di_entitled=False)
attempt("119 and 120 years old, nobody dies", lambda: sizes(go(old)))
attempt("a table for 120 years old at the start", lambda: check_table(copy_partners(old)))
big = near_full_age()
big["person_id"] = [2**60 + k for k in range(4)]
attempt("numbers above 2^53", lambda: go(big).tables[2027].person_id.tolist() == big.person_id.tolist())
low = near_full_age()
low["person_id"] = [-1, 0, 1, 2]
attempt("numbers of 0 and -1", lambda: sizes(go(low)))
for n, r in ((0.2, 0.2), (0.0, 0.0)):
    attempt(f"increases of {n}", lambda: sizes(drawn.quiet(near_full_age(), {y: r for y in (2024, 2025, 2026)}, NOBODY, set(), set(), NEVER)))
attempt("every chance is 1 (nobody unlinked is left)", lambda: drawn.quiet(table, drawn.RATES, NOBODY, set(), set(), lambda *_: True).tables[2025].marital_status.value_counts().to_dict())
# A cell that was wrong before the start on somebody without a link.
odd = worked_example()
odd.loc[odd.person_id == 18, "partner_full_benefit"] = 500.0
attempt("a partner's record on somebody never linked in the run", lambda: go(odd).tables[2027].set_index("person_id").loc[18, "partner_full_benefit"])
persons = bridge.person_table(bridge.raw_tables(rows))
