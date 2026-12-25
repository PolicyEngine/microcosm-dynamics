"""SSI1 arithmetic and adapter checks using invented amounts and cases only."""

from abc import ABCMeta
from dataclasses import dataclass, replace
from decimal import Decimal
from fractions import Fraction
from inspect import Parameter, signature
from math import prod
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from populace_dynamics.income_resources.aggregate_tables import (
    TableStructureError,
    parse_html,
)
from populace_dynamics.income_resources.ssi import (
    parameter_evidence as evidence,
)
from populace_dynamics.income_resources.ssi import parameters as ssi1
from populace_dynamics.income_resources.ssi.runner import (
    OVERRIDABLE_PARAMETERS,
    prepare,
)

INVENTED_ANNUAL_VALUES = st.builds(
    Fraction,
    st.integers(min_value=0, max_value=1_000_000),
    st.integers(min_value=1, max_value=10_000),
)
INVENTED_PERCENTAGES = st.builds(
    Fraction,
    st.integers(min_value=0, max_value=1_000),
    st.integers(min_value=1, max_value=100),
)
INVENTED_PATHS = st.lists(INVENTED_PERCENTAGES, max_size=8)
INVENTED_SEEDS = {
    "individual": Fraction(1199),
    "couple": Fraction(1807),
    "essential_person": Fraction(611),
}


def invented_step(percentage, *, year=2026):
    return ssi1.COLAStep(year, percentage, ssi1.COLABasis.CPI, None)


def invented_replay(amount, percentages):
    results = []
    for index, percentage in enumerate(percentages):
        amount = ssi1.statutory_step(
            amount, invented_step(percentage, year=2026 + index)
        )
        results.append(amount)
    return results


def assert_condition(condition, callable_, *args, **kwargs):
    with pytest.raises(ssi1.ParameterError) as error:
        callable_(*args, **kwargs)
    assert error.value.condition == condition


@pytest.mark.parametrize(
    "unrounded",
    [Fraction(125, 3), Decimal("41.666"), "41.666", 41],
)
def test_annual_amount_preserves_exact_inputs(unrounded):
    amount = ssi1.annual_amount(unrounded)
    assert amount.annual_unrounded == Fraction(unrounded)
    assert amount.annual_rounded == 36
    assert amount.monthly == 3


@given(INVENTED_ANNUAL_VALUES, INVENTED_PERCENTAGES)
@settings(deadline=None, derandomize=True)
def test_rounded_amount_and_monthly_units(unrounded, percentage):
    result = ssi1.statutory_step(
        ssi1.annual_amount(unrounded), invented_step(percentage)
    )
    assert isinstance(result.annual_rounded, int)
    assert result.annual_rounded % 12 == 0
    assert isinstance(result.monthly, int)
    assert result.monthly * 12 == result.annual_rounded
    assert result.annual_rounded <= result.annual_unrounded
    assert result.annual_unrounded - result.annual_rounded < 12


@given(INVENTED_ANNUAL_VALUES, INVENTED_PATHS)
@settings(deadline=None, derandomize=True)
def test_path_matches_compound_product_without_rounding_losses(
    unrounded, percentages
):
    start = ssi1.annual_amount(unrounded)
    results = invented_replay(start, percentages)
    for index, result in enumerate(results, start=1):
        compound = unrounded * prod(
            (1 + percentage / 100 for percentage in percentages[:index]),
            start=Fraction(1),
        )
        assert result.annual_unrounded == compound
        assert result.annual_rounded == (compound // 12) * 12
    reversed_results = invented_replay(start, list(reversed(percentages)))
    assert (results[-1] if results else start) == (
        reversed_results[-1] if reversed_results else start
    )


def test_earlier_rounding_is_restored_before_the_next_increase():
    first, second = invented_replay(ssi1.annual_amount(1199), [10, 10])
    assert first.annual_unrounded == Fraction(13189, 10)
    assert first.annual_rounded == 1308
    assert second.annual_unrounded == Fraction(145079, 100)
    assert second.annual_rounded == 1440


@given(INVENTED_ANNUAL_VALUES)
@settings(deadline=None, derandomize=True)
def test_zero_percent_changes_neither_rounded_nor_carry(unrounded):
    amount = ssi1.annual_amount(unrounded)
    assert ssi1.statutory_step(amount, invented_step(0)) == amount
    assert (
        ssi1.statutory_step(
            amount,
            ssi1.COLAStep(2026, 0, ssi1.COLABasis.WAGE, 0),
        )
        == amount
    )


@given(
    INVENTED_ANNUAL_VALUES,
    st.lists(INVENTED_PERCENTAGES, min_size=1, max_size=8),
    INVENTED_PERCENTAGES,
    st.data(),
)
@settings(deadline=None, derandomize=True)
def test_increasing_any_step_never_lowers_later_amounts(
    unrounded, percentages, increment, data
):
    raised_index = data.draw(st.integers(0, len(percentages) - 1))
    raised = list(percentages)
    raised[raised_index] += increment
    start = ssi1.annual_amount(unrounded)
    baseline_results = invented_replay(start, percentages)
    raised_results = invented_replay(start, raised)
    for baseline, result in zip(baseline_results, raised_results, strict=True):
        assert result.annual_unrounded >= baseline.annual_unrounded
        assert result.annual_rounded >= baseline.annual_rounded
        assert result.monthly >= baseline.monthly


@given(
    INVENTED_ANNUAL_VALUES,
    INVENTED_PERCENTAGES,
    INVENTED_PERCENTAGES,
)
@settings(deadline=None, derandomize=True)
def test_cpi_uses_stated_percentage_and_wage_uses_the_larger(
    unrounded, stated, cpi
):
    amount = ssi1.annual_amount(unrounded)
    cpi_result = ssi1.statutory_step(amount, invented_step(stated))
    wage_result = ssi1.statutory_step(
        amount,
        ssi1.COLAStep(2026, stated, ssi1.COLABasis.WAGE, cpi),
    )
    assert cpi_result.annual_unrounded == unrounded * (1 + stated / 100)
    effective = max(stated, cpi) if stated else Fraction(0)
    assert wage_result.annual_unrounded == unrounded * (1 + effective / 100)


@pytest.mark.parametrize(
    "wage,cpi,expected", [(2, 4, 4), (4, 2, 4), (0, 2, 0)]
)
def test_wage_basis_branch_examples(wage, cpi, expected):
    result = ssi1.statutory_step(
        ssi1.annual_amount(1200),
        ssi1.COLAStep(2026, wage, ssi1.COLABasis.WAGE, cpi),
    )
    assert result == ssi1.annual_amount(1200 + 12 * expected)


@pytest.mark.parametrize("basis", ["cpi", "wage"])
def test_zero_title_ii_leaves_amount_unchanged(basis):
    amount = ssi1.annual_amount(1200)
    result = ssi1.statutory_step(amount, ssi1.COLAStep(2026, 0, basis, 2))
    assert result == amount
    assert result.monthly == 100


@given(
    st.lists(
        st.tuples(
            st.sampled_from(["cpi", "wage"]),
            INVENTED_PERCENTAGES,
            INVENTED_PERCENTAGES,
        ),
        min_size=2,
        max_size=8,
    )
)
@example([("cpi", 3, 5), ("wage", 0, 2), ("wage", 1, 4)])
@settings(deadline=None, derandomize=True)
def test_mixed_basis_projection_compounds_only_title_ii_increases(path):
    steps = [
        ssi1.COLAStep(2026 + index, stated, basis, cpi)
        for index, (basis, stated, cpi) in enumerate(path)
    ]
    with patch.object(ssi1, "seed_unrounded", return_value=INVENTED_SEEDS):
        rows = ssi1.project_parameters(
            last_realized_year=2026, cola_path=steps
        )
    factor = Fraction(1)
    for row, (basis, stated, cpi) in zip(rows, path, strict=True):
        if stated:
            increase = stated if basis == "cpi" else max(stated, cpi)
            factor *= 1 + Fraction(increase, 100)
        for name, seed in INVENTED_SEEDS.items():
            amount = getattr(row, name)
            assert amount.annual_unrounded == seed * factor
            assert amount.annual_rounded == (seed * factor // 12) * 12


def test_exact_multiple_is_not_rounded_down_again():
    result = ssi1.statutory_step(ssi1.annual_amount(1200), invented_step(1))
    assert result == ssi1.AnnualAmount(1212, Fraction(1212))
    assert result.monthly == 101


@given(INVENTED_ANNUAL_VALUES, INVENTED_PATHS)
@settings(deadline=None, derandomize=True)
def test_same_arguments_give_identical_results(unrounded, percentages):
    start = ssi1.annual_amount(unrounded)
    assert invented_replay(start, percentages) == invented_replay(
        start, percentages
    )


@pytest.mark.parametrize(
    "invalid",
    [
        1.0,
        True,
        False,
        float("nan"),
        float("inf"),
        -1,
        "NaN",
        "Infinity",
        None,
    ],
)
def test_invalid_unrounded_amounts_refuse(invalid):
    assert_condition("INVALID_AMOUNT", ssi1.annual_amount, invalid)


@pytest.mark.parametrize(
    "rounded,unrounded",
    [
        (-12, Fraction(0)),
        (True, Fraction(1)),
        (12.0, Fraction(12)),
        (13, Fraction(13)),
        (24, Fraction(13)),
        (0, Fraction(12)),
        (12, 12.0),
        (0, Fraction(-1)),
    ],
)
def test_inconsistent_annual_amounts_refuse(rounded, unrounded):
    assert_condition("INVALID_AMOUNT", ssi1.AnnualAmount, rounded, unrounded)


@pytest.mark.parametrize(
    "invalid",
    [
        -1,
        Fraction(-1, 100),
        1.0,
        True,
        False,
        float("nan"),
        float("inf"),
        Decimal("NaN"),
        Decimal("Infinity"),
        "NaN",
        "Infinity",
        "not a percentage",
        None,
    ],
)
def test_invalid_cola_percentages_refuse(invalid):
    assert_condition("INVALID_PERCENTAGE", invented_step, invalid)


@given(st.integers(max_value=-1))
@settings(deadline=None, derandomize=True)
def test_every_negative_percentage_refuses(negative):
    assert_condition("INVALID_PERCENTAGE", invented_step, negative)


@given(st.floats())
@settings(deadline=None, derandomize=True)
def test_every_float_percentage_refuses(value):
    assert_condition("INVALID_PERCENTAGE", invented_step, value)


@pytest.mark.parametrize(
    "invalid",
    [-1, 1.0, True, float("inf"), Decimal("NaN"), "Infinity"],
)
def test_invalid_wage_basis_cpi_percentages_refuse(invalid):
    assert_condition(
        "INVALID_PERCENTAGE",
        ssi1.COLAStep,
        2026,
        1,
        ssi1.COLABasis.WAGE,
        invalid,
    )


def test_wage_basis_requires_an_explicit_cpi_percentage():
    assert_condition(
        "MISSING_CPI_PERCENTAGE",
        ssi1.COLAStep,
        2026,
        1,
        ssi1.COLABasis.WAGE,
        None,
    )


@pytest.mark.parametrize("invalid", [None, "", "wages", 0, True])
def test_invalid_basis_refuses(invalid):
    assert_condition("INVALID_BASIS", ssi1.COLAStep, 2026, 1, invalid, None)


@pytest.mark.parametrize("invalid", [True, 2026.0, "2026", None, 0, -1])
def test_invalid_effective_year_refuses(invalid):
    assert_condition("INVALID_YEAR", invented_step, 1, year=invalid)


def test_cola_fields_and_last_realized_year_have_no_defaults():
    parameters = signature(ssi1.COLAStep).parameters
    for name in ("effective_year", "percentage", "basis", "cpi_percentage"):
        assert parameters[name].default is Parameter.empty
    assert (
        signature(ssi1.project_parameters)
        .parameters["last_realized_year"]
        .default
        is Parameter.empty
    )
    assert (
        signature(ssi1.project_parameters).parameters["cola_path"].default
        is Parameter.empty
    )


def invented_projection(percentages, *, seed_year=2026):
    """Supply invented carries; this helper reads no published seed."""
    steps = [
        invented_step(percentage, year=seed_year + index)
        for index, percentage in enumerate(percentages)
    ]
    with patch.object(ssi1, "seed_unrounded", return_value=INVENTED_SEEDS):
        return ssi1.project_parameters(
            last_realized_year=seed_year, cola_path=steps
        )


@pytest.mark.parametrize("seed_year", [2026, 2027])
def test_december_cola_reaches_the_following_january(seed_year):
    with patch.object(
        ssi1, "seed_unrounded", return_value=INVENTED_SEEDS
    ) as read_seed:
        result = ssi1.project_parameters(
            last_realized_year=seed_year,
            cola_path=[invented_step(10, year=seed_year)],
        )
    read_seed.assert_called_once_with(seed_year, root=None)
    assert [row.year for row in result] == [seed_year + 1]
    for name, seed in INVENTED_SEEDS.items():
        assert getattr(result[0], name) == ssi1.annual_amount(seed * 11 / 10)


def test_installed_projection_forwards_capture_root(tmp_path):
    for reader in (ssi1.project_parameters, ssi1.seed_unrounded):
        root = signature(reader).parameters["root"]
        assert root.kind == Parameter.KEYWORD_ONLY
        assert root.default is None
    with patch.object(
        evidence, "seed_unrounded", return_value=INVENTED_SEEDS
    ) as read_seed:
        (result,) = ssi1.project_parameters(
            last_realized_year=2026,
            cola_path=[invented_step(3)],
            root=tmp_path,
        )
    read_seed.assert_called_once_with(2026, root=tmp_path)
    assert (
        result.individual.annual_unrounded
        == INVENTED_SEEDS["individual"] * 103 / 100
    )


@given(INVENTED_PATHS)
@settings(deadline=None, derandomize=True)
def test_projection_preserves_each_series_compound_carry(percentages):
    projected = invented_projection(percentages)
    assert [row.year for row in projected] == list(
        range(2027, 2027 + len(percentages))
    )
    for index, row in enumerate(projected, start=1):
        multiplier = prod(
            (1 + percentage / 100 for percentage in percentages[:index]),
            start=Fraction(1),
        )
        for name, seed in INVENTED_SEEDS.items():
            assert getattr(row, name) == ssi1.annual_amount(seed * multiplier)


@given(INVENTED_PATHS)
@settings(deadline=None, derandomize=True)
def test_nominal_limits_and_exclusions_do_not_follow_any_cola_path(
    percentages,
):
    projected = invented_projection(percentages)
    for row in projected:
        assert row.nominal == ssi1.NominalAmounts()
        assert row.nominal.resource_individual == 2000
        assert row.nominal.resource_couple == 3000
        assert row.nominal.general_annual == 240
        assert row.nominal.earned_annual == 780
        assert row.nominal.earned_share == Fraction(1, 2)


@given(INVENTED_PATHS)
@settings(deadline=None, derandomize=True)
def test_projection_order_and_iterable_form_do_not_change_results(
    percentages,
):
    steps = [
        invented_step(percentage, year=2026 + index)
        for index, percentage in enumerate(percentages)
    ]
    with patch.object(ssi1, "seed_unrounded", return_value=INVENTED_SEEDS):
        first = ssi1.project_parameters(
            last_realized_year=2026, cola_path=steps
        )
        reversed_path = ssi1.project_parameters(
            last_realized_year=2026, cola_path=reversed(steps)
        )
        repeated = ssi1.project_parameters(
            last_realized_year=2026, cola_path=iter(steps)
        )
    assert first == reversed_path == repeated


@given(st.integers(min_value=1, max_value=10))
@settings(deadline=None, derandomize=True)
def test_missing_first_or_interior_cola_year_refuses(gap):
    for steps in (
        [invented_step(0, year=2026 + gap)],
        [invented_step(0), invented_step(0, year=2027 + gap)],
    ):
        assert_condition(
            "MISSING_COLA_YEAR",
            ssi1.project_parameters,
            last_realized_year=2026,
            cola_path=steps,
        )


@given(st.integers(min_value=1000, max_value=2025))
@settings(deadline=None, derandomize=True)
def test_cola_before_seed_refuses_instead_of_backcasting(year):
    assert_condition(
        "YEAR_BEFORE_SEED",
        ssi1.project_parameters,
        last_realized_year=2026,
        cola_path=[invented_step(1, year=year)],
    )


@pytest.mark.parametrize("invalid", [True, 2026.0, "2026", None, 0, -1])
def test_invalid_last_realized_year_refuses(invalid):
    assert_condition(
        "INVALID_YEAR",
        ssi1.project_parameters,
        last_realized_year=invalid,
        cola_path=[],
    )


@given(
    st.integers(min_value=1000, max_value=9999).filter(
        lambda year: year not in (2026, 2027)
    )
)
@settings(deadline=None, derandomize=True)
def test_unsupported_seed_year_refuses_instead_of_selecting_another(year):
    assert_condition(
        "UNSUPPORTED_SEED",
        ssi1.project_parameters,
        last_realized_year=year,
        cola_path=[],
    )


@pytest.mark.parametrize("percentages", [(1, 1), (1, 2)])
def test_duplicate_cola_year_refuses_even_if_percentages_agree(percentages):
    assert_condition(
        "DUPLICATE_COLA_YEAR",
        ssi1.project_parameters,
        last_realized_year=2026,
        cola_path=[invented_step(value) for value in percentages],
    )


def test_cola_cannot_make_a_five_digit_payment_year():
    assert_condition(
        "INVALID_YEAR",
        ssi1.project_parameters,
        last_realized_year=2026,
        cola_path=[invented_step(1, year=9999)],
    )


@pytest.mark.parametrize("invalid", [None, True, 2026])
def test_noniterable_cola_path_refuses(invalid):
    assert_condition(
        "INVALID_COLA_PATH",
        ssi1.project_parameters,
        last_realized_year=2026,
        cola_path=invalid,
    )


@given(st.one_of(st.text(), st.binary(), st.binary().map(bytearray)))
@example("")
@example(b"")
@example(bytearray())
@settings(deadline=None, derandomize=True)
def test_scalar_cola_path_refuses(invalid):
    with patch.object(ssi1, "seed_unrounded", return_value=INVENTED_SEEDS):
        assert_condition(
            "INVALID_COLA_PATH",
            ssi1.project_parameters,
            last_realized_year=2026,
            cola_path=invalid,
        )


def test_empty_list_and_iterator_are_valid_paths():
    with patch.object(ssi1, "seed_unrounded", return_value=INVENTED_SEEDS):
        for path in ([], iter(())):
            assert (
                ssi1.project_parameters(
                    last_realized_year=2026, cola_path=path
                )
                == ()
            )


@pytest.mark.parametrize("invalid", [None, {}, 1, "2.8"])
def test_nonstep_path_entry_refuses(invalid):
    assert_condition(
        "INVALID_COLA_STEP",
        ssi1.project_parameters,
        last_realized_year=2026,
        cola_path=[invalid],
    )


@pytest.mark.parametrize("invalid", [None, {}, 1200])
def test_statutory_step_requires_a_carried_amount(invalid):
    assert_condition(
        "INVALID_AMOUNT", ssi1.statutory_step, invalid, invented_step(1)
    )


@pytest.mark.parametrize("invalid", [None, {}, 1])
def test_statutory_step_requires_a_complete_step(invalid):
    assert_condition(
        "INVALID_COLA_STEP",
        ssi1.statutory_step,
        ssi1.annual_amount(1200),
        invalid,
    )


@pytest.mark.parametrize("invalid", [None, {}, 1200])
@pytest.mark.parametrize(
    "series", ["individual", "couple", "essential_person"]
)
def test_projected_parameters_require_a_carry_for_every_series(
    invalid, series
):
    amounts = {
        name: ssi1.annual_amount(value)
        for name, value in INVENTED_SEEDS.items()
    }
    amounts[series] = invalid
    assert_condition(
        "INVALID_AMOUNT", ssi1.ProjectedParameters, 2027, **amounts
    )


@pytest.mark.parametrize("invalid", [True, 2027.0, "2027", None, 0, 10000])
def test_projected_parameters_require_a_valid_year(invalid):
    assert_condition(
        "INVALID_YEAR",
        ssi1.ProjectedParameters,
        invalid,
        **{
            name: ssi1.annual_amount(value)
            for name, value in INVENTED_SEEDS.items()
        },
    )


@dataclass(frozen=True)
class InventedAmount(ssi1.AnnualAmount):
    monthly: int = 101


@dataclass(frozen=True)
class InventedNominal(ssi1.NominalAmounts):
    resource_individual: int = 9999


@dataclass(frozen=True)
class InventedProjection(ssi1.ProjectedParameters):
    nominal: InventedNominal = InventedNominal()


class InventedStep(ssi1.COLAStep):
    @property
    def effective_percentage(self):
        return Fraction(50)


class InventedInteger(int):
    def __floordiv__(self, other):
        return -1

    def __add__(self, other):
        return 9999


@pytest.mark.parametrize("series", list(INVENTED_SEEDS))
@given(monthly=st.integers())
@example(monthly=101)
@example(monthly=-1)
@settings(deadline=None, derandomize=True)
def test_invented_amount_subclass_refuses(series, monthly):
    amounts = dict.fromkeys(INVENTED_SEEDS, ssi1.annual_amount(1200))
    amounts[series] = InventedAmount(1200, 1200, monthly)
    assert_condition(
        "INVALID_AMOUNT", ssi1.ProjectedParameters, 2027, **amounts
    )


@given(st.integers())
@example(9999)
@settings(deadline=None, derandomize=True)
def test_invented_nominal_subclass_refuses(limit):
    amount = ssi1.annual_amount(1200)
    assert_condition(
        "INVALID_PROJECTED_PARAMETERS",
        InventedProjection,
        2027,
        amount,
        amount,
        amount,
        InventedNominal(limit),
    )


@given(INVENTED_ANNUAL_VALUES)
@example(Fraction(1200))
@settings(deadline=None, derandomize=True)
def test_invented_projection_subclass_refuses(unrounded):
    class InventedRow(ssi1.ProjectedParameters):
        pass

    amount = ssi1.annual_amount(unrounded)
    assert_condition(
        "INVALID_PROJECTED_PARAMETERS",
        ssi1.ssi0_overrides,
        InventedRow(2027, amount, amount, amount),
    )


@given(st.integers())
@example(101)
@settings(deadline=None, derandomize=True)
def test_invented_statutory_amount_subclass_refuses(monthly):
    assert_condition(
        "INVALID_AMOUNT",
        ssi1.statutory_step,
        InventedAmount(1200, 1200, monthly),
        invented_step(0),
    )


@given(INVENTED_PERCENTAGES)
@example(Fraction(0))
@settings(deadline=None, derandomize=True)
def test_invented_statutory_step_subclass_refuses(percentage):
    assert_condition(
        "INVALID_COLA_STEP",
        ssi1.statutory_step,
        ssi1.annual_amount(1200),
        InventedStep(2026, percentage, "wage", 2),
    )


@given(INVENTED_PERCENTAGES)
@example(Fraction(0))
@settings(deadline=None, derandomize=True)
def test_invented_path_step_subclass_refuses(percentage):
    with patch.object(
        ssi1, "seed_unrounded", return_value=INVENTED_SEEDS
    ) as read_seed:
        assert_condition(
            "INVALID_COLA_STEP",
            ssi1.project_parameters,
            last_realized_year=2026,
            cola_path=[
                invented_step(1),
                InventedStep(2027, percentage, "wage", 2),
            ],
        )
        read_seed.assert_not_called()


@given(st.text(min_size=1))
@example("INVENTED")
@settings(deadline=None, derandomize=True)
def test_invented_table_subclass_refuses(name):
    class InventedTable(ssi1.FrozenSupplementTable):
        pass

    assert_condition(
        "STATE_SUPPLEMENT_UNAVAILABLE",
        ssi1.FrozenSupplements,
        2027,
        2026,
        "INVENTED",
        "individual",
        "A",
        (InventedTable(name, (), (), None),),
    )


def invented_supplements(year=2027, last_realized_year=2026, tables=()):
    return ssi1.FrozenSupplements(
        year, last_realized_year, "INVENTED", "individual", "A", tables
    )


@pytest.mark.parametrize("container", [list, iter, lambda rows: None])
def test_invented_supplement_groups_require_tuples(container):
    table = ssi1.FrozenSupplementTable("INVENTED", (), (), None)
    assert invented_supplements(tables=(table,)).tables == (table,)
    assert_condition(
        "STATE_SUPPLEMENT_UNAVAILABLE",
        invented_supplements,
        tables=container([table]),
    )
    assert_condition(
        "STATE_SUPPLEMENT_UNAVAILABLE",
        ssi1.FrozenSupplementTable,
        "INVENTED",
        container([]),
        (),
        None,
    )


@given(st.one_of(st.integers(), st.text(), st.none()))
@example(0)
@settings(deadline=None, derandomize=True)
def test_invented_supplement_cells_require_source_cells(cell):
    assert_condition(
        "STATE_SUPPLEMENT_UNAVAILABLE",
        ssi1.FrozenSupplementTable,
        "INVENTED",
        (cell,),
        (),
        None,
    )


@given(st.integers(1000, 9998))
@example(2026)
@settings(deadline=None, derandomize=True)
def test_invented_supplement_record_years(year):
    assert invented_supplements(year + 1, year).year == year + 1
    assert_condition("YEAR_BEFORE_SEED", invented_supplements, year, year + 1)
    for pair in ((True, year), (InventedInteger(year + 1), year)):
        assert_condition("INVALID_YEAR", invented_supplements, *pair)
    assert_condition(
        "INVALID_YEAR", invented_supplements, year + 1, InventedInteger(year)
    )


@given(st.integers(1000, 9999))
@example(2026)
@settings(deadline=None, derandomize=True)
def test_invented_year_subclass_refuses(year):
    assert_condition(
        "INVALID_YEAR", invented_step, 0, year=InventedInteger(year)
    )


@given(st.integers(0, 1_000_000))
@example(100)
@settings(deadline=None, derandomize=True)
def test_invented_rounded_subclass_refuses(monthly):
    annual = monthly * 12
    assert_condition(
        "INVALID_AMOUNT", ssi1.AnnualAmount, InventedInteger(annual), annual
    )


class InventedDoubledInteger(int):
    numerator = property(lambda self: 2 * int(self))


class InventedDoubledFraction(Fraction):
    numerator = property(lambda self: 2 * super().numerator)


class InventedDoubledDecimal(Decimal):
    def as_integer_ratio(self):
        numerator, denominator = super().as_integer_ratio()
        return 2 * numerator, denominator


class InventedText(str):
    pass


@pytest.mark.parametrize(
    "exact",
    [
        InventedDoubledInteger,
        InventedDoubledFraction,
        InventedDoubledDecimal,
        InventedText,
    ],
)
@given(value=st.integers(min_value=1, max_value=1_000_000))
@example(value=1200)
@settings(deadline=None, derandomize=True)
def test_invented_exact_subclass_refuses(exact, value):
    invented = exact(value)
    if exact is not InventedText:
        # It equals one number and converts to another.
        assert invented == value
        assert Fraction(invented) == 2 * value
    assert_condition("INVALID_AMOUNT", ssi1.annual_amount, invented)
    for number in (value, 2 * value):
        assert_condition(
            "INVALID_AMOUNT", ssi1.AnnualAmount, number // 12 * 12, invented
        )
    assert_condition("INVALID_PERCENTAGE", invented_step, invented)
    assert_condition(
        "INVALID_PERCENTAGE", ssi1.COLAStep, 2026, 1, "wage", invented
    )


class InventedSticky(int):
    """An integer that a Fraction keeps, and that doubles in a product."""

    numerator = property(lambda self: self)

    def __mul__(self, other):
        return 2 * int(self) * other


class InventedStickyDenominator(int):
    denominator = property(lambda self: InventedInteger(1))


class InventedZeroDenominator(int):
    denominator = property(lambda self: 0)


class InventedNegativeDenominator(int):
    denominator = property(lambda self: -1)


@pytest.mark.parametrize(
    "component",
    [
        InventedSticky,
        InventedStickyDenominator,
        InventedZeroDenominator,
        InventedNegativeDenominator,
    ],
)
@given(value=st.integers(min_value=1, max_value=1_000_000))
@example(value=1200)
@settings(deadline=None, derandomize=True)
def test_invented_fraction_components_refuse(component, value):
    """Refuse a subclass inside a Fraction, and a denominator below one."""
    invented = Fraction(component(value))
    assert type(invented) is Fraction
    for refuse in (
        lambda: ssi1.annual_amount(invented),
        lambda: ssi1.AnnualAmount(value // 12 * 12, invented),
    ):
        assert_condition("INVALID_AMOUNT", refuse)
    for refuse in (
        lambda: invented_step(invented),
        lambda: ssi1.COLAStep(2026, 1, "wage", invented),
    ):
        assert_condition("INVALID_PERCENTAGE", refuse)


class InventedHalved(int):
    denominator = property(lambda self: 2)


def test_invented_unreduced_fraction_is_reduced():
    """``Fraction`` keeps 1200/2 as built, which doesn't equal 600."""
    invented = Fraction(InventedHalved(1200))
    assert invented != 600
    assert ssi1.annual_amount(invented) == ssi1.AnnualAmount(600, 600)


class InventedEqualType(ABCMeta):
    """Python treats a class of this kind as equal to every other class."""

    __hash__ = ABCMeta.__hash__

    def __eq__(cls, other):
        return True


def invented_equal_class(base):
    return InventedEqualType("InventedEqual", (base,), {})


@pytest.mark.parametrize("base", [int, str, Decimal, Fraction])
def test_invented_equal_type_refuses(base):
    """The checks compare types by identity, which no class can redefine."""
    equal = invented_equal_class(base)
    assert equal == base and equal is not base
    assert_condition("INVALID_AMOUNT", ssi1.annual_amount, equal("1200"))
    assert_condition("INVALID_PERCENTAGE", invented_step, equal("2"))


@pytest.mark.parametrize("basis", list(ssi1.COLABasis))
def test_invented_equal_basis_type_refuses(basis):
    invented = invented_equal_class(str)(basis.value)
    assert_condition("INVALID_BASIS", ssi1.COLAStep, 2026, 1, invented, 1)


@pytest.mark.parametrize("basis", list(ssi1.COLABasis))
def test_invented_basis_subclass_refuses(basis):
    assert ssi1.COLAStep(2026, 1, basis.value, 1).basis is basis
    assert_condition(
        "INVALID_BASIS",
        ssi1.COLAStep,
        2026,
        1,
        InventedText(basis.value),
        1,
    )


@pytest.mark.parametrize("name", ["state", "claimant_type", "code"])
def test_invented_chart_name_subclass_refuses(name, tmp_path):
    names = {"state": "California", "claimant_type": "individual", "code": "A"}
    names[name] = InventedText(names[name])
    # The empty root shows that the refusal comes before any file is read.
    assert_condition(
        "STATE_SUPPLEMENT_UNAVAILABLE",
        ssi1.frozen_state_supplements,
        last_realized_year=2026,
        year=2027,
        root=tmp_path,
        **names,
    )


INVENTED_INVALID_NAMES = [1, None, "", b"A", InventedText("A")]


@pytest.mark.parametrize("name", ["state", "claimant_type", "code"])
@pytest.mark.parametrize("invalid", INVENTED_INVALID_NAMES)
def test_invented_supplement_record_names_refuse(name, invalid):
    """The record takes the same names as the function that builds it."""
    record = invented_supplements()
    assert_condition(
        "STATE_SUPPLEMENT_UNAVAILABLE", replace, record, **{name: invalid}
    )


@pytest.mark.parametrize(
    "change",
    [{"table": invalid} for invalid in INVENTED_INVALID_NAMES]
    + [
        {"living_arrangement_definition": invalid}
        for invalid in INVENTED_INVALID_NAMES
        if invalid is not None
    ]
    + [
        {"date_options": ((invalid, "2026-01-01"),)}
        for invalid in INVENTED_INVALID_NAMES
    ]
    + [
        {"date_options": (("INVENTED", invalid),)}
        for invalid in INVENTED_INVALID_NAMES
        if invalid is not None
    ]
    + [
        {"date_options": [("INVENTED", None)]},
        {"date_options": (["INVENTED", None],)},
        {"date_options": (("INVENTED",),)},
        {"date_options": (("INVENTED", None, None),)},
    ],
)
def test_invented_supplement_table_text_refuses(change):
    table = ssi1.FrozenSupplementTable(
        "INVENTED",
        (),
        (("INVENTED first", "2026-01-01"), ("INVENTED second", None)),
        "INVENTED definition",
    )
    assert replace(table, living_arrangement_definition=None).cells == ()
    assert_condition("STATE_SUPPLEMENT_UNAVAILABLE", replace, table, **change)


@given(st.integers())
@example(-1)
@settings(deadline=None, derandomize=True)
def test_invalid_projected_parameters_refuse(monthly):
    invented = SimpleNamespace(
        individual=SimpleNamespace(monthly=monthly),
        couple=SimpleNamespace(monthly=100),
        nominal=ssi1.NominalAmounts(),
    )
    for invalid in (invented, None):
        assert_condition(
            "INVALID_PROJECTED_PARAMETERS", ssi1.ssi0_overrides, invalid
        )


@pytest.mark.parametrize("series", ["individual", "couple"])
@given(exponent=st.integers(min_value=309, max_value=500))
@example(exponent=309)
@settings(deadline=None, derandomize=True)
def test_monthly_overflow_refuses(series, exponent):
    amount = ssi1.annual_amount(12 * 10**exponent)
    projected = replace(invented_projection([0])[0], **{series: amount})
    assert getattr(projected, series).monthly == 10**exponent
    assert_condition(
        "SSI0_OVERRIDE_OUT_OF_RANGE", ssi1.ssi0_overrides, projected
    )


def test_nonfinite_monthly_refuses():
    projected = invented_projection([0])[0]
    with patch("math.isfinite", return_value=False):
        assert_condition(
            "SSI0_OVERRIDE_OUT_OF_RANGE", ssi1.ssi0_overrides, projected
        )


@given(INVENTED_ANNUAL_VALUES, INVENTED_ANNUAL_VALUES)
@settings(deadline=None, derandomize=True)
def test_adapter_uses_monthly_fbr_exclusions_and_stock_resources(
    individual, couple
):
    projected = ssi1.ProjectedParameters(
        2027,
        ssi1.annual_amount(individual),
        ssi1.annual_amount(couple),
        ssi1.annual_amount(611),
    )
    overrides = ssi1.ssi0_overrides(projected)
    assert set(overrides) == OVERRIDABLE_PARAMETERS
    assert overrides == {
        "gov.ssa.ssi.amount.individual": projected.individual.monthly,
        "gov.ssa.ssi.amount.couple": projected.couple.monthly,
        "gov.ssa.ssi.eligibility.resources.limit.individual": 2000,
        "gov.ssa.ssi.eligibility.resources.limit.couple": 3000,
        "gov.ssa.ssi.income.exclusions.general": 20,
        "gov.ssa.ssi.income.exclusions.earned": 65,
        "gov.ssa.ssi.income.exclusions.earned_share": 0.5,
    }
    assert overrides["gov.ssa.ssi.income.exclusions.general"] * 12 == 240
    assert overrides["gov.ssa.ssi.income.exclusions.earned"] * 12 == 780


def test_adapter_omits_uncertified_essential_person_amount():
    projected = invented_projection([2])[0]
    changed = replace(projected, essential_person=ssi1.annual_amount(120_000))
    assert ssi1.ssi0_overrides(projected) == ssi1.ssi0_overrides(changed)


@given(INVENTED_ANNUAL_VALUES, INVENTED_ANNUAL_VALUES)
@settings(deadline=None, derandomize=True)
def test_adapter_values_pass_real_prepare_on_an_invented_household(
    individual, couple
):
    from populace_dynamics.income_resources.ssi.year_overrides import (
        year_overrides,
    )

    from .ssi_invented import invented_case

    projected = ssi1.ProjectedParameters(
        2027,
        ssi1.annual_amount(individual),
        ssi1.annual_amount(couple),
        ssi1.annual_amount(611),
    )
    overrides = year_overrides(projected)
    case = replace(
        invented_case(), period=projected.year, parameter_overrides=overrides
    )
    job, _ = prepare(case)
    assert job["year"] == 2027
    assert job["reform"] == ssi1.ssi0_overrides(projected)


@pytest.mark.parametrize(
    "invalid", ["-1", "1e3", "NaN", "Infinity", "", "abc"]
)
def test_invented_invalid_source_number_refuses(invalid):
    with pytest.raises(TableStructureError, match="unrecognized number"):
        evidence._number(invalid)


def invented_grid(*rows):
    return tuple(
        tuple(SimpleNamespace(text=value, flags=()) for value in row)
        for row in rows
    )


@pytest.mark.parametrize("invalid_year", [None, "INVALID", "2026.0", "202"])
def test_invented_invalid_history_year_refuses(invalid_year):
    grid = invented_grid(
        ("Year", "COLA", "Eligible individual", "Eligible couple"),
        (invalid_year, "1", "100", "200"),
    )
    with (
        patch.object(evidence, "_document", return_value=None),
        patch.object(evidence, "_grids", return_value=(grid,)),
        pytest.raises((TableStructureError, TypeError)),
    ):
        evidence.read_history()


def test_invented_incomplete_history_refuses():
    grid = invented_grid(
        ("Year", "COLA", "Eligible individual", "Eligible couple"),
        ("2026", "1", "100", "200"),
    )
    with (
        patch.object(evidence, "_document", return_value=None),
        patch.object(evidence, "_grids", return_value=(grid,)),
        pytest.raises(TableStructureError, match="coverage changed"),
    ):
        evidence.read_history()


@pytest.mark.parametrize("duplicate", [False, True])
def test_invented_incomplete_or_duplicate_cola_series_refuses(duplicate):
    rows = [("Year", "COLA"), ("2026", "1")]
    if duplicate:
        rows.append(("2026", "2"))
    grid = invented_grid(*rows)
    with (
        patch.object(evidence, "_document", return_value=None),
        patch.object(evidence, "_grids", return_value=(grid,)),
        pytest.raises(
            TableStructureError,
            match="duplicated" if duplicate else "coverage changed",
        ),
    ):
        evidence.read_cola_series()


@pytest.mark.parametrize(
    "problem", ["missing", "duplicate", "headings", "series"]
)
def test_invented_seed_table_structure_changes_refuse(problem):
    grid = invented_grid(
        ("Recipient", "Annual", "Annual", "Monthly"),
        ("Recipient", "2026", "2027", "2027"),
        ("Eligible individual", "1200", "1212", "101"),
        ("Eligible couple", "1800", "1812", "151"),
        ("Essential person", "600", "612", "51"),
    )
    grids = (grid,)
    if problem == "missing":
        grids = ()
    elif problem == "duplicate":
        grids = (grid, grid)
    elif problem == "headings":
        grid[1][1].text = "2025"
    else:
        grids = (grid[:-1],)
    with (
        patch.object(evidence, "_document", return_value=None),
        patch.object(evidence, "_grids", return_value=grids),
        pytest.raises(TableStructureError),
    ):
        evidence.seed_unrounded(2026)


class InventedShiftedYear(int):
    """It equals 2026 and picks the 2027 column."""

    def __sub__(self, other):
        return 2


@pytest.mark.parametrize(
    "reader", [ssi1.seed_unrounded, evidence.seed_unrounded]
)
@pytest.mark.parametrize(
    "year",
    [
        InventedShiftedYear(2026),
        invented_equal_class(int)(2026),
        True,
        2026.0,
        "2026",
        2025,
        2028,
    ],
)
def test_invented_seed_year_refuses_before_reading(reader, year):
    with (
        patch.object(
            evidence, "_document", side_effect=AssertionError("read a capture")
        ),
        pytest.raises(ValueError, match="SSI1_SEED_YEAR_UNAVAILABLE"),
    ):
        reader(year)


def test_invented_missing_source_note_refuses():
    document = parse_html(b"<p>INVENTED source without a required note.</p>")
    with (
        patch.object(evidence, "_document", return_value=document),
        pytest.raises(TableStructureError, match="source note is missing"),
    ):
        evidence.evidence_notes()
