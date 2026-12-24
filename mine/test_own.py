"""A second reader's tests, worked out from the description alone."""

import math
import os
import random

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.harness.career_change_score import (
    CareerSet,
    CareersNotComparable,
    ScoreSettings,
    score_career_changes,
)

COLUMNS = ["person_id", "year", "age", "sex", "earnings", "weight"]
CLASSES = (
    "start_unknown end_missing end_unknown neither stopped started both"
).split()
NAMES = (
    "stay start growth_mean growth_sd persistence rank_persistence"
).split()
NAN = math.nan
LN2 = math.log(2)


def table(rows, concept="labor income", name="s"):
    return CareerSet(name, concept, pd.DataFrame(rows, columns=COLUMNS))


def go(ref, cand, years, horizon, bands, least, index):
    settings = ScoreSettings(years, horizon, bands, least)
    return score_career_changes(ref, cand, settings, index)


def line(result, measure, low, sex):
    c = result.cells
    c = c[(c.measure == measure) & (c.band_low == low) & (c.sex == sex)]
    assert len(c) == 1
    return c.iloc[0]


def held(result, side, low, sex):
    c = result.counts
    c = c[(c.set == side) & (c.sex == sex)]
    c = c[c.band_low.isna()] if low is None else c[c.band_low == low]
    return {
        r["class"]: (int(r["rows"]), float(r["weight"]))
        for _, r in c.iterrows()
    }


# 1. Two worked cases of the description ------------------------------------


def women(f):
    n = NAN
    return [
        ("A", 2010, 34, "female", 20000, 1),
        ("A", 2012, 36, "female", 44000, 1),
        ("B", 2010, 34, "female", 40000, 1),
        ("B", 2012, 36, "female", 44000, 1),
        ("C", 2010, 34, "female", 10000, 2),
        ("C", 2012, 36, "female", 0, 9),
        ("D", 2010, 34, "female", 0, 1),
        ("D", 2012, 36, "female", 11000, 1),
        ("E", 2010, 34, "female", 0, 3),
        ("E", 2012, 36, "female", 0, 3),
        ("F", 2010, 34, "female", 30000, 1),
        ("F", 2012, 36, "female", f, 1),
        ("G", 2010, 34, "female", 12000, 2),
        ("G", 2013, 37, "female", 50000, 2),
        ("H", 2010, 34, "female", n, 1),
        ("H", 2012, 36, "female", 5000, 1),
    ]


def test_first_case_by_hand():
    got = go(
        table(women(NAN)),
        table(women(33000)),
        (2010,),
        2,
        ((25, 34),),
        1,
        {2010: 100, 2012: 110},
    )
    hand = {
        "stay": (0.5, 0.6),
        "start": (0.25, 0.25),
        "growth_mean": (0.34657359028, 0.23104906019),
        "growth_sd": (0.34657359028, 0.32675271425),
    }
    for name, (a, b) in hand.items():
        found = line(got, name, 25, "female")
        assert found.reference == pytest.approx(a, abs=1e-9)
        assert found.candidate == pytest.approx(b, abs=1e-9)
        assert found.difference == pytest.approx(b - a, abs=1e-9)
    assert line(got, "persistence", 25, "female").refusal_reference == (
        "no_spread"
    )
    assert held(got, "reference", 25, "female") == dict(
        zip(
            CLASSES,
            [(1, 1), (1, 2), (1, 1), (1, 3), (1, 2), (1, 1), (2, 2)],
            strict=True,
        )
    )
    assert held(got, "reference", None, "female") == {
        "outside_bands": (0, 0),
        "other_year": (8, 19),
    }
    assert held(got, "candidate", 25, "female")["both"] == (3, 3)
    assert held(got, "candidate", 25, "female")["end_unknown"] == (0, 0)


def test_second_case_by_hand():
    # Ranks 1 2 3 4 against 2 1 4 3: 1 - 6 * 4 / (4 * 15) = 0.6. The logs
    # stand in even steps of ln 2, so the plain correlation is the same.
    start = [20000, 40000, 80000, 160000]
    end = [40000, 20000, 160000, 80000]

    def men(last):
        return table(
            [(i, 2010, 40, "male", p, 1) for i, p in enumerate(start)]
            + [(i, 2011, 41, "male", p, 1) for i, p in enumerate(last)]
        )

    got = go(
        men(end), men(start), (2010,), 1, ((35, 44),), 1, {2010: 1, 2011: 1}
    )
    for name in ("persistence", "rank_persistence"):
        found = line(got, name, 35, "male")
        assert found.reference == pytest.approx(0.6, abs=1e-12)
        assert found.candidate == pytest.approx(1, abs=1e-12)
        assert found.difference == pytest.approx(0.4, abs=1e-12)


# 2. An ordinary case of my own ---------------------------------------------


def test_two_start_years_in_a_row_with_weights_that_move():
    rows = [
        ("P", 2010, 50, "male", 100, 1),
        ("P", 2011, 51, "male", 400, 3),
        ("P", 2012, 52, "male", 0, 5),
        ("Q", 2010, 50, "male", 0, 2),
        ("Q", 2011, 51, "male", 100, 2),
        ("Q", 2012, 52, "male", 100, 2),
        ("R", 2010, 50, "male", 0, 1),
        ("R", 2011, 51, "male", 0, 1),
        ("R", 2012, 52, "male", None, 1),
        ("S", 2010, 54, "female", 80, 1),
        ("S", 2011, 55, "female", 160, 1),
        ("S", 2012, 56, "female", 640, 1),
    ]
    random.Random(3).shuffle(rows)
    one = table(rows)
    got = go(
        one,
        one,
        (2010, 2011),
        1,
        ((45, 54),),
        1,
        {2010: 1, 2011: 2, 2012: 4},
    )
    hand = {
        "stay": 1 / 2,  # P and Q kept on, 1 + 2, of 3 + P's 3 who stopped
        "start": 2 / 3,
        "growth_mean": -LN2 / 3,  # ln 2 with weight 1, -ln 2 with weight 2
        "growth_sd": LN2 * math.sqrt(8) / 3,
        "persistence": 1,
    }
    for name, value in hand.items():
        found = line(got, name, 45, "male")
        assert found.reference == pytest.approx(value, abs=1e-12), name
        assert found.people_reference == 2
        assert found.difference == 0
    assert line(got, "rank_persistence", 45, "male").refusal_candidate == (
        "too_few_people"
    )
    assert held(got, "reference", 45, "male") == {
        "start_unknown": (0, 0),
        "end_missing": (0, 0),
        "end_unknown": (1, 1),
        "neither": (1, 1),
        "stopped": (1, 3),
        "started": (1, 2),
        "both": (2, 3),
    }
    assert held(got, "candidate", None, "male") == {
        "outside_bands": (0, 0),
        "other_year": (3, 8),
    }
    assert held(got, "candidate", None, "female") == {
        "outside_bands": (1, 1),
        "other_year": (1, 1),
    }
    assert line(got, "growth_mean", 45, "female").reference == 0


# 3. On the line ------------------------------------------------------------


def test_exactly_the_smallest_cell_passes_and_one_fewer_does_not():
    rows = [
        (i, y, 30 + y - 2010, "female", 10 + i * (y - 2009), 1)
        for i in range(5)
        for y in (2010, 2011)
    ]
    index = {2010: 1, 2011: 1}
    for least, reason in ((5, ""), (6, "too_few_people")):
        got = go(
            table(rows), table(rows), (2010,), 1, ((25, 34),), least, index
        )
        for name in ("stay", "growth_sd", "persistence", "rank_persistence"):
            found = line(got, name, 25, "female")
            assert found.refusal_reference == reason
            assert found.people_reference == 5
            assert math.isnan(found.reference) == bool(reason)


def test_three_pairs_of_two_people_have_a_rank_correlation():
    rows = [
        ("U", 2010, 30, "female", 10, 1),
        ("U", 2011, 31, "female", 20, 1),
        ("U", 2012, 32, "female", 40, 1),
        ("V", 2010, 30, "female", 30, 1),
        ("V", 2011, 31, "female", 5, 1),
        ("V", 2012, 32, "female", 0, 1),
    ]
    got = go(
        table(rows),
        table(rows),
        (2010, 2011),
        1,
        ((25, 34),),
        2,
        dict.fromkeys((2010, 2011, 2012), 1),
    )
    # Pairs (10, 20), (20, 40), (30, 5): ranks 1 2 3 against 2 3 1.
    found = line(got, "rank_persistence", 25, "female")
    assert found.refusal_reference == ""
    assert found.people_reference == 2
    assert found.reference == pytest.approx(-0.5, abs=1e-12)


def test_a_year_with_rows_of_unknown_pay_is_covered():
    rows = [
        (1, 2010, 30, "male", 10, 1),
        (1, 2011, 31, "male", NAN, 1),
    ]
    got = go(
        table(rows),
        table(rows),
        (2010,),
        1,
        ((25, 34),),
        1,
        {2010: 1, 2011: 1},
    )
    assert held(got, "reference", 25, "male")["end_unknown"] == (1, 1)
    assert (got.cells.refusal_reference == "too_few_people").all()


def test_too_few_people_comes_before_no_spread():
    rows = [
        (i, y, 30, "male", 10, 1) for i in range(3) for y in (2010, 2011)
    ]
    got = go(
        table(rows),
        table(rows),
        (2010,),
        1,
        ((25, 34),),
        4,
        {2010: 1, 2011: 1},
    )
    for name in ("persistence", "rank_persistence"):
        assert line(got, name, 25, "male").refusal_reference == (
            "too_few_people"
        )


# 4. What has to be refused -------------------------------------------------

GOOD = [(1, 2010, 30, "male", 10, 1), (1, 2011, 31, "male", 20, 1)]


@pytest.mark.parametrize(
    "bad",
    [
        [(None, 2012, 30, "male", 10, 1)],
        [(NAN, 2012, 30, "male", 10, 1)],
        [(1, 2011, 31, "male", 20, 1)],
        [(1, 2012, 32, "female", 20, 1)],
        [(2, 2012, 32, "Male", 20, 1)],
        [(2, 2012, 32, "male", -0.01, 1)],
        [(2, 2012, 32.5, "male", 1, 1)],
        [(2, 2012, 32, "male", 1, NAN)],
    ],
)
def test_malformed_rows(bad):
    with pytest.raises(ValueError) as caught:
        table(GOOD + bad)
    assert type(caught.value) is ValueError


def test_an_index_value_in_a_year_that_is_not_needed_is_checked_too():
    for value in (0, NAN, math.inf, -3):
        with pytest.raises(ValueError) as caught:
            go(
                table(GOOD),
                table(GOOD),
                (2010,),
                1,
                ((25, 34),),
                1,
                {2010: 1, 2011: 1, 1990: value},
            )
        assert type(caught.value) is ValueError


def test_the_three_names():
    index = {2010: 1, 2011: 1}
    other = table(GOOD, concept="covered earnings")
    cases = [
        ("concept_differs", other, (2010,), index),
        ("years_not_covered", table(GOOD), (2011,), {2011: 1, 2012: 1}),
        ("years_not_covered", table(GOOD), (2009, 2010), {2009: 1, **index}),
        ("index_year_missing", table(GOOD), (2010,), {2010: 1}),
    ]
    for reason, cand, years, levels in cases:
        with pytest.raises(CareersNotComparable) as caught:
            go(table(GOOD), cand, years, 1, ((25, 34),), 1, levels)
        assert caught.value.reason == reason
        assert caught.value.details


# 5. A second way to the same numbers, over drawn inputs --------------------


def spelled_out(rows, years, horizon, bands, least, index):
    """Everything by loops and sums, without NumPy or pandas."""
    at = {(r[0], r[1]): r for r in rows}
    counts, pairs = {}, {}
    for low, high in bands:
        for sex in ("female", "male"):
            for name in CLASSES:
                counts[low, high, sex, name] = [0, 0.0]
            pairs[low, sex] = []
    for sex in ("female", "male"):
        for name in ("outside_bands", "other_year"):
            counts[None, None, sex, name] = [0, 0.0]
    for person, year, age, sex, pay, weight in rows:
        band = [b for b in bands if b[0] <= age <= b[1]]
        if year not in years:
            key = (None, None, sex, "other_year")
        elif not band:
            key = (None, None, sex, "outside_bands")
        else:
            end = at.get((person, year + horizon))
            if math.isnan(pay):
                name = "start_unknown"
            elif end is None:
                name = "end_missing"
            elif math.isnan(end[4]):
                name = "end_unknown"
            else:
                name = {
                    (False, False): "neither",
                    (True, False): "stopped",
                    (False, True): "started",
                    (True, True): "both",
                }[pay > 0, end[4] > 0]
            key = (*band[0], sex, name)
            if weight > 0:
                x = y = None
                if name == "both":
                    x = round(math.log(pay / index[year]), 12)
                    y = round(math.log(end[4] / index[year + horizon]), 12)
                pairs[band[0][0], sex].append((person, name, weight, x, y))
        counts[key][0] += 1
        counts[key][1] += weight
    cells = {}
    for (low, sex), found in pairs.items():
        for name in NAMES:
            cells[low, sex, name] = one_measure(found, name, least)
    return counts, cells


def mean(values, weights):
    return math.fsum(
        v * w for v, w in zip(values, weights, strict=True)
    ) / math.fsum(weights)


def correlation(x, y, w):
    mx, my = mean(x, w), mean(y, w)
    xy = mean([(a - mx) * (b - my) for a, b in zip(x, y, strict=True)], w)
    xx = mean([(a - mx) ** 2 for a in x], w)
    yy = mean([(b - my) ** 2 for b in y], w)
    return xy / math.sqrt(xx * yy)


def middle_ranks(values, w):
    return [
        math.fsum(k for u, k in zip(values, w, strict=True) if u < v)
        + math.fsum(k for u, k in zip(values, w, strict=True) if u == v) / 2
        for v in values
    ]


def one_measure(found, name, least):
    use = {"stay": ("both", "stopped"), "start": ("started", "neither")}.get(
        name, ("both",)
    )
    found = [f for f in found if f[1] in use]
    people = len({f[0] for f in found})
    if people < least or (name == "rank_persistence" and len(found) < 3):
        return NAN, people, "too_few_people"
    w = [f[2] for f in found]
    if len(use) == 2:
        top = math.fsum(f[2] for f in found if f[1] == use[0])
        return top / math.fsum(w), people, ""
    x, y = [f[3] for f in found], [f[4] for f in found]
    growth = [b - a for a, b in zip(x, y, strict=True)]
    if name == "growth_mean":
        return mean(growth, w), people, ""
    if name == "growth_sd":
        middle = mean(growth, w)
        return (
            math.sqrt(mean([(g - middle) ** 2 for g in growth], w)),
            people,
            "",
        )
    if len(set(x)) == 1 or len(set(y)) == 1:
        return NAN, people, "no_spread"
    if name == "rank_persistence":
        x, y = middle_ranks(x, w), middle_ranks(y, w)
    return correlation(x, y, w), people, ""


def draw(rng, size):
    rows = []
    for person in range(size):
        sex = rng.choice(("female", "male"))
        born = 2010 - rng.randint(22, 48)
        for year in range(2008, 2016):
            if rng.random() < 0.15:
                continue
            pay = rng.choice(
                (NAN, 0.0, 0.0, 100.0, 200.0, 200.0, rng.uniform(1, 900))
            )
            weight = rng.choice((0.0, 1.0, 2.5, rng.uniform(0.1, 7)))
            rows.append((f"p{person}", year, year - born, sex, pay, weight))
    rng.shuffle(rows)
    return rows


def agree(result, side, truth):
    counts, cells = truth
    mine = result.counts[result.counts["set"] == side]
    seen = {}
    for r in mine.to_dict("records"):
        low = None if pd.isna(r["band_low"]) else int(r["band_low"])
        high = None if pd.isna(r["band_high"]) else int(r["band_high"])
        seen[low, high, r["sex"], r["class"]] = (r["rows"], r["weight"])
    assert seen.keys() == counts.keys() and len(mine) == len(counts)
    for key, (n, w) in counts.items():
        assert seen[key][0] == n, key
        assert seen[key][1] == pytest.approx(w, abs=1e-9), key
    assert len(result.cells) == len(cells)
    for r in result.cells.to_dict("records"):
        value, people, why = cells[r["band_low"], r["sex"], r["measure"]]
        assert r[f"refusal_{side}"] == why, r
        assert r[f"people_{side}"] == people, r
        assert r[side] == pytest.approx(value, abs=1e-9, nan_ok=True), r


def compare(seed):
    rng = random.Random(seed)
    years = tuple(sorted(rng.sample(range(2008, 2013), rng.randint(1, 3))))
    horizon = rng.randint(1, 3)
    bands = rng.choice(
        (((25, 34),), ((22, 29), (30, 30), (35, 50)), ((20, 60),))
    )
    least = rng.randint(1, 6)
    index = {y: rng.choice((1, 1.5, 100.0)) for y in range(2005, 2020)}
    sets = [draw(rng, rng.choice((4, 12, 25))) for _ in "ab"]
    try:
        got = go(*map(table, sets), years, horizon, bands, least, index)
    except CareersNotComparable as stop:
        needed = {*years, *(y + horizon for y in years)}
        assert stop.reason == "years_not_covered"
        assert any(needed - {r[1] for r in rows} for rows in sets)
        return 0, sets
    for side, rows in zip(("reference", "candidate"), sets, strict=True):
        agree(
            got, side, spelled_out(rows, years, horizon, bands, least, index)
        )
    gap = got.cells.candidate - got.cells.reference
    pd.testing.assert_series_equal(
        got.cells.difference, gap, check_names=False
    )
    # Turned round, the gap changes its sign and nothing else.
    back = go(*map(table, sets[::-1]), years, horizon, bands, least, index)
    pd.testing.assert_series_equal(back.cells.difference, -gap, check_names=False)
    return 1, sets


def test_drawn_sets_agree_with_the_loops():
    done = [
        compare(seed)[0] for seed in range(int(os.environ.get("DRAWS", 300)))
    ]
    assert sum(done) > 0.8 * len(done)


# 6. Tables as they come in practice ----------------------------------------


def test_other_column_types_and_a_repeated_row_index_give_the_same_score():
    rng = random.Random(77)
    rows = draw(rng, 40)
    index = dict.fromkeys(range(2008, 2016), 1.0)
    settings = ((2009, 2010), 2, ((25, 40),), 2, index)
    plain = pd.DataFrame(rows, columns=COLUMNS)
    first = go(table(rows), table(rows), *settings)
    other = plain.astype(
        {
            "year": "Int64",
            "age": "Int32",
            "earnings": "Float64",
            "weight": "Float64",
            "sex": "category",
            "person_id": "category",
        }
    )
    other.index = [0] * len(other)
    other["more"] = "left alone"
    second = CareerSet("s", "labor income", other)
    levels = pd.Series(index)
    got = go(second, second, *settings[:4], levels)
    pd.testing.assert_frame_equal(first.cells, got.cells)
    pd.testing.assert_frame_equal(first.counts, got.counts)
    whole = plain.assign(
        person_id=plain["person_id"].str[1:].astype(int),
        year=plain["year"].astype("int16"),
        age=plain["age"].astype("int8"),
    )
    third = CareerSet("s", "labor income", whole)
    got = go(third, third, *settings)
    pd.testing.assert_frame_equal(first.cells, got.cells)
    pd.testing.assert_frame_equal(first.counts, got.counts)


def test_years_and_settings_from_numpy():
    got = score_career_changes(
        table(GOOD),
        table(GOOD),
        ScoreSettings(
            np.array([2010]), np.int64(1), [[25, 34]], np.int32(1)
        ),
        {np.int64(2010): np.float32(1), np.int64(2011): np.int64(2)},
    )
    assert line(got, "growth_mean", 25, "male").reference == pytest.approx(0)
