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

from populace_dynamics.track_b.gross_benefits import FamilyOutcome


def expected_rows(*given) -> dict[tuple[int, int], list[tuple]]:
    """(month, group) to every (worker, person, role) that belongs there.

    This follows the book and the law again, by the same function as
    ``price``. It asks ``gross_benefits`` who is entitled, and for no amount.
    """
    case, found, (first, last) = case_of(*given), {}, given[-2:]
    for now, places, _ in follow(case, last):
        members = on_records(places)
        for workers in linked(members) if now >= first else ():
            found[now, workers[0]] = sorted(
                (w, p, places[w, p].name) for w in workers for p in members[w]
            )
    return found


def amounts(outcome: FamilyOutcome) -> list[tuple]:
    """(worker, person, dollars) for each benefit that G's answer holds."""
    found = []
    for key, result in outcome.benefits.records.items():
        worker, own = int(key), result.whole_dollar_worker
        found += [] if own is None else [(worker, worker, own)]
        for row in result.beneficiaries:
            person = int(row.beneficiary_id)
            found.append((worker, person, row.whole_dollar_auxiliary))
    return sorted(found)


def accounts(priced: Priced, *given) -> None:
    """Each benefit has one row, with the amount that G gave for it.

    ``given`` is what ``price`` got, with the first and last month. A benefit
    of zero has a row too. In a refused month each living member has one row,
    without an amount and on a record that they are on, and the month has a
    reason. That the roles themselves are right is not shown here, because
    they come from the function that ``price`` uses.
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
    text = [isinstance(r, str) and r.strip() != "" for r in outcomes["reason"]]
    assert text == list(gone), "a refusal has no reason, or a payment has"
    assert (
        paid["dollars"].isna() == paid["role"].eq("refused")
    ).all(), "an amount is missing, or a refused month has one"

    found, records = {}, []
    for now, group, *row in paid.itertuples(index=False):
        found.setdefault((now, group), []).append(row)
    for key, rows in want.items():
        there = found.pop(key, [])
        got = sorted(tuple(row[:3]) for row in there)
        where = f"{month_text(key[0])}, group {key[1]}"
        if key in refused:
            on = {(worker, person) for worker, person, _ in rows}
            odd = [row for row in got if row[:2] not in on]
            assert not odd, f"{where} has {odd} on a record of others"
            got = sorted(row[1:] for row in got)
            rows = sorted({(person, "refused") for _, person in on})
        else:
            records += sorted({(key[0], worker) for worker, _, _ in rows})
        assert got == rows, f"{where} has the rows {got}, not {rows}"
        if key not in refused:
            got = sorted((w, p, dollars) for w, p, _, dollars in there)
            right = amounts(priced.given[key][0])
            assert got == right, f"{where} pays {got}, not {right}"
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


def older_groups_match(lives: Lives, today: Priced, changed: Priced) -> int:
    """Nobody born before 1965 is touched, unless a later birth is with them.

    Who is with whom is settled for each month over both laws: everybody on
    a record that is priced together with others under one law or the other,
    also in a refused month. Returns how many rows it compared.
    """
    born = lives.people.set_index("person_id")["birth_month"]
    later = set(born.index[born >= 12 * 1965])
    months, touched = {}, set()
    for given in (today.given, changed.given):
        for (now, group), (_, there) in given.items():
            months.setdefault(now, {}).setdefault(group, set()).update(there)
    for now, members in months.items():
        for groups in linked(members):
            people = set().union(*(members[g] for g in groups))
            touched |= {(now, p) for p in people if people & later}

    def older(paid: pd.DataFrame) -> pd.DataFrame:
        pairs = pd.MultiIndex.from_frame(paid[["month", "person_id"]])
        return paid[~pairs.isin(touched)].reset_index(drop=True)

    left, right = older(today.paid), older(changed.paid)
    assert left.equals(right), "a group without a later birth has changed"
    return len(left)


def conversion_year(lives: Lives, dates: pd.DataFrame, year: int) -> None:
    """The disabled worker born in 1965 converts in ``year``."""
    people = lives.people.merge(dates, on="person_id")
    born = people["birth_month"] // 12 == 1965
    found = people.loc[born & people["disable"].notna(), "convert"] // 12
    assert found.tolist() == [year], f"converts in {found.tolist()}"
