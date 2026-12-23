"""Read Microcosm's US frame into the person and household start tables.

``frame_structure`` reads HDF5 metadata only. ``read_frame`` is the one
function that returns values. It loads the entire file into memory and
requests only the named fields from HDF5. The field list is in
:mod:`~populace_dynamics.frame_start.columns`.

``read_frame`` refuses the pinned release unless the caller passes the token
of a registered entry point. ``REGISTERED_ENTRY_POINTS`` starts empty, so
today no token lets the real file through. A later, registered run adds its
name here by pull request.

A read made with a token returns the pinned release or raises. Once
``read_frame`` has read and hashed a file, any digest but the pin's raises
:class:`NotThePinnedFrame` if ``token`` is not ``None``. A run that means to
read the release passes its token, so a file of the same name from another
build can't load in its place. With no token, a file with another digest goes
on to parsing and validation, which can still raise a :class:`FrameError`.

Some errors come before the digest check. A file that can't be opened or
read, isn't a regular file or is longer than ``MAX_FRAME_BYTES`` raises
:class:`FrameReadError`, with or without a token.

Library failures become :class:`FrameReadError` with a stage or field
description. Validation errors report counts without including cell values.
"""

from __future__ import annotations

import builtins
import hashlib
import hmac
import io
import os
import secrets
import stat
from dataclasses import dataclass
from functools import wraps
from types import MappingProxyType
from typing import Any

import numpy as np
import pandas as pd

from . import columns, pin

REGISTERED_ENTRY_POINTS: frozenset[str] = frozenset()

# Forked processes inherit this key. Include the issuing PID in the MAC.
_TOKEN_KEY = secrets.token_bytes(32)

MAX_FRAME_BYTES = 2 * 1024**3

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


class NotThePinnedFrame(FrameError, PermissionError):
    """A token came with the read, and the file is not the pinned release."""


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
    message = f"{os.getpid()}:{name}".encode("utf-8", "surrogatepass")
    return hmac.new(_TOKEN_KEY, message, hashlib.sha256).hexdigest()


def entry_point_token(name: str) -> str:
    """Return the token of a registered entry point.

    Raises :class:`UnregisteredEntryPoint` for any name not in
    ``REGISTERED_ENTRY_POINTS``. A token verifies in a process with the
    issuing process's key and process ID. A forked child inherits the key,
    so the guarantee excludes a descendant that later reuses the issuer's
    process ID. Tokens prevent unregistered calls. Code in this process
    can still rewrite the registry and issue its own tokens.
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


_BUILTIN_ERRORS = {
    id(cls): cls.__name__
    for cls in vars(builtins).values()
    if isinstance(cls, type) and issubclass(cls, BaseException)
}


def _sanitize(function):
    """Discard internal tracebacks and raise outside the library handler.

    The guarantee against exposing cell values covers errors the package
    raises itself and ordinary errors from h5py, NumPy and pandas. A
    :class:`FrameError` raised by code outside the package passes through
    with its text.
    """

    @wraps(function)
    def checked(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except FrameError as error:
            clean = error
        except Exception as error:
            # A library can put arbitrary text even in a class name.
            category = next(
                _BUILTIN_ERRORS[id(cls)]
                for cls in type.__getattribute__(type(error), "__mro__")
                if id(cls) in _BUILTIN_ERRORS
            )
            reason = f"{function.__name__} failed ({category})"
            clean = FrameReadError(None, None, reason)
        except BaseException as error:
            # Preserve control flow without retaining the file or its tables.
            clean = error
        clean.__context__ = clean.__cause__ = None
        raise clean.with_traceback(None)

    return checked


@_sanitize
def frame_sha256(path: str | os.PathLike) -> str:
    """Hash the bytes read during this call. A later read may differ."""
    sha = hashlib.sha256()
    with open(os.fspath(path), "rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            sha.update(block)
    return sha.hexdigest()


def _open_nonblocking(path, flags):
    # Opening a FIFO must not wait for a writer before the file type check.
    return os.open(path, flags | getattr(os, "O_NONBLOCK", 0))


def _frame_bytes(path: str) -> bytes:
    """Return at most ``MAX_FRAME_BYTES`` bytes.

    Refuse a longer file before hashing or parsing anything. Python's
    buffering may fetch a little more from the file than it returns.
    """
    remaining = MAX_FRAME_BYTES + 1
    with open(path, "rb", opener=_open_nonblocking) as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise FrameReadError(None, None, "expected a regular file")
        # A stable regular file usually needs just one allocation. Continue
        # to EOF even after a short read or a change to the reported size.
        request = info.st_size or 1 << 20
        parts = []
        while block := file.read(min(request, remaining)):
            remaining -= len(block)
            if remaining <= 0:
                raise FrameReadError(
                    None, None, "frame exceeds MAX_FRAME_BYTES"
                )
            parts.append(block)
            request = 1 << 20
    return b"".join(parts)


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
    except FrameError:
        raise
    except Exception:
        return False, None


def _field_type(dtype: np.dtype) -> str:
    if dtype.subdtype is None:
        return dtype.str
    element, shape = dtype.subdtype
    return f"{shape}{element.str}"


def _table_structure(name: str, table, dtype: np.dtype) -> TableStructure:
    fields = tuple((field, _field_type(dtype[field])) for field in dtype.names)
    rows = int(table.shape[0]) if table.shape else 1
    return TableStructure(name=name, rows=rows, fields=fields)


def _read_structure(path: str, h5py) -> dict[str, TableStructure]:
    tables: dict[str, TableStructure] = {}
    # A fresh fileobj driver isolates this view from existing HDF5 mounts.
    with open(path, "rb") as file, h5py.File(file, "r") as handle:
        for name in sorted(n for n in handle if isinstance(n, str)):
            required = name in ("person", "household")
            try:
                table = _find_table(handle, name, h5py)
            except FrameReadError:
                if required:
                    raise
                continue
            if not isinstance(table, h5py.Dataset):
                continue
            ok, dtype = _attempt(getattr, table, "dtype")
            if not ok:
                if required:
                    raise FrameReadError(name, None, "unreadable table type")
                continue
            if dtype.names:
                tables[name] = _table_structure(name, table, dtype)
    return tables


@_sanitize
def frame_structure(path: str | os.PathLike) -> FrameStructure:
    """Return each table's row count, field names and dtypes.

    This describes the file as HDF5 read it during this call. It reads
    metadata only, without hashing, loading values or requiring a token.
    Only tables whose types h5py can describe are listed. They must be
    local compound datasets reached by hard links. For person and household,
    indirect links, virtual datasets, external storage and types h5py
    cannot describe raise an error. Unrelated soft and external links are
    skipped without following them. For each table, ``rows`` is the length
    of its first dimension, or 1 if the table has no dimensions.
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


def _hard_child(parent, name: str, entity: str, h5py):
    link = parent.get(name, getlink=True, getclass=True)
    if link is None:
        return None
    if link is not h5py.HardLink:
        raise FrameReadError(entity, None, "expected a hard link")
    return parent.get(name)


def _find_table(handle, entity: str, h5py):
    """Check each link before following it and storage before any read."""
    group = _hard_child(handle, entity, entity, h5py)
    if not isinstance(group, h5py.Group):
        return None
    table = _hard_child(group, "table", entity, h5py)
    if isinstance(table, h5py.Dataset):
        if table.is_virtual:
            raise FrameReadError(entity, None, "virtual dataset")
        if table.external:
            raise FrameReadError(entity, None, "external storage")
        if table.shape is None:
            raise FrameReadError(entity, None, "NULL dataspace")
    return table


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
    """Request only the named fields from HDF5 in one pass over the table."""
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
    if storage == columns.AMOUNT and values.dtype.kind in "iu":
        limit = 2**53
        outside = values > limit
        if values.dtype.kind == "i":
            outside |= values < -limit
        bad = int(np.count_nonzero(outside))
        if bad:
            raise FrameValueError(
                entity,
                spec.field,
                bad,
                f"an out-of-range integer amount in {spec.field}",
            )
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

    # Count all holders, including the seeker, before excluding self-links.
    # Discard ambiguous lines before matching to avoid a many-to-many join.
    wants = spouse > 0
    holders = pd.MultiIndex.from_arrays([household, line])
    unique = ~holders.duplicated(keep=False)
    requested = pd.MultiIndex.from_arrays([household[wants], spouse[wants]])
    index = holders[unique].get_indexer(requested)
    match = np.full(n, -1, dtype=np.int64)
    found = index >= 0
    match[position[wants][found]] = position[unique][index[found]]
    match[match == position] = -1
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
        "kept_without_marital_partner": int(
            np.count_nonzero(kept & ~split & ~has_partner)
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
            "kept_without_marital_partner",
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


def _annual_hours(weeks: np.ndarray, hours: np.ndarray) -> np.ndarray:
    """Multiply as Python integers before checking the signed result."""
    products = weeks.astype(object) * hours.astype(object)
    bad = np.count_nonzero((products < -(2**63)) | (products > _INT64_MAX))
    if bad:
        raise FrameValueError(
            "person",
            "annual_hours",
            bad,
            "an out-of-range annual_hours product",
        )
    return products.astype(np.int64)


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
    out["annual_hours"] = _annual_hours(
        out["cps_weeks_worked"], out["cps_usual_weekly_hours"]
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


@_sanitize
def read_frame(
    path: str | os.PathLike,
    *,
    token: str | None = None,
    strict: bool = False,
) -> StartFrame:
    """Read a frame file into a :class:`StartFrame`.

    It reads the file, hashes it and checks the digest, in that order. A
    file that can't be opened or read, isn't a regular file or is longer
    than ``MAX_FRAME_BYTES`` raises :class:`FrameReadError` before the
    digest check, whatever ``token`` is.

    If the digest equals ``FRAME_PIN["sha256"]``, the check raises
    :class:`RealFrameRefused` unless ``token`` is the token of a registered
    entry point. For any other digest, it raises :class:`NotThePinnedFrame`
    unless ``token`` is ``None``, so even a valid token is refused. Both
    refusals come before the file is parsed. A file that passes the check
    goes on to parsing and validation, which can still raise a
    :class:`FrameError`. So a read made with a token returns the pinned
    frame or raises.

    The whole file, including every column, stays in memory during the
    call. HDF5 decodes only the requested fields. Peak memory is the
    file's bytes, plus those fields as read, plus the arrays made while the
    two tables are built. For an invented file with the pinned frame's row
    counts and size, that came to about 2.7 times the file's size, so allow
    for about three times. Each call hashes and parses the same bytes,
    up to ``MAX_FRAME_BYTES``. Both tables must be stored in those bytes.
    Concurrent writes during the initial read can yield a mixed snapshot.
    The digest identifies bytes only. A modified copy of the pinned file
    has a different digest, so the digest check treats it as any other
    file. With no token it goes on to parsing and validation, and with one
    it is refused.

    Integer amounts must be within ±2**53 for exact conversion to float64.
    Each code must fit in a signed 64-bit integer because the reader
    returns code columns in that format. The exact product of ``WKSWORK``
    and ``HRSWK``, returned as ``annual_hours``, must also fit.
    Either violation raises :class:`FrameValueError`.
    A negative code times a positive value gives a negative product.
    Handle CPS missing codes before interpreting the result as hours worked.

    A spouse request needs a unique holder of the line in the household,
    counting the seeker. Self-links and nonreciprocal matches are dropped.
    The two partner views disagree for ``kept_split_marital_units``,
    ``marital_partner_without_line_link`` or ``kept_without_marital_partner``
    (a kept spouse in the same unit but no two-person pairing).
    ``strict=True`` raises :class:`FrameLinkError` for any disagreement or
    dropped request, even if both partners are missing. Otherwise these
    counts are available in ``provenance["spouse_links"]``.
    """
    path = os.fspath(path)
    data = _frame_bytes(path)
    digest = hashlib.sha256(data).hexdigest()
    matches_pin = digest == str(pin.FRAME_PIN["sha256"])
    entry_point = None
    if matches_pin:
        entry_point = _entry_point_for(token)
        if entry_point is None:
            raise RealFrameRefused(
                "read_frame refuses the pinned frame without the token of a "
                "registered entry point"
            )
    elif token is not None:
        raise NotThePinnedFrame(
            "read_frame reads only the pinned frame when it is passed a "
            "token, and this file is not the pinned frame"
        )

    h5py = _import_h5py()
    ok, opened = _attempt(h5py.File, io.BytesIO(data), "r")
    if not ok:
        raise FrameReadError(
            None, None, "the file could not be opened as HDF5"
        )
    with opened as handle:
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

    households = _build_households(household_raw, household_specs)
    persons, link_counts = _build_persons(
        person_raw, person_specs, households, strict
    )

    provenance = MappingProxyType(
        {
            "file_name": os.path.basename(path),
            "file_size": len(data),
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


@_sanitize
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


@_sanitize
def kish_effective_n(weights) -> float:
    """Kish's effective sample size: the squared sum over the sum of squares.

    Accept every finite, nonnegative vector with a positive weight that
    untyped ``np.asarray(weights)`` represents as booleans, signed or unsigned
    integers, or floats of at most 64 bits per item. Masked arrays are
    refused even with an empty mask. Invalid inputs raise FrameReadError.
    Normalize by the maximum before summing or squaring.
    """
    if isinstance(weights, np.ma.MaskedArray):
        raise FrameReadError(None, None, "weights must not be a masked array")
    ok, values = _attempt(np.asarray, weights)
    if not ok or values.dtype.kind not in "biuf" or values.dtype.itemsize > 8:
        raise FrameReadError(
            None, None, "weights must be real numbers of at most 64 bits"
        )
    if values.ndim != 1:
        raise FrameReadError(None, None, "weights must be one-dimensional")
    if values.size == 0:
        raise FrameReadError(None, None, "weights are empty")
    if not np.all(np.isfinite(values)):
        raise FrameReadError(None, None, "weights hold a non-finite value")
    if np.any(values < 0):
        raise FrameReadError(None, None, "weights hold a negative value")
    values = values.astype(np.float64, copy=False)
    maximum = values.max()
    if maximum == 0.0:
        raise FrameReadError(None, None, "weights are all zero")
    # Ratios below float64 range are negligible beside the unit maximum.
    with np.errstate(under="ignore"):
        normalized = values / maximum
        total = float(np.sum(normalized))
        squares = float(np.sum(np.square(normalized)))
    return total * total / squares
