"""The model's yearly loop on invented people.

INVENTED DATA. ``run_gate`` runs the loop of the open population from 2025 to
2034: deaths, ageing, marriage, births, disability, pay, claims and homes, in
this order. Deaths, ageing, births, disability and claims are the model's own
functions with made-up rates. Marriage, pay and homes have stand-ins here,
because the model's own need estimates from survey records. Two of them also
do what the model has no step for yet: its marriage step doesn't say who
marries whom, and its household step gives a home's size but no number.

The hand-written families go through the same functions, with chances of 0 or
1, and for births with numbers that make them certain or impossible. Their
marriages, pay and homes come from the script, which is their book.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import partial
from types import SimpleNamespace

import numpy as np
import pandas as pd
from joined_run_invented.book import Lives, need
from joined_run_invented.dates import known
from joined_run_invented.opening import (
    CLAIM_AGES,
    START,
    Opening,
    made_up_pay,
    share,
)

from populace_dynamics.engine.di_entitlement import (
    apply_di_aware_mortality,
    apply_di_entitlement,
    prepare_opening_di_state,
)
from populace_dynamics.engine.di_entitlement_rates import (
    SINGLE_YEAR_AGE_BANDS,
    DIEntitlementRates,
    DIEntitlementSpec,
)
from populace_dynamics.engine.loop import (
    MaritalStepResult,
    PeriodContext,
    PeriodModules,
)
from populace_dynamics.engine.rng import ProjectionModule
from populace_dynamics.engine.steps import (
    ClaimingSchedule,
    advance_age,
    apply_claiming,
    apply_earnings,
)
from populace_dynamics.models.family_transitions.components.fertility import (
    FERTILITY_AGE_HI,
    FERTILITY_AGE_LO,
)
from populace_dynamics.open_population.conventions import (
    LIVE_FERTILITY_STREAM_TAG,
    ConventionSource,
    ConventionStatus,
)
from populace_dynamics.open_population.gates import GateRunRequest, run_gate
from populace_dynamics.open_population.harness import OpenPopulationResult
from populace_dynamics.open_population.live_fertility import (
    BirthDecadeRule,
    LiveRosterFertility,
)
from populace_dynamics.open_population.newborn import (
    SexRatioPin,
    append_newborn_packet,
)

LAST = 2034
SOURCE = ConventionSource("made up here", ConventionStatus.INVENTED)
#: The loop turns a disability benefit into a retirement benefit in the year
#: of turning 70. The book doesn't take that over: a law sets the month.
FULL_AGE_MONTHS = 840
#: Draws that make a chance between 0 and 0.999 certain or impossible.
ALWAYS, NEVER = 0.0, 0.999


@dataclass(frozen=True)
class Rates:
    """The made-up chances of a year, and the made-up growth of pay."""

    #: 0.0002 at birth, 8 percent more with every year of age.
    death: float = 0.0002
    death_growth: float = 1.08
    disabled_die_times: float = 3.0
    #: For a couple, and for each single person who can marry.
    divorce: float = 0.04
    pairing: float = 0.08
    #: At 20 to 40 with fewer than three children, and otherwise.
    birth: float = 0.10
    other_birth: float = 0.001
    boys: float = 0.5
    #: At start ages 25 to 60. Nobody recovers.
    award: float = 0.015
    pay_growth: float = 0.04


class Script:
    """What the hand-written families do, by person and year.

    A child that is born in the loop has the loop's number. The script knows
    it by its mother and its year of birth.
    """

    def __init__(self, book: Lives):
        self.book = book
        people = book.people.itertuples(index=False)
        self.people = {int(row.person_id): row for row in people}
        self.children = {
            (int(row.parent_person_id), row.birth_month // 12): number
            for number, row in self.people.items()
            if row.birth_month // 12 > START
        }
        keys = ["person_id", "year"]
        self.pay = book.careers.set_index(keys)["earnings"].to_dict()
        self.homes = book.homes.set_index(keys)["household_id"].to_dict()
        self.marriages = [
            row
            for row in book.marriages.itertuples(index=False)
            if row.person_id < row.spouse_person_id
        ]

    def name(self, number: int, mother: object, born: int) -> int | None:
        """The person's number in the script, or None for anybody else."""
        if number in self.people:
            return int(number)
        return self.children.get((known(mother), int(born)))

    def names(self, frame: pd.DataFrame) -> list[int | None]:
        cells = ("person_id", "parent_person_id", "birth_year")
        rows = zip(*(frame[cell] for cell in cells), strict=True)
        return [self.name(*row) for row in rows]

    def happens(self, name: int, what: str, year: int) -> bool:
        """Whether the script has this event of the person in this year."""
        when = known(getattr(self.people[name], what))
        return when is not None and when // 12 == year


def death_chance(
    frame: pd.DataFrame,
    context: PeriodContext,
    *,
    script: Script,
    rates: Rates,
) -> np.ndarray:
    """The chance at the age of last December, before any disability."""
    age = context.year - 1 - frame["birth_year"].to_numpy(dtype=float)
    chance = np.minimum(rates.death * rates.death_growth**age, 1.0)
    for row, name in enumerate(script.names(frame)):
        if name is not None:
            chance[row] = script.happens(name, "death_month", context.year)
    return chance


def disability_rates(rates: Rates, award: np.ndarray) -> DIEntitlementRates:
    """The model's rate tables, by sex and single year of age.

    The death step multiplies everybody's chance by the ratio of the two
    death tables for the disabled, so only that ratio counts.
    """
    shape = (2, len(SINGLE_YEAR_AGE_BANDS))
    base = 0.25 / rates.disabled_die_times
    return DIEntitlementRates(
        spec=DIEntitlementSpec(non_di_mortality="population_total"),
        incidence=np.broadcast_to(award, shape),
        recovery_attained=np.zeros(shape),
        death_attained=np.full(shape, 0.25),
        population_reference_death=np.full(shape, base),
        recovery_select=None,
        death_select=None,
        recovery_level_factor=1.0,
        death_level_factor=1.0,
    )


def award_chances(rates: Rates) -> np.ndarray:
    """By age at the start of the year: awards come at 26 to 61."""
    ages = np.arange(len(SINGLE_YEAR_AGE_BANDS))
    return np.where((ages >= 25) & (ages <= 60), rates.award, 0.0)


def awards(
    frame: pd.DataFrame,
    context: PeriodContext,
    rng: np.random.Generator,
    *,
    script: Script,
    rates: Rates,
) -> pd.DataFrame:
    """``apply_di_entitlement`` for three groups, each with its chances.

    The function takes chances by age and sex, not by person. So the script's
    people whose award comes this year get a table of ones and its others a
    table of zeros. Everybody's draw is their own, so the split changes none.
    """
    names = script.names(frame)
    due = [
        None if n is None else script.happens(n, "award_month", context.year)
        for n in names
    ]
    parts = []
    for group, chances in (
        (None, award_chances(rates)),
        (True, np.ones(1)),
        (False, np.zeros(1)),
    ):
        rows = [value is group for value in due]
        if any(rows):
            part = apply_di_entitlement(
                frame[rows],
                context,
                rng,
                rates=disability_rates(rates, chances),
                fra_schedule=lambda year: FULL_AGE_MONTHS,
            )
            parts.append(part)
    return pd.concat(parts).loc[frame.index]


class StandInMarriage:
    """Stand-in for the model's marriage step.

    A partner's death ends a marriage. Then come the divorces, and then the
    weddings of people whose marriage hasn't changed this year. Those who can
    marry stand in line by year of birth and number, and each takes the next
    one who isn't a parent, child, sibling or former partner.

    ``former`` holds the couples of the past. One object serves one run.
    """

    def __init__(self, seed: int, script: Script, rates: Rates, former):
        self.seed, self.script, self.rates = seed, script, rates
        self.former = {tuple(sorted(pair)) for pair in former}

    def __call__(
        self,
        frame: pd.DataFrame,
        context: PeriodContext,
        rng: np.random.Generator,
    ) -> MaritalStepResult:
        rows = frame.sort_values("person_id")
        people = [int(number) for number in rows["person_id"]]
        given = [known(s) for s in rows["spouse_person_id"]]
        partner = dict(zip(people, given, strict=True))
        status = {
            person: "never_married" if pd.isna(state) else state
            for person, state in zip(
                people, rows["marital_status"], strict=True
            )
        }
        events = []

        def change(what: str, one: int, other: int) -> None:
            for person, spouse in ((one, other), (other, one)):
                if person in partner:
                    wedding = what == "married"
                    partner[person] = spouse if wedding else None
                    status[person] = what
            events.append((context.year, what, one, other))

        for person in people:
            if partner[person] is not None and partner[person] not in partner:
                change("widowed", person, partner[person])
        for what, one, other in self.changes_in_the_script(context.year):
            both = one in partner and other in partner
            need(both, f"{one} and {other} {what} in {context.year}: not here")
            change(what, one, other)
        names = self.script.names(rows)
        drawn = [p for p, n in zip(people, names, strict=True) if n is None]
        for one in drawn:
            other = partner[one]
            if other is not None and one < other:
                chance = self.share("divorce chance", context.year, one, other)
                if chance < self.rates.divorce:
                    change("divorced", one, other)
        changed = {person for event in events for person in event[2:]}
        free = [p for p in drawn if partner[p] is None and p not in changed]
        for one, other in self.weddings(rows, free, context.year):
            change("married", one, other)
            self.former.add((one, other))
        order = [int(number) for number in frame["person_id"]]
        state = pd.DataFrame(
            {
                "person_id": np.array(order, dtype="int64"),
                "year": context.year,
                "marital_status": [status[person] for person in order],
                "spouse_person_id": pd.array(
                    [partner[person] for person in order], dtype="Int64"
                ),
            }
        )
        names = ["year", "event", "person_id", "spouse_person_id"]
        return MaritalStepResult(
            sim_years=state,
            births=pd.DataFrame(),
            panel=pd.DataFrame(events, columns=names),
        )

    def share(self, kind: str, year: int, *people: int) -> float:
        return share(self.seed, kind, *people, year=year)

    def changes_in_the_script(self, year: int):
        """Divorces first, so that somebody can marry again in that year."""
        for row in self.script.marriages:
            end = known(row.end_month)
            if row.ended == "divorce" and end // 12 == year:
                yield "divorced", int(row.person_id), int(row.spouse_person_id)
        for row in self.script.marriages:
            if row.start_month // 12 == year:
                yield "married", int(row.person_id), int(row.spouse_person_id)

    def weddings(self, rows: pd.DataFrame, free: list[int], year: int):
        """The year's new couples, the lower number first.

        Left out are the disabled and everybody with a child under 18: that
        keeps stepchildren rare, whom ``price`` can't pay as the law does.
        """
        rows = rows.set_index("person_id")
        born = rows["birth_year"].to_dict()
        both = ["parent_person_id", "second_parent_person_id"]
        parents = {
            person: {known(one), known(other)} - {None}
            for person, one, other in rows[both].itertuples()
        }
        busy = {
            parent
            for child, pair in parents.items()
            if year - born[child] < 18
            for parent in pair
        }
        busy |= set(rows.index[rows["di_award_year"].notna()])
        line = [
            person
            for person in sorted(free, key=lambda p: (born[p], p))
            if person not in busy
            and 19 <= year - born[person] <= 59
            and self.share("pairing chance", year, person) < self.rates.pairing
        ]
        found = []
        while line:
            one = line.pop(0)
            for other in line:
                near = (
                    one in parents[other]
                    or other in parents[one]
                    or parents[one] & parents[other]
                    or tuple(sorted((one, other))) in self.former
                )
                if not near:
                    line.remove(other)
                    found.append(tuple(sorted((one, other))))
                    break
        return found


def fertility(rates: Rates) -> LiveRosterFertility:
    """The model's births on the live roster, with a made-up table."""
    table = {
        (age, children, decade): (
            rates.birth
            if 20 <= age <= 40 and children < 3
            else rates.other_birth
        )
        for age in range(FERTILITY_AGE_LO, FERTILITY_AGE_HI + 1)
        for children in range(4)
        for decade in range(1970, 2030, 10)
    }
    ratio = SexRatioPin(rates.boys, SOURCE)
    return LiveRosterFertility(
        SimpleNamespace(fertility=table),
        BirthDecadeRule("refuse", SOURCE),
        partial(append_newborn_packet, sex_ratio=ratio),
    )


def birth_draws(
    women: np.ndarray, context: PeriodContext, *, able: set, due: set
) -> list[float]:
    """Each woman's draw, to compare with her chance of a birth.

    ``able`` are the drawn women with a partner. Each gets the number that
    ``LiveRosterFertility`` would draw for her by itself. ``due`` are the
    script's mothers of this year. Nobody else can have a child.
    """
    found = []
    for woman in women.tolist():
        if woman in due:
            found.append(ALWAYS)
        elif woman in able:
            stream = context.rng_registry.tagged_child_generator(
                context.period_index,
                ProjectionModule.FERTILITY,
                LIVE_FERTILITY_STREAM_TAG,
                context.person_ordinals[woman],
            )
            found.append(stream.random())
        else:
            found.append(NEVER)
    return found


def link_then_births(
    frame: pd.DataFrame,
    context: PeriodContext,
    marital: MaritalStepResult,
    rng: np.random.Generator,
    *,
    live: LiveRosterFertility,
    script: Script,
) -> pd.DataFrame:
    """Writes this year's partners to the roster, then lets births happen.

    Only a drawn woman with a partner can have a child, so that every newborn
    has two parents. That is a made-up rule.
    """
    state = marital.sim_years.set_index("person_id").loc[frame["person_id"]]
    frame = frame.assign(
        spouse_person_id=state["spouse_person_id"].array,
        marital_status=state["marital_status"].to_numpy(dtype=object),
    )
    names = script.names(frame)
    paired = frame["spouse_person_id"].notna()
    rows = zip(frame["person_id"], names, paired, strict=True)
    able = {int(p) for p, name, two in rows if name is None and two}
    due = {m for m, year in script.children if year == context.year}
    need(due <= set(frame["person_id"]), f"no mother here among {due}")
    draws = partial(birth_draws, able=able, due=due)
    return replace(live, draws=draws)(frame, context, marital, rng)


class StandInPay:
    """Stand-in for the model's estimated earnings process.

    Pay starts in the year of turning 22, then grows at one rate until the
    year of an award or a claim. The model's ``apply_earnings`` calls this
    for one person at a time.
    """

    def __init__(self, seed: int, script: Script, rates: Rates):
        self.seed, self.script, self.rates = seed, script, rates

    def generate(
        self, frame: pd.DataFrame, year: int, rng: np.random.Generator
    ) -> np.ndarray:
        need(len(frame) == 1, "pay is worked out for one person at a time")
        return np.array([self.pay(frame.iloc[0], year)])

    def pay(self, row: pd.Series, year: int) -> float:
        age = year - int(row["birth_year"])
        if age < 22:
            return 0.0
        name = self.script.name(
            row["person_id"], row["parent_person_id"], row["birth_year"]
        )
        if name is not None:
            return self.script.pay[name, year]
        plan = known(row["claim_age"])
        if known(row["di_award_year"]) or (plan is not None and age >= plan):
            return 0.0
        if age == 22:
            return made_up_pay(self.seed, row["person_id"], year)
        return float(round(row["earnings"] * (1 + self.rates.pay_growth)))


class StandInHome:
    """Stand-in for the model's household step.

    At a wedding the person with the higher number moves in with the other.
    At a divorce that person moves out, to a home with a new number. Children
    under 18 live with their first living parent. One object serves one run.
    """

    def __init__(self, script: Script):
        self.script, self.highest = script, 0

    def __call__(
        self,
        frame: pd.DataFrame,
        context: PeriodContext,
        marital: MaritalStepResult,
        rng: np.random.Generator,
    ) -> pd.DataFrame:
        rows = frame.sort_values("person_id")
        people = [int(number) for number in rows["person_id"]]
        homes = [int(number) for number in rows["household_id"]]
        home = dict(zip(people, homes, strict=True))
        self.highest = max([self.highest, *homes])
        names = dict(zip(people, self.script.names(rows), strict=True))
        events = marital.panel.sort_values(["person_id", "spouse_person_id"])
        for event in events.itertuples(index=False):
            one, other = event.person_id, event.spouse_person_id
            if names.get(one) is not None:
                continue
            if event.event == "divorced":
                self.highest += 1
                home[other] = self.highest
            elif event.event == "married":
                home[other] = home[one]
        for person, name in names.items():
            if name is not None:
                home[person] = self.script.homes[name, context.year]
        both = ["parent_person_id", "second_parent_person_id"]
        for person, born, *parents in rows[
            ["person_id", "birth_year", *both]
        ].itertuples(index=False):
            there = [p for p in map(known, parents) if p in home]
            young = context.year - born < 18
            if young and there and names[person] is None:
                home[person] = home[there[0]]
        return frame.assign(
            household_id=np.array(
                [home[int(number)] for number in frame["person_id"]],
                dtype="int64",
            )
        )


def modules(
    seed: int, script: Script, rates: Rates, former, death_log: dict
) -> PeriodModules:
    """The eight steps of the loop, and what comes before the first one."""
    tables = disability_rates(rates, award_chances(rates))
    chances = {(sex, START): CLAIM_AGES for sex in ("female", "male")}
    return PeriodModules(
        initialize=partial(
            prepare_opening_di_state,
            rates=tables,
            fra_schedule=lambda year: FULL_AGE_MONTHS,
        ),
        mortality=partial(
            apply_di_aware_mortality,
            population_model=partial(death_chance, script=script, rates=rates),
            rates=tables,
            death_log=death_log,
            population_age_bands=SINGLE_YEAR_AGE_BANDS,
        ),
        aging=advance_age,
        marital_core=StandInMarriage(seed, script, rates, former),
        fertility=partial(
            link_then_births, live=fertility(rates), script=script
        ),
        disability=partial(awards, script=script, rates=rates),
        earnings=partial(
            apply_earnings, model=StandInPay(seed, script, rates)
        ),
        claiming=partial(apply_claiming, schedule=ClaimingSchedule(chances)),
        household_composition=StandInHome(script),
    )


@dataclass(frozen=True)
class LoopRun:
    """Each December's roster, the deaths by year, and the gate's account."""

    slices: tuple[pd.DataFrame, ...]
    death_log: dict[int, pd.DataFrame]
    result: OpenPopulationResult


def run_loop(
    start: Opening,
    seed: int,
    script: Lives,
    rates: Rates | None = None,
    last: int = LAST,
    steps: Callable[..., PeriodModules] | None = None,
) -> LoopRun:
    """Runs the model's loop to December of ``last``.

    The seed also picks the loop's own random streams. They belong to a step,
    a year and a person's place among all numbers at the start, so one family
    more or less changes the luck of others.
    """
    marriages, log = start.book.marriages, {}
    pairs = marriages[["person_id", "spouse_person_id"]]
    former = [tuple(pair) for pair in pairs.itertuples(index=False)]
    result = run_gate(
        start.first,
        (steps or modules)(
            seed, Script(script), rates or Rates(), former, log
        ),
        GateRunRequest(horizon=last, draw_index=seed, start_year=START),
    )
    return LoopRun(result.projection.slices, log, result)


def couples(frame: pd.DataFrame) -> set[tuple[int, int]]:
    """The couples of a roster; each partner has to name the other."""
    linked = frame.set_index("person_id")["spouse_person_id"].dropna()
    link = {int(one): int(other) for one, other in linked.items()}
    one_sided = [i for i, spouse in link.items() if link.get(spouse) != i]
    need(not one_sided, f"a partner who doesn't name {one_sided}")
    return {(one, other) for one, other in link.items() if one < other}


def by_year(run: LoopRun, leave_out: Script | None = None) -> pd.DataFrame:
    """How many people each event of a year has, and how many there are.

    Weddings and divorces count couples. Births, deaths, awards and claims
    count people; an award counts whether or not it pays. A claim of somebody
    with an award doesn't count, because it has no effect. Everybody is made
    up, so a program that prints this table says that above it.
    """
    found = []
    for before, now in zip(run.slices, run.slices[1:], strict=False):
        year = int(now["year"].iloc[0])
        if leave_out is not None:
            before, now = (
                part[[name is None for name in leave_out.names(part)]]
                for part in (before, now)
            )
        # The column's type changes with the first newborn.
        was, here = (
            part.set_index(part["person_id"].astype("int64"))
            for part in (before, now)
        )
        gone = set(run.death_log[year]["person_id"]) & set(was.index)
        old, new = couples(before), couples(now)
        ended = [pair for pair in old - new if not gone & set(pair)]
        stay = here.index.intersection(was.index)
        pay, last_pay = here["earnings"][stay], was["earnings"][stay]
        able = here["di_award_year"].isna()
        moved = here["household_id"][stay] != was["household_id"][stay]
        found.append(
            {
                "year": year,
                "people": len(now),
                "births": len(here.index.difference(was.index)),
                "deaths": len(gone),
                "weddings": len(new - old),
                "divorces": len(ended),
                "awards": int((here["di_award_year"] == year).sum()),
                "claims": int(((here["claim_year"] == year) & able).sum()),
                "first pay": int(((pay > 0) & (last_pay == 0)).sum()),
                "higher pay": int(((pay > last_pay) & (last_pay > 0)).sum()),
                "moves": int(moved.sum()),
            }
        )
    return pd.DataFrame(found).set_index("year")


def balances(run: LoopRun) -> None:
    """Nobody comes or goes without a birth or a death.

    ``run_gate`` balances every year by itself: it stops when a step loses or
    adds somebody who has no birth or death. It takes whoever the death step
    leaves out for dead, so here the gone are compared with the death log.
    """
    declared = {"death": {}, "birth": {}}
    for event in run.result.events:
        years = declared[event.kind.value]
        years.setdefault(event.year, set()).add(int(event.person_id))
    years = [int(frame["year"].iloc[0]) for frame in run.slices]
    assert years == list(range(START, run.result.horizon + 1)), "a lost year"
    assert len(run.result.accounting.periods) == len(years) - 1, "a balance"
    for before, now in zip(run.slices, run.slices[1:], strict=False):
        year = int(now["year"].iloc[0])
        was, here = set(before["person_id"]), set(now["person_id"])
        dead = set(run.death_log[year]["person_id"])
        assert was - here == dead, f"{year}: {was - here} left, {dead} died"
        assert dead == declared["death"].get(year, set()), f"{year}: deaths"
        assert here - was == declared["birth"].get(year, set()), "births"
        for child in now[~now["person_id"].isin(was)].itertuples():
            pair = {child.parent_person_id, child.second_parent_person_id}
            both = len(pair) == 2 and pair <= here
            assert both, f"{year}: a newborn of {pair}, not both there"


def lives_together(run: LoopRun) -> None:
    """Partners name each other and share a home; so do child and parent.

    A child under 18 lives with the first of its parents who is alive.
    """
    for frame in run.slices:
        year = int(frame["year"].iloc[0])
        rows = {int(row.person_id): row for row in frame.itertuples()}
        for person, row in rows.items():
            spouse = known(row.spouse_person_id)
            linked = row.marital_status == "married"
            assert linked == (spouse is not None), f"{year}: {person}'s status"
            if spouse is not None:
                other = rows.get(spouse)
                back = other and known(other.spouse_person_id) == person
                assert back, f"{year}: {spouse} doesn't name {person}"
                same = other.household_id == row.household_id
                assert same, f"{year}: {person} and {spouse} live apart"
            pair = known(row.parent_person_id), known(
                row.second_parent_person_id
            )
            there = [rows[parent] for parent in pair if parent in rows]
            if year - row.birth_year < 18 and there:
                same = there[0].household_id == row.household_id
                assert same, f"{year}: {person} lives without a parent"


def every_step_acts(run: LoopRun, script: Lives) -> pd.DataFrame:
    """Every step has changed a drawn person; returns the counts by year."""
    counts = by_year(run, leave_out=Script(script))
    idle = [what for what in counts if counts[what].sum() == 0]
    assert not idle, f"no drawn person had any of: {', '.join(idle)}"
    for before, now in zip(run.slices, run.slices[1:], strict=False):
        ages = now.set_index("person_id")["age"]
        older = ages - before.set_index("person_id")["age"]
        assert older.dropna().eq(1).all(), "somebody didn't get a year older"
    return counts
