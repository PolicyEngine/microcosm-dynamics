"""The one-time payment for the December 1999 CPI error.

Compute the amount and scheduled month. SSA's July 12, 2001 release set
delivery for July 16. The module does not model holds for certain LAF
statuses (RS 00601.123 C.4-5). The caller limits each beneficiary to one payment
across records (section B, NOTE) and keeps it separate from monthly
benefits. Pub. L. 106-554 sec. 308(d) disregards it when determining
income under title VIII of the Social Security Act or any applicable
federal means-tested benefit program.

For each monthly benefit credited (MBC), apply the deductions under
sections 203(b) and 1840(a)(1) before rounding down under 215(g). G's
ordinary whole-dollar fields suffice only without deductions. For an
auxiliary, use whole_dollar_auxiliary from family_benefits_after_deductions
if G accounts for all deductions. Otherwise subtract any remaining
deductions from auxiliary_payable or worker_benefit and call whole_dollars.
G leaves the worker's own benefit gross even after auxiliary deductions.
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
    _WIDOW_ROLES,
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
    MBC_DIFFERENCE_NOT_POSITIVE = "cpi_1999_mbc_difference_not_positive"


@_sealed_refusal(OneTimePaymentUnsupportedReason)
class OneTimePaymentUnsupported(FamilyConfigurationUnsupported):
    """Section C leaves the payment amount unresolved."""


@_validated_entry
def chart_row(
    kind: FamilyKind,
    role: Role | None,
    *,
    has_delayed_retirement_credits: bool,
) -> ChartRow:
    """Select the 2000 chart row. Use None for the worker's own benefit.

    RS 00615.010 includes divorced spouses (B6/BR) among aged spouses.
    RS 00615.301 A includes all D and W widow(er)s and A.3 counts the
    deceased worker's DRCs. RS 00615.682 identifies B6/BR, D6/DC and W6/WR.
    """
    if role is None:
        if kind is FamilyKind.SURVIVOR:
            raise InvalidFamilyInput("A survivor record has no worker benefit")
    else:
        _check_role_arguments(role, kind=kind)
    if has_delayed_retirement_credits:
        if role in _WIDOW_ROLES or (
            role is None and kind is FamilyKind.RETIREMENT
        ):
            return ChartRow.WORKER_OR_WIDOW_WITH_DRCS
        raise InvalidFamilyInput(
            "Only retired workers and widow(er)s can claim DRCs"
        )
    if role is None or role in _WIDOW_ROLES:
        return ChartRow.WORKER_OR_WIDOW
    if role is Role.CHILD:
        if kind is FamilyKind.SURVIVOR:
            return ChartRow.THREE_QUARTERS
        return ChartRow.HALF
    if role in (Role.SPOUSE, Role.DIVORCED_SPOUSE):
        return ChartRow.HALF
    # Source conflict us:oasdi-cpi-1999-chart-75-percent-spouse
    # A surviving mother or father caring for a child has a 75% OB.
    if role is Role.MOTHER_FATHER:
        return ChartRow.THREE_QUARTERS
    # Source conflict us:oasdi-cpi-1999-chart-unnamed-roles
    # RS 00615.010 separates B2/BY spouses with a child in care from
    # aged spouses. The chart names neither B2/BY spouses nor parents.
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
    return _chart_payment(row, _november_pia(pia_november_1999))


def _november_pia(pia_november_1999: Fraction) -> Fraction:
    pia = _dimes(pia_november_1999, "November 1999 PIA")
    if pia == 0:
        raise InvalidFamilyInput("November 1999 PIA must be positive")
    return pia


def _chart_payment(row: ChartRow, pia: Fraction) -> int:
    if pia < 1:
        raise _computed(
            OneTimePaymentUnsupported,
            OneTimePaymentUnsupportedReason.PIA_BELOW_CHART,
            "RS 00601.123 C.2 starts at a November 1999 PIA of $1",
        )
    # Source conflict us:oasdi-cpi-1999-automated-run-chart
    # Use section C for everyone. Neither SSA's 2001 Q&A nor RRB RCM
    # 6.8.65 gives the automated run's breakpoints.
    band = bisect_left(_PIA_LIMITS[row], pia)
    return 12 * (band + 1)


@_validated_entry
def payment_for_2001(
    *,
    mbc_june_2001: int,
    mbc_july_2001_before_correction: int,
    mbc_july_2001: int,
) -> int:
    """Test the COLA alone, then use the full June-to-July difference.

    Supply June as paid (mbc_june_2001) and July twice, once with the
    2.4% December 1999 rate (mbc_july_2001_before_correction) and once
    with the corrected 2.5% (mbc_july_2001). For all three MBCs, round
    down to whole dollars after the deductions in section 215(g). Use
    G's ordinary whole-dollar fields only without deductions. Use
    whole_dollar_auxiliary from family_benefits_after_deductions if it
    covers all deductions. Otherwise deduct any remaining amounts from
    worker_benefit or auxiliary_payable before rounding down.

    If the correction adds less than $1 in July, pay zero. Otherwise
    subtract June from corrected July and pay seven times the difference,
    even when another July change supplies part of it. Refuse if another
    change leaves corrected July no higher than June.
    """
    changes = _mbc_changes(
        mbc_june_2001, mbc_july_2001_before_correction, mbc_july_2001
    )
    return _mbc_payment(*changes)


def _mbc_changes(june: int, july_before: int, july: int) -> tuple[int, int]:
    # Source conflict us:oasdi-cpi-1999-mbc-whole-dollars
    # C.3 drops cents but does not define MBC. SSA's 2001 Q&A and
    # RS 00605.407 B point to whole dollars after 215(g) rounding.
    if min(june, july_before, july) < 0:
        raise InvalidFamilyInput("Monthly benefits must be nonnegative")
    return july - july_before, july - june


def _mbc_payment(cola_increase: int, difference: int) -> int:
    if cola_increase < 1:
        return 0
    # Source conflict us:oasdi-cpi-1999-mbc-difference
    # C.3 says the June-to-July difference is always multiplied by seven,
    # with no exception for another July change. It doesn't say what to pay
    # when that change leaves no increase.
    if difference < 1:
        raise _computed(
            OneTimePaymentUnsupported,
            OneTimePaymentUnsupportedReason.MBC_DIFFERENCE_NOT_POSITIVE,
            "RS 00601.123 C.3 does not specify a positive amount when the "
            "correction raises July's MBC but July does not exceed June.",
        )
    return 7 * difference


@_sealed_result
@dataclass(frozen=True)
class OneTimePayment(_SealedResult):
    """Whole-dollar parts, total and the month SSA scheduled for payment.

    SSA scheduled delivery for July 16, 2001. The module does not model
    LAF holds under RS 00601.123 C.4-5.
    """

    part_2000: int
    part_2001: int
    total: int
    payment_month: YearMonth


@_validated_entry
def one_time_payment(
    *,
    eligibility_year: int,
    row: ChartRow | None,
    pia_november_1999: Fraction,
    due_december_1999_to_november_2000: bool,
    due_december_2000_to_june_2001: bool,
    mbc_june_2001: int,
    mbc_july_2001_before_correction: int,
    mbc_july_2001: int,
) -> OneTimePayment:
    """Add the two parts for eligibility before 2000 (RS 00601.123 C).

    Supply June as paid (mbc_june_2001) and July twice, once with the
    2.4% December 1999 rate (mbc_july_2001_before_correction) and once
    with the corrected 2.5% (mbc_july_2001). For all three MBCs, round
    down to whole dollars after the deductions in section 215(g). Use
    G's ordinary whole-dollar fields only without deductions. Use
    whole_dollar_auxiliary from family_benefits_after_deductions if it
    covers all deductions. Otherwise deduct any remaining amounts from
    worker_benefit or auxiliary_payable before rounding down.

    For the 2001 part, test whether the COLA alone adds at least $1 in
    July. If not, pay zero for 2001. If so, pay seven times the June-to-July
    difference, and refuse one below $1.

    C.2 needs a chart row only for a month in December 1999 to November
    2000. Without one, C.2 goes straight to C.3, so row may be None, as for
    a role the chart doesn't name.

    Each flag means SSA owed or paid a benefit for at least one month in
    that window. After the public type checks, the calculation reads no
    amounts for a window with no month due or paid, and none at all for
    eligibility after 1999. Input errors precede refusals. When both parts
    would refuse, the 2000 refusal comes first.

    The caller enforces one payment per beneficiary across records (B, NOTE).
    July 2001 is the scheduled month even when the total is zero.
    """
    _input_year(eligibility_year, "eligibility_year")
    part_2000 = part_2001 = 0
    if eligibility_year <= 1999:
        pia = changes = None
        if due_december_1999_to_november_2000:
            if row is None:
                raise InvalidFamilyInput("The 2000 part needs a chart row")
            pia = _november_pia(pia_november_1999)
        if due_december_2000_to_june_2001:
            changes = _mbc_changes(
                mbc_june_2001, mbc_july_2001_before_correction, mbc_july_2001
            )
        if pia is not None:
            part_2000 = _chart_payment(row, pia)
        if changes is not None:
            part_2001 = _mbc_payment(*changes)
    return _computed(
        OneTimePayment,
        part_2000,
        part_2001,
        part_2000 + part_2001,
        _construct_declared(YearMonth, 2001, 7),
    )
