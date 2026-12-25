"""Pay from 2025 on for the people of 2024, and the rules that stop it.

The model's earnings law (``engine/forward_earnings.py``) draws pay in even
years, from that of two and four years before, and repeats it in odd ones. It
pays only people whom it knows by number. :func:`law_state` and
:func:`generator_for` give it the people of a start in 2024, and
:func:`with_memory` writes what it remembers of them into the roster: the
group "pay_memory" of :data:`populace_dynamics.joined.yearly_table.ROSTER`.

The law knows neither disability awards nor claims. So each year goes through
``apply_earnings``, :func:`pay_after_award`, :func:`pay_after_claim` and
:func:`check_memory`, in this order. The caller names each rule; none is a
default. Pay of the year of an award or claim stays whole, whatever the month,
and pay of 2024 is a fact that no rule changes.

A 0 by a rule goes into ``earnings``, and in an even year into ``gen_earn_w2``
too. In an odd year that column holds last year's pay, which the person really
had. ``earnings_domain`` stays true, because this 0 is known.

All amounts are dollars of their year on the law's own wage path.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace

import numpy as np
import pandas as pd

from populace_dynamics.engine.forward_earnings import (
    AGE_MAX,
    AGE_MIN,
    RANK_CLAMP_HI,
    RANK_CLAMP_LO,
    ForwardEarningsGenerator,
)
from populace_dynamics.joined.run_calendar import JoinedRunError, plain_int
from populace_dynamics.joined.yearly_table import (
    ROSTER,
    _check_columns,
    _known,
    _of_groups,
    _refuse,
    check_rows,
    check_year,
)
from populace_dynamics.older_earnings import (
    LAST_AGE,
    OlderEarningsGenerator,
    OlderEarningsLaw,
)

__all__ = [
    "NO_PAY_AFTER_THE_AWARD",
    "NO_PAY_AFTER_THE_CLAIM",
    "START",
    "WORK_GOES_ON",
    "LawState",
    "Stopped",
    "check_memory",
    "generator_for",
    "law_state",
    "pay_after_award",
    "pay_after_claim",
    "reference_group",
    "with_memory",
]

#: The year of the start, which is also the last one of the law's fit.
START = 2024
WORK_GOES_ON = "work_goes_on"
NO_PAY_AFTER_THE_AWARD = "no_pay_from_the_year_after_the_award"
NO_PAY_AFTER_THE_CLAIM = "no_pay_from_the_year_after_the_claim"

_BEFORE = START - 2
_CLOSE = 1e-9
_MEMORY = ROSTER["pay_memory"]
#: What a rule reads and writes, whatever it asks of awards or claims.
_FOR_A_RULE = {
    "person_id": "int64",
    "year": "int64",
    "weight": "float64",
    "earnings": "float64",
    "earnings_domain": "bool",
    "gen_earn_w2": "float64",
}
_FOR_THE_LAW = {
    "person_id": "int64",
    "u_w": "float64",
    "pay_2024": "float64",
    "pay_2022": "float64",
}
_FOR_THE_REFERENCE = {"value": "float64", "weight": "float64"}


@dataclass(frozen=True)
class LawState:
    """Whom the law takes, with what it has to know, and whom it doesn't.

    ``people``: ``person_id``, ``u_w`` (the rank), ``pay_2024`` and
    ``pay_2022``, which is missing if unknown. ``left_out``: ``person_id``,
    ``weight`` and ``reason``: "under_25", "over_69" or "pay_unknown".
    """

    people: pd.DataFrame
    left_out: pd.DataFrame


@dataclass(frozen=True)
class Stopped:
    """The roster after a rule, and everybody whose pay the rule holds at 0.

    ``people``: ``person_id``, ``rule``, ``earnings_before`` and ``weight``.
    Under ``work_goes_on`` there's nobody.
    """

    roster: pd.DataFrame
    people: pd.DataFrame


# The people of 2024


def _over_index(
    pay: pd.Series, years: pd.Series, index: Mapping[int, float]
) -> pd.Series:
    """Pay over the average wage of its own year."""
    wages = years.map(lambda year: float(index.get(int(year), np.nan)))
    wages = wages.astype("float64")
    _refuse({"WAGE_INDEX_MISSING": ~(np.isfinite(wages) & (wages > 0))})
    return pay / wages


def _means(people: pd.Series, years: pd.Series, values: pd.Series):
    """Each person's mean, added up by year so that no order matters."""
    rows = pd.DataFrame({"person": people, "year": years, "value": values})
    rows = rows.sort_values(["person", "year"])
    return rows.groupby("person")["value"].mean()


def reference_group(
    panel: pd.DataFrame, index: Mapping[int, float]
) -> pd.DataFrame:
    """Lifelong pay of the people of a fit: ``value`` and ``weight``.

    ``panel`` is ``ForwardEarningsFit.estimation_panel``. The value is the
    mean of pay over the wage index of the same year, zeros included, and the
    weight that of the person's last row.
    """
    _need(panel, ("person_id", "period", "earnings", "age", "weight"))
    pay, weight = panel["earnings"], panel["weight"]
    _refuse(
        {
            "BAD_PANEL": ~(np.isfinite(pay) & (pay >= 0))
            | ~(np.isfinite(weight) & (weight > 0))
            | ~panel["age"].between(AGE_MIN, AGE_MAX)
            | panel["person_id"].isna()
            | (panel["period"] % 1 != 0)
            | panel.duplicated(["person_id", "period"])
        }
    )
    if panel.empty:
        raise JoinedRunError("BAD_PANEL", "nobody is in the panel")
    values = _means(
        panel["person_id"],
        panel["period"],
        _over_index(pay, panel["period"], index),
    )
    last = panel.sort_values("period").groupby("person_id")["weight"].last()
    return pd.DataFrame(
        {
            "value": values.to_numpy(dtype=np.float64),
            "weight": last.loc[values.index].to_numpy(dtype=np.float64),
        }
    )


def _need(table: pd.DataFrame, names: Iterable[str]) -> None:
    missing = [name for name in names if name not in table]
    if missing:
        raise JoinedRunError("WRONG_COLUMNS", f"missing: {', '.join(missing)}")


def _check_start(roster: pd.DataFrame) -> None:
    columns = _of_groups(("core", "pay"))
    _check_columns(roster, columns, only=False)
    _refuse({"NOT_THE_START": roster["year"] != START})
    check_year(roster[list(columns)], START, groups=("core", "pay"))


def _ranks(values: pd.Series, reference: pd.DataFrame) -> np.ndarray:
    """The share of the reference's weight below, with half of the equals."""
    _check_columns(reference, _FOR_THE_REFERENCE, only=False)
    value, weight = reference["value"], reference["weight"]
    _refuse(
        {
            "BAD_REFERENCE": ~(np.isfinite(value) & (value >= 0))
            | ~(np.isfinite(weight) & (weight > 0))
        }
    )
    if reference.empty:
        raise JoinedRunError("BAD_REFERENCE", "nobody is in the reference")
    order = np.lexsort((weight, value))
    levels = value.to_numpy()[order]
    up_to = np.concatenate([[0.0], np.cumsum(weight.to_numpy()[order])])
    below = up_to[np.searchsorted(levels, values, side="left")]
    with_equals = up_to[np.searchsorted(levels, values, side="right")]
    ranks = (below + with_equals) / 2 / up_to[-1]
    return np.clip(ranks, RANK_CLAMP_LO, RANK_CLAMP_HI)


def law_state(
    roster: pd.DataFrame,
    past_pay: pd.DataFrame,
    reference: pd.DataFrame,
    index: Mapping[int, float],
) -> LawState:
    """Say whom of the roster of 2024 the law takes, and what it has to know.

    It takes everybody of 25 to 69 whose pay of 2024 is known in
    ``past_pay``, a known 0 too. ``reference`` is from
    :func:`reference_group`, and ``index`` maps years to the run's average
    wage in dollars. The rank compares the mean of pay over index, in the
    known years of ages 25 to 64, with the reference; without such a year
    it's 0.5, as in the fit.
    """
    _check_start(roster)
    check_rows("past_pay", past_pay)
    labor = past_pay["labor"]
    _refuse(
        {
            "WRONG_YEAR": past_pay["year"] > START,
            "BAD_AMOUNT": (labor < 0)
            | np.isinf(labor)
            | (labor.notna() & (past_pay["labor_origin"] == "unknown")),
        }
    )
    roster = roster.sort_values("person_id", ignore_index=True)
    ids, age = roster["person_id"], roster["age"]
    known = past_pay[labor.notna() & past_pay["person_id"].isin(ids)]

    def pay_of(year: int) -> pd.Series:
        rows = known[known["year"] == year]
        return ids.map(rows.set_index("person_id")["labor"]).astype("float64")

    pay = pay_of(START)
    _refuse(
        {
            "PAY_OF_2024_DISAGREES": pay.notna().to_numpy()
            & (pay != roster["earnings"]).to_numpy()
        }
    )
    reason = np.select(
        [age < AGE_MIN, age > LAST_AGE, pay.isna()],
        ["under_25", "over_69", "pay_unknown"],
        default="",
    )
    taken = reason == ""

    born = known["person_id"].map(roster.set_index("person_id")["birth_year"])
    counts = known["person_id"].isin(ids[taken]) & (
        known["year"] - born
    ).between(AGE_MIN, AGE_MAX)
    rows = known[counts]
    means = _means(
        rows["person_id"],
        rows["year"],
        _over_index(rows["labor"], rows["year"], index),
    )
    ranks = pd.Series(_ranks(means, reference), index=means.index)
    people = pd.DataFrame(
        {
            "person_id": ids,
            "u_w": ids.map(ranks).astype("float64").fillna(0.5),
            "pay_2024": pay,
            "pay_2022": pay_of(_BEFORE),
        }
    )
    left_out = roster[["person_id", "weight"]].assign(reason=reason)
    return LawState(
        people=people[taken].reset_index(drop=True),
        left_out=left_out[~taken].reset_index(drop=True),
    )


def generator_for(
    state: LawState,
    fitted: ForwardEarningsGenerator,
    older: OlderEarningsLaw,
    *,
    index: Mapping[int, float],
) -> OlderEarningsGenerator:
    """The fitted law for the people of ``state``, up to and with age 69.

    ``older`` is the law for 65 to 69, on the same wage path. The fitted
    object doesn't change, and its own people aren't in the new one.
    """
    path = fitted.wage_index
    last = {int(fitted.boundary_year), int(path.boundary_year)}
    if last != {START}:
        raise JoinedRunError(
            "LAW_OF_ANOTHER_YEAR",
            f"the law and its wage path end in {sorted(last)}, not {START}",
        )
    if fitted.earnings_frame_update_columns:
        raise JoinedRunError(
            "LAW_WITH_MORE_MEMORY",
            "this law keeps another column, which the roster hasn't",
        )
    years = pd.Series([_BEFORE, START])
    law = years.map(lambda year: float(path.actual.get(year, np.nan)))
    ratio = _over_index(law, years, index)
    _refuse({"WAGE_INDEX_DIFFERS": ~((ratio - 1).abs() <= _CLOSE)})

    people = state.people
    _check_columns(people, _FOR_THE_LAW)
    pay, earlier = people["pay_2024"], people["pay_2022"]
    _refuse(
        {
            "REPEATED_PERSON": people["person_id"].duplicated(),
            "BAD_STATE": ~people["u_w"].between(0, 1)
            | ~(np.isfinite(pay) & (pay >= 0))
            | (earlier < 0)
            | np.isinf(earlier),
        }
    )
    ids = people["person_id"].tolist()
    before = people["pay_2022"].notna()
    generator = replace(
        fitted,
        u_w_by_person=dict(zip(ids, people["u_w"].tolist(), strict=True)),
        realized_earn_2014_by_person=dict(
            zip(ids, people["pay_2024"].tolist(), strict=True)
        ),
        realized_earn_2012_by_person=dict(
            zip(
                people.loc[before, "person_id"].tolist(),
                people.loc[before, "pay_2022"].tolist(),
                strict=True,
            )
        ),
    )
    return OlderEarningsGenerator(generator, older, after_69="leave")


def with_memory(
    roster: pd.DataFrame, generator: OlderEarningsGenerator
) -> pd.DataFrame:
    """The roster of 2024 with the group "pay_memory".

    Whoever the law doesn't take keeps the pay of 2024. Everybody whom it
    takes has to be there.
    """
    _check_start(roster)
    gone = generator.domain_person_ids.difference(roster["person_id"])
    if gone:
        raise JoinedRunError(
            "OTHER_PEOPLE",
            f"people of the law who aren't in the roster: {len(gone)}",
        )
    others = [name for name in roster if name not in _MEMORY]
    out = generator.materialize_initial_frame(roster[others])
    inside = out["earnings_domain"].to_numpy(dtype=bool)
    _refuse(
        {
            "PAY_OF_2024_DISAGREES": inside
            & (out["earnings"] != roster["earnings"]).to_numpy()
        }
    )
    out["earnings"] = roster["earnings"]
    return out[[*others, *_MEMORY]]


# The rules that stop pay


def _year_of(roster: pd.DataFrame, columns: Mapping[str, str]) -> int:
    """The one year of a roster that has these columns and known pay."""
    _check_columns(roster, columns, only=False)
    year, pay, weight = (roster[n] for n in ("year", "earnings", "weight"))
    _refuse(
        {
            "WRONG_YEAR": (year != year.max()) | (year < START),
            "REPEATED_PERSON": roster["person_id"].duplicated(),
            "EARNINGS_MISSING": pay.isna() | (pay == np.inf),
            "EARNINGS_NEGATIVE": pay < 0,
            "BAD_WEIGHT": ~(np.isfinite(weight) & (weight > 0)),
        }
    )
    return int(roster["year"].iloc[0]) if len(roster) else START


def _stop(roster: pd.DataFrame, holds: np.ndarray, rule: str) -> Stopped:
    """Write the 0 for everybody inside the law for whom the rule holds."""
    stops = holds & roster["earnings_domain"].to_numpy(dtype=bool)
    stops &= (roster["year"] > START).to_numpy()
    names = ["person_id", "earnings", "weight"]
    people = roster.loc[stops, names].rename(
        columns={"earnings": "earnings_before"}
    )
    people.insert(1, "rule", pd.Series(rule, people.index, dtype="object"))
    out = roster.copy()
    out.loc[stops, "earnings"] = 0.0
    even = (roster["year"] % 2 == 0).to_numpy()
    out.loc[stops & even, "gen_earn_w2"] = 0.0
    return Stopped(roster=out, people=people.reset_index(drop=True))


def _check_rule(rule: str, function: str, rules: tuple[str, ...]) -> None:
    if rule not in rules:
        raise JoinedRunError(
            "UNKNOWN_RULE", f"{function} knows {' and '.join(rules)}"
        )


def pay_after_award(roster: pd.DataFrame, rule: str) -> Stopped:
    """Pay of a year from 2025 on beside a disability benefit.

    ``work_goes_on`` leaves the law's pay as it is. Under
    ``no_pay_from_the_year_after_the_award`` it's 0 in each year after
    ``di_award_year``, up to and with a later ``di_recovery_year``. The turn
    into a retirement benefit doesn't end that. After a recovery the law
    draws again in the next even year, and until then it repeats the 0.
    """
    _check_rule(
        rule, "pay_after_award", (WORK_GOES_ON, NO_PAY_AFTER_THE_AWARD)
    )
    wanted = _FOR_A_RULE | ROSTER["disability"]
    year = _year_of(roster, wanted)
    award, recovery = roster["di_award_year"], roster["di_recovery_year"]
    if rule == WORK_GOES_ON:
        return _stop(roster, np.zeros(len(roster), dtype=bool), rule)
    disabled = (
        roster["di_entitled"]
        | roster["di_conversion_year"].notna()
        | _known(recovery >= year)
    )
    _refuse(
        {
            "AWARD_YEAR_UNKNOWN": disabled.to_numpy(dtype=bool)
            & award.isna().to_numpy()
            & roster["earnings_domain"].to_numpy(dtype=bool)
            & (year > START)
        }
    )
    over = _known(recovery > award) & _known(recovery < year)
    return _stop(roster, _known(award < year) & ~over, rule)


def pay_after_claim(
    roster: pd.DataFrame, rule: str, *, not_insured: Iterable[int]
) -> Stopped:
    """Pay of a year from 2025 on beside a claimed retirement benefit.

    ``work_goes_on`` leaves the law's pay as it is. Under
    ``no_pay_from_the_year_after_the_claim`` it's 0 for whoever is
    ``claimed``, unless ``claim_year`` is this year or later. A missing one
    means a claim before 2025. ``not_insured`` holds the ids of claimants who
    lack quarters of coverage. They go on working, because they'd never get a
    benefit otherwise.
    """
    _check_rule(
        rule, "pay_after_claim", (WORK_GOES_ON, NO_PAY_AFTER_THE_CLAIM)
    )
    wanted = {
        name: ROSTER["claims"][name] for name in ("claimed", "claim_year")
    }
    year = _year_of(roster, _FOR_A_RULE | wanted)
    claimed = roster["claimed"].to_numpy(dtype=bool)
    working = {plain_int(person, "person id") for person in not_insured}
    others = working.difference(roster.loc[claimed, "person_id"])
    if others:
        raise JoinedRunError(
            "NOT_A_CLAIMANT",
            f"{len(others)} of not_insured haven't claimed in this roster",
        )
    if rule == WORK_GOES_ON:
        return _stop(roster, np.zeros(len(roster), dtype=bool), rule)
    late = _known(roster["claim_year"] >= year)
    exempt = roster["person_id"].isin(working).to_numpy()
    return _stop(roster, claimed & ~late & ~exempt, rule)


def check_memory(roster: pd.DataFrame) -> None:
    """Refuse a roster whose memory of pay can't be right.

    Inside the law ``u_w`` is a rank, the last pay and that of 2024 are known,
    and in an even year the last pay is ``earnings``. The pay before the last
    can be unknown until 2025 alone: from 2026 on it's that of 2024 or later.
    Outside, everything is missing.
    """
    year = _year_of(roster, _FOR_A_RULE | _MEMORY)
    inside = roster["earnings_domain"].to_numpy(dtype=bool)
    amounts = roster[[name for name in _MEMORY if name != "earnings_domain"]]
    missing = amounts.isna()
    known = ["u_w", "gen_earn_w2", "realized_earn_2014"]
    if year >= START + 2:
        known.append("gen_earn_w4")
    wrong = missing[known].any(axis=1)
    wrong |= ((amounts < 0) | np.isinf(amounts)).any(axis=1)
    wrong |= roster["u_w"] > 1
    if year % 2 == 0:
        wrong |= roster["gen_earn_w2"] != roster["earnings"]
    _refuse(
        {
            "MEMORY_DISAGREES (inside the law)": inside & wrong.to_numpy(),
            "MEMORY_DISAGREES (outside the law)": ~inside
            & ~missing.all(axis=1).to_numpy(),
        }
    )
