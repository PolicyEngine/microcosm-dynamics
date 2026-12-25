"""Example tests of the PSID setup verifier and readers, on invented records.

PSID use follows the project's data-access record.
"""

from __future__ import annotations

import ast
import builtins
import hashlib
import inspect
import traceback
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from unittest import mock

import pandas as pd
import pytest

from populace_dynamics.data import (
    psid_setup_verifier,
    psid_work_hours,
    psid_work_hours_registry,
    psid_worker_status,
    psid_worker_status_registry,
)
from populace_dynamics.data.psid_setup_verifier import (
    PsidReadError,
    SetupMismatch,
    SetupVariable,
    coded_presence,
    family_file_paths,
    interview_numbers,
    read_verified_columns,
    verify_setup,
)
from tests.psid_readers import invented

WAVE = invented.WAVE


def _expected(*names: str) -> dict[str, SetupVariable]:
    return {
        name: SetupVariable(label, start, end)
        for name, start, end, label in invented.LAYOUT
        if name in names
    }


# --- verify_setup ----------------------------------------------------------


def test_verify_setup_accepts_matching_file(tmp_path):
    setup, _, sha = invented.write_family(tmp_path, [])
    layout = verify_setup(
        setup, sha256=sha, variables=_expected("XID", "XHRA")
    )
    assert layout.record_width == invented.WIDTH
    assert layout.columns == {"XID": (1, 5), "XHRA": (10, 13)}
    with invented.rejects(TypeError):
        layout.columns["XID"] = (1, 3)


def test_verify_setup_accepts_mappings_and_folds_whitespace(tmp_path):
    setup, _, sha = invented.write_family(tmp_path, [])
    verify_setup(
        setup,
        sha256=sha.upper(),
        variables={
            "XHRA": {
                "label": "  INVENTED   TOTAL HOURS OF FIRST\tROLE ",
                "start": 10,
                "end": 13,
            }
        },
    )


def test_verify_setup_refuses_hash(tmp_path):
    setup, _, sha = invented.write_family(tmp_path, [])
    wrong = ("0" if sha[0] != "0" else "1") + sha[1:]
    with invented.rejects(SetupMismatch) as caught:
        verify_setup(setup, sha256=wrong, variables=_expected("XID"))
    assert (caught.value.kind, caught.value.variable) == ("sha256", None)


def test_verify_setup_refuses_absent_variable(tmp_path):
    setup, _, sha = invented.write_family(tmp_path, [])
    with invented.rejects(SetupMismatch) as caught:
        verify_setup(
            setup,
            sha256=sha,
            variables={"XNONE": ("INVENTED ABSENT ITEM", 1, 1)},
        )
    assert (caught.value.kind, caught.value.variable) == ("absent", "XNONE")
    assert "XNONE" in str(caught.value)


def test_verify_setup_refuses_label(tmp_path):
    setup, _, sha = invented.write_family(tmp_path, [])
    with invented.rejects(SetupMismatch) as caught:
        verify_setup(
            setup,
            sha256=sha,
            variables={"XHRA": ("INVENTED TOTAL HOURS OF THIRD ROLE", 10, 13)},
        )
    assert (caught.value.kind, caught.value.variable) == ("label", "XHRA")


def test_verify_setup_refuses_columns(tmp_path):
    setup, _, sha = invented.write_family(tmp_path, [])
    label = "INVENTED TOTAL HOURS OF FIRST ROLE"
    for start, end in ((11, 13), (10, 14), (9, 12)):
        with invented.rejects(SetupMismatch) as caught:
            verify_setup(
                setup,
                sha256=sha,
                variables={"XHRA": (label, start, end)},
            )
        assert caught.value.kind == "columns"


def test_verify_setup_refuses_duplicate_layout_name(tmp_path):
    layout = (*invented.LAYOUT, ("XHRA", 22, 25, "INVENTED REPEATED NAME"))
    setup_text = invented.setup_text(layout)
    setup, _, sha = invented.write_family(tmp_path, [], setup=setup_text)
    with invented.rejects(SetupMismatch) as caught:
        verify_setup(setup, sha256=sha, variables=_expected("XHRA"))
    assert (caught.value.kind, caught.value.variable) == (
        "duplicate",
        "XHRA",
    )


def test_verify_setup_refuses_unparsable_file(tmp_path):
    text = "this is not a setup file\n"
    setup, _, sha = invented.write_family(tmp_path, [], setup=text)
    with invented.rejects(SetupMismatch) as caught:
        verify_setup(setup, sha256=sha, variables=_expected("XID"))
    assert caught.value.kind == "unparsable"


def test_verify_setup_rejects_non_integer_columns(tmp_path):
    setup, _, sha = invented.write_family(tmp_path, [])
    with invented.rejects(TypeError):
        verify_setup(
            setup,
            sha256=sha,
            variables={"XID": ("INVENTED FAMILY INTERVIEW NUMBER", "1", 5)},
        )


# --- read_verified_columns -------------------------------------------------


def _read_columns(tmp_path, records, **kwargs):
    setup, path, sha = invented.write_family(tmp_path, records, **kwargs)
    return read_verified_columns(
        setup,
        path,
        wave=WAVE,
        sha256=sha,
        variables=_expected("XID", "XHRA", "XWKB"),
    )


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
@pytest.mark.parametrize("trailing", [True, False])
def test_read_columns_one_row_per_record(tmp_path, newline, trailing):
    records = [invented.full_record(i, worked=(0, i % 10)) for i in (3, 1, 2)]
    frame = _read_columns(
        tmp_path, records, newline=newline, trailing=trailing
    )
    assert list(frame.columns) == ["XID", "XHRA", "XWKB"]
    assert frame["XID"].tolist() == [3, 1, 2]
    assert frame["XWKB"].tolist() == [3, 1, 2]
    assert all(dtype == "int64" for dtype in frame.dtypes)


def test_read_columns_refuses_blank_record(tmp_path):
    records = [invented.full_record(1), "", invented.full_record(2)]
    with invented.rejects(PsidReadError) as caught:
        _read_columns(tmp_path, records)
    assert caught.value.kind == "record width"
    assert caught.value.rows == 1


def test_read_columns_refuses_short_record(tmp_path):
    records = [invented.full_record(1), invented.full_record(2)[:15]]
    with invented.rejects(PsidReadError) as caught:
        _read_columns(tmp_path, records)
    assert (caught.value.kind, caught.value.variable) == (
        "record width",
        None,
    )


def test_read_columns_refuses_non_integer_field(tmp_path):
    records = [invented.full_record(1, hours=("4x", 30))]
    with invented.rejects(PsidReadError, "4x") as caught:
        _read_columns(tmp_path, records)
    assert (caught.value.kind, caught.value.variable, caught.value.rows) == (
        "undocumented code",
        "XHRA",
        1,
    )


def test_read_columns_refuses_empty_file(tmp_path):
    with invented.rejects(PsidReadError) as caught:
        _read_columns(tmp_path, [])
    assert caught.value.kind == "no records"


def test_read_columns_verifies_setup_first(tmp_path):
    setup, path, _ = invented.write_family(tmp_path, [""])
    with invented.rejects(SetupMismatch):
        read_verified_columns(
            setup,
            path,
            wave=WAVE,
            sha256="0" * 64,
            variables=_expected("XID"),
        )


def test_family_file_paths(tmp_path):
    setup, path, _ = invented.write_family(tmp_path, [invented.full_record(1)])
    assert family_file_paths(WAVE, tmp_path) == (setup, path)
    with invented.rejects(FileNotFoundError):
        family_file_paths(WAVE + 1, tmp_path)
    path.unlink()
    with invented.rejects(FileNotFoundError):
        family_file_paths(WAVE, tmp_path)


def test_read_error_message_shape():
    error = PsidReadError(WAVE, "XHRA", "undocumented code", rows=1)
    invented.assert_clean(error, "6789")
    assert str(error) == (
        "PSID 1111 family file, XHRA: undocumented code in 1 row(s)"
    )


# --- read_annual_hours -----------------------------------------------------


def _hours(tmp_path, records, **kwargs):
    *_, sha = invented.write_family(tmp_path, records, **kwargs)
    entry = invented.hours_entry(sha)
    with mock.patch.dict(psid_work_hours_registry.REGISTRY, {WAVE: entry}):
        return psid_work_hours.read_annual_hours(WAVE, data_dir=tmp_path)


def test_hours_each_status(tmp_path):
    records = [
        invented.full_record(11, spouse=1, hours=(2080, 1500)),
        invented.full_record(12, spouse=1, hours=(0, 0)),
        invented.full_record(13, spouse=5, hours=(1, 0)),
        invented.full_record(14, spouse=1, hours=(9998, 9999)),
        invented.full_record(15, spouse=1, hours=(5000, 1)),
    ]
    frame = _hours(tmp_path, records)
    assert list(frame.columns) == list(psid_work_hours.COLUMNS)
    assert frame["interview"].tolist() == [11, 12, 13, 14, 15]
    assert frame["reference_person_hours_status"].tolist() == [
        "reported",
        "not_working",
        "reported",
        "missing",
        "reported",
    ]
    assert frame["spouse_hours_status"].tolist() == [
        "reported",
        "not_working",
        "no_spouse",
        "missing",
        "reported",
    ]
    assert frame["reference_person_hours"].tolist() == [
        2080,
        0,
        1,
        pd.NA,
        5000,
    ]
    assert frame["spouse_hours"].tolist() == [1500, 0, pd.NA, pd.NA, 1]
    for role in psid_work_hours.ROLES:
        status = frame[f"{role}_hours_status"]
        assert list(status.cat.categories) == list(psid_work_hours.STATUSES)
        assert str(frame[f"{role}_hours"].dtype) == "Int64"


def test_hours_refuses_undocumented_code(tmp_path):
    records = [
        invented.full_record(11),
        invented.full_record(12, hours=(40, 6789)),
    ]
    with invented.rejects(PsidReadError, "6789") as caught:
        _hours(tmp_path, records)
    error = caught.value
    assert (error.kind, error.variable, error.rows) == (
        "undocumented code",
        "XHRB",
        1,
    )
    assert not set("6789") & set(str(error))


def test_hours_refuses_negative_code(tmp_path):
    with invented.rejects(PsidReadError, "-5") as caught:
        _hours(tmp_path, [invented.full_record(11, hours=(-5, 30))])
    assert caught.value.kind == "undocumented code"


def test_hours_refuses_blank(tmp_path):
    records = [invented.full_record(11, hours=("    ", 30))]
    with invented.rejects(PsidReadError, "777") as caught:
        _hours(tmp_path, records)
    assert (caught.value.kind, caught.value.variable) == (
        "blank field",
        "XHRA",
    )


def test_hours_refuses_hours_for_absent_spouse(tmp_path):
    with invented.rejects(PsidReadError, 40) as caught:
        _hours(tmp_path, [invented.full_record(11, spouse=5, hours=(1, 40))])
    assert (caught.value.kind, caught.value.variable) == (
        "hours for an absent spouse",
        "XHRB",
    )


def test_hours_refuses_undocumented_presence_code(tmp_path):
    with invented.rejects(PsidReadError, 3) as caught:
        _hours(tmp_path, [invented.full_record(11, spouse=3)])
    assert (caught.value.kind, caught.value.variable) == (
        "undocumented code",
        "XSPP",
    )


@pytest.mark.parametrize(
    ("ids", "kind"),
    [
        ((11, 12, 11), "duplicate interview number"),
        ((11, 0), "non-positive interview number"),
        ((11, -4), "undocumented code"),
    ],
)
def test_hours_refuses_bad_interview_numbers(tmp_path, ids, kind):
    records = [invented.full_record(i) for i in ids]
    with invented.rejects(PsidReadError) as caught:
        _hours(tmp_path, records)
    assert (caught.value.kind, caught.value.variable) == (kind, "XID")


def test_hours_refuses_unregistered_wave(tmp_path):
    with invented.rejects(PsidReadError) as caught:
        psid_work_hours.read_annual_hours(WAVE, data_dir=tmp_path)
    assert caught.value.kind == "unregistered wave"


def test_hours_refuses_changed_setup(tmp_path):
    records = [invented.full_record(11)]
    setup, _, sha = invented.write_family(tmp_path, records)
    entry = invented.hours_entry(sha)
    setup.write_text(setup.read_text().replace("FIRST ROLE", "FIRST ROLES"))
    with mock.patch.dict(psid_work_hours_registry.REGISTRY, {WAVE: entry}):
        with invented.rejects(SetupMismatch):
            psid_work_hours.read_annual_hours(WAVE, data_dir=tmp_path)


def test_hours_refuses_overlapping_registry_codes(tmp_path):
    *_, sha = invented.write_family(tmp_path, [invented.full_record(11)])
    entry = invented.hours_entry(sha)
    entry["hours"]["spouse"]["missing_codes"] = (4000,)
    with mock.patch.dict(psid_work_hours_registry.REGISTRY, {WAVE: entry}):
        with invented.rejects(ValueError, match="overlapping"):
            psid_work_hours.read_annual_hours(WAVE, data_dir=tmp_path)


def test_hours_reads_only_registered_columns(tmp_path):
    records = [invented.full_record(11, filler=987)]
    frame = _hours(tmp_path, records)
    assert list(frame.columns) == list(psid_work_hours.COLUMNS)
    assert not frame.isin([987]).any().any()


def test_hours_registry_2023_shape():
    entry = psid_work_hours_registry.REGISTRY[2023]
    variables = psid_work_hours.hours_variables(2023)
    assert variables == {
        "interview": (
            "ER82002",
            "2023 FAMILY INTERVIEW (ID) NUMBER",
            2,
            6,
        ),
        "spouse_present": ("ER83493", "G49 WTR SPOUSE IN FU NOW", 2733, 2733),
        "reference_person_hours": (
            "ER85436",
            "REF PERSON TOTAL HOURS OF WORK-2022",
            6195,
            6198,
        ),
        "spouse_hours": (
            "ER85457",
            "SPOUSE TOTAL HOURS OF WORK-2022",
            6248,
            6251,
        ),
    }
    for role in psid_work_hours.ROLES:
        item = entry["hours"][role]
        assert item["missing_codes"] == ()
        assert item["not_working_codes"] == (0,)
        assert item["reported_range"] == (1, 9999)
    assert psid_work_hours.registered_waves() == (2023,)


def test_registered_ranges_follow_column_widths():
    hours = psid_work_hours_registry.REGISTRY[2023]
    worker = psid_worker_status_registry.REGISTRY[2023]
    for item, field in (
        (hours["interview"], "valid_range"),
        (worker["interview"], "valid_range"),
        (hours["hours"]["reference_person"], "reported_range"),
        (hours["hours"]["spouse"], "reported_range"),
    ):
        width = item["end"] - item["start"] + 1
        upper = 10**width - 1
        # Single-code keys at the top are reserved for special values.
        while upper in item["codes"]:
            upper -= 1
        assert item[field] == (1, upper), item["variable"]
        assert item[field] in item["codes"], item["variable"]


def test_readers_accept_format_bounds(tmp_path):
    # Use the registered ranges with the invented names and columns.
    registry = psid_work_hours_registry.REGISTRY[2023]
    worker_registry = psid_worker_status_registry.REGISTRY[2023]
    record = invented.full_record(99999, hours=(9999, 9999))
    setup, records, sha = invented.write_family(tmp_path, [record])
    entry = invented.hours_entry(sha)
    entry["interview"]["valid_range"] = registry["interview"]["valid_range"]
    for role, item in entry["hours"].items():
        source = registry["hours"][role]
        item["reported_range"] = source["reported_range"]
        item["missing_codes"] = source["missing_codes"]
    frame = psid_work_hours._read(entry, WAVE, setup, records)
    assert frame["interview"].tolist() == [99999]
    for role in psid_work_hours.ROLES:
        assert frame[f"{role}_hours"].tolist() == [9999]
        assert frame[f"{role}_hours_status"].tolist() == ["reported"]

    worker = invented.worker_status_entry(sha)
    worker["interview"]["valid_range"] = worker_registry["interview"][
        "valid_range"
    ]
    status = psid_worker_status._read(worker, WAVE, setup, records)
    assert status["interview"].tolist() == [99999]


# One above the bound needs an extra digit, so pass the integer directly
# to the same checks the readers apply after parsing fixed-width fields.
def test_interview_refuses_one_above_format_bound():
    item = psid_work_hours_registry.REGISTRY[2023]["interview"]
    upper = item["valid_range"][1]
    with invented.rejects(PsidReadError, upper + 1) as caught:
        interview_numbers(pd.Series([upper + 1]), item, 2023)
    error = caught.value
    assert (error.kind, error.variable, error.rows) == (
        "undocumented code",
        item["variable"],
        1,
    )


@pytest.mark.parametrize("role", psid_work_hours.ROLES)
def test_hours_refuse_one_above_format_bound(role):
    item = psid_work_hours_registry.REGISTRY[2023]["hours"][role]
    upper = item["reported_range"][1]
    with invented.rejects(PsidReadError, upper + 1) as caught:
        psid_work_hours._hours(pd.Series([upper + 1]), item, 2023, None)
    error = caught.value
    assert (error.kind, error.variable, error.rows) == (
        "undocumented code",
        item["variable"],
        1,
    )


# --- read_worker_status ----------------------------------------------------


def _worker(tmp_path, records, **kwargs):
    *_, sha = invented.write_family(tmp_path, records, **kwargs)
    entry = invented.worker_status_entry(sha)
    with mock.patch.dict(psid_worker_status_registry.REGISTRY, {WAVE: entry}):
        return psid_worker_status.read_worker_status(WAVE, data_dir=tmp_path)


def test_worker_status_each_status(tmp_path):
    records = [
        invented.full_record(21, status=(1, 3), worked=(0, 0)),
        invented.full_record(22, status=(2, 8), worked=(0, 0)),
        invented.full_record(23, status=(3, 9), worked=(0, 0)),
        invented.full_record(24, status=(0, 0), worked=(5, 8)),
        invented.full_record(25, status=(0, 0), worked=(9, 5)),
        invented.full_record(26, spouse=5, status=(8, 0), worked=(0, 1)),
    ]
    frame = _worker(tmp_path, records)
    assert list(frame.columns) == list(psid_worker_status.COLUMNS)
    assert frame["interview"].tolist() == [21, 22, 23, 24, 25, 26]
    assert frame["reference_person_worker_status"].tolist() == [
        "employee",
        "both",
        "self_employed",
        "not_working",
        "missing",
        "missing",
    ]
    assert frame["spouse_worker_status"].tolist() == [
        "self_employed",
        "missing",
        "missing",
        "missing",
        "not_working",
        "no_spouse",
    ]
    assert frame["reference_person_worker_status_code"].tolist() == [
        1,
        2,
        3,
        0,
        0,
        8,
    ]
    assert frame["spouse_worker_status_code"].tolist() == [3, 8, 9, 0, 0, 0]
    for role in psid_worker_status.ROLES:
        status = frame[f"{role}_worker_status"]
        assert list(status.cat.categories) == list(psid_worker_status.STATUSES)


@pytest.mark.parametrize("code", [4, 5, 6, 7])
def test_worker_status_refuses_undocumented_code(tmp_path, code):
    records = [invented.full_record(21, status=(1, code))]
    with invented.rejects(PsidReadError, code) as caught:
        _worker(tmp_path, records)
    error = caught.value
    assert (error.kind, error.variable, error.rows) == (
        "undocumented code",
        "XWSB",
        1,
    )
    assert str(code) not in str(error)


def test_worker_status_refuses_undocumented_worked_code(tmp_path):
    records = [invented.full_record(21, status=(1, 1), worked=(7, 0))]
    with invented.rejects(PsidReadError, 7) as caught:
        _worker(tmp_path, records)
    assert (caught.value.kind, caught.value.variable) == (
        "undocumented code",
        "XWKA",
    )


@pytest.mark.parametrize("role", ["reference_person", "spouse"])
@pytest.mark.parametrize("worked", [0, 1])
def test_no_job_in_hours_year(tmp_path, role, worked):
    row = invented.full_record(21, status=(0, 0), worked=(worked, worked))
    frame = _worker(tmp_path, [row])
    assert frame.at[0, f"{role}_worker_status"] == "no_job_in_hours_year"


@pytest.mark.parametrize("worked", [0, 1])
def test_absence_precedes_hours_year(tmp_path, worked):
    row = invented.full_record(21, spouse=5, status=(1, 0), worked=(0, worked))
    assert (
        _worker(tmp_path, [row]).at[0, "spouse_worker_status"] == "no_spouse"
    )


def test_no_job_distinct_from_not_working():
    statuses = psid_worker_status.WORKED_SINCE_STATUSES
    assert statuses[0] == statuses[1] == "no_job_in_hours_year"
    assert statuses[5] == "not_working"
    assert statuses[0] != statuses[5]


@pytest.mark.parametrize("worked", [5, 8, 9, " ", 7])
def test_no_job_requires_zero_or_one(tmp_path, worked):
    row = invented.full_record(35678, status=(0, 0), worked=(worked, worked))
    if worked in (" ", 7):
        with invented.rejects(PsidReadError) as caught:
            _worker(tmp_path, [row])
        kind = "blank field" if worked == " " else "undocumented code"
        assert (caught.value.kind, caught.value.variable) == (kind, "XWKA")
    else:
        frame = _worker(tmp_path, [row])
        for role in ("reference_person", "spouse"):
            assert (
                frame.at[0, f"{role}_worker_status"] != "no_job_in_hours_year"
            )


@pytest.mark.parametrize("code,worked", [(7, 1), (1, 7), (0, 7), (0, " ")])
def test_resolver_rejects_undocumented_codes(code, worked):
    for present in (True, False):
        with invented.rejects(ValueError, 7, match="^undocumented code$"):
            psid_worker_status.resolve_status(
                code, worked, spouse_present=present
            )


def test_worker_status_table(tmp_path):
    # Columns are whether-worked codes in the order below. None means error.
    worked_codes = (0, 1, 5, 8, 9)
    present = {
        0: (
            "no_job_in_hours_year",
            "no_job_in_hours_year",
            "not_working",
            "missing",
            "missing",
        ),
        1: ("employee",) * 5,
        2: ("both",) * 5,
        3: ("self_employed",) * 5,
        8: ("missing",) * 5,
        9: ("missing",) * 5,
    }
    absent = {
        0: ("no_spouse",) * 5,
        1: (None,) * 5,
        2: (None,) * 5,
        3: (None,) * 5,
        8: (None,) * 5,
        9: (None,) * 5,
    }
    resolve = psid_worker_status.resolve_status
    for code, results in present.items():
        for i, worked in enumerate(worked_codes):
            row = invented.full_record(
                35678, status=(code, code), worked=(worked, worked)
            )
            frame = _worker(tmp_path, [row])
            for role in ("reference_person", "spouse"):
                field = f"{role}_worker_status"
                assert frame.at[0, field] == results[i]
                assert frame.at[0, f"{field}_code"] == code
            assert resolve(code, worked) == results[i]
            assert resolve(code, worked, spouse_present=True) == results[i]

            row = invented.full_record(
                35678, spouse=5, status=(1, code), worked=(0, worked)
            )
            expected = absent[code][i]
            if expected is None:
                kind = "worker status for an absent spouse"
                with invented.rejects(PsidReadError) as caught:
                    _worker(tmp_path, [row])
                assert (caught.value.kind, caught.value.variable) == (
                    kind,
                    "XWSB",
                )
                with invented.rejects(ValueError, match=f"^{kind}$"):
                    resolve(code, worked, spouse_present=False)
            else:
                frame = _worker(tmp_path, [row])
                assert frame.at[0, "spouse_worker_status"] == expected
                assert frame.at[0, "spouse_worker_status_code"] == code
                assert resolve(code, worked, spouse_present=False) == expected


def test_worker_status_refuses_status_for_absent_spouse(tmp_path):
    records = [invented.full_record(21, spouse=5, status=(1, 2))]
    with invented.rejects(PsidReadError, 2) as caught:
        _worker(tmp_path, records)
    assert (caught.value.kind, caught.value.variable) == (
        "worker status for an absent spouse",
        "XWSB",
    )


def test_worker_status_refuses_blank(tmp_path):
    records = [invented.full_record(21, status=(" ", 1))]
    with invented.rejects(PsidReadError) as caught:
        _worker(tmp_path, records)
    assert (caught.value.kind, caught.value.variable) == (
        "blank field",
        "XWSA",
    )


def test_worker_status_refuses_duplicate_interview(tmp_path):
    records = [invented.full_record(21), invented.full_record(21)]
    with invented.rejects(PsidReadError, 21) as caught:
        _worker(tmp_path, records)
    assert caught.value.kind == "duplicate interview number"


def test_worker_status_refuses_unregistered_wave(tmp_path):
    with invented.rejects(PsidReadError) as caught:
        psid_worker_status.read_worker_status(WAVE, data_dir=tmp_path)
    assert caught.value.kind == "unregistered wave"


def test_worker_status_refuses_registry_codes_off_meanings(tmp_path):
    *_, sha = invented.write_family(tmp_path, [invented.full_record(21)])
    entry = invented.worker_status_entry(sha)
    entry["worker_status"]["spouse"]["codes"][4] = "Invented extra code"
    with mock.patch.dict(psid_worker_status.REGISTRY, {WAVE: entry}):
        with invented.rejects(ValueError, match="CODE_MEANINGS"):
            psid_worker_status.read_worker_status(WAVE, data_dir=tmp_path)


def test_worker_status_reads_only_registered_columns(tmp_path):
    frame = _worker(tmp_path, [invented.full_record(21, filler=987)])
    assert list(frame.columns) == list(psid_worker_status.COLUMNS)
    assert not frame.isin([987]).any().any()


def test_code_meanings_cover_the_registered_codes():
    assert psid_worker_status.STATUSES == (
        "employee",
        "self_employed",
        "both",
        "not_working",
        "no_job_in_hours_year",
        "no_spouse",
        "missing",
    )
    statuses = set(psid_worker_status.STATUSES)
    assert 0 not in psid_worker_status.CODE_MEANINGS
    assert set(psid_worker_status.CODE_MEANINGS.values()) <= statuses
    assert set(psid_worker_status.WORKED_SINCE_STATUSES.values()) <= statuses
    for entry in psid_worker_status_registry.REGISTRY.values():
        for role in psid_worker_status.ROLES:
            codes = entry["worker_status"][role]["codes"]
            assert set(codes) == {
                *psid_worker_status.CODE_MEANINGS,
                psid_worker_status.INAPPLICABLE_CODE,
            }
            worked = entry["worked_since"][role]["codes"]
            assert set(psid_worker_status.WORKED_SINCE_STATUSES) == set(worked)


def test_worker_status_registry_2023_shape():
    variables = psid_worker_status.worker_status_variables(2023)
    assert variables == {
        "interview": (
            "ER82002",
            "2023 FAMILY INTERVIEW (ID) NUMBER",
            2,
            6,
        ),
        "spouse_present": ("ER83493", "G49 WTR SPOUSE IN FU NOW", 2733, 2733),
        "reference_person_worker_status": (
            "ER82186",
            "BC22 WORK SELF/OTR?--JOB 1",
            363,
            363,
        ),
        "spouse_worker_status": (
            "ER82505",
            "DE22 WORK SELF/OTR?--JOB 1",
            942,
            942,
        ),
        "reference_person_worked_since": (
            "ER82155",
            "BC3A WTR WORKD SINCE JAN 1 OF PRIOR YEAR",
            310,
            310,
        ),
        "spouse_worked_since": (
            "ER82474",
            "DE3A WTR WORKD SINCE JAN 1 OF PRIOR YEAR",
            889,
            889,
        ),
    }
    entry = psid_worker_status_registry.REGISTRY[2023]
    for role in psid_worker_status.ROLES:
        codes = entry["worker_status"][role]["codes"]
        assert codes[1] == "Someone else only"
        assert codes[2] == "Both someone else and self"
        assert codes[3] == "Self-employed only"


def test_registries_share_interview_and_presence_items():
    hours = psid_work_hours_registry.REGISTRY
    worker = psid_worker_status_registry.REGISTRY
    assert set(hours) == set(worker)
    for wave in hours:
        for key in ("setup", "codebook", "interview", "spouse_present"):
            assert hours[wave][key] == worker[wave][key]
            assert hours[wave][key] is not worker[wave][key]


@pytest.mark.parametrize("position", ["before", "after", "separate"])
def test_duplicate_label_declaration(tmp_path, position):
    text = invented.setup_text()
    extra = '   XHRA "SHADOW"\n'
    if position == "before":
        text = text.replace("VARIABLE LABELS\n", "VARIABLE LABELS\n" + extra)
    elif position == "after":
        text = text.replace("   .\n\nEXECUTE", extra + "   .\n\nEXECUTE")
    else:
        text += "VARIABLE LABELS\n" + extra + ".\n"
    setup, _, sha = invented.write_family(tmp_path, [], setup=text)
    with invented.rejects(SetupMismatch) as caught:
        verify_setup(setup, sha256=sha, variables=_expected("XHRA"))
    expected = (
        ("unparsable", None)
        if position == "separate"
        else ("duplicate", "XHRA")
    )
    assert (caught.value.kind, caught.value.variable) == expected


def test_ambiguous_folded_label(tmp_path):
    text = invented.setup_text().replace(
        "INVENTED UNREGISTERED ITEM", "INVENTED  FAMILY\tINTERVIEW NUMBER"
    )
    setup, _, sha = invented.write_family(tmp_path, [], setup=text)
    with invented.rejects(SetupMismatch) as caught:
        verify_setup(setup, sha256=sha, variables=_expected("XID"))
    assert (caught.value.kind, caught.value.variable) == (
        "ambiguous label",
        "XID",
    )


def _swap_after_read(monkeypatch, target, replacement, symlink):
    first = target.with_suffix(".first")
    second = target.with_suffix(".second")
    second.write_bytes(replacement)
    if symlink:
        target.rename(first)
        target.symlink_to(first)
    original = Path.read_bytes

    def read(path):
        data = original(path)
        if path == target and second.exists():
            if symlink:
                target.unlink()
                target.symlink_to(second)
            else:
                second.replace(target)
        return data

    monkeypatch.setattr(Path, "read_bytes", read)


@pytest.mark.parametrize("symlink", [False, True])
def test_setup_swap(tmp_path, monkeypatch, symlink):
    setup, records, sha = invented.write_family(
        tmp_path, [invented.full_record(11)]
    )
    changed = [
        (name, 6, 8, label) if name == "XHRA" else (name, start, end, label)
        for name, start, end, label in invented.LAYOUT
    ]
    _swap_after_read(
        monkeypatch, setup, invented.setup_text(changed).encode(), symlink
    )
    frame = read_verified_columns(
        setup, records, wave=WAVE, sha256=sha, variables=_expected("XHRA")
    )
    assert frame["XHRA"].tolist() == [40]


@pytest.mark.parametrize("operation", ["verify", "columns", "hours", "worker"])
def test_one_open_per_path(monkeypatch, tmp_path, operation):
    import io
    from collections import Counter

    setup, records, sha = invented.write_family(
        tmp_path, [invented.full_record(11)]
    )
    monkeypatch.setitem(
        psid_work_hours_registry.REGISTRY, WAVE, invented.hours_entry(sha)
    )
    monkeypatch.setitem(
        psid_worker_status_registry.REGISTRY,
        WAVE,
        invented.worker_status_entry(sha),
    )
    counts = Counter()
    original = io.open

    def counted(path, *args, **kwargs):
        if str(path) in (str(setup), str(records)):
            counts[Path(path)] += 1
        return original(path, *args, **kwargs)

    monkeypatch.setattr(io, "open", counted)
    monkeypatch.setattr("builtins.open", counted)
    if operation == "verify":
        verify_setup(setup, sha256=sha, variables=_expected("XID"))
    elif operation == "columns":
        read_verified_columns(
            setup, records, wave=WAVE, sha256=sha, variables=_expected("XID")
        )
    elif operation == "hours":
        psid_work_hours.read_annual_hours(WAVE, data_dir=tmp_path)
    else:
        psid_worker_status.read_worker_status(WAVE, data_dir=tmp_path)
    assert counts[setup] == 1
    assert counts[records] == int(operation != "verify")


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
@pytest.mark.parametrize("case", ["partial", "zero", "trailing", "inserted"])
def test_width_before_fields(tmp_path, newline, case):
    row = invented.full_record(35678, hours=(1000, 4321))
    bad = {
        "partial": row[:15],
        "zero": row[:13] + "0",
        "trailing": row + "X",
        "inserted": row[:13] + "0" + row[13:],
    }[case]
    with invented.rejects(PsidReadError, "4321") as caught:
        _hours(tmp_path, [bad, invented.full_record(22), bad], newline=newline)
    assert (caught.value.kind, caught.value.variable, caught.value.rows) == (
        "record width",
        None,
        2,
    )


def test_lone_cr_is_content(tmp_path):
    with invented.rejects(PsidReadError) as caught:
        _read_columns(
            tmp_path, [invented.full_record(35678) + "\r"], trailing=False
        )
    assert caught.value.kind == "record width"


@pytest.mark.parametrize(
    "token", ["-000", "+000", "\x1c000", "\t000", "00 0", "0.00", "000\x00"]
)
def test_invalid_zero(tmp_path, token):
    with invented.rejects(PsidReadError, token) as caught:
        _hours(tmp_path, [invented.full_record(35678, hours=(token, 0))])
    assert (caught.value.kind, caught.value.variable) == (
        "undocumented code",
        "XHRA",
    )


def test_field_size_and_padding(tmp_path):
    layout = [("X", 1, 21, "FIELD")]
    setup, path, sha = invented.write_family(
        tmp_path, ["  000000000000000123 "], setup=invented.setup_text(layout)
    )

    def read():
        return read_verified_columns(
            setup,
            path,
            wave=WAVE,
            sha256=sha,
            variables={"X": ("FIELD", 1, 21)},
        )

    assert read()["X"].tolist() == [123]
    path.write_bytes(b" 0000000000000000123 ")
    with invented.rejects(PsidReadError, "0000000000000000123") as caught:
        read()
    assert caught.value.kind == "undocumented code"


def test_filler_bytes_ignored(tmp_path):
    setup, path, sha = invented.write_family(
        tmp_path, [invented.full_record(35678)]
    )

    def read():
        return read_verified_columns(
            setup,
            path,
            wave=WAVE,
            sha256=sha,
            variables=_expected("XID", "XHRA"),
        )

    expected = read()
    path.write_bytes(path.read_bytes().replace(b"777", b"\x00\xff\t"))
    pd.testing.assert_frame_equal(read(), expected)


def test_invalid_registered_byte(tmp_path):
    setup, path, sha = invented.write_family(
        tmp_path, [invented.full_record(35678, filler="QZR")]
    )
    path.write_bytes(path.read_bytes().replace(b"40", b"4\xff"))
    with invented.rejects(PsidReadError, b"4\xff") as caught:
        read_verified_columns(
            setup,
            path,
            wave=WAVE,
            sha256=sha,
            variables=_expected("XID", "XHRA"),
        )
    assert (caught.value.kind, caught.value.variable) == (
        "undocumented code",
        "XHRA",
    )


@pytest.mark.parametrize("symlink", [False, True])
def test_records_swap(tmp_path, monkeypatch, symlink):
    setup, path, sha = invented.write_family(
        tmp_path, [invented.full_record(35678)]
    )
    replacement = invented.full_record(22222).encode() + b"\n"
    _swap_after_read(monkeypatch, path, replacement, symlink)
    frame = read_verified_columns(
        setup, path, wave=WAVE, sha256=sha, variables=_expected("XID")
    )
    assert frame["XID"].tolist() == [35678]
    assert path.read_bytes() == replacement


@pytest.mark.parametrize("reader", ["columns", "hours", "worker"])
def test_records_hash_first(tmp_path, monkeypatch, reader):
    setup, path, sha = invented.write_family(
        tmp_path, [invented.full_record(35678)], newline="\r\n"
    )
    monkeypatch.setitem(
        psid_work_hours_registry.REGISTRY, WAVE, invented.hours_entry(sha)
    )
    monkeypatch.setitem(
        psid_worker_status_registry.REGISTRY,
        WAVE,
        invented.worker_status_entry(sha),
    )

    def read(**kwargs):
        if reader == "columns":
            return read_verified_columns(
                setup,
                path,
                wave=WAVE,
                sha256=sha,
                variables=_expected("XID"),
                **kwargs,
            )
        func = (
            psid_work_hours.read_annual_hours
            if reader == "hours"
            else psid_worker_status.read_worker_status
        )
        return func(WAVE, data_dir=tmp_path, **kwargs)

    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    pd.testing.assert_frame_equal(read(), read(records_sha256=digest))
    path.write_bytes(b"\xff")
    with invented.rejects(PsidReadError, b"\xff") as caught:
        read(records_sha256=digest)
    assert (caught.value.kind, caught.value.variable) == ("records hash", None)


_LIBRARY_CALLS = {
    "columns": (pd, "DataFrame"),
    "hours": (psid_work_hours.np, "select"),
    "worker": (psid_worker_status.np, "where"),
    "interview": (pd.Series, "le"),
    "presence": (pd.Series, "isin"),
}


def _reader_call(tmp_path, monkeypatch, operation, case):
    bad = case == "records"
    row = invented.full_record(
        35678,
        filler="QZR",
        hours=(6789 if bad else 3267, 30),
        status=(7 if bad else 1, 1),
    )
    setup, path, sha = invented.write_family(tmp_path, [row])
    # Bad ASCII in the unregistered filler triggers a caller's retry.
    record = path.read_bytes().replace(b"QZR", b"QZ\xff")
    if bad and operation == "columns":
        record = record.rstrip(b"\n")[:-1]
    path.write_bytes(record)
    if case == "missing":
        path.unlink()
    if case == "setup":
        setup.write_bytes(b"changed")
    wave = None if case == "wave" else WAVE
    entry = invented.hours_entry(sha)
    monkeypatch.setitem(psid_work_hours_registry.REGISTRY, WAVE, entry)
    monkeypatch.setitem(
        psid_worker_status_registry.REGISTRY,
        WAVE,
        invented.worker_status_entry(sha),
    )

    def read():
        if operation == "columns":
            return read_verified_columns(
                setup, path, wave=wave, sha256=sha, variables=_expected("XID")
            )
        if operation == "hours":
            return psid_work_hours.read_annual_hours(wave, data_dir=tmp_path)
        if operation == "worker":
            return psid_worker_status.read_worker_status(
                wave, data_dir=tmp_path
            )
        if operation == "interview":
            codes = pd.Series([35678, 35678] if bad else [35678])
            return interview_numbers(codes, entry["interview"], wave)
        return coded_presence(
            pd.Series([7 if bad else 1]), entry["spouse_present"], wave
        )

    return read, record


@pytest.mark.parametrize(
    "operation,case",
    [
        (operation, case)
        for operation in _LIBRARY_CALLS
        for case in ("records", "library", "setup", "missing", "wave")
        if case in ("records", "library")
        or operation in ("hours", "worker")
        or (operation == "columns" and case != "wave")
    ],
)
def test_reader_error_context(tmp_path, monkeypatch, operation, case):
    read, record = _reader_call(tmp_path, monkeypatch, operation, case)
    expected = {
        "records": PsidReadError,
        "library": PsidReadError,
        "setup": SetupMismatch,
        "missing": FileNotFoundError,
        "wave": TypeError,
    }[case]
    if case == "library":

        def fail(*args, **kwargs):
            raise ValueError(record)

        monkeypatch.setattr(*_LIBRARY_CALLS[operation], fail)

    with pytest.raises(expected) as outside:
        read()
    try:
        record.decode("ascii")
    except UnicodeDecodeError as earlier:
        assert earlier.object == record
        with pytest.raises(expected) as inside:
            read()
    else:
        pytest.fail("the invented record must trigger the retry")

    assert type(inside.value) is type(outside.value) is expected
    assert str(inside.value) == str(outside.value)
    for error in (inside.value, outside.value):
        invented.assert_clean(error, record, "35678", b"QZ\xff")
        assert error.__context__ is error.__cause__ is None
        assert error.__suppress_context__ is True


@dataclass(frozen=True)
class _FrozenFailure(Exception):
    reason: str


class _NoAssignment(Exception):
    def __setattr__(self, name, value):
        raise RuntimeError("no assignment")


class _ReadOnlyLinks(Exception):
    __context__ = property(BaseException.__context__.__get__)
    __cause__ = property(BaseException.__cause__.__get__)
    __suppress_context__ = property(BaseException.__suppress_context__.__get__)


class _UnavailableVariables(Mapping):
    def __init__(self, fail):
        self.fail = fail

    def __getitem__(self, key):
        self.fail()

    def __iter__(self):
        return iter(["XID"])

    def __len__(self):
        return 1


def _nested_failure(message):
    def raised(error):
        try:
            raise error
        except Exception as member:
            return member

    shared = raised(_FrozenFailure(message))
    inner = raised(builtins.ExceptionGroup("inner", [shared]))
    return builtins.ExceptionGroup(
        message, [inner, shared, raised(ValueError())]
    )


def _assert_detached(error, record):
    # Independently inspect the real links, including shared group members.
    group = getattr(builtins, "BaseExceptionGroup", None)
    pending = [error]
    seen = set()
    while pending:
        item = pending.pop()
        if id(item) in seen:
            continue
        seen.add(id(item))
        assert BaseException.__context__.__get__(item) is None
        assert BaseException.__cause__.__get__(item) is None
        assert BaseException.__suppress_context__.__get__(item) is True
        invented.assert_clean(item, record, "35678", b"QZ\xff")
        if group and issubclass(type(item), group):
            pending.extend(group.exceptions.__get__(item))
    formatted = "".join(traceback.format_exception(error))
    assert "35678" not in formatted
    assert "QZ" not in formatted
    assert r"\xff" not in formatted


@pytest.mark.parametrize(
    "operation,site,failure",
    [
        pytest.param("columns", "mapping", _FrozenFailure, id="frozen"),
        pytest.param("columns", "mapping", _NoAssignment, id="no-setattr"),
        pytest.param("columns", "mapping", _ReadOnlyLinks, id="properties"),
        pytest.param(
            "columns",
            "mapping",
            _nested_failure,
            marks=pytest.mark.skipif(
                not hasattr(builtins, "ExceptionGroup"), reason="no groups"
            ),
            id="group",
        ),
        *[
            pytest.param(op, "setup", _FrozenFailure, id=f"setup-{op}")
            for op in ("columns", "hours", "worker")
        ],
        *[
            pytest.param(op, "path", _FrozenFailure, id=f"path-{op}")
            for op in ("hours", "worker")
        ],
    ],
)
def test_pre_read_links(tmp_path, monkeypatch, operation, site, failure):
    read, record = _reader_call(tmp_path, monkeypatch, operation, "library")
    setup, records = family_file_paths(WAVE, tmp_path)
    message = "catalog unavailable"
    raised = []

    def fail():
        error = failure(message)
        raised.append(error)
        raise error from LookupError("offline")

    if site == "mapping":
        digest = hashlib.sha256(setup.read_bytes()).hexdigest()

        def read():
            read_verified_columns(
                setup,
                records,
                wave=WAVE,
                sha256=digest,
                variables=_UnavailableVariables(fail),
            )

    elif site == "setup":
        original = Path.read_bytes

        def read_bytes(path):
            if path == setup:
                fail()
            return original(path)

        monkeypatch.setattr(Path, "read_bytes", read_bytes)
    else:

        class UnavailablePath:
            def __fspath__(self):
                fail()

        reader = (
            psid_work_hours.read_annual_hours
            if operation == "hours"
            else psid_worker_status.read_worker_status
        )

        def read():
            reader(WAVE, data_dir=UnavailablePath())

    try:
        record.decode("ascii")
    except UnicodeDecodeError as caller:
        assert caller.object == record
        with pytest.raises(Exception) as inside:
            read()
    else:
        pytest.fail("expected a decoding failure")
    with pytest.raises(Exception) as outside:
        read()
    assert inside.value is raised[0]
    assert outside.value is raised[1]
    assert str(inside.value) == str(outside.value)
    assert inside.value.args[0] == message
    for error in (inside.value, outside.value):
        _assert_detached(error, record)


def test_disguised_library_error(tmp_path, monkeypatch):
    read, record = _reader_call(tmp_path, monkeypatch, "columns", "library")
    fake = mock.Mock(tb_next=None)
    fake.tb_frame.f_code.co_filename = psid_setup_verifier.__file__

    class Impostor(ValueError):
        __class__ = property(lambda self: PsidReadError)
        __traceback__ = property(lambda self: fake)

    planted = Impostor(record)
    planted.saved = record

    def fail(*args, **kwargs):
        raise planted

    monkeypatch.setattr(*_LIBRARY_CALLS["columns"], fail)
    with pytest.raises(Exception) as caught:
        read()
    error = caught.value
    assert type(error) is PsidReadError
    assert error is not planted
    assert error.kind == "internal error"
    assert not hasattr(error, "saved")
    _assert_detached(error, record)


@pytest.mark.parametrize("exception", [PsidReadError, SetupMismatch])
def test_external_refusal(tmp_path, monkeypatch, exception):
    read, record = _reader_call(tmp_path, monkeypatch, "hours", "library")

    def fail(*args, **kwargs):
        try:
            raise RuntimeError(record)
        except RuntimeError as cause:
            if exception is PsidReadError:
                error = exception(WAVE, None, "external refusal")
            else:
                error = exception("absent")
            error.saved = record
            error.add_note("planted note 3267")
            raise error from cause

    monkeypatch.setattr(*_LIBRARY_CALLS["hours"], fail)
    with invented.rejects(PsidReadError, record, "3267") as caught:
        read()
    error = caught.value
    assert error.kind == "internal error"
    assert error.fault.startswith("ValueError at test_readers.py:")
    assert not hasattr(error, "saved")
    assert not getattr(error, "__notes__", ())
    assert error.__context__ is error.__cause__ is None


@pytest.mark.parametrize("case", ["traceback", "filename"])
def test_unavailable_fault(tmp_path, monkeypatch, case):
    read, record = _reader_call(tmp_path, monkeypatch, "columns", "library")

    class MissingTrace(OSError):
        @property
        def __traceback__(self):
            return None

    class BadName:
        def __format__(self, spec):
            raise ValueError(record)

    fake_path = mock.Mock()
    fake_path.name = BadName()
    original = Path.read_bytes

    def fail(path):
        if path.suffix == ".txt":
            if case == "traceback":
                raise MissingTrace(record)
            patch.setattr(psid_setup_verifier, "Path", lambda _: fake_path)
            raise OSError(record)
        return original(path)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_bytes", fail)
        with invented.rejects(PsidReadError, record) as caught:
            read()
    error = caught.value
    assert error.kind == "unreadable records"
    assert error.fault is None
    assert error.__context__ is error.__cause__ is None


@pytest.mark.parametrize("exception", [KeyboardInterrupt, SystemExit])
def test_control_flow_passes_through(monkeypatch, exception):
    sentinel = exception()
    cause = ValueError()

    def fail(*args, **kwargs):
        raise sentinel from cause

    monkeypatch.setattr(pd.Series, "le", fail)
    with pytest.raises(exception) as caught:
        interview_numbers(pd.Series([1]), {"variable": "AA"}, WAVE)
    assert caught.value is sentinel
    assert sentinel.__cause__ is cause


@pytest.mark.parametrize(
    "reader",
    [
        read_verified_columns,
        interview_numbers,
        coded_presence,
        psid_work_hours.read_annual_hours,
        psid_worker_status.read_worker_status,
    ],
)
def test_reader_metadata(reader):
    original = reader.__wrapped__
    assert reader.__name__ == original.__name__
    assert reader.__doc__ == original.__doc__
    assert inspect.signature(reader) == inspect.signature(original)


@pytest.mark.parametrize(
    "fault, expected",
    [
        (TypeError, "TypeError"),
        (ValueError, "ValueError"),
        (pd.errors.ParserError, "ValueError"),
        pytest.param(
            type(
                "Fault35678",
                (pd.errors.ParserError,),
                {"__module__": "builtins"},
            ),
            "ValueError",
            id="planted",
        ),
        pytest.param(
            type("ValueError", (TypeError,), {"__module__": "builtins"}),
            "TypeError",
            id="impostor",
        ),
    ],
)
@pytest.mark.parametrize(
    "operation", ["columns", "hours", "worker", "interview", "presence"]
)
def test_library_failure(tmp_path, monkeypatch, operation, fault, expected):
    read, _ = _reader_call(tmp_path, monkeypatch, operation, "library")
    target, attribute = _LIBRARY_CALLS[operation]

    def fail(*args, **kwargs):
        exc = fault("record 35678", b"QZR")
        exc.add_note("planted note 35678")
        raise exc

    monkeypatch.setattr(target, attribute, fail)
    with invented.rejects(PsidReadError, "planted note") as caught:
        read()
    error = caught.value
    assert error.kind == "internal error"
    assert error.fault.startswith(f"{expected} at test_readers.py:")
    assert error.fault.rsplit(":", 1)[1].isdigit()
    assert error.fault in str(error)
    assert error.__context__ is error.__cause__ is None


def test_records_oserror(tmp_path, monkeypatch):
    setup, path, sha = invented.write_family(
        tmp_path, [invented.full_record(35678)]
    )
    read = Path.read_bytes

    def fail(target):
        if target == path:
            raise OSError("failure 35678")
        return read(target)

    monkeypatch.setattr(Path, "read_bytes", fail)
    with invented.rejects(PsidReadError) as caught:
        read_verified_columns(
            setup, path, wave=WAVE, sha256=sha, variables=_expected("XID")
        )
    assert caught.value.kind == "unreadable records"
    assert "OSError at test_readers.py:" in caught.value.fault


def test_pre_read_failures(tmp_path):
    setup, path, sha = invented.write_family(tmp_path, [])
    path.unlink()
    with invented.rejects(FileNotFoundError):
        read_verified_columns(
            setup, path, wave=WAVE, sha256=sha, variables=_expected("XID")
        )
    for reader in (
        psid_work_hours.read_annual_hours,
        psid_worker_status.read_worker_status,
    ):
        with invented.rejects(TypeError):
            reader("bad", data_dir=tmp_path)
        with invented.rejects(FileNotFoundError):
            reader(2023, data_dir=tmp_path)


SOURCES = (
    psid_setup_verifier,
    psid_work_hours,
    psid_work_hours_registry,
    psid_worker_status,
    psid_worker_status_registry,
)


def test_no_raise_in_handler_or_bare_raise():
    bare = []
    handled = []
    for module in SOURCES:
        tree = ast.parse(Path(module.__file__).read_text())
        if module is psid_setup_verifier:
            helper = next(
                node
                for node in tree.body
                if isinstance(node, ast.FunctionDef)
                and node.name == "_clean_raise"
            )
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler):
                handled.extend(
                    child
                    for child in ast.walk(node)
                    if isinstance(child, ast.Raise)
                )
            if isinstance(node, ast.Raise) and node.exc is None:
                bare.append(node)
    assert len(bare) == 1
    assert handled == bare
    assert bare[0] in ast.walk(helper)


def test_no_exception_notes():
    for module in SOURCES:
        tree = ast.parse(Path(module.__file__).read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                assert getattr(node.func, "attr", None) != "add_note"
                assert getattr(node.func, "id", None) != "add_note"
