"""Public figures of the law, standing in for the support file of the tests."""

from populace_dynamics.ss.params import SSAParameters

AGES = {1900: 65 * 12, 1943: 66 * 12, 1960: 67 * 12}
AGES |= {year: 65 * 12 + 2 * (year - 1937) for year in range(1938, 1943)}
AGES |= {year: 66 * 12 + 2 * (year - 1954) for year in range(1955, 1960)}
CREDITS = {1917: 0.03, 1925: 0.035, 1927: 0.04, 1929: 0.045, 1931: 0.05}
CREDITS |= {1933: 0.055, 1935: 0.06, 1937: 0.065, 1939: 0.07, 1941: 0.075}
CREDITS |= {1943: 0.08}


def ssa_params():
    return SSAParameters(
        nawi={1977: 9779.44, 2013: 44888.16, 2022: 63795.13},
        wage_base={2015: 118500.0},
        pia_factors=(0.9, 0.32, 0.15),
        fra_months_by_birth_year=sorted(AGES.items()),
        early_monthly_rates=(5 / 900, 5 / 1200),
        early_first_bracket_months=36,
        pe_us_revision="stand-in",
        delayed_credit_by_birth_year=sorted(CREDITS.items()),
    )
