"""Tries the 16 kinds of fault on the module; prints only what's wrong."""
import copy, math, pickle, random
from decimal import Decimal
from fractions import Fraction
import numpy as np, pandas as pd
from tests.open_population import test_coming_of_age as T
from populace_dynamics.open_population import coming_of_age as m
from populace_dynamics.joined.run_calendar import JoinedRunError
from populace_dynamics.engine.entrant_domains import outside_process
tried = 0; wrong = []
def code(f, *a):
    global tried; tried += 1
    try: f(*a); return "ok"
    except JoinedRunError as e: return e.code
    except Exception as e: return f"BARE {type(e).__name__}: {str(e)[:80]}"
def want(kind, name, got, *codes):
    if got not in codes: wrong.append((kind, name, got, codes))
A = T.ALL_CLOSED; year = 2031
laws = T.rules(disability=T.rule(18, 5), claiming=T.rule(0), earnings=T.rule(25), marital=T.rule(3))
bads = [True, 1.0, "1", None, np.nan, pd.NA, " ", np.timedelta64(1, "D"), [1], (1,), {}, Decimal(1), Fraction(1), pd.Timestamp("2026-01-01"), 1e9, np.float32(1), -1, np.inf, b"1", pd.NaT]
for column in ("person_id", "year", "birth_year", "age", "entry_kind", "entry_year", *T.ROSTER["admitted"], "synthetic_entry", "sex", "weight"):
    for bad in bads:
        for row in (1, 3):
            t = T.roster(year, *T.VILLAGE); cells = list(t[column]); cells[row] = bad; t[column] = pd.Series(cells, index=t.index, dtype=object)
            for f, args in ((m.admit, (t, year, laws)), (m.outside_counts, (t, year))):
                got = code(f, *args); 
                if got.startswith("BARE"): wrong.append((1, column, row, repr(bad), f.__name__, got))
                if got == "ok" and f is m.admit and column in ("person_id", "year"): wrong.append((1, column, row, repr(bad), "accepted"))
# 2/3 rule numbers
for bad in bads:
    for pos in (0, 1):
        n = [5, 5]; n[pos] = bad
        got = code(m.AdmissionRule, *n, T.SOURCE)
        want(3, (pos, repr(bad)), got, "BAD_RULE")
big = T.rules(claiming=m.AdmissionRule(10**9, 10**9, T.SOURCE))
want(2, "huge rule", code(m.admit, T.roster(year, *T.VILLAGE), year, big), "ok")
for kind in ("int8", "int16", "uint8", "uint64"):
    r = m.AdmissionRule(np.dtype(kind).type(100), np.dtype(kind).type(100), T.SOURCE); assert type(r.age) is int
for dt in ("int16", "uint16", "int32", "uint64", "Int16", "Int64", "UInt16", object):
    t = T.roster(year, *T.VILLAGE); t["year"] = t["year"].astype(dt); t["birth_year"] = t["birth_year"].astype(dt)
    a = m.admit(t, year, laws)[list(T.ROSTER["admitted"])]; b = m.admit(T.roster(year, *T.VILLAGE), year, laws)[list(T.ROSTER["admitted"])]
    if not a.equals(b): wrong.append((2, dt))
# 6 weights / 8 caller's objects
t = T.roster(year, *T.VILLAGE); before = copy.deepcopy(t); r = dict(laws); out = m.admit(t, year, r); keep = out.copy(deep=True)
t.loc[:, "admitted_claiming"] = True; r.clear()
if not out.equals(keep): wrong.append((8, "output follows the caller's table"))
out2 = m.admit(before, year, laws); out2["weight"] = 7.0
if (before["weight"] == 7).any(): wrong.append((8, "input follows the output"))
# 9 order: rows, keys, index, labels
base = m.outside_counts(keep, year)
for s in range(30):
    rng = random.Random(s); o = list(range(4)); rng.shuffle(o); ks = list(laws); rng.shuffle(ks)
    t = before.iloc[o].copy(); t.index = [rng.choice([0, 0, "a", -3]) for _ in o]; cols = list(t); rng.shuffle(cols); t = t[cols]
    got = m.admit(t, year, {k: laws[k] for k in ks}); tried += 1
    if not got.sort_values("person_id")[list(keep)].reset_index(drop=True).equals(keep.sort_values("person_id").reset_index(drop=True)): wrong.append((9, s))
    if not m.outside_counts(got, year).equals(base): wrong.append((9, "counts", s))
# 10 categories
t = before.copy(); t["sex"] = pd.Categorical(t["sex"], categories=["male", "female", "other"]); t["entry_kind"] = pd.Categorical(t["entry_kind"], categories=["maternal_birth", "immigrant_cohort", "incumbent", "realized_opener"])
if not m.outside_counts(m.admit(t, year, laws), year).equals(base): wrong.append((10, "categories"))
for text in ("str", "string"):
    t = before.astype({"sex": text, "entry_kind": text})
    if not m.outside_counts(m.admit(t, year, laws), year).equals(base): wrong.append((10, text))
# 11 edges
for n in range(0, 2):
    t = before.iloc[:n]; want(11, n, code(m.admit, t, year, laws), "ok"); o = m.admit(t, year, laws); want(11, n, code(m.outside_counts, o, year), "ok")
    if set(o[list(T.ROSTER["admitted"])].dtypes.astype(str)) != {"bool"}: wrong.append((11, "types", n))
for y in (1900, 2200): want(11, y, code(m.admit, T.roster(y, T.arrival(1, y, 0)), y, laws), "ok")
want(11, "empty bare", code(m.admit, pd.DataFrame(columns=["person_id", "year", "birth_year", "age", "entry_kind"]), year, laws), "ok")
want(11, "two unlike bad ids", {code(m.admit, before.assign(person_id=pd.Series(p, dtype=object)), year, laws) for p in ([1, -2, 3.0, 4], [1, 3.0, -2, 4])} .__str__(), "{'NOT_A_PERSON'}")
# 15 pickles and messages
if pickle.loads(pickle.dumps(m.CLOSED)) is not m.CLOSED or copy.deepcopy(m.CLOSED) is not m.CLOSED: wrong.append((15, "CLOSED isn't one"))
r = pickle.loads(pickle.dumps(T.rule(18))); 
if r != T.rule(18): wrong.append((15, "rule pickle"))
import time
N = 50_000; big = pd.concat([before] * (N // 4), ignore_index=True); big["person_id"] = np.arange(len(big)); s = time.process_time(); o = m.admit(big, year, laws); e = time.process_time(); m.outside_counts(o, year); f = time.process_time()
print(f"tried {tried}; {len(wrong)} wrong; admit of {len(big)} rows {e - s:.2f} s, counts {f - e:.2f} s")
for w in wrong[:25]: print(w)
