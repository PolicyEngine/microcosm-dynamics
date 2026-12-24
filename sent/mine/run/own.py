"""The projection from 2024 worked out a second time, one person at a time.

Written from the interface's text and the law alone. It imports nothing of
populace_dynamics.from_2024. People are dictionaries. The luck is rebuilt from
the project's public tree of seeds, so a run can be foretold cell by cell.
"""

import json
import math

import numpy as np

AMOUNTS = ("retirement", "disability", "survivors", "dependents")
RECORD = ("birth_year", "worker_type", "full_benefit", "claim_factor",
          "first_paid_year", "claim_state")
FINAL = ("started", "partner_not_paid", "no_full_benefit", "no_link")


# ---------------------------------------------------------------- figures

def published(path):
    """q by (sex, year) from the report's file, as lists for ages 0 to 119."""
    sexes = json.load(open(path))["sexes"]
    q, f0 = {}, {}
    for sex, block in sexes.items():
        table = next(v for k, v in block.items() if k.startswith("q"))
        for year, row in table.items():
            q[sex, int(year)] = [float(v) for v in row]
        for year, row in block["check_inputs_f0_e0_e65"].items():
            f0[sex, int(year)] = float(row[0])
    return q, f0


def half_year_chance(q, f0, age):
    """1 - L(x+1)/L(x): the chance for somebody who is x and a half."""
    if age >= 119:
        return q[119]
    own = 1 - f0 * q[0] if age == 0 else 1 - q[age] / 2
    return 1 - (1 - q[age]) * (1 - q[age + 1] / 2) / own


def fra_months(born):
    """Full retirement age for workers, 416(l)."""
    if born <= 1937:
        return 65 * 12
    if born <= 1942:
        return 65 * 12 + 2 * (born - 1937)
    if born <= 1954:
        return 66 * 12
    if born <= 1959:
        return 66 * 12 + 2 * (born - 1954)
    return 67 * 12


def survivor_fra_months(born):
    """The same for widows and widowers: two years of birth later."""
    if born <= 1939:
        return 65 * 12
    if born <= 1944:
        return 65 * 12 + 2 * (born - 1939)
    if born <= 1956:
        return 66 * 12
    if born <= 1961:
        return 66 * 12 + 2 * (born - 1956)
    return 67 * 12


def fra_year(born):
    """July births: the year in which the full retirement age is reached."""
    return born + (6 + fra_months(born)) // 12


# ------------------------------------------------------------------- luck

def uniform(seed, period, module, *tail):
    tree = np.random.SeedSequence(
        [5200 + seed, 0x4D36], spawn_key=(period, module, *tail)
    )
    return float(np.random.default_rng(tree).random())


# ------------------------------------------------------------ the widow(er)

def widow_amount(row, age):
    """What the late partner's record pays, before the own amount goes off.

    The part up to an own disability benefit has no cut for age, 402(q)(3)(C).
    """
    full, factor = row["partner_full_benefit"], row["partner_claim_factor"]
    base = full * max(factor, 1.0)
    end = survivor_fra_months(row["birth_year"])
    early = max(0, end - max(12 * age, 720))
    keeps = 1 - 0.285 * early / (end - 720)
    ill = min(base, row["disability"])
    amount = ill + (base - ill) * keeps
    if factor < 1:
        amount = min(amount, max(full * factor, 0.825 * full))
    return amount


def answer(row):
    """(survivors' amount, outcome) for somebody widowed in the run."""
    had = row["survivors"]
    if row["late_spouse_person_id"] is None:
        return had, "no_link"
    if row["partner_claim_state"] != "paid":
        return had, "partner_not_paid"
    if row["partner_full_benefit"] is None:
        return had, "no_full_benefit"
    if row["age"] < 60:
        return had, "waiting"
    own = row["retirement"] + row["disability"]
    more = widow_amount(row, row["age"]) - own
    if more <= 0.01:
        return had, "own_is_larger"
    if more - had <= 0.01:
        return had, "earlier_is_larger"
    return more, "started"


# ---------------------------------------------------------------- one year

def a_year(before, year, *, dies, recovers, partner_dies, rate, log):
    """The people of `year`, from those of the year before."""
    people = {i: dict(r) for i, r in before.items() if not dies(r)}
    homes = {}
    for r in people.values():
        r["age"] += 1
        r["year"] = year
        homes.setdefault(r["household_id"], []).append(r)
        # marriage
        mate = r["spouse_person_id"]
        if mate is not None and mate not in people:
            r.update(marital_status="widowed", spouse_person_id=None,
                     late_spouse_person_id=mate, partner_died_year=year,
                     survivor_outcome="waiting")
        elif mate is None and r["marital_status"] == "married":
            if partner_dies(r):
                r.update(marital_status="widowed", no_link_reason=None,
                         partner_died_year=year, survivor_outcome="waiting")
        # disability
        r["now"] = None
        r["di_event"] = "none"
        r["di_converted"] = False
        if r["di_entitled"]:
            r["di_event"] = "continuing"
            if fra_year(r["birth_year"]) == year:
                r["now"], r["di_conversion_year"] = "converted", year
                r.update(di_entitled=False, di_converted=True,
                         di_event="conversion")
            elif recovers(r):
                r["now"], r["di_recovery_year"] = "recovered", year
                r.update(di_entitled=False, di_event="recovery")
    raised = {}
    why = {}
    up = 1 + rate
    # 1. raise
    for i, r in people.items():
        for a in AMOUNTS:
            r[a] *= up
            raised[i, a] = r[a]
        for c in ("full_benefit", "partner_full_benefit"):
            if r[c] is not None:
                r[c] *= up
    # 2. the own record
    for i, r in people.items():
        if r["now"] == "converted":
            r["retirement"] += r["disability"]
            r["disability"] = 0.0
            why[i, "retirement"] = why[i, "disability"] = "converted"
            if r["worker_type"] == "disabled_worker":
                r["worker_type"] = "retired_worker"
        if r["now"] == "recovered":
            lost, r["disability"] = r["disability"], 0.0
            why[i, "disability"] = "recovered"
            if r["retirement"] == 0:
                r.update(worker_type="none", claim_state="not_yet",
                         full_benefit=None, claim_factor=None)
            if r["survivor_outcome"] == "started":
                then = max(60, r["partner_died_year"] - r["birth_year"])
                new = widow_amount(r, then) - r["retirement"]
                if new - r["survivors"] > 0.01:
                    r["survivors"] = new
                    why[i, "survivors"] = "own_ended"
            elif r["family_role"] == "carer" or (
                r["family_role"] == "adult" and r["age"] >= 60
            ):
                for a in ("survivors", "dependents"):
                    if r[a] > 0:
                        r[a] += lost
                        why[i, a] = "own_ended"
                        break
    # 3. on somebody else's record
    def end(r, a, reason):
        if r[a] > 0:
            r[a] = 0.0
            why[r["person_id"], a] = reason

    dep_ended = {}
    for i, r in people.items():
        home = homes[r["household_id"]]
        role = r["family_role"]
        if role == "child" and r["age"] >= 18:
            if r["reports_disability"]:
                role = r["family_role"] = "adult_child"
            else:
                end(r, "survivors", "reached_18")
                end(r, "dependents", "reached_18")
        if role in ("child", "adult_child"):
            if (
                any(h["now"] == "recovered" for h in home)
                and not any(h["retirement"] + h["disability"] > 0
                            for h in home)
                and not any(h["partner_died_year"] is not None for h in home)
            ):
                end(r, "dependents", "worker_not_paid")
        if role == "carer":
            child = people.get(r["care_child_person_id"])
            if child is None or not (
                child["age"] < 16 or child["reports_disability"]
            ):
                young = [h for h in home if h["age"] < 16]
                if young:
                    # the youngest; the lowest number among equals
                    r["care_child_person_id"] = min(
                        young, key=lambda h: (h["age"], h["person_id"])
                    )["person_id"]
                elif (
                    r["age"] >= 62
                    or (r["survivors"] > 0 and r["age"] >= 60)
                    or (r["survivors"] > 0 and r["age"] >= 50
                        and r["reports_disability"])
                ):
                    role = r["family_role"] = "adult"
                else:
                    end(r, "survivors", "no_child_under_16")
                    end(r, "dependents", "no_child_under_16")
        if role in ("adult", "carer"):
            mate = people.get(r["spouse_person_id"])
            if r["partner_died_year"] == year:
                dep_ended[i] = r["dependents"]
                end(r, "dependents", "worker_died")
            elif (
                mate is not None and mate["now"] == "recovered"
                and mate["retirement"] == 0
            ):
                end(r, "dependents", "worker_not_paid")
    # 4. new widows and widowers
    for i, r in people.items():
        if r["survivor_outcome"] in (
            "waiting", "own_is_larger", "earlier_is_larger"
        ):
            had = r["survivors"]
            new, outcome = answer(r)
            r["survivor_outcome"] = outcome
            if new != had:
                why[i, "survivors"] = "widowed"
            if outcome == "started":
                r["family_role"] = "adult"
            floor = had + dep_ended.get(i, 0.0)
            if (r["age"] >= 60 and dep_ended.get(i, 0.0) > 0
                    and new < floor):
                new = floor
                why[i, "survivors"] = "kept"
                r["family_role"] = "adult"
            r["survivors"] = new
    # 5. close
    for i, r in people.items():
        if r["survivors"] == 0 and r["dependents"] == 0:
            r["family_role"] = "none"
        if r["family_role"] != "carer":
            r["care_child_person_id"] = None
        for a in AMOUNTS:
            if not math.isclose(r[a], raised[i, a], rel_tol=1e-12,
                                abs_tol=1e-9):
                log[i, year, a] = (why.get((i, a)), raised[i, a], r[a])
        del r["now"]
    # 6. the living partner's record
    for r in people.values():
        mate = people.get(r["spouse_person_id"])
        if mate is not None:
            for c in RECORD:
                r["partner_" + c] = mate[c]
    return people
