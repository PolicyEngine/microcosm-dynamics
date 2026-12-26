"""Alignment targets come from their controls, in persons. All invented."""

from __future__ import annotations

from fractions import Fraction

import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from populace_dynamics.engine.loop import PeriodContext
from populace_dynamics.open_population import alignment as op
from populace_dynamics.open_population.conventions import (
    ComponentControls,
    ControlDirection,
    ControlUniverse,
    ConventionSource,
    ConventionStatus,
    ExitTimingConvention,
)
from populace_dynamics.open_population.errors import (
    ControlSourceUnavailable,
    UniverseBridgeUnresolved,
)
from populace_dynamics.open_population.exit_law import (
    AlignedExitLaw,
    ExitCategoryRule,
    ExitLawShape,
    ExitUnitRule,
)

_SOURCE = ConventionSource("invented manifest", ConventionStatus.INVENTED)
_YEAR = 2030


def _controls(
    thousands,
    direction=ControlDirection.OUTFLOW,
    universe=ControlUniverse.RESIDENT_ROSTER,
):
    return ComponentControls(thousands, direction, universe, _SOURCE)


def _rule(groups, source=_SOURCE):
    return ExitCategoryRule(
        groups, lambda frame, context: frame["group"], source
    )


def _bundle(controls, **changes):
    """Each component is a category of its own unless a case groups them."""
    options = {"margin": "emigration", "years": [_YEAR], "tolerance": 0}
    if "categories" not in changes:
        options["categories"] = _rule(
            {name: (name,) for name in controls.components()}
        )
    return op.TargetBundle.from_controls(controls, **{**options, **changes})


def test_case_3_two_hundred_thousand_people_are_forty_units():
    units = pd.DataFrame(
        {
            "unit_id": range(400),
            "stratum": "out",
            "weight": 5_000.0,
            "contribution": 5_000.0,
            "probability": 0.5,
            "uniform": [i / 400 for i in range(400)],
        }
    )
    result = op.select_units(
        units,
        margin="emigration",
        year=_YEAR,
        draw_index=0,
        bundle=_bundle(_controls({(_YEAR, "out"): 200.0})),
    )
    chosen = result.outcomes[result.outcomes["aligned"]]
    assert len(chosen) == 40
    assert units.contribution[chosen.index].sum() == 200_000


def test_case_4_controls_of_the_social_security_area_are_refused():
    controls = _controls(
        {(_YEAR, "out"): 200.0}, universe=ControlUniverse.SOCIAL_SECURITY_AREA
    )
    with pytest.raises(UniverseBridgeUnresolved) as error:
        _bundle(controls)
    assert error.value.code == "UNIVERSE_BRIDGE_UNRESOLVED"


def test_only_outflow_sizes_emigration():
    inflow = _controls({(_YEAR, "in"): 1.0}, direction=ControlDirection.INFLOW)
    with pytest.raises(op.InvalidAlignmentInput, match="outflow"):
        _bundle(inflow)
    outflow = _controls({(_YEAR, "out"): 1.0})
    with pytest.raises(op.InvalidAlignmentInput, match="emigration"):
        _bundle(outflow, margin="births")
    with pytest.raises(op.InvalidAlignmentInput, match="ComponentControls"):
        _bundle({(_YEAR, "out"): 1.0}, categories=_rule({"out": ("out",)}))
    with pytest.raises(op.InvalidAlignmentInput, match="year"):
        _bundle(outflow, years=[])
    with pytest.raises(ControlSourceUnavailable):
        _bundle(outflow, years=[_YEAR + 1])


def test_two_components_of_one_category_are_one_target():
    controls = _controls({(_YEAR, "legal"): 150.0, (_YEAR, "other"): 50.0})
    bundle = _bundle(
        controls, categories=_rule({"all": ("legal", "other")}), tolerance=250
    )
    assert [(t.stratum, t.total, t.tolerance) for t in bundle.targets] == [
        ("all", 200_000.0, 250.0)
    ]


def test_every_component_stands_in_one_category():
    controls = _controls({(_YEAR, "a"): 1.0, (_YEAR, "b"): 2.0})
    for groups in (
        {"all": ("a",)},
        {"all": ("a", "b", "b")},
        {"one": ("a", "b"), "two": ("b",)},
        {"all": ("a", "b", "c")},
    ):
        with pytest.raises(op.InvalidAlignmentInput, match="exactly one"):
            _bundle(controls, categories=_rule(groups))
    with pytest.raises(op.InvalidAlignmentInput, match="ExitCategoryRule"):
        _bundle(controls, categories={"all": ("a", "b")})
    with pytest.raises(TypeError, match="categories"):
        op.TargetBundle.from_controls(
            controls, margin="emigration", years=[_YEAR], tolerance=0
        )


def test_a_proposed_grouping_keeps_frozen_controls_from_production():
    frozen = ConventionSource("frozen controls", ConventionStatus.FROZEN)
    proposed = ConventionSource("proposed rule", ConventionStatus.PROPOSED)
    chosen = ConventionSource("frozen rule", ConventionStatus.FROZEN)
    for controls, rule, source in (
        (frozen, proposed, proposed),
        (frozen, chosen, frozen),
        (_SOURCE, chosen, _SOURCE),
        (_SOURCE, proposed, proposed),
    ):
        bundle = _bundle(
            ComponentControls(
                {(_YEAR, "out"): 1.0},
                ControlDirection.OUTFLOW,
                ControlUniverse.RESIDENT_ROSTER,
                controls,
            ),
            categories=_rule({"all": ("out",)}, rule),
        )
        assert bundle.source is source
        if source is frozen:
            bundle.require_frozen()
        else:
            with pytest.raises(ControlSourceUnavailable):
                bundle.require_frozen()


def test_one_target_for_each_category_and_year():
    bundle = _bundle(
        _controls(
            {
                (y, c): y - 2029 + n
                for y in (2030, 2031)
                for n, c in enumerate(("a", "b"))
            }
        ),
        years=(2031, 2030),
        tolerance=250,
    )
    assert [(*t.key, t.total) for t in bundle.targets] == [
        ("emigration", 2030, "a", 1000.0),
        ("emigration", 2030, "b", 2000.0),
        ("emigration", 2031, "a", 2000.0),
        ("emigration", 2031, "b", 3000.0),
    ]
    assert {t.unit for t in bundle.targets} == {"persons"}
    assert {t.tolerance for t in bundle.targets} == {250.0}
    assert bundle.source is _SOURCE


def test_a_target_names_its_unit():
    with pytest.raises(TypeError, match="unit"):
        op.Target("emigration", _YEAR, "out", 200, 0)
    for unit in ("thousands", "Persons", None, 1):
        with pytest.raises(op.InvalidAlignmentInput, match="unit"):
            op.Target("emigration", _YEAR, "out", 200, 0, unit=unit)


@settings(max_examples=60, deadline=None, derandomize=True)
@given(
    amounts=st.lists(
        st.just(0.0) | st.floats(1e-3, 5_000), min_size=1, max_size=5
    ),
    data=st.data(),
)
def test_the_bundle_equals_the_exit_law_s_own_targets(amounts, data):
    """The law and the bundle read the same controls by the same rule."""
    names = [f"c{i}" for i in range(len(amounts))]
    groups = {}
    for name in names:
        group = data.draw(st.sampled_from(("x", "y", "z")))
        groups[group] = (*groups.get(group, ()), name)
    controls = _controls(
        {(_YEAR, n): a for n, a in zip(names, amounts, strict=True)}
    )
    rule = _rule(groups)
    law = AlignedExitLaw(
        ExitLawShape(
            pd.DataFrame(
                {
                    "age_lo": [0],
                    "age_hi": [120],
                    "sex": ["female"],
                    "foreign_born": [False],
                    "years_since_entry_lo": [None],
                    "years_since_entry_hi": [None],
                    "probability": [0.125],
                }
            ),
            _SOURCE,
        ),
        controls,
        ExitUnitRule(None, _SOURCE),
        rule,
        ExitTimingConvention(1.0, _SOURCE),
    )
    survivors = pd.DataFrame(
        {
            "person_id": range(len(groups)),
            "age": 40,
            "sex": "female",
            "foreign_born": False,
            "weight": 1e8,
            "group": list(groups),
        }
    )
    expected = law.expected_exits(survivors, PeriodContext(1, _YEAR, 0, {}))
    bundle = _bundle(controls, categories=rule)
    totals = {t.stratum: t.total for t in bundle.targets}
    assert totals == {
        name: pytest.approx(value, rel=1e-12)
        for name, value in expected.items()
    }
    # The same sum by hand, in exact fractions of the drawn controls.
    drawn = dict(zip(names, amounts, strict=True))
    assert totals == {
        group: pytest.approx(
            float(1000 * sum(Fraction(drawn[name]) for name in members)),
            rel=1e-15,
        )
        for group, members in groups.items()
    }
