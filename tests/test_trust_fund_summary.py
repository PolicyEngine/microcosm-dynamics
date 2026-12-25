"""Check summary arithmetic on INVENTED inputs only."""

from collections.abc import Mapping
from dataclasses import FrozenInstanceError, fields, replace
from decimal import Decimal
from fractions import Fraction as F
from math import prod
from unittest.mock import patch

import numpy as np
import pytest
from hypothesis import Phase, given, settings
from hypothesis import strategies as st

from populace_dynamics import trust_fund_accounts as accounts
from populace_dynamics import trust_fund_summary as summary

CONVENTIONS = ("opening_balance", "mid_year_flows")
BOTH = pytest.mark.parametrize("convention", CONVENTIONS)
FUNDS = ("OASI", "DI", "OASDI_combined")
ANNUAL = ("income_rate", "cost_rate", "annual_balance")
RATIOS = ("scheduled_ratio", "payable_ratio")
MONEY = (
    "pv_income",
    "pv_cost",
    "pv_denominator",
    "opening_reserves",
    "target",
    "pv_target",
)
UNADJUSTED = (
    "summarized_income_rate",
    "summarized_cost_rate",
    "unadjusted_difference",
)
ADJUSTED = (
    "adjusted_income_rate",
    "adjusted_cost_rate",
    "adjusted_difference",
)
PERIOD = UNADJUSTED + ADJUSTED
PROPERTIES = settings(
    max_examples=60,
    deadline=None,
    phases=(
        Phase.explicit,
        Phase.reuse,
        Phase.generate,
        Phase.target,
        Phase.shrink,
    ),
)


def invented(
    rows, opening=(0, 0), targets=(0, 0), first=0, last=None, kind="gdp"
):
    """Build INVENTED years from two income/cost pairs, denominator and rate."""
    return dict(
        flows=tuple(
            accounts.AnnualFlow(fund, year, row[index], row[index + 1], 0)
            for year, row in enumerate(rows, first)
            for fund, index in (("OASI", 0), ("DI", 2))
        ),
        opening_reserves=dict(zip(FUNDS[:2], opening, strict=True)),
        interest_rates=tuple(
            accounts.AnnualRate(year, row[5])
            for year, row in enumerate(rows, first)
        ),
        denominators=tuple(
            summary.AnnualDenominator(year, row[4])
            for year, row in enumerate(rows, first)
        ),
        denominator_kind=kind,
        last_year=first + len(rows) - 1 if last is None else last,
        targets=dict(zip(FUNDS[:2], targets, strict=True)),
    )


def run(case, convention, **changes):
    return summary.summarize_funds(
        **(case | changes), interest_convention=convention
    )


def ledger(case, convention):
    return accounts.account_funds(
        case["flows"],
        opening_reserves=case["opening_reserves"],
        interest_rates=case["interest_rates"],
        interest_convention=convention,
    )


def values(row, names):
    return tuple(getattr(row, name) for name in names)


@BOTH
def test_two_year_period(convention):
    # INVENTED growth 2 then 4. Opening factors 1/2 and 1/4 give PV
    # (income, cost, denominator) = (5, 4, 10). Mid-year multiplies
    # each by 3/2. Both add 3 to income and 8/4 = 2 to cost.
    case = invented(
        [(8, 4, 0, 0, 16, F(1)), (4, 8, 0, 0, 8, F(1))],
        opening=(3, 0),
        targets=(8, 0),
        first=-2,
    )
    row = run(case, convention).period[0]
    assert (row.first_year, row.last_year) == (-2, -1)
    assert all(type(x) is F for x in values(row, MONEY + PERIOD))
    assert values(row, UNADJUSTED) == (F(1, 2), F(2, 5), F(1, 10))
    if convention == "opening_balance":
        assert values(row, MONEY) == (5, 4, 10, 3, 8, 2)
        assert values(row, ADJUSTED) == (F(4, 5), F(3, 5), F(1, 5))
    else:
        assert values(row, MONEY) == (F(15, 2), 6, 15, 3, 8, 2)
        assert values(row, ADJUSTED) == (F(7, 10), F(8, 15), F(1, 6))


@BOTH
def test_year_zero_ends_period_early(convention):
    # INVENTED only year 0 counts. At zero interest, (6-2)/8 = 1/2
    # and 1 + 6 - 2 = 5 meets the target. Year 1 still depletes OASI.
    case = invented(
        [(6, 2, 0, 0, 8, F(0)), (0, 41, 3, 0, 19, F(3))],
        opening=(1, 0),
        targets=(5, 0),
        last=0,
    )
    result = run(case, convention)
    row = result.period[0]
    assert (row.first_year, row.last_year) == (0, 0)
    assert values(row, MONEY) == (6, 2, 8, 1, 5, 5)
    assert values(row, PERIOD) == (
        F(3, 4),
        F(1, 4),
        F(1, 2),
        F(7, 8),
        F(7, 8),
        0,
    )
    assert result.annual[3].cost_rate == F(41, 19)
    assert result.depletion_years["OASI"] == 1


@BOTH
def test_shortfall_and_pooling(convention):
    # INVENTED zero interest. First ratios 2/8 and 16/4 do not add to
    # 18/12. OASI closes at -6 scheduled and 0 payable. DI keeps 12.
    # Next cost is 3 each, so pooled 6/6 differs from separate 12/6.
    # In the third year all costs vanish, so neither path has a ratio.
    case = invented(
        [(0, 8, 0, 4, 13, F(0)), (0, 3, 0, 3, 5, F(0)), (1, 0, 0, 0, 7, F(0))],
        opening=(2, 16),
    )
    result = run(case, convention)
    oasi, di, pool, later, _, next_pool = result.annual[:6]
    assert result.depletion_years == {
        "OASI": 0,
        "DI": None,
        "OASDI_combined": None,
    }
    assert values(oasi, ANNUAL) == (0, F(8, 13), F(-8, 13))
    assert result.period[0].pv_cost == 11
    for name in RATIOS:
        assert getattr(pool, name) == F(3, 2)
        assert getattr(pool, name) != getattr(oasi, name) + getattr(di, name)
    assert oasi.payable_ratio == F(1, 4)
    assert values(later, RATIOS) == (-2, 0)
    assert next_pool.payable_ratio == 1
    assert result.separate_payable[1].payable_ratio == 2
    for row in result.annual[-3:]:
        assert values(row, RATIOS) == (None, None)
    assert result.separate_payable[-1].payable_ratio is None


@BOTH
@pytest.mark.parametrize("gap", (-1, 0, 1))
def test_target_sign(convention, gap):
    # INVENTED income cancels cost. Growth 2 doubles opening 4 and 6
    # to 8 and 12. Each margin is gap, the pooled margin twice gap.
    case = invented([(2, 2, 3, 3, 12, F(1))], (4, 6), (8 - gap, 12 - gap))
    for row, margin in zip(
        run(case, convention).period, (gap, gap, 2 * gap), strict=True
    ):
        assert row.adjusted_difference == F(
            margin, 18 if convention == "mid_year_flows" else 12
        )


def test_convention_witnesses():
    # INVENTED equal rates scale all flow PVs alike, leaving opening
    # reserves and discounted targets unchanged. Unequal rates reweight
    # different annual shares for both income and cost.
    case = invented(
        [(3, 8, 4, 7, 9, F(1)), (8, 3, 7, 4, 9, F(1))],
        opening=(2, 3),
        targets=(5, 6),
    )
    for varying in (False, True):
        rates = (
            case["interest_rates"][0],
            accounts.AnnualRate(1, F(2 if varying else 1)),
        )
        left, right = (
            run(case, mode, interest_rates=rates) for mode in CONVENTIONS
        )
        for a, b in zip(left.period, right.period, strict=True):
            if varying:
                assert a.summarized_income_rate != b.summarized_income_rate
                assert a.summarized_cost_rate != b.summarized_cost_rate
                assert a.unadjusted_difference != b.unadjusted_difference
            else:
                assert values(a, UNADJUSTED) == values(b, UNADJUSTED)
                assert a.adjusted_income_rate != b.adjusted_income_rate
                assert a.adjusted_cost_rate != b.adjusted_cost_rate


@BOTH
@pytest.mark.parametrize("integer,years", ((np.int64, 40), (np.int8, 1)))
def test_fixed_width_interest_rates(convention, integer, years):
    # INVENTED growth (5/3)**40 exceeds signed 64 bits in both parts.
    # At factors 3/5 and 4/5, 43 times either numerator exceeds 127.
    case = invented(
        [(43, 2, 1, 3, 7, F(2, 3))] * years, opening=(3, 1), targets=(7, 2)
    )
    rate = F(integer(2), integer(3))
    rates = tuple(accounts.AnnualRate(year, rate) for year in range(years))
    result = run(case, convention, interest_rates=rates)
    assert result.period == run(case, convention).period
    for row in result.annual + result.separate_payable + result.period:
        for field in fields(row):
            value = getattr(row, field.name)
            if isinstance(value, F):
                assert type(value.numerator) is int
                assert type(value.denominator) is int


def test_interest_convention_snapshot():
    class NeverEqual(str):
        def __eq__(self, other):
            return False

    # INVENTED year 0 has growth 2, so both one-cent flows discount to 1/2.
    case = invented([(1, 0, 0, 0, 1, F(1))])
    result = run(case, NeverEqual("opening_balance"))
    oasi = result.period[0]
    assert oasi.pv_income == oasi.pv_denominator == F(1, 2)
    assert result == run(case, "opening_balance")
    for row in result.annual + result.separate_payable + result.period:
        assert type(row.interest_convention) is str


def sample_case():
    """Return a fresh INVENTED case with a zero cost and fractional PVs."""
    return invented(
        [(5, 0, 2, 11, 7, F(2, 3)), (3, 9, 1, 2, 6, F(4, 7))],
        opening=(3, 1),
        targets=(7, 2),
    )


@BOTH
def test_generators_and_single_call(convention):
    case = sample_case()
    expected = run(case, convention)
    keys = ("flows", "interest_rates", "denominators")
    generators = {key: (item for item in case[key]) for key in keys}
    with patch.object(
        accounts, "account_funds", wraps=accounts.account_funds
    ) as spy:
        assert run(case, convention, **generators) == expected
    spy.assert_called_once()
    args, kwargs = spy.call_args
    assert type(args[0]) is tuple and args[0] == case["flows"]
    assert type(kwargs["interest_rates"]) is tuple
    assert kwargs["interest_rates"] == case["interest_rates"]
    assert kwargs["opening_reserves"] is not case["opening_reserves"]
    assert kwargs["opening_reserves"] == case["opening_reserves"]
    assert kwargs["interest_convention"] == convention


@BOTH
@pytest.mark.parametrize(
    "mapping,opening,target,difference",
    (("opening_reserves", 2, 0, 2), ("targets", 0, 2, -2)),
)
def test_mapping_lookups(convention, mapping, opening, target, difference):
    class Scaled(dict):
        def __getitem__(self, key):
            return 2 * super().__getitem__(key)

        items = Mapping.items
        values = Mapping.values
        get = Mapping.get

    # INVENTED year 0 has no flows or interest. The OASI lookup doubles 1 to 2.
    case = invented([(0, 0, 0, 0, 1, F(0))])
    case[mapping] = Scaled(OASI=1, DI=0)
    oasi, di, pool = run(case, convention).period
    for row in (oasi, pool):
        assert row.adjusted_difference == F(difference)
        assert row.opening_reserves == F(opening)
        assert row.target == row.pv_target == F(target)
    assert di.opening_reserves == di.target == di.adjusted_difference == F(0)


@BOTH
@pytest.mark.parametrize("stream", ("flows", "interest_rates", "denominators"))
@pytest.mark.parametrize("mapping", ("opening_reserves", "targets"))
@pytest.mark.parametrize("fund", FUNDS[:2])
@pytest.mark.parametrize("replacement", (-8, F(7), 99))
def test_snapshot_before_iteration(
    convention, stream, mapping, fund, replacement
):
    case = sample_case()
    case["targets"]["OASI"] = 6  # Keep every replacement distinct, even F(7).
    expected = run(case, convention)

    def changing():
        yield case[stream][0]
        case[mapping][fund] = replacement
        yield from case[stream][1:]

    assert run(case, convention, **{stream: changing()}) == expected
    assert case[mapping][fund] == replacement


@BOTH
def test_kind_labels_only(convention):
    case = sample_case()
    a = run(case, convention)
    b = run(case, convention, denominator_kind="taxable_payroll")
    assert a.depletion_years == b.depletion_years
    for rows, other in (
        (a.annual, b.annual),
        (a.period, b.period),
        (a.separate_payable, b.separate_payable),
    ):
        assert (
            tuple(replace(r, denominator_kind="taxable_payroll") for r in rows)
            == other
        )


@BOTH
def test_reporting_and_immutability(convention):
    result = run(sample_case(), convention)
    rows = result.annual + result.separate_payable + result.period
    for row, report in zip(
        rows, summary.rows_to_floats(iter(rows)), strict=True
    ):
        assert len(report) == len(fields(row))
        for field in fields(row):
            name = field.name
            value = getattr(row, name)
            if name in ANNUAL + RATIOS + PERIOD:
                converted = report[name + "_percent"]
                if value is None:
                    assert converted is None
                else:
                    assert type(converted) is float and converted == float(
                        value * 100
                    )
            elif name in MONEY:
                assert type(report[name + "_cents"]) is float
                assert report[name + "_cents"] == float(value)
            else:
                assert (
                    type(report[name]) is type(value) and report[name] == value
                )
        with pytest.raises(FrozenInstanceError):
            row.fund = "other"
    with pytest.raises(FrozenInstanceError):
        result.period = ()
    with pytest.raises(TypeError):
        result.depletion_years["DI"] = -9


@BOTH
@pytest.mark.parametrize(
    "name", ("denominators", "denominator_kind", "last_year", "targets")
)
def test_required_inputs(convention, name):
    case = sample_case()
    del case[name]
    with pytest.raises(TypeError):
        run(case, convention)


@BOTH
@pytest.mark.parametrize("value", (1.0, True, F(1), Decimal(1), "1"))
@pytest.mark.parametrize("field", ("year", "amount", "last_year", "target"))
def test_exact_integer_inputs(convention, value, field):
    case = sample_case()
    if field in ("year", "amount"):
        a, b = case["denominators"]
        case["denominators"] = (a, replace(b, **{field: value}))
    elif field == "last_year":
        case["last_year"] = value
    else:
        case["targets"]["DI"] = value
    with pytest.raises(summary.SummaryTypeError):
        run(case, convention)


@BOTH
@pytest.mark.parametrize(
    "change,error",
    (
        (
            dict(denominators=[summary.AnnualDenominator(0, 1)]),
            summary.MissingDenominatorError,
        ),
        (
            dict(
                denominators=[
                    summary.AnnualDenominator(i, 1) for i in (0, 1, 2)
                ]
            ),
            summary.ExtraDenominatorError,
        ),
        (
            dict(
                denominators=[
                    summary.AnnualDenominator(i, 1) for i in (0, 1, 0)
                ]
            ),
            summary.DuplicateDenominatorError,
        ),
        (
            dict(
                denominators=[
                    summary.AnnualDenominator(0, 1),
                    summary.AnnualDenominator(1, 1),
                    summary.AnnualDenominator(0, 2),
                ]
            ),
            summary.DuplicateDenominatorError,
        ),
        (
            dict(denominators=[summary.AnnualDenominator(0, 0)]),
            summary.NonpositiveDenominatorError,
        ),
        (
            dict(denominators=[summary.AnnualDenominator(0, -2)]),
            summary.NonpositiveDenominatorError,
        ),
        (dict(last_year=-1), summary.PeriodEndError),
        (dict(last_year=2), summary.PeriodEndError),
        (dict(targets={"OASI": 1}), summary.TargetFundsError),
        (
            dict(targets={"OASI": 1, "DI": 1, "other": 1}),
            summary.TargetFundsError,
        ),
        (
            dict(targets={"OASI": 0, "OASDI_combined": 2}),
            summary.TargetFundsError,
        ),
        (dict(targets={"OASI": -1, "DI": 3}), summary.NegativeTargetError),
        (dict(targets={"OASI": 2, "DI": -1}), summary.NegativeTargetError),
        (dict(denominator_kind="other"), summary.InvalidDenominatorKindError),
        (dict(denominator_kind=None), summary.SummaryTypeError),
        (dict(denominators=[(0, 1)]), summary.SummaryTypeError),
        (dict(denominators=None), summary.SummaryTypeError),
        (dict(targets=[("OASI", 1), ("DI", 2)]), summary.SummaryTypeError),
        (dict(targets={True: 3, "DI": 1}), summary.SummaryTypeError),
    ),
)
def test_summary_errors(convention, change, error):
    with pytest.raises(summary.SummaryInputError) as caught:
        run(sample_case(), convention, **change)
    assert type(caught.value) is error


@BOTH
def test_account_errors_pass_through(convention):
    case = sample_case()
    a, b, c, d = case["flows"]
    r, s = case["interest_rates"]
    for change, error in (
        (
            dict(flows=[replace(a, noninterest_income=True)]),
            accounts.ExactValueError,
        ),
        (
            dict(opening_reserves={"OASI": F(0), "DI": 3}),
            accounts.ExactValueError,
        ),
        (dict(interest_rates=[replace(r, rate=1)]), accounts.ExactValueError),
        (
            dict(flows=[replace(a, scheduled_cost=-1)]),
            accounts.NegativeFlowError,
        ),
        (
            dict(opening_reserves={"OASI": -1, "DI": 0}),
            accounts.NegativeOpeningReservesError,
        ),
        (
            dict(interest_rates=[replace(r, rate=F(-1))]),
            accounts.NegativeRateError,
        ),
        (dict(flows=[a, a]), accounts.DuplicateYearError),
        (dict(interest_rates=[r, s, s]), accounts.DuplicateYearError),
        (
            dict(flows=[a, b, replace(c, year=2), replace(d, year=2)]),
            accounts.YearGapError,
        ),
        (dict(flows=[a]), accounts.FundYearMismatchError),
        (dict(interest_rates=[r]), accounts.RateYearMismatchError),
        (dict(flows=[replace(a, fund="other")]), accounts.InvalidFundError),
        (dict(opening_reserves={"OASI": 3}), accounts.OpeningFundsError),
        (dict(flows=[]), accounts.EmptyYearsError),
        (
            dict(interest_convention="other"),
            accounts.InvalidInterestConventionError,
        ),
    ):
        inputs = case | dict(interest_convention=convention) | change
        with pytest.raises(error) as caught:
            summary.summarize_funds(**inputs)
        assert type(caught.value) is error


@st.composite
def scenarios(draw, *, tail=False, minimum=1):
    """Generate INVENTED contiguous ranges with an inclusive period end."""
    count = draw(st.integers(max(minimum, 2 if tail else 1), 6))
    first = draw(st.integers(-5, 5))
    last = draw(st.integers(first, first + count - 1 - int(tail)))
    amount = st.integers(0, 333)
    rate = st.builds(F, st.integers(0, 11), st.integers(1, 13))
    annual = st.tuples(
        amount, amount, amount, amount, st.integers(1, 777), rate
    )
    return invented(
        draw(st.lists(annual, min_size=count, max_size=count)),
        draw(st.tuples(amount, amount)),
        draw(st.tuples(amount, amount)),
        first,
        last,
        draw(st.sampled_from(("taxable_payroll", "gdp"))),
    )


def forward_period(case, convention, fund):
    """Carry INVENTED raw inputs to period end before converting to PV."""
    members = FUNDS[:2] if fund == "OASDI_combined" else (fund,)
    opening = sum(case["opening_reserves"][name] for name in members)
    target = sum(case["targets"][name] for name in members)
    first = min(item.year for item in case["flows"])
    last = case["last_year"]
    income = cost = denominator = F(0)
    unit = F(1)
    for year in range(first, last + 1):
        rate = next(
            item.rate for item in case["interest_rates"] if item.year == year
        )
        flows = [
            item
            for item in case["flows"]
            if item.year == year and item.fund in members
        ]
        amount = next(
            item.amount for item in case["denominators"] if item.year == year
        )

        def credit(balance, flow, r=rate):
            base = balance
            if convention == "mid_year_flows":
                base += F(flow, 2)
            return balance + flow + r * base

        unit = credit(unit, 0)
        income = credit(income, sum(item.noninterest_income for item in flows))
        cost = credit(cost, sum(item.scheduled_cost for item in flows))
        denominator = credit(denominator, amount)
    initial = opening * unit
    return summary.PeriodMeasures(
        fund,
        first,
        last,
        case["denominator_kind"],
        convention,
        income / unit,
        cost / unit,
        denominator / unit,
        F(opening),
        F(target),
        target / unit,
        income / denominator,
        cost / denominator,
        (initial + income) / denominator,
        (cost + target) / denominator,
        (income - cost) / denominator,
        (initial + income - cost - target) / denominator,
    )


@BOTH
@PROPERTIES
@given(scenarios())
def test_period_reconciliation_and_forward_calculation(convention, case):
    result = run(case, convention)
    last = case["last_year"]
    growth = prod(
        1 + item.rate for item in case["interest_rates"] if item.year <= last
    )
    closing = {
        row.fund: row.closing_reserves
        for row in ledger(case, convention).rows
        if row.path == "scheduled" and row.year == last
    }
    assert tuple(row.fund for row in result.period) == FUNDS
    for row in result.period:
        assert row == forward_period(case, convention, row.fund)
        assert all(type(x) is F for x in values(row, MONEY + PERIOD))
        assert (
            row.opening_reserves + row.pv_income - row.pv_cost
        ) * growth == closing[row.fund]
        margin = closing[row.fund] - row.target
        assert row.adjusted_difference * row.pv_denominator * growth == margin
        assert (
            row.unadjusted_difference
            == row.summarized_income_rate - row.summarized_cost_rate
        )
        assert (
            row.adjusted_difference
            == row.adjusted_income_rate - row.adjusted_cost_rate
        )
        assert (
            row.adjusted_difference - row.unadjusted_difference
            == (row.opening_reserves - row.pv_target) / row.pv_denominator
        )
        annual = [
            a for a in result.annual if a.fund == row.fund and a.year <= last
        ]
        for name in ("income_rate", "cost_rate"):
            shares = [getattr(a, name) for a in annual]
            assert (
                min(shares)
                <= getattr(row, "summarized_" + name)
                <= max(shares)
            )


@BOTH
@PROPERTIES
@given(scenarios())
def test_annual_measures_and_paths(convention, case):
    result = run(case, convention)
    book = ledger(case, convention)
    assert result.depletion_years == book.depletion_years
    denominators = {item.year: item.amount for item in case["denominators"]}
    rows = {(a.fund, a.path, a.year): a for a in book.rows}
    assert [(a.year, a.fund) for a in result.annual] == [
        (year, fund) for year in sorted(denominators) for fund in FUNDS
    ]
    pooled = {}
    for a in result.annual:
        assert (a.denominator_kind, a.interest_convention) == (
            case["denominator_kind"],
            convention,
        )
        s = rows[a.fund, "scheduled", a.year]
        p = rows[a.fund, "payable", a.year]
        if a.fund == "OASDI_combined":
            pooled[a.year] = a
        income = s.noninterest_income / denominators[a.year]
        cost = s.scheduled_cost / denominators[a.year]
        assert values(a, ANNUAL) == (income, cost, income - cost)
        assert all(type(x) is F for x in values(a, ANNUAL))
        prior = rows.get((a.fund, "payable", a.year - 1))
        if prior is not None and prior.shortfall > 0:
            assert a.payable_ratio == (F(0) if cost > 0 else None)
        if cost == 0:
            assert values(a, RATIOS) == (None, None)
            continue
        assert all(type(x) is F for x in values(a, RATIOS))
        assert a.scheduled_ratio == s.opening_reserves / s.scheduled_cost
        assert a.payable_ratio == p.opening_reserves / s.scheduled_cost
        assert a.payable_ratio >= a.scheduled_ratio
        first = book.depletion_years[a.fund]
        if first is None or a.year <= first:
            assert a.payable_ratio == a.scheduled_ratio

    for a, year in zip(
        result.separate_payable, sorted(denominators), strict=True
    ):
        assert (a.fund, a.year, a.denominator_kind, a.interest_convention) == (
            "OASDI_separate",
            year,
            case["denominator_kind"],
            convention,
        )
        apart = [rows[fund, "payable", year] for fund in FUNDS[:2]]
        total = sum(item.scheduled_cost for item in apart)
        if total == 0:
            assert a.payable_ratio is None
        else:
            assert type(a.payable_ratio) is F
            assert (
                a.payable_ratio
                == sum(item.opening_reserves for item in apart) / total
            )
            assert a.payable_ratio >= pooled[year].scheduled_ratio


@BOTH
@PROPERTIES
@given(scenarios())
def test_additivity(convention, case):
    result = run(case, convention)
    oasi, di, pool = result.period
    assert oasi.pv_denominator == di.pv_denominator == pool.pv_denominator
    for name in MONEY + PERIOD:
        if name != "pv_denominator":
            assert getattr(pool, name) == getattr(oasi, name) + getattr(
                di, name
            )
    for start in range(0, len(result.annual), 3):
        oasi, di, pool = result.annual[start : start + 3]
        for name in ANNUAL:
            assert getattr(pool, name) == getattr(oasi, name) + getattr(
                di, name
            )


@BOTH
@PROPERTIES
@given(scenarios(), st.integers(0, 17), st.integers(0, 17))
def test_constant_shares(convention, case, left, right):
    # INVENTED denominators in multiples of 13 allow fractional shares.
    amounts = {d.year: d.amount for d in case["denominators"]}
    shares = {"OASI": left, "DI": right}
    flows = [
        replace(f, noninterest_income=shares[f.fund] * amounts[f.year])
        for f in case["flows"]
    ]
    denominators = [
        replace(d, amount=13 * d.amount) for d in case["denominators"]
    ]
    result = run(case, convention, flows=flows, denominators=denominators)
    assert [p.summarized_income_rate for p in result.period] == [
        F(left, 13),
        F(right, 13),
        F(left + right, 13),
    ]


def raise_flow(case, year, fund, field, step):
    return tuple(
        (
            replace(f, **{field: getattr(f, field) + step})
            if (f.year, f.fund) == (year, fund)
            else f
        )
        for f in case["flows"]
    )


def raise_denominator(case, year, step):
    return tuple(
        replace(d, amount=d.amount + step) if d.year == year else d
        for d in case["denominators"]
    )


@BOTH
@PROPERTIES
@given(scenarios(), st.data(), st.sampled_from(FUNDS[:2]), st.integers(1, 77))
def test_monotonicity(convention, case, choices, fund, step):
    year = choices.draw(
        st.integers(case["denominators"][0].year, case["last_year"])
    )
    original = run(case, convention)
    changes = (
        dict(flows=raise_flow(case, year, fund, "noninterest_income", step)),
        dict(flows=raise_flow(case, year, fund, "scheduled_cost", step)),
        dict(
            opening_reserves=case["opening_reserves"]
            | {fund: case["opening_reserves"][fund] + step}
        ),
        dict(targets=case["targets"] | {fund: case["targets"][fund] + step}),
        dict(denominators=raise_denominator(case, year, step)),
    )
    trials = [run(case, convention, **change) for change in changes]
    _, _, higher_opening, higher_target, _ = trials
    assert higher_target.annual == original.annual
    assert higher_target.separate_payable == original.separate_payable
    assert higher_target.depletion_years == original.depletion_years
    for before, after in zip(
        original.annual, higher_opening.annual, strict=True
    ):
        assert values(after, ANNUAL) == values(before, ANNUAL)
    for old, income, cost, opening, target, denom in zip(
        original.period, *(trial.period for trial in trials), strict=True
    ):
        if old.fund in (fund, "OASDI_combined"):
            assert income.summarized_income_rate > old.summarized_income_rate
            assert income.adjusted_income_rate > old.adjusted_income_rate
            assert cost.summarized_cost_rate > old.summarized_cost_rate
            assert cost.adjusted_cost_rate > old.adjusted_cost_rate
            for name in ("adjusted_difference", "unadjusted_difference"):
                assert (
                    getattr(income, name)
                    > getattr(old, name)
                    > getattr(cost, name)
                )
            assert opening.adjusted_income_rate > old.adjusted_income_rate
            assert opening.adjusted_difference > old.adjusted_difference
            assert target.adjusted_cost_rate > old.adjusted_cost_rate
            assert target.adjusted_difference < old.adjusted_difference
        else:
            assert old == income == cost == opening == target
        assert income.summarized_cost_rate == old.summarized_cost_rate
        assert income.adjusted_cost_rate == old.adjusted_cost_rate
        assert cost.summarized_income_rate == old.summarized_income_rate
        assert cost.adjusted_income_rate == old.adjusted_income_rate
        assert (
            replace(
                opening,
                opening_reserves=old.opening_reserves,
                adjusted_income_rate=old.adjusted_income_rate,
                adjusted_difference=old.adjusted_difference,
            )
            == old
        )
        assert (
            replace(
                target,
                target=old.target,
                pv_target=old.pv_target,
                adjusted_cost_rate=old.adjusted_cost_rate,
                adjusted_difference=old.adjusted_difference,
            )
            == old
        )
        assert denom.pv_denominator > old.pv_denominator
        for name in PERIOD:
            before, after = getattr(old, name), getattr(denom, name)
            if name.endswith("_rate"):
                assert 0 <= after <= before
            else:
                assert abs(after) <= abs(before)
                assert (after > 0, after < 0) == (before > 0, before < 0)


@BOTH
@PROPERTIES
@given(
    scenarios(minimum=2),
    st.data(),
    st.sampled_from(FUNDS[:2]),
    st.integers(1, 77),
)
def test_later_ratios(convention, case, choices, fund, step):
    year = choices.draw(
        st.sampled_from([d.year for d in case["denominators"][:-1]])
    )
    old = run(case, convention)
    new = run(
        case,
        convention,
        flows=raise_flow(case, year, fund, "noninterest_income", step),
    )
    for a, b in zip(
        old.annual + old.separate_payable,
        new.annual + new.separate_payable,
        strict=True,
    ):
        for name in (
            RATIOS if a.fund != "OASDI_separate" else ("payable_ratio",)
        ):
            before, after = getattr(a, name), getattr(b, name)
            if before is None or a.year <= year:
                assert after == before
            else:
                assert after >= before


@BOTH
@PROPERTIES
@given(scenarios(tail=True), st.data(), st.sampled_from(FUNDS[:2]))
def test_after_period(convention, case, choices, fund):
    year = choices.draw(
        st.integers(case["last_year"] + 1, case["denominators"][-1].year)
    )
    old = run(case, convention).period
    for field in ("scheduled_cost", "noninterest_income"):
        assert (
            run(
                case, convention, flows=raise_flow(case, year, fund, field, 9)
            ).period
            == old
        )
    assert (
        run(
            case, convention, denominators=raise_denominator(case, year, 9)
        ).period
        == old
    )


@PROPERTIES
@given(scenarios(), st.integers(1, 29))
def test_constant_rates(case, numerator):
    zero = [replace(r, rate=F(0)) for r in case["interest_rates"]]
    a, b = (run(case, mode, interest_rates=zero) for mode in CONVENTIONS)
    assert a.depletion_years == b.depletion_years
    for rows, other in (
        (a.annual, b.annual),
        (a.period, b.period),
        (a.separate_payable, b.separate_payable),
    ):
        assert (
            tuple(replace(r, interest_convention=CONVENTIONS[1]) for r in rows)
            == other
        )
    for row in a.period:
        flows = [
            f
            for f in case["flows"]
            if f.year <= row.last_year
            and (row.fund == "OASDI_combined" or row.fund == f.fund)
        ]
        assert row.pv_income == sum(f.noninterest_income for f in flows)
        assert row.pv_cost == sum(f.scheduled_cost for f in flows)
        assert row.pv_denominator == sum(
            d.amount for d in case["denominators"] if d.year <= row.last_year
        )
        assert row.pv_target == row.target
    positive = [replace(r, rate=F(numerator, 17)) for r in zero]
    a, b = (run(case, mode, interest_rates=positive) for mode in CONVENTIONS)
    for left, right in zip(a.period, b.period, strict=True):
        assert values(left, UNADJUSTED) == values(right, UNADJUSTED)


@BOTH
@PROPERTIES
@given(scenarios(), st.integers(1, 55))
def test_scale(convention, case, k):
    original = run(case, convention)
    denominators = [
        replace(d, amount=k * d.amount) for d in case["denominators"]
    ]
    denominator_only = run(case, convention, denominators=denominators)
    scaled = run(
        case,
        convention,
        denominators=denominators,
        flows=[
            replace(
                f,
                noninterest_income=k * f.noninterest_income,
                scheduled_cost=k * f.scheduled_cost,
            )
            for f in case["flows"]
        ],
        opening_reserves={
            fund: k * x for fund, x in case["opening_reserves"].items()
        },
        targets={fund: k * x for fund, x in case["targets"].items()},
    )
    assert (
        original.separate_payable
        == scaled.separate_payable
        == denominator_only.separate_payable
    )
    assert original.annual == scaled.annual
    for old, new in zip(original.annual, denominator_only.annual, strict=True):
        assert values(old, RATIOS) == values(new, RATIOS)
        assert values(new, ANNUAL) == tuple(x / k for x in values(old, ANNUAL))
    for a, b, c in zip(
        original.period, scaled.period, denominator_only.period, strict=True
    ):
        assert values(a, PERIOD) == values(b, PERIOD)
        assert values(c, PERIOD) == tuple(x / k for x in values(a, PERIOD))


@BOTH
@PROPERTIES
@given(scenarios(), st.data())
def test_reserves_alone(convention, case, choices):
    year = choices.draw(
        st.sampled_from([d.year for d in case["denominators"]])
    )
    changed = case | dict(
        flows=[
            (
                replace(
                    f,
                    noninterest_income=0,
                    scheduled_cost=f.scheduled_cost + 1,
                )
                if f.year == year
                else f
            )
            for f in case["flows"]
        ],
        interest_rates=[
            replace(r, rate=F(0)) if r.year == year else r
            for r in case["interest_rates"]
        ],
    )
    ratios = {
        r.fund: r.payable_ratio
        for r in run(changed, convention).annual
        if r.year == year
    }
    for row in ledger(changed, convention).rows:
        if row.path == "payable" and row.year == year:
            assert row.cost_paid == row.scheduled_cost * min(
                1, ratios[row.fund]
            )


@BOTH
@PROPERTIES
@given(scenarios(), st.data())
def test_determinism_and_order(convention, case, choices):
    expected = run(case, convention)
    assert run(case, convention) == expected
    shuffled = {
        key: choices.draw(st.permutations(case[key]))
        for key in ("flows", "interest_rates", "denominators")
    }
    assert run(case, convention, **shuffled) == expected


def taxed_case(rows, taxes, **changes):
    """INVENTED years with the tax on scheduled benefits by year and fund."""
    case = invented(rows, **changes)
    return case | dict(
        flows=tuple(
            replace(flow, benefit_tax=taxes[flow.year][flow.fund == "DI"])
            for flow in case["flows"]
        )
    )


def one_person_short():
    """INVENTED dollars: payroll tax 18000, no reserves, 24000 due, 1020 tax."""
    return taxed_case(
        [(1_800_000, 2_400_000, 0, 0, 10_000_000, F(0))],
        {2030: (102_000, 0)},
        first=2030,
    )


@BOTH
def test_the_summary_hands_on_the_tax_on_paid_benefits(convention):
    # The person owes 300 + 0.03 P, so P = 18300 / 0.97 = 18865.98. Below
    # 10000 of benefits, half of them is the smaller amount: 0.06 P.
    def paid_tax(fund, year, paid):
        return int(min(30_000 + F(3, 100) * paid, F(6, 100) * paid) + F(1, 2))

    case = one_person_short()
    result = run(case, convention, paid_benefit_tax=paid_tax)
    assert result.account_result == accounts.account_funds(
        case["flows"],
        opening_reserves=case["opening_reserves"],
        interest_rates=case["interest_rates"],
        interest_convention=convention,
        paid_benefit_tax=paid_tax,
    )
    for fund in ("OASI", "OASDI_combined"):
        row = next(
            row
            for row in result.account_result.rows
            if row.fund == fund and row.path == "payable"
        )
        assert (row.cost_paid, row.benefit_tax) == (1_886_598, 86_598)
        assert row.closing_reserves == 0
        assert result.depletion_years[fund] == 2030
    # The rates keep the scheduled tax: 18000 + 1020 over 100000.
    assert result.annual[0].income_rate == F(1902, 10_000)
    assert result.annual[0].cost_rate == F(24, 100)


@BOTH
def test_the_summary_holds_the_one_result_that_it_was_made_from(convention):
    original, kept = accounts.account_funds, []

    def keep(*args, **kwargs):
        kept.append(original(*args, **kwargs))
        return kept[-1]

    with patch.object(accounts, "account_funds", keep):
        result = run(sample_case(), convention)
    assert len(kept) == 1
    assert result.account_result is kept[0]
    assert fields(result)[-1].name == "account_result"


@BOTH
def test_the_reserve_left_by_a_smaller_payment_reaches_the_next_ratio(
    convention,
):
    # INVENTED cents: the tax swaps between 0 and 1 around a payment of 100,
    # so the account pays 100 and 1 cent stays for the next year's 50.
    case = taxed_case(
        [(100, 200, 0, 0, 1_000, F(0)), (60, 50, 0, 0, 1_000, F(0))],
        [(0, 0), (0, 0)],
    )
    result = run(
        case,
        convention,
        paid_benefit_tax=lambda fund, year, paid: 1 if paid <= 100 else 0,
    )
    ratios = {(row.fund, row.year): row.payable_ratio for row in result.annual}
    assert ratios["OASI", 1] == F(1, 50)
    assert ratios["OASDI_combined", 1] == F(1, 50)


@BOTH
def test_a_taxed_shortfall_without_a_function_stops_by_name(convention):
    with pytest.raises(accounts.PaidTaxMissingError, match="OASI .* 2030"):
        run(one_person_short(), convention)
    # The pooled account asks for itself when each fund alone can pay.
    pooled = taxed_case(
        [(0, 50, 0, 0, 1, F(0)), (0, 0, 5, 100, 1, F(0))],
        [(0, 0), (5, -5)],
        opening=(0, 100),
    )
    with pytest.raises(accounts.PaidTaxMissingError, match="OASDI_combined"):
        run(pooled, convention)
