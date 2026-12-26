"""Death chances have to be on the footing of the people's ages.

The Trustees publish the chance that somebody *exactly* x years old dies
within a year, and the CBO's rates are read the same way.  The
projection's people are x at their last birthday, so on 31 December they
are between x and x + 1.  These tests fix the conversion, what refuses,
and the base for disabled workers that has to be on the same footing.

Hand cases use INVENTED chances.  The independent checks read the
committed TR2026 period life tables, whose L(x) column the model never
uses, and the committed 2000 life table.
"""

from __future__ import annotations

import csv
import gzip
import io
import json
from collections import UserList, deque
from decimal import Decimal
from functools import cache
from pathlib import Path
from types import MappingProxyType

import numpy as np
import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from populace_dynamics.baselines import (
    BaselineYearAwareMortality,
    CBO2026LongTerm,
    TR2026Intermediate,
    common2026,
)
from populace_dynamics.baselines.base import (
    SEXES,
    last_birthday_chance,
    pad_to_max_age,
)
from populace_dynamics.baselines.common2026 import last_birthday_base_of_2000
from populace_dynamics.engine.di_entitlement_rates import (
    MAX_AGE,
    NCHS_2000_PATH,
    SINGLE_YEAR_AGE_BANDS,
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


def _objects(values) -> np.ndarray:
    return np.array(values, dtype=object)


def _object_series(values) -> pd.Series:
    return pd.Series(values, dtype=object)


def _model(**changes) -> BaselineYearAwareMortality:
    """An INVENTED model with 0.01 at every age but for ``changes``."""
    chances = np.full(MAX_AGE + 1, 0.01)
    fields = {
        "baseline": "INVENTED",
        "qx_by_year": {2030: {sex: chances for sex in SEXES}},
        "age_footing": "exact",
    }
    return BaselineYearAwareMortality(**{**fields, **changes})


def _model_chances(q) -> np.ndarray:
    model = _model(qx_by_year={2030: {sex: q for sex in SEXES}})
    return model.qx_by_year[2030]["male"]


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
        (0.40, 0.20, 0.325),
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


def test_a_constant_chance_stays_even_if_it_is_tiny():
    for chance in (1e-17, 1e-9, 0.3, 1.0):
        converted = last_birthday_chance(np.full(MAX_AGE + 1, chance))
        assert converted == pytest.approx(chance, rel=1e-15, abs=0.0)


def test_the_form_in_use_equals_the_quotient_of_person_years():
    """2,000 INVENTED tables, by L(x) = l(x) - d(x) / 2 with l(x) = 1."""
    drawn = np.random.default_rng(20261225).random((2_000, MAX_AGE + 1))
    drawn[::2] **= 6  # half of them mostly small, as real chances are
    for q in drawn:
        here, following = q[1:-1], q[2:]
        lived = 1.0 - here / 2.0
        next_lived = (1.0 - here) * (1.0 - following / 2.0)
        assert last_birthday_chance(q)[1:-1] == pytest.approx(
            1.0 - next_lived / lived, rel=0.0, abs=1e-15
        )


@pytest.mark.parametrize("hidden", [0.0, 0.7])
def test_a_masked_chance_is_refused_whatever_stands_behind_it(hidden):
    q = np.ma.array(_vector({40: 0.20, 41: hidden}))
    q[41] = np.ma.masked
    assert q.data[41] == hidden
    with pytest.raises(ValueError, match="masked"):
        last_birthday_chance(q)
    with pytest.raises(ValueError, match="masked"):
        pad_to_max_age(q)
    with pytest.raises(ValueError, match="masked"):
        BaselineYearAwareMortality(
            baseline="INVENTED",
            qx_by_year={2030: {"female": q.data, "male": q}},
            age_footing="last_birthday",
        )


@pytest.mark.parametrize(
    "bad",
    [
        Decimal("1.0000000000000001"),
        Decimal("0.2"),
        "0.2",
        True,
        pd.Timedelta(1),
    ],
)
def test_a_chance_of_another_kind_refuses(bad):
    """As a float, 1.0000000000000001 would pass as 1."""
    q = np.full(MAX_AGE + 1, 0.2, dtype=object)
    q[41] = bad
    for take in (last_birthday_chance, pad_to_max_age):
        with pytest.raises(ValueError, match="integers or floats"):
            take(q)


@pytest.mark.parametrize(
    "bad", [True, np.True_, "0.2", Decimal("0.2"), np.timedelta64(0, "ns")]
)
@pytest.mark.parametrize(
    "kind",
    [
        list,
        tuple,
        deque,
        UserList,
        _object_series,
        _objects,
        lambda q: [q],
        lambda q: [q, q[:-1]],
    ],
)
def test_a_chance_of_another_kind_refuses_whatever_holds_it(kind, bad):
    """NumPy would make 1.0 of the yes, because the rest are floats."""
    q = [0.2] * (MAX_AGE + 1)
    q[41] = bad
    for take in (last_birthday_chance, pad_to_max_age, _model_chances):
        with pytest.raises(ValueError, match="integers or floats"):
            take(kind(q))


@pytest.mark.parametrize(
    "kind", [deque, UserList, lambda q: dict(enumerate(q)), iter]
)
def test_only_arrays_series_lists_and_tuples_hold_chances(kind):
    """Refused even if every chance in them is a plain number."""
    for take in (last_birthday_chance, pad_to_max_age, _model_chances):
        with pytest.raises(ValueError, match="integers or floats"):
            take(kind([0.2] * (MAX_AGE + 1)))


@pytest.mark.parametrize(
    "kind",
    [
        list,
        tuple,
        pd.Series,
        _object_series,
        _objects,
        lambda q: pd.Series(q, dtype="Float64"),
    ],
)
def test_plain_chances_count_the_same_whatever_holds_them(kind):
    q = [0, *[0.2, 0.3] * (MAX_AGE // 2 - 1), 0.4, np.float64(1)]
    held, array = kind(q), np.array(q, dtype=np.float64)
    for take in (last_birthday_chance, pad_to_max_age, _model_chances):
        assert np.array_equal(take(held), take(array))


def test_a_missing_chance_refuses_whatever_holds_it():
    q = [0.2] * (MAX_AGE + 1)
    q[41] = None
    for held in (
        q,
        pd.Series(q, dtype="Float64"),
        pd.Series(q, dtype="float64"),
        [*q[:41], np.nan, *q[42:]],
        [*q[:41], np.ma.masked, *q[42:]],
    ):
        for take in (last_birthday_chance, _model_chances):
            with pytest.raises(ValueError, match="chance|missing"):
                take(held)


def test_a_study_rate_behind_a_mask_refuses():
    exact, study = np.full(MAX_AGE + 1, 0.25), np.full(MAX_AGE + 1, 0.3)
    masked = np.ma.array(study, mask=np.arange(MAX_AGE + 1) == 105)
    with pytest.raises(ValueError, match="masked"):
        last_birthday_base_of_2000(exact, masked)


@pytest.mark.parametrize(
    ("changes", "last", "wrong"),
    [
        ({99: 0.6}, 99, "ages 0-120"),
        ({}, 98, "ages 0-120"),
        ({}, 121, "ages 0-120"),
        ({98: 0.0}, 120, "age 98 must be above 0"),
        ({98: np.nan}, 120, "none missing"),
        ({105: np.nan}, 120, "none missing"),
        ({50: np.nan}, 120, "none missing"),
        ({105: np.inf}, 120, r"\[0, 1\]"),
        ({105: 1.01}, 120, r"\[0, 1\]"),
        ({105: -0.01}, 120, r"\[0, 1\]"),
    ],
)
def test_a_study_that_is_not_whole_gives_no_base(changes, last, wrong):
    """INVENTED study rates; one that ends at 99 once filled 100 to 120."""
    study = np.full(last + 1, 0.3)
    for age, rate in changes.items():
        study[age] = rate
    with pytest.raises(ValueError, match=f"study.*{wrong}"):
        last_birthday_base_of_2000(np.full(MAX_AGE + 1, 0.2), study)


def test_a_study_may_hold_every_chance_from_0_to_1():
    """0.2 for the population, and 1 / 4 of the study's rate from 98 on."""
    study = _vector({0: 0.0, 98: 0.8, 99: 0.0, 105: 1.0}, 0.4)
    base = last_birthday_base_of_2000(np.full(MAX_AGE + 1, 0.2), study)
    assert base[[0, 97, 98]] == pytest.approx(0.2, rel=1e-12)
    assert base[[99, 100, 105, 120]] == pytest.approx([0.0, 0.1, 0.25, 0.1])


@pytest.mark.parametrize(
    "age",
    [
        "64",
        "64.999999999999999",
        "-1e-400",
        Decimal("64.999999999999999"),
        False,
        pd.Timedelta(64),
        np.timedelta64(64, "ns"),
        np.datetime64("2030"),
        64.0001,
        120.5,
        np.float64(120.5),
        np.inf,
        True,
        np.True_,
        64 + 0j,
    ],
)
def test_an_age_of_another_kind_gets_no_chance(age):
    """As a float, 64.999999999999999 would count as 65."""
    model = TR2026Intermediate().population_mortality(range(2030, 2031))
    for ages in ([age], [64, age]):
        for kind in (None, object):
            frame = pd.DataFrame({"age": pd.Series(ages, dtype=kind)})
            frame["sex"] = "male"
            with pytest.raises(ValueError, match="whole numbers"):
                model.probabilities_for_year(frame, 2030)


@pytest.mark.parametrize("age", [np.nan, None, pd.NA, 64.5, np.inf])
@pytest.mark.parametrize("factory", BASELINES)
def test_a_missing_or_broken_age_gets_no_chance(factory, age):
    model = factory().population_mortality(range(2030, 2031))
    frame = pd.DataFrame({"age": [64, age], "sex": ["male", "male"]})
    with pytest.raises(ValueError, match="whole numbers, and none missing"):
        model.probabilities_for_year(frame, 2030)


def test_whole_ages_count_the_same_in_every_type():
    model = TR2026Intermediate().population_mortality(range(2030, 2031))
    right = model.qx_by_year[2030]["male"][[64, 120]]
    for kind in ("int64", "int8", "Int64", "float64", "object"):
        ages = pd.Series([64, 121], dtype=kind)
        frame = pd.DataFrame({"age": ages, "sex": ["male", "male"]})
        assert np.array_equal(model.probabilities_for_year(frame, 2030), right)


@pytest.mark.parametrize(
    "bad",
    [
        np.full(MAX_AGE, 0.1),
        np.full(MAX_AGE + 2, 0.1),
        np.full((2, MAX_AGE + 1), 0.1),
        np.full((1, MAX_AGE + 1), 0.1),
        np.full((MAX_AGE + 1, 1), 0.1),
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


@pytest.mark.parametrize("name", ["baseline", "age_footing"])
def test_a_name_is_a_plain_string(name):
    """An array of one word equals the word and can change afterwards."""
    for held in (np.array(["exact"]), ["exact"], np.str_("exact"), None):
        with pytest.raises(ValueError, match=name):
            _model(**{name: held})
    assert getattr(_model(**{name: "exact"}), name) == "exact"


@pytest.mark.parametrize("kind", [list, iter, tuple])
def test_a_model_keeps_its_own_bands(kind):
    held = kind(SINGLE_YEAR_AGE_BANDS)
    model = _model(bands=held)
    if kind is list:
        held.append((MAX_AGE + 1, MAX_AGE + 2))
    assert model.bands == SINGLE_YEAR_AGE_BANDS


def test_a_model_keeps_its_own_provenance():
    """Lists, mappings and arrays inside it are copies too."""
    years, files = [2030, 2031], {"INVENTED.csv": "abc"}
    checked = np.array([1.0, 2.0])
    held = {
        "years": years,
        "sources": MappingProxyType({"files": files}),
        "checks": ([years, MappingProxyType(files)], checked),
    }
    kept = _model(provenance=held).provenance
    years.append(2032)
    files["INVENTED.csv"] = "changed"
    checked[:] = 0.0
    assert kept["years"] == [2030, 2031]
    assert kept["sources"] == {"files": {"INVENTED.csv": "abc"}}
    assert kept["checks"][0] == [[2030, 2031], {"INVENTED.csv": "abc"}]
    assert kept["checks"][1].tolist() == [1.0, 2.0]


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
def test_deaths_of_the_old_equal_the_people_of_65_at_the_years_end(sex):
    """Equal births every year and one year's table for ever.

    The published L(x) is then the number of people of x at the end of
    each year.  So as many of those who start a year at 65 or older have
    to die in it as there are people of 65 at its end.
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


@pytest.mark.parametrize("factory", BASELINES)
def test_a_baseline_hands_on_the_choices_for_disabled_workers(factory):
    spec = DIEntitlementSpec(death_mode="explicit")
    ours = factory().di_rates(spec)
    theirs = load_di_entitlement_rates(spec)
    assert ours.spec == theirs.spec == spec != DIEntitlementSpec()
    assert factory().di_rates().spec == DIEntitlementSpec()
    assert np.array_equal(ours.death_attained, theirs.death_attained)


def test_the_loader_still_gives_the_exact_age_chance_of_2000():
    """Men of 60 from the file of 2000, typed: converting twice shows."""
    document = json.loads(NCHS_2000_PATH.read_bytes())
    (row,) = (
        row for row in document["tables"]["male"] if int(row["age"]) == 60
    )
    loaded = load_di_entitlement_rates(DIEntitlementSpec())
    observed = loaded.population_reference_death[SEX_INDEX["male"], 60]
    assert observed == row["qx"] == 0.013033
