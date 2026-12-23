"""Give inputs made for each change that no test notices to the module with
and without the change, and say what is told apart.

usage: probe.py ct|sg
"""
import importlib.util
import json
import multiprocessing
import sys
import tempfile
from copy import deepcopy
from dataclasses import replace
from math import inf, nan
from pathlib import Path

import numpy as np
import pandas as pd
import mutants
from mutants import FILES, SRC, install, listed

DTYPES = ["int8", "int64", "uint64", "float16", "float32", "float64", "Int64", "UInt64", "Float32", "Float64", "category"]


def tests(short):
    """The test file as a module, for its helpers."""
    path = FILES[short][1]
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def shown(found):
    """What a call gave, as plain text."""
    if hasattr(found, "assignment"):
        a = found.assignment
        return repr((a.long.to_dict("list"), a.dimension_summaries, a.key_digest, found.provenance, found.scheme.scheme_id))
    if hasattr(found, "frame"):
        frame = found.frame
        return repr((frame.astype(object).to_dict("list"), list(frame.index), found.key, found.rule, found.choices))
    return repr(found)


def outcome(call):
    try:
        return "taken", shown(call()), ""
    except Exception as error:
        return type(error).__name__, "", str(error)


def register_inputs(t, tmp):
    """(name, call) for the loader and the extract check."""
    for i, (where, says, *changes) in enumerate(t.DAMAGE):
        yield f"damage {i} {says}", lambda c=changes: t.load(t.edited(*c), tmp)
    for name, changes in t.ALLOWED.items():
        yield f"allowed {name}", lambda c=changes: t.load(t.edited(*c), tmp)
    for source in t.RAW["sources"]:
        yield f"extract {source}", lambda s=source: t.check(tmp, t.RAW, s, t.extract(t.RAW, s))
    for key, table in t.RAW["tables"].items():
        def look(change, key=key, table=table):
            block = t.label_line(t.RAW, table)
            change(block)
            source = table["source"]
            return t.check(tmp, t.RAW, source, t.extract(t.RAW, source, **{key: block}))
        def columns(new):
            def change(block):
                first = block["columns"][0]
                good = first["labels"] if isinstance(first, dict) else block["columns"]
                block["columns"] = new(good)
            return change
        for name, change in t.LABEL_DAMAGE.items():
            yield f"{key} {name}", lambda c=change, f=look: f(c)
        for name, new in {
            "cited block of columns first": lambda good: [{"labels": good}, {"labels": ["x"]}],
            "cited block of columns last": lambda good: [{"labels": ["x"]}, {"labels": good}],
            "block of columns, then a label": lambda good: [{"labels": good}, "x"],
            "label, then a block of columns": lambda good: ["x", {"labels": good}],
        }.items():
            yield f"{key} {name}", lambda n=new, f=look, c=columns: f(c(n))
        def blank(key=key, table=table):
            source = table["source"]
            content = "\n".join(t.extract(t.RAW, source)).encode()
            digest = t.sha256(content).hexdigest()
            register = t.load(t.edited((f"sources.{source}.sha256", digest)), tmp)
            bare = replace(register.tables[key], statistic="")
            register = replace(register, tables=dict(register.tables) | {key: bare})
            return t.ct.check_against_extract(register, source, content)
        yield f"{key} register made by hand with a blank statement", blank
    two = [(f"tables.{t.MINIMUM}.groups", [t.MEN, "second"]), ("groups.second", t.RAW["groups"][t.MEN])]
    yield "two groups under a year", lambda: t.check(tmp, t.edited(*two), t.RAW["tables"][t.MINIMUM]["source"], t.extract(t.edited(*two), t.RAW["tables"][t.MINIMUM]["source"], **{t.MINIMUM: t.label_line(t.RAW, t.RAW["tables"][t.MINIMUM])}))


def stored(values):
    """The values as cells, and in each dtype that takes them."""
    out = np.empty(len(values), dtype=object)
    out[:] = values
    yield "object", pd.Series(out, dtype=object)
    for dtype in DTYPES:
        try:
            yield dtype, pd.Series(values, dtype=dtype)
        except Exception:
            continue


NUMBERS = [0, 120, 121, -1, 2**51, 2**51 + 1, -(2**51), -(2**51) - 1, 2**52, -(2**52), 3**51, -(3**51), 2**53 + 1, 2**60 + 1, 2**63, 2**64 - 1, 2.5, nan, inf, -inf, None]


def group_inputs(s, tmp):
    """(name, call) for the builders and the assigner."""
    sg = s.sg
    figure = s.FIGURE_2, {}, None
    for v in NUMBERS:
        for name, series in stored([v, 50, 70]):
            people = pd.DataFrame({"person_id": [1, 2, 3], "age": series})
            yield f"age {v} {name}", lambda p=people: s.assign(figure, p, ())
            sample = pd.DataFrame({"person_id": [1, 2, 3], s.OWN_VALUE: series, s.WEIGHT: 1})
            yield f"value {v} {name}", lambda p=sample: s.build(s.OWN, {"population": p}, {}, None)
            sample = pd.DataFrame({"person_id": [1, 2, 3], s.OWN_VALUE: 1, s.WEIGHT: series})
            yield f"weight {v} {name}", lambda p=sample: s.build(s.OWN, {"population": p}, {}, None)
    for values in ([1, 2, 3], [None, None, None], ["male", "female", None], ["male", 1, 2], [1, 2, "male"]):
        for name, series in stored(values):
            people = pd.DataFrame({"person_id": [1, 2, 3], "sex": series})
            yield f"sex {values} {name}", lambda p=people: s.assign((s.TABLE_6, {}, None), p, ())
    mixed = [["a", 1, 2], [1, 2, "a"], ["a", "b", "c"], ["a", "b", " "], [1, 2, None], [None, 1, 2], [1.0, 2.0, 3.0]]
    mixed += [[v, 5, 6] for v in (2**63, 2**64 - 1, 2**64, -(2**63), -(2**63) - 1)]
    case, plain = s.small(s.FIGURE_3)
    for values in mixed:
        for name, series in stored(values):
            people = pd.DataFrame({"person_id": series, "age": 50})
            yield f"id {values} {name}", lambda p=people: s.assign(figure, p, ())
            sample = pd.DataFrame({"person_id": series, s.SHARED_VALUE: [1, 2, 3], s.WEIGHT: 1, "birth_cohort": 1})
            for i, other in enumerate((values, values[::-1], [str(v) for v in values], [5, 6, 7])):
                cells = next(stored(other))[1]
                def joined(p=sample, q=pd.DataFrame({"person_id": cells}), case=case):
                    return s.run(case, {"population": p, "people": q})
                yield f"join {values} {name} to {i} {other}", joined
    scenes = {t: s.small(t) for t in (s.TABLE_19, s.TABLE_21, s.TABLE_6, s.FIGURE_3)}
    for table, (case, plain) in scenes.items():
        frames = s.frames_of(plain)
        yield f"scene {table}", lambda c=case, f=frames: s.run(c, f)
        for key in ((), []):
            yield f"key {key} {table}", lambda c=case, f=frames, k=key: s.run(c, f, k)
        less = frames | {p: f.iloc[1:] for p, f in frames.items() if p != "people"}
        yield f"fewer in the sample {table}", lambda c=case, f=less: s.run(c, f)
        numbered = s.changed(plain, "people", person_idx=plain["people"]["person_id"][::-1])
        numbered = s.frames_of(numbered)
        yield f"key named person_idx {table}", lambda c=case, f=numbered: s.run(c, f, ("person_idx", "person_id"))
        taken = s.changed(plain, "people", **{g: [None] * s.PEOPLE for g in s.TABLES[table]["groups"]})
        taken = s.frames_of(taken)
        yield f"working name {table}", lambda c=case, f=taken: s.run(c, f).assignment.columns
    (_, choices, rule), plain = scenes[s.TABLE_19]
    for a, b in ((121, 121), (121, 120), (120, 121), (120, 120), (121, 122)):
        share = rule.min_observed_percent
        yield f"rule {a} {b}", lambda a=a, b=b: s.schemed((s.TABLE_19, choices, sg.YearsRule(a, b, share))).scheme_id
    labor = s.own(s.LABOR, choices)
    alone = s.frames_of(s.changed(plain, "people", other=[*range(s.PEOPLE)]))
    yield "labor key without person_id", lambda: s.build(s.LABOR, alone, labor, rule, ("other",))
    yield "labor key person_idx only", lambda: s.build(s.LABOR, {k: f.rename(columns={"other": "person_idx"}) for k, f in alone.items()}, labor, rule, ("person_idx",))

    def in_register(change, case, frames):
        raw = deepcopy(s.RAW)
        change(raw["groups"])
        path = tmp / "other.json"
        path.write_text(json.dumps(raw))
        old, s.REGISTER = s.REGISTER, s.load_register(path)
        try:
            return s.run(case, frames)
        finally:
            s.REGISTER = old

    frames = s.frames_of(plain)
    two = lambda g: g[s.LABOR]["unclassified"].append("another")
    yield "register with two unclassified labor codes", lambda: in_register(two, scenes[s.TABLE_19][0], frames)
    others = s.frames_of(scenes[s.FIGURE_3][1])
    fifth = lambda g: g[s.FIGURE_FIFTHS]["inputs"].append("another")
    yield "register with a fifth of two inputs", lambda: in_register(fifth, scenes[s.FIGURE_3][0], others)
    band = lambda g: g["details_matter_age"]["inputs"].append("education_years")
    yield "register with an age band of two inputs", lambda: in_register(band, figure, frames)
    a_rule = sg.YearsRule(1, 2)
    yield "rule in a set", lambda: len({a_rule, sg.YearsRule(1, 2)})
    yield "rule set anew", lambda: setattr(sg.YearsRule(1, 2), "first_age", 3)
    built = s.build(s.LABOR, frames, labor, rule)
    yield "Built set anew", lambda: setattr(built, "rule", None)
    yield "TableGroups set anew", lambda: setattr(s.assign(figure, frames["people"], ()), "provenance", None)


def answers(short, source):
    install(FILES[short][0], source)
    module = sys.modules[f"populace_dynamics.group_breakdowns.{FILES[short][0]}"]
    TESTS.RNG = np.random.default_rng(7)
    setattr(TESTS, short, module)
    tmp = Path(tempfile.mkdtemp())
    make = register_inputs if short == "ct" else group_inputs
    out = {}
    for name, call in make(TESTS, tmp):
        TESTS.RNG = np.random.default_rng(8)
        assert name not in out, name
        out[name] = outcome(call)
        TESTS.RNG = np.random.default_rng(9)  # what is built next is the same
    return out


def compare(item):
    label, source = item
    try:
        new = answers(SHORT, source)
    except Exception as error:
        return f"{label} => the probe broke: {error!r}"
    assert new.keys() == OLD.keys()
    differ = [n for n in OLD if OLD[n][:2] != new[n][:2]]
    words = [n for n in OLD if OLD[n][:2] == new[n][:2] and OLD[n][2] != new[n][2]]
    said = f"{label} => {len(OLD)} inputs, {len(differ)} told apart, {len(words)} by a message's words only"
    for n in differ[:4]:
        said += f"\n     apart: {n}: {OLD[n][0]} {OLD[n][2][:60]} -> {new[n][0]} {new[n][2][:60]}"
    for n in words[:1]:
        said += f"\n     words: {n}: {OLD[n][2][:70]} -> {new[n][2][:70]}"
    return said


SHORT = sys.argv[1]
TESTS = tests(SHORT)
SOURCE = (SRC / f"{FILES[SHORT][0]}.py").read_text()
OLD = answers(SHORT, SOURCE)
taken = sum(v[0] == "taken" for v in OLD.values())
print(f"probe {SHORT}: {len(OLD)} inputs, {taken} taken, {len(OLD) - taken} refused or in error")
kinds = {}
for v in OLD.values():
    kinds[v[0]] = kinds.get(v[0], 0) + 1
print(kinds)
with multiprocessing.get_context("fork").Pool(4) as pool:
    work = [("0 control", SOURCE), *listed(SHORT, "rest", SOURCE)]
    for line in sorted(pool.map(compare, work, chunksize=1), key=lambda x: int(x.split()[0])):
        print(line)
