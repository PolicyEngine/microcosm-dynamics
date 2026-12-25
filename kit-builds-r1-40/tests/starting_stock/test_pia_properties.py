"""Hypothesis tests of the starting-stock invariants, and a differential test.

Each test states one invariant from ``populace_dynamics.starting_stock``'s
docstring. Every input is generated or invented; none stands for any
year's law or data. Hypothesis stays light: at most 100 examples, no
deadline, and no explain phase.
"""

from __future__ import annotations

import hashlib
import math
from bisect import bisect_right
from collections import Counter
from dataclasses import replace
from fractions import Fraction
from itertools import accumulate

import pytest
from hypothesis import Phase, assume, example, given, settings
from hypothesis import strategies as st

from populace_dynamics import claiming
from populace_dynamics.starting_stock import (
    CLAIM_OUTCOMES,
    AwardCounts,
    benefit_from_pia,
    claim_age_posterior,
    cola_factor,
    disabled_worker_claim_factor,
    draw_claim_age,
    infer_pia,
    retired_worker_claim_factor,
    rounding_bound,
    single_year_age,
)
from populace_dynamics.starting_stock.pia import MAX_AMOUNT, MIN_AMOUNT

_PHASES = (
    Phase.explicit,
    Phase.reuse,
    Phase.generate,
    Phase.target,
    Phase.shrink,
)
LIGHT = settings(max_examples=100, deadline=None, phases=_PHASES)
LIGHTER = settings(max_examples=20, deadline=None, phases=_PHASES)

#: Relative precision of a multiply-then-divide round trip, with room.
ROUND_TRIP_RTOL = 1e-12


@st.composite
def cola_paths(draw, *, rates=None, min_years=0, max_years=40):
    """A COLA path: the rates and the years they cover."""
    rate = (
        rates
        if rates is not None
        else st.floats(min_value=-0.05, max_value=0.25, allow_nan=False)
    )
    eligibility = draw(st.integers(min_value=1975, max_value=2045))
    years = draw(st.integers(min_value=min_years, max_value=max_years))
    path = {eligibility + i: draw(rate) for i in range(years)}
    return {
        "cola_rates": path,
        "eligibility_year": eligibility,
        "payment_year": eligibility + years,
    }


#: Positive claim factors, from far below to far above a real one.
claim_factors = st.floats(min_value=1e-3, max_value=10.0, allow_nan=False)
#: PIAs of zero or more, at magnitudes where relative precision holds.
pias = st.one_of(
    st.just(0.0),
    st.floats(min_value=MIN_AMOUNT, max_value=MAX_AMOUNT, allow_nan=False),
)
#: Benefits of zero or more, including negative zero.
benefits = st.one_of(
    st.just(0.0),
    st.just(-0.0),
    st.floats(min_value=MIN_AMOUNT, max_value=MAX_AMOUNT, allow_nan=False),
)


@st.composite
def retired_claim_factors(draw, params):
    """A claim factor from the INVENTED schedule, at 62 to 70."""
    months = draw(st.integers(min_value=62 * 12, max_value=70 * 12))
    birth_year = draw(st.integers(min_value=1940, max_value=1995))
    return retired_worker_claim_factor(months, birth_year, params)


@st.composite
def award_count_tables(draw):
    """Invented award counts that vary with sex and entitlement year."""
    base = draw(
        st.lists(
            st.floats(min_value=0.0, max_value=100.0, allow_nan=False),
            min_size=13,
            max_size=13,
        )
    )
    tilt = draw(
        st.lists(
            st.floats(min_value=0.0, max_value=2.0, allow_nan=False),
            min_size=13,
            max_size=13,
        )
    )

    def lookup(sex, year):
        lean = 1.0 if sex == "female" else 0.5
        return {
            name: base[i] * (1.0 + lean * tilt[i] * ((year % 7) / 7.0))
            for i, name in enumerate(CLAIM_OUTCOMES)
        }

    return AwardCounts(lookup)


people = st.fixed_dictionaries(
    {
        "age": st.integers(min_value=62, max_value=105),
        "birth_year": st.integers(min_value=1900, max_value=1965),
        "sex": st.sampled_from(["female", "male"]),
        "fra_months": st.integers(min_value=780, max_value=804),
    }
)
seeds = st.integers(min_value=0, max_value=2**63)


def _in_domain(amount):
    return amount == 0 or MIN_AMOUNT <= amount <= MAX_AMOUNT


def _feasible_weights(person, counts):
    """The counts by outcome, with months worked out independently."""
    full, weights = person["fra_months"], {}
    for name in CLAIM_OUTCOMES:
        age = int(name[:2])
        if age > person["age"]:
            continue
        if name.endswith("before_fra") and 12 * age >= full:
            continue
        if name.endswith("at_fra") and full // 12 != age:
            continue
        if name.endswith("after_fra") and full >= 12 * age + 11:
            continue
        year = person["birth_year"] + age
        weights[name] = counts.row(person["sex"], year)[name]
    return weights


# --------------------------------------------------------------------------
# 1. The unrounded inverse is exact
# --------------------------------------------------------------------------
@LIGHT
@given(pia=pias, path=cola_paths(), claim=claim_factors)
def test_unrounded_inverse_is_exact(pia, path, claim):
    factor = cola_factor(**path) * claim
    assume(_in_domain(pia * factor) and _in_domain(pia * factor / factor))
    benefit = benefit_from_pia(
        pia, **path, claim_factor=claim, statutory_rounding=False
    )
    back = infer_pia(benefit, **path, claim_factor=claim)
    assert math.isclose(back, pia, rel_tol=ROUND_TRIP_RTOL, abs_tol=0.0)


@LIGHT
@given(benefit=benefits, path=cola_paths(), claim=claim_factors)
def test_unrounded_forward_returns_the_benefit(benefit, path, claim):
    factor = cola_factor(**path) * claim
    assume(
        _in_domain(benefit / factor) and _in_domain(benefit / factor * factor)
    )
    pia = infer_pia(benefit, **path, claim_factor=claim)
    back = benefit_from_pia(
        pia, **path, claim_factor=claim, statutory_rounding=False
    )
    assert math.isclose(back, benefit, rel_tol=ROUND_TRIP_RTOL, abs_tol=0.0)

    # The bound also applies when the original benefit is fractional.
    paid = benefit_from_pia(
        pia, **path, claim_factor=claim, statutory_rounding=True
    )
    assert abs(paid - benefit) <= rounding_bound(
        benefit, **path, claim_factor=claim
    )


# --------------------------------------------------------------------------
# 2. Rounding stays inside its bound
# --------------------------------------------------------------------------
@LIGHT
@given(data=st.data())
def test_rounding_stays_inside_its_bound(data, invented_ssa_parameters):
    path = data.draw(cola_paths(), label="path")
    claim = data.draw(
        st.one_of(
            st.floats(min_value=0.3, max_value=1.6, allow_nan=False),
            retired_claim_factors(invented_ssa_parameters),
        ),
        label="claim",
    )
    dimes = st.integers(1, MAX_AMOUNT * 10).map(lambda d: d / 10)
    pia = data.draw(
        st.one_of(
            st.just(0.0),
            dimes,
            dimes.map(lambda d: math.nextafter(d, 0)),
            st.floats(
                min_value=MIN_AMOUNT, max_value=MAX_AMOUNT, allow_nan=False
            ),
        ),
        label="pia",
    )
    factor = cola_factor(**path) * claim
    assume(pia * factor <= MAX_AMOUNT)
    benefit = benefit_from_pia(
        pia, **path, claim_factor=claim, statutory_rounding=True
    )
    assume(_in_domain(benefit / factor))
    inferred = infer_pia(benefit, **path, claim_factor=claim)
    back = benefit_from_pia(
        inferred, **path, claim_factor=claim, statutory_rounding=True
    )
    bound = rounding_bound(**path, claim_factor=claim)
    assert abs(back - benefit) <= bound
    # For integer benefits the float error alone is below one dollar.
    # Both exact floors can only lower the result.
    assert back <= benefit


# --------------------------------------------------------------------------
# 3. No negative PIA
# --------------------------------------------------------------------------
@LIGHT
@given(benefit=benefits, path=cola_paths(), claim=claim_factors)
def test_no_negative_pia(benefit, path, claim):
    assume(_in_domain(benefit / (cola_factor(**path) * claim)))
    pia = infer_pia(benefit, **path, claim_factor=claim)
    assert pia >= 0.0
    assert math.copysign(1.0, pia) == 1.0


# --------------------------------------------------------------------------
# 4. Monotone
# --------------------------------------------------------------------------
@LIGHT
@given(
    pair=st.lists(benefits, min_size=2, max_size=2),
    path=cola_paths(),
    claim=claim_factors,
)
def test_higher_benefit_never_infers_lower_pia(pair, path, claim):
    factor = cola_factor(**path) * claim
    assume(all(_in_domain(b / factor) for b in pair))
    low, high = sorted(pair)
    assert infer_pia(low, **path, claim_factor=claim) <= infer_pia(
        high, **path, claim_factor=claim
    )


# --------------------------------------------------------------------------
# 5. The posterior is a distribution
# --------------------------------------------------------------------------
@LIGHT
@given(person=people, counts=award_count_tables())
def test_posterior_is_a_distribution(person, counts):
    if not any(w > 0.0 for w in _feasible_weights(person, counts).values()):
        try:
            claim_age_posterior(**person, award_counts=counts)
        except ValueError:
            return
        raise AssertionError("an all-zero posterior must raise")
    posterior = claim_age_posterior(**person, award_counts=counts)
    assert all(weight >= 0.0 for weight in posterior.values())
    assert math.isclose(sum(posterior.values()), 1.0, rel_tol=1e-12)
    assert list(posterior) == list(_feasible_weights(person, counts))


# --------------------------------------------------------------------------
# 6. Draws are a function of the key
# --------------------------------------------------------------------------
@LIGHT
@given(
    person=people,
    counts=award_count_tables(),
    seed=seeds,
    ids=st.lists(
        st.integers(min_value=0, max_value=10**12),
        min_size=1,
        max_size=20,
        unique=True,
    ),
    others=st.lists(st.integers(min_value=0, max_value=10**12), max_size=20),
    order=st.randoms(use_true_random=False),
)
def test_draws_are_a_function_of_the_key(
    person, counts, seed, ids, others, order
):
    if not any(w > 0.0 for w in _feasible_weights(person, counts).values()):
        return

    def batch(members):
        return {
            pid: draw_claim_age(pid, **person, award_counts=counts, seed=seed)
            for pid in members
        }

    alone = batch(ids)
    again = batch(ids)
    joined = list(ids) + [pid for pid in others if pid not in set(ids)]
    order.shuffle(joined)
    with_others = batch(joined)
    assert alone == again
    assert all(with_others[pid] == alone[pid] for pid in ids)


# --------------------------------------------------------------------------
# 7. Draws follow the posterior
# --------------------------------------------------------------------------
DRAWS = 4_000


def _check_counts(counts, posterior):
    """Bernstein's inequality bounds both tails under independent hash words.

    For a bin of variance V = n p (1-p), the chance of count error
    above t = 8 + sqrt(64 + 48 V) is at most
    2 exp(-t**2 / (2 (V + t/3))) = 2 exp(-24). A union bound over
    at most eleven outcomes gives 22 exp(-24) < 1e-9 per example. Allow
    one extra count for float and 64-bit grid error. Rounding each
    cumulative boundary up to the grid changes p by at most 2**-64,
    and float shares here differ by less than 1e-14. Even a 1e-14
    change in p moves both n p and V by at most 4e-11 at n = 4000,
    and dt/dV <= 3.
    """
    for age, share in posterior.items():
        variance = DRAWS * share * (1 - share)
        tolerance = 9 + math.sqrt(64 + 48 * variance)
        assert abs(counts[age] - DRAWS * share) <= tolerance, (age, share)


def _check_claim_counts(counts, posterior, weights):
    assert counts.keys() <= posterior.keys()
    assert all(weights[outcome] > 0 for outcome in counts)
    _check_counts(counts, posterior)


def test_frequency_check_rejects_impossible_age():
    with pytest.raises(AssertionError):
        _check_claim_counts(
            {"61": 1, "62": 1999, "63": 2000},
            {"62": 0.5, "63": 0.5},
            {"62": 1, "63": 1},
        )


def test_both_draws_match_integer_tickets():
    """Locate a ticket among integer counts independently for 10,000 keys."""
    counts = [3, 0, 7, 2, 1]
    ends = list(accumulate(counts))
    ages = ("62", "63", "64", "65_before_fra", "66_before_fra")
    awards = AwardCounts(lambda s, y: dict(zip(ages, counts, strict=True)))
    band = dict(enumerate(counts, 80))

    def offset(draw, seed, pid):
        key = f"populace_dynamics.starting_stock.{draw}.v1|{seed}|{pid}"
        word = int(hashlib.sha256(key.encode("ascii")).hexdigest()[:16], 16)
        ticket = word * ends[-1] // 2**64
        return bisect_right(ends, ticket)

    for pid in range(10_000):
        seed = pid % 37 - 18
        claim = draw_claim_age(
            pid,
            66,
            1960,
            "female",
            fra_months=804,
            award_counts=awards,
            seed=seed,
        )
        year = single_year_age(
            pid, 80, "female", age_shares=lambda c, s: band, seed=seed
        )
        assert claim == ages[offset("claim_age", seed, pid)]
        assert year == 80 + offset("single_year_age", seed, pid)


_RARE = {"62": 1 - 0.000009, "63": 0.000009}
_RARE_AWARDS = AwardCounts(lambda sex, year: _RARE)


def test_rare_bin_two_hits_are_within_tolerance():
    hits = [
        pid
        for pid in range(DRAWS)
        if draw_claim_age(
            pid,
            63,
            1960,
            "female",
            fra_months=804,
            award_counts=_RARE_AWARDS,
            seed=2302,
        )
        == "63"
    ]
    assert hits == [688, 2768]
    _check_counts({"62": DRAWS - len(hits), "63": len(hits)}, _RARE)


@LIGHTER
@given(person=people, counts=award_count_tables(), seed=seeds)
@example(
    person=dict(age=63, birth_year=1960, sex="female", fra_months=804),
    counts=_RARE_AWARDS,
    seed=2302,
)
def test_draws_follow_the_posterior(person, counts, seed):
    """Allow 9 + sqrt(64 + 48 n p (1-p)) counts of error in each bin.

    As derived in _check_counts, the two-sided Bernstein bound plus
    a union bound over eleven bins gives failure probability < 1e-9
    per example under independent uniform hash words.
    """
    if not any(w > 0.0 for w in _feasible_weights(person, counts).values()):
        return
    posterior = claim_age_posterior(**person, award_counts=counts)
    drawn = Counter(
        draw_claim_age(pid, **person, award_counts=counts, seed=seed)
        for pid in range(DRAWS)
    )
    _check_claim_counts(drawn, posterior, _feasible_weights(person, counts))


@LIGHTER
@given(
    top_code=st.sampled_from([80, 85]),
    weights=st.lists(
        st.floats(min_value=0.01, max_value=10.0, allow_nan=False),
        min_size=5,
        max_size=5,
    ),
    seed=seeds,
)
def test_single_year_draws_stay_in_band_and_follow_shares(
    top_code, weights, seed
):
    shares = {top_code + i: w for i, w in enumerate(weights)}
    total = sum(weights)
    counts = Counter(
        single_year_age(
            pid,
            top_code,
            "female",
            age_shares=lambda code, sex: shares,
            seed=seed,
        )
        for pid in range(DRAWS)
    )
    assert set(counts) <= set(shares)
    _check_counts(counts, {age: w / total for age, w in shares.items()})


# --------------------------------------------------------------------------
# 8. Disabled workers
# --------------------------------------------------------------------------
@LIGHT
@given(benefit=benefits, path=cola_paths())
def test_disabled_worker_pia_is_benefit_over_cola_factor(benefit, path):
    assume(_in_domain(benefit / cola_factor(**path)))
    pia = infer_pia(
        benefit, **path, claim_factor=disabled_worker_claim_factor()
    )
    expected = benefit / cola_factor(
        path["cola_rates"], path["eligibility_year"], path["payment_year"]
    )
    assert pia == expected


# --------------------------------------------------------------------------
# Differential: retired-worker claim factors
# --------------------------------------------------------------------------
claim_rates = st.one_of(
    st.integers(0, 2),
    st.floats(min_value=0, max_value=1),
    st.fractions(min_value=0, max_value=1, max_denominator=1_000_000),
)


@LIGHT
@given(
    early=st.tuples(claim_rates, claim_rates),
    credits=st.tuples(claim_rates, claim_rates),
    birth=st.integers(1900, 1995),
    months=st.integers(62 * 12, 70 * 12),
)
@example(
    early=(0, Fraction(29, 1000)), credits=(0, 0.07), birth=1960, months=744
)
@example(early=(0.005, 0), credits=(0, Fraction(1, 7)), birth=1960, months=836)
def test_claim_factor_matches_oracle(
    invented_ssa_parameters, early, credits, birth, months
):
    params = replace(
        invented_ssa_parameters,
        early_monthly_rates=early,
        delayed_credit_by_birth_year=[(1900, credits[0]), (1942, credits[1])],
    )
    factor = retired_worker_claim_factor(months, birth, params)
    assert type(factor) is float
    # Credits run to 70 whatever the bundle says.
    to_70 = replace(params, max_delayed_months=60)
    assert factor == claiming.benefit_factor(months, birth, to_70)


# --------------------------------------------------------------------------
# Differential: carry_pia_forward in the PolicyEngine-US bridge
# --------------------------------------------------------------------------
# Every millionth survives the bridge's rate quantization. Keep the
# statutory tenth-of-a-percent grid as a distinct source of examples.
bridge_rates = st.one_of(
    st.integers(0, 150).map(lambda x: x / 1_000),
    st.integers(0, 1_000_000).map(lambda x: x / 1_000_000),
)


@LIGHT
@given(
    pia=st.one_of(
        st.integers(0, 800_000).map(lambda cents: cents / 100),
        st.floats(min_value=MIN_AMOUNT, max_value=MAX_AMOUNT),
    ),
    path=cola_paths(rates=bridge_rates, min_years=1, max_years=30),
)
@example(
    pia=999.99999999995,
    path=dict(
        cola_rates={2000: 0.0}, eligibility_year=2000, payment_year=2001
    ),
)
@example(
    pia=80_000_000.1,
    path=dict(
        cola_rates={2000: 0.123456}, eligibility_year=2000, payment_year=2001
    ),
)
@example(
    pia=MAX_AMOUNT,
    path=dict(
        cola_rates={2000: 0.0}, eligibility_year=2000, payment_year=2001
    ),
)
def test_benefit_from_pia_agrees_with_carry_pia_forward(pia, path):
    """Compare every dime on the common grid, including large and off-cent PIAs.

    The bridge requires a nonempty interval and nonnegative rates. It
    quantizes each rate to a millionth. Off that grid, a PIA of 1000,
    one rate of 0.00009996 and a factor of 10 give 10001 via the
    bridge and 10000 here. On the grid we compare the payable dollars
    at factor 1 up to the amount ceiling. Where ten times the carried
    PIA also fits, factor 10 exposes every dime.
    """
    from populace_dynamics.bridge.policyengine_us import carry_pia_forward

    assume(pia * cola_factor(**path) <= MAX_AMOUNT)
    carried, steps = carry_pia_forward(
        pia,
        path["cola_rates"],
        first_determination_year=path["eligibility_year"],
        last_determination_year=path["payment_year"] - 1,
    )
    assert len(steps) == path["payment_year"] - path["eligibility_year"]
    at_one = benefit_from_pia(
        pia, **path, claim_factor=1.0, statutory_rounding=True
    )
    assert at_one == math.floor(carried)
    if carried <= MAX_AMOUNT / 10:
        at_ten = benefit_from_pia(
            pia, **path, claim_factor=10.0, statutory_rounding=True
        )
        assert at_ten == round(carried * 10)


def test_bridge_quantizes_rates_off_the_millionth_grid():
    from populace_dynamics.bridge.policyengine_us import carry_pia_forward

    rates = {2000: 0.00009996}
    carried, _ = carry_pia_forward(
        1000,
        rates,
        first_determination_year=2000,
        last_determination_year=2000,
    )
    assert round(carried * 10) == 10001
    assert (
        benefit_from_pia(
            1000,
            cola_rates=rates,
            eligibility_year=2000,
            payment_year=2001,
            claim_factor=10,
            statutory_rounding=True,
        )
        == 10000
    )
