"""The eleven assembly invariants on INVENTED frames."""

import traceback
from dataclasses import replace
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest
from hypothesis import Phase, given, settings
from hypothesis import strategies as st

from populace_dynamics.starting_stock import benefit_from_pia
from populace_dynamics.starting_stock.assembly import (
    LIMIT_NAMES,
    LimitCount,
    StockAssemblyError,
)

from ._assembly_helpers import (
    ANNUAL,
    COLA_RATES,
    MONTHLY,
    PAYMENT_YEAR,
    assemble,
    cases,
    frame,
)

LIGHT = settings(
    max_examples=16,
    deadline=None,
    phases=(Phase.explicit, Phase.reuse, Phase.generate, Phase.shrink),
)
SEEDS = st.integers(0, 2**32 - 1)
SIZES = st.integers(7, 30)
PIAS = ["pia_at_eligibility", "pia_in_payment_year"]


@LIGHT
@given(seed=SEEDS, size=st.integers(0, 30))
def test_order_and_amounts(invented_ssa_parameters, seed, size):
    people = frame(seed, size)
    rows = assemble(people, invented_ssa_parameters).persons
    pd.testing.assert_series_equal(rows.person_id, people.person_id)
    pd.testing.assert_series_equal(rows.person_weight, people.person_weight)
    np.testing.assert_allclose(
        rows[MONTHLY].to_numpy() * 12, people[ANNUAL].to_numpy(), rtol=1e-14
    )


@LIGHT
@given(seed=SEEDS, size=SIZES)
def test_exact_inverse(invented_ssa_parameters, seed, size):
    rows = assemble(
        cases(seed, size), invented_ssa_parameters, seed=seed
    ).persons
    for row in rows[rows.pia_in_payment_year.notna()].itertuples():
        benefit = row.monthly_disability or row.monthly_retirement
        assert row.pia_in_payment_year * row.claim_factor == pytest.approx(
            benefit, rel=1e-14
        )
        if row.worker_type == "retired_worker":
            recovered = benefit_from_pia(
                row.pia_at_eligibility,
                cola_rates=COLA_RATES,
                eligibility_year=row.eligibility_year,
                payment_year=PAYMENT_YEAR,
                claim_factor=row.claim_factor,
                statutory_rounding=False,
            )
            assert recovered == pytest.approx(benefit, rel=1e-14)


@LIGHT
@given(seed=SEEDS, size=SIZES)
def test_pia_placement(invented_ssa_parameters, seed, size):
    people = cases(seed, size)
    rows = assemble(people, invented_ssa_parameters).persons
    retirement = people[ANNUAL[0]] > 0
    disability = people[ANNUAL[1]] > 0
    retired = retirement & ~disability & (rows.single_year_age >= 62)
    workers = retired | (disability & ~retirement)
    for name in ("pia_in_payment_year", "claim_factor"):
        assert rows[name].notna().equals(workers)
    for name in ("pia_at_eligibility", "claim_age", "eligibility_year"):
        assert rows[name].notna().equals(retired)
    assert not (rows[PIAS] < 0).any().any()
    assert (rows.loc[retired, "claim_age"] >= 62).all()
    assert (rows.loc[retired, "claim_age"] <= 70).all()
    assert (
        rows.loc[retired, "claim_age"] <= rows.single_year_age[retired]
    ).all()
    assert (
        rows.eligibility_year[retired] == rows.birth_year[retired] + 62
    ).all()


@LIGHT
@given(seed=SEEDS, size=SIZES)
def test_draws_follow_person(invented_ssa_parameters, seed, size):
    people = cases(seed, size)
    fields = ["single_year_age", "claim_age", *PIAS]

    def draws(table):
        rows = assemble(table, invented_ssa_parameters, seed=seed).persons
        return rows.set_index("person_id")[fields].sort_index()

    original = draws(people)
    shuffled = people.sample(frac=1, random_state=seed).reset_index(drop=True)
    pd.testing.assert_frame_equal(original, draws(shuffled), check_exact=True)
    subset = people.iloc[::2].reset_index(drop=True)
    alone = draws(subset)
    pd.testing.assert_frame_equal(
        original.loc[alone.index], alone, check_exact=True
    )
    expanded = pd.concat([people.iloc[1::2], subset], ignore_index=True)
    pd.testing.assert_frame_equal(
        draws(expanded).loc[alone.index], alone, check_exact=True
    )


@LIGHT
@given(seed=SEEDS, size=st.integers(0, 30))
def test_determinism(invented_ssa_parameters, seed, size):
    people = frame(seed, size)
    first = assemble(people, invented_ssa_parameters, seed=seed)
    second = assemble(people, invented_ssa_parameters, seed=seed)
    pd.testing.assert_frame_equal(
        first.persons, second.persons, check_exact=True
    )
    assert first.limits == second.limits
    assert first.provenance == second.provenance


@LIGHT
@given(seed=SEEDS, size=SIZES)
def test_links(invented_ssa_parameters, seed, size):
    people = cases(seed, size)
    rows = assemble(people, invented_ssa_parameters).persons
    pd.testing.assert_series_equal(
        rows.spouse_person_id, people.spouse_person_id
    )
    workers = set(rows.loc[rows.pia_in_payment_year.notna(), "person_id"])
    for row in rows.itertuples():
        linked = row.linked_worker_person_id
        if row.monthly_dependents > 0 and row.spouse_person_id in workers:
            assert linked == row.spouse_person_id
            assert linked != row.person_id
            assert linked in workers
        else:
            assert pd.isna(linked)


@LIGHT
@given(
    seed=SEEDS,
    size=SIZES,
    payment_year=st.integers(PAYMENT_YEAR - 1, PAYMENT_YEAR + 1),
)
def test_counts(invented_ssa_parameters, seed, size, payment_year):
    people = cases(seed, size)
    stock = assemble(
        people, invented_ssa_parameters, payment_year=payment_year
    )
    rows = stock.persons
    retirement, disability, survivor, dependent = [
        people[name] > 0 for name in ANNUAL
    ]
    types = {
        "retired_worker": retirement & ~disability & (people.age >= 62),
        "disabled_worker": disability & ~retirement,
        "two_worker_amounts": retirement & disability,
        "retirement_before_62": retirement & ~disability & (people.age < 62),
        "none": ~retirement & ~disability,
    }
    for name, mask in types.items():
        assert (rows.worker_type == name).equals(mask)
    assert sum(int(mask.sum()) for mask in types.values()) == len(rows)
    has_pia = types["retired_worker"] | types["disabled_worker"]
    two = (people.cps_ss_reason_1 != 0) & (people.cps_ss_reason_2 != 0)
    four = retirement & disability & survivor & dependent
    top = people.age_top_code != "none"
    assert rows.limit_two_reasons.equals(two)
    assert rows.limit_all_four_components.equals(four)
    assert rows.limit_needs_linked_pia.equals(survivor | dependent)
    assert rows.limit_top_coded_age.equals(top)
    receiving = retirement | disability | survivor | dependent
    matched = people.spouse_person_id.isin(people.person_id[has_pia])
    counted = {
        "dual_entitlement_proxy": has_pia & two,
        "synthetic_split": four,
        "linked_pia_needed": survivor | dependent,
        "top_coded_age": has_pia & top,
        "disability_onset_not_observed": types["disabled_worker"],
        "two_worker_amounts": types["two_worker_amounts"],
        "retirement_before_62": types["retirement_before_62"],
        "income_year_differs": receiving
        & (people.source_year != payment_year),
        "dependent_without_linked_worker": dependent & ~matched,
        "survivor_without_worker": survivor,
    }
    unknown = (
        "part_year_receipt",
        "medicare_premium_net",
        "wep_gpo",
        "claim_month",
        "disability_conversion",
    )
    assert tuple(stock.limits) == LIMIT_NAMES == (*counted, *unknown)
    for name, mask in counted.items():
        weights = people.loc[mask, "person_weight"]
        assert stock.limits[name].rows == len(weights)
        assert stock.limits[name].weight == pytest.approx(
            weights.sum(), rel=1e-14
        )
    for name in unknown:
        assert stock.limits[name] == LimitCount(None, None)


@LIGHT
@given(seed=SEEDS, size=SIZES, factor=st.floats(0.01, 100))
def test_scale(invented_ssa_parameters, seed, size, factor):
    people = cases(seed, size)
    base = assemble(people, invented_ssa_parameters)
    scaled = people.copy()
    scaled[ANNUAL] = scaled[ANNUAL] * factor
    other = assemble(scaled, invented_ssa_parameters)
    amounts = MONTHLY + PIAS
    np.testing.assert_allclose(
        other.persons[amounts].to_numpy(),
        base.persons[amounts].to_numpy() * factor,
        rtol=1e-14,
        equal_nan=True,
    )
    pd.testing.assert_frame_equal(
        base.persons.drop(columns=amounts),
        other.persons.drop(columns=amounts),
        check_exact=True,
    )
    assert base.limits == other.limits
    assert base.provenance == other.provenance


@LIGHT
@given(seed=SEEDS, size=SIZES)
def test_top_codes(invented_ssa_parameters, seed, size):
    people = cases(seed, size)
    rows = assemble(people, invented_ssa_parameters, seed=seed).persons
    age = rows.single_year_age
    code = people.age_top_code
    exact = code == "none"
    assert (age[exact] == people.age[exact]).all()
    assert age[code == "80_84"].between(80, 84).all()
    assert (age[code == "85_plus"] >= 85).all()
    assert (rows.birth_year == PAYMENT_YEAR - age).all()

    # A draw concentrated away from both lower endpoints must move them.
    forced = assemble(
        people,
        invented_ssa_parameters,
        age_shares=lambda band, sex: {band + 3: 1},
    ).persons
    assert (forced.single_year_age[~exact] == people.age[~exact] + 3).all()


@LIGHT
@given(seed=SEEDS, marker=st.integers(7300001, 8300001))
def test_no_cell_values(invented_ssa_parameters, seed, marker):
    people = cases(seed).iloc[:1].copy()
    people["person_id"] = marker
    people[ANNUAL[0]] = float(marker)
    people["person_weight"] = marker + 0.875

    def check(table, message, params=invented_ssa_parameters, **options):
        try:
            raise KeyError(marker)
        except KeyError:
            with pytest.raises(StockAssemblyError) as caught:
                assemble(table, params, **options)
        error = caught.value
        assert error.args == (message,)
        assert error.__cause__ is error.__context__ is None
        printed = "".join(traceback.format_exception(error))
        assert message in printed
        assert str(marker) not in printed

    def fail(*args):
        raise RuntimeError(f"lookup for {marker}")

    check(people.drop(columns="age"), "missing age for 1 row")
    check(pd.concat([people, people]), "duplicate person_id for 2 rows")
    check(people.assign(age=marker + 0.25), "age failed for 1 row")
    for value in (-marker, np.inf, np.nan, marker * 1e9, marker * 1e-17):
        check(
            people.assign(social_security_retirement=value),
            "social_security_retirement failed for 1 row",
        )
    worker_error = "worker PIA failed for 1 row"
    check(people, worker_error, cola_rates={})
    check(people, worker_error, award_shares=fail)
    check(people, "single_year_age failed for 1 row", age_shares=fail)
    check(
        people,
        worker_error,
        params=replace(invented_ssa_parameters, fra_months_by_birth_year=[]),
    )
    with patch.object(pd.Series, "isin", side_effect=ValueError(str(marker))):
        check(people, "linked worker failed for 1 row")
    with patch.object(
        pd.Series, "duplicated", side_effect=np.linalg.LinAlgError(str(marker))
    ):
        check(people, "person table failed for 1 row")


@LIGHT
@given(seed=SEEDS, size=SIZES)
def test_untouched(invented_ssa_parameters, seed, size):
    people = cases(seed, size)
    before = people.copy(deep=True)
    assemble(people, invented_ssa_parameters, seed=seed)
    pd.testing.assert_frame_equal(people, before, check_exact=True)
    people.loc[0, ANNUAL[1]] = -72
    before = people.copy(deep=True)
    with pytest.raises(StockAssemblyError):
        assemble(people, invented_ssa_parameters)
    pd.testing.assert_frame_equal(people, before, check_exact=True)
