"""A second program for the same rules, person by person, in plain Python.

It takes and gives lists of dicts, with None for a missing cell.
"""

FOUR = ("retirement", "disability", "survivors", "dependents")
ASKED = ("waiting", "own_is_larger", "earlier_is_larger")


def step(rows, year, rate, ask):
    """One year. Returns the new rows, the change rows and the calls."""
    now = [dict(r) for r in rows]
    by_id = {r["person_id"]: r for r in now}
    home = {}
    for r in now:
        home.setdefault(r["household_id"], []).append(r)
    why = {r["person_id"]: {} for r in now}

    def give(r, kind, new, reason):
        col = "monthly_" + kind
        if new != r[col]:
            r[col] = new
            why[r["person_id"]][kind] = reason

    # one: raise
    for r in now:
        for col in ["monthly_" + k for k in FOUR]:
            r[col] = r[col] * (1 + rate)
        for col in ("full_benefit", "partner_full_benefit"):
            if r[col] is not None:
                r[col] = r[col] * (1 + rate)
    raised = {
        r["person_id"]: {k: r["monthly_" + k] for k in FOUR} for r in now
    }

    # two: the own record
    for r in now:
        dis = r["monthly_disability"]
        if r["di_conversion_year"] == year:
            give(r, "retirement", r["monthly_retirement"] + dis, "converted")
            give(r, "disability", 0.0, "converted")
            if r["worker_type"] == "disabled_worker":
                r["worker_type"] = "retired_worker"
        if r["di_recovery_year"] == year:
            give(r, "disability", 0.0, "recovered")
            if r["monthly_retirement"] == 0:
                r["worker_type"] = "none"
                r["claim_state"] = "not_yet"
                r["full_benefit"] = None
                r["claim_factor"] = None
            grown = r["family_role"] == "carer" or (
                r["family_role"] == "adult" and r["age"] >= 60
            )
            if grown:
                if r["monthly_survivors"] > 0:
                    new = r["monthly_survivors"] + dis
                    give(r, "survivors", new, "own_ended")
                elif r["monthly_dependents"] > 0:
                    new = r["monthly_dependents"] + dis
                    give(r, "dependents", new, "own_ended")

    def own(r):
        return r["monthly_retirement"] + r["monthly_disability"]

    # three: on somebody else's record
    lost_by_death = {}
    for r in now:
        if r["family_role"] == "child" and r["age"] >= 18:
            if r["reports_disability"]:
                r["family_role"] = "adult_child"
            else:
                give(r, "survivors", 0.0, "reached_18")
                give(r, "dependents", 0.0, "reached_18")
        if r["family_role"] in ("child", "adult_child"):
            people = home[r["household_id"]]
            stopped = any(p["di_recovery_year"] == year for p in people)
            bereaved = any(p["partner_died_year"] is not None for p in people)
            if stopped and not bereaved and all(own(p) == 0 for p in people):
                give(r, "dependents", 0.0, "worker_not_paid")
        if r["family_role"] == "carer":
            c = by_id.get(r["care_child_person_id"])
            if c is None or not (c["age"] < 16 or c["reports_disability"]):
                young = [p for p in home[r["household_id"]] if p["age"] < 16]
                if young:
                    first = min(young, key=lambda p: (p["age"], p["person_id"]))
                    r["care_child_person_id"] = first["person_id"]
                elif (
                    r["age"] >= 62
                    or (r["monthly_survivors"] > 0 and r["age"] >= 60)
                    or (
                        r["monthly_survivors"] > 0
                        and r["age"] >= 50
                        and r["reports_disability"]
                    )
                ):
                    r["family_role"] = "adult"
                else:
                    give(r, "survivors", 0.0, "no_child_under_16")
                    give(r, "dependents", 0.0, "no_child_under_16")
        if r["family_role"] in ("adult", "carer"):
            s = by_id.get(r["spouse_person_id"])
            if r["partner_died_year"] == year:
                lost_by_death[r["person_id"]] = r["monthly_dependents"]
                give(r, "dependents", 0.0, "worker_died")
            elif (
                s is not None
                and s["di_recovery_year"] == year
                and s["monthly_retirement"] == 0
            ):
                give(r, "dependents", 0.0, "worker_not_paid")

    # four: new widows and widowers
    calls = []
    for r in now:
        if r["survivor_outcome"] not in ASKED:
            continue
        before = r["monthly_survivors"]
        calls.append(dict(r))
        amount, outcome = ask(dict(r))
        r["survivor_outcome"] = outcome
        give(r, "survivors", amount, "widowed")
        if outcome == "started":
            r["family_role"] = "adult"
        lost = lost_by_death.get(r["person_id"], 0.0)
        if r["age"] >= 60 and lost > 0 and amount < before + lost:
            give(r, "survivors", before + lost, "kept")
            r["family_role"] = "adult"

    # five: close
    changes = []
    for r in now:
        if r["monthly_survivors"] == 0 and r["monthly_dependents"] == 0:
            r["family_role"] = "none"
        if r["family_role"] != "carer":
            r["care_child_person_id"] = None
        for k in FOUR:
            old = raised[r["person_id"]][k]
            new = r["monthly_" + k]
            if new != old:
                reason = why[r["person_id"]][k]
                changes.append((r["person_id"], year, k, reason, old, new))
    return now, changes, calls
