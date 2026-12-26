"""Types, missing values, two calls, inputs that change afterwards."""
import sys
import numpy as np
import pandas as pd
sys.path.insert(0, ".")
import tests.joined.test_abroad_paid as t
from populace_dynamics.joined.abroad_paid import *
from populace_dynamics.joined.run_calendar import JoinedRunError


def code(f, *a, **k):
    try:
        out = f(*a, **k)
        return "ok " + type(out).__name__ + (" %d" % len(out) if hasattr(out, "__len__") else "")
    except JoinedRunError as e:
        return e.code
    except Exception as e:
        return "OTHER " + type(e).__name__ + " " + str(e)[:80]


p, m, b = t.three_who_leave()
s = split_abroad(p, m, b)
lst = lambda y: abroad_list(b, y, s.abroad, here=s.here)
for y in (np.int64(2030), np.int16(2030), True, "2030", None, pd.NA, 2030.0, np.float64(2030)):
    print("year", repr(y), code(lst, y))
for y in (np.int16(2030), np.int64(2030)):
    pd.testing.assert_frame_equal(lst(y), lst(2030))
r = RecordsAbroad(t.Later(b, {1: 1500, 3: 1200}), b)
for one in (np.int64(1), np.int32(1), True, None, pd.NA, 1.0, "1", -1):
    print("person", repr(one), code(r.new, one, "claim", np.int64(t.month((2031, 1)))))
print("touched", r.touched().values.tolist(), r.touched().dtypes.tolist())
for y in (np.int64(2030), np.int16(2029), True, None, 2030.0):
    print("january", repr(y), code(r.january, {"worker_id": np.int64(1)}, y))
r.january({"worker_id": 1}, 2031)
got = r.touched()
got.loc[:, "person_id"] = 77
print("touched", r.touched().values.tolist(), counts(r.touched(), b).values.tolist())
for name, wrong in {
    "person NA": p.assign(person_id=p.person_id.astype("Int64").mask(p.index == 0)),
    "person bool": p.assign(person_id=True),
    "lives NA": p.assign(lives_here=p.lives_here.astype("boolean").mask(p.index == 0)),
    "lives int": p.assign(lives_here=1),
    "weight nan": p.assign(weight=np.nan),
    "extra": p.assign(x=1),
    "twice": pd.concat([p, p[:1]]),
    "categorical law": p.assign(law=p.law.astype("category")),
    "empty": p[:0],
}.items():
    print(name, code(split_abroad, wrong, m, b), "|", code(abroad_years, wrong, unknown_kind="retirement"))
for name, wrong in {
    "people NA": m.assign(people=m.people.astype("Int64").mask(m.index == 0)),
    "month twice": pd.concat([m, m[:1]]),
    "people -1": m.assign(people=-1),
}.items():
    print(name, code(split_abroad, p, wrong, b))
# Two calls and changes afterwards.
a = split_abroad(p, m, b)
held = p.copy(), m.copy()
p.attrs["x"] = [1]
c = split_abroad(p, m, b)
c.abroad.attrs["rules"].append("z")
c.here.loc[:, "paid_cents"] = 0
c.record_months.loc[:, "people"] = 0
pd.testing.assert_frame_equal(p, held[0]); pd.testing.assert_frame_equal(m, held[1])
print(p.attrs, split_abroad(p, m, b).abroad.attrs)
for n in ("here", "abroad", "record_months"):
    pd.testing.assert_frame_equal(getattr(a, n), getattr(s, n)); pd.testing.assert_frame_equal(getattr(split_abroad(p, m, b), n), getattr(s, n))
one = as_if_here(b)
one.people.loc[:, "weight"] = 9.0
assert (b.people.weight == 1).all() and b.people.departure_month.notna().all()
print("frozen", code(setattr, s, "here", 1))
print("types done")
