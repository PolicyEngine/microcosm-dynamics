"""Yearly family or household income under four published definitions.

The caller gives each person's ten yearly amounts, and this module adds up
the ones that a definition counts, over the people it counts. An unknown
amount is never read as zero: it leaves everybody whose income counts it
unresolved, with the reason. Nobody is dropped.

The definitions, and where they come from:

``money_income``
    The Census Bureau's official measure for poverty: the family's cash
    income before taxes, without capital gains or noncash benefits.
``annuitized_assets``
    The same, with an annuity on savings and retirement accounts in place
    of the income received from them (Butrica and Uccello, "How Will
    Boomers Fare at Retirement?", 2004, p. 24), here for every relative.
``mint8_household``
    The household income that SSA's guide to its MINT8 tables lists, with
    annuitized asset income and the income of co-residents.
``dynasim3_total``
    The list on p. 31 of the 2004 report, with imputed rent. We read its
    financial assets and retirement accounts as the annuity.

A household definition splits a person's income into the person's own part,
which includes a spouse living there, and everybody else's. Neither source
settles how those others' assets count, so the caller must choose.

The caller prices the annuity. All amounts are in dollars of their year.
"""

from __future__ import annotations

import math
from numbers import Real
from typing import Any

import numpy as np
import pandas as pd

__all__ = [
    "AMOUNTS",
    "FAMILY_DEFINITIONS",
    "HOUSEHOLD_DEFINITIONS",
    "CoResidentReadingRequired",
    "UnknownIncomeDefinition",
    "add_up_income",
    "check_people",
]

_EVERYWHERE = ("earnings", "social_security", "ssi", "db_pension")
_OTHER_CASH = ("means_tested_cash", "other_cash")
_RECEIVED = ("asset_income", "retirement_account_income")
_ANNUITY = ("asset_annuity",)
_RENT = ("imputed_rent",)

#: The ten yearly amounts, in the order of the output's columns.
AMOUNTS = _EVERYWHERE + _OTHER_CASH + _RECEIVED + _ANNUITY + _RENT

#: What each definition counts, for the family or the person's own part.
_COUNTED = {
    "money_income": {*_EVERYWHERE, *_OTHER_CASH, *_RECEIVED},
    "annuitized_assets": {*_EVERYWHERE, *_OTHER_CASH, *_ANNUITY},
    "mint8_household": {*_EVERYWHERE, *_OTHER_CASH, *_ANNUITY},
    "dynasim3_total": {*_EVERYWHERE, *_ANNUITY, *_RENT},
}
FAMILY_DEFINITIONS = ("money_income", "annuitized_assets")
HOUSEHOLD_DEFINITIONS = ("mint8_household", "dynasim3_total")

#: How a family definition reads the family's assets.
_FAMILY_READING = {
    "money_income": "assets as received",
    "annuitized_assets": "annuity for every relative",
}

#: The two amounts that can be a loss.
_MAY_BE_NEGATIVE = {"earnings", "asset_income"}

_PEOPLE_COLUMNS = (
    "person_id",
    "year",
    "household_id",
    "family_id",
    "spouse_person_id",
    "is_householder",
    "age",
    "weight",
)


class UnknownIncomeDefinition(ValueError):
    """The definition isn't one of the four."""


class CoResidentReadingRequired(ValueError):
    """A household definition came without a reading of co-residents' assets.

    MINT8's guide lists "non-spousal co-residents' income" without saying
    whether their assets count as an annuity or as received.
    """


def _given(value: Any) -> Any:
    """The value, or None for a blank one."""
    if isinstance(value, str):
        return value if value.strip() else None
    return None if pd.isna(value) else value


def _numbers(frame: pd.DataFrame, column: str) -> list[float]:
    """The column as floats, NaN for a blank. Text and infinity raise."""
    values = []
    for value in frame[column].tolist():
        if value is None or value is pd.NA:
            value = math.nan
        elif isinstance(value, bool | np.bool_) or not isinstance(value, Real):
            raise ValueError(f"{column}: {value!r} isn't a number")
        value = float(value)
        if math.isinf(value):
            raise ValueError(f"{column} holds an infinite value")
        values.append(value)
    return values


def _whole_years(frame: pd.DataFrame) -> list[int]:
    years = []
    for value in _numbers(frame, "year"):
        if not value.is_integer():  # NaN isn't one either
            raise ValueError("year must be a whole number in every row")
        years.append(int(value))
    return years


def _require_columns(frame: pd.DataFrame, columns: tuple[str, ...]) -> None:
    missing = [name for name in columns if name not in frame.columns]
    if missing:
        raise ValueError(f"missing columns: {', '.join(missing)}")


def _person_years(frame: pd.DataFrame) -> dict[tuple[int, Any], int]:
    """The place of each (year, person) in the frame, refusing repeats."""
    places: dict[tuple[int, Any], int] = {}
    years = _whole_years(frame)
    people = frame["person_id"].tolist()
    for place, (year, person) in enumerate(zip(years, people, strict=True)):
        if _given(person) is None:
            raise ValueError("person_id is missing in some row")
        if (year, person) in places:
            raise ValueError(f"person {person!r} is repeated in {year}")
        places[year, person] = place
    return places


def check_people(people: pd.DataFrame) -> pd.DataFrame:
    """Check who lives with whom, and return it in plain columns.

    The result has a fresh index and holds None for a blank id and NaN for
    a blank age. ``spouse`` is the row of the spouse, or -1. ``family`` is
    the family's id, and ``family_known`` is false for everybody in a
    household where some family id is blank.
    """
    _require_columns(people, _PEOPLE_COLUMNS)
    places = _person_years(people)
    years = [year for year, _ in places]
    persons = [person for _, person in places]
    households = [_given(value) for value in people["household_id"].tolist()]
    families = [_given(value) for value in people["family_id"].tolist()]
    if None in households:
        raise ValueError("household_id is missing in some row")

    marks = people["is_householder"].tolist()
    if not all(isinstance(mark, bool | np.bool_) for mark in marks):
        raise ValueError("is_householder must be true or false in every row")
    weights = _numbers(people, "weight")
    if not all(weight >= 0 for weight in weights):
        raise ValueError("weight must be zero or more in every row")
    ages = _numbers(people, "age")
    if any(age < 0 for age in ages):
        raise ValueError("age can't be negative")

    spouses = []
    links = [_given(value) for value in people["spouse_person_id"].tolist()]
    for row, link in enumerate(links):
        spouse = -1 if link is None else places.get((years[row], link), row)
        # A link to oneself or to nobody ends at the row itself.
        if spouse == row or (spouse >= 0 and links[spouse] != persons[row]):
            raise ValueError(
                f"the spouse of person {persons[row]!r} in {years[row]} "
                "isn't there or doesn't link back"
            )
        if (
            spouse >= 0
            and households[spouse] == households[row]
            and None not in (families[spouse], families[row])
            and families[spouse] != families[row]
        ):
            raise ValueError(
                f"person {persons[row]!r} and the spouse share a household "
                f"but not a family in {years[row]}"
            )
        spouses.append(spouse)

    home: dict[tuple[int, Any], Any] = {}
    unknown = set()
    for year, household, family in zip(
        years, households, families, strict=True
    ):
        if family is None:
            unknown.add((year, household))
        elif home.setdefault((year, family), household) != household:
            raise ValueError(
                f"family {family!r} is in two households in {year}"
            )

    return pd.DataFrame(
        {
            "person_id": pd.Series(persons, dtype=object),
            "year": pd.Series(years, dtype="int64"),
            "household": pd.Series(households, dtype=object),
            "family": pd.Series(families, dtype=object),
            "family_known": pd.Series(
                [
                    key not in unknown
                    for key in zip(years, households, strict=True)
                ],
                dtype=bool,
            ),
            "spouse": pd.Series(spouses, dtype="int64"),
            "is_householder": pd.Series(marks, dtype=bool),
            "age": pd.Series(ages, dtype=float),
            "weight": pd.Series(weights, dtype=float),
        }
    )


def _read_amounts(people: pd.DataFrame) -> dict[str, list[float]]:
    _require_columns(people, AMOUNTS)
    amounts = {name: _numbers(people, name) for name in AMOUNTS}
    for name, values in amounts.items():
        if name not in _MAY_BE_NEGATIVE and any(v < 0 for v in values):
            raise ValueError(f"{name} can't be negative")
    return amounts


def _check_definition(definition: str, co_resident_assets: str | None) -> None:
    if definition not in _COUNTED:
        raise UnknownIncomeDefinition(
            f"{definition!r} isn't one of {', '.join(_COUNTED)}"
        )
    if definition in FAMILY_DEFINITIONS:
        if co_resident_assets is not None:
            raise ValueError(
                f"{definition} is a family's income: leave out "
                "co_resident_assets"
            )
    elif co_resident_assets is None:
        raise CoResidentReadingRequired(
            f"{definition} needs co_resident_assets: 'annuity' or 'received'"
        )
    elif co_resident_assets not in ("annuity", "received"):
        raise ValueError(
            f"co_resident_assets is {co_resident_assets!r}, not 'annuity' "
            "or 'received'"
        )


def _add_up(
    amounts: dict[str, list[float]],
    own: list[int],
    others: list[int],
    counted: set[str],
    counted_of_others: set[str],
) -> dict[str, Any]:
    """One person's sums, over the rows of their own part and the others."""
    result: dict[str, Any] = {}
    read, passed_over = [], []
    causes = set()
    for name, values in amounts.items():
        mine = [values[row] for row in own]
        theirs = [values[row] for row in others]
        result[f"counted_{name}"] = math.fsum(mine) if name in counted else 0.0
        for part, table in ((mine, counted), (theirs, counted_of_others)):
            (read if name in table else passed_over).extend(part)
            if name in table and any(map(math.isnan, part)):
                causes.add(f"unknown:{name}")
    result["co_resident_income"] = math.fsum(
        amounts[name][row] for name in counted_of_others for row in others
    )
    result["income"] = math.fsum(read)
    result["not_counted"] = math.fsum(passed_over)
    result["status"] = "unresolved" if causes else "resolved"
    result["reason"] = ";".join(sorted(causes))
    return result


def add_up_income(
    people: pd.DataFrame,
    definition: str,
    *,
    co_resident_assets: str | None = None,
) -> pd.DataFrame:
    """Give everybody the yearly income of their family or household.

    ``people`` has one row per person and year. A joint amount stands on
    one person, NaN is an unknown amount and 0 none. A household definition
    needs ``co_resident_assets``: ``"annuity"`` counts the annuity on a
    co-resident's assets, and ``"received"`` the income received from them.
    ``retirement_account_income`` holds what the caller puts there. The
    module can't tell a regular payment from a one-time withdrawal, so the
    caller says which ones count.

    The result keeps the order of ``people``. ``reading`` says how the
    definition took everybody's assets. ``counted_`` columns hold the
    person's own part, or the whole family's under a family definition;
    ``not_counted`` holds the unit's other amounts. An unknown counted
    amount makes ``income`` and the sum that it belongs to NaN.
    """
    _check_definition(definition, co_resident_assets)
    who = check_people(people)
    amounts = _read_amounts(people)
    counted = _COUNTED[definition]
    counted_of_others = counted
    if co_resident_assets == "received":
        counted_of_others = (counted - {*_ANNUITY}) | {*_RECEIVED}

    by_family = definition in FAMILY_DEFINITIONS
    if by_family:
        reading = _FAMILY_READING[definition]
    else:
        reading = f"annuity; co-residents: {co_resident_assets}"
    ids = who["family" if by_family else "household"].tolist()
    known = who["family_known"].tolist()
    years = who["year"].tolist()
    spouses = who["spouse"].tolist()
    units: dict[tuple[int, Any], list[int]] = {}
    for row, key in enumerate(zip(years, ids, strict=True)):
        units.setdefault(key, []).append(row)

    sums: list[dict[str, Any]] = [{}] * len(who)
    for members in units.values():
        for row in members:
            if by_family and not known[row]:
                sums[row] = {
                    **{f"counted_{name}": math.nan for name in AMOUNTS},
                    "co_resident_income": math.nan,
                    "income": math.nan,
                    "not_counted": math.nan,
                    "status": "unresolved",
                    "reason": "unknown:family_id",
                }
                continue
            if by_family and row != members[0]:
                sums[row] = sums[members[0]]
                continue
            own = members if by_family else [row]
            if not by_family and spouses[row] in members:
                own = [row, spouses[row]]
            others = [other for other in members if other not in own]
            sums[row] = _add_up(
                amounts, own, others, counted, counted_of_others
            )

    columns = [f"counted_{name}" for name in AMOUNTS]
    columns += ["co_resident_income", "income", "not_counted"]
    result = pd.DataFrame(
        {
            "person_id": people["person_id"].reset_index(drop=True),
            "year": who["year"],
            "definition": pd.Series(definition, index=who.index, dtype=object),
            "reading": pd.Series(reading, index=who.index, dtype=object),
            "unit_id": people[
                "family_id" if by_family else "household_id"
            ].reset_index(drop=True),
        }
    )
    for name in columns:
        result[name] = pd.Series([one[name] for one in sums], dtype=float)
    for name in ("status", "reason"):
        result[name] = pd.Series([one[name] for one in sums], dtype=object)
    return result
