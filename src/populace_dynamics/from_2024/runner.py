"""The yearly run from the people of 2024.

:func:`run` takes the table of December 2024 through ``run_gate``, which
calls these steps in each year Y. It stops if one of them adds anybody or
changes a weight, or if one after the deaths loses anybody:

1. deaths, then ``mark_deaths``, which writes Y on a dead person's spouse;
2. ageing: ``age`` goes up by one, and ``year`` becomes Y;
3. marriage, which only makes widows and widowers;
4. births: nobody is born, and the marriage step's columns go into the table;
5. disability: recoveries, and conversions to retirement benefits in the year
   of full retirement age. Nobody gets a new award. The dead are gone by then,
   so the chance of recovery is the published one over that of living on;
6. earnings, which stay the same;
7. payments: ``pay`` sets the amounts of Y and writes ``changes[Y]``;
8. each living spouse's record goes onto the partner's row, and
   ``check_table`` checks the year's table.

After the last year ``check_changes`` compares each year with the one before.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import replace
from functools import partial
from typing import NamedTuple, Protocol

import numpy as np
import pandas as pd

from populace_dynamics.engine.di_entitlement import (
    apply_di_entitlement,
    fra_attainment_year,
    prepare_opening_di_state,
)
from populace_dynamics.engine.di_entitlement_rates import DIEntitlementRates
from populace_dynamics.engine.loop import (
    MaritalStepResult,
    PeriodContext,
    PeriodModules,
)
from populace_dynamics.engine.steps import advance_age
from populace_dynamics.from_2024.columns import (
    AMOUNTS,
    MARRIAGE,
    check_changes,
    check_table,
    copy_partners,
)
from populace_dynamics.from_2024.deaths import disabled_chances
from populace_dynamics.from_2024.in_payment import DISABLED_WIDOW_FROM
from populace_dynamics.from_2024.yearly_tables import LAST_AGE, SEXES
from populace_dynamics.open_population.gates import GateRunRequest, run_gate
from populace_dynamics.ss.params import SSAParameters
from populace_dynamics.starting_stock.assembly import LimitCount

__all__ = ["LEFT_OUT", "Projection", "copy_marriage", "run"]

START = 2024
#: An increase above this is a percentage that nobody divided by 100.
_LARGEST_INCREASE = 0.2
#: Announced increases go by tenths of a percent, 42 U.S.C. 415(i)(1)(D). One
#: below a tenth is a fraction that should have been a percentage.
_SMALLEST_PERCENT = 0.1
#: Two chances that add up to 1 can miss it by this much in floating point.
_CHANCES_ADD_UP = 1e-12

#: What the run leaves out. :func:`run` counts the people of the lines with
#: (c), and prints the counts with the list.
LEFT_OUT = """\
- Nobody claims a worker's, a spouse's or a child's benefit, gets a new
  disability award, marries, divorces, is born, arrives, leaves or moves.
- Earnings stay the same. The law works a benefit out again for each year in
  which somebody goes on earning, and the run doesn't.
- Everybody's birthday is in July, and a person's age in months is 12 times
  the age.
- The chances of death go by age, sex and disability benefits alone, and
  those of recovery by age and sex. Those of recovery are at the level of 2008
  and the same in every year.
- For a death in December the survivor's payment starts a month early, because
  the law pays from the month of the death. And the dead person's benefit for
  November, which is paid in December, isn't in that December's table.
- Nothing is rounded. By law a full benefit goes down to a multiple of 10
  cents after each increase, so do the amounts worked out from it, and a
  payment goes down to a whole dollar. There is no lump sum at a death. The
  earnings test isn't worked out: whoever works is paid in full, but amounts
  in the file that it had cut stay cut, and no full benefit is worked out from
  them.
- The family maximum isn't worked out. Where it had cut amounts in the file,
  they stay cut when somebody in the family dies, grows up or stops being
  paid. By law they would rise.
- Amounts from older source years may still be at those years' level (c).
  Whoever was first paid partway through the source year keeps too small an
  amount.
- The cuts for people with a public pension ended in January 2024
  (Pub. L. 118-273). Any that are in the file's amounts stay.
- Survivors who are waiting, partner_not_paid, no_full_benefit or no_link get
  no more than they had (c). The law pays some who wait: parents with a child
  in care, and disabled people from 50 on without a disability benefit of
  their own. Whoever waits even loses the dependent's amount at the worker's
  death, with a child in care, too.
- A new widow or widower takes the survivor's benefit in the first year, from
  60 on, in which it pays more than they have. With a disability benefit of
  their own that is from 50 on: the waiting period of disabled widows and
  widowers, five months, is taken to be over. By law, waiting for it up to full retirement
  age can pay more a month.
- With a child in care a widow or widower gets at least three quarters of the
  full benefit. The file doesn't name parents: the child is taken for the late
  partner's if the carer was paid as a dependent, or if the child is and only
  the couple have benefits of their own at home. Other survivors with a child
  in care, record unknown, get the full cut for age (c). When the care ends,
  the three quarters stay. By law the amount falls back until it's worked out
  again.
- By law the cut for age is worked out again at 62 and at full retirement age,
  without months with a child in care. Here it stays.
- Whoever was widowed before the run starts nothing at 60, even after losing a
  mother's or father's benefit.
- By law only the larger of two amounts on other people's records is paid.
  Whoever the file has paid as a survivor and as a dependent at once keeps
  both (c), until a death or another event ends one.
- Divorced people paid on a living former spouse's record keep that amount
  (c): nobody draws that death.
- The age and sex of a spouse who isn't linked are assumed, and the death is
  drawn for the partner alone. If that spouse has a row, it lives on then, and
  a recovery on it ends nothing for the partner. Nor does a death on it: the
  partner stays married, and a dependent's amount goes on.
- Every marriage is taken to have lasted the nine months that the law asks
  for.
- The file doesn't name parents. A child whose parent dies keeps the old
  amount, unless a recovery at home ends it. The law pays half as much again,
  and can pay several times as much where the family maximum had cut the
  amount. Children paid as dependents whose home lost somebody paid on their
  own record are counted (c).
- A recovery at home ends what a child gets as a dependent, unless somebody
  there has an own amount or lost a partner in the run. Without such a
  partner nothing shows that a parent died, and the child can lose an amount
  that the dead parent's record would go on paying.
- Only people with a disability benefit of their own can recover. An adult
  child who does can keep a dependent's amount too long: by law it ends with
  the disability. So does the survivor's amount of a disabled widow or widower
  under 60 without a child in care. Here it goes on if the file had it, and
  ends if it started in the run.
- A child's amount ends at 18, for pupils too. An own amount of somebody under
  18 doesn't end then (c).
- When a carer's child is gone or grown, only a child under 16 at home can
  take the place, not an older disabled one. Without one, a carer who is old
  enough for an adult's benefit keeps the whole amount. By law a cut for age
  can apply from then on.
- An own amount that ends is added whole to what a carer, or an adult of 60 or
  over, has on somebody else's record. By law a cut for age can apply to it.
  Only a survivor's benefit that started in the run is worked out again.
- When a disability benefit becomes a retirement benefit, a survivor's benefit
  beside it stays the same: the cut for age goes on falling only on the part
  above the own benefit. That is an assumption, because 402(q)(3) doesn't say
  what holds then. For a widow born in 1960 who starts at 65, with a full
  benefit of 2,000 beside 1,000 of her own, it gives 1,928.75 in all. A cut
  of the whole widow's benefit would give 1,857.50, and the strict words, with
  no cut at all, 2,000.
- Nothing ends the survivors' amounts of adult children, or of adults too
  young for an adult's benefit (c). Adults under 62 who are paid as
  dependents, without a child in care, go on being paid until the worker dies
  or a recovery ends the worker's benefit (c). So does whoever is paid beside
  a spouse who isn't.
- For people with two worker amounts nobody knows the full benefit (c).
- A link between two people who aren't both married was dropped (c)."""


class _Tables(Protocol):
    """What the run asks of ``YearlyTables``; increases are in percent."""

    def increase(self, year: int) -> float: ...

    def death_rate(self, year: int, age: int, sex: str) -> float: ...


class Projection(NamedTuple):
    """The yearly tables and what goes with them.

    ``tables`` has the table of each year from 2024 on. ``changes`` has, for
    each later year, a row for each amount that isn't last year's, raised.
    ``left_out`` counts what the run leaves out, by line and year: people,
    their weight, and their weighted dollars a month. It has the limits of the
    starting stock too, for 2024 and without dollars; one that can't be counted
    has no people and no weight. ``figures`` says where each yearly series
    comes from, and whether it is actual, announced, estimated, projected or
    invented.
    """

    tables: dict[int, pd.DataFrame]
    changes: dict[int, pd.DataFrame]
    left_out: pd.DataFrame
    figures: pd.DataFrame


def _increases(tables: _Tables, years: range) -> dict[int, float]:
    """The increases that these years' payments are the first to have."""
    percents = {y - 1: tables.increase(y - 1) for y in years}
    for year, percent in percents.items():
        if 0 < percent < _SMALLEST_PERCENT:
            raise ValueError(
                f"the increase of December {year} is {percent} percent, less "
                f"than {_SMALLEST_PERCENT}: is it a fraction?"
            )
    found = {year: percent / 100 for year, percent in percents.items()}
    for year, increase in found.items():
        if not 0 <= increase <= _LARGEST_INCREASE:
            raise ValueError(
                f"the increase of December {year} is outside 0 to "
                f"{_LARGEST_INCREASE:.0%}: {increase:.4%}"
            )
    return found


def _check_chances(tables: _Tables, years: range) -> None:
    for year in years:
        for sex in SEXES:
            for age in range(LAST_AGE + 1):
                chance = tables.death_rate(year, age, sex)
                if not 0 <= chance <= 1:
                    raise ValueError(
                        f"the chance of death for {year}, {age}, {sex} is "
                        f"outside 0 to 1: {chance}"
                    )


def _among_survivors(
    first: pd.DataFrame,
    tables: _Tables,
    di_rates: DIEntitlementRates,
    params: SSAParameters,
    years: range,
) -> dict[int, DIEntitlementRates]:
    """Each year's rates for the disability step, which gives no new award.

    The published chances of recovery count everybody who is entitled at the
    start of the year, whoever then dies included. The step asks only those
    who are still alive, so it gets recovery / (1 - death). Two chances that
    add up to more than 1 are refused. That goes for the ages and sexes in which
    ``first`` has disabled workers, until the year of full retirement age. For
    everybody else the chance is 0, because nobody gets a new award.
    """
    found = {}
    disabled = first[first["di_entitled"]]
    births = disabled["birth_year"].to_numpy()
    full_age = fra_attainment_year(births, params.fra_months)
    rows = (disabled["sex"] == SEXES[1]).to_numpy(dtype=np.int64)
    for year in years:
        recovery = np.zeros_like(di_rates.recovery_attained)
        cells = tuple(
            each[full_age > year] for each in (rows, year - 1 - births)
        )
        recovery[cells] = di_rates.recovery_attained[cells]
        death = disabled_chances(year, tables, di_rates)
        for sex, age in np.argwhere(
            (recovery > 0) & (recovery + death > 1 + _CHANCES_ADD_UP)
        ):
            raise ValueError(
                f"{year}, {SEXES[sex]}, {age}: a disabled worker's chances of "
                f"recovery, {recovery[sex, age]:.6g}, and of death, "
                f"{death[sex, age]:.6g}, add up to more than 1"
            )
        among = np.divide(
            recovery,
            1 - death,
            out=np.zeros_like(recovery),
            where=recovery > 0,
        )
        found[year] = replace(
            di_rates,
            incidence=np.zeros_like(di_rates.incidence),
            recovery_attained=np.minimum(among, 1.0),
        )
    return found


def _disability(
    frame: pd.DataFrame,
    context: PeriodContext,
    rng: np.random.Generator,
    *,
    rates: dict[int, DIEntitlementRates],
    fra_schedule: Callable[[int], int],
) -> pd.DataFrame:
    return apply_di_entitlement(
        frame,
        context,
        rng,
        rates=rates[context.year],
        fra_schedule=fra_schedule,
    )


def _check_deaths(
    death_step: Callable, tables: _Tables, di_rates: DIEntitlementRates
) -> None:
    """Refuse a deaths step with other figures bound than the run's."""
    bound = getattr(death_step, "keywords", {})
    for name, ours in (("tables", tables), ("rates", di_rates)):
        if bound.get(name, ours) is not ours:
            raise ValueError(
                f"the deaths step has other {name} than the run was given"
            )


def _open(
    first: pd.DataFrame,
    *,
    rates: DIEntitlementRates,
    params: SSAParameters,
    last: int,
    tables: _Tables,
    recovery: dict[int, DIEntitlementRates],
) -> pd.DataFrame:
    """The table of 2024, or a stop if a later year couldn't use it.

    ``recovery`` gets the rates of each year's disability step.
    """
    table = prepare_opening_di_state(
        first, rates=rates, fra_schedule=params.fra_months
    )
    table = copy_partners(table)
    check_table(table)
    # The law pays only the largest of the amounts on other people's records,
    # 42 U.S.C. 402(k)(2). ``pay`` ends an adult's and a carer's when the
    # partner dies, but not an adult child's.
    from_age = np.where(
        table["monthly_disability"] > 0,
        DISABLED_WIDOW_FROM,
        params.survivor_earliest_claim_age,
    )
    two = (
        (table["family_role"] == "adult_child")
        & (table["marital_status"] == "married")
        & (table["monthly_dependents"] > 0)
        & (last - table["birth_year"] >= from_age)
    )
    if two.any():
        raise ValueError(
            "a married adult child with a dependent's amount who is old "
            f"enough by {last} to have a survivor's benefit on top of it: "
            f"{two.sum()} row(s)"
        )
    years = range(START + 1, last + 1)
    recovery |= _among_survivors(table, tables, rates, params, years)
    return table


def _deaths(
    frame: pd.DataFrame,
    context: PeriodContext,
    rng: np.random.Generator,
    *,
    death_step: Callable,
    mark_deaths: Callable,
) -> pd.DataFrame:
    """The survivors; a linked spouse is gone exactly if marked as dead."""
    survivors = death_step(frame, context, rng)
    marked = mark_deaths(frame, survivors, context.year)
    if set(marked["person_id"]) != set(survivors["person_id"]):
        raise ValueError("the marks of deaths lost or added somebody")
    spouse = marked["spouse_person_id"]
    gone = spouse.notna() & ~spouse.isin(marked["person_id"])
    dead = marked["partner_died_year"].eq(context.year).fillna(False)
    wrong = int((gone != dead).sum())
    if wrong:
        raise ValueError(
            f"{context.year}: {wrong} spouse(s) are gone without a mark of "
            "their death, or marked as dead and still there"
        )
    return marked


def copy_marriage(
    frame: pd.DataFrame,
    context: PeriodContext,
    marital: MaritalStepResult,
    rng: np.random.Generator,
) -> pd.DataFrame:
    """The table with the columns that the marriage step decided.

    The loop hands the step's result on without putting it into the table.
    Each column keeps its type.
    """
    result = marital.sim_years
    if sorted(result["person_id"]) != sorted(frame["person_id"]) or not (
        result["year"].eq(context.year).all()
    ):
        raise ValueError(
            f"{context.year}: the marriage step's result needs one row for "
            "each person, for this year"
        )
    result = result.set_index("person_id").loc[frame["person_id"]]
    result = result.set_axis(frame.index)
    return frame.assign(**{name: result[name] for name in MARRIAGE})


def _same_earnings(
    frame: pd.DataFrame, context: PeriodContext, rng: np.random.Generator
) -> pd.DataFrame:
    return frame


def _close(
    frame: pd.DataFrame,
    context: PeriodContext,
    marital: MaritalStepResult,
    rng: np.random.Generator,
) -> pd.DataFrame:
    table = copy_partners(frame)
    check_table(table)
    return table


def _origins(tables: _Tables) -> pd.DataFrame:
    """Where the yearly figures come from, a row for each source."""
    if hasattr(tables, "sources"):
        rows = tables.sources()
    else:
        rows = [
            (series, "all years", "not given", "not given")
            for series in ("increase", "death_rate")
        ]
    return pd.DataFrame(
        rows, columns=["series", "years", "source", "standing"]
    )


def _limit_lines(limits: Mapping[str, LimitCount]) -> list[str]:
    """A line for each limit of the starting stock."""
    return [
        f"- {name}: "
        + (
            "can't be counted"
            if count.rows is None
            else f"{count.rows:,} people, weight {count.weight:,.2f}"
        )
        for name, count in limits.items()
    ]


def _add_limits(
    left_out: pd.DataFrame, limits: Mapping[str, LimitCount]
) -> pd.DataFrame:
    """The list with a row for each limit of the starting stock, for 2024."""
    clash = set(limits) & set(left_out["line"])
    if clash:
        raise ValueError(f"two counts of the same name: {sorted(clash)}")
    rows = [
        (name, START, count.rows, count.weight, None)
        for name, count in limits.items()
    ]
    kinds = {"people": "Int64", "weight": float, "dollars_a_month": float}
    left_out = left_out.astype(kinds)
    if not rows:
        return left_out
    added = pd.DataFrame(rows, columns=left_out.columns).astype(kinds)
    return pd.concat([left_out, added], ignore_index=True)


def _count(
    tables: dict[int, pd.DataFrame], links_dropped: int
) -> pd.DataFrame:
    """People, weight and weighted dollars a month for the lines with (c)."""
    rows, bereaved, last = [], set(), None
    for year, table in tables.items():
        if last is not None:
            gone = ~last["person_id"].isin(table["person_id"])
            paid = last["claim_state"] == "paid"
            bereaved |= set(last.loc[gone & paid, "household_id"])
        last = table
        age, role = table["age"], table["family_role"]
        own = table["monthly_retirement"] + table["monthly_disability"]
        survivors = table["monthly_survivors"]
        dependents = table["monthly_dependents"]
        every = table[AMOUNTS].sum(axis=1)
        disabled = table["reports_disability"] | table["di_entitled"]
        too_young = (age < 50) | ((age < 60) & ~disabled)
        lines = {
            "amounts from a source year before 2024": (
                (table["source_year"] < START) & (every > 0),
                every,
            ),
            **{
                f"survivors, {outcome}": (
                    table["survivor_outcome"] == outcome,
                    survivors,
                )
                for outcome in (
                    "waiting",
                    "partner_not_paid",
                    "no_full_benefit",
                    "no_link",
                )
            },
            "survivors with a child in care, record unknown": (
                table["partner_died_year"].notna()
                & (table["care_record"] == "unknown"),
                survivors,
            ),
            "paid as a survivor and as a dependent at once": (
                (survivors > 0) & (dependents > 0),
                survivors + dependents,
            ),
            "divorced, on a living former spouse's record": (
                (table["marital_status"] == "divorced") & (dependents > 0),
                dependents,
            ),
            "children whose home lost a paid worker": (
                role.isin(["child", "adult_child"])
                & (dependents > 0)
                & table["household_id"].isin(bereaved),
                dependents,
            ),
            "own amounts under 18": ((age < 18) & (own > 0), own),
            "survivors' amounts of adult children": (
                (role == "adult_child") & (survivors > 0),
                survivors,
            ),
            "survivors' amounts of adults too young": (
                (role == "adult") & (survivors > 0) & too_young,
                survivors,
            ),
            "dependents' amounts of adults under 62": (
                (role == "adult") & (dependents > 0) & (age < 62),
                dependents,
            ),
            "two worker amounts": (
                table["worker_type"] == "two_worker_amounts",
                own,
            ),
        }
        for line, (who, dollars) in lines.items():
            weight = table.loc[who, "weight"]
            total = (weight * dollars[who]).sum()
            rows.append((line, year, int(who.sum()), weight.sum(), total))
    rows.append(
        ("links dropped at the start", START, 2 * links_dropped, None, None)
    )
    names = ["line", "year", "people", "weight", "dollars_a_month"]
    counts = pd.DataFrame(rows, columns=names)
    return counts.sort_values(["line", "year"], ignore_index=True)


def _name(step: Callable) -> str:
    while isinstance(step, partial):
        step = step.func
    named = step if hasattr(step, "__qualname__") else type(step)
    return f"{named.__module__}.{named.__qualname__}"


def run(
    first: pd.DataFrame,
    *,
    tables: _Tables,
    death_step: Callable,
    mark_deaths: Callable,
    marriage_step: Callable,
    pay: Callable,
    new_widow: Callable,
    params: SSAParameters,
    di_rates: DIEntitlementRates,
    seed: int,
    last: int = 2027,
    partner_age_gap: int = 2,
    links_dropped: int = 0,
    stock_limits: Mapping[str, LimitCount] | None = None,
) -> Projection:
    """Run ``first``, the table of December 2024, to the year ``last``.

    ``tables`` gives the chances of death of 2025 to ``last`` and the
    increases of December 2024 to ``last`` - 1. Both are asked for and
    checked before the first year, and nothing else is.

    ``death_step`` comes with its figures bound by ``functools.partial``. If
    it has ``tables`` or ``rates``, they have to be the ``tables`` and
    ``di_rates`` given here, or the run stops at once. The other steps get
    their figures from this function: ``marriage_step`` the ``death_rate`` of
    ``tables`` and the ``partner_age_gap``, by which a husband who isn't
    linked is older; ``pay`` the increases as fractions, ``new_widow`` with
    ``params`` bound, and ``changes``, into which it writes the year's.

    ``seed`` picks the luck of the run. Each person has a stream of random
    numbers for each year and step, by rank of ``person_id`` in ``first``. So
    the order of rows changes nothing, but one more person moves the luck of
    everybody with a higher number. In an age and sex with disabled workers
    one more person moves the others' chances of death too, whatever the
    number.

    ``links_dropped`` is the number that ``first_table`` returned, and
    ``stock_limits`` the counts of the starting stock's limits.

    The run prints which function did each step, where its yearly figures come
    from, what it leaves out, and the starting stock's limits.
    """
    years = range(START + 1, last + 1)
    increases = _increases(tables, years)
    _check_chances(tables, years)
    _check_deaths(death_step, tables, di_rates)
    changes: dict[int, pd.DataFrame] = {}
    recovery: dict[int, DIEntitlementRates] = {}
    done = run_gate(
        first,
        PeriodModules(
            initialize=partial(
                _open,
                rates=di_rates,
                params=params,
                last=last,
                tables=tables,
                recovery=recovery,
            ),
            mortality=partial(
                _deaths, death_step=death_step, mark_deaths=mark_deaths
            ),
            aging=advance_age,
            marital_core=partial(
                marriage_step,
                death_rate=tables.death_rate,
                partner_age_gap=partner_age_gap,
            ),
            fertility=copy_marriage,
            disability=partial(
                _disability,
                rates=recovery,
                fra_schedule=params.fra_months,
            ),
            earnings=_same_earnings,
            claiming=partial(
                pay,
                increase=increases.__getitem__,
                new_widow=partial(new_widow, params=params),
                changes=changes,
            ),
            household_composition=_close,
        ),
        GateRunRequest(horizon=last, draw_index=seed, start_year=START),
    )
    yearly = dict(enumerate(done.projection.slices, start=START))
    for year in years:
        check_changes(
            yearly[year - 1], yearly[year], increases[year - 1], changes[year]
        )
    left_out = _count(yearly, links_dropped)
    origins = _origins(tables)
    limits = stock_limits or {}
    steps = (death_step, mark_deaths, marriage_step, pay, new_widow)
    print(
        "The steps:",
        *(f"- {_name(step)}" for step in steps),
        "The yearly figures, of which it reads increases and death rates:",
        *(
            f"- {name}, {when}: {source} ({standing})"
            for name, when, source, standing in origins.itertuples(index=False)
        ),
        "What the run leaves out:",
        LEFT_OUT,
        "The lines with (c), with weighted dollars a month:",
        left_out.to_string(index=False, float_format="{:,.2f}".format),
        "The starting stock's limits, for 2024:",
        *(_limit_lines(limits) or ["- none were given"]),
        sep="\n",
    )
    return Projection(yearly, changes, _add_limits(left_out, limits), origins)
