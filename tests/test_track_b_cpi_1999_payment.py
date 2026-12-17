"""Invented cases for the December 1999 CPI correction and July 2001 payment."""

from fractions import Fraction as F
from pathlib import Path

import pytest

from populace_dynamics.track_b import cpi_1999_payment as cpi
from populace_dynamics.track_b import gross_benefits as g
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
    assert "This will result in payments of $7, $14, or $21." in section
    rounding = source_text("poms_rs_00605_407")
    assert "The MBA increases and the MBC stays the same" in rounding
    assert "The decrease in the MBC is caused by rounding." in rounding
    answers = source_text("ssa_cpi_error_qa_2001")
    assert "round benefits to the next lower whole dollar" in answers
    assert (
        "if their new benefit is $1 higher, they will receive $7 for 2001"
        in answers
    )
    assert "The most common amount will be $19" in answers


def test_source_conflict_markers():
    code = Path(cpi.__file__).read_text()
    note = (
        Path(__file__).parents[1] / "docs/design/track_b_r3_arf_recompute.md"
    ).read_text()
    for suffix in (
        "automated-run-chart",
        "chart-75-percent-spouse",
        "chart-unnamed-roles",
        "mbc-difference",
        "mbc-whole-dollars",
    ):
        marker = "us:oasdi-cpi-1999-" + suffix
        assert code.count("Source conflict " + marker) == 1
        assert note.count(marker) == 1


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


@pytest.mark.parametrize(
    "june,before,july,part",
    [
        (1000, 1000, 1001, 7),
        (1000, 1000, 1003, 21),
        (1000, 1000, 1000, 0),
        (405, 408, 408, 0),
        (1000, 1000, 999, 0),
        (1000, 1002, 1003, None),
        (1000, 999, 1000, None),
    ],
)
def test_payment_for_2001(june, before, july, part):
    amounts = mbcs(june, before, july)
    if part is None:
        for compute in (cpi.payment_for_2001, payment):
            with pytest.raises(cpi.OneTimePaymentUnsupported) as error:
                compute(**amounts)
            assert error.value.reason is Reason.CONCURRENT_JULY_CHANGE
    else:
        assert cpi.payment_for_2001(**amounts) == part
        assert payment(**amounts).part_2001 == part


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


def test_below_chart_precedes_concurrent_change():
    with pytest.raises(cpi.OneTimePaymentUnsupported) as error:
        payment(pia_november_1999=F("0.90"), **mbcs(1000, 1002, 1003))
    assert error.value.reason is Reason.PIA_BELOW_CHART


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


def test_retired_worker_family():
    """The most common payment in SSA's Q&A, through 215(g) in G."""
    params = ssa_params()
    june, july = g.YearMonth(2001, 6), g.YearMonth(2001, 7)
    due = (F("2.5"), F("3.5"))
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
    amounts = tuple(b.whole_dollar_worker for b in benefits)
    assert amounts == (847, 847, 848)
    result = payment(
        eligibility_year=1999,
        row=cpi.chart_row(
            g.FamilyKind.RETIREMENT, None, has_delayed_retirement_credits=False
        ),
        pia_november_1999=800,
        **mbcs(*amounts),
    )
    assert (result.part_2000, result.part_2001, result.total) == (12, 7, 19)
