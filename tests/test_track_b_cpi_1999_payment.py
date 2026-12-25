"""Invented cases for the December 1999 CPI correction and July 2001 payment."""

import inspect
import itertools
import re
from datetime import date
from fractions import Fraction as F
from functools import partial
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from populace_dynamics.track_b import arf
from populace_dynamics.track_b import cpi_1999_payment as cpi
from populace_dynamics.track_b import gross_benefits as g
from populace_dynamics.track_b import recompute as r
from tests.test_track_b_recompute import HISTORICAL_COLAS as HISTORY
from tests.track_b_arf_recompute_support import source_text
from tests.track_b_gross_benefit_support import source_text as g_source_text
from tests.track_b_gross_benefit_support import ssa_params

Reason = cpi.OneTimePaymentUnsupportedReason


def test_chart_categories():
    spouse = source_text("poms_rs_00615_010")
    assert "Aged Spouse (B, B1, B6, BR)" in spouse
    assert "RIB and Unreduced Spouse's Benefits (A, B2 or BY)" in spouse
    widow = g_source_text("poms_rs_00615_301")
    assert (
        "Widow(er) benefits are benefits paid to those with a BIC of D or W "
        "(any subscript)."
    ) in widow
    assert "Deemed Life PIA (Including DRCs" in widow
    assert (
        "A divorced spouse (B6/BR), surviving divorced spouse (D6/DC), "
        "or disabled surviving divorced spouse (W6/WR) is never reduced "
        "for the maximum."
    ) in g_source_text("poms_rs_00615_682")


def test_mbc_sources():
    section = source_text("poms_rs_00601_123")
    assert (
        "Does the 07/01 COLA increase the beneficiary's Monthly Benefit "
        "Credited (MBC) by at least $1"
    ) in section
    assert (
        "The amount payable is determined by taking the difference between "
        "the MBC for 06/2001 and 07/2001. Truncate at the decimal "
        "(drop the cents) and multiply by seven."
    ) in section
    assert (
        "the difference between the 06/01 and 07/01 benefits is always "
        "multiplied by seven. This will result in payments of $7, $14, or "
        "$21."
    ) in section
    rounding = source_text("poms_rs_00605_407")
    assert "The MBA increases and the MBC stays the same" in rounding
    assert "The decrease in the MBC is caused by rounding." in rounding
    answers = source_text("ssa_cpi_error_qa_2001")
    assert "round benefits to the next lower whole dollar" in answers
    assert (
        "an amount for 2001 equal to the difference between their "
        '"old" 2001 benefit amount and their "new" 2001 benefit amount for '
        "each of the seven months between January 2001 and July 2001"
    ) in answers
    assert (
        "if their new benefit is $1 higher, they will receive $7 for 2001"
        in answers
    )
    assert "A very few individuals received $4 per month less." in answers
    assert "The most common amount will be $19" in answers


@pytest.mark.parametrize(
    "function,decision,suffix",
    [
        (
            cpi._chart_payment,
            "band = bisect_left(_PIA_LIMITS[row], pia)",
            "automated-run-chart",
        ),
        (
            cpi._mbc_changes,
            "if min(june, july_before, july) < 0:",
            "mbc-whole-dollars",
        ),
        (cpi._mbc_payment, "if difference < 1:", "mbc-difference"),
        (
            cpi.chart_row,
            "if role is Role.MOTHER_FATHER:",
            "chart-75-percent-spouse",
        ),
        (cpi.chart_row, "raise _computed(", "chart-unnamed-roles"),
    ],
)
def test_source_conflict_markers(function, decision, suffix):
    code = Path(cpi.__file__).read_text()
    note = (
        Path(__file__).parents[1] / "docs/design/track_b_r3_arf_recompute.md"
    ).read_text()
    marker = "us:oasdi-cpi-1999-" + suffix
    assert code.count("Source conflict " + marker) == 1
    assert note.count(marker) == 1
    lines = [line.strip() for line in inspect.getsource(function).splitlines()]
    index = lines.index(decision)
    assert f"# Source conflict {marker}" in lines[max(0, index - 4) : index]


def test_every_marker_has_its_reading_in_the_note():
    code = Path(cpi.__file__).read_text()
    note = (
        Path(__file__).parents[1] / "docs/design/track_b_r3_arf_recompute.md"
    ).read_text()
    marked = re.findall(r"Source conflict (us:oasdi-[a-z0-9-]+)", code)
    assert sorted(marked) == sorted(
        re.findall(r"^- `(us:oasdi-cpi-1999-[a-z0-9-]+)`", note, re.MULTILINE)
    )
    assert len(marked) == 5


# Each pair gives the result without and with DRCs. The columns are
# retirement, disability and survivor, in that order.
INVALID = g.InvalidFamilyInput
UNNAMED = cpi.OneTimePaymentUnsupported
ROLE_ROWS = {
    None: ((1, 2), (1, INVALID), (INVALID, INVALID)),
    g.Role.SPOUSE: ((4, INVALID), (4, INVALID), (INVALID, INVALID)),
    g.Role.DIVORCED_SPOUSE: ((4, INVALID), (4, INVALID), (INVALID, INVALID)),
    g.Role.SPOUSE_CHILD_IN_CARE: (
        (UNNAMED, INVALID),
        (UNNAMED, INVALID),
        (INVALID, INVALID),
    ),
    g.Role.CHILD: ((4, INVALID), (4, INVALID), (3, INVALID)),
    g.Role.WIDOW: ((INVALID, INVALID), (INVALID, INVALID), (1, 2)),
    g.Role.SURVIVING_DIVORCED_SPOUSE: (
        (INVALID, INVALID),
        (INVALID, INVALID),
        (1, 2),
    ),
    g.Role.DISABLED_WIDOW: ((INVALID, INVALID), (INVALID, INVALID), (1, 2)),
    g.Role.DISABLED_SURVIVING_DIVORCED_SPOUSE: (
        (INVALID, INVALID),
        (INVALID, INVALID),
        (1, 2),
    ),
    g.Role.MOTHER_FATHER: (
        (INVALID, INVALID),
        (INVALID, INVALID),
        (3, INVALID),
    ),
    g.Role.PARENT: (
        (INVALID, INVALID),
        (INVALID, INVALID),
        (UNNAMED, INVALID),
    ),
}
KINDS = (
    g.FamilyKind.RETIREMENT,
    g.FamilyKind.DISABILITY,
    g.FamilyKind.SURVIVOR,
)


@pytest.mark.parametrize("kind", list(g.FamilyKind))
@pytest.mark.parametrize("role", [None, *g.Role])
@pytest.mark.parametrize("credits", [False, True])
def test_chart_row(kind, role, credits):
    expected = ROLE_ROWS[role][KINDS.index(kind)][credits]
    if isinstance(expected, int):
        assert cpi.chart_row(
            kind, role, has_delayed_retirement_credits=credits
        ) is cpi.ChartRow(expected)
    else:
        with pytest.raises(expected) as error:
            cpi.chart_row(kind, role, has_delayed_retirement_credits=credits)
        if expected is UNNAMED:
            assert error.value.reason is Reason.UNNAMED_ROLE
            assert role.name in error.value.detail


@pytest.mark.parametrize("credits", [0, 1, None])
def test_credits_flag_must_be_boolean(credits):
    with pytest.raises(g.InvalidFamilyInput):
        cpi.chart_row(
            g.FamilyKind.RETIREMENT,
            None,
            has_delayed_retirement_credits=credits,
        )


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


def test_half_row_has_no_third_amount():
    # Row 4's $36 column reads N/A, so any PIA over $2,000 pays $24.
    assert cpi.payment_for_2000(cpi.ChartRow.HALF, 6000) == 24


@pytest.mark.parametrize(
    "row,limit,amount",
    [
        (1, 1000, 12),
        (1, 2000, 24),
        (2, 800, 12),
        (2, 1600, 24),
        (2, 2400, 36),
        (3, 1333, 12),
        (3, 2667, 24),
        (4, 2000, 12),
    ],
)
@pytest.mark.parametrize("dimes", [-1, 0, 1])
def test_inclusive_chart_limits(row, limit, amount, dimes):
    pia = limit + F(dimes, 10)
    assert cpi.payment_for_2000(cpi.ChartRow(row), pia) == amount + (
        12 if dimes > 0 else 0
    )


@pytest.mark.parametrize("row", list(cpi.ChartRow))
def test_chart_starts_at_one_dollar(row):
    assert cpi.payment_for_2000(row, 1) == 12
    with pytest.raises(cpi.OneTimePaymentUnsupported) as error:
        cpi.payment_for_2000(row, F("0.90"))
    assert error.value.reason is Reason.PIA_BELOW_CHART


@pytest.mark.parametrize("pia", [-1, 0, F("1.01")])
def test_invalid_november_pia(pia):
    with pytest.raises(g.InvalidFamilyInput):
        cpi.payment_for_2000(cpi.ChartRow.HALF, pia)
    with pytest.raises(g.InvalidFamilyInput):
        payment(pia_november_1999=pia)


def mbcs(june, before, july):
    return dict(
        mbc_june_2001=june,
        mbc_july_2001_before_correction=before,
        mbc_july_2001=july,
    )


def payment(**overrides):
    inputs = dict(
        eligibility_year=1998,
        row=cpi.ChartRow.WORKER_OR_WIDOW,
        pia_november_1999=800,
        due_december_1999_to_november_2000=True,
        due_december_2000_to_june_2001=True,
        **mbcs(847, 847, 848),
    )
    return cpi.one_time_payment(**(inputs | overrides))


def assert_mbc_refusal(amounts, **overrides):
    """Both functions refuse, with the same public reason and detail."""
    for compute in (cpi.payment_for_2001, partial(payment, **overrides)):
        with pytest.raises(cpi.OneTimePaymentUnsupported) as error:
            compute(**amounts)
        reason = error.value.reason
        assert reason is Reason.MBC_DIFFERENCE_NOT_POSITIVE
        assert reason.value == "cpi_1999_mbc_difference_not_positive"
        assert error.value.detail == (
            "RS 00601.123 C.3 does not specify a positive amount when the "
            "correction raises July's MBC but July does not exceed June."
        )


@pytest.mark.parametrize(
    "june,before,july,part",
    [
        (1000, 1000, 1001, 7),
        (1000, 1000, 1002, 14),
        (1000, 1000, 1003, 21),
        (163, 164, 165, 14),
        (406, 408, 409, 21),
        (1000, 1002, 1003, 21),
        (1000, 999, 1001, 7),
        (1000, 1001, 1003, 21),
        (0, 0, 1, 7),
        (0, 0, 0, 0),
        (1000, 1000, 1000, 0),
        (405, 408, 408, 0),
        (1000, 1000, 999, 0),
        (1000, 998, 999, None),
        (1000, 999, 1000, None),
        (1000, 1000, 1004, 28),
        (4239, 4239, 4243, 28),
        (1000, 1000, 1005, 35),
        (1000, 1001, 1004, 28),
        (1000, 1003, 1004, 28),
        (1000, 999, 1004, 28),
        (460, 536, 537, 539),
    ],
)
def test_payment_for_2001(june, before, july, part):
    amounts = mbcs(june, before, july)
    if part is None:
        assert_mbc_refusal(amounts)
    else:
        assert cpi.payment_for_2001(**amounts) == part
        result = payment(**amounts)
        assert (result.part_2000, result.part_2001, result.total) == (
            12,
            part,
            12 + part,
        )


def test_every_small_mbc_triple():
    """The correction decides whether C.3 pays, and the difference how much."""
    refused = 0
    for june, before, july in itertools.product(range(12), repeat=3):
        amounts = mbcs(june, before, july)
        if july <= before:
            assert cpi.payment_for_2001(**amounts) == 0, amounts
        elif july > june:
            part = cpi.payment_for_2001(**amounts)
            assert part == 7 * (july - june), amounts
        else:
            refused += 1
            with pytest.raises(cpi.OneTimePaymentUnsupported):
                cpi.payment_for_2001(**amounts)
    assert refused == sum(july * (12 - july) for july in range(12))


@pytest.mark.parametrize("field", list(mbcs(0, 0, 0)))
@pytest.mark.parametrize("bad", [-1, F("1000.10")])
def test_invalid_mbc(field, bad):
    amounts = mbcs(1000, 1000, 1001)
    amounts[field] = bad
    for compute in (cpi.payment_for_2001, payment):
        with pytest.raises(g.InvalidFamilyInput):
            compute(**amounts)


@pytest.mark.parametrize("year", [0, 10000])
def test_invalid_year(year):
    with pytest.raises(g.InvalidFamilyInput):
        payment(eligibility_year=year)


def test_invalid_july_precedes_below_chart_refusal():
    with pytest.raises(g.InvalidFamilyInput):
        payment(pia_november_1999=F("0.90"), **mbcs(100, 100, -1))


def test_below_chart_precedes_mbc_difference_refusal():
    with pytest.raises(cpi.OneTimePaymentUnsupported) as error:
        payment(pia_november_1999=F("0.90"), **mbcs(1000, 999, 1000))
    assert error.value.reason is Reason.PIA_BELOW_CHART


@pytest.mark.parametrize(
    "pia,amounts,expected",
    [
        (2500, (2000, 2000, 2003), (48, 21, 69)),
        (900, (847, 847, 848), (24, 7, 31)),
    ],
)
def test_combined_payment_uses_drc_row(pia, amounts, expected):
    result = payment(
        row=cpi.ChartRow.WORKER_OR_WIDOW_WITH_DRCS,
        pia_november_1999=pia,
        **mbcs(*amounts),
    )
    assert (result.part_2000, result.part_2001, result.total) == expected


@pytest.mark.parametrize(
    "year,first,second,expected",
    [
        (1998, True, False, (12, 0, 12)),
        (1998, False, True, (0, 7, 7)),
        (2000, True, True, (0, 0, 0)),
    ],
)
def test_inactive_windows_ignore_positive_amounts(
    year, first, second, expected
):
    result = payment(
        eligibility_year=year,
        due_december_1999_to_november_2000=first,
        due_december_2000_to_june_2001=second,
    )
    assert (result.part_2000, result.part_2001, result.total) == expected
    assert result.payment_month == g.YearMonth(2001, 7)


@pytest.mark.parametrize(
    "first,second",
    [(False, False), (False, True), (True, False), (True, True)],
)
def test_only_due_windows_read_amounts(first, second):
    result = payment(
        due_december_1999_to_november_2000=first,
        due_december_2000_to_june_2001=second,
        pia_november_1999=800 if first else -1,
        **(mbcs(847, 847, 848) if second else mbcs(-1, -1, -1)),
    )
    assert result.part_2000 == (12 if first else 0)
    assert result.part_2001 == (7 if second else 0)
    assert result.total == result.part_2000 + result.part_2001
    assert result.payment_month == g.YearMonth(2001, 7)


def test_later_eligibility_ignores_both_windows():
    result = payment(
        eligibility_year=2000, pia_november_1999=-1, **mbcs(-1, -1, -1)
    )
    assert (result.part_2000, result.part_2001, result.total) == (0, 0, 0)
    assert result.payment_month == g.YearMonth(2001, 7)


@pytest.mark.parametrize(
    "kind,role,amounts",
    [
        (g.FamilyKind.SURVIVOR, g.Role.PARENT, (699, 699, 700)),
        (
            g.FamilyKind.RETIREMENT,
            g.Role.SPOUSE_CHILD_IN_CARE,
            (434, 434, 435),
        ),
    ],
)
def test_2001_part_needs_no_chart_row(kind, role, amounts):
    """C.2 sends a beneficiary with no month in its window straight to C.3."""
    assert (
        "If No - the beneficiary is not due a one-time payment based on 2000. "
        "Go to Step #3"
    ) in source_text("poms_rs_00601_123")
    with pytest.raises(cpi.OneTimePaymentUnsupported) as error:
        cpi.chart_row(kind, role, has_delayed_retirement_credits=False)
    assert error.value.reason is Reason.UNNAMED_ROLE
    result = payment(
        row=None, due_december_1999_to_november_2000=False, **mbcs(*amounts)
    )
    assert (result.part_2000, result.part_2001, result.total) == (0, 7, 7)


def test_no_month_due_and_no_chart_row_pays_nothing():
    """A child first entitled in July 2001 was due no month before it.

    So June is $0 and July $435. Without the due month C.3 asks for, seven
    times that difference isn't owed.
    """
    late = partial(
        payment,
        row=None,
        due_december_1999_to_november_2000=False,
        **mbcs(0, 434, 435),
    )
    result = late(due_december_2000_to_june_2001=False)
    assert (result.part_2000, result.part_2001, result.total) == (0, 0, 0)
    # With the same amounts and one qualifying month, the model pays $3,045.
    assert late(due_december_2000_to_june_2001=True).total == 7 * 435


def test_2000_part_needs_a_chart_row():
    with pytest.raises(g.InvalidFamilyInput, match="needs a chart row"):
        payment(row=None)
    assert payment(row=None, eligibility_year=2000).total == 0


R98, PAID, DUE, R00 = map(F, ("1.3", "2.4", "2.5", "3.5"))


@pytest.mark.parametrize(
    "year,month,due,paid",
    [
        (1998, (1999, 11), (R98,), (R98,)),
        (1998, (1999, 12), (R98, DUE), (R98, PAID)),
        (1998, (2001, 6), (R98, DUE, R00), (R98, PAID, R00)),
        (1998, (2001, 7), (R98, DUE, R00), (R98, DUE, R00)),
        (1999, (1999, 11), (), ()),
        (1999, (1999, 12), (DUE,), (PAID,)),
        (1999, (2001, 6), (DUE, R00), (PAID, R00)),
        (1999, (2001, 7), (DUE, R00), (DUE, R00)),
        (2000, (2000, 1), (), ()),
        (2000, (2001, 6), (DUE,), (DUE,)),  # synthetic 2.5% for December 2000
    ],
)
def test_paid_boundaries(year, month, due, paid):
    assert g.cola_percents_as_paid(due, year, g.YearMonth(*month)) == paid


@pytest.mark.parametrize("month", [1, 11, 12])
def test_payment_year_before_eligibility(month):
    # G rejects it even for an empty series.
    with pytest.raises(g.InvalidFamilyInput):
        g.cola_percents_as_paid((), 2000, g.YearMonth(1999, month))


@settings(deadline=None)
@given(
    eligibility=st.integers(1983, 1999),
    year=st.integers(1999, 2002),
    month=st.integers(1, 12),
)
def test_paid_and_due_agree_except_for_december_1999(eligibility, year, month):
    when = g.YearMonth(year, month)
    due = g.applicable_cola_percents(eligibility, when, HISTORY)
    paid = g.cola_percents_as_paid(due, eligibility, when)
    changes = [
        (december, before, after)
        for december, (before, after) in enumerate(
            zip(due, paid, strict=True), eligibility
        )
        if before != after
    ]
    if (1999, 12) <= (year, month) <= (2001, 6):
        assert changes == [(1999, DUE, PAID)]
    else:
        assert changes == []


@pytest.mark.parametrize("rate", [F(0), PAID, F("2.49"), DUE, F("2.51")])
def test_only_corrected_december_1999_changes(rate):
    assert g.cola_percents_as_paid(
        (DUE, rate, DUE), 1998, g.YearMonth(2001, 6)
    ) == (DUE, PAID if rate == DUE else rate, DUE)


@pytest.mark.parametrize("rates", [(), (DUE, R00)])
def test_misaligned_colas(rates):
    with pytest.raises(g.InvalidFamilyInput):
        g.cola_percents_as_paid(rates, 1999, g.YearMonth(2000, 1))


def test_negative_cola():
    with pytest.raises(g.InvalidFamilyInput):
        g.cola_percents_as_paid((-1,), 1999, g.YearMonth(2000, 1))


def test_eligibility_before_1983():
    with pytest.raises(g.FamilyConfigurationUnsupported) as error:
        g.cola_percents_as_paid((), 1982, g.YearMonth(1982, 11))
    assert error.value.reason is g.UnsupportedReason.ELIGIBILITY_BEFORE_1983


def test_deconversion_for_every_november_dime():
    """RS 00601.122 B.1-2, in integer dimes up to $6,000."""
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
    june = g.YearMonth(2001, 6)
    due = g.applicable_cola_percents(1999, june, HISTORY)
    paid = g.cola_percents_as_paid(due, 1999, june)

    def increase(dimes, rates):
        for factor in rates:
            dimes = dimes * factor // 1000
        return dimes

    paid_factors = [int(1000 + 10 * rate) for rate in paid]
    due_factors = [int(1000 + 10 * rate) for rate in due]
    for november in range(1, 60_001):
        old = increase(november, paid_factors)
        # Undo both increases, rounding up to the dime after each division.
        december = (old * 1000 + 1034) // 1035
        recovered = (december * 1000 + 1023) // 1024
        assert recovered == november
        corrected = increase(november, due_factors)
        assert corrected == recovered * 1025 // 1000 * 1035 // 1000
        # G's own COLA arithmetic gives the same dimes both ways.
        pia = F(november, 10)
        assert g.increase_by_colas(pia, paid) == F(old, 10)
        assert g.increase_by_colas(pia, due) == F(corrected, 10)
        if november < 8120:
            assert corrected - old < 10
        elif november == 8120:
            assert corrected - old == 10


@pytest.mark.parametrize(
    "deduction,mbc,expected",
    [
        (0, (847, 847, 848), (12, 7, 19)),
        (F("50.80"), (797, 797, 797), (12, 0, 12)),
    ],
)
def test_retired_worker_family(deduction, mbc, expected):
    """Subtract the worker's deduction here before G rounds under 215(g).

    G's after-deductions functions adjust auxiliary payments and leave
    the worker's own benefit gross.
    """
    params = ssa_params()
    june, july = g.YearMonth(2001, 6), g.YearMonth(2001, 7)
    due = g.applicable_cola_percents(1999, july, HISTORY)
    paid = g.cola_percents_as_paid(due, 1999, june)

    def family(month, rates):
        record = g.WorkerRecord(
            g.FamilyKind.RETIREMENT, 1999, 800, cola_percents=rates
        )
        return g.family_benefits(
            g.record_state(record, params),
            (),
            payment_month=month,
            params=params,
            standalone=True,
        )

    benefits = family(june, paid), family(july, paid), family(july, due)
    assert [b.worker_benefit for b in benefits] == [
        F("847.80"),
        F("847.80"),
        F("848.70"),
    ]
    if deduction:
        amounts = tuple(
            g.whole_dollars(b.worker_benefit - deduction) for b in benefits
        )
    else:
        amounts = tuple(b.whole_dollar_worker for b in benefits)
    assert amounts == mbc
    result = payment(
        eligibility_year=1999,
        row=cpi.chart_row(
            g.FamilyKind.RETIREMENT, None, has_delayed_retirement_credits=False
        ),
        pia_november_1999=800,
        **mbcs(*amounts),
    )
    assert (result.part_2000, result.part_2001, result.total) == expected


def test_child_deduction_leaves_worker_gross():
    """Withhold an invented $123.50 a month for the child's own work.

    An $800 PIA grows to $819.20 and $847.80 at 2.4% and 3.5%, and to
    $820.00 and $848.70 at 2.5% and 3.5%. Half gives the child $423.90
    and $424.30 after dropping a nickel. The $1,389.10 maximum grows to
    $1,472.10, above the family's $1,271.70, so it reduces nobody.
    Withholding leaves the child $300.40 and $300.80, both $300 in whole
    dollars, so the correction adds nothing in July.
    """
    params = ssa_params()
    june, july = g.YearMonth(2001, 6), g.YearMonth(2001, 7)
    due = g.applicable_cola_percents(1999, july, HISTORY)
    paid = g.cola_percents_as_paid(due, 1999, june)
    child = g.Beneficiary("child", g.Role.CHILD)
    ordinary_mbcs, family_mbcs, household_mbcs = [], [], []
    for month, colas, worker, gross, payable in (
        (june, paid, "847.80", "423.90", "300.40"),
        (july, paid, "847.80", "423.90", "300.40"),
        (july, due, "848.70", "424.30", "300.80"),
    ):
        state = g.record_state(
            g.WorkerRecord(
                g.FamilyKind.RETIREMENT, 1999, 800, cola_percents=colas
            ),
            params,
        )
        ordinary = g.family_benefits(
            state,
            (child,),
            payment_month=month,
            params=params,
            standalone=True,
        )
        assert not ordinary.family_maximum_binding
        row = ordinary.by_id()["child"]
        assert row.auxiliary_payable == F(gross)
        ordinary_mbcs.append(row.whole_dollar_auxiliary)
        withheld = dict(
            payment_month=month,
            params=params,
            deductions={
                "child": g.BenefitDeduction(
                    g.DeductionReason.OWN_EARNINGS_TEST,
                    row.auxiliary_payable - F("123.50"),
                )
            },
            households={"child": "home"},
        )
        family = g.family_benefits_after_deductions(
            state, (child,), standalone=True, **withheld
        )
        household = g.household_benefits_after_deductions(
            {"record": g.HouseholdRecord("worker", state, (child,))},
            **withheld,
        ).records["record"]
        for result, credited in (
            (family, family_mbcs),
            (household, household_mbcs),
        ):
            assert result.worker_benefit == F(worker)
            assert result.whole_dollar_worker == ordinary.whole_dollar_worker
            row = result.by_id()["child"]
            assert row.auxiliary_payable == F(payable)
            credited.append(row.whole_dollar_auxiliary)
    assert ordinary_mbcs == [423, 423, 424]
    assert family_mbcs == household_mbcs == [300, 300, 300]
    half = cpi.chart_row(
        g.FamilyKind.RETIREMENT,
        g.Role.CHILD,
        has_delayed_retirement_credits=False,
    )
    for amounts, expected in (
        (ordinary_mbcs, (12, 7, 19)),
        (family_mbcs, (12, 0, 12)),
    ):
        result = payment(eligibility_year=1999, row=half, **mbcs(*amounts))
        assert (result.part_2000, result.part_2001, result.total) == expected


def july_retiree(pia):
    """SSA withheld September 2000 in full and adjusted the RF in July.

    Return the November 1999 PIA and the benefits for June as paid, July
    before the correction and corrected July.
    """
    params = ssa_params()
    june, july = g.YearMonth(2001, 6), g.YearMonth(2001, 7)
    rates = g.applicable_cola_percents(1998, g.YearMonth(1999, 11), HISTORY)
    due = g.applicable_cola_percents(1998, july, HISTORY)
    paid = g.cola_percents_as_paid(due, 1998, june)

    def adjusted(month, colas):
        claim = arf.ARFClaim(
            arf.ARFBenefitKind.RIB,
            date(1936, 7, 2),
            (2000, 7),
            g.increase_by_colas(pia, colas),
            full_work_deduction_months=((2000, 9),),
        )
        return arf.apply_arf(claim, payment_month=month, params=params)

    rows = adjusted(june, paid), adjusted(july, paid), adjusted(july, due)
    assert [row.adjusted_reduction_months for row in rows] == [12, 11, 11]
    return g.increase_by_colas(pia, rates), rows


@pytest.mark.parametrize(
    "pia,november,benefits,amounts,expected",
    [
        (
            "405.00",
            "410.20",
            ("405.70", "408.10", "408.50"),
            (405, 408, 408),
            (12, 0, 12),
        ),
        (
            "405.60",
            "410.80",
            ("406.20", "408.60", "409.00"),
            (406, 408, 409),
            (12, 21, 33),
        ),
    ],
)
def test_july_arf_and_cola(pia, november, benefits, amounts, expected):
    november_pia, rows = july_retiree(F(pia))
    assert november_pia == F(november)
    assert tuple(row.benefit for row in rows) == tuple(map(F, benefits))
    credited = tuple(row.whole_dollar_benefit for row in rows)
    assert credited == amounts
    result = payment(pia_november_1999=november_pia, **mbcs(*credited))
    assert (result.part_2000, result.part_2001, result.total) == expected


@pytest.mark.parametrize(
    "aime,pia,november,benefits,amounts,expected",
    [
        (
            698,
            "500.00",
            "506.50",
            ("500.90", "503.90", "504.30"),
            (500, 503, 504),
            (12, 28, 40),
        ),
        (
            854,
            "549.90",
            "557.00",
            ("550.80", "554.10", "554.60"),
            (550, 554, 554),
            (12, 0, 12),
        ),
    ],
)
def test_four_dollar_change_after_july_arf(
    aime, pia, november, benefits, amounts, expected
):
    """Two retirees gain $4 from June to July, mostly from the ARF.

    The correction adds $1 for the first, so C.3 pays seven times the whole
    $4. It adds less than $1 for the second, so the 2001 part is zero
    whatever the ARF adds.
    """
    base = r.exact_pia(aime, r.eligibility_bend_points(1998, ssa_params()))
    assert base == F(pia)
    november_pia, rows = july_retiree(base)
    assert november_pia == F(november)
    assert tuple(row.benefit for row in rows) == tuple(map(F, benefits))
    credited = tuple(row.whole_dollar_benefit for row in rows)
    assert credited == amounts
    assert cpi.payment_for_2001(**mbcs(*credited)) == expected[1]
    result = payment(pia_november_1999=november_pia, **mbcs(*credited))
    assert (result.part_2000, result.part_2001, result.total) == expected


def test_family_maximum_loosens_for_widow_in_july():
    """A child's entitlement ends after June 2001.

    In June the $805.10 maximum is below the widow's $536.70 plus the
    child's $402.50. Her share, 805.10 * 536.70 / 939.20, is $460.07, and
    G drops it to $460.00. In July she gets her whole benefit, $536.70
    before the correction and $537.20 after it. C.3 multiplies the whole
    $77 difference by seven, though the correction supplies only $1 of it.
    """
    params = ssa_params()
    june, july = g.YearMonth(2001, 6), g.YearMonth(2001, 7)
    due = g.applicable_cola_percents(1998, july, HISTORY)
    paid = g.cola_percents_as_paid(due, 1998, june)
    widow = g.Beneficiary("widow", g.Role.WIDOW, child_in_care=False)
    child = g.Beneficiary("child", g.Role.CHILD)

    def family(month, colas, members):
        record = g.WorkerRecord(
            g.FamilyKind.SURVIVOR,
            1998,
            500,
            cola_percents=colas,
            insured_at_death=g.InsuredAtDeath.FULLY,
        )
        return g.family_benefits(
            g.record_state(record, params),
            members,
            payment_month=month,
            params=params,
            standalone=True,
        )

    results = (
        family(june, paid, (widow, child)),
        family(july, paid, (widow,)),
        family(july, due, (widow,)),
    )
    assert results[0].family_maximum == F("805.10")
    assert [x.family_maximum_binding for x in results] == [True, False, False]
    rows = [x.by_id()["widow"] for x in results]
    assert [row.auxiliary_payable for row in rows] == [
        F("460.00"),
        F("536.70"),
        F("537.20"),
    ]
    credited = tuple(row.whole_dollar_auxiliary for row in rows)
    assert credited == (460, 536, 537)
    result = payment(
        row=cpi.chart_row(
            g.FamilyKind.SURVIVOR,
            g.Role.WIDOW,
            has_delayed_retirement_credits=False,
        ),
        pia_november_1999=F("506.50"),
        **mbcs(*credited),
    )
    assert (result.part_2000, result.part_2001, result.total) == (12, 539, 551)


def test_recompute_1334_witness():
    """Compare R3 with ANYPIA's rows for invented worker w1334.

    The extract has one row each for July 1999, January 2000 and December
    2000. It has no column labels, no AIME and no row for June or July
    2001. The test reads each row's fourth field as the PIA, as the file's
    header explains, and supplies its own earnings and entitlement month.
    """
    params = ssa_params(
        wage_base={1951: 1_000_000, 1990: 51_300, 1991: 1_000_000}
    )
    basis = r.RecomputationBasis(
        eligibility_year=1991,
        indexing_year=1989,
        computation_years=35,
        bend_points=r.eligibility_bend_points(1991, params),
        first_base_year=1951,
        entitlement_month=g.YearMonth(1999, 7),
    )
    earnings = dict.fromkeys(range(1951, 2000), 0)
    earnings.update(
        {
            1986: 20_887,
            1987: 3_085,
            1988: 20_909,
            1989: 1_407,
            1990: 61_231,  # annual_recomputation caps this at $51,300.
            1991: 5_683,
            1992: 37_302,
            1993: 19_755,
            1994: 5_746,
            1995: 42_405,
            1996: 44_195,
            1997: 63_710,
            1998: 51_622,
            1999: 500,
        }
    )
    aime = r.earnings_aime(earnings, basis, 1998, params)
    assert aime == 886
    old = r.exact_pia(aime, basis.bend_points)
    assert old == F("498.10")
    result = r.annual_recomputation(
        basis, earnings, 1999, old, params, HISTORY
    )
    assert result.aime == 888
    assert result.effective_month == g.YearMonth(2000, 1)
    assert result.candidate_eligibility_pia == F("498.70")
    decision = result.decision
    assert (decision.pia_of_record, decision.candidate_pia) == (
        F("626.80"),
        F("627.80"),
    )
    assert decision.increase == 1
    assert decision.applied
    new = result.eligibility_pia_in_force
    assert new == F("498.70")

    output = (
        Path(__file__).with_name("data") / "track_b/anypia_1334_output.txt"
    )
    printed = {}
    for line in output.read_text().splitlines():
        if line and not line.startswith("#"):
            when, _, _, pia, *_ = line.split()
            step = date.fromisoformat(when.removesuffix(":"))
            assert step not in printed, f"ANYPIA repeats {step}"
            printed[step] = F(pia)
    assert len(printed) == 3

    calculated = {}
    for year, month, base, paid_pia, due_pia in (
        (1999, 7, old, "612.20", "612.20"),
        (2000, 1, new, "627.80", "628.40"),
        (2000, 12, new, "649.70", "650.30"),
        (2001, 6, new, "649.70", "650.30"),
        (2001, 7, new, "650.30", "650.30"),
    ):
        when = g.YearMonth(year, month)
        due = g.applicable_cola_percents(1991, when, HISTORY)
        paid = g.cola_percents_as_paid(due, 1991, when)
        as_paid = g.increase_by_colas(base, paid)
        assert as_paid == F(paid_pia)
        assert g.increase_by_colas(base, due) == F(due_pia)
        if year < 2001:
            calculated[date(year, month, 1)] = as_paid
    assert calculated == printed

    higher = earnings | {1998: 51_722}
    higher_aime = r.earnings_aime(higher, basis, 1998, params)
    assert higher_aime == 887
    higher_base = r.exact_pia(higher_aime, basis.bend_points)
    assert higher_base == F("498.40")
    revised = r.annual_recomputation(
        basis, higher, 1999, higher_base, params, HISTORY
    )
    assert revised.aime == 888
    assert revised.decision.pia_of_record == F("627.30")
    assert revised.decision.candidate_pia == F("627.80")
    assert revised.decision.increase == F("0.50")
    assert not revised.decision.applied
    assert revised.eligibility_pia_in_force == higher_base
