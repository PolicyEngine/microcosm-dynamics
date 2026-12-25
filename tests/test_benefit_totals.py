"""Counts and payments by benefit type, on invented families.

The families are priced by ``track_b.gross_benefits`` for December 2030.
Table 20 of SSA's 2007 report on disabled workers is the one published
table: its men's and women's averages have to give its average for all.
"""

from __future__ import annotations

import gzip
import html
import json
import re
from dataclasses import FrozenInstanceError, replace
from decimal import Decimal
from fractions import Fraction as F
from pathlib import Path

import numpy as np
import pytest

from populace_dynamics import benefit_totals as bt
from populace_dynamics.track_b import gross_benefits as g
from tests.track_b_gross_benefit_support import ssa_params

PARAMS = ssa_params()
YEAR = 2030
MONTH = g.YearMonth(YEAR, 12)
DI_ASR = Path(__file__).parents[1] / "data" / "external" / "di_asr_2008"
OLD_AGE = g.OwnBenefitKind.OLD_AGE
DISABILITY = g.OwnBenefitKind.DISABILITY
BOTH_SOURCES = {"retired_worker": "Note 1", "disabled_worker": "Note 2"}


# ----------------------------------------------------------------------
# Invented families
# ----------------------------------------------------------------------
def own(pia, kind=OLD_AGE, **more):
    return g.OwnBenefit(kind, F(pia), **more)


def dime(amount):
    return F(int(amount * 10), 10)


def retired(person, pia, maximum=None, *members, **more):
    maximum = dime(F(pia) * 7 / 4) if maximum is None else F(maximum)
    state = g.RecordState(
        g.FamilyKind.RETIREMENT, F(pia), maximum, worker=own(pia, **more)
    )
    return g.HouseholdRecord(person, state, members)


def disabled(person, pia, maximum=None, *members, birth_year=None):
    state = g.RecordState(
        g.FamilyKind.DISABILITY,
        F(pia),
        dime(F(pia) * 3 / 2) if maximum is None else F(maximum),
        worker_birth_year=birth_year,
    )
    return g.HouseholdRecord(person, state, members)


def dead(person, pia, maximum, *members):
    state = g.RecordState(
        g.FamilyKind.SURVIVOR,
        F(pia),
        F(maximum),
        widow_drc_savings_clause=False,
        insured_at_death=g.InsuredAtDeath.FULLY,
    )
    return g.HouseholdRecord(person, state, members)


def not_entitled(person, pia, *members):
    state = g.RecordState(
        g.FamilyKind.RETIREMENT,
        F(pia),
        dime(F(pia) * 7 / 4),
        conditions={g.RecordCondition.WORKER_NOT_ENTITLED},
    )
    return g.HouseholdRecord(person, state, members)


def child(person, own_benefit=None):
    return g.Beneficiary(person, g.Role.CHILD, own_benefit=own_benefit)


def counted(records):
    """Everybody on the records but the dead and the not entitled."""
    people = set()
    for record in records:
        state = record.state
        if state.kind is not g.FamilyKind.SURVIVOR and (
            g.RecordCondition.WORKER_NOT_ENTITLED not in state.conditions
        ):
            people.add(record.worker_id)
        people |= {member.beneficiary_id for member in record.beneficiaries}
    return people


def family(
    weight,
    *records,
    weights=None,
    withheld=None,
    key=None,
    month=MONTH,
    deductions=None,
    work=None,
    households=None,
):
    """Price the records; own benefits without an entry have 0 withheld.

    Everybody counted has ``weight``, unless ``weights`` is given.
    """
    by_id = {f"record of {r.worker_id}": r for r in records}

    def compute():
        if deductions is None and work is None:
            return g.household_benefits(
                by_id, payment_month=month, params=PARAMS
            )
        return g.household_benefits_after_deductions(
            by_id,
            payment_month=month,
            params=PARAMS,
            deductions=deductions or {},
            households=households or {},
            worker_deductions=work,
        )

    outcome = g.evaluate_family(key or records[0].worker_id, weight, compute)
    amounts = {}
    if outcome.supported:
        for record in records:
            state = record.state
            if state.kind is not g.FamilyKind.SURVIVOR and (
                g.RecordCondition.WORKER_NOT_ENTITLED not in state.conditions
            ):
                amounts[record.worker_id] = F(0)
            for member in record.beneficiaries:
                if member.own_benefit is not None:
                    amounts[member.beneficiary_id] = F(0)
    amounts.update({k: F(v) for k, v in (withheld or {}).items()})
    if weights is None:
        weights = dict.fromkeys(counted(records), weight)
    return bt.FamilyDecember(by_id, outcome, amounts, weights)


def family_a(**more):
    wen = g.Beneficiary(
        "Wen", g.Role.SPOUSE, own_benefit=own(600), own_benefit_first=True
    )
    return family(
        3, retired("Hal", 2000, 3500, wen), retired("Wen", 600, 900), **more
    )


def family_b():
    return family(2, disabled("Dee", 1200, 1800, child("Dan")))


def family_c():
    widow = g.Beneficiary("Wim", g.Role.WIDOW, child_in_care="Cleo")
    return family(4, dead("Sam", 1000, 1800, widow, child("Cleo")))


def family_d():
    return family(
        5,
        retired("Pat", 1000, 1750, child("Kim")),
        retired("Quin", 1400, 2450, child("Kim")),
    )


def family_e():
    return family(1, retired("Eve", 1500), withheld={"Eve": 1500})


def family_f():
    return family(2, retired("Fay", 1500), withheld={"Fay": 400})


def all_families():
    return [
        family_a(),
        family_b(),
        family_c(),
        family_d(),
        family_e(),
        family_f(),
    ]


def december(families, refused=(), year=YEAR):
    return bt.december_people(families, refused, year=year, params=PARAMS)


def by_person(people):
    return {person.person_id: person for person in people}


def published(**changes):
    values = dict(
        title="An invented table",
        source="Invented for this test",
        year=YEAR,
        number_unit=1,
        money_unit=1000,
        rows=(
            bt.PublishedRow(
                "Retired workers",
                bt.TABLE_5A4["Retired workers"],
                number=8,
                monthly=12,
                average=Decimal("1500.00"),
            ),
            bt.PublishedRow("Children", bt.TABLE_5A4["Children"]),
        ),
        two_benefits=BOTH_SOURCES,
        partly_withheld=(False, "Note 3"),
    )
    values.update(changes)
    return bt.PublishedTable(**values)


def compare(people, table, not_in_run=None):
    result = bt.compare_with_published(
        bt.december_totals(people), table, not_in_run=not_in_run or {}
    )
    return {tuple(row.cell): row for row in result.rows}


def values(cells, label):
    return tuple(
        cells[label, measure].value
        for measure in ("people", "monthly_dollars", "average")
    )


def total(lines, status):
    return sum((x.people for x in lines if x.status == status), F(0))


# ----------------------------------------------------------------------
# The worked cases
# ----------------------------------------------------------------------
def test_lines():
    lines = bt.december_totals(december(all_families()))
    paid = [line for line in lines if line.status == "paid"]
    assert sum(line.people for line in paid) == 18
    assert sum(x.own_dollars + x.second_dollars for x in paid) == 19_600
    found = {
        (x.beneficiary_type, x.second_type): (
            x.rows,
            x.people,
            x.own_dollars,
            x.second_dollars,
        )
        for x in paid
    }
    assert found == {
        ("retired_worker", None): (1, 3, 6000, 0),
        ("retired_worker", "spouse_of_retired_worker"): (1, 3, 1800, 1200),
        ("disabled_worker", None): (1, 2, 2400, 0),
        ("child_of_disabled_worker", None): (1, 2, 0, 1200),
        ("widow_or_widower", None): (1, 4, 0, 4000),
        ("child_of_deceased_worker", None): (1, 4, 0, 3000),
    }
    wen = by_person(december([family_a()]))["Wen"]
    assert (wen.own_dollars, wen.second_dollars) == (600, 400)
    assert all(type(x.own_dollars) is F for x in paid)
    assert lines == tuple(
        sorted(
            lines,
            key=lambda x: (
                x.year,
                x.status,
                x.beneficiary_type,
                x.second_type or "",
                x.reason or "",
            ),
        )
    )


def test_husband_and_wife_have_their_own_weights():
    people = december([family_a(weights={"Hal": 100, "Wen": 80})])
    lines = {line.second_type: line for line in bt.december_totals(people)}
    his, hers = lines[None], lines["spouse_of_retired_worker"]
    assert (his.people, his.own_dollars, his.second_dollars) == (
        100,
        200_000,
        0,
    )
    assert (hers.people, hers.own_dollars, hers.second_dollars) == (
        80,
        48_000,
        32_000,
    )


def test_people_of_a_refused_family_have_their_own_weights():
    pat = retired("Pat", 1000, 1750, child("Kim"))
    quin = retired("Quin", 1400, 2450, child("Kim"))
    weights = {"Pat": 5, "Quin": F(7, 2), "Kim": 0}
    priced = family(1, pat, quin, weights=weights)
    assert not priced.outcome.supported
    people = december([priced])
    assert {p.person_id: p.weight for p in people} == weights
    with pytest.raises(bt.InvalidInputError, match="Kim"):
        family(1, pat, quin, weights={"Pat": 5, "Quin": 3})


def test_a_refused_role_keeps_its_own_weight(monkeypatch):
    types = {k: v for k, v in bt._ROLE_TYPES.items() if k != g.Role.CHILD}
    monkeypatch.setattr(bt, "_ROLE_TYPES", types)
    people = december(
        [
            family(
                1,
                disabled("Dee", 1200, 1800, child("Dan")),
                weights={"Dee": 2, "Dan": 9},
            )
        ]
    )
    dan = by_person(people)["Dan"]
    assert (dan.reason, dan.weight) == ("role_without_type", 9)


def test_weights_name_exactly_the_people_who_count():
    # Sam is dead, and Ned isn't entitled: they don't count.
    widow = g.Beneficiary("Wim", g.Role.WIDOW)
    sam = dead("Sam", 1000, 1800, widow)
    dot = g.Beneficiary(
        "Dot",
        g.Role.DIVORCED_SPOUSE,
        child_in_care=False,
        first_entitlement_child_in_care=False,
    )
    ned = not_entitled("Ned", 1000, dot)
    family(1, sam, weights={"Wim": 1})
    family(1, ned, weights={"Dot": 1})
    with pytest.raises(bt.InvalidInputError, match="Wen") as caught:
        family_a(weights={"Hal": 100})
    assert "Hal" not in str(caught.value)
    for records, weights, name in (
        ([sam], {"Wim": 1, "Sam": 1}, "Sam"),
        ([ned], {"Dot": 1, "Ned": 1}, "Ned"),
        ([sam], {}, "Wim"),
    ):
        with pytest.raises(bt.InvalidInputError, match=name):
            family(1, *records, weights=weights)
    for weights in (
        {"Wim": -1},
        {"Wim": "1"},
        {"Wim": None},
        {"Wim": float("nan")},
        [("Wim", 1)],
    ):
        with pytest.raises(bt.InvalidInputError):
            family(1, sam, weights=weights)
    priced = family_b()
    with pytest.raises(TypeError, match="weights"):
        bt.FamilyDecember(priced.records, priced.outcome, priced.own_withheld)


def test_everybody_counts():
    people = december(all_families())
    lines = bt.december_totals(people)
    assert sum(line.people for line in lines) == 36
    assert "Sam" not in by_person(people)
    refused = {
        x.beneficiary_type: (x.people, x.reason, x.own_dollars)
        for x in lines
        if x.status == "refused"
    }
    assert refused == {
        "retired_worker": (10, "combined_family_maximum", None),
        "child_of_retired_worker": (5, "combined_family_maximum", None),
    }
    assert total(lines, "partly_withheld") == 2
    assert total(lines, "nothing_paid") == 1
    fay = by_person(people)["Fay"]
    assert (fay.status, fay.own_dollars) == ("partly_withheld", 1100)

    unsettled = bt.RefusedPerson("Una", 4, "not_known", "insured_status")
    people = december(all_families(), [unsettled])
    assert sum(x.people for x in bt.december_totals(people)) == 40
    cells = compare(people, published())
    retired_row = cells["Retired workers", "people"]
    assert (retired_row.refused_people, retired_row.refused_share) == (
        14,
        F(7, 11),
    )
    assert cells["Children", "people"].refused_share == F(3, 5)


def test_published_rows():
    people = december(all_families())
    cells = compare(people, published())
    assert values(cells, "Retired workers") == (6, 9000, 1500)
    assert [
        cells["Retired workers", measure].ratio
        for measure in ("people", "monthly_dollars", "average")
    ] == [F(3, 4), F(3, 4), 1]
    row = cells["Retired workers", "average"]
    assert (row.refused_share, row.refused_people) == (F(5, 9), 10)
    assert (row.two_benefit_people, row.partly_withheld_people) == (3, 2)
    assert values(cells, "Children") == (6, 4200, 700)
    children = cells["Children", "people"]
    assert children.refused_share == F(5, 11)
    assert (children.reference, children.ratio) == (None, None)

    counted = compare(people, published(partly_withheld=(True, "Note 3")))
    assert values(counted, "Retired workers") == (8, 11_200, 1400)

    unstated = compare(people, published(partly_withheld=None))
    assert values(unstated, "Retired workers") == (None, None, None)
    assert unstated["Retired workers", "people"].reason == (
        "partly_withheld_not_stated"
    )
    assert values(unstated, "Children") == (6, 4200, 700)

    with pytest.raises(bt.PublishedTableError, match="1 percent"):
        compare(people, published(money_unit=1))


def test_unstated_rule():
    everybody = frozenset().union(*bt.TABLE_5A4.values())
    table = published(
        two_benefits={"retired_worker": None, "disabled_worker": "Note 2"},
        rows=(
            *(
                bt.PublishedRow(label, bt.TABLE_5A4[label])
                for label in ("Retired workers", "Wives and husbands")
            ),
            bt.PublishedRow("Everybody", everybody),
        ),
    )
    cells = compare(december(all_families()), table)
    for label in ("Retired workers", "Wives and husbands"):
        assert values(cells, label) == (None, None, None)
        for measure in ("people", "monthly_dollars", "average"):
            row = cells[label, measure]
            assert row.reason == "two_benefits_not_stated"
            assert row.two_benefit_people == 3
    assert values(cells, "Everybody")[:2] == (18, 19_600)
    assert cells["Everybody", "people"].two_benefit_people == 3


def test_disability_ends():
    # Full retirement age is 804 months for both cohorts. In 2030 the
    # cohort of 1963 is 67 and the cohort of 1964 is 66.
    young = family(1, disabled("Ada", 1000, birth_year=1964))
    assert by_person(december([young]))["Ada"].status == "paid"
    old = family(1, disabled("Ada", 1000, birth_year=1963))
    with pytest.raises(bt.DisabilityPastRetirementAgeError, match="Ada"):
        december([old])


def test_disability_ends_at_an_age_with_months():
    # Born 1958: 800 months, 66 years and 8 months. In December 2024 the
    # cohort is 66, which is 792 months, and a year later it is 67.
    for year, over in ((2024, False), (2025, True)):
        priced = family(
            1,
            disabled("Ada", 1000, birth_year=1958),
            month=g.YearMonth(year, 12),
        )
        if over:
            with pytest.raises(bt.DisabilityPastRetirementAgeError):
                december([priced], year=year)
        else:
            (ada,) = december([priced], year=year)
            assert (ada.status, ada.own_dollars) == ("paid", 1000)


def test_table_20():
    tables = json.loads((DI_ASR / "tables.json").read_text(encoding="utf-8"))
    stock = tables["asr"]["2007"]["stock_workers_december"]["totals"]
    raw = gzip.decompress(
        (DI_ASR / "raw/asr2007_table20.html.gz").read_bytes()
    )
    text = re.sub(r"<[^>]+>", " ", raw.decode("utf-8", errors="replace"))
    text = re.sub(r"\s+", " ", html.unescape(text))
    note = (
        "includes secondary benefit amounts for some beneficiaries who are "
        "dually entitled"
    )
    assert note in text
    for printed in ("7,098,723", "1,004.00", "1,125.90", "865.60"):
        assert printed in text

    month = g.YearMonth(2007, 12)
    people = december(
        [
            family(stock["male"], disabled("Man", "1125.9"), month=month),
            family(stock["female"], disabled("Woman", "865.6"), month=month),
        ],
        year=2007,
    )
    table = bt.PublishedTable(
        title="Disabled workers, December 2007",
        source="Annual Statistical Report on the SSDI Program, Table 20",
        year=2007,
        number_unit=1,
        money_unit=1,
        rows=(
            bt.PublishedRow(
                "Disabled workers",
                bt.TABLE_5A4["Disabled workers"],
                number=7_098_723,
                average=Decimal("1004.00"),
            ),
        ),
        two_benefits={"retired_worker": None, "disabled_worker": note},
        partly_withheld=None,
    )
    cells = compare(people, table)
    count, dollars, average = values(cells, "Disabled workers")
    assert count == 7_098_723
    assert abs(average - 1004) <= F(1, 10)
    assert round(float(average), 2) == 1003.98
    assert dollars == count * average
    assert cells["Disabled workers", "monthly_dollars"].reference == (
        7_098_723 * 1004
    )


# ----------------------------------------------------------------------
# Types
# ----------------------------------------------------------------------
@pytest.mark.parametrize(
    ("role", "more", "expected"),
    [
        (g.Role.SPOUSE, {}, "spouse_of_{}_worker"),
        (g.Role.SPOUSE_CHILD_IN_CARE, {}, "spouse_of_{}_worker"),
        (
            g.Role.DIVORCED_SPOUSE,
            {"child_in_care": False, "first_entitlement_child_in_care": False},
            "spouse_of_{}_worker",
        ),
        (g.Role.CHILD, {}, "child_of_{}_worker"),
    ],
)
@pytest.mark.parametrize("record", [retired, disabled])
def test_types_on_a_living_workers_record(role, more, expected, record):
    member = g.Beneficiary("Aux", role, **more)
    priced = family(1, record("Wes", 1000, 1500, member))
    people = by_person(december([priced]))
    assert people["Aux"].beneficiary_type == expected.format(record.__name__)
    assert people["Aux"].second_type is None
    assert (people["Aux"].own_dollars, people["Aux"].second_dollars) == (
        0,
        500,
    )
    assert people["Wes"].beneficiary_type == f"{record.__name__}_worker"


@pytest.mark.parametrize(
    ("role", "expected", "dollars"),
    [
        (g.Role.WIDOW, "widow_or_widower", 1000),
        (g.Role.SURVIVING_DIVORCED_SPOUSE, "widow_or_widower", 1000),
        (g.Role.DISABLED_WIDOW, "widow_or_widower", 715),
        (
            g.Role.DISABLED_SURVIVING_DIVORCED_SPOUSE,
            "widow_or_widower",
            715,
        ),
        (g.Role.MOTHER_FATHER, "mother_or_father", 750),
        (g.Role.PARENT, "parent", 825),
        (g.Role.CHILD, "child_of_deceased_worker", 750),
    ],
)
def test_types_on_a_dead_workers_record(role, expected, dollars):
    priced = family(1, dead("Sam", 1000, 1800, g.Beneficiary("Sur", role)))
    (person,) = december([priced])
    assert (person.person_id, person.beneficiary_type) == ("Sur", expected)
    assert (person.status, person.second_dollars) == ("paid", dollars)


def test_a_role_outside_the_table_is_refused_alone(monkeypatch):
    role = g.Role.DISABLED_SURVIVING_DIVORCED_SPOUSE
    types = {k: v for k, v in bt._ROLE_TYPES.items() if k is not role}
    member = g.Beneficiary("Sue", role, child_in_care=False)
    priced = family(2, dead("Sam", 1000, 1800, member, child("Cy")))
    with monkeypatch.context() as patch:
        patch.setattr(bt, "_ROLE_TYPES", types)
        people = by_person(december([priced]))
    sue = people["Sue"]
    assert (sue.status, sue.reason) == ("refused", "role_without_type")
    assert (sue.weight, people["Cy"].weight) == (2, 2)
    assert (sue.beneficiary_type, sue.second_type) == ("not_known", None)
    assert (sue.own_dollars, sue.second_dollars) == (None, None)
    assert (people["Cy"].status, people["Cy"].second_dollars) == ("paid", 750)

    # With an own benefit the whole family is refused, for its own reason.
    dual = g.Beneficiary("Sue", role, own_benefit=own(300, DISABILITY))
    refused = family(2, dead("Sam", 1000, 1800, dual, child("Cy")))
    assert refused.outcome.supported is False
    people = by_person(december([refused]))
    sue = people["Sue"]
    assert (sue.beneficiary_type, sue.second_type) == (
        "disabled_worker",
        "widow_or_widower",
    )
    assert people["Cy"].beneficiary_type == "child_of_deceased_worker"
    assert {x.reason for x in people.values()} == {"dual_entitlement_sequence"}


def test_an_own_benefit_from_a_record_that_is_not_there():
    member = child("Kit", own(300, DISABILITY))
    kit = by_person(december([family(1, disabled("Dee", 1200, 1800, member))]))
    kit = kit["Kit"]
    assert (kit.beneficiary_type, kit.second_type) == (
        "disabled_worker",
        "child_of_disabled_worker",
    )
    assert (kit.own_dollars, kit.second_dollars) == (300, 300)


def test_an_own_benefit_claimed_late_or_early():
    # Born 1960, full retirement age 67. 402(w): two thirds of 1 percent
    # for each of 36 months to 70. 402(q)(1): five ninths of 1 percent
    # for each of 36 months before 67.
    late = retired("Lou", 1000, birth_year=1960, delayed_credit_months=36)
    early = retired("Ren", 1000, birth_year=1960, reduction_months=36)
    people = by_person(december([family(1, late), family(1, early)]))
    assert people["Lou"].own_dollars == 1240
    assert people["Ren"].own_dollars == 800


def test_a_second_benefit_that_is_not_due_has_no_type():
    # 402(b)(1)(D): an own PIA of half the worker's or more ends it.
    wen = g.Beneficiary(
        "Wen", g.Role.SPOUSE, own_benefit=own(1000), own_benefit_first=True
    )
    priced = family(1, retired("Hal", 2000, 3500, wen), retired("Wen", 1000))
    wen = by_person(december([priced]))["Wen"]
    assert (wen.beneficiary_type, wen.second_type) == ("retired_worker", None)
    assert (wen.own_dollars, wen.second_dollars) == (1000, 0)


def test_an_own_benefit_of_zero_leaves_the_roles_type():
    priced = family(1, disabled("Dee", 1200, 1800, child("Kit", own(0))))
    kit = by_person(december([priced]))["Kit"]
    assert (kit.beneficiary_type, kit.second_type) == (
        "child_of_disabled_worker",
        None,
    )
    assert (kit.status, kit.second_dollars) == ("paid", 600)
    alone = by_person(december([family(1, retired("Zoe", 0))]))["Zoe"]
    assert (alone.status, alone.beneficiary_type) == (
        "nothing_paid",
        "retired_worker",
    )


def test_a_worker_who_is_not_entitled_is_nobody():
    member = g.Beneficiary(
        "Dot",
        g.Role.DIVORCED_SPOUSE,
        child_in_care=False,
        first_entitlement_child_in_care=False,
    )
    (dot,) = december([family(1, not_entitled("Ned", 1000, member))])
    assert (dot.person_id, dot.beneficiary_type, dot.second_dollars) == (
        "Dot",
        "spouse_of_retired_worker",
        500,
    )


# ----------------------------------------------------------------------
# What is withheld
# ----------------------------------------------------------------------
def test_deductions_from_the_other_benefit():
    event = g.BenefitDeduction(
        g.DeductionReason.OWN_EARNINGS_TEST, payable=F(100)
    )
    everything = g.BenefitDeduction(g.DeductionReason.OWN_EARNINGS_TEST)
    record = disabled("Dee", 1200, 2400, child("Kay"), child("Kit"))
    part = by_person(december([family(1, record, deductions={"Kit": event})]))
    assert (part["Kit"].status, part["Kit"].second_dollars) == (
        "partly_withheld",
        100,
    )
    assert part["Kay"].status == part["Dee"].status == "paid"
    whole = by_person(
        december([family(1, record, deductions={"Kit": everything})])
    )
    assert (whole["Kit"].status, whole["Kit"].second_dollars) == (
        "nothing_paid",
        0,
    )
    assert whole["Kit"].beneficiary_type == "child_of_disabled_worker"


def test_a_workers_charge_cuts_the_familys_benefit():
    record = retired("Hal", 2000, 3500, child("Kay"))
    priced = family(1, record, work={"Kay": F(50)}, withheld={"Hal": 100})
    people = by_person(december([priced]))
    assert (people["Kay"].status, people["Kay"].second_dollars) == (
        "partly_withheld",
        950,
    )
    assert (people["Hal"].status, people["Hal"].own_dollars) == (
        "partly_withheld",
        1900,
    )


def test_a_reserve_counts_where_the_maximum_is_shared_again():
    # The family maximum binds and Kit's deduction shares it out again, so
    # Kay's charge stands in ``reserved_work_deduction`` alone.
    record = retired("Hal", 2000, 3500, child("Kay"), child("Kit"))
    event = g.BenefitDeduction(g.DeductionReason.OWN_EARNINGS_TEST)
    priced = family(1, record, deductions={"Kit": event}, work={"Kay": F(50)})
    rows = priced.outcome.benefits.records["record of Hal"].by_id()
    assert (rows["Kay"].deduction, rows["Kay"].reserved_work_deduction) == (
        0,
        50,
    )
    kay = by_person(december([priced]))["Kay"]
    assert kay.status == "partly_withheld"
    assert kay.second_dollars == rows["Kay"].auxiliary_payable


def test_both_types_stay_when_everything_is_withheld():
    wen = g.Beneficiary(
        "Wen", g.Role.SPOUSE, own_benefit=own(600), own_benefit_first=True
    )
    event = g.BenefitDeduction(g.DeductionReason.OWN_EARNINGS_TEST)
    priced = family(
        3,
        retired("Hal", 2000, 3500, wen),
        retired("Wen", 600, 900),
        withheld={"Wen": 600},
        deductions={"Wen": event},
    )
    people = december([priced])
    wen = by_person(people)["Wen"]
    assert (wen.status, wen.beneficiary_type, wen.second_type) == (
        "nothing_paid",
        "retired_worker",
        "spouse_of_retired_worker",
    )
    assert (wen.own_dollars, wen.second_dollars) == (0, 0)
    # Nobody is paid two benefits, so no rule about them is needed.
    unstated = {"retired_worker": None, "disabled_worker": None}
    cells = compare(people, published(two_benefits=unstated))
    assert values(cells, "Retired workers") == (3, 6000, 2000)
    row = cells["Retired workers", "people"]
    assert (row.two_benefit_people, row.spouse_or_survivor) == (3, False)


# ----------------------------------------------------------------------
# Refused people
# ----------------------------------------------------------------------
def test_refused_types_as_declared():
    mixed = family(
        1,
        retired("Pat", 1000, 1750, child("Kim", own(100, DISABILITY))),
        dead("Sam", 1000, 1800, child("Kim", own(100, DISABILITY))),
    )
    assert mixed.outcome.supported is False
    people = by_person(december([mixed]))
    assert set(people) == {"Pat", "Kim"}
    kim = people["Kim"]
    assert (kim.beneficiary_type, kim.second_type) == (
        "disabled_worker",
        "not_known",
    )
    # Nobody knows whether both of Kim's benefits are due.
    row = bt.PublishedRow("Disabled workers", {"disabled_worker"})
    cells = compare(people.values(), published(rows=(row,)))
    cell = cells["Disabled workers", "people"]
    assert (cell.refused_people, cell.two_benefit_people) == (1, 0)
    plain = family(
        1,
        retired("Pat", 1000, 1750, child("Kim")),
        disabled("Dee", 1000, 1500, child("Kim")),
    )
    kim = by_person(december([plain]))["Kim"]
    assert (kim.beneficiary_type, kim.second_type) == ("not_known", None)
    assert kim.reason == "combined_family_maximum"


def test_only_refusals_and_nobody():
    refused = [bt.RefusedPerson("Una", 4, "parent", "insured_status")]
    table = published(
        rows=(
            bt.PublishedRow("Parents", {"parent"}, number=0, monthly=0),
            bt.PublishedRow("Children", bt.TABLE_5A4["Children"]),
        )
    )
    cells = compare(december([], refused), table)
    parents = cells["Parents", "people"]
    assert values(cells, "Parents") == (None, None, None)
    assert (parents.reason, parents.refused_share) == ("only_refusals", 1)
    assert values(cells, "Children") == (0, 0, None)
    assert cells["Children", "people"].reason is None
    assert cells["Children", "average"].reason == "no_people"
    assert cells["Children", "average"].refused_share is None
    # A reference of 0 gives no ratio.
    nobody = compare(december([]), table)["Parents", "people"]
    assert (nobody.value, nobody.reference, nobody.ratio) == (0, 0, None)


def test_first_reason_that_fits():
    people = december([family_a(), family_f()])
    table = published(
        two_benefits={"retired_worker": None, "disabled_worker": None},
        partly_withheld=None,
    )
    reason = compare(people, table)["Retired workers", "people"].reason
    assert reason == "partly_withheld_not_stated"
    left_out = replace(table, partly_withheld=(False, "Note 3"))
    reason = compare(people, left_out)["Retired workers", "people"].reason
    assert reason == "two_benefits_not_stated"


def test_two_benefits_of_people_who_are_left_out():
    wen = g.Beneficiary(
        "Wen", g.Role.SPOUSE, own_benefit=own(600), own_benefit_first=True
    )
    people = december(
        [
            family(
                3,
                retired("Hal", 2000, 3500, wen),
                retired("Wen", 600, 900),
                withheld={"Wen": 100},
            )
        ]
    )
    rows = tuple(
        bt.PublishedRow(label, bt.TABLE_5A4[label])
        for label in ("Wives and husbands", "Retired workers")
    )
    unstated = {"retired_worker": None, "disabled_worker": None}
    for partly, expected in (
        ((False, "Note 3"), None),
        ((True, "Note 3"), "two_benefits_not_stated"),
        (None, "two_benefits_not_stated"),
    ):
        table = published(
            rows=rows, two_benefits=unstated, partly_withheld=partly
        )
        cells = compare(people, table)
        row = cells["Wives and husbands", "people"]
        assert row.reason == expected
        assert row.value == (0 if expected is None else None)
        assert (row.two_benefit_people, row.partly_withheld_people) == (3, 0)
        # Wen's wife's benefit is in the row's money, or left out with her.
        own_row = cells["Retired workers", "people"]
        assert own_row.spouse_or_survivor is (partly != (False, "Note 3"))


def test_each_worker_type_has_its_own_source():
    member = child("Kit", own(300, DISABILITY))
    people = december([family(1, disabled("Dee", 1200, 1800, member))])
    row = bt.PublishedRow("Disabled workers", {"disabled_worker"})
    for sources, expected in (
        (("Note 1", None), (None, "two_benefits_not_stated")),
        ((None, "Note 2"), (2, None)),
    ):
        table = published(
            rows=(row,),
            two_benefits=dict(zip(BOTH_SOURCES, sources, strict=True)),
        )
        cell = compare(people, table)["Disabled workers", "people"]
        assert (cell.value, cell.reason) == expected


def test_a_second_benefit_that_is_withheld_is_in_no_money():
    wen = g.Beneficiary(
        "Wen", g.Role.SPOUSE, own_benefit=own(600), own_benefit_first=True
    )
    event = g.BenefitDeduction(g.DeductionReason.OWN_EARNINGS_TEST)
    priced = family(
        3,
        retired("Hal", 2000, 3500, wen),
        retired("Wen", 600, 900),
        deductions={"Wen": event},
    )
    people = december([priced])
    assert by_person(people)["Wen"].status == "partly_withheld"
    cells = compare(people, published(partly_withheld=(True, "Note 3")))
    assert values(cells, "Retired workers") == (6, 7800, 1300)
    assert not cells["Retired workers", "people"].spouse_or_survivor


def test_spouse_or_survivor_rows():
    people = december([family_a(), family_b(), family_c()])
    rows = tuple(
        bt.PublishedRow(label, types) for label, types in bt.TABLE_5A4.items()
    )
    cells = compare(people, published(rows=rows))
    flagged = {
        label for (label, _), x in cells.items() if x.spouse_or_survivor
    }
    # Wen's 400 is a wife's benefit inside the retired workers' money.
    assert flagged == set(bt.TABLE_5A4) - {"Disabled workers"}
    living = {"child_of_retired_worker", "child_of_disabled_worker"}
    table = published(rows=(bt.PublishedRow("Living", living),))
    assert not compare(people, table)["Living", "people"].spouse_or_survivor


# ----------------------------------------------------------------------
# Published tables
# ----------------------------------------------------------------------
def test_table_5a4_holds_each_type_once():
    held = [kind for types in bt.TABLE_5A4.values() for kind in types]
    assert sorted(held) == sorted(bt.BENEFIT_TYPES)
    assert list(bt.TABLE_5A4) == [
        "Retired workers",
        "Disabled workers",
        "Wives and husbands",
        "Children",
        "Widowed mothers and fathers",
        "Widow(er)s",
        "Parents of deceased workers",
    ]


@pytest.mark.parametrize(
    ("printed", "expected"),
    [
        ({"number": 8, "monthly": 12}, (8000, 12_000_000, 1500)),
        ({"number": 8, "average": 1500}, (8000, 12_000_000, 1500)),
        ({"monthly": 12, "average": 1500}, (8000, 12_000_000, 1500)),
        ({"average": 1500}, (None, None, 1500)),
        ({"number": 0, "monthly": 0}, (0, 0, None)),
        ({}, (None, None, None)),
    ],
)
def test_two_printed_numbers_give_the_third(printed, expected):
    row = bt.PublishedRow("Retired", {"retired_worker"}, **printed)
    table = published(rows=(row,), number_unit=1000, money_unit=1_000_000)
    cells = compare(december([family_b()]), table)
    assert expected == tuple(
        cells["Retired", measure].reference
        for measure in ("people", "monthly_dollars", "average")
    )


def test_one_percent():
    def table(average):
        row = bt.PublishedRow(
            "Retired", {"retired_worker"}, 10, 10, Decimal(average)
        )
        return published(rows=(row,))

    table("1010.00")
    table("990.00")
    for average in ("1010.01", "989.99"):
        with pytest.raises(bt.PublishedTableError):
            table(average)


@pytest.mark.parametrize("bad", ["not_known", "spouse", ""])
def test_unknown_type_in_a_table(bad):
    with pytest.raises(bt.PublishedTableError, match="type"):
        bt.PublishedRow("Retired", {"retired_worker", bad})


def test_another_year():
    with pytest.raises(bt.PublishedTableError, match="2029"):
        compare(december([family_b()]), published(year=2029))


def test_whom_only_the_table_counts():
    result = bt.compare_with_published(
        (), published(), not_in_run={"insured emigrants": 5, "others": None}
    )
    assert dict(result.not_in_run) == {"insured emigrants": 5, "others": None}
    assert len(result.rows) == 6
    with pytest.raises(TypeError):
        bt.compare_with_published((), published())


@pytest.mark.parametrize(
    "change",
    [
        {"title": ""},
        {"source": None},
        {"year": 2030.0},
        {"number_unit": 100},
        {"money_unit": 1000.0},
        {"rows": "rows"},
        {"rows": (1,)},
        {"two_benefits": {"retired_worker": "Note 1"}},
        {"two_benefits": {**BOTH_SOURCES, "parent": "Note 1"}},
        {"two_benefits": {**BOTH_SOURCES, "retired_worker": ""}},
        {"partly_withheld": True},
        {"partly_withheld": (True, None)},
        {"partly_withheld": (1, "Note 3")},
    ],
)
def test_a_table_that_is_not_one(change):
    with pytest.raises(bt.InvalidInputError):
        published(**change)


@pytest.mark.parametrize(
    "change",
    [
        {"label": ""},
        {"types": "retired_worker"},
        {"types": set()},
        {"number": -1},
        {"number": True},
        {"monthly": "12"},
        {"average": float("nan")},
        {"average": Decimal("Infinity")},
    ],
)
def test_a_row_that_is_not_one(change):
    row = {"label": "Retired", "types": {"retired_worker"}, **change}
    with pytest.raises(bt.InvalidInputError):
        bt.PublishedRow(**row)


def test_a_label_names_one_row():
    row = bt.PublishedRow("Children", {"child_of_retired_worker"})
    other = bt.PublishedRow("Children", {"child_of_disabled_worker"})
    with pytest.raises(bt.InvalidInputError, match="Children"):
        published(rows=(row, other))


# ----------------------------------------------------------------------
# Input that stops the count
# ----------------------------------------------------------------------
def test_person_twice():
    again = family(1, retired("Dan", 900), key="again")
    with pytest.raises(bt.PersonTwiceError, match="Dan"):
        december([family_b(), again])
    # Somebody who died still belongs to one family only.
    other = family(1, dead("Sam", 900, 1600, child("Cy")), key="other")
    with pytest.raises(bt.PersonTwiceError, match="Sam"):
        december([family_c(), other])
    una = bt.RefusedPerson("Una", 1, "parent", "insured_status")
    with pytest.raises(bt.PersonTwiceError, match="Una"):
        december([], [una, una])
    dan = replace(una, person_id="Dan")
    with pytest.raises(bt.PersonTwiceError, match="Dan"):
        december([family_b()], [dan])
    people = december([family_b()])
    with pytest.raises(bt.PersonTwiceError, match="Dan|Dee"):
        bt.december_totals([*people, *people])


def with_withheld(priced, amounts):
    return replace(priced, own_withheld=amounts)


def test_withheld_entries():
    with pytest.raises(bt.WithheldMissingError, match="Wen"):
        december([with_withheld(family_a(), {"Hal": F(0)})])
    for amounts in (
        {"Dee": F(0), "Dan": F(0)},
        {"Dee": F(0), "Zed": F(0)},
    ):
        with pytest.raises(bt.InvalidInputError, match="without an own"):
            december([with_withheld(family_b(), amounts)])
    # All of it can be withheld, but not a dime more.
    december([with_withheld(family_b(), {"Dee": F(1200)})])
    with pytest.raises(bt.InvalidInputError, match="more is withheld"):
        december([with_withheld(family_b(), {"Dee": F("1200.1")})])
    with pytest.raises(bt.InvalidInputError, match="refused"):
        december([with_withheld(family_d(), {"Pat": F(0)})])


@pytest.mark.parametrize("amount", [F(-1), "0", None, True, float("inf")])
def test_withheld_amounts_are_numbers(amount):
    with pytest.raises(bt.InvalidInputError):
        with_withheld(family_b(), {"Dee": amount})


def with_records(priced, records):
    """Other records under the same outcome, with a weight for everybody."""
    weights = dict.fromkeys(counted(records.values()), 1)
    return replace(priced, records=records, weights=weights)


def test_an_outcome_of_other_records():
    priced = family_a()
    hal, wen = (priced.records[f"record of {x}"] for x in ("Hal", "Wen"))
    spouse = hal.beneficiaries[0]

    def swap(**records):
        new = {**priced.records}
        new.update({f"record of {k}": v for k, v in records.items()})
        return new

    care = g.Beneficiary(
        "Wen", g.Role.SPOUSE_CHILD_IN_CARE, own_benefit=own(600)
    )
    poorer = replace(spouse, own_benefit=own(500))
    for records in (
        {"record of Hal": hal},
        swap(Zed=retired("Zed", 100)),
        swap(Hal=replace(hal, beneficiaries=())),
        swap(Hal=replace(hal, beneficiaries=(spouse, child("Zed")))),
        swap(Hal=replace(hal, beneficiaries=(care,))),
        swap(Hal=retired("Hal", 2100, 3500, spouse)),
        swap(Hal=replace(hal, beneficiaries=(poorer,)), Wen=retired("W", 600)),
        swap(Hal=retired("Hal", 2000, 3500, spouse, reduction_months=12)),
    ):
        other = with_records(priced, records)
        with pytest.raises(bt.InvalidInputError, match="outcome"):
            december([other])
    # A dead worker's PIA shows in no own benefit.
    dead_worker = family_c()
    sam = dead_worker.records["record of Sam"]
    richer = replace(sam, state=dead("Sam", 1100, 1800).state)
    other = with_records(dead_worker, {"record of Sam": richer})
    with pytest.raises(bt.InvalidInputError, match="outcome"):
        december([other])
    kind = disabled("Eve", 1500, 2625)
    eve = family_e()
    other = bt.FamilyDecember(
        {"record of Eve": kind}, eve.outcome, {"Eve": 0}, {"Eve": 1}
    )
    with pytest.raises(bt.InvalidInputError, match="outcome"):
        december([other])
    # A refusal names the child, whom these records don't hold.
    refused = bt.FamilyDecember({"r": wen}, family_d().outcome, {}, {"Wen": 1})
    with pytest.raises(bt.InvalidInputError, match="outcome"):
        december([refused])


def test_month_and_year():
    november = family(1, retired("Eve", 900), month=g.YearMonth(YEAR, 11))
    with pytest.raises(bt.InvalidInputError, match="December 2030"):
        december([november])
    with pytest.raises(bt.InvalidInputError, match="December 2031"):
        december([family_b()], year=YEAR + 1)
    for year in ("2030", 2030.0, True, 0):
        with pytest.raises(bt.InvalidInputError, match="year"):
            december([family_b()], year=year)


def test_wrong_types():
    records, outcome = family_b().records, family_b().outcome
    one = g.evaluate_family(
        "one",
        1,
        lambda: g.family_benefits(
            records["record of Dee"].state,
            (),
            payment_month=MONTH,
            params=PARAMS,
            standalone=True,
        ),
    )
    weights = {"Dee": 1, "Dan": 1}
    for arguments in (
        ([], outcome, {}),
        ({}, outcome, {}),
        ({"record of Dee": 1}, outcome, {}),
        (records, outcome.benefits, {}),
        (records, one, {}),
        (records, outcome, [("Dee", 0)]),
        (records, outcome, {1: F(0)}),
    ):
        with pytest.raises(bt.InvalidInputError):
            bt.FamilyDecember(*arguments, weights)
    for bad in (
        ("", 1, "parent", "why"),
        ("Una", -1, "parent", "why"),
        ("Una", "1", "parent", "why"),
        ("Una", 1, "widow", "why"),
        ("Una", 1, "parent", ""),
        ("Una", 1, None, "why"),
    ):
        with pytest.raises(bt.InvalidInputError):
            bt.RefusedPerson(*bad)
    with pytest.raises(bt.InvalidInputError):
        december([1])
    with pytest.raises(bt.InvalidInputError):
        december(family_b())
    with pytest.raises(bt.InvalidInputError):
        december([], ["Una"])
    with pytest.raises(bt.InvalidInputError):
        bt.december_people([family_b()], [], year=YEAR, params=None)
    with pytest.raises(bt.InvalidInputError):
        bt.december_totals([1])
    with pytest.raises(bt.InvalidInputError):
        bt.compare_with_published([1], published(), not_in_run={})
    with pytest.raises(bt.InvalidInputError):
        bt.compare_with_published([], None, not_in_run={})
    for bad in (None, {"emigrants": -1}, {1: 2}):
        with pytest.raises(bt.InvalidInputError):
            bt.compare_with_published([], published(), not_in_run=bad)


def test_two_decembers_stand_apart():
    people = december([family_b()])
    later = [replace(person, year=YEAR + 1) for person in people]
    lines = bt.december_totals([*later, *people])
    assert [line.year for line in lines] == [2030, 2030, 2031, 2031]
    assert {line.people for line in lines} == {2}
    with pytest.raises(bt.PublishedTableError, match="2031"):
        bt.compare_with_published(lines, published(), not_in_run={})


def test_a_line_from_elsewhere():
    dan, dee = sorted(december([family_b()]), key=lambda x: x.person_id)
    for person, changes in (
        (dan, {"status": "Paid"}),
        (dan, {"beneficiary_type": "not_known"}),
        (dan, {"beneficiary_type": "child"}),
        (dan, {"second_type": "parent"}),
        (dan, {"second_dollars": None}),
        (dan, {"reason": "why"}),
        (dee, {"status": "refused"}),
        (dee, {"status": "refused", "reason": "why"}),
        (dee, {"own_dollars": F(-1)}),
        (dee, {"weight": F(-1)}),
    ):
        with pytest.raises(bt.InvalidInputError):
            replace(person, **changes)
    with pytest.raises(FrozenInstanceError):
        dan.weight = F(3)


def test_disability_in_a_refused_family():
    # The cohort stands on the child's own benefit, on neither record.
    member = child("Kim", own(100, DISABILITY, birth_year=1950))
    refused = family(
        1,
        retired("Pat", 1000, 1750, member),
        retired("Quin", 1400, 2450, member),
    )
    assert refused.outcome.supported is False
    with pytest.raises(bt.DisabilityPastRetirementAgeError, match="Kim"):
        december([refused])
    # An old-age benefit at the same age is an ordinary one.
    old = family(1, retired("Eve", 900, birth_year=1950))
    assert by_person(december([old]))["Eve"].status == "paid"
    # Without a birth year on any record the kind stands.
    unknown = family(1, disabled("Dee", 1200))
    assert by_person(december([unknown]))["Dee"].status == "paid"


def test_a_birth_year_before_the_schedule():
    late = ssa_params(fra_months_by_birth_year=[(1970, 804)])
    priced = family(1, disabled("Ada", 1000, birth_year=1964))
    with pytest.raises(bt.InvalidInputError, match="no full retirement age"):
        bt.december_people([priced], [], year=YEAR, params=late)


def test_disability_and_the_birth_year_on_another_record():
    member = g.Beneficiary(
        "Dee",
        g.Role.SPOUSE_CHILD_IN_CARE,
        own_benefit=own(300, DISABILITY),
        birth_year=1960,
    )
    priced = family(
        1, retired("Hal", 2000, 3500, member), disabled("Dee", 300)
    )
    with pytest.raises(bt.DisabilityPastRetirementAgeError, match="Dee"):
        december([priced])


# ----------------------------------------------------------------------
# Drawn families
# ----------------------------------------------------------------------
def drawn_family(rng, number, *, plain):
    """One invented family. ``plain``: nothing refused or withheld."""

    def name(who):
        return f"{who}-{number}"

    def dollars(low, high):
        return F(int(rng.integers(low, high)), 10)

    weight = F(int(rng.integers(0, 5000)), 7)
    pia = dollars(3000, 30000)
    kids = [child(name(f"kid{i}")) for i in range(int(rng.integers(0, 4)))]
    shape = int(rng.integers(0, 5 if plain else 6))
    if shape == 0:
        records = [retired(name("worker"), pia, None, *kids)]
    elif shape == 1:
        records = [disabled(name("worker"), pia, None, *kids)]
    elif shape == 2:
        widow = g.Beneficiary(
            name("widow"),
            g.Role.WIDOW,
            child_in_care=kids[0].beneficiary_id if kids else False,
        )
        records = [dead(name("worker"), pia, dime(pia * 7 / 4), widow, *kids)]
    elif shape == 3:
        mine = dollars(500, 20000)
        kind = (OLD_AGE, DISABILITY)[int(rng.integers(0, 2))]
        spouse = g.Beneficiary(
            name("spouse"),
            g.Role.SPOUSE,
            own_benefit=own(mine, kind),
            own_benefit_first=True,
        )
        records = [
            retired(name("worker"), pia, None, spouse, *kids),
            (retired if kind is OLD_AGE else disabled)(name("spouse"), mine),
        ]
    elif shape == 4:
        divorced = g.Beneficiary(
            name("divorced"),
            g.Role.DIVORCED_SPOUSE,
            child_in_care=False,
            first_entitlement_child_in_care=False,
        )
        records = [not_entitled(name("worker"), pia, divorced)]
    else:
        records = [
            retired(name("worker"), pia, None, child(name("kid"))),
            disabled(name("other"), pia, None, child(name("kid"))),
        ]
    priced = family(weight, *records)
    if plain or not priced.outcome.supported:
        return priced
    amounts = {}
    for record in priced.outcome.benefits.records.values():
        for row in record.beneficiaries:
            if row.own_benefit is not None:
                amounts[row.beneficiary_id] = row.own_benefit
    for key, record in priced.outcome.benefits.records.items():
        if record.worker_benefit is not None:
            amounts[priced.records[key].worker_id] = record.worker_benefit
    share = F(int(rng.integers(0, 3)), 2)
    return with_withheld(priced, {k: v * share for k, v in amounts.items()})


def test_drawn_families_keep_everybody():
    rng = np.random.default_rng(20301231)
    families, expected = [], {}
    for number in range(200):
        priced = drawn_family(rng, number, plain=False)
        weights = {
            person: F(int(rng.integers(0, 5000)), 7)
            for person in sorted(counted(priced.records.values()))
        }
        families.append(replace(priced, weights=weights))
        expected |= weights
    people = december(families)
    assert len(people) == len(expected)
    assert {p.person_id: p.weight for p in people} == expected
    lines = bt.december_totals(people)
    assert sum(line.people for line in lines) == sum(expected.values())
    assert sum(line.rows for line in lines) == len(expected)
    assert {line.status for line in lines} == set(bt.STATUSES)
    assert lines == bt.december_totals(reversed(people))


def test_drawn_dollars_equal_the_record_totals():
    rng = np.random.default_rng(20301231)
    families = [drawn_family(rng, i, plain=True) for i in range(200)]
    lines = bt.december_totals(december(families))
    dollars = sum(line.own_dollars + line.second_dollars for line in lines)
    outcomes = [priced.outcome for priced in families]
    assert dollars == g.weighted_record_total(outcomes)
    assert dollars > 0
    assert {line.status for line in lines} <= {"paid", "nothing_paid"}
