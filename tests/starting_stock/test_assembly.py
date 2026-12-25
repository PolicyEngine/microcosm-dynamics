"""Worked examples, edge cases and failure paths on INVENTED persons."""

import traceback
from dataclasses import FrozenInstanceError, replace
from unittest.mock import Mock

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.starting_stock import (
    CLAIM_OUTCOMES,
    AwardCounts,
    benefit_from_pia,
    claim_month,
    rounding_bound,
)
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
    AWARDS,
    COLA_RATES,
    MONTHLY,
    PAYMENT_YEAR,
    SEED,
    age_shares,
    assemble,
    award_row,
    cases,
    frame,
)

WORKER_TYPES = {
    "retired_worker",
    "disabled_worker",
    "disabled_on_another_record",
    "two_worker_amounts",
    "retirement_before_62",
    "none",
}


def _claim_at(claim_age):
    """INVENTED award counts that put every claim at one age."""
    row = {name: int(name == str(claim_age)) for name in CLAIM_OUTCOMES}
    return AwardCounts(lambda sex, year: row)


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
        award_counts=_claim_at(64),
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
    assert stock.limits["dependents_dollars_unlinked"] == LimitCount(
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
    kinds = stock.persons.worker_type
    # pandas 3 names its default string dtype "str". pandas 2 uses object.
    assert kinds.dtype == pd.Series([], dtype="str").dtype
    assert kinds.dtype == people.age_top_code.dtype
    assert all(type(kind) is str for kind in kinds)
    assert set(kinds) <= WORKER_TYPES
    others = stock.persons.drop(columns="worker_type")
    assert others.dtypes.astype(str).to_dict() == {
        "person_id": "int64",
        **dict.fromkeys(MONTHLY, "float64"),
        "single_year_age": "int64",
        "birth_year": "int64",
        "claimed": "bool",
        "claim_at_fra": "bool",
        "claim_year": "Int64",
        "claim_age_months": "Int64",
        "claim_age": "Int64",
        "claim_factor": "float64",
        "eligibility_year": "Int64",
        "pia_at_eligibility": "float64",
        "pia_in_payment_year": "float64",
        "limit_two_reasons": "bool",
        "limit_all_four_components": "bool",
        "limit_top_coded_age": "bool",
        "limit_needs_linked_pia": "bool",
        "limit_earnings_test": "bool",
        "spouse_person_id": "Int64",
        "linked_worker_person_id": "Int64",
        "spouse_amount_may_be_cut": "bool",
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
    awards = Mock(wraps=award_row)
    people["age"] = 80.0
    people["age_top_code"] = "80_84"
    people["is_female"] = [True, False] * 3
    people[ANNUAL[:2]] = [19404, 0]
    rows = assemble(
        people,
        invented_ssa_parameters,
        age_shares=ages,
        award_counts=AwardCounts(awards, first_year=1998),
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
        full = invented_ssa_parameters.fra_months(row.birth_year)
        outcome = draw_claim_age(
            row.person_id,
            age,
            row.birth_year,
            sex,
            fra_months=full,
            award_counts=AWARDS,
            seed=SEED,
        )
        assert row.claim_age_months == claim_month(outcome, full)
        assert row.claim_age == row.claim_age_months // 12
        expected.update(
            (sex, max(1998, row.birth_year + c)) for c in range(62, 71)
        )
    assert ages.call_count == 2
    assert {call.args for call in ages.call_args_list} == {
        (80, "female"),
        (80, "male"),
    }
    assert awards.call_count == len(expected)
    assert {call.args for call in awards.call_args_list} == expected
    assert all(type(call.args[1]) is int for call in awards.call_args_list)


def _check_clean(error):
    """No other exception on the error or in its printed traceback."""
    assert error.__cause__ is error.__context__ is None
    assert "876543" not in "".join(traceback.format_exception(error))


def _check_error(people, params, message, **options):
    with pytest.raises(StockAssemblyError) as caught:
        assemble(people, params, **options)
    error = caught.value
    # The whole message, so that it can name no other step or column.
    assert str(error) == message
    assert "876543" not in str(error)
    _check_clean(error)


@pytest.mark.parametrize(
    "column",
    [
        "person_id",
        "household_id",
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
        people.drop(columns=column),
        invented_ssa_parameters,
        f"missing {column} for 6 rows",
    )


def test_duplicate_id(people, invented_ssa_parameters):
    people.loc[[1, 4], "person_id"] = 876543
    _check_error(
        people, invented_ssa_parameters, "duplicate person_id for 2 rows"
    )


@pytest.mark.parametrize("value", [34.876543, np.inf, np.nan])
def test_bad_age(people, invented_ssa_parameters, value):
    people.loc[[0, 1, 2], "age"] = value
    _check_error(people, invented_ssa_parameters, "age failed for 3 rows")


@pytest.mark.parametrize("column", ANNUAL)
@pytest.mark.parametrize(
    "value", [-876543, np.inf, -np.inf, np.nan, 8.76543e-7, 8.76543e11]
)
def test_bad_amount(people, invented_ssa_parameters, column, value):
    people.loc[1, column] = value
    _check_error(people, invented_ssa_parameters, f"{column} failed for 1 row")


def test_inferred_pia_out_of_domain(people, invented_ssa_parameters):
    people.loc[0, ANNUAL[0]] = 12_000_000_000
    _check_error(
        people,
        invented_ssa_parameters,
        "worker PIA failed for 1 row",
        award_counts=_claim_at(64),
    )


@pytest.mark.parametrize(
    "column", ["employment_income", "self_employment_income"]
)
def test_pay(people, invented_ssa_parameters, column):
    _check_error(
        people.drop(columns=column),
        invented_ssa_parameters,
        "earnings_columns_missing for 6 rows",
    )
    people.loc[1, column] = np.nan
    _check_error(people, invented_ssa_parameters, f"{column} failed for 1 row")


def test_missing_cola(people, invented_ssa_parameters):
    _check_error(
        people,
        invented_ssa_parameters,
        "worker PIA failed for 1 row",
        cola_rates={},
    )


def test_schedule_failure(people, invented_ssa_parameters):
    params = replace(invented_ssa_parameters, fra_months_by_birth_year=[])
    _check_error(people, params, "worker PIA failed for 1 row")


def test_award_lookup_failure(people, invented_ssa_parameters):
    awards = Mock(side_effect=StockAssemblyError("876543"))
    people.loc[:1, "age"] = 67
    people.loc[:1, "is_female"] = True
    people.loc[:1, ANNUAL[0]] = 876543
    _check_error(
        people,
        invented_ssa_parameters,
        "worker PIA failed for 2 rows",
        award_counts=AwardCounts(awards),
    )
    assert awards.call_count == 1


def test_age_lookup_failure(people, invented_ssa_parameters):
    ages = Mock(side_effect=RuntimeError("876543"))
    _check_error(
        people,
        invented_ssa_parameters,
        "single_year_age failed for 1 row",
        age_shares=ages,
    )


def test_bad_reason(people, invented_ssa_parameters):
    people["cps_ss_reason_2"] = [None, 1, 3, 5, 6, 7]
    _check_error(
        people, invented_ssa_parameters, "limit flags failed for 1 row"
    )


def test_pandas_failure(people, invented_ssa_parameters, monkeypatch):
    def fail(*args, **kwargs):
        raise KeyError("876543")

    monkeypatch.setattr(pd.Series, "isin", fail)
    _check_error(
        people, invented_ssa_parameters, "linked worker failed for 6 rows"
    )


def test_numpy_failure(people, invented_ssa_parameters):
    def fail(sex, year):
        with np.errstate(divide="raise"):
            np.divide(876543.0, 0.0)

    _check_error(
        people,
        invented_ssa_parameters,
        "worker PIA failed for 1 row",
        award_counts=AwardCounts(fail),
    )


@pytest.mark.parametrize(
    "column", ["person_id", "spouse_person_id", "source_year"]
)
def test_fractional_integer_field(people, invented_ssa_parameters, column):
    people[column] = people[column].astype("float64")
    people.loc[0, column] = 876543.25
    _check_error(people, invented_ssa_parameters, f"{column} failed for 1 row")


@pytest.mark.parametrize("argument", ["payment_year", "seed"])
def test_fractional_argument(people, invented_ssa_parameters, argument):
    _check_error(
        people,
        invented_ssa_parameters,
        f"{argument} failed for 6 rows",
        **{argument: 876543.25},
    )


def test_weight_conversion_failure(people, invented_ssa_parameters):
    people["person_weight"] = "invalid 876543"
    _check_error(
        people, invented_ssa_parameters, "person_weight failed for 6 rows"
    )


@pytest.mark.parametrize(
    "message, columns, options",
    [
        ("payment_year failed for 6 rows", {}, {"payment_year": 2024.5}),
        ("duplicate person_id for 6 rows", {"person_id": 12}, {}),
        ("age failed for 6 rows", {"age": 34.5}, {}),
        ("worker PIA failed for 1 row", {}, {"cola_rates": {}}),
        ("limit counts failed for 6 rows", {"person_weight": 1e308}, {}),
    ],
)
def test_error_in_caller_handler(
    people, invented_ssa_parameters, message, columns, options
):
    table = people.assign(**columns)
    try:
        raise KeyError(876543)
    except KeyError:
        with pytest.raises(StockAssemblyError) as caught:
            assemble(table, invented_ssa_parameters, **options)
    assert str(caught.value) == message
    _check_clean(caught.value)


def test_missing_column_in_caller_handler(people, invented_ssa_parameters):
    table = people.drop(columns="age")
    try:
        raise KeyError(876543)
    except KeyError:
        with pytest.raises(StockAssemblyError) as caught:
            assemble(table, invented_ssa_parameters)
    assert str(caught.value) == "missing age for 6 rows"
    _check_clean(caught.value)


def test_error_in_caller_finally(people, invented_ssa_parameters):
    with pytest.raises(StockAssemblyError) as caught:
        try:
            raise KeyError(876543)
        finally:
            assemble(people, invented_ssa_parameters, cola_rates={})
    assert str(caught.value) == "worker PIA failed for 1 row"
    _check_clean(caught.value)


def test_interrupt_passes_through(people, invented_ssa_parameters):
    ages = Mock(side_effect=KeyboardInterrupt)
    with pytest.raises(KeyboardInterrupt):
        assemble(people, invented_ssa_parameters, age_shares=ages)


def test_rows_failing_at_different_steps(people, invented_ssa_parameters):
    table = people.iloc[:5].copy()
    table["age"] = [34.5, 67, 79, np.nan, 67]
    table["age_top_code"] = ["none", "none", "80_84", "none", "none"]
    # The fourth row fails at its age, before its retirement amount.
    table[ANNUAL[0]] = [0, -12, 0, -12, -12]
    with pytest.raises(StockAssemblyError) as caught:
        assemble(table, invented_ssa_parameters)
    assert str(caught.value) == (
        "age failed for 2 rows, "
        "social_security_retirement failed for 2 rows, "
        "single_year_age failed for 1 row"
    )
    _check_clean(caught.value)


def test_weight_sum_overflow(people, invented_ssa_parameters):
    people["person_weight"] = 1e308
    _check_error(
        people, invented_ssa_parameters, "limit counts failed for 6 rows"
    )


@pytest.mark.parametrize(
    "payment_year, expected",
    [(2024, LimitCount(0, 0.0)), (2032, LimitCount(1, 7.25))],
)
def test_income_year_differs(
    people, invented_ssa_parameters, payment_year, expected
):
    # A disabled worker, then a row with no Social Security amount.
    table = people.iloc[[2, 1]].copy()
    table[ANNUAL] = [[0, 17331, 0, 0], [0, 0, 0, 0]]
    table["source_year"] = 2024
    table["person_weight"] = [7.25, 3.5]
    stock = assemble(table, invented_ssa_parameters, payment_year=payment_year)
    assert stock.limits["income_year_differs"] == expected


@pytest.mark.parametrize(
    "annual, claim_age, rate",
    [(12_000_000_000, 67, 0.0008), (0.000012, 62, -0.0749)],
)
def test_ends_of_amount_domain(
    people, invented_ssa_parameters, annual, claim_age, rate
):
    """INVENTED benefits of the largest and smallest monthly amounts."""
    table = people.iloc[[0]].copy()
    table[ANNUAL[0]] = annual

    def inverted(rate):
        """The monthly amount, and the forward rule from the older PIA."""
        cola_rates = {year: rate for year in range(2019, 2024)}
        row = assemble(
            table,
            invented_ssa_parameters,
            award_counts=_claim_at(claim_age),
            cola_rates=cola_rates,
        ).persons.iloc[0]
        assert row.claim_age == claim_age
        # The default absolute tolerance would hide the smaller amount.
        paid = pytest.approx(annual / 12, rel=1e-14, abs=0)
        assert row.monthly_retirement == paid
        assert row.pia_in_payment_year * row.claim_factor == paid
        return paid, lambda: benefit_from_pia(
            row.pia_at_eligibility,
            cola_rates=cola_rates,
            eligibility_year=row.eligibility_year,
            payment_year=PAYMENT_YEAR,
            claim_factor=row.claim_factor,
            statutory_rounding=False,
        )

    paid, forward = inverted(0.0)
    assert forward() == paid
    # This is the domain rule of starting_stock.pia. The forward rule's
    # float product lands just outside the amounts it may return.
    paid, forward = inverted(rate)
    with pytest.raises(ValueError, match="monthly_benefit outside"):
        forward()


def test_negative_colas(people, invented_ssa_parameters):
    """INVENTED COLAs below zero put the older PIA above the newer one."""
    table = people.iloc[[0]].copy()
    table[ANNUAL[0]] = 12_000
    cola_rates = {year: -0.0749 for year in range(2019, 2024)}
    row = assemble(
        table,
        invented_ssa_parameters,
        award_counts=_claim_at(62),
        cola_rates=cola_rates,
    ).persons.iloc[0]
    # Claiming 42 months early takes 30 * 0.6% and 12 * 0.4% off.
    assert row.claim_factor == pytest.approx(0.772)
    assert row.pia_in_payment_year == pytest.approx(1_000 / 0.772)
    assert row.pia_at_eligibility > row.pia_in_payment_year
    assert row.pia_at_eligibility == pytest.approx(
        row.pia_in_payment_year / 0.9251**5
    )
    paid = benefit_from_pia(
        row.pia_at_eligibility,
        cola_rates=cola_rates,
        eligibility_year=row.eligibility_year,
        payment_year=PAYMENT_YEAR,
        claim_factor=row.claim_factor,
        statutory_rounding=False,
    )
    assert paid == pytest.approx(1_000)


def _one_aged(people, age):
    """One INVENTED disabled worker, with the share callable for the age.

    An age of 85 or more comes from a draw in the open band. A smaller
    one is the recorded age, kept as a Python integer.
    """
    drawn = age >= 85
    table = people.iloc[[2]].copy()
    recorded = 85 if drawn else age
    table["age"] = pd.Series([recorded], index=table.index, dtype=object)
    table["age_top_code"] = "85_plus" if drawn else "none"
    return table, lambda code, sex: {age: 1}


@pytest.mark.parametrize(
    "age, payment_year",
    [
        (88, 2024),
        # The ends of the range for the age.
        (2**63 - 1, 2024),
        (-(2**63), -1),
        # The ends of the range for the birth year.
        (90, 90 - 2**63),
        (0, 2**63 - 1),
        # The first payment year in the range.
        (0, -(2**63)),
    ],
)
def test_ages_and_years_within_int64(
    people, invented_ssa_parameters, age, payment_year
):
    table, shares = _one_aged(people, age)
    stock = assemble(
        table,
        invented_ssa_parameters,
        payment_year=payment_year,
        age_shares=shares,
    )
    assert stock.persons.single_year_age.tolist() == [age]
    assert stock.persons.birth_year.tolist() == [payment_year - age]
    assert stock.provenance["payment_year"] == payment_year


def test_eligibility_year_within_int64(people, invented_ssa_parameters):
    end = 2**63 - 1
    rows = assemble(
        people.iloc[[0, 2]],
        invented_ssa_parameters,
        payment_year=end,
        cola_rates=dict.fromkeys(range(end - 5, end), 0.02),
    ).persons
    assert rows.birth_year.tolist() == [end - 67, end - 50]
    # The disabled worker's missing year leaves the other one exact.
    assert rows.eligibility_year.tolist() == [end - 5, pd.NA]


@pytest.mark.parametrize(
    "age, payment_year",
    [
        # Only the age is outside.
        (2**63, 2024),
        (-(2**63) - 1, -2),
        # Only the birth year is outside.
        (91, 90 - 2**63),
        (-1, 2**63 - 1),
    ],
)
def test_ages_and_years_outside_int64(
    people, invented_ssa_parameters, age, payment_year
):
    table, shares = _one_aged(people, age)
    _check_error(
        table,
        invented_ssa_parameters,
        "single_year_age failed for 1 row",
        payment_year=payment_year,
        age_shares=shares,
    )


@pytest.mark.parametrize(
    "payment_year", [np.uint64(2**63 + 100), 2**63, -(2**63) - 1]
)
def test_payment_year_outside_int64(
    people, invented_ssa_parameters, payment_year
):
    table, _ = _one_aged(people, 85)
    shares = Mock(return_value={85: 1})
    _check_error(
        table,
        invented_ssa_parameters,
        "payment_year failed for 1 row",
        payment_year=payment_year,
        age_shares=shares,
    )
    shares.assert_not_called()


@pytest.mark.parametrize(
    "seed, age, claim_age",
    [
        (2**63, 83, 63),
        (-(2**63) - 1, 82, 69),
        (np.uint64(2**63), 83, 63),
    ],
)
def test_seed_outside_int64(
    people, invented_ssa_parameters, seed, age, claim_age
):
    """Both draws of an INVENTED retired worker aged 80 to 84.

    Clipping the seed to int64, or wrapping it, changes each draw.
    """
    table = people.iloc[[3]].copy()
    table["person_id"] = 2
    table[ANNUAL[1]] = 0
    stock = assemble(table, invented_ssa_parameters, seed=seed)
    row = stock.persons.iloc[0]
    assert row.single_year_age == age
    assert row.claim_age == claim_age
    assert stock.provenance["seed"] == int(seed)


def test_ids_within_int64(people, invented_ssa_parameters):
    low, high = -(2**63), 2**63 - 1
    people.loc[[0, 1], "person_id"] = [high, low]
    people.loc[[0, 1], "spouse_person_id"] = [low, high]
    rows = assemble(people, invented_ssa_parameters).persons
    assert rows.person_id.tolist() == people.person_id.tolist()
    assert rows.spouse_person_id.iloc[:2].tolist() == [low, high]
    assert rows.linked_worker_person_id.iloc[1] == high


@pytest.mark.parametrize("column", ["person_id", "spouse_person_id"])
@pytest.mark.parametrize("value", [2**63, -(2**63) - 1])
def test_ids_outside_int64(people, invented_ssa_parameters, column, value):
    people[column] = people[column].astype(object)
    people.loc[0, column] = value
    _check_error(people, invented_ssa_parameters, f"{column} failed for 1 row")


def test_unknown_outcome(people, invented_ssa_parameters, monkeypatch):
    monkeypatch.setattr(
        "populace_dynamics.starting_stock.assembly.draw_claim_age",
        lambda *args, **kwargs: "71",
    )
    _check_error(
        people, invented_ssa_parameters, "worker PIA failed for 1 row"
    )
