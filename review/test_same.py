"""Digests of what must not move, from the fixtures of the program's tests."""

import copy
import hashlib
import os
import pickle

import pandas as pd

from tests.group_breakdowns import test_compared_run as program
from tests.group_breakdowns.test_compared_run import (  # noqa: F401
    cut,
    cut_inputs,
    inputs,
    minimum_parent,
    poverty,
    projected,
    register,
)

cr = program.cr


def digest(value):
    if isinstance(value, pd.DataFrame):
        value = value.to_csv(index=False, float_format="%.17g")
    return hashlib.sha256(repr(value).encode()).hexdigest()[:12]


def write(name, value):
    with open(os.environ["DIGESTS"], "a") as file:
        file.write(f"{name} {digest(value)}\n")


def blocks(name, results):
    for b in results.blocks:
        label = f"{name} | {b.table} | {b.group} | {b.option}"
        for c in b.cells:
            write(f"{label} | {c.key}", (c.counts, c.estimates))
        write(f"{label} | left out", (b.left_out, b.low_coverage))
    write(f"{name} | not computed", results.omitted)


def test_projections(projected, register):
    config, parent, replay, pop = projected
    name = replay.exercise
    write(f"{name} | benefits", pop.frame)
    write(f"{name} | pool", pop.pool)
    write(f"{name} | parent", sorted(parent["rows"]))
    write(f"{name} | index", sorted(pop.params.nawi.items()))
    write(f"{name} | careers", pop.careers)
    blocks(name, cr.tabulate(pop, cr.SETTINGS[name], register))


def test_cut(poverty):
    pop, results = poverty
    write("cut | people", pop.frame)
    write("cut | pool", pop.pool)
    write("cut | careers", pop.careers)
    blocks("cut", results)


def test_minimum(minimum_parent, register):
    document = copy.deepcopy(minimum_parent.document)
    made = cr.minimum_blocks(document, register)
    results = cr.Results(cr.SETTINGS["minimum_benefit"], made, None, {})
    blocks("minimum", results)
    marks = cr.suppress(results)
    printed = cr.public_document(results, marks, register)
    for key, value in printed.items():
        write(f"minimum | printed | {key}", value)
