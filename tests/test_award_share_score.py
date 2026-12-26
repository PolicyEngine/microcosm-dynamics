"""The award-share score, on invented tables only.

Every table here is invented and written to a temporary folder in the
committed files' format.  One test opens the committed 2026 edition and
looks at its edition and last year, not at a share.
"""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
from decimal import Decimal
from fractions import Fraction
from functools import partial
from numbers import Integral
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from populace_dynamics import award_share_score as score
from populace_dynamics.baselines.claim_tables import claim_pmf_from_reference
from populace_dynamics.claiming import (
    claim_age_pmf,
    load_claim_age_reference,
)
from populace_dynamics.engine.steps import ClaimingSchedule

ROOT = Path(__file__).resolve().parents[1]
SEXES = ("male", "female")
RAW_COLUMNS = (
    "age62",
    "age63",
    "age64",
    "age65_before_fra",
    "age65_at_fra",
    "age65_after_fra",
    "age66_before_fra",
    "age66_at_fra",
    "age66_after_fra",
    "disability_conversion",
    "age67_69",
    "age70plus",
)
#: The columns that the invented rows print.
PRINTED = tuple(
    column
    for column in RAW_COLUMNS
    if column not in ("age65_at_fra", "age65_after_fra")
)
#: Rows A and B, in percent, in the order of ``PRINTED``.
A = (30.0, 5.0, 5.0, 10.0, 2.0, 14.0, 4.0, 20.0, 6.0, 4.0)
B = (27.0, 5.0, 6.0, 12.0, 3.0, 13.0, 4.0, 10.0, 9.0, 11.0)


def _row(values, **changes):
    """One table row; ``changes`` replaces printed columns by name."""
    raw = dict.fromkeys(RAW_COLUMNS)
    raw.update(zip(PRINTED, values, strict=True))
    raw.update(changes)

    def total(*columns):
        return round(sum(raw[column] or 0.0 for column in columns), 1)

    return {
        "number_thousands": 1000,
        "average_age": 65.0,
        "raw": raw,
        "categories": {
            "age62": total("age62"),
            "age63": total("age63"),
            "age64": total("age64"),
            "age65": total(*RAW_COLUMNS[3:6]),
            "age66": total(*RAW_COLUMNS[6:9]),
            "disability_conversion": total("disability_conversion"),
            "age67_69": total("age67_69"),
            "age70plus": total("age70plus"),
        },
        "fra_at": {"share": raw["age66_at_fra"], "at_age": 66},
    }


def _table(path, supplement_year, rows):
    """Write rows by (sex, year) as a table and load it."""
    data = {sex: {} for sex in SEXES}
    for (sex, year), row in rows.items():
        data[sex][str(year)] = row
    document = {
        "schema_version": "ssa_claim_ages.v1",
        "table": "6.B5.1",
        "supplement_year": supplement_year,
        "provenance": {"source": "INVENTED"},
        "column_schema": {
            "raw_columns": list(RAW_COLUMNS),
            "collapsed_categories": list(_row(A)["categories"]),
        },
        "fra_schedule": {},
        "validation": {},
        "data": data,
    }
    path.write_text(json.dumps(document))
    return load_claim_age_reference(path)


def _old(folder):
    rows = {(sex, 2022): _row(A) for sex in SEXES}
    return _table(folder / "old.json", 2023, rows)


def _new(folder):
    rows = {(sex, 2022): _row(A) for sex in SEXES}
    for year in (2023, 2024):
        rows["male", year] = _row(B)
        rows["female", year] = _row(A)
    return _table(folder / "new.json", 2026, rows)


def _schedule(reference, last_year=2022):
    return ClaimingSchedule(
        {
            (sex, last_year): claim_age_pmf(sex, 2022, reference=reference)
            for sex in SEXES
        }
    )


def _case(folder, *, years):
    """The model's rule from the old edition, scored on the new one."""
    forecast = score.schedule_forecast(
        _schedule(_old(folder)), years=(2023, 2024, 2025)
    )
    return score.score_forecast(forecast, _new(folder), years=years)


def _shares(*values):
    return dict(zip(score.CLAIM_GROUPS, map(Fraction, values), strict=True))


def _close(actual, expected, tolerance=1e-12):
    assert set(actual) == set(expected)
    for name, value in expected.items():
        assert abs(actual[name] - value) < tolerance, name


# Worked cases -------------------------------------------------------------


def test_men_2023_by_hand(tmp_path):
    men, women = _case(tmp_path, years=(2023,)).rows
    assert (men.sex, men.year, men.state) == ("male", 2023, score.SCORED)
    assert women.sex == "female"
    assert abs(men.misplaced - Fraction(79, 720)) < 1e-12
    assert abs(men.mean_age_gap - Fraction(-463, 720)) < 1e-12
    _close(
        men.forecast,
        _shares("3/8", "1/16", "1/16", "1/8", "1/4", "3/40", "1/20"),
    )
    published = _shares("3/10", "1/18", "1/15", "2/15", "2/9", "1/10", "11/90")
    assert men.published == published
    _close(
        men.difference,
        _shares(
            "54/720",
            "5/720",
            "-3/720",
            "-6/720",
            "20/720",
            "-18/720",
            "-52/720",
        ),
    )


def test_unpublished_years_are_counted_and_left_out(tmp_path):
    result = _case(tmp_path, years=(2023, 2024, 2025))
    assert [(row.sex, row.year, row.state) for row in result.rows] == [
        ("male", 2023, score.SCORED),
        ("male", 2024, score.SCORED),
        ("male", 2025, score.YEAR_NOT_PUBLISHED),
        ("female", 2023, score.SCORED),
        ("female", 2024, score.SCORED),
        ("female", 2025, score.YEAR_NOT_PUBLISHED),
    ]
    assert result.counts == {score.SCORED: 4, score.YEAR_NOT_PUBLISHED: 2}
    assert abs(result.mean_misplaced - Fraction(79, 1440)) < 1e-12
    for row in result.rows[3:5]:
        _close(row.difference, dict.fromkeys(score.CLAIM_GROUPS, 0))
    for row in (result.rows[2], result.rows[5]):
        assert row.forecast is row.published is row.difference is None
        assert row.misplaced is row.mean_age_gap is None


def test_score_says_what_it_scored(tmp_path):
    result = _case(tmp_path, years=(2023, 2024, 2025))
    assert result.supplement_year == 2026
    assert result.rule == score.LAST_ROW
    assert result.last_year_used == 2022
    assert result.labels == (
        "REPORT_ONLY",
        "NOT_HELD_OUT",
        "NO_RISK_DENOMINATOR",
    )


def test_schedule_with_several_years_uses_the_nearest(tmp_path):
    """The model's schedules hold a row for each year, in any order."""
    rows = {
        (sex, year): _row(values)
        for sex in SEXES
        for year, values in ((2020, B), (2022, A))
    }
    table = _table(tmp_path / "several.json", 2023, rows)
    schedule = ClaimingSchedule(
        {
            (sex, year): claim_age_pmf(sex, year, reference=table)
            for year in (2022, 2020)
            for sex in SEXES
        }
    )
    forecast = score.schedule_forecast(schedule, years=(2019, 2023, 2040))
    assert forecast.last_year_used == 2022
    for sex in SEXES:
        for year, nearest in ((2019, 2020), (2023, 2022), (2040, 2022)):
            _close(
                forecast.shares[sex, year],
                score.published_shares(table, sex, nearest),
            )


def test_every_printed_column_of_65_counts(tmp_path):
    """Rows to 2008 also print awards at 65 at or after full retirement."""
    row = _row(A, age65_before_fra=1.0, age65_at_fra=7.0, age65_after_fra=2.0)
    table = _table(tmp_path / "early.json", 2026, {("male", 2003): row})
    shares = score.published_shares(table, "male", 2003)
    assert shares["age65"] == Fraction(1, 8)


def test_year_printed_for_one_sex_only(tmp_path):
    rows = {("male", 2023): _row(B), ("female", 2024): _row(A)}
    outcome = _table(tmp_path / "one_sex.json", 2026, rows)
    forecast = score.schedule_forecast(
        _schedule(_old(tmp_path)), years=(2023, 2024)
    )
    result = score.score_forecast(forecast, outcome, years=(2023, 2024))
    assert [row.state for row in result.rows] == [
        score.SCORED,
        score.YEAR_NOT_PUBLISHED,
        score.YEAR_NOT_PUBLISHED,
        score.SCORED,
    ]


def _trend_table(path):
    rows = {}
    for year, first, conversions, last in (
        (2020, 40.0, 20.0, 40.0),
        (2021, 36.0, 10.0, 54.0),
        (2022, 36.0, 0.0, 64.0),
    ):
        printed = dict.fromkeys(PRINTED, 0.0) | {
            "age62": first,
            "disability_conversion": conversions,
            "age70plus": last,
        }
        for sex in SEXES:
            rows[sex, year] = _row(printed.values())
    return _table(path, 2023, rows)


def test_trend_line_and_its_range(tmp_path):
    forecast = score.trend_forecast(
        _trend_table(tmp_path / "trend.json"),
        fit_years=(2020, 2021, 2022),
        years=(2023, 2025, 2027, 2028),
    )
    assert forecast.rule == score.LINEAR_TREND
    assert forecast.last_year_used == 2022
    for sex in SEXES:
        assert forecast.shares[sex, 2023]["age62"] == Fraction(7, 25)
        assert forecast.shares[sex, 2025]["age62"] == Fraction(7, 50)
        assert forecast.shares[sex, 2027]["age62"] == 0
        assert forecast.shares[sex, 2027]["age70plus"] == 1
        assert (sex, 2028) not in forecast.shares
    assert forecast.refused == {
        (sex, 2028): score.TREND_OUTSIDE_RANGE for sex in SEXES
    }


def test_trend_through_years_with_a_gap(tmp_path):
    """By hand: 28 percent at 2019 2/3, and 57/1300 more each year."""
    percent = {2018: 20.0, 2019: 26.0, 2022: 38.0, 2023: 40.0}
    rows = {
        (sex, year): _row(
            (
                dict.fromkeys(PRINTED, 0.0)
                | {"age62": first, "age70plus": 100 - first}
            ).values()
        )
        for sex in SEXES
        for year, first in percent.items()
    }
    table = _table(tmp_path / "gap.json", 2026, rows)
    for fit_years in ((2018, 2019, 2022), (2022, 2018, 2019)):
        forecast = score.trend_forecast(
            table, fit_years=fit_years, years=(2023,)
        )
        result = score.score_forecast(forecast, table, years=(2023,))
        for row in result.rows:
            assert row.forecast["age62"] == Fraction(277, 650)
            assert row.misplaced == Fraction(17, 650)
            assert row.mean_age_gap == Fraction(-68, 325)


def test_trend_scores_are_exact(tmp_path):
    """A trend's shares are fractions, and so are the numbers they give."""
    rows = {
        (sex, year): _row(B if year == 2023 else A)
        for sex in SEXES
        for year in (2020, 2021, 2022, 2023)
    }
    table = _table(tmp_path / "flat.json", 2026, rows)
    forecast = score.trend_forecast(
        table, fit_years=(2022, 2020, 2021), years=(2023,)
    )
    result = score.score_forecast(forecast, table, years=(2023,))
    assert result.last_year_used == 2022
    assert result.mean_misplaced == Fraction(79, 720)
    assert {row.mean_age_gap for row in result.rows} == {Fraction(-463, 720)}


def test_states_of_a_hand_made_forecast(tmp_path):
    forecast = score.ClaimForecast(
        rule=score.LINEAR_TREND,
        last_year_used=2022,
        shares={},
        refused={
            ("male", 2023): score.TREND_OUTSIDE_RANGE,
            ("male", 2025): score.TREND_OUTSIDE_RANGE,
        },
    )
    outcome = _new(tmp_path)
    result = score.score_forecast(forecast, outcome, years=(2023,))
    assert result.counts == {
        score.TREND_OUTSIDE_RANGE: 1,
        score.NO_FORECAST: 1,
    }
    assert [row.state for row in result.rows] == [
        score.TREND_OUTSIDE_RANGE,
        score.NO_FORECAST,
    ]
    assert result.mean_misplaced is None
    # A year that the outcome lacks comes before the forecast's own reason.
    late = score.score_forecast(forecast, outcome, years=(2025,))
    assert late.counts == {score.YEAR_NOT_PUBLISHED: 2}


# Refusals -----------------------------------------------------------------


def _reason(call, *args, **kwargs):
    with pytest.raises(score.AwardShareScoreError) as caught:
        call(*args, **kwargs)
    return caught.value.reason


def test_forecast_that_saw_the_year_is_refused(tmp_path):
    outcome = _new(tmp_path)
    schedule = _schedule(_old(tmp_path), last_year=2023)
    forecast = score.schedule_forecast(schedule, years=(2023, 2024))
    assert forecast.last_year_used == 2023
    assert (
        _reason(score.score_forecast, forecast, outcome, years=(2024, 2023))
        == score.FORECAST_SAW_THE_YEAR
    )
    later = score.score_forecast(forecast, outcome, years=(2024,))
    assert later.counts == {score.SCORED: 2}


def test_a_forecast_that_saw_each_printed_row(tmp_path):
    """No printed year can be scored; a later one is counted, no more."""
    outcome = _new(tmp_path)
    schedule = _schedule(_old(tmp_path), last_year=outcome.years()[-1])
    forecast = score.schedule_forecast(schedule, years=(2023, 2024, 2025))
    assert forecast.last_year_used == 2024
    for years in ((2023,), (2024,), (2025, 2024)):
        assert (
            _reason(score.score_forecast, forecast, outcome, years=years)
            == score.FORECAST_SAW_THE_YEAR
        )
    later = score.score_forecast(forecast, outcome, years=(2025,))
    assert later.counts == {score.YEAR_NOT_PUBLISHED: 2}
    assert later.mean_misplaced is None


#: None of these is a whole number of a year. Python takes True for 1.
NO_YEARS = [
    None,
    float("nan"),
    float("-inf"),
    pd.NA,
    "2022",
    2022.0,
    2022.5,
    np.float64(2022),
    True,
    np.True_,
]


#: NumPy hands out the 2022 behind the first mask if it is asked for a whole
#: number.  Neither has a hash, so neither can be in the key of a schedule's
#: row.
MASKED_YEARS = [np.ma.array(2022, mask=True), np.ma.masked]


#: The years of :func:`_trend_table`.
FIT = (2020, 2021, 2022)


def _one_line(value):
    return " ".join(repr(value).split())


def _that_used(last_year):
    shares = {(sex, 2023): _shares(*RIGHT) for sex in SEXES}
    return score.ClaimForecast(score.LAST_ROW, last_year, shares)


@pytest.mark.parametrize("last", [*NO_YEARS, *MASKED_YEARS], ids=_one_line)
def test_a_forecast_without_a_known_last_year_is_refused(tmp_path, last):
    """Nobody can say that it didn't see the year to be scored."""
    call = (score.score_forecast, _that_used(last), _new(tmp_path))
    assert _reason(*call, years=(2023,)) == score.BAD_YEARS


@pytest.mark.parametrize(
    "last",
    [2022, np.int64(2022), np.array(2022), np.ma.array(2022, mask=False)],
    ids=_one_line,
)
def test_a_known_last_year_is_scored_and_kept_as_an_int(tmp_path, last):
    outcome = _new(tmp_path)
    result = score.score_forecast(_that_used(last), outcome, years=(2023,))
    assert result.counts == {score.SCORED: 2}
    assert result.last_year_used == 2022
    assert type(result.last_year_used) is int


@pytest.mark.parametrize("year", NO_YEARS, ids=repr)
@pytest.mark.parametrize("beside", [None, 2021], ids=["alone", "beside 2021"])
@pytest.mark.parametrize("sexes", [SEXES, SEXES[:1], SEXES[1:]], ids="/".join)
def test_a_schedule_row_without_a_year_is_refused(year, beside, sexes):
    pmf = {(sex, year): _pmf() for sex in sexes}
    if beside:
        pmf |= {(sex, beside): _pmf() for sex in SEXES}
    assert (
        _reason(score.schedule_forecast, ClaimingSchedule(pmf), years=(2023,))
        == score.BAD_YEARS
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"age67_69": None, "age70plus": 10.0},
        {"disability_conversion": None, "age70plus": 24.0},
        {"age65_before_fra": None, "age70plus": 14.0},
    ],
    ids=["67-69", "conversions", "65"],
)
def test_share_without_a_printed_column_is_refused(tmp_path, changes):
    row = _row(A, **changes)
    assert sum(row["categories"].values()) == 100.0
    table = _table(tmp_path / "missing.json", 2026, {("male", 2023): row})
    assert (
        _reason(score.published_shares, table, "male", 2023)
        == score.SHARE_MISSING
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"age62": 31.0},
        {"age62": 30.6},
        {"age62": 29.4},
        {"age62": -1.0, "age70plus": 35.0},
        {"age62": float("nan")},
        {"age62": float("inf")},
    ],
    ids=["101", "100.6", "99.4", "negative", "nan", "infinite"],
)
def test_bad_table_row_is_refused(tmp_path, changes):
    row = _row(A, **changes)
    table = _table(tmp_path / "bad.json", 2026, {("male", 2023): row})
    assert (
        _reason(score.published_shares, table, "male", 2023)
        == score.BAD_TABLE_ROW
    )


def test_rounded_totals_are_not_refused(tmp_path):
    rows = {
        ("male", 2023): _row(A, age62=30.5),
        ("female", 2023): _row(A, age62=29.5),
    }
    table = _table(tmp_path / "rounded.json", 2026, rows)
    high = score.published_shares(table, "male", 2023)
    low = score.published_shares(table, "female", 2023)
    assert high["age62"] == Fraction(305, 805)
    assert low["age62"] == Fraction(295, 795)


def test_row_that_differs_from_its_categories_is_refused(tmp_path):
    row = _row(A)
    row["categories"]["age66"] = 20.1
    only = _row((0.0,) * 7 + (100.0, 0.0, 0.0))
    table = _table(
        tmp_path / "differs.json",
        2026,
        {("male", 2023): row, ("female", 2023): only},
    )
    for sex in SEXES:
        assert (
            _reason(score.published_shares, table, sex, 2023)
            == score.BAD_TABLE_ROW
        )


def test_conversions_that_differ_from_their_category_are_refused(tmp_path):
    row = _row(A)
    row["categories"]["disability_conversion"] = 20.1
    table = _table(tmp_path / "moved.json", 2026, {("male", 2023): row})
    assert (
        _reason(score.published_shares, table, "male", 2023)
        == score.BAD_TABLE_ROW
    )


def _pmf(**changes):
    values = {str(age): 1 / 9 for age in range(62, 71)} | changes
    return {int(age): value for age, value in values.items()}


@pytest.mark.parametrize(
    "pmf",
    [
        {(sex, 2022): {62: 0.5, 70: 0.5} for sex in SEXES},
        {(sex, 2022): _pmf(**{"71": 0.1}) for sex in SEXES},
        {("male", 2022): _pmf()},
        {("female", 2022): _pmf()},
        {},
        {("male", 2022): _pmf(), ("female", 2021): _pmf()},
        {(sex, 2022): _pmf(**{"62": -0.1}) for sex in SEXES},
        {(sex, 2022): dict.fromkeys(_pmf(), 0.0) for sex in SEXES},
        {(sex, 2022): {} for sex in SEXES},
        {(sex, 2022): _pmf() for sex in SEXES} | {("male", 2021): {62: 1.0}},
    ],
    ids=[
        "ages 62 and 70 only",
        "age 71",
        "no women",
        "no men",
        "no row",
        "different last years",
        "negative",
        "all zero",
        "empty",
        "an earlier bad row",
    ],
)
def test_bad_schedule_is_refused(pmf):
    schedule = ClaimingSchedule(pmf)
    assert (
        _reason(score.schedule_forecast, schedule, years=(2023,))
        == score.BAD_SCHEDULE
    )


@pytest.mark.filterwarnings("ignore:Warning. converting a masked element")
@pytest.mark.parametrize("sex", SEXES)
@pytest.mark.parametrize("year", [2021, 2022], ids=["earlier", "last"])
@pytest.mark.parametrize(
    "share", [np.ma.array(1 / 9, mask=True), np.ma.masked], ids=_one_line
)
def test_a_schedule_with_a_masked_share_is_refused(sex, year, share):
    """NumPy makes it nan in the schedule, with a warning."""
    pmf = {(s, y): _pmf() for s in SEXES for y in (2021, 2022)}
    pmf[sex, year] = _pmf(**{"66": share})
    assert (
        _reason(score.schedule_forecast, ClaimingSchedule(pmf), years=(2023,))
        == score.BAD_SCHEDULE
    )


def test_the_years_to_score_have_to_be_named(tmp_path):
    forecast = score.schedule_forecast(
        _schedule(_old(tmp_path)), years=(2023, 2024, 2025)
    )
    with pytest.raises(TypeError, match="years"):
        score.score_forecast(forecast, _new(tmp_path))


def test_bad_years_are_refused(tmp_path):
    table = _trend_table(tmp_path / "years.json")
    schedule = ClaimingSchedule({(sex, 2022): _pmf() for sex in SEXES})
    forecast = score.schedule_forecast(schedule, years=(2023,))
    three = (2020, 2021, 2022)
    calls = [
        (score.trend_forecast, table, three[1:], (2023,)),
        (score.trend_forecast, table, (2021, 2022, 2022), (2023,)),
        (score.trend_forecast, table, (2019, 2021, 2022), (2023,)),
        (score.trend_forecast, table, three, ()),
        (score.trend_forecast, table, three, (2023, 2023)),
        (score.trend_forecast, table, (*three[1:], 2020.0), (2023,)),
        (score.trend_forecast, table, 2022, (2023,)),
    ]
    for call, reference, fit_years, years in calls:
        assert (
            _reason(call, reference, fit_years=fit_years, years=years)
            == score.BAD_YEARS
        )
    no_years = [(2023, year) for year in NO_YEARS]
    for years in ((), (2023, 2023), (2023.5,), 2023, *no_years):
        for call, args in (
            (score.schedule_forecast, (schedule,)),
            (score.score_forecast, (forecast, table)),
        ):
            assert _reason(call, *args, years=years) == score.BAD_YEARS
    assert _reason(score.published_shares, table, "male", 2023) == (
        score.BAD_YEARS
    )


@pytest.mark.parametrize(
    "years",
    [
        (2023, np.ma.array(2024, mask=True)),
        (np.ma.array(2024, mask=True),),
        (2023, np.ma.masked),
        np.ma.array([2023, 2024], mask=[False, True]),
        np.ma.array(2023, mask=True),
        np.array(2023),
        np.array([[2023, 2024]]),
    ],
    ids=_one_line,
)
@pytest.mark.parametrize("which", ["schedule", "score", "trend"])
def test_masked_years_and_arrays_that_are_no_row_are_refused(
    tmp_path, which, years
):
    schedule = ClaimingSchedule({(sex, 2022): _pmf() for sex in SEXES})
    if which == "schedule":
        call = (score.schedule_forecast, schedule)
    elif which == "score":
        forecast = score.schedule_forecast(schedule, years=(2023, 2024))
        call = (score.score_forecast, forecast, _new(tmp_path))
    else:
        table = _trend_table(tmp_path / "trend.json")
        call = (partial(score.trend_forecast, fit_years=FIT), table)
    assert _reason(*call, years=years) == score.BAD_YEARS


@pytest.mark.parametrize(
    "fit_years",
    [
        (*FIT[:2], np.ma.array(FIT[2], mask=True)),
        np.ma.array(FIT, mask=[False, False, True]),
        np.array(FIT[2]),
    ],
    ids=_one_line,
)
def test_masked_fit_years_are_refused(tmp_path, fit_years):
    table = _trend_table(tmp_path / "trend.json")
    call = (score.trend_forecast, table)
    assert (
        _reason(*call, fit_years=fit_years, years=(2023,)) == score.BAD_YEARS
    )


def test_a_row_of_years_may_be_an_array(tmp_path):
    outcome = _new(tmp_path)
    for years in (np.array([2023, 2024]), np.ma.array([2023, 2024])):
        result = score.score_forecast(_that_used(2022), outcome, years=years)
        assert result.counts == {score.SCORED: 2, score.NO_FORECAST: 2}
        assert {type(row.year) for row in result.rows} == {int}


def test_another_file_is_refused(tmp_path):
    _new(tmp_path)
    assert (
        _reason(score.published_outcome, tmp_path / "new.json")
        == score.FILE_CHANGED
    )


def test_each_published_outcome_is_a_fresh_copy(tmp_path, monkeypatch):
    """Neither another copy nor the loader's own one can change it."""
    cached = _new(tmp_path)
    path = tmp_path / "new.json"
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    monkeypatch.setattr(score, "_OUTCOME_SHA256", digest)
    first, second = score.published_outcome(path), score.published_outcome(
        path
    )
    before = copy.deepcopy(second)
    assert first == second == cached
    for changed in (first, cached):
        changed.row("male", 2023)["raw"]["age62"] = 99.0
        changed.row("male", 2023)["categories"].clear()
        changed.provenance["source"] = "changed"
        assert second == before
        assert score.published_outcome(path) == before


def test_hand_made_forecast_without_a_group_is_refused(tmp_path):
    shares = _shares("3/8", "1/16", "1/16", "1/8", "1/4", "3/40", "1/20")
    outcome = _new(tmp_path)
    for broken in (
        {k: v for k, v in shares.items() if k != "age67_69"},
        shares | {"age67_69": float("nan")},
        shares | {"age67_69": np.float32("nan")},
        shares | {"age67_69": None},
        shares | {"age67_69": pd.NA},
        shares | {"age67_69": pd.NaT},
    ):
        forecast = score.ClaimForecast(
            score.LAST_ROW, 2022, {("male", 2023): broken}
        )
        assert (
            _reason(score.score_forecast, forecast, outcome, years=(2023,))
            == score.SHARE_MISSING
        )


RIGHT = ("3/8", "1/16", "1/16", "1/8", "1/4", "3/40", "1/20")


def _score_hand_made(folder, shares, *, sex="male", year=2023):
    """Score right shares everywhere, but ``shares`` for one sex and year."""
    given = {(s, y): _shares(*RIGHT) for s in SEXES for y in (2023, 2024)}
    forecast = score.ClaimForecast(
        score.LAST_ROW, 2022, given | {(sex, year): shares}
    )
    return score.score_forecast(forecast, _new(folder), years=(2023, 2024))


@pytest.mark.parametrize("sex", SEXES)
@pytest.mark.parametrize(
    ("low", "high"),
    [
        (Fraction(-1, 10**12), Fraction(1, 20)),
        (Fraction(-1, 2), Fraction(1, 2)),
        (Fraction(-1, 2), Fraction(11, 10)),
        (float("-inf"), float("inf")),
        (0.0, float("inf")),
        (0.0, "a tenth"),
        (0.0, True),
    ],
)
def test_a_share_outside_0_to_1_is_refused(tmp_path, sex, low, high):
    """Such shares can still add up to 1, so the sum doesn't show them."""
    shares = _shares(*RIGHT) | {"age63": low, "age70plus": high}
    if isinstance(high, Fraction):
        rest = 1 - sum(shares.values()) + shares["age62"]
        shares["age62"] = rest
        assert sum(shares.values()) == 1
    assert (
        _reason(_score_hand_made, tmp_path, shares, sex=sex)
        == score.BAD_FORECAST
    )


@pytest.mark.parametrize(
    "share",
    [
        np.ma.array(3 / 40, mask=True),
        np.ma.masked,
        np.array(3 / 40),
        np.array([3 / 40]),
        np.array([3 / 40, 3 / 40]),
        np.ma.array([3 / 40, 3 / 40], mask=[True, False]),
    ],
    ids=_one_line,
)
def test_a_share_that_is_an_array_is_refused(tmp_path, share):
    shares = _shares(*RIGHT) | {"age67_69": share}
    assert _reason(_score_hand_made, tmp_path, shares) == score.BAD_FORECAST


@pytest.mark.parametrize("share", ["0.075", "nan", "sNaN"])
def test_a_decimal_is_no_share(tmp_path, share):
    """Not even the right 3/40, so a decimal nan isn't called missing."""
    shares = _shares(*RIGHT) | {"age67_69": Decimal(share)}
    assert _reason(_score_hand_made, tmp_path, shares) == score.BAD_FORECAST


@pytest.mark.parametrize("unit", ["D", "Y", "ns"])
def test_a_span_of_time_is_no_share(tmp_path, unit):
    """NumPy counts it among the whole numbers, so 0 and 1 look right."""
    for one in (0, 1):
        span = np.timedelta64(one, unit)
        assert isinstance(span, Integral)
        shares = dict.fromkeys(score.CLAIM_GROUPS, 0)
        shares |= {"age62": 1 - one, "age67_69": span}
        assert (
            _reason(_score_hand_made, tmp_path, shares) == score.BAD_FORECAST
        )


def test_a_share_may_be_0_or_1(tmp_path):
    for one in (Fraction(1), 1.0, 1, np.float64(1)):
        shares = dict.fromkeys(score.CLAIM_GROUPS, 0) | {"age67_69": one}
        result = _score_hand_made(tmp_path, shares)
        assert result.counts == {score.SCORED: 4}
    for no_number in (True, np.True_, "1"):
        shares["age67_69"] = no_number
        assert (
            _reason(_score_hand_made, tmp_path, shares) == score.BAD_FORECAST
        )


def test_a_schedule_with_one_group_alone_is_scored(tmp_path):
    """Its three ages can add up to a hair above 1 in floats."""
    rng = np.random.default_rng(1)
    total = 0
    while total <= 1:
        pmf = dict.fromkeys(range(62, 71), 0.0)
        pmf |= dict(zip((67, 68, 69), rng.random(3).tolist(), strict=True))
        schedule = ClaimingSchedule({(sex, 2022): pmf for sex in SEXES})
        total = sum(schedule.distribution("male", 2022)[1].tolist()[5:8])
    forecast = score.schedule_forecast(schedule, years=(2023,))
    result = score.score_forecast(forecast, _new(tmp_path), years=(2023,))
    assert result.counts == {score.SCORED: 2}
    assert result.rows[0].forecast["age67_69"] == 1


def test_forecast_in_percent_is_refused_with_its_share(tmp_path):
    percent = {group: 100 * v for group, v in _shares(*RIGHT).items()}
    with pytest.raises(score.AwardShareScoreError) as caught:
        _score_hand_made(tmp_path, percent)
    assert caught.value.reason == score.BAD_FORECAST
    assert "male 2023 has 75/2 for age62" in str(caught.value)


@pytest.mark.parametrize("year", [2023, 2024])
@pytest.mark.parametrize("sex", SEXES)
def test_forecast_with_a_share_left_out_is_refused(tmp_path, sex, year):
    """The share is 0 here; a group that isn't there is SHARE_MISSING."""
    less = _shares(*RIGHT) | {"age67_69": 0}
    with pytest.raises(score.AwardShareScoreError) as caught:
        _score_hand_made(tmp_path, less, sex=sex, year=year)
    assert caught.value.reason == score.BAD_FORECAST
    assert f"{sex} {year} adds up to 0.925" in str(caught.value)


@pytest.mark.parametrize("off", [1e-12, -1e-12])
def test_forecast_off_by_rounding_is_scored(tmp_path, off):
    shares = {group: float(v) for group, v in _shares(*RIGHT).items()}
    shares["age62"] += off
    assert sum(shares.values()) != 1
    result = _score_hand_made(tmp_path, shares)
    assert result.counts == {score.SCORED: 4}
    assert abs(result.rows[0].misplaced - Fraction(79, 720)) < 1e-11


def test_forecast_may_be_off_by_a_billionth_and_no_more(tmp_path):
    shares = _shares(*RIGHT)
    for sign in (1, -1):
        edge = {"age62": shares["age62"] + Fraction(sign, 10**9)}
        result = _score_hand_made(tmp_path, shares | edge)
        assert result.counts == {score.SCORED: 4}
        beyond = {"age62": shares["age62"] + Fraction(sign * 11, 10**10)}
        assert (
            _reason(_score_hand_made, tmp_path, shares | beyond)
            == score.BAD_FORECAST
        )


def test_forecast_that_adds_up_to_one_is_scored(tmp_path):
    result = _score_hand_made(tmp_path, _shares(*RIGHT))
    assert result.counts == {score.SCORED: 4}
    assert result.rows[0].misplaced == Fraction(79, 720)
    assert result.rows[2].misplaced == 0


def _one_group(share, rest):
    """Shares with ``share`` at 62, ``rest`` at 63 and 0 elsewhere."""
    zeros = dict.fromkeys(score.CLAIM_GROUPS, type(share)(0))
    return zeros | {"age62": share, "age63": rest}


@pytest.mark.parametrize(
    ("shares", "total"),
    [
        (dict.fromkeys(score.CLAIM_GROUPS, np.float32(1 / 7)), "1.00000004"),
        (_one_group(np.float32(1), np.float32(5e-8)), "1.00000005"),
        (_one_group(np.float32(1), 5e-8), "1.00000005"),
        (_one_group(np.float16(1), np.float16(1e-4)), "1.0001"),
        (_one_group(np.float16(1), Fraction(1, 10**4)), "1.0001"),
    ],
    ids=["sevenths", "one and a bit", "beside a float", "half", "mixed"],
)
def test_short_floats_cannot_hide_a_wrong_sum(tmp_path, shares, total):
    """Added up in their own precision, these shares give exactly 1."""
    assert sum(shares.values()) == 1
    with pytest.raises(score.AwardShareScoreError) as caught:
        _score_hand_made(tmp_path, shares)
    assert caught.value.reason == score.BAD_FORECAST
    assert f"male 2023 adds up to {total}" in str(caught.value)


@pytest.mark.parametrize("kind", [np.float16, np.float32, np.float64, float])
def test_short_floats_score_like_the_same_long_ones(tmp_path, kind):
    eighths = ("3/8", "1/8", "0", "1/8", "1/4", "1/16", "1/16")
    exact = _score_hand_made(tmp_path, _shares(*eighths)).rows[0]
    shares = {group: kind(v) for group, v in _shares(*eighths).items()}
    row = _score_hand_made(tmp_path, shares).rows[0]
    assert {type(share) for share in row.forecast.values()} == {float}
    _close(row.difference, exact.difference, 1e-15)
    assert abs(row.misplaced - exact.misplaced) < 1e-15
    assert abs(row.mean_age_gap - exact.mean_age_gap) < 1e-13


def test_exact_shares_stay_exact(tmp_path):
    sevenths = dict.fromkeys(score.CLAIM_GROUPS, Fraction(1, 7))
    whole = _one_group(np.int64(1), 0)
    for shares in (sevenths, whole):
        row = _score_hand_made(tmp_path, shares).rows[0]
        assert row.state == score.SCORED
        assert row.forecast == shares
        for share in row.forecast.values():
            assert type(share) is Fraction
            assert type(share.numerator) is int
        assert type(row.misplaced) is type(row.mean_age_gap) is Fraction
        assert sum(row.difference.values()) == 0


@pytest.mark.parametrize("key", [("male", 2023), ("male", 2031)])
@pytest.mark.parametrize(
    "state",
    [
        score.SCORED,
        score.BAD_FORECAST,
        score.YEAR_NOT_PUBLISHED,
        "a reason of my own",
        "",
        None,
        pd.NA,
        [score.NO_FORECAST],
    ],
    ids=repr,
)
def test_a_state_that_is_no_refusal_is_refused(tmp_path, key, state):
    """A row without shares would count as scored, or name a false reason."""
    outcome = _new(tmp_path)
    for reason in (score.TREND_OUTSIDE_RANGE, score.NO_FORECAST):
        right = score.ClaimForecast(score.LAST_ROW, 2022, {}, {key: reason})
        result = score.score_forecast(right, outcome, years=(2023,))
        assert score.SCORED not in result.counts
        assert result.mean_misplaced is None
    wrong = score.ClaimForecast(score.LAST_ROW, 2022, {}, {key: state})
    assert (
        _reason(score.score_forecast, wrong, outcome, years=(2023,))
        == score.BAD_FORECAST
    )


@pytest.mark.parametrize("sex", SEXES)
def test_a_row_with_shares_and_a_refusal_is_refused(tmp_path, sex):
    """One of the two is wrong, and the score can't tell which."""
    shares = {(sex, 2023): _shares(*RIGHT)}
    refused = {(sex, 2023): score.TREND_OUTSIDE_RANGE}
    both = score.ClaimForecast(score.LAST_ROW, 2022, shares, refused)
    assert (
        _reason(score.score_forecast, both, _new(tmp_path), years=(2023,))
        == score.BAD_FORECAST
    )


# Drawn tables ---------------------------------------------------------------

EARLIER, LATER = (2020, 2021, 2022), (2022, 2023, 2024, 2025)


@pytest.fixture(scope="module")
def drawn(tmp_path_factory):
    """200 pairs of tables in tenths, each row adding up to 100."""
    folder = tmp_path_factory.mktemp("drawn")
    rng = np.random.default_rng(20261224)

    def draw(name, edition, years):
        rows = {}
        for sex in SEXES:
            for year in years:
                weights = rng.dirichlet(np.ones(len(PRINTED)))
                tenths = rng.multinomial(1000, weights).tolist()
                rows[sex, year] = _row([value / 10 for value in tenths])
        return _table(folder / f"{name}.json", edition, rows)

    return [
        (draw(f"a{i}", 2023, EARLIER), draw(f"b{i}", 2026, LATER))
        for i in range(200)
    ]


def _copied(source, source_year=None):
    """A forecast that copies a table's published shares."""
    shares = {
        (sex, year): score.published_shares(source, sex, source_year or year)
        for sex in SEXES
        for year in LATER[1:]
    }
    return score.ClaimForecast(score.LAST_ROW, 2022, shares)


def test_drawn_shares_score_zero_against_themselves(drawn):
    for one, two in drawn:
        same = score.score_forecast(_copied(two), two, years=LATER[1:])
        assert same.counts == {score.SCORED: 6}
        assert same.mean_misplaced == 0
        for row in same.rows:
            assert set(row.difference.values()) == {0}
            assert row.misplaced == row.mean_age_gap == 0
            assert sum(row.published.values()) == 1
        other = score.score_forecast(_copied(one, 2022), two, years=LATER[1:])
        for row in other.rows:
            assert sum(row.difference.values()) == 0
            assert 0 < row.misplaced <= 1


def test_drawn_schedules_differ_by_their_last_rows(drawn):
    for one, two in drawn:
        results = [
            score.score_forecast(
                score.schedule_forecast(_schedule(table), years=LATER[1:]),
                two,
                years=LATER[1:],
            )
            for table in (one, two)
        ]
        for first, second in zip(*(r.rows for r in results), strict=True):
            gap_one = score.published_shares(one, first.sex, 2022)
            gap_two = score.published_shares(two, first.sex, 2022)
            for group in score.CLAIM_GROUPS:
                apart = first.difference[group] - second.difference[group]
                expected = gap_one[group] - gap_two[group]
                assert abs(apart - expected) < 1e-12


# Independent computations ---------------------------------------------------


def test_misplaced_equals_the_sum_from_the_claim_tables(drawn):
    def groups(pmf):
        ages = np.array([pmf[age] for age in range(62, 71)])
        return np.array([*ages[:5], ages[5:8].sum(), ages[8]])

    for one, two in drawn:
        before = claim_pmf_from_reference(one)
        after = claim_pmf_from_reference(two)
        other = score.score_forecast(_copied(one, 2022), two, years=LATER[1:])
        for row in other.rows:
            gap = groups(before[row.sex, 2022]) - groups(
                after[row.sex, row.year]
            )
            assert abs(row.misplaced - np.abs(gap).sum() / 2) < 1e-12


def _script():
    """The script that fits a trend by ``np.polyfit``."""
    path = ROOT / "scripts" / "build_claiming_reference.py"
    spec = importlib.util.spec_from_file_location("claiming_script", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_trend_equals_polyfit(drawn):
    predict = _script()._predict_trend
    kept = refused = 0
    for one, _ in drawn:
        forecast = score.trend_forecast(
            one, fit_years=EARLIER, years=LATER[1:]
        )
        for sex in SEXES:
            fit = [score.published_shares(one, sex, y) for y in EARLIER]
            for year in LATER[1:]:
                expected = {
                    group: predict(
                        list(EARLIER), [float(row[group]) for row in fit], year
                    )
                    for group in score.CLAIM_GROUPS
                }
                if all(0 <= share <= 1 for share in expected.values()):
                    kept += 1
                    _close(forecast.shares[sex, year], expected, 1e-9)
                else:
                    refused += 1
                    assert (
                        forecast.refused[sex, year]
                        == score.TREND_OUTSIDE_RANGE
                    )
    assert min(kept, refused) >= 50


# The committed edition ------------------------------------------------------


def test_committed_outcome_is_the_2026_edition():
    outcome = score.published_outcome()
    assert outcome.supplement_year == 2026
    assert outcome.years()[-1] == 2025
