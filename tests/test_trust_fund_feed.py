"""Check the feed from yearly totals to the accounts on INVENTED data only."""

import inspect
from dataclasses import (
    MISSING,
    FrozenInstanceError,
    dataclass,
    fields,
    replace,
)
from decimal import Decimal
from fractions import Fraction as F
from functools import partial
from itertools import batched

import numpy as np
import pandas as pd
import pytest

from populace_dynamics import trust_fund_accounts as accounts
from populace_dynamics import trust_fund_feed as feed
from populace_dynamics import trust_fund_summary as summary
from populace_dynamics import yearly_program_table as table_module
from populace_dynamics.covered_payroll import (
    PROBABILITY_DENOMINATOR,
    STATUSES,
    AnnualPayroll,
    EarningsComponent,
    JointOutcome,
    PayrollAmounts,
    PayrollParameters,
    PersonYear,
    StatusProbabilities,
    build_annual_payroll,
)
from populace_dynamics.tax_on_benefits import FundAllocation
from populace_dynamics.track_b.gross_benefits import YearMonth

FUNDS = ("OASI", "DI")
CONVENTIONS = ("opening_balance", "mid_year_flows")
AMOUNTS = (
    "paid_oasi",
    "paid_di",
    "contributions_oasi",
    "contributions_di",
    "tax_oasi",
    "tax_di",
    "tax_fund_unresolved",
    "tax_hi",
    "earnings",
    "earnings_unresolved",
)
COVERAGES = ("payment_coverage", "payroll_coverage", "tax_coverage")
OUTSIDE = (
    "administrative_cost",
    "railroad_exchange",
    "other_cost",
    "other_income",
)
SEED = 20311224


@dataclass(frozen=True)
class Coverage:
    """Stand in for one coverage record of the yearly program table."""

    refused_rows: int
    refused_share: F


@dataclass(frozen=True)
class ProgramYear:
    """Stand in for one row of the yearly program table."""

    year: int
    paid_oasi: F
    paid_di: F
    contributions_oasi: F
    contributions_di: F
    tax_oasi: F
    tax_di: F
    tax_fund_unresolved: F
    tax_hi: F
    earnings: F
    earnings_unresolved: F
    odd_year_carry_affected: bool
    payment_coverage: Coverage
    payroll_coverage: Coverage
    tax_coverage: Coverage


def program_year(
    year,
    *,
    paid=(0, 0),
    contributions=(0, 0),
    tax=(0, 0, 0, 0),
    earnings=(0, 0),
    refused=((0, 0), (0, 0), (0, 0)),
    carry=False,
):
    """Build one INVENTED table row; refusals are rows and percent."""
    return ProgramYear(
        year,
        *(F(cents) for cents in (*paid, *contributions, *tax, *earnings)),
        carry,
        *(Coverage(rows, F(percent, 100)) for rows, percent in refused),
    )


def payroll_year(
    year, *, contributions=0, earnings=0, taxable=0, unresolved=0, losses=0
):
    """Build one INVENTED payroll row directly."""
    amounts = dict.fromkeys(
        (item.name for item in fields(PayrollAmounts)), F()
    )
    amounts |= {
        "total_contributions": F(contributions),
        "total_earnings": F(earnings),
        "oasdi_person_taxable_payroll": F(taxable),
        "unresolved_earnings": F(unresolved),
        "unresolved_se_loss_magnitude": F(losses),
    }
    return AnnualPayroll(
        **amounts,
        year=year,
        unweighted_person_year_count=1,
        weighted_person_year_count=F(1),
        unweighted_covered_earner_count=F(1),
        weighted_covered_earner_count=F(1),
        odd_year_carry_affected=False,
    )


def outside_year(fund, year, amounts=(0, 0, 0, 0), source="INVENTED"):
    return feed.OutsideAmounts(fund, year, *amounts, source)


def full_tax(case, to, fund, year):
    """Work out one run's scheduled tax from the table's raw fields."""
    (row,) = (row for row in case["table"] if row.year == year)
    parts = {"OASI": round(row.tax_oasi), "DI": round(row.tax_di)}
    parts[to] += round(row.tax_fund_unresolved)
    parts["OASDI_combined"] = sum(parts.values())
    return parts[fund]


def full_cost(case, fund, year):
    """Work out one account's scheduled cost from the raw fields."""
    (row,) = (row for row in case["table"] if row.year == year)
    return sum(
        round(
            getattr(row, f"paid_{item.fund.lower()}")
            + item.administrative_cost
            + item.railroad_exchange
            + item.other_cost
        )
        for item in case["outside"]
        if item.year == year and fund in (item.fund, "OASDI_combined")
    )


def tax_in_proportion(case):
    """INVENTED: tax falls like the payment, in whole cents."""

    def tax(to, fund, year, paid):
        whole, cost = full_tax(case, to, fund, year), full_cost(
            case, fund, year
        )
        return round(F(whole * paid, cost))

    return tax


def cents(*dollars):
    return tuple(100 * amount for amount in dollars)


def run(case, **changes):
    case = case | changes
    return feed.run_accounts(case.pop("table"), **case)


def years_of(case, **changes):
    case = case | changes
    return feed.feed_years(case["table"], case["payroll"], case["outside"])


def rows_of(assigned, path="scheduled"):
    return {
        (row.fund, row.year): row
        for row in assigned.accounts.rows
        if row.path == path
    }


def runs_of(result):
    return {"OASI": result.to_oasi, "DI": result.to_di}


def person(name, weight, *earnings):
    """Build one INVENTED person from statuses and dollars in 2030."""
    return PersonYear(
        name,
        2030,
        F(weight),
        tuple(
            EarningsComponent(
                100 * dollars,
                StatusProbabilities(
                    *(
                        PROBABILITY_DENOMINATOR * (item == status)
                        for item in STATUSES
                    )
                ),
                "ordinary",
            )
            for status, dollars in earnings
        ),
        (JointOutcome(tuple(status for status, _ in earnings), F(1)),),
        False,
    )


def tax_only_in_full(to, fund, year, paid):
    """INVENTED: a benefit cut leaves DI no tax; its full cost has -70."""
    assert (to, fund, year) == ("OASI", "DI", 2030)
    return -7_000 if paid == 5_420_000 else 0


def one_year():
    """Build the INVENTED year 2030, whose totals the tests give in dollars."""
    payroll = build_annual_payroll(
        [
            person("a", 10, ("covered_wage", 60_000)),
            person(
                "b",
                5,
                ("covered_wage", 90_000),
                ("covered_self_employment", 20_000),
            ),
            person("c", 4, ("unresolved", 30_000)),
        ],
        {
            2030: PayrollParameters(
                10_000_000,
                F(62, 1000),
                F(62, 1000),
                F(124, 1000),
                F(153, 1000),
                40_000,
                10_000,
            )
        },
    )
    return {
        "table": [
            program_year(
                2030,
                paid=cents(57_300, 54_000),
                contributions=cents(116_600, 19_800),
                tax=cents(1_538, -70, 2_154, 2_135),
                earnings=cents(1_270_000, 120_000),
                refused=((3, 48), (1, 5), (2, 30)),
            )
        ],
        "payroll": payroll,
        "outside": [
            outside_year("OASI", 2030, cents(500, 150, 50, 62), "OASI source"),
            outside_year("DI", 2030, cents(400, -200, 0, 166), "DI source"),
        ],
        "opening_reserves": dict(
            zip(FUNDS, cents(10_000, 32_000), strict=True)
        ),
        "interest_rates": [accounts.AnnualRate(2030, F(1, 20))],
        "interest_convention": "opening_balance",
        "last_year": 2030,
        "targets": dict(zip(FUNDS, cents(40_000, 10_150), strict=True)),
        "paid_benefit_tax": tax_only_in_full,
    }


def half_the_tax(to, fund, year, paid):
    """INVENTED: units paid by both funds owe -40 in full, else -20."""
    assert year == 2031
    if to == "DI" and fund == "OASI":
        return 0
    full = {"OASI": 200_000, "OASDI_combined": 210_000}[fund]
    return -4_000 if paid == full else -2_000


def two_years(unresolved=-40, refused_rows=0):
    """Build the INVENTED years 2030 and 2031, with 2030 as the period."""
    years = (2030, 2031)
    return {
        "table": [
            program_year(
                year,
                paid=cents(paid, 100),
                contributions=cents(900, 100),
                tax=cents(0, 0, tax, 0),
                earnings=cents(10_000, 0),
                refused=((rows, rows), (0, 0), (0, 0)),
            )
            for year, paid, tax, rows in (
                (2030, 500, 0, refused_rows),
                (2031, 2_000, unresolved, 0),
            )
        ],
        "payroll": [
            payroll_year(
                year,
                contributions=100_000,
                earnings=1_000_000,
                taxable=1_000_000,
            )
            for year in years
        ],
        "outside": [
            outside_year(fund, year) for year in years for fund in FUNDS
        ],
        "opening_reserves": dict(zip(FUNDS, cents(600, 50), strict=True)),
        "interest_rates": [accounts.AnnualRate(year, F(0)) for year in years],
        "interest_convention": "opening_balance",
        "last_year": 2030,
        "targets": {"OASI": 0, "DI": 0},
        "paid_benefit_tax": half_the_tax if unresolved else None,
    }


def drawn(rng, *, whole=False):
    """Draw one to six INVENTED years, in whole or in broken cents."""

    def amount(low, high):
        parts = 1 if whole else int(rng.integers(1, 13))
        return F(int(rng.integers(low * parts, high * parts + 1)), parts)

    first = int(rng.integers(2030, 2060))
    years = range(first, first + int(rng.integers(1, 7)))
    table, payroll, outside = [], [], []
    for year in years:
        contributions = amount(50_000, 90_000), amount(50_000, 90_000)
        earnings, unresolved = amount(900_000, 999_999), amount(0, 9_999)
        table.append(
            program_year(
                year,
                paid=(amount(40_000, 120_000), amount(40_000, 120_000)),
                contributions=contributions,
                tax=[amount(-9_999, 9_999) for _ in range(4)],
                earnings=(earnings, unresolved),
                refused=rng.integers(0, 50, (3, 2)).tolist(),
                carry=bool(rng.integers(2)),
            )
        )
        payroll.append(
            payroll_year(
                year,
                contributions=sum(contributions),
                earnings=earnings,
                taxable=amount(500_000, 900_000),
                unresolved=unresolved,
                losses=amount(0, 99),
            )
        )
        for fund in FUNDS:
            low = (0, -9_999, 0, 0)
            drawn_cents = rng.integers(low, 9_999).tolist()
            outside.append(outside_year(fund, year, drawn_cents))
    case = {
        "table": table,
        "payroll": payroll,
        "outside": outside,
        "opening_reserves": dict(
            zip(FUNDS, rng.integers(0, 200_000, 2).tolist(), strict=True)
        ),
        "interest_rates": [
            accounts.AnnualRate(year, F(int(rng.integers(0, 120)), 1000))
            for year in years
        ],
        "interest_convention": CONVENTIONS[int(rng.integers(2))],
        "last_year": int(rng.integers(first, years[-1] + 1)),
        "targets": dict(
            zip(FUNDS, rng.integers(0, 200_000, 2).tolist(), strict=True)
        ),
    }
    return case | {"paid_benefit_tax": tax_in_proportion(case)}


def draws(count, **options):
    rng = np.random.default_rng(SEED)
    for _ in range(count):
        yield rng, drawn(rng, **options)


# One year by hand.


def test_one_year_feed():
    case = one_year()
    (year,) = years_of(case)
    row = case["table"][0]
    # 60,000 * 10 + 100,000 * 5: the maximum leaves 10,000 of net earnings.
    assert year.taxable_payroll == 110_000_000
    assert (year.income_oasi, year.income_di) == cents(118_200, 19_896)
    assert (year.tax_oasi, year.tax_di) == cents(1_538, -70)
    assert year.tax_fund_unresolved == 215_400
    assert year.tax_hi == 213_500
    assert year.earnings_unresolved == 12_000_000
    assert year.losses_unresolved == 0
    assert year.sources == ("OASI source", "DI source")
    for name in COVERAGES:
        assert getattr(year, name) == getattr(row, name)
    assert year.odd_year_carry_affected is False
    assert not year.complete and not year.complete_so_far


def test_one_year_cost():
    # DI receives 200 from the railroad exchange: 54,000 + 400 - 200.
    (year,) = years_of(one_year())
    assert (year.cost_oasi, year.cost_di) == cents(58_000, 54_200)


def test_one_year_closing():
    result = run(one_year())
    closing = {
        to: [row.closing_reserves for row in rows_of(assigned).values()]
        for to, assigned in runs_of(result).items()
    }
    assert closing == {
        "OASI": list(cents(72_854, -704, 72_150)),
        "DI": list(cents(70_700, 1_450, 72_150)),
    }
    assert dict(result.to_oasi.accounts.depletion_years) == {
        "OASI": None,
        "DI": 2030,
        "OASDI_combined": None,
    }
    assert set(result.to_di.accounts.depletion_years.values()) == {None}


def test_one_year_rates():
    for assigned in runs_of(run(one_year())).values():
        combined = assigned.summary.annual[-1]
        assert combined.fund == "OASDI_combined"
        assert combined.denominator_kind == "taxable_payroll"
        assert combined.income_rate == F(1275, 10_000)
        assert combined.cost_rate == F(102, 1000)
        assert assigned.summary.period[-1].adjusted_difference == F(2, 100)


def test_one_year_table():
    table = feed.run_table(run(one_year()))
    assert list(table.columns) == [
        "tax_rule",
        "unresolved_to",
        "fund",
        "year",
        "path",
        *accounts.MONEY_FIELDS,
        "reserve_ratio",
        "income_rate",
        "cost_rate",
        "depletion_year",
        "payment_refused_share",
        "payroll_refused_share",
        "tax_refused_share",
        "tax_fund_unresolved",
        "earnings_unresolved",
        "losses_unresolved",
        "tax_hi",
        "odd_year_carry_affected",
        "complete",
        "complete_so_far",
    ]
    keys = ["unresolved_to", "path", "fund"]
    assert len(table) == 12 and not table.duplicated(keys).any()
    table = table.set_index(keys).sort_index()
    for name, value in {
        "year": 2030,
        "payment_refused_share": 0.48,
        "payroll_refused_share": 0.05,
        "tax_refused_share": 0.3,
        "tax_fund_unresolved": 2_154.0,
        "earnings_unresolved": 120_000.0,
        "losses_unresolved": 0.0,
        "tax_hi": 2_135.0,
        "odd_year_carry_affected": False,
        "complete": False,
        "complete_so_far": False,
        "tax_rule": "all_unresolved_tax_to_one_fund",
    }.items():
        assert table[name].eq(value).all(), name
    closing = table["closing_reserves"]
    for to, values in {
        "OASI": (72_854.0, -704.0, 72_150.0),
        "DI": (70_700.0, 1_450.0, 72_150.0),
    }.items():
        for fund, value in zip(
            (*FUNDS, "OASDI_combined"), values, strict=True
        ):
            assert closing[to, "scheduled", fund] == value
            assert closing[to, "payable", fund] == max(value, 0)
        combined = table.loc[(to, "scheduled", "OASDI_combined")]
        assert combined["income_rate"] == 0.1275
        assert combined["cost_rate"] == 0.102
        assert combined["reserve_ratio"] == pytest.approx(42_000 / 112_200)
    # By hand: 32,000 * 1.05 + 19,966, and no tax, leaves 634 of 54,200.
    assert table["shortfall"]["OASI", "payable", "DI"] == 634.0
    taxes = table["benefit_tax"]
    assert taxes["OASI", "payable", "DI"] == 0.0
    assert taxes["OASI", "scheduled", "DI"] == -70.0
    assert taxes["OASI", "scheduled", "OASI"] == 3_692.0
    assert taxes["DI", "scheduled", "DI"] == 2_084.0
    assert taxes["DI", "payable", "OASDI_combined"] == 3_622.0
    depleted = table["depletion_year"].dropna()
    assert depleted.to_dict() == {("OASI", "payable", "DI"): 2030}
    rates = table[["income_rate", "cost_rate"]]
    payable = table.index.get_level_values("path") == "payable"
    assert rates[payable].isna().all(axis=None)
    assert rates[~payable].notna().all(axis=None)


def test_one_year_with_both_runs_beside_each_other():
    table = feed.compare_runs(run(one_year()))
    results = [
        *accounts.MONEY_FIELDS,
        "reserve_ratio",
        "income_rate",
        "cost_rate",
        "depletion_year",
    ]
    assert list(table.columns) == [
        "fund",
        "year",
        "path",
        *(f"{name}_to_{to}" for name in results for to in ("oasi", "di")),
        "tax_rule",
        "payment_refused_share",
        "payroll_refused_share",
        "tax_refused_share",
        "tax_fund_unresolved",
        "earnings_unresolved",
        "losses_unresolved",
        "tax_hi",
        "odd_year_carry_affected",
        "complete",
        "complete_so_far",
    ]
    assert table["tax_rule"].eq("all_unresolved_tax_to_one_fund").all()
    # Nearly half of the weight is refused, and the feed sets no limit.
    assert table["payment_refused_share"].eq(0.48).all()
    assert len(table) == 6
    table = table.set_index(["fund", "path"])
    # In dollars, the unresolved 2,154 to OASI, then to DI.
    names = ["benefit_tax", "closing_reserves"]
    beside = table[[f"{n}_to_{to}" for n in names for to in ("oasi", "di")]]
    assert beside.loc[("OASI", "scheduled")].tolist() == [
        3_692.0,
        1_538.0,
        72_854.0,
        70_700.0,
    ]
    assert beside.loc[("DI", "scheduled")].tolist() == [
        -70.0,
        2_084.0,
        -704.0,
        1_450.0,
    ]
    assert beside.loc[("DI", "payable")].tolist() == [
        0.0,
        2_084.0,
        0.0,
        1_450.0,
    ]
    assert beside.loc[("OASDI_combined", "payable")].tolist() == [
        3_622.0,
        3_622.0,
        72_150.0,
        72_150.0,
    ]
    depleted = table["depletion_year_to_oasi"].dropna()
    assert depleted.to_dict() == {("DI", "payable"): 2030}
    assert table["depletion_year_to_di"].isna().all()


# Rounding and two years by hand.


def test_rounding_happens_once():
    case = {
        "table": [
            program_year(
                2030,
                contributions=(F(3001, 3), F(1001, 2)),
                tax=(F(1, 3), 0, F(3, 2), 0),
            )
        ],
        "payroll": [payroll_year(2030, contributions=F(9005, 6))],
        "outside": [outside_year(fund, 2030) for fund in FUNDS],
    }
    years = years_of(case)
    incomes = {
        to: [
            (flow.noninterest_income, flow.benefit_tax)
            for flow in feed.annual_flows(years, to)
        ]
        for to in FUNDS
    }
    # The income of 1,000 2/3 rounds once, to 1,001, and the tax to 0.
    assert incomes == {
        "OASI": [(1_001, 2), (500, 0)],
        "DI": [(1_001, 0), (500, 2)],
    }


@pytest.mark.parametrize(
    ("cents_over", "whole"),
    [
        (F(1, 2), 0),
        (F(3, 2), 2),
        (F(5, 2), 2),
        (F(8, 3), 3),
        (F(-1, 2), 0),
        (F(-3, 2), -2),
        (F(-5, 2), -2),
    ],
)
def test_each_part_rounds_half_to_even(cents_over, whole):
    year, _ = years_of(two_years())
    year = replace(
        year,
        income_oasi=100 + cents_over,
        income_di=F(100),
        cost_oasi=200 + cents_over,
        tax_fund_unresolved=cents_over,
    )
    oasi, di = feed.annual_flows([year], "DI")
    assert oasi.noninterest_income == 100 + whole
    assert oasi.scheduled_cost == 200 + whole
    assert (di.noninterest_income, di.benefit_tax) == (100, whole)
    # A fund's own tax rounds the same way, and its total stays.
    year = replace(year, income_oasi=F(100), tax_oasi=cents_over)
    oasi, _ = feed.annual_flows([year], "DI")
    assert oasi.benefit_tax == whole
    assert oasi.noninterest_income + oasi.benefit_tax == 100


def test_cost_and_payroll_round_to_even():
    case = two_years()
    # 50,000.5 falls to an even cent and 9,999.5 rises to one.
    case["table"][0] = replace(
        case["table"][0], paid_oasi=F(100_001, 2), paid_di=F(19_999, 2)
    )
    case["payroll"][0] = replace(
        case["payroll"][0], oasdi_person_taxable_payroll=F(1_999_999, 2)
    )
    result = run(case)
    first = result.to_oasi.summary.annual[0]
    rows = rows_of(result.to_oasi)
    assert rows["OASI", 2030].scheduled_cost == 50_000
    assert rows["DI", 2030].scheduled_cost == 10_000
    assert first.cost_rate == F(50_000, 1_000_000)


def test_rounding_never_turns_a_total_negative():
    # Sixths of a cent: income without tax, own tax and unresolved tax.
    year, _ = years_of(two_years())
    for base in range(19):
        for own in range(-base, 4):
            for unresolved in range(-base - own, 4):
                income = F(base + own, 6)
                changed = replace(
                    year,
                    income_oasi=income,
                    income_di=income,
                    tax_oasi=F(own, 6),
                    tax_di=F(own, 6),
                    tax_fund_unresolved=F(unresolved, 6),
                )
                for to in FUNDS:
                    for flow in feed.annual_flows([changed], to):
                        assert flow.noninterest_income >= 0
                        assert flow.noninterest_income + flow.benefit_tax >= 0


def test_two_years_by_hand():
    result = run(two_years())
    closing = {
        to: {
            fund: rows_of(assigned)[fund, 2031].closing_reserves
            for fund in (*FUNDS, "OASDI_combined")
        }
        for to, assigned in runs_of(result).items()
    }
    assert closing == {
        "OASI": dict(
            zip((*FUNDS, "OASDI_combined"), cents(-140, 50, -90), strict=True)
        ),
        "DI": dict(
            zip((*FUNDS, "OASDI_combined"), cents(-100, 10, -90), strict=True)
        ),
    }
    # OASI has 1,000 + 900 for 2,000, less 20 of tax in the first run; both
    # funds together have 1,050 + 1,000 - 20 for 2,100.
    for assigned, short in ((result.to_oasi, 120), (result.to_di, 100)):
        payable = rows_of(assigned, "payable")
        assert payable["OASI", 2031].shortfall == 100 * short
        assert payable["OASDI_combined", 2031].shortfall == 7_000
        combined = assigned.summary.period[-1]
        assert combined.last_year == 2030
        assert combined.adjusted_difference == F(105, 1000)


def test_an_incomplete_year_marks_the_later_ones():
    case = two_years(unresolved=0, refused_rows=1)
    years = years_of(case)
    assert [year.complete for year in years] == [False, True]
    assert [year.complete_so_far for year in years] == [False, False]
    table = feed.run_table(run(case)).drop_duplicates("year")
    assert table["complete"].tolist() == [False, True]
    assert table["complete_so_far"].tolist() == [False, False]
    clean = years_of(two_years(unresolved=0))
    assert all(year.complete and year.complete_so_far for year in clean)


@pytest.mark.parametrize("name", COVERAGES)
@pytest.mark.parametrize(
    "coverage", [Coverage(1, F(0)), Coverage(0, F(1, 9)), Coverage(2, F(1))]
)
def test_a_refusal_leaves_the_year_incomplete(name, coverage):
    case = two_years(unresolved=0)
    case["table"][1] = replace(case["table"][1], **{name: coverage})
    assert [year.complete for year in years_of(case)] == [True, False]


@pytest.mark.parametrize("name", ["tax", "earnings", "losses"])
def test_an_unresolved_amount_leaves_the_year_incomplete(name):
    case = two_years(unresolved=-1 if name == "tax" else 0)
    row, payroll = case["table"][1], case["payroll"][1]
    if name == "earnings":
        case["table"][1] = replace(row, earnings_unresolved=F(1))
        case["payroll"][1] = replace(payroll, unresolved_earnings=F(1))
    if name == "losses":
        # A gain and a loss of the same size leave no unresolved net amount.
        case["payroll"][1] = replace(
            payroll, unresolved_se_loss_magnitude=F(1)
        )
    assert [year.complete for year in years_of(case)] == [True, False]


def test_the_carry_flag_leaves_a_year_complete():
    case = two_years(unresolved=0)
    case["table"][0] = replace(case["table"][0], odd_year_carry_affected=True)
    years = years_of(case)
    assert [year.odd_year_carry_affected for year in years] == [True, False]
    assert all(year.complete and year.complete_so_far for year in years)


# Properties on drawn years.


def test_no_income_is_lost_in_either_run():
    for _, case in draws(40):
        result = run(case)
        exact = {
            row.year: row.contributions_oasi
            + row.contributions_di
            + row.tax_oasi
            + row.tax_di
            + row.tax_fund_unresolved
            for row in case["table"]
        }
        for item in case["outside"]:
            exact[item.year] += item.other_income
        for assigned in runs_of(result).values():
            rows = rows_of(assigned)
            for year, income in exact.items():
                fed = rows["OASDI_combined", year].noninterest_income
                assert abs(fed - income) <= F(3, 2)
        for path in ("scheduled", "payable"):
            to_oasi, to_di = (
                [
                    row
                    for (fund, _), row in rows_of(assigned, path).items()
                    if fund == "OASDI_combined"
                ]
                for assigned in runs_of(result).values()
            )
            assert to_oasi == to_di and len(to_oasi) == len(exact)


def shuffled(rng, records):
    """Yield the records once, in a drawn order."""
    for index in rng.permutation(len(records)).tolist():
        yield records[index]


def test_shuffled_generators_change_nothing():
    names = ("table", "payroll", "outside", "interest_rates")
    for rng, case in draws(20):
        generators = {name: shuffled(rng, case[name]) for name in names}
        expected, result = run(case), run(case, **generators)
        assert result == expected
        pd.testing.assert_frame_equal(
            feed.run_table(result), feed.run_table(expected)
        )


def test_a_larger_refused_share_moves_no_amount():
    shares = [f"{name.split('_')[0]}_refused_share" for name in COVERAGES]
    for _, case in draws(20):
        larger = [
            replace(
                row,
                **{
                    name: Coverage(
                        getattr(row, name).refused_rows + 1,
                        (getattr(row, name).refused_share + 1) / 2,
                    )
                    for name in COVERAGES
                },
            )
            for row in case["table"]
        ]
        before, after = run(case), run(case, table=larger)
        assert (before.to_oasi, before.to_di) == (after.to_oasi, after.to_di)
        before, after = feed.run_table(before), feed.run_table(after)
        assert (after[shares] > before[shares]).all(axis=None)
        moved = [*shares, "complete", "complete_so_far"]
        pd.testing.assert_frame_equal(
            before.drop(columns=moved), after.drop(columns=moved)
        )


@pytest.mark.parametrize("convention", CONVENTIONS)
@pytest.mark.parametrize("unresolved_to", FUNDS)
def test_closing_matches_a_loop_over_the_raw_fields(convention, unresolved_to):
    for _, case in draws(40, whole=True):
        assigned = runs_of(run(case, interest_convention=convention))
        rows = rows_of(assigned[unresolved_to])
        rates = {item.year: item.rate for item in case["interest_rates"]}
        for fund in FUNDS:
            balance = F(case["opening_reserves"][fund])
            low = fund.lower()
            for row in case["table"]:
                (extra,) = (
                    item
                    for item in case["outside"]
                    if (item.fund, item.year) == (fund, row.year)
                )
                income = (
                    getattr(row, f"contributions_{low}")
                    + getattr(row, f"tax_{low}")
                    + extra.other_income
                )
                if fund == unresolved_to:
                    income += row.tax_fund_unresolved
                cost = (
                    getattr(row, f"paid_{low}")
                    + extra.administrative_cost
                    + extra.railroad_exchange
                    + extra.other_cost
                )
                rate = rates[row.year]
                timing = 1 + rate / 2 if convention == "mid_year_flows" else 1
                balance = (1 + rate) * balance + timing * (income - cost)
                assert rows[fund, row.year].closing_reserves == balance


def test_run_matches_the_called_modules():
    for _, case in draws(10):
        result = run(case)
        assert result.years == years_of(case)
        for to, assigned in runs_of(result).items():
            flows = feed.annual_flows(result.years, to)
            shared = {
                name: case[name]
                for name in (
                    "opening_reserves",
                    "interest_rates",
                    "interest_convention",
                )
            }
            shared["paid_benefit_tax"] = partial(case["paid_benefit_tax"], to)
            assert assigned.accounts == accounts.account_funds(flows, **shared)
            assert assigned.summary == summary.summarize_funds(
                flows,
                **shared,
                denominators=[
                    summary.AnnualDenominator(
                        year.year, round(year.taxable_payroll)
                    )
                    for year in result.years
                ],
                denominator_kind="taxable_payroll",
                last_year=case["last_year"],
                targets=case["targets"],
            )


def test_table_follows_the_account_rows():
    for _, case in draws(10):
        result = run(case)
        table = feed.run_table(result)
        rows = [
            (to, row)
            for to, assigned in runs_of(result).items()
            for row in assigned.accounts.rows
        ]
        assert len(table) == len(rows)
        years = {year.year: year for year in result.years}
        for line, (to, row) in zip(
            table.to_dict("records"), rows, strict=True
        ):
            keys = ("unresolved_to", "fund", "year", "path")
            assert [line[key] for key in keys] == [
                to,
                row.fund,
                row.year,
                row.path,
            ]
            for name in accounts.MONEY_FIELDS:
                assert line[name] == float(getattr(row, name) / 100)
            assert line["reserve_ratio"] == float(
                row.opening_reserves / row.scheduled_cost
            )
            year = years[row.year]
            for name in ("odd_year_carry_affected", "complete_so_far"):
                assert line[name] == getattr(year, name)
            assert line["losses_unresolved"] == float(
                year.losses_unresolved / 100
            )
            depletion = runs_of(result)[to].accounts.depletion_years[row.fund]
            if row.path == "payable" and depletion is not None:
                assert line["depletion_year"] == depletion
            else:
                assert pd.isna(line["depletion_year"])


def test_the_comparison_holds_each_row_of_both_runs():
    keys = ["fund", "year", "path"]
    for _, case in draws(10):
        result = run(case)
        table, beside = feed.run_table(result), feed.compare_runs(result)
        for to in FUNDS:
            own = f"_to_{to.lower()}"
            other = "_to_di" if to == "OASI" else "_to_oasi"
            side = beside.drop(
                columns=[name for name in beside if name.endswith(other)]
            ).rename(columns=lambda name, own=own: name.removesuffix(own))
            rows = table[table["unresolved_to"] == to].reset_index(drop=True)
            pd.testing.assert_frame_equal(
                side, rows.drop(columns="unresolved_to")[list(side.columns)]
            )
            assert not side.duplicated(keys).any()


def test_a_year_without_cost_has_no_reserve_ratio():
    case = two_years(unresolved=0)
    case["table"] = [
        replace(row, paid_oasi=F(0), paid_di=F(0)) for row in case["table"]
    ]
    table = feed.run_table(run(case))
    assert table["reserve_ratio"].isna().all()
    assert table["reserve_ratio"].dtype == float
    assert table["depletion_year"].isna().all()
    assert table["depletion_year"].dtype == "Int64"


# Tax on what a short fund pays.


def test_a_short_taxed_year_needs_the_function():
    case = two_years()
    with pytest.raises(accounts.PaidTaxMissingError, match="OASI.*2031"):
        run(case, paid_benefit_tax=None)
    # With enough reserves nobody asks for it.
    rich = case | {"opening_reserves": {"OASI": 200_000, "DI": 5_000}}
    result = run(rich, paid_benefit_tax=None)
    assert set(result.to_oasi.accounts.depletion_years.values()) == {None}


def test_the_function_learns_which_run_asks():
    case = two_years()
    asked = set()

    def tax(to, fund, year, paid):
        asked.add((to, fund, year))
        return half_the_tax(to, fund, year, paid)

    run(case, paid_benefit_tax=tax)
    assert asked == {
        (to, fund, 2031) for to in FUNDS for fund in ("OASI", "OASDI_combined")
    }


def pooled_answers(*, to_oasi=0, to_di=0):
    """INVENTED: move the pooled account's tax in one run by some cents."""
    extra = {"OASI": to_oasi, "DI": to_di}

    def tax(to, fund, year, paid):
        whole = half_the_tax(to, fund, year, paid)
        return whole + extra[to] if fund == "OASDI_combined" else whole

    return tax


@pytest.mark.parametrize("to", ["to_oasi", "to_di"])
@pytest.mark.parametrize("gap", [2, -2, 500])
def test_a_pooled_tax_that_depends_on_the_run_is_refused(to, gap):
    with pytest.raises(feed.AccountsFeedError, match="2031: .*pooled") as got:
        run(two_years(), paid_benefit_tax=pooled_answers(**{to: gap}))
    assert type(got.value) is feed.PooledTaxMismatchError
    # The message gives OASI's run first, both in cents.
    first, second = (
        -2_000 + (gap if name == to else 0) for name in ("to_oasi", "to_di")
    )
    assert f"gives {first} cents" in str(got.value)
    assert f"but {second} if" in str(got.value)


@pytest.mark.parametrize("to", ["to_oasi", "to_di"])
@pytest.mark.parametrize("gap", [0, 1, -1])
def test_a_cent_between_the_pooled_answers_is_rounding(to, gap):
    result = run(two_years(), paid_benefit_tax=pooled_answers(**{to: gap}))
    for name, assigned in runs_of(result).items():
        row = rows_of(assigned, "payable")["OASDI_combined", 2031]
        # Each run keeps its own answer.
        own = -2_000 + (gap if name == to[3:].upper() else 0)
        assert row.benefit_tax == own
        # 1,050 + 1,000 for a cost of 2,100 leaves 50, less the tax.
        assert row.shortfall == 5_000 - own


def test_the_pooled_account_asks_for_both_runs_at_one_payment():
    asked = []

    def tax(to, fund, year, paid):
        if fund == "OASDI_combined":
            asked.append((to, year, paid))
        return half_the_tax(to, fund, year, paid)

    run(two_years(), paid_benefit_tax=tax)
    # Two rounds in each run: 2,010 leaves room for 2,030.
    assert list(batched(asked, 2, strict=True)) == [
        (("OASI", 2031, paid), ("DI", 2031, paid))
        for _ in FUNDS
        for paid in (201_000, 203_000)
    ]


def test_one_funds_own_account_asks_for_its_run_alone():
    # OASI's own tax is -20 or 0, which isn't a mismatch.
    asked = []

    def tax(to, fund, year, paid):
        if fund == "OASI":
            asked.append(to)
        return half_the_tax(to, fund, year, paid)

    run(two_years(), paid_benefit_tax=tax)
    assert asked == sorted(asked, reverse=True)
    assert set(asked) == set(FUNDS)


@pytest.mark.parametrize("to", FUNDS)
@pytest.mark.parametrize("answer", [None, -2_000.0, True, "0"])
def test_an_unusable_pooled_answer_is_refused(to, answer):
    def tax(home, fund, year, paid):
        if (home, fund) == (to, "OASDI_combined"):
            return answer
        return half_the_tax(home, fund, year, paid)

    with pytest.raises(accounts.PaidTaxInvalidError, match="combined.* 2031"):
        run(two_years(), paid_benefit_tax=tax)


def test_a_function_that_misses_the_scheduled_tax_is_refused():
    def tax(to, fund, year, paid):
        return 9_999_999

    with pytest.raises(accounts.PaidTaxInvalidError, match="scheduled"):
        run(two_years(), paid_benefit_tax=tax)


def test_short_years_keep_the_tax_on_what_is_paid():
    short = 0
    for _, case in draws(40):
        for to, assigned in runs_of(run(case)).items():
            for (fund, year), row in rows_of(assigned, "payable").items():
                if not row.shortfall:
                    assert row.benefit_tax == full_tax(case, to, fund, year)
                    continue
                short += 1
                tax = case["paid_benefit_tax"](
                    to, fund, year, int(row.cost_paid)
                )
                assert abs(row.benefit_tax - tax) <= 1
                assert 0 <= row.closing_reserves <= 2
    assert short > 40


def test_a_real_table_runs_through():
    """The table's own rows, not the stand-in, reach the accounts."""
    months = [YearMonth(2029, 12), *(YearMonth(2030, m) for m in range(1, 12))]
    parameters = {
        2030: PayrollParameters(
            10_000_000,
            F(62, 1000),
            F(62, 1000),
            F(124, 1000),
            F(153, 1000),
            40_000,
            10_000,
        )
    }
    people = [person("a", 10, ("covered_wage", 60_000))]
    units = [("u", 1_200_000, 0), ("v", 0, 600_000), ("w", 6_000, 6_000)]
    table = table_module.build_yearly_program_table(
        [2030],
        family_months=[
            table_module.FamilyMonth(
                name,
                month,
                F(10),
                (table_module.Payment(name, name, kind, paid, F(10)),),
                None,
            )
            for name, kind, paid in (
                ("r", "retirement", 100_000),
                ("d", "disability", 50_000),
            )
            for month in months
        ],
        people=people,
        refused_people=[],
        payroll_parameters=parameters,
        unit_taxes=[
            table_module.UnitTax(
                name,
                2030,
                F(10),
                oasi,
                di,
                FundAllocation(Decimal(30), Decimal(5), Decimal(35)),
                None,
            )
            for name, oasi, di in units
        ],
    )
    payroll = build_annual_payroll(people, parameters)
    result = run(
        one_year(),
        table=table,
        payroll=payroll,
        opening_reserves=dict(
            zip(FUNDS, cents(100_000, 100_000), strict=True)
        ),
        paid_benefit_tax=None,
    )
    (year,) = result.years
    # 74,400 of contributions, 1.8 points of 600,000 for DI, and 300 of tax.
    assert (year.income_oasi, year.income_di) == cents(63_962, 11_266)
    assert (year.cost_oasi, year.cost_di) == cents(120_700, 60_200)
    assert year.tax_hi == 15_000


# Refusals.


def changed(name, index, **changes):
    """Change fields of one record in one of a case's lists."""

    def change(case):
        case[name][index] = replace(case[name][index], **changes)

    return change


def dropped(name, index):
    return lambda case: case[name].pop(index)


def repeated(name, index):
    return lambda case: case[name].append(case[name][index])


def without(field):
    """Give the table's second row as a record that lacks one field."""

    def change(case):
        row = case["table"][1]
        kept = {
            item.name: getattr(row, item.name)
            for item in fields(row)
            if item.name != field
        }
        case["table"][1] = type("Row", (), kept)()

    return change


REFUSALS = [
    *(
        (feed.TableFieldError, "2031", without(name))
        for name in (*AMOUNTS, *COVERAGES, "odd_year_carry_affected")
    ),
    (feed.TableFieldError, "year", without("year")),
    *(
        (feed.TableFieldError, "2031", changed("table", 1, **{name: value}))
        for name in AMOUNTS
        for value in (1.0, True, "1", float("nan"))
    ),
    *(
        (feed.TableFieldError, "2031", changed("table", 1, **{name: value}))
        for name in COVERAGES
        for value in (
            None,
            Coverage(1, None),
            Coverage(1, 0.5),
            Coverage(1, F(-1, 100)),
            Coverage(1, F(101, 100)),
            Coverage(1, 48),
            Coverage(-1, F(0)),
            Coverage(None, F(0)),
            Coverage(True, F(0)),
        )
    ),
    (
        feed.TableFieldError,
        "2031",
        changed("table", 1, odd_year_carry_affected=None),
    ),
    (feed.TableFieldError, "year", changed("table", 1, year=2031.0)),
    *(
        (feed.YearMismatchError, "2031", repeated(name, -1))
        for name in ("table", "payroll", "outside")
    ),
    *(
        (feed.YearMismatchError, "2031", dropped(name, -1))
        for name in ("table", "payroll", "outside")
    ),
    (feed.YearMismatchError, "2032", changed("payroll", 1, year=2032)),
    (feed.YearMismatchError, "2032", changed("outside", 3, year=2032)),
    (feed.YearMismatchError, "year", changed("payroll", 1, year=2031.0)),
    (feed.YearMismatchError, "year", changed("outside", 3, year="2031")),
    *(
        (feed.FundNameError, "2031", changed("outside", 3, fund=name))
        for name in ("HI", "di", "OASDI_combined", "", None)
    ),
    *(
        (
            feed.PayrollMismatchError,
            "2031",
            changed("payroll", 1, **{name: value}),
        )
        for name in (
            "total_contributions",
            "total_earnings",
            "unresolved_earnings",
        )
        for value in (F(1, 7), None, 100_000.0)
    ),
    *(
        (
            feed.PayrollMismatchError,
            "2031",
            changed("payroll", 1, **{name: value}),
        )
        for name in (
            "oasdi_person_taxable_payroll",
            "unresolved_se_loss_magnitude",
        )
        for value in (None, 1.0)
    ),
    *(
        (
            feed.PayrollMismatchError,
            "2031",
            changed("table", 1, **{name: F(7)}),
        )
        for name in ("contributions_oasi", "contributions_di", "earnings")
    ),
    *(
        (
            feed.OutsideAmountError,
            "2031",
            changed("outside", 3, **{name: value}),
        )
        for name in OUTSIDE
        for value in (None, 1.0, F(1), True, "1")
    ),
    *(
        (feed.OutsideAmountError, "2031", changed("outside", 3, **{name: -1}))
        for name in OUTSIDE
        if name != "railroad_exchange"
    ),
    *(
        (feed.OutsideAmountError, "2031", changed("outside", 3, source=value))
        for value in ("", "  \n", None, 7)
    ),
    (
        feed.NegativeTotalError,
        "2031",
        changed("table", 1, tax_oasi=F(-90_001)),
    ),
    (feed.NegativeTotalError, "2031", changed("table", 1, tax_di=F(-10_001))),
    (
        # The tax alone can't lift a fund's other income above 0.
        feed.NegativeTotalError,
        "2031: DI's income without tax",
        lambda case: (
            changed(
                "table",
                1,
                contributions_oasi=F(110_000),
                contributions_di=F(-10_000),
                tax_di=F(20_000),
            )(case),
        ),
    ),
    (
        feed.NegativeTotalError,
        "2031",
        changed("table", 1, tax_fund_unresolved=F(-20_001, 2)),
    ),
    (
        # In cents, 90,000 - 87,000 - 4,000: only OASI's run is below 0.
        feed.NegativeTotalError,
        "2031: OASI",
        changed("table", 1, tax_oasi=F(-87_000)),
    ),
    (
        # DI is a third of a cent below 0, unless it gets the cent of tax.
        feed.NegativeTotalError,
        "2031: DI",
        changed("table", 1, tax_di=F(-30_001, 3), tax_fund_unresolved=F(1)),
    ),
    (
        feed.NegativeTotalError,
        "2031: DI",
        # A cost a third of a cent below 0 would round to 0.
        lambda case: (
            changed("table", 1, paid_di=F(2, 3))(case),
            changed("outside", 3, railroad_exchange=-1)(case),
        ),
    ),
    (
        feed.NegativeTotalError,
        "2031",
        changed("outside", 2, railroad_exchange=-200_001),
    ),
    (
        feed.NegativeTotalError,
        "2031",
        changed("outside", 3, railroad_exchange=-10_001),
    ),
    (
        feed.RateUnitError,
        "2030",
        changed("interest_rates", 0, rate=F(5)),
    ),
    (
        feed.RateUnitError,
        "2031",
        changed("interest_rates", 1, rate=F(5)),
    ),
    (feed.RateUnitError, "2031", changed("interest_rates", 1, rate=5)),
]


@pytest.mark.parametrize(("error", "named", "change"), REFUSALS)
def test_refusals_name_the_year(error, named, change):
    case = two_years()
    run(case)
    change(case)
    with pytest.raises(error, match=named) as caught:
        run(case)
    assert type(caught.value) is error
    assert isinstance(caught.value, feed.AccountsFeedError)
    assert isinstance(caught.value, ValueError)


def test_wrong_records_are_refused():
    case = two_years()
    with pytest.raises(feed.PayrollMismatchError):
        run(case, payroll=[2030, 2031])
    with pytest.raises(feed.OutsideAmountError):
        run(case, outside=[2030, 2031])
    with pytest.raises(feed.TableFieldError):
        run(case, table=[2030, 2031])


def test_unknown_amounts_are_listed_before_anything_else():
    case = two_years()
    case["table"] = [
        replace(case["table"][0], tax_oasi=None, tax_hi=None),
        replace(
            case["table"][1],
            earnings_unresolved=None,
            # Each of these would raise another error on its own.
            paid_di=1.0,
            payment_coverage=None,
        ),
    ]
    case["payroll"].pop()
    case["outside"].clear()
    case["interest_rates"] = [accounts.AnnualRate(2030, F(5))]
    with pytest.raises(feed.UnknownAmountError) as caught:
        run(case)
    assert str(caught.value).endswith(
        "2030 tax_oasi, 2030 tax_hi, 2031 earnings_unresolved"
    )


@pytest.mark.parametrize("name", AMOUNTS)
def test_an_unknown_amount_is_never_zero(name):
    case = two_years()
    case["table"][0] = replace(case["table"][0], **{name: None})
    with pytest.raises(feed.UnknownAmountError, match=f"2030 {name}$"):
        run(case)


@pytest.mark.parametrize("name", ["HI", "oasi", "", None])
def test_flows_need_a_fund_for_the_unresolved_tax(name):
    with pytest.raises(feed.FundNameError):
        feed.annual_flows(years_of(two_years()), name)


def test_zero_totals_and_the_highest_rate_run():
    case = two_years(unresolved=0)
    changed("table", 1, tax_di=F(-10_000))(case)
    changed("outside", 3, railroad_exchange=-10_000)(case)
    changed("interest_rates", 1, rate=F(1))(case)
    row = rows_of(run(case).to_oasi)["DI", 2031]
    assert (row.noninterest_income, row.scheduled_cost) == (0, 0)


@pytest.mark.parametrize(
    ("error", "change"),
    [
        (
            accounts.EmptyYearsError,
            lambda case: [
                case[name].clear() for name in ("table", "payroll", "outside")
            ],
        ),
        (accounts.RateYearMismatchError, dropped("interest_rates", 1)),
        (accounts.NegativeRateError, changed("interest_rates", 1, rate=F(-1))),
        (accounts.ExactValueError, changed("interest_rates", 1, rate=0.05)),
        (
            summary.NonpositiveDenominatorError,
            changed("payroll", 1, oasdi_person_taxable_payroll=F(1, 2)),
        ),
        (summary.PeriodEndError, lambda case: case.update(last_year=2032)),
        (summary.TargetFundsError, lambda case: case["targets"].pop("DI")),
        (
            summary.SummaryTypeError,
            lambda case: case.update(opening_reserves=1),
        ),
        (
            accounts.InvalidInterestConventionError,
            lambda case: case.update(interest_convention="monthly"),
        ),
        (
            accounts.YearGapError,
            lambda case: [
                changed(name, index, year=2032)(case)
                for name, index in (
                    ("table", 1),
                    ("payroll", 1),
                    ("outside", 2),
                    ("outside", 3),
                    ("interest_rates", 1),
                )
            ],
        ),
    ],
)
def test_errors_of_the_called_modules_pass_through(error, change):
    case = two_years()
    change(case)
    with pytest.raises(error):
        run(case)


def test_whole_cents_may_be_ints():
    case = two_years()
    table = [
        replace(
            row,
            **{name: int(getattr(row, name)) for name in AMOUNTS},
            payment_coverage=Coverage(0, 0),
        )
        for row in case["table"]
    ]
    assert years_of(case, table=table) == years_of(case)


def test_fixed_width_integers_do_not_overflow():
    big = 2**62
    wide = F(np.int64(big), np.int64(1))
    assert type(wide.numerator) is np.int64
    case = two_years()
    changed("table", 1, contributions_oasi=wide, tax_oasi=wide)(case)
    changed("payroll", 1, total_contributions=F(big + 10_000))(case)
    year = years_of(case)[1]
    assert year.income_oasi == 2 * big
    assert type(year.income_oasi.numerator) is int


def test_records_are_frozen_and_no_argument_has_a_default():
    result = run(two_years())
    records = [
        outside_year("OASI", 2030),
        result,
        result.years[0],
        result.to_oasi,
    ]
    for record in records:
        with pytest.raises(FrozenInstanceError):
            setattr(record, fields(record)[0].name, None)
        assert all(item.default is MISSING for item in fields(record))
    for function in (
        feed.feed_years,
        feed.annual_flows,
        feed.run_accounts,
        feed.run_table,
        feed.compare_runs,
    ):
        for item in inspect.signature(function).parameters.values():
            assert item.default is inspect.Parameter.empty
