"""Compared-table group assignment on invented people only."""

import json
from collections import UserString
from dataclasses import asdict, replace
from datetime import date
from decimal import Decimal
from enum import Enum
from fractions import Fraction
from itertools import product

import numpy as np
import pandas as pd
import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from populace_dynamics.estimates import group_breakdown as gb
from populace_dynamics.group_breakdowns import source_groups as sg
from populace_dynamics.group_breakdowns.compared_tables import load_register

REG = load_register()
AGE, FIFTH, BOOM, OTHER, MINIMUM = REG.tables
SEX, MAR, CROSS, RACE, EDU, LAB, OWN, SHARED = REG.tables[BOOM].groups
DM = REG.tables[FIFTH].groups[0]
KEY = ["person_id"]
POOL = dict(
    shared_earnings_measure="DM_OPENING_SHARED",
    fifth_population="POOLED_REGISTERED_SAMPLE",
)
WITHIN = dict(POOL, fifth_population="WITHIN_BIRTH_COHORT")
TOTAL = dict(
    labor_force_year="LFE_POSITIVE_TOTAL_EARNINGS", missing_years="BOUNDS"
)
CHOICES = dict(TOTAL, education="SC_IN_HS")
RULE = sg.YearsRule(22, 62)
U = gb.UNCLASSIFIED
BAD = "private-734891"
check = settings(max_examples=18, deadline=None)
pair = st.tuples(st.integers(-10, 10), st.integers(0, 6))
statuses = [r.key for r in REG.groups[MAR].rows]
statuses += [*REG.groups[MAR].unclassified, None]


class Sex(str, Enum):
    MALE = "male"


def people(n):
    p = pd.DataFrame(
        {"person_id": range(838383, 838383 + n), "value": range(n)}
    )
    return p.assign(
        birth_year=1940,
        last_year=2007,
        sex="female",
        marital_status="married",
        education_years=13,
        race_ethnicity_report4="Other",
        weight=1,
    )


def fifth(p, choices=POOL, group=DM, key=KEY):
    return sg.build_fifths(
        REG, group, p, key=key, value="value", weight="weight", choices=choices
    )


def labor(p, h, choices=TOTAL, rule=RULE, key=KEY, group=LAB):
    return sg.build_labor_force_years(
        REG, group, p, h, key=key, choices=choices, rule=rule
    )


def assign(p, table, choices=None, built=(), key=KEY):
    choices = choices or {}
    result = sg.assign_table(
        REG, table, p, key=key, choices=choices, built=built
    )
    rule = next((b.rule for b in built if b.rule), None)
    assert result.provenance == dict(
        register_sha256=REG.sha256,
        table_id=table,
        choices=choices,
        rule=rule and asdict(rule),
        inputs={g: REG.groups[g].inputs for g in REG.tables[table].groups},
    )
    assert "838383" not in repr(result.provenance)
    scheme = sg.table_scheme(REG, table, choices, rule)
    a = result.assignment
    assert a.scheme == result.scheme == scheme
    assert a.key_digest == gb._key_digest(p, tuple(key))
    assert a.mask("total", "total").all()
    for d, s in zip(a.scheme.dimensions, a.dimension_summaries, strict=True):
        missing = a.unclassified_mask(d.key)
        assert sum(s["unclassified_reasons"].values()) == missing.sum()
        masks = [a.mask(d.key, c.key) for c in d.categories] + [missing]
        assert (sum(masks) == 1).all()
        assert sum(p.weight[m].sum() for m in masks) == p.weight.sum()
    return a


def boom(p, years, education="SC_IN_HS", table=BOOM, key=KEY):
    shared = fifth(p.assign(value=-p.value), {}, SHARED)
    inputs = [years, fifth(p, {}, OWN), shared]
    a = assign(p, table, dict(years.choices, education=education), inputs, key)
    for b in inputs[1:]:
        rows = REG.groups[b.group].rows
        expected = [rows[rank - 1].label for rank in b.frame.iloc[:, -1]]
        assert labels(a, b.group) == expected
    return a


def labels(a, group):
    return a.long.loc[a.long.dimension == group, "label"].tolist()


def reasons(a, group):
    summary = a.dimension_summaries[a.scheme.keys.index(group)]
    return summary["unclassified_reasons"]


def test_age_and_sex():
    ages = [0, 49, 50, 61, 62, 64, 65, 69, 70, 79, 80, 120, None]
    p, group = people(13).assign(age=ages), REG.tables[AGE].groups[0]
    a = assign(p, AGE)
    bands = "50-61 50-61 62-64 62-64 65-69 65-69 70-79 70-79 80+ 80+".split()
    assert labels(a, group) == [U, U, *bands, U]
    assert reasons(a, group) == {"missing": 1, "outside_bands": 2}
    p = people(4).assign(sex=["male", "female", "unknown", None])
    a = assign(p, MINIMUM)
    assert labels(a, "minimum_benefit_sex") == ["Men", "Women", U, U]
    assert labels(a, "total") == ["All"] * 4


def history(p, years, amounts):
    return pd.DataFrame(
        dict(person_id=p.person_id.iloc[0], year=years, total_earnings=amounts)
    )


def test_crossed():
    codes = REG.groups[MAR].unclassified
    p = people(len(codes) + 3)
    p["marital_status"] = [*codes, "separated", None, "widowed"]
    sexes = ["female"] * len(codes) + [None, Sex.MALE, Sex.MALE]
    p["sex"] = pd.Series(sexes, dtype=object)
    a = boom(p, labor(p, history(p, [], [])))
    assert labels(a, CROSS) == [U] * (len(codes) + 2) + ["Male: Widowed"]
    counts = {f"code:{c}": 1 for c in codes}
    assert reasons(a, CROSS) == counts | {"missing": 2}
    assert reasons(a, MAR) == counts | {"missing": 1, "code:separated": 2}
    assert sg._cross("unknown", "separated", codes) == "unknown"


def test_caller_columns():
    group, groups = REG.tables[AGE].groups[0], REG.tables[BOOM].groups
    p = people(2).assign(age=[50, 62], education_years=[12, 16])
    p = p.assign(**dict.fromkeys([group, *groups, EDU + "_"], 7))
    collisions = "index _merge row_id dimension category total".split()
    p = p.assign(**dict.fromkeys(collisions, "same"))
    assert assign(p, AGE).columns[group] == group + "_"
    for column in ("age", "education_years", group, EDU + "_"):
        bad = p.astype({column: "float64"})
        reject(column, assign, bad, AGE, key=[*KEY, column])
    p.index.name = "person_id"
    p.index = pd.Index([0, 0], name=p.index.name)
    a = assign(p, AGE, key=[*KEY, "age", group, *collisions])
    assert a.columns[group] == group + "_"
    assert labels(a, group) == ["50-61", "62-64"]
    y = labor(p, history(p, [], []))
    a = boom(p, y, key=[*KEY, "education_years", *groups, EDU + "_"])
    assert labels(a, EDU) == ["High school graduate", "College graduate"]
    assert a.columns[EDU] == EDU + "__"


@pytest.mark.parametrize("key", [KEY, ["part", *KEY]])
def test_large_ids(key):
    first = 2**60 + 1
    p = people(2).assign(person_id=[first, first + 1], part="a")
    built = [fifth(p, key=key)]
    a = assign(p.astype({"person_id": "UInt64"}), FIFTH, POOL, built, key)
    assert labels(a, DM) == ["Lowest", "Middle"]
    text = f"{DM} missing a person"
    for near, dtype in ((first + 2, "UInt64"), (first - 1, "float64")):
        other = p[:1].assign(person_id=near).astype({"person_id": dtype})
        reason = text if dtype == "UInt64" else "Missing or invalid person_id"
        reject(reason, assign, other, FIFTH, POOL, built, key)
    p = p.assign(person_id=[1, 2])
    built = [fifth(p, key=key)]
    floats = p.astype({"person_id": "float64"})
    reject(
        "Missing or invalid person_id", assign, floats, FIFTH, POOL, built, key
    )
    a = assign(p.astype({"person_id": "Int64"}), FIFTH, POOL, built, key)
    assert labels(a, DM) == ["Lowest", "Middle"]
    other = p.astype({"person_id": str})
    reject("person_id", assign, other, FIFTH, POOL, built, key)


def test_education():
    schooling = [0, 11, 12, 13, 15, 16, 17, None]
    p = people(8).assign(education_years=schooling)
    y = labor(p, history(p, [], []))
    d, h, c = [r.label for r in REG.groups[EDU].rows]
    for choice, middle in [("SC_IN_HS", h), ("SC_IN_COLLEGE", c)]:
        a = boom(p, y, choice)
        assert labels(a, EDU) == [d, d, h, middle, middle, c, c, U]


@pytest.mark.parametrize("percent", [None, 50, 90])
def test_years(percent):
    p = people(15)
    p.loc[12, "last_year"] = 2001
    p.loc[14, "last_year"] = None
    p.loc[13, "birth_year"] = None
    records = []
    counts = [36, 28, 17, 19, 20, 29, 30, 34, 35, 0, 0, 35, 35, 0, 0]
    for i, n in enumerate(counts):
        start = 1967 if i < 3 else 1962
        worked = set(range(start, start + n))
        if i in (9, 10):
            worked = {1962, 2002} if i == 9 else {1961, 2003}
        for year in range(1955, 2008):
            blank = (i < 3 and year < 1967) or year > p.last_year[i]
            amount = None if blank else int(year in worked)
            records.append(
                (p.person_id[i], year, amount, amount and int(year < 1982))
            )
    h = pd.DataFrame(
        records, columns=[*KEY, "year", "total_earnings", "covered_earnings"]
    )
    choices = dict(TOTAL, missing_years="OBSERVED_SHARE") if percent else TOTAL
    rule = replace(RULE, min_observed_percent=percent)
    y = labor(p, h, choices, rule)
    draws = pd.concat([p[::-1].assign(draw=i) for i in range(2)])
    seen = pd.concat([h.dropna(), h[-1:].assign(person_id=7)])
    again = labor(draws, seen, choices, rule, ["draw", *KEY]).frame
    assert again.drop(columns="draw").equals(pd.concat([y.frame[::-1]] * 2))
    a, b, c, d = [r.label for r in REG.groups[LAB].rows]
    partial = {None: [d, U, U], 50: [d, c, a], 90: [U] * 3}[percent]
    expected = partial + [a, b, b, c, c, d, a, a, d, U, U, U]
    result = boom(p, y)
    assert labels(result, LAB) == expected
    missing = {"code:history_incomplete": expected.count(U)}
    assert reasons(result, LAB) == missing
    assert y.frame.iloc[9:11, 1:].values.tolist() == [[2, 2], [0, 0]]
    covered = dict(choices, labor_force_year="LFE_POSITIVE_COVERED_EARNINGS")
    covered_years = labor(p, h, covered, rule)
    assert labels(boom(p, covered_years), LAB)[11] == b
    assert covered_years.frame.equals(
        labor(p, h.dropna(), covered, rule).frame
    )


def ranks(p, choices=POOL):
    return fifth(p, choices).frame.shared_earnings_fifth.tolist()


def test_fifths():
    ties = people(6).assign(value=[10, 20, 20, 20, 50, 60])
    assert ranks(ties) == [1, 1, 1, 1, 4, 5]
    p = people(5).assign(value=range(1, 6))
    assert ranks(p.assign(weight=[6, 1, 1, 1, 1])) == [1, 4, 4, 5, 5]
    assert ranks(p.assign(weight=[999, 1, 1, 1, 1])) == [1, 5, 5, 5, 5]
    assert ranks(p.assign(value=42)) == [1] * 5
    p = people(10).assign(
        value=[*range(1, 6), *range(101, 106)], birth_cohort=list("AAAAABBBBB")
    )
    assert ranks(p, WITHIN) == [1, 2, 3, 4, 5] * 2
    together = [1, 1, 2, 2, 3, 3, 4, 4, 5, 5]
    assert ranks(p) == together
    assert fifth(p, {}, OWN).frame.iloc[:, -1].tolist() == together
    p.loc[5:, "value"] = None
    assert ranks(p, WITHIN) == [1, 2, 3, 4, 5] + [pd.NA] * 5
    p.loc[5:, "weight"] = 0
    assert ranks(p, WITHIN) == [1, 2, 3, 4, 5] + [pd.NA] * 5
    assert labels(assign(p, FIFTH, POOL, [fifth(p)]), DM)[5:] == [U] * 5


@check
@given(st.lists(pair, min_size=1, max_size=12), st.integers(2, 9))
def test_weighted(sample, scale):
    x, w = zip(*sample, strict=True)
    p = people(len(x)).assign(value=x, weight=w)
    p.loc[0, "weight"] += 1
    original = p.copy()
    mass = sorted(p.value.repeat(p.weight))
    cuts = []
    for i in range(1, 5):
        k, r = divmod(i * len(mass), 5)
        cuts.append(mass[k] if r else (mass[k - 1] + mass[k]) / 2)
    result = ranks(p)
    assert result == [1 + sum(v > t for t in cuts) for v in x]
    assert ranks(p.assign(value=p.value * scale)) == result
    assert ranks(p.assign(weight=p.weight * scale)) == result
    extra = people(1).assign(person_id=7, weight=0)
    assert ranks(pd.concat([p, extra]))[:-1] == result
    blank = people(2).assign(person_id=[7, 8], value=["", " "], weight=1000)
    assert ranks(pd.concat([p, blank])) == [*result, pd.NA, pd.NA]
    saved = fifth(p)
    subset = p.iloc[::-2]
    draws = pd.concat([subset.assign(draw=i) for i in range(2)])
    a = assign(draws, FIFTH, POOL, [saved], ["draw", *KEY])
    codes = [f"fifth_{i}" for i in result[::-2]] * 2
    assert a.long.category.tolist()[len(draws) :] == codes
    pd.testing.assert_frame_equal(p, original)


def test_small_windows():
    p = people(1).assign(last_year=2009)
    share = dict(TOTAL, missing_years="OBSERVED_SHARE")
    for n, expected in ((6, [pd.NA] * 2), (7, [50, 50])):
        h = history(p, range(1960, 1960 + n), 1)
        y = labor(p, h, share, sg.YearsRule(20, 69, 14))
        assert y.frame.iloc[0, 1:].tolist() == expected
    for year, expected in ((1979, [0, 1]), (1980, [1, 1]), (1981, [0, 1])):
        y = labor(p, history(p, [year], [1]), rule=sg.YearsRule(40, 40))
        assert y.frame.iloc[0, 1:].tolist() == expected


@check
@example([1] * 26 + [0] * 15, 35)
@given(
    st.lists(st.integers(0, 1), min_size=41, max_size=41), st.integers(0, 40)
)
def test_bounds(flags, n):
    p = people(1).assign(last_year=2002)
    h = history(p, range(1962, 2003), flags)
    original = h.copy()

    def bounds(h):
        return labor(p, h).frame.iloc[0, 1:].tolist()

    lo, hi = bounds(h[:n])
    a, b = bounds(h[: n + 1])
    assert lo <= a <= b <= hi
    assert [lo, hi] == [sum(flags[:n]), sum(flags[:n]) + 41 - n]
    outside = history(p, [1961, 2003], [1, 1])
    assert bounds(pd.concat([h[:n], outside])) == [lo, hi]
    choice = dict(TOTAL, missing_years="OBSERVED_SHARE")
    share = labor(p, h, choice, sg.YearsRule(22, 62, 100))
    assert share.frame.iloc[0, 1:].tolist() == bounds(h) == [sum(flags)] * 2
    part = labor(p, h[: n + 1], choice, sg.YearsRule(22, 62, 1))
    estimate = 41 * sum(flags[: n + 1]) // (n + 1)
    assert part.frame.iloc[0, 1:].tolist() == [estimate] * 2
    pd.testing.assert_frame_equal(h, original)


@check
@given(
    st.lists(st.sampled_from(statuses), min_size=2, max_size=12),
    st.sampled_from([SEX, MAR, EDU, RACE]),
    st.integers(1, 10),
)
def test_membership(status, group, seed):
    p = people(len(status)).assign(marital_status=status)
    p["weight"] = range(1, len(p) + 1)
    p.loc[::2, "sex"] = "male"
    p.loc[0, "marital_status"] = "married"
    assign(p.assign(age=p.value + seed + 48), AGE)
    assign(p, MINIMUM)
    original = p.copy()
    y = labor(p, history(p, [], []))
    a = boom(p, y)
    for r in REG.groups[CROSS].rows:
        sex, mar = r.codes[0].split(":")
        assert (
            a.mask(CROSS, r.key) == (a.mask(SEX, sex) & a.mask(MAR, mar))
        ).all()
    shuffled = p.sample(frac=1, random_state=seed)
    b = boom(shuffled, y, table=OTHER)
    for d in a.scheme.keys:
        before = labels(a, d)
        assert labels(b, d) == [before[i] for i in shuffled.index]
    blank, column = p.copy(), REG.groups[group].inputs[0]
    blank.loc[0, column] = None
    c = boom(blank, y)
    assert c.unclassified_mask(group)[0]
    for d in a.scheme.keys:
        after = labels(a, d)
        if d != "total" and column in REG.groups[d].inputs:
            after[0] = U
        assert labels(c, d) == after
    pd.testing.assert_frame_equal(p, original)


@check
@given(st.integers(1, 100), st.integers(1, 30))
def test_schemes(percent, start):
    share = dict(CHOICES, missing_years="OBSERVED_SHARE")
    rule = sg.YearsRule(start, 62, percent)
    for table, t in REG.tables.items():
        labor_table = LAB in t.groups
        choices = share if labor_table else POOL if table == FIFTH else {}
        r = rule if labor_table else None
        s = sg.table_scheme(REG, table, choices, r)
        assert s.keys == ("total", *t.groups)
        tail = ""
        if labor_table:
            tail = "__sc_in_hs__lfe_positive_total_earnings__observed_share"
            tail += f"__ages_{start}_62_share_{percent}"
        elif table == FIFTH:
            tail = "__dm_opening_shared__pooled_registered_sample"
        assert s.scheme_id == table + tail
        assert (s.title, s.population) == (t.caption, t.population)
        total = t.total_label or "Total (not printed)"
        assert s.dimensions[0].labels == (total,)
        src = REG.sources[t.source]
        prefix = f"{src.extract} sha256 {src.sha256} lines {t.label_line}"
        assert s.dimensions[0].source == prefix
        assert s.citations == (src.citation,)
        assert s.notes == tuple(x.text for x in (*t.quotes, *t.gaps))
        for name in t.groups:
            g, d = REG.groups[name], s.dimension(name)
            opts = [REG.choices[c].options[choices[c]] for c in g.choices]
            assert d.label == (g.heading or "[no printed heading]")
            assert d.notes == tuple(x.text for x in (*g.gaps, *opts))
            assert d.definition == tuple(x.text for x in g.quotes)
            lines = [x.line for x in (*g.quotes, *g.gaps) if x.line]
            assert d.source == prefix + "".join(f", {n}" for n in lines)
            assert d.quote_source is None
            bounds = [(x.lower, x.upper) for x in g.rows]
            if name == EDU:
                bounds = opts[0].bounds
            rows = zip(d.categories, g.rows, bounds, strict=True)
            for c, row, bound in rows:
                assert (c.key, c.label) == (row.key, row.label)
                if d.kind == gb.BAND:
                    assert (c.lower, c.upper) == bound
                else:
                    assert c.codes == (row.codes or (row.key,))
            if table == AGE:
                assert d.categories == gb.DYNASIM3_EXERCISES_1_3_AGE.categories
            variants = []
            for k in g.choices:
                for pick, opt in REG.choices[k].options.items():
                    if not opt.refused and pick != choices[k]:
                        new = choices | {k: pick}
                        window = RULE if pick == "BOUNDS" else r
                        variants.append((new, window))
            if name == LAB:
                changes = [(start + 1, 62, percent), (start, 61, percent)]
                changes += [(start, start, percent)]
                for window in (*changes, (start, 62, 101 - percent)):
                    variants.append((choices, sg.YearsRule(*window)))
            for new, window in variants:
                other = sg.table_scheme(REG, table, new, window)
                assert other.scheme_id != s.scheme_id
                for k in set(s.keys) - {name}:
                    assert s.dimension(k) == other.dimension(k)
    s = sg.table_scheme(REG, BOOM, CHOICES, RULE)
    tail = "__sc_in_hs__lfe_positive_total_earnings__bounds__ages_22_62"
    assert s.scheme_id == BOOM + tail


def reject(text, fn, *args, **kwargs):
    with pytest.raises(sg.SourceGroupError) as exc:
        fn(*args, **kwargs)
    e = exc.value
    assert text in str(e)
    assert e.__context__ is e.__cause__ is None
    private = (BAD, "838383", "839096", "884321", "992287", "713", "12.5")
    private += ("1962", "cohort-238517", "743718")
    assert all(v not in str(e) for v in (*private, "1529215"))


def test_refusals():
    p = people(1).set_axis([884321])
    h = history(p, [1962], [1])
    y, years = fifth(p), labor(p, h)
    reject("Invalid fifth group absent", fifth, p, {}, "absent")
    reject(f"Invalid fifth group {LAB}", fifth, p, {}, LAB)
    reject(f"Invalid labor group {DM}", labor, p, h, group=DM)
    reject("Unknown table absent", assign, p, "absent")
    reject("Unknown table absent", sg.table_scheme, REG, "absent", {})
    reject(f"{LAB} needs a YearsRule", sg.table_scheme, REG, BOOM, CHOICES)
    reject(f"{AGE} takes no YearsRule", sg.table_scheme, REG, AGE, {}, RULE)
    for name, c, fn in (
        (DM, POOL, lambda c: fifth(p, c)),
        (LAB, TOTAL, lambda c: labor(p, h, c)),
        (BOOM, CHOICES, lambda c: sg.table_scheme(REG, BOOM, c, RULE)),
    ):
        reject(f"{name} needs ", fn, {})
        reject(f"{name} needs choices", fn, None)
        reject(f"{name} has extra choices", fn, dict(c, extra="x"))
        for k in c:
            others = {other: c[other] for other in c if other != k}
            reject(f"{name} needs {k}", fn, others)
            reject(f"{name} has unknown option for {k}", fn, c | {k: "x"})
    for k, choice in REG.choices.items():
        case = (FIFTH, POOL, None) if k in POOL else (BOOM, CHOICES, RULE)
        table, c, r = case
        for v, opt in choice.options.items():
            if opt.refused:
                text = f"{v} {opt.refused}"
                reject(text, sg.table_scheme, REG, table, c | {k: v}, r)
    for bad, text in (
        (p[:0], "{} has no rows"),
        (p.assign(person_id=None), "Missing or invalid person_id"),
        (pd.concat([p, p.assign(value=9)]), "{} repeats a key"),
    ):
        reject(text.format(DM), fifth, bad)
        reject(text.format(MINIMUM), assign, bad, MINIMUM)
        reject(text.format(LAB), labor, bad, h)
    bad = p.assign(person_id=None)
    reject("Missing or invalid person_id", labor, bad, h, key=["value"])
    text = "Missing or invalid person_id"
    reject(text, fifth, bad, key=["value", "person_id"])
    for c in (*KEY, "value", "weight"):
        reject(f"Check column {c}", fifth, p.drop(columns=c))
    for c in (*KEY, "birth_year", "last_year"):
        reject(f"Check column {c}", labor, p.drop(columns=c), h)
    for c in h:
        reject(f"Check column {c}", labor, p, h.drop(columns=c))
    reject("Check column age", assign, p, AGE)
    text = f"{MINIMUM} has unneeded Built inputs"
    reject(text, assign, p, MINIMUM, built=[y])
    for key, text in (
        ([], "needs keys"),
        ("person_id", "needs keys"),
        ([7], "invalid key"),
        (KEY * 2, "needs distinct keys"),
    ):
        reject(f"{MINIMUM} {text}", assign, p, MINIMUM, key=key)
    for c in ("sex", "marital_status", "race_ethnicity_report4"):
        reject(f"Check column {c}", boom, p.drop(columns=c), years)
    bad_codes = people(714).assign(sex=["male"] * 713 + [BAD])
    reject("Invalid sex", assign, bad_codes, MINIMUM)
    for c in ("sex", "marital_status", "race_ethnicity_report4"):
        for table in (BOOM, OTHER):
            bad = p.assign(**{c: BAD})
            reject(f"Invalid {c}", boom, bad, years, table=table)
    for bad in (-992287, -1, 12.5, 121, True):
        reject("Invalid age", assign, p.assign(age=bad), AGE)
    for bad in (-992287, -1, 12.5, 121, True, 18, 99):
        schooling = p.assign(education_years=bad)
        reject("Invalid education_years", boom, schooling, years)
    reject("Check column birth_cohort", fifth, p, WITHIN)
    bad = p.assign(birth_cohort=None)
    reject("Missing or invalid birth_cohort", fifth, bad, WITHIN)
    split = people(2).assign(weight=[0, 1], birth_cohort=["A", "B"])
    unweighted = f"{DM} needs positive weight"
    reject(unweighted, fifth, split, WITHIN)
    blank = people(2).assign(value=[None, 1], birth_cohort="A")
    for choices in (WITHIN, POOL):
        reject(unweighted, fifth, blank.assign(weight=[1, 0]), choices)
        unknown = blank.assign(weight=[None, 1])
        reject("Missing weight", fifth, unknown, choices)
    times = [np.timedelta64(992287, unit) for unit in ("s", "ns")]
    for bad in (BAD, float("inf"), float("-inf"), 10**400, *times):
        value = pd.Series([bad], p.index, dtype=object)
        reject("Invalid value", fifth, p.assign(value=value))
    reject("Missing weight", fifth, p.assign(weight=None))
    reject(unweighted, fifth, p.assign(weight=0))
    for bad in (-992287, float("inf")):
        reject("Invalid weight", fifth, p.assign(weight=bad))
    for amount in (2, None):
        again = pd.concat([h, h]).assign(total_earnings=[1, amount])
        reject("Repeated person_id and year", labor, p, again)
    for c in ("person_id", "year"):
        bad = h.assign(**{c: None})
        reject(f"Missing or invalid {c}", labor, p, bad)
    reject("Invalid year", labor, p, h.assign(year=992287.5))
    bad = h.assign(covered_earnings=-992287)
    reject("Invalid covered_earnings", labor, p, bad)
    for bad in (-992287, float("inf")):
        amount = h.assign(person_id=7, year=1900, total_earnings=bad)
        reject("Invalid total_earnings", labor, p, amount)
    for c in ("birth_year", "last_year"):
        reject(f"Invalid {c}", labor, p.assign(**{c: 992287.5}), h)
    for ages in ((62, 22), (22.5, 62), (22, 62.5)):
        text = f"{LAB} invalid ages"
        reject(text, labor, p, h, TOTAL, sg.YearsRule(*ages))
    text = f"{LAB} invalid min_observed_percent"
    reject(text, labor, p, h, TOTAL, sg.YearsRule(22, 62, 50))
    share = dict(TOTAL, missing_years="OBSERVED_SHARE")
    for bad in (None, 0, 101, 4.5):
        reject(text, labor, p, h, share, sg.YearsRule(22, 62, bad))
    reject(f"{LAB} needs a Built", assign, p, BOOM, CHOICES)
    for items, text in (
        ([], "needs a Built"),
        ([years], "needs a Built"),
        ([y, y], "repeated Built"),
        ([replace(y, choices=WITHIN)], "choice mismatch"),
        ([replace(y, register_sha256=BAD)], "register mismatch"),
        ([replace(y, rule=RULE)], "rule mismatch"),
        ([replace(y, frame=pd.concat([y.frame] * 2))], "repeats a key"),
    ):
        reject(f"{DM} {text}", assign, p, FIFTH, POOL, items)
    covered = dict(TOTAL, labor_force_year="LFE_POSITIVE_COVERED_EARNINGS")
    for item, text in (
        (replace(years, choices=covered), "choice mismatch"),
        (replace(years, register_sha256=BAD), "register mismatch"),
    ):
        reject(f"{LAB} {text}", assign, p, BOOM, CHOICES, [item])
    for c in REG.groups[LAB].inputs:
        text = f"{LAB} already supplies {c}"
        reject(text, assign, p.assign(**{c: 1}), BOOM, CHOICES, [years])
    text = f"{FIFTH} expects Built inputs"
    reject(text, assign, p, FIFTH, POOL, [y.frame])
    c = "shared_earnings_fifth"
    taken = p.assign(**{c: 1, "labor_force_years_low": 1})
    reject(f"{DM} key includes {c}", fifth, taken, key=[c])
    text = f"{LAB} key includes output"
    reject(text, labor, taken, h, key=["labor_force_years_low"])
    for bad, text in (
        (p.assign(person_id=7), f"{DM} missing a person"),
        (p.assign(person_id=None), "Missing or invalid person_id"),
        (p.drop(columns="person_id"), "Check column person_id"),
        (taken, f"{DM} already supplies {c}"),
    ):
        reject(text, assign, bad, FIFTH, POOL, [y], ["value"])


def objects(*values):
    return pd.Series(values, dtype=object)


class Marital(str, Enum):
    SEP = "separated"
    UNKNOWN = "unknown"


class Text(str):
    pass


DATES = (np.datetime64("2008-01-01"), date(2008, 1, 1))
NON_NUMBERS = [
    True,
    np.bool_(False),
    pd.NaT,
    np.datetime64("NaT", "ns"),
    np.timedelta64(1, "ns"),
    np.timedelta64("NaT", "ns"),
    complex(float("inf"), float("nan")),
    2 + 0j,
    np.complex64(3),
    Decimal("1"),
    Decimal("NaN"),
    Fraction(1, 3),
    *DATES,
    pd.Timestamp("2008-01-01"),
    UserString("male"),
    np.array(["male"]),
]
if np.dtype(np.longdouble).itemsize > 8:
    NON_NUMBERS.append(np.longdouble(1))


@pytest.mark.parametrize(
    "bad",
    [
        *NON_NUMBERS,
        None,
        pd.NA,
        float("nan"),
        1.0,
        np.float32(1),
        "",
        "  ",
        Text("text"),
        Sex.MALE,
        np.str_("text"),
        -(2**63) - 1,
        2**64,
    ],
)
def test_refused_identifiers(bad):
    p = people(1)
    h = history(p, [1962], [1])
    column = objects(bad)
    invalid = p.assign(person_id=column)
    reject("person_id", fifth, invalid)
    reject("person_id", assign, invalid, MINIMUM)
    reject("person_id", labor, invalid, h, key=["value"])
    reject("person_id", labor, p, h.assign(person_id=column))
    reject("birth_cohort", fifth, p.assign(birth_cohort=column), WITHIN)
    saved = fifth(p)
    frame = saved.frame.assign(person_id=column)
    reject("person_id", assign, p, FIFTH, POOL, [replace(saved, frame=frame)])
    reject("person_id", assign, invalid, FIFTH, POOL, [saved], ["value"])


@pytest.mark.parametrize("left,right", [DATES, DATES[::-1]])
def test_date_representations(left, right):
    p = people(1).assign(person_id=objects(left))
    h = history(people(1), range(1962, 1982), 1)
    h["person_id"] = objects(*([right] * 20))
    share = dict(TOTAL, missing_years="OBSERVED_SHARE")
    for choice, pct in [(TOTAL, None), (share, 100)]:
        rule = sg.YearsRule(22, 41, pct)
        reject("person_id", labor, p, h, choice, rule)
        reject("person_id", labor, people(1), h, choice, rule)
    both = objects(left, right)
    repeated = h.iloc[:2].assign(person_id=both, year=1962)
    reject("person_id", labor, people(1), repeated)
    reject("birth_cohort", fifth, people(2).assign(birth_cohort=both), WITHIN)
    saved = fifth(people(1))
    item = replace(saved, frame=saved.frame.assign(person_id=objects(right)))
    reject("person_id", assign, p, FIFTH, POOL, [item], ["value"])


def test_mixed_and_oversized_keys():
    for other in ("0", np.datetime64("1970-01-01", "ns"), 10**5000):
        p = people(2).assign(person_id=objects(0, other))
        reject("person_id", fifth, p)
        reject("person_id", assign, p, MINIMUM)
        cohorts = p.assign(birth_cohort=p.person_id)
        reject("birth_cohort", fifth, cohorts, WITHIN, DM, ["value"])
    p = people(1).assign(person_id=objects(10**5000))
    reject("person_id", assign, p, MINIMUM)


@pytest.mark.parametrize(
    "ids",
    [
        objects(-(2**63), np.uint64(2**64 - 1)),
        objects(np.int64(2**62), np.uint64(2**62 + 1)),
        pd.Series([2**64 - 1, 2**64 - 2], dtype="UInt64"),
        pd.Series([-(2**63), -(2**63) + 1], dtype="Int64"),
        pd.Series(["007", "7"], dtype="string"),
        pd.Series(["a", "b"], dtype="category"),
        pd.Series([2**60 + 1, 2**60 + 2], dtype="category"),
    ],
)
def test_exact_keys(ids):
    p = people(2).assign(person_id=ids)
    built = fifth(p)
    other = p.iloc[::-1].copy()
    if isinstance(ids.dtype, pd.CategoricalDtype):
        other["person_id"] = other.person_id.cat.reorder_categories(
            ids.cat.categories[::-1]
        )
    a = assign(other, FIFTH, POOL, [built])
    assert labels(a, DM) == ["Middle", "Lowest"]


def test_composite_key():
    key = ["part", "person_id"]
    p = people(3).assign(part=["a", "b", "a"], person_id=[9, 9, 8])
    built = fifth(p, key=key)
    a = assign(p[::-1], FIFTH, POOL, [built], key)
    assert labels(a, DM) == ["Fourth", "Second", "Lowest"]


def test_three_part_key():
    p = people(4).assign(
        draw=[0, 1, 0, 0], part=["a", "a", "b", "a"], person_id=[8, 8, 8, 9]
    )
    key = ["draw", "part", "person_id"]
    item = fifth(p, key=key)
    a = assign(p[::-1], FIFTH, POOL, [item], key)
    assert labels(a, DM) == ["Fourth", "Middle", "Second", "Lowest"]


def test_build_key_across_draws():
    p = people(2).assign(part=["a", "b"], person_id=9)
    item = fifth(p, key=["part", "person_id"])
    draws = pd.concat([p[::-1].assign(draw=i) for i in range(2)])
    a = assign(draws, FIFTH, POOL, [item], ["draw", "part"])
    assert labels(a, DM) == ["Middle", "Lowest"] * 2
    absent = people(1).assign(part="c", person_id=9)
    reject("missing a person", assign, absent, FIFTH, POOL, [item])


@pytest.mark.parametrize(
    "bad", [*NON_NUMBERS, "1", 2**51 + 1, -(2**51) - 1, float("inf")]
)
def test_refused_numbers(bad):
    p = people(1)
    h = history(p, [1962], [1])
    x = objects(bad)
    reject("Invalid value", fifth, p.assign(value=x))
    reject("Invalid weight", fifth, p.assign(weight=x))
    reject("Invalid age", assign, p.assign(age=x), AGE)
    for c in ("year", "total_earnings", "covered_earnings"):
        reject(c, labor, p, h.assign(**{c: x}))
    for c in ("birth_year", "last_year"):
        reject(c, labor, p.assign(**{c: x}), h)
    y = labor(p, h)
    reject("education_years", boom, p.assign(education_years=x), y)
    built = fifth(p)
    column = REG.groups[DM].inputs[0]
    bad_rank = replace(built, frame=built.frame.assign(**{column: x}))
    reject(column, assign, p, FIFTH, POOL, [bad_rank])
    for c in REG.groups[LAB].inputs:
        item = replace(y, frame=y.frame.assign(**{c: x}))
        reject(c, boom, p, item)


@pytest.mark.parametrize(
    "bad", [*NON_NUMBERS, 0, np.int32(1), 1.0, np.float64(2)]
)
def test_refused_codes(bad):
    p = people(2)
    y = labor(p, history(p, [], []))
    invalid = p.assign(sex=objects("female", bad))
    with pytest.raises(sg.SourceGroupError, match="^Invalid sex$") as exc:
        assign(invalid, MINIMUM)
    assert exc.value.__context__ is exc.value.__cause__ is None
    for column in ("sex", "marital_status", "race_ethnicity_report4"):
        values = objects(p[column][0], bad)
        reject(f"Invalid {column}", boom, p.assign(**{column: values}), y)


def test_code_does_not_read_class():
    class Untrusted:
        @property
        def __class__(self):
            raise ValueError("private-743718")

    p = people(1).assign(sex=objects(Untrusted()))
    reject("Invalid sex", assign, p, MINIMUM)


@pytest.mark.parametrize(
    "blank",
    [
        None,
        pd.NA,
        np.nan,
        np.float32("nan"),
        "",
        "   ",
        "\t",
        "\n",
        "\x1c",
        np.str_(" "),
    ],
)
def test_numeric_blanks(blank):
    p = people(2).assign(value=objects(1, blank))
    assert ranks(p) == [1, pd.NA]
    reject("Missing weight", fifth, p.assign(weight=p.value))
    a = assign(p.assign(age=objects(50, blank)), AGE)
    assert labels(a, REG.tables[AGE].groups[0]) == ["50-61", U]
    h = history(p, [1962], objects(blank))
    y = labor(p, h, rule=sg.YearsRule(22, 22))
    assert y.frame.iloc[0, 1:].tolist() == [0, 1]
    reject("Missing or invalid year", labor, p, h.assign(year=objects(blank)))


@pytest.mark.parametrize("dtype", ["Int64", "Float32", "Float64", "category"])
def test_nullable_and_categorical(dtype):
    p = people(3).assign(value=pd.Series([1, None, 3], dtype=dtype))
    assert ranks(p) == [1, pd.NA, 3]
    reject("person_id", fifth, p.assign(person_id=p.value))
    p["sex"] = pd.Series(["male", None, "unknown"], dtype="category")
    a = assign(p, MINIMUM)
    assert labels(a, "minimum_benefit_sex") == ["Men", U, U]


@pytest.mark.parametrize("dtype", ["category", "boolean", "bool"])
def test_boolean_dtypes(dtype):
    values = pd.Series([True], dtype=dtype)
    p = people(1)
    reject("person_id", fifth, p.assign(person_id=values))
    reject("Invalid value", fifth, p.assign(value=values))
    reject("Invalid sex", assign, p.assign(sex=values), MINIMUM)


def test_nullable_blanks():
    p = people(1)
    blank = pd.Series([pd.NA], dtype="boolean")
    reject("value", fifth, p.assign(value=blank))
    reject("sex", assign, p.assign(sex=blank), MINIMUM)


def check_refused_storage(column):
    p = people(len(column))
    reject("person_id", fifth, p.assign(person_id=column))
    reject("value", fifth, p.assign(value=column))
    reject("sex", assign, p.assign(sex=column), MINIMUM)
    h = history(p, [], [])
    for name in h:
        reject(name, labor, p, h.assign(**{name: column[:0]}))


@pytest.mark.parametrize(
    "column",
    [
        pd.Series([1], dtype="Sparse[int64, 0]"),
        pd.Series(pd.arrays.SparseArray([0.0, 5.0, 9.0])),
        pd.Series([True], dtype=pd.SparseDtype(bool, False)),
        pd.Series(pd.to_datetime(["2001-01-01"])),
        pd.Series(pd.to_datetime(["2001-01-01"], utc=True)),
        pd.Series(pd.to_timedelta([1], unit="D")),
        pd.Series(pd.period_range("2001", periods=1, freq="Y")),
        pd.Series([pd.Interval(1, 2)]),
        pd.Series([1j]),
        pd.Series([False]),
        pd.Series([True], dtype="boolean"),
        *(
            [pd.Series([1], dtype=np.longdouble)]
            if np.dtype(np.longdouble).itemsize > 8
            else []
        ),
    ],
    ids=lambda column: str(column.dtype),
)
def test_refused_storage(column):
    check_refused_storage(column)


@pytest.mark.parametrize(
    "dtype, value",
    [
        ("int64[pyarrow]", 1),
        ("double[pyarrow]", 1.0),
        ("string", "male"),
    ],
)
def test_arrow_storage(dtype, value):
    pa = pytest.importorskip("pyarrow")
    if dtype == "string":
        dtype = pd.ArrowDtype(pa.string())
    check_refused_storage(pd.Series([value], dtype=dtype))


@pytest.mark.parametrize("na_value", [pd.NA, np.nan])
@pytest.mark.parametrize("missing", [False, True])
@pytest.mark.parametrize(
    "kind, first, second",
    [("id", "007", "7"), ("code", "male", "female"), ("number", "\t", "")],
)
def test_arrow_text_storage(na_value, missing, kind, first, second):
    pytest.importorskip("pyarrow")
    dtype = pd.StringDtype("pyarrow", na_value=na_value)
    plain = objects(first, None if missing else second)
    text = plain.astype(dtype)
    category = text.astype("category")
    assert category.cat.categories.dtype == dtype

    def read(column):
        frame = pd.DataFrame({"field": column})
        return list(sg._column(frame, "field", kind))

    if kind == "id" and missing:
        for column in (plain, text, category):
            reject("Missing or invalid field", read, column)
    else:
        expected = read(plain)
        np.testing.assert_equal(read(text), expected)
        np.testing.assert_equal(read(category), expected)


def test_column_ignores_string_storage(monkeypatch):
    frame = pd.DataFrame({"sex": pd.Series(["male"], dtype="string[python]")})

    def fail(self):
        pytest.fail("Unexpected StringDtype.storage lookup")

    monkeypatch.setattr(
        pd.StringDtype, "storage", property(fail), raising=False
    )
    assert list(sg._column(frame, "sex", "code")) == ["male"]


@pytest.mark.parametrize(
    "dtype",
    [
        *(
            f"{kind}{bits}"
            for kind in ("int", "uint", "Int", "UInt")
            for bits in (8, 16, 32, 64)
        ),
        "float16",
        "float32",
        "float64",
        "Float32",
        "Float64",
        "object",
        "category",
    ],
)
def test_allowed_storage(dtype):
    values = pd.Series([1, 2], dtype=dtype)
    p = people(2).assign(value=values)
    assert ranks(p) == [1, 3]
    if "float" not in dtype.lower():
        p = p.assign(person_id=values)
        assert labels(assign(p, FIFTH, POOL, [fifth(p)]), DM) == [
            "Lowest",
            "Middle",
        ]
    h = pd.DataFrame(columns=[*KEY, "year", "total_earnings"], dtype=dtype)
    assert labor(p, h).frame.iloc[:, 1:].values.tolist() == [[0, 41]] * 2


def test_numpy_object_numbers():
    types = {np.dtype(c).type for c in np.typecodes["AllInteger"]}
    if np.dtype(np.longdouble).itemsize == 8:
        types.add(np.longdouble)
    p = people(3)
    for kind in types:
        values = objects(kind(1), kind(2), kind(3))
        assert ranks(p.assign(value=values)) == [1, 2, 4]


@pytest.mark.parametrize("missing", [np.nan, pd.NA])
def test_text_storage(missing):
    dtype = pd.StringDtype(storage="python", na_value=missing)
    p = people(2).assign(
        person_id=pd.Series(["1", "2"], dtype=dtype),
        sex=pd.Series(["male", None], dtype=dtype),
        value=pd.Series(["\t", None], dtype=dtype),
    )
    assert labels(assign(p, MINIMUM), "minimum_benefit_sex") == ["Men", U]
    assert ranks(p) == [pd.NA, pd.NA]
    reject("value", fifth, p.assign(value=pd.Series(["7", None], dtype=dtype)))
    h = pd.DataFrame(columns=[*KEY, "year", "total_earnings"], dtype=dtype)
    assert labor(p, h).frame.iloc[0, 1:].tolist() == [0, 41]


def test_category_with_300_levels():
    p = people(300)
    assert ranks(p.astype({"value": "category"})) == ranks(p)


@pytest.mark.parametrize("level", [1j, pd.Timestamp("2001-01-01")])
def test_unused_levels(level):
    p = people(1)
    blank = pd.Categorical([None], categories=[level])
    assert ranks(p.assign(value=blank)) == [pd.NA]
    a = assign(p.assign(sex=blank), MINIMUM)
    assert reasons(a, "minimum_benefit_sex") == {"missing": 1}
    present = pd.Categorical([level])
    reject("value", fifth, p.assign(value=present))
    reject("sex", assign, p.assign(sex=present), MINIMUM)
    mixed = pd.Categorical([1], categories=objects(1, level))
    assert ranks(p.assign(person_id=mixed, value=mixed)) == [1]


@pytest.mark.parametrize("cell", ["female", UserString("female")])
def test_hierarchical_columns(cell):
    p = pd.DataFrame({("person_id", ""): [1], ("sex", "male"): [cell]})
    reject("person_id", assign, p, MINIMUM)
    p = people(1)
    p.columns = pd.MultiIndex.from_product([p.columns, ["field"]])
    reject("person_id", fifth, p)


@pytest.mark.parametrize("column", ["person_id", "value", "sex"])
def test_repeated_column(column):
    p = people(1)
    repeated = pd.concat([p, p[[column]]], axis=1)
    if column == "sex":
        reject(column, assign, repeated, MINIMUM)
    else:
        reject(column, fifth, repeated)


def test_repeated_unused_column():
    p = people(1)
    repeated = pd.concat([p, p[["value"]]], axis=1)
    assert assign(repeated, MINIMUM).long.equals(assign(p, MINIMUM).long)


def test_sparse_identifiers():
    ids = pd.Series([0.0], dtype=pd.SparseDtype("int64", 0.0))
    p = people(1).assign(person_id=0)
    h = history(p, [1962], [1]).assign(person_id=ids)
    reject("person_id", labor, p, h)
    reject("birth_cohort", fifth, p.assign(birth_cohort=ids), WITHIN)


def test_sparse_numbers():
    p = people(1)
    h = history(p, [1962], [1])
    y = labor(p, h)
    x = pd.arrays.SparseArray([1.0])
    reject("weight", fifth, p.assign(weight=x))
    reject("age", assign, p.assign(age=x), AGE)
    reject("education_years", boom, p.assign(education_years=x), y)
    for name in ("birth_year", "last_year"):
        reject(name, labor, p.assign(**{name: x}), h)
    for name in ("year", "total_earnings", "covered_earnings"):
        reject(name, labor, p, h.assign(**{name: x}))
    saved = fifth(p)
    name = REG.groups[DM].inputs[0]
    frame = saved.frame.assign(**{name: x})
    reject(name, assign, p, FIFTH, POOL, [replace(saved, frame=frame)])
    for name in REG.groups[LAB].inputs:
        frame = y.frame.assign(**{name: x})
        reject(name, boom, p, replace(y, frame=frame))


@pytest.mark.parametrize("base", [int, float, np.int64, np.float64])
def test_number_subclasses(base):
    class Untrusted(base):
        def fail(self, *args):
            raise ValueError("743718.5")

        __int__ = __float__ = __eq__ = __le__ = __ge__ = fail

    column = objects(Untrusted(743718.5))
    p = people(1)
    reject("person_id", fifth, p.assign(person_id=column))
    reject("value", fifth, p.assign(value=column))
    reject("sex", assign, p.assign(sex=column), MINIMUM)


def test_spoofed_scalar_type():
    comparisons = []

    class Meta(type):
        def __eq__(cls, other):
            comparisons.append(other)
            return other is np.int64

    class Untrusted(metaclass=Meta):
        def __int__(self):
            raise ValueError(BAD)

    column = objects(Untrusted())
    p = people(1)
    reject("Invalid value", fifth, p.assign(value=column))
    reject("Missing or invalid person_id", fifth, p.assign(person_id=column))
    reject("Invalid sex", assign, p.assign(sex=column), MINIMUM)
    assert not comparisons


def test_text_subclasses():
    p = people(1)
    a = assign(p.assign(sex=objects(Text("female"))), MINIMUM)
    assert labels(a, "minimum_benefit_sex") == ["Women"]
    reject("value", fifth, p.assign(value=objects(Text(" "))))


def test_numeric_limits():
    limit = 2**51
    x = objects(
        -limit, np.int64(-1), np.float16(0), np.float32(1), np.uint64(limit)
    )
    assert ranks(people(5).assign(value=x)) == [1, 2, 3, 4, 5]
    p = people(2).assign(value=[1, 2])
    assert ranks(p.assign(weight=[limit, limit])) == [1, 3]
    assert ranks(p.assign(weight=[np.nextafter(1.0, 0), 4])) == [1, 1]
    assert ranks(p.assign(weight=[1, 4])) == [1, 2]
    below = np.nextafter(1.0, 0)
    adjacent = p.assign(value=[below, 1.0], weight=[1, 4])
    assert ranks(adjacent) == [1, 1]
    for values, weights in [
        ([2**53, 2**53 + 1], [1, 1]),
        ([2**52 + 1, 2**52 + 2], [1, 4]),
        ([limit, limit + 1], [1, 1]),
        ([-limit - 1, -limit], [1, 1]),
    ]:
        reject("Invalid value", fifth, p.assign(value=values, weight=weights))
    heavy = p.assign(weight=[10**16 - 1, 4 * 10**16 + 1])
    reject("Invalid weight", fifth, heavy)
    tiny = Fraction(1, 10**400)
    light = people(2).assign(weight=objects(tiny, tiny))
    reject("Invalid weight", fifth, light)
    ties = people(7).assign(value=[10, 20, 20, 20, 50, 60, 70])
    assert ranks(ties.assign(weight=[1] * 6 + [0])) == [1, 1, 1, 1, 4, 5, 5]


def test_float_limits():
    limit = 2**51
    p = people(2)
    assert ranks(p.assign(value=[limit - 1, limit], weight=[1, 4])) == [1, 2]
    assert ranks(p.assign(weight=[limit, limit - 1])) == [1, 3]
    assert ranks(p.assign(weight=5e-324)) == [1, 3]
    for end in (limit, -limit):
        outside = np.nextafter(float(end), 2.0 * end)
        reject("value", fifth, p.assign(value=[0, outside]))
        reject("value", fifth, p.assign(value=objects(0, outside)))


def test_zero_weight_midpoint():
    a = 2**50
    p = people(3).assign(value=[a, a + 0.5, a + 0.75], weight=[1, 0, 4])
    weighted = p.weight > 0
    for group, choices in [(DM, POOL), (OWN, {}), (SHARED, {})]:
        actual = fifth(p, choices, group).frame.loc[weighted]
        expected = fifth(p.loc[weighted], choices, group).frame
        pd.testing.assert_frame_equal(actual, expected)
    for table in (BOOM, OTHER):
        y = labor(p, history(p, [], []))
        full = boom(p, y, table=table)
        subset = boom(p.loc[weighted], y, table=table)
        for group in (OWN, SHARED):
            rows = np.array(labels(full, group))[weighted]
            assert rows.tolist() == labels(subset, group)


def test_fractional_ranks():
    assert ranks(people(2).assign(value=[0.125, 0.25])) == [1, 3]


def test_interleaved_cohorts():
    p = people(3).assign(birth_cohort=["A", "B", "A"])
    assert ranks(p, WITHIN) == [1, 1, 3]


def test_private_cohort():
    p = people(2).assign(birth_cohort=["A", "cohort-238517"], weight=[1, 0])
    reject(f"{DM} needs positive weight", fifth, p, WITHIN)


def test_unsigned_join():
    p = people(1).assign(person_id=-1)
    high = pd.Series([2**64 - 1], dtype="uint64")
    built = fifth(p.assign(person_id=high))
    reject("missing a person", assign, p, FIFTH, POOL, [built])


def test_unsigned_history():
    p = people(1).assign(person_id=-1)
    h = history(p, range(1962, 1966), 1)
    h["person_id"] = np.full(4, 2**64 - 1, dtype="uint64")
    y = labor(p, h, rule=sg.YearsRule(22, 25))
    assert y.frame.iloc[0, 1:].tolist() == [0, 4]


def test_reordered_key():
    p = people(4).assign(person_id=[0, 0, 1, 1], draw=[0, 1, 0, 1])
    item = fifth(p, key=["draw", "person_id"])
    a = assign(p, FIFTH, POOL, [item], ["person_id", "draw"])
    assert labels(a, DM) == ["Lowest", "Second", "Middle", "Fourth"]


def test_identifier_kinds():
    p = people(1).assign(draw=1)
    text = p.astype({"person_id": "string"})
    for left, right in ((p, text), (text, p)):
        h = history(right, [1962], [1])
        reject("person_id", labor, left, h)
        reject("Incompatible person_id", labor, left, h, key=["draw"])
        assert labor(left, h[:0]).frame.iloc[0, 1:].tolist() == [0, 41]
        item = fifth(right, key=["draw", "person_id"])
        reject("person_id", assign, left, FIFTH, POOL, [item], ["draw"])


@pytest.mark.parametrize("second", [1, Text("b")])
def test_text_first(second):
    reject(
        "person_id", fifth, people(2).assign(person_id=objects("a", second))
    )


def test_nonadjacent_key():
    reject("repeats a key", fifth, people(3).assign(person_id=[1, 2, 1]))


def test_empty_code():
    reject("sex", assign, people(1).assign(sex=""), MINIMUM)


def test_married():
    p = people(1).assign(sex="female", marital_status="married")
    a = boom(p, labor(p, history(p, [], [])))
    assert labels(a, MAR) == ["Married"]
    assert labels(a, CROSS) == ["Female: Married"]


@pytest.mark.parametrize("rank", [0, 6])
def test_invalid_rank(rank):
    p = people(1)
    item = fifth(p)
    name = REG.groups[DM].inputs[0]
    frame = item.frame.assign(**{name: rank})
    reject(name, assign, p, FIFTH, POOL, [replace(item, frame=frame)])


@pytest.mark.parametrize("low,high", [(5, 4), (0, 42)])
def test_invalid_bounds(low, high):
    p = people(1)
    item = labor(p, history(p, [], []))
    frame = item.frame.copy()
    frame[list(REG.groups[LAB].inputs)] = [low, high]
    reject("invalid bounds", boom, p, replace(item, frame=frame))


@pytest.mark.parametrize("amount,worked", [(0.5, 1), (5e-324, 1), (-0.0, 0)])
def test_positive_earnings(amount, worked):
    p = people(1)
    y = labor(p, history(p, [1962], [amount]), rule=sg.YearsRule(22, 22))
    assert y.frame.iloc[0, 1:].tolist() == [worked, worked]


@pytest.mark.parametrize("amount", [-1, np.inf])
def test_unused_total(amount):
    p = people(1)
    h = history(p, [1962], [amount]).assign(covered_earnings=1)
    choices = dict(TOTAL, labor_force_year="LFE_POSITIVE_COVERED_EARNINGS")
    reject("total_earnings", labor, p, h, choices)


@pytest.mark.parametrize(
    "pid,year", [(7, 1962), (838383, 1900), (838383, 1962)]
)
def test_private_duplicate(pid, year):
    p = people(1)
    h = history(p, objects(year, float(year)), [1, None])
    h["person_id"] = objects(pid, np.uint64(pid))
    reject("Repeated person_id and year", labor, p, h)


@pytest.mark.parametrize("percent", [None, np.float32(50)])
def test_plain_rule(percent):
    p = people(1)
    choices = dict(TOTAL, missing_years="OBSERVED_SHARE") if percent else TOTAL
    rule = sg.YearsRule(np.uint8(22), 62.0, percent)
    years = labor(p, history(p, [], []), choices, rule)
    built = [years, fifth(p, {}, OWN), fifth(p, {}, SHARED)]
    options = dict(choices, education="SC_IN_HS")
    result = sg.assign_table(
        REG, BOOM, p, key=KEY, choices=options, built=built
    )
    expected = sg.YearsRule(22, 62, 50 if percent else None)
    assert (
        result.scheme.scheme_id
        == sg.table_scheme(REG, BOOM, options, expected).scheme_id
    )
    assert json.loads(json.dumps(result.provenance))["rule"] == asdict(
        expected
    )
    assert all(
        type(v) is int or v is None for v in result.provenance["rule"].values()
    )


def test_exact_share_threshold():
    p = people(1).assign(last_year=2039)
    h = history(p, range(1940, 1969), 1)
    choices = dict(TOTAL, missing_years="OBSERVED_SHARE")
    y = labor(p, h, choices, sg.YearsRule(0, 99, 29))
    assert y.frame.iloc[0, 1:].tolist() == [100, 100]


def test_cleaned_history():
    pid = 2**64 - 1
    p = people(1).assign(person_id=objects(pid))
    h = history(people(1), objects(1962, np.float32(1962)), [1, None])
    h["person_id"] = objects(np.uint64(pid), pid)
    for pct in (None, 50):
        choice = dict(TOTAL, missing_years="OBSERVED_SHARE") if pct else TOTAL
        rule = sg.YearsRule(22, 25, pct)
        reject("Repeated person_id and year", labor, p, h, choice, rule)
        y = labor(p, h[:1], choice, rule)
        expected = [pd.NA, pd.NA] if pct else [1, 4]
        assert y.frame.iloc[0, 1:].tolist() == expected
    h = h.assign(year=objects(np.uint64(1962), np.float64(1963)))
    assert labor(p, h).frame.iloc[0, 1:].tolist() == [1, 41]


def test_birth_windows():
    p = people(3).assign(birth_year=[1940, 1941, 1942])
    h = pd.DataFrame(dict(person_id=p.person_id, year=1963, total_earnings=1))
    y = labor(p, h, rule=sg.YearsRule(22, 22))
    assert y.frame.iloc[:, 1:].values.tolist() == [[0, 1], [1, 1], [0, 1]]


def test_window_examples():
    share = dict(TOTAL, missing_years="OBSERVED_SHARE")
    missing = [pd.NA] * 2
    for start, amounts, age, end, pct, bounds, estimate in [
        (1961, [1, 1, 0, 0, 1, 1], 25, 1965, 50, [2, 2], [2, 2]),
        (1962, [1, 0, None], 25, 1965, 50, [1, 3], [2, 2]),
        (1962, [1, 0], 25, 1965, 50, [1, 3], [2, 2]),
        (1962, [1, 0], 25, 1965, 51, [1, 3], missing),
        (1962, [1, 1, 1], 25, 1964, 50, missing, missing),
        (1962, [1], 22, 1962, 50, [1, 1], [1, 1]),
        (1962, [None], 22, 1962, 50, [0, 1], missing),
        (1962, [], 22, 1962, 50, [0, 1], missing),
    ]:
        p = people(1).assign(last_year=end)
        h = history(p, range(start, start + len(amounts)), amounts)
        y = labor(p, h, rule=sg.YearsRule(22, age))
        assert y.frame.iloc[0, 1:].tolist() == bounds
        y = labor(p, h, share, sg.YearsRule(22, age, pct))
        if estimate is missing:
            assert y.frame.iloc[0, 1:].isna().all()
        else:
            assert y.frame.iloc[0, 1:].tolist() == estimate


def test_rule_limits():
    p = people(1).assign(birth_year=0, last_year=2**63 - 1)
    h = history(p, [], [])
    ages = [(-1, 0), (0, 121), (121, 121), (0, 2**63 - 1), (0, 2**64)]
    for first, last in ages:
        reject("invalid ages", labor, p, h, TOTAL, sg.YearsRule(first, last))
    for bad in [*NON_NUMBERS, None, 1.5, float("inf")]:
        reject("invalid ages", labor, p, h, TOTAL, sg.YearsRule(bad, 62))
        reject("invalid ages", labor, p, h, TOTAL, sg.YearsRule(0, bad))
        share = dict(TOTAL, missing_years="OBSERVED_SHARE")
        rule = sg.YearsRule(0, 62, bad)
        reject("min_observed_percent", labor, p, h, share, rule)
    reject("Invalid last_year", labor, p, h)
    rule = sg.YearsRule(np.uint8(0), 120.0)
    y = labor(p.assign(last_year=120), h, rule=rule)
    assert y.frame.iloc[0, 1:].tolist() == [0, 121]


def test_age_privacy():
    with pytest.raises(sg.SourceGroupError, match="^Invalid age$") as exc:
        assign(people(1).assign(age=121), AGE)
    assert exc.value.__context__ is exc.value.__cause__ is None


def test_private_errors(monkeypatch):
    def refuse(*args, **kwargs):
        raise gb.GroupBreakdownError(f"row 713 {BAD}") from ValueError(BAD)

    p = people(1)
    monkeypatch.setattr(gb, "weighted_quintile_ranks", refuse)
    reject(DM, fifth, p)
    monkeypatch.setattr(gb, "assign_groups", refuse)
    reject(MINIMUM, assign, p, MINIMUM)


def test_missing_bound():
    p = people(1)
    y = labor(p, history(p, [], []), rule=sg.YearsRule(22, 22))
    assert labels(boom(p, y), LAB) == ["Less than 20 years"]
    for column in REG.groups[LAB].inputs:
        frame = y.frame.assign(**{column: None})
        a = boom(p, replace(y, frame=frame))
        assert reasons(a, LAB) == {"code:history_incomplete": 1}


def test_enum_reasons():
    p = people(2).assign(marital_status=objects(Marital.SEP, "separated"))
    y = labor(p, history(p, [], []))
    for table in (BOOM, OTHER):
        a = boom(p, y, table=table)
        for group in (MAR, CROSS):
            assert reasons(a, group) == {"code:separated": 2}
            assert labels(a, group) == [U, U]
    codes = objects(Marital.UNKNOWN, "unknown", Sex.MALE, np.str_("female"))
    a = assign(people(4).assign(sex=codes), MINIMUM)
    assert labels(a, "minimum_benefit_sex") == [U, U, "Men", "Women"]
    assert reasons(a, "minimum_benefit_sex") == {"code:unknown": 2}


def test_table_six_reasons():
    p = people(2).assign(sex=["unknown", None])
    a = assign(p, MINIMUM)
    counts = reasons(a, "minimum_benefit_sex")
    assert counts == {"code:unknown": 1, "missing": 1}


def test_boomers_unknown():
    p = people(1)
    y = labor(p, history(p, [], []))
    for table in (BOOM, OTHER):
        for code in ("unknown", Marital.UNKNOWN):
            bad = p.assign(sex=objects(code))
            reject("Invalid sex", boom, bad, y, table=table)


def test_race_codes():
    codes = ["Hispanic", "Other", "White, non-hispanic", "Black, non-hispanic"]
    p = people(5).assign(race_ethnicity_report4=objects(*codes, None))
    y = labor(p, history(p, [], []))
    for table in (BOOM, OTHER):
        a = boom(p, y, table=table)
        assert labels(a, RACE) == [*codes, U]
        assert reasons(a, RACE) == {"missing": 1}


def test_all_crosses():
    pairs = list(product(["male", "female", None], statuses))
    sex, marital = zip(*pairs, strict=True)
    p = people(len(pairs)).assign(sex=sex, marital_status=marital)
    y = labor(p, history(p, [], []))
    for table in (BOOM, OTHER):
        a = boom(p, y, table=table)
        for row in REG.groups[CROSS].rows:
            s, m = row.codes[0].split(":")
            expected = a.mask(SEX, s) & a.mask(MAR, m)
            assert expected.sum() == 1
            assert (a.mask(CROSS, row.key) == expected).all()
        counts = {f"code:{c}": 2 for c in REG.groups[MAR].unclassified}
        assert reasons(a, CROSS) == counts | {"missing": 11}


def test_shared_ranks():
    p = people(6).assign(value=[5, 4, 3, 2, 1, None])
    saved = fifth(p, {}, SHARED)
    expected = pd.Series([5, 4, 3, 2, 1, pd.NA], dtype="Int64")
    pd.testing.assert_series_equal(
        saved.frame.iloc[:, -1], expected, check_names=False
    )


def test_shared_pool():
    p = people(10).assign(birth_cohort=list("AAAAABBBBB"))
    shared = p.assign(value=-p.value)
    h = history(p, [1962, 1963], [1, None])
    originals = [f.copy() for f in (p, shared, h)]
    built = [labor(p, h), fifth(p, {}, OWN), fifth(shared, {}, SHARED)]
    snapshots = [b.frame.copy() for b in built]
    expected = [1, 1, 2, 2, 3, 3, 4, 4, 5, 5]
    assert built[1].frame.iloc[:, -1].tolist() == expected
    assert built[2].frame.iloc[:, -1].tolist() == expected[::-1]
    subset = p.iloc[[9, 1, 3]]
    draws = pd.concat([subset.assign(draw=i) for i in range(2)])
    for table in (BOOM, OTHER):
        a = assign(draws, table, CHOICES, built, ["draw", *KEY])
        own_rows = ["5th Quintile", "1st Quintile", "2nd Quintile"]
        shared_rows = ["1st Quintile", "5th Quintile", "4th Quintile"]
        assert labels(a, OWN) == own_rows * 2
        assert labels(a, SHARED) == shared_rows * 2
    for frame, original in zip((p, shared, h), originals, strict=True):
        pd.testing.assert_frame_equal(frame, original)
    for b, frame in zip(built, snapshots, strict=True):
        pd.testing.assert_frame_equal(b.frame, frame)


def test_option_metadata():
    for table, spec in REG.tables.items():
        keys = [k for g in spec.groups for k in REG.groups[g].choices]
        choices = [
            [v for v, opt in REG.choices[k].options.items() if not opt.refused]
            for k in keys
        ]
        for picks in product(*choices):
            options = dict(zip(keys[::-1], picks[::-1], strict=True))
            rule = None
            parts = [table, *(p.lower() for p in picks)]
            if LAB in spec.groups:
                share = "OBSERVED_SHARE" in picks
                rule = sg.YearsRule(22, 62, 50 if share else None)
                parts.append("ages_22_62_share_50" if share else "ages_22_62")
            scheme = sg.table_scheme(REG, table, options, rule)
            assert scheme.scheme_id == "__".join(parts)
            for name in spec.groups:
                group = REG.groups[name]
                dimension = scheme.dimension(name)
                selected = [
                    REG.choices[k].options[options[k]] for k in group.choices
                ]
                notes = tuple(x.text for x in (*group.gaps, *selected))
                assert dimension.notes == notes
                for option in selected:
                    if option.bounds:
                        bounds = tuple(
                            (c.lower, c.upper) for c in dimension.categories
                        )
                        assert bounds == option.bounds
