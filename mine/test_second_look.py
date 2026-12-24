"""Second-check tests, written from the brief before reading the module."""

import json
import math
import random
from fractions import Fraction as F
from pathlib import Path

import numpy as np
import pytest

import populace_dynamics.award_share_score as m
from populace_dynamics.claiming import (
    ClaimAgeReference,
    claim_age_pmf,
    load_claim_age_reference,
)
from populace_dynamics.engine.steps import ClaimingSchedule

G = ("age62", "age63", "age64", "age65", "age66", "age67_69", "age70plus")
RAW = (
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
N = None
A = (30.0, 5.0, 5.0, 10.0, N, N, 2.0, 14.0, 4.0, 20.0, 6.0, 4.0)
B = (27.0, 5.0, 6.0, 12.0, N, N, 3.0, 13.0, 4.0, 10.0, 9.0, 11.0)
# Two rows of my own: one in the layout of 1998-2002, one in that of 2021+.
C = (44.3, 7.1, 9.6, N, 12.3, 3.1, N, N, 1.9, 14.8, 4.6, 2.4)
D = (25.5, 6.4, 7.7, 11.2, N, N, 1.5, 13.9, 4.5, 13.6, 7.3, 8.1)


def row(values, **changed):
    raw = dict(zip(RAW, values, strict=True))

    def add(*keys):
        return round(sum(raw[k] for k in keys if raw[k] is not None), 1)

    cats = {
        "age62": raw["age62"] or 0.0,
        "age63": raw["age63"] or 0.0,
        "age64": raw["age64"] or 0.0,
        "age65": add("age65_before_fra", "age65_at_fra", "age65_after_fra"),
        "age66": add("age66_before_fra", "age66_at_fra", "age66_after_fra"),
        "disability_conversion": raw["disability_conversion"] or 0.0,
        "age67_69": raw["age67_69"] or 0.0,
        "age70plus": raw["age70plus"] or 0.0,
    }
    cats.update(changed)
    at = 65 if raw["age65_at_fra"] is not None else 66
    return {
        "number_thousands": 1000,
        "average_age": 65.0,
        "raw": raw,
        "categories": cats,
        "fra_at": {"share": raw[f"age{at}_at_fra"], "at_age": at},
    }


def ref(men, women, edition=2026):
    data = {
        "male": {str(y): r for y, r in men.items()},
        "female": {str(y): r for y, r in women.items()},
    }
    return ClaimAgeReference(
        "ssa_claim_ages.v1", "6.B5.1", edition, RAW, (), {}, {}, {}, data
    )


def pmf(values):
    r = row(values)["categories"]
    band = r["age67_69"] / 3
    mass = {62 + i: r[g] for i, g in enumerate(G[:5])}
    mass |= {67: band, 68: band, 69: band, 70: r["age70plus"]}
    total = sum(mass.values())
    return {a: v / total for a, v in mass.items()}


def sched(men, women):
    out = {("male", y): pmf(v) for y, v in men.items()}
    out |= {("female", y): pmf(v) for y, v in women.items()}
    return ClaimingSchedule(out)


def by(score):
    return {(r.sex, r.year): r for r in score.rows}


def reason(kind, call, *args, **kwargs):
    with pytest.raises(m.AwardShareScoreError) as info:
        call(*args, **kwargs)
    assert info.value.reason == kind, (info.value.reason, str(info.value))
    assert isinstance(info.value, ValueError)


def shares(*parts):
    total = sum(parts)
    return {g: F(p, total) for g, p in zip(G, parts, strict=True)}


# 1. Worked case 1, through files and the model's own functions
def test_worked_case_one_by_hand(tmp_path):
    def write(name, edition, men, women):
        doc = {
            "schema_version": "ssa_claim_ages.v1",
            "table": "6.B5.1",
            "supplement_year": edition,
            "column_schema": {
                "raw_columns": list(RAW),
                "collapsed_categories": [],
            },
            "provenance": {},
            "validation": {},
            "fra_schedule": {},
            "data": {
                "male": {str(y): r for y, r in men.items()},
                "female": {str(y): r for y, r in women.items()},
            },
        }
        path = tmp_path / name
        path.write_text(json.dumps(doc))
        return load_claim_age_reference(path)

    old = write("old_a.json", 2023, {2022: row(A)}, {2022: row(A)})
    new = write(
        "new_a.json",
        2026,
        {2022: row(A), 2023: row(B), 2024: row(B)},
        {2022: row(A), 2023: row(A), 2024: row(A)},
    )
    schedule = ClaimingSchedule(
        {
            (s, 2022): claim_age_pmf(s, 2022, reference=old)
            for s in ("male", "female")
        }
    )
    forecast = m.schedule_forecast(schedule, years=(2023, 2024, 2025))
    assert forecast.rule == m.LAST_ROW == "LAST_ROW"
    assert forecast.last_year_used == 2022
    score = m.score_forecast(forecast, new)
    assert [(r.sex, r.year) for r in score.rows] == [
        (s, y) for s in ("male", "female") for y in (2023, 2024, 2025)
    ]
    man = by(score)["male", 2023]
    # 720ths: 30/80-27/90, 5/80-5/90, 5/80-6/90, 10/80-12/90, 20/80-20/90,
    # 6/80-9/90, 4/80-11/90
    hand = (54, 5, -3, -6, 20, -18, -52)
    assert sum(hand) == 0
    for g, d in zip(G, hand, strict=True):
        assert float(man.difference[g]) == pytest.approx(d / 720, abs=1e-12)
    assert float(man.misplaced) == pytest.approx(79 / 720, abs=1e-12)
    assert float(man.mean_age_gap) == pytest.approx(-463 / 720, abs=1e-12)
    assert dict(man.published) == shares(27, 5, 6, 12, 20, 9, 11)
    assert float(score.mean_misplaced) == pytest.approx(79 / 1440, abs=1e-12)
    states = [r.state for r in score.rows]
    assert states == [m.SCORED, m.SCORED, m.YEAR_NOT_PUBLISHED] * 2
    assert score.counts[m.SCORED] == 4
    assert score.counts[m.YEAR_NOT_PUBLISHED] == 2
    assert sum(score.counts.values()) == 6
    assert score.supplement_year == 2026
    assert score.rule == m.LAST_ROW and score.last_year_used == 2022
    assert set(score.labels) == {
        "REPORT_ONLY",
        "NOT_HELD_OUT",
        "NO_RISK_DENOMINATOR",
    }
    for year in (2025,):
        gone = by(score)["male", year]
        assert gone.published is None and gone.difference is None
        assert gone.misplaced is None and gone.mean_age_gap is None
        assert gone.forecast is None


# 2. Worked case 3
def trend_row(at62, conversions, at70):
    return row((at62, 0.0, 0.0, 0.0, N, N, 0.0, 0.0, 0.0, conversions, 0.0, at70))


def test_worked_trend_by_hand():
    fit = {
        2020: trend_row(40.0, 20.0, 40.0),
        2021: trend_row(36.0, 10.0, 54.0),
        2022: trend_row(36.0, 0.0, 64.0),
    }
    # Shares at 62: 1/2, 2/5, 9/25; mean 21/50, slope (9/25-1/2)/2 = -7/100.
    got = m.trend_forecast(
        ref(fit, fit), fit_years=(2022, 2020, 2021), years=range(2023, 2029)
    )
    assert got.rule == m.LINEAR_TREND == "LINEAR_TREND"
    assert got.last_year_used == 2022
    for sex in ("male", "female"):
        for year in range(2023, 2028):
            want = F(21, 50) - F(7, 100) * (year - 2021)
            assert got.shares[sex, year]["age62"] == want
            assert got.shares[sex, year]["age70plus"] == 1 - want
            assert got.shares[sex, year]["age65"] == 0
            assert sum(got.shares[sex, year].values()) == 1
        assert got.shares[sex, 2027]["age62"] == 0
        assert got.shares[sex, 2027]["age70plus"] == 1
        assert (sex, 2028) not in got.shares
        assert got.refused[sex, 2028] == m.TREND_OUTSIDE_RANGE
    assert len(got.refused) == 2


# 3. Ordinary rows that the brief doesn't name
def test_two_ordinary_rows_by_hand():
    schedule = sched({2021: B, 2022: C}, {2021: A, 2022: D})
    outcome = ref({2023: row(D)}, {2023: row(C)})
    score = m.score_forecast(
        m.schedule_forecast(schedule, years=[2023]), outcome, years=[2023]
    )
    n = 853 * 861
    hand = (163908, 6539, 16975, 37058, -153388, -22663, -48429)
    assert sum(hand) == 0
    for sex, sign in (("male", 1), ("female", -1)):
        r = by(score)[sex, 2023]
        for g, d in zip(G, hand, strict=True):
            assert float(r.difference[g]) == pytest.approx(
                sign * d / n, abs=1e-12
            )
        assert float(r.misplaced) == pytest.approx(224480 / n, abs=1e-12)
        assert float(r.mean_age_gap) == pytest.approx(
            sign * -985299 / n, abs=1e-12
        )
    assert m.published_shares(outcome, "female", 2023) == shares(
        443, 71, 96, 154, 19, 46, 24
    )


def test_schedule_takes_the_nearest_year_and_normalises():
    even = {a: 2.0 for a in range(62, 71)}
    schedule = ClaimingSchedule(
        {("male", 2020): pmf(A), ("male", 2022): even}
        | {("female", 2020): even, ("female", 2022): pmf(B)}
    )
    got = m.schedule_forecast(schedule, years=(2019, 2030))
    assert got.last_year_used == 2022
    assert float(got.shares["male", 2030]["age67_69"]) == pytest.approx(1 / 3)
    assert float(got.shares["male", 2030]["age62"]) == pytest.approx(1 / 9)
    assert float(got.shares["male", 2019]["age62"]) == pytest.approx(3 / 8)
    assert float(got.shares["female", 2030]["age70plus"]) == pytest.approx(
        11 / 90
    )


# 4. On the line
@pytest.mark.parametrize(
    "extra, ok", [(0.5, True), (-0.5, True), (0.6, False), (-0.6, False)]
)
def test_total_half_a_point_away(extra, ok):
    values = (round(30.0 + extra, 1), *A[1:])
    table = ref({2023: row(values)}, {2023: row(A)})
    if ok:
        got = m.published_shares(table, "male", 2023)
        assert sum(got.values()) == 1
        assert got["age62"] == F(str(values[0])) / (80 + F(str(extra)))
    else:
        reason(m.BAD_TABLE_ROW, m.published_shares, table, "male", 2023)


def test_first_year_after_the_last_used_and_years_in_any_order():
    schedule = sched({2022: A}, {2022: A})
    outcome = ref(
        {y: row(A) for y in range(2020, 2025)},
        {y: row(A) for y in range(2020, 2025)},
    )
    years = (2024, 2021, 2022, 2023)
    forecast = m.schedule_forecast(schedule, years=years)
    good = m.score_forecast(forecast, outcome, years=(2024, 2023))
    assert good.counts[m.SCORED] == 4
    for bad in ((2022, 2023), (2024, 2021), (2023, 2022), (2022,)):
        reason(
            m.FORECAST_SAW_THE_YEAR,
            m.score_forecast,
            forecast,
            outcome,
            years=bad,
        )


def test_generators_and_numpy_years():
    fit = {y: trend_row(40.0, 0.0, 60.0) for y in (2020, 2021, 2022)}
    table = ref(fit | {2023: row(A)}, fit | {2023: row(A)})
    got = m.trend_forecast(
        table,
        fit_years=(y for y in np.array([2020, 2021, 2022])),
        years=(y for y in np.array([2023])),
    )
    assert got.last_year_used == 2022
    assert got.shares["male", 2023]["age62"] == F(2, 5)
    score = m.score_forecast(got, table, years=(y for y in np.array([2023])))
    assert score.counts[m.SCORED] == 2
    again = m.schedule_forecast(
        sched({2022: A}, {2022: A}), years=(y for y in (2023,))
    )
    assert set(again.shares) == {("male", 2023), ("female", 2023)}


def test_a_year_printed_for_one_sex_only():
    outcome = ref({2023: row(B)}, {2022: row(A)})
    score = m.score_forecast(
        m.schedule_forecast(sched({2022: A}, {2022: A}), years=(2023,)),
        outcome,
        years=(2023,),
    )
    assert by(score)["male", 2023].state == m.SCORED
    assert by(score)["female", 2023].state == m.YEAR_NOT_PUBLISHED
    outcome = ref({2022: row(B)}, {2023: row(A)})
    score = m.score_forecast(
        m.schedule_forecast(sched({2022: A}, {2022: A}), years=(2023,)),
        outcome,
        years=(2023,),
    )
    assert by(score)["male", 2023].state == m.YEAR_NOT_PUBLISHED
    assert by(score)["female", 2023].state == m.SCORED


def test_states_in_their_order():
    outcome = ref({2023: row(A)}, {2023: row(A)})
    forecast = m.ClaimForecast(
        rule=m.LINEAR_TREND,
        last_year_used=2022,
        shares={("male", 2024): shares(1, 1, 1, 1, 1, 1, 1)},
        refused={
            ("male", 2023): m.TREND_OUTSIDE_RANGE,
            ("female", 2024): m.TREND_OUTSIDE_RANGE,
        },
    )
    score = m.score_forecast(forecast, outcome, years=(2023, 2024))
    assert [r.state for r in score.rows] == [
        m.TREND_OUTSIDE_RANGE,
        m.YEAR_NOT_PUBLISHED,
        m.NO_FORECAST,
        m.YEAR_NOT_PUBLISHED,
    ]
    assert score.mean_misplaced is None
    assert set(score.labels) == {
        "REPORT_ONLY",
        "NOT_HELD_OUT",
        "NO_RISK_DENOMINATOR",
    }


# 5. What has to be refused
def with_raw(values, **changed):
    r = row(values)
    r["raw"].update(changed)
    return r


def test_table_refusals():
    def ask(r):
        return (m.published_shares, ref({2023: r}, {2023: row(A)}), "male", 2023)

    for column in ("age62", "age63", "age64", "age67_69", "age70plus"):
        values = dict(zip(RAW, A, strict=True))
        lost, values[column] = values[column], None
        values["age66_at_fra"] += lost
        reason(m.SHARE_MISSING, *ask(row(tuple(values.values()))))
    values = dict(zip(RAW, A, strict=True))
    values["disability_conversion"], values["age62"] = None, 50.0
    reason(m.SHARE_MISSING, *ask(row(tuple(values.values()))))
    for age, columns in (
        ("age65", ("before", "at", "after")),
        ("age66", ("before", "at", "after")),
    ):
        values = dict(zip(RAW, A, strict=True))
        lost = sum(values[f"{age}_{c}_fra"] or 0 for c in columns)
        values |= {f"{age}_{c}_fra": None for c in columns}
        values["age62"] += lost
        r = row(tuple(values.values())) if age == "age65" else None
        if r is None:
            r = row(A)
            r["raw"] = values
            r["categories"]["age66"] = 0.0
            r["categories"]["age62"] = values["age62"]
        assert r["categories"][age] == 0.0
        reason(m.SHARE_MISSING, *ask(r))
    for bad in (math.nan, math.inf, -math.inf):
        r = with_raw(A, age62=bad)
        r["categories"]["age62"] = bad
        reason(m.BAD_TABLE_ROW, *ask(r))
        r = with_raw(A, disability_conversion=bad)
        r["categories"]["disability_conversion"] = bad
        reason(m.BAD_TABLE_ROW, *ask(r))
    # A negative part hidden in a group that's positive in sum
    r = with_raw(A, age66_before_fra=-2.0, age66_at_fra=18.0)
    reason(m.BAD_TABLE_ROW, *ask(r))
    r = with_raw(A, disability_conversion=-20.0, age62=70.0)
    r["categories"] |= {"disability_conversion": -20.0, "age62": 70.0}
    reason(m.BAD_TABLE_ROW, *ask(r))
    reason(m.BAD_TABLE_ROW, *ask(row(A, age66=20.1)))
    only = (0.0, 0.0, 0.0, 0.0, N, N, 0.0, 0.0, 0.0, 100.0, 0.0, 0.0)
    reason(m.BAD_TABLE_ROW, *ask(row(only)))
    reason(
        m.BAD_YEARS,
        m.published_shares,
        ref({2023: row(A)}, {2023: row(A)}),
        "male",
        2024,
    )


def test_schedule_refusals():
    ok = pmf(A)

    def ask(table):
        return (m.schedule_forecast, ClaimingSchedule(table))

    good = {("male", 2022): ok, ("female", 2022): ok}
    cases = [
        {("male", 2022): ok},
        {("female", 2022): ok},
        {},
        good | {("male", 2021): ok, ("female", 2023): ok},
        good | {("male", 2023): ok},
        good | {("male", 2022): {a: 1.0 for a in range(62, 72)}},
        good | {("male", 2022): {a: 1.0 for a in range(61, 71)}},
        good | {("male", 2022): {62: 0.5, 70: 0.5}},
        good | {("female", 2022): ok | {70: math.nan}},
        good | {("female", 2022): ok | {70: -0.1}},
        good | {("female", 2022): {a: 0.0 for a in range(62, 71)}},
        good | {("female", 2022): {}},
    ]
    for table in cases:
        reason(m.BAD_SCHEDULE, *ask(table), years=(2023,))
    assert m.schedule_forecast(ClaimingSchedule(good), years=(2023,)).shares


def test_year_refusals(tmp_path):
    rows = {y: row(A) for y in range(2018, 2024)}
    table = ref(rows, rows)
    schedule = sched({2022: A}, {2022: A})
    forecast = m.schedule_forecast(schedule, years=(2023,))
    for bad in ((), (2023, 2023), (2024, 2023, 2024)):
        reason(m.BAD_YEARS, m.schedule_forecast, schedule, years=bad)
        reason(m.BAD_YEARS, m.score_forecast, forecast, table, years=bad)
        reason(
            m.BAD_YEARS,
            m.trend_forecast,
            table,
            fit_years=(2020, 2021, 2022),
            years=bad,
        )
    for bad in ((), (2021, 2022), (2020, 2020, 2021), (2016, 2017, 2018)):
        reason(
            m.BAD_YEARS, m.trend_forecast, table, fit_years=bad, years=(2023,)
        )
    fake = tmp_path / "invented.json"
    fake.write_text("{}")
    reason(m.FILE_CHANGED, m.published_outcome, fake)
    reason(m.FILE_CHANGED, m.published_outcome, str(fake))


# 6. For every table
def draw(rng, spread):
    cells = [i for i, v in enumerate(A) if v is not None]
    left = 1000 + rng.randint(-5, 5)
    weights = [rng.random() ** spread for _ in cells]
    whole = sum(weights)
    parts = [int(left * w / whole) for w in weights]
    parts[0] += left - sum(parts)
    values = [None] * 12
    for i, p in zip(cells, parts, strict=True):
        values[i] = p / 10
    return tuple(values)


def test_properties_over_drawn_tables():
    rng = random.Random(20261224)
    for _ in range(300):
        one, two = (draw(rng, rng.choice((0.3, 1, 4))) for _ in range(2))
        table = ref({2023: row(two)}, {2023: row(one)})
        there = m.published_shares(table, "male", 2023)
        here = m.published_shares(table, "female", 2023)
        for values, got in ((two, there), (one, here)):
            raw = dict(zip(RAW, values, strict=True))
            tenths = {k: round((v or 0) * 10) for k, v in raw.items()}
            whole = sum(tenths.values()) - tenths["disability_conversion"]
            assert tuple(got) == G and sum(got.values()) == 1
            assert got["age62"] == F(tenths["age62"], whole)
            assert got["age66"] == F(
                sum(v for k, v in tenths.items() if k.startswith("age66")),
                whole,
            )
        forecast = m.ClaimForecast(
            rule=m.LAST_ROW,
            last_year_used=2022,
            shares={("male", 2023): here, ("female", 2023): there},
            refused={},
        )
        rows = by(m.score_forecast(forecast, table, years=(2023,)))
        man, woman = rows["male", 2023], rows["female", 2023]
        gap = {g: here[g] - there[g] for g in G}
        assert dict(man.difference) == gap
        assert dict(woman.difference) == {g: -v for g, v in gap.items()}
        # The largest difference in probability over any set of groups
        assert man.misplaced == sum(max(v, 0) for v in gap.values())
        assert 0 <= man.misplaced == woman.misplaced <= 1
        ages = (62, 63, 64, 65, 66, 68, 70)
        mean = [
            sum(a * s[g] for a, g in zip(ages, G, strict=True))
            for s in (here, there)
        ]
        assert man.mean_age_gap == mean[0] - mean[1] == -woman.mean_age_gap
        assert abs(man.mean_age_gap) <= 8 * man.misplaced


def test_trend_through_a_straight_line_and_order_of_years():
    rng = random.Random(7)
    for _ in range(100):
        start, step = rng.randint(200, 500), rng.randint(-30, 30)
        years = sorted(rng.sample(range(2000, 2023), rng.randint(3, 6)))
        rows = {
            y: trend_row(
                (start + step * i) / 10, 0.0, (1000 - start - step * i) / 10
            )
            for i, y in zip(range(6), range(2000, 2006))
        }
        years = sorted(rng.sample(sorted(rows), rng.randint(3, 6)))
        ask = [rng.randint(2006, 2030)]
        table = ref(rows, rows)
        got = m.trend_forecast(table, fit_years=years, years=ask)
        turned = m.trend_forecast(table, fit_years=years[::-1], years=ask)
        want = F(start + step * (ask[0] - 2000), 1000)
        key = ("male", ask[0])
        assert got.last_year_used == turned.last_year_used == years[-1]
        if 0 <= want <= 1:
            assert got.shares[key]["age62"] == want
            assert got.shares[key]["age70plus"] == 1 - want
            assert dict(got.shares[key]) == dict(turned.shares[key])
            assert key not in got.refused
        else:
            assert key not in got.shares
            assert got.refused[key] == m.TREND_OUTSIDE_RANGE


def test_the_committed_file_opens():
    got = m.published_outcome()
    assert got.supplement_year == 2026
    assert max(got.years()) == 2025
    assert Path(m.OUTCOME_PATH).name == "ssa_claim_ages_2026supplement.json"
