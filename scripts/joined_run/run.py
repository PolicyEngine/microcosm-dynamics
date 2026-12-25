"""Runs a made-up start through two books of benefits and two laws.

INVENTED DATA from end to end. Usage:

    PYTHONPATH=src python scripts/joined_run/run.py --households 2000 \\
        --seed 1 --last 2027 --out FOLDER

The same people are paid twice. The older book is the projection from 2024
(``populace_dynamics.from_2024``), by whole years. The new one pays by the
month, from workers' records (``populace_dynamics.joined``). The run says
where the two differ, why and by how much (:mod:`joined_run.second_book`),
and then pays the new book under a second law with lower increases
(:mod:`populace_dynamics.joined.two_laws`).

:func:`run_lives` makes the lives, once. :func:`open_money` works out who is
paid on whose record in December 2024, once, under today's law.
:func:`run_money` pays the lives under a law, from December 2024 to November
of the last year: the payments of 2025 to the last year. :func:`check_run`
makes ten checks, and a failed one ends the program with code 1.

A month is 12 x year + month - 1.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import redirect_stdout
from dataclasses import dataclass
from datetime import date
from fractions import Fraction
from functools import partial
from io import StringIO
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from joined_run_invented import families  # noqa: E402
from joined_run_invented.opening import Drawn, drawn_people  # noqa: E402

from joined_run.invented_opening import (  # noqa: E402
    InventedOpening,
    invented_opening,
)
from joined_run.second_book import (  # noqa: E402
    compare_with_2024,
    require_amounts,
)
from populace_dynamics.engine.di_entitlement_rates import (  # noqa: E402
    DIEntitlementRates,
    load_di_entitlement_rates,
)
from populace_dynamics.frame_start.invented import (  # noqa: E402
    draw_invented_frame,
)
from populace_dynamics.from_2024.deaths import death_step  # noqa: E402
from populace_dynamics.from_2024.in_payment import pay  # noqa: E402
from populace_dynamics.from_2024.runner import (  # noqa: E402
    LEFT_OUT,
    Projection,
)
from populace_dynamics.from_2024.runner import (
    run as run_from_2024,
)  # noqa: E402
from populace_dynamics.from_2024.widowing import (  # noqa: E402
    mark_deaths,
    marriage_step,
    new_widow,
)
from populace_dynamics.from_2024.yearly_tables import (  # noqa: E402
    YearlyTables,
)
from populace_dynamics.joined.lives_book import (  # noqa: E402
    Book,
    EventBook,
    events_from_2024,
    gives_back,
)
from populace_dynamics.joined.opening_places import (  # noqa: E402
    opening_places,
)
from populace_dynamics.joined.opening_records import (  # noqa: E402
    opening_records,
)
from populace_dynamics.joined.payments import (  # noqa: E402
    add_up,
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
    december_percents,
    exact_weight,
    first_full_month,
    month_index,
    month_reached,
)
from populace_dynamics.joined.two_laws import (  # noqa: E402
    WORK_HELD_FIXED,
    Reform,
    by_birth_group,
    compare_people,
    lower_increases,
)
from populace_dynamics.joined.yearly_table import (  # noqa: E402
    STAGE_1,
    TABLES,
    empty_rows,
    roster_from_2024,
)
from populace_dynamics.ss.params import SSAParameters  # noqa: E402
from populace_dynamics.track_b.gross_benefits import (  # noqa: E402
    widow_reduction_period_months,
)

HEADING = "INVENTED DATA, NOT A RESULT"
START = 2024
#: The kind of record behind a file amount of which nobody knows it.
UNKNOWN_KIND = "retirement"
#: 42 U.S.C. 423(a)(1): months paid after the one of a recovery.
MONTHS_PAID_AFTER_RECOVERY = 2
#: How far a place on a record may be from the file, in dollars a month.
TOLERANCE = 1
CHOICES = (
    f'unknown_kind="{UNKNOWN_KIND}", '
    f"months_paid_after_recovery={MONTHS_PAID_AFTER_RECOVERY}, "
    f"tolerance={TOLERANCE} dollar"
)
#: The second law: each increase from this December on is lower by so much.
POINTS, FIRST_LOWER = 1, 2025
#: The most of the paid weight that can be refused.
MOST_REFUSED = Fraction(1, 10)
#: Checked tables cost more time than the pricing, so groups share them. Each
#: group is still priced by itself.
_GROUPS_AT_A_TIME = 200

NOT_BUILT = """\
- No earnings test, no new disability awards, births, weddings, divorces,
  arrivals or departures.
- Insured status is a stand-in: each year with any pay brings four credits.
- Everybody goes on earning what they earned in 2024.
- Where nobody can name the record, the file's dollars go on.
- No payroll, no tax and no trust funds."""


# The lives


@dataclass(frozen=True)
class Figures:
    """What the projection from 2024 wants besides the start and the law.

    ``death_step`` comes with its figures bound. The other four steps are the
    projection's own unless somebody gives others.
    """

    tables: object
    di_rates: DIEntitlementRates
    death_step: Callable
    mark_deaths: Callable = mark_deaths
    marriage_step: Callable = marriage_step
    pay: Callable = pay
    new_widow: Callable = new_widow


@dataclass(frozen=True, eq=False)
class LivesRun:
    """The older book, each December's roster, and the book of lives."""

    start: InventedOpening
    projection: Projection
    rosters: Mapping[int, pd.DataFrame]
    book: Book


def run_lives(
    start: InventedOpening,
    law: SSAParameters,
    figures: Figures,
    *,
    seed: int,
    last: int,
) -> LivesRun:
    """The lives from the start to December of the year ``last``."""
    # The projection prints its steps and what it leaves out; main does that.
    with redirect_stdout(StringIO()):
        projection = run_from_2024(
            start.first_table,
            **vars(figures),
            params=law,
            seed=seed,
            last=last,
            links_dropped=start.links_dropped,
        )
    tables = projection.tables
    rosters = {
        year: roster_from_2024(table, start.facts)
        for year, table in tables.items()
    }
    book = EventBook()
    book.start(
        rosters[START],
        groups=STAGE_1,
        marriages=start.marriages,
        awards=start.awards,
        past_pay=start.past_pay,
        seed=seed,
    )
    for year in range(START + 1, last + 1):
        book.add_rows(events_from_2024(tables[year - 1], tables[year]))
        book.close_year(rosters[year])
    return LivesRun(start, projection, rosters, book.book())


# The money


@dataclass(frozen=True, eq=False)
class MoneyRun:
    """What one law pays on the lives.

    ``payments``, ``record_months``, ``rules_used`` and ``person_money`` are
    tables of ``joined/yearly_table.py``. ``book_digest`` is the hash of the
    book of lives that was paid.
    """

    reform: Reform
    payments: pd.DataFrame
    record_months: pd.DataFrame
    rules_used: pd.DataFrame
    person_money: pd.DataFrame
    book_digest: str


def open_money(
    lives: LivesRun,
    law: SSAParameters,
    increases: Mapping[int, object],
    tolerance: object,
) -> Opening:
    """Who is paid on whose record in December 2024, under today's law."""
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


def run_money(lives: LivesRun, opening: Opening, reform: Reform) -> MoneyRun:
    """Pay the lives under a law, one group of records after the other."""
    book, digest = lives.book, lives.book.digest()
    last, known = book.known_through // 12, Lives.of(book)
    weights = dict(
        zip(book.people["person_id"], book.people["weight"], strict=True)
    )
    of_group = record_groups(book).groupby("group_id")["person_id"]
    groups = [people.tolist() for _, people in of_group]
    found: dict[str, list[pd.DataFrame]] = {
        "payments": [],
        "record_months": [],
        "rules_used": [],
    }
    for first in range(0, len(groups), _GROUPS_AT_A_TIME):
        several = groups[first : first + _GROUPS_AT_A_TIME]
        for year in price_group(
            [person for group in several for person in group],
            known,
            opening,
            StandInRecords(known, reform.law),
            law_name=reform.name,
            law=reform.law,
            increases=reform.increases,
            months_paid_after_recovery=MONTHS_PAID_AFTER_RECOVERY,
            last=month_index(last, 11),
        ):
            found["payments"].append(payment_rows(year, weights))
            found["record_months"].append(year.record_months)
            found["rules_used"].append(year.rules_used)
    tables = {name: _joined(name, parts) for name, parts in found.items()}
    money = [
        _money(tables["payments"], book, year, reform.name)
        for year in range(START + 1, last + 1)
    ]
    if book.digest() != digest:
        raise JoinedRunError("BOOK_CHANGED", "the pricing changed the lives")
    return MoneyRun(
        reform=reform,
        **tables,
        person_money=pd.concat(money, ignore_index=True),
        book_digest=digest,
    )


def _money(
    payments: pd.DataFrame, book: Book, year: int, law: str
) -> pd.DataFrame:
    """The table ``person_money`` of a year."""
    listed = listed_people(book, year)
    if len(payments):
        return received(payments, listed, year, unknown_kind=UNKNOWN_KIND)
    # Without a payment nothing says which law it was, so ``received`` stops.
    cells = dict.fromkeys(TABLES["person_money"], 0)
    cells |= {"law": law, "person_id": listed["person_id"], "year": year}
    return pd.DataFrame(cells).astype(empty_rows("person_money").dtypes)


#: In which order the rows of a run stand, whoever was priced first.
_ORDER = {
    "payments": [
        *("benefit_month", "worker_id", "person_id", "record_kind"),
        "source",
    ],
    "record_months": ["benefit_month", "worker_id"],
    "rules_used": ["first_month", "rule", "person_id"],
}


def _joined(name: str, parts: list[pd.DataFrame]) -> pd.DataFrame:
    full = [part for part in parts if len(part)] or parts[:1]
    return (
        pd.concat(full, ignore_index=True)
        .sort_values(_ORDER[name], kind="stable", ignore_index=True)
        .astype(full[0].dtypes)
    )


# The checks


def check_run(
    lives: LivesRun,
    raw: Iterable[Drawn],
    today: MoneyRun,
    again: MoneyRun,
    lower: MoneyRun,
    compared: pd.DataFrame,
) -> pd.DataFrame:
    """Ten checks of a run, each with the two sides that it compares.

    ``raw`` are the people of the raw invented file. ``again`` is a second
    run under a copy of today's law, ``lower`` one with lower increases, and
    ``compared`` comes from :func:`compare_with_2024`. ``items`` is how much
    was compared, ``wrong`` how much of it doesn't hold.
    """
    found = {
        "same_start": (
            "the raw file",
            "the first table and the first roster",
            partial(_same_start, lives, raw),
        ),
        "people_add_up": (
            "the older book's people and weight, year by year",
            "the deaths in the book of lives",
            partial(_people_add_up, lives),
        ),
        "book_gives_back": (
            "the book of lives",
            "the rosters",
            partial(_book_gives_back, lives),
        ),
        "differences_have_amounts": (
            "the older book's amounts, or a reason's",
            "the new book's payments",
            partial(_differences_have_amounts, lives, compared),
        ),
        "amounts_change_with_events": (
            "the months in which an amount due changes",
            "the months of events in the book of lives",
            partial(_amounts_change_with_events, lives, today),
        ),
        "month_of_death": (
            "the months paid",
            "the deaths in the book of lives",
            partial(_month_of_death, lives.book, today),
        ),
        "two_sums": (
            "the payments, added up by year",
            "what each person received, times the weight",
            partial(_two_sums, lives.book, today),
        ),
        "same_law_twice": (
            "today's payments",
            "those of a second copy of today's law",
            partial(_same_law_twice, today, again),
        ),
        "lower_increases": (
            "the payments with lower increases",
            "today's payments, times the ratio of the increases",
            partial(_lower_increases, lives, today, lower),
        ),
        "refused_share": (
            "the weight of refused months",
            "a tenth of the weight of paid ones",
            partial(_refused_share, today),
        ),
    }
    lines = []
    for name, (one, other, check) in found.items():
        items, wrong, detail = check()
        lines.append(
            {
                "check": name,
                "one_side": one,
                "other_side": other,
                "items": items,
                "wrong": wrong,
                "passed": wrong == 0,
                "detail": detail,
            }
        )
    return pd.DataFrame(lines)


#: How many things were compared, how many don't hold, and what they are.
_Found = tuple[int, int, str]


def _same_start(lives: LivesRun, raw: Iterable[Drawn]) -> _Found:
    names = ["sex", "birth_year", "weight", "household_id", "spouse_person_id"]
    ours = {
        p.number: (p.sex, p.birth_year, p.weight, p.home, p.partner)
        for p in raw
    }
    wrong, items = {}, len(ours)
    for what, table in (
        ("first table", lives.start.first_table),
        ("first roster", lives.rosters[START]),
    ):
        theirs = {
            row[0]: (*row[1:5], None if pd.isna(row[5]) else int(row[5]))
            for row in table[["person_id", *names]].itertuples(
                index=False, name=None
            )
        }
        wrong[f"people of the {what}"] = len(ours.keys() ^ theirs.keys())
        for place, name in enumerate(names):
            wrong[f"{name} of the {what}"] = sum(
                ours[one][place] != theirs[one][place]
                for one in ours.keys() & theirs.keys()
            )
    return items, sum(wrong.values()), _listed(wrong)


def _listed(counts: Mapping[str, int]) -> str:
    return "; ".join(f"{what}: {n}" for what, n in counts.items() if n)


def _exact_sum(weights: Iterable[float]) -> Fraction:
    return sum(map(exact_weight, weights), Fraction())


def _people_add_up(lives: LivesRun) -> _Found:
    people, wrong = lives.book.people, {}
    tables = lives.projection.tables
    for year in range(START + 1, max(tables) + 1):
        before, after = tables[year - 1], tables[year]
        dead = people[people["death_month"] // 12 == year]
        left_alive = {*before["person_id"]} - {*dead["person_id"]}
        wrong[f"people of {year}"] = len(left_alive ^ {*after["person_id"]})
        left = _exact_sum(before["weight"]) - _exact_sum(dead["weight"])
        wrong[f"weight of {year}"] = int(left != _exact_sum(after["weight"]))
    return 2 * (len(tables) - 1), sum(wrong.values()), _listed(wrong)


def _book_gives_back(lives: LivesRun) -> _Found:
    items = sum(map(len, lives.rosters.values()))
    try:
        return gives_back(lives.book, lives.rosters), 0, ""
    except JoinedRunError as error:
        return items, 1, str(error)


def _differences_have_amounts(
    lives: LivesRun, compared: pd.DataFrame
) -> _Found:
    deaths = lives.book.people[["person_id", "death_month"]]
    wanted = set()
    for year, table in lives.projection.tables.items():
        if year > START:
            dead = deaths[deaths["death_month"] == month_index(year, 12)]
            for ids in (table["person_id"], dead["person_id"]):
                wanted |= {(year, one) for one in ids}
    there = list(zip(compared["year"], compared["person_id"], strict=True))
    lost = len(wanted ^ set(there)) + len(there) - len(set(there))
    unexplained = int(compared["status"].eq("unexplained").sum())
    try:
        require_amounts(compared)
        detail = ""
    except JoinedRunError as error:
        detail = str(error)
    if lost:
        detail = f"{lost} people left out or too many. {detail}".strip()
    return len(wanted), lost + unexplained, detail


def _families(lives: LivesRun) -> dict[int, int]:
    """Everybody's family: spouses, former ones, parents and children.

    The book doesn't know every parent, so the child that somebody is paid
    for the care of comes from the first table.
    """
    book, first = lives.book, lives.start.first_table
    family = {one: one for one in book.people["person_id"].tolist()}

    def of(one: int) -> int:
        while family[one] != one:
            family[one] = family[family[one]]
            one = family[one]
        return one

    pairs = [
        *zip(
            *(book.marriages[n] for n in ("person_id", "spouse_person_id")),
            strict=True,
        )
    ]
    for table, name in (
        (book.people, "parent_person_id"),
        (book.people, "second_parent_person_id"),
        (first[first["family_role"] == "carer"], "care_child_person_id"),
    ):
        known = table.dropna(subset=[name])
        pairs += zip(known["person_id"], known[name], strict=True)
    for one, other in pairs:
        family[of(int(one))] = of(int(other))
    return {one: of(one) for one in family}


def _event_months(book: Book, law: SSAParameters) -> Iterator[tuple[int, int]]:
    """A person and a month in which that life can change an amount."""
    for row in book.marriages.itertuples(index=False):
        yield row.person_id, row.start_month
        if not pd.isna(row.end_month):
            yield row.person_id, row.end_month
    for row in book.disability_periods.itertuples(index=False):
        yield row.person_id, row.award_month
        if not pd.isna(row.end_month):
            # The first month without the benefit.
            last = row.end_month + MONTHS_PAID_AFTER_RECOVERY
            yield row.person_id, last + 1
    alone = book.events[book.events["kind"] == "partner_death"]
    yield from zip(alone["person_id"], alone["month"], strict=True)
    for row in book.people.itertuples(index=False):
        one = row.person_id
        birth = date(row.birth_year, row.birth_month, row.birth_day)
        born, at_62 = month_reached(birth, 0), first_full_month(birth, 744)
        full = born + law.fra_months(born // 12)
        yield from ((one, born + 12 * age) for age in (0, 16, 18, 60, 62))
        yield from ((one, month) for month in (at_62, full))
        yield one, born + 720 + widow_reduction_period_months(birth)
        if not pd.isna(row.death_month):
            yield one, row.death_month
        if row.claim_plan == "drawn":
            claim = max(at_62, month_reached(birth, row.claim_age_months))
            yield one, claim
            if claim > full:
                # The credits of a late claim's own year count from January.
                yield one, 12 * (claim // 12 + 1)


def _amounts_change_with_events(lives: LivesRun, today: MoneyRun) -> _Found:
    family = _families(lives)
    allowed = {
        (family[one], int(month))
        for one, month in _event_months(lives.book, today.reform.law)
    }
    rows = today.payments.assign(refused=today.payments["reason"].notna())
    rows["family"] = rows["person_id"].map(family)
    names = ["due_dimes", "refused", "person_id", "worker_id"]
    names += ["record_kind", "source", "family"]
    months = sorted(rows["benefit_month"].unique())
    last: dict[tuple, int | None] = {}
    items = wrong = 0
    by_month = dict(list(rows.groupby("benefit_month")))
    for month in months:
        part = by_month[month]
        now = {
            (one, None if pd.isna(worker) else int(worker), *key): (
                None if refused else int(due)
            )
            for due, refused, one, worker, *key in part[names].itertuples(
                index=False, name=None
            )
        }
        if month != months[0]:
            for key in now.keys() | last.keys():
                before, after = last.get(key, 0), now.get(key, 0)
                if before is None or after is None:
                    continue
                items += 1
                if before != after and month % 12 != 11:
                    wrong += (key[-1], int(month)) not in allowed
        last = now
    return items, wrong, f"{wrong} change(s) without an event" * (wrong > 0)


def _month_of_death(book: Book, today: MoneyRun) -> _Found:
    deaths = book.people.set_index("person_id")["death_month"]
    rows = today.payments
    late = rows["benefit_month"] >= rows["person_id"].map(deaths)
    wrong = int(late.fillna(False).sum())
    return len(rows), wrong, f"{wrong} month(s) paid to the dead" * (wrong > 0)


def _two_sums(book: Book, today: MoneyRun) -> _Found:
    rows, money = today.payments, today.person_money
    weights = book.people.set_index("person_id")["weight"]
    refused = rows[rows["reason"].notna()]
    refused = set(zip(refused["person_id"], refused["paid_year"], strict=True))
    of_rows = zip(rows["person_id"], rows["paid_year"], strict=True)
    known = rows[[pair not in refused for pair in of_rows]]
    by_year = add_up(known, ["paid_year"], unknown_kind=UNKNOWN_KIND)
    one = dict(zip(by_year["paid_year"], by_year["cents"], strict=True))
    parts = [
        n for n, kind in TABLES["person_money"].items() if kind == "Int64"
    ]
    answered = money[money["refused_months"] == 0]
    dollars = answered[parts].sum(axis=1)
    wrong = {}
    for year, part in answered.groupby("year"):
        other = sum(
            (
                exact_weight(weights[person]) * 100 * int(each)
                for person, each in zip(
                    part["person_id"], dollars[part.index], strict=True
                )
            ),
            Fraction(),
        )
        wrong[f"dollars of {year}"] = int(one.get(year, 0) != other)
    lost = len(one.keys() - set(money["year"]))
    wrong["years that nobody received"] = lost
    return len(wrong) - 1, sum(wrong.values()), _listed(wrong)


def _as_bytes(table: pd.DataFrame) -> list[bytes]:
    text = table.drop(columns="law").to_csv(index=False)
    return [str(table.dtypes.to_dict()).encode(), *text.encode().split(b"\n")]


def _same_law_twice(today: MoneyRun, again: MoneyRun) -> _Found:
    if today.reform.name == again.reform.name:
        return 0, 1, "both runs carry one name"
    one, other = _as_bytes(today.payments), _as_bytes(again.payments)
    wrong = sum(a != b for a, b in zip(one, other, strict=False))
    wrong += abs(len(one) - len(other))
    return len(today.payments), wrong, f"{wrong} other row(s)" * (wrong > 0)


def _eligible(lives: LivesRun) -> dict[int, int]:
    """The year from which on each person's full benefit is raised.

    Whoever the file pays was eligible by 2024. Everybody else is with 62, or
    with an earlier death, 42 U.S.C. 415(a)(3)(B).
    """
    first = lives.start.first_table
    own = first["monthly_retirement"] + first["monthly_disability"] > 0
    found = dict.fromkeys(first.loc[own, "person_id"], START)
    for row in lives.book.people.itertuples(index=False):
        birth = date(row.birth_year, row.birth_month, row.birth_day)
        year = month_reached(birth, 0) // 12 + 62
        if not pd.isna(row.death_month):
            year = min(year, row.death_month // 12)
        found.setdefault(row.person_id, year)
    return found


def _lower_increases(
    lives: LivesRun, today: MoneyRun, lower: MoneyRun
) -> _Found:
    """The first year with another increase, row by row.

    If every full benefit behind a row dates from before that increase, the
    lower amount is today's times the ratio, less than 60 cents off. If none
    does, both are equal. Rows with one of each are counted. Earlier rows
    are equal, and both laws have the same rows in every year.
    """
    keys = ["benefit_month", "worker_id", "person_id", "source"]
    both = today.payments.merge(
        lower.payments,
        on=[*keys, "record_kind"],
        how="outer",
        suffixes=("", "_lower"),
        indicator="side",
    )
    wrong = {"rows under one law alone": int((both["side"] != "both").sum())}
    both = both[both["side"] == "both"]
    refused, no = both["reason"].notna(), both["reason_lower"].notna()
    wrong["rows that one law refuses"] = int((refused != no).sum())
    both = both[~refused & ~no]
    differ = [
        year
        for year, each in today.reform.increases.items()
        if lower.reform.increases[year] != each
    ]
    if not differ:
        return len(both), 1, "no increase is another one"
    year = min(differ)
    ratio = (100 + lower.reform.increases[year]) / (
        100 + today.reform.increases[year]
    )
    months, first = both["benefit_month"], month_index(year, 12)
    due, less = both["due_dimes"], both["due_dimes_lower"]
    wrong["earlier rows that differ"] = int(
        ((months < first) & (due != less)).sum()
    )

    eligible = _eligible(lives)
    rows = both[(months >= first) & (months < first + 12)]
    own = today.payments
    own = own[(own["worker_id"] == own["person_id"]).fillna(False)]
    has_own = set(zip(own["person_id"], own["benefit_month"], strict=True))
    counts = {"raised": 0, "not raised": 0, "one of each": 0}
    off = 0
    for row in rows.itertuples(index=False):
        behind = set()
        if row.source == "file":
            behind.add(START)
        else:
            behind.add(eligible[int(row.worker_id)])
        if (row.person_id, row.benefit_month) in has_own:
            behind.add(eligible[row.person_id])
        old = {each <= year for each in behind}
        now, then = int(row.due_dimes_lower), int(row.due_dimes)
        if len(old) == 2:
            counts["one of each"] += 1
        elif old == {True}:
            counts["raised"] += 1
            off += abs(now - then * ratio) >= 6
        else:
            counts["not raised"] += 1
            off += now != then
    wrong[f"rows of {year + 1} that are off"] = off
    found = ", ".join(f"{what}: {n}" for what, n in counts.items())
    bad = _listed(wrong)
    detail = f"{bad} ({found})" if bad else found
    return len(both), sum(wrong.values()), detail


def _refused_share(today: MoneyRun) -> _Found:
    rows = today.payments
    refused = rows["reason"].notna()
    no = _exact_sum(rows.loc[refused, "weight"])
    paid = _exact_sum(rows.loc[~refused, "weight"])
    share = no / paid if paid else Fraction(int(no > 0))
    return (
        len(rows),
        int(share > MOST_REFUSED),
        f"{float(share):.2%} of the paid weight",
    )


# What the program prints


def refused_months(today: MoneyRun) -> pd.DataFrame:
    """Refused rows by reason: how many, of how many people, their weight."""
    rows = today.payments[today.payments["reason"].notna()]
    return (
        rows.groupby("reason")
        .agg(
            rows=("person_id", "size"),
            people=("person_id", "nunique"),
            weight=("weight", "sum"),
        )
        .reset_index()
    )


def file_share(today: MoneyRun) -> pd.DataFrame:
    """Weighted dollars by year, those of the file, and the refused months."""
    rows = add_up(
        today.payments, ["paid_year", "source"], unknown_kind=UNKNOWN_KIND
    )
    lines = []
    for year, part in rows.groupby("paid_year"):
        cents = {
            source: each or Fraction()
            for source, each in zip(part["source"], part["cents"], strict=True)
        }
        total, of_file = sum(cents.values()), cents.get("file", Fraction())
        lines.append(
            {
                "paid_year": year,
                "dollars": float(total / 100),
                "of_the_file": float(of_file / 100),
                "file_percent": float(100 * of_file / total) if total else 0.0,
                "refused_rows": int(part["refused_rows"].sum()),
                "refused_weight": float(sum(part["refused_weight"])),
            }
        )
    return pd.DataFrame(lines)


def differences(compared: pd.DataFrame) -> pd.DataFrame:
    """The comparison of the two books by status and reason.

    ``difference`` is the new book's weighted dollars a month less the older
    book's, over the rows that both have.
    """
    cells = compared.assign(
        difference=(
            compared["paid"].astype("float64")
            - compared["amount_2024"].astype("float64")
        )
        * compared["weight"]
    )
    return (
        cells.groupby(["status", "reason"])
        .agg(
            rows=("person_id", "size"),
            weight=("weight", "sum"),
            difference=("difference", "sum"),
        )
        .reset_index()
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=HEADING)
    parser.add_argument("--households", type=int, default=2000)
    parser.add_argument("--seed", type=int, default=1)
    # The second law first pays less in 2026, and the figures end with 2027.
    parser.add_argument("--last", type=int, default=2027, choices=(2026, 2027))
    parser.add_argument("--out", type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run it all and print it; 1 if a check failed, else 0."""
    args = _parser().parse_args(argv)
    law = families.todays_law()
    tables, rates = YearlyTables.published(law), load_di_entitlement_rates()
    start = invented_opening(
        args.households, args.seed, law, plans_through=args.last
    )
    raw = drawn_people(
        draw_invented_frame(n_households=args.households, seed=args.seed),
        args.seed,
    )
    figures = Figures(
        tables=tables,
        di_rates=rates,
        death_step=partial(death_step, tables=tables, rates=rates),
    )
    lives = run_lives(start, law, figures, seed=args.seed, last=args.last)
    known = families.increases(args.last) | {
        year: tables.increase(year) for year in range(START, args.last)
    }
    percents = december_percents(known, min(known), args.last - 1)
    today = Reform("today", law, percents)
    opening = open_money(lives, law, percents, TOLERANCE)
    less = lower_increases(
        today, "lower_increases", points=POINTS, first=FIRST_LOWER
    )
    paid, again, lower = (
        run_money(lives, opening, reform)
        for reform in (today, Reform("today_again", law, percents), less)
    )
    compared = compare_with_2024(lives, opening, paid)
    checks = check_run(lives, raw, paid, again, lower, compared)
    people = compare_people(paid, lower, lives.book)

    rules = paid.rules_used.groupby("rule")["person_id"].nunique()
    lost = compared[compared["status"] == "unexplained"]
    prints = {
        "left_out_of_the_start": ("What the start leaves out", start.left_out),
        "left_out_from_2024": (
            "The lines with (c) of the projection from 2024",
            lives.projection.left_out,
        ),
        "rules_used": (
            "Rules of the new book, and how many people they touched",
            rules.rename("people").reset_index(),
        ),
        "refused_months": ("Refused months by reason", refused_months(paid)),
        "yearly_dollars": (
            "Dollars paid in a year, the file's among them",
            file_share(paid),
        ),
        "differences": (
            "The older book against the new one, each November",
            differences(compared),
        ),
        "unexplained": ("Differences that no reason explains", lost),
        "birth_groups": (
            f"Today's law against {POINTS} point less a year from December "
            f"{FIRST_LOWER} on; {WORK_HELD_FIXED}",
            by_birth_group(people, lives.book),
        ),
        "one_law_alone": (
            f"Years that only one law answers; {WORK_HELD_FIXED}",
            people.only_one,
        ),
        "checks": ("The checks", checks),
    }
    print(HEADING, end="\n\n")
    print("What the projection from 2024 leaves out:", LEFT_OUT, sep="\n")
    print("\nWhat this run leaves out:", NOT_BUILT, sep="\n")
    for title, table in prints.values():
        print(f"\n{title}\n[{CHOICES}]")
        text = table.to_string(index=False, float_format="{:,.2f}".format)
        print(text if len(table) else "none")
    if args.out:
        write_tables({name: t for name, (_, t) in prints.items()}, args.out)
    failed = checks.loc[~checks["passed"], "check"].tolist()
    print(
        "\nFailed: " + ", ".join(failed) if failed else "\nAll checks passed"
    )
    return int(bool(failed))


def write_tables(tables: Mapping[str, pd.DataFrame], folder: Path) -> None:
    """Each table as a CSV file below a line with the heading and one with
    the choices."""
    folder.mkdir(parents=True, exist_ok=True)
    for name, table in tables.items():
        text = f"{HEADING}\n{CHOICES}\n{table.to_csv(index=False)}"
        (folder / f"{name}.csv").write_text(text, encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
