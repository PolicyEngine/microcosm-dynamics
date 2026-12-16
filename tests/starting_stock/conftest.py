"""Install the import guard for the starting-stock package and its tests."""

import pytest

from tests.barred_imports import install

GUARD = install("populace_dynamics.starting_stock", "tests.starting_stock")


@pytest.fixture(scope="session")
def invented_ssa_parameters():
    """INVENTED parameters with the shape of ``SSAParameters``.

    Every value is invented for these tests and stands for no year's
    law: a full-retirement-age schedule by birth year, the two early
    reduction rates and their bracket, and delayed credits by birth
    year. No checkout is read.
    """
    from populace_dynamics.ss.params import SSAParameters

    return SSAParameters(
        nawi={},
        wage_base={},
        pia_factors=(0.85, 0.30, 0.12),
        fra_months_by_birth_year=[(1900, 774), (1940, 786), (1958, 798)],
        early_monthly_rates=(0.006, 0.004),
        early_first_bracket_months=30,
        pe_us_revision="INVENTED",
        delayed_credit_by_birth_year=[(1900, 0.04), (1942, 0.07)],
        max_delayed_months=48,
    )
