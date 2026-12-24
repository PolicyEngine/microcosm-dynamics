"""Tests written from the brief alone, before the module was read."""

import enum
import math
import os
import statistics
from statistics import NormalDist

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.open_population import gate_scoring as g
from populace_dynamics.open_population.acs_reader import ReplicateDesign
from populace_dynamics.open_population.conventions import (
    ConventionSource,
    ConventionStatus,
)
from populace_dynamics.open_population.errors import OpenPopulationError

DRAWS = int(os.environ.get("DRAWS", "40"))
FROZEN = ConventionSource("an invented record", ConventionStatus.FROZEN)
PROPOSED = ConventionSource("a proposal", ConventionStatus.PROPOSED)
INVENTED = ConventionSource("made up", ConventionStatus.INVENTED)
Comparison = next(
    v
    for v in vars(g).values()
    if isinstance(v, type)
    and issubclass(v, enum.Enum)
    and "TWO_HALVES" in v.__members__
)
ADMIN = ["vintage", "measurement", "concept", "coverage", "rounding"]
CENSUS = ["coverage", "concept", "date", "disclosure", "rounding"]
CELLS = [
    "cell",
    "family",
    "source_class",
    "measure",
    "reference",
    "reference_variance",
    "eligible",
    "reason",
]


def cells_of(*rows):
    out = []
    for r in rows:
        r = dict(r)
        r.setdefault("family", "f")
        r.setdefault("source_class", "administrative")
        r.setdefault("measure", "difference")
        r.setdefault("reference", 100.0)
        r.setdefault("reference_variance", None)
        r.setdefault("eligible", True)
        r.setdefault("reason", None)
        out.append([r[c] for c in CELLS])
    return pd.DataFrame(out, columns=CELLS)


def allow(**amounts):
    rows = []
    for cell, a in amounts.items():
        if not isinstance(a, dict):
            a = dict(zip(ADMIN, [a, 0.0, 0.0, 0.0, 0.0], strict=True))
        rows += [(cell, c, v, "invented") for c, v in a.items()]
    return pd.DataFrame(rows, columns=["cell", "component", "amount", "basis"])


def spread(*rows):
    return pd.DataFrame(rows, columns=["cell", "level", "variance"])


def values_of(cell, run, seed, design):
    rows = [(cell, "run", 0, run)]
    rows += [(cell, "seed", k, v) for k, v in enumerate(seed)]
    rows += [(cell, "design", k, v) for k, v in enumerate(design)]
    return pd.DataFrame(rows, columns=["cell", "source", "repeat", "value"])


def rule(comparison, m=4, d=3, ceiling=math.log(1.5), source=FROZEN):
    return g.SurveyRule(comparison, m, d, ceiling, source)


def plan(cells, **k):
    k.setdefault("survey_rules", {})
    k.setdefault("survey_spread", spread())
    k.setdefault("allowances", allow())
    k.setdefault("design", ReplicateDesign(4, 0.5, FROZEN))
    k.setdefault("degrees", math.inf)
    k.setdefault("minimum_seeds", 1)
    k.setdefault("source", FROZEN)
    return g.plan_gate(cells, **k)


def line(table, cell):
    return table.set_index("cell").loc[cell]


# --- worked again by hand -------------------------------------------------
# sigma = sqrt(c * 100) / 200 = 0.05 sqrt(c);
# mean + 4 sd = sigma (0.7978846 + 4 * 0.6028103) = 3.2091258 sigma


@pytest.mark.parametrize(
    ("name", "variance", "tolerance", "gated"),
    [
        ("ONE_SAMPLE", 100.0, 0.160, True),
        ("TWO_SAMPLES", 100.0, 0.227, True),
        ("TWO_HALVES", 100.0, 0.321, True),
        ("TWO_HALVES", 400.0, 0.642, False),
    ],
)
def test_survey_tolerances(name, variance, tolerance, gated):
    cells = cells_of(
        dict(cell="s", source_class="survey", measure="log_ratio"),
        dict(cell="a"),
    )
    p = plan(
        cells,
        survey_rules={"log_ratio": rule(Comparison[name])},
        survey_spread=spread(("s", 200.0, variance)),
        allowances=allow(a=1.0),
    )
    got = line(p.table, "s")
    assert got["tolerance"] == tolerance
    assert bool(got["gated"]) is gated
    if not gated:
        assert got["reason"] == "tolerance_above_ceiling"


@pytest.mark.parametrize(
    ("tolerance", "a", "b", "gate"),
    [
        (
            10.0,
            ("inside", None),
            ("outside", None),
            "outside",
        ),
        (
            8.0,
            ("too_imprecise", "bound_crosses_tolerance"),
            ("outside", None),
            "outside",
        ),
        (
            5.0,
            ("too_imprecise", "simulation_error"),
            ("too_imprecise", "simulation_error"),
            "too_imprecise",
        ),
    ],
)
def test_two_cells(tolerance, a, b, gate):
    cells = cells_of(
        dict(cell="A"),
        dict(cell="B", reference=80.0),
        dict(cell="C", eligible=False, reason="too few events"),
        dict(cell="D", eligible=False, reason="no reference", reference=None),
    )
    p = plan(cells, allowances=allow(A=tolerance, B=tolerance))
    assert p.critical == pytest.approx(NormalDist().inv_cdf(0.9875), rel=1e-9)
    v = pd.concat(
        [
            values_of(c, 102.0, [104.0, 103.0], [104.0, 100.0, 103.0, 101.0])
            for c in "ABCD"
        ],
        ignore_index=True,
    )
    s = g.score_gate(p, cells, v)
    assert s.verdict == gate
    for cell, want, d in (("A", a, 3.0), ("B", b, 23.0)):
        got = line(s.table, cell)
        assert got["verdict"] == want[0]
        assert (None if pd.isna(got["reason"]) else got["reason"]) == want[1]
        half = 2.241402727604947 * math.sqrt(1 / 3 + 5)
        assert got["distance"] == pytest.approx(d)
        assert got["simulation_error"] == pytest.approx(1 / math.sqrt(3))
        assert got["design_variance"] == pytest.approx(5.0)
        assert got["lower"] == pytest.approx(d - half)
        assert got["upper"] == pytest.approx(d + half)
    c = line(s.table, "C")
    assert c["verdict"] == "report_only" and c["reason"] == "too few events"
    assert c["distance"] == pytest.approx(3.0)
    assert c["design_variance"] == pytest.approx(5.0)
    assert pd.isna(c["lower"]) and pd.isna(c["upper"])
    d = line(s.table, "D")
    assert d["verdict"] == "report_only" and pd.isna(d["distance"])


# --- an ordinary case that the brief doesn't name -------------------------
# sigma = sqrt(2 * 4) = 2.828427; mean 2.256758, sd 1.705006;
# mean + 3 sd = 7.371776 -> 7.4 (a difference isn't divided by the level).
# Three gated cells, 10 degrees: t(1 - 0.05 / 6) = 2.8701.
# run 53, seeds 52, 54, 55: distance 3.5, their variance 5/3, over 4 = 0.41667;
# design 2/3 * (0.25 + 0.25 + 0) = 1/3; reference 1.5; sum 2.25, root 1.5.


def test_a_survey_difference_with_t_bounds():
    cells = cells_of(
        dict(
            cell="s",
            source_class="survey",
            reference=50.0,
            reference_variance=1.5,
        ),
        dict(cell="a"),
        dict(cell="b", source_class="census"),
    )
    p = plan(
        cells,
        survey_rules={"difference": rule(Comparison.TWO_SAMPLES, 3, 1, 20.0)},
        survey_spread=spread(("s", 50.0, 4.0)),
        allowances=allow(a=1000.0, b=dict.fromkeys(CENSUS, 1000.0)),
        design=ReplicateDesign(3, 2 / 3, FROZEN),
        degrees=10,
    )
    assert line(p.table, "s")["tolerance"] == 7.4
    assert line(p.table, "b")["tolerance"] == 5000.0
    assert p.critical == pytest.approx(2.8701, abs=2e-4)
    v = pd.concat(
        [
            values_of(c, 53.0, [52.0, 54.0, 55.0], [53.5, 52.5, 53.0])
            for c in "sab"
        ]
    )
    s = g.score_gate(p, cells, v)
    got = line(s.table, "s")
    assert got["distance"] == pytest.approx(3.5)
    assert got["reference_variance"] == pytest.approx(1.5)
    assert got["lower"] == pytest.approx(3.5 - 1.5 * p.critical)
    assert got["upper"] == pytest.approx(3.5 + 1.5 * p.critical)
    assert got["reason"] == "bound_crosses_tolerance"
    assert s.verdict == "too_imprecise"


# --- on the line ------------------------------------------------------------


def one_cell(tolerance, reference=100.0, **more):
    cells = cells_of(dict(cell="A", reference=reference))
    p = plan(cells, allowances=allow(A=tolerance), **more)
    v = values_of("A", 102.0, [104.0, 103.0], [104.0, 100.0, 103.0, 101.0])
    return line(g.score_gate(p, cells, v).table, "A")


@pytest.mark.parametrize("sign", [1, -1])
def test_a_bound_on_the_tolerance(sign):
    # Distance +-23 (102.. against 80, or mirrored against 126).
    reference = 80.0 if sign > 0 else 126.0
    first = one_cell(1000.0, reference)
    near, far = sorted(abs(first[k]) for k in ("lower", "upper"))
    assert first["distance"] == pytest.approx(23.0 * sign)
    assert one_cell(far, reference)["verdict"] == "too_imprecise"
    assert one_cell(math.nextafter(far, 1e9), reference)["verdict"] == "inside"
    assert one_cell(near, reference)["verdict"] == "outside"
    above = one_cell(math.nextafter(near, 1e9), reference)
    assert above["reason"] == "bound_crosses_tolerance"


def test_simulation_error_on_a_tenth():
    # Values 101, 103 give a standard error of exactly 1.
    cells = cells_of(dict(cell="A"))
    v = values_of("A", 101.0, [103.0], [101.1, 100.9, 101.1, 100.9])
    for tolerance, reason in ((10.0, "simulation_error"), (10.1, "inside")):
        p = plan(cells, allowances=allow(A=tolerance))
        got = line(g.score_gate(p, cells, v).table, "A")
        assert got["simulation_error"] == 1.0
        assert reason in (got["reason"], got["verdict"])


def test_a_tolerance_on_the_ceiling_is_gated():
    cells = cells_of(
        dict(cell="s", source_class="survey", measure="log_ratio"),
        dict(cell="a"),
    )
    for ceiling, gated in ((0.227, True), (0.2269, False)):
        p = plan(
            cells,
            survey_rules={
                "log_ratio": rule(Comparison.TWO_SAMPLES, ceiling=ceiling)
            },
            survey_spread=spread(("s", 200.0, 100.0)),
            allowances=allow(a=1.0),
        )
        assert bool(line(p.table, "s")["gated"]) is gated


# --- refused ----------------------------------------------------------------


def good():
    cells = cells_of(
        dict(cell="A"),
        dict(cell="R", eligible=False, reason="few"),
    )
    v = pd.concat(
        [
            values_of(c, 102.0, [104.0, 103.0], [104.0, 100.0, 103.0, 101.0])
            for c in "AR"
        ],
        ignore_index=True,
    )
    return cells, v


def drop(v, cell, source, repeat):
    hit = (
        (v["cell"] == cell) & (v["source"] == source) & (v["repeat"] == repeat)
    )
    assert hit.sum() == 1
    return v[~hit]


@pytest.mark.parametrize(
    ("change", "code"),
    [
        (lambda c, v: (c, drop(v, "A", "run", 0)), "RepeatMissing"),
        (lambda c, v: (c, drop(v, "R", "run", 0)), "RepeatMissing"),
        (lambda c, v: (c, drop(v, "R", "seed", 1)), "RepeatMissing"),
        (lambda c, v: (c, drop(v, "A", "seed", 0)), "RepeatMissing"),
        (lambda c, v: (c, drop(v, "A", "design", 3)), "RepeatMissing"),
        (lambda c, v: (c, v[v["source"] != "seed"]), "RepeatMissing"),
        (lambda c, v: (c, v[v["cell"] != "R"]), "RepeatMissing"),
        (lambda c, v: (c, pd.concat([v, v[:1]])), "InvalidGateTable"),
        (lambda c, v: (c.iloc[:1], v), "PlanChanged"),
        (lambda c, v: (c.assign(family="other"), v), "PlanChanged"),
        (
            lambda c, v: (c.assign(eligible=True, reason=None), v),
            "PlanChanged",
        ),
        (lambda c, v: (c.assign(reference=np.nan), v), "InvalidGateTable"),
    ],
)
def test_score_refuses(change, code):
    cells, v = good()
    p = plan(cells, allowances=allow(A=10.0))
    g.score_gate(p, cells, v)
    c2, v2 = change(cells, v)
    with pytest.raises(getattr(g, code)) as caught:
        g.score_gate(p, c2, v2)
    assert isinstance(caught.value, OpenPopulationError)
    assert type(caught.value) is getattr(g, code)
    assert caught.value.code in str(caught.value)


def test_a_missing_value_only_stops_a_gated_cell():
    cells, v = good()
    p = plan(cells, allowances=allow(A=10.0))
    for cell in "AR":
        v2 = v.copy()
        v2.loc[(v2["cell"] == cell) & (v2["source"] == "run"), "value"] = (
            np.nan
        )
        if cell == "A":
            with pytest.raises(g.RepeatMissing):
                g.score_gate(p, cells, v2)
        else:
            s = g.score_gate(p, cells, v2)
            assert line(s.table, "A")["verdict"] == "inside"
            assert line(s.table, "R")["verdict"] == "report_only"


def test_statuses():
    cells, v = good()
    a = allow(A=10.0)
    d = ReplicateDesign(4, 0.5, INVENTED)
    with pytest.raises(g.RecordNotFrozen):
        plan(cells, allowances=a, design=d)
    with pytest.raises(g.RecordNotFrozen):
        plan(cells, allowances=a, design=d, source=PROPOSED)
    p = plan(cells, allowances=a, source=PROPOSED)
    assert p.status is ConventionStatus.PROPOSED
    with pytest.raises(g.RecordNotFrozen):
        g.score_gate(p, cells, v)
    p = plan(cells, allowances=a, design=d, source=INVENTED)
    assert p.status is ConventionStatus.INVENTED
    assert g.score_gate(p, cells, v).status is ConventionStatus.INVENTED


def test_plan_refuses():
    cells, _ = good()
    a = allow(A=10.0)
    for component in ADMIN:
        with pytest.raises(g.ToleranceUnset):
            plan(cells, allowances=a[a["component"] != component])
    with pytest.raises(g.ToleranceUnset):
        plan(cells, allowances=allow(A=0.0))
    with pytest.raises(g.InvalidGateTable):
        plan(cells.assign(eligible=False, reason="few"), allowances=a[:0])
    with pytest.raises(g.InvalidGateTable):
        plan(cells, allowances=pd.concat([a, a.assign(cell="unknown")]))
    with pytest.raises(g.WrongProcedure):
        plan(cells, allowances=a, survey_spread=spread(("A", 1.0, 1.0)))
    survey = cells.assign(source_class="survey", measure="log_ratio")
    rules = {"log_ratio": rule(Comparison.ONE_SAMPLE)}
    s = spread(("A", 200.0, 100.0))
    with pytest.raises(g.WrongProcedure):
        plan(survey, allowances=a, survey_rules=rules, survey_spread=s)
    with pytest.raises(g.ToleranceUnset):
        plan(survey, survey_rules=rules)
    with pytest.raises(g.ToleranceUnset):
        plan(survey, survey_spread=s)
    for bad in (0, -1, 1.5, True):
        with pytest.raises(g.OpenPopulationError):
            plan(cells, allowances=a, minimum_seeds=bad)


def test_identical_repeats():
    cells = cells_of(dict(cell="A"), dict(cell="B"), dict(cell="C"))
    p = plan(cells, allowances=allow(A=10.0, B=10.0, C=10.0))
    d = [104.0, 100.0, 103.0, 101.0]
    same = [values_of(c, 102.0, [102.0, 102.0], d) for c in "ABC"]
    with pytest.raises(g.RepeatsIdentical):
        g.score_gate(p, cells, pd.concat(same))
    flat = [values_of(c, 102.0, [104.0, 103.0], [102.0] * 4) for c in "ABC"]
    with pytest.raises(g.RepeatsIdentical):
        g.score_gate(p, cells, pd.concat(flat))
    s = g.score_gate(p, cells, pd.concat([same[0], flat[1], flat[2]]))
    assert line(s.table, "A")["verdict"] == "inside"
    assert line(s.table, "B")["reason"] == "no_design_spread"


# --- the whole scorer against a plain one, on drawn gates -------------------


def plain(rows, values, factor, critical):
    """Score row by row with the standard library."""
    out, verdicts = {}, []
    for r in rows:
        v = values[r["cell"]]
        log, ref = r["measure"] == "log_ratio", r["reference"]
        every = [v["run"], *v["seed"], *v["design"]]
        rv = (r["reference_variance"] or 0.0) if r["survey"] else 0.0
        if log and (ref == 0 or 0 in every):
            got = (None, None, None, None, None)
            verdict = ("too_imprecise", "no_log_ratio")
        else:

            def far(x, log=log, ref=ref):
                return math.log(x / ref) if log else x - ref

            draws = [far(x) for x in [v["run"], *v["seed"]]]
            m = math.fsum(draws) / len(draws)
            se = statistics.stdev(draws) / math.sqrt(len(draws))
            dv = factor * math.fsum(
                (far(x) - draws[0]) ** 2 for x in v["design"]
            )
            rv = rv / ref**2 if log else rv
            half = critical * math.sqrt(se**2 + dv + rv)
            t = r["tolerance"]
            lo, hi = m - half, m + half
            got = (m, se, dv, lo, hi)
            if dv == 0:
                verdict = ("too_imprecise", "no_design_spread")
            elif se >= t / 10:
                verdict = ("too_imprecise", "simulation_error")
            elif -t < lo and hi < t:
                verdict = ("inside", None)
            elif lo >= t or hi <= -t:
                verdict = ("outside", None)
            else:
                verdict = ("too_imprecise", "bound_crosses_tolerance")
        if r["gated"]:
            verdicts.append(verdict[0])
        out[r["cell"]] = (got, verdict)
    gate = "inside"
    if "outside" in verdicts:
        gate = "outside"
    elif set(verdicts) != {"inside"}:
        gate = "too_imprecise"
    return out, gate


def drawn_gate(rng):
    n = int(rng.integers(2, 8))
    count = int(rng.integers(2, 6))
    seeds = int(rng.integers(1, 6))
    factor = float(rng.choice([0.05, 0.5, 1.0, (count - 1) / count]))
    degrees = [math.inf, 4, 12.5, 80][rng.integers(4)]
    rows, a_rows, s_rows, values = [], [], [], {}
    multiple, decimals = float(rng.choice([2, 4])), int(rng.integers(2, 5))
    for k in range(n):
        kind = str(rng.choice(["survey", "administrative", "census"]))
        log = bool(rng.integers(2))
        ref = float(rng.uniform(50, 150))
        if not log and rng.random() < 0.1:
            ref = 0.0
        scale = float(rng.choice([0.2, 1.0, 3.0]))
        r = dict(
            cell=f"c{k}",
            family=f"f{k % 2}",
            source_class=kind,
            measure="log_ratio" if log else "difference",
            reference=ref,
            reference_variance=(
                float(rng.uniform(0.1, 2)) if kind == "survey" else None
            ),
            survey=kind == "survey",
            eligible=k == 0 or bool(rng.random() < 0.8),
        )
        r["reason"] = None if r["eligible"] else "few events"
        if kind == "survey":
            level, var = float(rng.uniform(50, 150)), float(rng.uniform(1, 40))
            s_rows.append((r["cell"], level, var))
            sigma = math.sqrt(2 * var) / (level if log else 1)
            w = sigma * math.sqrt(2 / math.pi)
            w += multiple * sigma * math.sqrt(1 - 2 / math.pi)
            t = round(w, decimals)
            ceiling = 0.3 if log else 25.0
        else:
            names = ADMIN if kind == "administrative" else CENSUS
            parts = rng.uniform(0, 0.03 if log else 3.0, 5)
            a_rows += [
                (r["cell"], c, float(x), "invented")
                for c, x in zip(names, parts, strict=True)
            ]
            t, ceiling = math.fsum(map(float, parts)), math.inf
        r["tolerance"], r["gated"] = t, r["eligible"] and t <= ceiling
        if r["eligible"] and not r["gated"]:
            r["reason"] = "tolerance_above_ceiling"
        rows.append(r)
        base = ref + float(rng.normal(0, 6))
        v = dict(
            run=base + float(rng.normal(0, scale)),
            seed=[base + float(x) for x in rng.normal(0, scale, seeds)],
        )
        v["design"] = [
            v["run"] + float(x) for x in rng.normal(0, scale, count)
        ]
        if rng.random() < 0.08:
            v["design"] = [v["run"]] * count
        if log and rng.random() < 0.08:
            v = dict(run=0.0, seed=[0.0] * seeds, design=[0.0] * count)
        values[r["cell"]] = v
    return (
        rows,
        a_rows,
        s_rows,
        values,
        dict(
            count=count,
            seeds=seeds,
            factor=factor,
            degrees=degrees,
            multiple=multiple,
            decimals=decimals,
        ),
    )


def same(got, want):
    if want is None:
        return pd.isna(got)
    return got == pytest.approx(want, rel=1e-9, abs=1e-12)


def test_drawn_gates_match_a_plain_scorer():
    from scipy import stats

    rng = np.random.default_rng(int(os.environ.get("SEED0", "7")))
    seen = {}
    done = 0
    while done < DRAWS:
        rows, a_rows, s_rows, values, k = drawn_gate(rng)
        gated = [r for r in rows if r["gated"]]
        flat = [values[r["cell"]] for r in gated]
        if (
            not gated
            or all(set(v["design"]) == {v["run"]} for v in flat)
            or all(set(v["seed"]) == {v["run"]} for v in flat)
        ):
            continue
        done += 1
        cells = cells_of(
            *[
                {c: r[c] for c in CELLS}
                | ({"reason": None} if r["eligible"] else {})
                for r in rows
            ]
        )
        cells = cells.sample(frac=1, random_state=int(rng.integers(1e6)))
        p = plan(
            cells,
            survey_rules={
                m: rule(
                    Comparison.TWO_SAMPLES, k["multiple"], k["decimals"], c
                )
                for m, c in (("log_ratio", 0.3), ("difference", 25.0))
            },
            survey_spread=spread(*s_rows),
            allowances=pd.DataFrame(
                a_rows, columns=["cell", "component", "amount", "basis"]
            ),
            design=ReplicateDesign(k["count"], k["factor"], FROZEN),
            degrees=k["degrees"],
            minimum_seeds=k["seeds"],
        )
        q = 1 - 0.05 / (2 * len(gated))
        critical = (
            NormalDist().inv_cdf(q)
            if k["degrees"] == math.inf
            else float(stats.t.ppf(q, k["degrees"]))
        )
        assert p.critical == pytest.approx(critical, rel=1e-9)
        table = p.table.set_index("cell")
        for r in rows:
            got = table.loc[r["cell"]]
            assert bool(got["gated"]) is r["gated"]
            assert (
                same(got["reason"], None)
                if r["reason"] is None
                else (got["reason"] == r["reason"])
            )
            if r["eligible"]:
                assert got["tolerance"] == pytest.approx(r["tolerance"])
        v = pd.concat(
            [
                values_of(c, x["run"], x["seed"], x["design"])
                for c, x in values.items()
            ]
        )
        v = v.sample(frac=1, random_state=int(rng.integers(1e6)))
        s = g.score_gate(p, cells, v)
        want, gate = plain(rows, values, k["factor"], critical)
        assert s.verdict == gate
        assert set(s.table["cell"]) == set(values) and len(s.table) == len(
            rows
        )
        table = s.table.set_index("cell")
        for r in rows:
            got, ((m, se, dv, lo, hi), (verdict, reason)) = (
                table.loc[r["cell"]],
                want[r["cell"]],
            )
            assert same(got["distance"], m)
            assert same(got["simulation_error"], se)
            assert same(got["design_variance"], dv)
            if r["gated"]:
                assert same(got["lower"], lo) and same(got["upper"], hi)
                assert got["verdict"] == verdict
                assert (
                    same(got["reason"], None)
                    if reason is None
                    else (got["reason"] == reason)
                )
                key = reason or verdict
                seen[key] = seen.get(key, 0) + 1
            else:
                assert pd.isna(got["lower"]) and pd.isna(got["upper"])
                assert got["verdict"] == "report_only"
                assert got["reason"] == r["reason"]
    print(seen)
    assert len(seen) == 6 or DRAWS < 100


# --- pass rates against a plain simulation ----------------------------------


def test_pass_rates_of_a_survey_and_a_census_cell():
    cells = cells_of(
        dict(cell="s", source_class="survey", measure="log_ratio"),
        dict(cell="c", source_class="census"),
    )
    p = plan(
        cells,
        survey_rules={"log_ratio": rule(Comparison.TWO_HALVES)},
        survey_spread=spread(("s", 200.0, 100.0)),
        allowances=allow(c=dict(zip(CENSUS, [2.0, 0, 0, 0, 0], strict=True))),
        degrees=12,
        minimum_seeds=9,
        source=PROPOSED,
    )
    noise = pd.DataFrame(
        [("s", 0.003, 0.002, 0.004), ("c", None, 0.2, 0.15)],
        columns=[
            "cell",
            "reference_variance",
            "design_variance",
            "seed_variance",
        ],
    )
    profiles = pd.DataFrame(
        [
            ("true", "s", 0.0),
            ("true", "c", 0.0),
            ("wrong", "s", 0.1),
            ("wrong", "c", -3.5),
        ],
        columns=["profile", "cell", "distance"],
    )
    got = g.pass_rates(
        p, noise, profiles, seed_repeats=9, trials=20_000, seed=3
    )
    rng = np.random.default_rng(99)
    n = 40_000
    want = {}
    for name, errors in (("true", (0.0, 0.0)), ("wrong", (0.1, -3.5))):
        inside, outside = np.ones(n, bool), np.zeros(n, bool)
        for (ref, des, one), e, t in zip(
            ((0.003, 0.002, 0.004), (0.0, 0.2, 0.15)),
            errors,
            (0.321, 2.0),
            strict=True,
        ):
            d = e + rng.normal(0, math.sqrt(ref + des + one / 10), n)
            des2 = des * rng.chisquare(12, n) / 12
            mc2 = one * rng.chisquare(9, n) / 9 / 10
            half = p.critical * np.sqrt(ref + des2 + mc2)
            fine = np.sqrt(mc2) < t / 10
            inside &= fine & (d - half > -t) & (d + half < t)
            outside |= fine & ((d - half >= t) | (d + half <= -t))
        want[name] = {
            "outside": outside.mean(),
            "inside": inside.mean(),
            "too_imprecise": (~inside & ~outside).mean(),
        }
    table = got.set_index(["profile", "verdict"])
    print(want, table, sep="\n")
    for name, shares in want.items():
        for verdict, share in shares.items():
            assert table.loc[(name, verdict), "share"] == pytest.approx(
                share, abs=0.015
            )
        assert table.loc[name]["share"].sum() == pytest.approx(1)
    assert (
        (got["lower"] <= got["share"]) & (got["share"] <= got["upper"])
    ).all()
