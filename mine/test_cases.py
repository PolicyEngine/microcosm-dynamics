"""Cases with invented people, each answer worked out by hand first."""

from dataclasses import replace
from decimal import Decimal
from fractions import Fraction as F
from itertools import permutations

import numpy as np
import pandas as pd
import pytest

from populace_dynamics import beneficiary_type as ty
from populace_dynamics import benefit_totals as bt
from populace_dynamics.priced_household import PricedHousehold
from populace_dynamics.track_b import gross_benefits as g
from tests.test_benefit_totals import (
    DISABILITY,
    MONTH,
    PARAMS,
    child,
    compare,
    dead,
    december,
    disabled,
    family,
    not_entitled,
    own,
    published,
    retired,
    values,
)

ANOTHER = g.BeneficiaryCondition.ENTITLED_ON_ANOTHER_RECORD


def test_two_records_and_two_reasons_in_every_order():
    kit = g.Beneficiary("Kit", g.Role.CHILD, conditions=(ANOTHER,))
    ann = g.Beneficiary(
        "Ann",
        g.Role.SPOUSE,
        own_benefit=own(500, DISABILITY),
        own_benefit_first=False,
    )
    al, bo = retired("Al", 1800, 3150, kit), retired("Bo", 1500, 2600, ann)
    found = set()
    for records in ((al, bo), (bo, al)):
        home = family(2, *records)
        found.add(bt.december_totals(december([home])))
    (lines,) = found
    # "record of Al" comes first, although Ann comes before Kit.
    assert {line.reason for line in lines} == {"combined_family_maximum"}
    assert sum(line.people for line in lines) == 8


def test_families_in_any_order_give_the_same_lines():
    homes = [
        family(F(1, 3), retired("Al", 1800)),
        family(F(1, 7), retired("Bo", 1000)),
        family(F(2, 3), disabled("Di", 900, 1350, child("Kit"))),
    ]
    lines = {
        bt.december_totals(december(order)) for order in permutations(homes)
    }
    (only,) = lines
    dollars = {x.beneficiary_type: x.own_dollars for x in only}
    assert dollars["retired_worker"] == 600 + F(1000, 7)
    assert dollars["disabled_worker"] == 600


def test_the_caller_changes_inputs_afterwards():
    weights, withheld = {"Al": 2}, {"Al": 0}
    priced = family(1, retired("Al", 1800)).priced
    home = bt.FamilyDecember(priced, withheld, weights)
    first = december([home])
    weights["Al"], withheld["Al"] = 9, 1800
    weights["Bo"] = 1
    assert december([home]) == first and first[0].weight == 2
    types = {"parent"}
    row = bt.PublishedRow("Parents", types)
    types.add("Test Person")
    assert row.types == {"parent"}
    rows = [row]
    sources = {"retired_worker": "A", "disabled_worker": None}
    table = published(rows=rows, two_benefits=sources)
    rows.append(row)
    sources["disabled_worker"] = "B"
    assert table.rows == (row,)
    assert table.two_benefits["disabled_worker"] is None


@pytest.mark.parametrize(
    ("types", "count"),
    [
        ({None}, 1),
        ({pd.NA, pd.NaT, float("nan")}, 3),
        ({True, "parent"}, 1),
        ({("parent",)}, 1),
        ({"Parent", "parent ", "not_known"}, 3),
    ],
)
def test_odd_types(types, count):
    with pytest.raises(bt.PublishedTableError) as caught:
        bt.PublishedRow("Parents", types)
    assert str(caught.value) == f"unknown types in a published row: {count}"


@pytest.mark.parametrize("types", [["parent"], ("parent",), set(), None])
def test_types_need_a_set(types):
    with pytest.raises(bt.InvalidInputError, match="needs a set of types$"):
        bt.PublishedRow("Parents", types)


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), Decimal("NaN")])
def test_not_finite(bad):
    with pytest.raises(bt.InvalidInputError, match="must be finite$") as e:
        bt.RefusedPerson("Al Secret", bad, "parent", "insured_status")
    assert e.value.__suppress_context__


def test_weights_keys():
    for key in (True, np.str_("Al"), None, pd.NA):
        with pytest.raises(bt.InvalidInputError, match="blank$"):
            family(None, retired("Al", 1800), weights={key: 1})


def test_couple_counts_once():
    # 1,800 for Al; Bea has 720 and half of 1,800 less 720, that is 180.
    bea = g.Beneficiary(
        "Bea", g.Role.SPOUSE, own_benefit=own(720), own_benefit_first=True
    )
    home = family(2, retired("Al", 1800, 3150, bea), retired("Bea", 720))
    row = bt.PublishedRow("Retired workers", {"retired_worker"})
    cells = compare(december([home]), published(rows=(row,)))
    assert values(cells, "Retired workers") == (4, 5400, 1350)
    silent = {"retired_worker": None, "disabled_worker": None}
    both = bt.PublishedRow(
        "Both", {"retired_worker", "spouse_of_retired_worker"}
    )
    cells = compare(
        december([home]), published(rows=(row, both), two_benefits=silent)
    )
    assert values(cells, "Retired workers") == (None, None, None)
    assert values(cells, "Both") == (4, 5400, 1350)


def test_place_of_a_row():
    good = bt.PublishedRow("A", {"parent"}, 1, 1, 1000)
    zero = bt.PublishedRow("B", {"parent"}, 0, 0, 0)
    bad = bt.PublishedRow("C", {"parent"}, 1, 1, 1011)
    with pytest.raises(bt.PublishedTableError, match="in row 3 of"):
        published(rows=(good, zero, bad))
    with pytest.raises(bt.PublishedTableError, match="in row 1 of"):
        published(rows=(bad, good, replace(bad, label="D")))


def test_a_row_of_no_type_and_a_dead_worker():
    widow = g.Beneficiary("Wim", g.Role.WIDOW)
    home = family(1, dead("Sam", 1000, 1800, widow))
    assert [p.person_id for p in december([home])] == ["Wim"]


def _marks(*records):
    priced = PricedHousehold(
        {f"record of {r.worker_id}": r for r in records}, MONTH, PARAMS
    )
    table = ty.type_table(
        ty.household_types(priced), {n: 1 for n in counted_names(priced)}
    )
    return dict(zip(table.person_id, table.own_record_here, strict=True))


def counted_names(priced):
    return [p.person_id for p in ty.household_types(priced)]


def test_marks():
    ned = g.Beneficiary("Ned", g.Role.SPOUSE)
    assert _marks(retired("Pat", 1800, 3150, ned), not_entitled("Ned", 900)) == {
        "Pat": True,
        "Ned": False,
    }
    # Di and her child are refused: she is past full retirement age.
    di = disabled("Di", 1000, 1500, child("Kit"), birth_year=1950)
    assert _marks(di) == {"Di": True, "Kit": False}


def test_marks_dont_follow_the_order():
    homes = [retired("Bo", 900), retired("Al", 1800, 3150, child("Kit"))]
    marks = {tuple(sorted(_marks(*o).items())) for o in permutations(homes)}
    assert marks == {(("Al", True), ("Bo", True), ("Kit", False))}


def test_weights_in_the_type_table():
    priced = family(1, retired("Al", 1800)).priced
    people = ty.household_types(priced)
    for good in (np.float64(2), np.int16(2), F(2), 2):
        assert ty.type_table(people, {"Al": good}).weight.tolist() == [2.0]
    for bad in (True, np.True_, "2", None, pd.NA, Decimal(2), float("nan")):
        with pytest.raises(ty.BeneficiaryTypeError) as caught:
            ty.type_table(people, {"Al": bad})
        assert "Al" not in str(caught.value)
    one = ty.type_table(people, {"Al": 2})
    pd.testing.assert_frame_equal(one, ty.type_table(people, {"Al": 2}))
