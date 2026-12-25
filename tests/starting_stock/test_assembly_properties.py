"""The eleven assembly invariants on INVENTED frames."""

import traceback
from dataclasses import replace
from fractions import Fraction
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest
from hypothesis import Phase, given, settings
from hypothesis import strategies as st

from populace_dynamics.starting_stock import (
    AwardCounts,
    benefit_from_pia,
)
from populace_dynamics.starting_stock.assembly import (
    LIMIT_NAMES,
    LimitCount,
    StockAssemblyError,
)
from populace_dynamics.track_b.gross_benefits import (
    delayed_credit_window_months,
    worker_reduction_fraction,
)

from ._assembly_helpers import (
    ANNUAL,
    COLA_RATES,
    EXEMPT,
    MONTHLY,
    PAY,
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
KINDS = [
    "retired_worker",
    "disabled_worker",
    "disabled_on_another_record",
    "two_worker_amounts",
    "retirement_before_62",
    "none",
]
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


def _kinds(people, rows, params):
    """Each row's type, worked out from the file's cells alone."""
    retirement, disability = people[ANNUAL[0]] > 0, people[ANNUAL[1]] > 0
    codes = people[["cps_ss_reason_1", "cps_ss_reason_2"]]
    age = rows.single_year_age
    full = rows.birth_year.map(params.fra_months)
    # With birthdays in July, December is 5 months past the birthday.
    before = 12 * age + 5 < full
    widowed = codes.eq(3).any(axis=1) & (age >= 50) & before
    elsewhere = codes.isin([5, 6]).any(axis=1) | widowed
    return pd.Series(
        np.select(
            [
                retirement & disability,
                retirement & (age < 62),
                retirement,
                disability & elsewhere,
                disability,
            ],
            [KINDS[3], KINDS[4], KINDS[0], KINDS[2], KINDS[1]],
            KINDS[5],
        )
    )


def _above(people, rows):
    """Pay above the limit of the row's own year and age."""
    pay = people.employment_income + people.self_employment_income
    age = rows.single_year_age
    lower = people.source_year.map(lambda year: EXEMPT[year][0])
    higher = people.source_year.map(lambda year: EXEMPT[year][1])
    return (pay > lower.where(age < 67, higher)) & (age <= 67)


@LIGHT
@given(seed=SEEDS, size=SIZES)
def test_pia_placement(invented_ssa_parameters, seed, size):
    people = cases(seed, size)
    rows = assemble(people, invented_ssa_parameters).persons
    kinds = _kinds(people, rows, invented_ssa_parameters)
    retired, disabled = kinds == KINDS[0], kinds == KINDS[1]
    kept = retired & ~rows.limit_earnings_test
    assert rows.claim_factor.notna().equals(retired | disabled)
    assert rows.pia_in_payment_year.notna().equals(kept | disabled)
    assert rows.pia_at_eligibility.notna().equals(kept)
    claims = ["claim_age", "claim_age_months", "claim_year"]
    for name in (*claims, "eligibility_year"):
        assert rows[name].notna().equals(retired)
    assert (
        rows.claim_year[retired]
        == rows.birth_year[retired] + rows.claim_age_months[retired] // 12
    ).all()
    assert not rows.claimed.isna().any()
    assert not rows.claim_at_fra[~retired].any()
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
    fields = ["single_year_age", "claim_age_months"]
    alike = [*fields, "claimed"]

    sizes = []

    def draws(table):
        rows = assemble(table, invented_ssa_parameters, seed=seed).persons
        rows = rows.set_index("person_id").sort_index()
        sizes.append(rows[PIAS])
        return rows[alike]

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
    # Only a link to a flagged spouse can take a PIA away, and with the same
    # people nothing changes at all.
    pd.testing.assert_frame_equal(sizes[0], sizes[1], check_exact=True)
    for other in sizes[2:]:
        shared = sizes[0].index.intersection(other.index)
        one, two = sizes[0].loc[shared], other.loc[shared]
        both = one.notna() & two.notna()
        assert (one.where(both, 0.0) == two.where(both, 0.0)).all().all()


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
    kinds = _kinds(people, rows, invented_ssa_parameters)
    workers = set(rows.loc[kinds.isin(KINDS[:2]), "person_id"])
    codes = people[["cps_ss_reason_1", "cps_ss_reason_2"]]
    spouses = codes.eq(4).any(axis=1)
    for row, is_spouse in zip(rows.itertuples(), spouses, strict=True):
        linked = row.linked_worker_person_id
        if (
            row.monthly_dependents > 0
            and is_spouse
            and row.spouse_person_id in workers
        ):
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
    kinds = _kinds(people, rows, invented_ssa_parameters)
    assert (rows.worker_type == kinds).all()
    types = {name: kinds == name for name in KINDS}
    retired, disabled = types[KINDS[0]], types[KINDS[1]]
    worker = retired | disabled
    codes = people[["cps_ss_reason_1", "cps_ss_reason_2"]]
    two = (codes != 0).all(axis=1)
    four = retirement & disability & survivor & dependent
    top = people.age_top_code != "none"
    age, above = rows.single_year_age, _above(people, rows)
    receiving = retirement | disability | survivor | dependent
    spouses = dependent & codes.eq(4).any(axis=1)
    linked = (
        spouses
        & people.spouse_person_id.isin(people.person_id[worker])
        & (people.spouse_person_id != people.person_id)
    )
    own = above & (retirement | survivor | dependent)
    cut = own | (
        linked & people.spouse_person_id.isin(people.person_id[own & retired])
    )
    pias = rows.set_index("person_id").pia_in_payment_year
    halves = people.spouse_person_id.map(pias).astype("float64") / 2
    assert rows.limit_two_reasons.equals(two)
    assert rows.limit_all_four_components.equals(four)
    assert rows.limit_needs_linked_pia.equals(survivor | dependent)
    assert rows.limit_top_coded_age.equals(top)
    assert rows.limit_earnings_test.equals(cut.astype(bool))
    young_homes = set(people.household_id[age < 16])
    counted = {
        "dual_entitlement_proxy": worker & two,
        "synthetic_split": four,
        "linked_pia_needed": survivor | dependent,
        "top_coded_age": worker & top,
        "disability_onset_not_observed": disabled,
        "two_worker_amounts": types["two_worker_amounts"],
        "retirement_before_62": types["retirement_before_62"],
        "income_year_differs": receiving
        & (people.source_year != payment_year),
        "dependents_dollars_unlinked": dependent & ~linked,
        "dependents_dollars_above_half": linked
        & (rows.monthly_dependents > halves + 1e-6),
        "survivor_without_worker": survivor,
        "earnings_test": cut,
        "could_have_been_withheld": above & (age >= 62) & ~receiving,
        "disability_record_assumed_own": disabled,
        "disability_after_early_claim": disabled & (age >= 62),
        "claim_row_before_1998": retired & (rows.birth_year < 1936),
        "claimed_beside_a_child": spouses
        & (age >= 62)
        & people.household_id.isin(young_homes),
    }
    unknown = (
        "part_year_receipt",
        "medicare_premium_net",
        "wep_gpo",
        "claim_month",
        "disability_conversion",
    )
    assert tuple(stock.limits) == LIMIT_NAMES
    assert set(LIMIT_NAMES) == {*counted, *unknown}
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
    check(people, worker_error, award_counts=AwardCounts(fail))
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


def test_against_the_benefit_calculator_in_months():
    """INVENTED retirees: factor and PIA against ``track_b``'s fractions."""
    from tests.starting_stock.test_hand_cases import LAW

    people = frame(5, 900)
    people = people.assign(
        **{name: 0.0 for name in (*ANNUAL[1:], *PAY)},
        age=people.age.clip(lower=62),
    )
    people[ANNUAL[0]] = 12.0 * (500 + 7 * np.arange(len(people)) % 2500)
    people = people.iloc[:200].reset_index(drop=True)
    rows = assemble(people, LAW).persons
    assert (rows.worker_type == "retired_worker").all()
    assert rows.claim_age_months.nunique() > 9
    for row in rows.itertuples():
        full = LAW.fra_months(row.birth_year)
        months = int(row.claim_age_months)
        if months < full:
            cut = worker_reduction_fraction(full - months, LAW)
            factor = 1 - cut
        else:
            window = delayed_credit_window_months(row.birth_year, LAW)
            assert months - full <= window
            rate = Fraction(
                str(LAW.delayed_credit_annual_rate(row.birth_year))
            )
            factor = 1 + (months - full) * rate / 12
        assert row.claim_factor == pytest.approx(float(factor), rel=1e-12)
        assert row.pia_in_payment_year == pytest.approx(
            row.monthly_retirement / float(factor), rel=1e-12
        )
