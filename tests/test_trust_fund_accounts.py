"""Check accounts against hand arithmetic and INVENTED bounded flows."""

from dataclasses import FrozenInstanceError, replace
from decimal import Decimal
from fractions import Fraction

import numpy as np
import pytest
from hypothesis import Phase, given, settings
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
        accounts.AnnualFlow(fund, 8100 + index, income, cost)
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
            accounts.AnnualFlow("OASI", 0, 0, 3),
            accounts.AnnualFlow("DI", 0, 0, 5),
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
    assert accounts.MONEY_FIELDS == FIELDS
    for row, report in zip(result.rows, output, strict=True):
        assert report["fund"] == row.fund
        assert report["year"] == row.year
        assert report["path"] == row.path
        for field in FIELDS:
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
