"""Closed-schema and adjudication checks on INVENTED metadata and bytes only.

Every setup and fixed-width token in this module is invented. These tests
open no staged survey source and import no other test module.
"""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from populace_dynamics.data import psid_job_crosswalk_registry as registry

INVENTED_SETUP = (
    b"DATA LIST FILE='INVENTED_RECORDS' FIXED /\n"
    b"ID 1-4\nWORK 5-8\n.\nVARIABLE LABELS\n"
    b'ID "INVENTED interview"\nWORK "INVENTED employee"\n.\n'
)
INVENTED_VALUE = {
    "code": "1",
    "source_text": "Employee",
    "disposition": "substantive",
    "meaning": "employee",
    "alternatives": [],
    "facts": {},
}
INVENTED_ROW = {
    "row_id": "INVENTED_head_employment",
    "role": "head",
    "slot": "job_1",
    "item": "employee_self_or_mixed",
    "variable": "WORK",
    "label": "INVENTED employee",
    "start": 5,
    "end": 8,
    "codebook_page": 1,
    "question": "INVENTED Q1",
    "frame": "INVENTED employment categories",
    "frame_text": "INVENTED source describes employment categories",
    "universe": "INVENTED respondent",
    "values": [INVENTED_VALUE],
}
INVENTED_REGISTRY = {
    "schema_version": registry.SCHEMA_VERSION,
    "wave": 1994,
    "setup": {
        "relative_path": "family/1994/INVENTED.sps",
        "sha256": hashlib.sha256(INVENTED_SETUP).hexdigest(),
    },
    "codebook": {
        "relative_path": "family/1994/INVENTED_codebook.pdf",
        "sha256": "0" * 64,
    },
    "record_width": 8,
    "interview": {
        "variable": "ID",
        "label": "INVENTED interview",
        "start": 1,
        "end": 4,
    },
    "rows": [INVENTED_ROW],
    "absences": [
        {
            "role": "head",
            "slot": "job_1",
            "item": "industry",
            "statement": (
                "The pinned INVENTED setup and codebook have no "
                "industry item in this context."
            ),
        }
    ],
}


def INVENTED_wave_file(tmp_path, candidate=None):
    candidate = deepcopy(INVENTED_REGISTRY if candidate is None else candidate)
    path = tmp_path / f"wave{candidate['wave']}.json"
    path.write_text(json.dumps(candidate), encoding="utf-8")
    return path


def INVENTED_setup_file(tmp_path, source=INVENTED_SETUP):
    path = tmp_path / "family" / "1994" / "INVENTED.sps"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(source)
    return path


@st.composite
def INVENTED_token_rows(draw):
    width = draw(st.integers(min_value=1, max_value=8))
    number = draw(st.integers(min_value=0, max_value=10**width - 1))
    spare = width - len(str(number))
    left_spaces = draw(st.integers(min_value=0, max_value=spare))
    right_spaces = draw(
        st.integers(min_value=0, max_value=spare - left_spaces)
    )
    token = (
        b" " * left_spaces
        + str(number).zfill(width - left_spaces - right_spaces).encode("ascii")
        + b" " * right_spaces
    )
    row = deepcopy(INVENTED_ROW)
    row["end"] = row["start"] + width - 1
    row["values"][0]["code"] = f"0:{10**width - 1}"
    return row, token, number


def test_invented_closed_schema_is_valid():
    registry.validate_registry(deepcopy(INVENTED_REGISTRY))


def test_loading_is_detached_and_individually_registered(tmp_path):
    INVENTED_wave_file(tmp_path)
    first = registry.wave_registry(1994, tmp_path)
    first["rows"][0]["label"] = "changed by caller"
    assert registry.wave_registry(1994, tmp_path) == INVENTED_REGISTRY
    assert registry.registered_waves(tmp_path) == (1994,)


@pytest.mark.parametrize("wave", [1967, 1998, 2024, True, "1994", 1994])
def test_unregistered_wave_refuses_before_sources(tmp_path, wave):
    with pytest.raises(registry.CrosswalkError):
        registry.wave_registry(wave, tmp_path)


@pytest.mark.parametrize("wave", [1967, 1998, 2024, True, "1994"])
def test_invalid_wave_is_not_admitted_by_schema(wave):
    candidate = deepcopy(INVENTED_REGISTRY)
    candidate["wave"] = wave
    with pytest.raises(registry.CrosswalkError):
        registry.validate_registry(candidate)


def test_filename_wave_must_equal_declared_wave(tmp_path):
    path = INVENTED_wave_file(tmp_path)
    path.rename(tmp_path / "wave1995.json")
    with pytest.raises(registry.CrosswalkError, match="filename"):
        registry.wave_registry(1995, tmp_path)


def test_duplicate_json_keys_cannot_hide_multiple_dispositions(tmp_path):
    path = INVENTED_wave_file(tmp_path)
    source = path.read_text().replace(
        '"disposition": "substantive"',
        '"disposition": "missing", "disposition": "substantive"',
    )
    path.write_text(source)
    with pytest.raises(registry.CrosswalkError, match="Duplicate JSON"):
        registry.wave_registry(1994, tmp_path)


@pytest.mark.parametrize(
    "location",
    ["wave", "setup", "codebook", "interview", "row", "value", "absence"],
)
@given(
    key=st.sampled_from(["count", "percent", "frequency", "percentage", "n"])
)
@settings(deadline=None)
def test_schema_admits_no_frequency_fields(location, key):
    candidate = deepcopy(INVENTED_REGISTRY)
    target = {
        "wave": candidate,
        "setup": candidate["setup"],
        "codebook": candidate["codebook"],
        "interview": candidate["interview"],
        "row": candidate["rows"][0],
        "value": candidate["rows"][0]["values"][0],
        "absence": candidate["absences"][0],
    }[location]
    target[key] = 0
    with pytest.raises(registry.CrosswalkError, match="schema"):
        registry.validate_registry(candidate)


@pytest.mark.parametrize(
    "field,value",
    [
        ("item", "unknown"),
        ("role", "wife"),
        ("slot", ""),
        ("codebook_page", 0),
        ("start", 0),
        ("end", 4),
    ],
)
def test_unknown_items_and_invalid_coordinates_refuse(field, value):
    row = deepcopy(INVENTED_ROW)
    row[field] = value
    with pytest.raises(registry.CrosswalkError):
        registry.validate_row(row)


@given(INVENTED_token_rows())
@settings(deadline=None)
def test_exact_width_bytes_survive_adjudication(invented):
    row, token, number = invented
    result = registry.adjudicate_code(row, token)
    assert len(token) == row["end"] - row["start"] + 1
    assert result["raw_token"] == token
    assert result["raw_token"] is token
    assert result["numeric_code"] == number
    assert result["meaning"] == "employee"


@given(INVENTED_token_rows())
@settings(deadline=None)
def test_any_token_width_drift_refuses(invented):
    row, token, _ = invented
    for altered in (token[:-1], token + b" "):
        with pytest.raises(registry.CrosswalkError, match="width"):
            registry.adjudicate_code(row, altered)


@pytest.mark.parametrize(
    "token", [b"    ", b" 1.0", b"  1\t", b" 1e0", b"\xff001", "0001"]
)
def test_noninteger_or_nonbyte_token_refuses(token):
    with pytest.raises(registry.CrosswalkError):
        registry.adjudicate_code(deepcopy(INVENTED_ROW), token)


def test_unlisted_code_refuses():
    with pytest.raises(registry.CrosswalkError, match="disposition"):
        registry.adjudicate_code(deepcopy(INVENTED_ROW), b"0002")


@given(code=st.integers(min_value=0, max_value=9999))
@settings(deadline=None)
def test_explicitly_unverified_code_always_refuses(code):
    row = deepcopy(INVENTED_ROW)
    row["values"][0].update(
        code=str(code),
        disposition="unverified",
        meaning="unverified",
        alternatives=["INVENTED source meaning remains open"],
    )
    registry.validate_row(row)
    with pytest.raises(registry.CrosswalkError, match="Unverified"):
        registry.adjudicate_code(row, f"{code:04d}".encode("ascii"))


@given(
    disposition=st.sampled_from(["missing", "not_applicable", "not_asked"]),
    code=st.integers(min_value=0, max_value=9999),
)
@settings(deadline=None)
def test_named_source_disposition_is_preserved(disposition, code):
    row = deepcopy(INVENTED_ROW)
    row["values"][0].update(
        code=str(code),
        disposition=disposition,
        meaning=disposition,
        source_text=f"INVENTED explicit {disposition} source label",
    )
    result = registry.adjudicate_code(row, f"{code:04d}".encode("ascii"))
    assert result["disposition"] == disposition
    assert result["meaning"] == disposition


def test_source_words_do_not_override_explicit_adjudication():
    row = deepcopy(INVENTED_ROW)
    row["values"][0]["source_text"] = "INVENTED category contains NA text"
    assert registry.adjudicate_code(row, b"0001")["meaning"] == "employee"


@given(
    start=st.integers(min_value=0, max_value=100),
    width=st.integers(min_value=1, max_value=100),
)
@settings(deadline=None)
def test_overlapping_code_domains_never_receive_two_dispositions(start, width):
    row = deepcopy(INVENTED_ROW)
    first = row["values"][0]
    first["code"] = f"{start}:{start + width}"
    second = deepcopy(first)
    second.update(code=str(start + width), meaning="self")
    row["values"].append(second)
    with pytest.raises(registry.CrosswalkError, match="overlapping"):
        registry.validate_row(row)


@given(
    codes=st.lists(
        st.integers(min_value=0, max_value=9999),
        min_size=1,
        max_size=12,
        unique=True,
    )
)
@settings(deadline=None)
def test_disjoint_codes_have_exactly_one_disposition(codes):
    row = deepcopy(INVENTED_ROW)
    row["values"] = [
        dict(deepcopy(INVENTED_VALUE), code=str(code)) for code in codes
    ]
    registry.validate_row(row)
    for code in codes:
        result = registry.adjudicate_code(row, f"{code:04d}".encode("ascii"))
        assert result["numeric_code"] == code
        assert result["disposition"] == "substantive"


@given(
    meaning=st.sampled_from(["federal", "state", "local", "state_or_local"]),
    text=st.sampled_from(
        ["Government", "Public employer", "Works for government"]
    ),
)
@settings(deadline=None)
def test_government_never_adds_an_unstated_level(meaning, text):
    row = deepcopy(INVENTED_ROW)
    row["item"] = "government_level"
    row["values"][0].update(meaning=meaning, source_text=text)
    with pytest.raises(registry.CrosswalkError, match="lacks source"):
        registry.validate_row(row)
    row["values"][0]["meaning"] = "government_unspecified"
    assert (
        registry.adjudicate_code(row, b"0001")["meaning"]
        == "government_unspecified"
    )


@pytest.mark.parametrize(
    "meaning,text",
    [
        ("federal", "Federal government"),
        ("state", "State government"),
        ("local", "Local government"),
        ("state_or_local", "State or local government"),
    ],
)
def test_government_named_levels_are_preserved(meaning, text):
    row = deepcopy(INVENTED_ROW)
    row["item"] = "government_level"
    row["values"][0].update(meaning=meaning, source_text=text)
    assert registry.adjudicate_code(row, b"0001")["meaning"] == meaning


@given(
    meaning=st.sampled_from(["federal", "state", "local"]),
    aggregate=st.sampled_from(
        [
            "Federal, state, or local government",
            "Federal or state or local government",
            "Federal/state/local government",
        ]
    ),
)
@settings(deadline=None)
def test_government_aggregate_never_establishes_an_individual_level(
    meaning, aggregate
):
    row = deepcopy(INVENTED_ROW)
    row["item"] = "government_level"
    row["values"][0].update(meaning=meaning, source_text=aggregate)
    with pytest.raises(registry.CrosswalkError, match="source text authority"):
        registry.validate_row(row)
    row["values"][0]["meaning"] = "government_unspecified"
    registry.validate_row(row)


@given(
    meaning=st.sampled_from(["federal", "state", "local"]),
    negation=st.sampled_from(["Not", "Not employed by", "Other than"]),
)
@settings(deadline=None)
def test_government_negation_never_establishes_its_named_level(
    meaning, negation
):
    row = deepcopy(INVENTED_ROW)
    row["item"] = "government_level"
    row["values"][0].update(
        meaning=meaning, source_text=f"{negation} {meaning} government"
    )
    with pytest.raises(registry.CrosswalkError, match="source text authority"):
        registry.validate_row(row)


def test_state_frame_can_keep_numeric_domain_without_inventing_a_postal_map():
    row = deepcopy(INVENTED_ROW)
    row["item"] = "state_of_residence"
    row["values"][0].update(
        meaning="frame_category",
        source_text="INVENTED actual state",
        alternatives=["INVENTED postal mapping requires source manual"],
    )
    assert (
        registry.adjudicate_code(row, b"0001")["meaning"] == "frame_category"
    )
    row["values"][0].update(meaning="state", alternatives=[])
    with pytest.raises(registry.CrosswalkError, match="postal"):
        registry.validate_row(row)


def test_ambiguous_meaning_keeps_named_options():
    row = deepcopy(INVENTED_ROW)
    row["values"][0].update(
        meaning="ambiguous",
        alternatives=["employee", "both"],
    )
    assert registry.adjudicate_code(row, b"0001")["alternatives"] == [
        "employee",
        "both",
    ]
    row["values"][0]["alternatives"] = ["employee"]
    with pytest.raises(registry.CrosswalkError, match="named alternatives"):
        registry.validate_row(row)


@given(fact=st.sampled_from(registry.FACTS))
@settings(deadline=None)
def test_only_substantive_unambiguous_codes_can_establish_facts(fact):
    row = deepcopy(INVENTED_ROW)
    value = row["values"][0]
    value["facts"] = {fact: "establishes"}
    registry.validate_row(row)
    value.update(disposition="missing", meaning="missing")
    with pytest.raises(registry.CrosswalkError, match="cannot carry facts"):
        registry.validate_row(row)
    value.update(
        disposition="substantive",
        meaning="ambiguous",
        alternatives=["INVENTED yes", "INVENTED no"],
    )
    with pytest.raises(registry.CrosswalkError, match="cannot establish"):
        registry.validate_row(row)


def test_unknown_fact_and_unknown_fact_evidence_refuse():
    row = deepcopy(INVENTED_ROW)
    for facts in ({"unknown": "establishes"}, {"federal_service": "guessed"}):
        row["values"][0]["facts"] = facts
        with pytest.raises(registry.CrosswalkError):
            registry.validate_row(row)


@given(duplicate=st.sampled_from(["row_id", "context", "absence"]))
@settings(deadline=None)
def test_duplicate_registry_coordinates_refuse(duplicate):
    candidate = deepcopy(INVENTED_REGISTRY)
    row = deepcopy(candidate["rows"][0])
    if duplicate == "row_id":
        row["slot"] = "job_2"
        candidate["rows"].append(row)
    elif duplicate == "context":
        row["row_id"] += "_different_identifier"
        candidate["rows"].append(row)
    else:
        candidate["absences"].append(deepcopy(candidate["absences"][0]))
    with pytest.raises(registry.CrosswalkError, match="Duplicate"):
        registry.validate_registry(candidate)


def test_absence_cannot_contradict_present_context():
    candidate = deepcopy(INVENTED_REGISTRY)
    candidate["absences"][0]["item"] = "employee_self_or_mixed"
    with pytest.raises(registry.CrosswalkError, match="contradictory"):
        registry.validate_registry(candidate)


@given(INVENTED_token_rows())
@settings(deadline=None)
def test_adjudication_repeats_and_ignores_domain_order(invented):
    row, token, _ = invented
    row["values"].append(
        dict(deepcopy(INVENTED_VALUE), code="-1", meaning="self")
    )
    first = registry.adjudicate_code(row, token)
    assert registry.adjudicate_code(deepcopy(row), token) == first
    row["values"].reverse()
    assert registry.adjudicate_code(row, token) == first
    first["alternatives"].append("INVENTED caller edit")
    assert not registry.adjudicate_code(row, token)["alternatives"]


def test_invented_setup_checks_exact_bytes_label_and_columns(tmp_path):
    path = INVENTED_setup_file(tmp_path)
    registry.verify_setup(deepcopy(INVENTED_REGISTRY), path)


def test_invented_packed_layout_and_labels_stay_in_their_commands(tmp_path):
    source = INVENTED_SETUP.replace(b"ID 1-4\nWORK 5-8", b"ID 1-4 WORK 5-8")
    source += b'VALUE LABELS WORK 1 "INVENTED category".\n'
    candidate = deepcopy(INVENTED_REGISTRY)
    candidate["setup"]["sha256"] = hashlib.sha256(source).hexdigest()
    registry.verify_setup(candidate, INVENTED_setup_file(tmp_path, source))


@pytest.mark.parametrize("encoding", ["utf-8", "windows-1252"])
def test_exact_nonascii_label_uses_the_registered_source_decoder(
    tmp_path, encoding
):
    candidate = deepcopy(INVENTED_REGISTRY)
    candidate["rows"][0]["label"] = "INVENTED employé"
    source = (
        INVENTED_SETUP.decode("ascii")
        .replace("INVENTED employee", "INVENTED employé")
        .encode(encoding)
    )
    candidate["setup"]["sha256"] = hashlib.sha256(source).hexdigest()
    registry.verify_setup(candidate, INVENTED_setup_file(tmp_path, source))


@pytest.mark.parametrize(
    "field,value", [("label", "INVENTED EMPLOYEE"), ("start", 4), ("end", 7)]
)
def test_pinned_setup_still_checks_each_declared_field(tmp_path, field, value):
    path = INVENTED_setup_file(tmp_path)
    candidate = deepcopy(INVENTED_REGISTRY)
    candidate["rows"][0][field] = value
    with pytest.raises(registry.CrosswalkError, match="differs|differ"):
        registry.verify_setup(candidate, path)


@given(suffix=st.text(alphabet=" abcXYZ", min_size=1, max_size=12))
@settings(deadline=None)
def test_exact_label_equality_never_normalizes_a_registry_label(suffix):
    candidate = deepcopy(INVENTED_REGISTRY)
    candidate["rows"][0]["label"] += suffix
    with patch.object(Path, "read_bytes", return_value=INVENTED_SETUP):
        with pytest.raises(registry.CrosswalkError, match="exact label"):
            registry.verify_setup(candidate, Path("family/1994/INVENTED.sps"))


@given(
    start=st.integers(min_value=1, max_value=4),
    width=st.integers(min_value=1, max_value=4),
)
@settings(deadline=None)
def test_inclusive_setup_columns_must_equal_registered_columns(start, width):
    candidate = deepcopy(INVENTED_REGISTRY)
    candidate["rows"][0].update(start=start, end=start + width - 1)
    with patch.object(Path, "read_bytes", return_value=INVENTED_SETUP):
        with pytest.raises(registry.CrosswalkError, match="inclusive columns"):
            registry.verify_setup(candidate, Path("family/1994/INVENTED.sps"))


@given(
    unknown=st.text(
        alphabet="abcdefghijklmnopqrstuvwxyz", min_size=1, max_size=12
    ).filter(lambda value: value not in registry.ITEMS)
)
@settings(deadline=None)
def test_every_unknown_item_refuses(unknown):
    candidate = deepcopy(INVENTED_ROW)
    candidate["item"] = unknown
    with pytest.raises(registry.CrosswalkError, match="Unknown item"):
        registry.validate_row(candidate)


@given(suffix=st.text(alphabet=" abcdef", min_size=1, max_size=20))
@settings(deadline=None)
def test_changed_setup_bytes_refuse_even_when_layout_is_unchanged(suffix):
    candidate = deepcopy(INVENTED_REGISTRY)
    changed = INVENTED_SETUP + suffix.encode("ascii")
    with patch.object(Path, "read_bytes", return_value=changed):
        with pytest.raises(registry.CrosswalkError, match="Unpinned"):
            registry.verify_setup(candidate, Path("family/1994/INVENTED.sps"))


def test_setup_path_identity_refuses_before_open(tmp_path):
    path = tmp_path / "INVENTED_DIFFERENT.sps"
    assert not path.exists()
    with pytest.raises(registry.CrosswalkError, match="identity"):
        registry.verify_setup(deepcopy(INVENTED_REGISTRY), path)


def test_unpinned_setup_refuses(tmp_path):
    path = INVENTED_setup_file(tmp_path, INVENTED_SETUP + b" ")
    with pytest.raises(registry.CrosswalkError, match="Unpinned"):
        registry.verify_setup(deepcopy(INVENTED_REGISTRY), path)


def test_nonmetadata_source_suffix_refuses_before_open(tmp_path):
    path = tmp_path / "INVENTED_NOT_METADATA.bin"
    assert not path.exists()
    with pytest.raises(registry.CrosswalkError, match="SPSS"):
        registry.verify_setup(deepcopy(INVENTED_REGISTRY), path)


def test_registry_cannot_refer_to_an_archive_or_absolute_path():
    for field, path in [
        ("setup", "INVENTED.zip"),
        ("setup", "/INVENTED.sps"),
        ("codebook", "../INVENTED.pdf"),
    ]:
        candidate = deepcopy(INVENTED_REGISTRY)
        candidate[field]["relative_path"] = path
        with pytest.raises(registry.CrosswalkError, match="relative path"):
            registry.validate_registry(candidate)


@given(code=st.integers(min_value=0, max_value=9999))
@settings(deadline=None)
def test_both_incorporation_interests_remain_simultaneous(code):
    row = deepcopy(INVENTED_ROW)
    row["item"] = "incorporation"
    row["values"][0].update(code=str(code), source_text="Both", meaning="both")
    result = registry.adjudicate_code(row, f"{code:04d}".encode("ascii"))
    assert result["disposition"] == "substantive"
    assert result["meaning"] == "both"
    assert result["alternatives"] == []
    assert result["facts"] == {}
