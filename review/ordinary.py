"""Ten invented populations of 3,000: what the file still prints."""

import sys
import time
from collections import Counter
from dataclasses import replace
from itertools import product

import numpy as np
import pandas as pd

from populace_dynamics.group_breakdowns import compared_run as cr
from populace_dynamics.group_breakdowns import compared_tables
from tests.group_breakdowns.test_compared_run import INPUT_SEED, projection

N, DRAWS, FIRST_SPOUSE = 3000, (0, 1), 100_000


def population(base, rng):
    ids = np.arange(1, N + 1)
    birth = rng.integers(1935, 1971, N)
    weight = rng.gamma(2, 1, N)
    # Half marry within the sample, a quarter outside it, a quarter never.
    kind = rng.random(N)
    spouse = np.full(N, -1)
    inside = np.flatnonzero(kind < 0.5)
    inside = rng.permutation(inside)[: len(inside) // 2 * 2]
    spouse[inside[::2]] = ids[inside[1::2]]
    spouse[inside[1::2]] = ids[inside[::2]]
    outside = np.flatnonzero((kind >= 0.5) & (kind < 0.75))
    spouse[outside] = FIRST_SPOUSE + ids[outside]
    start = birth + 25
    for a, b in zip(inside[::2], inside[1::2], strict=True):
        start[a] = start[b] = max(birth[a], birth[b]) + 24
    rows = []

    def marry(person, other, begin, order=1, how="intact", end=None):
        rows.append((person, order, begin, end, how, other))

    for i in np.flatnonzero(spouse >= 0):
        begin = int(start[i]) if rng.random() > 0.03 else None
        other = int(spouse[i])
        if rng.random() < 0.04:
            # The spouse isn't in the survey.
            other = None
        if rng.random() < 0.3 and begin is not None:
            marry(ids[i], other, begin, how="divorce", end=begin + 12)
            if rng.random() < 0.05:
                marry(ids[i], other, begin + 8, order=2)
        else:
            marry(ids[i], other, begin)
        if spouse[i] >= FIRST_SPOUSE and rng.random() < 0.9:
            theirs = int(ids[i]) if rng.random() < 0.97 else None
            marry(int(spouse[i]), theirs, int(start[i]))
    history = pd.DataFrame(
        rows,
        columns=[
            "person_id",
            "marriage_order",
            "start_year",
            "episode_end_year",
            "how_ended",
            "spouse_person_id",
        ],
    )
    for name in ("start_year", "episode_end_year", "spouse_person_id"):
        history[name] = history[name].astype("Int64")
    history["separation_year"] = pd.array([pd.NA] * len(history), "Int64")
    with_history = set(ids[rng.random(N) > 0.06]) | set(
        history.person_id[history.person_id >= FIRST_SPOUSE]
    )
    history = history[history.person_id.isin(with_history)]
    # Everybody has a stretch of years on record with some holes.
    pay = []
    people = [(p, b) for p, b in zip(ids, birth, strict=True)]
    people += [
        (int(s), int(b))
        for s, b in zip(spouse, birth, strict=True)
        if s >= FIRST_SPOUSE and rng.random() < 0.85
    ]
    for person, born in people:
        if rng.random() < 0.03:
            continue
        years = np.arange(max(1968, born + 22), 2011)
        if rng.random() < 0.2:
            years = years[rng.random(len(years)) < 0.9]
        if rng.random() < 0.2:
            years = years[years > rng.integers(1970, 2000)]
        level = rng.lognormal(10, 0.8)
        for year in years:
            amount = 0 if rng.random() < 0.1 else level * rng.lognormal(0, 0.3)
            pay.append((person, year, amount))
    careers = pd.DataFrame(pay, columns=["person_id", "year", "earnings"])
    pool = pd.DataFrame(
        dict(person_id=ids, birth_year=birth, weight=weight)
    ).assign(birth_cohort=lambda t: cr.lm.ten_year_birth_cohort(t.birth_year))
    part = base.config.components[0]
    frames = []
    for draw in DRAWS:
        alive = rng.random(N) < np.clip(1.45 - (2030 - birth) / 100, 0.2, 0.9)
        paid = rng.uniform(1, 2, N) * alive
        frame = pool.drop(columns="birth_cohort").assign(
            family_unit_id=ids // 2,
            age=2030 - birth,
            draw=draw,
            beneficiary_base=alive,
            beneficiary_reform=alive,
            benefit_base=paid,
            benefit_reform=paid * 0.9,
        )
        frame["benefit_components"] = [
            {part: dict(base=a, reform=0.9 * a)} for a in paid
        ]
        frames.append(frame)
    return replace(
        base,
        frame=pd.concat(frames, ignore_index=True),
        pool=pool,
        careers=careers,
        marriages=(history, with_history),
    )


def reachable(lines, people):
    """Whether sums and differences of the shares give 1 to 99 people."""
    known = np.unique(np.array(lines, dtype=int), axis=0)
    kinds, place = np.unique(known, axis=1, return_inverse=True)
    counts = [np.bincount(place.reshape(-1), p) for p in people]
    if len(kinds) > 9:
        kinds = kinds[:9]
    times = np.array(list(product((-1, 0, 1), repeat=len(kinds))))
    sums = times @ kinds
    sums = sums[np.isin(sums, (0, 1)).all(axis=1)]
    return any(((sums @ c > 0) & (sums @ c < 100)).any() for c in counts)


def main():
    register = compared_tables.load_register()
    data, raws = projection.build_invented_inputs(INPUT_SEED)
    config = projection.TrackAConfig(draw_indices=DRAWS)
    projection.run_track_a(data, config=config)
    replay = projection.reproduce_cola(data, config=config)
    base = cr.people(replay, data, config=config, raw_inputs=raws)
    cr._check_age = lambda *args: None
    settings = cr.SETTINGS["cola"]
    dropped, withheld, few = Counter(), Counter(), Counter()
    for seed in range(int((sys.argv + ["10"])[1])):
        began = time.time()
        pop = population(base, np.random.default_rng([1224, seed]))
        results = cr.tabulate(pop, settings, register)
        marks = cr.suppress(results)
        document = cr.public_document(results, marks, register)
        try:
            cr.check_public(document, results, register)
            stop = ""
        except Exception as error:
            stop = f"STOPS: {error}"
        entry = document["tables"][cr.FIG3]
        gone = list(entry["not_printed"].get(cr.SHARED, {}))
        # An old rule looks at each row, the new one at all rows together.
        why = {
            name: "by row" if marks.dropped[cr.SHARED, name] else "together"
            for name in gone
        }
        dropped.update(why.items())
        shown, notes = [], []
        for item in entry["groups"]:
            block = next(
                b
                for b in results.blocks
                if b.group == cr.SHARED and b.option == item["option"]
            )
            for name, share in item["left_out_percent"].items():
                if share == cr.WITHHELD:
                    withheld[item["option"], name] += 1
                    notes.append((item["option"], name))
                elif share == cr.FEW:
                    few[item["option"], name] += 1
                else:
                    shown.append(block.lines[name])
        sample = results.sample
        paid = np.logical_or.reduce(sample.recipients)
        shown = [paid] + [m & paid for m in shown]
        people = [d.astype(int) for d in sample.recipients]
        main_shares = [
            v if not isinstance(v, str) else v.split()[0]
            for v in entry["groups"][0]["left_out_percent"].values()
        ]
        hidden = sum(
            "reason" in r for g in entry["groups"] for r in g["rows"]
        )
        print(
            seed,
            "main shares",
            main_shares,
            "dropped",
            why,
            "withheld",
            [n for o, n in notes if o == cr.MAIN],
            "hidden rows",
            hidden,
            "small group shown",
            reachable(shown, people),
            stop,
            f"{time.time() - began:.0f} s",
            flush=True,
        )
    print("options dropped, of 10:", dict(dropped))
    print("shares withheld, of 10:", dict(withheld))
    print("shares of few people, of 10:", dict(few))


main()
