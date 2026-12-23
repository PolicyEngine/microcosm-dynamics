"""Pays the invented families under two laws, checks and prints the result."""

from __future__ import annotations

import resource
import sys
from pathlib import Path
from time import perf_counter

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from joined_run_invented import checks  # noqa: E402
from joined_run_invented.book import HEADING, Lives, month  # noqa: E402
from joined_run_invented.dates import event_dates  # noqa: E402
from joined_run_invented.families import (  # noqa: E402
    changed_law,
    increases,
    invented_lives,
    todays_law,
)
from joined_run_invented.price import Priced, price  # noqa: E402

MOST_SECONDS, MOST_BYTES = 180, 2e9
FIRST, LAST = month(2025, 1), month(2034, 12)


def three_runs(
    lives: Lives, first: int = FIRST, last: int = LAST
) -> dict[str, Priced]:
    """Today's law, the changed one and today's again, from one book."""
    before, priced = lives.digest(), {}
    laws = (todays_law(), changed_law(), todays_law())
    for name, law in zip(("today", "changed", "again"), laws, strict=True):
        dates = event_dates(lives, law)
        priced[name] = price(lives, dates, law, increases(), first, last)
        assert lives.digest() == before, "a run has changed the book"
    return priced


def yearly_dollars(priced: dict[str, Priced]) -> pd.DataFrame:
    """By law, family and role; a star marks a year with refused months."""
    paid = pd.concat({law: priced[law].paid for law in ("today", "changed")})
    paid = paid.rename_axis(["law", None]).reset_index("law")
    paid["family"], paid["year"] = paid["group"] // 10, paid["month"] // 12
    keys = ["family", "law", "role"]
    refused = paid["role"].eq("refused")
    gaps = {tuple(r) for r in paid[refused][["family", "law", "year"]].values}
    sums = paid[~refused].groupby([*keys, "year"])["dollars"].sum()
    table = sums.unstack("year", fill_value=0).astype(object)
    for family, law, role in table.index:
        for year in table.columns:
            star = "*" if (family, law, year) in gaps else ""
            value = table.at[(family, law, role), year]
            table.at[(family, law, role), year] = f"{value}{star}"
    return table.reset_index()


def refusals(priced: dict[str, Priced]) -> pd.DataFrame:
    """Refused group months and the people in them, by reason."""
    rows = []
    for law in ("today", "changed"):
        outcomes, paid = priced[law].outcomes, priced[law].paid
        for reason, part in outcomes[outcomes["dollars"].isna()].groupby(
            "reason"
        ):
            who = paid.merge(part[["month", "group"]])["person_id"].nunique()
            rows.append((law, reason, len(part), who))
    names = ["law", "reason", "group months", "people"]
    return pd.DataFrame(rows, columns=names)


def main(last: int = LAST) -> None:
    clock = perf_counter()
    print(HEADING, end="\n\n")
    lives = invented_lives()
    priced = three_runs(lives, last=last)
    for law in priced.values():
        checks.rows_add_up(law)
        checks.refused_months_have_rows(law)
    checks.same_result(priced["today"], priced["again"])
    checks.older_groups_match(lives, priced["today"], priced["changed"])
    for law, year in ((todays_law(), 2032), (changed_law(), 2031)):
        checks.conversion_year(lives, event_dates(lives, law), year)
    print("Every check passed. Book", lives.digest()[:16], end="\n\n")
    print("Dollars a year (* some months of that year were refused)")
    print(yearly_dollars(priced).to_string(index=False), end="\n\n")
    print("Months that the payment rules refused")
    print(refusals(priced).to_string(index=False), end="\n\n")
    seconds = perf_counter() - clock
    # Bytes on macOS, kilobytes elsewhere.
    unit = 1 if sys.platform == "darwin" else 1024
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * unit
    calls = sum(law.calls.total() for law in priced.values())
    first = priced["today"].first_100_seconds
    print(f"First 100 calls: {first:.2f} seconds; {calls} calls in all")
    print(f"All: {seconds:.1f} seconds; peak memory {peak / 1e6:.0f} MB")
    if seconds > MOST_SECONDS or peak > MOST_BYTES:
        raise SystemExit("over 180 seconds or 2 GB")


if __name__ == "__main__":
    main()
