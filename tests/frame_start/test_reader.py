"""Example tests of the frame reader: each error path and each link count.

Every file here is an invented frame. The property tests of the package's
ten invariants are in ``test_reader_properties.py``.
"""

from __future__ import annotations

import ast
import importlib
import math
import os
import re
import sys
import threading
from pathlib import Path
from types import MappingProxyType

import h5py
import numpy as np
import pandas as pd
import pytest

import populace_dynamics.frame_start as frame_start
from populace_dynamics.frame_start import (
    FrameLinkError,
    FrameReadError,
    FrameValueError,
    MissingFrameColumn,
    RealFrameRefused,
    UnregisteredEntryPoint,
    columns,
    entry_point_token,
    frame_structure,
    invented,
    kish_effective_n,
    observed_prior_year_wage,
    pin,
    read_frame,
    reader,
)

from ._helpers import (
    HOUSEHOLD_FIELDS,
    RELEASE_DTYPES,
    household_table,
    households_for,
    person_table,
    read_rows,
    required_person_fields,
    sha256_of,
    with_dtype,
    without_field,
    write_tables,
)
from .conftest import BARRED_MODULES

ENTITY_GROUPS = (
    "family",
    "household",
    "marital_unit",
    "person",
    "spm_unit",
    "tax_unit",
)


@pytest.fixture
def invented_path(tmp_path):
    path = tmp_path / "invented.h5"
    invented.write_invented_frame(path, n_households=40, seed=11)
    return path


@pytest.fixture
def pinned_path(invented_path, monkeypatch):
    """An invented file the reader takes for the pinned release."""
    patched = dict(pin.FRAME_PIN)
    patched["sha256"] = sha256_of(invented_path)
    monkeypatch.setattr(pin, "FRAME_PIN", MappingProxyType(patched))
    return invented_path


def _assert_no_chained_exception(error: BaseException) -> None:
    assert error.__cause__ is None
    assert error.__context__ is None


# --------------------------------------------------------------------------
# The import guard and the package's imports
# --------------------------------------------------------------------------


def test_importing_the_package_loads_neither_barred_module(
    barred_module_guard,
):
    importlib.import_module("populace_dynamics.frame_start")
    assert barred_module_guard in sys.meta_path
    for name in BARRED_MODULES:
        assert name not in sys.modules


def test_guard_refuses_each_barred_name_and_names_the_importer(
    barred_module_guard,
):
    for name in BARRED_MODULES:
        with pytest.raises(ImportError, match=re.escape(__name__)):
            barred_module_guard.find_spec(name)
    assert barred_module_guard.find_spec("json") is None


def test_guard_is_strict_exactly_when_only_this_folder_runs(
    barred_module_guard, pytestconfig
):
    here = Path(__file__).resolve().parent
    invocation_dir = Path(pytestconfig.invocation_params.dir)

    def inside(arg):
        path = Path(arg.split("::", 1)[0])
        if not path.is_absolute():
            path = invocation_dir / path
        return path.resolve().is_relative_to(here)

    args = list(pytestconfig.args)
    expected = bool(args) and all(inside(arg) for arg in args)
    assert barred_module_guard.strict is expected


def test_guard_outside_frame_start_refuses_only_in_strict_mode(
    barred_module_guard,
):
    # A thread starts with a stack that holds no frame-start frame, and the
    # function it runs lives, by its compiled file name, outside this
    # folder. It only asks the finder; nothing is imported.
    namespace = {"__name__": "elsewhere"}
    source = (
        "def ask(result, guard, name):\n"
        "    try:\n"
        "        result['spec'] = guard.find_spec(name)\n"
        "    except ImportError as error:\n"
        "        result['error'] = str(error)\n"
    )
    exec(compile(source, "/nonexistent/elsewhere.py", "exec"), namespace)
    name = sorted(BARRED_MODULES)[0]

    def outcome(strict):
        result = {}
        before = barred_module_guard.strict
        barred_module_guard.strict = strict
        try:
            thread = threading.Thread(
                target=namespace["ask"],
                args=(result, barred_module_guard, name),
            )
            thread.start()
            thread.join()
        finally:
            barred_module_guard.strict = before
        return result

    assert outcome(strict=False) == {"spec": None}
    refused = outcome(strict=True)
    assert "elsewhere" in refused["error"]


def _imports(tree: ast.AST):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node, alias.name, 0
        elif isinstance(node, ast.ImportFrom):
            yield node, node.module or "", node.level


def _module_level(tree: ast.Module):
    """Statements outside every function and class body."""
    stack = list(tree.body)
    while stack:
        node = stack.pop()
        if isinstance(
            node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
        ):
            continue
        yield node
        stack.extend(ast.iter_child_nodes(node))


def test_package_imports_h5py_only_inside_functions_and_nothing_else():
    allowed = {"numpy", "pandas", "h5py", "populace_dynamics"}
    folder = Path(frame_start.__file__).parent
    sources = sorted(folder.glob("*.py"))
    assert {p.name for p in sources} >= {
        "__init__.py",
        "pin.py",
        "reader.py",
        "invented.py",
    }
    for source in sources:
        tree = ast.parse(source.read_text(encoding="utf-8"))
        for _, module, level in _imports(tree):
            if level:
                continue
            top = module.split(".")[0]
            assert top in allowed or top in sys.stdlib_module_names, (
                source.name,
                module,
            )
        top_level = {
            module.split(".")[0]
            for node in _module_level(tree)
            if isinstance(node, (ast.Import, ast.ImportFrom))
            for _, module, level in _imports(node)
            if not level
        }
        assert "h5py" not in top_level, source.name


# --------------------------------------------------------------------------
# The pin and the entry points
# --------------------------------------------------------------------------


def test_frame_pin_names_the_release():
    assert dict(pin.FRAME_PIN) == {
        "hf_repo": "policyengine/populace-us",
        "hf_repo_type": "dataset",
        "tag": "populace-us-2024-spm-20260915",
        "file": "populace_us_2024.h5",
        "size_bytes": 826_917_837,
        "sha256": (
            "6496cc4393d4d3c6574f76eca231de58"
            "98c803b9067645591fd5c4d3e65aee84"
        ),
        "start_year": 2024,
    }
    assert frame_start.START_YEAR == 2024
    with pytest.raises(TypeError):
        pin.FRAME_PIN["tag"] = "another"


def test_registered_entry_points_start_empty():
    assert isinstance(reader.REGISTERED_ENTRY_POINTS, frozenset)
    assert reader.REGISTERED_ENTRY_POINTS == frozenset()


@pytest.mark.parametrize("name", ["", "a-run", "registered", None, 7])
def test_entry_point_token_raises_for_an_unregistered_name(name):
    with pytest.raises(UnregisteredEntryPoint):
        entry_point_token(name)


def test_entry_point_token_for_a_registered_name(monkeypatch):
    monkeypatch.setattr(
        reader, "REGISTERED_ENTRY_POINTS", frozenset({"a-run"})
    )
    token = entry_point_token("a-run")
    assert isinstance(token, str) and token
    assert entry_point_token("a-run") == token
    with pytest.raises(UnregisteredEntryPoint):
        entry_point_token("another-run")


def test_pinned_frame_refuses_without_a_token(pinned_path):
    with pytest.raises(RealFrameRefused) as caught:
        read_frame(pinned_path)
    assert isinstance(caught.value, PermissionError)


@pytest.mark.parametrize("token", ["", "wrong", "0" * 64, b"bytes", 7])
def test_pinned_frame_refuses_a_wrong_token(pinned_path, token, monkeypatch):
    with pytest.raises(RealFrameRefused):
        read_frame(pinned_path, token=token)
    # Still refused while a name is registered.
    monkeypatch.setattr(
        reader, "REGISTERED_ENTRY_POINTS", frozenset({"a-run"})
    )
    with pytest.raises(RealFrameRefused):
        read_frame(pinned_path, token=token)


def test_pinned_frame_refuses_an_unregistered_names_token(
    pinned_path, monkeypatch
):
    monkeypatch.setattr(
        reader, "REGISTERED_ENTRY_POINTS", frozenset({"a-run"})
    )
    token = entry_point_token("a-run")
    monkeypatch.setattr(reader, "REGISTERED_ENTRY_POINTS", frozenset())
    with pytest.raises(RealFrameRefused):
        read_frame(pinned_path, token=token)
    # The token another name would have, had it been registered.
    with pytest.raises(RealFrameRefused):
        read_frame(pinned_path, token=reader._token_for("another-run"))


def test_pinned_frame_reads_with_a_registered_token(pinned_path, monkeypatch):
    monkeypatch.setattr(
        reader, "REGISTERED_ENTRY_POINTS", frozenset({"a-run"})
    )
    frame = read_frame(pinned_path, token=entry_point_token("a-run"))
    assert frame.provenance["matches_pin"] is True
    assert frame.provenance["entry_point"] == "a-run"
    assert len(frame.persons) > 0


def test_frame_structure_runs_on_the_pinned_frame_with_no_token(pinned_path):
    structure = frame_structure(pinned_path)
    assert structure.tables["person"].rows > 0


def test_other_files_read_without_a_token(invented_path):
    frame = read_frame(invented_path)
    assert frame.provenance["matches_pin"] is False
    assert frame.provenance["entry_point"] is None


def test_the_hash_is_recomputed_when_a_file_is_rewritten(tmp_path):
    path = tmp_path / "frame.h5"
    invented.write_invented_frame(path, n_households=5, seed=1)
    first = reader.frame_sha256(path)
    assert first == sha256_of(path)
    invented.write_invented_frame(path, n_households=6, seed=2)
    assert reader.frame_sha256(path) == sha256_of(path) != first


# --------------------------------------------------------------------------
# Structure, from metadata alone
# --------------------------------------------------------------------------


def test_frame_structure_reports_the_layout(invented_path):
    structure = frame_structure(invented_path)
    assert structure.file_name == "invented.h5"
    assert structure.entities == ENTITY_GROUPS
    assert "_time_period" in structure.tables
    person = structure.tables["person"]
    assert person.field_names[0] == "index"
    for field in required_person_fields():
        assert person.dtypes[field] == RELEASE_DTYPES[field]
    household = structure.tables["household"]
    assert household.field_names == ("index",) + HOUSEHOLD_FIELDS
    with h5py.File(invented_path, "r") as handle:
        assert person.rows == handle["person/table"].shape[0]


def test_frame_structure_reads_no_dataset_value(invented_path, monkeypatch):
    def refuse(self, *args, **kwargs):
        raise AssertionError("frame_structure read a dataset value")

    monkeypatch.setattr(h5py.Dataset, "__getitem__", refuse)
    monkeypatch.setattr(h5py.Dataset, "read_direct", refuse)
    structure = frame_structure(invented_path)
    assert structure.tables["household"].rows == 40


def test_frame_structure_raises_on_a_file_that_is_not_hdf5(tmp_path):
    path = tmp_path / "frame.h5"
    path.write_bytes(b"not an HDF5 file 98764")
    with pytest.raises(FrameReadError) as caught:
        frame_structure(path)
    assert not re.search(r"\d", str(caught.value).replace("HDF5", "HDF"))
    _assert_no_chained_exception(caught.value)


# --------------------------------------------------------------------------
# The writer of invented frames
# --------------------------------------------------------------------------


def test_invented_file_has_its_label_groups_and_index(invented_path):
    with h5py.File(invented_path, "r") as handle:
        assert handle.attrs["label"] == "INVENTED DATA - NOT THE US"
        assert sorted(handle.keys()) == sorted(
            ENTITY_GROUPS + ("_time_period",)
        )
        for name in handle:
            assert handle[name]["table"].dtype.names[0] == "index"


def test_invented_frames_use_the_release_dtypes():
    tables = invented.draw_invented_frame(n_households=3, seed=0)
    person = tables["person"].dtype
    for field in required_person_fields():
        assert person.fields[field][0].str == RELEASE_DTYPES[field], field
    household = tables["household"].dtype
    for field in HOUSEHOLD_FIELDS:
        assert household.fields[field][0].str == RELEASE_DTYPES[field]


def test_invented_frames_draw_every_kind_of_person():
    tables = invented.draw_invented_frame(n_households=300, seed=7)
    person = tables["person"]
    sizes = pd.Series(person["person_household_id"]).value_counts()
    assert set(sizes) == {1, 2, 3, 4, 5, 6}
    channel = person["person_support_channel"]
    assert set(channel.tolist()) == {b"asec", b"puf_tax_detail"}
    clones = person["person_support_clone_index"][channel == b"puf_tax_detail"]
    assert clones.min() >= 1
    assert set(person["source_year"].tolist()) == {2022, 2023, 2024}
    ages = person["age"]
    assert {80.0, 85.0} <= set(ages.tolist())
    assert (ages < 18).any() and ((ages >= 18) & (ages < 80)).any()
    assert (person["A_SPOUSE"] > 0).any()
    single_adults = (ages >= 18) & (person["A_MARITL"] != 1)
    assert single_adults.any()
    wages = person["employment_income_before_lsr"]
    assert (wages > 0).any() and (wages == 0).any()
    benefits = person["social_security_retirement"]
    assert (benefits > 0).any() and (benefits == 0).any()


def test_invented_frames_are_seeded():
    first = invented.draw_invented_frame(n_households=20, seed=3)
    again = invented.draw_invented_frame(n_households=20, seed=3)
    other = invented.draw_invented_frame(n_households=20, seed=4)
    for name in first:
        assert np.array_equal(first[name], again[name])
    assert not np.array_equal(first["person"], other["person"])


def test_optional_columns_change_no_other_value():
    plain = invented.draw_invented_frame(n_households=30, seed=5)
    full = invented.draw_invented_frame(
        n_households=30,
        seed=5,
        optional_columns=columns.OPTIONAL_PERSON_FIELD_NAMES,
    )
    for field in plain["person"].dtype.names:
        assert np.array_equal(plain["person"][field], full["person"][field])
    for field in columns.OPTIONAL_PERSON_FIELD_NAMES:
        assert field in full["person"].dtype.names
        assert field not in plain["person"].dtype.names


@pytest.mark.parametrize(
    "options",
    [
        {"n_households": -1, "seed": 0},
        {"n_households": 1.5, "seed": 0},
        {"n_households": 2, "seed": 0, "optional_columns": ["income"]},
        {"n_households": 2, "seed": 0, "link_noise": 2.0},
    ],
)
def test_invented_writer_rejects_bad_options(options):
    with pytest.raises(ValueError):
        invented.draw_invented_frame(**options)


def test_write_frame_tables_rejects_a_table_that_is_not_records(tmp_path):
    with pytest.raises(ValueError):
        invented.write_frame_tables(
            tmp_path / "frame.h5", {"person": np.arange(3)}
        )


# --------------------------------------------------------------------------
# Missing columns, wrong dtypes and broken files
# --------------------------------------------------------------------------


@pytest.mark.parametrize("field", required_person_fields())
def test_a_missing_person_column_raises_with_its_name(tmp_path, field):
    person = without_field(person_table([{}]), field)
    write_tables(tmp_path / "frame.h5", person, household_table([1], [5.0]))
    with pytest.raises(MissingFrameColumn) as caught:
        read_frame(tmp_path / "frame.h5")
    assert caught.value.column == field
    assert caught.value.entity == "person"
    assert field in str(caught.value)


@pytest.mark.parametrize("field", HOUSEHOLD_FIELDS)
def test_a_missing_household_column_raises_with_its_name(tmp_path, field):
    person = person_table([{}])
    household = without_field(households_for(person), field)
    write_tables(tmp_path / "frame.h5", person, household)
    with pytest.raises(MissingFrameColumn) as caught:
        read_frame(tmp_path / "frame.h5")
    assert caught.value.column == field
    assert caught.value.entity == "household"


@pytest.mark.parametrize(
    ("entity", "field", "dtype"),
    [
        ("person", "A_MARITL", "<f8"),
        ("person", "person_id", "<f8"),
        ("person", "is_female", "<f8"),
        ("person", "person_support_channel", "<i8"),
        ("person", "age", "|S4"),
        ("person", "WSAL_VAL", "|S8"),
        ("person", "PEDISEYE", ("<i8", (2,))),
        ("household", "household_weight", "|S8"),
        ("household", "household_id", "<f8"),
    ],
)
def test_a_column_of_the_wrong_dtype_raises_with_its_name(
    tmp_path, entity, field, dtype
):
    person = person_table([{}])
    household = households_for(person)
    if entity == "person":
        person = with_dtype(person, field, dtype)
    else:
        household = with_dtype(household, field, dtype)
    write_tables(tmp_path / "frame.h5", person, household)
    with pytest.raises(FrameReadError) as caught:
        read_frame(tmp_path / "frame.h5")
    assert caught.value.column == field
    assert field in str(caught.value)
    assert "stored as" in str(caught.value)


def test_a_file_that_is_not_hdf5_raises(tmp_path):
    path = tmp_path / "frame.h5"
    path.write_bytes(b"not an HDF5 file")
    with pytest.raises(FrameReadError) as caught:
        read_frame(path)
    _assert_no_chained_exception(caught.value)


@pytest.mark.parametrize("entity", ["person", "household"])
def test_a_missing_entity_group_raises(tmp_path, entity):
    person = person_table([{}])
    tables = {"person": person, "household": households_for(person)}
    del tables[entity]
    invented.write_frame_tables(tmp_path / "frame.h5", tables)
    with pytest.raises(FrameReadError) as caught:
        read_frame(tmp_path / "frame.h5")
    assert caught.value.entity == entity


def test_an_entity_table_that_is_not_records_raises(tmp_path):
    path = tmp_path / "frame.h5"
    person = person_table([{}])
    with h5py.File(path, "w") as handle:
        handle.create_group("person").create_dataset("table", data=[1, 2])
        handle.create_group("household").create_dataset(
            "table", data=households_for(person)
        )
    with pytest.raises(FrameReadError) as caught:
        read_frame(path)
    assert caught.value.entity == "person"


def test_a_two_dimensional_entity_table_raises(tmp_path):
    path = tmp_path / "frame.h5"
    person = person_table([{}, {"person_id": 9}])
    with h5py.File(path, "w") as handle:
        handle.create_group("person").create_dataset(
            "table", data=person.reshape(1, 2)
        )
        handle.create_group("household").create_dataset(
            "table", data=households_for(person)
        )
    with pytest.raises(FrameReadError) as caught:
        read_frame(path)
    assert caught.value.entity == "person"


def test_a_library_error_at_the_read_becomes_a_frame_read_error(
    invented_path, monkeypatch
):
    def broken(self, *args, **kwargs):
        raise ValueError("cell 98765 could not be decoded")

    monkeypatch.setattr(h5py.Dataset, "__getitem__", broken)
    with pytest.raises(FrameReadError) as caught:
        read_frame(invented_path)
    message = str(caught.value)
    assert caught.value.entity == "person"
    assert caught.value.column == required_person_fields()[0]
    assert caught.value.column in message
    assert not re.search(r"\d", message)
    _assert_no_chained_exception(caught.value)


def test_a_file_that_changes_while_it_is_read_raises(
    invented_path, monkeypatch
):
    real = reader._stat_key
    calls = []

    def moving(path):
        calls.append(path)
        key = real(path)
        return key if len(calls) == 1 else key[:-1] + (key[-1] + 1,)

    reader._HASH_CACHE.clear()
    monkeypatch.setattr(reader, "_stat_key", moving)
    with pytest.raises(FrameReadError, match="changed"):
        read_frame(invented_path)


# --------------------------------------------------------------------------
# Values the reader refuses, reported as counts
# --------------------------------------------------------------------------


def test_an_unknown_marital_code_is_reported_as_a_count(tmp_path):
    rows = [{"A_MARITL": 0}, {"A_MARITL": 8}, {}, {"A_MARITL": 98765432}]
    rows = [dict(row, person_id=10 + k) for k, row in enumerate(rows)]
    with pytest.raises(FrameValueError) as caught:
        read_rows(tmp_path, rows)
    assert str(caught.value) == (
        "3 rows hold an unknown A_MARITL code in the person table"
    )
    assert caught.value.count == 3
    assert caught.value.column == "A_MARITL"


@pytest.mark.parametrize(
    "age", [81.0, 84.0, 86.0, 90.0, -1.0, 79.5, math.nan, math.inf]
)
def test_an_age_outside_the_codes_raises(tmp_path, age):
    with pytest.raises(FrameValueError) as caught:
        read_rows(tmp_path, [{"age": age}])
    assert caught.value.column == "age"
    assert str(caught.value) == (
        "1 row holds an age outside the frame's age codes in the person "
        "table"
    )


def test_age_codes(tmp_path):
    ages = [0.0, 1.0, 79.0, 80.0, 85.0]
    rows = [{"person_id": k, "age": age} for k, age in enumerate(ages)]
    persons = read_rows(tmp_path, rows).persons
    assert persons["age"].tolist() == ages
    assert persons["age_top_code"].tolist() == [
        "none",
        "none",
        "none",
        "80_84",
        "85_plus",
    ]


def test_an_unknown_support_channel_raises(tmp_path):
    with pytest.raises(FrameValueError) as caught:
        read_rows(tmp_path, [{"person_support_channel": b"other"}])
    assert caught.value.column == "person_support_channel"
    assert caught.value.count == 1


def test_an_unknown_educational_attainment_raises(tmp_path):
    rows = [{"cps_educational_attainment": b"some_school"}]
    with pytest.raises(FrameValueError) as caught:
        read_rows(tmp_path, rows, optional=["cps_educational_attainment"])
    assert caught.value.column == "cps_educational_attainment"


@pytest.mark.parametrize(
    "field", ["is_female", "previous_year_income_available", "is_disabled"]
)
def test_a_flag_that_is_not_zero_or_one_raises(tmp_path, field):
    with pytest.raises(FrameValueError) as caught:
        read_rows(tmp_path, [{field: 2}])
    assert caught.value.column == field


def test_a_repeated_person_id_raises(tmp_path):
    rows = [{"person_id": 4}, {"person_id": 4}, {"person_id": 5}]
    with pytest.raises(FrameValueError) as caught:
        read_rows(tmp_path, rows)
    assert caught.value.column == "person_id"
    assert caught.value.count == 2


def test_a_repeated_household_id_raises(tmp_path):
    with pytest.raises(FrameValueError) as caught:
        read_rows(
            tmp_path, [{}], household=household_table([1, 1], [5.0, 6.0])
        )
    assert caught.value.column == "household_id"


@pytest.mark.parametrize("weight", [-1.0, math.nan, math.inf])
def test_a_bad_household_weight_raises(tmp_path, weight):
    with pytest.raises(FrameValueError) as caught:
        read_rows(tmp_path, [{}], household=household_table([1], [weight]))
    assert caught.value.column == "household_weight"


def test_a_person_without_a_household_row_raises(tmp_path):
    with pytest.raises(FrameValueError) as caught:
        read_rows(
            tmp_path,
            [{"person_household_id": 2}],
            household=household_table([1], [5.0]),
        )
    assert caught.value.column == "person_household_id"


def test_text_that_is_not_ascii_raises(tmp_path):
    rows = [{"person_support_channel": b"\xffasec"}]
    with pytest.raises(FrameReadError) as caught:
        read_rows(tmp_path, rows)
    assert caught.value.column == "person_support_channel"
    _assert_no_chained_exception(caught.value)


def test_an_unsigned_id_too_large_for_int64_raises(tmp_path):
    person = with_dtype(person_table([{}]), "person_id", "<u8", [2**63 + 5])
    write_tables(tmp_path / "frame.h5", person)
    with pytest.raises(FrameValueError) as caught:
        read_frame(tmp_path / "frame.h5")
    assert caught.value.column == "person_id"
    assert not re.search(r"[02-9]", str(caught.value))


@pytest.mark.parametrize(
    ("field", "sentinel"),
    [
        ("A_MARITL", 98765432),
        ("age", 98765432.0),
        ("is_female", 9),
        ("person_support_channel", b"98765432"),
    ],
)
def test_value_errors_carry_no_digit_of_the_cell(tmp_path, field, sentinel):
    with pytest.raises(FrameReadError) as caught:
        read_rows(tmp_path, [{field: sentinel}])
    text = str(caught.value) + repr(caught.value.args)
    assert field in text
    digits = set(re.sub(r"\D", "", str(sentinel)))
    assert not digits & set(text)
    _assert_no_chained_exception(caught.value)


# --------------------------------------------------------------------------
# Columns and provenance
# --------------------------------------------------------------------------


def test_the_person_and_household_columns(invented_path):
    frame = read_frame(invented_path)
    assert tuple(frame.persons.columns) == columns.PERSON_COLUMNS
    assert tuple(frame.households.columns) == columns.HOUSEHOLD_COLUMNS
    assert frame.provenance["optional_columns_present"] == ()


def test_derived_columns(tmp_path):
    rows = [
        {
            "person_id": 20 + code,
            "A_MARITL": code,
            "A_LINENO": code,
            "WKSWORK": code,
            "HRSWK": 40,
            "source_person_id": b"INV2022000000000000042",
            "person_support_channel": (
                b"puf_tax_detail" if code % 2 else b"asec"
            ),
        }
        for code in range(1, 8)
    ]
    frame = read_rows(tmp_path, rows, household=household_table([1], [12.5]))
    persons = frame.persons
    assert persons["marital_group"].tolist() == [
        "married",
        "married",
        "married",
        "widowed",
        "divorced_or_separated",
        "divorced_or_separated",
        "never_married",
    ]
    assert persons["cps_marital_code"].tolist() == list(range(1, 8))
    assert persons["annual_hours"].tolist() == [40 * k for k in range(1, 8)]
    assert (
        persons["source_person_id"].tolist() == ["INV2022000000000000042"] * 7
    )
    assert persons["support_channel"].tolist() == [
        "puf_tax_detail" if k % 2 else "asec" for k in range(1, 8)
    ]
    assert persons["person_weight"].tolist() == [12.5] * 7


@pytest.mark.parametrize(
    "optional",
    [
        (),
        ("A_HGA",),
        ("cps_educational_attainment", "A_HGA"),
        columns.OPTIONAL_PERSON_FIELD_NAMES,
    ],
)
def test_optional_columns_are_read_and_recorded(tmp_path, optional):
    path = tmp_path / "frame.h5"
    invented.write_invented_frame(
        path, n_households=10, seed=2, optional_columns=optional
    )
    frame = read_frame(path)
    expected = tuple(
        name
        for name in columns.OPTIONAL_PERSON_FIELD_NAMES
        if name in optional
    )
    assert frame.provenance["optional_columns_present"] == expected
    assert tuple(frame.persons.columns) == columns.PERSON_COLUMNS + expected
    assert frame.provenance["fields_read"]["person"] == (
        columns.REQUIRED_PERSON_FIELD_NAMES + expected
    )


def test_provenance(invented_path):
    frame = read_frame(invented_path)
    provenance = frame.provenance
    assert provenance["file_name"] == "invented.h5"
    assert os.sep not in provenance["file_name"]
    assert provenance["file_size"] == os.path.getsize(invented_path)
    assert provenance["sha256"] == sha256_of(invented_path)
    assert provenance["row_counts"] == {
        "person": len(frame.persons),
        "household": len(frame.households),
    }
    assert provenance["fields_read"]["household"] == HOUSEHOLD_FIELDS
    assert tuple(provenance["spouse_links"]) == columns.SPOUSE_LINK_COUNTS
    with pytest.raises(TypeError):
        provenance["sha256"] = "x"


# --------------------------------------------------------------------------
# Spouse links: one example per count
# --------------------------------------------------------------------------


def _couple(household, first_id, unit, *, lines=(1, 2), spouses=(2, 1)):
    return [
        {
            "person_id": first_id + k,
            "person_household_id": household,
            "person_marital_unit_id": unit,
            "A_LINENO": lines[k],
            "A_SPOUSE": spouses[k],
            "A_MARITL": 1,
        }
        for k in range(2)
    ]


def _links(frame):
    return dict(frame.provenance["spouse_links"])


def _spouses(frame):
    persons = frame.persons.set_index("person_id")
    return {
        int(k): (None if pd.isna(v) else int(v))
        for k, v in persons["spouse_person_id"].items()
    }


def _partners(frame):
    persons = frame.persons.set_index("person_id")
    return {
        int(k): (None if pd.isna(v) else int(v))
        for k, v in persons["marital_unit_partner_id"].items()
    }


def test_a_reciprocal_couple_is_kept(tmp_path):
    frame = read_rows(tmp_path, _couple(1, 100, 10))
    assert _links(frame) == {
        "line_number_spouse": 2,
        "kept": 2,
        "dropped_no_unique_match": 0,
        "dropped_not_reciprocal": 0,
        "kept_split_marital_units": 0,
        "marital_partner_without_line_link": 0,
    }
    assert _spouses(frame) == {100: 101, 101: 100}
    assert _partners(frame) == {100: 101, 101: 100}


def test_a_link_to_a_line_no_one_holds_is_dropped(tmp_path):
    rows = [{"person_id": 1, "A_LINENO": 1, "A_SPOUSE": 3}]
    frame = read_rows(tmp_path, rows)
    links = _links(frame)
    assert links["line_number_spouse"] == 1
    assert links["dropped_no_unique_match"] == 1
    assert links["kept"] == 0
    assert _spouses(frame) == {1: None}


def test_a_link_to_a_line_two_people_hold_is_dropped(tmp_path):
    rows = _couple(1, 100, 10) + [
        {
            "person_id": 102,
            "A_LINENO": 2,
            "A_SPOUSE": 0,
            "person_marital_unit_id": 11,
        }
    ]
    frame = read_rows(tmp_path, rows)
    links = _links(frame)
    # Person 100 finds two people on line 2 and is dropped. Person 101 finds
    # person 100, whose own link was dropped, so it doesn't point back.
    assert links["line_number_spouse"] == 2
    assert links["dropped_no_unique_match"] == 1
    assert links["dropped_not_reciprocal"] == 1
    assert links["kept"] == 0
    assert links["marital_partner_without_line_link"] == 2
    assert _spouses(frame) == {100: None, 101: None, 102: None}


def test_a_link_to_ones_own_line_is_dropped(tmp_path):
    rows = [{"person_id": 1, "A_LINENO": 1, "A_SPOUSE": 1}]
    frame = read_rows(tmp_path, rows)
    assert _links(frame)["dropped_no_unique_match"] == 1
    assert _spouses(frame) == {1: None}


def test_a_link_that_does_not_point_back_is_dropped(tmp_path):
    rows = _couple(1, 100, 10, spouses=(2, 0))
    frame = read_rows(tmp_path, rows)
    links = _links(frame)
    assert links["line_number_spouse"] == 1
    assert links["dropped_not_reciprocal"] == 1
    assert links["kept"] == 0
    assert _spouses(frame) == {100: None, 101: None}


def test_a_link_that_points_at_a_third_person_is_dropped(tmp_path):
    rows = [
        {"person_id": 1, "A_LINENO": 1, "A_SPOUSE": 2},
        {"person_id": 2, "A_LINENO": 2, "A_SPOUSE": 3},
        {"person_id": 3, "A_LINENO": 3, "A_SPOUSE": 2},
    ]
    frame = read_rows(tmp_path, rows)
    links = _links(frame)
    assert links["kept"] == 2
    assert links["dropped_not_reciprocal"] == 1
    assert _spouses(frame) == {1: None, 2: 3, 3: 2}


def test_links_stay_inside_a_household(tmp_path):
    rows = [
        {"person_id": 1, "person_household_id": 1, "A_SPOUSE": 2},
        {"person_id": 2, "person_household_id": 2, "A_SPOUSE": 0},
        {"person_id": 3, "person_household_id": 2, "A_LINENO": 2},
    ]
    frame = read_rows(tmp_path, rows)
    assert _links(frame)["dropped_no_unique_match"] == 1
    assert _spouses(frame)[1] is None


def test_a_kept_couple_in_two_marital_units_is_counted(tmp_path):
    rows = _couple(1, 100, 10)
    rows[1]["person_marital_unit_id"] = 11
    frame = read_rows(tmp_path, rows)
    links = _links(frame)
    assert links["kept"] == 2
    assert links["kept_split_marital_units"] == 2
    assert _partners(frame) == {100: None, 101: None}


def test_a_marital_unit_pair_without_a_line_link_is_counted(tmp_path):
    rows = [
        {"person_id": 1, "A_LINENO": 1, "person_marital_unit_id": 9},
        {"person_id": 2, "A_LINENO": 2, "person_marital_unit_id": 9},
    ]
    frame = read_rows(tmp_path, rows)
    links = _links(frame)
    assert links["line_number_spouse"] == 0
    assert links["marital_partner_without_line_link"] == 2
    assert _partners(frame) == {1: 2, 2: 1}
    assert _spouses(frame) == {1: None, 2: None}


def test_a_marital_unit_of_three_has_no_partners(tmp_path):
    rows = [
        {"person_id": k, "A_LINENO": k, "person_marital_unit_id": 9}
        for k in (1, 2, 3)
    ]
    frame = read_rows(tmp_path, rows)
    assert _partners(frame) == {1: None, 2: None, 3: None}
    assert _links(frame)["marital_partner_without_line_link"] == 0


def test_strict_raises_when_the_two_views_disagree(tmp_path):
    rows = _couple(1, 100, 10, spouses=(2, 0))
    with pytest.raises(FrameLinkError) as caught:
        read_rows(tmp_path, rows, strict=True)
    assert caught.value.counts["dropped_not_reciprocal"] == 1
    # Without strict the same file reads, and only counts.
    assert _links(read_rows(tmp_path, rows))["dropped_not_reciprocal"] == 1


def test_strict_reads_a_frame_whose_views_agree(tmp_path):
    rows = _couple(1, 100, 10) + [
        {"person_id": 1, "person_household_id": 2, "A_LINENO": 1}
    ]
    frame = read_rows(tmp_path, rows, strict=True)
    assert _links(frame)["kept"] == 2


# --------------------------------------------------------------------------
# The prior-year wage and Kish's effective sample size
# --------------------------------------------------------------------------


def test_the_prior_year_wage_needs_its_column(invented_path):
    with pytest.raises(MissingFrameColumn) as caught:
        observed_prior_year_wage(read_frame(invented_path))
    assert caught.value.column == "cps_employment_income_last_year"


def test_the_prior_year_wage_is_observed_only_on_flagged_asec_rows(tmp_path):
    rows = [
        {
            "person_support_channel": channel,
            "previous_year_income_available": f,
        }
        for channel in (b"asec", b"puf_tax_detail")
        for f in (1, 0)
    ]
    for k, row in enumerate(rows):
        row.update(person_id=k, cps_employment_income_last_year=1_000.0 + k)
    frame = read_rows(
        tmp_path, rows, optional=["cps_employment_income_last_year"]
    )
    wage = observed_prior_year_wage(frame)
    assert wage.iloc[0] == 1_000.0
    assert wage.iloc[1:].isna().all()
    assert wage.index.equals(frame.persons.index)


def test_a_non_finite_observed_prior_year_wage_raises(tmp_path):
    rows = [
        {
            "previous_year_income_available": 1,
            "cps_employment_income_last_year": math.nan,
        }
    ]
    frame = read_rows(
        tmp_path, rows, optional=["cps_employment_income_last_year"]
    )
    with pytest.raises(FrameValueError):
        observed_prior_year_wage(frame)


@pytest.mark.parametrize(
    ("weights", "expected"),
    [([1, 1, 1, 1], 4.0), ([2, 2], 2.0), ([1, 3], 1.6), ([0, 5], 1.0)],
)
def test_kish_effective_n(weights, expected):
    assert kish_effective_n(weights) == pytest.approx(expected)
    assert kish_effective_n(np.asarray(weights)) == pytest.approx(expected)


@pytest.mark.parametrize(
    "weights",
    [[], [-98765.0, 2.0], [math.nan], [math.inf, 1.0], [0, 0], [[1, 2]]],
)
def test_kish_effective_n_rejects_bad_weights(weights):
    with pytest.raises(ValueError) as caught:
        kish_effective_n(weights)
    assert not re.search(r"\d", str(caught.value))
    _assert_no_chained_exception(caught.value)


def test_kish_effective_n_rejects_values_that_are_not_numbers():
    with pytest.raises(ValueError) as caught:
        kish_effective_n(["9876x"])
    assert not re.search(r"\d", str(caught.value))
    _assert_no_chained_exception(caught.value)
