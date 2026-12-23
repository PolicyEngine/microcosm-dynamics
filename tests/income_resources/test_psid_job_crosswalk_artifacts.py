"""Committed data/external metadata checks; no survey records or statistics.

The dictionary inventory is read as JSON, never rebuilt from staged files.
Only metadata coordinates and source pins enter these checks. Record tests
live in the separate invented-data and setup-only modules.
"""

import hashlib
import json
import re
from collections import Counter
from copy import deepcopy
from functools import cache
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from populace_dynamics.data import psid_job_crosswalk_evidence as evidence
from populace_dynamics.data import psid_job_crosswalk_registry as registry
from populace_dynamics.data.psid_covered_earnings_registry import (
    STAGED_INTERVIEW_WAVES,
)
from populace_dynamics.data.psid_job_crosswalk_registry import (
    CrosswalkError,
    adjudicate_code,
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
    assert {registry._job_attachment(row) for row in rows} == {
        "unresolved_source_slot"
    }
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
    committed = wave_registry(wave)
    for name, role in (
        ("setup", "spss_setup"),
        ("codebook", "family_codebook"),
    ):
        source = authorities[wave, role]
        assert committed[name] == {
            "relative_path": source["path"],
            "sha256": source["sha256"],
        }
    for row in [committed["interview"], *committed["rows"]]:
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


@cache
def committed_wave(wave):
    """Load a wave once; callers copy it before they edit it."""
    return wave_registry(wave)


@cache
def committed_facts():
    """Load the fact table once; no caller edits it."""
    table = json.loads((ARTIFACTS / "fact_evidence.json").read_bytes())
    return {(row["wave"], row["fact"]): row for row in table["rows"]}


def every_row(waves=STAGED_INTERVIEW_WAVES):
    return [(w, row) for w in waves for row in committed_wave(w)["rows"]]


def field_rows(wave, variable, item=None):
    """Find a field's rows: one for each item, and for each worker."""
    return [
        row
        for row in committed_wave(wave)["rows"]
        if row["variable"] == variable and item in (None, row["item"])
    ]


def reading(row, code):
    """Adjudicate a code padded to its field's width."""
    width = row["end"] - row["start"] + 1
    return adjudicate_code(row, str(code).encode("ascii").rjust(width))


def answer_text(value):
    return " ".join(value["source_text"].split()).casefold()


def identifiers(row):
    return row["question"].split("; ") if row["question"] else []


# Fields whose labels don't show that they describe a worker's or a
# family's job, or which job. We read each context from the printed
# question and its inapplicable text.
ADDED_FIELDS = {
    "government_level": {
        ("head", "universe_e_previous_job"): (
            "1984:V10541 1986:V13082 1987:V14180"
        ),
        ("head", "universe_u_last_job"): ("1984:V10608"),
        ("spouse", "universe_e_previous_job"): (
            "1984:V10755 1986:V13259 1987:V14353"
        ),
        ("spouse", "universe_u_last_job"): ("1984:V10808"),
        ("head", "universe_e_last_job"): ("1985:V11682"),
        ("head", "universe_u_previous_job"): (
            "1985:V11779 1986:V13175 1987:V14271"
        ),
        ("spouse", "universe_e_last_job"): ("1985:V12045"),
        ("spouse", "universe_u_previous_job"): (
            "1985:V12142 1986:V13343 1987:V14435"
        ),
        ("head", "universe_e_extra_job_2"): (
            "1988:V15285 1989:V16786 1990:V18224 1991:V19524 1992:V20824"
        ),
        ("head", "universe_u_other_employer"): (
            "1988:V15376 1989:V16891 1990:V18315 1991:V19615 1992:V20915"
        ),
        ("head", "universe_u_extra_job_2"): (
            "1988:V15432 1989:V16947 1990:V18371 1991:V19671 1992:V20971"
        ),
        ("spouse", "universe_e_extra_job_2"): (
            "1988:V15587 1989:V17105 1990:V18526 1991:V19826 1992:V21126"
        ),
        ("spouse", "universe_u_other_employer"): (
            "1988:V15678 1989:V17210 1990:V18617 1991:V19917 1992:V21217"
        ),
        ("spouse", "universe_u_extra_job_2"): (
            "1988:V15734 1989:V17266 1990:V18673 1991:V19973 1992:V21273"
        ),
        ("head", "universe_e_other_employer"): ("1990:V18168"),
        ("spouse", "universe_e_other_employer"): ("1990:V18470 1991:V19770"),
        ("head", "head_not_employed_other_employer"): (
            "1994:ER2392 1995:ER5391 1996:ER7487 1997:ER10402 1999:ER13547 "
            "2001:ER17587"
        ),
        ("spouse", "spouse_not_employed_other_employer"): (
            "1994:ER2886 1995:ER5885 1996:ER7981 1997:ER10884 1999:ER14059 "
            "2001:ER18158"
        ),
    },
    "industry": {
        ("family", "family_businesses"): (
            "1984:V10873 1985:V11889 1986:V13400 1987:V14497 1988:V15765 "
            "1989:V17300 1990:V18704 1991:V20004 1992:V21304 1993:V23164"
        ),
        ("spouse", "first_full_time_job"): (
            "1997:ER12160 1999:ER15889 2001:ER19950 2003:ER23387 "
            "2005:ER27351 2007:ER40526 2009:ER46503 2011:ER51864 "
            "2013:ER57604 2015:ER64735 2017:ER70808 2019:ER76819 "
            "2021:ER81065 2023:ER85042"
        ),
        ("head", "first_full_time_job"): (
            "1997:ER12169 1999:ER15982 2001:ER20043 2003:ER23479 "
            "2005:ER27447 2007:ER40619 2009:ER46597 2011:ER51958 "
            "2013:ER57714 2015:ER64874 2017:ER70946 2019:ER76964 "
            "2021:ER81192 2023:ER85169"
        ),
        ("head", "last_job_before_us"): ("1999:ER15987"),
        ("head", "first_job_in_us"): ("1999:ER16003"),
        ("spouse", "last_job_before_us"): ("1999:ER16074"),
        ("spouse", "first_job_in_us"): ("1999:ER16090"),
    },
    "occupation": {
        ("head", "job_sought_retired_or_other_nonworker_original_coding"): (
            "1970:V1356"
        ),
        ("head", "first_job_history_original_coding"): (
            "1970:V1459 1971:V2171 1972:V2797"
        ),
        ("head", "job_sought_original_coding"): ("1974:V3563"),
        ("head", "universe_source_questionnaire_first_job_as_labeled"): (
            "1976:V4664"
        ),
        ("head", "universe_source_questionnaire_farmer_checkpoint"): (
            "1979:V6678 1980:V7275 1981:V7967 1982:V8606 1983:V9286 "
            "1984:V10870 1985:V11886 1986:V13397 1987:V14494 1988:V15762 "
            "1989:V17297 1990:V18701 1991:V20001 1992:V21301 1993:V23160"
        ),
        ("head", "farmer_checkpoint"): (
            "1994:ER3092 1995:ER6092 1996:ER8189 1997:ER11084 1999:ER14345 "
            "2001:ER18484 2003:ER21852 2005:ER25833 2007:ER36851 "
            "2009:ER42842 2011:ER48164 2013:ER53858 2015:ER60917 "
            "2017:ER66969 2019:ER72992 2021:ER79069 2023:ER83044"
        ),
        ("head", "first_full_time_job"): (
            "1994:ER4088 1995:ER6928 1996:ER9179 1997:ER12168 1999:ER15981 "
            "2001:ER20042 2003:ER23478 2005:ER27446 2007:ER40618 "
            "2009:ER46596 2011:ER51957 2013:ER57713 2015:ER64873 "
            "2017:ER70945 2019:ER76963 2021:ER81191 2023:ER85168"
        ),
        ("spouse", "first_full_time_job"): (
            "1997:ER12159 1999:ER15888 2001:ER19949 2003:ER23386 "
            "2005:ER27350 2007:ER40525 2009:ER46502 2011:ER51863 "
            "2013:ER57603 2015:ER64734 2017:ER70807 2019:ER76818 "
            "2021:ER81064 2023:ER85041"
        ),
        ("head", "last_job_before_us"): ("1999:ER15986"),
        ("head", "first_job_in_us"): ("1999:ER16002"),
        ("spouse", "last_job_before_us"): ("1999:ER16073"),
        ("spouse", "first_job_in_us"): ("1999:ER16089"),
        ("spouse", "farmer_checkpoint"): (
            "2015:ER60917 2017:ER66969 2019:ER72992 2021:ER79069 "
            "2023:ER83044"
        ),
    },
    "employee_self_or_mixed": {
        ("head", "universe_e_previous_job"): (
            "1984:V10532 1986:V13076 1987:V14174"
        ),
        ("head", "universe_e_previous_job_question_c80"): ("1984:V10536"),
        ("spouse", "universe_e_previous_job"): (
            "1984:V10746 1986:V13253 1987:V14347"
        ),
        ("spouse", "universe_e_previous_job_question_f77"): ("1984:V10750"),
        ("head", "universe_e_last_job"): ("1985:V11676"),
        ("head", "universe_e_last_job_question_b43"): ("1985:V11678"),
        ("head", "universe_u_previous_job"): (
            "1985:V11774 1986:V13170 1987:V14266"
        ),
        ("head", "universe_u_previous_job_question_c35"): (
            "1985:V11776 1986:V13172"
        ),
        ("spouse", "universe_e_last_job"): ("1985:V12039"),
        ("spouse", "universe_e_last_job_question_j43"): ("1985:V12041"),
        ("spouse", "universe_u_previous_job"): (
            "1985:V12137 1986:V13338 1987:V14430"
        ),
        ("spouse", "universe_u_previous_job_question_k35"): ("1985:V12139"),
        ("head", "universe_e_previous_job_question_b34"): ("1986:V13078"),
        ("spouse", "universe_e_previous_job_question_d32"): ("1986:V13255"),
        ("spouse", "universe_u_previous_job_question_e33"): ("1986:V13340"),
        ("head", "universe_e_previous_job_question_b31"): ("1987:V14176"),
        ("head", "universe_u_previous_job_question_c32"): ("1987:V14268"),
        ("spouse", "universe_e_previous_job_question_d29"): ("1987:V14349"),
        ("spouse", "universe_u_previous_job_question_e30"): ("1987:V14432"),
        ("head", "universe_e_extra_job_2"): (
            "1988:V15285 1989:V16786 1990:V18224 1991:V19524 1992:V20824"
        ),
        ("head", "universe_u_extra_job_2"): (
            "1988:V15432 1989:V16947 1990:V18371 1991:V19671 1992:V20971"
        ),
        ("spouse", "universe_e_extra_job_2"): (
            "1988:V15587 1989:V17105 1990:V18526 1991:V19826 1992:V21126"
        ),
        ("spouse", "universe_u_extra_job_2"): (
            "1988:V15734 1989:V17266 1990:V18673 1991:V19973 1992:V21273"
        ),
        ("head", "head_employed_main_clarification_a"): (
            "1994:ER2075 1995:ER5074 1996:ER7170"
        ),
        ("head", "head_not_employed_main_clarification_a"): (
            "1994:ER2342 1995:ER5341 1996:ER7437"
        ),
        ("spouse", "spouse_employed_main_clarification_a"): (
            "1994:ER2569 1995:ER5568 1996:ER7664"
        ),
        ("spouse", "spouse_not_employed_main_clarification_a"): (
            "1994:ER2836 1995:ER5835 1996:ER7931"
        ),
        ("head", "last_job_before_us"): ("1997:ER11907 1999:ER15992"),
        ("spouse", "last_job_before_us"): ("1997:ER11989 1999:ER16079"),
    },
    "incorporation": {
        ("family", "family_businesses"): ("1968:V250"),
    },
    "state_of_residence": {
        ("head", "first_job_in_us"): ("1997:ER11917 1999:ER16004"),
        ("spouse", "first_job_in_us"): ("1997:ER11999 1999:ER16091"),
    },
}


def test_fields_with_opaque_labels_have_their_own_context():
    for item, contexts in ADDED_FIELDS.items():
        for (role, slot), fields in contexts.items():
            for field in fields.split():
                wave, variable = field.split(":")
                rows = field_rows(int(wave), variable, item)
                assert (role, slot) in {
                    (row["role"], row["slot"]) for row in rows
                }, (field, item)


def added(item, slot=None):
    """Yield the wave and row of each field listed for an item."""
    for (role, listed), fields in ADDED_FIELDS[item].items():
        if slot not in (None, listed):
            continue
        for field in fields.split():
            wave, variable = field.split(":")
            for row in field_rows(int(wave), variable, item):
                if row["role"] == role:
                    yield int(wave), row


def test_added_government_fields_read_their_level_and_self_employment():
    government = list(added("government_level"))
    assert len(government) == 61
    for _, row in government:
        assert [reading(row, code)["meaning"] for code in (1, 2, 3, 4)] == [
            "federal",
            "state",
            "local",
            "private",
        ]
        assert reading(row, 1)["facts"] == {"federal_service": "establishes"}
    # Code 5 of these fields also tells an employee from the self-employed.
    second_jobs = [
        (wave, row)
        for wave, row in added("employee_self_or_mixed")
        if row["slot"].endswith("extra_job_2")
    ]
    assert len(second_jobs) == 20
    for wave, row in second_jobs:
        assert [reading(row, code)["meaning"] for code in (1, 4, 5)] == [
            "employee",
            "employee",
            "self",
        ]
        (level,) = field_rows(wave, row["variable"], "government_level")
        assert reading(level, 5)["meaning"] == "other"


def test_a_label_that_contradicts_its_question_is_on_record():
    (row,) = field_rows(1990, "V18168")
    assert row["label"].endswith("W-E") and row["role"] == "head"
    assert "(HEAD)" in row["frame_text"]
    assert "label ends in W-E" in row["universe"]


def test_the_1968_family_business_question_identifies_incorporation():
    (row,) = field_rows(1968, "V250")
    fact = committed_facts()[1968, "incorporation"]
    assert fact["status"] == "identified"
    assert [(c["row_id"], c["code"]) for c in fact["cases"]] == [
        (row["row_id"], "1"),
        (row["row_id"], "2"),
    ]
    assert [(c["row_id"], c["code"]) for c in fact["candidates"]] == [
        (row["row_id"], "3")
    ]
    for code, disposition in ((4, "missing"), (5, "not_applicable")):
        assert reading(row, code)["disposition"] == disposition


def test_family_incorporation_reads_alike_in_1976_through_1978():
    rows = [
        row
        for wave, variable in (
            (1976, "V4613"),
            (1977, "V5542"),
            (1978, "V6077"),
        )
        for row in field_rows(wave, variable)
    ]
    assert len(rows) == 3
    for row in rows:
        assert (row["role"], row["slot"], row["item"]) == (
            "family",
            "family_businesses",
            "incorporation",
        )
        assert {code: reading(row, code)["meaning"] for code in range(4)} == {
            0: "not_applicable",
            1: "incorporated",
            2: "not_incorporated",
            3: "both",
        }


def test_one_slot_holds_family_incorporation_in_every_wave_through_1993():
    slots = {
        wave: [
            row["slot"]
            for row in committed_wave(wave)["rows"]
            if (row["role"], row["item"]) == ("family", "incorporation")
        ]
        for wave in range(1968, 1994)
    }
    assert slots == {wave: ["family_businesses"] for wave in slots}


def test_family_business_industry_is_a_candidate_only():
    rows = list(added("industry", "family_businesses"))
    assert [wave for wave, _ in rows] == list(range(1984, 1994))
    for wave, row in rows:
        assert reading(row, 11)["facts"] == {
            "agricultural_service": "candidate_only"
        }
        for fact in registry.FACTS:
            assert row["row_id"] not in {
                case["row_id"]
                for case in committed_facts()[wave, fact]["cases"]
            }


@pytest.mark.parametrize("variable", ["V197_A", "V243_A"])
def test_code_600_names_the_armed_forces_within_a_wider_printed_range(
    variable,
):
    (row,) = field_rows(1968, variable)
    for code in (401, 599):
        value = reading(row, code)
        assert value["source_text"] == "Craftsmen and Kindred Workers"
        assert value["facts"] == {}
    forces = reading(row, 600)
    assert forces["source_text"] == "Current members of the Armed Forces"
    assert forces["facts"] == {"federal_service": "candidate_only"}
    assert re.search(r"401\s*-\s*600", row["frame_text"])


def test_code_600_keeps_both_readings_in_every_later_wave():
    """These entries print 600 among craftsmen and don't name it, but the
    1968 codebook and the two-digit groups of 1985-87 name the armed forces.
    """
    named = {
        wave
        for wave, _, value in category_values()
        if "armed forces (600)" in answer_text(value)
    }
    assert named == {1985, 1986, 1987}
    found = Counter()
    for wave, row in every_row():
        codes = {value["code"] for value in row["values"]}
        assert "401:600" not in codes, row["row_id"]
        if wave == 1968 or "401:599" not in codes:
            continue
        craftsmen, both = reading(row, 599), reading(row, 600)
        assert craftsmen["meaning"] == "frame_category"
        assert craftsmen["facts"] == {}
        assert both["source_text"] == craftsmen["source_text"]
        assert both["meaning"] == "ambiguous"
        assert both["alternatives"] == [
            "craftsmen_in_the_printed_range",
            "armed_forces_where_psid_names_code_600",
        ]
        assert both["facts"] == {"federal_service": "candidate_only"}
        assert re.search(r"401\s*-\s*600", row["frame_text"])
        assert "gives 600 both readings" in row["frame_text"]
        found[wave] += 1
    assert set(found) == {w for w in STAGED_INTERVIEW_WAVES if 1968 < w < 2003}
    assert sum(found.values()) == 404
    for wave, count in found.items():
        listed = committed_facts()[wave, "federal_service"]["candidates"]
        assert sum(case["code"] == "600" for case in listed) == count


def test_the_1974_occupation_groups_cover_the_printed_range():
    (row,) = field_rows(1974, "V3585")
    bounds = sorted(
        registry.code_bounds(value["code"])
        for value in row["values"]
        if value["disposition"] == "substantive"
    )
    assert bounds[0][0] == 1 and bounds[-1][1] == 992
    assert all(
        left[1] + 1 == right[0]
        for left, right in zip(bounds, bounds[1:], strict=False)
    )
    assert re.search(r"1\s*-\s*992", row["frame_text"])
    for code in (980, 982, 984):
        assert reading(row, code)["facts"] == {
            "domestic_service": "establishes"
        }
    for code in (979, 985):
        value = reading(row, code)
        assert value["source_text"] == "Occupation code"
        assert value["facts"] == {}
    assert reading(row, 801)["facts"] == {
        "agricultural_service": "candidate_only"
    }


def test_no_service_rests_on_a_first_job_or_a_job_sought():
    attachments = set()
    for (_, fact), row in committed_facts().items():
        if fact in registry.FACTS:
            assert not {"historical_job", "prospective_job_sought"} & {
                case["job_attachment"] for case in row["cases"]
            }
            attachments |= {
                case["job_attachment"] for case in row["candidates"]
            }
    # Such jobs do carry service candidates, so the check above is not idle.
    assert {"historical_job", "prospective_job_sought"} <= attachments


# Every field about a first job or a job around arrival in the United States,
# and every one about a job sought. We read them from the setup labels and
# the codebook questions, not from the registry. In 1978 neither the label nor
# the question of V5930 says "first": the label is misprinted, and the question
# before it names the job.
HISTORICAL_FIELDS = {
    ("head", "occupation"): (
        "1970:V1459 1971:V2171 1972:V2797 1973:V3223 1974:V3645 1975:V4120 "
        "1976:V4664 1977:V5584 1978:V5930 1978:V5974 1978:V6133 1979:V6730 "
        "1980:V7363 1981:V8015 1982:V8639 1983:V9325 1984:V10972 "
        "1985:V11912 1986:V13539 1987:V14586 1988:V16060 1989:V17457 "
        "1990:V18788 1991:V20088 1992:V21394 1993:V23251 1994:ER4088 "
        "1995:ER6928 1996:ER9179 1997:ER12168 1999:ER15981 1999:ER15986 "
        "1999:ER16002 2001:ER20042 2003:ER23478 2005:ER27446 2007:ER40618 "
        "2009:ER46596 2011:ER51957 2013:ER57713 2015:ER64873 2017:ER70945 "
        "2019:ER76963 2021:ER81191 2023:ER85168"
    ),
    ("head", "industry"): (
        "1997:ER12169 1999:ER15982 1999:ER15987 1999:ER16003 2001:ER20043 "
        "2003:ER23479 2005:ER27447 2007:ER40619 2009:ER46597 2011:ER51958 "
        "2013:ER57714 2015:ER64874 2017:ER70946 2019:ER76964 2021:ER81192 "
        "2023:ER85169"
    ),
    ("head", "employee_self_or_mixed"): ("1997:ER11907 1999:ER15992"),
    ("head", "state_of_residence"): ("1997:ER11917 1999:ER16004"),
    ("spouse", "occupation"): (
        "1976:V4993 1985:V12267 1997:ER12159 1999:ER15888 1999:ER16073 "
        "1999:ER16089 2001:ER19949 2003:ER23386 2005:ER27350 2007:ER40525 "
        "2009:ER46502 2011:ER51863 2013:ER57603 2015:ER64734 2017:ER70807 "
        "2019:ER76818 2021:ER81064 2023:ER85041"
    ),
    ("spouse", "industry"): (
        "1997:ER12160 1999:ER15889 1999:ER16074 1999:ER16090 2001:ER19950 "
        "2003:ER23387 2005:ER27351 2007:ER40526 2009:ER46503 2011:ER51864 "
        "2013:ER57604 2015:ER64735 2017:ER70808 2019:ER76819 2021:ER81065 "
        "2023:ER85042"
    ),
    ("spouse", "employee_self_or_mixed"): ("1997:ER11989 1999:ER16079"),
    ("spouse", "state_of_residence"): ("1997:ER11999 1999:ER16091"),
}
SOUGHT_FIELDS = {
    ("head", "occupation"): (
        "1970:V1326 1970:V1356 1971:V2031 1972:V2631 1973:V3148 1974:V3563 "
        "1975:V4018 1976:V4542 1977:V5441 1978:V5958 1979:V6545 1980:V7148 "
        "1981:V7799 1982:V8461 1983:V9098 1984:V10598 1985:V11745 "
        "1986:V13141 1987:V14239"
    ),
    ("spouse", "occupation"): (
        "1976:V4925 1979:V6624 1980:V7226 1981:V7915 1982:V8570 1983:V9229 "
        "1984:V10800 1985:V12108 1986:V13311 1987:V14405"
    ),
}


def listed(table):
    """List the wave, role, item and variable of each field in a table."""
    return {
        (int(wave), role, item, variable)
        for (role, item), fields in table.items()
        for wave, variable in (field.split(":") for field in fields.split())
    }


def test_every_first_job_and_job_sought_keeps_its_attachment():
    expected = {
        "historical_job": listed(HISTORICAL_FIELDS),
        "prospective_job_sought": listed(SOUGHT_FIELDS),
    }
    assert {name: len(rows) for name, rows in expected.items()} == {
        "historical_job": 103,
        "prospective_job_sought": 29,
    }
    found = {name: set() for name in expected}
    identifiers = {}
    for wave, row in every_row():
        key = wave, row["role"], row["item"], row["variable"]
        identifiers[wave, row["row_id"]] = key
        attachment = registry._job_attachment(row)
        if attachment in found:
            found[attachment].add(key)
            for value in row["values"]:
                assert "establishes" not in value["facts"].values()
    assert found == expected
    # The evidence gives each of these rows that attachment and no other.
    attachments = {}
    for (wave, _), fact in committed_facts().items():
        for case in fact["cases"] + fact["candidates"]:
            attachments.setdefault(
                identifiers[wave, case["row_id"]], set()
            ).add(case["job_attachment"])
    for name, rows in expected.items():
        assert {key for key in attachments if name in attachments[key]} == rows
        assert all(attachments[key] == {name} for key in rows)


@pytest.mark.parametrize("wave", [1994, 1995, 1996])
@pytest.mark.parametrize("asked", ["B4", "C12", "D4", "E12"])
def test_one_mixed_job_is_a_case_and_two_jobs_are_not(wave, asked):
    """The follow-up question tells one mixed job from two separate jobs."""
    fact = committed_facts()[wave, "employee_self_or_mixed"]
    listed = {
        (case["row_id"], case["code"]): (kind, case["meaning"])
        for kind in ("cases", "candidates")
        for case in fact[kind]
    }
    parent, follow_up = (
        row
        for question in (asked, asked + "a")
        for row in committed_wave(wave)["rows"]
        if (row["question"], row["item"])
        == (question, "employee_self_or_mixed")
    )
    assert follow_up["slot"].endswith("_main_clarification_a")
    assert reading(parent, 2)["alternatives"] == [
        "one_job_as_employee_and_self",
        "two_separate_jobs",
    ]
    assert listed[parent["row_id"], "1"] == ("cases", "employee")
    assert listed[parent["row_id"], "2"] == ("candidates", "both")
    assert listed[parent["row_id"], "3"] == ("cases", "self")
    assert listed[follow_up["row_id"], "1"] == ("cases", "both")
    assert listed[follow_up["row_id"], "2"] == ("candidates", "ambiguous")


JOINT_CHECKPOINTS = {
    2015: "ER60917",
    2017: "ER66969",
    2019: "ER72992",
    2021: "ER79069",
    2023: "ER83044",
}


@pytest.mark.parametrize("wave", JOINT_CHECKPOINTS)
def test_the_joint_farmer_checkpoint_answers_for_each_worker(wave):
    rows = {
        row["role"]: row for row in field_rows(wave, JOINT_CHECKPOINTS[wave])
    }
    assert set(rows) == {"head", "spouse"}
    evidence_row = committed_facts()[wave, "agricultural_service"]
    farmers = {"head": (1, 3), "spouse": (2, 3)}
    first = "head" if wave == 2015 else "reference person"
    for role, row in rows.items():
        texts = {
            int(value["code"]): answer_text(value)
            for value in row["values"]
            if value["disposition"] == "substantive"
        }
        assert set(texts) == {1, 2, 3, 5}
        assert texts[1].startswith(f"{first} only is a farmer")
        assert texts[2].startswith("spouse/partner only is a farmer")
        for code in (1, 2, 3, 5):
            assert reading(row, code)["facts"] == (
                {"agricultural_service": "candidate_only"}
                if code in farmers[role]
                else {}
            )
        listed_codes = {
            kind: {
                int(case["code"])
                for case in evidence_row[kind]
                if case["row_id"] == row["row_id"]
            }
            for kind in ("cases", "candidates")
        }
        assert listed_codes == {
            "cases": set(),
            "candidates": set(farmers[role]),
        }


def test_farmer_checkpoints_never_establish_and_refuse_wild_codes():
    rows = [
        (wave, row)
        for wave, row in every_row()
        if (row["slot"] or "").endswith("farmer_checkpoint")
    ]
    assert len(rows) == 37
    wild = set()
    for wave, row in rows:
        for value in row["values"]:
            assert "establishes" not in value["facts"].values()
            if value["disposition"] == "unverified":
                wild.add((wave, row["variable"], value["code"]))
                with pytest.raises(CrosswalkError, match="Unverified"):
                    reading(row, value["code"])
    assert wild == {
        (1994, "ER3092", "8"),
        (1995, "ER6092", "9"),
        (1996, "ER8189", "8"),
        (2003, "ER21852", "2"),
        (2003, "ER21852", "3"),
        (2007, "ER36851", "2"),
    }


# Rows whose routing, not their label alone, names the job.
@pytest.mark.parametrize(
    "wave,variable,role,slot",
    [
        (1976, "V4460", "head", "universe_source_questionnaire_main_job"),
        (1978, "V5930", "head", "universe_e_first_job_as_labeled"),
        (1979, "V6596", "spouse", "universe_e_main_job"),
        (1979, "V6597", "spouse", "universe_e_main_job"),
        (1980, "V7198", "spouse", "universe_e_main_job"),
        (1980, "V7199", "spouse", "universe_e_main_job"),
        (1985, "V11648", "head", "universe_e_main_job"),
        (1988, "V15158", "head", "universe_e_main_job"),
        (1988, "V15159", "head", "universe_e_main_job"),
        (1988, "V15460", "spouse", "universe_e_main_job"),
        (1988, "V15461", "spouse", "universe_e_main_job"),
        (1988, "V15262", "head", "universe_e_extra_job_1"),
        (
            1988,
            "V15344",
            "head",
            "universe_source_questionnaire_beginning_last_employer",
        ),
        (
            1988,
            "V15646",
            "spouse",
            "universe_source_questionnaire_beginning_last_employer",
        ),
        (1991, "V19466", "head", "universe_e_other_employer"),
        (1991, "V19467", "head", "universe_e_other_employer"),
        (1991, "V19468", "head", "universe_e_other_employer"),
        (1991, "V19950", "spouse", "universe_u_extra_job_1"),
        (1992, "V21070", "spouse", "universe_e_other_employer"),
        (1994, "ER2518", "head", "head_not_employed_extra_job_3"),
        (1994, "ER3011", "spouse", "spouse_not_employed_extra_job_3"),
        (1995, "ER5517", "head", "head_not_employed_extra_job_3"),
        (1995, "ER6010", "spouse", "spouse_not_employed_extra_job_3"),
    ],
)
def test_routing_assigns_a_follow_up_to_its_named_job(
    wave, variable, role, slot
):
    rows = field_rows(wave, variable)
    assert rows
    for row in rows:
        assert (row["role"], row["slot"]) == (role, slot)
        assert "remains unresolved" not in row["frame_text"]


# In 1988-93 each run of questions follows one job. Its later questions
# share the exclusions of the first, or name them in code 0.
QUESTION_RUNS = {
    ("head", "B", 4, 6): "universe_e_main_job",
    ("head", "B", 43, 45): "universe_e_other_employer",
    ("head", "B", 83, 85): "universe_e_extra_job_1",
    ("head", "C", 9, 14): "universe_u_last_job",
    ("head", "C", 35, 37): "universe_u_other_employer",
    ("head", "C", 75, 77): "universe_u_extra_job_1",
    ("spouse", "D", 4, 6): "universe_e_main_job",
    ("spouse", "D", 43, 45): "universe_e_other_employer",
    ("spouse", "D", 83, 85): "universe_e_extra_job_1",
    ("spouse", "E", 9, 14): "universe_u_last_job",
    ("spouse", "E", 35, 37): "universe_u_other_employer",
    ("spouse", "E", 75, 77): "universe_u_extra_job_1",
}


@pytest.mark.parametrize("wave", range(1988, 1994))
def test_each_run_of_questions_shares_one_job(wave):
    for (role, letter, first, last), slot in QUESTION_RUNS.items():
        asked = {f"{letter}{number}" for number in range(first, last + 1)}
        rows = [
            row
            for row in committed_wave(wave)["rows"]
            if asked.intersection(identifiers(row))
        ]
        assert len(rows) >= 3
        assert {(row["role"], row["slot"]) for row in rows} == {(role, slot)}


def test_a_last_employer_is_never_the_present_one():
    rows = [row for _, row in every_row() if "LAST EMP" in row["label"]]
    assert len(rows) >= 12
    for row in rows:
        assert "present_employer" not in row["slot"], row["row_id"]


def test_an_occupation_at_the_start_of_a_job_has_its_own_slot():
    """A worker can change occupation after starting with an employer."""
    found = 0
    for _, row in every_row():
        asked = "started working for" in " ".join(row["frame_text"].split())
        assert asked == ("_beginning_" in (row["slot"] or "")), row["row_id"]
        found += asked
    assert found == 96
    for wave in range(1988, 1994):
        for role in ("head", "spouse"):
            for universe in "eu":
                (row,) = (
                    row
                    for row in committed_wave(wave)["rows"]
                    if row["role"] == role
                    and row["slot"]
                    == f"universe_{universe}_beginning_other_employer"
                )
                assert row["item"] == "occupation"
                assert "first started working for them" in " ".join(
                    row["frame_text"].split()
                )


def test_a_first_job_that_prints_the_main_jobs_exclusions_says_so():
    noted = set()
    for wave, row in every_row():
        if row["slot"] == "first_full_time_job":
            (reason,) = (
                value["source_text"]
                for value in row["values"]
                if value["disposition"] == "not_applicable"
            )
            misprint = "likely misprint" in row["universe"]
            assert misprint == ("never worked" not in reason), row["row_id"]
            if misprint:
                noted.add((wave, row["variable"]))
    assert noted == {
        (2017, "ER70808"),
        (2017, "ER70946"),
        (2019, "ER76818"),
        (2019, "ER76819"),
        (2019, "ER76963"),
        (2019, "ER76964"),
        (2021, "ER81065"),
        (2021, "ER81192"),
        (2023, "ER85042"),
        (2023, "ER85169"),
    }


# No printed question, label or routing settles which job these describe.
UNRESOLVED_FIELDS = {
    1969: ("V640"),
    1976: (
        "V4461 V4462 V4472 V4475 V4578 V4579 V4584 V4605 V4606 V4844 "
        "V4845 V4855 V4858 V4962 V4963 V4968"
    ),
    1977: ("V5376 V5377 V5482 V5483 V5507 V5508"),
    1978: ("V5875 V5876 V6018 V6019 V6039 V6040"),
    1979: ("V6493 V6494 V6578 V6579 V6592 V6593 V6650 V6651"),
    1980: ("V7096 V7097 V7180 V7181 V7194 V7195 V7252 V7253"),
    1981: ("V7707 V7708 V7866 V7867 V7880 V7881 V7943 V7944"),
    1982: ("V8375 V8376 V8526 V8527 V8539 V8540 V8594 V8595"),
    1983: ("V9006 V9007 V9176 V9177 V9189 V9190 V9267 V9268"),
    1984: ("V10456 V10457 V10659 V10660 V10674 V10675 V10856 V10857"),
    1985: ("V12188"),
    1994: ("ER2540 ER3033"),
    1995: ("ER5539 ER6032"),
    2013: ("ER53568"),
    2015: ("ER60583"),
    2017: ("ER66598"),
}


def test_only_the_listed_fields_have_an_unresolved_job():
    found = [
        (wave, row["variable"])
        for wave, row in every_row()
        if "unresolved_" in (row["slot"] or "")
    ]
    assert set(found) == {
        (wave, variable)
        for wave, variables in UNRESOLVED_FIELDS.items()
        for variable in variables.split()
    }
    # Four fields hold both a government and an employment answer.
    assert len(found) == 89


# Each field asks how a job ended and prints "was self-employed" as an answer
# of its own. Other fields print it beside quitting and retiring, in one
# answer. From 1977 the retired section's labels say "last" or "previous"
# job. Its code 0 covers people who are still working, so only people who have
# stopped were asked. For the 1980 head we infer that, because the entry cites
# itself: see RETIRED_SECTION.
JOB_ENDED_FIELDS = {
    ("head", "previous_or_last_job_original_coding"): ("1968:V201"),
    ("head", "previous_job_employed_original_coding"): (
        "1969:V643 1970:V1282 1971:V1988 1972:V2586 1973:V3119 1974:V3534"
    ),
    ("head", "previous_job_unemployed_original_coding"): (
        "1969:V651 1970:V1332 1971:V2038 1972:V2638 1973:V3155 1974:V3571 "
        "1975:V4026"
    ),
    ("head", "universe_source_questionnaire_last_job"): ("1976:V4556"),
    (
        "head",
        "universe_source_questionnaire_unresolved_job_scope_question_f4",
    ): ("1976:V4584"),
    ("spouse", "universe_source_questionnaire_last_job"): ("1976:V4940"),
    (
        "spouse",
        "universe_source_questionnaire_unresolved_job_scope_question_f4",
    ): ("1976:V4968"),
    ("head", "universe_u_last_job"): (
        "1977:V5458 1978:V5986 1979:V6559 1980:V7161 1981:V7809 1982:V8470 "
        "1983:V9107"
    ),
    ("head", "universe_r_last_job"): (
        "1977:V5487 1978:V6023 1979:V6583 1980:V7185 1981:V7871 1982:V8531 "
        "1983:V9181 1984:V10664"
    ),
    ("spouse", "universe_u_last_job"): (
        "1979:V6631 1980:V7233 1981:V7922 1982:V8577 1983:V9236"
    ),
    ("spouse", "universe_r_last_job"): (
        "1979:V6655 1980:V7257 1981:V7948 1982:V8599 1983:V9272 1984:V10861"
    ),
    ("head", "universe_u_last_job_question_d13"): ("1984:V10609"),
    ("spouse", "universe_u_last_job_question_g11"): ("1984:V10809"),
    ("head", "universe_u_last_job_question_c25"): ("1985:V11764"),
}


def test_how_a_job_ended_names_the_self_employed_only():
    expected = {
        (int(wave), role, slot, variable)
        for (role, slot), fields in JOB_ENDED_FIELDS.items()
        for wave, variable in (field.split(":") for field in fields.split())
    }
    assert len(expected) == 47
    found = set()
    for wave, row in every_row():
        texts = {value["code"]: answer_text(value) for value in row["values"]}
        if not {"was self-employed", "was self-employed before"}.intersection(
            texts.values()
        ):
            continue
        found.add((wave, row["role"], row["slot"], row["variable"]))
        fact = committed_facts()[wave, "employee_self_or_mixed"]
        readings = {code: reading(row, code)["meaning"] for code in texts}
        assert readings.pop("0") == "not_applicable"
        assert readings.pop("9") == "missing"
        cases, candidates = (
            {
                case["code"]: case["meaning"]
                for case in fact[kind]
                if case["row_id"] == row["row_id"]
            }
            for kind in ("cases", "candidates")
        )
        assert cases == {"6": readings.pop("6")} == {"6": "self"}
        assert candidates == readings
        assert set(readings) - {"5"} == {"1", "2", "3", "4", "7", "8"}
        assert set(readings.values()) == {"other"}
    assert found == expected


# Each question about how a job ended in the retired section from 1977: its
# ID, its variable, the variable whose answers 1 and 9 its code 0 cites, and
# the IDs of the two slots whose statements name it. The cited variable asks
# whether the person is still working, except that the 1980 head's entry cites
# itself.
RETIRED_SECTION = {
    (1977, "head"): "F11 V5487 V5486 f6 f7",
    (1978, "head"): "F21 V6023 V6022 f16 f17",
    (1979, "head"): "E9 V6583 V6582 e4 e5",
    (1979, "spouse"): "H9 V6655 V6654 h4 h5",
    (1980, "head"): "E9 V7185 V7185 e4 e5",
    (1980, "spouse"): "H9 V7257 V7256 h4 h5",
    (1981, "head"): "E9 V7871 V7870 e4 e5",
    (1981, "spouse"): "H9 V7948 V7947 h4 h5",
    (1982, "head"): "E9 V8531 V8530 e4 e5",
    (1982, "spouse"): "H9 V8599 V8598 h4 h5",
    (1983, "head"): "E10 V9181 V9180 e4 e6",
    (1983, "spouse"): "H10 V9272 V9271 h4 h6",
    (1984, "head"): "E11 V10664 V10663 e4 e6",
    (1984, "spouse"): "H11 V10861 V10860 h4 h6",
}
# Three more statements name such a question. They don't say who was asked.
NO_SCREEN_CLAIMED = {
    (1974, "head", "previous_job_unemployed_census_1970_coding"): (
        "Question E8 asks how this job ended. The slot "
        "previous_job_unemployed_original_coding holds"
    ),
    **{
        (
            1976,
            role,
            "universe_source_questionnaire_unresolved_job_scope_question_f5",
        ): (
            "Questions F11 and F12 ask how this job ended. The slot "
            "universe_source_questionnaire_unresolved_job_scope_question_f4 "
            "holds"
        )
        for role in ("head", "spouse")
    },
}


def test_a_statement_says_if_its_screen_is_printed_or_inferred():
    """A linked statement claims a screen only as its codebook prints it."""
    answer = " that field's employment answer."
    expected = {key: text + answer for key, text in NO_SCREEN_CLAIMED.items()}
    for (wave, role), entry in RETIRED_SECTION.items():
        question, variable, cited, *slots = entry.split()
        (row,) = field_rows(wave, variable)
        assert (row["role"], row["slot"]) == (role, "universe_r_last_job")
        assert identifiers(row) == [question]
        (reason,) = (
            answer_text(value)
            for value in row["values"]
            if value["disposition"] == "not_applicable"
        )
        screens = re.findall(r"(v\d+) ?= ?1(?:,| or )9", reason)
        assert screens == [cited.casefold()]
        asked = "asks people who have stopped working how this job ended"
        inferred = ""
        if cited == variable:
            asked = f"({variable}) asks how this job ended"
            inferred = (
                ' Code 0 of V7185 prints "V7185=1 or 9", its own number. We '
                'infer that this means V7184 (E8), "Are you still working?", '
                "and that only people who have stopped working were asked."
            )
        for slot in slots:
            expected[
                wave, role, f"universe_r_unresolved_job_scope_question_{slot}"
            ] = (
                f"Question {question} {asked}. The slot universe_r_last_job "
                f"holds{answer}{inferred}"
            )
    assert len(expected) == 31
    found = {
        (wave, absence["role"], absence["slot"]): absence["statement"]
        for wave in STAGED_INTERVIEW_WAVES
        for absence in committed_wave(wave)["absences"]
        if "how this job ended" in absence["statement"]
    }
    assert {
        key: statement.split(" No separate ")[0]
        for key, statement in found.items()
    } == expected


def test_the_same_employer_means_an_employee():
    """Self-employment is a separate answer to each of these questions."""
    rows = [
        (wave, row)
        for (_, slot) in ADDED_FIELDS["employee_self_or_mixed"]
        if re.search(r"previous_job|_e_last_job", slot)
        for wave, row in added("employee_self_or_mixed", slot)
    ]
    rows = {(wave, row["variable"]): row for wave, row in rows}
    assert len(rows) == 28
    for (wave, _), row in rows.items():
        texts = {value["code"]: answer_text(value) for value in row["values"]}
        different = "2" if "just before" in row["frame_text"] else "5"
        assert texts["1"] in ("same", "same employer")
        assert texts[different] in ("different", "different employer")
        assert texts["3"] == "self-employed"
        fact = committed_facts()[wave, "employee_self_or_mixed"]
        assert {
            case["code"]: case["meaning"]
            for case in fact["cases"]
            if case["row_id"] == row["row_id"]
        } == {"1": "employee", "3": "self", different: "employee"}
        assert reading(row, 1)["alternatives"] == []


def test_a_yes_or_no_about_government_work_reads_alike_in_every_wave():
    """These questions name the federal, state and local levels together."""
    expected = {
        "yes": (
            "government_unspecified",
            ["government_level_not_distinguished_by_this_response"],
        ),
        "no": ("other", ["not_government_on_this_question_universe"]),
    }
    found = Counter()
    for wave, row in every_row():
        if row["item"] != "government_level":
            continue
        for value in row["values"]:
            text = answer_text(value)
            if text in expected:
                reading = value["meaning"], value["alternatives"]
                assert reading == expected[text], row["row_id"]
                found[wave, text] += 1
    assert found == {
        (wave, text): 4 if wave == 1976 else 2
        for wave in range(1975, 1983)
        for text in expected
    }


@pytest.mark.parametrize("wave", STAGED_INTERVIEW_WAVES)
def test_each_slot_has_a_row_or_a_statement_for_every_item(wave):
    rows = {
        (row["role"], row["slot"], row["item"])
        for row in committed_wave(wave)["rows"]
    }
    absences = [
        (absence["role"], absence["slot"], absence["item"])
        for absence in committed_wave(wave)["absences"]
    ]
    stated = set(absences)
    assert len(stated) == len(absences)
    assert not rows & stated
    # A statement without a slot covers the role, so the role has no row.
    wide = {(role, item) for role, slot, item in stated if slot is None}
    assert not wide & {(role, item) for role, _, item in rows}
    assert {
        (role, slot, item)
        for role, slot in {(role, slot) for role, slot, _ in rows}
        for item in registry.ITEMS
        if (role, slot, item) not in rows | stated and (role, item) not in wide
    } == set()


# Each service's own words in a printed answer, after the phrases that
# exclude the group or only mention it have been removed.
CLAIM_WORDS = {
    "agricultural_service": ("industry occupation", r"farm|agricultur"),
    "federal_service": (
        "industry occupation",
        r"armed (?:forces|services)|military",
    ),
    "employer_school_nexus": ("industry occupation", r"teachers|education"),
    "domestic_service": ("industry occupation", r"private household"),
    "ministerial_service": ("occupation", r"clergymen"),
    "religious_order_service": ("occupation", r"clergymen"),
    "railroad_covered_employer": (
        "industry",
        r"^transportation(?! equipment)",
    ),
}
EXCLUDED_WORDS = re.compile(
    r"except farm|nonfarm|farm and home management advisors"
    r"|(?:other than|except) medical(?:/| or )educational"
    r"|except private household|is not a farmer or rancher"
)


def category_values(joint=False):
    for wave, row in every_row():
        skipped = row["variable"] == JOINT_CHECKPOINTS.get(wave) and not joint
        if row["item"] in ("industry", "occupation") and not skipped:
            for value in row["values"]:
                if value["disposition"] == "substantive":
                    yield wave, row, value


FARM_WORK = {"agricultural_service": "establishes"}
FARM_CANDIDATE = {"agricultural_service": "candidate_only"}
HOUSEHOLD_WORK = {"domestic_service": "establishes"}
HOUSEHOLD_CANDIDATE = {"domestic_service": "candidate_only"}
# The occupations that make a claim for one kind of work and another claim,
# or none, elsewhere. Only a question about work the person did can establish a
# service, and one about a first job, a job around arrival or a job sought
# can't.
CLAIMS_THAT_DIFFER = {
    "farm laborers and farm foremen": {
        "work done": FARM_WORK,
        "first job": FARM_CANDIDATE,
    },
    "farm laborers and foremen": {
        "work done": FARM_WORK,
        "first job": FARM_CANDIDATE,
        "job sought": FARM_CANDIDATE,
    },
    "laborers: farm laborers and foremen": {
        "work done": FARM_WORK,
        "job sought": FARM_CANDIDATE,
    },
    "laborers: farm laborers and foremen (821-824)": {
        "work done": FARM_WORK,
        "job sought": FARM_CANDIDATE,
    },
    "private household workers": {
        "work done": HOUSEHOLD_WORK,
        "first job": HOUSEHOLD_CANDIDATE,
        "job sought": HOUSEHOLD_CANDIDATE,
    },
    "service workers: private household workers": {
        "work done": HOUSEHOLD_WORK,
        "job sought": HOUSEHOLD_CANDIDATE,
    },
    "service workers: private household workers (980-984)": {
        "work done": HOUSEHOLD_WORK,
        "job sought": HOUSEHOLD_CANDIDATE,
    },
    # One checkpoint answers for both workers.
    "head only is a farmer or rancher on cmj": {
        "head at a joint checkpoint": FARM_CANDIDATE,
        "spouse at a joint checkpoint": {},
    },
    "reference person only is a farmer or rancher on cmj": {
        "head at a joint checkpoint": FARM_CANDIDATE,
        "spouse at a joint checkpoint": {},
    },
    "spouse/partner only is a farmer or rancher on cmj": {
        "head at a joint checkpoint": {},
        "spouse at a joint checkpoint": FARM_CANDIDATE,
    },
}


def kind_of_work(wave, row):
    """Sort a row by its question, using the tables above."""
    if row["variable"] == JOINT_CHECKPOINTS.get(wave):
        return f"{row['role']} at a joint checkpoint"
    key = wave, row["role"], row["item"], row["variable"]
    if key in listed(HISTORICAL_FIELDS):
        return "first job"
    return "job sought" if key in listed(SOUGHT_FIELDS) else "work done"


def test_an_answer_carries_the_same_claims_wherever_it_is_printed():
    """Compare each fact with its strength, so a case isn't a candidate.

    Named alternatives set an answer apart from its plain reading.
    """
    kinds = {
        (wave, row["row_id"]): kind_of_work(wave, row)
        for wave, row in every_row()
    }
    claims = {}
    for wave, row, value in category_values(joint=True):
        key = row["item"], answer_text(value), tuple(value["alternatives"])
        by_kind = claims.setdefault(key, {})
        by_kind.setdefault(kinds[wave, row["row_id"]], set()).add(
            frozenset(value["facts"].items())
        )
    assert {
        (key, kind)
        for key, by_kind in claims.items()
        for kind, seen in by_kind.items()
        if len(seen) > 1
    } == set()
    single = {
        key: {kind: dict(next(iter(seen))) for kind, seen in by_kind.items()}
        for key, by_kind in claims.items()
    }
    assert {
        key: by_kind
        for key, by_kind in single.items()
        if len({tuple(claim.items()) for claim in by_kind.values()}) > 1
    } == {
        ("occupation", text, ()): by_kind
        for text, by_kind in CLAIMS_THAT_DIFFER.items()
    }
    # Two spellings of one group make a claim only where code 600 names two
    # readings of its own.
    readings = {}
    for item, text, alternatives in claims:
        readings.setdefault((item, text), set()).add(alternatives)
    assert {
        key
        for key, named in readings.items()
        if len(named) > 1
        and len(
            {
                tuple(claim.items())
                for alternatives in named
                for claim in single[(*key, alternatives)].values()
            }
        )
        > 1
    } == {
        ("occupation", "craftsman and kindred workers"),
        ("occupation", "craftsmen and kindred workers"),
    }
    # No other answer establishes a service.
    assert {
        key[1]
        for key, by_kind in single.items()
        if any("establishes" in claim.values() for claim in by_kind.values())
    } == {
        text
        for text, by_kind in CLAIMS_THAT_DIFFER.items()
        if "work done" in by_kind
    }


def test_the_evidence_keeps_the_strength_of_every_service_claim():
    expected = {}
    for wave, row in every_row():
        for value in row["values"]:
            for fact, strength in value["facts"].items():
                expected.setdefault((wave, fact, strength), set()).add(
                    (row["row_id"], value["code"])
                )
    found = {}
    for (wave, fact), row in committed_facts().items():
        if fact in registry.FACTS:
            for kind, strength in (
                ("cases", "establishes"),
                ("candidates", "candidate_only"),
            ):
                if row[kind]:
                    found[wave, fact, strength] = {
                        (case["row_id"], case["code"]) for case in row[kind]
                    }
    assert found == expected


def test_a_claim_and_the_services_own_words_come_together():
    unmatched = set()
    for wave, row, value in category_values():
        readings = " ".join(value["alternatives"]).replace("_", " ")
        text = EXCLUDED_WORDS.sub("", f"{answer_text(value)} {readings}")
        named = {
            fact
            for fact, (items, words) in CLAIM_WORDS.items()
            if row["item"] in items.split() and re.search(words, text)
        }
        if named != set(value["facts"]):
            unmatched.add((wave, row["variable"], value["code"]))
    # This code cites another field's code 9, which names the services.
    assert unmatched == {(1970, "V1459", "9")}
    (row,) = field_rows(1970, "V1459")
    assert "V1458" in row["universe"] and "armed services" in row["universe"]


PRINTED_IDENTIFIER = re.compile(
    r"(?<![A-Za-z0-9])(?:El|[A-UW-Z][A-Z]?[0-9]{1,3}[A-Za-z]?)(?=[.,;])"
)


def test_question_holds_every_printed_identifier_in_order():
    """The pattern skips variable names and "V2", a volume of documents."""
    for _, row in every_row():
        if row["item"] in ("industry", "occupation"):
            printed = PRINTED_IDENTIFIER.findall(row["frame_text"])
            assert identifiers(row) == list(dict.fromkeys(printed)), row[
                "row_id"
            ]


def refuses_everywhere(wave, changed, tmp_path, reason=None):
    """Offer an edited wave to every function that takes metadata."""
    (tmp_path / f"wave{wave}.json").write_text(json.dumps(changed))
    attempts = [
        lambda: wave_registry(wave, tmp_path),
        lambda: registered_waves(tmp_path),
        lambda: registry.validate_registry(changed),
        lambda: registry.verify_setup(changed, tmp_path / "INVENTED.sps"),
        lambda: evidence.build_fact_evidence([changed]),
        lambda: evidence.build_frame_capabilities([changed]),
        lambda: evidence.build_differential([changed], []),
    ]
    for attempt in attempts:
        with pytest.raises(CrosswalkError, match=reason):
            attempt()


# Each edit once let a code establish a service fact for a worker or a job
# that the questionnaire didn't ask about.
@pytest.mark.parametrize(
    "wave,variable,item,token,edit",
    [
        (
            1985,
            "V11714",
            "occupation",
            b"73",
            {"slot": "unresolved_job_sought_or_held"},
        ),
        (
            1985,
            "V11714",
            "occupation",
            b"73",
            {"label": "B80 OCC-JOB SOUGHT (HD-E)"},
        ),
        (
            1985,
            "V11714",
            "occupation",
            b"73",
            {"slot": "universe_e_extra_job_3"},
        ),
        (1994, "ER2723", "government_level", b"1", {"role": "head"}),
        (
            2003,
            "ER21399",
            "government_level",
            b"1",
            "\nDE25. Record only the employer she turned down.",
        ),
    ],
)
def test_a_reviewed_row_gives_nothing_after_an_edit(
    wave, variable, item, token, edit, tmp_path
):
    changed = deepcopy(committed_wave(wave))
    (row,) = (
        row
        for row in changed["rows"]
        if (row["variable"], row["item"]) == (variable, item)
    )
    token = token.rjust(row["end"] - row["start"] + 1)
    assert "establishes" in adjudicate_code(row, token)["facts"].values()
    if isinstance(edit, str):
        edit = {"frame_text": row["frame_text"] + edit}
    row.update(edit)
    with pytest.raises(CrosswalkError):
        adjudicate_code(row, token)
    refuses_everywhere(wave, changed, tmp_path)


def test_every_committed_row_equals_its_pin():
    assert set(registry._WAVE_PINS) == set(STAGED_INTERVIEW_WAVES)
    rows = [
        row
        for wave in STAGED_INTERVIEW_WAVES
        for row in committed_wave(wave)["rows"]
    ]
    assert len(rows) == 2556
    for row in rows:
        registry._require_pinned_row(row)
        registry._require_pinned_row(dict(reversed(row.items())))
        edited = dict(row, codebook_page=row["codebook_page"] + 1)
        with pytest.raises(CrosswalkError, match="differs from every pinned"):
            registry._require_pinned_row(edited)


def places(metadata, path=()):
    """List the path to every value below the top of some metadata."""
    keys = (
        metadata
        if isinstance(metadata, dict)
        else range(len(metadata) if isinstance(metadata, list) else 0)
    )
    for key in keys:
        yield (*path, key)
        yield from places(metadata[key], (*path, key))


@given(data=st.data())
@settings(deadline=None, max_examples=60)
def test_any_edit_to_a_pinned_wave_refuses(data, tmp_path_factory):
    wave = data.draw(st.sampled_from(STAGED_INTERVIEW_WAVES))
    changed = deepcopy(committed_wave(wave))
    place = data.draw(st.sampled_from(list(places(changed))))
    holder = changed
    for key in place[:-1]:
        holder = holder[key]
    old = holder[place[-1]]
    others = st.none() | st.integers() | st.text(max_size=20)
    if type(old) is str:
        others |= st.sampled_from([old + " ", old.upper() + "x"])
    elif type(old) is int:
        others |= st.sampled_from([old + 1, old - 1])
    elif type(old) is list and len(old) > 1:
        others |= st.sampled_from([old[::-1], old[1:], old + old[:1]])
    new = data.draw(others.filter(lambda new: new != old))
    holder[place[-1]] = new
    refuses_everywhere(wave, changed, tmp_path_factory.mktemp("INVENTED"))
    if place[0] == "rows" and len(place) > 1:
        before = committed_wave(wave)["rows"][place[1]]
        token = b"1".rjust(before["end"] - before["start"] + 1)
        with pytest.raises(CrosswalkError):
            adjudicate_code(changed["rows"][place[1]], token)


def test_only_the_pin_catches_an_edited_page_number(tmp_path):
    """No other check reads a page number, so each function must use pins."""
    changed = deepcopy(committed_wave(1994))
    row = changed["rows"][0]
    row["codebook_page"] += 1
    registry.validate_row(row)
    refuses_everywhere(1994, changed, tmp_path, "differs from its pin")
    with pytest.raises(CrosswalkError, match="differs from every pinned row"):
        adjudicate_code(row, b" " * (row["end"] - row["start"] + 1))


def test_a_pinned_wave_cannot_stand_in_for_another(tmp_path):
    other = committed_wave(1995)
    swapped = dict(committed_wave(1994), rows=other["rows"])
    refuses_everywhere(1994, swapped, tmp_path)
    with pytest.raises(CrosswalkError, match="filename"):
        (tmp_path / "wave1994.json").write_text(json.dumps(other))
        wave_registry(1994, tmp_path)


def test_a_path_callback_cannot_swap_the_registry_after_its_check(tmp_path):
    changed = deepcopy(committed_wave(1975))
    setup = tmp_path / "INVENTED.sps"
    data = (
        b"FILE HANDLE FILE1 /NAME='INVENTED'.\n"
        b"DATA LIST FILE=FILE1 / X1 1-1 X2 2-2.\nEXECUTE.\n"
        b"FORMATS X2 (F1.0).\n"
        b"VARIABLE LABELS X1 'INVENTED' X2 'INVENTED other'.\n"
    )
    setup.write_bytes(data)

    class INVENTED_Path:
        def __fspath__(self):
            changed.update(
                setup={
                    "relative_path": setup.name,
                    "sha256": hashlib.sha256(data).hexdigest(),
                },
                interview={
                    "variable": "X1",
                    "start": 1,
                    "end": 1,
                    "label": "INVENTED",
                },
                rows=[],
                record_width=2,
            )
            return str(setup)

    with pytest.raises(CrosswalkError, match="differs from its pin"):
        registry.verify_setup(changed, INVENTED_Path())


def test_a_sources_iterable_cannot_edit_a_registry_after_its_check():
    changed = deepcopy(committed_wave(1994))
    row = next(
        row
        for row in changed["rows"]
        if row["variable"] == "ER2723" and row["item"] == "government_level"
    )
    named = {key: row[key] for key in ("label", "variable", "start", "end")}

    source = {
        "path": "INVENTED.json",
        "sha256": "0" * 64,
        "kind": "earlier",
        "rows": [dict(named, wave=1994)],
    }

    def sources():
        row["label"] = "INVENTED label"
        yield deepcopy(source)

    try:
        report = evidence.build_differential([changed], sources())
    except CrosswalkError as error:
        assert "differs from its pin" in str(error)
    else:
        genuine = evidence.build_differential([committed_wave(1994)], [source])
        assert report == genuine
