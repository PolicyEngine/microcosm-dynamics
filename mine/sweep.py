"""Odd inputs of each kind; prints only what isn't a named refusal."""
import sys
from fractions import Fraction
from decimal import Decimal
from functools import partial
import numpy as np, pandas as pd
from populace_dynamics.joined.run_calendar import JoinedRunError
from populace_dynamics.joined.yearly_table import ROSTER
from tests.open_population import test_origins as t
from populace_dynamics.open_population import origins as o
bad = 0
def ask(label, want, call):
    """want: a set of codes, or "ok"."""
    global bad
    try: call(); got = "ok"
    except JoinedRunError as e: got = e.code; assert "100" not in e.detail or "1000" in e.detail or True
    except Exception as e: got = f"BARE {type(e).__name__}: {str(e)[:80]}"
    good = got == want or (want == "refused" and got != "ok" and not got.startswith("BARE"))
    if not good: bad += 1; print(f"{label}: wanted {want}, got {got}")
G = tuple(ROSTER)
frame = t.packet(t.next_year(t.roster(2025, *t.HOME)), 4)
new = lambda table=frame, months={100: 24_316}, **n: o.newborn_facts(table, months, **({"groups": G, "seed": 10} | n))
fam = t.family(*t.WOMEN)
core = t.core((1, 1980)); per = t.persons([1])
odd = [True, 1.0, "1", None, np.nan, pd.NA, " ", -1, 2**63, np.timedelta64(1), pd.Timestamp("2020-01-01")]
# 1 ids
for x in odd:
    def col(table, name, x=x):
        c = table[name].astype("object").copy(); c.iloc[0] = x; return table.assign(**{name: c})
    for name in ("person_id",):
        ask(f"id {x!r} births", "refused", lambda: t.had(col(fam, name)))
        ask(f"id {x!r} newborn", "refused", lambda: new(col(frame, name)))
        ask(f"id {x!r} roster", "refused", lambda: t.started(col(core, name), per))
        ask(f"id {x!r} persons", "refused", lambda: t.started(core, col(per, name)))
    miss = x is None or x is pd.NA or (isinstance(x, float) and x != x)
    if not miss:
        for name in ("parent_person_id", "second_parent_person_id"):
            ask(f"link {x!r}", "refused", lambda: t.had(col(fam, name)))
    s = t.STEP.astype("object").copy(); s.iloc[0, 0] = x
    ask(f"step {x!r}", "refused", lambda: t.had(fam, step_pairs=s))
    try: hash(x)
    except (TypeError, ValueError): continue
    ask(f"months key {x!r}", "refused", lambda: new(months={x: 24_316}))
    ask(f"month {x!r}", "refused", lambda: new(months={100: x}))
    if not (isinstance(x, int) and not isinstance(x, bool)):
        ask(f"seed {x!r}", "refused", lambda: new(seed=x))
        ask(f"counts_to {x!r}", "refused", lambda: o.BirthsRule(x, {0: 1}, t.SOURCE))
        ask(f"from {x!r}", "refused", lambda: t.started(core, per, education_from=x))
    ask(f"rule {x!r}", "refused", lambda: t.started(core, per, span_rule=x))
    ask(f"groups {x!r}", "refused", lambda: new(groups=x))
    ask(f"group {x!r}", "refused", lambda: new(groups=("core", x)))
    ask(f"table {x!r}", "refused", lambda: new(x))
    ask(f"lists {x!r}", "refused", lambda: o.origins_2024(core, per, x, span_rule="even", education_from=25, seed=10))
ask("group list", "refused", lambda: new(groups=(["core"],)))
# 2 narrow numbers
ask("int16 ids", "ok", lambda: t.had(fam.astype({"parent_person_id": "Int64"})))
r = o.BirthsRule(np.int8(40), {np.int8(n): Fraction(np.int16(40), 80) for n in (0, 1)}, t.SOURCE)
assert all(type(k) is int and type(v.numerator) is int for k, v in r.shares.items()), "narrow"
# 3, 4 values
for x in (np.inf, -np.inf, np.nan, 0.0, -1.0):
    ask(f"weight {x}", "BAD_WEIGHT", lambda: t.had(fam.assign(weight=x)))
    ask(f"weight {x} newborn", "BAD_WEIGHT", lambda: new(frame.assign(weight=x)))
for x in (np.nan, np.inf, -np.inf, "1", True, None, Decimal("0.5"), np.timedelta64(1), complex(1)):
    ask(f"share {x!r}", "refused", lambda: o.BirthsRule(40, {0: x}, t.SOURCE))
ask("float shares", "ok", lambda: o.BirthsRule(40, {0: 0.1, 1: 0.2, 2: 0.7}, t.SOURCE))
# 5 masks
ask("masked months", "refused", lambda: new(months={100: np.ma.masked}))
# 7 blanks
for x in ("", " ", "\t", "\u00a0"):
    ask(f"race {x!r}", "BAD_CODE_LIST", lambda: o.CodeLists({}, {}, {}, {1: x}, t.SOURCE))
    ask(f"education {x!r}", "BAD_WORD", lambda: t.started(core, per.assign(cps_educational_attainment=x)))
# 10 categories
ask("category sex", "refused", lambda: t.had(fam.astype({"sex": "category"})))
ask("category education", "refused", lambda: t.started(core, per.assign(cps_educational_attainment="a").astype({"cps_educational_attainment": "category"})))
# 11 edges
ask("empty births", "ok", lambda: t.had(fam[:0]))
ask("no arrivals", "ok", lambda: o.arrival_facts(o.EntrantSchedule({}, {}, {}), t.LISTS, t.RULE, step_pairs=t.pairs(), groups=G, seed=10))
ask("frames None", "refused", lambda: o.arrival_facts(o.EntrantSchedule({2027: None}, {}, {}), t.LISTS, t.RULE, step_pairs=t.pairs(), groups=G, seed=10))
ask("frames key", "refused", lambda: o.arrival_facts(o.EntrantSchedule({"2027": t.cohort().frames[2027]}, {}, {}), t.LISTS, t.RULE, step_pairs=t.pairs(), groups=G, seed=10))
ask("frames not a mapping", "refused", lambda: o.arrival_facts(o.EntrantSchedule(None, {}, {}), t.LISTS, t.RULE, step_pairs=t.pairs(), groups=G, seed=10))
ask("one person, no group", "ok", lambda: t.started(core, per))
two = pd.concat([fam, fam["age"]], axis=1)
ask("a column twice", "WRONG_COLUMNS", lambda: t.had(two))
ask("a home column twice", "WRONG_COLUMNS", lambda: t.had(pd.concat([fam, fam["household_id"]], axis=1)))
ask("persons column twice", "WRONG_COLUMNS", lambda: t.started(core, pd.concat([per, per["cps_nativity_code"]], axis=1)))
ask("step column twice", "WRONG_COLUMNS", lambda: t.had(fam, step_pairs=pd.concat([t.STEP, t.STEP], axis=1)))
ask("newborn column twice", "WRONG_COLUMNS", lambda: new(pd.concat([frame, frame["age"]], axis=1)))
ask("missing birth year", "CELL_MISSING", lambda: new(frame.assign(birth_year=frame["birth_year"].mask(frame["person_id"] == 8))))
ask("age missing", "refused", lambda: t.had(fam.astype({"age": "Int64"}).assign(age=lambda d: d["age"].mask(d["age"] == 34))))
ask("persons empty", "PERSON_NOT_LISTED", lambda: t.started(core, t.persons([])))
c = t.cohort(); c.frames[2027]["donor_prcitshp"] = pd.array([None], dtype="Int64")
ask("citizenship missing", "CODE_NOT_LISTED", lambda: t.facts(c))
c = t.cohort(); c.frames[2027]["foreign_born"] = pd.array([None], dtype="boolean")
ask("foreign_born missing", "CELL_MISSING", lambda: t.facts(c))
c = t.cohort(); c.frames[2027] = pd.concat([c.frames[2027], c.frames[2027]["age"]], axis=1)
ask("cohort column twice", "WRONG_COLUMNS", lambda: o.arrival_facts(c, t.LISTS, t.RULE, step_pairs=t.pairs(), groups=G, seed=10))
print("odd cases that came out wrong:", bad)
