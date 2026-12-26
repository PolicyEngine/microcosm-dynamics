"""Cases worked out by hand first; each line says what should come out."""
import sys
from collections import OrderedDict
from dataclasses import replace
from datetime import date
from decimal import Decimal
from fractions import Fraction
from types import MappingProxyType

import numpy as np
import pandas as pd

sys.path.insert(0, "tests/open_population")
import test_entrant_histories as h
import test_own_children as c
from populace_dynamics.open_population import entrant_histories as eh
from populace_dynamics.open_population import own_children as oc

good = bad = 0


def check(name, call, want):
    global good, bad
    try:
        got = call()
    except Exception as error:
        got = type(error).__name__
    if got == want:
        good += 1
    else:
        bad += 1
        print("DIFFERS", name, "want", want, "got", str(got)[:200])


NO = "InvalidOwnChildrenInput"


def refused(persons, ages):
    try:
        oc.count_own_children(persons, ages, c.PARENT_ONLY)
    except (oc.InvalidOwnChildrenInput, oc.InvalidHousehold):
        return True


# Household Y: mother 30, one child. Household Z: mother 40, two children.
counts, table = c.two_numbered_homes()
want = {31: 1, 32: 0, 33: 2, 34: 0, 35: 0}


def seed(some, base=counts):
    return dict(oc.own_children_seed(base, some).parity)


check("plain", lambda: seed(table), want)
check("twice", lambda: seed(table) == seed(table), True)
check("reversed", lambda: seed(table.iloc[::-1]), want)
check("index of ones", lambda: seed(table.set_axis([1] * 5)), want)
check("one more column", lambda: seed(table.assign(more="x")), want)
check("columns in another order", lambda: seed(table[table.columns[::-1]]), want)
check("one woman", lambda: seed(table.iloc[[2]]), {33: 2})
check("nobody", lambda: seed(table.iloc[:0]), {})
check("nobody, no types", lambda: seed(pd.DataFrame({"household": [], "person_number": [], "person_id": []})), {})
check("no ids", lambda: seed(table.assign(person_id=pd.array([None] * 5, "Int64"))), {})
for name, cells in {
    "decimal": [Decimal(0), 0, 1, 1, 1],
    "text beside numbers": ["0", 0, 1, 1, 1],
    "bytes": [b"0"] * 5,
    "dates": [date(2000, 1, 1)] * 5,
    "NaT": [pd.NaT, 0, 1, 1, 1],
    "complex": [0j, 0, 1, 1, 1],
    "blank": [" "] * 5,
    "0-d array": [np.array(0), 0, 1, 1, 1],
}.items():
    for column in ("household", "person_number"):
        held = np.empty(5, dtype=object)
        for place, cell in enumerate(cells):
            held[place] = cell
        check(f"{name} in {column}", lambda: seed(table.assign(**{column: held})), NO)
for dtype in ("bool", "boolean", "float64", "Float64", "timedelta64[ns]"):
    check(f"household as {dtype}", lambda: seed(table.assign(household=pd.Series([0, 0, 1, 1, 1]).astype(dtype))), NO)
texts = dict.fromkeys(("household", "person_number"), str)
text_counts = replace(counts, people=counts.people.astype(texts))
for dtype in (object, "str", "string", "category"):
    some = table.astype(texts).astype(dict.fromkeys(texts, dtype))
    check(f"text as {dtype}", lambda: seed(some, text_counts), want)
    check(f"text as {dtype} on numbers", lambda: seed(some), NO)
for text in ("1\0", "\0" + "1", "1\0x", "\0"):
    cells = ["0", "0", text, "1", "1"]
    check(f"NUL {text!r}", lambda: seed(table.astype(texts).assign(household=cells), text_counts), NO)
    p, a = c.people_of("Y0 R F30 1 Y1 C F3 1")
    p["household"] = ["Y", "Y" + text]
    check(f"survey NUL {text!r}", lambda: refused(p, a), True)
# What the caller changes afterwards.
p, a = c.people_of("Y0 R F30 1 Y1 C F3 1")
a = a.copy()
one = oc.count_own_children(p, a, c.PARENT_ONLY)
before, held = one.people.copy(), p.copy()
p.loc[0, "household"], p.loc[0, "person_weight"], a[1] = "Q", 9.0, -1
check("the caller's change", lambda: one.people.equals(before), True)
again = oc.count_own_children(held, [30, 3], c.PARENT_ONLY)
check("the same again", lambda: again.people.equals(before), True)
# Limits: 49 counts, 50 doesn't; 15 years make a mother, 14 don't.
check("49", lambda: c.known(c.count("A1 R F49 1 A2 C F34 1 A3 C F35 1")), {"A1": 1, "A2": 0, "A3": 0})
check("50", lambda: c.known(c.count("A1 R F50 1 A2 C F14 1")), {"A2": 0})

# Born in 1988, 21 in 2009 (on 1 January: in 2008). In June 2020 the quarters
# needed are the years after that and before 2020: 10, or 11 for 1 January.
# Pay gives 4 quarters a year and 2 by June.
REF = "EntrantHistoryRefused"
JUNE, FULLY = h.JUNE_2020, h.FULLY


def person(entry, births=(date(1988, 2, 2),), **facts):
    facts = {"disability_periods": (), **facts}
    return h.immigrant(1, 1, entry, "naturalized", birth_dates=births, **facts)


YES, NOT, UNK = ("insured", None), ("not_insured", None), ("refused", h.EARNINGS)
check("2017: 14 of 10", lambda: h.both(person(2017)), (YES, YES))
check("2018: 10 of 10", lambda: h.both(person(2018)), (YES, YES))
check("2019: 6 of 10", lambda: h.both(person(2019)), (UNK, NOT))
new_year = (date(1988, 1, 1),)
check("2018, 1 January: 10 of 11", lambda: h.both(person(2018, new_year)), (UNK, NOT))
either = (date(1988, 1, 1), date(1988, 1, 2))
check("2018, either day", lambda: h.both(person(2018, either)), (UNK, ("refused", "birth_date_unknown")))


def read(frame, **given):
    history = {"pay": {}, "months": {1: {FULLY: (JUNE,)}}, "birth_dates": {}, **given}
    return eh.entrants_from_roster(frame, **history)


row = h.roster_row(1, citizenship="naturalized")
pay = h.wages(2015, 2020)
check("an ordered dict", lambda: read(row, pay=OrderedDict({1: pay})) == read(row, pay={1: pay}), True)
check("a read-only dict", lambda: read(row, pay=MappingProxyType({1: pay})) == read(row, pay={1: pay}), True)
incumbent = pd.concat([row, h.roster_row(2, entry_kind="incumbent")])
for name in ("pay", "months", "birth_dates"):
    for key in (2, 3, -1):
        value = {"pay": pay, "months": {FULLY: (JUNE,)}, "birth_dates": (date(1980, 2, 2),)}[name]
        months = {1: {FULLY: (JUNE,)}}
        given = {name: {**(months if name == "months" else {}), key: value}}
        check(f"{name} of {key}", lambda: read(incumbent, **given), REF)
mine = dict(pay)
got = read(row, pay={1: mine})
mine.clear()
check("pay cleared afterwards", lambda: sorted(got[0].pay), list(range(2015, 2021)))
frame = pd.concat([h.roster_row(9), h.roster_row(1), h.roster_row(4)])
same = frame.copy(deep=True)
months = {key: {FULLY: (JUNE,)} for key in (1, 4, 9)}
check("sorted by ID", lambda: [one.person_id for one in read(frame, months=months)], [1, 4, 9])
check("frame untouched", lambda: frame.equals(same), True)
# Domains. Ana is insured under zero.
known = replace(h.ANA, disability_periods=())
yes = eh.compare((known,), (FULLY,), zero_id=h.ZERO)


def claim(frame, answers=yes, month=JUNE, convention="zero"):
    got = eh.domains(frame, answers, month, convention=convention)
    return dict(zip(got["person_id"].tolist(), got["claiming"].tolist()))


some = {1: "insured", 4: "excluded", 9: "excluded"}
check("domains", lambda: claim(frame), some)
check("domains, other order", lambda: claim(frame.iloc[::-1]), some)
check("domains, twice", lambda: claim(frame) == claim(frame), True)
check("another month of that year", lambda: claim(frame, month=date(2020, 7, 1)), dict.fromkeys(some, "excluded"))
ANS = yes.answers


def ids(*cells):
    parts = pd.concat([ANS] * len(cells), ignore_index=True)
    held = [cell for cell in cells for _ in range(len(ANS))]
    return replace(yes, answers=parts.assign(person_id=pd.Series(held, dtype=object)))


check("False in the answers", lambda: claim(frame, ids(False)), REF)
check("1 and 1.0 in the answers", lambda: claim(frame, ids(1, 1.0)), REF)
check("1 and 4 in the answers", lambda: claim(frame, ids(1, 4)), {1: "insured", 4: "insured", 9: "excluded"})
check("no answers", lambda: claim(frame, replace(yes, answers=ANS.iloc[:0])), dict.fromkeys(some, "excluded"))
# Facts of a row, by both readers. A year may be a whole float or an integer
# of any type, and anything missing is open.
birth = {"entry_kind": h.BIRTH, "birth_year": 2000, "entry_year": 2000}
for label, facts, wanted in (
    ("whole floats", {"birth_year": 2000.0, "entry_year": 2000.0}, "ok"),
    ("small types", {"birth_year": np.int16(2000), "entry_year": np.uint16(2000)}, "ok"),
    ("NaT", {"entry_year": pd.NaT}, "ok"),
    ("decimal missing", {"entry_year": Decimal("nan")}, "ok"),
    ("NumPy text", {"citizenship": np.str_("citizen_by_birth")}, "ok"),
    ("infinite", {"entry_year": float("inf")}, REF),
    ("a list", {"citizenship": ["citizen_by_birth"]}, REF),
    ("empty text", {"citizenship": ""}, REF),
    ("capitals", {"citizenship": "Citizen_by_birth"}, REF),
    ("a NUL", {"citizenship": "citizen_by_birth\0"}, REF),
    ("one year late", {"entry_year": 2001}, REF),
    ("one year early", {"entry_year": 1999}, REF),
    ("NumPy True", {"birth_year": np.True_}, REF),
    ("a date", {"birth_year": date(2000, 1, 1)}, REF),
):
    line = h.roster_row(1, **{**birth, **{k: "?" for k in facts}}).astype(object)
    for key, value in facts.items():
        line.at[0, key] = value
    late = {"months": {1: {FULLY: (h.JUNE_2027,)}}}
    check(f"reader, {label}", lambda: (read(line, **late), "ok")[1], wanted)
    check(f"domains, {label}", lambda: (claim(line), "ok")[1], wanted)
entry = h.roster_row(1, birth_year=2015)
check("an immigrant who enters in the birth year", lambda: (read(entry), claim(entry), "ok")[2], "ok")
print("CASES", good, "as worked out,", bad, "differ")
sys.exit(bool(bad))
