"""INVENTED frames and assumptions shared by the assembly tests."""

import tempfile
from pathlib import Path

from populace_dynamics.frame_start import read_frame
from populace_dynamics.frame_start.invented import write_invented_frame
from populace_dynamics.starting_stock import CLAIM_OUTCOMES, AwardCounts
from populace_dynamics.starting_stock.assembly import assemble_starting_stock

PAYMENT_YEAR = 2024
SEED = 4307
COLA_RATES = {
    year: 0.01 + (year % 5) / 200
    for year in range(PAYMENT_YEAR - 60, PAYMENT_YEAR + 1)
}

COMPONENTS = ("retirement", "disability", "survivors", "dependents")
ANNUAL = [f"social_security_{name}" for name in COMPONENTS]
MONTHLY = [f"monthly_{name}" for name in COMPONENTS]


#: INVENTED lower and higher exempt amounts by source year.
EXEMPT = {
    2022: (20_000, 50_000),
    2023: (21_000, 55_000),
    2024: (22_000, 60_000),
}
PAY = ["employment_income", "self_employment_income"]


def award_row(sex, year):
    """INVENTED counts of awards, varying by sex and year."""
    offset = int(sex == "female")
    return {
        outcome: 1 + (place + year + offset) % 4
        for place, outcome in enumerate(CLAIM_OUTCOMES)
    }


#: The first year is INVENTED too, so that some claims lie before it.
AWARDS = AwardCounts(award_row, first_year=1998)


def age_shares(code, sex):
    """INVENTED age weights in each band, varying by sex."""
    size = 5 if code == 80 else 16
    return {
        code + i: 1 + (i if sex == "male" else size - i) for i in range(size)
    }


def frame(seed=41, n_households=10):
    """INVENTED persons. Remove the file before returning the reader's table."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "invented.h5"
        write_invented_frame(
            path,
            n_households=n_households,
            seed=seed,
            # Half of the frames keep reasons without a meaning.
            benefit_reasons=bool(seed % 2),
        )
        return read_frame(path).persons


def cases(seed, n_households=10):
    """INVENTED mix with every worker type, both bands and both link cases."""
    people = frame(seed, n_households).copy()
    people.loc[:5, ANNUAL] = [
        [15801, 0, 0, 0],
        [0, 0, 0, 5601],
        [0, 17331, 0, 0],
        [8244, 1802, 2345, 4912],
        [3371, 0, 0, 0],
        [0, 0, 2977, 0],
    ]
    people.loc[:5, "age"] = [80, 65, 85, 80, 61, 73]
    people.loc[:5, "age_top_code"] = [
        "80_84",
        "none",
        "85_plus",
        "80_84",
        "none",
        "none",
    ]
    people.loc[:5, ["cps_ss_reason_1", "cps_ss_reason_2"]] = [4, 8]
    people.loc[:5, PAY] = 0.0
    people.loc[:5, "source_year"] = PAYMENT_YEAR - 1

    # Replace just the pairs touching these rows and keep links symmetric.
    spouse = people.spouse_person_id
    people.loc[spouse.isin(people.person_id[:6]), "spouse_person_id"] = None
    people.loc[:5, "spouse_person_id"] = people.person_id.iloc[
        [1, 0, 5, 4, 3, 2]
    ].to_list()
    return people


def assemble(persons, params, **overrides):
    """Supply INVENTED defaults, with explicit overrides for individual tests."""
    options = dict(
        payment_year=PAYMENT_YEAR,
        cola_rates=COLA_RATES,
        params=params,
        award_counts=AWARDS,
        age_shares=age_shares,
        earnings_test_limits=EXEMPT,
        seed=SEED,
    )
    options.update(overrides)
    return assemble_starting_stock(persons, **options)
