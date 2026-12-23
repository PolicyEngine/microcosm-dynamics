"""The register's rows typed by hand, and tests on invented extracts."""

import json
from dataclasses import FrozenInstanceError
from hashlib import sha256
from itertools import chain, product
from tempfile import NamedTemporaryFile

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from populace_dynamics.group_breakdowns.compared_tables import (
    Column,
    RegisterError,
    Row,
    check_against_extract,
    load_register,
)

AGE = "details_matter_age"
SHARED = "details_matter_shared_earnings"
GENDER = "boomers_gender"
MARITAL = "boomers_marital"
CROSS = "boomers_gender_marital"
RACE = "boomers_race"
SCHOOL = "boomers_education"
LABOR = "boomers_labor_force"
OWN = "boomers_own_earnings"
FAMILY = "boomers_shared_earnings"
SEX = "minimum_benefit_sex"
SIX = "minimum_benefit_table_6_2025"
BOOMERS = {
    GENDER: "Gender",
    MARITAL: "Marital Status",
    CROSS: "Gender and Marital Status",
    RACE: "Race/Ethnicity",
    SCHOOL: "Education",
    LABOR: "Labor Force Experience",
    OWN: "Lifetime Earnings (Own)",
    FAMILY: "Lifetime Earnings (Shared)",
}
MISSING = ("unclassified", "separated", "unknown", "no_marriage_history")
RANKING = ("shared_earnings_measure", "fifth_population")
YEARS = ("labor_force_years_low", "labor_force_years_high")
HISTORY = ("labor_force_year", "missing_years")
GROUPS = {
    # Kind, inputs, unclassified codes, choices and quote lines.
    AGE: ("band", ("age",), (), (), (136,)),
    SHARED: ("fifth", ("shared_earnings_fifth",), (), RANKING, (178, 178)),
    GENDER: ("codes", ("sex",), (), (), ()),
    MARITAL: ("codes", ("marital_status",), MISSING, (), ()),
    CROSS: ("codes", ("sex", "marital_status"), MISSING, (), ()),
    RACE: ("codes", ("race_ethnicity_report4",), (), (), (80, 81)),
    SCHOOL: ("band", ("education_years",), (), ("education",), ()),
    LABOR: ("band", YEARS, ("history_incomplete",), HISTORY, ()),
    OWN: ("fifth", ("own_earnings_fifth",), (), (), (316, 75, 76)),
    FAMILY: ("fifth", ("shared_earnings_fifth",), (), (), (317,)),
    SEX: ("codes", ("sex",), ("unknown",), (), ()),
}


def code(key, label, value):
    return Row(key, label, codes=(value,))


def fifths(*labels):
    return tuple(Row(f"fifth_{i}", x, rank=i) for i, x in enumerate(labels, 1))


NTH = ("1st", "2nd", "3rd", "4th", "5th")
ROWS = {SHARED: fifths("Lowest", "Second", "Middle", "Fourth", "Highest")}
ROWS[OWN] = ROWS[FAMILY] = fifths(*(f"{n} Quintile" for n in NTH))
ROWS[AGE] = (
    Row("age_50_61", "50-61", lower=50, upper=61),
    Row("age_62_64", "62-64", lower=62, upper=64),
    Row("age_65_69", "65-69", lower=65, upper=69),
    Row("age_70_79", "70-79", lower=70, upper=79),
    Row("age_80_plus", "80+", lower=80),
)
ROWS[GENDER] = (
    code("female", "Female", "female"),
    code("male", "Male", "male"),
)
ROWS[MARITAL] = (
    code("married", "Married", "married"),
    code("widowed", "Widowed", "widowed"),
    code("divorced", "Divorced", "divorced"),
    code("never_married", "Never married", "never_married"),
)
ROWS[CROSS] = (
    code("female_married", "Female: Married", "female:married"),
    code("female_widowed", "Female: Widowed", "female:widowed"),
    code("female_divorced", "Female: Divorced", "female:divorced"),
    code(
        "female_never_married", "Female: Never married", "female:never_married"
    ),
    code("male_married", "Male: Married", "male:married"),
    code("male_widowed", "Male: Widowed", "male:widowed"),
    code("male_divorced", "Male: Divorced", "male:divorced"),
    code("male_never_married", "Male: Never married", "male:never_married"),
)
ROWS[RACE] = (
    code("white_non_hispanic", "White, non-hispanic", "White, non-hispanic"),
    code("black_non_hispanic", "Black, non-hispanic", "Black, non-hispanic"),
    code("hispanic", "Hispanic", "Hispanic"),
    code("other", "Other", "Other"),
)
ROWS[SCHOOL] = (
    Row("dropout", "High school dropout"),
    Row("high_school", "High school graduate"),
    Row("college", "College graduate"),
)
ROWS[LABOR] = (
    Row("years_under_20", "Less than 20 years", upper=19),
    Row("years_20_29", "20 to 29 years", lower=20, upper=29),
    Row("years_30_34", "30 to 34 years", lower=30, upper=34),
    Row("years_35_plus", "35 or more years", lower=35),
)
ROWS[SEX] = (code("men", "Men", "male"), code("women", "Women", "female"))
OPTIONS = {
    # Each option's bounds, or why it's refused.
    "education": {
        "SC_IN_HS": ((None, 11), (12, 15), (16, None)),
        "SC_IN_COLLEGE": ((None, 11), (12, 12), (13, None)),
        "DEGREE_REQUIRED": "The model has years of school, not degrees.",
    },
    "labor_force_year": {
        "LFE_POSITIVE_TOTAL_EARNINGS": None,
        "LFE_POSITIVE_COVERED_EARNINGS": None,
        "LFE_HOURS_OR_QUARTERS": "The model has no such data.",
    },
    "missing_years": {"BOUNDS": None, "OBSERVED_SHARE": None},
    "shared_earnings_measure": {
        "DM_BU_22_62_SHARED": None,
        "DM_OPENING_SHARED": None,
        "DM_SOURCE_UNRESOLVED": "The source doesn't state it.",
    },
    "fifth_population": {
        "POOLED_REGISTERED_SAMPLE": None,
        "WITHIN_BIRTH_COHORT": None,
    },
}
FIGURES = (
    Column("exercise_1", "Reduce COLA 1%", "reform"),
    Column("exercise_3", "Increase FRA to 68", "reform"),
)
MINIMUM = (
    Column("exercise_4", "Standard Wage-Indexed", "reform", 3),
    Column("exercise_4", "Standard Price-Indexed", "reform", 2),
    Column("exercise_4", "Generous Wage-Indexed", "reform", 5),
    Column("exercise_4", "Generous Price-Indexed", "reform", 4),
)
BASELINE = Column("exercise_2", "1936-45", "baseline")
REFORM = Column("exercise_2", "1936-45", "reform")
BORN = "born 1936-45, at 67"
TABLES = {
    # Period, total label, groups and columns.
    "details_matter_figure_2": ("2030", None, (AGE,), FIGURES),
    "details_matter_figure_3": ("2030", None, (SHARED,), FIGURES),
    "boomers_table_19": (BORN, "Total", tuple(BOOMERS), (BASELINE,)),
    "boomers_table_21": (BORN, "Total", tuple(BOOMERS), (REFORM,)),
    SIX: ("2025", "All", (SEX,), MINIMUM),
}
PIN = "af2e75eb792b682ee2113f35f6a5ce5d59b74d5fc037a0eef00d15ca4eadf546"


def test_register():
    r = load_register()
    assert r.sha256 == PIN
    assert (len(r.tables), len(r.groups), len(r.not_covered)) == (5, 11, 43)
    assert sum(len(g.rows) for g in r.groups.values()) == 47
    assert {k: g.rows for k, g in r.groups.items()} == ROWS
    for k, g in r.groups.items():
        lines = tuple(q.line for q in g.quotes)
        actual = g.kind, g.inputs, g.unclassified, g.choices, lines
        assert actual == GROUPS[k]
        assert g.heading == BOOMERS.get(k, "")
    for k, t in r.tables.items():
        assert (t.period, t.total_label, t.groups, t.columns) == TABLES[k]
    for k, c in r.choices.items():
        actual = {n: o.refused or o.bounds for n, o in c.options.items()}
        assert actual == OPTIONS[k]
    with pytest.raises(TypeError):
        r.choices["education"].options["extra"] = None
    with pytest.raises(FrozenInstanceError):
        r.groups[AGE].rows[0].lower = 0


def sample():
    pair = [dict(key="r", label="Red"), dict(key="b", label="Blue")]
    young = dict(pair[0], lower=50, upper=60)
    ages = [young, dict(pair[1], lower=61, upper=None)]
    codes = [dict(r, codes=[r["key"]]) for r in pair]
    ranks = [dict(key=k, label=k, rank=i) for i, k in enumerate("abcde", 1)]
    gap = dict(text="gap", line=None, origin="model")
    common = dict(source="s", quotes=[], gaps=[gap], unclassified=["u"])

    def group(kind, rows, heading="", choices=(), arg="x"):
        info = dict(common, kind=kind, rows=rows, heading=heading)
        return dict(info, inputs=[arg], choices=choices)

    groups = {
        "age": group("band", ages, "Ages", arg="age"),
        "cut": group("band", pair, "Colors", ["scale"]),
        "rank": group("fifth", ranks, "Rank"),
        "code": group("codes", codes),
    }
    groups["far"] = dict(groups["age"], source="t")
    groups["cut"]["quotes"] = [dict(text="note", line=7)]
    groups["cut"]["gaps"] = [dict(gap, line=7)]
    base = dict(source="s", caption="Pet  list", denominator="x", unit="pets")
    base.update(statistic="count", population="homes", period="2025", gaps=[])

    def table(line, total, *keys):
        col = dict(test="t", scenario="reform")
        cols = [dict(col, label=c) for c in ("Cat", "Dog")]
        if line == 3:
            cols[0]["option"], cols[1]["option"] = 3, 2
        info = dict(base, label_line=line, total_label=total)
        quote = dict(text=f"Pet  survey {line}", line=line + 3)
        return dict(info, columns=cols, groups=keys, quotes=[quote])

    tables = {
        "plain": table(1, None, "age"),
        "span": table(2, "Sum", "cut", "rank"),
        SIX: table(3, "All", "code"),
        "far": dict(table(1, None, "far"), source="t", caption="Far"),
    }
    source = dict(citation="test", extract="test", sha256="0" * 64)
    options = dict(
        A=dict(text="a", bounds=[[None, 8], [9, None]]),
        C=dict(text="c", refused="no"),
    )
    extra = dict(table="extra", status="withheld", reason="r", needs="n")
    return dict(
        schema_version="populace_dynamics.compared_table_groups.v1",
        sources=dict(s=source, t=source),
        tables=tables,
        groups=groups,
        choices=dict(scale=dict(question="Cut?", options=options)),
        not_covered=[extra, dict(extra, table="other")],
    )


def read(text):
    with NamedTemporaryFile() as f:
        f.write(text.encode())
        f.flush()
        return load_register(f.name)


@settings(deadline=None)
@given(st.integers(0, 119))
def test_bands(cut):
    data = sample()
    option = data["choices"]["scale"]["options"]["A"]
    option["bounds"] = [[None, cut], [cut + 1, None]]
    for reg in (read(json.dumps(data)), load_register()):
        for g in reg.groups.values():
            used = [reg.choices[c].options.values() for c in g.choices]
            bands = [o.bounds for o in chain(*used) if o.bounds]
            if g.kind == "band" and not bands:
                bands = [[(r.lower, r.upper) for r in g.rows]]
            for rows, x in product(bands, range(121)):
                hits = sum(
                    (a is None or a <= x) and (b is None or x <= b)
                    for a, b in rows
                )
                assert hits == (g.inputs != ("age",) or x >= 50)


TEXTS = [
    # Words of each line whose every character is changed in turn.
    "list Cat Ages Red",
    "list Cat Sum Colors Red Rank",
    "list Cat 2025 All Red",
    *["survey"] * 3,
    "count pets homes note",
]
EDITS = [
    (line, word, word[:i] + "!" + word[i + 1 :])
    for line, words in enumerate(TEXTS)
    for word in words.split()
    for i in range(len(word))
]
for shape, name in enumerate(["More", "More", "2025"]):
    block = json.dumps(dict(group=name, labels=[]))
    EDITS += [
        (shape, '"Red", "Blue"', '"Blue", "Red"'),
        (shape, '"Blue"', '"Blue", "Green"'),
        (shape, '"Cat", "Skip", "Dog"', '"Dog", "Skip", "Cat"'),
        (shape, "]}]}", f"]}}, {block}]}}"),
    ]
RANK = ']}, {"group": "Rank", "labels": ['
EDITS.append((1, f', "Blue"{RANK}', f'{RANK}"Blue", '))
EDITS.append((3, "Pet", "\nPet"))
GAP = '{"text": "gap", "line": null, "origin": "model"}'
RANKS = '"rank": %d}, {"key": "b", "label": "b", "rank": %d'


def extract():
    columns = ["Cat", "Skip", "Dog"]
    colors = ["Red", "Blue"]
    span = {"Sum": [], "Colors": colors, "Rank": list("abcde")}
    shapes = [
        (columns, {"Ages": colors}),
        ([dict(labels=columns)], span),
        (columns, {"2050": ["Other"], "2025": ["All", *colors]}),
    ]
    lines = []
    for cols, blocks in shapes:
        groups = [dict(group=k, labels=v) for k, v in blocks.items()]
        entry = dict(caption="Pet   list", columns=cols, groups=groups)
        lines.append(json.dumps(entry))
    lines += [f"Pet   survey {n}" for n in (1, 2, 3)]
    return [*lines, "count pets homes note"]


def check(lines, tail=b""):
    data = sample()
    content = "\n".join(lines).encode()
    data["sources"]["s"]["sha256"] = sha256(content).hexdigest()
    check_against_extract(read(json.dumps(data)), "s", content + tail)


@settings(deadline=None, max_examples=200)
@given(st.sampled_from(EDITS))
def test_extract(edit):
    line, old, new = edit
    lines = extract()
    check(lines)
    with pytest.raises(RegisterError, match="hash"):
        check(lines, b"!")
    assert old in lines[line]
    lines[line] = lines[line].replace(old, new, 1)
    with pytest.raises(RegisterError):
        check(lines)


@pytest.mark.parametrize("section", ["sources", "groups", "choices"])
def test_unused(section):
    data = sample()
    data[section]["unused_copy"] = next(iter(data[section].values()))
    with pytest.raises(RegisterError, match="unused_copy"):
        read(json.dumps(data))


@pytest.mark.parametrize(
    "old,new,error",
    [
        ('"test": "t"', '"extra": 0, "test": "t"', "unknown"),
        ('"test": "t", ', "", "missing"),
        ('"test": "t"', '"test": "t", "test": "t"', "repeated"),
        ('"source": "s"', '"source": "x"', "bad source"),
        ('["age"]', '["missing"]', "unknown group"),
        ('["scale"]', '["bad"]', "unknown choice"),
        ('"key": "r"', '"key": "b"', "repeated row key"),
        ('"label": "Red"', '"label": "Blue"', "repeated label"),
        ('"plain":', '"1plain":', "bad key"),
        ('"age":', '"Age":', "bad key"),
        ('"scale":', '"sc-ale":', "bad key"),
        ('"key": "r"', '"key": "_r"', "bad key"),
        ('"codes": ["b"]', '"codes": ["r"]', "repeated code"),
        ('"codes": ["b"]', '"codes": ["u"]', "repeated code"),
        ('"lower": 61', '"lower": 60', "overlap"),
        ('"upper": 60', '"upper": null', "overlap"),
        ('"lower": 50', '"lower": 70', "reversed"),
        (', "upper": null', "", "wrong row rule"),
        (RANKS % (1, 2), RANKS % (2, 1), "fifths"),
        ('"rank": 1', '"rank": true', "expected int"),
        ("[9, null]", "[10, null]", "gap"),
        (", [9, null]", "", "number of bounds"),
        ('"band"', '"bands"', "kind"),
        ('"reform"', '"new"', "scenario"),
        ('"model"', '"unknown"', "origin"),
        ('"model"', '"source"', "line"),
        ('"withheld"', '"new"', "status"),
        ('"option": 2', '"option": 3', "repeated option"),
        (', "option": 2', "", "bad option"),
        ('{"text": "Pet  survey 1", "line": 4}', "", "plain: no quote"),
        (GAP, "", "age: no quote"),
        ('"label": "Red"', '"label": " "', "blank"),
        ('"refused": "no"', '"refused": ""', "blank"),
        ('"inputs": ["age"]', '"inputs": []', "empty inputs"),
        ('"codes": ["b"]', '"codes": []', "empty codes"),
        (', "C": {"text": "c", "refused": "no"}', "", "too few"),
        ('"bounds": [[null, 8], [9, null]]', '"refused": "why"', "no usable"),
        ('"table": "other"', '"table": "extra"', "repeated table"),
        ('["u"]', '["u", "u"]', "repeated code"),
        ('"label": "Dog"', '"label": "Cat"', "repeated column"),
        ('["scale"]', '["scale", "scale"]', "repeated choice"),
        ('["age"]', '["age", "age"]', "repeated group"),
    ],
)
def test_invalid(old, new, error):
    text = json.dumps(sample())
    assert old in text
    with pytest.raises(RegisterError, match=error):
        read(text.replace(old, new, 1))
