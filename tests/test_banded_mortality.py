"""Nobody outlives the last age band. Invented chances."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.banded_mortality import TopBandMortality
from populace_dynamics.engine.steps import AgeSexMortalityModel

MODEL = AgeSexMortalityModel(
    bands=((0, 84), (85, 120)),
    probability={
        ("0-84", "female"): 0.01,
        ("0-84", "male"): 0.02,
        ("85+", "female"): 0.18,
        ("85+", "male"): 0.18,
    },
)


def _frame(ages, sex="female"):
    return pd.DataFrame({"age": ages, "sex": sex})


def test_everybody_above_the_last_band_gets_its_chance():
    frame = _frame([120, 121, 135])
    assert MODEL.probabilities(frame).tolist() == [0.18, 0.0, 0.0]
    assert TopBandMortality(MODEL).probabilities(frame).tolist() == [0.18] * 3
    assert frame["age"].tolist() == [120, 121, 135]


def test_the_last_band_is_the_one_that_the_model_has():
    """Bands that end at 120 and at 130: 135 belongs to the second one."""
    model = AgeSexMortalityModel(
        bands=((0, 120), (121, 130)),
        probability={
            ("0+", "female"): 0.04,
            ("0+", "male"): 0.04,
            ("121+", "female"): 0.21,
            ("121+", "male"): 0.21,
        },
    )
    frame = _frame([120, 121, 130, 135])
    assert model.probabilities(frame).tolist() == [0.04, 0.21, 0.21, 0.0]
    assert TopBandMortality(model).probabilities(frame).tolist() == [
        0.04,
        0.21,
        0.21,
        0.21,
    ]


@pytest.mark.parametrize("sex", ["female", "male"])
def test_nothing_changes_up_to_the_last_age(sex):
    frame = _frame(range(121), sex)
    np.testing.assert_array_equal(
        TopBandMortality(MODEL).probabilities(frame),
        MODEL.probabilities(frame),
    )


def test_it_passes_the_bands_and_the_refusals_on():
    wrapped = TopBandMortality(MODEL)
    assert wrapped.bands == MODEL.bands
    assert not hasattr(wrapped, "age_footing")
    with pytest.raises(ValueError, match="unknown mortality sex"):
        wrapped.probabilities(_frame([130], "unknown"))
    with pytest.raises(ValueError, match="missing columns"):
        wrapped.probabilities(pd.DataFrame({"sex": ["male"]}))
    with pytest.raises(ValueError, match="wraps an"):
        TopBandMortality(None)
