"""RS 00601.122–123 on invented families and the captured COLA history."""

import inspect
import json
from fractions import Fraction as F
from math import ceil, floor

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from populace_dynamics.track_b import cpi_1999_payment as cpi
from populace_dynamics.track_b import gross_benefits as g
from populace_dynamics.track_b.gross_benefits import (
    FamilyKind,
    Role,
    YearMonth,
)
from tests.track_b_arf_recompute_support import source_text
from tests.track_b_gross_benefit_support import TRACK_B_DATA, ssa_params

HISTORY = {
    int(year): F(value)
    for year, value in json.loads(
        (TRACK_B_DATA / "ret_history.json").read_text()
    )["december_cola_percent"].items()
}


@pytest.mark.parametrize(
    "row,pia,amount",
    [
        (1, "1.00", 12),
        (1, "1000.00", 12),
        (1, "1000.10", 24),
        (1, "2000.00", 24),
        (1, "2000.10", 36),
        (2, "1.00", 12),
        (2, "800.00", 12),
        (2, "800.10", 24),
        (2, "1600.00", 24),
        (2, "1600.10", 36),
        (2, "2400.00", 36),
        (2, "2400.10", 48),
        (3, "1.00", 12),
        (3, "1333.00", 12),
        (3, "1333.10", 24),
        (3, "2667.00", 24),
        (3, "2667.10", 36),
        (4, "1.00", 12),
        (4, "2000.00", 12),
        (4, "2000.10", 24),
        (4, "6000.00", 24),  # N/A in the $36 column
    ],
)
def test_chart_edges(row, pia, amount):
    assert cpi.payment_for_2000(cpi.ChartRow(row), F(pia)) == amount


def test_pia_below_chart():
    with pytest.raises(cpi.OneTimePaymentUnsupported) as error:
        cpi.payment_for_2000(cpi.ChartRow(1), F("0.90"))
    assert (
        error.value.reason
        is cpi.OneTimePaymentUnsupportedReason.PIA_BELOW_CHART
    )


@pytest.mark.parametrize("pia", [0, -1, F("1000.01")])
def test_pia_must_be_positive_whole_dimes(pia):
    with pytest.raises(g.InvalidFamilyInput):
        cpi.payment_for_2000(cpi.ChartRow(1), pia)


@pytest.mark.parametrize(
    "july,amount",
    [("1001.89", 0), ("1001.90", 7), ("1004.60", 21), ("999.90", 0)],
)
def test_mbc_difference(july, amount):
    # Increase by $0.99, $1.00 or $3.70, or decrease by $1.00.
    assert cpi.payment_for_2001(F("1000.90"), F(july)) == amount


@pytest.mark.parametrize(
    "year,first,second,parts",
    [
        (2000, True, True, (0, 0)),
        (1999, False, False, (0, 0)),
        (1999, False, True, (0, 21)),
        (1999, True, False, (48, 0)),
        (1998, True, True, (48, 21)),
    ],
)
def test_eligibility_and_windows(year, first, second, parts):
    payment = cpi.one_time_payment(
        eligibility_year=year,
        row=cpi.ChartRow(2),
        pia_november_1999=2500,
        due_december_1999_to_november_2000=first,
        due_december_2000_to_june_2001=second,
        mbc_june_2001=2000,
        mbc_july_2001=F("2003.70"),
    )
    assert (payment.part_2000, payment.part_2001) == parts
    assert payment.total == sum(parts)
    assert payment.payment_month == YearMonth(2001, 7)


def test_most_common_payment():
    """The Q&A gives no role or PIA for $19. This checks consistency only."""
    assert "The most common amount will be $19" in source_text(
        "ssa_cpi_error_qa_2001"
    )
    payment = cpi.one_time_payment(
        eligibility_year=1999,
        row=cpi.ChartRow(1),
        pia_november_1999=1000,
        due_december_1999_to_november_2000=True,
        due_december_2000_to_june_2001=True,
        mbc_june_2001=1059,
        mbc_july_2001=1060,
    )
    assert (payment.part_2000, payment.part_2001, payment.total) == (12, 7, 19)


@pytest.mark.parametrize(
    "kind,role,credits,row",
    [
        (FamilyKind.RETIREMENT, None, False, 1),
        (FamilyKind.RETIREMENT, None, True, 2),
        (FamilyKind.DISABILITY, None, False, 1),
        (FamilyKind.SURVIVOR, Role.WIDOW, False, 1),
        (FamilyKind.SURVIVOR, Role.WIDOW, True, 2),
        (FamilyKind.SURVIVOR, Role.CHILD, False, 3),
        (FamilyKind.SURVIVOR, Role.MOTHER_FATHER, False, 3),
        (FamilyKind.RETIREMENT, Role.CHILD, False, 4),
        (FamilyKind.DISABILITY, Role.CHILD, False, 4),
        (FamilyKind.RETIREMENT, Role.SPOUSE, False, 4),
        (FamilyKind.DISABILITY, Role.SPOUSE, False, 4),
    ],
)
def test_chart_row(kind, role, credits, row):
    assert cpi.chart_row(
        kind, role, has_delayed_retirement_credits=credits
    ) is cpi.ChartRow(row)


@pytest.mark.parametrize(
    "kind,role",
    [
        (FamilyKind.RETIREMENT, Role.SPOUSE_CHILD_IN_CARE),
        (FamilyKind.DISABILITY, Role.DIVORCED_SPOUSE),
        (FamilyKind.SURVIVOR, Role.SURVIVING_DIVORCED_SPOUSE),
        (FamilyKind.SURVIVOR, Role.DISABLED_WIDOW),
        (FamilyKind.SURVIVOR, Role.PARENT),
    ],
)
def test_unnamed_role(kind, role):
    with pytest.raises(cpi.OneTimePaymentUnsupported) as error:
        cpi.chart_row(kind, role, has_delayed_retirement_credits=False)
    assert (
        error.value.reason is cpi.OneTimePaymentUnsupportedReason.UNNAMED_ROLE
    )
    assert role.name in error.value.detail


@pytest.mark.parametrize(
    "kind,role,credits",
    [
        (FamilyKind.SURVIVOR, None, False),
        (FamilyKind.SURVIVOR, Role.SPOUSE, False),
        (FamilyKind.RETIREMENT, Role.WIDOW, True),
        (FamilyKind.DISABILITY, Role.PARENT, False),
        (FamilyKind.DISABILITY, None, True),
        (FamilyKind.SURVIVOR, Role.MOTHER_FATHER, True),
        (FamilyKind.SURVIVOR, Role.CHILD, True),
        (FamilyKind.RETIREMENT, Role.SPOUSE, True),
        (FamilyKind.DISABILITY, Role.CHILD, True),
        (FamilyKind.SURVIVOR, Role.DISABLED_WIDOW, True),
        (FamilyKind.RETIREMENT, None, 1),
    ],
)
def test_incompatible_role_or_credits(kind, role, credits):
    with pytest.raises(g.InvalidFamilyInput):
        cpi.chart_row(kind, role, has_delayed_retirement_credits=credits)


@pytest.mark.parametrize(
    "month,paid",
    [
        (YearMonth(1999, 11), ()),
        (YearMonth(1999, 12), (F("2.4"),)),
        (YearMonth(2001, 6), (F("2.4"), F("3.5"))),
        (YearMonth(2001, 7), (F("2.5"), F("3.5"))),
    ],
)
def test_paid_boundaries(month, paid):
    due = g.applicable_cola_percents(1999, month, HISTORY)
    assert g.cola_percents_as_paid(due, 1999, month) == paid
    # G rejects a payment year before eligibility, even for an empty series.
    if month.year == 1999:
        with pytest.raises(g.InvalidFamilyInput):
            g.cola_percents_as_paid((), 2000, month)
    else:
        later = g.applicable_cola_percents(2000, month, HISTORY)
        assert g.cola_percents_as_paid(later, 2000, month) == (F("3.5"),)


def test_only_corrected_december_1999_changes():
    june = YearMonth(2001, 6)
    due = (F(3), F("2.5"))
    assert g.cola_percents_as_paid(due, 1999, june) == due
    assert g.cola_percents_as_paid(due[1:], 2000, june) == due[1:]


@pytest.mark.parametrize("rates", [(F("2.5"),), (0, F("2.5"), F("3.5"))])
def test_misaligned_colas(rates):
    with pytest.raises(g.InvalidFamilyInput):
        g.cola_percents_as_paid(rates, 1999, YearMonth(2001, 6))


@settings(deadline=None)
@given(
    eligibility=st.integers(1983, 1999),
    year=st.integers(1999, 2003),
    month=st.integers(1, 12),
)
def test_paid_and_due_agree_except_for_december_1999(eligibility, year, month):
    benefit_month = YearMonth(year, month)
    due = g.applicable_cola_percents(eligibility, benefit_month, HISTORY)
    paid = g.cola_percents_as_paid(due, eligibility, benefit_month)
    changes = [
        (eligibility + index, old, new)
        for index, (old, new) in enumerate(zip(due, paid, strict=True))
        if old != new
    ]
    if (1999, 12) <= (year, month) <= (2001, 6):
        assert changes == [(1999, F("2.5"), F("2.4"))]
    else:
        assert changes == []


def test_deconversion_for_every_november_dime():
    text = source_text("poms_rs_00601_122")
    assert (
        "Divide the 06/01 PIA or maximum by 1.035 b. Round up to dime "
        "c. Divide the answer by 1.024 d. Round up to dime"
    ) in text
    assert (
        "Multiply the deconverted 11/99 PIA or maximum by 1.025 "
        "b. Round down to dime c. Multiply the answer by 1.035 "
        "d. Round down to dime"
    ) in text
    # Do the manual steps in integer dimes, rounding after each operation.
    due = (F("2.5"), F("3.5"))
    paid = g.cola_percents_as_paid(due, 1999, YearMonth(2001, 6))
    for dimes in range(1, 60_001):
        november = F(dimes, 10)
        june = g.increase_by_colas(november, paid) * 10
        december_1999 = ceil(june / F("1.035"))
        recovered = ceil(december_1999 / F("1.024"))
        assert recovered == dimes
        corrected = floor(recovered * F("1.025"))
        july = floor(corrected * F("1.035"))
        assert F(july, 10) == g.increase_by_colas(november, due)


def test_retired_worker_family():
    # Invented January 1936 birth, FRA in January 2001. December 1998's
    # 1.3% brings the eligibility PIA of $987.20 to $1,000.00.
    params = ssa_params()

    def worker_mbc(month):
        due = g.applicable_cola_percents(1998, month, HISTORY)
        record = g.WorkerRecord(
            FamilyKind.RETIREMENT,
            eligibility_year=1998,
            eligibility_pia=F("987.20"),
            cola_percents=(
                g.cola_percents_as_paid(due, 1998, month)
                if month.month == 6
                else due
            ),
            worker_birth_year=1936,
        )
        family = g.family_benefits(
            g.record_state(record, params),
            (g.Beneficiary("child", Role.CHILD),),
            payment_month=month,
            params=params,
            standalone=True,
        )
        return family.worker_benefit

    june = worker_mbc(YearMonth(2001, 6))
    july = worker_mbc(YearMonth(2001, 7))
    assert (june, july) == (F("1059.80"), F("1060.80"))
    assert cpi.payment_for_2001(june, july) == 7


@pytest.mark.parametrize(
    "month,paid,due",
    [
        (YearMonth(2000, 1), F("627.80"), F("628.40")),
        (YearMonth(2000, 12), F("649.70"), F("650.30")),
        (YearMonth(2001, 6), F("649.70"), F("650.30")),
        (YearMonth(2001, 7), F("650.30"), F("650.30")),
    ],
)
def test_recompute_1334_witness(month, paid, due):
    """An invented worker eligible in 1991 whose recomputation for 1999
    earnings, effective January 2000, sets a base of $498.70.

    SSA's ANYPIA calculator, run on the same earnings, puts the PIA in force
    at $627.80 in January 2000 and at $649.70 in December 2000: $627.80
    times 1.035, floored to the dime. Those are the amounts paid, with 2.4%
    for December 1999. The amounts due take 2.5% and run $0.60 higher, and
    the two agree from July 2001.
    """
    base = F("498.70")
    colas = g.applicable_cola_percents(1991, month, HISTORY)
    as_paid = g.cola_percents_as_paid(colas, 1991, month)
    assert g.increase_by_colas(base, as_paid) == paid
    assert g.increase_by_colas(base, colas) == due
    if month == YearMonth(2000, 12):
        assert paid == g.floor_dime(F("627.80") * F("1.035"))


def test_chart_text():
    # Match the whole table so each cell stays in its row and column.
    assert (
        "Beneficiary $12 if PIA is $24 if PIA is $36 if PIA is "
        "Disabled Worker, or Retired Worker (no DRCs), or Widow(er) (no DRCs) "
        "$1-1,000.00 $1,000.10-2,000 over $2000 "
        "Retired Worker with DRCs, or Widow(er) with DRCs "
        "$1-800.00 $800.10-1,600.00 $1,600.10-2,400 ($48 if over $2400) "
        "Surviving Child, or Spouse (75% OB) "
        "$1-1,333.00 $1,333.10-2,667 over $2,667 "
        "Child, or Aged Spouse (50% OB) $1-2,000 Over $2,000 N/A"
    ) in source_text("poms_rs_00601_123")


@pytest.mark.parametrize(
    "function,decision,conflict",
    [
        (
            cpi.payment_for_2000,
            "band = bisect_left(_PIA_LIMITS[row], pia)",
            "automated-run-chart",
        ),
        (
            cpi.payment_for_2001,
            "increase = mbc_july_2001 - mbc_june_2001",
            "mbc-difference",
        ),
        (
            cpi.chart_row,
            "if role is Role.MOTHER_FATHER:",
            "chart-75-percent-spouse",
        ),
        (cpi.chart_row, "raise _computed(", "chart-unnamed-roles"),
    ],
)
def test_source_conflict_markers(function, decision, conflict):
    lines = [line.strip() for line in inspect.getsource(function).splitlines()]
    index = lines.index(decision)
    assert (
        f"# Source conflict us:oasdi-cpi-1999-{conflict}"
        in lines[max(0, index - 4) : index]
    )
