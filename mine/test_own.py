"""A second reader's own tests, written from the description alone."""

import os
from fractions import Fraction as F

import numpy as np
import pandas as pd
import pytest

from populace_dynamics import labor_alignment as la
from populace_dynamics.open_population.conventions import (
    ConventionSource,
    ConventionStatus,
)
from populace_dynamics.open_population.errors import OpenPopulationError

SOURCE = ConventionSource("an invented baseline", ConventionStatus.INVENTED)
COLUMNS = [
    "person_id",
    "stratum",
    "weight",
    "standing",
    "chance",
    "uniform",
    "pay",
]
NAN = float("nan")
# Fewer for a quick look.
TABLES = int(os.environ.get("TABLES", 400))
WORLDS = int(os.environ.get("WORLDS", 60))


def table(*rows):
    return pd.DataFrame(list(rows), columns=COLUMNS)


def people(year, stratum, number, tolerance=0.0, reason=None):
    if number is None:
        return la.PeopleTarget(
            year=year,
            stratum=stratum,
            people=None,
            tolerance=None,
            reason=reason or "not published",
        )
    return la.PeopleTarget(
        year=year,
        stratum=stratum,
        people=number,
        tolerance=tolerance,
        reason=reason,
    )


def pay(year, average, tolerance=1e-6, reason=None):
    if average is None:
        return la.PayTarget(
            year=year,
            average=None,
            tolerance=None,
            reason=reason or "not published",
        )
    return la.PayTarget(
        year=year, average=average, tolerance=tolerance, reason=reason
    )


def targets(numbers=(), averages=(), source=SOURCE):
    return la.LaborTargets(
        people=tuple(numbers), pay=tuple(averages), source=source
    )


def by_person(frame, column):
    return dict(
        zip(
            frame["person_id"].tolist(),
            [None if pd.isna(v) else v for v in frame[column]],
            strict=True,
        )
    )


def refuses(code, call, *args, **kwargs):
    with pytest.raises(OpenPopulationError) as caught:
        call(*args, **kwargs)
    assert caught.value.code == code, str(caught.value)


FIVE = (
    (1, "all", 2.0, "drawn", 0.9, 0.3, 40_000.0),
    (2, "all", 1.0, "drawn", 0.6, 0.7, 20_000.0),
    (3, "all", 3.0, "drawn", 0.5, 0.2, 60_000.0),
    (4, "all", 2.0, "drawn", 0.4, 0.8, 10_000.0),
    (5, "all", 4.0, "drawn", 0.0, 0.5, NAN),
)


# 1. The first worked case, by hand. Differences 0.6, -0.1, 0.3 and -0.4, so
# the order is 1, 3, 2, 4 and the sums are 2, 5, 6 and 8.
@pytest.mark.parametrize(
    ("goal", "workers"),
    [
        (0.0, set()),
        (0.9, set()),
        (1.0, {1}),  # 0 and 2 are as far; one move beats two
        (2.5, {1}),
        (3.5, {1, 3}),  # 2 and 5 are as far; none beats one
        (5.5, {1, 3}),
        (5.75, {1, 2, 3}),
        (6.0, {1, 2, 3}),
        (7.0, {1, 2, 3}),  # 6 and 8 are as far; one beats two
        (8.0, {1, 2, 3, 4}),
    ],
)
def test_first_case_by_hand(goal, workers):
    got = la.align_year(
        table(*FIVE), year=2026, targets=targets([people(2026, "all", goal)])
    )
    after = by_person(got.people, "works_after")
    assert {i for i, w in after.items() if w} == workers
    assert got.factor is None


def test_first_case_scales_after_the_move():
    got = la.align_year(
        table(*FIVE),
        year=2026,
        targets=targets([people(2026, "all", 6.0)], [pay(2026, 49_000.0)]),
    )
    assert got.average_drawn == 52_000.0
    assert got.average_moved == pytest.approx(280_000 / 6, rel=1e-15)
    assert got.factor == pytest.approx(1.05, rel=1e-15)
    assert by_person(got.people, "pay_after") == pytest.approx(
        {1: 42_000.0, 2: 21_000.0, 3: 63_000.0, 4: 0.0, 5: 0.0}
    )
    refuses(
        "TARGET_OUT_OF_REACH",
        la.align_year,
        table(*FIVE),
        year=2026,
        targets=targets([people(2026, "all", 8.5)]),
    )


# 2. The second worked case, by hand, with a law of my own writing.
def three_years(factor_in_state, goals):
    weights = {1: 2.0, 2: 1.0, 3: 3.0, 4: 2.0, 5: 4.0}

    def start():
        return pd.DataFrame(
            {
                "person_id": [1, 2, 3, 4, 5],
                "weight": list(weights.values()),
                "earnings": 0.0,
                "gen_earn_w2": [38_000.0, 18_000.0, 0.0, 0.0, 0.0],
                "gen_earn_w4": 0.0,
            }
        )

    def draw(frame, year):
        out = frame.copy()
        rows = []
        for i, w, had in zip(
            frame["person_id"], frame["weight"], frame["earnings"], strict=True
        ):
            i, w, had = int(i), float(w), float(had)
            if year % 2:
                rows.append((i, "all", w, "fixed", NAN, NAN, had))
            elif year == 2026:
                rows.append((i, "all", w, "drawn", *FIVE[i - 1][4:]))
            else:
                rows.append(
                    (i, "all", w, "drawn", 0.9, 0.5, had)
                    if had > 0
                    else (i, "all", w, "drawn", 0.1, 0.5, 10_000.0)
                )
        if year % 2 == 0:
            earned = [r[6] if r[5] < r[4] else 0.0 for r in rows]
            out["gen_earn_w4"] = frame["gen_earn_w2"].to_numpy(copy=True)
            out["gen_earn_w2"] = earned
            out["earnings"] = earned
        return out, table(*rows)

    return la.run_beside(
        start,
        draw,
        [2026, 2027, 2028],
        targets=goals,
        factor_in_state=factor_in_state,
    )


@pytest.mark.parametrize("factor_in_state", [True, False])
def test_second_case_by_hand(factor_in_state):
    pair = three_years(
        factor_in_state,
        targets(
            [people(2026, "all", 6.0)],
            [pay(2026, 49_000.0), pay(2027, 50_470.0)],
        ),
    )
    first, last = pair.aligned.frames[2026], pair.aligned.frames[2028]
    assert first["gen_earn_w4"].tolist() == [38_000.0, 18_000.0, 0, 0, 0]
    stored = (
        [42_000.0, 21_000.0, 63_000.0, 0, 0]
        if factor_in_state
        else [40_000.0, 20_000.0, 60_000.0, 0, 0]
    )
    for column in ("earnings", "gen_earn_w2"):
        assert first[column].tolist() == pytest.approx(stored)
    assert pair.aligned.results[2027].factor == pytest.approx(
        1.03 if factor_in_state else 1.0815
    )
    # The odd year's factor stays out of the frame.
    assert pair.aligned.frames[2027]["earnings"].tolist() == pytest.approx(
        stored
    )
    assert last["gen_earn_w4"].tolist() == pytest.approx(stored)
    assert last["earnings"].tolist() == pytest.approx(stored)
    margins = pair.aligned.margins.set_index(["margin", "year"])["total"]
    assert margins["covered_pay"].tolist() == pytest.approx(
        [294_000.0, 302_820.0, 294_000.0 if factor_in_state else 280_000.0]
    )
    assert margins["covered_workers"].tolist() == [6.0, 6.0, 6.0]
    moved = {
        name: [r["maximum"] for r in record["per_year_maximum"]]
        for name, record in pair.displacement.items()
    }
    assert moved["covered_pay"] == pytest.approx(
        [34_000.0, 42_820.0, 34_000.0 if factor_in_state else 20_000.0]
    )
    assert moved["covered_workers"] == [1.0, 1.0, 1.0]
    assert pair.corridor_status == "not_available"
    # Without the pay targets' source nothing else changed in the first run.
    alone = three_years(factor_in_state, targets())
    for year in (2026, 2027, 2028):
        pd.testing.assert_frame_equal(
            pair.unaligned.frames[year],
            alone.aligned.frames[year],
            check_exact=True,
        )


# 3. An ordinary case that the description doesn't name.
def ordinary():
    return table(
        (22, "b", 0.0, "drawn", 0.9, 0.1, 5_000.0),
        (14, "a", 7.0, "unknown", NAN, NAN, NAN),
        (11, "a", 2.5, "drawn", 0.3, 0.9, 12_000.0),
        (10, "a", 1.5, "drawn", 0.8, 0.1, 30_000.0),
        (21, "b", 2.0, "drawn", 0.5, 0.5, 9_000.0),
        (13, "a", 2.0, "fixed", NAN, NAN, 0.0),
        (12, "a", 1.0, "fixed", NAN, NAN, 50_000.0),
        (20, "b", 1.0, "drawn", 1.0, 1.0, 8_000.0),
    )


def test_ordinary_case():
    got = la.align_year(
        ordinary(),
        year=2030,
        targets=targets(
            [people(2030, "a", 4.5, 0.4), people(2030, "b", 1.0)],
            [pay(2030, 33_250.0)],
        ),
    )
    assert got.average_drawn == 38_000.0
    assert got.average_moved == pytest.approx(133_000 / 6, rel=1e-15)
    assert got.factor == pytest.approx(1.5, rel=1e-15)
    assert got.average_final == pytest.approx(33_250.0)
    lines = got.lines.set_index("stratum")
    a, b = lines.loc["a"], lines.loc["b"]
    assert (a["target"], a["workers_before"], a["workers_after"]) == (
        4.5,
        2.5,
        5.0,
    )
    assert a["floor"] == 0.5 and not a["within_tolerance"]
    assert (a["people_added"], a["weight_added"]) == (1, 2.5)
    assert (a["people_removed"], a["weight_removed"]) == (0, 0.0)
    assert (a["people_unknown"], a["weight_unknown"]) == (1, 7.0)
    assert a["status"] == "aligned_beside_unknown"
    assert (b["workers_before"], b["workers_after"], b["floor"]) == (0, 1, 0)
    assert b["within_tolerance"] and b["status"] == "aligned"
    assert (b["people_unknown"], b["weight_unknown"]) == (0, 0.0)
    assert by_person(got.people, "works_before") == {
        10: True,
        11: False,
        12: True,
        13: False,
        14: None,
        20: False,  # one isn't below one
        21: False,  # nor is a half below a half
        22: True,
    }
    assert by_person(got.people, "pay_after") == pytest.approx(
        {
            10: 45_000.0,
            11: 18_000.0,
            12: 75_000.0,
            13: 0.0,
            14: None,
            20: 12_000.0,
            21: 0.0,
            22: 7_500.0,
        }
    )
    assert sorted(got.moved["person_id"]) == [11, 20]
    assert len(got.people) == 8


# 4. Values exactly on a line.
def test_targets_on_the_line():
    rows = table(
        *FIVE,
        (6, "all", 3.0, "fixed", NAN, NAN, 30_000.0),
        (7, "all", 5.0, "unknown", NAN, NAN, NAN),
    )

    def go(goal, tolerance=0.0):
        return la.align_year(
            rows,
            year=2026,
            targets=targets([people(2026, "all", goal, tolerance)]),
        )

    low, high = go(3.0), go(11.0)
    assert low.lines["workers_after"].tolist() == [3.0]
    assert sorted(low.moved["person_id"]) == [1, 3]
    assert high.lines["workers_after"].tolist() == [11.0]
    assert sorted(high.moved["person_id"]) == [2, 4]
    for goal in (np.nextafter(3.0, 0.0), np.nextafter(11.0, 12.0)):
        refuses("TARGET_OUT_OF_REACH", go, float(goal))
    assert go(8.5, 0.5).lines["within_tolerance"].tolist() == [True]
    below = float(np.nextafter(0.5, 0.0))
    assert go(8.5, below).lines["within_tolerance"].tolist() == [False]


def test_an_unavailable_target_moves_nobody():
    got = la.align_year(
        table(
            (1, "a", 1.0, "drawn", 0.5, 0.1, 10.0),
            (2, "b", 1.0, "drawn", 0.5, 0.9, 10.0),
        ),
        year=2026,
        targets=targets(
            [people(2026, "a", None), people(2026, "b", 1.0)],
            [pay(2026, None)],
        ),
    )
    lines = got.lines.set_index("stratum")
    assert lines["status"].to_dict() == {"a": "unavailable", "b": "aligned"}
    assert lines.loc["a", "reason"] == "not published"
    assert pd.isna(lines.loc["a", "target"])
    assert pd.isna(lines.loc["a", "floor"])
    assert got.factor is None
    assert by_person(got.people, "pay_after") == {1: 10.0, 2: 10.0}
    none = la.align_year(ordinary(), year=2030, targets=targets())
    assert set(none.lines["status"]) == {"untargeted"}
    assert len(none.moved) == 0


# 5. What has to be refused, and what has not.
ONE = (1, "a", 1.0, "drawn", 0.5, 0.1, 10.0)


@pytest.mark.parametrize(
    "row",
    [
        (1, "a", 1.0, "drawn", 1.1, 0.1, 10.0),
        (1, "a", 1.0, "drawn", -0.1, 0.1, 10.0),
        (1, "a", 1.0, "drawn", 0.5, 1.01, 10.0),
        (1, "a", 1.0, "drawn", 0.5, -0.01, 10.0),
        (1, "a", 1.0, "drawn", NAN, 0.1, 10.0),
        (1, "a", 1.0, "drawn", 0.5, NAN, 10.0),
        (1, "a", 1.0, "drawn", 0.5, 0.1, NAN),
        (1, "a", 1.0, "drawn", 0.5, 0.1, 0.0),
        (1, "a", 1.0, "drawn", 0.0, 0.1, 0.0),
        (1, "a", 1.0, "drawn", 0.5, 0.1, float("inf")),
        (1, "a", 1.0, "fixed", 0.5, NAN, 10.0),
        (1, "a", 1.0, "fixed", NAN, 0.5, 10.0),
        (1, "a", 1.0, "fixed", NAN, NAN, NAN),
        (1, "a", 1.0, "fixed", NAN, NAN, -1.0),
        (1, "a", 1.0, "unknown", NAN, NAN, 0.0),
        (1, "a", 1.0, "unknown", NAN, 0.5, NAN),
        (1, "a", 1.0, "unknown", 0.5, NAN, NAN),
        (1, "a", 1.0, "other", NAN, NAN, NAN),
        (1, "a", -1.0, "drawn", 0.5, 0.1, 10.0),
        (1, "a", NAN, "drawn", 0.5, 0.1, 10.0),
        (1, None, 1.0, "drawn", 0.5, 0.1, 10.0),
        (None, "a", 1.0, "drawn", 0.5, 0.1, 10.0),
        (2, "a", 1.0, "drawn", 0.5, 0.1, 10.0),
    ],
)
def test_tables_that_break_the_rules(row):
    refuses(
        "INVALID_LABOR_INPUT",
        la.align_year,
        table(row, (2, "a", 1.0, "drawn", 0.5, 0.1, 10.0)),
        year=2026,
        targets=targets(),
    )


@pytest.mark.parametrize(
    "make",
    [
        lambda: people(2026, "a", -1.0),
        lambda: people(2026, "a", 1.0, -1.0),
        lambda: people(2026, "a", 1.0, None),
        lambda: people(2026, "a", 1.0, 0.0, "a reason too"),
        lambda: people(2026, "a", NAN),
        lambda: people(2026.5, "a", 1.0),
        lambda: people(2026, "", 1.0),
        lambda: la.PeopleTarget(
            year=2026, stratum="a", people=None, tolerance=None, reason=None
        ),
        lambda: pay(2026, 0.0),
        lambda: pay(2026, 10.0, 0.0),
        lambda: pay(2026, 10.0, None),
        lambda: la.PayTarget(
            year=2026, average=None, tolerance=None, reason=" "
        ),
        lambda: targets([people(2026, "a", 1.0), people(2026, "a", None)]),
        lambda: targets([], [pay(2026, 1.0), pay(2026, 2.0)]),
    ],
)
def test_targets_that_break_the_rules(make):
    refuses("INVALID_LABOR_INPUT", make)


def test_no_defaults():
    for call in (
        lambda: la.PeopleTarget(2026, "a", 1.0, 0.0),
        lambda: la.PayTarget(2026, 1.0, 0.1),
        lambda: la.LaborTargets((), ()),
        lambda: la.write_back(pd.DataFrame(), None),
    ):
        with pytest.raises(TypeError):
            call()


def test_other_refusals_of_a_year():
    two = table(ONE, (2, "b", 1.0, "drawn", 0.5, 0.1, 10.0))
    refuses("CONTROL_SOURCE_UNAVAILABLE", targets, source=None)
    refuses(
        "CONTROL_SOURCE_UNAVAILABLE",
        la.align_year,
        two,
        year=2026,
        targets=targets([people(2026, "a", 1.0)]),
    )
    # A stratum that nobody is in: a known number can't be met but zero can.
    refuses(
        "TARGET_OUT_OF_REACH",
        la.align_year,
        table(ONE),
        year=2026,
        targets=targets([people(2026, "a", 1.0), people(2026, "c", 1.0)]),
    )
    la.align_year(
        table(ONE),
        year=2026,
        targets=targets([people(2026, "a", 1.0), people(2026, "c", 0.0)]),
    )
    # Nobody left to scale.
    refuses(
        "PAY_TARGET_MISSED",
        la.align_year,
        table(ONE),
        year=2026,
        targets=targets([people(2026, "a", 0.0)], [pay(2026, 10.0)]),
    )
    refuses(
        "PAY_TARGET_MISSED",
        la.align_year,
        table((1, "a", 1.0, "unknown", NAN, NAN, NAN)),
        year=2026,
        targets=targets([], [pay(2026, 10.0)]),
    )


FRAME = pd.DataFrame(
    {
        "person_id": [3, 1, 2],
        "weight": [1.0, 2.0, 4.0],
        "earnings": [0.0, 10.0, 0.0],
        "gen_earn_w2": [0.0, 10.0, np.nan],
        "gen_earn_w4": [5.0, 6.0, np.nan],
        "gen_earn_refresh_state": [np.nan, 1.0, np.nan],
        "earnings_domain": pd.array([True, True, None], dtype="object"),
    },
    index=[7, 7, 9],
)


def swap(goal, average=None, year=2026):
    return la.align_year(
        table(
            (1, "a", 2.0, "drawn", 0.5, 0.4, 10.0),
            (2, "a", 4.0, "unknown", NAN, NAN, NAN),
            (3, "a", 1.0, "drawn", 0.4, 0.5, 20.0),
        ),
        year=year,
        targets=targets(
            [people(year, "a", goal)],
            [] if average is None else [pay(year, average)],
        ),
    )


def test_write_back_by_hand():
    kept = FRAME.copy(deep=True)
    got = la.write_back(FRAME, swap(3.0, 20.0), factor_in_state=True)
    pd.testing.assert_frame_equal(FRAME, kept, check_exact=True)
    # The average is 40 / 3, so the factor is 1.5.
    assert got["earnings"].tolist() == pytest.approx([30.0, 15.0, 0.0])
    assert got["gen_earn_w2"].tolist()[:2] == pytest.approx([30.0, 15.0])
    assert np.isnan(got["gen_earn_w2"].tolist()[2])
    assert got["gen_earn_refresh_state"].tolist()[1] == 1.0
    assert np.isnan(got["gen_earn_refresh_state"].tolist()[0])
    pd.testing.assert_series_equal(got["gen_earn_w4"], FRAME["gen_earn_w4"])
    assert list(got.index) == [7, 7, 9]
    assert list(got.columns) == list(FRAME.columns)
    other = la.write_back(FRAME, swap(3.0, 20.0), factor_in_state=False)
    assert other["earnings"].tolist() == [20.0, 10.0, 0.0]
    gone = la.write_back(FRAME, swap(0.0), factor_in_state=False)
    assert gone["earnings"].tolist() == [0.0, 0.0, 0.0]
    assert gone["gen_earn_w2"].tolist()[:2] == [0.0, 0.0]
    assert np.isnan(gone["gen_earn_refresh_state"].tolist()[1])


def test_write_back_refusals():
    def changed(**columns):
        return FRAME.assign(**columns)

    result = swap(3.0, 20.0)
    refuses(
        "YEAR_WITHOUT_DRAW",
        la.write_back,
        FRAME,
        swap(3.0, year=2027),
        factor_in_state=True,
    )
    for frame in (
        changed(person_id=[4, 1, 2]),
        FRAME.iloc[:2],
        pd.concat([FRAME, FRAME.iloc[:1]]),
        changed(weight=[1.0, 2.0, 4.5]),
        changed(earnings=[0.0, 11.0, 0.0]),
        changed(earnings=[1.0, 10.0, 0.0]),
        changed(gen_earn_w2=[0.0, 9.0, np.nan]),
        changed(gen_earn_w2=[np.nan, 10.0, np.nan]),
    ):
        refuses(
            "STATE_DISAGREES",
            la.write_back,
            frame,
            result,
            factor_in_state=True,
        )
    # Someone whose amount doesn't change may hold any other amount.
    la.write_back(
        changed(earnings=[0.0, 11.0, 3.0]), swap(3.0), factor_in_state=False
    )
    for marker in ([False, True, None], [None, True, None]):
        refuses(
            "OUTSIDE_EARNINGS_LAW",
            la.write_back,
            changed(earnings_domain=pd.array(marker, dtype="object")),
            result,
            factor_in_state=True,
        )
    la.write_back(
        FRAME.drop(columns=["earnings_domain", "gen_earn_refresh_state"]),
        result,
        factor_in_state=True,
    )


# 6. The rule itself, against a slow one that tries every number of people.
def slow_choice(rows, goal):
    """Take rows of one stratum; return the IDs that work after moving."""
    base = sum((F(r[2]) for r in rows if r[3] == "fixed" and r[6] > 0), F(0))
    can = [r for r in rows if r[3] == "drawn" and r[4] > 0 and r[2] > 0]
    can.sort(key=lambda r: (-(r[4] - r[5]), r[0]))
    now = {r[0] for r in can if r[5] < r[4]}
    others = {
        r[0]
        for r in rows
        if (r[3] == "fixed" and r[6] > 0)
        or (r[3] == "drawn" and r[2] == 0 and r[5] < r[4])
    }
    if goal is None:
        return now | others
    tries = []
    for k in range(len(can) + 1):
        chosen = {r[0] for r in can[:k]}
        total = base + sum((F(r[2]) for r in can[:k]), F(0))
        tries.append(
            (abs(total - F(goal)), len(chosen ^ now), total > F(goal), k)
        )
    best = min(tries)[3]
    return {r[0] for r in can[:best]} | others


def drawn_rows(rng):
    rows = []
    for i in rng.permutation(int(rng.integers(3, 14))) + 1:
        i = int(i)
        label = "ab"[int(rng.integers(2))]
        weight = float(rng.choice([0.0, 0.5, 1.0, 1.0, 2.0, 3.0, 0.1]))
        kind = rng.choice(["drawn", "drawn", "drawn", "fixed", "unknown"])
        if kind == "drawn":
            chance = float(rng.choice([0.0, 0.25, 0.5, 0.75, 1.0]))
            uniform = float(rng.choice([0.0, 0.25, 0.5, 0.75, 1.0]))
            amount = float(rng.integers(1, 90_000))
            rows.append((i, label, weight, "drawn", chance, uniform, amount))
        elif kind == "fixed":
            amount = float(rng.choice([0.0, 25_000.0]))
            rows.append((i, label, weight, "fixed", NAN, NAN, amount))
        else:
            rows.append((i, label, weight, "unknown", NAN, NAN, NAN))
    return rows


def test_against_a_slow_rule():
    rng = np.random.default_rng(7_312)
    moved = scaled = 0
    for _ in range(TABLES):
        rows = drawn_rows(rng)
        goals = {}
        for label in sorted({r[1] for r in rows}):
            mine = [r for r in rows if r[1] == label]
            low = sum(
                (F(r[2]) for r in mine if r[3] == "fixed" and r[6] > 0), F(0)
            )
            high = low + sum(
                (F(r[2]) for r in mine if r[3] == "drawn" and r[4] > 0), F(0)
            )
            goal = float(low) + float(high - low) * float(
                rng.choice([0, 0.25, 0.5, 0.6, 1])
            )
            goals[label] = goal if low <= F(goal) <= high else None
        if not any(g is not None for g in goals.values()):
            continue
        wanted = set()
        for label, goal in goals.items():
            wanted |= slow_choice([r for r in rows if r[1] == label], goal)
        amount = {r[0]: r[6] for r in rows}
        weight = {r[0]: r[2] for r in rows}
        heads = sum((F(weight[i]) for i in wanted), F(0))
        average = [pay(2040, 30_000.0, 1e-6)] if heads > 0 else []
        got = la.align_year(
            table(*rows),
            year=2040,
            targets=targets(
                [people(2040, k, g) for k, g in goals.items()], average
            ),
        )
        works = by_person(got.people, "works_after")
        assert {i for i, w in works.items() if w} == wanted
        unknown = {r[0] for r in rows if r[3] == "unknown"}
        assert {i for i, w in works.items() if w is None} == unknown
        before = by_person(got.people, "works_before")
        assert set(got.moved["person_id"]) == {
            i for i in works if works[i] != before[i]
        }
        moved += len(got.moved)
        if average:
            total = sum((F(weight[i]) * F(amount[i]) for i in wanted), F(0))
            assert got.factor == pytest.approx(
                float(30_000 * heads / total), rel=1e-12
            )
            final = by_person(got.people, "pay_after")
            for i in wanted:
                assert final[i] == pytest.approx(amount[i] * got.factor)
            scaled += 1
    assert moved > TABLES / 2 and scaled > TABLES / 2


# 7. Whole runs, against a slow one on plain dictionaries.
def world(seed):
    rng = np.random.default_rng(seed)
    count = int(rng.integers(4, 9))
    ids = [int(i) for i in rng.permutation(50)[:count] + 1]
    return {
        "ids": ids,
        "weight": {i: float(rng.integers(1, 5)) for i in ids},
        "label": {i: "ab"[int(rng.integers(2))] for i in ids},
        "first": {i: float(rng.choice([0.0, 9_000.0])) for i in ids},
        "unknown": {i for i in ids if rng.random() < 0.15},
        "uniform": {
            (i, y): float(rng.integers(0, 9)) / 8
            for i in ids
            for y in range(2026, 2033)
        },
        "wage": {
            (i, y): float(rng.integers(5, 60)) * 1_000
            for i in ids
            for y in range(2026, 2033)
        },
    }


def rows_of(w, state, year):
    rows = []
    for i in w["ids"]:
        head = (i, w["label"][i], w["weight"][i])
        if i in w["unknown"]:
            rows.append((*head, "unknown", NAN, NAN, NAN))
        elif year % 2:
            rows.append((*head, "fixed", NAN, NAN, state[i][0]))
        else:
            had = state[i][0] > 0
            rows.append(
                (
                    *head,
                    "drawn",
                    0.75 if had else 0.375,
                    w["uniform"][i, year],
                    0.5 * state[i][0] + w["wage"][i, year],
                )
            )
    return rows


def slow_run(w, years, goals, averages, factor_in_state):
    """Return, by year, the states and each stratum's workers and pay."""
    state = {i: (w["first"][i], w["first"][i], 0.0) for i in w["ids"]}
    out = {}
    for year in years:
        rows = rows_of(w, state, year)
        works = set()
        for label in "ab":
            works |= slow_choice(
                [r for r in rows if r[1] == label], goals.get((year, label))
            )
        amount = {r[0]: r[6] for r in rows if r[0] in works}
        factor = 1.0
        if year in averages and works:
            heads = sum(w["weight"][i] for i in works)
            total = sum(w["weight"][i] * amount[i] for i in works)
            factor = averages[year] * heads / total
        if year % 2 == 0:
            keep = factor if factor_in_state else 1.0
            state = {
                i: (
                    amount.get(i, 0.0) * keep,
                    amount.get(i, 0.0) * keep,
                    state[i][1],
                )
                for i in w["ids"]
            }
        out[year] = (
            state,
            {
                label: (
                    sum(w["weight"][i] for i in works if w["label"][i] == label),
                    sum(
                        w["weight"][i] * amount[i] * factor
                        for i in works
                        if w["label"][i] == label
                    ),
                )
                for label in "ab"
            },
        )
    return out


def test_whole_runs_against_a_slow_one():
    years = range(2026, 2032)
    pushed = 0
    for seed in range(WORLDS):
        w = world(seed)
        rng = np.random.default_rng([seed, 5])
        goals, averages = {}, {}
        labels = sorted(set(w["label"].values()))
        for year in years:
            if year % 2 == 0 and rng.random() < 0.6:
                for label in labels:
                    most = sum(
                        w["weight"][i]
                        for i in w["ids"]
                        if w["label"][i] == label and i not in w["unknown"]
                    )
                    if rng.random() < 0.8:
                        goals[year, label] = float(
                            rng.integers(0, int(2 * most) + 1) / 2
                        )
                    else:
                        goals[year, label] = None
        factor_in_state = bool(seed % 2)
        # A pay target only where somebody works in the slow run.
        for year in years:
            trial = slow_run(w, years, goals, averages, factor_in_state)
            if (
                sum(n for n, _ in trial[year][1].values()) > 0
                and rng.random() < 0.6
            ):
                averages[year] = float(rng.integers(20, 90)) * 1_000

        def start(w=w):
            return pd.DataFrame(
                {
                    "person_id": w["ids"],
                    "weight": [w["weight"][i] for i in w["ids"]],
                    "earnings": [w["first"][i] for i in w["ids"]],
                    "gen_earn_w2": [w["first"][i] for i in w["ids"]],
                    "gen_earn_w4": 0.0,
                    "gen_earn_refresh_state": np.nan,
                }
            )

        def draw(frame, year, w=w):
            state = {
                int(i): (float(e), 0.0, 0.0)
                for i, e in zip(
                    frame["person_id"], frame["earnings"], strict=True
                )
            }
            rows = rows_of(w, state, year)
            out = frame.copy()
            if year % 2 == 0:
                earned = [
                    r[6] if r[3] == "drawn" and r[5] < r[4] else 0.0
                    for r in rows
                ]
                out["gen_earn_w4"] = frame["gen_earn_w2"].to_numpy(copy=True)
                out["gen_earn_w2"] = earned
                out["earnings"] = earned
                out["gen_earn_refresh_state"] = [
                    1.0 if e > 0 else np.nan for e in earned
                ]
            return out, table(*rows)

        pair = la.run_beside(
            start,
            draw,
            years,
            targets=targets(
                [people(y, k, g) for (y, k), g in goals.items()],
                [pay(y, a) for y, a in averages.items()],
            ),
            factor_in_state=factor_in_state,
        )
        for run, slow in (
            (pair.unaligned, slow_run(w, years, {}, {}, factor_in_state)),
            (
                pair.aligned,
                slow_run(w, years, goals, averages, factor_in_state),
            ),
        ):
            rows = run.margins.set_index(["margin", "year", "stratum"])
            for year in years:
                state, sums = slow[year]
                frame = run.frames[year].set_index("person_id")
                for place, column in enumerate(
                    ("earnings", "gen_earn_w2", "gen_earn_w4")
                ):
                    assert frame[column].to_dict() == pytest.approx(
                        {i: state[i][place] for i in w["ids"]}, rel=1e-9
                    ), (seed, year, column)
                for label in labels:
                    mine = [i for i in w["ids"] if w["label"][i] == label]
                    hidden = any(i in w["unknown"] for i in mine)
                    known = any(i not in w["unknown"] for i in mine)
                    for name, value in zip(
                        ("covered_workers", "covered_pay"),
                        sums[label],
                        strict=True,
                    ):
                        row = rows.loc[(name, year, label)]
                        assert row["available"] == known
                        if known:
                            assert row["total"] == pytest.approx(value)
                            assert row["known_zero"] == (
                                value == 0 and not hidden
                            )
        pushed += len(goals)
    assert pushed > WORLDS


# 8. Two runs side by side: what isn't a fair comparison.
def simple(start_frames, table_of, years, goals, factor_in_state=False):
    """Run with a law that hands out ``table_of(run, year)`` as it stands."""
    calls = {"start": 0}

    def start():
        calls["start"] += 1
        return start_frames[min(calls["start"], len(start_frames)) - 1].copy()

    def draw(frame, year):
        run = calls["start"] - 1
        rows = table_of(run, year)
        out = frame.copy()
        earned = [
            0.0
            if r[3] == "unknown"
            or (r[3] == "drawn" and not r[5] < r[4])
            else r[6]
            for r in rows
        ]
        if year % 2 == 0:
            out["gen_earn_w4"] = frame["gen_earn_w2"].to_numpy(copy=True)
            out["gen_earn_w2"] = earned
        out["earnings"] = earned
        return out, table(*rows)

    return la.run_beside(
        start, draw, years, targets=goals, factor_in_state=factor_in_state
    )


def begin(earned=0.0):
    return pd.DataFrame(
        {
            "person_id": [1, 2],
            "weight": [1.0, 1.0],
            "earnings": earned,
            "gen_earn_w2": earned,
            "gen_earn_w4": 0.0,
        }
    )


def pair_rows(uniform=0.1, amount=10.0, label="b"):
    return [
        (1, "a", 1.0, "drawn", 0.5, uniform, amount),
        (2, label, 1.0, "drawn", 0.5, 0.9, 20.0),
    ]


def test_runs_that_cannot_be_compared():
    code = "REPLAY_DIFFERS"
    refuses(
        code,
        simple,
        [begin(), begin(1.0)],
        lambda run, year: pair_rows(),
        [2026],
        targets(),
    )
    # The frames differ in a year before the first target.
    refuses(
        code,
        simple,
        [begin()],
        lambda run, year: (
            [
                (1, "a", 1.0, "fixed", NAN, NAN, 10.0 + run),
                (2, "b", 1.0, "fixed", NAN, NAN, 0.0),
            ]
            if year % 2
            else pair_rows()
        ),
        [2026, 2027, 2028],
        targets([people(2028, "a", 0.0), people(2028, "b", 0.0)]),
    )
    # One person has two uniforms, on the same side of the chance.
    refuses(
        code,
        simple,
        [begin()],
        lambda run, year: pair_rows(uniform=0.1 + 0.1 * run),
        [2026],
        targets([people(2026, "a", 0.0), people(2026, "b", 0.0)]),
    )


def test_a_stratum_that_one_run_lacks():
    """After the first target, one person's stratum differs between runs."""

    def table_of(run, year):
        return pair_rows(label="c" if run and year == 2028 else "b")

    pair = simple(
        [begin()],
        lambda run, year: (
            [
                (1, "a", 1.0, "fixed", NAN, NAN, 10.0),
                (2, "b", 1.0, "unknown", NAN, NAN, NAN),
            ]
            if year == 2027
            else table_of(run, year)
        ),
        [2026, 2027, 2028],
        targets([people(2026, "a", 1.0), people(2026, "b", 1.0)]),
    )
    keys = ["margin", "year", "stratum"]
    plain = pair.unaligned.margins.set_index(keys)
    moved = pair.aligned.margins.set_index(keys)
    assert sorted(plain.index) == sorted(moved.index)
    row = plain.loc[("covered_workers", 2028, "c")]
    assert row["available"] and row["known_zero"] and row["total"] == 0
    row = moved.loc[("covered_pay", 2028, "b")]
    assert row["available"] and row["known_zero"] and row["total"] == 0
    # In 2027 the only person of "b" is unknown in both runs.
    assert not plain.loc[("covered_pay", 2027, "b"), "available"]
    # Unknown in one run only: no fair comparison.
    refuses(
        "REPLAY_DIFFERS",
        simple,
        [begin()],
        lambda run, year: (
            [
                (1, "a", 1.0, "fixed", NAN, NAN, 10.0),
                (2, "b", 1.0, "unknown", NAN, NAN, NAN)
                if run
                else (2, "b", 1.0, "fixed", NAN, NAN, 20.0),
            ]
            if year == 2027
            else pair_rows()
        ),
        [2026, 2027],
        targets([people(2026, "a", 1.0), people(2026, "b", 1.0)]),
    )


def test_years_and_targets_that_do_not_fit():
    for years in ([2026, 2028], [2027, 2026], [], [2026, 2026]):
        refuses(
            "INVALID_LABOR_INPUT",
            simple,
            [begin()],
            lambda run, year: pair_rows(),
            years,
            targets(),
        )
    refuses(
        "INVALID_LABOR_INPUT",
        simple,
        [begin()],
        lambda run, year: pair_rows(),
        [2026],
        targets([people(2028, "a", 0.0)]),
    )
    refuses(
        "INVALID_LABOR_INPUT",
        simple,
        [begin()],
        lambda run, year: pair_rows(),
        [2026],
        targets([], [pay(2025, 10.0)]),
    )
    refuses(
        "YEAR_WITHOUT_DRAW",
        simple,
        [begin()],
        lambda run, year: pair_rows(),
        [2027],
        targets(),
    )

    def odd(run, year):
        return [
            (1, "a", 1.0, "fixed", NAN, NAN, 10.0),
            (2, "b", 1.0, "fixed", NAN, NAN, 0.0),
        ]

    refuses(
        "YEAR_WITHOUT_DRAW",
        simple,
        [begin()],
        odd,
        [2027],
        targets([people(2027, "a", 1.0), people(2027, "b", None)]),
    )
    pair = simple(
        [begin()],
        odd,
        [2027],
        targets(
            [people(2027, "a", None), people(2027, "b", None)],
            [pay(2027, 11.0)],
        ),
    )
    assert pair.aligned.results[2027].factor == pytest.approx(1.1)
    assert pair.aligned.frames[2027]["earnings"].tolist() == [10.0, 0.0]


def test_only_unknown_people():
    pair = simple(
        [begin()],
        lambda run, year: [
            (1, "a", 1.0, "unknown", NAN, NAN, NAN),
            (2, "a", 1.0, "unknown", NAN, NAN, NAN),
        ],
        [2026],
        targets(),
    )
    for run in (pair.unaligned, pair.aligned):
        assert not run.margins["available"].any()
        assert run.margins["total"].isna().all()
        assert not run.margins["known_zero"].any()
        assert run.margins["reason"].notna().all()
    for record in pair.displacement.values():
        assert record["status"] == "not_computed"


# 9. Other column types, the input's safety and the target that changes nothing.
def test_other_column_types_give_the_same_people():
    cells = targets([people(2026, "all", 6.0)], [pay(2026, 49_000.0)])
    plain = table(*FIVE, (7, "all", 5.0, "unknown", NAN, NAN, NAN))
    kept = plain.copy(deep=True)
    first = la.align_year(plain, year=2026, targets=cells)
    pd.testing.assert_frame_equal(plain, kept, check_exact=True)
    for other in (
        plain.convert_dtypes(),
        plain.astype(object).where(plain.notna(), None),
        plain[COLUMNS[::-1]].iloc[::-1],
        plain.astype({"weight": np.float32, "person_id": np.uint8}),
    ):
        got = la.align_year(other, year=np.int64(2026), targets=cells)
        for column in ("works_before", "works_after", "pay_after"):
            assert by_person(got.people, column) == by_person(
                first.people, column
            )
        assert got.factor == first.factor
        assert got.lines.equals(first.lines)
    frame = pd.DataFrame(
        {
            "person_id": [7, 5, 4, 3, 2, 1],
            "weight": [5, 4, 2, 3, 1, 2],
            "earnings": [0, 0, 0, 60_000, 0, 40_000],
            "gen_earn_w2": [None, 0.0, 0.0, 60_000.0, 0.0, 40_000.0],
        }
    )
    for given in (frame, frame.convert_dtypes(), frame.astype(object)):
        got = la.write_back(given, first, factor_in_state=True)
        for column in ("earnings", "gen_earn_w2"):
            assert got[column].tolist()[1:] == pytest.approx(
                [0.0, 0.0, 63_000.0, 21_000.0, 42_000.0]
            )
        assert pd.isna(got["gen_earn_w2"].tolist()[0])


def test_the_drawn_number_as_a_target_moves_nobody():
    rng = np.random.default_rng(99)
    for _ in range(100):
        rows = drawn_rows(rng)
        plain = la.align_year(table(*rows), year=2026, targets=targets())
        # Quarter and tenth weights: take the exact sums, where a float holds
        # them, and skip the few that none does.
        sums = {}
        for r in rows:
            works = (r[3] == "fixed" and r[6] > 0) or (
                r[3] == "drawn" and r[5] < r[4]
            )
            sums[r[1]] = sums.get(r[1], F(0)) + (F(r[2]) if works else 0)
        if any(F(float(s)) != s for s in sums.values()):
            continue
        got = la.align_year(
            table(*rows),
            year=2026,
            targets=targets([people(2026, k, float(s)) for k, s in sums.items()]),
        )
        assert len(got.moved) == 0
        assert (got.lines["floor"] == 0).all()
        assert got.people.equals(plain.people)
