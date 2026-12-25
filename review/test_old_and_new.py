"""The same made-up people through the old program and the new one."""
import importlib.util
from dataclasses import fields
from pathlib import Path

import numpy as np
import pytest
import test_compared_run as t
from test_compared_run import cut, cut_inputs, inputs, projected, register  # noqa: F401

from populace_dynamics.group_breakdowns import compared_run as cr

spec = importlib.util.spec_from_file_location(
    "old_compared_run", Path("review/old_compared_run.py").resolve()
)
old = importlib.util.module_from_spec(spec)
import sys

sys.modules["old_compared_run"] = old
spec.loader.exec_module(old)
two_tests = pytest.mark.parametrize("test", ("cola", "fra68"))
KEPT = [f.name for f in fields(cr.Population)]


def as_old(pop):
    return old.Population(**{name: getattr(pop, name) for name in KEPT})


def compare(test, before, after, register, patch):
    """Everybody's fields, averages and groups, and every unmerged row."""
    for name in ("frame", "pool", "careers"):
        assert getattr(before, name).equals(getattr(after, name)), name
    assert before.marriages[0].equals(after.marriages[0])
    assert before.marriages[1] == after.marriages[1]
    assert before.tabulation == after.tabulation
    one, two = old._averaged(before, old.MAIN, None), cr._averaged(after)
    assert two.equals(one[list(two)])
    a, b = old.Assignments(register, before), cr.Assignments(register, after)
    sorted_people = 0
    for table in cr.SETTINGS[test]["tables"]:
        first, second = a.assign(table, old.MAIN), b.assign(table)
        for group in cr._groups(register, table):
            if (group, old.MAIN) in a.built:
                assert a.built[group, old.MAIN].frame.equals(b.built[group].frame)
            for key in cr._rows(register, group):
                assert np.array_equal(first.mask(group, key), second.mask(group, key))
                sorted_people += int(second.mask(group, key).sum())
    settings = cr.SETTINGS[test]
    theirs = {
        (block.table, block.group, i): cell
        for block in old.tabulate(before, settings, register).blocks
        if block.option == old.MAIN
        for i, cell in enumerate(block.cells)
    }
    same = {}
    for forced in (False, True):
        with pytest.MonkeyPatch.context() as p:
            if forced:
                t.every_row(p)
            results = cr.tabulate(after, settings, register)
        for block in results.blocks:
            for cell in block.cells:
                parts = [i for i in cell.row.parts if i != cr.WITHOUT]
                if len(parts) != 1:
                    continue
                other = theirs[block.table, block.breakdown.group, parts[0]]
                counted = np.logical_or.reduce(results.sample.counted)
                if not np.array_equal(cell.mask, other.mask & counted):
                    # Somebody without a group is in it, so it's merged.
                    assert cr.WITHOUT in cell.row.parts
                    continue
                assert [(e.statistic, e.value, e.spread, e.gap) for e in cell.estimates] == [
                    (e.statistic, e.value, e.spread, e.gap) for e in other.estimates
                ]
                assert [(c.people, c.families, c.events) for c in cell.counts] == [
                    (c.people, c.families, c.events) for c in other.counts
                ]
                same[forced] = same.get(forced, 0) + 1
    print(f"SAME {test}: {len(two)} people's averages, {sorted_people} places in rows, unmerged rows {same}")
    assert same


def test_invented_projection(projected, inputs, register, monkeypatch):
    config, _, replay, pop = projected
    before = old.people(replay, inputs[0], config=config, raw_inputs=inputs[1])
    compare(replay.exercise, before, pop, register, monkeypatch)


def test_invented_cut(cut, cut_inputs, inputs, register, monkeypatch):
    t.supply_attributes(monkeypatch, cut.members)
    before = old.people(cut, cut_inputs, params=inputs[0].params)
    after = cr.people(cut, cut_inputs, params=inputs[0].params)
    compare("uniform_cut", before, after, register, monkeypatch)
    full = t.fuller_people(after)
    compare("uniform_cut", as_old(full), full, register, monkeypatch)


@two_tests
def test_made_up_projection(test, register, monkeypatch):
    people = (t.cola_people if test == "cola" else t.fra68_people)()
    pop = t.projected_people(*people)
    compare(test, as_old(pop), pop, register, monkeypatch)


def test_made_up_cut(register, monkeypatch):
    pop = t.cut_people(**t.cut_fields())
    compare("uniform_cut", as_old(pop), pop, register, monkeypatch)


def test_table_6():
    settings = cr.SETTINGS["minimum_benefit"]
    document = t.table_6(750, 950)
    blocks = old.minimum_blocks(document, t.compared_tables.load_register())
    (block,) = cr.minimum_results(document, settings).blocks
    theirs = {c.key.capitalize(): c for c in blocks[1].cells}
    for cell in block.cells:
        other = theirs[cell.row.label]
        assert [(e.statistic, e.value, e.spread, e.gap) for e in cell.estimates] == [
            (e.statistic, e.value, e.spread, e.gap) for e in other.estimates
        ]
    print("SAME table 6:", len(block.cells), "rows")
