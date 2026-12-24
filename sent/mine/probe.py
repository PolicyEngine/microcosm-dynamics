"""Trials of the deaths step on invented people."""

import copy
import pickle
import sys
import time
import traceback
import warnings
from dataclasses import replace
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from own_rates import chances

from populace_dynamics.engine.di_entitlement import (
    apply_di_aware_mortality,
    prepare_opening_di_state,
)
from populace_dynamics.engine.di_entitlement_rates import (
    SINGLE_YEAR_AGE_BANDS,
    DIEntitlementSpec,
    load_di_entitlement_rates,
)
from populace_dynamics.engine.loop import PeriodContext, PeriodModules
from populace_dynamics.engine.rng import ProjectionRNGRegistry
from populace_dynamics.engine.steps import advance_age
from populace_dynamics.from_2024.deaths import death_step
from populace_dynamics.from_2024.yearly_tables import YearlyTables
from populace_dynamics.open_population.exits import no_marital_transitions
from populace_dynamics.open_population.gates import GateRunRequest, run_gate

SMALL = "small" in sys.argv
NA = pd.NA
WB = {2024: 168600.0, 2025: 176100.0, 2026: 184500.0}
T = YearlyTables.published(SimpleNamespace(wage_base=WB, pe_us_revision="x"))
R = load_di_entitlement_rates()
OWN = {(y, s): np.array(chances(s, y)[0]) for y in range(2024, 2028) for s in ("female", "male")}


def people(age, sex, weight=1.0, disabled=False, converted=False, year=2024, ids=None):
    age = np.atleast_1d(np.asarray(age, dtype=np.int64))
    n = len(age)
    conv = np.broadcast_to(np.asarray(converted, bool), n)
    con_year = pd.array([NA] * n, dtype="Int64")
    con_year[conv] = year - np.maximum(age[conv] - 67, 0)
    return pd.DataFrame(
        {
            "person_id": np.arange(1, n + 1) if ids is None else ids,
            "year": year,
            "age": age,
            "sex": np.broadcast_to(np.asarray(sex, object), n),
            "birth_year": year - age,
            "weight": np.broadcast_to(np.asarray(weight, float), n),
            "di_entitled": np.broadcast_to(np.asarray(disabled, bool), n),
            "di_award_year": pd.array([NA] * n, dtype="Int64"),
            "di_award_age": pd.array([NA] * n, dtype="Int64"),
            "di_recovery_year": pd.array([NA] * n, dtype="Int64"),
            "di_conversion_year": con_year,
            "di_converted": np.zeros(n, bool),
            "di_event": "opening",
        }
    )


def ctx(frame, last=None, draw=0, registry=True, ordinals=None):
    start = int(frame["year"].iloc[0])
    last = last or start + 1
    who = ordinals or {p: i for i, p in enumerate(sorted(set(frame["person_id"])))}
    return PeriodContext(1, start + 1, draw, {}, ProjectionRNGRegistry(draw, last - start) if registry else None, who)


def step(frame, tables=T, rates=R, **k):
    d, c = {}, {}
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        out = death_step(frame, ctx(frame, **k), np.random.default_rng(0), tables=tables, rates=rates, death_log=d, cell_log=c)
    y = int(frame["year"].iloc[0]) + 1
    return out, d[y], c[y], [str(x.message)[:170] for x in w]


def dis_here(f):
    return f.di_entitled.to_numpy(bool) | f.di_conversion_year.notna().to_numpy(bool)


def section(f):
    print(f"\n## {f.__name__}: {f.__doc__}")
    t = time.time()
    try:
        f()
    except Exception:
        traceback.print_exc(limit=3, file=sys.stdout)
    print(f"   ({time.time() - t:.1f} s)")


def every_cell():
    """expected deaths of every age 0-125, both sexes, against my own chances"""
    rng = np.random.default_rng(5)
    n = 4000 if SMALL else 15000
    for y in (2024, 2025, 2026, 2027):
        age = rng.integers(0, 126, n)
        sex = rng.choice(["female", "male"], n)
        w = rng.uniform(0, 3000, n) * (rng.random(n) > 0.1)
        f = people(age, sex, w, disabled=(age > 24) & (age < 66) & (rng.random(n) < 0.02), year=y - 1)
        f = f.sample(frac=1, random_state=y)
        before = f.copy(deep=True)
        out, d, c, msg = step(f)
        pd.testing.assert_frame_equal(f, before)
        own = np.array([OWN[y, s][min(a, 119)] for a, s in zip(f["age"], f["sex"], strict=True)])
        exp = (own * f["weight"]).groupby([f["sex"], f["age"].clip(upper=120)]).sum()
        got = c.set_index(["sex", "band_lower"])
        gap = (got["expected_deaths_population_model"] - exp).abs().max()
        ok = ~got["infeasible"].astype(bool)
        app = (got["expected_deaths_applied"] - exp)[ok].abs().max()
        print(f"   {y}: {len(c)} cells, table deaths off by {gap:.1e}, applied off by {app:.1e} in {ok.sum()} cells that balance;",
              "over", int((~ok).sum()), "cells, short", int((got["unmatched_deaths"] < -1e-6).sum()), "; weights and columns kept",
              out.equals(f[f.person_id.isin(out.person_id)].sort_values("person_id").reset_index(drop=True)))


def last_ages():
    """a converted disabled worker of each high age, among 99 others and alone"""
    for s in ("female", "male"):
        line = []
        for a in (67, 80, 90, 95, 97, 98, 99, 100, 102, 104, 106, 108, 110, 115, 117, 118, 119, 121):
            f = people([a] * 100, s, converted=np.arange(100) == 0)
            _, _, c, _ = step(f)
            r = c.iloc[0]
            t = OWN[2025, s][min(a, 119)]
            line.append(f"{a}: {r.expected_deaths_di_origin:.3f}/{t:.3f}={r.expected_deaths_di_origin / t:.2f}")
        print("  ", s, "disabled chance / table:", "  ".join(line))


def alone():
    """one person alone in a cell, weights of zero, zero-weight others"""
    cases = {
        "disabled woman of 30 alone, weight 1000": people(30, "female", 1000, True),
        "disabled woman of 30 alone, weight 0": people(30, "female", 0, True),
        "other woman of 30 alone": people(30, "female", 1000),
        "converted woman of 108 + 99 others": people([108] * 100, "female", 1.0, converted=np.arange(100) == 0),
        "converted man of 110 alone": people(110, "male", 1000, converted=True),
        "disabled 1000 + four others of weight 0, age 50": people([50] * 5, "male", [1000, 0, 0, 0, 0], [1, 0, 0, 0, 0]),
        "disabled of weight 0 + four others, age 50": people([50] * 5, "male", [0, 9, 9, 9, 9], [1, 0, 0, 0, 0]),
        "disabled boy of 5 + 9 others": people([5] * 10, "male", 1.0, np.arange(10) == 0),
    }
    for name, f in cases.items():
        _, d, c, msg = step(f)
        r = c.iloc[0]
        print(f"   {name}: table {r.expected_deaths_population_model:.4g}, disabled {r.expected_deaths_di_origin:.4g}, applied {r.expected_deaths_applied:.4g},",
              f"factor {r.non_di_factor:.4g}, infeasible {r.infeasible}, unmatched {r.unmatched_deaths:.4g}; warnings {msg}")
    # what chance do zero-weight others keep when the cell can't be balanced?
    hits = 0
    f = people([90] * 400, "male", np.r_[1000.0, np.zeros(399)], np.arange(400) == 0)
    _, d, c, msg = step(f)
    print("   400 of 90, only the disabled one has a weight: infeasible", bool(c.infeasible[0]), "; others who die:", int((~d.di_entitled).sum()), "with chances", sorted(set(d[~d.di_entitled].q_applied.round(4))))


def the_draws():
    """does each group die at its chance? 200 draws of a mixed crowd"""
    rng = np.random.default_rng(8)
    n = 300 if SMALL else 1000
    age = rng.integers(60, 100, n)
    dis = rng.random(n) < 0.08
    f = people(age, rng.choice(["female", "male"], n), rng.uniform(1, 9, n), disabled=dis & (age < 66), converted=dis & (age > 66))
    k = 5 if SMALL else 200
    w = f.weight.to_numpy()
    _, _, c, _ = step(f)
    at = c.set_index(["sex", "band_lower"])
    keys = list(zip(f.sex, f.age, strict=True))
    table = np.array([OWN[2025, s][a] for s, a in keys])
    factor = at.loc[keys, "non_di_factor"].to_numpy(dtype=float)
    own = (at.expected_deaths_di_origin / at.di_origin_weight.where(at.di_origin_weight > 0)).loc[keys].to_numpy(dtype=float)
    # a cell that can't be balanced gives everybody else a chance of zero
    q = np.where(dis_here(f), own, np.minimum(table * factor, 1))
    dead = np.zeros((k, n))
    for draw in range(k):
        _, d, _, _ = step(f, draw=draw)
        dead[draw, d.person_id.to_numpy() - 1] = 1
    for name, who in (("disabled", dis_here(f)), ("everybody else", ~dis_here(f))):
        exp, se = (w * q)[who].sum(), np.sqrt((w**2 * q * (1 - q))[who].sum() / k)
        got = (dead[:, who] * w[who]).sum(axis=1).mean()
        print(f"   {name}: {who.sum()} people, expected weighted deaths a draw {exp:.2f}, drawn {got:.2f}, {(got - exp) / se:+.1f} standard errors")
    z = (dead.sum(axis=0) - k * q) / np.sqrt(np.maximum(k * q * (1 - q), 1e-12))
    print(f"   by person: spread of the z scores {z[q > 0.02].std():.2f} (1 when draws are independent), chance zero but died: {int(dead[:, q == 0].sum())}")


def rows_and_numbers():
    """order, a person more, the same number twice"""
    rng = np.random.default_rng(3)
    n = 2000
    age = rng.integers(40, 100, n)
    f = people(age, rng.choice(["female", "male"], n), rng.uniform(1, 9, n), disabled=(age < 66) & (rng.random(n) < 0.05))
    base, d0, c0, _ = step(f)
    for name, g in (("reversed", f.iloc[::-1]), ("shuffled, same index label", f.sample(frac=1, random_state=1).set_axis([0] * n))):
        out, d, c, _ = step(g)
        print("  ", name, out.equals(base), d.equals(d0), c.equals(c0))
    twice = pd.concat([f, f.iloc[[5]].assign(weight=1.0)])
    try:
        out, d, c, _ = step(twice)
        print("   the same number twice, step alone: accepted;", len(twice) - len(out), "against", n - len(base), "deaths")
    except Exception as e:
        print("   the same number twice, step alone:", type(e).__name__, str(e)[:100])
    try:
        run(twice.drop(columns=[c for c in f if c.startswith("di_") and c not in ("di_entitled",)]))
        print("   the same number twice, in the gate: accepted")
    except Exception as e:
        print("   the same number twice, in the gate:", type(e).__name__, str(e)[:100])
    # no registry: draws come from rng, one a row
    d, c = {}, {}
    short = replace(T, death_tables={k: v for k, v in T.death_tables.items() if k[0] == 2025})
    a = death_step(f, ctx(f, registry=False), np.random.default_rng(1), tables=short, rates=R)
    b = death_step(f.iloc[::-1], ctx(f, registry=False), np.random.default_rng(1), tables=short, rates=R)
    print("   without a registry: order changes nothing", a.equals(b), "; a table with 2025 alone is enough")


def run(f, tables=T, rates=R, horizon=2027, deaths=None, cells=None, **k):
    same = lambda frame, context, *rest: frame  # noqa: E731
    return run_gate(
        f,
        PeriodModules(
            initialize=partial(prepare_opening_di_state, rates=rates, fra_schedule=lambda b: 804),
            mortality=partial(death_step, tables=tables, rates=rates, death_log=deaths, cell_log=cells),
            aging=advance_age, marital_core=no_marital_transitions, fertility=same,
            disability=same, earnings=same, claiming=same, household_composition=same,
        ),
        GateRunRequest(horizon=horizon, start_year=int(f["year"].iloc[0])), **k,
    )


def in_the_gate():
    """three years: each year's table and ages, both kinds of streams, edges of the tables"""
    rng = np.random.default_rng(13)
    n = 1500
    age = rng.integers(0, 118, n)
    f = people(age, rng.choice(["female", "male"], n), rng.uniform(1, 9, n), disabled=(age > 24) & (age < 60) & (rng.random(n) < 0.03))
    f = f.drop(columns=[c for c in f if c.startswith("di_") and c != "di_entitled"])
    warnings.simplefilter("ignore")
    d, c = {}, {}
    one = run(f, deaths=d, cells=c)
    two = run(f, rng_streams="registry")
    print("   both streams give the same people:", all(a.equals(b) for a, b in zip(one.projection.slices, two.projection.slices, strict=True)))
    for y, before in zip(c, one.projection.slices, strict=False):
        own = np.array([OWN[y, s][min(a, 119)] for a, s in zip(y - 1 - before.birth_year, before.sex, strict=True)])
        print(f"   {y}: table deaths {c[y].expected_deaths_population_model.sum():.6f}, mine {(own * before.weight).sum():.6f}")
    more = pd.concat([f, f.iloc[[0]].assign(person_id=99999)])
    three = run(more)
    lost = [set(a.person_id) ^ (set(b.person_id) - {99999}) for a, b in zip(one.projection.slices, three.projection.slices, strict=True)]
    print("   a person more with the highest number: others whose fate changed by year", [len(x) for x in lost])
    for start, end in ((2023, 2027), (2024, 2028), (2026, 2027), (2022, 2024)):
        g = f.assign(year=start, birth_year=start - f.age)
        try:
            run(g, horizon=end)
            print(f"   {start} to {end}: runs")
        except Exception as e:
            print(f"   {start} to {end}: {type(e).__name__}: {str(e)[:90]}")


def with_children():
    """children born in the run: their state, their first chance"""
    from populace_dynamics.engine.loop import ProjectionEngine

    def births(frame, context, marital, rng):
        ids = context.synthetic_id_allocator.allocate(400)
        kids = pd.DataFrame({"person_id": ids, "year": context.year, "age": 0, "sex": "male", "birth_year": context.year, "weight": 1.0, "synthetic_entry": True})
        return pd.concat([frame, kids], ignore_index=True)

    same = lambda frame, context, *rest: frame  # noqa: E731
    f = people([70] * 50, "male").drop(columns=["di_award_year", "di_award_age", "di_recovery_year", "di_conversion_year", "di_converted", "di_event"])
    d, c = {}, {}
    m = PeriodModules(
        initialize=partial(prepare_opening_di_state, rates=R, fra_schedule=lambda b: 804),
        mortality=partial(death_step, tables=T, rates=R, death_log=d, cell_log=c),
        aging=advance_age, marital_core=no_marital_transitions, fertility=births,
        disability=same, earnings=same, claiming=same, household_composition=same)
    r = ProjectionEngine(m).project(f, end_year=2027, draw_index=0)
    for y in c:
        k = c[y][c[y].band_lower < 5]
        print("  ", y, [(int(a), int(p), round(e / p, 6)) for a, p, e in zip(k.band_lower, k.persons, k.expected_deaths_applied, strict=True)], "mine at 0 and 1:", OWN[y, "male"][:2].round(6))


def the_object():
    """copying, pickling, changing, asking for nothing"""
    for name, f in (("pickle", lambda: pickle.loads(pickle.dumps(T))), ("deepcopy", lambda: copy.deepcopy(T)), ("pickle of the rates", lambda: pickle.loads(pickle.dumps(R)))):
        try:
            u = f()
            print("  ", name, "works", u.death_rate(2025, 60, "male") == T.death_rate(2025, 60, "male") if name[-5:] != "rates" else "")
        except Exception as e:
            print("  ", name, type(e).__name__, e)
    t = YearlyTables.published(SimpleNamespace(wage_base=WB, pe_us_revision="x"))
    a = t.death_tables[2025, "male"].chance
    try:
        a.setflags(write=True)
        a[60] = 0.5
        print("   chance made writable; death_rate(2025, 60, male) is now", t.death_rate(2025, 60, "male"))
    except ValueError as e:
        print("   chance stays read-only:", e)
    for call in (lambda: T.require([2050], only=()), lambda: YearlyTables.published(SimpleNamespace(wage_base={2024: 1.0, 2026: 2.0}, pe_us_revision="x")), lambda: setattr(pickle.loads(pickle.dumps(T)).death_tables[2025, "male"].chance.flags, "writeable", True), lambda: T.death_rate(2025, 60, "Male"), lambda: T.death_rates(2025, np.array([60, 61]), "male"), lambda: T.require(2025), lambda: T.death_rate("2025", 60, "male"), lambda: T.death_rate(2025, 130, "male")):
        try:
            print("  ", call())
        except Exception as e:
            print("  ", type(e).__name__, str(e)[:90])
    for y in range(2024, 2028):
        print("  ", y, T.wage_index(y), T.wage_indexes[y].standing, T.increase(y - 1), T.increases[y - 1].standing, T.death_tables[y, "male"].standing)
    print("  ", T.wage_indexes[2025], "\n  ", T.increases[2026], "\n  ", T.death_tables[2025, "male"].place, "\n  ", T.taxable_maximums[2026])


def other_specs():
    """other settings of the rates that the step lets in"""
    for kw in ({"post_conversion_mortality": "population"}, {"death_mode": "explicit"}, {"termination_basis": "select_and_ultimate"}):
        rates = load_di_entitlement_rates(DIEntitlementSpec(**kw))
        f = people([60] * 50 + [70] * 50, "female", disabled=[1] + [0] * 99, converted=[0] * 50 + [1] + [0] * 49)
        f["di_award_year"] = pd.array([2010] + [NA] * 49 + [2010] + [NA] * 49, dtype="Int64")
        f["di_award_age"] = pd.array([46] + [NA] * 49 + [56] + [NA] * 49, dtype="Int64")
        _, _, c, msg = step(f, rates=rates)
        print("  ", kw, c[["band_lower", "di_origin_persons", "expected_deaths_di_origin", "unmatched_deaths"]].round(5).values.tolist(), "study", rates.death_attained[0, [60, 70]].round(5), msg)
    lo = {}
    rates = load_di_entitlement_rates(DIEntitlementSpec(termination_basis="select_and_ultimate"))
    from populace_dynamics.from_2024.deaths import _half_a_year_on
    h = _half_a_year_on(rates).population_reference_death
    for i, s in enumerate(("female", "male")):
        for d in range(10):
            for k in range(49):
                v, a = rates.death_select.select[i, k, d], 16 + k + d
                if v == v and v <= h[i, a]:
                    lo[s, 16 + k, d] = (round(v, 4), round(h[i, a], 4))
    print("   select cells at or below everybody's chance of 2000:", len(lo), list(lo.items())[:3])


def stationary():
    """the two rules on a stationary population, through the step"""
    from populace_dynamics.data import tr2026
    for y in (2025, 2026, 2027):
        for s in ("female", "male"):
            _, lived = chances(s, y)
            lived = np.array(lived)
            q = tr2026.death_probability(y, s)
            # everybody of 119 and over, for ever: the last chance holds
            open_end = lived.copy()
            open_end[119] = lived[119] / q[119]
            f = people(np.arange(120), s, open_end * 1e5, year=y - 1)
            _, _, c, _ = step(f)
            total = c.expected_deaths_applied.sum()
            print(f"   {y} {s}: step {total:.6f}, L[0] {lived[0] * 1e5:.6f}, exact-age rule {(open_end * q).sum() / lived[0]:.4f} of it")


def speed():
    """seconds for one year"""
    n = 2000 if SMALL else 20000
    rng = np.random.default_rng(1)
    age = rng.integers(0, 100, n)
    f = people(age, rng.choice(["female", "male"], n), rng.uniform(1, 9, n), disabled=(age > 24) & (age < 66) & (rng.random(n) < 0.04))
    t = time.time(); death_step(f, ctx(f), np.random.default_rng(0), tables=T, rates=R); a = time.time() - t
    t = time.time()
    apply_di_aware_mortality(f, ctx(f), np.random.default_rng(0), population_model=lambda g, c: np.full(len(g), 0.01), rates=R, population_age_bands=SINGLE_YEAR_AGE_BANDS, weight_column="weight")
    print(f"   {n} people: the step {a:.2f} s, the engine alone {time.time() - t:.2f} s")


warnings.simplefilter("ignore")
for f in (every_cell, last_ages, alone, the_draws, rows_and_numbers, in_the_gate, with_children, the_object, other_specs, stationary, speed):
    if "only" not in sys.argv or f.__name__ in sys.argv:
        section(f)
