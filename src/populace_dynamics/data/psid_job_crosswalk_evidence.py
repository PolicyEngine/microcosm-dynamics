"""CE2 metadata differentials and conditional fact evidence; no survey data.

PSID use follows the project's data-access record. This module reads only
individually named committed metadata JSON files. It never opens a family
record stream, setup, PDF or archive. Comparison projections retain only
variable IDs, exact labels, coordinates and modern role/slot names.

Invariants:

* Each compared field retains both source paths and exact unequal values;
  the differential changes neither side and pins every comparison file.
  A source can claim a registry row only once. Modern comparison contexts
  must be unique within the source, even when variable identifiers differ.
* Every wave has one evidence row for every FIELD_PURPOSES fact. Identified
  evidence requires a named item and a substantive, explicitly supported
  source code; all other facts remain awaiting_ce2. Broad candidates never
  establish a statutory fact. Category identification identifies only the
  printed industry/occupation category, not its finer statutory members.
* Missing, not-applicable, not-asked, ambiguous and unverified codes never
  establish facts, and neither does a meaning with named alternatives.
  Unresolved source job slots retain that qualification; CE3 must establish
  job attachment before applying their evidence.
* Each case and candidate names its job_attachment. In an employment,
  occupation or industry case marked historical_job (a first job, or one
  held around arrival in the United States), the question doesn't date the
  job to the income year. A case marked prospective_job_sought describes a
  job the person wants, not work done. Neither attachment ever establishes
  a service fact.
* Validation recomputes the complete tables from the pinned registries and
  comparison projections. Unsupported codes, items, statuses and extra
  fields, including frequency fields, refuse. Unknown waves/facts refuse.
* A table to validate and a comparison source must hold plain JSON types
  only, since a subclass could compare equal and then return other values.
* Results are deterministic and independent of registry or source-row order.

Tests use INVENTED metadata and the committed registries, with Hypothesis
properties. None opens a survey record.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable
from copy import deepcopy
from pathlib import Path

from populace_dynamics.data.psid_job_crosswalk_registry import (
    DIRECT_MEANINGS,
    FACTS,
    CrosswalkError,
    _job_attachment,
    _plain,
    _private_copy,
    _supported_facts,
    validate_registry,
)

# Frozen fact names from historical_coverage_rule_validation.py:66-102.
FIELD_PURPOSES = (
    "interview_and_role_attachment",
    "amount",
    "reporting_unit",
    "month_or_exposure",
    "assignment",
    "employee_self_or_mixed",
    "incorporation",
    "government_level",
    "industry",
    "occupation",
    "enrollment",
    "job_identifier",
    "state_of_residence",
    "section_218_group",
    "section_218_position",
    "public_retirement_system_participation",
    "federal_retirement_system",
    "federal_service",
    "railroad_covered_employer",
    "railroad_covered_service",
    "ministerial_service",
    "clergy_remuneration",
    "church_employee_service",
    "religious_order_service",
    "clergy_or_religious_exemption",
    "domestic_service",
    "agricultural_service",
    "election_work",
    "family_service",
    "casual_service",
    "foreign_government_service",
    "international_organization_service",
    "nonresident_alien_status",
    "employer_school_nexus",
    "statutory_student_service",
)
_PART_A = frozenset(DIRECT_MEANINGS) | frozenset(FACTS)
_MODERN_ITEMS = {
    "occupation_raw": "occupation",
    "industry_raw": "industry",
    "employee_self_or_other_raw": "employee_self_or_mixed",
    "incorporation_raw": "incorporation",
    "government_employer_raw": "government_level",
    "state_of_residence_psid_raw": "state_of_residence",
    "state_of_residence_current_raw": "state_of_residence",
}
MODERN_PATH = (
    "data/external/psid_modern_job_context_raw_extraction_specs_v1.json"
)
EARLIER_PATHS = tuple(
    "data/external/psid_codebook_field_evidence/" + name
    for name in (
        "wave1968_ry1968_1974_early_totals_v1.json",
        "ry1975_1977_spouse_concept_seam_v1.json",
        "ry1978_1992_pre_er_totals_v1.json",
        "ry1993_2001_er_transition_v1.json",
        "ry2002_2014_modern_bc_de_v1.json",
        "ry2015_2022_exclusion_lineage_v1.json",
    )
)


def _registries(registries: Iterable[dict]) -> tuple[dict, ...]:
    """Validate and return private copies of the caller's registries."""
    ordered = [_private_copy(registry) for registry in list(registries)]
    for registry in ordered:
        validate_registry(registry)
    ordered.sort(key=lambda row: row["wave"])
    waves = [registry["wave"] for registry in ordered]
    if not waves or len(waves) != len(set(waves)):
        raise CrosswalkError("Expected unique covered registry waves")
    return tuple(ordered)


def _sources(registries: tuple[dict, ...]) -> list[dict]:
    return [
        {
            "wave": row["wave"],
            "registry_path": f"data/external/psid_job_crosswalk_v1/wave{row['wave']}.json",
            "setup": deepcopy(row["setup"]),
            "codebook": deepcopy(row["codebook"]),
        }
        for row in registries
    ]


def _case(row: dict, value: dict) -> dict:
    return {
        "row_id": row["row_id"],
        "item": row["item"],
        "code": value["code"],
        "meaning": value["meaning"],
        "role": row["role"],
        "slot": row["slot"],
        "job_attachment": _job_attachment(row),
    }


def _same(actual: dict, expected: dict) -> bool:
    """Compare a private copy of a caller's table with a rebuilt one."""
    return _private_copy(actual) == expected


def build_fact_evidence(registries: Iterable[dict]) -> dict:
    """Build conditional evidence for every named fact in covered waves."""
    registered = _registries(registries)
    rows = []
    for registry in registered:
        codes = [
            (row, value, _supported_facts(row, value))
            for row in registry["rows"]
            for value in row["values"]
            if value["disposition"] == "substantive"
        ]
        for fact in FIELD_PURPOSES:
            cases, candidates = [], []
            for row, value, supported in codes:
                if fact in supported:
                    cases.append(_case(row, value))
                elif fact == row["item"] or fact in value["facts"]:
                    candidates.append(_case(row, value))

            def order(case):
                return case["row_id"], case["code"]

            cases.sort(key=order)
            candidates.sort(key=order)
            rows.append(
                {
                    "wave": registry["wave"],
                    "fact": fact,
                    "status": "identified" if cases else "awaiting_ce2",
                    "items": sorted({case["item"] for case in cases}),
                    "cases": cases,
                    "candidates": candidates,
                    "scope": (
                        "Only the listed substantive source codes establish "
                        "this fact. Industry and occupation identify the "
                        "printed category only; finer statutory facts require "
                        "their own cases. CE3 must establish job attachment "
                        "before applying unresolved-slot evidence."
                    ),
                }
            )
    return {
        "schema_version": "psid_job_crosswalk_fact_evidence.v1",
        "registry_sources": _sources(registered),
        "rows": rows,
        "frames": _frame_rows(registered, rows),
        "awaiting_part_b": [
            fact for fact in FIELD_PURPOSES if fact not in _PART_A
        ],
    }


def _frame_rows(
    registries: tuple[dict, ...], evidence_rows: list[dict]
) -> list[dict]:
    frames = []
    for registry in registries:
        groups = {}
        for row in registry["rows"]:
            if row["item"] in ("industry", "occupation"):
                groups.setdefault((row["frame"], row["item"]), []).append(
                    row["row_id"]
                )
        wave_rows = {
            row["fact"]: row
            for row in evidence_rows
            if row["wave"] == registry["wave"]
        }
        for (frame, item), identifiers in sorted(groups.items()):
            facts = []
            for fact in FACTS:
                source = wave_rows[fact]
                establishes = [
                    deepcopy(case)
                    for case in source["cases"]
                    if case["row_id"] in identifiers
                ]
                candidates = [
                    deepcopy(case)
                    for case in source["candidates"]
                    if case["row_id"] in identifiers
                ]
                facts.append(
                    {
                        "fact": fact,
                        "status": (
                            "identified" if establishes else "awaiting_ce2"
                        ),
                        "establishing_codes": establishes,
                        "candidate_codes": candidates,
                        "scope": "Only the listed source categories establish this fact, conditional on their source job context. Every other printed category leaves it awaiting_ce2. Finer members of a broad group require a separately pinned code frame; no external crosswalk is applied.",
                    }
                )
            frames.append(
                {
                    "wave": registry["wave"],
                    "frame": frame,
                    "item": item,
                    "row_ids": sorted(identifiers),
                    "facts": facts,
                }
            )
    return frames


def build_frame_capabilities(registries: Iterable[dict]) -> dict:
    """Name all eight service facts for every wave's printed code frame."""
    table = build_fact_evidence(registries)
    return {
        "schema_version": "psid_job_crosswalk_frame_capabilities.v1",
        "registry_sources": table["registry_sources"],
        "frames": table["frames"],
    }


def validate_frame_capabilities(
    table: dict, registries: Iterable[dict]
) -> None:
    """Refuse unsupported code-frame capability claims or extra fields."""
    if not _same(table, build_frame_capabilities(registries)):
        raise CrosswalkError(
            "Frame capabilities differ from their source registries"
        )


def validate_fact_evidence(table: dict, registries: Iterable[dict]) -> None:
    """Refuse unsupported status, code, item, field or provenance changes."""
    if not _same(table, build_fact_evidence(registries)):
        raise CrosswalkError(
            "Fact evidence differs from its source registries"
        )


def fact_evidence_for(
    table: dict, wave: int, fact: str, registries: Iterable[dict]
) -> dict:
    """Return one validated fact row, refusing an unknown wave or fact."""
    table = _private_copy(table)
    validate_fact_evidence(table, registries)
    if type(wave) is not int or type(fact) is not str:
        raise CrosswalkError("Unknown evidence wave or fact")
    matches = [
        row
        for row in table["rows"]
        if row["wave"] == wave and row["fact"] == fact
    ]
    if len(matches) != 1:
        raise CrosswalkError("Unknown evidence wave or fact")
    return deepcopy(matches[0])


def _projection(source: dict, *, modern: bool) -> list[dict]:
    """Copy only comparison coordinates; never copy a code-map member."""
    rows = []
    if modern:
        for row in source["rows"]:
            item = _MODERN_ITEMS.get(row["reader_field_id"])
            if item is None:
                continue
            slot = row["reader_job_slot"]
            if row["reader_field_id"].startswith("state_of_residence_"):
                slot = (
                    "psid_state"
                    if "psid" in row["reader_field_id"]
                    else "current_state"
                )
            rows.append(
                {
                    "wave": row["interview_wave"],
                    "item": item,
                    "variable": row["raw_field_id"],
                    "label": row["exact_short_label"],
                    "start": row["layout_start_1indexed"],
                    "end": row["layout_end_1indexed"],
                    "role": (
                        "family"
                        if row["reader_role"] == "shared"
                        else row["reader_role"]
                    ),
                    "slot": slot,
                }
            )
    else:
        columns = source["field_evidence_columns"]
        selected = (
            "interview_wave",
            "raw_field_id",
            "exact_codebook_short_label",
            "layout_start",
            "layout_end",
        )
        indices = [columns.index(name) for name in selected]
        for raw in source["field_evidence"]:
            wave, variable, label, start, end = (raw[i] for i in indices)
            rows.append(
                {
                    "wave": wave,
                    "variable": variable,
                    "label": label,
                    "start": start,
                    "end": end,
                }
            )
    return rows


def load_comparison_sources(repository_root: Path) -> tuple[dict, ...]:
    """Read only the seven named committed comparison metadata files."""
    sources = []
    for relative in (MODERN_PATH, *EARLIER_PATHS):
        raw = (Path(repository_root) / relative).read_bytes()
        document = json.loads(raw)
        modern = relative == MODERN_PATH
        sources.append(
            {
                "path": relative,
                "sha256": hashlib.sha256(raw).hexdigest(),
                "kind": "modern" if modern else "earlier",
                "rows": _projection(document, modern=modern),
            }
        )
    return tuple(sources)


def _comparison_source(source: dict) -> None:
    _plain(source)
    if not isinstance(source, dict) or set(source) != {
        "path",
        "sha256",
        "kind",
        "rows",
    }:
        raise CrosswalkError("Closed comparison source schema mismatch")
    path = source["path"]
    if (
        not isinstance(path, str)
        or Path(path).is_absolute()
        or ".." in Path(path).parts
        or Path(path).suffix != ".json"
    ):
        raise CrosswalkError("Invalid comparison source path")
    if not isinstance(source["sha256"], str) or not re.fullmatch(
        r"[0-9a-f]{64}", source["sha256"]
    ):
        raise CrosswalkError("Invalid comparison source SHA-256")
    if source["kind"] not in ("modern", "earlier") or not isinstance(
        source["rows"], list
    ):
        raise CrosswalkError("Invalid comparison source kind or rows")
    expected = {"wave", "variable", "label", "start", "end"}
    if source["kind"] == "modern":
        expected |= {"item", "role", "slot"}
    seen = set()
    contexts = set()
    for row in source["rows"]:
        if not isinstance(row, dict) or set(row) != expected:
            raise CrosswalkError("Closed comparison row schema mismatch")
        wave = row["wave"]
        if type(wave) is not int or not (
            1968 <= wave <= 1997 or wave in range(1999, 2024, 2)
        ):
            raise CrosswalkError("Invalid comparison interview wave")
        if any(
            not isinstance(row[key], str) or not row[key]
            for key in ("variable", "label")
        ):
            raise CrosswalkError("Invalid comparison variable or label")
        if (
            type(row["start"]) is not int
            or type(row["end"]) is not int
            or not 0 < row["start"] <= row["end"]
        ):
            raise CrosswalkError("Invalid comparison inclusive columns")
        if source["kind"] == "modern":
            if (
                not isinstance(row["item"], str)
                or row["item"] not in DIRECT_MEANINGS
                or row["role"] not in ("head", "spouse", "family")
                or (
                    row["slot"] is not None
                    and not isinstance(row["slot"], str)
                )
            ):
                raise CrosswalkError("Invalid modern comparison context")
            context = (wave, row["role"], row["slot"], row["item"])
            if context in contexts:
                raise CrosswalkError("Duplicate modern comparison context")
            contexts.add(context)
        key = (row["wave"], row["variable"], row.get("item"))
        if key in seen:
            raise CrosswalkError("Duplicate comparison source row")
        seen.add(key)


def build_differential(
    registries: Iterable[dict], sources: Iterable[dict]
) -> dict:
    """Compare every named overlap and retain each exact unequal field.

    It checks and compares only private copies of both inputs.
    """
    source_list = [_private_copy(source) for source in list(sources)]
    registered = _registries(registries)
    for source in source_list:
        _comparison_source(source)
    source_list.sort(key=lambda source: source["path"])
    capsules, overlaps, differences = [], [], []
    by_wave = {registry["wave"]: registry for registry in registered}
    for source in source_list:
        claimed = set()
        capsules.append(
            {key: source[key] for key in ("path", "sha256", "kind")}
        )
        for compared in source["rows"]:
            registry = by_wave.get(compared["wave"])
            if registry is None:
                continue
            matching = [
                row
                for row in registry["rows"]
                if row["variable"] == compared["variable"]
                and (
                    source["kind"] == "earlier"
                    or row["item"] == compared["item"]
                )
            ]
            if not matching and source["kind"] == "modern":
                matching = [
                    row
                    for row in registry["rows"]
                    if (row["role"], row["slot"], row["item"])
                    == (compared["role"], compared["slot"], compared["item"])
                ]
            if not matching and source["kind"] == "modern":
                differences.append(
                    {
                        "wave": registry["wave"],
                        "item": compared["item"],
                        "registry_row_id": None,
                        "registry_path": f"data/external/psid_job_crosswalk_v1/wave{registry['wave']}.json",
                        "variable": compared["variable"],
                        "comparison_path": source["path"],
                        "field": "presence",
                        "registry_value": None,
                        "comparison_value": {
                            key: compared[key]
                            for key in (
                                "variable",
                                "label",
                                "start",
                                "end",
                                "role",
                                "slot",
                            )
                        },
                    }
                )
            for row in matching:
                identity = (registry["wave"], row["row_id"])
                if identity in claimed:
                    raise CrosswalkError(
                        "Duplicate comparison claim on registry row"
                    )
                claimed.add(identity)
                common = {
                    "wave": registry["wave"],
                    "item": row["item"],
                    "registry_row_id": row["row_id"],
                    "registry_path": f"data/external/psid_job_crosswalk_v1/wave{registry['wave']}.json",
                    "variable": row["variable"],
                    "comparison_path": source["path"],
                }
                overlaps.append(common)
                fields = ("variable", "label", "start", "end")
                if source["kind"] == "modern":
                    fields += ("role", "slot")
                for field in fields:
                    if row[field] != compared[field]:
                        differences.append(
                            {
                                **common,
                                "field": field,
                                "registry_value": row[field],
                                "comparison_value": compared[field],
                            }
                        )
    # "./a.json" and "a.json" name one file.
    if len({Path(source["path"]) for source in capsules}) != len(capsules):
        raise CrosswalkError("Duplicate comparison source path")

    def order(row):
        return (
            row["wave"],
            row["registry_row_id"] or "",
            row["comparison_path"],
            row.get("field", ""),
            json.dumps(row, sort_keys=True, allow_nan=False),
        )

    return {
        "schema_version": "psid_job_crosswalk_differential.v1",
        "registry_sources": _sources(registered),
        "comparison_sources": capsules,
        "overlaps": sorted(overlaps, key=order),
        "differences": sorted(differences, key=order),
    }


def validate_differential(
    report: dict, registries: Iterable[dict], sources: Iterable[dict]
) -> None:
    """Refuse any omitted, changed or invented overlap or difference."""
    if not _same(report, build_differential(registries, sources)):
        raise CrosswalkError("Differential differs from its named sources")
