"""Stand-ins for two files that this copy leaves out.

The amounts are SSA's published yearly exempt amounts and the schedule of
full retirement ages, typed in here. The source pins are invented.
"""

import pathlib

import yaml

EXEMPT = {
    2000: (10080, 17000), 2001: (10680, 25000), 2002: (11280, 30000),
    2003: (11520, 30720), 2004: (11640, 31080), 2005: (12000, 31800),
    2006: (12480, 33240), 2007: (12960, 34440), 2008: (13560, 36120),
    2009: (14160, 37680), 2010: (14160, 37680), 2011: (14160, 37680),
    2012: (14640, 38880), 2013: (15120, 40080), 2014: (15480, 41400),
    2015: (15720, 41880), 2016: (15720, 41880), 2017: (16920, 44880),
    2018: (17040, 45360), 2019: (17640, 46920), 2020: (18240, 48600),
    2021: (18960, 50520), 2022: (19560, 51960), 2023: (21240, 56520),
    2024: (22320, 59520), 2025: (23400, 62160), 2026: (24480, 65160),
}


def value(number):
    return {"value": number, "status": "realized", "sources": ["typed"]}


document = {
    "schema_version": 1,
    "sources": {
        "typed": {
            "url": "https://example.org/typed-in",
            "retrieved_at": "2026-01-01T00:00:00Z",
            "sha256": "0" * 64,
        }
    },
    "rates": {
        "lower_withholding_rate": value("1/2"),
        "higher_withholding_rate": value("1/3"),
    },
    "years": {
        year: {
            "lower_exempt_amount": value(low),
            "higher_exempt_amount": value(high),
        }
        for year, (low, high) in EXEMPT.items()
    },
}
folder = pathlib.Path("src/populace_dynamics/track_b/parameters")
folder.mkdir(exist_ok=True)
(folder / "ret_v1.yaml").write_text(yaml.safe_dump(document))
pathlib.Path("tests/track_b_gross_benefit_support.py").write_text(
    '''from populace_dynamics.ss.params import SSAParameters
from populace_dynamics.track_b import gross_benefits as g


def ssa_params():
    return SSAParameters(
        nawi={1977: 9779.44, 2018: 52145.8, 2019: 54099.99, 2020: 55628.6},
        wage_base={2020: 137700.0},
        pia_factors=(0.9, 0.32, 0.15),
        fra_months_by_birth_year=[
            (1900, 780), (1938, 782), (1939, 784), (1940, 786), (1941, 788),
            (1942, 790), (1943, 792), (1955, 794), (1956, 796), (1957, 798),
            (1958, 800), (1959, 802), (1960, 804),
        ],
        early_monthly_rates=(5 / 900, 5 / 1200),
        early_first_bracket_months=36,
        pe_us_revision="stand-in",
        delayed_credit_by_birth_year=[(1917, 0.03), (1943, 0.08)],
    )


def computed_refusal(reason):
    return g._computed(g.FamilyConfigurationUnsupported, reason, "invented")
'''
)
