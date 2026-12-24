"""The second check's own tests, worked out from the description by hand.

The property test counts births and women one person at a time, in exact
fractions, and shares no code with the module.
"""

import math
import os
from fractions import Fraction

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.engine.loop import PeriodModules
from populace_dynamics.engine.steps import (
    advance_age,
    materialize_maternal_births,
)
from populace_dynamics.open_population.birth_gate_cells import (
    AgeAtBirthRule,
    BirthNotTraceable,
    InvalidBirthReference,
    InvalidRunRows,
    OutsideAges,
    RateUndefined,
    YearOutsideRun,
    birth_cells,
    births_in_run,
)
from populace_dynamics.open_population.conventions import (
    ConventionSource,
    ConventionStatus,
)
from populace_dynamics.open_population.exits import no_marital_transitions
from populace_dynamics.open_population.gates import GateRunRequest, run_gate

GROUPS = {
    "15-19": range(15, 20),
    "20-24": range(20, 25),
    "25-29": range(25, 30),
    "30-34": range(30, 35),
    "35-39": range(35, 40),
    "40-44": range(40, 45),
    "45-49": range(45, 50),
}
ASIDE, NEAREST = OutsideAges.SET_ASIDE, OutsideAges.NEAREST_GROUP
INVENTED = ConventionSource("invented", ConventionStatus.INVENTED)
FLAG = "out_of_domain_fertility"
FIRST = int(os.environ.get("FIRST", "0"))
DRAWS = int(os.environ.get("DRAWS", "300"))


def rule(share, young=ASIDE, old=ASIDE):
    return AgeAtBirthRule(
        year_younger=share, under_15=young, from_50=old, source=INVENTED
    )


def table(years, *, open_groups=(), value=None, unit="per_woman", boys=None):
    """List eight rows a year. Only ``open_groups`` aren't set aside."""
    rows = []
    for year in years:
        for group in (*GROUPS, "boys"):
            rows.append(
                {
                    "year": year,
                    "group": group,
                    "value": boys if group == "boys" else value,
                    "unit": "share_of_births" if group == "boys" else unit,
                    "set_aside": None if group in open_groups else "invented",
                }
            )
    return pd.DataFrame(rows)


def frozen(years, **more):
    return birth_cells(table(years, **more), sex_ratio_years=[1999])


def people(rows, *, year=2030):
    """Give (person, age on 31 December ``year``, sex, weight) as a frame."""
    ids, ages, sexes, weights = zip(*rows, strict=True)
    return pd.DataFrame(
        {
            "person_id": np.array(ids, dtype=np.int64),
            "year": year,
            "age": np.array(ages, dtype=np.int64),
            "sex": list(sexes),
            "weight": np.array(weights, dtype=np.float64),
        }
    )


def project(start, horizon, *, births=None, deaths=None, arrivals=None):
    births, deaths = births or {}, deaths or {}

    def die(frame, context, rng):
        gone = frame["person_id"].isin(deaths.get(context.year, []))
        return frame.loc[~gone].copy()

    def bear(frame, context, marital, rng):
        named = births.get(context.year, [])
        packet = pd.DataFrame(
            {
                "parent_person_id": [mother for mother, _ in named],
                "birth_year": [context.year] * len(named),
            }
        )
        out = materialize_maternal_births(frame, packet, context, rng)
        new = ~out["person_id"].isin(frame["person_id"])
        out.loc[new, "sex"] = [sex for _, sex in named]
        return out

    def same(frame, *args):
        return frame

    return run_gate(
        start,
        PeriodModules(
            mortality=die,
            aging=advance_age,
            marital_core=no_marital_transitions,
            fertility=bear,
            disability=same,
            earnings=same,
            claiming=same,
            household_composition=same,
        ),
        GateRunRequest(horizon=horizon),
        scheduled_entries=arrivals,
    )


def read(run, cells, how, *, source="run", repeat=0):
    return births_in_run(run, cells, rule=how, source=source, repeat=repeat)


def by_cell(scored):
    return dict(zip(scored.values["cell"], scored.values["value"], strict=True))


def by_row(scored, year):
    rows = scored.detail
    return rows.loc[rows["year"] == year].set_index("group")


def worked_case():
    """The description's first case; ages are those of 31 December 2030."""
    ages = [19, 19, 24, 23, 26, 16, 31, 36, 41, 46]
    weights = [2, 3, 4, 5, 4, 1, 1, 1, 1, 1]
    start = people(
        [
            (i, age, "female", weight)
            for i, (age, weight) in enumerate(
                zip(ages, weights, strict=True), start=1
            )
        ]
    )
    return project(
        start,
        2032,
        births={2031: [(1, "male"), (3, "female")], 2032: [(77, "male")]},
        deaths={2032: [5]},
        arrivals={2032: people([(77, 21, "female", 1)], year=2031)},
    )


def test_worked_case_with_a_quarter():
    """A setting that the description's table doesn't give.

    2031. At 15 to 19: the woman of 17 and a quarter of those of 20, so
    1 + 5/4 = 9/4, with births 2/4, which is 2/9. At 20 to 24: 15/4 of the
    women of 20, 5 of 24 and a quarter of the 4 of 25, so 39/4, with births
    3/2 + 1 = 5/2, which is 10/39. At 25 to 29: 3 + 4 women and 3 births.
    2032. At 20 to 24: 5 of 21, 1 of 22 and 5/4 of those now 25, so 29/4,
    with 1 birth, which is 4/29. The woman who died in 2032 is in no row.
    """
    everything = (*GROUPS, "boys")
    cells = frozen((2031, 2032), open_groups=everything)
    got = by_cell(read(worked_case(), cells, rule(0.25)))
    expected = {
        "birth_rate|2031|15-19": 2 / 9,
        "birth_rate|2031|20-24": 10 / 39,
        "birth_rate|2031|25-29": 3 / 7,
        "birth_rate|2032|20-24": 4 / 29,
        "share_of_boys|2031": 1 / 3,
        "share_of_boys|2032": 1,
    }
    assert set(expected) < set(got) and len(got) == 16
    for name, value in got.items():
        assert value == pytest.approx(expected.get(name, 0), rel=1e-12)


@pytest.mark.parametrize(
    ("share", "first"), [(0, 0.075), (0.25, 0.0775), (0.5, 0.08), (1, 0.085)]
)
def test_straight_line_with_any_setting(share, first):
    """200 women of a have 2a - 19 births.

    At 15 to 19 the sum over the ages 15 to 19 is 75, and over 16 to 20 it
    is 85, both over 1,000 women. Each later group is 0.05 higher.
    """
    rows, mothers = [], []
    for age in range(13, 53):
        for i in range(200):
            person = age * 1000 + i
            rows.append((person, age - 1, "female", 1))
            if i < 2 * age - 19:
                mothers.append((person, "male" if i % 3 else "female"))
    cells = frozen((2031,), open_groups=(*GROUPS, "boys"))
    got = by_cell(
        read(project(people(rows), 2031, births={2031: mothers}), cells, rule(share))
    )
    for step, group in enumerate(GROUPS):
        assert got[f"birth_rate|2031|{group}"] == pytest.approx(
            first + 0.05 * step, rel=1e-12
        )


def test_an_ordinary_run_read_for_its_third_year_only():
    """Ages on 31 December 2033 are 30, 31, 34 and 35, with the man's 30.

    With 1/2, the woman of 30 (6) gives 3 to 25 to 29, and the one of 35 (8)
    gives 4 to 30 to 34. The births are hers of 30, a girl, and hers of 35,
    a boy. 25 to 29 is 3/3. 30 to 34 has 3 + 5 + 7 + 4 women and 3 + 4
    births, so 7/19, or 7000/19 per 1,000. 35 to 39 is 4/4.
    """
    start = people(
        [
            (1, 27, "female", 6),
            (2, 28, "female", 5),
            (3, 31, "female", 7),
            (4, 32, "female", 8),
            (5, 27, "male", 100),
        ]
    )
    run = project(
        start,
        2034,
        births={
            2031: [(2, "male")],
            2033: [(1, "female"), (4, "male")],
            2034: [(3, "male")],
        },
    )
    open_groups = ("25-29", "30-34", "35-39", "boys")
    cells = frozen((2033,), open_groups=open_groups, unit="per_1000_women")
    scored = read(run, cells, rule(0.5), source="design", repeat=4)
    got = by_cell(scored)
    assert got["birth_rate|2033|25-29"] == pytest.approx(1000, rel=1e-12)
    assert got["birth_rate|2033|30-34"] == pytest.approx(7000 / 19, rel=1e-12)
    assert got["birth_rate|2033|35-39"] == pytest.approx(1000, rel=1e-12)
    assert got["share_of_boys|2033"] == pytest.approx(8 / 14, rel=1e-12)
    assert math.isnan(got["birth_rate|2033|45-49"])
    assert set(scored.values["source"]) == {"design"}
    assert set(scored.values["repeat"]) == {4}
    assert scored.detail["year"].unique().tolist() == [2033]


@pytest.mark.parametrize(
    ("age", "share", "rows"),
    [
        (14, 1, {"under 15": 2}),
        (15, 0, {"15-19": 2}),
        (15, 1, {"under 15": 2}),
        (15, 0.5, {"under 15": 1, "15-19": 1}),
        (45, 0.5, {"40-44": 1, "45-49": 1}),
        (49, 0, {"45-49": 2}),
        (50, 0, {"50 and over": 2}),
        (50, 1, {"45-49": 2}),
        (51, 1, {"50 and over": 2}),
    ],
)
def test_each_edge(age, share, rows):
    """A birth and its woman-year sit in the same rows at every edge."""
    run = project(
        people([(1, age - 1, "female", 2)]), 2031, births={2031: [(1, "male")]}
    )
    detail = by_row(read(run, frozen((2031,)), rule(share)), 2031)
    for row in ("under 15", *GROUPS, "50 and over"):
        assert detail.loc[row, "births"] == rows.get(row, 0)
        assert detail.loc[row, "woman_years"] == rows.get(row, 0)


def test_women_out_of_domain_split_like_the_others():
    start = people([(1, 19, "female", 4), (2, 24, "female", 8)])
    start[FLAG] = pd.array([True, True], dtype="boolean")
    detail = by_row(
        read(project(start, 2031), frozen((2031,)), rule(0.25)), 2031
    )
    out = detail["woman_years_out_of_domain"]
    assert out[["15-19", "20-24", "25-29"]].tolist() == [1, 3 + 2, 6]


def test_a_missing_value_does_not_hide_a_wrong_unit():
    for group, unit in (("20-24", "per_100"), ("boys", "per_woman")):
        rows = table((2031,))
        rows.loc[rows["group"] == group, "unit"] = unit
        with pytest.raises(InvalidBirthReference):
            birth_cells(rows, sex_ratio_years=())
    rows = table((2031,))
    rows.loc[rows["group"] == "20-24", "unit"] = "per_1000_women"
    with pytest.raises(InvalidBirthReference):
        birth_cells(rows, sex_ratio_years=())


def test_what_must_be_refused():
    run = project(
        people([(1, 21, "female", 2), (2, 30, "male", 1)]),
        2032,
        births={2031: [(1, "male")]},
    )
    how = rule(0)
    for year in (2030, 2033):
        with pytest.raises(YearOutsideRun):
            read(run, frozen((year,)), how)
    with pytest.raises(RateUndefined):
        read(run, frozen((2031,), open_groups=("25-29",)), how)
    with pytest.raises(RateUndefined):
        read(run, frozen((2032,), open_groups=("boys",)), how)
    frame = run.projection.slices[1]
    frame.loc[frame["age"] == 0, "parent_person_id"] = 2
    with pytest.raises(BirthNotTraceable):
        read(run, frozen((2031,)), how)
    frame["sex"] = frame["sex"].replace("male", "Male")
    with pytest.raises(InvalidRunRows):
        read(run, frozen((2031,)), how)


def drawn(seed):
    """Draw a start, arrivals, deaths, births, a rule and a unit."""
    rng = np.random.default_rng([77, seed])

    def crowd(first, count, year):
        return people(
            [
                (
                    first + i,
                    int(rng.integers(0, 60)),
                    str(rng.choice(["female", "male"], p=[0.75, 0.25])),
                    float(rng.uniform(0.01, 900)),
                )
                for i in range(count)
            ],
            year=year,
        )

    start = crowd(1, 25, 2030)
    arrivals = {2032: crowd(500, 6, 2031)}
    start[FLAG] = pd.array(
        [[True, False, None][i] for i in rng.integers(0, 3, len(start))],
        dtype="boolean",
    )
    women = start.loc[start["sex"] == "female", "person_id"].tolist()
    dead = [int(p) for p in rng.choice(start["person_id"], 4, replace=False)]
    alive = [p for p in women if p not in dead]
    came = arrivals[2032]
    alive += came.loc[came["sex"] == "female", "person_id"].tolist()

    def born(from_):
        picked = rng.choice(from_, min(len(from_), 7), replace=False)
        return [
            (int(p), str(rng.choice(["male", "female"]))) for p in picked
        ]

    births = {2031: born(women), 2032: born(alive)}
    share = float(rng.choice([0, 0.5, 1, rng.random()]))
    ends = [(ASIDE, NEAREST)[i] for i in rng.integers(0, 2, 2)]
    run = project(
        start, 2032, births=births, deaths={2032: dead}, arrivals=arrivals
    )
    return run, share, ends, ("per_woman", "per_1000_women")[seed % 2]


def one_by_one(run, year, share, young, old, unit):
    """Count one person at a time, in exact fractions."""
    frame = run.projection.slices[year - run.start_year]
    person = {row["person_id"]: row for row in frame.to_dict("records")}
    scale = {"per_woman": 1, "per_1000_women": 1000}[unit]
    q = Fraction(share)
    parts = ((-1, q), (0, 1 - q))
    women = dict.fromkeys(GROUPS, Fraction(0))
    births, sexes = dict(women), {"male": Fraction(0), "female": Fraction(0)}
    for row in person.values():
        if row["sex"] != "female":
            continue
        for shift, part in parts:
            for group, ages in GROUPS.items():
                if row["age"] + shift in ages:
                    women[group] += part * Fraction(row["weight"])
    for event in run.events:
        if event.year != year or event.kind.value != "birth":
            continue
        child = person[event.person_id]
        weight = Fraction(event.weight)
        sexes[child["sex"]] += weight
        for shift, part in parts:
            age = person[int(child["parent_person_id"])]["age"] + shift
            if age < 15 and young is NEAREST:
                age = 15
            if age > 49 and old is NEAREST:
                age = 49
            for group, ages in GROUPS.items():
                if age in ages:
                    births[group] += part * weight
    for group in GROUPS:
        base = women[group]
        yield (
            f"birth_rate|{year}|{group}",
            float(scale * births[group] / base) if base else math.nan,
        )
    total = sum(sexes.values())
    yield (
        f"share_of_boys|{year}",
        float(sexes["male"] / total) if total else math.nan,
    )


@pytest.mark.parametrize("seed", range(FIRST, DRAWS))
def test_drawn_runs_match_a_count_one_by_one(seed):
    run, share, (young, old), unit = drawn(seed)
    cells = frozen((2031, 2032), unit=unit)
    got = by_cell(read(run, cells, rule(share, young, old)))
    expected = {}
    for year in (2031, 2032):
        expected |= one_by_one(run, year, share, young, old, unit)
    assert list(got) == list(expected)
    for name, value in expected.items():
        assert got[name] == pytest.approx(value, rel=1e-12, nan_ok=True), name
