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

The module also holds the step every label-verified family-file reader
shares, equally free of concepts: :func:`family_file_paths` finds a
wave's ``FAM<wave>ER.sps`` and ``FAM<wave>ER.txt`` in the PSID folder
(resolved as :mod:`populace_dynamics.data.psid` resolves it), and
:func:`read_verified_columns` verifies the setup, then reads only the
named columns with :func:`pandas.read_fwf` and returns their raw integer
codes.  Its faults raise :class:`PsidReadError`, which names the wave,
the variable and the kind of fault, and counts rows instead of quoting
any value.

Invariants (tested in ``tests/psid_readers``):

* The verifier refuses any change.  A changed byte fails the hash; a
  changed label or a shifted column fails its own check even when the
  caller pins the changed file's hash.
* Every refusal raises :class:`SetupMismatch`, naming the variable (or
  none, for the file's hash) and the kind of mismatch, and no label or
  column value.
* One row per record: every physical record gives exactly one row, in
  input order; a blank record or field raises.
* Only the named columns are read and returned.
* No error message carries a value from a record.
* Determinism: the same files and the same expectations give the same
  outcome.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from pathlib import Path

import pandas as pd

from populace_dynamics.data import psid

__all__ = [
    "MISMATCH_KINDS",
    "PsidReadError",
    "SetupMismatch",
    "SetupVariable",
    "coded_presence",
    "family_file_paths",
    "interview_numbers",
    "read_verified_columns",
    "verify_setup",
]

# At most 18 digits, so every accepted token fits in int64.
_INTEGER = re.compile(r"-?[0-9]{1,18}")

#: The kinds of mismatch :class:`SetupMismatch` reports.
MISMATCH_KINDS: tuple[str, ...] = (
    "sha256",
    "unparsable",
    "absent",
    "duplicate",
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


def verify_setup(
    setup_path: str | Path,
    *,
    sha256: str,
    variables: Mapping[str, Mapping | tuple],
) -> None:
    """Raise :class:`SetupMismatch` unless the setup file matches.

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
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != sha256.lower():
        raise SetupMismatch("sha256")
    try:
        labels = psid.parse_sps_labels(path)
        layout = psid.parse_sps_layout(path)
    except ValueError:
        raise SetupMismatch("unparsable") from None
    names = list(layout["name"])
    starts = dict(zip(names, layout["start"], strict=True))
    ends = dict(zip(names, layout["end"], strict=True))
    for variable, (label, start, end) in expected.items():
        occurrences = names.count(variable)
        if occurrences == 0 or variable not in labels:
            raise SetupMismatch("absent", variable)
        if occurrences > 1:
            raise SetupMismatch("duplicate", variable)
        if _fold(labels[variable]) != _fold(label):
            raise SetupMismatch("label", variable)
        if (int(starts[variable]), int(ends[variable])) != (start, end):
            raise SetupMismatch("columns", variable)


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
    ) -> None:
        self.wave = wave
        self.variable = variable
        self.kind = kind
        self.rows = rows
        where = "records" if variable is None else variable
        message = f"PSID {wave} family file, {where}: {kind}"
        if rows is not None:
            message += f" in {rows} row(s)"
        super().__init__(message)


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


def _record_count(records: Path) -> int:
    count = 0
    last = b"\n"
    with records.open("rb") as stream:
        while chunk := stream.read(1 << 20):
            count += chunk.count(b"\n")
            last = chunk[-1:]
    return count + (last != b"\n")


def read_verified_columns(
    setup_path: str | Path,
    records_path: str | Path,
    *,
    wave: int,
    sha256: str,
    variables: Mapping[str, Mapping | tuple],
) -> pd.DataFrame:
    """Verify the setup, then read only ``variables`` as raw integer codes.

    Returns one ``int64`` column per variable, in the order given, and
    one row per physical record, in file order.  Columns come from
    :func:`psid.parse_sps_layout` once :func:`verify_setup` has passed.

    Raises:
        SetupMismatch: If the setup file fails :func:`verify_setup`.
        PsidReadError: If the records cannot be read, if their count
            differs from the file's physical records, or if a field is
            blank or not an integer.
    """

    setup_path = Path(setup_path)
    records_path = Path(records_path)
    verify_setup(setup_path, sha256=sha256, variables=variables)
    names = list(variables)
    layout = psid.parse_sps_layout(setup_path).set_index("name")
    colspecs = [
        (int(layout.loc[name, "start"]) - 1, int(layout.loc[name, "end"]))
        for name in names
    ]
    try:
        physical = _record_count(records_path)
        if physical == 0:
            raise PsidReadError(wave, None, "no records")
        raw = pd.read_fwf(
            records_path,
            colspecs=colspecs,
            names=names,
            header=None,
            dtype=str,
            keep_default_na=False,
            na_filter=False,
            skip_blank_lines=False,
            encoding="ascii",
        )
    except PsidReadError:
        raise
    except (ValueError, UnicodeError, OSError, pd.errors.ParserError):
        raise PsidReadError(wave, None, "unreadable records") from None
    if len(raw) != physical:
        raise PsidReadError(wave, None, "record count mismatch")
    out = {}
    for name in names:
        tokens = raw[name].fillna("").astype(str).str.strip()
        blank = tokens.eq("")
        if blank.any():
            raise PsidReadError(
                wave, name, "blank field", rows=int(blank.sum())
            )
        integer = tokens.map(lambda token: bool(_INTEGER.fullmatch(token)))
        if not integer.all():
            raise PsidReadError(
                wave, name, "undocumented code", rows=int((~integer).sum())
            )
        out[name] = tokens.astype("int64")
    return pd.DataFrame(out, columns=names).reset_index(drop=True)


def interview_numbers(codes: pd.Series, item: Mapping, wave: int) -> pd.Series:
    """Check a family interview number column; return it as ``int64``.

    ``item`` carries the ``variable`` and its ``valid_range``.  The upper
    bound comes from the field width in the variable's format, excluding
    any special codes at the top of the range.
    A non-positive, out-of-range or duplicate number raises
    :class:`PsidReadError` with a count of rows.
    """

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


def coded_presence(codes: pd.Series, item: Mapping, wave: int) -> pd.Series:
    """Return a boolean presence column from a coded checkpoint item.

    ``item`` carries the ``variable``, its ``present_codes`` and its
    ``absent_codes``; any other code raises :class:`PsidReadError`.
    """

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
