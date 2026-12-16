"""Verify a PSID SPSS setup file against pinned bytes, labels and columns.

PSID use follows the project's data-access record.

PSID variable names are opaque codes, so a reader that maps a name to a
concept is right only while the release keeps that name's label and
columns.  :func:`verify_setup` checks a setup file before any reader
opens a record: the file's SHA-256 first, then, for every variable the
caller names, that the variable is in the ``DATA LIST`` layout, that its
``VARIABLE LABELS`` text matches the expected label once runs of
whitespace are folded, and that its inclusive, one-indexed columns match.

The function knows nothing about any concept.  Readers of any PSID
product pass their own variables, which makes it shareable across them.

A single setup read supplies the hash, unique declarations, unambiguous
folded labels, verified columns and full width. read_verified_columns
checks one records snapshot against its optional digest and the byte
contract below, returning only requested integer columns in file order.

Once record bytes or codes are in memory, exceptions leaving
read_verified_columns, interview_numbers, coded_presence, read_annual_hours
or read_worker_status expose no record bytes or values except row counts.
This covers the message, args, repr, instance attributes and notes, and
both cause and context chains to any depth. For unexpected errors, fault
retains the innermost file name and line number and the nearest built-in
exception class name in method resolution order. The exception's own
class qualifies only if it is a built-in exception by identity.
Traceback frames keep local variables alive, including record bytes.
Callers must never print or store frame locals.
"""

from __future__ import annotations

import builtins
import hashlib
import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

import pandas as pd

from populace_dynamics.data import psid

__all__ = [
    "MISMATCH_KINDS",
    "PsidReadError",
    "SetupMismatch",
    "SetupVariable",
    "VerifiedLayout",
    "coded_presence",
    "family_file_paths",
    "interview_numbers",
    "read_verified_columns",
    "verify_setup",
]

# At most 18 digits, so every accepted token fits in int64.
_INTEGER = re.compile(rb"[0-9]{1,18}")

#: The kinds of mismatch :class:`SetupMismatch` reports.
MISMATCH_KINDS: tuple[str, ...] = (
    "sha256",
    "unparsable",
    "absent",
    "duplicate",
    "ambiguous label",
    "label",
    "columns",
)


class SetupVariable(tuple):
    """An expected ``(label, start, end)``; columns are 1-indexed, inclusive.

    A plain three-tuple works as well; this class only names the fields.
    """

    __slots__ = ()

    def __new__(cls, label: str, start: int, end: int) -> SetupVariable:
        return super().__new__(cls, (label, start, end))

    @property
    def label(self) -> str:
        return self[0]

    @property
    def start(self) -> int:
        return self[1]

    @property
    def end(self) -> int:
        return self[2]


class SetupMismatch(ValueError):
    """A setup file differs from its pinned bytes, labels or columns."""

    def __init__(self, kind: str, variable: str | None = None) -> None:
        if kind not in MISMATCH_KINDS:
            raise ValueError(f"unknown mismatch kind {kind!r}")
        self.kind = kind
        self.variable = variable
        where = "setup file" if variable is None else f"variable {variable}"
        super().__init__(f"PSID setup mismatch: {where}: {kind}")


def _fold(text: str) -> str:
    return " ".join(text.split())


def _expected(variable: str, spec: Mapping | tuple) -> tuple[str, int, int]:
    if isinstance(spec, Mapping):
        label, start, end = spec["label"], spec["start"], spec["end"]
    else:
        label, start, end = spec
    for value in (start, end):
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f"{variable}: columns must be integers")
    if not isinstance(label, str):
        raise TypeError(f"{variable}: label must be a string")
    return label, start, end


@dataclass(frozen=True)
class VerifiedLayout:
    """Inclusive, one-based columns in request order and full record width."""

    columns: Mapping[str, tuple[int, int]]
    record_width: int


def _parse_setup(
    data: bytes,
) -> tuple[list[tuple[str, int, int]], list[tuple[str, str]]]:
    """Use psid's SPSS grammar, retaining repeated declarations for checks."""
    text = (
        data.decode("utf-8", errors="replace")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
    )
    layout = [
        (name, int(start), int(end))
        for block in re.findall(
            r"DATA LIST\b.*?/(.*?)\n\s*\.\s*\n", text, re.DOTALL
        )
        for name, start, end in psid._COLSPEC_RE.findall(block)
    ]
    labels = [
        (name, label.strip())
        for block in re.findall(
            r"VARIABLE LABELS\s*\n(.*?)\n\s*\.\s*\n", text, re.DOTALL
        )
        for name, label in psid._LABEL_RE.findall(block)
    ]
    return layout, labels


def verify_setup(
    setup_path: str | Path,
    *,
    sha256: str,
    variables: Mapping[str, Mapping | tuple],
) -> VerifiedLayout:
    """Return verified columns and record width.

    Raise :class:`SetupMismatch` unless the setup file matches.

    Args:
        setup_path: The SPSS setup (``.sps``) file.
        sha256: The file's expected SHA-256, as lowercase hex.
        variables: Variable name to its expected label and inclusive,
            one-indexed columns: a ``(label, start, end)`` tuple (for
            example a :class:`SetupVariable`) or a mapping with keys
            ``label``, ``start`` and ``end``.

    The hash is checked before the file is parsed.  Labels compare after
    folding runs of whitespace, as :func:`psid.verify_labels` does.
    """

    path = Path(setup_path)
    expected = {
        variable: _expected(variable, spec)
        for variable, spec in variables.items()
    }
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha256.lower():
        raise SetupMismatch("sha256")
    try:
        layout, declarations = _parse_setup(data)
    except ValueError:
        layout, declarations = [], []
    if not layout or not declarations:
        raise SetupMismatch("unparsable")
    occurrences = Counter(name for name, _, _ in layout)
    label_counts = Counter(name for name, _ in declarations)
    folded = Counter(_fold(text) for _, text in declarations)
    labels = dict(declarations)
    columns = {name: (start, end) for name, start, end in layout}
    selected = {}
    for variable, (label, start, end) in expected.items():
        if occurrences[variable] > 1 or label_counts[variable] > 1:
            raise SetupMismatch("duplicate", variable)
        if variable not in columns or variable not in labels:
            raise SetupMismatch("absent", variable)
        actual = _fold(labels[variable])
        if folded[actual] > 1:
            raise SetupMismatch("ambiguous label", variable)
        if actual != _fold(label):
            raise SetupMismatch("label", variable)
        if columns[variable] != (start, end):
            raise SetupMismatch("columns", variable)
        selected[variable] = columns[variable]
    return VerifiedLayout(
        MappingProxyType(selected), max(end for _, _, end in layout)
    )


class PsidReadError(ValueError):
    """A fault in a PSID record file, reported without any record value.

    ``wave`` and ``variable`` say where, ``kind`` says what (a phrase
    with no digit), and ``rows`` counts the records at fault when the
    fault is per record.
    """

    def __init__(
        self,
        wave: int,
        variable: str | None,
        kind: str,
        *,
        rows: int | None = None,
        fault: str | None = None,
    ) -> None:
        self.wave = wave
        self.variable = variable
        self.kind = kind
        self.rows = rows
        self.fault = fault
        where = "records" if variable is None else variable
        message = f"PSID {wave} family file, {where}: {kind}"
        if rows is not None:
            message += f" in {rows} row(s)"
        if fault is not None:
            message += f" ({fault})"
        super().__init__(message)


# Freeze the built-in exception classes before any record processing.
_BUILTIN_EXCEPTIONS = tuple(
    cls
    for cls in vars(builtins).values()
    if isinstance(cls, type) and issubclass(cls, BaseException)
)


def _fault_name(exc: Exception) -> str:
    """Compare by identity even for classes with custom equality."""
    return next(
        base.__name__
        for base in type(exc).__mro__
        if any(base is builtin for builtin in _BUILTIN_EXCEPTIONS)
    )


def _read_error(
    wave: int, exc: Exception, *, reading: bool = False
) -> Exception:
    """Keep deliberate refusals and discard the payload of library errors."""
    if isinstance(exc, (PsidReadError, SetupMismatch)):
        return exc
    kind = (
        "unreadable records"
        if reading and isinstance(exc, OSError)
        else "internal error"
    )
    tb = exc.__traceback__
    while tb.tb_next is not None:
        tb = tb.tb_next
    filename = Path(tb.tb_frame.f_code.co_filename).name
    fault = f"{_fault_name(exc)} at {filename}:{tb.tb_lineno}"
    return PsidReadError(wave, None, kind, fault=fault)


def family_file_paths(
    wave: int, data_dir: str | Path | None = None
) -> tuple[Path, Path]:
    """Return ``(setup, records)`` paths of one wave's family file.

    They are ``<PSID folder>/family/<wave>/FAM<wave>ER.sps`` and
    ``FAM<wave>ER.txt``.  The PSID folder is ``data_dir``, else the
    ``psid`` module's environment variable, else its default.

    Raises:
        FileNotFoundError: If either file is absent.
    """

    base = psid._resolve_data_dir(data_dir) / "family" / str(int(wave))
    setup = base / f"FAM{int(wave)}ER.sps"
    records = base / f"FAM{int(wave)}ER.txt"
    for path in (setup, records):
        if not path.is_file():
            raise FileNotFoundError(f"PSID family file not found: {path}")
    return setup, records


def _record_starts(data: bytes, width: int, wave: int) -> list[int]:
    """Index LF-delimited records without copying the unselected bytes."""
    starts = []
    start = bad = 0
    while start < len(data):
        starts.append(start)
        lf = data.find(b"\n", start)
        if lf == -1:
            end = len(data)
        else:
            end = lf - int(lf > start and data[lf - 1] == 13)
        bad += end - start != width
        start = len(data) if lf == -1 else lf + 1
    if not starts:
        raise PsidReadError(wave, None, "no records")
    if bad:
        raise PsidReadError(wave, None, "record width", rows=bad)
    return starts


def _read_codes(
    data: bytes, layout: VerifiedLayout, wave: int
) -> pd.DataFrame:
    starts = _record_starts(data, layout.record_width, wave)
    out = {}
    for name, (first, last) in layout.columns.items():
        blank = invalid = 0
        values = []
        for offset in starts:
            token = data[offset + first - 1 : offset + last].strip(b" ")
            if not token:
                blank += 1
            elif not _INTEGER.fullmatch(token):
                invalid += 1
            else:
                values.append(int(token))
        if blank:
            raise PsidReadError(wave, name, "blank field", rows=blank)
        if invalid:
            raise PsidReadError(wave, name, "undocumented code", rows=invalid)
        out[name] = values
    return pd.DataFrame(out, index=range(len(starts)), dtype="int64")


def read_verified_columns(
    setup_path: str | Path,
    records_path: str | Path,
    *,
    wave: int,
    sha256: str,
    variables: Mapping[str, Mapping | tuple],
    records_sha256: str | None = None,
) -> pd.DataFrame:
    """Verify the setup and read one int64 column per requested variable.

    Read each file once. Check the optional records_sha256 before parsing.
    LF ends a record and consumes one immediately preceding CR. The final
    terminator is optional. A final LF adds no record. Require at least one
    record and exactly the setup's full width in bytes on every record.
    Inspect only registered fields beyond framing and width. Each field
    holds one to eighteen ASCII digits padded only with ASCII spaces on
    either side. Leading zeros are valid. Spaces alone give "blank field"
    and other invalid tokens give "undocumented code". Preserve request
    order for columns and file order for rows.
    """
    records_path = Path(records_path)
    layout = verify_setup(setup_path, sha256=sha256, variables=variables)
    if not records_path.exists():
        raise FileNotFoundError(records_path)
    reading = True
    try:
        data = records_path.read_bytes()
        reading = False
        if (
            records_sha256 is not None
            and hashlib.sha256(data).hexdigest() != records_sha256.lower()
        ):
            raise PsidReadError(wave, None, "records hash")
        return _read_codes(data, layout, wave)
    except Exception as exc:
        error = _read_error(wave, exc, reading=reading)
    raise error


def interview_numbers(codes: pd.Series, item: Mapping, wave: int) -> pd.Series:
    """Check a family interview number column; return it as ``int64``.

    ``item`` carries the ``variable`` and its ``valid_range``.  The upper
    bound comes from the field width in the variable's format, excluding
    any special codes at the top of the range.
    A non-positive, out-of-range or duplicate number raises
    :class:`PsidReadError` with a count of rows.
    """

    try:
        variable = item["variable"]
        nonpositive = codes.le(0)
        if nonpositive.any():
            raise PsidReadError(
                wave,
                variable,
                "non-positive interview number",
                rows=int(nonpositive.sum()),
            )
        lower, upper = item["valid_range"]
        outside = ~codes.between(lower, upper)
        if outside.any():
            raise PsidReadError(
                wave, variable, "undocumented code", rows=int(outside.sum())
            )
        duplicated = codes.duplicated(keep=False)
        if duplicated.any():
            raise PsidReadError(
                wave,
                variable,
                "duplicate interview number",
                rows=int(duplicated.sum()),
            )
        return codes.astype("int64")
    except Exception as exc:
        error = _read_error(wave, exc)
    raise error


def coded_presence(codes: pd.Series, item: Mapping, wave: int) -> pd.Series:
    """Return a boolean presence column from a coded checkpoint item.

    ``item`` carries the ``variable``, its ``present_codes`` and its
    ``absent_codes``; any other code raises :class:`PsidReadError`.
    """

    try:
        present = codes.isin(item["present_codes"])
        absent = codes.isin(item["absent_codes"])
        undocumented = ~(present | absent)
        if undocumented.any():
            raise PsidReadError(
                wave,
                item["variable"],
                "undocumented code",
                rows=int(undocumented.sum()),
            )
        return present
    except Exception as exc:
        error = _read_error(wave, exc)
    raise error
