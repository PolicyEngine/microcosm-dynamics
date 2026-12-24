"""The checker's own tests, written from the brief: days are counted, never shares."""
import os
from collections import defaultdict
from datetime import date, timedelta
from fractions import Fraction

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.engine.loop import MaritalStepResult, PeriodModules
from populace_dynamics.engine.steps import advance_age
from populace_dynamics.open_population import population_gate_cells as pgc
from populace_dynamics.open_population.acs_reader import AcsYear, ReplicateDesign
from populace_dynamics.open_population.conventions import ControlUniverse, ConventionSource, ConventionStatus
from populace_dynamics.open_population.errors import UniverseBridgeUnresolved
from populace_dynamics.open_population.exits import no_marital_transitions
from populace_dynamics.open_population.gates import GateRunRequest, run_gate
from populace_dynamics.open_population.newborn import NewbornPacketStep, SexRatioPin

DRAWS = int(os.environ.get("DRAWS", "300"))
SOURCE = ConventionSource("invented", ConventionStatus.INVENTED)
RULE = pgc.DateRule((12, 31), SOURCE)
PLACES = ["household", "institutional", "noninstitutional", None]


def same(frame, *args):
    return frame


def run(start, last, *, die=(), leave=(), born=None, entrants=None, marital=no_marital_transitions, fertility=None):
    def mortality(frame, context, rng):
        keep = [(context.year, p) not in die for p in frame["person_id"]]
        return frame.loc[np.array(keep, dtype=bool)].reset_index(drop=True)

    def hazard(frame, context):
        return [1.0 if (context.year, p) in leave else 0.0 for p in frame["person_id"]]

    def births(frame, context, state, rng):
        rows = (born or {}).get(context.year)
        if not rows:
            return frame
        new = pd.DataFrame(rows)
        new["person_id"] = context.synthetic_id_allocator.allocate(len(new))
        new["year"], new["age"] = context.year, 0
        return pd.concat([frame, new], ignore_index=True)

    modules = PeriodModules(mortality=mortality, aging=advance_age, marital_core=marital, fertility=fertility or births,
                            disability=same, earnings=same, claiming=same, household_composition=same)
    return run_gate(start, modules, GateRunRequest(last), scheduled_entries=entrants, emigration_hazard=hazard)


def table(year, rows):
    frame = pd.DataFrame(rows, columns=["person_id", "sex", "age", "weight", "stratum", "foreign_born", "entry_year"])
    frame["entry_year"] = frame["entry_year"].astype("Int64")
    return frame.assign(year=year)


def on(result, day, entrants=None, top=85, **more):
    return pgc.population_on(result, day, **{**dict(top_age=top, rule=RULE, entrants=entrants, source="run", repeat=0), **more})


def during(result, year, periods, entrants=None, **more):
    return pgc.foreign_born_during(result, year, **{**dict(periods=periods, rule=RULE, entrants=entrants, source="run", repeat=0), **more})


# --- an oracle that counts days ---------------------------------------------
def day_counts(day):
    """Return (younger, after, before, between) as fractions, by counting days and pairs of days."""
    first = date(day.year, 1, 1)
    days = [first + timedelta(n) for n in range((date(day.year + 1, 1, 1) - first).days)]
    n = len(days)
    past = sum(d <= day for d in days)
    between = total = 0
    for i in range(n):  # arrival on day i, leaving on day j >= i; a pair on one day has half the weight
        later = n - 1 - i
        total += 1 + 2 * later
        if days[i] <= day:
            between += 2 * (n - past)
    return Fraction(n - past, n), Fraction(past, n), Fraction(n - past, n), Fraction(between, total)


def group(age, top):
    return f"{top}+" if age >= top else f"{age // 5 * 5}-{age // 5 * 5 + 4}"


def oracle(before, after, events, entrants, day, top):
    """Value, least and most for each (cell, stratum), person by person."""
    young, here_after, here_before, between = day_counts(day)
    out = defaultdict(lambda: [Fraction(0)] * 3)
    kinds = defaultdict(set)
    for e in events:
        if e.year == day.year:
            kinds[e.person_id].add(e.kind.value)
    rows = {}
    for frame, shift in ((before, 0), (after, 1)):
        for r in frame.itertuples():
            if r.person_id not in rows:
                newborn = "birth" in kinds[r.person_id]
                rows[r.person_id] = (r.sex, 0 if newborn else int(r.age) - shift, r.weight, r.stratum, newborn)
    for r in entrants.itertuples():
        rows.setdefault(r.person_id, (r.sex, int(r.age), r.weight, r.stratum, False))
    for who, (sex, age, weight, stratum, newborn) in rows.items():
        kind = kinds[who]
        came = bool(kind & {"birth", "scheduled_entry"})
        left = bool(kind & {"death", "emigration"})
        share = between if came and left else here_after if came else here_before if left else Fraction(1)
        stays = 0 if came or left else 1
        place = stratum if isinstance(stratum, str) else "unknown"
        for part, years in ((young, 0), (1 - young, 0 if newborn else 1)):
            key = (f"population|{sex}|{group(age + years, top)}", place)
            w = Fraction(weight) * part
            old = out[key]
            out[key] = [old[0] + w * share, old[1] + w * stays, old[2] + w]
    return out


def draw(rng):
    ids = iter(range(1, 10_000))

    def rows(n, year, entrant=False):
        got = []
        for _ in range(n):
            immigrant = bool(rng.random() < 0.6)
            entry = int(rng.integers(1950, year + 1)) if rng.random() < 0.7 else None
            got.append((next(ids), str(rng.choice(["female", "male"])), int(rng.integers(0, 100)), float(rng.integers(1, 5000)) / 7,
                        PLACES[int(rng.integers(4))], immigrant, None if entrant else entry))
        return got

    start = table(2017, rows(int(rng.integers(5, 30)), 2017))
    entrants = {y: table(y - 1, rows(int(rng.integers(3, 12)), y, True)).drop(columns="entry_year") for y in (2018, 2019, 2020)}
    everybody = [*start["person_id"], *(p for f in entrants.values() for p in f["person_id"])]
    die = {(y, p) for y in (2018, 2019, 2020) for p in everybody if rng.random() < 0.15}
    leave = {(y, p) for y in (2018, 2019, 2020) for p in everybody if rng.random() < 0.15}
    born = {y: [{"sex": str(rng.choice(["female", "male"])), "weight": float(rng.integers(1, 999)), "foreign_born": False}
                for _ in range(int(rng.integers(0, 4)))] for y in (2018, 2019, 2020)}
    return run(start, 2020, die=die, leave=leave, born=born, entrants=entrants), entrants


def test_every_cell_of_drawn_runs_equals_a_count_of_days():
    rng = np.random.default_rng(int(os.environ.get("SEED", "907")))
    seen = set()
    for _ in range(DRAWS):
        result, entrants = draw(rng)
        year = int(rng.integers(2018, 2021))
        day = date(year, 1, 1) + timedelta(int(rng.integers(0, 364)))
        top = int(rng.choice([0, 5, 65, 85, 100]))
        counted = on(result, day, entrants, top)
        want = oracle(*result.projection.slices[year - 2018 : year - 2016], result.events, entrants[year], day, top)
        got = {(r.cell, r.stratum): (r.value, r.least, r.most) for r in counted.detail.itertuples()}
        assert set(want) <= set(got)
        for key, three in got.items():
            assert three == pytest.approx([float(x) for x in want.get(key, [0, 0, 0])], rel=1e-9, abs=1e-9), (key, day, top)
        seen |= {len(want) > 3}
    assert seen == {True}


def test_every_cell_of_drawn_survey_years():
    rng = np.random.default_rng(int(os.environ.get("SEED", "908")))
    for _ in range(DRAWS):
        result, entrants = draw(rng)
        year = int(rng.integers(2018, 2021))
        cut = int(rng.integers(1951, year))
        periods = ((None, cut), (cut + 1, year))
        before, after = result.projection.slices[year - 2018 : year - 2016]
        kinds = defaultdict(set)
        for e in result.events:
            if e.year == year:
                kinds[e.person_id].add(e.kind.value)
        rows = {}
        for f in (before, after, entrants[year].assign(entry_year=year)):
            for r in f.itertuples():
                rows.setdefault(r.person_id, r)
        want = defaultdict(float)
        for who, r in rows.items():
            if not r.foreign_born or "birth" in kinds[who]:
                continue
            came, left = "scheduled_entry" in kinds[who], bool(kinds[who] & {"death", "emigration"})
            cell = "unknown" if pd.isna(r.entry_year) else f"to-{cut}" if r.entry_year <= cut else f"{cut + 1}-{year}"
            place = r.stratum if isinstance(r.stratum, str) else "unknown"
            want[(f"foreign_born|{cell}", place)] += r.weight * (1 / 3 if came and left else 1 / 2 if came or left else 1)
        counted = during(result, year, periods, entrants)
        got = {(r.cell, r.stratum): r.value for r in counted.detail.itertuples()}
        assert len(got) == 12
        assert set(want) <= set(got)
        for key, value in got.items():
            assert value == pytest.approx(want.get(key, 0.0), rel=1e-9, abs=1e-9), key


# --- cases by hand ----------------------------------------------------------
def test_first_worked_case_again():
    start = table(2019, [(1, "female", 34, 183.0, "household", False, None), (2, "male", 82, 366.0, "institutional", False, None),
                         (3, "female", 84, 33489.0, "household", False, None)])
    entrants = {2020: table(2019, [(4, "male", 29, 33489.0, "household", True, None), (5, "female", 40, 33489.0, "household", True, None)]).drop(columns="entry_year")}
    result = run(start, 2020, die={(2020, 2), (2020, 3)}, leave={(2020, 5)}, born={2020: [{"sex": "male", "weight": 183.0}]}, entrants=entrants)
    v = on(result, date(2020, 4, 1), entrants).values.set_index("cell")["value"]
    # 274 days of 366 are left after 1 April; 274 * 92 * 33489 / 366**2 = 6302, 92**2 * 33489 / 366**2 = 2116.
    want = {"female|30-34": 137, "female|35-39": 46, "male|80-84": 274, "female|80-84": 18769, "female|85+": 6302,
            "male|0-4": 46, "male|25-29": 6302, "male|30-34": 2116, "female|40-44": 12604}
    assert v[v != 0].to_dict() == pytest.approx({f"population|{k}": n for k, n in want.items()}, rel=1e-9)


def survey(weights=(100.0, 50.0, 40.0, 20.0, 7.0), factor=0.5):
    persons = pd.DataFrame({"household": range(1, 6), "person_number": 1, "person_weight": weights, "age": 40, "sex": "female",
                            "nativity": ["foreign_born", "native", *["foreign_born"] * 3], "citizenship": "x",
                            "entry_year": pd.array([1990, 2005, 2012, 2019, None], dtype="Int64")})
    reps = np.array([[104.0, 100], [50, 50], [38, 44], [20, 17], [7, 9]])
    return AcsYear(2019, persons, reps, ReplicateDesign(2, factor, SOURCE))


def test_third_worked_case_again():
    # 2010-2019: 60 against 58 and 61: (4 + 1) * 0.5 = 2.5. Unknown: 7 against 7 and 9: 4 * 0.5 = 2.
    cells = pgc.entry_cells(survey(), ((None, 1999), (2000, 2009), (2010, 2019)), min_records=1).set_index("cell")
    assert cells["reference"].tolist() == [100, 0, 60, 7]
    assert cells["reference_variance"].tolist() == pytest.approx([8, 0, 2.5, 2])
    assert cells["eligible"].tolist() == [True, False, True, False]


def test_an_ordinary_estimate_on_1_july():
    # 1 July 2019 is day 182 of 365. Man 64, weight 365, stays; he turns 65 for 182 of 365.
    start = table(2017, [(1, "male", 63, 365.0, "household", False, None), (2, "female", 30, 730.0, None, True, 2010)])
    result = run(start, 2020, leave={(2020, 2)}, born={2018: [{"sex": "female", "weight": 10.0, "foreign_born": False}]})
    v = on(result, date(2019, 7, 1), top=65).values.set_index("cell")["value"]
    assert v["population|male|60-64"] == pytest.approx(183)
    assert v["population|male|65+"] == pytest.approx(182)
    assert v["population|female|30-34"] == pytest.approx(730)
    assert v["population|female|0-4"] == pytest.approx(10)  # born in 2018, so she stays all of 2019
    assert v.sum() == pytest.approx(1105)


def test_days_at_the_edges():
    start = table(2019, [(1, "male", 84, 366.0, "household", True, 1999), (2, "female", 4, 366.0, "household", True, 2000)])
    result = run(start, 2020, die={(2020, 2)})
    for day, gone in ((date(2020, 1, 1), 1), (date(2020, 2, 29), 60), (date(2020, 3, 1), 61), (date(2020, 12, 30), 365)):
        v = on(result, day).values.set_index("cell")["value"]
        assert v["population|male|85+"] == pytest.approx(gone)
        assert v["population|male|80-84"] == pytest.approx(366 - gone)
        assert v["population|female|0-4"] == pytest.approx((366 - gone) ** 2 / 366)
        assert v["population|female|5-9"] == pytest.approx((366 - gone) * gone / 366)
    end = on(result, date(2020, 12, 31))
    assert end.values["value"].sum() == 366
    assert (end.detail["least"] == end.detail["most"]).all()
    # An entry year exactly at the end or the start of a period.
    v = during(result, 2020, ((None, 1999), (2000, 2020))).values["value"].tolist()
    assert v == pytest.approx([366, 183, 0])


def test_what_must_be_refused():
    start = table(2019, [(1, "male", 84, 366.0, "household", True, 1999)])
    result = run(start, 2020)
    with pytest.raises(pgc.DateOutsideRun):
        on(result, date(2019, 7, 1))
    with pytest.raises(pgc.InvalidReference):
        on(result, date(2020, 7, 1), top=83)
    with pytest.raises(pgc.InvalidRunRows):
        on(result, date(2020, 7, 1), source="draw")
    ages = pd.DataFrame({"sex": ["female"] * 91 + ["male"] * 91, "age": [*range(91)] * 2, "people": 5})
    with pytest.raises(UniverseBridgeUnresolved):
        pgc.census_cells(ages, unit="persons", universe=ControlUniverse.SOCIAL_SECURITY_AREA, top_age=85, set_aside={})
    with pytest.raises(pgc.InvalidReference):
        pgc.census_cells(ages, unit="persons", universe=ControlUniverse.RESIDENT_ROSTER, top_age=95, set_aside={})
    c = pgc.census_cells(ages, unit="persons", universe=ControlUniverse.RESIDENT_ROSTER, top_age=90, set_aside={})
    assert c["reference"].tolist() == ([25.0] * 18 + [5.0]) * 2


# --- the project's own newborn step, which widens columns in a birth year ---
@pytest.mark.parametrize("stratum", [True, False])
def test_the_projects_own_newborn_step(stratum):
    def marital(frame, context, rng):
        del rng
        mothers = [1] if context.year in (2019, 2020) else []
        state = pd.DataFrame({"person_id": frame["person_id"].astype("int64"), "year": context.year, "marital_state": "never_married"})
        births = pd.DataFrame({"parent_person_id": pd.Series(mothers, dtype="int64"), "birth_year": pd.Series([context.year] * len(mothers), dtype="int64"),
                               "birth_order": pd.Series([context.year - 2018] * len(mothers), dtype="int64")})
        return MaritalStepResult(sim_years=state, births=births)

    def fertility(frame, context, state, rng):
        return NewbornPacketStep(SexRatioPin(0.5, SOURCE))(frame, context, state, rng)

    start = table(2018, [(1, "female", 30, 100.0, "household", True, 1995), (2, "male", 50, 40.0, "institutional", False, None), (3, "male", 60, 8.0, "household", True, None)])
    entrants = {2020: table(2019, [(4, "male", 20, 30.0, "household", True, None), (5, "male", 20, 12.0, "household", True, None)]).drop(columns="entry_year")}
    if not stratum:
        start, entrants = start.drop(columns="stratum"), {2020: entrants[2020].drop(columns="stratum")}

    def mortality(frame, context, rng):
        keep = [(context.year, p) not in {(2020, 5), (2019, 2)} for p in frame["person_id"]]
        return frame.loc[np.array(keep, dtype=bool)].reset_index(drop=True)

    modules = PeriodModules(mortality=mortality, aging=advance_age, marital_core=marital, fertility=fertility,
                            disability=same, earnings=same, claiming=same, household_composition=same)
    result = run_gate(start, modules, GateRunRequest(2020), scheduled_entries=entrants)
    print([{c: str(t) for c, t in f.dtypes.items() if c in ("person_id", "sex", "age", "weight", "stratum", "foreign_born", "entry_year")} for f in result.projection.slices])
    # 2019: 100 and 8 stay, 40 dies, 100 is born. 2020: 208 stay, 100 is born, 30 arrives, 12 arrives and dies.
    v19 = on(result, date(2019, 7, 1)).values["value"].sum()
    assert v19 == pytest.approx(108 + 40 * 183 / 365 + 100 * 182 / 365)
    v20 = on(result, date(2020, 4, 1), entrants).values["value"].sum()
    assert v20 == pytest.approx(208 + 130 * 92 / 366 + 12 * 2 * 92 * 274 / 366**2)
    assert during(result, 2020, ((None, 2009), (2010, 2020)), entrants).values["value"].tolist() == pytest.approx([100, 30 / 2 + 12 / 3, 8])
    assert during(result, 2019, ((None, 2009), (2010, 2019))).values["value"].tolist() == pytest.approx([100, 0, 8])


# --- how the frames are stored should not matter ----------------------------
def test_storage_does_not_matter():
    start = table(2019, [(1, "male", 84, 366.0, "household", True, 1999), (2, "female", 4, 36.0, None, False, None)])
    entrants = {2020: table(2019, [(3, "male", 20, 30.0, "household", True, 2020), (4, "male", 20, 12.0, "household", True, 2020)])}
    plain = run(start, 2020, leave={(2020, 4)}, entrants=entrants)
    want = on(plain, date(2020, 4, 1), entrants)
    want_year = during(plain, 2020, ((None, 1999), (2000, 2020)), entrants)
    for change in ({"sex": "category", "stratum": "category"}, {"weight": "float32"}, {"weight": "int64"}, {"age": "Int64", "person_id": "Int64", "weight": "Float64"},
                   {"foreign_born": "boolean", "sex": "string", "stratum": "string"}, {"age": "object", "weight": "object", "foreign_born": "object", "person_id": "object"},
                   {"entry_year": "float64", "age": "int8"}):
        for which in ((0,), (1,), (0, 1)):
            frames = [f.astype(change) if n in which else f for n, f in enumerate(plain.projection.slices)]
            from dataclasses import replace
            moved = replace(plain, projection=replace(plain.projection, slices=tuple(frames)))
            for mixed in (entrants, {np.int64(2020): entrants[2020].astype(change)}):
                pd.testing.assert_frame_equal(on(moved, date(2020, 4, 1), mixed).detail, want.detail)
                pd.testing.assert_frame_equal(during(moved, 2020, ((None, 1999), (2000, 2020)), mixed).detail, want_year.detail)


def test_nobody_at_the_start():
    entrants = {2020: table(2019, [(3, "male", 0, 30.0, "household", True, None), (4, "male", 20, 12.0, "household", True, None)]).drop(columns="entry_year")}
    empty = table(2019, []).astype({"person_id": "int64", "age": "int64", "weight": "float64", "year": "int64"})
    modules = PeriodModules(mortality=lambda f, c, r: f, aging=advance_age, marital_core=no_marital_transitions, fertility=same,
                            disability=same, earnings=same, claiming=same, household_composition=same)
    result = run_gate(empty, modules, GateRunRequest(2020, start_year=2019), scheduled_entries=entrants)
    assert on(result, date(2020, 4, 1), entrants).values["value"].sum() == pytest.approx(42 * 92 / 366)
    assert on(result, date(2019, 12, 31), entrants).values["value"].sum() == 0
    assert during(result, 2020, ((None, 2020),), entrants).values["value"].tolist() == [21, 0]
