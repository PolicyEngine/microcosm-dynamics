"""Social Security benefits already in payment, carried forward a year.

:func:`pay` fills the loop's claiming slot, ``PeriodModules.claiming``. It
raises last December's amounts, ends or moves those that an event of the year
touches, starts the survivors' amounts that ``new_widow`` gives, and writes
down why. Nobody claims an own benefit here. Sections are of 42 U.S.C.

A row holds the payment received in December of its year, the benefit for
November. So it carries the increases through the December before.

**Only an event ends an amount, never a zero.** The survey can hold a paid
wife beside an unpaid husband, and her amount goes on. The events are a death
of the partner, a recovery from disability, a child who has reached 18, and
a child in care who is gone or grown. None of them ends or raises a
dependent's amount that an adult is paid for a child: nobody knows on whose
record it is. ``WHY`` in
:mod:`~populace_dynamics.from_2024.columns` has every reason with its event.

**Two events in one year.** An amount goes by what holds at the end of the
year, whichever event came first. So the year's work has an order: own
benefits, then children, then who is in care, and only then what is paid on
other people's records.

**Simpler than the law.** A child's amount ends at 18 for pupils too, whom
402(d)(1) pays until 19. The survey doesn't name parents, so a parent's death
doesn't change a child's amount. A recovery at home ends a child's
dependents' amount, unless somebody there still has an own amount or lost a
partner in the run. When a carer's child is gone or grown, only children under
16 can follow, not an older disabled one, and any of them will do. An own
amount that ends is added whole to what is paid on another record, though a
cut for age can apply to it too. Only a survivors' amount that started in the
run is worked out again or, under 60, ends. When a disability amount becomes a
retirement amount, the survivors' amount beside it stays, which is an
assumption: 402(q)(3) leaves open which cut for age holds then, and
``LEFT_OUT`` has the three readings.

**Sources.** The words of 402(q) are in ``tests/data/track_b``, in
``arf_recompute_sources/lii_usc_402q_415f_excerpts.txt``, and those of
402(k)(3)(A) and (s) beside it in ``gross_benefit_sources``. The words of
402(k)(2) aren't there. The code follows what the outside reviews say of it.
"""

from __future__ import annotations

from collections.abc import Callable, MutableMapping
from dataclasses import dataclass

import numpy as np
import pandas as pd

from populace_dynamics.engine.loop import PeriodContext
from populace_dynamics.from_2024.care import (
    IN_CARE_UNTIL,
    is_disabled,
    paid_as_a_dependent,
    the_next_child,
)
from populace_dynamics.starting_stock.pia import cola_factor

__all__ = ["pay"]

KINDS = ("retirement", "disability", "survivors", "dependents")
AMOUNTS = [f"monthly_{kind}" for kind in KINDS]
RETIREMENT, DISABILITY, SURVIVORS, DEPENDENTS = AMOUNTS
#: A child is paid until this age, and beyond it if disabled, 402(d)(1).
CHILD_UNTIL = 18
#: From these ages an adult needs no child in care: a wife or husband,
#: 402(b)(1), a widow(er), and a disabled widow(er), 402(e)(1).
SPOUSE_FROM, WIDOW_FROM, DISABLED_WIDOW_FROM = 62, 60, 50
#: The outcomes with which a widow(er) can still start a benefit.
OPEN_OUTCOMES = ("waiting", "own_is_larger", "earlier_is_larger")
#: Dollars this close are the same amount, computed in another order.
_ROUNDING = 1e-6


@dataclass
class _Year:
    """A year's table while it's worked on, and why its amounts changed.

    ``opened`` is the table as it was before the year's work, with last year's
    amounts raised.
    """

    table: pd.DataFrame
    reasons: pd.DataFrame
    opened: pd.DataFrame

    def put(self, rows, column: str, amounts, reason: str) -> None:
        """Write one amount, or a series of them, and why.

        ``rows`` is a mask or an index. A row that has its amount already
        keeps the reason it has. A dependent's amount that is paid for a child
        stays as it is.
        """
        before = self.table.loc[rows, column]
        if column == DEPENDENTS:
            for_child = self.table["dependents_for_child"]
            before = before[~for_child[before.index]]
        after = pd.Series(amounts, index=before.index, dtype=float)
        changed = before.index[before.ne(after)]
        self.table.loc[changed, column] = after[changed]
        self.reasons.loc[changed, column] = reason


def _is(years: pd.Series, year: int) -> pd.Series:
    return years.eq(year).fillna(False).astype(bool)


def _own_record(work: _Year, year: int) -> None:
    """Convert disability amounts to retirement, and end them at recovery."""
    table = work.table
    converts = _is(table["di_conversion_year"], year)
    both = table[RETIREMENT] + table[DISABILITY]
    work.put(converts, RETIREMENT, both, "converted")
    work.put(converts, DISABILITY, 0.0, "converted")
    disabled_worker = table["worker_type"].eq("disabled_worker")
    table.loc[converts & disabled_worker, "worker_type"] = "retired_worker"

    recovers = _is(table["di_recovery_year"], year)
    work.put(recovers, DISABILITY, 0.0, "recovered")
    unpaid = recovers & table[RETIREMENT].eq(0)
    table.loc[unpaid, "worker_type"] = "none"
    table.loc[unpaid, "claim_state"] = "not_yet"
    table.loc[unpaid, ["full_benefit", "claim_factor"]] = np.nan


def _due(row: pd.Series, new_widow: Callable) -> float:
    """What a widow(er)'s benefit that has begun pays, by ``row``.

    The cut stays that of the age in ``survivor_started_year``, or of 60 if
    that is later, 402(q)(6)(A)(iii). A disability benefit that has become a
    retirement benefit since then still counts as one here: that is the
    assumption about conversions. For somebody with two worker amounts the cut
    was on the whole from the start, 402(q)(3)(E), and stays there.
    """
    row, started = row.copy(), row["survivor_started_year"]
    row["age"] = max(WIDOW_FROM, started - row["birth_year"])
    row[SURVIVORS] = 0.0
    converted = row["di_conversion_year"]
    since = pd.notna(converted) and converted > started
    if since and row["worker_type"] == "retired_worker":
        row[DISABILITY], row[RETIREMENT] = row[RETIREMENT], 0.0
    return float(new_widow(row)[0])


def _after_own_or_care_ended(
    work: _Year, year: int, new_widow: Callable
) -> None:
    """Work out again what is paid on other people's records.

    An own benefit is taken off it, 402(k)(3)(A), so one that ends is added
    there. That holds for a carer and for an adult of 60 or over, whose right
    to it isn't a disability.

    A survivors' amount that ``new_widow`` started is worked out again
    instead. The cut for age spared the part that the disability benefit
    covered, 402(q)(3)(C), and falls on all of it once that has ended, (D). It
    can leave less than three quarters of the full benefit again once the late
    partner's child isn't in care any more, (q)(5)(D). Who is in care has to be
    settled by now. If the own benefit is the larger one then, nothing is paid
    beside it, and ``survivor_started_year`` stays, because the cut does. The
    amount can come back when the own benefit ends. Under 60 the right to the
    amount was the disability, 402(e)(1), so the amount ends with it and the
    person waits for 60.

    An amount above what ``new_widow`` gives was kept from an earlier one, and
    only a larger one replaces it.
    """
    table = work.table
    recovers = _is(table["di_recovery_year"], year)
    cared, cares = (
        of["care_record"].eq("partner").fillna(False).astype(bool)
        for of in (work.opened, table)
    )
    begun = table["survivor_started_year"].notna()
    over = cared & ~cares
    for label, row in table[begun & (recovers | over)].iterrows():
        if recovers[label] and row["age"] < WIDOW_FROM:
            work.put([label], SURVIVORS, 0.0, "own_ended")
            table.loc[label, "survivor_outcome"] = "waiting"
            table.loc[label, "survivor_started_year"] = pd.NA
            continue
        paid, due = row[SURVIVORS], _due(row, new_widow)
        if over[label]:
            last = _due(work.opened.loc[label], new_widow)
            kept = paid if paid > last + _ROUNDING else 0.0
        else:
            kept = paid
        amount = max(due, kept)
        if abs(amount - paid) <= _ROUNDING:
            continue
        reason = "own_ended" if amount > paid else "care_ended"
        work.put([label], SURVIVORS, amount, reason)
        table.loc[label, "survivor_outcome"] = (
            "started" if amount > 0 else "own_is_larger"
        )
        if amount > 0:
            table.loc[label, "family_role"] = "adult"
    adult = table["family_role"].eq("adult") & table["age"].ge(WIDOW_FROM)
    gains = recovers & ~begun & (adult | table["family_role"].eq("carer"))
    for column in (SURVIVORS, DEPENDENTS):
        paid = gains & table[column].gt(0)
        lost = work.opened[DISABILITY]
        work.put(paid, column, table[column] + lost, "own_ended")
        gains &= ~paid


def _children(work: _Year, year: int) -> None:
    """End both amounts at 18, and dependents' amounts after a recovery.

    A disabled child goes on after 18, as an adult child. A recovery ends the
    amount if nobody at home has an own amount any more: a parent has to be
    paid or to have died, 402(d)(1). The table doesn't say whose parent died,
    so anybody at home who lost a partner in the run stands for a dead parent.
    If only the child itself has recovered, it's the disability that has ended
    on which the amount of an adult child rests.
    """
    table = work.table
    grown = table["family_role"].eq("child") & table["age"].ge(CHILD_UNTIL)
    disabled = is_disabled(table)
    table.loc[grown & disabled, "family_role"] = "adult_child"
    for column in (SURVIVORS, DEPENDENTS):
        work.put(grown & ~disabled, column, 0.0, "reached_18")

    child = table["family_role"].isin(["child", "adult_child"])
    home = table["household_id"]
    recovers = _is(table["di_recovery_year"], year)
    paid = table[[RETIREMENT, DISABILITY]].gt(0).any(axis=1)
    widowed = table["partner_died_year"].notna()
    at_home = recovers.groupby(home).transform("sum")
    record_at_home = (paid | widowed).groupby(home).transform("any")
    others = at_home > recovers.astype("int64")
    stops = child & ~record_at_home
    work.put(stops & others, DEPENDENTS, 0.0, "worker_not_paid")
    work.put(stops & recovers & ~others, DEPENDENTS, 0.0, "own_ended")


def _carers(work: _Year, year: int) -> None:
    """Find the next child in care, or another right, or end both amounts.

    The next child is looked for whether or not anybody is paid for the care.
    A disability gives a right from 50 on as long as nobody has recovered from
    it. A disability benefit shows one, too. Whoever is widowed this year has
    a widow(er)'s right from 60 on: what the death ends is still there then,
    for :func:`_partners` to end and :func:`_new_widows` to keep.
    """
    table = work.table
    age, disabled = table["age"], is_disabled(table)
    in_care = table.loc[age.lt(IN_CARE_UNTIL) | disabled, "person_id"]
    had = table["care_child_person_id"]
    looks = had.notna() & ~had.isin(in_care)
    follows = the_next_child(table)
    for column in follows:
        table.loc[looks, column] = follows.loc[looks, column]

    alone = looks & table["care_child_person_id"].isna()
    alone &= table["family_role"].eq("carer")
    disabled |= table[DISABILITY].gt(0)
    widow = age.ge(WIDOW_FROM) | (disabled & age.ge(DISABLED_WIDOW_FROM))
    widowed = _is(table["partner_died_year"], year)
    adult = age.ge(SPOUSE_FROM) | (table[SURVIVORS].gt(0) & widow)
    adult |= widowed & age.ge(WIDOW_FROM)
    table.loc[alone & adult, "family_role"] = "adult"
    for column in (SURVIVORS, DEPENDENTS):
        work.put(alone & ~adult, column, 0.0, "no_child_under_16")


def _partners(work: _Year, year: int) -> pd.Series:
    """End dependents' amounts when the worker dies or isn't paid any more.

    Returns what the deaths ended, 0 for everybody else. The partner is
    looked up in this year's table, because the ``partner_`` columns still
    hold last year's record.
    """
    table = work.table
    adult = table["family_role"].isin(["adult", "carer"])
    widowed = adult & _is(table["partner_died_year"], year)
    ended = paid_as_a_dependent(table).where(widowed, 0.0)
    work.put(widowed, DEPENDENTS, 0.0, "worker_died")

    recovers = _is(table["di_recovery_year"], year)
    unpaid = table.loc[recovers & table[RETIREMENT].eq(0), "person_id"]
    stops = adult & table["spouse_person_id"].isin(unpaid)
    work.put(stops, DEPENDENTS, 0.0, "worker_not_paid")
    return ended


def _new_widows(
    work: _Year, year: int, ended: pd.Series, new_widow: Callable
) -> None:
    """Ask for the benefit of everybody who can still start one.

    Whoever has a ``survivor_started_year`` has started it: the own benefit is
    larger since the care of a child ended, and stays larger.

    From 60 on, a survivors' amount is at least the dependents' amount that the
    death ended: by law a widow(er) gets at least 71.5 percent of the full
    benefit, 402(q), and a spouse at most half, 402(b)(2). An earlier
    survivors' amount isn't added to it. Of two amounts on other people's
    records only the larger is paid, 402(k)(2).
    """
    table = work.table
    still = table["survivor_outcome"].isin(OPEN_OUTCOMES)
    asked = table[still & table["survivor_started_year"].isna()]
    answers = pd.DataFrame(
        [new_widow(row) for _, row in asked.iterrows()],
        index=asked.index,
        columns=["amount", "outcome"],
    )
    ended = ended[asked.index]
    kept = asked["age"].ge(WIDOW_FROM) & ended.gt(answers["amount"])
    work.put(asked.index, SURVIVORS, answers["amount"], "widowed")
    work.put(asked.index[kept], SURVIVORS, ended, "kept")
    table.loc[asked.index, "survivor_outcome"] = answers["outcome"]
    starts = answers["outcome"].eq("started")
    table.loc[asked.index[starts], "survivor_started_year"] = year
    adult = kept | starts
    table.loc[asked.index[adult], "family_role"] = "adult"


def pay(
    frame: pd.DataFrame,
    context: PeriodContext,
    rng: np.random.Generator,
    *,
    increase: Callable[[int], float],
    new_widow: Callable[[pd.Series], tuple[float, str]],
    changes: MutableMapping[int, pd.DataFrame],
) -> pd.DataFrame:
    """Return the year's table, with the same people in the same order.

    ``frame`` comes after the year's deaths, ageing, marriages and
    disability step, with last December's amounts. ``increase(year)`` is the
    increase of that December as a fraction, and is asked for the year before
    ``context.year``. ``new_widow(row)`` gives the survivors' amount from now
    on, an earlier one included, and the outcome. It is asked once a year
    about each person whose outcome is waiting, own_is_larger or
    earlier_is_larger, after the year's other events. It is also asked about
    somebody whose benefit started in an earlier year when their own
    disability benefit ends, or the care of the late partner's child, with the
    age at the start in place of today's and a survivors' amount of 0. If it
    says that nothing is due any more, the outcome becomes own_is_larger, and
    the year of the start stays. If an own disability benefit ends under 60,
    the outcome becomes waiting, and the amount 0.

    ``changes[year]`` gets a row for each amount that isn't last year's
    raised one: ``person_id``, ``year``, ``kind``, ``reason``, ``before``
    (last year's, raised) and ``after``. Where two events touch an amount,
    the last one is named. Nothing is rounded, and ``rng`` isn't used.
    """
    year = int(context.year)
    table = frame.reset_index(drop=True)
    up = cola_factor({year - 1: increase(year - 1)}, year - 1, year)
    table[[*AMOUNTS, "full_benefit", "partner_full_benefit"]] *= up
    before = table[AMOUNTS].to_numpy(copy=True)
    reasons = pd.DataFrame(index=table.index, columns=AMOUNTS, dtype=object)

    work = _Year(table, reasons, table.copy())
    _own_record(work, year)
    _children(work, year)
    _carers(work, year)
    _after_own_or_care_ended(work, year, new_widow)
    ended = _partners(work, year)
    _new_widows(work, year, ended, new_widow)
    nothing = table[SURVIVORS].eq(0) & paid_as_a_dependent(table).eq(0)
    table.loc[nothing, "family_role"] = "none"

    after = table[AMOUNTS].to_numpy()
    row, kind = np.nonzero(after != before)
    changes[year] = pd.DataFrame(
        {
            "person_id": table["person_id"].to_numpy()[row],
            "year": np.full(len(row), year),
            "kind": np.array(KINDS, dtype=object)[kind],
            "reason": reasons.to_numpy()[row, kind],
            "before": before[row, kind],
            "after": after[row, kind],
        }
    )
    table.index = frame.index
    return table
