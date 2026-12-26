"""Count survey respondents where a file holds copies of them.

The 2024 starting file can hold a survey person more than once.
``source_person_id`` names the respondent behind each row, the original
included. SSA's rule on small samples is about respondents, so a table
counts them, not their copies. Weighted sums keep every row: a copy
carries weight that belongs to the population.

A frame without ``source_person_id`` holds one row for each person, unless
``support_clone_index`` or ``support_channel`` says that it holds copies.
Then nobody can tell whose they are, and the frame is refused.

An id of blanks only names nobody, so it is refused like a missing one. Two
ids that differ only by blanks around them are refused too: they'd count
one respondent as two. A blank here is a space, control or format character
of Unicode, so tabs, line ends, no-break and zero-width spaces are blanks.

Ids of bytes are read in one encoding for the whole column, before any
blanks go: UTF-8 if every one of them is UTF-8, and otherwise Latin-1.
"""

from __future__ import annotations

import unicodedata
from collections import Counter
from collections.abc import Iterable, Sequence
from typing import Any

import numpy as np
import pandas as pd

__all__ = [
    "COPY_MARKS",
    "RESPONDENT_COLUMNS",
    "SOURCE_PERSON",
    "RespondentError",
    "count_codes",
    "count_respondents",
    "linked_units",
    "respondent_codes",
    "respondent_ids",
]

SOURCE_PERSON = "source_person_id"
#: Columns that only a file with copies has.
COPY_MARKS = ("support_clone_index", "support_channel")
RESPONDENT_COLUMNS = (SOURCE_PERSON, *COPY_MARKS)
#: Unicode's categories of the characters that count as blanks in an id.
_BLANKS = ("Cc", "Cf", "Zl", "Zp", "Zs")


class RespondentError(ValueError):
    """A refusal with a ``code``; its message never holds an id."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code


def _encoding(ids: Iterable[object]) -> str:
    """The one encoding in which all ids of bytes are read."""
    try:
        for each in ids:
            if isinstance(each, bytes):
                each.decode("utf-8")
    except UnicodeDecodeError:
        return "latin-1"
    return "utf-8"


def _bare(value: object, encoding: str) -> tuple[bool, str] | None:
    """An id of text or bytes without the blanks around it."""
    if isinstance(value, bytes):
        text = value.decode(encoding)
    elif isinstance(value, str):
        text = value
    else:
        return None
    ink = [
        place
        for place, char in enumerate(text)
        if unicodedata.category(char) not in _BLANKS
    ]
    bare = text[ink[0] : ink[-1] + 1] if ink else ""
    return isinstance(value, bytes), bare


def _sources(frame: pd.DataFrame) -> pd.Series | None:
    """The checked ``source_person_id`` column, ``None`` if there is none."""
    if SOURCE_PERSON not in frame.columns:
        marks = [mark for mark in COPY_MARKS if mark in frame.columns]
        if marks:
            raise RespondentError(
                "SOURCE_PERSON_MISSING",
                f"{', '.join(marks)} says that the rows hold copies of "
                f"respondents, and there is no {SOURCE_PERSON}",
            )
        return None
    sources = frame[SOURCE_PERSON]
    codes, ids = pd.factorize(sources)
    encoding = _encoding(ids)
    bare = [_bare(each, encoding) for each in ids]
    # A missing id has the code -1 and so reads the last place.
    names_nobody = [each is not None and not each[1] for each in bare]
    gaps = np.array([*names_nobody, True])[codes]
    if gaps.any():
        raise RespondentError(
            "SOURCE_PERSON_GAPS",
            f"{SOURCE_PERSON} is missing in {int(gaps.sum())} of "
            f"{len(frame)} rows",
        )
    found = Counter(each for each in bare if each is not None)
    alike = sum(times for times in found.values() if times > 1)
    if alike:
        raise RespondentError(
            "SOURCE_PERSON_ALIKE",
            f"{alike} different ids in {SOURCE_PERSON} are the same but for "
            "blanks around them, and would count as different respondents",
        )
    return sources


def respondent_ids(frame: pd.DataFrame) -> pd.Series:
    """The respondent behind each row: the source, or else the person."""
    sources = _sources(frame)
    return frame["person_id"] if sources is None else sources


def count_respondents(frame: pd.DataFrame, mask: Any) -> int:
    """How many different respondents the rows of ``mask`` hold."""
    return int(respondent_ids(frame)[np.asarray(mask, dtype=bool)].nunique())


def respondent_codes(frame: pd.DataFrame) -> np.ndarray | None:
    """A whole number for each row's respondent, for repeated counts.

    ``None`` without ``source_person_id``: every row then counts, as it
    always has.
    """
    sources = _sources(frame)
    return None if sources is None else pd.factorize(sources)[0]


def count_codes(codes: np.ndarray | None, mask: np.ndarray) -> int:
    """Respondents in ``mask`` by :func:`respondent_codes`, or its rows."""
    if codes is None:
        return int(np.count_nonzero(mask))
    return int(np.unique(codes[mask]).size)


def linked_units(units: Sequence[Any], codes: np.ndarray | None) -> list[Any]:
    """Split units, merged where they share a respondent.

    Units that share one, directly or through a chain, become one unit
    under the smallest of their labels. So a respondent and all copies fall
    on one side of a split. If the units are families, these stay whole
    too; if they are people, a family can be split.
    """
    units = list(units)
    if codes is None:
        return units
    parent = {unit: unit for unit in units}

    def root(unit: Any) -> Any:
        while parent[unit] != unit:
            parent[unit] = parent[parent[unit]]
            unit = parent[unit]
        return unit

    first: dict[int, Any] = {}
    for code, unit in zip(codes.tolist(), units, strict=True):
        low, high = sorted((root(first.setdefault(code, unit)), root(unit)))
        parent[high] = low
    return [root(unit) for unit in units]
