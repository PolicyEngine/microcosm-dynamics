"""Tests of the completed-schooling reader, on invented files.

PSID use follows the project's data-access record.

Every setup and record file that these tests use is invented and lies in
a temporary folder. Some tests need no file. The two items keep the names
and labels of the registration of H1. Their columns, the interview
number's item and every value are invented. The records' widths and
columns say nothing about the real file.
"""

from __future__ import annotations

import ast
import hashlib
import inspect
import sys
import tempfile
import types
import warnings
from pathlib import Path

import pandas as pd
import pytest
from hypothesis import HealthCheck, Phase, given, settings
from hypothesis import strategies as st

from populace_dynamics.data import psid_completed_schooling as schooling
from populace_dynamics.data.psid_setup_verifier import (
    PsidReadError,
    SetupMismatch,
    VerifiedLayout,
    family_file_paths,
)
from tests.psid_readers import invented

WAVE = 2023
RP, SP = "ER85780", "ER85781"
RP_LABEL, SP_LABEL = "COMPLETED ED-RP", "COMPLETED ED-SP"
LABELS = {RP: RP_LABEL, SP: SP_LABEL}
VARIABLES = {"reference_person": RP, "spouse": SP}
ID_LABEL = "INVENTED FAMILY INTERVIEW NUMBER"
#: (name, start, end, label): an invented layout, 18 bytes wide.
LAYOUT = (
    ("XID", 1, 5, ID_LABEL),
    ("XFILL", 6, 8, "INVENTED ITEM BEFORE"),
    (RP, 9, 10, RP_LABEL),
    ("XGAP", 11, 12, "INVENTED ITEM BETWEEN"),
    (SP, 13, 14, SP_LABEL),
    ("XEND", 15, 18, "INVENTED ITEM AFTER"),
)
COLUMNS = [
    "interview",
    "reference_person_schooling_years",
    "reference_person_schooling_status",
    "reference_person_schooling_raw",
    "spouse_schooling_years",
    "spouse_schooling_status",
    "spouse_schooling_raw",
]


class _OnlyTwoEntries(dict):
    """A registry entry that refuses every key but the two allowed."""

    def __getitem__(self, key):
        assert key in ("setup", "interview")
        return super().__getitem__(key)


def _record(interview, rp="12", sp="12", *, fill="   ", gap="  "):
    return f"{interview:>5}{fill}{rp:>2}{gap}{sp:>2}" + "    "


@pytest.fixture
def family(tmp_path, monkeypatch):
    """Write one invented family file, pin its setup, and return a reader."""

    def write(records, **options):
        return _write(tmp_path, monkeypatch, records, **options)

    return write


def _write(
    folder,
    monkeypatch,
    records,
    *,
    layout=LAYOUT,
    setup=None,
    newline="\n",
    trailing=True,
    **changes,
):
    text = invented.setup_text(layout) if setup is None else setup
    base = Path(folder) / "family" / str(WAVE)
    base.mkdir(parents=True, exist_ok=True)
    setup_path = base / f"FAM{WAVE}ER.sps"
    records_path = base / f"FAM{WAVE}ER.txt"
    setup_path.write_bytes(text.encode())
    body = newline.join(records) + (newline if trailing else "")
    records_path.write_bytes(body.encode("latin-1"))
    entry = _OnlyTwoEntries(
        setup={"sha256": hashlib.sha256(text.encode()).hexdigest()},
        interview={
            "variable": "XID",
            "label": ID_LABEL,
            "start": 1,
            "end": 5,
            "valid_range": (1, 99999),
            **changes,
        },
    )
    monkeypatch.setitem(schooling.REGISTRY, WAVE, entry)

    def read(**kwargs):
        return schooling.read_completed_schooling(
            WAVE, data_dir=folder, **kwargs
        )

    read.setup, read.records = setup_path, records_path
    return read


def _role(frame, role):
    years = [
        None if pd.isna(value) else int(value)
        for value in frame[f"{role}_schooling_years"]
    ]
    return list(
        zip(
            years,
            frame[f"{role}_schooling_status"],
            frame[f"{role}_schooling_raw"],
            strict=True,
        )
    )


# Record every file opened while a read is running. An audit hook cannot
# be removed, so it stays idle outside _opened().
_OPENS = []
_WATCHING = [False]


def _hook(event, args):
    if _WATCHING[0] and event == "open":
        _OPENS.append(args[0])


sys.addaudithook(_hook)


def _opened(call):
    """Run ``call`` and return its result or error, and the files opened."""
    _OPENS.clear()
    _WATCHING[0] = True
    try:
        result = call()
    except Exception as error:
        result = error
    finally:
        _WATCHING[0] = False
    # Python itself may open code files while it runs a function.
    code = (".py", ".pyc", ".so")
    return result, [
        Path(path)
        for path in _OPENS
        if not (isinstance(path, str) and path.endswith(code))
    ]


# The fields.


def test_result_shape_and_order_of_rows(family):
    records = [_record(907, "12", "16"), _record(11, " 1", "17")]
    frame = family([*records, _record(500, "13", " 9")])()
    assert list(frame.columns) == COLUMNS == list(schooling.COLUMNS)
    assert frame.index.tolist() == [0, 1, 2]
    assert frame["interview"].tolist() == [907, 11, 500]
    assert frame["interview"].dtype == "int64"
    for role in schooling.ROLES:
        assert frame[f"{role}_schooling_years"].dtype == "Int64"
        status = frame[f"{role}_schooling_status"]
        assert tuple(status.cat.categories) == (
            "classified",
            "not_classified",
        )
        assert all(type(raw) is str for raw in frame[f"{role}_schooling_raw"])
    assert _role(frame, "reference_person") == [
        (12, "classified", "12"),
        (1, "classified", " 1"),
        (13, "classified", "13"),
    ]
    assert _role(frame, "spouse") == [
        (16, "classified", "16"),
        (17, "classified", "17"),
        (9, "classified", " 9"),
    ]


@pytest.mark.parametrize("role", ["reference_person", "spouse"])
@pytest.mark.parametrize(
    "raw,years",
    [
        # On each edge of the range, and just beyond it.
        (" 1", 1),
        ("17", 17),
        (" 0", None),
        ("18", None),
        # A leading zero, and a space after the digits.
        ("01", 1),
        ("09", 9),
        ("1 ", 1),
        ("00", None),
        ("0 ", None),
        # A blank, a negative number, a fraction, letters, all nines.
        ("  ", None),
        ("-1", None),
        ("+1", None),
        (".5", None),
        ("5.", None),
        ("QZ", None),
        ("1Q", None),
        ("99", None),
        # Whitespace other than the ASCII space, and bytes beyond ASCII.
        # The superscript two passes str.isdigit().
        ("\t1", None),
        ("1\r", None),
        ("\xa01", None),
        ("1\xb2", None),
        ("\xff1", None),
        ("1\x00", None),
    ],
)
def test_each_field_text(family, role, raw, years):
    other = "spouse" if role == "reference_person" else "reference_person"
    fields = {"rp": raw} if role == "reference_person" else {"sp": raw}
    frame = family([_record(7, **fields)])()
    status = "not_classified" if years is None else "classified"
    assert _role(frame, role) == [(years, status, raw)]
    assert _role(frame, other) == [(12, "classified", "12")]


def test_wider_field_keeps_fraction_and_inner_space(family):
    # The reference person's item now takes columns 6 to 10.
    layout = [LAYOUT[0], (RP, 6, 10, RP_LABEL), *LAYOUT[3:]]
    texts = [" 12.5", " 1 2 ", "00012", " 12  ", "00018", "10012", "1e001"]
    frame = family(
        [
            f"{number:>5}{text}  12    "
            for number, text in enumerate(texts, start=1)
        ],
        layout=layout,
    )()
    assert _role(frame, "reference_person") == [
        (None, "not_classified", " 12.5"),
        (None, "not_classified", " 1 2 "),
        (12, "classified", "00012"),
        (12, "classified", " 12  "),
        (None, "not_classified", "00018"),
        (None, "not_classified", "10012"),
        (None, "not_classified", "1e001"),
    ]


def test_blank_and_fraction_among_ordinary_values(family):
    layout = [
        ("XID", 1, 5, ID_LABEL),
        (RP, 6, 9, RP_LABEL),
        (SP, 10, 13, SP_LABEL),
        ("XEND", 14, 14, "INVENTED ITEM AFTER"),
    ]
    fields = [" 12 ", "    ", "   9", "12.5", "  16", " 0.5", "   0"]
    columns = {"reference_person": fields, "spouse": fields[::-1]}
    numbers = [31, 32, 33, 34, 35, 36, 37]
    frame = family(
        [
            f"{number:>5}{first}{second}."
            for number, first, second in zip(
                numbers, *columns.values(), strict=True
            )
        ],
        layout=layout,
    )()
    assert frame["interview"].tolist() == numbers
    ordinary = {" 12 ": 12, "   9": 9, "  16": 16}
    for role, texts in columns.items():
        assert _role(frame, role) == [
            (
                (text_years, "classified", text)
                if (text_years := ordinary.get(text)) is not None
                else (None, "not_classified", text)
            )
            for text in texts
        ]
        # The blank, the two fractions and the zero, and nothing else.
        status = frame[f"{role}_schooling_status"]
        assert status.value_counts().to_dict() == {
            "classified": 3,
            "not_classified": 4,
        }
        years = frame[f"{role}_schooling_years"]
        assert not years.eq(0).fillna(False).any()
    # The interview number has no status, so no count includes it.
    assert [name for name in frame if "status" in name] == [
        "reference_person_schooling_status",
        "spouse_schooling_status",
    ]


def test_roles_are_independent(family):
    read = family(
        [
            _record(1, "12", "  "),
            _record(2, "  ", "16"),
            _record(3, "99", "QZ"),
            _record(4, " 8", "14"),
        ]
    )
    frame = read()
    assert _role(frame, "reference_person") == [
        (12, "classified", "12"),
        (None, "not_classified", "  "),
        (None, "not_classified", "99"),
        (8, "classified", " 8"),
    ]
    assert _role(frame, "spouse") == [
        (None, "not_classified", "  "),
        (16, "classified", "16"),
        (None, "not_classified", "QZ"),
        (14, "classified", "14"),
    ]


def test_value_cut_in_two_by_the_setup_columns(family):
    """The reader takes the setup's columns, and only those.

    The record holds "12" in columns 10 and 11, across the end of the
    item's columns 9 and 10. The field's text is then " 1". The reader
    has no way to see that a digit was cut off, so it shows that text. A
    setup file with other columns has another hash and is refused.
    """
    cut = "    7   " + " 12 " + "12" + "    "
    read = family([cut])
    assert _role(read(), "reference_person") == [(1, "classified", " 1")]
    shifted = [
        (name, start + 1, end + 1, label) if name == RP else row
        for row in LAYOUT
        for name, start, end, label in [row]
    ]
    read.setup.write_bytes(invented.setup_text(shifted).encode())
    with invented.rejects(SetupMismatch) as caught:
        read()
    assert caught.value.kind == "sha256"
    # The same record under a setup whose columns hold the whole value.
    assert _role(family([cut], layout=shifted)(), "reference_person") == [
        (12, "classified", "12")
    ]


def test_character_cut_in_two_by_the_setup_columns(family):
    # The two bytes of one UTF-8 letter, on both sides of column 10.
    letter = "\u00e9".encode().decode("latin-1")
    frame = family(["    7   " + "1" + letter + " 12" + "    "])()
    assert _role(frame, "reference_person") == [
        (None, "not_classified", "1" + letter[0])
    ]


def test_very_long_run_of_digits(family):
    # Python refuses to turn more than 4,300 digits into a number.
    width = 5000
    layout = [
        ("XID", 1, 5, ID_LABEL),
        (RP, 6, 5 + width, RP_LABEL),
        (SP, 6 + width, 7 + width, SP_LABEL),
    ]
    texts = ["9" * width, "1".ljust(width, "0"), "12".zfill(width)]
    texts += ["0" * width, "18".zfill(width)]
    frame = family(
        [f"{n:>5}{text}12" for n, text in enumerate(texts, start=1)],
        layout=layout,
    )()
    rows = _role(frame, "reference_person")
    assert [years for years, _, _ in rows] == [None, None, 12, None, None]
    assert [status == "classified" for _, status, _ in rows] == [
        False,
        False,
        True,
        False,
        False,
    ]
    assert all(
        raw == text for (_, _, raw), text in zip(rows, texts, strict=True)
    )


def test_roles_follow_the_labels_when_the_spouse_comes_first(family):
    layout = [
        LAYOUT[0],
        LAYOUT[1],
        (SP, 9, 10, SP_LABEL),
        LAYOUT[3],
        (RP, 13, 14, RP_LABEL),
        LAYOUT[5],
    ]
    # In this layout, _record's first field is the spouse's.
    frame = family(
        [_record(1, "12", "16"), _record(2, " 0", " 8")], layout=layout
    )()
    assert _role(frame, "reference_person") == [
        (16, "classified", "16"),
        (8, "classified", " 8"),
    ]
    assert _role(frame, "spouse") == [
        (12, "classified", "12"),
        (None, "not_classified", " 0"),
    ]


def test_silent_about_unclassified_fields(family, capfd):
    records = [_record(35678, "QZ", "  "), _record(12, "99", " 0")]
    # Here the reference person's item takes columns 6 to 10.
    wide = [LAYOUT[0], (RP, 6, 10, RP_LABEL), *LAYOUT[3:]]
    reads = (
        (
            lambda: family(records)(),
            [
                (None, "not_classified", "QZ"),
                (None, "not_classified", "99"),
            ],
        ),
        (
            lambda: family(["   12  999  12    "], layout=wide)(),
            [(None, "not_classified", "  999")],
        ),
    )
    for read, expected in reads:
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            frame = read()
        assert capfd.readouterr() == ("", "")
        assert _role(frame, "reference_person") == expected
        assert frame.attrs == {}
        assert all(frame[name].attrs == {} for name in frame)


def test_neighbours_are_not_read(family):
    plain = family([_record(7)])()
    changed = family([_record(7, fill="1\xff9", gap="99")])()
    pd.testing.assert_frame_equal(plain, changed)


# Finding the items.


def _relabel(variable, label):
    return [
        (name, start, end, label if name == variable else old)
        for name, start, end, old in LAYOUT
    ]


def _stops_before_records(read, kind, variable):
    error, opened = _opened(read)
    assert type(error) is SetupMismatch
    assert (error.kind, error.variable) == (kind, variable)
    invented.assert_clean(error, "35678")
    assert opened == [read.setup]


@pytest.mark.parametrize("variable", [RP, SP])
@pytest.mark.parametrize(
    "change",
    [
        lambda label: label[:-1] + "Q",
        lambda label: label[:-1],
        lambda label: label + "S",
        lambda label: label.replace(" ", "  "),
        lambda label: label.replace(" ", ""),
        lambda label: label.replace(" ", "\t"),
        lambda label: label + " ",
        lambda label: " " + label,
        lambda label: label.lower(),
        lambda label: label[:-1] + label[-1].lower(),
        lambda label: label.replace("-", "\u2011"),
    ],
    ids=[
        "one-character",
        "one-short",
        "one-long",
        "two-spaces",
        "no-space",
        "tab",
        "space-after",
        "space-before",
        "lower-case",
        "one-lower",
        "hyphen",
    ],
)
def test_label_off_by_one_character(family, variable, change):
    label = change(LABELS[variable])
    read = family([_record(35678)], layout=_relabel(variable, label))
    _stops_before_records(read, "label", variable)


@pytest.mark.parametrize("variable", [RP, SP])
@pytest.mark.parametrize(
    "change",
    [
        lambda label: label + " ",
        lambda label: " " + label,
        lambda label: label.replace(" ", "  "),
        lambda label: label.lower(),
        lambda label: label + "S",
    ],
    ids=["space-after", "space-before", "two-spaces", "lower-case", "longer"],
)
@pytest.mark.parametrize("carrier", ["XFILL", "XEND"])
def test_near_duplicate_label_elsewhere_is_no_match(
    family, variable, change, carrier
):
    """Only an exact copy counts as a second carrier, before or after."""
    records = [_record(907, "12", " 0"), _record(11, "QZ", "17")]
    expected = family(records)()
    layout = _relabel(carrier, change(LABELS[variable]))
    pd.testing.assert_frame_equal(family(records, layout=layout)(), expected)


@pytest.mark.parametrize("variable", [RP, SP])
def test_missing_label(family, variable):
    lines = invented.setup_text(LAYOUT).split("\n")
    text = "\n".join(
        line
        for line in lines
        if not (line.split()[:1] == [variable] and '"' in line)
    )
    read = family([_record(35678)], setup=text)
    _stops_before_records(read, "absent", variable)


@pytest.mark.parametrize("variable", [RP, SP])
@pytest.mark.parametrize("carrier", ["XFILL", "XEND"])
def test_label_carried_twice(family, variable, carrier):
    layout = _relabel(carrier, LABELS[variable])
    read = family([_record(35678)], layout=layout)
    _stops_before_records(read, "ambiguous label", variable)


@pytest.mark.parametrize("variable", [RP, SP])
def test_label_on_another_variable(family, variable):
    label = LABELS[variable]
    layout = [
        (name, start, end, {variable: "OTHER", "XEND": label}.get(name, old))
        for name, start, end, old in LAYOUT
    ]
    read = family([_record(35678)], layout=layout)
    _stops_before_records(read, "label", variable)


def test_labels_swapped_between_roles(family):
    layout = [
        (name, start, end, {RP: SP_LABEL, SP: RP_LABEL}.get(name, old))
        for name, start, end, old in LAYOUT
    ]
    read = family([_record(35678)], layout=layout)
    _stops_before_records(read, "label", RP)


@pytest.mark.parametrize("variable", [RP, SP, "XID"])
@pytest.mark.parametrize("block", ["columns", "labels"])
def test_variable_declared_twice(family, variable, block):
    lines = invented.setup_text(LAYOUT).split("\n")
    found = next(
        i
        for i, line in enumerate(lines)
        if line.split()[:1] == [variable]
        and ('"' in line) == (block == "labels")
    )
    lines.insert(found, lines[found])
    read = family([_record(35678)], setup="\n".join(lines))
    _stops_before_records(read, "duplicate", variable)


def test_item_without_columns(family):
    lines = invented.setup_text(LAYOUT).split("\n")
    text = "\n".join(
        line
        for line in lines
        if not (line.split()[:1] == [SP] and '"' not in line)
    )
    _stops_before_records(family([_record(35678)], setup=text), "absent", SP)


@pytest.mark.parametrize("columns", [(10, 9), (0, 2)])
def test_impossible_columns(family, columns):
    layout = [
        (name, *columns, label) if name == RP else row
        for row in LAYOUT
        for name, _, _, label in [row]
    ]
    read = family([_record(35678)], layout=layout)
    _stops_before_records(read, "columns", RP)


@pytest.mark.parametrize(
    "changes,kind",
    [
        ({"label": "INVENTED OTHER"}, "label"),
        ({"start": 2}, "columns"),
        ({"end": 4}, "columns"),
        ({"variable": "XNONE"}, "absent"),
    ],
)
def test_interview_item_comes_from_the_registry(family, changes, kind):
    read = family([_record(35678)], **changes)
    _stops_before_records(read, kind, changes.get("variable", "XID"))


def test_interview_label_carried_twice(family):
    read = family([_record(35678)], layout=_relabel("XFILL", ID_LABEL))
    _stops_before_records(read, "ambiguous label", "XID")


def test_quoted_lines_after_the_label_block(family):
    after = f"""VALUE LABELS
   {RP}    "{RP_LABEL}"
   XEND       "{SP_LABEL}"
   .
"""
    read = family(
        [_record(7, "12", "16")], setup=invented.setup_text(LAYOUT) + after
    )
    frame = read()
    assert _role(frame, "reference_person") == [(12, "classified", "12")]
    assert _role(frame, "spouse") == [(16, "classified", "16")]


def test_unparsable_setup(family):
    read = family([_record(35678)], setup="DATA LIST /\n.\n")
    _stops_before_records(read, "unparsable", None)


def test_registered_items_and_setup_hash(tmp_path, monkeypatch):
    # The names and labels as the registration of H1 prints them.
    assert schooling._ITEMS == {
        2023: {
            "reference_person": ("ER85780", "COMPLETED ED-RP"),
            "spouse": ("ER85781", "COMPLETED ED-SP"),
        }
    }
    # With the real registry entry, an invented setup has the wrong hash.
    entry = dict(schooling.REGISTRY[WAVE])
    assert entry["setup"]["file"] == "FAM2023ER.sps"
    read = _write(tmp_path, monkeypatch, [_record(35678)])
    monkeypatch.setitem(schooling.REGISTRY, WAVE, entry)
    _stops_before_records(read, "sha256", None)


# The files.


def test_wrong_setup_hash(family):
    read = family([_record(35678)])
    read.setup.write_bytes(read.setup.read_bytes() + b"\n")
    _stops_before_records(read, "sha256", None)


def test_records_hash(family):
    read = family([_record(35678, "QZ")])
    digest = hashlib.sha256(read.records.read_bytes()).hexdigest()
    expected = read()
    pd.testing.assert_frame_equal(read(records_sha256=digest), expected)
    upper = read(records_sha256=digest.upper())
    pd.testing.assert_frame_equal(upper, expected)
    # Checked before the split: these bytes would also fail the width.
    read.records.write_bytes(b"35678QZ")
    with invented.rejects(PsidReadError, "QZ") as caught:
        read(records_sha256=digest)
    error = caught.value
    assert (error.kind, error.variable) == ("records hash", None)


def test_opens_each_file_once_and_nothing_else(family):
    read = family([_record(11), _record(12)])
    frame, opened = _opened(read)
    assert isinstance(frame, pd.DataFrame)
    assert opened == [read.setup, read.records]
    assert opened == list(family_file_paths(WAVE, read.setup.parents[2]))


def test_second_start_of_the_same_read(family):
    read = family([_record(11, " 0", "QZ"), _record(9, "12", "  ")])
    before = (read.setup.read_bytes(), read.records.read_bytes())
    first, _ = _opened(read)
    # A refused read in between leaves nothing behind.
    with invented.rejects(PsidReadError):
        read(records_sha256="0" * 64)
    second, opened = _opened(read)
    pd.testing.assert_frame_equal(first, second)
    assert opened == [read.setup, read.records]
    assert (read.setup.read_bytes(), read.records.read_bytes()) == before
    # The caller's changes to one result do not reach the next.
    first.loc[:, "spouse_schooling_raw"] = "changed"
    pd.testing.assert_frame_equal(read(), second)


@pytest.mark.parametrize("trailing", [True, False])
def test_cr_lf(family, trailing):
    records = [_record(11, " 0", "QZ"), _record(9, "12", "  ")]
    expected = family(records)()
    frame = family(records, newline="\r\n", trailing=trailing)()
    pd.testing.assert_frame_equal(frame, expected)


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
@pytest.mark.parametrize(
    "change", [lambda row: row[:-1], lambda row: row + "9"], ids=["-", "+"]
)
def test_record_width(family, newline, change):
    rows = [_record(35678, "QZ"), _record(12), _record(13)]
    rows[0], rows[2] = change(rows[0]), change(rows[2])
    with invented.rejects(PsidReadError, "QZ") as caught:
        family(rows, newline=newline)()
    error = caught.value
    assert (error.kind, error.variable, error.rows) == (
        "record width",
        None,
        2,
    )


def test_no_records(family):
    with invented.rejects(PsidReadError) as caught:
        family([], trailing=False)()
    assert caught.value.kind == "no records"


@pytest.mark.parametrize(
    "numbers,kind,rows",
    [
        ((35678, 22, 35678), "duplicate interview number", 2),
        ((35678, 0, 22), "non-positive interview number", 1),
        ((35678, -9, 22), "undocumented code", 1),
        ((35678, "", 22), "blank field", 1),
        ((35678, "QZR", 22), "undocumented code", 1),
    ],
)
def test_interview_numbers(family, numbers, kind, rows):
    with invented.rejects(PsidReadError) as caught:
        family([_record(number) for number in numbers])()
    error = caught.value
    assert (error.kind, error.variable, error.rows) == (kind, "XID", rows)


def test_interview_number_comes_from_the_columns_of_the_setup_file(family):
    layout = [
        ("XLEAD", 1, 1, "INVENTED LEADING DIGIT"),
        ("XID", 2, 6, ID_LABEL),
    ]
    layout += [("XFILL", 7, 8, "INVENTED ITEM BEFORE"), *LAYOUT[2:]]
    # The first digit isn't the interview number's.
    records = ["900007  12  16    ", "800011   8  12    "]
    frame = family(records, layout=layout, start=2, end=6)()
    assert frame["interview"].tolist() == [7, 11]
    assert _role(frame, "reference_person") == [
        (12, "classified", "12"),
        (8, "classified", " 8"),
    ]


def test_interview_number_above_the_registered_range(family):
    assert family([_record(6)], valid_range=(1, 6))()[
        "interview"
    ].tolist() == [6]
    with invented.rejects(PsidReadError) as caught:
        family([_record(6), _record(7)], valid_range=(1, 6))()
    error = caught.value
    assert (error.kind, error.variable, error.rows) == (
        "undocumented code",
        "XID",
        1,
    )


@pytest.mark.parametrize("gone", ["setup", "records"])
def test_absent_file(family, gone):
    read = family([_record(35678)])
    path = getattr(read, gone)
    path.rename(path.with_suffix(".moved"))
    error, opened = _opened(read)
    assert type(error) is FileNotFoundError
    assert opened == []


@pytest.mark.parametrize("wave", [2021, 1111, 0])
def test_unregistered_wave(tmp_path, wave):
    with invented.rejects(PsidReadError) as caught:
        schooling.read_completed_schooling(wave, data_dir=tmp_path)
    assert caught.value.kind == "unregistered wave"


@pytest.mark.parametrize("wave", [True, None, "2023", 2023.0])
def test_wave_that_is_not_an_integer(tmp_path, wave):
    with invented.rejects(TypeError, match="^wave must be an integer$"):
        schooling.read_completed_schooling(wave, data_dir=tmp_path)


# Errors.


@pytest.mark.parametrize("inside", [False, True])
@pytest.mark.parametrize("site", ["frame", "text", "read"])
def test_no_value_in_a_library_error(family, monkeypatch, site, inside):
    read = family([_record(35678, "QZ", "~\xff")])
    record = read.records.read_bytes()
    original = Path.read_bytes

    def fail(*args, **kwargs):
        error = ValueError(record)
        error.saved = record
        if hasattr(error, "add_note"):  # Python 3.10 has no notes.
            error.add_note("planted note 35678")
        raise error

    def fail_read(path):
        if path == read.records:
            raise OSError(record)
        return original(path)

    if site == "frame":
        monkeypatch.setattr(pd, "Categorical", fail)
    elif site == "text":
        monkeypatch.setattr(schooling, "_years", fail)
    else:
        monkeypatch.setattr(Path, "read_bytes", fail_read)
    with pytest.raises(PsidReadError) as caught:
        if inside:
            try:
                raise RuntimeError(record)
            except RuntimeError:
                read()
        else:
            read()
    error = caught.value
    invented.assert_clean(
        error,
        record,
        "35678",
        "QZ",
        b"~\xff",
        "~\xff",
        "~\ufffd",
        "planted",
    )
    assert error.kind == (
        "unreadable records" if site == "read" else "internal error"
    )
    # The planted error is the one that the reader met.
    planted = "OSError" if site == "read" else "ValueError"
    assert error.fault.startswith(f"{planted} at ")
    assert error.__context__ is error.__cause__ is None
    assert error.__suppress_context__ is True


def test_step_refusal_inside_a_read_shows_no_value(family, monkeypatch):
    """No file can cause this: the setup check gives columns that fit.

    If columns beyond the record got through anyway, the step's refusal
    would reach the caller as an internal error, without a value.
    """
    read = family([_record(35678, "QZ")])
    columns = {"XID": (1, 5), RP: (18, 20), SP: (13, 14)}
    monkeypatch.setattr(
        schooling, "_layout", lambda *args: VerifiedLayout(columns, 18)
    )
    with invented.rejects(PsidReadError, "QZ") as caught:
        read()
    assert caught.value.kind == "internal error"
    assert caught.value.fault.startswith(
        "ValueError at psid_completed_schooling.py:"
    )


def test_source_rules():
    """No raise inside a handler, no bare raise and no note on an error."""
    tree = ast.parse(Path(schooling.__file__).read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler):
            assert not any(isinstance(n, ast.Raise) for n in ast.walk(node))
        if isinstance(node, ast.Raise):
            assert node.exc is not None
        if isinstance(node, ast.Call):
            assert getattr(node.func, "attr", None) != "add_note"


def test_one_public_function():
    public = [
        name
        for name in schooling.__all__
        if isinstance(getattr(schooling, name), types.FunctionType)
    ]
    assert public == ["read_completed_schooling"]
    reader = schooling.read_completed_schooling
    assert str(inspect.signature(reader.__wrapped__)) == (
        "(wave: 'int', *, data_dir: 'str | Path | None' = None, "
        "records_sha256: 'str | None' = None) -> 'pd.DataFrame'"
    )


def test_docstring_states_the_range_as_our_assumption():
    text = " ".join(schooling.__doc__.split())
    assert len(schooling.__doc__.splitlines()) <= 45
    for words in (
        "completed years",
        "Each of the two items is found by its label",
        "also reads the family's interview number, as the key alone",
        "not degrees",
        "1 to 17",
        "our assumption",
        "haven't checked it against the PSID's codes",
        "not_classified",
        "H1",
    ):
        assert words in text


# The step for one field.


def _step(value, width=2):
    return schooling._years(value, width, wave=WAVE, variable=RP)


@pytest.mark.parametrize(
    "value,kind",
    [
        (True, "true or false, not text"),
        (False, "true or false, not text"),
        (3, "whole number, not text"),
        (123, "whole number, not text"),
        (3.5, "decimal number, not text"),
        (3.0, "decimal number, not text"),
        (float("nan"), "decimal number, not text"),
        (None, "no value, not text"),
        (b"12", "not text"),
        (["1", "2"], "not text"),
        (pd.NA, "not text"),
        (type("Text", (str,), {})("12"), "subclass of text, not plain text"),
        ("", "text of another length than the field"),
        ("3", "text of another length than the field"),
        ("012", "text of another length than the field"),
        ("123", "text of another length than the field"),
        ("12 ", "text of another length than the field"),
    ],
)
def test_step_refuses_by_name(value, kind):
    with invented.rejects(PsidReadError) as caught:
        _step(value)
    error = caught.value
    assert (error.kind, error.variable, error.wave, error.rows) == (
        kind,
        RP,
        WAVE,
        None,
    )
    assert error.args == (f"PSID 2023 family file, ER85780: {kind}",)
    assert set(vars(error)) == {"wave", "variable", "kind", "rows", "fault"}


def _accepted(width):
    """Every accepted text of one width, built up from the seventeen years."""
    texts = {}
    for years in range(1, 18):
        for length in range(len(str(years)), width + 1):
            digits = str(years).zfill(length)
            for before in range(width - length + 1):
                texts[" " * before + digits.ljust(width - before)] = years
    return texts


def test_step_on_every_two_byte_text():
    accepted = _accepted(2)
    found = {}
    for first in range(256):
        for second in range(256):
            text = chr(first) + chr(second)
            years = _step(text)
            if years is not None:
                assert type(years) is int
                found[text] = years
    assert found == accepted
    assert len(found) == 9 * 3 + 8


@settings(
    max_examples=100,
    deadline=None,
    database=None,
    phases=(Phase.explicit, Phase.generate, Phase.shrink),
    suppress_health_check=(HealthCheck.too_slow,),
)
@given(data=st.data(), width=st.integers(1, 5))
def test_any_text_comes_back_and_years_only_for_the_range(data, width):
    # A line feed ends a record, so no field of a record can hold one.
    any_byte = st.characters(max_codepoint=255, exclude_characters="\n")
    accepted = _accepted(width)
    texts = st.one_of(
        st.text(any_byte, min_size=width, max_size=width),
        st.text(" 0123456789", min_size=width, max_size=width),
        st.sampled_from(sorted(accepted)),
        st.integers(0, 10**width - 1).map(lambda n: str(n).rjust(width)),
        # Just beyond each edge. A field of one byte holds only the 0.
        st.sampled_from(["0", "18"][:width]).map(lambda t: t.rjust(width)),
    )
    rows = data.draw(st.lists(st.tuples(texts, texts), min_size=1, max_size=6))
    layout = [
        ("XID", 1, 5, ID_LABEL),
        (RP, 6, 5 + width, RP_LABEL),
        (SP, 6 + width, 5 + 2 * width, SP_LABEL),
        ("XEND", 6 + 2 * width, 6 + 2 * width, "INVENTED ITEM AFTER"),
    ]
    records = [
        f"{number:>5}{rp}{sp}." for number, (rp, sp) in enumerate(rows, 1)
    ]
    with (
        tempfile.TemporaryDirectory() as folder,
        pytest.MonkeyPatch.context() as patch,
    ):
        frame = _write(folder, patch, records, layout=layout)()
    for index, role in enumerate(("reference_person", "spouse")):
        assert _role(frame, role) == [
            (
                accepted.get(row[index]),
                "classified" if row[index] in accepted else "not_classified",
                row[index],
            )
            for row in rows
        ]
