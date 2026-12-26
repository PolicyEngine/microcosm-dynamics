"""Label-verified completed years of schooling from the PSID family file.

PSID use follows the project's data-access record.

:func:`read_completed_schooling` serves the Education rule of the
registration of H1. It reads completed years, not degrees, of the
reference person and of the spouse or partner. The registered interview
wave is 2023.

The reader takes whole numbers from 1 to 17 as years of schooling. That
range is our assumption about what completed years can be, and we
haven't checked it against the PSID's codes.

Statuses (:data:`STATUSES`), per role:

* ``classified``: the field is ASCII digits, with or without ASCII
  spaces around them, and their value is from 1 to 17. Leading zeros are
  allowed.
* ``not_classified``: the field holds anything else, a blank, a 0 or a
  fraction included. The years are empty, and the raw text says what the
  file holds. This status doesn't say why. For example, a 0 could stand
  for no schooling or for a question the interviewer didn't ask.

The reader doesn't say whether a family has a spouse or partner. A
spouse's ``not_classified`` is no evidence either way.

Each of the two items is found by its label in the setup file, compared
character by character, and its columns come from there too. The reader
stops before it opens the records unless exactly one item carries the
label and that item has the registered name. The reader also reads the
family's interview number, as the key alone.

The raw text has one character for each byte of the field, spaces
included. A byte beyond ASCII appears as its Latin-1 character, so
encoding the text as Latin-1 gives the file's bytes back.

Errors about the records show no value from them, only counts of rows.
See `psid_setup_verifier`, which also states how records are split.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pandas as pd

from populace_dynamics.data import psid
from populace_dynamics.data.psid_setup_verifier import (
    PsidReadError,
    SetupMismatch,
    VerifiedLayout,
    _clean_raise,
    _fold,
    _parse_setup,
    _read_codes,
    _read_error,
    _record_starts,
    family_file_paths,
    interview_numbers,
)
from populace_dynamics.data.psid_work_hours_registry import REGISTRY

__all__ = [
    "COLUMNS",
    "ROLES",
    "STATUSES",
    "PsidReadError",
    "read_completed_schooling",
]

ROLES: tuple[str, ...] = ("reference_person", "spouse")
#: The closed set of per-role statuses.
STATUSES: tuple[str, ...] = ("classified", "not_classified")
#: The result's columns, in order.
COLUMNS: tuple[str, ...] = (
    "interview",
    "reference_person_schooling_years",
    "reference_person_schooling_status",
    "reference_person_schooling_raw",
    "spouse_schooling_years",
    "spouse_schooling_status",
    "spouse_schooling_raw",
)

# Each role's variable name and exact label, as H1's registration prints
# them. It states no columns, so none are stated here.
_ITEMS: dict[int, dict[str, tuple[str, str]]] = {
    2023: {
        "reference_person": ("ER85780", "COMPLETED ED-RP"),
        "spouse": ("ER85781", "COMPLETED ED-SP"),
    },
}

# Our assumption about completed years, not a documented range.
_LOWEST, _HIGHEST = 1, 17

# Check bool before int, because True is also an int.
_REFUSED: tuple[tuple[type, str], ...] = (
    (bool, "true or false, not text"),
    (int, "whole number, not text"),
    (float, "decimal number, not text"),
    (type(None), "no value, not text"),
    (str, "subclass of text, not plain text"),
    (object, "not text"),
)


def _quoted_labels(data: bytes, count: int) -> list[tuple[str, str]]:
    """The labels as they stand between their quotes, ends unstripped.

    `_parse_setup` strips them. It has already required one label block
    whose every line is one declaration, so the first ``count`` matches
    after the block's header are that block's.
    """
    text = (
        data.decode("utf-8", errors="replace")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
    )
    header = re.search(r"^[ \t]*VARIABLE LABELS\b", text, re.MULTILINE)
    return psid._LABEL_RE.findall(text[header.end() :])[:count]


def _layout(
    data: bytes,
    entry: Mapping[str, Any],
    items: Mapping[str, tuple[str, str]],
) -> VerifiedLayout:
    """Check the setup file's bytes and find the three items' columns."""
    if hashlib.sha256(data).hexdigest() != entry["setup"]["sha256"].lower():
        raise SetupMismatch("sha256")
    try:
        layout, declared = _parse_setup(data)
    except ValueError:
        layout, declared = [], []
    if not layout or not declared:
        raise SetupMismatch("unparsable")
    labels = _quoted_labels(data, len(declared))
    if [(name, label.strip()) for name, label in labels] != declared:
        raise SetupMismatch("unparsable")

    # The interview number's label compares as in verify_setup, with runs
    # of spaces folded. The two items' labels compare exactly.
    interview = entry["interview"]
    folded = _fold(interview["label"])
    carriers = {
        interview["variable"]: [
            name for name, label in labels if _fold(label) == folded
        ]
    }
    for variable, expected in items.values():
        carriers[variable] = [
            name for name, label in labels if label == expected
        ]

    with_columns = [name for name, _, _ in layout]
    with_label = [name for name, _ in labels]
    columns = {name: (start, end) for name, start, end in layout}
    for variable, found in carriers.items():
        counts = (with_columns.count(variable), with_label.count(variable))
        if max(counts) > 1:
            raise SetupMismatch("duplicate", variable)
        if min(counts) < 1:
            raise SetupMismatch("absent", variable)
        if len(found) > 1:
            raise SetupMismatch("ambiguous label", variable)
        if found != [variable]:
            raise SetupMismatch("label", variable)
        start, end = columns[variable]
        if not 1 <= start <= end:
            raise SetupMismatch("columns", variable)
    variable = interview["variable"]
    if columns[variable] != (interview["start"], interview["end"]):
        raise SetupMismatch("columns", variable)
    return VerifiedLayout(
        {name: columns[name] for name in carriers},
        max(end for _, _, end in layout),
    )


def _years(text: str, width: int, *, wave: int, variable: str) -> int | None:
    """The years that one field's text gives, or None if not classified.

    Refuse anything but text of the field's width, by a named error.
    """
    if type(text) is not str:
        kind = next(kind for cls, kind in _REFUSED if isinstance(text, cls))
        raise PsidReadError(wave, variable, kind)
    if len(text) != width:
        raise PsidReadError(
            wave, variable, "text of another length than the field"
        )
    digits = text.strip(" ")
    # str.isdigit alone also accepts digits beyond ASCII.
    if not (digits.isascii() and digits.isdigit()):
        return None
    # int() refuses a very long run of digits, so compare lengths first.
    digits = digits.lstrip("0")
    if len(digits) > len(str(_HIGHEST)):
        return None
    years = int(digits or "0")
    return years if _LOWEST <= years <= _HIGHEST else None


def _frame(
    data: bytes,
    layout: VerifiedLayout,
    interview: Mapping[str, Any],
    items: Mapping[str, tuple[str, str]],
    wave: int,
) -> pd.DataFrame:
    key = interview["variable"]
    codes = _read_codes(
        data,
        VerifiedLayout({key: layout.columns[key]}, layout.record_width),
        wave,
    )[key]
    out: dict[str, Any] = {
        "interview": interview_numbers(codes, interview, wave)
    }
    starts = _record_starts(data, layout.record_width, wave)
    for role in ROLES:
        variable, _ = items[role]
        first, last = layout.columns[variable]
        raw = [
            data[start + first - 1 : start + last].decode("latin-1")
            for start in starts
        ]
        years = [
            _years(text, last - first + 1, wave=wave, variable=variable)
            for text in raw
        ]
        out[f"{role}_schooling_years"] = pd.array(years, dtype="Int64")
        out[f"{role}_schooling_status"] = pd.Categorical(
            [STATUSES[value is None] for value in years], categories=STATUSES
        )
        out[f"{role}_schooling_raw"] = pd.Series(raw, dtype=object)
    return pd.DataFrame(out, columns=list(COLUMNS))


@_clean_raise
def read_completed_schooling(
    wave: int,
    *,
    data_dir: str | Path | None = None,
    records_sha256: str | None = None,
) -> pd.DataFrame:
    """Read one wave's completed years of schooling, one row per record.

    The files are the two that `family_file_paths` names, each read once.
    The setup is checked before the records are opened. Supply
    ``records_sha256`` to check the records' digest before parsing.

    Returns:
        :data:`COLUMNS`, in file order: ``interview`` (``int64``), and
        for each role its ``*_schooling_years`` (nullable ``Int64``), its
        ``*_schooling_status`` (categorical over :data:`STATUSES`) and
        its ``*_schooling_raw`` (the field's text as the file holds it).

    Raises:
        FileNotFoundError: If either file is absent.
        SetupMismatch: If the setup file differs from its pinned hash, or
            an item isn't where its label should be.
        PsidReadError: For an unregistered wave and for a fault in the
            records' hash, split, width or interview numbers.
    """

    if isinstance(wave, bool) or not isinstance(wave, int):
        raise TypeError("wave must be an integer")
    if wave not in _ITEMS:
        raise PsidReadError(wave, None, "unregistered wave")
    entry, items = REGISTRY[wave], _ITEMS[wave]
    setup_path, records_path = family_file_paths(wave, data_dir)
    layout = _layout(setup_path.read_bytes(), entry, items)
    reading = True
    try:
        data = records_path.read_bytes()
        reading = False
        if (
            records_sha256 is not None
            and hashlib.sha256(data).hexdigest() != records_sha256.lower()
        ):
            # Raised below: _read_error would hide a refusal raised here.
            error = PsidReadError(wave, None, "records hash")
        else:
            return _frame(data, layout, entry["interview"], items, wave)
    except Exception as exc:
        error = _read_error(wave, exc, reading=reading)
    raise error
