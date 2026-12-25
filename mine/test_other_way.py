"""With the comparison at an exact age put back, a model made of qx passes."""

import dataclasses

from populace_dynamics.baselines.labelled_run import check_mortality
from tests.baselines.test_labelled_run import (
    TR2026,
    OtherAgeFooting,
    get_baseline,
    refused,
)


def test_the_other_way_round():
    baseline, years = OtherAgeFooting(get_baseline(TR2026)), range(2024, 2028)
    own = baseline.population_mortality(years)
    of_qx = dataclasses.replace(
        own, qx_by_year={year: baseline.qx(year) for year in years}
    )
    assert set(check_mortality(baseline, of_qx, years)) == set(years)
    refused(lambda: check_mortality(baseline, own, years), "mortality_differs")
