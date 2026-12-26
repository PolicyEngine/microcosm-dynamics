"""Made-up people worked out a second way, and odd inputs."""
import random
import sys
from collections import Counter
from datetime import date, timedelta
from fractions import Fraction

import numpy as np
import pandas as pd

sys.path.insert(0, "tests/joined")
import test_opening_records as t

ASK = {"law": t.LAW, "increases": t.TWO}
FULL_AGE = [(1960, 804), (1959, 802), (1958, 800), (1957, 798), (1956, 796), (1955, 794), (1943, 792), (1942, 790), (1941, 788), (1940, 786), (1939, 784), (1938, 782), (0, 780)]
CREDIT = [(1943, "0.08"), (1941, "0.075"), (1939, "0.07"), (1937, "0.065"), (1935, "0.06"), (1933, "0.055"), (1931, "0.05"), (1929, "0.045"), (1927, "0.04"), (1925, "0.035"), (1917, "0.03"), (0, "0.01")]


def of(table, year):
    return next(value for first, value in table if year >= first)


def answer(function, *arguments, **named):
    try:
        return "fine", function(*arguments, **named)
    except t.JoinedRunError as error:
        return error.code, None
    except Exception as error:
        return f"BARE {type(error).__name__}: {str(error)[:80]}", None


def cut(dimes, tenths):
    for each in tenths:
        dimes = dimes * (1000 + each) // 1000
    return dimes


def largest(goal, enough):
    low, high = 0, goal + 1
    while high - low > 1:
        middle = (low + high) // 2
        low, high = (middle, high) if enough(middle) else (low, middle)
    return low


def plus(month, more):
    year, number = divmod(month[0] * 12 + month[1] - 1 + more, 12)
    return year, number + 1


# 1. Drawn people, worked out with dates and whole numbers alone.
draw = random.Random(778)
tenths = {y: draw.choice([0, 0, 1, 13, 25, 59, 87, 112, 200]) for y in range(1983, 2027)}
increases = {y: v / 10 for y, v in tenths.items()}
people, right = [], []
for _ in range(3000):
    kind = draw.choice(["retired", "retired", "disabled", "converted"])
    day, month = draw.choice([1, 2, 3, 28]), draw.choice([1, 1, 2, 6, 11, 12])
    dimes = draw.randint(1, 45_000)
    if kind == "retired":
        born = date(draw.randint(1919, 1962), month, day)
        reached = born - timedelta(days=1)
        months = draw.choice([744, 745, 750, 768, 779, 780, 781, 792, 803, 804, 805, 816, 840, 841, 900])
        begins = plus((reached.year, reached.month), months)
        turned = date(born.year + 62, month, day) - timedelta(days=1)
        if turned > date(*begins, 1) or reached.year + 62 > 2024:
            continue
        full_age = of(FULL_AGE, reached.year)
        early, late = max(0, full_age - months), max(0, min(months, 840) - full_age)
        factor = 1 - Fraction(5, 900) * min(early, 36) - Fraction(5, 1200) * max(0, early - 36)
        factor += late * Fraction(of(CREDIT, reached.year)) / 12
        who = t.retired((born.year, month, day), months, dimes / 10, float(factor))
        first, cohort = reached.year + 62, reached.year
        begins = min(begins, (2024, 11))
        told = [first, None, begins, early, late, None]
        if first < 1983:
            told = "eligible_before_1983"
    else:
        born = date(draw.randint(1919, 1957) if kind == "converted" else draw.randint(1959, 2000), month, day)
        award = (draw.randint(max(1975, born.year + 20), min(born.year + 65, 2024)), draw.randint(1, 12))
        begins = min(award, (2024, 11))
        reached = born - timedelta(days=1)
        first = min(plus(begins, -5)[0], reached.year + 62)
        make = t.converted if kind == "converted" else t.disabled
        who = make((born.year, month, day), award, dimes / 10)
        told = [first, None, begins, 0, 0, begins]
        if kind == "disabled" and begins < (1980, 7):
            told = "disabled_before_july_1980"
        elif first < 1983:
            told = "eligible_before_1983"
    if isinstance(told, list):
        before = [tenths[y] for y in range(first, 2024)]
        told[1] = largest(dimes, lambda d: cut(d, before) <= dimes)
        pay = None
        if kind != "retired":
            wages = [Fraction(t.LAW.nawi[y]) for y in (first - 2, 1977)]
            one, two = (int(v * wages[0] / wages[1] + Fraction(1, 2)) for v in (180, 1085))
            def pays(a):
                return (90 * min(a, one) + 32 * max(0, min(a, two) - one) + 15 * max(0, a - two)) // 10
            pay = 0 if told[1] == 0 else largest(60_000, lambda a: pays(a) < told[1]) + 1
        told.append(pay)
    people.append(who)
    right.append(told)
found = t.opened(*people, increases=increases)
got = {}
for row in found.records.astype("object").itertuples(index=False):
    when = lambda m: None if pd.isna(m) else (m // 12, m % 12 + 1)
    got[row.worker_id] = [row.eligibility_year, row.eligibility_dimes, when(row.first_month), row.reduction_months, row.credit_months, when(row.first_disability_month), None if pd.isna(row.aime) else row.aime]
got |= dict(zip(found.file_amounts["person_id"], found.file_amounts["reason"], strict=True))
wrong = [(n, got.get(n), r) for n, r in enumerate(right, 1) if got.get(n) != r]
print("worked out twice:", len(right), "people,", len(wrong), "differ", wrong[:4], Counter(r if isinstance(r, str) else "record" for r in right))

# 2. Two calls, and inputs that change afterwards.
given = t.tables([t.EARLY, t.LATE, t.disabled(t.MAY_1980, (2022, 9), 1667.0)])
mine = dict(t.TWO)
one = t.opening_records(*given, law=t.LAW, increases=mine)
kept = [part.copy(deep=True) for part in (one.records, one.file_amounts, one.counts)]
two = t.opening_records(*given, law=t.LAW, increases=mine)
for table in given:
    for column in table.columns:
        if str(table[column].dtype) in ("int64", "float64"):
            table.loc[:, column] = 7
mine.clear()
same = [a.equals(b) and a.equals(c) for a, b, c in zip(kept, (one.records, one.file_amounts, one.counts), (two.records, two.file_amounts, two.counts), strict=True)]
print("same after a second call and after changes:", same)

# 3. Tables of odd kinds.
base = t.tables([t.EARLY | {"cut": False}, t.LATE, t.disabled(t.MAY_1980, (2022, 9), 1667.0)])
first, roster, awards = base
right = t.opening_records(*base, **ASK).records
nobody = [table.iloc[:0] for table in base]
for name, tables in {
    "columns in another order": [part[part.columns[::-1]] for part in base],
    "one label three times": [part.set_axis([5] * len(part)) for part in base],
    "labels in two steps": [part.set_axis(pd.MultiIndex.from_product([["a"], range(len(part))])) for part in base],
    "nobody": nobody,
    "nobody but an award": [nobody[0], nobody[1], awards],
    "a cut twice": [pd.concat([first, first[["cut_by_earnings_test"]]], axis=1), roster, awards],
    "kinds in groups": [first.astype({"worker_type": "category"}), roster, awards],
    "awards that can lack": [first, roster, awards.astype("Int64")],
    "awards as floats": [first, roster, awards.astype("float64")],
    "awards narrow": [first, roster, awards.astype({"award_month": "int32"})],
    "awards as an index": [first, roster, awards.set_index("person_id")],
    "award year narrow": [first, roster.astype({"di_award_year": "Int16"}), awards],
    "award year as a float": [first, roster.astype({"di_award_year": "float64"}), awards],
    "ids of yes and no": [first.astype({"person_id": "bool"}), roster, awards],
    "weight unknown": [first.assign(weight=[100.1, float("nan"), 100.1]), roster, awards],
    "minus zero": [first.assign(monthly_disability=first["monthly_disability"] * 1.0 - 0.0), roster, awards],
}.items():
    code, out = answer(t.opening_records, *tables, **ASK)
    print(" ", name + ":", code, "" if out is None else ("same" if out.records.equals(right) else f"{len(out.records)} records"))

# 4. Increases of odd kinds.
series = pd.Series(t.TWO)
for name, given in {
    "narrow": pd.Series(t.TWO, dtype="int8"), "floats": series.astype("float64"),
    "can lack": series.astype("Int64"), "float years": {float(y): v for y, v in t.TWO.items()},
    "NumPy years": {np.int16(y): np.int8(v) for y, v in t.TWO.items()},
    "a year twice": pd.concat([series, series.loc[[2015]]]), "text years": {str(y): v for y, v in t.TWO.items()},
    "one unknown": series.astype("Int64").mask(series.index == 2015), "one yes": t.TWO | {2015: True},
    "a share": t.TWO | {2015: 0.028}, "below zero": t.TWO | {2015: -1}, "a table": series.to_frame(),
    "narrow parts": t.TWO | {y: Fraction(np.int8(2), np.int8(1)) for y in range(2010, 2024)},
}.items():
    code, out = answer(t.opening_records, *base, law=t.LAW, increases=given)
    print("  increases,", name + ":", code, "" if out is None else out.records.equals(right))

# 5. Records in NumPy's narrow types, and the way there and back for a disability.
early, late, ill = (right.iloc[n].to_dict() for n in range(3))
narrow = early | {"eligibility_year": np.int16(2011), "eligibility_dimes": np.int16(15466), "reduction_months": np.int8(36), "credit_months": np.uint8(0)}
print("narrow record:", t.most_below(narrow, np.float64(0.8), np.int16(2024), **ASK))
narrow = ill | {"eligibility_dimes": np.int16(16024), "aime": np.int16(3246), "first_disability_month": np.int16(ill["first_disability_month"])}
# 1,602.50 raised twice by 2 percent is 1,667.10; then 1,700.442 against 1,700.
print("narrow, disabled:", t.most_below(narrow, True + 0, 2024, **ASK), t.most_below(narrow, 1, 2025, **ASK))
print("factor yes:", answer(t.most_below, ill, True, 2024, **ASK)[0], "| fraction of narrow parts:", t.most_below(early, Fraction(np.int8(4), np.int8(5)), 2024, **ASK))
print("a row as a tuple:", answer(t.most_below, next(right.itertuples()), 0.8, 2024, **ASK)[0])
for bends in ((np.int16(1000), np.int16(6000)), [1000, 6000], (1000.0, 6000.0), (True, 6000), (0, 6000), (1000, 1000)):
    print("  bends", bends, answer(t.average_pay_behind, 900, bends)[0])
print("first eligible, yes:", answer(t.eligibility_amount, 100, True, t.TWO)[0], "year 1900:", answer(t.eligibility_amount, 100, 1900, t.TWO)[0])

found = t.opened(t.disabled((1950, 5, 2), (2020, 6), 1500.0), t.retired((1950, 3, 2), 852, 1000.0, 1.32))
print("award at 70, claim at 71:", found.records[["eligibility_year", "first_month", "credit_months"]].to_numpy().tolist())
