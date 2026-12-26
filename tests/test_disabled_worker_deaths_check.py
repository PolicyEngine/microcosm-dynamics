"""The model's death rates for disabled workers beside Table 50's deaths.

The rolls of 2006 to 2008, the actuarial study's rates and the Trustees'
chances are the committed, published ones.  Everything else is invented,
and no test compares the rates with the deaths of 2023.
"""

from __future__ import annotations

import dataclasses
import hashlib
import importlib.util
import json
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from populace_dynamics import disabled_worker_deaths_check as check
from populace_dynamics.data.tr2026 import death_probability
from populace_dynamics.engine.di_entitlement import (
    apply_di_aware_mortality,
    prepare_opening_di_state,
)
from populace_dynamics.engine.di_entitlement_rates import (
    SINGLE_YEAR_AGE_BANDS,
    DIEntitlementSpec,
    load_di_entitlement_rates,
)
from populace_dynamics.engine.loop import PeriodContext
from populace_dynamics.projected_deaths_check import from_cell_log

ROOT = Path(__file__).resolve().parents[1]
EXTERNAL = ROOT / "data" / "external"
SEXES = ("female", "male")
RATES = load_di_entitlement_rates()
ROLLS = check.read_rolls()
POPULATION = {
    (year, sex): death_probability(year, sex)
    for year in (2007, 2008)
    for sex in SEXES
}
VALUES = ["expected", "lowest", "highest"]
EXACT = {"population_footing": "exact_age", "footing_2000": "exact_age"}
AT_LAST_BIRTHDAY = {
    "population_footing": "last_birthday",
    "footing_2000": "last_birthday",
}
#: The table of 2000 that the rates hold, by sex and exact age from 0.
TABLE_2000 = {
    sex: RATES.population_reference_death[number]
    for number, sex in enumerate(SEXES)
}


def script(name: str):
    path = ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def compare(rolls=ROLLS, rates=RATES, **changes):
    options = {
        "population": POPULATION,
        "population_name": "trustees_2026",
        "years": (2007, 2008),
        **EXACT,
    }
    return check.compare_disabled_worker_deaths(
        rolls, rates, **(options | changes)
    )


def refusal(call, *args, **kwargs) -> check.DeathCheckRefused:
    with pytest.raises(check.DeathCheckRefused) as caught:
        call(*args, **kwargs)
    return caught.value


def invented_rolls(**changes) -> check.Rolls:
    """2023 invented: a million of each sex in December 2022, then two."""
    half = np.array([0.0, 0, 0, 0, 0, 0, 0.5, 0.5])
    people = {
        (december, sex): millions * 1_000_000 * half
        for december, millions in ((2022, 1), (2023, 2))
        for sex in SEXES
    }
    parts = {"people": people, "deaths": {2023: 120_000.0}, "sources": {}}
    return check.Rolls(**(parts | changes))


def invented_rates(death_attained=None):
    if death_attained is None:
        death_attained = np.full((2, 121), 0.04)
        death_attained[:, 60:] = 0.05
    return dataclasses.replace(RATES, death_attained=death_attained)


FLAT = {(2023, sex): np.full(120, 0.01) for sex in SEXES}


# --- by hand ------------------------------------------------------------


def test_the_rolls_of_the_2008_report():
    """Men, December 2007: 3,774,000 * 28.6 / 99.9 are 60 or older."""
    assert ROLLS.people[2007, "male"][7] == pytest.approx(
        3_774_000 * 28.6 / 99.9
    )
    assert ROLLS.people[2007, "male"][7] == pytest.approx(1_080_444.4, abs=0.1)
    assert ROLLS.people[2008, "male"][7] == pytest.approx(1_168_481.5, abs=0.1)
    thousands = {(2006, "male"): 3643, (2007, "male"): 3774}
    thousands |= {(2008, "male"): 3925, (2006, "female"): 3164}
    thousands |= {(2007, "female"): 3325, (2008, "female"): 3502}
    for key, number in thousands.items():
        assert ROLLS.people[key].shape == (8,)
        assert ROLLS.people[key].sum() == pytest.approx(1000 * number)
    assert (ROLLS.deaths[2007], ROLLS.deaths[2008]) == (206_032, 215_445)
    decembers = {december for december, _ in ROLLS.people}
    assert decembers == {2006, 2007, 2008, 2022, 2023}
    assert set(ROLLS.deaths) == {2007, 2008, 2023}


@pytest.mark.parametrize(
    ("rate", "count", "expected", "lowest", "highest"),
    [
        ("study", "december_before", 57_844.1, 53_584.6, 60_947.9),
        ("study", "year_average", 60_200.7, 55_767.7, 63_431.0),
        ("moved", "december_before", 48_637.1, 45_916.8, 51_180.3),
    ],
)
def test_men_of_60_and_over_in_2008(rate, count, expected, lowest, highest):
    """The mean and the extremes of the study's rates at 60 to 65.

    The numbers for ``moved`` belong to exact ages: the Trustees' chances of
    2008 and the table of 2000 are both for people exactly x years old.
    """
    cells = compare(years=(2008,)).cells.set_index(
        ["year", "rate", "count", "sex", "first_age"]
    )
    cell = cells.loc[(2008, rate, count, "male", 60)]
    assert (cell["group"], cell["last_age"]) == ("60–FRA", 65)
    assert cell[VALUES].tolist() == pytest.approx(
        [expected, lowest, highest], abs=0.05
    )
    before, after = 1_080_444.4, 1_168_481.5
    people = before if count == "december_before" else (before + after) / 2
    assert cell["people"] == pytest.approx(people, abs=0.1)


def test_an_invented_2023():
    """Each sex: 500,000 at 0.04 and 500,000 at 0.05, or 45,000 deaths.

    Both sexes together 90,000, and one and a half times that at the average
    of the two Decembers, beside 120,000 published deaths.
    """
    result = compare(
        invented_rolls(), invented_rates(), population=FLAT, years=(2023,)
    )
    totals = result.totals.set_index(["year", "rate", "count"])
    before = totals.loc[(2023, "study", "december_before")]
    average = totals.loc[(2023, "study", "year_average")]
    for total, people, deaths, percent in (
        (before, 2_000_000, 90_000, -25.0),
        (average, 3_000_000, 135_000, 12.5),
    ):
        assert total["people"] == pytest.approx(people)
        assert total["published"] == 120_000
        assert total[VALUES].tolist() == pytest.approx([deaths] * 3)
        for name in ("percent", "percent_lowest", "percent_highest"):
            assert total[name] == pytest.approx(percent)
    ages = result.cells.groupby("group")["last_age"].unique()
    assert ages["60–FRA"].tolist() == [66]
    assert ages["Under 30"].tolist() == [29]


@pytest.mark.parametrize(
    ("december", "year", "last"),
    [
        (2006, 2007, 65),
        (2007, 2007, 65),
        (2008, 2008, 65),
        (2022, 2023, 66),
        (2023, 2023, 66),
    ],
)
def test_each_december_takes_the_rates_of_its_own_ages(december, year, last):
    """A rate of a thousandth of the age shows a group's first and last age.

    2,000 people are in each group in that December and nobody in the other
    one, so the average of the two has 1,000.
    """
    people = {
        (either, sex): np.full(8, 2000.0 * (either == december))
        for either in (year - 1, year)
        for sex in SEXES
    }
    cells = compare(
        invented_rolls(people=people, deaths={year: 1.0}),
        invented_rates(np.tile(np.arange(121) / 1000, (2, 1))),
        population={(year, sex): np.full(120, 0.01) for sex in SEXES},
        years=(year,),
    ).cells
    cells = cells[(cells["rate"] == "study") & (cells["sex"] == "male")]
    cells = cells[cells["count"] == "year_average"]
    first_ages = [18, 30, 35, 40, 45, 50, 55, 60]
    last_ages = [29, 34, 39, 44, 49, 54, 59, last]
    assert cells["lowest"].tolist() == pytest.approx(first_ages)
    assert cells["highest"].tolist() == pytest.approx(last_ages)


def test_each_year_and_sex_takes_its_own_chances():
    """Moved deaths are in proportion to the chances of their own cell."""
    times = {(2007, "female"): 1, (2007, "male"): 2}
    times |= {(2008, "female"): 3, (2008, "male"): 4}

    def moved(population):
        cells = compare(population=population).cells
        cells = cells[cells["rate"] == "moved"]
        return cells.groupby(["year", "sex"])["expected"].sum()

    one = moved({cell: np.full(120, 1e-4) for cell in times})
    many = moved({cell: np.full(120, n * 1e-4) for cell, n in times.items()})
    for cell, n in times.items():
        assert many[cell] == pytest.approx(n * one[cell])


def test_totals_add_up_the_sexes_and_groups():
    result = compare()
    assert len(result.cells) == 2 * 2 * 2 * 2 * 8
    assert len(result.totals) == 2 * 2 * 2
    key = ["year", "rate", "count"]
    sums = result.cells.groupby(key)[["people", *VALUES]].sum()
    totals = result.totals.set_index(key)
    for name in sums:
        assert totals[name].sort_index().tolist() == pytest.approx(
            sums[name].sort_index().tolist()
        )
    published = totals["published"].groupby("year").unique()
    assert published.map(list).to_dict() == {2007: [206_032], 2008: [215_445]}
    for bound, name in (
        ("percent", "expected"),
        ("percent_lowest", "lowest"),
        ("percent_highest", "highest"),
    ):
        percent = 100 * (totals[name] / totals["published"] - 1)
        assert totals[bound].tolist() == pytest.approx(percent.tolist())


def test_the_trustees_chances_of_2000_are_a_little_below_the_table():
    """So ``moved`` isn't ``study`` even in the study's own last year."""
    chances = {(2008, sex): death_probability(2000, sex) for sex in SEXES}
    totals = compare(population=chances, years=(2008,)).totals
    totals = totals[totals["count"] == "december_before"].set_index("rate")
    ratio = totals.loc["moved", "expected"] / totals.loc["study", "expected"]
    assert 100 * (ratio - 1) == pytest.approx(-1.8, abs=0.05)


def test_moved_rates_are_at_most_1():
    certain = invented_rates(np.full((2, 121), 0.9))
    half = np.full(120, 0.5)
    sure = check.death_rates(certain, "male", [60, 61], half, **EXACT)
    assert sure.tolist() == [1.0, 1.0]


def test_ages_from_0_to_past_the_last_one_have_a_rate():
    rates = invented_rates(np.tile(np.arange(121) / 1000, (2, 1)))
    ages = [0, 61, 62, 119, 120, 121]
    study = check.death_rates(rates, "male", ages)
    assert study.tolist() == [0.0, 0.061, 0.062, 0.119, 0.12, 0.12]


def test_a_check_names_its_population_and_is_frozen():
    result = compare(population_name="an invented one")
    assert result.population_name == "an invented one"
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.population_name = "another"
    with pytest.raises(dataclasses.FrozenInstanceError):
        ROLLS.deaths = {}


def test_percent_is_missing_where_no_death_was_published():
    rolls = invented_rolls(deaths={2023: 0.0})
    totals = compare(
        rolls, invented_rates(), population=FLAT, years=(2023,)
    ).totals
    assert totals["percent"].isna().all()


# --- one footing --------------------------------------------------------


def at_last_birthday(chances) -> np.ndarray:
    """Any other footing does here: each age takes the mean with the next."""
    chances = np.asarray(chances, dtype=float)
    return np.append((chances[:-1] + chances[1:]) / 2, chances[-1])


def test_moved_takes_both_chances_at_the_last_birthday():
    """The study's 0.05 times 0.012 over 0.010 is 0.06, by hand."""
    population = np.full(120, 0.012)
    options = AT_LAST_BIRTHDAY | {"population_2000": np.full(120, 0.010)}
    rates = check.death_rates(
        invented_rates(), "male", [60, 66], population, **options
    )
    assert rates.tolist() == pytest.approx([0.06, 0.06])

    # In the comparison: 500,000 at 0.04 * 1.2 and 500,000 at 0.05 * 1.2.
    result = compare(
        invented_rolls(),
        invented_rates(),
        population={(2023, sex): population for sex in SEXES},
        years=(2023,),
        **AT_LAST_BIRTHDAY,
        population_2000={"female": np.full(120, 0.01), "male": [0.02] * 120},
    )
    assert result.footing == "last_birthday"
    deaths = result.cells.groupby(["count", "rate", "sex"])["expected"].sum()
    # The next December has twice the people, so the mean is 1.5 times them.
    for count, times in (("december_before", 1), ("year_average", 1.5)):
        study, moved = deaths[count]["study"], deaths[count]["moved"]
        assert study.tolist() == pytest.approx([45_000 * times] * 2)
        assert moved.to_dict() == pytest.approx(
            {"female": 54_000 * times, "male": 27_000 * times}
        )


def test_a_converted_table_changes_moved_and_the_same_table_does_not():
    plain = compare()
    assert plain.footing == "exact_age"
    same = compare(population_2000=TABLE_2000)
    pd.testing.assert_frame_equal(same.cells, plain.cells)
    converted = compare(
        population={
            cell: at_last_birthday(q) for cell, q in POPULATION.items()
        },
        **AT_LAST_BIRTHDAY,
        population_2000={
            sex: at_last_birthday(q) for sex, q in TABLE_2000.items()
        },
    )
    moved = plain.cells["rate"] == "moved"
    pd.testing.assert_frame_equal(converted.cells[~moved], plain.cells[~moved])
    assert (
        converted.cells["expected"][moved] != plain.cells["expected"][moved]
    ).all()


#: What isn't text, and can't be looked up in a list of names.
NOT_TEXT = [
    *(pd.NA, float("nan"), None, 3, np.array(["exact_age"])),
    *(np.array("exact_age"), np.array(["male", "female"]), b"male"),
]


@pytest.mark.parametrize("sex", NOT_TEXT)
def test_a_sex_that_isnt_text_is_refused(sex):
    caught = refusal(check.death_rates, RATES, sex, [60])
    assert (caught.reason, caught.cell) == ("value_unusable", "sex")


def test_numpy_text_counts_and_comes_out_as_pythons():
    numpy = {name: np.str_(footing) for name, footing in EXACT.items()}
    result = compare(**numpy, population_name=np.str_("trustees_2026"))
    assert type(result.footing) is type(result.population_name) is str
    assert (result.footing, result.population_name) == (
        "exact_age",
        "trustees_2026",
    )
    pd.testing.assert_frame_equal(result.cells, compare().cells)
    rates = check.death_rates(RATES, np.str_("male"), [60, 61])
    assert (
        rates.tolist() == check.death_rates(RATES, "male", [60, 61]).tolist()
    )


MIXES = [
    {"population_footing": "exact_age", "footing_2000": "last_birthday"},
    {"population_footing": "last_birthday", "footing_2000": "exact_age"},
]


@pytest.mark.parametrize("mix", MIXES)
@pytest.mark.parametrize("given", [False, True])
def test_a_mix_of_footings_is_refused(mix, given):
    table = {"population_2000": TABLE_2000} if given else {}
    assert refusal(compare, **mix, **table).reason == "footing_differs"
    table = {"population_2000": TABLE_2000["male"]} if given else {}
    caught = refusal(
        check.death_rates, RATES, "male", [60], [0.01] * 120, **mix, **table
    )
    assert caught.reason == "footing_differs"


def test_the_table_inside_the_rates_is_by_exact_age_whatever_one_says():
    caught = refusal(compare, **AT_LAST_BIRTHDAY)
    assert (caught.reason, caught.cell) == ("footing_differs", "footing_2000")
    caught = refusal(
        check.death_rates,
        RATES,
        "male",
        [60],
        [0.01] * 120,
        **AT_LAST_BIRTHDAY,
    )
    assert (caught.reason, caught.cell) == ("footing_differs", "footing_2000")


@pytest.mark.parametrize("name", list(EXACT))
def test_each_footing_has_to_be_named(name):
    options = {
        "population": POPULATION,
        "population_name": "trustees_2026",
        **EXACT,
    }
    del options[name]
    with pytest.raises(TypeError, match=name):
        check.compare_disabled_worker_deaths(ROLLS, RATES, **options)
    for value in (None, "exact", ["exact_age"], *NOT_TEXT):
        caught = refusal(compare, **{name: value})
        assert (caught.reason, caught.cell) == ("footing_not_named", name)
        caught = refusal(
            check.death_rates,
            RATES,
            "male",
            [60],
            [0.01] * 120,
            **(EXACT | {name: value}),
        )
        assert (caught.reason, caught.cell) == ("footing_not_named", name)
    left = {key: value for key, value in EXACT.items() if key != name}
    caught = refusal(
        check.death_rates, RATES, "male", [60], [0.01] * 120, **left
    )
    assert (caught.reason, caught.cell) == ("footing_not_named", name)


def test_a_table_of_2000_that_cannot_be_used_is_refused():
    caught = refusal(compare, population_2000={"female": [0.01] * 120})
    assert (caught.reason, caught.cell) == (
        "population_missing",
        (2000, "male"),
    )
    for value in (np.nan, -0.01, 0.0):
        bad = np.full(120, 0.01)
        bad[62] = value
        caught = refusal(compare, population_2000=TABLE_2000 | {"male": bad})
        assert (caught.reason, caught.cell) == (
            "population_missing",
            (2000, "male", 62),
        )


# --- refusals -----------------------------------------------------------


def test_rates_that_need_award_years_are_refused():
    rates = load_di_entitlement_rates(
        DIEntitlementSpec(termination_basis="select_and_ultimate")
    )
    assert refusal(compare, rates=rates).reason == "needs_award_years"
    caught = refusal(check.death_rates, rates, "male", [60])
    assert caught.reason == "needs_award_years"


def test_rates_fitted_to_table_50_are_refused():
    rates = load_di_entitlement_rates(
        DIEntitlementSpec(death_mode="explicit", death_level="asr_fitted")
    )
    assert refusal(compare, rates=rates).reason == "level_fitted_to_deaths"
    caught = refusal(check.death_rates, rates, "male", [60])
    assert caught.reason == "level_fitted_to_deaths"


def test_a_december_without_a_retirement_age_is_refused():
    caught = refusal(compare, years=(2010,))
    assert (caught.reason, caught.cell) == ("december_missing", 2009)
    # Not even with rolls for it: the last age of "60 to full retirement
    # age" is known for five Decembers only.
    people = {
        (december, sex): np.ones(8)
        for december in (2008, 2009)
        for sex in SEXES
    }
    rolls = check.Rolls(people=people, deaths={2009: 1.0}, sources={})
    caught = refusal(compare, rolls, years=(2009,))
    assert (caught.reason, caught.cell) == ("december_missing", 2009)


def test_rolls_without_a_december_are_refused():
    people = dict(invented_rolls().people)
    del people[2023, "female"]
    caught = refusal(
        compare,
        invented_rolls(people=people),
        population=FLAT,
        years=(2023,),
    )
    assert (caught.reason, caught.cell) == (
        "december_missing",
        (2023, "female"),
    )


@pytest.mark.parametrize("bad", [np.nan, -1.0, np.inf])
def test_people_or_deaths_that_cannot_be_used_are_refused(bad):
    options = {"population": FLAT, "years": (2023,)}
    people = dict(invented_rolls().people)
    people[2022, "male"] = np.array([1.0] * 7 + [bad])
    caught = refusal(compare, invented_rolls(people=people), **options)
    assert (caught.reason, caught.cell) == ("value_unusable", (2022, "male"))
    rolls = invented_rolls(deaths={2023: bad})
    caught = refusal(compare, rolls, **options)
    assert (caught.reason, caught.cell) == ("value_unusable", 2023)


def test_rolls_of_seven_groups_are_refused():
    people = dict(invented_rolls().people)
    people[2022, "male"] = np.ones(7)
    caught = refusal(
        compare,
        invented_rolls(people=people),
        population=FLAT,
        years=(2023,),
    )
    assert caught.reason == "value_unusable"


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"years": ()}, "nothing_given"),
        ({"years": (2008, 2008)}, "row_repeated"),
        ({"years": (2008.5,)}, "value_unusable"),
        ({"years": None}, "value_unusable"),
        ({"years": (True,)}, "value_unusable"),
        ({"years": ("2008",)}, "value_unusable"),
        ({"years": (np.timedelta64(2008, "D"),)}, "value_unusable"),
        ({"rolls": {}}, "value_unusable"),
        ({"rates": None}, "value_unusable"),
        ({"population": None}, "population_missing"),
        ({"population_2000": [0.01] * 120}, "population_missing"),
        ({"population_name": " \t"}, "source_not_named"),
        ({"population_name": ""}, "source_not_named"),
        ({"population_name": None}, "source_not_named"),
    ],
)
def test_options_that_cannot_be_used_are_refused(changes, reason):
    assert refusal(compare, **changes).reason == reason


def test_a_year_that_isnt_one_has_its_place():
    for bad in (None, pd.NA, 2008.5, True, "2008"):
        caught = refusal(compare, years=(2007, bad))
        assert (caught.reason, caught.cell) == ("value_unusable", ("years", 1))


def test_a_year_without_published_deaths_is_refused():
    caught = refusal(
        compare, invented_rolls(deaths={}), population=FLAT, years=(2023,)
    )
    assert (caught.reason, caught.cell) == ("nothing_given", 2023)


@pytest.mark.parametrize(
    ("sex", "ages", "reason"),
    [
        ("men", [60], "value_unusable"),
        ("male", [60.5], "value_unusable"),
        ("male", [-1], "value_unusable"),
        ("male", [np.nan], "value_unusable"),
        ("male", ["60"], "value_unusable"),
        ("male", [True], "value_unusable"),
        ("male", [None], "value_unusable"),
        ("male", [1e19], "value_unusable"),
        ("male", [Decimal("64.9999999999999999")], "value_unusable"),
        ("male", [Fraction(10**20 - 1, 10**20) + 64], "value_unusable"),
        ("male", np.array([60, np.nan]), "value_unusable"),
        ("male", 60, "value_unusable"),
        ("male", [[60, 61]], "value_unusable"),
        ("male", np.array(60), "value_unusable"),
        ("male", np.ma.array([60, 61], mask=[0, 1]), "value_unusable"),
        ("male", [], "nothing_given"),
    ],
)
def test_death_rates_refuse_an_unknown_sex_or_age(sex, ages, reason):
    assert refusal(check.death_rates, RATES, sex, ages).reason == reason


def test_a_whole_age_passes_in_every_kind_and_a_bad_one_has_its_place():
    plain = check.death_rates(RATES, "male", [65]).tolist()
    for age in (Decimal(65), Fraction(65), 65.0, np.uint8(65), np.float32(65)):
        assert check.death_rates(RATES, "male", [age]).tolist() == plain
    ages = [60, Decimal("64.9999999999999999"), -1]
    caught = refusal(check.death_rates, RATES, "male", ages)
    assert caught.cell == ("ages", 1)


def test_a_population_without_the_cell_is_refused():
    only = {key: value for key, value in POPULATION.items() if key[0] == 2007}
    caught = refusal(compare, population=only)
    assert caught.reason == "population_missing"
    assert caught.cell == (2008, "female")
    # Not even an empty entry stands for the study's own rates.
    caught = refusal(compare, population=POPULATION | {(2008, "male"): None})
    assert caught.reason == "population_missing"
    assert caught.cell == (2008, "male")
    chances = np.full(120, 0.01)
    for age, value in ((62, np.nan), (62, 1.01), (62, -0.01), (62, np.inf)):
        bad = chances.copy()
        bad[age] = value
        caught = refusal(
            compare, population=POPULATION | {(2008, "male"): bad}
        )
        assert caught.reason == "population_missing"
        assert caught.cell == (2008, "male", 62)
    short = POPULATION | {(2008, "male"): chances[:65]}
    caught = refusal(compare, population=short)
    assert (caught.reason, caught.cell) == (
        "population_missing",
        (2008, "male", 65),
    )
    assert len(
        compare(population=POPULATION | {(2008, "male"): chances[:66]}).cells
    )


def test_what_stands_behind_a_mask_or_isnt_a_number_is_no_chance():
    chances = np.full(120, 0.01)
    masked = np.ma.array(chances, mask=np.arange(120) == 62)
    text = chances.astype(object)
    text[62] = "0.01"
    yes = chances.astype(object)
    yes[62] = True
    for bad in (masked, text, yes):
        caught = refusal(
            compare, population=POPULATION | {(2008, "male"): bad}
        )
        assert (caught.reason, caught.cell) == (
            "population_missing",
            (2008, "male", 62),
        )
        caught = refusal(compare, population_2000=TABLE_2000 | {"male": bad})
        assert caught.cell == (2000, "male", 62)
        caught = refusal(check.death_rates, RATES, "male", [62], bad, **EXACT)
        assert caught.cell == ("male", 62)


def test_people_behind_a_mask_or_in_words_are_refused():
    for bad in (np.ma.array(np.ones(8), mask=[0] * 7 + [1]), ["5"] * 8, None):
        people = invented_rolls().people | {(2022, "male"): bad}
        caught = refusal(
            compare,
            invented_rolls(people=people),
            population=FLAT,
            years=[2023],
        )
        assert (caught.reason, caught.cell) == (
            "value_unusable",
            (2022, "male"),
        )
    for bad in (None, "5", True):
        rolls = invented_rolls(deaths={2023: bad})
        caught = refusal(compare, rolls, population=FLAT, years=[2023])
        assert (caught.reason, caught.cell) == ("value_unusable", 2023)


def test_a_series_counts_by_place_only_where_its_labels_agree():
    chances = pd.Series(death_probability(2008, "male"))
    cell = (2008, "male")
    same = compare(population=POPULATION | {cell: chances})
    pd.testing.assert_frame_equal(same.cells, compare().cells)
    for other in (chances[1:], chances[::-1], chances.to_dict(), 0.01):
        caught = refusal(compare, population=POPULATION | {cell: other})
        assert (caught.reason, caught.cell) == ("population_missing", cell)
    for other in (np.array(0.01), np.full((2, 120), 0.01)):
        caught = refusal(compare, population=POPULATION | {cell: other})
        assert (caught.reason, caught.cell) == ("population_missing", cell)
    # The labels of the ages themselves say nothing.
    ages = pd.Series([60, 61], index=[9, 3])
    assert check.death_rates(RATES, "male", ages).tolist() == (
        check.death_rates(RATES, "male", [60, 61]).tolist()
    )


def test_labels_of_every_kind_of_whole_number_agree_with_the_places():
    chances = [0.01, 0.02]
    plain = check.death_rates(RATES, "male", [0, 1], chances, **EXACT)
    for labels, dtype in (
        *(([0, 1], "Int64"), ([0.0, 1.0], "float64"), ([0, 1], object)),
        *(([0, 1], np.uint8), ([Decimal(0), Fraction(1)], object)),
    ):
        given = pd.Series(chances, index=pd.Index(labels, dtype=dtype))
        rates = check.death_rates(RATES, "male", [0, 1], given, **EXACT)
        assert rates.tolist() == plain.tolist()
    # Almost the place, a yes and a word are no places.
    for label in (Decimal("0.99999999999999999999"), True, "1", 1.5):
        index = pd.Index([0, label], dtype=object)
        given = pd.Series(chances, index=index)
        caught = refusal(check.death_rates, RATES, "male", [0], given, **EXACT)
        assert (caught.reason, caught.cell) == (
            "population_missing",
            ("male",),
        )


def test_a_missing_label_is_refused_wherever_it_stands():
    chances = [0.01] * 61
    ages = list(range(61))
    for place in (0, 30, 60):
        for missing, dtype in (
            *((pd.NA, "Int64"), (pd.NA, object), (None, object)),
            *((np.nan, "float64"), (pd.NaT, object)),
        ):
            labels = [*ages[:place], missing, *ages[place + 1 :]]
            index = pd.Index(labels, dtype=dtype)
            bad = pd.Series(chances, index=index)
            caught = refusal(
                check.death_rates, RATES, "male", [60], bad, **EXACT
            )
            assert (caught.reason, caught.cell) == (
                "population_missing",
                ("male",),
            )
            then = {"population_2000": bad}
            caught = refusal(
                check.death_rates,
                RATES,
                "male",
                [60],
                chances,
                **(EXACT | then),
            )
            assert (caught.reason, caught.cell) == (
                "population_missing",
                (2000, "male"),
            )
    # In the comparison, and for the rolls.
    cell = (2008, "male")
    bad = pd.Series([0.01] * 3, index=pd.Index([0, 1, pd.NA], dtype="Int64"))
    caught = refusal(compare, population=POPULATION | {cell: bad})
    assert (caught.reason, caught.cell) == ("population_missing", cell)
    labels = pd.Index([*range(7), pd.NA], dtype="Int64")
    people = invented_rolls().people | {
        (2022, "male"): pd.Series(np.ones(8), index=labels)
    }
    caught = refusal(
        compare, invented_rolls(people=people), population=FLAT, years=[2023]
    )
    assert (caught.reason, caught.cell) == ("value_unusable", (2022, "male"))


@pytest.mark.parametrize(
    "alone",
    [
        EXACT,
        {"footing_2000": "exact_age"},
        {"population_footing": np.str_("exact_age")},
        # It isn't one of the two, but the population is what's missing.
        {"population_footing": "exact"},
        {"population_2000": [0.01] * 120},
        {"population_2000": np.array([None])},
        {"population_2000": pd.NA},
    ],
)
def test_a_footing_or_a_table_of_2000_without_a_population(alone):
    """A forgotten population would pass off the study's rate as moved."""
    caught = refusal(check.death_rates, RATES, "male", [60], **alone)
    assert (caught.reason, caught.cell) == ("population_missing", ("male",))


#: What isn't text: a comparison with ``None`` can come out as yes for it.
NO_FOOTING = {
    "array_of_None": np.array([None]),
    "array_of_two_None": np.array([None, None]),
    "array_without_a_dimension": np.array(None),
    "array_of_a_name": np.array(["exact_age"]),
    "list_of_None": [None],
    "empty_list": [],
    "NA": pd.NA,
    "NaN": float("nan"),
    "number": 3,
    "zero": 0,
    "bytes": b"exact_age",
}


@pytest.mark.parametrize("value", NO_FOOTING)
@pytest.mark.parametrize("name", list(EXACT))
def test_a_footing_that_isnt_text_is_refused_without_a_population(name, value):
    for other in ({}, EXACT):
        caught = refusal(
            check.death_rates,
            invented_rates(),
            "male",
            [60],
            **(other | {name: NO_FOOTING[value]}),
        )
        assert (caught.reason, caught.cell) == ("footing_not_named", name)


def test_without_a_population_the_studys_own_rate_comes_out():
    nothing = dict.fromkeys([*EXACT, "population_2000"])
    rates = check.death_rates(invented_rates(), "male", [59, 60], **nothing)
    assert rates.tolist() == [0.04, 0.05]


#: What none of the public functions takes for an argument that it needs.
NOTHING_USABLE = {
    "None": None,
    "NA": pd.NA,
    "array_of_None": np.array([None]),
    "array_of_a_number": np.array([2010.5]),
    "array_without_a_dimension": np.array(None),
    "list_of_None": [None],
    "list_of_a_number": [2010.5],
    "number": 2010.5,
}


@pytest.mark.parametrize("value", NOTHING_USABLE)
@pytest.mark.parametrize(
    ("call", "name", "reason", "where"),
    [
        ("death_rates", "rates", "value_unusable", "rates"),
        ("death_rates", "sex", "value_unusable", "sex"),
        ("death_rates", "ages", "value_unusable", "ages"),
        ("death_rates", "population", "population_missing", "male"),
        *(
            (call, name, "footing_not_named", name)
            for call in ("death_rates", "compare")
            for name in EXACT
        ),
        ("death_rates", "population_2000", "population_missing", 2000),
        ("compare", "rolls", "value_unusable", "rolls"),
        ("compare", "rates", "value_unusable", "rates"),
        ("compare", "population", "population_missing", 2023),
        ("compare", "population_name", "source_not_named", "population_name"),
        ("compare", "population_2000", "population_missing", 2000),
        ("compare", "years", "value_unusable", "years"),
        ("read_rolls", "path_2008", "value_unusable", "path_2008"),
        ("read_rolls", "path_2023", "value_unusable", "path_2023"),
    ],
)
def test_each_public_argument_refuses_by_name(
    call, name, reason, where, value
):
    """``where`` is what the refusal's ``cell`` is or begins with."""
    given = NOTHING_USABLE[value]
    if name == "population_2000" and given is None:
        # The table inside the rates counts then.
        given = pd.NA
    if call == "read_rolls":
        function, arguments = check.read_rolls, {}
    elif call == "compare":
        function = check.compare_disabled_worker_deaths
        arguments = {
            "rolls": invented_rolls(),
            "rates": RATES,
            "population": FLAT,
            "population_name": "invented",
            "years": (2023,),
            **EXACT,
        }
    else:
        function = check.death_rates
        arguments = {"rates": RATES, "sex": "male", "ages": [60]}
        arguments |= {"population": [0.01] * 120, **EXACT}
    function(**arguments)
    caught = refusal(function, **(arguments | {name: given}))
    cell = caught.cell[0] if isinstance(caught.cell, tuple) else caught.cell
    assert (caught.reason, cell) == (reason, where)


@pytest.mark.parametrize("name", ["people", "deaths"])
def test_rolls_whose_tables_are_no_mappings_are_refused(name):
    for value in (None, np.array([None]), [None], 3, pd.NA):
        rolls = invented_rolls(**{name: value})
        caught = refusal(compare, rolls, population=FLAT, years=(2023,))
        assert (caught.reason, caught.cell) == ("value_unusable", name)


def test_each_table_is_looked_up_once_and_nothing_of_the_callers_changes():
    class Counting(dict):
        def __init__(self, *args):
            super().__init__(*args)
            self.asked = []

        def get(self, key, default=None):
            self.asked.append(key)
            return super().get(key, default)

        def __getitem__(self, key):
            self.asked.append(key)
            return super().__getitem__(key)

    population = Counting({k: q.copy() for k, q in POPULATION.items()})
    then = Counting({k: q.copy() for k, q in TABLE_2000.items()})
    result = compare(population=population, population_2000=then)
    assert sorted(population.asked) == sorted(POPULATION)
    assert sorted(then.asked) == sorted(TABLE_2000)
    kept = result.cells.copy(deep=True)
    for tables, given in ((population, POPULATION), (then, TABLE_2000)):
        for key, q in tables.items():
            assert q.tolist() == given[key].tolist()
            q[:] = 1.0
    pd.testing.assert_frame_equal(result.cells, kept)


# --- the two files ------------------------------------------------------

PATHS = {
    "2008": EXTERNAL / "di_asr_2008" / "tables.json",
    "2023": EXTERNAL / "di_asr_2023" / "tables.json",
}


def changed(tmp_path, which: str, change) -> dict[str, Path]:
    """The keyword for a copy of one file with a change made in it."""
    tables = json.loads(PATHS[which].read_text(encoding="utf-8"))
    change(tables)
    path = tmp_path / "tables.json"
    path.write_text(json.dumps(tables), encoding="utf-8")
    return {f"path_{which}": path}


def shares_2008(total: float):
    def change(tables):
        table = tables["asr"]["2008"]["stock_distribution"]
        table["men"]["2007"]["percent"] = [10.0] * 7 + [total - 70.0]

    return change


def shares_2023(total: float):
    def change(tables):
        lines = tables["Table 19"]["tsv"].split("\n")
        men = lines.index("\tMen")
        row = next(
            i
            for i, line in enumerate(lines)
            if i > men and line.startswith("2022\t")
        )
        cells = lines[row].split("\t")
        cells[3:11] = ["10.0"] * 7 + [f"{total - 70:.1f}"]
        lines[row] = "\t".join(cells)
        tables["Table 19"]["tsv"] = "\n".join(lines)

    return change


@pytest.mark.parametrize(
    ("which", "change"), [("2008", shares_2008), ("2023", shares_2023)]
)
def test_shares_must_add_up_to_about_100(tmp_path, which, change):
    key = (2007 if which == "2008" else 2022, "male")
    for total in (99.5, 100.0, 100.5):
        rolls = check.read_rolls(**changed(tmp_path, which, change(total)))
        thousands = {"2008": 3774, "2023": 3808}[which]
        assert rolls.people[key].sum() == pytest.approx(1000 * thousands)
        assert rolls.people[key][0] == pytest.approx(
            1000 * thousands * 10 / total
        )
    for total in (99.4, 100.6):
        caught = refusal(
            check.read_rolls, **changed(tmp_path, which, change(total))
        )
        assert (caught.reason, caught.cell) == ("table_changed", key)


def replaced(table: str, old: str, new: str):
    def change(tables):
        assert tables[table]["tsv"].count(old) >= 1
        tables[table]["tsv"] = tables[table]["tsv"].replace(old, new)

    return change


def without_the_count(tables):
    del tables["asr"]["2007"]["terminations_workers_by_reason"]["death"]


def with_other_groups(tables):
    table = tables["asr"]["2008"]["stock_distribution"]
    table["age_groups"] = ["Under 25", *table["age_groups"][1:]]


def with_seven_shares(tables):
    table = tables["asr"]["2008"]["stock_distribution"]
    table["women"]["2006"]["percent"] = [12.5] * 7


def with_a_count(value):
    def change(tables):
        reasons = tables["asr"]["2007"]["terminations_workers_by_reason"]
        reasons["death"] = value

    return change


def with_cells(table: str, start: str, change):
    """The row that begins so, its cells changed; the last one, if several."""

    def edit(tables):
        lines = tables[table]["tsv"].split("\n")
        at = [i for i, line in enumerate(lines) if line.startswith(start)][-1]
        cells = lines[at].split("\t")
        change(cells)
        lines[at] = "\t".join(cells)
        tables[table]["tsv"] = "\n".join(lines)

    return edit


def without_cell(table: str, start: str, place: int):
    return with_cells(table, start, lambda cells: cells.pop(place))


def with_cell(table: str, start: str, place: int, text: str):
    return with_cells(
        table, start, lambda cells: cells.__setitem__(place, text)
    )


DEATHS = "Death of beneficiary\t"


def without_a_line_below(tables):
    text = tables["Table 50"]["tsv"]
    lines = text.split("\n")
    header = next(x for x in lines if x.startswith("Reason for termination"))
    lines.remove(header)
    tables["Table 50"]["tsv"] = "\n".join([*lines, header])


@pytest.mark.parametrize(
    ("which", "change"),
    [
        ("2008", with_a_count(True)),
        ("2008", with_a_count("206_032")),
        ("2008", with_a_count("2,06,032")),
        ("2008", with_a_count("-5")),
        ("2008", with_a_count("nan")),
        ("2023", without_a_line_below),
        ("2023", lambda tables: tables["Table 19"].update(tsv=None)),
        ("2008", without_the_count),
        ("2008", with_other_groups),
        ("2008", with_seven_shares),
        ("2023", lambda tables: tables.pop("Table 50")),
        ("2023", replaced("Table 19", "\tWomen", "\tOthers")),
        ("2023", replaced("Table 19", "\n2022\t", "\n2022 b\t")),
        ("2023", replaced("Table 19", "\n2023\t", "\n2022\t")),
        ("2023", replaced("Table 19", "\n2022\t", "\n2022\t1\n2022\t")),
        ("2023", replaced("Table 19", "\tMen\n", "\tMen\n\tMen\n")),
        ("2023", replaced("Table 19", "\t100.0\t", "\t")),
        ("2023", replaced("Table 19", "Under 30\t", "Under 25\t")),
        (
            "2023",
            replaced(
                "Table 50",
                "\nDeath of beneficiary\t",
                "\nDeath of beneficiary\t1\t1\nDeath of beneficiary\t",
            ),
        ),
        ("2023", replaced("Table 50", "Death of beneficiary", "Death")),
        ("2023", replaced("Table 50", "\tWorkers and", "\tSpouses and")),
        ("2023", replaced("Table 50", "\nWorkers\t", "\nSpouses\t")),
        ("2023", with_cell("Table 50", DEATHS, 2, "--")),
        # Any cell gone, or one more: the workers' could be another's.
        *(("2023", without_cell("Table 50", DEATHS, i)) for i in range(1, 10)),
        ("2023", replaced("Table 50", "\n" + DEATHS, f"\n{DEATHS}7,000\t")),
        *(("2023", without_cell("Table 19", "2023\t", i)) for i in (1, 2, 11)),
        ("2023", with_cells("Table 19", "2022\t", lambda x: x.append("1"))),
        # Another heading, over rows of the same width.
        ("2023", replaced("Table 50", "All beneficiaries", "Workers")),
        ("2023", replaced("Table 50", "\tWidow(er)s\t", "\tParents\t")),
        ("2023", replaced("Table 50", "\tSpouses\t", "\tWidows\t")),
        ("2023", replaced("Table 19", "Number (thousands)", "Number")),
        ("2023", replaced("Table 19", "\tAverage age", "\tMedian age")),
    ],
)
def test_a_table_that_changed_is_refused(tmp_path, which, change):
    caught = refusal(check.read_rolls, **changed(tmp_path, which, change))
    assert caught.reason == "table_changed"


def test_a_path_may_be_text():
    given = {f"path_{which}": str(path) for which, path in PATHS.items()}
    rolls = check.read_rolls(**given)
    assert (rolls.deaths, rolls.sources) == (ROLLS.deaths, ROLLS.sources)


def test_every_row_that_is_read_needs_all_its_cells(tmp_path):
    """Two Decembers of men and two of women, and the row of deaths."""
    lines = json.loads(PATHS["2023"].read_text(encoding="utf-8"))
    lines = lines["Table 19"]["tsv"].split("\n")
    men, women = lines.index("\tMen"), lines.index("\tWomen")
    assert men < women
    for heading in (men, women):
        for december in ("2022", "2023"):
            starts = (line.startswith(december + "\t") for line in lines)
            at = [i for i, found in enumerate(starts) if found]
            row = min(i for i in at if i > heading)
            cells = lines[row].split("\t")
            assert len(cells) == 12
            for other in (cells[:-1], [*cells, "1"], cells[:1] + cells[2:]):

                def change(tables, row=row, other=other):
                    new = [*lines[:row], "\t".join(other), *lines[row + 1 :]]
                    tables["Table 19"]["tsv"] = "\n".join(new)

                paths = changed(tmp_path, "2023", change)
                caught = refusal(check.read_rolls, **paths)
                assert caught.reason == "table_changed"
                sex = "male" if heading == men else "female"
                assert caught.cell == (int(december), sex)


@pytest.mark.parametrize("which", ["2008", "2023"])
@pytest.mark.parametrize("text", ["", '{"asr": ', "[]"])
def test_a_file_without_the_tables_is_refused(tmp_path, which, text):
    path = tmp_path / "tables.json"
    path.write_text(text, encoding="utf-8")
    caught = refusal(check.read_rolls, **{f"path_{which}": path})
    assert caught.reason == "table_changed"


def test_table_50_gives_the_deaths_of_workers_only(tmp_path):
    """The third cell: the second has all beneficiaries, the fourth spouses."""
    assert ROLLS.deaths[2023] == 230_502

    def change(cells):
        cells[1:4] = ["7,000", "5,000", "1,000"]

    edit = with_cells("Table 50", DEATHS, change)
    rolls = check.read_rolls(**changed(tmp_path, "2023", edit))
    assert rolls.deaths[2023] == 5_000


def test_the_rolls_name_their_files_and_hashes():
    assert set(ROLLS.sources) == {"di_asr_2008", "di_asr_2023"}
    for which, path in PATHS.items():
        source = ROLLS.sources[f"di_asr_{which}"]
        assert source["file"] == f"data/external/di_asr_{which}/tables.json"
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        assert source["sha256"] == digest


# --- a property ---------------------------------------------------------


def test_expected_lies_between_lowest_and_highest():
    rng = np.random.default_rng(20261224)
    for _ in range(200):
        people = {
            (december, sex): rng.uniform(0, 1e6, 8) * rng.integers(0, 2, 8)
            for december in (2022, 2023)
            for sex in SEXES
        }
        # Half of the tables have one rate at all ages, so that a mean that
        # is rounded past the extremes shows.
        shape = (2, 121) if rng.random() < 0.5 else (2, 1)
        study = np.broadcast_to(rng.uniform(0, 0.3, shape), (2, 121))
        population = {(2023, sex): rng.uniform(0, 0.2, 120) for sex in SEXES}
        result = compare(
            invented_rolls(people=people, deaths={2023: 1e5}),
            invented_rates(study),
            population=population,
            years=(2023,),
        )
        for table in (result.cells, result.totals):
            assert (table["lowest"] <= table["expected"]).all()
            assert (table["expected"] <= table["highest"]).all()
        totals = result.totals
        assert (totals["percent_lowest"] <= totals["percent"]).all()
        assert (totals["percent"] <= totals["percent_highest"]).all()


# --- against other sources and the model's own step ---------------------


@pytest.mark.parametrize(
    ("fit_year", "deaths"), [("2008", 252_924.7), ("2007", 240_683.2)]
)
def test_the_study_agrees_with_the_fit_from_finer_ages(fit_year, deaths):
    """The fit counts the same deaths from Table 20's ten age groups."""
    rates = load_di_entitlement_rates(DIEntitlementSpec(fit_year=fit_year))
    fit = rates.diagnostics["death_level"]["expected_under_as118_table12_7c"]
    assert fit == pytest.approx(deaths, abs=0.05)
    totals = compare(rates=rates).totals.set_index(["year", "rate", "count"])
    ours = totals.loc[(int(fit_year), "study", "year_average"), "expected"]
    assert ours == pytest.approx(fit, rel=0.005)


def test_moved_rates_are_those_of_the_mortality_step():
    ages = np.arange(18, 67)
    frames = [
        pd.DataFrame(
            {
                "sex": sex,
                "age": ages,
                "di_entitled": entitled,
                "weight": weight,
            }
        )
        for sex in SEXES
        for entitled, weight in ((True, 3.7), (False, 1.3))
    ]
    people = pd.concat(frames, ignore_index=True)
    people["person_id"] = np.arange(len(people))
    people["year"] = 2010
    people["birth_year"] = 2010 - people["age"]
    opening = prepare_opening_di_state(
        people, rates=RATES, fra_schedule=lambda born: 804
    )

    def population_model(frame, context):
        return np.array(
            [
                death_probability(context.year, row.sex)[row.age]
                for row in frame.itertuples()
            ]
        )

    log = {}
    with pytest.warns(RuntimeWarning, match="DI-origin expected deaths"):
        apply_di_aware_mortality(
            opening,
            PeriodContext(1, 2011, 0, {}),
            np.random.default_rng(20261224),
            population_model=population_model,
            rates=RATES,
            population_age_bands=SINGLE_YEAR_AGE_BANDS,
            weight_column="weight",
            cell_log=log,
        )
    cells = log[2011]
    for sex in SEXES:
        rows = cells[cells["sex"] == sex].sort_values("band_lower")
        assert rows["band_lower"].tolist() == ages.tolist()
        step = rows["expected_deaths_di_origin"] / rows["di_origin_weight"]
        ours = check.death_rates(
            RATES, sex, ages, death_probability(2011, sex), **EXACT
        )
        assert ours == pytest.approx(step.to_numpy(), abs=1e-12)

    table = from_cell_log(log)
    assert set(table["year"]) == {2011}
    assert table["people"].sum() == pytest.approx(people["weight"].sum())
    assert table["deaths"].sum() == pytest.approx(
        cells["expected_deaths_applied"].sum(), rel=1e-12
    )


def test_the_2023_rolls_are_those_that_the_validation_script_reads():
    asr = script("validate_di_entitlement_asr2023").load_asr_2023()
    for december in (2022, 2023):
        for sex in SEXES:
            row = asr["table19"][sex][december]
            shares = np.array(row["percent"])
            people = 1000 * row["number_thousands"] * shares / shares.sum()
            assert ROLLS.people[december, sex] == pytest.approx(people)
    lines = json.loads(PATHS["2023"].read_text(encoding="utf-8"))["Table 50"]
    total = [
        line.split("\t")[2]
        for line in lines["tsv"].split("\n")
        if line.startswith("Total\t")
    ]
    workers = [float(cell.replace(",", "")) for cell in total]
    assert workers == [asr["terminations_workers"][2023]]


def test_table_49_and_table_50_agree_in_the_2008_report():
    tables = json.loads(PATHS["2008"].read_text(encoding="utf-8"))
    report = tables["asr"]["2008"]
    assert report["terminations_workers_by_reason"]["total"] == 563_314
    series = report["terminations_workers_series"]["years"]
    assert series["2008"]["number"] == 563_314


# --- the script ---------------------------------------------------------


def test_the_script_writes_sources_and_label_once(tmp_path, capsys):
    """Keys, sources and label only: the results are the owner's to read."""
    report = script("report_disabled_worker_deaths")
    path = tmp_path / "report.json"
    assert report.main(["--out", str(path)]) == 0
    text = path.read_text(encoding="utf-8")
    record = json.loads(text)
    keys = sorted(record)
    assert keys == [
        "cells",
        "footing",
        "label",
        "population_name",
        "rates_spec",
        "sources",
        "totals",
    ]
    is_sorted = text == json.dumps(record, indent=2, sort_keys=True) + "\n"
    assert is_sorted
    assert record["label"] == "Report only: no pass or fail"
    assert record["population_name"] == "trustees_2026"
    assert record["footing"] == "exact_age"
    sources = record["sources"]
    assert sorted(sources) == ["population", "rates", "rolls"]
    assert sources["rolls"] == json.loads(json.dumps(ROLLS.sources))
    assert sources["rates"]["inputs_sha256"] == (
        ROLLS.sources["di_asr_2008"]["sha256"]
    )
    assert sorted(sources["population"]) == [
        f"{year} {sex}" for year in (2007, 2008, 2023) for sex in SEXES
    ]
    assert all(row["source_sha256"] for row in sources["population"].values())
    cell_keys, total_keys = sorted(record["cells"][0]), sorted(
        record["totals"][0]
    )
    assert {"year", "rate", "count", "sex", "group"} < set(cell_keys)
    assert {"year", "rate", "count", "published", "percent"} < set(total_keys)
    # It says where the file is, and nothing about what's in it.
    assert capsys.readouterr().out == f"wrote {path}\n"

    with pytest.raises(SystemExit):
        report.main(["--out", str(path)])
    unchanged = path.read_text(encoding="utf-8") == text
    assert unchanged


def test_the_script_gives_each_year_and_sex_its_own_chances(monkeypatch):
    """What goes into the comparison, without a look at what comes out."""
    report = script("report_disabled_worker_deaths")
    given = {}

    def instead(rolls, rates, *, population, population_name, **footings):
        assert footings == EXACT
        given.update(population)
        return compare()

    monkeypatch.setattr(report, "compare_disabled_worker_deaths", instead)
    report.build_report()
    years = (2007, 2008, 2023)
    assert set(given) == {(year, sex) for year in years for sex in SEXES}
    for cell, chances in given.items():
        assert chances.tolist() == death_probability(*cell).tolist()
