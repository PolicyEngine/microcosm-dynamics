"""What pay counts, by hand: six people, an average, and fitted careers."""

from __future__ import annotations

import random
from datetime import date
from fractions import Fraction

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.career_coverage import CoverageRule, UnknownYears
from populace_dynamics.covered_payroll import (
    PayrollParameters,
    build_annual_payroll,
)
from populace_dynamics.earnings_record import person_year
from populace_dynamics.joined import covered_pay
from populace_dynamics.joined.covered_pay import (
    Careers,
    PayRule,
    covered_rows,
    fit_careers,
    payroll_people,
)
from populace_dynamics.joined.run_calendar import JoinedRunError, month_index
from populace_dynamics.joined.yearly_table import check_rows, empty_rows
from populace_dynamics.ss.params import SSAParameters
from populace_dynamics.track_b.insured_career import (
    YearOrigin,
    career_insured_status,
)
from populace_dynamics.track_b.insured_status import InsuredTest, Person, Sex

SOURCE = "made up for the test"
WAGES = PayRule("all_pay_is_covered_wages", SOURCE)
FROM_70 = PayRule("no_pay_from_70", SOURCE)
DEATH = PayRule("no_pay_in_year_of_death", SOURCE)
ARRIVAL = PayRule("no_covered_pay_before_arrival", SOURCE)
RULES = (WAGES, FROM_70, DEATH, ARRIVAL)
OUTSIDE = "outside_earnings_law"
ADA, BEN, CAL, DOT, EVE, FAY = range(1, 7)
NAMES = {
    "person_id": "int64",
    "birth_year": "int64",
    "birth_month": "int64",
    "birth_day": "int64",
    "birth_date_drawn": "bool",
    "weight": "float64",
    "entry_kind": "object",
    "arrival_month": "Int64",
    "death_month": "Int64",
    "departure_month": "Int64",
}


def refused(code, function, *arguments, **named):
    with pytest.raises(JoinedRunError) as caught:
        function(*arguments, **named)
    assert caught.value.code == code, str(caught.value)
    return str(caught.value)


def person(number, born, weight=1.0, *, month=6, day=2, **more):
    row = {
        "person_id": number,
        "birth_year": born,
        "birth_month": month,
        "birth_day": day,
        "birth_date_drawn": False,
        "weight": float(weight),
        "entry_kind": "incumbent",
        "arrival_month": None,
        "death_month": None,
        "departure_month": None,
    }
    return row | more


def people_of(*rows):
    return pd.DataFrame(list(rows), columns=list(NAMES)).astype(NAMES)


def table(name, rows):
    types = empty_rows(name).dtypes.to_dict()
    return pd.DataFrame(list(rows), columns=list(types)).astype(types)


def pay_of(*rows):
    return table("past_pay", rows)


def paid(number, year, dollars, origin="projected", note=None):
    return number, year, dollars, origin, note


def unknown(number, year, note=OUTSIDE):
    return number, year, None, "unknown", note


SIX = people_of(
    person(ADA, 1981, 1_000),
    person(BEN, 1954, 500),
    person(CAL, 2014, 200),
    person(DOT, 1976, 300, death_month=month_index(2026, 5)),
    person(EVE, 1996, 700),
    person(FAY, 1986, 400),
)
SIX_PAY = (
    paid(ADA, 2026, 40_000.0),
    paid(BEN, 2025, 8_000.0),
    unknown(BEN, 2026),
    unknown(CAL, 2026),
    paid(DOT, 2025, 30_000.0),
    unknown(EVE, 2026),
    paid(FAY, 2026, 0.0),
)
PARAMETERS = PayrollParameters(
    184_500_00,
    Fraction(62, 1000),
    Fraction(62, 1000),
    Fraction(124, 1000),
    Fraction(153, 1000),
    400_00,
    100_00,
)


def six(*rules, pay=SIX_PAY):
    return covered_rows(pay_of(*pay), SIX, rules, invented=True)


def line(rows, number, year=2026):
    found = rows[(rows["person_id"] == number) & (rows["year"] == year)]
    assert len(found) == 1
    return found.iloc[0]


def cents_of(answer):
    out = {}
    for pay in answer.answered:
        assert pay.known_zero == (not pay.parts)
        out[pay.person_id] = sum(part.amount_cents for part in pay.parts)
    return out


# --- Six people -----------------------------------------------------------


@pytest.mark.parametrize(
    ("who", "dollars", "origin", "note"),
    [
        (ADA, 40_000.0, "filled", "all_pay_is_covered_wages"),
        (BEN, 0.0, "filled", "no_pay_from_70"),
        (CAL, 0.0, "filled", "under_15"),
        (DOT, 0.0, "filled", "no_pay_in_year_of_death"),
        (EVE, None, "unknown", OUTSIDE),
        (FAY, 0.0, "projected", None),
    ],
)
def test_six_people(who, dollars, origin, note):
    result = six(*RULES)
    check_rows("pay_years", result.pay_years)
    row = line(result.pay_years, who)
    amounts = row[["labor", "covered_least", "covered_most", "earnings_test"]]
    if dollars is None:
        assert amounts.isna().all()
    else:
        assert list(amounts) == [dollars] * 4
    for column in ("covered", "earnings_test"):
        assert row[f"{column}_origin"] == origin
        assert row[f"{column}_note"] == note or note is None
        assert pd.isna(row[f"{column}_note"]) == (note is None)
    # A rule on coverage says nothing about the pay itself.
    known = who in (ADA, FAY)
    assert row["labor_origin"] == ("projected" if known else origin)
    assert pd.isna(row["labor_note"]) == known


def test_payroll_of_the_six():
    result = six(*RULES)
    answer = payroll_people(result.pay_years, SIX, 2026)
    assert cents_of(answer) == {"1": 4_000_000, "2": 0, "3": 0, "4": 0, "6": 0}
    (eve,) = answer.refused
    assert (eve.person_id, eve.year, eve.weight, eve.reason) == (
        *("5", 2026, 700),
        OUTSIDE,
    )
    everybody = [*answer.answered, *answer.refused]
    assert sum(row.weight for row in everybody) == 3_100
    (year,) = build_annual_payroll(
        map(person_year, answer.answered), {2026: PARAMETERS}
    )
    assert year.total_contributions == 4_960_000_00


def flags(answer):
    return {
        row.person_id: row.odd_year_carry_affected for row in answer.answered
    }


def test_nobody_knows_what_an_odd_year_carries_over():
    """Ada and Fay may have last year's pay; the rules set the others' 0."""
    pay = (
        paid(ADA, 2027, 40_000.0),
        unknown(BEN, 2027),
        unknown(CAL, 2027),
        unknown(EVE, 2027),
        paid(FAY, 2027, 0.0),
    )
    answer = payroll_people(six(*RULES, pay=pay).pay_years, SIX, 2027)
    assert answer.carry_unknown == ("1", "6")
    assert answer.carry_unknown_weight == 1_400
    assert flags(answer) == {"1": True, "2": False, "3": False, "6": True}
    (year,) = build_annual_payroll(
        map(person_year, answer.answered), {2027: PARAMETERS}
    )
    assert year.odd_year_carry_affected is True


@pytest.mark.parametrize("kind", ["object", "str", "string"])
def test_nothing_to_say_in_each_kind_of_text(kind):
    """A column of the type "string" has pd.NA where a note is missing."""
    rows = six(*RULES, pay=(paid(FAY, 2027, 0.0),)).pay_years
    rows = rows.assign(covered_note=pd.array([None], dtype=kind))
    answer = payroll_people(rows, SIX, 2027)
    assert (cents_of(answer), answer.carry_unknown) == ({"6": 0}, ("6",))


def test_an_even_year_carries_nothing_over():
    answer = payroll_people(six(*RULES).pay_years, SIX, 2026)
    assert (answer.carry_unknown, answer.carry_unknown_weight) == ((), 0)
    assert set(flags(answer).values()) == {False}


def counted(result, year):
    rows = result.counts[result.counts["year"] == year]
    return {
        row.word: (row.people, row.weight, row.dollars)
        for row in rows.itertuples()
    }


def test_counts_of_the_six():
    result = six(*RULES)
    found = counted(result, 2026)
    assert found.pop(f"unknown: {OUTSIDE}")[:2] == (1, 700.0)
    assert found == {
        "all_pay_is_covered_wages": (1, 1_000.0, 40_000_000.0),
        "no_pay_from_70": (1, 500.0, 4_000_000.0),
        "no_pay_in_year_of_death": (1, 300.0, 9_000_000.0),
        "under_15": (1, 200.0, 0.0),
    }
    rows = result.counts.set_index("word")["dollars"]
    assert pd.isna(rows[f"unknown: {OUTSIDE}"])
    assert {c: str(k) for c, k in result.counts.dtypes.items()}[
        "people"
    ] == "int64"


def test_the_second_year_takes_nothing_away():
    result = six(*RULES, pay=(*SIX_PAY, unknown(BEN, 2027)))
    assert counted(result, 2026)["no_pay_from_70"] == (1, 500.0, 4_000_000.0)
    assert counted(result, 2027) == {"no_pay_from_70": (1, 500.0, 0.0)}


def test_pay_is_taken_away_only_at_the_first_time():
    """Known pay between two years that the rule meets isn't taken away."""
    pay = (paid(BEN, 2025, 8_000.0), unknown(BEN, 2026))
    pay += (paid(BEN, 2027, 900.0), unknown(BEN, 2028))
    result = six(*RULES, pay=pay)
    assert counted(result, 2026)["no_pay_from_70"] == (1, 500.0, 4_000_000.0)
    assert counted(result, 2028)["no_pay_from_70"] == (1, 500.0, 0.0)


def test_without_the_rule_from_70():
    result = six(WAGES, DEATH)
    answer = payroll_people(result.pay_years, SIX, 2026)
    reasons = {row.person_id: row.weight for row in answer.refused}
    assert reasons == {"2": 500, "5": 700}
    assert pd.isna(line(result.pay_years, BEN)["labor"])


def test_without_the_first_rule():
    result = six(FROM_70, DEATH)
    ada = line(result.pay_years, ADA)
    assert (ada["covered_least"], ada["covered_most"]) == (0.0, 40_000.0)
    assert (ada["covered_origin"], ada["covered_note"]) == ("projected", None)
    assert pd.isna(ada["earnings_test"])
    assert ada["earnings_test_origin"] == "unknown"
    assert ada["earnings_test_note"] == "earnings_test_unresolved"
    row = Careers(result.pay_years, SIX).career(ADA, 2026)[-1]
    assert (row.year, row.wages, row.unresolved_pay) == (2026, 0, 40_000)
    assert row.origin is YearOrigin.PROJECTED
    answer = payroll_people(result.pay_years, SIX, 2026)
    reasons = {row.person_id: row.reason for row in answer.refused}
    assert reasons == {"1": "coverage_unresolved", "5": OUTSIDE}


def test_without_any_rule_nobody_dead_gets_a_row():
    result = covered_rows(pay_of(*SIX_PAY), SIX, (), invented=False)
    rows = result.pay_years
    assert not ((rows["person_id"] == DOT) & (rows["year"] == 2026)).any()
    assert line(rows, CAL)["covered_note"] == "under_15"


def test_a_filled_pay_keeps_its_note_without_a_rule():
    pay = (paid(ADA, 2020, 9_000.0, "filled", "carried"),)
    row = line(six(pay=pay).pay_years, ADA, 2020)
    assert (row["covered_origin"], row["covered_note"]) == (
        *("filled",),
        "carried",
    )


@pytest.mark.parametrize(
    ("labor", "right"),
    [
        (12_345.678, 12_345.68),
        (0.005, 0.01),
        (1.005, 1.01),
        (0.004, 0.0),
        (1e15 + 0.25, 1e15 + 0.25),
    ],
)
def test_whole_cents(labor, right):
    row = line(six(WAGES, pay=(paid(ADA, 2026, labor),)).pay_years, ADA)
    assert row["labor"] == labor
    assert (
        list(row[["covered_least", "covered_most", "earnings_test"]])
        == [right] * 3
    )


def test_only_the_law_that_draws_nobody_ends_at_70():
    pay = (unknown(BEN, 2026, "source_missing"), unknown(BEN, 2027))
    rows = six(*RULES, pay=pay).pay_years
    assert line(rows, BEN)["labor_note"] == "source_missing"
    assert pd.isna(line(rows, BEN)["covered_most"])
    assert line(rows, BEN, 2027)["covered_most"] == 0


def test_the_year_of_the_70th_birthday():
    people = people_of(person(1, 1956, month=12, day=31), person(2, 1957))
    pay = pay_of(unknown(1, 2026), unknown(2, 2026), paid(1, 2027, 500.0))
    rows = covered_rows(pay, people, RULES, invented=True).pay_years
    assert line(rows, 1)["labor"] == 0
    assert pd.isna(line(rows, 2)["labor"])
    assert line(rows, 1, 2027)["covered_least"] == 500


def test_pay_in_the_year_of_a_death():
    pay = (paid(ADA, 2026, 1.0), paid(DOT, 2026, 7_000.0))
    assert line(six(*RULES, pay=pay).pay_years, DOT)["labor"] == 7_000
    pay = (paid(ADA, 2026, 1.0), unknown(DOT, 2026, "source_missing"))
    row = line(six(*RULES, pay=pay).pay_years, DOT)
    assert (row["labor"], row["labor_note"]) == (0, "no_pay_in_year_of_death")


@pytest.mark.parametrize("rules", [(), RULES])
def test_a_table_without_rows(rules):
    result = covered_rows(pay_of(), SIX, rules, invented=True)
    check_rows("pay_years", result.pay_years)
    assert len(result.pay_years) == len(result.counts) == 0
    empty = Careers(result.pay_years, SIX)
    refused("YEAR_NOT_THERE", empty.career, ADA, 2026)
    refused("YEAR_NOT_THERE", payroll_people, result.pay_years, SIX, 2026)
    records = table("records", [record(1, 2024, 21_800)])
    fitted = fit_careers(pay_of(), records, BORN_1962, FLAT_LAW)
    assert list(fitted.fits["reason"]) == ["pay_unknown"]


def test_no_row_for_a_death_outside_the_table():
    """The table's years stay, and a death abroad has no year here."""
    pay = (paid(ADA, 2025, 1.0), paid(DOT, 2025, 1.0))
    assert set(six(*RULES, pay=pay).pay_years["year"]) == {2025}
    people = people_of(
        person(1, 1980),
        person(
            *(2, 1970),
            departure_month=month_index(2025, 3),
            death_month=month_index(2026, 3),
        ),
    )
    pay = pay_of(paid(1, 2025, 1.0), paid(1, 2026, 1.0), paid(2, 2025, 1.0))
    rows = covered_rows(pay, people, RULES, invented=True).pay_years
    assert len(rows) == 3


# --- Refusals ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("code", "rules", "invented"),
    [
        ("UNKNOWN_RULE", (PayRule("half_is_covered", SOURCE),), True),
        ("UNKNOWN_RULE", ("no_pay_from_70",), True),
        ("UNKNOWN_RULE", WAGES, True),
        ("UNKNOWN_RULE", None, True),
        ("UNKNOWN_RULE", (PayRule(pd.NA, SOURCE),), True),
        ("RULE_TWICE", (WAGES, FROM_70, PayRule(WAGES.name, "x")), True),
        ("NO_SOURCE", (PayRule("no_pay_from_70", " "),), True),
        ("RULE_FOR_MADE_UP_PEOPLE", (FROM_70,), False),
        ("RULE_FOR_MADE_UP_PEOPLE", (FROM_70,), 1),
    ],
)
def test_wrong_rules(code, rules, invented):
    refused(
        code, covered_rows, pay_of(*SIX_PAY), SIX, rules, invented=invented
    )


@pytest.mark.parametrize(
    ("code", "row"),
    [
        ("PERSON_NOT_LISTED", paid(77, 2026, 1.0)),
        ("BAD_PAY", paid(EVE, 2025, -0.01)),
        ("BAD_PAY", paid(EVE, 2025, float("inf"))),
        ("BAD_PAY", paid(EVE, 2025, None)),
        ("BAD_PAY", paid(EVE, 2025, 5.0, "unknown", "no")),
        ("BAD_PAY", paid(CAL, 2025, 5.0)),
        ("NOTE_MISSING", paid(EVE, 2025, 5.0, "filled")),
        ("NOTE_MISSING", unknown(EVE, 2025, None)),
        ("PAY_OUTSIDE_LIFE", paid(EVE, 1995, 0.0)),
        ("PAY_OUTSIDE_LIFE", paid(DOT, 2027, 0.0)),
        ("REPEATED_KEY", paid(ADA, 2026, 1.0)),
    ],
)
@pytest.mark.parametrize("rules", [(), RULES])
def test_wrong_rows(code, row, rules):
    text = refused(
        *(code, covered_rows, pay_of(*SIX_PAY, row), SIX, rules),
        invented=True,
    )
    assert "77" not in text


@pytest.mark.parametrize(
    ("code", "change"),
    [
        ("REPEATED_PERSON", {"person_id": EVE}),
        ("NOT_A_BIRTH_DATE", {"birth_month": 13}),
        ("BAD_WEIGHT", {"weight": 0.0}),
        ("BAD_WORD", {"entry_kind": "born"}),
        ("ARRIVAL_DISAGREES", {"entry_kind": "immigrant_cohort"}),
        ("ARRIVAL_DISAGREES", {"arrival_month": 24_000}),
        ("MONTH_BEFORE_BIRTH", {"death_month": 12 * 1980}),
    ],
)
def test_wrong_people(code, change):
    people = people_of(person(EVE, 1996), person(ADA, 1981) | change)
    refused(code, covered_rows, pay_of(), people, (), invented=True)


@pytest.mark.parametrize(
    "months",
    [
        {"arrival_month": (2025, 3), "death_month": (2025, 2)},
        {"arrival_month": (2025, 3), "departure_month": (2025, 2)},
        {"death_month": (2025, 3), "departure_month": (2025, 4)},
    ],
)
def test_months_out_of_order(months):
    row = person(1, 1980) | {k: month_index(*m) for k, m in months.items()}
    if "arrival_month" in months:
        row["entry_kind"] = "immigrant_cohort"
    ask = {"invented": True}
    code = "MONTHS_OUT_OF_ORDER"
    refused(code, covered_rows, pay_of(), people_of(row), RULES, **ask)
    # All in one month can be.
    same = dict.fromkeys(months, month_index(2025, 3))
    covered_rows(pay_of(), people_of(row | same), RULES, **ask)


def test_pay_after_a_departure():
    people = people_of(
        person(1, 1980, departure_month=month_index(2025, 3)),
    )
    pay = pay_of(paid(1, 2026, 0.0))
    refused("PAY_OUTSIDE_LIFE", covered_rows, pay, people, (), invented=True)


def test_something_else_than_a_table():
    code, ask = "NOT_A_TABLE", {"invented": True}
    refused(code, covered_rows, None, SIX, RULES, **ask)
    refused(code, covered_rows, pay_of(*SIX_PAY), [], RULES, **ask)
    refused(code, payroll_people, {}, SIX, 2026)
    refused(code, fit_careers, pay_of(), None, BORN_1962, FLAT_LAW)


# --- Careers ----------------------------------------------------------------


def careers(people, *rows, rules=RULES):
    pay = covered_rows(pay_of(*rows), people, rules, invented=True)
    return Careers(pay.pay_years, people, rules=rules, invented=True)


def test_a_career_has_every_year():
    result = careers(
        SIX,
        *(paid(ADA, year, 40_000.0) for year in range(1996, 2027)),
    )
    rows = result.career(ADA, 2026)
    assert [row.year for row in rows] == list(range(1981, 2027))
    assert {(row.wages, row.note) for row in rows[:15]} == {(0, "under_15")}
    assert {(row.wages, row.note) for row in rows[15:]} == {
        (40_000, "all_pay_is_covered_wages")
    }
    assert {row.self_employment_income for row in rows} == {0}
    assert result.career(ADA, 1980) == ()


def test_an_absent_year_is_unknown():
    years = [year for year in range(1996, 2027) if year != 2009]
    result = careers(SIX, *(paid(ADA, year, 1.0) for year in years))
    (row,) = [r for r in result.career(ADA, 2026) if r.year == 2009]
    assert row.origin is YearOrigin.UNKNOWN
    assert (row.wages, row.note) == (None, "no_row")


def test_a_career_ends_with_life_and_starts_in_1937():
    people = people_of(
        person(1, 1930, death_month=month_index(2025, 3)), person(2, 1990)
    )
    result = careers(people, paid(2, 2026, 1.0), unknown(1, 2024))
    years = [row.year for row in result.career(1, 2026)]
    assert (years[0], years[-1]) == (1937, 2025)
    # Pay of 2024 is unknown because the law draws nobody of 94.
    assert [r.note for r in result.career(1, 2026)][-2:] == [
        *("no_pay_from_70",),
        "no_row",
    ]


def test_notes_and_origins_of_known_years():
    result = careers(
        SIX,
        paid(ADA, 2024, 0.0, "reported", "pay of 2022"),
        paid(ADA, 2025, 5.0, "filled", "carried"),
        rules=(),
    )
    reported, filled = result.career(ADA, 2025)[-2:]
    assert (reported.origin, reported.note) == (YearOrigin.REPORTED, None)
    assert (filled.origin, filled.note) == (YearOrigin.FILLED, "carried")


def test_quarters_from_a_career():
    """In 2007 a quarter of coverage took 1,000 dollars."""
    pay = [paid(ADA, year, 0.0) for year in range(1996, 2007)]
    result = careers(SIX, *pay, paid(ADA, 2007, 3_500.0))
    status = career_insured_status(
        *("1", 1, Person(date(1981, 6, 2), Sex.FEMALE)),
        result.career(ADA, 2007),
        date(2007, 12, 1),
        tests=(InsuredTest.FULLY,),
    )
    answer = status.outcomes[InsuredTest.FULLY].result.fully
    assert len(answer.assigned_quarters) == 3
    assert answer.insured is False


def test_a_later_year():
    result = careers(SIX, *SIX_PAY[1:2], rules=RULES)
    refused("YEAR_NOT_THERE", result.career, BEN, 2026)
    refused("PERSON_NOT_LISTED", result.career, 99, 2025)
    born = person(9, 2026, entry_kind="maternal_birth", month=1)
    people = pd.concat([SIX, people_of(born)], ignore_index=True)
    later = covered_rows(
        pay_of(*SIX_PAY, unknown(9, 2026)), people, RULES, invented=True
    ).pay_years
    later = later[later["year"] == 2026]
    result.add(later, people)
    assert result.career(BEN, 2026)[-1].note == "no_pay_from_70"
    assert result.career(BEN, 2026)[-2].wages == 8_000
    assert [row.note for row in result.career(9, 2026)] == ["under_15"]
    refused("YEAR_OUT_OF_ORDER", result.add, later, people)
    changed = people.assign(weight=people["weight"] + 1)
    after = later.assign(year=2027)
    after = after[after["person_id"] == ADA]
    refused("FIXED_FACT_CHANGED", result.add, after, changed)
    # A refused year leaves nothing behind.
    refused("YEAR_NOT_THERE", result.career, ADA, 2027)
    dead = people.assign(
        death_month=people["death_month"].where(
            people["person_id"] != BEN, month_index(2025, 4)
        )
    )
    refused("PAY_OUTSIDE_LIFE", result.add, after, dead)


@pytest.mark.parametrize("years", [(2025, None), (2025, 2027)])
def test_a_departure_that_vanishes_or_moves(years):
    """Whoever left in 2025 has no pay in 2026."""
    old, new = (
        people_of(
            person(1, 1980, departure_month=year and month_index(year, 3)),
            person(2, 1980),
        )
        for year in years
    )
    result = careers(old, paid(1, 2025, 5.0), paid(2, 2025, 5.0))
    pay = pay_of(paid(1, 2026, 5.0), paid(2, 2026, 5.0))
    rows = covered_rows(pay, new, RULES, invented=True).pay_years
    refused("FIXED_FACT_CHANGED", result.add, rows, new)
    # A death abroad changes nothing here, and pay ends with 2025.
    gone = old.assign(
        death_month=pd.array([month_index(2026, 3), None], dtype="Int64")
    )
    result.add(rows[rows["person_id"] == 2], gone)
    assert result.career(1, 2026)[-1].note == "no_row"


@pytest.mark.parametrize(
    "now",
    [
        {"departure_month": month_index(2024, 3)},
        {"death_month": month_index(2025, 5)},
        {"death_month": month_index(2024, 5)},
    ],
)
def test_a_departure_that_comes_earlier_or_hides_behind_a_death(now):
    """They left in 2025, and the new table says something else."""
    then = {"departure_month": month_index(2025, 3)}
    old, new = (
        people_of(person(1, 1980, **months), person(2, 1980))
        for months in (then, now)
    )
    result = careers(old, paid(2, 2024, 5.0))
    pay = pay_of(paid(2, 2025, 5.0))
    rows = covered_rows(pay, new, RULES, invented=True).pay_years
    refused("FIXED_FACT_CHANGED", result.add, rows, new)


def test_a_departure_before_a_death_that_is_known():
    """A death of 2027 stands there, and then they leave in 2025."""
    months = {"death_month": month_index(2027, 3)}
    old = people_of(person(1, 1980, **months), person(2, 1980))
    months["departure_month"] = month_index(2025, 3)
    new = people_of(person(1, 1980, **months), person(2, 1980))
    result = careers(old, paid(1, 2024, 5.0), paid(2, 2024, 5.0))
    pay = pay_of(paid(1, 2025, 5.0), paid(2, 2025, 5.0))
    rows = covered_rows(pay, new, RULES, invented=True).pay_years
    result.add(rows, new)
    assert result.career(1, 2025)[-1].wages == 5


def test_a_departure_before_pay_that_is_here():
    """Pay of 2025 is here, and now the table says they left in 2024."""
    old = people_of(person(1, 1980), person(2, 1980))
    result = careers(old, paid(1, 2025, 5.0))
    gone = person(1, 1980, departure_month=month_index(2024, 3))
    new = people_of(gone, person(2, 1980))
    pay = pay_of(paid(2, 2026, 5.0))
    rows = covered_rows(pay, new, RULES, invented=True).pay_years
    refused("PAY_OUTSIDE_LIFE", result.add, rows, new)


def test_careers_keep_what_they_were_given():
    """The caller writes over the table afterwards."""
    rows = six(*RULES).pay_years
    result = Careers(rows, SIX)
    before = result.career(ADA, 2026)
    for name in ("covered_least", "covered_most"):
        rows.loc[:, name] = 1.0
    assert result.career(ADA, 2026) == before
    assert before[-1].wages == 40_000


@pytest.mark.parametrize(
    ("code", "change"),
    [
        ("BAD_PAY", {"covered_least": 50_000.0}),
        ("BAD_PAY", {"covered_least": None}),
        ("BAD_PAY", {"covered_least": -1.0, "covered_most": -1.0}),
        ("BAD_PAY", {"covered_least": 1.005}),
        ("BAD_PAY", {"covered_most": np.inf}),
        ("BAD_PAY", {"covered_least": np.inf, "covered_most": np.inf}),
        ("BAD_PAY", {"covered_origin": "unknown"}),
        ("BAD_PAY", {"earnings_test": None}),
        ("BAD_PAY", {"labor": None, "labor_origin": "unknown"}),
        ("NOTE_MISSING", {"covered_note": None}),
        ("PERSON_NOT_LISTED", {"person_id": 8}),
        ("PAY_OUTSIDE_LIFE", {"year": 1980}),
        ("BAD_WORD", {"covered_origin": "guessed"}),
        ("WRONG_COLUMNS", {"weight": 1.0}),
    ],
)
def test_a_wrong_table_of_pay_years(code, change):
    good = six(WAGES, pay=SIX_PAY[:1]).pay_years
    wrong = good.assign(**change)
    if None in change.values():
        wrong = wrong.astype({c: good.dtypes[c] for c in change})
    refused(code, Careers, wrong, SIX)
    refused(code, payroll_people, wrong, SIX, 2026)


@pytest.mark.parametrize(
    "change",
    [
        {"covered_least": 500.0, "covered_most": 500.0},
        {"covered_most": 500.0},
        {"earnings_test": 500.0},
    ],
)
def test_a_child_has_no_covered_pay(change):
    wrong = six(WAGES, pay=(paid(CAL, 2026, 0.0),)).pay_years.assign(**change)
    refused("BAD_PAY", Careers, wrong, SIX)
    refused("BAD_PAY", payroll_people, wrong, SIX, 2026)


def test_nothing_is_counted_of_unknown_pay():
    good = six(WAGES, pay=(unknown(EVE, 2026),)).pay_years
    wrong = good.assign(earnings_test=5.0, earnings_test_origin="reported")
    refused("BAD_PAY", Careers, wrong, SIX)
    refused("BAD_PAY", payroll_people, wrong, SIX, 2026)


def test_covered_pay_beside_a_loss_reaches_payroll():
    rows = six(WAGES, pay=SIX_PAY[:1]).pay_years.assign(labor=0.0)
    answer = payroll_people(rows, SIX, 2026)
    assert cents_of(answer) == {"1": 4_000_000}


def test_a_payroll_weight_is_its_shortest_decimal():
    """0.1 is a tenth, and not the binary number beside it."""
    people = people_of(person(1, 1980, 0.1), person(2, 1996, 1754.97))
    pay = pay_of(paid(1, 2026, 1.0), unknown(2, 2026))
    rows = covered_rows(pay, people, RULES, invented=True).pay_years
    answer = payroll_people(rows, people, 2026)
    assert answer.answered[0].weight == Fraction(1, 10)
    assert answer.refused[0].weight == Fraction("1754.97")


def test_a_payroll_year_without_rows():
    rows = six(*RULES).pay_years
    refused("YEAR_NOT_THERE", payroll_people, rows, SIX, 2027)


# --- The average -------------------------------------------------------------

RULE = CoverageRule(22, 61, Fraction(4, 5), UnknownYears.OWN_MEAN, SOURCE)
FLAT = dict.fromkeys(range(1900, 2101), 50_000.0)


def career_of(known, dollars=40_000.0, *, nothing_at=(), born=1962, **more):
    """Pay in the first ``known`` years from 22 on, and 0 before."""
    pay = [paid(1, born + age, 0.0) for age in range(15, 22)]
    pay += [paid(1, born + 22 + n, dollars) for n in range(known)]
    pay = [row for row in pay if row[1] - born not in nothing_at]
    pay.append(unknown(1, born + 62, "later"))
    return careers(people_of(person(1, born, **more)), *pay)


def average(careers_, through=2023, *, index=FLAT, claim_year=2024):
    return careers_.history_for_average(
        1, through, rule=RULE, wage_index=index, claim_year=claim_year
    )


def test_enough_known_years():
    result = career_of(32)
    rows = average(result)
    assert [row.year for row in rows] == list(range(1962, 2024))
    filled = [row for row in rows if row.note == "own_mean"]
    assert [row.year for row in filled] == list(range(2016, 2024))
    assert {row.wages for row in filled} == {Fraction(40_000)}
    assert {row.origin for row in filled} == {YearOrigin.FILLED}
    top = sorted((row.pay for row in rows), reverse=True)[:35]
    assert sum(top) // 420 == 3_333
    assert 32 * 40_000 // 420 == 3_047
    # The same person's quarters see eight unknown years.
    career = result.career(1, 2023)
    unknown_years = [r for r in career if r.origin is YearOrigin.UNKNOWN]
    assert len(unknown_years) == 8


def test_too_few_known_years():
    assert average(career_of(31)) == "pay_unknown"


def test_the_mean_is_in_wage_terms():
    rows = average(career_of(32), index=FLAT | {2020: 60_000.0})
    pay = {row.year: row.pay for row in rows}
    assert (pay[2020], pay[2021]) == (48_000, 40_000)


def test_the_mean_is_in_whole_cents():
    index = FLAT | {2020: 50_000.004}
    pay = {row.year: row.pay for row in average(career_of(32), index=index)}
    assert pay[2020] == 40_000
    index = FLAT | {2020: 50_000.01}
    pay = {row.year: row.pay for row in average(career_of(32), index=index)}
    assert pay[2020] == Fraction("40000.01")


def test_an_unknown_year_at_another_age():
    assert average(career_of(40, nothing_at=(19,))) == "pay_unknown"
    assert average(career_of(40), 2024) == "pay_unknown"
    # A career of zeros doesn't hide it either.
    result = career_of(40, 0.0, nothing_at=(19,))
    assert average(result) == "pay_unknown"


def test_a_career_of_zeros():
    rows = average(career_of(40, 0.0))
    assert [row.pay for row in rows] == [0] * 62
    rows = average(career_of(32, 0.0))
    assert [row.pay for row in rows] == [0] * 62
    assert rows[-1].note == "own_mean"


def test_the_average_of_somebody_who_died():
    """They died in 2020, so the rule can't ask for 2021 to 2023."""
    dead = person(1, 1962, death_month=month_index(2020, 5))
    pay = [paid(1, year, 0.0) for year in range(1977, 1984)]
    pay += [paid(1, year, 40_000.0) for year in range(1984, 2021)]
    people = people_of(dead, person(2, 1980))
    result = careers(people, *pay, paid(2, 2023, 0.0))
    rows = average(result, claim_year=2021)
    assert [row.year for row in rows] == list(range(1962, 2021))
    assert sum(sorted(row.pay for row in rows)[-35:]) // 420 == 3_333
    refused("PAY_BEFORE_CLAIM_LEFT_OUT", average, result)


def test_the_rule_asks_for_no_year_before_1937():
    """Born in 1912, they were 22 in 1934, and careers start in 1937."""
    people = people_of(person(1, 1912))
    pay = [paid(1, year, 600.0) for year in range(1937, 1974)]
    pay += [paid(1, year, 0.0) for year in range(1974, 2024)]
    index = {year: 50_000.0 for year in range(1951, 2024)}
    rows = average(careers(people, *pay), index=index)
    assert [row.year for row in rows] == list(range(1937, 2024))
    assert {row.pay for row in rows} == {600, 0}


def test_an_award_before_the_rule_starts():
    years = range(2020, 2027)
    pay = [paid(1, year, 9_000.0 if year > 2023 else 0.0) for year in years]
    people = people_of(person(1, 2005))
    rows = average(careers(people, *pay), 2026, claim_year=2027)
    assert [row.pay for row in rows[-4:]] == [0, 9_000, 9_000, 9_000]
    pay[5] = unknown(1, 2025)
    assert average(careers(people, *pay), 2026, claim_year=2027) == (
        "pay_unknown"
    )


def test_open_coverage_counts_as_unknown():
    people = people_of(person(1, 1962))
    pay = [paid(1, 1962 + age, 0.0) for age in range(15, 22)]
    pay += [paid(1, year, 40_000.0) for year in range(1984, 2024)]
    assert average(careers(people, *pay, rules=())) == "pay_unknown"
    assert average(careers(people, *pay)) != "pay_unknown"


IMMIGRANT = {"entry_kind": "immigrant_cohort"}


def arrived(year, *rows, rules=RULES):
    """Somebody born in 1962 who came in ``year``, with pay to 2023."""
    here = person(1, 1962, arrival_month=month_index(year, 5), **IMMIGRANT)
    people = people_of(here, person(2, 1980))
    return careers(people, *rows, paid(2, 2023, 0.0), rules=rules)


def test_years_before_an_arrival_are_zeros_for_the_average():
    """24 years at 42,000 dollars are 2,400 a month over 420 months."""
    pay = [paid(1, year, 42_000.0) for year in range(2000, 2024)]
    rows = average(arrived(2000, *pay))
    assert sum(row.pay for row in rows) // 420 == 2_400
    before = [row for row in rows if 1977 <= row.year < 2000]
    assert {(row.pay, row.note) for row in before} == {
        (0, "no_covered_pay_before_arrival")
    }
    assert rows[14].note == "under_15"
    # Known pay from abroad changes nothing.
    abroad = [paid(1, year, 99_999.0) for year in range(1990, 2000)]
    assert average(arrived(2000, *abroad, *pay)) == rows


def test_the_mean_is_that_of_the_years_since_the_arrival():
    """20 of 24 years are known, and the zeros before them aren't asked."""
    pay = [paid(1, year, 42_000.0) for year in range(2000, 2020)]
    rows = average(arrived(2000, *pay))
    assert {row.pay for row in rows[-4:]} == {42_000}
    assert {row.note for row in rows[-4:]} == {"own_mean"}
    # 19 of 24 are below four fifths, whatever stands before 2000.
    assert average(arrived(2000, *pay[1:])) == "pay_unknown"


def test_years_before_an_arrival_make_no_unknown_year_known():
    """With 33 zeros of 40 years, seven unknown years would become 0."""
    assert average(arrived(2017)) == "pay_unknown"


def test_the_year_of_an_arrival_counts_as_a_whole():
    """2016 is unknown: seven of eight years are known since the arrival."""
    pay = [paid(1, year, 42_000.0) for year in range(2017, 2024)]
    rows = average(arrived(2016, *pay))
    assert (rows[-8].year, rows[-8].pay) == (2016, 42_000)
    assert (rows[-9].year, rows[-9].pay) == (2015, 0)
    assert sum(row.pay for row in rows) // 420 == 800


def test_an_arrival_after_the_ages_of_the_rule():
    rows = average(arrived(2023, paid(1, 2023, 42_000.0)))
    assert [row.pay for row in rows] == [0] * 61 + [42_000]
    late = arrived(2024)
    assert {row.pay for row in average(late)} == {0}
    ask = {"rule": RULE, "wage_index": FLAT, "claim_year": 2024}
    code = "PAY_BEFORE_CLAIM_LEFT_OUT"
    refused(code, late.history_for_average, 1, 2010, **ask)


def test_an_arrival_in_a_later_year_of_the_run():
    """The careers start without them, and 2027 adds them."""
    result = careers(SIX, *SIX_PAY)
    here = person(9, 1990, arrival_month=month_index(2027, 5), **IMMIGRANT)
    people = pd.concat([SIX, people_of(here)], ignore_index=True)
    pay = pay_of(paid(ADA, 2027, 1.0), paid(9, 2027, 7_000.0))
    rows = covered_rows(pay, people, RULES, invented=True).pay_years
    result.add(rows, people)
    career = {row.year: (row.pay, row.note) for row in result.career(9, 2027)}
    zero = 0, "no_covered_pay_before_arrival"
    assert career[2004] == (0, "under_15")
    assert [career[year] for year in range(2005, 2027)] == [zero] * 22
    assert career[2027] == (7_000, "all_pay_is_covered_wages")


def test_an_arrival_without_its_rule():
    pay = [paid(1, year, 42_000.0) for year in range(2000, 2024)]
    three = (WAGES, FROM_70, DEATH)
    assert average(arrived(2000, *pay, rules=three)) == "pay_unknown"
    # Nobody said whether the pay of 1999 is covered.
    abroad = paid(1, 1999, 1.0)
    refused("RULE_MISSING", arrived, 2000, abroad, *pay, rules=three)
    row = arrived(2000, abroad, *pay, rules=()).career(1, 1999)[-1]
    assert (row.wages, row.unresolved_pay) == (0, 1)


def test_quarters_after_an_arrival():
    """3,500 dollars of 2007 are three quarters, and there are no others."""
    result = arrived(2007, paid(1, 2006, 9_000.0), paid(1, 2007, 3_500.0))
    status = career_insured_status(
        *("1", 1, Person(date(1962, 6, 2), Sex.FEMALE)),
        result.career(1, 2007),
        date(2007, 12, 1),
        tests=(InsuredTest.FULLY,),
    )
    answer = status.outcomes[InsuredTest.FULLY].result.fully
    assert len(answer.assigned_quarters) == 3
    assert answer.insured is False


TWO_ARRIVALS = people_of(
    person(1, 1980, 10, arrival_month=month_index(2026, 1), **IMMIGRANT),
    person(2, 1985, 20, arrival_month=month_index(2026, 12), **IMMIGRANT),
)
AROUND_2026 = (
    *(paid(1, 2025, 30_000.0), paid(1, 2026, 12_000.0)),
    *(unknown(2, 2025, "abroad"), unknown(2, 2026, "lost")),
)


def test_rows_before_an_arrival():
    """Known or unknown, pay before the arrival isn't covered."""
    pay = pay_of(*AROUND_2026)
    result = covered_rows(pay, TWO_ARRIVALS, RULES, invented=True)
    rows = result.pay_years
    for who, dollars, origin in ((1, 30_000, "projected"), (2, None, None)):
        row = line(rows, who, 2025)
        assert (row["covered_least"], row["covered_most"]) == (0, 0)
        assert row["covered_origin"] == "filled"
        assert row["covered_note"] == "no_covered_pay_before_arrival"
        # The pay itself stays, and nobody says what the test counts.
        assert row["labor_origin"] == (origin or "unknown")
        assert pd.isna(row["labor"]) if who == 2 else row["labor"] == dollars
        assert pd.isna(row["earnings_test"])
    assert line(rows, 1)["covered_least"] == 12_000
    assert pd.isna(line(rows, 2)["covered_least"])
    assert counted(result, 2025) == {
        "no_covered_pay_before_arrival": (2, 30.0, 300_000.0)
    }
    assert set(counted(result, 2026)) == {
        *("all_pay_is_covered_wages", "unknown: lost")
    }

    before = payroll_people(rows, TWO_ARRIVALS, 2025)
    assert cents_of(before) == {"1": 0, "2": 0}
    assert all(row.known_zero for row in before.answered)
    assert (before.refused, before.carry_unknown) == ((), ())
    after = payroll_people(rows, TWO_ARRIVALS, 2026)
    assert cents_of(after) == {"1": 1_200_000}
    assert [row.reason for row in after.refused] == ["lost"]


def test_careers_need_the_rules_of_their_table():
    pay = pay_of(*AROUND_2026)
    ask = {"invented": True}
    rows = covered_rows(pay, TWO_ARRIVALS, RULES, **ask).pay_years
    refused("RULES_DISAGREE", Careers, rows, TWO_ARRIVALS, rules=())
    rows = covered_rows(pay, TWO_ARRIVALS, (FROM_70,), **ask).pay_years
    ask |= {"rules": RULES}
    refused("RULES_DISAGREE", Careers, rows, TWO_ARRIVALS, **ask)
    ask["invented"] = False
    refused("RULE_FOR_MADE_UP_PEOPLE", Careers, rows, TWO_ARRIVALS, **ask)
    # Nobody said which rules hold, and there are arrivals.
    refused("RULE_MISSING", Careers, empty_rows("pay_years"), TWO_ARRIVALS)
    Careers(rows, TWO_ARRIVALS, rules=())


def test_pay_from_before_an_arrival_is_taken_away_once():
    """They reach 70 in the year of the arrival, after pay abroad."""
    here = person(1, 1956, 2, arrival_month=month_index(2026, 5), **IMMIGRANT)
    pay = pay_of(paid(1, 2025, 8_000.0), unknown(1, 2026))
    result = covered_rows(pay, people_of(here), RULES, invented=True)
    assert counted(result, 2025) == {
        "no_covered_pay_before_arrival": (1, 2.0, 16_000.0)
    }
    assert counted(result, 2026) == {"no_pay_from_70": (1, 2.0, 0.0)}


def test_an_arrival_that_moved():
    """The table took pay of 2025 away, and now they came in 2024."""
    pay = pay_of(*AROUND_2026)
    rows = covered_rows(pay, TWO_ARRIVALS, RULES, invented=True).pay_years
    moved = TWO_ARRIVALS.assign(
        arrival_month=pd.array([month_index(2024, 1)] * 2, dtype="Int64")
    )
    refused("ARRIVAL_DISAGREES", payroll_people, rows, moved, 2025)
    paid_abroad = rows.assign(covered_most=5.0, covered_least=5.0)
    refused("BAD_PAY", payroll_people, paid_abroad, TWO_ARRIVALS, 2025)


# --- Born on 1 January -------------------------------------------------------


def new_year(born, drawn, weight=1.0):
    row = person(1, born, weight, month=1, day=1, birth_date_drawn=drawn)
    return people_of(row)


@pytest.mark.parametrize(
    ("born", "year", "drawn", "note"),
    [
        # Born on 1 January 1957, they reach 70 on 31 December 2026.
        (1957, 2026, False, "no_pay_from_70"),
        (1957, 2026, True, OUTSIDE),
        (1957, 2025, False, OUTSIDE),
        (1957, 2027, True, "no_pay_from_70"),
        # Born on 1 January 2011, they reach 15 on 31 December 2025.
        (2011, 2025, False, OUTSIDE),
        (2011, 2025, True, "under_15"),
        (2011, 2024, False, "under_15"),
    ],
)
def test_an_age_is_reached_the_day_before(born, year, drawn, note):
    people = new_year(born, drawn, 7)
    ask = {"invented": True}
    result = covered_rows(pay_of(unknown(1, year)), people, RULES, **ask)
    assert line(result.pay_years, 1, year)["labor_note"] == note
    found = counted(result, year).get("age_from_birth_year")
    if drawn:
        assert found[:2] == (1, 7.0) and pd.isna(found[2])
    else:
        assert found is None


def test_pay_in_the_year_of_reaching_15():
    pay = pay_of(paid(1, 2025, 5.0))
    ask = {"invented": True}
    covered_rows(pay, new_year(2011, False), RULES, **ask)
    refused("BAD_PAY", covered_rows, pay, new_year(2011, True), RULES, **ask)


@pytest.mark.parametrize("drawn", [False, True])
@pytest.mark.parametrize("gap", [1983, 2023])
def test_the_ages_of_the_rule_on_1_january(drawn, gap):
    """Born on 1 January 1962: 22 to 61 are 1983 to 2022, and not 1984 on."""
    pay = [paid(1, year, 40_000.0) for year in range(1977, 2025)]
    pay = [row for row in pay if row[1] != gap]
    pay.append(paid(1, 1976, 0.0))
    rows = average(careers(new_year(1962, drawn), *pay))
    if (gap == 1983) is drawn:
        assert rows == "pay_unknown"
    else:
        assert {row.pay for row in rows if row.year == gap} == {40_000}


def test_a_life_starts_in_the_year_of_birth():
    result = careers(new_year(1962, False), paid(1, 2023, 1.0))
    rows = result.career(1, 2023)
    assert rows[0].year == 1962
    assert [r.year for r in rows if r.note == "under_15"][-1] == 1975
    pay = pay_of(paid(1, 1961, 0.0))
    ask = {"invented": True}
    people = new_year(1962, False)
    refused("PAY_OUTSIDE_LIFE", covered_rows, pay, people, RULES, **ask)


def test_nobody_said_whether_a_birth_date_was_drawn():
    silent = SIX.drop(columns="birth_date_drawn")
    text = refused(
        *("WRONG_COLUMNS", covered_rows, pay_of(*SIX_PAY), silent, RULES),
        invented=True,
    )
    assert "birth_date_drawn" in text


@pytest.mark.parametrize(
    ("drawn", "reason"), [(False, "pay_unknown"), (True, None)]
)
def test_a_fit_needs_the_year_of_reaching_15(drawn, reason):
    """The past starts in 1977, and by the law's count 1976 is missing."""
    people = new_year(1962, drawn)
    career = level((35, 30_000))
    row, _ = fit(career, 21_800, people=people, year=2023)
    assert row.reason == reason
    # The record's year of 62 is the law's, also for a drawn day.
    refused("BAD_RECORD", fit, career, 21_800, people=people, year=2024)
    assert drawn is (row.factor == 2.0)


def test_ages_in_narrow_numbers():
    """np.int8 holds an age, and no year."""
    ages = map(np.int8, (22, 61))
    rule = CoverageRule(*ages, Fraction(4, 5), UnknownYears.OWN_MEAN, SOURCE)
    ask = {"rule": rule, "wage_index": FLAT, "claim_year": 2024}
    result = career_of(32)
    assert result.history_for_average(1, 2023, **ask) == average(result)


def test_what_the_average_refuses():
    result = career_of(32)
    zeros = CoverageRule(22, 61, Fraction(4, 5), UnknownYears.ZERO, SOURCE)
    ask = result.history_for_average
    more = {"wage_index": FLAT, "claim_year": 2024}
    refused("NOT_THE_OWN_MEAN", ask, 1, 2023, rule=zeros, **more)
    refused("COVERAGE_RULE_MISSING", ask, 1, 2023, rule=None, **more)
    refused("PAY_BEFORE_CLAIM_LEFT_OUT", ask, 1, 2022, rule=RULE, **more)
    for index in ({}, None):
        more["wage_index"] = index
        refused("WAGE_INDEX_MISSING", ask, 1, 2023, rule=RULE, **more)
    # No known year at the rule's ages: no mean, and no stop.
    any_share = CoverageRule(22, 61, Fraction(0), UnknownYears.OWN_MEAN, "x")
    more["wage_index"] = FLAT
    asked = career_of(0).history_for_average(1, 2023, rule=any_share, **more)
    assert asked == "pay_unknown"


# --- Fitting ----------------------------------------------------------------


def law_of(nawi, base):
    years = range(1937, 2025)
    return SSAParameters(
        nawi={year: nawi(year) for year in years},
        wage_base={year: base(year) for year in years},
        pia_factors=(0.9, 0.32, 0.15),
        fra_months_by_birth_year=[(1900, 792)],
        early_monthly_rates=(5 / 900, 5 / 1200),
        early_first_bracket_months=36,
        pe_us_revision="made up",
    )


FLAT_LAW = law_of(
    lambda year: 9_779.44 if year == 1977 else 54_330.22,
    lambda year: 84_000.0,
)


def growing(year):
    return 2_800 * 1.04 ** (year - 1951)


GROWING_LAW = law_of(growing, lambda year: 3 * growing(year))


def record(worker, eligibility_year, dimes, **more):
    row = {
        "worker_id": worker,
        "basis": "file",
        "kind": "retirement",
        "eligibility_year": eligibility_year,
        "eligibility_dimes": dimes,
        "aime": None,
        "first_month": month_index(2024, 11),
        "reduction_months": 0,
        "credit_months": 0,
        "first_disability_month": None,
        "insured": "fully",
    } | more
    return tuple(row.values())


def whole_past(number, born, pay, last=2024):
    """A row for each year from 15 on, 0 where ``pay`` has none."""
    return [
        paid(number, year, float(pay.get(year, 0.0)), "filled", "made up")
        for year in range(born + 15, last + 1)
    ]


BORN_1962 = people_of(person(1, 1962))


def fit(pay, dimes, *, people=BORN_1962, law=FLAT_LAW, year=2024, **more):
    born = int(people["birth_year"].iloc[0])
    result = fit_careers(
        pay_of(*whole_past(1, born, pay)),
        table("records", [record(1, year, dimes, **more)]),
        people,
        law,
    )
    check_rows("past_pay", result.past_pay)
    (row,) = result.fits.itertuples(index=False)
    return row, result.past_pay.set_index("year")


def level(*spells):
    pay = {}
    for years, dollars in spells:
        start = 1984 + len(pay)
        pay |= dict.fromkeys(range(start, start + years), dollars)
    return pay


@pytest.mark.parametrize(
    ("career", "dimes", "mean", "factor", "below"),
    [
        (level((35, 30_000)), 21_800, 5_000, 2.0, 0),
        (level((35, 30_000)), 13_801, 2_500, 1.0, 1),
        (level((20, 60_000), (15, 12_000)), 21_800, 5_000, 2.33334, 0),
        # 12,000.30 x 2.33328 is 28,000.059984, so a cent is rounded up.
        (level((20, 60_000), (15, 12_000.3)), 21_800, 5_000, 2.33328, 0),
    ],
)
def test_a_career_fitted_to_the_file(career, dimes, mean, factor, below):
    row, pay = fit(career, dimes)
    assert (row.person_id, row.average, row.factor) == (1, mean, factor)
    assert (row.below_dimes, row.reason) == (below, None)
    for year, before in career.items():
        after = pay.loc[year, "labor"]
        assert after == round(before * factor, 2)
        assert pay.loc[year, "labor_note"] == "fitted_to_the_files_benefit"
        assert pay.loc[year, "labor_origin"] == "filled"
    assert pay.loc[1983, "labor_note"] == "made up"
    assert pay.loc[2024, "labor_note"] == "made up"


def test_the_poor_years():
    _, pay = fit(level((20, 60_000), (15, 12_000)), 21_800)
    assert pay.loc[2010, "labor"] == 28_000.08


@pytest.mark.parametrize(
    ("career", "reason"),
    [
        (level((10, 60_000)), "career_too_short"),
        ({}, "no_pay_to_scale"),
        ({2024: 60_000}, "no_pay_to_scale"),
        (level((35, 10)), "factor_above_1000"),
    ],
)
def test_a_career_that_stays(career, reason):
    row, pay = fit(career, 21_800)
    assert row.reason == reason
    assert pd.isna(row.factor)
    assert row.average is pd.NA and row.below_dimes is pd.NA
    assert set(pay["labor_note"]) == {"made up"}
    assert pay["labor"].sum() == sum(career.values())


@pytest.mark.parametrize(
    ("dimes", "factor", "reason"),
    [(8, None, "average_is_zero"), (9, 0.0004, None)],
)
def test_no_career_is_scaled_to_nothing(dimes, factor, reason):
    """A dollar of average is worth 90 cents, and less gives no average."""
    career = level((35, 30_000))
    row, pay = fit(career, dimes)
    assert row.reason == reason
    if reason:
        assert pay["labor"].sum() == 35 * 30_000
    else:
        assert (row.average, row.factor) == (1, factor)
        assert pay["labor"].sum() == 35 * 12


def test_a_step_that_passes_over_the_average():
    """A step moves 2,400,000 by 24 dollars a year, so 2 a month."""
    career = level((35, 2_400_000))
    row, _ = fit(career, 9_000)
    assert (row.average, row.factor) == (1_000, 0.005)
    # 1,050.00 needs an average of 1,469, and no step gives an odd one.
    refused("AVERAGE_DISAGREES", fit, career, 10_500)


@pytest.mark.parametrize("gap", ["absent", "unknown"])
def test_a_gap_in_the_past(gap):
    rows = whole_past(1, 1962, level((35, 30_000)))
    at = 1980 - 1977
    rows[at : at + 1] = [] if gap == "absent" else [unknown(1, 1980)]
    result = fit_careers(
        *(pay_of(*rows), table("records", [record(1, 2024, 21_800)])),
        *(BORN_1962, FLAT_LAW),
    )
    assert list(result.fits["reason"]) == ["pay_unknown"]


def test_only_records_of_the_file_count():
    rows = pay_of(*whole_past(1, 1962, level((35, 30_000))))
    records = table("records", [record(1, 2024, 21_800, basis="career")])
    result = fit_careers(rows, records, BORN_1962, FLAT_LAW)
    assert len(result.fits) == 0
    pd.testing.assert_frame_equal(result.past_pay, rows)


DISABLED = people_of(person(1, 1980, month=1, day=2))
DISABLED_RECORD = {
    "kind": "disability",
    "aime": 2_100,
    "first_month": month_index(2022, 3),
    "first_disability_month": month_index(2022, 3),
}


def test_a_disabled_worker():
    pay = dict.fromkeys(range(2001, 2021), 21_000) | {2021: 9_000}
    row, after = fit(
        pay, 12_518, people=DISABLED, year=2021, **DISABLED_RECORD
    )
    assert (row.average, row.factor, row.below_dimes) == (2_100, 1.2, -2)
    assert after.loc[2020, "labor"] == 25_200
    # The disability began in October 2021, so that year doesn't count.
    assert after.loc[2021, "labor"] == 9_000


@pytest.mark.parametrize(
    ("award", "last"), [((2022, 5), 2020), ((2022, 6), 2021)]
)
def test_a_disability_begins_five_months_before(award, last):
    """Of an award in May 2022 the disability began in December 2021."""
    month = {"first_month": month_index(*award)}
    month["first_disability_month"] = month["first_month"]
    more = DISABLED_RECORD | month
    pay = dict.fromkeys(range(2001, 2024), 21_000)
    _, after = fit(pay, 12_518, people=DISABLED, year=last + 1, **more)
    fitted = after[after["labor_note"] == "fitted_to_the_files_benefit"]
    assert (fitted.index.min(), fitted.index.max()) == (2001, last)


def test_wages_that_grow():
    people = people_of(person(1, 1949, month=7))
    pay = {year: growing(year) / 2 for year in range(1971, 2011)}
    row, _ = fit(pay, 15_466, people=people, law=GROWING_LAW, year=2011)
    assert (row.average, row.factor) == (3_689, 3.24738)
    assert row.below_dimes == 2
    row, _ = fit(pay, 7_291, people=people, law=GROWING_LAW, year=2011)
    assert (row.average, row.below_dimes) == (1_135, 0)
    assert 0.999 < row.factor <= 1


@pytest.mark.parametrize(
    ("code", "change"),
    [
        ("BAD_RECORD", {"kind": "survivor"}),
        ("BAD_RECORD", {"dimes": -1}),
        ("BAD_RECORD", {"aime": -1}),
        ("BAD_RECORD", {"kind": "disability"}),
        ("BAD_RECORD", {"year": 2023}),
        ("AVERAGE_DISAGREES", {"aime": 5_100}),
        ("AVERAGE_DISAGREES", {"aime": 4_999}),
    ],
)
def test_a_wrong_record(code, change):
    change = {"dimes": 21_800} | change
    refused(code, fit, level((35, 30_000)), **change)


@pytest.mark.parametrize("pay_of_2024", [0.0, 21_000.0])
def test_a_record_of_the_file_that_starts_later(pay_of_2024):
    more = DISABLED_RECORD | {
        "first_month": month_index(2025, 8),
        "first_disability_month": month_index(2025, 8),
    }
    pay = dict.fromkeys(range(2001, 2024), 21_000) | {2024: pay_of_2024}
    ask = {"people": DISABLED, "year": 2025, **more}
    refused("BAD_RECORD", fit, pay, 12_518, **ask)
    later = {"first_month": month_index(2025, 1)}
    refused("BAD_RECORD", fit, level((35, 30_000)), 21_800, **later)


def test_a_benefit_before_62():
    """Born in 1965, they reach 62 in 2027, and the law here ends in 2024."""
    people = people_of(person(1, 1965))
    career = level((35, 30_000))
    refused("BAD_RECORD", fit, career, 21_800, people=people, year=2027)


def test_somebody_else_in_the_records():
    pay = pay_of(*whole_past(1, 1962, {}))
    records = table("records", [record(2, 2024, 21_800)])
    refused(
        "PERSON_NOT_LISTED", fit_careers, pay, records, BORN_1962, FLAT_LAW
    )


def test_a_law_without_an_index():
    law = law_of(FLAT_LAW.nawi.get, lambda year: 84_000.0)
    del law.nawi[1990]
    refused("LAW_INCOMPLETE", fit, {1995: 1.0}, 21_800, law=law)


@pytest.mark.parametrize("series", ["nawi", "wage_base"])
@pytest.mark.parametrize("value", [0.0, -1.0])
def test_a_law_with_an_amount_that_is_none(series, value):
    law = law_of(FLAT_LAW.nawi.get, lambda year: 84_000.0)
    getattr(law, series)[1990] = value
    # Neither career reaches the end, where the law is asked again.
    refused("LAW_INCOMPLETE", fit, level((35, 30_000)), 21_800, law=law)
    refused("LAW_INCOMPLETE", fit, level((10, 60_000)), 21_800, law=law)


def test_the_end_of_the_fit_is_asked_again(monkeypatch):
    monkeypatch.setattr(covered_pay, "earnings_aime", lambda *_: 4_999)
    text = refused("AVERAGE_DISAGREES", fit, level((35, 30_000)), 21_800)
    assert "4999" not in text and "5000" not in text


# --- Properties -------------------------------------------------------------


def drawn_people(count, seed):
    """People, and their pay of 2020 to 2026 with gaps of every kind."""
    draw = random.Random(seed)
    people, pay = [], []
    for number in range(count):
        born = draw.randrange(1930, 2021)
        death = None
        if draw.random() < 0.1:
            death = month_index(draw.randrange(2021, 2027), 7)
        weight = draw.randrange(1, 9_000) / 8
        people.append(person(number, born, weight, death_month=death))
        for year in range(2020, 2027):
            if death is not None and year >= death // 12:
                break
            kind = draw.choice(["pay", "pay", "zero", OUTSIDE, "lost"])
            if kind == "pay" and year - born >= 15:
                dollars = round(draw.uniform(0.01, 400_000), 3)
                pay.append(paid(number, year, dollars))
            elif kind in ("pay", "zero"):
                pay.append(paid(number, year, 0.0))
            else:
                pay.append(unknown(number, year, kind))
    return people_of(*people), pay_of(*pay)


@pytest.mark.parametrize("rules", [(), (WAGES,), RULES])
def test_nobody_gets_lost(rules):
    people, pay = drawn_people(500, 1)
    result = covered_rows(pay, people, rules, invented=True)
    weights = people.set_index("person_id")["weight"]
    for year in range(2020, 2027):
        answer = payroll_people(result.pay_years, people, year)
        rows = result.pay_years[result.pay_years["year"] == year]
        everybody = [*answer.answered, *answer.refused]
        ids = [int(row.person_id) for row in everybody]
        assert sorted(ids) == sorted(rows["person_id"])
        assert len(set(ids)) == len(ids)
        assert sum(row.weight for row in everybody) == sum(
            map(Fraction, weights[rows["person_id"]])
        )


def test_shuffled_rows_change_nothing():
    people, pay = drawn_people(500, 2)
    one = covered_rows(pay, people, RULES, invented=True)
    other = covered_rows(
        pay.sample(frac=1, random_state=3),
        people.sample(frac=1, random_state=4),
        RULES[::-1],
        invented=True,
    )
    pd.testing.assert_frame_equal(one.pay_years, other.pay_years)
    pd.testing.assert_frame_equal(one.counts, other.counts)
    mixed = one.pay_years.sample(frac=1, random_state=5)
    assert payroll_people(mixed, people, 2023) == payroll_people(
        one.pay_years, people, 2023
    )
    first, second = Careers(one.pay_years, people), Careers(mixed, people)
    for number in range(100):
        assert first.career(number, 2026) == second.career(number, 2026)


def test_drawn_arrivals():
    """Each row counts under one word or is a known 0, and none gets lost."""
    people, pay = drawn_people(400, 11)
    draw = random.Random(12)
    came = {}
    for row in people.itertuples():
        first = max(2018, row.birth_year + 1)
        last = 2026 if pd.isna(row.death_month) else row.death_month // 12
        if draw.random() < 0.5 and first < last:
            came[row.person_id] = draw.randrange(first, last)
    months = [came.get(number) for number in people["person_id"]]
    people = people.assign(
        arrival_month=pd.array(
            [year and month_index(year, 12) for year in months], dtype="Int64"
        ),
        entry_kind=[
            "immigrant_cohort" if year else "incumbent" for year in months
        ],
    )
    result = covered_rows(pay, people, RULES, invented=True)
    rows = result.pay_years
    given = pay.set_index(["person_id", "year"])["labor"]
    seen = 0
    for row in rows.itertuples():
        if row.year < came.get(row.person_id, 0):
            assert row.covered_least == row.covered_most == 0
            seen += 1
        elif given.get((row.person_id, row.year), 0) > 0:
            assert row.covered_least == round(row.covered_least, 2) > 0
    assert seen > 300
    zero = (rows["labor"] == 0) & rows["labor_note"].isna()
    words = result.counts[result.counts["word"] != "age_from_birth_year"]
    assert (
        words.groupby("year")["people"].sum()
        + zero.groupby(rows["year"]).sum()
        == rows.groupby("year").size()
    ).all()
    for year in range(2020, 2027):
        answer = payroll_people(rows, people, year)
        assert len(answer.answered) + len(answer.refused) == sum(
            rows["year"] == year
        )


def test_contributions_add_up_from_the_pay_alone():
    people, pay = drawn_people(500, 6)
    result = covered_rows(pay, people, RULES, invented=True)
    weights = dict(zip(people["person_id"], people["weight"], strict=True))
    years = dict.fromkeys(range(2020, 2027), Fraction(0))
    for row in pay.itertuples():
        if row.labor > 0:
            cents = int(Fraction(repr(row.labor)) * 100 + Fraction(1, 2))
            years[row.year] += Fraction(weights[row.person_id]) * min(
                cents, 184_500_00
            )
    answered = [
        person_year(paid_year)
        for year in years
        for paid_year in payroll_people(
            result.pay_years, people, year
        ).answered
    ]
    found = build_annual_payroll(answered, dict.fromkeys(years, PARAMETERS))
    assert {row.year: row.total_contributions for row in found} == {
        year: cents * Fraction(124, 1000) for year, cents in years.items()
    }


def test_drawn_fits():
    draw = random.Random(7)
    people, pay, records = [], [], []
    for number in range(500):
        born = draw.randrange(1940, 1963)
        disabled = draw.random() < 0.3
        if disabled:
            born = draw.randrange(1965, 1990)
        people.append(person(number, born))
        years = [
            year
            for year in range(born + 22, 2024)
            if draw.random() < draw.choice([0.5, 0.95])
        ]
        level_ = draw.uniform(0.05, 2.5)
        pay += whole_past(
            number,
            born,
            {y: growing(y) * level_ * draw.uniform(0.5, 1.5) for y in years},
        )
        if disabled:
            award = month_index(draw.randrange(born + 30, 2025), 3)
            onset = (award - 5) // 12
            points = (
                np.floor(180 * growing(onset - 2) / growing(1977) + 0.5),
                np.floor(1085 * growing(onset - 2) / growing(1977) + 0.5),
            )
            mean = draw.randrange(100, 4_000)
            more = {
                "kind": "disability",
                "aime": mean,
                "first_disability_month": award,
            }
            dimes = _dimes(mean, points) - draw.randrange(0, 9)
            records.append(record(number, onset, dimes, **more))
        else:
            dimes = draw.randrange(500, 26_000)
            records.append(record(number, born + 62, dimes))
    people, pay = people_of(*people), pay_of(*pay)
    records = table("records", records)
    result = fit_careers(pay, records, people, GROWING_LAW)
    fits = result.fits
    assert list(fits["person_id"]) == list(range(500))
    fitted = fits[fits["reason"].isna()]
    assert len(fitted) > 300
    disabled = fitted["person_id"].map(
        records.set_index("worker_id")["first_disability_month"].notna()
    )
    assert fitted[~disabled]["below_dimes"].between(0, 8).all()
    assert fitted[disabled]["below_dimes"].between(-8, 0).all()

    again = fit_careers(result.past_pay, records, people, GROWING_LAW)
    pd.testing.assert_series_equal(again.fits["average"], fits["average"])
    mixed = fit_careers(
        pay.sample(frac=1, random_state=8),
        records.sample(frac=1, random_state=9),
        people.sample(frac=1, random_state=10),
        GROWING_LAW,
    )
    pd.testing.assert_frame_equal(mixed.past_pay, result.past_pay)
    pd.testing.assert_frame_equal(mixed.fits, fits)


def _dimes(mean, points):
    first, second = map(int, points)
    tenths = (
        90 * min(mean, first)
        + 32 * max(0, min(mean, second) - first)
        + 15 * max(0, mean - second)
    )
    return tenths // 10
