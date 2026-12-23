"""Show that each fault in faults.json changes an answer or an error.

    python faults/show.py [TOP] [--full]

TOP holds src/ and data/ (default: the current folder). Every input here is
invented. For each fault, one small input goes to the right module and to the
broken one. The printed word says what the fault changes:

accepts   the right module refuses, and the broken one gives an answer
refuses   the right module gives an answer, and the broken one refuses
answers   both give an answer, and the answers differ
crashes   the right module refuses by its own error, the broken one by another
chains    the same refusal, with the engine's error attached
words     the same kind of refusal with other words

The exit code is 0 only if every fault shows, and the register still loads.
"""

import json
import sys
import types
from dataclasses import replace
from datetime import date
from enum import Enum
from hashlib import sha256
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

ARGS = [a for a in sys.argv[1:] if a != "--full"]
TOP = Path(ARGS[0] if ARGS else ".").resolve()
sys.path.insert(0, str(TOP / "src"))
FAULTS = json.loads(Path(__file__).with_name("faults.json").read_text())
TABLES = "src/populace_dynamics/group_breakdowns/compared_tables.py"
GROUPS = "src/populace_dynamics/group_breakdowns/source_groups.py"
LABOR = "boomers_labor_force"
OWN = "boomers_own_earnings"
SHARED = "details_matter_shared_earnings"
FIGURE_2, FIGURE_3 = "details_matter_figure_2", "details_matter_figure_3"
TABLE_6, TABLE_19 = "minimum_benefit_table_6_2025", "boomers_table_19"
TOTAL_PAY, BOUNDS = "LFE_POSITIVE_TOTAL_EARNINGS", "BOUNDS"
YEARS = {"labor_force_year": TOTAL_PAY, "missing_years": BOUNDS}
SHARE = {**YEARS, "missing_years": "OBSERVED_SHARE"}
SCHOOL = {"education": "SC_IN_HS"}
POOLED = {
    "shared_earnings_measure": "DM_BU_22_62_SHARED",
    "fifth_population": "POOLED_REGISTERED_SAMPLE",
}
COHORTS = {**POOLED, "fifth_population": "WITHIN_BIRTH_COHORT"}
NAN = np.nan


def module(name, file, change=lambda text: text):
    made = types.ModuleType(name)
    made.__file__ = str(TOP / file)
    sys.modules[name] = made
    exec(compile(change((TOP / file).read_text()), file, "exec"), vars(made))
    return made


RIGHT = {f: module(f"right_{i}", f) for i, f in enumerate((TABLES, GROUPS))}
REG = RIGHT[TABLES].load_register()
REGISTER = RIGHT[TABLES].REGISTER_FILE.read_text()


# ---- Inputs for source_groups.py
class Word(str):
    pass


class Half(float):
    pass


class Loud(str):
    def strip(self, *chars):
        raise ValueError(f"stripped {str(self)}")


class Odd:
    def __ne__(self, other):
        raise ValueError("compared 51234")

    __hash__ = None


class Sex(str, Enum):
    MALE = "male"
    UNKNOWN = "unknown"


def cells(*values):
    return pd.Series(list(values), dtype=object)


def frame(**columns):
    return pd.DataFrame(columns)


def split(table):
    """The rows' categories and the reasons, for each group."""
    long, out = table.assignment.long, {}
    for part in table.assignment.dimension_summaries:
        if part["kind"] != "total":
            rows = long.loc[long["dimension"] == part["key"], "category"]
            out[part["key"]] = rows.tolist(), part["unclassified_reasons"]
    return out


def people(count=2, **columns):
    return frame(**{"person_id": range(1, count + 1), **columns})


def ages(m, age, **more):
    who = people(len(age), age=age, **more.pop("columns", {}))
    who = more.pop("change", lambda x: x)(who)
    options = {"key": ["person_id"], "choices": {}, **more}
    return m.assign_table(REG, FIGURE_2, who, **options)


def aged(m, *age, **more):
    return split(ages(m, cells(*age), **more))


def persons(m, ids):
    return split(ages(m, [66, 70], columns={"person_id": ids}))


def sexes(m, *sex):
    who = people(len(sex), sex=cells(*sex))
    table = m.assign_table(REG, TABLE_6, who, key=["person_id"], choices={})
    return split(table)


def rows(built):
    return [
        tuple(None if pd.isna(x) else x for x in row)
        for row in built.frame.itertuples(index=False, name=None)
    ]


def fifths(m, value, group=OWN, choices=None, key=("person_id",),
           change=lambda who: who, **columns):
    columns = {"weight": [1.0] * len(value), **columns}
    return m.build_fifths(
        REG, group, change(people(len(value), value=value, **columns)),
        key=key, value="value", weight="weight", choices=choices or {},
    )


WORKERS = {"birth_year": [1940, 1940], "last_year": [2002, 2002]}
HISTORY = {
    "person_id": [1, 1, 1, 2],
    "year": [2000, 2001, 2002, 2001],
    "total_earnings": [5.0, 5.0, 0.0, 5.0],
}


def labor(m, history=None, rule=(60, 62), choices=YEARS, key=("person_id",),
          index=None, extra=None, **columns):
    who = people(**{**WORKERS, **columns})
    who.index = index or who.index
    past = pd.DataFrame({**HISTORY, **(history or {})})
    if extra is not None:
        past = pd.concat([past, extra], axis=1)
    return m.build_labor_force_years(
        REG, LABOR, who, past, key=key, choices=choices,
        rule=m.YearsRule(*rule),
    )


def one_year(m, year=2000, pay=5.0, **more):
    past = {"person_id": [1], "year": [year], "total_earnings": [pay]}
    return rows(labor(m, past, **more))


def no_history(year):
    return {
        "person_id": pd.Series([], dtype="int64"),
        "year": pd.Series([], dtype=year),
        "total_earnings": pd.Series([], dtype="float64"),
    }


def table_19(m, years=None, rule=(22, 62), school=SCHOOL, labor_choices=YEARS,
             **columns):
    """Two people. YEARS are their fewest and most possible years."""
    who = people(
        **{
            "sex": ["female", "male"],
            "marital_status": ["married", "widowed"],
            "race_ethnicity_report4": ["Hispanic", "Other"],
            "education_years": [12, 16],
            **columns,
        }
    )
    low, high = zip(*(years or [(10, 12), (35, 40)]), strict=True)
    known = people(labor_force_years_low=low, labor_force_years_high=high)
    built = [
        m.Built(LABOR, ("person_id",), known, labor_choices,
                m.YearsRule(*rule), REG.sha256),
        fifths(m, [1.0, 2.0]),
        fifths(m, [1.0, 2.0], group="boomers_shared_earnings"),
    ]
    return m.assign_table(
        REG, TABLE_19, who, key=["person_id"], built=built,
        choices={**school, **labor_choices},
    )


def scheme_19(m, school="SC_IN_HS", labor_choices=YEARS, rule=(22, 62)):
    choices = {"education": school, **labor_choices}
    return m.table_scheme(REG, TABLE_19, choices, m.YearsRule(*rule))


def bands(scheme, name):
    return [
        (c.key, c.lower, c.upper) for c in scheme.dimension(name).categories
    ]


def figure_3(m, built, ids=(1, 2, 3, 4, 5), **more):
    who = people(len(ids), **{"person_id": list(ids), **more})
    table = m.assign_table(
        REG, FIGURE_3, who, key=["person_id"], choices=POOLED, built=built
    )
    return split(table)


def five(m, choices=POOLED, value=(1.0, 2.0, 3.0, 4.0, 5.0)):
    cohort = [1930, 1930, 1940, 1940, 1940]
    return fifths(m, list(value), SHARED, choices, birth_cohort=cohort)


def engine_fails(name, call):
    """The engine refuses, with a value in its message."""
    from populace_dynamics.estimates import group_breakdown as gb

    error = gb.GroupBreakdownError("row 0 has 51234.5")
    with mock.patch.object(gb, name, side_effect=error):
        return call()


def twice(name, values, last):
    """Add a column whose name then stands twice."""

    def change(who):
        more = pd.DataFrame({name: values, "other": last})
        more.columns = [name, name]
        rest = who.drop(columns=name, errors="ignore")
        return pd.concat([rest, more], axis=1)

    return change


def named(names):
    def change(who):
        who.columns = names
        return who

    return change


def reindexed(who):
    who.index = [10, 11]
    return who


def working(m, **more):
    table = ages(m, [66, 81], **more)
    return table.assignment.columns, table.assignment.key_digest, split(table)


SIXTH = [1, 2, 3, 4, 6]
LEVELS = pd.Categorical(np.arange(200.0))
TWO_LEVELS = pd.MultiIndex.from_tuples([("person_id", ""), ("age", "")])
NAN_TEXT = pd.StringDtype(storage="python", na_value=NAN)
NA_TEXT = pd.StringDtype(storage="python", na_value=pd.NA)
NOTES = pd.DataFrame([["a", "b"]] * 5, columns=["note", "note"])
PROBES = {
    "id-through-float": lambda m: persons(m, [2**60 + 1, 2**60 + 2]),
    "id-signed-wrap": lambda m: rows(
        labor(
            m,
            {"person_id": [-1, -1, -1, 1]},
            person_id=np.array([2**64 - 1, 1], dtype="uint64"),
        )
    ),
    "id-float-column": lambda m: persons(m, [1.0, 2.0]),
    "id-nullable-blank": lambda m: persons(m, pd.array([1, None], "Int64")),
    "id-bool-cell": lambda m: persons(m, cells(True, 2)),
    "id-float-cell": lambda m: persons(m, cells(1.0, 2)),
    "id-mixed-column": lambda m: persons(m, cells(1, "2")),
    "id-too-large": lambda m: persons(m, cells(2**64, 1)),
    "id-large-refused": lambda m: persons(m, cells(2**63, 1)),
    "id-negative-refused": lambda m: persons(m, cells(-5, 1)),
    "id-text-subclass": lambda m: persons(m, cells("a", Word("b"))),
    "id-blank-text": lambda m: persons(m, cells("a", "  ")),
    "id-category-refused": lambda m: persons(m, pd.Categorical([1, 2])),
    "cell-no-unsigned": lambda m: aged(m, np.uint8(66), 70),
    "cell-no-float16": lambda m: aged(m, np.float16(66), 70),
    "cell-bool": lambda m: aged(m, np.True_, 70),
    "cell-timedelta": lambda m: aged(m, np.timedelta64(66, "ns"), 70),
    "cell-float-subclass": lambda m: aged(m, Half(66), 70),
    "cell-python-bool": lambda m: aged(m, True, 70),
    "cell-any-missing": lambda m: aged(m, pd.NaT, 70),
    "cell-compared-first": lambda m: aged(m, Odd(), 70),
    "cell-range-first": lambda m: aged(m, date(2020, 1, 1), 70),
    "cell-strip-first": lambda m: persons(m, cells("a", 5)),
    "cell-text-subclass-strip": lambda m: aged(m, Loud("51234"), 70),
    "cell-no-numpy-text": lambda m: aged(m, np.str_(""), 70),
    "cell-huge-int": lambda m: aged(m, 10**400, 70),
    "cell-negative-amount": lambda m: rows(fifths(m, cells(-5, 1, 2, 3, 4))),
    "blank-spaces-refused": lambda m: aged(m, "   ", 70),
    "blank-tab-refused": lambda m: aged(m, "\t", 70),
    "blank-number-refused": lambda m: split(ages(m, [NAN, 70.0])),
    "number-infinite-column": lambda m: one_year(m, pay=float("inf")),
    "number-infinite-cell": lambda m: aged(m, float("inf"), 70),
    "number-maximum-excluded": lambda m: split(ages(m, [120, 70])),
    "number-minimum-excluded": lambda m: split(ages(m, [0, 70])),
    "number-negative-whole": lambda m: split(ages(m, [-1, 70])),
    "number-some-whole": lambda m: rows(labor(m, birth_year=[1939.5, 1940])),
    "store-no-int8": lambda m: split(ages(m, pd.array([66, 70], "Int8"))),
    "store-no-float32": lambda m: split(
        ages(m, pd.array([66.0, None], "Float32"))
    ),
    "store-nullable-bool": lambda m: split(
        ages(m, pd.array([True, False], "boolean"))
    ),
    "store-numpy-bool": lambda m: split(ages(m, [True, False])),
    "store-timedelta": lambda m: split(
        ages(m, np.array([66, 70], dtype="timedelta64[ns]"))
    ),
    "store-sparse": lambda m: split(
        ages(m, pd.arrays.SparseArray([66.0, 70.0]))
    ),
    "store-empty-dates": lambda m: rows(
        labor(m, no_history("datetime64[ns]"))
    ),
    "store-empty-period": lambda m: rows(labor(m, no_history("period[M]"))),
    "store-text-variant": lambda m: split(
        m.assign_table(
            REG, TABLE_6, people(sex=pd.array(["male", "female"], NAN_TEXT)),
            key=["person_id"], choices={},
        )
    ),
    "store-text-na": lambda m: split(
        m.assign_table(
            REG, TABLE_6, people(sex=pd.array(["male", None], NA_TEXT)),
            key=["person_id"], choices={},
        )
    ),
    "store-two-levels": lambda m: split(
        ages(m, [66, 70], change=named(TWO_LEVELS))
    ),
    "store-first-of-two": lambda m: split(
        ages(m, [66, 70], change=twice("age", [66, 70], [70, 66]))
    ),
    "store-twice-crash": lambda m: split(
        ages(m, [66, 70], change=twice("age", [66, 70], [70, 66]))
    ),
    "unused-twice-copied": lambda m: split(
        ages(m, [66, 70], change=twice("note", ["a", "b"], ["c", "d"]))
    ),
    "unused-twice-keys": lambda m: split(
        ages(m, [66, 70], change=twice("note", ["a", "b"], ["c", "d"]))
    ),
    "unused-twice-column": lambda m: rows(labor(m, extra=NOTES[:4])),
    "category-last-level": lambda m: split(
        ages(m, pd.Categorical([66, None, 81]))
    ),
    "category-first-level": lambda m: split(ages(m, pd.Categorical([66, 81]))),
    "category-levels-judged": lambda m: split(
        ages(m, pd.Categorical([66, 81], categories=[66, 81, "unknown"]))
    ),
    "category-codes-int8": lambda m: rows(fifths(m, LEVELS))[125:],
    "category-many-refused": lambda m: rows(fifths(m, LEVELS))[125:],
    "category-many-blank": lambda m: rows(fifths(m, LEVELS))[125:],
    "value-in-number": lambda m: aged(m, 5.5e20, 70),
    "value-in-identifier": lambda m: persons(m, cells("a", 51234)),
    "value-in-code": lambda m: sexes(m, "male", "51234"),
    "value-in-missing-person": lambda m: figure_3(m, [five(m)], [1, 51234]),
    "engine-error-chained": lambda m: engine_fails(
        "assign_groups", lambda: ages(m, [66])
    ),
    "engine-error-cause": lambda m: engine_fails(
        "assign_groups", lambda: ages(m, [66])
    ),
    "engine-error-quoted": lambda m: engine_fails(
        "assign_groups", lambda: ages(m, [66])
    ),
    "engine-error-ranker": lambda m: engine_fails(
        "weighted_quintile_ranks", lambda: five(m)
    ),
    "engine-error-assign": lambda m: engine_fails(
        "assign_groups", lambda: ages(m, [66])
    ),
    "engine-error-unnamed": lambda m: engine_fails(
        "assign_groups", lambda: ages(m, [66])
    ),
    "code-enum-text": lambda m: sexes(m, Sex.MALE, "female"),
    "code-enum-kept": lambda m: sexes(m, Sex.UNKNOWN, "female"),
    "code-type-unchecked": lambda m: sexes(m, 1, "female"),
    "code-unknown-blank": lambda m: split(
        table_19(m, sex=["unknown", "male"])
    ),
    "code-unclassified-refused": lambda m: sexes(m, "unknown", "female"),
    "code-blank-refused": lambda m: sexes(m, None, "female"),
    "code-stripped": lambda m: split(
        table_19(m, race_ethnicity_report4=["Other ", "Hispanic"])
    ),
    "cross-separator": lambda m: split(table_19(m)),
    "cross-own-name-lost": lambda m: split(
        table_19(m, marital_status=["separated", "married"])
    ),
    "cross-separated-refused": lambda m: split(
        table_19(m, marital_status=["separated", "married"])
    ),
    "cross-blank-refused": lambda m: split(
        table_19(m, marital_status=[None, "married"])
    ),
    "key-column-overwritten": lambda m: working(
        m, change=named(["details_matter_age", "age"]),
        key=["details_matter_age"],
    ),
    "working-name-key-only": lambda m: working(
        m, columns={"details_matter_age": [7, 8]}
    ),
    "working-name-one-try": lambda m: working(
        m,
        columns={"details_matter_age": [7, 8], "details_matter_age_": [7, 8]},
    ),
    "working-name-refused": lambda m: working(
        m, columns={"details_matter_age": [7, 8]}
    ),
    "rows-sorted": lambda m: working(m, columns={"person_id": [2, 1]}),
    "codes-by-index": lambda m: working(m, change=reindexed),
    "rule-needed": lambda m: m.table_scheme(
        REG, TABLE_19, {**SCHOOL, **YEARS}
    ).scheme_id,
    "rule-age-zero": lambda m: rows(labor(m, rule=(0, 62))),
    "rule-age-over": lambda m: rows(
        labor(m, rule=(60, 121), last_year=[2061, 2061])
    ),
    "rule-age-reversed": lambda m: rows(labor(m, rule=(62, 60))),
    "rule-one-year": lambda m: rows(labor(m, rule=(61, 61))),
    "rule-fraction": lambda m: rows(labor(m, rule=(60, 62.5))),
    "rule-numpy-refused": lambda m: rows(
        labor(m, rule=(np.int64(60), np.int64(62)))
    ),
    "rule-bool": lambda m: rows(labor(m, rule=(60, 62, True), choices=SHARE)),
    "rule-share-zero": lambda m: one_year(m, rule=(60, 62, 0), choices=SHARE),
    "rule-share-full": lambda m: rows(
        labor(m, rule=(60, 62, 100), choices=SHARE)
    ),
    "rule-share-ignored": lambda m: rows(labor(m, rule=(60, 62, 50))),
    "provenance-raw-rule": lambda m: json.dumps(
        table_19(m, rule=(np.int64(22), np.int64(62))).provenance["rule"]
    ),
    "scheme-raw-rule": lambda m: scheme_19(m, rule=(22, 62.0)).scheme_id,
    "kinds-unchecked": lambda m: rows(
        labor(m, {"person_id": ["1", "1", "1", "2"]})
    ),
    "kinds-key-only": lambda m: rows(
        labor(
            m, {"person_id": ["1", "1", "1", "2"]},
            key=["household"], household=[10, 11],
        )
    ),
    "kinds-key-compared": lambda m: rows(
        labor(m, key=["household"], household=["a", "b"])
    ),
    "kinds-empty-history": lambda m: rows(labor(m, no_history("int64"))),
    "kinds-by-dtype": lambda m: rows(
        labor(m, {"person_id": np.array([1, 1, 1, 2], dtype="int32")})
    ),
    "kinds-join-unnamed": lambda m: figure_3(m, [five(m)], ["1", "2"]),
    "key-no-rows": lambda m: rows(fifths(m, [])),
    "key-named-twice": lambda m: rows(
        fifths(m, [1.0, 2.0], key=["person_id", "person_id"])
    ),
    "key-name-not-text": lambda m: rows(
        fifths(m, [1.0, 2.0], key=[5], change=named([5, "value", "weight"]))
    ),
    "key-bare-text": lambda m: rows(fifths(m, [1.0, 2.0], key="k", k=[7, 8])),
    "key-repeated-person": lambda m: rows(
        fifths(m, [1.0, 2.0], person_id=[1, 1])
    ),
    "key-first-column": lambda m: rows(
        fifths(m, [1.0, 2.0], key=["draw", "person_id"], draw=[1, 1])
    ),
    "key-includes-fifth": lambda m: rows(
        fifths(
            m, [1.0, 2.0], key=["own_earnings_fifth"],
            own_earnings_fifth=[7, 8],
        )
    ),
    "key-includes-years": lambda m: rows(
        labor(m, key=["labor_force_years_low"], labor_force_years_low=[7, 8])
    ),
    "labor-width": lambda m: rows(labor(m)),
    "labor-wrong-group": lambda m: rows(
        m.build_labor_force_years(
            REG, OWN, people(**WORKERS), pd.DataFrame(HISTORY),
            key=["person_id"], choices={}, rule=m.YearsRule(60, 62),
        )
    ),
    "labor-first-key": lambda m: rows(
        labor(m, key=["draw", "person_id"], draw=[2, 2])
    ),
    "labor-year-blank": lambda m: one_year(m, NAN),
    "labor-year-fraction": lambda m: one_year(m, 2000.5),
    "labor-birth-fraction": lambda m: rows(
        labor(m, birth_year=[1939.5, 1940])
    ),
    "labor-always-total": lambda m: rows(
        labor(
            m, {"covered_earnings": [0.0, 5.0, 0.0, 0.0]},
            choices={
                **YEARS, "labor_force_year": "LFE_POSITIVE_COVERED_EARNINGS"
            },
        )
    ),
    "labor-negative-pay": lambda m: one_year(m, pay=-5.0),
    "labor-other-unchecked": lambda m: rows(
        labor(m, {"covered_earnings": ["x", "x", "x", "x"]})
    ),
    "labor-zero-worked": lambda m: one_year(m, pay=0.0),
    "labor-blank-idle": lambda m: one_year(m, pay=NAN),
    "labor-unknown-summed": lambda m: one_year(m, pay=NAN),
    "labor-repeat-passes": lambda m: rows(
        labor(m, {"year": [2000, 2001, 2001, 2001]})
    ),
    "labor-repeat-raw": lambda m: rows(
        labor(m, {"year": cells(2000, 2000.0, 2001, 2001)})
    ),
    "labor-last-year-out": lambda m: rows(labor(m)),
    "labor-window-unfinished": lambda m: rows(
        labor(m, last_year=[2001, 2002])
    ),
    "labor-end-blank": lambda m: rows(labor(m, last_year=[NAN, 2002])),
    "labor-birth-blank": lambda m: rows(labor(m, birth_year=[NAN, 1940])),
    "labor-first-age-out": lambda m: one_year(m, 2000),
    "labor-last-age-out": lambda m: one_year(m, 2002),
    "labor-upper-full": lambda m: rows(labor(m)),
    "labor-share-strict": lambda m: one_year(
        m, rule=(61, 62, 50), year=2001, choices=SHARE
    ),
    "labor-share-raw": lambda m: one_year(
        m, rule=(61, 62, 50), year=2001, choices=SHARE
    ),
    "labor-share-rounded": lambda m: rows(
        labor(
            m, {"total_earnings": [5.0, 0.0, NAN, 5.0]},
            rule=(60, 62, 50), choices=SHARE,
        )
    ),
    "labor-by-index": lambda m: rows(labor(m, index=[1, 0])),
    "labor-band-width": lambda m: split(table_19(m, [(41, 41), (5, 5)])),
    "labor-bounds-unchecked": lambda m: split(
        table_19(m, [(30, 20), (5, 5)])
    ),
    "labor-band-lowest": lambda m: split(table_19(m, [(10, 25), (5, 5)])),
    "labor-band-highest": lambda m: split(table_19(m, [(10, 36), (5, 5)])),
    "labor-band-edge-low": lambda m: split(table_19(m, [(20, 20), (5, 5)])),
    "labor-band-edge-high": lambda m: split(table_19(m, [(19, 19), (5, 5)])),
    "labor-straddle-blank": lambda m: split(table_19(m, [(10, 25), (5, 5)])),
    "fifth-wrong-kind": lambda m: rows(
        fifths(m, [1.0, 2.0], "details_matter_age")
    ),
    "fifth-weight-blank": lambda m: rows(
        fifths(m, [1.0, 2.0, 3.0], weight=[1.0, NAN, 1.0])
    ),
    "fifth-always-pooled": lambda m: rows(five(m, COHORTS)),
    "fifth-zero-unranked": lambda m: rows(
        fifths(m, [0.0, 1.0, 2.0, 3.0, 4.0])
    ),
    "fifth-weightless-unranked": lambda m: rows(
        fifths(m, [1.0, 2.0, 3.0], weight=[0.0, 1.0, 1.0])
    ),
    "fifth-weightless-refused": lambda m: rows(
        fifths(m, [1.0, 2.0, 3.0], weight=[0.0, 1.0, 1.0])
    ),
    "fifth-weights-scaled": lambda m: rows(
        fifths(m, [1.0, 2.0, 3.0, 4.0, 5.0], weight=[4.0, 3.0, 4.0, 1.0, 3.0])
    ),
    "fifth-values-float32": lambda m: rows(
        fifths(m, [2.0**40 + i for i in range(5)])
    ),
    "fifth-reversed": lambda m: rows(five(m)),
    "fifth-by-index": lambda m: rows(
        m.build_fifths(
            REG, OWN,
            people(value=[1.0, 2.0], weight=[1.0, 1.0]).set_axis([1, 0]),
            key=["person_id"], value="value", weight="weight", choices={},
        )
    ),
    "scheme-first-option": lambda m: bands(
        scheme_19(m, "SC_IN_COLLEGE"), "boomers_education"
    ),
    "scheme-refused-option": lambda m: rows(
        five(
            m, {**POOLED, "shared_earnings_measure": "DM_SOURCE_UNRESOLVED"}
        )
    ),
    "scheme-extra-choice": lambda m: split(ages(m, [66], choices=SCHOOL)),
    "scheme-unknown-option": lambda m: scheme_19(m, "SC_IN_HIGH").scheme_id,
    "scheme-band-gap": lambda m: split(ages(m, [61, 70])),
    "scheme-key-as-code": lambda m: sexes(m, "male", "female"),
    "scheme-key-as-label": lambda m: scheme_19(m).dimensions[1].labels,
    "scheme-rows-sorted": lambda m: bands(scheme_19(m), "boomers_education"),
    "scheme-notes-as-quotes": lambda m: scheme_19(m).dimensions[1].definition,
    "scheme-option-unsaid": lambda m: scheme_19(m)
    .dimension("boomers_education")
    .notes,
    "scheme-id-no-choice": lambda m: (
        scheme_19(m).scheme_id == scheme_19(m, "SC_IN_COLLEGE").scheme_id
    ),
    "scheme-id-no-share": lambda m: (
        scheme_19(m, labor_choices=SHARE, rule=(22, 62, 50)).scheme_id
        == scheme_19(m, labor_choices=SHARE, rule=(22, 62, 90)).scheme_id
    ),
    "scheme-rule-ignored": lambda m: m.table_scheme(
        REG, FIGURE_2, {}, m.YearsRule(22, 62)
    ).scheme_id,
    "scheme-total-claimed": lambda m: m.table_scheme(REG, FIGURE_2, {})
    .dimensions[0]
    .label,
    "scheme-population": lambda m: scheme_19(m).population,
    "scheme-unknown-table": lambda m: m.table_scheme(REG, "figure_9", {}),
    "join-other-register": lambda m: figure_3(
        m, [replace(five(m), register_sha256="0" * 64)]
    ),
    "join-other-choice": lambda m: figure_3(m, [five(m, COHORTS)]),
    "join-fifth-with-rule": lambda m: figure_3(
        m, [replace(five(m), rule=m.YearsRule(22, 62))]
    ),
    "join-needs-labor": lambda m: m.assign_table(
        REG, TABLE_19, people(), key=["person_id"],
        choices={**SCHOOL, **YEARS},
    ).scheme.scheme_id,
    "join-supplied-twice": lambda m: figure_3(
        m, [five(m)], shared_earnings_fifth=[1, 1, 1, 1, 1]
    ),
    "join-some-missing": lambda m: figure_3(m, [five(m)], [1, 6]),
    "join-by-position": lambda m: figure_3(m, [five(m)], [5, 4, 3, 2, 1]),
    "join-rank-range": lambda m: figure_3(
        m, [replace(five(m), frame=people(5, shared_earnings_fifth=SIXTH))]
    ),
    "join-built-twice": lambda m: figure_3(
        m, [five(m), five(m, value=(5.0, 4.0, 3.0, 2.0, 1.0))]
    ),
    "join-unneeded-built": lambda m: split(ages(m, [66], built=[five(m)])),
    "join-unknown-table": lambda m: m.assign_table(
        REG, "figure_9", people(), key=["person_id"], choices={}
    ),
    "join-needs-built": lambda m: figure_3(m, []),
    "limit-school-low": lambda m: split(table_19(m, education_years=[17, 9])),
    "limit-school-high": lambda m: split(table_19(m, education_years=[18, 9])),
    "limit-age-low": lambda m: split(ages(m, [120, 70])),
    "limit-age-high": lambda m: split(ages(m, [121, 70])),
}


# ---- Inputs for compared_tables.py
def load(m, content):
    if isinstance(content, str):
        content = content.encode()
    with mock.patch.object(Path, "read_bytes", lambda self: content):
        return m.load_register("invented.json")


def edited(change):
    """Load the register after CHANGE to its tables, groups and choices."""

    def probe(m):
        raw = json.loads(REGISTER)
        change(raw, raw["tables"], raw["groups"], raw["choices"])
        load(m, json.dumps(raw))
        return "loads"

    return probe


def put(part, *steps):
    """Set the last step's value in one PART: put('groups', 'a', 'b', 1)."""

    def change(raw, *parts):
        *way, last, value = steps
        here = raw[part] if part else raw
        for step in way:
            here = here[step]
        here[last] = value

    return edited(change)


def extract(source, change=lambda lines, raw: None, after=lambda b: b):
    """Check an invented extract of SOURCE that CHANGE has altered."""

    def probe(m):
        raw = json.loads(REGISTER)
        lines = [""] * 500
        for part in ("tables", "groups"):
            for item in raw[part].values():
                if item["source"] == source:
                    for quote in item["quotes"]:
                        lines[quote["line"] - 1] += " " + quote["text"]
        for table in raw["tables"].values():
            if table["source"] == source:
                lines[table["label_line"] - 1] = json.dumps(
                    printed(raw, table), ensure_ascii=False
                )
                for name in ("statistic", "unit", "population"):
                    lines.append(table[name])
        change(lines, raw)
        content = "\n".join(lines).encode()
        raw["sources"][source]["sha256"] = sha256(content).hexdigest()
        register = load(m, json.dumps(raw))
        m.check_against_extract(register, source, after(content))
        return "passes"

    return probe


def printed(raw, table):
    """A table's labels as an extract gives them."""
    columns = [c["label"] for c in table["columns"]]
    groups = [
        {
            "group": raw["groups"][g]["heading"],
            "labels": [r["label"] for r in raw["groups"][g]["rows"]],
        }
        for g in table["groups"]
    ]
    total = table.get("total_label")
    if len(groups) > 1:
        columns = [{"labels": columns}]
        groups.insert(0, {"group": total, "labels": []})
    elif total:
        labels = [total, *groups[0]["labels"]]
        groups = [
            {"group": year, "labels": labels}
            for year in (table["period"], "2050")
        ]
    return dict(caption=table["caption"], columns=columns, groups=groups)


def labels(name, change):
    """Alter the printed labels of table NAME."""

    def altered(lines, raw):
        at = raw["tables"][name]["label_line"] - 1
        data = json.loads(lines[at])
        change(data)
        lines[at] = json.dumps(data, ensure_ascii=False)

    return altered


def spread(lines, raw):
    at = raw["groups"]["details_matter_age"]["quotes"][0]["line"] - 1
    lines[at] = lines[at].strip().replace(" ", "   ")


def moved(lines, raw):
    at = raw["groups"]["details_matter_age"]["quotes"][0]["line"] - 1
    lines.append(lines[at])
    lines[at] = ""


def no_unit(lines, raw):
    lines.remove(raw["tables"][FIGURE_2]["unit"])
    lines.remove(raw["tables"][FIGURE_3]["unit"])


def second_group(lines, raw):
    """The register names a group that the extract doesn't print."""
    raw["groups"]["spare"] = raw["groups"]["minimum_benefit_sex"]
    raw["tables"][TABLE_6]["groups"].append("spare")


def shortened(lines, raw):
    del lines[100:]


def swapped(data):
    blocks = data["groups"]
    blocks[1], blocks[2] = blocks[2], blocks[1]


def unlabelled(data):
    del data["groups"][0]["labels"]


DETAILS, BOOMERS = "details_matter_2010", "boomers_2004"
MINIMUM = "minimum_benefits_2006"
AGE, GENDER = "details_matter_age", "boomers_gender"
AGE_ROWS = (AGE, "rows")
WAYS = ("education", "options")
EXTRA = {"group": "x", "labels": []}


def other_source(raw, tables, groups, choices):
    del raw["sources"][MINIMUM]
    tables[TABLE_6]["source"] = "elsewhere"
    groups["minimum_benefit_sex"]["source"] = "elsewhere"


def no_evidence(raw, tables, groups, choices):
    groups[GENDER].update(quotes=[], gaps=[])


def no_codes(raw, tables, groups, choices):
    del groups[GENDER]["rows"][0]["codes"]


def no_unit_field(raw, tables, groups, choices):
    del tables[FIGURE_2]["unit"]


def reversed_fifths(raw, tables, groups, choices):
    groups[OWN]["rows"].reverse()


def choice_renamed(raw, tables, groups, choices):
    choices["Education"] = choices.pop("education")
    groups["boomers_education"]["choices"] = ["Education"]


def table_renamed(raw, tables, groups, choices):
    tables["figure-2"] = tables.pop(FIGURE_2)


def one_option(raw, tables, groups, choices):
    del choices["missing_years"]["options"]["OBSERVED_SHARE"]


def none_usable(raw, tables, groups, choices):
    for option in choices["missing_years"]["options"].values():
        option["refused"] = "No."


def reversed_band(raw, tables, groups, choices):
    groups[AGE]["rows"][0].update(lower=70, upper=61)


def not_covered_twice(raw, tables, groups, choices):
    raw["not_covered"].append(raw["not_covered"][0])


def column_twice(raw, tables, groups, choices):
    tables[FIGURE_2]["columns"].append(tables[FIGURE_2]["columns"][0])


def group_unused(raw, tables, groups, choices):
    groups["spare"] = groups[GENDER]


def choice_unused(raw, tables, groups, choices):
    choices["spare"] = choices["education"]


def source_unused(raw, tables, groups, choices):
    raw["sources"]["spare"] = raw["sources"][MINIMUM]


def gap(**fields):
    def change(raw, tables, groups, choices):
        groups[GENDER]["gaps"] = [
            {"text": "Not said.", "line": 5, "origin": "source", **fields}
        ]

    return edited(change)


PROBES |= {
    "load-code-twice": put(
        "groups", GENDER, "rows", 1, "codes", ["male", "female"]
    ),
    "load-field-twice": lambda m: bool(
        load(
            m,
            REGISTER.replace(
                '"schema_version":', '"schema_version": "x", "schema_version":'
            ),
        )
    ),
    "load-list-unchecked": put("groups", GENDER, "choices", ""),
    "load-pair-unchecked": put(
        "choices", *WAYS, "SC_IN_HS", "bounds", 0, [None, 11, 5]
    ),
    "load-mapping-unchecked": put(None, "groups", []),
    "load-object-unchecked": put("groups", GENDER, "rows", 0, ["female"]),
    "load-field-unknown": put("groups", GENDER, "remark", "x"),
    "load-field-missing": edited(no_unit_field),
    "load-field-null": put(
        "choices", "missing_years", "options", "BOUNDS", "refused", None
    ),
    "load-bool-as-int": put("tables", FIGURE_2, "label_line", True),
    "load-text-blank": put("groups", GENDER, "rows", 0, "label", "  "),
    "load-text-empty": put("groups", GENDER, "rows", 0, "label", ""),
    "load-key-start": put("groups", OWN, "rows", 0, "key", "fifth_1-low"),
    "load-key-digit": put("groups", OWN, "rows", 0, "key", "1st_fifth"),
    "bands-count": put(
        "choices", *WAYS, "SC_IN_HS", "bounds", [[None, 11], [12, None]]
    ),
    "bands-reversed": edited(reversed_band),
    "bands-gap": put("groups", *AGE_ROWS, 0, "upper", 60),
    "bands-overlap": put("groups", *AGE_ROWS, 0, "upper", 62),
    "bands-open-middle": put("groups", *AGE_ROWS, 1, "upper", None),
    "bands-rows-unchecked": put("groups", *AGE_ROWS, 3, "lower", 71),
    "bands-options-unchecked": put(
        "choices", *WAYS, "SC_IN_COLLEGE", "bounds", 2, [14, None]
    ),
    "group-no-rows": put("groups", GENDER, "rows", []),
    "group-no-inputs": put("groups", GENDER, "inputs", []),
    "group-kind-crash": put("groups", GENDER, "kind", "range"),
    "group-choice-crash": put("groups", GENDER, "choices", ["nothing"]),
    "group-rule-missing": edited(no_codes),
    "group-rule-extra": put("groups", GENDER, "rows", 0, "rank", 1),
    "group-codes-empty": put("groups", GENDER, "rows", 0, "codes", []),
    "group-code-both-ways": put("groups", GENDER, "unclassified", ["male"]),
    "group-row-key-twice": put("groups", GENDER, "rows", 1, "key", "female"),
    "group-label-twice": put("groups", GENDER, "rows", 1, "label", "Female"),
    "group-choice-twice": put(
        "groups", "boomers_education", "choices", ["education", "education"]
    ),
    "group-fifth-order": edited(reversed_fifths),
    "group-fifth-count": put("groups", OWN, "rows", 4, "rank", 4),
    "reg-version": put(None, "schema_version", "v2"),
    "reg-status": put("not_covered", 0, "status", "todo"),
    "reg-not-covered-twice": edited(not_covered_twice),
    "reg-choice-key": edited(choice_renamed),
    "reg-entry-key": edited(table_renamed),
    "reg-one-option": edited(one_option),
    "reg-none-usable": edited(none_usable),
    "reg-refused-bounds": put(
        "choices", *WAYS, "DEGREE_REQUIRED", "bounds", [[None, None]]
    ),
    "reg-bad-source": edited(other_source),
    "reg-no-evidence": edited(no_evidence),
    "reg-quote-line": put("groups", AGE, "quotes", 0, "line", 0),
    "reg-gap-origin": gap(origin="guess"),
    "reg-gap-no-line": gap(line=None),
    "reg-gap-line": gap(line=0),
    "reg-no-columns": put("tables", FIGURE_2, "columns", []),
    "reg-label-line": put("tables", FIGURE_2, "label_line", 0),
    "reg-scenario": put(
        "tables", FIGURE_2, "columns", 0, "scenario", "forecast"
    ),
    "reg-option-number": put("tables", FIGURE_2, "columns", 0, "option", 1),
    "reg-option-twice": put("tables", TABLE_6, "columns", 1, "option", 3),
    "reg-column-twice": edited(column_twice),
    "reg-group-twice": put("tables", FIGURE_2, "groups", [AGE, AGE]),
    "reg-group-unknown": put("tables", FIGURE_2, "groups", [AGE, "nobody"]),
    "reg-wrong-source": put("tables", FIGURE_2, "groups", [AGE, GENDER]),
    "reg-unused-group": edited(group_unused),
    "reg-unused-choice": edited(choice_unused),
    "reg-unused-source": edited(source_unused),
    "reg-own-hash": put(None, "sha256", "0" * 64),
    "reg-hash-trimmed": lambda m: load(m, REGISTER + "\n").sha256,
    "reg-not-text": lambda m: load(m, b'{"schema_version": "\xff"}'),
    "reg-not-object": lambda m: load(m, "[]"),
    "extract-spaces": extract(DETAILS, spread),
    "extract-caption": extract(
        DETAILS, labels(FIGURE_2, lambda d: d.update(caption="Figure 9."))
    ),
    "extract-column-order": extract(
        DETAILS, labels(FIGURE_2, lambda d: d["columns"].reverse())
    ),
    "extract-columns-skipped": extract(
        DETAILS, labels(FIGURE_2, lambda d: d["columns"].pop())
    ),
    "extract-year-block": extract(
        MINIMUM,
        labels(
            TABLE_6,
            lambda d: d["groups"].insert(0, {"group": "2010", "labels": []}),
        ),
    ),
    "extract-one-group": extract(MINIMUM, second_group),
    "extract-total-label": extract(MINIMUM),
    "extract-total-row": extract(
        BOOMERS,
        labels(TABLE_19, lambda d: d["groups"][0].update(group="Everyone")),
    ),
    "extract-row-order": extract(BOOMERS, labels(TABLE_19, swapped)),
    "extract-headings-only": extract(
        DETAILS,
        labels(FIGURE_2, lambda d: d["groups"][0].update(labels=["x"] * 5)),
    ),
    "extract-extra-group": extract(
        DETAILS,
        labels(FIGURE_2, lambda d: d["groups"].append(dict(EXTRA))),
    ),
    "extract-source-crash": lambda m: m.check_against_extract(
        load(m, REGISTER), "elsewhere", b""
    ),
    "extract-hash": extract(DETAILS, after=lambda content: content + b"\nx"),
    "extract-quote-line": extract(DETAILS),
    "extract-quote-anywhere": extract(DETAILS, moved),
    "extract-unit": extract(DETAILS, no_unit),
    "extract-labels-ignored": extract(
        DETAILS, labels(FIGURE_2, lambda d: d["groups"][0]["labels"].pop())
    ),
    "extract-short": extract(DETAILS, shortened),
    "extract-block-crash": extract(DETAILS, labels(FIGURE_2, unlabelled)),
}


# ---- The comparison
OWN_ERRORS = ("RegisterError", "SourceGroupError")


def outcome(probe, made):
    try:
        answer = probe(made)
    except Exception as error:
        alone = error.__cause__ is None and error.__context__ is None
        return False, type(error).__name__, str(error), alone
    return True, repr(answer)


def loads(m):
    return m.load_register().sha256


def change(right, broken):
    if right == broken:
        return None
    if right[0] and broken[0]:
        return "answers"
    if right[0]:
        return "refuses"
    if broken[0]:
        return "accepts"
    if right[1] != broken[1]:
        return "crashes"
    return "words" if right[2] != broken[2] else "chains"


def main():
    counts, bad = {}, []
    ids = [fault["id"] for fault in FAULTS]
    if len(set(ids)) != len(ids) or set(ids) != set(PROBES):
        print("ids differ:", sorted(set(ids) ^ set(PROBES)))
        return 1
    for number, fault in enumerate(FAULTS):
        name, file = fault["id"], fault["file"]
        text = (TOP / file).read_text()
        if text.count(fault["find"]) != 1:
            bad.append(name)
            print(name, "doesn't apply")
            continue
        broken = module(
            f"broken_{number}",
            file,
            lambda text, f=fault: text.replace(f["find"], f["replace"]),
        )
        if file == TABLES and not outcome(loads, broken)[0]:
            bad.append(name)
            print(name, "stops the register from loading")
        pair = [outcome(PROBES[name], m) for m in (RIGHT[file], broken)]
        word = change(*pair)
        own = pair[0][0] or pair[0][1] in OWN_ERRORS
        if word is None or not own:
            bad.append(name)
        counts[word] = counts.get(word, 0) + 1
        print(name, word if own else f"{word}, but the right module crashes")
        if "--full" in sys.argv or word is None or not own:
            for side in pair:
                print("    ", *(str(x)[:300] for x in side))
    print(len(FAULTS), "faults:", counts, "not shown:", bad or "none")
    return bool(bad)


if __name__ == "__main__":
    raise SystemExit(main())
