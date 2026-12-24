"""Person by person: the program against the slow calculation, with losses."""

import os
import sys
from collections import Counter
from dataclasses import replace

import invent3
import oracle3

sys.modules["oracle"], sys.modules["invent"] = oracle3, invent3

import compare1 as c  # noqa: E402
import pandas as pd  # noqa: E402

cr = c.cr
FAULT = os.environ.get("FAULT", "")
real_rule, real_careers = cr._without_losses, cr.psid2010._careers
real_births = cr.derive_birth_years
if FAULT == "missing":  # A loss is a year without an answer.
    cr._without_losses = lambda pay: pay[~(pay.earnings < 0)]
elif FAULT == "size":  # A loss counts as pay.
    cr._without_losses = lambda pay: pay.assign(earnings=pay.earnings.abs())
elif FAULT == "late":  # Zero only after skipped years are filled in.
    cr._without_losses = lambda pay: pay

    def clipped(*a):
        out = real_careers(*a)
        return out.assign(earnings=out.earnings.clip(lower=0))

    cr.psid2010._careers = clipped
elif FAULT == "wave":  # No birth year from the age in the wave.
    cr.derive_birth_years = lambda *a, **kw: real_births(
        *a, **{**kw, "seed_coordinates": None}
    )


def mix(world, expected, cut):
    """How many of the compared people the page's three kinds cover."""
    ages = {p: a["age"] for p, a in world.anchor.items() if a["weight"] > 0}
    told = Counter()
    for p in expected:
        linked = {r["spouse"] for r in world.history.get(p, ())} - {None}
        out = linked if cut else linked - set(expected)
        told["own loss"] += p in world.lost
        told["linked spouse with a loss"] += any(s in world.lost for s in out)
        if cut:
            continue
        told["paid spouse outside the cohort"] += any(
            any(v is not None for _, v, _ in world.pay.get(s, ())) for s in out
        )
        for name, who in (("own", {p}), ("spouse's", out)):
            told[f"{name} birth year only from the wave's age"] += any(
                oracle3.birth_year(s, world.pay, world.history) is None
                and oracle3.birth_year(s, world.pay, world.history, ages)
                for s in who
            )
        told["shared average, spouse with a loss in the cohort's years"] += (
            expected[p]["main"]["shared"] is not None
            and any(
                y <= 2010 for s in out for y in world.lost.get(s, ())
            )
        )
    print("   of these:", dict(told))


def moved(world, answer):
    """Who has another average than with the loss as an unknown year?"""
    kept = world.pay
    world.pay = {
        p: [(y, None if v is not None and v < 0 else v, a) for y, v, a in rows]
        for p, rows in kept.items()
    }
    other = answer(world)
    world.pay = kept
    return other


def labor(pop, world, register):
    """Test 2's years of work, counted from the invented answers."""
    made = cr.Assignments(register, pop)
    low, high = register.groups[cr.LABOR].inputs
    for option in (cr.MAIN, cr.BOUNDS):
        rows = made.build(cr.LABOR, option).frame
        off = lossy = 0
        for person, birth, last, a, b in zip(
            pop.pool.person_id, pop.pool.birth_year, pop.pool.income_year,
            rows[low], rows[high], strict=True,
        ):
            year = oracle3.yearly(world.pay.get(person, ()))
            seen = [v for y, v in year.items() if birth + 22 <= y <= min(birth + 62, last)]
            n, worked = len(seen), sum(v > 0 for v in seen)
            if last < birth + 62 or (option == cr.MAIN and 2 * n < 41):
                want = None, None
            elif option == cr.MAIN:
                want = (41 * worked // n,) * 2
            else:
                want = worked, worked + 41 - n
            got = tuple(None if pd.isna(x) else int(x) for x in (a, b))
            off += got != want
            lossy += person in world.lost
        print(f"   years of work, {option}: people {len(rows)}, with a loss {lossy}, differ {off}")


def cut_fifths(pop, expected, register):
    made = cr.Assignments(register, pop)
    weights = pop.pool.set_index("person_id").weight.to_dict()
    for group, value in ((cr.OWN, "own"), (cr.COUPLE, "shared")):
        for option in (cr.MAIN, cr.ALL, cr.OWN_ONLY):
            if value == "own" and option == cr.OWN_ONLY:
                continue
            source = "main" if option == cr.MAIN else option
            values = {p: a[source][value] for p, a in expected.items()}
            mine = oracle3.fifths(values, weights, dict.fromkeys(values, 0))
            rows = made.build(group, option).frame
            # The program ranks one income year after the other, so go by key.
            people = [int(o.split(":")[0]) for o in rows.observation_id]
            theirs = dict(zip(people, rows[register.groups[group].inputs[0]], strict=True))
            off = sum(
                (mine.get(p) is None) != bool(pd.isna(theirs[p]))
                or (mine.get(p) is not None and mine[p] != theirs[p])
                for p in values
            )
            print(f"   fifths, {value}, {option}: ranked {len(mine)}, differ {off}")


def main():
    register = c.compared_tables.load_register()
    base = c.invented_inputs(7).params
    full = c.index_of(None)
    holed = c.index_of(None, holes=(1971, 1984, 2007, 2016))
    n, seed = int(os.environ.get("PER_KIND", "2")), int(os.environ.get("SEED", "31"))
    parts = os.environ.get("PARTS", "cola fra68 cut").split()
    indexes = (("full index", full), ("four years missing", holed))
    if "QUICK" in os.environ:
        indexes = indexes[:1]
    world = invent3.World(seed, n)
    for exercise in parts:
        if exercise == "cut":
            continue
        for label, index in indexes:
            pop, _ = c.opening_population(world, replace(base, nawi=index), exercise)
            born, expected = c.answers(world, index)
            name = f"{exercise}, {label}"
            ranked = set(pop.pool.person_id)
            births = zip(pop.pool.person_id, pop.pool.birth_year, strict=True)
            print(f"{name}: people {len(ranked)}, only in one of the two {len(ranked ^ set(expected))}, "
                  f"other birth year {sum(born[p] != b for p, b in births)}")
            if label == "full index":
                mix(world, expected, False)
                other = moved(world, lambda w: c.answers(w, index)[1])
                print("   shared average differs from a loss as an unknown year:",
                      sum(other[p]["main"]["shared"] != expected[p]["main"]["shared"] for p in expected))
            c.compare(name, pop, expected, world)
            if label == "full index":
                c.ranks(name, pop, expected, register)
    if "cut" not in parts:
        return
    world = invent3.World(seed + 1, n, births=(1936, 1945))
    for label, index in indexes:
        pop = c.cut_population(world, replace(base, nawi=index))
        rows = [tuple(map(int, r)) for r in zip(
            pop.pool.person_id, pop.pool.birth_year, pop.pool.income_year, strict=True)]
        expected = c.answers(world, index, cut=rows)
        print(f"uniform_cut, {label}: people {len(rows)}")
        if label == "full index":
            mix(world, expected, True)
        c.compare(f"uniform_cut, {label}", pop, expected, world)
        if label == "full index":
            labor(pop, world, register)
            cut_fifths(pop, expected, register)


if __name__ == "__main__":
    main()
