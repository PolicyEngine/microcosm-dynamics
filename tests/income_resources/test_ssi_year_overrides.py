"""SSI amounts keep the year that they are for. Every case is invented."""

import copy
import json
import pickle
from dataclasses import replace
from pathlib import Path
from types import MappingProxyType

import pytest

from populace_dynamics.income_resources.ssi import parameters as ssi1
from populace_dynamics.income_resources.ssi import runner as ssi_runner
from populace_dynamics.income_resources.ssi.contract import ContractRefusal
from populace_dynamics.income_resources.ssi.records import Case
from populace_dynamics.income_resources.ssi.year_overrides import (
    YearOverrides,
    year_overrides,
)

from .ssi_invented import invented_case

INVENTORY = Path(ssi_runner.__file__).with_name("inventory.json")
INDIVIDUAL = "gov.ssa.ssi.amount.individual"
COUPLE = "gov.ssa.ssi.amount.couple"


def amounts(year, individual, couple):
    """Parameters with these monthly amounts."""
    return ssi1.ProjectedParameters(
        year,
        ssi1.annual_amount(individual * 12),
        ssi1.annual_amount(couple * 12),
        ssi1.annual_amount(6_000),
    )


def prepared(period, overrides):
    case = replace(
        invented_case(), period=period, parameter_overrides=overrides
    )
    return ssi_runner.prepare(case)[0]


def test_case_1_a_case_takes_the_amounts_of_its_own_year_only():
    for year, individual in ((2027, 1_018), (2028, 1_043), (2029, 1_068)):
        overrides = year_overrides(amounts(year, individual, 1_500))
        if year == 2028:
            job = prepared(2028, overrides)
            assert job["reform"][INDIVIDUAL] == 1_043
            assert type(job["reform"]) is dict
            json.dumps(job)
            assert prepared("2028", overrides)["reform"] == job["reform"]
            continue
        with pytest.raises(ContractRefusal) as error:
            prepared(2028, overrides)
        assert error.value.condition == "AMOUNTS_OF_ANOTHER_YEAR"


def test_case_2_the_amounts_of_2026_are_unchanged():
    parameters = amounts(2026, 994, 1_491)
    plain = ssi1.ssi0_overrides(parameters)
    assert len(plain) == 7
    assert (plain[INDIVIDUAL], plain[COUPLE]) == (994, 1_491)
    assert prepared(2026, plain) == prepared(2026, year_overrides(parameters))


def test_a_plain_dictionary_after_the_last_published_year_is_refused():
    plain = ssi1.ssi0_overrides(amounts(2027, 1_018, 1_527))
    with pytest.raises(ContractRefusal) as error:
        prepared(2027, plain)
    assert error.value.condition == "AMOUNTS_WITHOUT_YEAR"
    # Taking the year off again doesn't help.
    with pytest.raises(ContractRefusal, match="AMOUNTS_WITHOUT_YEAR"):
        prepared(
            2027, {**year_overrides(amounts(2027, 1_018, 1_527)), COUPLE: 1}
        )


@pytest.mark.parametrize("empty", [{}, MappingProxyType({})])
def test_an_empty_dictionary_after_the_last_published_year_is_refused(empty):
    """It says as little about its year as a full one."""
    for year in (2027, 2028):
        with pytest.raises(ContractRefusal) as error:
            prepared(year, empty)
        assert error.value.condition == "AMOUNTS_WITHOUT_YEAR"
    assert prepared(2026, empty)["reform"] == {}


def test_who_gives_nothing_at_all_gets_the_programs_own_amounts():
    given = invented_case()
    case = Case(
        given.case_id,
        given.population,
        2027,
        given.household,
        given.timing,
        enabled_assumptions=given.enabled_assumptions,
    )
    assert dict(case.parameter_overrides) == {}
    # The choice stays with the case when it's changed, copied or stored.
    for same in (
        case,
        replace(case, period=2028),
        copy.deepcopy(case),
        pickle.loads(pickle.dumps(case)),
    ):
        job = ssi_runner.prepare(same)[0]
        assert job["reform"] == {} and type(job["reform"]) is dict
    with pytest.raises(TypeError):
        case.parameter_overrides[INDIVIDUAL] = 1


@pytest.mark.parametrize("period", [2025, 2026])
@pytest.mark.parametrize("year", [2024, 2025, 2026, 2027])
def test_a_published_year_takes_its_own_tagged_amounts_only(period, year):
    overrides = year_overrides(amounts(year, 1_018, 1_527))
    if year == period:
        assert prepared(period, overrides)["reform"] == dict(overrides)
        return
    with pytest.raises(ContractRefusal) as error:
        prepared(period, overrides)
    assert error.value.condition == "AMOUNTS_OF_ANOTHER_YEAR"


def test_the_mapping_holds_the_seven_values_and_cannot_change():
    parameters = amounts(2028, 1_043, 1_564)
    overrides = year_overrides(parameters)
    assert overrides.year == 2028
    assert dict(overrides) == ssi1.ssi0_overrides(parameters)
    with pytest.raises(TypeError):
        overrides[INDIVIDUAL] = 1
    with pytest.raises(AttributeError):
        overrides.year = 2029
    source = {INDIVIDUAL: 1}
    copied = YearOverrides(2028, source)
    source[INDIVIDUAL] = 2
    assert copied[INDIVIDUAL] == 1


def test_a_case_with_its_years_amounts_can_be_copied():
    overrides = year_overrides(amounts(2028, 1_043, 1_564))
    case = replace(invented_case(), parameter_overrides=overrides)
    for same in (copy.deepcopy(case), pickle.loads(pickle.dumps(case))):
        assert same.parameter_overrides.year == 2028
        assert same.parameter_overrides == overrides


@pytest.mark.parametrize("year", ["2028", 2028.0, True, 28, None])
def test_an_unclear_year_is_refused(year):
    with pytest.raises(ssi1.ParameterError):
        YearOverrides(year, {INDIVIDUAL: 1})


def test_the_published_amounts_come_back_for_1986_to_2026():
    """Against the inventory of the pinned engine, not the module's rules."""
    published = {
        row["name"]: row["values"]
        for row in json.loads(INVENTORY.read_text())["parameters"]
    }

    def in_force(name, year):
        dates = [d for d in published[name] if d <= f"{year}-01-01"]
        return published[name][max(dates)]

    for year in range(1986, 2027):
        individual = in_force(INDIVIDUAL, year)
        couple = in_force(COUPLE, year)
        overrides = year_overrides(amounts(year, individual, couple))
        assert overrides.year == year
        names = set(overrides)
        if year < 1989:
            # The resource limits still rose; the module holds today's.
            names -= {n for n in names if ".resources.limit." in n}
        assert {n: overrides[n] for n in names} == {
            n: in_force(n, year) for n in names
        }


def test_wrapping_cannot_change_a_known_year():
    old = year_overrides(amounts(2027, 1_018, 1_527))
    assert YearOverrides(2027, old) == old
    with pytest.raises(ssi1.ParameterError) as error:
        YearOverrides(2028, old)
    assert error.value.condition == "AMOUNTS_OF_ANOTHER_YEAR"
    with pytest.raises(ContractRefusal, match="AMOUNTS_WITHOUT_YEAR"):
        prepared(2028, dict(old))


def test_case_equality_includes_the_year_and_amounts():
    old = year_overrides(amounts(2027, 1_018, 1_527))
    current = YearOverrides(2028, dict(old))
    case = replace(invented_case(), period=2028, parameter_overrides=current)
    assert case != replace(case, parameter_overrides=old)
    assert current != dict(current) and dict(current) != current
    assert current != YearOverrides(2028, {INDIVIDUAL: 1})
    assert current == YearOverrides(2028, dict(current))
    with pytest.raises(TypeError):
        hash(current)


def test_program_amounts_differ_from_an_empty_mapping():
    given = invented_case()

    def left_out():
        return Case(
            given.case_id,
            given.population,
            2028,
            given.household,
            given.timing,
        )

    case = left_out()
    marker = case.parameter_overrides
    assert case != replace(case, parameter_overrides={})
    assert marker != {} and {} != marker
    assert marker != YearOverrides(2028, {}) != marker
    # Two callers who both leave the amounts out ask for the same case.
    assert case == left_out() == pickle.loads(pickle.dumps(case))
    with pytest.raises(TypeError):
        hash(marker)
