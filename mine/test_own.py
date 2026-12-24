"""The second check's own tests, written from the description alone."""

from fractions import Fraction
from itertools import product
from os import environ

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.open_population.acs_bridge import (
    AttainedAgeRule,
    attained_ages,
)
from populace_dynamics.open_population.acs_reader import (
    AcsYear,
    ReplicateDesign,
    replicate_variance,
)
from populace_dynamics.open_population.conventions import (
    ConventionSource,
    ConventionStatus,
)
from populace_dynamics.open_population.immigration_gate_cells import (
    ImmigrationCellRule,
    InvalidArrivalRecords,
    InvalidDonorYears,
    InvalidImmigrationCellRule,
    PlanNotRecorded,
    Pooling,
    add_later_year,
    plan_cells,
)

SOURCE = ConventionSource("an invented rule", ConventionStatus.INVENTED)
DESIGN = ConventionSource("an invented design", ConventionStatus.INVENTED)
CIT = ("naturalized", "not_a_citizen")


def acs(year, people, factor=0.5):
    """people: (weight, age, sex, nativity, citizenship, entry, reps)."""
    n = len(people)
    frame = pd.DataFrame(
        {
            "household": pd.Series(range(1, n + 1), dtype="int64"),
            "person_number": pd.Series([1] * n, dtype="int64"),
            "person_weight": np.array([float(p[0]) for p in people]),
            "age": pd.Series([p[1] for p in people], dtype="int64"),
            "sex": [p[2] for p in people],
            "nativity": [p[3] for p in people],
            "citizenship": [p[4] for p in people],
            "entry_year": pd.Series(
                [pd.NA if p[5] is None else p[5] for p in people],
                dtype="Int64",
            ),
        }
    )
    reps = np.array([p[6] for p in people], dtype=float)
    return AcsYear(
        year, frame, reps, ReplicateDesign(reps.shape[1], factor, DESIGN)
    )


def arrival(weight, age, sex, entry, reps, cit="not_a_citizen"):
    return (weight, age, sex, "foreign_born", cit, entry, reps)


def rule(**changes):
    given = {
        "years_back": 1,
        "age_starts": (0, 30),
        "pairs": (("age", "sex"),),
        "pooling": Pooling.SUM_OF_WEIGHTS,
        "minimum_people": 1,
        "maximum_relative_error": 0.5,
        "difference_cells": (),
        "source": SOURCE,
    }
    return ImmigrationCellRule(**{**given, **changes})


def ages(younger=0.0, older=0.0):
    return AttainedAgeRule(7, 1, younger, older, SOURCE)


def donors():
    return (
        acs(
            2010,
            [
                arrival(40, 34, "female", 2010, (50, 30)),
                arrival(60, 12, "male", 2009, (50, 70)),
            ],
        ),
        acs(
            2011,
            [
                arrival(150, 30, "female", 2010, (120, 180)),
                arrival(50, 29, "male", 2011, (80, 20)),
            ],
        ),
    )


def later():
    return acs(
        2012,
        [
            arrival(90, 20, "female", 2012, (150, 60)),
            arrival(110, 45, "male", 2011, (150, 90)),
        ],
    )


def series(plan, cell, source):
    v = plan.values
    v = v[(v["cell"] == cell) & (v["source"] == source)]
    assert list(v["repeat"]) == list(range(len(v)))
    return list(v["value"])


def row(plan, cell):
    got = plan.cells[plan.cells["cell"] == cell]
    assert len(got) == 1
    return got.iloc[0]


# --- 1. the first worked case again, for the age and entry cells by hand
def test_worked_case_one_for_cells_that_it_does_not_print():
    plan = plan_cells(donors(), rule(), age_rule=ages(), seeds=(1, 2))
    # age 30+: 2010 the woman of 34 (40 of 100), 2011 the woman of 30
    assert series(plan, "age=30+", "run") == [pytest.approx(190 / 300)]
    # one year before the survey: 60 of 100 and 150 of 200
    cell = "years_since_entry=1"
    assert series(plan, cell, "run") == [pytest.approx(210 / 300)]
    assert series(plan, cell, "design") == pytest.approx(
        [200 / 300, 220 / 300, 180 / 300, 240 / 300]
    )
    # 2010: 0.6, and 0.5 and 0.7 in its columns: 0.5 * (0.01 + 0.01)
    s = plan.support.set_index(["cell", "year"])
    assert s.loc[(cell, 2010), "variance"] == pytest.approx(0.01)
    assert s.loc[(cell, 2011), "variance"] == pytest.approx(
        0.5 * (0.15**2 + 0.15**2)
    )
    got = add_later_year(plan, later(), recorded_sha256=plan.sha256)
    # 2012: 110 of 200; 150 of 300, 90 of 150
    assert row(got, cell)["reference"] == pytest.approx(0.55)
    assert row(got, cell)["reference_variance"] == pytest.approx(
        0.5 * (0.05**2 + 0.05**2)
    )


# --- 2. the second worked case again: equal years
def test_worked_case_two_for_a_pair():
    plan = plan_cells(
        donors(),
        rule(pooling=Pooling.EQUAL_YEARS),
        age_rule=ages(),
        seeds=(1, 2),
    )
    cell = "age=30+|sex=female"
    assert series(plan, cell, "run") == [pytest.approx(0.575)]
    assert series(plan, cell, "design") == pytest.approx(
        [0.625, 0.525, 0.5, 0.65]
    )
    assert replicate_variance(
        0.575, series(plan, cell, "design"), plan.donor_design
    ) == pytest.approx(0.008125)


# --- 3. an ordinary case: three years, unlike column counts, all traits
def test_three_years_with_unlike_column_counts():
    three = (
        acs(
            2013,
            [
                arrival(10, 64, "male", 2011, (12, 8, 10), "naturalized"),
                arrival(30, 65, "female", 2012, (30, 30, 24)),
            ],
        ),
        acs(
            2009,
            [
                arrival(20, 17, "female", 2007, (25,), "naturalized"),
                arrival(20, 18, "male", 2009, (15,)),
            ],
        ),
        acs(
            2010,
            [
                arrival(5, 80, "female", 2008, (4, 6), "naturalized"),
                arrival(15, 0, "male", 2010, (16, 14)),
            ],
        ),
    )
    plan = plan_cells(
        three,
        rule(
            years_back=2,
            age_starts=(0, 18, 65),
            pairs=(
                ("citizenship", "years_since_entry"),
                ("sex", "citizenship"),
            ),
        ),
        age_rule=ages(),
        seeds=(4, 9, 11),
    )
    assert plan.donor_design.count == 6 and plan.donor_design.factor == 0.5
    names = set(plan.cells["cell"])
    assert names == {
        *("age=0-17", "age=18-64", "age=65+", "sex=female", "sex=male"),
        *(f"citizenship={c}" for c in CIT),
        *(f"years_since_entry={k}" for k in range(3)),
        *(
            f"citizenship={c}|years_since_entry={k}"
            for c in CIT
            for k in range(3)
        ),
        *(f"sex={s}|citizenship={c}" for s in ("female", "male") for c in CIT),
    }
    cell = "citizenship=naturalized|years_since_entry=2"
    # 10 + 20 + 5 of 100
    assert series(plan, cell, "run") == [pytest.approx(0.35)]
    # by year, then column: 2009, 2010 twice, 2013 three times
    assert series(plan, cell, "design") == pytest.approx(
        [
            (25 + 5 + 10) / 100,
            (20 + 4 + 10) / 100,
            (20 + 6 + 10) / 100,
            (20 + 5 + 12) / (40 + 20 + 42),
            (20 + 5 + 8) / (40 + 20 + 38),
            (20 + 5 + 10) / (40 + 20 + 34),
        ]
    )
    # age 65 stands in the last band, 64 and 18 in the middle
    assert series(plan, "age=65+", "run") == [pytest.approx(0.35)]
    assert series(plan, "age=18-64", "run") == [pytest.approx(0.30)]
    assert list(plan.cells.set_index("cell").loc[cell, ["family"]]) == [
        "citizenship|years_since_entry"
    ]


# --- 4. on the lines: entry years, one birthday, exactly allowed error
def test_on_the_lines():
    one = acs(
        2010,
        [
            arrival(1, 30, "female", 2009, (3, 1)),
            arrival(1, 29, "male", 2010, (1, 3)),
            arrival(1, 40, "male", 2008, (9, 9)),
            arrival(1, 40, "male", None, (9, 9)),
        ],
    )
    plan = plan_cells(
        (one,),
        rule(pairs=(), maximum_relative_error=0.5),
        age_rule=ages(),
        seeds=(1, 2),
    )
    # share 1/2, columns 3/4 and 1/4: variance 1/16, relative error 1/2
    assert row(plan, "sex=female")["eligible"]
    assert row(plan, "age=30+")["eligible"]
    left = plan.left_out.set_index("reason")
    assert left.loc["arrived_earlier", "people"] == 1
    assert left.loc["entry_year_unknown", "people"] == 1
    assert series(plan, "years_since_entry=1", "run") == [0.5]
    tight = plan_cells(
        (one,),
        rule(pairs=(), maximum_relative_error=np.nextafter(0.5, 0)),
        age_rule=ages(),
        seeds=(1, 2),
    )
    assert row(tight, "sex=female")["reason"] == "too_imprecise"
    assert row(
        plan_cells(
            (one,),
            rule(pairs=(), minimum_people=2),
            age_rule=ages(),
            seeds=(1, 2),
        ),
        "sex=female",
    )["reason"] == "too_few_people"


def test_a_newborn_falls_out_before_the_reference_date():
    one = acs(
        2010,
        [
            arrival(1, 0, "female", 2010, (3, 1)),
            arrival(1, 1, "male", 2010, (1, 3)),
            arrival(2, 9, "female", 2010, (1, 3)),
        ],
    )
    plan = plan_cells(
        (one,), rule(pairs=()), age_rule=ages(younger=1.0), seeds=(1, 2)
    )
    left = plan.left_out.set_index("reason")
    assert left.loc["not_born_at_reference_date", ["people", "weight"]].tolist() == [1, 1]
    assert series(plan, "sex=male", "run") == [pytest.approx(1 / 3)]


# --- 5. refused
def test_refused_inputs():
    for bad in (
        {"pairs": (("age", "sex"), ("sex", "age"))},
        {"pairs": (("age", "age"),)},
        {"pairs": (("age", "nativity"),)},
        {"age_starts": (1, 30)},
        {"age_starts": (0, 30, 30)},
        {"age_starts": ()},
        {"minimum_people": 0},
        {"minimum_people": True},
        {"years_back": -1},
        {"years_back": 1.0},
        {"maximum_relative_error": 0.0},
        {"maximum_relative_error": float("nan")},
        {"pooling": "sum_of_weights"},
        {"difference_cells": ("sex=women",)},
        {"difference_cells": ("sex=female|age=30+",)},
        {"source": "me"},
    ):
        with pytest.raises(InvalidImmigrationCellRule):
            plan_cells(
                donors(), rule(**bad), age_rule=ages(), seeds=(1, 2)
            )
    for seeds in ((), (1,), (1, 1), (1, -2), (1, 2.0), (1, True), (1, "2")):
        with pytest.raises(InvalidImmigrationCellRule):
            plan_cells(donors(), rule(), age_rule=ages(), seeds=seeds)
    a, b = donors()
    for pool in ((), (a, a), (a, "b")):
        with pytest.raises(InvalidDonorYears):
            plan_cells(pool, rule(), age_rule=ages(), seeds=(1, 2))
    plan = plan_cells((a, b), rule(), age_rule=ages(), seeds=(1, 2))
    for year in (a, b):
        with pytest.raises(InvalidDonorYears):
            add_later_year(plan, year, recorded_sha256=plan.sha256)
    with pytest.raises(PlanNotRecorded):
        add_later_year(plan, later(), recorded_sha256="0" * 64)


# --- 6. two hundred drawn pools against a second, exact calculation
TRAITS = ("age", "sex", "citizenship", "years_since_entry")


def draw_year(rng, year, columns):
    n = int(rng.integers(4, 26))
    people = []
    for _ in range(n):
        foreign = rng.random() < 0.8
        entry = [None, *range(year - 4, year + 1)][rng.integers(0, 6)]
        people.append(
            (
                int(rng.integers(1, 9)),
                int(rng.choice([0, 0, 1, 17, 18, 29, 30, 44, 45, 90])),
                ("female", "male")[rng.integers(0, 2)],
                "foreign_born" if foreign else "native",
                CIT[rng.integers(0, 2)] if foreign else "citizen_by_birth",
                entry,
                tuple(int(x) for x in rng.integers(-1, 9, columns)),
            )
        )
    people.append(arrival(3, 50, "female", year, (20,) * columns))
    return year, people


def band(age, starts):
    k = max(i for i, s in enumerate(starts) if s <= age)
    if k == len(starts) - 1:
        return f"{starts[k]}+"
    return f"{starts[k]}-{starts[k + 1] - 1}"


def sort_people(year, people, r, age_rule, seed):
    """Each arrival as (trait values, weight, replicate weights)."""
    got = attained_ages(
        [p[1] for p in people], age_rule, year=year, seed=seed
    )
    inside, out = [], {}
    for p, age in zip(people, got, strict=True):
        entry = p[5]
        recent = entry is not None and year - r["years_back"] <= entry <= year
        if p[3] == "native":
            why = "native_recent_entry" if recent else "native"
        elif entry is None:
            why = "entry_year_unknown"
        elif not recent:
            why = "arrived_earlier"
        elif age < 0:
            why = "not_born_at_reference_date"
        else:
            traits = {
                "age": band(int(age), r["age_starts"]),
                "sex": p[2],
                "citizenship": p[4],
                "years_since_entry": str(year - entry),
            }
            inside.append((traits, p[0], p[6]))
            continue
        k, w = out.get(why, (0, 0))
        out[why] = (k + 1, w + p[0])
    return inside, out


def share(inside, cell, column=None):
    want = dict(part.split("=") for part in cell.split("|"))
    pick = (lambda x: x[1]) if column is None else (lambda x: x[2][column])
    top = sum(pick(x) for x in inside if want.items() <= x[0].items())
    return top, sum(pick(x) for x in inside)


def pool(parts, pooling):
    if pooling is Pooling.SUM_OF_WEIGHTS:
        return Fraction(sum(t for t, _ in parts), sum(b for _, b in parts))
    return sum(Fraction(t, b) for t, b in parts) / len(parts)


def cells_of(r):
    s = r["age_starts"]
    values = {
        "age": [band(a, s) for a in s],
        "sex": ["female", "male"],
        "citizenship": list(CIT),
        "years_since_entry": [str(k) for k in range(r["years_back"] + 1)],
    }
    one = [f"{t}={v}" for t in TRAITS for v in values[t]]
    two = [
        f"{a}={x}|{b}={y}"
        for a, b in r["pairs"]
        for x, y in product(values[a], values[b])
    ]
    return one + two


def exact(files, columns, r, age_rule, seeds, later_file):
    """The whole result again, in exact fractions, person by person."""
    first = {
        y: sort_people(y, p, r, age_rule, seeds[0]) for y, p in files.items()
    }
    out = {}
    limit = Fraction(r["maximum_relative_error"])
    for cell in cells_of(r):
        main = {y: share(first[y][0], cell) for y in files}
        run = pool([main[y] for y in sorted(files)], r["pooling"])
        design = []
        for y in sorted(files):
            for c in range(columns[y]):
                parts = [
                    share(first[z][0], cell, c) if z == y else main[z]
                    for z in sorted(files)
                ]
                design.append(pool(parts, r["pooling"]))
        others = []
        for seed in seeds[1:]:
            parts = [
                share(sort_people(y, files[y], r, age_rule, seed)[0], cell)
                for y in sorted(files)
            ]
            others.append(pool(parts, r["pooling"]))
        support = {}
        for y in files:
            centre = Fraction(*main[y])
            variance = Fraction(1, 2) * sum(
                (Fraction(*share(first[y][0], cell, c)) - centre) ** 2
                for c in range(columns[y])
            )
            want = dict(part.split("=") for part in cell.split("|"))
            people = sum(want.items() <= x[0].items() for x in first[y][0])
            support[y] = (people, centre, variance)
        if any(s[0] < r["minimum_people"] for s in support.values()):
            reason = "too_few_people"
        elif any(s[2] > (limit * s[1]) ** 2 for s in support.values()):
            reason = "too_imprecise"
        elif any(s[2] == 0 for s in support.values()):
            reason = "no_spread"
        elif cell not in r["difference_cells"] and any(
            v <= 0 for v in (run, *design, *others)
        ):
            reason = "nonpositive_repeat"
        else:
            reason = None
        inside, _ = sort_people(*later_file[:2], r, age_rule, seeds[0])
        centre = Fraction(*share(inside, cell))
        variance = Fraction(1, 2) * sum(
            (Fraction(*share(inside, cell, c)) - centre) ** 2
            for c in range(later_file[2])
        )
        out[cell] = (run, design, others, support, reason, centre, variance)
    return out, {y: first[y][1] for y in files}


def usable(files, columns, r, age_rule, seeds):
    """Leave out draws that the rules refuse: a column without weight."""
    for (y, people), seed in product(files.items(), seeds):
        inside, _ = sort_people(y, people, r, age_rule, seed)
        if sum(x[1] for x in inside) <= 0 or any(
            sum(x[2][c] for x in inside) <= 0 for c in range(columns[y])
        ):
            return False
    return True


def test_drawn_pools_agree_with_a_second_calculation():
    rng = np.random.default_rng(20261224)
    done, reasons = 0, {}
    draws = int(environ.get("DRAWS", "400"))
    for _ in range(draws):
        years = sorted(
            int(y)
            for y in rng.choice(
                [2009, 2010, 2011, 2012], rng.integers(1, 4), replace=False
            )
        )
        columns = {y: int(rng.integers(1, 4)) for y in (*years, 2013)}
        files = dict(draw_year(rng, y, columns[y]) for y in years)
        late = draw_year(rng, 2013, columns[2013])
        r = {
            "years_back": int(rng.integers(0, 4)),
            "age_starts": [(0,), (0, 30), (0, 18, 45)][rng.integers(0, 3)],
            "pairs": [
                (),
                (("sex", "age"),),
                (("age", "citizenship"), ("years_since_entry", "sex")),
            ][rng.integers(0, 3)],
            "pooling": list(Pooling)[rng.integers(0, 2)],
            "minimum_people": int(rng.integers(1, 3)),
            "maximum_relative_error": float(rng.choice([0.3, 0.9, 5.0])),
        }
        names = cells_of(r)
        r["difference_cells"] = tuple(
            n for n in names if rng.random() < 0.3
        )
        seeds = tuple(int(s) for s in rng.choice(99, 3, replace=False))
        age_rule = ages(*[(0.0, 0.0), (0.5, 0.0), (0.3, 0.4)][rng.integers(0, 3)])
        if not usable(files, columns, r, age_rule, seeds) or not usable(
            {2013: late[1]}, columns, r, age_rule, seeds
        ):
            continue
        done += 1
        want, left = exact(
            files, columns, r, age_rule, seeds, (*late, columns[2013])
        )
        order = list(years)
        rng.shuffle(order)
        plan = plan_cells(
            tuple(acs(y, files[y]) for y in order),
            rule(**r),
            age_rule=age_rule,
            seeds=seeds,
        )
        got = add_later_year(
            plan, acs(*late), recorded_sha256=plan.sha256
        )
        assert sorted(plan.cells["cell"]) == sorted(names)
        assert plan.cells["reference"].isna().all()
        assert plan.cells["reference_variance"].isna().all()
        assert plan.donor_design.count == sum(columns[y] for y in years)
        table = plan.support.set_index(["cell", "year"])
        for name, (
            run,
            design,
            others,
            support,
            reason,
            centre,
            variance,
        ) in want.items():
            close = {"rel": 1e-9, "abs": 1e-12}
            assert series(plan, name, "run") == [
                pytest.approx(float(run), **close)
            ]
            assert series(plan, name, "design") == pytest.approx(
                [float(x) for x in design], **close
            )
            assert series(plan, name, "seed") == pytest.approx(
                [float(x) for x in others], **close
            )
            for y, (people, s, v) in support.items():
                assert table.loc[(name, y), "people"] == people
                assert table.loc[(name, y), "share"] == pytest.approx(
                    float(s), **close
                )
                assert table.loc[(name, y), "variance"] == pytest.approx(
                    float(v), **close
                )
            for result in (plan, got):
                mine = row(result, name)
                assert bool(mine["eligible"]) is (reason is None)
                if reason is None:
                    assert pd.isna(mine["reason"])
                else:
                    assert mine["reason"] == reason
                assert mine["measure"] == (
                    "difference"
                    if name in r["difference_cells"]
                    else "log_ratio"
                )
            reasons[reason] = reasons.get(reason, 0) + 1
            assert row(got, name)["reference"] == pytest.approx(
                float(centre), **close
            )
            assert row(got, name)["reference_variance"] == pytest.approx(
                float(variance), **close
            )
        for y in years:
            t = plan.left_out[plan.left_out["year"] == y].set_index("reason")
            assert len(t) == 5
            for why in t.index:
                k, w = left[y].get(why, (0, 0))
                assert (t.loc[why, "people"], t.loc[why, "weight"]) == (k, w)
    print("pools compared:", done, "reasons:", reasons)
    if draws < 400:
        return
    assert done >= 200
    assert set(reasons) == {
        None,
        "too_few_people",
        "too_imprecise",
        "no_spread",
        "nonpositive_repeat",
    }


def test_bad_labels_anywhere_in_a_file():
    good = arrival(3, 40, "female", 2010, (3, 3))
    for bad in (
        (0, 40, "Female", "native", "citizen_by_birth", None, (0, 0)),
        (0, 40, "male", "Native", "citizen_by_birth", None, (0, 0)),
        (0, 40, "male", "native", "citizen", None, (0, 0)),
        (0, 40, "male", "native", "naturalized", None, (0, 0)),
        (0, 40, "male", "foreign_born", "citizen_by_birth", None, (0, 0)),
        (0, 40, "male", "native", "citizen_by_birth", 2011, (0, 0)),
        (0, 40, "male", "foreign_born", "not_a_citizen", 2011, (0, 0)),
        arrival(0, 40, "male", 2010, (1, 1)),
        arrival(1, 40, "male", 2010, (-3, 1)),
    ):
        with pytest.raises(InvalidArrivalRecords):
            plan_cells(
                (acs(2010, [good, bad]),),
                rule(),
                age_rule=ages(),
                seeds=(1, 2),
            )
