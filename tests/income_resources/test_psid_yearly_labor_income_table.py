"""Test the field table and compare it with the other PSID registries."""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import (
    MISSING,
    FrozenInstanceError,
    fields,
    is_dataclass,
    replace,
)
from operator import delitem, setitem

import pytest

from populace_dynamics.data import (
    family,
    family_income,
    psid_income_items_registry,
    psid_income_wealth_registry,
)
from populace_dynamics.data import psid_yearly_labor_income as income
from populace_dynamics.data import (
    psid_yearly_labor_income_registry as registry,
)
from populace_dynamics.data.psid_covered_earnings_registry import (
    DIRECT_REFERENCE_YEARS,
)

WAVES = registry.registered_waves()
FIELDS = {
    (wave, field.variable): field
    for wave in WAVES
    for field in registry.wave_fields(wave).fields.values()
}
UNUSED = {"repeats parts", "job amount", "question", "accuracy"}
# Used only for some families, so money_fields doesn't name it.
SOMETIMES = {"couple if unsplit"}


# Each dollar field's codes, written out from its codebook entry. A field
# or code that is absent here must be absent from the table.
CODES = """
1969 unprinted=99999: head_labor wife_labor
1970-1982 top=99999: head_labor head_wages
1970-1983 top=99999: wife_labor
1976 top=99999 bottom=-9999: head_gardening_and_roomers_asset
1976 top=99999: head_gardening_and_roomers_labor
1976-1977 top=99999 unprinted=-9999: couple_business_asset
1976-1978 top=99999 bottom=-9999: head_farm_asset
1976-1982 top=99999: head_professional_practice
1976-1992 top=99999: head_farm_labor head_business_labor \
head_bonus_overtime_commissions
1977-1978 top=9999 bottom=-999: head_gardening_and_roomers_asset
1977-1978 top=9999: head_gardening_and_roomers_labor
1978 top=99999 bottom=-9999: couple_business_asset
1979 top=9999: couple_roomers_asset
1979 top=99999: head_market_gardening_labor head_roomers_labor
1979 top=99999 unprinted=-9999: couple_business_asset
1979-1980 top=9999 bottom=-999: couple_market_gardening_asset
1979-1980 top=99999 bottom=-9999: couple_farm_asset
1980 top=9999 unprinted=-999: couple_roomers_asset
1980 top=99999 bottom=-9999: couple_business_asset
1980-1982 top=9999: head_market_gardening_labor head_roomers_labor
1981-1992 top=99999 bottom=-9999: couple_market_gardening_asset \
couple_roomers_asset
1981-1992 top=999999 bottom=-99999: couple_business_asset couple_farm_asset
1983-1992 top=999999: head_labor head_wages head_professional_practice
1983-1993 top=99999: head_market_gardening_labor head_roomers_labor
1984-1992 top=999999: wife_labor
1993 top=99999 bottom=-9999: head_market_gardening_whole \
head_market_gardening_asset head_roomers_whole head_roomers_asset
1993 top=99999: head_professional_practice head_extra_job
1993 top=999999: head_bonus head_overtime head_tips head_commissions \
head_misc_labor
1993 top=9999999 bottom=-999999: head_farm_asset head_business_asset \
wife_farm_asset wife_business_asset
1993 top=9999999: head_labor wife_labor head_wages head_farm_labor \
head_business_labor couple_farm couple_business wife_farm_labor \
wife_business_labor wife_labor_except_farm_business
1994 bottom=-99999 sample=999999: couple_farm
1994 bottom=-999999 sample=9999999: head_business_asset \
head_market_gardening
1994-1995 bottom=-99999 sample=9999999: wife_business_asset
1994-1995 bottom=-999999 sample=9999999: couple_business
1994-1995 sample=999999: head_business_labor head_bonus head_overtime \
head_tips head_commissions head_misc_labor head_extra_job \
wife_business_labor
1994-1995 sample=9999999: head_labor wife_labor head_wages \
head_professional_practice
1995 bottom=-9999 sample=999999: couple_farm
1995 bottom=-99999 sample=9999999: head_business_asset head_market_gardening
1996 bottom=-9999 unprinted=999999: couple_farm
1996 bottom=-99999 unprinted=9999999: couple_business head_business_asset
1996 bottom=-999999 unprinted=9999999: wife_business_asset \
head_market_gardening
1996 unprinted=999999: head_business_labor head_bonus head_overtime \
head_tips head_commissions head_misc_labor head_extra_job \
wife_business_labor
1996 unprinted=9999999: head_labor wife_labor head_wages \
head_professional_practice
1997 top=999999: head_labor
1997 bottom=-99999 sample=9999999: head_business_asset wife_business_asset
1997 bottom=-99999 unprinted=999999: couple_farm couple_business
1997 bottom=-999999 sample=9999999: head_market_gardening
1997 sample=999999: head_business_labor head_bonus head_overtime head_tips \
head_commissions head_misc_labor head_extra_job wife_business_labor
1997 sample=9999999: head_wages head_professional_practice
1997 unprinted=999999: wife_labor
1999 top=9999997: wife_labor
1999 top=9999999 bottom=-999999: couple_farm
1999-2001 top=999999: head_extra_job
1999-2001 top=9999999 bottom=-999999: head_market_gardening
1999-2003 top=999999: head_business_labor wife_business_labor
1999-2009 top=999999: head_bonus head_overtime head_tips head_commissions \
head_misc_labor
1999-2009 top=9999999 bottom=-999999: couple_business head_business_asset \
wife_business_asset
1999-2009 top=9999999: head_labor head_wages head_professional_practice
2001 top=9999999 bottom=-99999: couple_farm
2001-2009 top=9999999: wife_labor
2003 top=9999999: head_market_gardening
2003-2005 top=999999 bottom=-99999: couple_farm
2003-2009 top=9999999: head_extra_job
2005-2009 top=9999999 bottom=-999999: head_market_gardening
2005-2009 top=9999999: head_business_labor wife_business_labor
2007-2009 top=9999999 bottom=-999999: couple_farm
2011-2013 unprinted=-999998,-999999,9999998,9999999: couple_farm \
couple_business head_business_asset wife_business_asset \
head_market_gardening
2011-2013 unprinted=999998,999999: head_bonus head_overtime head_tips \
head_commissions head_misc_labor
2011-2013 unprinted=9999998,9999999: head_labor wife_labor head_wages \
head_business_labor head_professional_practice head_extra_job \
wife_business_labor
"""

# Where each point belongs, except those on the job amounts.
POINTS = """
total_names_kinds head_labor 1969 1997
spouse_farm_and_business_unstated wife_labor 1969-1975 1977-1983
spouse_business_inside wife_labor 1976
spouse_parts_inside wife_labor 1984-1992
spouse_other_parts_unstated wife_labor 1994-2013
first_bracket_can_hold_a_loss family_business_income_bracket 1969
first_bracket_can_hold_a_loss head_farm_asset_bracket 1972-1975
first_bracket_can_hold_a_loss head_business_asset_bracket 1972-1975
first_bracket_can_hold_a_loss head_gardening_and_roomers_asset_bracket \
1972-1975
loss_without_a_code couple_roomers_asset 1980
losses_without_a_lowest_code couple_business_asset 1976-1977 1979
deductions_unstated head_wages 1970-1992
tips_and_extra_jobs_unstated head_wages 1970-1992
only_pay_left_out_of_wages head_bonus_overtime_commissions 1989
accuracy_code_cited_for_wages head_bonus_overtime_commissions 1986-1988 \
1990-1992
only_pay_left_out_elsewhere head_extra_job 1993-1997 1999 2001
extra_job_overlap_unstated head_extra_job 2003-2013
one_flag_for_nonwage_parts head_nonwage_labor_acc 1976-1992
accuracy_entry_describes_another_field head_labor_acc 1999
names_one_person head_farm_asset 1976-1978
names_one_person head_gardening_and_roomers_asset 1976-1978
kind_not_settled head_farm_gardening_roomers_bracket 1969
kind_not_settled head_gardening_and_roomers_labor_bracket 1970-1975
kind_not_settled head_gardening_and_roomers_asset_bracket 1970-1975
kind_not_settled head_gardening_and_roomers_labor 1976-1978
kind_not_settled head_gardening_and_roomers_asset 1976-1978
kind_not_settled head_roomers_labor 1979-1993
kind_not_settled couple_roomers_asset 1979-1992
kind_not_settled head_roomers_asset 1993
kind_not_settled head_roomers_whole 1993
kind_not_settled head_misc_labor 1993-1997 1999-2013
moved_to_rent head_roomers_labor 1993
moved_to_rent head_roomers_asset 1993
owner_shares_unstated head_business_labor 1994-2013
owner_shares_unstated head_business_asset 1994-2013
owner_shares_unstated wife_business_labor 1994-2013
owner_shares_unstated wife_business_asset 1994-2013
farm_covers_both couple_farm 1994-1996 1999-2001 2005-2013
farm_names_one_person_with_split couple_farm 1997
split_answer_not_printed couple_farm 1994-1997 1999-2001
farm_names_one_person couple_farm 2003
sixth_field_inferred formula 1972-1973
list_leaves_out_wages formula 1974
no_printed_list formula 1982
list_names_no_fields formula 1997
rounding_unstated formula 1997
"""


# The points that no entry settles. An entry states each of the others.
OPEN = {
    "accuracy_code_cited_for_wages",
    "split_answer_not_printed",
    "deductions_unstated",
    "kind_not_settled",
    "tips_and_extra_jobs_unstated",
    "sixth_field_inferred",
    "list_leaves_out_wages",
    "no_printed_list",
    "list_names_no_fields",
    "rounding_unstated",
    "spouse_farm_and_business_unstated",
    "spouse_business_inside",
    "spouse_other_parts_unstated",
    "owner_shares_unstated",
    "extra_job_overlap_unstated",
    "farm_names_one_person",
    "job_scope_unstated",
    "job_year_unit_unstated",
}


# Each accuracy field's codes, written out the same way.
ACCURACY = """
1969-1975 listed=0,1,2: head_labor_acc
1969-1992 listed=0,1,2: wife_labor_acc
1970-1992 listed=0,1,2: head_wages_acc
1976-1992 listed=0,1,2: head_nonwage_labor_acc
1993 listed=0,1: couple_farm_acc couple_business_acc head_wages_acc \
head_bonus_acc head_overtime_acc head_tips_acc head_commissions_acc \
head_misc_labor_acc head_professional_practice_acc \
head_market_gardening_acc head_roomers_acc head_extra_job_acc \
wife_labor_except_farm_business_acc
1994-1995 listed=0,1,2,3,4,5 sample=9: couple_farm_acc wife_labor_acc
1994-1995 listed=0,1,2,3,4,5,6 sample=9: couple_business_acc
1994-1995 listed=0,1,2,3,4,5 sample=9: head_wages_acc head_bonus_acc \
head_overtime_acc head_tips_acc head_commissions_acc \
head_professional_practice_acc head_market_gardening_acc \
head_misc_labor_acc head_extra_job_acc
1996 listed=0,1,2,3,4,5: couple_farm_acc wife_labor_acc head_wages_acc \
head_bonus_acc head_overtime_acc head_tips_acc head_commissions_acc \
head_professional_practice_acc head_market_gardening_acc \
head_misc_labor_acc head_extra_job_acc
1996 listed=0,1,2,3,4,5,6: couple_business_acc
1997 listed=0,1,2,3,4,5 sample=9: head_wages_acc head_bonus_acc \
head_overtime_acc head_tips_acc head_commissions_acc \
head_professional_practice_acc head_market_gardening_acc \
head_misc_labor_acc head_extra_job_acc
1997-1999 listed=0,1 wild=2,3: head_labor_acc
1997-1999 listed=0,1: couple_farm_acc couple_business_acc wife_labor_acc
1999 listed=0,1,2,3,4,5: head_extra_job_acc
1999-2013 listed=0,1,2,3,4,5: head_wages_acc head_bonus_acc \
head_overtime_acc head_tips_acc head_commissions_acc \
head_professional_practice_acc head_market_gardening_acc \
head_misc_labor_acc
2001 listed=0,1 wild=2,5: head_extra_job_acc
2001-2013 listed=0,1,2,3,4,5: couple_farm_acc wife_labor_acc
2001-2013 listed=0,1,2,3,4,5,6: couple_business_acc
2003-2013 listed=0,1,2,3,4,5: head_extra_job_acc
"""


def _span(text):
    """Return the registered waves in "1970-1975" or "1980"."""
    first, _, last = text.partition("-")
    return [w for w in WAVES if int(first) <= w <= int(last or first)]


def _folded(label):
    return " ".join(label.split())


def test_only_the_pinned_bytes_load():
    data = registry.TABLE_PATH.read_bytes()
    assert tuple(registry._parse(data)["waves"]) == WAVES
    for changed in (data + b"\n", data.replace(b"V7413", b"V7414"), b"{}"):
        with pytest.raises(registry.LaborIncomeError, match="bytes"):
            registry._parse(changed)


@pytest.mark.parametrize("fault", ["absent wave", "wrong year"])
def test_a_repinned_table_still_needs_the_direct_waves(monkeypatch, fault):
    table = json.loads(registry.TABLE_PATH.read_bytes())
    if fault == "absent wave":
        del table["waves"]["1980"]
    else:
        table["waves"]["1980"]["income_year"] = 1980
    data = json.dumps(table).encode()
    pin = hashlib.sha256(data).hexdigest()
    monkeypatch.setattr(registry, "TABLE_SHA256", pin)
    with pytest.raises(registry.LaborIncomeError):
        registry._parse(data)


def test_the_waves_are_the_direct_income_years():
    years = tuple(registry.wave_fields(wave).income_year for wave in WAVES)
    assert years == DIRECT_REFERENCE_YEARS
    assert len(WAVES) == 37
    for wave in (1968, 1998, 2000, 2015, 2023, "1980", True, None):
        with pytest.raises(registry.LaborIncomeError):
            registry.wave_fields(wave)


# No caller can change these in place. What a tuple holds is walked too.
PLAIN = (type(None), bool, int, str, tuple)


def _walk(value, place):
    """Yield all that a caller can reach from the value, and its place."""
    yield place, value
    if is_dataclass(value):
        inner = {
            item.name: getattr(value, item.name) for item in fields(value)
        }
    elif isinstance(value, Mapping):
        inner = value
    elif isinstance(value, tuple):
        inner = dict(enumerate(value))
    else:
        inner = {}
    for name, item in inner.items():
        yield from _walk(item, f"{place}, {name}")


def _refuses(change, *args):
    """Say whether a way to change something raises."""
    try:
        change(*args)
    except (TypeError, FrozenInstanceError):
        return True
    return False


def check_read_only(value, place):
    """Nothing that a caller can reach from the value changes in place.

    The walk finds the nested parts, and any other kind of object fails.
    """
    for where, found in _walk(value, place):
        if is_dataclass(found):
            for item in fields(found):
                same = getattr(found, item.name)
                assert _refuses(setattr, found, item.name, same), where
        elif isinstance(found, Mapping):
            for key in (*found, "invented"):
                assert _refuses(setitem, found, key, found.get(key)), where
            for key in tuple(found):
                assert _refuses(delitem, found, key), where
        else:
            assert type(found) in PLAIN, where


def test_the_table_is_read_only():
    """Every part of what the registry returns for every wave."""
    check_read_only(registry.registered_waves(), "waves")
    check_read_only(registry.points(), "points")
    for wave in WAVES:
        check_read_only(registry.wave_fields(wave), wave)
    # The walk gets to the innermost maps: eight job units in six waves.
    units = [
        found
        for wave in WAVES
        for _, found in _walk(registry.wave_fields(wave), wave)
        if isinstance(found, Mapping) and found.get("6") == "year"
    ]
    assert len(units) == 48


class CanSet(dict):
    """A map that a caller can write to, but not delete from."""

    def __delitem__(self, key):
        raise TypeError(key)


class CanDelete(dict):
    """A map that a caller can delete from, but not write to."""

    def __setitem__(self, key, value):
        raise TypeError(key)


def test_control_a_table_with_a_part_that_can_be_changed():
    unit = registry.wave_fields(2003).fields["head_job_1_amount_unit"]
    check_read_only(unit, "unit")
    for name, kind in (
        ("units", CanSet),
        ("units", CanDelete),
        ("listed", list),
    ):
        changed = kind(getattr(unit.codes, name))
        codes = replace(unit.codes, **{name: changed})
        with pytest.raises(AssertionError, match=f"unit, codes, {name}"):
            check_read_only(replace(unit, codes=codes), "unit")


@pytest.mark.parametrize("module", [income, registry])
def test_no_record_type_has_a_default_that_python_3_11_refuses(module):
    """Python 3.11 refuses a mapping as a dataclass default."""
    checked = 0
    for name in module.__all__:
        if is_dataclass(getattr(module, name)):
            for item in fields(getattr(module, name)):
                checked += 1
                assert item.default is MISSING or type(item.default) in PLAIN
    assert checked
    with pytest.raises(TypeError):
        registry.Codes().units["6"] = "year"


def test_a_field_listed_twice_raises():
    entry = json.loads(registry.TABLE_PATH.read_bytes())["waves"]["1980"]
    registry._wave(1980, entry)
    entry["fields"].append(entry["fields"][0])
    with pytest.raises(registry.LaborIncomeError, match="twice"):
        registry._wave(1980, entry)


def test_variables_never_repeat_and_columns_never_overlap():
    variables = [variable for _, variable in FIELDS]
    assert len(set(variables)) == len(variables)
    for wave in WAVES:
        columns = [
            column
            for field in registry.wave_fields(wave).fields.values()
            for column in range(field.start, field.end + 1)
        ]
        assert len(set(columns)) == len(columns)


# The farm entries that name the reference person alone.
OPEN_OWNERS = {(1997, "couple_farm"), (2003, "couple_farm")}


def test_only_two_farm_amounts_have_an_unsettled_owner():
    found = {
        (wave, field.field)
        for (wave, _), field in FIELDS.items()
        if field.owner == "reference person or couple"
    }
    accuracy = {(wave, f"{name}_acc") for wave, name in OPEN_OWNERS}
    assert found == OPEN_OWNERS | accuracy


# The couple's joint business amount in each wave that has one beside the
# persons' shares: its variable, an entry, that entry's page, and whether an
# entry states that the shares make it up. In 1993 the entry is the one that
# states it. From 1994 it's the joint amount's own, and none does.
JOINT = """
1993 V21734 V21738 31 stated
1994 ER4114 ER4114 651 unstated
1995 ER6954 ER6954 594 unstated
1996 ER9205 ER9205 703 unstated
1997 ER12067 ER12067 580 unstated
1999 ER16450 ER16450 1049 unstated
2001 ER20417 ER20417 1011 unstated
2003 ER24107 ER24107 973 unstated
2005 ER27905 ER27905 904 unstated
2007 ER40895 ER40895 1534 unstated
2009 ER46803 ER46803 1606 unstated
2011 ER52211 ER52211 1795 unstated
2013 ER58012 ER58012 1805 unstated
"""


def test_the_table_says_where_an_entry_makes_the_shares_a_joint_amount():
    expected = {}
    for line in JOINT.strip().splitlines():
        wave, joint, variable, page, word = line.split()
        entry = registry.SharesEntry(word == "stated", variable, int(page))
        expected[int(wave), joint] = entry
    found = {
        key: field.shares_entry
        for key, field in FIELDS.items()
        if field.shares or field.shares_entry or key in expected
    }
    assert found == expected
    for (wave, variable), entry in found.items():
        field = FIELDS[wave, variable]
        assert (field.field, field.owner) == ("couple_business", "couple")
        assert field.shares == (
            "head_business_labor",
            "head_business_asset",
            "wife_business_labor",
            "wife_business_asset",
        )
        assert FIELDS[wave, entry.variable].page == entry.page
        assert (field.use == "couple less shares") == entry.stated
    assert {wave for wave, _ in found} == {w for w in WAVES if w >= 1993}


def test_one_joint_amount_stands_in_for_shares_with_only_a_code():
    """In 1994 and 1995 the joint amount has the added-sample code too."""
    sometimes = {key for key, f in FIELDS.items() if f.use in SOMETIMES}
    assert sometimes == {(1997, "ER12067")}
    assert FIELDS[1997, "ER12067"].accuracy == "couple_business_acc"
    for wave in WAVES:
        whole = registry.wave_fields(wave).fields
        coded = [
            name
            for name in ("couple_business", "head_business_labor")
            if name in whole and whole[name].codes.sample is not None
        ]
        expected = {1994: 2, 1995: 2, 1997: 1}
        assert len(coded) == expected.get(wave, 0)


@pytest.mark.parametrize("wave", WAVES)
def test_each_money_field_belongs_to_one_role(wave):
    source = registry.wave_fields(wave)
    named = [
        name
        for role in income.ROLES
        for name in income.money_fields(wave, role)
    ]
    assert len(set(named)) == len(named)
    assert set(named) == {
        field.field
        for field in source.fields.values()
        if field.use not in UNUSED | SOMETIMES
    }
    for field in source.fields.values():
        assert field.codes.listed or field.in_dollars or field.use in UNUSED
        if field.accuracy is not None:
            assert source.fields[field.accuracy].use == "accuracy"
        unsettled = (wave, field.field) in OPEN_OWNERS
        assert field.evidence == (
            "open" if unsettled else "read in the codebook"
        )
        assert 1 <= field.start <= field.end
        assert field.page >= 1


@pytest.mark.parametrize("wave", WAVES)
def test_each_formula_uses_its_own_roles_fields(wave):
    source = registry.wave_fields(wave)
    assert set(source.formulas) == {"reference person", "spouse"}
    for role, formula in source.formulas.items():
        assert formula.role == role
        for names, use in (
            ((formula.total,), "total"),
            (formula.parts, "part"),
            (formula.bracketed_parts, "bracketed part"),
        ):
            assert all(source.fields[name].use == use for name in names)
            assert all(source.fields[name].owner == role for name in names)
        rule = {
            (False, False): "mixed total",
            (True, True): "wages and a mixed rest",
            (True, False): "parts",
        }[bool(formula.parts), bool(formula.bracketed_parts)]
        assert formula.rule == rule


def _written_codes(text):
    """Return the written codes by wave and field name."""
    result = {}
    for line in text.strip().splitlines():
        head, names = line.split(": ")
        span, *pairs = head.split()
        codes = dict(pair.split("=") for pair in pairs)
        for wave in _span(span):
            for name in names.split():
                assert (wave, name) not in result
                result[wave, name] = {
                    key: [int(code) for code in value.split(",")]
                    for key, value in codes.items()
                }
    return result


def test_each_dollar_field_has_the_codes_of_its_entry():
    expected = _written_codes(CODES)
    found = {
        (wave, field.field): field.codes
        for (wave, _), field in FIELDS.items()
        if field.in_dollars and field.use not in ("job amount", "question")
    }
    assert found.keys() == expected.keys()
    for key, codes in found.items():
        written = expected[key]
        for name in ("top", "bottom", "sample"):
            (code,) = written.get(name, [None])
            assert getattr(codes, name) == code, (key, name)
        unprinted = written.get("unprinted", [])
        assert sorted(codes.unprinted) == sorted(unprinted), key
        whole = key in ((1993, "couple_farm"), (1993, "couple_business"))
        assert codes.missing == ((-999999,) if whole else ()), key
        losses = "bottom" in written or min(unprinted, default=0) < 0
        assert codes.negative == (losses or whole), key
        one = key[0] in (1976, 1977, 1978) and key[1] == "head_labor"
        assert codes.dollar_or_less == (1 if one else None), key
        assert codes.wild == codes.listed == (), key


def test_each_accuracy_field_has_the_codes_of_its_entry():
    expected = {
        key: registry.Codes(
            listed=tuple(codes["listed"]),
            sample=codes.get("sample", [None])[0],
            wild=tuple(codes.get("wild", ())),
        )
        for key, codes in _written_codes(ACCURACY).items()
    }
    found = {
        (wave, field.field): field.codes
        for (wave, _), field in FIELDS.items()
        if field.use == "accuracy"
    }
    assert found == expected


def test_each_bracket_has_eight_steps_and_a_missing_code():
    brackets = [f for f in FIELDS.values() if f.unit == "bracket code"]
    assert {wave for wave, v in FIELDS if FIELDS[wave, v] in brackets} == set(
        range(1969, 1976)
    )
    for field in brackets:
        assert field.width == 1
        assert field.codes == registry.Codes(
            listed=tuple(range(9)), missing=(9,)
        )


def test_the_largest_codes_never_read_as_exact_dollars():
    """All nines, or minus all nines, never means that amount exactly."""
    tried = 0
    for (wave, _), field in FIELDS.items():
        if not field.in_dollars:
            continue
        tokens = ["9" * field.width]
        if field.codes.negative:
            tokens.append("-" + "9" * (field.width - 1))
        if field.unit == "dollars and cents":
            tokens += [f"{token[:-3]}.99" for token in tokens]
        for token in tokens:
            tried += 1
            try:
                decoded = income.decode(wave, field.field, token)
            except registry.LaborIncomeError:
                continue
            assert decoded.bound != income.EXACT
    assert tried > len(WAVES)


def test_only_the_1997_total_and_the_job_amounts_have_cents():
    cents = {
        (wave, field.field)
        for (wave, _), field in FIELDS.items()
        if field.unit == "dollars and cents"
    }
    jobs = {
        (wave, f"{who}_job_{number}_amount")
        for wave in WAVES
        if wave >= 2003
        for who in ("head", "wife")
        for number in range(1, 5)
    }
    assert cents == jobs | {(1997, "head_labor")}


def test_codebook_pages_rise_with_the_columns():
    for wave in WAVES:
        fields = registry.wave_fields(wave).fields.values()
        pages = [f.page for f in sorted(fields, key=lambda f: f.start)]
        assert pages == sorted(pages)


def test_each_point_is_where_its_entry_puts_it():
    expected = set()
    for line in POINTS.strip().splitlines():
        point, name, *spans = line.split()
        for wave in (wave for span in spans for wave in _span(span)):
            expected.add((point, name, wave))
    found = {
        (point, field.field, wave)
        for (wave, _), field in FIELDS.items()
        if field.use != "job amount"
        for point in field.points
    }
    for wave in WAVES:
        formulas = registry.wave_fields(wave).formulas
        assert formulas["spouse"].points == ()
        for point in formulas["reference person"].points:
            found.add((point, "formula", wave))
    assert found == expected


def test_the_parts_that_a_total_may_leave_out():
    expected = {
        1972: ("head_wages",),
        1973: ("head_wages",),
        1974: ("head_wages",),
        1997: ("head_misc_labor",),
    }
    for wave in WAVES:
        source = registry.wave_fields(wave)
        assert source.formulas["spouse"].open_parts == ()
        formula = source.formulas["reference person"]
        assert formula.open_parts == expected.get(wave, ())
        assert set(formula.open_parts) <= set(formula.parts)
        for name in formula.open_parts:
            # The refused dollars are a lower bound only without losses.
            assert not source.fields[name].codes.negative
        if formula.open_parts:
            assert any(
                registry.points()[point].status == "open"
                for point in formula.points
            )


def test_every_named_point_has_text():
    named = {
        point
        for wave in WAVES
        for entry in (
            *registry.wave_fields(wave).fields.values(),
            *registry.wave_fields(wave).formulas.values(),
        )
        for point in entry.points
    }
    assert named == set(registry.points())
    for name, point in registry.points().items():
        assert point.status == ("open" if name in OPEN else "read")
        assert point.text.endswith(".")
    assert registry.points()["kind_not_settled"].text == (
        "No entry settles whether this pay is a wage. It counts apart from "
        "other pay."
    )
    for wave in WAVES:
        for formula in registry.wave_fields(wave).formulas.values():
            unsettled = bool(OPEN & set(formula.points))
            assert (formula.evidence == "open") == unsettled


def test_job_fields_are_amounts_units_or_counts_of_open_scope():
    points = {
        "dollars": ("job_scope_unstated",),
        "dollars and cents": ("job_scope_unstated",),
        "time unit code": ("job_year_unit_unstated",),
        "count": (),
    }
    jobs = [field for field in FIELDS.values() if field.use == "job amount"]
    assert {field.unit for field in jobs} == set(points)
    for field in jobs:
        assert field.points == points[field.unit]


def test_the_items_registry_agrees():
    compared = 0
    for wave in psid_income_items_registry.REGISTRY:
        for item in psid_income_items_registry.wave_registry(wave).items:
            field = FIELDS.get((wave, item.variable))
            if field is None:
                continue
            compared += 1
            assert (_folded(field.label), field.start, field.end) == (
                _folded(item.label),
                item.start,
                item.end,
            )
            assert field.page == item.page
    assert compared


def test_the_wealth_registry_agrees():
    compared = 0
    for wave, entry in psid_income_wealth_registry.REGISTRY.items():
        for item in entry["income"].values():
            field = FIELDS.get((wave, item["variable"]))
            if field is None:
                continue
            compared += 1
            assert (_folded(field.label), field.start, field.end) == (
                _folded(item["label"]),
                item["start"],
                item["end"],
            )
            assert field.page == item["codebook_page"]
        if wave in WAVES:
            source = registry.wave_fields(wave)
            assert source.setup_sha256 == entry["setup"]["sha256"]
            assert source.codebook_sha256 == entry["codebook"]["sha256"]
            identity = entry["income_identities"]["head_labor"]
            table = entry["income"]
            formula = source.formulas["reference person"]
            assert {table[name]["variable"] for name in identity} == {
                source.fields[name].variable for name in formula.parts
            }
    assert compared


def test_the_family_income_registry_agrees():
    compared = 0
    for wave in family_income.INCOME_WAVES:
        for variable, label in family_income.income_variables(wave).values():
            if (wave, variable) in FIELDS:
                compared += 1
                assert _folded(FIELDS[wave, variable].label) == _folded(label)
    assert compared


def test_the_earnings_panel_reads_the_same_early_totals():
    for wave, entry in family._PRE94.items():
        if wave not in WAVES:
            continue
        for key, name in (("head", "head_labor"), ("wife", "wife_labor")):
            variable, label = entry[key]
            field = registry.wave_fields(wave).fields[name]
            assert field.variable == variable
            assert _folded(field.label) == _folded(label)
