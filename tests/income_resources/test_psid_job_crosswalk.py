"""Closed-schema and adjudication checks on INVENTED metadata and bytes only.

Every setup and fixed-width token in this module is invented. These tests
open no staged survey source and import no other test module.
"""

from __future__ import annotations

import hashlib
import json
import os
from copy import deepcopy
from itertools import product
from pathlib import Path
from unittest.mock import patch

import pytest
from hypothesis import assume, example, given, settings
from hypothesis import strategies as st

from populace_dynamics.data import psid_job_crosswalk_registry as registry

INVENTED_HANDLE = b"FILE HANDLE INVENTED / NAME = 'INVENTED_RECORDS' .\n"
INVENTED_MIDDLE = b"EXECUTE .\nFORMATS\n  WORK (F4.0)\n  .\n"
INVENTED_SETUP = (
    INVENTED_HANDLE
    + b"DATA LIST FILE='INVENTED_RECORDS' FIXED /\n"
    + b"  ID 1-4\n  WORK 5-8\n  .\n"
    + INVENTED_MIDDLE
    + b"VARIABLE LABELS\n"
    + b'  ID "INVENTED interview"\n  WORK "INVENTED employee"\n  .\n'
)
GOVERNMENT_QUESTION = (
    "Q1. Do you work for the federal, state, or local government, a "
    "private company, or what?"
)
INDUSTRY_QUESTION = "Q1. What kind of business is that in?"
OCCUPATION_QUESTION = "Q1. What is your main occupation?"
SOUGHT_QUESTION = "Q1. What kind of job are you looking for?"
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
    "question": "Q1",
    "frame": "INVENTED employment categories",
    "frame_text": "Q1. Do you work for someone else, yourself, or what?",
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


def INVENTED_government_row():
    row = deepcopy(INVENTED_ROW)
    row.update(item="government_level", frame_text=GOVERNMENT_QUESTION)
    return row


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


class INVENTED_false_integer(bytes):
    def __int__(self):
        return 2


@given(number=st.integers(min_value=0, max_value=9999))
@example(number=1)
@settings(deadline=None)
def test_code_cannot_override_integer_conversion(number):
    row = deepcopy(INVENTED_ROW)
    row["values"][0]["code"] = "0:9999"
    token = INVENTED_false_integer(f"{number:04d}".encode("ascii"))
    with pytest.raises(registry.CrosswalkError, match="width/type"):
        registry.adjudicate_code(row, token)


@given(width=st.integers(min_value=1, max_value=12))
@example(width=4)
@settings(deadline=None)
def test_signed_domain_endpoints_must_fit(width):
    row = deepcopy(INVENTED_ROW)
    row["end"] = row["start"] + width - 1
    lower, upper = 1 - 10 ** (width - 1), 10**width - 1
    value = row["values"][0]
    for code in (f"{lower}:{upper}", "00001", "-0"):
        value["code"] = code
        registry.validate_row(row)
    for code in (
        str(upper + 1),
        str(lower - 1),
        f"{upper}:{upper + 1}",
        f"{lower - 1}:0",
    ):
        value["code"] = code
        with pytest.raises(registry.CrosswalkError, match="width"):
            registry.validate_row(row)


@pytest.mark.parametrize("code", ["12345", "9999:10000", "-1000:-999"])
def test_four_byte_domain_overflow_refuses(code):
    row = deepcopy(INVENTED_ROW)
    row["values"][0]["code"] = code
    with pytest.raises(registry.CrosswalkError, match="width"):
        registry.validate_row(row)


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
    row["item"] = "occupation"
    row["values"][0].update(
        source_text="INVENTED category contains NA text",
        meaning="frame_category",
    )
    assert (
        registry.adjudicate_code(row, b"0001")["meaning"] == "frame_category"
    )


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
    second.update(
        code=str(start + width), meaning="self", source_text="Self only"
    )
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
    row = INVENTED_government_row()
    row["values"][0].update(meaning=meaning, source_text=text)
    with pytest.raises(registry.CrosswalkError, match="exact source meaning"):
        registry.validate_row(row)
    row["values"][0].update(
        meaning="government_unspecified", source_text="Government"
    )
    assert (
        registry.adjudicate_code(row, b"0001")["meaning"]
        == "government_unspecified"
    )


INVENTED_GOVERNMENT_READINGS = {
    "Federal government": "federal",
    "State government": "state",
    "Local government": "local",
    "Local government; public school system": "local",
    "State or local government": "state_or_local",
    "Private company; non-government": "private",
    "Government": "government_unspecified",
    "Self-employed": "other",
    "Other": "other",
    "INVENTED unreviewed answer": None,
    "Yes": None,
    "No": None,
}


@pytest.mark.parametrize(
    "meaning", sorted(registry.MEANINGS["government_level"])
)
@pytest.mark.parametrize("text", INVENTED_GOVERNMENT_READINGS)
def test_government_meaning_equals_its_one_reading(text, meaning):
    row = INVENTED_government_row()
    row["values"][0].update(
        meaning=meaning,
        source_text=text,
        alternatives=["federal", "state"] if meaning == "ambiguous" else [],
    )
    reading = INVENTED_GOVERNMENT_READINGS[text]
    if meaning == (reading or "ambiguous"):
        assert registry.adjudicate_code(row, b"0001")["meaning"] == meaning
    else:
        with pytest.raises(
            registry.CrosswalkError, match="exact source meaning"
        ):
            registry.validate_row(row)


@pytest.mark.parametrize(
    "question",
    [
        "Which employer did you turn down, the federal, state, or local "
        "government, a private company, or what?",
        "Did you decline to work for the federal, state, or local "
        "government, a private company, or what?",
        "Does your father work for the federal, state, or local government, "
        "a private company, or what?",
        "Would you work for the federal, state, or local government, a "
        "private company, or what?",
        "Do you work for the federal, state, or local government, a private "
        "company, or what? Which of these did you turn down?",
        "Do you work for someone else, yourself, or what?",
        "INVENTED statement without a question mark",
    ],
)
def test_government_answer_needs_a_question_about_ones_own_employer(question):
    row = INVENTED_government_row()
    row["values"][0].update(
        source_text="Federal government",
        meaning="federal",
        facts={"federal_service": "establishes"},
    )
    assert registry.adjudicate_code(row, b"0001")["facts"] == {
        "federal_service": "establishes"
    }
    row["frame_text"] = "Q1. " + question
    with pytest.raises(registry.CrosswalkError, match="exact source meaning"):
        registry.adjudicate_code(row, b"0001")


@pytest.mark.parametrize(
    "answer,meaning", [("Yes", "government_unspecified"), ("No", "other")]
)
def test_bare_government_answer_needs_a_yes_or_no_question(answer, meaning):
    row = INVENTED_government_row()
    row["values"][0].update(source_text=answer, meaning=meaning)
    with pytest.raises(registry.CrosswalkError, match="exact source meaning"):
        registry.validate_row(row)
    row["frame_text"] = (
        "Q1. Do you work for the federal, state or local government?"
    )
    assert registry.adjudicate_code(row, b"0001")["meaning"] == meaning
    row["values"][0]["meaning"] = (
        "other" if answer == "Yes" else "government_unspecified"
    )
    with pytest.raises(registry.CrosswalkError, match="exact source meaning"):
        registry.validate_row(row)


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
    row = INVENTED_government_row()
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
    row = INVENTED_government_row()
    row["values"][0].update(meaning=meaning, source_text=aggregate)
    with pytest.raises(registry.CrosswalkError, match="exact source meaning"):
        registry.validate_row(row)
    row["values"][0].update(
        meaning="ambiguous", alternatives=["federal", "state", "local"]
    )
    registry.validate_row(row)


@given(
    meaning=st.sampled_from(["federal", "state", "local"]),
    negation=st.sampled_from(["Not", "Not employed by", "Other than"]),
)
@settings(deadline=None)
def test_government_negation_never_establishes_its_named_level(
    meaning, negation
):
    row = INVENTED_government_row()
    row["values"][0].update(
        meaning=meaning, source_text=f"{negation} {meaning} government"
    )
    with pytest.raises(registry.CrosswalkError, match="exact source meaning"):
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
        source_text="INVENTED employee, or both",
        alternatives=["employee", "both"],
    )
    assert registry.adjudicate_code(row, b"0001")["alternatives"] == [
        "employee",
        "both",
    ]
    row["values"][0]["alternatives"] = ["employee"]
    with pytest.raises(registry.CrosswalkError, match="named alternatives"):
        registry.validate_row(row)
    # An answer with one reading can't be filed as open.
    row["values"][0].update(
        source_text="Someone else only", alternatives=["employee", "both"]
    )
    with pytest.raises(registry.CrosswalkError, match="exact source meaning"):
        registry.validate_row(row)


INVENTED_ESTABLISHMENTS = {
    "domestic_service": ("occupation", "Private Household Workers"),
    "agricultural_service": ("occupation", "Farm laborers and foremen"),
    "ministerial_service": ("occupation", "Clergy"),
    "railroad_covered_employer": ("industry", "Covered railroad employer"),
    "religious_order_service": ("industry", "Religious orders"),
    "federal_service": ("government_level", "Federal government"),
    "foreign_government_service": ("industry", "Foreign government"),
    "employer_school_nexus": (
        "industry",
        "Student employed by enrolled school",
    ),
}
INVENTED_ITEM_QUESTIONS = {
    "government_level": GOVERNMENT_QUESTION,
    "industry": INDUSTRY_QUESTION,
    "occupation": OCCUPATION_QUESTION,
}


def INVENTED_service_row(fact):
    row = deepcopy(INVENTED_ROW)
    value = row["values"][0]
    row["item"], value["source_text"] = INVENTED_ESTABLISHMENTS[fact]
    row["frame_text"] = INVENTED_ITEM_QUESTIONS[row["item"]]
    value["meaning"] = (
        "federal" if fact == "federal_service" else "frame_category"
    )
    value["facts"] = {fact: "establishes"}
    return row


@given(fact=st.sampled_from(registry.FACTS))
@settings(deadline=None)
def test_only_substantive_unambiguous_codes_can_establish_facts(fact):
    row = INVENTED_service_row(fact)
    value = row["values"][0]
    assert registry.adjudicate_code(row, b"0001")["facts"] == value["facts"]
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


SERVICE_FACTS = [fact for fact in registry.FACTS if fact != "federal_service"]


@pytest.mark.parametrize("fact", SERVICE_FACTS)
@pytest.mark.parametrize(
    "question",
    [
        "Q1. What kind of job would you take?",
        "Q1. What is your father's main occupation?",
        "Q1. What kind of business did you turn down?",
        "Q1. INVENTED statement without a question mark",
        # With no question ID either, only the missing question stops this.
        "INVENTED statement without a question mark",
        "Q1. What is your main occupation? Q2. Which job did you refuse?",
        "Q1. What kind of business is that in? Q2. Did you take it?",
    ],
)
def test_service_claim_under_an_unreviewed_question_stays_a_candidate(
    fact, question
):
    row = INVENTED_service_row(fact)
    row["frame_text"] = question
    assert registry.adjudicate_code(row, b"0001")["facts"] == {
        fact: "candidate_only"
    }


@pytest.mark.parametrize("fact", SERVICE_FACTS)
@pytest.mark.parametrize("slot", ["job_1", None, "main", "last_job"])
def test_job_sought_cannot_take_the_slot_of_a_job_held(fact, slot):
    row = INVENTED_service_row(fact)
    row.update(frame_text=SOUGHT_QUESTION, slot=slot)
    with pytest.raises(registry.CrosswalkError, match="disagree on the job"):
        registry.adjudicate_code(row, b"0001")
    row["slot"] = "head_job_sought"
    assert registry._job_attachment(row) == "prospective_job_sought"
    assert registry.adjudicate_code(row, b"0001")["facts"] == {
        fact: "candidate_only"
    }


@pytest.mark.parametrize("fact", SERVICE_FACTS)
@pytest.mark.parametrize(
    "label,slot",
    [
        ("INVENTED label", "unresolved_job_sought_or_held"),
        ("INVENTED OCC-JOB SOUGHT", "unresolved_job"),
        ("INVENTED OCC LOOKING FOR", "unresolved_job"),
    ],
)
def test_service_stays_a_candidate_if_any_field_names_a_job_sought(
    fact, label, slot
):
    row = INVENTED_service_row(fact)
    row.update(label=label, slot=slot)
    assert registry._job_attachment(row) == "unresolved_source_slot"
    assert registry.adjudicate_code(row, b"0001")["facts"] == {
        fact: "candidate_only"
    }
    row.update(label="INVENTED label", slot="unresolved_job")
    assert registry.adjudicate_code(row, b"0001")["facts"] == {
        fact: "establishes"
    }
    # A slot that claims to settle the job contradicts those words.
    row.update(label=label, slot=slot.removeprefix("unresolved_"))
    with pytest.raises(registry.CrosswalkError, match="disagree on the job"):
        registry.adjudicate_code(row, b"0001")


INVENTED_LEVELS = (
    "work for the federal, state, or local government, a private company, "
    "or what?"
)


@pytest.mark.parametrize(
    "worker,field,text",
    [
        ("head", "label", "INVENTED GOVT? (HD-E)"),
        ("head", "label", "INVENTED GOVT? (H-U)"),
        ("head", "label", "INVENTED GOVT? HU"),
        ("head", "label", "INVENTED GOVT RP"),
        ("head", "slot", "head_employed_main"),
        ("head", "frame_text", "Q1. Do you (head) " + INVENTED_LEVELS),
        (
            "head",
            "frame_text",
            "Q1. ([Do/Did] you/[Does/Did] reference person) "
            + INVENTED_LEVELS,
        ),
        ("spouse", "label", "INVENTED GOVT? (WF-E)"),
        ("spouse", "label", "INVENTED GOVT? (W-U)"),
        ("spouse", "label", "INVENTED GOVT? WU"),
        ("spouse", "label", "INVENTED GOVT SP"),
        ("spouse", "slot", "spouse_employed_main"),
        ("spouse", "frame_text", "Q1. Does she " + INVENTED_LEVELS),
        (
            "spouse",
            "frame_text",
            'Q1. Does your (wife/"wife") ' + INVENTED_LEVELS,
        ),
    ],
)
def test_text_about_one_worker_never_describes_the_other(worker, field, text):
    row = INVENTED_government_row()
    row["values"][0].update(
        source_text="Federal government",
        meaning="federal",
        facts={"federal_service": "establishes"},
    )
    row[field] = text
    for role in ("head", "spouse", "family"):
        row["role"] = role
        if role == worker:
            assert registry.adjudicate_code(row, b"0001")["facts"] == {
                "federal_service": "establishes"
            }
        else:
            with pytest.raises(
                registry.CrosswalkError, match="another worker"
            ):
                registry.adjudicate_code(row, b"0001")


INVENTED_NOTES = (
    "\nQ2. Record only the employer you turned down.",
    " Q2. Record only the employer you turned down.",
    "--second extra job Q2. Record only the employer you turned down.",
)


@pytest.mark.parametrize(
    "note", [*INVENTED_NOTES, " Record only a job you refused.", "--job 5"]
)
@pytest.mark.parametrize(
    "item,question,answer,meaning",
    [
        ("government_level", GOVERNMENT_QUESTION, "Other", "other"),
        (
            "employee_self_or_mixed",
            INVENTED_ROW["frame_text"],
            "Someone else",
            "employee",
        ),
        (
            "incorporation",
            "Q1. Is that an unincorporated business or a corporation?",
            "Corporation",
            "incorporated",
        ),
    ],
)
def test_text_after_a_choice_question_must_be_a_known_note(
    item, question, answer, meaning, note
):
    row = deepcopy(INVENTED_ROW)
    row.update(item=item, slot="main", frame_text=question)
    row["values"][0].update(source_text=answer, meaning=meaning)
    for known in (
        "",
        "--second extra job",
        "--current or most recent main job",
    ):
        row["frame_text"] = question + known
        assert registry.adjudicate_code(row, b"0001")["meaning"] == meaning
    row["frame_text"] = question + note
    with pytest.raises(registry.CrosswalkError, match="exact source meaning"):
        registry.adjudicate_code(row, b"0001")


@pytest.mark.parametrize("fact", SERVICE_FACTS)
@pytest.mark.parametrize("note", INVENTED_NOTES)
def test_service_needs_no_further_question_in_the_note(fact, note):
    row = INVENTED_service_row(fact)
    row["slot"] = "main"
    question = row["frame_text"]
    for known in (
        " INVENTED note about a code list.",
        " C8. Tell me a little more about what you do. INVENTED note.",
    ):
        row["frame_text"] = question + known
        assert registry.adjudicate_code(row, b"0001")["facts"] == {
            fact: "establishes"
        }
    row["frame_text"] = question + note
    assert registry.adjudicate_code(row, b"0001")["facts"] == {
        fact: "candidate_only"
    }


class INVENTED_Text(str):
    """Text that claims to equal whatever it is compared with."""

    def __eq__(self, other):
        return True

    def __ne__(self, other):
        return False

    __hash__ = str.__hash__


class INVENTED_Number(int):
    pass


class INVENTED_Object(dict):
    pass


class INVENTED_Array(list):
    pass


class INVENTED_LookalikeType(type):
    """A type that claims to equal JSON's own types, as no identity does."""

    def __eq__(cls, other):
        return any(other is kind for kind in (str, int, dict, list))

    __hash__ = type.__hash__


class INVENTED_LookalikeText(str, metaclass=INVENTED_LookalikeType):
    pass


class INVENTED_LookalikeNumber(int, metaclass=INVENTED_LookalikeType):
    pass


class INVENTED_LookalikeObject(dict, metaclass=INVENTED_LookalikeType):
    pass


class INVENTED_LookalikeArray(list, metaclass=INVENTED_LookalikeType):
    pass


def INVENTED_forgeries(value):
    """Give an equal value of each type that JSON never loads."""
    if type(value) is dict:
        yield INVENTED_Object(value)
        yield INVENTED_LookalikeObject(value)
        for key in value:
            yield {
                INVENTED_Text(name) if name == key else name: held
                for name, held in value.items()
            }
    elif type(value) is list:
        yield INVENTED_Array(value)
        yield INVENTED_LookalikeArray(value)
        yield tuple(value)
    elif type(value) is int:
        yield INVENTED_Number(value)
        yield INVENTED_LookalikeNumber(value)
        yield float(value)
    elif type(value) is str:
        yield INVENTED_Text(value)
        yield INVENTED_LookalikeText(value)
    if isinstance(value, (dict, list)):
        for key in value if type(value) is dict else range(len(value)):
            for forged in INVENTED_forgeries(value[key]):
                copied = value.copy()
                copied[key] = forged
                yield copied


def test_only_plain_json_types_pass():
    for candidate in INVENTED_forgeries(INVENTED_REGISTRY):
        with pytest.raises(registry.CrosswalkError, match="plain JSON"):
            registry.validate_registry(candidate)
    for candidate in INVENTED_forgeries(INVENTED_ROW):
        with pytest.raises(registry.CrosswalkError, match="plain JSON"):
            registry.adjudicate_code(candidate, b"0001")


INVENTED_JSON = st.recursive(
    st.none() | st.integers() | st.text(max_size=5),
    lambda inner: st.lists(inner, max_size=3)
    | st.dictionaries(st.text(max_size=5), inner, max_size=3),
    max_leaves=12,
)


def INVENTED_containers(value):
    """Yield the identity of every array and object in a plain value."""
    if isinstance(value, (dict, list)):
        yield id(value)
        for part in value.values() if isinstance(value, dict) else value:
            yield from INVENTED_containers(part)


@settings(max_examples=60, deadline=None)
@given(INVENTED_JSON)
def test_a_private_copy_equals_its_source_and_shares_no_container(value):
    copied = registry._private_copy(value)
    assert copied == value
    assert json.dumps(copied) == json.dumps(value)
    assert not set(INVENTED_containers(copied)).intersection(
        INVENTED_containers(value)
    )


@settings(max_examples=60, deadline=None)
@given(INVENTED_JSON, st.data())
def test_any_part_of_another_type_refuses(value, data):
    forgeries = list(INVENTED_forgeries(value))
    assume(forgeries)
    forged = data.draw(st.sampled_from(forgeries))
    with pytest.raises(registry.CrosswalkError, match="plain JSON"):
        registry._plain(forged)


def test_metadata_that_holds_itself_or_nests_deeply_refuses():
    looped = deepcopy(INVENTED_ROW)
    looped["values"].append(looped)
    wave = deepcopy(INVENTED_REGISTRY)
    wave["absences"].append(wave["absences"])
    deep = deepcopy(INVENTED_ROW)
    nested = []
    for _ in range(40):
        nested = [nested]
    deep["values"][0]["alternatives"] = nested
    for check in (
        lambda: registry.validate_row(looped),
        lambda: registry.adjudicate_code(looped, b"0001"),
        lambda: registry.validate_registry(wave),
        lambda: registry.validate_row(deep),
        lambda: registry.adjudicate_code(deep, b"0001"),
    ):
        with pytest.raises(registry.CrosswalkError, match="Circular or deep"):
            check()


def test_adjudication_reads_its_own_copy_of_the_row():
    """An edit to the caller's row after the checks can't change a meaning."""
    row = deepcopy(INVENTED_ROW)

    def edit_after_the_checks(checked):
        row["values"][0].update(meaning="self", source_text="Self-employed")

    with patch.object(registry, "_require_pinned_row", edit_after_the_checks):
        result = registry.adjudicate_code(row, b"0001")
    assert result["meaning"] == "employee"
    assert result["source_text"] == "Employee"


def test_validators_check_their_own_copies():
    """An edit to the caller's object after the copy can't change a check."""
    keys = registry._keys
    cases = (
        (registry.validate_row, deepcopy(INVENTED_ROW), "codebook_page", 0),
        (
            registry.validate_registry,
            deepcopy(INVENTED_REGISTRY),
            "schema_version",
            "INVENTED",
        ),
    )
    for validate, caller, field, edited in cases:

        def edit_after_the_copy(
            value, *args, caller=caller, field=field, edited=edited
        ):
            caller[field] = edited
            keys(value, *args)

        with patch.object(registry, "_keys", edit_after_the_copy):
            validate(caller)
        assert caller[field] == edited


def test_setup_check_needs_a_plain_text_path(tmp_path):
    class INVENTED_Path(str):
        pass

    setup = tmp_path / "family" / "1994" / "INVENTED.sps"
    setup.parent.mkdir(parents=True)
    setup.write_bytes(INVENTED_SETUP)
    registry.verify_setup(deepcopy(INVENTED_REGISTRY), setup)
    with pytest.raises(registry.CrosswalkError, match="plain setup path"):
        registry.verify_setup(
            deepcopy(INVENTED_REGISTRY), INVENTED_Path(setup)
        )


def test_code_bounds_need_plain_text():
    class INVENTED_Code(str):
        def split(self, sep=None, maxsplit=-1):
            return ["1", "9"]

    assert registry.code_bounds("1") == (1, 1)
    with pytest.raises(registry.CrosswalkError, match="must be text"):
        registry.code_bounds(INVENTED_Code("1"))


def test_a_slot_names_the_other_worker_after_an_underscore():
    row = deepcopy(INVENTED_ROW)
    row.update(role="spouse", slot="universe_head_extra_job_1")
    with pytest.raises(registry.CrosswalkError, match="another worker"):
        registry.validate_row(row)


def test_no_cannot_mean_both_through_a_forged_equality():
    """Text that equals every reading would pass as any meaning."""
    row = deepcopy(INVENTED_ROW)
    row["item"] = "incorporation"
    row["frame_text"] = "Q1. Is your business incorporated?"
    for meaning in ("both", INVENTED_Text("both")):
        row["values"][0].update(source_text="No", meaning=meaning)
        with pytest.raises(registry.CrosswalkError):
            registry.adjudicate_code(row, b"0001")


@pytest.mark.parametrize("code", range(1, 9))
def test_merged_main_sought_and_last_job_question_stays_unresolved(code):
    """PSID's 1969 field V640 holds one code for all three questions."""
    row = INVENTED_service_row("domestic_service")
    row["frame_text"] = (
        "D2. What is your main occupation?\n"
        "E1. What kind of job are you looking for?\n"
        "F2. What kind of work did you do when you worked?\nINVENTED note."
    )
    row["values"][0]["code"] = str(code)
    for slot in ("job_1", "job_sought_original_coding"):
        row["slot"] = slot
        with pytest.raises(registry.CrosswalkError, match="disagree"):
            registry.validate_row(row)
    row["slot"] = "unresolved_main_sought_or_last_job"
    assert registry._job_attachment(row) == "unresolved_source_slot"
    token = f"{code:04d}".encode("ascii")
    assert registry.adjudicate_code(row, token)["facts"] == {
        "domestic_service": "candidate_only"
    }


@pytest.mark.parametrize(
    "question",
    [
        "Q1. What job are you looking for?",
        "Q1. What is your main occupation? Q2. Are you looking for work?",
        "Q1. What is your main occupation? Name a job you are looking for.",
    ],
)
@pytest.mark.parametrize("slot", ["job_1", "job_sought", "unresolved_job"])
def test_unreviewed_question_about_a_job_sought_refuses(question, slot):
    row = INVENTED_service_row("domestic_service")
    row.update(frame_text=question, slot=slot)
    with pytest.raises(registry.CrosswalkError, match="Unreviewed question"):
        registry.validate_row(row)


@pytest.mark.parametrize(
    "label,suffix,slot,agrees",
    [
        ("INVENTED GOVT--JOB 4", "--JOB 4", "job_4", True),
        ("INVENTED GOVT--JOB 4", "--JOB 3", "job_4", False),
        ("INVENTED GOVT--JOB 4", "--JOB 3", "job_3", False),
        ("INVENTED GOVT--JOB 4", "--JOB 4", "job_3", False),
        ("INVENTED GOVT", "--JOB 3", "job_4", False),
        ("INVENTED GOVT XJB3", "--FOURTH EXTRA JOB", "extra_job_3", False),
        ("INVENTED GOVT XJB4", "--FOURTH EXTRA JOB", "extra_job_4", True),
        ("INVENTED XTRA JOB2", "--FIRST EXTRA JOB", "extra_job_2", False),
        ("INVENTED XTRA JOB2", "--SECOND EXTRA JOB", "extra_job_2", True),
        ("INVENTED GOVT", "--SECOND EXTRA JOB", "e_extra_job_3", False),
        ("INVENTED GOVT", "--SECOND EXTRA JOB", "e_extra_job_2", True),
        ("INVENTED GOVT--JOB 2 OR JOB 3", "", "main", False),
        ("INVENTED GOVT", "", "main", True),
    ],
)
def test_slot_label_and_question_give_one_job_number(
    label, suffix, slot, agrees
):
    row = INVENTED_government_row()
    row.update(label=label, frame_text=GOVERNMENT_QUESTION + suffix, slot=slot)
    row["values"][0].update(
        source_text="Federal government", meaning="federal"
    )
    if agrees:
        assert registry._job_attachment(row) == "source_context"
        registry.validate_row(row)
    else:
        with pytest.raises(registry.CrosswalkError, match="number other jobs"):
            registry.validate_row(row)
    row["slot"] = "unresolved_job_slot"
    assert registry._job_attachment(row) == "unresolved_source_slot"
    registry.validate_row(row)


INVENTED_READINGS = {
    # One 1968 entry prints two questions about family businesses.
    (
        "incorporation",
        "Did you (R and Family) own a business at any time in 1967 or have a "
        "financial interest in any business enterprise? Is it a corporation "
        "or an unincorporated business, or both?",
    ): {
        "Yes, incorporated": "incorporated",
        "Yes, unincorporated": "not_incorporated",
        "Yes, both kinds": "both",
        "Both": None,
        "Yes": None,
    },
    (
        "employee_self_or_mixed",
        "By that do you mean you have one job, and are employed by both "
        "someone else and yourself? Or two separate jobs, one for someone "
        "else and another which is self- employment?",
    ): {
        "One job": "both",
        "Two jobs": "ambiguous",
        "Both someone else and self": None,
    },
    (
        "employee_self_or_mixed",
        "Were you self-employed or working for someone else at that time?"
        "--HEAD",
    ): {
        "Self-employed": "self",
        "Working for someone else": "employee",
        "Both": "both",
        "Other": None,
    },
    (
        "employee_self_or_mixed",
        "Were you working for the same employer as you have now, a different "
        "one, or were you self-employed?",
    ): {
        "Same": "employee",
        "Different employer": "employee",
        "Self-employed": "self",
        "Someone else": None,
    },
    (
        "employee_self_or_mixed",
        "We want to know what you (HEAD) were doing just before you started "
        "that (position/work situation). Did you have another position with "
        "the same employer, were you unemployed and looking for work, "
        "temporarily laid off, working for a different employer, "
        "self-employed, or what?",
    ): {
        "Same employer": "employee",
        "Different employer": "employee",
        "Self-employed": "self",
        "Unemployed and looking for work": "other",
        "Temporarily laid off": "other",
        "Both": None,
    },
    (
        "employee_self_or_mixed",
        "What happened to that job--did the company go out of business, were "
        "you laid off, or what?",
    ): {
        "Was self-employed": "self",
        "Was self-employed before": "self",
        "Laid off; fired": "other",
        "Wasn't working before this": "other",
        # An answer that pools self-employment with quitting has no reading.
        "Quit; resigned; retired; pregnant; was self-employed before": None,
        "Someone else": None,
    },
    (
        "employee_self_or_mixed",
        "What happened to the job you had before--did the company fold, were "
        "you laid-off or what? (for those looking for work or unemployed) "
        "(1969) See V643 for code for those currently working or not in the "
        "labor force on this variable.",
    ): {
        "Was self-employed before": "self",
        "Laid off, fired": "other",
        "Self only": None,
    },
}


@pytest.mark.parametrize(
    "item,question,text,reading",
    [
        (item, question, text, reading)
        for (item, question), answers in INVENTED_READINGS.items()
        for text, reading in answers.items()
    ],
)
def test_a_two_part_question_reads_only_its_own_printed_answers(
    item, question, text, reading
):
    """An answer with no reading can only be filed as ambiguous."""
    row = deepcopy(INVENTED_ROW)
    slot = "last_job_before_us" if "at that time" in question else "main"
    row.update(item=item, slot=slot, frame_text="Q1. " + question)
    for meaning in sorted(registry.MEANINGS[item]):
        row["values"][0].update(
            meaning=meaning,
            source_text=text,
            alternatives=["one", "two"] if meaning == "ambiguous" else [],
        )
        if meaning == (reading or "ambiguous"):
            assert registry.adjudicate_code(row, b"0001")["meaning"] == meaning
            continue
        with pytest.raises(
            registry.CrosswalkError, match="exact source meaning"
        ):
            registry.validate_row(row)
    # A further instruction makes it another question.
    row["frame_text"] += " Q2. Record only the employer you turned down."
    row["values"][0].update(meaning=reading or "both", alternatives=[])
    if reading not in (None, "ambiguous"):
        with pytest.raises(
            registry.CrosswalkError, match="exact source meaning"
        ):
            registry.validate_row(row)


JOB_ENDED_QUESTIONS = (
    "What happened to that job--did the company go out of business, was she "
    "laid off, or what?",
    "What happened to the job you had before - did the company fold, were "
    "you laid off, or what?",
)


@pytest.mark.parametrize(
    "asked,text,reads",
    [
        ("Q1", f"Q1. {JOB_ENDED_QUESTIONS[0]}", True),
        # One 1968 entry and two of 1976 print two questions.
        (
            "Q1; G5",
            f"Q1. {JOB_ENDED_QUESTIONS[1]} G5. Did the company you worked "
            "for fold, were you laid off, or what?",
            True,
        ),
        (
            "Q1; Q2",
            f"Q1, Q2. {JOB_ENDED_QUESTIONS[0]} Why are you no longer "
            "working?",
            True,
        ),
        ("Q1; Q3", f"Q1. {JOB_ENDED_QUESTIONS[0]}", False),
        ("Q2", f"Q1. {JOB_ENDED_QUESTIONS[0]}", False),
        ("Q2; Q1", f"Q1, Q2. {JOB_ENDED_QUESTIONS[0]}", False),
        ("Q1", f"Q1. {JOB_ENDED_QUESTIONS[0]} Did you mind?", False),
    ],
)
def test_a_row_names_only_the_questions_its_text_prints(asked, text, reads):
    row = deepcopy(INVENTED_ROW)
    row.update(role="spouse", question=asked, frame_text=text)
    row["values"][0].update(
        source_text="Was self-employed before", meaning="self"
    )
    if reads:
        assert registry.adjudicate_code(row, b"0001")["meaning"] == "self"
        return
    with pytest.raises(registry.CrosswalkError, match="exact source meaning"):
        registry.validate_row(row)


def test_only_a_reviewed_phrase_may_mention_a_search_for_work():
    row = deepcopy(INVENTED_ROW)
    question = f"Q1. {JOB_ENDED_QUESTIONS[1]}"
    reviewed = " (for those looking for work or unemployed)"
    row["frame_text"] = question + reviewed
    assert registry._job_attachment(row) == "source_context"
    for note in (
        " (for those looking for work)",
        " (for those looking for a better job)",
        reviewed + " Q2. Are you looking for work?",
    ):
        row["frame_text"] = question + note
        with pytest.raises(
            registry.CrosswalkError, match="Unreviewed question"
        ):
            registry.validate_row(row)


@pytest.mark.parametrize(
    "note", ["--LAST POSITION", "--NEXT-TO-LAST POSITION"]
)
def test_a_government_question_may_name_a_past_position(note):
    row = INVENTED_government_row()
    row.update(slot="last_job", frame_text=GOVERNMENT_QUESTION + note)
    row["values"][0].update(
        source_text="Federal government",
        meaning="federal",
        facts={"federal_service": "establishes"},
    )
    assert registry.adjudicate_code(row, b"0001")["facts"] == {
        "federal_service": "establishes"
    }
    row["frame_text"] += " YOU TURNED DOWN"
    with pytest.raises(registry.CrosswalkError, match="exact source meaning"):
        registry.validate_row(row)


def test_only_one_reviewed_label_may_end_in_the_other_workers_code():
    """1990 V18168 asks the head, though its label ends in W-E."""
    row = INVENTED_government_row()
    row["frame_text"] = GOVERNMENT_QUESTION.replace("you", "you (HEAD)")
    row["values"][0].update(
        source_text="Federal government", meaning="federal"
    )
    row["label"] = "B45 WRK GOV-OTR EMP? W-E"
    registry.validate_row(row)
    for change in (
        {"role": "spouse"},
        {"role": "family"},
        {"label": "B45 WRK GOV-OTR EMP? W-U"},
        {"label": "B46 WRK GOV-OTR EMP? W-E"},
        {"slot": "spouse_other_employer"},
        {"frame_text": GOVERNMENT_QUESTION.replace("you", "she")},
    ):
        with pytest.raises(registry.CrosswalkError, match="another worker"):
            registry.validate_row({**row, **change})


@pytest.mark.parametrize(
    "label",
    [
        "G1A WHETHER HEAD OR SPOUSE FARMER",
        "G1A WHETHER REF PERSON OR SPOUSE FARMER",
    ],
)
def test_the_joint_farmer_checkpoint_may_name_both_workers(label):
    row = INVENTED_service_row("agricultural_service")
    row.update(label=label, frame_text="Q1. INVENTED CHECKPOINT")
    row["values"][0].update(
        source_text="Both are farmers or ranchers",
        facts={"agricultural_service": "candidate_only"},
    )
    for role in ("head", "spouse"):
        row["role"] = role
        assert registry.adjudicate_code(row, b"0001")["facts"] == {
            "agricultural_service": "candidate_only"
        }
        with pytest.raises(registry.CrosswalkError, match="another worker"):
            registry.validate_row(dict(row, label=label + " NOW"))
    with pytest.raises(registry.CrosswalkError, match="another worker"):
        registry.validate_row(dict(row, role="family"))


@pytest.mark.parametrize(
    "worker,note",
    [
        ("head", "--HEAD"),
        ("head", "--STATE FOR HEAD"),
        ("spouse", '--WIFE/"WIFE"'),
        ("spouse", '--STATE FOR WIFE/"WIFE"'),
    ],
)
def test_a_worker_named_after_the_question_fixes_the_role(worker, note):
    row = deepcopy(INVENTED_ROW)
    row.update(
        item="state_of_residence",
        slot="first_job_in_us",
        frame_text="Q1. Where did you get your first job?" + note,
    )
    row["values"][0].update(meaning="frame_category")
    for role in ("head", "spouse", "family"):
        row["role"] = role
        if role == worker:
            registry.validate_row(row)
        else:
            with pytest.raises(
                registry.CrosswalkError, match="another worker"
            ):
                registry.validate_row(row)


HISTORICAL_SLOTS = [
    "first_job_history_original_coding",
    "universe_source_questionnaire_first_job_as_labeled",
    "universe_e_first_job_as_labeled",
    "universe_u_first_job_as_labeled",
    "first_full_time_job",
    "last_job_before_us",
    "first_job_in_us",
]


@pytest.mark.parametrize("slot", HISTORICAL_SLOTS)
@pytest.mark.parametrize("fact", ["domestic_service", "agricultural_service"])
def test_a_first_job_never_establishes_a_service(fact, slot):
    row = INVENTED_service_row(fact)
    assert registry._job_attachment(row) == "source_context"
    assert registry.adjudicate_code(row, b"0001")["facts"] == {
        fact: "establishes"
    }
    row["slot"] = slot
    assert registry._job_attachment(row) == "historical_job"
    assert registry.adjudicate_code(row, b"0001")["facts"] == {
        fact: "candidate_only"
    }


@pytest.mark.parametrize("slot", ["first_extra_job", "job_1", "last_job"])
def test_other_slots_are_not_first_jobs(slot):
    row = INVENTED_service_row("domestic_service")
    row["slot"] = slot
    assert registry._job_attachment(row) == "source_context"
    assert registry.adjudicate_code(row, b"0001")["facts"] == {
        "domestic_service": "establishes"
    }


@pytest.mark.parametrize(
    "change",
    [
        {"label": "HEADS FIRST JOB"},
        {"label": "M4 FIRST OCCUPATION-HD"},
        {"label": "FIRST REGULAR JOB HD  K4"},
        {"label": "OCCUP-HD 1ST"},
        {"label": "K4 OCC-HDS 1ST JOB"},
        {"label": "L72 OCCUPATION 1ST FULL TIME JOB-HD"},
        {"label": "M4-4A OCC LAST JOB BEFORE CAME TO US (H)"},
        {
            "frame_text": "Q1. Think of your first full-time, regular job; "
            "what did you do?"
        },
    ],
)
def test_text_that_names_a_first_job_needs_a_slot_that_says_so(change):
    row = INVENTED_service_row("domestic_service")
    row.update(change)
    for slot in (None, "job_1", "last_job"):
        row["slot"] = slot
        with pytest.raises(registry.CrosswalkError, match="omits the work"):
            registry.validate_row(row)
    for slot, attachment in (
        ("first_full_time_job", "historical_job"),
        ("unresolved_job", "unresolved_source_slot"),
    ):
        row["slot"] = slot
        assert registry._job_attachment(row) == attachment
        assert registry.adjudicate_code(row, b"0001")["facts"] == {
            "domestic_service": "candidate_only"
        }


def test_a_first_job_slot_left_unresolved_establishes_no_service():
    row = INVENTED_service_row("domestic_service")
    row["slot"] = "unresolved_first_job_or_main"
    assert registry._job_attachment(row) == "unresolved_source_slot"
    assert registry.adjudicate_code(row, b"0001")["facts"] == {
        "domestic_service": "candidate_only"
    }


def test_the_job_before_arrival_question_needs_its_own_slot():
    row = deepcopy(INVENTED_ROW)
    row["frame_text"] = (
        "Q1. Was she self-employed or working for someone else at that "
        'time?--WIFE/"WIFE"'
    )
    row["role"] = "spouse"
    row["values"][0].update(source_text="Self-employed", meaning="self")
    with pytest.raises(registry.CrosswalkError, match="omits the work"):
        registry.validate_row(row)
    row["slot"] = "last_job_before_us"
    assert registry.adjudicate_code(row, b"0001")["meaning"] == "self"


def test_the_job_a_respondent_has_in_mind_is_a_job_sought():
    row = INVENTED_service_row("domestic_service")
    row["frame_text"] = "Q1. What kind of job do you have in mind?"
    for slot in ("job_1", None, "last_job"):
        row["slot"] = slot
        with pytest.raises(registry.CrosswalkError, match="disagree on the"):
            registry.validate_row(row)
    row["slot"] = "job_sought_retired_or_other_nonworker_original_coding"
    assert registry._job_attachment(row) == "prospective_job_sought"
    assert registry.adjudicate_code(row, b"0001")["facts"] == {
        "domestic_service": "candidate_only"
    }
    row["frame_text"] = "Q1. What other work do you have in mind?"
    with pytest.raises(registry.CrosswalkError, match="Unreviewed question"):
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
    # Leave room for a signed second code even in one-digit examples.
    row["end"] += 1
    token = b" " + token
    row["values"].append(
        dict(
            deepcopy(INVENTED_VALUE),
            code="-1",
            meaning="self",
            source_text="Self only",
        )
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
    source = INVENTED_SETUP.replace(b"ID 1-4\n  WORK 5-8", b"ID 1-4 WORK 5-8")
    assert source != INVENTED_SETUP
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
    with patch.object(registry, "_read_setup", return_value=INVENTED_SETUP):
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
    with patch.object(registry, "_read_setup", return_value=INVENTED_SETUP):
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
    with patch.object(registry, "_read_setup", return_value=changed):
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
    row.update(
        item="incorporation",
        frame_text=(
            "Q1. Is it a corporation or an unincorporated business, or do "
            "you have an interest in both kinds?"
        ),
    )
    row["values"][0].update(code=str(code), source_text="Both", meaning="both")
    result = registry.adjudicate_code(row, f"{code:04d}".encode("ascii"))
    assert result["disposition"] == "substantive"
    assert result["meaning"] == "both"
    assert result["alternatives"] == []
    assert result["facts"] == {}


def INVENTED_verify_source(tmp_path, source, candidate=None):
    wave = deepcopy(candidate or INVENTED_REGISTRY)
    wave["setup"]["sha256"] = hashlib.sha256(source).hexdigest()
    registry.verify_setup(wave, INVENTED_setup_file(tmp_path, source))


@pytest.mark.parametrize("prefix", [b"TITLE ", b"OTHER "])
def test_command_names_only_at_statement_start(tmp_path, prefix):
    for command in (b"DATA LIST", b"VARIABLE LABELS"):
        source = INVENTED_SETUP.replace(command, prefix + command)
        with pytest.raises(registry.CrosswalkError, match="Unsupported"):
            INVENTED_verify_source(tmp_path, source)


@given(quote=st.sampled_from([b"'", b'"']), spaces=st.integers(1, 6))
@example(quote=b"'", spaces=1)
@settings(deadline=None)
def test_setup_quoted_commands_are_inert(tmp_path_factory, quote, spaces):
    prefix = (
        b"FILE HANDLE INVENTED / NAME = "
        + quote
        + b"INVENTED"
        + quote * 2
        + b". "
        + b" " * spaces
    )
    source = (
        prefix
        + b"DATA LIST / ID 1-4 WORK 5-8. VARIABLE LABELS"
        + quote
        + b".\n"
    )
    source += INVENTED_SETUP.removeprefix(INVENTED_HANDLE).replace(
        b"WORK 5-8", b"WORK 6-8"
    )
    with pytest.raises(registry.CrosswalkError, match="inclusive columns"):
        INVENTED_verify_source(tmp_path_factory.mktemp("INVENTED"), source)


def test_setup_complete_statements_and_escaped_quotes(tmp_path):
    candidate = deepcopy(INVENTED_REGISTRY)
    candidate["rows"][0]["label"] = 'INVENTED. "employee"'
    source = (
        INVENTED_HANDLE
        + b"Data LIST FILE='a/b. c' / ID 1-4 WORK 5-8. \r\n"
        + INVENTED_MIDDLE
        + b"Variable LABELS ID 'INVENTED interview' "
        + b'WORK "INVENTED. ""employee""".\n'
    )
    INVENTED_verify_source(tmp_path, source, candidate)
    # A period inside a label on its own line does not end the command.
    source = source.replace(b'""".\n', b'"""\n  .\n')
    INVENTED_verify_source(tmp_path, source, candidate)


@pytest.mark.parametrize(
    "suffix",
    [
        b"DATA LIST / TAIL 1-8.\n",
        b"DATA LIST / ID 1-4 WORK 5-8.\n",
        b'VARIABLE LABELS WORK "INVENTED employee".\n',
        b"variable labels work 'INVENTED changed'.\n",
    ],
)
def test_duplicate_setup_declarations_across_statements_refuse(
    tmp_path, suffix
):
    with pytest.raises(registry.CrosswalkError, match="Misplaced"):
        INVENTED_verify_source(tmp_path, INVENTED_SETUP + suffix)


@pytest.mark.parametrize("extra", [b"work 6-8", b"WORK TO OTHER 5-8"])
def test_ambiguous_layout_refuses(tmp_path, extra):
    source = INVENTED_SETUP.replace(b"WORK 5-8", b"WORK 5-8 " + extra)
    with pytest.raises(registry.CrosswalkError, match="Duplicate|Ambiguous"):
        INVENTED_verify_source(tmp_path, source)


def test_label_declared_twice_in_one_command_refuses(tmp_path):
    source = INVENTED_SETUP.removesuffix(b"  .\n")
    INVENTED_verify_source(tmp_path, source + b"  .\n")
    source += b"  WORK 'INVENTED changed'\n  .\n"
    with pytest.raises(registry.CrosswalkError, match="Duplicate setup"):
        INVENTED_verify_source(tmp_path, source)


@pytest.mark.parametrize(
    "suffix,reason",
    [
        (b"", "Unterminated setup statement"),
        (b"  WORK 'unfinished.\n", "Unterminated setup string"),
        (b"  WORK ???.\n", "Ambiguous setup declaration"),
    ],
)
def test_unfinished_or_ambiguous_labels_refuse(tmp_path, suffix, reason):
    source = INVENTED_SETUP.removesuffix(b"  .\n") + suffix
    with pytest.raises(registry.CrosswalkError, match=reason):
        INVENTED_verify_source(tmp_path, source)


@given(depth=st.integers(min_value=0, max_value=3), relative=st.booleans())
@example(depth=0, relative=False)
@example(depth=1, relative=True)
@example(depth=2, relative=False)
@example(depth=3, relative=True)
@settings(deadline=None)
def test_setup_refuses_symlinks_at_every_level(
    tmp_path_factory, depth, relative
):
    root = tmp_path_factory.mktemp("INVENTED") / "INVENTED_ROOT"
    path = INVENTED_setup_file(root)
    component = (path, path.parent, path.parent.parent, root)[depth]
    target = component.rename(component.with_name("INVENTED_TARGET"))
    component.symlink_to(
        target.name if relative else target, target_is_directory=depth > 0
    )
    with pytest.raises(registry.CrosswalkError, match="open"):
        registry.verify_setup(INVENTED_REGISTRY, path)


def test_setup_fifo_refuses_before_read(tmp_path):
    path = tmp_path / INVENTED_REGISTRY["setup"]["relative_path"]
    path.parent.mkdir(parents=True)
    os.mkfifo(path)
    original_open = os.open
    leaves = []

    def INVENTED_open(name, flags, *, dir_fd=None):
        if Path(name).name == path.name:
            # Stop a blocking mutant before it can wait for a writer.
            assert flags & os.O_NONBLOCK
            assert dir_fd is not None
            leaves.append(original_open(name, flags, dir_fd=dir_fd))
            return leaves[-1]
        return original_open(name, flags, dir_fd=dir_fd)

    with (
        patch.object(Path, "read_bytes", side_effect=AssertionError),
        patch.object(os, "open", INVENTED_open),
        patch.object(os, "fstat", wraps=os.fstat) as fstat,
        patch.object(os, "read", side_effect=AssertionError),
        pytest.raises(registry.CrosswalkError, match="regular file"),
    ):
        registry.verify_setup(INVENTED_REGISTRY, path)
    assert len(leaves) == 1
    fstat.assert_any_call(leaves[0])


@pytest.mark.parametrize("header", [b"FREE /", b"FIXED", b"/"])
def test_setup_ambiguous_layout_header_refuses(tmp_path, header):
    source = INVENTED_HANDLE + b"DATA LIST " + header + b".\n"
    source += INVENTED_SETUP.removeprefix(INVENTED_HANDLE)
    with pytest.raises(registry.CrosswalkError, match="layout header"):
        INVENTED_verify_source(tmp_path, source)


def test_setup_rejects_unterminated_tail(tmp_path):
    for tail in [b"VARIABLE LABELS WORK", b"TITLE 'INVENTED."]:
        with pytest.raises(registry.CrosswalkError, match="Unterminated"):
            INVENTED_verify_source(tmp_path, INVENTED_SETUP + tail)


def test_setup_rejects_unterminated_string(tmp_path):
    with pytest.raises(
        registry.CrosswalkError, match="Unterminated setup string"
    ):
        INVENTED_verify_source(
            tmp_path, INVENTED_SETUP + b"TITLE 'INVENTED.\n"
        )


@given(
    answer=st.sampled_from(["Yes", "No"]),
    question=st.sampled_from(
        [
            "Is your business unincorporated?",
            "Is your business incorporated or unincorporated?",
            "Is your business incorporated? Or not?",
            "Are you the owner?",
        ]
    ),
)
@example(answer="Yes", question="Is your business unincorporated?")
@settings(deadline=None)
def test_bare_answers_require_the_recorded_affirmative_question(
    answer, question
):
    row = deepcopy(INVENTED_ROW)
    row["item"] = "incorporation"
    row["values"][0].update(
        source_text=answer,
        meaning="incorporated" if answer == "Yes" else "not_incorporated",
    )
    for identifier, frame in [
        ("Q1", "Q1. " + question),
        ("Q2", "Q1. Is your business incorporated?"),
        (None, "Q1. Is your business incorporated?"),
    ]:
        row.update(question=identifier, frame_text=frame)
        with pytest.raises(
            registry.CrosswalkError, match="exact source meaning"
        ):
            registry.adjudicate_code(row, b"0001")


@pytest.mark.parametrize(
    "text,meaning,question",
    [
        ("Someone else only", "employee", "Is your business incorporated?"),
        (
            "Someone else only",
            "employee",
            "Do you work for someone else, yourself, or what",
        ),
        (
            "Federal government",
            "employee",
            "Do you work for someone else, yourself, or what?",
        ),
        (
            "Not self-employed",
            "self",
            "Do you work for someone else, yourself, or what?",
        ),
        (
            "Self-employed businessmen and farmers (V. 197 = 3, 8)",
            "self",
            "Do you work for someone else, yourself, or what?",
        ),
        (
            "Yes",
            "employee",
            "Do you work for someone else, yourself, or what?",
        ),
    ],
)
def test_employment_question_and_phrase_must_agree(text, meaning, question):
    row = deepcopy(INVENTED_ROW)
    row["frame_text"] = "Q1. " + question
    row["values"][0].update(source_text=text, meaning=meaning)
    with pytest.raises(registry.CrosswalkError, match="exact source meaning"):
        registry.adjudicate_code(row, b"0001")


def test_extra_job_employer_question_supports_employee_status():
    row = deepcopy(INVENTED_ROW)
    row.update(role="spouse", slot="extra_job_2")
    row["frame_text"] = (
        "Q1. Did she work for the federal, state, or local government, a private company, or what?--second extra job"
    )
    row["values"][0].update(
        source_text="Federal government",
        facts={"federal_service": "establishes"},
    )
    result = registry.adjudicate_code(row, b"0001")
    assert result["meaning"] == "employee"
    assert result["facts"] == {"federal_service": "establishes"}


@given(
    change=st.sampled_from(["frame", "code", "source_text", "alternatives"])
)
@example(change="alternatives")
@settings(deadline=None)
def test_postal_mapping_is_specific_to_source_frame_and_code(change):
    row = deepcopy(INVENTED_ROW)
    row.update(item="state_of_residence", frame="INVENTED frame")
    value = row["values"][0]
    value.update(source_text="New York", meaning="state", alternatives=["NY"])
    INVENTED_mapping = {("INVENTED frame", "1", "New York"): "NY"}
    with patch.object(registry, "_POSTAL_BY_SOURCE", INVENTED_mapping):
        assert registry.adjudicate_code(row, b"0001")["meaning"] == "state"
        if change == "frame":
            row["frame"] = "INVENTED different frame"
        else:
            value[change] = {
                "code": "2",
                "source_text": "INVENTED different state",
                "alternatives": ["CA"],
            }[change]
        with pytest.raises(registry.CrosswalkError, match="postal"):
            registry.validate_row(row)


@pytest.mark.parametrize(
    "question",
    [
        "Is your business not incorporated?",
        "Did you work for someone else, yourself, or what?",
    ],
)
def test_incorporation_choice_requires_a_matching_question(question):
    row = deepcopy(INVENTED_ROW)
    row.update(item="incorporation", frame_text="Q1. " + question)
    row["values"][0].update(source_text="Corporation", meaning="incorporated")
    with pytest.raises(registry.CrosswalkError, match="exact source meaning"):
        registry.adjudicate_code(row, b"0001")


def test_derived_employment_requires_the_recorded_classification():
    row = deepcopy(INVENTED_ROW)
    row["question"] = None
    row["values"][0].update(
        source_text="Self-employed businessmen and farmers (V. 197 = 3, 8)",
        meaning="self",
    )
    with pytest.raises(registry.CrosswalkError, match="exact source meaning"):
        registry.adjudicate_code(row, b"0001")
    row["frame_text"] = (
        "(Collapsed V. 197) Whether working at time of interview in 1968 and whether self-employed or not"
    )
    assert registry.adjudicate_code(row, b"0001")["meaning"] == "self"
    row["values"][0]["source_text"] = "Not self-employed"
    with pytest.raises(registry.CrosswalkError, match="exact source meaning"):
        registry.adjudicate_code(row, b"0001")


def test_candidate_claim_does_not_need_an_establishing_phrase():
    row = deepcopy(INVENTED_ROW)
    row.update(item="industry")
    row["values"][0].update(
        source_text="Transportation",
        meaning="frame_category",
        facts={"railroad_covered_employer": "candidate_only"},
    )
    assert registry.adjudicate_code(row, b"0001")["facts"] == {
        "railroad_covered_employer": "candidate_only"
    }


@pytest.mark.parametrize("command", [b"*", b"COMMENT"])
def test_setup_comment_prose_preserves_statement_boundaries(tmp_path, command):
    comment = (
        command
        + b""" Don't read 'this. DATA LIST / ID 1-4 WORK 5-8.' as syntax.
"""
    )
    INVENTED_verify_source(tmp_path, comment + INVENTED_SETUP)


@given(
    command=st.sampled_from(["*", "COMMENT", "comment"]),
    stop=st.sampled_from([". ", ".  ", ".\t", "' . "]),
    ending=st.sampled_from([".\n", ". \r\n", ".\t\n"]),
)
@example(command="*", stop=". ", ending=".\n")
@settings(deadline=None)
def test_period_inside_a_comment_line_cannot_free_a_declaration(
    command, stop, ending
):
    layout, labels = INVENTED_SETUP.decode().split("VARIABLE LABELS\n")
    for old in (
        "DATA LIST / ID 1-4 WORK 6-8",
        'VARIABLE LABELS OLD "INVENTED old"',
    ):
        comment = f"{command} INVENTED note{stop}{old}{ending}"
        for text in (
            comment + INVENTED_SETUP.decode(),
            layout + comment + "VARIABLE LABELS\n" + labels,
            INVENTED_SETUP.decode() + comment,
        ):
            assert registry._setup_fields(text) == (
                {"ID": (1, 4), "WORK": (5, 8)},
                {"ID": "INVENTED interview", "WORK": "INVENTED employee"},
            )


@pytest.mark.parametrize(
    "command,reason",
    [
        ("* INVENTED note. ", "Misplaced"),
        ("GET DATA /TYPE=TXT. ", "Unsupported"),
    ],
)
def test_declarations_found_only_after_a_midline_period_refuse(
    tmp_path, command, reason
):
    source = INVENTED_SETUP.replace(
        b"DATA LIST FILE='INVENTED_RECORDS' FIXED /\n  ID 1-4\n  WORK 5-8\n",
        command.encode() + b"DATA LIST / ID 1-4 WORK 5-8\n",
    )
    assert source != INVENTED_SETUP
    with pytest.raises(registry.CrosswalkError, match=reason):
        INVENTED_verify_source(tmp_path, source)


@pytest.mark.parametrize(
    "before,after,reason",
    [
        (b"ID 1-4\n", b"ID 1-4\n\n", "Blank line"),
        (b"WORK 5-8\n  .\n", b"WORK 5-8\n", "Unterminated setup statement"),
        (b"  WORK 5-8\n", b"WORK 5-8\n", "Unterminated setup statement"),
        (b"DATA LIST", b"* INVENTED note\nDATA LIST", "Unterminated"),
        (b"DATA LIST", b"* INVENTED note\n\nDATA LIST", "Blank line"),
        (b"WORK 5-8\n", b"WORK 5-8 /* INVENTED note\n", "Comment inside"),
        (b"WORK 5-8\n", b"WORK 5-8 (2)\n", "Ambiguous"),
        (b"VARIABLE", b"* INVENTED\rVARIABLE", "Stray line break"),
        (b"INVENTED interview", b"INVENTED\n  interview", "setup string"),
        (b"WORK 5-8\n", b"WORK 5-8. ID 1-4\n", "Ambiguous"),
    ],
)
def test_layouts_spss_modes_read_differently_refuse(
    tmp_path, before, after, reason
):
    assert INVENTED_SETUP.count(before) == 1
    source = INVENTED_SETUP.replace(before, after)
    with pytest.raises(registry.CrosswalkError, match=reason):
        INVENTED_verify_source(tmp_path, source)


def test_declaration_inside_an_unfinished_statement_refuses(tmp_path):
    for opening in (
        b"TITLE INVENTED",
        b"* INVENTED note",
        b"*",
        b"COMMENT",
        b"CoMmEnT",
    ):
        late = opening + b"\nDATA LIST / ID 1-4 WORK 6-8\n.\n"
        for source in (late + INVENTED_SETUP, INVENTED_SETUP + late):
            with pytest.raises(
                registry.CrosswalkError, match="Unterminated setup statement"
            ):
                INVENTED_verify_source(tmp_path, source)


INVENTED_COMMANDS = (
    "FILE HANDLE INVENTED / NAME = 'INVENTED' .",
    "DATA LIST FILE = INVENTED FIXED /\n   ID 1 - 2 .",
    "EXECUTE .",
    "FORMATS\n   ID (F2.0) .",
    "VARIABLE LABELS\n   ID 'INVENTED interview' .",
)


def test_setup_commands_run_once_and_in_order():
    """Try every sequence of up to five commands, and a sixth anywhere."""
    whole = tuple(range(5))
    sequences = [
        picks for size in range(6) for picks in product(whole, repeat=size)
    ]
    sequences += [
        (*whole[:at], extra, *whole[at:]) for at in range(6) for extra in whole
    ]
    read = []
    for picks in sequences:
        text = "\n".join(INVENTED_COMMANDS[pick] for pick in picks)
        if picks == whole:
            read.append(picks)
            assert registry._setup_fields(text) == (
                {"ID": (1, 2)},
                {"ID": "INVENTED interview"},
            )
        else:
            # Only a sequence that stops early gets past every command.
            early = picks == whole[: len(picks)]
            fault = "Missing" if early else "Misplaced"
            with pytest.raises(
                registry.CrosswalkError, match=f"{fault} setup command"
            ):
                registry._setup_fields(text)
    assert read == [whole]


@pytest.mark.parametrize("omitted", range(5))
def test_a_setup_that_lacks_one_command_refuses(tmp_path, omitted):
    statements = INVENTED_SETUP.split(b".\n")[:-1]
    # The FORMATS statement itself holds "F4.0", which ends no line.
    assert len(statements) == 5
    del statements[omitted]
    source = b"".join(statement + b".\n" for statement in statements)
    fault = "Missing" if omitted == 4 else "Misplaced"
    with pytest.raises(registry.CrosswalkError, match=fault):
        INVENTED_verify_source(tmp_path, source)


# SPSS never runs the declarations after FINISH, inside DO IF or among
# inline data. It does run an abbreviated or a second label command.
@pytest.mark.parametrize(
    "command",
    [
        b"FINISH.",
        b"BEGIN DATA.",
        b"END DATA.",
        b"DO IF (1 = 0).",
        b"INPUT PROGRAM.",
        b"DEFINE !INVENTED ().",
        b"INCLUDE 'INVENTED.sps'.",
        b"VAR LAB WORK 'INVENTED changed'.",
        b"VARIABLE LABEL WORK 'INVENTED changed'.",
        b"VARIABLE LABELSWORK 'INVENTED changed'.",
        b"VALUE LABELS WORK 1 'INVENTED category'.",
        b"RENAME VARIABLES (ID=WORK) (WORK=ID).",
    ],
)
def test_other_setup_commands_refuse(tmp_path, command):
    layout, labels = INVENTED_SETUP.split(b"VARIABLE LABELS")
    for source in (
        command + b"\n" + INVENTED_SETUP,
        layout + command + b"\nVARIABLE LABELS" + labels,
        INVENTED_SETUP + command + b"\n",
    ):
        with pytest.raises(
            registry.CrosswalkError, match="Unsupported setup command"
        ):
            INVENTED_verify_source(tmp_path, source)


def test_labels_inside_inline_data_refuse(tmp_path):
    source = (
        INVENTED_HANDLE
        + b"DATA LIST / ID 1-4 (A) WORK 5-8 (A).\n"
        + INVENTED_MIDDLE
        + b"BEGIN DATA.\nVARIABLE LABELS ID 'INVENTED interview' "
        + b"WORK 'INVENTED employee'.\nEND DATA.\n"
    )
    with pytest.raises(registry.CrosswalkError, match="Unsupported"):
        INVENTED_verify_source(tmp_path, source)
    source = source.replace(b"BEGIN DATA.\n", b"").replace(b"END DATA.\n", b"")
    INVENTED_verify_source(tmp_path, source)


@pytest.mark.parametrize("opening", [b"* note", b"COMMENT note", b"FORMATS"])
@pytest.mark.parametrize(
    "late",
    [
        b"VARIABLE LABELS WORK 'INVENTED changed'.",
        b"VARIABLE\n LABELS WORK 'INVENTED changed'.",
        b"VAR LAB WORK 'INVENTED changed'.",
        b"+ VARIABLE LABELS WORK 'INVENTED changed'.",
        b"FINISH.",
    ],
)
def test_any_column_one_line_in_an_open_statement_refuses(
    tmp_path, opening, late
):
    source = INVENTED_SETUP + opening + b"\n" + late + b"\n"
    with pytest.raises(
        registry.CrosswalkError, match="Unterminated setup statement"
    ):
        INVENTED_verify_source(tmp_path, source)


def test_comment_banner_and_indented_commands_pass(tmp_path):
    banner = b"****************\n   Label : INVENTED\n***************.\n\n"
    handle = b"FILE HANDLE PSID / NAME = '[PATH]\\INVENTED.TXT' LRECL = 8 .\n"
    middle = b"   EXECUTE .\n   FORMATS\n   WORK (F4.0)\n   .\n   "
    source = banner + INVENTED_SETUP.replace(INVENTED_HANDLE, handle)
    assert source.count(INVENTED_MIDDLE) == 1
    INVENTED_verify_source(tmp_path, source.replace(INVENTED_MIDDLE, middle))
