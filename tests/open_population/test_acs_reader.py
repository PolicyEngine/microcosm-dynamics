"""Test the ACS reader and weighted totals on invented data only."""

from __future__ import annotations

import ast
import builtins
import csv
import hashlib
import io
import math
import os
import sys
from dataclasses import replace
from inspect import Parameter, signature
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st
from pandas.testing import assert_frame_equal

from populace_dynamics.open_population import acs_reader as reader
from populace_dynamics.open_population.acs_reader import (
    ACS_HOLDOUT_GATES,
    ACS_HOLDOUT_YEARS,
    ACS_YEARS,
    REQUIRED_CONCEPTS,
    AcsYear,
    ConceptMap,
    FiveYearFileRefused,
    HoldoutReadRefused,
    InvalidAcsEstimate,
    InvalidConceptMap,
    InvalidFileKind,
    InvalidReplicateDesign,
    ReplicateDesign,
    ScoringLock,
    UnsupportedAcsYear,
    read_acs_year,
    replicate_variance,
    weighted_total,
    weighted_total_with_variance,
)
from populace_dynamics.open_population.conventions import (
    ConventionSource,
    ConventionStatus,
)
from populace_dynamics.open_population.errors import ControlSourceUnavailable

_INVENTED = ConventionSource("toy map", ConventionStatus.INVENTED)
_FROZEN = ConventionSource("toy lock", ConventionStatus.FROZEN)
_DESIGN = ReplicateDesign(2, 0.375, _INVENTED)
_LOCK = ScoringLock("gate_imm", "a" * 64, _FROZEN)
_COLUMNS = {
    "household": "nest",
    "person_number": "twig",
    "person_weight": "mass",
    "age": "rings",
    "sex": "color",
    "nativity": "garden",
    "citizenship": "badge",
    "entry_year": "season",
    "tie": "knot",
    "extra": "petal",
}
_CODES = {
    "sex": {"00": "blue", "01": "green"},
    "entry_year": {"?": "", "early": "1801", "late": "1802"},
    "tie": {"a": "loop", "b": "bow"},
}
_REPS = ("echo", "chime")
_MAP = ConceptMap(2013, _COLUMNS, _CODES, _REPS, _INVENTED)
_HEADER = (*_COLUMNS.values(), "decoy", *_REPS)
_ROWS = (
    (10, 1, 3, 0, "01", "hill", "gold", "late", "b", "NA", "x", 2, 6),
    (2, 2, 5, 9, "00", "vale", "tin", "?", "a", "red", "y", 8, 0),
    (2, 1, 7, 1, "01", "hill", "tin", "early", "b", "tan", "z", 9, 4),
)


def _csv(header=_HEADER, rows=_ROWS):
    buffer = io.StringIO(newline="")
    csv.writer(buffer).writerows([header, *rows])
    return buffer.getvalue().encode()


def _digest(content):
    return hashlib.sha256(content).hexdigest()


def _request(path, content, **changes):
    params = dict(
        year=2013,
        file_kind="one_year",
        concept_map=_MAP,
        design=_DESIGN,
        expected_sha256=_digest(content),
    )
    return read_acs_year(path, **(params | changes))


def _read(tmp_path, content=None, **changes):
    path = tmp_path / "invented.csv"
    if content is None:
        content = _csv()
    path.write_bytes(content)
    return _request(path, content, **changes)


def _cell(name, value):
    rows = [list(row) for row in _ROWS]
    rows[0][_HEADER.index(name)] = value
    return _csv(rows=rows)


class _TwoPassFile(io.BytesIO):
    """Serve two deterministic byte sequences through one handle."""

    def __init__(self, first, second):
        super().__init__(first)
        self.second = second
        self.passes = [bytearray()]

    def read(self, size=-1):
        assert size > 0
        block = super().read(min(size, 37))
        self.passes[-1].extend(block)
        return block

    def seek(self, offset, whence=0):
        assert (offset, whence) == (0, 0)
        self.passes.append(bytearray())
        super().__init__(self.second)
        return super().seek(0)


def _serve(monkeypatch, path, first, second):
    stream = _TwoPassFile(first, second)
    original = Path.open
    opens = []

    def open_once(target, *args, **kwargs):
        if target != path:
            return original(target, *args, **kwargs)
        opens.append(target)
        assert opens == [path]
        return stream

    monkeypatch.setattr(Path, "open", open_once)
    return stream


def test_reads_declared_text_once_and_aligns_people_and_replicates(
    tmp_path, monkeypatch
):
    """Check docs/design/open_population.md §3.1 (OP3, OP5) and §7 order."""
    content = _csv()
    path = tmp_path / "invented.csv"
    stream = _serve(monkeypatch, path, content, content)
    read_csv = pd.read_csv
    parsed = []

    def parse(source, **kwargs):
        assert set(kwargs["usecols"]) == set(_HEADER) - {"decoy"}
        assert kwargs["dtype"] is str
        parsed.append(source.getvalue().encode())
        return read_csv(source, **kwargs)

    monkeypatch.setattr(pd, "read_csv", parse)
    monkeypatch.setattr(reader, "_CHUNK_ROWS", 2)
    acs = _request(path, content)
    assert stream.closed
    assert stream.passes == [content, content]
    assert parsed == [_csv(rows=_ROWS[:2]), _csv(rows=_ROWS[2:])]
    assert acs.year == 2013 and acs.design == _DESIGN
    expected = pd.DataFrame(
        {
            "household": [2, 2, 10],
            "person_number": [1, 2, 1],
            "person_weight": [7.0, 5.0, 3.0],
            "age": [1, 9, 0],
            "sex": ["green", "blue", "green"],
            "nativity": ["hill", "vale", "hill"],
            "citizenship": ["tin", "tin", "gold"],
            "entry_year": pd.array([1801, pd.NA, 1802], dtype="Int64"),
            "extra": ["tan", "red", "NA"],
            "tie": ["bow", "loop", "bow"],
        }
    )
    assert_frame_equal(acs.persons, expected, check_dtype=False)
    np.testing.assert_array_equal(
        acs.replicate_weights, [[9, 4], [8, 0], [2, 6]]
    )


def test_no_engine_import_even_inside_a_function():
    tree = ast.parse(Path(reader.__file__).read_text(encoding="utf-8"))
    allowed = {
        "populace_dynamics.open_population.conventions",
        "populace_dynamics.open_population.errors",
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0
            names = [node.module]
        else:
            continue
        for name in names:
            if name.startswith("populace_dynamics"):
                assert name in allowed


@pytest.fixture(params=[Path, str])
def guarded_path(tmp_path, monkeypatch, request):
    """Fail on metadata or file access to this request's path alone.

    The path counts however it is named: as text, bytes or a path object.
    """
    path = tmp_path / "absent.csv"
    assert not path.exists()

    def guard(name, call):
        def checked(target, *args, **kwargs):
            if isinstance(target, (str, bytes, os.PathLike)) and (
                Path(os.fsdecode(target)) == path
            ):
                pytest.fail(f"ineligible request called {name}")
            return call(target, *args, **kwargs)

        return checked

    # Path.exists reaches os.stat without Path.stat, so guard what they share.
    for owner, name in (
        (os, "access"),
        (os, "stat"),
        (os, "lstat"),
        (os, "open"),
        (io, "open"),
        (builtins, "open"),
    ):
        call = guard(f"{owner.__name__}.{name}", getattr(owner, name))
        monkeypatch.setattr(owner, name, call)
    return request.param(path)


@pytest.mark.parametrize(
    "probe",
    (
        lambda path: Path(path).exists(),
        lambda path: Path(path).stat(),
        lambda path: Path(path).is_symlink(),
        lambda path: Path(path).read_bytes(),
        lambda path: os.access(path, os.R_OK),
        lambda path: os.access(os.fsencode(path), os.R_OK),
        lambda path: os.stat(os.fsencode(path)),
        lambda path: os.path.getsize(path),
        lambda path: open(path, "rb"),
        lambda path: open(os.fsencode(path), "rb"),
        lambda path: os.open(path, os.O_RDONLY),
    ),
)
def test_path_guard_sees_every_kind_of_access(guarded_path, probe):
    with pytest.raises(pytest.fail.Exception, match="ineligible request"):
        probe(guarded_path)


def test_order_of_refusals_on_a_missing_path(guarded_path):
    path = guarded_path
    with pytest.raises(FiveYearFileRefused, match="FIVE_YEAR_FILE_REFUSED"):
        _request(path, b"", file_kind="five_year", year=0, concept_map=None)
    with pytest.raises(UnsupportedAcsYear, match="UNSUPPORTED_ACS_YEAR"):
        _request(path, b"", year=2020, concept_map=None)
    with pytest.raises(HoldoutReadRefused, match="HOLDOUT_READ_REFUSED"):
        _request(path, b"", year=2014, concept_map=None)
    with pytest.raises(InvalidConceptMap, match="year"):
        _request(path, b"", year=2012, design=None)
    with pytest.raises(
        InvalidReplicateDesign, match="INVALID_REPLICATE_DESIGN"
    ):
        _request(path, b"", design=replace(_DESIGN, count=1))


def test_locked_scoring_reads_only_the_declared_holdout(
    tmp_path, guarded_path
):
    assert ACS_YEARS == (*range(2007, 2020), 2022)
    assert ACS_HOLDOUT_GATES == {
        2014: frozenset({"gate_imm"}),
        2018: frozenset(),
        2019: frozenset({"gate_pop", "gate_entrant_earn"}),
        2022: frozenset(),
    }
    assert ACS_HOLDOUT_YEARS == frozenset({2014, 2018, 2019, 2022})
    assert REQUIRED_CONCEPTS == tuple(_COLUMNS)[:8]
    holdout = replace(_MAP, year=2014)
    with pytest.raises(HoldoutReadRefused):
        _request(guarded_path, b"", year=2014, concept_map=holdout)
    scored = _read(tmp_path, concept_map=holdout, year=2014, lock=_LOCK)
    assert scored.year == 2014
    assert_frame_equal(scored.persons, _read(tmp_path).persons)
    with pytest.raises(FiveYearFileRefused):
        _request(
            guarded_path,
            b"",
            file_kind="five_year",
            year=2014,
            concept_map=holdout,
            lock=_LOCK,
        )


@pytest.mark.parametrize(
    "kind", ["", "annual", True, None, pd.NA, ["one_year"]]
)
def test_unrecognized_kind_is_a_named_value_error(guarded_path, kind):
    with pytest.raises(InvalidFileKind) as exc:
        _request(guarded_path, b"", file_kind=kind)
    assert isinstance(exc.value, ValueError)


@pytest.mark.parametrize(
    "year", [2004, 2020, 2021, 2023, 2013.0, "2013", True, pd.NA, 2**53 + 1]
)
def test_invalid_year_before_map_or_file(guarded_path, year):
    with pytest.raises(UnsupportedAcsYear):
        _request(guarded_path, b"", year=year, lock=_LOCK)


@pytest.mark.parametrize("year", [2005, 2006])
def test_state_local_household_numbers_refuse_before_access(
    guarded_path, year
):
    with pytest.raises(
        UnsupportedAcsYear, match="household numbers repeat across states"
    ):
        _request(guarded_path, b"", year=year, lock=_LOCK)


@pytest.mark.parametrize("lock", [True, "frozen", _FROZEN, pd.NA])
def test_only_a_scoring_lock_opens_the_holdout(guarded_path, lock):
    with pytest.raises(HoldoutReadRefused):
        _request(guarded_path, b"", year=2014, lock=lock)


@pytest.mark.parametrize(
    "gate", ("gate_pop", "gate_im", "gate_imm2", "GATE_IMM", " gate_imm")
)
def test_another_gates_lock_cannot_open_the_holdout(guarded_path, gate):
    lock = replace(_LOCK, gate=gate)
    holdout = replace(_MAP, year=2014)
    with pytest.raises(HoldoutReadRefused, match="does not score"):
        _request(guarded_path, b"", year=2014, concept_map=holdout, lock=lock)


def test_empty_lock_cannot_open_the_holdout(guarded_path):
    with pytest.raises(HoldoutReadRefused):
        _request(
            guarded_path,
            b"",
            year=2014,
            concept_map=replace(_MAP, year=2014),
            lock=object.__new__(ScoringLock),
        )


@pytest.mark.parametrize("status", list(ConventionStatus))
def test_map_and_design_accept_each_status_but_lock_needs_frozen(
    tmp_path, status
):
    source = ConventionSource("invented record", status)
    design = replace(_DESIGN, source=source)
    concept_map = replace(_MAP, source=source)
    assert (
        _read(tmp_path, concept_map=concept_map, design=design).design
        == design
    )
    if status is ConventionStatus.FROZEN:
        assert replace(_LOCK, source=source).source == source
    else:
        with pytest.raises(HoldoutReadRefused):
            replace(_LOCK, source=source)


@pytest.mark.parametrize("source", [None, "frozen", pd.NA])
def test_each_convention_requires_its_source(source):
    with pytest.raises(InvalidConceptMap):
        replace(_MAP, source=source)
    with pytest.raises(InvalidReplicateDesign):
        replace(_DESIGN, source=source)
    with pytest.raises(HoldoutReadRefused):
        replace(_LOCK, source=source)


@pytest.mark.parametrize("record", [None, "", " ", False, "missing"])
def test_a_source_that_skipped_its_checks_opens_nothing(guarded_path, record):
    source = object.__new__(ConventionSource)
    object.__setattr__(source, "status", ConventionStatus.FROZEN)
    if record != "missing":
        object.__setattr__(source, "record", record)
    for frozen, refusal in (
        (_LOCK, HoldoutReadRefused),
        (_MAP, InvalidConceptMap),
        (_DESIGN, InvalidReplicateDesign),
    ):
        with pytest.raises(refusal, match="incomplete ConventionSource"):
            replace(frozen, source=source)
    lock = replace(_LOCK)
    object.__setattr__(lock, "source", source)
    with pytest.raises(HoldoutReadRefused, match="incomplete"):
        _request(
            guarded_path,
            b"",
            year=2014,
            concept_map=replace(_MAP, year=2014),
            lock=lock,
        )


def test_a_status_must_be_the_named_kind_to_open_a_holdout():
    """A plain string equals the status but names no reviewed record."""
    source = object.__new__(ConventionSource)
    object.__setattr__(source, "record", "toy lock")
    object.__setattr__(source, "status", ConventionStatus.FROZEN.value)
    with pytest.raises(HoldoutReadRefused, match="incomplete"):
        replace(_LOCK, source=source)


@pytest.mark.parametrize(
    "fields",
    [
        {"count": 2, "factor": -1.0, "source": _INVENTED},
        {"count": 2, "factor": math.nan, "source": _INVENTED},
        {"count": 2.0, "factor": 1.0, "source": _INVENTED},
        {"count": 2, "factor": 1.0, "source": None},
        {"count": 2, "factor": 1.0},
        {"factor": 1.0, "source": _INVENTED},
        {},
    ],
)
def test_a_design_that_skipped_its_checks_is_refused(guarded_path, fields):
    """A negative multiplier would otherwise give a negative variance."""
    design = object.__new__(ReplicateDesign)
    for name, value in fields.items():
        object.__setattr__(design, name, value)
    with pytest.raises(InvalidReplicateDesign):
        replicate_variance(0, [1, 2], design)
    with pytest.raises(InvalidReplicateDesign):
        _request(guarded_path, b"", design=design)


def test_empty_map_refuses_before_access(guarded_path):
    with pytest.raises(InvalidConceptMap, match="INVALID_CONCEPT_MAP"):
        _request(guarded_path, b"", concept_map=object.__new__(ConceptMap))


@pytest.mark.parametrize(
    "record, refusal",
    [
        (ConceptMap, InvalidConceptMap),
        (ReplicateDesign, InvalidReplicateDesign),
    ],
)
def test_rebuild_type_errors_are_named_before_access(
    guarded_path, monkeypatch, record, refusal
):
    def rebuild(value):
        if type(value) is record:
            raise TypeError("wrong field type")
        return replace(value)

    monkeypatch.setattr(reader, "replace", rebuild)
    with pytest.raises(refusal, match=refusal.code):
        _request(guarded_path, b"")


def test_each_call_uses_one_snapshot_per_input(tmp_path, monkeypatch):
    annual = replace(_MAP)
    design = replace(_DESIGN)
    rebuilt = []

    def rebuild(value):
        snapshot = replace(value)
        if type(value) in (ConceptMap, ReplicateDesign):
            rebuilt.append(type(value))
        if value is annual:
            object.__setattr__(annual, "replicate_weight_columns", _REPS[::-1])
        if value is design:
            object.__setattr__(design, "factor", 1.0)
        return snapshot

    monkeypatch.setattr(reader, "replace", rebuild)
    acs = _read(tmp_path, concept_map=annual, design=design)
    assert rebuilt == [ConceptMap, ReplicateDesign]
    assert acs.design == _DESIGN
    assert acs.design.source is not design.source
    np.testing.assert_array_equal(
        acs.replicate_weights, [[9, 4], [8, 0], [2, 6]]
    )
    rebuilt.clear()
    direct = AcsYear(acs.year, acs.persons, acs.replicate_weights, acs.design)
    assert direct.design is not acs.design
    assert direct.design.source is not acs.design.source
    assert direct == acs
    assert rebuilt == [ReplicateDesign]
    rebuilt.clear()
    assert weighted_total_with_variance(acs, [True] * 3) == (15, 15.375)
    assert rebuilt == [ReplicateDesign]
    rebuilt.clear()
    assert replicate_variance(15, [19, 10], acs.design) == 15.375
    assert rebuilt == [ReplicateDesign]


def test_no_default_conventions():
    for record in (ConceptMap, ReplicateDesign, ScoringLock):
        for argument in signature(record).parameters.values():
            assert argument.default is Parameter.empty
    for name, argument in signature(read_acs_year).parameters.items():
        if name != "lock":
            assert argument.default is Parameter.empty


@pytest.mark.parametrize(
    "changes",
    [
        {"gate": " "},
        {"gate": True},
        {"frozen_sha256": "g" * 64},
        {"frozen_sha256": "b" * 63},
        {"frozen_sha256": None},
    ],
)
def test_lock_needs_gate_and_digest(changes):
    with pytest.raises(HoldoutReadRefused):
        replace(_LOCK, **changes)


@pytest.mark.parametrize("concept", REQUIRED_CONCEPTS)
def test_every_required_concept_precedes_the_read(guarded_path, concept):
    columns = dict(_COLUMNS)
    del columns[concept]
    codes = {k: v for k, v in _CODES.items() if k != concept}
    incomplete = replace(_MAP, columns=columns, codes=codes)
    with pytest.raises(InvalidConceptMap, match="required concept"):
        _request(guarded_path, b"", concept_map=incomplete)


@pytest.mark.parametrize(
    "changes",
    [
        {"year": 2013.0},
        {"year": True},
        {"columns": None},
        {"columns": _COLUMNS | {"age": "twig"}},
        {"columns": _COLUMNS | {"age": " "}},
        {"columns": _COLUMNS | {False: "added"}},
        {"codes": None},
        {"codes": {"unknown": {}}},
        {"codes": {"sex": []}},
        {"codes": {"sex": {0: "blue"}}},
        {"codes": {"sex": {"00": pd.NA}}},
        {"codes": {"sex": {"00": ""}}},
        {"replicate_weight_columns": "abcd"},
        {"replicate_weight_columns": ("echo", "echo")},
        {"replicate_weight_columns": ("echo", "mass")},
        {"replicate_weight_columns": ("echo", None)},
    ],
)
def test_rejects_ambiguous_maps(changes):
    with pytest.raises(InvalidConceptMap, match="INVALID_CONCEPT_MAP"):
        replace(_MAP, **changes)


def test_missing_inputs_and_mismatched_replicate_count(guarded_path):
    path = guarded_path
    with pytest.raises(InvalidConceptMap):
        _request(path, b"", concept_map=None)
    with pytest.raises(InvalidReplicateDesign):
        _request(path, b"", design=None)
    with pytest.raises(InvalidReplicateDesign):
        _request(
            path,
            b"",
            concept_map=replace(_MAP, replicate_weight_columns=("echo",)),
        )
    with pytest.raises(InvalidReplicateDesign):
        replicate_variance(0, [1, 2], None)
    for estimates in ([1], [1, 2, 3]):
        with pytest.raises(InvalidReplicateDesign):
            replicate_variance(0, estimates, _DESIGN)


@pytest.mark.parametrize(
    "value",
    [
        None,
        True,
        np.bool_(True),
        0,
        -1,
        2.0,
        "2",
        pd.NA,
        np.timedelta64(2, "D"),
    ],
)
def test_count_must_be_a_positive_integer(value):
    with pytest.raises(InvalidReplicateDesign):
        replace(_DESIGN, count=value)


@pytest.mark.parametrize(
    "value",
    [
        None,
        True,
        np.bool_(True),
        0,
        -1,
        "2",
        pd.NA,
        math.inf,
        math.nan,
        10**500,
    ],
)
def test_factor_must_be_a_positive_finite_real(value):
    with pytest.raises(InvalidReplicateDesign):
        replace(_DESIGN, factor=value)


def test_digest_checked_before_parsing_even_malformed_bytes(
    tmp_path, monkeypatch, guarded_path
):
    def fail(*args, **kwargs):
        pytest.fail("parsed an unpinned file")

    monkeypatch.setattr(reader, "_read_columns", fail)
    with pytest.raises(ControlSourceUnavailable, match="SHA-256 mismatch"):
        _read(tmp_path, b"\xff", expected_sha256=_digest(_csv()))
    for bad in (None, "x" * 64, _digest(_csv())[:-1]):
        with pytest.raises(ControlSourceUnavailable, match="SHA-256"):
            _request(guarded_path, b"", expected_sha256=bad)


def test_digest_case_and_a_leading_byte_order_mark_change_nothing(tmp_path):
    content = _csv()
    plain = _read(tmp_path, content)
    assert (
        _read(tmp_path, content, expected_sha256=_digest(content).upper())
        == plain
    )
    marked = b"\xef\xbb\xbf" + content
    assert _read(tmp_path, marked) == plain
    with pytest.raises(ControlSourceUnavailable, match="SHA-256 mismatch"):
        _read(tmp_path, marked, expected_sha256=_digest(content))


@pytest.mark.parametrize("label", ["extra", "mass"])
def test_refuse_extra_or_repeated_selected_labels(
    tmp_path, monkeypatch, label
):
    read_csv = pd.read_csv

    def extra_column(*args, **kwargs):
        frame = read_csv(*args, **kwargs)
        frame.insert(0, label, "99", allow_duplicates=True)
        return frame

    monkeypatch.setattr(pd, "read_csv", extra_column)
    with pytest.raises(ControlSourceUnavailable, match="selected"):
        _read(tmp_path)


@pytest.mark.parametrize("path", ["absent.csv", None, 1, "bad\0path"])
def test_unreadable_source(path, tmp_path):
    if path == "absent.csv":
        path = tmp_path / path
    with pytest.raises(
        ControlSourceUnavailable, match="CONTROL_SOURCE_UNAVAILABLE"
    ):
        _request(path, b"")


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"\xff",
        b'"unterminated',
        _csv(_HEADER[:-1], [row[:-1] for row in _ROWS]),
        _csv(("other", *_HEADER[1:])),
        _csv((*_HEADER, "nest"), [(*row, 0) for row in _ROWS]),
        _csv(rows=[_ROWS[0][:-1]]),
        _csv(rows=[(*_ROWS[0], "extra")]),
        _cell("badge", "a\x00b"),
        # The short row lacks only a field the map ignores.
        _csv(
            (*_HEADER, "unused"),
            [(*_ROWS[0], "z"), _ROWS[1], (*_ROWS[2], "z")],
        ),
        _csv().replace(b"hill", b'"hi"ll', 1),
    ],
)
def test_missing_or_ambiguous_csv_columns(tmp_path, content):
    with pytest.raises(ControlSourceUnavailable):
        _read(tmp_path, content)


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("color", "1"),
        ("season", "1801"),
        ("season", ""),
        ("knot", "c"),
    ],
)
def test_unknown_codes_stop_the_read(tmp_path, column, value):
    with pytest.raises(ControlSourceUnavailable, match="unknown code"):
        _read(tmp_path, _cell(column, value))


def test_only_a_declared_code_may_mark_a_missing_year(tmp_path):
    uncoded = replace(_MAP, codes={})
    for token in ("", "NA", "1.5", "NaN", "1e-500", str(2**63)):
        content = _csv(rows=[(*_ROWS[0][:7], token, *_ROWS[0][8:])])
        with pytest.raises(ControlSourceUnavailable, match="entry_year"):
            _read(tmp_path, content, concept_map=uncoded)
    explicit = replace(_MAP, codes=_CODES | {"entry_year": {"": ""}})
    row = (*_ROWS[0][:7], "", *_ROWS[0][8:])
    acs = _read(tmp_path, _csv(rows=[row]), concept_map=explicit)
    assert acs.persons["entry_year"].isna().all()


@pytest.mark.parametrize(
    "value", ["", " ", "-1", "1.5", "1e-500", "NaN", "True", str(2**63)]
)
def test_bad_age(tmp_path, value):
    with pytest.raises(ControlSourceUnavailable):
        _read(tmp_path, _cell("rings", value))


@pytest.mark.parametrize("column", ["mass", "echo", "chime"])
@pytest.mark.parametrize(
    "value",
    ["", "nan", "inf", "-inf", "True", "1e500", "-1e500", "1e-500", "-1e-500"],
)
def test_bad_main_or_replicate_weight(tmp_path, column, value):
    with pytest.raises(ControlSourceUnavailable):
        _read(tmp_path, _cell(column, value))


@pytest.mark.parametrize("column", ["mass", "chime"])
@pytest.mark.parametrize(
    "token",
    [
        " 6",
        "6 ",
        "\t6",
        "1_0",
        "1_0.5",
        "\uff16",
        "\u0666",
        "infinity",
        f" {2**53 + 1}",
        f"{2**53 + 1:_}",
    ],
)
def test_weights_refuse_text_only_python_reads(tmp_path, column, token):
    """The last two once rounded, because they match no integer token."""
    float(token)
    with pytest.raises(ControlSourceUnavailable, match="weight text"):
        _read(tmp_path, _cell(column, token))


@pytest.mark.parametrize(
    "token", ["6", "+6", "0006", "6.", "6.0", ".6e1", "60E-1", "0.06e+2"]
)
def test_weights_accept_each_decimal_form(tmp_path, token):
    acs = _read(tmp_path, _cell("mass", token))
    assert acs.persons["person_weight"].iat[-1] == 6
    assert _read(tmp_path, _cell("chime", token)) == _read(tmp_path)


@pytest.mark.parametrize("column", ["nest", "twig", "rings", "season"])
@pytest.mark.parametrize("sign", ["", "+", "-"])
def test_leading_zeros_never_make_an_integer_too_long(tmp_path, column, sign):
    """Keep magnitude checks independent of Python's optional digit limit."""
    concept = {v: k for k, v in _COLUMNS.items()}[column]
    annual = replace(_MAP, codes={"sex": _CODES["sex"]})
    rows = [[*row[:7], 1801, *row[8:]] for row in _ROWS]
    index = _HEADER.index(column)
    limit = getattr(sys, "get_int_max_str_digits", lambda: 0)()
    width = 20
    if 0 < limit < csv.field_size_limit() - len(sign):
        width = limit + 1
    for magnitude in (0, 12):
        rows[0][index] = sign + str(magnitude).zfill(width)
        content = _csv(rows=rows)
        value = -magnitude if sign == "-" else magnitude
        if concept == "age" and value < 0:
            with pytest.raises(ControlSourceUnavailable, match="negative"):
                _read(tmp_path, content, concept_map=annual)
            continue
        persons = _read(tmp_path, content, concept_map=annual).persons
        assert value in persons[concept].tolist()
    rows[0][index] = sign + str(2**64)
    with pytest.raises(
        ControlSourceUnavailable, match="CONTROL_SOURCE_UNAVAILABLE"
    ):
        _read(tmp_path, _csv(rows=rows), concept_map=annual)


def test_too_many_significant_digits_get_a_named_refusal(tmp_path):
    limit = getattr(sys, "get_int_max_str_digits", lambda: 0)()
    if not 0 < limit < csv.field_size_limit():
        return
    with pytest.raises(
        ControlSourceUnavailable, match="CONTROL_SOURCE_UNAVAILABLE: integer"
    ):
        _read(tmp_path, _cell("nest", "9" * (limit + 1)))


def test_replicate_weights_may_be_negative_but_person_weights_may_not(
    tmp_path,
):
    """Census keeps negative replicate weights (PUMS accuracy, pp. 12-13)."""
    acs = _read(tmp_path, _cell("echo", "-11"))
    np.testing.assert_array_equal(
        acs.replicate_weights, [[9, 4], [8, 0], [-11, 6]]
    )
    everyone = weighted_total_with_variance(acs, [True] * 3)
    assert everyone == (15, 0.375 * (9**2 + 5**2))
    assert weighted_total_with_variance(acs, [False, False, True]) == (
        3,
        0.375 * (14**2 + 3**2),
    )
    with pytest.raises(ControlSourceUnavailable, match="person weights"):
        _read(tmp_path, _cell("mass", "-1"))
    frame = acs.persons.assign(person_weight=[7.0, -1.0, 3.0])
    with pytest.raises(ControlSourceUnavailable, match="person weights"):
        AcsYear(2013, frame, acs.replicate_weights, _DESIGN)


@pytest.mark.parametrize("column", ["nest", "twig", "garden", "petal"])
def test_empty_identifiers_and_categories_refuse(tmp_path, column):
    with pytest.raises(ControlSourceUnavailable):
        _read(tmp_path, _cell(column, ""))


def test_repeated_key_after_translation_refuses(tmp_path):
    with pytest.raises(ControlSourceUnavailable, match="duplicate"):
        _read(tmp_path, _csv(rows=[_ROWS[0], _ROWS[0]]))
    same = replace(
        _MAP, codes=_CODES | {"person_number": {"1": "1", "2": "01"}}
    )
    with pytest.raises(ControlSourceUnavailable, match="duplicate"):
        _read(tmp_path, concept_map=same)


def test_large_integers_preserve_adjacent_units_and_nullable_years(tmp_path):
    big = 2**53 + 1
    huge = 2**63 + 1
    rows = [
        (huge, big, 3.5, big, *_ROWS[0][4:]),
        (huge, big - 1, 2.5, 1, *_ROWS[1][4:]),
        (huge - 1, big, 1.5, 0, *_ROWS[2][4:]),
    ]
    codes = _CODES | {
        "entry_year": {"?": "", "early": str(big), "late": str(big + 1)}
    }
    acs = _read(
        tmp_path, _csv(rows=rows), concept_map=replace(_MAP, codes=codes)
    )
    frame = acs.persons
    assert frame["household"].dtype == np.dtype("uint64")
    assert frame["household"].tolist() == [huge - 1, huge, huge]
    assert frame["person_number"].tolist() == [big, big - 1, big]
    assert frame["age"].tolist() == [0, 1, big]
    assert frame["entry_year"].tolist() == [big, pd.NA, big + 1]
    assert replace(_DESIGN, count=np.uint64(big)).count == big
    assert replace(_MAP, year=np.uint64(big)).year == big


def test_text_identifiers_and_all_numeric_translations(tmp_path):
    rows = [_ROWS[0], ("south", *_ROWS[1][1:]), _ROWS[2]]
    mixed = _read(tmp_path, _csv(rows=rows))
    assert mixed.persons["household"].tolist() == ["10", "2", "south"]
    codes = _CODES | {
        "household": {"2": "south", "10": "north"},
        "person_weight": {"3": "0.125", "5": "0", "7": "1e1"},
        "age": {"0": "2", "9": "3", "1": "4"},
    }
    acs = _read(tmp_path, concept_map=replace(_MAP, codes=codes))
    assert acs.persons["household"].tolist() == ["north", "south", "south"]
    assert acs.persons["person_weight"].tolist() == [0.125, 10, 0]
    assert acs.persons["age"].tolist() == [2, 4, 3]


def test_integer_bounds_before_pandas_conversion(tmp_path):
    for year in (2**63, -(2**63) - 1):
        rows = [
            (*row[:7], value, *row[8:])
            for row, value in zip(_ROWS[:2], [year, 2], strict=True)
        ]
        with pytest.raises(ControlSourceUnavailable, match="outside integer"):
            _read(
                tmp_path, _csv(rows=rows), concept_map=replace(_MAP, codes={})
            )
    for column, bad in (("nest", 2**64), ("twig", -(2**63) - 1)):
        with pytest.raises(ControlSourceUnavailable, match="outside integer"):
            _read(tmp_path, _cell(column, bad))


def test_empty_sample_has_a_canonical_schema_and_no_mass(tmp_path):
    empty = _read(tmp_path, _csv(rows=[]))
    assert empty.persons.empty
    assert set(empty.persons) == set(_COLUMNS)
    assert empty.replicate_weights.shape == (0, _DESIGN.count)
    assert weighted_total_with_variance(empty, []) == (0, 0)


def test_deeply_owned_map_and_year(tmp_path):
    columns = dict(_COLUMNS)
    codes = {name: dict(table) for name, table in _CODES.items()}
    replicates = list(_REPS)
    annual = ConceptMap(2013, columns, codes, replicates, _INVENTED)
    columns.clear()
    codes["sex"].clear()
    codes.clear()
    replicates.reverse()
    assert annual == _MAP
    with pytest.raises(TypeError):
        annual.columns["age"] = "x"
    with pytest.raises(TypeError):
        annual.codes["sex"]["01"] = "pink"
    with pytest.raises(TypeError):
        annual.codes["sex"] = {}
    original = _read(tmp_path, concept_map=annual)
    frame, matrix = original.persons, original.replicate_weights.copy()
    owned = AcsYear(2013, frame, matrix, _DESIGN)
    frame.loc[0, "age"] = 555
    matrix.fill(99)
    returned = owned.persons
    returned.loc[1, "person_weight"] = 100
    assert returned.loc[1, "person_weight"] == 100
    with pytest.raises(ValueError):
        owned.replicate_weights[0, 0] = 0
    assert owned == original == _read(tmp_path)
    assert weighted_total(owned, [False, True, False]) == 5
    assert not np.shares_memory(owned.replicate_weights, matrix)


@pytest.mark.parametrize(
    "build",
    (
        lambda source: ConceptMap(2013, _COLUMNS, _CODES, _REPS, source),
        lambda source: ReplicateDesign(2, 0.375, source),
    ),
    ids=("map", "design"),
)
def test_a_map_or_design_keeps_its_own_source(build):
    """Editing the caller's source afterwards leaves the stored record."""
    source = replace(_INVENTED)
    built = build(source)
    assert built.source == source
    assert built.source is not source
    object.__setattr__(source, "record", "edited")
    assert built.source.record == _INVENTED.record
    assert built == build(_INVENTED)


def test_direct_construction_checks_pairs_and_copies_a_single_permutation(
    tmp_path,
):
    acs = _read(tmp_path)
    frame, matrix = acs.persons, acs.replicate_weights
    assert AcsYear(2013, frame.iloc[::-1], matrix[::-1], _DESIGN) == acs
    assert AcsYear(2012, frame, matrix, _DESIGN) != acs
    assert AcsYear(2013, frame, matrix + 1, _DESIGN) != acs
    assert AcsYear(2013, frame.assign(age=1), matrix, _DESIGN) != acs
    assert AcsYear(2013, frame, matrix, replace(_DESIGN, factor=1)) != acs
    for bad in (
        None,
        matrix[0],
        matrix[:2],
        matrix[:, :1],
        matrix.reshape(3, 1, 2),
    ):
        with pytest.raises(InvalidReplicateDesign):
            AcsYear(2013, frame, bad, _DESIGN)
    for bad in (
        matrix.astype(bool),
        matrix.astype(str),
        matrix * math.nan,
        matrix + math.inf,
    ):
        with pytest.raises(ControlSourceUnavailable):
            AcsYear(2013, frame, bad, _DESIGN)
    for bad in (
        None,
        frame.rename(columns={"tie": "age"}),
        frame.drop(columns="age"),
        frame.assign(age=True),
        frame.assign(person_weight=False),
        frame.assign(person_weight="10"),
        frame.assign(extra=[[1], [2], [3]]),
    ):
        with pytest.raises(ControlSourceUnavailable):
            AcsYear(2013, bad, matrix, _DESIGN)


@pytest.mark.parametrize("order", ["C", "F"])
@pytest.mark.parametrize("dtype", ["int64", "uint64"])
def test_matrix_layout_never_moves_the_exactness_check(tmp_path, order, dtype):
    """Compare each integer with its own cell, not its place in memory."""
    frame = _read(tmp_path).persons
    weights = np.array([[1, 2**53], [3, 4], [5, 6]], dtype=dtype, order=order)
    annual = AcsYear(2013, frame, weights, _DESIGN)
    np.testing.assert_array_equal(annual.replicate_weights, weights)
    weights[1, 1] = 2**53 + 1
    with pytest.raises(ControlSourceUnavailable, match="inexact"):
        AcsYear(2013, frame, weights, _DESIGN)


def test_exact_totals_and_replicate_contrasts(tmp_path):
    acs = _read(tmp_path)
    for mask in (
        [True, False, True],
        np.array([True, False, True]),
        pd.Series([True, False, True], dtype="boolean"),
    ):
        assert weighted_total(acs, mask) == 10
        assert weighted_total_with_variance(acs, mask) == (10, 0.375)
    assert weighted_total_with_variance(acs, (False,) * 3) == (0, 0)
    assert weighted_total_with_variance(acs, (True,) * 3) == (
        15,
        0.375 * (16 + 25),
    )
    assert replicate_variance(-2, np.array([1, -1]), _DESIGN) == 3.75


def test_fsum_keeps_small_contributions(tmp_path):
    rows = [
        (i, 1, w, *_ROWS[0][3:-2], w, w) for i, w in enumerate((2**53, 1, 1))
    ]
    acs = _read(tmp_path, _csv(rows=rows))
    assert weighted_total_with_variance(acs, [True] * 3) == (2**53 + 2, 0)
    assert weighted_total(acs, [True] * 3) == 2**53 + 2
    design = replace(_DESIGN, count=4, factor=1)
    assert replicate_variance(0, [2**27, 1, 1, 1], design) == 2**54 + 4


@pytest.mark.parametrize(
    "mask",
    [
        None,
        True,
        "abc",
        [True],
        [False] * 4,
        [True, 1, True],
        [True, None, False],
        pd.Series([True, pd.NA, False], dtype="boolean"),
        pd.Series([True] * 3, index=[2, 1, 0]),
        np.array(True),
        np.ones((3, 1), dtype=bool),
        np.ma.array([True] * 3, mask=[False, True, False]),
        np.ma.array([True] * 3),
    ],
)
def test_masks_require_one_boolean_per_sorted_person(tmp_path, mask):
    acs = _read(tmp_path)
    for total in (weighted_total, weighted_total_with_variance):
        with pytest.raises(InvalidAcsEstimate, match="INVALID_ACS_ESTIMATE"):
            total(acs, mask)
        with pytest.raises(InvalidAcsEstimate):
            total(None, mask)


@pytest.mark.parametrize(
    "value",
    [
        True,
        np.bool_(True),
        "0",
        None,
        pd.NA,
        math.nan,
        -math.inf,
        10**500,
        2**53 + 1,
    ],
)
def test_only_finite_numeric_estimates(value):
    with pytest.raises(InvalidAcsEstimate):
        replicate_variance(value, [0, 1], _DESIGN)
    with pytest.raises(InvalidAcsEstimate):
        replicate_variance(0, [0, value], _DESIGN)


@pytest.mark.parametrize(
    "vector",
    [
        None,
        1,
        "00",
        np.array(0),
        np.ones((2, 1)),
        np.ma.array([1, 2], mask=[1, 0]),
    ],
)
def test_replicate_estimates_must_be_a_vector(vector):
    with pytest.raises(InvalidAcsEstimate):
        replicate_variance(0, vector, _DESIGN)


def test_extreme_weights_and_variance_never_disappear_or_overflow(tmp_path):
    tiny = math.ulp(0.0)
    large = sys.float_info.max
    for weight in (0.0, tiny, 1.0, large):
        row = (1, 1, weight, *_ROWS[0][3:-2], weight, weight)
        acs = _read(tmp_path, _csv(rows=[row]))
        assert weighted_total_with_variance(acs, [True]) == (weight, 0)
    acs = _read(tmp_path, _csv(rows=[row, (2, *row[1:])]))
    for total in (weighted_total, weighted_total_with_variance):
        with pytest.raises(InvalidAcsEstimate):
            total(acs, [True, True])
    for factor in (tiny, 1.0, large):
        design = replace(_DESIGN, factor=factor)
        assert replicate_variance(0, [0, 1], design) == factor
    for center, estimates, factor in (
        (0, [tiny, 0], large),
        (0, [2.0**-512, 0], large),
        (-large, [large, 1], 1),
        (0, [1e154, 1e154], 1),
        (0, [0, 2], large),
        (0, [0.5, 0], tiny),
    ):
        with pytest.raises(InvalidAcsEstimate):
            replicate_variance(
                center, estimates, replace(_DESIGN, factor=factor)
            )


# Every example overwrites its entire file before reading it. The fixture
# shares only a temporary directory across examples.
_CSV_SETTINGS = settings(
    max_examples=20,
    deadline=None,
    derandomize=True,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)


@settings(_CSV_SETTINGS, max_examples=5)
@given(value=st.integers(0, 2**64 - 1), zeros=st.integers(1, 5000))
@example(value=2**64 - 1, zeros=5000)
@example(value=12, zeros=18)
def test_padded_unsigned_id_keeps_every_digit(tmp_path, value, zeros):
    row = ("0" * zeros + str(value), *_ROWS[0][1:])
    annual = _read(tmp_path, _csv(rows=[row]))
    assert annual.persons["household"].tolist() == [value]


_BAD_MAP_FIELDS = {
    "source": None,
    "year": 2013.0,
    "columns": _COLUMNS | {"age": "nest"},
    "codes": {"age": None},
    "replicate_weight_columns": ("echo", "echo"),
}


@settings(_CSV_SETTINGS, max_examples=10)
@given(field=st.sampled_from(tuple(_BAD_MAP_FIELDS)), missing=st.booleans())
@example(field="replicate_weight_columns", missing=False)
@example(field="source", missing=True)
def test_recheck_each_map_field_before_access(guarded_path, field, missing):
    annual = replace(_MAP)
    if missing:
        object.__delattr__(annual, field)
    else:
        object.__setattr__(annual, field, _BAD_MAP_FIELDS[field])
    with pytest.raises(InvalidConceptMap, match="INVALID_CONCEPT_MAP"):
        _request(guarded_path, b"", concept_map=annual)


@pytest.mark.parametrize("dtype", [np.float16, np.float32])
@settings(_CSV_SETTINGS, max_examples=3)
@given(numerator=st.integers(1, 16))
@example(numerator=3)
def test_variance_uses_the_normalized_factor(tmp_path, dtype, numerator):
    factor = dtype(numerator / 8)
    design = object.__new__(ReplicateDesign)
    object.__setattr__(design, "count", 2)
    object.__setattr__(design, "factor", factor)
    object.__setattr__(design, "source", _INVENTED)
    canonical = ReplicateDesign(2, factor, _INVENTED)
    estimates = [0.1, -1.7]
    expected = replicate_variance(1, estimates, canonical)
    assert float(replicate_variance(1, estimates, design)) == expected

    row = (1, 1, 1, *_ROWS[0][3:-2], *estimates)
    acs = _read(tmp_path, _csv(rows=[row]), design=design)
    direct = AcsYear(acs.year, acs.persons, acs.replicate_weights, design)
    for result in (acs, direct):
        assert result.design is not design
        assert type(result.design.factor) is float
        assert result.design == canonical
    # Exercise the public total even if a caller bypassed storage checks.
    object.__setattr__(acs, "design", design)
    total, variance = weighted_total_with_variance(acs, [True])
    assert total == 1
    assert float(variance) == expected
    object.__delattr__(design, "source")
    with pytest.raises(
        InvalidReplicateDesign, match="INVALID_REPLICATE_DESIGN"
    ):
        weighted_total_with_variance(acs, [True])


@settings(_CSV_SETTINGS, max_examples=30)
@given(
    year=st.sampled_from(ACS_YEARS),
    field=st.sampled_from(["source", "gate", "frozen_sha256"]),
    missing=st.booleans(),
)
def test_recheck_each_lock_field_before_access(
    guarded_path, year, field, missing
):
    lock = replace(_LOCK)
    if missing:
        object.__delattr__(lock, field)
    else:
        bad = {"source": _INVENTED, "gate": " ", "frozen_sha256": "g" * 64}
        object.__setattr__(lock, field, bad[field])
    with pytest.raises(HoldoutReadRefused):
        _request(
            guarded_path,
            b"",
            year=year,
            concept_map=replace(_MAP, year=year),
            lock=lock,
        )


@pytest.mark.parametrize("column", ["mass", "nest", "echo"])
@_CSV_SETTINGS
@given(first=st.booleans(), quoted=st.booleans())
def test_signature_preserves_a_literal_mark_in_a_decoy(
    tmp_path, column, first, quoted
):
    label = "\ufeff" + column
    position = 0 if first else len(_HEADER)
    header = list(_HEADER)
    header.insert(position, label)
    rows = [list(row) for row in _ROWS]
    for i, row in enumerate(rows):
        row.insert(position, 99 + i)
    content = _csv(header, rows)
    if quoted:
        content = content.replace(label.encode(), f'"{label}"'.encode(), 1)
    assert _read(tmp_path, b"\xef\xbb\xbf" + content) == _read(tmp_path)


@_CSV_SETTINGS
@given(offset=st.integers(-1, 1))
def test_csv_field_limit_includes_undeclared_columns(tmp_path, offset):
    limit = csv.field_size_limit()
    content = _cell("decoy", "x" * (limit + offset))
    if offset > 0:
        with pytest.raises(ControlSourceUnavailable, match="invalid CSV"):
            _read(tmp_path, content)
    else:
        assert _read(tmp_path, content) == _read(tmp_path)
    assert csv.field_size_limit() == limit


@pytest.mark.parametrize("column", ["mass", "chime"])
@pytest.mark.parametrize("dtype", [None, "int64", "uint64"])
@settings(_CSV_SETTINGS, max_examples=5)
@given(value=st.integers(-(2**63), 2**63 - 1))
@example(value=2**53)
@example(value=2**53 + 1)
@example(value=2**53 + 2)
@example(value=-(2**53))
@example(value=-(2**53 + 1))
@example(value=-(2**53 + 2))
@example(value=-1)
def test_integer_weights_convert_exactly_or_refuse(
    tmp_path, column, dtype, value
):
    if dtype == "uint64":
        value %= 2**64

    def read():
        if dtype is None:
            return _read(tmp_path, _cell(column, f"{value:+018d}"))
        base = _read(tmp_path)
        frame = base.persons
        matrix = base.replicate_weights.astype(dtype)
        if column == "mass":
            frame["person_weight"] = np.array([7, 5, value], dtype=dtype)
        else:
            matrix[-1, -1] = value
        return AcsYear(2013, frame, matrix, _DESIGN)

    if int(float(value)) != value:
        with pytest.raises(ControlSourceUnavailable, match="integer weight"):
            read()
    elif column == "mass" and value < 0:
        with pytest.raises(ControlSourceUnavailable, match="person weights"):
            read()
    else:
        acs = read()
        if column == "mass":
            assert int(acs.persons["person_weight"].iat[-1]) == value
        else:
            assert int(acs.replicate_weights[-1, -1]) == value


def test_weight_token_form_after_translation_controls_rounding(tmp_path):
    odd = str(2**53 + 1)
    codes = _CODES | {"person_weight": {"3": odd, "5": "5", "7": "7"}}
    with pytest.raises(ControlSourceUnavailable, match="integer weight"):
        _read(tmp_path, concept_map=replace(_MAP, codes=codes))
    for token in (odd + ".0", odd + "e0"):
        codes["person_weight"]["3"] = token
        acs = _read(
            tmp_path,
            _cell("echo", "-" + token),
            concept_map=replace(_MAP, codes=codes),
        )
        assert acs.persons["person_weight"].iat[-1] == 2**53
        assert acs.replicate_weights[-1, 0] == -(2**53)


@_CSV_SETTINGS
@given(tail=st.integers(-10, 10))
@example(tail=1)
def test_replicate_sum_can_overflow_before_cancellation(tmp_path, tail):
    large = sys.float_info.max
    design = replace(_DESIGN, factor=1)

    def estimate(weights):
        rows = [
            (i, 1, 0, *_ROWS[0][3:-2], weight, 0)
            for i, weight in enumerate([*weights, tail])
        ]
        acs = _read(tmp_path, _csv(rows=rows), design=design)
        return weighted_total_with_variance(acs, [True] * len(rows))

    with pytest.raises(
        InvalidAcsEstimate, match="summing the weights overflowed binary64"
    ):
        estimate([large, large, -large, -large])
    assert estimate([large, -large, large, -large]) == (0, tail**2)


@pytest.mark.parametrize("year", ACS_YEARS)
@pytest.mark.parametrize(
    "gate", ["gate_imm", "gate_pop", "gate_entrant_earn", "unknown"]
)
@settings(_CSV_SETTINGS, max_examples=2)
@given(locked=st.booleans())
def test_file_closures_for_every_year_and_lock(
    tmp_path, guarded_path, year, gate, locked
):
    """Enforce docs/design/open_population.md §5.4 (OP3) before access."""
    params = dict(
        year=year,
        concept_map=replace(_MAP, year=year),
        lock=replace(_LOCK, gate=gate) if locked else None,
    )
    with pytest.raises(FiveYearFileRefused):
        _request(guarded_path, b"", file_kind="five_year", **params)
    if (
        year in (2018, 2022)
        or (year == 2014 and (not locked or gate != "gate_imm"))
        or (
            year == 2019
            and (not locked or gate not in ("gate_pop", "gate_entrant_earn"))
        )
    ):
        with pytest.raises(HoldoutReadRefused):
            _request(guarded_path, b"", **params)
    else:
        assert _read(tmp_path, **params).year == year


_TOKEN = st.text(alphabet='aQ01 ,"-_', min_size=1, max_size=8)


@_CSV_SETTINGS
@given(left=_TOKEN, right=_TOKEN, token=_TOKEN)
def test_year_specific_names_and_codes_yield_identical_frames(
    tmp_path, left, right, token
):
    def read(year, stem):
        names = [f"{year}-{stem}-{i}" for i in range(len(_HEADER))]
        labels = {"00": f"{token}-{year}-a", "01": f"{token}-{year}-b"}
        columns = dict(zip(_COLUMNS, names[: len(_COLUMNS)], strict=True))
        codes = _CODES | {
            "sex": {labels[key]: val for key, val in _CODES["sex"].items()}
        }
        annual = ConceptMap(year, columns, codes, tuple(names[-2:]), _INVENTED)
        rows = [(*row[:4], labels[row[4]], *row[5:]) for row in _ROWS]
        return _read(
            tmp_path, _csv(names, rows), year=year, concept_map=annual
        )

    first, second = read(2010, left), read(2012, right)
    assert_frame_equal(first.persons, second.persons, check_exact=True)
    assert first.persons["sex"].tolist() == ["green", "blue", "green"]
    np.testing.assert_array_equal(
        first.replicate_weights, second.replicate_weights
    )


@_CSV_SETTINGS
@given(
    rows=st.permutations(_ROWS),
    columns=st.permutations(range(len(_HEADER))),
    decoy=_TOKEN,
)
def test_permutations_decoys_and_repeat_reads(tmp_path, rows, columns, decoy):
    original = _read(tmp_path)
    ordered = []
    for row in rows:
        changed = (*row[:-3], decoy, *row[-2:])
        ordered.append([changed[i] for i in columns])
    content = _csv([_HEADER[i] for i in columns], ordered)
    acs = _read(tmp_path, content)
    repeated = _request(tmp_path / "invented.csv", content)
    assert acs == repeated == original
    assert_frame_equal(original.persons, acs.persons, check_exact=True)
    assert (
        acs.replicate_weights.tobytes() == original.replicate_weights.tobytes()
    )
    assert set(acs.persons) == set(_COLUMNS)


@_CSV_SETTINGS
@given(
    rows=st.lists(
        st.tuples(
            st.integers(0, 250),
            st.integers(-250, 250),
            st.integers(-250, 250),
            st.booleans(),
        ),
        min_size=1,
        max_size=12,
    ),
    k=st.integers(1, 9),
    factor=st.integers(1, 20),
)
def test_totals_partitions_zero_variance_and_scaling(
    tmp_path, rows, k, factor
):
    """Check exact identities for small integers within binary64 precision."""
    design = replace(_DESIGN, factor=factor)
    records = [
        (i, 1, main, *_ROWS[0][3:-2], first, second)
        for i, (main, first, second, _) in enumerate(rows)
    ]
    acs = _read(tmp_path, _csv(rows=records), design=design)
    mask = [take for *_, take in rows]
    expected = sum(w for w, _, _, take in rows if take)
    r1 = sum(x for _, x, _, take in rows if take)
    r2 = sum(y for _, _, y, take in rows if take)
    variance = factor * ((r1 - expected) ** 2 + (r2 - expected) ** 2)
    total, actual = weighted_total_with_variance(acs, mask)
    assert total == weighted_total(acs, mask) == expected
    assert actual == variance
    complement = weighted_total(acs, [not take for take in mask])
    assert total + complement == weighted_total(acs, [True] * len(rows))

    frame = acs.persons
    main = frame["person_weight"].to_numpy()
    matched = AcsYear(acs.year, frame, np.column_stack([main, main]), design)
    assert weighted_total_with_variance(matched, mask) == (total, 0)
    assert (
        replicate_variance(total, [r1, r2], replace(design, factor=2 * factor))
        == 2 * variance
    )
    frame["person_weight"] = main * k
    scaled = AcsYear(acs.year, frame, acs.replicate_weights * k, design)
    assert weighted_total_with_variance(scaled, mask) == (
        total * k,
        variance * k**2,
    )


@settings(max_examples=25, deadline=None, derandomize=True)
@given(
    center=st.integers(-1000, 1000),
    estimates=st.lists(st.integers(-1000, 1000), min_size=1, max_size=12),
    factor=st.integers(1, 50),
)
def test_arbitrary_design_counts_and_multipliers(center, estimates, factor):
    design = ReplicateDesign(len(estimates), factor, _INVENTED)
    expected = factor * sum((r - center) ** 2 for r in estimates)
    assert replicate_variance(center, estimates, design) == expected
    with pytest.raises(InvalidReplicateDesign):
        replicate_variance(center, estimates[:-1], design)


@settings(_CSV_SETTINGS, max_examples=5)
@given(cut=st.integers(0, 12))
@example(cut=0)
@example(cut=4)
def test_restoring_bytes_after_eof_cannot_complete_the_parse(
    tmp_path, monkeypatch, cut
):
    """Restore the pinned file between parsing and verification."""
    path = tmp_path / "invented.csv"
    content = _csv(rows=_ROWS[:2])
    prefix = _csv(rows=_ROWS[:1])
    parse = reader._parse_year

    def shortened(*args):
        path.write_bytes(content[: len(prefix) + cut])
        try:
            return parse(*args)
        finally:
            path.write_bytes(content)

    with monkeypatch.context() as patch:
        patch.setattr(reader, "_parse_year", shortened)
        with pytest.raises(
            ControlSourceUnavailable,
            match="CONTROL_SOURCE_UNAVAILABLE: .*changed",
        ):
            _read(tmp_path, content)
    stable = _request(path, content)
    assert stable.persons["household"].tolist() == [2, 10]
    assert weighted_total(stable, [True, True]) == 8


@pytest.mark.parametrize("unread", [0, 1])
def test_success_requires_observed_eof_even_if_the_digest_matches(
    tmp_path, monkeypatch, unread
):
    content = _csv()
    control = _read(tmp_path, content)

    def stop_early(text, capacity, concept_map):
        size = len(content) - unread
        assert text.buffer.read1(size) == content[:size]
        return control.persons, control.replicate_weights

    monkeypatch.setattr(reader, "_parse_year", stop_early)
    with pytest.raises(ControlSourceUnavailable, match="changed"):
        _read(tmp_path, content)


def test_first_eof_ends_reads_and_hashing():
    stream = io.BytesIO(b"first")
    tracked = reader._HashedInput(stream)
    assert tracked.read1(0) == b""
    assert tracked.read1() == b"first"
    assert tracked.read1() == b""
    stream.write(b"later")
    stream.seek(len(b"first"))
    assert tracked.read1() == b""
    assert stream.tell() == len(b"first")
    assert tracked.digest.hexdigest() == _digest(b"first")


@settings(_CSV_SETTINGS, max_examples=4)
@given(split=st.integers(1, 16))
@example(split=1)
def test_hashes_the_entire_second_pass_even_on_errors(
    tmp_path, monkeypatch, split
):
    path = tmp_path / "only.csv"
    content = _cell("decoy", "x" * 10000)
    for changed in (
        content.replace(b"hill", b"lake", 1),
        content.replace(b"x" * split + b",2,6", b"y" * split + b",2,6"),
        content[:-1],
        b"\xff" + content[1:],
        content + _csv(rows=[_ROWS[0]]),
    ):
        assert changed != content
        with monkeypatch.context() as patch:
            patch.setattr(reader, "_CHUNK_ROWS", 1)
            stream = _serve(patch, path, content, changed)
            with pytest.raises(ControlSourceUnavailable, match="changed"):
                _request(path, content)
            assert stream.closed
            assert stream.passes == [content, changed]


@settings(_CSV_SETTINGS, max_examples=6)
@given(rows=st.permutations(_ROWS))
def test_both_constructors_freeze_the_matrix_and_return_views(tmp_path, rows):
    original = _read(tmp_path, _csv(rows=rows))
    source = original.replicate_weights.copy()
    direct = AcsYear(2013, original.persons, source, _DESIGN)
    source[:] = 888
    for annual in (original, direct):
        view = annual.replicate_weights
        assert not view.flags.writeable
        assert view is not annual.replicate_weights
        assert np.shares_memory(view, annual.replicate_weights)
        assert not np.shares_memory(view, source)
        with pytest.raises(ValueError):
            view[0, 0] = 123
        with pytest.raises(ValueError):
            view.flags.writeable = True
        assert annual.replicate_weights[0, 0] == 9


def _chunk_rows():
    return [
        [index, 1, index + 1, *_ROWS[index % 3][3:-2], index, -index]
        for index in range(7)
    ]


@settings(_CSV_SETTINGS, max_examples=5)
@given(order=st.permutations(range(7)), count=st.integers(3, 6))
@example(order=[4, 1, 6, 0, 3, 5, 2], count=3)
def test_every_replicate_follows_its_person_across_chunks(
    tmp_path, monkeypatch, order, count
):
    names = tuple(f"echo{i}" for i in range(count))
    rows = _chunk_rows()
    for i, row in enumerate(rows):
        row[-2:] = [i * count + j for j in reversed(range(count))]
    content = _csv((*_HEADER[:-2], *reversed(names)), [rows[i] for i in order])
    empty = np.empty

    def allocate(*args, **kwargs):
        result = empty(*args, **kwargs)
        if result.shape == (len(rows), count) and result.dtype == float:
            # Make a missed write observable regardless of allocator reuse.
            result.fill(np.nan)
        return result

    with monkeypatch.context() as patch:
        patch.setattr(reader, "_CHUNK_ROWS", 2)
        patch.setattr(np, "empty", allocate)
        annual = _read(
            tmp_path,
            content,
            concept_map=replace(_MAP, replicate_weight_columns=names),
            design=replace(_DESIGN, count=count),
        )
    assert annual.persons["household"].tolist() == list(range(len(rows)))
    expected = np.arange(len(rows) * count).reshape(len(rows), count)
    np.testing.assert_array_equal(annual.replicate_weights, expected)


@settings(_CSV_SETTINGS, max_examples=4)
@given(limit=st.integers(46, 60))
@example(limit=50)
def test_chunk_character_limit_accumulates_complete_rows(
    tmp_path, monkeypatch, limit
):
    rows = _chunk_rows()[:6]
    content = _csv(rows=rows)
    lengths = []
    select = reader._selected_columns

    def record(text, columns, count):
        frame = select(text, columns, count)
        lengths.append(len(frame))
        return frame

    with monkeypatch.context() as patch:
        patch.setattr(reader, "_CHUNK_CHARS", limit)
        patch.setattr(reader, "_selected_columns", record)
        _read(tmp_path, content)
    assert lengths == [2, 2, 2]


@settings(_CSV_SETTINGS, max_examples=3)
@given(ending=st.sampled_from(["\n", "\r", "\r\n"]))
@example(ending="\r\n")
def test_every_chunk_replays_the_complete_quoted_header(
    tmp_path, monkeypatch, ending
):
    label = "two" + ending + "lines"
    columns = _COLUMNS | {"extra": label}
    header = (*columns.values(), "decoy", *_REPS)
    rows = _chunk_rows()
    monkeypatch.setattr(reader, "_CHUNK_ROWS", 2)
    assert _read(
        tmp_path,
        _csv(header, rows),
        concept_map=replace(_MAP, columns=columns),
    ) == _read(tmp_path, _csv(rows=rows))


@settings(_CSV_SETTINGS, max_examples=6)
@given(order=st.permutations(range(7)), token=_TOKEN)
@example(order=list(reversed(range(7))), token='a,"')
def test_chunk_size_preserves_sorted_people_and_weights(
    tmp_path, monkeypatch, order, token
):
    rows = _chunk_rows()
    for i, row in enumerate(rows):
        row[_HEADER.index("petal")] = f'{i},"{token}\r\nnext\nend\r'
        row[_HEADER.index("decoy")] = token + "\n\n"
    expected = _read(tmp_path, _csv(rows=rows))
    content = _csv(rows=[rows[i] for i in order])
    for size in (1, 2, 3, len(rows), len(rows) + 1):
        with monkeypatch.context() as patch:
            patch.setattr(reader, "_CHUNK_ROWS", size)
            actual = _read(tmp_path, content)
        assert actual == expected
        assert actual.persons["extra"].tolist() == [row[9] for row in rows]
        np.testing.assert_array_equal(
            actual.replicate_weights, [[i, -i] for i in range(len(rows))]
        )


@pytest.mark.parametrize("position", [0, 3, 6])
@settings(_CSV_SETTINGS, max_examples=2)
@given(key=st.sampled_from(["household", "person_number"]))
def test_all_chunks_decide_id_spelling_and_bounds(
    tmp_path, monkeypatch, position, key
):
    monkeypatch.setattr(reader, "_CHUNK_ROWS", 2)
    index = list(_COLUMNS).index(key)
    rows = _chunk_rows()
    for i, row in enumerate(rows):
        row[:2] = [1, 1]
        row[index] = str(2**53 + i)
    rows[1][index] = "007"
    rows[2][index] = "7"
    rows[position][index] = "west"
    rows[4][index] = str(2**64)
    rows[5][index] = "-1"
    text = _read(tmp_path, _csv(rows=rows)).persons[key]
    assert text.dtype == object
    assert text.tolist() == sorted(row[index] for row in rows)

    rows[2][index] = "8"
    rows[4][index] = str(2**53 + 1)
    rows[5][index] = "9"
    rows[position][index] = str(2**64 - 1)
    unsigned = _read(tmp_path, _csv(rows=rows)).persons[key]
    assert unsigned.dtype == np.dtype("uint64")
    assert unsigned.tolist() == sorted(int(row[index]) for row in rows)
    rows[5][index] = "-1"
    with pytest.raises(ControlSourceUnavailable, match="outside integer"):
        _read(tmp_path, _csv(rows=rows))
    rows[position][index] = str(-(2**63))
    signed = _read(tmp_path, _csv(rows=rows)).persons[key]
    assert signed.dtype == np.dtype("int64")
    assert signed.tolist() == sorted(int(row[index]) for row in rows)
    rows[position][index] = str(2**64)
    with pytest.raises(ControlSourceUnavailable, match="outside integer"):
        _read(tmp_path, _csv(rows=rows))


_BAD_CHUNK = (
    ("color", "unknown", "unknown code"),
    ("mass", -1, "person weights"),
    ("echo", "1e500", "finite"),
    ("echo", "nan", "weight text"),
    ("chime", "1e-500", "underflow"),
    ("echo", 2**53 + 1, "integer weight"),
    ("rings", -1, "negative age"),
    ("garden", " ", "nontext"),
    ("decoy", "a\0b", "NUL"),
    ("width", None, "row width"),
    ("blank", None, "row width"),
    ("duplicate", None, "duplicate household"),
)


@pytest.mark.parametrize("column,token,message", _BAD_CHUNK)
@settings(_CSV_SETTINGS, max_examples=3)
@given(position=st.sampled_from([0, 3, 6]))
def test_refuses_an_error_in_any_chunk(
    tmp_path, monkeypatch, column, token, message, position
):
    monkeypatch.setattr(reader, "_CHUNK_ROWS", 2)
    rows = _chunk_rows()
    if column == "width":
        rows[position].append("undeclared")
    elif column == "blank":
        rows[position] = []
    elif column == "duplicate":
        other = 6 if position == 0 else 0
        rows[position][0] = f"{other:03d}"
    else:
        rows[position][_HEADER.index(column)] = token
    with pytest.raises(ControlSourceUnavailable, match=message):
        _read(tmp_path, _csv(rows=rows))


@pytest.mark.parametrize("ending", [b"\r", b"\n", b"\r\n"])
@settings(_CSV_SETTINGS, max_examples=2)
@given(terminated=st.booleans())
def test_counts_lines_across_blocks_and_respects_character_limit(
    tmp_path, monkeypatch, ending, terminated
):
    content = _csv().replace(b"\r\n", ending)
    if not terminated:
        content = content[: -len(ending)]
    expected = _read(tmp_path)
    monkeypatch.setattr(reader, "_BLOCK_BYTES", 1)
    monkeypatch.setattr(reader, "_CHUNK_CHARS", 1)
    assert _read(tmp_path, content) == expected


@settings(_CSV_SETTINGS, max_examples=6)
@given(order=st.permutations(range(3)))
def test_fsum_keeps_small_weights_in_any_file_order(
    tmp_path, monkeypatch, order
):
    monkeypatch.setattr(reader, "_CHUNK_ROWS", 1)
    rows = [
        [i, 1, w, *_ROWS[0][3:-2], w, w] for i, w in enumerate((2**53, 1, 1))
    ]
    annual = _read(tmp_path, _csv(rows=[rows[i] for i in order]))
    assert weighted_total_with_variance(annual, [True] * 3) == (2**53 + 2, 0)


@pytest.mark.parametrize("limit", ["rows", "characters"])
@settings(_CSV_SETTINGS, max_examples=4)
@given(order=st.permutations(range(7)), size=st.integers(1, 3))
@example(order=list(reversed(range(7))), size=1)
def test_sort_reuses_one_matrix_and_parses_bounded_chunks(
    tmp_path, monkeypatch, order, size, limit
):
    rows = _chunk_rows()
    content = _csv(rows=[rows[i] for i in order])
    matrices = []
    lengths = []
    empty = np.empty
    read_csv = pd.read_csv

    def allocate(*args, **kwargs):
        result = empty(*args, **kwargs)
        if result.shape == (len(rows), len(_REPS)) and result.dtype == float:
            matrices.append(result)
        return result

    def record(*args, **kwargs):
        frame = read_csv(*args, **kwargs)
        lengths.append(len(frame))
        return frame

    with monkeypatch.context() as patch:
        if limit == "rows":
            patch.setattr(reader, "_CHUNK_ROWS", size)
        else:
            patch.setattr(reader, "_CHUNK_CHARS", 1)
            size = 1
        patch.setattr(reader, "_BLOCK_BYTES", 1)
        patch.setattr(np, "empty", allocate)
        patch.setattr(pd, "read_csv", record)
        annual = _read(tmp_path, content)
    assert lengths == [
        min(size, len(rows) - i) for i in range(0, len(rows), size)
    ]
    assert len(matrices) == 1
    assert not matrices[0].flags.writeable
    assert np.shares_memory(annual.replicate_weights, matrices[0])
    np.testing.assert_array_equal(
        annual.replicate_weights, [[i, -i] for i in range(len(rows))]
    )


def test_parsers_must_agree_on_chunk_row_count(tmp_path, monkeypatch):
    read_csv = pd.read_csv

    def drop_row(*args, **kwargs):
        return read_csv(*args, **kwargs).iloc[:-1]

    monkeypatch.setattr(pd, "read_csv", drop_row)
    with pytest.raises(ControlSourceUnavailable, match="row count"):
        _read(tmp_path)


@pytest.mark.parametrize(
    "column", ["age", "household", "tie", "person_weight"]
)
@settings(_CSV_SETTINGS, max_examples=3)
@given(position=st.integers(0, 2))
def test_direct_construction_checks_scalar_cells(tmp_path, column, position):
    original = _read(tmp_path)
    for bad in (True, pd.NA, np.array([1])):
        frame = original.persons
        values = frame[column].to_numpy(dtype=object, copy=True)
        values[position] = bad
        frame[column] = pd.Series(values, dtype=object)
        with pytest.raises(ControlSourceUnavailable):
            AcsYear(2013, frame, original.replicate_weights, _DESIGN)


@settings(_CSV_SETTINGS, max_examples=12)
@given(column=st.sampled_from([*_COLUMNS.values(), *_REPS]))
def test_checks_the_entire_header_before_column_selection(tmp_path, column):
    for header in (
        [name for name in _HEADER if name != column],
        [*_HEADER, " "],
        [*_HEADER, "decoy"],
    ):
        with pytest.raises(
            ControlSourceUnavailable, match="missing or duplicate column"
        ):
            _read(tmp_path, _csv(header, []))
