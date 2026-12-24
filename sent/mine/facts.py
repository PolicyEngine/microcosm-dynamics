"""What the README says of the yearly loop, worked out again by other code.

For each seed this takes every December's roster, calls the model's functions
on last December's by itself, with tables typed here from the README's words,
and compares people, ages, births, awards, claims and pay. Then it counts.
"""
import sys, time, warnings
from collections import Counter
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pandas as pd
from joined_run_invented import families, history as back, opening, steps

from populace_dynamics.engine import steps as model
from populace_dynamics.engine.di_entitlement import apply_di_aware_mortality, apply_di_entitlement
from populace_dynamics.engine.di_entitlement_rates import SINGLE_YEAR_AGE_BANDS, DIEntitlementRates, DIEntitlementSpec
from populace_dynamics.engine.loop import PeriodContext
from populace_dynamics.engine.rng import ProjectionModule, ProjectionRNGRegistry
from populace_dynamics.open_population.conventions import NEWBORN_SEX_STREAM_TAG, ConventionSource, ConventionStatus
from populace_dynamics.open_population.live_fertility import BirthDecadeRule, LiveRosterFertility

warnings.simplefilter("ignore")
SEEDS = range(1, int(sys.argv[1]) + 1) if len(sys.argv) > 1 else range(1, 21)
HOMES = int(sys.argv[2]) if len(sys.argv) > 2 else opening.HOUSEHOLDS
AGES = 121
awards = np.zeros((2, AGES))
awards[:, 25:61] = 0.015
MINE = DIEntitlementRates(
    spec=DIEntitlementSpec(non_di_mortality="population_total"), incidence=awards, recovery_attained=np.zeros((2, AGES)),
    death_attained=np.full((2, AGES), 0.3), population_reference_death=np.full((2, AGES), 0.1), recovery_select=None, death_select=None,
    recovery_level_factor=1.0, death_level_factor=1.0)
CHANCES = {62: 0.30, 63: 0.10, 64: 0.10, 65: 0.10, 66: 0.10, 67: 0.20, 68: 0.03, 69: 0.02, 70: 0.05}
BIRTHS = {(a, k, d): 0.10 if 20 <= a <= 40 and k < 3 else 0.001 for a in range(15, 50) for k in range(4) for d in range(1970, 2020, 10)}
SOURCE = ConventionSource("typed from the README", ConventionStatus.INVENTED)
OWN_BIRTHS = LiveRosterFertility(SimpleNamespace(fertility=BIRTHS), BirthDecadeRule("refuse", SOURCE), lambda *given: None)

script = opening.ten_families()
hand = set(int(p) for p in script.people["person_id"])
odd, seen = Counter(), Counter()
first_odd = {}


def drawn(frame):
    born_to_hand = frame["parent_person_id"].isin(hand).fillna(False).astype(bool)
    return frame[~frame["person_id"].isin(hand) & ~born_to_hand].copy()


def wrong(what, detail):
    odd[what] += 1
    first_odd.setdefault(what, detail)


def same(what, one, other, where):
    for person in one.index:
        a, b = one[person], other[person]
        a, b = None if pd.isna(a) else a, None if pd.isna(b) else b
        seen[f"compared: {what}"] += 1
        if a != b:
            wrong(what, (*where, person, a, b))


def pairs(frame):
    links = frame.dropna(subset=["spouse_person_id"])
    return {tuple(sorted((int(a), int(b)))) for a, b in zip(links["person_id"], links["spouse_person_id"])}


clock = time.time()
for seed in SEEDS:
    tables, start = opening.drawn_opening(seed, script, HOMES)
    run = steps.run_loop(start, seed, script)
    slices = run.slices
    ordinals = {int(p): n for n, p in enumerate(sorted(int(p) for p in slices[0]["person_id"]))}
    streams = ProjectionRNGRegistry(seed, len(slices) - 1)
    plans_at_start = set(start.first.loc[start.first["claim_age"].notna(), "person_id"])
    for number, (before, now) in enumerate(zip(slices, slices[1:]), 1):
        year = 2024 + number
        context = PeriodContext(number, year, seed, {}, streams, dict(ordinals))
        was, here = drawn(before), drawn(now)
        rows = here.set_index("person_id")
        # Deaths, with the chance at the age of last December.
        log = {}
        left = apply_di_aware_mortality(
            was, context, None, population_model=lambda f, c: 0.0002 * 1.08 ** f["age"].to_numpy(dtype=float), rates=MINE,
            death_log=log, population_age_bands=SINGLE_YEAR_AGE_BANDS)
        alive = set(left["person_id"])
        seen["compared: deaths"] += len(was)
        if alive != set(rows.index) & set(was["person_id"]):
            wrong("deaths", (seed, year))
        seen["deaths of the disabled"] += int(log[year]["di_entitled"].sum())
        seen["deaths of the once disabled, now 70 or over"] += int(log[year]["di_origin_converted"].sum())
        left = left.assign(age=left["age"].astype("int64") + 1, year=year)
        same("ages", left.set_index("person_id")["age"], rows["age"], (seed, year))
        # Births: the model's own mark keeps women without a partner out.
        partner = rows["spouse_person_id"].reindex(left["person_id"])
        roster = left.assign(out_of_domain_fertility=partner.isna().to_numpy(dtype=bool))
        born = here[~here["person_id"].isin(was["person_id"])]
        mothers = OWN_BIRTHS.generate_events(roster, context)[1]["parent_person_id"].tolist()
        seen["compared: births"] += len(roster)
        if sorted(born["parent_person_id"].tolist()) != sorted(mothers):
            wrong("births", (seed, year, sorted(born["parent_person_id"]), mothers))
        kids = left.set_index("person_id")["parity"]
        for child in born.itertuples():
            mother, other = int(child.parent_person_id), int(child.second_parent_person_id)
            draw = streams.tagged_child_generator(number, ProjectionModule.FERTILITY, NEWBORN_SEX_STREAM_TAG, ordinals[mother]).random()
            if child.sex != ("male" if draw < 0.5 else "female"):
                wrong("sex of a newborn", (seed, year, mother))
            age = year - rows.at[mother, "birth_year"]
            seen["births"] += 1
            seen["births at 20 to 40"] += 20 <= age <= 40
            seen["births with a second mother"] += rows.at[other, "sex"] == "female"
            seen["boys"] += child.sex == "male"
        women = left[left["sex"].eq("female") & left["age"].between(20, 40)]
        women = women[women["person_id"].map(rows["spouse_person_id"]).notna() & women["parity"].lt(3)]
        seen["years of women with 10 percent"] += len(women)
        # Awards, in one call for all; a change of kind at 70.
        after = apply_di_entitlement(left, context, None, rates=MINE, fra_schedule=lambda born: 840)
        mine = after.set_index("person_id")
        same("year of award", mine["di_award_year"], rows["di_award_year"], (seed, year))
        same("year of the change at 70", mine["di_conversion_year"], rows["di_conversion_year"], (seed, year))
        turned = mine[mine["di_conversion_year"] == year]
        seen["changes at 70"] += len(turned)
        if len(turned) and set(year - turned["birth_year"]) != {70}:
            wrong("change at 70", (seed, year))
        # Claims: one plan for life, drawn at 50 or later.
        schedule = model.ClaimingSchedule({(s, 2024): CHANCES for s in ("female", "male")})
        claims = model.apply_claiming(after, context, None, schedule=schedule).set_index("person_id")
        for cell in ("claim_age", "claimed", "claim_year"):
            same(cell, claims[cell], rows[cell], (seed, year))
        new = rows[(rows["claim_year"] == year) & rows["di_award_year"].isna()]
        seen["claims"] += len(new)
        seen["claims planned before the loop"] += len(plans_at_start & set(new.index))
        fresh = rows[rows["claim_age"].notna() & rows.index.isin(set(was.loc[was["claim_age"].isna(), "person_id"]))]
        seen["plans drawn by the loop"] += len(fresh)
        seen["plans drawn by the loop at 50 to 61"] += int((year - fresh["birth_year"]).between(50, 61).sum())
        seen["plans drawn by the loop for 62"] += int(fresh["claim_age"].eq(62).sum())
        # Pay, by the README's sentences.
        old = was.set_index("person_id")
        for person, row in rows.iterrows():
            age, pay = year - row["birth_year"], row["earnings"]
            plan = old["claim_age"].get(person)
            seen["compared: pay"] += 1
            if age < 22 or not pd.isna(row["di_award_year"]) or not (plan is None or pd.isna(plan)) and age >= plan:
                fits = pay == 0
            elif age == 22:
                fits = 0.2 <= round(pay / families.wage_index(year), 3) <= 1.4
            else:
                fits = pay == round(old.at[person, "earnings"] * 1.04)
            if not fits:
                wrong("pay", (seed, year, person, age, pay))
        # Weddings and divorces.
        couples, together = pairs(was), pairs(here)
        for one, other in together - couples:
            seen["weddings"] += 1
            seen["weddings of two women or two men"] += rows.at[one, "sex"] == rows.at[other, "sex"]
            seen["weddings within one home"] += old.at[one, "household_id"] == old.at[other, "household_id"]
            if rows.at[one, "household_id"] != old.at[one, "household_id"]:
                wrong("home after a wedding", (seed, year, one, other))
        lasting = [p for p in couples if set(p) <= set(rows.index)]
        seen["years of couples"] += len(lasting)
        seen["divorces"] += len([p for p in lasting if p not in together])
        for person in sorted(set(int(p) for p in now["person_id"]) - ordinals.keys()):
            ordinals[person] = len(ordinals)
    raw = pd.DataFrame(tables["person"])
    single = raw["A_SPOUSE"].eq(0) & raw["age"].ge(18)
    seen["grown singles"] += int(single.sum())
    seen["counted as divorced"] += int((single & ~raw["A_MARITL"].isin([4, 7])).sum())
    seen["counted as divorced, with code 3 or 6"] += int((single & raw["A_MARITL"].isin([3, 6])).sum())
    people = start.book.people.set_index("person_id")
    late = people[people.index.isin(range(201, 1001))]
    seen["late partners"] += len(late)
    seen["late partners who had claimed"] += int((late["birth_month"] + late["claim_age_months"] < late["death_month"]).sum())
    mothers = start.first[start.first["sex"].eq("female") & start.first["second_parent_person_id"].isna()]
    second = start.first.loc[start.first["second_parent_person_id"].notna(), "second_parent_person_id"].unique()
    both = start.first[start.first["person_id"].isin(second) & start.first["sex"].eq("female") & start.first["parity"].eq(0)]
    seen["second mothers whom the start counts as childless"] += len(both)

print("seeds", SEEDS[0], "to", SEEDS[-1], "in", round(time.time() - clock), "seconds")
print("cells that differ from the model's functions called directly:", dict(odd) or "none", first_odd or "")
for what, how_many in seen.items():
    print(f"  {what}: {how_many}")


def fates(given, seed, change=None):
    """The people table of the drawn, by number."""
    start = opening.drawn_opening(seed, given, HOMES)[1]
    run = steps.run_loop(start, seed, given, steps=change)
    people = back.history(start.book, run.slices, run.death_log, seed, given).people
    ours = drawn(people)[["person_id", "death_month", "award_month", "claim_age_months"]]
    return {row[0]: tuple(None if pd.isna(c) else int(c) for c in row[1:]) for row in ours.itertuples(index=False)}


def differ(one, other):
    return sum(one.get(p) != other.get(p) for p in one.keys() | other.keys()), len(one)


seed = 10 if len(SEEDS) > 9 else 1
full = fates(script, seed)
fewer = opening.only(script, set(script.people["person_id"]) - {111, 112})
print("without the hand-written family 11: drawn people with another death, award or claim, of all:", differ(full, fates(fewer, seed)))


def netted(*given):
    real = steps.modules(*given)
    keywords = dict(real.mortality.keywords)
    rates = keywords["rates"]
    keywords["rates"] = replace(rates, spec=replace(rates.spec, non_di_mortality="net_of_di_origin"))
    return replace(real, mortality=lambda f, c, r: apply_di_aware_mortality(f, c, r, weight_column=None, **keywords))


print("with the death step's default for people without a benefit: drawn people with another fate, of all:", differ(full, fates(script, seed, netted)))
print("in", round(time.time() - clock), "seconds")
