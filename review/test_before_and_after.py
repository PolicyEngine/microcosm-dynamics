"""The same made-up people through the program before and after the repair."""
import importlib.util
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import pytest
import test_compared_run as t
from test_compared_run import (  # noqa: F401
    cut,
    cut_inputs,
    inputs,
    poverty,
    projected,
    register,
)

from populace_dynamics.group_breakdowns import compared_run as cr

spec = importlib.util.spec_from_file_location(
    "before_compared_run", Path("review/before_compared_run.py").resolve()
)
old = importlib.util.module_from_spec(spec)
sys.modules["before_compared_run"] = old
spec.loader.exec_module(old)
two_tests = pytest.mark.parametrize("test", ("cola", "fra68"))


def first_step(module):
    def choose(breakdown, counts):
        tables = [t_ for t_, b in module.BREAKDOWNS.items() if breakdown in b]
        return tables, next(breakdown.rows())

    return choose


def numbers(cell):
    return (
        (cell.row.label, cell.row.parts, cell.row.source),
        [(c.people, c.families, c.events, c.moves) for c in cell.counts],
        # repr has every digit of a float.
        [
            (e.statistic, repr(e.value), repr(e.spread), repr(e.gap))
            for e in cell.estimates
        ],
    )


def same_blocks(before, after, seen):
    dropped = False
    for a, b in zip(before.blocks, after.blocks, strict=True):
        assert (a.table, a.breakdown.name) == (b.table, b.breakdown.name)
        assert a.under_half == b.under_half
        dropped |= a.under_half and not a.cells
        for one, two in zip(a.cells, b.cells, strict=True):
            assert numbers(one) == numbers(two)
            assert (one.mask is None and two.mask is None) or np.array_equal(
                one.mask, two.mask
            )
            seen["merged" if len(one.row.parts) > 1 else "unmerged"] += 1
    return dropped


def compare(test, pop, register, name):
    fields = {k: getattr(pop, k) for k in pop.__dataclass_fields__}
    copy_ = old.Population(**fields)
    one, two = old._averaged(copy_), cr._averaged(pop)
    assert one.equals(two)
    a, b = old.Assignments(register, copy_), cr.Assignments(register, pop)
    places = 0
    for table in cr.SETTINGS[test]["tables"]:
        first, second = a.assign(table), b.assign(table)
        for group in cr._groups(register, table):
            for key in cr._rows(register, group):
                mask = second.mask(group, key)
                assert np.array_equal(first.mask(group, key), mask)
                places += int(mask.sum())
    seen = Counter()
    for forced in (False, True):
        with pytest.MonkeyPatch.context() as p:
            if forced:
                p.setattr(old, "choose", first_step(old))
                p.setattr(cr, "choose", first_step(cr))
            before = old.tabulate(copy_, old.SETTINGS[test], register)
            after = cr.tabulate(pop, cr.SETTINGS[test], register)
        dropped = same_blocks(before, after, seen)
        texts = [
            m.file_text(m.public_document(r, register))
            for m, r in ((old, before), (cr, after))
        ]
        assert (texts[0] == texts[1]) != dropped
    print(f"SAME {test} {name}: {places} places in groups, rows {dict(seen)}")


def test_invented_projection(projected, register):
    _, _, replay, pop = projected
    compare(replay.exercise, pop, register, "invented survey")


def test_invented_cut(poverty, register):
    pop, _ = poverty
    compare("uniform_cut", pop, register, "invented survey")
    compare("uniform_cut", t.fuller_people(pop), register, "fuller records")


@two_tests
def test_made_up_projection(test, register):
    people = (t.cola_people if test == "cola" else t.fra68_people)()
    compare(test, t.projected_people(*people), register, "made up")
    for seed in range(3):
        rng = np.random.default_rng([77, seed])
        sizes = rng.integers(60, 260, 5)
        people = t.in_fifths(sizes, without=int(rng.integers(0, 300)))
        people["weight"] = np.round(rng.uniform(0.1, 9, len(people)), 3)
        people["age"] = rng.choice(np.arange(50, 86), len(people))
        base = rng.uniform(500, 2000, (3, len(people)))
        base[rng.random(base.shape) < 0.1] = 0
        reform = base * rng.uniform(0.8, 1.02, base.shape)
        pop = t.projected_people(people, base, reform)
        compare(test, pop, register, f"random {seed}")


def test_made_up_cut(register):
    compare(
        "uniform_cut", t.cut_people(**t.cut_fields()), register, "made up"
    )
    for seed in range(4):
        rng = np.random.default_rng([78, seed])
        n = int(rng.integers(450, 1100))
        worked = rng.choice([5.0, 12.0, 16.0, 21.0, np.nan], n)
        pay = np.where(
            np.isnan(worked) & (rng.random(n) < 0.7),
            np.nan,
            rng.permutation(n) + 100.0,
        )
        before = rng.random(n) < 0.15
        pop = t.cut_people(
            n,
            sex=rng.choice(["male", "female"], n),
            marital=rng.choice([*t.MARITAL, "unclassified"], n),
            race=rng.choice(np.array([*t.RACES, None], dtype=object), n),
            school=rng.choice([8.0, 11, 12, 15, 16, 17, np.nan], n),
            worked=worked,
            pay=pay,
            before=before,
            after=before | (rng.random(n) < 0.1),
            weight=np.round(rng.uniform(0, 20, n), 3),
        )
        compare("uniform_cut", pop, register, f"random {seed}")


def test_table_6():
    seen = Counter()
    for people in ((750, 950), (750, 950, 3), (99, 400), (483, 517, 100)):
        document = t.table_6(*people)
        name = "minimum_benefit"
        before = old.minimum_results(document, old.SETTINGS[name])
        after = cr.minimum_results(document, cr.SETTINGS[name])
        assert before.source == after.source
        same_blocks(before, after, seen)
    print("SAME minimum_benefit: rows", dict(seen))
