"""Statutory examples and properties; balances and owners are invented.

These tests read the pinned ``"data" / "external"`` RMD tables through
the rule API.
IRS examples retain their published dollar amounts; all other fixtures
are invented and contain no population observations.
"""

import json
import math
from datetime import date
from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from populace_dynamics.income_resources.retirement_rules import (
    AccountType,
    Birth1959Rule,
    HistoricalJointTableReading,
    applicable_age,
    lifetime_rmd_exempt,
    required_beginning_date,
    required_minimum_distribution,
    rmd_divisor,
)

PARAMETERS = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "external"
    / "income_resources"
    / "retirement_rules_v1"
    / "rmd"
    / "parameters.json"
)


def exact_quotient(balance, divisor):
    """Divide by the printed divisor, which carries one decimal place."""
    return Fraction(balance) * 10 / round(divisor * 10)


def assert_nearest_float(result, exact):
    """No float lies closer to the exact amount than the result does."""
    assert type(result) is float
    miss = abs(Fraction(result) - exact)
    for neighbor in (
        math.nextafter(result, -math.inf),
        math.nextafter(result, math.inf),
    ):
        assert miss <= abs(Fraction(neighbor) - exact)


@pytest.mark.parametrize(
    "birth,expected",
    [
        (date(1949, 6, 30), 70.5),
        (date(1949, 7, 1), 72),
        (date(1950, 12, 31), 72),
        (date(1951, 1, 1), 73),
        (date(1958, 12, 31), 73),
        (date(1960, 1, 1), 75),
    ],
)
def test_regulatory_birth_cohorts(birth, expected):
    """26 CFR 1.401(a)(9)-2(b)(2)(ii)--(vi), TD 10001."""
    assert applicable_age(birth) == expected


def test_1959_requires_named_reading():
    """TD 10001 reserves (b)(2)(v); REG-103529-23 proposes 73."""
    with pytest.raises(ValueError, match="explicit"):
        applicable_age(date(1959, 1, 1))
    assert (
        applicable_age(
            date(1959, 1, 1), birth1959=Birth1959Rule.IRS_PROPOSED_73
        )
        == 73
    )
    assert (
        applicable_age(date(1959, 1, 1), birth1959=Birth1959Rule.STATUTORY_75)
        == 75
    )


@pytest.mark.parametrize(
    "birth,expected",
    [
        (date(1942, 6, 30), date(2013, 4, 1)),
        (date(1942, 7, 1), date(2014, 4, 1)),
        (date(1949, 7, 1), date(2022, 4, 1)),
        (date(1950, 12, 31), date(2023, 4, 1)),
        (date(1951, 1, 1), date(2025, 4, 1)),
        (date(1960, 1, 1), date(2036, 4, 1)),
    ],
)
def test_beginning_date_all_regimes(birth, expected):
    """IRC 401(a)(9)(C)(i); SECURE §114 and SECURE 2.0 §107."""
    assert required_beginning_date(birth, "traditional_ira") == expected


def test_employer_retirement_and_owner_rules():
    """IRC 401(a)(9)(C)(i)--(ii); current-employer exception."""
    invented_birth = date(1951, 8, 20)
    assert (
        required_beginning_date(
            invented_birth, "employer_plan", still_working=True
        )
        is None
    )
    assert required_beginning_date(
        invented_birth, "employer_plan", retirement_year=2030
    ) == date(2031, 4, 1)
    for keyword in ("five_percent_owner", "plan_requires_age_start"):
        assert required_beginning_date(
            invented_birth,
            "employer_plan",
            still_working=True,
            **{keyword: True},
        ) == date(2025, 4, 1)
    assert required_beginning_date(
        invented_birth, "traditional_ira", still_working=True
    ) == date(2025, 4, 1)


@pytest.mark.parametrize(
    "year,spouse,divisor,rounded",
    [
        (2014, 69, 22.9, 4367),
        (2014, 64, 23.6, 4237),
        (2026, 69, 24.6, 4065),
        (2026, 64, 25.3, 3953),
    ],
)
def test_irs_owner_examples(year, spouse, divisor, rounded):
    """Pub 590 (2013) p36 and Pub 590-B, 'Which Table Do You Use'.

    Both publications give the $100,000, age-75 examples, first with a
    sole spouse six years younger and then eleven years younger.
    The API leaves rounding to the caller; the IRS prints whole dollars.
    """
    result = required_minimum_distribution(
        100_000,
        75,
        year,
        "traditional_ira",
        birth_date=date(year - 75, 5, 1),
        distribution_date_balance=100_000,
        spouse_age=spouse,
        sole_spouse_beneficiary=True,
    )
    assert_nearest_float(result, exact_quotient(100_000, divisor))
    assert round(result) == rounded


def test_irs_2013_justin_example():
    """Pub 590 (2013) p40, 'More than minimum received', Justin."""
    assert (
        round(
            required_minimum_distribution(
                38_400,
                70,
                2013,
                "traditional_ira",
                birth_date=date(1943, 6, 15),
                distribution_date_balance=38_400,
            )
        )
        == 1401
    )
    assert (
        round(
            required_minimum_distribution(
                34_800,
                71,
                2014,
                "traditional_ira",
                birth_date=date(1943, 6, 15),
                distribution_date_balance=34_800,
            )
        )
        == 1313
    )


def test_ten_year_spouse_boundary():
    """26 CFR 1.401(a)(9)-5(c)(2)(i) sets the sole-spouse threshold."""
    assert rmd_divisor(
        2026, 75, spouse_age=65, sole_spouse_beneficiary=True
    ) == rmd_divisor(2026, 75)
    assert rmd_divisor(
        2026, 75, spouse_age=64, sole_spouse_beneficiary=False
    ) == rmd_divisor(2026, 75)
    assert (
        rmd_divisor(2026, 75, spouse_age=64, sole_spouse_beneficiary=True)
        == 25.3
    )


def test_sole_spouse_takes_the_longer_period_before_2025():
    """TD 8987, 26 CFR 1.401(a)(9)-5 A-4(b)(1): the longer of two periods.

    At ages 117 and 106 the Uniform period is 1.9 and the Joint period is
    1.7. An invented $32,300 over 1.9 gives $17,000, below the $18,000
    left on the distribution date. Over 1.7 it would give $19,000.
    """
    assert (
        required_minimum_distribution(
            32_300,
            117,
            2019,
            "traditional_ira",
            birth_date=date(1902, 1, 1),
            distribution_date_balance=18_000,
            spouse_age=106,
            sole_spouse_beneficiary=True,
        )
        == 17_000
    )


def test_divisor_follows_each_rule_for_every_couple():
    """Every covered couple in both editions, against the raw tables.

    Through 2024, Treasury uses the longer period for any sole spouse
    beneficiary (TD 8987, 1.401(a)(9)-5 A-4(b)(1)). From 2025, it uses
    Joint when that spouse is more than ten years younger and Uniform
    otherwise (TD 10001, 1.401(a)(9)-5(c)). The two rules give different
    divisors only in the earlier tables, for the ten age pairs in the last
    assertion. Among spouses more than ten years younger, the two periods
    tie for ten age pairs in the tables from 2022, and eight of those are
    among the earlier ten.
    """
    tables = json.loads(PARAMETERS.read_text())
    disputed = tables["disputed_historical_joint_cell"]
    joint_shorter, ties_from_2022 = set(), set()
    for year, edition in (
        (2003, "2003"),
        (2021, "2003"),
        (2022, "2022"),
        (2024, "2022"),
        (2025, "2022"),
        (2100, "2022"),
    ):
        for age, uniform in tables[edition]["uniform"].items():
            for spouse, joint in tables[edition]["joint"][age].items():
                if edition == "2003" and (age, spouse) == ("97", "20"):
                    joint = disputed["irs_publication_63_0"]
                younger = int(age) - int(spouse) > 10
                if year < 2025:
                    expected = max(uniform, joint)
                else:
                    expected = joint if younger else uniform
                if younger and joint < uniform:
                    joint_shorter.add((edition, int(age), int(spouse)))
                if younger and joint == uniform and edition == "2022":
                    ties_from_2022.add((int(age), int(spouse)))
                assert younger or joint <= uniform
                assert (
                    rmd_divisor(
                        year,
                        int(age),
                        spouse_age=int(spouse),
                        sole_spouse_beneficiary=True,
                        historical_joint_table_reading="irs_publication_63_0",
                    )
                    == expected
                ), (year, age, spouse)
    assert len(ties_from_2022) == 10
    earlier = {(age, spouse) for _, age, spouse in joint_shorter}
    assert len(ties_from_2022 & earlier) == 8
    assert joint_shorter == {
        ("2003", age, spouse)
        for age in range(117, 121)
        for spouse in range(106, age - 10)
    }


def test_disputed_historical_joint_cell_requires_named_reading():
    """2020 CFR vol6 table4 vs Pub590 (2013) Appendix C, ages97/20."""
    invented_args = dict(
        year=2019, age=97, spouse_age=20, sole_spouse_beneficiary=True
    )
    with pytest.raises(ValueError, match="disputed"):
        rmd_divisor(**invented_args)
    assert (
        rmd_divisor(
            **invented_args,
            historical_joint_table_reading=HistoricalJointTableReading.CFR_LITERAL_60_3,
        )
        == 60.3
    )
    assert (
        rmd_divisor(
            **invented_args,
            historical_joint_table_reading=HistoricalJointTableReading.IRS_PUBLICATION_63_0,
        )
        == 63.0
    )
    with pytest.raises(ValueError, match="disputed"):
        required_minimum_distribution(
            100_000,
            account_type="traditional_ira",
            birth_date=date(1922, 1, 1),
            distribution_date_balance=100_000,
            **invented_args,
        )


def test_literal_cfr_monotonicity_counterexample_is_explicit():
    """The captured CFR's sole covered adjacent-age reversal is explicit."""
    kwargs = dict(
        spouse_age=20,
        sole_spouse_beneficiary=True,
        historical_joint_table_reading="cfr_literal_60_3",
    )
    assert 1 / rmd_divisor(2019, 97, **kwargs) > 1 / rmd_divisor(
        2019, 98, **kwargs
    )


@pytest.mark.parametrize("year", [2009, 2020])
def test_statutory_waivers(year):
    """Pub L 110-458 §201 and CARES Act §2203 waive owner DC RMDs."""
    assert (
        required_minimum_distribution(
            100_000,
            80,
            year,
            "traditional_ira",
            birth_date=date(year - 80, 1, 1),
            distribution_date_balance=100_000,
        )
        == 0
    )


def test_designated_roth_transition_preserves_2023_obligation():
    """SECURE 2.0 §325(b)(2) preserves unpaid first-2023 RMDs."""
    assert (
        required_minimum_distribution(
            100_000,
            73,
            2023,
            "designated_roth",
            birth_date=date(1950, 1, 1),
            distribution_date_balance=100_000,
            retirement_year=2023,
        )
        > 0
    )
    assert (
        required_minimum_distribution(
            100_000,
            74,
            2024,
            "designated_roth",
            birth_date=date(1950, 1, 1),
            distribution_date_balance=100_000,
            retirement_year=2023,
        )
        == 0
    )


INVENTED_BALANCES = st.one_of(
    st.floats(min_value=0, max_value=1e15, allow_nan=False),
    st.integers(0, 2**63).map(lambda dollars: int(float(dollars))),
)


@settings(deadline=None)
@given(
    INVENTED_BALANCES,
    INVENTED_BALANCES,
    st.integers(2003, 2100),
    st.integers(0, 120),
    st.sampled_from(list(AccountType)),
    st.integers(0, 120),
    st.booleans(),
)
def test_rmd_bounded_and_exempt(
    invented_balance,
    invented_distribution_balance,
    year,
    age,
    account,
    spouse,
    sole,
):
    """Zero, the prior balance and the distribution-date balance bound it."""
    if account == AccountType.DESIGNATED_ROTH and year < 2006:
        with pytest.raises(ValueError):
            lifetime_rmd_exempt(year, account)
        return
    result = required_minimum_distribution(
        invented_balance,
        age,
        year,
        account,
        birth_date=date(year - age, 1, 1),
        distribution_date_balance=invented_distribution_balance,
        retirement_year=year,
        birth1959="irs_proposed_73",
        spouse_age=spouse,
        sole_spouse_beneficiary=sole,
        historical_joint_table_reading="irs_publication_63_0",
    )
    assert 0 <= result <= invented_balance
    assert result <= invented_distribution_balance
    if lifetime_rmd_exempt(year, account):
        assert result == 0


@pytest.mark.parametrize(
    "invented_distribution_balance,expected",
    [
        (0, 0),
        (1_000, 1_000),
        (100_000 / 24.6 - 0.01, 100_000 / 24.6 - 0.01),
        (100_000 / 24.6, 100_000 / 24.6),
        (100_000 / 24.6 + 0.01, 100_000 / 24.6),
        (250_000, 100_000 / 24.6),
    ],
)
def test_distribution_date_balance_caps_the_amount(
    invented_distribution_balance, expected
):
    """26 CFR 1.401(a)(9)-5(a)(1), TD 10001; TD 8987 -5 A-1(a).

    The amount never exceeds the entire account balance on the date of
    the distribution. A larger balance that day doesn't raise it.
    """
    assert (
        required_minimum_distribution(
            100_000,
            75,
            2026,
            "traditional_ira",
            birth_date=date(1951, 5, 1),
            distribution_date_balance=invented_distribution_balance,
        )
        == expected
    )


@pytest.mark.parametrize(
    "name", ["prior_year_end_balance", "distribution_date_balance"]
)
@pytest.mark.parametrize(
    "invented,message",
    [
        (2**53 + 1, "convert to a float exactly"),
        (2**53 + 3, "convert to a float exactly"),
        (10**400, "convert to a float exactly"),
        (np.int64(100_000), "plain int or float"),
        (np.uint8(100), "plain int or float"),
        (np.float64(100_000), "plain int or float"),
        (Fraction(100_000), "plain int or float"),
        (True, "plain int or float"),
        (-1, "finite and nonnegative"),
        (float("nan"), "finite and nonnegative"),
        (float("inf"), "finite and nonnegative"),
    ],
)
def test_balance_the_function_cannot_hold_exactly_raises(
    name, invented, message
):
    """A float would round 2**53 + 3 up, above the balance itself.

    NumPy compares an integer with a float by rounding the integer, so
    the function refuses NumPy scalars before it compares anything.
    """
    balances = {
        "prior_year_end_balance": 100_000,
        "distribution_date_balance": 100_000,
    }
    with pytest.raises(ValueError, match=f"{name} must.*{message}"):
        required_minimum_distribution(
            age=75,
            year=2026,
            account_type="traditional_ira",
            birth_date=date(1951, 1, 1),
            **(balances | {name: invented}),
        )


def test_whole_dollar_quotient_stays_whole():
    """An invented $6,150 over 24.6 is $250.

    The float nearest 24.6 differs from it, and dividing by that float
    gives a different amount.
    """
    assert 6_150 / 24.6 != 250
    assert (
        required_minimum_distribution(
            6_150,
            75,
            2026,
            "traditional_ira",
            birth_date=date(1951, 1, 1),
            distribution_date_balance=6_150,
        )
        == 250
    )


@settings(deadline=None)
@given(
    INVENTED_BALANCES,
    INVENTED_BALANCES,
    st.integers(2003, 2100).filter(lambda year: year not in (2009, 2020)),
    st.integers(75, 120),
    st.integers(0, 120),
    st.booleans(),
)
def test_distribution_date_cap_differential(
    invented_balance, invented_distribution_balance, year, age, spouse, sole
):
    """When an amount is due, it is the lesser of quotient and balance."""
    reading = "irs_publication_63_0"
    quotient = exact_quotient(
        invented_balance,
        rmd_divisor(
            year,
            age,
            spouse_age=spouse,
            sole_spouse_beneficiary=sole,
            historical_joint_table_reading=reading,
        ),
    )
    result = required_minimum_distribution(
        invented_balance,
        age,
        year,
        "traditional_ira",
        birth_date=date(year - age, 1, 1),
        distribution_date_balance=invented_distribution_balance,
        birth1959="statutory_75",
        spouse_age=spouse,
        sole_spouse_beneficiary=sole,
        historical_joint_table_reading=reading,
    )
    if invented_distribution_balance < quotient:
        assert result == invented_distribution_balance
    else:
        assert_nearest_float(result, quotient)


@settings(deadline=None)
@given(st.integers(1900, 2100), st.sampled_from(list(Birth1959Rule)))
def test_applicable_age_monotone(birth_year, reading):
    assert applicable_age(
        date(birth_year, 1, 1), birth1959=reading
    ) <= applicable_age(date(birth_year + 1, 1, 1), birth1959=reading)


@settings(deadline=None)
@given(st.sampled_from([2019, 2022]), st.integers(70, 119))
def test_uniform_fraction_monotone(year, age):
    if year >= 2022 and age < 72:
        with pytest.raises(ValueError):
            rmd_divisor(year, age)
        return
    assert 1 / rmd_divisor(year, age) <= 1 / rmd_divisor(year, age + 1)


@settings(deadline=None)
@given(
    st.sampled_from([2019, 2022]),
    st.integers(70, 119),
    st.integers(0, 58),
)
def test_joint_fraction_monotone(year, age, spouse):
    if year >= 2022 and age < 72:
        with pytest.raises(ValueError):
            rmd_divisor(
                year, age, spouse_age=spouse, sole_spouse_beneficiary=True
            )
        return
    assert 1 / rmd_divisor(
        year,
        age,
        spouse_age=spouse,
        sole_spouse_beneficiary=True,
        historical_joint_table_reading="irs_publication_63_0",
    ) <= 1 / rmd_divisor(
        year,
        age + 1,
        spouse_age=spouse,
        sole_spouse_beneficiary=True,
        historical_joint_table_reading="irs_publication_63_0",
    )


@settings(deadline=None)
@given(st.integers(2003, 2100), st.integers(72, 120))
def test_balance_divisor_differential(year, age):
    """The direct table formula agrees with owner obligation when due."""
    invented_balance = 100_000
    result = required_minimum_distribution(
        invented_balance,
        age,
        year,
        "traditional_ira",
        birth_date=date(year - age, 1, 1),
        distribution_date_balance=invented_balance,
        birth1959="irs_proposed_73",
    )
    beginning = required_beginning_date(
        date(year - age, 1, 1),
        "traditional_ira",
        birth1959="irs_proposed_73",
        distribution_year=year,
    )
    if year >= beginning.year - 1 and year not in (2009, 2020):
        assert_nearest_float(
            result, exact_quotient(invented_balance, rmd_divisor(year, age))
        )
    else:
        assert result == 0


@pytest.mark.parametrize("year", [2002, 9999, True, 2022.0])
def test_year_refusals(year):
    for rule in (
        lambda: rmd_divisor(year, 75),
        lambda: lifetime_rmd_exempt(year, "roth_ira"),
    ):
        with pytest.raises(ValueError):
            rule()


@pytest.mark.parametrize("age", [-1, 121, True, 73.5, "75"])
def test_age_refusals(age):
    with pytest.raises(ValueError):
        rmd_divisor(2026, age)


@pytest.mark.parametrize("year,age", [(2021, 69), (2022, 71)])
def test_table_coverage_refusal(year, age):
    for spouse in (None, 0):
        with pytest.raises(ValueError):
            rmd_divisor(
                year,
                age,
                spouse_age=spouse,
                sole_spouse_beneficiary=spouse is not None,
            )


@pytest.mark.parametrize("account", ["inherited_ira", "457b", "", None])
def test_account_refusals(account):
    with pytest.raises(ValueError):
        lifetime_rmd_exempt(2026, account)


@pytest.mark.parametrize(
    "change",
    [
        {"prior_year_end_balance": -1},
        {"prior_year_end_balance": float("inf")},
        {"prior_year_end_balance": float("nan")},
        {"prior_year_end_balance": True},
        {"prior_year_end_balance": "100"},
        {"distribution_date_balance": -1},
        {"distribution_date_balance": float("inf")},
        {"distribution_date_balance": float("nan")},
        {"distribution_date_balance": True},
        {"distribution_date_balance": "100"},
        {"distribution_date_balance": None},
        {"age": 74},
        {"birth_date": "1951-01-01"},
        {"birth_date": date(1799, 1, 1)},
        {"spouse_age": -1},
        {"sole_spouse_beneficiary": True},
        {"sole_spouse_beneficiary": 1},
        {"still_working": 1},
        {"five_percent_owner": 1},
        {"plan_requires_age_start": 1},
        {"retirement_year": 1900},
        {"still_working": True, "retirement_year": 2025},
        {"account_type": "employer_plan"},
        {"birth1959": "pick_73_silently"},
        {"historical_joint_table_reading": "silently_smooth"},
    ],
)
def test_rmd_invalid_arguments_refuse(change):
    invented = dict(
        prior_year_end_balance=100_000,
        age=75,
        year=2026,
        account_type="traditional_ira",
        birth_date=date(1951, 1, 1),
        distribution_date_balance=100_000,
    )
    with pytest.raises(ValueError):
        required_minimum_distribution(**(invented | change))


def test_distribution_date_balance_has_no_default():
    """A caller can't forget the cap: leaving the balance out raises."""
    with pytest.raises(TypeError, match="distribution_date_balance"):
        required_minimum_distribution(
            100_000,
            75,
            2026,
            "traditional_ira",
            birth_date=date(1951, 1, 1),
        )


@pytest.mark.parametrize(
    "change",
    [
        {"spouse_age": -1},
        {"prior_year_end_balance": -1},
        {"distribution_date_balance": -1},
    ],
)
def test_exemption_does_not_hide_invalid_inputs(change):
    invented = dict(
        prior_year_end_balance=100,
        age=75,
        year=2026,
        account_type="roth_ira",
        birth_date=date(1951, 1, 1),
        distribution_date_balance=100,
    )
    assert required_minimum_distribution(**invented) == 0
    with pytest.raises(ValueError):
        required_minimum_distribution(**(invented | change))
