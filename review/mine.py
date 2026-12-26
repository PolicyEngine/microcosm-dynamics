"""Made-up people for each repaired point, and random ones, through one program."""
import hashlib
import importlib.util
import json
import sys
import traceback
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path.cwd()))
spec = importlib.util.spec_from_file_location(
    "helpers", "tests/group_breakdowns/test_compared_run.py"
)
h = importlib.util.module_from_spec(spec)
sys.modules["helpers"] = h
spec.loader.exec_module(h)
cr = h.cr
REG = h.compared_tables.load_register()


def through(make, test):
    results = cr.tabulate(make(), cr.SETTINGS[test], REG)
    return results


def told(results):
    document = cr.public_document(
        results, REG, registration=dict(pointer=h.POINTER, commit=h.COMMIT)
    )
    cr.recount(document, results)
    text = cr.file_text(document)
    cr.check_public(text, REG)
    blocks = [
        dict(
            table=t,
            group=g["group"],
            note=g.get("note"),
            not_printed=g.get("not_printed"),
            keys=list(g),
            rows=[
                [r["label"], r["people"], r["source"]]
                + [list(v.values()) for v in r["results"].values()]
                for r in g.get("rows", [])
            ],
        )
        for t, e in document["tables"].items()
        for g in e["groups"]
    ]
    raw = [
        [
            b.table,
            b.breakdown.group,
            c.row.label,
            list(c.row.parts),
            [repr(k) for k in c.counts],
            [[e.statistic, repr(e.value), repr(e.spread), repr(e.gap)] for e in c.estimates],
            None if c.mask is None else hashlib.sha256(np.asarray(c.mask).tobytes()).hexdigest()[:16],
        ]
        for b in results.blocks
        for c in b.cells
    ]
    return dict(blocks=blocks, raw=raw, text=hashlib.sha256(text.encode()).hexdigest())


def proj(test, sizes, without, inside=1.0, outside=1.0, base=None, order=None):
    people = h.in_fifths(sizes, without=without)
    lacks = people.fifth.isna().to_numpy()
    people["weight"] = 1.0
    people.loc[~lacks, "weight"] = inside
    people.loc[lacks, "weight"] = outside
    if base is not None:
        base = np.array([np.where(lacks, *pair) for pair in base(people, lacks)])
    if order is not None:
        place = np.random.default_rng(order).permutation(len(people))
        people = people.iloc[place].reset_index(drop=True)
        base = None if base is None else base[:, place]
    if base is None:
        base = np.full(len(people), 1000.0)
    return through(lambda: h.projected_people(people, base, np.asarray(base) * 0.99), test)


def draws(*pairs):
    """In each draw, the first so many with a fifth and without one are paid."""

    def base(people, lacks):
        place = people.groupby(people.fifth.fillna(0)).cumcount().to_numpy()
        for inside, outside in pairs:
            yield (place < outside) * 1000.0, (place * 5 + people.fifth.fillna(0).to_numpy() - 1 < inside) * 1000.0

    return base


def cut(n, **fields):
    return through(lambda: h.cut_people(n, **fields), "uniform_cut")


def six(*args, edit=None, **fields):
    document = h.table_6(*args, **fields)
    tab = document["rows"]["MS0"]["tabulation"]
    if edit:
        edit(tab)
    return cr.minimum_results(document, cr.SETTINGS["minimum_benefit"])


def cell(option, row, **changes):
    def edit(tab):
        found = [c for c in tab["cells"] if c["option"] == option and c["row"] == row]
        assert len(found) == 1
        found[0].update(changes)

    return edit


def no_weight(tab):
    for c in tab["cells"]:
        c.update(defined=False, weighted_n=0.0, share_percent=None, design_se=None, floor=dict(mean=None))
    for c in tab["n_column"].values():
        c["weighted"] = 0.0


def undefined(tab):
    cell(2, "men", defined=False, share_percent=None, unweighted_n=99, design_se=None, floor=dict(mean=None))(tab)


def paid(n, k):
    pay = np.arange(n) + 100.0
    pay[k:] = np.nan
    return pay


def labor(sizes, poor, new):
    worked = np.repeat([5.0, 12.0, 16.0, 21.0], sizes)
    place = np.concatenate([np.arange(s) for s in sizes])
    a, b = np.repeat(poor, sizes), np.repeat(np.add(poor, new), sizes)
    return dict(n=len(worked), worked=worked, before=place < a, after=place < b)


def few_new(n):
    before = np.arange(n) % 5 == 0
    after = before.copy()
    after[[1, 2, 3, 4, 6]] = True
    return dict(before=before, after=after)


rng_tie = np.array([0.1] * 100 + [0.2] * 100 + [1.5] * 35)
over = rng_tie.copy()
over[-1] = 1.501
review = np.array([0.3] * 216 + [0.6] * 17)

CASES = {
    "A1": lambda: proj("cola", [40] * 5, 300),
    "A2": lambda: proj("cola", [40] * 5, 150),
    "A3": lambda: proj("fra68", [40] * 5, 300),
    "A4": lambda: cut(480, pay=paid(480, 190)),
    "A5": lambda: cut(700, pay=paid(700, 300), **few_new(700)),
    "A6": lambda: proj("cola", [120] * 5, 200, 1.0, 4.0),
    "A7": lambda: proj("cola", [120] * 5, 700, 1.0, 0.5),
    "B1": lambda: proj("cola", [60] * 5, 300),
    "B2": lambda: proj("cola", [60] * 5, 301),
    **{f"B3.{k}": (lambda k=k: proj("cola", [40] * 5, 140, 0.7, 1.0, order=k)) for k in range(3)},
    **{f"B4.{k}": (lambda k=k: proj("cola", [55] * 5, 235, 0.3, rng_tie, order=k)) for k in range(5)},
    "B5": lambda: proj("cola", [55] * 5, 235, 0.3, over, order=1),
    "B6": lambda: proj("cola", [60] * 5, 300, base=draws((200, 300), (300, 200))),
    "B7": lambda: proj("cola", [60] * 5, 300, base=draws((200, 300), (295, 205))),
    "B8": lambda: proj("fra68", [60] * 5, 300, base=draws((150, 300), (300, 150))),
    **{f"B9.{k}": (lambda k=k: proj("fra68", [50] * 5, 233, 0.3, review, order=k)) for k in range(4)},
    "C1": lambda: six(100, 100, edit=cell(3, "men", unweighted_n=99)),
    "C2": lambda: six(100, 100, edit=cell(5, "all", unweighted_n=201)),
    "C3": lambda: six(100, 100, 1),
    "C4": lambda: six(100, 100, 1, edit=cell(4, "men", unweighted_n=101)),
    "C5": lambda: six(100, 100, edit=undefined),
    "C6": lambda: six(40, 40, edit=cell(3, "men", unweighted_n=39)),
    "C7": lambda: six(100, 100),
    "C8": lambda: six(100, 100, edit=cell(2, "all", unweighted_receiving=60)),
    "D1": lambda: cut(**labor([120, 120, 50, 120], [12, 24, 10, 30], [10] * 4)),
    "D2": lambda: cut(**labor([60, 60, 120, 110], [12, 24, 10, 30], [10] * 4)),
    "E1": lambda: proj("cola", [120] * 5, 100, base=draws((600, 100), (0, 0))),
    "E2": lambda: proj("cola", [40] * 5, 300, base=draws((200, 300), (0, 0))),
    "E3": lambda: proj("cola", [120] * 5, 700, 0.0, 0.0),
    "E4": lambda: cut(480, weight=0.0),
    "E5": lambda: six(100, 100, edit=no_weight),
    "E6": lambda: cut(480, weight=np.arange(480) % 2 * 1.0),
    "E7": lambda: proj("fra68", [120] * 5, 700, 0.0, 1.0),
}


def random_projection(seed, test):
    rng = np.random.default_rng(1000 + seed)
    sizes = [int(k) for k in rng.integers(60, 190, 5)]
    people = h.in_fifths(sizes, without=int(rng.integers(0, 900)))
    n = len(people)
    people["age"] = rng.integers(50, 86, n)
    people["family"] = rng.integers(0, max(n // 2, 60), n)
    lacks = people.fifth.isna().to_numpy()
    people["weight"] = np.where(lacks | (seed % 2 == 1), rng.gamma(2.0, 1.0, n), 1.0)
    base = rng.lognormal(7, 0.6, (3, n)) * (rng.random((3, n)) < 0.93)
    cutby = 1 - rng.random((3, n)) * 0.2
    return through(lambda: h.projected_people(people, base, base * cutby), test)


def random_cut(seed):
    rng = np.random.default_rng(2000 + seed)
    n = int(rng.integers(450, 1300))
    before = rng.random(n) < 0.18
    after = before ^ (rng.random(n) < 0.07)
    hole = lambda values, p: np.where(rng.random(n) < p, np.nan, values)
    marital = rng.choice(np.array(h.MARITAL, dtype=object), n)
    marital[rng.random(n) < 0.05] = "unclassified"
    race = rng.choice(np.array(h.RACES, dtype=object), n, p=[0.5, 0.25, 0.15, 0.1])
    race[rng.random(n) < 0.04] = None
    pay = hole(rng.lognormal(3, 0.5, n), [0.1, 0.6][seed % 2])
    return cut(
        n,
        sex=rng.choice(["male", "female"], n),
        marital=marital,
        race=race,
        school=hole(rng.integers(6, 20, n).astype(float), 0.05),
        worked=np.where(np.isnan(pay), np.nan, hole(rng.integers(1, 22, n).astype(float), 0.05)),
        pay=pay,
        before=before,
        after=after,
        family=rng.integers(0, n // 2, n),
        weight=rng.gamma(2.0, 1.0, n),
    )


for k in range(8):
    CASES[f"R.cola.{k}"] = lambda k=k: random_projection(k, "cola")
    CASES[f"R.fra68.{k}"] = lambda k=k: random_projection(50 + k, "fra68")
    CASES[f"R.cut.{k}"] = lambda k=k: random_cut(k)


SHARED, OWN, LABOR, AGES = (
    "Shared earnings", "Own earnings", "Years in the labor force", "Age in 2030",
)
F2, F3, T19, T21, T6 = cr.FIG2, cr.FIG3, cr.T19, cr.T21, cr.T6
THREE = [("Lowest two fifths", 100), ("Highest three fifths", 200)]
FIVE = [(f"{w} fifth", 100) for w in ("Lowest", "Second", "Middle", "Fourth", "Highest")]
EACH = [("50–61", 100), ("62–64", 100), ("65–69", 100), ("70–79", 100), ("80+", 100)]
ANY = "any"
STOPS = "stops"
ALL_SIX = ["Sex", "Marital status", "Race and ethnicity", "Years of schooling", LABOR, OWN]
# Worked out by hand from the rule: rows with their people and percents, or None
# if the breakdown isn't printed. The last entry says whether the warning stands there.
EXPECT = {
    "A1": [(F2, AGES, EACH, False), (F3, SHARED, None, True)],
    "A2": [(F2, AGES, [("50–64", 150), ("65+", 200)], False), (F3, SHARED, None, False)],
    "A3": [(F2, AGES, EACH, False), (F3, SHARED, None, True)],
    "A4": [(T19, OWN, None, True), (T21, OWN, None, True)],
    "A5": [
        (T19, OWN, [("Lowest two fifths", 100, 20.0), ("Highest three fifths", 200, 20.0), ("No fifth", 400, 20.0)], True),
        (T21, OWN, None, True),
    ],
    "A6": [(F3, SHARED, FIVE + [("No fifth", 200)], True)],
    "A7": [(F3, SHARED, FIVE + [("No fifth", 700)], False)],
    "B1": [(F3, SHARED, THREE + [("No fifth", 300)], False)],
    "B2": [(F3, SHARED, THREE + [("No fifth", 300)], True)],
    **{f"B3.{k}": [(F3, SHARED, None, False)] for k in range(3)},
    **{f"B4.{k}": [(F3, SHARED, [("Lowest two fifths", 100), ("Highest three fifths", 150), ("No fifth", 250)], False)] for k in range(5)},
    "B5": [(F3, SHARED, [("Lowest two fifths", 100), ("Highest three fifths", 150), ("No fifth", 250)], True)],
    "B6": [(F3, SHARED, None, False)],
    "B7": [(F3, SHARED, None, True)],
    "B8": [(F3, SHARED, None, False)],
    **{f"B9.{k}": [(F3, SHARED, ANY, False)] for k in range(4)},
    "C1": STOPS, "C2": STOPS, "C4": STOPS, "C6": STOPS, "C8": STOPS,
    "C3": [(T6, "Sex", [("All", 200, 32.0, 22.0, 52.0, 42.0)], False)],
    "C5": [(T6, "Sex", None, False)],
    "C7": [(T6, "Sex", [("Men", 100, 30.0, 20.0, 50.0, 40.0), ("Women", 100, 31.0, 21.0, 51.0, 41.0)], False)],
    "D1": [
        (T19, LABOR, [("Under 30, or record too short", 250, 15.0), ("30+", 150, 23.5)], False),
        (T21, LABOR, [("Under 30, or record too short", 250, 23.3), ("30+", 150, 35.3)], False),
    ],
    "D2": [
        (T19, LABOR, [("Under 30, or record too short", 100, 30.0), ("30–34", 100, 8.3), ("35+", 100, 27.3)], False),
        (T21, LABOR, [("Under 30, or record too short", 100, 46.7), ("30–34", 100, 16.7), ("35+", 100, 36.4)], False),
    ],
    "E1": [(F2, AGES, None, False), (F3, SHARED, None, False)],
    "E2": [(F2, AGES, None, False), (F3, SHARED, None, True)],
    "E3": [(F2, AGES, None, False), (F3, SHARED, None, False)],
    "E4": [(t, g, None, False) for t in (T19, T21) for g in ALL_SIX],
    "E5": [(T6, "Sex", None, False)],
    "E6": [(T19, "Sex", None, False), (T21, "Sex", None, False)],
    "E7": [(F2, AGES, [(a, 250) for a, _ in EACH], False), (F3, SHARED, None, True)],
}


def holds(item, wanted):
    if wanted == STOPS or "error" in item:
        return wanted == STOPS and item.get("error", "").startswith("stops")
    for table, group, rows, warns in wanted:
        (b,) = [b for b in item["blocks"] if (b["table"], b["group"]) == (table, group)]
        if (b["note"] is not None) != warns or b["note"] not in (None, cr.UNDER_HALF):
            return False
        if rows == ANY:
            continue
        if rows is None:
            if b["rows"] or b["not_printed"] != cr.NOT_PRINTED:
                return False
            continue
        found = [(r[0], r[1], *(v[0] for v in r[3:])) for r in b["rows"]]
        if len(found) != len(rows) or any(f[: len(w)] != w for f, w in zip(found, rows)):
            return False
    return True


if __name__ == "__main__":
    found = {}
    for name, make in CASES.items():
        try:
            found[name] = told(make())
        except cr.common.GroupBreakdownRefusal as stop:
            found[name] = dict(error=f"stops: {stop}")
        except Exception as fault:
            found[name] = dict(error=f"{type(fault).__name__}: {fault}", where=traceback.format_exc()[-500:])
    Path(sys.argv[1]).write_text(json.dumps(found))
    good = [n for n, w in EXPECT.items() if holds(found[n], w)]
    print("as worked out by hand:", len(good), "of", len(EXPECT), "|", " ".join(good))
    for name in EXPECT:
        if name in good:
            continue
        item = found[name]
        if "error" in item:
            print("NOT", name, item["error"], item.get("where", "") if sys.argv[2:] else "")
            continue
        for table, group, *_ in EXPECT[name] if EXPECT[name] != STOPS else [(b["table"], b["group"]) for b in item["blocks"]]:
            (b,) = [b for b in item["blocks"] if (b["table"], b["group"]) == (table, group)]
            print("NOT", name, table[:18], group[:12], "warns" if b["note"] else "no warning", [(r[0], r[1], *(v[0] for v in r[3:])) for r in b["rows"]])
    print("random populations that stop:", [(n, i["error"]) for n, i in found.items() if n[0] == "R" and "error" in i])
