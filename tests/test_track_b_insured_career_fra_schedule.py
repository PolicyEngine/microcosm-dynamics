"""A career keeps the retirement ages that its person carries."""

from datetime import date

from populace_dynamics.track_b import insured_status as i
from populace_dynamics.track_b.insured_career import (
    CareerYear,
    YearOrigin,
    career_insured_status,
)
from tests.test_track_b_insured_status_fra_schedule import _person

Kind = i.InsuredTest


def test_career_keeps_schedule():
    # A prior removes ten years. The June 2038 DIB event is lawful at
    # 69 and retains 11 QCs despite the January 2041 query.
    person = _person(
        69,
        prior_disability_periods=(
            i.DisabilityPeriod(date(2000, 3, 10), date(2009, 8, 31)),
        ),
        dib_entitlement_month=date(2038, 6, 1),
    )
    rows = [
        CareerYear(
            y,
            YearOrigin.REPORTED,
            10000 if 1992 <= y <= 1999 or 2010 <= y <= 2037 else 0,
            0,
        )
        for y in range(1970, 2042)
    ]
    month = date(2041, 1, 1)
    career = career_insured_status(
        "case",
        1,
        person,
        rows,
        month,
        quarter_amounts=dict.fromkeys(range(2028, 2042), 2500),
    )
    for kind, outcome in career.outcomes.items():
        assert outcome.result == i.insured_status(
            person, dict(career.coverage.years), month, test=kind
        )
    assert career.outcomes[Kind.CURRENTLY].result.currently.insured
