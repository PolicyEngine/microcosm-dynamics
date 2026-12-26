"""Check accounts against hand arithmetic and INVENTED bounded flows."""

from dataclasses import FrozenInstanceError, replace
from decimal import Decimal
from fractions import Fraction

import numpy as np
import pytest
from hypothesis import Phase, example, given, settings
from hypothesis import strategies as st

from populace_dynamics import trust_fund_accounts as accounts

CONVENTIONS = ("opening_balance", "mid_year_flows")
FUNDS = ("OASI", "DI", "OASDI_combined")
FIELDS = (
    "opening_reserves",
    "noninterest_income",
    "interest",
    "scheduled_cost",
    "cost_paid",
    "shortfall",
    "closing_reserves",
)
PROPERTY_SETTINGS = settings(
    max_examples=100,
    deadline=None,
    phases=(
        Phase.explicit,
        Phase.reuse,
        Phase.generate,
        Phase.target,
        Phase.shrink,
    ),
)


def run(flows, reserves, rates, convention):
    return accounts.account_funds(
        flows,
        opening_reserves=reserves,
        interest_rates=rates,
        interest_convention=convention,
    )


def values(row):
    return tuple(getattr(row, field) for field in FIELDS)


def indexed(result):
    return {(row.fund, row.path, row.year): row for row in result.rows}


def depletion_order(result, fund, after_range):
    year = result.depletion_years[fund]
    return after_range if year is None else year


def invented(oasi, di, opening=(0, 0), rate=Fraction(0)):
    """Build INVENTED inputs; pairs contain income and scheduled cost."""
    flows = [
        accounts.AnnualFlow(fund, 8100 + index, income, cost, 0)
        for fund, pairs in (("OASI", oasi), ("DI", di))
        for index, (income, cost) in enumerate(pairs)
    ]
    rates = [accounts.AnnualRate(8100 + i, rate) for i in range(len(oasi))]
    return flows, dict(zip(("OASI", "DI"), opening, strict=True)), rates


@st.composite
def scenarios(draw, zero_rate=False):
    """Generate INVENTED small amounts, bounded horizons and exact rates."""
    count = draw(st.integers(min_value=1, max_value=8))
    amount = st.integers(min_value=0, max_value=10_000)
    annual = draw(
        st.lists(
            st.tuples(amount, amount, amount, amount),
            min_size=count,
            max_size=count,
        )
    )
    openings = draw(st.tuples(amount, amount))
    flows, reserves, _ = invented(
        [(oi, oc) for oi, oc, _, _ in annual],
        [(di, dc) for _, _, di, dc in annual],
        openings,
    )
    basis_points = draw(
        st.lists(
            st.just(0) if zero_rate else st.integers(0, 300),
            min_size=count,
            max_size=count,
        )
    )
    rates = [
        accounts.AnnualRate(8100 + index, Fraction(bp, 10_000))
        for index, bp in enumerate(basis_points)
    ]
    return (
        tuple(draw(st.permutations(flows))),
        reserves,
        tuple(draw(st.permutations(rates))),
    )


def independent_path(opening, annual, rates, convention, payable):
    """Recompute from an end-balance recurrence, then recover paid cost."""
    # INVENTED inputs only. Derive end balance first, independently of the
    # engine's available-payment calculation; clamp only the payable balance.
    balance = Fraction(opening)
    answer = []
    for year in sorted(annual):
        income, cost = map(Fraction, annual[year])
        rate = rates[year]
        flow_factor = 1 + (rate / 2 if convention == "mid_year_flows" else 0)
        end = (1 + rate) * balance + flow_factor * (income - cost)
        if payable:
            end = max(Fraction(0), end)
        paid = (
            (1 + rate) * balance + flow_factor * income - end
        ) / flow_factor
        interest = end - balance - income + paid
        answer.append(
            (balance, income, interest, cost, paid, cost - paid, end)
        )
        balance = end
    return answer


@pytest.mark.parametrize("convention", CONVENTIONS)
@PROPERTY_SETTINGS
@given(scenarios())
def test_path_invariants_and_independent_recomputation(convention, scenario):
    flows, reserves, rates = scenario
    result = run(*scenario, convention)
    rows = indexed(result)
    years = sorted({flow.year for flow in flows})
    rate_by_year = {item.year: item.rate for item in rates}
    assert len(result.rows) == 6 * len(years)
    assert len(rows) == len(result.rows)
    assert [(row.year, row.path, row.fund) for row in result.rows] == [
        (year, path, fund)
        for year in years
        for path in ("scheduled", "payable")
        for fund in FUNDS
    ]
    for fund in FUNDS:
        annual = {
            year: tuple(
                sum(
                    getattr(flow, field)
                    for flow in flows
                    if flow.year == year
                    and (fund == "OASDI_combined" or flow.fund == fund)
                )
                for field in ("noninterest_income", "scheduled_cost")
            )
            for year in years
        }
        opening = (
            sum(reserves.values()) if fund == FUNDS[2] else reserves[fund]
        )
        for path in ("scheduled", "payable"):
            reference = independent_path(
                opening, annual, rate_by_year, convention, path == "payable"
            )
            prior = Fraction(opening)
            for year, expected in zip(years, reference, strict=True):
                row = rows[fund, path, year]
                assert values(row) == expected
                assert all(type(value) is Fraction for value in values(row))
                assert row.opening_reserves == prior
                assert row.closing_reserves == (
                    row.opening_reserves
                    + row.noninterest_income
                    + row.interest
                    - row.cost_paid
                )
                assert 0 <= row.cost_paid <= row.scheduled_cost
                assert row.cost_paid + row.shortfall == row.scheduled_cost
                if path == "scheduled":
                    assert row.cost_paid == row.scheduled_cost
                    assert row.shortfall == 0
                else:
                    assert row.closing_reserves >= 0
                prior = row.closing_reserves
        short_years = [
            year for year in years if rows[fund, "payable", year].shortfall
        ]
        depletion = short_years[0] if short_years else None
        assert result.depletion_years[fund] == depletion
        for year in years:
            if depletion is None or year < depletion:
                assert values(rows[fund, "scheduled", year]) == values(
                    rows[fund, "payable", year]
                )
    for year, separate in zip(years, result.separate_payable, strict=True):
        assert separate.fund == "OASDI_separate"
        assert separate.path == "payable"
        assert separate.year == year
        assert all(type(v) is Fraction for v in values(separate))
        for field in FIELDS:
            assert getattr(rows[FUNDS[2], "scheduled", year], field) == sum(
                getattr(rows[fund, "scheduled", year], field)
                for fund in FUNDS[:2]
            )
            assert getattr(separate, field) == sum(
                getattr(rows[fund, "payable", year], field)
                for fund in FUNDS[:2]
            )


@pytest.mark.parametrize("convention", CONVENTIONS)
@PROPERTY_SETTINGS
@given(scenarios())
def test_combined_against_separate(convention, scenario):
    result = run(*scenario, convention)
    rows = indexed(result)
    years = sorted({row.year for row in result.rows})
    after_range = years[-1] + 1
    first_separate = min(
        depletion_order(result, f, after_range) for f in FUNDS[:2]
    )
    assert depletion_order(result, FUNDS[2], after_range) >= first_separate
    for separate in result.separate_payable:
        combined = rows[FUNDS[2], "payable", separate.year]
        assert combined.closing_reserves <= separate.closing_reserves
        if separate.year < first_separate:
            assert values(combined) == values(separate)


@pytest.mark.parametrize("convention", CONVENTIONS)
@PROPERTY_SETTINGS
@given(scenarios(zero_rate=True))
def test_zero_rate_cumulative_combined_payment_bound(convention, scenario):
    result = run(*scenario, convention)
    rows = indexed(result)
    combined_total = separate_total = Fraction(0)
    for separate in result.separate_payable:
        combined_total += rows[FUNDS[2], "payable", separate.year].cost_paid
        separate_total += separate.cost_paid
        assert combined_total >= separate_total


@pytest.mark.parametrize("convention", CONVENTIONS)
@pytest.mark.parametrize("change", ("income", "cost"))
@PROPERTY_SETTINGS
@given(
    scenarios(),
    st.integers(min_value=0, max_value=15),
    st.integers(min_value=0, max_value=1_000_000),
)
def test_monotonicity_in_income_and_cost(
    convention, change, scenario, index, amount
):
    flows, reserves, rates = scenario
    index %= len(flows)
    chosen = flows[index]
    replacement = (
        replace(chosen, noninterest_income=chosen.noninterest_income + amount)
        if change == "income"
        else replace(
            chosen, scheduled_cost=max(0, chosen.scheduled_cost - amount)
        )
    )
    modified = list(flows)
    modified[index] = replacement
    original = run(*scenario, convention)
    improved = run(modified, reserves, rates, convention)
    old_rows, new_rows = indexed(original), indexed(improved)
    after_range = max(flow.year for flow in flows) + 1
    for fund in FUNDS:
        assert depletion_order(improved, fund, after_range) >= depletion_order(
            original, fund, after_range
        )
        for key, old in old_rows.items():
            if key[0] == fund:
                new = new_rows[key]
                assert new.closing_reserves >= old.closing_reserves
                if old.year < chosen.year or fund not in (
                    chosen.fund,
                    FUNDS[2],
                ):
                    assert values(new) == values(old)


@PROPERTY_SETTINGS
@given(scenarios(zero_rate=True))
def test_zero_rate_conventions_agree(scenario):
    assert run(*scenario, CONVENTIONS[0]) == run(*scenario, CONVENTIONS[1])


@pytest.mark.parametrize("convention", CONVENTIONS)
@PROPERTY_SETTINGS
@given(scenarios())
def test_determinism_and_row_order(convention, scenario):
    flows, reserves, rates = scenario
    original = run(*scenario, convention)
    assert original == run(*scenario, convention)
    assert original == run(
        reversed(flows),
        dict(reversed(tuple(reserves.items()))),
        reversed(rates),
        convention,
    )


@PROPERTY_SETTINGS
@given(
    st.integers(min_value=0, max_value=10_000),
    st.integers(min_value=0, max_value=10_000),
    st.integers(min_value=1, max_value=300),
)
def test_closed_form_substitution(opening, income, basis_points):
    rate = Fraction(basis_points, 10_000)
    scenario = invented(
        [(income, 3 * opening + income + 1)], [(0, 0)], (opening, 0), rate
    )
    result = run(*scenario, "mid_year_flows")
    row = indexed(result)["OASI", "payable", 8100]
    assert row.shortfall > 0
    assert row.closing_reserves == 0
    assert row.interest == rate * (
        row.opening_reserves + (row.noninterest_income - row.cost_paid) / 2
    )
    assert row.cost_paid == opening + income + row.interest
    assert row.cost_paid == (
        (1 + rate) * opening + (1 + rate / 2) * income
    ) / (1 + rate / 2)


@pytest.mark.parametrize("convention", CONVENTIONS)
def test_never_short_hand_calculation(convention):
    # INVENTED: B=80, I=40, C=20, r=1/10. Opening interest is 8, then
    # 54/5; closes are 108, 694/5. Mid-year interest is 9, then 119/10;
    # closes are 109, 1409/10. Both paths pay 20 each year.
    scenario = invented(
        [(40, 20), (40, 20)], [(0, 0), (0, 0)], (80, 0), Fraction(1, 10)
    )
    result = run(*scenario, convention)
    rows = indexed(result)
    interests, closings = (
        ((Fraction(8), Fraction(54, 5)), (Fraction(108), Fraction(694, 5)))
        if convention == "opening_balance"
        else (
            (Fraction(9), Fraction(119, 10)),
            (Fraction(109), Fraction(1409, 10)),
        )
    )
    for path in ("scheduled", "payable"):
        for index, year in enumerate((8100, 8101)):
            row = rows["OASI", path, year]
            assert row.interest == interests[index]
            assert row.closing_reserves == closings[index]
            assert row.cost_paid == 20
    assert dict(result.depletion_years) == dict.fromkeys(FUNDS)


@pytest.mark.parametrize("convention", CONVENTIONS)
def test_shortfall_then_recovery_hand_calculation(convention):
    # INVENTED: B=20, first I=10,C=80,r=1/5. Opening pays 34 with
    # interest 4; mid-year pays 350/11 with interest 20/11. Both close 0.
    # Next I=90,C=30: opening pays 30, interest 0, closes 60; mid-year
    # pays 30, interest 6, closes 66. Scheduled closes first -46 or -53;
    # next interest is -46/5 or -23/5, so negative balances incur a charge.
    scenario = invented(
        [(10, 80), (90, 30)], [(0, 0), (0, 0)], (20, 0), Fraction(1, 5)
    )
    result = run(*scenario, convention)
    rows = indexed(result)
    first = rows["OASI", "payable", 8100]
    second = rows["OASI", "payable", 8101]
    opening_mode = convention == "opening_balance"
    assert first.cost_paid == (34 if opening_mode else Fraction(350, 11))
    assert first.interest == (4 if opening_mode else Fraction(20, 11))
    assert first.shortfall == (46 if opening_mode else Fraction(530, 11))
    assert first.closing_reserves == second.opening_reserves == 0
    assert second.cost_paid == 30
    assert second.shortfall == 0
    assert second.interest == (0 if opening_mode else 6)
    assert second.closing_reserves == (60 if opening_mode else 66)
    assert rows["OASI", "scheduled", 8100].closing_reserves == (
        -46 if opening_mode else -53
    )
    assert rows["OASI", "scheduled", 8101].interest == (
        Fraction(-46, 5) if opening_mode else Fraction(-23, 5)
    )
    assert result.depletion_years["OASI"] == 8100


@pytest.mark.parametrize("convention", CONVENTIONS)
def test_zero_opening_hand_calculation(convention):
    # INVENTED: B=0,I=30,C=10,r=1/5. Interest is 0 or 2, closing 20 or 22.
    result = run(
        *invented([(30, 10)], [(0, 0)], rate=Fraction(1, 5)), convention
    )
    row = indexed(result)["OASI", "payable", 8100]
    assert row.cost_paid == 10
    assert row.interest == (0 if convention == "opening_balance" else 2)
    assert row.closing_reserves == (
        20 if convention == "opening_balance" else 22
    )
    assert result.depletion_years["OASI"] is None


@pytest.mark.parametrize("convention", CONVENTIONS)
def test_one_fund_short_combined_not_short(convention):
    # INVENTED: OASI B=0,C=50; DI B=100,C=0; no income,r=1/10.
    # Separate pays 0 and closes 110. Combined pays 50; interest is 10
    # or 15/2, and closing is 60 or 115/2. Pooling covers the shortfall.
    result = run(
        *invented([(0, 50)], [(0, 0)], (0, 100), Fraction(1, 10)), convention
    )
    rows = indexed(result)
    combined = rows[FUNDS[2], "payable", 8100]
    assert result.depletion_years["OASI"] == 8100
    assert result.depletion_years[FUNDS[2]] is None
    assert result.separate_payable[0].cost_paid == 0
    assert result.separate_payable[0].closing_reserves == 110
    assert combined.cost_paid == 50
    assert combined.interest == (
        10 if convention == "opening_balance" else Fraction(15, 2)
    )
    assert combined.closing_reserves == (
        60 if convention == "opening_balance" else Fraction(115, 2)
    )


@pytest.mark.parametrize("convention", CONVENTIONS)
def test_combined_need_not_pay_more_each_year(convention):
    # INVENTED pinned counterexample: OASI B=0, DI B=100, no income,
    # costs OASI (50,0), DI (0,100), r=0. Separate pays (0,100),
    # combined pays (50,50): spending pooled reserves early reduces later pay.
    result = run(
        *invented([(0, 50), (0, 0)], [(0, 0), (0, 100)], (0, 100)), convention
    )
    rows = indexed(result)
    assert [row.cost_paid for row in result.separate_payable] == [0, 100]
    assert [
        rows[FUNDS[2], "payable", year].cost_paid for year in (8100, 8101)
    ] == [50, 50]


@pytest.mark.parametrize("convention", CONVENTIONS)
def test_positive_rate_has_no_cumulative_payment_bound(convention):
    # INVENTED minimized family: B_DI=1, OASI costs (1,0), DI (0,2), r=1/10.
    # Opening totals: separate 121/100, combined 111/100. Mid-year totals:
    # separate 121/105, combined 221/210. Pooling gives up interest.
    result = run(
        *invented([(0, 1), (0, 0)], [(0, 0), (0, 2)], (0, 1), Fraction(1, 10)),
        convention,
    )
    separate = sum(row.cost_paid for row in result.separate_payable)
    combined = sum(
        row.cost_paid
        for row in result.rows
        if row.fund == FUNDS[2] and row.path == "payable"
    )
    assert separate == (
        Fraction(121, 100)
        if convention == "opening_balance"
        else Fraction(121, 105)
    )
    assert combined == (
        Fraction(111, 100)
        if convention == "opening_balance"
        else Fraction(221, 210)
    )
    assert combined < separate


def test_positive_rate_conventions_differ():
    # INVENTED B=10,I=20,C=10,r=1/5: interest 2 versus 3, closing 22 versus 23.
    scenario = invented([(20, 10)], [(0, 0)], (10, 0), Fraction(1, 5))
    opening = indexed(run(*scenario, "opening_balance"))[
        "OASI", "payable", 8100
    ]
    mid_year = indexed(run(*scenario, "mid_year_flows"))[
        "OASI", "payable", 8100
    ]
    assert (opening.interest, opening.closing_reserves) == (2, 22)
    assert (mid_year.interest, mid_year.closing_reserves) == (3, 23)


@pytest.mark.parametrize("convention", CONVENTIONS)
@pytest.mark.parametrize(
    "replacement", (-1, 1.0, True, Decimal("1.00"), Fraction(1, 2))
)
def test_opening_reserves_snapshot(convention, replacement):
    # INVENTED zero balances and flows leave nothing to pay on either path.
    flows, reserves, rates = invented([(0, 0)], [(0, 0)])

    def changing_flows():
        reserves["OASI"] = replacement
        yield from flows

    result = run(changing_flows(), reserves, rates, convention)
    for row in (*result.rows, *result.separate_payable):
        assert row.opening_reserves == row.cost_paid == row.shortfall == 0


@pytest.mark.parametrize(
    "argument", ("opening_reserves", "flows", "interest_convention")
)
def test_name_snapshot(argument):
    class FirstMatchOnly(str):
        __hash__ = str.__hash__
        matched = False

        def __eq__(self, other):
            if self.matched or not super().__eq__(other):
                return False
            self.matched = True
            return True

    # INVENTED mid-year interest on half the income is 2 cents.
    flows, reserves, rates = invented([(8, 0)], [(0, 0)], rate=Fraction(1, 2))
    convention = "mid_year_flows"
    if argument == "opening_reserves":
        reserves = {FirstMatchOnly("OASI"): 0, "DI": 0}
    elif argument == "flows":
        flows[0] = replace(flows[0], fund=FirstMatchOnly("OASI"))
    else:
        convention = FirstMatchOnly(convention)
    result = run(flows, reserves, rates, convention)
    assert indexed(result)["OASI", "payable", 8100].interest == 2


@pytest.mark.parametrize("convention", CONVENTIONS)
def test_interest_rate_snapshot(convention):
    # INVENTED opening of 2 earns 1 cent under either convention.
    flows, reserves, rates = invented(
        [(0, 0)], [(0, 0)], (2, 0), Fraction(1, 2)
    )

    def changing_rates():
        yield rates[0]
        # Deliberately bypass Fraction's immutability after validation.
        object.__setattr__(rates[0].rate, "_numerator", -1)

    result = run(flows, reserves, changing_rates(), convention)
    for path in ("scheduled", "payable"):
        assert indexed(result)["OASI", path, 8100].interest == 1


@pytest.mark.parametrize("convention", CONVENTIONS)
@pytest.mark.parametrize(
    "rate,opening",
    [
        (Fraction(np.int8(2), 3), 64),
        (Fraction(1, np.int8(7)), 64),
        (Fraction(np.int64(5), 7), 2**61),
    ],
)
def test_fixed_width_interest_rate(convention, rate, opening):
    # INVENTED opening reserves earn one year's interest at each rate.
    plain = Fraction(int(rate.numerator), int(rate.denominator))
    flows, reserves, rates = invented([(0, 0)], [(0, 0)], (opening, 0), rate)
    rows = indexed(run(flows, reserves, rates, convention))
    for path in ("scheduled", "payable"):
        row = rows["OASI", path, 8100]
        assert row.closing_reserves == opening * (1 + plain)
        assert row.interest == opening * plain
        assert type(row.interest.numerator) is int
        assert type(row.interest.denominator) is int


@pytest.mark.parametrize("convention", CONVENTIONS)
def test_depletion_in_year_zero(convention):
    # INVENTED costs of 3 and 5 go entirely unpaid, even with pooling.
    result = run(
        [
            accounts.AnnualFlow("OASI", 0, 0, 3, 0),
            accounts.AnnualFlow("DI", 0, 0, 5, 0),
        ],
        {"OASI": 0, "DI": 0},
        [accounts.AnnualRate(0, Fraction(0))],
        convention,
    )
    assert result.depletion_years == dict.fromkeys(FUNDS, 0)
    assert all(depletion_order(result, fund, 1) == 0 for fund in FUNDS)


@pytest.mark.parametrize("convention", CONVENTIONS)
def test_exact_exhaustion_is_not_depletion(convention):
    # INVENTED: paying all 17 cents with no reserve left is not a shortfall.
    result = run(*invented([(0, 17)], [(0, 0)], (17, 0)), convention)
    assert indexed(result)["OASI", "payable", 8100].closing_reserves == 0
    assert result.depletion_years["OASI"] is None


@pytest.mark.parametrize("convention", CONVENTIONS)
def test_large_exact_inputs_and_forty_year_horizon(convention):
    # INVENTED amounts stay within the money bound across the long horizon.
    scenario = invented(
        [(1, 2)] * 40, [(2, 1)] * 40, (10**12, 0), Fraction(1, 10_000)
    )
    result = run(*scenario, convention)
    assert len(result.rows) == 240
    assert all(
        type(value) is Fraction for row in result.rows for value in values(row)
    )


@pytest.mark.parametrize(
    "location", ("income", "cost", "opening", "flow_year", "rate_year", "rate")
)
@pytest.mark.parametrize("invalid", (0.5, True, "1"))
def test_refuse_inexact_types(location, invalid):
    flows, reserves, rates = invented(
        [(2, 1)], [(0, 0)], (3, 0), Fraction(1, 10)
    )
    if location == "income":
        flows[0] = replace(flows[0], noninterest_income=invalid)
    elif location == "cost":
        flows[0] = replace(flows[0], scheduled_cost=invalid)
    elif location == "opening":
        reserves["OASI"] = invalid
    elif location == "flow_year":
        flows[0] = replace(flows[0], year=invalid)
    elif location == "rate_year":
        rates[0] = replace(rates[0], year=invalid)
    else:
        rates[0] = replace(rates[0], rate=invalid)
    with pytest.raises(accounts.ExactValueError):
        run(flows, reserves, rates, "opening_balance")


@pytest.mark.parametrize("location", ("income", "cost", "opening"))
def test_reject_fraction_in_integer_inputs(location):
    flows, reserves, rates = invented([(2, 1)], [(0, 0)], (3, 0))
    if location == "opening":
        reserves["OASI"] = Fraction(3)
    else:
        field = (
            "noninterest_income" if location == "income" else "scheduled_cost"
        )
        flows[0] = replace(flows[0], **{field: Fraction(1)})
    with pytest.raises(accounts.ExactValueError):
        run(flows, reserves, rates, "opening_balance")


def test_reject_integer_rate():
    flows, reserves, rates = invented([(2, 1)], [(0, 0)])
    rates[0] = replace(rates[0], rate=0)
    with pytest.raises(accounts.ExactValueError):
        run(flows, reserves, rates, "opening_balance")


@pytest.mark.parametrize("location", ("income", "cost", "opening", "rate"))
def test_refuse_negative_values(location):
    flows, reserves, rates = invented([(2, 1)], [(0, 0)], (3, 0))
    error = accounts.NegativeFlowError
    if location == "income":
        flows[0] = replace(flows[0], noninterest_income=-1)
    elif location == "cost":
        flows[0] = replace(flows[0], scheduled_cost=-1)
    elif location == "opening":
        reserves["OASI"] = -1
        error = accounts.NegativeOpeningReservesError
    else:
        rates[0] = replace(rates[0], rate=Fraction(-1, 10))
        error = accounts.NegativeRateError
    with pytest.raises(error):
        run(flows, reserves, rates, "mid_year_flows")


@pytest.mark.parametrize("duplicate", ("flow", "rate"))
def test_refuse_duplicate_year(duplicate):
    flows, reserves, rates = invented([(2, 1)], [(0, 0)])
    (flows if duplicate == "flow" else rates).append(
        flows[0] if duplicate == "flow" else rates[0]
    )
    with pytest.raises(accounts.DuplicateYearError):
        run(flows, reserves, rates, "opening_balance")


def test_refuse_gap_and_different_fund_ranges():
    flows, reserves, rates = invented([(2, 1)] * 3, [(0, 0)] * 3)
    with pytest.raises(accounts.YearGapError):
        run(
            [flow for flow in flows if flow.year != 8101],
            reserves,
            rates,
            "opening_balance",
        )
    with pytest.raises(accounts.FundYearMismatchError):
        run(flows[:-1], reserves, rates, "opening_balance")
    with pytest.raises(accounts.FundYearMismatchError):
        run(
            [flow for flow in flows if flow.fund == "OASI"],
            reserves,
            rates,
            "opening_balance",
        )


@pytest.mark.parametrize("kind", ("missing", "extra"))
def test_refuse_rate_range_mismatch(kind):
    flows, reserves, rates = invented([(2, 1)], [(0, 0)])
    rates = (
        []
        if kind == "missing"
        else [*rates, accounts.AnnualRate(8101, Fraction(0))]
    )
    with pytest.raises(accounts.RateYearMismatchError):
        run(flows, reserves, rates, "opening_balance")


def test_refuse_empty_inputs():
    with pytest.raises(accounts.EmptyYearsError):
        run([], {"OASI": 0, "DI": 0}, [], "opening_balance")


@pytest.mark.parametrize(
    "reserves", ({"OASI": 0}, {"OASI": 0, "DI": 0, "other": 0})
)
def test_refuse_opening_fund_keys(reserves):
    flows, _, rates = invented([(0, 0)], [(0, 0)])
    with pytest.raises(accounts.OpeningFundsError):
        run(flows, reserves, rates, "opening_balance")


def test_refuse_unknown_fund():
    flows, reserves, rates = invented([(0, 0)], [(0, 0)])
    flows[0] = replace(flows[0], fund="other")
    with pytest.raises(accounts.InvalidFundError):
        run(flows, reserves, rates, "opening_balance")


def test_require_explicit_valid_convention():
    flows, reserves, rates = invented([(0, 0)], [(0, 0)])
    with pytest.raises(TypeError):
        accounts.account_funds(
            flows, opening_reserves=reserves, interest_rates=rates
        )
    for invalid in (None, "other", 0.5):
        with pytest.raises(accounts.InvalidInterestConventionError):
            run(flows, reserves, rates, invalid)


@pytest.mark.parametrize("kind", ("flow", "rate"))
def test_refuse_untyped_records(kind):
    flows, reserves, rates = invented([(0, 0)], [(0, 0)])
    if kind == "flow":
        flows[0] = ("OASI", 8100, 0, 0)
    else:
        rates[0] = (8100, Fraction(0))
    with pytest.raises(accounts.ExactValueError):
        run(flows, reserves, rates, "opening_balance")


def test_reporting_boundary_and_immutable_result():
    # INVENTED fractional interest: 1/3 cent; reporting retains cents.
    scenario = invented([(0, 0)], [(0, 0)], (1, 0), Fraction(1, 3))
    result = run(*scenario, "opening_balance")
    output = accounts.rows_to_floats(result.rows)
    assert len(output) == len(result.rows)
    assert accounts.MONEY_FIELDS == (*FIELDS, "benefit_tax")
    for row, report in zip(result.rows, output, strict=True):
        assert report["fund"] == row.fund
        assert report["year"] == row.year
        assert report["path"] == row.path
        for field in accounts.MONEY_FIELDS:
            assert type(report[field]) is float
            assert report[field] == float(getattr(row, field))
    assert result.rows[0].interest == Fraction(1, 3)
    with pytest.raises(FrozenInstanceError):
        result.rows[0].cost_paid = Fraction(1)
    with pytest.raises(FrozenInstanceError):
        result.rows = ()
    with pytest.raises(TypeError):
        result.depletion_years["OASI"] = 8100


@pytest.mark.parametrize("convention", CONVENTIONS)
def test_rate_above_one_remains_exact(convention):
    # INVENTED B=2,I=1,C=20,r=7/2. Opening capacity is 10. Mid-year
    # capacity is (9+11/4)/(11/4)=47/11, with interest 14/11. Both close 0.
    result = run(
        *invented([(1, 20)], [(0, 0)], (2, 0), Fraction(7, 2)), convention
    )
    row = indexed(result)["OASI", "payable", 8100]
    assert row.cost_paid == (
        10 if convention == "opening_balance" else Fraction(47, 11)
    )
    assert row.interest == (
        7 if convention == "opening_balance" else Fraction(14, 11)
    )
    assert row.closing_reserves == 0


@pytest.mark.parametrize("convention", CONVENTIONS)
def test_integer_cent_boundary(convention):
    # INVENTED exact integer endpoint: full payment exhausts reserves.
    result = run(*invented([(0, 10**15)], [(0, 0)], (10**15, 0)), convention)
    row = indexed(result)["OASI", "payable", 8100]
    assert row.cost_paid == 10**15
    assert row.closing_reserves == 0
    assert result.depletion_years["OASI"] is None


# The income tax on benefits that are paid. All people and flows INVENTED;
# amounts in cents.


def nearest(value):
    """Whole cents, halves away from zero."""
    sign = -1 if value < 0 else 1
    return sign * int(abs(value) + Fraction(1, 2))


def single_person_tax(paid):
    """12 percent on what 26 U.S.C. 86(a)(1) includes for a single person.

    That is the smaller of half of the benefits, and half of what 30000 of
    other income and half of the benefits top 25000 by.
    """
    half = Fraction(paid, 2)
    included = min(half, (3_000_000 + half - 2_500_000) / 2)
    return nearest(Fraction(12, 100) * included)


def on(function, asked=None):
    """The callback for a rule that knows only what is paid."""

    def tax(fund, year, cost_paid):
        assert type(cost_paid) is int
        if asked is not None:
            asked.append((fund, year, cost_paid))
        return function(cost_paid)

    return tax


def taxed(oasi, di=((0, 0, 0),), opening=(0, 0), rate=Fraction(0)):
    """Rows of other income, scheduled cost and tax on scheduled benefits."""
    flows = [
        accounts.AnnualFlow(fund, 8100 + index, *row)
        for fund, rows in (("OASI", oasi), ("DI", di))
        for index, row in enumerate(rows)
    ]
    return dict(
        flows=flows,
        opening_reserves=dict(zip(("OASI", "DI"), opening, strict=True)),
        interest_rates=[
            accounts.AnnualRate(8100 + index, rate)
            for index in range(len(oasi))
        ],
    )


#: 18000 of payroll tax, 24000 of benefits, 1020 of tax on them.
ONE_PERSON = [(1_800_000, 2_400_000, 102_000)]


def account(case, convention="opening_balance", paid_benefit_tax=None):
    return accounts.account_funds(
        **case,
        interest_convention=convention,
        paid_benefit_tax=paid_benefit_tax,
    )


@pytest.mark.parametrize("convention", CONVENTIONS)
def test_only_paid_benefits_bring_tax(convention):
    # P = 18000 + 300 + 0.03 P, so P = 18300 / 0.97 = 18865.98. Tax scaled
    # by paid over scheduled cost would give 18798.96, one round 18870.60.
    asked = []
    result = account(
        taxed(ONE_PERSON), convention, on(single_person_tax, asked)
    )
    rows = indexed(result)
    paid = rows["OASI", "payable", 8100]
    assert paid.cost_paid == 1_886_598
    assert paid.benefit_tax == 86_598
    assert paid.noninterest_income == 1_886_598
    assert paid.shortfall == 2_400_000 - 1_886_598
    assert paid.closing_reserves == 0
    scheduled = rows["OASI", "scheduled", 8100]
    assert scheduled.benefit_tax == 102_000
    assert scheduled.noninterest_income == 1_902_000
    assert scheduled.cost_paid == 2_400_000
    assert [cents for fund, _, cents in asked if fund == "OASI"] == [
        1_902_000,
        1_887_060,
        1_886_612,
        1_886_598,
    ]
    assert result.separate_payable[0].benefit_tax == 86_598


@pytest.mark.parametrize("convention", CONVENTIONS)
def test_the_example_tax_never_tops_half_of_the_benefits(convention):
    # On 6000 the smaller amount is half of the benefits: 12 percent of 3000,
    # not of (30000 + 3000 - 25000) / 2 = 4000.
    assert single_person_tax(600_000) == 36_000
    assert single_person_tax(0) == 0
    assert single_person_tax(2_400_000) == 102_000
    # P = 5640 + 0.06 P, so P = 5640 / 0.94 = 6000.
    case = taxed([(564_000, 2_400_000, 102_000)])
    rows = indexed(account(case, convention, on(single_person_tax)))
    for fund in ("OASI", "OASDI_combined"):
        row = rows[fund, "payable", 8100]
        assert (row.cost_paid, row.benefit_tax) == (600_000, 36_000)
        assert row.closing_reserves == 0


def test_a_year_that_is_paid_in_full_asks_no_function():
    def never(*_):
        raise AssertionError("asked without a shortfall")

    for function in (never, None):
        result = account(
            taxed(ONE_PERSON, opening=(1_000_000, 0)),
            paid_benefit_tax=function,
        )
        row = indexed(result)["OASI", "payable", 8100]
        assert row.cost_paid == 2_400_000
        assert row.benefit_tax == 102_000


def test_a_taxed_shortfall_without_a_function_is_refused_by_name():
    with pytest.raises(accounts.PaidTaxMissingError, match="OASI.*8100"):
        account(taxed(ONE_PERSON))
    untaxed = account(taxed([(1_800_000, 2_400_000, 0)]))
    assert indexed(untaxed)["OASI", "payable", 8100].cost_paid == 1_800_000


def test_opposite_taxes_of_two_funds_do_not_hide_a_missing_function():
    # The pool spends 50 of DI's 100 in year 1 and runs short in year 2,
    # when each fund alone pays in full and the taxes 5 and -5 cancel.
    case = taxed(
        [(0, 50, 0), (0, 0, 5)],
        [(0, 0, 0), (5, 100, -5)],
        opening=(0, 100),
    )
    with pytest.raises(accounts.PaidTaxMissingError, match="OASDI_combined"):
        account(case)


@pytest.mark.parametrize("taxed_fund", ("OASI", "DI"))
def test_a_tax_of_one_fund_alone_needs_the_function_in_the_pool(taxed_fund):
    # The untaxed fund is short in year 1, and the pool spends 50 of the
    # other's 100. In year 2 the taxed fund alone pays 100 with 5 of tax
    # left over; the pool holds 55 and runs short.
    untaxed, with_tax = [(0, 50, 0), (0, 0, 0)], [(0, 0, 0), (0, 100, 5)]
    if taxed_fund == "DI":
        case = taxed(untaxed, with_tax, opening=(0, 100))
    else:
        case = taxed(with_tax, untaxed, opening=(100, 0))
    with pytest.raises(
        accounts.PaidTaxMissingError, match="OASDI_combined.*8101"
    ):
        account(case)


@pytest.mark.parametrize("convention", CONVENTIONS)
def test_a_function_is_asked_when_the_scheduled_tax_is_zero(convention):
    # 5 percent of the payment, less 10 percent of what tops 100: the two
    # parts cancel on the scheduled 200, but 105 paid brings a tax of 5.
    def rule(paid):
        return paid // 20 - max(0, paid - 100) // 10

    assert rule(200) == 0
    asked = []
    case = taxed([(100, 200, 0)])
    rows = indexed(account(case, convention, on(rule, asked)))
    for fund in ("OASI", "OASDI_combined"):
        row = rows[fund, "payable", 8100]
        assert (row.cost_paid, row.benefit_tax) == (105, 5)
        assert row.closing_reserves == 0
        assert [cents for name, _, cents in asked if name == fund] == [
            100,
            105,
        ]
    # Without a function a scheduled tax of 0 counts as no tax. A caller
    # whose taxes can cancel has to give the function.
    row = indexed(account(case, convention))["OASI", "payable", 8100]
    assert (row.cost_paid, row.benefit_tax) == (100, 0)


def test_each_account_asks_for_the_tax_on_its_own_payment():
    # OASI is short and DI rich; the pooled account pays both in full.
    asked = []
    case = taxed(ONE_PERSON, [(10_000_000, 1_000_000, 5_000)])
    rows = indexed(
        account(case, paid_benefit_tax=on(single_person_tax, asked))
    )
    assert {fund for fund, _, _ in asked} == {"OASI"}
    assert rows["OASI", "payable", 8100].benefit_tax == 86_598
    assert rows["DI", "payable", 8100].benefit_tax == 5_000
    assert rows["DI", "payable", 8100].cost_paid == 1_000_000
    assert rows["OASDI_combined", "payable", 8100].benefit_tax == 107_000

    # With DI short as well, each fund and the pool ask by their own name.
    asked.clear()
    rules = {
        "OASI": lambda paid: paid // 100,
        "DI": lambda paid: paid // 10,
        "OASDI_combined": lambda paid: paid // 50,
    }

    def by_fund(fund, year, cost_paid):
        asked.append((fund, year))
        return rules[fund](cost_paid)

    case = taxed([(500, 1_000, 10)], [(300, 1_000, 100)])
    rows = indexed(account(case, paid_benefit_tax=by_fund))
    assert set(asked) == {(fund, 8100) for fund in FUNDS}
    for fund in FUNDS:
        row = rows[fund, "payable", 8100]
        assert row.benefit_tax == rules[fund](int(row.cost_paid))


@pytest.mark.parametrize("convention", CONVENTIONS)
def test_a_negative_tax_rises_as_the_payment_falls(convention):
    # P = 500 - 0.0175 P: 482.50, 491.56, 491.40.
    asked = []
    case = taxed([(0, 0, 0)], [(50_000, 100_000, -1_750)])
    rule = on(lambda paid: nearest(Fraction(-175, 10_000) * paid), asked)
    row = indexed(account(case, convention, rule))["DI", "payable", 8100]
    assert (row.cost_paid, row.benefit_tax) == (49_140, -860)
    assert [cents for fund, _, cents in asked if fund == "DI"] == [
        48_250,
        49_156,
        49_140,
    ]


def test_a_tax_that_swaps_takes_the_smaller_payment():
    case = taxed([(100, 200, 0)])
    rule = on(lambda paid: 1 if paid <= 100 else 0)
    row = indexed(account(case, paid_benefit_tax=rule))[
        "OASI", "payable", 8100
    ]
    assert (row.cost_paid, row.benefit_tax) == (100, 1)
    assert row.closing_reserves == 1
    # The same from the other side: the scheduled tax starts at 1.
    row = indexed(account(taxed([(100, 200, 1)]), paid_benefit_tax=rule))[
        "OASI", "payable", 8100
    ]
    assert (row.cost_paid, row.benefit_tax) == (100, 1)


@pytest.mark.parametrize("convention", CONVENTIONS)
def test_full_payment_has_to_bring_the_scheduled_tax(convention):
    # One cent of negative tax for each whole 100 paid: -100 on the full
    # 10000. A scheduled -101 contradicts that. The payments 10000 and 9999
    # swap, so the check has to come before the smaller one is taken.
    asked = []
    rule = on(lambda paid: -(paid // 100), asked)
    wrong = taxed([(10_099, 10_000, -101)])
    with pytest.raises(
        accounts.PaidTaxInvalidError, match="OASI in 8100 disagrees"
    ):
        account(wrong, convention, rule)
    assert [cents for _, _, cents in asked] == [9_998, 10_000]
    # A scheduled -100 agrees. The same swap then settles on 9999.
    right = taxed([(10_099, 10_000, -100)])
    row = indexed(account(right, convention, rule))["OASI", "payable", 8100]
    assert (row.cost_paid, row.benefit_tax) == (9_999, -99)
    assert row.closing_reserves == 1


@pytest.mark.parametrize("convention", CONVENTIONS)
@pytest.mark.parametrize("scheduled", (0, 1))
@pytest.mark.parametrize("off", (-1, 1))
@pytest.mark.parametrize("fund", ("OASI", "DI", "OASDI_combined"))
def test_every_account_compares_both_ways(fund, off, scheduled, convention):
    # Income and the scheduled tax pay 99 of 100. On 99 the function gives a
    # cent more, so the next round asks about 100. There the answer is a cent
    # below or above the scheduled tax. The other accounts get honest answers.
    def rule(name, year, paid):
        if name != fund:
            return scheduled
        return scheduled + (off if paid == 100 else 1)

    short, nothing = [(99 - scheduled, 100, scheduled)], [(0, 0, 0)]
    case = taxed(nothing, short) if fund == "DI" else taxed(short, nothing)
    with pytest.raises(
        accounts.PaidTaxInvalidError, match=f"{fund} in 8100 disagrees"
    ):
        account(case, convention, rule)


@pytest.mark.parametrize("rate", (Fraction(3, 200), Fraction(9_999, 500_000)))
def test_the_function_gets_whole_cents_rounded_down(rate):
    # 50 of reserves with interest and 100 of income pay 150.75, or 150.9999.
    # The nearest whole cent would be 151.
    asked = []
    case = taxed([(100, 200, 0)], opening=(50, 0), rate=rate)
    account(case, paid_benefit_tax=on(lambda _: 0, asked))
    assert asked[0] == ("OASI", 8100, 150)


def test_refusals_of_the_paid_tax():
    case = taxed(ONE_PERSON)
    for wrong in (1.0, True, None, Fraction(1), np.int64(1)):
        with pytest.raises(accounts.PaidTaxInvalidError, match="OASI"):
            account(case, paid_benefit_tax=on(lambda _, wrong=wrong: wrong))
    turning = iter([1, 2, 3] * 100)
    with pytest.raises(accounts.PaidTaxUnsettledError, match="8100"):
        account(case, paid_benefit_tax=on(lambda _: next(turning)))
    with pytest.raises(accounts.NegativeFlowError):
        account(case, paid_benefit_tax=on(lambda _: -1_800_001))
    # The function says that full payment brings more tax than scheduled.
    with pytest.raises(accounts.PaidTaxInvalidError, match="disagrees"):
        account(case, paid_benefit_tax=on(lambda _: 900_000))


@pytest.mark.parametrize("convention", CONVENTIONS)
def test_a_tax_has_100_rounds_to_settle(convention):
    # Each round lowers the payment by one cent, from 199 in round 1 to 100
    # in round 100. There the tax is 0 for the second time.
    asked = []
    slow = on(lambda paid: max(0, paid - 101), asked)
    row = indexed(account(taxed([(100, 200, 99)]), convention, slow))[
        "OASI", "payable", 8100
    ]
    assert (row.cost_paid, row.benefit_tax) == (100, 0)
    assert row.closing_reserves == 0
    first = [cents for fund, _, cents in asked if fund == "OASI"]
    assert first == list(range(199, 99, -1))
    # From 200 it takes one round more, and that's refused.
    asked.clear()
    with pytest.raises(
        accounts.PaidTaxUnsettledError, match="OASI in 8100.*100 rounds"
    ):
        account(taxed([(100, 201, 100)]), convention, slow)
    assert [cents for _, _, cents in asked] == list(range(200, 100, -1))


@pytest.mark.parametrize("convention", CONVENTIONS)
def test_a_tax_that_goes_round_three_payments_never_settles(convention):
    # 101 paid brings 2 of tax, 102 brings 3 and 103 brings 1 again.
    circle = {200: 1, 101: 2, 102: 3, 103: 1}
    with pytest.raises(accounts.PaidTaxUnsettledError, match="OASI in 8100"):
        account(taxed([(100, 200, 1)]), convention, on(circle.__getitem__))


def test_refusals_of_the_scheduled_tax():
    with pytest.raises(TypeError):
        accounts.AnnualFlow("OASI", 8100, 1, 1)
    for wrong in (0.0, True, Fraction(1), None):
        with pytest.raises(accounts.ExactValueError):
            account(taxed([(1, 1, wrong)]))
    with pytest.raises(accounts.NegativeFlowError):
        account(taxed([(5, 1, -6)]))
    row = indexed(account(taxed([(5, 0, -5)])))["OASI", "scheduled", 8100]
    assert row.noninterest_income == 0


@st.composite
def taxed_years(draw):
    """One to six years; a tax of a flat part and a share of each payment."""
    count = draw(st.integers(1, 6))
    # In 1/10000 of the payment, negative for tables with small sums.
    share = Fraction(draw(st.integers(-200, 1_500)), 10_000)
    amount = st.integers(1_000, 1_000_000)
    rows = {
        fund: [
            (income, cost, nearest(share * cost))
            for income, cost in draw(
                st.lists(
                    st.tuples(amount, amount), min_size=count, max_size=count
                )
            )
        ]
        for fund in ("OASI", "DI")
    }
    # Other income always covers a negative tax.
    rows = {
        fund: [
            (max(income, -tax * 2), cost, tax) for income, cost, tax in each
        ]
        for fund, each in rows.items()
    }
    case = taxed(
        rows["OASI"],
        rows["DI"],
        opening=draw(st.tuples(st.integers(0, 10**6), st.integers(0, 10**6))),
        rate=Fraction(draw(st.integers(0, 600)), 10_000),
    )
    return case, share


def two_rounded_taxes(oasi_income):
    """15 percent of 1203 rounds to 180 in each fund, and of the pool's 2406
    to 361. So the pool's tax has to be the sum of two rounded ones."""
    return (
        taxed([(oasi_income, 1_203, 180)], [(1_023, 1_203, 180)]),
        Fraction(15, 100),
    )


@pytest.mark.parametrize("convention", CONVENTIONS)
@PROPERTY_SETTINGS
@example(drawn=two_rounded_taxes(1_022))
@example(drawn=two_rounded_taxes(1_021))
@given(drawn=taxed_years())
def test_paid_tax_invariants_and_independent_solution(convention, drawn):
    case, share = drawn
    rate = case["interest_rates"][0].rate
    costs = {
        (flow.fund, flow.year): flow.scheduled_cost for flow in case["flows"]
    }

    def tax(fund, year, paid):
        """Round each fund's tax by itself, in the pool too. The pool pays
        both funds the same share of their cost, to the cent."""
        assert type(paid) is int
        if fund in FUNDS[:2]:
            return nearest(share * paid)
        oasi, di = (costs[name, year] for name in FUNDS[:2])
        first = paid * oasi // (oasi + di)
        return nearest(share * first) + nearest(share * (paid - first))

    result = account(case, convention, tax)
    rows = indexed(result)
    other = {
        (flow.fund, flow.year): flow.noninterest_income
        for flow in case["flows"]
    }
    for row in (*result.rows, *result.separate_payable):
        assert row.closing_reserves == (
            row.opening_reserves
            + row.noninterest_income
            + row.interest
            - row.cost_paid
        )
    for (fund, path, year), row in rows.items():
        if path == "scheduled":
            # The function and the flows agree about full payment.
            assert tax(fund, year, int(row.cost_paid)) == row.benefit_tax
            continue
        scheduled = rows[fund, "scheduled", year].benefit_tax
        assert row.closing_reserves >= 0
        assert row.cost_paid <= row.scheduled_cost
        assert row.benefit_tax <= max(scheduled, 0)
        names = FUNDS[:2] if fund == FUNDS[2] else (fund,)
        income = sum(other[name, year] for name in names)
        assert row.noninterest_income == income + row.benefit_tax
        if not row.shortfall:
            assert row.benefit_tax == scheduled
            continue

        def closing(
            paid, opening=row.opening_reserves, income=income
        ):  # the accounting identity alone, with the tax unrounded
            flow = income + share * paid - paid
            base = opening + (
                flow / 2 if convention == "mid_year_flows" else 0
            )
            return opening + flow + rate * base

        if convention == "opening_balance":
            best = (row.opening_reserves * (1 + rate) + income) / (1 - share)
        else:
            low, high = Fraction(0), row.scheduled_cost
            for _ in range(40):
                middle = (low + high) / 2
                if closing(middle) >= 0:
                    low = middle
                else:
                    high = middle
            best = low
        # Each tax rounded to the cent moves the payment by less than one.
        assert abs(row.cost_paid - best) < len(names)


@pytest.mark.parametrize("convention", CONVENTIONS)
@PROPERTY_SETTINGS
@given(scenarios(), st.integers(0, 10_000))
def test_tax_on_full_benefits_is_income_like_any_other(
    convention, scenario, part
):
    # A tax that doesn't depend on the payment gives the numbers of the same
    # total income without any tax.
    flows, reserves, rates = scenario
    split = [
        replace(
            flow,
            noninterest_income=flow.noninterest_income
            - min(part, flow.noninterest_income),
            benefit_tax=min(part, flow.noninterest_income),
        )
        for flow in flows
    ]
    by_key = {(f.fund, f.year): f.benefit_tax for f in split}

    def flat(fund, year, _):
        if fund == FUNDS[2]:
            return by_key["OASI", year] + by_key["DI", year]
        return by_key[fund, year]

    result = account(
        dict(flows=split, opening_reserves=reserves, interest_rates=rates),
        convention,
        flat,
    )
    plain = run(*scenario, convention)
    assert [values(row) for row in result.rows] == [
        values(row) for row in plain.rows
    ]
    assert result.depletion_years == plain.depletion_years
    assert all(row.benefit_tax == 0 for row in plain.rows)


@pytest.mark.parametrize("convention", CONVENTIONS)
def test_pooling_can_pay_less_when_the_tax_follows_the_payment(convention):
    # DI alone pays its 100 out of 90 and 10 of tax. The pool cuts both
    # funds by the same share, so half of what it pays is untaxed and its
    # tax is 5 percent: 90 + 4 = 94.
    case = taxed([(0, 100, 0)], [(90, 100, 10)])
    share = {"OASI": 0, "DI": 10, "OASDI_combined": 5}

    def rule(fund, year, paid):
        return paid * share[fund] // 100

    result = account(case, convention, rule)
    pool = indexed(result)["OASDI_combined", "payable", 8100]
    assert result.separate_payable[0].cost_paid == 100
    assert (pool.cost_paid, pool.benefit_tax) == (94, 4)


@pytest.mark.parametrize("convention", CONVENTIONS)
def test_more_income_can_leave_less_when_the_tax_swaps(convention):
    # A tax of 1 on payments up to 100 and 0 above. Income of 100 keeps the
    # cent of the swap, income of 101 pays out everything.
    rule = on(lambda paid: 1 if paid <= 100 else 0)
    for income, closing in ((100, 1), (101, 0)):
        rows = indexed(account(taxed([(income, 200, 0)]), convention, rule))
        assert rows["OASI", "payable", 8100].closing_reserves == closing
