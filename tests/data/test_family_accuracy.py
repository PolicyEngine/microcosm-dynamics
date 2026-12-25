"""Tests for the complete table of labor-income accuracy fields."""

from __future__ import annotations

import hashlib
import json
import re
from itertools import combinations, permutations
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
#
# The search finds these names where they are written out as whole words, also
# behind an escape of one letter, such as \b in a string. It doesn't see a
# name behind a longer escape or with something added, such as the ending that
# a pandas merge gives a repeated column. It doesn't see a column taken by its
# place or a part of its name, a name put together from pieces, or an old
# panel that is handed on whole either, and it doesn't look at further uses in
# a file on this list.
OLD_NAMES = re.compile(
    rb"(?:\b|(?<=\\[A-Za-z]))"
    rb"(earnings_acc|head_acc|spouse_acc|_ACC_COMPONENTS|WAVES_WITHOUT_ACC)\b"
)
MAY_USE_OLD_NAMES = {
    "docs/design/track_b_b0_2_evidence/invented_panel.py",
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
    "tests/cohorts/test_psid2010.py",
    "tests/data/test_family.py",
    "tests/data/test_family_accuracy.py",
    "tests/data/test_psid_job_context_reader.py",
    "tests/test_imputation_sensitivity.py",
    "tests/test_registered_m6_candidate2_inputs.py",
    "tests/test_track_b_b0_1_counts.py",
    "tests/test_track_b_b0_2_counts.py",
    "tests/track_u2/test_u2_birth_bounds.py",
    "tests/track_u2/test_u2_loader.py",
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

    ``changes`` maps (person, concept) to a value for all waves, or to a
    dict with values by wave. Persons count from 0, the reference person of
    each family before the spouse.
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
                if changed == name and isinstance(value, dict):
                    values[person] = value.get(wave, values[person])
                elif changed == name:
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
    assert set(orders) == {
        (role, wave) for role in ROLES for wave in WAVES if wave >= 1994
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
                # The total adds the labor part of these four.
                parts = itemized | {"farm", "business", "roomers"}
                parts |= {"gardening_labor"}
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


def test_labor_parts_of_1993_name_the_broader_field():
    """Those fields rate the whole income, and the totals add a part of it."""
    couple = {"farm": "joint_farm", "business": "joint_business"}
    stated = family_accuracy.parts_without_own_field
    assert stated(1993, "spouse") == couple
    assert stated(1993, "head") == couple | {
        "gardening_labor": "gardening",
        "roomers": None,
    }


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
        new[KEPT_COLUMNS], old.drop(columns="earnings_acc"), check_exact=True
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
            new[KEPT_COLUMNS],
            old.drop(columns="earnings_acc"),
            check_exact=True,
        )
        assert (new.any_assigned == "no").all()


def test_losses_large_amounts_and_changing_people_stay_exact(tmp_path):
    """Beside a loss, too, an assigned amount is marked as assigned."""
    waves = (1977, 1994)
    for wave, wages in ((1977, "V5284"), (1994, "ER4123")):
        amounts = {0: (-2_500, 7_654_321), 1: (0, -30)}
        _write_family(tmp_path, wave, [{wages: 1}, {}], amounts)
    changes = {
        (0, "age"): {1977: 34, 1994: 51},
        (0, "weight"): {1977: 1.25, 1994: 20.5},
        (3, "age"): {1977: 30, 1994: 48},
    }
    _write_people(tmp_path, waves, 2, changes)
    panel = family_accuracy.family_accuracy_panel(
        waves=waves, data_dir=tmp_path
    )
    columns = [*KEPT_COLUMNS, "any_assigned"]
    assert panel[columns].values.tolist() == [
        [1001, 1976, -2_500, "head", 34, 1.25, "yes"],
        [1001, 1993, -2_500, "head", 51, 20.5, "yes"],
        [1002, 1976, 7_654_321, "spouse", 31, 11, "no"],
        [1002, 1993, 7_654_321, "spouse", 31, 11, "no"],
        [2001, 1976, 0, "head", 32, 12, "no"],
        [2001, 1993, 0, "head", 32, 12, "no"],
        [2002, 1976, -30, "spouse", 30, 13, "no"],
        [2002, 1993, -30, "spouse", 48, 13, "no"],
    ]


def test_codes_follow_a_person_who_changes_families(tmp_path):
    """Each wave's codes come from the family of that wave's interview."""
    for wave, wages in ((1977, "V5284"), (1994, "ER4123")):
        cases = [{}, {wages: 1}, {wages: 2}]
        _write_family(tmp_path, wave, cases)
    changes = {(0, "interview"): {1977: 2, 1994: 3}}
    _write_people(tmp_path, (1977, 1994), 3, changes)
    panel = family_accuracy.family_accuracy_panel(
        waves=(1977, 1994), data_dir=tmp_path
    )
    heads = panel[panel.role == "head"].set_index(["person_id", "period"])
    assert heads.code_wages.unstack().to_dict("index") == {
        1001: {1976: 1, 1993: 2},
        2001: {1976: 1, 1993: 1},
        3001: {1976: 2, 1993: 2},
    }
    assert heads.earnings.loc[1001].tolist() == [20_001, 20_002]


@pytest.mark.parametrize("wave", [w for w in WAVES if len(_labels(w)) > 2])
def test_a_second_code_changes_nothing_else(tmp_path, wave):
    """A family has a code in one field and gets one in another.

    Every pair of listed codes, each of them once as the first and once as
    the second. The first code must stay, and only the second code's own
    column and the answer can change.
    """
    order = ("yes", "undefined", "not_calculated", "no")
    single = _single_code_cases(wave)[1:]
    pairs = [a | b for a, b in combinations(single, 2) if a.keys() != b.keys()]
    cases = single + pairs
    rows = {
        (*sorted(cases[place].items()), role): _found(row)
        for (place, role), row in _panel(tmp_path, wave, cases).iterrows()
    }
    assert len(rows) == 2 * len(cases)
    for first, second in permutations(single, 2):
        if first.keys() == second.keys():
            continue
        for role in ROLES:
            expected = dict(rows[(*first.items(), role)])
            for part, (variable, _) in FIELDS[wave][role].items():
                if variable not in second:
                    continue
                code = second[variable]
                listed = family_accuracy.code_answers(wave, role, part)
                answers = (expected["any_assigned"], listed[code])
                expected["any_assigned"] = min(answers, key=order.index)
                expected[f"code_{part}"] = code
            both = sorted((first | second).items())
            assert rows[(*both, role)] == expected, (role, first, second)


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
    ("wave", "variable", "code", "listed"),
    [
        (1968, "V86", 3, "0, 1, 2"),
        (1992, "V20435", 9, "0, 1, 2"),
        (1993, "V21782", 2, "0, 1"),
        (1995, "ER6975", 6, "0, 1, 2, 3, 4, 5, 9"),
        (1996, "ER9218", 9, "0, 1, 2, 3, 4, 5"),
        (1997, "ER12083", 2, "0, 1"),
        (2001, "ER20442", 3, "0, 1, 2, 5"),
        (2023, "ER85519", 7, "0, 1, 2, 3, 4, 5"),
    ],
)
def test_a_code_the_codebook_does_not_list_fails(
    tmp_path, wave, variable, code, listed
):
    """The message is given in full, so it names no family and no person."""
    # Wave 1968 needs a later one, because it has no people of its own.
    waves = (1968, 1969) if wave == 1968 else (wave,)
    for use in waves:
        _write_family(tmp_path, use, [{}, {variable: code}])
    _write_people(tmp_path, waves, 2)
    with pytest.raises(ValueError) as error:
        family_accuracy.family_accuracy_panel(waves=waves, data_dir=tmp_path)
    assert str(error.value) == (
        f"Family wave {wave}: variable {variable} holds {code}, but the "
        f"codebook lists only {listed}."
    )


def test_bad_codes_fail_in_families_without_people(tmp_path):
    """Two of them, and the message names both."""
    cases = [{}, {"ER6975": "X"}, {"ER6975": 7}]
    _write_family(tmp_path, 1995, cases)
    _write_people(tmp_path, (1995,), 1)
    with pytest.raises(ValueError, match="variable ER6975 holds 7, X, but"):
        family_accuracy.family_accuracy_panel(waves=(1995,), data_dir=tmp_path)


@pytest.mark.parametrize("content", ["X", " ", None])
@pytest.mark.parametrize(
    ("wave", "variable", "listed"),
    [(1976, "V4380", "0, 1, 2"), (2023, "ER85521", "0, 1, 2, 3, 4, 5")],
)
def test_an_unreadable_code_fails_before_the_old_reader(
    tmp_path, wave, variable, listed, content
):
    """A letter, a blank, and a record that ends before the field.

    The old reader turns the first field into a number too. It doesn't read
    the second one.
    """
    old = family._ACC_COMPONENTS[wave]["spouse"]
    assert (variable in dict(old)) == (wave == 1976)
    _write_family(tmp_path, wave, [{}, {variable: content or 0}])
    _write_people(tmp_path, (wave,), 2)
    if content is None:
        assert list(_labels(wave))[-1] == variable
        data = tmp_path / "family" / str(wave) / f"FAM{wave}.txt"
        first, second = data.read_text().splitlines()
        data.write_text(f"{first[:-1]}\n{second}\n")
    with pytest.raises(ValueError) as error:
        family_accuracy.family_accuracy_panel(waves=(wave,), data_dir=tmp_path)
    assert str(error.value) == (
        f"Family wave {wave}: variable {variable} holds "
        f"{'X' if content == 'X' else 'a blank'}, but the codebook lists "
        f"only {listed}."
    )


def test_a_family_with_only_blank_codes_fails(tmp_path):
    blank = dict.fromkeys(_labels(1969), " ")
    _write_family(tmp_path, 1969, [{}, blank, {}])
    _write_people(tmp_path, (1969,), 3)
    with pytest.raises(ValueError, match="1969: variable V515 holds a blank"):
        family_accuracy.family_accuracy_panel(waves=(1969,), data_dir=tmp_path)


def test_waves_that_give_no_panel_fail(tmp_path):
    _write_family(tmp_path, 1968, [{}])
    _write_people(tmp_path, (1968, 1969), 1)
    # The people of 1968 can't be matched, and there was no wave in 1998.
    for wave, message in ((1968, "max_period=1968"), (1998, "Wave 1998 is")):
        for reader in (
            family.family_earnings_panel,
            family_accuracy.family_accuracy_panel,
        ):
            with pytest.raises(ValueError, match=message):
                reader(waves=(wave,), data_dir=tmp_path)
    with pytest.raises(ValueError, match="1998 is not in the table"):
        family_accuracy.family_accuracy_panel(waves=(1998,), data_dir=tmp_path)


def test_a_person_repeated_in_another_wave_does_no_harm(tmp_path):
    """Here twice in 1977, when only 1994 is asked for."""
    _write_family(tmp_path, 1994, [{}, {}])
    changes = {(2, "sequence"): {1994: 81}}
    _write_people(tmp_path, (1977, 1994), 2, changes)
    data = tmp_path / "ind2023er" / "IND2023ER.txt"
    lines = data.read_text().splitlines()
    lines[2] = lines[0][:7] + lines[2][7:]
    data.write_text("\n".join(lines) + "\n")
    old = family.family_earnings_panel(waves=(1994,), data_dir=tmp_path)
    new = family_accuracy.family_accuracy_panel(
        waves=(1994,), data_dir=tmp_path
    )
    assert list(new.person_id) == list(old.person_id) == [1001, 1002, 2002]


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


@pytest.mark.parametrize(
    ("number", "problem"),
    [
        ("   1", "repeats"),
        ("    ", "is blank or not a number"),
        ("  7X", "is blank or not a number"),
    ],
)
def test_a_bad_family_number_fails(tmp_path, number, problem):
    """The message is given in full, so it doesn't show the number."""
    _write_family(tmp_path, 1994, [{}, {}])
    _write_people(tmp_path, (1994,), 2)
    data = tmp_path / "family" / "1994" / "FAM1994.txt"
    second, first = data.read_text().splitlines()
    data.write_text(f"{number}{second[4:]}\n{first}\n")
    with pytest.raises(ValueError) as error:
        family_accuracy.family_accuracy_panel(waves=(1994,), data_dir=tmp_path)
    assert str(error.value) == (
        f"Family wave 1994: a family number {problem}."
    )


def test_a_person_repeated_in_a_wave_asked_for_fails(tmp_path):
    """The message is given in full, so it names no person."""
    waves = (1977, 1994)
    for wave in waves:
        _write_family(tmp_path, wave, [{}, {}])
    changes = {(2, "sequence"): {1977: 81}}
    _write_people(tmp_path, waves, 2, changes)
    data = tmp_path / "ind2023er" / "IND2023ER.txt"
    lines = data.read_text().splitlines()
    lines[2] = lines[0][:7] + lines[2][7:]
    data.write_text("\n".join(lines) + "\n")
    with pytest.raises(ValueError) as error:
        family_accuracy.family_accuracy_panel(waves=waves, data_dir=tmp_path)
    assert str(error.value) == (
        "Individual file, wave 1994: a person repeats."
    )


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


# Who names the old column


def _files_with_old_names(root):
    """Python files anywhere, and any file under src and scripts."""
    found = set()
    for top in root.glob("[!.]*"):
        every = top.name in {"src", "scripts"}
        for path in (top, *top.rglob("*" if every else "*.py")):
            name = path.relative_to(root)
            if (
                path.is_file()
                and (every or path.suffix == ".py")
                and "__pycache__" not in name.parts
                and OLD_NAMES.search(path.read_bytes())
            ):
                found.add(name.as_posix())
    return found


def test_no_other_file_names_the_old_accuracy_column():
    found = _files_with_old_names(REPO_ROOT)
    assert "src/populace_dynamics/data/family.py" in found
    new = sorted(found - MAY_USE_OLD_NAMES)
    if new:
        pytest.fail(
            "These files contain a name that leads to the incomplete "
            "accuracy column. New code should use family_accuracy_panel:\n"
            + "\n".join(new),
            pytrace=False,
        )


def test_the_search_for_the_old_names_finds_them(tmp_path):
    names = ("earnings_acc", "head_acc", "spouse_acc")
    names += ("_ACC_COMPONENTS", "WAVES_WITHOUT_ACC")
    texts = {
        "uses": "x = family.{}\n",
        "pattern": r"x = panel.filter(regex=r'\b{}\b')",
        "lines": r"x = 'earnings\n{}'.split()",
        "other": "x = my{}_count\n",
    }
    for name in names:
        folder = tmp_path / "scripts" / name
        folder.mkdir(parents=True)
        for stem, text in texts.items():
            (folder / f"{stem}.py").write_text(text.format(name))
    for place, text in {
        "src/__pycache__/a.pyc": "head_acc",
        "src/notes.json": '{"head_acc": 1}',
        "scripts/run.sh": "echo head_acc",
        "docs/design/evidence/uses.py": "x = panel['earnings_acc']",
        "docs/design/notes.md": "head_acc",
        "tests/test_new.py": "x = panel.earnings_acc",
        "top.py": "x = panel.earnings_acc",
        ".venv/a.py": "head_acc",
    }.items():
        (tmp_path / place).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / place).write_text(text)
    assert _files_with_old_names(tmp_path) == {
        "src/notes.json",
        "scripts/run.sh",
        "docs/design/evidence/uses.py",
        "tests/test_new.py",
        "top.py",
        *(
            f"scripts/{name}/{stem}.py"
            for name in names
            for stem in ("uses", "pattern", "lines")
        ),
    }
