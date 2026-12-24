"""Write what the program makes of the invented people, for a comparison."""

import hashlib
import json
import os

import pandas as pd

from tests.group_breakdowns.test_compared_run import (  # noqa: F401
    cr,
    cut,
    cut_inputs,
    cut_settings,
    fuller_people,
    inputs,
    poverty,
    projected,
    register,
)


def digest(value):
    if isinstance(value, pd.DataFrame):
        value = value.astype(str).to_csv()
    return hashlib.sha256(repr(value).encode()).hexdigest()[:12]


def write(name, results, pop):
    lines = [
        f"{name} people {digest(pop.frame.drop(columns='benefit_components', errors='ignore'))}",
        f"{name} benefits {digest(pop.frame.get('benefit_components', pd.Series(dtype=float)).tolist())}",
        f"{name} ranked {digest(pop.pool)}",
        f"{name} careers {digest(pop.careers.reset_index(drop=True))}",
    ]
    for b in results.blocks:
        rows = [(c.key, c.counts, c.estimates) for c in b.cells]
        place = f"{name} {b.table} {b.group} {b.option}"
        lines.append(f"{place} rows {digest(rows)}")
        lines.append(f"{place} left out {json.dumps(b.left_out)}")
    marks = cr.suppress(results)
    lines.append(f"{name} dropped {sorted(marks.dropped)}")
    lines.append(f"{name} withheld {sorted(getattr(marks, 'withheld', []))}")
    with open(os.environ["DIGESTS"], "a") as file:
        file.write("\n".join(lines) + "\n")


def test_projections(projected, register):  # noqa: F811
    *_, replay, pop = projected
    results = cr.tabulate(pop, cr.SETTINGS[replay.exercise], register)
    write(replay.exercise, results, pop)


def test_cut(poverty, register):  # noqa: F811
    pop, results = poverty
    write("cut", results, pop)
    more = fuller_people(pop)
    write("cut fuller", cr.tabulate(more, cut_settings(), register), more)


def test_same_people_in_both_projections(inputs, register):  # noqa: F811
    from tests.group_breakdowns.test_compared_run import projection

    data, raw = inputs
    printed, people = [], []
    for name, run, config in (
        ("cola", (projection.run_track_a, projection.reproduce_cola), projection.TrackAConfig),
        ("fra68", (projection.run_fra68, projection.reproduce_fra68), projection.FRA68Config),
    ):
        config = config(draw_indices=(0, 1))
        original, repeat = run
        original(data, config=config)
        replay = repeat(data, config=config)
        pop = cr.people(replay, data, config=config, raw_inputs=raw)
        sample = cr.Sample.from_population(pop)
        some = sample.recipients[0] | sample.recipients[1]
        people.append(sorted(map(tuple, pop.frame.loc[some, ["draw", "person_id"]].to_numpy().tolist())))
        results = cr.tabulate(pop, cr.SETTINGS[name], register)
        printed.append([(b.option, b.left_out) for b in results.blocks if b.group == cr.SHARED])
        current = [d.sum() for d in sample.domains]
        print(name, "people counted by draw and policy", current)
    print("same recipients", people[0] == people[1], len(people[0]))
    print("same shares left out", printed[0] == printed[1])
