"""Check that a priced household can't hold somebody else's answer.

The households are invented. The payment rules are called directly beside the
class wherever an answer is compared.
"""

from __future__ import annotations

import re
import traceback
from dataclasses import FrozenInstanceError, replace
from fractions import Fraction as F
from itertools import permutations

import pytest

from populace_dynamics.priced_household import (
    PricedHousehold,
    PricedHouseholdError,
)
from populace_dynamics.track_b import gross_benefits as g
from tests.track_b_gross_benefit_support import ssa_params

PARAMS = ssa_params()
JUNE = g.YearMonth(2024, 6)
OLD_AGE, DISABILITY = g.OwnBenefitKind.OLD_AGE, g.OwnBenefitKind.DISABILITY


def _own(pia, kind=OLD_AGE, **more):
    return g.OwnBenefit(kind, F(pia), **more)


def _retired(person, pia, maximum, *members, **more):
    state = g.RecordState(
        g.FamilyKind.RETIREMENT, F(pia), F(maximum), worker=_own(pia, **more)
    )
    return g.HouseholdRecord(person, state, members)


def _child(person, own=None):
    return g.Beneficiary(person, g.Role.CHILD, own_benefit=own)


def _spouse(person, own=None, **more):
    first = None if own is None else True
    return g.Beneficiary(
        person,
        g.Role.SPOUSE,
        own_benefit=own,
        own_benefit_first=first,
        **more,
    )


def _al_and_kit(maximum=3500):
    return {"al": _retired("Al", 2000, maximum, _child("Kit"))}


def _price(records, **more):
    return PricedHousehold(records, JUNE, PARAMS, **more)


def _paid(priced):
    """Each person's own benefit and what another record pays them."""
    found = {}
    for record_id, family in priced.outcome.benefits.records.items():
        worker = priced.records[record_id].worker_id
        found[worker] = (family.worker_benefit, F(0))
        for row in family.beneficiaries:
            found[row.beneficiary_id] = (
                row.own_benefit,
                row.auxiliary_payable,
            )
    return found


# ---- the answer is the rules' own -----------------------------------------


def test_the_answer_is_the_payment_rules_own():
    records = _al_and_kit()
    expected = g.household_benefits(records, payment_month=JUNE, params=PARAMS)
    priced = _price(records)
    assert priced.outcome.benefits == expected
    assert priced.outcome.unsupported is None
    assert _paid(priced) == {"Al": (2000, 0), "Kit": (None, 1000)}


def test_a_refusal_is_an_answer_too():
    kit = _child("Kit")
    records = {
        "al": _retired("Al", 2000, 3500, kit),
        "bea": _retired("Bea", 900, 1350, kit),
    }
    outcome = _price(records).outcome
    assert outcome.benefits is None
    assert outcome.unsupported.reason.value == "combined_family_maximum"


def test_deductions_go_into_the_price():
    events = {
        "Kit": g.BenefitDeduction(
            g.DeductionReason.OWN_EARNINGS_TEST, F(100), permanent=False
        )
    }
    homes = {"Kit": "one", "Lou": "one"}
    work = {"Lou": F(50)}
    records = {"al": _retired("Al", 2000, 3000, _child("Kit"), _child("Lou"))}
    expected = g.household_benefits_after_deductions(
        records,
        payment_month=JUNE,
        params=PARAMS,
        deductions=events,
        households=homes,
        worker_deductions=work,
    )
    priced = _price(
        records, deductions=events, households=homes, worker_deductions=work
    )
    assert priced.outcome.benefits == expected
    assert _paid(priced)["Kit"] == (None, 100)
    assert priced.outcome.benefits != _price(records).outcome.benefits


def test_worker_deductions_come_out_of_the_familys_benefit():
    """What is withheld from Al's own 2,000 is no input of the rules."""
    priced = _price(_al_and_kit(), worker_deductions={"Kit": F(50)})
    assert _paid(priced) == {"Al": (2000, 0), "Kit": (None, 950)}
    with pytest.raises(PricedHouseholdError):
        _price(_al_and_kit(), worker_deductions={"Al": F(50)})


# ---- nobody can put another answer in -------------------------------------


def test_nobody_can_pass_an_answer_in():
    records = _al_and_kit()
    other = _price(_al_and_kit(2500)).outcome
    with pytest.raises(TypeError, match="outcome"):
        PricedHousehold(records, JUNE, PARAMS, outcome=other)
    priced = _price(records)
    # Python 3.13 and later raise a TypeError here, older ones a ValueError.
    with pytest.raises((TypeError, ValueError), match="outcome"):
        replace(priced, outcome=other)
    with pytest.raises(FrozenInstanceError):
        priced.outcome = other
    with pytest.raises(FrozenInstanceError):
        priced.records = _al_and_kit(2500)


def test_a_changed_copy_is_priced_again():
    priced = _price(_al_and_kit())
    assert _paid(replace(priced, records=_al_and_kit(2500)))["Kit"][1] == 500
    july = replace(priced, payment_month=g.YearMonth(2024, 7))
    assert july.outcome.benefits.payment_month == g.YearMonth(2024, 7)
    charged = replace(priced, worker_deductions={"Kit": F(50)})
    assert _paid(charged)["Kit"][1] == 950
    assert _paid(priced)["Kit"][1] == 1000


def test_the_mappings_are_read_only_copies():
    given = {
        "records": _al_and_kit(),
        "deductions": {
            "Kit": g.BenefitDeduction(g.DeductionReason.OWN_EARNINGS_TEST)
        },
        "households": {"Kit": "one"},
        "worker_deductions": {"Kit": F(50)},
    }
    before = {name: dict(value) for name, value in given.items()}
    priced = PricedHousehold(payment_month=JUNE, params=PARAMS, **given)
    for name, value in given.items():
        value.clear()
        held = getattr(priced, name)
        assert held == before[name]
        with pytest.raises(TypeError):
            held["Zed"] = 1
    assert _paid(priced)["Kit"] == (None, 0)


# ---- one person, one own benefit ------------------------------------------


@pytest.mark.parametrize(
    ("one", "other"),
    [
        (_own(100, DISABILITY), _own(100)),
        (_own(100), _own(200)),
        (_own(100), _own(100, reduction_months=12)),
        (
            _own(100, birth_year=1955),
            _own(100, birth_year=1955, delayed_credit_months=12),
        ),
        (_own(100), None),
        (_own(0), None),
    ],
    ids=["kind", "pia", "reduction", "credits", "absent", "zero"],
)
def test_two_own_benefits_for_one_person_are_wrong(one, other):
    records = {
        "al": _retired("Al", 2000, 3500, _child("Kit", one)),
        "bea": _retired("Bea", 900, 1350, _child("Kit", other)),
        "cy": _retired("Cy", 900, 1350, _child("Kit", other)),
    }
    for order in permutations(records):
        with pytest.raises(PricedHouseholdError, match="two records: 1$"):
            _price({key: records[key] for key in order})


def test_the_same_own_benefit_on_two_records_is_refused_and_not_wrong():
    dated = _own(100, DISABILITY, birth_year=1980)
    records = {
        "al": _retired("Al", 2000, 3500, _child("Kit", dated)),
        "bea": _retired(
            "Bea", 900, 1350, _child("Kit", _own(100, DISABILITY))
        ),
    }
    reason = _price(records).outcome.unsupported.reason
    assert reason.value == "combined_family_maximum"


# ---- errors ---------------------------------------------------------------


def _invalid_households():
    kit, lou = _child("Kit", _own(100)), _child("Lou", _own(100))
    al = _retired("Al", 2000, 3500, kit, lou)
    bea = _retired("Bea", 600, 900, birth_year=1956)
    dead = g.RecordState(g.FamilyKind.SURVIVOR, F(1000), F(1500))
    idle = g.RecordState(
        g.FamilyKind.RETIREMENT,
        F(600),
        F(900),
        conditions={g.RecordCondition.WORKER_NOT_ENTITLED},
    )
    wife = _spouse("Bea", _own(600))
    return {
        "two own benefits": {
            "al": al,
            "cy": _retired("Cy", 900, 1350, _child("Kit"), _child("Lou")),
        },
        "a worker twice": {"al": al, "again": _retired("Al", 900, 1350)},
        "another own benefit": {
            "al": _retired("Al", 2000, 3500, _spouse("Bea", _own(500))),
            "bea": bea,
        },
        "two birth years": {
            "al": _retired(
                "Al", 2000, 3500, _spouse("Bea", _own(600), birth_year=1950)
            ),
            "bea": bea,
        },
        "a dead spouse": {
            "al": _retired("Al", 2000, 3500, wife),
            "bea": g.HouseholdRecord("Bea", dead, (_child("Kit"),)),
        },
        "a benefit that nobody claimed": {
            "al": _retired("Al", 2000, 3500, wife),
            "bea": g.HouseholdRecord("Bea", idle),
        },
    }


@pytest.mark.parametrize("case", list(_invalid_households()))
def test_errors_name_no_person(case):
    records = _invalid_households()[case]
    with pytest.raises(PricedHouseholdError) as caught:
        _price(records)
    printed = "".join(traceback.format_exception(caught.value))
    assert "PricedHouseholdError" in printed
    assert not re.search(r"\b(Al|Bea|Cy|Kit|Lou|al|bea|cy)\b", printed)
    if case == "two own benefits":
        assert printed.strip().endswith("two records: 2")


@pytest.mark.parametrize(
    "change",
    [
        {"records": None},
        {"records": {}},
        {"records": {"al": 1}},
        {"records": [("al", _al_and_kit()["al"])]},
        {"payment_month": (2024, 6)},
        {"params": None},
        {"deductions": None},
        {
            "deductions": {
                "Zed": g.BenefitDeduction(g.DeductionReason.OWN_EARNINGS_TEST)
            }
        },
        {"households": [("Kit", "one")]},
        {"worker_deductions": None},
        {"worker_deductions": {"Kit": F(-1)}},
        {"worker_deductions": {"Kit": F(1001)}},
    ],
)
def test_wrong_inputs_stop(change):
    given = {
        "records": _al_and_kit(),
        "payment_month": JUNE,
        "params": PARAMS,
        **change,
    }
    with pytest.raises(PricedHouseholdError):
        PricedHousehold(**given)


def test_the_reason_doesnt_depend_on_the_order_of_people():
    """The rules name the first refusal that they meet."""
    kit = replace(
        _child("Kit"),
        conditions=(g.BeneficiaryCondition.ENTITLED_ON_ANOTHER_RECORD,),
    )
    lou = replace(
        _child("Lou"),
        conditions=(g.BeneficiaryCondition.RATE_PROTECTED_BY_FINALITY,),
    )
    reasons = set()
    for members in permutations((kit, lou, _child("Mia"))):
        priced = _price({"al": _retired("Al", 1800, 3200, *members)})
        assert not priced.outcome.supported
        reasons.add(priced.outcome.unsupported.reason)
    assert len(reasons) == 1


def test_the_order_of_records_and_people_is_that_of_their_names():
    records = {
        "bo": _retired("Bo", 1000, 1800, _child("Zoe"), _child("Eve")),
        "al": _retired("Al", 2000, 3500, _child("Kit")),
    }
    priced = _price(records)
    assert list(priced.records) == ["al", "bo"]
    people = [row.beneficiary_id for row in priced.records["bo"].beneficiaries]
    assert people == ["Eve", "Zoe"]
    assert _paid(priced) == _paid(_price(dict(reversed(records.items()))))
