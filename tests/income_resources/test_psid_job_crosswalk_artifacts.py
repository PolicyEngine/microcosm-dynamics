"""Committed data/external metadata checks; no survey records or statistics.

The dictionary inventory is read as JSON, never rebuilt from staged files.
Only metadata coordinates and source pins enter these checks. Record tests
live in the separate invented-data and setup-only modules.
"""

import hashlib
import json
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
    assert len(rows) == 2259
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
