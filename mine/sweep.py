"""The 16 kinds of fault, tried on abroad_paid.py."""
from collections import Counter
import numpy as np, pandas as pd
from dataclasses import replace
from tests.joined import test_abroad_paid as t
from populace_dynamics.joined.abroad_paid import *
from populace_dynamics.joined.yearly_table import empty_rows
from populace_dynamics.joined.lives_book import Book

def tried(name, f):
    try:
        out = f()
        out = out.shape if isinstance(out, pd.DataFrame) else out
        print(f"{name}: gave {str(out)[:90]}")
    except Exception as e:
        print(f"{name}: {type(e).__name__} {str(e)[:110]}")

payments, months, book = t.three_who_leave()
split = split_abroad(payments, months, book)
h, a = split.here, split.abroad
ask, abroad = t.zoe_asks()
for v in (True, 1.0, "1", None, float("nan"), pd.NA, -1, np.int16(4), np.timedelta64(4)):
    tried(f"1 id {v!r}", lambda: abroad.new(v, "claim", 24400))
for v in (True, 24400.0, "24400", None, np.int16(24400), np.timedelta64(24400)):
    tried(f"2/3 month {v!r}", lambda: abroad.new(4, "claim", v))
for v in (True, 2030.0, "2030", None, np.int16(2030), np.datetime64("2030")):
    tried(f"3 year {v!r}", lambda: abroad_list(book, v, a, here=h))
    tried(f"3 january {v!r}", lambda: abroad.january({"worker_id": 1}, v))
for name in ("person_id", "worker_id"):
    tried(f"1 {name} float", lambda: split_abroad(payments.assign(**{name: 1.0}), months, book))
    tried(f"1 {name} text", lambda: split_abroad(payments.assign(**{name: "1"}), months, book))
tried("1 row twice", lambda: split_abroad(pd.concat([payments, payments[:1]]), months, book))
tried("1 month twice", lambda: split_abroad(payments, pd.concat([months, months[:1]]), book))
tried("4 people nan", lambda: split_abroad(payments, months.assign(people=np.nan), book))
def _later():
    b = t.the_five(); r = RecordsAbroad(t.Later(b, {4: 900}), b); b.people["departure_month"] = pd.array([None]*5, dtype="Int64")
    return r.new(4, "claim", 24400+300)
tried("8 book changed later", _later)
def _touched():
    b = t.the_five(); r = RecordsAbroad(t.Later(b, {4: 900}), b); r.new(4, "claim", 24700); x = r.touched(); x["person_id"] = 9
    return r.touched().values.tolist()
tried("8 touched is a copy", _touched)
none = empty_rows("payments"); nomonths = empty_rows("record_months")
tried("11 nothing at all", lambda: split_abroad(none, nomonths, book).abroad)
tried("11 no payments, months stay", lambda: split_abroad(none, months, book).record_months["people"].sum())
tried("11 list without a row", lambda: abroad_list(book, 2030, none, here=none).values.tolist())
tried("11 years without a row", lambda: abroad_years(none, unknown_kind="retirement"))
nobody = t.book_of({})
tried("11 nobody in the book", lambda: abroad_list(nobody, 2030, none, here=none))
tried("11 as_if_here nobody", lambda: len(as_if_here(nobody).people))
tried("11 touched nobody", lambda: counts(RecordsAbroad(ask, nobody).touched(), nobody))
for left in ((2029, 12), (2030, 1), (2030, 12), (2031, 1)):
    b = t.book_of({1: t.who(leaves=left)})
    s = split_abroad(t.table("payments", t.paid_rows(t.THREE_YEARS, 1, 1, 100)), t.table("record_months", t.on_record(t.THREE_YEARS, 1, 1)), b)
    print("11 leaves", left, t.dollars(s.here, 1), t.dollars(s.abroad, 1), [t.listed(b, y, s) for y in (2029, 2030, 2031)])
for born in ((2030, 1, 1), (2030, 12, 31), (1930, 1, 1)):
    b = t.book_of({1: t.who(born=born, plan=None, leaves=(2030, 12), first_year=min(2030, max(born[0], 2024))), 2: t.who()})
    tried(f"11 born {born}", lambda: abroad_list(b, 2030, none, here=none)["age"].tolist())
class Count:
    def __init__(s): s.n = Counter()
    def new(s, *x): s.n["new"] += 1; return "pay_unknown"
    def if_claimed(s, *x): s.n["if"] += 1; return "pay_unknown"
    def january(s, row, y): s.n["jan"] += 1; return row
    def up_to(s, m): s.n["up"] += 1; return s
c = Count(); r = RecordsAbroad(c, t.the_five())
r.new(4, "claim", 24700); r.if_claimed(4, 24700); r.january({"worker_id": 1}, 2029); r.january({"worker_id": 1}, 2030)
print("12 asked", dict(c.n))
for name, f in {
    "15 payments None": lambda: split_abroad(None, months, book),
    "15 months None": lambda: split_abroad(payments, None, book),
    "15 swapped": lambda: split_abroad(months, payments, book),
    "15 book None": lambda: split_abroad(payments, months, None),
    "15 touched None": lambda: counts(None, book),
    "15 list abroad None": lambda: abroad_list(book, 2030, None, here=h),
    "15 list here None": lambda: abroad_list(book, 2030, a, here=None),
    "15 years None": lambda: abroad_years(None, unknown_kind="retirement"),
    "14 here left out": lambda: abroad_list(book, 2030, a),
    "14 kind left out": lambda: abroad_years(a),
}.items(): tried(name, f)
