"""A second set of tests, from the brief and hand arithmetic alone."""

from __future__ import annotations

import math
import os
from dataclasses import fields, replace
from fractions import Fraction as F
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from populace_dynamics import trust_fund_accounts as acc
from populace_dynamics import trust_fund_feed as feed
from populace_dynamics import trust_fund_summary as summ
from populace_dynamics.covered_payroll import (
    AnnualPayroll,
    EarningsComponent,
    PayrollParameters,
    PersonYear,
    StatusProbabilities,
    build_annual_payroll,
    independent_joint_outcomes,
)

ONE = 2**20
DRAWS = int(os.environ.get("CHECK_DRAWS", "300"))
SEED = int(os.environ.get("CHECK_SEED", "97531"))


def cov(rows=0, share=F(0)):
    return SimpleNamespace(refused_rows=rows, refused_share=share)


def line(year, **over):
    base = dict(
        year=year,
        paid_oasi=F(0), paid_di=F(0),
        contributions_oasi=F(0), contributions_di=F(0),
        tax_oasi=F(0), tax_di=F(0), tax_fund_unresolved=F(0), tax_hi=F(0),
        earnings=F(100), earnings_unresolved=F(0),
        odd_year_carry_affected=False,
        payment_coverage=cov(), payroll_coverage=cov(), tax_coverage=cov(),
    )
    assert not over.keys() - base.keys()
    return SimpleNamespace(**(base | over))


def pay(row, taxable=None, losses=0):
    values = {
        f.name: F(0) for f in fields(AnnualPayroll)
        if f.name not in (
            "year", "unweighted_person_year_count", "odd_year_carry_affected"
        )
    }
    values |= dict(
        total_contributions=F(row.contributions_oasi + row.contributions_di),
        total_earnings=F(row.earnings),
        unresolved_earnings=F(row.earnings_unresolved),
        unresolved_se_loss_magnitude=F(losses),
        oasdi_person_taxable_payroll=F(
            row.earnings if taxable is None else taxable
        ),
    )
    return AnnualPayroll(
        **values, year=row.year, unweighted_person_year_count=1,
        odd_year_carry_affected=False,
    )


def out(fund, year, admin=0, rail=0, cost=0, income=0, source="made up"):
    return feed.OutsideAmounts(fund, year, admin, rail, cost, income, source)


def zero(*years):
    return [out(f, y) for y in years for f in ("OASI", "DI")]


def rates(**by_year):
    return [acc.AnnualRate(int(y[1:]), r) for y, r in by_year.items()]


def pick(run, path, fund, year):
    (row,) = [
        r for r in run.accounts.rows
        if (r.path, r.fund, r.year) == (path, fund, year)
    ]
    return row


def cell(table, to, fund, year, path):
    (row,) = table[
        (table.unresolved_to == to) & (table.fund == fund)
        & (table.year == year) & (table.path == path)
    ].to_dict("records")
    return row


# 1. The brief's first case, by hand, from people to the data frame.


def person(name, weight, *parts):
    comps = []
    for dollars, status in parts:
        chances = dict(
            covered_wage=0, covered_self_employment=0, noncovered=0,
            unresolved=0,
        )
        chances[status] = ONE
        comps.append(
            EarningsComponent(
                dollars * 100, StatusProbabilities(**chances), "ordinary"
            )
        )
    comps = tuple(comps)
    return PersonYear(
        name, 2030, F(weight), comps, independent_joint_outcomes(comps), False
    )


def first_case():
    payroll = build_annual_payroll(
        [
            person("a", 10, (60_000, "covered_wage")),
            person(
                "b", 5, (90_000, "covered_wage"),
                (20_000, "covered_self_employment"),
            ),
            person("c", 4, (30_000, "unresolved")),
        ],
        {
            2030: PayrollParameters(
                10_000_000, F(62, 1000), F(62, 1000), F(124, 1000),
                F(153, 1000), 40_000, 10_000,
            )
        },
    )
    d = lambda x: F(x * 100)  # noqa: E731
    row = line(
        2030, paid_oasi=d(57_300), paid_di=d(54_000),
        contributions_oasi=d(116_600), contributions_di=d(19_800),
        tax_oasi=d(1_538), tax_di=d(-70), tax_fund_unresolved=d(2_154),
        tax_hi=d(2_135), earnings=d(1_270_000), earnings_unresolved=d(120_000),
        payment_coverage=cov(3, F(48, 100)),
        payroll_coverage=cov(1, F(5, 100)),
        tax_coverage=cov(2, F(30, 100)),
    )
    outside = [
        out("OASI", 2030, 50_000, 15_000, 5_000, 6_200),
        out("DI", 2030, 40_000, -20_000, 0, 16_600),
    ]
    return feed.run_accounts(
        [row], payroll=payroll, outside=outside,
        opening_reserves={"OASI": 1_000_000, "DI": 3_200_000},
        interest_rates=rates(y2030=F(1, 20)),
        interest_convention="opening_balance", last_year=2030,
        targets={"OASI": 4_000_000, "DI": 1_015_000},
    )


def test_first_case_by_hand():
    run = first_case()
    (year,) = run.years
    assert year.taxable_payroll == 110_000_000
    assert (year.income_oasi, year.income_di) == (11_820_000, 1_989_600)
    assert (year.cost_oasi, year.cost_di) == (5_800_000, 5_420_000)
    assert year.earnings_unresolved == 12_000_000
    assert (year.complete, year.complete_so_far) == (False, False)
    table = feed.run_table(run)
    assert len(table) == 12
    want = {
        ("OASI", "OASI"): 72_854, ("OASI", "DI"): -704,
        ("DI", "OASI"): 70_700, ("DI", "DI"): 1_450,
        ("OASI", "OASDI_combined"): 72_150, ("DI", "OASDI_combined"): 72_150,
    }
    for (to, fund), closing in want.items():
        got = cell(table, to, fund, 2030, "scheduled")
        assert got["closing_reserves"] == closing
        assert got["tax_hi"] == 2_135
        assert got["tax_fund_unresolved"] == 2_154
        assert got["earnings_unresolved"] == 120_000
        assert got["losses_unresolved"] == 0
        shares = [v for k, v in got.items() if "refused_share" in k]
        assert sorted(shares) == [0.05, 0.3, 0.48]
        assert not got["complete"] and not got["complete_so_far"]
    for to in ("OASI", "DI"):
        got = cell(table, to, "OASDI_combined", 2030, "scheduled")
        assert got["income_rate"] == 0.1275 and got["cost_rate"] == 0.102
        pays = cell(table, to, "OASDI_combined", 2030, "payable")
        assert math.isnan(pays["income_rate"]) and math.isnan(
            pays["cost_rate"]
        )
        assert pd.isna(pays["depletion_year"])
    # Without the tax DI has 33,600 + 19,896 = 53,496 for a cost of 54,200.
    short = cell(table, "OASI", "DI", 2030, "payable")
    assert short["depletion_year"] == 2030
    assert short["cost_paid"] == 53_496 and short["shortfall"] == 704
    assert short["closing_reserves"] == 0
    assert pd.isna(
        cell(table, "OASI", "DI", 2030, "scheduled")["depletion_year"]
    )
    assert pd.isna(cell(table, "DI", "DI", 2030, "payable")["depletion_year"])
    for side in (run.to_oasi, run.to_di):
        (both,) = [
            p for p in side.summary.period if p.fund == "OASDI_combined"
        ]
        assert both.adjusted_difference == F(2, 100)


# 2. The brief's third case, by hand.


@pytest.mark.parametrize("tax", [-40, 0])
def test_third_case_by_hand(tax):
    rows = [
        line(
            2030, paid_oasi=F(50_000), paid_di=F(10_000),
            contributions_oasi=F(90_000), contributions_di=F(10_000),
            earnings=F(1_000_000),
            payment_coverage=cov(0 if tax else 1, F(0) if tax else F(1, 9)),
        ),
        line(
            2031, paid_oasi=F(200_000), paid_di=F(10_000),
            contributions_oasi=F(90_000), contributions_di=F(10_000),
            earnings=F(1_000_000), tax_fund_unresolved=F(tax * 100),
        ),
    ]
    run = feed.run_accounts(
        rows, payroll=map(pay, rows), outside=iter(zero(2030, 2031)),
        opening_reserves={"OASI": 60_000, "DI": 5_000},
        interest_rates=rates(y2030=F(0), y2031=F(0)),
        interest_convention="opening_balance", last_year=2030,
        targets={"OASI": 0, "DI": 0},
    )
    done = [(y.complete, y.complete_so_far) for y in run.years]
    if tax:
        assert done == [(True, True), (False, False)]
        assert pick(run.to_oasi, "payable", "OASI", 2031).shortfall == 14_000
        assert pick(run.to_di, "payable", "OASI", 2031).shortfall == 10_000
        for side in (run.to_oasi, run.to_di):
            both = pick(side, "payable", "OASDI_combined", 2031)
            assert both.shortfall == 9_000
    else:
        assert done == [(False, False), (True, False)]
        table = feed.run_table(run)
        late = table[table.year == 2031]
        assert late.complete.all() and not late.complete_so_far.any()
    for side in (run.to_oasi, run.to_di):
        both = side.summary.period[-1]
        assert both.fund == "OASDI_combined"
        assert both.adjusted_difference == F(105, 1000)


# 3. An ordinary case that the brief doesn't name: mid-year flows, two years.


def ordinary():
    """Give OASI 300 and DI 100 of income, costs of 400 and 310, and 20."""
    rows = [
        line(
            2041, paid_oasi=F(38_000), paid_di=F(30_000),
            contributions_oasi=F(28_000), contributions_di=F(9_000),
            tax_oasi=F(1_500), tax_di=F(400), tax_fund_unresolved=F(2_000),
            tax_hi=F(77_700), earnings=F(600_000),
        ),
        line(
            2042, paid_oasi=F(10_000), paid_di=F(4_000),
            contributions_oasi=F(5_000), contributions_di=F(6_000),
            earnings=F(200_000), odd_year_carry_affected=True,
        ),
    ]
    outside = [
        out("DI", 2042), out("OASI", 2042),
        out("DI", 2041, 1_200, -400, 200, 600, "DI's source"),
        out("OASI", 2041, 1_000, 500, 500, 500, "OASI's source"),
    ]
    return rows, [pay(rows[1], 150_000), pay(rows[0], 500_000)], outside


def test_ordinary_two_years():
    rows, payroll, outside = ordinary()
    run = feed.run_accounts(
        reversed(rows), payroll=payroll, outside=outside,
        opening_reserves={"OASI": 100_000, "DI": 20_000},
        interest_rates=rates(y2042=F(1, 5), y2041=F(1, 10)),
        interest_convention="mid_year_flows", last_year=2042,
        targets={"OASI": 100, "DI": 200},
    )
    first, second = run.years
    assert (first.year, second.year) == (2041, 2042)
    assert first.sources == ("OASI's source", "DI's source")
    assert (first.income_oasi, first.cost_oasi) == (30_000, 40_000)
    assert (first.income_di, first.cost_di) == (10_000, 31_000)
    assert (first.complete, second.complete, second.complete_so_far) == (
        False, True, False,
    )
    # 1.1 * 1,000 + 1.05 * (320 - 400) = 1,016; without the 20, 995.
    # 1.1 * 200 + 1.05 * (100 - 310) = -0.50; with the 20, 20.50.
    end = lambda run, f, y: pick(run, "scheduled", f, y).closing_reserves  # noqa: E731
    assert end(run.to_oasi, "OASI", 2041) == 101_600
    assert end(run.to_di, "OASI", 2041) == 99_500
    assert end(run.to_oasi, "DI", 2041) == -50
    assert end(run.to_di, "DI", 2041) == 2_050
    # 1.2 * 1,016 + 1.1 * (50 - 100) = 1,164.20.
    assert end(run.to_oasi, "OASI", 2042) == 116_420
    # 1.2 * -0.50 + 1.1 * (60 - 40) = 21.40.
    assert end(run.to_oasi, "DI", 2042) == 2_140
    assert dict(run.to_oasi.accounts.depletion_years) == {
        "OASI": None, "DI": 2041, "OASDI_combined": None,
    }
    assert set(run.to_di.accounts.depletion_years.values()) == {None}
    # DI can pay (220 + 105) / 1.05 = 309.5238 dollars of its 310.
    short = pick(run.to_oasi, "payable", "DI", 2041)
    assert short.cost_paid == F(32_500 * 100, 105)
    table = feed.run_table(run)
    got = cell(table, "OASI", "OASI", 2041, "scheduled")
    assert got["reserve_ratio"] == 2.5
    assert got["income_rate"] == 0.064 and got["cost_rate"] == 0.08
    assert cell(table, "DI", "OASI", 2041, "scheduled")["income_rate"] == 0.06
    got = cell(table, "OASI", "DI", 2042, "payable")
    # After depletion the payable path starts from 0, the scheduled one from
    # -0.50.
    assert got["opening_reserves"] == 0 and got["reserve_ratio"] == 0
    assert got["depletion_year"] == 2041
    got = cell(table, "OASI", "DI", 2042, "scheduled")
    assert got["reserve_ratio"] == -0.0125
    assert set(table[table.odd_year_carry_affected].year) == {2042}
    assert set(table.tax_hi[table.year == 2041]) == {777.0}
    # Period: income 420 + 110 * factor; both runs agree on the total.
    ends = [r.summary.period[-1] for r in (run.to_oasi, run.to_di)]
    assert ends[0] == ends[1] and ends[0].target == 300


# 4. On the line.


def run_one(row, payroll=None, outside=None, rate=F(0), **over):
    words = dict(
        payroll=[pay(row)] if payroll is None else payroll,
        outside=zero(row.year) if outside is None else outside,
        opening_reserves={"OASI": 10, "DI": 10},
        interest_rates=[acc.AnnualRate(row.year, rate)],
        interest_convention="opening_balance", last_year=row.year,
        targets={"OASI": 0, "DI": 0},
    )
    return feed.run_accounts([row], **(words | over))


def test_values_on_the_line_run():
    run = run_one(line(2030), rate=F(1))
    assert pick(run.to_di, "scheduled", "DI", 2030).closing_reserves == 20
    with pytest.raises(feed.RateUnitError, match="2030"):
        run_one(line(2030), rate=F(1_000_001, 1_000_000))
    (year,) = run.years
    assert year.complete and year.complete_so_far
    assert year.cost_di == 0 and year.income_di == 0
    table = feed.run_table(run)
    assert table.reserve_ratio.isna().all()
    for share in (F(0), F(1), 1, 0):
        (year,) = run_one(line(2030, tax_coverage=cov(1, share))).years
        assert year.tax_coverage.refused_share == share and not year.complete
    # Income of exactly 0 in one run, and a cost of exactly 0 with a refund.
    row = line(
        2030, tax_oasi=F(7), tax_di=F(7), tax_fund_unresolved=F(-7),
        paid_di=F(3),
    )
    extra = [out("OASI", 2030), out("DI", 2030, rail=-3)]
    run = run_one(row, outside=extra)
    assert run.years[0].cost_di == 0
    assert pick(run.to_oasi, "scheduled", "OASI", 2030).noninterest_income == 0
    assert pick(run.to_di, "scheduled", "DI", 2030).noninterest_income == 0


@pytest.mark.parametrize(
    ("over", "extra", "fund"),
    [
        ({"tax_oasi": F(-1, 9)}, {}, "OASI"),
        ({"tax_di": F(-1, 9)}, {}, "DI"),
        ({"tax_oasi": F(5), "tax_fund_unresolved": F(-1, 9)}, {}, "DI"),
        ({"tax_di": F(5), "tax_fund_unresolved": F(-1, 9)}, {}, "OASI"),
        # One run is negative and the other isn't.
        ({"tax_di": F(-1, 9), "tax_fund_unresolved": F(4)}, {}, "DI"),
        ({"paid_oasi": F(8, 9)}, {"OASI": -1}, "OASI"),
        ({"paid_di": F(8, 9)}, {"DI": -1}, "DI"),
    ],
)
def test_just_below_zero_is_refused(over, extra, fund):
    outside = [out(f, 2030, rail=extra.get(f, 0)) for f in ("OASI", "DI")]
    with pytest.raises(feed.NegativeTotalError, match="2030") as caught:
        run_one(line(2030, **over), outside=outside)
    assert fund in str(caught.value)


def test_whole_numbers_may_be_plain_ints():
    row = line(2030, paid_oasi=F(5), contributions_oasi=F(8), tax_hi=F(2))
    same = SimpleNamespace(**{
        k: int(v) if isinstance(v, F) else v for k, v in vars(row).items()
    })
    same.payment_coverage = cov(0, 0)
    good = [pay(row)], zero(2030)
    (a,), (b,) = (feed.feed_years([r], *good) for r in (row, same))
    for name in ("income_oasi", "cost_oasi", "tax_hi", "taxable_payroll"):
        assert getattr(a, name) == getattr(b, name)
        assert type(getattr(b, name)) is F
    assert a.complete and b.complete


# 5. What has to be refused.

AMOUNTS = (
    "paid_oasi", "paid_di", "contributions_oasi", "contributions_di",
    "tax_oasi", "tax_di", "tax_fund_unresolved", "tax_hi", "earnings",
    "earnings_unresolved",
)


def test_unknown_amounts_come_first_and_all_are_listed():
    rows = [line(y, **{n: None for n in AMOUNTS[y - 2030::3]})
            for y in (2030, 2031, 2032)]
    rows[1].tax_coverage = cov(1, 2.5)
    with pytest.raises(feed.UnknownAmountError) as caught:
        feed.run_accounts(
            rows + [line(2030)], payroll=[], outside=[out("HI", 1, -4)],
            opening_reserves={}, interest_rates=[acc.AnnualRate(2030, F(5))],
            interest_convention="none", last_year=0, targets={},
        )
    said = str(caught.value)
    for y in (2030, 2031, 2032):
        for name in AMOUNTS[y - 2030::3]:
            assert f"{y} {name}" in said
    assert "2030 paid_di" not in said


@pytest.mark.parametrize("name", AMOUNTS)
@pytest.mark.parametrize("value", [1.0, float("nan"), "1", True, np.int64(1)])
def test_inexact_amounts_are_refused(name, value):
    row = line(2030)
    good = pay(row)
    setattr(row, name, value)
    with pytest.raises(feed.TableFieldError, match=f"2030.*{name}"):
        feed.feed_years([row], [good], zero(2030))


@pytest.mark.parametrize(
    "name", [*AMOUNTS, "payment_coverage", "payroll_coverage", "tax_coverage",
             "odd_year_carry_affected"],
)
def test_missing_fields_are_refused(name):
    row = line(2030)
    good = pay(row)
    delattr(row, name)
    with pytest.raises(feed.TableFieldError, match=f"2030.*{name}"):
        feed.feed_years([row], [good], zero(2030))


@pytest.mark.parametrize("name", ["payment", "payroll", "tax"])
@pytest.mark.parametrize(
    "share", [None, 0.5, F(-1, 10**9), F(10**9 + 1, 10**9), 2, "0"]
)
def test_bad_shares_are_refused(name, share):
    row = line(2030, **{f"{name}_coverage": cov(1, share)})
    with pytest.raises(feed.TableFieldError, match="2030"):
        feed.feed_years([row], [pay(row)], zero(2030))


def test_years_must_match_one_to_one():
    a, b = line(2030), line(2031)
    cases = [
        ([a, a], [pay(a)], zero(2030)),
        ([a, b], [pay(a)], zero(2030, 2031)),
        ([a], [pay(a), pay(b)], zero(2030)),
        ([a], [pay(a), pay(a)], zero(2030)),
        ([a, b], [pay(a), pay(b)], zero(2030)),
        ([a, b], [pay(a), pay(b)], zero(2030, 2031)[:-1]),
        ([a], [pay(a)], zero(2030, 2031)),
        ([a], [pay(a)], zero(2030, 2030)),
    ]
    for table, payroll, outside in cases:
        with pytest.raises(feed.YearMismatchError, match="203[01]"):
            feed.feed_years(table, payroll, outside)


def test_other_refusals():
    row = line(2030, contributions_oasi=F(4), contributions_di=F(5))
    good = pay(row)
    for name in (
        "total_contributions", "total_earnings", "unresolved_earnings"
    ):
        off = replace(good, **{name: getattr(good, name) + F(1, 10**12)})
        with pytest.raises(feed.PayrollMismatchError, match="2030"):
            feed.feed_years([row], [off], zero(2030))
    for bad in (
        out("OASI", 2030, admin=-1), out("OASI", 2030, cost=-1),
        out("OASI", 2030, income=-1), out("OASI", 2030, admin=None),
        out("OASI", 2030, rail=None), out("OASI", 2030, cost=1.0),
        out("OASI", 2030, income=F(1)), out("OASI", 2030, rail=True),
        out("OASI", 2030, source=""), out("OASI", 2030, source=" \n\t"),
        out("OASI", 2030, source=None),
    ):
        with pytest.raises(feed.OutsideAmountError, match="2030"):
            feed.feed_years([row], [good], [bad, out("DI", 2030)])
    for fund in ("HI", "oasi", "OASDI_combined", None):
        with pytest.raises(feed.FundNameError, match="2030"):
            feed.feed_years([row], [good], [out(fund, 2030), out("DI", 2030)])
        with pytest.raises(feed.FundNameError):
            feed.annual_flows(feed.feed_years([row], [good], zero(2030)), fund)
    kinds = [
        feed.UnknownAmountError, feed.TableFieldError, feed.YearMismatchError,
        feed.FundNameError, feed.PayrollMismatchError,
        feed.OutsideAmountError, feed.NegativeTotalError, feed.RateUnitError,
    ]
    assert all(issubclass(k, feed.AccountsFeedError) for k in kinds)
    assert issubclass(feed.AccountsFeedError, ValueError)
    assert len(set(kinds)) == 8


def test_called_modules_errors_pass_back():
    row = line(2030)
    for over, error in (
        ({"interest_rates": [acc.AnnualRate(2030, 0.05)]}, acc.ExactValueError),
        ({"interest_rates": [acc.AnnualRate(2030, F(-1, 9))]},
         acc.NegativeRateError),
        ({"interest_rates": []}, acc.RateYearMismatchError),
        ({"interest_convention": "x"}, acc.InvalidInterestConventionError),
        ({"opening_reserves": {"OASI": 1}}, acc.OpeningFundsError),
        ({"last_year": 2031}, summ.PeriodEndError),
        ({"targets": {"OASI": 1}}, summ.TargetFundsError),
        ({"targets": {"OASI": 1, "DI": -1}}, summ.NegativeTargetError),
        ({"payroll": [pay(row, 0)]}, summ.NonpositiveDenominatorError),
    ):
        with pytest.raises(error):
            run_one(row, **over)
    with pytest.raises(acc.EmptyYearsError):
        feed.run_accounts(
            [], payroll=[], outside=[], opening_reserves={"OASI": 1, "DI": 1},
            interest_rates=[], interest_convention="opening_balance",
            last_year=2030, targets={"OASI": 0, "DI": 0},
        )
    a, b = line(2030), line(2032)
    with pytest.raises(acc.YearGapError):
        feed.run_accounts(
            [a, b], payroll=[pay(a), pay(b)], outside=zero(2030, 2032),
            opening_reserves={"OASI": 1, "DI": 1},
            interest_rates=rates(y2030=F(0), y2032=F(0)),
            interest_convention="opening_balance", last_year=2030,
            targets={"OASI": 0, "DI": 0},
        )


# 6. Drawn inputs against a ledger of the raw fields, both paths.


def half_even(x):
    low = x.numerator // x.denominator
    rest = x - low
    return low + (rest > F(1, 2) or (rest == F(1, 2) and low % 2 == 1))


def draw(rng):
    n = int(rng.integers(1, 7))
    first = int(rng.integers(2030, 2090))
    q = lambda lo, hi: F(int(rng.integers(lo, hi)), int(rng.integers(1, 7)))  # noqa: E731
    rows, payroll, outside, credit = [], [], [], []
    for year in range(first, first + n):
        gaps = rng.random() < 0.5
        row = line(
            year, paid_oasi=q(200, 160_000), paid_di=q(200, 60_000),
            contributions_oasi=q(3_000, 90_000),
            contributions_di=q(3_000, 20_000),
            tax_oasi=q(-300, 5_000), tax_di=q(-100, 900),
            tax_fund_unresolved=q(-200, 900) if gaps else F(0),
            tax_hi=q(-500, 4_000), earnings=q(200_000, 900_000),
            earnings_unresolved=q(0, 3) if gaps else F(0),
            odd_year_carry_affected=bool(rng.random() < 0.5),
            tax_coverage=cov(*((2, F(1, 7)) if rng.random() < 0.3 else ())),
        )
        rows.append(row)
        payroll.append(pay(row, q(70_000, 500_000), int(rng.random() < 0.2)))
        outside += [
            out(f, year, int(rng.integers(0, 900)), int(rng.integers(-30, 99)),
                int(rng.integers(0, 50)), int(rng.integers(0, 50)))
            for f in ("OASI", "DI")
        ]
        credit.append(acc.AnnualRate(year, F(int(rng.integers(0, 9)), 100)))
    return rows, payroll, outside, credit


def test_draws_against_a_ledger():
    rng = np.random.default_rng(SEED)
    depleted = unfinished = 0
    for _ in range(DRAWS):
        rows, payroll, outside, credit = draw(rng)
        convention = ("opening_balance", "mid_year_flows")[rng.integers(2)]
        opening = {f: int(rng.integers(0, 90_000)) for f in ("OASI", "DI")}
        targets = {f: int(rng.integers(0, 9_000)) for f in ("OASI", "DI")}
        last = int(rng.choice([r.year for r in rows]))
        mixed = [list(x) for x in (rows, payroll, outside, credit)]
        for x in mixed:
            rng.shuffle(x)
        run = feed.run_accounts(
            iter(mixed[0]), payroll=iter(mixed[1]), outside=iter(mixed[2]),
            opening_reserves=opening, interest_rates=iter(mixed[3]),
            interest_convention=convention, last_year=last, targets=targets,
        )
        table = feed.run_table(run)
        assert len(table) == 2 * 6 * len(rows)
        fine = True
        for row, paid, got in zip(rows, payroll, run.years, strict=True):
            now = (
                not (row.tax_fund_unresolved or row.earnings_unresolved)
                and not paid.unresolved_se_loss_magnitude
                and row.tax_coverage.refused_rows == 0
            )
            fine = fine and now
            unfinished += not now
            assert (got.year, got.complete, got.complete_so_far) == (
                row.year, now, fine,
            )
        for to, side in (("OASI", run.to_oasi), ("DI", run.to_di)):
            part = {
                (r.fund, r.year, r.path): r
                for r in table[table.unresolved_to == to].itertuples()
            }
            assert len(part) == 6 * len(rows)
            for fund in ("OASI", "DI", "OASDI_combined"):
                plan = owed = F(
                    sum(opening.values()) if fund not in opening
                    else opening[fund]
                )
                gone = None
                for row, rate, paid in zip(rows, credit, payroll, strict=True):
                    income = cost = 0
                    for own in ("OASI", "DI"):
                        if fund not in (own, "OASDI_combined"):
                            continue
                        (x,) = [
                            o for o in outside
                            if (o.fund, o.year) == (own, row.year)
                        ]
                        low = own.lower()
                        income += half_even(
                            getattr(row, f"contributions_{low}")
                            + getattr(row, f"tax_{low}") + x.other_income
                        )
                        if to == own:
                            income += half_even(row.tax_fund_unresolved)
                        cost += half_even(
                            getattr(row, f"paid_{low}") + x.administrative_cost
                            + x.railroad_exchange + x.other_cost
                        )
                    r = rate.rate
                    half = r / 2 if convention == "mid_year_flows" else F(0)
                    plan_row = part[fund, row.year, "scheduled"]
                    pay_row = part[fund, row.year, "payable"]
                    base = half_even(paid.oasdi_person_taxable_payroll)
                    assert plan_row.income_rate == float(F(income, base))
                    assert plan_row.cost_rate == float(F(cost, base))
                    assert plan_row.reserve_ratio == float(plan / cost)
                    assert pay_row.reserve_ratio == float(owed / cost)
                    plan = (1 + r) * plan + (1 + half) * (income - cost)
                    able = (1 + r) * owed + (1 + half) * income
                    give = min(F(cost), able / (1 + half))
                    owed = able - (1 + half) * give
                    if give < cost and gone is None:
                        gone = row.year
                    exact = pick(side, "scheduled", fund, row.year)
                    assert exact.closing_reserves == plan
                    exact = pick(side, "payable", fund, row.year)
                    assert exact.closing_reserves == owed
                    assert exact.cost_paid == give
                    assert plan_row.closing_reserves == float(plan / 100)
                    assert pay_row.closing_reserves == float(owed / 100)
                    assert plan_row.scheduled_cost == cost / 100
                    assert pay_row.payment_refused_share == 0
                    assert pay_row.tax_refused_share == float(
                        row.tax_coverage.refused_share
                    )
                depleted += gone is not None
                for row in rows:
                    said = part[fund, row.year, "payable"].depletion_year
                    assert pd.isna(said) if gone is None else said == gone
        ends = [s.summary.period[-1] for s in (run.to_oasi, run.to_di)]
        assert ends[0] == ends[1] and ends[0].last_year == last
        assert [p.target for p in run.to_di.summary.period[:2]] == [
            targets["OASI"], targets["DI"],
        ]
    assert depleted > DRAWS // 3 and unfinished > DRAWS // 3
