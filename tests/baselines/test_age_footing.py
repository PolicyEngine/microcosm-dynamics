"""Death chances have to be on the footing of the people's ages.

The Trustees and the CBO publish the chance that somebody *exactly* x
years old dies within a year.  The projection's people are x at their
last birthday, so on 31 December they are between x and x + 1.  These
tests fix the conversion, what refuses, and the base for disabled workers
that has to be on the same footing.

Hand cases use INVENTED chances.  The independent checks read the
committed TR2026 period life tables, whose L(x) column the model never
uses, and the committed 2000 life table.
"""

from __future__ import annotations

import csv
import gzip
import io
import json
from functools import cache
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from populace_dynamics.baselines import (
    BaselineYearAwareMortality,
    CBO2026LongTerm,
    TR2026Intermediate,
)
from populace_dynamics.baselines import common2026
from populace_dynamics.baselines.base import SEXES, last_birthday_chance
from populace_dynamics.engine.di_entitlement_rates import (
    MAX_AGE,
    NCHS_2000_PATH,
    DIEntitlementRates,
    DIEntitlementSpec,
    load_di_entitlement_rates,
)

ROOT = Path(__file__).resolve().parents[2]
LIFE_TABLES = ROOT / "data" / "external" / "tr2026" / "sources"
SEX_INDEX = {sex: index for index, sex in enumerate(SEXES)}
BASELINES = (TR2026Intermediate, CBO2026LongTerm)


def _vector(values: dict[int, float], rest: float = 0.01) -> np.ndarray:
    """INVENTED chances: ``rest`` everywhere but at the ages named."""
    q = np.full(MAX_AGE + 1, rest)
    for age, value in values.items():
        q[age] = value
    return q


def _chance(baseline, year: int, sex: str, age: int) -> float:
    model = baseline.population_mortality(range(year, year + 1))
    frame = pd.DataFrame({"age": [age], "sex": [sex]})
    return float(model.probabilities_for_year(frame, year)[0])


# ---------------------------------------------------------------------------
# The conversion, by hand
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("first", "second", "right"),
    [
        (0.10, 0.12, 52 / 475),
        (0.051842, 0.057335, 0.054515),
        (0.5, 1.0, 2 / 3),
    ],
)
def test_the_chance_at_the_last_birthday_by_hand(first, second, right):
    converted = last_birthday_chance(_vector({80: first, 81: second}))
    assert converted[80] == pytest.approx(right, abs=5e-7)


def test_men_of_80_in_2030_get_the_chance_of_their_age():
    trustees = TR2026Intermediate()
    assert trustees.qx(2030)["male"][80] == pytest.approx(0.051842, abs=1e-9)
    assert _chance(trustees, 2030, "male", 80) == pytest.approx(
        0.054515, abs=5e-7
    )


def test_the_first_and_the_last_age_keep_their_chance():
    q = np.linspace(0.02, 0.9, MAX_AGE + 1)
    converted = last_birthday_chance(q)
    assert converted[0] == q[0]
    assert converted[MAX_AGE] == q[MAX_AGE]
    assert (converted[1:MAX_AGE] > q[1:MAX_AGE]).all()
    assert q[0] == 0.02


@settings(max_examples=60, deadline=None)
@given(
    q=st.lists(st.floats(0.0, 1.0), min_size=MAX_AGE + 1, max_size=MAX_AGE + 1)
)
def test_every_converted_chance_is_a_chance(q):
    converted = last_birthday_chance(np.asarray(q))
    assert ((converted >= 0.0) & (converted <= 1.0)).all()


@pytest.mark.parametrize(
    "bad",
    [
        np.full(MAX_AGE, 0.1),
        np.full(MAX_AGE + 2, 0.1),
        np.full((2, MAX_AGE + 1), 0.1),
        _vector({50: 1.01}),
        _vector({50: -0.01}),
        _vector({50: np.nan}),
    ],
)
def test_the_conversion_refuses_what_is_not_a_life_table(bad):
    with pytest.raises(ValueError):
        last_birthday_chance(bad)


# ---------------------------------------------------------------------------
# The model names its footing
# ---------------------------------------------------------------------------
def test_the_model_needs_a_named_age_footing():
    good = {2030: {sex: np.full(MAX_AGE + 1, 0.01) for sex in SEXES}}
    with pytest.raises(TypeError, match="age_footing"):
        BaselineYearAwareMortality(baseline="INVENTED", qx_by_year=good)
    with pytest.raises(ValueError, match="age_footing"):
        BaselineYearAwareMortality(
            baseline="INVENTED", qx_by_year=good, age_footing="nearest"
        )
    for footing in ("exact", "last_birthday"):
        model = BaselineYearAwareMortality(
            baseline="INVENTED", qx_by_year=good, age_footing=footing
        )
        assert model.age_footing == footing


@pytest.mark.parametrize("factory", BASELINES)
def test_the_2026_models_say_which_footing_they_are_on(factory):
    model = factory().population_mortality(range(2030, 2032))
    assert model.age_footing == "last_birthday"
    assert "last birthday" in model.provenance["age_convention"]


# ---------------------------------------------------------------------------
# Independent: the Trustees' own L(x)
# ---------------------------------------------------------------------------
@cache
def _person_years(sex: str, year: int) -> dict[int, float]:
    """L(x) as the committed period life table prints it."""
    name = f"PerLifeTables_{'F' if sex == 'female' else 'M'}_Alt2_TR2026"
    raw = gzip.decompress((LIFE_TABLES / f"{name}.csv.gz").read_bytes())
    lines = raw.decode("utf-8-sig").splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("Year"))
    out = {}
    for row in csv.reader(io.StringIO("\n".join(lines[start + 1 :]))):
        if row and row[0].strip() == str(year):
            out[int(row[1])] = float(row[LX_COLUMN].replace(",", ""))
    assert len(out) >= 119
    return out


#: Year, x, q(x), l(x), d(x), L(x), T(x), e(x), ...
LX_COLUMN = 5


@pytest.mark.parametrize(
    ("sex", "age", "right"),
    [
        ("male", 65, 0.01612),
        ("male", 75, 0.03297),
        ("male", 85, 0.09211),
        ("female", 75, 0.02332),
        ("female", 85, 0.07237),
    ],
)
def test_the_model_agrees_with_the_trustees_life_tables(sex, age, right):
    lived = _person_years(sex, 2030)
    published = 1.0 - lived[age + 1] / lived[age]
    assert published == pytest.approx(right, abs=1e-5)
    assert _chance(TR2026Intermediate(), 2030, sex, age) == pytest.approx(
        published, abs=5e-5
    )


def test_newborn_boys_are_not_counted_twice():
    """Age 0 stays as published.

    No newborn dies in the birth year here, and today's q(0) in the year
    after makes up for it: 99,451 of 100,000 boys are alive at the second
    New Year after their birth, where the life table has L(1) = 99,431.
    Converted, it would be 99,908.
    """
    q = TR2026Intermediate().qx(2030)["male"]
    chance = _chance(TR2026Intermediate(), 2030, "male", 0)
    assert chance == q[0]
    right = _person_years("male", 2030)[1]
    assert right == pytest.approx(99_431, abs=1.0)
    alive = 100_000 * (1.0 - chance)
    assert alive == pytest.approx(99_451, abs=1.0)
    assert abs(alive - right) < 25


@pytest.mark.parametrize("factory", BASELINES)
def test_boys_of_one_to_eight_keep_a_falling_chance(factory):
    model = factory().population_mortality(range(2030, 2031))
    q = model.qx_by_year[2030]["male"]
    assert q[8] < q[1]


@pytest.mark.parametrize("sex", SEXES)
def test_deaths_from_65_on_equal_the_people_who_turn_65(sex):
    """Equal births every year and one year's table for ever.

    The published L(x) is then the number of people of x, and each year
    L(65) new ones join those of 65 and over, so as many have to die.
    """
    baseline = TR2026Intermediate()
    model = baseline.population_mortality(range(2030, 2031))
    lived = _person_years(sex, 2030)
    ages = [age for age in lived if age >= 65]
    people = np.array([lived[age] for age in ages])
    deaths = float((people * model.qx_by_year[2030][sex][ages]).sum())
    assert deaths == pytest.approx(lived[65], rel=1e-3)
    exact = float((people * baseline.qx(2030)[sex][ages]).sum())
    assert exact < 0.96 * lived[65]


# ---------------------------------------------------------------------------
# Disabled workers: both sides on one footing
# ---------------------------------------------------------------------------
def _invented_rates(base: np.ndarray, study: np.ndarray) -> DIEntitlementRates:
    shape = (len(SEXES), MAX_AGE + 1)
    return DIEntitlementRates(
        spec=DIEntitlementSpec(),
        incidence=np.zeros(shape),
        recovery_attained=np.zeros(shape),
        death_attained=np.tile(study, (len(SEXES), 1)),
        population_reference_death=np.tile(base, (len(SEXES), 1)),
        recovery_select=None,
        death_select=None,
        recovery_level_factor=1.0,
        death_level_factor=1.0,
        provenance={"population_reference": "INVENTED"},
    )


def _rates_from(monkeypatch, base, study) -> DIEntitlementRates:
    monkeypatch.setattr(
        common2026,
        "load_di_entitlement_rates",
        lambda spec: _invented_rates(base, study),
    )
    return TR2026Intermediate().di_rates()


def test_a_disabled_workers_chance_has_both_sides_on_one_footing(monkeypatch):
    base = _vector({60: 0.08, 61: 0.096})
    rates = _rates_from(monkeypatch, base, _vector({}, 0.2))
    chance = last_birthday_chance(_vector({60: 0.10, 61: 0.12}))[60]
    ratio = chance / rates.population_reference_death[1, 60]
    assert ratio == pytest.approx(6240 / 4997, rel=1e-12)


def test_a_former_disabled_worker_of_105_keeps_the_excess_of_98(monkeypatch):
    # Equal chances at 98 and 99 leave 0.25 as it is.
    base = _vector({}, 0.25)
    study = _vector({98: 0.30, 105: 0.45}, 0.30)
    rates = _rates_from(monkeypatch, base, study)
    observed = 0.45 / rates.population_reference_death[1, 105] * 0.50
    assert observed == pytest.approx(0.60, rel=1e-12)


@pytest.mark.parametrize("factory", BASELINES)
def test_the_excess_is_constant_from_98_on(factory):
    rates = factory().di_rates()
    ratio = rates.death_attained / rates.population_reference_death
    for index in range(len(SEXES)):
        assert ratio[index, 98:] == pytest.approx(ratio[index, 98], rel=1e-12)


@pytest.mark.parametrize("factory", BASELINES)
def test_the_base_of_2000_is_converted_to_98_and_says_so(factory):
    rates = factory().di_rates()
    loaded = load_di_entitlement_rates(DIEntitlementSpec())
    for index in range(len(SEXES)):
        expected = last_birthday_chance(
            loaded.population_reference_death[index]
        )
        assert np.array_equal(
            rates.population_reference_death[index, :99], expected[:99]
        )
    assert rates.provenance["population_reference_age"] == "last_birthday"
    assert "population_reference_age" not in loaded.provenance


def test_the_loader_still_gives_the_exact_age_chance_of_2000():
    """Men of 60 from the file of 2000, typed: converting twice shows."""
    document = json.loads(NCHS_2000_PATH.read_bytes())
    (row,) = (
        row for row in document["tables"]["male"] if int(row["age"]) == 60
    )
    loaded = load_di_entitlement_rates(DIEntitlementSpec())
    observed = loaded.population_reference_death[SEX_INDEX["male"], 60]
    assert observed == row["qx"] == 0.013033
