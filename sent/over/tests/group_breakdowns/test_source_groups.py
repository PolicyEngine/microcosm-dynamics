"""The groups of the compared tables: who lands in which row, and what isn't
taken.

Every invented value is drawn from one generator. The other numbers are the
register's or the module's limits, and a comment says which. Each expected
answer is worked out here from the register's words, one person at a time.
"""

import json
import re
from collections import Counter
from copy import deepcopy
from dataclasses import replace
from decimal import Decimal
from enum import Enum, IntEnum
from fractions import Fraction
from hashlib import sha256
from itertools import product
from math import inf, nan
from types import MappingProxyType, SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.estimates import group_breakdown as gb
from populace_dynamics.group_breakdowns import source_groups as sg
from populace_dynamics.group_breakdowns.compared_tables import (
    REGISTER_FILE,
    load_register,
)

try:
    import pyarrow
except ImportError:
    pyarrow = None

RNG = np.random.default_rng([2376621269, 2])
REGISTER, RAW = load_register(), json.loads(REGISTER_FILE.read_bytes())
TABLES, GROUPS, CHOICES = RAW["tables"], RAW["groups"], RAW["choices"]
FIGURE_2, FIGURE_3 = "details_matter_figure_2", "details_matter_figure_3"
TABLE_19, TABLE_21 = "boomers_table_19", "boomers_table_21"
TABLE_6 = "minimum_benefit_table_6_2025"
GENDER, SEX = "boomers_gender", "minimum_benefit_sex"
MARITAL, CROSSED = "boomers_marital", "boomers_gender_marital"
RACE, SCHOOL = "boomers_race", "boomers_education"
OWN, SHARED = "boomers_own_earnings", "boomers_shared_earnings"
LABOR, FIGURE_FIFTHS = "boomers_labor_force", "details_matter_shared_earnings"
LOW, HIGH = GROUPS[LABOR]["inputs"]
(REPORT,) = GROUPS[RACE]["inputs"]
OLDEST, MOST_SCHOOL = 120, 17  # the module's highest age and school years
LARGEST = 2**51  # decision 10, for every number that isn't an identifier
PERSON = ("person_id",)
# Every name that a message may hold. What is left of it may hold no digit.
NAMES = {*TABLES, *GROUPS, *CHOICES}
NAMES |= {c for g in GROUPS.values() for c in g["inputs"]}
NAMES |= {o for c in CHOICES.values() for o in c["options"]}
SECRETS = set()


def word():
    """Ten to fifteen drawn letters: longer than chance could repeat."""
    letters = list("abcdefghijklmnopqrstuvwxyz")
    return "".join(RNG.choice(letters, RNG.integers(10, 16)))


def secret():
    """A drawn word that stands for a person's value."""
    new = word()
    SECRETS.add(new)
    return new


def whole(low, high):
    """A drawn whole number, from low to high."""
    return int(RNG.integers(low, high, endpoint=True))


def part():
    """A drawn number above 0, and at most 1."""
    return 1 - float(RNG.random())


def shuffled(items):
    items = list(items)
    return [items[i] for i in RNG.permutation(len(items))]


def some(items):
    return shuffled(items)[0]


def spread(items, size):
    """Each item as often as size allows, in a drawn order."""
    items = shuffled(items)
    return shuffled(items[i % len(items)] for i in range(size))


def put(values, at, new):
    return [*values[:at], new, *values[at + 1 :]]


def refused(names, call, *args, **kwargs):
    """Refused by name, with nothing of a person's in it or behind it."""
    with pytest.raises(sg.SourceGroupError) as caught:
        call(*args, **kwargs)
    error, text = caught.value, str(caught.value)
    assert error.__cause__ is None and error.__context__ is None
    for name in [names] if isinstance(names, str) else names:
        assert name in text
    for name in sorted(NAMES, key=len, reverse=True):
        text = text.replace(name, "")
    assert not re.search(r"\d", text), text
    assert not any(value in text for value in SECRETS), text
    return text


# Columns that a caller names.
OWN_VALUE, SHARED_VALUE, WEIGHT, DRAW = (word() for _ in range(4))
VALUES = {OWN: OWN_VALUE, SHARED: SHARED_VALUE, FIGURE_FIFTHS: SHARED_VALUE}

# A case is a table, its choices and a rule. The people are plain lists.


def cells(values):
    """An object column that holds each value as it is."""
    out = np.empty(len(values), dtype=object)
    for i, value in enumerate(values):
        out[i] = value
    return pd.Series(out, dtype=object)


def frame(columns):
    """Plain columns, under an index that repeats itself."""
    out = pd.DataFrame({name: cells(v) for name, v in columns.items()})
    return out.set_axis(RNG.integers(0, len(out) + 1, len(out)), axis=0)


def frames_of(plain):
    return {place: frame(columns) for place, columns in plain.items()}


def changed(plain, place, **columns):
    return plain | {place: plain[place] | columns}


def swapped(frames, place, column, series):
    """The frames with one column stored as the series is."""
    old = frames[place]
    new = old.assign(**{column: series.set_axis(old.index)})
    return frames | {place: new}


def open_options(choice):
    options = CHOICES[choice]["options"].items()
    return [name for name, option in options if "refused" not in option]


def choices_of(groups):
    """Every set of allowed options for the choices that groups need."""
    names = [c for g in groups for c in GROUPS[g]["choices"]]
    picks = product(*(open_options(c) for c in names))
    return [dict(zip(names, pick, strict=True)) for pick in picks]


def own(group, choices):
    """The choices that one group needs."""
    return {c: choices[c] for c in GROUPS[group]["choices"]}


def drawn_rule(choices, years):
    """A first and a last age, and a share for the option that takes one."""
    first = whole(15, 30)
    share = choices.get("missing_years") == "OBSERVED_SHARE"
    return sg.YearsRule(first, first + years, whole(1, 100) if share else None)


def listed(group):
    """Each code that a group takes, and a blank."""
    codes = [c for row in GROUPS[group]["rows"] for c in row["codes"]]
    return [*codes, *GROUPS[group]["unclassified"], None]


def drawn_history(ids, born, rule, counted):
    """Years of earnings, from before the first age until after the last.

    If counted, the first person worked no year, the next one year, and so
    on up to every year, and covered amounts say the opposite of total ones.
    The others have years that are absent, blank, worked or not worked.
    """
    first, last, margin = rule.first_age, rule.last_age, whole(1, 3)
    width, rows = last - first + 1, []
    for i, (person, birth) in enumerate(zip(ids, born, strict=True)):
        worked = shuffled([True] * i + [False] * (width - i))
        seen, clear, busy = (some((1, part())) for _ in "abc")
        for age in range(first - margin, last + margin + 1):
            pay = [whole(1, 2_000), whole(1, 2_000)]
            if counted and i <= width:
                if first <= age <= last:
                    pay[worked[age - first]] = 0
            elif part() > seen:
                continue
            else:
                pay = [x if part() <= busy else 0 for x in pay]
                pay = [x if part() <= clear else None for x in pay]
            rows.append((person, birth + age, *pay))
    names = ("person_id", "year", "total_earnings", "covered_earnings")
    columns = map(list, zip(*shuffled(rows), strict=True))
    return dict(zip(names, columns, strict=True))


def drawn_sample(ids):
    """The whole sample, with ties, blanks and people of no weight.

    The first three people have a weight and a value, one in each cohort.
    """
    size, cohorts = len(ids), shuffled(range(1, 128))[:3]  # as in an int8
    order = shuffled(range(size))
    sample = {
        "person_id": ids,
        "birth_cohort": [*cohorts, *(some(cohorts) for _ in ids[3:])],
        WEIGHT: [whole(1 if i < 3 else 0, 9) for i in range(size)],
    }
    for name in (OWN_VALUE, SHARED_VALUE):
        sample[name] = [
            whole(-2 * size, 4 * size) if i < 3 or part() < 0.9 else None
            for i in range(size)
        ]
    return {name: [v[i] for i in order] for name, v in sample.items()}


def scene(case, size, ids=None, counted=False):
    """People, their histories and the whole sample that they come from."""
    table, _, rule = case
    if not ids:  # numbers in a row, so large that a float64 merges them
        start = whole(2**60, 2**61)
        ids = shuffled(range(start, start + size + size // 2))
    sexes = SEX if table == TABLE_6 else GENDER
    pairs = spread(product(listed(sexes), listed(MARITAL)), size)
    # Invented birth years, early enough for a float16 to count every year.
    born = [whole(1900, 1950) for _ in ids]
    late = [
        0 if counted and i < size // 2 else some((-1, 0, 1))
        for i in range(size)
    ]
    people = {
        "person_id": ids[:size],
        "sex": [sex for sex, _ in pairs],
        "marital_status": [marital for _, marital in pairs],
        REPORT: spread(listed(RACE), size),
        "education_years": spread([*range(MOST_SCHOOL + 1), None], size),
        "age": spread([*range(OLDEST + 1), None], size),
        "birth_year": born[:size],
        "last_year": [born[i] + rule.last_age + late[i] for i in range(size)],
    }
    for name in ("birth_year", "last_year"):
        people[name][-whole(1, 3)] = None
    history = drawn_history(ids, born, rule, counted)
    return dict(people=people, history=history, population=drawn_sample(ids))


PEOPLE, SAMPLE = 12, 18  # the sizes of a small scene


def small(table, ids=None):
    """A small scene, with ids that every whole-number type holds."""
    choices = some(choices_of(TABLES[table]["groups"]))
    if table == FIGURE_3:
        choices["fifth_population"] = "WITHIN_BIRTH_COHORT"
    case = table, choices, drawn_rule(choices, years=whole(4, 9))
    ids = ids or shuffled(range(1, 128))[:SAMPLE]
    return case, scene(case, PEOPLE, ids)


# The answer, worked out from the register's words.


def printed(label):
    """A band's limits, as its printed label gives them."""
    numbers = [int(n) for n in re.findall(r"\d+", label)]
    if label.startswith("Less than"):
        return None, numbers[0] - 1
    if "+" in label or "or more" in label:
        return numbers[0], None
    return tuple(numbers)


def band_of(group, value, limits=None):
    if value is None:
        return "missing"
    rows = GROUPS[group]["rows"]
    limits = limits or [printed(row["label"]) for row in rows]
    for row, (low, high) in zip(rows, limits, strict=True):
        if (low is None or value >= low) and (high is None or value <= high):
            return row["key"]
    return "outside_bands"


def code_of(group, code):
    if code is None:
        return "missing"
    for row in GROUPS[group]["rows"]:
        if code in row["codes"]:
            return row["key"]
    assert code in GROUPS[group]["unclassified"]
    return f"code:{code}"


def crossed(sex, marital):
    """The row whose label joins the two labels, as the table prints it."""
    keys = code_of(GENDER, sex), code_of(MARITAL, marital)
    if "missing" in keys:
        return "missing"
    if ":" in keys[1]:
        return keys[1]
    rows = [r for g in (GENDER, MARITAL) for r in GROUPS[g]["rows"]]
    label = ": ".join(r["label"] for r in rows if r["key"] in keys)
    rows = GROUPS[CROSSED]["rows"]
    return next(row["key"] for row in rows if row["label"] == label)


def worked_years(birth, end, seen, choices, rule):
    """The fewest and the most years that a person can have worked."""
    if birth is None or end is None or end < birth + rule.last_age:
        return None, None
    ages = range(rule.first_age, rule.last_age + 1)
    known = [seen[birth + a] for a in ages if seen.get(birth + a) is not None]
    worked = sum(amount > 0 for amount in known)
    if choices["missing_years"] == "BOUNDS":
        return worked, worked + len(ages) - len(known)
    if 100 * len(known) < rule.min_observed_percent * len(ages):  # percent
        return None, None
    # A year that isn't full doesn't count: 19.5 is "less than 20 years".
    return (int(Fraction(worked, len(known)) * len(ages)),) * 2


def years_of(case, plain):
    _, choices, rule = case
    column = choices["labor_force_year"].removeprefix("LFE_POSITIVE_").lower()
    history, people = plain["history"], plain["people"]
    seen = {person: {} for person in people["person_id"]}
    names = ("person_id", "year", column)
    for person, year, amount in zip(*map(history.get, names), strict=True):
        seen.setdefault(person, {})[year] = amount
    names = ("person_id", "birth_year", "last_year")
    return [
        worked_years(birth, end, seen[person], choices, rule)
        for person, birth, end in zip(*map(people.get, names), strict=True)
    ]


def cuts(sample):
    """Four cuts, each halfway between the values on its two sides."""
    total = sum(weight for _, weight in sample)
    upto, running = {}, 0
    for value, weight in sorted(sample):
        running += weight
        upto[value] = running
    for k in range(1, 5):  # four cuts make five fifths
        low = next(v for v in upto if 5 * upto[v] >= k * total)
        high = next(v for v in upto if 5 * upto[v] > k * total)
        yield (low + high) / 2


def ranks_of(values, weights, cohorts):
    """Each person's fifth, by exact fractions. A value on a cut is below."""
    samples = {}
    for value, weight, cohort in zip(values, weights, cohorts, strict=True):
        if value is not None:
            pair = Fraction(value), Fraction(weight)
            samples.setdefault(cohort, []).append(pair)
    found = {cohort: [*cuts(sample)] for cohort, sample in samples.items()}
    return [
        None if v is None else 1 + sum(cut < v for cut in found[c])
        for v, c in zip(values, cohorts, strict=True)
    ]


def fifths_of(group, choices, sample):
    cohorts = [None] * len(sample["person_id"])
    if choices.get("fifth_population") == "WITHIN_BIRTH_COHORT":
        cohorts = sample["birth_cohort"]
    return ranks_of(sample[VALUES[group]], sample[WEIGHT], cohorts)


def fifth_row(group, rank):
    rows = {row["rank"]: row["key"] for row in GROUPS[group]["rows"]}
    return rows.get(rank, "missing")


def answer(case, plain):
    """Each person's row in each group, or why there is none."""
    (table, choices, _), people, rows = case, plain["people"], {}
    for name in TABLES[table]["groups"]:
        values = people.get(GROUPS[name]["inputs"][0])
        if name == LABOR:
            ends = [
                {band_of(name, y) for y in p} for p in years_of(case, plain)
            ]
            unsure = "code:history_incomplete"
            rows[name] = [
                unsure if len(e) > 1 or "missing" in e else e.pop()
                for e in ends
            ]
        elif name in VALUES:
            sample = plain["population"]
            ranks = fifths_of(name, choices, sample)
            rank = dict(zip(sample["person_id"], ranks, strict=True))
            ids = people["person_id"]
            rows[name] = [fifth_row(name, rank[p]) for p in ids]
        elif name == SCHOOL:
            option = CHOICES["education"]["options"][choices["education"]]
            rows[name] = [band_of(name, v, option["bounds"]) for v in values]
        elif name == CROSSED:
            rows[name] = [*map(crossed, values, people["marital_status"])]
        else:
            find = band_of if GROUPS[name]["kind"] == "band" else code_of
            rows[name] = [find(name, v) for v in values]
    return rows


# The code's answer.


def prepared(table):
    """The table's groups that need a Built."""
    groups = TABLES[table]["groups"]
    return [g for g in groups if g == LABOR or g in VALUES]


def build(group, frames, choices, rule, key=PERSON):
    """Build one group, with the choices and the rule as they are given."""
    if group == LABOR:
        people, history = frames["people"], frames["history"]
        return sg.build_labor_force_years(
            REGISTER,
            group,
            people,
            history,
            key=key,
            choices=choices,
            rule=rule,
        )
    return sg.build_fifths(
        REGISTER,
        group,
        frames["population"],
        key=key,
        value=VALUES.get(group, OWN_VALUE),
        weight=WEIGHT,
        choices=choices,
    )


def assign(case, people, built, key=PERSON):
    table, choices, _ = case
    return sg.assign_table(
        REGISTER, table, people, key=key, choices=choices, built=built
    )


def run(case, frames, key=PERSON, edit=dict.values):
    """Build what the table needs, then assign its people."""
    table, choices, rule = case
    built = {
        g: build(g, frames, own(g, choices), rule) for g in prepared(table)
    }
    return assign(case, frames["people"], shuffled(edit(built)), key)


def same(result, rows, plain, key=PERSON):
    """Every person is in the expected row, once, or counted by reason."""
    keys = [*zip(*(plain["people"][c] for c in key), strict=True)]
    assigned = result.assignment
    assert assigned.n_rows == len(keys)
    assert assigned.key_digest == sha256(repr(keys).encode()).hexdigest()
    reasons = {
        s["key"]: s["unclassified_reasons"]
        for s in assigned.dimension_summaries
    }
    assert set(reasons) == {"total", *rows}
    for name, wanted in rows.items():
        taken = {row["key"] for row in GROUPS[name]["rows"]}
        long = assigned.long[assigned.long["dimension"] == name]
        found = [r if r in taken else "unclassified" for r in wanted]
        assert long["category"].tolist() == found, name
        left = Counter(r for r in wanted if r not in taken)
        assert reasons[name] == dict(left)


def agree(case, plain, frames=None, key=PERSON):
    """The code gives the plain people the rows that the register gives."""
    result = run(case, frames or frames_of(plain), key)
    same(result, answer(case, plain), plain, key)
    return result


CASES = [
    (table, choices)
    for table in TABLES
    for choices in choices_of(TABLES[table]["groups"])
]


@pytest.mark.parametrize(
    ("table", "choices"),
    CASES,
    ids=["-".join([t, *c.values()]) for t, c in CASES],
)
def test_each_person_is_in_the_row_that_the_register_gives(table, choices):
    """Each row, each limit on both sides, each blank and each option."""
    choices = MappingProxyType(choices)
    case = table, choices, drawn_rule(choices, years=whole(40, 60))
    plain = scene(case, size=150, counted=True)  # more than there are ages
    for name, found in answer(case, plain).items():
        assert {row["key"] for row in GROUPS[name]["rows"]} <= set(found)
        unclassified = {f"code:{c}" for c in GROUPS[name]["unclassified"]}
        assert unclassified <= set(found)
        assert name == LABOR or "missing" in found
    frames = frames_of(plain)
    before = {place: f.copy() for place, f in frames.items()}
    agree(case, plain, frames)
    for place, unchanged in before.items():
        pd.testing.assert_frame_equal(frames[place], unchanged)


def schemed(case):
    table, choices, rule = case
    rule = rule if LABOR in TABLES[table]["groups"] else None
    return sg.table_scheme(REGISTER, table, choices, rule)


def test_each_scheme_says_what_the_register_says():
    schemes = set()
    for table, choices in CASES:
        spec, rule = TABLES[table], drawn_rule(choices, years=whole(1, 60))
        scheme = schemed((table, choices, rule))
        name = "__".join([table, *(c.lower() for c in choices.values())])
        if LABOR in spec["groups"]:
            name += f"__ages_{rule.first_age}_{rule.last_age}"
        if rule.min_observed_percent:
            name += f"_share_{rule.min_observed_percent}"
        schemes.add(name)
        source = RAW["sources"][spec["source"]]
        assert scheme.scheme_id == name
        assert scheme.title == spec["caption"]
        assert scheme.population == spec["population"]
        assert scheme.citations == (source["citation"],)
        notes = [e["text"] for e in (*spec["quotes"], *spec["gaps"])]
        assert scheme.notes == tuple(notes)
        place = f"{source['extract']} sha256 {source['sha256']} lines "
        place += str(spec["label_line"])
        label = spec["total_label"] or "Total (not printed)"
        total, *dimensions = scheme.dimensions
        assert (total.label, total.labels) == (label, (label,))
        assert total.source == place
        for key, found in zip(spec["groups"], dimensions, strict=True):
            group = GROUPS[key]
            assert found.key == key
            assert found.label == (group["heading"] or "[no printed heading]")
            assert [(c.key, c.label) for c in found.categories] == [
                (row["key"], row["label"]) for row in group["rows"]
            ]
            quotes, gaps = group["quotes"], group["gaps"]
            picked = [
                CHOICES[c]["options"][choices[c]] for c in group["choices"]
            ]
            assert found.definition == tuple(q["text"] for q in quotes)
            assert found.notes == tuple(e["text"] for e in (*gaps, *picked))
            lines = [e["line"] for e in (*quotes, *gaps) if e["line"]]
            assert found.source == ", ".join([place, *map(str, lines)])
    assert len(schemes) == len(CASES)


# What a column may be, and what a cell in it may be.

WHOLE = [np.dtype(c).type for c in "bBhHiIlLqQ"]  # C's whole-number types
FLOATS = [np.float16, np.float32, np.float64]
WIDE = np.dtype(np.longdouble).itemsize > 8  # decision 10: 64 bits at most
if not WIDE:
    FLOATS.append(np.longdouble)
NULLABLE = [f"{u}Int{n}" for u in ("", "U") for n in (8, 16, 32, 64)]
TEXTS = [pd.StringDtype("python", na_value=blank) for blank in (pd.NA, nan)]
if pyarrow:  # decision 21
    TEXTS += [pd.StringDtype("pyarrow", na_value=b) for b in (pd.NA, nan)]
# Each column that a table reads: its table, frame, name and kind.
COLUMNS = [
    (FIGURE_2, "people", "age", "number"),
    (TABLE_6, "people", "sex", "code"),
    (FIGURE_3, "population", "birth_cohort", "id"),
    *((TABLE_19, "people", c, "code") for c in ("sex", "marital_status")),
    (TABLE_19, "people", REPORT, "code"),
    (TABLE_19, "people", "education_years", "number"),
    (TABLE_19, "people", "birth_year", "number"),
    (TABLE_19, "people", "last_year", "number"),
    (TABLE_21, "history", "year", "number"),
    (TABLE_21, "history", "total_earnings", "number"),
    (TABLE_21, "history", "covered_earnings", "number"),
    (TABLE_21, "population", OWN_VALUE, "number"),
    (TABLE_21, "population", SHARED_VALUE, "number"),
    (TABLE_21, "population", WEIGHT, "number"),
    (TABLE_19, "people", "person_id", "id"),
    (TABLE_19, "history", "person_id", "id"),
    (TABLE_19, "population", "person_id", "id"),
]
NEVER_BLANK = {"year", WEIGHT}
SPOKEN = {OWN_VALUE: "own", SHARED_VALUE: "shared", WEIGHT: "weight"}


def of_columns(keep=lambda column, kind: True):
    chosen = [c for c in COLUMNS if keep(*c[2:])]
    names = [f"{t}-{p}-{SPOKEN.get(c, c)}" for t, p, c, _ in chosen]
    return pytest.mark.parametrize(
        ("table", "place", "column", "kind"), chosen, ids=names
    )


def with_text(plain, column):
    """The same people, with text for the numbers of one identifier."""
    held = [v for columns in plain.values() for v in columns.get(column, ())]
    text = {value: secret() for value in dict.fromkeys(held)}
    for place, columns in plain.items():
        if column in columns:
            new = [text[v] for v in columns[column]]
            plain = changed(plain, place, **{column: new})
    return plain


def fits(kind, value):
    if issubclass(kind, np.integer):
        low, high = np.iinfo(kind).min, np.iinfo(kind).max
        return isinstance(value, int) and low <= value <= high
    return float(kind(value)) == value


def category(values):
    """A category whose rows come after 129 levels or more without any."""
    unused = [pd.Timestamp(whole(0, 9), unit="D")]
    unused += [word() for _ in range(whole(128, 300))]
    levels = [*unused, *dict.fromkeys(v for v in values if v is not None)]
    codes = [-1 if v is None else levels.index(v) for v in values]
    levels = pd.Index(levels, dtype=object)
    return pd.Series(pd.Categorical.from_codes(codes, categories=levels))


def storages(values, kind):
    """The values in every sort of column that can hold them."""
    present = [v for v in values if v is not None]
    yield cells(values)
    yield category(values)
    yield cells(values).astype("category")
    if any(isinstance(v, str) for v in present):
        yield from (pd.Series(values, dtype=text) for text in TEXTS)
        return
    held = [0 if v is None else v for v in values]
    blank = np.array([v is None for v in values], dtype=bool)
    types = [t for t in WHOLE if all(fits(t, v) for v in present)]
    if not blank.any():
        yield from (pd.Series(np.array(held, dtype=t)) for t in types)
    for name in NULLABLE:
        if (kept := getattr(np, name.lower())) in types:
            numbers = np.array(held, dtype=kept)
            yield pd.Series(pd.arrays.IntegerArray(numbers, blank))
    if kind == "number":
        numbers = [nan if v is None else v for v in values]
        yield from (pd.Series(np.array(numbers, dtype=t)) for t in FLOATS)
        yield from (pd.Series(values, dtype=f"Float{n}") for n in (32, 64))


@of_columns()
def test_a_column_may_be_stored_in_each_allowed_way(
    table, place, column, kind
):
    case, plain = small(table)
    values, versions = plain[place][column], [plain]
    if kind == "id":
        versions.append(with_text(plain, column))
    if kind == "number":  # without blanks, for NumPy's whole numbers
        fill = some(v for v in values if v is not None)
        full = [fill if v is None else v for v in values]
        versions.append(changed(plain, place, **{column: full}))
    for version in versions:
        frames = frames_of(version)
        for series in storages(version[place][column], kind):
            agree(case, version, swapped(frames, place, column, series))


def odd_columns(size, kind):
    """A column in each sort of storage that isn't on the list."""
    n = np.arange(size) + whole(1, 9)
    dates, odd = pd.Series(n.astype("datetime64[s]")), pd.Series(n % 2 == 0)
    spans = pd.Series(n.astype("timedelta64[s]"))
    between = pd.Series(pd.arrays.IntervalArray.from_arrays(n, n + 1))
    yield from (dates, odd, spans, between)
    yield from (dates.dt.tz_localize("UTC"), dates.dt.to_period("D"))
    yield from (odd.astype("boolean"), pd.Series(n.astype(np.complex64)))
    yield pd.Series(n.astype(np.complex128))
    yield from (pd.Series(pd.arrays.SparseArray(x)) for x in (n, n / 2))
    if WIDE:
        yield pd.Series(n.astype(np.longdouble))
    if pyarrow:
        text = pd.ArrowDtype(pyarrow.string())
        yield pd.Series(n).astype("int64[pyarrow]")
        yield cells([word() for _ in n]).astype(text)
    if not size:
        return
    yield from (x.astype("category") for x in (dates, odd, spans, between))
    if kind != "number":
        yield from (pd.Series(n / 1), pd.Series(n, dtype="Float64"))
    if kind == "number":
        yield from (pd.Series([secret()] * size, dtype=t) for t in TEXTS)
    elif kind == "code":
        yield from (pd.Series(n), pd.Series(n, dtype="Int64"))
    else:
        yield from storages([*n[1:].tolist(), None], kind)
        yield from storages([*(secret() for _ in n[1:]), None], kind)


@of_columns()
def test_a_column_stored_in_any_other_way_is_refused(
    table, place, column, kind
):
    case, plain = small(table)
    frames = frames_of(plain)
    for series in odd_columns(len(frames[place]), kind):
        refused(column, run, case, swapped(frames, place, column, series))


class TextEnum(str, Enum):  # noqa: UP042
    """Text and enumeration at once, on every Python that we support."""


def member(kind, value):
    """The one member of an enumeration that is also a number or text."""
    return next(iter(kind(word(), {word(): value})))


def subclass(kind, value):
    return type(word(), (kind,), {})(value)


def pretender(kind):
    """A cell that says that it is of another class."""
    return type(word(), (), {"__class__": property(lambda _: kind)})()


def hostile(kind, *value):
    """A cell whose class, methods and type raise errors that tell a secret."""
    told = secret()

    def shout(*_, **__):
        raise RuntimeError(told)

    names = """__eq__ __ne__ __hash__ __bool__ __len__ __iter__ __str__
        __repr__ __format__ __float__ __int__ __index__ __lt__ __le__ __gt__
        __ge__ __neg__ __array__ __getattribute__ strip"""
    loud = dict.fromkeys(names.split(), shout)
    loud["__class__"] = property(shout)
    meta = type(word(), (type,), {"__eq__": shout, "__hash__": shout})
    return meta(word(), (kind,), loud)(*value)


def spaces():
    """Drawn white space of any kind, by decision 17."""
    kinds = " \t\n\r\u00a0\u2003\u3000"
    return "".join(some(kinds) for _ in range(whole(1, 5)))


def typed(value, kind):
    """The value as each type that a cell in an object column may have."""
    if kind == "code":
        yield from (value, np.str_(value), subclass(str, value))
        yield from (member(TextEnum, value), hostile(str, value))
        return
    yield value
    yield from (t(value) for t in WHOLE if fits(t, value))
    if kind == "number":
        yield from (t(value) for t in (float, *FLOATS))


def blanks(kind):
    yield from (None, pd.NA, nan, *(t(nan) for t in FLOATS))
    if kind == "number":
        yield from ("", spaces(), np.str_(""), np.str_(spaces()))


@of_columns()
def test_an_object_cell_may_have_each_allowed_type(table, place, column, kind):
    case, plain = small(table)
    values, frames = plain[place][column], frames_of(plain)
    at = some(i for i, v in enumerate(values) if v is not None)

    def with_cell(cell):
        return swapped(frames, place, column, cells(put(values, at, cell)))

    for cell in typed(values[at], kind):
        agree(case, plain, with_cell(cell))
    without = changed(plain, place, **{column: put(values, at, None)})
    for cell in blanks(kind):
        if kind == "id" or column in NEVER_BLANK:
            refused(column, run, case, with_cell(cell))
        else:
            agree(case, without, with_cell(cell))


def odd_cells(n):
    """The number n as each type that no column takes."""
    yield from (bool(n), np.bool_(n), Decimal(n), Decimal("NaN"), Fraction(n))
    yield from (np.timedelta64(n, "D"), np.timedelta64("NaT", "D"))
    yield from (np.datetime64(n, "D"), pd.NaT, pd.Timestamp(n, unit="D"))
    yield from (pd.Timedelta(n, unit="D"), complex(n), np.complex64(n))
    yield from (np.complex128(n), str(n).encode(), [n], (n,), {n}, object())
    yield from (np.array([n]), member(IntEnum, n), subclass(int, n))
    yield from (subclass(float, n), subclass(np.float64, n))
    yield from (subclass(np.int64, n), *map(pretender, (int, float, str)))
    if WIDE:
        yield np.longdouble(n)


def loud_cells(n):
    yield from (hostile(object), hostile(int, n), hostile(float, n))
    yield from (hostile(np.float64, n), hostile(str, spaces()))


def odd_for(kind, value, table, column):
    """Cells that are wrong for one kind of column only."""
    if kind == "number":
        yield from (str(value), np.str_(value), secret(), inf, -inf)
        yield from (subclass(str, spaces()), np.float32(inf))
        # Past any float, and past decision 10's limit only.
        yield from (2 ** whole(1_100, 2_000), -(2 ** whole(60, 1_000)))
    elif kind == "code":
        # Text that the register doesn't list for this group.
        groups = TABLES[table]["groups"]
        taken = [listed(g) for g in groups if column in GROUPS[g]["inputs"]][0]
        yield from (whole(1, 99), np.int64(whole(1, 99)), float(whole(1, 99)))
        yield from (secret(), "", spaces(), value.upper(), f"{value} ")
        yield from (f"{value}:{value}", member(TextEnum, secret()))
        for group in (GENDER, SEX, MARITAL, RACE):
            yield from (c for c in listed(group) if c not in taken)
    elif isinstance(value, str):
        yield from ("", spaces(), whole(1, 99), np.int64(whole(1, 99)))
        yield from (np.str_(value), subclass(str, value))
        yield from (member(TextEnum, value), hostile(str, value))
    else:
        yield from ("", spaces(), secret(), str(value))
        yield from (t(value) for t in (float, *FLOATS))
        yield from (2**64, -(2**63) - 1)  # just past decision 10's limits


@of_columns()
def test_an_object_cell_of_any_other_type_is_refused(
    table, place, column, kind
):
    case, plain = small(table)
    versions = [plain, with_text(plain, column)] if kind == "id" else [plain]
    for version in versions:
        values, frames = version[place][column], frames_of(version)
        first, *others = (i for i, v in enumerate(values) if v is not None)
        for at in (first, some(others)):
            value = values[at]
            n = whole(1, 99) if isinstance(value, str) else value
            odd = [*odd_cells(n), *loud_cells(n)]
            for cell in (*odd, *odd_for(kind, value, table, column)):
                series = cells(put(values, at, cell))
                wrong = swapped(frames, place, column, series)
                text = refused(column, run, case, wrong)
                if type(cell) is str and cell.strip():
                    assert cell.strip() not in text


# The lowest and the highest number of each column.
LIMITS = {
    "age": (0, OLDEST),
    "education_years": (0, MOST_SCHOOL),
    OWN_VALUE: (-LARGEST, LARGEST),
    SHARED_VALUE: (-LARGEST, LARGEST),
}
FRACTIONS = {OWN_VALUE, SHARED_VALUE, WEIGHT}
FRACTIONS |= {"total_earnings", "covered_earnings"}
PAY = "labor_force_year"  # the choice of the amount that counts


@of_columns(lambda column, kind: kind == "number")
def test_a_number_is_taken_up_to_its_limits(table, place, column, kind):
    case, plain = small(table)
    values, frames = plain[place][column], frames_of(plain)
    at, (low, high) = whole(0, PEOPLE - 1), LIMITS.get(column, (0, LARGEST))

    def ways(number):
        """The column with this number, as cells and as native numbers."""
        new = put(values, at, number)
        yield cells(new)
        yield pd.Series([nan if v is None else v for v in new], dtype=float)
        if isinstance(number, int):
            yield pd.Series(new, dtype="Int64")

    for number in (low, high):
        version = changed(plain, place, **{column: put(values, at, number)})
        for series in ways(number):
            agree(case, version, swapped(frames, place, column, series))
    past = [low - 1, high + 1, -inf, inf]
    past += [float(np.nextafter(float(low), -inf))]
    past += [float(np.nextafter(float(high), inf))]
    if column not in FRACTIONS:
        past.append(whole(0, MOST_SCHOOL - 1) + float(RNG.random()))
    cases = [case]
    if column.endswith("_earnings"):  # the amount that counts, or the other
        picks = [{PAY: o} for o in open_options(PAY)]
        cases = [(table, case[1] | pick, case[2]) for pick in picks]
    for number in past:
        for series in ways(number):
            wrong = swapped(frames, place, column, series)
            for either in cases:
                refused(column, run, either, wrong)


@of_columns(lambda column, kind: kind != "id" and column not in NEVER_BLANK)
def test_a_column_may_be_blank_from_top_to_bottom(table, place, column, kind):
    case, plain = small(table)
    empty = [None] * len(plain[place][column])
    plain = changed(plain, place, **{column: empty})
    frames = frames_of(plain)
    stored = [*storages(empty, "number")]
    stored += [pd.Series(empty, dtype=text) for text in TEXTS]
    for series in stored:
        agree(case, plain, swapped(frames, place, column, series))


@pytest.mark.parametrize("text", [False, True])
def test_an_empty_history_has_no_kind_but_keeps_to_the_list(text):
    ids = [secret() for _ in range(SAMPLE)] if text else None
    case, plain = small(TABLE_19, ids)
    plain = plain | {"history": {c: [] for c in plain["history"]}}
    frames = frames_of(plain)
    for column in plain["history"]:
        kind = "id" if column == "person_id" else "number"
        for series in (*storages([], kind), pd.Series([], dtype=TEXTS[0])):
            agree(case, plain, swapped(frames, "history", column, series))
        for series in odd_columns(0, kind):
            wrong = swapped(frames, "history", column, series)
            refused(column, run, case, wrong)


# Columns by name.


@of_columns()
def test_a_column_that_is_read_stands_there_once(table, place, column, kind):
    case, plain = small(table)
    frames, old = frames_of(plain), plain[place]
    lacking = frames | {place: frames[place].drop(columns=column)}
    chosen = case[1].get("labor_force_year", "")
    if column.endswith("_earnings") and not chosen.endswith(column.upper()):
        # Only the amount that the choice names has to be there.
        agree(case, plain, lacking)
    else:
        refused(column, run, case, lacking)
    twice = frames[place][[*old, column]]
    refused(column, run, case, frames | {place: twice})
    for second in (word(), ""):  # pandas looks through a blank level
        levels = pd.MultiIndex.from_product([[*old], [second]])
        deep = frames[place].set_axis(levels, axis=1)
        refused(PERSON, run, case, frames | {place: deep})


@pytest.mark.parametrize("table", TABLES)
def test_columns_that_no_table_reads_change_nothing(table):
    """They may stand twice, or have the names of the code's own columns."""
    case, plain = small(table)
    names, frames = TABLES[table]["groups"], frames_of(plain)
    more = [*names, *(f"{name}_" for name in names), word()]
    for place, columns in plain.items():
        size = len(columns["person_id"])
        for name in more:
            text = cells([secret() for _ in range(size)])
            frames = swapped(frames, place, name, text)
        frames[place] = frames[place][[*columns, *more, *more]]
    columns = agree(case, plain, frames).assignment.columns
    assert set(columns) == set(names)
    assert not set(columns.values()) & set(frames["people"])


@pytest.mark.parametrize("table", TABLES)
def test_a_key_may_have_the_name_of_any_group(table):
    """The caller's own key columns stay as they are."""
    case, plain = small(table)
    for name in TABLES[table]["groups"]:
        text = [secret() for _ in range(PEOPLE)]
        numbers = [whole(1, 9) for _ in range(PEOPLE)]
        more = {name: text, f"{name}_": numbers}
        key = (name, "person_id", f"{name}_")
        found = agree(case, changed(plain, "people", **more), key=key)
        assert found.assignment.key_columns == key
        assert found.assignment.columns[name] not in key


# Keys and identifiers.


@pytest.mark.parametrize("name", [LABOR, OWN, FIGURE_2])
def test_a_key_is_a_list_of_distinct_columns(name):
    (_, choices, rule), plain = small(TABLE_19)
    frames = frames_of(plain)

    def read(key, frames=frames):
        if name == FIGURE_2:
            return assign((name, {}, None), frames["people"], (), key)
        return build(name, frames, own(name, choices), rule, key)

    assert read([*PERSON])
    bad = [*PERSON, None, [], (), set(PERSON), iter(PERSON), PERSON * 2]
    bad += [(None,), (whole(1, 9),), ("",), (spaces(),), (*PERSON, None)]
    for key in bad:
        refused(name, read, key)
    absent = word()
    refused(absent, read, (*PERSON, absent))
    place = "population" if name == OWN else "people"
    old = frames[place]
    for new in (old.iloc[:0], pd.concat([old, old.iloc[-1:]])):
        refused(name, read, PERSON, frames | {place: new})


@pytest.mark.parametrize("table", [TABLE_19, FIGURE_3])
def test_people_match_on_their_exact_number(table):
    """Neighbors stay apart at both ends, however each frame stores them."""
    ends = -(2**63), 2**64 - SAMPLE  # decision 10's lowest and highest
    for start in (*ends, 2**63 - SAMPLE // 2, whole(2**60, 2**61)):
        ids = shuffled(range(start, start + SAMPLE))
        case, plain = small(table, ids)
        for _ in range(4):
            frames = frames_of(plain)
            for place, columns in plain.items():
                series = some(storages(columns["person_id"], "id"))
                frames = swapped(frames, place, "person_id", series)
            agree(case, plain, frames)


@pytest.mark.parametrize("place", ["people", "history", "population"])
def test_numbers_and_text_never_meet(place):
    """Not in a key, and not when person_id isn't in the key."""
    for table in (TABLE_19, FIGURE_3)[: 1 + (place != "history")]:
        case, plain = small(table)
        text = [str(v) for v in plain[place]["person_id"]]
        version = changed(plain, place, person_id=text)
        refused(PERSON, run, case, frames_of(version))
        if table == TABLE_19 and place != "population":
            other = {DRAW: shuffled(range(PEOPLE))}
            frames = frames_of(changed(version, "people", **other))
            _, choices, rule = case
            choices = own(LABOR, choices)
            refused(PERSON, build, LABOR, frames, choices, rule, (DRAW,))
            # In numbers on both sides, person_id finds each history.
            numbers = cells(plain[place]["person_id"])
            frames = swapped(frames, place, "person_id", numbers)
            built = build(LABOR, frames, choices, rule, (DRAW,))
            assert built_numbers(built) == years_of(case, plain)


def twice(columns, draws):
    """Each person in two draws, in a drawn order."""
    size = len(columns["person_id"])
    columns = {c: [*v, *v] for c, v in columns.items()}
    columns[DRAW] = [d for d in draws for _ in range(size)]
    order = shuffled(range(2 * size))
    return {c: [v[i] for i in order] for c, v in columns.items()}


def test_a_built_is_matched_on_its_own_key_in_any_order():
    case, plain = small(FIGURE_3)
    (_, choices, rule), draws = case, (whole(1, 9), whole(10, 99))
    sample = twice(plain["population"], draws)
    values = [whole(-999, 999) for _ in sample[DRAW]]
    sample[SHARED_VALUE] = values  # another value in each draw
    plain = {"population": sample, "people": twice(plain["people"], draws)}
    frames = frames_of(plain)
    built = build(FIGURE_FIFTHS, frames, choices, rule, (DRAW, *PERSON))
    ranks = fifths_of(FIGURE_FIFTHS, choices, sample)
    ids = zip(sample["person_id"], sample[DRAW], strict=True)
    rank, key = dict(zip(ids, ranks, strict=True)), ("person_id", DRAW)
    ids = zip(*(plain["people"][c] for c in key), strict=True)
    rows = {FIGURE_FIFTHS: [fifth_row(FIGURE_FIFTHS, rank[p]) for p in ids]}
    same(assign(case, frames["people"], [built], key), rows, plain, key)
    # A column of the Built's key that isn't in the caller's is read too.
    key = (word(),)
    numbers = shuffled(range(2 * PEOPLE))
    plain = changed(plain, "people", **{key[0]: numbers})
    people = frame(plain["people"])
    same(assign(case, people, [built], key), rows, plain, key)
    text = [str(d) for d in plain["people"][DRAW]]
    for bad in (text, put(plain["people"][DRAW], whole(0, PEOPLE), None)):
        wrong = swapped({0: people}, 0, DRAW, cells(bad))[0]
        refused(DRAW, assign, case, wrong, [built], key)
    refused(DRAW, assign, case, people.drop(columns=DRAW), [built], key)


def test_the_same_person_may_stand_in_two_draws():
    case, plain = small(TABLE_19)
    _, choices, rule = case
    draws = whole(1, 9), whole(10, 99)
    plain = plain | {"people": twice(plain["people"], draws)}
    frames, key = frames_of(plain), (DRAW, *PERSON)
    built = [
        build(g, frames, own(g, choices), rule, key if g == LABOR else PERSON)
        for g in prepared(TABLE_19)
    ]
    found = assign(case, frames["people"], built, key)
    same(found, answer(case, plain), plain, key)


# A Built that doesn't fit the table, the people or the choices.


def refit(group, **changes):
    """Replace parts of one Built. A function gets the part as it was."""

    def edit(built):
        old = built[group]
        new = {
            k: v(getattr(old, k)) if callable(v) else v
            for k, v in changes.items()
        }
        return [*(built | {group: replace(old, **new)}).values()]

    return edit


@pytest.mark.parametrize("table", [TABLE_19, TABLE_21, FIGURE_3])
def test_a_built_must_fit_what_it_is_joined_to(table):
    case, plain = small(table)
    (_, choices, rule), frames = case, frames_of(plain)
    first = plain["people"]["person_id"][0]
    for group in prepared(table):
        needed = own(group, choices)
        edits = [
            lambda built, g=group: [b for b in built.values() if b.group != g],
            lambda built, g=group: [*built.values(), built[g]],
            refit(group, register_sha256=word()),
            refit(group, choices=needed | {word(): word()}),
            refit(group, frame=lambda f: f[f["person_id"] != first]),
            refit(group, frame=lambda f: f.iloc[:0]),
            refit(group, frame=lambda f: pd.concat([f, f.iloc[:1]])),
            refit(group, rule=None if group == LABOR else rule),
            *(refit(group, key=k) for k in ((), PERSON * 2, *PERSON)),
        ]
        for choice, pick in needed.items():
            others = [o for o in open_options(choice) if o != pick]
            new = [needed | {choice: other} for other in others]
            new.append({c: o for c, o in needed.items() if c != choice})
            edits += [refit(group, choices=c) for c in new]
        for edit in edits:
            refused(group, run, case, frames, edit=edit)
        for column in GROUPS[group]["inputs"]:
            edit = refit(group, frame=lambda f, c=column: f.drop(columns=c))
            refused(column, run, case, frames, edit=edit)
            there = swapped(frames, "people", column, cells([None] * PEOPLE))
            refused(column, run, case, there)


def test_a_built_that_no_group_needs_is_refused():
    case, plain = small(TABLE_19)
    _, choices, rule = case
    frames = frames_of(plain)
    needed = some(choices_of([FIGURE_FIFTHS]))
    unneeded = build(FIGURE_FIFTHS, frames, needed, rule)
    for more in (unneeded, unneeded.frame, None):
        refused(
            TABLE_19,
            run,
            case,
            frames,
            edit=lambda b, x=more: [*b.values(), x],
        )
    nothing = FIGURE_2, {}, None
    refused(FIGURE_2, assign, nothing, frames["people"], [unneeded])


@pytest.mark.parametrize("group", VALUES)
def test_a_rank_is_a_whole_number_from_1_to_5(group):
    case, plain = small(FIGURE_3 if group == FIGURE_FIFTHS else TABLE_19)
    frames, (column,) = frames_of(plain), GROUPS[group]["inputs"]
    ids = plain["population"]["person_id"]
    ranks = spread([*range(1, 6), None], SAMPLE)
    rank, rows = dict(zip(ids, ranks, strict=True)), answer(case, plain)
    people = plain["people"]["person_id"]
    rows[group] = [fifth_row(group, rank[p]) for p in people]

    def edit(series):
        return refit(
            group, frame=lambda f: swapped({0: f}, 0, column, series)[0]
        )

    for series in storages(ranks, "number"):
        same(run(case, frames, edit=edit(series)), rows, plain)
    bad = [0, 6, whole(1, 4) + part() / 2, *odd_cells(1), *loud_cells(1)]
    for cell in bad:
        series = cells(put(ranks, whole(0, SAMPLE - 1), cell))
        refused(column, run, case, frames, edit=edit(series))


def test_labor_years_lie_inside_the_window():
    case, plain = small(TABLE_19)
    frames, rule = frames_of(plain), case[2]
    width = rule.last_age - rule.first_age + 1  # under 20 in a small scene

    def edit(lows, highs):
        def both(old):
            new = swapped({0: old}, 0, LOW, cells(lows))
            return swapped(new, 0, HIGH, cells(highs))[0]

        return refit(LABOR, frame=both)

    lows = [whole(0, width) for _ in range(PEOPLE)]
    highs = [whole(low, width) for low in lows]
    lows[0], highs[1] = None, None  # one end blank is as good as both
    rows = answer(case, plain)
    rows[LABOR] = ["years_under_20"] * PEOPLE
    rows[LABOR][:2] = ["code:history_incomplete"] * 2
    same(run(case, frames, edit=edit(lows, highs)), rows, plain)
    at, middle = whole(2, PEOPLE - 1), whole(1, width - 1)
    for high in (middle - 1, width + 1):
        wrong = edit(put(lows, at, middle), put(highs, at, high))
        refused(LABOR, run, case, frames, edit=wrong)
    for cell in (-1, part() / 2, *odd_cells(1), *loud_cells(1)):
        wrong = edit(put(lows, at, cell), highs)
        refused(LOW, run, case, frames, edit=wrong)
        wrong = edit(lows, put(highs, at, cell))
        refused(HIGH, run, case, frames, edit=wrong)


# Choices, rules and what is recorded of them.


def test_a_choice_is_made_once_and_from_the_open_options():
    """In a table, and in each group that is built before it."""
    asked = [(t, TABLES[t]["groups"], t) for t in TABLES]
    asked += [(g, [g], t) for t in (TABLE_19, FIGURE_3) for g in prepared(t)]
    for name, groups, table in asked:
        for choices in choices_of(groups):
            rule = drawn_rule(choices, years=whole(4, 9))
            frames = frames_of(scene((table, choices, rule), PEOPLE))

            def make(new, name=name, frames=frames, rule=rule):
                if name in TABLES:
                    return schemed((name, new, rule))
                return build(name, frames, new, rule)

            assert make(choices)
            pairs = [*choices.items()]
            for bad in (choices | {word(): word()}, None, pairs, word()):
                refused(name, make, bad)
            for choice, pick in choices.items():
                left = {c: o for c, o in choices.items() if c != choice}
                refused(choice, make, left)
                for bad in (secret(), None, whole(0, 9), [pick], pick.lower()):
                    refused(choice, make, choices | {choice: bad})
                for bad, option in CHOICES[choice]["options"].items():
                    if why := option.get("refused"):
                        new = choices | {choice: bad}
                        refused([bad, why], make, new)


def test_an_unknown_table_or_the_wrong_group_is_refused():
    (_, choices, rule), plain = small(TABLE_19)
    frames, name = frames_of(plain), word()
    refused(name, sg.table_scheme, REGISTER, name, {})
    refused(name, assign, (name, {}, None), frames["people"], ())
    labor = own(LABOR, choices)
    choices = choices | some(choices_of([FIGURE_FIFTHS]))
    people, history = frames["people"], frames["history"]
    for group in (name, *GROUPS):
        needed = own(group, choices) if group in GROUPS else {}
        for picks in (labor, needed) if group != LABOR else ():
            make = sg.build_labor_force_years
            given = REGISTER, group, people, history
            more = dict(key=PERSON, choices=picks, rule=rule)
            refused(group, make, *given, **more)
        if group not in VALUES:
            given = REGISTER, group, frames["population"]
            more = dict(key=PERSON, value=OWN_VALUE, weight=WEIGHT)
            refused(group, sg.build_fifths, *given, choices=needed, **more)


@pytest.mark.parametrize("missing", ["BOUNDS", "OBSERVED_SHARE"])
def test_a_rule_is_recorded_as_plain_whole_numbers(missing):
    choices = some(choices_of(TABLES[TABLE_19]["groups"]))
    choices["missing_years"], first = missing, whole(1, 60)
    share = whole(1, 99) if missing == "OBSERVED_SHARE" else None
    # 0 to 120 are the ages of decision 11. A share is from 1 to 100.
    rules = [(first, whole(first, 119), share), (0, OLDEST, share)]
    rules += [(first, first, share and 1), (OLDEST, OLDEST, share and 100)]
    for numbers in rules:
        case = TABLE_19, choices, sg.YearsRule(*numbers)
        plain, scheme = scene(case, PEOPLE), schemed(case)
        rows = answer(case, plain)
        for kind in (int, float, *WHOLE, *FLOATS):
            rule = [None if n is None else kind(n) for n in numbers]
            typed_case = TABLE_19, choices, sg.YearsRule(*rule)
            found = run(typed_case, frames_of(plain))
            same(found, rows, plain)
            assert found.scheme == scheme
            told = found.provenance
            assert {type(n) for n in told["rule"].values()} <= {
                int,
                type(None),
            }
            groups = TABLES[TABLE_19]["groups"]
            assert json.loads(json.dumps(told)) == {
                "register_sha256": REGISTER.sha256,
                "table_id": TABLE_19,
                "choices": choices,
                "rule": vars(sg.YearsRule(*numbers)),
                "inputs": {g: GROUPS[g]["inputs"] for g in groups},
            }


@pytest.mark.parametrize("missing", ["BOUNDS", "OBSERVED_SHARE"])
def test_a_rule_outside_its_limits_is_refused(missing):
    choices = some(choices_of(TABLES[TABLE_19]["groups"]))
    choices["missing_years"] = missing
    first, last = whole(1, 50), whole(51, 119)
    share = whole(1, 100) if missing == "OBSERVED_SHARE" else None
    case = TABLE_19, choices, sg.YearsRule(first, last, share)
    frames, half = frames_of(scene(case, PEOPLE)), part() / 2
    odd = [None, nan, inf, str(first), *odd_cells(first)]
    bad = [(x, last, share) for x in (-1, last + 1, first + half, *odd)]
    bad += [(first, x, share) for x in (OLDEST + 1, first - 1, last + half)]
    bad += [(first, x, share) for x in odd]
    shares = (0, 101, share - half, *odd) if share else (0, first, nan, False)
    rules = [sg.YearsRule(*x) for x in bad]
    rules += [sg.YearsRule(first, last, x) for x in shares]
    labor = own(LABOR, choices)
    alike = SimpleNamespace(**vars(case[2]))  # the same fields, another type
    for rule in (*rules, None, (first, last, share), vars(case[2]), alike):
        refused(LABOR, sg.table_scheme, REGISTER, TABLE_19, choices, rule)
        refused(LABOR, build, LABOR, frames, labor, rule)


def test_only_a_table_with_labor_years_takes_a_rule():
    for table in (FIGURE_2, FIGURE_3, TABLE_6):
        case, plain = small(table)
        _, choices, rule = case
        refused(table, sg.table_scheme, REGISTER, table, choices, rule)
        told = agree(case, plain).provenance
        assert told["rule"] is None
        assert (told["table_id"], told["choices"]) == (table, choices)


# What is built before a table.


def built_numbers(built):
    """What was built for each person, with None for a blank."""
    rows = built.frame[GROUPS[built.group]["inputs"]].itertuples(index=False)
    return [tuple(None if v is pd.NA else v for v in row) for row in rows]


@pytest.mark.parametrize("table", [TABLE_19, FIGURE_3])
def test_a_built_holds_its_people_and_how_it_was_made(table):
    for choices in choices_of(TABLES[table]["groups"]):
        case = table, choices, drawn_rule(choices, years=whole(20, 40))
        plain = scene(case, size=40)
        frames = frames_of(plain)
        for group in prepared(table):
            place = "people" if group == LABOR else "population"
            given, rule = own(group, choices), case[2]
            built = build(group, frames, given, rule)
            given.clear()  # the Built has choices of its own
            assert (built.group, built.key) == (group, PERSON)
            assert built.choices == own(group, choices)
            assert built.rule == (rule if group == LABOR else None)
            assert built.register_sha256 == REGISTER.sha256
            assert [*built.frame] == [*PERSON, *GROUPS[group]["inputs"]]
            assert built.frame.index.equals(frames[place].index)
            ids = built.frame["person_id"].tolist()
            assert ids == plain[place]["person_id"]
            if group == LABOR:
                assert built_numbers(built) == years_of(case, plain)
            else:
                ranks = fifths_of(group, choices, plain["population"])
                assert built_numbers(built) == [(rank,) for rank in ranks]


def test_a_key_may_not_have_the_name_of_what_is_built():
    (_, choices, rule), plain = small(TABLE_19)
    for group in prepared(TABLE_19):
        place = "people" if group == LABOR else "population"
        for column in GROUPS[group]["inputs"]:
            ids = shuffled(plain[place]["person_id"])
            frames = frames_of(changed(plain, place, **{column: ids}))
            needed, key = own(group, choices), (*PERSON, column)
            refused(group, build, group, frames, needed, rule, key)


# A rule may ask that 1 to 100 percent of the years were observed.
@pytest.mark.parametrize("share", [None, *range(1, 101)])
def test_labor_years_come_from_the_years_that_were_observed(share):
    """The window here is 100 years, so a share in percent is a count."""
    first = whole(0, 21)  # the last age is 120 at most
    ages, born = range(first, first + 100), whole(1900, 1950)
    end, enough = born + ages[-1], share or whole(1, 100)
    # A person's birth year, last year and count of observed years.
    stories = {
        "too few years": (born, end, enough - 1),
        "just enough": (born, end, enough),
        "every year": (born, end, 100),
        "never observed": (born, end, 0),
        "goes on after the last age": (born, end + whole(1, 9), 100),
        "stops before the last age": (born, end - 1, 100),
        "no birth year": (None, end, 100),
        "no last year": (born, None, 100),
    }
    pick = some(open_options("labor_force_year"))
    column = pick.removeprefix("LFE_POSITIVE_").lower()
    missing = "OBSERVED_SHARE" if share else "BOUNDS"
    choices = {"labor_force_year": pick, "missing_years": missing}
    rows, wanted = [], []
    for person, (birth, stop, count) in enumerate(stories.values()):
        paid = [some((0, part())) for _ in range(count)]
        done = sum(amount > 0 for amount in paid)
        # A blank amount isn't an observed year. Nor is a year outside.
        paid += [None] * whole(0, 100 - count)
        years = zip(shuffled(ages), paid, strict=False)
        rows += [(person, born + age, amount) for age, amount in years]
        rows += [(person, y, part()) for y in (born + first - 1, end + 1)]
        if birth is None or stop is None or stop < end:
            wanted.append((None, None))
        elif not share:
            wanted.append((done, done + 100 - count))
        elif count < share:
            wanted.append((None, None))
        else:
            wanted.append((100 * done // count,) * 2)
    births, ends, _ = zip(*stories.values(), strict=True)
    ids = range(len(births))
    people = dict(person_id=ids, birth_year=births, last_year=ends)
    names = ("person_id", "year", column)
    columns = zip(*shuffled(rows), strict=True)
    history = dict(zip(names, columns, strict=True))
    frames = frames_of({"people": people, "history": history})
    rule = sg.YearsRule(first, ages[-1], share)
    assert built_numbers(build(LABOR, frames, choices, rule)) == wanted


def test_a_person_has_one_record_a_year():
    """Two are refused, however the person and the year are written."""
    (_, choices, rule), plain = small(TABLE_19)
    frames, history = frames_of(plain), plain["history"]
    ids, people = history["person_id"], plain["people"]["person_id"]
    labor = own(LABOR, choices)
    inside = some(i for i, person in enumerate(ids) if person in people)
    outside = some(i for i, person in enumerate(ids) if person not in people)
    for i in (inside, outside):
        person, year = ids[i], history["year"][i]
        for again in (person, *(t(person) for t in WHOLE)):
            for when in (year, float(year), np.float32(year)):
                more = {c: [*v, some(v)] for c, v in history.items()}
                more["person_id"][-1], more["year"][-1] = again, when
                wrong = frames | {"history": frame(more)}
                refused(PERSON, build, LABOR, wrong, labor, rule)


def ranked(group, values, weights, cohorts, choices):
    sample = dict(zip((VALUES[group], WEIGHT), (values, weights), strict=True))
    if cohorts:
        sample["birth_cohort"] = cohorts
    population = frame({"person_id": range(len(values))} | sample)
    built = build(group, {"population": population}, own(group, choices), None)
    return [rank for (rank,) in built_numbers(built)]


def test_fifths_are_cut_by_exact_weights():
    """Ties, blanks, people of no weight, and samples from one person up."""
    refusals = Counter()
    for turn in range(200):
        size = whole(1, 4) if turn % 2 else whole(5, 30)
        # A power of two keeps the halfway points exact.
        scale, unit = 2.0 ** whole(-20, 20), part()
        values = [whole(-4, 9) * scale for _ in range(size)]
        values = [v if part() < 0.9 else None for v in values]
        # At times nobody has a weight.
        weights = [whole(0, 4) * unit * (turn % 10 > 0) for _ in values]
        two = secret(), secret()
        cohorts = [some(two) for _ in values]
        for choices in choices_of([FIGURE_FIFTHS]):
            split = choices["fifth_population"] == "WITHIN_BIRTH_COHORT"
            among = cohorts if split else [None] * size
            mass = Counter()
            for value, weight, cohort in zip(
                values, weights, among, strict=True
            ):
                if value is not None:
                    mass[cohort] += weight
            given = FIGURE_FIFTHS, values, weights, cohorts, choices
            if all(mass.values()):
                assert ranked(*given) == ranks_of(values, weights, among)
            else:
                refusals[split] += 1
                refused([FIGURE_FIFTHS, WEIGHT], ranked, *given)
    assert refusals[True] and refusals[False]


@pytest.mark.parametrize("group", VALUES)
def test_equal_weights_make_five_equal_fifths(group):
    """Even where the weights don't add up exactly as floats."""
    choices = some(choices_of([FIGURE_FIFTHS]))
    choices["fifth_population"] = "POOLED_REGISTERED_SAMPLE"
    for _ in range(20):
        each, weight = whole(1, 9), part()
        size = 5 * each  # five fifths
        values, order = sorted(map(float, RNG.random(size))), shuffled(
            range(size)
        )
        # Pooled, so that nobody's birth cohort is needed.
        given = [values[i] for i in order], [weight] * size, None, choices
        assert ranked(group, *given) == [1 + i // each for i in order]
        tied = [values[0]] * size, *given[1:]
        assert ranked(group, *tied) == [1] * size
        # Whole numbers in a row, up from the lowest and up to the highest.
        for start in (-LARGEST, LARGEST + 1 - size):
            near = [start + i for i in order], *given[1:]
            assert ranked(group, *near) == [1 + i // each for i in order]
    choices["fifth_population"] = "WITHIN_BIRTH_COHORT"
    if group == FIGURE_FIFTHS:
        refused("birth_cohort", ranked, group, *given)


def test_a_ranking_is_carried_over_and_never_cut_again():
    case, _ = small(FIGURE_3)
    plain = scene(case, size=60)
    sample = plain["population"]
    ranks = fifths_of(FIGURE_FIFTHS, case[1], sample)
    for fifth in range(1, 6):
        ids = zip(sample["person_id"], ranks, strict=True)
        among = shuffled(person for person, rank in ids if rank == fifth)
        plain["people"] = {"person_id": among}
        rows = {FIGURE_FIFTHS: [f"fifth_{fifth}"] * len(among)}
        same(run(case, frames_of(plain)), rows, plain)


@pytest.mark.parametrize("table", [TABLE_19, TABLE_21, TABLE_6])
def test_a_code_is_counted_under_the_spelling_of_the_register(table):
    """Whatever kind of text every cell in the column is."""
    case, _ = small(table)
    plain = scene(case, size=60)  # more than there are pairs of codes
    for column in ("sex", "marital_status", REPORT):
        codes = plain["people"][column]
        for i in range(5):  # the kinds of text in typed
            text = [v if v is None else [*typed(v, "code")][i] for v in codes]
            frames = frames_of(plain)
            agree(case, plain, swapped(frames, "people", column, cells(text)))


def test_an_error_of_the_ranker_or_the_assigner_is_told_by_name(monkeypatch):
    (_, choices, rule), plain = small(TABLE_19)
    frames = frames_of(plain)

    def fail(*_, **__):
        raise gb.GroupBreakdownError(f"{secret()} {whole(1, 99)}")

    monkeypatch.setattr(gb, "weighted_quintile_ranks", fail)
    monkeypatch.setattr(gb, "assign_groups", fail)
    refused(OWN, build, OWN, frames, {}, rule)
    refused(FIGURE_2, assign, (FIGURE_2, {}, None), frames["people"], ())


def test_one_person_with_one_record_is_enough():
    case, plain = small(TABLE_19)
    person = plain["people"]["person_id"][0]  # one with a weight and values
    kept = {
        "people": 0,
        "history": whole(0, len(plain["history"]["year"]) - 1),
        "population": plain["population"]["person_id"].index(person),
    }
    for place, columns in plain.items():
        alone = {name: [v[kept[place]]] for name, v in columns.items()}
        plain = changed(plain, place, **alone)
    agree(case, plain)


def test_another_register_decides_its_own_groups_and_codes(tmp_path):
    """This one leaves a sex unclassified and has no labor-force years."""
    raw, kept = deepcopy(RAW), [GENDER, MARITAL, CROSSED]
    for table in (TABLE_19, TABLE_21):
        raw["tables"][table]["groups"] = kept
    used = [g for table in raw["tables"].values() for g in table["groups"]]
    raw["groups"] = {g: raw["groups"][g] for g in used}
    asked = [c for g in raw["groups"].values() for c in g["choices"]]
    raw["choices"] = {c: CHOICES[c] for c in asked}
    code = some(GROUPS[CROSSED]["unclassified"])
    raw["groups"][GENDER]["unclassified"] = [code]
    path = tmp_path / "register.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    register = load_register(path)
    # Decision 8: the code is counted under its own name, crossed or not.
    sexes, maritals = (
        [c for row in GROUPS[g]["rows"] for c in row["codes"]]
        for g in (GENDER, MARITAL)
    )
    pairs = shuffled(product([*sexes, code], maritals))
    people = {
        "person_id": [*range(len(pairs))],
        "sex": [sex for sex, _ in pairs],
        "marital_status": [marital for _, marital in pairs],
    }
    named = f"code:{code}"
    rows = {
        GENDER: [named if s == code else code_of(GENDER, s) for s, _ in pairs],
        MARITAL: [code_of(MARITAL, m) for _, m in pairs],
        CROSSED: [named if p[0] == code else crossed(*p) for p in pairs],
    }
    found = sg.assign_table(
        register, TABLE_19, frame(people), key=PERSON, choices={}
    )
    same(found, rows, {"people": people})
    (_, choices, rule), plain = small(TABLE_19)
    frames = frames_of(plain)
    refused(
        LABOR,
        sg.build_labor_force_years,
        register,
        LABOR,
        frames["people"],
        frames["history"],
        key=PERSON,
        choices=own(LABOR, choices),
        rule=rule,
    )
