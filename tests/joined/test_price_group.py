"""Tests of one group's months. Everybody and every amount is made up."""

import sys
from datetime import date
from fractions import Fraction
from pathlib import Path

import pandas as pd
import pytest

from populace_dynamics.claiming import months_early, months_late
from populace_dynamics.joined.lives_book import Book
from populace_dynamics.joined.price_group import (
    GroupYear,
    Lives,
    Opening,
    StandInRecords,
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
    def __init__(self, years):
        self.years = tuple(years)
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
        for now in range(self.first, self.last + 1):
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

    @property
    def first(self):
        return START

    @property
    def last(self):
        return max(self.record_months["benefit_month"].max(), START)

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
        )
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
    links[1] = (1, 2, (1998, 1), (2004, 1), "divorce")
    book = book_of(people, links)
    paid = pay(book, Full(book, full={1: 1_600}), last=(2026, 1))
    assert paid.spans(2) == []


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
