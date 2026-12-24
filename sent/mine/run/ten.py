"""The ten typed cases through the package's real steps."""

import random
from dataclasses import replace

import numpy as np

import homes
import own
import trial
from cases import CASES

RISE = {2024: 2.0, 2025: 3.0, 2026: 5.0}


def first_of(people):
    """The people of a case, numbered in the order of their names."""
    numbers = {name: k for k, name in enumerate(people, start=1)}
    found = {}
    for name, p in people.items():
        row = homes.person(
            random.Random(1), 2024 - p["b"], person_id=numbers[name],
            household_id=1, sex=p["s"], weight=1.0, earnings=0.0,
            reports_disability=False, source_year=2024,
            two_benefits_possible=False, support_clone_index=0,
            marital_status=p.get("status", "married"),
            spouse_person_id=numbers.get(p.get("mate")),
            no_link_reason=p.get("why"),
            retirement=float(p.get("ret", 0)),
            disability=float(p.get("dis", 0)),
            survivors=float(p.get("surv", 0)),
            dependents=float(p.get("dep", 0)))
        mine = row["retirement"] + row["disability"]
        if mine:
            row.update(worker_type="disabled_worker" if row["disability"]
                       else "retired_worker", claim_state="paid",
                       claim_factor=p.get("factor", 1.0),
                       full_benefit=mine / p.get("factor", 1.0),
                       di_entitled=row["disability"] > 0)
        if row["survivors"] + row["dependents"]:
            row["family_role"] = p.get("role", "adult")
        found[numbers[name]] = row
    return found, numbers


def listed(frame, context, rng, *, dead):
    gone = frame["person_id"].isin(dead.get(context.year, ()))
    return frame[~gone].reset_index(drop=True)


def ten():
    from functools import partial
    bad = compared = 0
    for name, case in CASES.items():
        people, deaths, recover, partners, expected, changes = case
        first, numbers = first_of(people)
        dead = {y: [numbers[n] for n in names] for y, names in deaths.items()}
        recovery = np.zeros_like(trial.RATES.recovery_attained)
        for year, names in recover.items():
            for n in names:
                r = first[numbers[n]]
                recovery[trial.SEXES.index(r["sex"]),
                         year - 1 - r["birth_year"]] = 1.0
        rates = replace(trial.RATES, recovery_attained=recovery)

        def chance(year, age, sex, partners=partners):
            return partners.get((year, age, sex), 0.0)

        try:
            done, _ = trial.package(
                homes.table(first, trial.COLUMNS),
                tables=trial.Figures(RISE, chance),
                death_step=partial(listed, dead=dead), di_rates=rates)
        except ValueError as error:
            print(f"{name}: stopped, {error}")
            bad += expected != "stops"
            continue
        if expected == "stops":
            print(f"{name}: DIFFERS, it went on")
            bad += 1
            continue
        for who, by_year in expected.items():
            for year, amounts in by_year.items():
                row = homes.people(done.tables[year]).get(numbers[who])
                got = row and tuple(row[a] for a in own.AMOUNTS)
                compared += 4
                if (got is None) != (amounts is None) or (got and any(
                    abs(a - b) > 1e-6 for a, b in zip(got, amounts,
                                                      strict=True))):
                    print(f"{name}: DIFFERS {who} {year} {got} {amounts}")
                    bad += 1
        got = sorted((r["person_id"], r["year"], r["kind"], r["reason"],
                      round(r["before"], 6), round(r["after"], 6))
                     for rows in done.changes.values()
                     for r in rows.to_dict("records"))
        want = sorted((numbers[w], y, k, why, round(float(a), 6),
                       round(float(b), 6))
                      for w, y, k, why, a, b in changes)
        if got != want:
            print(f"{name}: DIFFERS in changes", got, want)
            bad += 1
        years, log = trial.foretell(
            first, chance=chance, rise=RISE, seed=0, rates=rates, dead=dead)
        bad += trial.compare(done, years, log)[2]
    print(f"ten cases: {compared} typed amounts, {bad} differences")
    return bad
