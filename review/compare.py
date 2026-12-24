"""Compare the program's averages and cases with the slow calculation."""

import os
import pickle
import sys
from collections import Counter
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("TREE", "."))
sys.path[:0] = [str(HERE), str(ROOT / "scripts"), str(ROOT)]

import invent  # noqa: E402
import oracle  # noqa: E402

from populace_dynamics.cohorts import psid2010  # noqa: E402
from populace_dynamics.cola_track_a import (  # noqa: E402
    TrackAConfig,
    invented,
    opening,
)
from populace_dynamics.fra68_track import FRA68Config  # noqa: E402
from populace_dynamics.group_breakdowns import compared_run as cr  # noqa: E402
from populace_dynamics.group_breakdowns import compared_tables  # noqa: E402
from populace_dynamics.track_a_v2.invented import invented_inputs  # noqa: E402

PER_KIND = int(os.environ.get("PER_KIND", "2"))
QUICK = "QUICK" in os.environ
SEED = int(os.environ.get("SEED", "1224"))
ONLY = os.environ.get("ONLY", "").split()
DUMP = {}


def whole(frame, *columns):
    for c in columns:
        frame[c] = pd.array(
            [None if pd.isna(v) else int(v) for v in frame[c]], dtype="Int64"
        )


def history_frame(world):
    rows = []
    for pid, reports in world.history.items():
        for r in reports:
            rows.append(
                dict(
                    person_id=pid,
                    sex=world.sex.get(pid, "male"),
                    birth_year=r["birth"],
                    birth_month=None,
                    marriage_order=r["order"],
                    spouse_person_id=r["spouse"],
                    start_year=r["start"],
                    start_month=None,
                    end_year=r["end"],
                    end_month=None,
                    separation_year=r["separation"],
                    separation_month=None,
                    how_ended=r["how"],
                    last_known_status="married",
                    most_recent_report_year=2023,
                    n_marriages=int(r["marriage"]),
                    n_records=1,
                    is_marriage=r["marriage"],
                )
            )
    frame = pd.DataFrame(rows)
    whole(
        frame,
        *"birth_year birth_month marriage_order spouse_person_id start_year "
        "start_month end_year end_month separation_year separation_month "
        "most_recent_report_year n_marriages".split(),
    )
    for c in ("sex", "how_ended", "last_known_status"):
        frame[c] = frame[c].astype("string")
    return frame


def pay_frame(world, clean):
    rows = [
        dict(person_id=p, period=y, earnings=v, age=a, earnings_acc=0,
             role="head", weight=1.0)
        for p, record in world.pay.items()
        for y, v, a in record
        if v is not None or not clean
    ]
    frame = pd.DataFrame(rows)
    for c in ("earnings", "age"):
        frame[c] = frame[c].astype("float64")
    return frame


def index_of(world, holes=()):
    """An invented wage index with uneven growth."""
    rng, out, level = np.random.default_rng(77), {}, 2800.0
    for year in range(1951, 2061):
        out[year] = level
        level *= 1 + float(rng.uniform(-0.02, 0.11))
    return {y: v for y, v in out.items() if y not in holes}


def opening_population(world, params, exercise):
    seed = invented.invented_psid2010_inputs(seed=7)
    anchor = pd.DataFrame(
        [
            dict(person_id=p, interview=i + 1, sequence=1, relationship=10,
                 age=a["age"], reported_birth_year=None, weight=a["weight"])
            for i, (p, a) in enumerate(world.anchor.items())
        ]
    )
    whole(anchor, "reported_birth_year")
    deaths = pd.DataFrame(
        [
            dict(person_id=p, sex=s, death_status="not_deceased",
                 death_year=None, death_year_lo=None, death_year_hi=None)
            for p, s in world.sex.items()
        ]
    )
    whole(deaths, "death_year", "death_year_lo", "death_year_hi")
    raw = replace(
        seed,
        anchor=anchor,
        death_records=deaths,
        marriage_history=history_frame(world),
        observed_earnings=pay_frame(world, clean=False),
        provenance={},
    )
    built = psid2010.build_psid2010_cohort(raw)
    base = invented_inputs(7)
    data = replace(
        base,
        params=params,
        cohort=replace(
            base.cohort,
            persons=built.persons,
            careers=opening._careers(built),
        ),
    )
    row, config = (
        ("R0", TrackAConfig()) if exercise == "cola" else ("F0", FRA68Config())
    )
    replay = SimpleNamespace(
        exercise=exercise,
        benefit_rows={row: built.persons},
        result={"rows": {row: {"tabulation": {}}}},
    )
    return cr.people(replay, data, config=config, raw_inputs={2011: raw}), raw


def cut_population(world, params):
    ids = list(world.kind)
    rng = np.random.default_rng(5)
    births = {p: oracle.birth_year(p, world.pay, world.history) for p in ids}
    ids = [p for p in ids if births[p] is not None]
    members = pd.DataFrame(
        dict(
            observation_id=[f"{p}:67" for p in ids],
            person_id=ids,
            family_unit_id=[f"f{p}" for p in ids],
            weight=[world.anchor[p]["weight"] for p in ids],
            sex=["male" if i % 2 else "female" for i in range(len(ids))],
            marital_status_4="divorced",
            birth_year=[births[p] for p in ids],
            stratum=1,
            cluster=1,
        )
    )
    adjusted = pd.DataFrame(
        dict(
            observation_id=members.observation_id,
            poor_baseline=rng.random(len(ids)) < 0.2,
            poor_reform=rng.random(len(ids)) < 0.3,
        )
    )
    years = members.birth_year + rng.integers(66, 68, len(ids))
    cr._cut_attributes = lambda m: pd.DataFrame(
        dict(
            observation_id=m.observation_id,
            income_year=years.to_numpy(),
            race_ethnicity_report4=None,
            education_years=12,
        )
    )
    replay = SimpleNamespace(
        members=members, adjusted=adjusted, design=None,
        result=dict(tabulation={}),
    )
    inputs = SimpleNamespace(
        marriage_history=history_frame(world),
        observed_earnings=pay_frame(world, clean=True),
    )
    return cr.people(replay, inputs, params=params)


def same(a, b):
    if a is None or pd.isna(b):
        return a is None and pd.isna(b)
    return abs(a - b) <= 1e-10 * max(1.0, abs(a))


def compare(name, pop, expected, world, reading="page"):
    """Each person, option by option. ``expected`` is by person."""
    main = None
    DUMP[name] = dict(pool=pop.pool, frame=pop.frame, kinds=dict(world.kind))
    for option in oracle.OPTIONS:
        label = cr.MAIN if option == "main" else option
        values = cr._averaged(pop, label, main if label == cr.ALL else None)
        if option == "main":
            main = values
        DUMP[name][option] = values
        rows = values.set_index("person_id")
        assert set(rows.index) == set(expected), "not the same people"
        wrong, kinds, shown = Counter(), Counter(), []
        told = Counter()
        for person, answer in expected.items():
            want, row = answer[option], rows.loc[person]
            cases = set(want["cases"]) | (
                {8} if want["case8"][reading] else set()
            )
            got = {n for n, c in enumerate(cr.CASES, 1) if row[c]}
            told.update(got)
            bad = [c for c in ("own", "shared") if not same(want[c], row[c])]
            bad += [f"case {n}" for n in sorted(cases ^ got)]
            if bad:
                wrong.update(bad)
                kind = world.kind.get(person, "spouse in the cohort")
                kinds[kind] += 1
                shown.append(
                    (kind, person, bad, want["shared"], row.shared,
                     sorted(cases), sorted(got))
                )
        n = len(expected)
        with_shared = sum(a[option]["shared"] is not None for a in expected.values())
        print(
            f"{name:26} {option:9} people {n}, with a shared average "
            f"{with_shared}, differ {len(shown)}",
            dict(wrong) or "",
        )
        if option == "main" or shown:
            print("    cases found:", dict(sorted(told.items())))
        if shown:
            print("    kinds:", dict(kinds))
            for line in shown[: int(os.environ.get("SHOW", "4"))]:
                print("      ", line)
    return main


def ranks(name, pop, expected, register):
    """The shared fifths of tests 1 and 3, by decade of birth and pooled."""
    made = cr.Assignments(register, pop)
    weights = pop.pool.set_index("person_id").weight.to_dict()
    decade = (pop.pool.set_index("person_id").birth_year // 10).to_dict()
    column = register.groups[cr.SHARED].inputs[0]
    for option in (cr.MAIN, cr.POOLED, cr.ALL, cr.OWN_ONLY):
        source = option if option in (cr.ALL, cr.OWN_ONLY) else "main"
        values = {p: a[source]["shared"] for p, a in expected.items()}
        cells = dict.fromkeys(values, 0) if option == cr.POOLED else decade
        mine = oracle.fifths(values, weights, cells)
        theirs = made.build(cr.SHARED, option).frame.set_index("person_id")
        theirs = theirs[column]
        assert set(theirs.index) == set(values), "ranked people differ"
        off = [
            p
            for p in values
            if (mine.get(p) is None) != bool(pd.isna(theirs[p]))
            or (mine.get(p) is not None and mine[p] != theirs[p])
        ]
        print(f"{name:26} fifths {option:24} ranked {len(mine)}, differ {len(off)}")


def answers(world, index, *, cut=None):
    if cut is None:
        # The cohort takes the year before the wave, less the age at the wave.
        ages = {p: a["age"] for p, a in world.anchor.items() if a["weight"] > 0}
        born = {
            p: oracle.birth_year(p, world.pay, world.history, ages)
            for p in {*world.sex, *world.pay, *world.history}
        }
        pool = {
            p
            for p, a in world.anchor.items()
            if a["weight"] > 0
            and born[p] is not None
            and born[p] <= 1980
            and world.sex[p] != "unknown"
        }
        records = {
            p: oracle.survey_record(rows, born[p], 2010)
            for p, rows in world.pay.items()
        }
        return born, {
            p: oracle.person_result(p, born[p], records, world.history, index)
            for p in pool
        }
    out, by_year = {}, {}
    everything = {p: oracle.yearly(rows) for p, rows in world.pay.items()}
    for person, birth, year in cut:
        if year not in by_year:
            by_year[year] = {
                p: {y: v for y, v in record.items() if y <= year}
                for p, record in everything.items()
            }
        records = by_year[year]
        out[person] = oracle.person_result(
            person, birth, records, world.history, index
        )
    return out


def main():
    register = compared_tables.load_register()
    base = invented_inputs(7).params
    full = index_of(None)
    holed = index_of(None, holes=(1971, 1984, 2007, 2016))
    if ONLY:
        invent.KINDS = tuple(ONLY)
    world = invent.World(SEED, PER_KIND)
    for exercise in ("cola",) if QUICK else ("cola", "fra68"):
        for label, index in (("full index", full), ("four years missing", holed)):
            params = replace(base, nawi=index)
            pop, _ = opening_population(world, params, exercise)
            born, expected = answers(world, index)
            name = f"{exercise}, {label}"
            ranked = set(pop.pool.person_id)
            print(f"{name}: in the pool {len(ranked)}, not in both",
                  [(p, world.kind.get(p), born[p]) for p in ranked ^ set(expected)][:5],
                  "other birth year", sum(
                      born[p] != b for p, b in
                      zip(pop.pool.person_id, pop.pool.birth_year, strict=True)))
            expected = {p: a for p, a in expected.items() if p in ranked}
            compare(name, pop, expected, world)
            if label == "full index":
                ranks(name, pop, expected, register)
            else:
                print("  the plan's list for case 8, without cases 4 and 7:")
                compare(name, pop, expected, world, reading="plan")
    world = invent.World(SEED + 1, PER_KIND, births=(1936, 1945))
    for label, index in (("full index", full), ("four years missing", holed)):
        params = replace(base, nawi=index)
        pop = cut_population(world, params)
        rows = zip(
            pop.pool.person_id, pop.pool.birth_year, pop.pool.income_year,
            strict=True,
        )
        expected = answers(world, index, cut=[tuple(map(int, r)) for r in rows])
        compare(f"uniform_cut, {label}", pop, expected, world)
    if "DUMP" in os.environ:
        Path(os.environ["DUMP"]).write_bytes(pickle.dumps(DUMP))


if __name__ == "__main__":
    main()
