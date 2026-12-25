"""Evidence and differential guards on INVENTED metadata only.

No staged survey source, real record or existing test module is imported.
All apparent source documents, code values and hashes below are invented.
"""

from __future__ import annotations

import ast
import hashlib
import json
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from populace_dynamics.data import psid_job_crosswalk_evidence as evidence
from populace_dynamics.data.psid_job_crosswalk_registry import (
    SCHEMA_VERSION,
    CrosswalkError,
    adjudicate_code,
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


def INVENTED_value(code, text, meaning, facts=None):
    return {
        "code": str(code),
        "source_text": text,
        "disposition": "substantive",
        "meaning": meaning,
        "alternatives": [],
        "facts": {} if facts is None else facts,
    }


INVENTED_QUESTIONS = {
    "government_level": (
        "Q1. Do you work for the federal, state, or local government, a "
        "private company, or what?"
    ),
    "occupation": "Q1. What is your main occupation?",
    "industry": "Q1. What kind of business is that in?",
    "incorporation": (
        "Q1. Is it a corporation or an unincorporated business, or do you "
        "have an interest in both kinds?"
    ),
}


def INVENTED_row(item, values, *, slot="job_1"):
    return {
        "row_id": "INVENTED_" + item,
        "role": "head",
        "slot": slot,
        "item": item,
        "variable": "INVENTED_" + item.upper(),
        "label": "INVENTED " + item,
        "start": 2,
        "end": 4,
        "codebook_page": 1,
        "question": "Q1",
        "frame": "INVENTED frame",
        "frame_text": INVENTED_QUESTIONS.get(item, "INVENTED source frame"),
        "universe": "INVENTED respondent",
        "values": values,
    }


INVENTED_REGISTRY = {
    "schema_version": SCHEMA_VERSION,
    "wave": 1994,
    "setup": {"relative_path": "family/1994/INVENTED.sps", "sha256": "a" * 64},
    "codebook": {
        "relative_path": "family/1994/INVENTED_codebook.pdf",
        "sha256": "b" * 64,
    },
    "record_width": 4,
    "interview": {
        "variable": "INVENTED_ID",
        "label": "INVENTED ID",
        "start": 1,
        "end": 1,
    },
    "rows": [
        INVENTED_row(
            "government_level",
            [
                INVENTED_value(
                    1,
                    "Federal government",
                    "federal",
                    {"federal_service": "establishes"},
                ),
                INVENTED_value(2, "Other", "other"),
            ],
        ),
        INVENTED_row(
            "occupation",
            [
                INVENTED_value(
                    1,
                    "Private Household Workers",
                    "frame_category",
                    {"domestic_service": "establishes"},
                ),
            ],
        ),
        INVENTED_row(
            "industry",
            [
                INVENTED_value(
                    1,
                    "Transportation",
                    "frame_category",
                    {"railroad_covered_employer": "candidate_only"},
                ),
            ],
        ),
    ],
    "absences": [],
}
INVENTED_MODERN_ROW = {
    "wave": 1994,
    "item": "government_level",
    "variable": "INVENTED_GOVERNMENT_LEVEL",
    "label": "INVENTED government_level",
    "start": 2,
    "end": 4,
    "role": "head",
    "slot": "job_1",
}
INVENTED_SOURCE = {
    "path": "INVENTED_modern.json",
    "sha256": "c" * 64,
    "kind": "modern",
    "rows": [INVENTED_MODERN_ROW],
}


def INVENTED_fact(table, fact):
    return next(row for row in table["rows"] if row["fact"] == fact)


def test_fact_table_has_every_fact_and_only_named_conditional_cases():
    table = evidence.build_fact_evidence([deepcopy(INVENTED_REGISTRY)])
    assert (
        tuple(row["fact"] for row in table["rows"]) == evidence.FIELD_PURPOSES
    )
    for fact, *source in (
        ("government_level", "government_level", "INVENTED_government_level"),
        ("federal_service", "government_level", "INVENTED_government_level"),
        ("domestic_service", "occupation", "INVENTED_occupation"),
        ("occupation", "occupation", "INVENTED_occupation"),
        ("industry", "industry", "INVENTED_industry"),
    ):
        row = INVENTED_fact(table, fact)
        assert row["status"] == "identified"
        assert row["items"] == source[:1]
        assert [
            (case["item"], case["row_id"], case["code"])
            for case in row["cases"]
        ] == [(*source, "1")]
    for row in table["rows"]:
        if row["status"] == "identified":
            assert row["items"] and row["cases"]
    assert INVENTED_fact(table, "amount")["status"] == "awaiting_ce2"
    assert "amount" in table["awaiting_part_b"]
    evidence.validate_fact_evidence(table, [INVENTED_REGISTRY])


class INVENTED_Text(str):
    def __ne__(self, other):
        return False

    __hash__ = str.__hash__


class INVENTED_LookalikeType(type):
    """A type that claims to equal str, as no identity does."""

    def __eq__(cls, other):
        return other is str

    __hash__ = type.__hash__


class INVENTED_LookalikeText(str, metaclass=INVENTED_LookalikeType):
    pass


@pytest.mark.parametrize("kind", [INVENTED_Text, INVENTED_LookalikeText])
def test_evidence_refuses_text_that_fakes_equality(kind):
    candidate = deepcopy(INVENTED_REGISTRY)
    value = candidate["rows"][0]["values"][0]
    value["meaning"] = kind(value["meaning"])
    for build in (
        evidence.build_fact_evidence,
        evidence.build_frame_capabilities,
        lambda registries: evidence.build_differential(registries, []),
    ):
        with pytest.raises(CrosswalkError, match="plain JSON"):
            build([candidate])


class INVENTED_Table(dict):
    """Look the same when compared or serialized, then return other rows."""

    def __getitem__(self, key):
        rows = super().__getitem__(key)
        if key != "rows":
            return rows
        return [dict(row, status="identified") for row in rows]


class INVENTED_LookalikeTable(
    INVENTED_Table, metaclass=INVENTED_LookalikeType
):
    """Also claim, through its type, to be text."""


@pytest.mark.parametrize("kind", [INVENTED_Table, INVENTED_LookalikeTable])
def test_validators_refuse_a_table_that_returns_other_rows(kind):
    registries = [INVENTED_REGISTRY]
    table = evidence.build_fact_evidence(registries)
    forged = kind(table)
    assert forged == table and json.dumps(forged) == json.dumps(table)
    assert INVENTED_fact(forged, "amount")["status"] == "identified"
    for use in (
        lambda: evidence.fact_evidence_for(forged, 1994, "amount", registries),
        lambda: evidence.validate_fact_evidence(forged, registries),
        lambda: evidence.validate_frame_capabilities(
            kind(evidence.build_frame_capabilities(registries)),
            registries,
        ),
        lambda: evidence.validate_differential(
            kind(evidence.build_differential(registries, [])),
            registries,
            [],
        ),
    ):
        with pytest.raises(CrosswalkError, match="plain JSON"):
            use()


def test_fact_lookup_reads_its_own_copy_of_the_table():
    """An edit to the caller's table after the check can't change a row."""
    registries = [INVENTED_REGISTRY]
    table = evidence.build_fact_evidence(registries)
    check = evidence.validate_fact_evidence

    def edit_after_the_check(checked, registries):
        check(checked, registries)
        for row in table["rows"]:
            row["status"] = "identified"

    with patch.object(
        evidence, "validate_fact_evidence", edit_after_the_check
    ):
        row = evidence.fact_evidence_for(table, 1994, "amount", registries)
    assert row["status"] == "awaiting_ce2"


def test_builders_read_their_own_copies_of_registries_and_sources():
    """An edit to a caller's object just after its check changes nothing."""
    check_registry = evidence.validate_registry
    builders = (
        evidence.build_fact_evidence,
        evidence.build_frame_capabilities,
        lambda registries: evidence.build_differential(
            registries, [deepcopy(INVENTED_SOURCE)]
        ),
    )
    for build in builders:
        expected = build([INVENTED_REGISTRY])
        caller = deepcopy(INVENTED_REGISTRY)

        def edit_registry(checked, caller=caller):
            check_registry(checked)
            caller["rows"][0].update(
                row_id="INVENTED_edited", label="INVENTED edited"
            )

        with patch.object(evidence, "validate_registry", edit_registry):
            assert build([caller]) == expected
    check_source = evidence._comparison_source
    expected = evidence.build_differential(
        [INVENTED_REGISTRY], [INVENTED_SOURCE]
    )
    caller = deepcopy(INVENTED_SOURCE)

    def edit_source(checked):
        check_source(checked)
        caller["rows"][0]["label"] = "INVENTED edited"

    with patch.object(evidence, "_comparison_source", edit_source):
        report = evidence.build_differential([INVENTED_REGISTRY], [caller])
    assert report == expected


class INVENTED_EqualText(str):
    """Compare equal to anything."""

    def __eq__(self, other):
        return True

    __hash__ = str.__hash__


def INVENTED_equal_text(table):
    table["schema_version"] = INVENTED_EqualText("INVENTED")


def INVENTED_float_wave(table):
    source = table["registry_sources"][0]
    source["wave"] = float(source["wave"])


def INVENTED_object_wave(table):
    table["registry_sources"][0]["wave"] = object()


def INVENTED_looped_wave(table):
    loop = []
    loop.append(loop)
    table["registry_sources"][0]["wave"] = loop


def INVENTED_deep_wave(table):
    deep = []
    for _ in range(200_000):
        deep = [deep]
    table["registry_sources"][0]["wave"] = deep


@pytest.mark.parametrize(
    ("swap", "message"),
    [
        (INVENTED_equal_text, "differ"),
        (INVENTED_float_wave, "plain JSON"),
        (INVENTED_object_wave, "plain JSON"),
        (INVENTED_looped_wave, "plain JSON"),
        (INVENTED_deep_wave, "plain JSON"),
    ],
)
def test_validators_compare_only_plain_copies(swap, message):
    """A value swapped in after the type check can't pass as equal."""
    registries = [INVENTED_REGISTRY]
    check = evidence._plain
    cases = (
        (
            evidence.validate_fact_evidence,
            evidence.build_fact_evidence(registries),
        ),
        (
            evidence.validate_frame_capabilities,
            evidence.build_frame_capabilities(registries),
        ),
        (
            lambda table, registries: evidence.validate_differential(
                table, registries, []
            ),
            evidence.build_differential(registries, []),
        ),
    )
    for validate, table in cases:

        def swap_after_the_check(value, *args, table=table):
            check(value, *args)
            if value is table:
                swap(table)

        with (
            patch.object(evidence, "_plain", swap_after_the_check),
            patch(
                "populace_dynamics.data.psid_job_crosswalk_registry._plain",
                swap_after_the_check,
            ),
        ):
            with pytest.raises(CrosswalkError, match=message):
                validate(table, registries)


def test_a_table_that_holds_itself_refuses():
    registries = [INVENTED_REGISTRY]
    table = evidence.build_fact_evidence(registries)
    table["rows"].append(table)
    for check in (
        lambda: evidence.validate_fact_evidence(table, registries),
        lambda: evidence.fact_evidence_for(table, 1994, "amount", registries),
    ):
        with pytest.raises(CrosswalkError, match="Circular or deep"):
            check()


def test_fact_lookup_needs_a_plain_fact_name():
    table = evidence.build_fact_evidence([INVENTED_REGISTRY])
    with pytest.raises(CrosswalkError, match="Unknown evidence"):
        evidence.fact_evidence_for(
            table, 1994, INVENTED_Text("amount"), [INVENTED_REGISTRY]
        )


@pytest.mark.parametrize("field", ["variable", "label", "role", "slot"])
def test_comparison_text_cannot_hide_a_difference(field):
    """A label that denies every inequality would hide its own drift."""
    source = deepcopy(INVENTED_SOURCE)
    source["rows"][0][field] = INVENTED_Text(source["rows"][0][field])
    with pytest.raises(CrosswalkError, match="plain JSON"):
        evidence.build_differential([INVENTED_REGISTRY], [source])


def test_candidate_category_does_not_establish_covered_railroad_employer():
    table = evidence.build_fact_evidence([INVENTED_REGISTRY])
    row = INVENTED_fact(table, "railroad_covered_employer")
    assert row["status"] == "awaiting_ce2"
    assert not row["cases"] and row["candidates"]


def _assert_unsupported(row, reason="exact source meaning"):
    with pytest.raises(CrosswalkError, match=reason):
        adjudicate_code(row, b"001")
    with pytest.raises(CrosswalkError, match=reason):
        evidence.build_fact_evidence([dict(INVENTED_REGISTRY, rows=[row])])


@pytest.mark.parametrize(
    "item,text,meaning,fact",
    [
        (
            "government_level",
            "Government",
            "government_unspecified",
            "federal_service",
        ),
        (
            "industry",
            "Transportation",
            "frame_category",
            "railroad_covered_employer",
        ),
    ],
)
@given(slot=st.sampled_from(["job_1", "job_2", "main", "last_job"]))
@example(slot="job_1")
@settings(deadline=None)
def test_broad_category_cannot_establish_service(
    item, text, meaning, fact, slot
):
    value = INVENTED_value(1, text, meaning, {fact: "establishes"})
    row = INVENTED_row(item, [value], slot=slot)
    _assert_unsupported(row)
    value["facts"][fact] = "candidate_only"
    assert adjudicate_code(row, b"001")["facts"] == {fact: "candidate_only"}
    table = evidence.build_fact_evidence([dict(INVENTED_REGISTRY, rows=[row])])
    result = INVENTED_fact(table, fact)
    assert not result["cases"] and result["candidates"]


def _check_direct_meaning(item, frame, text, supported, reversed_meaning):
    value = INVENTED_value(1, text, reversed_meaning)
    row = INVENTED_row(item, [value])
    row.update(question="Q1", frame_text=frame)
    _assert_unsupported(row)
    value["meaning"] = supported
    assert adjudicate_code(row, b"001")["meaning"] == supported
    table = evidence.build_fact_evidence([dict(INVENTED_REGISTRY, rows=[row])])
    assert INVENTED_fact(table, item)["cases"][0]["meaning"] == supported


INVENTED_EMPLOYMENT_ANSWERS = (
    ("Someone else only", "employee"),
    ("Self-employed only", "self"),
    ("Both someone else and self", "both"),
)


@given(answers=st.permutations(INVENTED_EMPLOYMENT_ANSWERS))
@example(answers=INVENTED_EMPLOYMENT_ANSWERS)
@settings(deadline=None)
def test_employment_meaning_must_match_answer(answers):
    (text, supported), (_, wrong), _ = answers
    _check_direct_meaning(
        "employee_self_or_mixed",
        "Q1. Do you work for someone else, yourself, or what?",
        text,
        supported,
        wrong,
    )


@given(incorporated=st.booleans(), bare=st.booleans())
@example(incorporated=False, bare=False)
@example(incorporated=True, bare=True)
@example(incorporated=False, bare=True)
@settings(deadline=None)
def test_incorporation_meaning_must_match_answer(incorporated, bare):
    if bare:
        frame = "Q1. Is your business incorporated?"
        text = "Yes" if incorporated else "No"
    else:
        frame = "Q1. Is that an unincorporated business or a corporation?"
        text = "Corporation" if incorporated else "Not incorporated"
    _check_direct_meaning(
        "incorporation",
        frame,
        text,
        "incorporated" if incorporated else "not_incorporated",
        "not_incorporated" if incorporated else "incorporated",
    )


@pytest.mark.parametrize(
    "item,question,text",
    [
        ("incorporation", "Is your business incorporated?", "No"),
        ("incorporation", "Is your business incorporated?", "Yes"),
        ("incorporation", "Is your business incorporated?", "Both"),
        ("incorporation", INVENTED_QUESTIONS["incorporation"][4:], "Other"),
        (
            "incorporation",
            INVENTED_QUESTIONS["incorporation"][4:],
            "Corporation",
        ),
        (
            "employee_self_or_mixed",
            "Do you work for someone else, yourself, or what?",
            "Self-employed only",
        ),
        (
            "employee_self_or_mixed",
            "Do you work for someone else, yourself, or what?",
            "Both",
        ),
    ],
)
def test_both_needs_the_answer_both_to_a_choice_question(item, question, text):
    row = INVENTED_row(item, [INVENTED_value(1, text, "both")])
    row["frame_text"] = "Q1. " + question
    _assert_unsupported(row)


@given(postal=st.from_regex("[A-Z]{2}", fullmatch=True))
@example(postal="NY")
@example(postal="CA")
@example(postal="ZZ")
@settings(deadline=None, max_examples=20)
def test_state_name_alone_cannot_supply_postal_mapping(postal):
    value = INVENTED_value(1, "New York", "state")
    value["alternatives"] = [postal]
    row = INVENTED_row("state_of_residence", [value], slot=None)
    row["role"] = "family"
    _assert_unsupported(row, "postal")
    value.update(meaning="frame_category", alternatives=[])
    assert adjudicate_code(row, b"001")["meaning"] == "frame_category"
    table = evidence.build_fact_evidence([dict(INVENTED_REGISTRY, rows=[row])])
    state = INVENTED_fact(table, "state_of_residence")
    assert not state["cases"] and state["candidates"]


def test_unmapped_state_range_and_unspecified_government_do_not_identify():
    candidate = deepcopy(INVENTED_REGISTRY)
    candidate["rows"][0]["values"] = [
        INVENTED_value(1, "Government", "government_unspecified")
    ]
    candidate["rows"].append(
        INVENTED_row(
            "state_of_residence",
            [
                INVENTED_value(
                    "1:51", "Actual state (PSID State code)", "frame_category"
                )
            ],
        )
    )
    table = evidence.build_fact_evidence([candidate])
    for fact in ("government_level", "state_of_residence"):
        row = INVENTED_fact(table, fact)
        assert row["status"] == "awaiting_ce2" and row["candidates"]


def test_unresolved_source_slot_remains_explicit_in_conditional_case():
    candidate = deepcopy(INVENTED_REGISTRY)
    candidate["rows"][0][
        "slot"
    ] = "universe_e_unresolved_extra_job_slot_INVENTED"
    table = evidence.build_fact_evidence([candidate])
    assert (
        INVENTED_fact(table, "federal_service")["cases"][0]["job_attachment"]
        == "unresolved_source_slot"
    )


@given(role=st.sampled_from(["head", "spouse"]))
@example(role="head")
@settings(deadline=None)
def test_sought_occupation_does_not_establish_service_performed(role):
    candidate = deepcopy(INVENTED_REGISTRY)
    occupation = candidate["rows"][1]
    occupation["frame_text"] = "Q1. What kind of job are you looking for?"
    with pytest.raises(CrosswalkError, match="disagree on the job sought"):
        evidence.build_fact_evidence([candidate])
    occupation.update(role=role, slot=role + "_job_sought")
    assert adjudicate_code(occupation, b"001")["facts"] == {
        "domestic_service": "candidate_only"
    }
    assert (
        occupation["values"][0]["facts"]["domestic_service"] == "establishes"
    )
    table = evidence.build_fact_evidence([candidate])
    row = INVENTED_fact(table, "domestic_service")
    assert row["status"] == "awaiting_ce2" and row["candidates"]
    (sought,) = INVENTED_fact(table, "occupation")["cases"]
    assert sought["job_attachment"] == "prospective_job_sought"


@pytest.mark.parametrize(
    "slot,question",
    [
        ("first_full_time_job", "What is your main occupation?"),
        ("first_job_in_us", "What was your occupation?"),
        ("last_job_before_us", "What was your occupation?"),
    ],
)
def test_a_first_job_or_one_before_arrival_never_establishes_service(
    slot, question
):
    """These questions don't date the work to the income year."""
    candidate = deepcopy(INVENTED_REGISTRY)
    occupation = candidate["rows"][1]
    occupation["frame_text"] = "Q1. " + question
    table = evidence.build_fact_evidence([candidate])
    assert INVENTED_fact(table, "domestic_service")["status"] == "identified"
    occupation["slot"] = slot
    table = evidence.build_fact_evidence([candidate])
    service = INVENTED_fact(table, "domestic_service")
    assert service["status"] == "awaiting_ce2" and not service["cases"]
    (candidate_case,) = service["candidates"]
    (category,) = INVENTED_fact(table, "occupation")["cases"]
    assert candidate_case["job_attachment"] == "historical_job"
    assert category["job_attachment"] == "historical_job"


@pytest.mark.parametrize(
    "item,text,meaning,alternatives",
    [
        (
            "employee_self_or_mixed",
            "Both someone else and self",
            "both",
            ["one_job_as_employee_and_self", "two_separate_jobs"],
        ),
        ("government_level", "Federal government", "federal", ["INVENTED"]),
        ("occupation", "INVENTED category", "frame_category", ["INVENTED"]),
    ],
)
def test_a_meaning_with_named_alternatives_stays_a_candidate(
    item, text, meaning, alternatives
):
    value = INVENTED_value(1, text, meaning)
    row = INVENTED_row(item, [value])
    if item == "employee_self_or_mixed":
        row["frame_text"] = (
            "Q1. Do you work for someone else, yourself, or what?"
        )
    for named, status in ((alternatives, "awaiting_ce2"), ([], "identified")):
        value["alternatives"] = named
        assert adjudicate_code(row, b"001")["alternatives"] == named
        table = evidence.build_fact_evidence(
            [dict(INVENTED_REGISTRY, rows=[row])]
        )
        fact = INVENTED_fact(table, item)
        assert fact["status"] == status
        listed = fact["candidates"] if named else fact["cases"]
        assert [(case["code"], case["meaning"]) for case in listed] == [
            ("1", meaning)
        ]


def test_a_states_postal_code_is_no_open_alternative():
    value = INVENTED_value(1, "INVENTED state", "state")
    value["alternatives"] = ["NY"]
    row = INVENTED_row("state_of_residence", [value], slot=None)
    row["role"] = "family"
    known = {("INVENTED frame", "1", "INVENTED state"): "NY"}
    with patch(
        "populace_dynamics.data.psid_job_crosswalk_registry._POSTAL_BY_SOURCE",
        known,
    ):
        table = evidence.build_fact_evidence(
            [dict(INVENTED_REGISTRY, rows=[row])]
        )
    state = INVENTED_fact(table, "state_of_residence")
    assert state["status"] == "identified" and len(state["cases"]) == 1


@pytest.mark.parametrize(
    "question",
    [
        "What is your main occupation, or the one you want?",
        "If you could choose, what do you do when you work?",
        "What is your main occupation? What kind of work did you do for fun?",
    ],
)
def test_service_needs_every_question_to_be_a_whole_work_question(question):
    candidate = deepcopy(INVENTED_REGISTRY)
    occupation = candidate["rows"][1]
    service = {"domestic_service": "establishes"}
    assert adjudicate_code(occupation, b"001")["facts"] == service
    occupation["frame_text"] = "Q1. " + question
    service = {"domestic_service": "candidate_only"}
    assert adjudicate_code(occupation, b"001")["facts"] == service
    table = evidence.build_fact_evidence([candidate])
    result = INVENTED_fact(table, "domestic_service")
    assert result["status"] == "awaiting_ce2" and result["candidates"]


def test_merged_question_gives_every_code_an_unresolved_attachment():
    """One 1969 field covers a main job, a job sought and a last job."""
    candidate = deepcopy(INVENTED_REGISTRY)
    occupation = candidate["rows"][1]
    claim = occupation["values"][0]
    occupation.update(
        slot="unresolved_main_sought_or_last_job",
        frame_text=(
            "D2. What is your main occupation?\n"
            "E1. What kind of job are you looking for?\n"
            "F2. What kind of work did you do when you worked?"
        ),
        values=[dict(claim, code=str(code)) for code in range(1, 9)],
    )
    table = evidence.build_fact_evidence([candidate])
    cases = INVENTED_fact(table, "occupation")["cases"]
    assert [case["code"] for case in cases] == [str(n) for n in range(1, 9)]
    assert {c["job_attachment"] for c in cases} == {"unresolved_source_slot"}
    service = INVENTED_fact(table, "domestic_service")
    assert not service["cases"] and len(service["candidates"]) == 8


@pytest.mark.parametrize(
    "text", ["Not federal government", "No federal service"]
)
def test_negated_government_text_cannot_establish_federal_fact(text):
    candidate = deepcopy(INVENTED_REGISTRY)
    candidate["rows"][0]["values"][0]["source_text"] = text
    with pytest.raises(CrosswalkError):
        evidence.build_fact_evidence([candidate])


def test_fact_claim_on_unsupported_item_refuses():
    value = INVENTED_value(
        1,
        "Other",
        "other",
        {"domestic_service": "establishes"},
    )
    _assert_unsupported(
        INVENTED_row("government_level", [value]),
        "Establishing fact uses an unsupported item",
    )


@given(
    prefix=st.sampled_from(["Service workers, except", "Not", "Other than"])
)
@example(prefix="Service workers, except")
@settings(deadline=None)
def test_domestic_service_requires_exact_source_phrase(prefix):
    value = INVENTED_value(
        1,
        prefix + " private household",
        "frame_category",
        {"domestic_service": "establishes"},
    )
    _assert_unsupported(
        INVENTED_row("occupation", [value]),
        "Establishing fact lacks exact source meaning",
    )


@pytest.mark.parametrize(
    "mutation", ["status", "code", "item", "frequency", "omitted"]
)
def test_fabricated_or_omitted_fact_evidence_refuses(mutation):
    table = evidence.build_fact_evidence([INVENTED_REGISTRY])
    if mutation == "omitted":
        table["rows"].pop()
    elif mutation == "status":
        INVENTED_fact(table, "amount")["status"] = "identified"
    elif mutation == "code":
        INVENTED_fact(table, "federal_service")["cases"][0]["code"] = "99"
    elif mutation == "item":
        INVENTED_fact(table, "federal_service")["cases"][0][
            "item"
        ] = "incorporation"
    else:
        table["percent"] = 1
    with pytest.raises(CrosswalkError):
        evidence.validate_fact_evidence(table, [INVENTED_REGISTRY])


@pytest.mark.parametrize(
    "wave,fact",
    [
        (1995, "amount"),
        (True, "amount"),
        (1994, "INVENTED_UNKNOWN"),
        (1994, []),
        (1994, {}),
    ],
)
def test_unknown_wave_or_fact_refuses(wave, fact):
    table = evidence.build_fact_evidence([INVENTED_REGISTRY])
    with pytest.raises(CrosswalkError):
        evidence.fact_evidence_for(table, wave, fact, [INVENTED_REGISTRY])


def test_fact_lookup_is_detached_from_validated_table():
    table = evidence.build_fact_evidence([INVENTED_REGISTRY])
    row = evidence.fact_evidence_for(
        table, 1994, "federal_service", [INVENTED_REGISTRY]
    )
    row["cases"].clear()
    assert INVENTED_fact(table, "federal_service")["cases"]


@given(st.permutations((0, 1, 2)), st.booleans())
@settings(deadline=None)
def test_fact_evidence_is_independent_of_source_row_and_code_order(
    order, reverse
):
    candidate = deepcopy(INVENTED_REGISTRY)
    candidate["rows"] = [candidate["rows"][index] for index in order]
    if reverse:
        for row in candidate["rows"]:
            row["values"].reverse()
    assert evidence.build_fact_evidence(
        [candidate]
    ) == evidence.build_fact_evidence([INVENTED_REGISTRY])


def test_differential_preserves_each_exact_difference_and_source_pin():
    source = deepcopy(INVENTED_SOURCE)
    source["rows"][0].update(
        variable="INVENTED_CHANGED", label="INVENTED drift", start=3, end=5
    )
    report = evidence.build_differential([INVENTED_REGISTRY], [source])
    registry_path = "data/external/psid_job_crosswalk_v1/wave1994.json"
    paths = registry_path, "INVENTED_modern.json"
    assert sorted(
        (
            row["field"],
            row["registry_value"],
            row["comparison_value"],
            row["registry_path"],
            row["comparison_path"],
        )
        for row in report["differences"]
    ) == [
        ("end", 4, 5, *paths),
        ("label", "INVENTED government_level", "INVENTED drift", *paths),
        ("start", 2, 3, *paths),
        ("variable", "INVENTED_GOVERNMENT_LEVEL", "INVENTED_CHANGED", *paths),
    ]
    assert {row["registry_row_id"] for row in report["differences"]} == {
        "INVENTED_government_level"
    }
    assert report["comparison_sources"][0]["sha256"] == source["sha256"]
    assert source["rows"][0]["label"] == "INVENTED drift"
    evidence.validate_differential(report, [INVENTED_REGISTRY], [source])
    invented = dict(
        report["differences"][0],
        field="role",
        registry_value="head",
        comparison_value="spouse",
    )
    report["differences"].append(invented)
    with pytest.raises(CrosswalkError, match="Differential differs"):
        evidence.validate_differential(report, [INVENTED_REGISTRY], [source])
    report["differences"].remove(invented)
    report["differences"].pop()
    with pytest.raises(CrosswalkError):
        evidence.validate_differential(report, [INVENTED_REGISTRY], [source])


def test_modern_named_field_absence_is_an_explicit_difference():
    source = deepcopy(INVENTED_SOURCE)
    source["rows"][0].update(variable="INVENTED_MISSING", slot="job_4")
    report = evidence.build_differential([INVENTED_REGISTRY], [source])
    assert [row["field"] for row in report["differences"]] == ["presence"]


@given(
    st.lists(st.text(max_size=10), max_size=3)
    | st.dictionaries(st.text(max_size=10), st.integers(), max_size=3)
)
@example([])
@example({})
@settings(deadline=None, max_examples=20)
def test_modern_item_container_refuses(item):
    source = deepcopy(INVENTED_SOURCE)
    source["rows"][0]["item"] = item
    with pytest.raises(
        CrosswalkError, match="Invalid modern comparison context"
    ):
        evidence.build_differential([INVENTED_REGISTRY], [source])


@given(st.sampled_from(("count", "percent", "code_map")))
@settings(deadline=None)
def test_comparison_projection_has_closed_frequency_free_schema(field):
    source = deepcopy(INVENTED_SOURCE)
    source["rows"][0][field] = "INVENTED forbidden extra"
    with pytest.raises(CrosswalkError):
        evidence.build_differential([INVENTED_REGISTRY], [source])


@given(
    slot=st.one_of(st.none(), st.sampled_from(["job_1", "job_2"])),
    reverse=st.booleans(),
)
@example(slot="job_1", reverse=False)
@settings(deadline=None)
def test_modern_variables_cannot_repeat_a_context(slot, reverse):
    source = deepcopy(INVENTED_SOURCE)
    first = dict(INVENTED_MODERN_ROW, variable="INVENTED_A", slot=slot)
    source["rows"] = [first, dict(first, variable="INVENTED_B")]
    if reverse:
        source["rows"].reverse()
    with pytest.raises(
        CrosswalkError, match="Duplicate modern comparison context"
    ):
        evidence.build_differential([INVENTED_REGISTRY], [source])


@given(reverse=st.booleans(), role=st.sampled_from(["head", "spouse"]))
@example(reverse=False, role="head")
@settings(deadline=None)
def test_variable_and_context_cannot_claim_the_same_registry_row(
    reverse, role
):
    source = deepcopy(INVENTED_SOURCE)
    # One row joins on the variable despite its different slot. The other
    # joins on the original context despite its different variable.
    first = dict(INVENTED_MODERN_ROW, slot="job_2", role=role)
    other = dict(INVENTED_MODERN_ROW, variable="INVENTED_RENAMED")
    source["rows"] = [first, other] if not reverse else [other, first]
    with pytest.raises(CrosswalkError, match="Duplicate comparison claim"):
        evidence.build_differential([INVENTED_REGISTRY], [source])

    second = dict(source, path="INVENTED_second.json", rows=[other])
    source["rows"] = [first]
    report = evidence.build_differential([INVENTED_REGISTRY], [source, second])
    assert len(report["overlaps"]) == 2


@pytest.mark.parametrize(
    "path",
    [
        "INVENTED_modern.json",
        "./INVENTED_modern.json",
        ".//INVENTED_modern.json",
    ],
)
def test_one_comparison_file_counts_once_under_any_spelling(path):
    again = dict(deepcopy(INVENTED_SOURCE), path=path)
    with pytest.raises(CrosswalkError, match="Duplicate comparison source"):
        evidence.build_differential(
            [INVENTED_REGISTRY], [INVENTED_SOURCE, again]
        )


@given(st.permutations((0, 1, 2, 3)))
@example([3, 2, 1, 0])
@settings(deadline=None)
def test_differential_is_independent_of_comparison_row_order(order):
    source = deepcopy(INVENTED_SOURCE)
    source["rows"].append(
        dict(
            INVENTED_MODERN_ROW,
            variable="INVENTED_OTHER",
            item="occupation",
            label="INVENTED occupation",
        )
    )
    for slot in ("job_3", "job_4"):
        source["rows"].append(
            dict(
                INVENTED_MODERN_ROW,
                variable="INVENTED_MISSING_" + slot,
                slot=slot,
            )
        )
    reordered = deepcopy(source)
    reordered["rows"] = [source["rows"][index] for index in order]
    report = evidence.build_differential([INVENTED_REGISTRY], [source])
    missing = [d for d in report["differences"] if d["field"] == "presence"]
    assert len(missing) == 2
    assert report == evidence.build_differential(
        [INVENTED_REGISTRY], [reordered]
    )
    evidence.validate_differential(report, [INVENTED_REGISTRY], [reordered])


def test_loader_projects_no_legacy_code_map_and_pins_original_bytes():
    modern = {
        "rows": [
            {
                "interview_wave": 1994,
                "reader_field_id": "government_employer_raw",
                "raw_field_id": "INVENTED_GOVERNMENT_LEVEL",
                "exact_short_label": "INVENTED government_level",
                "layout_start_1indexed": 2,
                "layout_end_1indexed": 4,
                "reader_role": "head",
                "reader_job_slot": "job_1",
            }
        ]
    }
    earlier = {
        "field_evidence_columns": [
            "interview_wave",
            "raw_field_id",
            "exact_codebook_short_label",
            "layout_start",
            "layout_end",
            "code_map",
        ],
        "field_evidence": [
            [
                1994,
                "INVENTED_GOVERNMENT_LEVEL",
                "INVENTED government_level",
                2,
                4,
                {"INVENTED_DO_NOT_COPY": "INVENTED source-only content"},
            ]
        ],
    }
    modern_raw = json.dumps(modern).encode()
    earlier_raw = json.dumps(earlier).encode()
    with patch.object(
        Path,
        "read_bytes",
        lambda path: (
            modern_raw
            if path.name == Path(evidence.MODERN_PATH).name
            else earlier_raw
        ),
    ):
        sources = evidence.load_comparison_sources(Path("INVENTED_ROOT"))
    assert sources[0]["sha256"] == hashlib.sha256(modern_raw).hexdigest()
    assert "INVENTED_DO_NOT_COPY" not in json.dumps(sources)
    report = evidence.build_differential([INVENTED_REGISTRY], sources)
    assert report["overlaps"] and not report["differences"]


def test_every_printed_frame_names_all_eight_special_facts():
    table = evidence.build_frame_capabilities([INVENTED_REGISTRY])
    assert {frame["item"] for frame in table["frames"]} == {
        "industry",
        "occupation",
    }
    for frame in table["frames"]:
        assert tuple(fact["fact"] for fact in frame["facts"]) == evidence.FACTS
        assert frame["row_ids"]
    evidence.validate_frame_capabilities(table, [INVENTED_REGISTRY])


@given(st.sampled_from(evidence.FACTS))
@settings(deadline=None)
def test_unsupported_frame_identification_refuses(fact):
    table = evidence.build_frame_capabilities([INVENTED_REGISTRY])
    frame = next(
        frame for frame in table["frames"] if frame["item"] == "industry"
    )
    row = next(row for row in frame["facts"] if row["fact"] == fact)
    assert row["status"] == "awaiting_ce2"
    row["status"] = "identified"
    with pytest.raises(CrosswalkError):
        evidence.validate_frame_capabilities(table, [INVENTED_REGISTRY])


@pytest.mark.parametrize(
    "text", ["Private non-government", "Private nongovernment"]
)
def test_reviewed_private_government_text_retains_non_government_evidence(
    text,
):
    candidate = deepcopy(INVENTED_REGISTRY)
    candidate["rows"][0]["values"] = [INVENTED_value(1, text, "private")]
    table = evidence.build_fact_evidence([candidate])
    assert INVENTED_fact(table, "government_level")["status"] == "identified"


def test_reviewed_group_heading_can_identify_domestic_service():
    candidate = deepcopy(INVENTED_REGISTRY)
    candidate["rows"][1]["values"][0][
        "source_text"
    ] = "SERVICE WORKERS: Private household workers (980-984)"
    table = evidence.build_fact_evidence([candidate])
    assert INVENTED_fact(table, "domestic_service")["status"] == "identified"


def test_frozen_fact_vocabulary_equals_named_authority_ast_fragment():
    authority = (
        Path(__file__).resolve().parents[2]
        / "src/populace_dynamics/data/historical_coverage_rule_validation.py"
    )
    fragment = "\n".join(authority.read_text().splitlines()[65:102])
    parsed = ast.parse(fragment)
    assignment = next(
        node
        for node in parsed.body
        if isinstance(node, ast.Assign)
        and any(
            isinstance(target, ast.Name) and target.id == "FIELD_PURPOSES"
            for target in node.targets
        )
    )
    assert ast.literal_eval(assignment.value) == evidence.FIELD_PURPOSES


@pytest.mark.parametrize(
    "text",
    [
        "LABORERS: Farm laborers and foremen",
        "LABORERS: Farm laborers and foremen (821-824)",
    ],
)
def test_reviewed_group_heading_can_identify_agricultural_service(text):
    candidate = deepcopy(INVENTED_REGISTRY)
    value = candidate["rows"][1]["values"][0]
    value["source_text"] = text
    value["facts"] = {"agricultural_service": "establishes"}
    table = evidence.build_fact_evidence([candidate])
    assert (
        INVENTED_fact(table, "agricultural_service")["status"] == "identified"
    )


def test_both_family_interests_do_not_identify_one_jobs_incorporation():
    INVENTED_both = deepcopy(INVENTED_REGISTRY)
    INVENTED_both["rows"] = [
        INVENTED_row("incorporation", [INVENTED_value(3, "Both", "both")])
    ]
    table = evidence.build_fact_evidence([INVENTED_both])
    fact = INVENTED_fact(table, "incorporation")
    assert fact["status"] == "awaiting_ce2"
    assert fact["cases"] == []
    assert fact["candidates"][0]["meaning"] == "both"
