"""The primary insurance amount (PIA) behind a benefit in payment.

A retired worker's monthly benefit is the PIA at eligibility, raised by
each cost-of-living adjustment (COLA) since then, times the factor for
the claim age. A disabled worker's benefit carries no claim-age factor.
This module holds that forward rule and its inverse, as pure functions
of plain values.

COLA timing. ``cola_rates`` maps a year to the adjustment determined in
December of that year, as a fraction (``0.028`` for 2.8 percent). The
increase of the year of eligibility and every later one applies to a
PIA first computed in that year (42 USC 415(i)(2)(A)(iii), as cited in
``bridge/policyengine_us.py``'s ``carry_pia_forward``). A December
adjustment is first paid in the next year, so a benefit paid in
``payment_year`` carries the adjustments of ``eligibility_year`` through
``payment_year - 1``.

Under 42 USC 415(a)(1)(A) the initial PIA is rounded down to a dime.
We take the supplied PIA as given, including an inferred PIA between
dimes. Each COLA is followed by a dime floor under 415(i)(2)(A)(ii).
The claim adjustment follows 402(q) and 402(w). The dollar floor in
415(g) applies after the reductions under 403(a) and 424a and the
deductions under 403(b) and 1395s(a)(1). This package does not model
those reductions or deductions.

Amounts supplied and returned must be zero or $0.000001 to $1 billion.
Claim factors range from 0.001 to 10. Up to 100 annual rates from
-0.5 to 1 are supported. Bounds are inclusive. Values outside this
domain raise ValueError. Noninteger years and nonnumeric inputs raise
TypeError. Rates must be finite and nonzero rates must remain nonzero
when converted to float.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import replace
from decimal import Decimal
from fractions import Fraction

from populace_dynamics import claiming
from populace_dynamics.ss.params import SSAParameters
from populace_dynamics.starting_stock._numbers import Number, ingest, integer

__all__ = [
    "MIN_AMOUNT",
    "MAX_AMOUNT",
    "MIN_CLAIM_FACTOR",
    "MAX_CLAIM_FACTOR",
    "MIN_COLA_RATE",
    "MAX_COLA_RATE",
    "MAX_COLAS",
    "MAX_DELAYED_MONTHS",
    "cola_factor",
    "benefit_from_pia",
    "infer_pia",
    "rounding_bound",
    "retired_worker_claim_factor",
    "disabled_worker_claim_factor",
]

#: A float still resolves a millionth of a dollar at this monthly amount.
MAX_AMOUNT = 1_000_000_000
#: One millionth of a dollar keeps positive amounts far above underflow.
MIN_AMOUNT = 1e-6
#: Allow deep reductions while keeping the inverse divisor away from zero.
MIN_CLAIM_FACTOR = 0.001
#: A factor of ten also exposes each carried dime for comparison.
MAX_CLAIM_FACTOR = 10
#: Allow hypothetical decreases while retaining at least half the PIA.
MIN_COLA_RATE = -0.5
#: Even a doubling is allowed while bounding growth at each step.
MAX_COLA_RATE = 1
#: A century bounds all partial COLA products between 2**-100 and 2**100.
MAX_COLAS = 100
#: Credits for a late claim run from full retirement age to 70, 42 USC
#: 402(w)(2)(A). That is 60 months at most, for a full retirement age of 65.
MAX_DELAYED_MONTHS = 60


def _checked(
    label: str,
    value: Number,
    low: float,
    high: int,
    *,
    allow_zero: bool = False,
) -> Number:
    """Validate exact inputs before any lossy conversion to binary64."""
    value = ingest(label, value)
    if allow_zero and value == 0:
        return 0
    minimum = low if isinstance(value, float) else Fraction(str(low))
    if not minimum <= value <= high:
        raise ValueError(f"{label} outside [{low}, {high}]")
    if value and not float(value):
        raise ValueError(f"{label} underflows in float arithmetic")
    return value


def _amount(label: str, value: Number) -> Number:
    return _checked(label, value, MIN_AMOUNT, MAX_AMOUNT, allow_zero=True)


def _claim(value: Number) -> Number:
    return _checked("claim_factor", value, MIN_CLAIM_FACTOR, MAX_CLAIM_FACTOR)


def _rates(
    cola_rates: Mapping[int, Number],
    eligibility_year: int,
    payment_year: int,
) -> list[Number]:
    first = integer("eligibility_year", eligibility_year)
    last = integer("payment_year", payment_year)
    if last < first:
        raise ValueError("payment_year is before eligibility_year")
    if last - first > MAX_COLAS:
        raise ValueError(f"at most {MAX_COLAS} COLAs are supported")
    cola_rates = {integer("COLA year", k): v for k, v in cola_rates.items()}
    rates = []
    for year in range(first, last):
        if year not in cola_rates:
            raise KeyError(f"no COLA for year {year}")
        rates.append(
            _checked(
                f"COLA for {year}",
                cola_rates[year],
                MIN_COLA_RATE,
                MAX_COLA_RATE,
            )
        )
    return rates


def _total_factor(rates: list[Number], claim: Number) -> float:
    """Use the same binary64 product for both directions and the bound."""
    factor = 1.0
    for rate in rates:
        factor *= 1.0 + float(rate)
    return factor * float(claim)


def _exact(value: Number) -> Fraction:
    return (
        Fraction(repr(value)) if isinstance(value, float) else Fraction(value)
    )


def _exact_claim_factor(claim: Number) -> Fraction:
    if isinstance(claim, float):
        binary = Fraction(claim)
        candidate = binary.limit_denominator(100_000)
        if abs(binary - candidate) * 2**50 <= candidate:
            return candidate
    return _exact(claim)


def cola_factor(
    cola_rates: Mapping[int, Number],
    eligibility_year: int,
    payment_year: int,
) -> float:
    """Compound each COLA from eligibility up to the year before payment.

    Equal years give 1. A missing year raises KeyError. Reversed years
    and rates or durations outside the module's domain raise ValueError.
    """
    return _total_factor(_rates(cola_rates, eligibility_year, payment_year), 1)


def benefit_from_pia(
    pia: Number,
    *,
    cola_rates: Mapping[int, Number],
    eligibility_year: int,
    payment_year: int,
    claim_factor: Number,
    statutory_rounding: bool,
) -> float:
    """Return the monthly benefit for a PIA at eligibility.

    statutory_rounding must be a Python bool. Convert narrower floats
    deliberately before calling. Widening a float32 can change its
    shortest decimal and hence the payable dollars.

    The unrounded path uses the float product shared with infer_pia.
    With statutory rounding, floor to dimes after each COLA, apply the
    claim factor, then floor to dollars. No COLAs means no dime floor.

    Integers, Decimal and Fraction inputs are exact. Float PIAs and
    rates stand for their shortest round-trip decimals. For a float
    claim factor f, use q = Fraction(f).limit_denominator(100_000)
    when the distance relative to ``q`` satisfies abs(f - q) / q <= 2**-50
    in exact arithmetic. Otherwise use the shortest decimal. This
    recovers monthly fractions such as 11/15, so 1500 times
    float(11/15) pays $1100 even though the float lies below 11/15.

    Recovery can change a deliberate decimal. On $1,500 the float
    0.9999999999999999 becomes 1 and pays $1,500. The exact decimal
    pays $1,499. A denominator above 100,000 can also prevent recovery.
    For one month at an invented annual credit of 0.030001, the float
    1.0025000833333333 pays $12,030,000 on $12,000,000. The intended
    12030001/12000000 pays $12,030,001. Pass a Decimal or Fraction
    to specify the factor exactly.

    See the module for amount and factor limits and cola_factor for
    year and rate errors.
    """
    rounding = ingest("statutory_rounding", statutory_rounding, "flag")
    amount = _amount("pia", pia)
    claim = _claim(claim_factor)
    rates = _rates(cola_rates, eligibility_year, payment_year)
    if rounding:
        carried = _exact(amount)
        for rate in rates:
            dimes = math.floor(10 * carried * (1 + _exact(rate)))
            carried = Fraction(dimes, 10)
        benefit = math.floor(carried * _exact_claim_factor(claim))
    else:
        benefit = float(amount) * _total_factor(rates, claim)
    return float(_amount("monthly_benefit", benefit))


def _inverse(benefit: Number, divisor: float) -> float:
    value = float(_amount("monthly_benefit", benefit)) / divisor
    return float(_amount("inferred pia", value))


def infer_pia(
    monthly_benefit: Number,
    *,
    cola_rates: Mapping[int, Number],
    eligibility_year: int,
    payment_year: int,
    claim_factor: Number,
) -> float:
    """Divide the benefit by the float COLA and claim factor product.

    Zero gives zero. Both amounts must lie in the module's domain.
    The factor, year and rate limits are the same as in benefit_from_pia.
    """
    claim = _claim(claim_factor)
    rates = _rates(cola_rates, eligibility_year, payment_year)
    return _inverse(monthly_benefit, _total_factor(rates, claim))


def rounding_bound(
    monthly_benefit: Number = 0,
    *,
    cola_rates: Mapping[int, Number],
    eligibility_year: int,
    payment_year: int,
    claim_factor: Number,
) -> float:
    """Bound the absolute monthly gap on an inverse then statutory round trip.

    This bound applies to every benefit b for which both calls are in
    domain. Optionally supply b to validate it and its inverse exactly
    as infer_pia does. The bound itself is uniform in b.

    Let M = MAX_AMOUNT, g_i = 1 + exact rate i, c the exact claim
    factor, F = c product(g_i), and D the actual float divisor in
    infer_pia, taken as an exact rational. All partial products are
    between 2**-100 and 2**100 before the claim factor. With the
    module's amount and claim limits, every nonzero multiplication
    and division of these floats is normal and finite.

    Write u = 2**-53. Converting b to float and dividing by D each
    incur relative error at most u. Reading the resulting float as
    its shortest decimal costs at most u/(1-u) <= 2u because that
    decimal rounds back to the float. Hence the exact decimal PIA p
    satisfies |p - b/D| <= 5u b/D, since (1+u)**2 (1+2u) - 1 <= 5u
    bounds either direction. Zero is exact. With R = F/D this gives
    |p F - b| <= M |R - 1| + 5u M R. The first term captures the
    full factor product error, including claim fraction recovery.

    Each dime floor loses less than 1/10. Later adjustments multiply
    earlier losses by g_i, so L_0 = 0 and L_i = g_i L_(i-1) + 1/10
    bound the cumulative PIA loss by induction. Applying c scales it
    to c L_n and the dollar floor loses less than 1. By the triangle
    inequality the gap is at most 1 + c L_n + M (|R - 1| + 5u R).
    Compute that sum exactly and round outward to a float.
    """
    claim = _claim(claim_factor)
    rates = _rates(cola_rates, eligibility_year, payment_year)
    divisor = _total_factor(rates, claim)
    _inverse(monthly_benefit, divisor)
    exact_claim = _exact_claim_factor(claim)
    product = exact_claim
    loss = Fraction()
    for rate in rates:
        growth = 1 + _exact(rate)
        product *= growth
        loss = loss * growth + Fraction(1, 10)
    ratio = product / Fraction(divisor)
    float_error = MAX_AMOUNT * (abs(ratio - 1) + 5 * ratio / 2**53)
    bound = 1 + exact_claim * loss + float_error
    return math.nextafter(float(bound), math.inf)


def _claim_rate(label: str, rate: Number) -> int | float | Fraction:
    """Preserve exact rates for the oracle, which mixes rates with floats."""
    value = ingest(label, rate)
    return Fraction(value) if isinstance(value, Decimal) else value


def retired_worker_claim_factor(
    claim_age_months: int, birth_year: int, params: SSAParameters
) -> float:
    """The benefit-to-PIA factor for a retired worker's claim age.

    Age in months and birth year must be integers. Delegate to
    :func:`populace_dynamics.claiming.benefit_factor` (402(q) before
    full retirement age, 402(w) after, capped at 70). Credits run to 70
    for everybody, whatever ``max_delayed_months`` the bundle has. Pass
    rational and Decimal rates as exact fractions, leaving ints and floats intact.

    A rate this claim doesn't use never changes the result, however large
    its value. Each Decimal rate still becomes an exact fraction, used or
    not, which takes longer as its exponent grows. If the oracle overflows
    or returns a nonfinite factor, raise ValueError without chaining the
    original error. Otherwise return the oracle's float unchanged.
    """
    months = ingest("claim_age_months", claim_age_months, "months")
    birth = integer("birth_year", birth_year)
    # Normalize the schedules used by the oracle without modifying the
    # caller's bundle.
    normalized = replace(
        params,
        fra_months_by_birth_year=[
            (integer("FRA birth year", year), integer("FRA months", age))
            for year, age in params.fra_months_by_birth_year
        ],
        early_monthly_rates=tuple(
            _claim_rate("early monthly rate", rate)
            for rate in params.early_monthly_rates
        ),
        early_first_bracket_months=integer(
            "early bracket months", params.early_first_bracket_months
        ),
        delayed_credit_by_birth_year=[
            (
                integer("credit birth year", year),
                _claim_rate("credit rate", rate),
            )
            for year, rate in params.delayed_credit_by_birth_year
        ],
        max_delayed_months=MAX_DELAYED_MONTHS,
    )
    try:
        factor = claiming.benefit_factor(months, birth, normalized)
    except OverflowError:
        pass
    else:
        if math.isfinite(factor):
            return factor
    raise ValueError("claim factor must be finite")


def disabled_worker_claim_factor() -> float:
    """A disabled worker's benefit carries no claim-age factor: 1."""
    return 1.0
