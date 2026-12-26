"""Quarter-of-coverage amounts after 2027, on named and invented wage paths.

The invented paths are not forecasts. The Trustees' path is the one that
the baseline tr2026_intermediate carries; no test shows that it is right.
"""

from dataclasses import FrozenInstanceError
from datetime import date
from decimal import Decimal
from fractions import Fraction
from types import MappingProxyType, SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.baselines import get_baseline
from populace_dynamics.min_benefit_track_m.coverage import (
    statutory_qc_amounts,
)
from populace_dynamics.track_b._insured_status_qc import QC_AMOUNTS
from populace_dynamics.track_b.insured_status import (
    CoverageYear,
    EarningsProvenance,
    InsuredTest,
    Person,
    insured_status,
)
from populace_dynamics.track_b.quarter_amounts import (
    QuarterAmounts,
    QuarterAmountUnavailable,
    WagePath,
    project_quarter_amounts,
    quarters_credited,
    wage_path_from_baseline,
)

OBSERVED = EarningsProvenance.OBSERVED
SSA_2025 = "72800.33"


@pytest.fixture(scope="module")
def trustees():
    return wage_path_from_baseline(get_baseline("tr2026_intermediate"), 2100)


def _path(wages, name="invented"):
    return WagePath(name, wages, {year: f"source {year}" for year in wages})


def _with(path, **changes):
    """``path`` with the wages of ``y2025=...`` changed, or None dropped."""
    wages = dict(path.wages)
    for label, wage in changes.items():
        if wage is None:
            del wages[int(label[1:])]
        else:
            wages[int(label[1:])] = wage
    return _path(wages)


@pytest.fixture(scope="module")
def invented(trustees):
    wages = {
        year: str(Decimal(repr(float(wage))))
        for year, wage in trustees.wages.items()
        if year <= 2025
    }
    wages |= {2026: 70000.0, 2027: 74000.0, 2028: 70000.0, 2029: 103890.1648}
    return _path(wages)


# --- The amounts ---------------------------------------------------------


def test_trustees_amounts(trustees):
    result = project_quarter_amounts(trustees, 2030)
    assert dict(result.later_amounts) == {2028: 2040, 2029: 2120, 2030: 2210}
    assert result.path is trustees


def test_trustees_gap_for_2027(trustees):
    result = project_quarter_amounts(trustees, 2028)
    assert result.gaps == ((2027, 1970, 1950),)
    assert result.amounts[2027] == 1970


def test_gap_for_2027_is_never_below_the_amount_for_2026(trustees):
    # 250 x 60,000 / 9,226.48 = 1,625.76, and 2026's amount is 1,890.
    result = project_quarter_amounts(_with(trustees, y2025=60000), 2028)
    assert result.gaps == ((2027, 1970, 1890),)


def test_no_gap_with_the_published_2025_wage(trustees):
    path = _with(trustees, y2025=SSA_2025)
    result = project_quarter_amounts(path, 2030)
    assert result.gaps == ()
    assert dict(result.later_amounts) == {2028: 2040, 2029: 2120, 2030: 2210}


def test_invented_amounts_keep_last_years_and_round_ties_up(invented):
    result = project_quarter_amounts(invented, 2031)
    assert dict(result.later_amounts) == {
        2028: 1970,
        2029: 2010,
        2030: 2010,
        2031: 2820,
    }
    unrounded = 250 * invented.wages[2029] / invented.wages[1976]
    assert unrounded == 2815


def test_wages_before_1976_change_nothing(trustees):
    path = _with(trustees, y1975="8630.92")
    assert list(path.wages)[:2] == [1975, 1976]
    result = project_quarter_amounts(path, 2030)
    assert dict(result.later_amounts) == {2028: 2040, 2029: 2120, 2030: 2210}


def test_published_years_stay_published(trustees, invented):
    for path in (trustees, invented):
        amounts = project_quarter_amounts(path, 2028).amounts
        assert {y: a for y, a in amounts.items() if y <= 2027} == QC_AMOUNTS
        assert list(amounts) == list(range(1978, 2029))
        assert {type(amount) for amount in amounts.values()} == {int}


def test_basis_names_the_wage_source(trustees, invented):
    basis = project_quarter_amounts(trustees, 2030).basis
    assert basis[1978] == basis[2027] == "published"
    assert basis[2028] == "tr2026_vi_g1_projected"
    assert list(basis) == list(range(1978, 2031))
    # 2030 keeps 2029's amount, and still names the wage of 2028.
    assert project_quarter_amounts(invented, 2030).basis[2030] == "source 2028"


def test_results_are_read_only_copies(trustees):
    wages = dict(trustees.wages)
    path = _path(wages)
    wages[2026] = Fraction(1)
    assert path.wages[2026] == Fraction("75246.7")
    result = project_quarter_amounts(path, 2028)
    for mapping in (
        path.wages,
        path.sources,
        result.amounts,
        result.later_amounts,
        result.basis,
    ):
        assert type(mapping) is MappingProxyType
    with pytest.raises(FrozenInstanceError):
        path.name = "other"
    with pytest.raises(FrozenInstanceError):
        result.gaps = ()


def test_later_changes_to_the_sources_and_amounts_reach_nothing(trustees):
    sources = dict(trustees.sources)
    path = WagePath("invented", trustees.wages, sources)
    sources[2026] = "changed"
    assert path.sources == trustees.sources
    amounts, basis = {2028: 2040}, {2028: "a source"}
    result = QuarterAmounts(path, amounts, amounts, basis, ())
    amounts[2028], basis[2028] = 0, "changed"
    assert result.amounts == result.later_amounts == {2028: 2040}
    assert result.basis == {2028: "a source"}


# --- A table made by hand ------------------------------------------------


def _table(amounts, later=None):
    if later is None:
        later = {year: a for year, a in amounts.items() if year > 2027}
    path = _path({1976: "9226.48"})
    return QuarterAmounts(path, amounts, later, {}, ())


@pytest.mark.parametrize(
    "amount",
    [-2040, 0, 2041, 2045, 2040.0, Fraction(2040), "2040", True, None],
)
@pytest.mark.parametrize("year", [1978, 2028])
def test_an_amount_is_a_positive_multiple_of_ten(year, amount):
    with pytest.raises(ValueError, match=f"the amount of {year}.*of ten"):
        _table({year: amount})


@pytest.mark.parametrize(
    ("amounts", "year"),
    [
        ({2027: 1970, 2028: 1960}, 2028),
        ({2030: 2030, 2029: 2040, 2028: 2040}, 2030),
        ({1978: 250, 1979: 240, 1980: 290}, 1979),
        ({2028: 2040, 2031: 2030}, 2031),
    ],
)
def test_no_amount_falls(amounts, year):
    with pytest.raises(ValueError, match=f"the amount of {year}.*below"):
        _table(amounts)


@pytest.mark.parametrize(
    ("later", "years"),
    [
        ({2028: 2050, 2029: 2120}, r"\[2028\]"),
        ({2028: 2040}, r"\[2029\]"),
        ({2028: 2040, 2029: 2120, 2030: 2210}, r"\[2030\]"),
        ({2027: 1970, 2028: 2040, 2029: 2120}, r"\[2027\]"),
        ({}, r"\[2028, 2029\]"),
    ],
)
def test_later_amounts_are_those_of_the_table(later, years):
    amounts = {2027: 1970, 2028: 2040, 2029: 2120}
    with pytest.raises(ValueError, match=f"later_amounts.*{years}"):
        _table(amounts, later)
    assert _table(amounts).later_amounts == {2028: 2040, 2029: 2120}


def test_a_table_keeps_the_amounts_that_it_checked():
    # Pairs can be read only once.
    pairs = zip((2029, 2027, 2028), (2120, 1970, 2040), strict=True)
    table = _table(pairs, {2029: 2120, 2028: 2040})
    assert list(table.amounts.items()) == [
        (2027, 1970),
        (2028, 2040),
        (2029, 2120),
    ]
    assert list(table.later_amounts.items()) == [(2028, 2040), (2029, 2120)]
    assert quarters_credited(table, 2028, 4080) == 2


def test_the_years_of_a_table_are_whole():
    for year in ("2028", 2028.0, True):
        with pytest.raises(TypeError):
            _table({year: 2040}, {})
        with pytest.raises(TypeError):
            _table({2028: 2040}, {year: 2040})
        with pytest.raises(TypeError):
            QuarterAmounts(_path({1976: 1}), {}, {}, {year: "a"}, ())


class _Pairs(dict):
    """A mapping whose items are the pairs that it was made with."""

    def __init__(self, pairs):
        super().__init__(pairs)
        self.pairs = list(pairs)

    def items(self):
        return self.pairs


@pytest.mark.parametrize("kind", [list, iter, _Pairs])
@pytest.mark.parametrize(
    "pairs",
    [
        [(2028, 2040), (2028, 2050)],
        [(2028, 2050), (2028, 2040)],
        # Also when both agree.
        [(2028, 2040), (2028, 2040)],
    ],
)
def test_a_year_that_stands_twice_in_a_table_is_refused(kind, pairs):
    path, last = _path({1976: 1}), dict(pairs)
    with pytest.raises(ValueError, match="the amount year 2028 .* twice"):
        QuarterAmounts(path, kind(pairs), last, {}, ())
    with pytest.raises(ValueError, match="later amount year 2028 .* twice"):
        QuarterAmounts(path, last, kind(pairs), {}, ())
    with pytest.raises(ValueError, match="basis year 2028 .* twice"):
        QuarterAmounts(path, last, last, kind(pairs), ())
    # Two years with the same amount are no fault.
    both = [(2028, 2040), (2029, 2040)]
    table = QuarterAmounts(path, kind(both), kind(both), kind(both), ())
    for name in ("amounts", "later_amounts", "basis"):
        assert list(getattr(table, name).items()) == both


def test_a_year_that_stands_twice_in_a_wage_path_is_refused():
    wages = _Pairs([(1976, 1), (1976, 2)])
    with pytest.raises(ValueError, match="wage year 1976 .* twice"):
        WagePath("invented", wages, {1976: "a"})
    sources = _Pairs([(1976, "a"), (1976, "b")])
    with pytest.raises(ValueError, match="source year 1976 .* twice"):
        WagePath("invented", {1976: 1}, sources)


# --- Reading a wage ------------------------------------------------------


@pytest.mark.parametrize(
    "wage",
    [
        9226.48,
        "9226.48",
        Decimal("9226.48"),
        Fraction("9226.48"),
        np.float64(9226.48),
    ],
)
def test_every_wage_type_reads_as_the_same_dollars(wage):
    read = _path({1976: wage}).wages[1976]
    assert read == Fraction(922648, 100)
    assert type(read) is Fraction


def test_an_exact_wage_is_not_rounded(trustees):
    # As a float this is 92,449.3296, whose product is 2,505, a tie.
    text = "92449.3295999999999999"
    assert float(text) == 92449.3296
    for wage, amount in (
        (text, 2500),
        (Decimal(text), 2500),
        ("92449.3296", 2510),
    ):
        path = _with(trustees, y2026="92264.80", y2027=wage)
        result = project_quarter_amounts(path, 2029)
        assert dict(result.later_amounts) == {2028: 2500, 2029: amount}


def test_whole_dollar_wage():
    assert _path({1976: 9000}).wages[1976] == 9000


@pytest.mark.parametrize(
    "wage",
    [0, -1, 0.0, float("nan"), float("inf"), "NaN", "Infinity", "", "a lot"],
)
def test_wage_must_be_positive_and_finite(wage):
    with pytest.raises(ValueError, match="the wage of 1976"):
        _path({1976: wage})


@pytest.mark.parametrize("wage", [True, None, np.int64(9000), 1j, [9000]])
def test_wage_of_another_type(wage):
    with pytest.raises(TypeError):
        _path({1976: wage})


def test_wage_path_labels():
    for name in ("", "  "):
        with pytest.raises(ValueError):
            _path({1976: 1}, name=name)
    with pytest.raises(TypeError):
        _path({1976: 1}, name=None)
    with pytest.raises(ValueError):
        WagePath("invented", {1976: 1}, {})
    with pytest.raises(ValueError):
        WagePath("invented", {1976: 1}, {1976: "a", 1977: "b"})
    with pytest.raises(ValueError):
        WagePath("invented", {1976: 1}, {1977: "a"})
    with pytest.raises(TypeError):
        WagePath("invented", {1976: 1}, {1976: None})
    for year in (True, "1976", 1976.0, np.int64(1976)):
        with pytest.raises(TypeError):
            _path({year: 1})


def test_wages_and_sources_must_be_mappings():
    # A Series can hold a year twice, and one of the two wages would be lost.
    twice = pd.Series([1.0, 2.0], index=[1976, 1976])
    for wages in (twice, [(1976, 1)], None):
        with pytest.raises(TypeError, match="wages"):
            WagePath("invented", wages, {1976: "a"})
    for sources in (pd.Series({1976: "a"}), "SSA", None):
        with pytest.raises(TypeError, match="sources"):
            WagePath("invented", {1976: 1}, sources)


# --- Baselines -----------------------------------------------------------


def test_baseline_values_sources_and_name():
    baseline = get_baseline("tr2026_intermediate")
    path = wage_path_from_baseline(baseline, 2027)
    assert path.name == "tr2026_intermediate"
    assert list(path.wages) == list(range(1976, 2028))
    assert path.wages[2027] == Fraction("78286.92")
    assert path.sources[2025] == baseline.value_sources(2025)["awi"]


@pytest.mark.parametrize("last", [True, 2050.9, "2050", None])
def test_last_wage_year_is_never_cut_to_a_whole_year(last):
    # This baseline would read 2050.9 and "2050" as 2050.
    with pytest.raises(TypeError, match="last_wage_year"):
        wage_path_from_baseline(get_baseline("cbo2026_long_term"), last)


def test_baseline_errors_pass_through():
    class Gap(LookupError):
        pass

    def awi(first, last):
        raise Gap(f"{first}-{last}")

    with pytest.raises(Gap, match="1976-2300"):
        wage_path_from_baseline(SimpleNamespace(name="x", awi=awi), 2300)

    unsourced = SimpleNamespace(
        name="x",
        awi=lambda first, last: {1976: 9226.48},
        value_sources=lambda year: {"cola": "another series"},
    )
    with pytest.raises(KeyError, match="awi"):
        wage_path_from_baseline(unsourced, 1976)


def test_2026_long_term_baseline():
    path = wage_path_from_baseline(get_baseline("cbo2026_long_term"), 2028)
    result = project_quarter_amounts(path, 2030)
    assert dict(result.later_amounts) == {2028: 2050, 2029: 2130, 2030: 2210}
    assert result.gaps == ()


def test_2008_baseline_is_refused():
    path = wage_path_from_baseline(get_baseline("tr2008_intermediate"), 2028)
    with pytest.raises(QuarterAmountUnavailable) as caught:
        project_quarter_amounts(path, 2030)
    assert caught.value.reason == "wage_path_misses_published_amounts"
    assert caught.value.years == tuple(range(2010, 2027))


# --- Refusals ------------------------------------------------------------


def _refusal(function, *args):
    with pytest.raises(QuarterAmountUnavailable) as caught:
        function(*args)
    assert isinstance(caught.value, LookupError)
    return caught.value.reason, caught.value.years


def test_missing_wage_is_never_filled(trustees):
    path = _with(trustees, y2027=None)
    assert project_quarter_amounts(path, 2028).amounts[2028] == 2040
    assert _refusal(project_quarter_amounts, path, 2029) == (
        "wage_year_missing",
        (2027,),
    )


def test_a_path_that_ends_too_early_is_never_carried_on():
    path = wage_path_from_baseline(get_baseline("tr2026_intermediate"), 2028)
    assert max(project_quarter_amounts(path, 2030).amounts) == 2030
    assert _refusal(project_quarter_amounts, path, 2033) == (
        "wage_year_missing",
        (2029, 2030, 2031),
    )


def test_every_missing_wage_year_is_listed_in_order(trustees):
    path = _with(trustees, y1999=None, y1976=None, y2026=None, y2027=None)
    assert _refusal(project_quarter_amounts, path, 2028) == (
        "wage_year_missing",
        (1976, 1999, 2026),
    )


def test_a_missing_wage_year_is_named_before_the_other_faults(trustees):
    path = _with(trustees, y1976="9226.49", y2023=70000, y2027=None)
    assert _refusal(project_quarter_amounts, path, 2029) == (
        "wage_year_missing",
        (2027,),
    )


def test_base_wage_differs(trustees):
    path = _with(trustees, y1976="9226.49", y2023=70000)
    assert _refusal(project_quarter_amounts, path, 2028) == (
        "base_wage_differs",
        (1976,),
    )


def test_wage_path_misses_published_amounts(trustees):
    assert _refusal(
        project_quarter_amounts, _with(trustees, y2023=70000), 2028
    ) == ("wage_path_misses_published_amounts", (2025,))
    assert _refusal(
        project_quarter_amounts, _with(trustees, y2023=70000, y1980=1), 2028
    ) == ("wage_path_misses_published_amounts", (1982, 2025))


@pytest.mark.parametrize("year", [1979, 2026])
def test_the_check_covers_its_first_and_last_year(trustees, year):
    path = _with(trustees, **{f"y{year - 2}": 200000})
    assert _refusal(project_quarter_amounts, path, 2028) == (
        "wage_path_misses_published_amounts",
        (year,),
    )


@pytest.mark.parametrize("year", [1977, 2031])
def test_amount_year_missing(trustees, year):
    amounts = project_quarter_amounts(trustees, 2030)
    assert _refusal(quarters_credited, amounts, year, 100) == (
        "amount_year_missing",
        (year,),
    )


@pytest.mark.parametrize(
    "pay", [None, float("nan"), np.nan, Decimal("NaN"), "NaN"]
)
def test_covered_pay_unknown(trustees, pay):
    amounts = project_quarter_amounts(trustees, 2030)
    assert _refusal(quarters_credited, amounts, 2028, pay) == (
        "covered_pay_unknown",
        (2028,),
    )


def test_last_year_input_errors(trustees):
    with pytest.raises(ValueError):
        project_quarter_amounts(trustees, 2027)
    for last_year in (True, 2028.0, "2028", None):
        with pytest.raises(TypeError):
            project_quarter_amounts(trustees, last_year)
    with pytest.raises(TypeError):
        project_quarter_amounts(dict(trustees.wages), 2028)


def test_pay_input_errors(trustees):
    amounts = project_quarter_amounts(trustees, 2028)
    for pay in (-1, -0.01, float("inf"), "-Infinity", "a lot"):
        with pytest.raises(ValueError):
            quarters_credited(amounts, 2028, pay)
    for pay in (True, [1], np.int64(1)):
        with pytest.raises(TypeError):
            quarters_credited(amounts, 2028, pay)
    for year in (True, "2028", 2028.0):
        with pytest.raises(TypeError):
            quarters_credited(amounts, year, 1)
    with pytest.raises(TypeError):
        quarters_credited(dict(amounts.amounts), 2028, 1)


# --- The quarters --------------------------------------------------------


@pytest.mark.parametrize(
    ("pay", "quarters"),
    [
        (0, 0),
        (2039.99, 0),
        (2040, 1),
        ("8159.99", 3),
        # As a float this is 2,040.
        ("2039.99999999999999", 0),
        (Decimal("2039.99999999999999"), 0),
        # As a float this is 8,160.
        (8160 - Fraction(1, 10**20), 3),
        (np.float64(8160), 4),
        (100000, 4),
    ],
)
def test_quarters_in_2028(trustees, pay, quarters):
    amounts = project_quarter_amounts(trustees, 2028)
    assert isinstance(amounts, QuarterAmounts)
    credited = quarters_credited(amounts, 2028, pay)
    assert credited == quarters
    assert type(credited) is int


@pytest.mark.parametrize(
    ("year", "pay", "quarters"),
    [(1978, 249.99, 0), (1978, 250, 1), (2010, 4479, 3), (2027, 7880, 4)],
)
def test_quarters_in_a_published_year(trustees, year, pay, quarters):
    amounts = project_quarter_amounts(trustees, 2028)
    assert quarters_credited(amounts, year, pay) == quarters


def test_quarters_through_the_insured_status_rule(trustees):
    amounts = project_quarter_amounts(trustees, 2029)
    person = Person(
        date(2004, 3, 10),
        prior_disability_periods_provenance=OBSERVED,
        sspa211_applies=False,
        sspa211_provenance=OBSERVED,
    )
    years = {
        year: CoverageYear(OBSERVED, wages=Fraction(0))
        for year in range(2004, 2028)
    }
    for year, expected in ((2028, 3), (2029, 2)):
        count = quarters_credited(amounts, year, 6120)
        assert count == expected
        years[year] = CoverageYear(OBSERVED, qc_count=count)
    status = insured_status(
        person, years, date(2029, 12, 1), test=InsuredTest.FULLY
    )
    assert status.fully.required == 6
    assert status.fully.qc_count_upper == 5
    assert status.fully.insured is False


# --- Drawn paths ---------------------------------------------------------


@pytest.fixture(scope="module")
def drawn(trustees):
    """200 invented paths from the published 2025 wage, and their amounts."""
    rng = np.random.default_rng(20261224)
    known = {y: w for y, w in trustees.wages.items() if y <= 2024}
    paths = []
    for growth in rng.normal(0.03, 0.05, size=(200, 40)):
        levels = 72800.33 * np.cumprod(1 + growth)
        wages = known | {2025: SSA_2025}
        wages |= {2026 + i: f"{level:.2f}" for i, level in enumerate(levels)}
        path = _path(wages)
        paths.append((path, project_quarter_amounts(path, 2067)))
    return paths


def test_drawn_amounts_are_tens_and_never_fall(drawn):
    for _, result in drawn:
        amounts = list(result.amounts.values())
        assert all(amount % 10 == 0 for amount in amounts)
        assert amounts == sorted(amounts)


def test_drawn_paths_agree_with_the_separate_code(drawn):
    for path, result in drawn:
        assert statutory_qc_amounts(path.wages, 2067) == result.amounts


def test_a_higher_wage_lowers_no_amount(drawn):
    rng = np.random.default_rng(20261225)
    raised_some = 0
    for path, before in drawn:
        year = int(rng.integers(2026, 2066))
        factor = Fraction(int(rng.integers(101, 150)), 100)
        raised = _with(path, **{f"y{year}": path.wages[year] * factor})
        after = project_quarter_amounts(raised, 2067)
        for y, amount in before.amounts.items():
            assert after.amounts[y] >= amount
            if y < year + 2:
                assert after.amounts[y] == amount
        assert after.gaps == before.gaps
        raised_some += after.amounts != before.amounts
    assert raised_some > 150


def test_a_higher_2025_wage_changes_only_the_gaps(drawn):
    for path, before in drawn:
        after = project_quarter_amounts(_with(path, y2025=80000), 2067)
        assert after.amounts == before.amounts
        assert after.later_amounts == before.later_amounts
        assert after.basis == before.basis
        assert before.gaps == ()
        assert after.gaps == ((2027, 1970, 2170),)
