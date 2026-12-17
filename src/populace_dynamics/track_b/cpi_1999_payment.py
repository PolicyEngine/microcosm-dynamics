"""The July 2001 one-time payment for the December 1999 CPI error.

RS 00601.123 C adds a fixed 2000 payment to seven whole-dollar monthly
increases for 2001. The caller enforces the limit of one payment per
beneficiary across all records (RS 00601.123 B, NOTE). Keep this lump sum
separate from monthly benefits and means-tested income (Pub. L. 106-554
sec. 308(d)).
"""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass
from enum import Enum
from fractions import Fraction

from ._provenance import (
    _computed,
    _construct_declared,
    _sealed_refusal,
    _sealed_result,
    _SealedResult,
    _validated_entry,
)
from .gross_benefits import (
    FamilyConfigurationUnsupported,
    FamilyKind,
    InvalidFamilyInput,
    Role,
    YearMonth,
    _check_role_arguments,
    _dimes,
    _input_year,
)

__all__ = [
    "ChartRow",
    "OneTimePayment",
    "OneTimePaymentUnsupported",
    "OneTimePaymentUnsupportedReason",
    "chart_row",
    "one_time_payment",
    "payment_for_2000",
    "payment_for_2001",
]


class ChartRow(Enum):
    """RS 00601.123 C.2 rows in printed order."""

    WORKER_OR_WIDOW = 1
    WORKER_OR_WIDOW_WITH_DRCS = 2
    THREE_QUARTERS = 3
    HALF = 4


class OneTimePaymentUnsupportedReason(Enum):
    UNNAMED_ROLE = "cpi_1999_unnamed_role"
    PIA_BELOW_CHART = "cpi_1999_pia_below_chart"


@_sealed_refusal(OneTimePaymentUnsupportedReason)
class OneTimePaymentUnsupported(FamilyConfigurationUnsupported):
    """The chart supplies no payment for this role or PIA."""


@_validated_entry
def chart_row(
    kind: FamilyKind,
    role: Role | None,
    *,
    has_delayed_retirement_credits: bool,
) -> ChartRow:
    """Select the 2000 chart row. Use None for the worker's own benefit."""
    if role is None:
        if kind is FamilyKind.SURVIVOR:
            raise InvalidFamilyInput("A survivor record has no worker benefit")
    else:
        _check_role_arguments(role, kind=kind)
    if has_delayed_retirement_credits:
        if role is Role.WIDOW or (
            role is None and kind is FamilyKind.RETIREMENT
        ):
            return ChartRow.WORKER_OR_WIDOW_WITH_DRCS
        raise InvalidFamilyInput(
            "Only retired workers and widow(er)s can claim DRCs"
        )
    if role is None or role is Role.WIDOW:
        return ChartRow.WORKER_OR_WIDOW
    if role is Role.CHILD:
        if kind is FamilyKind.SURVIVOR:
            return ChartRow.THREE_QUARTERS
        return ChartRow.HALF
    if role is Role.SPOUSE:
        return ChartRow.HALF
    # Source conflict us:oasdi-cpi-1999-chart-75-percent-spouse
    # A surviving mother or father caring for a child has a 75% OB.
    if role is Role.MOTHER_FATHER:
        return ChartRow.THREE_QUARTERS
    # Source conflict us:oasdi-cpi-1999-chart-unnamed-roles
    raise _computed(
        OneTimePaymentUnsupported,
        OneTimePaymentUnsupportedReason.UNNAMED_ROLE,
        f"RS 00601.123 C.2 names no row for {role.name}",
    )


# Inclusive upper limits in dollars. Each crossing adds $12.
_PIA_LIMITS = {
    ChartRow.WORKER_OR_WIDOW: (1000, 2000),
    ChartRow.WORKER_OR_WIDOW_WITH_DRCS: (800, 1600, 2400),
    ChartRow.THREE_QUARTERS: (1333, 2667),
    ChartRow.HALF: (2000,),
}


@_validated_entry
def payment_for_2000(row: ChartRow, pia_november_1999: Fraction) -> int:
    """Pay the fixed amount for any month due or paid in 12/99–11/00."""
    pia = _dimes(pia_november_1999, "November 1999 PIA")
    if pia == 0:
        raise InvalidFamilyInput("November 1999 PIA must be positive")
    if pia < 1:
        raise _computed(
            OneTimePaymentUnsupported,
            OneTimePaymentUnsupportedReason.PIA_BELOW_CHART,
            "RS 00601.123 C.2 starts at a November 1999 PIA of $1",
        )
    # Source conflict us:oasdi-cpi-1999-automated-run-chart
    # Use section C for everyone. SSA did not publish the run's breakpoints.
    band = bisect_left(_PIA_LIMITS[row], pia)
    return 12 * (band + 1)


@_validated_entry
def payment_for_2001(mbc_june_2001: Fraction, mbc_july_2001: Fraction) -> int:
    """Pay seven times the whole-dollar MBC increase, zero below $1."""
    if mbc_june_2001 < 0 or mbc_july_2001 < 0:
        raise InvalidFamilyInput("Monthly benefits must be nonnegative")
    # Source conflict us:oasdi-cpi-1999-mbc-difference
    # Section C.3 takes both months as computed, including other changes.
    increase = mbc_july_2001 - mbc_june_2001
    return 7 * int(increase) if increase >= 1 else 0


@_sealed_result
@dataclass(frozen=True)
class OneTimePayment(_SealedResult):
    """Whole dollars by part and in total, with the scheduled payment month."""

    part_2000: int
    part_2001: int
    total: int
    payment_month: YearMonth


@_validated_entry
def one_time_payment(
    *,
    eligibility_year: int,
    row: ChartRow,
    pia_november_1999: Fraction,
    due_december_1999_to_november_2000: bool,
    due_december_2000_to_june_2001: bool,
    mbc_june_2001: Fraction,
    mbc_july_2001: Fraction,
) -> OneTimePayment:
    """Add the two parts for eligibility before 2000 (RS 00601.123 C).

    Each flag means SSA owed or paid a benefit for at least one month in
    that window. The caller enforces one payment per beneficiary across
    records (section B, NOTE). July 2001 is the scheduled month even when
    the total is zero.
    """
    _input_year(eligibility_year, "eligibility_year")
    part_2000 = part_2001 = 0
    if eligibility_year <= 1999:
        if due_december_1999_to_november_2000:
            part_2000 = _payment_for_2000_validated(row, pia_november_1999)
        if due_december_2000_to_june_2001:
            part_2001 = _payment_for_2001_validated(
                mbc_june_2001, mbc_july_2001
            )
    return _computed(
        OneTimePayment,
        part_2000,
        part_2001,
        part_2000 + part_2001,
        _construct_declared(YearMonth, 2001, 7),
    )


_payment_for_2000_validated = payment_for_2000.__wrapped__
_payment_for_2001_validated = payment_for_2001.__wrapped__
