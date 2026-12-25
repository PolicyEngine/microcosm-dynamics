"""Check gate tolerances, verdicts and pass rates on invented data only."""

from __future__ import annotations

import math
import statistics
from dataclasses import FrozenInstanceError

import numpy as np
import pandas as pd
import pytest
from pandas.testing import assert_frame_equal
from scipy.integrate import quad
from scipy.stats import chi2, norm, t

from populace_dynamics.open_population.acs_reader import ReplicateDesign
from populace_dynamics.open_population.conventions import (
    ConventionSource,
    ConventionStatus,
)
from populace_dynamics.open_population.errors import OpenPopulationError
from populace_dynamics.open_population.gate_scoring import (
    Comparison,
    InvalidGateTable,
    PlanChanged,
    RecordNotFrozen,
    RepeatMissing,
    RepeatsIdentical,
    SurveyRule,
    ToleranceUnset,
    WrongProcedure,
    pass_rates,
    plan_gate,
    score_gate,
)

ADMINISTRATIVE = ("vintage", "measurement", "concept", "coverage", "rounding")
CENSUS = ("coverage", "concept", "date", "disclosure", "rounding")
INVENTED, PROPOSED, FROZEN = (
    ConventionSource(f"{status.value} record", status)
    for status in ConventionStatus
)
NO_SPREAD = pd.DataFrame(columns=["cell", "level", "variance"])
NO_ALLOWANCES = pd.DataFrame(columns=["cell", "component", "amount", "basis"])


def _cell(cell: str, **changes: object) -> dict:
    row = {
        "cell": cell,
        "family": "toy",
        "source_class": "administrative",
        "measure": "difference",
        "reference": 100.0,
        "reference_variance": None,
        "eligible": True,
        "reason": None,
    }
    assert set(changes) <= set(row)
    return row | changes


def _survey(cell: str, **changes: object) -> dict:
    row = {
        "source_class": "survey",
        "measure": "log_ratio",
        "reference": 200.0,
        "reference_variance": 100.0,
    }
    return _cell(cell, **(row | changes))


def _allowances(
    amounts: dict[str, float], components: tuple[str, ...] = ADMINISTRATIVE
) -> pd.DataFrame:
    """Put each cell's whole tolerance on coverage and write the zeros out."""
    return pd.DataFrame(
        [
            {
                "cell": cell,
                "component": component,
                "amount": amount if component == "coverage" else 0.0,
                "basis": "invented",
            }
            for cell, amount in amounts.items()
            for component in components
        ]
    )


def _spread(**variances: float) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"cell": cell, "level": 200.0, "variance": variance}
            for cell, variance in variances.items()
        ]
    )


def _rule(
    comparison: Comparison = Comparison.ONE_SAMPLE,
    source: ConventionSource = INVENTED,
    ceiling: float = math.log(1.5),
) -> SurveyRule:
    """Take the numbers that §5.3 proposes."""
    return SurveyRule(comparison, 4, 3, ceiling, source)


def _plan(cells: list[dict], **changes: object):
    arguments = {
        "cell_rules": {"dates": INVENTED},
        "survey_rules": {},
        "survey_spread": NO_SPREAD,
        "allowances": NO_ALLOWANCES,
        "design": ReplicateDesign(4, 0.5, INVENTED),
        "degrees": math.inf,
        "minimum_seeds": 2,
        "source": INVENTED,
    }
    assert set(changes) <= set(arguments)
    return plan_gate(pd.DataFrame(cells), **(arguments | changes))


def _values(**draws: tuple[float, list[float], list[float]]) -> pd.DataFrame:
    """Lay out each cell's run, seed and design values."""
    return pd.DataFrame(
        [
            {"cell": cell, "source": source, "repeat": repeat, "value": value}
            for cell, (run, seeds, design) in draws.items()
            for source, block in (
                ("run", [run]),
                ("seed", seeds),
                ("design", design),
            )
            for repeat, value in enumerate(block)
        ]
    )


def _line(score, cell: str) -> pd.Series:
    return score.table.set_index("cell").loc[cell]


# Tolerances.


@pytest.mark.parametrize(
    ("comparison", "tolerance"),
    [
        (Comparison.ONE_SAMPLE, 0.160),
        (Comparison.TWO_SAMPLES, 0.227),
        (Comparison.TWO_HALVES, 0.321),
    ],
)
def test_a_survey_tolerance_follows_its_comparison(comparison, tolerance):
    plan = _plan(
        [_survey("a")],
        survey_rules={"log_ratio": _rule(comparison)},
        survey_spread=_spread(a=100.0),
    )
    assert plan.table["tolerance"].tolist() == [tolerance]
    assert plan.table["gated"].tolist() == [True]


def test_a_cell_above_the_ceiling_is_reported_and_not_gated():
    plan = _plan(
        [_survey("near"), _survey("far")],
        survey_rules={"log_ratio": _rule(Comparison.TWO_HALVES)},
        survey_spread=_spread(near=100.0, far=400.0),
    )
    table = plan.table.set_index("cell")
    assert table["tolerance"].to_dict() == {"near": 0.321, "far": 0.642}
    assert table["gated"].to_dict() == {"near": True, "far": False}
    assert table["reason"].to_dict() == {
        "near": None,
        "far": "tolerance_above_ceiling",
    }
    assert plan.critical == pytest.approx(norm.ppf(0.975))


@pytest.mark.parametrize(("ceiling", "gated"), [(0.321, True), (0.32, False)])
def test_a_tolerance_at_the_ceiling_is_gated(ceiling, gated):
    plan = _plan(
        [_survey("a"), _cell("b")],
        survey_rules={
            "log_ratio": _rule(Comparison.TWO_HALVES, INVENTED, ceiling)
        },
        survey_spread=_spread(a=100.0),
        allowances=_allowances({"b": 10.0}),
    )
    assert plan.table["gated"].tolist() == [gated, True]


def test_a_survey_difference_keeps_the_unit_of_the_reference():
    spread = _spread(a=100.0).assign(level=0.0)
    plan = _plan(
        [_survey("a", measure="difference", reference=0.0)],
        survey_rules={"difference": _rule(ceiling=50.0)},
        survey_spread=spread,
    )
    # A standard error of 10 in place of 0.05, so 200 times 0.160456.
    assert plan.table["tolerance"].tolist() == [32.091]


@pytest.mark.parametrize(
    ("source_class", "components"),
    [
        ("administrative", ADMINISTRATIVE),
        ("census", CENSUS),
    ],
)
def test_other_tolerances_add_up_their_allowances(source_class, components):
    allowances = _allowances({"a": 0.0}, components)
    allowances["amount"] = [0.004, 0, 0.003, 0.002, 0.001]
    plan = _plan(
        [_cell("a", source_class=source_class, measure="log_ratio")],
        allowances=allowances,
    )
    assert plan.table["tolerance"].tolist() == [0.010]


@pytest.mark.parametrize("absent", ["row", "amount"])
@pytest.mark.parametrize("component", ADMINISTRATIVE)
def test_a_missing_allowance_stops_the_plan(component, absent):
    allowances = _allowances({"a": 10.0})
    at = allowances["component"] == component
    if absent == "row":
        allowances = allowances[~at]
    else:
        allowances.loc[at, "amount"] = np.nan
    with pytest.raises(ToleranceUnset, match=component):
        _plan([_cell("a")], allowances=allowances)


# Two gated cells beside two that aren't.


def _two_cells(tolerance: float):
    """Gate A and B; set one cell aside and lift one above its ceiling."""
    cells = [
        _cell("set aside", eligible=False, reason="too_few", reference=None),
        _cell("A"),
        _survey("wide"),
        _cell("B", reference=80.0),
    ]
    plan = _plan(
        cells,
        survey_rules={"log_ratio": _rule(Comparison.TWO_HALVES)},
        survey_spread=_spread(wide=400.0),
        allowances=_allowances({"A": tolerance, "B": tolerance}),
    )
    draws = (102.0, [104.0, 103.0], [104.0, 100.0, 103.0, 101.0])
    values = _values(
        **{name: draws for name in ("wide", "B", "set aside", "A")}
    )
    return plan, score_gate(plan, pd.DataFrame(cells), values)


@pytest.mark.parametrize(
    ("tolerance", "first", "second", "gate"),
    [
        (10.0, ("inside", None), ("outside", None), "outside"),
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
def test_two_cells_get_their_verdicts(tolerance, first, second, gate):
    plan, score = _two_cells(tolerance)
    for name, verdict, distance, lower, upper in (
        ("A", first, 3.0, -2.176, 8.176),
        ("B", second, 23.0, 17.824, 28.176),
    ):
        line = _line(score, name)
        assert (line["verdict"], line["reason"]) == verdict
        assert line["distance"] == pytest.approx(distance)
        assert line["simulation_error"] == pytest.approx(0.5774, abs=5e-5)
        assert line["lower"] == pytest.approx(lower, abs=5e-4)
        assert line["upper"] == pytest.approx(upper, abs=5e-4)
    assert (score.verdict, score.status) == (gate, plan.status)
    assert list(score.table["cell"]) == list(plan.table["cell"])


def test_cells_that_are_not_gated_are_reported_without_bounds():
    _, score = _two_cells(10.0)
    aside, wide = _line(score, "set aside"), _line(score, "wide")
    assert (aside["verdict"], aside["reason"]) == ("report_only", "too_few")
    assert math.isnan(aside["distance"])
    assert wide["verdict"] == "report_only"
    assert wide["reason"] == "tolerance_above_ceiling"
    logs = [math.log(value / 200) for value in (102, 104, 103)]
    assert wide["distance"] == pytest.approx(statistics.mean(logs))
    assert wide["reference_variance"] == pytest.approx(100 / 200**2)
    unbounded = score.table.set_index("cell").loc[["set aside", "wide"]]
    assert unbounded[["lower", "upper"]].isna().all(axis=None)


def test_bounds_count_every_gated_cell():
    plan, score = _two_cells(8.0)
    assert plan.critical == pytest.approx(2.2414, abs=5e-5)
    assert _line(score, "A")["reason"] == "bound_crosses_tolerance"


def test_bounds_count_the_gated_cells_of_all_families():
    plan = _plan(
        [_cell("a", family="births"), _cell("b", family="stocks")],
        allowances=_allowances({"a": 10.0, "b": 10.0}),
    )
    assert plan.critical == pytest.approx(2.2414, abs=5e-5)


def test_too_few_draws_give_no_verdict():
    _, score = _two_cells(5.0)
    line = _line(score, "B")
    assert line["lower"] > 5.0
    assert line["verdict"] == "too_imprecise"
    assert line["reason"] == "simulation_error"


def test_a_simulation_error_of_exactly_a_tenth_is_too_much():
    # Two draws, 100 and 102, have a standard error of 1.
    cells = [_cell("a")]
    values = _values(a=(100.0, [102.0], [101.0, 100.0, 100.0, 99.0]))
    verdicts = []
    for tolerance in (10.0, 10.1):
        plan = _plan(
            cells, allowances=_allowances({"a": tolerance}), minimum_seeds=1
        )
        score = score_gate(plan, pd.DataFrame(cells), values)
        assert _line(score, "a")["simulation_error"] == 1.0
        verdicts.append(score.verdict)
    assert verdicts == ["too_imprecise", "inside"]


def test_design_repeats_belong_to_the_run():
    _, score = _two_cells(10.0)
    assert _line(score, "A")["design_variance"] == pytest.approx(5.0)


def test_a_gate_is_inside_when_every_gated_cell_is():
    cells = [_cell("a"), _cell("b", eligible=False, reason="too_few")]
    plan = _plan(cells, allowances=_allowances({"a": 10.0}))
    draws = (102.0, [104.0, 103.0], [104.0, 100.0, 103.0, 101.0])
    score = score_gate(plan, pd.DataFrame(cells), _values(a=draws, b=draws))
    assert score.verdict == "inside"


def test_a_distance_below_the_limit_is_outside_too():
    cells = [_cell("a", reference=130.0)]
    plan = _plan(cells, allowances=_allowances({"a": 10.0}))
    draws = (102.0, [104.0, 103.0], [104.0, 100.0, 103.0, 101.0])
    score = score_gate(plan, pd.DataFrame(cells), _values(a=draws))
    assert score.verdict == "outside"
    assert _line(score, "a")["upper"] < -10.0


@pytest.mark.parametrize("reference", [80.0, 126.0])
def test_a_bound_at_the_limit_decides_nothing_alone(reference):
    """Put the tolerance on either bound, and just above it."""
    cells = [_cell("a", reference=reference)]
    draws = (102.0, [104.0, 103.0], [104.0, 100.0, 103.0, 101.0])

    def scored(tolerance: float) -> pd.Series:
        plan = _plan(cells, allowances=_allowances({"a": tolerance}))
        score = score_gate(plan, pd.DataFrame(cells), _values(a=draws))
        return _line(score, "a")

    near, far = sorted(scored(99.0)[["lower", "upper"]].abs())
    assert (near, far) == pytest.approx((18.4737, 27.5263), abs=5e-5)
    assert scored(far)["reason"] == "bound_crosses_tolerance"
    assert scored(math.nextafter(far, 99))["verdict"] == "inside"
    assert scored(near)["verdict"] == "outside"
    above = scored(math.nextafter(near, 99))
    assert above["reason"] == "bound_crosses_tolerance"


@pytest.mark.parametrize("reference", [0.0, -3.0])
def test_a_difference_may_be_zero_or_negative(reference):
    cells = [_cell("a", reference=reference)]
    plan = _plan(cells, allowances=_allowances({"a": 10.0}))
    draws = (0.0, [2.0, 1.0], [2.0, -2.0, 1.0, -1.0])
    score = score_gate(plan, pd.DataFrame(cells), _values(a=draws))
    assert _line(score, "a")["distance"] == pytest.approx(1.0 - reference)
    assert score.verdict == "inside"


def test_a_still_design_is_named_before_too_few_draws():
    cells = [_cell("still"), _cell("moves")]
    plan = _plan(cells, allowances=_allowances({"still": 10.0, "moves": 10.0}))
    noisy = [90.0, 114.0]
    values = _values(
        still=(102.0, noisy, [102.0] * 4),
        moves=(102.0, noisy, [104.0, 100.0, 103.0, 101.0]),
    )
    score = score_gate(plan, pd.DataFrame(cells), values)
    reasons = ["no_design_spread", "simulation_error"]
    assert score.table["reason"].tolist() == reasons


# One survey cell.


@pytest.mark.parametrize(
    ("comparison", "verdict", "reason"),
    [
        (Comparison.TWO_HALVES, "inside", None),
        (
            Comparison.ONE_SAMPLE,
            "too_imprecise",
            "bound_crosses_tolerance",
        ),
    ],
)
def test_reference_noise_widens_the_bounds(comparison, verdict, reason):
    cells = [_survey("a")]
    plan = _plan(
        cells,
        survey_rules={"log_ratio": _rule(comparison)},
        survey_spread=_spread(a=100.0),
        design=ReplicateDesign(4, 0.25, INVENTED),
    )
    up, down = (220 * math.exp(step) for step in (0.02, -0.02))
    seeds = [220 * math.exp(step) for step in (0.01, -0.01)]
    values = _values(a=(220.0, seeds, [up, down, up, down]))
    score = score_gate(plan, pd.DataFrame(cells), values)
    line = _line(score, "a")
    assert plan.critical == pytest.approx(1.9600, abs=5e-5)
    assert line["distance"] == pytest.approx(0.09531, abs=5e-6)
    assert line["reference_variance"] == pytest.approx(0.0025)
    assert line["lower"] == pytest.approx(-0.0108, abs=5e-5)
    assert line["upper"] == pytest.approx(0.2015, abs=5e-5)
    assert (line["verdict"], line["reason"]) == (verdict, reason)


# Refusals.


def _plan_a(**changes: object):
    return _plan(
        [_cell("a")], **({"allowances": _allowances({"a": 10.0})} | changes)
    )


def _score_a(cells: list[dict] | None = None, **draws: object):
    """Score one plain cell after the named changes."""
    row = _cell("a", measure="log_ratio")
    plan = _plan([row], allowances=_allowances({"a": 0.3}))
    parts = {
        "run": 102.0,
        "seeds": [104.0, 103.0],
        "design": [104.0, 100.0, 103.0, 101.0],
    }
    values = _values(a=tuple((parts | draws).values()))
    return score_gate(plan, pd.DataFrame(cells or [row]), values)


def _survey_plan(**changes: object):
    arguments = {
        "survey_rules": {"log_ratio": _rule()},
        "survey_spread": _spread(a=100.0),
    }
    return _plan([_survey("a")], **(arguments | changes))


@pytest.mark.parametrize(
    "changes",
    [
        {"survey_rules": {}},
        {"survey_rules": {"difference": _rule()}},
        {"survey_spread": NO_SPREAD},
        {"survey_spread": _spread(a=np.nan)},
        {"survey_spread": _spread(a=100.0).assign(level=np.nan)},
        {"survey_spread": _spread(a=0.0)},
        {"survey_spread": _spread(a=1e-6)},
    ],
)
def test_a_survey_cell_needs_a_rule_and_a_spread(changes):
    with pytest.raises(ToleranceUnset):
        _survey_plan(**changes)


def test_a_tolerance_of_zero_is_unset():
    with pytest.raises(ToleranceUnset, match="a"):
        _plan_a(allowances=_allowances({"a": 0.0}))


def test_a_cell_set_aside_needs_no_tolerance():
    aside = _cell("b", eligible=False, reason="too_few")
    plan = _plan([_cell("a"), aside], allowances=_allowances({"a": 10.0}))
    assert plan.table["gated"].tolist() == [True, False]
    assert math.isnan(plan.table["tolerance"][1])


def test_no_class_borrows_anothers_procedure():
    both = [_cell("a"), _survey("s")]
    survey = {
        "survey_rules": {"log_ratio": _rule()},
        "survey_spread": _spread(s=100.0),
    }
    with pytest.raises(WrongProcedure, match="s"):
        _plan(both, allowances=_allowances({"a": 10.0, "s": 10.0}), **survey)
    with pytest.raises(WrongProcedure, match="a"):
        _plan_a(survey_spread=_spread(a=100.0))
    with pytest.raises(WrongProcedure, match="a"):
        _score_a([_cell("a", measure="log_ratio", reference_variance=1.0)])
    with pytest.raises(WrongProcedure, match="a"):
        _rates_a(noise={"reference_variance": 1.0})


def test_an_invented_source_stands_beside_no_other():
    for changes in (
        {"source": FROZEN},
        {"cell_rules": {"dates": INVENTED, "age at birth": FROZEN}},
        {"design": ReplicateDesign(4, 0.5, PROPOSED)},
        {"survey_rules": {"log_ratio": _rule(source=FROZEN)}},
    ):
        with pytest.raises(RecordNotFrozen, match="invented"):
            _survey_plan(**changes)


@pytest.mark.parametrize(
    "weak", ["source", "cell_rules", "design", "survey_rules"]
)
def test_the_weakest_source_sets_the_status(weak):
    def sources(source: ConventionSource) -> dict:
        return {
            "source": source,
            "cell_rules": {"dates": source, "attained age": FROZEN},
            "design": ReplicateDesign(4, 0.5, source),
            "survey_rules": {"log_ratio": _rule(source=source)},
        }

    frozen = sources(FROZEN)
    assert _survey_plan(**frozen).status is ConventionStatus.FROZEN
    mixed = _survey_plan(**(frozen | {weak: sources(PROPOSED)[weak]}))
    assert mixed.status is ConventionStatus.PROPOSED


def test_one_proposed_rule_behind_the_cells_stops_the_score():
    cells = [_cell("a")]
    values = _values(a=(102.0, [104.0, 103.0], [104.0, 100.0, 103.0, 101.0]))

    def scored(dates: ConventionSource):
        plan = _plan(
            cells,
            cell_rules={"cells": FROZEN, "dates": dates, "births": FROZEN},
            allowances=_allowances({"a": 10.0}),
            design=ReplicateDesign(4, 0.5, FROZEN),
            source=FROZEN,
        )
        return score_gate(plan, pd.DataFrame(cells), values)

    assert scored(FROZEN).status is ConventionStatus.FROZEN
    with pytest.raises(RecordNotFrozen, match="proposed"):
        scored(PROPOSED)


def test_a_plan_keeps_the_rules_behind_its_cells():
    rules = {"dates": INVENTED, "age at birth": INVENTED}
    plan = _plan_a(cell_rules=rules)
    kept = dict(rules)
    rules.clear()
    assert dict(plan.cell_rules) == kept
    with pytest.raises(TypeError):
        plan.cell_rules["dates"] = FROZEN


def test_the_rules_behind_the_cells_have_no_default():
    with pytest.raises(TypeError, match="cell_rules"):
        plan_gate(
            pd.DataFrame([_cell("a")]),
            survey_rules={},
            survey_spread=NO_SPREAD,
            allowances=_allowances({"a": 10.0}),
            design=ReplicateDesign(4, 0.5, INVENTED),
            degrees=math.inf,
            minimum_seeds=2,
            source=INVENTED,
        )


def test_a_proposed_plan_is_not_scored_but_its_power_is_checked():
    cells = [_cell("a")]
    plan = _plan(
        cells,
        cell_rules={"dates": PROPOSED},
        allowances=_allowances({"a": 10.0}),
        design=ReplicateDesign(4, 0.5, PROPOSED),
        source=PROPOSED,
    )
    draws = (102.0, [104.0, 103.0], [104.0, 100.0, 103.0, 101.0])
    with pytest.raises(RecordNotFrozen, match="proposed"):
        score_gate(plan, pd.DataFrame(cells), _values(a=draws))
    assert len(_rates_a(plan)) == 3


@pytest.mark.parametrize(
    "change",
    [
        {"cell": "b"},
        {"family": "other"},
        {"source_class": "census"},
        {"measure": "difference"},
        {"eligible": False, "reason": "too_few"},
    ],
)
def test_cells_stay_as_planned(change):
    row = _cell("a", measure="log_ratio")
    _score_a([row])
    with pytest.raises(PlanChanged):
        _score_a([row | change])
    with pytest.raises(PlanChanged):
        _score_a([row, row | {"cell": "b"} | change])


def test_a_changed_reason_changes_the_plan():
    aside = _cell("b", eligible=False, reason="too_few")
    cells = [_cell("a"), aside]
    plan = _plan(cells, allowances=_allowances({"a": 10.0}))
    draws = (102.0, [104.0, 103.0], [104.0, 100.0, 103.0, 101.0])
    values = _values(a=draws, b=draws)
    score_gate(plan, pd.DataFrame(cells), values)
    changed = pd.DataFrame([_cell("a"), aside | {"reason": "too_wide"}])
    with pytest.raises(PlanChanged, match="b"):
        score_gate(plan, changed, values)


def test_every_repeat_holds_every_cell():
    cells = [_cell("a"), _cell("b", eligible=False, reason="too_few")]
    plan = _plan(cells, allowances=_allowances({"a": 10.0}))
    draws = (102.0, [104.0, 103.0], [104.0, 100.0, 103.0, 101.0])
    values = _values(a=draws, b=draws)
    score_gate(plan, pd.DataFrame(cells), values)
    for at in values.index:
        with pytest.raises(RepeatMissing):
            score_gate(plan, pd.DataFrame(cells), values.drop(at))
        empty = values.copy()
        empty.loc[at, "value"] = np.nan
        if values["cell"][at] == "a":
            with pytest.raises(RepeatMissing, match="a"):
                score_gate(plan, pd.DataFrame(cells), empty)
        else:
            score_gate(plan, pd.DataFrame(cells), empty)


@pytest.mark.parametrize(
    "draws",
    [
        {"seeds": [104.0]},
        {"seeds": []},
        {"design": [104.0, 100.0, 103.0]},
        {"design": [104.0, 100.0, 103.0, 101.0, 102.5]},
    ],
)
def test_the_planned_number_of_repeats_is_needed(draws):
    with pytest.raises(RepeatMissing):
        _score_a(**draws)


def test_a_gap_in_the_repeats_is_a_missing_repeat():
    plan = _plan_a()
    values = _values(a=(102.0, [104.0, 103.0, 105.0], [104.0, 100, 103, 101]))
    gap = values[(values["source"] != "seed") | (values["repeat"] != 1)]
    with pytest.raises(RepeatMissing, match="seed repeat 1"):
        score_gate(plan, pd.DataFrame([_cell("a")]), gap)


@pytest.mark.parametrize(
    "draws", [{"seeds": [102.0] * 2}, {"design": [102.0] * 4}]
)
def test_repeats_that_all_equal_the_run_are_refused(draws):
    with pytest.raises(RepeatsIdentical):
        _score_a(**draws)


def test_repeats_that_only_round_leave_a_cell_without_spread():
    cells = [_cell("still"), _cell("moves")]
    plan = _plan(cells, allowances=_allowances({"still": 10.0, "moves": 10.0}))
    seeds = [101.5, 100.5]
    rounded = [101.0, 101.0, 101.0, np.nextafter(101.0, 200)]
    values = _values(
        still=(101.0, seeds, rounded),
        moves=(101.0, seeds, [101.5, 100.5, 101.5, 100.5]),
    )
    score = score_gate(plan, pd.DataFrame(cells), values)
    still, moves = _line(score, "still"), _line(score, "moves")
    assert (still["verdict"], still["reason"]) == (
        "too_imprecise",
        "no_design_spread",
    )
    assert still["design_variance"] == 0.0
    assert moves["verdict"] == "inside"
    assert score.verdict == "too_imprecise"


@pytest.mark.parametrize("measure", ["difference", "log_ratio"])
@pytest.mark.parametrize("source", ["seeds", "design"])
def test_repeats_that_all_round_to_the_run_are_refused(source, measure):
    draws = {
        "seeds": [104.0, 103.0],
        "design": [104.0, 100.0, 103.0, 101.0],
    }
    equal = len(draws[source]) - 1
    draws[source] = [np.nextafter(102.0, 0)] + [102.0] * equal
    cells = [_cell("a", measure=measure)]
    plan = _plan(cells, allowances=_allowances({"a": 10.0}))
    values = _values(a=(102.0, draws["seeds"], draws["design"]))
    kind = "seed" if source == "seeds" else "design"
    with pytest.raises(RepeatsIdentical, match=kind):
        score_gate(plan, pd.DataFrame(cells), values)


@pytest.mark.parametrize(
    ("run", "reference", "step", "moved"),
    [
        # A billionth of the larger of run and reference, of either sign.
        (1000.0, 100.0, 0.9e-6, False),
        (1000.0, 100.0, 1.1e-6, True),
        (100.0, 1000.0, 0.9e-6, False),
        (100.0, 1000.0, 1.1e-6, True),
        (0.0, -1000.0, 0.9e-6, False),
        (0.0, -1000.0, 1.1e-6, True),
        (-1000.0, 0.0, -0.9e-6, False),
        (-1000.0, 0.0, -1.1e-6, True),
        # At 0 against 0 only an equal value stays.
        (0.0, 0.0, 0.0, False),
        (0.0, 0.0, 1e-30, True),
    ],
)
def test_a_billionth_of_run_or_reference_is_rounding(
    run, reference, step, moved
):
    cells = [_cell("a", reference=reference), _cell("moves")]
    plan = _plan(cells, allowances=_allowances({"a": 1e4, "moves": 10.0}))
    seeds = [run + 2.0, run - 1.0]
    values = _values(
        a=(run, seeds, [run, run + step, run, run]),
        moves=(102.0, [104.0, 103.0], [104.0, 100.0, 103.0, 101.0]),
    )
    line = _line(score_gate(plan, pd.DataFrame(cells), values), "a")
    assert bool(line["design_variance"] > 0) is moved
    assert line["reason"] == (None if moved else "no_design_spread")


def test_a_reported_cell_that_moves_does_not_help_the_gated_ones():
    cells = [_cell("a"), _cell("b", eligible=False, reason="too_few")]
    plan = _plan(cells, allowances=_allowances({"a": 10.0}))
    moving = (102.0, [104.0, 103.0], [104.0, 100.0, 103.0, 101.0])
    for still in (
        (102.0, [102.0] * 2, moving[2]),
        (102.0, moving[1], [102.0] * 4),
    ):
        with pytest.raises(RepeatsIdentical):
            score_gate(plan, pd.DataFrame(cells), _values(a=still, b=moving))


def test_some_cells_may_stay_still_beside_one_that_moves():
    moving = (102.0, [104.0, 103.0], [104.0, 100.0, 103.0, 101.0])
    draws = {
        "moves": moving,
        "same seeds": (102.0, [102.0] * 2, moving[2]),
        "same design": (102.0, moving[1], [102.0] * 4),
        "empty": (0.0, [0.0] * 2, [0.0] * 4),
    }
    cells = [_cell(name, measure="log_ratio") for name in draws]
    plan = _plan(cells, allowances=_allowances(dict.fromkeys(draws, 0.3)))
    score = score_gate(plan, pd.DataFrame(cells), _values(**draws))
    table = score.table.set_index("cell")
    assert table["verdict"].to_dict() == {
        "moves": "inside",
        "same seeds": "inside",
        "same design": "too_imprecise",
        "empty": "too_imprecise",
    }
    assert table["reason"].to_dict() == {
        "moves": None,
        "same seeds": None,
        "same design": "no_design_spread",
        "empty": "no_log_ratio",
    }
    assert table["simulation_error"]["same seeds"] == 0.0
    assert score.verdict == "too_imprecise"


@pytest.mark.parametrize(
    ("reference", "draws"),
    [(0.0, {}), (100.0, {"design": [104.0, 0.0, 103.0, 101.0]})],
)
def test_one_zero_is_enough_for_no_log_ratio(reference, draws):
    row = _cell("a", measure="log_ratio", reference=reference)
    line = _line(_score_a([row], **draws), "a")
    assert (line["verdict"], line["reason"]) == (
        "too_imprecise",
        "no_log_ratio",
    )
    assert math.isnan(line["lower"]) and math.isnan(line["upper"])


@pytest.mark.parametrize(
    "changes",
    [
        {"degrees": 0},
        {"degrees": math.nan},
        {"degrees": True},
        {"minimum_seeds": 0},
        {"minimum_seeds": 2.0},
        {"source": "a record"},
        {"design": (4, 0.5)},
        {"survey_rules": {"ratio": _rule()}},
        {"survey_rules": {"log_ratio": 0.3}},
        {"survey_rules": None},
        {"cell_rules": {}},
        {"cell_rules": None},
        {"cell_rules": INVENTED},
        {"cell_rules": [("dates", INVENTED)]},
        {"cell_rules": {"dates": "a record"}},
        {"cell_rules": {"dates": INVENTED, "cells": None}},
        {"cell_rules": {" ": INVENTED}},
        {"cell_rules": {1: INVENTED}},
        {"degrees": 10**400},
        {"allowances": _allowances({"a": 10.0, "b": 10.0})},
        {"allowances": _allowances({"a": 10.0}, CENSUS)},
        {"allowances": _allowances({"a": -10.0})},
        {"allowances": _allowances({"a": math.inf})},
        {"allowances": _allowances({"a": 10.0}).assign(basis=" ")},
        {"allowances": _allowances({"a": 10.0}).assign(amount="1")},
        {"allowances": _allowances({"a": 10.0}).drop(columns="basis")},
        {"allowances": pd.concat([_allowances({"a": 10.0})] * 2)},
    ],
)
def test_a_plan_refuses_arguments_it_cannot_read(changes):
    with pytest.raises(InvalidGateTable):
        _plan_a(**changes)


@pytest.mark.parametrize(
    "cells",
    [
        [_cell("a"), _cell("a")],
        [_cell("a", eligible=False, reason="too_few")],
        [_cell("a", eligible=1)],
        [_cell("a", eligible=False)],
        [_cell("a", reason="too_few")],
        [_cell("a", reason=["too_few", "too_wide"])],
        [_cell("a", source_class="vital")],
        [_cell("a", measure="ratio")],
        [_cell("a", family=None)],
        [_cell("a") | {"note": "x"}],
    ],
)
def test_a_plan_refuses_cells_it_cannot_read(cells):
    with pytest.raises(InvalidGateTable):
        _plan(cells, allowances=_allowances({"a": 10.0}))


@pytest.mark.parametrize("variance", [-1.0, math.inf])
def test_a_spread_is_a_finite_variance_at_a_positive_level(variance):
    with pytest.raises(InvalidGateTable):
        _survey_plan(survey_spread=_spread(a=variance))
    with pytest.raises(InvalidGateTable):
        _survey_plan(survey_spread=_spread(a=100.0).assign(level=0.0))


@pytest.mark.parametrize(
    "changes",
    [
        {"comparison": 2},
        {"sd_multiple": 0},
        {"decimals": 2.5},
        {"ceiling": math.inf},
        {"source": None},
    ],
)
def test_a_survey_rule_is_complete(changes):
    arguments = {
        "comparison": Comparison.TWO_SAMPLES,
        "sd_multiple": 4,
        "decimals": 3,
        "ceiling": 0.4,
        "source": INVENTED,
    }
    SurveyRule(**arguments)
    with pytest.raises(InvalidGateTable):
        SurveyRule(**(arguments | changes))


@pytest.mark.parametrize(
    "changes",
    [
        {"reference": None},
        {"reference": -1.0},
        {"reference": "100"},
        {"reference": math.inf},
    ],
)
def test_a_gated_cell_needs_a_reference(changes):
    with pytest.raises(InvalidGateTable):
        _score_a([_cell("a", measure="log_ratio") | changes])


@pytest.mark.parametrize("variance", [None, -1.0, math.inf])
def test_a_gated_survey_cell_needs_its_reference_variance(variance):
    plan = _survey_plan()
    cells = pd.DataFrame([_survey("a", reference_variance=variance)])
    draws = (202.0, [204.0, 203.0], [204.0, 200.0, 203.0, 201.0])
    with pytest.raises(InvalidGateTable, match="a"):
        score_gate(plan, cells, _values(a=draws))


@pytest.mark.parametrize("value", [-102.0, math.inf, "102", True])
def test_a_gated_value_is_a_number_its_measure_allows(value):
    with pytest.raises(InvalidGateTable):
        _score_a(run=value)


def test_numbers_of_a_reported_cell_never_stop_the_score():
    aside = {"eligible": False, "reason": "too_few"}
    cells = [
        _cell("a"),
        _cell("minus", measure="log_ratio", reference=-5.0, **aside),
        _survey("bare", reference_variance=None, **aside),
    ]
    plan = _plan(cells, allowances=_allowances({"a": 10.0}))
    draws = (102.0, [104.0, 103.0], [104.0, 100.0, 103.0, 101.0])
    odd = (-102.0, [math.inf, 103.0], [None, 100.0, 103.0, 101.0])
    values = _values(a=draws, minus=odd, bare=draws)
    score = score_gate(plan, pd.DataFrame(cells), values)
    minus, bare = _line(score, "minus"), _line(score, "bare")
    numbers = ["distance", "simulation_error", "design_variance"]
    assert minus[numbers].isna().all()
    assert bare[numbers].notna().all()
    assert math.isnan(bare["reference_variance"])
    assert score.verdict == "inside"


def test_values_hold_known_cells_and_sources_once():
    plan, cells = _plan_a(), pd.DataFrame([_cell("a")])
    values = _values(a=(102.0, [104.0, 103.0], [104.0, 100, 103, 101]))
    score_gate(plan, cells, values)
    more = {"cell": "a", "source": "seed", "repeat": 0, "value": 1.0}
    for change in (
        {},
        {"cell": "b"},
        {"source": "chance"},
        {"repeat": -1},
        {"repeat": 0.5},
        {"source": "run", "repeat": 1},
    ):
        added = pd.concat([values, pd.DataFrame([more | change])])
        with pytest.raises(InvalidGateTable):
            score_gate(plan, cells, added)


def test_only_a_plan_is_scored_or_simulated():
    cells = pd.DataFrame([_cell("a")])
    with pytest.raises(InvalidGateTable, match="GatePlan"):
        score_gate(cells, cells, _values(a=(102.0, [104.0], [103.0])))
    with pytest.raises(InvalidGateTable, match="GatePlan"):
        _rates_a("a plan")


def test_every_refusal_has_its_own_code():
    codes = {
        ToleranceUnset: "TOLERANCE_UNSET",
        WrongProcedure: "WRONG_PROCEDURE",
        RecordNotFrozen: "RECORD_NOT_FROZEN",
        PlanChanged: "PLAN_CHANGED",
        RepeatMissing: "REPEAT_MISSING",
        RepeatsIdentical: "REPEATS_IDENTICAL",
        InvalidGateTable: "INVALID_GATE_TABLE",
    }
    for refusal, code in codes.items():
        assert issubclass(refusal, OpenPopulationError)
        assert refusal.code == code


def test_a_plan_reads_no_reference_and_cannot_be_moved():
    row = _cell("a", reference="unknown", reference_variance="unknown")
    plan = _plan([row], allowances=_allowances({"a": 10.0}))
    bare = {k: v for k, v in row.items() if not k.startswith("reference")}
    assert_frame_equal(
        plan.table, _plan([bare], allowances=_allowances({"a": 10.0})).table
    )
    for table in (plan.cells, plan.table):
        assert not any(name.startswith("reference") for name in table)
    table, allowances = plan.table, plan.allowances
    table["tolerance"] = 99.0
    allowances["amount"] = 99.0
    assert plan.table["tolerance"].tolist() == [10.0]
    assert plan.allowances["amount"].sum() == 10.0
    with pytest.raises(FrozenInstanceError):
        plan.critical = 1.0


# Properties.


def test_bounds_miss_as_rarely_as_they_say():
    rng = np.random.default_rng(20261224)
    names = [f"c{i}" for i in range(10)]
    cells = [_cell(name) for name in names]
    plan = _plan(
        cells,
        allowances=_allowances(dict.fromkeys(names, 40.0)),
        design=ReplicateDesign(80, 0.05, INVENTED),
        degrees=80,
        minimum_seeds=20,
    )
    single = t.ppf(0.975, 80) / plan.critical
    missed = missed_by_one = 0
    for _ in range(200):
        truth = rng.uniform(-20, 20, 10)
        shared = 100 + truth + rng.normal(size=10)
        draws = shared[:, None] + rng.normal(size=(10, 21))
        design = draws[:, :1] + rng.normal(scale=0.5, size=(10, 80))
        values = _values(
            **{
                name: (draws[i, 0], draws[i, 1:], design[i])
                for i, name in enumerate(names)
            }
        )
        table = score_gate(plan, pd.DataFrame(cells), values).table
        half = table["upper"] - table["distance"]
        gap = (table["distance"] - truth).abs()
        missed += (gap > half).any()
        missed_by_one += (gap > half * single).any()
    assert missed <= 20
    assert missed_by_one > 40


def _expected_line(row: dict, tolerance, critical, factor, draws) -> tuple:
    """Work one gated cell out from its own draws, without arrays."""
    run, seeds, design = draws
    log = row["measure"] == "log_ratio"

    def distance(value: float) -> float:
        if log:
            return math.log(value / row["reference"])
        return value - row["reference"]

    chance = [distance(value) for value in (run, *seeds)]
    mean = statistics.mean(chance)
    error = statistics.stdev(chance) / math.sqrt(len(chance))
    spread = factor * sum(
        (distance(value) - distance(run)) ** 2 for value in design
    )
    noise = row["reference_variance"] or 0.0
    noise = noise / row["reference"] ** 2 if log else noise
    half = critical * math.sqrt(error**2 + spread + noise)
    lower, upper = mean - half, mean + half
    if error >= tolerance / 10:
        verdict = ("too_imprecise", "simulation_error")
    elif max(abs(lower), abs(upper)) < tolerance:
        verdict = ("inside", None)
    elif lower >= tolerance or upper <= -tolerance:
        verdict = ("outside", None)
    else:
        verdict = ("too_imprecise", "bound_crosses_tolerance")
    return (mean, error, spread, lower, upper), verdict


def test_every_cell_keeps_its_line_in_any_order():
    rng = np.random.default_rng(1224)
    verdicts = set()
    for _ in range(200):
        cells, draws, spreads, amounts = [], {}, {}, {}
        for i in range(int(rng.integers(2, 7))):
            log = bool(rng.integers(2))
            reference = float(rng.uniform(50, 150))
            unit = 1.0 if log else reference
            row = _cell(
                f"c{i}",
                measure="log_ratio" if log else "difference",
                reference=reference,
            )
            if rng.integers(2):
                noise = float(rng.uniform(1e-5, 4e-4)) * reference**2
                row |= {"source_class": "survey", "reference_variance": noise}
                spreads[row["cell"]] = float(rng.uniform(1, 30))
            else:
                amounts[row["cell"]] = float(rng.uniform(0.02, 0.4)) * unit
            if i and not rng.integers(4):
                row |= {"eligible": False, "reason": "too_few"}
            centre = reference * math.exp(rng.normal(scale=0.15))
            steps = np.exp(rng.normal(scale=0.02, size=13))
            draws[row["cell"]] = (
                float(centre),
                [float(x) for x in centre * steps[:8] ** 0.7],
                [float(x) for x in centre * steps[8:]],
            )
            cells.append(row)
        design = ReplicateDesign(5, 0.2, INVENTED)
        given = {
            "survey_rules": {
                "log_ratio": _rule(),
                "difference": _rule(ceiling=60.0),
            },
            "survey_spread": _spread(**spreads) if spreads else NO_SPREAD,
            "allowances": _allowances(amounts) if amounts else NO_ALLOWANCES,
        }
        plan = _plan(cells, design=design, degrees=9.0, **given)
        frame, values = pd.DataFrame(cells), _values(**draws)
        score = score_gate(plan, frame, values)

        def mixed(table: pd.DataFrame) -> pd.DataFrame:
            return table.iloc[rng.permutation(len(table))]

        again = score_gate(plan, mixed(frame), mixed(values))
        assert_frame_equal(again.table, score.table)
        shuffled = _plan(
            mixed(frame).to_dict("records"),
            design=design,
            degrees=9.0,
            survey_rules=given["survey_rules"],
            survey_spread=mixed(given["survey_spread"]),
            allowances=mixed(given["allowances"]),
        )
        other = score_gate(shuffled, frame, values)
        assert other.verdict == score.verdict
        assert_frame_equal(
            other.table.set_index("cell").loc[list(score.table["cell"])],
            score.table.set_index("cell"),
        )

        lines = score.table.set_index("cell")
        for row in cells:
            line = lines.loc[row["cell"]]
            if not line["gated"]:
                assert line["verdict"] == "report_only"
                continue
            numbers, verdict = _expected_line(
                row, line["tolerance"], plan.critical, 0.2, draws[row["cell"]]
            )
            columns = [
                "distance",
                "simulation_error",
                "design_variance",
                "lower",
                "upper",
            ]
            assert line[columns].tolist() == pytest.approx(numbers, rel=1e-9)
            assert (line["verdict"], line["reason"]) == verdict
            verdicts.add(verdict)

        doubled = {}
        for row in cells:
            run, seeds, repeats = draws[row["cell"]]
            if row["measure"] == "log_ratio":
                repeats = [run * (value / run) ** 2 for value in repeats]
            else:
                repeats = [run + 2 * (value - run) for value in repeats]
            doubled[row["cell"]] = (run, seeds, repeats)
        wider = score_gate(plan, frame, _values(**doubled)).table
        became = (wider["verdict"] == "inside") & (
            score.table["verdict"] != "inside"
        )
        assert not became.any()
    assert len(verdicts) == 4


# Independent comparisons.


def test_two_halves_matches_random_halves_of_a_survey():
    rng = np.random.default_rng(4000)
    count = rng.gamma(4.0, 25.0, 4000) * rng.binomial(4, 0.3, 4000)
    total = count.sum()
    statistic = np.empty(4000)
    for i in range(4000):
        half = count[rng.permutation(4000)[:2000]].sum()
        statistic[i] = abs(math.log(half / (total - half)))
    plan = _survey_plan(
        survey_rules={"log_ratio": _rule(Comparison.TWO_HALVES)},
        survey_spread=pd.DataFrame(
            [
                {
                    "cell": "a",
                    "level": total,
                    "variance": 4000 * count.var(ddof=1),
                }
            ]
        ),
    )
    drawn = statistic.mean() + 4 * statistic.std(ddof=1)
    assert plan.table["tolerance"][0] == pytest.approx(drawn, rel=0.08)


def _rates_a(plan=None, noise=None, profiles=None, **changes: object):
    """Take one cell's pass rates after the named changes."""
    row = {
        "cell": "a",
        "reference_variance": None,
        "design_variance": 1.0,
        "seed_variance": 1.0,
    }
    arguments = {"seed_repeats": 24, "trials": 100, "seed": 7}
    return pass_rates(
        plan or _plan_a(),
        pd.DataFrame([row | (noise or {})]),
        pd.DataFrame(
            profiles or [{"profile": "true", "cell": "a", "distance": 0.0}]
        ),
        **(arguments | changes),
    )


def _share(rates: pd.DataFrame, profile: str, verdict: str) -> float:
    line = rates[(rates["profile"] == profile) & (rates["verdict"] == verdict)]
    return line["share"].item()


def test_pass_rates_match_the_normal_curve():
    names = ["a", "b", "c"]
    plan = _plan(
        [_cell(name) for name in names],
        allowances=_allowances(dict.fromkeys(names, 10.0)),
    )
    noise = pd.DataFrame({"cell": names}).assign(
        reference_variance=None, design_variance=4.0, seed_variance=2.5
    )
    errors = {"true": 0.0, "near": 4.0, "limit": 10.0, "far": 20.0}
    profiles = pd.DataFrame(
        [
            {
                "profile": profile,
                "cell": name,
                "distance": first if name == "a" else 0.0,
            }
            for profile, first in errors.items()
            for name in names
        ]
    )
    arguments = {"seed_repeats": 24, "trials": 20_000, "seed": 5}
    rates = pass_rates(plan, noise, profiles, **arguments)
    root = math.sqrt(4.1)
    half = norm.ppf(1 - 0.05 / 6) * root

    def inside(error: float) -> float:
        return norm.cdf((10 - half - error) / root) - norm.cdf(
            (half - 10 - error) / root
        )

    for profile, stated in (
        ("true", 0.9675),
        ("near", 0.6998),
        ("limit", 0.0082),
    ):
        exact = inside(errors[profile]) * inside(0.0) ** 2
        assert exact == pytest.approx(stated, abs=5e-5)
        assert _share(rates, profile, "inside") == pytest.approx(
            exact, abs=0.015
        )
    assert _share(rates, "far", "outside") == pytest.approx(0.9945, abs=0.015)
    assert rates.groupby("profile")["share"].sum().tolist() == [1.0] * 4

    plan = _plan(
        [_cell(name) for name in reversed(names)],
        allowances=_allowances(dict.fromkeys(names, 10.0)),
    )
    shuffled = pass_rates(plan, noise[::-1], profiles[::-1], **arguments)
    key = ["profile", "verdict"]
    assert_frame_equal(
        shuffled.sort_values(key, ignore_index=True),
        rates.sort_values(key, ignore_index=True),
    )


def test_pass_rates_estimate_the_design_variance_again():
    # With the planned variance of 16 as its estimate, no result is inside:
    # t's 2.571 times 4 is above the tolerance of 10.
    plan = _plan_a(degrees=5)
    rates = _rates_a(
        plan,
        noise={"design_variance": 16.0, "seed_variance": 0.0},
        trials=40_000,
    )

    def inside(ratio: float) -> float:
        room = 10 - plan.critical * 4 * math.sqrt(ratio)
        return (2 * norm.cdf(room / 4) - 1) * 5 * chi2.pdf(5 * ratio, 5)

    exact = quad(inside, 0, (10 / 4 / plan.critical) ** 2)[0]
    assert exact > 0.2
    assert _share(rates, "true", "inside") == pytest.approx(exact, abs=0.015)


@pytest.mark.parametrize("seeds", [1, 24])
def test_pass_rates_estimate_the_seed_variance_again(seeds):
    # One draw's variance of 25 over 25 draws puts the planned error, 1, at a
    # tenth of the tolerance, so the estimate decides. One seed beside the
    # run leaves it one degree.
    noise = {"design_variance": 1e-6, "seed_variance": seeds + 1.0}
    plan = _plan_a(minimum_seeds=1)
    rates = _rates_a(plan, noise=noise, trials=40_000, seed_repeats=seeds)
    assert _share(rates, "true", "too_imprecise") == pytest.approx(
        chi2.sf(seeds, seeds), abs=0.015
    )


def test_pass_rates_count_the_reference_variance():
    plan = _survey_plan()
    noise = {
        "reference_variance": 0.0025,
        "design_variance": 0.0004,
        "seed_variance": 0.0001,
    }
    rates = _rates_a(plan, noise=noise, trials=40_000)
    root = math.sqrt(0.0025 + 0.0004 + 0.0001 / 25)
    exact = 2 * norm.cdf(0.160 / root - norm.ppf(0.975)) - 1
    assert _share(rates, "true", "inside") == pytest.approx(exact, abs=0.015)


def test_shares_come_with_wilson_bounds():
    rates = _rates_a(noise={"design_variance": 9.0}, trials=1000)
    z = norm.ppf(0.975)
    for line in rates.itertuples():
        centre = (line.share + z**2 / 2000) / (1 + z**2 / 1000)
        inner = line.share * (1 - line.share) / 1000 + z**2 / 4e6
        half = z * math.sqrt(inner) / (1 + z**2 / 1000)
        assert line.lower == pytest.approx(centre - half, abs=1e-9)
        assert line.upper == pytest.approx(centre + half, abs=1e-9)


def test_the_same_seed_gives_the_same_rates():
    noise = {"design_variance": 9.0}
    assert_frame_equal(_rates_a(noise=noise), _rates_a(noise=noise))
    assert not _rates_a(noise=noise).equals(_rates_a(noise=noise, seed=8))


@pytest.mark.parametrize(
    "changes",
    [
        {"noise": {"cell": "b"}},
        {"noise": {"design_variance": None}},
        {"noise": {"seed_variance": None}},
        {"noise": {"seed_variance": -1.0}},
        {"trials": 0},
        {"seed": -1},
        {"seed_repeats": 24.0},
        {"profiles": [{"profile": "x", "cell": "a", "distance": 1.0}]},
        {"profiles": [{"profile": "x", "cell": "a", "distance": None}]},
        {
            "profiles": [
                {"profile": name, "cell": "a", "distance": 0.0}
                for name in ("one", "two")
            ]
        },
    ],
)
def test_pass_rates_refuse_what_they_cannot_read(changes):
    with pytest.raises(InvalidGateTable):
        _rates_a(**changes)


def test_pass_rates_need_every_gated_cell_and_enough_seeds():
    with pytest.raises(InvalidGateTable, match="a"):
        _rates_a(_survey_plan())
    with pytest.raises(RepeatMissing):
        _rates_a(seed_repeats=1)
    plan = _plan(
        [_cell("a"), _cell("b")],
        allowances=_allowances({"a": 10.0, "b": 10.0}),
    )
    with pytest.raises(InvalidGateTable, match="b"):
        _rates_a(plan)
