"""Kinds of values, limits and two calls in a row."""
import copy, itertools, random
import numpy as np, pandas as pd
from tests.joined import test_lives_book as T
from populace_dynamics.joined import lives_book as L
def say(name, call):
    try: out = call()
    except Exception as e: out = f"{type(e).__name__} {getattr(e, 'code', '')} {str(e)[:90]}"
    print(f"{name}: {str(out)[:170]}")
b = lambda: copy.deepcopy(B)
B = T.begun()
for v in (True, 2.0, "2", None, pd.NA, float("nan"), np.float64(2), np.bool_(True), np.timedelta64(2), " "):
    say(f"person {v!r}", lambda: b().add("death", 2025, v)); say(f"other {v!r}", lambda: b().add("divorce", 2025, 1, v)); say(f"month {v!r}", lambda: b().add("death", 2025, 2, month=v))
    say(f"through {v!r}", lambda: b().book(v).known_through)
want = b().add("death", 2025, 2)
for t in (np.int8, np.int16, np.uint8, np.int64, np.uint64):
    say(f"{t.__name__} person", lambda: b().add("death", 2025, t(2)) == want)
for t in (np.int16, np.uint16, np.int32):
    say(f"{t.__name__} year and month", lambda: (b().add("death", t(2025), 2) == want, b().add("death", 2025, 2, month=t(24_305)), L.drawn_month(t(10), "death", t(2025), 2, first=t(24_300), last=t(24_311)) == want, L.word(t(10), "death", t(2), year=t(2025)) == L.word(10, "death", 2, year=2025)))
rosters, book, eb = T.three_years()
say("keys", lambda: L.gives_back(book, {np.int16(2024 + i): r for i, r in enumerate(rosters)}))
for k in (2027.0, "2027", True, None): say(f"key {k!r}", lambda: L.gives_back(book, {k: rosters[-1]})); say(f"key {k!r} empty", lambda: L.gives_back(book, {k: rosters[-1].iloc[:0]}))
say("generator", lambda: L.gives_back(book, (r for r in rosters)))
one = eb.book(); d = one.digest(); one.people.loc[:, "weight"] = 1.0; one.events.drop(one.events.index, inplace=True); one.homes.loc[:, "household_id"] = 9
say("a changed book leaves the next one", lambda: eb.book().digest() == d == eb.book().digest())
kw = {n: getattr(book, n) for n in T.BOOKS}
for v in (np.int16(24335), np.int64(24335)): say(f"through {type(v).__name__}", lambda: L.Book(**kw, known_through=v).digest() == book.digest())
for v in (True, 24335.0, None, pd.NA, "24335"): say(f"known_through {v!r}", lambda: L.Book(**kw, known_through=v))
events = T.rows("events", (2025, None, "death", 2, None, "drawn"), (2025, None, "birth", 9, 5, "drawn"))
x = b(); got = x.add_rows(events); got["month"] = 1; events["person_id"] = 4
say("changed afterwards", lambda: x.add("death", 2025, 2))
say("same table twice", lambda: (x := b(), x.add_rows(events), x.add_rows(events)))
say("empty table", lambda: len(b().add_rows(events.iloc[:0])))
for name, evs in {
  "leaves and comes back in a year": [("departure", 2), ("arrival", 2)],
  "comes twice": [("arrival", 30), ("arrival", 30)],
  "dies and leaves": [("death", 5), ("departure", 5)],
  "marries the dead": [("death", 8), ("wedding", 4, 8)],
  "bigamy": [("wedding", 4, 8), ("wedding", 4, 7)],
  "a circle": [("wedding", 4, 8), ("wedding", 8, 7), ("wedding", 7, 4)],
  "mother is the child": [("birth", 9, 9)],
  "dead partner of a widow": [("death", 2), ("partner_death", 1)],
}.items():
    out = set()
    for order in itertools.permutations(evs):
        try: out.add(str(b().add_rows(T.rows("events", *((2025, None, k, p, *(o or [None]), "drawn") for k, p, *o in order)))["month"].isna().sum()) + " without")
        except Exception as e: out.add(getattr(e, "code", type(e).__name__))
    print(f"{name}: {out}")
for ids in (["p"], [None]): 
    say("no rosters", lambda: L.gives_back(book, []))
    break
# Exactly at the limits, with months given: recovery in April 2027.
c = 12 * 2027 + 3
for gap in (2, 3, 62, 63, 64):
    y, mo = divmod(c + gap, 12)
    say(f"award {gap} months after a recovery", lambda: T.one_man(("recovery", 2027, 4), ("award", y, mo + 1))[1][:2])
