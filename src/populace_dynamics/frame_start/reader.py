"""Read Microcosm's US frame into the person and household start tables.

``frame_structure`` reads HDF5 metadata only. ``read_frame`` is the one
function that reads values, and it reads only the fields
:mod:`~populace_dynamics.frame_start.columns` lists, by name.

``read_frame`` refuses the pinned release unless the caller passes the token
of a registered entry point. ``REGISTERED_ENTRY_POINTS`` starts empty, so
today every read of the real file refuses. A later, registered run adds its
name here by pull request.

No exception this module raises carries a cell value. Library errors at the
read become :class:`FrameReadError` with the entity and the column alone,
and a value problem is reported as a count of rows.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from collections import OrderedDict
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

import numpy as np
import pandas as pd

from . import columns, pin

REGISTERED_ENTRY_POINTS: frozenset[str] = frozenset()

# Tokens are keyed per process, so a token exists only where
# ``entry_point_token`` issued it.
_TOKEN_KEY = secrets.token_bytes(32)

_HASH_CACHE_SIZE = 128
_HASH_CACHE: OrderedDict[tuple, str] = OrderedDict()

_KIND_WORDS = MappingProxyType(
    {
        "b": "booleans",
        "i": "signed integers",
        "u": "unsigned integers",
        "f": "floats",
        "c": "complex numbers",
        "S": "bytes",
        "U": "unicode text",
        "O": "objects",
        "V": "records",
        "M": "datetimes",
        "m": "timedeltas",
    }
)

_INT64_MAX = np.iinfo(np.int64).max


# --------------------------------------------------------------------------
# Errors
# --------------------------------------------------------------------------


class FrameError(Exception):
    """Base class of every error the frame reader raises."""


class RealFrameRefused(FrameError, PermissionError):
    """The file is the pinned release, and no registered token came with it."""


class UnregisteredEntryPoint(FrameError, LookupError):
    """``entry_point_token`` was asked for a name that is not registered."""


class MissingFrameColumn(FrameError, LookupError):
    """A required column is missing from the file, or from a read frame."""

    def __init__(self, entity: str, column: str):
        self.entity = entity
        self.column = column
        super().__init__(f"the {entity} table has no {column} column")


class FrameReadError(FrameError, ValueError):
    """The file could not be read as a frame.

    The message names the entity and the column, never a value.
    """

    def __init__(
        self,
        entity: str | None,
        column: str | None,
        reason: str,
        *,
        message: str | None = None,
    ):
        self.entity = entity
        self.column = column
        self.reason = reason
        if message is None:
            if entity and column:
                message = f"{entity} table, {column} column: {reason}"
            elif entity:
                message = f"{entity} table: {reason}"
            else:
                message = reason
        super().__init__(message)


class FrameValueError(FrameReadError):
    """Rows hold values the reader can't accept. It reports a count only."""

    def __init__(self, entity: str, column: str, count: int, what: str):
        self.count = int(count)
        verb = "row holds" if self.count == 1 else "rows hold"
        reason = f"{self.count} {verb} {what} in the {entity} table"
        super().__init__(entity, column, reason, message=reason)


class FrameLinkError(FrameReadError):
    """``strict=True`` and the two views of a couple disagree."""

    def __init__(self, counts: dict[str, int]):
        self.counts = dict(counts)
        listed = ", ".join(f"{name} {value}" for name, value in counts.items())
        super().__init__(
            "person",
            None,
            f"the spouse links disagree ({listed})",
        )


# --------------------------------------------------------------------------
# Results
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class TableStructure:
    """One table's metadata: its row count and its fields' dtypes."""

    name: str
    rows: int
    fields: tuple[tuple[str, str], ...]

    @property
    def field_names(self) -> tuple[str, ...]:
        return tuple(name for name, _ in self.fields)

    @property
    def dtypes(self) -> MappingProxyType:
        return MappingProxyType(dict(self.fields))


@dataclass(frozen=True)
class FrameStructure:
    """Every table in a frame file, from HDF5 metadata alone."""

    file_name: str
    tables: MappingProxyType

    @property
    def entities(self) -> tuple[str, ...]:
        """Table names other than pandas' bookkeeping ones (``_...``)."""
        return tuple(name for name in self.tables if not name.startswith("_"))


@dataclass(frozen=True, eq=False)
class StartFrame:
    """The person and household tables the projections start from.

    ``persons`` has one row per person in file order, and ``households`` one
    row per household in file order. Compare two frames with
    ``pandas.testing.assert_frame_equal`` on each table and ``==`` on
    ``provenance``.
    """

    persons: pd.DataFrame
    households: pd.DataFrame
    provenance: MappingProxyType


# --------------------------------------------------------------------------
# Entry points and hashing
# --------------------------------------------------------------------------


def _token_for(name: str) -> str:
    return hmac.new(
        _TOKEN_KEY, name.encode("utf-8", "surrogatepass"), hashlib.sha256
    ).hexdigest()


def entry_point_token(name: str) -> str:
    """Return the token of a registered entry point.

    Raises :class:`UnregisteredEntryPoint` for any name not in
    ``REGISTERED_ENTRY_POINTS``.
    """
    if not isinstance(name, str) or name not in REGISTERED_ENTRY_POINTS:
        raise UnregisteredEntryPoint(
            f"{name!r} is not a registered entry point"
        )
    return _token_for(name)


def _entry_point_for(token: Any) -> str | None:
    """Return the registered name whose token this is, or ``None``."""
    if not isinstance(token, str):
        return None
    given = token.encode("utf-8", "surrogatepass")
    for name in sorted(REGISTERED_ENTRY_POINTS):
        if hmac.compare_digest(given, _token_for(name).encode("ascii")):
            return name
    return None


def _stat_key(path: str) -> tuple:
    stat = os.stat(path)
    return (
        path,
        stat.st_size,
        stat.st_mtime_ns,
        stat.st_ctime_ns,
        stat.st_ino,
    )


def _hash_with_key(path: str) -> tuple[str, tuple]:
    real = os.path.realpath(path)
    key = _stat_key(real)
    digest = _HASH_CACHE.get(key)
    if digest is None:
        sha = hashlib.sha256()
        with open(real, "rb") as handle:
            for block in iter(lambda: handle.read(1 << 20), b""):
                sha.update(block)
        digest = sha.hexdigest()
        _HASH_CACHE[key] = digest
        while len(_HASH_CACHE) > _HASH_CACHE_SIZE:
            _HASH_CACHE.popitem(last=False)
    else:
        _HASH_CACHE.move_to_end(key)
    return digest, key


def frame_sha256(path: str | os.PathLike) -> str:
    """Return a file's SHA-256.

    The result is cached on the resolved path, size, modification time,
    change time and inode, so a rewritten file is hashed again.
    """
    return _hash_with_key(os.fspath(path))[0]


# --------------------------------------------------------------------------
# Metadata
# --------------------------------------------------------------------------


def _import_h5py():
    import h5py

    return h5py


def _attempt(action, *args):
    """Run a library call: ``(True, result)``, or ``(False, None)`` if it raised.

    A library's exception text can hold a cell value. Callers raise their
    own error after this returns, outside any ``except`` block, so the
    library's exception is never chained to it as ``__context__``.
    """
    try:
        return True, action(*args)
    except Exception:
        return False, None


def _table_structure(name: str, table) -> TableStructure:
    dtype = table.dtype
    fields = tuple(
        (field, dtype.fields[field][0].str) for field in dtype.names
    )
    rows = int(table.shape[0]) if table.shape else 0
    return TableStructure(name=name, rows=rows, fields=fields)


def _read_structure(path: str, h5py) -> dict[str, TableStructure]:
    tables: dict[str, TableStructure] = {}
    with h5py.File(path, "r") as handle:
        for name in sorted(handle.keys()):
            group = handle.get(name)
            if not isinstance(group, h5py.Group):
                continue
            table = group.get("table")
            if not isinstance(table, h5py.Dataset):
                continue
            if table.dtype.names is None:
                continue
            tables[name] = _table_structure(name, table)
    return tables


def frame_structure(path: str | os.PathLike) -> FrameStructure:
    """Return each table's row count, field names and dtypes.

    It reads HDF5 metadata only, never a dataset value, so it runs on any
    file, the pinned release included, with no token.
    """
    path = os.fspath(path)
    h5py = _import_h5py()
    ok, tables = _attempt(_read_structure, path, h5py)
    if not ok:
        raise FrameReadError(
            None, None, "the file could not be read as an HDF5 frame"
        )
    return FrameStructure(
        file_name=os.path.basename(path),
        tables=MappingProxyType(tables),
    )


# --------------------------------------------------------------------------
# Reading
# --------------------------------------------------------------------------


def _find_table(handle, entity: str, h5py):
    group = handle.get(entity)
    return group.get("table") if isinstance(group, h5py.Group) else None


def _entity_table(handle, entity: str, h5py):
    ok, table = _attempt(_find_table, handle, entity, h5py)
    if not ok:
        raise FrameReadError(entity, None, "could not be opened")
    if not isinstance(table, h5py.Dataset) or table.dtype.names is None:
        raise FrameReadError(
            entity, None, "missing, or not a table of records"
        )
    if len(table.shape) != 1:
        raise FrameReadError(entity, None, "not one-dimensional")
    return table


def _kind_words(kinds) -> str:
    return " or ".join(_KIND_WORDS.get(kind, "other values") for kind in kinds)


def _check_storage(table, entity: str, specs) -> None:
    """Check each field's dtype from metadata, before any value is read."""
    for spec in specs:
        dtype = table.dtype.fields[spec.field][0]
        accepted = columns.ACCEPTED_KINDS[spec.storage]
        if dtype.shape != () or dtype.kind not in accepted:
            stored = "arrays" if dtype.shape != () else _kind_words(dtype.kind)
            raise FrameReadError(
                entity,
                spec.field,
                f"stored as {stored}, where the reader expects "
                f"{_kind_words(sorted(accepted))}",
            )


def _present_specs(table, entity: str, required, optional=()):
    names = set(table.dtype.names)
    for spec in required:
        if spec.field not in names:
            raise MissingFrameColumn(entity, spec.field)
    present_optional = tuple(spec for spec in optional if spec.field in names)
    specs = tuple(required) + present_optional
    _check_storage(table, entity, specs)
    return specs, present_optional


def _read_named(table, field_names: list[str]) -> np.ndarray:
    return table.fields(list(field_names))[:]


def _read_fields(table, entity: str, field_names: list[str]) -> np.ndarray:
    """Read the named fields, and only those, in one pass over the table."""
    ok, raw = _attempt(_read_named, table, field_names)
    if ok:
        return raw
    # Find the field that fails, so the error can name it.
    for name in field_names:
        ok, _ = _attempt(_read_named, table, [name])
        if not ok:
            raise FrameReadError(entity, name, "its values could not be read")
    raise FrameReadError(entity, None, "its fields could not be read")


def _as_int64(values: np.ndarray, entity: str, field: str) -> np.ndarray:
    if values.dtype.kind == "u" and values.dtype.itemsize >= 8:
        too_large = int(np.count_nonzero(values > _INT64_MAX))
        if too_large:
            raise FrameValueError(
                entity, field, too_large, f"a {field} too large to store"
            )
    return values.astype(np.int64)


def _as_text(values: np.ndarray, entity: str, field: str) -> np.ndarray:
    ok, text = _attempt(values.astype, str)
    if not ok:
        raise FrameReadError(
            entity, field, "holds bytes that are not ASCII text"
        )
    return text


def _as_flag(values: np.ndarray, entity: str, field: str) -> np.ndarray:
    if values.dtype.kind == "b":
        return values.astype(bool)
    bad = int(np.count_nonzero((values != 0) & (values != 1)))
    if bad:
        raise FrameValueError(
            entity, field, bad, f"a non-flag value in {field}"
        )
    return values.astype(bool)


def _require_values(
    values: np.ndarray, allowed, entity: str, field: str
) -> None:
    bad = int(np.count_nonzero(~np.isin(values, list(allowed))))
    if bad:
        raise FrameValueError(entity, field, bad, f"an unknown {field} value")


def _convert(spec, values: np.ndarray, entity: str):
    """Turn one stored field into its output column."""
    storage = spec.storage
    if storage in (columns.ID, columns.CODE):
        return _as_int64(values, entity, spec.field)
    if storage == columns.FLAG:
        return _as_flag(values, entity, spec.field)
    if storage in (columns.AMOUNT, columns.AGE):
        return values.astype(np.float64)
    if storage == columns.TEXT:
        return _as_text(values, entity, spec.field)
    if storage == columns.TEXT_OR_ID:
        if values.dtype.kind == "S":
            return _as_text(values, entity, spec.field)
        return _as_int64(values, entity, spec.field)
    raise AssertionError(f"unknown storage class {storage!r}")


def _age_top_code(age: np.ndarray) -> np.ndarray:
    finite = np.isfinite(age)
    single_year = (
        finite
        & (age >= 0)
        & (age <= columns.MAX_SINGLE_YEAR_AGE)
        & (np.floor(age) == age)
    )
    top_80 = age == columns.TOP_CODE_80_84
    top_85 = age == columns.TOP_CODE_85_PLUS
    bad = int(np.count_nonzero(~(single_year | top_80 | top_85)))
    if bad:
        raise FrameValueError(
            "person", "age", bad, "an age outside the frame's age codes"
        )
    return np.where(top_80, "80_84", np.where(top_85, "85_plus", "none"))


def _marital_group(codes: np.ndarray) -> np.ndarray:
    known = np.isin(codes, list(columns.MARITAL_GROUPS))
    bad = int(np.count_nonzero(~known))
    if bad:
        raise FrameValueError(
            "person", "A_MARITL", bad, "an unknown A_MARITL code"
        )
    groups = np.empty(len(codes), dtype=object)
    for code, group in columns.MARITAL_GROUPS.items():
        groups[codes == code] = group
    return groups.astype(str)


def _repeat_count(values: np.ndarray) -> int:
    return int(pd.Index(values).duplicated(keep=False).sum())


def _nullable_ids(ids: np.ndarray, positions: np.ndarray):
    """Ids at ``positions``, with ``pd.NA`` where the position is -1."""
    present = positions >= 0
    values = np.zeros(len(positions), dtype=np.int64)
    values[present] = ids[positions[present]]
    return pd.arrays.IntegerArray(values, ~present)


def _spouse_links(
    household: np.ndarray,
    line: np.ndarray,
    spouse: np.ndarray,
    marital_unit: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, dict[str, int]]:
    """Return line-number spouses, marital-unit partners and their counts.

    Both arrays hold the row position of the linked person, or -1.
    """
    n = len(household)
    position = np.arange(n, dtype=np.int64)

    # Line-number spouses: a person with A_SPOUSE above zero links to the one
    # other person in the household whose A_LINENO equals it, and keeps the
    # link only if that person's own link comes back to them.
    wants = spouse > 0
    seekers = pd.DataFrame(
        {
            "seeker": position[wants],
            "household": household[wants],
            "line": spouse[wants],
        }
    )
    holders = pd.DataFrame(
        {"match": position, "household": household, "line": line}
    )
    pairs = seekers.merge(holders, on=["household", "line"], how="inner")
    pairs = pairs[pairs["seeker"] != pairs["match"]]
    per_seeker = pairs.groupby("seeker")["match"].agg(["size", "first"])
    unique = per_seeker[per_seeker["size"] == 1]
    match = np.full(n, -1, dtype=np.int64)
    match[unique.index.to_numpy(dtype=np.int64)] = unique["first"].to_numpy(
        dtype=np.int64
    )
    has_match = match >= 0
    back = np.full(n, -1, dtype=np.int64)
    back[has_match] = match[match[has_match]]
    kept = has_match & (back == position)
    spouse_position = np.where(kept, match, -1)

    # Marital-unit partners: each of a unit of exactly two people.
    unit_sizes = pd.Series(marital_unit).map(
        pd.Series(marital_unit).value_counts()
    )
    in_pair = unit_sizes.to_numpy() == 2
    partner_position = np.full(n, -1, dtype=np.int64)
    pair_rows = position[in_pair]
    order = np.lexsort((pair_rows, marital_unit[in_pair]))
    paired = pair_rows[order]
    first, second = paired[0::2], paired[1::2]
    partner_position[first] = second
    partner_position[second] = first
    has_partner = partner_position >= 0

    split = kept & (
        marital_unit != marital_unit[np.where(kept, spouse_position, 0)]
    )
    counts = {
        "line_number_spouse": int(np.count_nonzero(wants)),
        "kept": int(np.count_nonzero(kept)),
        "dropped_no_unique_match": int(np.count_nonzero(wants & ~has_match)),
        "dropped_not_reciprocal": int(np.count_nonzero(has_match & ~kept)),
        "kept_split_marital_units": int(np.count_nonzero(split)),
        "marital_partner_without_line_link": int(
            np.count_nonzero(has_partner & ~kept)
        ),
    }
    return spouse_position, partner_position, counts


def _check_links(counts: dict[str, int]) -> None:
    disagreements = {
        name: counts[name]
        for name in (
            "dropped_no_unique_match",
            "dropped_not_reciprocal",
            "kept_split_marital_units",
            "marital_partner_without_line_link",
        )
    }
    if any(disagreements.values()):
        raise FrameLinkError(disagreements)


def _build_households(raw: np.ndarray, specs) -> pd.DataFrame:
    out = {
        spec.column: _convert(spec, raw[spec.field], "household")
        for spec in specs
    }
    households = pd.DataFrame(out, columns=list(columns.HOUSEHOLD_COLUMNS))
    ids = households["household_id"].to_numpy()
    repeated = _repeat_count(ids)
    if repeated:
        raise FrameValueError(
            "household", "household_id", repeated, "a repeated household_id"
        )
    weight = households["household_weight"].to_numpy()
    bad = int(np.count_nonzero(~np.isfinite(weight) | (weight < 0)))
    if bad:
        raise FrameValueError(
            "household",
            "household_weight",
            bad,
            "a non-finite or negative household_weight",
        )
    return households


def _build_persons(
    raw: np.ndarray, specs, households: pd.DataFrame, strict: bool
) -> tuple[pd.DataFrame, dict[str, int]]:
    by_field = {
        spec.field: _convert(spec, raw[spec.field], "person") for spec in specs
    }
    out: dict[str, Any] = {
        spec.column: by_field[spec.field]
        for spec in specs
        if spec.column is not None
    }

    person_id = out["person_id"]
    repeated = _repeat_count(person_id)
    if repeated:
        raise FrameValueError(
            "person", "person_id", repeated, "a repeated person_id"
        )

    _require_values(
        out["support_channel"],
        columns.SUPPORT_CHANNELS,
        "person",
        "person_support_channel",
    )
    if columns.EDUCATIONAL_ATTAINMENT in out:
        _require_values(
            out[columns.EDUCATIONAL_ATTAINMENT],
            columns.EDUCATION_VALUES,
            "person",
            columns.EDUCATIONAL_ATTAINMENT,
        )

    out["age_top_code"] = _age_top_code(out["age"])
    out["marital_group"] = _marital_group(out["cps_marital_code"])
    out["annual_hours"] = (
        out["cps_weeks_worked"] * out["cps_usual_weekly_hours"]
    )

    household_index = pd.Index(households["household_id"].to_numpy())
    location = household_index.get_indexer(out["household_id"])
    orphans = int(np.count_nonzero(location < 0))
    if orphans:
        raise FrameValueError(
            "person",
            "person_household_id",
            orphans,
            "a person_household_id with no household row",
        )
    out["person_weight"] = households["household_weight"].to_numpy()[location]

    spouse_position, partner_position, counts = _spouse_links(
        out["household_id"],
        by_field["A_LINENO"],
        by_field["A_SPOUSE"],
        out["marital_unit_id"],
    )
    if strict:
        _check_links(counts)
    out["spouse_person_id"] = _nullable_ids(person_id, spouse_position)
    out["marital_unit_partner_id"] = _nullable_ids(person_id, partner_position)

    optional = [
        spec.column
        for spec in columns.OPTIONAL_PERSON_FIELDS
        if spec.column in out
    ]
    order = list(columns.PERSON_COLUMNS) + optional
    return pd.DataFrame({name: out[name] for name in order}), counts


def read_frame(
    path: str | os.PathLike,
    *,
    token: str | None = None,
    strict: bool = False,
) -> StartFrame:
    """Read a frame file into a :class:`StartFrame`.

    It hashes the file first. If the hash equals ``FRAME_PIN["sha256"]``, it
    raises :class:`RealFrameRefused` unless ``token`` is the token of a
    registered entry point. A file with any other hash reads without one,
    and a token passed with such a file is not checked.

    With ``strict=True`` it raises :class:`FrameLinkError` when any spouse
    link is dropped or the two views of a couple disagree. Otherwise it only
    counts them in ``provenance["spouse_links"]``.
    """
    path = os.fspath(path)
    digest, key_before = _hash_with_key(path)
    matches_pin = digest == str(pin.FRAME_PIN["sha256"])
    entry_point = None
    if matches_pin:
        entry_point = _entry_point_for(token)
        if entry_point is None:
            raise RealFrameRefused(
                "read_frame refuses the pinned frame without the token of a "
                "registered entry point"
            )

    h5py = _import_h5py()
    ok, handle = _attempt(h5py.File, path, "r")
    if not ok:
        raise FrameReadError(
            None, None, "the file could not be opened as HDF5"
        )
    with handle:
        person_table = _entity_table(handle, "person", h5py)
        household_table = _entity_table(handle, "household", h5py)
        person_specs, optional_specs = _present_specs(
            person_table,
            "person",
            columns.REQUIRED_PERSON_FIELDS,
            columns.OPTIONAL_PERSON_FIELDS,
        )
        household_specs, _ = _present_specs(
            household_table, "household", columns.REQUIRED_HOUSEHOLD_FIELDS
        )
        person_fields = [spec.field for spec in person_specs]
        household_fields = [spec.field for spec in household_specs]
        person_raw = _read_fields(person_table, "person", person_fields)
        household_raw = _read_fields(
            household_table, "household", household_fields
        )

    if _stat_key(os.path.realpath(path)) != key_before:
        raise FrameReadError(None, None, "the file changed while it was read")

    households = _build_households(household_raw, household_specs)
    persons, link_counts = _build_persons(
        person_raw, person_specs, households, strict
    )

    provenance = MappingProxyType(
        {
            "file_name": os.path.basename(path),
            "file_size": key_before[1],
            "sha256": digest,
            "matches_pin": matches_pin,
            "entry_point": entry_point,
            "row_counts": MappingProxyType(
                {"person": len(persons), "household": len(households)}
            ),
            "fields_read": MappingProxyType(
                {
                    "person": tuple(person_fields),
                    "household": tuple(household_fields),
                }
            ),
            "optional_columns_present": tuple(
                spec.field for spec in optional_specs
            ),
            "spouse_links": MappingProxyType(link_counts),
        }
    )
    return StartFrame(
        persons=persons, households=households, provenance=provenance
    )


# --------------------------------------------------------------------------
# Accessors
# --------------------------------------------------------------------------


def observed_prior_year_wage(frame: StartFrame) -> pd.Series:
    """The prior-year wage where it was observed, and NaN on every other row.

    Only a row on the ``asec`` channel with ``previous_year_income_available``
    true holds an observed prior-year wage. Other ASEC rows hold the current
    year's wage or 0, and ``puf_tax_detail`` rows hold an imputed value. This
    is the only accessor for a second observed year.

    Raises :class:`MissingFrameColumn` when the file lacked the column, and
    :class:`FrameValueError` when an observed row holds a non-finite value.
    """
    column = columns.PRIOR_YEAR_WAGE
    persons = frame.persons
    if column not in persons.columns:
        raise MissingFrameColumn("person", column)
    observed = (persons["support_channel"] == "asec").to_numpy(
        dtype=bool
    ) & persons["previous_year_income_available"].to_numpy(dtype=bool)
    values = persons[column].to_numpy(dtype=np.float64)
    bad = int(np.count_nonzero(observed & ~np.isfinite(values)))
    if bad:
        raise FrameValueError(
            "person",
            column,
            bad,
            f"a non-finite {column} where the prior-year wage is observed",
        )
    return pd.Series(
        np.where(observed, values, np.nan),
        index=persons.index,
        name="observed_prior_year_wage",
    )


def kish_effective_n(weights) -> float:
    """Kish's effective sample size: the squared sum over the sum of squares.

    Raises ``ValueError`` on an empty, negative, non-finite or all-zero
    input. The messages carry no weight.
    """
    ok, values = _attempt(np.asarray, weights, np.float64)
    if not ok:
        raise ValueError("weights must be numbers")
    if values.ndim != 1:
        raise ValueError("weights must be one-dimensional")
    if values.size == 0:
        raise ValueError("weights are empty")
    if not np.all(np.isfinite(values)):
        raise ValueError("weights hold a non-finite value")
    if np.any(values < 0):
        raise ValueError("weights hold a negative value")
    total = float(np.sum(values))
    squares = float(np.sum(np.square(values)))
    if squares == 0.0:
        raise ValueError("weights are all zero")
    return total * total / squares
