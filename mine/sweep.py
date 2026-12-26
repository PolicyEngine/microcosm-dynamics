"""The kinds of fault, one after another, against the new module."""
import random, sys, time
from datetime import timedelta
from decimal import Decimal
import numpy as np, pandas as pd
from pandas.testing import assert_frame_equal
from populace_dynamics.joined.run_calendar import JoinedRunError
from populace_dynamics.open_population.living_marriages import *
from tests.open_population import test_living_marriages as T
bad = []
def tried(label, f, wanted=None):
    try: out = f()
    except JoinedRunError as e:
        if any(s in str(e) for s in ("987", "988", "989")): bad.append((label, "names a person", str(e)))
        if wanted is not None and e.code not in wanted: bad.append((label, e.code))
        return e.code
    except Exception as e: bad.append((label, type(e).__name__, str(e)[:80])); return None
    if wanted: bad.append((label, "went through"))
    return out
def go(frame, book=None, deaths=T.always(0.5), year=2026, draw=0, seed=10):
    return T.step(deaths, seed).bind(T.ledger() if book is None else book)(frame, T.context(year, draw), None)
base = T.one()
# 1, 3 and 7: whatever isn't an id, a word or a whole number, in every column that's read
odd = [True, 1.0, 5.5, "1", " ", "\t", "", None, np.nan, pd.NA, np.inf, -1, Decimal(1), timedelta(1), np.timedelta64(1, "D"), [1], (1,), {}, 2**63, b"1"]
for name in T.READ:
    for value in odd:
        frame = base.copy(); cells = frame[name].astype("object").tolist(); cells[2] = value
        frame[name] = pd.Series(cells, dtype="object")
        code = tried(f"1 {name} {value!r}", lambda: go(frame))
        if not isinstance(code, str) and name not in ("sex", "marital_status", "no_link_reason"): bad.append((name, repr(value), "went through"))
# 2: narrow numbers of NumPy, which are fine, and no answer may change
wanted = go(base)
outside = OutsidePartners(T.always(np.float32(0.5)), {"female": np.int8(-2), "male": np.int16(2)}, T.MADE_UP)
narrow = LivingMarriages(outside, NOBODY_MARRIES_OR_DIVORCES, np.int8(10)).bind(T.ledger())
found = narrow(base, T.context(np.int16(2026), np.int8(0)), None)
assert_frame_equal(found.sim_years, wanted.sim_years); assert_frame_equal(found.panel, wanted.panel); assert_frame_equal(found.exposure, wanted.exposure)
# 3 and 4: years and draws
for value in (True, 2026.0, "2026", None, np.nan, np.timedelta64(1, "D")):
    tried(f"3 year {value!r}", lambda: go(base, year=value) if not isinstance(value, float) and value is not None and not isinstance(value, str) else T.step().bind(T.ledger())(base, T.PeriodContext(1, value, 0, {}), None), ("NOT_A_WHOLE_NUMBER", "WRONG_YEAR"))
    tried(f"3 draw {value!r}", lambda: T.step().bind(T.ledger())(base, T.PeriodContext(1, 2026, value, {}), None), ("NOT_A_WHOLE_NUMBER",))
    if value is not True: tried(f"3 seed {value!r}", lambda: LivingMarriages(outside, NOBODY_MARRIES_OR_DIVORCES, value), ("NOT_A_WHOLE_NUMBER",))
tried("3 seed True", lambda: LivingMarriages(outside, NOBODY_MARRIES_OR_DIVORCES, True), ("NOT_A_WHOLE_NUMBER",))
tried("3 draw -1", lambda: go(base, draw=-1), ("NOT_A_WHOLE_NUMBER",))
# 6: weights that no population has
for w in (0.0, -1.0, np.nan, np.inf): tried(f"6 weight {w}", lambda: go(base.assign(weight=w)), ("BAD_WEIGHT",))
# 9: order and labels; 12: asked twice
_, frame, f = T.in_2026(T.always(0.5))
for n in range(5):
    turned = frame.sample(frac=1, random_state=n); turned.index = [n] * len(turned)
    g = go(turned, T.ledger(*T.IN_2026[::-1]))
    assert T.cells(g.sim_years, *T.KEPT) == T.cells(f.sim_years, *T.KEPT); assert_frame_equal(g.panel, f.panel); assert_frame_equal(g.exposure, f.exposure)
calls = []
go(frame, T.ledger(*T.IN_2026), lambda t, y: calls.append(1) or np.zeros(len(t))); assert calls == [1]
go(frame[frame.person_id < 9], T.ledger(*T.IN_2026), lambda t, y: calls.append(1)); assert calls == [1]
# 15: random damage to a good frame stops with a named refusal or goes through
r = random.Random(4); start = time.time(); n = 0; codes = {}
while time.time() - start < 4:
    g = frame.copy()
    for _ in range(r.randint(1, 3)):
        name = r.choice(T.READ[2:]); kind = str(g[name].dtype)
        if kind == "object": value = r.choice([None, "", "abroad", "separated", "married", "widowed", "female", 5, ["x"]])
        elif kind == "Int64": value = r.choice([pd.NA, 1, 2, 3, 4, 9, 10, 55, 2020, 2026, 2027, -1])
        elif kind == "float64": value = r.choice([1.0, 0.0, np.nan])
        else: value = r.choice([1900, 1990, 2026, 2030])
        place = r.randrange(len(g))
        if isinstance(value, list): g[name] = pd.Series([value if i == place else c for i, c in enumerate(g[name])], dtype="object")
        else: g.iloc[place, g.columns.get_loc(name)] = value
    out = tried(f"15 {n}", lambda: go(g, T.ledger(*T.IN_2026, ("arrival", 2026, 5))))
    key = out if isinstance(out, str) else "went through"; codes[key] = codes.get(key, 0) + 1; n += 1
    if key == "went through":
        s = out.sim_years; married = s.marital_status == "married"
        ok = (s.no_link_reason.notna() ^ s.spouse_person_id.notna())[married].all() and s.loc[~married, ["no_link_reason", "spouse_person_id", *T.ROSTER["couple"]]].isna().all(axis=None)
        if not ok: bad.append(("15 state", n))
print(n, "damaged frames:", codes)
print("faults:", len(bad), bad[:12])
