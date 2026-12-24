"""Families with children in care, each year against household_benefits.

The 2024 amounts are that function's own, family maximum included, as a file
of payments would hold them. Then birthdays, deaths and recoveries."""

from collections import defaultdict
from fractions import Fraction as F

import numpy as np
from harness import YEARS, project
from homes import person
from law_homes import RISES, ask, dead, disability, living, pia_in
from own_rules import start, survivor_full_age, worker_full_age

from populace_dynamics.track_b.gross_benefits import Beneficiary, HouseholdRecord, Role

MOST = {"disabled": F(3, 2), "retired": F(9, 5), "dead": F(9, 5)}


def shares(worker, kind, others, year, care_ended):
    """What each of the others gets on the worker's record in November."""
    alive = kind != "dead"
    kids = [k for k in others if k["kid"] and (year - k["born"] < 18 or k["disabled"])]
    young = [k for k in kids if year - k["born"] < 16 or k["disabled"]]
    out = []
    for p in others:
        age = year - p["born"]
        if p["kid"]:
            if p in kids:
                out.append(Beneficiary(beneficiary_id=str(p["id"]), role=Role.CHILD))
        elif young:
            role = Role.SPOUSE_CHILD_IN_CARE if alive else Role.MOTHER_FATHER
            out.append(Beneficiary(beneficiary_id=str(p["id"]), role=role, birth_year=p["born"]))
        elif alive and age >= 62:
            at = min(care_ended or year, year) - p["born"]
            cut = max(0, worker_full_age(p["born"]) - 12 * max(62, at))
            out.append(Beneficiary(beneficiary_id=str(p["id"]), role=Role.SPOUSE, reduction_months=cut, birth_year=p["born"]))
        elif not alive and age >= 60:
            fra = survivor_full_age(p["born"])
            at = max(60, min(care_ended or year, year) - p["born"])
            out.append(Beneficiary(beneficiary_id=str(p["id"]), role=Role.WIDOW, reduction_months=max(0, fra - 12 * at),
                                   reduction_period_months=fra - 720, birth_year=p["born"], child_in_care=False))
    if not out:
        return {}
    state = dead(worker, year, MOST["dead"]) if not alive else living(worker, year, False, MOST[kind])
    got = ask(year, h=HouseholdRecord("h", state, tuple(out))).records["h"].by_id()
    return {int(k): v.auxiliary_payable for k, v in got.items()}


def family(rng, home):
    kind = ("disabled", "retired", "dead")[home % 3]
    base = 10 * home
    h = person(base, home, 2024 - int(rng.integers(30, 60) if kind == "disabled" else rng.integers(62, 76)), "male", "married")
    w_age = int(rng.integers(26, 62)) if rng.random() < 0.6 else int(rng.integers(57, 62))
    w = person(base + 1, home, 2024 - w_age, "female", "married" if kind != "dead" else "widowed")
    full = F(int(rng.integers(900, 3600)))
    if kind == "disabled":
        disability(h, full)
    else:
        h.update(full=full, factor=F(1), ret=full, type="retired_worker", state="paid", cut=0, credit=0)
    kids = [person(base + 2 + i, home, 2024 - int(rng.integers(3, 18)), "male") for i in range(int(rng.integers(1, 4)))]
    kids[0]["born"], kids[0]["age"] = 2010, 14  # the youngest in care can turn 16 in the run
    for k in kids:
        k["disabled"] = bool(rng.random() < 0.05)
    for p in (h, w, *kids):
        p["kid"] = p in kids
    name = "surv" if kind == "dead" else "dep"
    for number, amount in shares(h, kind, [w, *kids], 2024, None).items():
        p = next(x for x in (w, *kids) if x["id"] == number)
        p[name] = amount
        p["role"] = "child" if p["kid"] else "carer"
    w["care"] = min((k["age"], k["id"]) for k in kids if k["age"] < 16)[1]
    if kind != "dead":
        h["spouse"], w["spouse"] = w["id"], h["id"]
    return kind, h, w, kids


def families(n, seed, steps=None, verbose=True):
    rng = np.random.default_rng(seed)
    drawn = [family(rng, k) for k in range(1, n + 1)]
    gone = {y: set() for y in YEARS}
    for kind, h, w, kids in drawn:
        if kind != "dead" and rng.random() < 0.3:
            gone[int(rng.choice(YEARS))].add(h["id"])
        elif rng.random() < 0.1:
            gone[int(rng.choice(YEARS))].add(kids[-1]["id"])
    men = {40, 44, 48}
    homes = [start([w, *kids] if kind == "dead" else [h, w, *kids]) for kind, h, w, kids in drawn]
    done = project(homes, gone, set(), men, RISES, lambda *_: 0.0, **(steps or {}))
    rows = {y: done.tables[y].set_index("person_id").to_dict("index") for y in YEARS}
    seen = defaultdict(list)
    for kind, h, w, kids in drawn:
        now, stopped, ended, size = kind, False, None, None
        for year in YEARS:
            table = rows[year]
            if kind == "disabled" and h["id"] in table and year - 1 - h["born"] in men:
                stopped = True
            if kind != "dead" and h["id"] not in table and not stopped:
                now = "dead"
            others = [p for p in (w, *kids) if p["id"] in table]
            young = [k for k in kids if k["id"] in table and (year - k["born"] < 16 or k["disabled"])]
            if not young and ended is None:
                ended = year
            want = {} if stopped else shares(h, now, others, year, ended)
            if size is None:
                size = len([p for p in (w, *kids) if p["surv"] + p["dep"] > 0])
            for p in others:
                have = table[p["id"]]["monthly_survivors"] + table[p["id"]]["monthly_dependents"]
                law = float(want.get(p["id"], 0))
                who = "child" if p["kid"] else "wife or widow"
                state = "worker recovered" if stopped else "worker died in the run" if now != kind else kind + " worker"
                left = "all still paid" if len(want) == size else "somebody has left"
                if who != "child":
                    left = "child in care" if young else ("no child in care, " + ("under 60" if year - p["born"] < 60 else "60 or 61" if year - p["born"] < 62 else "62 or over"))
                seen[state, who, left].append((have, law, p["id"], year))
    if verbose:
        print(f"{n} families; rows, over by 50 cents, under by 50 cents, dollars paid, dollars by law")
        for key in sorted(seen):
            r = seen[key]
            high, low = sum(a - b > .5 for a, b, *_ in r), sum(b - a > .5 for a, b, *_ in r)
            worst = max(r, key=lambda x: abs(x[0] - x[1]))
            print(f"  {len(r):5d} {high:5d} {low:5d} {sum(x[0] for x in r):12,.0f} {sum(x[1] for x in r):12,.0f}  {', '.join(key)}; most apart {worst[0]:.2f}, law {worst[1]:.2f}")
    return seen


if __name__ == "__main__":
    import sys, time
    families(int(sys.argv[1]), int(sys.argv[2]))
    print(round(time.process_time(), 1), "s")
