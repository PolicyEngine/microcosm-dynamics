"""Extra cases, worked out apart from the change."""
import random
from decimal import Decimal
from fractions import Fraction as F

import numpy as np
import pandas as pd
import pytest

from populace_dynamics import benefit_rules as rules
from populace_dynamics import projected_deaths_check as check
from populace_dynamics.track_b import gross_benefits as g

from .track_b_gross_benefit_support import ssa_params

P = ssa_params()


def family(his, hers, own_early, own_late, early, birth, first):
    own = g.OwnBenefit(g.OwnBenefitKind.OLD_AGE, hers, reduction_months=own_early, delayed_credit_months=own_late, birth_year=birth)
    top = g.retirement_survivor_family_maximum(his, eligibility_year=2015, params=P)
    state = g.RecordState(g.FamilyKind.RETIREMENT, his, top, worker=g.OwnBenefit(g.OwnBenefitKind.OLD_AGE, his))
    s = g.Beneficiary("spouse", g.Role.SPOUSE, reduction_months=early, own_benefit=own, own_benefit_first=first, birth_year=birth)
    out = g.family_benefits(state, [s], payment_month=g.YearMonth(2024, 12), params=P, standalone=True)
    return out.by_id()["spouse"].auxiliary_payable


@pytest.mark.parametrize("first", [True, False])
def test_couples_near_the_edges(first):
    draw = random.Random(9)
    odd = paid = none = 0
    for _ in range(1500):
        birth = draw.choice([1943, 1948, 1954, 1956, 1958, 1960])
        fra = P.fra_months(birth)
        his = F(draw.randrange(5_000, 40_000), 10)
        near = his / 2 + F(draw.randrange(-30, 10), 10)
        hers = draw.choice([F(int(near * 10), 10), F(draw.randrange(10, 15_000), 10)])
        own_claim = draw.randrange(744, 841)
        claim = draw.randrange(own_claim, 841) if first else draw.randrange(744, own_claim + 1)
        early, late = max(0, fra - own_claim), max(0, own_claim - fra)
        months = max(0, fra - claim)
        base, full = g.worker_age_adjusted(hers, early, late, birth, P)
        mine = rules.spouse_excess(his, hers, full, base, months, P, own_benefit_first=first)
        assert g.floor_dime(mine) == family(his, hers, early, late, months, birth, first)
        odd += his * 10 % 2 == 1 and mine > 0
        paid += mine > 0
        none += 2 * hers >= his
    print("COUPLES", first, odd, paid, none)
    assert min(odd, paid, none) > 20


def test_credits_month_by_month():
    for birth in (1943, 1950, 1955, 1958, 1960):
        fra = P.fra_months(birth)
        for insured in (0, 744, fra - 1, fra, fra + 1, 820, 839, 840, 841, 860):
            for month in range(max(744, insured), 870, 3):
                counted = sum(fra <= m < 840 and m >= insured for m in range(744, month))
                want = 1 + F(8, 1200) * counted
                got = rules.unclaimed_death_factor(month, fully_insured_from=insured, birth_year=birth, params=P)
                assert got == want
                claim = rules.retired_factor(month, at_fra=False, fully_insured_from=insured, birth_year=birth, params=P)
                assert claim == want if month >= fra else claim < 1


def piece(year, ids, dead=(), **more):
    ids = list(ids)
    base = {"person_id": ids, "cal_year": year, "sex": "male", "age": 65, "weight": 10.0, "death": [i in dead for i in ids]}
    return pd.DataFrame(base | more)


@pytest.mark.parametrize("kind", ["Int64", "UInt8", "float64", "float32", "Float64", "category"])
def test_kinds_of_right_columns_pass(kind):
    frames = [piece(2010, range(5), (1,)), piece(2011, (0, 2, 3, 4)).astype({"age": kind})]
    out = check.from_mortality_slices(frames)
    assert out["people"].tolist() == [50.0, 40.0] and out["deaths"].tolist() == [10.0, 0.0]


@pytest.mark.parametrize("kind", ["string", "category", object])
def test_kinds_of_right_sexes_pass(kind):
    out = check.from_mortality_slices([piece(2010, range(5), (1,)).astype({"sex": kind})])
    assert out["deaths"].tolist() == [10.0]


@pytest.mark.parametrize("change", [
    {"age": pd.array([True] * 2, dtype="boolean")},
    {"age": pd.array([65, None], dtype="Int64")},
    {"weight": pd.array([True] * 2, dtype="boolean")},
    {"weight": pd.array([1.0, None], dtype="Float64")},
    {"death": pd.array([True, None], dtype="boolean")},
    {"person_id": pd.array([1, None], dtype="Int64")},
    {"sex": pd.array(["male", None], dtype="string")},
    {"age": [65, Decimal("NaN")]}, {"age": [65, 65 + 0j]}, {"age": [65, np.datetime64("2010-01-01")]},
])
def test_kinds_of_wrong_columns_are_refused(change):
    bad = piece(2011, (8, 9)).assign(**change)
    for frames in ([bad], [piece(2010, range(5)), bad], [bad, piece(2010, range(5)).astype(object)]):
        with pytest.raises(check.DeathCheckRefused) as caught:
            check.from_mortality_slices(frames)
        assert caught.value.reason == "value_unusable"


def test_death_with_a_yes_of_a_nullable_kind_passes():
    frame = piece(2010, (1, 2)).assign(death=pd.array([True, False], dtype="boolean"))
    assert check.from_mortality_slices([frame])["deaths"].tolist() == [10.0]


def test_ids_of_other_kinds_are_the_same_person_after_death():
    for kind in ("uint8", "Int64", object):
        later = piece(2012, (1,)).astype({"person_id": kind})
        with pytest.raises(check.DeathCheckRefused) as caught:
            check.from_mortality_slices([later, piece(2010, (1, 2), (1,))])
        assert caught.value.reason == "row_after_death"


def test_a_log_of_right_kinds_passes():
    log = pd.DataFrame({"sex": ["male"], "band_lower": [70], "band_upper": [70], "weight": [5], "expected_deaths_applied": [1]}, index=[4])
    out = check.from_cell_log({np.int64(2012): log, 2011: log.astype({"weight": "UInt8", "band_lower": float}), 2013: log[:0]})
    assert out["year"].tolist() == [2011, 2012] and out["people"].tolist() == [5.0, 5.0]


def test_a_log_with_repeated_labels_and_a_later_bad_one():
    log = pd.DataFrame({"sex": ["male", "female"], "band_lower": [70, 70], "band_upper": [70, 70], "weight": [5, 6], "expected_deaths_applied": [1, 2]}, index=[4, 4])
    out = check.from_cell_log({2012: log, 2011: log})
    assert out["people"].tolist() == [6.0, 5.0, 6.0, 5.0]
    for name in ("weight", "expected_deaths_applied"):
        with pytest.raises(check.DeathCheckRefused):
            check.from_cell_log({2012: log, 2011: log.assign(**{name: [True, True]})})


def test_an_empty_slice_of_any_kind_changes_nothing():
    empty = piece(2012, (1,)).assign(age=True, weight=False, death=1)[:0]
    alone = check.from_mortality_slices([piece(2010, range(5), (1,))])
    beside = check.from_mortality_slices(s for s in [empty, piece(2010, range(5), (1,)), empty])
    pd.testing.assert_frame_equal(alone, beside)


def test_a_whole_life_in_slices_like_the_engines():
    draw, alive, slices, dead = random.Random(3), {i: 40 + i % 50 for i in range(400)}, [], 0
    for year in range(2010, 2040):
        died = {i for i in alive if draw.random() < 0.05}
        frame = pd.DataFrame({"person_id": list(alive), "age": list(alive.values()), "sex": ["male" if i % 2 else "female" for i in alive], "weight": 2.5})
        frame["cal_year"], frame["death"] = year, frame["person_id"].isin(died)
        slices.append(frame.assign(exposure=1.0))
        dead += len(died)
        alive = {i: a + 1 for i, a in alive.items() if i not in died} | {1000 * year + j: 30 for j in range(5)}
    draw.shuffle(slices)
    out = check.from_mortality_slices(slices)
    assert out["deaths"].sum() == 2.5 * dead
    assert out["people"].sum() == 2.5 * sum(map(len, slices))


def test_hand_cases():
    def extra(first, his=2000, hers=600, paid=600, base=600, months=36):
        return rules.spouse_excess(his, hers, paid, base, months, P, own_benefit_first=first)
    assert extra(False) == 150 and extra(True) == 300
    # An own benefit with credits, or cut, comes off as it is paid.
    assert extra(False, paid=744) == 6 and extra(False, paid=480, base=480) == 270
    assert extra(False, hers=1000, paid=700, base=700) == 0
    assert extra(False, hers=999.9, paid=700, base=700) == 50
    assert extra(True, his=2000.10, months=4) == F("388.8888888888888888888888888888888888888889").limit_denominator(1000)
    assert extra(True, his=2000.10, hers=1000, paid=1000, base=1000, months=0) == 0


def test_the_label_on_a_name_of_another_kind():
    for sex in (np.str_("male"), "male"):
        out = check.from_mortality_slices([piece(2010, range(3)).astype({"sex": object}).assign(sex=[sex] * 3)])
        assert {type(s) for s in out["sex"]} == {str}
