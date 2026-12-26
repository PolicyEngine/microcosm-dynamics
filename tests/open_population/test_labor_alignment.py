"""Check labor alignment on invented people only."""

from __future__ import annotations

import ast
from collections.abc import Callable
from dataclasses import FrozenInstanceError, replace
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from pandas.testing import assert_frame_equal

from populace_dynamics.engine.loop import PeriodContext
from populace_dynamics.engine.steps import apply_earnings
from populace_dynamics.open_population import labor_alignment as la
from populace_dynamics.open_population.alignment import (
    Target,
    TargetBundle,
    select_units,
)
from populace_dynamics.open_population.conventions import (
    ConventionSource,
    ConventionStatus,
)
from populace_dynamics.open_population.errors import OpenPopulationError

_NAME = la.__name__.rpartition(".")[2]
_SOURCE = ConventionSource("invented baseline", ConventionStatus.INVENTED)
_COLUMNS = [
    "person_id",
    "stratum",
    "weight",
    "standing",
    "chance",
    "uniform",
    "pay",
]
_YEARS = (2026, 2027, 2028)
_FIVE = (
    (1, "all", 2.0, "drawn", 0.9, 0.3, 40_000.0),
    (2, "all", 1.0, "drawn", 0.6, 0.7, 20_000.0),
    (3, "all", 3.0, "drawn", 0.5, 0.2, 60_000.0),
    (4, "all", 2.0, "drawn", 0.4, 0.8, 10_000.0),
    (5, "all", 4.0, "drawn", 0.0, 0.5, None),
)
_SIX = (6, "all", 3.0, "fixed", None, None, 30_000.0)
_SEVEN = (7, "all", 5.0, "unknown", None, None, None)


def _table(*rows):
    return pd.DataFrame(rows, columns=_COLUMNS)


def _people(people, stratum="all", year=2026, tolerance=0.5):
    return la.PeopleTarget(year, stratum, people, tolerance, None)


def _pay(average, year=2026, tolerance=1e-6):
    return la.PayTarget(year, average, tolerance, None)


def _targets(*cells):
    return la.LaborTargets(
        tuple(c for c in cells if type(c) is la.PeopleTarget),
        tuple(c for c in cells if type(c) is la.PayTarget),
        _SOURCE,
    )


def _align(rows, *cells, year=2026):
    return la.align_year(_table(*rows), year=year, targets=_targets(*cells))


def _workers(result, column="works_after"):
    people = result.people
    return people.person_id[people[column].fillna(False)].tolist()


def _refuses(code):
    return pytest.raises(OpenPopulationError, match=f"^{code}: ")


# 1. One year.


def test_people_move_first_and_then_one_factor_scales_pay():
    result = _align(_FIVE, _people(6), _pay(49_000))
    assert result.year == 2026
    assert _workers(result, "works_before") == [1, 3]
    assert _workers(result) == [1, 2, 3]
    assert result.factor == 1.05
    assert result.average_drawn == 52_000
    assert result.average_moved == pytest.approx(280_000 / 6, rel=1e-15)
    assert result.average_final == 49_000
    people = result.people
    assert people.columns.tolist() == [
        *_COLUMNS,
        "works_before",
        "works_after",
        "pay_before",
        "pay_after",
    ]
    assert people.pay_before.tolist() == [40_000, 0, 60_000, 0, 0]
    assert people.pay_after.tolist() == [42_000, 21_000, 63_000, 0, 0]
    assert people.weight.tolist() == [2, 1, 3, 2, 4]
    assert result.moved.to_dict("records") == [
        {"person_id": 2, "weight": 1.0, "direction": "added"}
    ]
    assert result.lines.to_dict("records") == [
        {
            "stratum": "all",
            "target": 6.0,
            "workers_before": 5.0,
            "workers_after": 6.0,
            "floor": 0.0,
            "within_tolerance": True,
            "people_added": 1,
            "weight_added": 1.0,
            "people_removed": 0,
            "weight_removed": 0.0,
            "people_unknown": 0,
            "weight_unknown": 0.0,
            "reason": None,
            "status": "aligned",
        }
    ]


@pytest.mark.parametrize(
    ("target", "workers", "floor"),
    [
        (0, [], 0),
        (1, [1], 1),  # 0 and 2 are equally close: two moves or one
        (2.5, [1], 0.5),
        (3.5, [1, 3], 1.5),  # 2 and 5 are equally close: one or none
        (5, [1, 3], 0),
        (5.5, [1, 3], 0.5),  # 5 and 6 are equally close: none or one
        (6, [1, 2, 3], 0),
        (7, [1, 2, 3], 1),  # 6 and 8 are equally close: one or two
        (8, [1, 2, 3, 4], 0),
    ],
)
def test_people_move_by_chance_minus_uniform(target, workers, floor):
    result = _align(_FIVE, _people(target))
    assert _workers(result) == workers
    line = result.lines.iloc[0]
    assert line.floor == floor
    assert line.within_tolerance == (floor <= 0.5)
    assert result.factor is None
    assert result.average_final == result.average_moved


def test_equal_ranks_go_by_person_id_and_boundary_draws_do_not_work():
    rows = (
        (10, "all", 1.0, "drawn", 0.5, 0.5, 5.0),
        (9, "all", 1.0, "drawn", 0.5, 0.5, 5.0),
        (4, "all", 1.0, "drawn", 0.5, 0.5, 5.0),
        (2, "all", 1.0, "drawn", 1.0, 1.0, 5.0),
        (3, "all", 1.0, "drawn", 1.0, 0.0, 5.0),
    )
    result = _align(rows, _people(3))
    assert _workers(result, "works_before") == [3]
    assert _workers(result) == [2, 3, 4]


def test_nobody_without_weight_or_chance_moves():
    rows = (
        (1, "all", 0.0, "drawn", 0.9, 0.1, 70.0),
        (2, "all", 0.0, "drawn", 0.9, 0.95, 70.0),
        (3, "all", 1.0, "drawn", 0.0, 0.0, 70.0),
        (4, "all", 1.0, "drawn", 0.5, 0.9, 80.0),
    )
    result = _align(rows, _people(1), _pay(100))
    assert _workers(result) == [1, 4]
    assert result.moved.person_id.tolist() == [4]
    assert result.average_drawn is None
    assert result.average_moved == 80
    assert result.people.pay_after.tolist() == [87.5, 0, 0, 100]


def test_weights_are_summed_exactly():
    # Weights of 0.1 and 0.3 are equally far from 0.2, so nobody moves. Added
    # up in floats, 0.1 and 0.2 are more than 0.3, and person 2 would go.
    rows = (
        (1, "all", 0.1, "drawn", 0.9, 0.1, 5.0),
        (2, "all", 0.2, "drawn", 0.9, 0.2, 5.0),
    )
    result = _align(rows, _people(0.2))
    assert _workers(result) == [1, 2]
    assert result.lines.floor[0] == 0.1


def _weighing(*weights):
    """Give people of these weights. Nobody works, and everybody could."""
    return [
        (i, "all", weight, "drawn", 0.9, 0.95, 5.0)
        for i, weight in enumerate(weights, 1)
    ]


@pytest.mark.parametrize("target", [1, 1.0, Fraction(1), Decimal(1)])
def test_three_people_of_a_third_make_one_worker(target):
    rows = _weighing(*[Fraction(1, 3)] * 3)
    result = _align(rows, _people(target, tolerance=0))
    assert _workers(result) == [1, 2, 3]
    line = result.lines.iloc[0]
    assert (line.target, line.workers_after, line.floor) == (1.0, 1.0, 0.0)
    assert line.within_tolerance
    assert {type(line[c]) for c in ("target", "workers_after", "floor")} <= {
        float,
        np.float64,
    }


def test_a_float_or_a_decimal_is_the_fraction_that_it_is():
    """The floats 0.1 and 0.2 add up to 2**-55 more than the float 0.3."""
    rows = _weighing(0.1, 0.2)
    exact = Fraction(0.1) + Fraction(0.2)
    reached = _align(rows, _people(exact, tolerance=0)).lines.iloc[0]
    assert reached.people_added == 2
    assert reached.floor == 0 and reached.within_tolerance

    # The float 0.3 is less. Both work, and the line says how far off it is.
    short = _align(rows, _people(0.3, tolerance=0)).lines.iloc[0]
    assert short.people_added == 2
    assert short.floor == 2**-55 and not short.within_tolerance

    # Added up in floats the target is too high, by as much.
    with _refuses("TARGET_OUT_OF_REACH") as caught:
        _align(rows, _people(0.1 + 0.2))
    assert f"the target is {2**-55} too high" in str(caught.value)

    tenths = _weighing(Decimal("0.1"), Decimal("0.2"))
    line = _align(tenths, _people(Decimal("0.3"), tolerance=0)).lines.iloc[0]
    assert line.people_added == 2 and line.floor == 0


def test_a_refused_target_says_how_far_off_it_is():
    with _refuses("TARGET_OUT_OF_REACH") as caught:
        _align((_SIX,), _people(2.5))
    assert "the target is 0.5 too low" in str(caught.value)
    with _refuses("TARGET_OUT_OF_REACH") as caught:
        _align((_SIX,), _people(5))
    assert "the target is 2.0 too high" in str(caught.value)


def test_a_distance_equal_to_a_tolerance_in_thirds_is_within_it():
    # A target of 4/3 is a third away from both 1 and 5/3. The float of a
    # third is a little less than a third.
    rows = [
        (1, "all", 1, "fixed", None, None, 5.0),
        (2, "all", Fraction(2, 3), "drawn", 0.9, 0.95, 5.0),
    ]
    for tolerance, within in ((Fraction(1, 3), True), (1 / 3, False)):
        cell = _people(Fraction(4, 3), tolerance=tolerance)
        line = _align(rows, cell).lines.iloc[0]
        assert line.workers_after == 1
        assert line.floor == 1 / 3
        assert line.within_tolerance == within


@pytest.mark.parametrize(
    "make",
    [
        lambda n, d: Fraction(n, d),
        lambda n, d: n / d,
        lambda n, d: Decimal(n) / Decimal(d),
        lambda n, d: n,
        lambda n, d: np.float32(n / d),
    ],
)
def test_everybody_up_to_any_person_in_line_is_within_reach(make):
    """The first people's exact weight, as the target, picks just them."""
    rng = np.random.default_rng(20261226)
    for _ in range(40):
        size = int(rng.integers(1, 9))
        weights = [
            make(int(n), int(d))
            for n, d in zip(
                rng.integers(1, 40, size),
                rng.integers(1, 40, size),
                strict=True,
            )
        ]
        # The uniforms rise with the ID, so the line goes by the ID.
        rows = [
            (i, "all", weight, "drawn", 0.9, i / 10, 5.0)
            for i, weight in enumerate(weights)
        ]
        first = int(rng.integers(0, size + 1))
        exact = [Fraction(*w.as_integer_ratio()) for w in weights]
        target = sum(exact[:first], Fraction(0))
        result = _align(rows, _people(target, tolerance=0))
        assert _workers(result) == list(range(first))
        assert result.lines.within_tolerance[0]
        assert result.lines.workers_after[0] == float(target)


def test_a_run_keeps_weights_in_thirds_to_the_end():
    thirds = [Fraction(n, 3) for n in (2, 1, 3, 2, 4)]

    def start():
        return _start().assign(weight=pd.Series(thirds, index=_start().index))

    def draw(frame, year):
        drawn, table = _law(frame, year)
        return drawn, table.assign(weight=pd.Series(thirds, dtype=object))

    cell = _people(2, tolerance=0)
    pair = _beside(_targets(cell), start=start, draw=draw)
    assert _workers(pair.aligned.results[2026]) == [1, 2, 3]
    margins = pair.aligned.margins
    assert margins.total.dtype == np.float64
    assert margins.total.tolist()[0] == 2.0

    # A float third in the table is another weight than the frame's.
    def rounded(frame, year):
        drawn, table = draw(frame, year)
        return drawn, table.assign(weight=table.weight.astype(float))

    with _refuses("STATE_DISAGREES"):
        _beside(_targets(cell), start=start, draw=rounded)


def test_without_a_pay_target_pay_stays_whatever_the_reason():
    left_out = _align(_FIVE, _people(6))
    unavailable = _align(
        _FIVE, _people(6), la.PayTarget(2026, None, None, "no wage table")
    )
    for result in (left_out, unavailable):
        assert result.factor is None
        pay = result.people.pay_after.tolist()
        assert pay == [40_000, 20_000, 60_000, 0, 0]


# 2. Three years beside the unaligned run.


def _start():
    return pd.DataFrame(
        {
            "person_id": [1, 2, 3, 4, 5],
            "weight": [2.0, 1.0, 3.0, 2.0, 4.0],
            "earnings": [38_000.0, 18_000.0, 0.0, 0.0, 0.0],
            "gen_earn_w2": [38_000.0, 18_000.0, 0.0, 0.0, 0.0],
            "gen_earn_w4": [31_000.0, 0.0, 0.0, 0.0, 0.0],
        },
        index=[7, 7, 1, 0, 3],
    )


class _Amounts:
    """Give the engine's earnings step amounts that we worked out before."""

    def __init__(self, amounts):
        self.amounts = np.asarray(amounts, dtype=np.float64)

    def generate(self, frame, year, rng):
        del frame, year, rng
        return self.amounts


def _step(frame, year, table):
    works = [
        pay > 0 if standing == "fixed" else uniform < chance
        for standing, chance, uniform, pay in zip(
            table.standing, table.chance, table.uniform, table.pay, strict=True
        )
    ]
    amounts = np.where(works, table.pay.astype(float), 0.0)
    context = PeriodContext(year - 2025, year, 0, {})
    return (
        apply_earnings(
            frame, context, np.random.default_rng(0), model=_Amounts(amounts)
        ),
        table,
    )


def _law(frame, year):
    """Draw 2026 from the five people, carry 2027, draw 2028 from it."""
    if year == 2026:
        return _step(frame, year, _table(*_FIVE))
    last = frame.earnings.tolist()
    ids = frame.person_id.tolist()
    weights = frame.weight.tolist()
    if year % 2:
        rows = [
            (i, "all", w, "fixed", None, None, y)
            for i, w, y in zip(ids, weights, last, strict=True)
        ]
    else:
        rows = [
            (i, "all", w, "drawn", *((0.9, 0.5, y) if y else (0.1, 0.5, 1e4)))
            for i, w, y in zip(ids, weights, last, strict=True)
        ]
    return _step(frame, year, _table(*rows))


_THREE = (_people(6), _pay(49_000), _pay(50_470, year=2027))


def _beside(targets=None, *, start=_start, draw=_law, years=_YEARS, **options):
    options.setdefault("factor_in_state", True)
    return la.run_beside(
        start,
        draw,
        years,
        targets=_targets(*_THREE) if targets is None else targets,
        **options,
    )


@pytest.mark.parametrize(
    ("factor_in_state", "stored", "factor", "pay_2028", "gap_2028"),
    [
        (True, [42_000, 21_000, 63_000, 0, 0], 1.03, 294_000, 34_000),
        (False, [40_000, 20_000, 60_000, 0, 0], 1.0815, 280_000, 20_000),
    ],
)
def test_three_years_beside_the_unaligned_run(
    factor_in_state, stored, factor, pay_2028, gap_2028
):
    pair = _beside(factor_in_state=factor_in_state)
    frames, results = pair.aligned.frames, pair.aligned.results
    assert list(frames) == list(results) == list(_YEARS)

    opening = [38_000, 18_000, 0, 0, 0]
    assert frames[2026].gen_earn_w4.tolist() == opening
    assert frames[2026].gen_earn_w2.tolist() == stored
    assert frames[2026].earnings.tolist() == stored
    assert results[2026].people.pay_after.tolist() == [
        42_000,
        21_000,
        63_000,
        0,
        0,
    ]

    # The odd year's factor is in the results, and never in the frame.
    assert results[2027].factor == pytest.approx(factor, rel=1e-14)
    assert results[2027].average_final == pytest.approx(50_470, rel=1e-14)
    assert frames[2027].earnings.tolist() == stored
    assert frames[2027].gen_earn_w2.tolist() == stored
    assert frames[2027].gen_earn_w4.tolist() == opening

    assert _workers(results[2028]) == [1, 2, 3]
    assert results[2028].factor is None
    assert frames[2028].gen_earn_w4.tolist() == stored
    last = results[2028].people
    assert (last.weight * last.pay_after).sum() == pay_2028

    # The unaligned run knows nothing of any of it.
    plain = pair.unaligned.frames
    assert plain[2026].earnings.tolist() == [40_000, 0, 60_000, 0, 0]
    assert plain[2028].gen_earn_w4.tolist() == [40_000, 0, 60_000, 0, 0]
    assert _workers(pair.unaligned.results[2028]) == [1, 3]

    gaps = {
        margin: [year["maximum"] for year in record["per_year_maximum"]]
        for margin, record in pair.displacement.items()
    }
    assert gaps["covered_workers"] == [1, 1, 1]
    assert gaps["covered_pay"] == pytest.approx([34_000, 42_820, gap_2028])
    assert pair.corridor_status == "not_available"
    totals = pair.aligned.margins
    assert totals.columns.tolist() == [
        "margin",
        "year",
        "stratum",
        "available",
        "reason",
        "total",
        "known_zero",
    ]
    assert (
        totals.margin.tolist() == ["covered_workers"] * 3 + ["covered_pay"] * 3
    )
    assert totals.year.tolist() == [*_YEARS, *_YEARS]
    assert totals.total.tolist() == pytest.approx(
        [6, 6, 6, 294_000, 302_820, pay_2028]
    )


def test_a_pay_target_alone_may_change_the_years_after_it():
    pair = _beside(_targets(_pay(49_000)))
    assert _workers(pair.aligned.results[2026]) == [1, 3]
    stored = pair.aligned.frames[2026].earnings.tolist()
    factor = 49_000 / 52_000
    scaled = [40_000 * factor, 0, 60_000 * factor, 0, 0]
    assert stored == pytest.approx(scaled)
    assert pair.aligned.frames[2028].gen_earn_w4.tolist() == stored
    plain = pair.unaligned.frames[2028].gen_earn_w4
    assert plain.tolist() == [40_000, 0, 60_000, 0, 0]


def test_the_unaligned_run_comes_first_and_equals_a_run_without_alignment():
    calls = []

    def draw(frame, year):
        calls.append(year)
        return _law(frame, year)

    pair = _beside(draw=draw)
    assert calls == [*_YEARS, *_YEARS]
    frame = _start()
    for year in _YEARS:
        frame, _ = _law(frame, year)
        assert_frame_equal(pair.unaligned.frames[year], frame)


def test_a_law_that_reuses_its_frame_cannot_change_a_kept_one():
    def draw(frame, year):
        drawn, table = _law(frame, year)
        frame[drawn.columns] = drawn
        return frame, table

    pair, plain = _beside(draw=draw), _beside()
    for year in _YEARS:
        for run in ("unaligned", "aligned"):
            assert_frame_equal(
                getattr(pair, run).frames[year],
                getattr(plain, run).frames[year],
            )


def test_a_draw_that_drops_somebody_after_the_first_target_is_refused():
    """The 2026 target doubles pay, and 2027 keeps only pay up to 30,000."""

    def start():
        return _start().iloc[:1].assign(weight=1.0)

    def draw(frame, year):
        if year == 2026:
            row = (1, "all", 1.0, "drawn", 0.9, 0.5, 30_000.0)
            return _step(frame, year, _table(row))
        frame = frame[frame.earnings <= 30_000]
        rows = [(1, "all", 1.0, "fixed", None, None, y) for y in frame.earnings]
        return _step(frame, year, _table(*rows))

    years = (2026, 2027)
    pair = _beside(_targets(), start=start, draw=draw, years=years)
    assert pair.unaligned.margins.total.tolist() == [1, 1, 30_000, 30_000]
    with _refuses("ROSTER_CHANGED") as caught:
        _beside(_targets(_pay(60_000)), start=start, draw=draw, years=years)
    assert "2027 has 0 people" in str(caught.value)
    assert "lacks 1 of its people" in str(caught.value)


def _drop(part):
    return part.iloc[1:]


def _add(part):
    return pd.concat([part, part.iloc[:1].assign(person_id=99)])


def _reweigh(part):
    weights = part.weight.tolist()
    return part.assign(weight=[*weights[:-1], weights[-1] + 1])


def _swap(part):
    return part.assign(weight=part.weight.to_numpy()[::-1])


@pytest.mark.parametrize("change", [_drop, _add, _reweigh, _swap])
@pytest.mark.parametrize("year", _YEARS)
@pytest.mark.parametrize("run", [1, 2])
def test_no_draw_may_change_the_people_or_their_weights(change, year, run):
    """The frame and its table agree, so only the frame before can tell."""
    seen = []

    def draw(frame, now):
        drawn, table = _law(frame, now)
        seen.append(now)
        if now == year and seen.count(now) == run:
            return change(drawn), change(table)
        return drawn, table

    for cells in ((), (_people(6),)):
        seen.clear()
        with _refuses("ROSTER_CHANGED"):
            _beside(_targets(*cells), draw=draw)
        assert seen[-1] == year and seen.count(year) == run


def test_a_draw_may_put_its_rows_in_another_order():
    def draw(frame, year):
        drawn, table = _law(frame, year)
        return drawn.iloc[::-1], table

    pair, plain = _beside(draw=draw), _beside()
    assert pair.aligned.frames[2026].person_id.tolist() == [5, 4, 3, 2, 1]
    for year in _YEARS:
        assert_frame_equal(
            pair.aligned.results[year].people,
            plain.aligned.results[year].people,
        )


# 3. Strata.


def _by_sex(rows=_FIVE, women=(2, 4, 5)):
    return tuple(
        (row[0], "women" if row[0] in women else "men", *row[2:])
        for row in rows
    )


def test_strata_move_in_opposite_directions():
    result = _align(_by_sex(), _people(2, "men"), _people(1, "women"))
    assert _workers(result) == [1, 2]
    assert result.moved.to_dict("records") == [
        {"person_id": 2, "weight": 1.0, "direction": "added"},
        {"person_id": 3, "weight": 3.0, "direction": "removed"},
    ]
    lines = result.lines.set_index("stratum")
    assert lines.index.tolist() == ["men", "women"]
    assert lines.workers_before.tolist() == [5, 0]
    assert lines.workers_after.tolist() == [2, 1]
    assert lines.people_added.tolist() == [0, 1]
    assert lines.weight_removed.tolist() == [3, 0]


def test_each_stratum_shows_its_status_and_reason():
    cells = (
        la.PeopleTarget(2026, "men", None, None, "no table by sex"),
        _people(1, "women"),
        _people(0, "nobody here"),
    )
    lines = _align(_by_sex(), *cells).lines
    assert lines.stratum.tolist() == ["men", "nobody here", "women"]
    assert lines.status.tolist() == ["unavailable", "aligned", "aligned"]
    assert lines.reason.tolist() == ["no table by sex", None, None]
    assert lines.target.isna().tolist() == [True, False, False]
    assert lines.floor.isna().tolist() == [True, False, False]
    assert lines.within_tolerance.isna().tolist() == [True, False, False]
    lines = _align(_by_sex()).lines
    assert lines.status.tolist() == ["untargeted"] * 2
    assert lines.reason.notna().all()


# 4. Standing.


def test_fixed_people_count_and_stay_and_unknown_people_stay_unknown():
    rows = (*_FIVE, _SIX, _SEVEN)
    result = _align(rows, _people(9))
    assert _workers(result) == [1, 2, 3, 6]
    assert result.moved.person_id.tolist() == [2]
    line = result.lines.iloc[0]
    assert line.status == "aligned_beside_unknown"
    assert (line.people_unknown, line.weight_unknown) == (1, 5)
    assert (line.workers_before, line.workers_after) == (8, 9)
    unknown = result.people.iloc[6]
    for column in ("works_before", "works_after", "pay_before", "pay_after"):
        assert pd.isna(unknown[column])
    for target in (2.5, 11.5):
        with _refuses("TARGET_OUT_OF_REACH"):
            _align(rows, _people(target))
    assert _workers(_align(rows, _people(3))) == [6]
    assert _workers(_align(rows, _people(11))) == [1, 2, 3, 4, 6]


def test_the_factor_scales_fixed_pay_too():
    result = _align((*_FIVE, _SIX, _SEVEN), _people(9), _pay(41_111))
    # 280,000 and 3 times 30,000, over a weight of 9.
    assert result.factor == pytest.approx(41_111 * 9 / 370_000, rel=1e-15)
    assert result.people.pay_after[5] == 30_000 * result.factor
    assert pd.isna(result.people.pay_after[6])


# Writing back.


def _frame(**columns):
    frame, _ = _step(_start(), 2026, _table(*_FIVE))
    for name, values in columns.items():
        frame[name] = values
    return frame


def test_write_back_changes_a_copy_and_only_what_moved():
    result = _align(_FIVE, _people(2.5))
    frame = _frame(
        gen_earn_refresh_state=[1.0, np.nan, 0.0, np.nan, np.nan],
        earnings_domain=True,
        other=list("abcde"),
    ).iloc[::-1]
    given = frame.copy(deep=True)
    written = la.write_back(frame, result, factor_in_state=True)
    assert_frame_equal(frame, given)
    assert written.index.tolist() == frame.index.tolist()
    assert written.columns.tolist() == frame.columns.tolist()
    assert written.person_id.tolist() == [5, 4, 3, 2, 1]
    assert written.earnings.tolist() == [0, 0, 0, 0, 40_000]
    assert written.gen_earn_w2.tolist() == [0, 0, 0, 0, 40_000]
    assert written.gen_earn_refresh_state.isna().tolist() == [True] * 4 + [
        False
    ]
    untouched = ["person_id", "weight", "gen_earn_w4", "other"]
    assert_frame_equal(written[untouched], frame[untouched])


def test_write_back_leaves_uncovered_pay_alone_where_nothing_changes():
    # Person 1 also earns uncovered pay. Nothing of theirs has to change.
    frame = _frame()
    frame["earnings"] = [45_000.0, 0.0, 60_000.0, 0.0, 0.0]
    aligned = _align(_FIVE, _people(6))
    written = la.write_back(frame, aligned, factor_in_state=True)
    assert written.earnings.tolist() == [45_000, 20_000, 60_000, 0, 0]
    scaled = _align(_FIVE, _people(6), _pay(49_000))
    la.write_back(frame, scaled, factor_in_state=False)
    with _refuses("STATE_DISAGREES"):
        la.write_back(frame, scaled, factor_in_state=True)


def test_the_projects_own_law_draws_on_from_an_aligned_state():
    """Run the real generator on the invented fit of its own tests."""
    from populace_dynamics.engine.earnings_domain import EarningsDomainAdapter
    from tests.test_m6_engine_correlated_refresh import _correlated
    from tests.test_m6_engine_forward_earnings import _frame as law_frame

    class Gate:
        """Let high uniforms work, as the fitted gate does."""

        def draw_sign(self, level, age, uniforms):
            luck.extend(uniforms.tolist())
            return (uniforms > 0.5).astype(np.int64)

    luck = []
    law = EarningsDomainAdapter(_correlated(rho=0.0, gate=Gate()))

    def start():
        frame = law_frame((0, 1, 10, 20)).assign(year=2014, weight=1.0)
        return law.materialize_initial_frame(frame)

    def draw(frame, year):
        luck.clear()
        context = PeriodContext(year - 2014, year, 0, {})
        rng = np.random.default_rng(year)
        drawn = apply_earnings(frame, context, rng, model=law)
        rows = []
        for person, inside, pay in zip(
            drawn.person_id, drawn.earnings_domain, drawn.earnings, strict=True
        ):
            if not inside:
                kind = ("unknown", None, None, None)
            elif year % 2:
                kind = ("fixed", None, None, pay)
            else:
                kind = ("drawn", 0.5, 1 - luck.pop(0), pay or 30.0)
            rows.append((person, "all", 1.0, *kind))
        return drawn, _table(*rows)

    moved = 0
    for people, cells in ((3, [_pay(60, year=2016)]), (0, [])):
        pair = _beside(
            _targets(_people(people, year=2016), *cells),
            start=start,
            draw=draw,
            years=range(2015, 2019),
        )
        frames, results = pair.aligned.frames, pair.aligned.results
        assert len(_workers(results[2016])) == people
        stored = frames[2016].earnings
        assert stored.tolist() == [
            0 if pd.isna(pay) else pay
            for pay in results[2016].people.pay_after
        ]
        movers = frames[2016].person_id.isin(results[2016].moved.person_id)
        assert frames[2016].gen_earn_refresh_state[movers].isna().all()
        assert frames[2017].earnings.tolist() == stored.tolist()
        later = frames[2018]
        assert later.gen_earn_w4[1:].tolist() == stored[1:].tolist()
        assert later.earnings[0] == 0 and pd.isna(later.gen_earn_w2[0])
        moved += int(movers.sum())
    assert moved


# The complete tables.


def test_absent_zero_and_unavailable_cells_stay_apart():
    a = (1, "here in one run", 2.0, "fixed", None, None, 0.0)
    b = (2, "zero beside unknown", 1.0, "fixed", None, None, 0.0)
    c = (3, "zero beside unknown", 3.0, "unknown", None, None, None)
    d = (4, "unknown", 2.0, "unknown", None, None, None)
    e = (5, "works", 4.0, "fixed", None, None, 50.0)
    f = (1, "works", 2.0, "fixed", None, None, 50.0)
    first, other = _table(a, b, c, d, e), _table(f, b, c, d, e)
    tables = iter((first, first, first, other))

    def draw(frame, year):
        table = next(tables)
        return frame.assign(earnings=table.pay.to_numpy(dtype=float)), table

    # The runs may differ after 2027, the first year with a target.
    pair = la.run_beside(
        _start,
        draw,
        (2027, 2028),
        targets=_targets(_pay(100, year=2027)),
        factor_in_state=False,
    )
    unaligned, aligned = (
        run.margins[run.margins.year == 2028]
        for run in (pair.unaligned, pair.aligned)
    )
    for margins in (unaligned, aligned):
        workers = margins[margins.margin == "covered_workers"]
        assert workers.stratum.tolist() == [
            "here in one run",
            "unknown",
            "works",
            "zero beside unknown",
        ]
        assert workers.available.tolist() == [True, False, True, True]
        assert workers.known_zero.tolist() == [True, False, False, False]
        assert workers.reason.notna().tolist() == [False, True, False, False]
        assert workers.total.isna().tolist() == [False, True, False, False]
        assert workers.total.tolist()[3] == 0
    assert unaligned.total.tolist()[2] == 4
    assert aligned.total.tolist()[2] == 6
    assert pair.displacement["covered_workers"]["n_intervened_rows"] == 1


def test_no_available_cell_gives_no_displacement():
    def draw(frame, year):
        rows = [
            (i, "all", w, "unknown", None, None, None)
            for i, w in zip(frame.person_id, frame.weight, strict=True)
        ]
        return frame, _table(*rows)

    pair = _beside(_targets(), draw=draw)
    for record in pair.displacement.values():
        assert record["status"] == "not_computed"
    assert not pair.aligned.margins.available.any()


# Properties.


def _bits(frame):
    return [
        (name, str(frame[name].dtype), frame[name].to_numpy().tobytes())
        for name in frame
    ]


def test_without_targets_both_runs_frames_are_equal_bit_by_bit():
    unavailable = (
        la.PeopleTarget(2026, "all", None, None, "not published"),
        la.PayTarget(2028, None, None, "not published"),
    )
    for cells in ((), unavailable):
        for factor_in_state in (True, False):
            pair = _beside(_targets(*cells), factor_in_state=factor_in_state)
            for year in _YEARS:
                before = pair.unaligned.frames[year]
                after = pair.aligned.frames[year]
                assert before.index.equals(after.index)
                assert _bits(before) == _bits(after)
            assert_frame_equal(pair.unaligned.margins, pair.aligned.margins)
            for record in pair.displacement.values():
                assert record["maximum_alignment_displacement"] == 0


def _drawn_tables(count, weights: Callable):
    """Draw invented tables with one to three strata and every standing."""
    rng = np.random.default_rng(20261224)
    for _ in range(count):
        size = int(rng.integers(8, 40))
        rows = []
        for person in rng.permutation(size):
            row = [int(person), f"s{rng.integers(3)}", weights(rng)]
            kind = rng.choice(["drawn", "fixed", "unknown"], p=[0.8, 0.1, 0.1])
            if kind == "drawn":
                chance = float(rng.random()) if rng.random() < 0.9 else 0.0
                pay = float(rng.lognormal(10, 1)) if chance else None
                row += [kind, chance, float(rng.random()), pay]
            elif kind == "fixed":
                pay = float(rng.lognormal(10, 1)) if rng.random() < 0.7 else 0
                row += [kind, None, None, float(pay)]
            else:
                row += [kind, None, None, None]
            rows.append(tuple(row))
        yield rng, rows


def _reach(rows, stratum):
    """Return the fixed workers' weight, the movable weight and the peak."""
    held = [r for r in rows if r[1] == stratum]
    fixed = sum(r[2] for r in held if r[3] == "fixed" and r[6] > 0)
    movable = [r[2] for r in held if r[3] == "drawn" and r[4] > 0 and r[2] > 0]
    return fixed, sum(movable), max(movable, default=0)


def test_drawn_tables_meet_their_targets():
    moved = scaled = 0
    for rng, rows in _drawn_tables(200, lambda rng: int(rng.integers(20)) / 4):
        strata = sorted({row[1] for row in rows})
        reach = {label: _reach(rows, label) for label in strata}
        cells = [
            _people(fixed + float(rng.random()) * movable, label)
            for label, (fixed, movable, _) in reach.items()
        ]
        average = float(rng.uniform(5_000, 90_000))
        moving = _align(rows, *cells)
        if moving.average_moved is not None:
            cells.append(_pay(average, tolerance=1e-6))
        result = _align(rows, *cells)
        for line in result.lines.itertuples():
            fixed, movable, heaviest = reach[line.stratum]
            assert line.floor <= heaviest / 2 + 1e-9
            assert line.floor == pytest.approx(
                abs(line.workers_after - line.target), abs=1e-9
            )
            assert (
                line.workers_before + line.weight_added - line.weight_removed
                == line.workers_after
            )
            assert fixed <= line.workers_after <= fixed + movable
        if moving.average_moved is not None:
            scaled += 1
            people = result.people[result.people.works_after.fillna(False)]
            weight = sum(map(Fraction, people.weight))
            total = sum(
                Fraction(w) * Fraction(y)
                for w, y in zip(people.weight, people.pay_after, strict=True)
            )
            assert abs(total / weight - Fraction(average)) <= Fraction(1e-6)
        moved += len(result.moved)

        order = rng.permutation(len(rows))
        shuffled = _align([rows[i] for i in order], *cells)
        assert shuffled.factor == result.factor
        for name in ("people", "moved", "lines"):
            assert_frame_equal(getattr(shuffled, name), getattr(result, name))
    assert moved > 500 and scaled > 190


def test_the_births_rule_chooses_the_same_people():
    ties = 0
    for rng, rows in _drawn_tables(200, lambda rng: int(rng.integers(1, 5))):
        drawn = [row for row in rows if row[3] == "drawn" and row[4] > 0]
        ranks = [row[4] - row[5] for row in drawn]
        assert len(set(ranks)) == len(ranks)
        ours, theirs = [], []
        for label in sorted({row[1] for row in rows}):
            fixed, movable, _ = _reach(rows, label)
            goal = int(rng.integers(0, 2 * movable + 1)) / 2
            ours.append(_people(fixed + goal, label))
            theirs.append(Target("births", 2026, label, goal, 0.5))
            sums = np.cumsum(
                [0]
                + [
                    row[2]
                    for _, row in sorted(
                        zip(ranks, drawn, strict=True), reverse=True
                    )
                    if row[1] == label
                ]
            )
            distance = np.abs(sums - goal)
            ties += int((distance == distance.min()).sum() > 1)
        units = pd.DataFrame(
            [(r[0], r[1], r[2], r[2], r[4], r[5]) for r in drawn],
            columns=[
                "unit_id",
                "stratum",
                "weight",
                "contribution",
                "probability",
                "uniform",
            ],
        )
        chosen = select_units(
            units,
            margin="births",
            year=2026,
            draw_index=0,
            bundle=TargetBundle(theirs, _SOURCE),
        ).outcomes
        people = _align(rows, *ours).people.set_index("person_id")
        assert (
            people.works_after[chosen.unit_id].tolist()
            == chosen.aligned.tolist()
        )
    assert ties > 50


# Refusals.


def _row(position, value, base=_FIVE[0]):
    return (*base[:position], value, *base[position + 1 :])


@pytest.mark.parametrize(
    "row",
    [
        _row(0, 1.5),
        _row(0, True),
        _row(0, None),
        _row(0, "1"),
        _row(0, np.timedelta64(1, "D")),
        _row(2, np.timedelta64(2, "D")),
        _row(2, True),
        _row(6, np.timedelta64(9, "D")),
        _row(1, " "),
        _row(1, None),
        _row(2, -1.0),
        _row(2, float("inf")),
        _row(2, None),
        _row(2, float("nan")),
        _row(2, "2"),
        _row(2, Decimal(-1)),
        _row(2, Decimal("NaN")),
        _row(2, Decimal("sNaN")),
        _row(2, Decimal("Infinity")),
        _row(2, Fraction(-1, 3)),
        _row(4, Decimal("0.5")),
        _row(6, Decimal(9)),
        _row(3, "retired"),
        _row(3, pd.NA),
        _row(4, 1.1),
        _row(4, None),
        _row(5, -0.1),
        _row(5, 1.1),
        _row(5, None),
        _row(6, 0.0),
        _row(6, None),
        _row(6, "40,000"),
        _row(6, 0.0, _FIVE[4]),
        _row(4, 0.5, _SIX),
        _row(5, 0.5, _SIX),
        _row(6, None, _SIX),
        _row(6, -1.0, _SIX),
        _row(4, 0.5, _SEVEN),
        _row(5, 0.5, _SEVEN),
        _row(6, 0.0, _SEVEN),
    ],
)
def test_refuses_a_row_against_the_table(row):
    with _refuses("INVALID_LABOR_INPUT"):
        _align([row])


def test_refuses_a_malformed_table_target_or_argument():
    table = _table(*_FIVE)
    known = _targets()
    bad = [
        lambda: _align([_FIVE[0], _FIVE[0]]),
        lambda: la.align_year(
            table.drop(columns="pay"), year=2026, targets=known
        ),
        lambda: la.align_year(table.assign(more=1), year=2026, targets=known),
        lambda: la.align_year(list(_FIVE), year=2026, targets=known),
        lambda: la.align_year(table, year=2026.0, targets=known),
        lambda: la.align_year(
            table, year=np.timedelta64(2026, "D"), targets=known
        ),
        lambda: _people(np.timedelta64(6, "D")),
        lambda: _people(-1),
        lambda: _people(float("nan")),
        lambda: _people(Decimal("NaN")),
        lambda: _people("6"),
        lambda: _people(Fraction(-1, 3)),
        lambda: _pay(Decimal(49_000)),
        lambda: _people(1, stratum=""),
        lambda: _people(1, tolerance=None),
        lambda: _people(1, tolerance=-0.5),
        lambda: la.PeopleTarget(2026, "all", 1, 0, "but why"),
        lambda: la.PeopleTarget(2026, "all", None, None, None),
        lambda: la.PeopleTarget(True, "all", 1, 0, None),
        lambda: _pay(0),
        lambda: _pay(1, tolerance=0),
        lambda: la.PayTarget(2026, None, None, ""),
        lambda: _targets(_people(1), _people(2)),
        lambda: _targets(_pay(1), _pay(2)),
        lambda: la.LaborTargets([_people(1)], (), _SOURCE),
        lambda: la.LaborTargets((_pay(1),), (), _SOURCE),
        lambda: _beside(years=(2026, 2028)),
        lambda: _beside(years=()),
        lambda: _beside(years=(2026,)),
        lambda: _beside(_targets(_people(6, year=2030))),
        lambda: _beside(factor_in_state=1),
        lambda: _beside(start=_start()),
        lambda: _beside(draw=None),
        lambda: _beside(start=lambda: None),
        lambda: _beside(draw=lambda frame, year: frame),
        lambda: _beside(
            draw=lambda frame, year: (
                frame.drop(columns="earnings"),
                _table(*_FIVE),
            )
        ),
        lambda: la.write_back(
            _frame().drop(columns="gen_earn_w2"),
            _align(_FIVE),
            factor_in_state=True,
        ),
        lambda: la.write_back(_frame(), _align(_FIVE), factor_in_state="yes"),
        lambda: la.write_back(
            _frame(earnings_domain="yes"), _align(_FIVE), factor_in_state=True
        ),
        lambda: la.write_back(_frame(), table, factor_in_state=True),
    ]
    for number, call in enumerate(bad):
        with _refuses("INVALID_LABOR_INPUT"):
            call()
            pytest.fail(f"case {number} went through")


def test_targets_are_frozen_and_have_no_defaults():
    target = _people(6)
    with pytest.raises(FrozenInstanceError):
        target.people = 7
    assert replace(target, people=7).people == 7
    assert type(target.people) is type(target.tolerance) is Fraction
    for make in (la.PeopleTarget, la.PayTarget, la.LaborTargets):
        with pytest.raises(TypeError):
            make()
    with pytest.raises(TypeError):
        la.PeopleTarget(2026, "all", 6, 0.5)
    with pytest.raises(TypeError):
        la.write_back(_frame(), _align(_FIVE))


def test_refuses_a_missing_source():
    with _refuses("CONTROL_SOURCE_UNAVAILABLE"):
        la.LaborTargets((), (), None)
    with _refuses("CONTROL_SOURCE_UNAVAILABLE"):
        la.align_year(_table(*_FIVE), year=2026, targets=None)
    with _refuses("CONTROL_SOURCE_UNAVAILABLE"):
        _align(_by_sex(), _people(2, "men"))


def test_refuses_a_target_out_of_reach():
    for rows, target in ((_FIVE, 9), (_FIVE, 8.5), ((_SIX,), 2), ((), 1)):
        with _refuses("TARGET_OUT_OF_REACH"):
            _align(rows, _people(target))


def test_refuses_a_missed_pay_target():
    with _refuses("PAY_TARGET_MISSED"):
        _align(_FIVE, _people(0), _pay(49_000))
    with _refuses("PAY_TARGET_MISSED"):
        _align((_SEVEN,), _pay(49_000))
    # The rounded amounts miss this average by a few parts in 1e16.
    with _refuses("PAY_TARGET_MISSED"):
        _align(_FIVE, _people(6), _pay(49_000.3, tolerance=1e-300))
    # Half of the smallest float is 0, so person 8 would stop working.
    least = (8, "all", 3.0, "fixed", None, None, 5e-324)
    with _refuses("PAY_TARGET_MISSED"):
        _align((_SIX, least), _pay(7_500))


def test_refuses_the_state_of_a_year_without_a_draw():
    carried = [
        (*row[:3], "fixed", None, None, 40_000.0 if row[0] == 1 else 0.0)
        for row in _FIVE
    ]
    odd = _align(carried, year=2027)
    with _refuses("YEAR_WITHOUT_DRAW"):
        la.write_back(_frame(), odd, factor_in_state=True)
    with _refuses("YEAR_WITHOUT_DRAW"):
        _beside(_targets(_people(6, year=2027)))
    unavailable = la.PeopleTarget(2027, "all", None, None, "carried")
    _beside(_targets(unavailable))

    def draw(frame, year):
        return _step(frame, year, _table(*_FIVE))

    with _refuses("YEAR_WITHOUT_DRAW"):
        _beside(_targets(), draw=draw)


def test_refuses_a_state_that_disagrees():
    result = _align(_FIVE, _people(6), _pay(49_000))
    frames = [
        _frame().iloc[:4],
        _frame().iloc[[0, 0, 1, 2, 3, 4]],
        _frame(person_id=[1, 2, 3, 4, 6]),
        _frame(person_id=[1, 2, 3, 4, 4]),
        _frame(weight=[2.0, 1.0, 3.0, 2.0, 4.5]),
        _frame(earnings=[40_001.0, 0.0, 60_000.0, 0.0, 0.0]),
        _frame(gen_earn_w2=[40_000.0, 5.0, 60_000.0, 0.0, 0.0]),
        _frame(gen_earn_w2=[np.nan, 0.0, 60_000.0, 0.0, 0.0]),
    ]
    for frame in frames:
        with _refuses("STATE_DISAGREES"):
            la.write_back(frame, result, factor_in_state=True)

    # The two runs match people and weights in every year, odd ones too.
    def draw(frame, year):
        drawn, table = _law(frame, year)
        return drawn, table.iloc[:4] if year == 2027 else table

    with _refuses("STATE_DISAGREES"):
        _beside(_targets(), draw=draw)


def _drawing(change, year=2026, runs=(1, 2)):
    """Draw by the law, and change the year's table in the given runs."""
    seen = []

    def draw(frame, now):
        drawn, table = _law(frame, now)
        seen.append(now)
        if now == year and seen.count(now) in runs:
            table = change(table)
        return drawn, table

    return draw


def _other_side(table):
    return table.assign(uniform=1 - table.uniform)


def _in_thousands(table):
    return table.assign(pay=table.pay / 1000)


def _less_for_person_1(table):
    assert table.standing[0] == "fixed" and table.pay[0] == 40_000
    return table.assign(pay=[25_000.0, *table.pay[1:]])


@pytest.mark.parametrize("cells", [(), (_people(6),)])
@pytest.mark.parametrize(
    ("change", "year"),
    [
        (_other_side, 2026),
        (_in_thousands, 2026),
        (_less_for_person_1, 2027),
    ],
)
def test_the_table_has_to_show_the_frames_own_pay(change, year, cells):
    with _refuses("STATE_DISAGREES"):
        _beside(_targets(*cells), draw=_drawing(change, year))


def test_the_other_side_of_each_uniform_names_the_wrong_workers():
    right, wrong = _align(_FIVE), _other_side(_table(*_FIVE))
    assert _workers(right, "works_before") == [1, 3]
    wrong = la.align_year(wrong, year=2026, targets=_targets())
    assert _workers(wrong, "works_before") == [1, 2, 4]


@pytest.mark.parametrize("run", [1, 2])
def test_each_run_shows_its_own_pay(run):
    with _refuses("STATE_DISAGREES"):
        _beside(_targets(), draw=_drawing(_other_side, runs=(run,)))


def test_known_pay_that_the_frame_lacks_is_refused():
    def draw(frame, year):
        drawn, table = _law(frame, year)
        return drawn.assign(earnings=[40_000, np.nan, 60_000, 0, 0]), table

    with _refuses("STATE_DISAGREES"):
        _beside(_targets(), draw=draw, years=(2026,))


def test_refuses_people_outside_the_earnings_law():
    result = _align(_FIVE)
    for value in (False, None):
        frame = _frame()
        frame["earnings_domain"] = pd.Series(
            [True, True, True, True, value], dtype=object
        ).to_numpy()
        with _refuses("OUTSIDE_EARNINGS_LAW"):
            la.write_back(frame, result, factor_in_state=True)
        rows = (*_FIVE[:4], (5, "all", 4.0, "unknown", None, None, None))
        unknown = _align(rows, _people(6))
        written = la.write_back(frame, unknown, factor_in_state=True)
        assert written.earnings.tolist() == [40_000, 20_000, 60_000, 0, 0]


def test_refuses_runs_that_do_not_replay():
    starts = iter((_start(), _start().assign(gen_earn_w4=0.0)))
    with _refuses("REPLAY_DIFFERS"):
        _beside(start=lambda: next(starts))

    # A mark that no table shows differs in the first year of the second run.
    calls = iter(range(6))

    def marked(frame, year):
        drawn, table = _law(frame, year)
        return drawn.assign(mark=float(next(calls) == 3)), table

    with _refuses("REPLAY_DIFFERS"):
        _beside(_targets(_pay(50_470, year=2027)), draw=marked)
    # The first year with a target is compared too, as the law drew it.
    calls = iter(range(6))
    with _refuses("REPLAY_DIFFERS"):
        _beside(draw=marked)

    # Without a known target every year is compared, the last one too.
    unavailable = la.PeopleTarget(2026, "all", None, None, "not published")
    for cells in ((), (unavailable,)):
        calls = iter((0, 0, 0, 0, 0, 3))
        with _refuses("REPLAY_DIFFERS"):
            _beside(_targets(*cells), draw=marked)

    # The frames agree, but the second run's 2028 has other uniforms.
    seen = []

    def redrawn(frame, year):
        drawn, table = _law(frame, year)
        seen.append(year)
        if seen.count(2028) == 2 and year == 2028:
            table = table.assign(uniform=0.4)
        return drawn, table

    with _refuses("REPLAY_DIFFERS"):
        _beside(draw=redrawn)

    # Everybody in one stratum is unknown in the second run only.
    turns = []

    def forgotten(frame, year):
        drawn, table = _law(frame, year)
        turns.append(year)
        if turns.count(2027) == 2 and year == 2027:
            table = _table(
                *((*row[:3], "unknown", None, None, None) for row in _FIVE)
            )
        return drawn, table

    with _refuses("REPLAY_DIFFERS"):
        _beside(_targets(_people(6)), draw=forgotten)


# What earlier reviews of other modules kept finding.


def test_a_refused_table_counts_its_rows_and_names_nobody():
    rows = (
        (987_001, "all", -7.25, "drawn", 0.9, 0.3, 40_000.0),
        (987_002, "all", 1.0, "drawn", 0.9, 0.3, 0.0),
        (987_003, "all", -8.25, "drawn", 0.9, 0.3, 40_000.0),
        (987_004, "all", 1.0, "retired", 0.9, 0.3, 40_000.0),
    )
    seen = set()
    for order in ((0, 1, 2, 3), (3, 1, 2, 0), (1, 3, 0, 2)):
        with _refuses("INVALID_LABOR_INPUT") as caught:
            _align([rows[i] for i in order])
        seen.add(str(caught.value))
    (message,) = seen
    assert "2 rows: a person's weight must be finite" in message
    assert "1 rows: a person's pay if working" in message
    for private in ("987", "7.25", "8.25"):
        assert private not in message


@pytest.mark.parametrize("kind", [np.int16, np.uint8, np.float32, Fraction])
def test_narrow_numbers_give_the_totals_of_wide_ones(kind):
    weights = pd.Series([kind(40)] * 5, dtype=object)
    assert type(weights[0]) is kind

    def draw(frame, year):
        drawn, table = _law(frame, year)
        return drawn, table.assign(weight=weights)

    def start():
        return _start().assign(weight=40.0)

    pair = _beside(
        _targets(_people(120)), start=start, draw=draw, years=(2026,)
    )
    assert pair.aligned.margins.total.tolist() == [120, 40 * 120_000]
    assert pair.unaligned.margins.total.tolist() == [80, 40 * 100_000]


@pytest.mark.parametrize("name", ["weight", "earnings", "gen_earn_w2"])
def test_a_frame_of_text_yes_or_time_is_refused(name):
    frame = _frame()
    result = _align(_FIVE, _people(6))
    whole = frame[name].astype(int)
    for wrong in (
        frame[name].astype(str),
        whole.astype(object).map(lambda v: np.timedelta64(v, "ns")),
        pd.Series([True] * 5).to_numpy(),
    ):
        with _refuses("INVALID_LABOR_INPUT"):
            la.write_back(
                frame.assign(**{name: wrong}), result, factor_in_state=True
            )
    # Whole numbers, and the nullable kinds, are as good as floats.
    for right in (whole, whole.astype("Int64"), whole.astype(object)):
        written = la.write_back(
            frame.assign(**{name: right}), result, factor_in_state=True
        )
        assert written.earnings.tolist() == [40_000, 20_000, 60_000, 0, 0]


def test_a_frame_with_two_columns_of_one_name_is_refused():
    result = _align(_FIVE, _people(6))
    for name in ("person_id", "weight", "earnings", "gen_earn_w2"):
        frame = _frame()
        frame.insert(0, name, frame[name], allow_duplicates=True)
        with _refuses("INVALID_LABOR_INPUT"):
            la.write_back(frame, result, factor_in_state=True)


@pytest.mark.parametrize(
    "change",
    [
        {"chance": [0.9, 0.6, 0.5, 0.65, 0.0]},
        {"pay": [40_000.0, 20_000.0, 60_000.0, 11_000.0, None]},
        {"stratum": ["all", "all", "all", "other", "all"]},
    ],
)
def test_a_table_that_answers_differently_the_second_time_is_refused(change):
    """The frames agree, but other people or amounts would move."""
    draw = _drawing(lambda table: table.assign(**change), runs=(2,))
    with _refuses("REPLAY_DIFFERS"):
        _beside(_targets(_pay(50_000)), draw=draw)


def test_nothing_the_caller_keeps_changes_or_is_changed():
    table = _table(*_FIVE)
    given = table.copy(deep=True)
    result = la.align_year(table, year=2026, targets=_targets(_people(6)))
    assert_frame_equal(table, given)
    people = result.people.copy(deep=True)
    table.loc[:, "weight"] = 99.0
    table.loc[:, "pay"] = 1.0
    assert_frame_equal(result.people, people)


def test_a_miss_exactly_at_the_tolerance_is_allowed():
    miss = Fraction(49_000.3) - _align(
        _FIVE, _people(6), _pay(49_000.3, tolerance=1.0)
    ).people.pipe(
        lambda people: sum(
            Fraction(w) * Fraction(y)
            for w, y in zip(people.weight, people.pay_after, strict=True)
        )
        / 6
    )
    exactly = float(abs(miss))
    assert Fraction(exactly) == abs(miss) > 0
    _align(_FIVE, _people(6), _pay(49_000.3, tolerance=exactly))
    below = np.nextafter(exactly, 0)
    with _refuses("PAY_TARGET_MISSED"):
        _align(_FIVE, _people(6), _pay(49_000.3, tolerance=below))


def test_no_other_module_of_the_package_imports_this_one():
    package = Path(la.__file__).parent
    others = [path for path in package.glob("*.py") if path.stem != _NAME]
    assert {"gates", "harness"} <= {path.stem for path in others}
    for path in others:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom):
                names = [node.module or "", *(a.name for a in node.names)]
            elif isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            else:
                continue
            assert not any(name.endswith(_NAME) for name in names), path


def test_a_factor_alone_keeps_the_refresh_state():
    frame = _frame(gen_earn_refresh_state=[1.0, 0.5, 0.0, 0.25, 0.75])
    result = _align(_FIVE, _people(6), _pay(49_000))
    written = la.write_back(frame, result, factor_in_state=True)
    state = written.gen_earn_refresh_state
    assert state.isna().tolist() == [False, True, False, False, False]
    assert state.dropna().tolist() == [1.0, 0.0, 0.25, 0.75]
