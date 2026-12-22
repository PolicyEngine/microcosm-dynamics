"""Test item definitions, routing and fixed columns with invented families."""

import hashlib
import re
from collections import Counter
from dataclasses import fields, replace
from decimal import Decimal
from itertools import product

import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from populace_dynamics.data import (
    employer_dc,
    family_income,
    psid_income_wealth,
)
from populace_dynamics.data import psid_income_items as reader
from populace_dynamics.data import psid_income_items_registry as reg

# The same commands and layout as PSID's own setup files.
INVENTED_SETUP = b"""*****************
   Label : INVENTED families
****************.

FILE HANDLE PSID / NAME = '[PATH]\\INVENTED.TXT' LRECL = 7 .
DATA LIST FILE = PSID FIXED /
   ER1 1 - 2 ER2 3 - 5
   ER3 6 - 6 ER4 7 - 7
   .

   EXECUTE .

   FORMATS
   ER2 (F3.0)
   .
   VARIABLE LABELS
   ER1 "Interview"
   ER2 "Benefit"
   ER3 "Period"
   ER4 "Plan type"
   .
"""
INVENTED_ITEMS = (
    reg.Item(
        "family",
        0,
        "interview",
        "ER1",
        "Interview",
        1,
        2,
        3,
        "Family interview number",
        "identifier",
        (reg.Code(1, 99, "Interview number", "reported"),),
    ),
    reg.Item(
        "head",
        0,
        "benefit",
        "ER2",
        "Benefit",
        3,
        5,
        4,
        "How much do you receive?",
        "head_period",
        (
            reg.Code(0, 0, "Inap. No benefit", "not_applicable"),
            reg.Code(1, 996, "Amount", "reported"),
            reg.Code(997, 997, "$997 or more", "top_code"),
            reg.Code(998, 998, "DK", "dont_know"),
            reg.Code(999, 999, "NA", "not_ascertained"),
        ),
    ),
    reg.Item(
        "head",
        0,
        "period",
        "ER3",
        "Period",
        6,
        6,
        4,
        "For what period?",
        "code",
        (
            reg.Code(1, 1, "Week", "reported"),
            reg.Code(2, 2, "Month", "reported"),
        ),
    ),
    reg.Item(
        "head",
        1,
        "type",
        "ER4",
        "Plan type",
        7,
        7,
        5,
        "What determines the pension benefit?",
        "code",
        (
            reg.Code(1, 1, "Formula", "formula"),
            reg.Code(2, 2, "Account", "account"),
            reg.Code(3, 3, "Both", "both"),
            reg.Code(4, 4, "Type unclear", "unverified", ("account", "both")),
        ),
    ),
)
INVENTED_WAVE = reg.Wave(
    2099,
    "family/2099/INVENTED_setup.sps",
    hashlib.sha256(INVENTED_SETUP).hexdigest(),
    "family/2099/INVENTED_codebook.pdf",
    hashlib.sha256(b"INVENTED").hexdigest(),
    INVENTED_ITEMS,
    ("head_benefit_annual",),
    ("Amounts retain the reported period.",),
)


def _install(monkeypatch, entry):
    monkeypatch.setitem(reg.REGISTRY, entry.wave, entry)
    monkeypatch.setitem(reg._REVIEW, entry.wave, reg._signature(entry))


@pytest.fixture(scope="module")
def INVENTED_path(tmp_path_factory):
    path = tmp_path_factory.mktemp("INVENTED") / INVENTED_WAVE.setup
    path.parent.mkdir(parents=True)
    path.write_bytes(INVENTED_SETUP)
    return path


@pytest.fixture(autouse=True)
def INVENTED_install(request, monkeypatch):
    # Keep the module's setup file read-only. Restore the two tables after
    # each test so the actual wave comparisons cannot see the invented wave.
    if "INVENTED_path" in request.fixturenames:
        _install(monkeypatch, INVENTED_WAVE)


def INVENTED_record(interview, amount=27, period=2, plan=1):
    return f"{interview:02d}{amount:03d}{period}{plan}".encode("ascii")


def _read(path, records, **kwargs):
    return reader.read_family_items(
        2099, setup_path=path, records=records, **kwargs
    )


def test_units_missing_codes_top_code_and_inclusive_width(INVENTED_path):
    records = [
        INVENTED_record(5),
        INVENTED_record(2, 997),
        INVENTED_record(3, 998),
        INVENTED_record(4, 999),
    ]
    frame = _read(INVENTED_path, records)
    assert frame["interview"].tolist() == [5, 2, 3, 4]
    assert frame["head_benefit"].tolist()[:2] == [27, 997]
    assert frame["head_benefit"].isna().tolist() == [False, False, True, True]
    assert frame["head_benefit_state"].tolist() == [
        "reported",
        "top_code",
        "dont_know",
        "not_ascertained",
    ]
    assert frame.attrs["units"]["head_benefit"] == "head_period"
    assert frame["head_period"].tolist() == [2] * 4
    assert reg.adjudicate(INVENTED_ITEMS[1], 997).meaning == "top_code"


@settings(deadline=None, derandomize=True)
@given(
    st.lists(
        st.tuples(
            st.integers(1, 99),
            st.integers(1, 997),
            st.integers(1, 2),
            st.integers(1, 3),
        ),
        min_size=1,
        max_size=15,
        unique_by=lambda row: row[0],
    )
)
def test_preserves_every_family_value_and_period(INVENTED_path, families):
    records = [INVENTED_record(*row) for row in families]
    frame = _read(INVENTED_path, records)
    for name, values in zip(
        ("interview", "head_benefit", "head_period", "head_1_type"),
        zip(*families, strict=True),
        strict=True,
    ):
        assert frame[name].tolist() == list(values)
    assert frame.attrs["units"]["head_benefit"] == "head_period"
    pd.testing.assert_frame_equal(frame, _read(INVENTED_path, records))
    reverse = _read(INVENTED_path, reversed(records))
    pd.testing.assert_frame_equal(
        frame.reset_index(drop=True), reverse.iloc[::-1].reset_index(drop=True)
    )


@settings(deadline=None, derandomize=True)
@given(st.integers(0, 40), st.sampled_from((b"", b"\n", b"\r\n")))
def test_only_a_whole_family_record_reads(INVENTED_path, length, ending):
    """Refuse a cut record, and two families joined on one line."""
    families = b"".join(INVENTED_record(number) for number in range(1, 7))
    record = families[:length] + ending
    if length == 7:
        assert _read(INVENTED_path, [record])["interview"].tolist() == [1]
    else:
        with pytest.raises(reg.ItemError, match="Expected 7 bytes, got"):
            _read(INVENTED_path, [record], concepts=("head_benefit",))


def test_record_length_comes_from_the_setup(INVENTED_path, monkeypatch):
    entry = replace(INVENTED_WAVE, items=INVENTED_ITEMS[:2])
    entry = replace(
        entry, items=(entry.items[0], replace(entry.items[1], unit="dollars"))
    )
    _install(monkeypatch, entry)
    assert max(item.end for item in entry.items) == 5
    assert reg.verify_setup(2099, INVENTED_path) == 7


def test_duplicate_interview_refuses(INVENTED_path):
    with pytest.raises(reg.ItemError, match="family interview"):
        _read(INVENTED_path, [INVENTED_record(1), INVENTED_record(1, 42)])


def test_reordering_definitions_preserves_families(INVENTED_path, monkeypatch):
    records = [INVENTED_record(2), INVENTED_record(1, 5)]
    expected = _read(INVENTED_path, records)
    entry = replace(INVENTED_WAVE, items=INVENTED_ITEMS[::-1])
    monkeypatch.setitem(reg.REGISTRY, 2099, entry)
    pd.testing.assert_frame_equal(
        _read(INVENTED_path, records), expected, check_like=True
    )


class INVENTED_Bytes(bytes):
    def __getitem__(self, index):
        return b"0"


class INVENTED_Int(int):
    pass


class INVENTED_Code(reg.Code):
    pass


class INVENTED_Item(reg.Item):
    pass


class INVENTED_Wave(reg.Wave):
    pass


def test_requires_exact_records_and_entries(INVENTED_path):
    with pytest.raises(reg.ItemError, match="Expected exact bytes"):
        _read(INVENTED_path, [INVENTED_Bytes(INVENTED_record(1))])
    with pytest.raises(reg.ItemError, match="Expected exact Wave"):
        reg.validate(_as_subclass(INVENTED_WAVE, INVENTED_Wave))
    item = INVENTED_ITEMS[1]
    impostor = _as_subclass(item, INVENTED_Item)
    with pytest.raises(reg.ItemError, match="Expected exact Item"):
        reg.validate(replace(INVENTED_WAVE, items=(impostor,)))
    with pytest.raises(reg.ItemError, match="Expected exact Item"):
        reg.adjudicate(impostor, 1)
    codes = (_as_subclass(item.codes[0], INVENTED_Code), *item.codes[1:])
    with pytest.raises(reg.ItemError, match="Expected exact Code"):
        _validate_replacement(1, codes=codes)


def _as_subclass(obj, cls):
    return cls(*(getattr(obj, field.name) for field in fields(obj)))


@pytest.mark.parametrize("invalid", [True, 1.0, INVENTED_Int(1)])
def test_rejects_integer_lookalikes(INVENTED_path, invalid):
    with pytest.raises(reg.ItemError, match="Expected exact int"):
        reg.wave_registry(invalid if invalid is True else type(invalid)(2099))
    with pytest.raises(reg.ItemError, match="Expected exact number"):
        reg.adjudicate(INVENTED_ITEMS[1], invalid)
    for field in ("start", "end", "page", "slot"):
        with pytest.raises(reg.ItemError, match="Expected exact int"):
            _validate_replacement(3, **{field: invalid})
    code = replace(INVENTED_ITEMS[3].codes[0], low=invalid)
    with pytest.raises(reg.ItemError, match="Expected exact number"):
        _validate_replacement(3, codes=(code,))


def _validate_replacement(index, **changes):
    items = list(INVENTED_ITEMS)
    items[index] = replace(items[index], **changes)
    reg.validate(replace(INVENTED_WAVE, items=tuple(items)))


@settings(deadline=None, derandomize=True)
@given(st.integers(1, 40), st.integers(1, 10))
def test_width_and_out_of_bounds_codes(INVENTED_path, start, width):
    item = replace(INVENTED_ITEMS[1], start=start, end=start + width - 1)
    assert item.width == width
    for bad in (10**width, -(10 ** (width - 1))):
        code = reg.Code(bad, bad, "Amount", "reported")
        _end = 3 + width - 1
        with pytest.raises(reg.ItemError, match="Code too wide"):
            _validate_replacement(1, codes=(code,), end=_end)


def test_distinct_variables_may_not_share_a_slot(INVENTED_path):
    other = replace(INVENTED_ITEMS[3], variable="ER5", start=8, end=8)
    with pytest.raises(reg.ItemError, match="Duplicate slot"):
        reg.validate(replace(INVENTED_WAVE, items=(*INVENTED_ITEMS, other)))


def test_meaning_requires_reviewed_answer_and_question(INVENTED_path):
    item = INVENTED_ITEMS[3]
    first, *others = item.codes
    for change in (
        {"question": "What determines an insurance premium?"},
        {"codes": (replace(first, text="Defined benefit formula"), *others)},
        {"codes": (replace(first, text="Not formula"), *others)},
        {"codes": (replace(first, meaning="account"), *others)},
    ):
        with pytest.raises(reg.ItemError, match="Reviewed text or meaning"):
            _validate_replacement(3, **change)


INVENTED_INAP = replace(INVENTED_ITEMS[1].codes[0], text="Inap. Other filter")


@pytest.mark.parametrize(
    "change",
    [
        {"unit": "annual dollars"},
        {"page": 5},
        {"label": "benefit"},
        {"question": "How much did you receive?"},
        {"codes": (INVENTED_INAP, *INVENTED_ITEMS[1].codes[1:])},
        {"codes": INVENTED_ITEMS[1].codes[1:]},
    ],
)
def test_digest_alone_refuses_an_item_edit(INVENTED_path, change):
    with pytest.raises(reg.ItemError, match="text or meaning changed"):
        _validate_replacement(1, **change)


@pytest.mark.parametrize(
    "change",
    [
        {"setup": "family/2099/INVENTED_other.sps"},
        {"setup_sha256": "f" * 64},
        {"codebook": "family/2099/INVENTED_other.pdf"},
        {"codebook_sha256": "f" * 64},
        {"absent": ()},
        {"notes": ()},
        {"items": INVENTED_ITEMS[:-1]},
    ],
)
def test_digest_alone_refuses_a_wave_edit(INVENTED_path, change):
    with pytest.raises(reg.ItemError, match="text or meaning changed"):
        reg.validate(replace(INVENTED_WAVE, **change))


def test_only_one_disposition_per_code(INVENTED_path):
    first, *others = INVENTED_ITEMS[1].codes
    overlap = replace(first, high=1)
    with pytest.raises(reg.ItemError, match="Overlapping code"):
        _validate_replacement(1, codes=(overlap, *others))
    bad = replace(first, meaning="arbitrary")
    with pytest.raises(reg.ItemError, match="Unknown meaning"):
        _validate_replacement(1, codes=(bad, *others))


@settings(deadline=None, derandomize=True)
@given(st.integers(0, 999))
def test_exact_code_or_refusal(INVENTED_path, value):
    for item in INVENTED_ITEMS:
        matches = [
            code for code in item.codes if code.low <= value <= code.high
        ]
        if not matches:
            with pytest.raises(reg.ItemError, match="Undocumented code"):
                reg.adjudicate(item, value)
        elif matches[0].meaning == "unverified":
            with pytest.raises(reg.ItemError, match="Unverified code"):
                reg.adjudicate(item, value)
        else:
            assert [reg.adjudicate(item, value)] == matches


def test_unverified_alternatives_stay_open(INVENTED_path):
    assert INVENTED_ITEMS[-1].codes[-1].alternatives == ("account", "both")
    with pytest.raises(reg.ItemError, match="Unverified code"):
        reg.adjudicate(INVENTED_ITEMS[3], 4)
    # A wild code can't stop the read of every other family.
    records = [INVENTED_record(1, plan=4), INVENTED_record(2, plan=3)]
    frame = _read(INVENTED_path, records)
    assert frame["head_1_type"].isna().tolist() == [True, False]
    assert frame["head_1_type_state"].tolist() == ["unverified", "both"]
    with pytest.raises(reg.ItemError, match="Undocumented code"):
        _read(INVENTED_path, [INVENTED_record(1, plan=5)])


INVENTED_ANSWERS = (
    reg.Code(1, 1, "Yes", "yes"),
    reg.Code(5, 5, "No", "no"),
    reg.Code(8, 8, "DK", "dont_know"),
    reg.Code(9, 9, "NA; refused", "na_or_refused"),
)


def INVENTED_wild(words):
    return reg.Code(0, 0, f"Wild code (should be {words})", "corrected")


@pytest.mark.parametrize(
    ("words", "right", "value"),
    [("5, No", 5, 5), ("5", 5, 5), ("8", 8, None), ("NA", 9, None)],
)
def test_wild_code_reads_as_the_answer_its_source_names(
    INVENTED_path, monkeypatch, words, right, value
):
    codes = (INVENTED_wild(words), *INVENTED_ANSWERS)
    item = replace(INVENTED_ITEMS[3], codes=codes)
    entry = replace(INVENTED_WAVE, items=(*INVENTED_ITEMS[:-1], item))
    _install(monkeypatch, entry)
    answer = next(code for code in INVENTED_ANSWERS if code.low == right)
    assert reg.adjudicate(item, 0) is answer
    records = [INVENTED_record(1, plan=0), INVENTED_record(2, plan=right)]
    frame = _read(INVENTED_path, records)
    assert frame["head_1_type_state"].tolist() == [answer.meaning] * 2
    for read in frame["head_1_type"]:
        assert (None if pd.isna(read) else read) == value


@pytest.mark.parametrize(
    ("words", "others"),
    [
        ("6, No", INVENTED_ANSWERS),
        ("5, Yes", INVENTED_ANSWERS),
        ("1, No", INVENTED_ANSWERS),
        ("0", INVENTED_ANSWERS),
        ("NA", INVENTED_ANSWERS[:-1]),
        ("NA", (*INVENTED_ANSWERS, reg.Code(7, 7, "NA", "not_ascertained"))),
        ("4", (reg.Code(4, 4, "Wild code", "unverified"),)),
    ],
)
def test_correction_needs_one_settled_answer(INVENTED_path, words, others):
    with pytest.raises(reg.ItemError, match="Unresolved correction"):
        _validate_replacement(3, codes=(INVENTED_wild(words), *others))


@pytest.mark.parametrize("words", ["1", "12", "996"])
def test_correction_to_part_of_a_range_refuses(INVENTED_path, words):
    codes = (INVENTED_wild(words), *INVENTED_ITEMS[1].codes[1:])
    with pytest.raises(reg.ItemError, match="Unresolved correction"):
        _validate_replacement(1, codes=codes)


def test_schema_has_no_frequency_fields():
    for cls, names in (
        (reg.Code, "low high text meaning alternatives"),
        (
            reg.Item,
            "respondent slot concept variable label start end page question unit codes",
        ),
        (
            reg.Wave,
            "wave setup setup_sha256 codebook codebook_sha256 items absent notes",
        ),
    ):
        assert {field.name for field in fields(cls)} == set(names.split())


@settings(deadline=None, derandomize=True)
@given(st.integers(min_value=2100), st.text(alphabet="abc", min_size=1))
def test_unknown_wave_and_concept_refuse(INVENTED_path, wave, suffix):
    with pytest.raises(reg.ItemError, match="Unregistered wave"):
        reg.item_variables(wave)
    with pytest.raises(reg.ItemError, match="Unregistered wave"):
        reader.read_family_items(wave, setup_path=INVENTED_path, records=[])
    for key in ("head_benefit_annual", f"undefined_{suffix}"):
        with pytest.raises(reg.ItemError, match="Unregistered concept"):
            _read(INVENTED_path, [INVENTED_record(1)], concepts=(key,))


@settings(deadline=None, derandomize=True)
@given(st.integers(0, len(INVENTED_SETUP) - 1))
def test_unpinned_setup_precedes_parsing_and_records(INVENTED_path, index):
    setup = bytearray(INVENTED_SETUP)
    setup[index] ^= 1
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(reg, "_read_setup", lambda *args: bytes(setup))
        with pytest.raises(reg.ItemError, match="Unpinned setup"):
            _read(INVENTED_path, [b""])


@pytest.mark.parametrize(
    ("change", "guard"),
    [
        ({"start": 2}, "Setup columns"),
        ({"end": 6}, "Setup columns"),
        ({"label": "benefit"}, "Setup label"),
    ],
)
def test_pinned_setup_outweighs_registry_edit(
    INVENTED_path, monkeypatch, change, guard
):
    items = list(INVENTED_ITEMS)
    items[1] = replace(items[1], **change)
    _install(monkeypatch, replace(INVENTED_WAVE, items=tuple(items)))
    with pytest.raises(reg.ItemError, match=guard):
        _read(INVENTED_path, [b""])


@pytest.mark.parametrize("leaf", [False, True])
def test_setup_path_refuses_links(tmp_path, INVENTED_path, leaf):
    path = tmp_path / INVENTED_WAVE.setup
    if not leaf:
        path = path.parent
        INVENTED_path = INVENTED_path.parent
    path.parent.mkdir(parents=True)
    path.symlink_to(INVENTED_path, target_is_directory=not leaf)
    with pytest.raises(reg.ItemError, match="Cannot securely open SPSS setup"):
        reg.verify_setup(2099, tmp_path / INVENTED_WAVE.setup)


def test_nonregular_setup_refuses(tmp_path, INVENTED_path):
    path = tmp_path / INVENTED_WAVE.setup
    path.mkdir(parents=True)
    with pytest.raises(reg.ItemError, match="regular file"):
        reg.verify_setup(2099, path)


@pytest.mark.parametrize(
    "comment",
    [
        "* update. DATA LIST / ER1 1-2.",
        "COMMENT it's obsolete. VARIABLE LABELS ER1 'Hidden'.",
        "* note\n   VARIABLE LABELS ER1 'Hidden'.",
        "* note\n   VARIABLE\n   LABELS ER1 'Hidden'.",
        "* note\n* VARIABLE LABELS ER1 'Hidden'.",
    ],
)
def test_comments_do_not_declare_fields(comment):
    with pytest.raises(reg.ItemError, match="Missing setup command"):
        reg._setup_fields(comment)
    setup = INVENTED_SETUP.decode()
    expected = reg._setup_fields(setup)
    assert expected[0]["ER2"] == (3, 5)
    for text in (f"{comment}\n{setup}", f"{setup}{comment}\n"):
        assert reg._setup_fields(text) == expected


# SPSS never runs the declarations after FINISH, inside DO IF or among
# inline data. It does run an abbreviated or a second label command.
@pytest.mark.parametrize(
    "command",
    [
        "FINISH.",
        "BEGIN DATA.",
        "END DATA.",
        "DO IF (1 = 0).",
        "INPUT PROGRAM.",
        "DEFINE !INVENTED ().",
        "INCLUDE 'INVENTED.sps'.",
        "TITLE \"VARIABLE LABELS ER1 'Hidden'\".",
        "VAR LAB ER1 'Hidden'.",
        "VARIABLE LABEL ER1 'Hidden'.",
        "VARIABLE LABELSER1 'Hidden'.",
        "RENAME VARIABLES (ER1=ER2) (ER2=ER1).",
    ],
)
def test_other_setup_commands_refuse(command):
    setup = INVENTED_SETUP.decode()
    layout, labels = setup.split("   VARIABLE LABELS")
    for text in (
        f"{command}\n{setup}",
        f"{layout}{command}\n   VARIABLE LABELS{labels}",
        f"{setup}{command}\n",
    ):
        with pytest.raises(reg.ItemError, match="Unsupported setup command"):
            reg._setup_fields(text)


INVENTED_COMMANDS = (
    "FILE HANDLE PSID / NAME = 'INVENTED' .",
    "DATA LIST FILE = PSID FIXED /\n   ER1 1 - 2 .",
    "EXECUTE .",
    "FORMATS\n   ER1 (F2.0) .",
    "VARIABLE LABELS\n   ER1 'Interview' .",
)


def test_setup_commands_run_once_and_in_order():
    """Try every sequence of up to five commands, and a sixth anywhere."""
    whole = tuple(range(5))
    sequences = [
        picks for size in range(6) for picks in product(whole, repeat=size)
    ]
    sequences += [
        (*whole[:at], extra, *whole[at:]) for at in range(6) for extra in whole
    ]
    read = []
    for picks in sequences:
        text = "\n".join(INVENTED_COMMANDS[pick] for pick in picks)
        if picks == whole:
            read.append(picks)
            assert reg._setup_fields(text) == (
                {"ER1": (1, 2)},
                {"ER1": "Interview"},
            )
        else:
            # Only a sequence that stops early gets past every command.
            early = picks == whole[: len(picks)]
            fault = "Missing" if early else "Misplaced"
            with pytest.raises(reg.ItemError, match=f"{fault} setup command"):
                reg._setup_fields(text)
    assert read == [whole]


# In batch mode SPSS starts a command at text in column one. In
# interactive mode it waits for the closing period.
@pytest.mark.parametrize("opening", ["* note", "COMMENT note", "FORMATS"])
@pytest.mark.parametrize(
    "late",
    [
        "VARIABLE LABELS ER1 'Hidden'.",
        "VARIABLE\n LABELS ER1 'Hidden'.",
        "VAR LAB ER1 'Hidden'.",
        "+ VARIABLE LABELS ER1 'Hidden'.",
        "FINISH.",
    ],
)
def test_column_one_inside_a_statement_refuses(opening, late):
    with pytest.raises(reg.ItemError, match="Unterminated setup statement"):
        reg._setup_fields(f"{opening}\n{late}\n")


def test_star_outside_a_comment_refuses():
    with pytest.raises(reg.ItemError, match="Unterminated setup statement"):
        reg._setup_fields("FORMATS\n* ER1 (F2).\n")


# Each number counts the commands that must come first.
@pytest.mark.parametrize(
    ("before", "text", "guard"),
    [
        (0, "* note\rVARIABLE LABELS ER1 'x'.", "Stray line break"),
        (0, "* note\x0bVARIABLE LABELS ER1 'x'.", "Stray line break"),
        (0, "* note\u2028VARIABLE LABELS ER1 'x'.", "Stray line break"),
        (0, "* note\n\n   VARIABLE LABELS ER1 'x'.", "Blank line"),
        (0, "FORMATS\n   ER1 (F2)", "Unterminated setup statement"),
        (0, "FORMATS\n   ER1 (F2)\n", "Unterminated setup statement"),
        (0, "FORMATS\n   ER1 (F2)\n\n", "Blank line"),
        (0, "FORMATS ER1 (F2) /* note.\n   ER2 (F2).", "Comment inside"),
        (0, "FILE HANDLE PSID / NAME = 'x.", "Unterminated setup string"),
        (2, "EXECUTE VARIABLE LABELS ER1 'x'.", "Ambiguous setup declaration"),
        (1, "DATA LIST FREE / ER1 1-2.", "Ambiguous setup layout header"),
        (1, "DATA LIST / ER1 1-2 (2).", "Ambiguous setup declaration"),
        (1, "DATA LIST / ER1 1-2 / ER2 1-2.", "Ambiguous setup declaration"),
        (1, "DATA LIST / ER1 1-2 ER1 3-4.", "Duplicate setup variable"),
        (1, "DATA LIST / ER1 1-2", "Unterminated setup statement"),
    ],
)
def test_setup_layouts_open_to_two_readings_refuse(before, text, guard):
    setup = "\n".join((*INVENTED_COMMANDS[:before], text))
    with pytest.raises(reg.ItemError, match=guard):
        reg._setup_fields(setup)


def test_differential_rejects_duplicate_comparison_variables():
    multiple = {"head": ("ER1", "One"), "wife": ("ER1", "Two")}
    single = {"head": multiple["head"]}
    for tables in ((multiple, single), (single, multiple)):
        with pytest.raises(
            reg.ItemError, match="Duplicate comparison variable"
        ):
            reader.differences(*tables)


@settings(deadline=None, derandomize=True)
@given(st.permutations(("a", "b", "c", "d")), st.permutations(("b", "c", "e")))
def test_differences_use_unique_keys_and_ignore_order(left, right):
    actual = {name: (f"ER{name}", name) for name in left}
    expected = {name: (f"ER{name}", name) for name in right}
    expected["b"] = ("ERb", "B")
    expected["c"] = ("ERz", "c")
    assert reader.differences(actual, expected) == ("b", "c", "e")


def test_selected_amount_retains_period(INVENTED_path):
    frame = _read(
        INVENTED_path,
        [INVENTED_record(1, 42, 1) + b"\r\n"],
        concepts=("head_benefit",),
    )
    assert list(frame) == [
        "wave",
        "interview",
        "head_benefit",
        "head_benefit_state",
        "head_period",
        "head_period_state",
    ]
    assert frame["head_benefit"].tolist() == [42]
    assert frame["head_period"].tolist() == [1]
    with pytest.raises(reg.ItemError, match="Duplicate requested concept"):
        _read(INVENTED_path, [], concepts=("head_period", "head_period"))


def test_record_syntax_and_precision(INVENTED_path):
    with pytest.raises(reg.ItemError, match="Blank or invalid numeric field"):
        _read(INVENTED_path, [b"01   21"])
    with pytest.raises(reg.ItemError, match="Expected one family per record"):
        _read(INVENTED_path, [b"0112321\n0212321"])
    with pytest.raises(reg.ItemError, match="Undocumented code precision"):
        reg.adjudicate(INVENTED_ITEMS[1], Decimal("1.5"))
    with pytest.raises(reg.ItemError, match="Expected finite number"):
        reg.adjudicate(INVENTED_ITEMS[1], Decimal("NaN"))
    with pytest.raises(reg.ItemError, match="Unregistered item"):
        reg.adjudicate(replace(INVENTED_ITEMS[1], unit="annual"), 1)


def test_path_and_codebook_pins(INVENTED_path):
    with pytest.raises(reg.ItemError, match="Unexpected setup path"):
        reg.verify_setup(2099, INVENTED_path.with_name("INVENTED_other.sps"))
    with pytest.raises(reg.ItemError, match="Invalid source pin"):
        reg.validate(replace(INVENTED_WAVE, setup="../INVENTED_setup.sps"))
    with pytest.raises(reg.ItemError, match="Reviewed text or meaning"):
        reg.validate(replace(INVENTED_WAVE, codebook_sha256="f" * 64))


def test_rejects_ambiguous_or_contradictory_entries(INVENTED_path):
    with pytest.raises(reg.ItemError, match="Duplicate variable"):
        _validate_replacement(1, variable="ER3")
    with pytest.raises(reg.ItemError, match="Contradictory absence"):
        reg.validate(replace(INVENTED_WAVE, absent=("head_period",)))
    bad = replace(INVENTED_ITEMS[3].codes[-1], meaning="both")
    with pytest.raises(reg.ItemError, match="Unresolved alternatives"):
        _validate_replacement(3, codes=(bad,))
    bad = replace(INVENTED_ITEMS[1].codes[1], low=997)
    with pytest.raises(reg.ItemError, match="Reversed code range"):
        _validate_replacement(1, codes=(bad,))


WITHHELD = reg.MISSING | reg.SPECIAL | {"unverified"}


def test_every_listed_code_reads_as_its_meaning():
    """Read both ends of every registered range through the decoder."""

    corrected = {
        "Wild code (should be 5, No)": (5, "no"),
        "Wild code (should be 998)": (None, "dont_know"),
        "Wild code (should be 999)": (None, "na_or_refused"),
        "Wild code (should be NA)": (None, "na_or_refused"),
    }
    fixed = Counter()
    words = set()
    for source in reg.REGISTRY.values():
        for item in source.items:
            for code in item.codes:
                for bound in (code.low, code.high):
                    token = (
                        format(bound, "f")
                        if type(bound) is Decimal
                        else str(bound)
                    )
                    record = token.rjust(item.end).encode("ascii")
                    value, state = reader._decode(item, record)
                    if code.meaning == "corrected":
                        assert code.low == code.high
                        assert (value, state) == corrected[code.text]
                        fixed[source.wave, code.text] += 1
                        break
                    assert state == code.meaning
                    if state in WITHHELD:
                        assert value is None
                    else:
                        assert value == bound
                if code.meaning in reg.SPECIAL:
                    assert item.unit != "code"
                    words.add((item.concept, code.meaning))
    assert words == {
        ("any_age", "no_age_requirement"),
        ("eligibility_age", "no_age_requirement"),
        ("expected_age", "already_receiving"),
        ("expected_age", "never_receives"),
        ("first_payment_month", "fall"),
        ("first_payment_month", "spring"),
        ("first_payment_month", "summer"),
        ("first_payment_month", "winter"),
        ("full_age", "no_age_requirement"),
    }
    assert fixed == {
        (2001, "Wild code (should be 5, No)"): 5,
        (2003, "Wild code (should be 5, No)"): 5,
        (2003, "Wild code (should be NA)"): 1,
        (2007, "Wild code (should be 998)"): 7,
        (2007, "Wild code (should be 999)"): 1,
    }


def test_answer_with_two_reasons_claims_neither():
    item = next(
        item for item in reg.REGISTRY[1989].items if item.variable == "V17341"
    )
    assert reg._answer(item, 7).text.startswith("DK whether")
    assert "; NA value" in reg._answer(item, 7).text
    assert reg._answer(item, 7).meaning == "missing"


def test_counts_are_never_categories(INVENTED_path):
    asked = {"plans": set(), "pensions": set()}
    for wave, source in reg.REGISTRY.items():
        for item in source.items:
            if re.search(r"\bhow many\b", item.question, re.IGNORECASE):
                assert item.unit != "code", (wave, item.variable)
            if item.unit in asked:
                asked[item.unit].add((wave, item.key))
    assert asked["plans"] == {
        (wave, f"{person}_previous_plans")
        for wave in range(2013, 2024, 2)
        for person in ("head", "wife")
    }
    assert asked["pensions"] == {
        (wave, "head_pensions_received") for wave in (1984, 1989, 1994)
    }
    codes = (reg.Code(1, 2, "Actual number", "reported"),)
    with pytest.raises(reg.ItemError, match="filed as a category"):
        _validate_replacement(2, codes=codes)


@pytest.mark.parametrize(
    "text",
    [
        "Already receiving all benefits",
        "No age requirement",
        "Never, won't stay long enough",
        "Winter",
        "One year or less",
        "$997 or more",
        "DK",
        "Amount",
        "None of the above",
        "One month or less",
        "Before May",
    ],
)
def test_answer_in_words_cannot_pass_as_a_number(INVENTED_path, text):
    first, region, top, *others = INVENTED_ITEMS[1].codes
    codes = (first, region, reg.Code(997, 997, text, "reported"), *others)
    with pytest.raises(reg.ItemError, match="Answer in words"):
        _validate_replacement(1, codes=codes)


def test_number_words_name_their_own_number():
    months = (
        "January February March April May June July August September "
        "October November December"
    ).split()
    counts = (
        "One Two Three Four Five Six Seven Eight Nine Ten Eleven Twelve"
    ).split()
    own = {("month", name): number for number, name in enumerate(months, 1)}
    for number, count in enumerate(counts, 1):
        plural = "s" * (number > 1)
        own["months", f"{count} month{plural}"] = number
        if number < 8:
            own["pensions", f"{count} pension{plural}"] = number
    seen = set()
    for source in reg.REGISTRY.values():
        for item in source.items:
            if item.unit in ("code", "identifier"):
                continue
            for code in item.codes:
                if code.meaning == "reported" and code.low == code.high:
                    words = (item.unit, code.text)
                    assert code.low == own.get(words, 0), code
                    seen.add(words)
    assert set(own) <= seen
    assert {unit for unit, _ in seen - set(own)} == {
        "annual dollars",
        "months",
    }


@pytest.mark.parametrize(
    ("unit", "text", "right", "wrong"),
    [
        ("month", "May", 5, 4),
        ("months", "One month", 1, 11),
        ("months", "Eleven months", 11, 1),
        ("months", "None", 0, 10),
        ("months", 'None; "No" to K23a', 0, 1),
        ("pensions", "Two pensions", 2, 3),
        ("annual dollars", "None", 0, 100),
        ("annual dollars", "No portion of income", 0, 1),
    ],
)
def test_number_words_must_match_the_code_and_unit(
    INVENTED_path, unit, text, right, wrong
):
    """Try each answer at two codes in five units."""
    own = {"months", "annual dollars"} if text.startswith("None") else {unit}
    units = ("annual dollars", "month", "months", "pensions", "years")
    for number, measure in product((right, wrong), units):
        names_it = number == right and measure in own
        guard = "meaning changed" if names_it else "Answer in words"
        codes = (reg.Code(number, number, text, "reported"),)
        with pytest.raises(reg.ItemError, match=guard):
            _validate_replacement(1, unit=measure, codes=codes)


@pytest.mark.parametrize(
    ("meaning", "wrong"),
    [
        ("already_receiving", "No age requirement"),
        ("no_age_requirement", "Already receiving all benefits"),
        ("never_receives", "Never worked"),
        ("winter", "Summer"),
        ("spring", "Fall"),
        ("summer", "Winter"),
        ("fall", "Spring"),
        ("missing", "DK"),
        ("na_or_refused", "NA; DK"),
        ("not_calculated", "DK"),
        ("loss_of_unknown_size", "NA; DK"),
        ("not_applicable", "DK"),
        ("dont_know", "NA; DK"),
        ("dont_know", "DK; refused"),
        ("not_ascertained", "NA; refused"),
        ("not_ascertained", "NA; DK"),
        ("dk_or_refused", "DK"),
        ("unanswered", "NA; DK"),
        ("unanswered", "DK whether received; NA value"),
        ("dont_know", "DK whether received; NA value"),
        ("not_ascertained", "NA whether received; DK value"),
        ("not_ascertained", "NA value of plan; refused"),
        ("dk_or_refused", "Refused or DK value of plan; NA whether held"),
        ("unverified", "Wild code (should be 5, No)"),
        ("corrected", "Wild code"),
        ("corrected", "Wild code (should be 5, No) or not"),
        ("top_code", "Loss of $99,999 or more"),
        ("top_code", "Actual amount"),
        ("bottom_code", "$99,999 or more"),
        ("bottom_code", "One year"),
    ],
)
def test_every_named_meaning_checks_its_answer(INVENTED_path, meaning, wrong):
    codes = (reg.Code(1, 1, wrong, meaning),)
    with pytest.raises(reg.ItemError, match="contradicts answer"):
        _validate_replacement(1, codes=codes)


# PSID's note at ER78001 says a 2021 telephone interview records DK and
# NA; refused alike. These expectations come from the codebook, not from
# the registry: ER79341 (p. 479) asks about receipt, ER80155 (p. 722) holds
# an amount, and PSID corrected the four P46 plan types.
CORRECTED_2021 = ("ER80188", "ER80266", "ER80394", "ER80472")


def test_2021_dk_and_refused_read_as_one_unanswered_state():
    table = {item.variable: item for item in reg.wave_registry(2021).items}
    for variable, codes in (
        ("ER79341", (8, 9)),
        ("ER80155", (9999998, 9999999)),
    ):
        answers = [reg.adjudicate(table[variable], code) for code in codes]
        assert [(answer.text, answer.meaning) for answer in answers] == [
            ("DK", "unanswered"),
            ("NA; refused", "unanswered"),
        ]
    for variable in CORRECTED_2021:
        answers = [reg.adjudicate(table[variable], code) for code in (8, 9)]
        assert [(answer.text, answer.meaning) for answer in answers] == [
            ("DK", "dont_know"),
            ("NA; refused", "na_or_refused"),
        ]


def test_every_2021_item_files_both_nonresponses_as_psid_records_them():
    separate = {"DK": "dont_know", "NA; refused": "na_or_refused"}
    merged = dict.fromkeys(separate, "unanswered")
    listed = 0
    for item in reg.wave_registry(2021).items:
        pair = [(c.text, c.meaning) for c in item.codes if c.text in separate]
        if pair:
            listed += 1
            expected = separate if item.variable in CORRECTED_2021 else merged
            assert sorted(pair) == sorted(expected.items()), item.variable
    assert listed == 235


@pytest.mark.parametrize(
    ("wave", "merged", "apart"),
    [(2019, 0, 235), (2021, 231, 4), (2023, 0, 235)],
)
def test_only_2021_merges_dk_and_refused(wave, merged, apart):
    meanings = [
        {code.meaning for code in item.codes}
        for item in reg.wave_registry(wave).items
    ]
    assert sum("unanswered" in each for each in meanings) == merged
    assert (
        sum({"dont_know", "na_or_refused"} <= each for each in meanings)
        == apart
    )
    for other in set(reg.REGISTRY) - {2021}:
        assert not any(
            code.meaning == "unanswered"
            for item in reg.wave_registry(other).items
            for code in item.codes
        ), other


def _with_meanings(source, variable, dk, refused):
    """Return the wave with one item's DK and NA; refused refiled."""
    index = next(
        n for n, item in enumerate(source.items) if item.variable == variable
    )
    item = source.items[index]
    codes = tuple(
        replace(
            code,
            meaning={"DK": dk, "NA; refused": refused}.get(
                code.text, code.meaning
            ),
        )
        for code in item.codes
    )
    items = list(source.items)
    items[index] = replace(item, codes=codes)
    return replace(source, items=tuple(items))


def _validate_resigned(monkeypatch, source):
    """Validate an edited wave after someone recomputes its review digest."""
    monkeypatch.setitem(reg._REVIEW, source.wave, reg._signature(source))
    reg.validate(source)


def test_validation_holds_the_2021_merge_item_by_item(monkeypatch):
    source = reg.wave_registry(2021)
    earlier = reg.wave_registry(2019)
    for variable, dk, refused in (
        ("ER79341", "dont_know", "na_or_refused"),
        ("ER80155", "unanswered", "na_or_refused"),
        ("ER79341", "dont_know", "unanswered"),
    ):
        edited = _with_meanings(source, variable, dk, refused)
        with pytest.raises(reg.ItemError, match="PSID merges DK"):
            _validate_resigned(monkeypatch, edited)
    for variable in CORRECTED_2021:
        edited = _with_meanings(source, variable, "unanswered", "unanswered")
        with pytest.raises(reg.ItemError, match="keeps DK and NA; refused"):
            _validate_resigned(monkeypatch, edited)
    edited = _with_meanings(earlier, "ER74066", "unanswered", "unanswered")
    with pytest.raises(reg.ItemError, match="keeps DK and NA; refused"):
        _validate_resigned(monkeypatch, edited)
    for variable in CORRECTED_2021:
        dropped = tuple(i for i in source.items if i.variable != variable)
        with pytest.raises(reg.ItemError, match="Unregistered corrected item"):
            _validate_resigned(monkeypatch, replace(source, items=dropped))
    for unedited in (earlier, source):
        _validate_resigned(monkeypatch, unedited)


@pytest.mark.parametrize(
    ("wave", "variable", "text", "meaning"),
    [
        (2021, "ER79720", "DK", "reported"),
        (2021, "ER80188", "DK", "reported"),
        (2021, "ER80155", "NA; refused", "unverified"),
        (2019, "ER74066", "DK", "unverified"),
        (1984, "V10289", "NA", "reported"),
        (1999, "ER15248", "Already receiving all benefits", "unverified"),
        (2001, "ER18633", "Wild code (should be 5, No)", "reported"),
    ],
)
def test_a_refreshed_digest_admits_no_answer_its_text_rules_out(
    monkeypatch, wave, variable, text, meaning
):
    source = reg.wave_registry(wave)
    items = tuple(
        (
            replace(item, codes=_refiled(item.codes, text, meaning))
            if item.variable == variable
            else item
        )
        for item in source.items
    )
    assert items != source.items
    with pytest.raises(reg.ItemError, match="settles another meaning"):
        _validate_resigned(monkeypatch, replace(source, items=items))


def _refiled(codes, text, meaning):
    return tuple(
        replace(code, meaning=meaning) if code.text == text else code
        for code in codes
    )


def test_no_wave_refiles_an_answer_its_text_settles():
    """Refile every settled answer in every wave under each open meaning."""
    settled = reg.MISSING | reg.SPECIAL | {"corrected"}
    refiled = 0
    for wave in reg.REGISTRY:
        for item in reg.wave_registry(wave).items:
            texts = {
                code.text for code in item.codes if code.meaning in settled
            }
            for text in texts:
                for meaning in ("reported", "unverified"):
                    codes = _refiled(item.codes, text, meaning)
                    with pytest.raises(reg.ItemError):
                        reg._validate_item(replace(item, codes=codes))
                    refiled += 1
    assert refiled == 23_546


def test_only_reported_answers_go_without_a_text_check():
    checked = {*reg._ANSWERS_BY_MEANING, *reg._FORMS_BY_MEANING}
    assert reg.MEANINGS - checked == {"reported"}
    assert not set(reg._ANSWERS_BY_MEANING) & set(reg._FORMS_BY_MEANING)


def test_state_columns_cannot_collide_with_a_concept(INVENTED_path):
    with pytest.raises(reg.ItemError, match="Reserved concept suffix"):
        _validate_replacement(2, concept="benefit_state")


def test_registered_intervals_have_one_disposition():
    assert 2099 not in reg.REGISTRY
    for year, source in reg.REGISTRY.items():
        assert source.wave == year
        reg.validate(source)
        for item in source.items:
            assert item.width == item.end - item.start + 1
            assert item.codes
            for code in item.codes:
                assert code.meaning in reg.MEANINGS
                for bound in {code.low, code.high}:
                    assert [
                        m for m in item.codes if m.low <= bound <= m.high
                    ] == [code]
                    if code.meaning == "unverified":
                        with pytest.raises(
                            reg.ItemError, match="Unverified code"
                        ):
                            reg._answer(item, bound)
                    elif code.meaning == "corrected":
                        answer = reg._answer(item, bound)
                        assert answer is not code
                        assert answer in item.codes
                    else:
                        assert reg._answer(item, bound) == code


def test_lookalike_domain_cannot_change_precision(INVENTED_path):
    item = INVENTED_ITEMS[1]
    first, region, *others = item.codes
    forged = replace(
        item, codes=(first, replace(region, low=Decimal("1.0")), *others)
    )
    assert forged == item
    with pytest.raises(reg.ItemError, match="Unregistered item"):
        reg.adjudicate(forged, Decimal("1.5"))
    for value in (Decimal("1e12"), Decimal("1e-12")):
        code = reg.Code(value, value, "Amount", "reported")
        with pytest.raises(reg.ItemError, match="Code too wide"):
            _validate_replacement(1, end=9, codes=(code,))


@settings(deadline=None, derandomize=True)
@given(st.integers(1, 100), st.text(alphabet="ABC", min_size=1))
def test_any_shift_or_label_change_refuses(INVENTED_path, shift, extra):
    item = INVENTED_ITEMS[-1]
    for change, guard in (
        (
            {"start": item.start + shift, "end": item.end + shift},
            "Setup columns",
        ),
        ({"label": item.label + extra}, "Setup label"),
    ):
        items = (*INVENTED_ITEMS[:-1], replace(item, **change))
        with pytest.MonkeyPatch.context() as patch:
            _install(patch, replace(INVENTED_WAVE, items=items))
            with pytest.raises(reg.ItemError, match=guard):
                _read(INVENTED_path, [], concepts=("head_benefit",))


@settings(deadline=None, derandomize=True)
@given(st.integers(1, 99), st.integers(1, 996))
def test_repeated_ids_and_distinct_rows_for_one_slot_refuse(
    INVENTED_path, interview, amount
):
    records = [
        INVENTED_record(interview, amount),
        INVENTED_record(interview, 997),
    ]
    with pytest.raises(reg.ItemError, match="family interview"):
        _read(INVENTED_path, records)
    item = replace(
        INVENTED_ITEMS[-1],
        variable=f"ER{interview+4}",
        start=amount + 7,
        end=amount + 7,
    )
    with pytest.raises(reg.ItemError, match="Duplicate slot"):
        reg.validate(replace(INVENTED_WAVE, items=(*INVENTED_ITEMS, item)))


@settings(deadline=None, derandomize=True)
@given(st.text(alphabet="ABCD", min_size=1), st.sampled_from(("yes", "no")))
def test_even_yes_requires_review_of_its_question(
    INVENTED_path, change, answer
):
    source = INVENTED_ITEMS[-1]
    code = reg.Code(1, 1, answer.capitalize(), answer)
    item = replace(
        source,
        concept="coverage",
        question="Does this job offer coverage?",
        codes=(code,),
    )
    entry = replace(INVENTED_WAVE, items=(*INVENTED_ITEMS[:-1], item))
    with pytest.MonkeyPatch.context() as patch:
        _install(patch, entry)
        assert reg.adjudicate(item, 1).meaning == answer
        for altered in (
            replace(item, question=item.question + change),
            replace(item, codes=(replace(code, text=code.text + change),)),
            replace(
                item,
                codes=(
                    replace(code, meaning="no" if answer == "yes" else "yes"),
                ),
            ),
        ):
            with pytest.raises(
                reg.ItemError, match="Reviewed text or meaning"
            ):
                reg.validate(
                    replace(entry, items=(*entry.items[:-1], altered))
                )


@pytest.mark.parametrize("wave", range(2005, 2014, 2))
def test_employer_dc_differential(wave):
    source = employer_dc.employer_dc_variables(wave)
    expected = {
        key.replace("_prev1_", "_1_").replace("_prev2_", "_2_"): pair
        for key, pair in source.items()
    }
    assert len(expected) == len(source)
    actual = reg.item_variables(wave)
    assert reader.differences(actual, expected) == ()
    assert {key: actual[key] for key in expected} == expected


@pytest.mark.parametrize("wave", range(2005, 2014, 2))
def test_plan_type_eras_match_employer_dc(wave):
    table = {item.key: item for item in reg.wave_registry(wave).items}
    for person in ("head", "wife"):
        current = table[f"{person}_current_type"]
        for slot in (1, 2):
            previous = table[f"{person}_{slot}_type"]
            for key, value in employer_dc.plan_type_codes(wave).items():
                section, meaning = key.split("_")
                if meaning == "dk":
                    meaning = "dont_know"
                item = current if section == "current" else previous
                assert (
                    reg._answer(item, value).meaning == meaning
                ), item.variable


def _expected_ssi(wave):
    if wave <= 1997:
        if wave not in reg.REGISTRY:
            return {}
        source = {
            item.key: (item.variable, item.label)
            for item in reg.REGISTRY[wave].items
        }
    elif 2005 <= wave <= 2013:
        source = family_income.income_variables(wave)
    else:
        source = psid_income_wealth.income_variables(wave)
    return {key: pair for key, pair in source.items() if "_ssi_" in f"_{key}_"}


@pytest.mark.parametrize("wave", [*range(1968, 1998), *range(1999, 2024, 2)])
def test_ssi_concordance_matches_each_source(wave):
    expected = _expected_ssi(wave)
    if not expected:
        with pytest.raises(reg.ItemError, match="Unregistered wave"):
            reader.ssi_item_concordance(wave)
        return
    actual = reader.ssi_item_concordance(wave)
    assert reader.differences(actual, expected) == ()
    assert actual == expected
    if wave in (1999, 2001, 2003):
        assert {"head_ssi", "wife_ssi"}.isdisjoint(actual)


@settings(deadline=None, derandomize=True)
@given(
    st.one_of(
        st.integers(max_value=1967),
        st.integers(min_value=2025),
        st.sampled_from(tuple(range(1998, 2025, 2))),
    )
)
def test_ssi_concordance_refuses_uncovered_waves(wave):
    with pytest.raises(reg.ItemError, match="Unregistered wave"):
        reader.ssi_item_concordance(wave)


@pytest.mark.parametrize("invalid", [True, 2005.0, INVENTED_Int(2005)])
def test_ssi_concordance_requires_exact_wave(invalid):
    with pytest.raises(reg.ItemError, match="Expected exact int"):
        reader.ssi_item_concordance(invalid)


@settings(deadline=None, derandomize=True)
@given(
    st.sampled_from(
        (
            (1975, "hw_ssi", "V3884"),
            (1984, "hw_ssi", "V10285"),
            (1989, "head_ssi", "V16446"),
            (1994, "head_ssi_reported", "ER3278"),
            (1994, "head_ssi_period", "ER3279"),
        )
    )
)
def test_ssi_source_transitions(case):
    wave, key, variable = case
    actual = reader.ssi_item_concordance(wave)
    assert actual[key][0] == variable
    assert 2099 not in reg.REGISTRY
    if wave == 1994:
        assert "head_ssi" not in actual
        items = {item.key: item for item in reg.wave_registry(wave).items}
        assert items["head_ssi_reported"].unit == "head_ssi_period"


def test_integer_and_decimal_domains_stay_distinct():
    period = next(
        item for item in reg.REGISTRY[1999].items if item.variable == "ER14495"
    )
    percent = next(
        item for item in reg.REGISTRY[2015].items if item.variable == "ER61971"
    )
    zero = reg._answer(period, 0)
    assert type(zero.low) is type(zero.high) is int
    assert zero.low == zero.high == 0
    lower = reg._answer(percent, Decimal("1.0")).low
    assert type(lower) is Decimal
    assert lower.as_tuple() == Decimal("1.0").as_tuple()


@settings(deadline=None, derandomize=True)
@given(
    st.permutations(
        ("head_ssi_reported", "head_ssi_period", "head_grossincome")
    )
)
def test_ssi_table_order_and_similar_names(keys):
    INVENTED_table = {
        key: (f"ER{index}", key) for index, key in enumerate(keys)
    }
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(reader, "item_variables", lambda wave: INVENTED_table)
        assert reader.ssi_item_concordance(1994) == {
            key: INVENTED_table[key]
            for key in ("head_ssi_reported", "head_ssi_period")
        }
        del (
            INVENTED_table["head_ssi_reported"],
            INVENTED_table["head_ssi_period"],
        )
        with pytest.raises(reg.ItemError, match="Unregistered wave"):
            reader.ssi_item_concordance(1994)


def test_complete_wave_set_and_early_ssi():
    expected = {*range(1975, 1998), *range(1999, 2024, 2)}
    assert set(reg.REGISTRY) == expected
    for wave in range(1975, 1998):
        assert reader.ssi_item_concordance(wave)


@settings(deadline=None, derandomize=True)
@given(st.text(alphabet="abc", min_size=1))
def test_missing_period_refuses(INVENTED_path, prefix):
    with pytest.raises(reg.ItemError, match="Missing reporting period"):
        _validate_replacement(1, unit=prefix + "_period")
    with pytest.raises(reg.ItemError, match="Missing reporting period"):
        reg.validate(replace(INVENTED_WAVE, items=INVENTED_ITEMS[:2]))
    with pytest.raises(reg.ItemError, match="Wrong reporting period"):
        _validate_replacement(1, concept="benefit_reported")


def test_both_people_and_both_prior_slots():
    for wave in range(1999, 2024, 2):
        source = reg.wave_registry(wave)
        table = {item.key: item for item in source.items}
        for person in ("head", "wife"):
            for concept in (
                "coverage",
                "current_amount",
                "current_type",
                "tax_deferred",
                "employee_contributes",
                "employer_contributes",
                "expected_age",
                "expected_reported",
            ):
                assert f"{person}_{concept}" in table
            for slot in (1, 2):
                prefix = f"{person}_{slot}_"
                for branch in ("combo", "dc"):
                    for field in ("at_exit", "disposition", "amount"):
                        assert f"{prefix}{branch}_{field}" in table
                for mention in range(1, 7):
                    status = table[f"{prefix}status_{mention}"]
                    assert reg._answer(status, 2).meaning == "receiving_now"
                assert prefix + "benefit_reported" in table
                assert prefix + "type" in table
        assert "family_rmd_identifier" in source.absent
        for flow in ("ira_annuity_addition", "pension_annuity_ira_cashout"):
            assert f"family_{flow}" in table
            assert f"family_{flow}_amount" in table
            assert f"family_{flow}_ge_5000" in table


def test_plan_types_bind_answer_to_question():
    for wave in (1984, *range(1999, 2024, 2)):
        for item in reg.wave_registry(wave).items:
            if item.concept not in ("current_type", "type"):
                continue
            by_code = (
                {1: "formula", 5: "account", 7: "both"}
                if wave >= 2011
                else (
                    {1: "formula", 2: "account", 3: "both"}
                    if item.slot
                    else {1: "formula", 3: "both", 5: "account"}
                )
            )
            for value, meaning in by_code.items():
                answer = reg._answer(item, value)
                assert answer.meaning == meaning
                if answer.text in ("Type A", "Type B"):
                    assert answer.text in item.question
                    assert "formula" in item.question
                    assert "account" in item.question
                elif meaning == "formula":
                    assert (
                        "formula" in answer.text.lower()
                        or "Defined benefit" in answer.text
                    )
                elif meaning == "account":
                    assert "account" in answer.text.lower()
                else:
                    assert answer.text in ("Both", "Both types")


@settings(deadline=None, derandomize=True)
@given(st.sampled_from(("Not formula", "Account", "Both", "No")))
def test_contradictory_answer_refuses_even_with_new_signature(
    INVENTED_path, answer
):
    item = INVENTED_ITEMS[3]
    first, *others = item.codes
    changed = replace(item, codes=(replace(first, text=answer), *others))
    entry = replace(INVENTED_WAVE, items=(*INVENTED_ITEMS[:-1], changed))
    with pytest.MonkeyPatch.context() as patch:
        _install(patch, entry)
        with pytest.raises(reg.ItemError, match="contradicts answer"):
            reg.validate(entry)
