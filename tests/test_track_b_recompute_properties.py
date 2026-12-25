"""R3 invariants and differentials over invented Hypothesis histories."""

import itertools
import math
import random
from collections import OrderedDict
from dataclasses import replace
from decimal import Decimal
from fractions import Fraction as F
from types import MappingProxyType
from unittest.mock import patch

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from populace_dynamics.ss import benefits as oracle
from populace_dynamics.ss.statutory_aime import (
    aime_with_computation_years,
    benefit_computation_years,
)
from populace_dynamics.track_b import recompute as r
from populace_dynamics.track_b.gross_benefits import (
    FamilyConfigurationUnsupported,
    FamilyTargetBlocked,
    InvalidFamilyInput,
    YearMonth,
    count_family_outcomes,
    increase_by_colas,
)
from tests.test_track_b_recompute import (
    HISTORICAL_COLAS,
    PARAMS,
    annual,
    basis,
    death_annual,
    early_worker,
    explicit_early_zeros,
)


@settings(deadline=None)
@given(st.integers(0, 100_000), st.integers(1983, 2026))
def test_exact_pia_matches_float_oracle_to_one_nanodollar(aime, year):
    """Same bends/factors, tolerance1e-9 for float representation only."""
    bends = r.eligibility_bend_points(year, PARAMS)
    assert bends == tuple(int(v) for v in PARAMS.bend_points(year))
    assert (
        abs(float(r.exact_pia(aime, bends)) - oracle.pia(aime, year, PARAMS))
        <= 1e-9
    )


@settings(deadline=None)
@given(
    st.lists(st.integers(0, 100_000), min_size=3, max_size=3),
    st.integers(2, 3),
)
def test_complete_integer_aime_matches_reused_statutory_oracle(values, count):
    original = basis(computation_years=count)
    history = explicit_early_zeros(
        dict(zip(range(2018, 2021), values, strict=True))
    )
    assert r.earnings_aime(
        history, original, 2020, PARAMS
    ) == aime_with_computation_years(
        history, count, PARAMS, indexing_year=2018
    )


@settings(deadline=None)
@given(st.integers(1983, 2026))
def test_frozen_ordinary_year_count_matches_original_statutory_count(year):
    assert max(2, min(35, year - 1956)) == benefit_computation_years(year - 62)


@settings(max_examples=50, deadline=None)
@given(
    st.integers(1983, 2020),
    st.integers(0, 100_000),
    st.integers(0, 100_000),
    st.integers(0, 100_000),
    st.integers(1, 100_000),
)
def test_original_index_count_and_caps_against_independent_fraction_reference(
    year, early, later1, later2, cap
):
    from tests.track_b_gross_benefit_support import ssa_params

    params = ssa_params(wage_base={year: cap for year in range(1951, 2021)})
    count = max(2, min(35, year - 1956))
    original = basis(
        eligibility_year=year,
        indexing_year=year - 2,
        computation_years=count,
        bend_points=r.eligibility_bend_points(year, params),
        entitlement_month=YearMonth(year, 6),
    )
    history = {base_year: 0 for base_year in range(1951, 2021)}
    history.update({1951: early, 2019: later1, 2020: later2})
    early_indexed = (
        min(early, cap)
        * F(str(params.nawi[year - 2]))
        / F(str(params.nawi[1951]))
    )
    expected = math.floor(
        (early_indexed + min(later1, cap) + min(later2, cap)) / (12 * count)
    )
    assert r.earnings_aime(history, original, 2020, params) == expected
    changed_future_nawi = replace(params, nawi=params.nawi | {2019: 1_000_000})
    assert (
        r.earnings_aime(history, original, 2020, changed_future_nawi)
        == expected
    )


@settings(deadline=None)
@given(st.integers(0, 50_000), st.integers(0, 50_000), st.integers(0, 50_000))
def test_ordinary_recomputed_pia_never_decreases(old_dimes, first, second):
    result = annual(
        history={2018: first, 2019: second, 2020: first + second},
        eligibility_pia_of_record=F(old_dimes, 10),
    )
    assert result.decision.pia_in_force >= result.decision.pia_of_record
    assert result.eligibility_pia_in_force >= F(old_dimes, 10)


@settings(deadline=None)
@given(
    st.lists(st.integers(0, 100_000), min_size=6, max_size=6),
    st.integers(0, 20),
)
def test_annual_fold_is_non_decreasing_and_matches_individual_steps(
    values, cola
):
    history = explicit_early_zeros(
        dict(zip(range(2018, 2024), values, strict=True))
    )
    results = r.recompute_sequence(
        basis(),
        history,
        [2020, 2021, 2022, 2023],
        0,
        PARAMS,
        {year: cola for year in range(2020, 2024)},
    )
    pia = 0
    last_current = 0
    for year, result in zip(range(2020, 2024), results, strict=True):
        independent = r.annual_recomputation(
            basis(),
            history,
            year,
            pia,
            PARAMS,
            {y: cola for y in range(2020, 2024)},
        )
        assert result == independent
        assert result.eligibility_pia_in_force >= pia
        assert result.decision.pia_in_force >= last_current
        pia = result.eligibility_pia_in_force
        last_current = result.decision.pia_in_force


@settings(deadline=None)
@given(
    st.lists(st.integers(0, 100_000), min_size=3, max_size=3),
    st.integers(0, 10_000_000),
    st.integers(0, 10_000_000),
)
def test_later_earnings_never_change_earlier_results(values, later1, later2):
    prefix = dict(zip(range(2018, 2021), values, strict=True))
    first = annual(history=prefix | {2021: later1, 2022: later2})
    second = annual(history=prefix | {2021: later2, 2022: r.UNAVAILABLE})
    assert first == second


@settings(deadline=None)
@given(
    st.integers(2018, 2020),
    st.lists(st.integers(0, 100_000), min_size=3, max_size=3),
    st.booleans(),
)
def test_unavailable_year_never_becomes_zero(year, values, omit):
    history = explicit_early_zeros(
        dict(zip(range(2018, 2021), values, strict=True))
    )
    if omit:
        del history[year]
    else:
        history[year] = r.UNAVAILABLE
    with pytest.raises(InvalidFamilyInput, match=str(year)):
        annual(history=history)


@settings(deadline=None)
@given(st.integers(1951, 2020), st.booleans())
def test_every_statutory_base_year_requires_explicit_availability(year, omit):
    history = {base_year: 0 for base_year in range(1951, 2021)}
    if omit:
        del history[year]
    else:
        history[year] = r.UNAVAILABLE
    with pytest.raises(InvalidFamilyInput, match=str(year)):
        r.annual_recomputation(basis(), history, 2020, 0, PARAMS, {2020: 0})


@settings(deadline=None)
@given(
    st.lists(st.integers(0, 100_000), min_size=3, max_size=3),
    st.integers(1, 100_000),
)
def test_aime_caps_each_year_before_selection(values, cap):
    from tests.track_b_gross_benefit_support import ssa_params

    params = ssa_params(wage_base={year: cap for year in range(1951, 2021)})
    history = explicit_early_zeros(
        dict(zip(range(2018, 2021), values, strict=True))
    )
    capped = {year: min(value, cap) for year, value in history.items()}
    assert r.earnings_aime(history, basis(), 2020, params) == r.earnings_aime(
        capped, basis(), 2020, params
    )


@settings(deadline=None)
@given(st.integers(0, 100_000), st.integers(0, 100_000))
def test_pia_is_dime_multiple_monotone_and_nonnegative(aime, increment):
    first = r.exact_pia(aime, basis().bend_points)
    second = r.exact_pia(aime + increment, basis().bend_points)
    assert (first * 10).denominator == 1
    assert (second * 10).denominator == 1
    assert 0 <= first <= second


@settings(deadline=None)
@given(st.integers(0, 20_000), st.integers(0, 20_000), st.booleans())
def test_dollar_rule_exact_equivalence(old, candidate, earnings):
    decision = r.recomputation_decision(
        F(old, 10), F(candidate, 10), has_earnings=earnings
    )
    assert decision.applied == (earnings and candidate - old >= 10)
    assert decision.pia_in_force == F(
        candidate if decision.applied else old, 10
    )


@settings(deadline=None)
@given(st.lists(st.integers(0, 100_000), min_size=3, max_size=3))
def test_earnings_mapping_order_independent_and_deterministic(values):
    items = list(zip(range(2018, 2021), values, strict=True))
    forward = annual(history=dict(items))
    backward = annual(history=dict(reversed(items)))
    assert forward == backward == annual(history=dict(items))


@settings(deadline=None)
@given(
    st.lists(st.sampled_from(list(r.RecomputationCondition))),
    st.lists(st.integers(0, 100_000), min_size=3, max_size=3),
)
def test_collection_conditions_preserve_repeated_results_and_outcomes(
    conditions, values
):
    original = basis(conditions=list(conditions))
    history = dict(zip(range(2018, 2021), values, strict=True))
    outcomes = [
        r.evaluate_recomputation(
            key, 1, lambda: annual(basis=original, history=history)
        )
        for key in ("first", "second")
    ]
    first, second = outcomes
    assert original.conditions == frozenset(conditions)
    assert isinstance(original.conditions, frozenset)
    assert first.supported == second.supported == (not conditions)
    assert first.result == second.result
    counts = count_family_outcomes(outcomes)
    assert (counts.rows, counts.weight) == (2, 2)
    assert (
        counts.unsupported_rows
        == counts.unsupported_weight
        == (2 if conditions else 0)
    )
    if conditions:
        assert first.unsupported.reason == second.unsupported.reason


@settings(deadline=None)
@given(
    st.sampled_from(
        [f for f in r.PIAFormula if f is not r.PIAFormula.AIME]
        + list(r.RecomputationCondition)
        + ["pre1983", "death_before_fra"]
    ),
    st.lists(st.integers(0, 100_000), min_size=5, max_size=5),
    st.booleans(),
    st.integers(1, 3),
)
def test_all_coverage_refusals_precede_ordinary_arithmetic(
    refusal, values, sequence, year_count
):
    original = basis()
    options = {}
    last_year = 2019 + year_count
    if isinstance(refusal, r.PIAFormula):
        original = basis(formula=refusal)
    elif isinstance(refusal, r.RecomputationCondition):
        original = basis(conditions=list([refusal]))
    elif refusal == "pre1983":
        original = basis(
            eligibility_year=1979,
            indexing_year=1977,
            computation_years=23,
            bend_points=(180, 1085),
            entitlement_month=YearMonth(1979, 6),
        )
    else:
        options = {
            "death_month": YearMonth(last_year, 11),
            "fra_month": YearMonth(2025, 2),
        }
    history = explicit_early_zeros(
        dict(zip(range(2018, 2023), values, strict=True))
    )
    colas = {
        year: 0 for year in range(original.eligibility_year, last_year + 1)
    }
    with (
        patch.object(
            r, "_aime_from_prefix", wraps=r._aime_from_prefix
        ) as adapter,
        patch.object(
            r,
            "aime_with_computation_years",
            wraps=r.aime_with_computation_years,
        ) as aime,
        patch.object(
            r, "_exact_pia_validated", wraps=r._exact_pia_validated
        ) as pia,
    ):
        with pytest.raises(FamilyConfigurationUnsupported):
            if sequence:
                r.recompute_sequence(
                    original,
                    history,
                    list(range(2020, last_year + 1)),
                    0,
                    PARAMS,
                    colas,
                    **options,
                )
            else:
                r.annual_recomputation(
                    original, history, last_year, 0, PARAMS, colas, **options
                )
        assert (adapter.call_count, aime.call_count, pia.call_count) == (
            0,
            0,
            0,
        )


@settings(deadline=None)
@given(
    st.integers(1951, 2018),
    st.booleans(),
    st.sampled_from(["nawi", "wage_base"]),
    st.booleans(),
)
def test_invalid_required_parameters_precede_refusal_without_arithmetic(
    year, missing, parameter, sequence
):
    original = basis(formula=r.PIAFormula.AMW)
    if parameter == "nawi":
        values = PARAMS.nawi.copy()
        if missing:
            del values[year]
        else:
            values[year] = 0
        params = replace(PARAMS, nawi=values)
    else:
        params = replace(
            PARAMS,
            wage_base={} if missing else {1951: 1_000_000, 2021: 0},
        )
    history = {base_year: 0 for base_year in range(1951, 2022)}
    with (
        patch.object(
            r, "_aime_from_prefix", wraps=r._aime_from_prefix
        ) as adapter,
        patch.object(
            r, "_exact_pia_validated", wraps=r._exact_pia_validated
        ) as pia,
    ):
        with pytest.raises(InvalidFamilyInput):
            if sequence:
                r.recompute_sequence(
                    original,
                    history,
                    [2020, 2021],
                    0,
                    params,
                    {2020: 0, 2021: 0},
                )
            else:
                r.annual_recomputation(
                    original, history, 2021, 0, params, {2020: 0, 2021: 0}
                )
        assert (adapter.call_count, pia.call_count) == (0, 0)


@settings(deadline=None)
@given(st.integers(2, 34), st.integers(2020, 2024))
def test_invalid_original_count_precedes_sequence_death_refusal(count, year):
    with pytest.raises(InvalidFamilyInput, match="computation count"):
        r.recompute_sequence(
            basis(computation_years=count),
            {base_year: 0 for base_year in range(1951, year + 1)},
            list(range(2020, year + 1)),
            0,
            PARAMS,
            {cola_year: 0 for cola_year in range(2020, year + 1)},
            death_month=YearMonth(year, 11),
            fra_month=YearMonth(2025, 2),
        )


@settings(deadline=None)
@given(st.integers(1, 100), st.integers(1, 100))
def test_refusals_retained_in_weighted_denominator(
    supported_weight, refused_weight
):
    supported = r.evaluate_recomputation("yes", supported_weight, annual)
    refused = r.evaluate_recomputation(
        "no",
        refused_weight,
        lambda: annual(basis=replace(basis(), formula=r.PIAFormula.OLD_START)),
    )
    counts = count_family_outcomes([supported, refused])
    assert counts.rows == 2
    assert counts.weight == supported_weight + refused_weight
    assert counts.supported_weight_share == F(
        supported_weight, supported_weight + refused_weight
    )
    with pytest.raises(FamilyTargetBlocked):
        r.weighted_recomputed_pia([supported, refused])


@settings(deadline=None)
@given(
    st.sampled_from(list(r.PIAFormula)[1:]),
    st.sampled_from([r.UNAVAILABLE, -1, "bad"]),
)
def test_input_error_is_never_classified_as_coverage(formula, bad):
    with pytest.raises(InvalidFamilyInput):
        r.evaluate_recomputation(
            "invalid",
            1,
            lambda: annual(
                basis=replace(basis(), formula=formula),
                history={2018: bad, 2019: 0, 2020: 0},
            ),
        )


@settings(max_examples=40, deadline=None)
@given(st.integers(7, 11), st.integers(0, 99))
def test_death_effective_month_excludes_later_cola(month, later_cola):
    result = death_annual(month, later_cola)
    assert result.effective_month == YearMonth(2026, month)
    assert result.decision.candidate_pia == 270


def _colas_paid_in(eligibility_year, month, colas):
    """RS 00601.122 A and B, read month by month.

    A payment in ``month`` carries each December COLA from the eligibility
    year on. SSA paid December 1999's at 2.4% through June 2001 and at the
    corrected 2.5% from July 2001, and only to eligibility years before
    2000. Any rate other than the corrected 2.5% stands.
    """
    last = month.year - (month.month != 12)
    paid = []
    for december in range(eligibility_year, last + 1):
        rate = colas[december]
        if (
            december == 1999
            and rate == F("2.5")
            and YearMonth(1999, 12) <= month <= YearMonth(2001, 6)
        ):
            rate = F("2.4")
        paid.append(rate)
    return paid


# Eligibility years 1983, the first R3 supports, through 2001, with every
# month of 1998 through 2002.
_COHORT_MONTHS = [
    (eligibility_year, YearMonth(year, month))
    for eligibility_year in range(1983, 2002)
    for year in range(1998, 2003)
    for month in range(1, 13)
]


@pytest.mark.parametrize("other_rate", ["1.3", "2.5"])
def test_every_cohort_and_month_takes_the_colas_ssa_paid(other_rate):
    """Every cohort and month, against the month-by-month reading above.

    Each other December has the same invented rate, 1.3% or 2.5%. December
    1999's rates include two that differ from 2.5% by 10**-17, which a
    float, a tolerance or rounding would take for 2.5%.
    """
    for rate_1999 in (
        "0",
        "2.4",
        "2.45",
        "2.49999999999999999",
        "2.5",
        "2.50000000000000001",
        "2.51",
        "3",
    ):
        colas = dict.fromkeys(range(1983, 2003), F(other_rate))
        colas[1999] = F(rate_1999)
        for cohort, month in _COHORT_MONTHS:
            carried = r._colas(colas, cohort, month)
            paid = r._colas_as_paid(carried, cohort, month)
            expected = tuple(_colas_paid_in(cohort, month, colas))
            assert paid == expected, (rate_1999, cohort, month)


def _even_years_first(history):
    """The same history, listing its even years and then its odd years."""
    return dict(sorted(history.items(), key=lambda item: item[0] % 2))


def _with_1996_to_1999_in_every_order(history):
    """The same history once for each of the 24 orders of 1996 to 1999.

    Every other year takes its calendar place, and 1996 to 1999 fill their
    four places in each order in turn: 1997, 1998, 1999, 1996 and 1996,
    1999, 1998, 1997 among them. The history must hold all four years.
    """
    late = (1996, 1997, 1998, 1999)
    years = sorted(history)
    places = [index for index, year in enumerate(years) if year in late]
    assert len(places) == len(late)
    for order in itertools.permutations(late):
        listed = years.copy()
        for place, year in zip(places, order, strict=True):
            listed[place] = year
        yield {year: history[year] for year in listed}


_DRAWN_RATES = [F(hundredths, 100) for hundredths in range(1501)]


def _written(rate, draw):
    """``rate`` written as one of the exact types the function takes."""
    if rate is r.UNAVAILABLE:
        return rate
    decimal = Decimal(rate.numerator) / Decimal(rate.denominator)
    forms = [rate, decimal, str(decimal)]
    if rate.denominator == 1:
        forms.append(rate.numerator)
    return draw.choice(forms)


def _drawn_history(draw):
    """A random history in two listings, its cohort and month, the rates.

    The docstring of the test below says what it draws.
    """
    cohort = draw.randint(1983, 2030)
    month = YearMonth(draw.randint(cohort - 2, 2036), draw.randint(1, 12))
    carried = range(cohort, month.year - (month.month != 12) + 1)
    pool = draw.sample(_DRAWN_RATES, draw.randint(1, 8))
    needed = [draw.choice(pool) for _ in carried]
    span = range(1975, 2037)
    kept = draw.sample(
        [year for year in span if year not in carried],
        draw.randint(0, len(span) - len(carried)),
    )
    far = {draw.randint(1, 9999) for _ in range(draw.randint(0, 3))}
    kept += sorted(far.difference(span))
    history = dict(zip(carried, needed, strict=True))
    for year in kept:
        history[year] = draw.choice(
            (F(0), draw.choice(needed or pool), draw.choice(_DRAWN_RATES))
        )
    for year in draw.sample(kept, draw.randint(0, len(kept))):
        history[year] = r.UNAVAILABLE
    order = list(history)
    draw.shuffle(order)
    listed = {year: _written(history[year], draw) for year in order}
    kind = draw.choice((dict, OrderedDict, MappingProxyType))
    backwards = dict(reversed(listed.items()))
    return kind(listed), kind(backwards), cohort, month, tuple(needed)


def test_a_payment_needs_the_rates_of_the_decembers_it_carries():
    """Every cohort and month, each December's rate missing in turn.

    A payment carries the December COLAs from the eligibility year to the
    last December on or before its month. If one of those rates is absent
    or marked unavailable, December 1999's included, the function reports
    an input error that names it. Any other December's rate may be absent
    or marked unavailable. The function returns the rates it needs in
    calendar order, whatever order the history lists them in: reversed,
    the even years first, or calendar order with 1996 to 1999 in each of
    their 24 orders. It does so too for a history written in one type
    throughout, Decimals, strings or ints, reversed and with its even
    years first.

    For eligibility from 1996 and a last December no later than 2000, a
    history of 1996 to 2000 alone gives the same rates in each of its 120
    orders. So does each of the 720 orders of that history with one
    December added that the payment doesn't carry: 2002's rate, which
    leaves 2001 out; 2001's marked unavailable; or 2002's marked
    unavailable. So does a history of any of the Decembers from 1996 to
    1999 alone, in each of its orders, for every payment from December 1996
    to November 2000 that carries at least one December and only those.
    Try those orders with both invented rates and the historical 1.3%
    for 1998 and 2.5% for 1999.

    The test also draws 10,000 histories from a random generator seeded
    at 634. For each, it picks an eligibility year from 1983 to 2030 and a
    payment month from two years before it to December 2036, so a payment
    carries from no December to 54 of them. It picks one to eight rates
    from 0% to 15% in steps of 0.01%, a range that takes in the 14.3% of
    20 CFR 404.284's first example, and draws each carried December's
    rate from those, so carried rates often repeat, as December 1983's,
    1984's and 2000's 3.5% do. It keeps a random number of the other
    Decembers from 1975 to 2036, and up to three years from 1 to 9999
    outside that span, so the gaps vary in number and size. It gives each
    a rate of 0%, one of the carried rates (one of the picked rates if it
    carries none), or any rate in that range, and marks a random number
    of them unavailable, from none to all. It
    lists the history in a random order and reversed, as a dict, an
    OrderedDict or a read-only mapping, and writes each rate as a
    Fraction, a Decimal, a string or, for a whole percentage, an int. Both
    listings must give the carried rates in calendar order, and none for
    a month whose payment carries no December.

    Outside the random draws each December has a distinct rate, so a
    wrong order shows.
    """
    colas = {year: F(year - 1980, 10) for year in range(1983, 2003)}
    backwards = dict(reversed(colas.items()))
    interleaved = _even_years_first(colas)
    tenths = {year: Decimal(year - 1980) / 10 for year in colas}
    # Each history uses one type. Integer histories use ten times the rates
    # in colas.
    one_type = [
        (order(written), scale)
        for written, scale in (
            (tenths, 1),
            ({year: str(rate) for year, rate in tenths.items()}, 1),
            ({year: year - 1980 for year in colas}, 10),
        )
        for order in (
            _even_years_first,
            lambda rates: dict(reversed(rates.items())),
        )
    ]
    late_orders = list(_with_1996_to_1999_in_every_order(colas))
    for cohort, month in _COHORT_MONTHS:
        last = month.year - (month.month != 12)
        needed = tuple(colas[year] for year in range(cohort, last + 1))
        assert r._colas(colas, cohort, month) == needed
        assert r._colas(backwards, cohort, month) == needed
        assert r._colas(interleaved, cohort, month) == needed
        for listed, scale in one_type:
            expected = tuple(rate * scale for rate in needed)
            assert r._colas(listed, cohort, month) == expected, listed
        for listed in late_orders:
            assert r._colas(listed, cohort, month) == needed, tuple(listed)
        for missing in colas:
            absent = {year: colas[year] for year in colas if year != missing}
            for history in (absent, absent | {missing: r.UNAVAILABLE}):
                if not cohort <= missing <= last:
                    assert r._colas(history, cohort, month) == needed
                    continue
                with pytest.raises(
                    InvalidFamilyInput, match=f"December {missing}$"
                ):
                    r._colas(history, cohort, month)
    short = {year: colas[year] for year in range(1996, 2001)}
    cases = []
    for cohort, month in _COHORT_MONTHS:
        last = month.year - (month.month != 12)
        if cohort >= 1996 and last <= 2000:
            needed = tuple(short[year] for year in range(cohort, last + 1))
            cases.append((cohort, month, needed))
    for history in (
        short,
        short | {2002: colas[2002]},
        short | {2001: r.UNAVAILABLE},
        short | {2002: r.UNAVAILABLE},
    ):
        for order in itertools.permutations(history):
            listed = {year: history[year] for year in order}
            for cohort, month, needed in cases:
                assert r._colas(listed, cohort, month) == needed, order
    late = [
        (tuple(range(cohort, last + 1)), YearMonth(year, month))
        for last in range(1996, 2000)
        for cohort in range(1996, last + 1)
        for year, month in [(last, 12)] + [(last + 1, m) for m in range(1, 12)]
    ]
    corrected = colas | {1998: F("1.3"), 1999: F("2.5")}
    for size in range(1, 5):
        for order in itertools.permutations(range(1996, 2000), size):
            covered = [case for case in late if set(case[0]) <= set(order)]
            assert covered, order
            for rates in (colas, corrected):
                listed = {year: rates[year] for year in order}
                for carried, month in covered:
                    needed = tuple(rates[year] for year in carried)
                    assert r._colas(listed, carried[0], month) == needed, order
    draw = random.Random(634)
    for _ in range(10_000):
        listed, backwards, cohort, month, needed = _drawn_history(draw)
        for each in (listed, backwards):
            assert r._colas(each, cohort, month) == needed, tuple(each)


def test_january_2000_recomputation_with_only_two_december_rates():
    """At or after the 1996 index year, earnings enter at face value.

    $44,100 / 420 = $105 AIME. Another $420 raises it to $106. Both fall
    below 1998's $477 and $2,875 bends, so 90% gives $94.50 and $95.40.
    Truncate after 1.3% and again after 2.4% (1999's 2.5% as paid then).
    $94.50 -> $95.70 -> $97.90 and $95.40 -> $96.60 -> $98.90.
    """
    original, history = early_worker(1998, 1996, 1997)
    history.update({1996: 22_050, 1997: 22_050, 1999: 420})
    rates = {1998: F("1.3"), 1999: F("2.5")}
    for listed in (rates, dict(reversed(rates.items()))):
        result = r.annual_recomputation(
            original, history, 1999, F("94.50"), PARAMS, listed
        )
        assert result.effective_month == YearMonth(2000, 1)
        assert result.aime == 106
        assert result.candidate_eligibility_pia == F("95.40")
        assert result.decision.pia_of_record == F("97.90")
        assert result.decision.candidate_pia == F("98.90")
        assert result.decision.applied


@settings(deadline=None)
@given(
    st.integers(1996, 2001),
    st.integers(1996, 2002),
    st.integers(0, 3_000),
    st.integers(900, 1_200),
    st.sampled_from(["1.3", "2.5"]),
    st.sampled_from(["0", "2.4", "2.45", "2.5", "2.51", "3"]),
    st.sampled_from(["2.5", "3.5"]),
    st.one_of(st.none(), st.integers(1, 12)),
)
@example(1996, 1999, 420, 1008, "1.3", "2.5", "3.5", 12)
@example(1996, 1999, 420, 1008, "1.3", "2.5", "3.5", 11)
@example(1999, 2000, 1, 1071, "1.3", "2.5", "3.5", None)
@example(1999, 2000, 1, 1071, "1.3", "2.51", "3.5", None)
@example(1999, 2000, 420, 909, "1.3", "2.5", "2.5", None)
@example(1999, 2000, 1, 1071, "1.3", "0", "3.5", None)
@example(1996, 1999, 1, 914, "2.5", "2.5", "3.5", None)
@example(1997, 2001, 4200, 882, "1.3", "2.5", "3.5", 6)
@example(1997, 2001, 4200, 882, "1.3", "2.5", "3.5", 7)
@example(2000, 2000, 420, 1071, "1.3", "2.5", "2.5", None)
@example(1996, 2000, 420, 1008, "1.3", "2.5", "3.5", 12)
@example(1999, 1999, 420, 1080, "1.3", "2.45", "3.5", None)
def test_the_dollar_test_takes_the_colas_paid_in_the_effective_month(
    eligibility_year,
    year,
    earnings,
    old_dimes,
    rate_1998,
    rate_1999,
    rate_2000,
    death,
):
    """The $1 test applies the COLAs paid in the effective month.

    Invented workers born 2 January of the eligibility year less 62, with
    $4,000 a year for nine years and pay in one later year: $0 to $3,000
    when generated, and $4,200 in the two June and July 2001 examples. The
    property sets a death month in that year, which makes it effective,
    only when the year falls at least three after eligibility. So it sets
    death months only for workers eligible in 1996 to 1999 (births 1934 to
    1937), whose FRA is age 65: January of the eligibility year plus 3.

    December 1998's rate is the historical 1.3% or an invented 2.5%, and
    December 2000's 3.5% or an invented 2.5%, so the function must find
    December 1999's rate by its year, not by its value. The function keeps
    a December 1999 rate of 0%, and one of 2.45%, which rounding up to one
    decimal would turn into 2.5%.

    The property then leaves out, or marks unavailable, the rate of one
    December at a time, from the year before eligibility through 2003. The
    function reports an input error for a December the payment carries, and
    returns the same result for any other. It returns the same result for
    the history reversed, with its even years first, and in calendar order
    with 1996 to 1999 in each of their 24 orders. It returns it too for a
    history that leaves out December 1990's rate and marks December 1985's
    unavailable, Decembers before any eligibility year here, in each of
    those 24 orders and each of them reversed. Where the payment carries
    no December after 1999, it returns it for a history of 1996 to 1999
    alone, in each of its 24 orders.
    """
    year = max(year, eligibility_year)
    if death is not None and year < eligibility_year + 3:
        death = None
    original, history = early_worker(
        eligibility_year, eligibility_year - 10, eligibility_year - 2
    )
    history.update({2002: 0, year: earnings})
    colas = HISTORICAL_COLAS | {
        1998: F(rate_1998),
        1999: F(rate_1999),
        2000: F(rate_2000),
    }
    old = F(old_dimes, 10)
    death_kwargs = (
        {}
        if death is None
        else {
            "death_month": YearMonth(year, death),
            "fra_month": YearMonth(eligibility_year + 3, 1),
        }
    )

    def recompute(rates):
        return r.annual_recomputation(
            original, history, year, old, PARAMS, rates, **death_kwargs
        )

    result = recompute(colas)
    month = YearMonth(year, death) if death else YearMonth(year + 1, 1)
    assert result.effective_month == month
    paid = _colas_paid_in(eligibility_year, month, colas)
    tested = (
        increase_by_colas(old, paid),
        increase_by_colas(result.candidate_eligibility_pia, paid),
    )
    decision = result.decision
    assert (decision.pia_of_record, decision.candidate_pia) == tested
    assert decision.applied == (earnings > 0 and tested[1] - tested[0] >= 1)
    assert result.eligibility_pia_in_force == (
        result.candidate_eligibility_pia if decision.applied else old
    )
    assert recompute(dict(reversed(colas.items()))) == result
    assert recompute(_even_years_first(colas)) == result
    for listed in _with_1996_to_1999_in_every_order(colas):
        assert recompute(listed) == result
    gapped = {key: colas[key] for key in colas if key != 1990}
    gapped[1985] = r.UNAVAILABLE
    for listed in _with_1996_to_1999_in_every_order(gapped):
        assert recompute(listed) == result
        assert recompute(dict(reversed(listed.items()))) == result
    last = month.year - (month.month != 12)
    if last <= 1999:
        short = {key: colas[key] for key in range(1996, 2000)}
        for listed in _with_1996_to_1999_in_every_order(short):
            assert recompute(listed) == result, tuple(listed)
    for missing in range(eligibility_year - 1, 2004):
        absent = {key: colas[key] for key in colas if key != missing}
        for rates in (absent, absent | {missing: r.UNAVAILABLE}):
            if not eligibility_year <= missing <= last:
                assert recompute(rates) == result
                continue
            with pytest.raises(
                InvalidFamilyInput, match=f"December {missing}$"
            ):
                recompute(rates)
