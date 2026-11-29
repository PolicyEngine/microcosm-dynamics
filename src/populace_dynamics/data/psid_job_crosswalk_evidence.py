"""CE2 metadata differentials and conditional fact evidence; no survey data.

PSID use follows the project's data-access record. This module reads only
individually named committed metadata JSON files. It never opens a family
record stream, setup, PDF or archive. Comparison projections retain only
variable IDs, exact labels, coordinates and modern role/slot names.

Invariants:

* Each compared field retains both source paths and exact unequal values;
  the differential changes neither side and pins every comparison file.
* Every wave has one evidence row for every FIELD_PURPOSES fact. Identified
  evidence requires a named item and a substantive, explicitly supported
  source code; all other facts remain awaiting_ce2. Broad candidates never
  establish a statutory fact. Category identification identifies only the
  printed industry/occupation category, not its finer statutory members.
* Missing, not-applicable, not-asked, ambiguous and unverified codes never
  establish facts. Unresolved source job slots retain that qualification;
  CE3 must establish job attachment before applying their evidence.
* Validation recomputes the complete tables from the pinned registries and
  comparison projections. Unsupported codes, items, statuses and extra
  fields, including frequency fields, refuse. Unknown waves/facts refuse.
* Results are deterministic and independent of registry or source-row order.

Tests use INVENTED metadata only and include Hypothesis properties.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable
from copy import deepcopy
from pathlib import Path

from populace_dynamics.data.psid_job_crosswalk_registry import (
    FACTS,
    CrosswalkError,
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
_DIRECT = {
    "government_level": {"federal", "state", "local", "private"},
    "employee_self_or_mixed": {"employee", "self", "both"},
    "incorporation": {"incorporated", "not_incorporated"},
    "state_of_residence": {"state"},
    "industry": {"frame_category"},
    "occupation": {"frame_category"},
}
_PART_A = frozenset(_DIRECT) | frozenset(FACTS)
_FACT_ITEMS = {
    "domestic_service": {"industry", "occupation"},
    "agricultural_service": {"industry", "occupation"},
    "ministerial_service": {"occupation"},
    "railroad_covered_employer": {"industry"},
    "religious_order_service": {"industry", "occupation"},
    "federal_service": {"government_level", "employee_self_or_mixed"},
    "foreign_government_service": {"government_level", "industry"},
    "employer_school_nexus": {"industry", "occupation"},
}
# Exact source meanings, not a substring classifier. In particular,
# "except Private Household" and "not federal" establish neither fact.
_FACT_MEANINGS = {
    "domestic_service": {
        "private household workers",
        "service workers: private household workers (980-984)",
        "service workers: private household workers",
        "private households",
        "domestic service",
        "domestic servants",
    },
    "agricultural_service": {
        "farm laborers and farm foremen",
        "laborers: farm laborers and foremen",
        "laborers: farm laborers and foremen (821-824)",
        "farm laborers and foremen",
        "agricultural services",
    },
    "ministerial_service": {
        "clergy",
        "clergymen",
        "ministers",
        "ministerial service",
    },
    "railroad_covered_employer": {
        "covered railroad employer",
        "railroad retirement covered employer",
    },
    "religious_order_service": {
        "religious order service",
        "members of religious orders",
        "religious orders",
    },
    "federal_service": {"federal government", "federal service"},
    "foreign_government_service": {
        "foreign government",
        "foreign government service",
    },
    "employer_school_nexus": {
        "student employed by enrolled school",
        "employee is enrolled at employer school",
    },
}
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
    ordered = list(registries)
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
        "job_attachment": (
            "prospective_job_sought"
            if "job_sought" in str(row["slot"])
            else (
                "unresolved_source_slot"
                if row["slot"] is not None and "unresolved_" in row["slot"]
                else "source_context"
            )
        ),
    }


def _direct_case(row: dict, value: dict, fact: str) -> bool:
    if fact != row["item"] or value["meaning"] not in _DIRECT.get(fact, set()):
        return False
    if fact == "government_level":
        meanings = {
            "federal government": "federal",
            "state government": "state",
            "local government; public school system": "local",
            "local government": "local",
            "private company; non-government": "private",
            "private company; nongovernment": "private",
            "private company": "private",
            "private non-government": "private",
            "private nongovernment": "private",
            "non-government": "private",
        }
        folded = " ".join(value["source_text"].split()).lower()
        if meanings.get(folded) != value["meaning"]:
            raise CrosswalkError("Government fact lacks exact source meaning")
    return True


def _same(actual: dict, expected: dict) -> bool:
    try:
        return json.dumps(
            actual, sort_keys=True, allow_nan=False
        ) == json.dumps(expected, sort_keys=True, allow_nan=False)
    except (TypeError, ValueError) as error:
        raise CrosswalkError("Invalid evidence JSON representation") from error


def build_fact_evidence(registries: Iterable[dict]) -> dict:
    """Build conditional evidence for every named fact in covered waves."""
    registered = _registries(registries)
    rows = []
    for registry in registered:
        for fact in FIELD_PURPOSES:
            cases, candidates = [], []
            for row in sorted(registry["rows"], key=lambda r: r["row_id"]):
                for value in row["values"]:
                    if value["disposition"] != "substantive":
                        continue
                    direct = fact == row["item"]
                    establishes = _direct_case(row, value, fact)
                    declared = value["facts"].get(fact)
                    if declared == "establishes":
                        folded = " ".join(value["source_text"].split()).lower()
                        if row["item"] not in _FACT_ITEMS.get(
                            fact, set()
                        ) or folded not in _FACT_MEANINGS.get(fact, set()):
                            raise CrosswalkError(
                                "Establishing fact lacks exact source meaning"
                            )
                        establishes = True
                    if value["meaning"] == "ambiguous":
                        establishes = False
                    if fact in FACTS and "job_sought" in str(row["slot"]):
                        if establishes:
                            declared = "candidate_only"
                        establishes = False
                    if establishes:
                        cases.append(_case(row, value))
                    elif direct or declared == "candidate_only":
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
    validate_fact_evidence(table, registries)
    if type(wave) is not int or fact not in FIELD_PURPOSES:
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
                row["item"] not in _DIRECT
                or row["role"] not in ("head", "spouse", "family")
                or (
                    row["slot"] is not None
                    and not isinstance(row["slot"], str)
                )
            ):
                raise CrosswalkError("Invalid modern comparison context")
        key = (row["wave"], row["variable"], row.get("item"))
        if key in seen:
            raise CrosswalkError("Duplicate comparison source row")
        seen.add(key)


def build_differential(
    registries: Iterable[dict], sources: Iterable[dict]
) -> dict:
    """Compare every named overlap and retain each exact unequal field."""
    registered = _registries(registries)
    source_list = list(sources)
    for source in source_list:
        _comparison_source(source)
    source_list.sort(key=lambda source: source["path"])
    capsules, overlaps, differences = [], [], []
    by_wave = {registry["wave"]: registry for registry in registered}
    for source in source_list:
        _comparison_source(source)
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
    if len({source["path"] for source in capsules}) != len(capsules):
        raise CrosswalkError("Duplicate comparison source path")

    def order(row):
        return (
            row["wave"],
            row["registry_row_id"] or "",
            row["comparison_path"],
            row.get("field", ""),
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
