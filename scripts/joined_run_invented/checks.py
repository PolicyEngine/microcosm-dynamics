"""What has to hold in every run. Each check raises AssertionError."""

from __future__ import annotations

import pandas as pd
from joined_run_invented.book import Lives
from joined_run_invented.price import Priced


def rows_add_up(priced: Priced) -> None:
    """Persons add up to each record, group and month, as G gives them."""
    paid = priced.paid[priced.paid["role"] != "refused"]
    outcomes = priced.outcomes
    for keys, totals in (
        (["month", "worker_id"], priced.records),
        (["month", "group"], outcomes[outcomes["dollars"].notna()]),
        (["month"], outcomes),
    ):
        rows = paid.groupby(keys)["dollars"].sum()
        given = totals.groupby(keys)["dollars"].sum()
        both = pd.concat([rows, given], axis=1).fillna(0)
        assert (
            both.iloc[:, 0] == both.iloc[:, 1]
        ).all(), f"the rows don't add up by {keys}"
    found = outcomes["dollars"].notna()
    assert found.sum() == priced.calls["paid"], "paid months got lost"
    assert (~found).sum() == priced.calls["refused"], "refusals got lost"


def refused_months_have_rows(priced: Priced) -> None:
    """Each member of a refused month has one row, without an amount."""
    refused = priced.outcomes[priced.outcomes["dollars"].isna()]
    rows = priced.paid[priced.paid["role"] == "refused"]
    assert rows["dollars"].isna().all(), "a refused month with an amount"
    counted = rows.groupby(["month", "group"])["person_id"].nunique()
    asked = refused.set_index(["month", "group"])["people"]
    assert len(rows) == asked.sum(), "a refused month without all its rows"
    assert counted.equals(asked.rename("person_id")), "a member is missing"


def same_result(one: Priced, other: Priced) -> None:
    for name in ("paid", "outcomes", "records"):
        same = getattr(one, name).equals(getattr(other, name))
        assert same, f"{name}: the same law gave two results"


def older_groups_match(lives: Lives, today: Priced, changed: Priced) -> None:
    """Nobody born before 1965 is touched, unless a later birth is with them."""
    people = lives.people
    later = people.loc[people["birth_month"] >= 12 * 1965, "person_id"]

    def older(paid: pd.DataFrame) -> pd.DataFrame:
        touched = paid["person_id"].isin(later) | paid["worker_id"].isin(later)
        keys = [paid["month"], paid["group"]]
        kept = ~touched.groupby(keys).transform("any")
        return paid[kept].reset_index(drop=True)

    left, right = older(today.paid), older(changed.paid)
    assert len(left), "no group to compare"
    assert left.equals(right), "a group without a later birth has changed"


def conversion_year(lives: Lives, dates: pd.DataFrame, year: int) -> None:
    """The disabled worker born in 1965 converts in ``year``."""
    people = lives.people.merge(dates, on="person_id")
    born = people["birth_month"] // 12 == 1965
    found = people.loc[born & people["disable"].notna(), "convert"] // 12
    assert found.tolist() == [year], f"converts in {found.tolist()}"
