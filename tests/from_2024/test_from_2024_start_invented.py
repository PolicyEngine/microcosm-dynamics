"""The first table, from hand-made people and from the invented file."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
import yaml
from from_2024_figures import todays_law

from populace_dynamics import track_b
from populace_dynamics.frame_start.invented import draw_invented_frame
from populace_dynamics.from_2024 import start_invented
from populace_dynamics.from_2024.columns import check_table, copy_partners
from populace_dynamics.from_2024.start_invented import (
    first_table,
    invented_start,
    person_table,
    to_2024_level,
)
from populace_dynamics.starting_stock import CLAIM_OUTCOMES, AwardCounts
from populace_dynamics.starting_stock.assembly import (
    StartingStock,
    assemble_starting_stock,
)
from populace_dynamics.starting_stock.pia import cola_factor

LAW = todays_law()
YEARLY = {
    kind: f"social_security_{kind}"
    for kind in ("retirement", "disability", "survivors", "dependents")
}


def reader_rows(*rows: dict) -> pd.DataFrame:
    """People as the file's reader gives them; amounts are a month's."""
    usual = {
        "household_id": 1,
        "age": 40,
        "code": 7,
        "spouse": pd.NA,
        "disabled": False,
        "source_year": 2024,
        "pay": 100.0,
        "why": (0, 0),
        "female": True,
        **dict.fromkeys(YEARLY, 0.0),
    }
    made = pd.DataFrame([usual | row for row in rows])
    return pd.DataFrame(
        {
            "person_id": range(1, len(made) + 1),
            "household_id": made["household_id"],
            "source_year": made["source_year"],
            "support_clone_index": 0,
            "age": made["age"],
            "age_top_code": "none",
            "is_female": made["female"],
            "cps_marital_code": made["code"],
            "spouse_person_id": made["spouse"].astype("Int64"),
            "employment_income": made["pay"],
            "self_employment_income": [-250.0 * (n == 0) for n in made.index],
            **{YEARLY[kind]: 12.0 * made[kind] for kind in YEARLY},
            "cps_ss_reason_1": [why[0] for why in made["why"]],
            "cps_ss_reason_2": [why[1] for why in made["why"]],
            "source_person_id": [f"INV{n}" for n in made.index],
            "is_disabled": made["disabled"],
            "person_weight": 2.0,
        }
    )


def benefits(persons: pd.DataFrame, claim: str = "63") -> StartingStock:
    """Everybody who is retired is taken to have claimed at 63, or then."""
    awards = {name: int(name == claim) for name in CLAIM_OUTCOMES}
    return assemble_starting_stock(
        persons,
        payment_year=2024,
        cola_rates=dict.fromkeys(range(1950, 2024), 0.0),
        params=LAW,
        award_counts=AwardCounts(lambda *_: awards),
        age_shares=lambda *_: {},
        earnings_test_limits=start_invented._EARNINGS_TEST,
        seed=1,
    )


def start(
    persons: pd.DataFrame, claim: str = "63"
) -> tuple[pd.DataFrame, int]:
    stock = benefits(persons, claim)
    table, dropped, limits = first_table(persons, stock, LAW.fra_months)
    assert limits == stock.limits
    check_table(copy_partners(table))
    return table.set_index("person_id"), dropped


def test_each_person_has_the_files_own_cells():
    persons = reader_rows({"household_id": 8}, {"household_id": 9}).assign(
        is_female=[True, False],
        source_year=[2022, 2023],
        support_clone_index=[0, 3],
        person_weight=[2.0, 5.0],
        cps_ss_reason_1=1,
        cps_ss_reason_2=[0, 2],
    )
    table, _ = start(persons)
    assert table["sex"].tolist() == ["female", "male"]
    assert table["household_id"].tolist() == [8, 9]
    assert table["source_year"].tolist() == [2022, 2023]
    assert table["support_clone_index"].tolist() == [0, 3]
    assert table["weight"].tolist() == [2, 5]
    assert table["two_benefits_possible"].tolist() == [False, True]


def test_benefits_in_another_order_stop_it():
    persons = reader_rows(
        {"age": 40, "code": 4, "survivors": 100.0},
        {"age": 75, "code": 4, "survivors": 900.0},
    )
    turned = benefits(persons[::-1].reset_index(drop=True))
    with pytest.raises(ValueError, match="order"):
        first_table(persons, turned, LAW.fra_months)


def test_marital_codes_and_links():
    table, dropped = start(
        reader_rows(
            {"code": 3},
            {"code": 6},
            {"code": 1, "spouse": 4},
            {"code": 5, "spouse": 3},
            {"code": 3, "spouse": 6},
            {"code": 6, "spouse": 5},
            {"code": 4},
            {"code": 7},
            {"code": 2},
        )
    )
    assert table["marital_status"].tolist() == [
        "married",
        "married",
        "married",
        "divorced",
        "married",
        "married",
        "widowed",
        "never_married",
        "married",
    ]
    assert table["spouse_person_id"].dropna().to_dict() == {5: 6, 6: 5}
    assert table["no_link_reason"].dropna().to_dict() == {
        1: "spouse_absent",
        2: "separated",
        3: "link_missing",
        9: "link_missing",
    }
    assert dropped == 1


def test_disabled_people_past_full_retirement_age_start_as_retired():
    # Full retirement age by year of birth, with birthdays in July: 66 years
    # and 6 months in January 2024 for 1957, 66 and 8 in March 2025 for 1958,
    # and 66 in July 2016 for 1950.
    table, _ = start(
        reader_rows(
            {"age": 67, "disability": 1000.0},
            {"age": 66, "disability": 1000.0},
            {"age": 74, "disability": 1000.0},
            {"age": 67, "disability": 1000.0, "retirement": 500.0},
        )
    )
    assert table["di_conversion_year"].tolist() == [2024, pd.NA, 2016, 2024]
    assert table["di_entitled"].tolist() == [False, True, False, False]
    assert table["monthly_retirement"].tolist() == [1000, 0, 1000, 1500]
    assert table["monthly_disability"].tolist() == [0, 1000, 0, 0]
    assert table["worker_type"].tolist() == [
        "retired_worker",
        "disabled_worker",
        "retired_worker",
        "two_worker_amounts",
    ]
    assert table["full_benefit"].tolist()[:3] == [1000, 1000, 1000]
    assert table["claim_factor"].tolist()[:3] == [1, 1, 1]
    assert table["full_benefit"].isna().tolist() == [False] * 3 + [True]


def test_own_record():
    table, _ = start(
        reader_rows(
            {"age": 70, "retirement": 800.0},
            {"age": 70},
            {"age": 69},
            {"age": 61, "retirement": 800.0},
        )
    )
    # Born in 1954, full retirement age 66: at 63 it is 36 months early and
    # the cut is 36 times 5/9 of a percent, 42 U.S.C. 402(q)(1).
    assert table["claim_factor"][1] == pytest.approx(0.8)
    assert table["full_benefit"][1] == pytest.approx(1000)
    assert table["first_paid_year"].tolist() == [2017] + [pd.NA] * 3
    assert table["claim_state"].tolist() == [
        "paid",
        "never",
        "not_yet",
        "paid",
    ]
    assert table["worker_type"][4] == "retirement_before_62"
    # 100 less a loss of 250 in the first row.
    assert table["earnings"].tolist() == [0, 100, 100, 100]
    assert (table["weight"] == 2).all()
    assert table["birth_year"].tolist() == [1954, 1954, 1955, 1963]


def test_older_amounts_are_raised_with_the_full_benefit():
    # Two increases of 4 percent: 400 x 1.04 x 1.04 = 432.64.
    kinds = [{kind: 400.0, "source_year": 2022} for kind in YEARLY]
    persons = reader_rows(*kinds, {"disability": 400.0})
    factors = {
        year: cola_factor({2022: 0.04, 2023: 0.04}, year, 2024)
        for year in (2022, 2024)
    }
    persons["age"] = [70, 40, 40, 40, 40]
    table, _ = start(to_2024_level(persons, factors))
    for number, kind in enumerate(YEARLY, start=1):
        assert table[f"monthly_{kind}"][number] == pytest.approx(432.64)
    assert table["full_benefit"][1] == pytest.approx(432.64 / 0.8)
    assert table["full_benefit"][2] == pytest.approx(432.64)
    assert table["full_benefit"][5] == 400
    with pytest.raises(ValueError, match="2022"):
        to_2024_level(persons, {2024: 1.0})


def test_family_roles():
    young = [{"age": 9}, {"age": 5}, {"age": 5}]
    young += [{"age": 16, "household_id": 3}, {"age": 15, "household_id": 4}]
    cases = [
        ("child", {"age": 17, "dependents": 1.0}),
        ("child", {"age": 18, "survivors": 1.0}),
        ("adult_child", {"age": 18, "survivors": 1.0, "disabled": True}),
        ("adult_child", {"age": 64, "dependents": 1.0}),
        ("adult", {"age": 62, "dependents": 1.0, "code": 1}),
        ("carer", {"age": 61, "dependents": 1.0, "code": 1}),
        ("adult", {"age": 60, "survivors": 1.0, "code": 4}),
        ("carer", {"age": 59, "survivors": 1.0, "code": 4}),
        (
            "adult",
            {"age": 50, "survivors": 1.0, "code": 4, "disabled": True},
        ),
        (
            "carer",
            {"age": 49, "survivors": 1.0, "code": 4, "disabled": True},
        ),
        (
            "carer",
            {"age": 50, "dependents": 1.0, "code": 1, "disabled": True},
        ),
        ("adult", {"survivors": 1.0, "code": 4, "household_id": 2}),
        ("adult", {"survivors": 1.0, "code": 4, "household_id": 3}),
        ("carer", {"survivors": 1.0, "code": 4, "household_id": 4}),
        ("none", {"code": 4}),
    ]
    persons = reader_rows(*young, *(cells for _, cells in cases))
    table, _ = start(persons)
    assert table["family_role"].tolist()[5:] == [role for role, _ in cases]
    care = table["care_child_person_id"]
    # Persons 2 and 3 are both 5; the lower number is taken.
    assert care[table["family_role"] == "carer"].tolist() == [2, 2, 2, 2, 5]
    assert care[table["family_role"] != "carer"].isna().all()

    turned, _ = start(persons[::-1])
    pd.testing.assert_frame_equal(turned.sort_index(), table)


def test_credits_for_a_late_claim_run_to_70(monkeypatch):
    """42 U.S.C. 402(w)(2): five years' credits after a full age of 65.

    By year of birth a year's credit is 4.5 to 6.5 percent, 402(w)(6), and
    the law's bundle caps the credits at four years.
    """
    at_70 = dict.fromkeys(CLAIM_OUTCOMES, 1e-9) | {"70": 1.0}
    monkeypatch.setattr(
        start_invented, "_CLAIM_AGES", AwardCounts(lambda *_: at_70)
    )
    assert LAW.max_delayed_months == 48
    table = invented_start(300, 7, LAW)[0]
    old = table[
        table["birth_year"].between(1929, 1937)
        & (table["worker_type"] == "retired_worker")
        & ~table["cut_by_earnings_test"]
    ]
    credit = {1929: 0.045, 1930: 0.045, 1931: 0.05, 1932: 0.05, 1933: 0.055}
    credit |= {1934: 0.055, 1935: 0.06, 1936: 0.06, 1937: 0.065}
    want = 1 + 5 * old["birth_year"].map(credit)
    assert len(old) > 5
    assert old["claim_factor"].tolist() == pytest.approx(want.tolist())


def test_the_invented_file_gives_a_table():
    table, dropped, limits = invented_start(300, 7, LAW)
    persons = person_table(
        draw_invented_frame(n_households=300, seed=7, benefit_reasons=True)
    )
    assert dropped == 0
    assert set(table["person_id"]) == set(persons["person_id"])
    # Some amounts change their kind, and nobody's four add up to less.
    assert table["person_id"].tolist() == persons["person_id"].tolist()
    assert table["weight"].tolist() == persons["person_weight"].tolist()
    every = persons[list(YEARLY.values())].sum(axis=1) / 12
    amounts = table[[f"monthly_{kind}" for kind in YEARLY]].sum(axis=1)
    assert amounts.tolist() == pytest.approx(every.tolist())
    # The file has what the stock's repairs are about.
    for name in (
        "earnings_test",
        "spouse_amount_may_be_cut",
        "could_have_been_withheld",
        "disability_record_assumed_own",
        "dependents_dollars_unlinked",
        "dependents_dollars_above_half",
        "claimed_beside_a_child",
    ):
        assert limits[name].rows, name
    codes = persons[["cps_ss_reason_1", "cps_ss_reason_2"]]
    elsewhere = (persons[YEARLY["disability"]] > 0) & codes.eq(6).any(axis=1)
    assert elsewhere.any()
    assert not table["di_entitled"][elsewhere].any()
    linked = persons["spouse_person_id"].notna().sum()
    assert linked and table["spouse_person_id"].notna().sum() == linked
    check_table(copy_partners(table))
    pd.testing.assert_frame_equal(invented_start(300, 7, LAW)[0], table)
    assert not invented_start(300, 8, LAW)[0]["age"].equals(table["age"])


def test_the_earnings_tests_limits_are_the_published_ones():
    path = Path(track_b.__file__).parent / "parameters" / "ret_v1.yaml"
    years = yaml.safe_load(path.read_text(encoding="utf-8"))
    text = str(years)
    for year, (lower, higher) in start_invented._EARNINGS_TEST.items():
        assert f"'value': {lower:.0f}" in text, year
        assert f"'value': {higher:.0f}" in text, year


def test_a_worker_whom_the_earnings_test_may_have_cut():
    """Born in 1960, claimed at 62 on 2,000 and earned 40,000 in 2024."""
    table, _ = start(
        reader_rows({"age": 64, "retirement": 7960 / 12, "pay": 41_000.0}),
        claim="62",
    )
    worker = table.iloc[0]
    assert worker["cut_by_earnings_test"]
    assert worker["worker_type"] == "retired_worker"
    assert worker["claim_state"] == "paid"
    assert worker["monthly_retirement"] == pytest.approx(663.33, abs=0.005)
    assert worker[["full_benefit", "claim_factor"]].isna().all()
    assert worker["first_paid_year"] == 2022


def test_a_husbands_pay_leaves_his_wife_her_own_full_benefit():
    """Claimed at 63 at a full retirement age of 66 and 8 months."""
    persons = reader_rows(
        {"age": 66, "retirement": 800.0, "dependents": 300.0, "spouse": 2}
        | {"why": (1, 4), "code": 1},
        {"age": 64, "retirement": 500.0, "pay": 40_000.0, "spouse": 1}
        | {"why": (1, 0), "code": 1},
    )
    table, _ = start(persons)
    full = 800 / (1 - 0.2 - 8 * 5 / 1200)
    assert table["cut_by_earnings_test"].tolist() == [False, True]
    assert table["full_benefit"].notna().tolist() == [True, False]
    assert table["full_benefit"].iloc[0] == pytest.approx(full)
    assert table["monthly_retirement"].tolist() == [800, 500]
    assert table["monthly_dependents"].tolist() == [300, 0]
    limits = benefits(persons).limits
    assert limits["earnings_test"].rows == 1
    assert limits["spouse_amount_may_be_cut"].rows == 1


def test_who_is_disabled_on_another_record_is_no_disabled_worker():
    table, _ = start(
        reader_rows(
            {"age": 55, "disability": 900.0, "why": (2, 6), "code": 1},
            {"age": 57, "disability": 1000.0, "why": (2, 3), "code": 4},
            {"age": 40, "disability": 800.0, "why": (2, 5)},
            {"age": 70, "disability": 900.0, "why": (2, 6)},
            {"age": 55, "disability": 900.0, "why": (2, 4), "code": 1},
        )
    )
    assert table["worker_type"].tolist() == ["none"] * 4 + ["disabled_worker"]
    assert table["di_entitled"].tolist() == [False] * 4 + [True]
    assert table["di_conversion_year"].isna().all()
    assert table["claim_state"].tolist() == [
        "not_yet",
        "not_yet",
        "not_yet",
        "never",
        "paid",
    ]
    assert table["monthly_dependents"].tolist() == [900, 0, 0, 900, 0]
    assert table["monthly_survivors"].tolist() == [0, 1000, 800, 0, 0]
    assert table["monthly_retirement"].tolist() == [0] * 5
    assert table["monthly_disability"].tolist() == [0] * 4 + [900]
    assert table["family_role"].tolist() == [
        "adult_child",
        "adult",
        "adult_child",
        "adult_child",
        "none",
    ]
    assert table["full_benefit"].notna().tolist() == [False] * 4 + [True]
    assert table["claimed"].tolist() == [False] * 5
    # Nobody reported a disability, but four of the benefits show one.
    assert table["reports_disability"].tolist() == [True] * 4 + [False]


def test_a_disabled_child_by_two_reasons_is_paid_once():
    table, _ = start(reader_rows({"disability": 800.0, "why": (6, 5)}))
    assert table["monthly_survivors"].tolist() == [800]
    assert table["monthly_dependents"].tolist() == [0]


def test_the_stocks_claims_are_carried():
    persons = reader_rows(
        {"age": 67, "retirement": 2000.0},
        {"age": 66, "retirement": 2000.0},
        {"age": 63, "dependents": 500.0, "why": (4, 0)},
    )
    table, _ = start(persons, claim="66_at_fra")
    # Full retirement ages 66 and 6 months, in January 2024 with a birthday
    # in July, and 66 and 8, in March 2025. It can't be paid before then.
    assert table["claim_age_months"].tolist() == [798, 800, pd.NA]
    assert table["first_paid_year"].tolist() == [2024, 2024, pd.NA]
    assert table["claim_year"].tolist() == [2023, 2024, pd.NA]
    assert table["claim_at_fra"].tolist() == [True, True, False]
    assert table["claimed"].tolist() == [True, True, True]
    assert table["full_benefit"].tolist()[:2] == [2000, 2000]
    assert table["source_person_id"].tolist() == ["INV0", "INV1", "INV2"]
