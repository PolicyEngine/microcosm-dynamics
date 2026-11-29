"""Pinned PSID job-context metadata and explicit value adjudication.

PSID use follows the project's data-access record. This registry contains
metadata only. It opens a named JSON artifact or an SPSS setup, never a
family data file, archive, codebook or questionnaire. Codebook pages and
question identifiers locate the source of each domain; source text never
supplies an inferred missing-value disposition.

Invariants (the reader module supplies the record-attachment checks):

* Each variable's exact label and inclusive columns match its pinned setup.
* A token has end - start + 1 bytes and adjudication retains those bytes.
* Every listed code has exactly one explicit disposition; unverified raises.
* A government level cannot add a level absent from the value's source text.
* Repeated reads and adjudications are deterministic and order independent;
  registry coordinates are unique, so a reader cannot duplicate a slot.
* Unknown waves, items and unpinned setups refuse.
* The closed schema has no frequency, count or percentage fields.
* Only named, substantive fact evidence can establish a fact; all other
  facts remain awaiting_ce2 in the separate CE3 evidence table.

Closed meanings are item specific, plus ``ambiguous`` (at least two named
alternatives). Government: federal, state, local, state_or_local,
government_unspecified, private, other. Employment: employee, self, both,
other. Incorporation: incorporated, not_incorporated, both, other. State: state
(one postal abbreviation in alternatives), frame_category (postal mapping
not established by the source), other. Industry/occupation:
frame_category. Non-substantive meanings exactly equal their disposition:
missing, not_applicable, not_asked or unverified. A frame category alone is
not a claim about a statutory service or employer relationship.
"""

from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy
from pathlib import Path
from typing import Any

from populace_dynamics.data.psid_codebook_extraction import decode_source
from populace_dynamics.data.psid_covered_earnings_registry import (
    STAGED_INTERVIEW_WAVES,
)

SCHEMA_VERSION = "psid_job_crosswalk.v1"
ITEMS = (
    "government_level",
    "industry",
    "occupation",
    "employee_self_or_mixed",
    "incorporation",
    "state_of_residence",
)
FACTS = (
    "domestic_service",
    "agricultural_service",
    "ministerial_service",
    "railroad_covered_employer",
    "religious_order_service",
    "federal_service",
    "foreign_government_service",
    "employer_school_nexus",
)
DISPOSITIONS = frozenset(
    ("substantive", "missing", "not_applicable", "not_asked", "unverified")
)
MEANINGS = {
    "government_level": frozenset(
        (
            "federal",
            "state",
            "local",
            "state_or_local",
            "government_unspecified",
            "private",
            "other",
            "ambiguous",
        )
    ),
    "employee_self_or_mixed": frozenset(
        ("employee", "self", "both", "other", "ambiguous")
    ),
    "incorporation": frozenset(
        ("incorporated", "not_incorporated", "both", "other", "ambiguous")
    ),
    "state_of_residence": frozenset(
        ("state", "frame_category", "other", "ambiguous")
    ),
    "industry": frozenset(("frame_category", "ambiguous")),
    "occupation": frozenset(("frame_category", "ambiguous")),
}
_WAVE_KEYS = frozenset(
    (
        "schema_version",
        "wave",
        "setup",
        "codebook",
        "record_width",
        "interview",
        "rows",
        "absences",
    )
)
_ROW_KEYS = frozenset(
    (
        "row_id",
        "role",
        "slot",
        "item",
        "variable",
        "label",
        "start",
        "end",
        "codebook_page",
        "question",
        "frame",
        "frame_text",
        "universe",
        "values",
    )
)
_VALUE_KEYS = frozenset(
    (
        "code",
        "source_text",
        "disposition",
        "meaning",
        "alternatives",
        "facts",
    )
)
_FIELD_KEYS = frozenset(("variable", "label", "start", "end"))
_ABSENCE_KEYS = frozenset(("role", "slot", "item", "statement"))
_PIN_KEYS = frozenset(("relative_path", "sha256"))
_INTEGER = re.compile(r"-?[0-9]+\Z")
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
_TOKEN = re.compile(rb" *[+-]?[0-9]+ *\Z")
_LAYOUT = re.compile(r"\b([A-Za-z][A-Za-z0-9_]*)\s+(\d+)\s*-\s*(\d+)")
_LABEL = re.compile(r'\b([A-Za-z][A-Za-z0-9_]*)\s+"((?:[^"\n]|"")*)"')


class CrosswalkError(ValueError):
    """An artifact, source pin or token lacks verified interpretation."""


def _keys(value: Any, expected: frozenset[str], context: str) -> None:
    if not isinstance(value, dict) or set(value) != expected:
        raise CrosswalkError(f"Closed {context} schema mismatch")


def _text(value: Any, context: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise CrosswalkError(f"Expected nonempty {context} text")


def _positive_integer(value: Any, context: str) -> None:
    if type(value) is not int or value <= 0:
        raise CrosswalkError(f"Expected positive integer {context}")


def _field(field: dict, *, row: bool = False) -> None:
    if not row:
        _keys(field, _FIELD_KEYS, "interview")
    for key in ("variable", "label"):
        _text(field[key], key)
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", field["variable"]):
        raise CrosswalkError("Invalid variable identifier")
    _positive_integer(field["start"], "start")
    _positive_integer(field["end"], "end")
    if field["end"] < field["start"]:
        raise CrosswalkError("Reversed inclusive columns")


def _context(row: dict) -> tuple[str, str | None, str]:
    if row["role"] not in ("head", "spouse", "family"):
        raise CrosswalkError("Unknown role")
    if row["slot"] is not None:
        _text(row["slot"], "slot")
    if row["item"] not in ITEMS:
        raise CrosswalkError("Unknown item")
    return row["role"], row["slot"], row["item"]


def code_bounds(code: str) -> tuple[int, int]:
    """Return a listed integer or inclusive integer range's bounds."""
    if not isinstance(code, str):
        raise CrosswalkError("Value code must be text")
    parts = code.split(":")
    if len(parts) not in (1, 2) or any(
        not _INTEGER.fullmatch(part) for part in parts
    ):
        raise CrosswalkError("Invalid integer value domain")
    start, end = int(parts[0]), int(parts[-1])
    if end < start:
        raise CrosswalkError("Reversed value domain")
    return start, end


def _value(value: dict, item: str) -> tuple[int, int]:
    _keys(value, _VALUE_KEYS, "value")
    bounds = code_bounds(value["code"])
    _text(value["source_text"], "source")
    disposition = value["disposition"]
    if not isinstance(disposition, str) or disposition not in DISPOSITIONS:
        raise CrosswalkError("Unknown disposition")
    meaning = value["meaning"]
    if not isinstance(meaning, str):
        raise CrosswalkError("Meaning must be text")
    if disposition == "substantive":
        if meaning not in MEANINGS[item]:
            raise CrosswalkError("Meaning outside item's closed vocabulary")
    elif meaning != disposition:
        raise CrosswalkError("Non-substantive meaning/disposition mismatch")
    alternatives = value["alternatives"]
    if not isinstance(alternatives, list):
        raise CrosswalkError("Alternatives must be a list")
    for alternative in alternatives:
        _text(alternative, "alternative")
    if len(set(alternatives)) != len(alternatives):
        raise CrosswalkError("Duplicate named alternative")
    if meaning == "ambiguous" and len(alternatives) < 2:
        raise CrosswalkError("Ambiguous meaning needs named alternatives")
    if item == "state_of_residence" and meaning == "state":
        if len(alternatives) != 1 or not re.fullmatch(
            r"[A-Z]{2}", alternatives[0]
        ):
            raise CrosswalkError("State needs one postal abbreviation")
    if item == "government_level":
        # These complete source phrases establish their stated level. A
        # word inside an aggregate, alternative or negation establishes no
        # individual level. New phrases need an explicit source review.
        level_phrases = {
            "federal": frozenset(("federal government",)),
            "state": frozenset(("state government",)),
            "local": frozenset(
                ("local government", "local government; public school system")
            ),
            "state_or_local": frozenset(
                ("state or local government", "state and local government")
            ),
        }
        if meaning in level_phrases and (
            " ".join(value["source_text"].split()).casefold()
            not in level_phrases[meaning]
        ):
            raise CrosswalkError(
                "Government level lacks source text authority"
            )
    facts = value["facts"]
    if not isinstance(facts, dict) or set(facts).difference(FACTS):
        raise CrosswalkError("Unknown fact")
    if any(
        evidence not in ("establishes", "candidate_only")
        for evidence in facts.values()
    ):
        raise CrosswalkError("Unknown fact evidence disposition")
    if disposition != "substantive" and facts:
        raise CrosswalkError("Non-substantive value cannot carry facts")
    if meaning == "ambiguous" and "establishes" in facts.values():
        raise CrosswalkError("Ambiguous value cannot establish a fact")
    return bounds


def validate_row(row: dict) -> None:
    """Reject undeclared fields, overlapping codes and unsupported meanings."""
    _keys(row, _ROW_KEYS, "row")
    _context(row)
    _field(row, row=True)
    for key in ("row_id", "frame", "frame_text", "universe"):
        _text(row[key], key)
    _positive_integer(row["codebook_page"], "codebook page")
    if row["question"] is not None:
        _text(row["question"], "question")
    values = row["values"]
    if not isinstance(values, list) or not values:
        raise CrosswalkError("Expected nonempty explicit value domain")
    bounds = sorted(_value(value, row["item"]) for value in values)
    if any(
        left[1] >= right[0]
        for left, right in zip(bounds, bounds[1:], strict=False)
    ):
        raise CrosswalkError("Duplicate or overlapping value dispositions")


def _pin(pin: dict, *, suffix: str) -> None:
    _keys(pin, _PIN_KEYS, "source pin")
    _text(pin["relative_path"], "source path")
    path = Path(pin["relative_path"])
    if (
        path.is_absolute()
        or ".." in path.parts
        or path.suffix.lower() != suffix
    ):
        raise CrosswalkError("Invalid metadata relative path")
    if not isinstance(pin["sha256"], str) or not _SHA256.fullmatch(
        pin["sha256"]
    ):
        raise CrosswalkError("Invalid source SHA-256")


def validate_registry(registry: dict) -> None:
    """Validate the closed metadata schema without opening any source."""
    _keys(registry, _WAVE_KEYS, "wave")
    if registry["schema_version"] != SCHEMA_VERSION:
        raise CrosswalkError("Unknown schema version")
    if (
        type(registry["wave"]) is not int
        or registry["wave"] not in STAGED_INTERVIEW_WAVES
    ):
        raise CrosswalkError("Unknown PSID interview wave")
    _pin(registry["setup"], suffix=".sps")
    _pin(registry["codebook"], suffix=".pdf")
    _positive_integer(registry["record_width"], "record width")
    _field(registry["interview"])
    if not isinstance(registry["rows"], list) or not isinstance(
        registry["absences"], list
    ):
        raise CrosswalkError("Rows and absences must be lists")
    row_ids: set[str] = set()
    contexts: set[tuple[str, str | None, str]] = set()
    for row in registry["rows"]:
        validate_row(row)
        context = _context(row)
        if row["row_id"] in row_ids or context in contexts:
            raise CrosswalkError("Duplicate row identifier or context")
        row_ids.add(row["row_id"])
        contexts.add(context)
    for absence in registry["absences"]:
        _keys(absence, _ABSENCE_KEYS, "absence")
        context = _context(absence)
        _text(absence["statement"], "absence statement")
        if context in contexts:
            raise CrosswalkError("Duplicate or contradictory absence")
        contexts.add(context)
    for field in [registry["interview"], *registry["rows"]]:
        if field["end"] > registry["record_width"]:
            raise CrosswalkError("Field exceeds registered record width")
    if not contexts:
        raise CrosswalkError("Wave has no covered items or absences")


def _directory(directory: Path | None) -> Path:
    if directory is not None:
        return Path(directory)
    return (
        Path(__file__).resolve().parents[3]
        / "data"
        / "external"
        / "psid_job_crosswalk_v1"
    )


def _unique_object(pairs: list[tuple[str, Any]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise CrosswalkError("Duplicate JSON field")
        result[key] = value
    return result


def wave_registry(wave: int, directory: Path | None = None) -> dict:
    """Load one registered wave as a fresh, validated JSON object."""
    if type(wave) is not int:
        raise CrosswalkError("Wave must be an integer")
    path = _directory(directory) / f"wave{wave:04d}.json"
    if not path.is_file():
        raise CrosswalkError(f"Unregistered PSID job-crosswalk wave {wave}")
    try:
        registry = json.loads(
            path.read_bytes(), object_pairs_hook=_unique_object
        )
    except (UnicodeError, json.JSONDecodeError) as error:
        raise CrosswalkError("Invalid wave JSON") from error
    validate_registry(registry)
    if registry["wave"] != wave:
        raise CrosswalkError("Wave filename and registry disagree")
    return registry


def registered_waves(directory: Path | None = None) -> tuple[int, ...]:
    """List only waves with valid, individually named metadata artifacts."""
    base = _directory(directory)
    waves = []
    for path in base.glob("wave????.json"):
        match = re.fullmatch(r"wave([0-9]{4})\.json", path.name)
        if match:
            wave = int(match[1])
            wave_registry(wave, base)
            waves.append(wave)
    return tuple(sorted(waves))


def verify_setup(registry: dict, setup_path: Path) -> None:
    """Read an SPSS setup only, verifying its bytes, labels and columns."""
    validate_registry(registry)
    path = Path(setup_path)
    if path.suffix.lower() != ".sps":
        raise CrosswalkError("Expected a pinned SPSS setup file")
    relative_parts = Path(registry["setup"]["relative_path"]).parts
    if path.parts[-len(relative_parts) :] != relative_parts:
        raise CrosswalkError("Setup path differs from its registered identity")
    source = path.read_bytes()
    if hashlib.sha256(source).hexdigest() != registry["setup"]["sha256"]:
        raise CrosswalkError("Unpinned PSID setup file")
    try:
        text = decode_source(source).text
    except ValueError as error:
        raise CrosswalkError(
            "Setup encoding has no registered decoder"
        ) from error
    data_command = re.search(r"\bDATA\s+LIST\b", text, re.IGNORECASE)
    label_command = re.search(r"\bVARIABLE\s+LABELS\b", text, re.IGNORECASE)
    if (
        data_command is None
        or label_command is None
        or data_command.end() >= label_command.start()
    ):
        raise CrosswalkError(
            "Expected setup layout and variable-label commands"
        )
    layout_text = text[data_command.end() : label_command.start()]
    labels_text = re.split(
        r"(?m)^\s*\.\s*$", text[label_command.end() :], maxsplit=1
    )[0]
    layout = {}
    for match in _LAYOUT.finditer(layout_text):
        variable, start, end = match.groups()
        if variable in layout:
            raise CrosswalkError("Duplicate setup variable layout")
        layout[variable] = (int(start), int(end))
    labels = {}
    for match in _LABEL.finditer(labels_text):
        variable, label = match.groups()
        if variable in labels:
            raise CrosswalkError("Duplicate setup variable label")
        labels[variable] = label.replace('""', '"')
    if (
        not layout
        or max(end for _, end in layout.values()) != registry["record_width"]
    ):
        raise CrosswalkError("Setup record width differs from registry")
    for field in [registry["interview"], *registry["rows"]]:
        variable = field["variable"]
        if layout.get(variable) != (field["start"], field["end"]):
            raise CrosswalkError(
                "Setup inclusive columns differ from registry"
            )
        if labels.get(variable) != field["label"]:
            raise CrosswalkError("Setup exact label differs from registry")


def adjudicate_code(row: dict, token: bytes) -> dict:
    """Keep an exact token beside its explicit, single source disposition.

    Parsing an ASCII numeric projection does not change the returned bytes.
    Blanks, absent codes and any explicitly unverified value always refuse.
    """
    validate_row(row)
    if (
        not isinstance(token, bytes)
        or len(token) != row["end"] - row["start"] + 1
    ):
        raise CrosswalkError("Raw token width/type differs from registry")
    if not _TOKEN.fullmatch(token):
        raise CrosswalkError("Raw token has no registered integer code")
    number = int(token)
    matches = [
        value
        for value in row["values"]
        if code_bounds(value["code"])[0]
        <= number
        <= code_bounds(value["code"])[1]
    ]
    if len(matches) != 1:
        raise CrosswalkError("Raw code has no unique registered disposition")
    value = matches[0]
    if value["disposition"] == "unverified":
        raise CrosswalkError("Unverified value code refuses adjudication")
    return {
        "row_id": row["row_id"],
        "raw_token": token,
        "numeric_code": number,
        **deepcopy(value),
    }
