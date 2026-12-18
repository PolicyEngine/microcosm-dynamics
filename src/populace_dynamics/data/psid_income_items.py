"""Read PSID pension, withdrawal and income items from byte records.

PSID use follows the project's data-access record. The caller supplies
records, for example a binary stream. Only the setup reader opens a file.

Invariants
----------

* The registry and reader refuse unknown waves and concepts. Before
  consuming records, verify every label and inclusive column against
  the very same bytes as the pinned regular SPSS file.
* Every record holds as many bytes as the pinned setup declares, so two
  joined families or a cut record refuse. Token width equals end minus
  start plus one. Every listed code has exactly one disposition. Refuse
  undocumented values.
* The reader returns a <key>_state column for each item except the
  interview number. It names the meaning of every family's answer. The
  value column holds a number only where the answer is that number, a top
  or bottom code, or a category. It is null for a missing answer, for an
  answer in words such as "Already receiving all benefits", and for a code
  whose meaning stays open.
* Where the codebook says what a wild code should have been, both columns
  hold that answer. For example, code 0 marked "should be 5, No" reads as
  5 and no. Any other wild code reads as null and unverified, so it can't
  stop a read or pass as an amount. adjudicate still raises on it.
* Each family appears once. A missing, duplicate or nonpositive ID
  raises. Results repeat and permuting records only permutes the rows.
* Retain reported amounts and their units without annualizing. Reject
  absent annual fields. The metadata classes have no dedicated frequency
  field.
* ssi_item_concordance returns exactly its source fields, refusing
  uncovered waves and leaving absent annual SSI absent. Compare
  each variable once, with ties impossible in the ordered differences.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from decimal import Decimal
from pathlib import Path

import pandas as pd

from populace_dynamics.data.psid_income_items_registry import (
    MISSING,
    SPECIAL,
    Item,
    ItemError,
    _exact,
    _lookup,
    adjudicate,
    item_variables,
    verify_setup,
    wave_registry,
)

__all__ = [
    "ItemError",
    "adjudicate",
    "differences",
    "item_variables",
    "read_family_items",
    "ssi_item_concordance",
    "verify_setup",
    "wave_registry",
]


def differences(
    actual: dict[str, tuple[str, str]],
    expected: dict[str, tuple[str, str]],
) -> tuple[str, ...]:
    """List absent or changed reference fields in unique concept order."""

    for table in (actual, expected):
        _exact(table, dict)
        seen = set()
        for key, pair in table.items():
            _exact(key, str)
            _exact(pair, tuple)
            variable, label = pair
            _exact(variable, str)
            _exact(label, str)
            if variable in seen:
                raise ItemError("Duplicate comparison variable")
            seen.add(variable)
    return tuple(
        key for key in sorted(expected) if actual.get(key) != expected[key]
    )


_WITHHELD = MISSING | SPECIAL | {"unverified"}


def _decode(item: Item, record: bytes) -> tuple[int | Decimal | None, str]:
    """Return the number, if the answer is one, and the answer's meaning."""

    token = record[item.start - 1 : item.end].strip(b" ")
    if not re.fullmatch(rb"-?(?:[0-9]+|[0-9]*\.[0-9]+)", token):
        raise ItemError(f"Blank or invalid numeric field for {item.variable}")
    value = Decimal(token.decode("ascii")) if b"." in token else int(token)
    answer = _lookup(item, value)
    if not answer.low <= value <= answer.high:
        # The codebook corrects this code to another single code.
        value = answer.low
    meaning = answer.meaning
    return (None if meaning in _WITHHELD else value), meaning


def read_family_items(
    wave: int,
    *,
    setup_path: str | Path,
    records: Iterable[bytes],
    concepts: Sequence[str] | None = None,
) -> pd.DataFrame:
    """Read one wave in input order, retaining source reporting periods.

    Pass qualified keys from item_variables. A unit that names a
    companion field brings that field into the result. The units map in
    frame.attrs also identifies fixed periods and lump sums. Each item
    but the interview number has a <key>_state column that says what its
    answer means, so a null value keeps its reason.
    """

    source = wave_registry(wave)
    table = {item.key: item for item in source.items}
    selected = list(table) if concepts is None else list(concepts)
    for key in selected:
        _exact(key, str)
        if key not in table:
            raise ItemError(f"Unregistered concept for {wave}")
    if len(set(selected)) != len(selected):
        raise ItemError("Duplicate requested concept")
    if "interview" not in selected:
        selected.insert(0, "interview")
    for key in selected:
        unit = table[key].unit
        if unit in table and unit not in selected:
            selected.append(unit)
    length = verify_setup(wave, setup_path)
    columns = {key: [] for key in selected}
    states = {key: [] for key in selected}
    for record in records:
        _exact(record, bytes)
        line = record.removesuffix(b"\n").removesuffix(b"\r")
        if b"\r" in line or b"\n" in line:
            raise ItemError("Expected one family per record")
        if len(line) != length:
            raise ItemError(f"Expected {length} bytes, got {len(line)}")
        for key in selected:
            value, state = _decode(table[key], line)
            columns[key].append(value)
            states[key].append(state)
    ids = columns["interview"]
    if any(i is None or i <= 0 for i in ids) or len(set(ids)) != len(ids):
        raise ItemError("Missing, nonpositive or duplicate family interview")
    series = {}
    for key, values in columns.items():
        decimals = any(
            type(code.low) is Decimal or type(code.high) is Decimal
            for code in table[key].codes
        )
        series[key] = pd.Series(
            values, dtype="Float64" if decimals else "Int64"
        )
        if key != "interview":
            series[f"{key}_state"] = pd.Series(states[key], dtype="string")
    frame = pd.DataFrame(series)
    frame.insert(0, "wave", wave)
    frame.attrs["units"] = {key: table[key].unit for key in selected}
    return frame


def ssi_item_concordance(wave: int) -> dict[str, tuple[str, str]]:
    """Return just the SSI fields named by the source for this wave.

    Include its receipt, recipient, period, month and accuracy fields
    where present. Only an explicit annual item has the bare SSI key.
    A joint amount belongs to the couple. Never split it between adults.
    """

    _exact(wave, int)
    if wave <= 1997:
        table = item_variables(wave)
    elif wave in (2005, 2007, 2009, 2011, 2013):
        from populace_dynamics.data import family_income

        table = family_income.income_variables(wave)
    elif wave in (1999, 2001, 2003, 2015, 2017, 2019, 2021, 2023):
        from populace_dynamics.data import psid_income_wealth

        table = psid_income_wealth.income_variables(wave)
    else:
        raise ItemError("Unregistered wave for SSI")
    result = {
        key: pair for key, pair in table.items() if "ssi" in key.split("_")
    }
    if not result:
        raise ItemError("Unregistered wave for SSI")
    return result
