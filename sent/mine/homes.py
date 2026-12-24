"""Households drawn at random, and the table that the run starts from.

Nearly every mix that the first table allows can come up, likely or not:
all four amounts, every role, two worker amounts, kids of every age, an aunt
at home, couples with and without a link.
"""

from fractions import Fraction as F

import numpy as np
import pandas as pd
from own_rules import full_age_year, start


def person(number, home, born, sex, status="never_married", **cells):
    p = dict(
        id=number, home=home, born=born, age=2024 - born, sex=sex,
        status=status, spouse=None, why=None, died=None, late=None, out=None,
        ret=F(0), dis=F(0), surv=F(0), dep=F(0), role="none", care=None,
        type="none", full=None, factor=None, state="not_yet", di=False,
        disabled=False,
    )
    p.update(cells)
    if p["ret"] + p["dis"] > 0:
        p["state"] = "paid"
    elif p["age"] >= 70:
        p["state"] = "never"
    p["di"] = p["dis"] > 0
    return p


def dollars(rng, low, high):
    return F(int(rng.integers(low * 100, high * 100 + 1)), 100)


def worker(rng, p):
    """Give somebody a benefit of their own, or none."""
    age, luck = p["age"], rng.random()
    young = full_age_year(p["born"]) > 2024
    if age >= 62 and luck < 0.6:
        factor = F(int(rng.integers(70, 133)), 100)
        p["full"] = dollars(rng, 200, 3800)
        p.update(ret=p["full"] * factor, factor=factor, type="retired_worker")
    elif young and age >= 20 and luck < 0.9:
        p["full"] = p["dis"] = dollars(rng, 200, 3800)
        p.update(factor=F(1), type="disabled_worker")
        p["disabled"] = bool(rng.random() < 0.8)
    elif young and age >= 20 and luck < 0.93:
        p.update(ret=dollars(rng, 100, 900), dis=dollars(rng, 100, 900))
        p["type"] = "two_worker_amounts"
    elif 30 <= age < 62 and luck < 0.96:
        p.update(ret=dollars(rng, 100, 900), type="retirement_before_62")
    if p["ret"] + p["dis"] > 0:
        p["state"] = "paid"
    p["di"] = p["dis"] > 0


def role(rng, p, kids, last=2027):
    """Amounts on others' records, and by what right."""
    luck = rng.random()
    if luck < 0.45:
        return
    single = p["status"] == "never_married"
    if luck < 0.75 and (single or p["age"] < 66 or p["status"] == "married"):
        p["dep"] = dollars(rng, 20, 1900)
    if luck > 0.70:
        p["surv"] = dollars(rng, 20, 2500)
    if p["surv"] + p["dep"] == 0:
        return
    young = sorted((k["age"], k["id"]) for k in kids if k["age"] < 16)
    if p["age"] < 18 or (p["age"] == 18 and not p["disabled"]):
        p["role"] = "child"
    elif single:
        p["role"] = "adult_child"
    elif p["age"] >= 62 or (
        p["surv"] > 0
        and (p["age"] >= 60 or (p["age"] >= 50 and p["disabled"]))
    ):
        p["role"] = "adult"
    elif young:
        p["role"], p["care"] = "carer", young[0][1]
    else:
        p["role"] = "adult"


def draw_home(rng, home, number):
    """One household, with numbers from ``number`` on."""
    people, count = [], iter(range(number, number + 9))
    base = int(rng.integers(22, 97))
    couple = rng.random() < 0.75
    first = rng.choice(["female", "male"])
    other = "male" if first == "female" else "female"
    statuses = ["never_married", "divorced", "widowed", "apart"]
    for sex in (first, other) if couple else (first,):
        age = min(100, max(20, base + int(rng.integers(-12, 13))))
        if rng.random() < 0.35:  # many at the ages where a rule turns
            age = int(rng.choice([47, 48, 49, 50, 57, 58, 59, 60, 61, 62, 64, 65, 66]))
        status = "married" if couple else str(rng.choice(statuses))
        p = person(next(count), home, 2024 - age, sex, status)
        if status == "apart":
            p["status"] = "married"
            p["why"] = str(rng.choice(["separated", "spouse_absent", "link_missing"]))
        p["disabled"] = bool(rng.random() < 0.15)
        people.append(p)
    if couple:
        people[0]["spouse"], people[1]["spouse"] = people[1]["id"], people[0]["id"]
    kids = []
    for _ in range(int(rng.choice([0, 0, 1, 1, 2, 3]))):
        kid = person(next(count), home, 2024 - int(rng.integers(0, 19)), str(rng.choice(["female", "male"])))
        kid["disabled"] = bool(rng.random() < 0.15)
        kids.append(kid)
    aunts = []
    if rng.random() < 0.15:
        aunts.append(person(next(count), home, 2024 - int(rng.integers(19, 90)), "female"))
        aunts[0]["disabled"] = bool(rng.random() < 0.4)
    for p in people + aunts:
        worker(rng, p)
    for p in people + kids + aunts:
        role(rng, p, kids)
    return start(people + kids + aunts)


def draw_homes(n, seed):
    rng = np.random.default_rng(seed)
    homes, number = [], 1
    for home in range(1, n + 1):
        homes.append(draw_home(rng, home, number))
        number += len(homes[-1])
    return homes, rng


CELLS = {
    "person_id": "id", "household_id": "home", "birth_year": "born", "age": "age",
    "sex": "sex", "marital_status": "status", "spouse_person_id": "spouse",
    "no_link_reason": "why", "partner_died_year": "died",
    "late_spouse_person_id": "late", "survivor_outcome": "out",
    "monthly_retirement": "ret", "monthly_disability": "dis",
    "monthly_survivors": "surv", "monthly_dependents": "dep",
    "family_role": "role", "care_child_person_id": "care", "worker_type": "type",
    "full_benefit": "full", "claim_factor": "factor", "claim_state": "state",
    "di_entitled": "di", "partner_full_benefit": "p_full",
    "partner_claim_factor": "p_factor", "partner_claim_state": "p_state",
    "partner_worker_type": "p_type",
}
START_CELLS = [name for name in CELLS if not name.startswith("partner_") or name == "partner_died_year"]


def first_table(homes, as_table):
    rows = []
    for p in (p for home in homes for p in home):
        row = {name: p[CELLS[name]] for name in START_CELLS}
        row = {k: float(v) if isinstance(v, F) else v for k, v in row.items()}
        row.update(
            year=2024, weight=1.0, earnings=0.0, di_converted=False,
            di_event="opening", reports_disability=p["disabled"],
            source_year=2024, two_benefits_possible=False,
            support_clone_index=0,
        )
        rows.append(row)
    return as_table(pd.DataFrame(rows))
