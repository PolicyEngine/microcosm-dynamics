"""Pays the invented families under two laws, checks and prints the result."""

from __future__ import annotations

import resource
import sys
from collections import Counter
from pathlib import Path
from time import perf_counter

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from joined_run_invented import checks  # noqa: E402
from joined_run_invented.book import (  # noqa: E402
    HEADING,
    Lives,
    family_numbers,
    month,
    month_text,
)
from joined_run_invented.cover import REASONS, not_covered  # noqa: E402
from joined_run_invented.dates import event_dates  # noqa: E402
from joined_run_invented.families import (  # noqa: E402
    changed_law,
    increases,
    invented_lives,
    todays_law,
)
from joined_run_invented.price import START, Priced, price  # noqa: E402

MOST_SECONDS, MOST_BYTES = 180, 2e9
FIRST, LAST = START, month(2034, 12)
LAWS = {"today": todays_law, "changed": changed_law, "again": todays_law}
#: The heading of the yearly table. A month's benefit is paid a month later.
YEARLY = (
    "Dollars for the months of each year, not paid in it"
    " (in brackets: how many months were refused)"
)


def stop_if_not_covered(
    lives: Lives, first: int = FIRST, last: int = LAST
) -> None:
    """Stops, and names the families of the eight kinds of ``not_covered``."""
    laws = [law() for law in dict.fromkeys(LAWS.values())]
    found = not_covered(lives, laws, increases(), first, last)
    if len(found):
        lines = (
            f"family {row.family}, {month_text(row.month)}, person"
            f" {row.person_id}: {REASONS[row.reason]}"
            for row in found.itertuples()
        )
        raise SystemExit("\n".join(["This program can't price", *lines]))


def three_runs(
    lives: Lives, first: int = FIRST, last: int = LAST
) -> dict[str, Priced]:
    """Today's law, the changed one and today's again, from one book."""
    before, priced = lives.digest(), {}
    for name, law in LAWS.items():
        priced[name] = price(lives, law(), increases(), first, last)
        assert lives.digest() == before, "a run has changed the book"
    return priced


def cell(paid: pd.DataFrame, role: str, asked: int) -> str:
    """A role's dollars in a family's year, given all of its rows.

    The number of refused months stands beside the sum of the others. If all
    the months ``asked`` for were refused, no amount is known, and the cell
    says so. A month without a row has no benefit, which is known.
    """
    refused = paid["role"] == "refused"
    months = paid.loc[refused, "month"].nunique()
    if refused.all() and months == asked:
        return "refused"
    dollars = paid.loc[paid["role"] == role, "dollars"].sum(skipna=False)
    return f"{dollars} ({months})" if months else f"{dollars}"


def yearly_dollars(
    lives: Lives, priced: dict[str, Priced], first: int, last: int
) -> pd.DataFrame:
    """By family, law and role, with every family and year of the window.

    A family has the lowest number of its members. One without any known
    amount has one line, for the role "all".
    """
    lines, years = [], range(first // 12, last // 12 + 1)
    asked = Counter(now // 12 for now in range(first, last + 1))
    families = family_numbers(lives)
    for one in priced.values():
        people, groups = (
            one.paid[name].map(families) for name in ("person_id", "group")
        )
        assert (
            people == groups
        ).all(), "a row's person and group are of two families"
    for family in sorted(set(families.values())):
        for law in ("changed", "today"):
            paid = priced[law].paid
            paid = paid[paid["group"].map(families) == family]
            of = {year: paid[paid["month"] // 12 == year] for year in years}
            for role in sorted(set(paid["role"]) - {"refused"}) or ["all"]:
                cells = [cell(of[year], role, asked[year]) for year in years]
                lines.append((family, law, role, *cells))
    return pd.DataFrame(lines, columns=["family", "law", "role", *years])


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
    stop_if_not_covered(lives, last=last)
    priced = three_runs(lives, last=last)
    for name, law in LAWS.items():
        given = lives, law(), increases(), FIRST, last
        checks.accounts(priced[name], *given)
    checks.same_result(priced["today"], priced["again"])
    checks.older_groups_match(lives, priced["today"], priced["changed"])
    for law, year in ((todays_law(), 2032), (changed_law(), 2031)):
        checks.conversion_year(lives, event_dates(lives, law), year)
    print("Every check passed. Book", lives.digest()[:16], end="\n\n")
    print(YEARLY)
    table = yearly_dollars(lives, priced, FIRST, last)
    print(table.to_string(index=False), end="\n\n")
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
