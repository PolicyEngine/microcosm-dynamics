"""Odd cells and types for made-up people: which errors have no name?"""
import sys
from collections import Counter
from fractions import Fraction

import numpy as np
import pandas as pd

sys.path.insert(0, "tests/joined")
import test_opening_records as t

E = t.JoinedRunError
ASK = {"law": t.LAW, "increases": t.TWO}


def answer(function, *arguments, **named):
    try:
        return function(*arguments, **named), "fine"
    except E as error:
        return None, error.code
    except Exception as error:
        return None, f"BARE {type(error).__name__}: {str(error)[:70]}"


def rows(found):
    parts = (found.records, found.file_amounts, found.counts)
    return [part.astype("object").where(part.notna(), None).to_dict("list") for part in parts]


people = [
    t.EARLY, t.LATE, t.MOVED, t.disabled(t.MAY_1980, (2022, 9), 1667.0),
    t.converted((1957, 8, 2), (2015, 3), 1500.0),
    t.person("retirement_before_62", (1970, 3, 2), own=700.0),
    t.person("none", (1980, 1, 2)),
]
base = t.tables(people)
right = rows(t.opening_records(*base, **ASK))
NAMES = ("first", "roster", "awards")

# 1. One odd cell in each column and row.
odd = [None, pd.NA, np.nan, np.inf, -np.inf, -1, 0, 1, 2024, 2025, 1.5, 200000, "", " ", "x", True, False]
bare, passed = Counter(), {}
for number, name in enumerate(NAMES):
    table = base[number]
    for column in table.columns:
        for row in range(len(table)):
            for value in odd:
                wrong = table.copy()
                kind = wrong[column].dtype
                try:
                    cells = wrong[column].tolist()
                    cells[row] = value
                    wrong[column] = pd.array(cells, dtype=kind) if str(kind) != "object" else pd.Series(cells, dtype="object")
                except Exception:
                    continue
                if wrong[column].equals(table[column]):
                    continue
                given = [*base]
                given[number] = wrong
                found, code = answer(t.opening_records, *given, **ASK)
                if code.startswith("BARE"):
                    bare[f"{name}.{column}={value!r} {code}"] += 1
                elif code == "fine":
                    same = rows(found) == right
                    passed.setdefault((name, column, "same" if same else "OTHER"), set()).add((row + 1, repr(value)))
print("cells, errors without a name:", dict(bare) or "none")
for (name, column, how), cases in passed.items():
    if name != "roster" or how == "OTHER" or column.startswith(("di_", "claim")):
        print(" passes,", how, name, column, sorted(cases)[:9], len(cases))

# 2. Each column in another type.
bare, fine = Counter(), []
for number, name in enumerate(NAMES):
    for column in base[number].columns:
        for kind in ("object", "float64", "Int64", "string", "category", "boolean", "bool", "int32"):
            try:
                wrong = base[number].astype({column: kind})
            except Exception:
                continue
            if str(wrong[column].dtype) == str(base[number][column].dtype):
                continue
            given = [*base]
            given[number] = wrong
            found, code = answer(t.opening_records, *given, **ASK)
            if code.startswith("BARE"):
                bare[f"{name}.{column} as {kind} {code}"] += 1
            elif code == "fine":
                fine.append((name, column, kind, rows(found) == right))
print("types, errors without a name:", dict(bare) or "none")
print("types that pass:", [f for f in fine if not f[3]] or "all with the same answer", len(fine))

# 3. Odd cells of a record for most_below.
bare = Counter()
opened = t.opening_records(*base, **ASK).records
cells = [None, pd.NA, np.nan, np.inf, pd.NaT, -1, 0, 1, 12, 61, 72, 84, 1.5, "", "x", True, np.int16(36), np.int8(1), np.float32(2), np.ma.masked, np.timedelta64(3, "M"), Fraction(3, 2), [1], (), {}, 1900, 1982, 2024, 24000, 24300, 200000]
factors = [None, 0.8, 1, 1.32, 0.7, True, "1", np.nan, np.float32(0.8), Fraction(4, 5), Fraction(np.int16(4), np.int16(5)), np.array([1.0])]
more = t.TWO | dict.fromkeys(range(1951, 1983), 2)
seen = Counter()
for _, record in opened.iterrows():
    row = record.to_dict()
    for column in row:
        for value in cells:
            for factor in (0.8, 1, 1.32):
                found, code = answer(t.most_below, row | {column: value}, factor, 2024, law=t.LAW, increases=more)
                seen[code] += 1
                if code.startswith("BARE"):
                    bare[f"{column}={value!r} {code}"] += 1
                elif found is not None and found <= 0:
                    bare[f"{column}={value!r} below zero"] += 1
    for factor in factors:
        code = answer(t.most_below, row, factor, 2024, law=t.LAW, increases=more)[1]
        if code.startswith("BARE"):
            bare[f"factor={factor!r} {code}"] += 1
    for year in (None, 2023, 2024.0, np.int16(2026), np.nan, "2024", True, 2150):
        code = answer(t.most_below, row, 1, year, law=t.LAW, increases=more)[1]
        if code.startswith("BARE"):
            bare[f"year={year!r} {code}"] += 1
print("records, errors without a name:", dict(bare) or "none")
print(" codes:", dict(seen))

# 4. The small functions.
bare = Counter()
values = [None, 0, 10, -1, 1.5, 0.05, np.nan, np.inf, "10", True, np.int16(3000), np.float32(2.5), pd.NA, [1], np.ma.masked, np.array(2), np.array([2]), Fraction(5, 2), np.timedelta64(2, "D"), pd.Series([2, 3]), pd.Series([2, 3], index=[5, 5]), {}, set(), b"12", "12", iter([2]), (x for x in (2,)), range(3), np.ma.array([2, 3], mask=[0, 1])]
for value in values:
    for name, call in {
        "raised amount": lambda v: t.raised(v, [2]),
        "raised percents": lambda v: t.raised(10, v),
        "raised percent": lambda v: t.raised(10, [v]),
        "full": lambda v: t.eligibility_amount(v, 2020, t.TWO),
        "year": lambda v: t.eligibility_amount(10, v, t.TWO),
        "increases": lambda v: t.eligibility_amount(10, 2020, v),
        "one increase": lambda v: t.eligibility_amount(10, 2023, {2023: v}),
        "increases of all": lambda v: t.opening_records(*base, law=t.LAW, increases=v),
        "one of all": lambda v: t.opening_records(*base, law=t.LAW, increases=t.TWO | {2023: v}),
        "law": lambda v: t.opening_records(*base, law=v, increases=t.TWO),
        "pay": lambda v: t.average_pay_behind(v, (1000, 6000)),
        "bends": lambda v: t.average_pay_behind(10, v),
        "bend": lambda v: t.average_pay_behind(10, (1000, v)),
    }.items():
        code = answer(call, value)[1]
        if code.startswith("BARE"):
            bare[f"{name}={type(value).__name__} {code}"] += 1
print("functions, errors without a name:", dict(bare) or "none")
series = pd.Series(t.TWO)
print("increases as a shuffled column:", rows(t.opening_records(*base, law=t.LAW, increases=series.sample(frac=1, random_state=1))) == right)

# 5. Cases that nobody has settled.
def told(*who, **more):
    found, code = answer(t.opened, *who, **more)
    if found is None:
        return code
    keep = ["kind", "eligibility_year", "first_month", "credit_months"]
    counts = found.counts[found.counts["people"] > 0].set_index("what")["people"].to_dict()
    return found.records[keep].to_numpy().tolist(), found.file_amounts["reason"].tolist(), counts


print("award at 70:", told(t.disabled((1950, 5, 2), (2020, 6), 1500.0)))
print("converted at 41:", told(t.converted((1980, 5, 2), (2015, 3), 1500.0, year=2021)))
print("converted, award at 63:", told(t.converted((1957, 8, 2), (2020, 9), 1500.0)))
print("disabled, award at 63:", told(t.disabled((1960, 5, 2), (2023, 6), 1500.0)))
print("nothing after the earnings test:", told(t.person("none", (1960, 3, 2), cut=True)))
print("claim at 75:", told(t.retired((1943, 3, 2), 900, 1000.0, 1.32)))
print("claim in 2032:", told(t.retired((1962, 12, 2), 840, 1000.0, 1.24)))
first, roster, awards = t.tables([t.disabled(t.MAY_1980, (2022, 9), 1667.0)])
roster["di_entitled"] = False
print("disabled, but not in the roster:", answer(t.opening_records, first, roster, awards, **ASK)[1])
