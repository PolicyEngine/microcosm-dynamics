"""Drawn homes with many people at the edges, and what happens to them
between two years: deaths, birthdays, widowing, recoveries, conversions."""

import random

from cases import NEW, person, two, worker

EDGES = [48, 49, 50, 51, 57, 58, 59, 60, 61, 62, 63, 64, 65, 66, 67, 70, 79]
YOUNG = [0, 3, 8, 12, 13, 14, 15, 15, 16, 16, 17, 17, 18]


def own_part(rng, age):
    amount = round(rng.uniform(1, 4000), rng.choice([0, 2]))
    pick = rng.random()
    # Who reaches 67 in 2024 or earlier has no disability amount.
    if age >= 67:
        if pick < 0.7:
            return worker("retired_worker", amount, rng.choice([0.7, 1, 1.32]))
        return {}
    if pick < 0.45:
        return worker("disabled_worker", amount)
    if pick < 0.6:
        return two(amount, round(rng.uniform(1, 2000), 2))
    if pick < 0.7 and age >= 62:
        return worker("retired_worker", amount, rng.choice([0.7, 0.8, 1]))
    if pick < 0.75 and age < 62:
        return {"monthly_retirement": amount, "claim_state": "paid",
                "worker_type": "retirement_before_62"}  # fmt: skip
    return {}


def other_part(rng, kids, me):
    """An amount on another record and the role, as the first table has it."""
    pick, age = rng.random(), me["age"]
    if pick < 0.25:
        return {}
    dep = round(rng.uniform(1, 1500), 2) if pick < 0.7 else 0.0
    surv = round(rng.uniform(1, 1500), 2) if pick > 0.6 else 0.0
    role, child = "adult", None
    old = age >= 62 or (surv and age >= 60)
    if old or (surv and age >= 50 and me["reports_disability"]):
        pass
    elif kids:
        first = min(kids, key=lambda k: (k["age"], k["person_id"]))
        role, child = "carer", first["person_id"]
    return dict(monthly_dependents=dep, monthly_survivors=surv,
                family_role=role, care_child_person_id=child)  # fmt: skip


def homes(n, seed):
    rng = random.Random(seed)
    out, number = [], 0
    for home in range(1, n + 1):
        grown, kids = [], []
        kind = rng.choice(["couple", "couple", "couple", "alone", "apart"])
        for sex in ("female", "male")[: 2 if kind == "couple" else 1]:
            number += 1
            age = rng.choice(EDGES) if rng.random() < 0.8 else rng.randint(30, 90)
            grown.append(person(number, 2024, age, sex, home,
                                reports_disability=rng.random() < 0.4))  # fmt: skip
        for _ in range(rng.choice([0, 1, 1, 2, 2, 3])):
            number += 1
            age = rng.choice(YOUNG) if rng.random() < 0.85 else rng.randint(19, 40)
            kids.append(person(number, 2024, age, rng.choice(["female", "male"]),
                               home, reports_disability=rng.random() < 0.3))  # fmt: skip
        young = [k for k in kids if k["age"] < 16]
        for me in grown:
            me |= own_part(rng, me["age"])
            me |= other_part(rng, young, me)
            if kind == "alone":
                me["marital_status"] = rng.choice(
                    ["never_married", "divorced", "widowed"]
                )
            else:
                me["marital_status"] = "married"
            if kind == "apart":
                me["no_link_reason"] = rng.choice(["separated", "link_missing"])
        if kind == "couple":
            for a, b in (grown, grown[::-1]):
                a["spouse_person_id"] = b["person_id"]
        for me in kids:
            role = "child"
            if me["age"] > 18 or (me["age"] == 18 and me["reports_disability"]):
                role = "adult_child"
                if rng.random() < 0.3:
                    me |= worker("disabled_worker", rng.randint(1, 900))
            dep = rng.choice([0.0, 0.0, round(rng.uniform(1, 900), 2)])
            surv = rng.choice([0.0, 0.0, round(rng.uniform(1, 900), 2)])
            if dep or surv:
                me |= dict(monthly_dependents=dep, monthly_survivors=surv,
                           family_role=role)  # fmt: skip
        out += grown + kids
    rng.shuffle(out)
    return partners(out)


def partners(rows):
    by_id = {r["person_id"]: r for r in rows}
    for r in rows:
        s = by_id.get(r["spouse_person_id"])
        if s is not None:
            for c in ("birth_year", "worker_type", "full_benefit",
                      "claim_factor", "first_paid_year", "claim_state"):  # fmt: skip
                r["partner_" + c] = s[c]
    return rows


def between(rows, year, rng):
    """What the steps before the payments do to the table."""
    dead = {r["person_id"] for r in rows if rng.random() < 0.12}
    # Half the time both of a couple can't go in one year; it's drawn.
    out = [dict(r) for r in rows if r["person_id"] not in dead]
    for r in out:
        r["age"] += 1
        r["year"] = year
        r["di_converted"] = False
        s = r["spouse_person_id"]
        if s in dead:
            r |= dict(partner_died_year=year, marital_status="widowed",
                      late_spouse_person_id=s, spouse_person_id=None,
                      survivor_outcome="waiting")  # fmt: skip
        elif r["no_link_reason"] and rng.random() < 0.2:
            r |= dict(partner_died_year=year, marital_status="widowed",
                      no_link_reason=None, survivor_outcome="waiting")  # fmt: skip
        if r["di_entitled"]:
            if r["birth_year"] + 67 == year:
                r |= NEW | dict(di_conversion_year=year, di_converted=True)
            elif rng.random() < 0.3:
                r |= NEW | dict(di_recovery_year=year)
    return out


def by_law(row):
    """What a widow(er) gets on top, 402(e), (f) and (q)."""
    now = row["monthly_survivors"]
    if row["late_spouse_person_id"] is None:
        return now, "no_link"
    if row["partner_claim_state"] != "paid":
        return now, "partner_not_paid"
    if row["partner_full_benefit"] is None:
        return now, "no_full_benefit"
    if row["age"] < 60:
        return now, "waiting"
    born = row["birth_year"]
    if born <= 1939:
        full = 65 * 12
    elif born <= 1944:
        full = 65 * 12 + 2 * (born - 1939)
    elif born <= 1956:
        full = 66 * 12
    else:
        full = 66 * 12 + 2 * min(born - 1956, 6)
    early = max(0, full - 12 * row["age"])
    top, factor = row["partner_full_benefit"], row["partner_claim_factor"]
    total = top * max(factor, 1) * (1 - 0.285 * early / (full - 720))
    if factor < 1:
        total = min(total, top * max(factor, 0.825))
    more = total - row["monthly_retirement"] - row["monthly_disability"]
    if more < 0.01:
        return now, "own_is_larger"
    if more < now + 0.01:
        return now, "earlier_is_larger"
    return more, "started"


def by_chance(row):
    """Any answer at all, the same for the same person and year."""
    rng = random.Random(row["person_id"] * 10_000 + row["year"])
    now = row["monthly_survivors"]
    word = rng.choice(["started", "started", "waiting", "own_is_larger",
                       "earlier_is_larger", "partner_not_paid",
                       "no_full_benefit", "no_link"])  # fmt: skip
    if word == "started":
        return now + rng.choice([0.01, 5.0, 300.0, 5000.0]), word
    return now, word
