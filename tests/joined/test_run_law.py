"""One law for the joined run: every yearly amount to 2100, by hand.

The survey plays no part here. The Trustees' baseline comes from the
repository's committed tables. The made-up baselines keep the actual past.
"""

from __future__ import annotations

import ast
import copy
from dataclasses import FrozenInstanceError, dataclass, replace
from fractions import Fraction
from math import floor
from pathlib import Path

import numpy as np
import pytest

from populace_dynamics.baselines import get_baseline
from populace_dynamics.baselines.base import replace_awi
from populace_dynamics.benefit_parameter_path import (
    ParameterPathRefusal,
    tr2026_source_pins,
)
from populace_dynamics.cola_track_a.statutory import captured_ssa_parameters
from populace_dynamics.covered_payroll import (
    PROBABILITY_DENOMINATOR,
    EarningsComponent,
    PersonYear,
    StatusProbabilities,
    compute_person_year,
    independent_joint_outcomes,
)
from populace_dynamics.data import tr2026
from populace_dynamics.estimates.parameters import COLASeries
from populace_dynamics.from_2024.announced import ANNOUNCED
from populace_dynamics.joined import run_law as module
from populace_dynamics.joined.run_calendar import JoinedRunError
from populace_dynamics.joined.run_law import (
    FundRates,
    announced_baseline,
    fund_rates,
    load_tax_rates,
    payroll_parameters,
    run_law,
)
from populace_dynamics.track_b.gross_benefits import (
    YearMonth,
    applicable_cola_percents,
    increase_by_colas,
)
from populace_dynamics.track_b.quarter_amounts import (
    QuarterAmountUnavailable,
    wage_path_from_baseline,
)
from populace_dynamics.track_b.ret_params import SourcePin
from tests.test_benefit_parameter_path import _params

LAST = 2100
F = Fraction


def _report():
    return get_baseline("tr2026_intermediate")


def _law(baseline, announced_2027, name="current law", **changes):
    wages, increases = tr2026_source_pins()
    inputs = {
        "params": _params(),
        "tax_rates": load_tax_rates(),
        "wage_index_pins": wages,
        "increase_pins": increases,
        **changes,
    }
    return run_law(name, baseline, announced_2027=announced_2027, **inputs)


def _refused(code, function, *arguments, **keywords):
    with pytest.raises(JoinedRunError) as caught:
        function(*arguments, **keywords)
    assert caught.value.code == code
    return caught.value.detail


@pytest.fixture(scope="module")
def announced():
    return announced_baseline(_report())


@pytest.fixture(scope="module")
def law(announced):
    return _law(announced, True)


@pytest.fixture(scope="module")
def report_law():
    return _law(_report(), False)


@dataclass(frozen=True)
class _MadeUp:
    """The actual past, then the given wages, increases and prices."""

    wages: dict
    percent: dict
    growth: dict
    name: str = "made up"
    vintage: str = "made up"

    def awi(self, first, last):
        return {year: self.wages[year] for year in range(first, last + 1)}

    def cola_rates(self, first, last):
        years = range(1979, last + 1)
        return COLASeries({y: self.percent[y] / 100 for y in years}, {})

    def cpiw_growth(self, year):
        return self.growth[year]

    def ssa_parameters(self, params):
        wages = {y: w for y, w in self.wages.items() if y >= 1975}
        return replace_awi(params, wages, revision_suffix="made_up")

    def value_sources(self, year):
        return {"awi": f"made up wage {year}", "cola": "made up increase"}


def _made_up(wage_growth, increase, price_growth):
    """Take each later year's values from three functions of the year."""
    wages = {entry.year: entry.amount for entry in tr2026.awi(1975, 2024)}
    percent = {
        entry.determination_year: entry.percent
        for entry in tr2026.cola_path(1979, 2025)
    }
    growth = {year: tr2026.cpiw_growth(year) for year in range(1983, 2025)}
    for year in range(2025, LAST + 1):
        wages[year] = wages[year - 1] * (1 + wage_growth(year) / 100)
        growth[year] = price_growth(year)
        if year > 2025:
            percent[year] = increase(year)
    return _MadeUp(wages, percent, growth)


@pytest.fixture(scope="module")
def steady():
    return _made_up(lambda _: 3.5, lambda _: 2.0, lambda _: 2.5)


@pytest.fixture(scope="module")
def steady_law(steady):
    return _law(steady, False, "steady")


# 2027 and 2028 by hand.


def test_the_maximum_of_2027_is_the_announced_one(law):
    assert law.path.for_year(2027).contribution_base == 192_300


#: Maximum, bend points, family maximum, both limits, and a quarter.
_ROWS = [
    ("law", 2027, 192_300, (1_340, 8_077), (1_712, 2_471, 3_223))
    + (25_560, 67_920, 1_970),
    ("law", 2028, 201_000, (1_400, 8_438), (1_789, 2_582, 3_368))
    + (26_640, 70_920, 2_060),
    ("report_law", 2027, 190_200, (1_326, 7_991), (1_694, 2_445, 3_189))
    + (25_200, 67_200, 1_970),
]


@pytest.mark.parametrize("row", _ROWS, ids=lambda row: f"{row[0]}-{row[1]}")
def test_the_amounts_worked_by_hand(request, row):
    name, year, maximum, pia, family, lower, higher, quarter = row
    held = request.getfixturevalue(name)
    amounts = held.path.for_year(year)
    assert amounts.contribution_base == maximum
    assert held.ssa.wage_base_for(year) == maximum
    assert amounts.pia_bend_points == held.ssa.bend_points(year) == pia
    assert amounts.family_maximum_bend_points == family
    exempt = held.exempt_amounts.for_year(year)
    assert exempt.lower_exempt_amount.value == lower
    assert exempt.higher_exempt_amount.value == higher
    assert held.quarter_amounts[year] == quarter
    assert held.payroll[year].taxable_maximum_cents == 100 * maximum


def test_the_report_alone_differs_in_2027_and_says_so(law, report_law):
    assert report_law.path.for_year(2028).contribution_base == 198_900
    assert report_law.quarter_gaps == ((2027, 1_970, 1_950),)
    assert law.quarter_gaps == ()
    assert (law.announced_2027, report_law.announced_2027) == (True, False)


def test_the_increase_of_2026_is_the_announced_one(law, report_law):
    assert law.increases[2026] == F(18, 5)
    assert law.increases[2025] == F(14, 5)
    assert report_law.increases[2026] == F(27, 10)
    later = range(2027, LAST + 1)
    assert [law.increases[year] for year in later] == [
        report_law.increases[year] for year in later
    ]


@pytest.mark.parametrize(
    ("eligible", "percents", "benefit"),
    [
        (2027, (F(12, 5),), F("1024.00")),
        (2026, (F(18, 5), F(12, 5)), F("1060.80")),
    ],
)
def test_who_has_the_increase_of_2026(law, eligible, percents, benefit):
    given = applicable_cola_percents(
        eligible, YearMonth(2027, 12), dict(law.increases)
    )
    assert given == percents
    assert increase_by_colas(1_000, given) == benefit


# Payroll.


def test_the_rates_are_exact(law):
    for year in (2013, 2017, 2027, LAST):
        rates = law.payroll[year]
        assert rates.employee_rate == rates.employer_rate == F(31, 500)
        assert rates.self_employment_rate == F(31, 250)
        assert rates.net_earnings_tax_rate == F(153, 1000)
        assert rates.se_threshold_cents == 40_000
        assert rates.church_threshold_cents == 10_000
    assert law.payroll[2027].taxable_maximum_cents == 19_230_000
    assert law.payroll[2013].taxable_maximum_cents == 11_370_000


def test_the_share_of_disability_insurance(law):
    assert law.fund_rates[2027] == FundRates(oasi=F(53, 500), di=F(9, 500))
    for year, share in ((2015, 180), (2016, 237), (2018, 237), (2019, 180)):
        assert law.fund_rates[year].di == F(share, 10_000)
    assert law.fund_rates[2017].di == F(237, 10_000)
    assert all(sum(rates) == F(31, 250) for rates in law.fund_rates.values())


def test_contributions_on_200_000_dollars_in_2027(law):
    certain = StatusProbabilities(PROBABILITY_DENOMINATOR, 0, 0, 0)
    wage = (EarningsComponent(20_000_000, certain, "ordinary"),)
    person = PersonYear(
        *("made up", 2027, F(1), wage),
        outcomes=independent_joint_outcomes(wage),
        odd_year_carry_affected=False,
    )
    paid = compute_person_year(person, law.payroll[2027])
    assert paid.total_contributions == F("2384520")
    taxable = paid.oasdi_person_taxable_payroll
    assert taxable * law.fund_rates[2027].di == F("346140")


def test_years_outside_payroll_are_not_there(law):
    for year in (2012, 2101):
        for held in (law.payroll, law.fund_rates):
            with pytest.raises(KeyError):
                held[year]


# The notice.


def test_the_report_alone_is_not_the_announced_2027():
    detail = _refused("ANNOUNCED_DISAGREES", _law, _report(), True)
    pairs = [("190,200", "192,300"), ("1,326", "1,340"), ("7,991", "8,077")]
    pairs += [("1,694", "1,712"), ("2,445", "2,471"), ("3,189", "3,223")]
    pairs += [("25,200", "25,560"), ("67,200", "67,920"), ("1,950", "1,970")]
    pairs += [("27/10", "18/5")]
    for ours, notice in pairs:
        assert f"{ours}, not {notice}" in detail


def test_the_nine_amounts_do_not_hide_a_wrong_increase(announced):
    wages = announced.awi(1975, LAST)
    percent = {y: 100 * r for y, r in _report().cola_rates(2023, LAST).items()}
    growth = {y: announced.cpiw_growth(y) for y in range(1983, LAST + 1)}
    wrong = _MadeUp(wages, percent, growth)
    detail = _refused("ANNOUNCED_DISAGREES", _law, wrong, True)
    assert "27/10, not 18/5" in detail
    assert "taxable_maximum" not in detail
    assert _law(wrong, False).path.for_year(2027).contribution_base == 192_300


def test_the_announced_baseline_has_seven_names_and_no_more(announced):
    names = {name for name in dir(announced) if not name.startswith("_")}
    assert names == {
        *("name", "vintage", "awi", "cola_rates", "cpiw_growth"),
        *("ssa_parameters", "value_sources"),
    }
    assert announced.name == "tr2026_intermediate+announced_2027"
    assert announced.vintage.startswith(_report().vintage)
    assert "91 FR 67380" in announced.vintage


def test_the_announced_wage_index(announced):
    report = _report()
    assert announced.awi(1975, 2024) == report.awi(1975, 2024)
    given = announced.awi(2023, 2027)
    assert list(given) == list(range(2023, 2028))
    assert given[2025] == 72_800.33
    assert round(given[2026], 2) == 76_056.64
    # Whoever asks for a late year alone has the announced level too.
    assert announced.awi(2027, 2027) == {2027: given[2027]}
    ours, theirs = announced.awi(2025, LAST), report.awi(2025, LAST)
    for year in range(2026, LAST + 1):
        assert ours[year] / ours[year - 1] == pytest.approx(
            theirs[year] / theirs[year - 1], rel=1e-14
        )


def test_the_announced_increase_says_where_it_is_from(announced):
    report = _report().cola_rates(2023, LAST)
    given = announced.cola_rates(2023, LAST)
    assert given[2026] == 0.036
    assert {y for y in report if report[y] != given[y]} == {2026}
    assert "91 FR 67381" in str(given.provenance)
    assert report[2026] == 0.027
    early = announced.cola_rates(2023, 2025)
    assert max(early) == 2025
    assert early.provenance == _report().cola_rates(2023, 2025).provenance


def test_prices_are_the_reports_own(announced):
    for year in (1984, 2025, 2026, LAST):
        assert announced.cpiw_growth(year) == _report().cpiw_growth(year)


def test_the_sources_name_the_notice(announced):
    for year in (2024, 2025, 2026, 2027, LAST):
        ours = announced.value_sources(year)
        theirs = _report().value_sources(year)
        changed = {name for name in theirs if ours[name] != theirs[name]}
        expected = {"awi"} if year >= 2025 else set()
        assert changed == expected | ({"cola"} if year == 2026 else set())
        assert all("91 FR 6738" in ours[name] for name in changed)


def test_the_announced_parameters_alone(announced, law):
    params = replace(
        _params(), wage_base={**_params().wage_base, 2027: 190_800.0}
    )
    before = copy.deepcopy(params)
    ssa = announced.ssa_parameters(params)
    assert params == before
    assert ssa.nawi == law.ssa.nawi
    assert ssa.wage_base == law.ssa.wage_base
    assert ssa.nawi[1960] == params.nawi[1960]
    assert "announced_2027" in ssa.pe_us_revision


# Prices and wages.


def test_dollars_of_two_years(steady_law, report_law, law):
    given = steady_law.in_prices_of(4_000, 2075, 2030)
    assert given == 4_000 / F("1.025") ** 45
    assert round(float(given), 2) == 1_316.70
    assert round(float(report_law.in_prices_of(4_000, 2075, 2030)), 2) == (
        1_375.82
    )
    assert law.price_index == report_law.price_index
    assert law.price_index[2024] == 1
    assert law.price_index[2023] == 1 / (
        1 + F(repr(tr2026.cpiw_growth(2024))) / 100
    )


def test_amounts_over_the_years_wages(steady_law):
    assert round(float(steady_law.wage_index[2075]), 2) == 403_741.06
    assert round(float(steady_law.wage_index[2030]), 2) == 85_859.27
    late = steady_law.over_wages(12 * 4_000, 2075)
    early = steady_law.over_wages(12 * 2_000, 2030)
    assert type(late) is Fraction
    assert round(100 * float(late), 1) == 11.9
    assert round(100 * float(early), 1) == 28.0


@pytest.mark.parametrize(
    ("method", "arguments"),
    [
        ("in_prices_of", (1, 1982, 2024)),
        ("in_prices_of", (1, 2024, 2101)),
        ("over_wages", (1, 1950)),
        ("over_wages", (1, 2101)),
    ],
)
def test_a_year_outside_the_law_is_refused(law, method, arguments):
    detail = _refused("YEAR_OUTSIDE_LAW", getattr(law, method), *arguments)
    assert any(str(year) in detail for year in arguments[1:])


@pytest.mark.parametrize(
    ("amount", "year", "code"),
    [
        (float("nan"), 2030, "NOT_A_NUMBER"),
        ("100", 2030, "NOT_A_NUMBER"),
        (100, 2030.0, "NOT_A_WHOLE_NUMBER"),
        (100, True, "NOT_A_WHOLE_NUMBER"),
    ],
)
def test_amounts_and_years_have_their_form(law, amount, year, code):
    _refused(code, law.in_prices_of, amount, year, 2024)
    _refused(code, law.over_wages, amount, year)


def test_numpy_numbers_are_fine(law):
    given = law.over_wages(np.float64(100.5), np.int64(2030))
    assert given == F("100.5") / law.wage_index[2030]


# What the law holds.


def test_the_fields_and_their_years(law):
    years = {
        "increases": (1983, F),
        "quarter_amounts": (1978, int),
        "payroll": (2013, module.PayrollParameters),
        "fund_rates": (2013, FundRates),
        "wage_index": (1951, F),
        "price_index": (1983, F),
    }
    for name, (first, kind) in years.items():
        held = getattr(law, name)
        assert list(held) == list(range(first, LAST + 1)), name
        assert {type(value) for value in held.values()} == {kind}, name
        with pytest.raises(TypeError):
            held[2030] = held[2031]
    assert law.name == "current law"
    assert law.ssa is law.path.ssa
    assert law.exempt_amounts is law.path.exempt_amounts
    assert law.wage_index[2025] == F("72800.33")
    assert law.wage_index[1960] == F(repr(_params().nawi[1960]))
    with pytest.raises(FrozenInstanceError):
        law.name = "another"


def test_the_captured_parameters_give_the_same_law(announced, law):
    other = _law(announced, True, params=captured_ssa_parameters())
    for name in ("increases", "quarter_amounts", "payroll", "price_index"):
        assert getattr(other, name) == getattr(law, name)
    # Social Security's wage index of 1951.
    assert other.wage_index[1951] == F("2799.16")


def test_the_limits_name_the_notice_beside_the_reports_sources(announced):
    notice = SourcePin(
        "https://www.govinfo.gov/content/pkg/FR-2026-10-26/html/"
        "2026-21796.htm",
        "2026-12-24T17:26:41Z",
        "89b04bc216c7b616187ae611e614b43870116abcf3fb06536c0229c484bcef7c",
    )
    page = Path(module.__file__).resolve().parents[3] / "data" / "external"
    page = page / "fr_2026_21796" / "provenance.md"
    text = page.read_text(encoding="utf-8")
    assert all(
        part in text
        for part in (notice.url, notice.retrieved_at, notice.sha256)
    )
    wages, increases = tr2026_source_pins()
    held = _law(
        *(announced, True),
        wage_index_pins=(*wages, notice),
        increase_pins=(*increases, notice),
    )
    limit = held.exempt_amounts.for_year(2027).lower_exempt_amount
    assert {notice, *wages, *increases} <= set(limit.sources)


def test_a_changed_law_is_a_second_one(law):
    increases = {**law.increases, 2030: F(1)}
    other = replace(law, name="smaller increase", increases=increases)
    assert other.increases[2030] == 1 != law.increases[2030]
    increases[2031] = F(9)
    assert other.increases[2031] == law.increases[2031]


@pytest.mark.parametrize("name", ["", "  ", None, 5])
def test_a_law_needs_a_name(announced, law, name):
    _refused("NO_NAME", _law, announced, True, name)
    _refused("NO_NAME", replace, law, name=name)


@pytest.mark.parametrize(
    "field",
    ["increases", "quarter_amounts", "payroll", "fund_rates"]
    + ["wage_index", "price_index"],
)
def test_a_law_with_a_gap_or_a_wrong_type_is_refused(law, field):
    held = dict(getattr(law, field))
    short = {year: held[year] for year in held if year != 2050}
    detail = _refused("YEAR_OUTSIDE_LAW", replace, law, **{field: short})
    assert field in detail and "2050" in detail
    longer = {**held, 2101: held[2100]}
    _refused("YEAR_OUTSIDE_LAW", replace, law, **{field: longer})
    for wrong in ({**held, 2050: 1.5}, list(held.items()), None):
        with pytest.raises(TypeError, match=field):
            replace(law, **{field: wrong})


def test_wage_indexes_that_start_late_are_refused(announced):
    params = _params()
    late = {year: w for year, w in params.nawi.items() if year > 1951}
    detail = _refused(
        "YEAR_OUTSIDE_LAW",
        _law,
        *(announced, True),
        params=replace(params, nawi=late),
    )
    assert "wage_index" in detail and "1951" in detail


def test_another_report_takes_the_same_notice(law):
    report = get_baseline("cbo2026_long_term")
    other = _law(announced_baseline(report), True)
    assert other.path.for_year(2027) == law.path.for_year(2027)
    assert other.increases[2026] == F(18, 5)
    assert other.wage_index[2025] == law.wage_index[2025]
    assert other.wage_index[2060] != law.wage_index[2060]


@pytest.mark.parametrize(
    "field", ["path", "ssa", "exempt_amounts", "announced_2027"]
)
def test_the_other_fields_have_their_types(law, field):
    with pytest.raises(TypeError, match=field):
        replace(law, **{field: "yes"})


# Refusals.


def test_a_report_without_its_years_is_refused(steady):
    wages = {y: w for y, w in steady.wages.items() if y != 2025}
    percent = {y: p for y, p in steady.percent.items() if y != 2026}
    for changes, year in (
        ({"wages": wages}, "2025"),
        ({"percent": percent}, "2026"),
    ):
        detail = _refused(
            "REPORT_LACKS_YEAR", announced_baseline, replace(steady, **changes)
        )
        assert year in detail


@pytest.mark.parametrize("given", [None, float("nan"), float("inf")])
def test_an_unknown_figure_of_a_report_is_no_figure(steady, given):
    """The notice's own figure would cover it, and nobody would see it."""

    class _Unknown(_MadeUp):
        def cola_rates(self, first, last):
            held = super().cola_rates(first, last)
            return COLASeries({**held, 2026: given}, {})

    for unknown, year in (
        (replace(steady, wages={**steady.wages, 2025: given}), "2025"),
        (_Unknown(steady.wages, steady.percent, steady.growth), "2026"),
    ):
        detail = _refused("REPORT_LACKS_YEAR", announced_baseline, unknown)
        assert year in detail


def test_a_wage_index_of_nothing_is_refused(steady):
    for wage in (0.0, -1.0):
        report = replace(steady, wages={**steady.wages, 2025: wage})
        _refused("REPORT_LACKS_YEAR", announced_baseline, report)


def test_a_year_without_an_increase_keeps_the_maximum(steady):
    """Section 230(a), in the parameters of the baseline alone too."""
    still = replace(steady, percent={**steady.percent, 2030: 0.0})
    held = announced_baseline(still).ssa_parameters(_params())
    assert held.wage_base[2031] == held.wage_base[2030]
    assert held.wage_base[2030] > held.wage_base[2029]
    assert held.wage_base[2032] > held.wage_base[2031]


@pytest.mark.parametrize("missing", [1984, 2050, LAST])
@pytest.mark.parametrize("given", ["absent", float("nan"), None, -100.0])
def test_a_year_without_price_growth_is_refused(steady, missing, given):
    growth = dict(steady.growth)
    del growth[missing]
    if given != "absent":
        growth[missing] = given
    detail = _refused(
        "REPORT_LACKS_YEAR", _law, replace(steady, growth=growth), False
    )
    assert str(missing) in detail


def test_the_reasons_of_the_two_paths_pass_through(steady):
    changed = {**steady.wages, 2020: 1.0}
    short = {y: p for y, p in steady.percent.items() if y < LAST}
    for changes, reason in (
        ({"wages": changed}, "past_differs"),
        ({"percent": short}, "baseline_too_short"),
    ):
        for baseline in (
            replace(steady, **changes),
            announced_baseline(replace(steady, **changes)),
        ):
            with pytest.raises(ParameterPathRefusal) as caught:
                _law(baseline, False)
            assert caught.value.reason == reason


def test_a_report_that_ends_early_keeps_the_reason_of_the_path():
    early = announced_baseline(get_baseline("tr2008_intermediate"))
    assert early.awi(2025, 2025) == {2025: 72_800.33}
    with pytest.raises(ParameterPathRefusal) as caught:
        _law(early, True)
    assert caught.value.reason == "baseline_too_short"


def test_the_reason_of_the_quarters_passes_through(steady, monkeypatch):
    # Only a wrong path can miss: the actual past is checked before.
    def wrong_path(baseline, last):
        path = wage_path_from_baseline(baseline, last)
        return replace(path, wages={**path.wages, 1976: 9_000.0})

    monkeypatch.setattr(module, "wage_path_from_baseline", wrong_path)
    with pytest.raises(QuarterAmountUnavailable) as caught:
        _law(steady, False)
    assert caught.value.reason == "base_wage_differs"


def _open_period(document):
    return document["rows"][-1]


def _changed(change):
    document = load_tax_rates()
    change(document)
    return document


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d.update(schema_version="ssa_oasdi_tax_rates.v2"),
        lambda d: d.pop("schema_version"),
        lambda d: d.update(unit="share of taxable earnings"),
        lambda d: d.pop("rows"),
        lambda d: d["rows"].append("2019 and later"),
        lambda d: _open_period(d).update(first_year=2020),
        lambda d: _open_period(d).update(first_year=2018),
        lambda d: _open_period(d).update(last_year=2099),
        lambda d: d["rows"].append(copy.deepcopy(_open_period(d))),
        lambda d: _open_period(d).pop("first_year"),
        lambda d: _open_period(d).pop("self_employed"),
        lambda d: _open_period(d)["self_employed"].update(di=1.7),
        lambda d: _open_period(d)["employee_employer_each"].update(di=1.0),
        lambda d: _open_period(d)["employee_employer_each"].update(di=None),
        lambda d: _open_period(d)["employee_employer_each"].pop("total"),
        lambda d: _open_period(d)["employee_employer_each"].update(
            oasi=-5.3, total=-4.4
        ),
        lambda d: _open_period(d)["employee_employer_each"].update(
            oasi=100.0, total=100.9
        ),
    ],
)
def test_wrong_rates_are_refused(law, change):
    document = _changed(change)
    _refused("RATE_MISSING", payroll_parameters, law.path, document)
    _refused("RATE_MISSING", fund_rates, document)


def test_rates_that_are_no_table_are_refused(law):
    with pytest.raises(TypeError, match="tax_rates"):
        payroll_parameters(law.path, [0.124])


def test_an_open_period_may_leave_its_last_year_out(law):
    document = _changed(lambda d: _open_period(d).pop("last_year"))
    assert payroll_parameters(law.path, document) == law.payroll
    assert fund_rates(document) == law.fund_rates


def test_no_argument_has_a_default():
    for argument in ("wage_index_pins", "increase_pins", "announced_2027"):
        assert argument not in (run_law.__kwdefaults__ or {})
    assert run_law.__defaults__ is None


@pytest.mark.parametrize("given", [None, 1, "yes"])
def test_the_check_against_the_notice_is_yes_or_no(announced, given):
    with pytest.raises(TypeError, match="announced_2027"):
        _law(announced, given)


# Properties.


def test_two_hundred_drawn_baselines():
    rng = np.random.default_rng(20261225)
    zero = 0
    params, rates = _params(), load_tax_rates()
    for _ in range(200):
        wage = dict(enumerate(rng.normal(3, 3, 76), 2025))
        increase = dict(enumerate(rng.choice([0, 1.0, 2.4, 5], 76), 2025))
        price = dict(enumerate(np.round(rng.normal(2, 2, 76), 2), 2025))
        drawn = _made_up(
            lambda y, w=wage: float(w[y]),
            lambda y, i=increase: float(i[y]),
            lambda y, p=price: float(p[y]),
        )
        held = _law(drawn, False, "drawn", params=params, tax_rates=rates)
        years = range(2013, LAST + 1)
        maximums = [held.payroll[y].taxable_maximum_cents for y in years]
        assert all(maximum % 30_000 == 0 for maximum in maximums)
        limits = [held.exempt_amounts.for_year(y) for y in range(2000, 2101)]
        for series in (
            maximums,
            [limit.lower_exempt_amount.value for limit in limits],
            [limit.higher_exempt_amount.value for limit in limits],
            list(held.quarter_amounts.values()),
        ):
            assert series == sorted(series)
        for year in range(2027, LAST + 1):
            if held.increases[year - 1] == 0:
                zero += 1
                assert (
                    held.payroll[year].taxable_maximum_cents
                    == held.payroll[year - 1].taxable_maximum_cents
                )
        one, two = (int(year) for year in rng.integers(1983, 2101, 2))
        amount = F(int(rng.integers(1, 10**7)), 100)
        there = held.in_prices_of(amount, one, two)
        assert held.in_prices_of(there, two, one) == amount
    assert zero > 1_000


# Independent checks.


def _nearest(amount, step=1):
    return step * floor(amount / step + F(1, 2))


def test_every_year_worked_out_again(law):
    """Rules and committed tables alone, nothing from the two paths."""
    level = F("72800.33")
    report = {
        entry.year: F(repr(entry.amount)) for entry in tr2026.awi(2024, LAST)
    }
    wage = {2025: level}
    for year in range(2026, LAST + 1):
        wage[year] = level * report[year] / report[2025]
    maximum, quarter, limits = 184_500, 1_890, (2_040, 5_430)
    for year in range(2027, LAST + 1):
        index = wage[year - 2]
        # Every increase of this series is above 0.
        assert law.increases[year - 1] > 0
        of_1992, of_1976 = index / F("22935.42"), index / F("9226.48")
        maximum = max(maximum, _nearest(60_600 * of_1992, 300))
        quarter = max(quarter, _nearest(250 * of_1976, 10))
        limits = (
            max(limits[0], _nearest(670 * of_1992, 10)),
            max(limits[1], _nearest(2_500 * index / F("32154.82"), 10)),
        )
        of_1977 = index / F("9779.44")
        amounts = law.path.for_year(year)
        assert amounts.contribution_base == maximum
        assert law.payroll[year].taxable_maximum_cents == 100 * maximum
        assert law.quarter_amounts[year] == quarter
        assert amounts.pia_bend_points == tuple(
            _nearest(amount * of_1977) for amount in (180, 1_085)
        )
        assert amounts.family_maximum_bend_points == tuple(
            _nearest(amount * of_1977) for amount in (230, 332, 433)
        )
        assert amounts.exempt_amount_lower == 12 * limits[0]
        assert amounts.exempt_amount_higher == 12 * limits[1]


def test_the_yearly_program_table_has_the_same_share(law):
    table = pytest.importorskip("populace_dynamics.yearly_program_table")
    for year, rates in law.fund_rates.items():
        assert rates.di == table.disability_share(year)


def test_the_nine_amounts_are_all_in_the_notice():
    assert len([name for name, year in ANNOUNCED if year == 2027]) == 9


def test_the_module_leaves_the_baselines_package_alone():
    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    names = [
        name
        for node in ast.walk(tree)
        for name in (
            [node.module or ""]
            if isinstance(node, ast.ImportFrom)
            else [alias.name for alias in getattr(node, "names", [])]
        )
    ]
    assert not any("baselines" in name for name in names)


# Faults that readers of earlier pieces found.


@dataclass(frozen=True)
class _Changed(_MadeUp):
    """A made-up report with some later figures replaced."""

    wage: object = None
    rate: object = None

    def awi(self, first, last):
        held = super().awi(first, last)
        if self.wage is not None and 2050 in held:
            held[2050] = self.wage[0]
        return held

    def cola_rates(self, first, last):
        held = super().cola_rates(first, last)
        if self.rate is not None:
            held = COLASeries({**held, 2050: self.rate[0]}, {})
        return held


def _changed_report(steady, **changes):
    return _Changed(steady.wages, steady.percent, steady.growth, **changes)


@pytest.mark.parametrize("lay", [announced_baseline, lambda report: report])
@pytest.mark.parametrize(
    "given", [None, float("nan"), float("inf"), "5", True, -0.01]
)
def test_a_later_figure_that_is_no_number_is_named(steady, lay, given):
    """Laid over with the notice, a yes once counted as a wage of $1."""
    for field, what in (("wage", "wage index"), ("rate", "increase")):
        report = lay(_changed_report(steady, **{field: (given,)}))
        detail = _refused("REPORT_LACKS_YEAR", _law, report, False)
        assert f"no {what} for 2050" in detail


def test_a_wage_of_nothing_is_no_wage_and_an_increase_of_nothing_is_one(
    steady,
):
    report = _changed_report(steady, wage=(0.0,))
    _refused("REPORT_LACKS_YEAR", _law, report, False)
    report = _changed_report(steady, rate=(0.0,))
    assert _law(report, False).increases[2050] == 0


def test_a_report_that_changes_its_mind_gives_one_law(steady, steady_law):
    """Maximums and quarters once came from two answers."""

    class _Wavers(_MadeUp):
        asked = []

        def awi(self, first, last):
            self.asked.append((first, last))
            more = 1 + (len(self.asked) - 1) / 100
            return {
                year: wage * (more if year > 2024 else 1)
                for year, wage in super().awi(first, last).items()
            }

    held = _law(_Wavers(steady.wages, steady.percent, steady.growth), False)
    assert len(_Wavers.asked) == 1
    assert held.quarter_amounts == steady_law.quarter_amounts
    assert held.wage_index == steady_law.wage_index


def test_parameters_with_other_wages_than_the_report_are_refused(steady):
    class _TwoIndexes(_MadeUp):
        def ssa_parameters(self, params):
            ssa = super().ssa_parameters(params)
            return replace(ssa, nawi={**ssa.nawi, 2099: 1.0})

    report = _TwoIndexes(steady.wages, steady.percent, steady.growth)
    detail = _refused("REPORT_DISAGREES", _law, report, False)
    assert "2099" in detail

    class _TooShort(_MadeUp):
        def ssa_parameters(self, params):
            ssa = super().ssa_parameters(params)
            wages = {y: w for y, w in ssa.nawi.items() if y != 2100}
            return replace(ssa, nawi=wages)

    report = _TooShort(steady.wages, steady.percent, steady.growth)
    assert "2100" in _refused("REPORT_DISAGREES", _law, report, False)


def test_the_callers_parameters_can_change_later(steady):
    params, rates = _params(), load_tax_rates()
    held = _law(steady, False, params=params, tax_rates=rates)
    before = copy.deepcopy(held.ssa)
    params.fra_months_by_birth_year.append((2050, 900))
    params.delayed_credit_by_birth_year.append((2050, 0.5))
    params.nawi[1960] = params.wage_base[2020] = 1.0
    rates["rows"][-1]["employee_employer_each"]["oasi"] = 0
    assert held.ssa == before
    assert held.payroll[2030].employee_rate == F(31, 500)


def test_fractions_of_numpys_narrow_numbers(law):
    """``Fraction(numpy.int16(300)) * 4000`` isn't 1,200,000."""
    narrow = F(np.int16(300))
    changed = replace(
        law,
        wage_index=dict.fromkeys(law.wage_index, narrow),
        price_index=dict.fromkeys(law.price_index, narrow),
        fund_rates=dict.fromkeys(law.fund_rates, FundRates(narrow, narrow)),
    )
    assert changed.in_prices_of(40_000, 2030, 2031) == 40_000
    assert changed.over_wages(9_000_000, 2030) == 30_000
    assert changed.fund_rates[2030].di * 4_000 == 1_200_000


@pytest.mark.parametrize("pair", [("a", F(1)), (F(1), None), (0.1, F(1))])
def test_a_funds_share_is_a_fraction(law, pair):
    rates = {**law.fund_rates, 2030: FundRates(*pair)}
    with pytest.raises(TypeError, match="fund_rates"):
        replace(law, fund_rates=rates)


@pytest.mark.parametrize("level", [F(0), F(-1)])
def test_an_index_of_nothing_compares_no_amounts(law, level):
    changed = replace(
        law,
        price_index={**law.price_index, 2030: level},
        wage_index={**law.wage_index, 2030: level},
    )
    for years in ((2030, 2031), (2031, 2030)):
        _refused("INDEX_NOT_ABOVE_ZERO", changed.in_prices_of, 1, *years)
    _refused("INDEX_NOT_ABOVE_ZERO", changed.over_wages, 1, 2030)


def test_the_notice_holds_in_the_last_year_asked_for(announced):
    assert announced.cola_rates(2023, 2026)[2026] == 0.036
    assert announced.awi(2024, 2025)[2025] == 72_800.33


def test_amounts_above_the_announced_ones_differ_too(announced):
    """Each of the nine, and the increase, is compared both ways."""
    growth = {y: announced.cpiw_growth(y) for y in range(1983, LAST + 1)}
    wages = {
        year: wage * (1.05 if year > 2024 else 1)
        for year, wage in announced.awi(1975, LAST).items()
    }
    percent = {y: 100 * r for y, r in announced.cola_rates(2023, LAST).items()}
    higher = _MadeUp(wages, percent | {2026: 3.7}, growth)
    detail = _refused("ANNOUNCED_DISAGREES", _law, higher, True)
    assert detail.count(" of 2027 is ") == 9
    assert "37/10, not 18/5" in detail
