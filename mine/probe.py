"""Cases worked out by hand; prints those that come out otherwise."""
import dataclasses, json, sys, tempfile
from decimal import Decimal
from pathlib import Path
sys.path.insert(0, "tests")
import conftest  # the stand-ins
import numpy as np, pandas as pd
from populace_dynamics import projected_deaths_check as p, disabled_worker_deaths_check as d
import test_disabled_worker_deaths_check as t
R, NA = t.invented_rates(), pd.NA
E = {"population_footing": "exact_age", "footing_2000": "exact_age"}
L = {"population_footing": "last_birthday", "footing_2000": "last_birthday"}
n = bad = 0
def case(name, want, call, *a, **k):
    global n, bad
    n += 1
    try:
        got = call(*a, **k)
        got = np.asarray(got, dtype=float).round(10).tolist()
    except p.DeathCheckRefused as e:
        got = (e.reason, e.cell)
    except Exception as e:
        got = (type(e).__name__, str(e)[:60])
    if repr(got) != repr(want):
        bad += 1
        print("  OTHER", name, "| got", repr(got)[:110], "| want", repr(want)[:90])
def rates(ages=(60,), pop=None, sex="male", **k): return d.death_rates(R, sex, ages, pop, **k)
def row(**k):
    out = [0.01] * 120
    for a, v in k.items(): out[int(a[1:])] = v
    return out
# rates by hand
case("study", [0.04, 0.05], rates, (59, 60))
case("0.05*0.03/0.02", [0.075], rates, (60,), row(a60=0.03), population_2000=row(a60=0.02), **L)
case("at most 1", [1.0], rates, (60,), row(a60=0.5), population_2000=row(a60=0.02), **L)
case("0 in 2000", ("population_missing", (2000, "male", 60)), rates, (60,), row(), population_2000=row(a60=0), **L)
# footings alone
for name, v in {"[None]": [None], "arr": np.array([None]), "0d": np.array(None), "NA": NA, "nan": np.nan, "0": 0, "False": False, "()": (), "bytes": b"exact_age", "Series": pd.Series([None]), "frame": pd.DataFrame(), "set": set(), "NaT": pd.NaT, "masked": np.ma.masked}.items():
    for f in E:
        case(f"{f}={name}", ("footing_not_named", f), rates, **{f: v})
        case(f"{f}={name} with chances", ("footing_not_named", f), rates, (60,), row(), **(E | {f: v}))
case("text alone", ("population_missing", ("male",)), rates, population_footing="exact_age")
case("empty text alone", ("population_missing", ("male",)), rates, footing_2000="")
case("empty table alone", ("population_missing", ("male",)), rates, population_2000=[])
case("chances are NA", ("population_missing", ("male",)), rates, (60,), NA, **E)
# labels
def s(index, values=None): return pd.Series(row()[: len(index)] if values is None else values, index=index)
own = {"population_2000": row(), **L}
refused = ("population_missing", ("male",))
for name, index, want in (
    ("range", pd.RangeIndex(61), [0.05]), ("backward", pd.RangeIndex(60, -1, -1), refused),
    ("uint8", pd.Index(np.arange(61, dtype="u1")), [0.05]), ("float32", pd.Index(np.arange(61, dtype="f4")), [0.05]),
    ("Int64", pd.Index(range(61), dtype="Int64"), [0.05]), ("arrow-like NA first", pd.Index([NA, *range(1, 61)], dtype="Int64"), refused),
    ("NA last", pd.Index([*range(60), NA], dtype="Int64"), refused), ("NA after the age", pd.Index([*range(61), NA], dtype=object), refused),
    ("categories", pd.CategoricalIndex(range(61)), [0.05]), ("categories, one missing", pd.CategoricalIndex([*range(60), None]), refused),
    ("text", pd.Index([str(i) for i in range(61)]), refused), ("dates", pd.date_range("2000-01-01", periods=61), refused),
    ("pairs", pd.MultiIndex.from_product([range(61), [0]]), refused), ("lengths", pd.to_timedelta(range(61), unit="D"), refused),
    ("twice 0", pd.Index([0, *range(60)]), refused), ("from 1", pd.RangeIndex(1, 62), refused),
    ("yes and no", pd.Index([False, True, *range(2, 61)], dtype=object), refused), ("decimals", pd.Index([Decimal(i) for i in range(61)]), [0.05]),
):
    case("labels " + name, want, rates, (60,), s(index), **own)
    case("labels of 2000 " + name, want if want == [0.05] else ("population_missing", (2000, "male")), rates, (60,), row(), **(L | {"population_2000": s(index)}))
case("yes and no only", refused, rates, (0,), pd.Series([0.01, 0.01], index=[False, True]), **own)
case("no label", ("population_missing", ("male", 60)), rates, (60,), pd.Series([], dtype=float), **own)
case("labels of ages say nothing", [0.04, 0.05], rates, pd.Series([59, 60], index=[NA, 7]))
case("missing age", ("value_unusable", ("ages", 1)), rates, pd.Series([59, NA], dtype="Int64"))
case("age 120", ("population_missing", ("male", 120)), rates, (120,), row(), **own)
case("ages one by one", [0.04, 0.05], rates, (a for a in (59, 60)))
case("missing chance elsewhere", [0.05], rates, (60,), row(a61=None), **own)
case("missing chance here", ("population_missing", ("male", 60)), rates, (60,), row(a60=NA), **own)
case("yes as a chance", ("population_missing", ("male", 60)), rates, (60,), row(a60=True), **own)
# the comparison: 500,000 * 0.04 + 500,000 * 0.05 = 45,000 for each sex
flat = {(2023, x): np.full(120, 0.01) for x in t.SEXES}
def total(rolls=None, **k):
    o = {"population": flat, "population_name": "invented", "years": (2023,), "population_2000": {x: np.full(120, 0.02) for x in t.SEXES}, **L} | k
    return d.compare_disabled_worker_deaths(rolls or t.invented_rolls(), R, **o)
want = [90000.0, 135000.0, 45000.0, 67500.0]
case("expected deaths", want, lambda: total().totals["expected"])
case("percent", [-25.0, 12.5, -62.5, -43.75], lambda: total().totals["percent"])
first = total(); flat[2023, "male"][:] = 0.5
case("chances changed afterwards", want, lambda: first.totals["expected"])
flat[2023, "male"][:] = 0.01
case("same inputs again", want, lambda: total().totals["expected"])
for name, years, w in (("[None]", [None], ("value_unusable", ("years", 0))), ("NA second", [2023, NA], ("value_unusable", ("years", 1))), ("a float", [2023.0], ("value_unusable", ("years", 0))),
    ("a word", "2023", ("value_unusable", ("years", 0))), ("twice", [2023, np.int16(2023)], ("row_repeated", 2023)), ("0d", np.array(2023), ("value_unusable", "years")), ("array", np.array([2023]), want), ("index", pd.Index([2023], dtype="Int64"), want), ("one by one", iter([2023]), want)):
    case("years " + name, w, lambda: total(years=years).totals["expected"])
for name, v in (("NA", NA), ("True", True), ("None", None), ("array", np.array([1.0]))):
    case("deaths " + name, ("value_unusable", 2023), total, t.invented_rolls(deaths={2023: v}))
case("only men in 2000", ("population_missing", (2000, "female")), total, population_2000={"male": row()})
case("rolls with a list", ("value_unusable", "people"), total, t.invented_rolls(people=[1]))
# paths
for name, v in (("bytes", b"x"), ("NA", NA), ("0", 0), ("False", False), ("list", ["x"])):
    for a in ("path_2008", "path_2023"): case(f"{a} {name}", ("value_unusable", a), d.read_rolls, **{a: v})
# the NCHS file: 1 - 0.8 * 0.99 / 0.9 = 0.12
plain = json.loads(p.NCHS_PATHS[2010].read_text())
def nchs(sex="male", back=False, change=None, year=2010, **ages):
    t2 = json.loads(json.dumps(plain)); rows = t2["tables"]["male"]
    for a, text in ages.items(): rows[int(a[1:])]["age"] = f"<{a}>"
    rows[65]["qx"], rows[66]["qx"] = 0.2, 0.02
    if change: change(t2)
    if back: rows.reverse()
    text = json.dumps(t2)
    for a, v in ages.items(): text = text.replace(f'"<{a}>"', v)
    path = Path(tempfile.mkdtemp()) / "nchs.json"; path.write_text(text)
    keep = p.NCHS_PATHS[2010]; p.NCHS_PATHS[2010] = path; p._nchs_exact_age.cache_clear()
    try: return [p.published_chances("nchs", year, sex)[65] for _ in range(2)]
    finally: p.NCHS_PATHS[2010] = keep; p._nchs_exact_age.cache_clear()
case("men of 65", [0.12, 0.12], nchs)
case("men of 65, last row first", [0.12, 0.12], nchs, back=True)
for text in ("64.9999999999999999", "65.0", "6.5e1", "true", "null", '"65"', "[65]", "{}", "NaN", "1e999"):
    case("65 as " + text, ("table_changed", ("nchs.json", "male", 65)), nchs, a65=text)
    case("65 as " + text + ", last first", ("table_changed", ("nchs.json", "male", 35)), nchs, back=True, a65=text)
case("100 as 100.0", ("table_changed", ("nchs.json", "male", 100)), nchs, a100="100.0")
case("0 as -0", [0.12, 0.12], nchs, a0="-0")
case("65 as 64", ("table_changed", ("nchs.json", "male")), nchs, a65="64")
whole = round(float(p.published_chances("nchs", 2010, "female")[65]), 10)
case("the other sex", [whole] * 2, nchs, "female", a65="65.0")
case("the year as true", ("table_changed", ("nchs.json", "male")), nchs, change=lambda x: x.update(vintage_year=True))
case("no row", ("table_changed", ("nchs.json", "male")), nchs, change=lambda x: x["tables"].update(male=[]))
case("a row that is no row", ("table_changed", ("nchs.json", "male")), nchs, change=lambda x: x["tables"].update(male=[3]))
case("a row without an age", ("table_changed", ("nchs.json", "male")), nchs, change=lambda x: x["tables"]["male"][3].pop("age"))
one = p.published_chances("nchs", 2010, "female"); one[:] = 0
case("result changed afterwards", whole, lambda: p.published_chances("nchs", 2010, "female")[65])
for y in (2010.0, np.uint16(2010), Decimal(2010)): case(f"year {y!r}", whole, lambda: p.published_chances("nchs", y, "female")[65])
def why(call, *a, **k):
    try: call(*a, **k); return "passes"
    except p.DeathCheckRefused as e: return e.reason
def same(name, want, got):
    global n, bad
    n += 1
    if got != want: bad += 1; print("  OTHER", name, got, want)
for v in (True, None, NA, [2010], pd.Series([2010], index=[NA]), pd.DataFrame({"a": [1]}), {}, "2010", np.array([2010, 2011])):
    same(f"year {type(v).__name__}", "value_unusable", why(p.published_chances, "nchs", v, "male"))
    same(f"sex {type(v).__name__}", "value_unusable", why(p.published_chances, "nchs", 2010, v))
    same(f"reference {type(v).__name__}", "source_not_named", why(p.published_chances, v, 2010, "male"))
    if type(v) not in (dict, str, pd.DataFrame, list, np.ndarray, pd.Series): same(f"slices {type(v).__name__}", "value_unusable", why(p.from_mortality_slices, v))
    if type(v) is not dict: same(f"log {type(v).__name__}", "value_unusable", why(p.from_cell_log, v))
    same(f"record {type(v).__name__}", "value_unusable", why(p.as_record, v))
print(n, "cases,", bad, "otherwise")
