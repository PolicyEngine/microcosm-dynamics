"""Checks written from the brief alone, before the module was read."""

import math
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.engine.forward_earnings import ProjectedWageIndex
from populace_dynamics.engine.loop import PeriodContext
from populace_dynamics.engine.rng import ProjectionRNGRegistry
from populace_dynamics.engine.steps import apply_earnings
from populace_dynamics.older_earnings import (
    GroupFit,
    OlderEarningsError,
    OlderEarningsGenerator,
    OlderEarningsLaw,
    fit_older_earnings,
)
from tests.test_m6_engine_forward_earnings import _generator

SLOPE = math.log(1.1) / 2
ACTUAL = {
    2005: 40_000.0,
    2006: 41_000.0,
    2007: 43_000.0,
    2008: 45_500.0,
    2009: 48_000.0,
    2010: 50_000.0,
    2011: 52_000.0,
    2012: 55_000.0,
    2013: 57_000.0,
    2014: 60_000.0,
}
INDEX = ProjectedWageIndex(ACTUAL, math.log(64_000.0) - SLOPE * 2016, SLOPE)
GROUPS = (
    "both",
    "last",
    "earlier",
    "neither",
    "last_unknown",
    "none_unknown",
)
TERMS = {
    "both": ("last", "earlier"),
    "last": ("last",),
    "earlier": ("earlier",),
    "neither": (),
    "last_unknown": ("last",),
    "none_unknown": (),
}


def person(pid, age_at_2014, pays, weights=1.0):
    """Rows of one person; pays maps a year to an amount (None: missing)."""
    out = []
    for year, pay in pays.items():
        weight = weights[year] if isinstance(weights, dict) else weights
        out.append(
            (
                pid,
                year,
                np.nan if pay is None else float(pay),
                age_at_2014 - (2014 - year),
                float(weight),
            )
        )
    return out


def panel(rows):
    return pd.DataFrame(
        rows, columns=["person_id", "period", "earnings", "age", "weight"]
    )


def filler(start=9000, seed=5, groups=GROUPS, each=30):
    """People who fill the named groups, seen at 65 to 69 in 2014 alone."""
    rng = np.random.default_rng(seed)
    rows = []
    pid = start
    for group in groups:
        for number in range(each):
            last = rng.uniform(5_000, 90_000)
            earlier = rng.uniform(5_000, 90_000)
            pays = {
                "both": {2012: last, 2010: earlier},
                "last": {2012: last, 2010: 0},
                "earlier": {2012: 0, 2010: earlier},
                "neither": {2012: 0, 2010: 0},
                "last_unknown": {2012: last},
                "none_unknown": {2012: 0},
            }[group]
            pays[2014] = (
                rng.uniform(1_000, 80_000) if rng.random() < 0.5 else 0.0
            )
            rows += person(pid, 65 + number % 5, pays, rng.uniform(0.5, 2))
            pid += 1
    return rows


def constant_law(chance=50.0, pay=0.0, residuals=(0.0,), weights=(1.0,)):
    groups = {}
    for name in GROUPS:
        zero = {t: 0.0 for t in ("constant", "age", *TERMS[name])}
        groups[name] = GroupFit(
            {**zero, "constant": chance},
            {**zero, "constant": pay},
            np.array(residuals),
            np.array(weights),
            10,
            10,
        )
    return OlderEarningsLaw(INDEX, groups, {})


# 1. The brief's first case, worked again: at 66 one in four works and at 68
# one in ten, so the logits are -ln 3 and -2 ln 3, a step of -ln 3 / 2 a year.
def test_hand_case_one():
    rows = person(1, 66, {2010: 0, 2012: 0, 2014: 9_000}, 1)
    rows += person(2, 66, {2010: 0, 2012: 0, 2014: 0}, 3)
    rows += person(3, 68, {2010: 0, 2012: 0, 2014: 7_000}, 1)
    rows += person(4, 68, {2010: 0, 2012: 0, 2014: 0}, 9)
    others = [g for g in GROUPS if g not in ("neither", "none_unknown")]
    data = panel(rows + filler(groups=others))
    law = fit_older_earnings(
        data, INDEX, first_year=2014, age_lead=0, minimum_people=2
    )
    got = law.groups["neither"].chance
    assert got["constant"] == pytest.approx(-1.5 * math.log(3), abs=1e-7)
    assert got["age"] == pytest.approx(-0.5 * math.log(3), abs=1e-7)
    want = [
        1 / (1 + math.sqrt(3)),
        0.25,
        1 / (1 + 3**1.5),
        0.1,
        1 / (1 + 3**2.5),
    ]
    for age, p in zip(range(65, 70), want, strict=True):
        assert float(law.chance(age, 2016, 0.0, 0.0)) == pytest.approx(
            p, abs=1e-6
        )


# 2. The brief's second case, worked again by hand.
def test_hand_case_two():
    rows = []
    pid = 1
    for age in (66, 68):
        for relative in (0.5, 1.0):
            for push, weight in ((0.2, 1), (-0.2, 3)):
                log = -0.5 - 0.1 * (age - 67) + 0.8 * math.log(relative)
                pay = 60_000 * math.exp(log + push)
                rows += person(
                    pid, age, {2010: 0, 2012: relative * 55_000, 2014: pay}, weight
                )
                pid += 1
    for age in (65, 66, 67, 68, 69):
        for amount in (20_000, 50_000):
            rows += person(pid, age, {2010: 0, 2012: amount, 2014: 0}, 2)
            pid += 1
    others = [g for g in GROUPS if g not in ("last", "last_unknown")]
    law = fit_older_earnings(
        panel(rows + filler(groups=others)),
        INDEX,
        first_year=2014,
        age_lead=0,
        minimum_people=2,
    )
    pay = law.groups["last"].pay
    assert pay["constant"] == pytest.approx(-0.6, abs=1e-9)
    assert pay["age"] == pytest.approx(-0.1, abs=1e-9)
    assert pay["last"] == pytest.approx(0.8, abs=1e-9)
    # exp(-0.6 + 0.8 ln 0.5 - 0.1) * 64,000 and the same with + 0.3
    low = math.exp(-0.7) * 0.5**0.8 * 64_000
    high = math.exp(-0.3) * 0.5**0.8 * 64_000
    assert low == pytest.approx(18_253.66, abs=0.01)
    assert high == pytest.approx(27_231.25, abs=0.01)
    for second, want in ((0.5, low), (0.0, low), (0.8, high), (0.999, high)):
        got = law.draw(67, 2016, 30_000.0, 0.0, np.array([0.0, second]))
        assert float(got) == pytest.approx(want, rel=1e-9)


# 3. An ordinary case that the brief doesn't name: group `both` in an odd year.
def test_both_group_from_an_odd_year():
    rows = []
    pid = 1
    for age in (65, 67, 69):
        for last in (0.4, 1.0, 1.6):
            for earlier in (0.3, 0.9):
                log = (
                    0.2
                    + 0.05 * (age - 67)
                    + 0.6 * math.log(last)
                    + 0.3 * math.log(earlier)
                )
                rows += person(
                    pid,
                    age + 1,
                    {
                        2009: earlier * 48_000,
                        2011: last * 52_000,
                        2013: math.exp(log) * 57_000,
                    },
                    1.5,
                )
                pid += 1
                rows += person(
                    pid,
                    age + 1,
                    {2009: earlier * 48_000, 2011: last * 52_000, 2013: 0},
                    0.5,
                )
                pid += 1
    others = [g for g in GROUPS if g not in ("both", "last_unknown")]
    law = fit_older_earnings(
        panel(rows + filler(groups=others)),
        INDEX,
        first_year=2013,
        age_lead=0,
        minimum_people=2,
    )
    both = law.groups["both"]
    want = {"constant": 0.2, "age": 0.05, "last": 0.6, "earlier": 0.3}
    assert dict(both.pay) == pytest.approx(want, abs=1e-9)
    # each pair weighs 1.5 to 0.5, whatever the terms: chance 3/4 throughout
    assert both.chance["constant"] == pytest.approx(math.log(3), abs=1e-7)
    for term in ("age", "last", "earlier"):
        assert both.chance[term] == pytest.approx(0.0, abs=1e-7)
    # 2018 at 66: last is 2016's sum, earlier 2014's own index
    line = 0.2 - 0.05 + 0.6 * math.log(32_000 / 64_000)
    line += 0.3 * math.log(45_000 / 60_000)
    got = law.draw(66, 2018, 32_000.0, 45_000.0, np.array([0.1, 0.3]))
    assert float(got) == pytest.approx(math.exp(line) * 70_400, rel=1e-8)


# 4. Boundaries.
def test_uniform_exactly_on_a_line():
    law = constant_law(chance=0.0, residuals=(-0.1, 0.3), weights=(3.0, 1.0))
    assert float(law.chance(67, 2016, 1.0, 1.0)) == 0.5
    assert float(law.draw(67, 2016, 1.0, 1.0, np.array([0.5, 0.0]))) == 0.0
    below = np.nextafter(0.5, 0)
    low, high = (64_000 * math.exp(r) for r in (-0.1, 0.3))
    for second, want in (
        (np.nextafter(0.75, 0), low),
        (0.75, high),
        (np.nextafter(1, 0), high),
    ):
        got = law.draw(67, 2016, 1.0, 1.0, np.array([below, second]))
        assert float(got) == pytest.approx(want, rel=1e-12)


def test_window_edges():
    base = filler()
    data = panel(base)
    law = fit_older_earnings(
        data, INDEX, first_year=2014, age_lead=0, minimum_people=2
    )
    extra = []
    # 64 and 70 are out, 65 and 69 in; 2013 is out when 2014 is first
    for pid, age in ((1, 64), (2, 65), (3, 69), (4, 70)):
        extra += person(pid, age, {2010: 0, 2012: 0, 2014: 0})
    extra += person(5, 68, {2009: 0, 2011: 0, 2013: 0})
    more = fit_older_earnings(
        panel(base + extra),
        INDEX,
        first_year=2014,
        age_lead=0,
        minimum_people=2,
    )
    assert more.counts["used"] == law.counts["used"] + 2
    assert sum(more.counts.values()) == sum(law.counts.values()) + 2
    earlier = fit_older_earnings(
        panel(base + extra),
        INDEX,
        first_year=2013,
        age_lead=0,
        minimum_people=2,
    )
    # the row of 2013 comes in at 67, and so does person 4's nothing: at 70
    # in 2014 nobody has a row of 2013
    assert earlier.counts["used"] == more.counts["used"] + 1


def state(rows, after):
    """A marked frame of 2014 and the generator, for (id, age, w4, w2)."""
    ids = [r[0] for r in rows]
    known = [r for r in rows if r[3] is not None]
    base = replace(
        _generator(),
        wage_index=INDEX,
        u_w_by_person={r[0]: 0.5 for r in known},
        realized_earn_2014_by_person={r[0]: float(r[3]) for r in known},
        realized_earn_2012_by_person={
            r[0]: float(r[2]) for r in known if r[2] is not None
        },
    )
    frame = pd.DataFrame(
        {
            "person_id": np.array(ids, dtype=np.int64),
            "year": 2014,
            "age": [float(r[1]) for r in rows],
            "sex": ["female"] * len(rows),
        }
    )
    return base, frame


def run(model, frame, end, seed=3, hook=None):
    frame = model.materialize_initial_frame(frame)
    ordinals = {p: i for i, p in enumerate(sorted(frame["person_id"]))}
    registry = ProjectionRNGRegistry(seed, end - 2014)
    out = {2014: frame.set_index("person_id")}
    for year in range(2015, end + 1):
        frame = frame.assign(age=frame["age"] + 1, year=year)
        context = PeriodContext(
            year - 2014, year, seed, {}, registry, ordinals
        )
        frame = apply_earnings(
            frame, context, np.random.default_rng(0), model=model
        )
        out[year] = frame.set_index("person_id")
    return out


def test_turning_65_in_odd_and_even_years():
    law = constant_law(pay=math.log(0.5))
    rows = [(1, 63, 30_000, 40_000), (2, 62, 30_000, 40_000)]
    base, frame = state(rows, "leave")
    model = OlderEarningsGenerator(base, law, after_69="leave")
    plain = run(model_base(base), frame, 2018)
    got = run(model, frame, 2018)
    # person 1 is 65 in 2016 and drawn by the law; 2 is 64 in 2016, 65 in 2017
    assert got[2016].loc[1, "earnings"] == pytest.approx(32_000)
    assert (
        got[2016].loc[2, "earnings"].hex()
        == plain[2016].loc[2, "earnings"].hex()
    )
    assert got[2017].loc[2, "earnings"] == got[2016].loc[2, "earnings"]
    assert got[2017].loc[1, "earnings"] == got[2016].loc[1, "earnings"]
    assert got[2018].loc[2, "earnings"] == pytest.approx(35_200)
    assert got[2018].loc[2, "gen_earn_w4"] == got[2016].loc[2, "earnings"]


def model_base(base):
    from populace_dynamics.engine.earnings_domain import wrap_earnings_domain

    return wrap_earnings_domain(base)


# 5. Inputs that have to be refused.
def reason(call):
    with pytest.raises(OlderEarningsError) as caught:
        call()
    assert isinstance(caught.value, ValueError)
    return caught.value.reason, tuple(int(p) for p in caught.value.person_ids)


def test_refusals():
    good = panel(filler())

    def fit(data, minimum=2, index=INDEX, first=2014):
        return lambda: fit_older_earnings(
            data, index, first_year=first, age_lead=0, minimum_people=minimum
        )

    fit(good)()
    for column in good.columns:
        assert reason(fit(good.drop(columns=column)))[0] == "bad_panel"
    ids = {}
    for name, column, value in (
        ("age", "age", np.nan),
        ("negative pay", "earnings", -1.0),
        ("infinite pay", "earnings", np.inf),
        ("negative weight", "weight", -1.0),
        ("missing weight", "weight", np.nan),
    ):
        broken = good.copy()
        broken.loc[broken.index[2], column] = value
        got, ids[name] = reason(fit(broken))
        assert got == "bad_panel", name
        assert ids[name] == (int(broken.iloc[2]["person_id"]),), name
    twice = pd.concat([good, good.iloc[[4]]], ignore_index=True)
    got, who = reason(fit(twice))
    assert got == "bad_panel"
    assert who == (int(good.iloc[4]["person_id"]),)
    lacking = replace(
        INDEX, actual={y: v for y, v in ACTUAL.items() if y != 2010}
    )
    assert reason(fit(good, index=lacking))[0] == "bad_panel"
    assert reason(fit(good, minimum=31))[0] == "too_few_people"
    law = constant_law()
    for call in (
        (64, 2016, 0.0, 0.0),
        (70, 2016, 0.0, 0.0),
        (67, 2017, 0.0, 0.0),
        (67, 2014, 0.0, 0.0),
        (67, 2012, 0.0, 0.0),
    ):
        assert reason(lambda call=call: law.chance(*call))[0] == "outside_law"
        assert (
            reason(lambda call=call: law.draw(*call, np.array([0.1, 0.1])))[0]
            == "outside_law"
        )
    for call in (
        (67, 2016, np.nan, 0.0),
        (67, 2016, -1.0, 0.0),
        (67, 2016, np.inf, 0.0),
        (67, 2016, 1.0, -1.0),
        (67, 2016, 1.0, np.inf),
        (67, 2018, 1.0, np.nan),
    ):
        assert (
            reason(lambda call=call: law.draw(*call, np.array([0.1, 0.1])))[0]
            == "amount_unknown"
        ), call
    with pytest.raises(ValueError):
        OlderEarningsLaw(
            INDEX, {k: v for k, v in law.groups.items() if k != "both"}, {}
        )
    base, frame = state([(1, 66, 1_000, 2_000), (2, 66, 1, 2)], "stop")
    other = replace(base, wage_index=replace(INDEX, slope=SLOPE * 1.0001))
    assert (
        reason(lambda: OlderEarningsGenerator(other, law, after_69="stop"))[0]
        == "wage_path_differs"
    )
    model = OlderEarningsGenerator(base, law, after_69="stop")
    ready = model.materialize_initial_frame(frame).assign(year=2016)
    got = reason(
        lambda: model.generate(ready, 2016, np.random.default_rng(1))
    )
    assert got[0] == "one_person_a_call"
    old = ready.iloc[[0]].assign(age=70.0)
    assert reason(lambda: model.validate_domain(old)) == ("over_69", (1,))
    assert (
        reason(lambda: model.generate(old, 2016, np.random.default_rng(1)))[0]
        == "over_69"
    )


# 6. An independent fit, by plain loops and scipy, on drawn panels.
def reference(data, first, lead):
    table = {}
    for pid, year, pay, age, weight in data.itertuples(index=False):
        table[(int(pid), int(year))] = (pay, age, weight)
    counts = dict.fromkeys(
        ("weight_zero", "pay_unknown", "no_last_amount", "used"), 0
    )
    rows = {g: [] for g in GROUPS}
    for (pid, year), (pay, age, weight) in table.items():
        real_age = age - lead
        if not (65 <= real_age <= 69 and first <= year <= 2014):
            continue
        last = table.get((pid, year - 2), (math.nan,))[0]
        earlier = table.get((pid, year - 4), (math.nan,))[0]
        if weight == 0:
            counts["weight_zero"] += 1
            continue
        if math.isnan(pay):
            counts["pay_unknown"] += 1
            continue
        if math.isnan(last):
            counts["no_last_amount"] += 1
            continue
        counts["used"] += 1
        terms = {"constant": 1.0, "age": real_age - 67}
        if last > 0:
            terms["last"] = math.log(last / ACTUAL[year - 2])
        if not math.isnan(earlier) and earlier > 0:
            terms["earlier"] = math.log(earlier / ACTUAL[year - 4])
        goes = ["last_unknown" if last > 0 else "none_unknown"]
        if not math.isnan(earlier):
            goes.append(
                {
                    (True, True): "both",
                    (True, False): "last",
                    (False, True): "earlier",
                    (False, False): "neither",
                }[(last > 0, earlier > 0)]
            )
        y = math.log(pay / ACTUAL[year]) if pay > 0 else math.nan
        for g in goes:
            rows[g].append((pid, terms, y, weight))
    return counts, rows


def drawn_panel(seed, people=500):
    rng = np.random.default_rng(seed)
    rows = []
    for pid in range(people):
        age = int(rng.integers(64, 75))
        level = rng.uniform(5_000, 100_000)
        heavy = rng.uniform(0.2, 3)
        for year in range(2006, 2015):
            if rng.random() < 0.12:
                continue
            pay = level * math.exp(rng.normal(0, 0.6))
            pay = 0.0 if rng.random() < 0.45 else pay
            pay = math.nan if rng.random() < 0.06 else pay
            weight = 0.0 if rng.random() < 0.08 else heavy * rng.uniform(0.8, 1)
            rows.append((pid, year, pay, age - (2014 - year), weight))
    data = panel(rows)
    return data.sample(frac=1, random_state=seed).reset_index(drop=True)


@pytest.mark.parametrize("seed", range(12))
def test_against_a_plain_second_fit(seed):
    lead = seed % 2
    first = 2010 + seed % 4
    data = drawn_panel(seed)
    law = fit_older_earnings(
        data, INDEX, first_year=first, age_lead=lead, minimum_people=5
    )
    counts, rows = reference(data, first, lead)
    assert dict(law.counts) == counts
    assert counts["weight_zero"] and counts["pay_unknown"]
    for name in GROUPS:
        names = ("constant", "age", *TERMS[name])
        x = np.array([[r[1][t] for t in names] for r in rows[name]])
        y = np.array([r[2] for r in rows[name]])
        w = np.array([r[3] for r in rows[name]])
        works = ~np.isnan(y)
        got = law.groups[name]
        assert set(got.chance) == set(got.pay) == set(names)
        beta = np.array([got.chance[t] for t in names])
        # the weighted logit's score is zero at the answer
        p = 1 / (1 + np.exp(-x @ beta))
        score = x.T @ (w * (works - p))
        assert np.abs(score).max() < 1e-5 * w.sum(), name
        root = np.sqrt(w[works])
        line = np.linalg.lstsq(
            x[works] * root[:, None], y[works] * root, rcond=None
        )[0]
        assert [got.pay[t] for t in names] == pytest.approx(
            list(line), abs=1e-7
        )
        # the residuals carry their weights, whatever their order
        want = sorted(zip(y[works] - x[works] @ line, w[works], strict=True))
        have = sorted(zip(got.residuals, got.residual_weights, strict=True))
        assert np.allclose(np.array(want)[:, 0], np.array(have)[:, 0], atol=1e-7)
        shares = [np.cumsum(np.array(v)[:, 1]) for v in (want, have)]
        assert np.allclose(
            shares[0] / shares[0][-1], shares[1] / shares[1][-1], atol=1e-9
        )
        people = {r[0] for r in rows[name]}
        workers = {r[0] for r, k in zip(rows[name], works, strict=True) if k}
        assert (got.people, got.workers) == (len(people), len(workers)), name


def test_draws_against_a_plain_second_formula():
    law = fit_older_earnings(
        drawn_panel(77), INDEX, first_year=2010, age_lead=0, minimum_people=5
    )
    rng = np.random.default_rng(1)
    paid = 0
    for _ in range(400):
        year = int(rng.choice([2016, 2018, 2020, 2030]))
        age = int(rng.integers(65, 70))
        last = float(rng.choice([0.0, rng.uniform(1, 2e5)]))
        earlier = float(rng.choice([0.0, rng.uniform(1, 2e5)]))
        if year == 2016 and rng.random() < 0.4:
            earlier = math.nan
        u = rng.random(2)
        if math.isnan(earlier):
            name = "last_unknown" if last else "none_unknown"
        else:
            name = {
                (1, 1): "both",
                (1, 0): "last",
                (0, 1): "earlier",
                (0, 0): "neither",
            }[(int(last > 0), int(earlier > 0))]
        group = law.groups[name]
        level = {
            y: ACTUAL[2014] if y == 2014 else (
                ACTUAL[2012] if y == 2012 else 64_000 * 1.1 ** ((y - 2016) / 2)
            )
            for y in (year, year - 2, year - 4)
        }
        x = {"constant": 1.0, "age": age - 67.0}
        if "last" in TERMS[name]:
            x["last"] = math.log(last / level[year - 2])
        if "earlier" in TERMS[name]:
            x["earlier"] = math.log(earlier / level[year - 4])
        eta = sum(group.chance[t] * v for t, v in x.items())
        p = 1 / (1 + math.exp(-eta))
        assert float(law.chance(age, year, last, earlier)) == pytest.approx(
            p, rel=1e-9
        )
        want = 0.0
        if u[0] < p:
            pairs = sorted(
                zip(group.residuals, group.residual_weights, strict=True)
            )
            total = sum(w for _, w in pairs)
            run_sum = 0.0
            for residual, w in pairs:
                run_sum += w
                if run_sum / total > u[1]:
                    break
            line = sum(group.pay[t] * v for t, v in x.items())
            want = math.exp(line + residual) * level[year]
            paid += 1
        got = float(law.draw(age, year, last, earlier, u))
        assert got == pytest.approx(want, rel=1e-9)
    assert 50 < paid < 350


# 7. Nobody lost: 300 drawn people through a run, each year against a plain
# second simulation.
@pytest.mark.parametrize("after", ["leave", "stop"])
def test_a_run_of_drawn_people(after):
    rng = np.random.default_rng(20261224)
    rows = []
    for pid in range(300):
        top = 76 if after == "leave" else 62
        last = 0.0 if rng.random() < 0.2 else rng.uniform(1_000, 90_000)
        earlier = None if rng.random() < 0.2 else rng.uniform(1_000, 90_000)
        inside = rng.random() < 0.85
        rows.append(
            (pid, int(rng.integers(40, top)), earlier, last if inside else None)
        )
    base, frame = state(rows, after)
    law = constant_law(chance=0.3, pay=-0.4, residuals=(-0.2, 0.1, 0.5),
                       weights=(1.0, 2.0, 1.0))
    model = OlderEarningsGenerator(base, law, after_69=after)
    got = run(model, frame, 2021)
    plain = run(model_base(base), frame, 2021)
    ordinals = {p: i for i, p in enumerate(range(300))}
    registry = ProjectionRNGRegistry(3, 7)
    seen = {"law": 0, "base": 0, "out": 0}
    for pid, age, _earlier, last in rows:
        for year in range(2015, 2022):
            now = age + year - 2014
            row = got[year].loc[pid]
            if last is None or now >= 70:
                assert row["earnings"] == 0.0
                assert not row["earnings_domain"]
                assert math.isnan(row["gen_earn_w2"])
                seen["out"] += 1
                continue
            assert row["earnings_domain"]
            if year % 2:
                before = got[year - 1].loc[pid, "earnings"]
                assert row["earnings"].hex() == before.hex()
            elif now < 65:
                same = plain[year].loc[pid, "earnings"]
                assert row["earnings"].hex() == same.hex()
                seen["base"] += 1
            else:
                u = registry.person_generator(
                    year - 2014, "earnings", ordinals[pid]
                ).random(2)
                want = 0.0
                if u[0] < 1 / (1 + math.exp(-0.3)):
                    r = -0.2 if u[1] < 0.25 else 0.1 if u[1] < 0.75 else 0.5
                    index = 64_000 * 1.1 ** ((year - 2016) / 2)
                    want = math.exp(-0.4 + r) * index
                assert row["earnings"] == pytest.approx(want, rel=1e-9)
                seen["law"] += 1
    assert min(seen.values()) > 20, seen
