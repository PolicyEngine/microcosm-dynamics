"""One row for each payment, and every sum from there.

:func:`payment_rows` turns what a group is due into payments. There, and only
there, the weight of the person who is paid comes in and an amount is rounded
down to a whole dollar. What a fund pays, what a person receives and what is
refused are sums over these rows.

* A month's benefit is paid in the next month, so December's counts in the
  next year.
* Whoever dies in a year was paid in it, so :func:`listed_people` holds the
  dead of the year too.
* A month that the rules refuse isn't a month with $0: its amount is missing,
  and so is a sum of refused rows only.
* The fund goes by the worker's record, not by who is paid. Nobody knows the
  kind of record behind some file amounts. ``unknown_kind`` says which one to
  take, and has no default.

Not here: the earnings test, tax, payments abroad and the Medicare premium.
Until people move abroad, ``lives_here`` is true for everybody.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import replace
from fractions import Fraction

import numpy as np
import pandas as pd

from populace_dynamics.joined.lives_book import Book
from populace_dynamics.joined.price_group import GroupYear
from populace_dynamics.joined.run_calendar import (
    JoinedRunError,
    exact_weight,
    month_index,
    paid_year,
    person_text,
    plain_int,
    year_month,
)
from populace_dynamics.joined.yearly_table import (
    KEYS,
    TABLES,
    _check_columns,
    _refuse,
    check_rows,
    empty_rows,
)
from populace_dynamics.yearly_program_table import (
    FamilyMonth,
    Payment,
    UnitTax,
    paying_fund,
)

__all__ = [
    "add_up",
    "family_months",
    "listed_people",
    "payment_rows",
    "received",
    "tax_not_built",
]

_KEY = list(KEYS["payments"])
_WITHHELD = {name: TABLES["amounts"][name] for name in _KEY} | {
    "withheld_dimes": "Int64"
}
_LISTED = {
    "person_id": "int64",
    "weight": "float64",
    "lives_at_end": "bool",
}
_PARTS = ("retirement", "disability", "survivors", "dependents")
#: Who is paid on their own record; everybody else is on another's.
_OWN = ("retired_worker", "disabled_worker", "worker")
_CHOICES = ("retirement", "disability")


# The table


def payment_rows(
    year: GroupYear,
    weights: Mapping[int, object],
    *,
    withheld: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """A row of ``payments`` for each row of ``year.amounts``, in its order.

    ``weights`` maps a person to the weight. ``withheld`` has the key of
    ``amounts`` and ``withheld_dimes``, what the earnings test takes from each
    answered row, 0 included; a refused row has none. Without it the test
    isn't built, and ``withheld_dimes`` is missing.

    Each row is rounded down to a whole dollar by itself, after the earnings
    test, 42 U.S.C. 415(g).
    """
    # The tables of a GroupYear can have changed since it was checked.
    rows = replace(year).amounts.reset_index(drop=True)
    out = rows.assign(
        paid_year=_paid_years(rows).astype("int64"),
        withheld_dimes=pd.array([pd.NA] * len(rows), dtype="Int64"),
        earnings_test="not_built" if withheld is None else "asked",
        weight=_weights_of(rows["person_id"], weights),
        lives_here=np.ones(len(rows), dtype=bool),
    )
    if withheld is not None:
        out["withheld_dimes"] = _withheld_of(rows, withheld)
    left = out["due_dimes"] - out["withheld_dimes"].fillna(0)
    out["paid_cents"] = left // 10 * 100
    out = out[list(TABLES["payments"])]
    return _checked(out)


def _paid_years(rows: pd.DataFrame) -> pd.Series:
    months = rows["benefit_month"]
    return months.map({month: paid_year(month) for month in months.unique()})


def _weights_of(people: pd.Series, weights: Mapping[int, object]) -> pd.Series:
    """Each row's weight, which the table has to hold exactly."""
    ids = people.unique().tolist()
    missing = {person for person in ids if person not in weights}
    held = {
        person: _held_weight(weights[person])
        for person in ids
        if person not in missing
    }
    bad = {person for person, weight in held.items() if weight is None}
    _refuse(
        {
            "WEIGHT_MISSING": people.isin(missing),
            "BAD_WEIGHT": people.isin(bad),
        }
    )
    return people.map(held).astype("float64")


def _held_weight(value: object) -> float | None:
    """The weight as the table's float, or None if no float is this weight."""
    try:
        weight = exact_weight(value)
        held = float(weight)
        return held if exact_weight(held) == weight else None
    except (JoinedRunError, OverflowError):
        return None


def _withheld_of(rows: pd.DataFrame, withheld: pd.DataFrame) -> pd.Series:
    """What is withheld from each row, found by its key."""
    _check_columns(withheld, _WITHHELD)
    _refuse({"REPEATED_KEY": withheld.duplicated(_KEY)})
    both = rows[[*_KEY, "due_dimes"]].merge(
        withheld, on=_KEY, how="outer", indicator="side", sort=False
    )
    held, amount = both["withheld_dimes"], both["due_dimes"]
    _refuse(
        {
            "WITHHELD_MISSING": amount.notna() & held.isna(),
            "WITHHELD_WITHOUT_AMOUNT": (both["side"] == "right_only")
            | (amount.isna() & held.notna()),
            "WITHHELD_BELOW_ZERO": (held < 0).fillna(False),
            "WITHHELD_ABOVE_DUE": (held > amount).fillna(False),
        }
    )
    found = rows[_KEY].merge(withheld, on=_KEY, how="left")
    return found["withheld_dimes"]


def _no_weight(weight: pd.Series) -> pd.Series:
    return ~(np.isfinite(weight) & (weight > 0))


def _checked(payments: pd.DataFrame) -> pd.DataFrame:
    """The payments, or a refusal if :func:`payment_rows` can't have made them.

    The rows are numbered anew, because tables put together repeat numbers.
    """
    check_rows("payments", payments)
    payments = payments.reset_index(drop=True)
    due, paid = payments["due_dimes"], payments["paid_cents"]
    held, refused = payments["withheld_dimes"], payments["reason"].notna()
    asked = payments["earnings_test"] == "asked"
    weight = payments["weight"]
    # Under a dollar is lost in the rounding, and nothing is added.
    lost = 10 * (due - held.fillna(0)) - paid
    wrong = (paid % 100 != 0) | (paid < 0) | ~lost.between(0, 99)
    _refuse(
        {
            "WRONG_YEAR": payments["paid_year"] != _paid_years(payments),
            "AMOUNT_OR_REASON": (due.notna() == refused)
            | (paid.notna() == refused),
            "WITHHELD_DISAGREES": held.notna() != (asked & ~refused),
            "WITHHELD_BELOW_ZERO": (held < 0).fillna(False),
            "PAID_DISAGREES": wrong.fillna(False),
            "BAD_WEIGHT": _no_weight(weight),
        }
    )
    first = payments.groupby("person_id")["weight"].transform("first")
    _refuse({"TWO_WEIGHTS": first != weight})
    return payments


def _choice(unknown_kind: object) -> str:
    if not isinstance(unknown_kind, str) or unknown_kind not in _CHOICES:
        raise JoinedRunError(
            "UNKNOWN_KIND_MISSING",
            "unknown_kind must be retirement or disability",
        )
    return unknown_kind


def _kinds(payments: pd.DataFrame, unknown_kind: str) -> pd.Series:
    """The kind of record by which a fund pays each row."""
    kinds = payments["record_kind"]
    return kinds.mask(kinds == "unknown", unknown_kind)


def _one_law(*columns: pd.Series) -> None:
    laws = {law for column in columns for law in column.unique()}
    if len(laws) > 1:
        raise JoinedRunError("TWO_LAWS", f"one sum over {len(laws)} laws")


# Sums


def add_up(
    payments: pd.DataFrame, by: Iterable[str], *, unknown_kind: str
) -> pd.DataFrame:
    """One row for each value of the columns in ``by``, in their order.

    ``by`` holds columns of ``payments``, and "fund" for the one that pays.
    Without any there's one row, the sum of all. ``cents`` is the exact sum of
    weight x ``paid_cents``, and None if no row was answered. ``rows`` counts
    all of them, ``refused_rows`` the refused ones, and ``refused_weight``
    adds up the weights of these, month by month.
    """
    unknown_kind = _choice(unknown_kind)
    payments = _checked(payments)
    by = [by] if isinstance(by, str) else list(by)
    known = {*TABLES["payments"], "fund"}
    wrong = [name for name in by if name not in known]
    if wrong or len(set(by)) != len(by):
        raise JoinedRunError(
            "NOT_A_COLUMN",
            (
                f"{len(wrong)} name(s) in by aren't columns of the payments"
                if wrong
                else "a column stands twice in by"
            ),
        )
    if "law" not in by:
        _one_law(payments["law"])
    funds = {kind: paying_fund(kind) for kind in (*_CHOICES, "survivor")}
    # A column in by can be one that is summed, so these have other names.
    rows = payments.assign(fund=_kinds(payments, unknown_kind).map(funds))[
        by
    ].assign(
        _cents=payments["paid_cents"],
        _refused=payments["reason"].notna(),
        _weight=payments["weight"],
    )
    places = (
        rows.groupby(by, dropna=False, sort=True).ngroup()
        if by
        else pd.Series(0, index=rows.index)
    )
    # Whole numbers add up exactly; each weight then counts once as a fraction.
    parts = rows.groupby([places.rename("_place"), "_weight"]).agg(
        cents=("_cents", "sum"),
        rows=("_cents", "size"),
        no=("_refused", "sum"),
    )
    count = int(places.max()) + 1 if by and len(rows) else int(not by)
    cents, refused = [Fraction()] * count, [Fraction()] * count
    all_rows, refused_rows = [0] * count, [0] * count
    for (place, weight), *cells in parts.itertuples(name=None):
        weight, (sum_, size, no) = exact_weight(weight), map(int, cells)
        cents[place] += weight * sum_
        refused[place] += weight * no
        all_rows[place] += size
        refused_rows[place] += no
    first = rows[by][~places.duplicated()]
    out = first.iloc[np.argsort(places[~places.duplicated()].to_numpy())]
    if not by:
        out = pd.DataFrame(index=range(1))
    return out.reset_index(drop=True).assign(
        cents=pd.Series(
            [
                None if no == size else amount
                for amount, size, no in zip(
                    cents, all_rows, refused_rows, strict=True
                )
            ],
            dtype="object",
        ),
        rows=np.array(all_rows, dtype="int64"),
        refused_rows=np.array(refused_rows, dtype="int64"),
        refused_weight=pd.Series(refused, dtype="object"),
    )


# The yearly program table


def family_months(
    payments: pd.DataFrame, record_months: pd.DataFrame, *, unknown_kind: str
) -> tuple[FamilyMonth, ...]:
    """The rows of the yearly program table: a month of a worker's record.

    A family is one record and not a household, because households split. It
    has each month of ``record_months``, with weight 0 if nobody is on it.
    Two more kinds of families have no record:

    * a file amount, ``file-PERSON-KIND-ROLE``, which is the worker's id of
      its payment too. On its worker's record it could stand in a refused
      month, or beside a second kind.
    * a refused row by the rules whose worker nobody knows,
      ``unknown-PERSON``.
    """
    unknown_kind = _choice(unknown_kind)
    payments = _checked(payments)
    check_rows("record_months", record_months)
    _one_law(payments["law"], record_months["law"])
    _check_records(payments, record_months)

    reasons, held, weights = {}, defaultdict(list), defaultdict(Fraction)
    months = record_months[["worker_id", "benefit_month", "reason"]]
    for worker, month, reason in months.itertuples(index=False, name=None):
        reasons[person_text(worker), month] = _text_or_none(reason)
    rows = payments.assign(kind=_kinds(payments, unknown_kind))
    exact = {
        weight: exact_weight(weight) for weight in rows["weight"].unique()
    }
    twice = 0
    for row in rows.itertuples(index=False):
        person, reason = person_text(row.person_id), _text_or_none(row.reason)
        alone = True
        if row.source == "file":
            family = f"file-{person}-{row.record_kind}-{row.role}"
        elif row.worker_id is pd.NA:
            family = f"unknown-{person}"
        else:
            family, alone = person_text(row.worker_id), False
        month = (family, row.benefit_month)
        if alone:
            twice += month in reasons
            reasons[month] = reason
        weights[month] += exact[row.weight]
        if reason is None:
            held[month].append(
                Payment(
                    *(person, family, row.kind),
                    *(int(row.paid_cents), exact[row.weight]),
                )
            )
    if twice:
        raise JoinedRunError(
            "FAMILY_TWICE",
            f"{twice} row(s) without a record are a second one of the same "
            "person, kind, role and month",
        )
    return tuple(
        FamilyMonth(
            family,
            year_month(month),
            weights.get((family, month), Fraction()),
            tuple(sorted(held[family, month], key=lambda p: p.person_id)),
            reasons[family, month],
        )
        for family, month in sorted(reasons)
    )


def _text_or_none(cell: object) -> str | None:
    return None if pd.isna(cell) else str(cell)


def _check_records(
    payments: pd.DataFrame, record_months: pd.DataFrame
) -> None:
    """Refuse records and payments that don't belong together."""
    rules = payments[payments["source"] == "rules"]
    nobody = rules["worker_id"].isna()
    month = record_months["benefit_month"]
    spans = record_months.groupby("worker_id")["benefit_month"].agg(
        ["min", "size"]
    )
    # Each record goes on to the last month asked.
    whole = month.max() - spans["min"] + 1
    _refuse(
        {
            "PAID_WITHOUT_A_WORKER": nobody & rules["reason"].isna(),
            "RECORD_SKIPS_A_MONTH": spans["size"] != whole,
            "PEOPLE_DISAGREE (below 0)": record_months["people"] < 0,
        }
    )
    names = ["worker_id", "benefit_month"]
    rows = rules[~nobody].astype({"worker_id": "int64"})
    both = rows[[*names, "record_kind", "reason"]].merge(
        record_months.assign(known=True),
        how="left",
        on=names,
        suffixes=("", "_of_record"),
    )
    known = both["known"].notna()
    refused = both["reason"].notna()
    counts = rows.groupby(names).size().rename("found").reset_index()
    found = record_months[[*names, "people"]].merge(
        counts, how="left", on=names
    )
    _refuse(
        {
            "AMOUNT_WITHOUT_A_RECORD_MONTH": ~known,
            "REFUSAL_DISAGREES": known
            & (both["reason_of_record"].notna() != refused),
            "KIND_DISAGREES": known
            & ~refused
            & (both["record_kind_of_record"] != both["record_kind"]),
            "PEOPLE_DISAGREE": found["people"] != found["found"].fillna(0),
        }
    )


# People


def listed_people(book: Book, year: int) -> pd.DataFrame:
    """Everybody who was alive here on some day of the year.

    That's whoever was born or arrived by its December, and neither died nor
    left before its January. ``lives_at_end`` is false for those who died or
    left in it. The book begins with who is there at the end of its first
    year, so nobody knows the dead of that year, and it's refused.
    """
    year, people = plain_int(year, "year"), book.people
    if len(people):
        first, last = int(people["first_year"].min()), book.known_through // 12
        if not first < year <= last:
            raise JoinedRunError(
                "YEAR_NOT_COVERED",
                f"{year} is outside the whole years {first + 1} to {last}",
            )
    january, december = month_index(year, 1), month_index(year, 12)
    born = 12 * people["birth_year"] + people["birth_month"] - 1
    came = (
        (people["first_year"] <= year)
        & (born <= december)
        & (people["arrival_month"].fillna(born) <= december)
    )
    # Somebody without an end stays beyond every month.
    end = people[["death_month", "departure_month"]].min(axis=1)
    end = end.astype("Int64").fillna(december + 1)
    listed = people[["person_id", "weight"]].assign(
        lives_at_end=(end > december).astype("bool")
    )
    return (
        listed[(came & (end >= january)).to_numpy(dtype=bool)]
        .sort_values("person_id")
        .reset_index(drop=True)
    )


def received(
    payments: pd.DataFrame,
    listed: pd.DataFrame,
    year: int,
    *,
    unknown_kind: str,
) -> pd.DataFrame:
    """What each person was paid in the year, in whole dollars.

    It is ``person_money``, with a row for each person of
    :func:`listed_people` and each law in ``payments``. The own benefit goes
    to "retirement" or "disability" by the kind of the record. Any other goes
    to "survivors" if the record's kind is survivor, else to "dependents". A
    part with a refused month is missing, and ``refused_months`` counts each
    month once. Somebody without a payment has four zeros. The payments don't
    say up to which month they were worked out, so a year beyond that has
    zeros too.
    """
    unknown_kind, year = _choice(unknown_kind), plain_int(year, "year")
    payments = _checked(payments)
    _check_columns(listed, _LISTED)
    _refuse(
        {
            "REPEATED_KEY": listed.duplicated("person_id"),
            "BAD_WEIGHT": _no_weight(listed["weight"]),
        }
    )
    laws = sorted(payments["law"].unique())
    if not laws:
        raise JoinedRunError("NO_LAW", "without a row there's no law's name")
    rows = payments[payments["paid_year"] == year]
    weight = listed.set_index("person_id")["weight"]
    own = rows["role"].isin(_OWN)
    theirs = (rows["worker_id"] == rows["person_id"]).fillna(own)
    kinds = _kinds(rows, unknown_kind)
    _refuse(
        {
            "PAID_AND_NOT_LISTED": ~rows["person_id"].isin(weight.index),
            "OWN_BENEFIT_OF_THE_DEAD": own & (kinds == "survivor"),
            "WORKER_DISAGREES": own != theirs,
        }
    )
    _refuse({"TWO_WEIGHTS": rows["person_id"].map(weight) != rows["weight"]})
    part = kinds.where(
        own, np.where(kinds == "survivor", "survivors", "dependents")
    )
    out = pd.MultiIndex.from_product(
        [laws, sorted(listed["person_id"])], names=["law", "person_id"]
    ).to_frame(index=False)
    refused = rows["reason"].notna()
    keys = ["law", "person_id"]
    for name in _PARTS:
        here = rows[part == name]
        cents = here.groupby(keys)["paid_cents"].sum()
        unknown = here[refused[here.index]].groupby(keys).size()
        found = _looked_up(out, cents) // 100
        out[name] = found.mask(_looked_up(out, unknown) > 0)
    months = rows[refused].groupby(keys)["benefit_month"].nunique()
    out["refused_months"] = _looked_up(out, months).astype("int64")
    out.insert(2, "year", np.full(len(out), year, dtype="int64"))
    # From an empty table the ids would come without their type.
    out = out.astype(empty_rows("person_money").dtypes)
    check_rows("person_money", out)
    return out


def _looked_up(out: pd.DataFrame, found: pd.Series) -> pd.Series:
    """The number found for each law and person, 0 if there's none."""
    keys = pd.MultiIndex.from_frame(out[["law", "person_id"]])
    held = found.reindex(keys).fillna(0).astype("Int64")
    return held.reset_index(drop=True)


def tax_not_built(
    money: pd.DataFrame, weights: Mapping[int, object]
) -> tuple[UnitTax, ...]:
    """A refused tax unit for each person and year with benefits.

    The yearly program table wants a row on tax for each year, and nobody
    works out the tax yet. A benefit that is refused counts as one.
    """
    check_rows("person_money", money)
    _one_law(money["law"])
    parts, refused = money[list(_PARTS)], money["refused_months"]
    _refuse(
        {
            "AMOUNT_BELOW_ZERO": (parts < 0).fillna(False).any(axis=1)
            | (refused < 0),
            "AMOUNT_OR_REASON": parts.isna().any(axis=1) != (refused > 0),
        }
    )
    paid = money[(parts.isna() | (parts > 0).fillna(False)).any(axis=1)]
    paid = paid.sort_values(["year", "person_id"])
    held = _weights_of(paid["person_id"], weights)
    return tuple(
        UnitTax(
            *(person_text(person), int(year), exact_weight(weight)),
            *(None, None, None, "tax_not_built"),
        )
        for person, year, weight in zip(
            paid["person_id"], paid["year"], held, strict=True
        )
    )
