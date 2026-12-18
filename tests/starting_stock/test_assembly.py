"""Worked examples, edge cases and failure paths on INVENTED persons."""

from dataclasses import FrozenInstanceError, replace
from unittest.mock import Mock

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.starting_stock import benefit_from_pia, rounding_bound
from populace_dynamics.starting_stock.assembly import (
    LimitCount,
    StockAssemblyError,
)
from populace_dynamics.starting_stock.claim_age import (
    CLAIM_AGE_KEY_PREFIX,
    SINGLE_YEAR_AGE_KEY_PREFIX,
    draw_claim_age,
    single_year_age,
)

from ._assembly_helpers import (
    ANNUAL,
    COLA_RATES,
    MONTHLY,
    PAYMENT_YEAR,
    SEED,
    age_shares,
    assemble,
    award_shares,
    cases,
    frame,
)


def _claim_at_64(sex, year):
    return {age: int(age == 64) for age in range(62, 71)}


@pytest.fixture
def people():
    """INVENTED six-person example with two workers and three couples."""
    table = cases(129).iloc[:6].copy()
    table.loc[0, ["age", "age_top_code", ANNUAL[0]]] = [67, "none", 10704]
    table.loc[2, ["age", "age_top_code", ANNUAL[1]]] = [50, "none", 14340]
    return table


def test_retired_worker(people, invented_ssa_parameters):
    stock = assemble(
        people,
        invented_ssa_parameters,
        award_shares=_claim_at_64,
        cola_rates={year: 0.02 for year in range(2019, 2024)},
    )
    worker = stock.persons.iloc[0]
    assert worker.worker_type == "retired_worker"
    assert worker.monthly_retirement == 892
    assert worker.birth_year == 1957
    assert worker.eligibility_year == 2019
    assert worker.claim_age == 64
    assert worker.claim_factor == pytest.approx(1 - 18 * 0.006)
    assert worker.pia_at_eligibility == pytest.approx(1000 / 1.02**5)
    assert worker.pia_in_payment_year == pytest.approx(1000)
    assert worker.limit_two_reasons
    assert not worker.limit_top_coded_age


def test_disabled_worker(people, invented_ssa_parameters):
    stock = assemble(people, invented_ssa_parameters)
    worker = stock.persons.iloc[2]
    assert worker.worker_type == "disabled_worker"
    assert worker.monthly_disability == worker.pia_in_payment_year == 1195
    assert worker.claim_factor == 1
    assert pd.isna(worker.pia_at_eligibility)
    assert pd.isna(worker.claim_age)
    assert pd.isna(worker.eligibility_year)
    assert stock.limits["disability_onset_not_observed"] == LimitCount(
        1, worker.person_weight
    )


@pytest.mark.parametrize(
    "position, kind, annual",
    [
        (1, "none", [0, 0, 0, 5601]),
        (3, "two_worker_amounts", [8244, 1802, 2345, 4912]),
        (4, "retirement_before_62", [3371, 0, 0, 0]),
    ],
)
def test_no_worker_pia(
    people, invented_ssa_parameters, position, kind, annual
):
    row = assemble(people, invented_ssa_parameters).persons.iloc[position]
    assert row.worker_type == kind
    assert row[MONTHLY].tolist() == pytest.approx([x / 12 for x in annual])
    assert row.limit_all_four_components == (position == 3)
    assert (
        row[
            [
                "claim_age",
                "claim_factor",
                "eligibility_year",
                "pia_at_eligibility",
                "pia_in_payment_year",
            ]
        ]
        .isna()
        .all()
    )


def test_age_62_in_payment_year(people, invented_ssa_parameters):
    table = people.iloc[[4]].copy()
    table["age"] = 62.0
    stock = assemble(
        table, invented_ssa_parameters, payment_year=2037, cola_rates={}
    )
    row = stock.persons.iloc[0]
    assert row.worker_type == "retired_worker"
    assert row.claim_age == 62
    assert row.eligibility_year == stock.provenance["payment_year"] == 2037
    assert row.pia_at_eligibility == row.pia_in_payment_year


def test_linked_dependent(people, invented_ssa_parameters):
    rows = assemble(people, invented_ssa_parameters).persons
    assert rows.linked_worker_person_id.iloc[1] == rows.person_id.iloc[0]
    assert rows.limit_needs_linked_pia.iloc[1]
    assert pd.isna(rows.linked_worker_person_id.iloc[0])


def test_dependent_without_worker_pia(people, invented_ssa_parameters):
    stock = assemble(people, invented_ssa_parameters)
    row = stock.persons.iloc[3]
    assert row.spouse_person_id == people.person_id.iloc[4]
    assert row.monthly_dependents > 0
    assert pd.isna(row.linked_worker_person_id)
    assert stock.limits["dependent_without_linked_worker"] == LimitCount(
        1, row.person_weight
    )


def test_absent_spouse(people, invented_ssa_parameters):
    row = assemble(people.iloc[[1]], invented_ssa_parameters).persons.iloc[0]
    assert row.spouse_person_id == people.person_id.iloc[0]
    assert pd.isna(row.linked_worker_person_id)


def test_survivor_with_worker_spouse(people, invented_ssa_parameters):
    stock = assemble(people, invented_ssa_parameters)
    row = stock.persons.iloc[5]
    assert row.monthly_survivors == pytest.approx(2977 / 12)
    assert row.spouse_person_id == people.person_id.iloc[2]
    assert row.limit_needs_linked_pia
    assert pd.isna(row.linked_worker_person_id)
    assert stock.limits["survivor_without_worker"].rows == 2
    people.loc[5, ANNUAL[3]] = 3900
    linked = assemble(people, invented_ssa_parameters).persons.iloc[5]
    assert linked.linked_worker_person_id == row.spouse_person_id


def test_large_ids_and_missing_spouse(people, invented_ssa_parameters):
    people["person_id"] += 2**56
    people["spouse_person_id"] += 2**56
    people.loc[[3, 4], "spouse_person_id"] = pd.NA
    rows = assemble(people, invented_ssa_parameters).persons
    pd.testing.assert_series_equal(
        rows.spouse_person_id, people.spouse_person_id
    )
    assert rows.linked_worker_person_id.iloc[1] == people.person_id.iloc[0]


def test_rounding_bound(people, invented_ssa_parameters):
    people.loc[0, ANNUAL[0]] = 21761
    row = assemble(people, invented_ssa_parameters).persons.iloc[0]
    options = dict(
        payment_year=PAYMENT_YEAR,
        eligibility_year=row.eligibility_year,
        cola_rates=COLA_RATES,
        claim_factor=row.claim_factor,
    )
    paid = benefit_from_pia(
        row.pia_at_eligibility, statutory_rounding=True, **options
    )
    assert abs(paid - row.monthly_retirement) <= rounding_bound(
        row.monthly_retirement, **options
    )


@pytest.mark.parametrize("empty", [True, False])
def test_schema_and_provenance(people, invented_ssa_parameters, empty):
    if empty:
        people = frame(n_households=0)
    stock = assemble(people, invented_ssa_parameters)
    assert stock.persons.dtypes.astype(str).to_dict() == {
        "person_id": "int64",
        **dict.fromkeys(MONTHLY, "float64"),
        "single_year_age": "int64",
        "birth_year": "int64",
        "worker_type": "str",
        "claim_age": "Int64",
        "claim_factor": "float64",
        "eligibility_year": "Int64",
        "pia_at_eligibility": "float64",
        "pia_in_payment_year": "float64",
        "limit_two_reasons": "bool",
        "limit_all_four_components": "bool",
        "limit_top_coded_age": "bool",
        "limit_needs_linked_pia": "bool",
        "spouse_person_id": "Int64",
        "linked_worker_person_id": "Int64",
        "person_weight": "float64",
    }
    assert stock.provenance == {
        "payment_year": PAYMENT_YEAR,
        "seed": SEED,
        "claim_age_key_prefix": CLAIM_AGE_KEY_PREFIX,
        "single_year_age_key_prefix": SINGLE_YEAR_AGE_KEY_PREFIX,
        "input_rows": len(people),
    }
    with pytest.raises(TypeError):
        stock.provenance["seed"] = 3
    with pytest.raises(FrozenInstanceError):
        stock.persons = people


def test_draws_and_caches_by_pair(people, invented_ssa_parameters):
    ages = Mock(wraps=age_shares)
    awards = Mock(wraps=award_shares)
    people["age"] = 80.0
    people["age_top_code"] = "80_84"
    people["is_female"] = [True, False] * 3
    people[ANNUAL[:2]] = [19404, 0]
    rows = assemble(
        people,
        invented_ssa_parameters,
        age_shares=ages,
        award_shares=awards,
        seed=np.int64(SEED),
        payment_year=np.int64(PAYMENT_YEAR),
    ).persons
    expected = set()
    for row, female in zip(rows.itertuples(), people.is_female, strict=True):
        sex = "female" if female else "male"
        age = single_year_age(
            row.person_id, 80, sex, seed=SEED, age_shares=age_shares
        )
        assert row.single_year_age == age
        assert row.birth_year == PAYMENT_YEAR - age
        assert row.claim_age == draw_claim_age(
            row.person_id,
            age,
            row.birth_year,
            sex,
            award_shares=award_shares,
            seed=SEED,
        )
        expected.update((sex, row.birth_year + c) for c in range(62, 71))
    assert ages.call_count == 2
    assert {call.args for call in ages.call_args_list} == {
        (80, "female"),
        (80, "male"),
    }
    assert awards.call_count == len(expected)
    assert {call.args for call in awards.call_args_list} == expected
    assert all(type(call.args[1]) is int for call in awards.call_args_list)


def _check_error(people, params, step, count=1, **options):
    with pytest.raises(StockAssemblyError) as caught:
        assemble(people, params, **options)
    error = caught.value
    assert step in str(error)
    assert str(error).endswith(
        f"for {count} rows" if count != 1 else "for 1 row"
    )
    assert "876543" not in str(error)
    assert error.__cause__ is error.__context__ is None


@pytest.mark.parametrize(
    "column",
    [
        "person_id",
        "age",
        "age_top_code",
        "is_female",
        "source_year",
        "spouse_person_id",
        "person_weight",
        *ANNUAL,
        "cps_ss_reason_1",
        "cps_ss_reason_2",
    ],
)
def test_missing_column(people, invented_ssa_parameters, column):
    _check_error(
        people.drop(columns=column), invented_ssa_parameters, column, 6
    )


def test_duplicate_id(people, invented_ssa_parameters):
    people.loc[[1, 4], "person_id"] = 876543
    _check_error(people, invented_ssa_parameters, "duplicate person_id", 2)


@pytest.mark.parametrize("value", [34.876543, np.inf, np.nan])
def test_bad_age(people, invented_ssa_parameters, value):
    people.loc[[0, 1, 2], "age"] = value
    _check_error(people, invented_ssa_parameters, "age", 3)


@pytest.mark.parametrize("column", ANNUAL)
@pytest.mark.parametrize(
    "value", [-876543, np.inf, -np.inf, np.nan, 8.76543e-7, 8.76543e11]
)
def test_bad_amount(people, invented_ssa_parameters, column, value):
    people.loc[1, column] = value
    _check_error(people, invented_ssa_parameters, column)


def test_inferred_pia_out_of_domain(people, invented_ssa_parameters):
    people.loc[0, ANNUAL[0]] = 12_000_000_000
    _check_error(
        people,
        invented_ssa_parameters,
        "worker PIA",
        award_shares=_claim_at_64,
    )


def test_missing_cola(people, invented_ssa_parameters):
    _check_error(people, invented_ssa_parameters, "worker PIA", cola_rates={})


def test_schedule_failure(people, invented_ssa_parameters):
    params = replace(invented_ssa_parameters, fra_months_by_birth_year=[])
    _check_error(people, params, "worker PIA")


def test_award_lookup_failure(people, invented_ssa_parameters):
    awards = Mock(side_effect=StockAssemblyError("876543"))
    people.loc[:1, "age"] = 67
    people.loc[:1, "is_female"] = True
    people.loc[:1, ANNUAL[0]] = 876543
    _check_error(
        people, invented_ssa_parameters, "worker PIA", 2, award_shares=awards
    )
    assert awards.call_count == 1


def test_age_lookup_failure(people, invented_ssa_parameters):
    ages = Mock(side_effect=RuntimeError("876543"))
    _check_error(
        people, invented_ssa_parameters, "single_year_age", age_shares=ages
    )


def test_bad_reason(people, invented_ssa_parameters):
    people["cps_ss_reason_2"] = [None, 1, 3, 5, 6, 7]
    _check_error(people, invented_ssa_parameters, "limit flags")


def test_pandas_failure(people, invented_ssa_parameters, monkeypatch):
    def fail(*args, **kwargs):
        raise KeyError("876543")

    monkeypatch.setattr(pd.Series, "isin", fail)
    _check_error(people, invented_ssa_parameters, "linked worker", 6)


def test_numpy_failure(people, invented_ssa_parameters):
    def fail(sex, year):
        with np.errstate(divide="raise"):
            np.divide(876543.0, 0.0)

    _check_error(
        people, invented_ssa_parameters, "worker PIA", award_shares=fail
    )


@pytest.mark.parametrize(
    "column", ["person_id", "spouse_person_id", "source_year"]
)
def test_fractional_integer_field(people, invented_ssa_parameters, column):
    people[column] = people[column].astype("float64")
    people.loc[0, column] = 876543.25
    _check_error(people, invented_ssa_parameters, column)


@pytest.mark.parametrize("argument", ["payment_year", "seed"])
def test_fractional_argument(people, invented_ssa_parameters, argument):
    _check_error(
        people, invented_ssa_parameters, argument, 6, **{argument: 876543.25}
    )


def test_weight_conversion_failure(people, invented_ssa_parameters):
    people["person_weight"] = "invalid 876543"
    _check_error(people, invented_ssa_parameters, "person_weight", 6)
