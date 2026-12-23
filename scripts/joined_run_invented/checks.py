"""What has to hold in every run. Each check raises AssertionError."""

from __future__ import annotations

from collections import Counter

import pandas as pd
from joined_run_invented.book import Lives, month_text
from joined_run_invented.price import (
    Priced,
    case_of,
    follow,
    linked,
    on_records,
)


def expected_rows(*given) -> dict[tuple[int, int], list[tuple]]:
    """(month, group) to every (worker, person, role) that belongs there.

    This follows the book and the law again and prices nothing.
    """
    case, found, (first, last) = case_of(*given), {}, given[-2:]
    for now, places, _ in follow(case, last):
        members = on_records(places)
        for workers in linked(members) if now >= first else ():
            found[now, workers[0]] = sorted(
                (w, p, places[w, p].name) for w in workers for p in members[w]
            )
    return found


def accounts(priced: Priced, *given) -> None:
    """Each benefit has one row, and the rows add up to what G gives.

    ``given`` is what ``price`` got, with the first and last month. A benefit
    of zero has a row too. In a refused month each living member has one row,
    without an amount.
    """
    paid, outcomes, want = priced.paid, priced.outcomes, expected_rows(*given)
    keys = ["month", "group"]
    counted = outcomes[[*keys, "people"]].itertuples(index=False, name=None)
    assert sorted(counted) == sorted(
        (*key, len({person for _, person, _ in rows}))
        for key, rows in want.items()
    ), "the months or the number of people differ from the book"
    gone = outcomes["dollars"].isna()
    refused = set(outcomes.loc[gone, keys].itertuples(index=False, name=None))
    calls = Counter(paid=len(outcomes) - len(refused), refused=len(refused))
    assert priced.calls == calls, "paid or refused months got lost"
    assert (
        paid["dollars"].isna() == paid["role"].eq("refused")
    ).all(), "an amount is missing, or a refused month has one"

    found = {}
    for now, group, worker, *row, _ in paid.itertuples(index=False):
        # Which of their records a refused person's row names is open.
        worker = None if (now, group) in refused else worker
        found.setdefault((now, group), []).append((worker, *row))
    records = []
    for key, rows in want.items():
        if key in refused:
            people = sorted({person for _, person, _ in rows})
            rows = [(None, person, "refused") for person in people]
        else:
            records += sorted({(key[0], worker) for worker, _, _ in rows})
        got = sorted(found.pop(key, []))
        where = f"{month_text(key[0])}, group {key[1]}"
        assert got == rows, f"{where} has the rows {got}, not {rows}"
    assert not found, f"rows of no group: {found}"

    by_record = ["month", "worker_id"]
    counted = priced.records[by_record].itertuples(index=False, name=None)
    assert sorted(counted) == sorted(records), "the records differ"
    paid = paid[paid["role"] != "refused"]
    for by, totals in ((by_record, priced.records), (keys, outcomes[~gone])):
        sums = paid.groupby(by)["dollars"].sum().to_dict()
        given_ = totals.set_index(by)["dollars"].to_dict()
        assert sums == given_, f"the rows don't add up by {by}"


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
