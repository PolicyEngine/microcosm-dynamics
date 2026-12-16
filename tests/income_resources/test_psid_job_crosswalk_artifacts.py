"""Committed data/external metadata checks; no survey records or statistics.

The dictionary inventory is read as JSON, never rebuilt from staged files.
Only metadata coordinates and source pins enter these checks. Record tests
live in the separate invented-data and setup-only modules.
"""

import json
from pathlib import Path

import pytest

from populace_dynamics.data import psid_job_crosswalk_evidence as evidence
from populace_dynamics.data.psid_covered_earnings_registry import (
    STAGED_INTERVIEW_WAVES,
)
from populace_dynamics.data.psid_job_crosswalk_registry import (
    job_attachment,
    registered_waves,
    wave_registry,
)

REPOSITORY = Path(__file__).resolve().parents[2]
ARTIFACTS = REPOSITORY / "data" / "external" / "psid_job_crosswalk_v1"
INVENTORY = (
    REPOSITORY
    / "data"
    / "external"
    / "psid_questionnaire_dictionary_inventory_registration_required_v1.json"
)


@pytest.fixture(scope="module")
def committed_dictionary_metadata():
    document = json.loads(INVENTORY.read_bytes())
    columns = document["physical_field_columns"]
    fields = {}
    for raw in document["physical_fields"]:
        row = dict(zip(columns, raw, strict=True))
        fields[row["interview_wave"], row["raw_field_id"]] = row
    authorities = {
        (row["interview_wave"], row["dictionary_role"]): row
        for row in document["source_authority_manifest"]
    }
    return fields, authorities


def test_every_staged_wave_has_an_individually_validated_registry():
    assert registered_waves() == STAGED_INTERVIEW_WAVES


@pytest.mark.parametrize(
    "wave,variable",
    [
        (1969, "V640"),
        (1985, "V12188"),
        (1994, "ER2540"),
        (1995, "ER5539"),
        (2013, "ER53568"),
        (2015, "ER60583"),
        (2017, "ER66598"),
    ],
)
def test_conflicting_source_job_references_stay_unresolved(wave, variable):
    rows = [
        row
        for row in wave_registry(wave)["rows"]
        if row["variable"] == variable
    ]
    assert rows
    assert {job_attachment(row) for row in rows} == {"unresolved_source_slot"}
    identifiers = {row["row_id"] for row in rows}
    facts = json.loads((ARTIFACTS / "fact_evidence.json").read_bytes())
    cases = [
        case
        for row in facts["rows"]
        if row["wave"] == wave
        for case in row["cases"] + row["candidates"]
        if case["row_id"] in identifiers
    ]
    assert cases
    assert {c["job_attachment"] for c in cases} == {"unresolved_source_slot"}


@pytest.mark.parametrize("wave", STAGED_INTERVIEW_WAVES)
def test_pins_labels_and_columns_match_committed_dictionary_metadata(
    wave, committed_dictionary_metadata
):
    fields, authorities = committed_dictionary_metadata
    registry = wave_registry(wave)
    for name, role in (
        ("setup", "spss_setup"),
        ("codebook", "family_codebook"),
    ):
        source = authorities[wave, role]
        assert registry[name] == {
            "relative_path": source["path"],
            "sha256": source["sha256"],
        }
    for row in [registry["interview"], *registry["rows"]]:
        physical = fields[wave, row["variable"]]
        assert row["label"] == physical["exact_short_label"]
        assert (row["start"], row["end"]) == (
            physical["start"],
            physical["end"],
        )


def test_committed_evidence_and_differential_reproduce_exactly():
    registries = [wave_registry(wave) for wave in STAGED_INTERVIEW_WAVES]
    facts = json.loads((ARTIFACTS / "fact_evidence.json").read_bytes())
    differential = json.loads((ARTIFACTS / "differential.json").read_bytes())
    sources = evidence.load_comparison_sources(REPOSITORY)
    evidence.validate_fact_evidence(facts, registries)
    evidence.validate_differential(differential, registries, sources)
    assert not [
        row
        for row in differential["differences"]
        if row["comparison_path"] == evidence.MODERN_PATH
        and row["field"] in ("variable", "label", "start", "end")
    ]
