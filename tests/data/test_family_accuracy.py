"""Tests for the complete table of labor-income accuracy fields."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pandas as pd
import pytest

from populace_dynamics.data import family, family_accuracy, psid

FIELDS = family_accuracy.ACCURACY_FIELDS
WAVES = family.FAMILY_WAVES
ROLES = ("head", "spouse")
KEPT_COLUMNS = ["person_id", "period", "earnings", "role", "age", "weight"]
NOT_CALCULATED = 9_999_999

REPO_ROOT = Path(__file__).resolve().parents[2]
REAL_FAMILY = Path("~/PolicyEngine/psid-data").expanduser() / "family"

# The names that lead to the incomplete accuracy column, and every file that
# may contain one. New code should use family_accuracy_panel instead. If a
# file listed by the failing test has good reason to use the old column, add
# its line here.
OLD_NAMES = re.compile(
    rb"\b(earnings_acc|head_acc|spouse_acc|_ACC_COMPONENTS|WAVES_WITHOUT_ACC)\b"
)
MAY_USE_OLD_NAMES = {
    "scripts/build_imputation_sensitivity.py",
    "scripts/gate_w1_forensics1.py",
    "scripts/track_b_b0_1_counts.py",
    "src/populace_dynamics/cola_track_a/invented.py",
    "src/populace_dynamics/data/family.py",
    "src/populace_dynamics/data/family_accuracy.py",
    "src/populace_dynamics/data/social_security_receipt.py",
    "src/populace_dynamics/harness/m6_schema_audit.py",
    "src/populace_dynamics/min_benefit_track_m/invented_psid.py",
    "src/populace_dynamics/min_benefit_track_m/structure.py",
    "src/populace_dynamics/models/transport_deployment_v1.py",
    "src/populace_dynamics/uniform_cut_track_u/invented.py",
    "src/populace_dynamics/uniform_cut_track_u2/invented.py",
}


def _labels(wave):
    """Variable -> label for every accuracy field of a wave."""
    return {
        variable: label
        for role in ROLES
        for variable, label in FIELDS[wave][role].values()
    }


def _write(directory, stem, columns):
    """Write a setup file and its data from (name, width, label, values)."""
    directory.mkdir(parents=True, exist_ok=True)
    places, labels, start = [], [], 1
    for name, width, label, _ in columns:
        places.append(f"      {name:<15} {start} - {start + width - 1}")
        labels.append(f'   {name:<12} "{label}"')
        start += width
    (directory / f"{stem}.sps").write_text(
        "DATA LIST FILE = PSID FIXED /\n"
        + "\n".join(places)
        + "\n.\n\nVARIABLE LABELS\n"
        + "\n".join(labels)
        + "\n.\n"
    )
    rows = zip(*(values for *_, values in columns), strict=True)
    widths = [width for _, width, *_ in columns]
    (directory / f"{stem}.txt").write_text(
        "".join(
            "".join(f"{v:>{w}}" for v, w in zip(row, widths, strict=True))
            + "\n"
            for row in rows
        )
    )


def _write_family(root, wave, cases, amounts=None):
    """Write an invented family file, with a family for each case.

    A case gives the nonzero codes of its family by variable. ``amounts``
    replaces a family's two amounts by its place in the list. The rows run
    backwards, so that no reader can rely on the order of family numbers.
    """
    amounts = amounts or {}
    pairs = [
        amounts.get(i, (20_000 + i, 10_000 + i)) for i in range(len(cases))
    ]
    if wave < 1994:
        entry = family._PRE94[wave]
        interview, head, wife = (
            entry[name] for name in ("interview", "head", "wife")
        )
    else:
        interview = ("NUMBER", f"{wave} FAMILY INTERVIEW (ID) NUMBER")
        head = ("AMOUNT1", f"LABOR INCOME OF HEAD-{wave - 1}")
        wife = ("AMOUNT2", f"LABOR INCOME OF WIFE-{wave - 1}")
    columns = [
        (interview[0], 4, interview[1], [i + 1 for i in range(len(cases))]),
        (head[0], 8, head[1], [pair[0] for pair in pairs]),
        (wife[0], 8, wife[1], [pair[1] for pair in pairs]),
        *(
            (name, 1, label, [case.get(name, 0) for case in cases])
            for name, label in _labels(wave).items()
        ),
    ]
    _write(
        root / "family" / str(wave),
        f"FAM{wave}",
        [(*start, values[::-1]) for *start, values in columns],
    )


def _write_people(root, waves, families, changes=None):
    """Write an invented individual file: a couple in every family.

    ``changes`` maps (person, concept) to a value for all waves. Persons
    count from 0, the reference person of each family before the spouse.
    """
    people = range(2 * families)
    columns = [
        ("ER30001", 4, "1968 INTERVIEW NUMBER", [i // 2 + 1 for i in people]),
        ("ER30002", 3, "PERSON NUMBER 68", [i % 2 + 1 for i in people]),
    ]
    for wave in waves:
        if wave == 1968:
            continue  # The individual file has no sequence number for 1968.
        year = f"{wave % 100:02d}"
        pair = (1, 2) if wave < 1983 else (10, 20)
        concepts = {
            "age": (
                f"AGE OF INDIVIDUAL {year}",
                [30 + i % 40 for i in people],
            ),
            "sequence": (
                f"SEQUENCE NUMBER {year}",
                [i % 2 + 1 for i in people],
            ),
            "relationship": (
                f"RELATIONSHIP TO HEAD {year}",
                [pair[i % 2] for i in people],
            ),
            "weight": (
                f"INDIVIDUAL WEIGHT {year}",
                [10 + i % 7 for i in people],
            ),
            "interview": (
                f"{wave} INTERVIEW NUMBER",
                [i // 2 + 1 for i in people],
            ),
        }
        for name, (label, values) in concepts.items():
            for (person, changed), value in (changes or {}).items():
                if changed == name:
                    values[person] = value
            columns.append((f"{name[:3].upper()}{wave}", 4, label, values))
    _write(root / "ind2023er", "IND2023ER", columns)


def _panel(root, wave, cases, amounts=None):
    """The new panel for one wave, by (family, person), both from 0."""
    _write_family(root, wave, cases, amounts)
    _write_people(root, (wave,), len(cases))
    panel = family_accuracy.family_accuracy_panel(waves=(wave,), data_dir=root)
    keys = [
        (int(i) // 1000 - 1, role)
        for i, role in zip(panel.person_id, panel.role, strict=True)
    ]
    return panel.set_index(pd.MultiIndex.from_tuples(keys))


def _single_code_cases(wave):
    """No code at all, then each listed code of each field alone."""
    cases = [{}]
    for role in ROLES:
        for part, (variable, _) in FIELDS[wave][role].items():
            for code in family_accuracy.code_answers(wave, role, part):
                if code and {variable: code} not in cases:
                    cases.append({variable: code})
    return cases


def _expected(wave, role, case):
    """The answer and codes for a family with at most one nonzero code."""
    answer = "no"
    codes = dict.fromkeys((f"code_{p}" for p in family_accuracy.PARTS), None)
    for part, (variable, _) in FIELDS[wave][role].items():
        code = case.get(variable, 0)
        codes[f"code_{part}"] = code
        if code:
            answer = family_accuracy.code_answers(wave, role, part)[code]
    return {"any_assigned": answer} | codes


def _found(row):
    """A result row's answer and codes, with None where a field is missing."""
    names = ["any_assigned", *(f"code_{p}" for p in family_accuracy.PARTS)]
    return {name: None if pd.isna(row[name]) else row[name] for name in names}


@pytest.fixture(scope="module")
def every_code_dir(tmp_path_factory) -> Path:
    """All waves, with a family for each listed code of each field."""
    root = tmp_path_factory.mktemp("every_code")
    cases = {wave: _single_code_cases(wave) for wave in WAVES}
    size = max(map(len, cases.values()))
    for wave in WAVES:
        _write_family(
            root, wave, cases[wave] + [{}] * (size - len(cases[wave]))
        )
    _write_people(root, WAVES, size)
    return root


# The table


def test_old_table_is_unchanged():
    """Finished runs hash a column that this table fills."""
    text = json.dumps(
        [family._ACC_COMPONENTS, family.WAVES_WITHOUT_ACC], sort_keys=True
    )
    assert (
        hashlib.sha256(text.encode()).hexdigest()
        == "8cfcf97dd903397731add0788777187e90f6b386d98635f01be85442aab2b759"
    )


def test_table_holds_every_field_of_the_old_one():
    assert tuple(FIELDS) == WAVES
    for wave, roles in family._ACC_COMPONENTS.items():
        for role, fields in roles.items():
            assert set(fields) <= set(FIELDS[wave][role].values()), wave


def test_added_fields_before_1994():
    added = {
        (wave, role, part): variable
        for wave in range(1968, 1994)
        for role in ROLES
        for part, (variable, label) in FIELDS[wave][role].items()
        if (variable, label)
        not in family._ACC_COMPONENTS.get(wave, {}).get(role, ())
    }
    assert added == {
        (1968, "head", "total"): "V85",
        (1968, "spouse", "total"): "V86",
        (1969, "head", "total"): "V515",
        (1969, "spouse", "total"): "V517",
        (1976, "head", "wages"): "V4374",
        (1976, "head", "other_than_wages"): "V4378",
        (1993, "head", "other_job"): "V21750",
        (1993, "head", "practice"): "V21766",
        (1993, "head", "gardening"): "V21782",
        (1993, "head", "joint_farm"): "V21732",
        (1993, "head", "joint_business"): "V21735",
        (1993, "spouse", "joint_farm"): "V21732",
        (1993, "spouse", "joint_business"): "V21735",
    }


def test_fields_by_part_from_1994():
    """Each part's field follows its amount, so the numbers go up by two."""
    start = ["wages", "bonus", "overtime", "tips", "commission", "practice"]
    to_2001 = [*start, "gardening", "other_job", "extra_job"]
    to_2013 = [*start, "gardening", "extra_job", "other_job"]
    from_2015 = [*start, "extra_job", "other_job"]
    orders = {
        ("head", 1994): (4123, to_2001),
        ("head", 1995): (6963, to_2001),
        ("head", 1996): (9214, to_2001),
        ("head", 1997): (12081, ["total"]),
        ("head", 1999): (16464, ["total"]),
        ("head", 2001): (20426, to_2001),
        ("head", 2003): (24118, to_2013),
        ("head", 2005): (27914, to_2013),
        ("head", 2007): (40904, to_2013),
        ("head", 2009): (46812, to_2013),
        ("head", 2011): (52220, to_2013),
        ("head", 2013): (58021, to_2013),
        ("head", 2015): (65201, from_2015),
        ("head", 2017): (71278, from_2015),
        ("head", 2019): (77300, from_2015),
        ("head", 2021): (81627, from_2015),
        ("head", 2023): (85481, from_2015),
        ("spouse", 1994): (4145, ["total"]),
        ("spouse", 1995): (6985, ["total"]),
        ("spouse", 1996): (9236, ["total"]),
        ("spouse", 1997): (12083, ["total"]),
        ("spouse", 1999): (16466, ["total"]),
        ("spouse", 2001): (20448, ["total"]),
        ("spouse", 2003): (24136, ["total"]),
        ("spouse", 2005): (27944, ["total"]),
        ("spouse", 2007): (40934, ["total"]),
        ("spouse", 2009): (46842, ["total"]),
        ("spouse", 2011): (52250, ["total"]),
        ("spouse", 2013): (58051, ["total"]),
        ("spouse", 2015): (65229, from_2015),
        ("spouse", 2017): (71306, from_2015),
        ("spouse", 2019): (77328, from_2015),
        ("spouse", 2021): (81655, from_2015),
        ("spouse", 2023): (85509, from_2015),
    }
    assert orders == orders | {
        (role, wave): orders[role, wave]
        for role in ROLES
        for wave in WAVES
        if wave >= 1994
    }
    for (role, wave), (first, parts) in orders.items():
        found = {p: v for p, (v, _) in FIELDS[wave][role].items()}
        expected = {p: f"ER{first + 2 * i}" for i, p in enumerate(parts)}
        assert found == expected, (wave, role)


def test_every_part_of_every_total_has_a_field_or_a_stated_gap():
    """The parts of each total, restated from the codebooks' own lists."""
    shared = {"farm", "business", "bonus", "overtime", "commission"}
    shared |= {"practice", "roomers", "gardening"}
    itemized = {"wages", "bonus", "overtime", "tips", "commission"}
    itemized |= {"practice", "other_job", "extra_job"}
    one_field = {
        "head": {*range(1968, 1976), 1997, 1999},
        "spouse": {*WAVES} - {1993} - {*range(2015, 2024)},
    }
    without_field = set()
    for wave in WAVES:
        for role in ROLES:
            if wave in one_field[role]:
                parts = {"all"}
            elif wave <= 1992:
                parts = {"wages"} | shared
            elif wave == 1993 and role == "head":
                parts = itemized | {"gardening", "farm", "business", "roomers"}
            elif wave == 1993:
                parts = {"excl_farm_business", "farm", "business"}
            elif wave <= 2013:
                parts = itemized | {"gardening"}
            else:
                parts = itemized
            fields = set(FIELDS[wave][role])
            stated = family_accuracy.parts_without_own_field(wave, role)
            assert fields <= set(family_accuracy.PARTS)
            assert not fields & set(stated)
            assert (fields | set(stated)) >= parts, (wave, role)
            # Whatever is left over covers a stated part.
            covering = {field for field in stated.values() if field}
            assert fields - parts == covering, (wave, role)
            assert set(stated) <= parts, (wave, role)
            without_field |= {
                (wave, role, part) for part, by in stated.items() if not by
            }
    assert without_field == {(1993, "head", "roomers")}


def test_labels_name_their_part():
    words = {
        "wages": "WAGE",
        "other_than_wages": r"\bEXC?L?\b|^ACC V7$",
        "excl_farm_business": "EXCL BUS/FARM",
        "bonus": "BONUS",
        "overtime": "OVERTIME",
        "tips": "TIPS",
        "commission": "COMMISSION",
        "other_job": "MISC LABOR|OTHER JOB-RELATED",
        "practice": "PRACTICE",
        "gardening": "GARDENING",
        "extra_job": "EXTRA JOB|ADDITIONAL JOB",
        "joint_farm": "HD AND WF .*FARM",
        "joint_business": "HD AND WF .*BUSINESS",
    }
    for wave in WAVES:
        for role in ROLES:
            for part, (variable, label) in FIELDS[wave][role].items():
                if part != "total":
                    assert re.search(words[part], label), variable


def test_code_answers_by_period():
    """The codes that each period's codebooks list, written out."""
    periods = {}
    for wave in WAVES:
        for role in ROLES:
            for part in FIELDS[wave][role]:
                answers = family_accuracy.code_answers(wave, role, part)
                text = " ".join(f"{c}={a}" for c, a in sorted(answers.items()))
                periods.setdefault(text, set()).add((wave, role, part))
    size = "0=no 1=yes 2=yes"
    plain = "0=no 1=yes"
    method = "0=no 1=yes 2=yes 3=yes 4=yes 5=yes"
    latino = f"{method} 9=not_calculated"
    direct = "0=no 1=yes 2=undefined 3=undefined"
    extra_job = "0=no 1=yes 2=undefined 5=undefined"
    assert set(periods) == {size, plain, method, latino, direct, extra_job}
    assert periods[extra_job] == {(2001, "head", "extra_job")}
    assert periods[direct] == {
        (1997, "head", "total"),
        (1999, "head", "total"),
    }
    assert {wave for wave, *_ in periods[size]} == {*range(1968, 1993)}
    assert {wave for wave, *_ in periods[latino]} == {1994, 1995}
    assert {wave for wave, *_ in periods[plain]} == {1993, 1997, 1999}
    assert {wave for wave, *_ in periods[method]} == {
        1996,
        *range(2001, 2024, 2),
    }
    with pytest.raises(KeyError, match="tips"):
        family_accuracy.code_answers(1970, "head", "tips")


# The reader


def test_one_code_alone_decides_the_answer(every_code_dir):
    """For every wave, person, part and listed code.

    Each family has one nonzero code at most. Its answer and its codes, for
    both people, must be those of that code and of nothing else.
    """
    panel = family_accuracy.family_accuracy_panel(data_dir=every_code_dir)
    rows = {
        (row["period"] + 1, row["person_id"] // 1000 - 1, row["role"]): row
        for row in panel.to_dict("records")
    }
    # The panel has no people for 1968, so take that wave from its families.
    first = family_accuracy._family_accuracy(1968, every_code_dir)
    for row in first.to_dict("records"):
        rows[1968, row["interview"] - 1, row["role"]] = row
    seen = set()
    for wave in WAVES:
        for place, case in enumerate(_single_code_cases(wave)):
            for role in ROLES:
                expected = _expected(wave, role, case)
                assert _found(rows[wave, place, role]) == expected, (
                    wave,
                    role,
                    case,
                )
                if expected["any_assigned"] == "yes":
                    seen.add((wave, role, *case))
    assert seen == {
        (wave, role, variable)
        for wave in WAVES
        for role in ROLES
        for variable, _ in FIELDS[wave][role].values()
    }


def test_rows_and_amounts_are_those_of_the_old_panel(every_code_dir):
    old = family.family_earnings_panel(data_dir=every_code_dir)
    new = family_accuracy.family_accuracy_panel(data_dir=every_code_dir)
    assert len(new) > 5_000
    pd.testing.assert_frame_equal(
        new[KEPT_COLUMNS], old.drop(columns="earnings_acc")
    )
    codes = [f"code_{part}" for part in family_accuracy.PARTS]
    assert list(new.columns) == [*KEPT_COLUMNS, "any_assigned", *codes]
    assert new.any_assigned.isin(family_accuracy.ANSWERS).all()
    assert set(new[codes].dtypes) == {pd.Int8Dtype()}


def test_dropped_rows_and_wave_order_match_the_old_panel(tmp_path):
    """People that the old panel leaves out stay out, in any wave order."""
    waves = (2001, 1977, 1994)
    amounts = {0: (NOT_CALCULATED, 7), 3: (0, NOT_CALCULATED)}
    for wave in waves:
        _write_family(tmp_path, wave, [{}] * 6, amounts)
    changes = {
        (2, "weight"): 0,
        (4, "sequence"): 81,
        (5, "relationship"): 30,
        (8, "interview"): 99,
        (10, "interview"): 1,
    }
    _write_people(tmp_path, waves, 6, changes)
    for use in (waves, waves[::-1], waves[:1], (1994, 1994)):
        old = family.family_earnings_panel(waves=use, data_dir=tmp_path)
        new = family_accuracy.family_accuracy_panel(
            waves=use, data_dir=tmp_path
        )
        assert 0 < len(old) < 12 * len(use)
        pd.testing.assert_frame_equal(
            new[KEPT_COLUMNS], old.drop(columns="earnings_acc")
        )
        assert (new.any_assigned == "no").all()


@pytest.mark.parametrize("wave", [1977, 1993, 2013, 2023])
def test_changing_one_part_changes_nothing_else(tmp_path, wave):
    """Among mixed codes, only that part and the answer can move."""
    variables = list(_labels(wave))
    cases = [{variables[-1]: 1}, {variables[0]: 1}, {}]
    before = _panel(tmp_path, wave, cases)
    for variable in variables:
        changed = [dict(case) for case in cases]
        changed[2][variable] = 1
        after = _panel(tmp_path, wave, changed)
        expected = before.copy()
        for role in ROLES:
            for part, (name, _) in FIELDS[wave][role].items():
                if name == variable:
                    expected.loc[(2, role), f"code_{part}"] = 1
                    expected.loc[(2, role), "any_assigned"] = "yes"
        pd.testing.assert_frame_equal(after, expected)


def test_joint_fields_of_1993_count_for_both_people(tmp_path):
    panel = _panel(
        tmp_path, 1993, [{"V21732": 1}, {"V21735": 1}, {"V21808": 1}]
    )
    answers = panel.any_assigned.unstack()
    assert answers.values.tolist() == [
        ["yes", "yes"],
        ["yes", "yes"],
        ["no", "yes"],
    ]
    assert panel.code_joint_farm.unstack().values.tolist()[0] == [1, 1]
    assert panel.code_joint_business.unstack().values.tolist()[1] == [1, 1]


@pytest.mark.parametrize("wave", [1994, 1995])
def test_code_nine_is_neither_assigned_nor_reported(tmp_path, wave):
    nine = dict.fromkeys(_labels(wave), 9)
    bonus, _ = FIELDS[wave]["head"]["bonus"]
    panel = _panel(
        tmp_path,
        wave,
        [nine, nine, nine | {bonus: 2}],
        amounts={0: (NOT_CALCULATED, NOT_CALCULATED)},
    )
    # The old panel drops an amount that wasn't calculated, so this one does.
    assert 0 not in panel.index
    assert panel.any_assigned.to_dict() == {
        (1, "head"): "not_calculated",
        (1, "spouse"): "not_calculated",
        (2, "head"): "yes",
        (2, "spouse"): "not_calculated",
    }
    assert panel.loc[(1, "head"), "code_wages"] == 9


def test_codes_without_a_meaning_are_undefined(tmp_path):
    for wave, code in ((1997, 2), (1997, 3), (1999, 2), (1999, 3)):
        variable, _ = FIELDS[wave]["head"]["total"]
        panel = _panel(tmp_path, wave, [{variable: code}])
        assert panel.any_assigned.tolist() == ["undefined", "no"]
        assert panel.loc[(0, "head"), "code_total"] == code
    # An assigned part decides, whatever the others say.
    panel = _panel(
        tmp_path,
        2001,
        [{"ER20442": 2}, {"ER20442": 5}, {"ER20442": 5, "ER20426": 1}],
    )
    heads = panel[panel.role == "head"]
    assert heads.any_assigned.tolist() == ["undefined", "undefined", "yes"]


@pytest.mark.parametrize(
    ("wave", "variable", "code"),
    [
        (1968, "V86", 3),
        (1992, "V20435", 9),
        (1993, "V21782", 2),
        (1995, "ER6975", 6),
        (1996, "ER9218", 9),
        (1997, "ER12083", 2),
        (2001, "ER20442", 3),
        (2023, "ER85519", 7),
        (2023, "ER85519", " "),
    ],
)
def test_a_code_the_codebook_does_not_list_fails(
    tmp_path, wave, variable, code
):
    _write_family(tmp_path, wave, [{}, {variable: code}])
    with pytest.raises(ValueError, match=rf"{variable} holds") as error:
        family_accuracy._family_accuracy(wave, tmp_path)
    assert ("a blank" if code == " " else str(code)) in str(error.value)


def test_a_family_with_only_blank_codes_fails(tmp_path):
    blank = dict.fromkeys(_labels(1969), " ")
    _write_family(tmp_path, 1969, [{}, blank, {}])
    with pytest.raises(ValueError, match="2 rows .* 3 families"):
        family_accuracy._family_accuracy(1969, tmp_path)


def test_a_changed_label_fails_for_every_field(tmp_path):
    for wave in WAVES:
        _write_family(tmp_path, wave, [{}])
        setup = tmp_path / "family" / str(wave) / f"FAM{wave}.sps"
        text = setup.read_text()
        for variable, label in _labels(wave).items():
            line = f'   {variable:<12} "{label}"'
            assert line in text
            setup.write_text(text.replace(line, line[:-1] + ' X"'))
            with pytest.raises(ValueError, match=f"variable {variable} "):
                family_accuracy._family_accuracy(wave, tmp_path)


def test_a_changed_label_fails_in_the_panel(tmp_path):
    """Here in a field that the old table doesn't have."""
    _write_family(tmp_path, 2001, [{}])
    _write_people(tmp_path, (2001,), 1)
    setup = tmp_path / "family" / "2001" / "FAM2001.sps"
    setup.write_text(setup.read_text().replace("ACC TIPS OF", "TIPS OF"))
    assert len(family.family_earnings_panel(waves=(2001,), data_dir=tmp_path))
    with pytest.raises(ValueError, match="ER20432"):
        family_accuracy.family_accuracy_panel(waves=(2001,), data_dir=tmp_path)


def test_a_repeated_family_number_fails(tmp_path):
    _write_family(tmp_path, 1994, [{}, {}])
    _write_people(tmp_path, (1994,), 2)
    data = tmp_path / "family" / "1994" / "FAM1994.txt"
    row = data.read_text().splitlines()[0]
    data.write_text(f"{row}\n{row}\n")
    with pytest.raises(ValueError, match="many-to-one"):
        family_accuracy.family_accuracy_panel(waves=(1994,), data_dir=tmp_path)


def test_table_is_the_one_checked_against_the_setup_files():
    """Holds the labels where the setup files aren't there to check them.

    After a change to the table, run the next test on a machine with the
    setup files before you replace the hash.
    """
    text = json.dumps(FIELDS, sort_keys=True)
    assert (
        hashlib.sha256(text.encode()).hexdigest()
        == "3d19e516a51f91e57ff92323adbaa9f04a6341e51092167b9c979935ee9c1d82"
    )


def test_real_setup_files_carry_the_labels():
    """Reads setup files only, and names variables without their labels."""
    if not (REAL_FAMILY / "2023").is_dir():
        pytest.skip("PSID family files not staged")
    changed = []
    for wave in WAVES:
        (setup,) = (
            path
            for path in (REAL_FAMILY / str(wave)).glob("*.sps")
            if not path.name.lower().endswith("_formats.sps")
        )
        labels = psid.parse_sps_labels(setup)
        for variable, label in _labels(wave).items():
            if labels.get(variable, "").split() != label.split():
                changed.append((wave, variable))
    assert changed == []


# Who uses the old column


def _files_with_old_names(root):
    return {
        path.relative_to(root).as_posix()
        for folder in ("src", "scripts")
        for path in (root / folder).rglob("*")
        if path.is_file()
        and "__pycache__" not in path.parts
        and OLD_NAMES.search(path.read_bytes())
    }


def test_no_new_file_uses_the_old_accuracy_column():
    found = _files_with_old_names(REPO_ROOT)
    assert "src/populace_dynamics/data/family.py" in found
    new = sorted(found - MAY_USE_OLD_NAMES)
    if new:
        pytest.fail(
            "These files name the incomplete accuracy column:\n"
            + "\n".join(new),
            pytrace=False,
        )


def test_the_search_for_the_old_names_finds_them(tmp_path):
    names = ("earnings_acc", "head_acc", "spouse_acc")
    names += ("_ACC_COMPONENTS", "WAVES_WITHOUT_ACC")
    for name in names:
        folder = tmp_path / "scripts" / name
        folder.mkdir(parents=True)
        (folder / "uses.py").write_text(f"x = family.{name}\n")
        (folder / "other.py").write_text(f"x = my{name}_count\n")
    (tmp_path / "src" / "__pycache__").mkdir(parents=True)
    (tmp_path / "src" / "__pycache__" / "a.pyc").write_text("head_acc")
    (tmp_path / "src" / "notes.json").write_text('{"head_acc": 1}')
    assert _files_with_old_names(tmp_path) == {
        "src/notes.json",
        *(f"scripts/{name}/uses.py" for name in names),
    }
