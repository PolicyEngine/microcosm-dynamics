"""Read a pinned one-year ACS person file for demography or education.

OP3 uses 2010–2014, including OP5's 2013 start. OP7 and OP8 score 2019
(docs/design/open_population.md §§3.1–3.2 and §4, gate_imm, gate_pop
and gate_entrant_earn). Follow §5.4 (OP3), §7 (order invariance) and
§8 (CONTROL_SOURCE_UNAVAILABLE) for scoring, ordering and pinning
(ruling d1925). The other years serve the mortality lane's education model.
Its test will score 2022, so nobody reads 2022 until that test has a named
gate, or 2018 until its score is recorded.

Callers declare the year and file kind truthfully, supply the capture's
SHA-256, concept map and replicate design, and use a frozen scoring lock
only for scoring. A held-out year opens only for a lock that names one of
its own gates in ACS_HOLDOUT_GATES. We check these declarations and the
bytes. The gate's owner checks that the lock's record exists and is
locked before any read, and that the file is scored once.

The reader returns a result only if the parser read the file to its end
and the SHA-256 of exactly the bytes it read equals the pin. We check the
pin before parsing, then hash the same open file as we parse. Only a parse
failure before the first EOF calls for hashing the unread tail.

We rebuild the map and design before using them. Both construction paths
store the validated design, and each variance calculation uses a fresh
validated design with a binary64 factor.

This reader accepts no callbacks and assumes ordinary inputs and seekable
local files. Keep the selected person columns and one replicate matrix.
The physical line count bounds its rows, so quoted breaks can reserve
extra address space. Limit each parsing chunk by row and character counts
between complete CSV records. A single header or record must fit in memory.

Use rectangular UTF-8 CSV with unique named columns. Each field, including
an undeclared one, may contain up to csv.field_size_limit() characters.
Map exact text codes before conversion. Only an explicit mapping to "" can
mark a missing entry year. Use signed 64-bit decimal integers for age and
reported year. Age must be nonnegative. An ID column of decimal integers
sorts numerically (signed or unsigned 64-bit). Other IDs sort as nonblank
text. Supply nonblank text for other concepts.

Supply finite binary64 weights. The checks below read the person weight
after the map's codes translate it, and replicate weights as written.
Integer arrays and tokens matching [+-]?[0-9]+ must convert exactly.
Decimal and exponent tokens round to the nearest binary64 value, except
that a zero written with an exponent of 10**18 or more, which Decimal
can't hold, is refused as invalid weight text. Refuse a weight with a
space, an underscore or a digit outside ASCII, although Python's float()
reads them; padding left after translation gets the same refusal. Only
replicate weights may be negative, because the Census Bureau subtracts
group quarters estimates from population totals and lets negative
replicate cells stand ("PUMS Accuracy of the Data (2013)", pp. 12-13).
Census ships the nation's person records in two files, so the capture
joins them under one header and pins the result.

Pass masks and replicate estimates as lists, tuples, 1-D arrays
or Series. Use positional booleans in canonical order for masks, with a
matching index for Series. Supply finite binary64 estimates and factors.
We do not defend against tampering with private storage, hostile objects,
resource exhaustion or incorrect capture metadata.
"""

from __future__ import annotations

import csv
import hashlib
import math
import re
import sys
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from decimal import Decimal, InvalidOperation
from io import BufferedIOBase, StringIO, TextIOWrapper
from numbers import Integral, Real
from pathlib import Path
from types import MappingProxyType
from typing import BinaryIO

import numpy as np
import pandas as pd

from populace_dynamics.open_population.conventions import ConventionSource
from populace_dynamics.open_population.errors import (
    ControlSourceUnavailable,
    OpenPopulationError,
)

ACS_YEARS = (*range(2007, 2020), 2022)
ACS_HOLDOUT_GATES: Mapping[int, frozenset[str]] = MappingProxyType(
    {
        2014: frozenset({"gate_imm"}),
        2018: frozenset(),
        2019: frozenset({"gate_pop", "gate_entrant_earn"}),
        2022: frozenset(),
    }
)
ACS_HOLDOUT_YEARS = frozenset(ACS_HOLDOUT_GATES)
REQUIRED_CONCEPTS = (
    "household",
    "person_number",
    "person_weight",
    "age",
    "sex",
    "nativity",
    "citizenship",
    "entry_year",
)
_KEYS = ["household", "person_number"]
_SHA256 = re.compile(r"[0-9a-fA-F]{64}")
_INTEGER = re.compile(r"[+-]?[0-9]+")


class FiveYearFileRefused(OpenPopulationError):
    """Reject pooled files even for locked scoring."""

    code = "FIVE_YEAR_FILE_REFUSED"


class InvalidFileKind(OpenPopulationError):
    """Reject an unrecognized file kind."""

    code = "INVALID_FILE_KIND"


class UnsupportedAcsYear(OpenPopulationError):
    """Reject years outside the supported one-year files."""

    code = "UNSUPPORTED_ACS_YEAR"


class HoldoutReadRefused(OpenPopulationError):
    """Keep each holdout closed without a frozen lock for its own gate."""

    code = "HOLDOUT_READ_REFUSED"


class InvalidConceptMap(OpenPopulationError):
    """Reject an incomplete or ambiguous annual map."""

    code = "INVALID_CONCEPT_MAP"


class InvalidReplicateDesign(OpenPopulationError):
    """Reject an invalid design or an inconsistent replicate count."""

    code = "INVALID_REPLICATE_DESIGN"


class InvalidAcsEstimate(OpenPopulationError):
    """Reject an invalid selection or unrepresentable calculation."""

    code = "INVALID_ACS_ESTIMATE"


def _named(value: object) -> bool:
    return type(value) is str and bool(value.strip())


def _integer(value: object) -> bool:
    return isinstance(value, Integral) and not isinstance(
        value, (bool, np.bool_, np.timedelta64)
    )


def _validated_source(
    source: object, refusal: type[OpenPopulationError]
) -> ConventionSource:
    """Rebuild the source so the caller cannot change the stored record."""
    if type(source) is not ConventionSource:
        raise refusal("supply a ConventionSource")
    try:
        return replace(source)
    except (AttributeError, TypeError, ValueError) as exc:
        raise refusal("incomplete ConventionSource") from exc


def _year(year: int) -> int:
    if _integer(year) and int(year) in ACS_YEARS:
        return int(year)
    if _integer(year) and int(year) in (2005, 2006):
        raise UnsupportedAcsYear(
            "household numbers repeat across states in 2005 and 2006"
        )
    raise UnsupportedAcsYear("request a supported annual file")


def _real(value: Real, refusal: type[OpenPopulationError]) -> float:
    """Refuse booleans, nonfinite values, underflow and inexact integers."""
    if not isinstance(value, Real) or isinstance(
        value, (bool, np.bool_, np.timedelta64)
    ):
        raise refusal("expected a real number")
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError) as exc:
        raise refusal("cannot convert the number") from exc
    if (
        not math.isfinite(number)
        or (number == 0 and value != 0)
        or (isinstance(value, np.floating) and value.dtype.itemsize > 8)
        or (_integer(value) and int(number) != int(value))
    ):
        raise refusal("number outside binary64 support")
    return number


@dataclass(frozen=True)
class ConceptMap:
    """Snapshot one year's column names and exhaustive code translations."""

    year: int
    columns: Mapping[str, str]
    codes: Mapping[str, Mapping[str, str]]
    replicate_weight_columns: tuple[str, ...]
    source: ConventionSource

    def __post_init__(self) -> None:
        source = _validated_source(self.source, InvalidConceptMap)
        if not _integer(self.year):
            raise InvalidConceptMap("supply an integer map year")
        if not isinstance(self.columns, Mapping) or not isinstance(
            self.codes, Mapping
        ):
            raise InvalidConceptMap("supply column and code mappings")
        if not isinstance(self.replicate_weight_columns, (list, tuple)):
            raise InvalidConceptMap("supply a sequence of replicate columns")
        columns = dict(self.columns)
        replicates = tuple(self.replicate_weight_columns)
        names = (*columns.values(), *replicates)
        if not all(map(_named, (*columns, *names))) or len(names) != len(
            set(names)
        ):
            raise InvalidConceptMap("name each source column exactly once")

        codes = {}
        for concept, table in self.codes.items():
            if (
                not _named(concept)
                or concept not in columns
                or not isinstance(table, Mapping)
            ):
                raise InvalidConceptMap("map codes only for named concepts")
            translations = dict(table)
            for raw, canonical in translations.items():
                if type(raw) is not str or type(canonical) is not str:
                    raise InvalidConceptMap("translate text codes to text")
                if not canonical.strip() and not (
                    concept == "entry_year" and canonical == ""
                ):
                    raise InvalidConceptMap("empty canonical value")
            codes[concept] = MappingProxyType(translations)
        object.__setattr__(self, "source", source)
        object.__setattr__(self, "year", int(self.year))
        object.__setattr__(self, "columns", MappingProxyType(columns))
        object.__setattr__(self, "codes", MappingProxyType(codes))
        object.__setattr__(self, "replicate_weight_columns", replicates)


@dataclass(frozen=True, slots=True)
class ReplicateDesign:
    """Require the replicate count and variance multiplier together."""

    count: int
    factor: float
    source: ConventionSource

    def __post_init__(self) -> None:
        source = _validated_source(self.source, InvalidReplicateDesign)
        if not _integer(self.count) or self.count <= 0:
            raise InvalidReplicateDesign("supply a positive integer count")
        factor = _real(self.factor, InvalidReplicateDesign)
        if factor <= 0:
            raise InvalidReplicateDesign("supply a positive factor")
        object.__setattr__(self, "source", source)
        object.__setattr__(self, "count", int(self.count))
        object.__setattr__(self, "factor", factor)


@dataclass(frozen=True, slots=True)
class ScoringLock:
    """Identify a gate and its frozen scoring record (design §5.4, OP3)."""

    gate: str
    frozen_sha256: str
    source: ConventionSource

    def __post_init__(self) -> None:
        self._validate()

    def _validate(self) -> None:
        source = _validated_source(self.source, HoldoutReadRefused)
        source.require_frozen(HoldoutReadRefused, "scoring")
        if not _named(self.gate) or not (
            type(self.frozen_sha256) is str
            and _SHA256.fullmatch(self.frozen_sha256)
        ):
            raise HoldoutReadRefused("name a gate and its frozen SHA-256")


def _validated_design(design: ReplicateDesign, count: int) -> ReplicateDesign:
    """Return the design whose normalized fields passed validation."""
    if type(design) is not ReplicateDesign:
        raise InvalidReplicateDesign("supply a ReplicateDesign")
    try:
        design = replace(design)
    except (AttributeError, TypeError) as exc:
        raise InvalidReplicateDesign("incomplete design") from exc
    if design.count != count:
        raise InvalidReplicateDesign("supply a design matching the replicates")
    return design


def _parse_integer(token: str) -> int:
    """Read an integer token, however many zeros lead it."""
    try:
        return int(token)
    except ValueError as exc:
        # Python caps the digits int() reads, and leading zeros count.
        digits = token.lstrip("+-").lstrip("0") or "0"
        if len(digits) > 20:
            raise ControlSourceUnavailable("integer too large") from exc
        return -int(digits) if token.startswith("-") else int(digits)


def _integer_column(values: pd.Series, name: str) -> pd.Series:
    """Keep nullable years and large identifiers out of float storage."""
    if (
        name in _KEYS
        and all(map(_named, values))
        and any(not _INTEGER.fullmatch(value) for value in values)
    ):
        return pd.Series(values.tolist(), dtype=object)

    integers = []
    for value in values:
        if name == "entry_year" and (value is pd.NA or value is None):
            integers.append(pd.NA)
        elif _integer(value):
            integers.append(int(value))
        elif type(value) is str and _INTEGER.fullmatch(value):
            integers.append(_parse_integer(value))
        else:
            raise ControlSourceUnavailable(f"invalid {name}")

    if name == "age" and any(value < 0 for value in integers):
        raise ControlSourceUnavailable("negative age")
    dtype = "Int64" if name == "entry_year" else "int64"
    if name in _KEYS and any(value >= 2**63 for value in integers):
        dtype = "uint64"
    # Check bounds before pandas can round a mixed column via float.
    limits = np.iinfo(dtype.lower())
    if any(
        value is not pd.NA and not limits.min <= value <= limits.max
        for value in integers
    ):
        raise ControlSourceUnavailable(f"{name} outside integer range")
    return pd.Series(integers, dtype=dtype)


def _check_integer_weights(
    values: pd.Series | np.ndarray, weights: np.ndarray
) -> None:
    """Compare Python integers only where conversion could lose a unit."""
    for i in np.flatnonzero(np.abs(weights) >= 2**53):
        if isinstance(values, pd.Series):
            token = values.iat[i]
            if not _INTEGER.fullmatch(token):
                continue
            # Leading zeros can exceed Python's digit limit for int(text).
            original = Decimal(token)
        else:
            original = values.flat[i]
        number = weights.flat[i]
        if not math.isfinite(number) or int(number) != int(original):
            raise ControlSourceUnavailable("inexact integer weight")


def _parse_weights(text: pd.Series) -> np.ndarray:
    """Convert decimal text and distinguish true zeros from underflow."""
    # float() also reads padding, underscores and other scripts' digits,
    # which the exactness check would miss. This costs far less per token
    # than matching each one.
    characters = "".join(text).encode()
    if characters.translate(None, b"0123456789+-.eE"):
        raise ControlSourceUnavailable("invalid weight text")
    try:
        weights = text.to_numpy(dtype=np.float64)
        zeros = text[weights == 0].unique()
        underflow = any(not Decimal(token).is_zero() for token in zeros)
    except (TypeError, OverflowError, InvalidOperation, ValueError) as exc:
        raise ControlSourceUnavailable("invalid weight text") from exc
    if underflow:
        raise ControlSourceUnavailable("weight underflow")
    _check_integer_weights(text, weights)
    return weights


def _weights(values: np.ndarray, *, signed: bool) -> np.ndarray:
    """Validate numeric weights without casting booleans."""
    if type(values) is not np.ndarray or values.dtype.kind not in "iuf":
        raise ControlSourceUnavailable("supply numeric weights")
    if values.dtype.itemsize > 8:
        raise ControlSourceUnavailable("weights exceed binary64 precision")
    weights = values.astype(np.float64, copy=False)
    if not np.isfinite(weights).all():
        raise ControlSourceUnavailable("weights must be finite")
    if values.dtype.kind in "iu":
        _check_integer_weights(values, weights)
    if not signed and (weights < 0).any():
        raise ControlSourceUnavailable("person weights cannot be negative")
    return weights


def _canonical_persons(persons: pd.DataFrame) -> pd.DataFrame:
    """Build a fresh frame with immutable cells and a positional index."""
    if (
        not isinstance(persons, pd.DataFrame)
        or not all(map(_named, persons.columns))
        or not persons.columns.is_unique
        or not set(REQUIRED_CONCEPTS).issubset(persons.columns)
    ):
        raise ControlSourceUnavailable("invalid canonical columns")
    extra = sorted(set(persons.columns) - set(REQUIRED_CONCEPTS))
    columns = {}
    for name in (*REQUIRED_CONCEPTS, *extra):
        values = persons[name]
        if name in (*_KEYS, "age", "entry_year"):
            columns[name] = _integer_column(values, name)
        elif name == "person_weight":
            columns[name] = _weights(values.to_numpy(), signed=False)
        elif all(map(_named, values)):
            columns[name] = pd.Series(values.tolist(), dtype=object)
        else:
            raise ControlSourceUnavailable(f"missing or nontext {name}")

    return _sort_persons(pd.DataFrame(columns))


def _sort_persons(frame: pd.DataFrame) -> pd.DataFrame:
    """Keep the positional index for the matching replicate permutation."""
    if frame.duplicated(_KEYS).any():
        raise ControlSourceUnavailable("duplicate household and person number")
    return frame.sort_values(_KEYS)


@dataclass(frozen=True, init=False, eq=False)
class AcsYear:
    """Own a sorted canonical frame and its aligned replicate weights.

    Direct construction accepts canonical columns, numeric weights and
    missing entry years as None or pd.NA. Pair rows by position. Only
    read_acs_year opens files and enforces the file access rules.
    Copy caller inputs on construction. Return a copy of the persons
    and a read-only view of the stored replicate matrix.
    """

    year: int
    _persons: pd.DataFrame = field(repr=False)
    _replicate_weights: np.ndarray = field(repr=False)
    design: ReplicateDesign

    def __init__(
        self,
        year: int,
        persons: pd.DataFrame,
        replicate_weights: np.ndarray,
        design: ReplicateDesign,
    ) -> None:
        year = _year(year)
        frame = _canonical_persons(persons)
        if (
            type(replicate_weights) is not np.ndarray
            or replicate_weights.ndim != 2
            or len(replicate_weights) != len(frame)
        ):
            raise InvalidReplicateDesign("supply a row per person")
        design = _validated_design(design, replicate_weights.shape[1])
        # Advanced indexing copies even an already sorted matrix.
        weights = _weights(replicate_weights, signed=True)
        weights = weights[frame.index.to_numpy()]
        self._store(year, frame, weights, design)

    def _store(
        self,
        year: int,
        frame: pd.DataFrame,
        weights: np.ndarray,
        design: ReplicateDesign,
    ) -> None:
        """Take ownership of validated, sorted rows and aligned weights."""
        frame.index = pd.RangeIndex(len(frame))
        weights.flags.writeable = False
        object.__setattr__(self, "year", year)
        object.__setattr__(self, "_replicate_weights", weights)
        object.__setattr__(self, "_persons", frame)
        object.__setattr__(self, "design", design)

    @property
    def persons(self) -> pd.DataFrame:
        """Return the canonical rows in household and person order."""
        frame = self._persons.copy(deep=True)
        frame.columns = self._persons.columns.copy(deep=True)
        return frame

    @property
    def replicate_weights(self) -> np.ndarray:
        """View read-only weights in person and declared replicate order."""
        return self._replicate_weights.view()

    def __eq__(self, other: object) -> bool:
        return (
            isinstance(other, AcsYear)
            and self.year == other.year
            and self.design == other.design
            and self._persons.equals(other._persons)
            and np.array_equal(
                self._replicate_weights, other._replicate_weights
            )
        )


_BLOCK_BYTES = 1024 * 1024
_CHUNK_ROWS = 16_384
_CHUNK_CHARS = 8 * 1024 * 1024


def _check_digest(stream: BinaryIO, expected: str) -> int:
    """Pin the bytes and bound the row count without interpreting CSV."""
    digest = hashlib.sha256()
    breaks = 0
    last = b""
    while block := stream.read(_BLOCK_BYTES):
        digest.update(block)
        breaks += block.count(b"\n") + block.count(b"\r")
        breaks -= block.count(b"\r\n")
        if last == b"\r" and block.startswith(b"\n"):
            breaks -= 1
        last = block[-1:]
    if digest.hexdigest() != expected:
        raise ControlSourceUnavailable("SHA-256 mismatch")
    # Count a final unterminated line and exclude the header. A quoted
    # newline can only raise this bound. Never fill those spare rows.
    return max(0, breaks + (last not in (b"", b"\r", b"\n")) - 1)


class _HashedInput(BufferedIOBase):
    """Hash the second pass below text decoding and newline handling."""

    def __init__(self, stream: BinaryIO):
        self.stream = stream
        self.digest = hashlib.sha256()
        self.nul = False
        self.eof = False

    def readable(self) -> bool:
        return True

    def read1(self, size: int = -1) -> bytes:
        if self.eof or size == 0:
            return b""
        block = self.stream.read(_BLOCK_BYTES if size < 0 else size)
        if not block:
            self.eof = True
            return block
        self.digest.update(block)
        self.nul |= b"\x00" in block
        return block

    def verify(self, expected: str, *, parsed: bool) -> None:
        """Distinguish a changed file from an early parsing failure."""
        if not parsed and not self.eof:
            while self.read1(_BLOCK_BYTES):
                pass
        if not self.eof or self.digest.hexdigest() != expected:
            raise ControlSourceUnavailable("annual file changed while reading")
        if self.nul:
            raise ControlSourceUnavailable("unexpected NUL in CSV")


def _selected_columns(
    text: str, columns: list[str], count: int
) -> pd.DataFrame:
    """Keep only declared columns, preserving their unconverted text."""
    raw = pd.read_csv(
        StringIO(text, newline=""),
        encoding="utf-8",
        usecols=columns,
        dtype=str,
        na_filter=False,
        skip_blank_lines=False,
    )
    if not raw.columns.is_unique or set(raw) != set(columns):
        raise ControlSourceUnavailable("unexpected selected columns")
    if len(raw) != count:
        raise ControlSourceUnavailable("inconsistent CSV row count")
    return raw


def _read_columns(
    stream: TextIOWrapper, columns: list[str]
) -> Iterator[pd.DataFrame]:
    """Give pandas complete, width-checked records with the original header."""
    lines: list[str] = []
    chars = 0

    def capture() -> Iterator[str]:
        nonlocal chars
        for index, line in enumerate(stream):
            lines.append(line)
            chars += len(line)
            # Let each parser consume exactly one optional signature.
            yield line.removeprefix("\ufeff") if index == 0 else line

    try:
        rows = csv.reader(capture(), strict=True)
        header = next(rows, [])
        if (
            not all(map(_named, header))
            or len(header) != len(set(header))
            or not set(columns).issubset(header)
        ):
            raise ControlSourceUnavailable("missing or duplicate column")
        prefix = "".join(lines)
        header_end = rows.line_num
        lines.clear()
        chars = count = 0
        for row in rows:
            if len(row) != len(header):
                raise ControlSourceUnavailable("inconsistent CSV row width")
            count += 1
            if count >= _CHUNK_ROWS or chars >= _CHUNK_CHARS:
                yield _selected_columns(
                    prefix + "".join(lines), columns, count
                )
                lines.clear()
                chars = count = 0

        # A header alone still needs a frame with the declared schema.
        if count or rows.line_num == header_end:
            yield _selected_columns(prefix + "".join(lines), columns, count)
    except ControlSourceUnavailable:
        raise
    except (csv.Error, ValueError, TypeError, OverflowError) as exc:
        raise ControlSourceUnavailable("invalid CSV") from exc


def _chunk_column(
    values: pd.Series, name: str, concept_map: ConceptMap
) -> pd.Series:
    """Convert a selected column, keeping the spelling of every ID."""
    if name in concept_map.codes:
        table = concept_map.codes[name]
        if not values.isin(table).all():
            raise ControlSourceUnavailable(f"unknown code for {name}")
        values = values.map(dict(table))
        if name == "entry_year":
            values = values.astype(object).mask(values == "", pd.NA)
    if name in _KEYS:
        return pd.Series(
            values.to_numpy(dtype=object, copy=True), dtype=object
        )
    if name == "person_weight":
        return pd.Series(_weights(_parse_weights(values), signed=False))
    if name in ("age", "entry_year"):
        return _integer_column(values, name)
    # Share repeated immutable category strings within each chunk.
    codes, labels = pd.factorize(values)
    if (codes < 0).any() or not all(map(_named, labels)):
        raise ControlSourceUnavailable(f"missing or nontext {name}")
    return pd.Series(labels.to_numpy(dtype=object)[codes], dtype=object)


def _parse_year(
    stream: TextIOWrapper, capacity: int, concept_map: ConceptMap
) -> tuple[pd.DataFrame, np.ndarray]:
    """Build compact columns and align the matrix one replicate at a time."""
    replicates = concept_map.replicate_weight_columns
    selected = [*concept_map.columns.values(), *replicates]
    parts: dict[str, list[pd.Series]] = {
        name: [] for name in concept_map.columns
    }
    # Column-major storage keeps each gather contiguous. Quoted breaks
    # reserve extra address space, but we touch only the logical rows.
    matrix = np.empty((capacity, len(replicates)), dtype=np.float64, order="F")
    start = 0
    for raw in _read_columns(stream, selected):
        stop = start + len(raw)
        if stop > capacity:
            raise ControlSourceUnavailable("annual file changed while reading")
        for name, column in concept_map.columns.items():
            parts[name].append(_chunk_column(raw[column], name, concept_map))
        for index, column in enumerate(replicates):
            weights = _parse_weights(raw[column])
            matrix[start:stop, index] = _weights(weights, signed=True)
        start = stop
        del raw

    columns = {}
    extra = sorted(set(parts) - set(REQUIRED_CONCEPTS))
    for name in (*REQUIRED_CONCEPTS, *extra):
        values = pd.concat(parts.pop(name), ignore_index=True)
        columns[name] = (
            _integer_column(values, name) if name in _KEYS else values
        )
    frame = _sort_persons(pd.DataFrame(columns, copy=False))
    if not frame.index.equals(pd.RangeIndex(start)):
        order = frame.index.to_numpy()
        for column in matrix[:start].T:
            column[:] = column[order]
    matrix.flags.writeable = False
    return frame, matrix[:start]


def read_acs_year(
    path: str | Path,
    *,
    year: int,
    file_kind: str,
    concept_map: ConceptMap,
    design: ReplicateDesign,
    expected_sha256: str,
    lock: ScoringLock | None = None,
) -> AcsYear:
    """Check access, map and design before opening one pinned file."""
    if type(file_kind) is str and file_kind == "five_year":
        raise FiveYearFileRefused("never read a pooled file")
    if type(file_kind) is not str or file_kind != "one_year":
        raise InvalidFileKind("request a one-year file")
    year = _year(year)
    if year in ACS_HOLDOUT_YEARS and lock is None:
        raise HoldoutReadRefused("supply a scoring lock for the holdout")
    if lock is not None:
        if type(lock) is not ScoringLock:
            raise HoldoutReadRefused("invalid scoring lock")
        try:
            lock._validate()
        except AttributeError as exc:
            raise HoldoutReadRefused("incomplete scoring lock") from exc
        if year in ACS_HOLDOUT_YEARS and (
            lock.gate not in ACS_HOLDOUT_GATES[year]
        ):
            raise HoldoutReadRefused("this gate does not score the holdout")
    if type(concept_map) is not ConceptMap:
        raise InvalidConceptMap("supply a ConceptMap")
    try:
        concept_map = replace(concept_map)
    except (AttributeError, TypeError) as exc:
        raise InvalidConceptMap("incomplete concept map") from exc
    if concept_map.year != year:
        raise InvalidConceptMap("supply the requested year's map")
    if not set(REQUIRED_CONCEPTS).issubset(concept_map.columns):
        raise InvalidConceptMap("map every required concept")
    design = _validated_design(
        design, len(concept_map.replicate_weight_columns)
    )

    if type(expected_sha256) is not str or not _SHA256.fullmatch(
        expected_sha256
    ):
        raise ControlSourceUnavailable("supply the expected SHA-256")
    expected = expected_sha256.lower()
    try:
        with Path(path).open("rb") as stream:
            capacity = _check_digest(stream, expected)
            stream.seek(0)
            tracked = _HashedInput(stream)
            with TextIOWrapper(tracked, encoding="utf-8", newline="") as text:
                parsed = False
                try:
                    frame, matrix = _parse_year(text, capacity, concept_map)
                    parsed = True
                finally:
                    tracked.verify(expected, parsed=parsed)
    except ControlSourceUnavailable:
        raise
    except (OSError, TypeError, ValueError, OverflowError) as exc:
        raise ControlSourceUnavailable("cannot read annual file") from exc

    result = object.__new__(AcsYear)
    result._store(year, frame, matrix, design)
    return result


Mask = list[bool] | tuple[bool, ...] | np.ndarray | pd.Series


def _selection(acs: AcsYear, mask: Mask) -> np.ndarray:
    if type(acs) is not AcsYear:
        raise InvalidAcsEstimate("supply an AcsYear")
    if isinstance(mask, pd.Series) and not mask.index.equals(
        acs._persons.index
    ):
        raise InvalidAcsEstimate("mask index must match the persons")
    if (
        not isinstance(mask, (list, tuple, np.ndarray, pd.Series))
        or (isinstance(mask, np.ndarray) and mask.ndim != 1)
        or isinstance(mask, np.ma.MaskedArray)
        or len(mask) != len(acs._persons)
        or not all(isinstance(x, (bool, np.bool_)) for x in mask)
    ):
        raise InvalidAcsEstimate("supply one boolean per person")
    return np.asarray(mask, dtype=bool)


def _sum(weights: np.ndarray, selected: np.ndarray) -> float:
    try:
        return math.fsum(weights[selected])
    except OverflowError as exc:
        raise InvalidAcsEstimate(
            "summing the weights overflowed binary64"
        ) from exc


def weighted_total(acs: AcsYear, mask: Mask) -> float:
    """Sum person weights for the selected rows in canonical order."""
    selected = _selection(acs, mask)
    return _sum(acs._persons["person_weight"].to_numpy(), selected)


def replicate_variance(
    estimate: float,
    replicate_estimates: (
        list[float] | tuple[float, ...] | np.ndarray | pd.Series
    ),
    design: ReplicateDesign,
) -> float:
    """Scale the sum of squared differences from the main estimate."""
    if (
        not isinstance(
            replicate_estimates, (list, tuple, np.ndarray, pd.Series)
        )
        or isinstance(replicate_estimates, np.ma.MaskedArray)
        or (
            isinstance(replicate_estimates, np.ndarray)
            and replicate_estimates.ndim != 1
        )
    ):
        raise InvalidAcsEstimate("supply a vector of replicate estimates")
    design = _validated_design(design, len(replicate_estimates))
    return _variance(estimate, replicate_estimates, design)


def _variance(
    estimate: float,
    replicate_estimates: Iterable[float],
    design: ReplicateDesign,
) -> float:
    """Apply the validated design to the matching replicate estimates."""
    center = _real(estimate, InvalidAcsEstimate)
    squares = []
    for value in replicate_estimates:
        delta = _real(value, InvalidAcsEstimate) - center
        square = delta * delta
        if delta and square < sys.float_info.min:
            raise InvalidAcsEstimate("squared difference underflows")
        squares.append(square)
    try:
        total = math.fsum(squares)
    except OverflowError as exc:
        raise InvalidAcsEstimate("sum of squares overflows") from exc
    result = design.factor * total
    if not math.isfinite(result) or (total and not result):
        raise InvalidAcsEstimate("variance outside binary64 range")
    return result


def weighted_total_with_variance(
    acs: AcsYear, mask: Mask
) -> tuple[float, float]:
    """Use the same selection for the main and each replicate estimate."""
    selected = _selection(acs, mask)
    design = _validated_design(acs.design, acs._replicate_weights.shape[1])
    estimate = _sum(acs._persons["person_weight"].to_numpy(), selected)
    replicates = [
        _sum(column, selected) for column in acs._replicate_weights.T
    ]
    return estimate, _variance(estimate, replicates, design)
