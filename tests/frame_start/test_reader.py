"""Example tests of the frame reader: each error path and each link count.

Every file here is an invented frame. The property tests of the package's
ten invariants are in ``test_reader_properties.py``.
"""

from __future__ import annotations

import ast
import importlib
import importlib.util
import math
import os
import re
import sys
import threading
from fractions import Fraction
from itertools import combinations
from pathlib import Path
from types import MappingProxyType
from unittest.mock import patch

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
from .conftest import BARRED_MODULES, check_imports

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
    assert barred_module_guard in sys.meta_path
    check_imports(frame_start.__name__, invented.__name__)


@pytest.mark.parametrize("leaf", ["one", "two"])
@pytest.mark.parametrize(
    "kind", ["unrelated", "direct", "transitive", "swallowed"]
)
def test_import_guard_with_preloaded_modules(
    tmp_path, monkeypatch, leaf, kind
):
    root = tmp_path / "_invented_frame_guard"
    nested = root / "nested"
    nested.mkdir(parents=True)
    for folder in (root, nested):
        (folder / "__init__.py").touch()
    barred = {f"{root.name}.nested.{name}" for name in ("one", "two")}
    for name in ("one", "two"):
        (nested / f"{name}.py").touch()

    statement = f"from .nested import {leaf}"
    (root / "helper.py").write_text(statement)
    code = {
        "unrelated": "",
        "direct": statement,
        "transitive": "from . import helper",
        "swallowed": f"try:\n    {statement}\nexcept ImportError:\n    pass",
    }
    (root / "reader.py").write_text(code[kind])
    monkeypatch.syspath_prepend(str(tmp_path))
    package = f"{root.name}.reader"
    with patch.dict(sys.modules):
        # Simulate an earlier collection, including a cached intermediary.
        for name in (*barred, f"{root.name}.helper", package):
            importlib.import_module(name)
        parents = [sys.modules[root.name], sys.modules[f"{root.name}.nested"]]
        attrs = [vars(parent).copy() for parent in parents]
        before = sys.modules.copy()

        if kind == "unrelated":
            check_imports(package, barred=barred)
        else:
            with pytest.raises(ImportError, match=leaf):
                check_imports(package, barred=barred)

        assert sys.modules == before
        assert [vars(parent) for parent in parents] == attrs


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


_LOCAL_MODULES = {
    "populace_dynamics",
    "populace_dynamics.frame_start",
    "populace_dynamics.frame_start.columns",
    "populace_dynamics.frame_start.invented",
    "populace_dynamics.frame_start.pin",
    "populace_dynamics.frame_start.reader",
}


def _imports(node):
    if isinstance(node, ast.Import):
        for alias in node.names:
            yield alias.name
    elif isinstance(node, ast.ImportFrom):
        module = importlib.util.resolve_name(
            "." * node.level + (node.module or ""), frame_start.__name__
        )
        if module in {"populace_dynamics", frame_start.__name__}:
            # A from-import on a package can name a submodule.
            for alias in node.names:
                yield f"{module}.{alias.name}"
        else:
            yield module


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


def _allowed_import(module):
    top = module.split(".")[0]
    return (
        top in sys.stdlib_module_names
        or top in {"numpy", "pandas", "h5py"}
        or module in _LOCAL_MODULES
    )


@pytest.mark.parametrize(
    "statement",
    [
        "import populace_dynamics.other",
        "from populace_dynamics import other",
        "from . import other",
        "from .. import other",
        "from ..other import func",
    ],
)
def test_import_policy_excludes_unlisted_modules(statement):
    (module,) = _imports(ast.parse(statement).body[0])
    assert not _allowed_import(module)


def test_package_imports_h5py_only_inside_functions_and_nothing_else():
    folder = Path(frame_start.__file__).parent
    sources = sorted(folder.glob("*.py"))
    assert {p.name for p in sources} == {
        "__init__.py",
        "columns.py",
        "pin.py",
        "reader.py",
        "invented.py",
    }
    for source in sources:
        tree = ast.parse(source.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            for module in _imports(node):
                assert _allowed_import(module), (source.name, module)
        if source.name == "reader.py":
            # Keep the instrumented import in the named-field property
            # as the sole route to h5py in the reader.
            imports = [
                node
                for node in ast.walk(tree)
                if any(
                    module.split(".")[0] == "h5py" for module in _imports(node)
                )
            ]
            helper = next(
                node
                for node in tree.body
                if isinstance(node, ast.FunctionDef)
                and node.name == "_import_h5py"
            )
            assert len(imports) == 1 and imports[0] in helper.body
        for node in _module_level(tree):
            for module in _imports(node):
                assert module.split(".")[0] != "h5py", source.name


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


def test_token_is_bound_to_the_issuing_process(pinned_path, monkeypatch):
    monkeypatch.setattr(
        reader, "REGISTERED_ENTRY_POINTS", frozenset({"a-run"})
    )
    token = entry_point_token("a-run")
    child_pid = os.getpid() + 1
    monkeypatch.setattr(reader.os, "getpid", lambda: child_pid)
    with pytest.raises(RealFrameRefused):
        read_frame(pinned_path, token=token)
    fresh = entry_point_token("a-run")
    assert fresh != token
    assert (
        read_frame(pinned_path, token=fresh).provenance["entry_point"]
        == "a-run"
    )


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


@pytest.mark.parametrize(
    "kind",
    ["group link", "table link", "soft link", "virtual", "external storage"],
)
@pytest.mark.parametrize("read", [read_frame, frame_structure])
def test_indirect_storage_is_rejected_before_any_read(
    tmp_path, pinned_path, monkeypatch, read, kind
):
    path = tmp_path / "wrapper.h5"
    # Keep person local to catch a premature read of the first table.
    with (
        h5py.File(pinned_path, "r") as source,
        h5py.File(path, "w") as wrapper,
    ):
        source.copy("person", wrapper)
        target = source["household/table"]
        if kind == "group link":
            wrapper["household"] = h5py.ExternalLink(
                str(pinned_path), "/household"
            )
        else:
            group = wrapper.create_group("household")
            if kind == "table link":
                group["table"] = h5py.ExternalLink(
                    str(pinned_path), target.name
                )
            elif kind == "soft link":
                source.copy(target, group, name="other")
                group["table"] = h5py.SoftLink("/household/other")
            elif kind == "virtual":
                layout = h5py.VirtualLayout(
                    shape=target.shape, dtype=target.dtype
                )
                layout[:] = h5py.VirtualSource(target)
                group.create_virtual_dataset("table", layout)
            else:
                offset = target.id.get_offset()
                group.create_dataset(
                    "table",
                    shape=target.shape,
                    dtype=target.dtype,
                    external=[(str(pinned_path), offset, target.nbytes)],
                )

    requests = []

    def record(self, *args, **kwargs):
        requests.append(self.name)
        raise AssertionError("unexpected dataset read")

    monkeypatch.setattr(h5py.Dataset, "__getitem__", record)
    monkeypatch.setattr(h5py.Dataset, "read_direct", record)
    with pytest.raises(FrameReadError) as caught:
        read(path)
    assert not requests
    assert caught.value.entity == "household"
    assert str(pinned_path) not in str(caught.value)
    assert pinned_path.name not in str(caught.value)
    assert "other" not in str(caught.value)


def test_symlink_swap_cannot_change_the_hashed_file(
    tmp_path, pinned_path, monkeypatch
):
    original = tmp_path / "original.h5"
    invented.write_invented_frame(original, n_households=3, seed=12)
    link = tmp_path / "input.h5"
    link.symlink_to(original)
    open_hdf5 = h5py.File

    def swap(file, mode):
        link.unlink()
        link.symlink_to(pinned_path)
        try:
            return open_hdf5(file, mode)
        finally:
            link.unlink()
            link.symlink_to(original)

    monkeypatch.setattr(h5py, "File", swap)
    frame = read_frame(link)
    assert frame.provenance["sha256"] == sha256_of(original)
    assert frame.provenance["file_name"] == link.name
    assert len(frame.households) == 3


@pytest.mark.parametrize("restore_mtime", [False, True])
def test_rewrite_before_values_is_detected(
    invented_path, monkeypatch, restore_mtime
):
    original = h5py.File
    requests = []

    def rewrite(file, mode):
        before = invented_path.stat()
        with invented_path.open("r+b") as handle:
            if restore_mtime:
                handle.seek(-1, os.SEEK_END)
                byte = handle.read(1)
                handle.seek(-1, os.SEEK_END)
                handle.write(bytes([byte[0] ^ 1]))
            else:
                handle.seek(0, os.SEEK_END)
                handle.write(b"changed")
        if restore_mtime:
            os.utime(
                invented_path, ns=(before.st_atime_ns, before.st_mtime_ns)
            )
        return original(file, mode)

    def record(*args, **kwargs):
        requests.append(True)
        raise AssertionError("unexpected dataset read")

    monkeypatch.setattr(h5py, "File", rewrite)
    monkeypatch.setattr(h5py.Dataset, "__getitem__", record)
    with pytest.raises(FrameReadError, match="changed"):
        read_frame(invented_path)
    assert not requests


def test_rewrite_after_last_read_is_detected(invented_path, monkeypatch):
    getitem = h5py.Dataset.__getitem__

    def rewrite(table, *args, **kwargs):
        values = getitem(table, *args, **kwargs)
        if table.name == "/household/table":
            with invented_path.open("ab") as handle:
                handle.write(b"changed")
        return values

    monkeypatch.setattr(h5py.Dataset, "__getitem__", rewrite)
    with pytest.raises(FrameReadError, match="changed"):
        read_frame(invented_path)


@pytest.mark.parametrize("read", [read_frame, frame_structure])
def test_null_dataspace_is_named(tmp_path, read):
    path = tmp_path / "null.h5"
    with h5py.File(path, "w") as handle:
        handle.create_group("person").create_dataset(
            "table", dtype=invented.person_dtype()
        )
    with pytest.raises(FrameReadError, match="NULL dataspace") as caught:
        read(path)
    assert caught.value.entity == "person"
    _assert_no_chained_exception(caught.value)


@pytest.mark.parametrize(
    ("function", "library", "operation"),
    [
        (frame_structure, h5py.Group, "get"),
        (read_frame, h5py.Dataset, "__getitem__"),
        (read_frame, pd, "DataFrame"),
        (read_frame, pd, "Index"),
        (read_frame, np, "isin"),
        (kish_effective_n, np, "asarray"),
        (kish_effective_n, np, "sum"),
    ],
)
def test_library_exceptions_are_sanitized(
    invented_path, monkeypatch, function, library, operation
):
    sentinel = "private_cell_98765432"

    def fail(*args, **kwargs):
        raise ValueError(sentinel)

    argument = [1.0] if function is kish_effective_n else invented_path
    with monkeypatch.context() as patch:
        patch.setattr(library, operation, fail)
        with pytest.raises(FrameReadError) as caught:
            function(argument)
    error = caught.value
    _assert_no_chained_exception(error)
    for detail in (
        str(error),
        repr(error),
        error.args,
        getattr(error, "__notes__", ()),
    ):
        assert sentinel not in repr(detail)


@pytest.mark.parametrize("exception", [KeyboardInterrupt, SystemExit])
@pytest.mark.parametrize(
    "function", [frame_structure, read_frame, kish_effective_n]
)
def test_control_flow_exceptions_pass_through(
    invented_path, monkeypatch, function, exception
):
    def interrupt(*args):
        raise exception()

    if function is kish_effective_n:
        monkeypatch.setattr(np, "asarray", interrupt)
    else:
        monkeypatch.setattr(reader, "_import_h5py", interrupt)
    with pytest.raises(exception):
        function(invented_path)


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


@pytest.mark.parametrize("seed", [0, 5, 2**32 - 1])
def test_optional_columns_change_no_other_value(seed):
    optional = columns.OPTIONAL_PERSON_FIELD_NAMES
    full = invented.draw_invented_frame(
        n_households=30, seed=seed, optional_columns=optional
    )
    for size in range(len(optional) + 1):
        for subset in combinations(optional, size):
            tables = invented.draw_invented_frame(
                n_households=30, seed=seed, optional_columns=subset
            )
            assert set(tables["person"].dtype.names) == (
                set(full["person"].dtype.names) - (set(optional) - set(subset))
            )
            for entity, table in tables.items():
                for field in table.dtype.names:
                    np.testing.assert_array_equal(
                        table[field], full[entity][field]
                    )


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


@pytest.mark.parametrize(
    ("field", "column"),
    [
        ("WSAL_VAL", "cps_wage_report"),
        ("SEMP_VAL", "cps_self_employment_report"),
        ("SS_VAL", "cps_social_security_report"),
    ],
)
def test_integer_amounts_must_convert_exactly(tmp_path, field, column):
    limit = 2**53
    accepted = [-limit, -limit + 1, limit - 1, limit]
    frame = read_rows(tmp_path, [{field: value} for value in accepted])
    assert frame.persons[column].tolist() == accepted
    bad = [-limit - 1, 0, limit + 1, -(2**63)]
    with pytest.raises(FrameValueError) as caught:
        read_rows(tmp_path, [{field: value} for value in bad])
    assert caught.value.column == field
    assert caught.value.count == 3
    assert "3 rows" in str(caught.value)
    assert not re.search(r"[0-24-9]", str(caught.value))


def test_unsigned_integer_amount_above_limit_raises(tmp_path):
    person = with_dtype(
        person_table([{}, {}]), "WSAL_VAL", "<u8", [2**53, 2**64 - 1]
    )
    with pytest.raises(FrameValueError) as caught:
        read_frame(write_tables(tmp_path / "frame.h5", person))
    assert caught.value.count == 1


def test_annual_hours_keep_the_signed_cps_product(tmp_path):
    frame = read_rows(tmp_path, [{"WKSWORK": -1, "HRSWK": 40}])
    assert frame.persons["annual_hours"].tolist() == [-40]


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


@pytest.mark.parametrize(
    ("lines", "pointers", "units", "houses", "counts"),
    [
        ([1, 2, 2], [2, 1, 0], [7, 7, 8], [1, 1, 1], (2, 0, 1, 1, 0, 2, 0)),
        ([1], [1], [7], [1], (1, 0, 1, 0, 0, 0, 0)),
        ([1, 2], [2, 1], [7, 8], [1, 2], (2, 0, 2, 0, 0, 0, 0)),
        ([1, 2, 3], [2, 3, 1], [7, 8, 9], [1, 1, 1], (3, 0, 0, 3, 0, 0, 0)),
        ([1, 2, 3], [2, 3, 2], [7, 8, 8], [1, 1, 1], (3, 2, 0, 1, 0, 0, 0)),
        ([1, 2], [2, 1], [7, 8], [1, 1], (2, 2, 0, 0, 2, 0, 0)),
        ([1, 1], [1, 1], [7, 7], [1, 1], (2, 0, 2, 0, 0, 2, 0)),
        ([1, 2, 3], [2, 1, 0], [7, 7, 7], [1, 1, 1], (2, 2, 0, 0, 0, 0, 2)),
    ],
    ids=[
        "repeat",
        "self",
        "cross",
        "cycle",
        "chain",
        "split",
        "ambiguous",
        "triple",
    ],
)
def test_link_counts_and_strict_mode(
    tmp_path, lines, pointers, units, houses, counts
):
    rows = [
        dict(
            A_LINENO=line,
            A_SPOUSE=pointer,
            person_marital_unit_id=unit,
            person_household_id=house,
        )
        for line, pointer, unit, house in zip(
            lines, pointers, units, houses, strict=True
        )
    ]
    frame = read_rows(tmp_path, rows)
    links = _links(frame)
    assert links["kept"] == counts[1]
    assert tuple(links.values()) == counts
    assert any(counts[4:]) == (_spouses(frame) != _partners(frame))
    with pytest.raises(FrameLinkError) as caught:
        read_rows(tmp_path, rows, strict=True)
    assert caught.value.counts["kept_without_marital_partner"] == counts[-1]


def test_a_reciprocal_couple_is_kept(tmp_path):
    frame = read_rows(tmp_path, _couple(1, 100, 10))
    assert _links(frame) == {
        "line_number_spouse": 2,
        "kept": 2,
        "dropped_no_unique_match": 0,
        "dropped_not_reciprocal": 0,
        "kept_split_marital_units": 0,
        "marital_partner_without_line_link": 0,
        "kept_without_marital_partner": 0,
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
    with pytest.raises(FrameReadError) as caught:
        kish_effective_n(weights)
    assert not re.search(r"\d", str(caught.value))
    _assert_no_chained_exception(caught.value)


def test_kish_effective_n_rejects_values_that_are_not_numbers():
    with pytest.raises(FrameReadError) as caught:
        kish_effective_n(["9876x"])
    assert not re.search(r"\d", str(caught.value))
    _assert_no_chained_exception(caught.value)


@pytest.mark.parametrize(
    "scale", [math.ulp(0.0), 1e-200, 1.0, 1e200, sys.float_info.max]
)
def test_kish_at_every_scale(scale):
    for weights in (
        [scale, scale],
        [0, scale, scale / 2, scale / 4, math.ulp(0.0)],
    ):
        exact = list(map(Fraction, weights))
        expected = sum(exact) ** 2 / sum(w * w for w in exact)
        assert math.isclose(
            kish_effective_n(weights), float(expected), rel_tol=1e-14
        )
