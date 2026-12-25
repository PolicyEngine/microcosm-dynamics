"""Runs a made-up start through two books and two laws.

INVENTED DATA from end to end.
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Mapping
from contextlib import redirect_stdout
from dataclasses import dataclass
from functools import partial
from io import StringIO
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from joined_run.invented_opening import InventedOpening  # noqa: E402

from populace_dynamics.from_2024 import in_payment, runner  # noqa: E402
from populace_dynamics.from_2024 import widowing  # noqa: E402
from populace_dynamics.joined.lives_book import (  # noqa: E402
    Book,
    EventBook,
    events_from_2024,
)
from populace_dynamics.joined.opening_places import (  # noqa: E402
    opening_places,
)
from populace_dynamics.joined.opening_records import (  # noqa: E402
    opening_records,
)
from populace_dynamics.joined.payments import (  # noqa: E402
    listed_people,
    payment_rows,
    received,
)
from populace_dynamics.joined.price_group import (  # noqa: E402
    Lives,
    Opening,
    StandInRecords,
    price_group,
    record_groups,
)
from populace_dynamics.joined.run_calendar import (  # noqa: E402
    JoinedRunError,
    month_index,
)
from populace_dynamics.joined.two_laws import Reform  # noqa: E402
from populace_dynamics.joined.yearly_table import (  # noqa: E402
    STAGE_1,
    roster_from_2024,
)

UNKNOWN_KIND = "retirement"
MONTHS_PAID = 2


@dataclass(frozen=True)
class Figures:
    tables: object
    di_rates: object
    death_step: Callable
    mark_deaths: Callable = widowing.mark_deaths
    marriage_step: Callable = widowing.marriage_step
    pay: Callable = in_payment.pay
    new_widow: Callable = widowing.new_widow


@dataclass(frozen=True, eq=False)
class LivesRun:
    start: InventedOpening
    projection: runner.Projection
    rosters: Mapping[int, pd.DataFrame]
    book: Book


@dataclass(frozen=True, eq=False)
class MoneyRun:
    reform: Reform
    payments: pd.DataFrame
    record_months: pd.DataFrame
    rules_used: pd.DataFrame
    person_money: pd.DataFrame
    book_digest: str


def run_lives(start, law, figures, *, seed, last) -> LivesRun:
    with redirect_stdout(StringIO()):
        projection = runner.run(
            start.first_table,
            tables=figures.tables,
            death_step=figures.death_step,
            mark_deaths=figures.mark_deaths,
            marriage_step=figures.marriage_step,
            pay=figures.pay,
            new_widow=figures.new_widow,
            params=law,
            di_rates=figures.di_rates,
            seed=seed,
            last=last,
            links_dropped=start.links_dropped,
        )
    rosters = {
        year: roster_from_2024(table, start.facts)
        for year, table in projection.tables.items()
    }
    book = EventBook()
    book.start(
        rosters[2024],
        groups=STAGE_1,
        marriages=start.marriages,
        awards=start.awards,
        past_pay=start.past_pay,
        seed=seed,
    )
    for year in range(2025, last + 1):
        book.add_rows(
            events_from_2024(
                projection.tables[year - 1], projection.tables[year]
            )
        )
        book.close_year(rosters[year])
    return LivesRun(start, projection, rosters, book.book())


def open_money(lives, law, increases, tolerance) -> Opening:
    start = lives.start
    records = opening_records(
        *(start.first_table, start.roster, start.awards),
        law=law,
        increases=increases,
    )
    places = opening_places(
        *(start.first_table, start.roster, start.marriages, records.records),
        law=law,
        increases=increases,
        tolerance=tolerance,
    )
    return Opening.of(records, places)


def run_money(lives, opening, reform) -> MoneyRun:
    book = lives.book
    digest, known = book.digest(), Lives.of(book)
    last = book.known_through // 12
    weights = dict(
        zip(book.people["person_id"], book.people["weight"], strict=True)
    )
    payments, months, rules = [], [], []
    groups = [
        group["person_id"].tolist()
        for _, group in record_groups(book).groupby("group_id")
    ]
    for first in range(0, len(groups), 200):
        for year in price_group(
            [one for group in groups[first : first + 200] for one in group],
            known,
            opening,
            StandInRecords(known, reform.law),
            law_name=reform.name,
            law=reform.law,
            increases=reform.increases,
            months_paid_after_recovery=MONTHS_PAID,
            last=month_index(last, 11),
        ):
            payments.append(payment_rows(year, weights))
            months.append(year.record_months)
            rules.append(year.rules_used)
    paid = pd.concat([p for p in payments if len(p)], ignore_index=True)
    money = pd.concat(
        [
            received(
                *(paid, listed_people(book, year), year),
                unknown_kind=UNKNOWN_KIND,
            )
            for year in range(2025, last + 1)
        ],
        ignore_index=True,
    )
    if book.digest() != digest:
        raise JoinedRunError("BOOK_CHANGED", "the pricing changed the book")
    return MoneyRun(
        reform,
        paid,
        pd.concat(months, ignore_index=True),
        pd.concat(rules, ignore_index=True),
        money,
        digest,
    )
