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
from itertools import permutations
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from populace_dynamics import benefit_totals as bt
from populace_dynamics.priced_household import (
    PricedHousehold,
    PricedHouseholdError,
)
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
    month=MONTH,
    params=PARAMS,
    deductions=None,
    work=None,
):
    """Price the records; own benefits without an entry have 0 withheld.

    Everybody counted has ``weight``, unless ``weights`` is given.
    """
    priced = PricedHousehold(
        {f"record of {r.worker_id}": r for r in records},
        month,
        params,
        deductions=deductions or {},
        worker_deductions=work or {},
    )
    amounts = {}
    if priced.outcome.supported:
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
    return bt.FamilyDecember(priced, amounts, weights)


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
    return bt.december_people(families, refused, year=year)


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
    home = family(1, pat, quin, weights=weights)
    assert not home.priced.outcome.supported
    people = december([home])
    assert {p.person_id: p.weight for p in people} == weights
    with pytest.raises(bt.InvalidInputError, match="without a weight: 1;"):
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
    for records, weights, missing, others in (
        ([retired("Hal", 2000), retired("Wen", 600)], {"Hal": 100}, 1, 0),
        ([sam], {"Wim": 1, "Sam": 1}, 0, 1),
        ([ned], {"Dot": 1, "Ned": 1, "Zed": 1}, 0, 2),
        ([sam], {}, 1, 0),
        ([sam], {"Sam": 1}, 1, 1),
    ):
        message = (
            f"^people without a weight: {missing}; "
            f"weights of people who don't count here: {others}$"
        )
        with pytest.raises(bt.InvalidInputError, match=message):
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
    home = family_b()
    with pytest.raises(TypeError, match="weights"):
        bt.FamilyDecember(home.priced, home.own_withheld)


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
    with pytest.raises(
        bt.DisabilityPastRetirementAgeError,
        match="^people with a disability benefit after full retirement age: "
        "1$",
    ):
        december([old])


def test_disability_ends_at_an_age_with_months():
    # Born 1958: 800 months, 66 years and 8 months. In December 2024 the
    # cohort is 66, which is 792 months, and a year later it is 67.
    for year, over in ((2024, False), (2025, True)):
        home = family(
            1,
            disabled("Ada", 1000, birth_year=1958),
            month=g.YearMonth(year, 12),
        )
        if over:
            with pytest.raises(bt.DisabilityPastRetirementAgeError):
                december([home], year=year)
        else:
            (ada,) = december([home], year=year)
            assert (ada.status, ada.own_dollars) == ("paid", 1000)


def test_old_and_new_disabilities_are_counted():
    records = [
        disabled(person, 1000, birth_year=year)
        for person, year in (("Ada", 1950), ("Bob", 1955), ("Cy", 1990))
    ]
    with pytest.raises(bt.DisabilityPastRetirementAgeError, match=": 2$"):
        december([family(1, *records)])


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
    home = family(1, record("Wes", 1000, 1500, member))
    people = by_person(december([home]))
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
    home = family(1, dead("Sam", 1000, 1800, g.Beneficiary("Sur", role)))
    (person,) = december([home])
    assert (person.person_id, person.beneficiary_type) == ("Sur", expected)
    assert (person.status, person.second_dollars) == ("paid", dollars)


@pytest.mark.parametrize(
    ("kid", "spouse", "reason"),
    [
        ("Kit", "Sue", "combined_family_maximum"),
        # The first name decides, and not the first role.
        ("Sue", "Kit", "dual_entitlement_sequence"),
    ],
)
def test_the_reason_is_the_same_in_every_order(kid, spouse, reason):
    """Two people are refused for two reasons, and the family has one."""
    another = g.BeneficiaryCondition.ENTITLED_ON_ANOTHER_RECORD
    members = {
        kid: g.Beneficiary(kid, g.Role.CHILD, conditions=(another,)),
        # A disability benefit that began after the spouse's benefit.
        spouse: g.Beneficiary(
            spouse,
            g.Role.SPOUSE,
            own_benefit=own(500, DISABILITY),
            own_benefit_first=False,
        ),
    }
    weights = {"Lee": 3, kid: 1, spouse: 2}
    found = set()
    for order in permutations(weights):
        listed = [members[name] for name in order if name in members]
        home = family(
            None,
            retired("Lee", 1800, 3150, *listed),
            weights={name: weights[name] for name in order},
        )
        lines = bt.december_totals(december([home]))
        assert {line.status for line in lines} == {"refused"}
        assert {line.reason for line in lines} == {reason}
        assert sum(line.people for line in lines) == 6
        found.add(lines)
    assert len(found) == 1


def test_a_role_outside_the_table_is_refused_alone(monkeypatch):
    role = g.Role.DISABLED_SURVIVING_DIVORCED_SPOUSE
    types = {k: v for k, v in bt._ROLE_TYPES.items() if k is not role}
    member = g.Beneficiary("Sue", role, child_in_care=False)
    home = family(2, dead("Sam", 1000, 1800, member, child("Cy")))
    with monkeypatch.context() as patch:
        patch.setattr(bt, "_ROLE_TYPES", types)
        people = by_person(december([home]))
    sue = people["Sue"]
    assert (sue.status, sue.reason) == ("refused", "role_without_type")
    assert (sue.weight, people["Cy"].weight) == (2, 2)
    assert (sue.beneficiary_type, sue.second_type) == ("not_known", None)
    assert (sue.own_dollars, sue.second_dollars) == (None, None)
    assert (people["Cy"].status, people["Cy"].second_dollars) == ("paid", 750)

    # With an own benefit the whole family is refused, for its own reason.
    dual = g.Beneficiary("Sue", role, own_benefit=own(300, DISABILITY))
    refused = family(2, dead("Sam", 1000, 1800, dual, child("Cy")))
    assert refused.priced.outcome.supported is False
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
    home = family(1, retired("Hal", 2000, 3500, wen), retired("Wen", 1000))
    wen = by_person(december([home]))["Wen"]
    assert (wen.beneficiary_type, wen.second_type) == ("retired_worker", None)
    assert (wen.own_dollars, wen.second_dollars) == (1000, 0)


def test_an_own_benefit_of_zero_leaves_the_roles_type():
    home = family(1, disabled("Dee", 1200, 1800, child("Kit", own(0))))
    kit = by_person(december([home]))["Kit"]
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
    home = family(1, record, work={"Kay": F(50)}, withheld={"Hal": 100})
    people = by_person(december([home]))
    assert (people["Kay"].status, people["Kay"].second_dollars) == (
        "partly_withheld",
        950,
    )
    assert (people["Hal"].status, people["Hal"].own_dollars) == (
        "partly_withheld",
        1900,
    )


def test_amounts_keep_exact_fractions():
    home = family(
        1, retired("Hal", 1800, 3150, child("Kay")), work={"Kay": F(100, 3)}
    )
    kay = by_person(december([home]))["Kay"]
    assert (kay.status, kay.second_dollars) == ("partly_withheld", F(2600, 3))


def test_a_reserve_counts_where_the_maximum_is_shared_again():
    # The family maximum binds and Kit's deduction shares it out again, so
    # Kay's charge stands in ``reserved_work_deduction`` alone.
    record = retired("Hal", 2000, 3500, child("Kay"), child("Kit"))
    event = g.BenefitDeduction(g.DeductionReason.OWN_EARNINGS_TEST)
    home = family(1, record, deductions={"Kit": event}, work={"Kay": F(50)})
    rows = home.priced.outcome.benefits.records["record of Hal"].by_id()
    assert (rows["Kay"].deduction, rows["Kay"].reserved_work_deduction) == (
        0,
        50,
    )
    kay = by_person(december([home]))["Kay"]
    assert kay.status == "partly_withheld"
    assert kay.second_dollars == rows["Kay"].auxiliary_payable


def test_both_types_stay_when_everything_is_withheld():
    wen = g.Beneficiary(
        "Wen", g.Role.SPOUSE, own_benefit=own(600), own_benefit_first=True
    )
    event = g.BenefitDeduction(g.DeductionReason.OWN_EARNINGS_TEST)
    home = family(
        3,
        retired("Hal", 2000, 3500, wen),
        retired("Wen", 600, 900),
        withheld={"Wen": 600},
        deductions={"Wen": event},
    )
    people = december([home])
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
    assert mixed.priced.outcome.supported is False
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
    # Nobody in the model beside three in the table is a ratio of 0.
    row = bt.PublishedRow("Parents", {"parent"}, number=3, monthly=2)
    cells = compare(december([]), published(rows=(row,)))
    for measure in ("people", "monthly_dollars"):
        assert cells["Parents", measure].value == 0
        assert cells["Parents", measure].ratio == 0
        assert cells["Parents", measure].reason is None
    assert cells["Parents", "average"].ratio is None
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
    home = family(
        3,
        retired("Hal", 2000, 3500, wen),
        retired("Wen", 600, 900),
        deductions={"Wen": event},
    )
    people = december([home])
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


def test_table_5a4_rows_by_the_laws_paragraphs():
    """Written out from 42 U.S.C. 402 and 423, not from the module."""
    assert dict(bt.TABLE_5A4) == {
        # 402(a)
        "Retired workers": {"retired_worker"},
        # 423(a)
        "Disabled workers": {"disabled_worker"},
        # 402(b) and (c)
        "Wives and husbands": {
            "spouse_of_retired_worker",
            "spouse_of_disabled_worker",
        },
        # 402(d)
        "Children": {
            "child_of_retired_worker",
            "child_of_disabled_worker",
            "child_of_deceased_worker",
        },
        # 402(g)
        "Widowed mothers and fathers": {"mother_or_father"},
        # 402(e) and (f)
        "Widow(er)s": {"widow_or_widower"},
        # 402(h)
        "Parents of deceased workers": {"parent"},
    }


def test_a_mother_and_a_widow_stand_in_their_own_rows():
    widow = g.Beneficiary("Wim", g.Role.WIDOW)
    mother = g.Beneficiary("Mia", g.Role.MOTHER_FATHER)
    people = december(
        [
            family(2, dead("Sam", 1000, 1800, widow)),
            family(3, dead("Tom", 1000, 1800, mother)),
        ]
    )
    rows = tuple(
        bt.PublishedRow(label, types) for label, types in bt.TABLE_5A4.items()
    )
    cells = compare(people, published(rows=rows))
    assert values(cells, "Widow(er)s") == (2, 2000, 1000)
    assert values(cells, "Widowed mothers and fathers") == (3, 2250, 750)


@pytest.mark.parametrize(
    ("printed", "expected"),
    [
        ({"number": 8, "monthly": 12}, (8000, 12_000_000, 1500)),
        ({"number": 8, "average": 1500}, (8000, 12_000_000, 1500)),
        ({"monthly": 12, "average": 1500}, (8000, 12_000_000, 1500)),
        ({"average": 1500}, (None, None, 1500)),
        ({"number": 0, "monthly": 0}, (0, 0, None)),
        ({"number": 0, "monthly": 0, "average": 0}, (0, 0, None)),
        ({"number": 0, "average": 0}, (0, 0, None)),
        ({"monthly": 0, "average": 0}, (None, 0, None)),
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


@pytest.mark.parametrize(
    "printed",
    [
        {"number": 0, "monthly": 20},
        {"number": 0, "average": 200},
        {"number": 0, "monthly": 0, "average": 200},
        {"number": 0, "monthly": 20, "average": 200},
        {"number": 3, "monthly": 0},
        {"number": 3, "average": 0},
        {"number": 3, "monthly": 20, "average": 0},
        {"monthly": 20, "average": 0},
        {"monthly": 0, "average": 200},
    ],
)
def test_a_row_is_all_zero_or_not_at_all(printed):
    with pytest.raises(bt.PublishedTableError, match="every printed number"):
        bt.PublishedRow("Parents", {"parent"}, **printed)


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


def test_a_total_rounded_to_millions_can_stop_a_right_table():
    """1,000 people with $1,500 each get $1.5 million, printed as 2."""
    row = bt.PublishedRow("Retired", {"retired_worker"}, 1, 2, 1500)
    units = {"number_unit": 1000, "money_unit": 1_000_000}
    with pytest.raises(bt.PublishedTableError, match="check the units$"):
        published(rows=(row,), **units)
    published(rows=(replace(row, monthly=F(3, 2)),), **units)


@pytest.mark.parametrize("bad", ["not_known", "spouse", ""])
def test_unknown_type_in_a_table(bad):
    message = "^unknown types in a published row: 1$"
    with pytest.raises(bt.PublishedTableError, match=message):
        bt.PublishedRow("Retired", {"retired_worker", bad})


def test_another_year():
    with pytest.raises(bt.PublishedTableError, match="table's: 2$"):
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
    with pytest.raises(bt.InvalidInputError, match="more than one row: 1$"):
        published(rows=(row, other))
    # Two labels stand on more than one row, one of them on three.
    parents = bt.PublishedRow("Parents", {"parent"})
    with pytest.raises(bt.InvalidInputError, match="more than one row: 2$"):
        published(rows=(row, other, row, parents, parents))


# ----------------------------------------------------------------------
# Input that stops the count
# ----------------------------------------------------------------------
def twice(count):
    return pytest.raises(
        bt.PersonTwiceError,
        match=f"^people who are there twice: {count}; records that share a "
        "person belong to one family$",
    )


def test_person_twice():
    with twice(1):
        december([family_b(), family(1, retired("Dan", 900))])
    with twice(2):
        december([family_b(), family_a(), family_b()])
    # Somebody who died still belongs to one family only.
    with twice(1):
        december([family_c(), family(1, dead("Sam", 900, 1600, child("Cy")))])
    una = bt.RefusedPerson("Una", 1, "parent", "insured_status")
    dan = replace(una, person_id="Dan")
    with twice(1):
        december([], [una, una, una])
    with twice(2):
        december([family_b()], [dan, una, una])
    people = december([family_b()])
    with twice(2):
        bt.december_totals([*people, *people])


def with_withheld(home, amounts):
    return replace(home, own_withheld=amounts)


def test_withheld_entries():
    with pytest.raises(
        bt.WithheldMissingError,
        match="^people without an entry in own_withheld: 1$",
    ):
        december([with_withheld(family_a(), {"Hal": F(0)})])
    for amounts, count in (
        ({"Dee": F(0), "Dan": F(0)}, 1),
        ({"Dee": F(0), "Dan": F(0), "Zed": F(0)}, 2),
    ):
        with pytest.raises(
            bt.InvalidInputError,
            match=f"^people in own_withheld without an own benefit: {count}$",
        ):
            december([with_withheld(family_b(), amounts)])
    # All of it can be withheld, but not a dime more.
    december([with_withheld(family_b(), {"Dee": F(1200)})])
    with pytest.raises(
        bt.InvalidInputError,
        match="^people from whom more is withheld than is due: 1$",
    ):
        december([with_withheld(family_b(), {"Dee": F("1200.1")})])
    with pytest.raises(bt.InvalidInputError, match="for a refused family$"):
        december([with_withheld(family_d(), {"Pat": F(0)})])


@pytest.mark.parametrize("amount", [F(-1), "0", None, True, float("inf")])
def test_withheld_amounts_are_numbers(amount):
    with pytest.raises(bt.InvalidInputError, match="own_withheld") as caught:
        with_withheld(family_b(), {"Dee": amount})
    assert "Dee" not in str(caught.value)


# Records that change are priced again, so no older answer stays with them.
def test_a_lower_maximum_leaves_the_child_nothing():
    found = {}
    for maximum in (1425, 950):
        home = family(1, disabled("Dee", 950, maximum, child("Kit")))
        kit = by_person(december([home]))["Kit"]
        found[maximum] = (kit.status, kit.second_dollars)
    assert found == {1425: ("paid", 475), 950: ("nothing_paid", 0)}


def test_an_own_benefit_without_a_price_refuses_the_family():
    def wen(benefit):
        first = None if benefit is None else True
        wife = g.Beneficiary(
            "Wen", g.Role.SPOUSE, own_benefit=benefit, own_benefit_first=first
        )
        return december([family(1, retired("Hal", 1800, 3150, wife))])

    paid = by_person(wen(None))["Wen"]
    assert (paid.status, paid.second_dollars) == ("paid", 900)
    refused = wen(own(500, DISABILITY, reduction_months=12))
    assert {x.reason for x in refused} == {"dib_after_reduced_rib"}
    assert {x.second_dollars for x in refused} == {None}


def test_one_record_of_two_is_priced_for_itself():
    pat = retired("Pat", 1800, 3150, child("Kim"))
    both = december([family(1, pat, retired("Quin", 900, 1350, child("Kim")))])
    assert {x.reason for x in both} == {"combined_family_maximum"}
    alone = december([family(1, pat)])
    assert {x.status for x in alone} == {"paid"}
    assert sum(x.own_dollars + x.second_dollars for x in alone) == 2700


@pytest.mark.parametrize("birth_year", [None, 1950])
def test_two_own_benefits_for_one_child_never_get_a_type(birth_year):
    records = [
        retired(
            person,
            1800,
            3150,
            child("Kim", own(100, kind, birth_year=birth_year)),
        )
        for person, kind in (("Pat", DISABILITY), ("Quin", OLD_AGE))
    ]
    for order in (records, records[::-1]):
        with pytest.raises(PricedHouseholdError, match="two records: 1$"):
            family(1, *order, weights={"Pat": 1, "Quin": 1, "Kim": 3})


def test_month_and_year():
    november = family(1, retired("Eve", 900), month=g.YearMonth(YEAR, 11))
    with pytest.raises(bt.InvalidInputError, match="December of the year: 1$"):
        december([family_b(), november])
    with pytest.raises(bt.InvalidInputError, match="December of the year: 2$"):
        december([family_b(), family_d()], year=YEAR + 1)
    for year in ("2030", 2030.0, True):
        with pytest.raises(bt.InvalidInputError, match="year"):
            december([family_b()], year=year)


def test_wrong_types():
    priced, weights = family_b().priced, {"Dee": 1, "Dan": 1}
    for wrong in (None, priced.records, priced.outcome):
        with pytest.raises(bt.InvalidInputError, match="PricedHousehold"):
            bt.FamilyDecember(wrong, {"Dee": 0}, weights)
    for withheld in ([("Dee", 0)], {1: F(0)}, None):
        with pytest.raises(bt.InvalidInputError):
            bt.FamilyDecember(priced, withheld, weights)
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
    with pytest.raises(bt.PublishedTableError, match="table's: 2$"):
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


def test_types_status_and_dollars_go_together():
    people = by_person(december([family_a(), family_e(), family_b()]))
    wen, eve, dan = people["Wen"], people["Eve"], people["Dan"]
    lines = {
        (x.beneficiary_type, x.second_type, x.status): x
        for x in bt.december_totals(people.values())
    }
    both = ("retired_worker", "spouse_of_retired_worker", "paid")
    for row in (wen, lines[both]):
        # Without its second type, her wife's money has no name.
        with pytest.raises(bt.InvalidInputError, match="second type"):
            replace(row, second_type=None)
        with pytest.raises(bt.InvalidInputError, match="second type"):
            replace(row, second_type="disabled_worker")
        assert replace(row, second_type=None, second_dollars=0)
        # Nothing is withheld from paid people, so each type has money.
        for name in ("own_dollars", "second_dollars"):
            with pytest.raises(bt.InvalidInputError, match="for each type"):
                replace(row, **{name: 0})
            assert replace(row, status="partly_withheld", **{name: 0})
    for row in (dan, lines["child_of_disabled_worker", None, "paid"]):
        with pytest.raises(bt.InvalidInputError, match="own record"):
            replace(row, own_dollars=F(1))
    for row in (eve, lines["retired_worker", None, "nothing_paid"]):
        with pytest.raises(bt.InvalidInputError, match="wrong dollars"):
            replace(row, own_dollars=F(1))
        for status in ("paid", "partly_withheld"):
            with pytest.raises(bt.InvalidInputError, match="wrong dollars"):
                replace(row, status=status)
    # People with a weight of 0 have no dollars in a line.
    line = lines["child_of_disabled_worker", None, "paid"]
    with pytest.raises(bt.InvalidInputError, match="wrong dollars"):
        replace(line, people=0)
    assert replace(line, people=0, second_dollars=0)
    assert replace(lines[both], people=0, own_dollars=0, second_dollars=0)


def test_disability_in_a_refused_family():
    # The cohort stands on the child's own benefit, on neither record.
    member = child("Kim", own(100, DISABILITY, birth_year=1950))
    refused = family(
        1,
        retired("Pat", 1000, 1750, member),
        retired("Quin", 1400, 2450, member),
    )
    assert refused.priced.outcome.supported is False
    with pytest.raises(bt.DisabilityPastRetirementAgeError, match="age: 1$"):
        december([refused])
    # An old-age benefit at the same age is an ordinary one.
    old = family(1, retired("Eve", 900, birth_year=1950))
    assert by_person(december([old]))["Eve"].status == "paid"
    # Without a birth year on any record the kind stands.
    unknown = family(1, disabled("Dee", 1200))
    assert by_person(december([unknown]))["Dee"].status == "paid"


def test_a_birth_year_before_the_schedule():
    late = ssa_params(fra_months_by_birth_year=[(1970, 804)])
    home = family(1, disabled("Ada", 1000, birth_year=1964), params=late)
    with pytest.raises(
        bt.InvalidInputError, match="no full retirement age: 1$"
    ):
        december([home])


def test_disability_and_the_birth_year_on_another_record():
    member = g.Beneficiary(
        "Dee",
        g.Role.SPOUSE_CHILD_IN_CARE,
        own_benefit=own(300, DISABILITY),
        birth_year=1960,
    )
    home = family(1, retired("Hal", 2000, 3500, member), disabled("Dee", 300))
    with pytest.raises(bt.DisabilityPastRetirementAgeError, match="age: 1$"):
        december([home])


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
    home = family(weight, *records)
    if plain or not home.priced.outcome.supported:
        return home
    amounts = {}
    for record in home.priced.outcome.benefits.records.values():
        for row in record.beneficiaries:
            if row.own_benefit is not None:
                amounts[row.beneficiary_id] = row.own_benefit
    for key, record in home.priced.outcome.benefits.records.items():
        if record.worker_benefit is not None:
            worker = home.priced.records[key].worker_id
            amounts[worker] = record.worker_benefit
    share = F(int(rng.integers(0, 3)), 2)
    return with_withheld(home, {k: v * share for k, v in amounts.items()})


def test_drawn_families_keep_everybody():
    rng = np.random.default_rng(20301231)
    families, expected = [], {}
    for number in range(200):
        home = drawn_family(rng, number, plain=False)
        weights = {
            person: F(int(rng.integers(0, 5000)), 7)
            for person in sorted(counted(home.priced.records.values()))
        }
        families.append(replace(home, weights=weights))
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
    outcomes = [
        g.evaluate_family(
            str(number),
            next(iter(home.weights.values())),
            lambda home=home: home.priced.outcome.benefits,
        )
        for number, home in enumerate(families)
    ]
    assert dollars == g.weighted_record_total(outcomes)
    assert dollars > 0
    assert {line.status for line in lines} <= {"paid", "nothing_paid"}


@pytest.mark.parametrize(
    "weight, people, dollars",
    [
        (F(np.int16(40)), 40, 72000),
        (F(np.int32(5001231), np.int32(10000)), F("500.1231"), None),
        (F(40), 40, 72000),
    ],
)
def test_a_fraction_of_narrow_integers_counts_whole(weight, people, dollars):
    """40 times 1,800 is more than 16 bits hold."""
    lines = bt.december_totals(december([family(weight, retired("Al", 1800))]))
    assert sum(line.people for line in lines) == people
    paid = sum(line.own_dollars for line in lines)
    assert paid == (people * 1800 if dollars is None else dollars)
    assert all(type(line.people.numerator) is int for line in lines)


@pytest.mark.parametrize(
    "value", [np.float64(2), np.int64(2), True, np.True_, "2", None, pd.NA]
)
def test_a_weight_of_another_type_is_told_which_ones_pass(value):
    message = (
        "^an entry of weights must be an int, a float, a Fraction or a "
        "Decimal$"
    )
    with pytest.raises(bt.InvalidInputError, match=message):
        family(None, retired("Al", 1800), weights={"Al": value})


@pytest.mark.parametrize("blank", ["", " ", "\t", "\n  "])
def test_a_blank_source_is_none(blank):
    table = published()
    with pytest.raises(bt.InvalidInputError, match="blank"):
        replace(table, source=blank)
    known = {kind: blank for kind in table.two_benefits}
    assert known
    with pytest.raises(bt.InvalidInputError, match="blank"):
        replace(table, two_benefits=known)


def test_a_wrong_type_or_status_isnt_printed():
    person = december([family(1, retired("Al Secret", 1800))])[0]
    for wrong in (person, ["parent"], "Al Secret", None):
        with pytest.raises(bt.InvalidInputError) as caught:
            bt.RefusedPerson("Una", 1, wrong, "insured_status")
        assert "Secret" not in str(caught.value)
        with pytest.raises(bt.InvalidInputError) as caught:
            replace(person, beneficiary_type=wrong)
        assert "Secret" not in str(caught.value)
        with pytest.raises(bt.InvalidInputError) as caught:
            replace(person, status=wrong)
        assert "Secret" not in str(caught.value)


def said(call, kind):
    """What the error and those behind it say."""
    with pytest.raises(kind) as caught:
        call()
    error, texts = caught.value, []
    while error is not None:
        texts.append(str(error))
        hidden = error.__suppress_context__
        error = error.__cause__ or (None if hidden else error.__context__)
    return " ".join(texts)


def test_an_unknown_type_in_a_row_is_counted_and_not_printed():
    person = december([family(1, retired("Al Secret", 1800))])[0]
    for types, count in (
        ({person}, 1),
        ({"Test Person"}, 1),
        ({"Test Person", person, "parent"}, 2),
        # A text that only equals a known type isn't one.
        ({np.str_("parent")}, 1),
        ({4711}, 1),
    ):
        message = said(
            lambda types=types: bt.PublishedRow("Parents", types),
            bt.PublishedTableError,
        )
        assert message == f"unknown types in a published row: {count}"


def secret_rows():
    """Rows that stop, each with a label or a value of the caller's."""
    named = {"label": "Al Secret", "types": {"parent"}}
    odd = type("Secret", (), {})()
    return [
        {**named, "types": "Secret"},
        {**named, "types": {"Secret"}},
        {**named, "number": -4711},
        {**named, "number": "Secret"},
        {**named, "monthly": odd},
        {**named, "average": float("nan")},
        {**named, "average": Decimal("Infinity")},
        {**named, "number": 0, "average": 4711},
    ]


def test_messages_about_a_table_repeat_nothing_from_the_caller():
    row = bt.PublishedRow("Al Secret", {"parent"})
    far = bt.PublishedRow("Al Secret", {"parent"}, 1, 1, 4711)
    first = bt.PublishedRow("Children", {"child_of_retired_worker"})
    tables = [
        {"rows": (row, row)},
        {"rows": (first, far)},
        {"rows": (row, "Secret")},
        {"title": ["Secret"]},
        {"year": "Secret"},
        {"number_unit": 4711},
        {"two_benefits": {"Secret": "Secret"}},
        {"partly_withheld": ("Secret", "Secret")},
    ]
    lines = bt.december_totals(december([family_b()]))
    calls = [lambda row=row: bt.PublishedRow(**row) for row in secret_rows()]
    calls += [lambda table=table: published(**table) for table in tables]
    calls += [
        lambda: bt.compare_with_published(
            lines, published(year=2077), not_in_run={}
        ),
        lambda: bt.compare_with_published(
            lines, published(), not_in_run={"Secret": -4711}
        ),
    ]
    for call in calls:
        message = said(call, bt.BenefitTotalsError)
        assert not re.search("secret|nan|infinity|4711|20[37]", message, re.I)
    assert "row 2 of the table" in said(
        lambda: published(rows=(first, far)), bt.PublishedTableError
    )


def test_messages_about_people_repeat_nothing_from_the_caller():
    al = family(1, retired("Al Secret", 1800))
    old = family(1, disabled("Al Secret", 1000, birth_year=1963))
    una = bt.RefusedPerson("Al Secret", 1, "parent", "insured_status")
    late = ssa_params(fra_months_by_birth_year=[(1970, 804)])
    early = disabled("Al Secret", 1000, birth_year=1947)
    priced, one = al.priced, {"Al Secret": 1}
    calls = [
        lambda: december([al], year=2077),
        lambda: december([al], year="Secret"),
        lambda: december([old]),
        lambda: december([family(1, early, params=late)]),
        lambda: december([al], [una]),
        lambda: december([], ["Secret"]),
        lambda: december([with_withheld(al, {})]),
        lambda: december([with_withheld(al, {"Al Secret": 4711})]),
        lambda: december([with_withheld(al, {"Al Secret": 0, "Secret": 0})]),
        lambda: bt.FamilyDecember("Secret", one, one),
        lambda: bt.FamilyDecember(priced, one, {"Secret": 1}),
        lambda: bt.FamilyDecember(priced, one, {"Al Secret": "4711"}),
        lambda: bt.FamilyDecember(priced, one, {"Al Secret": -4711}),
        lambda: replace(una, person_id=4711),
        lambda: replace(una, reason=["Secret"]),
    ]
    row = december([al])[0]
    (line,) = bt.december_totals([row])
    for counted_row in (row, line):
        for change in (
            {"year": "Secret"},
            {"status": "Secret"},
            {"beneficiary_type": "Secret"},
            {"second_type": "Secret"},
            {"reason": "Secret"},
            {"own_dollars": "Secret"},
            {"own_dollars": -4711},
            {"status": "nothing_paid", "own_dollars": 4711},
            {"second_dollars": 4711},
        ):
            calls.append(
                lambda old=counted_row, new=change: replace(old, **new)
            )
    calls.append(lambda: replace(line, rows="Secret"))
    calls.append(lambda: replace(line, people=-4711))
    for call in calls:
        message = said(call, bt.BenefitTotalsError)
        assert not re.search("secret|4711|19[46]|20[37]", message, re.I)
