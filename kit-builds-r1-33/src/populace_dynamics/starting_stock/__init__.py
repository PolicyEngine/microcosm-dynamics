"""The starting stock: the PIA behind a benefit already in payment.

The projections start from Microcosm's US population. A person there
who already draws a retired-worker or disabled-worker benefit keeps it
as state, and later rules (recomputations, a spouse's or survivor's
benefit on that worker's record) need the primary insurance amount
(PIA) behind it. The frame records the benefit and no PIA, claim age or
year of entitlement, so the model infers the PIA. The arithmetic takes
plain values. The assembly takes the frame reader's person table. The
package opens no file.

* :mod:`~populace_dynamics.starting_stock.pia`: the forward rule from a
  PIA to a benefit, its inverse, and the bound on the gap statutory
  rounding opens between them.
* :mod:`~populace_dynamics.starting_stock.claim_age`: the claim-age
  posterior and a counter-based draw from it, and the single year of age
  behind a top-coded age.
* :mod:`~populace_dynamics.starting_stock.limits`: named limits the
  starting stock reports beside each inferred PIA.
* :mod:`~populace_dynamics.starting_stock.assembly`: monthly benefits,
  inferred PIAs, spouse links and limit counts for the person table.

Numeric inputs accept integers (including NumPy integers), Python
floats (including numpy.float64), rationals and Decimal. Floats and
decimals must be finite. Convert other float widths deliberately.
Widening numpy.float32 can change its shortest decimal and the
resulting payment. Claiming rates, counts, shares, statutory rounding and its
bound use a Decimal's exact fraction, which takes longer as its exponent
grows: an exponent of ten million takes seconds. The unrounded
calculations convert it to a float. The limits compare it directly.
For mappings of rates or shares, the package checks every key and only
the values the calculation uses. A row of award counts needs only the
outcomes that the person could have.

Integer fields such as ages, years and draw keys accept an ``int`` or
another ``numbers.Integral`` that ``operator.index`` accepts. This excludes
NumPy durations (``numpy.timedelta64``) despite their registration as
``Integral``. Booleans are never numbers here. Only a Python bool is a flag.

Invariants, each a Hypothesis test in
``tests/starting_stock/test_pia_properties.py``.

The arithmetic invariants apply within the domain documented in
:mod:`~populace_dynamics.starting_stock.pia`, including intermediate
and returned amounts in a round trip.

1. **Unrounded inverse.** The unrounded forward rule and ``infer_pia``
   undo each other to floating-point precision in either order.
2. **Rounding stays inside its bound.** With statutory rounding,
   ``benefit_from_pia(infer_pia(b))`` differs from ``b`` by at most
   ``rounding_bound``, including for forward-produced benefits.
3. **No negative PIA.** ``infer_pia`` never returns a negative number.
4. **Monotone.** A higher benefit never infers a lower PIA, with the
   factors held fixed.
5. **The posterior is a distribution.** Its weights are non-negative,
   sum to one within floating-point precision, and cover only outcomes
   from 62 to the smaller of 70 and the person's age, in months that the
   person's full retirement age allows. A positive share can round to
   zero in this float representation.
6. **Draws are a function of the key.** For fixed inputs, the same seed
   and person id give the same outcome, even when others join the batch.
7. **Draws follow the raw counts.** Only feasible outcomes with positive
   weight can be drawn. Under independent uniform 64-bit hash words,
   the chance of exceeding the test's Bernstein tolerance at any outcome
   in one example is less than one in a billion.
8. **Disabled workers.** With a claim factor of 1, the inferred PIA is
   the benefit over the COLA factor.
"""

from __future__ import annotations

from populace_dynamics.starting_stock.claim_age import (
    CLAIM_OUTCOMES,
    AwardCounts,
    award_counts,
    claim_age_posterior,
    claim_month,
    draw_claim_age,
    single_year_age,
)
from populace_dynamics.starting_stock.limits import (
    has_all_four_components,
    has_two_reasons,
    is_top_coded,
    needs_linked_pia,
)
from populace_dynamics.starting_stock.pia import (
    benefit_from_pia,
    cola_factor,
    disabled_worker_claim_factor,
    infer_pia,
    retired_worker_claim_factor,
    rounding_bound,
)

__all__ = [
    "CLAIM_OUTCOMES",
    "AwardCounts",
    "award_counts",
    "benefit_from_pia",
    "claim_age_posterior",
    "claim_month",
    "cola_factor",
    "disabled_worker_claim_factor",
    "draw_claim_age",
    "has_all_four_components",
    "has_two_reasons",
    "infer_pia",
    "is_top_coded",
    "needs_linked_pia",
    "retired_worker_claim_factor",
    "rounding_bound",
    "single_year_age",
]
