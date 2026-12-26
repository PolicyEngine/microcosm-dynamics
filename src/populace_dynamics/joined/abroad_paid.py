"""The benefits of people who left the country: the list of them.

A departure stops :func:`~.price_group.price_group`. Here everybody is priced
as if they had stayed, and what falls due after a departure is taken out and
listed: who left, since when, and how many dollars. Nobody is paid abroad
yet. Who may be, and for how long, 42 U.S.C. 402(t) says by citizenship and
quarters, which aren't built.

A run goes this way. :func:`as_if_here` gives the book for ``price_group``
alone, and :class:`RecordsAbroad` stands before the object that gives the
later records. :func:`split_abroad` then parts the payments. ``here`` and its
``record_months`` go on to the families and the people, and
:func:`abroad_years` is what the funds' cost is too low by, as far as the
amounts are known.

The rules have names:

* :data:`HERE_UNTIL_THE_MONTH_OF_LEAVING`: a benefit is paid in the next
  month. What is paid by the month of leaving is paid here. So the benefit
  for the month of leaving is due, but abroad. Each row goes by the person
  who is paid, and not by the worker.
* :data:`NO_NEW_PAY_FROM_THE_YEAR_OF_LEAVING`: from that year on nobody knows
  the pay, and the record stays as it is.
* :data:`CLAIM_AFTER_LEAVING`: a record that would start after the departure
  is refused, so its months count as refused ones. ``price_group`` can refuse
  a spouse's record with it, also that of somebody at home. Those rows are in
  ``here``, with this reason.
* :data:`NOTHING_HAPPENS_ABROAD`: the book has no death, wedding, award or
  recovery of somebody abroad. So the dollars are what would be paid to
  people who live on. The tables about them name this rule in ``attrs``.

A month is 12 x year + month - 1.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from fractions import Fraction

import numpy as np
import pandas as pd

from populace_dynamics.joined.lives_book import Book, _cells
from populace_dynamics.joined.payments import (
    _checked,
    add_up,
    listed_people,
)
from populace_dynamics.joined.price_group import NewRecords
from populace_dynamics.joined.run_calendar import (
    JoinedRunError,
    exact_weight,
    month_index,
    plain_int,
)
from populace_dynamics.joined.yearly_table import (
    _bad_words,
    _check_columns,
    _refuse,
    check_rows,
)

__all__ = [
    "CLAIM_AFTER_LEAVING",
    "HERE_UNTIL_THE_MONTH_OF_LEAVING",
    "NOTHING_HAPPENS_ABROAD",
    "NO_NEW_PAY_FROM_THE_YEAR_OF_LEAVING",
    "RecordsAbroad",
    "Split",
    "abroad_list",
    "abroad_years",
    "as_if_here",
    "counts",
    "split_abroad",
]

#: A benefit paid by the month of leaving is paid here, a later one abroad.
HERE_UNTIL_THE_MONTH_OF_LEAVING = "here_until_the_month_of_leaving"
#: From the year of leaving on no pay is asked about.
NO_NEW_PAY_FROM_THE_YEAR_OF_LEAVING = "no_new_pay_from_the_year_of_leaving"
#: No death, wedding, award or recovery abroad is known.
NOTHING_HAPPENS_ABROAD = "nothing_happens_abroad"
#: The rule and the reason of a record that would start abroad.
CLAIM_AFTER_LEAVING = "claim_after_leaving"

_NOT_INSURED = "not_insured"
_RULES = [HERE_UNTIL_THE_MONTH_OF_LEAVING, NOTHING_HAPPENS_ABROAD]
_TOUCHED = {"rule": "text", "person_id": "int64"}
_RECORD_MONTH = ["law", "worker_id", "benefit_month"]
_FUND_YEAR = ["law", "paid_year", "fund"]


# Before the prices


def as_if_here(book: Book) -> Book:
    """The same book, in which nobody leaves. It's for ``price_group`` alone.

    A book that knows the death of somebody who left is refused. His marriage
    has ended there, but he would go on as a worker who lives, and his widow
    as a divorced wife.
    """
    dead = _dead_abroad(book)
    if dead:
        raise JoinedRunError(
            "DEATH_ABROAD_NOT_BUILT",
            f"the book has a death after the departure of {dead} people",
        )
    nobody = pd.Series(pd.NA, index=book.people.index, dtype="Int64")
    return replace(book, people=book.people.assign(departure_month=nobody))


def _dead_abroad(book: Book) -> int:
    """How many people who left died later, by their row or a marriage."""
    names = ("person_id", "departure_month", "death_month")
    left, died = {}, {}
    for person, departure, death in _cells(book.people, names):
        left[person], died[person] = departure, death
    dead = {p for p in left if None not in (left[p], died[p])}
    names = ("person_id", "spouse_person_id", "end_month", "ended")
    for one, other, end, ended in _cells(book.marriages, names):
        if (
            ended == "death"
            and left.get(one) is not None
            and left[one] <= end
            and end not in (died[one], died.get(other))
        ):
            dead.add(one)
    return len(dead)


class RecordsAbroad:
    """Later records for a run with departures.

    It stands between ``price_group`` and ``new_records``, the object that
    gives the records of later claims, awards and deaths. A method that isn't
    there in ``new_records`` isn't here either.

    Whether somebody is insured is asked as of the month of leaving: a later
    month becomes that one. An object that also looks for quarters after the
    month asked about needs a method ``up_to(month)`` that gives the object
    without anything later. If it has none, its answer holds, and a claim that
    depends on years abroad stays refused.
    """

    def __init__(self, new_records: NewRecords, book: Book):
        self._ask = new_records
        self._departures = _departures(book)
        self._touched: set[tuple[str, int]] = set()
        # price_group looks whether these are there.
        if getattr(new_records, "if_claimed", None) is not None:
            self.if_claimed = self._if_claimed
        if getattr(new_records, "at_death", None) is not None:
            self.at_death = new_records.at_death

    def new(self, person_id: int, event: str, month: int) -> dict | str:
        """The record after an event, or ``claim_after_leaving``."""
        return self._answer(
            person_id, month, lambda ask, now: ask.new(person_id, event, now)
        )

    def _if_claimed(self, person_id: int, month: int) -> dict | str:
        return self._answer(
            person_id, month, lambda ask, now: ask.if_claimed(person_id, now)
        )

    def _answer(
        self,
        person_id: int,
        month: int,
        question: Callable[[NewRecords, int], dict | str],
    ) -> dict | str:
        left, month = self._left(person_id), plain_int(month, "month")
        if left is None:
            return question(self._ask, month)
        up_to = getattr(self._ask, "up_to", None)
        ask = self._ask if up_to is None else up_to(left)
        found = question(ask, min(month, left))
        if not isinstance(found, (str, Mapping)) or not found:
            return found  # price_group refuses what is no answer.
        if isinstance(found, str) and found == _NOT_INSURED:
            return found
        # Asked early, an object can name a claim's own later month, too. So a
        # later first month says nothing about the quarters here.
        if month > left:
            self._touched.add((CLAIM_AFTER_LEAVING, person_id))
            return CLAIM_AFTER_LEAVING
        if isinstance(found, Mapping) and _starts_after(found, left):
            return _NOT_INSURED
        return found

    def january(self, row: dict, year: int) -> dict | str:
        """The row from January of ``year`` + 1 on.

        From the year of leaving on it stays as it is, and nobody is asked.
        """
        worker, year = row["worker_id"], plain_int(year, "year")
        left = self._left(worker)
        if left is None or year < left // 12:
            return self._ask.january(row, year)
        self._touched.add((NO_NEW_PAY_FROM_THE_YEAR_OF_LEAVING, worker))
        return row

    def touched(self) -> pd.DataFrame:
        """The people whom each of the two rules has touched, once each.

        A run in parts puts these tables together before :func:`counts`.
        """
        rows = sorted(self._touched)
        return pd.DataFrame(
            {
                "rule": pd.Series([r for r, _ in rows], dtype="object"),
                "person_id": pd.Series([p for _, p in rows], dtype="int64"),
            }
        )

    def _left(self, person_id: int) -> int | None:
        person_id = plain_int(person_id, "person id")
        if person_id not in self._departures:
            raise JoinedRunError(
                "UNKNOWN_PERSON", "1 record of 1 person outside the book"
            )
        return self._departures[person_id]


def _starts_after(row: Mapping, month: int) -> bool:
    """Whether a record's first month, its 40th quarter, comes too late."""
    first = row.get("first_month")
    return isinstance(first, (int, np.integer)) and first > month


def _departures(book: Book) -> dict[int, int | None]:
    return dict(_cells(book.people, ("person_id", "departure_month")))


def counts(touched: pd.DataFrame, book: Book) -> pd.DataFrame:
    """How many people each rule has touched, and their exact weight.

    A person counts once for each rule, also if two parts of a run name them.
    """
    _check_columns(touched, _TOUCHED)
    _refuse(_bad_words(touched, _TOUCHED, {}))
    _find(touched["person_id"], book)
    weights = dict(_cells(book.people, ("person_id", "weight")))
    found: dict[str, list[Fraction]] = {}
    for rule, person in sorted(set(_cells(touched, _TOUCHED))):
        found.setdefault(rule, []).append(exact_weight(weights[person]))
    return pd.DataFrame(
        {
            "rule": pd.Series(list(found), dtype="object"),
            "people": pd.Series([*map(len, found.values())], dtype="int64"),
            "weight": pd.Series(
                [sum(held, Fraction()) for held in found.values()],
                dtype="object",
            ),
        }
    )


# After the prices


@dataclass(frozen=True, eq=False)
class Split:
    """The payments in two parts, both in the form of ``payments``.

    ``record_months`` counts the people of ``here`` alone.
    """

    here: pd.DataFrame
    record_months: pd.DataFrame
    abroad: pd.DataFrame


def split_abroad(
    payments: pd.DataFrame, record_months: pd.DataFrame, book: Book
) -> Split:
    """Part the payments by where each person lives when they're paid.

    ``book`` is the run's own, with the departures. The rows keep their order.
    Months of a record on which nobody is left stay, with 0 people and their
    reason.
    """
    payments = _checked(payments)
    check_rows("record_months", record_months)
    _find(record_months["worker_id"], book)
    gone = _is_abroad(payments, book)
    _stop("ABROAD_ALREADY", ~payments["lives_here"], payments["person_id"])
    abroad = payments[gone].reset_index(drop=True)
    abroad["lives_here"] = np.zeros(len(abroad), dtype=bool)
    abroad.attrs["rules"] = list(_RULES)
    split = Split(
        here=payments[~gone].reset_index(drop=True),
        record_months=_fewer_people(record_months, abroad),
        abroad=abroad,
    )
    _check_nothing_lost(payments, split)
    return split


def _find(people: pd.Series, book: Book) -> None:
    """Refuse the rows of somebody who isn't in the book."""
    unknown = people.notna() & ~people.isin(book.people["person_id"])
    _stop("UNKNOWN_PERSON", unknown, people)


def _stop(code: str, wrong: pd.Series, people: pd.Series) -> None:
    """Refuse wrong rows and say how many there are, and of how many people."""
    if wrong.any():
        raise JoinedRunError(
            code,
            f"{int(wrong.sum())} row(s) of {people[wrong].nunique()} people",
        )


def _is_abroad(payments: pd.DataFrame, book: Book) -> pd.Series:
    """Which rows are paid after the month in which their person leaves."""
    people = payments["person_id"]
    _find(people, book)
    _find(payments["worker_id"], book)
    weights = people.map(book.people.set_index("person_id")["weight"])
    _stop("TWO_WEIGHTS", weights != payments["weight"], people)
    later = payments["benefit_month"] + 1 > _left(people, book)
    return later.fillna(False).astype("bool")


def _left(people: pd.Series, book: Book) -> pd.Series:
    """The month in which each row's person leaves, or a missing cell."""
    months = book.people.set_index("person_id")["departure_month"]
    return people.map(months).astype("Int64")


def _fewer_people(
    record_months: pd.DataFrame, abroad: pd.DataFrame
) -> pd.DataFrame:
    """The records' months without the people abroad.

    They count the rows by the rules with a known worker, and no others.
    """
    rows = abroad[
        (abroad["source"] == "rules") & abroad["worker_id"].notna()
    ].astype({"worker_id": "int64"})
    gone = rows.groupby(_RECORD_MONTH).size().rename("gone").reset_index()
    both = record_months.merge(gone, how="outer", on=_RECORD_MONTH)
    # A month that isn't there has nobody.
    _stop(
        "PEOPLE_DISAGREE",
        both["gone"].fillna(0) > both["people"].fillna(0),
        both["worker_id"],
    )
    both = record_months.merge(gone, how="left", on=_RECORD_MONTH)
    out = record_months.reset_index(drop=True)
    left = out["people"] - both["gone"].fillna(0).astype("int64")
    return out.assign(people=left)


def _check_nothing_lost(payments: pd.DataFrame, split: Split) -> None:
    """The rows, the refused ones and the cents of each law and paid year."""
    held = pd.concat([split.here, split.abroad], ignore_index=True)
    before, after = (
        add_up(rows, _FUND_YEAR[:2], unknown_kind="retirement")
        for rows in (payments, held)
    )
    if not before.equals(after):
        raise JoinedRunError(
            "ROWS_LOST",
            f"{len(payments)} row(s) of {payments['person_id'].nunique()} "
            f"people became {len(held)} of {held['person_id'].nunique()}, or "
            "their cents changed",
        )


# What is paid abroad


def abroad_years(abroad: pd.DataFrame, *, unknown_kind: str) -> pd.DataFrame:
    """What each fund's cost is too low by, for each law and paid year.

    That's the answered rows abroad. What a refused row would have paid isn't
    in it, whether the row is abroad or here.

    ``people`` and ``weight`` count each person with a row once, also if it's
    refused or has $0. ``cents``, ``refused_rows`` and ``refused_weight`` are
    those of :func:`~.payments.add_up`, so ``cents`` is None if no row was
    answered. The dollars go by :data:`NOTHING_HAPPENS_ABROAD`.
    """
    abroad = _checked(abroad)
    _stop("NOT_ABROAD", abroad["lives_here"], abroad["person_id"])
    kind = {"unknown_kind": unknown_kind}
    sums = add_up(abroad, _FUND_YEAR, **kind)
    each = add_up(abroad, [*_FUND_YEAR, "person_id", "weight"], **kind)
    found: dict[tuple, list[Fraction]] = {}
    for *cell, weight in _cells(each, [*_FUND_YEAR, "weight"]):
        found.setdefault(tuple(cell), []).append(exact_weight(weight))
    held = [found[cell] for cell in _cells(sums, _FUND_YEAR)]
    out = sums.drop(columns="rows")
    out.insert(3, "people", pd.Series([*map(len, held)], dtype="int64"))
    weights = [sum(weights, Fraction()) for weights in held]
    out.insert(4, "weight", pd.Series(weights, dtype="object"))
    out.attrs["rules"] = list(_RULES)
    return out


def abroad_list(
    book: Book, year: int, abroad: pd.DataFrame, *, here: pd.DataFrame
) -> pd.DataFrame:
    """Everybody who left by December of the year, paid or not.

    * ``months_abroad`` are whole calendar months up to that December.
    * ``state`` is "paid" with an answered amount above $0 in this paid year,
      "refused" without one but with a refused row, and else "nothing".
    * ``dollars`` are the whole dollars of this paid year, and missing for
      "refused". Who is "paid" can have refused rows too.
    * ``new_rights`` counts the pairs of a worker and a kind of record with a
      row in this paid year and none for the month before the departure. That
      month is paid here, so the list needs ``here`` of the same split.

    The payments don't say up to which month they were worked out. In a year
    beyond that everybody has "nothing". The dollars go by
    :data:`NOTHING_HAPPENS_ABROAD`, and the ages too.
    """
    listed_people(book, year)  # It refuses a year outside the book.
    december, year = month_index(year, 12), plain_int(year)
    abroad, here = _checked(abroad), _checked(here)
    names = ["law", "person_id"]
    both = pd.concat([abroad[names], here[names]])
    if both["law"].nunique() > 1:
        raise JoinedRunError(
            "TWO_LAWS",
            f"{len(both)} row(s) of {both['person_id'].nunique()} people are "
            f"under {both['law'].nunique()} laws",
        )
    _stop(
        "NOT_ABROAD",
        ~_is_abroad(abroad, book) | abroad["lives_here"],
        abroad["person_id"],
    )
    _stop(
        "ABROAD_ALREADY",
        _is_abroad(here, book) | ~here["lives_here"],
        here["person_id"],
    )
    gone = (book.people["departure_month"] <= december).fillna(False)
    people = book.people[gone.astype("bool")]
    people = people.sort_values("person_id").reset_index(drop=True)
    ids, left = people["person_id"], people["departure_month"].astype("int64")
    rows = abroad[abroad["paid_year"] == year]
    cents = rows.groupby("person_id")["paid_cents"].sum()
    dollars = ids.map(cents).astype("Int64").fillna(0) // 100
    paid = (dollars > 0).astype("bool")
    refused = ids.isin(rows.loc[rows["reason"].notna(), "person_id"]) & ~paid
    last_here = here["benefit_month"] == _left(here["person_id"], book) - 1
    old = _rights(here[last_here.fillna(False).astype("bool")])
    new = pd.Series(
        [person for person, *_ in _rights(rows) - old], dtype="int64"
    ).value_counts()
    out = pd.DataFrame(
        {
            "person_id": ids,
            "departure_month": left,
            "months_abroad": december - left,
            "weight": people["weight"],
            "age": year - people["birth_year"],
            "state": pd.Series(
                np.select([paid, refused], ["paid", "refused"], "nothing"),
                dtype="object",
            ),
            "dollars": dollars.mask(refused),
            "new_rights": ids.map(new).fillna(0).astype("int64"),
            "claim_plan": people["claim_plan"].astype("object"),
        }
    )
    out.attrs["rules"] = list(_RULES)
    return out


def _rights(rows: pd.DataFrame) -> set[tuple]:
    """Who is on whose record of which kind; None is an unknown worker."""
    return set(_cells(rows, ("person_id", "worker_id", "record_kind")))
