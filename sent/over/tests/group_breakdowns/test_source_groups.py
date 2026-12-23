"""The groups of the compared tables: who lands in which row, and what isn't
taken.

Every invented value is drawn from one generator. The other numbers are the
register's or the module's limits, and a comment says which. Each expected
answer is worked out here from the register's words, one person at a time.
"""

import json
import re
from collections import Counter
from dataclasses import replace
from decimal import Decimal
from enum import Enum, IntEnum
from fractions import Fraction
from hashlib import sha256
from importlib.util import find_spec
from itertools import product
from math import inf, nan
from types import MappingProxyType

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.estimates import group_breakdown as gb
from populace_dynamics.group_breakdowns import source_groups as sg
from populace_dynamics.group_breakdowns.compared_tables import (
    REGISTER_FILE,
    load_register,
)

RNG = np.random.default_rng([2376621269, 2])
REGISTER = load_register()
RAW = json.loads(REGISTER_FILE.read_bytes())
TABLES, GROUPS, CHOICES = RAW["tables"], RAW["groups"], RAW["choices"]
AGES, FIGURE_3 = "details_matter_figure_2", "details_matter_figure_3"
TABLE_19, TABLE_21 = "boomers_table_19", "boomers_table_21"
SEXES = "minimum_benefit_table_6_2025"
LABOR, CROSSED = "boomers_labor_force", "boomers_gender_marital"
OWN, SHARED = "boomers_own_earnings", "boomers_shared_earnings"
FIGURE_SHARED = "details_matter_shared_earnings"
GENDER, SEX = "boomers_gender", "minimum_benefit_sex"
MARITAL, RACE = "boomers_marital", "race_ethnicity_report4"
TOTAL_EARNINGS = "LFE_POSITIVE_TOTAL_EARNINGS"
AMOUNT = 2**51  # decision 10: the largest number, and the smallest negated
OLDEST, MOST_SCHOOL = 120, 17  # the module's highest age and school years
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


def some(items):
    return list(items)[whole(0, len(items) - 1)]


def shuffled(items):
    items = list(items)
    return [items[i] for i in RNG.permutation(len(items))]


def spread(items, size):
    """Each item as often as size allows, in a drawn order."""
    items = shuffled(items)
    return shuffled([items[i % len(items)] for i in range(size)])


def refused(call, *names):
    """Refused by name, with nothing of a person's in it or behind it."""
    with pytest.raises(sg.SourceGroupError) as caught:
        call()
    error, text = caught.value, str(caught.value)
    assert error.__cause__ is None and error.__context__ is None
    assert all(name in text for name in names), text
    for name in sorted(NAMES, key=len, reverse=True):
        text = text.replace(name, "")
    assert not re.search(r"\d", text), text
    assert not any(value in text for value in SECRETS), text


PERSON = ("person_id",)
# Names that a caller gives to columns of their own.
OWN_VALUE, SHARED_VALUE, WEIGHT, DRAW = (word() for _ in range(4))
VALUES = {OWN: OWN_VALUE, SHARED: SHARED_VALUE, FIGURE_SHARED: SHARED_VALUE}


# Plain values of invented people, and the frames that hold them.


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


def neighbors(size):
    """Whole numbers in a row, so large that a float64 merges them."""
    start = whole(2**60, 2**61)
    return shuffled(range(start, start + size))


def open_options(choice):
    options = CHOICES[choice]["options"].items()
    return [name for name, option in options if "refused" not in option]


def choices_of(groups):
    """Every set of allowed options for the choices that groups need."""
    names = [c for g in groups for c in GROUPS[g]["choices"]]
    picks = product(*(open_options(c) for c in names))
    return [dict(zip(names, pick, strict=True)) for pick in picks]


def drawn_rule(choices, years):
    """A first age, a last age and, for the option that takes one, a share."""
    first = whole(15, 30)
    share = choices.get("missing_years") == "OBSERVED_SHARE"
    return first, first + years, whole(1, 100) if share else None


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
    first, last, _ = rule
    width, margin = last - first + 1, whole(1, 3)
    rows = []
    for i, (person, birth) in enumerate(zip(ids, born, strict=True)):
        worked = shuffled([True] * i + [False] * (width - i))
        seen, clear, busy = (some((1, float(RNG.random()))) for _ in "abc")
        for age in range(first - margin, last + margin + 1):
            pay = [whole(1, 2_000), whole(1, 2_000)]
            if counted and i <= width:
                if first <= age <= last:
                    pay[worked[age - first]] = 0
            elif RNG.random() > seen:
                continue
            else:
                pay = [x if RNG.random() < busy else 0 for x in pay]
                pay = [x if RNG.random() < clear else None for x in pay]
            rows.append((person, birth + age, *pay))
    names = ("person_id", "year", "total_earnings", "covered_earnings")
    columns = zip(*shuffled(rows), strict=True)
    return {n: list(c) for n, c in zip(names, columns, strict=True)}


def drawn_sample(ids):
    """The whole sample, with ties, blanks and people of no weight.

    The first three people have a weight and a value, one in each cohort.
    """
    size = len(ids)
    cohorts = [whole(1, 100) + 100 * i for i in range(3)]
    sample = {
        "person_id": ids,
        "birth_cohort": [some(cohorts) for _ in ids],
        WEIGHT: [whole(0, 9) for _ in ids],
    }
    sample["birth_cohort"][:3] = cohorts
    sample[WEIGHT][:3] = [whole(1, 9) for _ in cohorts]
    for name in (OWN_VALUE, SHARED_VALUE):
        values = [whole(-2 * size, 4 * size) for _ in ids]
        blank = [i > 2 and RNG.random() < 0.1 for i in range(size)]
        sample[name] = [
            None if b else v for v, b in zip(values, blank, strict=True)
        ]
    order = shuffled(range(size))
    return {name: [v[i] for i in order] for name, v in sample.items()}


def scene(table, rule, size, ids=None, counted=False):
    """People, their histories and the whole sample that they come from."""
    ids = ids or neighbors(size + size // 2)
    sexes = SEX if table == SEXES else GENDER
    pairs = spread(product(listed(sexes), listed(MARITAL)), size)
    # Birth years whose last years stay under 2048, which a float16 counts.
    born = [whole(1900, 1950) for _ in ids]
    late = [0 if counted else some((-1, 0, 1)) for _ in ids]
    people = {
        "person_id": ids[:size],
        "sex": [sex for sex, _ in pairs],
        "marital_status": [marital for _, marital in pairs],
        RACE: spread(listed("boomers_race"), size),
        "education_years": spread([*range(MOST_SCHOOL + 1), None], size),
        "age": spread([*range(OLDEST + 1), None], size),
        "birth_year": born[:size],
        "last_year": [
            b + rule[1] + n for b, n in zip(born, late, strict=True)
        ][:size],
    }
    for name in ("birth_year", "last_year"):
        people[name][-whole(1, 3)] = None
    history = drawn_history(ids, born, rule, counted)
    sample = drawn_sample(ids)
    return {"people": people, "history": history, "population": sample}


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
        if low is None or value >= low:
            if high is None or value <= high:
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
    if sex is None or marital is None:
        return "missing"
    keys = code_of(GENDER, sex), code_of(MARITAL, marital)
    if ":" in keys[1]:
        return keys[1]
    labels = {
        r["key"]: r["label"]
        for g in (GENDER, MARITAL)
        for r in GROUPS[g]["rows"]
    }
    label = ": ".join(labels[k] for k in keys)
    rows = GROUPS[CROSSED]["rows"]
    return next(row["key"] for row in rows if row["label"] == label)


def worked_years(birth, end, seen, choices, rule):
    """The fewest and the most years that a person can have worked."""
    first, last, percent = rule
    if birth is None or end is None or end < birth + last:
        return None
    ages = range(first, last + 1)
    known = [seen[birth + a] for a in ages if seen.get(birth + a) is not None]
    worked = sum(amount > 0 for amount in known)
    if choices["missing_years"] == "BOUNDS":
        return worked, worked + len(ages) - len(known)
    if Fraction(len(known), len(ages)) < Fraction(percent, 100):
        return None
    # A year that isn't full doesn't count: 19.5 is "less than 20 years".
    share = Fraction(worked, len(known))
    return (int(share * len(ages)),) * 2


def years_of(plain, choices, rule):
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
    found = {cohort: list(cuts(sample)) for cohort, sample in samples.items()}
    return [
        None if v is None else 1 + sum(cut < v for cut in found[c])
        for v, c in zip(values, cohorts, strict=True)
    ]


def fifths_of(plain, group, choices):
    sample = plain["population"]
    cohorts = [None] * len(sample["person_id"])
    if choices.get("fifth_population") == "WITHIN_BIRTH_COHORT":
        cohorts = sample["birth_cohort"]
    return ranks_of(sample[VALUES[group]], sample[WEIGHT], cohorts)


def fifth_row(group, rank):
    rows = {row["rank"]: row["key"] for row in GROUPS[group]["rows"]}
    return rows.get(rank, "missing")


def answer(table, choices, rule, plain):
    """Each person's row in each group, or why there is none."""
    people, rows = plain["people"], {}
    for name in TABLES[table]["groups"]:
        values = people.get(GROUPS[name]["inputs"][0])
        if name == LABOR:
            years = years_of(plain, choices, rule)
            ends = [{band_of(name, y) for y in x or ()} for x in years]
            rows[name] = [
                e.pop() if len(e) == 1 else "code:history_incomplete"
                for e in ends
            ]
        elif GROUPS[name]["kind"] == "fifth":
            ids = plain["population"]["person_id"]
            ranks = fifths_of(plain, name, choices)
            rank_of = dict(zip(ids, ranks, strict=True))
            rows[name] = [
                fifth_row(name, rank_of[p]) for p in people["person_id"]
            ]
        elif name == "boomers_education":
            option = CHOICES["education"]["options"][choices["education"]]
            rows[name] = [band_of(name, v, option["bounds"]) for v in values]
        elif GROUPS[name]["kind"] == "band":
            rows[name] = [band_of(name, v) for v in values]
        elif name == CROSSED:
            pairs = zip(values, people["marital_status"], strict=True)
            rows[name] = [crossed(*pair) for pair in pairs]
        else:
            rows[name] = [code_of(name, v) for v in values]
    return rows


# The code's answer.


def own(group, choices):
    """The choices that one group needs."""
    return {c: choices[c] for c in GROUPS[group]["choices"]}


def build(group, frames, choices, rule, key=PERSON):
    """Build one group, with the choices as they are given."""
    if group == LABOR:
        return sg.build_labor_force_years(
            REGISTER,
            group,
            frames["people"],
            frames["history"],
            key=key,
            choices=choices,
            rule=sg.YearsRule(*rule) if isinstance(rule, tuple) else rule,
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


def prepared(table):
    """The table's groups that need a Built."""
    groups = TABLES[table]["groups"]
    return [g for g in groups if g == LABOR or g in VALUES]


def run(table, choices, rule, frames, key=PERSON, edit=dict.values):
    groups = prepared(table)
    built = {g: build(g, frames, own(g, choices), rule) for g in groups}
    return sg.assign_table(
        REGISTER,
        table,
        frames["people"],
        key=key,
        choices=choices,
        built=shuffled(edit(built)),
    )


def same(result, rows, keys):
    """Every person is in the expected row, once, or counted by reason."""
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
        assert long["category"].tolist() == [
            r if r in taken else "unclassified" for r in wanted
        ], name
        assert reasons[name] == dict(
            Counter(r for r in wanted if r not in taken)
        )


def keys_of(plain, key=PERSON):
    return list(zip(*(plain["people"][c] for c in key), strict=True))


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
    rule = drawn_rule(choices, years=whole(40, 60))
    plain = scene(table, rule, size=150, counted=True)  # over 122 ages
    rows = answer(table, choices, rule, plain)
    for name, found in rows.items():
        spec = GROUPS[name]
        assert {row["key"] for row in spec["rows"]} <= set(found)
        for code in spec["unclassified"]:
            assert f"code:{code}" in found
        assert "missing" in found or name == LABOR
    frames = frames_of(plain)
    before = {place: f.copy() for place, f in frames.items()}
    result = run(table, MappingProxyType(choices), rule, frames)
    same(result, rows, keys_of(plain))
    for place, unchanged in before.items():
        pd.testing.assert_frame_equal(frames[place], unchanged)


def test_each_scheme_says_what_the_register_says():
    seen = set()
    for table, choices in CASES:
        spec = TABLES[table]
        labor = LABOR in spec["groups"]
        rule = drawn_rule(choices, years=whole(1, 60)) if labor else None
        years = sg.YearsRule(*rule) if rule else None
        scheme = sg.table_scheme(REGISTER, table, choices, years)
        name = "__".join([table, *(c.lower() for c in choices.values())])
        if rule:
            name += f"__ages_{rule[0]}_{rule[1]}"
            name += f"_share_{rule[2]}" if rule[2] else ""
        source = RAW["sources"][spec["source"]]
        assert scheme.scheme_id == name
        assert scheme.title == spec["caption"]
        assert scheme.population == spec["population"]
        assert scheme.citations == (source["citation"],)
        entries = [*spec["quotes"], *spec["gaps"]]
        assert scheme.notes == tuple(e["text"] for e in entries)
        assert scheme.keys == ("total", *spec["groups"])
        label = spec["total_label"] or "Total (not printed)"
        total = scheme.dimension("total")
        assert (total.label, total.labels) == (label, (label,))
        place = f"{source['extract']} sha256 {source['sha256']} lines "
        place += str(spec["label_line"])
        assert total.source == place
        for key in spec["groups"]:
            group, dimension = GROUPS[key], scheme.dimension(key)
            picked = [
                CHOICES[c]["options"][choices[c]] for c in group["choices"]
            ]
            assert dimension.label == group["heading"] or (
                not group["heading"]
                and dimension.label == "[no printed heading]"
            )
            assert dimension.definition == tuple(
                q["text"] for q in group["quotes"]
            )
            assert dimension.notes == tuple(
                e["text"] for e in (*group["gaps"], *picked)
            )
            lines = [e["line"] for e in (*group["quotes"], *group["gaps"])]
            assert dimension.source == ", ".join(
                [place, *(str(n) for n in lines if n is not None)]
            )
            rows = [(r["key"], r["label"]) for r in group["rows"]]
            taken = dimension.categories
            assert [(c.key, c.label) for c in taken] == rows
        seen.add(scheme.scheme_id)
    assert len(seen) == len(CASES)


# What a column may be, and what a cell in it may be.

WHOLE = [np.dtype(c).type for c in "bBhHiIlLqQ"]  # C's whole-number types
FLOATS = [np.float16, np.float32, np.float64]
WIDE = np.dtype(np.longdouble).itemsize > 8  # 64 bits, by decision 10
if not WIDE:
    FLOATS.append(np.longdouble)
NULLABLE = [f"{u}Int{n}" for u in ("", "U") for n in (8, 16, 32, 64)]
TEXTS = [pd.StringDtype("python", na_value=blank) for blank in (pd.NA, nan)]
if find_spec("pyarrow"):  # decision 21
    TEXTS += [pd.StringDtype("pyarrow", na_value=b) for b in (pd.NA, nan)]
# Each column that a table reads: its table, frame, name and kind.
COLUMNS = [
    (AGES, "people", "age", "number"),
    (SEXES, "people", "sex", "code"),
    (FIGURE_3, "population", "birth_cohort", "id"),
    *((TABLE_19, "people", c, "code") for c in ("sex", "marital_status")),
    (TABLE_19, "people", RACE, "code"),
    *((TABLE_19, "people", c, "number") for c in ("birth_year", "last_year")),
    (TABLE_19, "people", "education_years", "number"),
    (TABLE_21, "history", "year", "number"),
    (TABLE_21, "history", "total_earnings", "number"),
    (TABLE_21, "history", "covered_earnings", "number"),
    *(
        (TABLE_21, "population", c, "number")
        for c in (OWN_VALUE, SHARED_VALUE, WEIGHT)
    ),
    *(
        (TABLE_19, place, "person_id", "id")
        for place in ("people", "history", "population")
    ),
]
NEVER_BLANK = {"year", WEIGHT}
each_column = pytest.mark.parametrize(
    ("table", "place", "column", "kind"),
    COLUMNS,
    ids=[
        f"{table}-{place}-{column if column in NAMES else kind}-{i}"
        for i, (table, place, column, kind) in enumerate(COLUMNS)
    ],
)


def small(table, ids=None):
    """A small scene, with ids that every whole-number type holds."""
    choices = some(choices_of(TABLES[table]["groups"]))
    if table == FIGURE_3:
        choices["fifth_population"] = "WITHIN_BIRTH_COHORT"
    rule = drawn_rule(choices, years=whole(4, 9))
    size = 12  # people, and 6 more in the sample
    ids = ids or shuffled(range(1, 128))[: size + size // 2]
    return choices, rule, scene(table, rule, size, ids)


def with_text(plain, column):
    """The same people, with text for the numbers of one identifier."""
    held = {v for p in plain.values() for v in p.get(column, ())}
    names = {value: secret() for value in held}
    return {
        place: {
            c: [names[v] for v in values] if c == column else values
            for c, values in columns.items()
        }
        for place, columns in plain.items()
    }


def changed(plain, place, column, values):
    return plain | {place: plain[place] | {column: values}}


def swapped(frames, place, column, series):
    """The frames with one column stored as the series is."""
    old = frames[place]
    new = old.assign(**{column: series.set_axis(old.index)})
    return frames | {place: new}


def fits(kind, value):
    if issubclass(kind, np.integer):
        low, high = np.iinfo(kind).min, np.iinfo(kind).max
        return isinstance(value, int) and low <= value <= high
    return float(kind(value)) == value


def category(values):
    """A category with far more than 128 levels that no row holds."""
    unused = [pd.Timestamp(whole(0, 9), unit="D")]
    unused += [word() for _ in range(whole(129, 300))]
    levels = [*unused, *dict.fromkeys(v for v in values if v is not None)]
    codes = [-1 if v is None else levels.index(v) for v in values]
    levels = pd.Index(levels, dtype=object)
    return pd.Series(pd.Categorical.from_codes(codes, categories=levels))


def storages(values, kind):
    """The values in every sort of column that can hold them."""
    present = [v for v in values if v is not None]
    yield cells(values)
    yield category(values)
    yield pd.Series(values, dtype=object).astype("category")
    if any(isinstance(v, str) for v in present):
        yield from (pd.Series(values, dtype=dtype) for dtype in TEXTS)
        return
    whole_types = [t for t in WHOLE if all(fits(t, v) for v in present)]
    if len(present) == len(values):
        yield from (pd.Series(np.array(values, t)) for t in whole_types)
    for name in NULLABLE:
        if getattr(np, name.lower()) in whole_types:
            yield pd.Series(values, dtype=name)
    if kind == "number":
        floats = [nan if v is None else v for v in values]
        yield from (pd.Series(np.array(floats, t)) for t in FLOATS)
        yield from (pd.Series(values, dtype=f"Float{n}") for n in (32, 64))


@each_column
def test_a_column_may_be_stored_in_each_allowed_way(
    table, place, column, kind
):
    choices, rule, plain = small(table)
    values = plain[place][column]
    versions = [plain]
    if kind == "id":
        versions.append(with_text(plain, column))
    elif kind == "number":
        # Without blanks, so that NumPy's whole numbers can hold it.
        fill = some(v for v in values if v is not None)
        full = [fill if v is None else v for v in values]
        versions.append(changed(plain, place, column, full))
    for version in versions:
        rows = answer(table, choices, rule, version)
        frames = frames_of(version)
        for series in storages(version[place][column], kind):
            result = run(
                table, choices, rule, swapped(frames, place, column, series)
            )
            same(result, rows, keys_of(version))


def odd_columns(size, kind):
    """A column in each sort of storage that isn't on the list."""
    n = np.arange(size) + whole(1, 9)
    dates = pd.Series(n.astype("datetime64[s]"))
    odd = [
        pd.Series(pd.arrays.SparseArray(n)),
        pd.Series(pd.arrays.SparseArray(n.astype(float))),
        dates,
        dates.dt.tz_localize("UTC"),
        pd.Series(n.astype("timedelta64[s]")),
        dates.dt.to_period("D"),
        pd.Series(pd.arrays.IntervalArray.from_arrays(n, n + 1)),
        pd.Series(n.astype(np.complex64)),
        pd.Series(n.astype(np.complex128)),
        pd.Series(n % 2 == 0),
        pd.Series(n % 2 == 0, dtype="boolean"),
    ]
    if WIDE:
        odd.append(pd.Series(n.astype(np.longdouble)))
    if find_spec("pyarrow"):
        odd += [pd.Series(n, dtype="int64[pyarrow]"), cells([word()] * size)]
        odd[-1] = (
            odd[-1]
            .astype("string[pyarrow]")
            .astype(pd.ArrowDtype(__import__("pyarrow").string()))
        )
    if size:
        odd += [odd[i].astype("category") for i in (2, 4, 6, 9)]
        if kind != "number":
            odd += [pd.Series(n.astype(float)), pd.Series(n, dtype="Float64")]
        if kind == "code":
            odd += [pd.Series(n), pd.Series(n, dtype="Int64")]
        if kind == "number":
            odd += [pd.Series([secret()] * size, dtype=t) for t in TEXTS]
    return odd


@each_column
def test_a_column_stored_in_any_other_way_is_refused(
    table, place, column, kind
):
    choices, rule, plain = small(table)
    frames = frames_of(plain)
    for series in odd_columns(len(frames[place]), kind):
        changed_frames = swapped(frames, place, column, series)
        refused(lambda f=changed_frames: run(table, choices, rule, f), column)


def subclass(kind, value):
    return type(word(), (kind,), {})(value)


def member(kind, value):
    """The one member of an enumeration that is also a number or text."""
    return next(iter(kind(word(), {word(): value})))


class TextEnum(str, Enum):  # noqa: UP042
    """Text and enumeration at once, on every Python that we support."""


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
    kinds = [" ", "\t", "\n", "\r", "\u00a0", "\u2003", "\u3000"]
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


@each_column
def test_an_object_cell_may_have_each_allowed_type(table, place, column, kind):
    choices, rule, plain = small(table)
    values, frames = plain[place][column], frames_of(plain)

    def one(at, cell):
        """The answer when one cell of the column is another."""
        column_ = cells([*values[:at], cell, *values[at + 1 :]])
        return run(
            table, choices, rule, swapped(frames, place, column, column_)
        )

    at = some(i for i, v in enumerate(values) if v is not None)
    rows = answer(table, choices, rule, plain)
    for cell in typed(values[at], kind):
        same(one(at, cell), rows, keys_of(plain))
    if kind == "id":
        return
    without = changed(
        plain, place, column, [*values[:at], None, *values[at + 1 :]]
    )
    if column in NEVER_BLANK:
        for cell in blanks(kind):
            refused(lambda c=cell: one(at, c), column)
    else:
        rows = answer(table, choices, rule, without)
        for cell in blanks(kind):
            same(one(at, cell), rows, keys_of(plain))


def odd_cells(n):
    """The number n as each type that no column takes."""
    yield from (bool(n), np.bool_(n), Decimal(n), Decimal("NaN"), Fraction(n))
    yield from (np.timedelta64(n, "D"), np.timedelta64("NaT", "D"))
    yield from (np.datetime64(n, "D"), pd.NaT, pd.Timestamp(n, unit="D"))
    yield from (pd.Timedelta(n, unit="D"), complex(n), np.complex64(n))
    yield from (np.complex128(n), str(n).encode(), [n], (n,), {n}, object())
    yield from (np.array([n]), subclass(int, n), subclass(float, n))
    yield from (subclass(np.int64, n), subclass(np.float64, n))
    yield from (member(IntEnum, n), hostile(object), hostile(int, n))
    yield from (hostile(float, n), hostile(np.float64, n))
    if WIDE:
        yield np.longdouble(n)


def odd_numbers(n):
    yield from (str(n), np.str_(n), secret(), subclass(str, spaces()))
    yield from (inf, -inf, np.float32(inf), hostile(str, spaces()))
    yield from (2 ** whole(99, 2_000), -(2 ** whole(99, 2_000)))


def odd_ids(value):
    """Blanks, floats, text among numbers and numbers among text."""
    yield from (None, pd.NA, nan, np.float32(nan), "", spaces())
    if isinstance(value, str):
        yield from (whole(1, 99), np.int64(whole(1, 99)), np.str_(value))
        yield from (subclass(str, value), member(TextEnum, value))
        yield hostile(str, value)
    else:
        yield from (
            secret(),
            str(value),
            *(t(value) for t in (float, *FLOATS)),
        )
        yield from (2**64, -(2**63) - 1)  # just past decision 10's limits


def odd_codes(column, table):
    """Numbers, and text that the register doesn't list for this group."""
    group = next(
        g for g in TABLES[table]["groups"] if GROUPS[g]["inputs"][0] == column
    )
    taken = listed(group)
    known = some(c for c in taken if c)
    yield from (whole(1, 99), np.int64(whole(1, 99)), float(whole(1, 99)))
    yield from (secret(), "", spaces(), known.upper(), f"{known} ")
    yield from (f"{known}:{known}", member(TextEnum, secret()))
    for other in (GENDER, SEX, MARITAL, "boomers_race"):
        yield from (c for c in listed(other) if c not in taken)


@each_column
def test_an_object_cell_of_any_other_type_is_refused(
    table, place, column, kind
):
    choices, rule, plain = small(table)
    versions = [plain]
    if kind == "id":
        versions.append(with_text(plain, column))
    for version in versions:
        values, frames = version[place][column], frames_of(version)
        spots = [i for i, v in enumerate(values) if v is not None]
        for at in (spots[0], some(spots[1:])):
            value = values[at]
            odd = [
                *odd_cells(whole(1, 99) if isinstance(value, str) else value)
            ]
            if kind == "number":
                odd += odd_numbers(value)
            elif kind == "id":
                odd += odd_ids(value)
            else:
                odd += odd_codes(column, table)
            for cell in odd:
                series = cells([*values[:at], cell, *values[at + 1 :]])
                f = swapped(frames, place, column, series)
                refused(lambda f=f: run(table, choices, rule, f), column)


# The lowest and the highest number of each column.
LIMITS = {
    "age": (0, OLDEST),
    "education_years": (0, MOST_SCHOOL),
    **dict.fromkeys(("birth_year", "last_year", "year"), (0, AMOUNT)),
    **dict.fromkeys(("total_earnings", "covered_earnings"), (0, AMOUNT)),
    OWN_VALUE: (-AMOUNT, AMOUNT),
    SHARED_VALUE: (-AMOUNT, AMOUNT),
    WEIGHT: (0, AMOUNT),
}
WHOLE_NUMBERS = {"age", "education_years", "birth_year", "last_year", "year"}


@pytest.mark.parametrize(
    ("table", "place", "column"), [c[:3] for c in COLUMNS if c[3] == "number"]
)
def test_a_number_is_taken_up_to_its_limits(table, place, column):
    choices, rule, plain = small(table)
    values, frames = plain[place][column], frames_of(plain)
    at, (low, high) = whole(3, len(values) - 1), LIMITS[column]

    def ways(number):
        new = [*values[:at], number, *values[at + 1 :]]
        yield new, cells(new)
        yield new, pd.Series(
            [nan if v is None else v for v in new], None, float
        )
        if isinstance(number, int):
            yield new, pd.Series(new, dtype="Int64")

    def attempt(series):
        return run(
            table, choices, rule, swapped(frames, place, column, series)
        )

    for number in (low, high):
        for new, series in ways(number):
            rows = answer(
                table, choices, rule, changed(plain, place, column, new)
            )
            same(attempt(series), rows, keys_of(plain))
    past = [low - 1, high + 1, low - float(RNG.random()), inf, -inf]
    past.append(float(np.nextafter(float(high), inf)))
    if column in WHOLE_NUMBERS:
        past.append(whole(low, MOST_SCHOOL - 1) + float(RNG.random()))
    for number in past:
        for _, series in ways(number):
            refused(lambda s=series: attempt(s), column)


@pytest.mark.parametrize(
    ("table", "place", "column"),
    [c[:3] for c in COLUMNS if c[3] != "id" and c[2] not in NEVER_BLANK],
)
def test_a_column_may_be_blank_from_top_to_bottom(table, place, column):
    choices, rule, plain = small(table)
    empty = [None] * len(plain[place][column])
    rows = answer(table, choices, rule, changed(plain, place, column, empty))
    frames = frames_of(plain)
    stored = [cells(empty), pd.Series(empty, dtype=float), category(empty)]
    stored += [pd.Series(empty, dtype=t) for t in (*TEXTS, *NULLABLE)]
    for series in stored:
        result = run(
            table, choices, rule, swapped(frames, place, column, series)
        )
        same(result, rows, keys_of(plain))


def test_an_empty_history_is_taken_in_the_same_columns_only():
    for ids in (None, [secret() for _ in range(18)]):  # 12 people, 6 more
        choices, rule, plain = small(TABLE_19, ids)
        for column in plain["history"]:
            none = {c: [] for c in plain["history"]}
            rows = answer(TABLE_19, choices, rule, plain | {"history": none})
            frames = frames_of(plain)
            frames["history"] = frames["history"].iloc[:0]
            kind = "id" if column == "person_id" else "number"
            stored = [*storages([], kind), pd.Series([], dtype=TEXTS[0])]
            for series in stored:
                f = swapped(frames, "history", column, series)
                result = run(TABLE_19, choices, rule, f)
                same(result, rows, keys_of(plain))
            for series in odd_columns(0, kind):
                f = swapped(frames, "history", column, series)
                refused(lambda f=f: run(TABLE_19, choices, rule, f), column)


# Columns by name.


@each_column
def test_a_column_that_is_read_stands_there_once(table, place, column, kind):
    choices, rule, plain = small(table)
    frames, old = frames_of(plain), plain[place]

    def attempt(new):
        return run(table, choices, rule, frames | {place: new})

    lacking = frames[place].drop(columns=column)
    chosen = choices.get("labor_force_year", "")
    if column.endswith("_earnings") and not chosen.endswith(column.upper()):
        # Only the amount that the choice names has to be there.
        same(
            attempt(lacking),
            answer(table, choices, rule, plain),
            keys_of(plain),
        )
    else:
        refused(lambda: attempt(lacking), column)
    twice = pd.concat([frames[place], frames[place][[column]]], axis=1)
    refused(lambda: attempt(twice), column)
    levels = pd.MultiIndex.from_product([list(old), [word()]])
    refused(lambda: attempt(frames[place].set_axis(levels, axis=1)), *PERSON)


@pytest.mark.parametrize("table", TABLES)
def test_columns_that_no_table_reads_change_nothing(table):
    """They may stand twice, or have the names of the code's own columns."""
    choices, rule, plain = small(table)
    rows, frames = answer(table, choices, rule, plain), frames_of(plain)
    names = TABLES[table]["groups"]
    taken = [*names, *(f"{name}_" for name in names), word()]
    for place, old in frames.items():
        more = {n: [secret() for _ in range(len(old))] for n in taken}
        extra = frame(more).set_axis(old.index)
        frames[place] = pd.concat([old, extra, extra], axis=1)
    result = run(table, choices, rule, frames)
    same(result, rows, keys_of(plain))
    columns = result.assignment.columns
    assert set(columns) == set(names)
    assert not set(columns.values()) & set(frames["people"])


@pytest.mark.parametrize("table", TABLES)
def test_a_key_may_have_the_name_of_any_column(table):
    """The caller's own key columns stay as they are."""
    choices, rule, plain = small(table)
    names = TABLES[table]["groups"]
    size = len(plain["people"]["person_id"])
    for name in names:
        extra = {
            name: [secret() for _ in range(size)],
            f"{name}_": [whole(1, 9) for _ in range(size)],
        }
        version = plain | {"people": plain["people"] | extra}
        key = (name, "person_id", f"{name}_")
        result = run(table, choices, rule, frames_of(version), key=key)
        same(
            result,
            answer(table, choices, rule, version),
            keys_of(version, key),
        )
        assert result.assignment.key_columns == key
        assert result.assignment.columns[name] not in key


# Keys and identifiers.

READERS = {
    LABOR: ("people", TABLE_19),
    OWN: ("population", TABLE_19),
    AGES: ("people", AGES),
}


def read(name, frames, choices, rule, key=PERSON):
    """Call the function that reads its people by this key."""
    if name in GROUPS:
        return build(name, frames, own(name, choices), rule, key)
    return sg.assign_table(
        REGISTER, name, frames["people"], key=key, choices=choices
    )


@pytest.mark.parametrize("name", READERS)
def test_a_key_is_a_list_of_distinct_columns(name):
    place, table = READERS[name]
    choices, rule, plain = small(table)
    frames = frames_of(plain)
    assert read(name, frames, choices, rule, list(PERSON))
    bad = [*PERSON, None, [], (), set(PERSON), iter(PERSON), PERSON * 2]
    bad += [(None,), (whole(1, 9),), ("",), (spaces(),), (*PERSON, None)]
    for key in bad:
        refused(lambda k=key: read(name, frames, choices, rule, k), name)
    absent = word()
    refused(
        lambda: read(name, frames, choices, rule, (*PERSON, absent)), absent
    )
    old = frames[place]
    for new in (old.iloc[:0], pd.concat([old, old.iloc[-1:]])):
        f = frames | {place: new}
        refused(lambda f=f: read(name, f, choices, rule), name)


@pytest.mark.parametrize("table", [TABLE_19, FIGURE_3])
def test_people_match_on_their_exact_number(table):
    """Neighbors stay apart at both ends, however each frame stores them."""
    size = 18  # 12 people and 6 more
    starts = [-(2**63), 2**64 - size, 2**63 - size // 2, whole(2**60, 2**61)]
    for start in starts:
        ids = shuffled(range(start, start + size))
        choices, rule, plain = small(table, ids)
        rows = answer(table, choices, rule, plain)
        for _ in range(3):
            frames = frames_of(plain)
            for place, columns in plain.items():
                series = some([*storages(columns["person_id"], "id")])
                frames = swapped(frames, place, "person_id", series)
            same(run(table, choices, rule, frames), rows, keys_of(plain))


@pytest.mark.parametrize(
    ("table", "place"),
    [
        *((TABLE_19, p) for p in ("people", "history", "population")),
        *((FIGURE_3, p) for p in ("people", "population")),
    ],
)
def test_numbers_and_text_never_meet(table, place):
    """Not in a key, and not when person_id isn't in the key."""
    choices, rule, plain = small(table)
    text = [str(v) for v in plain[place]["person_id"]]
    version = changed(plain, place, "person_id", text)
    refused(lambda: run(table, choices, rule, frames_of(version)), *PERSON)
    if table == TABLE_19 and place != "population":
        size = len(plain["people"]["person_id"])
        version["people"][DRAW] = shuffled(range(size))
        frames = frames_of(version)
        needed = own(LABOR, choices)
        refused(lambda: build(LABOR, frames, needed, rule, (DRAW,)), *PERSON)


def drawn_twice(plain):
    """Each person in two draws, with a rank value of its own in each."""
    draws = [whole(1, 9), whole(10, 99)]
    people, sample = plain["people"], plain["population"]
    size = len(sample["person_id"])
    sample = {c: v * 2 for c, v in sample.items()}
    sample[DRAW] = [d for d in draws for _ in range(size)]
    sample[SHARED_VALUE] = [whole(-999, 999) for _ in range(2 * size)]
    size = len(people["person_id"])
    order = shuffled(range(2 * size))
    people = {c: v * 2 for c, v in people.items()}
    people[DRAW] = [d for d in draws for _ in range(size)]
    people = {c: [v[i] for i in order] for c, v in people.items()}
    return plain | {"people": people, "population": sample}


def test_a_built_is_matched_on_its_own_key_in_any_order():
    choices, rule, plain = small(FIGURE_3)
    plain = drawn_twice(plain)
    frames = frames_of(plain)
    built = build(FIGURE_SHARED, frames, choices, rule, (DRAW, *PERSON))
    assert built.key == (DRAW, "person_id")

    def attempt(people, key):
        return sg.assign_table(
            REGISTER,
            FIGURE_3,
            people,
            key=key,
            choices=choices,
            built=[built],
        )

    sample = plain["population"]
    ranks = fifths_of(plain, FIGURE_SHARED, choices)
    ids = zip(sample["person_id"], sample[DRAW], strict=True)
    rank_of = dict(zip(ids, ranks, strict=True))
    key = ("person_id", DRAW)
    rows = [fifth_row(FIGURE_SHARED, rank_of[k]) for k in keys_of(plain, key)]
    result = attempt(frames["people"], key)
    same(result, {FIGURE_SHARED: rows}, keys_of(plain, key))
    # A column of the Built's key that isn't in the caller's is read too.
    own = {word(): shuffled(range(len(rows)))}
    people = plain | {"people": plain["people"] | own}
    result = attempt(frame(people["people"]), tuple(own))
    same(result, {FIGURE_SHARED: rows}, keys_of(people, own))
    text = [str(d) for d in plain["people"][DRAW]]
    for bad in (text, [*text[1:], None]):
        other = frame(people["people"] | {DRAW: bad})
        refused(lambda p=other: attempt(p, tuple(own)), DRAW)
    lacking = frame(people["people"]).drop(columns=DRAW)
    refused(lambda: attempt(lacking, tuple(own)), DRAW)


def test_the_same_person_may_stand_in_two_draws():
    choices, rule, plain = small(TABLE_19)
    twice = plain | {"people": drawn_twice(plain)["people"]}
    frames, key = frames_of(twice), (DRAW, "person_id")
    keys = {LABOR: key, OWN: PERSON, SHARED: PERSON}
    built = [
        build(g, frames, own(g, choices), rule, k) for g, k in keys.items()
    ]
    result = sg.assign_table(
        REGISTER,
        TABLE_19,
        frames["people"],
        key=key,
        choices=choices,
        built=built,
    )
    same(result, answer(TABLE_19, choices, rule, twice), keys_of(twice, key))


# A Built that doesn't fit the table, the people or the choices.


def refit(group, **changes):
    """Replace parts of one Built. A callable gets the part as it was."""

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
    choices, rule, plain = small(table)
    frames, first = frames_of(plain), plain["people"]["person_id"][0]
    other = {FIGURE_3: (TABLE_19, OWN)}.get(table, (FIGURE_3, FIGURE_SHARED))
    choices_, rule_, plain_ = small(other[0])
    stranger = build(
        other[1], frames_of(plain_), own(other[1], choices_), rule_
    )

    def attempt(edit, *names):
        refused(lambda: run(table, choices, rule, frames, edit=edit), *names)

    for group in prepared(table):
        attempt(lambda b, g=group: [v for k, v in b.items() if k != g], group)
        attempt(lambda b, g=group: [*b.values(), b[g]], group)
        attempt(refit(group, register_sha256=word()), group)
        attempt(refit(group, choices=lambda c: c | {word(): word()}), group)
        for name in GROUPS[group]["choices"]:
            left = own(group, choices)
            del left[name]
            attempt(refit(group, choices=left), group)
            for pick in open_options(name):
                if pick != choices[name]:
                    new = own(group, choices) | {name: pick}
                    attempt(refit(group, choices=new), group)
        for key in ((), PERSON * 2, "person_id"):
            attempt(refit(group, key=key), group)
        attempt(
            refit(group, frame=lambda f: f[f["person_id"] != first]), group
        )
        attempt(refit(group, frame=lambda f: f.iloc[:0]), group)
        attempt(
            refit(group, frame=lambda f: pd.concat([f, f.iloc[:1]])), group
        )
        if group == LABOR:
            attempt(refit(group, rule=None), group)
        else:
            attempt(refit(group, rule=sg.YearsRule(*rule)), group)
        for column in GROUPS[group]["inputs"]:
            attempt(
                refit(group, frame=lambda f, c=column: f.drop(columns=c)),
                column,
            )
            f = swapped(frames, "people", column, cells([None] * 12))
            refused(lambda f=f: run(table, choices, rule, f), column)
    attempt(lambda b: [*b.values(), stranger], table)
    attempt(lambda b: [*b.values(), stranger.frame], table)


def test_a_table_without_a_built_takes_none():
    choices, rule, plain = small(TABLE_19)
    frames = frames_of(plain)
    built = build(OWN, frames, {}, rule)
    refused(
        lambda: sg.assign_table(
            REGISTER,
            AGES,
            frames["people"],
            key=PERSON,
            choices={},
            built=[built],
        ),
        AGES,
    )


@pytest.mark.parametrize("group", [OWN, SHARED, FIGURE_SHARED])
def test_a_rank_is_a_whole_number_from_1_to_5(group):
    table = FIGURE_3 if group == FIGURE_SHARED else TABLE_19
    choices, rule, plain = small(table)
    frames, (column,) = frames_of(plain), GROUPS[group]["inputs"]
    ids = plain["population"]["person_id"]
    ranks = spread([*range(1, 6), None], len(ids))
    rows = answer(table, choices, rule, plain)
    rank_of = dict(zip(ids, ranks, strict=True))
    rows[group] = [
        fifth_row(group, rank_of[p]) for p in plain["people"]["person_id"]
    ]

    def edit(series):
        return refit(
            group, frame=lambda f: swapped({0: f}, 0, column, series)[0]
        )

    for series in storages(ranks, "number"):
        result = run(table, choices, rule, frames, edit=edit(series))
        same(result, rows, keys_of(plain))
    at = whole(0, len(ids) - 1)
    for bad in (0, 6, whole(1, 4) + float(RNG.random()), *odd_cells(1)):
        series = cells([*ranks[:at], bad, *ranks[at + 1 :]])
        refused(
            lambda s=series: run(table, choices, rule, frames, edit=edit(s)),
            column,
        )


def test_labor_years_must_lie_inside_the_window():
    choices, rule, plain = small(TABLE_19)
    frames, (low, high) = frames_of(plain), GROUPS[LABOR]["inputs"]
    width = rule[1] - rule[0] + 1
    size = len(plain["people"]["person_id"])
    rows = answer(TABLE_19, choices, rule, plain)

    def attempt(lows, highs):
        def put(old):
            new = swapped({0: old}, 0, low, cells(lows))
            return swapped(new, 0, high, cells(highs))[0]

        edit = refit(LABOR, frame=put)
        return run(TABLE_19, choices, rule, frames, edit=edit)

    lows = [whole(0, width) for _ in range(size)]
    highs = [whole(n, width) for n in lows]
    lows[0], highs[1] = None, None  # one end blank is as good as both
    pairs = zip(lows, highs, strict=True)
    rows[LABOR] = [
        "code:history_incomplete" if None in p else "years_under_20"
        for p in pairs  # the window here is shorter than 20 years
    ]
    same(attempt(lows, highs), rows, keys_of(plain))
    at, middle = whole(2, size - 1), whole(1, width - 1)
    for a, b in ((middle, middle - 1), (middle, width + 1)):
        refused(
            lambda a=a, b=b: attempt(
                [*lows[:at], a, *lows[at + 1 :]],
                [*highs[:at], b, *highs[at + 1 :]],
            ),
            LABOR,
        )
    for bad in (-1, whole(0, 3) + float(RNG.random()), *odd_cells(1)):
        for values, name in ((lows, low), (highs, high)):
            new = [*values[:at], bad, *values[at + 1 :]]
            both = (new, highs) if name == low else (lows, new)
            refused(lambda b=both: attempt(*b), name)


# Choices, rules and what is recorded of them.


def schemed(table, choices, rule):
    rule = sg.YearsRule(*rule) if LABOR in TABLES[table]["groups"] else None
    return sg.table_scheme(REGISTER, table, choices, rule)


def test_a_choice_is_made_once_and_from_the_open_options():
    """In a table, and in each group that is built before it."""
    asked = [(t, TABLES[t]["groups"], t) for t in TABLES]
    asked += [(g, [g], t) for t in (TABLE_19, FIGURE_3) for g in prepared(t)]
    for name, groups, table in asked:
        for choices in choices_of(groups):
            rule = drawn_rule(choices, years=whole(4, 9))
            frames = frames_of(scene(table, rule, 6))

            def attempt(new, n=name, f=frames, r=rule):
                if n in TABLES:
                    return schemed(n, new, r)
                return build(n, f, new, r)

            assert attempt(choices)
            refused(lambda: attempt(choices | {word(): word()}), name)
            for bad in (None, [*choices.items()], word()):
                refused(lambda b=bad: attempt(b), name)
            for choice in choices:
                left = {k: v for k, v in choices.items() if k != choice}
                refused(lambda c=left: attempt(c), choice)
                bad = [secret(), None, whole(0, 9), [choices[choice]]]
                bad.append(choices[choice].lower())
                for pick in bad:
                    new = choices | {choice: pick}
                    refused(lambda c=new: attempt(c), choice)
                for pick, option in CHOICES[choice]["options"].items():
                    if "refused" in option:
                        new = choices | {choice: pick}
                        refused(
                            lambda c=new: attempt(c), pick, option["refused"]
                        )


def test_an_unknown_table_or_the_wrong_group_is_refused():
    choices, rule, plain = small(TABLE_19)
    frames, name = frames_of(plain), word()
    refused(lambda: sg.table_scheme(REGISTER, name, {}), name)
    refused(
        lambda: sg.assign_table(
            REGISTER, name, frames["people"], key=PERSON, choices={}
        ),
        name,
    )
    for group in (name, *GROUPS):
        if group != LABOR:
            refused(
                lambda g=group: sg.build_labor_force_years(
                    REGISTER,
                    g,
                    frames["people"],
                    frames["history"],
                    key=PERSON,
                    choices=own(LABOR, choices),
                    rule=sg.YearsRule(*rule),
                ),
                group,
            )
        if group not in VALUES:
            needed = own(group, choices) if group in GROUPS else {}
            refused(
                lambda g=group, n=needed: sg.build_fifths(
                    REGISTER,
                    g,
                    frames["population"],
                    key=PERSON,
                    value=OWN_VALUE,
                    weight=WEIGHT,
                    choices=n,
                ),
                group,
            )


def labor_choices(missing):
    pick = some(open_options("labor_force_year"))
    return {"labor_force_year": pick, "missing_years": missing}


RULE_TYPES = [int, float, *WHOLE, *FLOATS]


@pytest.mark.parametrize("missing", ["BOUNDS", "OBSERVED_SHARE"])
def test_a_rule_is_recorded_as_plain_whole_numbers(missing):
    choices = some(choices_of(TABLES[TABLE_19]["groups"]))
    choices |= labor_choices(missing)
    share = whole(1, 99) if missing == "OBSERVED_SHARE" else None
    first = whole(1, 60)
    # 0 to 120 are the ages of decision 11, and a share is from 1 to 100.
    rules = [(first, whole(first, 119), share), (0, OLDEST, share)]
    rules += [(first, first, share and 1), (OLDEST, OLDEST, share and 100)]
    for rule in rules:
        plain = scene(TABLE_19, rule, 6)
        frames = frames_of(plain)
        rows = answer(TABLE_19, choices, rule, plain)
        name = schemed(TABLE_19, choices, rule).scheme_id
        for kind in RULE_TYPES:
            as_kind = tuple(None if n is None else kind(n) for n in rule)
            result = run(TABLE_19, choices, as_kind, frames)
            same(result, rows, keys_of(plain))
            assert result.scheme.scheme_id == name
            told = result.provenance
            assert json.loads(json.dumps(told)) == {
                "register_sha256": REGISTER.sha256,
                "table_id": TABLE_19,
                "choices": choices,
                "rule": dict(
                    zip(
                        ("first_age", "last_age", "min_observed_percent"),
                        rule,
                        strict=True,
                    )
                ),
                "inputs": {
                    g: GROUPS[g]["inputs"] for g in TABLES[TABLE_19]["groups"]
                },
            }
            assert {
                type(n) for n in told["rule"].values() if n is not None
            } == {int}


@pytest.mark.parametrize("missing", ["BOUNDS", "OBSERVED_SHARE"])
def test_a_rule_outside_its_limits_is_refused(missing):
    choices = some(choices_of(TABLES[TABLE_19]["groups"]))
    choices |= labor_choices(missing)
    share = whole(1, 100) if missing == "OBSERVED_SHARE" else None
    first, last = whole(1, 50), whole(51, 119)
    frames = frames_of(scene(TABLE_19, (first, last, share), 6))
    part = float(RNG.random())
    odd = [None, nan, inf, *odd_cells(first), str(first), subclass(str, "")]
    bad = [(-1, last, share), (first, OLDEST + 1, share)]
    bad += [(last, first, share), (first, first - 1, share)]
    bad += [(first + part, last, share), (first, last + part, share)]
    bad += [(x, last, share) for x in odd]
    bad += [(first, x, share) for x in odd]
    if share:
        bad += [(first, last, x) for x in (0, 101, share - part, *odd)]
    else:
        bad += [(first, last, x) for x in (whole(1, 100), 0, nan, False)]
    rules = [sg.YearsRule(*x) for x in bad]
    needed = own(LABOR, choices)
    for rule in (*rules, None, [first, last, share], {"first_age": first}):
        refused(
            lambda r=rule: sg.table_scheme(REGISTER, TABLE_19, choices, r),
            LABOR,
        )
        refused(lambda r=rule: build(LABOR, frames, needed, r), LABOR)


def test_only_a_table_with_labor_years_takes_a_rule():
    for table, choices in CASES:
        if LABOR not in TABLES[table]["groups"]:
            rule = sg.YearsRule(whole(1, 50), whole(51, 100))
            refused(
                lambda t=table, c=choices, r=rule: sg.table_scheme(
                    REGISTER, t, c, r
                ),
                table,
            )
            choices, rule, plain = small(table)
            told = run(table, choices, rule, frames_of(plain)).provenance
            assert told["rule"] is None
            assert (told["table_id"], told["choices"]) == (table, choices)


# What is built before a table.


def test_a_built_holds_its_people_and_how_it_was_made():
    for table in (TABLE_19, FIGURE_3):
        for choices in choices_of(TABLES[table]["groups"]):
            rule = drawn_rule(choices, years=whole(20, 40))
            plain = scene(table, rule, 40)
            frames = frames_of(plain)
            for group in prepared(table):
                place = "people" if group == LABOR else "population"
                given = own(group, choices)
                built = build(group, frames, given, rule)
                given.clear()
                assert (built.group, built.key) == (group, PERSON)
                assert built.choices == own(group, choices)
                assert built.register_sha256 == REGISTER.sha256
                assert built.rule == (
                    sg.YearsRule(*rule) if group == LABOR else None
                )
                inputs = GROUPS[group]["inputs"]
                assert [*built.frame] == [*PERSON, *inputs]
                assert built.frame.index.equals(frames[place].index)
                ids = built.frame["person_id"].tolist()
                assert ids == plain[place]["person_id"]
                if group == LABOR:
                    wanted = years_of(plain, choices, rule)
                else:
                    ranks = fifths_of(plain, group, choices)
                    wanted = [r if r is None else (r,) for r in ranks]
                found = built.frame[inputs].itertuples(index=False, name=None)
                assert [None if pd.NA in r else r for r in found] == wanted


def test_a_key_may_not_have_the_name_of_what_is_built():
    choices, rule, plain = small(TABLE_19)
    for group in prepared(TABLE_19):
        place = "people" if group == LABOR else "population"
        for column in GROUPS[group]["inputs"]:
            ids = plain[place]["person_id"]
            version = changed(plain, place, column, shuffled(ids))
            refused(
                lambda g=group, v=version, c=column: build(
                    g, frames_of(v), own(g, choices), rule, (*PERSON, c)
                ),
                group,
            )


def test_labor_years_by_what_was_observed():
    """The window here is 100 years, so a share in percent is a count."""
    first = whole(0, 21)  # the last age is at most 120
    ages = range(first, first + 100)
    share = whole(2, 99)
    choices = labor_choices("OBSERVED_SHARE")
    column = choices["labor_force_year"].removeprefix("LFE_POSITIVE_").lower()
    born, seen = whole(1900, 1950), whole(1, 99)
    end = born + ages[-1]
    # Each person's birth, last year and count of observed years.
    stories = {
        "too few": (born, end, share - 1),
        "just enough": (born, end, share),
        "every year": (born, end, 100),
        "never observed": (born, end, 0),
        "stops before the last age": (born, end - 1, 100),
        "no birth year": (None, end, 100),
        "no last year": (born, None, 100),
        "goes on after it": (born, end + whole(1, 9), 100),
    }
    ids = neighbors(len(stories))
    births, ends, counts = zip(*stories.values(), strict=True)
    people = {"person_id": ids, "birth_year": births, "last_year": ends}
    rows, worked = [], {}
    for person, count in zip(ids, counts, strict=True):
        known = shuffled(ages)[:count]
        paid = [whole(0, 1) for _ in known]
        worked[person] = sum(paid)
        rows += [
            (person, born + age, p * float(RNG.random()))
            for age, p in zip(known, paid, strict=True)
        ]
        # A blank amount isn't an observed year. Nor is one out of range.
        rows += [(person, born + a, None) for a in set(ages) - {*known}][:seen]
        rows += [(person, born + first - 1, 1), (person, end + 1, 1)]
    columns = zip(*shuffled(rows), strict=True)
    names = ("person_id", "year", column)
    history = dict(zip(names, columns, strict=True))
    frames = {"people": frame(people), "history": frame(history)}
    for missing in open_options("missing_years"):
        choices["missing_years"] = missing
        by_share = missing == "OBSERVED_SHARE"
        rule = (first, ages[-1], share if by_share else None)
        built = build(LABOR, frames, dict(choices), rule).frame
        found = built[GROUPS[LABOR]["inputs"]].itertuples(index=False)
        for (story, (*_, n)), person, (low, high) in zip(
            stories.items(), ids, found, strict=True
        ):
            wanted = worked[person], worked[person] + 100 - n
            if by_share and n:
                wanted = (100 * worked[person] // n,) * 2
            blank = story in list(stories)[4:7]
            blank |= by_share and story in ("too few", "never observed")
            assert blank == (low is pd.NA) == (high is pd.NA), story
            assert blank or (low, high) == wanted, story


def test_a_person_has_one_record_a_year():
    """Two records are refused however the person or the year is written."""
    choices, rule, plain = small(TABLE_19)
    frames, history = frames_of(plain), plain["history"]
    people, needed = plain["people"]["person_id"], own(LABOR, choices)
    at = [i for i, p in enumerate(history["person_id"]) if p in people]
    away = [i for i, p in enumerate(history["person_id"]) if p not in people]
    for i in (some(at), some(away)):
        person, year = history["person_id"][i], history["year"][i]
        for again in (person, *(t(person) for t in WHOLE)):
            for same_year in (year, float(year), np.float32(year)):
                more = {c: [*v, v[i]] for c, v in history.items()}
                more["person_id"][-1], more["year"][-1] = again, same_year
                more["total_earnings"][-1] = some((None, whole(0, 9)))
                f = frames | {"history": frame(more)}
                refused(lambda f=f: build(LABOR, f, needed, rule), *PERSON)


def sampled(values, weights, cohorts=None):
    ids = neighbors(len(values))
    out = {"person_id": ids, SHARED_VALUE: values, WEIGHT: weights}
    if cohorts:
        out["birth_cohort"] = cohorts
    return out


def ranked(group, sample, choices):
    built = sg.build_fifths(
        REGISTER,
        group,
        frame(sample),
        key=PERSON,
        value=SHARED_VALUE,
        weight=WEIGHT,
        choices=own(group, choices),
    )
    ranks = built.frame[GROUPS[group]["inputs"][0]]
    return [None if r is pd.NA else r for r in ranks]


def test_fifths_are_cut_by_exact_weights():
    """Ties, blanks, people of no weight, and samples from one person up."""
    refusals = Counter()
    for turn in range(200):
        size = whole(1, 4) if turn % 2 else whole(5, 30)
        # A power of two keeps the halfway points exact.
        scale, unit = 2.0 ** whole(-20, 20), float(RNG.random())
        values = [whole(-4, 9) * scale for _ in range(size)]
        values = [None if RNG.random() < 0.1 else v for v in values]
        weights = [whole(0, 4) * unit for _ in range(size)]
        cohorts = [secret(), secret()]
        cohorts = [some(cohorts) for _ in range(size)]
        for choices in choices_of([FIGURE_SHARED]):
            sample = sampled(values, weights, cohorts)
            split = choices["fifth_population"] == "WITHIN_BIRTH_COHORT"
            among = cohorts if split else [None] * size
            mass = Counter()
            for v, w, c in zip(values, weights, among, strict=True):
                if v is not None:
                    mass[c] += w
            if all(mass.values()):
                wanted = ranks_of(values, weights, among)
                assert ranked(FIGURE_SHARED, sample, choices) == wanted
            else:
                refusals[split] += 1
                refused(
                    lambda s=sample, c=choices: ranked(FIGURE_SHARED, s, c),
                    FIGURE_SHARED,
                    WEIGHT,
                )
    assert refusals[True] and refusals[False]


@pytest.mark.parametrize("group", [OWN, SHARED, FIGURE_SHARED])
def test_equal_weights_make_five_equal_fifths(group):
    """Even where the weights don't add up exactly as floats."""
    for _ in range(20):
        each, weight = whole(1, 9), float(RNG.random())
        values = sorted({float(v) for v in RNG.random(5 * each)})
        order = shuffled(range(5 * each))
        sample = sampled([values[i] for i in order], [weight] * (5 * each))
        choices = {"fifth_population": "POOLED_REGISTERED_SAMPLE"}
        choices["shared_earnings_measure"] = some(
            open_options("shared_earnings_measure")
        )
        # Pooled, so that nobody's birth cohort is needed.
        ranks = ranked(group, sample, choices)
        assert ranks == [1 + i // each for i in order]
        sample[SHARED_VALUE] = [values[-1]] * (5 * each)
        assert set(ranked(group, sample, choices)) == {1}


def test_fifths_within_a_birth_cohort_need_the_cohort():
    choices, rule, plain = small(FIGURE_3)
    frames = frames_of(plain)
    frames["population"] = frames["population"].drop(columns="birth_cohort")
    refused(
        lambda: build(FIGURE_SHARED, frames, choices, rule), "birth_cohort"
    )
    choices["fifth_population"] = "POOLED_REGISTERED_SAMPLE"
    rows = answer(FIGURE_3, choices, rule, plain)
    same(run(FIGURE_3, choices, rule, frames), rows, keys_of(plain))


def test_a_ranking_is_carried_over_and_never_cut_again():
    choices, rule, plain = small(FIGURE_3)
    plain = scene(FIGURE_3, rule, size=60)
    ranks = fifths_of(plain, FIGURE_SHARED, choices)
    ids = plain["population"]["person_id"]
    for fifth in range(1, 6):
        among = [p for p, r in zip(ids, ranks, strict=True) if r == fifth]
        people = {"person_id": shuffled(among)}
        version = plain | {"people": people}
        rows = {FIGURE_SHARED: [f"fifth_{fifth}"] * len(among)}
        result = run(FIGURE_3, choices, rule, frames_of(version))
        same(result, rows, keys_of(version))


@pytest.mark.parametrize("table", [TABLE_19, TABLE_21, SEXES])
def test_a_code_is_counted_under_the_register_s_spelling(table):
    """Enumerations and other text of a kind of its own, in every cell."""
    choices, rule, _ = small(table)
    plain = scene(table, rule, size=60)  # over 3 x 9 pairs of codes
    rows = answer(table, choices, rule, plain)
    for column in ("sex", "marital_status", RACE):
        for i in range(5):  # the ways of writing one text in typed
            values = [
                v if v is None else [*typed(v, "code")][i]
                for v in plain["people"][column]
            ]
            frames = swapped(frames_of(plain), "people", column, cells(values))
            same(run(table, choices, rule, frames), rows, keys_of(plain))


def test_a_refusal_of_the_ranker_or_the_assigner_is_told_by_name_only(
    monkeypatch,
):
    choices, rule, plain = small(TABLE_19)
    frames = frames_of(plain)
    people = {"person_id": plain["people"]["person_id"], "age": [None] * 12}

    def fail(*_, **__):
        raise gb.GroupBreakdownError(f"{secret()} {whole(1, 99)}")

    monkeypatch.setattr(gb, "weighted_quintile_ranks", fail)
    monkeypatch.setattr(gb, "assign_groups", fail)
    refused(lambda: build(OWN, frames, {}, rule), OWN)
    refused(lambda: read(AGES, {"people": frame(people)}, {}, rule), AGES)
