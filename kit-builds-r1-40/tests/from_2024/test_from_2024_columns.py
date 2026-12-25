"""The table's checks: a good table passes, and each fault is refused."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.from_2024 import columns
from populace_dynamics.from_2024.families import NUMBERS, worked_example


@pytest.fixture
def table() -> pd.DataFrame:
    """The worked example, with a widow of the run and her outcome."""
    people = worked_example()
    jo = people["person_id"] == NUMBERS["Jo"]
    people.loc[jo, ["partner_died_year", "survivor_outcome"]] = 2024, "started"
    people.loc[jo, "survivor_started_year"] = 2024
    return columns.copy_partners(people)


def put(name: str, **cells):
    """A fault: other cells for one person."""

    def change(table):
        row = table["person_id"] == NUMBERS[name]
        for column, cell in cells.items():
            table.loc[row, column] = cell
        return table

    return change


def link(one: str, other: int):
    return put(one, spouse_person_id=other)


def test_a_good_table_passes(table):
    columns.check_table(table)
    columns.check_table(table.sample(frac=1, random_state=1))
    columns.check_table(table.iloc[:0])
    columns.check_table(put("Leo", age=0, birth_year=2024)(table))
    columns.check_table(put("Leo", age=120, birth_year=1904)(table))


def test_each_column_has_a_type_and_nothing_the_engine_reads_is_there():
    # ``claimed`` waits for the claiming step; no step of this run reads it.
    engine = {"birth_month", "claim_age", "nawi", "taxable_max"}
    assert not engine & set(columns.COLUMNS)
    assert set(columns.CODES) | {"source_person_id"} == {
        name for name, kind in columns.COLUMNS.items() if kind == "object"
    }


def test_a_flag_cannot_be_missing(table):
    with pytest.raises(ValueError, match="no value in di_entitled"):
        columns.as_table(table.drop(columns="di_entitled"))


@pytest.mark.parametrize(
    ("rule", "fault"),
    [
        ("missing columns", lambda t: t.drop(columns="earnings")),
        ("unknown columns", lambda t: t.assign(birth_month=7)),
        ("another type", lambda t: t.astype({"age": "float64"})),
        ("another type", lambda t: t.astype({"spouse_person_id": "float64"})),
        ("another type", lambda t: t.astype({"di_entitled": "object"})),
        ("another type", lambda t: t.assign(no_link_reason=np.nan)),
        ("a code in sex", put("Jo", sex="F")),
        ("a code in sex", put("Jo", sex=None)),
        ("a code in marital_status", put("Jo", marital_status="separated")),
        ("a code in no_link_reason", put("Ines", no_link_reason="moved")),
        ("a code in survivor_outcome", put("Jo", survivor_outcome="paid")),
        ("a code in family_role", put("Jo", family_role="wife")),
        ("a code in worker_type", put("Leo", worker_type="child")),
        ("a code in worker_type", put("Leo", worker_type=None)),
        ("a code in claim_state", put("Leo", claim_state="unpaid")),
        ("a code in partner_worker_type", put("Ada", partner_worker_type="x")),
        ("a code in partner_claim_state", put("Ada", partner_claim_state="x")),
        ("a code in di_event", put("Leo", di_event="x")),
        ("a repeated person_id", put("Leo", person_id=NUMBERS["Jo"])),
        ("an age that isn't", put("Leo", age=15)),
        ("an age below", put("Leo", age=-1, birth_year=2025)),
        ("somebody older than", put("Leo", age=121, birth_year=1903)),
        ("a link to oneself", link("Ines", NUMBERS["Ines"])),
        ("a link to nobody", link("Ada", 99)),
        ("a one-sided link", link("Ines", NUMBERS["Ivo"])),
        ("a link to somebody", put("Bert", marital_status="divorced")),
        ("neither a link nor", put("Ines", no_link_reason=None)),
        ("a reason on", put("Ada", no_link_reason="link_missing")),
        ("a reason on", put("Jo", no_link_reason="separated")),
        ("a carer without", put("Fay", care_child_person_id=pd.NA)),
        ("a child in care without", put("Fay", care_record=None)),
        ("a child in care without", put("Jo", care_record="partner")),
        ("a code in care_record", put("Fay", care_record="hers")),
        ("a child in care", put("Fay", care_child_person_id=NUMBERS["Leo"])),
        ("a child in care", put("Fay", care_child_person_id=99)),
        *(
            (f"a wrong amount in {name}", put("Jo", **{name: wrong}))
            for name, kind in columns.COLUMNS.items()
            if kind == "float64"
            for wrong in (-1.0, np.inf)
        ),
        ("in monthly_survivors", put("Jo", monthly_survivors=np.nan)),
        ("in weight", put("Jo", weight=np.nan)),
        ("di_entitled", put("Carl", di_entitled=False)),
        ("di_entitled", put("Leo", di_entitled=True)),
        ("claim_state", put("Carl", claim_state="not_yet")),
        ("claim_state", put("Leo", claim_state="paid")),
        ("family_role", put("Jo", family_role="none")),
        ("family_role", put("Leo", family_role="child")),
        ("the own amount", put("Jo", full_benefit=1000.0001)),
        ("the own amount", put("Leo", full_benefit=1.0, claim_factor=1.0)),
        ("the own amount", put("Jo", claim_factor=np.nan)),
        ("a full benefit", put("Jo", worker_type="two_worker_amounts")),
        ("a full benefit", put("Jo", full_benefit=None, claim_factor=None)),
        ("a full benefit", put("Jo", cut_by_earnings_test=True)),
        ("an outcome without", put("Jo", partner_died_year=pd.NA)),
        ("started without its", put("Jo", survivor_started_year=pd.NA)),
        ("started without its", put("Leo", survivor_started_year=2024)),
        ("started before the", put("Jo", survivor_started_year=2023)),
        ("started before the", put("Jo", survivor_started_year=2025)),
        ("an outcome without", put("Jo", survivor_outcome=None)),
        ("the partner's birth_year", put("Ada", partner_birth_year=1950)),
        ("the partner's worker_type", put("Ada", partner_worker_type="none")),
        ("the partner's full_benefit", put("Ada", partner_full_benefit=1.0)),
        ("the partner's claim_factor", put("Ada", partner_claim_factor=None)),
        ("partner's first_paid_year", put("Ada", partner_first_paid_year=9)),
        ("the partner's claim_state", put("Ada", partner_claim_state=None)),
    ],
)
def test_check_table_names_the_fault(table, rule, fault):
    with pytest.raises(ValueError, match=rule):
        columns.check_table(fault(table))


def test_a_worker_whom_the_earnings_test_cut_has_no_full_benefit(table):
    cut = put(
        "Jo", cut_by_earnings_test=True, full_benefit=None, claim_factor=None
    )
    columns.check_table(cut(table))
    # Carl's disability benefit wasn't cut, though a survivor's amount may
    # have been. He keeps his full benefit when it's converted.
    columns.check_table(put("Carl", cut_by_earnings_test=True)(table))
    converted = put(
        "Carl",
        monthly_retirement=1500.0,
        monthly_disability=0.0,
        worker_type="retired_worker",
        di_entitled=False,
        di_conversion_year=2024,
    )
    columns.check_table(columns.copy_partners(converted(table)))


def test_copy_partners_fills_the_linked_and_leaves_the_others(table):
    jo = table["person_id"] == NUMBERS["Jo"]
    table.loc[jo, "partner_full_benefit"] = 1234.0
    table.loc[table["person_id"] == NUMBERS["Bert"], "first_paid_year"] = 2011
    got = columns.copy_partners(table.sample(frac=1, random_state=2))
    got = got.set_index("person_id")
    ada, bert = got.loc[NUMBERS["Ada"]], got.loc[NUMBERS["Bert"]]
    assert ada["partner_birth_year"] == 1949
    assert ada["partner_worker_type"] == "retired_worker"
    assert ada["partner_full_benefit"] == 2000  # 1,600 at a factor of 0.8
    assert ada["partner_claim_factor"] == 0.8
    assert ada["partner_first_paid_year"] == 2011
    assert ada["partner_claim_state"] == "paid"
    assert bert["partner_claim_state"] == "never"
    assert pd.isna(bert["partner_full_benefit"])
    assert got.loc[NUMBERS["Jo"], "partner_full_benefit"] == 1234
    assert pd.isna(got.loc[NUMBERS["Ines"], "partner_claim_state"])


def two_years():
    """Jo and Carl before and after 10 percent; Carl's amount moves."""
    names = ["Jo", "Carl", "Hilda"]
    before = worked_example()
    before = before[before["person_id"].isin([NUMBERS[n] for n in names])]
    before = before.assign(partner_full_benefit=100.0)
    after = before.assign(year=2025)
    amounts = [name for name in before if name.startswith("monthly_")]
    after[[*amounts, "partner_full_benefit"]] *= 1.1
    carl = after["person_id"] == NUMBERS["Carl"]
    after.loc[carl, ["monthly_retirement", "monthly_disability"]] = 1650.0, 0.0
    after.loc[carl, "di_conversion_year"] = 2025
    hilda = after["person_id"] == NUMBERS["Hilda"]
    after.loc[hilda, "late_spouse_person_id"] = NUMBERS["Hugo"]
    changes = pd.DataFrame(
        {
            "person_id": NUMBERS["Carl"],
            "year": 2025,
            "kind": ["retirement", "disability"],
            "reason": "converted",
            "before": [0.0, 1650.0],
            "after": [1650.0, 0.0],
        }
    )
    return before, after, changes


def test_check_changes_takes_what_is_explained():
    before, after, changes = two_years()
    columns.check_changes(before, after, 0.1, changes)
    # Carl is in one of the two years only: there's nothing to explain.
    none = changes[:0].astype(object)
    one, other = (
        t[t["person_id"] != NUMBERS["Carl"]] for t in two_years()[:2]
    )
    columns.check_changes(one, after, 0.1, none)
    columns.check_changes(before, other, 0.1, none)


@pytest.mark.parametrize(
    ("rule", "cell", "wrong"),
    [
        ("kind or reason", (0, "kind"), "pension"),
        ("kind or reason", (0, "reason"), "widowed"),
        ("another year", (0, "year"), 2026),
        ("somebody who isn't", (0, "person_id"), 99),
        ("two changes", (1, "kind"), "retirement"),
        ("retirement: other amounts", (0, "before"), 1.0),
        ("retirement: other amounts", (0, "after"), 1.0),
    ],
)
def test_check_changes_refuses_a_wrong_row(rule, cell, wrong):
    before, after, changes = two_years()
    changes.loc[cell] = wrong
    with pytest.raises(ValueError, match=rule):
        columns.check_changes(before, after, 0.1, changes)


@pytest.mark.parametrize(
    "kind", ["retirement", "disability", "survivors", "dependents"]
)
def test_check_changes_refuses_what_nobody_explained(kind):
    before, after, changes = two_years()
    after.loc[after["person_id"] == NUMBERS["Jo"], f"monthly_{kind}"] += 0.01
    with pytest.raises(ValueError, match=f"{kind}: changed and not listed"):
        columns.check_changes(before, after, 0.1, changes)


def test_check_changes_refuses_a_change_that_changed_nothing():
    before, after, changes = two_years()
    raised = 900 * 1.1
    changes.loc[2] = [NUMBERS["Jo"], 2025, "retirement", "converted"] + [
        raised
    ] * 2
    with pytest.raises(ValueError, match="retirement: listed and not changed"):
        columns.check_changes(before, after, 0.1, changes)


@pytest.mark.parametrize("wrong", [100.0, None])
def test_check_changes_follows_the_late_spouses_record(wrong):
    before, after, changes = two_years()
    hilda = after["person_id"] == NUMBERS["Hilda"]
    after.loc[hilda, "partner_full_benefit"] = wrong
    with pytest.raises(ValueError, match="late spouse"):
        columns.check_changes(before, after, 0.1, changes)
