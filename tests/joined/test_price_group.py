"""Tests of one group's months. Everybody and every amount is made up."""

import random
import sys
from datetime import date
from fractions import Fraction
from pathlib import Path
from types import MappingProxyType, SimpleNamespace

import pandas as pd
import pytest

from populace_dynamics.claiming import months_early, months_late
from populace_dynamics.joined.lives_book import Book
from populace_dynamics.joined.price_group import (
    GroupYear,
    Lives,
    Opening,
    StandInRecords,
    answer,
    price_group,
    record_groups,
)
from populace_dynamics.joined.run_calendar import (
    JoinedRunError,
    cohort_year,
    month_index,
    month_reached,
)
from populace_dynamics.joined.yearly_table import empty_rows
from populace_dynamics.ss.params import SSAParameters
from populace_dynamics.track_b.gross_benefits import (
    Beneficiary,
    FamilyKind,
    HouseholdRecord,
    Role,
    SavingsClauseGuard,
    WorkerRecord,
    YearMonth,
    household_month_outcome,
    record_state,
)

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from joined_run_invented import families  # noqa: E402
from joined_run_invented import price as pricing  # noqa: E402

START = month_index(2024, 12)


def table(name, *rows):
    """The rows as the table ``name``, in its types."""
    empty = empty_rows(name)
    if not rows:
        return empty
    return pd.DataFrame(rows, columns=list(empty)).astype(empty.dtypes)


# A small world --------------------------------------------------------------


def made_up_law():
    """The full retirement ages of 416(l), and flat wages from 1978 on."""
    wages = {year: 86_928.0 for year in range(1978, 2101)}
    wages |= dict.fromkeys(range(1951, 1978), 9_779.44)
    ages = [(1900, 780), *((1938 + n, 782 + 2 * n) for n in range(5))]
    ages += [(1943, 792), *((1955 + n, 794 + 2 * n) for n in range(6))]
    credits = [
        *((1900, 0.01), (1917, 0.03), (1925, 0.035), (1927, 0.04)),
        *((1929, 0.045), (1931, 0.05), (1933, 0.055), (1935, 0.06)),
        *((1937, 0.065), (1939, 0.07), (1941, 0.075), (1943, 0.08)),
    ]
    return SSAParameters(
        nawi=wages,
        wage_base={1951: 1e9},
        pia_factors=(0.9, 0.32, 0.15),
        fra_months_by_birth_year=ages,
        early_monthly_rates=(5 / 900, 5 / 1200),
        early_first_bracket_months=36,
        delayed_credit_by_birth_year=credits,
        pe_us_revision="made up",
    )


LAW = made_up_law()


def month(when):
    return None if when is None else month_index(*when)


def who(born, *parents, plan=None, dies=None, arrives=None, leaves=None):
    """One person. ``plan`` is an age in months or a word."""
    parents = (*parents, None, None)[:2]
    drawn = isinstance(plan, int)
    return {
        "born": date(*(*born, 2)[:3]),
        "cells": (
            *("female", 1.0, "incumbent", *parents, 2024, "never_married"),
            *(None, None, month(arrives), month(leaves), month(dies)),
            *("drawn" if drawn else plan, plan if drawn else None, None),
        ),
    }


def book_of(
    people, marriages=(), periods=(), partner_deaths=(), pay=(), last=2100
):
    """``marriages`` are (one, other, start, end, how it ended)."""
    rows = []
    for one, other, start, *rest in marriages:
        end, ended = rest or (None, "")
        cells = (month(start), month(end), ended, True)
        rows += [(one, other, *cells), (other, one, *cells)]
    return Book(
        people=table(
            "people",
            *(
                (i, p["born"].year, p["born"].month, p["born"].day, False)
                + p["cells"]
                for i, p in people.items()
            ),
        ),
        disability_periods=table(
            "disability_periods",
            *(
                (
                    *(i, month(award), month(award), month(end)),
                    "recovery" if end else "",
                    "given",
                )
                for i, award, end in periods
            ),
        ),
        homes=empty_rows("homes"),
        marriages=table("marriages", *rows),
        events=table(
            "events",
            *(
                (when[0], month(when), "partner_death", i, None, "given")
                for i, when in partner_deaths
            ),
        ),
        pay=table("past_pay", *pay),
        known_through=month((last, 12)),
    )


class Full:
    """New records from given full benefits, or texts."""

    def __init__(self, book, **more):
        self.people = book.people.set_index("person_id")
        self.periods = book.disability_periods
        self.full = more.get("full", {})
        self.aime = more.get("aime", 4_000)
        self.insured = more.get("insured", "fully")
        self.later = more.get("later", {})
        self.each_january = more.get("january", {})
        self.asked = []

    def new(self, person_id, event, month):
        self.asked.append((person_id, event, month))
        ended = self.periods[self.periods["person_id"] == person_id]
        if (ended["end_month"] <= month).any():
            return "ended_disability_period"
        full = self.full.get(person_id, "not_insured")
        full = full.get(event, "not_insured") if type(full) is dict else full
        if isinstance(full, str):
            return full
        born = self.people.loc[person_id]
        born = date(born.birth_year, born.birth_month, born.birth_day)
        first = self.later.get(person_id, month)
        year, age = cohort_year(born), first - month_reached(born, 0)
        kinds = {"claim": "retirement", "award": "disability"}
        eligible = year + 62
        if event != "claim":
            eligible = min(eligible, month // 12)
        return {
            "worker_id": person_id,
            "basis": "career",
            "kind": kinds.get(event, "survivor"),
            "eligibility_year": eligible,
            "eligibility_dimes": round(10 * full),
            "aime": self.aime,
            "first_month": first,
            "reduction_months": (
                months_early(age, year, LAW) if event == "claim" else 0
            ),
            "credit_months": (
                0 if event == "award" else months_late(age, year, LAW)
            ),
            "first_disability_month": month if event == "award" else None,
            "insured": self.insured,
        }

    def january(self, row, year):
        self.asked.append((row["worker_id"], "january", year))
        found = self.each_january.get((row["worker_id"], year), {})
        return found if isinstance(found, str) else row | found


def record(
    worker,
    full,
    first,
    *,
    kind="retirement",
    eligible=2015,
    aime=None,
    early=0,
    late=0,
    disabled=None,
    insured="fully",
):
    """A row of ``records``, from the full benefit without any increase."""
    return (
        *(worker, "file", kind, eligible, round(10 * full), aime),
        *(month(first), early, late, month(disabled), insured),
    )


def opening(records=(), amounts=(), places=(), closed=()):
    return Opening(
        records=table("records", *records),
        file_amounts=table("file_amounts", *amounts),
        places=table("places", *places),
        closed_rights=table("closed_rights", *closed),
    )


def rises(**percents):
    """No increase but the given ones, such as ``y2025=2.8``."""
    found = dict.fromkeys(range(1983, 2101), Fraction(0))
    return found | {
        int(year[1:]): Fraction(str(value)) for year, value in percents.items()
    }


class Priced:
    def __init__(self, years, last=(2034, 12)):
        self.years, self.last = tuple(years), month(last)
        for name in ("amounts", "record_months", "rules_used"):
            tables = [getattr(year, name) for year in self.years]
            setattr(self, name, pd.concat(tables, ignore_index=True))
        self.found = {}
        for row in self.amounts.itertuples(index=False):
            due = None if pd.isna(row.due_dimes) else int(row.due_dimes) / 10
            due = row.reason if due is None else due
            worker = None if pd.isna(row.worker_id) else int(row.worker_id)
            key = "file" if row.source == "file" else worker
            self.found.setdefault((row.person_id, row.benefit_month), {})[
                key
            ] = due

    def of(self, person, when):
        """What a person is due in a month: worker or "file" to dollars."""
        return self.found.get((person, month(when)), {})

    def spans(self, person):
        """Each different answer with its first and last month.

        Without the rights that pay nothing.
        """
        out = []
        for now in range(START, self.last + 1):
            due = self.found.get((person, now), {})
            due = {key: cell for key, cell in due.items() if cell != 0}
            if out and out[-1][2] == due:
                out[-1][1] = now
            else:
                out.append([now, now, due])
        text = "{}-{:02d}".format
        return [
            (text(a // 12, a % 12 + 1), text(b // 12, b % 12 + 1), due)
            for a, b, due in out
            if due
        ]

    def touched(self, rule):
        rows = self.rules_used[self.rules_used["rule"] == rule]
        return {
            row.person_id: (row.first_month // 12, row.first_month % 12 + 1)
            for row in rows.itertuples(index=False)
        }


def pay(book, new=None, start=None, last=(2045, 12), **more):
    return Priced(
        price_group(
            more.get("people", book.people["person_id"].tolist()),
            Lives.of(book),
            start or opening(),
            new or Full(book),
            law_name="today",
            law=LAW,
            increases=more.get("increases", rises()),
            months_paid_after_recovery=more.get("after", 2),
            last=month(last),
        ),
        last,
    )


# Lives by hand --------------------------------------------------------------


def test_a_couple_from_claim_to_widowhood():
    people = {
        1: who((1965, 4), plan=744, dies=(2038, 9)),
        2: who((1965, 4), plan=744),
    }
    book = book_of(people, [(1, 2, (1990, 1), (2038, 9), "death")])
    paid = pay(book, Full(book, full={1: 2_000, 2: 720}), last=(2040, 12))
    assert paid.spans(1) == [("2027-04", "2038-08", {1: 1_400})]
    # (1,000 - 720) x 65% = 182; 82.5% of 2,000 is her limit, less 504.
    assert paid.spans(2) == [
        ("2027-04", "2038-08", {2: 504, 1: 182}),
        ("2038-09", "2040-12", {2: 504, 1: 1_146}),
    ]


def test_a_right_that_pays_nothing_has_a_row_of_0():
    people = {1: who((1965, 4), plan=744), 2: who((1965, 4), plan=744)}
    book = book_of(people, [(1, 2, (1990, 1))])
    paid = pay(book, Full(book, full={1: 2_000, 2: 720}), last=(2027, 12))
    assert paid.of(1, (2027, 4)) == {1: 1_400, 2: 0}


def test_a_family_whose_father_dies_unclaimed():
    children = {
        3: who((2014, 3), 1, 2),
        4: who((2017, 9), 1, 2),
        5: who((2021, 6), 1, 2),
    }
    people = {
        1: who((1984, 1), dies=(2030, 5)),
        2: who((1986, 8)),
        **children,
    }
    book = book_of(people, [(1, 2, (2012, 1), (2030, 5), "death")])
    paid = pay(book, Full(book, full={1: 2_000}), last=(2050, 12))
    assert paid.spans(2) == [
        ("2030-05", "2032-02", {1: 750}),
        ("2032-03", "2035-08", {1: 1_000}),
        ("2035-09", "2037-05", {1: 1_500}),
        ("2046-08", "2050-12", {1: 1_430}),
    ]
    assert paid.spans(5) == [
        ("2030-05", "2032-02", {1: 750}),
        ("2032-03", "2035-08", {1: 1_000}),
        ("2035-09", "2039-05", {1: 1_500}),
    ]
    assert paid.spans(3) == [("2030-05", "2032-02", {1: 750})]
    record_months = paid.record_months
    assert record_months["benefit_month"].tolist() == list(
        range(month((2030, 5)), month((2050, 12)) + 1)
    )
    assert set(record_months["record_kind"]) == {"survivor"}
    assert (record_months["people"] == 0).sum() == 86
    assert record_months["reason"].isna().all()
    assert paid.touched("widow_claims_at_once") == {2: (2046, 8)}


def test_credits_of_a_year_count_from_january():
    book = book_of({1: who((1962, 2), plan=12 * 67 + 6)})
    paid = pay(book, Full(book, full={1: 2_000}), last=(2031, 1))
    assert paid.spans(1) == [
        ("2029-08", "2029-12", {1: 2_000}),
        ("2030-01", "2031-01", {1: 2_080}),
    ]


class ClaimedBefore(Full):
    def new(self, person_id, event, month):
        found = super().new(person_id, event, month)
        return "award_after_early_claim" if event == "award" else found


def test_an_award_after_an_early_claim_refuses_the_record():
    people = {1: who((1965, 1), plan=744), 2: who((2020, 1), 1)}
    book = book_of(people, periods=[(1, (2029, 3), None)])
    paid = pay(book, ClaimedBefore(book, full={1: 2_000}), last=(2040, 1))
    refused = {1: "award_after_early_claim"}
    assert paid.spans(1) == [
        ("2027-01", "2029-02", {1: 1_400}),
        ("2029-03", "2040-01", refused),
    ]
    assert paid.spans(2) == [
        ("2027-01", "2029-02", {1: 1_000}),
        ("2029-03", "2037-12", refused),
    ]
    late = paid.record_months["benefit_month"] >= month((2029, 3))
    reasons = paid.record_months["reason"]
    assert (reasons[late] == refused[1]).all() and reasons[~late].isna().all()


def test_never_counts_as_a_claim_of_a_spouses_benefit():
    people = {
        1: who((1959, 4), plan=12 * 66 + 10),
        2: who((1952, 6), plan="never"),
    }
    book = book_of(people, [(1, 2, (1980, 1))])
    paid = pay(book, Full(book, full={1: 2_000}), last=(2028, 1))
    assert paid.spans(2) == [("2026-02", "2028-01", {1: 1_000})]
    assert paid.touched("never_means_no_own_benefit") == {2: (2026, 2)}


def two_former_wives():
    people = {
        1: who((1965, 1), plan=804, dies=(2035, 7)),
        2: who((1965, 1), plan=804),
        3: who((1965, 1), plan=804),
        4: who((1980, 1)),
        5: who((2022, 1), 1, 4),
    }
    return book_of(
        people,
        [
            (1, 2, (1985, 1), (1996, 1), "divorce"),
            (1, 3, (1997, 1), (2008, 1), "divorce"),
            (1, 4, (2010, 1), (2035, 7), "death"),
        ],
    )


def test_former_wives_are_paid_outside_the_maximum():
    book = two_former_wives()
    paid = pay(book, Full(book, full={1: 2_000}), last=(2036, 1))
    assert paid.spans(1) == [("2032-01", "2035-06", {1: 2_000})]
    for former in (2, 3):
        assert paid.spans(former) == [
            ("2032-01", "2035-06", {1: 1_000}),
            ("2035-07", "2036-01", {1: 2_000}),
        ]
    for one in (4, 5):
        assert paid.spans(one) == [
            ("2032-01", "2035-06", {1: 500}),
            ("2035-07", "2036-01", {1: 1_500}),
        ]
    now = paid.amounts[paid.amounts["benefit_month"] == month((2032, 1))]
    assert now["due_dimes"].sum() == 50_000
    assert set(now["worker_id"]) == {1}


def test_the_groups_of_records():
    groups = record_groups(two_former_wives())
    assert groups.dtypes.tolist() == ["int64", "int64"]
    assert groups.values.tolist() == [[1, 1], [2, 1], [3, 1], [4, 1], [5, 5]]
    # Two parents who never married share a record through their child.
    people = {
        7: who((1990, 1)),
        8: who((1990, 1)),
        2: who((2020, 1), 8, 7),
        3: who((2021, 1), 8),
    }
    found = record_groups(book_of(people)).values.tolist()
    assert found == [[2, 2], [3, 3], [7, 7], [8, 7]]


# From the file --------------------------------------------------------------


def survivor(one, dollars, role="adult", last=None, care=None):
    return (
        *(one, "survivors", role, dollars, None, care, month(last)),
        "record_unknown",
    )


def dependent(one, dollars, role="adult", worker=None, last=None):
    reason = "record_unknown" if worker is None else "amount_does_not_fit"
    return (
        *(one, "dependents", role, dollars, worker, None, month(last)),
        reason,
    )


def own_dollars(one, dollars, reason="two_worker_amounts"):
    return (one, "own", "worker", dollars, None, None, None, reason)


def disabled_father(dies=(2030, 5)):
    people = {
        1: who((1980, 6), dies=dies),
        2: who((1982, 6)),
        3: who((2015, 6), 1, 2),
    }
    book = book_of(
        people,
        [(1, 2, (2010, 1), *((dies, "death") if dies else ()))],
        [(1, (2022, 3), (2027, 4))],
    )
    disabled = {
        "kind": "disability",
        "eligible": 2021,
        "aime": 2_100,
        "disabled": (2022, 3),
    }
    start = opening(
        [record(1, 1_600, (2022, 3), **disabled)],
        places=[
            (1, 2, "spouse_child_in_care", 0, None, 3, None),
            (1, 3, "child", 0, None, None, None),
        ],
    )
    return book, start


def test_a_disability_that_ends():
    book, start = disabled_father()
    ask = Full(book)
    paid = pay(book, ask, start, last=(2031, 12))
    refused = {1: "ended_disability_period"}
    assert paid.spans(1) == [("2024-12", "2027-06", {1: 1_600})]
    for one, last in ((2, "2031-05"), (3, "2031-12")):
        assert paid.spans(one) == [
            ("2024-12", "2027-06", {1: 92.50}),
            ("2030-05", last, refused),
        ]
    assert (1, "death", month((2030, 5))) in ask.asked
    assert paid.touched("months_paid_after_recovery") == {1: (2027, 5)}
    months = paid.record_months.set_index("benefit_month")
    assert len(months) == 7 * 12 + 1
    gap = months.loc[month((2027, 7)) : month((2030, 4))]
    assert set(gap["people"]) == {0} and gap["reason"].isna().all()
    assert set(gap["record_kind"]) == {"disability"}
    dead = months.loc[month((2030, 5)) :]
    assert set(dead["reason"]) == {refused[1]}
    assert set(dead["record_kind"]) == {"survivor"}


@pytest.mark.parametrize("dies", [(2027, 5), (2027, 6)])
def test_a_death_between_a_recovery_and_the_last_benefit(dies):
    book, start = disabled_father(dies)
    ask = Full(book)
    paid = pay(book, ask, start, last=(2027, 8))
    assert (1, "death", month(dies)) in ask.asked
    assert paid.of(2, dies) == {1: "ended_disability_period"}


@pytest.mark.parametrize(
    ("day", "since"), [(1, (2026, 10)), (2, (2027, 1)), (3, (2027, 1))]
)
def test_full_retirement_age_of_a_birth_on_new_years_day(day, since):
    """Born on 1 January 1960 is 66 and 10 months for 1959, a day before."""
    book = book_of({1: who((1960, 1, day))}, (), [(1, (2020, 1), None)])
    cells = {"kind": "disability", "eligible": 2019, "aime": 900}
    start = opening([record(1, 400, (2020, 1), disabled=(2020, 1), **cells)])
    paid = pay(book, None, start, last=(2027, 9))
    assert paid.spans(1) == [("2024-12", "2027-09", {1: 400})]
    for table_ in (paid.amounts, paid.record_months):
        retired = table_[table_["record_kind"] == "retirement"]
        assert retired["benefit_month"].min() == month(since)


def test_a_claim_planned_during_a_disability_waits_for_its_end():
    book = book_of(
        {1: who((1964, 3), plan=744)}, (), [(1, (2020, 1), (2027, 4))]
    )
    cells = {"kind": "disability", "eligible": 2019, "aime": 900}
    start = opening([record(1, 400, (2020, 1), disabled=(2020, 1), **cells)])
    ask = Full(book, full={1: 400})
    paid = pay(book, ask, start, last=(2027, 9))
    assert paid.spans(1) == [
        ("2024-12", "2027-06", {1: 400}),
        ("2027-07", "2027-09", {1: "ended_disability_period"}),
    ]
    claims = [asked for asked in ask.asked if asked[1] == "claim"]
    assert claims == [(1, "claim", month((2027, 7)))]


@pytest.mark.parametrize(("after", "last"), [(0, "04"), (2, "06"), (3, "07")])
def test_the_months_after_a_recovery_are_a_choice(after, last):
    book, start = disabled_father()
    paid = pay(book, None, start, last=(2028, 1), after=after)
    assert paid.spans(1) == [("2024-12", f"2027-{last}", {1: 1_600})]


def test_an_own_benefit_comes_off_the_file_amount():
    # A claim in the month of 63: 48 months early.
    book = book_of({1: who((1963, 3), plan=756)})
    ask = Full(book, full={1: 389.20})
    start = opening(amounts=[survivor(1, 900)])
    increases = rises(y2024=2.5, y2025=2.8)
    paid = pay(book, ask, start, last=(2026, 11), increases=increases)
    assert paid.spans(1) == [
        ("2024-12", "2025-11", {"file": 922.50}),
        ("2025-12", "2026-02", {"file": 948.30}),
        ("2026-03", "2026-11", {1: 300, "file": 648.30}),
    ]
    rule = "own_benefit_first_off_the_file_amount"
    assert paid.touched(rule) == {1: (2026, 3)}
    file = paid.amounts[paid.amounts["source"] == "file"]
    assert set(file["record_kind"]) == {"survivor"}
    assert file["worker_id"].isna().all() and set(file["role"]) == {"adult"}


def test_each_december_raises_a_file_amount_exactly():
    # 100 x 1.025 x 1.028 x 1.036 is 109.163, and 109.0 if cut each time.
    book = book_of({1: who((1950, 1))})
    increases = rises(y2024=2.5, y2025=2.8, y2026=3.6)
    start = opening(amounts=[survivor(1, 100)])
    paid = pay(book, None, start, last=(2026, 12), increases=increases)
    assert paid.of(1, (2026, 12)) == {"file": 109.10}


@pytest.mark.parametrize("first", [(2013, 1), None])
@pytest.mark.parametrize(
    ("hers", "due"), [((), {1: 700}), ((700,), {1: 210, 2: 525})]
)
def test_a_spouses_place_keeps_its_reduction(first, hers, due):
    """48 months early: half of 2,000, less her own 700, less 30 percent."""
    people = {1: who((1949, 7), plan="file"), 2: who((1951, 1), plan="file")}
    book = book_of(people, [(1, 2, (1980, 1))])
    start = opening(
        [
            record(1, 2_000, (2012, 7), eligible=2011, early=36),
            *(
                record(2, full, (2013, 1), eligible=2013, early=48)
                for full in hers
            ),
        ],
        places=[(1, 2, "spouse", 48, month(first), None, bool(hers) or None)],
        closed=[(2, 1, "spouse")] if hers else [],
    )
    paid = pay(book, None, start, last=(2026, 1))
    assert paid.spans(2) == [("2024-12", "2026-01", due)]


def test_a_disabled_wife_keeps_the_place_that_the_file_gives():
    people = {
        1: who((1950, 7), plan="file", dies=(2026, 3)),
        2: who((1970, 7)),
        3: who((2015, 1), 1, 2),
        4: who((2025, 2), 1, 2),
    }
    links = [(1, 2, (2000, 1), (2026, 3), "death")]
    book = book_of(people, links, [(2, (2020, 9), None)])
    start = opening(
        [
            record(1, 2_000, (2016, 7), eligible=2012),
            record(
                *(2, 700, (2020, 9)),
                **{"kind": "disability", "eligible": 2020, "aime": 900},
                disabled=(2020, 9),
            ),
        ],
        places=[(1, 2, "spouse_child_in_care", 0, None, 3, True)],
        closed=[(1, 3, "child"), (2, 3, "child")],
    )
    paid = pay(book, None, start, last=(2026, 12))
    assert paid.spans(2)[0] == ("2024-12", "2025-01", {2: 700, 1: 300})
    # The baby is on both records, and the payment rules refuse that.
    assert paid.of(2, (2025, 2))[1] == "combined_family_maximum"
    # A mother's 1,500 is above her 700, and nobody has asked for it.
    assert paid.of(2, (2026, 3))[2] == "disabled_on_another_record"


def test_a_file_amount_never_falls_below_0():
    book = book_of({1: who((1963, 3), plan=756)})
    start = opening(amounts=[survivor(1, 200)])
    paid = pay(book, Full(book, full={1: 400}), start, last=(2026, 4))
    assert paid.of(1, (2026, 4)) == {1: 300, "file": 0}


@pytest.mark.parametrize(
    ("born", "then"),
    [
        ((1964, 3), [("2027-07", "2027-12", {"file": 1_300})]),
        ((1972, 3), []),
    ],
)
def test_an_ended_own_benefit_goes_back_onto_the_file_amount(born, then):
    book = book_of({1: who(born)}, periods=[(1, (2020, 1), (2027, 4))])
    disabled = {"kind": "disability", "eligible": 2019, "aime": 900}
    start = opening(
        [record(1, 400, (2020, 1), disabled=(2020, 1), **disabled)],
        [survivor(1, 900)],
    )
    paid = pay(book, None, start, last=(2027, 12))
    both = ("2024-12", "2027-06", {1: 400, "file": 900})
    assert paid.spans(1) == [both, *then]
    rule = "ended_benefit_back_onto_the_file_amount"
    assert paid.touched(rule) == {1: (2027, 7)}


@pytest.mark.parametrize(
    ("full", "last_row"), [(1_600, {1: 1_600}), (1_000, {"file": 1_200})]
)
def test_only_the_larger_of_a_file_amount_and_a_new_one(full, last_row):
    people = {
        1: who((1950, 3), plan="file", dies=(2025, 5)),
        2: who((1952, 3), plan="never"),
    }
    book = book_of(people, [(1, 2, (2000, 1), (2025, 5), "death")])
    start = opening(
        [record(1, full, (2016, 3), eligible=2012)],
        [survivor(2, 1_200), dependent(2, 700, worker=1)],
    )
    paid = pay(book, None, start, last=(2026, 12))
    before = paid.amounts[
        (paid.amounts["benefit_month"] == START)
        & (paid.amounts["person_id"] == 2)
    ]
    assert before[["record_kind", "due_dimes"]].values.tolist() == [
        ["survivor", 12_000],
        ["retirement", 7_000],
    ]
    assert paid.spans(2)[1:] == [("2025-05", "2026-12", last_row)]
    assert paid.touched("larger_amount_alone") == {2: (2025, 5)}
    rule = "file_amount_ends_with_the_worker"
    assert paid.touched(rule) == {2: (2025, 5)}


@pytest.mark.parametrize("claims", [False, True])
def test_a_childs_file_amount_and_the_fathers_record(claims):
    people = {
        1: (
            who(
                (1963, 5), **({"plan": 744} if claims else {"dies": (2025, 5)})
            )
            if claims
            else who((1970, 5), dies=(2025, 5))
        ),
        2: who((2014, 12), 1),
    }
    book = book_of(people)
    start = opening(amounts=[dependent(2, 400, "child", last=(2032, 11))])
    paid = pay(book, Full(book, full={1: 1_600}), start, last=(2033, 12))
    amount = 800 if claims else 1_200
    assert paid.spans(2) == [
        ("2024-12", "2025-04", {"file": 400}),
        ("2025-05", "2032-11", {1: amount}),
    ]


def test_the_smaller_place_opens_when_the_file_amount_ends():
    """Her 900 is above her share of his record, until the child is 16."""
    people = {
        1: who((1960, 1), plan=12 * 66),
        2: who((1964, 2), plan=756),
        3: who((2011, 3), 1, 2),
    }
    book = book_of(people, [(1, 2, (2010, 1))])
    amount = dependent(2, 900, "carer", last=(2027, 2))
    ask = Full(book, full={1: 1_000})
    paid = pay(book, ask, opening(amounts=[amount]), last=(2027, 12))
    paid_as_wife = [row for row in paid.spans(2) if 1 in row[2]]
    # The maximum leaves her and the child 250 each. She's 47 months early:
    # 250 less 25 percent and 11 times 5/12 percent.
    assert paid_as_wife == [("2027-03", "2027-12", {1: 176.00})]
    assert paid.spans(2)[0] == ("2024-12", "2027-02", {"file": 900})


def test_a_childs_file_amount_comes_once_with_the_parents():
    people = {
        1: who((1985, 5)),
        2: who((2014, 12), 1),
        3: who((2014, 12)),
        4: who((2005, 12), 1),
    }
    book = book_of(people)
    amounts = [
        *(dependent(one, 100 * one, "child") for one in (2, 3)),
        # An own amount and an adult child's come with the person.
        dependent(4, 400, "adult_child"),
        own_dollars(2, 50),
    ]
    start = opening(amounts=amounts)
    apart = {
        one: pay(book, None, start, last=(2024, 12), people=[one])
        .amounts[["person_id", "due_dimes"]]
        .values.tolist()
        for one in people
    }
    assert apart == {
        1: [[2, 2_000]],
        2: [[2, 500]],
        3: [[3, 3_000]],
        4: [[4, 4_000]],
    }
    whole = pay(book, None, start, last=(2024, 12)).amounts
    assert whole["due_dimes"].sum() == 9_500


@pytest.mark.parametrize("worker", [1, None])
def test_a_wifes_file_amount_ends_with_his_disability_benefit(worker):
    book = book_of(
        {1: who((1980, 6)), 2: who((1982, 6))},
        [(1, 2, (2010, 1))],
        [(1, (2022, 3), (2027, 4))],
    )
    disabled = {"kind": "disability", "eligible": 2021, "aime": 2_100}
    start = opening(
        [record(1, 1_600, (2022, 3), disabled=(2022, 3), **disabled)],
        [dependent(2, 300, "carer", worker=worker)],
    )
    paid = pay(book, None, start, last=(2028, 1))
    assert paid.spans(2) == [("2024-12", "2027-06", {"file": 300})]
    rule = "file_amount_ends_with_the_worker"
    assert paid.touched(rule) == {2: (2027, 7)}


def test_a_refused_own_benefit_refuses_the_file_amount():
    book = book_of({1: who((1963, 3), plan=756)})
    start = opening(amounts=[survivor(1, 900)])
    ask = Full(book, full={1: "pay_unknown"})
    paid = pay(book, ask, start, last=(2026, 4))
    unknown = "pay_unknown"
    assert paid.spans(1) == [
        ("2024-12", "2026-02", {"file": 900}),
        ("2026-03", "2026-04", {1: unknown, "file": unknown}),
    ]


@pytest.mark.parametrize("full", [800, "pay_unknown"])
def test_an_award_takes_the_place_of_an_own_file_amount(full):
    book = book_of({1: who((1980, 6))}, periods=[(1, (2025, 6), None)])
    start = opening(amounts=[own_dollars(1, 300)])
    paid = pay(book, Full(book, full={1: full}), start, last=(2025, 7))
    then = {1: 800} if full == 800 else {"file": "pay_unknown"}
    assert paid.spans(1) == [
        ("2024-12", "2025-05", {"file": 300}),
        ("2025-06", "2025-07", then),
    ]


def test_a_closed_right_opens_with_the_workers_death():
    people = {
        1: who((1950, 3), plan="file", dies=(2026, 6)),
        2: who((1955, 2), plan="file"),
    }
    book = book_of(people, [(1, 2, (1980, 1), (2026, 6), "death")])
    records = [
        record(1, 2_000, (2016, 3), eligible=2012),
        record(2, 500, (2021, 4), eligible=2017),
    ]
    start = opening(records, closed=[(1, 2, "spouse")])
    paid = pay(book, None, start, last=(2027, 1))
    assert paid.spans(2) == [
        ("2024-12", "2026-05", {2: 500}),
        ("2026-06", "2027-01", {2: 500, 1: 1_500}),
    ]
    assert paid.touched("nothing_beyond_the_file") == {2: (2024, 12)}
    # His own amount is above half of hers, so he has no right on her record.
    assert paid.of(1, (2024, 12)) == {1: 2_000, 2: 0}
    with pytest.raises(JoinedRunError, match="RIGHT_BEYOND_THE_OPENING"):
        pay(book, None, opening(records), last=(2027, 1))


def test_never_leaves_a_right_closed_that_no_table_has():
    people = {
        1: who((1950, 3), plan="file", dies=(2026, 6)),
        2: who((1952, 2), plan="never"),
    }
    book = book_of(people, [(1, 2, (1980, 1), (2026, 6), "death")])
    start = opening([record(1, 2_000, (2016, 3), eligible=2012)])
    paid = pay(book, None, start, last=(2027, 1))
    assert paid.spans(2) == [("2026-06", "2027-01", {1: 2_000})]
    assert paid.touched("nothing_beyond_the_file") == {2: (2024, 12)}


# What an outside review found ------------------------------------------------


def test_a_divorced_mother_keeps_her_benefit_at_60():
    people = {
        1: who((1968, 1), dies=(2025, 1)),
        2: who((1965, 2)),
        3: who((2012, 1), 1, 2),
    }
    links = [(1, 2, (2010, 1), (2016, 1), "divorce")]
    book = book_of(people, links)
    paid = pay(book, Full(book, full={1: 1_600}), last=(2031, 1))
    assert paid.spans(2) == [("2025-01", "2027-12", {1: 1_200})]
    assert paid.spans(3) == [("2025-01", "2029-12", {1: 1_200})]


def test_a_widow_who_marries_again_after_60():
    people = {
        1: who((1961, 1), dies=(2025, 1)),
        2: who((1960, 1)),
        3: who((1960, 1)),
    }
    links = [
        (1, 2, (2020, 2), (2025, 1), "death"),
        (2, 3, (2025, 3)),
    ]
    book = book_of(people, links)
    paid = pay(book, Full(book, full={1: 1_600.80}), last=(2030, 1))
    assert paid.spans(2) == [
        ("2025-01", "2025-02", {1: 1_486.70}),
        ("2025-03", "2030-01", {1: "married_again_after_60"}),
    ]


def test_two_former_husbands():
    people = {
        1: who((1966, 1), dies=(2025, 1)),
        2: who((1967, 1), dies=(2026, 1)),
        3: who((1966, 1)),
        4: who((2011, 1), 1, 3),
    }
    links = [
        (1, 3, (1990, 1), (2001, 1), "divorce"),
        (2, 3, (2003, 1), (2014, 1), "divorce"),
    ]
    book = book_of(people, links)
    paid = pay(book, Full(book, full={1: 1_600.80, 2: 1_625.90}))
    [first, second] = paid.spans(3)
    assert first == ("2025-01", "2025-12", {1: 1_200.60})
    assert second == ("2026-01", "2045-12", {2: "two_former_spouses"})
    # Nobody knows whether she's on the child's record too.
    assert paid.of(4, (2026, 1)) == {1: "two_former_spouses"}
    refused = paid.amounts["reason"].notna()
    assert paid.amounts.loc[refused, "due_dimes"].isna().all()


def test_two_marriages_to_the_same_man_are_joined():
    people = {1: who((1963, 1), plan=744), 2: who((1963, 1), plan=744)}
    links = [
        (1, 2, (1990, 1), (1996, 1), "divorce"),
        (1, 2, (1997, 1), (2003, 1), "divorce"),
    ]
    book = book_of(people, links)
    paid = pay(book, Full(book, full={1: 1_600}), last=(2026, 1))
    assert paid.spans(2) == [("2025-01", "2026-01", {1: 520})]
    # The calendar year counts, and not the twelve months.
    for wedding, joined in (((1997, 12), True), ((1998, 1), False)):
        links[1] = (1, 2, wedding, (2003, 1), "divorce")
        book = book_of(people, links)
        paid = pay(book, Full(book, full={1: 1_600}), last=(2026, 1))
        assert bool(paid.spans(2)) is joined


# Each other reason -----------------------------------------------------------


def first_refusal(paid):
    """Each reason with its first month, and whom it refuses then."""
    found = {}
    rows = paid.amounts[paid.amounts["reason"].notna()]
    for row in rows.itertuples():
        now, people = found.setdefault(row.reason, (row.benefit_month, set()))
        if now == row.benefit_month:
            people.add(row.person_id)
    return {
        reason: ((now // 12, now % 12 + 1), people)
        for reason, (now, people) in found.items()
    }


def refused_to_the_end(paid, one, since):
    """Nothing is known about this person from this month on."""
    rows = paid.amounts[
        (paid.amounts["person_id"] == one)
        & (paid.amounts["benefit_month"] >= month(since))
    ]
    return len(rows) > 0 and rows["reason"].notna().all()


def test_a_disabled_mother_whose_husband_dies():
    people = {
        1: who((1985, 3), dies=(2027, 6)),
        2: who((2000, 5)),
        3: who((2022, 8), 2, 1),
    }
    links = [(1, 2, (2020, 6), (2027, 6), "death")]
    book = book_of(people, links, [(2, (2026, 4), None)])
    ask = Full(book, full={1: 2_000, 2: 700})
    paid = pay(book, ask, last=(2041, 1))
    assert first_refusal(paid) == {
        "disabled_on_another_record": ((2027, 6), {2, 3})
    }
    assert paid.spans(2)[0] == ("2026-04", "2027-05", {2: 700})
    # After the child is 18 there's still nobody who knows her amount.
    assert refused_to_the_end(paid, 2, (2027, 6))
    # Her own 1,600 is above 75 percent of his 2,000. Then only the child's
    # two records are refused, by the payment rules and until it's 18.
    ask = Full(book, full={1: 2_000, 2: 1_600})
    paid = pay(book, ask, last=(2041, 1))
    assert first_refusal(paid) == {
        "combined_family_maximum": ((2027, 6), {2, 3})
    }
    assert paid.of(2, (2040, 8)) == {2: 1_600}


def test_a_disabled_wife_who_was_not_insured():
    """The older program names her from 62 on, whatever her plan."""
    people = {1: who((1960, 1), plan=784), 2: who((1964, 3), plan=750)}
    book = book_of(people, [(1, 2, (1990, 1))], [(2, (2025, 6), None)])
    paid = pay(book, Full(book, full={1: 2_000}), last=(2032, 1))
    assert first_refusal(paid) == {
        "disabled_on_another_record": ((2026, 3), {1, 2})
    }
    assert paid.of(1, (2026, 2)) == {1: 1_777.70}
    # Without the disability her plan counts, at 62 years and six months.
    book = book_of(people, [(1, 2, (1990, 1))])
    paid = pay(book, Full(book, full={1: 2_000}), last=(2027, 1))
    assert paid.spans(2) == [("2026-09", "2027-01", {1: 675})]


def test_a_disabled_former_wife_who_was_not_insured():
    people = {1: who((1962, 3), plan=804), 2: who((1963, 3), plan=780)}
    links = [(1, 2, (1995, 1), (2010, 1), "divorce")]
    book = book_of(people, links, [(2, (2025, 1), None)])
    paid = pay(book, Full(book, full={1: 2_000}), last=(2026, 1))
    # She's 62 from then on, and his claim would come in 2029.
    assert first_refusal(paid) == {"divorced_worker_unpaid": ((2025, 3), {2})}


@pytest.mark.parametrize("father", [None, 1])
def test_a_stepchild(father):
    people = {
        1: who((1963, 3), plan=744),
        2: who((1975, 1)),
        3: who((2015, 1), 2, father),
    }
    book = book_of(people, [(1, 2, (2020, 1))])
    paid = pay(book, Full(book, full={1: 2_000}), last=(2034, 1))
    if father:
        assert first_refusal(paid) == {}
        return
    assert first_refusal(paid) == {"stepchild": ((2025, 3), {1, 3})}
    # He stays refused once the child is 18, and the child is gone.
    assert refused_to_the_end(paid, 1, (2025, 3))
    assert paid.of(3, (2032, 12)) == {1: "stepchild"}
    assert paid.of(3, (2033, 1)) == {}


@pytest.mark.parametrize(
    ("wedding", "refused"), [((2026, 1), True), ((2025, 12), False)]
)
def test_a_death_soon_after_the_wedding(wedding, refused):
    people = {1: who((1963, 3), dies=(2026, 9)), 2: who((1965, 1))}
    book = book_of(people, [(1, 2, wedding, (2026, 9), "death")])
    paid = pay(book, Full(book, full={1: 2_000}), last=(2028, 1))
    found = {"married_briefly": ((2026, 9), {2})} if refused else {}
    assert first_refusal(paid) == found


def test_a_claim_soon_after_the_wedding():
    people = {1: who((1960, 1), plan=784), 2: who((1963, 1), plan=755)}
    book = book_of(people, [(1, 2, (2025, 1))])
    paid = pay(book, Full(book, full={1: 2_000}), last=(2028, 1))
    assert first_refusal(paid) == {"married_briefly": ((2025, 12), {1, 2})}
    assert refused_to_the_end(paid, 1, (2025, 12))


def test_a_refusal_goes_with_the_person():
    """She is refused with her first husband, and then with her second."""
    people = {
        1: who((1960, 1), plan=784),
        2: who((1963, 1), plan=755),
        3: who((1960, 1), plan=784),
        # With a child together no year of marriage is asked.
        4: who((1990, 1), 2, 3),
    }
    links = [
        (1, 2, (2025, 1), (2027, 1), "divorce"),
        (2, 3, (2028, 1)),
    ]
    book = book_of(people, links)
    ask = Full(book, full={1: 2_000, 3: 1_500})
    paid = pay(book, ask, last=(2030, 1))
    refused = {3: "married_briefly"}
    assert paid.spans(2)[1:] == [("2028-01", "2030-01", refused)]
    assert paid.spans(3)[1:] == [("2028-01", "2030-01", refused)]
    assert refused_to_the_end(paid, 1, (2025, 12))


class WithIfClaimed(Full):
    def if_claimed(self, person_id, month):
        return Full.new(self, person_id, "claim", month)


@pytest.mark.parametrize(
    ("kind", "hers", "refused"),
    [
        (WithIfClaimed, 700, True),
        (WithIfClaimed, 1_000, False),
        # Nobody says what his claim would give.
        (Full, 1_000, True),
    ],
)
def test_a_former_wife_of_a_worker_who_has_not_claimed(kind, hers, refused):
    people = {1: who((1962, 3), plan=804), 2: who((1963, 3), plan=744)}
    book = book_of(people, [(1, 2, (1995, 1), (2010, 1), "divorce")])
    ask = kind(book, full={1: 2_000, 2: hers})
    paid = pay(book, ask, last=(2030, 1))
    reason = "divorced_worker_unpaid"
    if not refused:
        assert first_refusal(paid) == {}
        return
    assert first_refusal(paid) == {reason: ((2025, 3), {2})}
    assert paid.of(2, (2025, 3)) == {1: reason, 2: reason}
    # His own claim comes in March 2029, on a refused record.
    assert paid.spans(1) == [("2029-03", "2030-01", {1: reason})]
    months = paid.record_months[paid.record_months["worker_id"] == 1]
    assert months["benefit_month"].min() == month((2025, 3))
    assert set(months["reason"]) == {reason}


def test_a_former_husbands_claim_counts_for_two_years():
    """402(b)(4)(A) asks for two years since the divorce."""
    people = {1: who((1962, 3), plan=804), 2: who((1963, 3), plan=744)}
    book = book_of(people, [(1, 2, (1995, 1), (2024, 6), "divorce")])
    paid = pay(book, Full(book, full={1: 2_000, 2: 700}), last=(2026, 12))
    assert first_refusal(paid) == {"divorced_worker_unpaid": ((2026, 6), {2})}


def test_an_increase_that_would_change_the_record():
    """Her own 1,006.90 pays 704.80, less than the second one's 704.90.

    The increase of December makes both 718.90, and then his record gives
    nothing more. The first one's 705.70 becomes 719.80 and would.
    """
    people = {
        1: who((1963, 7), dies=(2025, 6)),
        2: who((1963, 7), dies=(2025, 6)),
        3: who((1963, 3), plan=744),
    }
    links = [
        (1, 3, (1981, 1), (1991, 1), "divorce"),
        (2, 3, (1992, 1), (2002, 1), "divorce"),
    ]
    book = book_of(people, links)
    ask = Full(book, full={1: 705.7, 2: 704.9, 3: 1_006.9})
    increases = rises(y2025=2)
    paid = pay(book, ask, last=(2026, 2), increases=increases)
    change = "former_spouse_record_would_change"
    assert paid.of(3, (2025, 11)) == {3: 704.80, 2: 0}
    assert first_refusal(paid) == {change: ((2025, 12), {3})}
    assert paid.of(3, (2026, 2)) == {3: change, 2: change}


def test_a_refused_december_leaves_open_what_is_protected():
    people = {
        1: who((1963, 3), plan=744),
        2: who((1963, 3), plan=744),
        3: who((1963, 3), plan=744),
        4: who((2024, 6), 1, 2, dies=(2026, 12)),
        5: who((2015, 6), 1),
    }
    links = [
        (1, 2, (1990, 1), (2026, 3), "divorce"),
        (3, 2, (2027, 1)),
    ]
    book = book_of(people, links)
    ask = Full(book, full={1: 2_000})
    paid = pay(book, ask, last=(2027, 6), increases=rises(y2026=2, y2025=2))
    assert paid.of(1, (2026, 11)) == {1: 1_428}
    assert paid.of(1, (2026, 12)) == {1: "divorced_spouse_care_history"}
    unknown = "savings_clause_history_unknown"
    for number in range(1, 7):
        assert paid.of(1, (2027, number)) == {1: unknown}
        assert paid.of(5, (2027, number)) == {1: unknown}


def test_a_new_place_beside_an_own_file_amount():
    people = {
        1: who((1960, 1), plan=784),
        2: who((1955, 1), plan="file"),
        3: who((2015, 1), 1),
    }
    book = book_of(people, [(1, 2, (1980, 1))])
    start = opening(amounts=[own_dollars(2, 500)])
    paid = pay(book, Full(book, full={1: 2_000}), start, last=(2027, 1))
    reason = "own_file_amount"
    assert first_refusal(paid) == {reason: ((2025, 5), {1, 2, 3})}
    assert paid.of(2, (2027, 1)) == {1: reason, "file": 500}
    assert set(paid.amounts["record_kind"]) == {"retirement", "unknown"}


def test_a_late_worker_whose_own_benefit_was_a_file_amount():
    people = {
        1: who((1950, 1), plan="file", dies=(2026, 3)),
        2: who((1955, 1), plan="file"),
    }
    book = book_of(people, [(1, 2, (1980, 1), (2026, 3), "death")])
    start = opening(
        [record(2, 500, (2021, 5), eligible=2017)],
        [own_dollars(1, 1_500, "retirement_before_62"), dependent(2, 200)],
        closed=[(2, 1, "spouse")],
    )
    ask = Full(book, full={1: 2_000})
    paid = pay(book, ask, start, last=(2027, 1))
    assert paid.spans(1) == [("2024-12", "2026-02", {"file": 1_500})]
    assert paid.spans(2) == [
        ("2024-12", "2026-02", {2: 500, "file": 200}),
        ("2026-03", "2027-01", {2: 500, 1: "late_worker_without_record"}),
    ]
    assert not [asked for asked in ask.asked if asked[1] == "death"]
    his = paid.amounts[paid.amounts["person_id"] == 1]
    assert set(his["record_kind"]) == {"retirement"}
    assert set(his["worker_id"]) == {1} and set(his["role"]) == {"worker"}


def test_a_late_partner_whom_nobody_knows():
    people = {1: who((1966, 1)), 2: who((1960, 1)), 3: who((1966, 1))}
    deaths = [(1, (2025, 3)), (2, (2025, 3)), (3, (2025, 3))]
    book = book_of(people, [(2, 3, (2025, 9))], partner_deaths=deaths)
    start = opening(amounts=[dependent(2, 300)])
    # Number 2 marries at 65, and after that amount has ended.
    paid = pay(book, None, start, last=(2026, 12))
    unknown = {None: "late_partner_unknown"}
    assert paid.spans(1) == [("2026-01", "2026-12", unknown)]
    assert paid.spans(2) == [
        ("2024-12", "2025-02", {"file": 300}),
        ("2025-03", "2026-12", unknown),
    ]
    # Number 3 married at 59, and that ended the right.
    assert paid.spans(3) == []


def test_a_survivors_amount_beside_an_unknown_late_partner():
    book = book_of({1: who((1950, 1))}, partner_deaths=[(1, (2025, 3))])
    start = opening(amounts=[survivor(1, 900)])
    paid = pay(book, None, start, last=(2025, 6))
    unknown = "late_partner_unknown"
    assert paid.of(1, (2025, 3)) == {None: unknown, "file": unknown}


# Texts of new records --------------------------------------------------------


@pytest.mark.parametrize("text", ["not_insured", "never_claimed_by_70"])
def test_two_texts_mean_that_nobody_is_on_the_record(text):
    people = {1: who((1965, 1), dies=(2028, 1)), 2: who((1965, 1))}
    book = book_of(people, [(1, 2, (1990, 1), (2028, 1), "death")])
    paid = pay(book, Full(book, full={1: text}), last=(2030, 1))
    assert len(paid.amounts) == len(paid.record_months) == 0


def test_a_text_refuses_only_the_places_on_that_record():
    people = {
        1: who((1963, 1), dies=(2028, 1)),
        2: who((1963, 1), plan=744),
        3: who((2015, 1), 1, 2),
    }
    book = book_of(people, [(1, 2, (1990, 1), (2028, 1), "death")])
    ask = Full(book, full={1: "pay_unknown", 2: 1_000})
    paid = pay(book, ask, last=(2034, 1))
    refused = {1: "pay_unknown"}
    assert paid.spans(2) == [
        ("2025-01", "2027-12", {2: 700}),
        ("2028-01", "2034-01", {2: 700} | refused),
    ]
    assert paid.spans(3) == [
        ("2025-01", "2027-12", {2: 250}),
        ("2028-01", "2032-12", {2: 500} | refused),
    ]
    months = paid.record_months[paid.record_months["worker_id"] == 1]
    assert months["people"].tolist()[-1] == 1
    assert set(months["reason"]) == {"pay_unknown"}


def test_an_own_amount_that_nobody_knows_comes_off_no_other():
    people = {1: who((1963, 1), plan=744), 2: who((1963, 1), plan=744)}
    book = book_of(people, [(1, 2, (1990, 1))])
    ask = Full(book, full={1: 2_000, 2: "pay_unknown"})
    paid = pay(book, ask, last=(2025, 6))
    assert paid.of(2, (2025, 1)) == {1: "pay_unknown", 2: "pay_unknown"}
    assert paid.of(1, (2025, 1)) == {1: "pay_unknown", 2: "pay_unknown"}


def test_a_record_that_starts_later():
    people = {1: who((1963, 1), plan=744), 2: who((1960, 1), plan=744)}
    book = book_of(people, [(1, 2, (1990, 1))])
    ask = Full(book, full={1: 1_000}, later={1: month((2025, 4))})
    start = opening([record(2, 2_400, (2022, 1), eligible=2022, early=60)])
    paid = pay(book, ask, start, last=(2025, 6))
    # His own starts three months after the other: half of 2,400 less 35
    # percent is 780, and then his 1,000 less 28.75 percent comes off.
    assert paid.spans(1) == [
        ("2025-01", "2025-03", {2: 780}),
        ("2025-04", "2025-06", {1: 712.50, 2: 67.50}),
    ]
    assert ask.asked.count((1, "claim", month((2025, 1)))) == 1


def test_a_currently_insured_worker_leaves_nothing_to_a_widow():
    people = {
        1: who((1970, 1), dies=(2025, 6)),
        2: who((1964, 1)),
        3: who((2012, 1), 1, 2),
    }
    book = book_of(people, [(1, 2, (1990, 1), (2025, 6), "death")])
    ask = Full(book, full={1: 1_600}, insured="currently_only")
    paid = pay(book, ask, last=(2031, 1))
    assert paid.spans(2) == [("2025-06", "2027-12", {1: 1_200})]
    assert set(paid.amounts["role"]) == {"mother_father", "child"}


def test_january_leaves_no_amount_below_0():
    book = book_of({1: who((1963, 1), plan=744)})
    january = {(1, 2025): {"eligibility_dimes": -1}}
    ask = Full(book, full={1: 1_000}, january=january)
    with pytest.raises(JoinedRunError, match="WRONG_RECORD"):
        pay(book, ask, last=(2026, 1))


def test_january_can_raise_or_refuse_a_record():
    book = book_of({1: who((1963, 1), plan=744)})
    january = {
        (1, 2025): {"eligibility_dimes": 11_000, "aime": 4_100},
        (1, 2026): "pay_unknown",
    }
    ask = Full(book, full={1: 1_000}, january=january)
    years = price_group(
        [1],
        Lives.of(book),
        opening(),
        ask,
        law_name="today",
        law=LAW,
        increases=rises(),
        months_paid_after_recovery=2,
        last=month((2027, 6)),
    )
    paid = Priced(years, (2027, 6))
    assert paid.spans(1) == [
        ("2025-01", "2025-12", {1: 700}),
        ("2026-01", "2026-12", {1: 770}),
        ("2027-01", "2027-06", {1: "pay_unknown"}),
    ]
    assert [year.year for year in paid.years] == [2024, 2025, 2026, 2027]
    assert len(paid.years[0].records) == 0
    kept = paid.years[2].records.iloc[0]
    assert (kept["eligibility_dimes"], kept["aime"]) == (11_000, 4_100)
    # Everybody who lived in December is asked about, and nobody twice.
    asked = [a for a in ask.asked if a[1] == "january"]
    assert asked == [(1, "january", 2025), (1, "january", 2026)]


# What stops a run ------------------------------------------------------------


def widow_and_new_husband():
    people = {1: who((1955, 1), plan="file"), 2: who((1955, 1))}
    book = book_of(people, [(1, 2, (2025, 6))])
    return book, opening(amounts=[survivor(1, 900)])


def a_small_run(**changes):
    book = book_of({1: who((1963, 1), plan=744), 2: who((1963, 1))})
    given = {"book": book, "start": None, "last": (2026, 1)} | changes
    return pay(given.pop("book"), **given)


def leaves():
    return book_of({1: who((1980, 1), leaves=(2025, 6))})


def a_claim_before_2025():
    return book_of({1: who((1960, 1), plan=744)})


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"increases": {2024: Fraction(0)}}, "INCREASE_MISSING"),
        ({"last": (2024, 11)}, "OUTSIDE_THE_BOOK"),
        ({"last": (2101, 1)}, "OUTSIDE_THE_BOOK"),
        ({"after": -1}, "NOT_A_WHOLE_NUMBER"),
        ({"people": [1, 9]}, "UNKNOWN_PERSON"),
        ({"book": leaves()}, "DEPARTURE_NOT_BUILT"),
        (
            dict(zip(("book", "start"), widow_and_new_husband(), strict=True)),
            "WEDDING_WITH_A_FILE_AMOUNT",
        ),
    ],
)
def test_what_stops_a_run(changes, code):
    with pytest.raises(JoinedRunError) as refusal:
        a_small_run(**changes)
    assert refusal.value.code == code


def test_what_stops_nothing():
    """A departure after the last month, or an own amount at a wedding."""
    pay(leaves(), last=(2025, 5))
    book, _ = widow_and_new_husband()
    start = opening(amounts=[own_dollars(1, 900)])
    assert pay(book, None, start, last=(2025, 12)).of(1, (2025, 12)) == {
        "file": 900
    }


def test_half_a_group():
    with pytest.raises(JoinedRunError, match="HALF_A_GROUP"):
        pay(two_former_wives(), people=[1, 2, 3], last=(2025, 1))
    pay(two_former_wives(), people=[1, 2, 3, 4], last=(2025, 1))


def test_a_place_without_a_record():
    with pytest.raises(JoinedRunError, match="PLACE_WITHOUT_A_RECORD"):
        opening(places=[(1, 2, "child", 0, None, None, None)])


GOOD = {
    "records": [record(1, 2_000, (2016, 3), eligible=2012)],
    "places": [(1, 2, "spouse", 10, None, None, None)],
    "closed": [(1, 3, "child")],
}


def a_family_of_the_file():
    people = {
        1: who((1950, 3), plan="file"),
        2: who((1952, 3), plan="file"),
        3: who((2007, 3), 1),
    }
    return book_of(people, [(1, 2, (1980, 1))])


def test_a_good_opening():
    paid = pay(a_family_of_the_file(), None, opening(**GOOD), last=(2025, 3))
    # Ten months early: 1,000 less 10 times 25/36 percent.
    assert paid.spans(2) == [("2024-12", "2025-03", {1: 930.50})]


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"amounts": [own_dollars(1, 500)]}, "TWO_OWN_AMOUNTS"),
        ({"amounts": [dependent(2, 300, worker=1)]}, "RIGHT_TWICE"),
        ({"closed": [(1, 2, "spouse")]}, "RIGHT_TWICE"),
        ({"amounts": [survivor(2, -1)]}, "AMOUNT_BELOW_ZERO"),
        *(
            ({"records": [record(1, 2_000, **cells)]}, "WRONG_RECORD")
            for cells in (
                {"first": (2025, 1), "eligible": 2012},
                {"first": (2016, 3), "eligible": 2012, "insured": "no"},
            )
        ),
        *(
            ({"places": [(1, 2, "spouse", *cells)]}, "WRONG_PLACE")
            for cells in (
                (10, month((2025, 1)), None, None),
                (-1, None, None, None),
            )
        ),
        ({"places": [(1, 1, "spouse", 0, None, None, None)]}, "WRONG_PLACE"),
        # These don't fit the book.
        (
            {
                "records": [
                    record(
                        *(1, 2_000, (2016, 3)),
                        eligible=2012,
                        kind="survivor",
                    )
                ]
            },
            "OPENING_DISAGREES",
        ),
        ({"amounts": [survivor(9, 500)]}, "UNKNOWN_PERSON"),
        ({"closed": [(1, 9, "child")]}, "UNKNOWN_PERSON"),
        (
            {"places": [(1, 2, "spouse_child_in_care", 0, None, 9, None)]},
            "UNKNOWN_PERSON",
        ),
        (
            {
                "records": [
                    record(1, 2_000, (2016, 3), eligible=2012),
                    record(
                        *(3, 500, (2024, 3)),
                        **{"eligible": 2023, "kind": "disability"},
                        aime=700,
                        disabled=(2024, 3),
                    ),
                ]
            },
            "OPENING_DISAGREES",
        ),
    ],
)
def test_a_wrong_opening(changes, code):
    with pytest.raises(JoinedRunError) as refusal:
        pay(
            *(a_family_of_the_file(), None, opening(**GOOD | changes)),
            last=(2025, 3),
        )
    assert refusal.value.code == code


def test_an_own_right_that_no_table_has():
    book = a_claim_before_2025()
    with pytest.raises(JoinedRunError, match="RIGHT_BEYOND_THE_OPENING"):
        pay(book, Full(book, full={1: 1_000}), last=(2025, 1))
    # Nobody is on the record of somebody who wasn't insured.
    assert len(pay(book, last=(2025, 1)).amounts) == 0


@pytest.mark.parametrize(
    "wrong",
    [
        {"worker_id": 2},
        {"kind": "survivor"},
        {"insured": "no"},
        {"first_month": START},
        {"eligibility_dimes": 1.5},
        {"eligibility_dimes": True},
        {"eligibility_dimes": -10},
        {"aime": -1},
        {"reduction_months": 61},
        {"credit_months": -1},
        {"another": 1},
    ],
)
def test_a_wrong_new_record(wrong):
    class Wrong(Full):
        def new(self, person_id, event, month):
            found = super().new(person_id, event, month)
            return found if isinstance(found, str) else found | wrong

    book = book_of({1: who((1963, 1), plan=744)})
    with pytest.raises(JoinedRunError, match="WRONG_RECORD|BAD_WORD"):
        pay(book, Wrong(book, full={1: 1_000}), last=(2025, 2))


# Properties ------------------------------------------------------------------


def drawn_groups(seed, homes=20):
    """Made-up families, some of them paid in December 2024."""
    draw = random.Random(seed)
    ids = draw.sample(range(1, 1_000), 6 * homes)
    people, marriages, periods, full = {}, [], [], {}
    records, amounts, places, closed = [], [], [], []
    for home in range(homes):
        he, she, other, *kids = ids[6 * home : 6 * home + 6]
        old = home % 2 == 0
        dies = draw.choice([None, (draw.randint(2025, 2027), 7)])
        born = draw.randint(1948, 1954) if old else draw.randint(1963, 1984)
        plan = "file" if old else draw.randint(744, 780)
        people[he] = who((born, draw.randint(1, 12)), plan=plan, dies=dies)
        young = draw.randint(1950, 1955) if old else draw.randint(1963, 1984)
        plan = "never" if old else draw.randint(780, 800)
        people[she] = who((young, draw.randint(1, 12)), plan=plan)
        people[other] = who((1964, draw.randint(1, 12)), plan=750)
        end = (dies, "death") if dies else ()
        marriages.append((he, she, (2010, 3), *end))
        if draw.random() < 0.5:
            marriages.append((he, other, (1985, 3), (1998, 3), "divorce"))
        for kid in kids[: draw.randint(0, 3)]:
            parents = draw.choice([(he, she), (he, she), (she,), (he, None)])
            people[kid] = who((draw.randint(2006, 2020), 5), *parents)
            if old and he in parents:
                closed.append((he, kid, "child"))
        full |= {
            he: draw.choice([900, 1_600.80, 2_000]),
            other: draw.choice([500, "pay_unknown"]),
        }
        if old:
            dollars = draw.choice([700, 1_300, 2_100])
            eligible = born + 62
            records.append(record(he, dollars, (2017, 1), eligible=eligible))
            role = draw.choice(["place", "file", "closed"])
            if role == "place":
                places.append((he, she, "spouse", 12, None, None, None))
            elif role == "file":
                amounts.append(dependent(she, 300, worker=he))
            else:
                closed.append((he, she, "spouse"))
            if draw.random() < 0.4:
                amounts.append(survivor(she, 800))
        elif draw.random() < 0.4:
            end = draw.choice([None, (2026, 5)])
            periods.append((he, (2025, draw.randint(1, 6)), end))
    book = book_of(people, marriages, periods)
    return book, Full(book, full=full), (records, amounts, places, closed)


def same(one, other):
    for name in ("amounts", "record_months", "rules_used"):
        pd.testing.assert_frame_equal(getattr(one, name), getattr(other, name))


def shuffled(table, seed):
    return table.sample(frac=1, random_state=seed).reset_index(drop=True)


@pytest.mark.parametrize("seed", range(10))
def test_neither_the_order_of_rows_nor_another_group_counts(seed):
    """Twenty families with each seed, priced together, apart, shuffled."""
    book, ask, tables = drawn_groups(seed)
    start, last = opening(*tables), (2027, 6)
    increases = rises(y2025=2.8, y2026=2.2)
    whole = pay(book, ask, start, last=last, increases=increases)
    names = ("people", "marriages", "disability_periods")
    mixed = {name: shuffled(getattr(book, name), seed) for name in names}
    again = Book(**(vars(book) | mixed))
    mixed_start = Opening(
        **{
            name: shuffled(getattr(start, name), seed)
            for name in ("records", "file_amounts", "places", "closed_rights")
        }
    )
    ids = shuffled(book.people, seed)["person_id"].tolist()
    same(
        whole,
        pay(
            *(again, Full(again, full=ask.full), mixed_start),
            **{"last": last, "increases": increases, "people": ids},
        ),
    )
    groups = record_groups(book).groupby("group_id")["person_id"]
    apart = [
        pay(
            *(book, ask, start),
            **{"last": last, "increases": increases, "people": list(ids)},
        )
        for _, ids in groups
    ]
    assert len(apart) >= 20 and len(whole.amounts) > 500
    for name in ("amounts", "record_months", "rules_used"):
        rows = [getattr(one, name) for one in apart]
        rows = [table for table in rows if len(table)]
        parts = pd.concat(rows, ignore_index=True)
        mine = getattr(whole, name)
        keys = list(mine.columns)
        pd.testing.assert_frame_equal(
            parts.sort_values(keys, ignore_index=True),
            mine.sort_values(keys, ignore_index=True),
            check_dtype=False,
        )


# Small things ----------------------------------------------------------------


def test_a_reason_wins_over_a_paid_outcome():
    state = record_state(
        WorkerRecord(
            FamilyKind.RETIREMENT,
            2020,
            Fraction(1_000),
            worker_birth_year=1958,
        ),
        LAW,
    )
    month = YearMonth(2025, 1)
    child = Beneficiary("2", Role.CHILD, birth_year=2015)
    outcome = household_month_outcome(
        {"1": HouseholdRecord("1", state, [child])},
        payment_month=month,
        params=LAW,
        guards={"1": SavingsClauseGuard(month, earlier_months_unknown=False)},
    )
    assert answer(outcome, None) == {(1, 1): 1_000, (1, 2): 500}
    assert answer(outcome, "stepchild") == "stepchild"


def test_read_only_mappings_will_do():
    book = book_of({1: who((1963, 1), plan=744)})
    ask = Full(book, full={1: 1_000})
    found = pay(
        book, ask, last=(2026, 1), increases=MappingProxyType(rises(y2025=2))
    )
    same(found, pay(book, ask, last=(2026, 1), increases=rises(y2025=2)))


def test_the_opening_joins_two_pieces():
    one = opening([record(1, 900, (2016, 3))], [own_dollars(3, 5)])
    two = opening([record(1, 900, (2016, 3))], [survivor(3, 7)])
    joined = Opening.of(
        SimpleNamespace(records=one.records, file_amounts=one.file_amounts),
        two,
    )
    assert joined.file_amounts["kind"].tolist() == ["own", "survivors"]
    assert len(joined.records) == 1


def paid_years(one, first, last, labor=40_200.0):
    origin = "unknown" if labor is None else "projected"
    return [(one, y, labor, origin, None) for y in range(first, last + 1)]


def test_the_stand_in_reads_the_years_of_pay():
    people = {
        1: who((1965, 1), plan=744, dies=(2030, 1)),
        2: who((1965, 1), plan=744),
        3: who((1965, 1), plan=744),
        4: who((1950, 1), plan="never", dies=(2026, 1)),
        5: who((1980, 1)),
        6: who((1965, 1), plan=804),
    }
    rows = [
        *paid_years(1, 1987, 2028),
        *paid_years(2, 1987, 1990),
        *paid_years(3, 1987, 2020),
        *paid_years(3, 2021, 2021, None),
        *paid_years(4, 1972, 2010),
        *paid_years(5, 2002, 2020),
        *paid_years(6, 1987, 2024),
    ]
    periods = [(5, (2024, 3), (2026, 4)), (6, (2029, 3), None)]
    book = book_of(people, (), periods, pay=rows)
    ask = StandInRecords(Lives.of(book), LAW)
    claimed = month((2027, 1))
    row = ask.new(1, "claim", claimed)
    # 35 years at 3,350 a month: 0.9 x 1,600 + 0.32 x 1,750.
    assert (row["eligibility_dimes"], row["aime"]) == (20_000, 3_350)
    assert (row["eligibility_year"], row["reduction_months"]) == (2027, 60)
    assert (row["kind"], row["insured"]) == ("retirement", "fully")
    assert ask.january(row, 2027) == row
    assert ask.new(2, "claim", claimed) == "not_insured"
    assert ask.new(3, "claim", claimed) == "pay_unknown"
    assert ask.new(4, "death", month((2026, 1))) == "never_claimed_by_70"
    ended = "ended_disability_period"
    assert ask.new(5, "award", month((2026, 9))) == ended
    assert ask.new(5, "death", month((2026, 4))) == ended
    row = ask.new(5, "award", month((2024, 3)))
    assert (row["eligibility_year"], row["kind"]) == (2024, "disability")
    assert row["first_disability_month"] == month((2024, 3))
    assert ask.new(1, "award", month((2028, 1))) == "award_after_early_claim"
    # An unclaimed death at 65 brings credits from full age on alone.
    row = ask.new(6, "death", month((2033, 1)))
    assert (row["eligibility_year"], row["credit_months"]) == (2027, 12)


# Against the older program ----------------------------------------------------


def as_book(lives):
    """The older program's book in the newer form."""
    people, plans = [], lives.people["claim_age_months"]
    for row, plan in zip(lives.people.itertuples(), plans, strict=True):
        cells = (row.parent_person_id, row.second_parent_person_id)
        year, before = divmod(row.birth_month, 12)
        people.append(
            (
                *(row.person_id, year, before + 1, 2, False, row.sex),
                *(row.weight, "incumbent", *cells, 2024, "never_married"),
                *(None, None, None, None, row.death_month),
                *(None if pd.isna(plan) else "drawn", plan, None),
            )
        )
    awards = lives.people.dropna(subset=["award_month"])
    return Book(
        people=table("people", *people),
        disability_periods=table(
            "disability_periods",
            *(
                (row.person_id, *2 * (row.award_month,), None, "", "given")
                for row in awards.itertuples()
            ),
        ),
        homes=empty_rows("homes"),
        marriages=table(
            "marriages",
            *(
                (*row, True)
                for row in lives.marriages.itertuples(index=False, name=None)
            ),
        ),
        events=empty_rows("events"),
        pay=table(
            "past_pay",
            *(
                (*row, "projected", None)
                for row in lives.careers.itertuples(index=False, name=None)
            ),
        ),
        known_through=lives.known_through,
    )


def december(lives, law):
    """What the older program's places leave in December 2024."""
    case = pricing.case_of(
        lives, law, families.increases(), pricing.START, lives.known_through
    )
    *_, (now, places, _) = pricing.follow(case, START)
    assert now == START
    records, on_others = [], []
    for worker, basis in case.bases.items():
        person = case.people[worker]
        kind = pricing.record_kind(person, START)
        if kind is None:
            continue
        records.append(
            (
                *(worker, "career", kind.value, basis.year),
                *(round(10 * basis.pia), basis.aime, person.first_date),
                *(person.early, person.late, person.disable, "fully"),
            )
        )
    for (worker, one), place in places.items():
        if worker != one:
            # Nobody has a reduced benefit on another's record yet.
            assert place.start.reduction == 0
            on_others.append(
                (worker, one, place.role.value, 0, None, place.child, None)
            )
    return opening(records, places=on_others)


@pytest.mark.parametrize("name", ["todays_law", "changed_law"])
def test_the_eleven_families_are_paid_as_by_the_older_program(name):
    lives, law = families.invented_lives(), getattr(families, name)()
    older = pricing.price(lives, law, families.increases())
    book = as_book(lives)
    look_up = Lives.of(book)
    paid = Priced(
        price_group(
            book.people["person_id"].tolist(),
            look_up,
            december(lives, law),
            StandInRecords(look_up, law),
            law_name=name,
            law=law,
            increases=families.increases(),
            months_paid_after_recovery=2,
            last=month((2034, 12)),
        )
    )
    mine = paid.amounts[paid.amounts["benefit_month"] > START]
    rows = {
        (row.benefit_month, row.worker_id, row.person_id, row.role): (
            row.due_dimes // 10
        )
        for row in mine[mine["reason"].isna()].itertuples()
    }
    theirs = older.paid[older.paid["role"] != "refused"]
    assert rows == {
        (row.month, row.worker_id, row.person_id, row.role): row.dollars
        for row in theirs.itertuples()
    }
    assert len(rows) > 1_500
    refused = older.paid[older.paid["role"] == "refused"]
    why = older.outcomes.set_index(["month", "group"])["reason"]
    assert {
        (row.benefit_month, row.person_id, row.reason)
        for row in mine[mine["reason"].notna()].itertuples()
    } == {
        (row.month, row.person_id, why[row.month, row.group])
        for row in refused.itertuples()
    }
    assert len(refused) == 90


# The class ------------------------------------------------------------------


def a_group_year(**changes):
    law, now = "today", 24_315  # April 2026
    cells = {
        "law": law,
        "year": 2026,
        "amounts": table(
            "amounts",
            (law, now, 1, 1, "retirement", "retired_worker", 9, "rules", None),
            (law, now, None, 2, "unknown", "child", None, "file", "stepchild"),
        ),
        "record_months": table(
            "record_months", (law, 1, now, "retirement", 1, None)
        ),
        "rules_used": table(
            "rules_used", (law, "larger_amount_alone", 2, now)
        ),
        "records": empty_rows("records"),
    }
    return GroupYear(**(cells | changes))


def test_a_group_year_holds_copies_of_its_tables():
    good = a_group_year()
    good.amounts.loc[0, "due_dimes"] = 10
    assert a_group_year(amounts=good.amounts).amounts["due_dimes"][0] == 10


@pytest.mark.parametrize(
    ("table_name", "column", "value", "code"),
    [
        ("amounts", "law", "other", "TWO_LAWS"),
        ("record_months", "law", "other", "TWO_LAWS"),
        ("amounts", "benefit_month", 24_311, "WRONG_YEAR"),
        ("rules_used", "first_month", 24_324, "WRONG_YEAR"),
        ("amounts", "reason", "pay_unknown", "AMOUNT_OR_REASON"),
        ("amounts", "due_dimes", pd.NA, "AMOUNT_OR_REASON"),
        ("amounts", "due_dimes", -1, "AMOUNT_BELOW_ZERO"),
        ("amounts", "role", "uncle", "BAD_WORD"),
        ("record_months", "people", -1, "PEOPLE_BELOW_ZERO"),
    ],
)
def test_a_group_year_refuses_a_wrong_table(table_name, column, value, code):
    wrong = getattr(a_group_year(), table_name)
    wrong.loc[0, column] = value
    with pytest.raises(JoinedRunError) as refusal:
        a_group_year(**{table_name: wrong})
    assert refusal.value.code == code


def test_a_group_year_needs_a_law():
    with pytest.raises(JoinedRunError, match="NO_NAME"):
        a_group_year(law="")
