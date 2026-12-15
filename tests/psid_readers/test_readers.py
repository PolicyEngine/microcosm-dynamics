"""Example tests of the PSID setup verifier and readers, on invented records.

PSID use follows the project's data-access record.
"""

from __future__ import annotations

import importlib
import sys
from unittest import mock

import pandas as pd
import pytest

from populace_dynamics.data import (
    psid_work_hours,
    psid_work_hours_registry,
    psid_worker_status,
    psid_worker_status_registry,
)
from populace_dynamics.data.psid_setup_verifier import (
    PsidReadError,
    SetupMismatch,
    SetupVariable,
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


# --- the import guard ------------------------------------------------------


def test_reader_modules_load_no_barred_module(barred_modules):
    for name in (
        "populace_dynamics.data.psid_setup_verifier",
        "populace_dynamics.data.psid_work_hours",
        "populace_dynamics.data.psid_worker_status",
    ):
        importlib.import_module(name)
    assert barred_modules.isdisjoint(sys.modules)


def test_guard_is_installed_and_refuses_by_name(barred_modules):
    # Ask the installed finder directly: an import statement would first
    # import each barred module's parent package.
    finders = [
        finder
        for finder in sys.meta_path
        if type(finder).__name__ == "BarredModuleFinder"
    ]
    assert len(finders) == 1
    for name in sorted(barred_modules):
        with pytest.raises(ImportError, match="barred import"):
            finders[0].find_spec(name)
    assert finders[0].find_spec("populace_dynamics.data.psid") is None


# --- verify_setup ----------------------------------------------------------


def test_verify_setup_accepts_matching_file(tmp_path):
    setup, _, sha = invented.write_family(tmp_path, [])
    verify_setup(setup, sha256=sha, variables=_expected("XID", "XHRA"))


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
    with pytest.raises(SetupMismatch) as caught:
        verify_setup(setup, sha256=wrong, variables=_expected("XID"))
    assert (caught.value.kind, caught.value.variable) == ("sha256", None)


def test_verify_setup_refuses_absent_variable(tmp_path):
    setup, _, sha = invented.write_family(tmp_path, [])
    with pytest.raises(SetupMismatch) as caught:
        verify_setup(
            setup,
            sha256=sha,
            variables={"XNONE": ("INVENTED ABSENT ITEM", 1, 1)},
        )
    assert (caught.value.kind, caught.value.variable) == ("absent", "XNONE")
    assert "XNONE" in str(caught.value)


def test_verify_setup_refuses_label(tmp_path):
    setup, _, sha = invented.write_family(tmp_path, [])
    with pytest.raises(SetupMismatch) as caught:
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
        with pytest.raises(SetupMismatch) as caught:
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
    with pytest.raises(SetupMismatch) as caught:
        verify_setup(setup, sha256=sha, variables=_expected("XHRA"))
    assert (caught.value.kind, caught.value.variable) == (
        "duplicate",
        "XHRA",
    )


def test_verify_setup_refuses_unparsable_file(tmp_path):
    text = "this is not a setup file\n"
    setup, _, sha = invented.write_family(tmp_path, [], setup=text)
    with pytest.raises(SetupMismatch) as caught:
        verify_setup(setup, sha256=sha, variables=_expected("XID"))
    assert caught.value.kind == "unparsable"


def test_verify_setup_rejects_non_integer_columns(tmp_path):
    setup, _, sha = invented.write_family(tmp_path, [])
    with pytest.raises(TypeError):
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
    with pytest.raises(PsidReadError) as caught:
        _read_columns(tmp_path, records)
    assert caught.value.kind == "blank field"
    assert caught.value.rows == 1


def test_read_columns_refuses_short_record(tmp_path):
    records = [invented.full_record(1), invented.full_record(2)[:15]]
    with pytest.raises(PsidReadError) as caught:
        _read_columns(tmp_path, records)
    assert (caught.value.kind, caught.value.variable) == (
        "blank field",
        "XWKB",
    )


def test_read_columns_refuses_non_integer_field(tmp_path):
    records = [invented.full_record(1, hours=("4x", 30))]
    with pytest.raises(PsidReadError) as caught:
        _read_columns(tmp_path, records)
    assert (caught.value.kind, caught.value.variable, caught.value.rows) == (
        "undocumented code",
        "XHRA",
        1,
    )


def test_read_columns_refuses_empty_file(tmp_path):
    with pytest.raises(PsidReadError) as caught:
        _read_columns(tmp_path, [])
    assert caught.value.kind == "no records"


def test_read_columns_refuses_non_ascii_bytes(tmp_path):
    setup, path, sha = invented.write_family(
        tmp_path, [invented.full_record(1)]
    )
    path.write_bytes(path.read_bytes().replace(b"777", b"7\xe97"))
    with pytest.raises(PsidReadError) as caught:
        read_verified_columns(
            setup,
            path,
            wave=WAVE,
            sha256=sha,
            variables=_expected("XID"),
        )
    assert caught.value.kind == "unreadable records"
    assert caught.value.__suppress_context__


def test_read_columns_verifies_setup_first(tmp_path):
    setup, path, _ = invented.write_family(tmp_path, [""])
    with pytest.raises(SetupMismatch):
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
    with pytest.raises(FileNotFoundError):
        family_file_paths(WAVE + 1, tmp_path)
    path.unlink()
    with pytest.raises(FileNotFoundError):
        family_file_paths(WAVE, tmp_path)


def test_read_error_message_shape():
    error = PsidReadError(WAVE, "XHRA", "undocumented code", rows=1)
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
    with pytest.raises(PsidReadError) as caught:
        _hours(tmp_path, records)
    error = caught.value
    assert (error.kind, error.variable, error.rows) == (
        "undocumented code",
        "XHRB",
        1,
    )
    assert not set("6789") & set(str(error))


def test_hours_refuses_negative_code(tmp_path):
    with pytest.raises(PsidReadError) as caught:
        _hours(tmp_path, [invented.full_record(11, hours=(-5, 30))])
    assert caught.value.kind == "undocumented code"


def test_hours_refuses_blank(tmp_path):
    records = [invented.full_record(11, hours=("    ", 30))]
    with pytest.raises(PsidReadError) as caught:
        _hours(tmp_path, records)
    assert (caught.value.kind, caught.value.variable) == (
        "blank field",
        "XHRA",
    )


def test_hours_refuses_hours_for_absent_spouse(tmp_path):
    with pytest.raises(PsidReadError) as caught:
        _hours(tmp_path, [invented.full_record(11, spouse=5, hours=(1, 40))])
    assert (caught.value.kind, caught.value.variable) == (
        "hours for an absent spouse",
        "XHRB",
    )


def test_hours_refuses_undocumented_presence_code(tmp_path):
    with pytest.raises(PsidReadError) as caught:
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
        ((11, -4), "non-positive interview number"),
    ],
)
def test_hours_refuses_bad_interview_numbers(tmp_path, ids, kind):
    records = [invented.full_record(i) for i in ids]
    with pytest.raises(PsidReadError) as caught:
        _hours(tmp_path, records)
    assert (caught.value.kind, caught.value.variable) == (kind, "XID")


def test_hours_refuses_unregistered_wave(tmp_path):
    with pytest.raises(PsidReadError) as caught:
        psid_work_hours.read_annual_hours(WAVE, data_dir=tmp_path)
    assert caught.value.kind == "unregistered wave"


def test_hours_refuses_changed_setup(tmp_path):
    records = [invented.full_record(11)]
    setup, _, sha = invented.write_family(tmp_path, records)
    entry = invented.hours_entry(sha)
    setup.write_text(setup.read_text().replace("FIRST ROLE", "FIRST ROLES"))
    with mock.patch.dict(psid_work_hours_registry.REGISTRY, {WAVE: entry}):
        with pytest.raises(SetupMismatch):
            psid_work_hours.read_annual_hours(WAVE, data_dir=tmp_path)


def test_hours_refuses_overlapping_registry_codes(tmp_path):
    *_, sha = invented.write_family(tmp_path, [invented.full_record(11)])
    entry = invented.hours_entry(sha)
    entry["hours"]["spouse"]["missing_codes"] = (4000,)
    with mock.patch.dict(psid_work_hours_registry.REGISTRY, {WAVE: entry}):
        with pytest.raises(ValueError, match="overlapping"):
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
    with pytest.raises(PsidReadError) as caught:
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
    with pytest.raises(PsidReadError) as caught:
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
    with pytest.raises(PsidReadError) as caught:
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
    with pytest.raises(PsidReadError) as caught:
        _worker(tmp_path, records)
    assert (caught.value.kind, caught.value.variable) == (
        "undocumented code",
        "XWKA",
    )


@pytest.mark.parametrize("worked", [0, 1])
def test_worker_status_refuses_unresolved_inapplicable(tmp_path, worked):
    records = [invented.full_record(21, status=(0, 1), worked=(worked, 0))]
    with pytest.raises(PsidReadError) as caught:
        _worker(tmp_path, records)
    assert (caught.value.kind, caught.value.variable) == (
        "inapplicable code without its condition",
        "XWSA",
    )


def test_worker_status_refuses_status_for_absent_spouse(tmp_path):
    records = [invented.full_record(21, spouse=5, status=(1, 2))]
    with pytest.raises(PsidReadError) as caught:
        _worker(tmp_path, records)
    assert (caught.value.kind, caught.value.variable) == (
        "worker status for an absent spouse",
        "XWSB",
    )


def test_worker_status_refuses_blank(tmp_path):
    records = [invented.full_record(21, status=(" ", 1))]
    with pytest.raises(PsidReadError) as caught:
        _worker(tmp_path, records)
    assert (caught.value.kind, caught.value.variable) == (
        "blank field",
        "XWSA",
    )


def test_worker_status_refuses_duplicate_interview(tmp_path):
    records = [invented.full_record(21), invented.full_record(21)]
    with pytest.raises(PsidReadError) as caught:
        _worker(tmp_path, records)
    assert caught.value.kind == "duplicate interview number"


def test_worker_status_refuses_unregistered_wave(tmp_path):
    with pytest.raises(PsidReadError) as caught:
        psid_worker_status.read_worker_status(WAVE, data_dir=tmp_path)
    assert caught.value.kind == "unregistered wave"


def test_worker_status_refuses_registry_codes_off_meanings(tmp_path):
    *_, sha = invented.write_family(tmp_path, [invented.full_record(21)])
    entry = invented.worker_status_entry(sha)
    entry["worker_status"]["spouse"]["codes"][4] = "Invented extra code"
    with mock.patch.dict(psid_worker_status.REGISTRY, {WAVE: entry}):
        with pytest.raises(ValueError, match="CODE_MEANINGS"):
            psid_worker_status.read_worker_status(WAVE, data_dir=tmp_path)


def test_worker_status_reads_only_registered_columns(tmp_path):
    frame = _worker(tmp_path, [invented.full_record(21, filler=987)])
    assert list(frame.columns) == list(psid_worker_status.COLUMNS)
    assert not frame.isin([987]).any().any()


def test_code_meanings_cover_the_registered_codes():
    statuses = set(psid_worker_status.STATUSES)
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
            assert set(psid_worker_status.WORKED_SINCE_STATUSES) <= set(worked)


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
