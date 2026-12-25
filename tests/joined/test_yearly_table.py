"""The words of the joined run's tables, and a village through two years."""

from __future__ import annotations

import pandas as pd
import pytest

from populace_dynamics.joined.run_calendar import JoinedRunError
from populace_dynamics.joined.yearly_table import (
    KEYS,
    ROSTER,
    STAGE_1,
    TABLES,
    WORDS,
    check_rows,
    empty_rows,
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
}


def rows(name, *cells):
    types = empty_rows(name).dtypes.to_dict()
    return pd.DataFrame(list(cells), columns=list(types)).astype(types)


def test_the_groups_and_tables():
    assert STAGE_1 == tuple(ROSTER)
    assert sum(len(columns) for columns in ROSTER.values()) == 34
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


def test_the_same_event_can_stand_there_twice():
    check_rows("events", rows("events", ROWS["events"], ROWS["events"]))


@pytest.mark.parametrize(
    ("name", "column", "cell"),
    [
        *((n, c, "nonsense") for n in TABLES for c in WORDS.get(n, {})),
        ("file_amounts", "reason", ""),
        ("file_amounts", "reason", None),
        ("events", "kind", None),
        ("past_pay", "labor_note", ""),
        ("facts", "source_person_id", 7),
    ],
)
def test_an_unknown_word(name, column, cell):
    table = rows(name, ROWS[name])
    table[column] = pd.Series([cell], dtype="object")
    assert column in refused("BAD_WORD", check_rows, name, table)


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
    refused("UNKNOWN_TABLE", check_rows, "people", good)
    refused("UNKNOWN_TABLE", empty_rows, "people")
