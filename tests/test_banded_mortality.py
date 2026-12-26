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


def _forms():
    """[80, 120, 135] in each form that the model reads."""
    ages = [80, 120, 135]
    yield "int32", pd.Series(ages, dtype="int32")
    yield "Int64", pd.Series(ages, dtype="Int64")
    yield "float", pd.Series([80.0, 120.0, 135.0])
    yield "object", pd.Series(ages, dtype=object)
    yield "text", pd.Series([str(age) for age in ages])
    yield "text object", pd.Series(["80", "120", "135"], dtype=object)
    for order in (ages, ages[::-1], [120, 135, 80]):
        for ordered in (True, False):
            made = pd.Categorical(ages, categories=order, ordered=ordered)
            yield f"category {order} {ordered}", pd.Series(made)
    yield "text category", pd.Series(["80", "120", "135"], dtype="category")


@pytest.mark.parametrize(
    "ages", [pytest.param(ages, id=name) for name, ages in _forms()]
)
def test_an_age_is_its_number_in_every_form_that_the_model_reads(ages):
    """A category in descending order gave somebody of 80 the last chance."""
    frame = _frame(ages, "male")
    before = frame.copy()
    assert MODEL.probabilities(frame).tolist() == [0.02, 0.18, 0.0]
    made = TopBandMortality(MODEL).probabilities(frame)
    assert made.tolist() == [0.02, 0.18, 0.18]
    pd.testing.assert_frame_equal(frame, before)


def test_a_part_of_a_year_is_cut_off_as_the_model_does():
    frame = _frame([84.5, 119.5, 120.5, 121.5], "male")
    assert MODEL.probabilities(frame).tolist() == [0.02, 0.18, 0.18, 0.0]
    made = TopBandMortality(MODEL).probabilities(frame)
    assert made.tolist() == [0.02, 0.18, 0.18, 0.18]


@pytest.mark.parametrize(
    "bad", [None, np.nan, pd.NA, pd.NaT], ids=["None", "NaN", "NA", "NaT"]
)
def test_a_missing_age_has_no_chance(bad):
    """A missing number would be read as age 0 or as the last band."""
    for dtype in (object, "category", "Int64", "float64"):
        if bad is pd.NaT and dtype in ("Int64", "float64"):
            continue
        if bad is pd.NA and dtype == "float64":
            continue
        ages = pd.Series([80, bad, 135], dtype=object).astype(dtype)
        with pytest.raises(ValueError, match="an age is missing"):
            TopBandMortality(MODEL).probabilities(_frame(ages))


@pytest.mark.parametrize(
    "bad",
    ["old", "80.5", np.inf, -np.inf, pd.Timestamp("2007-07-01"), 1j]
    + [np.datetime64("2007-07-01", "ns"), np.timedelta64(80, "ns")]
    + [np.complex128(80 + 1j)],
)
def test_what_is_not_an_age_is_refused(bad):
    for ages in (
        pd.Series([80, bad], dtype=object),
        pd.Series([bad, bad]),
        pd.Series([bad, bad], dtype="category"),
    ):
        with pytest.raises(ValueError, match="an age isn't a whole number"):
            TopBandMortality(MODEL).probabilities(_frame(ages))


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
