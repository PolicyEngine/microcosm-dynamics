"""Hand cases on INVENTED people: whose benefit, claimed when, cut by what.

Amounts are dollars of 2024. The full retirement ages, the early cuts and
the yearly credits are those of 42 U.S.C. 402(q), 402(w) and 416(l), typed
in here. Every person and every count of awards is made up.
"""

import json

import pandas as pd
import pytest

from populace_dynamics.claiming import load_claim_age_reference
from populace_dynamics.ss.params import SSAParameters
from populace_dynamics.starting_stock import (
    CLAIM_OUTCOMES,
    AwardCounts,
    award_counts,
    claim_age_posterior,
    claim_month,
)
from populace_dynamics.starting_stock.assembly import (
    LimitCount,
    StockAssemblyError,
    assemble_starting_stock,
)

_FULL_AGE = {1900: 780, 1938: 782, 1939: 784, 1940: 786, 1941: 788}
_FULL_AGE |= {1942: 790, 1943: 792, 1955: 794, 1956: 796, 1957: 798}
_FULL_AGE |= {1958: 800, 1959: 802, 1960: 804}
_CREDIT = {1900: 0.01, 1917: 0.03, 1925: 0.035, 1927: 0.04, 1929: 0.045}
_CREDIT |= {1931: 0.05, 1933: 0.055, 1935: 0.06, 1937: 0.065}
_CREDIT |= {1939: 0.07, 1941: 0.075, 1943: 0.08}
LAW = SSAParameters(
    nawi={},
    wage_base={},
    pia_factors=(0.9, 0.32, 0.15),
    fra_months_by_birth_year=list(_FULL_AGE.items()),
    early_monthly_rates=(5 / 900, 5 / 1200),
    early_first_bracket_months=36,
    delayed_credit_by_birth_year=list(_CREDIT.items()),
    pe_us_revision="INVENTED",
)
#: 20 CFR 404.430: a year's lower and higher exempt amounts.
EXEMPT = {2022: (19560, 51960), 2023: (21240, 56520), 2024: (22320, 59520)}


def claim_at(outcome):
    """INVENTED counts with every award at one outcome."""
    row = {name: int(name == outcome) for name in CLAIM_OUTCOMES}
    return AwardCounts(lambda sex, year: row)


def reader_rows(*rows):
    """INVENTED people; amounts are a month's, pay is the year's."""
    usual = dict(age=40, home=1, year=2024, pay=0.0, why=(0, 0), spouse=pd.NA)
    usual |= dict.fromkeys(("ret", "dis", "sur", "dep"), 0.0)
    made = pd.DataFrame([usual | row for row in rows])
    return pd.DataFrame(
        {
            "person_id": range(1, len(made) + 1),
            "household_id": made.home,
            "age": made.age,
            "age_top_code": "none",
            "is_female": True,
            "source_year": made.year,
            "spouse_person_id": made.spouse.astype("Int64"),
            "person_weight": 2.5,
            "employment_income": made.pay,
            "self_employment_income": 0.0,
            "social_security_retirement": 12 * made.ret,
            "social_security_disability": 12 * made.dis,
            "social_security_survivors": 12 * made.sur,
            "social_security_dependents": 12 * made.dep,
            "cps_ss_reason_1": [why[0] for why in made.why],
            "cps_ss_reason_2": [why[1] for why in made.why],
        }
    )


def stock_of(*rows, outcome="62", **options):
    options = {
        "payment_year": 2024,
        "cola_rates": dict.fromkeys(range(1900, 2025), 0.0),
        "params": LAW,
        "award_counts": claim_at(outcome),
        "age_shares": lambda *_: {},
        "earnings_test_limits": EXEMPT,
        "seed": 1,
    } | options
    return assemble_starting_stock(reader_rows(*rows), **options)


def counted(stock, name):
    return stock.limits[name].rows


@pytest.mark.parametrize(
    "pay, left",
    [
        # 2,000 less 30 percent is 16,800 a year, less half of 17,680.
        (40_000.0, 7_960.0),
        # She earned it from January to June and claimed in July: nothing
        # was cut. Adding 18,840 back would give 3,242.86 a month.
        (60_000.0, 8_400.0),
    ],
)
def test_pay_above_the_limit_leaves_no_full_benefit(pay, left):
    stock = stock_of(dict(age=64, ret=left / 12, pay=pay, why=(1, 0)))
    worker = stock.persons.iloc[0]
    assert worker.limit_earnings_test
    assert pd.isna(worker.pia_in_payment_year)
    assert pd.isna(worker.pia_at_eligibility)
    assert worker.claim_factor == pytest.approx(0.7)
    assert 12 * worker.monthly_retirement == pytest.approx(left)
    assert stock.limits["earnings_test"] == LimitCount(1, 2.5)


def test_a_working_widow_is_flagged():
    # 18,000 less half of 40,000 less 22,320.
    stock = stock_of(dict(age=62, sur=9_160 / 12, pay=40_000.0, why=(3, 0)))
    assert stock.persons.limit_earnings_test.tolist() == [True]
    assert counted(stock, "earnings_test") == 1


def test_disability_dollars_have_no_earnings_test():
    stock = stock_of(dict(age=58, dis=900.0, pay=60_000.0, why=(2, 0)))
    assert not stock.persons.limit_earnings_test.any()


@pytest.mark.parametrize(
    "age, why, kind",
    [
        (58, (2, 6), "disabled_on_another_record"),
        (58, (5, 2), "disabled_on_another_record"),
        (58, (2, 4), "disabled_worker"),
        (49, (2, 3), "disabled_worker"),
        (50, (2, 3), "disabled_on_another_record"),
        # Full retirement age 66 and 8 months, so in March 2025 with a
        # birthday in July, and 66 and 6, so in January 2024.
        (66, (2, 3), "disabled_on_another_record"),
        (67, (2, 3), "disabled_worker"),
        (70, (2, 6), "disabled_on_another_record"),
        (58, (2, 0), "disabled_worker"),
    ],
)
def test_whose_disability_benefit(age, why, kind):
    stock = stock_of(dict(age=age, dis=900.0, why=why))
    person = stock.persons.iloc[0]
    own = kind == "disabled_worker"
    assert person.worker_type == kind
    assert person.monthly_disability == 900
    assert person.pia_in_payment_year == 900 if own else True
    assert pd.isna(person.pia_in_payment_year) != own
    assert pd.isna(person.claim_factor) != own
    assert counted(stock, "disability_record_assumed_own") == own
    assert counted(stock, "disability_after_early_claim") == (
        own and age >= 62
    )


def test_a_claim_at_full_retirement_age_has_no_cut():
    row = stock_of(dict(age=67, ret=2000.0), outcome="66_at_fra").persons
    worker = row.iloc[0]
    assert worker.claim_age_months == 798
    assert worker.claim_factor == 1
    assert worker.pia_in_payment_year == 2000
    assert worker.claim_at_fra
    assert worker.claim_year == 2023


def test_claim_columns_of_a_retired_worker():
    worker = stock_of(dict(age=75, ret=1500.0)).persons.iloc[0]
    assert worker.claimed and not worker.claim_at_fra
    assert worker.claim_year == 2011
    assert worker.claim_age_months == 744


def test_credits_run_to_70():
    # 54 months at 7 percent a year are 31.5 percent.
    worker = stock_of(dict(age=84, ret=2630.0), outcome="70").persons.iloc[0]
    assert worker.claim_factor == pytest.approx(1.315)
    assert worker.pia_in_payment_year == pytest.approx(2000)


def test_counts_of_two_years_have_one_base():
    none = dict.fromkeys(CLAIM_OUTCOMES, 0)
    rows = {2022: none | {"62": 200, "63": 1}, 2023: none | {"63": 200}}
    chances = claim_age_posterior(
        63,
        1960,
        "male",
        fra_months=804,
        award_counts=AwardCounts(lambda sex, year: rows[year]),
    )
    assert chances == {"62": 0.5, "63": 0.5}


def _reference(tmp_path, rows):
    """INVENTED rows in the layout of the committed reference."""
    with open(
        "data/external/ssa_claim_ages_2023supplement.json", encoding="utf8"
    ) as file:
        document = json.load(file)
    document["data"] = {"male": rows, "female": rows}
    path = tmp_path / "invented.json"
    path.write_text(json.dumps(document))
    return load_claim_age_reference(path)


def _raw(**percents):
    ages = {
        f"age{name.replace('70', '70plus')}": 0.0 for name in CLAIM_OUTCOMES
    }
    for age in (67, 68, 69):
        del ages[f"age{age}"]
    return ages | {"age67_69": 0.0, "disability_conversion": 0.0} | percents


def test_counts_from_the_reference(tmp_path):
    reference = _reference(
        tmp_path,
        {
            "2022": {
                "number_thousands": 1000,
                "raw": _raw(age62=20.0, disability_conversion=50.0),
            },
            "2023": {
                "number_thousands": 2000,
                "raw": _raw(age63=10.0, age67_69=6.0, age66_at_fra=None),
            },
        },
    )
    awards = award_counts(reference)
    assert (awards.first_year, awards.last_year) == (2022, 2023)
    chances = claim_age_posterior(
        63, 1960, "male", fra_months=804, award_counts=awards
    )
    assert chances == {"62": 0.5, "63": 0.5}
    row = awards.row("female", 2023)
    # 6 percent of 2,000 thousand awards, in three.
    assert [row[age] for age in ("67", "68", "69")] == [40, 40, 40]
    assert row["66_at_fra"] == 0
    assert "disability_conversion" not in row
    assert awards.row("male", 1990) == awards.row("male", 2022)


def test_a_benefit_for_a_child_is_not_a_spouses():
    stock = stock_of(
        dict(age=64, dep=400.0, ret=300.0, why=(1, 7), spouse=2),
        dict(age=66, ret=630.0, why=(1, 0), spouse=1),
    )
    assert stock.persons.linked_worker_person_id.isna().all()
    assert counted(stock, "dependents_dollars_unlinked") == 1


def test_a_spouses_amount_above_half_keeps_its_link():
    # Full retirement age 66 and 8 months: 1,400 less 56 months' cut.
    pia, factor = 1400.0, 1 - 0.2 - 20 * 5 / 1200
    rows = [
        dict(age=66, dep=1000.0, why=(4, 0), spouse=2),
        dict(age=66, ret=pia * factor, why=(1, 0), spouse=1),
    ]
    stock = stock_of(*rows)
    assert stock.persons.pia_in_payment_year[1] == pytest.approx(1400)
    assert stock.persons.linked_worker_person_id[0] == 2
    assert counted(stock, "dependents_dollars_above_half") == 1
    assert counted(stock, "dependents_dollars_unlinked") == 0
    rows[0]["dep"] = 700.0
    assert counted(stock_of(*rows), "dependents_dollars_above_half") == 0


#: Claimed at 62 at a full retirement age of 66 and 8 months.
HER_FULL_BENEFIT = 800 / (1 - 0.2 - 20 * 5 / 1200)


@pytest.mark.parametrize(
    "own, own_pay, husband, cut, spouses, full",
    [
        (800.0, 0.0, dict(ret=500.0, pay=40_000.0), False, True, True),
        (800.0, 30_000.0, dict(ret=500.0, pay=40_000.0), True, True, False),
        (800.0, 0.0, dict(ret=500.0), False, False, True),
        (0.0, 0.0, dict(ret=500.0, pay=40_000.0), False, True, False),
        (
            800.0,
            0.0,
            dict(dis=900.0, pay=60_000.0, why=(2, 0)),
            False,
            False,
            True,
        ),
    ],
    ids=["his_pay", "both", "no_pay", "no_own_amount", "disabled_husband"],
)
def test_whose_benefit_a_husbands_pay_cuts(
    own, own_pay, husband, cut, spouses, full
):
    """403(b)(1): the worker's own and those on the worker's record."""
    why = (1, 4) if own else (4, 0)
    stock = stock_of(
        dict(age=66, ret=own, dep=300.0, pay=own_pay, why=why, spouse=2),
        dict(age=64, why=(1, 0), spouse=1) | husband,
    )
    woman, man = stock.persons.iloc[0], stock.persons.iloc[1]
    assert woman.linked_worker_person_id == 2
    assert [woman.monthly_retirement, woman.monthly_dependents] == [own, 300]
    assert bool(woman.limit_earnings_test) == cut
    assert bool(woman.spouse_amount_may_be_cut) == spouses
    if full:
        assert woman.pia_in_payment_year == pytest.approx(HER_FULL_BENEFIT)
        assert woman.pia_at_eligibility == pytest.approx(HER_FULL_BENEFIT)
    else:
        assert pd.isna(woman.pia_in_payment_year)
        assert pd.isna(woman.pia_at_eligibility)
    # He has no spouse's amount, and only a retired man's pay is tested.
    his = "ret" in husband and "pay" in husband
    assert bool(man.limit_earnings_test) == his
    assert not man.spouse_amount_may_be_cut
    assert stock.limits["earnings_test"].rows == cut + his
    assert stock.limits["spouse_amount_may_be_cut"] == LimitCount(
        int(spouses), 2.5 * spouses
    )


def test_the_spouses_part_of_two_who_work():
    """Each pay cuts the own benefit and the other's spouse's amount."""
    row = dict(age=64, ret=800.0, dep=100.0, pay=40_000.0, why=(1, 4))
    stock = stock_of(row | dict(spouse=2), row | dict(spouse=1, pay=0.0))
    persons = stock.persons
    assert persons.linked_worker_person_id.tolist() == [2, 1]
    assert persons.limit_earnings_test.tolist() == [True, False]
    assert persons.spouse_amount_may_be_cut.tolist() == [False, True]
    assert persons.pia_in_payment_year.notna().tolist() == [False, True]


def test_a_disabled_workers_pay_does_not_cut_the_spouses_amount():
    """403(b)(1)(B) takes off for the excess pay of a retired worker only."""
    stock = stock_of(
        dict(age=66, dep=300.0, why=(4, 0), spouse=2),
        dict(age=64, dis=900.0, sur=50.0, pay=60_000.0, why=(2, 0), spouse=1),
    )
    assert stock.persons.linked_worker_person_id[0] == 2
    assert stock.persons.limit_earnings_test.tolist() == [False, True]
    assert not stock.persons.spouse_amount_may_be_cut.any()


def test_an_amount_that_is_not_linked_is_not_counted_as_cut():
    """An amount for a child isn't a spouse's, whoever the husband is."""
    stock = stock_of(
        dict(age=64, ret=800.0, dep=400.0, why=(1, 7), spouse=2),
        dict(age=64, ret=500.0, pay=40_000.0, why=(1, 0), spouse=1),
    )
    assert not stock.persons.spouse_amount_may_be_cut.any()
    assert counted(stock, "spouse_amount_may_be_cut") == 0


def test_the_limit_is_that_of_the_rows_own_year_and_age():
    rows = [
        dict(age=64, year=2022, pay=22_000.0),
        dict(age=67, year=2022, pay=45_000.0),
        dict(age=67, year=2022, pay=52_000.0),
        dict(age=66, year=2024, pay=22_321.0),
        dict(age=66, year=2024, pay=22_320.0),
        dict(age=68, year=2022, pay=90_000.0),
    ]
    rows = [row | dict(ret=100.0) for row in rows]
    flags = stock_of(*rows).persons.limit_earnings_test.tolist()
    assert flags == [True, False, True, True, False, False]


def test_claims_after_full_retirement_age():
    # Born in 1940, full retirement age 65 and 6 months.
    assert claim_month("66_after_fra", 786) == 792
    row = stock_of(dict(age=79, ret=1000.0)).persons.iloc[0]
    assert row.birth_year == 1945
    born_1940 = stock_of(
        dict(age=79, ret=1035.0),
        outcome="66_after_fra",
        payment_year=2019,
    ).persons.iloc[0]
    assert born_1940.claim_age_months == 792
    assert born_1940.claim_factor == pytest.approx(1.035)
    assert born_1940.pia_in_payment_year == pytest.approx(1000)


def test_where_each_outcome_stands():
    """At its first month; None where this full retirement age rules it out."""

    def months(full_age):
        return [claim_month(name, full_age) for name in CLAIM_OUTCOMES]

    late = [804, 816, 828, 840]
    early = [744, 756, 768]
    assert months(780) == [*early, None, 780, 781, None, None, 792, *late]
    assert months(786) == [*early, 780, 786, 787, None, None, 792, *late]
    assert months(792) == [*early, 780, None, None, None, 792, 793, *late]
    assert months(800) == [*early, 780, None, None, 792, 800, 801, *late]
    assert months(804) == [*early, 780, None, None, 792, None, None, *late]


def test_claims_before_the_table_starts_are_counted():
    awards = AwardCounts(
        lambda sex, year: {1998: dict.fromkeys(CLAIM_OUTCOMES, 1)}[year],
        first_year=1998,
        last_year=2025,
    )
    stock = stock_of(
        dict(age=79, ret=500.0),
        payment_year=2014,
        award_counts=AwardCounts(
            lambda sex, year: dict.fromkeys(CLAIM_OUTCOMES, 1),
            first_year=1998,
        ),
    )
    assert stock.persons.birth_year.tolist() == [1935]
    assert counted(stock, "claim_row_before_1998") == 1
    chances = claim_age_posterior(
        62, 1935, "male", fra_months=780, award_counts=awards
    )
    assert chances == {"62": 1}


def test_who_has_claimed():
    rows = [
        (dict(age=64, ret=500.0), True),
        (dict(age=61, ret=500.0), True),
        (dict(age=58, ret=500.0, dis=10.0), True),
        (dict(age=70, dis=500.0, why=(2, 6)), False),
        (dict(age=67, dis=500.0, why=(2, 0)), True),
        (dict(age=66, dis=500.0, why=(2, 0)), False),
        (dict(age=62, dep=500.0, why=(4, 0)), True),
        (dict(age=61, dep=500.0, why=(4, 0)), False),
        (dict(age=70, sur=500.0, why=(3, 0)), False),
        (dict(age=70), False),
    ]
    persons = stock_of(*(row for row, _ in rows)).persons
    assert persons.claimed.tolist() == [claimed for _, claimed in rows]
    assert persons.claim_year.notna().tolist() == [True] + 9 * [False]
    assert persons.claim_age_months.notna().tolist() == [True] + 9 * [False]


def test_a_child_at_home_makes_the_spouses_claim_uncertain():
    stock = stock_of(
        dict(age=63, dep=500.0, why=(4, 0)),
        dict(age=15),
        dict(age=63, dep=500.0, why=(4, 0), home=2),
        dict(age=16, home=2),
        dict(age=61, dep=500.0, why=(4, 0), home=3),
        dict(age=9, home=3),
    )
    assert counted(stock, "claimed_beside_a_child") == 1


def test_a_benefit_that_could_have_been_withheld():
    stock = stock_of(
        dict(age=63, pay=60_000.0),
        dict(age=63),
        dict(age=61, pay=60_000.0),
        dict(age=68, pay=90_000.0),
        dict(age=63, pay=60_000.0, sur=100.0),
    )
    assert counted(stock, "could_have_been_withheld") == 1
    assert not stock.persons.claimed.any()
    assert stock.persons.limit_earnings_test.tolist() == 4 * [False] + [True]


def _refused(message, *rows, **options):
    with pytest.raises(StockAssemblyError) as caught:
        stock_of(*rows, **options)
    assert str(caught.value) == message


def test_refusals():
    retired = dict(age=67, ret=876.0)
    _refused(
        "shares_not_counts for 1 row",
        retired,
        award_counts=lambda sex, year: {62: 1.0},
    )
    _refused(
        "earnings_test_limits_missing for 1 row",
        retired,
        dict(age=67, year=2021),
    )
    _refused(
        "no_row_for_year for 1 row",
        retired,
        dict(age=62),
        award_counts=AwardCounts(
            lambda sex, year: dict.fromkeys(CLAIM_OUTCOMES, 1),
            last_year=2023,
        ),
    )
    with pytest.raises(StockAssemblyError) as caught:
        assemble_starting_stock(
            reader_rows(retired).drop(columns="employment_income"),
            payment_year=2024,
            cola_rates={},
            params=LAW,
            award_counts=claim_at("62"),
            age_shares=lambda *_: {},
            earnings_test_limits=EXEMPT,
            seed=1,
        )
    assert str(caught.value) == "earnings_columns_missing for 1 row"
