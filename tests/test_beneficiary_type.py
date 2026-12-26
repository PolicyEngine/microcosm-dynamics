"""Check that every beneficiary gets one type a month, on invented families.

The worked cases declare each record directly, for June 2024 unless they say
otherwise. The properties draw 200 households that cover every role and every
status. An older mapping, ``group_breakdowns.common.benefit_type``, gives an
independent answer from the amounts that the payment rules return.
"""

from __future__ import annotations

from dataclasses import FrozenInstanceError, replace
from fractions import Fraction as F
from itertools import permutations

import numpy as np
import pandas as pd
import pytest

from populace_dynamics import beneficiary_type as bt
from populace_dynamics.beneficiary_type import (
    MINT8_CODES,
    BeneficiaryTypeError,
    count_types,
    household_types,
    payment_type,
    type_table,
)
from populace_dynamics.estimates.group_breakdown import (
    BENEFIT_TYPE_DIMENSION,
)
from populace_dynamics.group_breakdowns.common import benefit_type
from populace_dynamics.priced_household import PricedHousehold
from populace_dynamics.track_b import gross_benefits as g
from tests.track_b_gross_benefit_support import ssa_params

PARAMS = ssa_params()
JUNE = g.YearMonth(2024, 6)
OFFSET = g.RecordCondition.WORKERS_COMPENSATION_OFFSET
OLD_AGE, DISABILITY = g.OwnBenefitKind.OLD_AGE, g.OwnBenefitKind.DISABILITY


def _retired(pia, maximum, born=None, **fields):
    return g.RecordState(
        g.FamilyKind.RETIREMENT,
        F(pia),
        F(maximum),
        worker=g.OwnBenefit(OLD_AGE, F(pia), birth_year=born),
        worker_birth_year=born,
        **fields,
    )


def _disabled(pia, maximum, born=None):
    return g.RecordState(
        g.FamilyKind.DISABILITY, F(pia), F(maximum), worker_birth_year=born
    )


def _dead(pia, maximum, **fields):
    return g.RecordState(
        g.FamilyKind.SURVIVOR,
        F(pia),
        F(maximum),
        widow_drc_savings_clause=False,
        **fields,
    )


def _outcome(records, month=JUNE):
    return g.evaluate_family(
        "invented",
        1,
        lambda: g.household_benefits(
            records, payment_month=month, params=PARAMS
        ),
    )


def _types(records, month=JUNE, params=PARAMS, **deductions):
    people = household_types(
        PricedHousehold(records, month, params, **deductions)
    )
    named = {person.person_id: person for person in people}
    assert len(named) == len(people)
    return named


def _al_and_bea(own="600", maximum=3500, extra=()):
    own = g.OwnBenefit(OLD_AGE, F(own), birth_year=1956)
    bea = g.Beneficiary(
        "Bea",
        g.Role.SPOUSE,
        own_benefit=own,
        own_benefit_first=True,
        birth_year=1956,
    )
    return {
        "al": g.HouseholdRecord(
            "Al", _retired(2000, maximum, 1955), (bea, *extra)
        ),
        "bea": g.HouseholdRecord(
            "Bea", _retired(own.pia, own.pia * F(3, 2), 1956)
        ),
    }


# ---- cases worked by hand -------------------------------------------------


def test_dual_spouse_is_spousal():
    people = _types(_al_and_bea())
    assert list(people) == ["Al", "Bea"]
    al, bea = people["Al"], people["Bea"]
    assert (al.beneficiary_type, al.mint8_code) == (
        "retired_worker",
        "retired_worker_only",
    )
    assert (al.own_amount, al.auxiliary_amount) == (F(2000), F(0))
    assert (bea.status, bea.beneficiary_type, bea.mint8_code) == (
        "typed",
        "spouse",
        "spousal",
    )
    assert (bea.own_amount, bea.auxiliary_amount) == (F(600), F(400))
    assert bea.own_record_here and bea.reason is None


def test_the_result_is_a_tuple_of_frozen_rows():
    people = household_types(PricedHousehold(_al_and_bea(), JUNE, PARAMS))
    assert type(people) is tuple
    with pytest.raises(FrozenInstanceError):
        people[0].status = "refused"


def test_unpaid_role_gives_no_type():
    bea = _types(_al_and_bea("1000"))["Bea"]
    assert bea.auxiliary_amount == 0
    assert bea.beneficiary_type == "retired_worker"
    assert bea.mint8_code == "retired_worker_only"


def test_an_excess_below_a_dollar_sets_the_type():
    people = _types(_al_and_bea("999.8"))
    assert people["Bea"].auxiliary_amount == F(1, 5)
    assert people["Bea"].beneficiary_type == "spouse"
    table = type_table(people.values(), {"Al": 1, "Bea": 1})
    assert table["own_amount"].tolist() == [2000.0, 999.8]
    assert table["auxiliary_amount"].tolist() == [0.0, 0.2]


def test_dead_worker_is_nobody():
    records = {
        "dan": g.HouseholdRecord(
            "Dan",
            _dead(1000, 1500),
            (
                g.Beneficiary("Mia", g.Role.MOTHER_FATHER),
                g.Beneficiary("Kit", g.Role.CHILD),
                g.Beneficiary("Lou", g.Role.CHILD),
            ),
        )
    }
    people = _types(records)
    assert {k: v.mint8_code for k, v in people.items()} == {
        "Kit": "unclassified:child",
        "Lou": "unclassified:child",
        "Mia": "widower",
    }
    assert {v.auxiliary_amount for v in people.values()} == {F(500)}
    assert people["Mia"].beneficiary_type == "mother_father"


def test_refused_household_keeps_everyone():
    records = _al_and_bea()
    kit = g.Beneficiary("Kit", g.Role.CHILD)
    records = {
        "al": g.HouseholdRecord("Al", records["al"].state, (kit,)),
        "bea": g.HouseholdRecord("Bea", records["bea"].state, (kit,)),
    }
    people = _types(records)
    assert list(people) == ["Al", "Bea", "Kit"]
    for person in people.values():
        assert person.status == "refused"
        assert person.reason == "combined_family_maximum"
        assert person.mint8_code == "unclassified:combined_family_maximum"
        assert person.beneficiary_type is None
        assert person.own_amount is person.auxiliary_amount is None
    assert [p.own_record_here for p in people.values()] == [True, True, False]


def test_the_payment_rules_own_reason_is_kept():
    offset = g.RecordCondition.WORKERS_COMPENSATION_OFFSET
    state = _retired(2000, 3500, 1955, conditions={offset})
    al = _types({"al": g.HouseholdRecord("Al", state)})["Al"]
    assert al.reason == "workers_compensation_offset"
    assert al.mint8_code == "unclassified:workers_compensation_offset"


def test_disability_ends_at_full_retirement_age():
    records = {"di": g.HouseholdRecord("Di", _disabled(1500, 2250, 1956))}
    march = _types(records, g.YearMonth(2023, 3))["Di"]
    assert (march.status, march.mint8_code) == (
        "typed",
        "disabled_worker_only",
    )
    april = _types(records, g.YearMonth(2023, 4))["Di"]
    assert (april.status, april.reason) == (
        "refused",
        "disability_past_full_retirement_age",
    )


@pytest.mark.parametrize(
    ("born", "last", "first"),
    [
        # 66 on 31 December 2020, for those born on 1 January 1955.
        (1954, (2020, 11), (2020, 12)),
        # 67 on 31 December 2027, for those born on 1 January 1961.
        (1960, (2027, 11), (2027, 12)),
    ],
)
def test_each_cohort_has_its_own_full_retirement_age(born, last, first):
    records = {"di": g.HouseholdRecord("Di", _disabled(1500, 2250, born))}
    assert _types(records, g.YearMonth(*last))["Di"].status == "typed"
    assert _types(records, g.YearMonth(*first))["Di"].status == "refused"


def _di_and_kit(born, maximum=800):
    kit = g.Beneficiary("Kit", g.Role.CHILD)
    return {
        "di": g.HouseholdRecord("Di", _disabled(800, maximum, born), (kit,))
    }


def test_unpaid_child_is_counted():
    people = _types(_di_and_kit(1980))
    assert people["Di"].beneficiary_type == "disabled_worker"
    kit = people["Kit"]
    assert (kit.status, kit.reason) == ("unpaid", "nothing_paid")
    assert kit.beneficiary_type is kit.mint8_code is None
    assert kit.own_amount == kit.auxiliary_amount == 0


def test_late_disability_refuses_the_family():
    people = _types(_di_and_kit(1950))
    assert {p.reason for p in people.values()} == {
        "disability_past_full_retirement_age"
    }
    assert {p.status for p in people.values()} == {"refused"}
    # The right record would have paid the child.
    retired = {
        "di": g.HouseholdRecord(
            "Di",
            _retired(800, 1200, 1950),
            (g.Beneficiary("Kit", g.Role.CHILD),),
        )
    }
    assert _types(retired)["Kit"].auxiliary_amount == F(400)


def test_deductions_refuse_everyone():
    records = {
        "al": g.HouseholdRecord(
            "Al",
            _retired(2000, 3000, 1955),
            (
                g.Beneficiary("Bea", g.Role.SPOUSE, birth_year=1955),
                g.Beneficiary("Kit", g.Role.CHILD),
            ),
        )
    }
    people = _types(records, worker_deductions={"Bea": F(100), "Kit": F(100)})
    assert [p.reason for p in people.values()] == ["deductions_applied"] * 3
    assert {p.status for p in people.values()} == {"refused"}


def test_a_deduction_from_nothing_refuses_everyone_too():
    """Di's maximum is her own benefit, so nothing is left for Sam."""
    records = _di_and_kit(1980)
    sam = g.Beneficiary("Sam", g.Role.SPOUSE_CHILD_IN_CARE, birth_year=1982)
    kit = records["di"].beneficiaries[0]
    records["di"] = g.HouseholdRecord("Di", records["di"].state, (kit, sam))
    no_care = g.BenefitDeduction(g.DeductionReason.NO_CHILD_IN_CARE)
    people = _types(records, deductions={"Sam": no_care})
    assert [p.reason for p in people.values()] == ["deductions_applied"] * 3


@pytest.mark.parametrize("charge", [F(0), 0.0, "0"])
def test_a_deduction_of_nothing_is_none(charge):
    """A marker of two benefits or a charge of $0 leaves the types alone."""
    marker = g.BenefitDeduction(g.DeductionReason.DUAL_ENTITLEMENT, F(400))
    people = _types(
        _al_and_bea(),
        deductions={"Bea": marker},
        worker_deductions={"Bea": charge},
    )
    assert people == _types(_al_and_bea())
    assert people["Bea"].beneficiary_type == "spouse"


def test_deductions_are_named_before_a_late_disability():
    records = _di_and_kit(1950)
    records["al"] = g.HouseholdRecord(
        "Al",
        _retired(2000, 3000, 1955),
        (g.Beneficiary("Bea", g.Role.SPOUSE, birth_year=1955),),
    )
    assert _types(records)["Di"].reason == (
        "disability_past_full_retirement_age"
    )
    people = _types(records, worker_deductions={"Bea": F(100)})
    assert list(people) == ["Al", "Bea", "Di", "Kit"]
    assert {p.reason for p in people.values()} == {"deductions_applied"}


# ---- smaller rules --------------------------------------------------------


def test_own_amounts_are_what_is_paid_and_not_the_pia():
    """Al began 36 months early, which costs 20 percent, and Bea 12."""
    al = g.OwnBenefit(OLD_AGE, F(2000), reduction_months=36, birth_year=1955)
    own = g.OwnBenefit(OLD_AGE, F(600), reduction_months=12, birth_year=1956)
    bea = g.Beneficiary(
        "Bea", g.Role.SPOUSE, own_benefit=own, own_benefit_first=True
    )
    state = g.RecordState(g.FamilyKind.RETIREMENT, F(2000), F(3500), worker=al)
    people = _types({"al": g.HouseholdRecord("Al", state, (bea,))})
    assert people["Al"].own_amount == F(1600)
    assert people["Bea"].own_amount == F(560)


def _late_row(own_pia):
    """Bea's disability benefit stands only on her row, past her age."""
    own = g.OwnBenefit(DISABILITY, F(own_pia), birth_year=1950)
    bea = g.Beneficiary(
        "Bea", g.Role.SPOUSE, own_benefit=own, own_benefit_first=True
    )
    kit = g.Beneficiary("Kit", g.Role.CHILD)
    return {
        "al": g.HouseholdRecord("Al", _retired(2000, 4000, 1950), (bea, kit))
    }


def test_late_disability_on_a_row_refuses_only_that_person_if_it_types():
    people = _types(_late_row(1200))
    assert people["Bea"].reason == "disability_past_full_retirement_age"
    assert people["Al"].status == people["Kit"].status == "typed"
    assert not people["Bea"].own_record_here
    paid = _types(_late_row(600))["Bea"]
    assert (paid.status, paid.beneficiary_type) == ("typed", "spouse")


@pytest.mark.parametrize(
    ("kind", "born", "expected"),
    [
        (OLD_AGE, 1950, "retired_worker"),
        (DISABILITY, 1980, "disabled_worker"),
        (DISABILITY, None, "disabled_worker"),
    ],
)
def test_other_benefits_on_a_row_stand(kind, born, expected):
    records = _late_row(1200)
    own = g.OwnBenefit(kind, F(1200), birth_year=born)
    bea = g.Beneficiary(
        "Bea", g.Role.SPOUSE, own_benefit=own, own_benefit_first=True
    )
    records["al"] = g.HouseholdRecord("Al", records["al"].state, (bea,))
    people = _types(records)
    assert people["Bea"].beneficiary_type == expected
    assert people["Bea"].own_amount == F(1200)


def test_a_late_worker_is_refused_even_when_paid_as_a_spouse():
    """Half of 3,000 less Di's own 900 would pay her 600 from Al's record."""
    own = g.OwnBenefit(DISABILITY, F(900), birth_year=1950)
    di = g.Beneficiary(
        "Di", g.Role.SPOUSE, own_benefit=own, own_benefit_first=True
    )
    kit = g.Beneficiary("Kit", g.Role.CHILD)
    records = {
        "al": g.HouseholdRecord("Al", _retired(3000, 6000, 1950), (di,)),
        "di": g.HouseholdRecord("Di", _disabled(900, 1350, 1950), (kit,)),
    }
    row = _outcome(records).benefits.records["al"].by_id()["Di"]
    assert row.auxiliary_payable == F(600)
    people = _types(records)
    assert people["Al"].status == "typed"
    assert people["Di"].reason == people["Kit"].reason
    assert people["Di"].reason == "disability_past_full_retirement_age"


def test_a_late_record_refuses_people_with_a_record_of_their_own():
    records = _al_and_bea()
    spouse = records["al"].beneficiaries
    records["al"] = g.HouseholdRecord(
        "Al", _disabled(2000, 3000, 1950), spouse
    )
    people = _types(records)
    for person in people.values():
        assert person.reason == "disability_past_full_retirement_age"
        assert person.own_record_here


def test_a_birth_year_on_another_record_counts():
    """Di's own record has no birth year; her row on Al's record has one."""
    own = g.OwnBenefit(DISABILITY, F(700))
    records = {
        "al": g.HouseholdRecord(
            "Al",
            _retired(1000, 1800, 1950),
            (
                g.Beneficiary(
                    "Di",
                    g.Role.SPOUSE,
                    own_benefit=own,
                    own_benefit_first=True,
                    birth_year=1950,
                ),
            ),
        ),
        "di": g.HouseholdRecord("Di", _disabled(700, 1050)),
    }
    people = _types(records)
    assert people["Di"].reason == "disability_past_full_retirement_age"
    assert people["Al"].status == "typed"
    alone = {"di": records["di"]}
    assert _types(alone)["Di"].beneficiary_type == "disabled_worker"


def _al_unclaimed_and_dee(*conditions):
    state = g.RecordState(
        g.FamilyKind.RETIREMENT,
        F(2000),
        F(3500),
        conditions={g.RecordCondition.WORKER_NOT_ENTITLED, *conditions},
        worker_birth_year=1958,
    )
    dee = g.Beneficiary(
        "Dee",
        g.Role.DIVORCED_SPOUSE,
        birth_year=1955,
        child_in_care=False,
        first_entitlement_child_in_care=False,
    )
    return {"al": g.HouseholdRecord("Al", state, (dee,))}


def test_a_worker_who_has_not_claimed_is_not_listed():
    records = _al_unclaimed_and_dee()
    people = _types(records)
    assert list(people) == ["Dee"]
    assert people["Dee"].mint8_code == "spousal"
    assert people["Dee"].auxiliary_amount == F(1000)
    table = type_table(people.values(), {"Dee": 1})
    assert table["person_id"].tolist() == ["Dee"]
    with pytest.raises(BeneficiaryTypeError, match="other people: 1$"):
        type_table(people.values(), {"Dee": 1, "Al": 1})
    refused = _types(_al_unclaimed_and_dee(OFFSET))
    assert list(refused) == ["Dee"]
    assert refused["Dee"].reason == "workers_compensation_offset"


def test_an_unclaimed_worker_paid_on_another_record_is_listed():
    al = g.Beneficiary(
        "Al", g.Role.WIDOW, birth_year=1958, child_in_care=False
    )
    dead = _dead(1500, 2700, insured_at_death=g.InsuredAtDeath.FULLY)
    records = _al_unclaimed_and_dee() | {
        "cora": g.HouseholdRecord("Cora", dead, (al,))
    }
    people = _types(records)
    assert list(people) == ["Al", "Dee"]
    al = people["Al"]
    assert (al.status, al.beneficiary_type) == ("typed", "widow")
    assert (al.own_amount, al.auxiliary_amount) == (F(0), F(1500))
    # His own record pays him nothing, so it isn't his here.
    assert not al.own_record_here
    refused = _types(records | _al_unclaimed_and_dee(OFFSET))
    assert [person.status for person in refused.values()] == ["refused"] * 2


def _widow_family(role, **fields):
    return {
        "dan": g.HouseholdRecord(
            "Dan",
            _dead(1000, 1800, insured_at_death=g.InsuredAtDeath.FULLY),
            (
                g.Beneficiary("Win", role, **fields),
                g.Beneficiary("Kit", g.Role.CHILD),
            ),
        )
    }


def test_a_disabled_surviving_divorced_spouse_is_a_widower():
    win = _types(
        _widow_family(
            g.Role.DISABLED_SURVIVING_DIVORCED_SPOUSE, child_in_care=False
        )
    )["Win"]
    assert (win.status, win.mint8_code) == ("typed", "widower")
    assert win.beneficiary_type == "disabled_surviving_divorced_spouse"
    # 71.5 percent of $1,000, like a disabled widow.
    assert win.auxiliary_amount == F(715)


def test_a_role_outside_the_table_refuses_that_person(monkeypatch):
    records = _widow_family(
        g.Role.DISABLED_SURVIVING_DIVORCED_SPOUSE, child_in_care=False
    )
    codes = {k: v for k, v in MINT8_CODES.items() if k != "child"}
    monkeypatch.setattr(bt, "MINT8_CODES", codes)
    people = _types(records)
    assert (people["Kit"].status, people["Kit"].reason) == (
        "refused",
        "role_without_type",
    )
    assert people["Kit"].mint8_code == "unclassified:role_without_type"
    assert people["Kit"].auxiliary_amount is None
    assert people["Win"].status == "typed"


def test_a_role_outside_the_table_comes_last(monkeypatch):
    codes = dict(MINT8_CODES)
    del codes["child"], codes["spouse"]
    monkeypatch.setattr(bt, "MINT8_CODES", codes)
    # Kit is paid as a child, on a record past full retirement age.
    late = _types(_di_and_kit(1950, 1200))["Kit"]
    assert late.reason == "disability_past_full_retirement_age"
    # Bea is a spouse in name only: Al's record pays her nothing.
    unpaid = _types(_al_and_bea("1000"))["Bea"]
    assert unpaid.beneficiary_type == "retired_worker"
    # Paid as a spouse, she isn't a retired worker instead.
    assert _types(_al_and_bea())["Bea"].reason == "role_without_type"


def test_payment_type_puts_a_paid_role_first():
    spouse = g.Role.SPOUSE
    assert payment_type(OLD_AGE, F(600), spouse, F(400)) == "spouse"
    assert payment_type(OLD_AGE, F(600), spouse, F(0)) == "retired_worker"
    assert payment_type(DISABILITY, F(1), None, F(0)) == "disabled_worker"
    assert payment_type(None, F(0), spouse, F(0)) is None
    assert payment_type(None, F(0), None, F(0)) is None
    for bad in (
        ("old_age", F(1), None, F(0)),
        (OLD_AGE, F(1), "spouse", F(0)),
        (None, F(1), None, F(0)),
        (None, F(0), None, F(1)),
        (OLD_AGE, F(-1), None, F(0)),
        (OLD_AGE, float("nan"), None, F(0)),
    ):
        with pytest.raises(BeneficiaryTypeError):
            payment_type(*bad)


def test_codes_are_the_tables_own():
    published = {
        code
        for category in BENEFIT_TYPE_DIMENSION.categories
        for code in category.codes
    }
    own = {c for c in MINT8_CODES.values() if ":" not in c}
    assert own == {
        "retired_worker_only",
        "disabled_worker_only",
        "spousal",
        "widower",
    }
    assert own <= published
    assert MINT8_CODES["child"] == "unclassified:child"
    assert MINT8_CODES["parent"] == "unclassified:parent"
    roles = {role.value for role in g.Role}
    roles |= {"retired_worker", "disabled_worker"}
    assert roles == set(MINT8_CODES)


# ---- changed records are priced again -------------------------------------


def _pat_and_dee(*conditions, worker="Pat"):
    """Pat's own 1,800, and half of it for a divorced spouse."""
    state = _retired(1800, 3150, conditions=set(conditions))
    dee = g.Beneficiary(
        "Dee",
        g.Role.DIVORCED_SPOUSE,
        child_in_care=False,
        first_entitlement_child_in_care=False,
    )
    return {"pat": g.HouseholdRecord(worker, state, (dee,))}


def _amounts(people):
    return {
        name: (
            person.beneficiary_type,
            person.own_amount,
            person.auxiliary_amount,
        )
        for name, person in people.items()
    }


def test_a_paid_worker_is_there_and_an_unclaimed_one_is_not():
    dee = ("divorced_spouse", 0, 900)
    claimed = _amounts(_types(_pat_and_dee()))
    assert claimed == {"Pat": ("retired_worker", 1800, 0), "Dee": dee}
    unclaimed = _pat_and_dee(g.RecordCondition.WORKER_NOT_ENTITLED)
    assert _amounts(_types(unclaimed)) == {"Dee": dee}


def test_a_benefit_belongs_to_the_worker_on_the_record():
    people = _amounts(_types(_pat_and_dee(worker="Quin")))
    assert set(people) == {"Quin", "Dee"}
    assert people["Quin"] == ("retired_worker", 1800, 0)


@pytest.mark.parametrize(
    ("own", "expected"),
    [
        (None, ("spouse", "spousal", 0, 900)),
        (0, ("spouse", "spousal", 0, 900)),
        (1000, ("retired_worker", "retired_worker_only", 1000, 0)),
    ],
)
def test_a_declared_own_benefit_is_priced(own, expected):
    fields = {}
    if own is not None:
        fields = {
            "own_benefit": g.OwnBenefit(OLD_AGE, F(own)),
            "own_benefit_first": True,
        }
    sue = g.Beneficiary("Sue", g.Role.SPOUSE, **fields)
    records = {"pat": g.HouseholdRecord("Pat", _retired(1800, 3150), (sue,))}
    sue = _types(records)["Sue"]
    assert expected == (
        sue.beneficiary_type,
        sue.mint8_code,
        sue.own_amount,
        sue.auxiliary_amount,
    )


# ---- calls that stop ------------------------------------------------------


def test_only_priced_households_are_read():
    records = _al_and_bea()
    outcome = _outcome(records)
    for bad in (None, records, outcome, outcome.benefits):
        with pytest.raises(BeneficiaryTypeError, match="PricedHousehold"):
            household_types(bad)


def test_an_age_that_the_parameters_lack_stops_the_call():
    later = ssa_params(fra_months_by_birth_year=[(1970, 804)])
    records = _di_and_kit(1960)
    records["ed"] = g.HouseholdRecord("Ed", _disabled(900, 1350, 1965))
    with pytest.raises(BeneficiaryTypeError, match="age: 2$"):
        _types(records, params=later)


def test_table_keeps_everyone_with_their_weight():
    people = [*_types(_al_and_bea()).values()]
    people += _types(_di_and_kit(1980)).values()
    weights = {"Kit": 5, "Di": 4.0, "Bea": F(3), "Al": 2}
    table = type_table(people, weights)
    assert table["person_id"].tolist() == ["Al", "Bea", "Di", "Kit"]
    assert table["weight"].tolist() == [2.0, 3.0, 4.0, 5.0]
    assert table["own_amount"].dtype == np.float64
    assert table["auxiliary_amount"].tolist() == [0.0, 400.0, 0.0, 0.0]
    counts = count_types(table)
    assert counts["people"].sum() == 4
    assert counts["weight"].sum() == 14
    unpaid = counts.loc[counts["status"].eq("unpaid")]
    assert unpaid["reason"].tolist() == ["nothing_paid"]
    assert unpaid["beneficiary_type"].isna().all()
    for bad in (
        {**weights, "Zed": 1},
        {"Al": 1},
        {**weights, "Al": -1},
        {**weights, "Al": float("inf")},
        {**weights, "Al": float("nan")},
        {**weights, "Al": True},
        {**weights, "Al": "1"},
        [*weights],
    ):
        with pytest.raises(BeneficiaryTypeError) as caught:
            type_table(people, bad)
        for name in (*weights, "Zed"):
            assert name not in str(caught.value)
    with pytest.raises(BeneficiaryTypeError, match="twice: 1$"):
        type_table([*people, people[0], people[0]], weights)
    with pytest.raises(BeneficiaryTypeError, match="weight: 3; .*people: 1$"):
        type_table(people, {"Al": 1, "Zed": 1})
    empty = type_table([], {})
    assert empty.empty and count_types(empty).empty


def _marks(records):
    """Each person's own amount and own-record mark in the exported table."""
    people = household_types(PricedHousehold(records, JUNE, PARAMS))
    table = type_table(people, {p.person_id: 1 for p in people})
    columns = ("own_amount", "own_record_here")
    return dict(
        zip(
            table["person_id"],
            zip(*(table[name].tolist() for name in columns), strict=True),
            strict=True,
        )
    )


def test_an_own_benefit_from_elsewhere_has_no_record_here():
    """It's declared on the worker's record, and no record here pays it."""
    sue = g.Beneficiary(
        "Sue",
        g.Role.SPOUSE,
        own_benefit=g.OwnBenefit(OLD_AGE, F(720)),
        own_benefit_first=True,
    )
    records = {"pat": g.HouseholdRecord("Pat", _retired(1800, 3150), (sue,))}
    assert _marks(records) == {"Pat": (1800.0, True), "Sue": (720.0, False)}


def test_an_own_benefit_of_zero_can_have_its_record_here():
    marks = _marks(_al_and_bea("0"))
    assert marks == {"Al": (2000.0, True), "Bea": (0.0, True)}


def test_refused_people_keep_the_mark_of_their_record():
    records = _di_and_kit(1956, 2250)
    state = replace(records["di"].state, conditions={OFFSET})
    marks = _marks({"di": replace(records["di"], state=state)})
    assert {name: mark for name, (_, mark) in marks.items()} == {
        "Di": True,
        "Kit": False,
    }


def test_people_whose_role_has_no_type_keep_the_mark(monkeypatch):
    codes = dict(MINT8_CODES)
    del codes["child"], codes["spouse"]
    monkeypatch.setattr(bt, "MINT8_CODES", codes)
    records = _al_and_bea(extra=(g.Beneficiary("Kit", g.Role.CHILD),))
    people = _types(records)
    assert people["Bea"].reason == people["Kit"].reason == "role_without_type"
    marks = {name: mark for name, (_, mark) in _marks(records).items()}
    assert marks == {"Al": True, "Bea": True, "Kit": False}


def test_fractional_weights_stay_whole():
    people = [*_types(_al_and_bea()).values()]
    people += _types(_di_and_kit(1980)).values()
    weights = {"Al": F(1, 2), "Bea": F(3, 2), "Di": 0.25, "Kit": F(5, 4)}
    counts = count_types(type_table(people, weights))
    found = {
        code if isinstance(code, str) else reason: weight
        for code, reason, weight in zip(
            counts["beneficiary_type"],
            counts["reason"],
            counts["weight"],
            strict=True,
        )
    }
    assert found == {
        "retired_worker": 0.5,
        "spouse": 1.5,
        "disabled_worker": 0.25,
        "nothing_paid": 1.25,
    }


def test_the_order_of_people_changes_no_sum():
    weights = {"Ann": 0.01, "Ben": 0.05, "Cat": 0.15}
    sums = set()
    for order in permutations(weights):
        rows = [
            _types({"own": g.HouseholdRecord(name, _retired(900, 1350))})[name]
            for name in order
        ]
        (weight,) = count_types(type_table(rows, weights))["weight"]
        sums.add(float(weight))
    assert sums == {0.21}


def test_a_refused_person_has_no_amounts_in_the_table():
    people = _types(_di_and_kit(1950)).values()
    table = type_table(people, {"Di": 1, "Kit": 1})
    assert table[["own_amount", "auxiliary_amount"]].isna().all(axis=None)


# ---- properties and the independent comparison ----------------------------


def _money(rng, low, high):
    return F(int(rng.integers(low * 10, high * 10)), 10)


def _living_member(rng, name, role, records):
    """Draw one auxiliary on a living worker's record."""
    if role is g.Role.CHILD:
        return g.Beneficiary(name, role)
    born = int(rng.integers(1950, 1960))
    fields = {"birth_year": born}
    if role is g.Role.DIVORCED_SPOUSE:
        fields |= {
            "child_in_care": False,
            "first_entitlement_child_in_care": False,
        }
    if rng.random() < 0.5:
        kind = OLD_AGE if rng.random() < 0.8 else DISABILITY
        own = g.OwnBenefit(kind, _money(rng, 200, 1500), birth_year=born)
        fields |= {"own_benefit": own}
        if role is not g.Role.SPOUSE_CHILD_IN_CARE:
            fields |= {"own_benefit_first": True}
        if rng.random() < 0.6:
            state = (_retired if kind is OLD_AGE else _disabled)(
                own.pia, own.pia * 2, born
            )
            records[f"own {name}"] = g.HouseholdRecord(name, state)
    return g.Beneficiary(name, role, **fields)


def _survivor(rng, name, role):
    born = int(rng.integers(1945, 1955))
    fields = {}
    if role in (g.Role.WIDOW, g.Role.SURVIVING_DIVORCED_SPOUSE):
        fields = {"birth_year": born, "child_in_care": False}
        if rng.random() < 0.5:
            fields["own_benefit"] = g.OwnBenefit(
                OLD_AGE, _money(rng, 200, 3000), birth_year=born
            )
    elif role in (
        g.Role.DISABLED_WIDOW,
        g.Role.DISABLED_SURVIVING_DIVORCED_SPOUSE,
    ):
        fields = {"child_in_care": False}
    return g.Beneficiary(name, role, **fields)


LIVING = (
    g.Role.SPOUSE,
    g.Role.SPOUSE_CHILD_IN_CARE,
    g.Role.DIVORCED_SPOUSE,
    g.Role.CHILD,
)
SURVIVING = tuple(role for role in g.Role if role not in LIVING) + (
    g.Role.CHILD,
)


def _household(rng):
    records = {}
    pia = _money(rng, 400, 3000)
    maximum = F(int(pia * 10 * F(int(rng.integers(100, 189)), 100)), 10)
    size = int(rng.integers(0, 4))
    if rng.random() < 0.6:
        born = int(rng.integers(1945, 1962))
        retired = rng.random() < 0.6
        state = (_retired if retired else _disabled)(pia, maximum, born)
        roles = [LIVING[int(i)] for i in rng.integers(0, 4, size)]
        members = tuple(
            _living_member(rng, f"M{i}", role, records)
            for i, role in enumerate(roles)
        )
        records["main"] = g.HouseholdRecord("W", state, members)
        if g.Role.CHILD in roles and rng.random() < 0.3:
            child = members[roles.index(g.Role.CHILD)]
            records["other"] = g.HouseholdRecord(
                "X", _retired(900, 1350, 1955), (child,)
            )
        return records
    roles = [SURVIVING[int(i)] for i in rng.integers(0, 7, max(size, 1))]
    state = _dead(pia, maximum, insured_at_death=g.InsuredAtDeath.FULLY)
    records["main"] = g.HouseholdRecord(
        "W",
        state,
        tuple(_survivor(rng, f"M{i}", r) for i, r in enumerate(roles)),
    )
    return records


@pytest.fixture(scope="module")
def drawn():
    rng = np.random.default_rng(20261224)
    households = []
    for _ in range(200):
        records = _household(rng)
        outcome = _outcome(records)
        households.append((records, outcome, _types(records)))
    return households


def test_drawn_households_cover_every_role_and_status(drawn):
    roles = {
        member.role
        for records, _, _ in drawn
        for record in records.values()
        for member in record.beneficiaries
    }
    assert roles == set(g.Role)
    people = [p for _, _, types in drawn for p in types.values()]
    assert {p.status for p in people} == {"typed", "unpaid", "refused"}
    typed = {p.beneficiary_type for p in people} - {None}
    assert typed == set(MINT8_CODES)
    assert {p.reason for p in people if p.status == "refused"} == {
        "combined_family_maximum",
        "disability_past_full_retirement_age",
    }


def test_everybody_appears_once_and_counts_add_up(drawn):
    rng = np.random.default_rng(5)
    for records, _, types in drawn:
        expected = {
            record.worker_id
            for record in records.values()
            if record.state.kind is not g.FamilyKind.SURVIVOR
        } | {
            member.beneficiary_id
            for record in records.values()
            for member in record.beneficiaries
        }
        assert list(types) == sorted(expected)
        weights = {name: int(rng.integers(0, 1000)) for name in types}
        table = type_table(types.values(), weights)
        counts = count_types(table)
        assert counts["people"].sum() == len(expected)
        assert counts["weight"].sum() == sum(weights.values())


def test_amounts_add_up_to_the_records(drawn):
    compared = 0
    for _, outcome, types in drawn:
        if any(person.status == "refused" for person in types.values()):
            continue
        compared += 1
        paid = sum(
            person.auxiliary_amount
            + (person.own_amount if person.own_record_here else 0)
            for person in types.values()
        )
        assert paid == outcome.benefits.record_total
    assert compared > 50


def _components(records, outcome):
    """Read each person's amounts from the result, in the older names."""
    names = {
        "spouse": "spouse",
        "spouse_child_in_care": "spouse",
        "divorced_spouse": "spouse",
        "widow": "aged_widow",
        "surviving_divorced_spouse": "aged_widow",
        "disabled_widow": "disabled_widow",
    }
    kinds = {OLD_AGE: "retired_worker", DISABILITY: "disabled_worker"}
    found, left_out = {}, set()
    for record_id, family in outcome.benefits.records.items():
        record = records[record_id]
        if family.worker_benefit is not None:
            name = (
                "retired_worker"
                if family.kind is g.FamilyKind.RETIREMENT
                else "disabled_worker"
            )
            found.setdefault(record.worker_id, {})[name] = {
                "base": float(family.worker_benefit)
            }
        elif family.kind is not g.FamilyKind.SURVIVOR:
            found.setdefault(record.worker_id, {})
        declared = {m.beneficiary_id: m for m in record.beneficiaries}
        for row in family.beneficiaries:
            person = found.setdefault(row.beneficiary_id, {})
            if row.role.value not in names:
                left_out.add(row.beneficiary_id)
                continue
            person[names[row.role.value]] = {
                "base": float(row.auxiliary_payable)
            }
            if row.own_benefit is not None:
                own = declared[row.beneficiary_id].own_benefit
                person[kinds[own.kind]] = {"base": float(row.own_benefit)}
    return {k: v for k, v in found.items() if k not in left_out}


def test_codes_agree_with_the_older_mapping(drawn):
    records = _al_and_bea()
    outcome = _outcome(records)
    assert _components(records, outcome)["Bea"] == {
        "retired_worker": {"base": 600.0},
        "spouse": {"base": 400.0},
    }
    compared = set()
    # The maximum is Al's own amount, so nothing is left for his spouse.
    spouse = g.Beneficiary("Sue", g.Role.SPOUSE, birth_year=1955)
    unpaid = {"al": g.HouseholdRecord("Al", _retired(800, 800), (spouse,))}
    cases = [
        (records, outcome, _types(records)),
        (unpaid, _outcome(unpaid), _types(unpaid)),
        *drawn,
    ]
    for held, result, types in cases:
        if not result.supported:
            continue
        for name, components in _components(held, result).items():
            if types[name].status == "refused":
                continue
            assert benefit_type(components) == types[name].mint8_code
            compared.add(types[name].mint8_code)
    assert compared == {
        None,
        "retired_worker_only",
        "disabled_worker_only",
        "spousal",
        "widower",
    }


def test_the_table_has_plain_columns():
    table = type_table(_types(_al_and_bea()).values(), {"Al": 1, "Bea": 1})
    assert list(table) == [
        "person_id",
        "status",
        "beneficiary_type",
        "mint8_code",
        "reason",
        "own_amount",
        "auxiliary_amount",
        "own_record_here",
        "weight",
    ]
    assert isinstance(table, pd.DataFrame)
