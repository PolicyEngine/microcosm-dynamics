"""Invented fixed-width records exercise the job-crosswalk reader.

Every fixture and record in this module is invented. No family data file is
opened. The tiny setup is also invented; real-column examples and setup-label
verification belong to the separate metadata test module.
"""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import FrozenInstanceError, replace
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from populace_dynamics.data.psid_job_crosswalk import (
    adjudicate_job_context,
    attach_person_ids,
    read_family_job_context_raw,
)
from populace_dynamics.data.psid_job_crosswalk_registry import CrosswalkError

INVENTED_WAVE = 1994
INVENTED_RECORD_WIDTH = 16
INVENTED_SETUP = b"""DATA LIST FILE = INVENTED /
I_ID 1 - 4
I_HEAD 5 - 6
I_SPOUSE 7 - 8
I_SECOND 9 - 10
I_STATE 11 - 12
I_END 13 - 16
.
VARIABLE LABELS
I_ID "INVENTED family interview"
I_HEAD "INVENTED head government"
I_SPOUSE "INVENTED spouse government"
I_SECOND "INVENTED head second government"
I_STATE "INVENTED family state"
I_END "INVENTED ending field"
.
"""
INVENTED_SPECS = (
    ("head", "main", "I_HEAD", "INVENTED head government", 5, 6),
    ("spouse", "main", "I_SPOUSE", "INVENTED spouse government", 7, 8),
    (
        "head",
        "second",
        "I_SECOND",
        "INVENTED head second government",
        9,
        10,
    ),
    ("family", None, "I_STATE", "INVENTED family state", 11, 12),
)
INVENTED_GOVERNMENT_VALUES = [
    {
        "code": "1",
        "source_text": "Federal government",
        "disposition": "substantive",
        "meaning": "federal",
        "alternatives": [],
        "facts": {"federal_service": "establishes"},
    },
    {
        "code": "2",
        "source_text": "INVENTED government, level not specified",
        "disposition": "substantive",
        "meaning": "government_unspecified",
        "alternatives": [],
        "facts": {},
    },
    {
        "code": "3",
        "source_text": "INVENTED missing answer",
        "disposition": "missing",
        "meaning": "missing",
        "alternatives": [],
        "facts": {},
    },
    {
        "code": "8",
        "source_text": "INVENTED unresolved code text",
        "disposition": "unverified",
        "meaning": "unverified",
        "alternatives": ["INVENTED option A", "INVENTED option B"],
        "facts": {},
    },
    {
        "code": "9",
        "source_text": "INVENTED not applicable",
        "disposition": "not_applicable",
        "meaning": "not_applicable",
        "alternatives": [],
        "facts": {},
    },
]
INVENTED_PROPERTY_SETTINGS = settings(
    deadline=None,
    max_examples=40,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)


@pytest.fixture()
def INVENTED_sources(tmp_path: Path) -> dict:
    """Write invented metadata only, with an actual SHA-pinned setup."""

    setup = tmp_path / "family" / str(INVENTED_WAVE) / "INVENTED_FAM.sps"
    setup.parent.mkdir(parents=True)
    setup.write_bytes(INVENTED_SETUP)
    registry_dir = tmp_path / "INVENTED_registry"
    registry_dir.mkdir()
    rows = []
    for role, slot, variable, label, start, end in INVENTED_SPECS:
        is_state = role == "family"
        values = (
            [
                {
                    "code": "1",
                    "source_text": "INVENTED New York (NY)",
                    "disposition": "substantive",
                    "meaning": "state",
                    "alternatives": ["NY"],
                    "facts": {},
                }
            ]
            if is_state
            else copy.deepcopy(INVENTED_GOVERNMENT_VALUES)
        )
        rows.append(
            {
                "row_id": variable,
                "role": role,
                "slot": slot,
                "item": (
                    "state_of_residence" if is_state else "government_level"
                ),
                "variable": variable,
                "label": label,
                "start": start,
                "end": end,
                "codebook_page": 1,
                "question": "INVENTED Q1",
                "frame": (
                    "INVENTED state frame"
                    if is_state
                    else "INVENTED government frame"
                ),
                "frame_text": "INVENTED textual code frame",
                "universe": "INVENTED questionnaire universe",
                "values": values,
            }
        )
    registry = {
        "schema_version": "psid_job_crosswalk.v1",
        "wave": INVENTED_WAVE,
        "setup": {
            "relative_path": "family/1994/INVENTED_FAM.sps",
            "sha256": hashlib.sha256(INVENTED_SETUP).hexdigest(),
        },
        "codebook": {
            "relative_path": "family/1994/INVENTED_codebook.pdf",
            "sha256": "0" * 64,
        },
        "record_width": INVENTED_RECORD_WIDTH,
        "interview": {
            "variable": "I_ID",
            "label": "INVENTED family interview",
            "start": 1,
            "end": 4,
        },
        "rows": rows,
        "absences": [
            {
                "role": "head",
                "slot": "main",
                "item": "occupation",
                "statement": (
                    "INVENTED setup and codebook contain no such item."
                ),
            }
        ],
    }
    registry_path = registry_dir / f"wave{INVENTED_WAVE}.json"
    registry_path.write_text(json.dumps(registry), encoding="utf-8")
    return {
        "setup": setup,
        "registry_dir": registry_dir,
        "registry_path": registry_path,
        "registry": registry,
    }


def _invented_record(
    family: bytes = b"0001",
    tokens: tuple[bytes, ...] = (b"01",) * 4,
) -> bytes:
    assert len(family) == 4
    assert len(tokens) == 4 and all(len(token) == 2 for token in tokens)
    return family + b"".join(tokens) + b"    "


def _read(INVENTED_sources: dict, records, **kwargs):
    return read_family_job_context_raw(
        INVENTED_WAVE,
        setup_path=INVENTED_sources["setup"],
        registry_dir=INVENTED_sources["registry_dir"],
        records=records,
        **kwargs,
    )


def test_exact_bytes_and_source_coordinates(INVENTED_sources):
    INVENTED_record = _invented_record(b" 001", (b" 1", b"01", b"+1", b"01"))
    result = _read(INVENTED_sources, [INVENTED_record])
    assert len(result) == 4
    for raw in result:
        assert raw.family_interview_raw_token == b" 001"
        assert raw.raw_token == INVENTED_record[raw.start - 1 : raw.end]
        assert len(raw.raw_token) == raw.end - raw.start + 1
        assert raw.earnings_reference_year == INVENTED_WAVE - 1
        assert raw.setup_sha256 == hashlib.sha256(INVENTED_SETUP).hexdigest()
        assert raw.codebook_page == 1
        assert raw.setup_relative_path == "family/1994/INVENTED_FAM.sps"
    with pytest.raises(FrozenInstanceError):
        result[0].raw_token = b"XX"


@INVENTED_PROPERTY_SETTINGS
@given(
    tokens=st.tuples(*(st.binary(min_size=2, max_size=2) for _ in range(4)))
)
def test_every_invented_byte_survives_slicing(INVENTED_sources, tokens):
    INVENTED_record = _invented_record(tokens=tokens)
    result = _read(INVENTED_sources, [INVENTED_record])
    expected = dict(
        zip((spec[2] for spec in INVENTED_SPECS), tokens, strict=True)
    )
    assert {raw.variable: raw.raw_token for raw in result} == expected
    assert all(len(raw.raw_token) == raw.end - raw.start + 1 for raw in result)


def test_each_family_role_and_slot_occurs_once(INVENTED_sources):
    INVENTED_records = [_invented_record(b"0002"), _invented_record(b"0001")]
    result = _read(INVENTED_sources, INVENTED_records)
    keys = [(raw.family_interview_raw_token, raw.row_id) for raw in result]
    assert len(keys) == len(set(keys)) == 8
    assert keys == sorted(keys)
    for family in (b"0001", b"0002"):
        assert {
            (raw.role, raw.slot, raw.item)
            for raw in result
            if raw.family_interview_raw_token == family
        } == {
            ("head", "main", "government_level"),
            ("head", "second", "government_level"),
            ("spouse", "main", "government_level"),
            ("family", None, "state_of_residence"),
        }


@INVENTED_PROPERTY_SETTINGS
@given(
    families=st.lists(
        st.binary(min_size=4, max_size=4), min_size=1, max_size=8, unique=True
    )
)
def test_repeated_and_permuted_reads_preserve_all_families(
    INVENTED_sources, families
):
    INVENTED_records = [_invented_record(family) for family in families]
    expected = _read(INVENTED_sources, INVENTED_records)
    assert _read(INVENTED_sources, reversed(INVENTED_records)) == expected
    assert _read(INVENTED_sources, iter(INVENTED_records)) == expected
    assert len(expected) == len(families) * len(INVENTED_SPECS)
    assert {raw.family_interview_raw_token for raw in expected} == set(
        families
    )


def test_padded_family_tokens_remain_distinct(INVENTED_sources):
    result = _read(
        INVENTED_sources,
        [_invented_record(b"0001"), _invented_record(b"   1")],
    )
    assert {raw.family_interview_raw_token for raw in result} == {
        b"0001",
        b"   1",
    }


def test_duplicate_family_refuses_without_dropping_a_record(INVENTED_sources):
    with pytest.raises(CrosswalkError, match="duplicate raw family"):
        _read(
            INVENTED_sources,
            [_invented_record(), _invented_record(tokens=(b"02",) * 4)],
        )


@pytest.mark.parametrize("extra", [b"\n", b"\r", b"\r\n", b" "])
def test_record_terminators_and_surplus_bytes_refuse(INVENTED_sources, extra):
    with pytest.raises(CrosswalkError, match="record width"):
        _read(INVENTED_sources, [_invented_record() + extra])


@INVENTED_PROPERTY_SETTINGS
@given(record=st.binary(max_size=15))
def test_short_record_never_silently_truncates(INVENTED_sources, record):
    with pytest.raises(CrosswalkError, match="record width"):
        _read(INVENTED_sources, [record])


@pytest.mark.parametrize("record", [bytearray(b"0" * 16), "0" * 16, None])
def test_nonbytes_records_refuse(INVENTED_sources, record):
    with pytest.raises(CrosswalkError, match="must be bytes"):
        _read(INVENTED_sources, [record])


@pytest.mark.parametrize(
    ("items", "reason"),
    [
        (["unknown"], "unknown requested item"),
        (["occupation"], "absent from this wave"),
        (["industry"], "absent from this wave"),
    ],
)
def test_unknown_and_absent_items_refuse(INVENTED_sources, items, reason):
    def INVENTED_records():
        pytest.fail("an uncovered item must refuse before consuming records")
        yield b""

    with pytest.raises(CrosswalkError, match=reason):
        _read(INVENTED_sources, INVENTED_records(), items=items)


@pytest.mark.parametrize("items", ["government_level", [1], ["industry"] * 2])
def test_malformed_or_duplicate_item_request_refuses(INVENTED_sources, items):
    with pytest.raises(CrosswalkError):
        _read(INVENTED_sources, [], items=items)


def test_item_projection_preserves_every_selected_slot(INVENTED_sources):
    result = _read(
        INVENTED_sources,
        [_invented_record()],
        items=["government_level"],
    )
    assert len(result) == 3
    assert {raw.slot for raw in result} == {"main", "second"}
    assert {raw.role for raw in result} == {"head", "spouse"}


@pytest.mark.parametrize("wave", [1967, 1998, 2000, 2024, True, "1994"])
def test_unregistered_or_unknown_wave_refuses(INVENTED_sources, wave):
    def INVENTED_records():
        pytest.fail("an unknown wave must refuse before consuming records")
        yield b""

    with pytest.raises(CrosswalkError):
        read_family_job_context_raw(
            wave,
            setup_path=INVENTED_sources["setup"],
            records=INVENTED_records(),
            registry_dir=INVENTED_sources["registry_dir"],
        )


def test_setup_pin_is_checked_before_consuming_records(INVENTED_sources):
    INVENTED_sources["setup"].write_bytes(INVENTED_SETUP + b"\n")

    def INVENTED_records():
        pytest.fail("an unpinned setup must refuse before consuming records")
        yield b""

    with pytest.raises(CrosswalkError, match="Unpinned"):
        _read(INVENTED_sources, INVENTED_records())


@pytest.mark.parametrize("field", ["label", "start", "end"])
def test_setup_label_and_position_drift_refuse(INVENTED_sources, field):
    registry = INVENTED_sources["registry"]
    registry["rows"][0][field] = (
        "INVENTED stale label"
        if field == "label"
        else (6 if field == "start" else 5)
    )
    INVENTED_sources["registry_path"].write_text(
        json.dumps(registry), encoding="utf-8"
    )
    with pytest.raises(CrosswalkError, match="Setup"):
        _read(INVENTED_sources, [])


def test_adjudication_is_a_separate_step_and_retains_raw(INVENTED_sources):
    raw = _read(INVENTED_sources, [_invented_record()])
    result = adjudicate_job_context(
        raw, registry_dir=INVENTED_sources["registry_dir"]
    )
    assert tuple(row.raw for row in result) == raw
    assert all(
        row.adjudication["raw_token"] == row.raw.raw_token for row in result
    )
    assert {
        row.adjudication["meaning"]
        for row in result
        if row.raw.item == "government_level"
    } == {"federal"}
    assert not hasattr(raw[0], "meaning")
    assert (
        adjudicate_job_context(
            reversed(raw), registry_dir=INVENTED_sources["registry_dir"]
        )
        == result
    )


def test_unspecified_government_does_not_acquire_a_level(INVENTED_sources):
    raw = _read(
        INVENTED_sources,
        [_invented_record(tokens=(b"02", b"02", b"02", b"01"))],
    )
    result = adjudicate_job_context(
        raw, registry_dir=INVENTED_sources["registry_dir"]
    )
    government = [row for row in result if row.raw.item == "government_level"]
    assert {row.adjudication["meaning"] for row in government} == {
        "government_unspecified"
    }
    assert all(not row.adjudication["facts"] for row in government)


def test_unverified_code_is_raw_readable_but_adjudication_refuses(
    INVENTED_sources,
):
    raw = _read(
        INVENTED_sources,
        [_invented_record(tokens=(b"08", b"01", b"01", b"01"))],
    )
    assert any(row.raw_token == b"08" for row in raw)
    with pytest.raises(CrosswalkError, match="Unverified"):
        adjudicate_job_context(
            raw, registry_dir=INVENTED_sources["registry_dir"]
        )


@pytest.mark.parametrize(
    "change",
    [
        {"setup_sha256": "f" * 64},
        {"label": "INVENTED stale label"},
        {"earnings_reference_year": 1994},
        {"start": 1},
        {"raw_token": b"1"},
        {"family_interview_raw_token": b"1"},
        {"row_id": "INVENTED_UNKNOWN"},
    ],
)
def test_stale_or_forged_raw_provenance_refuses(INVENTED_sources, change):
    raw = _read(INVENTED_sources, [_invented_record()])
    with pytest.raises(CrosswalkError):
        adjudicate_job_context(
            [replace(raw[0], **change)],
            registry_dir=INVENTED_sources["registry_dir"],
        )


def test_duplicate_raw_rows_refuse_in_adjudication(INVENTED_sources):
    raw = _read(INVENTED_sources, [_invented_record()])
    with pytest.raises(CrosswalkError, match="duplicate raw"):
        adjudicate_job_context(
            [raw[0], raw[0]], registry_dir=INVENTED_sources["registry_dir"]
        )


def test_explicit_person_attachment_preserves_roles_and_slots(
    INVENTED_sources,
):
    raw = _read(INVENTED_sources, [_invented_record()])
    INVENTED_people = {b"0001": {"head": "INVENTED_H", "spouse": "INVENTED_S"}}
    result = attach_person_ids(raw, INVENTED_people)
    assert len(raw) == 4
    assert len(result) == 5
    assert {row.person_id for row in result} == {"INVENTED_H", "INVENTED_S"}
    for row in raw:
        attached = [item for item in result if item.raw is row]
        assert len(attached) == (2 if row.role == "family" else 1)
        if row.role != "family":
            assert attached[0].person_role == row.role
    assert attach_person_ids(reversed(raw), INVENTED_people) == result


@INVENTED_PROPERTY_SETTINGS
@given(family_count=st.integers(min_value=1, max_value=6))
def test_person_attachment_has_exact_declared_cardinality(
    INVENTED_sources, family_count
):
    INVENTED_families = [
        f"{index:04d}".encode() for index in range(family_count)
    ]
    raw = _read(
        INVENTED_sources,
        [_invented_record(family) for family in INVENTED_families],
    )
    INVENTED_people = {
        family: {
            "head": f"INVENTED_head_{index}",
            "spouse": f"INVENTED_spouse_{index}",
        }
        for index, family in enumerate(INVENTED_families)
    }
    result = attach_person_ids(raw, INVENTED_people)
    assert len(result) == family_count * 5
    keys = [(row.person_id, row.raw.row_id) for row in result]
    assert len(keys) == len(set(keys))
    assert {row.person_id for row in result} == {
        person
        for roles in INVENTED_people.values()
        for person in roles.values()
    }
    assert attach_person_ids(reversed(raw), INVENTED_people) == result


@pytest.mark.parametrize(
    ("people", "reason"),
    [
        ({}, None),
        ({b"0001": {"head": "INVENTED_H"}}, None),
        ({b"0001": {}}, None),
        (
            {b"0001": {"head": "INVENTED_H", "spouse": "INVENTED_H"}},
            "ambiguous family or role",
        ),
        ({b"0001": {"head": True, "spouse": "INVENTED_S"}}, None),
        ({b"0001": {"other": "INVENTED_O"}}, None),
        ({b"0002": {"head": "INVENTED_H", "spouse": "INVENTED_S"}}, None),
    ],
)
def test_missing_or_ambiguous_person_links_refuse(
    INVENTED_sources, people, reason
):
    raw = _read(INVENTED_sources, [_invented_record()])
    with pytest.raises(CrosswalkError, match=reason):
        attach_person_ids(raw, people)


def test_duplicate_source_row_refuses_person_attachment(INVENTED_sources):
    raw = _read(INVENTED_sources, [_invented_record()])
    with pytest.raises(CrosswalkError, match="duplicate raw"):
        attach_person_ids(
            [raw[0], raw[0]],
            {b"0001": {"head": "INVENTED_H"}},
        )


def test_person_without_any_context_rows_refuses(INVENTED_sources):
    raw = _read(INVENTED_sources, [_invented_record()])
    head_only = [row for row in raw if row.role == "head"]
    with pytest.raises(CrosswalkError, match="no context rows"):
        attach_person_ids(
            head_only,
            {b"0001": {"head": "INVENTED_H", "spouse": "INVENTED_S"}},
        )


def test_person_attachment_does_not_guess_across_interview_waves(
    INVENTED_sources,
):
    raw = _read(INVENTED_sources, [_invented_record()])
    with pytest.raises(CrosswalkError, match="one interview wave"):
        attach_person_ids(
            [raw[0], replace(raw[0], wave=1995)],
            {b"0001": {"head": "INVENTED_H"}},
        )


def test_empty_item_projection_refuses_before_consuming_records(
    INVENTED_sources,
):
    def INVENTED_records():
        pytest.fail("an empty item projection must refuse before reading")
        yield b""

    with pytest.raises(CrosswalkError, match="at least one item"):
        _read(INVENTED_sources, INVENTED_records(), items=[])


@INVENTED_PROPERTY_SETTINGS
@given(INVENTED_record=st.binary(min_size=16, max_size=16))
def test_empty_projection_cannot_drop_any_invented_record(
    INVENTED_sources, INVENTED_record
):
    with pytest.raises(CrosswalkError, match="at least one item"):
        _read(INVENTED_sources, [INVENTED_record], items=[])


def test_wave_without_present_rows_refuses_before_consuming_records(
    INVENTED_sources,
):
    registry = INVENTED_sources["registry"]
    registry["rows"] = []
    INVENTED_sources["registry_path"].write_text(
        json.dumps(registry), encoding="utf-8"
    )

    def INVENTED_records():
        pytest.fail("a wave without rows must refuse before reading")
        yield b""

    with pytest.raises(CrosswalkError, match="no present"):
        _read(INVENTED_sources, INVENTED_records())


@INVENTED_PROPERTY_SETTINGS
@given(INVENTED_person=st.integers())
def test_supplied_person_never_disappears_into_empty_raw_input(
    INVENTED_person,
):
    with pytest.raises(CrosswalkError, match="match the raw families"):
        attach_person_ids([], {b"0001": {"head": INVENTED_person}})
