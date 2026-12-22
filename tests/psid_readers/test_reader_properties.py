"""Property tests of the PSID readers' invariants, on invented records.

PSID use follows the project's data-access record.

Each property writes an invented setup file and record file into a fresh
temporary folder and reads them through the readers' internal entry
point with an invented registry entry.  The invariants are those stated
in the modules' docstrings.
"""

from __future__ import annotations

import hashlib
import tempfile
from pathlib import Path

import pandas as pd
from hypothesis import HealthCheck, Phase, given, settings
from hypothesis import strategies as st

from populace_dynamics.data import psid, psid_work_hours, psid_worker_status
from populace_dynamics.data.psid_setup_verifier import (
    PsidReadError,
    SetupMismatch,
    _parse_setup,
    verify_setup,
)
from tests.psid_readers import invented

SETTINGS = settings(
    max_examples=40,
    deadline=None,
    phases=(Phase.explicit, Phase.reuse, Phase.generate, Phase.shrink),
    suppress_health_check=(HealthCheck.too_slow,),
)
WAVE = invented.WAVE
LOW, HIGH = invented.HOURS_RANGE
HOURS_CODES = st.one_of(
    st.just(0),
    st.integers(LOW, HIGH),
    st.sampled_from(invented.HOURS_MISSING),
)
STATUS_CODES = st.sampled_from((1, 2, 3, 8, 9, 0))
WORKED_CODES = st.sampled_from((0, 1, 5, 8, 9))
FILLER = st.integers(0, 999)


@st.composite
def role(draw, *, present: bool = True) -> dict:
    """One role's documented codes; an absent spouse gets code 0."""

    if not present:
        return {"hours": 0, "status": 0, "worked": draw(WORKED_CODES)}
    status = draw(STATUS_CODES)
    worked = draw(WORKED_CODES)
    return {"hours": draw(HOURS_CODES), "status": status, "worked": worked}


@st.composite
def family(draw, interview: int) -> dict:
    spouse = draw(st.sampled_from((1, 5)))
    return {
        "interview": interview,
        "spouse": spouse,
        "reference_person": draw(role()),
        "spouse_role": draw(role(present=spouse == 1)),
        "filler": draw(FILLER),
    }


@st.composite
def families(draw, *, max_size: int = 12) -> list[dict]:
    ids = draw(
        st.lists(
            st.integers(1, 99999), min_size=1, max_size=max_size, unique=True
        )
    )
    return [draw(family(interview)) for interview in ids]


def _line(fam: dict, *, filler=None) -> str:
    head, spouse = fam["reference_person"], fam["spouse_role"]
    return invented.full_record(
        fam["interview"],
        spouse=fam["spouse"],
        hours=(head["hours"], spouse["hours"]),
        status=(head["status"], spouse["status"]),
        worked=(head["worked"], spouse["worked"]),
        filler=fam["filler"] if filler is None else filler,
    )


def _read_both(folder: Path, lines: list[str]):
    setup, records, sha = invented.write_family(folder, lines)
    hours = psid_work_hours._read(
        invented.hours_entry(sha), WAVE, setup, records
    )
    status = psid_worker_status._read(
        invented.worker_status_entry(sha), WAVE, setup, records
    )
    return hours, status


def _hours_oracle(code: int, present: bool) -> tuple[str, object]:
    if not present:
        return "no_spouse", pd.NA
    if code in invented.HOURS_MISSING:
        return "missing", pd.NA
    if code == 0:
        return "not_working", 0
    return "reported", code


def _status_oracle(code: int, worked: int, present: bool) -> str:
    if not present:
        return "no_spouse"
    if code == 0:
        return {
            0: "no_job_in_hours_year",
            1: "no_job_in_hours_year",
            5: "not_working",
            8: "missing",
            9: "missing",
        }[worked]
    return {
        1: "employee",
        2: "both",
        3: "self_employed",
        8: "missing",
        9: "missing",
    }[code]


# 1. One row per record, in input order; 2. closed statuses; 3. missing
# never becomes zero (checked against an independent oracle).
@SETTINGS
@given(fams=families())
def test_one_row_per_record_closed_statuses_and_missing(fams):
    with tempfile.TemporaryDirectory() as folder:
        hours, status = _read_both(Path(folder), [_line(f) for f in fams])
    ids = [f["interview"] for f in fams]
    assert hours["interview"].tolist() == ids
    assert status["interview"].tolist() == ids
    for column in ("reference_person", "spouse"):
        assert set(hours[f"{column}_hours_status"]) <= set(
            psid_work_hours.STATUSES
        )
        assert set(status[f"{column}_worker_status"]) <= set(
            psid_worker_status.STATUSES
        )
    for i, fam in enumerate(fams):
        for column, key, present in (
            ("reference_person", "reference_person", True),
            ("spouse", "spouse_role", fam["spouse"] == 1),
        ):
            codes = fam[key]
            want_status, want_hours = _hours_oracle(codes["hours"], present)
            assert hours[f"{column}_hours_status"].iloc[i] == want_status
            got = hours[f"{column}_hours"].iloc[i]
            if want_hours is pd.NA:
                assert got is pd.NA
            else:
                assert got == want_hours
            assert status[f"{column}_worker_status"].iloc[i] == _status_oracle(
                codes["status"], codes["worked"], present
            )
            assert (
                status[f"{column}_worker_status_code"].iloc[i]
                == codes["status"]
            )


@SETTINGS
@given(
    fams=families(max_size=8),
    data=st.data(),
)
def test_duplicate_or_nonpositive_interview_raises(fams, data):
    lines = [_line(f) for f in fams]
    if data.draw(st.booleans(), label="duplicate") and len(fams) > 1:
        source = data.draw(st.integers(0, len(fams) - 1))
        target = data.draw(
            st.integers(0, len(fams) - 1).filter(lambda i: i != source)
        )
        copy = dict(fams[target], interview=fams[source]["interview"])
        lines[target] = _line(copy)
        kind = "duplicate interview number"
    else:
        target = data.draw(st.integers(0, len(fams) - 1))
        bad = data.draw(st.integers(-9999, 0))
        lines[target] = _line(dict(fams[target], interview=bad))
        kind = (
            "undocumented code" if bad < 0 else "non-positive interview number"
        )
    for reader in ("hours", "status"):
        with tempfile.TemporaryDirectory() as folder:
            setup, records, sha = invented.write_family(Path(folder), lines)
            with invented.rejects(PsidReadError) as caught:
                if reader == "hours":
                    entry = invented.hours_entry(sha)
                    psid_work_hours._read(entry, WAVE, setup, records)
                else:
                    entry = invented.worker_status_entry(sha)
                    psid_worker_status._read(entry, WAVE, setup, records)
        assert (caught.value.kind, caught.value.variable) == (kind, "XID")


# 4. Undocumented codes and blanks raise, with no digit of the planted value.
PLANTS = {
    "XHRA": st.sampled_from(invented.UNDOCUMENTED_HOURS),
    "XHRB": st.sampled_from(invented.UNDOCUMENTED_HOURS),
    "XSPP": st.sampled_from((2, 3, 4, 6, 7, 8, 9)),
    "XWSA": st.sampled_from((4, 5, 6, 7)),
    "XWSB": st.sampled_from((4, 5, 6, 7)),
    "XWKA": st.sampled_from((2, 3, 4, 6, 7)),
    "XWKB": st.sampled_from((2, 3, 4, 6, 7)),
}
READS = {
    "XHRA": ("hours",),
    "XHRB": ("hours",),
    "XSPP": ("hours", "status"),
    "XWSA": ("status",),
    "XWSB": ("status",),
    "XWKA": ("status",),
    "XWKB": ("status",),
}


def _planted(fam: dict, variable: str, value) -> str:
    fields = {
        "XHRA": ("reference_person", "hours"),
        "XHRB": ("spouse_role", "hours"),
        "XWSA": ("reference_person", "status"),
        "XWSB": ("spouse_role", "status"),
        "XWKA": ("reference_person", "worked"),
        "XWKB": ("spouse_role", "worked"),
    }
    fam = {**fam, "spouse": 1}
    if variable == "XSPP":
        fam["spouse"] = value
    else:
        key, field = fields[variable]
        fam[key] = {**fam[key], field: value}
    return _line(fam)


@SETTINGS
@given(fams=families(max_size=8), data=st.data())
def test_undocumented_codes_and_blanks_raise_without_values(fams, data):
    variable = data.draw(st.sampled_from(sorted(PLANTS)), label="variable")
    blank = data.draw(st.booleans(), label="blank")
    width = next(e - s + 1 for n, s, e, _ in invented.LAYOUT if n == variable)
    value = " " * width if blank else data.draw(PLANTS[variable])
    target = data.draw(st.integers(0, len(fams) - 1), label="target")
    # Every other record keeps a present spouse, so the planted record
    # is the only one at fault.
    lines = [
        _line({**f, "spouse": 1, "spouse_role": f["reference_person"]})
        for f in fams
    ]
    lines[target] = _planted(
        {**fams[target], "spouse_role": fams[target]["reference_person"]},
        variable,
        value,
    )
    for reader in READS[variable]:
        with tempfile.TemporaryDirectory() as folder:
            setup, records, sha = invented.write_family(Path(folder), lines)
            with invented.rejects(PsidReadError) as caught:
                if reader == "hours":
                    entry = invented.hours_entry(sha)
                    psid_work_hours._read(entry, WAVE, setup, records)
                else:
                    entry = invented.worker_status_entry(sha)
                    psid_worker_status._read(entry, WAVE, setup, records)
        error = caught.value
        expected = "blank field" if blank else "undocumented code"
        assert (error.kind, error.variable, error.rows) == (
            expected,
            variable,
            1,
        )
        if not blank:
            invented.assert_clean(error, value)
        message = str(error)
        assert not set(str(value).strip()) & set(message)


# 5. Only registered columns reach the result: unregistered bytes change
# nothing.
@SETTINGS
@given(fams=families(), other=FILLER)
def test_only_registered_columns_reach_the_result(fams, other):
    with tempfile.TemporaryDirectory() as folder:
        first = _read_both(Path(folder), [_line(f) for f in fams])
    with tempfile.TemporaryDirectory() as folder:
        second = _read_both(
            Path(folder), [_line(f, filler=other) for f in fams]
        )
    assert list(first[0].columns) == list(psid_work_hours.COLUMNS)
    assert list(first[1].columns) == list(psid_worker_status.COLUMNS)
    pd.testing.assert_frame_equal(first[0], second[0])
    pd.testing.assert_frame_equal(first[1], second[1])


# 6. The verifier refuses any change.
REGISTERED = [
    (name, start, end, label)
    for name, start, end, label in invented.LAYOUT
    if name != "XFILL"
]
EXPECTED = {
    name: (label, start, end) for name, start, end, label in REGISTERED
}


@SETTINGS
@given(data=st.data())
def test_verifier_refuses_a_flipped_byte(data):
    text = invented.setup_text().encode("ascii")
    sha = hashlib.sha256(text).hexdigest()
    position = data.draw(st.integers(0, len(text) - 1), label="position")
    bit = data.draw(st.integers(0, 7), label="bit")
    changed = bytearray(text)
    changed[position] ^= 1 << bit
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "setup.sps"
        path.write_bytes(bytes(changed))
        with invented.rejects(SetupMismatch) as caught:
            verify_setup(path, sha256=sha, variables=EXPECTED)
    assert caught.value.kind == "sha256"


def _rewritten(layout) -> tuple[Path, str, tempfile.TemporaryDirectory]:
    folder = tempfile.TemporaryDirectory()
    text = invented.setup_text(layout).encode("ascii")
    path = Path(folder.name) / "setup.sps"
    path.write_bytes(text)
    return path, hashlib.sha256(text).hexdigest(), folder


@SETTINGS
@given(
    index=st.integers(0, len(REGISTERED) - 1),
    extra=st.text(alphabet="ABCDEFGHIJKLMNOPQRSTUVWXYZ", min_size=1),
    data=st.data(),
)
def test_verifier_refuses_a_changed_label(index, extra, data):
    layout = list(invented.LAYOUT)
    name, start, end, label = REGISTERED[index]
    at = data.draw(st.integers(0, len(label)), label="at")
    changed = label[:at] + extra + label[at:]
    layout[layout.index(REGISTERED[index])] = (name, start, end, changed)
    path, sha, folder = _rewritten(layout)
    with folder:
        with invented.rejects(SetupMismatch) as caught:
            verify_setup(path, sha256=sha, variables=EXPECTED)
    assert (caught.value.kind, caught.value.variable) == ("label", name)


@SETTINGS
@given(
    index=st.integers(0, len(REGISTERED) - 1),
    shift=st.integers(-3, 30).filter(lambda d: d != 0),
    which=st.sampled_from(("both", "start", "end")),
)
def test_verifier_refuses_a_shifted_column(index, shift, which):
    layout = list(invented.LAYOUT)
    name, start, end, label = REGISTERED[index]
    new_start = start + shift if which in ("both", "start") else start
    new_end = end + shift if which in ("both", "end") else end
    if new_start < 1 or new_end < 1:
        new_start, new_end = start + abs(shift), end + abs(shift)
    layout[layout.index(REGISTERED[index])] = (name, new_start, new_end, label)
    path, sha, folder = _rewritten(layout)
    with folder:
        with invented.rejects(SetupMismatch) as caught:
            verify_setup(path, sha256=sha, variables=EXPECTED)
    assert (caught.value.kind, caught.value.variable) == ("columns", name)


# 7. Determinism.
@SETTINGS
@given(fams=families())
def test_two_reads_give_equal_frames(fams):
    with tempfile.TemporaryDirectory() as folder:
        lines = [_line(f) for f in fams]
        first = _read_both(Path(folder), lines)
        second = _read_both(Path(folder), lines)
    pd.testing.assert_frame_equal(first[0], second[0])
    pd.testing.assert_frame_equal(first[1], second[1])


@SETTINGS
@given(
    widths=st.lists(st.integers(1, 30), min_size=1, max_size=20),
    newline=st.sampled_from([b"\n", b"\r", b"\r\n"]),
    suffix=st.sampled_from([b"\xff", b"  SPACES  ", "É".encode()]),
)
def test_parser_agrees_with_psid(widths, newline, suffix):
    start = 1
    layout = []
    for i, width in enumerate(widths):
        layout.append((f"VAR{i}", start, start + width - 1, f"ITEM {i} END"))
        start += width
    data = (
        invented.setup_text(layout)
        .encode()
        .replace(b"END", suffix)
        .replace(b"\n", newline)
    )
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "setup.sps"
        path.write_bytes(data)
        parsed, labels = _parse_setup(data)
        assert parsed == list(
            psid.parse_sps_layout(path)
            .iloc[:, :3]
            .itertuples(index=False, name=None)
        )
        assert dict(labels) == psid.parse_sps_labels(path)


@SETTINGS
@given(
    fams=families(),
    data=st.data(),
    newline=st.sampled_from(["\n", "\r\n"]),
    trailing=st.booleans(),
)
def test_arbitrary_filler_bytes(fams, data, newline, trailing):
    lines = [_line(f) for f in fams]
    with tempfile.TemporaryDirectory() as folder:
        expected = _read_both(Path(folder), lines)
        setup, records, sha = invented.write_family(
            Path(folder), lines, newline=newline, trailing=trailing
        )
        byte = st.integers(0, 255).filter(lambda b: b != 10)
        body = bytearray(records.read_bytes())
        for i in range(len(lines)):
            offset = i * (invented.WIDTH + len(newline)) + 5
            body[offset : offset + 3] = bytes(
                data.draw(st.lists(byte, min_size=3, max_size=3))
            )
        records.write_bytes(body)
        hours = psid_work_hours._read(
            invented.hours_entry(sha), WAVE, setup, records
        )
        status = psid_worker_status._read(
            invented.worker_status_entry(sha), WAVE, setup, records
        )
        pd.testing.assert_frame_equal(hours, expected[0])
        pd.testing.assert_frame_equal(status, expected[1])


@SETTINGS
@given(
    fams=families(),
    data=st.data(),
    newline=st.sampled_from(["\n", "\r\n"]),
    trailing=st.booleans(),
)
def test_one_bad_width(fams, data, newline, trailing):
    lines = [_line(f) for f in fams]
    i = data.draw(st.integers(0, len(lines) - 1))
    delta = data.draw(st.integers(1, invented.WIDTH))
    lines[i] = (
        lines[i][:-delta]
        if data.draw(st.booleans())
        else lines[i] + "0" * delta
    )
    if not lines[-1]:
        trailing = True
    with tempfile.TemporaryDirectory() as folder:
        setup, records, sha = invented.write_family(
            Path(folder), lines, newline=newline, trailing=trailing
        )
        for module, entry in (
            (psid_work_hours, invented.hours_entry),
            (psid_worker_status, invented.worker_status_entry),
        ):
            with invented.rejects(PsidReadError) as caught:
                module._read(entry(sha), WAVE, setup, records)
            assert (caught.value.kind, caught.value.rows) == (
                "record width",
                1,
            )
