"""Work through invented records by hand. No survey record is read."""

import random
import re
from dataclasses import replace
from decimal import Context, Decimal, localcontext
from itertools import product

import pytest

from populace_dynamics.data import psid_yearly_labor_income as income
from populace_dynamics.data import (
    psid_yearly_labor_income_registry as registry,
)

HEAD, SPOUSE, COUPLE = income.ROLES

# One line per wave: the reference person's total and its dollar parts, the
# spouse's total, then the dollars beside each total and the couple's own.
# "-" stands for none.
FIELDS = """
1969 V514 - V516 - - -
1970 V1196 V1191 V1198 - - -
1971 V1897 V1892 V1899 - - -
1972 V2498 V2493 V2500 - - -
1973 V3051 V3046 V3053 - - -
1974 V3463 V3458 V3465 - - -
1975 V3863 V3858 V3865 - - -
1976 V5031 V4371,V4372,V4373,V4375,V4376,V4377 V4379 V4381,V4383 - V4382
1977 V5627 V5281,V5282,V5283,V5285,V5286,V5287 V5289 V5291,V5293 - V5292
1978 V6174 V5780,V5781,V5782,V5784,V5785,V5786 V5788 V5790,V5792 - V5791
1979 V6767 V6389,V6390,V6391,V6393,V6394,V6395,V6396 V6398 - - \
V6400,V6401,V6402,V6403
1980 V7413 V6979,V6980,V6981,V6983,V6984,V6985,V6986 V6988 - - \
V6990,V6991,V6992,V6993
1981 V8066 V7571,V7572,V7573,V7575,V7576,V7577,V7578 V7580 - - \
V7582,V7583,V7584,V7585
1982 V8690 V8263,V8264,V8265,V8267,V8268,V8269,V8270 V8273 - - \
V8275,V8276,V8277,V8278
1983 V9376 V8871,V8872,V8873,V8875,V8876,V8877,V8878 V8881 - - \
V8883,V8884,V8885,V8886
1984 V11023 V10254,V10255,V10256,V10258,V10259,V10260,V10261 V10263 - - \
V10265,V10266,V10267,V10268
1985 V12372 V11395,V11396,V11397,V11399,V11400,V11401,V11402 V11404 - - \
V11406,V11407,V11408,V11409
1986 V13624 V12794,V12795,V12796,V12798,V12799,V12800,V12801 V12803 - - \
V12805,V12806,V12807,V12808
1987 V14671 V13896,V13897,V13898,V13900,V13901,V13902,V13903 V13905 - - \
V13907,V13908,V13909,V13910
1988 V16145 V14911,V14912,V14913,V14915,V14916,V14917,V14918 V14920 - - \
V14922,V14923,V14924,V14925
1989 V17534 V16411,V16412,V16413,V16415,V16416,V16417,V16418 V16420 - - \
V16422,V16423,V16424,V16425
1990 V18878 V17827,V17828,V17829,V17831,V17832,V17833,V17834 V17836 - - \
V17838,V17839,V17840,V17841
1991 V20178 V19127,V19128,V19129,V19131,V19132,V19133,V19134 V19136 - - \
V19138,V19139,V19140,V19141
1992 V21484 V20427,V20428,V20429,V20431,V20432,V20433,V20434 V20436 - - \
V20438,V20439,V20440,V20441
1993 V23323 V21733,V21738,V21739,V21741,V21743,V21745,V21747,V21749,\
V21765,V21783,V21800,V21801 V23324 V21809,V21810,V21811,V21812 \
V21813,V21814 V21734
1994 ER4140 ER4122,ER4124,ER4126,ER4128,ER4130,ER4132,ER4134,ER4136,ER4138 \
ER4144 ER4119,ER4120 ER4141,ER4142 ER4117
1995 ER6980 ER6962,ER6964,ER6966,ER6968,ER6970,ER6972,ER6974,ER6976,ER6978 \
ER6984 ER6959,ER6960 ER6981,ER6982 ER6957
1996 ER9231 ER9213,ER9215,ER9217,ER9219,ER9221,ER9223,ER9225,ER9227,ER9229 \
ER9235 ER9210,ER9211 ER9232,ER9233 ER9208
1997 ER12080 ER12196,ER12198,ER12200,ER12202,ER12204,ER12206,ER12208,\
ER12210,ER12212 ER12082 ER12193,ER12194 ER12214,ER12215 ER12065
1999 ER16463 ER16493,ER16495,ER16497,ER16499,ER16501,ER16503,ER16505,\
ER16507,ER16509 ER16465 ER16490,ER16491 ER16511,ER16512 ER16448
2001 ER20443 ER20425,ER20427,ER20429,ER20431,ER20433,ER20435,ER20437,\
ER20439,ER20441 ER20447 ER20422,ER20423 ER20444,ER20445 ER20420
2003 ER24116 ER24117,ER24119,ER24121,ER24123,ER24125,ER24127,ER24129,\
ER24131,ER24133 ER24135 ER24109,ER24110 ER24111,ER24112 ER24105
2005 ER27931 ER27913,ER27915,ER27917,ER27919,ER27921,ER27923,ER27925,\
ER27927,ER27929 ER27943 ER27910,ER27911 ER27940,ER27941 ER27908
2007 ER40921 ER40903,ER40905,ER40907,ER40909,ER40911,ER40913,ER40915,\
ER40917,ER40919 ER40933 ER40900,ER40901 ER40930,ER40931 ER40898
2009 ER46829 ER46811,ER46813,ER46815,ER46817,ER46819,ER46821,ER46823,\
ER46825,ER46827 ER46841 ER46808,ER46809 ER46838,ER46839 ER46806
2011 ER52237 ER52219,ER52221,ER52223,ER52225,ER52227,ER52229,ER52231,\
ER52233,ER52235 ER52249 ER52216,ER52217 ER52246,ER52247 ER52214
2013 ER58038 ER58020,ER58022,ER58024,ER58026,ER58028,ER58030,ER58032,\
ER58034,ER58036 ER58050 ER58017,ER58018 ER58047,ER58048 ER58015
"""


def _row(line):
    wave, *cells = line.split()
    lists = [() if cell == "-" else tuple(cell.split(",")) for cell in cells]
    return int(wave), lists


ROWS = dict(_row(line) for line in FIELDS.strip().splitlines())

# What each of those variables holds, in the same order. A line applies
# from its wave until the next line of the same group.
CONTENTS = """
parts 1969 -
parts 1970 head_wages
parts 1976 head_farm_labor head_business_labor head_wages \
head_bonus_overtime_commissions head_professional_practice \
head_gardening_and_roomers_labor
parts 1979 head_farm_labor head_business_labor head_wages \
head_bonus_overtime_commissions head_professional_practice \
head_market_gardening_labor head_roomers_labor
parts 1993 head_farm_labor head_business_labor head_wages head_bonus \
head_overtime head_tips head_commissions head_misc_labor \
head_professional_practice head_market_gardening_labor \
head_roomers_labor head_extra_job
parts 1994 head_wages head_bonus head_overtime head_tips head_commissions \
head_professional_practice head_market_gardening head_misc_labor \
head_extra_job
parts 2003 head_wages head_bonus head_overtime head_tips head_commissions \
head_professional_practice head_market_gardening head_extra_job \
head_misc_labor
beside 1969 -
beside 1976 head_farm_asset head_gardening_and_roomers_asset
beside 1979 -
beside 1993 head_farm_asset head_business_asset \
head_market_gardening_asset head_roomers_asset
beside 1994 head_business_labor head_business_asset
spouse_beside 1969 -
spouse_beside 1993 wife_farm_asset wife_business_asset
spouse_beside 1994 wife_business_labor wife_business_asset
couple 1969 -
couple 1976 couple_business_asset
couple 1979 couple_farm_asset couple_business_asset \
couple_market_gardening_asset couple_roomers_asset
couple 1993 couple_business
couple 1994 couple_farm
brackets 1969 family_business_income_bracket head_wages_bracket \
head_professional_practice_bracket head_farm_gardening_roomers_bracket
brackets 1970 head_farm_labor_bracket head_business_labor_bracket \
head_bonus_overtime_commissions_bracket \
head_professional_practice_bracket \
head_gardening_and_roomers_labor_bracket head_farm_asset_bracket \
head_business_asset_bracket head_gardening_and_roomers_asset_bracket
brackets 1976 -
"""

BRACKETS = {
    1969: ("V698", "V699", "V701", "V702"),
    1970: ("V1189", "V1190", "V1193", "V1194", "V1195")
    + ("V1200", "V1201", "V1202"),
    1971: ("V1890", "V1891", "V1894", "V1895", "V1896")
    + ("V1901", "V1902", "V1903"),
    1972: ("V2491", "V2492", "V2495", "V2496", "V2497")
    + ("V2502", "V2503", "V2504"),
    1973: ("V3044", "V3045", "V3048", "V3049", "V3050")
    + ("V3055", "V3056", "V3057"),
    1974: ("V3456", "V3457", "V3460", "V3461", "V3462")
    + ("V3467", "V3468", "V3469"),
    1975: ("V3856", "V3857", "V3860", "V3861", "V3862")
    + ("V3867", "V3868", "V3869"),
}

# The kind of pay behind each name, without its person.
KINDS = {
    "labor": "total labor income",
    "labor_except_farm_business": "labor income without farm and business",
    "wages": "wages and salaries",
    "bonus_overtime_commissions": "bonuses, overtime and commissions",
    "bonus": "bonuses",
    "overtime": "overtime",
    "tips": "tips",
    "commissions": "commissions",
    "professional_practice": "professional practice or trade",
    "misc_labor": "other pay from a job",
    "extra_job": "extra jobs",
    "farm": "farm income, labor and asset parts together",
    "farm_labor": "labor part of farm income",
    "farm_asset": "asset part of farm income",
    "business_income": "business income, not split",
    "business": "unincorporated business income, labor and asset parts together",
    "business_labor": "labor part of unincorporated business income",
    "business_asset": "asset part of unincorporated business income",
    "market_gardening": "market gardening, labor and asset parts together",
    "market_gardening_labor": "labor part of market gardening",
    "market_gardening_asset": "asset part of market gardening",
    "roomers_labor": "labor part of roomers and boarders",
    "roomers_asset": "asset part of roomers and boarders",
    "gardening_and_roomers_labor": "labor part of gardening and roomers",
    "gardening_and_roomers_asset": "asset part of gardening and roomers",
    "farm_gardening_roomers": "farming, gardening and roomers, not split",
}


def _contents(group, wave):
    """Return the names on the group's last line up to the wave."""
    found = None
    for line in CONTENTS.strip().splitlines():
        name, first, *names = line.split()
        if name == group and int(first) <= wave:
            found = () if names == ["-"] else tuple(names)
    return found


# Invented dollars for the parts, in the order of FIELDS, and their total.
# Each sum was done by hand.
SIX = ("1000", "200", "30000", "40", "5", "600"), "31845"
SEVEN = ("1000", "200", "30000", "40", "5", "600", "6500"), "38345"
TWELVE = (
    ("1000", "200", "30000", "40", "5", "600")
    + ("6500", "61234", "9", "100", "20", "3"),
    "99711",
)
NINE = ("30000", "200", "1000", "40", "5", "600", "50", "7", "800"), "32702"
NINE_WITH_A_LOSS = (
    ("30000", "200", "1000", "40", "5", "600", "-50", "7", "800"),
    "32602",
)


def _worked(wave):
    """Return the invented parts, total and refused remainder."""
    if wave == 1969:
        return (), "12345", None
    if wave <= 1975:
        return ("10000",), "12345", "2345"
    if wave <= 1978:
        return *SIX, None
    if wave <= 1992:
        return *SEVEN, None
    if wave == 1993:
        return *TWELVE, None
    if wave == 1997:
        return NINE_WITH_A_LOSS[0], "32700.25", "98.25"
    if wave == 2003:
        return *NINE, None
    return *NINE_WITH_A_LOSS, None


def _names(wave):
    fields = registry.wave_fields(wave).fields.values()
    return {field.variable: field.field for field in fields}


def _record(wave):
    """Return a family whose every used field has an invented token."""
    source = registry.wave_fields(wave)
    head, parts, spouse, beside, spouse_beside, couple = ROWS[wave]
    dollars, total, _ = _worked(wave)
    tokens = {head[0]: total, spouse[0]: "15000"}
    tokens |= dict(zip(parts, dollars, strict=True))
    tokens |= dict(zip(beside, ("2000", "-400", "60", "8"), strict=False))
    if wave == 1993:
        tokens |= {"V23324": "15320", "V21807": "15000"}
        tokens |= {"V21803": "300", "V21806": "20"}
    tokens |= dict(zip(spouse_beside, ("700", "-90"), strict=False))
    tokens |= dict(zip(couple, ("111", "-22", "33", "4"), strict=False))
    if wave == 1993:
        # What the four business shares above add up to.
        tokens["V21734"] = "-270"
    names = _names(wave)
    record = {names[variable]: token for variable, token in tokens.items()}
    for field in source.fields.values():
        if field.unit == "bracket code" and field.use != "accuracy":
            record[field.field] = "2"
    return record


def _dollars(entries):
    return {
        tuple((term.variable, term.sign) for term in entry.terms): (
            entry.dollars
        )
        for entry in entries
    }


def _own(variables, tokens):
    return {
        ((variable, 1),): Decimal(token)
        for variable, token in zip(variables, tokens, strict=False)
    }


def test_the_worked_records_cover_every_registered_wave():
    assert tuple(ROWS) == registry.registered_waves()


@pytest.mark.parametrize("wave", ROWS)
def test_each_variable_holds_what_the_list_says(wave):
    head, parts, spouse, beside, spouse_beside, couple = ROWS[wave]
    expected = {head[0]: "head_labor", spouse[0]: "wife_labor"}
    for group, variables in (
        ("parts", parts),
        ("beside", beside),
        ("spouse_beside", spouse_beside),
        ("couple", couple),
        ("brackets", BRACKETS.get(wave, ())),
    ):
        names = _contents(group, wave)
        expected |= dict(zip(variables, names, strict=True))
    if wave == 1993:
        expected |= {
            "V21803": "wife_farm_labor",
            "V21806": "wife_business_labor",
            "V21807": "wife_labor_except_farm_business",
        }
    fields = registry.wave_fields(wave).fields
    needed = [
        fields[name]
        for role in income.ROLES
        for name in income.money_fields(wave, role)
    ]
    assert {field.variable: field.field for field in needed} == expected
    for field in needed:
        stem = field.field.removesuffix("_bracket").split("_", 1)[1]
        assert field.kind == KINDS[stem]


@pytest.mark.parametrize("wave", ROWS)
def test_each_accuracy_code_follows_its_amount(wave):
    """From 1976 to 1992, one code after the last part covers all but wages."""
    head, parts, spouse, *_ = ROWS[wave]
    with_code = {*parts, *spouse}
    if wave <= 1975 or wave in (1997, 1999):
        with_code |= {*head}
    if wave == 1993:
        with_code = {*parts, "V21807", "V21734"}
        with_code -= {"V21733", "V21738", "V21783", "V21800"}
    if wave >= 1994:
        with_code |= {*ROWS[wave][5]}

    def number(variable):
        return int(variable.lstrip("ERV"))

    fields = registry.wave_fields(wave).fields
    for role in income.ROLES:
        for name in income.money_fields(wave, role):
            field = fields[name]
            if field.unit == "bracket code":
                assert field.accuracy is None
                continue
            found = field.accuracy and number(fields[field.accuracy].variable)
            expected = None
            if field.variable in with_code:
                expected = number(field.variable) + 1
                shared = 1976 <= wave <= 1992 and field.variable in parts
                if shared and name != "head_wages":
                    expected = number(parts[-1]) + 1
            assert found == expected


@pytest.mark.parametrize("wave", ROWS)
def test_every_result_has_its_income_year_and_flag(wave):
    results = income.family_years(wave, [("a", _record(wave))])["a"]
    for result in results:
        entries = (*result.amounts, *result.refusals)
        assert {entry.income_year for entry in entries} <= {wave - 1}
        assert result.income_year == wave - 1
        for amount in result.amounts:
            assert amount.flags == ("assumed earned in the year reported",)
            (term,) = amount.terms
            assert KINDS[term.field.split("_", 1)[1]] == amount.kind
    assert any(result.refusals for result in results) or wave == 1993


@pytest.mark.parametrize("wave", ROWS)
def test_reference_person_by_hand(wave):
    (total,), parts, _, beside, _, couple = ROWS[wave]
    dollars, held, remainder = _worked(wave)
    result = income.person_year(wave, HEAD, _record(wave))
    assert result.income_year == wave - 1

    expected = _own(parts, dollars) | _own(beside, ("2000", "-400", "60", "8"))
    assert _dollars(result.amounts) == expected
    assert len(result.amounts) == len(parts) + len(beside)

    refused = _dollars(r for r in result.refusals if r.dollars is not None)
    if not parts:
        assert refused == {((total, 1),): Decimal(held)}
    elif remainder is None:
        assert refused == {}
        assert result.check.outcome == income.EQUAL
    else:
        terms = ((total, 1), *((part, -1) for part in parts))
        assert refused == {terms: Decimal(remainder)}
    names = _names(wave)
    assert result.left_to_couple == tuple(
        name
        for name in income.money_fields(wave, COUPLE)
        if name in {names[variable] for variable in couple}
        or name == "family_business_income_bracket"
    )


@pytest.mark.parametrize("wave", ROWS)
def test_spouse_by_hand(wave):
    _, _, (total,), _, beside, _ = ROWS[wave]
    result = income.person_year(wave, SPOUSE, _record(wave))
    if wave == 1993:
        assert _dollars(result.amounts) == {
            (("V21807", 1),): 15000,
            (("V21803", 1),): 300,
            (("V21806", 1),): 20,
            (("V21813", 1),): 700,
            (("V21814", 1),): -90,
        }
        assert result.refusals == ()
        return
    assert _dollars(result.amounts) == _own(beside, ("700", "-90"))
    assert _dollars(result.refusals) == {((total, 1),): Decimal(15000)}
    assert [r.reason for r in result.refusals] == [income.MIXED_TOTAL]


@pytest.mark.parametrize("wave", [1997, 2003])
def test_a_farm_amount_without_a_settled_owner_says_so(wave):
    """These entries name the reference person alone, unlike the others."""
    result = income.person_year(wave, COUPLE, _record(wave))
    (farm,) = result.refusals
    assert farm.reason == "owner not settled"
    assert farm.owner == "reference person or couple"
    assert (farm.terms[0].field, farm.dollars) == ("couple_farm", 111)
    point = "farm_names_one_person" + "_with_split" * (wave == 1997)
    assert (farm.terms[0].variable, point) in farm.cautions
    head = income.person_year(wave, HEAD, _record(wave))
    assert head.left_to_couple == ("couple_farm",)


@pytest.mark.parametrize("wave", ROWS)
def test_couple_by_hand(wave):
    couple = ROWS[wave][5]
    result = income.person_year(wave, COUPLE, _record(wave))
    assert result.amounts == ()
    assert (result.left_to_couple, result.formula) == ((), None)
    if wave == 1993:
        assert result.refusals == ()
        assert result.joint.outcome == income.EQUAL
        return
    dollars = [r for r in result.refusals if r.dollars is not None]
    assert _dollars(dollars) == _own(couple, ("111", "-22", "33", "4"))
    unsettled = wave in (1997, 2003)
    reason = income.OWNER_NOT_SETTLED if unsettled else income.COUPLES_AMOUNT
    assert {r.reason for r in dollars} <= {reason}
    rest = [r.terms[0].variable for r in result.refusals if r not in dollars]
    assert rest == (["V698"] if wave == 1969 else [])


def test_brackets_are_refused_or_lie_inside_the_remainder():
    record = _record(1972)
    result = income.person_year(1972, HEAD, record)
    remainder, *assets = result.refusals
    assert remainder.reason == income.MIXED_TOTAL
    assert remainder.inside == (
        "head_farm_labor_bracket",
        "head_business_labor_bracket",
        "head_bonus_overtime_commissions_bracket",
        "head_professional_practice_bracket",
        "head_gardening_and_roomers_labor_bracket",
    )
    assert [(r.reason, r.dollars) for r in assets] == [
        (income.BRACKET, None)
    ] * 3
    record["head_farm_asset_bracket"] = "9"
    changed = income.person_year(1972, HEAD, record)
    assert changed.refusals[1].reason == income.MISSING_ANSWER
    assert result.account.without_dollars == (
        "head_farm_asset_bracket",
        "head_business_asset_bracket",
        "head_gardening_and_roomers_asset_bracket",
    )


@pytest.mark.parametrize(
    ("wave", "point"),
    [
        (1972, "sixth_field_inferred"),
        (1973, "sixth_field_inferred"),
        (1974, "list_leaves_out_wages"),
        (1982, "no_printed_list"),
        (1997, "list_names_no_fields"),
    ],
)
def test_an_unsettled_list_is_named_on_each_part_and_the_rest(wave, point):
    record = _record(wave)
    if wave == 1982:
        record["head_labor"] = "38346"
    result = income.person_year(wave, HEAD, record)
    assert registry.points()[point].status == "open"
    parts = {name for name in result.formula.parts}
    for amount in result.amounts:
        named = point in [caution for _, caution in amount.cautions]
        assert named == (amount.terms[0].field in parts)
    remainder = result.refusals[0]
    assert (remainder.terms[0].variable, point) in remainder.cautions


@pytest.mark.parametrize(
    ("wave", "role", "variable", "point"),
    [
        (1976, HEAD, "V4381", "names_one_person"),
        (1976, HEAD, "V4383", "names_one_person"),
        (1977, HEAD, "V5291", "names_one_person"),
        (1977, HEAD, "V5293", "names_one_person"),
        (1978, HEAD, "V5790", "names_one_person"),
        (1978, HEAD, "V5792", "names_one_person"),
        (1993, HEAD, "V21812", "moved_to_rent"),
        (1994, HEAD, "ER4119", "owner_shares_unstated"),
        (1980, SPOUSE, "V6988", "spouse_farm_and_business_unstated"),
        (1980, COUPLE, "V6993", "loss_without_a_code"),
        (1969, COUPLE, "V698", "first_bracket_can_hold_a_loss"),
        (1972, HEAD, "V2502", "first_bracket_can_hold_a_loss"),
    ],
)
def test_a_fields_own_point_stays_with_its_result(wave, role, variable, point):
    result = income.person_year(wave, role, _record(wave))
    (entry,) = (
        entry
        for entry in (*result.amounts, *result.refusals)
        if entry.terms[0].variable == variable
    )
    assert (variable, point) in entry.cautions


def _changed(wave, **tokens):
    return income.person_year(wave, HEAD, _record(wave) | tokens)


@pytest.mark.parametrize(
    ("wave", "tokens", "dollars", "bound"),
    [
        # Every list around these counts wages, so the rest is exact.
        (1971, {}, 2345, income.EXACT),
        (1975, {}, 2345, income.EXACT),
        # These lists might leave wages out. Then 10,000 more is refused.
        (1972, {}, 2345, income.AT_LEAST),
        (1973, {}, 2345, income.AT_LEAST),
        (1974, {}, 2345, income.AT_LEAST),
        (1974, {"head_wages": "0"}, 12345, income.EXACT),
        (1974, {"head_labor": "99999"}, 89999, income.AT_LEAST),
        # Wages of 99,999 or more lower the rest, and the list may raise it.
        (
            1974,
            {"head_wages": "99999", "head_labor": "99999"},
            0,
            income.UNBOUNDED,
        ),
        # Parts that exceed the total: the total too might hold no wages.
        (1974, {"head_labor": "9999"}, 9999, income.AT_LEAST),
        (1975, {"head_labor": "9999"}, 9999, income.EXACT),
        # The 1997 total might leave out the 7 dollars of other job pay.
        (1997, {}, Decimal("98.25"), income.AT_LEAST),
        (1997, {"head_labor": "32602.00"}, 0, income.AT_LEAST),
        (1997, {"head_misc_labor": "0"}, Decimal("105.25"), income.EXACT),
        (1997, {"head_labor": "1.00"}, 1, income.AT_LEAST),
        (1997, {"head_wages": "9999999"}, Decimal("32700.25"), "at least"),
    ],
)
def test_pay_that_a_total_may_leave_out_makes_the_rest_a_lower_bound(
    wave, tokens, dollars, bound
):
    result = _changed(wave, **tokens)
    refusal = result.refusals[0]
    assert (refusal.dollars, refusal.bound) == (dollars, bound)
    if result.check.outcome == income.REMAINDER_REFUSED:
        assert result.check.bound == bound


def test_a_total_that_equals_its_parts_needs_a_sure_list():
    result = _changed(1997, head_misc_labor="0", head_labor="32595.00")
    assert result.check.outcome == income.EQUAL
    assert result.refusals == ()
    result = _changed(1997, head_labor="32602.00")
    assert result.check.outcome == income.REMAINDER_REFUSED
    assert result.refusals[0].reason == income.UNEXPLAINED_REMAINDER
    # The parts net to zero here, which isn't a loss.
    parts = registry.wave_fields(1997).formulas[HEAD].parts
    zero = dict.fromkeys(parts, "0")
    zero |= {"head_market_gardening": "-7", "head_misc_labor": "7"}
    result = _changed(1997, **zero, head_labor=".00")
    assert result.refusals[0].reason == income.UNEXPLAINED_REMAINDER
    assert (result.refusals[0].dollars, result.refusals[0].bound) == (
        0,
        income.AT_LEAST,
    )


def _rounded(parts, gap):
    """Return a 1997 result whose total is its parts plus ``gap`` dollars."""
    names = registry.wave_fields(1997).formulas[HEAD].parts
    total = sum(map(Decimal, parts)) + Decimal(gap)
    tokens = dict(zip(names, parts, strict=True))
    return _changed(1997, **tokens, head_labor=f"{total:.2f}")


def _cautioned(result):
    """Name the amounts whose cautions say that rounding could explain it."""
    return {
        amount.terms[0].field
        for amount in result.amounts
        if (amount.terms[0].variable, income.WHOLE_DOLLAR_ROUNDING)
        in amount.cautions
    }


ONE_PART = ("30000", *["0"] * 8)
TWO_PARTS_ONE_A_LOSS = ("0", "100", "0", "0", "0", "0", "-50", "0", "0")


@pytest.mark.parametrize("sign", [1, -1])
@pytest.mark.parametrize("step", ["-0.01", "0", "0.01"])
@pytest.mark.parametrize(
    ("parts", "limit"),
    [(ONE_PART, 1), (TWO_PARTS_ONE_A_LOSS, 2), (NINE[0], 9)],
)
def test_a_1997_gap_below_a_dollar_a_part_could_be_rounding(
    parts, limit, step, sign
):
    """Only parts that aren't zero count, whether a gain or a loss."""
    gap = sign * (limit + Decimal(step))
    result = _rounded(parts, gap)
    inside = set(result.formula.parts)
    passed = {a.terms[0].field for a in result.amounts} & inside
    (refusal,) = result.refusals
    assert result.check.difference == gap
    assert result.account.held == sum(map(Decimal, parts)) + gap + 1600
    if abs(gap) < limit:
        assert passed == _cautioned(result) == inside
        assert result.check.outcome == income.REMAINDER_REFUSED
        assert refusal.reason == income.WHOLE_DOLLAR_ROUNDING
        assert refusal.dollars == gap
        # The total might leave out other job pay, the eighth part.
        open_part = parts[7] != "0"
        assert refusal.bound == (
            income.AT_LEAST if open_part else income.EXACT
        )
        assert ("ER12080", "rounding_unstated") in refusal.cautions
        return
    assert _cautioned(result) == set()
    if sign == 1:
        assert passed == inside
        assert refusal.reason == income.UNEXPLAINED_REMAINDER
        assert refusal.dollars == gap
    else:
        assert passed == set()
        assert refusal.reason == income.PARTS_EXCEED_TOTAL
        assert refusal.dollars == sum(map(Decimal, parts)) + gap


def test_a_1997_gap_can_have_another_cause():
    """The total may hold a dollar of lodging and not the other job pay.

    No part shows lodging, so the reason names no cause.
    """
    parts = ("99", *["0"] * 6, "2", "0")
    result = _rounded(parts, -1)
    assert sum(a.dollars for a in result.amounts) == 101 + 1600
    (refusal,) = result.refusals
    assert (refusal.dollars, refusal.bound) == (-1, income.AT_LEAST)
    said = "difference consistent with whole-dollar rounding"
    assert refusal.reason == income.WHOLE_DOLLAR_ROUNDING == said


def test_no_1997_gap_is_not_rounding():
    result = _rounded(ONE_PART, 0)
    assert result.check.outcome == income.EQUAL
    assert (result.refusals, _cautioned(result)) == ((), set())
    # The total might leave out other job pay.
    result = _rounded(NINE[0], 0)
    (refusal,) = result.refusals
    assert refusal.reason == income.UNEXPLAINED_REMAINDER
    assert (refusal.dollars, refusal.bound) == (0, income.AT_LEAST)
    assert _cautioned(result) == set()


def test_a_1997_net_loss_below_the_limit_could_be_rounding():
    """The total has no code below zero, and here it shows zero."""
    parts = ("2", "0", "0", "0", "0", "0", "-3", "0", "0")
    result = _rounded(parts, 1)
    assert result.refusals[0].reason == income.WHOLE_DOLLAR_ROUNDING
    result = _rounded(("1", *parts[1:]), 2)
    assert result.refusals[0].reason == income.NET_LOSS


@pytest.mark.parametrize(
    ("parts", "gap", "reason", "dollars", "bound"),
    [
        # The total is top coded, a dollar below its parts.
        (
            ("999990", "10", *["0"] * 7),
            -1,
            income.CODED_REMAINDER,
            -1,
            income.AT_LEAST,
        ),
        # Gardening lost 999,999 or more.
        (
            ("1000099", *["0"] * 5, "-999999", "0", "0"),
            "-0.50",
            income.CODED_REMAINDER,
            Decimal("-0.50"),
            income.AT_LEAST,
        ),
        # Tips hold the added-sample code, which isn't money.
        (
            ("0", "0", "0", "999999", "0", "0", "-50", "0", "0"),
            "-0.50",
            income.ADDED_SAMPLE,
            Decimal("999948.50"),
            income.EXACT,
        ),
    ],
)
def test_a_code_comes_before_1997_rounding(parts, gap, reason, dollars, bound):
    result = _rounded(parts, gap)
    refusal = result.refusals[0]
    assert (refusal.reason, refusal.dollars) == (reason, dollars)
    assert refusal.bound == bound
    assert _cautioned(result) == set()


def test_a_small_1997_gap_is_reported_with_the_refused_pay():
    record = _record(1997) | {"head_labor": "32601.75"}
    families = income.family_years(1997, [("a", record)])["a"]
    (found,) = (
        item
        for item in income.unresolved_pay(families)
        if item.reason == income.WHOLE_DOLLAR_ROUNDING
    )
    assert (found.gains, found.losses) == (0, Decimal("-0.25"))
    assert found.bound == income.AT_LEAST


def test_wages_pass_even_if_the_brackets_exceed_the_total():
    """No bracket is compared with the total, as the module says."""
    record = _record(1970) | {"head_labor": "10000"}
    record["head_farm_labor_bracket"] = "8"
    result = income.person_year(1970, HEAD, record)
    (wages,) = result.amounts
    assert (wages.dollars, wages.bound) == (10000, income.EXACT)
    assert result.refusals[0].dollars == 0


def test_parts_above_a_top_coded_total_pass():
    # The parts add up to 100,000, and the total is 99,999 or more.
    result = _changed(1980, head_wages="91655", head_labor="99999")
    assert len(result.amounts) == 7
    (remainder,) = result.refusals
    assert remainder.reason == income.CODED_REMAINDER
    assert (remainder.dollars, remainder.bound) == (-1, income.AT_LEAST)


def test_a_total_above_its_parts_leaves_a_refused_remainder():
    result = _changed(1980, head_labor="38346")
    assert len(result.amounts) == 7
    (remainder,) = result.refusals
    assert remainder.reason == income.UNEXPLAINED_REMAINDER
    assert (remainder.dollars, remainder.bound) == (1, income.EXACT)
    assert result.account == income.Account(
        Decimal(38346), Decimal(31845), Decimal(6500), Decimal(1), ()
    )


@pytest.mark.parametrize(
    ("wave", "total"), [(1974, "9999"), (1980, "38344"), (1997, "32593.00")]
)
def test_parts_above_their_total_all_fail(wave, total):
    result = _changed(wave, head_labor=total)
    parts = set(result.formula.parts)
    assert not parts & {a.terms[0].field for a in result.amounts}
    refusal = result.refusals[0]
    assert refusal.reason == income.PARTS_EXCEED_TOTAL
    assert refusal.dollars == Decimal(total)
    assert parts <= set(refusal.inside)
    assert result.check.difference < 0


def test_a_top_code_makes_the_amount_and_the_remainder_inexact():
    # Wages of at least 99,999 inside a total of at least 99,999.
    result = _changed(1980, head_wages="99999", head_labor="99999")
    wages = next(a for a in result.amounts if a.terms[0].field == "head_wages")
    assert (wages.dollars, wages.bound) == (99999, income.AT_LEAST)
    assert ("V6981", income.TOP_CODE) in wages.cautions
    (remainder,) = result.refusals
    assert remainder.reason == income.CODED_REMAINDER
    assert (remainder.dollars, remainder.bound) == (-8345, income.UNBOUNDED)
    assert ("V6981", income.TOP_CODE) in remainder.cautions

    # Only the total is top coded: the rest is that much or more.
    result = _changed(1980, head_labor="99999")
    (remainder,) = result.refusals
    assert (remainder.dollars, remainder.bound) == (61654, income.AT_LEAST)

    # Only wages are top coded, below an exact total: a contradiction.
    result = _changed(1980, head_wages="99999", head_labor="50000")
    assert result.amounts == ()
    assert result.refusals[0].reason == income.PARTS_EXCEED_TOTAL


def test_a_bottom_code_in_a_part_leaves_the_comparison_open():
    # Gardening lost 999,999 or more, so the parts might not exceed zero.
    result = _changed(1999, head_market_gardening="-999999", head_labor="0")
    garden = next(a for a in result.amounts if a.dollars < -400)
    assert garden.bound == income.AT_MOST
    assert result.refusals[0].bound == income.AT_LEAST
    assert result.refusals[0].dollars == 999999 - 32652


@pytest.mark.parametrize("wave", [1976, 1977, 1978])
def test_a_total_of_one_dollar_or_less_is_never_exact(wave):
    zeros = dict.fromkeys(registry.wave_fields(wave).formulas[HEAD].parts, "0")
    result = _changed(wave, **zeros, head_labor="1")
    remainder = result.refusals[0]
    assert (remainder.dollars, remainder.bound) == (1, income.AT_MOST)
    # A part of one dollar equals it, but the total might be less.
    result = _changed(wave, **(zeros | {"head_wages": "1"}), head_labor="1")
    assert "head_wages" in {a.terms[0].field for a in result.amounts}
    remainder = result.refusals[0]
    assert remainder.reason == income.CODED_REMAINDER
    assert (remainder.dollars, remainder.bound) == (0, income.AT_MOST)
    # Parts of two dollars can't lie inside it.
    result = _changed(wave, **(zeros | {"head_wages": "2"}), head_labor="1")
    assert result.refusals[0].reason == income.PARTS_EXCEED_TOTAL


def test_a_net_loss_that_the_total_shows_as_zero():
    parts = registry.wave_fields(1994).formulas[HEAD].parts
    tokens = dict.fromkeys(parts, "0") | {"head_market_gardening": "-500"}
    result = _changed(1994, **tokens, head_labor="0")
    assert result.refusals[0].reason == income.NET_LOSS
    assert result.refusals[0].dollars == 500
    assert result.account.passed == -500 + 2000 - 400


@pytest.mark.parametrize("wave", [1994, 1995, 1997])
def test_an_added_sample_family_passes_nothing(wave):
    source = registry.wave_fields(wave)
    record = _record(wave)
    for name in record:
        sample = source.fields[name].codes.sample
        if sample is not None:
            record[name] = str(sample)
    if wave == 1997:
        record["couple_business"] = "6734"
    results = income.family_years(wave, [("a", record)])["a"]
    assert [result.amounts for result in results] == [(), (), ()]
    head = results[0]
    assert head.refusals[0].reason == income.ADDED_SAMPLE
    assert set(head.refusals[0].inside) == set(head.formula.parts)
    if wave == 1997:
        # The total covers these families, so its dollars are refused.
        assert head.refusals[0].dollars == Decimal("32700.25")
        assert head.refusals[0].bound == income.AT_LEAST
        assert results[1].refusals[0].reason == income.MIXED_TOTAL
        assert [r.reason for r in results[2].refusals] == [
            income.OWNER_NOT_SETTLED,
            income.COUPLES_AMOUNT,
        ]
    else:
        assert head.refusals[0].dollars is None
        assert head.account.held == 0
        assert "head_labor" in head.account.without_dollars


BUSINESS = (
    "head_business_labor",
    "head_business_asset",
    "wife_business_labor",
    "wife_business_asset",
)


def _added_sample_business(joint, **tokens):
    """Return a 1997 family with nothing but a joint business amount."""
    record = dict.fromkeys(_record(1997), "0") | {"head_labor": ".00"}
    fields = registry.wave_fields(1997).fields
    coded = {name: str(fields[name].codes.sample) for name in BUSINESS}
    return record | coded | {"couple_business": joint} | tokens


@pytest.mark.parametrize(
    ("joint", "bound"),
    [
        ("6734", income.EXACT),
        ("-83", income.EXACT),
        ("-99999", income.AT_MOST),
    ],
)
def test_an_added_samples_joint_business_is_refused_once(joint, bound):
    """Its four shares hold only a code, so the joint amount stands in."""
    record = _added_sample_business(joint)
    results = income.family_years(1997, [("a", record)])["a"]
    assert not any(a.dollars for result in results for a in result.amounts)
    farm, business = results[2].refusals
    assert (farm.terms[0].field, farm.dollars) == ("couple_farm", 0)
    assert _dollars([business]) == {(("ER12067", 1),): Decimal(joint)}
    assert (business.reason, business.bound) == (income.COUPLES_AMOUNT, bound)
    assert results[2].account == income.Account(
        Decimal(joint), Decimal(0), Decimal(0), Decimal(joint), ()
    )
    for person in results[:2]:
        assert person.left_to_couple == ("couple_farm", "couple_business")
    (found,) = (
        item
        for item in income.unresolved_pay(results)
        if item.reason == income.COUPLES_AMOUNT
    )
    assert found.gains + found.losses == int(joint)


def test_a_joint_business_amount_never_repeats_its_shares():
    # No entry says that the shares make it up. They don't here, and the
    # result says only that the two weren't compared.
    record = _record(1997)
    plain = income.family_years(1997, [("a", record)])
    more = record | {"couple_business": "6734"}
    assert income.family_years(1997, [("a", more)]) == plain
    assert plain["a"][2].joint.outcome == income.NOT_COMPARED
    # A share with dollars passes, and only the rest is refused.
    record = _added_sample_business("100", wife_business_asset="20")
    _, spouse, couple = income.family_years(1997, [("a", record)])["a"]
    assert _dollars(spouse.amounts) == {(("ER12215", 1),): 20}
    assert _dollars(couple.refusals[1:]) == {
        (("ER12067", 1), ("ER12215", -1)): 80
    }
    assert couple.account.held == couple.account.refused == 80
    # A family without a spouse may show zero for hers.
    zeros = {"wife_business_labor": "0", "wife_business_asset": "0"}
    record = _added_sample_business("100", **zeros)
    couple = income.person_year(1997, COUPLE, record)
    assert _dollars(couple.refusals[1:]) == {(("ER12067", 1),): 100}


@pytest.mark.parametrize("absent", ["couple_business", *BUSINESS])
def test_an_absent_business_field_never_hides_the_joint_amount(absent):
    record = _added_sample_business("6734")
    del record[absent]
    with pytest.raises(income.LaborIncomeError, match=absent):
        income.person_year(1997, COUPLE, record)


@pytest.mark.parametrize("wave", ROWS)
def test_a_persons_result_depends_only_on_that_persons_fields(wave):
    """Any other listed field may be absent, or hold what isn't a number."""
    record, fields = _record(wave), registry.wave_fields(wave).fields
    for role in (HEAD, SPOUSE):
        assert income.person_year(wave, role, record).joint is None
        own = {name: record[name] for name in income.money_fields(wave, role)}
        flags = {fields[name].accuracy for name in own}
        others = {name: "1,0" for name in fields if name not in flags}
        alone = income.person_year(wave, role, own)
        assert income.person_year(wave, role, others | own) == alone


@pytest.mark.parametrize(
    ("role", "coded"), [(HEAD, BUSINESS[:2]), (SPOUSE, BUSINESS[2:])]
)
def test_only_a_persons_own_code_leaves_the_joint_amount_to_the_couple(
    role, coded
):
    zeros = dict.fromkeys(BUSINESS, "0")
    for name in BUSINESS:
        code = registry.wave_fields(1997).fields[name].codes.sample
        record = _record(1997) | zeros | {name: str(code)}
        person = income.person_year(1997, role, record)
        found = "couple_business" in person.left_to_couple
        assert found == (name in coded)


def test_an_undocumented_code_for_the_joint_amount_raises():
    record = _added_sample_business("6734", couple_business_acc="1")
    income.person_year(1997, COUPLE, record)
    with pytest.raises(income.LaborIncomeError, match="couple_business_acc"):
        income.person_year(1997, COUPLE, record | {"couple_business_acc": "7"})


def test_an_added_sample_code_beside_the_total_leaves_the_total_alone():
    zeros = dict.fromkeys(_record(1994), "0")
    tokens = {"head_labor": "311", "head_wages": "311"}
    tokens["head_business_labor"] = "999999"
    result = income.person_year(1994, HEAD, zeros | tokens)
    assert sum(amount.dollars for amount in result.amounts) == 311
    (refusal,) = result.refusals
    assert refusal.reason == income.ADDED_SAMPLE
    assert (refusal.terms[0].variable, refusal.dollars) == ("ER4119", None)


def _unused(wave):
    """Write a token for each listed field that no result should use."""
    source = registry.wave_fields(wave)
    used = {
        name
        for role in income.ROLES
        for name in income.money_fields(wave, role)
    }
    tokens = {}
    for field in source.fields.values():
        if field.field not in used and field.use != "accuracy":
            cents = field.unit == "dollars and cents"
            tokens[field.field] = "600.00" if cents else "6"
    return tokens


@pytest.mark.parametrize("wave", ROWS)
def test_an_unused_field_never_changes_a_result(wave):
    """Job amounts, their units and counts, questions and repeated wholes."""
    record, unused = _record(wave), _unused(wave)
    assert bool(unused) == (wave >= 1993)
    jobs = {f"head_job_{number}_amount" for number in range(1, 5)}
    assert jobs <= set(unused) or wave < 2003
    plain = income.family_years(wave, [("a", record)])
    assert income.family_years(wave, [("a", record | unused)]) == plain
    for role in income.ROLES:
        for name, token in unused.items():
            one = income.person_year(wave, role, record | {name: token})
            assert one == income.person_year(wave, role, record)


@pytest.mark.parametrize("wave", ROWS)
def test_an_amount_that_passes_has_its_own_accuracy_code(wave):
    """One code at a time isn't zero, and then all of them at once."""
    record, fields = _record(wave), registry.wave_fields(wave).fields
    highest = {
        field.field: str(max(field.codes.listed))
        for field in fields.values()
        if field.use == "accuracy"
    }
    for raised, role in product((*highest, None), income.ROLES):
        flags = highest
        if raised is not None:
            flags = dict.fromkeys(highest, "0") | {raised: highest[raised]}
        for amount in income.person_year(wave, role, record | flags).amounts:
            (term,) = amount.terms
            flag = fields[term.field].accuracy
            expected = ()
            if flag is not None:
                expected = ((term.variable, int(flags[flag])),)
            assert amount.accuracy == expected


def test_an_accuracy_code_by_hand():
    zeros = dict.fromkeys(_record(1970), "0")
    tokens = {"head_labor": "470", "head_wages": "470", "head_wages_acc": "1"}
    (wages,) = income.person_year(1970, HEAD, zeros | tokens).amounts
    assert (wages.dollars, wages.accuracy) == (470, (("V1191", 1),))


@pytest.mark.parametrize(
    ("wave", "field", "token", "state", "dollars", "bound"),
    [
        (1970, "head_wages", "00100", "reported", "100", "exact"),
        (1970, "head_wages", "  100", "reported", "100", "exact"),
        (1970, "head_wages", "99998", "reported", "99998", "exact"),
        (1970, "head_wages", "99999", "top code", "99999", "at least"),
        (1978, "head_farm_asset", "-9999", "bottom code", "-9999", "at most"),
        (1978, "head_labor", "1", "one dollar or less", "1", "at most"),
        (1980, "head_labor", "1", "reported", "1", "exact"),
        (1994, "head_wages", "9999999", "added sample", None, None),
        (1994, "head_wages", "9999998", "reported", "9999998", "exact"),
        (1997, "head_labor", "   100.25", "reported", "100.25", "exact"),
        (1997, "head_labor", "      .50", "reported", "0.50", "exact"),
        (1997, "head_labor", "999999.00", "top code", "999999", "at least"),
        (1993, "couple_farm", "-999999", "missing answer", None, None),
        (2003, "head_job_1_amount", "9999998.00", "missing answer")
        + (None, None),
        (2003, "question_head_extra_job_amount", "250", "reported", "250")
        + ("exact",),
        (1980, "couple_roomers_asset", "-250", "reported", "-250", "exact"),
        (1976, "couple_business_asset", "-9000", "reported", "-9000")
        + ("exact",),
        (2007, "question_head_wages", "-999999", "wild code", None, None),
        (1970, "head_farm_labor_bracket", "8", "code", None, None),
        (1970, "head_farm_labor_bracket", "9", "missing answer", None, None),
        (1994, "head_wages_acc", "9", "added sample", None, None),
        (1997, "head_labor_acc", "1", "code", None, None),
        (1997, "head_labor_acc", "3", "wild code", None, None),
        (2001, "head_extra_job_acc", "5", "wild code", None, None),
        (2003, "head_job_1_amount_unit", "6", "code", None, None),
    ],
)
def test_decode(wave, field, token, state, dollars, bound):
    result = income.decode(wave, field, token)
    assert (result.state, result.bound) == (state, bound)
    assert result.dollars == (None if dollars is None else Decimal(dollars))
    assert type(result.dollars) is (type(None) if dollars is None else Decimal)
    assert (result.code is None) == (dollars is not None)


@pytest.mark.parametrize(
    ("wave", "field", "token"),
    [
        (1970, "head_wages", ""),
        (1970, "head_wages", "     "),
        (1970, "head_wages", "1 2"),
        (1970, "head_wages", "+12"),
        (1970, "head_wages", "1.00"),
        (1970, "head_wages", "1e3"),
        (1970, "head_wages", "١٢"),
        (1970, "head_wages", "\t12"),
        (1970, "head_wages", "-12"),
        (1970, "head_wages", "-0"),
        (1970, "head_wages", "000012"),
        (1970, "head_wages", "   100"),
        (1970, "head_wages", "12    "),
        (1970, "head_wages", 12),
        (1970, "head_wages", b"12"),
        (1970, "head_wages", None),
        (1970, "head_labor_acc", "7"),
        (1996, "head_wages", "9999999"),
        (1996, "couple_business", "9999999"),
        (1997, "couple_business", "999999"),
        (2013, "couple_business", "9999998"),
        (2013, "couple_business", "-999999"),
        (1980, "couple_roomers_asset", "-999"),
        (1997, "head_labor", "10025"),
        (1997, "head_labor", "0"),
        (1997, "head_labor", "999999"),
        (2003, "head_job_1_amount", "9999998"),
        (2001, "couple_farm", "-100000"),
        (1999, "wife_labor", "9999998"),
        (2003, "head_market_gardening", "-1"),
        (2011, "head_wages", "9999998"),
        (2011, "head_market_gardening", "-999998"),
        (1997, "head_labor", "999999.01"),
        (1997, "head_labor", "100.2"),
        (1997, "head_labor", "."),
        (2003, "question_wife_worked_for_pay", "1"),
    ],
)
def test_decode_refuses_undocumented_tokens(wave, field, token):
    with pytest.raises(income.LaborIncomeError) as caught:
        income.decode(wave, field, token)
    said = str(caught.value).removeprefix(f"PSID {wave}, {field}")
    assert not re.search(r"\d", said)


@pytest.mark.parametrize(
    ("wave", "field"),
    [
        (2003, "question_wife_worked_for_pay"),
        (2003, "question_head_extra_jobs_already_counted"),
        (2003, "head_jobs_beyond_four"),
    ],
)
def test_a_field_without_listed_codes_says_so(wave, field):
    with pytest.raises(income.LaborIncomeError, match="lists no codes"):
        income.decode(wave, field, "1")


def test_what_the_table_does_not_list_raises():
    record = _record(1980)
    for wave in (1968, 1998, 2015, "1980", 1980.0, True):
        with pytest.raises(income.LaborIncomeError):
            income.person_year(wave, HEAD, record)
    for role in ("wife", "Spouse", None, ["spouse"]):
        with pytest.raises(income.LaborIncomeError):
            income.person_year(1980, role, record)
    for extra in ({"V7413": "1"}, {"head_tips": "1"}, {7: "1"}):
        with pytest.raises(income.LaborIncomeError):
            income.person_year(1980, HEAD, record | extra)
    with pytest.raises(income.LaborIncomeError):
        income.decode(1980, "head_tips", "1")
    del record["head_wages"]
    with pytest.raises(income.LaborIncomeError, match="head_wages"):
        income.person_year(1980, HEAD, record)
    # The spouse's own result doesn't need the reference person's wages.
    income.person_year(1980, SPOUSE, record)


def test_an_undocumented_accuracy_code_raises():
    record = _record(1980) | {"head_wages_acc": "7"}
    with pytest.raises(income.LaborIncomeError):
        income.person_year(1980, HEAD, record)


@pytest.mark.parametrize("wave", [1968, 1998, 2015, "1980", None])
def test_an_empty_batch_still_needs_a_registered_wave(wave):
    with pytest.raises(income.LaborIncomeError, match="registered"):
        income.family_years(wave, [])
    assert income.family_years(1980, []) == {}


def test_family_years_refuses_a_repeated_record():
    record = _record(1994)
    families = income.family_years(1994, [("a", record), ("b", record)])
    assert list(families) == ["a", "b"]
    assert [r.role for r in families["a"]] == list(income.ROLES)
    with pytest.raises(income.LaborIncomeError, match="repeated"):
        income.family_years(1994, [("a", record), ("a", record)])


@pytest.mark.parametrize("name", [None, True, 1.0, b"a", ("a",)])
def test_a_familys_name_is_text_or_an_integer(name):
    record = _record(1994)
    with pytest.raises(income.LaborIncomeError, match="needs a text"):
        income.family_years(1994, [(1, record), (name, record)])
    if name is not None:
        with pytest.raises(income.LaborIncomeError, match="name"):
            income.person_year(1994, HEAD, record, record=name)


def test_unresolved_pay_by_hand():
    families = income.family_years(1994, [("a", _record(1994))])["a"]
    found = income.unresolved_pay(families, [Decimal(900), Decimal("-0.50")])
    assert found == (
        income.Unresolved(
            income.MIXED_TOTAL,
            Decimal(15000),
            Decimal(0),
            income.EXACT,
            count=1,
            without_dollars=0,
            kind_not_settled=0,
        ),
        income.Unresolved(
            income.COUPLES_AMOUNT,
            Decimal(111),
            Decimal(0),
            income.EXACT,
            count=1,
            without_dollars=0,
            kind_not_settled=0,
        ),
        income.Unresolved(
            income.OTHER_MEMBER,
            Decimal(900),
            Decimal("-0.50"),
            income.EXACT,
            count=2,
            without_dollars=0,
            kind_not_settled=0,
        ),
    )
    assert income.unresolved_pay([]) == ()


def test_unresolved_pay_keeps_bounds_and_counts_what_has_no_dollars():
    record = _record(1970) | {"head_labor": "99999", "wife_labor": "99999"}
    families = income.family_years(1970, [(1, record)])[1]
    mixed, brackets = income.unresolved_pay(families)
    assert mixed.reason == income.MIXED_TOTAL
    assert (mixed.gains, mixed.bound) == (99999 - 10000 + 99999, "at least")
    assert (brackets.reason, brackets.without_dollars) == (income.BRACKET, 3)
    assert (mixed.count, brackets.count) == (2, 3)
    assert brackets.gains == brackets.losses == 0


def test_unresolved_pay_needs_each_result_once_with_the_couples():
    head, spouse, couple = income.family_years(1994, [("a", _record(1994))])[
        "a"
    ]
    with pytest.raises(income.LaborIncomeError, match="repeated"):
        income.unresolved_pay([head, head, couple])
    with pytest.raises(income.LaborIncomeError, match="couple"):
        income.unresolved_pay([head, spouse])
    with pytest.raises(income.LaborIncomeError, match="couple"):
        income.unresolved_pay([head, replace(couple, record="b")])
    for pay in (900, 1.5, Decimal("NaN"), "900"):
        with pytest.raises(income.LaborIncomeError):
            income.unresolved_pay([], [pay])


def test_merging_needs_distinct_amounts():
    result = income.person_year(1980, HEAD, _record(1980))
    wages = result.amounts[2]
    for amounts in ([], [wages, wages], [result.refusals]):
        with pytest.raises(income.LaborIncomeError):
            income.merge_amounts(amounts)
    merged = income.merge_amounts(result.amounts)
    assert merged.dollars == 38345 - 6500
    assert merged.kind is None
    assert (merged.owner, merged.income_year) == (HEAD, 1979)


# The variables whose pay passes with the mark, from the codebook entries:
# roomers' income and other job pay in dollars for one person.
MARKED = {
    1976: ("V4377", "V4383"),
    1977: ("V5287", "V5293"),
    1978: ("V5786", "V5792"),
    1979: ("V6396",),
    1980: ("V6986",),
    1981: ("V7578",),
    1982: ("V8270",),
    1983: ("V8878",),
    1984: ("V10261",),
    1985: ("V11402",),
    1986: ("V12801",),
    1987: ("V13903",),
    1988: ("V14918",),
    1989: ("V16418",),
    1990: ("V17834",),
    1991: ("V19134",),
    1992: ("V20434",),
    1993: ("V21749", "V21800", "V21812"),
    1994: ("ER4136",),
    1995: ("ER6976",),
    1996: ("ER9227",),
    1997: ("ER12210",),
    1999: ("ER16507",),
    2001: ("ER20439",),
    2003: ("ER24133",),
    2005: ("ER27929",),
    2007: ("ER40919",),
    2009: ("ER46827",),
    2011: ("ER52235",),
    2013: ("ER58036",),
}
MARK = "kind_not_settled"
# The other variables with such pay: brackets, a couple's amounts and a whole
# amount that repeats its parts. None of them passes.
MARKED_BUT_REFUSED = {
    1969: ("V702",),
    1970: ("V1195", "V1202"),
    1971: ("V1896", "V1903"),
    1972: ("V2497", "V2504"),
    1973: ("V3050", "V3057"),
    1974: ("V3462", "V3469"),
    1975: ("V3862", "V3869"),
    1979: ("V6403",),
    1980: ("V6993",),
    1981: ("V7585",),
    1982: ("V8278",),
    1983: ("V8886",),
    1984: ("V10268",),
    1985: ("V11409",),
    1986: ("V12808",),
    1987: ("V13910",),
    1988: ("V14925",),
    1989: ("V16425",),
    1990: ("V17841",),
    1991: ("V19141",),
    1992: ("V20441",),
    1993: ("V21798",),
}


def _marks(entry):
    """Name the variables that an entry marks, each as often as it does."""
    return [name for name, text in entry.cautions if text == MARK]


@pytest.mark.parametrize("wave", ROWS)
def test_a_marked_fields_pay_passes_only_with_its_mark(wave):
    """In a row, a field read alone, a sum, the account and what's left out."""
    record, marked = _record(wave), MARKED.get(wave, ())
    results = income.family_years(wave, [("a", record)])["a"]
    for result in results[1:]:
        assert not any(amount.kind_not_settled for amount in result.amounts)
        assert result.account.kind_not_settled == 0
    head, settled, unsettled = results[0], [], []
    for amount in head.amounts:
        (term,) = amount.terms
        found = term.variable in marked
        assert amount.kind_not_settled == found
        assert ((term.variable, MARK) in amount.cautions) == found
        alone = income.decode(wave, term.field, record[term.field])
        assert (alone.dollars, MARK in alone.points) == (amount.dollars, found)
        (unsettled if found else settled).append(amount.dollars)
    assert len(unsettled) == len(marked)
    assert head.account.passed == sum(settled)
    assert head.account.kind_not_settled == sum(unsettled)
    account = head.account
    assert account.held == (
        account.passed + account.kind_not_settled + account.refused
    )
    if not head.amounts:
        return
    plain = income.merge_amounts(head.amounts)
    assert plain.dollars == sum(settled)
    assert not plain.kind_not_settled
    assert MARK not in {text for _, text in plain.cautions}
    asked = income.merge_amounts(head.amounts, include=MARK)
    assert asked.dollars == sum(settled) + sum(unsettled)
    assert asked.kind_not_settled == bool(marked)
    assert asked.left_out is None
    if not marked:
        assert plain == asked
        return
    rest = plain.left_out
    assert (rest.dollars, rest.kind_not_settled) == (sum(unsettled), True)
    assert tuple(term.variable for term in rest.terms) == tuple(
        term.variable
        for amount in head.amounts
        for term in amount.terms
        if term.variable in marked
    )


@pytest.mark.parametrize("wave", ROWS)
def test_a_field_read_alone_has_the_mark_whatever_its_token(wave):
    """Codes too: a top code gives dollars, and the rest give none."""
    marked = {*MARKED.get(wave, ()), *MARKED_BUT_REFUSED.get(wave, ())}
    for field in registry.wave_fields(wave).fields.values():
        codes = field.codes
        if not (field.in_dollars or codes.listed):
            continue
        read = {0, 1, codes.top, codes.bottom, codes.sample, *codes.missing}
        if not field.in_dollars:
            read = {*codes.listed, *codes.missing}
        for value in read - {None}:
            cents = ".00" * (field.unit == "dollars and cents")
            found = income.decode(wave, field.field, f"{value}{cents}")
            assert (MARK in found.points) == (field.variable in marked)


@pytest.mark.parametrize(
    ("wave", "variable"),
    [
        (wave, name)
        for wave in ROWS
        for name in MARKED_BUT_REFUSED.get(wave, ())
    ],
)
def test_a_refused_field_with_such_pay_has_the_mark(wave, variable):
    """A row of its own, or the refused total that such a bracket lies in."""
    names = _names(wave)
    record = _record(wave)
    for other in MARKED_BUT_REFUSED[wave]:
        record[names[other]] = "0"
    # Without other pay of this kind, no refused row has the mark.
    for some, count in (("0", 0), ("2", 1)):
        record[names[variable]] = some
        results = income.family_years(wave, [("a", record)])["a"]
        rows = [row for result in results for row in result.refusals]
        found = [row for row in rows if _marks(row)]
        if wave == 1993:
            # It repeats its parts, so no row holds it.
            assert found == []
            continue
        assert [_marks(row) for row in found] == [[variable]] * count
        for row in found:
            held = {names[term.variable]: term.sign for term in row.terms}
            held |= dict.fromkeys(row.inside, 1)
            assert held[names[variable]] == 1
        unresolved = income.unresolved_pay(results)
        assert sum(item.kind_not_settled for item in unresolved) == count


def test_a_sum_says_how_far_off_the_pay_it_leaves_out_may_be():
    record = _record(1980) | {"head_roomers_labor": "9999"}
    record["head_labor"] = "99999"
    amounts = income.person_year(1980, HEAD, record).amounts
    merged = income.merge_amounts(amounts)
    assert (merged.dollars, merged.bound) == (31845, income.EXACT)
    rest = merged.left_out
    assert (rest.dollars, rest.bound) == (9999, income.AT_LEAST)
    assert ("V6986", income.TOP_CODE) in rest.cautions


def test_a_sum_of_sums_still_leaves_the_same_pay_out():
    first, second = (
        income.person_year(wave, HEAD, _record(wave)).amounts
        for wave in (1980, 1981)
    )
    parts = [income.merge_amounts(amounts) for amounts in (first, second)]
    merged = income.merge_amounts(parts)
    assert (merged.dollars, merged.left_out.dollars) == (2 * 31845, 2 * 6500)
    asked = income.merge_amounts(parts, include=MARK)
    assert (asked.dollars, asked.left_out) == (2 * 38345, None)
    assert asked.kind_not_settled
    # A variable that was left out can't come back a second time.
    with pytest.raises(income.LaborIncomeError, match="twice"):
        income.merge_amounts([parts[0], first[-1]])


def test_a_caller_has_to_ask_for_unsettled_pay_by_name():
    amounts = income.person_year(1980, HEAD, _record(1980)).amounts
    roomers = amounts[-1]
    assert roomers.kind_not_settled
    with pytest.raises(income.LaborIncomeError, match=MARK):
        income.merge_amounts([roomers])
    assert income.merge_amounts([roomers], include=MARK) == roomers
    for name in ("all", True, (MARK,), ""):
        with pytest.raises(income.LaborIncomeError, match="include"):
            income.merge_amounts(amounts, include=name)
    # A sum with both kinds can't be taken apart again.
    asked = income.merge_amounts(amounts, include=MARK)
    other = income.person_year(1981, HEAD, _record(1981)).amounts[0]
    with pytest.raises(income.LaborIncomeError, match=MARK):
        income.merge_amounts([asked, other])
    # Not even one with a single amount of each. It would hide the wage.
    pair = income.merge_amounts([amounts[0], roomers], include=MARK)
    with pytest.raises(income.LaborIncomeError, match=MARK):
        income.merge_amounts([pair, other])


def test_a_refused_total_names_the_unsettled_pay_in_it():
    result = _changed(1980, head_labor="38344")
    (refusal,) = result.refusals
    assert refusal.reason == income.PARTS_EXCEED_TOTAL
    assert ("V6986", MARK) in refusal.cautions
    record = _record(1980) | {"head_labor": "38344"}
    families = income.family_years(1980, [("a", record)])["a"]
    found = {item.reason: item for item in income.unresolved_pay(families)}
    assert found[income.PARTS_EXCEED_TOTAL].kind_not_settled == 1
    assert found[income.MIXED_TOTAL].kind_not_settled == 0
    # Without such pay in it, the total has no mark.
    result = _changed(1980, head_labor="31844", head_roomers_labor="0")
    assert MARK not in {text for _, text in result.refusals[0].cautions}


@pytest.mark.parametrize("roomers", ["0", "40"])
def test_a_refused_difference_has_no_mark_of_the_pay_taken_off_it(roomers):
    """That pay passed with its own mark, and the difference holds none."""
    wages = {"head_wages": "50", "head_roomers_labor": roomers}
    record = dict.fromkeys(_record(1985), "0") | wages
    record |= {"head_labor": str(90 + int(roomers))}
    families = income.family_years(1985, [("a", record)])["a"]
    (refusal,) = families[0].refusals
    assert (refusal.reason, refusal.dollars) == ("unexplained remainder", 40)
    assert "V11402" in {term.variable for term in refusal.terms}
    assert not _marks(refusal)
    assert all(
        item.kind_not_settled == 0 for item in income.unresolved_pay(families)
    )


def test_a_refused_total_names_every_part_with_unsettled_pay():
    record = _record(1993)
    changed = record | {"head_labor": "1"}
    (refusal,) = income.person_year(1993, HEAD, changed).refusals
    assert refusal.reason == income.PARTS_EXCEED_TOTAL
    # The asset part lies beside the total and passed.
    assert _marks(refusal) == ["V21749", "V21800"]
    # A part with only an added-sample code might hold such pay.
    changed = _record(1994) | {"head_misc_labor": "999999"}
    (refusal,) = income.person_year(1994, HEAD, changed).refusals
    assert refusal.reason == income.ADDED_SAMPLE
    assert _marks(refusal) == ["ER4136"]


def test_refusals_with_unsettled_pay_are_counted_one_by_one():
    record = _record(1980) | {"head_labor": "38344"}
    families = income.family_years(1980, [(name, record) for name in "abc"])
    results = [result for three in families.values() for result in three]
    found = {item.reason: item for item in income.unresolved_pay(results)}
    assert found[income.PARTS_EXCEED_TOTAL].kind_not_settled == 3


def test_the_other_fields_with_such_pay_pass_nothing():
    """All 28: brackets, a couple's amounts and a whole beside its parts."""
    assert sum(map(len, MARKED_BUT_REFUSED.values())) == 28
    for wave, variables in MARKED_BUT_REFUSED.items():
        names = _names(wave)
        tokens = {names[variable]: "2" for variable in variables}
        record = _record(wave) | tokens
        results = income.family_years(wave, [("a", record)])["a"]
        passed = {a.terms[0].field for r in results for a in r.amounts}
        assert not passed & set(tokens)
        rows = [row for result in results for row in result.refusals]
        inside = {name for row in rows for name in row.inside} & set(tokens)
        alone = {row.terms[0].field for row in rows} & set(tokens)
        # From 1970 to 1975 the total holds one of the brackets.
        held = {"head_gardening_and_roomers_labor_bracket"}
        assert inside == (held if 1970 <= wave <= 1975 else set())
        assert alone == (set() if wave == 1993 else set(tokens) - inside)


@pytest.mark.parametrize(
    ("total", "wages", "reason"),
    [
        ("150.00", "100", income.UNEXPLAINED_REMAINDER),
        ("50.00", "9999999", income.ADDED_SAMPLE),
    ],
)
def test_no_mark_does_not_mean_no_such_pay(total, wages, reason):
    """The 1997 total counts lodging, and these 50 dollars could be that."""
    record = dict.fromkeys(_record(1997), "0")
    record |= {"head_labor": total, "head_wages": wages}
    (refusal,) = income.person_year(1997, HEAD, record).refusals
    assert (refusal.reason, refusal.dollars) == (reason, 50)
    assert _marks(refusal) == []
    assert MARK not in income.decode(1997, "head_labor", total).points


def test_a_refused_total_has_no_points_of_the_parts_inside_it():
    """A refused difference has them, and so does a part that passes."""
    point = ("V20431", "accuracy_code_cited_for_wages")
    record = dict.fromkeys(_record(1992), "0")
    record |= {"head_bonus_overtime_commissions": "12", "head_labor": "10"}
    (total,) = income.person_year(1992, HEAD, record).refusals
    assert (total.reason, total.dollars) == (income.PARTS_EXCEED_TOTAL, 10)
    assert "head_bonus_overtime_commissions" in total.inside
    assert total.cautions == ()
    result = income.person_year(1992, HEAD, record | {"head_labor": "13"})
    (difference,) = result.refusals
    assert (difference.dollars, difference.inside) == (1, ())
    assert point in difference.cautions
    holders = [a.terms for a in result.amounts if point in a.cautions]
    assert [term.variable for (term,) in holders] == ["V20431"]


JOINT = ("V21734", "V21738", "V21810", "V21806", "V21814")


def _joint_family(joint, *shares, **tokens):
    """Return a 1993 family's results, with these business amounts."""
    names = ("head_business_labor", "head_business_asset")
    names += ("wife_business_labor", "wife_business_asset")
    record = dict.fromkeys(_record(1993), "0") | tokens
    record |= dict(zip(names, shares, strict=True))
    record |= {"couple_business": joint}
    head = sum(int(record[name]) for name in PARTS_1993)
    wife = int(record["wife_farm_labor"]) + int(record["wife_business_labor"])
    record |= {"head_labor": str(head), "wife_labor": str(wife)}
    return income.family_years(1993, [("a", record)])["a"]


PARTS_1993 = registry.wave_fields(1993).formulas[HEAD].parts


def test_a_joint_amount_that_its_shares_make_up_isnt_refused():
    results = _joint_family("8000", "2000", "2000", "2000", "2000")
    couple = results[2]
    assert couple.refusals == couple.amounts == ()
    assert couple.account.held == 0
    check = couple.joint
    assert (check.joint, check.shares) == ("couple_business", BUSINESS)
    assert (check.outcome, check.difference) == (income.EQUAL, 0)
    assert sum(r.account.passed for r in results) == 8000


@pytest.mark.parametrize(
    ("joint", "shares", "difference"),
    [
        ("5000", ("0", "0", "0", "0"), "5000"),
        ("5000", ("1000", "1000", "1000", "1000"), "1000"),
        ("5000", ("2000", "2000", "2000", "2000"), "-3000"),
        ("-700", ("0", "-300", "0", "0"), "-400"),
        ("0", ("0", "0", "0", "-60"), "60"),
        ("1", ("0", "0", "0", "0"), "1"),
    ],
)
def test_a_joint_amount_unlike_its_shares_is_refused_by_name(
    joint, shares, difference
):
    """The difference stays the couple's. Neither person gets any of it."""
    results = _joint_family(joint, *shares)
    same = _joint_family(str(sum(map(int, shares))), *shares)
    assert results[:2] == same[:2]
    couple = results[2]
    (refusal,) = couple.refusals
    assert refusal.reason == "joint amount differs from its shares"
    assert refusal.owner == COUPLE
    assert (refusal.dollars, refusal.bound) == (Decimal(difference), "exact")
    assert [(t.variable, t.sign) for t in refusal.terms] == [
        (variable, 1 if variable == "V21734" else -1) for variable in JOINT
    ]
    assert couple.joint.outcome == income.DIFFERENCE_REFUSED
    assert couple.joint.difference == Decimal(difference)
    assert couple.account == income.Account(
        Decimal(difference), Decimal(0), Decimal(0), Decimal(difference), ()
    )
    (found,) = income.unresolved_pay(results)
    assert (found.reason, found.count) == (income.SHARES_DIFFER, 1)
    assert found.gains + found.losses == Decimal(difference)


def test_a_joint_amount_never_makes_a_share_pass_or_fail():
    """Here a person's own total refuses the labor share, not the couple's."""
    record = dict.fromkeys(_record(1993), "0") | {"head_labor": "20"}
    record |= {"head_business_labor": "30", "head_business_asset": "30"}
    for joint, dollars in (("50", [-10]), ("60", [])):
        family = record | {"couple_business": joint}
        head, _, couple = income.family_years(1993, [("a", family)])["a"]
        (total,) = head.refusals
        assert (total.reason, total.dollars) == (income.PARTS_EXCEED_TOTAL, 20)
        assert "head_business_labor" in total.inside
        assert _dollars(head.amounts)[(("V21810", 1),)] == 30
        assert head.account.passed == 30
        assert [refusal.dollars for refusal in couple.refusals] == dollars


@pytest.mark.parametrize(
    ("joint", "shares", "small"),
    [
        ("5001", ("1250", "1250", "1250", "1250"), True),
        ("5002", ("1251", "1251", "1251", "1251"), True),
        ("5003", ("1250", "1250", "1250", "1250"), True),
        ("5004", ("1250", "1250", "1250", "1250"), False),
        ("5001", ("2501", "2501", "0", "0"), True),
        ("5000", ("2501", "2501", "0", "0"), False),
        ("1", ("1250", "-1250", "0", "0"), True),
        ("2", ("1250", "-1250", "0", "0"), False),
    ],
)
def test_a_joint_difference_below_a_dollar_a_share_could_be_rounding(
    joint, shares, small
):
    """The limit is the 1997 total's: a dollar for each share but zeros.

    The shares have no caution. Only the couple's result compares them.
    """
    *people, couple = _joint_family(joint, *shares)
    (refusal,) = couple.refusals
    assert not any(
        text == income.WHOLE_DOLLAR_ROUNDING
        for person in people
        for amount in person.amounts
        for _, text in amount.cautions
    )
    assert refusal.dollars == int(joint) - sum(map(int, shares))
    reason = income.WHOLE_DOLLAR_ROUNDING if small else income.SHARES_DIFFER
    assert refusal.reason == reason


def test_a_coded_joint_amount_or_share_leaves_the_difference_open():
    # At least 9,999,999, beside shares of six million.
    couple = _joint_family("9999999", "3000000", "3000000", "0", "0")[2]
    (refusal,) = couple.refusals
    assert refusal.reason == income.CODED_REMAINDER
    assert (refusal.dollars, refusal.bound) == (3999999, income.AT_LEAST)
    assert couple.joint.bound == income.AT_LEAST
    # Shares of that same amount, and the joint amount might still be more.
    couple = _joint_family("9999999", "3333333", "3333333", "3333333", "0")[2]
    (refusal,) = couple.refusals
    assert refusal.reason == income.CODED_REMAINDER
    assert (refusal.dollars, refusal.bound) == (0, income.AT_LEAST)
    # An asset part of minus 999,999 or less.
    couple = _joint_family("0", "0", "-999999", "0", "0")[2]
    (refusal,) = couple.refusals
    assert refusal.reason == income.CODED_REMAINDER
    assert (refusal.dollars, refusal.bound) == (999999, income.AT_LEAST)


def test_a_joint_amount_without_dollars_has_nothing_to_compare():
    couple = _joint_family("-999999", "0", "-500", "0", "0")[2]
    assert couple.refusals == ()
    assert couple.joint.outcome == income.JOINT_WITHOUT_DOLLARS
    assert couple.joint.difference is None
    # The family is counted all the same.
    assert income.joint_checks([couple]) == (
        income.JointCount(income.JOINT_WITHOUT_DOLLARS, (1993,), 1),
    )


# Every reason and every outcome, in the order of the rows that report them.
REASON_ORDER = (
    "mixed total",
    "unexplained remainder",
    "net loss that the total doesn't show",
    "remainder of a top, bottom or low code",
    "parts exceed the total",
    "difference consistent with whole-dollar rounding",
    "a couple's amount",
    "joint amount differs from its shares",
    "owner not settled",
    "bracket",
    "missing answer",
    "added sample",
    "other family member",
)
OUTCOME_ORDER = (
    "equal",
    "difference refused",
    "a share has only an added-sample code",
    "the joint amount is a missing answer",
    "not compared: no entry says that the shares make it up",
)
# A family whose results have each reason: its wave, and what it changes in
# the worked record. Most have other reasons too. The last reason is absent,
# because no result holds other members' pay.
REASON_FAMILIES = {
    "mixed total": (1969, {}),
    "unexplained remainder": (1980, {"head_labor": "38346"}),
    "net loss that the total doesn't show": (
        1994,
        {"head_market_gardening": "-40000", "head_labor": "0"},
    ),
    "remainder of a top, bottom or low code": (1980, {"head_labor": "99999"}),
    "parts exceed the total": (1980, {"head_labor": "38344"}),
    "difference consistent with whole-dollar rounding": (
        1997,
        {"head_labor": "32601.75"},
    ),
    "a couple's amount": (1994, {}),
    "joint amount differs from its shares": (
        1993,
        {"couple_business": "5000"},
    ),
    "owner not settled": (2003, {}),
    "bracket": (1970, {}),
    "missing answer": (1972, {"head_farm_asset_bracket": "9"}),
    "added sample": (1994, {"head_business_labor": "999999"}),
}


def test_the_lists_of_reasons_and_outcomes_are_fixed():
    assert income.REASONS == REASON_ORDER
    assert income.JOINT_OUTCOMES == OUTCOME_ORDER


def _in_many_orders(results):
    """Return the list as it is, reversed, and after twenty shuffles."""
    shuffled = [
        random.Random(seed).sample(results, len(results)) for seed in range(20)
    ]
    return [results, results[::-1], *shuffled]


def test_every_reason_is_reported_in_a_fixed_order():
    """The order of the results changes no row and no row's place."""
    assert (*REASON_FAMILIES, income.OTHER_MEMBER) == REASON_ORDER
    results, others = [], [Decimal(900)]
    for reason, (wave, tokens) in REASON_FAMILIES.items():
        record = _record(wave) | tokens
        family = income.family_years(wave, [(reason, record)])[reason]
        assert reason in {row.reason for one in family for row in one.refusals}
        results += family
    rows = income.unresolved_pay(results, others)
    assert tuple(row.reason for row in rows) == REASON_ORDER
    for ordered in _in_many_orders(results):
        assert income.unresolved_pay(ordered, others) == rows


def test_every_joint_outcome_is_counted_in_a_fixed_order():
    """Its waves are in order too, whatever the order of the results."""
    couples = [
        _joint_family("8000", "2000", "2000", "2000", "2000")[2],
        _joint_family("5000", "0", "0", "0", "0")[2],
        income.person_year(1997, COUPLE, _added_sample_business("6734")),
        _joint_family("-999999", "0", "-500", "0", "0")[2],
        income.person_year(2013, COUPLE, _record(2013)),
        income.person_year(1994, COUPLE, _record(1994)),
    ]
    couples = [replace(r, record=n) for n, r in enumerate(couples)]
    waves = ((1993,), (1993,), (1997,), (1993,), (1994, 2013))
    rows = tuple(
        income.JointCount(outcome, years, len(years))
        for outcome, years in zip(OUTCOME_ORDER, waves, strict=True)
    )
    for ordered in _in_many_orders(couples):
        assert income.joint_checks(ordered) == rows


def test_a_difference_under_any_name_counts_as_one():
    """Three reasons, by size and code. The checks count all three."""
    results = [
        _joint_family("5000", "0", "0", "0", "0")[2],
        _joint_family("5001", "2500", "2500", "0", "0")[2],
        _joint_family("9999999", "3000000", "0", "0", "0")[2],
    ]
    results = [replace(r, record=n) for n, r in enumerate(results)]
    assert [r.refusals[0].reason for r in results] == [
        income.SHARES_DIFFER,
        income.WHOLE_DOLLAR_ROUNDING,
        income.CODED_REMAINDER,
    ]
    assert income.joint_checks(results) == (
        income.JointCount(income.DIFFERENCE_REFUSED, (1993,), 3),
    )


@pytest.mark.parametrize("wave", ROWS)
def test_only_1993_compares_the_joint_business_amount(wave):
    """No entry says so from 1994, and before 1993 there's no such amount."""
    record = _record(wave)
    couple = income.person_year(wave, COUPLE, record)
    if wave < 1993:
        assert couple.joint is None
        return
    assert couple.joint.shares == BUSINESS
    expected = income.EQUAL if wave == 1993 else income.NOT_COMPARED
    assert couple.joint.outcome == expected
    if wave > 1993:
        assert (couple.joint.difference, couple.joint.bound) == (None, None)
        more = record | {"couple_business": "5000"}
        assert income.person_year(wave, COUPLE, more) == couple
        return
    for name in ("couple_business", *BUSINESS):
        less = {key: token for key, token in record.items() if key != name}
        with pytest.raises(income.LaborIncomeError, match=name):
            income.person_year(1993, COUPLE, less)
    # Neither person's result says how the comparison ended, but both say
    # where it is, so refused pay can't be added up without it.
    head, spouse, _ = income.family_years(1993, [("a", record)])["a"]
    assert head.left_to_couple == spouse.left_to_couple == ("couple_business",)
    with pytest.raises(income.LaborIncomeError, match="couple"):
        income.unresolved_pay([head, spouse])


def test_joint_checks_are_counted_by_outcome():
    results = [
        *_joint_family("5000", "0", "0", "0", "0"),
        *income.family_years(1993, [("b", _record(1993))])["b"],
    ]
    for wave in (1980, 1994, 1996):
        found = income.family_years(
            wave, [(name, _record(wave)) for name in "ab"]
        )
        results += [result for three in found.values() for result in three]
    coded = _added_sample_business("6734")
    results.append(income.person_year(1997, COUPLE, coded, record="a"))
    assert income.joint_checks(results) == (
        income.JointCount(income.EQUAL, (1993,), 1),
        income.JointCount(income.DIFFERENCE_REFUSED, (1993,), 1),
        income.JointCount(income.SHARES_WITHOUT_DOLLARS, (1997,), 1),
        income.JointCount(income.NOT_COMPARED, (1994, 1996), 4),
    )
    assert income.joint_checks([]) == ()
    with pytest.raises(income.LaborIncomeError, match="repeated"):
        income.joint_checks([results[2], results[2]])


def test_a_callers_decimal_context_never_rounds_an_amount():
    # Rounded to one digit, the 1997 gap of 8.99 would reach the limit of 9.
    record = _record(1997) | {"head_labor": "32610.99"}
    others = [Decimal("900.25"), Decimal("12.50")]

    def every_way_out():
        results = income.family_years(1997, [("a", record)])["a"]
        amounts = results[0].amounts
        return (
            results,
            income.merge_amounts(amounts),
            income.merge_amounts(amounts, include=MARK),
            income.unresolved_pay(results, others),
        )

    expected = every_way_out()
    assert expected[0][0].refusals[0].reason == income.WHOLE_DOLLAR_ROUNDING
    with localcontext(Context(prec=1)):
        assert every_way_out() == expected


def test_a_result_that_does_not_add_up_raises(monkeypatch):
    whole = income._apply_formula

    def one_dollar_more(read, formula):
        check, (first, *amounts), refusals = whole(read, formula)
        first = replace(first, dollars=first.dollars + 1)
        return check, [first, *amounts], refusals

    monkeypatch.setattr(income, "_apply_formula", one_dollar_more)
    with pytest.raises(income.LaborIncomeError, match="add up"):
        income.person_year(1980, HEAD, _record(1980))
