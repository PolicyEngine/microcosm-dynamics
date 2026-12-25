"""Record all pay, covered pay and what the earnings test counts, each year.

The three amounts stay apart because the law counts them differently. By
42 U.S.C. 403(f)(5)(A) the retirement earnings test counts wages and net
earnings from self-employment, minus any net loss; (C) adds noncovered jobs.
So a public job outside Social Security counts there, and a business loss
lowers this count, not covered wages. Section 6.1 of
``docs/design/open_population.md`` asks for such a record.

Everybody has one row a year, from their first year to their last. What isn't
known stays unknown and never turns into 0. The record draws, classifies and
estimates nothing: its rows come from a caller, or from a projected year with
``labor_rows``. It says nothing about real people.

From 15 on, a 0 is known only if the earnings model drew it or an input
states it. The model draws in even years and repeats last year's pay in odd
ones. So it also repeats a 0 that nobody drew, and at 15 it repeats what the
year held at 14. The record keeps both unknown. At 15, and for somebody
without a row for the year before, the reason is ``not_drawn``; otherwise it's
last year's.

``pay_state.py`` says which pay is known. A child under 15 has a true 0. If
the survey states pay for one, the child's amounts are unknown, as
``pay_before_15``. From 15 on, somebody outside the earnings model has no
amount. ``counts`` tells how many people each reason touches. Projected pay
moves from the law's wage path to the baseline's once, by ``wage_path.py``,
before covered pay is taken from it. Whoever reads the record may not turn an
unknown amount into 0 either.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from hashlib import sha256
from typing import NamedTuple

import numpy as np
import pandas as pd

from populace_dynamics.engine.accounting import (
    PopulationEvent,
    PopulationEventKind,
)
from populace_dynamics.engine.earnings_domain import (
    EARNINGS_DOMAIN_COLUMN,
    earnings_domain_mask,
)
from populace_dynamics.open_population.events import ENTRY_KINDS, FlowEvent
from populace_dynamics.pay_state import (
    FIRST_MODEL_AGE,
    PayState,
    PayStateError,
    pay_state,
)
from populace_dynamics.wage_path import on_baseline

__all__ = [
    "ACCOUNTS",
    "FIRST_YEAR",
    "ORIGINS",
    "ROW_COLUMNS",
    "UNKNOWN_REASONS",
    "Amount",
    "EarningsHistory",
    "EarningsHistoryError",
    "labor_rows",
]

FIRST_YEAR = 2010
ACCOUNTS = ("labor", "covered", "earnings_test")
ORIGINS = ("reported", "projected", "filled", "unknown")
#: The survey states pay for a child under 15: all three amounts are unknown.
_PAY_BEFORE_15 = "pay_before_15"
#: An odd year's pay that the earnings model hasn't drawn in an even one.
_NOT_DRAWN = "not_drawn"
#: Why a row may leave an amount unknown.
UNKNOWN_REASONS = (
    "outside_earnings_law",
    "coverage_unresolved",
    "earnings_test_unresolved",
    "source_missing",
    _PAY_BEFORE_15,
    _NOT_DRAWN,
)

_SCHEMA = "populace_dynamics.earnings_recorder.v1"
#: The columns with the least and the most that each account can be.
_ENDS = {
    "labor": ("labor", "labor"),
    "covered": ("covered_least", "covered_most"),
    "earnings_test": ("earnings_test", "earnings_test"),
}
_WHOLE = ("person_id", "year", "age")
_AMOUNTS = ("labor", "covered_least", "covered_most", "earnings_test")
_FLOATS = ("weight", *_AMOUNTS)
_TEXTS = (
    *(f"{account}_origin" for account in ACCOUNTS),
    *(f"{account}_note" for account in ACCOUNTS),
)
ROW_COLUMNS = (*_WHOLE, *_FLOATS, *_TEXTS)

#: Stands for the age of an immigrant who came and left in one year, whom no
#: row describes. ``table`` and ``counts`` show it as missing.
_NO_AGE = -1
#: What ``amount`` says about the years before an entry and after an exit,
#: and the note on the row that the record writes for the year of an exit.
_BEFORE = {
    PopulationEventKind.BIRTH: ("absent", "not_born"),
    PopulationEventKind.SCHEDULED_ENTRY: ("unknown", "before_entry"),
}
_AFTER = {
    PopulationEventKind.DEATH: ("absent", "after_death"),
    PopulationEventKind.EMIGRATION: ("unknown", "after_emigration"),
}
_EXIT_NOTES = {
    PopulationEventKind.DEATH: "died_in_year",
    PopulationEventKind.EMIGRATION: "emigrated_in_year",
}

_Columns = Mapping[str, np.ndarray]


class EarningsHistoryError(ValueError):
    """Refuse rows, events, a question or a text.

    ``reason`` is the short name of the broken rule, and ``person_ids`` holds
    the people that it's about, in order; it's empty if it's about nobody.
    The message gives their count, not their numbers or amounts.
    """

    def __init__(
        self, reason: str, detail: str, person_ids: Iterable[int] = ()
    ) -> None:
        self.reason = reason
        self.detail = detail
        self.person_ids = tuple(sorted({int(who) for who in person_ids}))
        count = len(self.person_ids)
        people = f" (people: {count})" if count else ""
        super().__init__(f"{reason}: {detail}{people}")

    def __reduce__(self) -> tuple[object, ...]:
        # An exception is rebuilt from ``args``, which hold the message only.
        return type(self), (self.reason, self.detail, self.person_ids)


@dataclass(frozen=True)
class Amount:
    """One person's amount in one year, or why there's none.

    ``state`` is ``known_amount``, ``known_zero``, ``under_15`` (a child's
    true 0), ``unknown`` or ``absent``. The first three are ``PayState``'s.
    A known amount is also its ``least`` and ``most``. If only a range is
    known, those are its two ends and ``value`` is None.
    """

    value: float | None
    least: float | None
    most: float | None
    state: str
    origin: str | None
    note: str | None


class _Person(NamedTuple):
    """One weight for life, and the year and cause of coming and going."""

    weight: float
    entry_year: int | None = None
    entry_kind: PopulationEventKind | None = None
    exit_year: int | None = None
    exit_kind: PopulationEventKind | None = None


def _refuse(reason: str, person_ids: Iterable[int], detail: str) -> None:
    """Raise if anybody is named."""
    person_ids = list(person_ids)
    if person_ids:
        raise EarningsHistoryError(reason, detail, person_ids)


def _is_whole(value: object) -> bool:
    # NumPy counts a length of time as an integer, and Python a yes as one.
    return isinstance(value, (int, np.integer)) and not isinstance(
        value, (bool, np.timedelta64)
    )


def _is_one_of(value: object, names: tuple[str, ...]) -> bool:
    return isinstance(value, str) and value in names


def _readable(value: object) -> bool:
    """Whether this is a text that shows something and that UTF-8 can hold."""
    if not isinstance(value, str) or not any(
        letter.isprintable() and not letter.isspace() for letter in value
    ):
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _locked(columns: Mapping[str, np.ndarray]) -> _Columns:
    """Sort one year's columns by person and make them read-only."""
    order = np.argsort(columns["person_id"], kind="stable")
    result = {name: columns[name][order] for name in ROW_COLUMNS}
    for values in result.values():
        values.setflags(write=False)
    return result


def _texts(series: pd.Series) -> np.ndarray:
    """Texts as they are, and None for a None, a NaN or a pd.NA."""
    result = np.empty(len(series), dtype=object)
    for position, value in enumerate(series):
        missing = (
            value is None
            or value is pd.NA
            or (isinstance(value, float) and math.isnan(value))
        )
        result[position] = None if missing else value
    return result


def _checked_rows(rows: pd.DataFrame, of_year: int | None = None) -> _Columns:
    """Hold one year's rows against the contract; copy, sort and lock them.

    ``of_year`` is the year that they must have, if the caller knows it.
    """
    if not isinstance(rows, pd.DataFrame):
        raise EarningsHistoryError("bad_row", "rows must be a DataFrame")
    if len(rows.columns) != len(ROW_COLUMNS) or set(rows.columns) != set(
        ROW_COLUMNS
    ):
        raise EarningsHistoryError(
            "bad_row", f"the columns must be exactly {list(ROW_COLUMNS)}"
        )
    for names, dtype in ((_WHOLE, "int64"), (_FLOATS, "float64")):
        for name in names:
            whole_age = (
                name == "age"
                and rows[name].dtype == pd.Int64Dtype()
                and not rows[name].isna().any()
            )
            if rows[name].dtype != np.dtype(dtype) and not whole_age:
                raise EarningsHistoryError(
                    "bad_row", f"{name} isn't {dtype}, or has gaps"
                )
    columns = {
        name: rows[name].to_numpy(dtype=dtype, copy=True)
        for names, dtype in ((_WHOLE, np.int64), (_FLOATS, np.float64))
        for name in names
    } | {name: _texts(rows[name]) for name in _TEXTS}
    ids, year, weight = (columns[n] for n in ("person_id", "year", "weight"))

    def refuse(wrong: np.ndarray, detail: str) -> None:
        _refuse("bad_row", ids[wrong].tolist(), detail)

    unique, times = np.unique(ids, return_counts=True)
    _refuse("bad_row", unique[times > 1].tolist(), "more than one row")
    refuse(year < FIRST_YEAR, f"the record begins in {FIRST_YEAR} or later")
    if of_year is not None:
        refuse(year != of_year, f"rows of another year than {of_year}")
    elif len(ids):
        refuse(year != year.min(), "rows of more than one year")
    refuse(columns["age"] < 0, "an age must not be negative")
    refuse(
        ~(np.isfinite(weight) & (weight >= 0)),
        "a weight must be finite and not negative",
    )
    # -0.0 becomes 0.0: one weight or amount, one text.
    columns |= {name: columns[name] + 0.0 for name in _FLOATS}
    for account, ends in _ENDS.items():
        origin, note = columns[f"{account}_origin"], columns[f"{account}_note"]
        refuse(
            np.array(
                [not _is_one_of(value, ORIGINS) for value in origin],
                dtype=bool,
            ),
            f"{account}_origin must be one of {ORIGINS}",
        )
        is_unknown = np.array(origin == "unknown", dtype=bool)
        for name in dict.fromkeys(ends):
            refuse(
                np.where(
                    is_unknown,
                    ~np.isnan(columns[name]),
                    ~np.isfinite(columns[name]),
                ),
                f"{name} must be NaN if its origin is unknown, else finite",
            )
        refuse(
            np.array(
                [
                    (value is not None and not _readable(value))
                    or (where == "filled" and value is None)
                    or (
                        where == "unknown"
                        and not _is_one_of(value, UNKNOWN_REASONS)
                    )
                    for where, value in zip(origin, note, strict=True)
                ],
                dtype=bool,
            ),
            f"{account}_note must name the assumption of a filled amount and "
            f"one of {UNKNOWN_REASONS} for an unknown one",
        )
    least, most = columns["covered_least"], columns["covered_most"]
    refuse((least < 0) | (most < least), "covered pay must run up from 0")

    def says(reason: str) -> list[np.ndarray]:
        """For each account, whose amount is unknown for this reason."""
        return [
            np.array(columns[f"{account}_origin"] == "unknown", dtype=bool)
            & np.array(columns[f"{account}_note"] == reason, dtype=bool)
            for account in ACCOUNTS
        ]

    is_child = columns["age"] < FIRST_MODEL_AGE
    zero = np.all([columns[name] == 0 for name in _AMOUNTS], axis=0)
    paid = says(_PAY_BEFORE_15)
    refuse(
        is_child & ~zero & ~np.all(paid, axis=0),
        f"a child under {FIRST_MODEL_AGE} has a known 0 in every account, or "
        f"{_PAY_BEFORE_15} in all three",
    )
    refuse(
        ~is_child & np.any(paid, axis=0),
        f"{_PAY_BEFORE_15} is about a child under {FIRST_MODEL_AGE}",
    )
    refuse(
        (year % 2 == 0) & np.any(says(_NOT_DRAWN), axis=0),
        f"{_NOT_DRAWN} is about an odd year",
    )
    return _locked(columns)


def _checked_events(
    events: Iterable[FlowEvent], year: int
) -> tuple[dict[int, PopulationEvent], dict[int, PopulationEvent]]:
    """Split a year's events into entries and exits, one each for a person."""
    try:
        events = list(events)
    except TypeError as error:
        raise EarningsHistoryError(
            "bad_event", "events must be a list of FlowEvent"
        ) from error
    if not all(isinstance(event, FlowEvent) for event in events):
        raise EarningsHistoryError("bad_event", "an event isn't a FlowEvent")
    if not all(
        _is_whole(event.person_id)
        and _is_whole(event.year)
        and not isinstance(event.weight, np.timedelta64)
        for event in events
    ):
        raise EarningsHistoryError(
            "bad_event", "an event's person, year and weight are numbers"
        )
    flows = [event.as_accounting_event() for event in events]
    _refuse(
        "bad_event",
        [
            flow.person_id
            for flow in flows
            if flow.weight is None or flow.kind not in _BEFORE | _AFTER
        ],
        "an event needs a weight and a kind that the record knows",
    )
    _refuse(
        "bad_event",
        [flow.person_id for flow in flows if flow.year != year],
        f"an event of another year than {year}",
    )
    sides = []
    for kinds in (_BEFORE, _AFTER):
        side: dict[int, PopulationEvent] = {}
        twice = []
        for flow in flows:
            if flow.kind in kinds:
                if flow.person_id in side:
                    twice.append(flow.person_id)
                side[flow.person_id] = flow
        _refuse("bad_event", twice, "two entries or two exits in a year")
        sides.append(side)
    entries, exits = sides
    return entries, exits


def _settled(
    columns: _Columns, year: int, before: _Columns | None = None
) -> _Columns:
    """Keep an odd year's projected pay unknown if nobody has drawn it.

    At 15 nobody has, whatever the year before held: in the even year the
    person was 14. Beside such pay, only an account that an input states
    stays known. Later on, a projected 0 of all pay says no more than the row
    that the person has in ``before``, the year before. If that pay is
    unknown, so is this, for the same reason. If there's no such row, nothing
    shows that anybody drew the 0.
    """
    if year % 2 == 0:
        return _locked(columns)
    reasons = {}
    if before is not None:
        reasons = {
            person_id: note if origin == "unknown" else None
            for person_id, origin, note in zip(
                before["person_id"].tolist(),
                before["labor_origin"],
                before["labor_note"],
                strict=True,
            )
        }
    age = columns["age"]
    reason = np.array(
        [
            (
                _NOT_DRAWN
                if one_age == FIRST_MODEL_AGE
                else reasons.get(person_id, _NOT_DRAWN)
            )
            for person_id, one_age in zip(
                columns["person_id"].tolist(), age.tolist(), strict=True
            )
        ],
        dtype=object,
    )
    at_15 = age == FIRST_MODEL_AGE
    undrawn = (
        np.array([value is not None for value in reason], dtype=bool)
        & np.array(columns["labor_origin"] == "projected", dtype=bool)
        & (at_15 | ((age > FIRST_MODEL_AGE) & (columns["labor"] == 0)))
    )
    result = dict(columns)
    for account, ends in _ENDS.items():
        origin, note = f"{account}_origin", f"{account}_note"
        same = undrawn & (
            np.array(columns[origin] == "projected", dtype=bool)
            | (at_15 & np.array(columns[origin] == "unknown", dtype=bool))
        )
        for name in ends:
            same = same & (at_15 | (columns[name] == 0))
        for name in ends:
            result[name] = np.where(same, np.nan, columns[name])
        result[origin] = np.where(same, "unknown", columns[origin])
        result[note] = np.where(same, reason, columns[note])
    return _locked(result)


def _ages_due(
    entries: Mapping[int, PopulationEvent], before: _Columns
) -> dict[int, int]:
    """The ages of a year, as far as the record can tell them.

    Everybody is a year older than in ``before``, and somebody born in the
    year is 0. An immigrant who came in it isn't here: any age is possible.
    """
    ages = dict(
        zip(
            before["person_id"].tolist(),
            (before["age"] + 1).tolist(),
            strict=True,
        )
    )
    return ages | {
        person_id: 0
        for person_id, flow in entries.items()
        if flow.kind is PopulationEventKind.BIRTH
    }


def _exit_rows(
    leavers: Mapping[int, _Person], year: int, ages_due: Mapping[int, int]
) -> _Columns:
    """Write a row, unknown throughout, for each person in the exit year."""
    count = len(leavers)
    ages = [ages_due.get(person_id, _NO_AGE) for person_id in leavers]
    notes = np.array(
        [_EXIT_NOTES[person.exit_kind] for person in leavers.values()],
        dtype=object,
    )
    columns = {
        "person_id": np.array(list(leavers), dtype=np.int64),
        "year": np.full(count, year, dtype=np.int64),
        "age": np.array(ages, dtype=np.int64),
        "weight": np.array(
            [person.weight for person in leavers.values()], dtype=np.float64
        ),
    }
    columns |= {name: np.full(count, np.nan) for name in _AMOUNTS}
    for account in ACCOUNTS:
        columns[f"{account}_origin"] = np.full(count, "unknown", dtype=object)
        columns[f"{account}_note"] = notes
    return columns


def _read(columns: _Columns, position: int, account: str) -> Amount:
    """Say what one row knows of one account."""
    origin = columns[f"{account}_origin"][position]
    note = columns[f"{account}_note"][position]
    if origin == "unknown":
        return Amount(None, None, None, "unknown", origin, note)
    least, most = (float(columns[name][position]) for name in _ENDS[account])
    if least != most:
        return Amount(
            None, least, most, "unknown", origin, "coverage_unresolved"
        )
    if least:
        state = PayState.KNOWN_AMOUNT
    elif columns["age"][position] < FIRST_MODEL_AGE:
        state = PayState.UNDER_15
    else:
        state = PayState.KNOWN_ZERO
    return Amount(least, least, most, state.value, origin, note)


def _only(index: Mapping[int, float], year: int) -> dict[int, float]:
    """Ask an index for one year, once, so that everybody gets one factor.

    A missing year stays missing, and ``on_baseline`` refuses it by name.
    """
    if year not in index:
        return {}
    value = index[year]
    if isinstance(value, np.timedelta64):
        raise EarningsHistoryError(
            "bad_row", "a wage index holds numbers, not lengths of time"
        )
    return {year: value}


def labor_rows(
    frame: pd.DataFrame,
    *,
    origin: str = "projected",
    baseline_index: Mapping[int, float] | None = None,
    law_index: Mapping[int, float] | None = None,
) -> pd.DataFrame:
    """Turn a projected year into rows, or with ``reported`` the opening one.

    ``frame`` is a year's frame after ``apply_earnings``, or the opening frame
    with the survey's pay. All pay becomes ``labor``. Whether it's covered
    isn't known, so covered pay runs from 0 to all of it and the earnings test
    is unknown. A known 0 is 0 in all three, and so is the 0 of a child under
    15. If the survey states pay for such a child, all three are unknown, as
    ``pay_before_15``; a projected year with such pay is refused. The 0 that
    the earnings step writes for older people whose pay it doesn't draw is no
    known 0: it's unknown in all three. ``pay_state`` refuses any other pay
    of theirs, and negative pay at any age. The rows of an odd year still show
    pay that nobody drew as known; the record settles that when it takes them.

    A projected year needs the wage index of the run's baseline and the law's
    own path, by year. ``on_baseline`` moves each amount from one to the other
    once, and ``labor_note`` keeps the factor. An odd year's pay was drawn for
    the year before. The survey's pay follows no law, so it takes neither
    index. Each index is asked once. ``WagePathError`` passes through.
    """
    if not _is_one_of(origin, ("projected", "reported")):
        raise EarningsHistoryError(
            "bad_row", "a frame's origin is projected or reported"
        )
    without = [index is None for index in (baseline_index, law_index)]
    if origin == "projected" and any(without):
        raise EarningsHistoryError(
            "wage_path_missing",
            "a projected year needs the baseline's wage index and the law's",
        )
    if origin == "reported" and not all(without):
        raise EarningsHistoryError(
            "bad_row", "reported pay isn't on an earnings law's wage path"
        )
    if origin == "projected" and not all(
        isinstance(index, Mapping) for index in (baseline_index, law_index)
    ):
        raise EarningsHistoryError(
            "bad_row", "a wage index must be a mapping from year to value"
        )
    if (
        not isinstance(frame, pd.DataFrame)
        or not frame.columns.is_unique
        or frame.columns.nlevels > 1
    ):
        raise EarningsHistoryError(
            "bad_row",
            "a frame must be a DataFrame with each column once, in one level",
        )
    whole = ("person_id", "year", "age")
    needed = (*whole, "weight", "earnings", EARNINGS_DOMAIN_COLUMN)
    missing = [name for name in needed if name not in frame.columns]
    if missing:
        raise EarningsHistoryError("bad_row", f"the frame lacks {missing}")
    for name in whole:
        dtype = str(frame[name].dtype)
        if dtype not in ("int64", "Int64") or frame[name].isna().any():
            raise EarningsHistoryError(
                "bad_row", f"{name} must be int64, or Int64 without gaps"
            )
    for name in ("weight", "earnings"):
        if frame[name].dtype != np.dtype("float64"):
            raise EarningsHistoryError("bad_row", f"{name} isn't float64")
    try:
        in_model = earnings_domain_mask(frame)
    except ValueError as error:
        raise EarningsHistoryError("bad_row", str(error)) from error
    ids, year, age = (frame[name].to_numpy(dtype=np.int64) for name in whole)
    if len(frame):
        _refuse(
            "bad_row",
            ids[year != year.min()].tolist(),
            "a frame of more than one year",
        )
    if origin == "projected" and len(frame):
        this_year = int(year[0])
        drawn_year = this_year - this_year % 2
        baseline_index = _only(baseline_index, this_year)
        law_index = _only(law_index, drawn_year)
    pay = np.full(len(frame), np.nan)
    pay_note = np.full(len(frame), None, dtype=object)
    wrong: dict[int, str] = {}
    for position, (person_id, one_age, amount, modeled) in enumerate(
        zip(
            ids.tolist(),
            age.tolist(),
            frame["earnings"].tolist(),
            in_model.tolist(),
            strict=True,
        )
    ):
        try:
            told = pay_state(one_age, amount, modeled)
        except PayStateError as error:
            if origin == "reported" and error.code == "PAY_UNDER_15":
                pay_note[position] = _PAY_BEFORE_15
            else:
                wrong[person_id] = error.code
            continue
        if told.state is PayState.OUTSIDE_MODEL:
            pay_note[position] = "outside_earnings_law"
        elif told.state is PayState.UNDER_15 or origin == "reported":
            pay[position] = told.amount
        else:
            moved = on_baseline(
                told.amount,
                this_year,
                drawn_year=drawn_year,
                law_index=law_index,
                baseline_index=baseline_index,
            )
            pay[position] = moved.pay
            pay_note[position] = f"wage_index_factor={moved.factor!r}"
    _refuse("bad_row", wrong, f"pay_state says {sorted(set(wrong.values()))}")
    known = ~np.isnan(pay)
    known_zero = known & (pay == 0)
    why_unknown = np.where(known, None, pay_note)
    pay_origin = np.where(known, origin, "unknown")
    columns = {
        "person_id": ids,
        "year": year,
        "age": age,
        "weight": frame["weight"].to_numpy(copy=True),
        "labor": pay,
        "covered_least": np.where(known, 0.0, np.nan),
        "covered_most": pay,
        "earnings_test": np.where(known_zero, pay, np.nan),
        "labor_origin": pay_origin,
        "covered_origin": pay_origin,
        "earnings_test_origin": np.where(known_zero, origin, "unknown"),
        "labor_note": pay_note,
        "covered_note": why_unknown,
        "earnings_test_note": np.where(
            known & ~known_zero, "earnings_test_unresolved", why_unknown
        ),
    }
    rows = _as_table(columns)
    _checked_rows(rows)
    return rows


def _as_table(columns: Mapping[str, np.ndarray]) -> pd.DataFrame:
    """Copy columns into a DataFrame, texts as plain objects.

    ``age`` is ``Int64``, because one that nobody told is missing.
    """
    table = pd.DataFrame(
        {
            name: pd.Series(
                columns[name],
                dtype=object if name in _TEXTS else None,
                copy=True,
            )
            for name in ROW_COLUMNS
        }
    )
    table["age"] = _ages(table["age"])
    return table


def _ages(values: object) -> pd.Series:
    """Show an age that nobody told as missing."""
    ages = pd.Series(values, dtype="Int64")
    return ages.mask(ages == _NO_AGE)


def _text_digest(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


def _rows_from_text(values: object) -> pd.DataFrame:
    """Read the rows of one saved year; anything odd raises on the way."""
    rows = pd.DataFrame(values, columns=list(ROW_COLUMNS), dtype=object)
    for name in _WHOLE:
        # Only the record's own rows can lack an age.
        rows[name] = rows[name].astype("Int64" if name == "age" else "int64")
    for name in _FLOATS:
        rows[name] = pd.Series(
            [
                math.nan if value is None else float.fromhex(value)
                for value in rows[name]
            ],
            dtype="float64",
        )
    return rows


@dataclass(frozen=True, eq=False, repr=False)
class EarningsHistory:
    """An immutable yearly record; get one from ``start`` or ``from_json``."""

    run_id: str
    first_year: int
    last_year: int
    _years: tuple[_Columns, ...]
    _people: Mapping[int, _Person]

    @classmethod
    def start(cls, rows: pd.DataFrame, *, run_id: str) -> EarningsHistory:
        """Open a record with everybody's rows for its first year.

        If that's an odd year, projected pay at 15 is unknown, and so is a
        projected 0 of somebody older, as nothing in the record shows that
        anybody drew it.
        """
        if not _readable(run_id):
            raise EarningsHistoryError("bad_row", "a run_id can't be empty")
        columns = _checked_rows(rows)
        if not len(columns["person_id"]):
            raise EarningsHistoryError("bad_row", "a record opens with people")
        year = int(columns["year"][0])
        people = {
            person_id: _Person(weight)
            for person_id, weight in zip(
                columns["person_id"].tolist(),
                columns["weight"].tolist(),
                strict=True,
            )
        }
        return cls(run_id, year, year, (_settled(columns, year),), people)

    def append(
        self,
        rows: pd.DataFrame,
        *,
        year: int,
        events: Iterable[FlowEvent] = (),
    ) -> EarningsHistory:
        """Return a new record that also holds the next year.

        ``rows`` covers everybody who's here at the end of the year; a row for
        somebody who left in it is welcome too. Whoever left without one gets
        a row that's unknown throughout. ``events`` holds the year's entries
        and exits. An age rises by one a year, from 0 at a birth. In an odd
        year, projected pay at 15 becomes unknown. So does a projected 0 of
        somebody older that repeats an unknown amount, or whose owner has just
        come.
        """
        if not _is_whole(year) or year != self.last_year + 1:
            raise EarningsHistoryError(
                "year_skipped", f"the next year is {self.last_year + 1}"
            )
        year = int(year)
        columns = _checked_rows(rows, year)
        entries, exits = _checked_events(events, year)
        given = dict(
            zip(
                columns["person_id"].tolist(),
                columns["weight"].tolist(),
                strict=True,
            )
        )
        gone = {
            person_id
            for person_id, person in self._people.items()
            if person.exit_year is not None
        }
        here = self._people.keys() - gone
        _refuse(
            "person_returned",
            (given.keys() | entries.keys()) & gone,
            "a row or an entry after an exit",
        )
        _refuse(
            "bad_event", entries.keys() & here, "an entry of a person here"
        )
        around = here | entries.keys()
        _refuse("bad_event", exits.keys() - around, "an exit of nobody here")
        _refuse(
            "person_unannounced",
            given.keys() - around,
            "a row without an entry",
        )
        _refuse(
            "person_missing",
            around - given.keys() - exits.keys(),
            "neither a row nor an exit",
        )
        ages_due = _ages_due(entries, self._years[-1])
        _refuse(
            "bad_row",
            [
                person_id
                for person_id, age in zip(
                    columns["person_id"].tolist(),
                    columns["age"].tolist(),
                    strict=True,
                )
                if age != ages_due.get(person_id, age)
            ],
            "an age must rise by one a year, from 0 at a birth",
        )

        people = dict(self._people)
        for person_id, flow in entries.items():
            people[person_id] = _Person(flow.weight + 0.0, year, flow.kind)
        _refuse(
            "weight_changed",
            [
                person_id
                for person_id, weight in (
                    *given.items(),
                    *((who, flow.weight) for who, flow in exits.items()),
                )
                if weight != people[person_id].weight
            ],
            "a weight stays the same for life",
        )
        for person_id, flow in exits.items():
            people[person_id] = people[person_id]._replace(
                exit_year=year, exit_kind=flow.kind
            )
        written = _exit_rows(
            {who: people[who] for who in exits.keys() - given.keys()},
            year,
            ages_due,
        )
        merged = {
            name: np.concatenate([columns[name], written[name]])
            for name in ROW_COLUMNS
        }
        return type(self)(
            self.run_id,
            self.first_year,
            year,
            (*self._years, _settled(merged, year, self._years[-1])),
            people,
        )

    def amount(self, person_id: int, year: int, account: str) -> Amount:
        """Say what's known of one account of one person in one year."""
        if not _is_one_of(account, ACCOUNTS):
            raise EarningsHistoryError(
                "not_recorded", f"the accounts are {ACCOUNTS}"
            )
        if not _is_whole(year) or not (
            self.first_year <= year <= self.last_year
        ):
            raise EarningsHistoryError(
                "not_recorded",
                f"the years are {self.first_year} to {self.last_year}",
            )
        if not _is_whole(person_id) or person_id not in self._people:
            raise EarningsHistoryError(
                "not_recorded",
                "the record doesn't hold this person",
                [person_id] if _is_whole(person_id) else (),
            )
        person = self._people[person_id]
        if person.entry_year is not None and year < person.entry_year:
            state, note = _BEFORE[person.entry_kind]
            return Amount(None, None, None, state, None, note)
        if person.exit_year is not None and year > person.exit_year:
            state, note = _AFTER[person.exit_kind]
            return Amount(None, None, None, state, None, note)
        columns = self._years[year - self.first_year]
        position = int(np.searchsorted(columns["person_id"], person_id))
        return _read(columns, position, account)

    def table(self) -> pd.DataFrame:
        """Copy all rows, by year and person."""
        return _as_table(
            {
                name: np.concatenate(
                    [columns[name] for columns in self._years]
                )
                for name in ROW_COLUMNS
            }
        )

    def counts(self) -> pd.DataFrame:
        """Count people and weight by year, age, account and what's known.

        ``note`` tells unknown amounts apart and is None for known ones.
        """
        found = []
        for year, columns in enumerate(self._years, self.first_year):
            weights = columns["weight"].tolist()
            ages = columns["age"].tolist()
            for account in ACCOUNTS:
                groups: dict[tuple[int, str, str, str], list[float]] = {}
                for position, weight in enumerate(weights):
                    told = _read(columns, position, account)
                    note = told.note if told.state == "unknown" else ""
                    group = (ages[position], told.state, told.origin, note)
                    groups.setdefault(group, []).append(weight)
                for (age, state, origin, note), members in sorted(
                    groups.items()
                ):
                    found.append(
                        (
                            year,
                            age,
                            account,
                            state,
                            origin,
                            note or None,
                            len(members),
                            math.fsum(members),
                        )
                    )
        names = ("year", "age", "account", "state", "origin", "note")
        counts = pd.DataFrame(
            found, columns=[*names, "people", "weight"], dtype=object
        )
        counts["age"] = _ages(counts["age"])
        return counts.astype(
            {"year": "int64", "people": "int64", "weight": "float64"}
        )

    def to_json(self) -> str:
        """Write the whole record as one text, floats as ``float.hex()``."""
        events: dict[int, list[list[object]]] = {}
        for person_id, person in sorted(self._people.items()):
            for year, kind in (
                (person.entry_year, person.entry_kind),
                (person.exit_year, person.exit_kind),
            ):
                if kind is not None:
                    events.setdefault(year, []).append([person_id, kind.value])
        years = []
        for year, columns in enumerate(self._years, self.first_year):
            values = {name: columns[name].tolist() for name in ROW_COLUMNS}
            values["age"] = [
                None if age == _NO_AGE else age for age in values["age"]
            ]
            for name in _FLOATS:
                values[name] = [
                    None if math.isnan(value) else value.hex()
                    for value in values[name]
                ]
            years.append(
                {
                    "year": year,
                    "events": events.get(year, []),
                    "rows": list(zip(*values.values(), strict=True)),
                }
            )
        document = {
            "schema": _SCHEMA,
            "run_id": self.run_id,
            "columns": ROW_COLUMNS,
            "years": years,
        }
        return json.dumps(
            document, sort_keys=True, separators=(",", ":"), allow_nan=False
        )

    @property
    def digest(self) -> str:
        """The SHA-256 of the record's text."""
        return _text_digest(self.to_json())

    @classmethod
    def from_json(
        cls, text: str, *, expected_digest: str | None = None
    ) -> EarningsHistory:
        """Load a record by building it again, year by year.

        Only a text that ``to_json`` would write is taken, letter for letter;
        ``expected_digest`` shows whether it is still the same one. A text
        whose rows or events break a rule is refused with that rule's reason.
        """

        def refuse(detail: str) -> EarningsHistoryError:
            return EarningsHistoryError("bad_text", detail)

        if not isinstance(text, str):
            raise refuse("a saved record is a text")
        try:
            if expected_digest not in (None, _text_digest(text)):
                raise refuse("the text has another digest")
            document = json.loads(text)
            if set(document) != {"schema", "run_id", "columns", "years"}:
                raise refuse("the text has other fields")
            if document["schema"] != _SCHEMA or document["columns"] != list(
                ROW_COLUMNS
            ):
                raise refuse("the text has another schema or other columns")
            history = None
            for saved in document["years"]:
                rows = _rows_from_text(saved["rows"])
                if history is None:
                    history = cls.start(rows, run_id=document["run_id"])
                    continue
                history = history._append_saved(rows, saved)
        except EarningsHistoryError:
            raise
        except (
            KeyError,
            OverflowError,
            RecursionError,
            TypeError,
            ValueError,
        ):
            # The cause would show a person's number or weight.
            raise refuse("the text can't be read as a record") from None
        if history is None or history.to_json() != text:
            raise refuse("the text isn't what this record would write")
        return history

    def _append_saved(
        self, rows: pd.DataFrame, saved: Mapping[str, object]
    ) -> EarningsHistory:
        """Append a saved year; the record writes its own exit rows again."""
        weights = dict(
            zip(
                rows["person_id"].tolist(),
                rows["weight"].tolist(),
                strict=True,
            )
        )
        events = []
        for person_id, name in saved["events"]:
            kind = PopulationEventKind(name)
            events.append(
                FlowEvent(
                    person_id,
                    saved["year"],
                    kind,
                    weights[person_id],
                    ENTRY_KINDS.get(kind),
                )
            )
        own = (rows["labor_origin"] == "unknown") & rows["labor_note"].isin(
            list(_EXIT_NOTES.values())
        )
        return self.append(
            rows.loc[~own.to_numpy(dtype=bool)],
            year=saved["year"],
            events=events,
        )
