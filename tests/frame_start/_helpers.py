"""Builders shared by the frame-start tests. Every value here is invented."""

from __future__ import annotations

import hashlib
import os
import tempfile
from collections.abc import Iterable, Mapping
from contextlib import contextmanager
from pathlib import Path

import numpy as np

from populace_dynamics.frame_start import columns, invented, read_frame

# The dtypes the start lane recorded for the pinned release, from HDF5
# metadata alone. The writer of invented frames must use them.
RELEASE_DTYPES = {
    "person_id": "<i8",
    "person_household_id": "<i8",
    "person_marital_unit_id": "<i8",
    "source_person_id": "|S22",
    "source_year": "<i8",
    "person_support_channel": "|S14",
    "person_support_clone_index": "<i8",
    "age": "<f8",
    "is_female": "|u1",
    "A_SEX": "<i8",
    "A_MARITL": "<i8",
    "A_SPOUSE": "<i8",
    "A_LINENO": "<i8",
    "is_separated": "|u1",
    "is_surviving_spouse": "|u1",
    "employment_income_before_lsr": "<f8",
    "self_employment_income_before_lsr": "<f8",
    "self_employment_income_last_year": "<f8",
    "previous_year_income_available": "|u1",
    "WSAL_VAL": "<i8",
    "SEMP_VAL": "<i8",
    "weeks_worked": "<f8",
    "hours_worked_last_week": "<f8",
    "WKSWORK": "<i8",
    "HRSWK": "<i8",
    "is_self_employed": "|u1",
    "PEIO1COW": "<i8",
    "detailed_occupation_recode": "<i2",
    "social_security_retirement": "<f8",
    "social_security_disability": "<f8",
    "social_security_survivors": "<f8",
    "social_security_dependents": "<f8",
    "SS_VAL": "<i8",
    "RESNSS1": "<i8",
    "RESNSS2": "<i8",
    "is_disabled": "|u1",
    "PEDISDRS": "<i8",
    "PEDISEAR": "<i8",
    "PEDISEYE": "<i8",
    "PEDISOUT": "<i8",
    "PEDISPHY": "<i8",
    "PEDISREM": "<i8",
    "PEINUSYR": "<i8",
    "PENATVTY": "<i8",
    "PRCITSHP": "<i8",
    "household_id": "<i8",
    "household_weight": "<f8",
}


def sha256_of(path: str | os.PathLike) -> str:
    """A file's SHA-256, computed here rather than by the reader."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@contextmanager
def scratch_dir():
    """A temporary folder, for tests that Hypothesis runs many times."""
    with tempfile.TemporaryDirectory(prefix="frame-start-") as folder:
        yield Path(folder)


def _default_person(position: int) -> dict:
    return {
        "person_id": 1_000 + position,
        "person_household_id": 1,
        "person_marital_unit_id": 5_000 + position,
        "source_person_id": f"INV2024{position:015d}".encode("ascii"),
        "source_year": 2024,
        "person_support_channel": b"asec",
        "person_support_clone_index": 0,
        "age": 40.0,
        "A_SEX": 1,
        "A_MARITL": 7,
        "A_LINENO": 1,
    }


def person_table(
    rows: Iterable[Mapping], *, optional: Iterable[str] = ()
) -> np.ndarray:
    """A person table from explicit rows, each a mapping of field overrides.

    Fields a row leaves out take small invented defaults: a 40-year-old,
    never married, alone on line 1 of household 1, on the ``asec`` channel,
    with every other field 0.
    """
    rows = list(rows)
    table = np.zeros(len(rows), dtype=invented.person_dtype(optional))
    table["index"] = np.arange(len(rows))
    for position, row in enumerate(rows):
        values = _default_person(position)
        values.update(row)
        for field, value in values.items():
            table[field][position] = value
    return table


def household_table(ids: Iterable[int], weights: Iterable[float]):
    """A household table with these ids and weights."""
    ids = list(ids)
    table = np.zeros(len(ids), dtype=invented.household_dtype())
    table["index"] = np.arange(len(ids))
    table["household_id"] = ids
    table["household_weight"] = list(weights)
    return table


def households_for(persons: np.ndarray, weight: float = 100.0):
    """One household row, at one weight, for each household the people use."""
    ids = sorted(set(persons["person_household_id"].tolist()))
    return household_table(ids, [weight] * len(ids))


def write_tables(path: Path, person: np.ndarray, household=None) -> Path:
    """Write a person table and its households in the frame layout."""
    if household is None:
        household = households_for(person)
    invented.write_frame_tables(
        path, {"person": person, "household": household}
    )
    return path


def read_rows(folder: Path, rows, *, optional=(), household=None, **kwargs):
    """Write explicit person rows to a file in ``folder`` and read it."""
    path = write_tables(
        folder / "rows.h5", person_table(rows, optional=optional), household
    )
    return read_frame(path, **kwargs)


def with_dtype(table: np.ndarray, field: str, dtype, values=None):
    """A copy of ``table`` with one field stored at another dtype."""
    descr = [
        (name, dtype if name == field else table.dtype.fields[name][0])
        for name in table.dtype.names
    ]
    out = np.zeros(len(table), dtype=descr)
    for name in table.dtype.names:
        if name != field:
            out[name] = table[name]
    if values is not None:
        out[field] = values
    return out


def without_field(table: np.ndarray, field: str) -> np.ndarray:
    """A copy of ``table`` without one field."""
    names = [name for name in table.dtype.names if name != field]
    out = np.zeros(
        len(table), dtype=[(n, table.dtype.fields[n][0]) for n in names]
    )
    for name in names:
        out[name] = table[name]
    return out


def with_field(table: np.ndarray, field: str, dtype, values) -> np.ndarray:
    """A copy of ``table`` with one more field."""
    descr = [(n, table.dtype.fields[n][0]) for n in table.dtype.names]
    out = np.zeros(len(table), dtype=descr + [(field, dtype)])
    for name in table.dtype.names:
        out[name] = table[name]
    out[field] = values
    return out


OPTIONAL_FIELDS = (
    "cps_employment_income_last_year",
    "cps_educational_attainment",
    "A_HGA",
)
HOUSEHOLD_FIELDS = ("household_id", "household_weight")
# Every field the reader may read, written out here from the T1 brief's
# section 3.2 rather than taken from the package, so the test of invariant
# 4 doesn't trust the list it checks.
BRIEF_PERSON_FIELDS = frozenset(
    name for name in RELEASE_DTYPES if name not in HOUSEHOLD_FIELDS
) | frozenset(OPTIONAL_FIELDS)
BRIEF_HOUSEHOLD_FIELDS = frozenset(HOUSEHOLD_FIELDS)


def required_person_fields() -> tuple[str, ...]:
    """The 45 required person fields, in the package's order."""
    return columns.REQUIRED_PERSON_FIELD_NAMES
