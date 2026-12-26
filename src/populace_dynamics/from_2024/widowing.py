"""A death makes a widow or widower, and a survivor's benefit.

Three functions, for three slots of the yearly loop:

* :func:`mark_deaths` follows the deaths and writes the year on the row of
  each dead person's spouse;
* :func:`marriage_step` turns that into widowhood, and draws a partner's
  death for the married without a link;
* :func:`new_widow` works out what a new widow or widower is paid, in the
  year of the death and in later years.

Sections are of 42 U.S.C.

**What is taken for granted**

* The separated count as married, and so can be widowed.
* A marriage has lasted the nine months before the death that 416(c) asks of
  a widow and 416(g) of a widower.
* Whoever has a disability benefit of their own meets what 402(e)(1)(B)(ii)
  asks of a disabled widow(er), the five months of waiting included.
* The child that a row names as in care is the late partner's if
  ``care_record`` says "partner", and entitled for as long as it's in care.
* Somebody with a retirement and a disability amount keeps both, as recorded.
  The law pays the larger one, 402(k)(4). The run counts these people.
* A row holds the payment received in December, which is the benefit for
  November. The law pays a survivor from the month of the death on. So for a
  death in December the survivor's payment starts a month early here.
* The partner of a married person without a link is of the other sex, and a
  fixed number of years older than a wife or younger than a husband. If
  that partner has a row elsewhere, it stays, whatever is drawn here.

Nothing here raises an amount for the cost of living: every amount on a row
is at that row's level already.

The words of 402(q) are in ``tests/data/track_b``, in
``arf_recompute_sources/lii_usc_402q_415f_excerpts.txt``, and those of
402(k)(3)(A) and (k)(4) beside it, in ``gross_benefit_sources``.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from populace_dynamics.engine.loop import MaritalStepResult, PeriodContext
from populace_dynamics.from_2024.columns import CODES
from populace_dynamics.from_2024.in_payment import DISABLED_WIDOW_FROM
from populace_dynamics.household import survivor_months_early
from populace_dynamics.ss.benefits import survivor_reduction
from populace_dynamics.ss.params import SSAParameters
from populace_dynamics.track_b.gross_benefits import (
    widow_reduction_period_months,
)

__all__ = ["mark_deaths", "marriage_step", "new_widow"]

_MARRIAGE = [
    "marital_status",
    "spouse_person_id",
    "no_link_reason",
    "partner_died_year",
    "late_spouse_person_id",
    "survivor_outcome",
]
#: The youngest and the oldest partner assumed for somebody without a link.
_YOUNGEST, _OLDEST = 18, 119
#: "Larger" means by a cent. Amounts can differ in their last digits from what
#: they stand for, so a cent less a ten-thousandth of one is enough.
_CENT = 0.01 - 1e-6
#: A mother's or father's part of the full benefit, 402(g)(2).
_MOTHERS_SHARE = 0.75


def mark_deaths(
    before: pd.DataFrame, survivors: pd.DataFrame, year: int
) -> pd.DataFrame:
    """The survivors, with ``partner_died_year`` where a spouse has died.

    ``before`` is the table that the deaths step got and ``survivors`` what
    it returned: whoever is missing from it died in ``year``.
    """
    numbers = before["person_id"]
    dead = numbers[~numbers.isin(survivors["person_id"])]
    marked = survivors.copy()
    widowed = marked["spouse_person_id"].isin(dead)
    marked.loc[widowed, "partner_died_year"] = year
    return marked


def _assumed_partner(age: int, sex: str, gap: int) -> tuple[int, str]:
    """A partner's age and sex, for somebody of ``age`` without a link."""
    older, other = (gap, "male") if sex == "female" else (-gap, "female")
    return min(max(age + older, _YOUNGEST), _OLDEST), other


def marriage_step(
    frame: pd.DataFrame,
    context: PeriodContext,
    rng: np.random.Generator,
    *,
    death_rate: Callable[[int, int, str], float],
    partner_age_gap: int,
) -> MaritalStepResult:
    """Widow those whose partner died this year, and nobody else.

    *Linked people* are widowed if :func:`mark_deaths` wrote this year on
    their row. Their partner's number moves to ``late_spouse_person_id``. The
    step stops at a partner who has neither a row nor a recorded death, or
    who has both.

    *Married people without a link* get a draw for their partner, with the
    chance ``death_rate(year, age, sex)`` of dying this year at the age
    reached by last December. This step comes after the one that ages people,
    so that is a year less than ``age`` says. The partner is
    ``partner_age_gap`` years older than a woman and younger than a man, and
    from 18 to 119. Everybody has a draw of their own for the year, picked by
    the rank of ``person_id`` in the run. ``rng``, which all share, is unused.

    ``sim_years`` has a row a person, in the order of ``frame``, with the
    marriage as it stands after the year's deaths.
    """
    del rng
    year = int(context.year)
    state = frame[["person_id", "year", *_MARRIAGE]].copy()
    spouse = state["spouse_person_id"].copy()
    linked = spouse.notna()
    has_row = spouse.isin(state["person_id"])
    died = state["partner_died_year"].eq(year).fillna(False).astype(bool)
    wrong = linked & (has_row == died)
    if wrong.any():
        raise ValueError(
            f"{year}: a partner must have either a row or a death on record; "
            "not so for the partners of "
            f"{state.loc[wrong, 'person_id'].tolist()[:10]}"
        )
    widowed = linked & died
    state.loc[widowed, "late_spouse_person_id"] = spouse[widowed]
    state.loc[widowed, "spouse_person_id"] = pd.NA

    alone = state["marital_status"].eq("married") & ~linked
    people = frame.loc[alone, ["person_id", "age", "sex"]]
    drawn = [
        context.person_generator("marital_core", person).random()
        < death_rate(year, *_assumed_partner(age - 1, sex, partner_age_gap))
        for person, age, sex in people.itertuples(index=False)
    ]
    widowed.loc[alone] = np.array(drawn, dtype=bool)
    state.loc[widowed, "marital_status"] = "widowed"
    state.loc[widowed, "no_link_reason"] = None
    state.loc[widowed, "partner_died_year"] = year
    state.loc[widowed, "survivor_outcome"] = "waiting"
    births = pd.DataFrame(
        {"parent_person_id": [], "birth_year": []}, dtype="int64"
    )
    return MaritalStepResult(sim_years=state, births=births)


def _word(row: Mapping[str, Any] | pd.Series, column: str) -> str:
    """The code in a column that the answer needs, or an error naming it."""
    word = row[column]
    if pd.isna(word) or word not in CODES[column]:
        raise ValueError(
            f"{column} has to be one of {CODES[column]}, not {word!r}"
        )
    return word


def new_widow(
    row: Mapping[str, Any] | pd.Series, *, params: SSAParameters
) -> tuple[float, str]:
    """``(monthly_survivors, survivor_outcome)`` for a new widow or widower.

    ``row`` has a person's cells by column name, with this year's amounts.
    Unless the outcome is "started", the survivors' amount stays as it is.

    A widow(er)'s benefit, 402(e) and (f), is the partner's full benefit,
    with the partner's credits for claiming late, 402(e)(2)(C). At 60 it's
    cut by 28.5 percent, and the cut shrinks evenly to nothing at the
    survivor's full retirement age, 402(q), which goes by the year of birth.
    For somebody who has an own retirement benefit by then the cut is on all
    of it, 402(q)(3)(E), whatever else is paid. Otherwise, beside an own
    disability benefit, it's only on what the widow(er)'s benefit has above
    that, (C). With the late partner's child in care, which takes the
    ``care_record`` "partner", the cut stops at three quarters of the full
    benefit, 402(q)(5)(D). If the partner claimed early, it can't be more than
    the partner's own benefit or 82.5 percent of the full one, whichever is
    larger, 402(e)(2)(D). The survivor's own benefit is paid first, and only
    the rest comes on top of it, 402(k)(3)(A).

    The benefit starts in the first year in which the person is 60 or over,
    or 50 or over with an own disability benefit, 402(e)(1)(B), and it pays
    more, by a cent at least, than the own benefit and any survivors' amount
    already paid, which it replaces. The cut is the one for the age in that
    year, and the later the smaller. Before 60 it's the cut of 60,
    402(q)(6)(A)(iii). So whoever is "waiting", or has the outcome
    "own_is_larger" or "earlier_is_larger", is to be asked again in the next
    year. Nothing is remembered: the answer goes by the row alone.

    The other five outcomes are final. The law can pay in all of them, but the
    row doesn't hold enough to say how much: "no_link" without
    ``late_spouse_person_id``, "partner_not_paid" if the partner was paid no
    benefit of their own, "partner_unknown" if ``partner_claim_state`` says
    that nobody knows, and "no_full_benefit" without ``partner_full_benefit``
    or ``partner_claim_factor``. A known late partner without a
    ``partner_claim_state``, or a child in care without a ``care_record``, is
    a ``ValueError``.

    Everybody's birthday is taken to be in July, and an age in months to be
    12 times ``age``.
    """
    paid = float(row["monthly_survivors"])
    if pd.isna(row["late_spouse_person_id"]):
        return paid, "no_link"
    state = _word(row, "partner_claim_state")
    if state != "paid":
        unknown = state == "unknown"
        return paid, "partner_unknown" if unknown else "partner_not_paid"
    full, factor = row["partner_full_benefit"], row["partner_claim_factor"]
    if pd.isna(full) or pd.isna(factor):
        return paid, "no_full_benefit"
    age, disability = int(row["age"]), float(row["monthly_disability"])
    retirement = float(row["monthly_retirement"])
    first = params.survivor_earliest_claim_age
    if age < (DISABLED_WIDOW_FROM if disability > 0 else first):
        return paid, "waiting"
    span = widow_reduction_period_months(date(int(row["birth_year"]), 7, 1))
    law = replace(params, survivor_reduction_period_months=span)
    full, factor = float(full), float(factor)
    cut = survivor_reduction(survivor_months_early(12 * age, law), law)
    whole = law.survivor_pia_share * full * max(1.0, factor)
    # 20 CFR 404.411(e) asks for a "reduced" disability benefit, (C) for any.
    spared = 0.0 if retirement > 0 else disability
    benefit = whole - cut * (whole - spared)
    in_care = pd.notna(row.get("care_child_person_id"))
    if in_care and _word(row, "care_record") == "partner":
        benefit = max(benefit, _MOTHERS_SHARE * full)
    if factor < 1:
        benefit = min(benefit, full * max(factor, law.rib_lim_pia_share))
    more = benefit - retirement - disability
    if more < _CENT:
        return paid, "own_is_larger"
    if more - paid < _CENT:
        return paid, "earlier_is_larger"
    return more, "started"
