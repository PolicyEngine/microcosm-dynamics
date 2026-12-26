"""The words of the joined run's tables, and a village through two years."""

from __future__ import annotations

import calendar
import random
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.engine.di_entitlement import (
    apply_di_entitlement,
    prepare_opening_di_state,
)
from populace_dynamics.joined.run_calendar import JoinedRunError
from populace_dynamics.joined.yearly_table import (
    KEYS,
    ROSTER,
    STAGE_1,
    TABLES,
    WORDS,
    check_rows,
    check_step,
    check_year,
    empty_rows,
    roster_from_2024,
)


def refused(code, function, *arguments, **named):
    with pytest.raises(JoinedRunError) as caught:
        function(*arguments, **named)
    assert caught.value.code == code, str(caught.value)
    return str(caught.value)


# One good row for each table; None is a missing cell.
ROWS = {
    "events": (2025, None, "birth", 9, 5, "drawn"),
    "marriages": (1, 2, 23_000, None, "", True),
    "past_pay": (1, 2020, 100.0, "reported", None),
    "awards": (7, 24_230),
    "facts": (
        *(7, 2, 2, False, None, None, None),
        *(2019, 57, "drawn", 756, False, 0.0),
    ),
    "records": (
        *(1, "file", "retirement", 2012, 10_000, None),
        *(24_000, 0, 0, None, "fully"),
    ),
    "file_amounts": (
        *(1, "own", "worker", 900.0, None, None, None),
        "record_unknown",
    ),
    "places": (1, 2, "spouse", 0, None, None, None),
    "closed_rights": (1, 2, "child"),
    "people": (
        *(9, 2025, 3, 2, True, "female", 500.0, "maternal_birth", 5, None),
        *(2025, "never_married", None, None, None, None, None),
        *(None, None, None),
    ),
    "disability_periods": (7, 24_225, 24_230, None, "", "file"),
    "homes": (5, 2025, 3),
    "amounts": (
        *("baseline", 24_311, None, 4, "unknown", "worker"),
        *(None, "file", "record_unknown"),
    ),
    "record_months": ("baseline", 1, 24_311, "retirement", 0, None),
    "rules_used": ("baseline", "larger_amount_alone", 4, 24_311),
    "payments": (
        *("baseline", 24_311, None, 4, "unknown", "worker"),
        *(None, "file", "record_unknown"),
        *(2026, None, "not_built", None, 500.0, True),
    ),
    "person_money": ("baseline", 4, 2026, None, 0, 0, 1_200, 1),
    "pay_years": (
        *(5, 2026, None, None, None, None, "unknown", "unknown", "unknown"),
        *(["outside_earnings_law"] * 3),
    ),
}
# For each table that came later a second good row. It agrees with the first
# one in the key and nowhere else.
SAME_KEY = {
    "people": (
        *(9, 1960, 4, 3, False, "male", 750.0, "immigrant_cohort", None, 6),
        *(2024, "married", "separated", 2020, 24_301, 24_302, 24_303),
        *("drawn", 756, False),
    ),
    "disability_periods": (7, 24_230, 24_230, 24_327, "recovery", "drawn"),
    "homes": (5, 2025, 4),
    "amounts": (
        *("baseline", 24_311, None, 4, "unknown", "adult_child"),
        *(4_000, "file", None),
    ),
    "record_months": ("baseline", 1, 24_311, "survivor", 2, "stepchild"),
    "rules_used": ("baseline", "larger_amount_alone", 4, 24_312),
    "payments": (
        *("baseline", 24_311, None, 4, "unknown", "carer", 4_000, "file"),
        *(None, 2027, 0, "asked", 40_000, 750.0, False),
    ),
    "person_money": ("baseline", 4, 2026, 9_600, None, 7_200, None, 0),
    "pay_years": (
        *(5, 2026, 40_000.0, 0.0, 40_000.0, 1.0),
        *("projected", "filled", "reported"),
        *(None, "all_pay_is_covered_wages", "earnings_test_unresolved"),
    ),
}


def rows(name, *cells):
    types = empty_rows(name).dtypes.to_dict()
    return pd.DataFrame(list(cells), columns=list(types)).astype(types)


def test_the_groups_and_tables():
    assert (*STAGE_1, "pay_memory") == tuple(ROSTER)
    assert len(STAGE_1) == 6
    assert sum(len(ROSTER[group]) for group in STAGE_1) == 34
    assert ROWS.keys() == TABLES.keys() == KEYS.keys()
    for name, words in WORDS.items():
        columns = (
            {c: k for group in ROSTER.values() for c, k in group.items()}
            if name == "roster"
            else TABLES[name]
        )
        assert all(columns[c].startswith("text") for c in words)


@pytest.mark.parametrize("name", TABLES)
def test_a_table_with_and_without_rows(name):
    empty = empty_rows(name)
    assert len(empty) == 0
    check_rows(name, empty)
    check_rows(name, rows(name, ROWS[name]))
    text = [c for c, kind in TABLES[name].items() if kind.startswith("text")]
    for kind in ("str", "string"):
        table = rows(name, ROWS[name])
        check_rows(name, table.astype(dict.fromkeys(text, kind)))


@pytest.mark.parametrize("name", [name for name, key in KEYS.items() if key])
def test_no_key_twice(name):
    twice = rows(name, ROWS[name], ROWS[name])
    refused("REPEATED_KEY", check_rows, name, twice)


@pytest.mark.parametrize("name", SAME_KEY)
def test_the_key_and_nothing_but_the_key(name):
    one, other = ROWS[name], SAME_KEY[name]
    check_rows(name, rows(name, other))
    refused("REPEATED_KEY", check_rows, name, rows(name, one, other))
    key = {
        column
        for column, a, b in zip(TABLES[name], one, other, strict=True)
        if a == b
    }
    assert set(KEYS[name]) == key
    for column in key:
        table = rows(name, one, one)
        if column == "worker_id" and "role" in TABLES[name]:
            table["role"] = "carer"  # Somebody else's record.
        cells = table[column].tolist()
        words = WORDS.get(name, {}).get(column)
        if words:
            cells[1] = next(word for word in words if word != cells[0])
        elif isinstance(cells[1], str):
            cells[1] += "s"
        else:
            cells[1] = 1 if pd.isna(cells[1]) else cells[1] + 1
        table[column] = pd.Series(cells, dtype=table[column].dtype)
        check_rows(name, table)


@pytest.mark.parametrize("name", SAME_KEY)
def test_every_column_of_a_later_table_is_asked_for(name):
    good = rows(name, SAME_KEY[name])
    for column, kind in TABLES[name].items():
        for wrong in (
            good.drop(columns=column),
            good.assign(**{column: pd.Series([1], dtype="int32")}),
        ):
            message = refused("WRONG_COLUMNS", check_rows, name, wrong)
            assert column in message
        if kind == "text":
            nobody = good.assign(**{column: pd.Series([None], dtype="object")})
            assert column in refused("BAD_WORD", check_rows, name, nobody)


# The later tables and the new group, as the pages of their writers have them.
# After a name "/" is int64, "?" is Int64 and "." is float64.
CONTRACT = {
    "people": """person_id/ birth_year/ birth_month/ birth_day/
        birth_date_drawn:bool sex:text weight. entry_kind:text
        parent_person_id? second_parent_person_id? first_year/
        first_status:text first_reason:text? first_widowhood_year?
        arrival_month? departure_month? death_month? claim_plan:text?
        claim_age_months? claim_at_fra:boolean""",
    "disability_periods": """person_id/ start_month/ award_month/ end_month?
        ended:text source:text""",
    "homes": "person_id/ year/ household_id/",
    "amounts": """law:text benefit_month/ worker_id? person_id/
        record_kind:text role:text due_dimes? source:text reason:text?""",
    "record_months": """law:text worker_id/ benefit_month/ record_kind:text
        people/ reason:text?""",
    "rules_used": "law:text rule:text person_id/ first_month/",
    "payments": """law:text benefit_month/ worker_id? person_id/
        record_kind:text role:text due_dimes? source:text reason:text?
        paid_year/ withheld_dimes? earnings_test:text paid_cents? weight.
        lives_here:bool""",
    "person_money": """law:text person_id/ year/ retirement? disability?
        survivors? dependents? refused_months/""",
    "pay_years": """person_id/ year/ labor. covered_least. covered_most.
        earnings_test. labor_origin:text covered_origin:text
        earnings_test_origin:text labor_note:text? covered_note:text?
        earnings_test_note:text?""",
    "pay_memory": """earnings_domain:bool gen_earn_w2. gen_earn_w4. u_w.
        realized_earn_2014. realized_earn_2012.""",
}


@pytest.mark.parametrize("name", CONTRACT)
def test_the_names_and_types_are_those_of_the_pages(name):
    short = {"/": "int64", "?": "Int64", ".": "float64"}
    wanted = {}
    for word in CONTRACT[name].split():
        column, _, kind = word.partition(":")
        wanted[column if kind else word[:-1]] = kind or short[word[-1]]
    assert {**ROSTER, **TABLES}[name] == wanted


def test_the_words_are_those_of_the_pages():
    kinds = {"retirement", "disability", "survivor", "unknown"}
    origins = {"reported", "projected", "filled", "unknown"}
    amounts = {"record_kind": kinds, "source": {"rules", "file"}}
    wanted = {
        "people": {
            "sex": {"female", "male"},
            "entry_kind": {"incumbent", "maternal_birth", "immigrant_cohort"},
            "first_status": {"never_married", "married"}
            | {"divorced", "widowed"},
            "first_reason": {"separated", "spouse_absent"}
            | {"link_missing", "abroad"},
            "claim_plan": {"file", "drawn", "never", "no_month_left"},
        },
        "disability_periods": {
            "ended": {"", "recovery"},
            "source": {"file", "drawn", "given"},
        },
        "amounts": amounts,
        "record_months": {"record_kind": kinds},
        "rules_used": {
            "rule": {"months_paid_after_recovery", "nothing_beyond_the_file"}
            | {"widow_claims_at_once", "never_means_no_own_benefit"}
            | {"own_benefit_first_off_the_file_amount"}
            | {"ended_benefit_back_onto_the_file_amount"}
            | {"file_amount_ends_with_the_worker", "larger_amount_alone"}
        },
        "payments": {**amounts, "earnings_test": {"not_built", "asked"}},
        "pay_years": {
            "labor_origin": origins,
            "covered_origin": origins,
            "earnings_test_origin": origins,
        },
    }
    # The roles have a test of their own.
    held = {
        name: {c: set(w) for c, w in WORDS[name].items() if c != "role"}
        for name in SAME_KEY
        if name in WORDS
    }
    assert held == wanted


def test_which_text_can_be_missing_and_which_is_free():
    text = {
        (name, column): kind
        for name in SAME_KEY
        for column, kind in TABLES[name].items()
        if kind.startswith("text")
    }
    reasons = {
        *(("amounts", "reason"), ("record_months", "reason")),
        *(("payments", "reason"), ("pay_years", "labor_note")),
        *(("pay_years", "covered_note"), ("pay_years", "earnings_test_note")),
    }
    assert {cell for cell, kind in text.items() if kind == "text?"} == {
        *reasons,
        *(("people", "first_reason"), ("people", "claim_plan")),
    }
    with_words = {(name, column) for name in WORDS for column in WORDS[name]}
    assert text.keys() - with_words == reasons | {
        (name, "law")
        for name in (
            *("amounts", "record_months", "rules_used", "payments"),
            "person_money",
        )
    }


def test_each_role_has_its_word():
    roles = (
        *("retired_worker", "disabled_worker", "worker", "adult", "carer"),
        *("child", "adult_child", "spouse", "spouse_child_in_care"),
        *("divorced_spouse", "widow", "surviving_divorced_spouse"),
        *("mother_father", "parent", "disabled_widow"),
        "disabled_surviving_divorced_spouse",
    )
    for name in ("amounts", "payments"):
        assert sorted(WORDS[name]["role"]) == sorted(roles)


def test_the_same_event_can_stand_there_twice():
    check_rows("events", rows("events", ROWS["events"], ROWS["events"]))


@pytest.mark.parametrize(
    ("name", "column", "cell"),
    [
        *((n, c, "nonsense") for n in TABLES for c in WORDS.get(n, {})),
        ("file_amounts", "reason", ""),
        ("file_amounts", "reason", None),
        ("events", "kind", None),
        ("file_amounts", "reason", " "),
        ("file_amounts", "reason", "\t"),
        ("file_amounts", "kind", ["own"]),
        ("past_pay", "labor_note", ""),
        ("past_pay", "labor_note", "\u00a0"),
        ("facts", "source_person_id", 7),
    ],
)
def test_an_unknown_word(name, column, cell):
    table = rows(name, ROWS[name])
    table[column] = pd.Series([cell], dtype="object")
    assert column in refused("BAD_WORD", check_rows, name, table)


def test_what_is_no_table_and_no_name():
    good, events = village(), happened()
    for wrong in (None, [], {}):
        refused("NOT_A_TABLE", check_rows, "events", wrong)
        refused("NOT_A_TABLE", check, wrong)
        refused("NOT_A_TABLE", check_step, wrong, good, events)
        refused("NOT_A_TABLE", check_step, good, wrong, events)
        refused("NOT_A_TABLE", check_step, good, good, wrong)
        refused("NOT_A_TABLE", roster_from_2024, wrong, three_people()[1])
        refused("NOT_A_TABLE", roster_from_2024, three_people()[0], wrong)
    refused("UNKNOWN_TABLE", empty_rows, ["events"])
    for wrong in (None, 1, "core", [["core"]], ("core", "cor")):
        refused("UNKNOWN_GROUP", check, good, groups=wrong)


def with_cells(name, **cells):
    """The second good row of a later table with other cells."""
    table = rows(name, SAME_KEY[name])
    for column, cell in cells.items():
        table[column] = pd.Series([cell], dtype=table[column].dtype)
    return table


def of_a_relative(name):
    """The good row of a table; a benefit is on somebody else's record."""
    table = rows(name, ROWS[name])
    if name in ("file_amounts", "amounts", "payments"):
        table["role"] = "carer"
    return table


@pytest.mark.parametrize(
    "name", ["amounts", "record_months", "rules_used", "payments"]
)
def test_a_law_takes_any_name_that_is_not_blank(name):
    for law in ("baseline", "x", "benefits of 2035", "no_cap"):
        check_rows(name, with_cells(name, law=law))
        check_rows("person_money", with_cells("person_money", law=law))
    for law in ("", " ", "\t", "\n ", "\u2003", None, float("nan"), 7, True):
        for table in (name, "person_money"):
            message = refused(
                "BAD_WORD", check_rows, table, with_cells(table, law=law)
            )
            assert message == "BAD_WORD: BAD_WORD (law) in 1 row(s)"


@pytest.mark.parametrize(
    ("name", "column"),
    [
        (name, column)
        for name, columns in TABLES.items()
        for column, kind in columns.items()
        if column.endswith(("person_id", "worker_id"))
        and not kind.startswith("text")
    ],
)
def test_no_id_below_0(name, column):
    table = of_a_relative(name)
    table[column] = pd.array([0], TABLES[name][column])
    check_rows(name, table)
    table[column] = pd.array([-41], TABLES[name][column])
    message = refused("NOT_A_PERSON", check_rows, name, table)
    assert message == f"NOT_A_PERSON: NOT_A_PERSON ({column}) in 1 row(s)"


def test_no_id_below_0_in_a_roster():
    renamed = village().replace(
        {"person_id": {5: -5}, "parent_person_id": {5: -5}}
    )
    message = refused("NOT_A_PERSON", check, renamed)
    assert "(person_id) in 1" in message
    assert "(parent_person_id) in 1" in message
    for name in ("spouse_person_id", "late_spouse_person_id"):
        wrong = changed(village(), 4, **{name: -1})
        assert name in refused("NOT_A_PERSON", check, wrong)


@pytest.mark.parametrize(
    ("name", "column"),
    [
        *(("past_pay", "labor_note"), ("facts", "source_person_id")),
        *(("file_amounts", "reason"), ("amounts", "reason")),
        *(("record_months", "reason"), ("payments", "reason")),
        *(("pay_years", "labor_note"), ("pay_years", "covered_note")),
        ("pay_years", "earnings_test_note"),
    ],
)
def test_a_blank_reason_is_no_reason(name, column):
    for blank in ("", " ", "\t", " \n"):
        table = rows(name, ROWS[name])
        table[column] = pd.Series([blank], dtype="object")
        assert column in refused("BAD_WORD", check_rows, name, table)


@pytest.mark.parametrize("cell", [["baseline"], {"law": "baseline"}])
def test_a_list_is_not_a_text(cell):
    # The key can't be asked of such a cell, so the words come first.
    for name in ("amounts", "payments"):
        for column in ("law", "source", "role", "reason"):
            table = with_cells(name, **{column: cell})
            assert column in refused("BAD_WORD", check_rows, name, table)


@pytest.mark.parametrize(
    ("name", "columns"),
    [
        ("amounts", ("due_dimes",)),
        ("record_months", ("people",)),
        ("payments", ("due_dimes", "withheld_dimes", "paid_cents")),
        (
            "person_money",
            (
                *("retirement", "disability", "survivors", "dependents"),
                "refused_months",
            ),
        ),
        (
            "pay_years",
            ("labor", "covered_least", "covered_most", "earnings_test"),
        ),
    ],
)
def test_no_amount_is_below_0_or_without_end(name, columns):
    for column in columns:
        check_rows(name, with_cells(name, **{column: 0}))
        wrong = [-1]
        if TABLES[name][column] == "float64":
            wrong += [-0.01, float("inf"), float("-inf")]
        for cell in wrong:
            table = with_cells(name, **{column: cell})
            assert (
                refused("BAD_AMOUNT", check_rows, name, table)
                == f"BAD_AMOUNT: BAD_AMOUNT ({column}) in 1 row(s)"
            )


@pytest.mark.parametrize("name", ["people", "payments"])
def test_a_weight_is_a_number_above_0(name):
    check_rows(name, with_cells(name, weight=0.001))
    for weight in (0.0, -1.0, float("nan"), float("inf")):
        table = with_cells(name, weight=weight)
        refused("BAD_WEIGHT", check_rows, name, table)


@pytest.mark.parametrize(
    ("born", "good"),
    [
        ((2000, 2, 29), True),
        ((1900, 12, 31), True),
        ((1900, 2, 29), False),
        ((1990, 4, 31), False),
        ((1990, 13, 1), False),
        ((1990, 0, 1), False),
        ((1990, 1, 0), False),
    ],
)
def test_everybody_is_born_on_a_day(born, good):
    names = ("birth_year", "birth_month", "birth_day")
    table = with_cells("people", **dict(zip(names, born, strict=True)))
    if good:
        check_rows("people", table)
    else:
        refused("NOT_A_BIRTH_DATE", check_rows, "people", table)


@pytest.mark.parametrize(
    ("name", "cells"),
    [
        # Nobody says why there's no amount.
        ("amounts", {"due_dimes": None}),
        ("payments", {"due_dimes": None, "paid_cents": None}),
        # Refused, and an amount all the same.
        ("amounts", {"reason": "stepchild"}),
        ("payments", {"reason": "stepchild"}),
        # A refused month isn't a month with $0.
        (
            "payments",
            {"due_dimes": None, "paid_cents": 0, "reason": "stepchild"},
        ),
        # Due and not refused, but nobody knows what was paid.
        ("payments", {"paid_cents": None}),
        # Paid and not refused, but nobody knows what was due.
        ("payments", {"due_dimes": None, "paid_cents": 40_000}),
    ],
)
def test_a_row_has_an_amount_or_a_reason(name, cells):
    table = with_cells(name, **cells)
    message = refused("REASON_DISAGREES", check_rows, name, table)
    assert message == "REASON_DISAGREES: REASON_DISAGREES in 1 row(s)"


def test_the_least_covered_pay_is_not_above_the_most():
    for least, most in ((0, 40_000), (10, 10), (None, 10), (10, None)):
        cells = {"covered_least": least, "covered_most": most}
        check_rows("pay_years", with_cells("pay_years", **cells))
    # The two columns in each other's place.
    table = with_cells("pay_years", covered_least=50, covered_most=10)
    message = refused("LEAST_ABOVE_MOST", check_rows, "pay_years", table)
    assert message == "LEAST_ABOVE_MOST: LEAST_ABOVE_MOST in 1 row(s)"


@pytest.mark.parametrize("name", TABLES)
def test_no_person_has_a_number_below_0(name):
    # As in person_text of run_calendar.py. 0 is a number like any other.
    ids = [
        column
        for column, kind in TABLES[name].items()
        if column.endswith("_id") and kind in ("int64", "Int64")
    ]
    people = [column for column in ids if column != "household_id"]
    assert people
    for column in people:
        table = of_a_relative(name)
        for number, good in ((0, True), (-1, False)):
            table[column] = pd.Series([number], dtype=table[column].dtype)
            if good:
                check_rows(name, table)
            else:
                refused("NOT_A_PERSON", check_rows, name, table)


@pytest.mark.parametrize(
    "name",
    [
        *("spouse_person_id", "late_spouse_person_id"),
        *("parent_person_id", "second_parent_person_id"),
    ],
)
def test_nobody_in_the_roster_has_a_number_below_0(name):
    refused("NOT_A_PERSON", check, changed(village(), 8, **{name: -1}))
    refused("NOT_A_PERSON", check, changed(village(), 8, person_id=-1))


def test_a_refusal_does_not_depend_on_the_order_and_leaves_the_table():
    good = with_cells("payments")
    wrong = with_cells("payments", weight=0.0)
    table = pd.concat([good, wrong, with_cells("payments", law=""), wrong])
    kept = table.copy(deep=True)
    message = refused("BAD_WORD", check_rows, "payments", table)
    assert message == (
        "BAD_WORD: BAD_WORD (law) in 1 row(s); BAD_WEIGHT in 2 row(s)"
    )
    pd.testing.assert_frame_equal(table, kept)
    turned = table[::-1].set_axis([0, 0, 0, 0])
    assert refused("BAD_WORD", check_rows, "payments", turned) == message
    # Both workers are unknown, whatever stands behind the two masks.
    unknown = pd.concat([good, good], ignore_index=True)
    unknown["worker_id"] = pd.arrays.IntegerArray(
        np.array([1, 2]), np.array([True, True])
    )
    refused("REPEATED_KEY", check_rows, "payments", unknown)


def test_what_is_not_a_table():
    good = with_cells("homes")
    for wrong in (None, good.to_dict(), good["year"], [good]):
        refused("NOT_A_TABLE", check_rows, "homes", wrong)
        refused("NOT_A_TABLE", check, wrong)
    for name in (None, 7, ["homes"], "roster"):
        refused("UNKNOWN_TABLE", check_rows, name, good)
        refused("UNKNOWN_TABLE", empty_rows, name)
    table, facts = three_people()
    before, after = village(), village_2025()
    for wrong in (None, 7, facts.to_dict(), [table]):
        refused("NOT_A_TABLE", roster_from_2024, wrong, facts)
        refused("NOT_A_TABLE", roster_from_2024, table, wrong)
        refused("NOT_A_TABLE", check_step, wrong, after, happened(BIRTH))
        refused("NOT_A_TABLE", check_step, before, wrong, happened(BIRTH))
        refused("NOT_A_TABLE", check_step, before, after, wrong)


def test_a_table_in_the_place_of_its_name_is_not_printed():
    # It has ids and weights, and a message ends up in a log.
    table = with_cells("people", person_id=100_006, weight=750.25)
    message = "UNKNOWN_TABLE: a DataFrame is no table's name"
    assert refused("UNKNOWN_TABLE", check_rows, table, "people") == message
    assert refused("UNKNOWN_TABLE", empty_rows, table) == message


def test_a_wrong_label_is_named_only_if_it_is_a_name():
    # Such a table has a column for each person.
    wide = pd.DataFrame({100_006: [1], "100007": [2], "wage": [3]})
    message = refused("WRONG_COLUMNS", check_rows, "homes", wide)
    assert message == (
        "WRONG_COLUMNS: missing: household_id, person_id, year; "
        "unknown: wage and 2 more"
    )
    only_people = refused(
        "WRONG_COLUMNS", check_rows, "homes", wide[[100_006]]
    )
    assert only_people.endswith("; unknown: 1 more")


def test_wrong_columns():
    good = rows("events", ROWS["events"])
    for wrong, named in (
        (good.assign(monthly_retirement=1.0), "monthly_retirement"),
        (good.drop(columns="source"), "source"),
        (good.astype({"person_id": "Int64"}), "person_id"),
        (good.astype({"month": "float64"}), "month"),
        (pd.concat([good, good[["kind"]]], axis=1), "kind"),
    ):
        assert named in refused("WRONG_COLUMNS", check_rows, "events", wrong)
    check_rows("events", good[good.columns[::-1]])
    refused("UNKNOWN_TABLE", check_rows, "nobody", good)
    refused("UNKNOWN_TABLE", empty_rows, "nobody")


# The village. Everybody was born on the 2nd.
VILLAGE = pd.DataFrame(
    [
        (1, 1, 1950, 3, "female", 1234.56, "married", 2, "file", 792),
        (2, 1, 1948, 5, "male", 1234.56, "married", 1, "file", 744),
        (3, 2, 1955, 1, "male", 900, "married", None, "file", 792),
        (4, 3, 1960, 9, "female", 500, "widowed", None, "drawn", 780),
        (5, 3, 1990, 6, "female", 500, "never_married", None, None, None),
        (6, 3, 2015, 10, "male", 500, "never_married", None, None, None),
        (7, 4, 1962, 2, "male", 750, "divorced", None, "drawn", 756),
        (8, 4, 1950, 12, "male", 750, "divorced", None, "never", None),
    ],
    columns=[
        *("person_id", "household_id", "birth_year", "birth_month", "sex"),
        *("weight", "marital_status", "spouse_person_id"),
        *("claim_plan", "claim_age_months"),
    ],
)
COLUMNS = {c: k for group in STAGE_1 for c, k in ROSTER[group].items()}
# The years of the plans' months.
CLAIM_YEARS = {1: 2016, 2: 2010, 3: 2021, 4: 2025, 7: 2025}


def typed(cells, columns=COLUMNS):
    kinds = {
        name: "object" if kind.startswith("text") else kind
        for name, kind in columns.items()
    }
    return cells[list(columns)].astype(kinds)


def village(year=2024):
    out = VILLAGE.reindex(columns=list(COLUMNS))
    out = out.astype(
        {"no_link_reason": "object", "source_person_id": "object"}
    )
    ids = out["person_id"]
    out["year"], out["birth_day"] = year, 2
    out["birth_date_drawn"] = False
    out["age"] = year - out["birth_year"]
    out["entry_kind"], out["source_person_id"] = "incumbent", ids.map(str)
    out["source_year"], out["support_clone_index"] = 2024, 0
    out.loc[ids == 3, "no_link_reason"] = "separated"
    out.loc[ids == 6, "parent_person_id"] = 5
    out["di_entitled"] = ids == 7
    out["di_converted"], out["di_event"] = False, "none"
    out.loc[ids == 7, ["di_award_year", "di_award_age"]] = [2019, 57]
    out.loc[ids == 7, "di_event"] = "continuing"
    out["claim_year"] = ids.map(CLAIM_YEARS)
    out["claimed"] = ids.isin([1, 2, 3] + [4] * (year == 2025))
    out["claim_at_fra"] = out["claim_plan"].map(
        {"file": False, "drawn": False}
    )
    out["earnings"] = 0.0
    return typed(out)


def changed(roster, person, **cells):
    out = roster.copy()
    for name, cell in cells.items():
        out.loc[out["person_id"] == person, name] = cell
    return out


DAUGHTER = {
    **{"person_id": 9, "year": 2025, "birth_year": 2025, "birth_month": 8},
    **{"birth_day": 2, "birth_date_drawn": True, "age": 0, "sex": "female"},
    **{"weight": 500.0, "household_id": 3, "entry_kind": "maternal_birth"},
    **{"marital_status": "never_married", "parent_person_id": 5},
    **{"di_entitled": False, "di_converted": False, "di_event": "none"},
    **{"claimed": False, "earnings": 0.0},
}


def village_2025():
    """Number 2 has died, and number 5 has a daughter."""
    out = changed(
        village(2025),
        1,
        marital_status="widowed",
        spouse_person_id=pd.NA,
        widowhood_year=2025,
        late_spouse_person_id=2,
    )
    out = out[out["person_id"] != 2]
    new = typed(pd.DataFrame([DAUGHTER]).reindex(columns=list(COLUMNS)))
    return pd.concat([out, new], ignore_index=True)


def happened(*events, year=2025):
    return rows(
        "events",
        *(
            (year, None, kind, who, whom, "given")
            for kind, who, whom in events
        ),
    )


BIRTH, DEATH = ("birth", 9, 5), ("death", 2, None)


def check(roster, year=2024, groups=STAGE_1):
    check_year(roster, year, groups=groups)


def test_the_village_passes_both_years_and_the_step():
    before, after = village(), village_2025()
    check(before)
    check(after, 2025)
    assert (len(before), len(after)) == (8, 8)
    check_step(before, after, happened(BIRTH, DEATH))
    claimed = after.set_index("person_id")["claimed"]
    assert claimed[4]
    assert not claimed[7]
    assert not before.set_index("person_id")["claimed"][4]


def test_the_order_and_labels_of_rows_do_not_matter():
    before = village().sample(frac=1, random_state=1)
    after = village_2025().sample(frac=1, random_state=2)
    after.index = [0] * len(after)
    check(before)
    check(after, 2025)
    check_step(before, after, happened(BIRTH, DEATH))


def test_every_group_can_be_left_out_but_the_ones_that_others_need():
    core = village()[list(ROSTER["core"])]
    check(core, groups=("core",))
    check(core, groups=iter(["core"]))
    unpaid = village().assign(earnings=-1.0)
    refused("EARNINGS_NEGATIVE", check, unpaid, groups=iter(STAGE_1))
    refused("WRONG_COLUMNS", check, core)
    refused("UNKNOWN_GROUP", check, core, groups=("core", "health"))
    refused("GROUP_MISSING", check, core, groups=("marriage",))
    refused("GROUP_MISSING", check, core, groups=("core", "claims"))


def test_the_memory_of_pay_is_a_group_of_its_own():
    groups = (*STAGE_1, "pay_memory")
    # Number 5 is inside the earnings law; pay of 2022 may be unknown.
    known = village()["person_id"] == 5
    roster = village().assign(earnings_domain=known)
    for name in ("gen_earn_w2", "u_w", "realized_earn_2014"):
        roster[name] = known.map({True: 0.5, False: float("nan")})
    for name in ("gen_earn_w4", "realized_earn_2012"):
        roster[name] = float("nan")
    check(roster, groups=groups)
    refused("WRONG_COLUMNS", check, roster)
    for name in ROSTER["pay_memory"]:
        for wrong in (
            roster.drop(columns=name),
            roster.astype({name: "object"}),
        ):
            assert name in refused(
                "WRONG_COLUMNS", check, wrong, groups=groups
            )
    # Below 0, without end, and a rank above 1.
    amounts = ("gen_earn_w2", "gen_earn_w4", "realized_earn_2014")
    for name in (*amounts, "realized_earn_2012"):
        check(changed(roster, 5, **{name: 0.0}), groups=groups)
        for cell in (-0.01, float("inf")):
            wrong = changed(roster, 5, **{name: cell})
            assert name in refused("BAD_AMOUNT", check, wrong, groups=groups)
    for rank in (0.0, 1.0):
        check(changed(roster, 5, u_w=rank), groups=groups)
    for rank in (-0.01, 1.01, float("inf")):
        wrong = changed(roster, 5, u_w=rank)
        refused("BAD_RANK", check, wrong, groups=groups)


NONE = pd.NA


@pytest.mark.parametrize(
    ("code", "person", "cells"),
    [
        ("LINK_TO_NOBODY", 1, {"spouse_person_id": 99}),
        ("MARRIED_WITHOUT_LINK_OR_REASON", 3, {"no_link_reason": None}),
        ("LINK_OR_REASON_OF_AN_UNMARRIED", 3, {"marital_status": "widowed"}),
        ("LINK_AND_REASON", 1, {"no_link_reason": "abroad"}),
        ("LINK_TO_SELF", 1, {"spouse_person_id": 1}),
        ("WIDOWHOOD_DISAGREES", 4, {"widowhood_year": 2025}),
        ("WIDOWHOOD_DISAGREES", 8, {"widowhood_year": 2024}),
        ("WRONG_AGE", 5, {"age": 35}),
        ("NOT_A_BIRTH_DATE", 4, {"birth_month": 0}),
        ("NOT_A_BIRTH_DATE", 4, {"birth_day": 31}),
        ("BAD_WEIGHT", 8, {"weight": 0.0}),
        ("BAD_WEIGHT", 8, {"weight": float("nan")}),
        ("BAD_WEIGHT", 8, {"weight": float("inf")}),
        ("WRONG_YEAR", 8, {"year": 2025, "age": 75}),
        ("CLAIMED_DISAGREES", 4, {"claimed": True}),
        ("CLAIMED_DISAGREES", 4, {"claim_year": NONE}),
        ("CLAIMED_DISAGREES", 4, {"claim_age_months": -1}),
        ("CLAIMED_DISAGREES", 8, {"claim_age_months": 840}),
        ("CLAIMED_DISAGREES", 1, {"di_conversion_year": 2016}),
        ("DRAWN_PLAN_WITHOUT_MONTH", 4, {"claim_age_months": NONE}),
        ("BAD_WORD", 8, {"claim_plan": "waits"}),
        ("BAD_WORD", 8, {"marital_status": None}),
        ("BAD_WORD", 8, {"source_person_id": " "}),
    ],
)
def test_one_change_in_2024(code, person, cells):
    message = refused(code, check, changed(village(), person, **cells))
    assert code in message


def test_a_plan_for_december_and_one_for_january():
    # Each reaches 62: on 1 December 2024, 1 January 2025, 31 December 2024.
    for born, year, claimed in (
        ((1962, 12, 2), 2024, True),
        ((1963, 1, 2), 2025, False),
        ((1963, 1, 1), 2024, True),
    ):
        cells = dict(
            zip(("birth_year", "birth_month", "birth_day"), born, strict=True)
        )
        cells |= {"age": 2024 - born[0], "claim_age_months": 744}
        roster = changed(village(), 4, **cells, claim_year=year)
        check(changed(roster, 4, claimed=claimed))
        wrong = changed(roster, 4, claimed=not claimed)
        refused("CLAIMED_DISAGREES", check, wrong)


def test_the_oldest_and_the_latest_plan():
    # Born in December 1904, and a plan for the month in which 4 is 120.
    check(changed(village(), 8, birth_year=1904, age=120))
    refused(
        "WRONG_AGE", check, changed(village(), 8, birth_year=1903, age=121)
    )
    check(changed(village(), 4, claim_age_months=1440, claim_year=2080))
    late = changed(village(), 4, claim_age_months=1441, claim_year=2080)
    refused("CLAIMED_DISAGREES", check, late)


def test_a_link_in_one_direction_only():
    roster = changed(village(), 1, spouse_person_id=3)
    roster = changed(
        roster, 2, spouse_person_id=NONE, no_link_reason="link_missing"
    )
    message = refused("ONE_SIDED_LINK", check, roster)
    assert message == "ONE_SIDED_LINK: ONE_SIDED_LINK in 1 row(s)"


def test_a_widow_whose_year_nobody_knows_passes():
    roster = village().set_index("person_id")
    assert roster["widowhood_year"].isna()[4]
    assert roster["claim_age_months"].isna()[8]
    check(village())


def test_wrong_columns_and_repeated_people():
    good = village()
    message = refused(
        "WRONG_COLUMNS", check, good.assign(monthly_retirement=0)
    )
    assert "monthly_retirement" in message
    refused("WRONG_COLUMNS", check, good.astype({"person_id": "Int64"}))
    six = good[good["person_id"] == 6]
    refused("REPEATED_PERSON", check, pd.concat([good, six]))


def test_a_type_that_the_first_birth_changes():
    wrong = village_2025().astype({"person_id": "Int64"})
    assert "person_id" in refused("WRONG_COLUMNS", check, wrong, 2025)
    events = happened(BIRTH, DEATH)
    refused("WRONG_COLUMNS", check_step, village(), wrong, events)


def test_all_broken_rules_of_a_round_are_named_and_no_person():
    roster = changed(village(), 8, weight=-1.0, sex="other")
    message = refused("WRONG_AGE", check, changed(roster, 5, age=35))
    for named in ("WRONG_AGE in 1 row", "BAD_WEIGHT in 1", "BAD_WORD (sex)"):
        assert named in message


WIDOWED_3 = {"marital_status": "widowed", "no_link_reason": None}


@pytest.mark.parametrize(
    ("code", "person", "cells", "events"),
    [
        ("PERSON_APPEARED", 9, {}, [DEATH]),
        ("PERSON_LOST", 9, {}, [BIRTH]),
        ("FIXED_FACT_CHANGED", 3, {"weight": 901.0}, [BIRTH, DEATH]),
        ("FIXED_FACT_CHANGED", 6, {"parent_person_id": NONE}, [BIRTH, DEATH]),
        ("FIXED_FACT_CHANGED", 6, {"source_person_id": None}, [BIRTH, DEATH]),
        (
            "DEATH_WITHOUT_A_WIDOW",
            1,
            {
                "marital_status": "married",
                "no_link_reason": "link_missing",
                "widowhood_year": NONE,
                "late_spouse_person_id": NONE,
            },
            [BIRTH, DEATH],
        ),
        ("WIDOWED_WITHOUT_A_DEATH", 3, WIDOWED_3, [BIRTH, DEATH]),
        # Widowed before, and the year changes without an event.
        (
            "WIDOWHOOD_DISAGREES",
            4,
            {"widowhood_year": 2025},
            [BIRTH, DEATH],
        ),
        (
            "DEATH_WITHOUT_A_WIDOW",
            3,
            {},
            [BIRTH, DEATH, ("partner_death", 3, None)],
        ),
        (
            "DIVORCED_WITHOUT_AN_EVENT",
            3,
            {"marital_status": "divorced", "no_link_reason": None},
            [BIRTH, DEATH],
        ),
        (
            "MARRIED_WITHOUT_AN_EVENT",
            8,
            {"marital_status": "married", "no_link_reason": "abroad"},
            [BIRTH, DEATH],
        ),
        (
            "LEFT_AND_STILL_THERE",
            9,
            {},
            [BIRTH, DEATH, ("death", 7, None)],
        ),
        ("LEAVER_NOT_THERE", 9, {}, [BIRTH, DEATH, ("death", 77, None)]),
        ("LEFT_TWICE", 9, {}, [BIRTH, DEATH, ("departure", 2, None)]),
    ],
)
def test_one_change_in_the_step(code, person, cells, events):
    after = changed(village_2025(), person, **cells)
    refused(code, check_step, village(), after, happened(*events))


@pytest.mark.parametrize(
    ("name", "cell"),
    [
        ("birth_year", 1951),
        ("birth_month", 11),
        ("birth_day", 3),
        ("birth_date_drawn", True),
        ("sex", "female"),
        ("weight", 750.01),
        ("entry_kind", "immigrant_cohort"),
        ("source_person_id", "80"),
        ("parent_person_id", 1),
        ("second_parent_person_id", 1),
    ],
)
def test_what_stays_the_same_for_life(name, cell):
    after = changed(village_2025(), 8, **{name: cell})
    message = refused(
        "FIXED_FACT_CHANGED",
        *(check_step, village(), after),
        happened(BIRTH, DEATH),
    )
    assert message.endswith("FIXED_FACT_CHANGED in 1 row(s)")


def test_a_partner_without_a_row_dies():
    after = changed(village_2025(), 3, **WIDOWED_3, widowhood_year=2025)
    check(after, 2025)
    check_step(
        village(), after, happened(BIRTH, DEATH, ("partner_death", 3, None))
    )


def test_whoever_was_divorced_this_year_needs_a_wedding_to_be_married():
    # Number 3 was married without a link before.
    divorce = [BIRTH, DEATH, ("divorce", 3, None)]
    refused(
        "MARRIED_WITHOUT_AN_EVENT",
        *(check_step, village(), village_2025()),
        happened(*divorce),
    )
    linked = couple(changed(village_2025(), 3, no_link_reason=None), 3, 8)
    # Number 8's wedding names nobody, so it doesn't explain number 3's.
    refused(
        "MARRIED_WITHOUT_AN_EVENT",
        *(check_step, village(), linked),
        happened(*divorce, ("wedding", 8, None)),
    )
    good = happened(*divorce, ("wedding", 8, 3))
    assert check_step(village(), linked, good) == 0


def test_the_years_of_a_step():
    before, after = village(), village_2025()
    refused(
        "EVENT_OF_ANOTHER_YEAR",
        *(check_step, before, after),
        happened(BIRTH, DEATH, year=2024),
    )
    events = happened(BIRTH, DEATH)
    refused("WRONG_YEAR", check_step, before.assign(year=2023), after, events)
    twice = pd.concat([after, after.tail(1)])
    refused("REPEATED_PERSON", check_step, before, twice, events)


def test_the_last_one_dies_and_the_first_ones_arrive():
    nobody = village().iloc[:0]
    one = village()[lambda t: t["person_id"] == 8]
    check(nobody)
    check_step(one, nobody, happened(("death", 8, None)))
    refused("PERSON_LOST", check_step, one, nobody, happened())
    refused(
        "EVENT_OF_ANOTHER_YEAR",
        *(check_step, one, nobody),
        happened(("death", 8, None), year=2026),
    )
    came = happened(("arrival", 8, None), year=2024)
    check_step(nobody, one.assign(entry_kind="immigrant_cohort"), came)


def test_born_and_gone_in_the_same_year():
    lived = happened(BIRTH, DEATH, ("birth", 10, 5), ("death", 10, None))
    check_step(village(), village_2025(), lived)
    refused(
        "PERSON_LOST",
        *(check_step, village(), village_2025()),
        happened(BIRTH, DEATH, ("birth", 10, 5)),
    )


# Three people through 2026 and 2027, each good and with one cell changed.
def three(year, **cells_of_12):
    out = village(year)
    out = out[out["person_id"].isin([4, 5, 7])]
    out["person_id"] = out["person_id"].map({4: 11, 5: 12, 7: 13})
    out["claimed"] = out["person_id"] == 11
    out = out.reset_index(drop=True)
    return changed(out, 12, **cells_of_12)


def test_pay_is_known_and_not_below_0():
    for good in (0.0, 0.01, 50_000.0):
        check(three(2026, earnings=good), 2026)
    for wrong in (float("nan"), float("inf")):
        message = refused(
            "EARNINGS_MISSING", check, three(2026, earnings=wrong), 2026
        )
        assert message.endswith("EARNINGS_MISSING in 1 row(s)")
    for wrong in (-0.01, -500.0, float("-inf")):
        message = refused(
            "EARNINGS_NEGATIVE", check, three(2026, earnings=wrong), 2026
        )
        assert message.endswith("EARNINGS_NEGATIVE in 1 row(s)")


def test_a_run_that_knows_nobodys_pay_leaves_the_group_out():
    unknown = three(2026).drop(columns="earnings")
    groups = [group for group in STAGE_1 if group != "pay"]
    check(unknown, 2026, groups=groups)
    refused("WRONG_COLUMNS", check, unknown, 2026)


SEPARATED = {"marital_status": "married", "no_link_reason": "separated"}
DIVORCED = {"marital_status": "divorced"}


@pytest.mark.parametrize(
    ("was", "events", "good"),
    [
        (SEPARATED, [("divorce", 12, None)], DIVORCED),
        (SEPARATED, [], SEPARATED),
        (
            SEPARATED,
            [("partner_death", 12, None)],
            {"marital_status": "widowed", "widowhood_year": 2027},
        ),
        (DIVORCED, [], DIVORCED),
        ({"marital_status": "widowed"}, [], {"marital_status": "widowed"}),
    ],
)
def test_nobody_goes_back_to_never_married(was, events, good):
    before = three(2026, **was)
    check(before, 2026)
    check(three(2027, **good), 2027)
    events = happened(*events, year=2027)
    check_step(before, three(2027, **good), events)
    after = three(2027, marital_status="never_married")
    check(after, 2027)
    refused("MARITAL_BACKWARDS", check_step, before, after, events)


@pytest.mark.parametrize("kind", ["birth", "arrival"])
def test_nobody_comes_twice(kind):
    before, after = three(2026), three(2027)
    # Number 12 was there the year before.
    check_step(before, after, happened(("award", 12, None), year=2027))
    message = refused(
        "CAME_TWICE",
        *(check_step, before, after),
        happened((kind, 12, None), year=2027),
    )
    assert message == "CAME_TWICE: CAME_TWICE in 1 row(s)"
    # Number 12 is new, and comes by two events.
    before = before[before["person_id"] != 12]
    after = changed(after, 12, entry_kind="immigrant_cohort")
    if kind == "birth":
        newborn = {"entry_kind": "maternal_birth", "birth_year": 2027}
        after = changed(after, 12, **newborn, age=0)
    for second, code in (("award", None), (kind, 1), ("arrival", 1)):
        events = happened((kind, 12, None), (second, 12, None), year=2027)
        if code is None:
            check_step(before, after, events)
        else:
            refused("CAME_TWICE", check_step, before, after, events)


def test_first_links_of_the_already_married_are_counted():
    alone = {"marital_status": "married", "no_link_reason": "link_missing"}
    before = changed(three(2026, **alone), 13, **alone)
    linked = changed(before, 12, spouse_person_id=13, no_link_reason=None)
    linked = changed(linked, 13, spouse_person_id=12, no_link_reason=None)
    after = linked.assign(year=2027, age=linked["age"] + 1)
    check(before, 2026)
    check(after, 2027)
    nothing = happened(year=2027)
    # Each of the two gets a first link.
    assert check_step(before, after, nothing) == 2
    # A link that stays isn't a first one, and a wedding explains a link.
    later = after.assign(year=2028, age=after["age"] + 1)
    assert check_step(after, later, happened(year=2028)) == 0
    wed = happened(("divorce", 12, None), ("wedding", 12, 13), year=2027)
    assert check_step(before, after, wed) == 0
    # With only one of them there before, only that one counts.
    came = happened(("arrival", 13, None), ("wedding", 13, 12), year=2027)
    one = before[before["person_id"] != 13]
    after = changed(after, 13, entry_kind="immigrant_cohort")
    assert check_step(one, after, came) == 0
    came = happened(("arrival", 13, None), year=2027)
    assert check_step(one, after, came) == 1
    assert check_step(three(2026), three(2027), nothing) == 0


def couple(roster, one, other):
    out = changed(
        roster, one, marital_status="married", spouse_person_id=other
    )
    return changed(out, other, marital_status="married", spouse_person_id=one)


def test_weddings_and_divorces():
    before = village()
    events = [BIRTH, DEATH, ("wedding", 8, 4)]
    check_step(before, couple(village_2025(), 4, 8), happened(*events))
    # Number 1 marries again in the year of the death.
    again = changed(couple(village_2025(), 1, 8), 1, widowhood_year=NONE)
    events = [BIRTH, DEATH, ("wedding", 1, 8)]
    check(again, 2025)
    check_step(before, again, happened(*events))
    # The wedding was with somebody else, or with nobody.
    for wrong in ([("wedding", 1, 7)], []):
        refused(
            "MARRIED_WITHOUT_AN_EVENT" if wrong else "DEATH_WITHOUT_A_WIDOW",
            *(check_step, before, again),
            happened(BIRTH, DEATH, *wrong),
        )
    # A former husband's death leaves no widow.
    apart = changed(
        village_2025(),
        1,
        marital_status="divorced",
        widowhood_year=NONE,
        late_spouse_person_id=NONE,
    )
    check_step(before, apart, happened(BIRTH, DEATH, ("divorce", 2, 1)))


def test_somebody_marries_and_is_widowed_in_the_same_year():
    before = village()
    after = village_2025()
    after = changed(
        after[after["person_id"] != 7], 8, marital_status="widowed"
    )
    after = changed(after, 8, widowhood_year=2025, late_spouse_person_id=7)
    check(after, 2025)
    events = [BIRTH, DEATH, ("wedding", 7, 8), ("death", 7, None)]
    check_step(before, after, happened(*events))
    still = changed(after, 8, marital_status="married", widowhood_year=NONE)
    still = changed(still, 8, no_link_reason="link_missing")
    refused(
        "DEATH_WITHOUT_A_WIDOW", check_step, before, still, happened(*events)
    )


# A table of the projection from 2024, and the facts that it lacks.
FROM_2024 = {
    "person_id": "int64",
    "year": "int64",
    "birth_year": "int64",
    "age": "int64",
    "sex": "text",
    "weight": "float64",
    "household_id": "int64",
    "source_year": "int64",
    "support_clone_index": "int64",
    "marital_status": "text",
    "spouse_person_id": "Int64",
    "no_link_reason": "text?",
    "partner_died_year": "Int64",
    "late_spouse_person_id": "Int64",
    **ROSTER["disability"],
    "monthly_retirement": "float64",
    "earnings": "float64",
}


def three_people():
    table = pd.DataFrame(
        [
            (11, 2025, 1955, 70, "female", 100.5, 1, 2023, 0, "widowed"),
            (12, 2025, 1962, 63, "male", 200.0, 2, 2023, 1, "married"),
            (13, 2025, 2012, 13, "male", 200.0, 2, 2022, 0, "never_married"),
        ],
        columns=list(FROM_2024)[:10],
    ).reindex(columns=list(FROM_2024))
    table = table.astype({"no_link_reason": "object"})
    table["partner_died_year"] = [2025, None, None]
    table["late_spouse_person_id"] = [14, None, None]
    table["no_link_reason"] = [None, "separated", None]
    table["di_entitled"] = [False, True, False]
    table["di_converted"], table["di_event"] = False, "none"
    table["di_award_year"] = [None, 2020, None]
    table["monthly_retirement"], table["earnings"] = 1000.0, 5.0
    facts = rows(
        "facts",
        (11, 7, 2, False, "a", None, None, None, None, "file", 744, False, 0),
        (12, 2, 28, True, "b", *[None] * 2, 2019, 57, "drawn", 756, None, 1.5),
        (13, 1, 1, False, None, 12, None, *[None] * 5, 0),
        (14, 1, 1, False, None, *[None] * 7, 0),
    )
    return typed(table, FROM_2024), facts


def test_the_roster_from_2024():
    table, facts = three_people()
    roster = roster_from_2024(table, facts)
    check(roster, 2025)
    assert list(roster) == list(COLUMNS)
    got = roster.astype("object").where(roster.notna(), None)
    got = got.set_index("person_id")
    asked = {
        "widowhood_year": [2025, None, None],
        "late_spouse_person_id": [14, None, None],
        "di_award_year": [None, 2020, None],
        "di_award_age": [None, 58, None],
        "claim_plan": ["file", "drawn", None],
        "claim_year": [2017, 2025, None],
        "claimed": [True, False, False],
        "parent_person_id": [None, None, 12],
        "source_person_id": ["a", "b", None],
        "source_year": [2023, 2023, 2022],
        "earnings": [0, 1.5, 0],
        "entry_kind": ["incumbent"] * 3,
        "birth_day": [2, 28, 1],
    }
    for name, cells in asked.items():
        assert got[name].to_list() == cells, name


def test_shuffled_rows_give_the_same_people():
    table, facts = three_people()
    expected = roster_from_2024(table, facts)
    for seed in range(5):
        again = roster_from_2024(
            table.sample(frac=1, random_state=seed),
            facts.sample(frac=1, random_state=seed + 1),
        )
        pd.testing.assert_frame_equal(again, expected)


def test_the_callers_tables_stay_as_they_are():
    table, facts = three_people()
    copies = table.copy(), facts.copy()
    roster = roster_from_2024(table, facts)
    roster.loc[:, "weight"] = 1.0
    roster.loc[:, "source_person_id"] = "z"
    before, after = village(), village_2025()
    events = happened(BIRTH, DEATH)
    more = before.copy(), after.copy(), events.copy()
    check(before)
    check_step(before, after, events)
    for now, then in zip(
        (table, facts, before, after, events), copies + more, strict=True
    ):
        pd.testing.assert_frame_equal(now, then)


def test_what_a_roster_from_2024_needs():
    table, facts = three_people()
    message = refused("FACTS_MISSING", roster_from_2024, table, facts[1:])
    assert "in 1 row(s)" in message
    wrong = table.drop(columns="partner_died_year")
    refused("WRONG_COLUMNS", roster_from_2024, wrong, facts)
    refused("WRONG_COLUMNS", roster_from_2024, table, facts.assign(more=1))
    refused(
        "REPEATED_PERSON", roster_from_2024, pd.concat([table, table]), facts
    )
    facts.loc[facts["person_id"] == 12, "birth_day"] = 30
    refused("NOT_A_BIRTH_DATE", roster_from_2024, table, facts)


# What a first outside reading found: beside each refusal stands the nearest
# good table.
def widow_of_2(**cells):
    return changed(village_2025(), 1, **cells)


@pytest.mark.parametrize("year", [None, NONE, 2024, 2023])
def test_whoever_is_widowed_this_year_has_this_year(year):
    good, events = village_2025(), happened(BIRTH, DEATH)
    check_step(village(), good, events)
    wrong = widow_of_2(widowhood_year=year)
    check(wrong, 2025)
    message = refused(
        "WIDOWHOOD_DISAGREES", check_step, village(), wrong, events
    )
    assert message.endswith("WIDOWHOOD_DISAGREES in 1 row(s)")
    # The same for a partner without a row.
    events = happened(BIRTH, DEATH, ("partner_death", 3, None))
    three = changed(good, 3, **WIDOWED_3, widowhood_year=2025)
    check_step(village(), three, events)
    wrong = changed(three, 3, widowhood_year=year)
    refused("WIDOWHOOD_DISAGREES", check_step, village(), wrong, events)


@pytest.mark.parametrize(
    ("before", "after", "good"),
    [
        (NONE, NONE, True),
        (2019, 2019, True),
        (2019, NONE, False),
        (2019, 2020, False),
        (NONE, 2019, False),
        (2019, 2025, False),
    ],
)
def test_a_widow_keeps_her_year(before, after, good):
    # Number 4 was a widow before; the others don't matter.
    first = changed(village(), 4, widowhood_year=before)
    second = changed(village_2025(), 4, widowhood_year=after)
    check(first)
    check(second, 2025)
    events = happened(BIRTH, DEATH)
    if good:
        check_step(first, second, events)
    else:
        refused("WIDOWHOOD_DISAGREES", check_step, first, second, events)


def test_a_widow_who_is_widowed_again():
    first = changed(village(), 4, widowhood_year=2019)
    events = [BIRTH, DEATH, ("wedding", 8, 4), ("death", 8, None)]
    second = village_2025()[lambda t: t["person_id"] != 8]
    second = changed(second, 4, widowhood_year=2025, late_spouse_person_id=8)
    check_step(first, second, happened(*events))
    kept = changed(second, 4, widowhood_year=2019)
    refused("WIDOWHOOD_DISAGREES", check_step, first, kept, happened(*events))
    # Married again, and a widow at the end of the year without a death.
    kept = changed(village_2025(), 4, widowhood_year=2019)
    events = happened(BIRTH, DEATH, ("wedding", 4, None))
    refused("WIDOWED_WITHOUT_A_DEATH", check_step, first, kept, events)


def test_a_second_marriage_ends_a_widowhood():
    first = changed(village(), 4, widowhood_year=2019)
    wed = happened(BIRTH, DEATH, ("wedding", 8, 4))
    second = couple(village_2025(), 4, 8)
    for year, good in ((NONE, True), (2019, True), (2020, False)):
        after = changed(second, 4, widowhood_year=year)
        check(after, 2025)
        if good:
            check_step(first, after, wed)
        else:
            refused("WIDOWHOOD_DISAGREES", check_step, first, after, wed)
    # Nobody gets a year without having been widowed.
    after = changed(village_2025(), 8, widowhood_year=2019)
    refused(
        "WIDOWHOOD_DISAGREES",
        *(check_step, first, after),
        happened(BIRTH, DEATH),
    )


def newcomer(person=10, **cells):
    """The village in 2025 with an arrival."""
    of_8 = village_2025()[lambda t: t["person_id"] == 8]
    new = of_8.assign(person_id=person, entry_kind="immigrant_cohort")
    return pd.concat([village_2025(), changed(new, person, **cells)])


def test_whoever_arrives_as_a_widow_can_lack_the_year():
    events = [BIRTH, DEATH, ("arrival", 10, None)]
    widowed = {"marital_status": "widowed"}
    for year in (NONE, 2019, 2025):
        after = newcomer(**widowed, widowhood_year=year)
        check(after, 2025)
        check_step(village(), after, happened(*events))
    # But not if the partner died after the arrival.
    more = ("wedding", 10, None), ("partner_death", 10, None)
    events = happened(*events, *more)
    after = newcomer(**widowed, widowhood_year=2025)
    check_step(village(), after, events)
    after = newcomer(**widowed, widowhood_year=NONE)
    refused("WIDOWHOOD_DISAGREES", check_step, village(), after, events)


def test_two_arrive_and_one_of_them_dies():
    came = [("arrival", 10, None), ("arrival", 11, None), ("death", 11, 10)]
    events = happened(BIRTH, DEATH, *came)
    widowed = {"marital_status": "widowed"}
    # Number 11 died this year, and number 14 at some time before.
    for late, year, good in (
        *((11, 2025, True), (11, 2019, False), (11, NONE, False)),
        *((14, 2019, True), (14, NONE, True), (NONE, NONE, True)),
    ):
        cells = {"widowhood_year": year, "late_spouse_person_id": late}
        after = newcomer(**widowed, **cells)
        check(after, 2025)
        if good:
            check_step(village(), after, events)
        else:
            refused(
                "WIDOWHOOD_DISAGREES", check_step, village(), after, events
            )


def step(*events, before=None, after=None):
    before = village() if before is None else before
    after = village_2025() if after is None else after
    return check_step(before, after, happened(BIRTH, DEATH, *events))


def test_nobody_unknown_in_the_events():
    for wrong in (
        *(("wedding", 70, 71), ("wedding", 70, None), ("divorce", 70, 71)),
        *(("divorce", 70, None), ("award", 70, None)),
        *(("recovery", 70, None), ("partner_death", 70, None)),
        *(("birth", 10, 70), ("wedding", 8, 70)),
    ):
        # Whoever is born this year is known, even without a row.
        gone = ("birth", 10, 5), ("death", 10, None)
        more = gone if wrong[0] != "birth" else gone[1:]
        message = refused("UNKNOWN_PERSON", step, *more, wrong)
        assert "UNKNOWN_PERSON in 1 row(s)" in message
        assert "70" not in message
    step(("award", 7, None))
    # Number 2 was there last year alone, 10 came and died, and a partner
    # without a row has no number.
    step(("award", 2, None), ("recovery", 2, None))
    step(("arrival", 10, None), ("award", 10, None), ("death", 10, None))
    step(("wedding", 8, None), ("divorce", 8, None))
    # A dead person whom nobody knows has the code that was there before.
    assert "UNKNOWN" not in refused("LEAVER_NOT_THERE", step, ("death", 70, 5))


def test_the_dollars_of_a_file_amount():
    table = rows("file_amounts", ROWS["file_amounts"])
    for dollars in (0.0, 0.01, 900.0):
        check_rows("file_amounts", table.assign(dollars=dollars))
    endless = float("inf")
    for dollars in (float("nan"), endless, -endless, -0.01, -900.0):
        wrong = table.assign(dollars=dollars)
        message = refused("BAD_AMOUNT", check_rows, "file_amounts", wrong)
        assert message == "BAD_AMOUNT: BAD_AMOUNT (dollars) in 1 row(s)"


@pytest.mark.parametrize(
    ("name", "column"), [("past_pay", "labor"), ("facts", "earnings")]
)
def test_no_pay_without_end(name, column):
    table = rows(name, ROWS[name])
    # The past can be unknown, and a pay below 0 is for a later check.
    for pay in (0.0, 50_000.0, float("nan"), -500.0):
        check_rows(name, table.assign(**{column: pay}))
    for pay, code in (
        (float("inf"), "EARNINGS_MISSING"),
        (float("-inf"), "EARNINGS_NEGATIVE"),
    ):
        wrong = table.assign(**{column: pay})
        message = refused(code, check_rows, name, wrong)
        assert message == f"{code}: {code} in 1 row(s)"
        refused(code, check, village().assign(earnings=pay))


def test_a_pay_below_0_in_the_facts_is_refused_in_the_roster():
    table, facts = three_people()
    roster = roster_from_2024(table, facts.assign(earnings=-500.0))
    refused("EARNINGS_NEGATIVE", check, roster, 2025)


@pytest.mark.parametrize(
    ("of_table", "of_facts", "found"),
    [
        # Born in 1962. The table's year counts, and then that of the facts.
        ((2020, None), (2019, 57), (2020, 58)),
        ((2020, 58), (2019, 57), (2020, 58)),
        ((2020, None), (None, 57), (2020, 58)),
        ((None, None), (2019, 57), (2019, 57)),
        ((None, 58), (2019, None), (2019, 57)),
        ((None, None), (2019, None), (2019, 57)),
        # Only an age is known.
        ((None, 58), (None, 57), (2020, 58)),
        ((None, None), (None, 57), (2019, 57)),
        ((None, None), (None, None), (None, None)),
        # A year and an age that don't fit each other.
        ((2020, 57), (None, None), None),
        ((2020, 59), (2020, 58), None),
        ((None, None), (2020, 57), None),
        ((2020, 58), (2020, 57), None),
    ],
)
def test_the_age_at_an_award_belongs_to_its_year(of_table, of_facts, found):
    names = ("di_award_year", "di_award_age")
    table, facts = three_people()
    table = changed(table, 12, **dict(zip(names, of_table, strict=True)))
    facts = changed(facts, 12, **dict(zip(names, of_facts, strict=True)))
    if found is None:
        wrong = refused("AWARD_AGE_DISAGREES", roster_from_2024, table, facts)
        assert wrong.endswith("AWARD_AGE_DISAGREES in 1 row(s)")
        return
    roster = roster_from_2024(table, facts)
    check(roster, 2025)
    award = roster.set_index("person_id").loc[12, list(names)]
    assert tuple(None if pd.isna(cell) else cell for cell in award) == found


def test_an_award_in_the_roster_has_the_age_of_its_year():
    check(changed(village(), 7, di_award_year=2020, di_award_age=58))
    check(changed(village(), 7, di_award_age=NONE))
    wrong = changed(village(), 7, di_award_year=2020)
    refused("AWARD_AGE_DISAGREES", check, wrong)


def parted(one=1, other=2):
    """The village in 2025 with two people divorced and nobody dead."""
    out = changed(village(2025), one, marital_status="divorced")
    out = changed(out, other, marital_status="divorced")
    out = changed(out, one, spouse_person_id=NONE)
    return changed(out, other, spouse_person_id=NONE)


@pytest.mark.parametrize(
    ("divorces", "good"),
    [
        ([(1, 2)], True),
        ([(2, 1)], True),
        ([(1, 2), (2, 1)], True),
        ([(1, None)], True),
        ([(2, None)], True),
        ([(1, None), (2, None)], True),
        ([(1, 8), (2, 7)], False),
        ([(1, 2), (8, 1)], False),
        ([(1, 2), (3, 8)], False),
        # Number 3 has no link, so nobody knows the spouse.
        ([(1, 2), (3, 7)], False),
    ],
)
def test_a_divorce_ends_the_marriage_that_is_there(divorces, good):
    after = parted()
    check(after, 2025)
    events = happened(*(("divorce", *pair) for pair in divorces))
    if good:
        assert check_step(village(), after, events) == 0
    else:
        message = refused(
            "DIVORCED_FROM_ANOTHER", check_step, village(), after, events
        )
        assert "7" not in message and "8" not in message


def test_nobody_is_divorced_from_himself():
    events = happened(("divorce", 1, 1), ("divorce", 2, 2))
    message = refused("LINK_TO_SELF", check_step, village(), parted(), events)
    assert "(other_person_id) in 2 row(s)" in message


def test_a_divorce_that_names_nobody_is_the_spouses_too():
    # Number 2 says that the marriage goes on, without a link.
    after = parted()
    alone = {"marital_status": "married", "no_link_reason": "link_missing"}
    after = changed(after, 2, **alone)
    check(after, 2025)
    refused(
        "MARRIED_WITHOUT_AN_EVENT",
        *(check_step, village(), after),
        happened(("divorce", 1, None)),
    )


def test_a_divorce_after_a_wedding_of_the_same_year():
    # Numbers 7 and 8 marry and part again.
    wed, part = ("wedding", 7, 8), ("divorce", 8, 7)
    step(wed, part)
    step(("wedding", 7, None), ("wedding", 8, None), part)
    for wrong in (
        [part],
        [("wedding", 7, 4), part],
        # Number 8 can have married anybody, but number 7 didn't marry.
        [("wedding", 8, None), part],
    ):
        after = village_2025()
        if len(wrong) == 2 and wrong[0][2] == 4:
            after = couple(village_2025(), 4, 7)
        refused("DIVORCED_FROM_ANOTHER", step, *wrong, after=after)


def test_two_people_who_arrive_and_part():
    both = pd.concat([newcomer(10), newcomer(11)]).drop_duplicates()
    came = [("arrival", 10, None), ("arrival", 11, None)]
    step(*came, ("divorce", 10, 11), after=both)
    # Whoever was here last year is known not to be the spouse.
    for named in (("divorce", 10, 8), ("divorce", 1, 11)):
        refused("DIVORCED_FROM_ANOTHER", step, *came, named, after=both)


def test_nobody_is_an_own_relative():
    for person, name in (
        *((1, "spouse_person_id"), (4, "late_spouse_person_id")),
        *((6, "parent_person_id"), (6, "second_parent_person_id")),
    ):
        wrong = changed(village(), person, **{name: person})
        message = refused("LINK_TO_SELF", check, wrong)
        assert f"LINK_TO_SELF ({name}) in 1 row(s)" in message


@pytest.mark.parametrize(
    ("name", "own", "other"),
    [
        ("events", "person_id", "other_person_id"),
        ("marriages", "person_id", "spouse_person_id"),
        ("facts", "person_id", "parent_person_id"),
        ("facts", "person_id", "second_parent_person_id"),
        ("people", "person_id", "parent_person_id"),
        ("people", "person_id", "second_parent_person_id"),
        ("places", "worker_id", "person_id"),
        ("closed_rights", "worker_id", "person_id"),
    ],
)
def test_nobody_is_an_own_relative_in_a_table(name, own, other):
    for number, good in ((30, True), (31, False)):
        table = rows(name, ROWS[name]).assign(**{own: 31})
        table[other] = pd.array([number], TABLES[name][other])
        if good:
            check_rows(name, table)
        else:
            message = refused("LINK_TO_SELF", check_rows, name, table)
            assert message.endswith(f"LINK_TO_SELF ({other}) in 1 row(s)")


def test_a_late_spouse_has_no_row():
    # Number 14 isn't there, and number 8 is.
    check(changed(village(), 4, late_spouse_person_id=14))
    wrong = changed(village(), 4, late_spouse_person_id=8)
    message = refused("LATE_SPOUSE_LIVES", check, wrong)
    assert message.endswith("LATE_SPOUSE_LIVES in 1 row(s)")


@pytest.mark.parametrize("late", [None, NONE, 14])
def test_the_late_spouse_is_the_one_who_died(late):
    step()
    wrong = widow_of_2(late_spouse_person_id=late)
    check(wrong, 2025)
    message = refused("LATE_SPOUSE_DISAGREES", step, after=wrong)
    assert message.endswith("LATE_SPOUSE_DISAGREES in 1 row(s)")


def test_a_late_spouse_without_a_row_stays_missing():
    three = {**WIDOWED_3, "widowhood_year": 2025}
    died = ("partner_death", 3, None)
    step(died, after=changed(village_2025(), 3, **three))
    for late in (2, 14):
        wrong = changed(village_2025(), 3, **three, late_spouse_person_id=late)
        refused("LATE_SPOUSE_DISAGREES", step, died, after=wrong)


def test_the_last_of_two_who_died():
    # Number 2 dies, number 1 marries number 8, and 8 dies too.
    events = [("wedding", 1, 8), ("death", 8, None)]
    after = village_2025()[lambda t: t["person_id"] != 8]
    step(*events, after=changed(after, 1, late_spouse_person_id=8))
    refused("LATE_SPOUSE_DISAGREES", step, *events, after=after)
    # Now the second one had no row.
    events = [("wedding", 1, None), ("partner_death", 1, None)]
    step(*events, after=widow_of_2(late_spouse_person_id=NONE))
    refused("LATE_SPOUSE_DISAGREES", step, *events)


def test_a_late_spouse_stays():
    before = changed(village(), 4, late_spouse_person_id=14)
    after = changed(village_2025(), 4, late_spouse_person_id=14)
    step(before=before, after=after)
    for one, other in ((before, village_2025()), (village(), after)):
        refused("LATE_SPOUSE_DISAGREES", step, before=one, after=other)
    # Nobody else gets one, but a new marriage can end it.
    wrong = changed(village_2025(), 8, late_spouse_person_id=14)
    refused("LATE_SPOUSE_DISAGREES", step, after=wrong)
    for late in (14, NONE):
        wed = couple(changed(after, 4, late_spouse_person_id=late), 4, 8)
        step(("wedding", 4, 8), before=before, after=wed)


CONVERTED = {
    **{"di_entitled": False, "di_converted": True, "di_event": "conversion"},
    "di_conversion_year": 2024,
}


@pytest.mark.parametrize(
    ("cells", "good"),
    [
        (CONVERTED, True),
        # The engine's flag is for one year, and the year stays.
        ({"di_converted": False, "di_event": "none"}, None),
        # An opening row has the year without the flag.
        ({"di_converted": False, "di_event": "opening"}, True),
        ({"di_converted": False, "di_event": "none"}, False),
        ({"di_conversion_year": NONE}, False),
        ({"di_conversion_year": 2023}, False),
        ({"di_conversion_year": 2025}, False),
        ({"di_event": "none"}, False),
        ({"di_event": "opening"}, False),
        ({"di_converted": False}, False),
        ({"di_entitled": True}, False),
        (
            {"di_conversion_year": 2025, "di_converted": False}
            | {"di_event": "none"},
            False,
        ),
        (
            {"di_conversion_year": NONE, "di_converted": False},
            False,
        ),
    ],
)
def test_a_conversion_hangs_together(cells, good):
    if good is None:
        cells, good = {**cells, "di_conversion_year": 2023}, True
    roster = changed(village(), 7, **{**CONVERTED, **cells})
    if good:
        check(roster)
        # No plan counts for somebody converted, not even one that has come.
        when = {"claim_age_months": 744, "claim_year": 2024}
        check(changed(roster, 7, **when))
        claimed = changed(roster, 7, **when, claimed=True)
        refused("CLAIMED_DISAGREES", check, claimed)
    else:
        message = refused("CONVERSION_DISAGREES", check, roster)
        assert message.endswith("CONVERSION_DISAGREES in 1 row(s)")


def test_the_disability_columns_that_the_engine_writes():
    # Made-up rates: everybody who can be is awarded, and recovers a year
    # later. The full retirement age is 63 here, so that number 7 converts in
    # 2025. Number 4 converted in the opening year.
    def surely(age, sex, **_):
        return np.ones(len(age))

    spec = SimpleNamespace(
        validate_age_column=True,
        min_award_age=18,
        assumed_birth_month=7,
        termination_basis="attained_age",
    )
    rules = {
        "rates": SimpleNamespace(
            spec=spec,
            incidence_probability=surely,
            recovery_probability=surely,
        ),
        "fra_schedule": lambda born: 756,
    }
    names = list(ROSTER["disability"])
    who = ["person_id", "year", "birth_year", "birth_month", "age", "sex"]
    first = changed(village(), 4, di_conversion_year=2024)
    asked = [*who, "di_entitled", "di_award_year", "di_conversion_year"]
    state = prepare_opening_di_state(first[asked], **rules)
    seen = {}
    for year in (2024, 2025, 2026):
        if year > 2024:
            state = state.assign(year=year, age=year - state["birth_year"])
            context = SimpleNamespace(year=year, rng_registry=None)
            random_numbers = np.random.default_rng(1)
            state = apply_di_entitlement(
                state, context, random_numbers, **rules
            )
        roster = changed(village(year), 4, claimed=False)
        roster = typed(roster.assign(**{n: state[n] for n in names}))
        check(roster, year)
        seen[year] = dict(
            zip(roster["person_id"], roster["di_event"], strict=True)
        )
    assert set(seen[2024].values()) == {"opening"}
    assert (seen[2025][7], seen[2025][5]) == ("conversion", "award")
    assert (seen[2026][7], seen[2026][5]) == ("none", "recovery")


@pytest.mark.parametrize(
    ("born", "good"),
    [
        ((1954, 12, 31), True),
        # On 31 December 2024 whoever is born on 1 January 1955 is 70.
        ((1955, 1, 1), True),
        ((1955, 1, 2), False),
        ((1955, 2, 1), False),
        ((1990, 6, 2), False),
    ],
)
def test_never_is_a_plan_for_people_of_70(born, good):
    names = ("birth_year", "birth_month", "birth_day")
    cells = dict(zip(names, born, strict=True))
    roster = changed(village(), 8, **cells, age=2024 - born[0])
    if good:
        check(roster)
    else:
        message = refused("PLAN_DISAGREES", check, roster)
        assert message.endswith("PLAN_DISAGREES in 1 row(s)")
    # Without a month left there's no age to reach.
    check(changed(roster, 8, claim_plan="no_month_left"))


def test_a_newborn_has_no_plan():
    for cells in (
        *({"claim_plan": plan} for plan in WORDS["roster"]["claim_plan"]),
        {"claim_plan": "drawn", "claim_age_months": 744, "claim_year": 2087},
        *({"claim_at_fra": True}, {"claim_at_fra": False}),
    ):
        wrong = changed(village_2025(), 9, **cells)
        code = "PLAN_DISAGREES"
        if cells == {"claim_plan": "drawn"}:
            code = "DRAWN_PLAN_WITHOUT_MONTH"
        message = refused(code, check, wrong, 2025)
        assert "PLAN_DISAGREES in 1 row(s)" in message
    # A year later the plan can be there.
    child = {"claim_plan": "drawn", "claim_age_months": 744}
    child |= {"claim_year": 2086, "birth_year": 2024, "age": 1}
    check(changed(village_2025(), 9, **child), 2025)


@pytest.mark.parametrize(
    ("kind", "cells", "good"),
    [
        ("birth", {}, True),
        ("birth", {"entry_kind": "immigrant_cohort"}, False),
        ("birth", {"entry_kind": "incumbent"}, False),
        ("birth", {"birth_year": 2024, "age": 1}, False),
        # A child of 15 who arrives isn't born this year.
        (
            "birth",
            {"entry_kind": "immigrant_cohort", "birth_year": 2010, "age": 15},
            False,
        ),
        (
            "arrival",
            {"entry_kind": "immigrant_cohort", "birth_year": 2010, "age": 15},
            True,
        ),
        ("arrival", {"entry_kind": "immigrant_cohort"}, True),
        ("arrival", {}, False),
        ("arrival", {"entry_kind": "incumbent"}, False),
    ],
)
def test_a_birth_is_a_birth(kind, cells, good):
    after = changed(village_2025(), 9, **cells)
    check(after, 2025)
    events = happened((kind, 9, None), DEATH)
    if good:
        check_step(village(), after, events)
    else:
        message = refused(
            "ENTRY_DISAGREES", check_step, village(), after, events
        )
        assert message.endswith("ENTRY_DISAGREES in 1 row(s)")


def test_an_index_with_the_name_of_a_column():
    table, facts = three_people()
    expected = roster_from_2024(table, facts)
    before, after, events = village(), village_2025(), happened(BIRTH, DEATH)

    def named(one):
        return one.set_index("person_id", drop=False)

    copies = [named(one) for one in (table, facts, before, after, events)]
    for one, other in (
        *((copies[0], facts), (table, copies[1])),
        (copies[0], copies[1]),
    ):
        got = roster_from_2024(one, other)
        pd.testing.assert_frame_equal(got, expected)
    check(copies[2])
    refused("WRONG_AGE", check, changed(copies[2], 5, age=35))
    check_step(*copies[2:])
    refused("PERSON_LOST", check_step, copies[2], copies[3], events[:1])
    for name in TABLES:
        good = rows(name, ROWS[name])
        for label in TABLES[name]:
            check_rows(name, good.set_index(label, drop=False))
        if KEYS[name]:
            twice = pd.concat([good, good]).set_index(
                list(KEYS[name]), drop=False
            )
            refused("REPEATED_KEY", check_rows, name, twice)
    # The caller's tables keep their labels.
    then = [named(one) for one in (table, facts, before, after, events)]
    for one, other in zip(copies, then, strict=True):
        pd.testing.assert_frame_equal(one, other)


def test_a_table_in_the_place_of_something_else_is_not_printed():
    # A message ends up in a log. 100006 is a made-up number of a person.
    table = with_cells("homes", person_id=100_006, household_id=100_006)
    wide = pd.DataFrame({"p100006": ["100006"], 100_006: ["a100006"]})
    good, events = village(), happened(BIRTH, DEATH)
    for wrong in (
        *(table, wide, table["person_id"], table.to_numpy(), wide["p100006"]),
        *(wide["p100006"].array, pd.Index(["a100006"]), "a100006"),
        *(["a100006"], ("core", "a100006"), ("core", table), {100_006: 1}),
    ):
        for code, function, *arguments in (
            ("UNKNOWN_TABLE", check_rows, wrong, table),
            ("UNKNOWN_TABLE", empty_rows, wrong),
            (None, check_rows, "homes", wrong),
            ("NOT_A_WHOLE_NUMBER", check, good, wrong),
            ("UNKNOWN_GROUP", check, good, 2024, wrong),
            (None, check, wrong),
            (None, check_step, wrong, good, events),
            (None, check_step, good, wrong, events),
            (None, check_step, good, good, wrong),
            (None, roster_from_2024, wrong, three_people()[1]),
            (None, roster_from_2024, three_people()[0], wrong),
        ):
            if wrong is table and code is None and function is check_rows:
                continue
            with pytest.raises(JoinedRunError) as caught:
                function(*arguments)
            assert "100006" not in str(caught.value), function
            assert code in (None, caught.value.code)


def test_what_a_message_about_groups_says():
    message = refused("UNKNOWN_GROUP", check, village(), groups=("core", 7, 8))
    assert message == (
        "UNKNOWN_GROUP: 2 of 3 are no groups (int); there are core, "
        "marriage, parents, disability, claims, pay, pay_memory"
    )
    cells = pd.Series(["core"])
    for wrong in (cells, cells.to_numpy(), pd.Index(cells), cells.to_frame()):
        message = refused("UNKNOWN_GROUP", check, village(), groups=wrong)
        assert message.endswith(f"needed, not {type(wrong).__name__}")


# What a second outside reading found.
TURNED = {**CONVERTED, "di_conversion_year": 2025}


def without_disability(roster):
    return roster.drop(columns=list(ROSTER["disability"]))


def test_a_conversion_is_an_event():
    turned, event = ("conversion", 7, None), "CONVERSION_DISAGREES"
    after = changed(village_2025(), 7, **TURNED)
    check(after, 2025)
    assert step(turned, after=after) == 0
    # Somebody unknown has the code of any other event, and only that.
    message = refused("UNKNOWN_PERSON", step, ("conversion", 70, None))
    assert message.endswith("UNKNOWN_PERSON in 1 row(s)")
    # Number 7's row doesn't convert, number 8 wasn't disabled, number 10
    # wasn't there, and nobody converts twice.
    refused(event, step, turned)
    refused(event, step, ("conversion", 8, None))
    both = changed(after, 8, **TURNED, claim_plan=None)
    message = refused(event, step, turned, ("conversion", 8, None), after=both)
    assert message.endswith("CONVERSION_DISAGREES in 1 row(s)")
    came = [("arrival", 10, None), ("conversion", 10, None)]
    refused(event, step, *came, after=newcomer(**TURNED))
    refused(event, step, turned, turned, after=after)
    # Whoever dies after the conversion has no row.
    gone = village_2025()[lambda t: t["person_id"] != 7]
    step(turned, ("death", 7, None), after=gone)
    gone = village_2025()[lambda t: t["person_id"] != 8]
    died = [("conversion", 8, None), ("death", 8, None)]
    refused(event, step, *died, after=gone)


def test_a_conversion_in_a_row_needs_an_entitlement():
    # As for an award, nobody asks a row for its event.
    step(after=changed(village_2025(), 7, **TURNED))
    wrong = changed(village_2025(), 8, **TURNED, claim_plan=None)
    check(wrong, 2025)
    message = refused("CONVERSION_DISAGREES", step, after=wrong)
    assert message.endswith("CONVERSION_DISAGREES in 1 row(s)")


def test_a_conversion_needs_the_disability_columns():
    before, after = village(), village_2025()
    less = [without_disability(roster) for roster in (before, after)]
    step(before=less[0], after=less[1])
    turned = ("conversion", 7, None)
    for one, other, more in (
        *((before, less[1], []), (less[0], after, [])),
        (*less, [turned]),
    ):
        refused("WRONG_COLUMNS", step, *more, before=one, after=other)


@pytest.mark.parametrize(
    ("person", "was", "now", "good"),
    [
        *((7, 2024, 2024, True), (7, 2024, NONE, False)),
        *((7, 2024, 2023, False), (7, 2024, 2025, False)),
        *((8, 2020, 2020, True), (8, 2020, 2021, False)),
        # Nobody has converted in a year of the past without a word then.
        *((8, NONE, NONE, True), (8, NONE, 2020, False)),
    ],
)
def test_the_year_of_a_conversion_stays(person, was, now, good):
    def cells(year, when):
        flag = when is not NONE and when == year
        return {
            **{"di_entitled": False, "di_conversion_year": when},
            **{"di_converted": flag},
            "di_event": "conversion" if flag else "none",
        }

    before = changed(village(), person, **cells(2024, was))
    after = changed(village_2025(), person, **cells(2025, now))
    if now is NONE and person == 7:
        # Without the year the drawn plan of 2025 counts.
        after = changed(after, person, claimed=True)
    check(before)
    check(after, 2025)
    if good:
        step(before=before, after=after)
    else:
        message = refused(
            "CONVERSION_CHANGED", step, before=before, after=after
        )
        assert message.endswith("CONVERSION_CHANGED in 1 row(s)")


ENDING = "ENDING_WITHOUT_A_MARRIAGE"


def test_one_wedding_supports_one_divorce():
    after = changed(village_2025(), 5, marital_status="divorced")
    check(after, 2025)
    wed = [("wedding", who, None) for who in (5, 7, 8)]
    parts = [("divorce", 7, 5), ("divorce", 7, 8)]
    for events in (wed + parts, parts[::-1] + wed[::-1]):
        message = refused(ENDING, step, *events, after=after)
        assert message == f"{ENDING}: {ENDING} in 1 row(s)"
    # Told by the others it's the same.
    turned = [("divorce", 5, 7), ("divorce", 8, 7)]
    refused(ENDING, step, *wed, *turned, after=after)
    # Number 7's second wedding is what was missing.
    more = [*wed, ("wedding", 7, None)]
    assert step(*more, *parts, after=after) == 0
    named = [("wedding", 7, 5), ("wedding", 8, 7)]
    assert step(*named, *parts, after=after) == 0


def test_a_wedding_or_a_divorce_that_both_tell_counts_once():
    wed = [("wedding", 7, 8), ("wedding", 8, 7)]
    part = [("divorce", 7, 8), ("divorce", 8, 7)]
    step(*wed, *part)
    step(wed[0], *part)
    # The second divorce of the two has no wedding.
    refused(ENDING, step, *wed, *part, part[0])
    refused(ENDING, step, *wed, part[0], ("divorce", 7, None))
    # Number 8 can mean the one that number 7 has told.
    step(*wed, part[0], ("divorce", 8, None))
    step(*wed, *wed, *part, *part)
    # Number 2 doesn't name number 1, but has only this marriage.
    for told in ([(1, 2), (2, None)], [(2, 1), (1, None)]):
        events = happened(*(("divorce", *pair) for pair in told))
        check_step(village(), parted(), events)
    twice = happened(("divorce", 1, None), ("divorce", 1, None))
    refused(ENDING, check_step, village(), parted(), twice)


@pytest.mark.parametrize(
    ("person", "at_the_start"), [(5, 0), (8, 0), (4, 0), (3, 1)]
)
def test_as_many_endings_as_marriages(person, at_the_start):
    # Nobody is named. Number 3 was married to somebody without a row.
    for weddings in range(3):
        for divorces in range(3):
            for deaths in range(3):
                events = [
                    *[("wedding", person, None)] * weddings,
                    *[("divorce", person, None)] * divorces,
                    *[("partner_death", person, None)] * deaths,
                ]
                code = None
                try:
                    step(*events)
                except JoinedRunError as error:
                    code = error.code
                too_many = divorces + deaths > weddings + at_the_start
                assert (code == ENDING) == too_many, events


def test_a_wedding_that_a_divorce_ended_supports_no_marriage():
    after = couple(village_2025(), 7, 8)
    wed, part = ("wedding", 7, 8), ("divorce", 7, 8)
    assert step(wed, after=after) == 0
    refused("MARRIED_WITHOUT_AN_EVENT", step, wed, part, after=after)
    assert step(wed, part, wed, after=after) == 0


def apart(**cells):
    """The village in 2025; number 1 was divorced before number 2 died."""
    gone = {"marital_status": "divorced", "widowhood_year": NONE}
    gone |= {"late_spouse_person_id": NONE}
    return changed(village_2025(), 1, **{**gone, **cells})


@pytest.mark.parametrize("divorce", [(1, 2), (2, 1), (1, None), (2, None)])
def test_divorced_first_and_then_the_former_spouse_dies(divorce):
    part = ("divorce", *divorce)
    assert step(part, after=apart()) == 0
    message = refused("WIDOWED_WITHOUT_A_DEATH", step, part)
    assert message.endswith("WIDOWED_WITHOUT_A_DEATH in 1 row(s)")
    # The former spouse is no late one either.
    wrong = apart(late_spouse_person_id=2)
    check(wrong, 2025)
    refused("LATE_SPOUSE_DISAGREES", step, part, after=wrong)
    # A new marriage that a death ended makes a widow, of the new spouse.
    wed = ("wedding", 1, 8), ("death", 8, None)
    after = village_2025()[lambda t: t["person_id"] != 8]
    right = changed(after, 1, late_spouse_person_id=8)
    assert step(part, *wed, after=right) == 0
    refused("LATE_SPOUSE_DISAGREES", step, part, *wed, after=after)
    # The two married once more.
    assert step(part, ("wedding", 2, 1)) == 0


def test_a_divorce_after_a_death_and_a_wedding():
    # Number 2 dies, and number 1 marries number 8 and is divorced.
    events = [("wedding", 1, 8), ("divorce", 8, 1)]
    assert step(*events, after=apart()) == 0
    assert step(*events, after=apart(late_spouse_person_id=2)) == 0
    refused("WIDOWED_WITHOUT_A_DEATH", step, *events)


def test_a_partners_death_without_a_wedding():
    died = ("partner_death", 1, None)
    missing = widow_of_2(late_spouse_person_id=NONE)
    # Number 2 is the only spouse, so it's the same death.
    assert step(died) == 0
    refused("LATE_SPOUSE_DISAGREES", step, died, after=missing)
    refused(ENDING, step, died, died)
    # With a wedding of its own it's another one.
    wed = ("wedding", 1, None)
    assert step(died, wed, after=missing) == 0
    refused("LATE_SPOUSE_DISAGREES", step, died, wed)
    # Number 2 was no longer the spouse.
    refused(ENDING, step, died, ("divorce", 1, 2), after=apart())


def test_a_partners_death_beside_a_spouse_who_lives():
    # Numbers 1 and 2 stay married, whatever number 1's row says.
    both, died = village(2025), happened(("partner_death", 1, None))
    check_step(village(), both, happened())
    refused(ENDING, check_step, village(), both, died)
    alone = changed(both, 1, **WIDOWED_3, spouse_person_id=NONE)
    alone = changed(alone, 1, widowhood_year=2025)
    alone = changed(alone, 2, spouse_person_id=NONE, no_link_reason="abroad")
    check(alone, 2025)
    refused(ENDING, check_step, village(), alone, died)
    # Number 2 has left and has no row any more.
    left = alone[alone["person_id"] != 2]
    events = [("departure", 2, None), ("partner_death", 1, None)]
    assert check_step(village(), left, happened(*events)) == 0
    wrong = changed(left, 1, late_spouse_person_id=2)
    refused(
        "LATE_SPOUSE_DISAGREES",
        *(check_step, village(), wrong, happened(*events)),
    )


def bereaved_newcomer(**cells):
    """Number 10 has arrived, and number 8 has died."""
    after = newcomer(**cells)
    return after[after["person_id"] != 8]


WIDOW_OF_8 = {
    **{"marital_status": "widowed", "widowhood_year": 2025},
    "late_spouse_person_id": 8,
}
ARRIVED = [("arrival", 10, None), ("wedding", 10, 8), ("death", 8, None)]


@pytest.mark.parametrize(
    ("cells", "code"),
    [
        (WIDOW_OF_8, None),
        ({}, "DEATH_WITHOUT_A_WIDOW"),
        ({"marital_status": "never_married"}, "DEATH_WITHOUT_A_WIDOW"),
        (
            {"marital_status": "married", "no_link_reason": "abroad"},
            "DEATH_WITHOUT_A_WIDOW",
        ),
        ({**WIDOW_OF_8, "widowhood_year": 2024}, "WIDOWHOOD_DISAGREES"),
        ({**WIDOW_OF_8, "widowhood_year": NONE}, "WIDOWHOOD_DISAGREES"),
        (
            {**WIDOW_OF_8, "late_spouse_person_id": 2},
            "LATE_SPOUSE_DISAGREES",
        ),
        (
            {**WIDOW_OF_8, "late_spouse_person_id": NONE},
            "LATE_SPOUSE_DISAGREES",
        ),
    ],
)
def test_whoever_arrives_and_marries_can_be_widowed(cells, code):
    after = bereaved_newcomer(**cells)
    check(after, 2025)
    # Number 3's divorce changes nothing about it.
    alone = {"marital_status": "divorced", "no_link_reason": None}
    for more, roster in (
        ([], after),
        ([("divorce", 3, None)], changed(after, 3, **alone)),
    ):
        check(roster, 2025)
        if code is None:
            assert step(*ARRIVED, *more, after=roster) == 0
        else:
            message = refused(code, step, *ARRIVED, *more, after=roster)
            assert message.endswith(f"{code} in 1 row(s)")
    # Number 3 needs the divorce, and number 10's marriage doesn't lend one.
    if code != "DEATH_WITHOUT_A_WIDOW":
        code = "DIVORCED_WITHOUT_AN_EVENT"
    refused(code, step, *ARRIVED, after=changed(after, 3, **alone))


def test_whoever_arrives_and_marries_somebody_without_a_row():
    came = [("arrival", 10, None), ("wedding", 10, None)]
    died = ("partner_death", 10, None)
    widow = {"marital_status": "widowed", "widowhood_year": 2025}
    married = {"marital_status": "married", "no_link_reason": "abroad"}
    step(*came, died, after=newcomer(**widow))
    for wrong in ({}, married):
        refused(
            *("DEATH_WITHOUT_A_WIDOW", step, *came, died),
            after=newcomer(**wrong),
        )
    step(*came, after=newcomer(**married))
    refused("WIDOWED_WITHOUT_A_DEATH", step, *came, after=newcomer(**widow))


def test_whoever_arrives_was_married_once_at_most():
    came = [("arrival", 10, None), ("arrival", 11, None)]
    both = pd.concat([newcomer(10), newcomer(11)]).drop_duplicates()
    part = ("divorce", 10, 11)
    step(*came, part, after=both)
    refused(ENDING, step, *came, part, ("divorce", 10, None), after=both)
    # Divorced after the arrival, and married again to number 8.
    wed = couple(both, 10, 8)
    step(*came, part, ("wedding", 10, 8), after=wed)
    alone = ("divorce", 10, None)
    step(*came, alone, ("wedding", 10, 8), after=wed)
    married = {"marital_status": "married", "no_link_reason": "abroad"}
    still = changed(both, 10, **married)
    step(*came, after=still)
    refused("MARRIED_WITHOUT_AN_EVENT", step, *came, part, after=still)


def test_whoever_is_born_was_not_married():
    refused(ENDING, step, ("divorce", 9, None))
    refused(ENDING, step, ("partner_death", 9, None))


def test_the_late_spouse_of_whoever_arrives():
    came = ("arrival", 10, None)
    # Number 2 was married to number 1 until the end.
    wrong = newcomer(**{**WIDOW_OF_8, "late_spouse_person_id": 2})
    check(wrong, 2025)
    refused("LATE_SPOUSE_DISAGREES", step, came, after=wrong)
    # Number 8 was divorced, so there would have been a wedding.
    after = bereaved_newcomer(**WIDOW_OF_8)
    events = [came, ("death", 8, None)]
    refused("LATE_SPOUSE_DISAGREES", step, *events, after=after)
    # Nobody knew the spouse of number 8.
    married = {"marital_status": "married", "no_link_reason": "abroad"}
    step(*events, before=changed(village(), 8, **married), after=after)


def test_what_a_step_does_not_ask():
    # A wedding after which number 8 is divorced as before.
    step(("wedding", 8, None))
    step(("wedding", 8, 4))
    # Number 1 stays married to number 2, and marries once more.
    events = happened(("wedding", 1, None))
    check_step(village(), village(2025), events)


def test_a_death_ends_a_marriage_that_names_both():
    after = village_2025()[lambda t: t["person_id"] != 8]
    after = changed(after, 7, **WIDOW_OF_8)
    check(after, 2025)
    died = ("death", 8, None)
    step(("wedding", 7, 8), died, after=after)
    unnamed = [("wedding", 7, None), ("wedding", 8, None)]
    refused("WIDOWED_WITHOUT_A_DEATH", step, *unnamed, died, after=after)


def test_an_unknown_spouse_who_arrives():
    # Number 3 was married to somebody abroad. Nobody says it's number 10.
    after = changed(newcomer(), 3, marital_status="divorced")
    after = changed(after, 3, no_link_reason=None)
    came = ("arrival", 10, None)
    step(came, ("divorce", 3, None), after=after)
    refused(
        "DIVORCED_FROM_ANOTHER", step, came, ("divorce", 3, 10), after=after
    )


def drawn_year(draw):
    """People who marry, part, come, leave and die: both years, and events.

    Whoever has no row is None in the events and 0 among the spouses here.
    """
    here, spouse = list(range(1, 9)), {}
    status, since, late = {}, {}, {}
    pool, taken = here[:], draw.randint(0, 3)
    for _ in range(taken):
        one, other = pool.pop(), pool.pop()
        spouse[one], spouse[other] = other, one
    for who in pool:
        status[who] = draw.choice(WORDS["roster"]["marital_status"])
        if status[who] == "married":
            spouse[who] = 0
        if status[who] == "widowed":
            since[who] = draw.choice([None, 2019])
            late[who] = draw.choice([None, 90])
    status |= dict.fromkeys(spouse, "married")

    def roster(year):
        of_8 = village(year)[lambda t: t["person_id"] == 8]
        out = []
        for who in here:
            link = spouse.get(who)
            out.append(
                of_8.assign(
                    person_id=who,
                    entry_kind=(
                        "immigrant_cohort" if who > 8 else "incumbent"
                    ),
                    marital_status=status[who],
                    spouse_person_id=link if link in here else None,
                    no_link_reason=(
                        "abroad"
                        if link is not None and link not in here
                        else None
                    ),
                    widowhood_year=since.get(who),
                    late_spouse_person_id=late.get(who),
                )
            )
        cells = pd.concat(out) if out else of_8.iloc[:0]
        return typed(cells.sample(frac=1, random_state=draw.randint(0, 99)))

    before, old_couples = roster(2024), dict(spouse)
    events, style = [], draw.choice(["one", "other", "both"])

    def tell(kind, one, other):
        pairs = {(one, other), (other, one)}
        if other == 0:
            pairs = [(one, None)]
        elif style != "both":
            pairs = [(min if style == "one" else max)(pairs)]
        events.extend((kind, *pair) for pair in pairs)

    def alone(who, word):
        spouse.pop(who, None)
        status[who] = word

    def widowed(who, partner):
        alone(who, "widowed")
        since[who], late[who] = 2025, partner

    for _ in range(draw.randint(0, 12)):
        if not here:
            break
        kind, who = draw.randint(0, 6), draw.choice(here)
        partner, new = spouse.get(who), max([20, *status]) + 1
        if kind == 0 and partner is None:
            single = [w for w in here if w != who and w not in spouse]
            partner = draw.choice([0, *single])
            tell("wedding", who, partner)
            for one, other in ((who, partner), (partner, who)):
                if one:
                    spouse[one], status[one] = other, "married"
                    if since.get(one) == 2025 or draw.random() < 0.5:
                        since[one] = None
                    if draw.random() < 0.5:
                        late[one] = None
        elif kind in (1, 2) and partner is not None:
            # Nobody has to be named in the end of last year's marriage.
            if old_couples.get(who) == partner and draw.random() < 0.5:
                sides = [who, partner] if draw.random() < 0.5 else [who]
                events.extend(("divorce", w, None) for w in sides if w)
            else:
                tell("divorce", who, partner)
            for one in (who, partner):
                old_couples.pop(one, None)
                if one in status:
                    alone(one, "divorced")
        elif kind == 3:
            events.append(("death", who, None))
            here.remove(who)
            alone(who, "dead")
            if partner:
                widowed(partner, who)
        elif kind == 4 and partner is not None and partner not in here:
            events.append(("partner_death", who, None))
            widowed(who, None)
        elif kind == 5 and who < 21:
            events.append(("departure", who, None))
            here.remove(who)
        elif kind == 6:
            events.append(("arrival", new, None))
            here.append(new)
            status[new] = draw.choice(["never_married", "divorced"])
            if draw.random() < 0.5:
                events.append(("arrival", new + 1, None))
                here.append(new + 1)
                spouse[new], spouse[new + 1] = new + 1, new
                status[new] = status[new + 1] = "married"
    draw.shuffle(events)
    return before, roster(2025), happened(*events), here


@pytest.mark.parametrize("seed", range(4))
def test_drawn_years_pass(seed):
    draw = random.Random(seed)
    seen = set()
    for _ in range(50):
        before, after, events, here = drawn_year(draw)
        check(before)
        check(after, 2025)
        told = events[["kind", "person_id", "other_person_id"]].to_string()
        try:
            check_step(before, after, events)
        except JoinedRunError as error:
            pytest.fail(f"{error}\n{told}")
        seen |= set(events["kind"])
        # Nobody has one ending more than marriages.
        for who in here[:2]:
            ends = events["person_id"].eq(who) | events["other_person_id"].eq(
                who
            ).fillna(False)
            number = int((ends & events["kind"].eq("wedding")).sum()) + 2
            more = happened(*[("divorce", who, None)] * number)
            events_too = pd.concat([events, more], ignore_index=True)
            refused(ENDING, check_step, before, after, events_too)
    assert len(seen) == 6, sorted(seen)


RELATIVES = [
    role
    for role in WORDS["amounts"]["role"]
    if role not in ("retired_worker", "disabled_worker", "worker")
]


@pytest.mark.parametrize("name", ["file_amounts", "amounts", "payments"])
def test_nobody_is_paid_as_a_relative_on_the_own_record(name):
    good = rows(name, ROWS[name]) if name == "file_amounts" else None
    good = with_cells(name) if good is None else good
    person = int(good["person_id"].iloc[0])
    assert len(RELATIVES) == 13
    for role in WORDS[name]["role"]:
        table = good.assign(role=role)
        for worker in (person, 30, NONE):
            table["worker_id"] = pd.array([worker], "Int64")
            own = role not in RELATIVES
            if worker is NONE or (worker == person) == own:
                check_rows(name, table)
                continue
            code = "OWN_BENEFIT_OF_ANOTHER" if own else "LINK_TO_SELF"
            message = refused(code, check_rows, name, table)
            assert message.count("in 1 row(s)") == 1
            assert own or "(worker_id)" in message


@pytest.mark.parametrize("name", ["file_amounts", "places"])
def test_nobody_is_the_child_in_the_own_care(name):
    table = rows(name, ROWS[name])
    for child in (30, int(table["person_id"].iloc[0])):
        table["care_child_person_id"] = pd.array([child], "Int64")
        if child == 30:
            check_rows(name, table)
        else:
            message = refused("LINK_TO_SELF", check_rows, name, table)
            assert "(care_child_person_id) in 1 row(s)" in message


def test_one_year_for_all_events_of_a_step():
    nobody = village().iloc[:0]
    lived = [("arrival", 10, None), ("death", 10, None)]
    one = happened(*lived)
    assert check_step(nobody, nobody, one) == 0
    assert check_step(nobody, nobody, happened()) == 0
    two = one.assign(year=[2025, 2026])
    for events in (two, two[::-1]):
        message = refused(
            "EVENT_OF_ANOTHER_YEAR", check_step, nobody, nobody, events
        )
        assert message.endswith("EVENT_OF_ANOTHER_YEAR in 1 row(s)")


# The rules once more, one person at a time and without the module's help.
def expected_codes(roster, year):
    people = roster.astype("object").where(roster.notna(), None)
    people = people.to_dict("records")
    ids = [p["person_id"] for p in people]
    if len(set(ids)) < len(ids):
        return {"REPEATED_PERSON"}
    codes = set()
    for p in people:
        y, m, d = p["birth_year"], p["birth_month"], p["birth_day"]
        real = 1 <= y <= 9998 and 1 <= m <= 12
        if not real or not 1 <= d <= calendar.monthrange(y, m)[1]:
            codes.add("NOT_A_BIRTH_DATE")
        if p["year"] != year:
            codes.add("WRONG_YEAR")
        if p["age"] != p["year"] - y or not 0 <= p["age"] <= 120:
            codes.add("WRONG_AGE")
        if p["weight"] is None or not 0 < p["weight"] < float("inf"):
            codes.add("BAD_WEIGHT")
        if p["earnings"] is None or p["earnings"] == float("inf"):
            codes.add("EARNINGS_MISSING")
        elif p["earnings"] < 0:
            codes.add("EARNINGS_NEGATIVE")
        for name, words in WORDS["roster"].items():
            can_be_missing = COLUMNS[name] == "text?"
            if p[name] not in words and not (
                p[name] is None and can_be_missing
            ):
                codes.add("BAD_WORD")
        source = p["source_person_id"]
        if source is not None and not source.strip():
            codes.add("BAD_WORD")
    if codes:
        return codes
    spouses = {p["person_id"]: p["spouse_person_id"] for p in people}
    for p in people:
        link, reason = p["spouse_person_id"], p["no_link_reason"]
        if p["marital_status"] == "married":
            if link is None and reason is None:
                codes.add("MARRIED_WITHOUT_LINK_OR_REASON")
            if link is not None and reason is not None:
                codes.add("LINK_AND_REASON")
        elif link is not None or reason is not None:
            codes.add("LINK_OR_REASON_OF_AN_UNMARRIED")
        if link is not None:
            if link == p["person_id"]:
                codes.add("LINK_TO_SELF")
            elif link not in spouses:
                codes.add("LINK_TO_NOBODY")
            elif spouses[link] != p["person_id"]:
                codes.add("ONE_SIDED_LINK")
        others = (
            *("spouse_person_id", "late_spouse_person_id"),
            *("parent_person_id", "second_parent_person_id"),
        )
        if p["person_id"] in [p[name] for name in others]:
            codes.add("LINK_TO_SELF")
        if p["late_spouse_person_id"] in spouses:
            codes.add("LATE_SPOUSE_LIVES")
        awarded, at_age = p["di_award_year"], p["di_award_age"]
        if None not in (awarded, at_age):
            if awarded != p["birth_year"] + at_age:
                codes.add("AWARD_AGE_DISAGREES")
        # A conversion is flagged in its own year and in no other.
        turned, told = p["di_conversion_year"], p["di_event"]
        fitting = {
            None: [(False, False)],
            year: [(True, True)] + [(False, False)] * (told == "opening"),
        }
        if turned is not None and turned < year:
            fitting[turned] = [(False, False)]
        if (p["di_converted"], told == "conversion") not in fitting.get(
            turned, []
        ) or (p["di_entitled"] and turned is not None):
            codes.add("CONVERSION_DISAGREES")
        first_of_january = (p["birth_month"], p["birth_day"]) == (1, 1)
        if p["claim_plan"] == "never" and p["age"] + first_of_january < 70:
            codes.add("PLAN_DISAGREES")
        if p["age"] == 0 and (p["claim_plan"], p["claim_at_fra"]) != (
            None,
            None,
        ):
            codes.add("PLAN_DISAGREES")
        since = p["widowhood_year"]
        if since is not None and (
            since > year
            or (since == year and p["marital_status"] != "widowed")
        ):
            codes.add("WIDOWHOOD_DISAGREES")
        plan, age = p["claim_plan"], p["claim_age_months"]
        if plan == "drawn" and age is None:
            codes.add("DRAWN_PLAN_WITHOUT_MONTH")
            continue
        when = None
        if plan in ("file", "drawn") and age is not None:
            if not 0 <= age <= 1440:
                codes.add("CLAIMED_DISAGREES")
                continue
            # Birth years and months later, and a day earlier.
            years, month = divmod(p["birth_month"] - 1 + age, 12)
            when = p["birth_year"] + years
            if month == 0 and p["birth_day"] == 1:
                when -= 1
        elif age is not None:
            codes.add("CLAIMED_DISAGREES")
        has = plan == "file" or (plan == "drawn" and when <= year)
        if p["di_entitled"] or p["di_conversion_year"] is not None:
            has = False
        if p["claimed"] != has or p["claim_year"] != when:
            codes.add("CLAIMED_DISAGREES")
    return codes


def drawn_roster(draw, year):
    size = draw.randint(1, 12)
    ids = draw.sample(range(1, 60), size)
    pool = ids[:]
    people = []
    links = {}
    while len(pool) > 1 and draw.random() < 0.6:
        one, other = pool.pop(), pool.pop()
        links[one], links[other] = other, one
    for person in ids:
        age, month = draw.randint(0, 100), draw.randint(1, 12)
        day = draw.randint(1, 28)
        status = (
            "married"
            if person in links
            else draw.choice(WORDS["roster"]["marital_status"])
        )
        plans = [None, "file", "drawn", "never", "no_month_left"]
        if (month, day) != (1, 1) and age < 70 or age < 69:
            plans.remove("never")
        plan = draw.choice(plans) if age else None
        months = None
        if plan in ("file", "drawn"):
            months = draw.randint(744, 840)
        when = None
        if months is not None:
            index = 12 * (year - age) + month - 1 + months - (day == 1)
            when = index // 12
        disabled = draw.random() < 0.2
        converted = back = None
        if disabled:
            back = draw.randint(0, age)
        elif draw.random() < 0.2:
            converted = draw.choice([year - 1, year])
        flagged = converted == year
        counts = not disabled and converted is None
        claimed = plan == "file" or (plan == "drawn" and when <= year)
        since = None
        if draw.random() < 0.3:
            since = year - draw.randint(status != "widowed", 9)
        people.append(
            {
                **{"person_id": person, "year": year, "age": age},
                **{"birth_year": year - age, "birth_month": month},
                **{"birth_day": day, "birth_date_drawn": True},
                **{"sex": draw.choice(["female", "male"])},
                **{"weight": draw.uniform(1, 2000), "household_id": 1},
                **{"entry_kind": "incumbent", "marital_status": status},
                **{"spouse_person_id": links.get(person)},
                "no_link_reason": (
                    draw.choice(WORDS["roster"]["no_link_reason"])
                    if status == "married" and person not in links
                    else None
                ),
                **{"widowhood_year": since, "di_entitled": disabled},
                "di_award_year": year - back if disabled else None,
                "di_award_age": age - back if disabled else None,
                **{"di_conversion_year": converted, "di_converted": flagged},
                "di_event": "conversion" if flagged else "none",
                **{"claim_plan": plan, "claim_age_months": months},
                **{"claimed": claimed and counts, "claim_year": when},
                "earnings": 0.0,
            }
        )
    cells = pd.DataFrame(people).reindex(columns=list(COLUMNS))
    return typed(cells)


def another_cell(draw, roster, name):
    kind = COLUMNS[name]
    if kind == "bool":
        return draw.choice([True, False])
    if kind == "boolean":
        return draw.choice([True, False, pd.NA])
    if kind == "float64":
        return draw.choice([0.0, -1.0, 7.5, float("nan"), float("inf")])
    if kind.startswith("text"):
        words = WORDS["roster"].get(name, ("a", "", " "))
        return draw.choice([*words, "nonsense", None])
    numbers = [0, 1, 13, 31, 744, 2024, 2025, 2026, *roster["person_id"]]
    return draw.choice(numbers + [pd.NA] * 3 * (kind == "Int64"))


@pytest.mark.parametrize("seed", range(4))
def test_drawn_rosters_and_one_changed_cell(seed):
    draw = random.Random(seed)
    seen = set()
    for _ in range(75):
        roster = drawn_roster(draw, 2025)
        assert expected_codes(roster, 2025) == set()
        check(roster, 2025)
        for _ in range(10):
            wrong = roster.copy()
            name = draw.choice(list(COLUMNS))
            row = draw.choice(list(wrong.index))
            wrong.loc[row, name] = another_cell(draw, roster, name)
            codes = expected_codes(wrong, 2025)
            if not codes:
                check(wrong, 2025)
                continue
            with pytest.raises(JoinedRunError) as caught:
                check(wrong, 2025)
            told = caught.value.detail.split("; ")
            assert {rule.split()[0] for rule in told} == codes
            assert caught.value.code == told[0].split()[0]
            seen |= codes
    assert len(seen) >= 17, sorted(seen)


def test_the_projection_from_2024_to_2027(monkeypatch):
    """The worked example of the projection, with births on 2 July."""
    families = pytest.importorskip("populace_dynamics.from_2024.families")
    from populace_dynamics.from_2024 import in_payment, runner, widowing

    folder = Path(__file__).parents[1] / "from_2024"
    monkeypatch.syspath_prepend(str(folder))
    figures = pytest.importorskip("from_2024_figures")

    first, number = families.worked_example(), families.NUMBERS

    def husband(year, age, sex):
        return float((year, age, sex) == (2026, 79, "male"))

    done = runner.run(
        first,
        tables=figures.InventedTables({2024: 2, 2025: 3, 2026: 5}, husband),
        death_step=partial(figures.listed_deaths, deaths=families.DEATHS),
        mark_deaths=widowing.mark_deaths,
        marriage_step=widowing.marriage_step,
        pay=in_payment.pay,
        new_widow=widowing.new_widow,
        params=figures.todays_law(),
        di_rates=figures.recovery_rates(women=[62], men=[50]),
        seed=0,
    )
    paid = first["monthly_retirement"].to_numpy() > 0
    facts = first[["person_id"]].assign(
        birth_month=7,
        birth_day=2,
        birth_date_drawn=True,
        claim_plan=pd.Series(paid).map({True: "file", False: None}),
        claim_age_months=pd.Series(paid).map({True: 744, False: None}),
        earnings=0.0,
    )
    facts = typed(
        facts.reindex(columns=list(TABLES["facts"])), TABLES["facts"]
    )
    rosters = {
        year: roster_from_2024(table, facts)
        for year, table in done.tables.items()
    }
    assert [len(roster) for roster in rosters.values()] == [24, 18, 17, 16]
    assert [
        int((roster["marital_status"] == "widowed").sum())
        for roster in rosters.values()
    ] == [3, 6, 8, 9]
    for year, roster in rosters.items():
        check(roster, year)
    for year in (2025, 2026, 2027):
        gone = [("death", who, None) for who in families.DEATHS[year]]
        ines = [("partner_death", number["Ines"], None)] * (year == 2026)
        step = rosters[year - 1], rosters[year]
        check_step(*step, happened(*gone, *ines, year=year))
        if ines:
            refused(
                "WIDOWED_WITHOUT_A_DEATH",
                *(check_step, *step),
                happened(*gone, year=year),
            )
