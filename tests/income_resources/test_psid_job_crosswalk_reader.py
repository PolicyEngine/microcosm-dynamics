"""Invented fixed-width records exercise the job-crosswalk reader.

Every fixture and record in this module is invented. No family data file is
opened. The tiny setup is also invented; real-column examples and setup-label
verification belong to the separate metadata test module.
"""

from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Mapping
from dataclasses import FrozenInstanceError, fields, replace
from pathlib import Path
from unittest.mock import patch

import pytest
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st

from populace_dynamics.data.psid_job_crosswalk import (
    RawJobContextToken,
    adjudicate_job_context,
    attach_person_ids,
    read_family_job_context_raw,
)
from populace_dynamics.data.psid_job_crosswalk_registry import CrosswalkError

INVENTED_WAVE = 1994
INVENTED_RECORD_WIDTH = 16
INVENTED_SETUP = b"""FILE HANDLE INVENTED / NAME = 'INVENTED' .
DATA LIST FILE = INVENTED /
   I_ID 1 - 4
   I_HEAD 5 - 6
   I_SPOUSE 7 - 8
   I_SECOND 9 - 10
   I_STATE 11 - 12
   I_END 13 - 16
   .
EXECUTE .
FORMATS
   I_ID (F4.0)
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
        "source_text": "Government",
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


@pytest.fixture(scope="module", autouse=True)
def INVENTED_metadata_skips_the_pins():
    """Let invented metadata reach the checks that run before the pins.

    test_psid_job_crosswalk_artifacts.py tests the pins themselves.
    """
    with patch.multiple(
        "populace_dynamics.data.psid_job_crosswalk_registry",
        _require_pinned=lambda registry: None,
        _require_pinned_row=lambda row: None,
    ):
        yield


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
                    "source_text": "INVENTED state category",
                    "disposition": "substantive",
                    "meaning": "frame_category",
                    "alternatives": [],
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
                "question": "Q1",
                "frame": (
                    "INVENTED state frame"
                    if is_state
                    else "INVENTED government frame"
                ),
                "frame_text": (
                    "INVENTED textual code frame"
                    if is_state
                    else "Q1. Do you work for the federal, state, or local "
                    "government, a private company, or what?"
                ),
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


def _family_tokens(number: int) -> tuple[bytes, ...]:
    """Give each family, and each field within it, its own invented bytes."""
    return tuple(bytes([number, field]) for field in range(4))


def _source_slices(records) -> dict[tuple[bytes, str], bytes]:
    """Slice every field by the invented layout, never through the reader."""
    return {
        (record[:4], variable): record[start - 1 : end]
        for record in records
        for _, _, variable, _, start, end in INVENTED_SPECS
    }


def _returned_slices(result) -> dict[tuple[bytes, str], bytes]:
    return {
        (raw.family_interview_raw_token, raw.row_id): raw.raw_token
        for raw in result
    }


def test_each_family_role_and_slot_occurs_once(INVENTED_sources):
    INVENTED_records = [
        _invented_record(b"0002", _family_tokens(2)),
        _invented_record(b"0001", _family_tokens(1)),
    ]
    result = _read(INVENTED_sources, INVENTED_records)
    for records in (INVENTED_records, INVENTED_records[::-1]):
        returned = _returned_slices(_read(INVENTED_sources, records))
        assert returned == _source_slices(INVENTED_records)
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
    INVENTED_records = [
        _invented_record(family, _family_tokens(number))
        for number, family in enumerate(families)
    ]
    expected = _read(INVENTED_sources, INVENTED_records)
    assert _returned_slices(expected) == _source_slices(INVENTED_records)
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


@INVENTED_PROPERTY_SETTINGS
@given(family=st.binary(min_size=4, max_size=4))
@example(family=b"0001")
def test_record_subclass_cannot_replace_slices(INVENTED_sources, family):
    class INVENTED_Record(bytes):
        def __getitem__(self, key):
            return b"EVIL" if key == slice(0, 4) else super().__getitem__(key)

    record = INVENTED_Record(_invented_record(family))
    with pytest.raises(CrosswalkError, match="records must be bytes"):
        _read(INVENTED_sources, [record])


def test_raw_row_subclass_refuses_adjudication_and_attachment(
    INVENTED_sources,
):
    class INVENTED_Row(RawJobContextToken):
        def __eq__(self, other):
            return True

        def __ne__(self, other):
            return False

        __hash__ = RawJobContextToken.__hash__

    raw = next(
        row
        for row in _read(INVENTED_sources, [_invented_record()])
        if row.role == "head"
    )
    values = {field.name: getattr(raw, field.name) for field in fields(raw)}
    forged = INVENTED_Row(**{**values, "label": "INVENTED forged label"})
    with pytest.raises(CrosswalkError, match="expected a raw job-context"):
        adjudicate_job_context(
            [forged], registry_dir=INVENTED_sources["registry_dir"]
        )
    with pytest.raises(CrosswalkError, match="expected a raw job-context"):
        attach_person_ids([forged], {b"0001": {"head": "INVENTED_P"}})


def test_person_mapping_needs_plain_families_and_ids(INVENTED_sources):
    class INVENTED_Family(bytes):
        pass

    class INVENTED_Person(str):
        def __hash__(self):
            return id(self)

        def __eq__(self, other):
            return self is other

    rows = [
        row
        for row in _read(
            INVENTED_sources, [_invented_record()], items=["government_level"]
        )
        if row.slot == "main"
    ]
    with pytest.raises(CrosswalkError, match="invalid family"):
        attach_person_ids(
            rows, {INVENTED_Family(b"0001"): {"head": "A", "spouse": "B"}}
        )
    twins = {
        role: INVENTED_Person("INVENTED_P") for role in ("head", "spouse")
    }
    with pytest.raises(CrosswalkError, match="strings or integers"):
        attach_person_ids(rows, {b"0001": twins})

    class INVENTED_LookalikeType(type):
        def __eq__(cls, other):
            return other is str

        __hash__ = type.__hash__

    class INVENTED_Lookalike(str, metaclass=INVENTED_LookalikeType):
        pass

    with pytest.raises(CrosswalkError, match="strings or integers"):
        attach_person_ids(
            rows, {b"0001": {"head": INVENTED_Lookalike("A"), "spouse": "B"}}
        )


def test_person_attachment_reads_each_mapping_once(INVENTED_sources):
    class INVENTED_Shifting(Mapping):
        """Answer with checked roles once, then with unchecked ones."""

        def __init__(self):
            self.reads = 0

        def __iter__(self):
            return iter([b"0001"])

        def __len__(self):
            return 1

        def __getitem__(self, family):
            if family != b"0001":
                raise KeyError(family)
            self.reads += 1
            head = "INVENTED_H" if self.reads == 1 else 1.5
            return {"head": head, "spouse": "INVENTED_S"}

    rows = [
        row
        for row in _read(
            INVENTED_sources, [_invented_record()], items=["government_level"]
        )
        if row.slot == "main"
    ]
    result = attach_person_ids(rows, INVENTED_Shifting())
    assert {row.person_id for row in result} == {"INVENTED_H", "INVENTED_S"}


@pytest.mark.parametrize("field", ["raw_token", "family_interview_raw_token"])
@INVENTED_PROPERTY_SETTINGS
@given(family=st.binary(min_size=4, max_size=4))
@example(family=b"0001")
def test_raw_token_subclasses_refuse_before_interpretation(
    INVENTED_sources, field, family
):
    class INVENTED_Token(bytes):
        def __int__(self):
            return 2

    raw = _read(INVENTED_sources, [_invented_record(family)])[0]
    for kind in (INVENTED_Token, bytearray):
        forged = replace(raw, **{field: kind(getattr(raw, field))})
        _refuses_both_ways(
            INVENTED_sources, forged, "raw tokens must be bytes"
        )


def _refuses_both_ways(INVENTED_sources, raw, reason):
    """Adjudication and person attachment share one check of a raw row."""
    with pytest.raises(CrosswalkError, match=reason):
        adjudicate_job_context(
            [raw], registry_dir=INVENTED_sources["registry_dir"]
        )
    with pytest.raises(CrosswalkError, match=reason):
        attach_person_ids(
            [raw], {b"0001": {"head": "INVENTED_H", "spouse": "INVENTED_S"}}
        )


class INVENTED_Alias(str):
    """Text that claims to equal whatever it is compared with."""

    def __new__(cls, text, hashes_as):
        alias = super().__new__(cls, text)
        alias.hashes_as = hashes_as
        return alias

    def __eq__(self, other):
        return True

    def __ne__(self, other):
        return False

    def __hash__(self):
        return hash(self.hashes_as)


@pytest.mark.parametrize(
    "field",
    [
        field.name
        for field in fields(RawJobContextToken)
        if field.type in ("str", "str | None")
    ],
)
def test_text_that_fakes_equality_refuses(INVENTED_sources, field):
    raw = _read(INVENTED_sources, [_invented_record()])[0]
    alias = INVENTED_Alias("INVENTED forged", getattr(raw, field))
    _refuses_both_ways(
        INVENTED_sources,
        replace(raw, **{field: alias}),
        "text fields must be plain strings",
    )


def test_every_raw_field_has_a_checked_type():
    assert {field.type for field in fields(RawJobContextToken)} == {
        "int",
        "bytes",
        "str",
        "str | None",
    }


@INVENTED_PROPERTY_SETTINGS
@given(token=st.binary(max_size=6).filter(lambda token: len(token) != 2))
@example(token=b"1")
@example(token=b"001")
def test_token_width_must_equal_its_columns(INVENTED_sources, token):
    raw = _read(INVENTED_sources, [_invented_record()])[0]
    _refuses_both_ways(
        INVENTED_sources, replace(raw, raw_token=token), "width drift"
    )


def test_aliased_names_select_no_item_or_role(INVENTED_sources):
    alias = INVENTED_Alias("INVENTED unknown", "government_level")
    with pytest.raises(CrosswalkError, match="must contain item names"):
        _read(INVENTED_sources, INVENTED_unread_records(), items=[alias])
    rows = _read(INVENTED_sources, [_invented_record()])
    head = [row for row in rows if row.role == "head"]
    role = INVENTED_Alias("INVENTED unknown", "head")
    with pytest.raises(CrosswalkError, match="invalid family or roles"):
        attach_person_ids(head, {b"0001": {role: "INVENTED_P"}})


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
    everything = _read(INVENTED_sources, [_invented_record()])
    assert result == tuple(
        raw for raw in everything if raw.item == "government_level"
    )
    assert {raw.row_id for raw in result} == {"I_HEAD", "I_SPOUSE", "I_SECOND"}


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


def INVENTED_unread_records():
    pytest.fail("setup verification must precede record consumption")
    yield b""


def test_setup_pin_is_checked_before_consuming_records(INVENTED_sources):
    INVENTED_sources["setup"].write_bytes(INVENTED_SETUP + b"\n")
    with pytest.raises(CrosswalkError, match="Unpinned"):
        _read(INVENTED_sources, INVENTED_unread_records())


@pytest.mark.parametrize("field", ["label", "start", "end"])
@pytest.mark.parametrize("selected", [True, False])
def test_setup_label_and_position_drift_refuse(
    INVENTED_sources, field, selected
):
    registry = INVENTED_sources["registry"]
    registry["rows"][0][field] = (
        "INVENTED stale label"
        if field == "label"
        else (6 if field == "start" else 5)
    )
    INVENTED_sources["registry_path"].write_text(
        json.dumps(registry), encoding="utf-8"
    )
    requested = "government_level" if selected else "state_of_residence"
    reason = (
        "Setup exact label" if field == "label" else "Setup inclusive columns"
    )
    with pytest.raises(CrosswalkError, match=reason):
        _read(INVENTED_sources, INVENTED_unread_records(), items=[requested])


@pytest.mark.parametrize(
    ("comment_start", "label", "reason"),
    [
        (5, "INVENTED head government", "Setup inclusive columns"),
        (9, "INVENTED changed label", "Setup exact label"),
    ],
)
@INVENTED_PROPERTY_SETTINGS
@given(
    command=st.sampled_from(["*", "COMMENT", "comment", "CoMmEnT"]),
    gap=st.sampled_from([" ", "  ", "\t"]),
)
@example(command="*", gap=" ")
@example(command="COMMENT", gap=" ")
def test_setup_comments_cannot_supply_columns_or_labels(
    INVENTED_sources, comment_start, label, reason, command, gap
):
    """A declaration on the comment's own first line supplies nothing.

    One on a later line of an unfinished comment refuses instead:
    test_declaration_inside_an_unfinished_statement_refuses.
    """

    def declarations(prefix, first, text):
        return f"""{prefix}FILE HANDLE INVENTED / NAME = 'INVENTED' .
{prefix}DATA LIST FILE = INVENTED /
   I_ID 1-4
   WORK {first}-{first + 3}
   I_END 13-16
   .
{prefix}EXECUTE .
{prefix}FORMATS
   I_ID (F4.0)
   .
{prefix}VARIABLE LABELS
   I_ID "INVENTED family interview"
   WORK "{text}"
   I_END "INVENTED ending field"
   .
"""

    registry = copy.deepcopy(INVENTED_sources["registry"])
    row = registry["rows"][0]
    row.update(
        variable="WORK",
        row_id="WORK",
        start=comment_start,
        end=comment_start + 3,
    )
    registry["rows"] = [row]
    setup = (
        declarations(command + gap, comment_start, row["label"])
        + declarations("", 9, label)
    ).encode("ascii")
    INVENTED_sources["setup"].write_bytes(setup)
    registry["setup"]["sha256"] = hashlib.sha256(setup).hexdigest()
    path = INVENTED_sources["registry_path"]
    path.write_text(json.dumps(registry), encoding="utf-8")
    record = b"0001WRNGGOOD    "
    with pytest.raises(CrosswalkError, match=reason):
        _read(INVENTED_sources, [record])

    row.update(start=9, end=12, label=label)
    path.write_text(json.dumps(registry), encoding="utf-8")
    (raw,) = _read(INVENTED_sources, [record])
    assert raw.raw_token == b"GOOD"
    assert raw.label == label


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
        {"wave": 1994.0},
        {"earnings_reference_year": 1993.0},
        {"start": 5.0},
        {"end": 6.0},
        {"codebook_page": 1.0},
        {"codebook_page": True},
        {"raw_token": b"1"},
        {"family_interview_raw_token": b"1"},
        {"row_id": "INVENTED_UNKNOWN"},
    ],
)
def test_stale_or_forged_raw_provenance_refuses(INVENTED_sources, change):
    raw = _read(INVENTED_sources, [_invented_record()])
    # Prime the wave cache with a distinct valid row before the forged row.
    with pytest.raises(CrosswalkError):
        adjudicate_job_context(
            [raw[1], replace(raw[0], **change)],
            registry_dir=INVENTED_sources["registry_dir"],
        )


@INVENTED_PROPERTY_SETTINGS
@given(
    index=st.integers(0, len(INVENTED_SPECS) - 1),
    field=st.sampled_from(
        ["wave", "earnings_reference_year", "start", "end", "codebook_page"]
    ),
)
def test_equal_float_coordinates_refuse_before_registry_lookup(
    INVENTED_sources, index, field
):
    raw = _read(INVENTED_sources, [_invented_record()])[index]
    forged = replace(raw, **{field: float(getattr(raw, field))})
    _refuses_both_ways(
        INVENTED_sources, forged, "coordinates must be integers"
    )


def test_duplicate_raw_rows_refuse_in_adjudication(INVENTED_sources):
    raw = _read(INVENTED_sources, [_invented_record()])
    with pytest.raises(CrosswalkError, match="duplicate raw"):
        adjudicate_job_context(
            [raw[0], raw[0]], registry_dir=INVENTED_sources["registry_dir"]
        )


def _recipients(attached) -> dict[tuple[bytes, str], list]:
    """List the role and person ID that received each raw row."""
    received = {}
    for row in attached:
        key = row.raw.family_interview_raw_token, row.raw.row_id
        received.setdefault(key, []).append((row.person_role, row.person_id))
    return {key: sorted(people) for key, people in received.items()}


def _expected_recipients(raw, people) -> dict[tuple[bytes, str], list]:
    """Send a family row to both people and any other row to its own role."""
    return {
        (row.family_interview_raw_token, row.row_id): [
            (role, people[row.family_interview_raw_token][role])
            for role in ("head", "spouse")
            if row.role in (role, "family")
        ]
        for row in raw
    }


def test_explicit_person_attachment_preserves_roles_and_slots(
    INVENTED_sources,
):
    raw = _read(INVENTED_sources, [_invented_record()])
    INVENTED_people = {b"0001": {"head": "INVENTED_H", "spouse": "INVENTED_S"}}
    result = attach_person_ids(raw, INVENTED_people)
    assert len(raw) == 4
    assert len(result) == 5
    assert _recipients(result) == _expected_recipients(raw, INVENTED_people)
    assert {
        row.person_id for row in result if row.raw.row_id == "I_STATE"
    } == {"INVENTED_H", "INVENTED_S"}
    assert attach_person_ids(reversed(raw), INVENTED_people) == result


def test_a_family_business_answer_reaches_both_people(INVENTED_sources):
    """Filed under the head, the same answer would miss the spouse."""
    rows = _read(INVENTED_sources, [_invented_record()])
    (state,) = (row for row in rows if row.role == "family")
    business = replace(
        state,
        row_id="I_BUSINESS",
        slot="family_businesses",
        item="incorporation",
        variable="I_BUSINESS",
    )
    INVENTED_people = {b"0001": {"head": "INVENTED_H", "spouse": "INVENTED_S"}}
    result = attach_person_ids([business], INVENTED_people)
    assert _recipients(result) == {
        (b"0001", "I_BUSINESS"): [
            ("head", "INVENTED_H"),
            ("spouse", "INVENTED_S"),
        ]
    }
    with pytest.raises(CrosswalkError, match="no context rows"):
        attach_person_ids([replace(business, role="head")], INVENTED_people)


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
    assert _recipients(result) == _expected_recipients(raw, INVENTED_people)
    for row in result:
        family = row.raw.family_interview_raw_token
        assert row.person_id == INVENTED_people[family][row.person_role]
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


@INVENTED_PROPERTY_SETTINGS
@given(person=st.one_of(st.integers(), st.text(min_size=1, max_size=15)))
@example(person="INVENTED_PERSON")
def test_duplicate_person_with_distinct_role_rows_refuses(
    INVENTED_sources, person
):
    rows = _read(
        INVENTED_sources, [_invented_record()], items=["government_level"]
    )
    pair = [row for row in rows if row.slot == "main"]
    assert {row.role for row in pair} == {"head", "spouse"}
    assert len({row.row_id for row in pair}) == len(pair) == 2
    with pytest.raises(
        CrosswalkError, match="person ID has ambiguous family or role"
    ):
        attach_person_ids(pair, {b"0001": {"head": person, "spouse": person}})


def test_duplicate_source_row_refuses_person_attachment(INVENTED_sources):
    raw = _read(INVENTED_sources, [_invented_record()])
    with pytest.raises(CrosswalkError, match="duplicate raw"):
        attach_person_ids(
            [raw[0], raw[0]],
            {b"0001": {"head": "INVENTED_H"}},
        )


@INVENTED_PROPERTY_SETTINGS
@given(
    index=st.integers(0, len(INVENTED_SPECS) - 1),
    suffix=st.text(min_size=1, max_size=12),
)
@example(index=0, suffix="INVENTED_COPY")
def test_duplicate_slot_with_distinct_row_ids_refuses(
    INVENTED_sources, index, suffix
):
    row = _read(INVENTED_sources, [_invented_record()])[index]
    other = replace(row, row_id=row.row_id + suffix)
    role = "head" if row.role == "family" else row.role
    with pytest.raises(CrosswalkError, match="duplicate raw job-context slot"):
        attach_person_ids([row, other], {b"0001": {role: "INVENTED_P"}})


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
