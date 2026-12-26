"""A group's risk says whom it describes. Everything here is INVENTED."""

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.engine.di_entitlement import apply_di_aware_mortality
from populace_dynamics.mortality_ses import RiskPopulationError
from populace_dynamics.mortality_ses.model import DifferentialMortality
from populace_dynamics.mortality_ses.specification import (
    DIMENSIONS,
    RelativeRiskSpec,
)
from tests.mortality_ses.test_model_step import (
    invented_baseline,
    invented_context,
    invented_frame,
    invented_rates,
    invented_specification,
)


def men_of_58():
    """1,000 men in two groups; 20 and 5 percent are disabled workers."""
    high = np.arange(1000) < 500
    disabled = np.where(high, np.arange(1000) < 100, np.arange(1000) < 525)
    frame = pd.DataFrame(
        {
            "person_id": range(1000),
            "age": 58,
            "sex": "male",
            "birth_year": 1961,
            "year": 2019,
            "weight": 1.0,
            **dict.fromkeys(DIMENSIONS, "invented_reference"),
            "di_entitled": disabled,
        }
    )
    frame.loc[high, "lifetime_earnings"] = "invented_higher_risk"
    for column in (
        "di_conversion_year",
        "di_award_year",
        "di_award_age",
        "di_recovery_year",
    ):
        frame[column] = pd.array([None] * len(frame), dtype="Int64")
    return frame.assign(di_converted=False, di_event="none"), high


def test_case_7_risks_for_everybody_are_refused_beside_disability():
    everybody = replace(invented_specification(2.0), describes="everybody")
    rates = invented_rates()
    for configuration in (rates, rates.spec):
        with pytest.raises(RiskPopulationError) as error:
            DifferentialMortality(
                invented_baseline(0.01),
                everybody,
                weight_column="weight",
                di_configuration=configuration,
            )
        assert error.value.code == "RISKS_FOR_EVERYBODY"
        assert "share of disabled workers in each group" in str(error.value)


def test_case_7_a_risk_of_two_stays_two_between_people_not_disabled():
    frame, high = men_of_58()
    model = DifferentialMortality(
        invented_baseline(0.01),
        invented_specification(2.0),
        weight_column="weight",
        di_configuration=invented_rates(),
    )
    seen = {}

    class Watch:
        bands = model.bands
        weight_column = "weight"

        def __call__(self, frame, context):
            seen["chances"] = model(frame, context)
            return seen["chances"]

    apply_di_aware_mortality(
        frame,
        invented_context(frame),
        np.random.default_rng(0),
        population_model=Watch(),
        rates=invented_rates(death=0.03, q=0.01),
        weight_column="weight",
    )
    able = ~frame["di_entitled"].to_numpy()
    chances = seen["chances"]
    ratio = chances[high & able].mean() / chances[~high & able].mean()
    assert ratio == pytest.approx(2.0)


def test_with_nobody_disabled_both_words_give_the_same_chances():
    frame = invented_frame(di=True).assign(
        di_entitled=False,
        di_conversion_year=pd.array([None] * 6, dtype="Int64"),
    )
    context = invented_context(frame)
    not_disabled = DifferentialMortality(
        invented_baseline(),
        invented_specification(2.0),
        weight_column="weight",
        di_configuration=invented_rates(),
    )
    plain = frame[[c for c in frame if not c.startswith("di_")]]
    everybody = DifferentialMortality(
        invented_baseline(),
        replace(invented_specification(2.0), describes="everybody"),
        weight_column="weight",
    )
    np.testing.assert_array_equal(
        not_disabled(frame, context), everybody(plain, context)
    )


def test_a_specification_says_whom_it_describes():
    spec = invented_specification()
    with pytest.raises(TypeError, match="describes"):
        RelativeRiskSpec(spec.dimensions, spec.path)
    for word in ("disabled", "Everybody", "", None, True):
        with pytest.raises(ValueError, match="describes"):
            replace(spec, describes=word)
