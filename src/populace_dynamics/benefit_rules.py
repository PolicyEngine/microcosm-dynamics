"""Benefit factors by month of age for claims, awards, widows and couples.

Pure functions on whole months of age, amounts and an ``SSAParameters``
bundle. They return exact ``Fraction`` values, and the caller rounds. One
step is rounded here: :func:`spouse_excess` takes half of the worker's PIA
down to a dime. The benefit code of the 2010 tests
(``cola_track_a/benefits.py``, ``scenario_benefits.py``, ``household.py``)
counts differently in at least five places. Its finished runs keep that
code, and new runs take these functions.

Months of age count as in ``claim_months.py``: from the month in which
somebody attains age 0, the day before the birthday (20 CFR 404.2(c)(4)).
744 is 62 and 840 is 70. Somebody born on the 1st attains 62 in the month
before the birthday. A birthday on January 1 belongs to the year before
(POMS RS 00615.692E), so callers pass the preceding birth year.

The rules, all in 42 U.S.C.:

* :func:`retired_factor`: 402(q)(1) and 402(w). Credits run from full
  retirement age (FRA) to 70, not for at most 48 months, and only for
  months in which the worker was fully insured (402(w)(2)(B)(i)).
* :func:`disabled_after_claim_factor`: 402(q)(2), and 402(q)(7) with 20
  CFR 404.412(a)(6) after the benefit converts at FRA.
* :func:`unclaimed_death_factor`: 402(e)(2)(C) and 20 CFR 404.313(e)(1).
* :func:`survivor_span`: 416(l) and 20 CFR 404.409(b), for births from
  1912 on.
* :func:`spouse_excess`: 402(k)(3)(A) and 402(q)(1), in the two orders of
  POMS RS 00615.250 and RS 00615.240.
* :func:`quarters_needed_at_death`, :func:`fully_insured_at_death` and
  :func:`ask_insured`: 414(a) and 402(e)(1).

Two simplifications stay. The caller's award month stands for the month
of entitlement, which is often earlier. And credits count from the month
of the claim, although those earned in the year of filing are paid only
from the next January, except at 70 (20 CFR 404.313(c)(3)).
"""

from __future__ import annotations

import math
import operator
from collections.abc import Hashable
from enum import Enum
from fractions import Fraction
from numbers import Integral
from typing import Protocol

import numpy as np

from populace_dynamics.fra68_track.reform import (
    survivor_retirement_age_months,
)
from populace_dynamics.ss import statutory_aime
from populace_dynamics.ss.params import SSAParameters
from populace_dynamics.track_b.gross_benefits import (
    floor_dime,
    statutory_rates,
)
from populace_dynamics.track_b.insured_status import InsuredTest

__all__ = [
    "BenefitRuleError",
    "CLAIM_AT_BIRTHDAY_MONTH",
    "CREDITS_COUNTED_AT_ONCE",
    "DEATH_AT_BIRTHDAY_MONTH",
    "InsuredAnswer",
    "InsuredFunction",
    "InsuredTest",
    "ask_insured",
    "birthday_month",
    "disabled_after_claim_factor",
    "fully_insured_at_death",
    "quarters_needed_at_death",
    "retired_factor",
    "spouse_excess",
    "survivor_span",
    "unclaimed_death_factor",
]

#: Labels for months that only a calendar year stands behind.
DEATH_AT_BIRTHDAY_MONTH = "DEATH_AT_BIRTHDAY_MONTH"
CLAIM_AT_BIRTHDAY_MONTH = "CLAIM_AT_BIRTHDAY_MONTH"
#: Label for a yearly amount that pays the credits of the filing year at
#: once. The law pays them from January on, or at 70 at once (20 CFR
#: 404.313(c)(3)).
CREDITS_COUNTED_AT_ONCE = "CREDITS_COUNTED_AT_ONCE"

_MONTHS = 12
_AGE_60 = 60 * _MONTHS
_AGE_62 = 62 * _MONTHS
_AGE_70 = 70 * _MONTHS
#: 402(w)(6)(A): earlier births earn 1/12 of 1 percent a month, which the
#: parameter bundle doesn't carry.
_FIRST_CREDIT_BIRTH_YEAR = 1917
#: Widows and widowers born before 1911 had their full retirement age at
#: 62 (POMS RS 00615.003B.1). For births in 1911, POMS says 65 and 20 CFR
#: 404.409(b) says 62. ``apply_arf`` in ``track_b/arf.py`` refuses all.
_FIRST_SURVIVOR_BIRTH_YEAR = 1912
#: A birthday can come up to 11 months before a death in the same year.
_MOST_MONTHS_AFTER_BIRTHDAY = 11
#: 414(a): never fewer than 6 quarters of coverage, never more than 40.
_FEWEST_QUARTERS = 6
_MOST_QUARTERS = 40
#: 402(q)(1): from 62 to the latest full retirement age, 67.
_MOST_SPOUSE_MONTHS = 60


class BenefitRuleError(ValueError):
    """A refusal with a ``code`` that callers can count by."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code


def _is_integer(value: object) -> bool:
    """NumPy counts a length of time as an integer, and Python a yes."""
    return isinstance(value, Integral) and not isinstance(
        value, bool | np.timedelta64
    )


def _whole(value: object, label: str) -> int:
    """A whole number of months or quarters, 0 or more."""
    if not _is_integer(value) or value < 0:
        raise BenefitRuleError(
            "MONTHS_NOT_WHOLE", f"{label} must be a whole number, 0 or more"
        )
    return operator.index(value)


def _year(value: object, label: str) -> int:
    """A calendar year as a plain integer; a missing one is refused."""
    if not _is_integer(value) or not 1 <= value <= 9999:
        raise BenefitRuleError(
            "YEAR_INVALID", f"{label} must be a whole year from 1 to 9999"
        )
    return operator.index(value)


def _check_order(schedule: list[tuple[int, float]], label: str) -> None:
    """The last row that fits counts, so the years have to rise."""
    years = [year for year, _ in schedule]
    if not all(map(_is_integer, years)) or any(
        a >= b for a, b in zip(years, years[1:], strict=False)
    ):
        raise BenefitRuleError(
            "SCHEDULE_OUT_OF_ORDER",
            f"the birth years of the {label} must be whole and rise",
        )


def _retirement_age(birth_year: int, params: SSAParameters) -> int:
    """Full retirement age in months, for a checked birth year."""
    _check_order(params.fra_months_by_birth_year, "retirement ages")
    try:
        # A missing age would otherwise give a factor of NaN.
        return _whole(params.fra_months(birth_year), "retirement age")
    except KeyError:
        raise BenefitRuleError(
            "BIRTH_YEAR_NOT_COVERED",
            "the parameters hold no full retirement age for the birth year",
        ) from None


def _flag(value: object, label: str) -> bool:
    """A yes or no; a missing value is neither."""
    if not isinstance(value, bool | np.bool_):
        raise BenefitRuleError("FLAG_INVALID", f"{label} must be a bool")
    return bool(value)


def _amount(value: object, label: str) -> Fraction:
    """An exact amount; a float counts as the decimal that it prints."""
    if isinstance(value, float) and math.isfinite(value):
        result = Fraction(repr(float(value)))
    elif _is_integer(value):
        result = Fraction(operator.index(value))
    elif isinstance(value, Fraction):
        # Its two parts can be NumPy's narrow integers, which overflow.
        result = Fraction(
            operator.index(value.numerator), operator.index(value.denominator)
        )
    else:
        raise BenefitRuleError(
            "AMOUNT_INVALID", f"{label} must be a finite number"
        )
    if result < 0:
        raise BenefitRuleError(
            "AMOUNT_INVALID", f"{label} must not be negative"
        )
    return result


def _own_reduction(months: int, params: SSAParameters) -> Fraction:
    """402(q)(1): 5/9 of a percent for 36 months, then 5/12."""
    rates = statutory_rates(params)
    first = min(months, rates.worker_bracket_months)
    return first * rates.worker_first + (months - first) * rates.worker_later


def _credit(months: int, birth_year: int, params: SSAParameters) -> Fraction:
    """402(w): a twelfth of the cohort's annual rate for each month."""
    if months <= 0:
        return Fraction(0)
    if birth_year < _FIRST_CREDIT_BIRTH_YEAR:
        raise BenefitRuleError(
            "CREDITS_BEFORE_1917",
            "the parameters don't hold the credits of births before 1917",
        )
    _check_order(params.delayed_credit_by_birth_year, "delayed credits")
    try:
        annual = params.delayed_credit_annual_rate(birth_year)
    except KeyError:
        raise BenefitRuleError(
            "BIRTH_YEAR_NOT_COVERED",
            "the parameters hold no delayed credits for the birth year",
        ) from None
    return months * _amount(annual, "credit rate") / _MONTHS


def birthday_month(birth_year: int, year: int) -> int:
    """Month of age at the birthday in ``year``.

    For a claim, an award or a death of which only the year is known. The
    caller records :data:`DEATH_AT_BIRTHDAY_MONTH` or
    :data:`CLAIM_AT_BIRTHDAY_MONTH` beside it. It's right for births from
    the 2nd on.
    """
    years = _year(year, "year") - _year(birth_year, "birth_year")
    return _whole(_MONTHS * years, "months of age")


def retired_factor(
    claim_months: int,
    *,
    at_fra: bool,
    fully_insured_from: int,
    birth_year: int,
    params: SSAParameters,
) -> Fraction:
    """An old-age benefit as a share of the PIA, by the month of the claim.

    ``at_fra`` says that the claim came at full retirement age. The month
    beside it has to be the person's own, such as 798 for somebody born in
    1957, not 12 times the whole age. Claims after 70 earn nothing more.

    ``fully_insured_from`` is the month of age from which on the worker is
    fully insured. Credits count from that month or from full retirement
    age, whichever is later (402(w)(2)(B)(i)), and a claim before it is
    refused, also if the claim's month is only an estimate. For somebody
    who was insured at 62, any month up to 744 gives the same. The function
    takes it that nobody loses the status later.

    A caller who prints a yearly amount puts
    :data:`CREDITS_COUNTED_AT_ONCE`, with a count, beside everybody who
    claims after full retirement age and before 70 in that year.
    """
    birth_year = _year(birth_year, "birth_year")
    claim = _whole(claim_months, "claim_months")
    if claim < _AGE_62:
        raise BenefitRuleError(
            "CLAIM_BEFORE_62", "no old-age benefit starts before 62"
        )
    insured_from = _whole(fully_insured_from, "fully_insured_from")
    if claim < insured_from:
        raise BenefitRuleError(
            "CLAIM_BEFORE_INSURED",
            "nobody has an old-age benefit before being fully insured",
        )
    fra = _retirement_age(birth_year, params)
    if _flag(at_fra, "at_fra") and claim != fra:
        raise BenefitRuleError(
            "AT_FRA_BUT_ANOTHER_MONTH",
            "a claim marked at full retirement age is in another month",
        )
    if claim == fra:
        return Fraction(1)
    if claim < fra:
        return 1 - _own_reduction(fra - claim, params)
    months = min(claim, _AGE_70) - max(fra, insured_from)
    return 1 + _credit(months, birth_year, params)


def disabled_after_claim_factor(
    claim_months: int | None,
    award_months: int,
    *,
    birth_year: int,
    params: SSAParameters,
) -> Fraction:
    """A disability benefit as a share of the PIA after an early claim.

    Only the months between the claim and the award cut it (402(q)(2)),
    and the same months count after FRA, because months on disability drop
    out of the reduction period (402(q)(7)). Without a claim before the
    award it is 1. An award after a claim with credits is refused: nobody
    past FRA becomes entitled to disability benefits (423(a)(1)).
    """
    birth_year = _year(birth_year, "birth_year")
    award = _whole(award_months, "award_months")
    if claim_months is None:
        return Fraction(1)
    claim = _whole(claim_months, "claim_months")
    if claim < award < _AGE_62:
        raise BenefitRuleError(
            "AWARD_BEFORE_62", "a claim can't come before an award before 62"
        )
    if claim < _AGE_62:
        raise BenefitRuleError(
            "CLAIM_BEFORE_62", "no old-age benefit starts before 62"
        )
    if claim >= award:
        return Fraction(1)
    fra = _retirement_age(birth_year, params)
    if claim > fra:
        raise BenefitRuleError(
            "AWARD_AFTER_FRA", "no disability award follows a claim past FRA"
        )
    return 1 - _own_reduction(min(award, fra) - claim, params)


def unclaimed_death_factor(
    death_months: int,
    *,
    death_month_known: bool,
    fully_insured_from: int,
    birth_year: int,
    params: SSAParameters,
) -> Fraction:
    """What a worker who died without a claim leaves, as a share of the PIA.

    1 before FRA. From then on the credits of each month "up to but not
    including the month of death", at most to 70.

    ``fully_insured_from`` is the month of age from which on the worker was
    fully insured, and credits count from it at the earliest, as in
    :func:`retired_factor`. A death before it is refused: this benefit
    needs a worker who died fully insured (402(e)(1)).

    ``death_month_known`` is False if only the year of death is known and
    ``death_months`` is :func:`birthday_month`. The death can then be up to
    11 months later. So if the worker was first insured within those 11
    months, the death counts in that month.
    """
    birth_year = _year(birth_year, "birth_year")
    death = _whole(death_months, "death_months")
    insured_from = _whole(fully_insured_from, "fully_insured_from")
    known = _flag(death_month_known, "death_month_known")
    if not known and insured_from - death <= _MOST_MONTHS_AFTER_BIRTHDAY:
        death = max(death, insured_from)
    if death < _AGE_62:
        raise BenefitRuleError(
            "DEATH_BEFORE_62", "a death before 62 has another PIA"
        )
    if death < insured_from:
        raise BenefitRuleError(
            "DEATH_BEFORE_INSURED",
            "a widow or widower needs a worker who died fully insured",
        )
    fra = _retirement_age(birth_year, params)
    months = min(death, _AGE_70) - max(fra, insured_from)
    return 1 + _credit(months, birth_year, params)


def survivor_span(birth_year: int, params: SSAParameters) -> int:
    """Months from 60 to a widow's or widower's own FRA.

    That age goes by the year of turning 60 (416(l)), so the span is 72
    months for births from 1945 to 1956 and 84 from 1962 on. The largest
    reduction, 28.5 percent at 60, spreads evenly over it.

    Births before 1912 are refused. Before 1911 an older rule holds, and
    for 1911 the sources disagree.
    """
    birth_year = _year(birth_year, "birth_year")
    if birth_year < _FIRST_SURVIVOR_BIRTH_YEAR:
        raise BenefitRuleError(
            "BIRTH_YEAR_NOT_COVERED",
            "no span is held for widows and widowers born before 1912",
        )
    _check_order(params.fra_months_by_birth_year, "retirement ages")
    try:
        end = survivor_retirement_age_months(params, birth_year)
    except KeyError:
        raise BenefitRuleError(
            "BIRTH_YEAR_NOT_COVERED",
            "the parameters hold no survivor retirement age for the birth "
            "year",
        ) from None
    return end - _AGE_60


def spouse_excess(
    worker_pia: object,
    own_pia: object,
    own_paid: object,
    own_paid_without_credits: object,
    months_early: int,
    params: SSAParameters,
    *,
    own_benefit_first: bool,
) -> Fraction:
    """What a spouse gets on top of an old-age benefit of their own.

    402(k)(3)(A) takes off the old-age benefit that is really paid. Which
    amount is cut for the months before the spouse's own FRA depends on
    ``own_benefit_first``:

    * True, for an own benefit that began before the spouse's or in the
      same month (POMS RS 00615.250): half of the worker's PIA less the own
      PIA is cut, and the delayed credits in the own benefit come off.
    * False, for a spouse's benefit that began first (RS 00615.240): half
      of the worker's PIA is cut, and the own benefit as paid comes off.

    Nothing is due if the own PIA is half of the worker's or more
    (402(b)(1)(D)). Half of the worker's PIA is rounded down to a dime
    first, as ``original_benefit`` in ``track_b/gross_benefits.py`` does it
    ("the statutory share of the PIA, dime-floored"). Nothing else is
    rounded.

    ``own_paid`` is the own benefit as it's paid, already down to the dime,
    and ``own_paid_without_credits`` is the same before delayed credits:
    the two amounts of ``worker_age_adjusted`` in that file. An own benefit
    that isn't rounded yet can cost a dime: 625 with one month of credits
    is 629.10, not 629.17. A spouse's benefit from 2,000 that began first,
    at full retirement age, then pays 370.90, not 370.80.

    ``months_early`` counts back from FRA to the month in which the
    spouse's benefit began, at most the 60 from 67 to 62. A month of age in
    its place would cut everything, and is refused.
    """
    own_first = _flag(own_benefit_first, "own_benefit_first")
    rates = statutory_rates(params)
    months = _whole(months_early, "months_early")
    if months > _MOST_SPOUSE_MONTHS:
        raise BenefitRuleError(
            "MONTHS_EARLY_TOO_MANY",
            f"months_early must be at most {_MOST_SPOUSE_MONTHS}",
        )
    paid = _amount(own_paid, "own_paid")
    credits = paid - _amount(
        own_paid_without_credits, "own_paid_without_credits"
    )
    if credits < 0:
        raise BenefitRuleError(
            "OWN_PAID_BELOW_BASE",
            "own_paid is less than own_paid_without_credits",
        )
    first = min(months, rates.spouse_bracket_months)
    cut = first * rates.spouse_first + (months - first) * rates.spouse_later
    half = _amount(worker_pia, "worker_pia") * rates.spouse_share
    own = _amount(own_pia, "own_pia")
    if own >= half:
        return Fraction(0)
    half = floor_dime(half)
    if own_first:
        return max(Fraction(0), (half - own) * (1 - cut) - credits)
    return max(Fraction(0), half * (1 - cut) - paid)


class InsuredAnswer(Enum):
    """Whether somebody has the quarters of coverage that a test asks for.

    NO: no benefit, for the worker and for whoever depends on the record.
    UNKNOWN: no amount, and the caller counts it.
    """

    YES = "yes"
    NO = "no"
    UNKNOWN = "unknown"


class InsuredFunction(Protocol):
    """Asked for a person, a month of that person's age and a test.

    For a survivor the month is that of the worker's death. The benefit
    calculator takes one without a default.
    """

    def __call__(
        self, person_id: Hashable, month: int, test: InsuredTest
    ) -> InsuredAnswer: ...


def ask_insured(
    insured: InsuredFunction,
    person_id: Hashable,
    month: int,
    test: InsuredTest,
) -> InsuredAnswer:
    """The answer of ``insured``, refused unless it is an InsuredAnswer.

    A plain True or None would otherwise read as yes or as no. A person is
    a whole number or a text that isn't blank.
    """
    if not _is_integer(person_id) and not (
        isinstance(person_id, str) and person_id.strip()
    ):
        raise BenefitRuleError(
            "PERSON_ID_INVALID",
            "a person must be a whole number or a text that isn't blank",
        )
    if not isinstance(test, InsuredTest):
        raise BenefitRuleError(
            "INSURED_TEST_INVALID", "the test must be an InsuredTest"
        )
    answer = insured(person_id, _whole(month, "month"), test)
    if not isinstance(answer, InsuredAnswer):
        raise BenefitRuleError(
            "INSURED_ANSWER_INVALID", "the answer must be an InsuredAnswer"
        )
    return answer


def quarters_needed_at_death(birth_year: int, death_year: int) -> int:
    """Quarters of coverage that make a worker fully insured at death.

    414(a): one for each calendar year after the year of turning 21, or
    after 1950, and before the year of death or of turning 62, whichever
    is earlier; at least 6 and at most 40. Years in a period of disability
    don't count, and this number holds them. Births before 1913 are
    refused, as men among them come under older rules.
    """
    birth_year = _year(birth_year, "birth_year")
    # ``None`` would read as a worker who lived to 62.
    death_year = _year(death_year, "death_year")
    if birth_year < 1913:
        raise BenefitRuleError(
            "BIRTH_BEFORE_1913", "older rules hold for births before 1913"
        )
    if death_year < birth_year:
        raise BenefitRuleError(
            "DEATH_BEFORE_BIRTH", "the year of death is before the birth year"
        )
    elapsed = statutory_aime.elapsed_years(birth_year, death_year=death_year)
    return min(_MOST_QUARTERS, max(_FEWEST_QUARTERS, elapsed))


def fully_insured_at_death(
    quarters: int | None,
    *,
    birth_year: int,
    death_year: int,
    disability_period: bool,
) -> InsuredAnswer:
    """The rule for a widow's or widower's benefit on a record (402(e)(1)).

    ``quarters`` counts the worker's quarters of coverage up to the death;
    ``None`` is unknown. A period of disability can only lower the number
    needed, so with one a worker with enough is insured all the same and
    one with fewer is unknown, unless there are fewer than 6.
    """
    disabled = _flag(disability_period, "disability_period")
    needed = quarters_needed_at_death(birth_year, death_year)
    if quarters is None:
        return InsuredAnswer.UNKNOWN
    held = _whole(quarters, "quarters")
    if held >= needed:
        return InsuredAnswer.YES
    if disabled and held >= _FEWEST_QUARTERS:
        return InsuredAnswer.UNKNOWN
    return InsuredAnswer.NO
