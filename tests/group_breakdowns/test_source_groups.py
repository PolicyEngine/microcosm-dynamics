"""Compared-table group assignment on invented people only."""

from dataclasses import asdict, replace
from enum import Enum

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
    p = people(2).assign(age=[50.0, 62.0], education_years=[12.0, 16.0])
    p = p.assign(**dict.fromkeys([group, *groups, EDU + "_"], 7.5))
    p.index.name = "person_id"
    a = assign(p, AGE, key=[*KEY, "age", group])
    assert labels(a, group) == ["50-61", "62-64"]
    y = labor(p, history(p, [], []))
    a = boom(p, y, key=[*KEY, "education_years", *groups, EDU + "_"])
    assert labels(a, EDU) == ["High school graduate", "College graduate"]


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
        reject(text, assign, other, FIFTH, POOL, built, key)
    p = p.assign(person_id=[1, 2])
    built = [fifth(p, key=key)]
    a = assign(p.astype({"person_id": "float64"}), FIFTH, POOL, built, key)
    assert labels(a, DM) == ["Lowest", "Middle"]
    other = p.astype({"person_id": str})
    reject(text, assign, other, FIFTH, POOL, built, key)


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
