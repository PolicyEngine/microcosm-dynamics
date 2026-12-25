"""Pay limits against every split of annual pay.

Every worker and amount here is INVENTED. The tests read the committed
rule registry and open no survey record.
"""

from dataclasses import replace

import pytest
from hypothesis import given
from hypothesis import strategies as st

from populace_dynamics.income_resources.coverage_conditions import (
    DOMESTIC_WORK,
)
from populace_dynamics.income_resources.coverage_facts import (
    FACTS,
    MAXIMUM_CENTS,
    UNKNOWN,
    ComponentClassification,
    CoverageStatus,
    CreditAndTax,
    EarningsComponent,
    IncomeYearError,
    Reason,
    ReasonCode,
    RemunerationType,
    StatusNumerators,
    Truth,
)
from populace_dynamics.income_resources.coverage_limits import (
    CountedPay,
    LimitAnswer,
    LimitComparison,
    LimitPeriod,
    PayLimit,
    PayLimitError,
    compare_annual_pay,
    counts_the_pay,
    met_under_409g,
    pay_limit,
    pay_limit_finding,
    periods_with_pay,
    recorded_fact_meets,
)
from populace_dynamics.income_resources.coverage_rules import (
    ThresholdUnavailableError,
    UnknownIdentifierError,
    load_registry,
)

REGISTRY = load_registry()
RECORDS = {record["threshold_id"]: record for record in REGISTRY.thresholds}
SCOPES = {period.value for period in LimitPeriod}
PAY_LIMIT_IDS = sorted(
    name
    for name, record in RECORDS.items()
    if record["aggregation_scope"] in SCOPES
    and record.get("unit", "dollars") == "dollars"
)
FARM_FACT_IDS = {"agricultural_time_days", "agricultural_employer_payroll"}
MINIMA = (LimitComparison.AT_LEAST, LimitComparison.GREATER_THAN)


def _limit(period, comparison, cents, counted=CountedPay.ALL, year=1975):
    return PayLimit(
        threshold_id="invented",
        income_year=year,
        period=period,
        comparison=comparison,
        limit_cents=cents,
        counted=counted,
    )


def _component(**changes):
    fields = {
        "component_id": "invented",
        "income_year": 1975,
        "remuneration_type": "wage",
        "amount_cents": 100_00,
        "all_counted_pay_of_one_employer": True,
        "job_months": UNKNOWN,
        "facts": {"pay_form": "cash"},
        **changes,
    }
    return EarningsComponent(**fields)


def _splits(total, parts):
    """Every way to divide a total over ordered periods."""
    if parts == 1:
        yield (total,)
        return
    for first in range(total + 1):
        for rest in _splits(total - first, parts - 1):
            yield (first, *rest)


def _unordered_splits(total, parts, most=None):
    """Every split up to the order of the periods, largest part first."""
    most = total if most is None else min(most, total)
    if parts == 0:
        if total == 0:
            yield ()
        return
    for first in range(most, -1, -1):
        if first * parts < total:
            return
        for rest in _unordered_splits(total - first, parts - 1, first):
            yield (first, *rest)


def _reaching(split, limit):
    """The pay of the periods that satisfy the comparison."""
    return sum(
        pay for pay in split if limit.comparison.holds(pay, limit.limit_cents)
    )


def _check_against_split(finding, split):
    limit = finding.limit
    held = [limit.comparison.holds(pay, limit.limit_cents) for pay in split]
    if finding.answer is LimitAnswer.EVERY_PERIOD:
        assert all(held)
    if finding.answer is LimitAnswer.NO_PERIOD:
        assert not any(held)
    assert finding.covered_in_any_case_cents <= _reaching(split, limit)


# --- The two statements, by enumeration ---------------------------------


def test_the_split_enumerators_agree():
    """The unordered splits are the ordered ones, sorted."""
    for total in range(9):
        ordered = {
            tuple(sorted(split, reverse=True)) for split in _splits(total, 4)
        }
        unordered = list(_unordered_splits(total, 4))
        assert set(unordered) == ordered
        assert len(unordered) == len(ordered)


@pytest.mark.parametrize("comparison", LimitComparison)
@pytest.mark.parametrize("cents", [2, 3])
def test_every_quarterly_split_agrees_with_the_finding(comparison, cents):
    """No split of the year's pay over quarters contradicts the answer."""
    limit = _limit(LimitPeriod.QUARTER, comparison, cents)
    for pay in range(4 * cents + 4):
        finding = compare_annual_pay(limit, pay)
        for split in _splits(pay, 4):
            _check_against_split(finding, split)


@pytest.mark.parametrize("comparison", LimitComparison)
@pytest.mark.parametrize("cents", [2])
def test_every_monthly_split_agrees_with_the_finding(comparison, cents):
    """The same holds for months, whose order doesn't matter."""
    limit = _limit(LimitPeriod.MONTH, comparison, cents)
    for pay in range(12 * cents + 4):
        finding = compare_annual_pay(limit, pay)
        for split in _unordered_splits(pay, 12):
            _check_against_split(finding, split)


@pytest.mark.parametrize("comparison", LimitComparison)
def test_every_split_over_trips_agrees_with_the_finding(comparison):
    """Nothing bounds the number of trips, so try up to one per cent."""
    limit = _limit(LimitPeriod.TRIP, comparison, 2)
    for pay in range(12):
        finding = compare_annual_pay(limit, pay)
        assert finding.covered_in_any_case_cents == 0
        for trips in range(1, pay + 2):
            for split in _unordered_splits(pay, trips):
                _check_against_split(finding, split)


@pytest.mark.parametrize(
    ("period", "n", "cents"),
    [(LimitPeriod.QUARTER, 4, 3), (LimitPeriod.MONTH, 12, 2)],
)
@pytest.mark.parametrize("comparison", MINIMA)
def test_an_open_answer_is_truly_open(period, n, cents, comparison):
    """Where a minimum isn't settled, one split leaves some pay under it
    and another puts all the pay over it."""
    limit = _limit(period, comparison, cents)
    seen = 0
    for pay in range(n * cents + 4):
        finding = compare_annual_pay(limit, pay)
        if finding.answer is not LimitAnswer.NOT_SETTLED:
            continue
        seen += 1
        amounts = {
            _reaching(split, limit) for split in _unordered_splits(pay, n)
        }
        assert max(amounts) == pay
        assert min(amounts) < pay
    assert seen


@pytest.mark.parametrize("comparison", MINIMA)
@pytest.mark.parametrize(
    ("period", "n", "cents"),
    [
        (LimitPeriod.QUARTER, 4, 2),
        (LimitPeriod.QUARTER, 4, 3),
        (LimitPeriod.QUARTER, 4, 4),
        (LimitPeriod.MONTH, 12, 2),
        (LimitPeriod.MONTH, 12, 3),
    ],
)
def test_the_sure_amount_is_the_least_over_every_split(
    period, n, cents, comparison
):
    """Not a cent less than the split with the least pay in periods that
    reach the limit, and not a cent more."""
    limit = _limit(period, comparison, cents)
    positive = 0
    for pay in range(n * cents + 4):
        finding = compare_annual_pay(limit, pay)
        least = min(
            _reaching(split, limit) for split in _unordered_splits(pay, n)
        )
        assert finding.covered_in_any_case_cents == least
        positive += least > 0
    assert positive


@pytest.mark.parametrize("comparison", LimitComparison)
@pytest.mark.parametrize("cents", [2, 3])
@pytest.mark.parametrize("n", [1, 2, 3, 4])
def test_pay_for_the_work_of_some_quarters(comparison, cents, n):
    """With n quarters of work, the answer holds for every split over n, it's
    open only if two splits differ, and the sure amount is the least."""
    limit = _limit(LimitPeriod.QUARTER, comparison, cents)
    for pay in range(n * cents + 4):
        finding = compare_annual_pay(limit, pay, n)
        splits = list(_unordered_splits(pay, n))
        for split in splits:
            _check_against_split(finding, split)
        reaching = {_reaching(split, limit) for split in splits}
        if finding.answer is not LimitAnswer.NOT_SETTLED:
            assert finding.covered_in_any_case_cents == 0
        elif comparison in MINIMA:
            assert n > 1
            assert finding.covered_in_any_case_cents == min(reaching)
            assert min(reaching) < max(reaching) == pay


@pytest.mark.parametrize("periods", [0, 5, 2.0, True])
def test_a_year_has_no_other_number_of_quarters(periods):
    limit = _limit(LimitPeriod.QUARTER, LimitComparison.AT_LEAST, 50_00)
    with pytest.raises(PayLimitError):
        compare_annual_pay(limit, 60_00, periods)


def test_only_an_exempt_employers_quarter_goes_by_the_work():
    """Former 410(a)(10)(A), 64 Stat. 497, asks for "Service performed in any
    calendar quarter". The other limits count pay when it's paid, for
    elections in words: "the remuneration paid in a calendar quarter"."""
    for threshold_id in PAY_LIMIT_IDS:
        limit = _first(threshold_id)
        by_the_work = threshold_id == "nonprofit_remuneration_quarter"
        assert limit.by_the_work is by_the_work
        made = _component(income_year=limit.income_year, job_months=(2, 3))
        assert periods_with_pay(limit, made) == (
            1 if by_the_work else limit.periods
        )


@pytest.mark.parametrize(
    ("months", "quarters"),
    [
        ((1,), 1),
        ((1, 2, 3), 1),
        ((3, 4), 2),
        ((1, 12), 2),
        ((4, 7, 10), 3),
        ((1, 4, 7, 10), 4),
        (tuple(range(1, 13)), 4),
        (UNKNOWN, 4),
    ],
)
def test_the_quarters_of_the_work(months, quarters):
    limit = pay_limit(REGISTRY, "nonprofit_remuneration_quarter", 1970)
    made = _component(income_year=1970, job_months=months)
    assert periods_with_pay(limit, made) == quarters


def test_only_a_quarter_can_go_by_the_work():
    limit = _limit(LimitPeriod.MONTH, LimitComparison.AT_LEAST, 20_00)
    with pytest.raises(PayLimitError):
        replace(limit, by_the_work=True)


@pytest.mark.parametrize(
    ("comparison", "below", "at", "above"),
    [
        (LimitComparison.AT_LEAST, "no_period", "x", "x"),
        (LimitComparison.GREATER_THAN, "no_period", "no_period", "x"),
        (LimitComparison.AT_MOST, "every_period", "every_period", "x"),
    ],
)
def test_the_strictness_at_the_quarterly_limit(comparison, below, at, above):
    limit = _limit(LimitPeriod.QUARTER, comparison, 50_00)
    for pay, expected in ((49_99, below), (50_00, at), (50_01, above)):
        answer = compare_annual_pay(limit, pay).answer
        assert answer.value == ("not_settled" if expected == "x" else expected)


@pytest.mark.parametrize(
    ("comparison", "below", "at", "above"),
    [
        (LimitComparison.AT_LEAST, False, True, True),
        (LimitComparison.GREATER_THAN, False, False, True),
        (LimitComparison.AT_MOST, True, True, False),
    ],
)
def test_an_annual_limit_is_always_settled(comparison, below, at, above):
    limit = _limit(LimitPeriod.YEAR, comparison, 100_00)
    for pay, holds in ((99_99, below), (100_00, at), (100_01, above)):
        finding = compare_annual_pay(limit, pay)
        assert finding.answer is (
            LimitAnswer.EVERY_PERIOD if holds else LimitAnswer.NO_PERIOD
        )
        assert finding.code is (
            ReasonCode.PAY_LIMIT_MET if holds else ReasonCode.PAY_LIMIT_NOT_MET
        )
        assert finding.covered_in_any_case_cents == 0


@pytest.mark.parametrize(
    "threshold_id", ["casual_cash_quarterly", "domestic_cash_quarterly"]
)
def test_the_fifty_dollar_quarter(threshold_id):
    """$199.96 can be four quarters of $49.99. A cent more can't.

    Domestic pay is recorded after any rounding, so it's no exception.
    """
    limit = pay_limit(REGISTRY, threshold_id, 1975)
    for pay, sure in (
        (50_00, 0),
        (199_96, 0),
        (199_97, 50_00),
        (199_99, 50_02),
        (200_00, 50_03),
        (1_000_00, 850_03),
    ):
        found = compare_annual_pay(limit, pay)
        assert found.answer is LimitAnswer.NOT_SETTLED
        assert found.code is ReasonCode.QUARTERLY_PAY_UNKNOWN
        assert found.covered_in_any_case_cents == sure
    assert compare_annual_pay(limit, 49_99).answer is LimitAnswer.NO_PERIOD
    assert compare_annual_pay(limit, 0).answer is LimitAnswer.NO_PERIOD


def test_the_tips_of_a_year_under_a_monthly_limit():
    """409(a)(10)(B): a month's tips count from $20.

    No tips count below $20 a year, any split allowed. None are sure to
    $239.88, and from there all but eleven months' $19.99 are.
    """
    limit = pay_limit(REGISTRY, "cash_tips_monthly", 1975)
    assert (limit.limit_cents, limit.periods) == (20_00, 12)
    assert limit.comparison is LimitComparison.AT_LEAST

    def sure(cents):
        return compare_annual_pay(limit, cents).covered_in_any_case_cents

    assert compare_annual_pay(limit, 19_99).answer is LimitAnswer.NO_PERIOD
    for cents in (20_00, 239_88):
        found = compare_annual_pay(limit, cents)
        assert found.answer is LimitAnswer.NOT_SETTLED
        assert sure(cents) == 0
    # A cent short in every month: $239.88 of tips and none of it wages.
    assert _reaching((19_99,) * 12, limit) == 0
    assert sum((19_99,) * 12) == 239_88
    assert sure(239_89) == 20_00
    for cents in (239_89, 240_00, 500_00):
        assert sure(cents) == cents - 11 * 19_99


def test_every_split_of_tips_over_months():
    """The same statements with a limit of 3 in place of 2,000 cents, for
    every way of dividing a year's tips over twelve months."""
    cents = 3
    limit = _limit(LimitPeriod.MONTH, LimitComparison.AT_LEAST, cents)
    for tips in range(12 * cents + 3):
        least = min(
            _reaching(split, limit) for split in _unordered_splits(tips, 12)
        )
        most = max(
            _reaching(split, limit) for split in _unordered_splits(tips, 12)
        )
        found = compare_annual_pay(limit, tips)
        assert (most == 0) is (found.answer is LimitAnswer.NO_PERIOD)
        assert found.covered_in_any_case_cents == least
        assert (least == 0) is (tips <= 12 * (cents - 1))


@given(
    st.sampled_from(
        ["casual_cash_quarterly", "homeworker_cash_quarterly"]
        + ["domestic_cash_quarterly"]
        + ["nonprofit_remuneration_quarter", "cash_tips_monthly"]
    ),
    st.data(),
)
def test_real_limits_agree_with_drawn_splits(threshold_id, data):
    limit = pay_limit(REGISTRY, threshold_id, 1975)
    near = st.integers(limit.limit_cents - 2, limit.limit_cents + 2)
    split = data.draw(
        st.lists(
            st.one_of(near, st.integers(0, 1_000_00)),
            min_size=limit.periods,
            max_size=limit.periods,
        )
    )
    _check_against_split(compare_annual_pay(limit, sum(split)), split)


@given(
    st.sampled_from(LimitPeriod),
    st.sampled_from(LimitComparison),
    st.integers(2, MAXIMUM_CENTS),
    st.integers(0, MAXIMUM_CENTS),
)
def test_a_sure_amount_is_less_than_the_pay(period, comparison, cents, pay):
    finding = compare_annual_pay(_limit(period, comparison, cents), pay)
    sure = finding.covered_in_any_case_cents
    assert type(sure) is int
    assert 0 <= sure
    if sure:
        assert sure < pay
        assert finding.answer is LimitAnswer.NOT_SETTLED
        assert comparison in MINIMA


# --- The recorded amount of domestic pay --------------------------------


@pytest.mark.parametrize(
    ("year", "cents", "answer"),
    [
        # The limit is $50 a quarter.
        (1980, 24_99, "no_period"),
        (1980, 49_99, "no_period"),
        (1980, 50_00, "not_settled"),
        # It's $1,200 a year.
        (2000, 1_016_99, "no_period"),
        (2000, 1_199_99, "no_period"),
        (2000, 1_200_00, "every_period"),
        (2000, 1_378_35, "every_period"),
    ],
)
def test_domestic_pay_is_compared_as_recorded(year, cents, answer):
    """The recorded pay already holds any rounding under 409(c)."""
    name = f"domestic_cash_{'quarterly' if year < 1994 else 'annual'}"
    found = compare_annual_pay(pay_limit(REGISTRY, name, year), cents)
    assert found.answer.value == answer


def test_a_result_can_hold_the_finding():
    """The finding's amount and code fit an unresolved result."""
    limit = pay_limit(REGISTRY, "casual_cash_quarterly", 1975)
    component = _component(amount_cents=500_00)
    finding = pay_limit_finding(limit, component)
    result = ComponentClassification(
        component_id=component.component_id,
        income_year=component.income_year,
        remuneration_type=component.remuneration_type,
        amount_cents=component.amount_cents,
        numerators=StatusNumerators.certain(CoverageStatus.UNRESOLVED),
        reasons=(Reason(code=finding.code, exclusion_id="casual_pay"),),
        covered_in_any_case_cents=finding.covered_in_any_case_cents,
        credit_and_tax=CreditAndTax.NOT_ESTABLISHED,
    )
    assert result.covered_in_any_case_cents == 500_00 - 3 * 49_99


# --- Limits from the registry -------------------------------------------


def test_every_pay_limit_is_its_record():
    """Amount, comparison, scope and years are the registry's own."""
    for threshold_id in PAY_LIMIT_IDS:
        record = RECORDS[threshold_id]
        for year in range(1968, 2027):
            if str(year) not in record["published_values"]:
                with pytest.raises(ThresholdUnavailableError):
                    pay_limit(REGISTRY, threshold_id, year)
                continue
            limit = pay_limit(REGISTRY, threshold_id, year)
            dollars = REGISTRY.threshold(threshold_id, year)
            assert limit.limit_cents == 100 * dollars
            assert limit.comparison.value == record["comparison"]
            assert limit.period.value == record["aggregation_scope"]
            assert limit.income_year == year


def test_which_limits_are_minima():
    """All are "L or more", except the cap on extra cash per trip."""
    comparisons = {name: RECORDS[name]["comparison"] for name in PAY_LIMIT_IDS}
    assert comparisons.pop("fishing_additional_cash_per_trip") == "at_most"
    assert set(comparisons.values()) == {"at_least"}


def test_the_pay_that_each_limit_counts():
    """Each as the statute's paragraph and the record's concept say."""
    counted = {}
    for threshold_id in PAY_LIMIT_IDS:
        year = int(min(RECORDS[threshold_id]["published_values"]))
        limit = pay_limit(REGISTRY, threshold_id, year)
        counted.setdefault(limit.counted, set()).add(threshold_id)
        concept = RECORDS[threshold_id]["eligible_concept"].lower()
        assert (limit.counted is CountedPay.ALL) == ("cash" not in concept)
    assert counted == {
        CountedPay.CASH: {
            "cash_tips_monthly",
            "casual_cash_annual",
            "casual_cash_quarterly",
            "domestic_cash_annual",
            "domestic_cash_quarterly",
            "homeworker_cash_annual",
            "homeworker_cash_quarterly",
        },
        CountedPay.CASH_OR_EQUIVALENT: {"agricultural_employee_cash"},
        CountedPay.EXTRA_CASH: {"fishing_additional_cash_per_trip"},
        CountedPay.ALL: {
            "church_employee_minimum_historical",
            "election_remuneration_annual",
            "election_remuneration_quarterly",
            "nonprofit_remuneration_quarter",
            "nonprofit_remuneration_year",
        },
    }


def _first(threshold_id):
    """The limit in the first year that has an amount."""
    year = int(min(RECORDS[threshold_id]["published_values"]))
    return pay_limit(REGISTRY, threshold_id, year)


def test_which_limits_name_the_employer_and_a_kind_of_work():
    """409(a)(6)-(8) and (14) say who pays. Former 410(a)(10)(A) and the
    rule on election pay don't."""
    one_kind = {
        "agricultural_employee_cash",
        "casual_cash_annual",
        "casual_cash_quarterly",
        "domestic_cash_annual",
        "domestic_cash_quarterly",
        "homeworker_cash_annual",
        "homeworker_cash_quarterly",
    }
    limits = {name: _first(name) for name in PAY_LIMIT_IDS}
    assert {
        name for name, limit in limits.items() if limit.by_the_employer
    } == one_kind | {"nonprofit_remuneration_year"}
    assert {
        name for name, limit in limits.items() if limit.work is not None
    } == one_kind | {
        "election_remuneration_annual",
        "election_remuneration_quarterly",
    }


@pytest.mark.parametrize("threshold_id", PAY_LIMIT_IDS)
def test_a_limit_on_the_employers_pay_says_nothing_about_tips(threshold_id):
    limit = _first(threshold_id)
    for tips, by_the_employer in (
        (False, Truth.TRUE),
        (True, Truth.FALSE),
        (UNKNOWN, Truth.UNKNOWN),
    ):
        made = _component(facts={"pay_form": "cash", "tip_income": tips})
        assert counts_the_pay(limit, made) is (
            by_the_employer if limit.by_the_employer else Truth.TRUE
        )


@pytest.mark.parametrize("threshold_id", PAY_LIMIT_IDS)
def test_409g_meets_an_exempt_employers_limit_and_no_other(threshold_id):
    """It counts at least $100 for each month of the member's work."""
    limit = _first(threshold_id)
    exempt = threshold_id.startswith("nonprofit_remuneration_")
    member = {
        "ministerial_service": "order_duties",
        "religious_order_service": "vowed_active",
        "order_coverage_election": "in_effect",
    }
    for changes, met in (
        ({}, Truth.TRUE),
        ({"religious_order_service": UNKNOWN}, Truth.UNKNOWN),
        ({"order_coverage_election": UNKNOWN}, Truth.UNKNOWN),
        ({"order_coverage_election": "none"}, Truth.FALSE),
    ):
        made = _component(facts={**member, **changes})
        assert met_under_409g(limit, made) is (met if exempt else Truth.FALSE)


@pytest.mark.parametrize(
    ("year", "made", "answer"),
    [
        (1994, UNKNOWN, "no_period"),
        (1995, "before_1995_08_07", "no_period"),
        (1995, "from_1995_08_07", "every_period"),
        (1995, UNKNOWN, "not_settled"),
        (1996, UNKNOWN, "every_period"),
        (2010, "from_1995_08_07", "every_period"),
    ],
)
def test_a_farm_transfer_counts_from_its_own_date(year, made, answer):
    """The months of the work don't matter, only the day of the transfer."""
    limit = pay_limit(REGISTRY, "agricultural_employee_cash", year)
    for months in ((2,), (7,), (11,), UNKNOWN):
        component = _component(
            income_year=year,
            amount_cents=150_00,
            job_months=months,
            facts={
                "pay_form": "cash_equivalent_transfer",
                "cash_equivalent_transfer_date": made,
            },
        )
        assert pay_limit_finding(limit, component).answer.value == answer


def test_other_records_are_refused():
    """Days, payrolls and person-year amounts aren't one employer's pay."""
    others = RECORDS.keys() - set(PAY_LIMIT_IDS)
    assert FARM_FACT_IDS < others
    for threshold_id in others:
        year = int(min(RECORDS[threshold_id]["published_values"]))
        with pytest.raises(PayLimitError, match="isn't one employer"):
            pay_limit(REGISTRY, threshold_id, year)


def _with_record(changed, /, **changes):
    records = tuple(
        {**record, **changes} if name == changed else record
        for name, record in RECORDS.items()
    )
    return replace(REGISTRY, thresholds=records)


def test_a_changed_record_changes_the_limit():
    name = "casual_cash_quarterly"
    strict = _with_record(name, comparison="greater_than")
    limit = pay_limit(strict, name, 1975)
    assert compare_annual_pay(limit, 50_00).answer is LimitAnswer.NO_PERIOD
    monthly = _with_record(name, aggregation_scope="employer_employee_month")
    assert pay_limit(monthly, name, 1975).periods == 12
    odd = _with_record(name, published_values={"1975": "50.005"})
    with pytest.raises(PayLimitError, match="whole number of cents"):
        pay_limit(odd, name, 1975)
    renamed = _with_record(name, threshold_id="invented_limit")
    with pytest.raises(PayLimitError, match="reviewed"):
        pay_limit(renamed, "invented_limit", 1975)


def test_unusable_limits_and_amounts_are_refused():
    with pytest.raises(UnknownIdentifierError):
        pay_limit(REGISTRY, "no_such_limit", 1975)
    for year in (1967, 2027, "1975", True):
        with pytest.raises(IncomeYearError):
            pay_limit(REGISTRY, "domestic_cash_quarterly", year)
    good = _limit(LimitPeriod.QUARTER, LimitComparison.AT_LEAST, 50_00)
    for change in (
        {"limit_cents": 0},
        {"limit_cents": 1},
        {"limit_cents": 50.0},
        {"limit_cents": True},
        {"period": "employer_employee_quarter"},
        {"comparison": "at_least"},
        {"counted": "all"},
    ):
        with pytest.raises(PayLimitError):
            replace(good, **change)
    for pay in (-1, 1.0, True, "1"):
        with pytest.raises(PayLimitError):
            compare_annual_pay(good, pay)


@pytest.mark.parametrize(("year", "days"), [(1975, 365), (1976, 366)])
def test_a_daily_limit_uses_the_year_s_days(year, days):
    limit = _limit(LimitPeriod.DAY, LimitComparison.AT_LEAST, 5, year=year)
    assert limit.periods == days
    short = compare_annual_pay(limit, 4 * days)
    assert short.covered_in_any_case_cents == 0
    assert compare_annual_pay(limit, 4 * days + 1).covered_in_any_case_cents


# --- Components ---------------------------------------------------------


@pytest.mark.parametrize("threshold_id", PAY_LIMIT_IDS)
@pytest.mark.parametrize("single", [False, UNKNOWN])
@pytest.mark.parametrize("amount", [0, 10_00, 5_000_00])
def test_no_limit_is_settled_without_one_employer(
    threshold_id, single, amount
):
    """Pay from two employers says nothing about either one's pay."""
    year = int(min(RECORDS[threshold_id]["published_values"]))
    finding = pay_limit_finding(
        pay_limit(REGISTRY, threshold_id, year),
        _component(
            income_year=year,
            amount_cents=amount,
            all_counted_pay_of_one_employer=single,
        ),
    )
    assert finding.answer is LimitAnswer.NOT_SETTLED
    assert finding.code is ReasonCode.EMPLOYER_PAY_INCOMPLETE
    assert finding.covered_in_any_case_cents == 0


def test_two_employers_can_each_fall_short_of_four_times_the_limit():
    """The counterexample behind the rule: eight payments of $49."""
    limit = pay_limit(REGISTRY, "domestic_cash_quarterly", 1975)
    each = (49_00,) * 4
    assert _reaching(each, limit) == 0
    assert 2 * sum(each) >= 4 * limit.limit_cents


def _cash_possible(limit, form, amount):
    """Every amount of counted pay that the recorded form allows."""
    if limit.counted is CountedPay.ALL:
        return [amount]
    if form == "noncash":
        return [0]
    if limit.counted is not CountedPay.EXTRA_CASH and form == "cash":
        return [amount]
    if (
        form == "cash_equivalent_transfer"
        and limit.counted is CountedPay.CASH_OR_EQUIVALENT
    ):
        # Such transfers don't count before 1995, and the component is 1975's.
        return [0]
    return list(range(amount + 1))


@pytest.mark.parametrize("period", [LimitPeriod.YEAR, LimitPeriod.QUARTER])
@pytest.mark.parametrize("comparison", LimitComparison)
@pytest.mark.parametrize("counted", CountedPay)
@pytest.mark.parametrize(
    "form", ["cash", "noncash", "cash_equivalent_transfer", UNKNOWN]
)
def test_a_limit_on_cash_allows_for_every_amount_of_cash(
    period, comparison, counted, form
):
    """The component's answer is settled exactly if every possible amount
    of counted pay gives that answer."""
    limit = _limit(period, comparison, 3, counted)
    for amount in range(16):
        finding = pay_limit_finding(
            limit,
            _component(amount_cents=amount, facts={"pay_form": form}),
        )
        possible = [
            compare_annual_pay(limit, pay)
            for pay in _cash_possible(limit, form, amount)
        ]
        answers = {each.answer for each in possible}
        if len(answers) == 1:
            assert {finding.answer} == answers
        else:
            assert finding.answer is LimitAnswer.NOT_SETTLED
        assert finding.covered_in_any_case_cents <= min(
            each.covered_in_any_case_cents for each in possible
        )


@pytest.mark.parametrize("period", [LimitPeriod.YEAR, LimitPeriod.QUARTER])
@pytest.mark.parametrize("comparison", LimitComparison)
@pytest.mark.parametrize("split", FACTS["mixed_work_in_job"].domain())
@pytest.mark.parametrize("setting", ["private_home_domestic", UNKNOWN])
def test_a_limit_on_one_kind_of_work_in_a_mixed_job(
    period, comparison, split, setting
):
    """If the kind isn't recorded for all the work of a mixed job, any part
    of the amount can pay for it."""
    limit = replace(_limit(period, comparison, 3), work=DOMESTIC_WORK)
    any_part = split != "one_kind" and setting is UNKNOWN
    for amount in range(16):
        finding = pay_limit_finding(
            limit,
            _component(
                amount_cents=amount,
                facts={"mixed_work_in_job": split, "work_setting": setting},
            ),
        )
        possible = [
            compare_annual_pay(limit, pay)
            for pay in (range(amount + 1) if any_part else [amount])
        ]
        if len({each.answer for each in possible}) == 1:
            assert finding == possible[-1]
        else:
            assert finding.answer is LimitAnswer.NOT_SETTLED
            assert finding.code is ReasonCode.MIXED_WORK
            assert finding.covered_in_any_case_cents == 0


def test_an_unrecorded_form_of_pay_is_a_missing_fact():
    limit = pay_limit(REGISTRY, "domestic_cash_annual", 2020)
    small = _component(income_year=2020, amount_cents=100_00, facts={})
    assert pay_limit_finding(limit, small).answer is LimitAnswer.NO_PERIOD
    large = _component(income_year=2020, amount_cents=9_000_00, facts={})
    finding = pay_limit_finding(limit, large)
    assert finding.answer is LimitAnswer.NOT_SETTLED
    assert finding.code is ReasonCode.FACT_MISSING


def test_a_catch_share_never_shows_the_extra_cash():
    """The pay caps the extra cash of every trip, and shows no more."""
    limit = pay_limit(REGISTRY, "fishing_additional_cash_per_trip", 2000)
    for amount, answer in (
        (100_00, LimitAnswer.EVERY_PERIOD),
        (100_01, LimitAnswer.NOT_SETTLED),
    ):
        component = _component(income_year=2000, amount_cents=amount)
        finding = pay_limit_finding(limit, component)
        assert finding.answer is answer
        assert finding.covered_in_any_case_cents == 0


def test_a_limit_for_the_wrong_year_or_type_is_an_error():
    limit = pay_limit(REGISTRY, "domestic_cash_quarterly", 1975)
    with pytest.raises(PayLimitError, match="1975"):
        pay_limit_finding(limit, _component(income_year=1976))
    with pytest.raises(PayLimitError, match="wages"):
        pay_limit_finding(
            limit,
            _component(remuneration_type=RemunerationType.SELF_EMPLOYMENT),
        )


@pytest.mark.parametrize(
    ("threshold_id", "fact", "year", "short", "enough"),
    [
        (
            "agricultural_time_days",
            "days_of_agricultural_work",
            1987,
            19,
            20,
        ),
        (
            "agricultural_employer_payroll",
            "farm_employer_payroll_cents",
            1988,
            2_499_99,
            2_500_00,
        ),
    ],
)
def test_the_farm_alternatives(threshold_id, fact, year, short, enough):
    """Days are days and payroll is dollars, as each record says."""

    def meets(value):
        component = _component(income_year=year, facts={fact: value})
        return recorded_fact_meets(REGISTRY, threshold_id, component)

    assert meets(short) is Truth.FALSE
    assert meets(enough) is Truth.TRUE
    assert meets(UNKNOWN) is Truth.UNKNOWN


def test_the_farm_alternatives_have_their_own_years():
    """The day count ended with 1987 and the payroll test began in 1988."""
    for threshold_id, year in (
        ("agricultural_time_days", 1988),
        ("agricultural_employer_payroll", 1987),
    ):
        with pytest.raises(ThresholdUnavailableError):
            recorded_fact_meets(
                REGISTRY, threshold_id, _component(income_year=year)
            )


def test_a_pay_limit_is_not_a_recorded_fact():
    with pytest.raises(PayLimitError):
        recorded_fact_meets(REGISTRY, "domestic_cash_annual", _component())
    changed = _with_record("agricultural_time_days", unit="dollars")
    with pytest.raises(PayLimitError, match="has changed"):
        recorded_fact_meets(changed, "agricultural_time_days", _component())
