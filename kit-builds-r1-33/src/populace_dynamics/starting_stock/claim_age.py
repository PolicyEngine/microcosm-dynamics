"""A claim age for a retired worker whose file gives none.

The starting frame gives a retired worker's age and sex in the start
year, and no claim age. An outcome is a column of the Social Security
Administration's table of awards by age at entitlement (Annual Statistical
Supplement, Table 6.B5.1): a year of age, and at 65 and 66 whether the claim
came before, at or after full retirement age. :func:`claim_age_posterior`
weights each outcome the person could have reached by the number of
retired-worker awards with it in the year the person would have claimed,
and :func:`draw_claim_age` draws one from those weights with a uniform keyed
by seed and person id, so a person's draw never depends on who else is
drawn. :func:`single_year_age` draws a single year of age for a person whose
recorded age is a top code, by the same recipe.

**Counts, not shares.** One person's outcomes lie in different years, and a
year's shares have that year's awards as their base. So both functions take
:class:`AwardCounts` only.

**The month.** :func:`claim_month` puts each outcome at its first month of
age: 12 times the age; the person's own full retirement age for "at"; for
"after", the month after it or 12 times the age, whichever is later. The year
of an outcome is the birth year plus that month // 12. An outcome that the
person's full retirement age rules out has no month and no weight.

What the draw ignores:

* **Later months.** Everybody claims in an outcome's first month. So a cut
  is never too small and a credit never too large, and a full benefit
  worked out from them can only be too high.
* **Disability conversions at full retirement age.** A disabled worker
  converted to a retired-worker benefit at full retirement age made no
  claiming choice; the draw treats every retired worker as having
  claimed, and :func:`award_counts` leaves conversions out.
* **Any link between benefit level and claim age.** The posterior uses
  age, birth year and sex only. A person's benefit, and so their PIA,
  does not move the weights, whatever the true dependence of claim age
  on benefit level is.

The uniform. The key is the ASCII bytes of
``populace_dynamics.starting_stock.<draw>.v1|<seed>|<person_id>``, with
the seed and person id in decimal and ``<draw>`` either ``claim_age`` or
``single_year_age``. Its SHA-256 digest's first eight bytes, read as a
big-endian unsigned integer and divided by 2**64, give a uniform in
[0, 1). The draw walks the outcomes in rising order and returns the
first whose cumulative share exceeds that fraction. Both draws compare
the integer hash word with the original weights by cross multiplication.
The displayed float posterior never enters the comparison.

Both draws raise ValueError if the seed or person id exceeds Python's
digit limit for converting integers to decimal text. The same limit
applies to the entitlement year in each weight label for the claim-age
posterior and draw.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from fractions import Fraction

from populace_dynamics.claiming import ClaimAgeReference
from populace_dynamics.starting_stock._numbers import (
    Number,
    ingest,
    integer,
    real,
)

__all__ = [
    "CLAIM_AGE_KEY_PREFIX",
    "SINGLE_YEAR_AGE_KEY_PREFIX",
    "EARLIEST_CLAIM_AGE",
    "LATEST_CLAIM_AGE",
    "CLAIM_OUTCOMES",
    "TOP_CODE_BANDS",
    "AwardCounts",
    "NoRowForYear",
    "award_counts",
    "claim_age_posterior",
    "claim_month",
    "draw_claim_age",
    "single_year_age",
]

#: Key prefix of the claim-age uniform.
CLAIM_AGE_KEY_PREFIX = "populace_dynamics.starting_stock.claim_age.v1"
#: Key prefix of the single-year-of-age uniform.
SINGLE_YEAR_AGE_KEY_PREFIX = (
    "populace_dynamics.starting_stock.single_year_age.v1"
)

#: The whole claim ages a retired worker can have, as in
#: ``claiming.CLAIM_AGES``.
EARLIEST_CLAIM_AGE = 62
LATEST_CLAIM_AGE = 70

#: The outcomes of a claim, from the earliest to the latest. The table has
#: one column for 67 to 69, which :func:`award_counts` splits evenly.
CLAIM_OUTCOMES = (
    "62",
    "63",
    "64",
    "65_before_fra",
    "65_at_fra",
    "65_after_fra",
    "66_before_fra",
    "66_at_fra",
    "66_after_fra",
    "67",
    "68",
    "69",
    "70",
)

#: The file's two age top codes and the single years each stands for:
#: 80 stands for 80 to 84, and 85 for 85 and over (no upper end).
TOP_CODE_BANDS: dict[int, tuple[int, int | None]] = {
    80: (80, 84),
    85: (85, None),
}

_TWO_TO_THE_64 = 2**64

AgeShares = Callable[[int, str], Mapping[int, Number]]


def _top_code(value: object) -> int:
    """Preserve the ValueError for a nonfinite float top code."""
    if isinstance(value, float):
        value = ingest("age_top_code", value)
    return integer("age_top_code", value)


def _weight(label: str, value: object) -> Fraction:
    """Keep integer counts and rational shares exact, including float ratios."""
    value = real(label, value)
    if value < 0:
        raise ValueError(f"{label} must not be negative")
    return Fraction(value)


def _total(weights: dict) -> Fraction:
    total = sum(weights.values(), Fraction())
    if not total:
        raise ValueError("every weight is zero")
    return total


def _hash_word(prefix: str, seed: object, person_id: object) -> int:
    """Numerator of the person's uniform, with denominator 2**64."""
    seed_int = integer("seed", seed)
    person_int = integer("person_id", person_id)
    key = f"{prefix}|{seed_int:d}|{person_int:d}".encode("ascii")
    return int.from_bytes(hashlib.sha256(key).digest()[:8], "big")


def _pick(weights: dict, word: int):
    """Select the first cumulative share strictly above word / 2**64.

    The outcomes are taken in the order in which ``weights`` has them.
    """
    threshold = word * _total(weights)
    cumulative = Fraction()
    for outcome, weight in weights.items():
        cumulative += weight
        if _TWO_TO_THE_64 * cumulative > threshold:
            return outcome
    raise AssertionError("a 64-bit word must select a positive weight")


class NoRowForYear(LookupError):
    """A claim lies after the last year of the award counts."""


@dataclass(frozen=True)
class AwardCounts:
    """Numbers of retired-worker awards by outcome, for a sex and a year.

    ``lookup(sex, year)`` returns the number of awards for each of
    :data:`CLAIM_OUTCOMES`, in any unit that is the same in every year. It
    must not return shares. A year before ``first_year`` takes the row of
    ``first_year``; one after ``last_year`` raises :class:`NoRowForYear`.
    """

    lookup: Callable[[str, int], Mapping[str, Number]]
    first_year: int | None = None
    last_year: int | None = None

    def row(self, sex: str, year: int) -> Mapping[str, Number]:
        if self.last_year is not None and year > self.last_year:
            raise NoRowForYear(f"no award counts after {self.last_year}")
        if self.first_year is not None:
            year = max(year, self.first_year)
        return self.lookup(sex, year)


def award_counts(reference: ClaimAgeReference) -> AwardCounts:
    """Thousands of awards by outcome, from the table of awards.

    Each percentage of the published row times the row's number of awards.
    Conversions from disability benefits are left out. A column that doesn't
    apply in a year has no awards.
    """
    years = reference.years()

    def lookup(sex: str, year: int) -> dict[str, Fraction]:
        row = reference.row(sex, year)

        def awards(column: str) -> Fraction:
            # The published decimal, not the float nearest to it.
            percent = Fraction(str(row["raw"][column] or 0))
            return percent * row["number_thousands"] / 100

        third = awards("age67_69") / 3
        columns = {"70": "age70plus"}
        return {
            outcome: (
                third
                if outcome in ("67", "68", "69")
                else awards(columns.get(outcome, f"age{outcome}"))
            )
            for outcome in CLAIM_OUTCOMES
        }

    return AwardCounts(lookup, first_year=years[0], last_year=years[-1])


def claim_month(outcome: str, fra_months: int) -> int | None:
    """The first month of age of an outcome, or None if there is none.

    ``fra_months`` is the person's own full retirement age in months. It
    rules out, for example, a claim at full retirement age at 65 for
    somebody who reaches it at 66.
    """
    if outcome not in CLAIM_OUTCOMES:
        raise ValueError(f"unknown outcome {outcome!r}")
    full = integer("fra_months", fra_months)
    age, _, when = outcome.partition("_")
    first = month = 12 * int(age)
    if when == "before_fra":
        return first if first < full else None
    if when == "at_fra":
        month = full
    elif when == "after_fra":
        month = max(full + 1, first)
    return month if month // 12 == int(age) else None


def claim_age_posterior(
    age: int,
    birth_year: int,
    sex: str,
    *,
    fra_months: int,
    award_counts: AwardCounts,
) -> dict[str, float]:
    """Weights over the outcomes that a retired worker could have.

    An outcome is feasible if ``fra_months``, the person's own full
    retirement age, gives it a month and that month isn't after the year in
    which the person reaches ``age``. Its weight is the number of awards with
    it in ``birth_year`` plus its month // 12. Return the normalised weights
    as floats, keyed by every feasible outcome from the earliest to the
    latest, including zero weights. Float conversion may lose a positive
    share. For example, weights 1 and 10**400 display as 0.0 and 1.0. The
    draws keep both raw weights and compare them exactly with the 64-bit hash
    word.

    Raises:
        ValueError: age under 62, all weights zero, a negative count
            or a nonfinite float count.
        KeyError: ``award_counts`` gives no count for a feasible outcome.
        NoRowForYear: a feasible year is after the counts' last one.
        TypeError: anything but :class:`AwardCounts`, a noninteger age or
            year, unsupported count type or nonfinite Decimal count.
    """
    weights = _claim_weights(age, birth_year, sex, fra_months, award_counts)
    total = _total(weights)
    return {name: float(weight / total) for name, weight in weights.items()}


def _claim_weights(
    age: int,
    birth_year: int,
    sex: str,
    fra_months: int,
    award_counts: AwardCounts,
) -> dict[str, Fraction]:
    """Awards with the feasible outcomes, in chronological order."""
    if not isinstance(award_counts, AwardCounts):
        raise TypeError(
            "shares_not_counts: award_counts must be AwardCounts, because "
            "shares of two years have different bases"
        )
    age_int = integer("age", age)
    birth = integer("birth_year", birth_year)
    if age_int < EARLIEST_CLAIM_AGE:
        raise ValueError(
            f"age {age_int} is under {EARLIEST_CLAIM_AGE}: no claim age is "
            "feasible"
        )
    weights: dict[str, Fraction] = {}
    for outcome in CLAIM_OUTCOMES:
        month = claim_month(outcome, fra_months)
        if month is None or month // 12 > age_int:
            continue
        year = birth + month // 12
        counts = award_counts.row(sex, year)
        if outcome not in counts:
            raise KeyError(
                f"award_counts for {sex!r} in {year} gives no count for "
                f"claim age {outcome}"
            )
        weights[outcome] = _weight(
            f"count for claim age {outcome} in {year}", counts[outcome]
        )
    return weights


def draw_claim_age(
    person_id: int,
    age: int,
    birth_year: int,
    sex: str,
    *,
    fra_months: int,
    award_counts: AwardCounts,
    seed: int,
) -> str:
    """One of :data:`CLAIM_OUTCOMES` drawn from the raw award counts.

    :func:`claim_month` gives its month of age. The uniform is keyed by
    ``seed`` and ``person_id`` alone (see the module docstring), so the draw
    is a function of the person and the seed for fixed counts. Invalid
    counts or ages raise as in :func:`claim_age_posterior`. Both key fields
    must be integers.
    """
    word = _hash_word(CLAIM_AGE_KEY_PREFIX, seed, person_id)
    return _pick(
        _claim_weights(age, birth_year, sex, fra_months, award_counts), word
    )


def single_year_age(
    person_id: int,
    age_top_code: int,
    sex: str,
    *,
    age_shares: AgeShares,
    seed: int,
) -> int:
    """A single year of age for a person whose recorded age is a top code.

    The file stores ages 80 to 84 as 80, and 85 and over as 85.
    ``age_shares(top_code, sex)`` returns shares over the single years in
    that band. The function draws from the raw weights by the same
    recipe as :func:`draw_claim_age`, with ``single_year_age`` in place
    of ``claim_age`` in the key.

    Raises:
        ValueError: a nonfinite float code, an integer code other than
            80 or 85, an age outside the band, a negative share, a
            nonfinite float share or no positive shares.
        TypeError: an invalid share type, a nonfinite Decimal share
            or a noninteger age, finite code, seed or person id.
    """
    code = _top_code(age_top_code)
    if code not in TOP_CODE_BANDS:
        raise ValueError(
            f"age {code} is not a top code; expected one of "
            f"{sorted(TOP_CODE_BANDS)}"
        )
    low, high = TOP_CODE_BANDS[code]
    word = _hash_word(SINGLE_YEAR_AGE_KEY_PREFIX, seed, person_id)
    weights: dict[int, Fraction] = {}
    for single_age, share in age_shares(code, sex).items():
        single = integer("single year of age", single_age)
        if single < low or (high is not None and single > high):
            raise ValueError(
                f"age {single} lies outside top code {code}'s band"
            )
        weights[single] = _weight(f"share at age {single}", share)
    if not weights:
        raise ValueError(f"age_shares gives no ages for top code {code}")
    return _pick(dict(sorted(weights.items())), word)
