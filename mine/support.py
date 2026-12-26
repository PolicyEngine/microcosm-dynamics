"""Public figures of the law, standing in for the support file of the tests."""

from populace_dynamics.ss.params import SSAParameters


def ssa_params():
    ages = [(1900, 780)]
    ages += [(1938 + i, 782 + 2 * i) for i in range(5)] + [(1943, 792)]
    ages += [(1955 + i, 794 + 2 * i) for i in range(6)]
    credits = [(1917, 0.03)]
    credits += [(1925 + 2 * i, (35 + 5 * i) / 1000) for i in range(10)]
    return SSAParameters(
        nawi={1977: 9779.44, 2013: 44888.16, 2022: 63795.13},
        wage_base={2015: 118500.0},
        pia_factors=(0.9, 0.32, 0.15),
        fra_months_by_birth_year=ages,
        early_monthly_rates=(5 / 900, 5 / 1200),
        early_first_bracket_months=36,
        pe_us_revision="stand-in",
        delayed_credit_by_birth_year=credits,
    )
