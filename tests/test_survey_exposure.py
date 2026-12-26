"""Deaths and time at risk counted by days. Invented people only."""

from __future__ import annotations

import dataclasses
import datetime

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.engine.steps import AgeSexMortalityModel
from populace_dynamics.survey_exposure import (
    DAYS_PER_YEAR,
    DEAD_YEAR_UNKNOWN,
    NOT_SEEN_AGAIN,
    SurveyExposureError,
    chances,
    exposure,
)

ALL = ((0, 120),)
EVER = range(1900, 2101)
KEY = ("0+", "female")
HAZARD = -np.log(0.95)


def _day(text):
    return pd.Timestamp(text)


def _interviews(rows):
    """Rows of (person, date, next planned, weight)."""
    frame = pd.DataFrame(
        rows, columns=["person_id", "date", "next_planned", "weight"]
    )
    frame["date"] = pd.to_datetime(frame["date"])
    frame["next_planned"] = pd.to_datetime(frame["next_planned"])
    return frame.assign(sex="female", birth_date=_day("1940-04-10"))


def _deaths(rows=()):
    return pd.DataFrame(
        rows, columns=["person_id", "first_year", "last_year"]
    ).astype(
        {"person_id": "int64", "first_year": "Int64", "last_year": "Int64"}
    )


def _count(interviews, deaths=(), years=EVER):
    if not isinstance(interviews, pd.DataFrame):
        interviews = _interviews(interviews)
    if not isinstance(deaths, pd.DataFrame):
        deaths = _deaths(deaths)
    return exposure(interviews, deaths, years=years, dates_source="invented")


def _totals(table):
    return table.cells["deaths"].sum(), table.cells["person_years"].sum()


def _code(call):
    with pytest.raises(SurveyExposureError) as caught:
        call()
    assert isinstance(caught.value, ValueError)
    return caught.value.code


# --------------------------------------------------------------------------
# By hand
# --------------------------------------------------------------------------
def _yearly():
    """1,000 people from 1 July 1990 to 1 July 1991; 50 die."""
    start, end = "1990-07-01", "1991-07-01"
    return (
        [
            (1, start, end, 950.0),
            (1, end, None, 950.0),
            (2, start, end, 25.0),
            (3, start, end, 25.0),
        ],
        [(2, 1990, 1990), (3, 1991, 1991)],
    )


def test_one_year_between_interviews_at_midyear():
    table = _count(*_yearly())
    deaths, time = _totals(table)
    assert deaths == 50
    assert time == pytest.approx(975, rel=1e-3)
    assert chances(table, ALL)[KEY] == pytest.approx(0.05, abs=1e-4)


def test_a_year_at_risk_is_365_and_a_quarter_days():
    table = _count(
        [
            (1, "2001-01-01", "2005-01-01", 1.0),
            (1, "2005-01-01", None, 1.0),
        ]
    )
    assert _totals(table) == (0, pytest.approx(4.0))


def test_two_years_between_interviews():
    start, end = "1990-07-01", "1992-07-01"
    alive = 1_000 * np.exp(-HAZARD * np.array([0.5, 1.5, 2.0]))
    died = -np.diff([1_000, *alive])
    table = _count(
        [
            (1, start, end, alive[-1]),
            (1, end, None, alive[-1]),
            *[(2 + i, start, end, died[i]) for i in range(3)],
        ],
        [(2 + i, 1990 + i, 1990 + i) for i in range(3)],
    )
    deaths, time = _totals(table)
    assert deaths == pytest.approx(97.5)
    assert time == pytest.approx(1_805 + 97.5, rel=2e-3)
    assert deaths / time == pytest.approx(0.05125, abs=1e-4)
    assert chances(table, ALL)[KEY] == pytest.approx(0.05, abs=1e-4)


def test_a_range_of_years_up_to_the_next_round_is_a_death():
    table = _count([(1, "2007-07-01", "2009-07-01", 1.0)], [(1, 2007, 2009)])
    deaths, time = _totals(table)
    assert deaths == 1
    # 731 days, so the middle is noon of 30 June 2008.
    assert time == pytest.approx(365.5 / DAYS_PER_YEAR)
    died = table.cells[table.cells["deaths"] > 0]
    assert died[["age", "year"]].values.tolist() == [[68, 2008]]


def test_a_longer_range_of_years_is_part_of_a_death():
    table = _count([(1, "2007-07-01", "2009-07-01", 1.0)], [(1, 2007, 2012)])
    deaths, time = _totals(table)
    assert deaths == pytest.approx(915 / 2_011)
    assert round(deaths, 3) == 0.455
    want = (915 * 365.5 + (2_011 - 915) * 731) / 2_011 / DAYS_PER_YEAR
    assert time == pytest.approx(want)


@pytest.mark.parametrize(
    ("deaths", "reason"),
    [([(1, None, None)], DEAD_YEAR_UNKNOWN), ([], NOT_SEEN_AGAIN)],
)
def test_an_open_end_is_left_out_and_counted(deaths, reason):
    table = _count([(1, "2007-07-01", "2009-07-01", 3.0)], deaths)
    assert table.cells.empty
    assert set(table.left_out["reason"]) == {reason}
    assert table.left_out["people"].sum() == 1
    assert table.left_out["weight"].sum() == 3.0
    first = table.left_out[table.left_out["people"] > 0].iloc[0]
    assert (first.age, first.sex, first.year) == (67, "female", 2007)
    assert table.left_out["person_years"].sum() == pytest.approx(
        3 * 731 / DAYS_PER_YEAR
    )


def test_people_left_out_do_not_add_up_across_calls():
    """A stretch over New Year counts in the call for either year."""
    rows = [(1, "2019-10-01", "2020-10-01", 3.0)]
    for years, days in (([2019], 92), ([2020], 274), ([2019, 2020], 366)):
        left_out = _count(rows, years=years).left_out
        assert left_out["people"].sum() == 1
        assert left_out["weight"].sum() == 3.0
        # The time does add up.
        assert left_out["person_years"].sum() * DAYS_PER_YEAR == (
            pytest.approx(3 * days)
        )


@pytest.mark.parametrize("dtype", [None, object, "int64"])
def test_nobody_on_record_as_dead_is_an_empty_table(dtype):
    nobody = pd.DataFrame(
        columns=["person_id", "first_year", "last_year"], dtype=dtype
    )
    rows = [
        (1, "2005-07-01", "2007-07-01", 3.0),
        (1, "2007-07-01", "2009-07-01", 3.0),
    ]
    table = _count(rows, nobody)
    assert _totals(table) == (0, pytest.approx(3 * 730 / DAYS_PER_YEAR))
    assert set(table.left_out["reason"]) == {NOT_SEEN_AGAIN}
    assert table.left_out["people"].sum() == 1
    assert table.left_out["weight"].sum() == 3.0
    # The columns are still needed.
    assert _code(lambda: _count(rows, pd.DataFrame())) == "COLUMN_MISSING"


def test_earlier_stretches_of_people_who_drop_out_stay():
    table = _count(
        [
            (1, "2005-07-01", "2007-07-01", 1.0),
            (1, "2007-07-01", "2009-07-01", 1.0),
        ]
    )
    assert _totals(table) == (0, pytest.approx(730 / DAYS_PER_YEAR))
    assert table.left_out["people"].sum() == 1


def test_a_range_of_years_has_one_middle_and_not_one_for_each_year():
    """1 October 2019 to 1 October 2020, dead in 2019 to 2021."""
    table = _count([(1, "2019-10-01", "2020-10-01", 1.0)], [(1, 2019, 2021)])
    deaths, time = _totals(table)
    # 92 days of 2019, 366 of 2020 and 365 of 2021 are possible.
    assert deaths == pytest.approx((92 + 366) / 823)
    # The 366 days of the stretch have their middle after 183 days.
    one_middle = (458 * 183 + 365 * 366) / 823
    # A middle for each year: 46 days, and 92 + 274 / 2 = 229 days.
    by_year = (92 * 46 + 366 * 229 + 365 * 366) / 823
    assert round(one_middle, 1) == 264.2
    assert round(by_year, 1) == 269.3
    assert time * DAYS_PER_YEAR == pytest.approx(one_middle)
    # 183 days after 1 October 2019 is 1 April 2020.
    died = table.cells[table.cells["deaths"] > 0]
    assert died["year"].tolist() == [2020]


def test_a_range_that_begins_before_the_interview_counts_from_it_on():
    """Seen on 1 October 2019, dead in 2018 to 2020: not before it."""
    rows = [(1, "2019-10-01", "2021-10-01", 1.0)]
    table = _count(rows, [(1, 2018, 2020)])
    # 1 October 2019 to 31 December 2020 are 458 days.
    assert _totals(table) == (1, pytest.approx(229 / DAYS_PER_YEAR))
    # The same days are possible with a range from 2019 on.
    again = _count(rows, [(1, 2019, 2020)])
    pd.testing.assert_frame_equal(table.cells, again.cells)


def test_a_death_in_the_interview_year_counts_from_the_interview_on():
    table = _count([(1, "2015-03-01", "2017-03-01", 1.0)], [(1, 2015, 2015)])
    middle = _day("2015-08-01") - _day("2015-03-01")
    assert _totals(table) == (1, pytest.approx(middle.days / DAYS_PER_YEAR))
    assert table.years_after_death == pytest.approx(
        (_day("2017-03-01") - _day("2015-08-01")).days / DAYS_PER_YEAR
    )


def test_a_death_after_the_next_round_is_survival_of_the_stretch():
    table = _count([(1, "2007-07-01", "2009-07-01", 1.0)], [(1, 2010, 2010)])
    assert _totals(table) == (0, pytest.approx(731 / DAYS_PER_YEAR))
    # A round on New Year's Day doesn't reach into its own year.
    table = _count([(1, "2007-01-01", "2009-01-01", 1.0)], [(1, 2009, 2009)])
    assert _totals(table)[0] == 0


def test_somebody_who_skips_a_round_was_alive_until_it():
    table = _count(
        [
            (1, "2005-07-01", "2007-07-01", 1.0),
            (1, "2009-07-01", None, 1.0),
        ]
    )
    assert _totals(table) == (0, pytest.approx(730 / DAYS_PER_YEAR))
    assert table.left_out.empty


def test_pieces_have_one_age_and_one_year():
    table = _count(
        [
            (1, "2007-07-01", "2008-07-01", 2.0),
            (1, "2008-07-01", None, 2.0),
        ]
    )
    want = {(67, 2007): 184, (67, 2008): 100, (68, 2008): 82}
    got = {
        (row.age, row.year): row.person_years * DAYS_PER_YEAR / 2
        for row in table.cells.itertuples()
    }
    assert got == pytest.approx(want)


# --------------------------------------------------------------------------
# Properties
# --------------------------------------------------------------------------
WAVES = (*range(1969, 1998), *range(1999, 2016, 2))


def _lives(schedule, seed=0, people=6_000, dropout=0.0):
    """People with a constant chance of 0.05, and their interviews."""
    rng = np.random.default_rng(seed)
    # A date and not a day of the year: 1 July is day 183 of a leap year.
    month = {"january": 1, "july": 7, "october": 10, "spread": 1}[schedule]
    planned = np.tile(
        np.array([f"{w}-{month:02}-01" for w in WAVES], dtype="datetime64[D]"),
        (people, 1),
    )
    if schedule == "spread":
        planned = planned + rng.integers(59, 330, planned.shape)
    entry = rng.integers(0, len(WAVES) - 5, people)
    life = rng.exponential(DAYS_PER_YEAR / HAZARD, people)
    left = rng.random((people, len(WAVES))) < dropout
    death = planned[np.arange(people), entry] + life.astype(np.int64)
    ids, waves = np.nonzero(
        (np.arange(len(WAVES)) >= entry[:, None])
        & (planned <= death[:, None])
        & ~np.logical_or.accumulate(left, axis=1)
    )
    ends = np.full(len(ids), np.datetime64("NaT", "D"), dtype="datetime64[D]")
    more = waves + 1 < len(WAVES)
    ends[more] = planned[ids[more], waves[more] + 1]
    interviews = pd.DataFrame(
        {
            "person_id": ids,
            "sex": "female",
            "birth_date": (
                np.datetime64("1930-01-01") + rng.integers(0, 9_000, people)
            )[ids].astype("datetime64[s]"),
            "date": planned[ids, waves].astype("datetime64[s]"),
            "weight": rng.choice([1.0, 2.5, 4.0], people)[ids],
            "next_planned": ends.astype("datetime64[s]"),
        }
    )
    year = death.astype("datetime64[Y]").astype(int) + 1970
    dead = np.flatnonzero(year <= 2016)
    deaths = _deaths(list(zip(dead, year[dead], year[dead], strict=True)))
    return interviews, deaths


@pytest.mark.parametrize(
    ("schedule", "day"),
    [("january", "01-01"), ("july", "07-01"), ("october", "10-01")],
)
def test_a_fixed_schedule_has_one_date_in_leap_years_too(schedule, day):
    """Day 182 is 1 July in 1995 and 30 June in 1996."""
    interviews, _ = _lives(schedule, people=300)
    assert {1995, 1996} <= set(interviews["date"].dt.year)
    for column in ("date", "next_planned"):
        dates = interviews[column].dropna()
        assert set(dates.dt.strftime("%m-%d")) == {day}


@pytest.mark.parametrize("schedule", ["january", "july", "october", "spread"])
def test_drawn_lives_give_their_true_chance_back(schedule):
    interviews, deaths = _lives(schedule)
    table = _count(interviews.assign(weight=1.0), deaths)
    died, time = _totals(table)
    assert died > 2_000
    error = np.sqrt(died) / time * 0.95
    assert abs(chances(table, ALL)[KEY] - 0.05) < 4 * error


def test_time_at_risk_and_time_left_out_add_up_to_the_planned_time():
    interviews, deaths = _lives("spread", seed=1, people=800, dropout=0.03)
    # Some deaths become ranges, and some lose their year.
    deaths.loc[::5, "last_year"] += 3
    deaths.loc[::7, ["first_year", "last_year"]] = pd.NA
    table = _count(interviews, deaths)
    assert set(table.left_out["reason"]) == {DEAD_YEAR_UNKNOWN, NOT_SEEN_AGAIN}
    planned = (interviews["next_planned"] - interviews["date"]).dt.days
    want = (planned * interviews["weight"]).sum() / DAYS_PER_YEAR
    got = (
        table.cells["person_years"].sum()
        + table.left_out["person_years"].sum()
        + table.years_after_death
    )
    assert got == pytest.approx(want, rel=1e-12)
    # By hand, without the module's cuts: who was seen again?
    last = interviews.groupby("person_id")["date"].transform("max")
    gone = (interviews["date"] == last) & planned.notna()
    exact = deaths["first_year"].notna()
    dated = interviews["person_id"].isin(deaths["person_id"][exact])
    assert table.left_out["people"].sum() == (gone & ~dated).sum()


def test_the_order_of_the_rows_changes_nothing():
    interviews, deaths = _lives("spread", seed=2, people=300, dropout=0.03)
    table = _count(interviews, deaths)
    again = _count(
        interviews.sample(frac=1, random_state=1),
        deaths.sample(frac=1, random_state=2),
    )
    pd.testing.assert_frame_equal(table.cells, again.cells, check_exact=True)
    pd.testing.assert_frame_equal(
        table.left_out, again.left_out, check_exact=True
    )
    assert table.years_after_death == again.years_after_death


def test_a_death_without_an_interview_changes_nothing():
    rows = [(1, "2019-12-31", "2020-07-01", 1.0)]
    want = _count(rows, _deaths([(1, 2020, 2020)]))
    for other in ((2, 2020, 2020), (2, None, None)):
        got = _count(rows, _deaths([(1, 2020, 2020), other]))
        pd.testing.assert_frame_equal(got.cells, want.cells)
        pd.testing.assert_frame_equal(got.left_out, want.left_out)


def test_cutting_the_years_changes_no_total():
    interviews, deaths = _lives("july", seed=3, people=300, dropout=0.03)
    whole = _count(interviews, deaths)
    parts = [
        _count(interviews, deaths, years=years)
        for years in (range(1960, 1990), range(1990, 2030))
    ]
    joined = pd.concat([part.cells for part in parts])
    joined = joined.sort_values(["age", "sex", "year"], ignore_index=True)
    pd.testing.assert_frame_equal(whole.cells, joined)
    assert whole.years_after_death == pytest.approx(
        sum(part.years_after_death for part in parts)
    )


# --------------------------------------------------------------------------
# An independent check: the likelihood of a constant hazard
# --------------------------------------------------------------------------
def _likeliest_chance(survived, died):
    """Maximize over a grid: ``survived`` holds days, ``died`` pairs."""
    chance = np.linspace(0.03, 0.07, 4_001)
    hazard = -np.log1p(-chance) / DAYS_PER_YEAR
    first, last = np.asarray(died, dtype=float).T
    value = -hazard * np.sum(survived)
    pairs, times = np.unique(
        np.column_stack([first, last]), axis=0, return_counts=True
    )
    for (begin, end), count in zip(pairs, times, strict=True):
        value += count * np.log(
            np.exp(-hazard * begin) - np.exp(-hazard * end)
        )
    return chance[np.argmax(value)]


def test_the_likelihood_agrees_on_the_hand_case():
    want = _likeliest_chance([365] * 950, [(0, 184)] * 25 + [(184, 365)] * 25)
    got = chances(_count(*_yearly()), ALL)[KEY]
    assert got == pytest.approx(want, abs=2e-5)


def test_the_likelihood_agrees_on_drawn_lives():
    interviews, deaths = _lives("october", seed=4, people=2_000)
    got = chances(_count(interviews.assign(weight=1.0), deaths), ALL)[KEY]
    year = dict(zip(deaths["person_id"], deaths["first_year"], strict=True))
    survived, died = [], []
    for pid, rows in interviews.groupby("person_id"):
        rows = rows.sort_values("date")
        for i, row in enumerate(rows.itertuples()):
            if pd.isna(row.next_planned):
                continue
            length = (row.next_planned - row.date).days
            if i + 1 < len(rows):
                survived.append(length)
                continue
            begin = max((_day(f"{year[pid]}-01-01") - row.date).days, 0)
            end = (_day(f"{year[pid] + 1}-01-01") - row.date).days
            died.append((begin, min(end, length)))
    assert got == pytest.approx(_likeliest_chance(survived, died), abs=5e-5)


# --------------------------------------------------------------------------
# Chances and refusals
# --------------------------------------------------------------------------
def test_chances_feed_the_banded_model():
    interviews, deaths = _lives("july", people=2_000)
    interviews["sex"] = np.where(
        interviews["person_id"] % 2 == 0, "female", "male"
    )
    bands = ((0, 49), (50, 120))
    found = chances(_count(interviews, deaths), bands)
    model = AgeSexMortalityModel(bands=bands, probability=found)
    frame = pd.DataFrame({"age": [30, 80], "sex": ["male", "female"]})
    assert model.probabilities(frame).tolist() == [
        found[("0-49", "male")],
        found[("50+", "female")],
    ]


def test_each_sex_has_the_chance_of_its_own_deaths():
    """A woman dies halfway through 365 days, and a man lives on."""
    start, end = "2007-01-01", "2008-01-01"
    rows = _interviews(
        [(1, start, end, 1.0), (2, start, end, 1.0), (2, end, None, 1.0)]
    ).assign(sex=["female", "male", "male"])
    found = chances(_count(rows, [(1, 2007, 2007)]), ALL)
    # One death in 182.5 days. Both sexes together would give 0.4868.
    assert found == {
        ("0+", "female"): pytest.approx(1 - np.exp(-365.25 / 182.5)),
        ("0+", "male"): 0.0,
    }
    assert found[KEY] == pytest.approx(0.864850, abs=1e-6)


def test_bands_can_come_from_an_iterator_and_cannot_be_empty():
    """Without a band, no chance would come out and nobody would notice."""
    bands = ((0, 66), (67, 120))
    want = {("0-66", "female"), ("67+", "female")}
    table = _count(
        [
            (1, "2006-01-01", "2008-01-01", 1.0),
            (1, "2008-01-01", None, 1.0),
        ]
    )
    assert set(chances(table, iter(bands))) == want
    assert chances(table, iter(bands)) == chances(table, bands)
    for none in ((), iter(())):
        assert _code(lambda none=none: chances(table, none)) == "BANDS_INVALID"


@pytest.mark.parametrize(
    ("man", "years"),
    [
        # Not seen again: he is only among the people left out.
        ([(2, "2007-01-01", "2008-01-01", 1.0)], EVER),
        # Seen once, in the last round: he has no stretch.
        ([(2, "2007-01-01", None, 1.0)], EVER),
        # All his time is weighted with zero.
        (
            [
                (2, "2007-01-01", "2008-01-01", 0.0),
                (2, "2008-01-01", None, 0.0),
            ],
            EVER,
        ),
        # He was seen again, but before the years of the table.
        (
            [
                (2, "2001-01-01", "2002-01-01", 1.0),
                (2, "2002-01-01", None, 1.0),
            ],
            [2007],
        ),
    ],
)
def test_a_sex_without_time_at_risk_is_refused(man, years):
    """The model needs both sexes, so a missing one has to be named."""
    rows = _interviews([(1, "2007-01-01", "2008-01-01", 1.0), *man])
    rows["sex"] = np.where(rows["person_id"] == 1, "female", "male")
    table = _count(rows, [(1, 2007, 2007)], years=years)
    with pytest.raises(SurveyExposureError, match=r"0\+ male") as caught:
        chances(table, ALL)
    assert caught.value.code == "BAND_WITHOUT_TIME"


def test_the_top_band_holds_everybody_above_120():
    """Its label, "85+", has no upper end, and TopBandMortality has none."""
    rows = [
        (1, "2027-07-01", "2029-07-01", 1.0),
        (2, "2027-07-01", "2029-07-01", 1.0),
        (2, "2029-07-01", None, 1.0),
    ]
    old = _interviews(rows).assign(birth_date=_day("1900-04-10"))
    table = _count(old, [(1, 2028, 2028)])
    assert table.cells["age"].min() == 127
    deaths, time = _totals(table)
    found = chances(table, ((85, 120),))[("85+", "female")]
    assert found == pytest.approx(1 - np.exp(-deaths / time))
    # A last band that ends earlier says so in its label, and stays closed.
    assert _code(lambda: chances(table, ((85, 99),))) == "BAND_WITHOUT_TIME"


def test_a_year_or_a_wave_is_not_a_date():
    rows = _interviews([(1, "2007-07-01", "2009-07-01", 1.0)])
    for column in ("date", "next_planned"):
        for bad in (2007, 2007.5, "2007-07-01"):
            frame = rows.drop(columns=column).assign(**{column: bad})
            assert _code(lambda f=frame: _count(f)) == (
                "INTERVIEW_DATES_MISSING"
            )
        dropped = rows.drop(columns=column)
        assert _code(lambda f=dropped: _count(f)) == "INTERVIEW_DATES_MISSING"
    gap = rows.assign(date=pd.NaT)
    assert _code(lambda: _count(gap)) == "INTERVIEW_DATES_MISSING"
    plain = rows.assign(
        date=pd.Series([datetime.date(2007, 7, 1)], dtype=object)
    )
    pd.testing.assert_frame_equal(
        _count(plain).left_out, _count(rows).left_out
    )


@pytest.mark.parametrize("column", ["date", "next_planned", "birth_date"])
def test_a_time_with_a_time_zone_is_refused(column):
    """31 December, 21:00 at UTC-5, is the next year's 1 January in UTC."""
    rows = _interviews(
        [
            (1, "2019-12-31", "2021-12-31", 1.0),
            (1, "2021-12-31", "2023-12-31", 1.0),
        ]
    )
    here = datetime.timezone(datetime.timedelta(hours=-5))
    late = (rows[column] + pd.Timedelta(hours=21)).dt.tz_localize(here)
    mixed = late.astype(object)
    mixed[0] = rows[column].dt.date[0]
    utc = late.dt.tz_convert("UTC")
    for values in (late, late.astype(object), mixed, utc):
        frame = rows.assign(**{column: values})
        assert _code(lambda f=frame: _count(f)) == "TIME_ZONE"


def test_a_column_without_any_next_round_needs_no_type_of_its_own():
    """Everybody was seen in the last round, so no time is at risk."""
    rows = _interviews([(1, "2019-10-01", None, 1.0)])
    for dtype in ("datetime64[ns]", "datetime64[ns, UTC]", object):
        gaps = pd.Series([pd.NaT], dtype=dtype)
        table = _count(rows.assign(next_planned=gaps))
        assert table.cells.empty
        assert table.left_out.empty
        assert table.sexes == ("female",)


def test_a_time_of_day_without_a_time_zone_is_its_day():
    rows = _interviews([(1, "2019-12-31", "2021-12-31", 1.0)])
    late = rows.assign(date=rows["date"] + pd.Timedelta(hours=21))
    table = _count(late, [(1, 2019, 2019)])
    # Half of the only day that is possible.
    assert _totals(table) == (1, pytest.approx(0.5 / DAYS_PER_YEAR))
    # The same holds before 1970: 68 years old on the birthday itself.
    late = _interviews([(1, "2008-04-10", "2010-04-10", 1.0)]).assign(
        birth_date=_day("1940-04-10 21:00"), age=68
    )
    assert _count(late).left_out["age"].min() == 68


def test_an_age_does_not_replace_the_birth_date():
    rows = _interviews([(1, "2007-07-01", "2009-07-01", 1.0)])
    only_age = rows.drop(columns="birth_date").assign(age=67)
    with pytest.raises(SurveyExposureError, match="birth_date") as caught:
        _count(only_age)
    assert caught.value.code == "COLUMN_MISSING"


MISSING = {
    "None": pd.Series([None], dtype=object),
    "NaN": pd.Series([np.nan]),
    "NaN object": pd.Series([np.nan], dtype=object),
    "NA": pd.Series([pd.NA], dtype=object),
    "NA Int64": pd.Series([pd.NA], dtype="Int64"),
    "NaT": pd.Series([pd.NaT], dtype=object),
    "NaT dates": pd.Series([pd.NaT], dtype="datetime64[ns]"),
    "NaT lengths": pd.Series([pd.NaT], dtype="timedelta64[ns]"),
    "category": pd.Series([None], dtype="category"),
}


@pytest.mark.parametrize("missing", MISSING.values(), ids=MISSING)
@pytest.mark.parametrize("column", ["first_year", "last_year"])
def test_half_a_range_of_death_years_is_refused(missing, column):
    """A missing date became a number, and half a range a death."""
    rows = [(1, "2019-12-31", "2020-07-01", 1.0)]
    whole = _deaths([(1, 2020, 2020)])
    assert _totals(_count(rows, whole))[0] == 1
    for dtype in ("int64", object):
        half = whole.astype({"first_year": dtype, "last_year": dtype})
        half = half.assign(**{column: missing})
        assert _code(lambda half=half: _count(rows, half)) == "VALUE_INVALID"


@pytest.mark.parametrize("missing", MISSING.values(), ids=MISSING)
def test_two_missing_years_are_an_unknown_year_of_death(missing):
    for last in (missing, MISSING["NA"]):
        deaths = pd.DataFrame(
            {"person_id": [1], "first_year": missing, "last_year": last}
        )
        table = _count([(1, "2019-12-31", "2020-07-01", 1.0)], deaths)
        assert table.cells.empty
        assert set(table.left_out["reason"]) == {DEAD_YEAR_UNKNOWN}
        assert table.left_out["people"].sum() == 1
        assert table.left_out["person_years"].sum() == pytest.approx(
            183 / DAYS_PER_YEAR
        )


# numpy converts a date to a number, a length of 2020 ns to 2020, and a
# complex number to its real part.
NO_NUMBERS = [np.datetime64("2020-06-01", "ns"), np.timedelta64(2020, "ns")]
NO_NUMBERS += [np.complex128(2020 + 1j)]


@pytest.mark.parametrize(
    "bad",
    [True, 2020.5, np.inf, "later", "nan", _day("2020-06-01"), *NO_NUMBERS],
    ids=repr,
)
def test_a_year_of_death_is_a_whole_number(bad):
    rows = [(1, "2019-12-31", "2020-07-01", 1.0)]
    deaths = _deaths([(1, 2020, 2020)])
    for column in ("first_year", "last_year"):
        for dtype in (object, None):
            wrong = deaths.assign(**{column: pd.Series([bad], dtype=dtype)})
            assert _code(lambda d=wrong: _count(rows, d)) == "VALUE_INVALID"


def test_a_year_of_death_can_have_any_type_of_number():
    rows = [
        (1, "2007-07-01", "2009-07-01", 1.0),
        (2, "2007-07-01", "2009-07-01", 1.0),
    ]
    deaths = _deaths([(1, 2007, 2008), (2, 2009, 2009)])
    want = _count(rows, deaths)
    for dtype in ("float64", object, str, pd.CategoricalDtype([2009, 2007])):
        first = deaths["first_year"].astype("int64").astype(dtype)
        got = _count(rows, deaths.assign(first_year=first))
        pd.testing.assert_frame_equal(got.cells, want.cells)


@pytest.mark.parametrize("missing", MISSING.values(), ids=MISSING)
def test_a_missing_age_is_refused_whatever_its_type(missing):
    rows = _interviews([(1, "2007-07-01", "2009-07-01", 1.0)])
    refused = _code(lambda: _count(rows.assign(age=missing)))
    assert refused == "AGE_MISMATCH"
    # Also beside an age that is there.
    two = _interviews(
        [
            (1, "2007-07-01", "2009-07-01", 1.0),
            (2, "2007-07-01", "2009-07-01", 1.0),
        ]
    )
    ages = pd.Series([67, missing[0]], dtype=object)
    assert _code(lambda: _count(two.assign(age=ages))) == "AGE_MISMATCH"


def test_an_age_that_fits_can_have_any_type_of_number():
    rows = _interviews([(1, "2007-07-01", "2009-07-01", 1.0)])
    want = _count(rows).left_out
    for dtype in ("int64", "Int64", "float64", object, "category"):
        ages = pd.Series([67], dtype="int64").astype(dtype)
        got = _count(rows.assign(age=ages)).left_out
        pd.testing.assert_frame_equal(got, want)
    numpys = (np.timedelta64(67, "ns"), np.complex128(67 + 1j))
    for bad in (67.5, True, "old", _day("2007-07-01"), *numpys):
        ages = pd.Series([bad], dtype=object)
        refused = _code(lambda ages=ages: _count(rows.assign(age=ages)))
        assert refused == "AGE_MISMATCH"


@pytest.mark.parametrize(
    "bad",
    [None, pd.NA, pd.NaT, True, np.inf, "heavy", _day("2007-07-01")]
    + NO_NUMBERS,
)
def test_a_weight_is_a_number(bad):
    rows = _interviews([(1, "2007-07-01", "2009-07-01", 1.0)])
    for dtype in (object, None):
        weight = pd.Series([bad], dtype=dtype)
        refused = _code(lambda w=weight: _count(rows.assign(weight=w)))
        assert refused == "VALUE_INVALID"


@pytest.mark.parametrize("bad", [None, pd.NA, np.nan, "2007", 2007.0, True])
def test_the_years_of_the_table_are_whole_numbers(bad):
    good = [(1, "2007-07-01", "2009-07-01", 1.0)]
    for years in ([bad], [2008, bad]):
        refused = _code(lambda years=years: _count(good, years=years))
        assert refused == "YEARS_INVALID"


def _changed(table, **columns):
    return dataclasses.replace(table, cells=table.cells.assign(**columns))


@pytest.mark.parametrize("ordered", [True, False])
def test_chances_read_ages_as_numbers_and_not_by_category(ordered):
    """Somebody can have saved the cells and read them again."""
    table = _count(*_yearly())
    bands = ((0, 49), (50, 50), (51, 120))
    want = chances(table, ((50, 50), (51, 120)))
    ages = table.cells["age"]
    assert set(ages) == {50, 51}
    for order in ([50, 51], [51, 50], [120, 51, 50, 0]):
        made = pd.Categorical(ages, categories=order, ordered=ordered)
        again = _changed(table, age=made)
        assert chances(again, bands[1:]) == want
    assert chances(_changed(table, age=ages.astype(str)), bands[1:]) == want


@pytest.mark.parametrize(
    ("column", "bad"),
    [
        *[("age", bad) for bad in (None, np.nan, pd.NA, "old", True)],
        *[("age", bad) for bad in (50.5, -1)],
        *[("sex", bad) for bad in (None, pd.NA, "male")],
        *[("deaths", bad) for bad in (None, np.nan, pd.NA)],
        *[("person_years", bad) for bad in (None, np.nan, pd.NA)],
    ],
)
def test_chances_refuse_a_cell_that_no_band_would_count(column, bad):
    table = _count(*_yearly())
    values = table.cells[column].astype(object)
    values.iloc[0] = bad
    broken = _changed(table, **{column: values})
    assert _code(lambda: chances(broken, ALL)) == "VALUE_INVALID"


def test_other_refusals_name_their_reason():
    good = [(1, "2007-07-01", "2009-07-01", 1.0)]
    rows = _interviews(good)
    for source in ("", " ", None):
        refused = _code(
            lambda s=source: exposure(
                rows, _deaths(), years=EVER, dates_source=s
            )
        )
        assert refused == "DATES_SOURCE_MISSING"
    for end in ("2007-07-01", "2006-07-01"):
        backwards = [(1, "2007-07-01", end, 1.0)]
        assert _code(lambda b=backwards: _count(b)) == "STRETCH_BACKWARDS"
    assert _code(lambda: _count(good, [(1, 2006, 2006)])) == (
        "DEATH_BEFORE_INTERVIEW"
    )
    assert _code(lambda: _count(good, [(1, 2004, 2006)])) == (
        "DEATH_BEFORE_INTERVIEW"
    )
    assert _code(lambda: _count(good + good)) == "PERSON_TWICE"
    twice = [(1, 2008, 2008), (1, 2009, 2009)]
    assert _code(lambda: _count(good, twice)) == "PERSON_TWICE"
    early = [*good, (1, "2008-07-01", None, 1.0)]
    assert _code(lambda: _count(early)) == "STRETCH_OVERLAPS"
    unplanned = [(1, "2005-07-01", None, 1.0), *good]
    assert _code(lambda: _count(unplanned)) == "INTERVIEW_DATES_MISSING"
    assert _code(lambda: _count(good, [(1, 2009, 2008)])) == "VALUE_INVALID"
    assert _code(lambda: _count(good, [(1, 2009, None)])) == "VALUE_INVALID"
    assert _code(lambda: _count(rows.assign(weight=-1.0))) == "VALUE_INVALID"
    assert _code(lambda: _count(rows.assign(sex=None))) == "VALUE_INVALID"
    assert _code(lambda: _count(rows.assign(age=66))) == "AGE_MISMATCH"
    _count(rows.assign(age=67))
    assert _code(lambda: _count(rows.assign(birth_date=1940))) == (
        "BIRTH_DATE_MISSING"
    )
    assert _code(lambda: _count(rows.drop(columns="sex"))) == "COLUMN_MISSING"
    assert _code(lambda: _count(good, years=[])) == "YEARS_INVALID"


def test_a_band_without_time_at_risk_has_no_chance():
    table = _count(*_yearly())
    refused = _code(lambda: chances(table, ((0, 40), (41, 120))))
    assert refused == "BAND_WITHOUT_TIME"
    empty = _count([(1, "2007-07-01", "2009-07-01", 1.0)])
    assert _code(lambda: chances(empty, ALL)) == "BAND_WITHOUT_TIME"
    overlap = ((0, 60), (60, 120))
    assert _code(lambda: chances(table, overlap)) == "BANDS_INVALID"
