"""Exact-byte PSID job-context reading with separate value adjudication.

PSID use follows the project's data-access record. The reader consumes only
caller-supplied byte records and a pinned setup file; it never discovers or
opens a family data file. This build exercises it on invented records only.

Invariants:
* Every registered variable's exact label and inclusive positions equal its
  pinned setup; setup verification precedes consuming any record.
* Records and tokens must be plain bytes, and person IDs plain strings or
  integers. Only this module's own raw row type is accepted, never a
  subclass that could replace a value. Each token has end - start + 1
  bytes, returned unchanged, with no trimming, decoding, numeric coercion,
  or record-terminator removal. Adjudication and person attachment both
  require plain integers for the wave, earnings year, column positions and
  codebook page, and plain strings for every text field.
* Each listed value code has one disposition, and unverified codes raise in
  the separate registry adjudicator. Government meanings add no unstated
  level. The raw reader does not interpret any value code.
* A unique source family contributes each selected registered row once;
  repeated calls and input permutations yield the same canonical tuple.
  Attachment rejects repeated row IDs and repeated role/slot/item
  combinations within a family, as well as ambiguous person IDs.
* Unknown waves, unknown or absent requested items, and unpinned setup files
  refuse. The registry schema admits no frequency fields.
* Fact identification belongs to the registry's evidence table, which names
  supporting items; all other facts remain awaiting_ce2. Reading a raw token
  confers no fact identification.

The frozen earnings_reference_year is an income-attachment coordinate only.
It does not date a current job, government-employer answer, or state fact.
Earnings components, remuneration splits and reference-period placement are
outside this module. The raw family relation stays available even when the
explicit person attachment broadcasts a family item to several people.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from populace_dynamics.data.psid_covered_earnings_registry import (
    earnings_reference_year,
)
from populace_dynamics.data.psid_job_crosswalk_registry import (
    ITEMS,
    CrosswalkError,
    adjudicate_code,
    verify_setup,
    wave_registry,
)


@dataclass(frozen=True, slots=True)
class RawJobContextToken:
    """One exact source token, with its family, role, slot and provenance."""

    wave: int
    earnings_reference_year: int
    family_interview_raw_token: bytes
    row_id: str
    role: str
    slot: str | None
    item: str
    variable: str
    label: str
    start: int
    end: int
    raw_token: bytes
    setup_relative_path: str
    setup_sha256: str
    codebook_relative_path: str
    codebook_sha256: str
    codebook_page: int


@dataclass(frozen=True, slots=True)
class AdjudicatedJobContextToken:
    """An adjudication beside, and retaining, the unchanged raw token."""

    raw: RawJobContextToken
    adjudication: dict[str, Any]


@dataclass(frozen=True, slots=True)
class PersonJobContextToken:
    """An explicit person link retaining its original family raw row."""

    person_id: str | int
    person_role: str
    raw: RawJobContextToken


def _selected_rows(
    registry: Mapping[str, Any], items: Sequence[str] | None
) -> list[dict[str, Any]]:
    rows = registry["rows"]
    if not rows:
        raise CrosswalkError("wave has no present job-context rows")
    if items is None:
        return sorted(rows, key=lambda row: row["row_id"])
    if isinstance(items, (str, bytes)):
        raise CrosswalkError("items must be a sequence of item names")
    requested = tuple(items)
    if not requested:
        raise CrosswalkError("items must request at least one item")
    if any(type(item) is not str for item in requested):
        raise CrosswalkError("items must contain item names")
    if len(requested) != len(set(requested)):
        raise CrosswalkError("duplicate requested items")
    if set(requested).difference(ITEMS):
        raise CrosswalkError("unknown requested item")
    present = {row["item"] for row in rows}
    if set(requested).difference(present):
        raise CrosswalkError("requested item is absent from this wave")
    return sorted(
        (row for row in rows if row["item"] in requested),
        key=lambda row: row["row_id"],
    )


def _raw_token(
    wave: int,
    family: bytes,
    row: Mapping[str, Any],
    token: bytes,
    registry: Mapping[str, Any],
) -> RawJobContextToken:
    return RawJobContextToken(
        wave=wave,
        earnings_reference_year=earnings_reference_year(wave),
        family_interview_raw_token=family,
        row_id=row["row_id"],
        role=row["role"],
        slot=row["slot"],
        item=row["item"],
        variable=row["variable"],
        label=row["label"],
        start=row["start"],
        end=row["end"],
        raw_token=token,
        setup_relative_path=registry["setup"]["relative_path"],
        setup_sha256=registry["setup"]["sha256"],
        codebook_relative_path=registry["codebook"]["relative_path"],
        codebook_sha256=registry["codebook"]["sha256"],
        codebook_page=row["codebook_page"],
    )


def _slice(record: bytes, spec: Mapping[str, Any]) -> bytes:
    token = record[spec["start"] - 1 : spec["end"]]
    if len(token) != spec["end"] - spec["start"] + 1:
        raise CrosswalkError("fixed-width token width mismatch")
    return token


def read_family_job_context_raw(
    wave: int,
    *,
    setup_path: Path,
    records: Iterable[bytes],
    items: Sequence[str] | None = None,
    registry_dir: Path | None = None,
) -> tuple[RawJobContextToken, ...]:
    """Slice caller-supplied exact-width byte records using pinned metadata.

    ``records`` contains payload bytes with no line terminators. Family keys
    remain bytes, so differently padded keys are distinct. Explicitly asking
    for a documented absent item refuses; ``items=None`` selects all present
    rows. Output order uses raw family bytes and row IDs, not input order.
    """

    registry = wave_registry(wave, directory=registry_dir)
    selected = _selected_rows(registry, items)
    verify_setup(registry, setup_path)
    family_spec = registry["interview"]
    families: set[bytes] = set()
    output = []
    for record in records:
        if type(record) is not bytes:
            raise CrosswalkError("fixed-width records must be bytes")
        if len(record) != registry["record_width"]:
            raise CrosswalkError("fixed-width record width mismatch")
        family = _slice(record, family_spec)
        if family in families:
            raise CrosswalkError("duplicate raw family interview token")
        families.add(family)
        output.extend(
            _raw_token(wave, family, row, _slice(record, row), registry)
            for row in selected
        )
    return tuple(
        sorted(
            output,
            key=lambda row: (row.family_interview_raw_token, row.row_id),
        )
    )


_TEXT_FIELDS = (
    "row_id",
    "role",
    "item",
    "variable",
    "label",
    "setup_relative_path",
    "setup_sha256",
    "codebook_relative_path",
    "codebook_sha256",
)
_INTEGER_FIELDS = (
    "wave",
    "earnings_reference_year",
    "start",
    "end",
    "codebook_page",
)


def _check_raw_row(raw: RawJobContextToken) -> None:
    """Refuse any field whose own type could change how it compares.

    Equal floats and booleans alias integers, a bytearray can change after
    the check, and a str or bytes subclass can define its own equality.
    """
    if type(raw) is not RawJobContextToken:
        raise CrosswalkError("expected a raw job-context token")
    if any(type(getattr(raw, name)) is not int for name in _INTEGER_FIELDS):
        raise CrosswalkError("raw coordinates must be integers")
    if (
        type(raw.raw_token) is not bytes
        or type(raw.family_interview_raw_token) is not bytes
    ):
        raise CrosswalkError("raw tokens must be bytes")
    if any(type(getattr(raw, name)) is not str for name in _TEXT_FIELDS) or (
        raw.slot is not None and type(raw.slot) is not str
    ):
        raise CrosswalkError("raw text fields must be plain strings")
    if len(raw.raw_token) != raw.end - raw.start + 1:
        raise CrosswalkError("raw token provenance or width drift")


def adjudicate_job_context(
    raw_rows: Iterable[RawJobContextToken],
    *,
    registry_dir: Path | None = None,
) -> tuple[AdjudicatedJobContextToken, ...]:
    """Interpret codes separately, retaining the raw input and provenance.

    A stale or forged source coordinate refuses before interpretation.
    Unverified or unlisted value codes raise through ``adjudicate_code``.
    """

    registries: dict[int, dict[str, Any]] = {}
    seen = set()
    output = []
    for raw in raw_rows:
        _check_raw_row(raw)
        if raw.wave not in registries:
            registries[raw.wave] = wave_registry(
                raw.wave, directory=registry_dir
            )
        registry = registries[raw.wave]
        matches = [
            row for row in registry["rows"] if row["row_id"] == raw.row_id
        ]
        if len(matches) != 1:
            raise CrosswalkError("raw row is absent from the wave registry")
        interview = registry["interview"]
        if len(raw.family_interview_raw_token) != (
            interview["end"] - interview["start"] + 1
        ):
            raise CrosswalkError("raw family token width mismatch")
        expected = _raw_token(
            raw.wave,
            raw.family_interview_raw_token,
            matches[0],
            raw.raw_token,
            registry,
        )
        if raw != expected:
            raise CrosswalkError("raw token provenance or width drift")
        key = (raw.wave, raw.family_interview_raw_token, raw.row_id)
        if key in seen:
            raise CrosswalkError("duplicate raw job-context row")
        seen.add(key)
        output.append(
            AdjudicatedJobContextToken(
                raw=raw,
                adjudication=adjudicate_code(matches[0], raw.raw_token),
            )
        )
    return tuple(
        sorted(
            output,
            key=lambda row: (
                row.raw.wave,
                row.raw.family_interview_raw_token,
                row.raw.row_id,
            ),
        )
    )


def attach_person_ids(
    raw_rows: Iterable[RawJobContextToken],
    person_ids: Mapping[bytes, Mapping[str, str | int]],
) -> tuple[PersonJobContextToken, ...]:
    """Attach one wave's raw rows to explicit head/spouse person identities.

    A role-specific row attaches once to its named role. A family row attaches
    once to each explicitly supplied person, retaining its source identity.
    Every raw row and every supplied person must contribute. Ambiguous person
    IDs, missing links, surplus family keys and duplicate source rows refuse.
    The function reads the caller's mappings once, then checks and uses
    only that copy, since a mapping can answer differently on a later read.
    """

    raw = tuple(raw_rows)
    if not isinstance(person_ids, Mapping):
        raise CrosswalkError("person mapping has invalid family or roles")
    copied: dict[Any, dict[Any, Any]] = {}
    for family, roles in person_ids.items():
        if not isinstance(roles, Mapping):
            raise CrosswalkError("person mapping has invalid family or roles")
        copied[family] = dict(roles.items())
    person_ids = copied
    for row in raw:
        _check_raw_row(row)
    if len({row.wave for row in raw}) > 1:
        raise CrosswalkError("person attachment requires one interview wave")
    families = {row.family_interview_raw_token for row in raw}
    if any(type(family) is not bytes for family in person_ids):
        raise CrosswalkError("person mapping has invalid family or roles")
    if set(person_ids) != families:
        raise CrosswalkError("person mapping must match the raw families")
    identities: set[str | int] = set()
    for roles in person_ids.values():
        if not isinstance(roles, Mapping) or any(
            type(role) is not str for role in roles
        ):
            raise CrosswalkError("person mapping has invalid family or roles")
        if not roles or set(roles).difference({"head", "spouse"}):
            raise CrosswalkError("person mapping needs head/spouse roles")
        for person_id in roles.values():
            if type(person_id) is not str and type(person_id) is not int:
                raise CrosswalkError("person IDs must be strings or integers")
            if person_id in identities:
                raise CrosswalkError("person ID has ambiguous family or role")
            identities.add(person_id)
    source_keys = set()
    slot_keys = set()
    output_keys = set()
    attached = set()
    output = []
    for row in raw:
        source_key = (row.family_interview_raw_token, row.row_id)
        if source_key in source_keys:
            raise CrosswalkError("duplicate raw job-context row")
        source_keys.add(source_key)
        slot_key = (
            row.family_interview_raw_token,
            row.role,
            row.slot,
            row.item,
        )
        if slot_key in slot_keys:
            raise CrosswalkError("duplicate raw job-context slot")
        slot_keys.add(slot_key)
        roles = person_ids[row.family_interview_raw_token]
        if row.role == "family":
            target_roles = tuple(sorted(roles))
        elif row.role in roles:
            target_roles = (row.role,)
        else:
            raise CrosswalkError("role-specific row has no person link")
        for role in target_roles:
            person_id = roles[role]
            key = (person_id, row.row_id)
            if key in output_keys:
                raise CrosswalkError("duplicate person job-context row")
            output_keys.add(key)
            attached.add(person_id)
            output.append(PersonJobContextToken(person_id, role, row))
    if attached != identities:
        raise CrosswalkError("a supplied person has no context rows")
    return tuple(
        sorted(
            output,
            key=lambda row: (
                row.raw.family_interview_raw_token,
                row.person_role,
                row.raw.row_id,
            ),
        )
    )
