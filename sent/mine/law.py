"""The projection worked out a second time, in plain Python.

Written from the shared page and 42 U.S.C. alone. It imports nothing of the
project. A person is a dict with the table's column names; None is missing.
"""

#: Whether somebody at home who lost a partner in the run keeps a child's
#: amount going, as the payments step has it since 24 December, 18:20Z.
WIDOWED_AT_HOME = True
AMOUNTS = ("retirement", "disability", "survivors", "dependents")
PAID = [f"monthly_{a}" for a in AMOUNTS]
RECORD = (
    "birth_year",
    "worker_type",
    "full_benefit",
    "claim_factor",
    "first_paid_year",
    "claim_state",
)


def fra(born):
    """416(l): 65 to 1937, two months more a year to 66, and again to 67."""
    if born >= 1960:
        return 12 * 67
    if born >= 1955:
        return 12 * 66 + 2 * (born - 1954)
    if born >= 1943:
        return 12 * 66
    if born >= 1938:
        return 12 * 65 + 2 * (born - 1937)
    return 12 * 65


def fra_year(born):
    """Month 7 of the birth year is month 6 from 0."""
    return (12 * born + 6 + fra(born)) // 12


def yearly_credit(born):
    for start, rate in (
        (1943, 0.08),
        (1941, 0.075),
        (1939, 0.07),
        (1937, 0.065),
        (1935, 0.06),
        (1933, 0.055),
        (1931, 0.05),
        (1929, 0.045),
        (1927, 0.04),
        (1925, 0.035),
        (1917, 0.03),
    ):
        if born >= start:
            return rate
    return 0.01


def own_factor(claim_age, born):
    """402(q) before full retirement age, 402(w) after, to 70 at most."""
    gap = 12 * min(claim_age, 70) - fra(born)
    if gap >= 0:
        return 1 + gap * yearly_credit(born) / 12
    early = -gap
    return 1 - min(early, 36) * 5 / 900 - max(early - 36, 0) * 5 / 1200


def widows(row):
    """402(e), (f), (q): what the survivor gets and by which outcome."""
    kept = row["monthly_survivors"]
    if row["late_spouse_person_id"] is None:
        return kept, "no_link"
    if row["partner_claim_state"] != "paid":
        return kept, "partner_not_paid"
    full, factor = row["partner_full_benefit"], row["partner_claim_factor"]
    if full is None:
        return kept, "no_full_benefit"
    if row["age"] < 60:
        return kept, "waiting"
    span = fra(row["birth_year"] - 2) - 720
    early = max(0, 720 + span - 12 * row["age"])
    cut = 1 - 0.285 * early / span
    if factor > 1:
        widow = full * factor * cut
    elif factor < 1:
        widow = min(full * cut, max(full * factor, 0.825 * full))
    else:
        widow = full * cut
    own = row["monthly_retirement"] + row["monthly_disability"]
    if widow - own < 0.01:
        return kept, "own_is_larger"
    if widow - own - kept < 0.01:
        return kept, "earlier_is_larger"
    return widow - own, "started"


# ---- the first table -----------------------------------------------------


def role(p, home):
    """By what right the last two amounts are paid, and the child in care."""
    surv, dep = p["monthly_survivors"], p["monthly_dependents"]
    age, ill = p["age"], p["reports_disability"]
    if surv == 0 and dep == 0:
        return "none", None
    if age < 18 or (age == 18 and not ill):
        return "child", None
    if p["marital_status"] == "never_married":
        return "adult_child", None
    if age >= 62 or (surv > 0 and (age >= 60 or (age >= 50 and ill))):
        return "adult", None
    young = [q for q in home if q["age"] < 16]
    if young:
        least = min(q["age"] for q in young)
        return "carer", {q["person_id"] for q in young if q["age"] == least}
    return "adult", None


STATUS = {1: "married", 2: "married", 3: "married", 6: "married"}
STATUS |= {4: "widowed", 5: "divorced", 7: "never_married"}
REASON = {6: "separated", 3: "spouse_absent", 1: "link_missing"}
REASON |= {2: "link_missing"}


def first(raw, level):
    """raw: dicts with the file's cells and a single year of age.

    Returns the people by number, the links dropped, and for each carer the
    numbers that are equally right.
    """
    people = {}
    by = {r["id"]: r for r in raw}
    dropped = 0
    for r in raw:
        born = 2024 - r["age"]
        ret, dis, surv, dep = (
            a * level[r["source_year"]] / 12 for a in r["annual"]
        )
        status, mate = STATUS[r["code"]], r["spouse"]
        if mate is not None and not (
            status == "married" and STATUS[by[mate]["code"]] == "married"
        ):
            mate = None
            dropped += 1
        if ret > 0:
            kind = "retired_worker" if r["age"] >= 62 else "retirement_before_62"
            kind = "two_worker_amounts" if dis > 0 else kind
        else:
            kind = "disabled_worker" if dis > 0 else "none"
        full = factor = paid_from = converted = None
        if kind == "retired_worker":
            factor = own_factor(r["claim_age"], born)
            full, paid_from = ret / factor, born + r["claim_age"]
        if kind == "disabled_worker":
            full, factor = dis, 1.0
        if dis > 0 and fra_year(born) <= 2024:
            ret, dis, converted = ret + dis, 0.0, fra_year(born)
            if kind == "disabled_worker":
                kind = "retired_worker"
        own = ret + dis > 0
        people[r["id"]] = dict(
            person_id=r["id"],
            household_id=r["home"],
            year=2024,
            age=r["age"],
            birth_year=born,
            sex="female" if r["female"] else "male",
            weight=r["weight"],
            earnings=max(0.0, r["pay"]),
            marital_status=status,
            spouse_person_id=mate,
            no_link_reason=REASON[r["code"]]
            if status == "married" and mate is None
            else None,
            partner_died_year=None,
            late_spouse_person_id=None,
            survivor_outcome=None,
            monthly_retirement=ret,
            monthly_disability=dis,
            monthly_survivors=surv,
            monthly_dependents=dep,
            family_role=None,
            care_child_person_id=None,
            worker_type=kind,
            full_benefit=full,
            claim_factor=factor,
            first_paid_year=paid_from,
            claim_state="paid"
            if own
            else ("never" if r["age"] >= 70 else "not_yet"),
            di_entitled=dis > 0,
            di_conversion_year=converted,
            di_recovery_year=None,
            reports_disability=r["ill"],
            source_year=r["source_year"],
            two_benefits_possible=r["reasons"][0] != 0 and r["reasons"][1] != 0,
            support_clone_index=r["clone"],
            **{f"partner_{c}": None for c in RECORD},
        )
    homes = {}
    for p in people.values():
        homes.setdefault(p["household_id"], []).append(p)
    choices = {}
    for p in people.values():
        p["family_role"], child = role(p, homes[p["household_id"]])
        if child:
            choices[p["person_id"]] = child
            p["care_child_person_id"] = min(child)
    copy_records(people)
    return people, dropped, choices


def copy_records(people):
    for p in people.values():
        if p["spouse_person_id"] is not None:
            q = people[p["spouse_person_id"]]
            for c in RECORD:
                p[f"partner_{c}"] = q[c]


# ---- a year ----------------------------------------------------------------


def year(prev, y, dead, rate, recovers, unlinked_dies, gap=2):
    """The table of y, and {(person, kind): (reason, before, after)}."""
    now = {i: dict(p) for i, p in prev.items() if i not in dead}
    for p in now.values():
        p["year"], p["age"] = y, p["age"] + 1
        mate = p["spouse_person_id"]
        gone = mate is not None and mate in dead
        if p["marital_status"] == "married" and mate is None:
            woman = p["sex"] == "female"
            theirs = p["age"] - 1 + (gap if woman else -gap)
            theirs = min(119, max(18, theirs))
            gone = unlinked_dies(y, theirs, "male" if woman else "female")
        if gone:
            p.update(
                marital_status="widowed",
                spouse_person_id=None,
                no_link_reason=None,
                partner_died_year=y,
                late_spouse_person_id=mate,
                survivor_outcome="waiting",
            )
    back, over = set(), set()
    for i, p in now.items():
        if p["di_entitled"]:
            if fra_year(p["birth_year"]) == y:
                over.add(i)
                p["di_entitled"], p["di_conversion_year"] = False, y
            elif recovers(p["age"] - 1, p["sex"]):
                back.add(i)
                p["di_entitled"], p["di_recovery_year"] = False, y
    # Raise.
    level, why = {}, {}
    for i, p in now.items():
        for c in (*PAID, "full_benefit", "partner_full_benefit"):
            if p[c] is not None:
                p[c] *= 1 + rate
        level[i] = {a: p[f"monthly_{a}"] for a in AMOUNTS}
    # The own record.
    for i in over:
        p = now[i]
        p["monthly_retirement"] += p["monthly_disability"]
        p["monthly_disability"] = 0.0
        why[i, "retirement"] = why[i, "disability"] = "converted"
        if p["worker_type"] == "disabled_worker":
            p["worker_type"] = "retired_worker"
    for i in back:
        p = now[i]
        ended, p["monthly_disability"] = p["monthly_disability"], 0.0
        why[i, "disability"] = "recovered"
        if p["monthly_retirement"] == 0:
            p.update(
                worker_type="none",
                claim_state="not_yet",
                full_benefit=None,
                claim_factor=None,
            )
        if p["family_role"] == "carer" or (
            p["family_role"] == "adult" and p["age"] >= 60
        ):
            for a in ("survivors", "dependents"):
                if p[f"monthly_{a}"] > 0:
                    p[f"monthly_{a}"] += ended
                    why[i, a] = "own_ended"
                    break
    # On somebody else's record.
    homes = {}
    for p in now.values():
        homes.setdefault(p["household_id"], []).append(p)

    def stop(p, a, reason):
        if p[f"monthly_{a}"] > 0:
            p[f"monthly_{a}"] = 0.0
            why[p["person_id"], a] = reason

    lost = {}
    for i, p in now.items():
        home = homes[p["household_id"]]
        if p["family_role"] == "child" and p["age"] >= 18:
            if p["reports_disability"]:
                p["family_role"] = "adult_child"
            else:
                stop(p, "survivors", "reached_18")
                stop(p, "dependents", "reached_18")
        if p["family_role"] in ("child", "adult_child"):
            if any(q["person_id"] in back for q in home) and not any(
                q["monthly_retirement"] + q["monthly_disability"] > 0
                or (WIDOWED_AT_HOME and q["partner_died_year"] is not None)
                for q in home
            ):
                stop(p, "dependents", "worker_not_paid")
        if p["family_role"] == "carer":
            child = now.get(p["care_child_person_id"])
            if child is None or not (
                child["age"] < 16 or child["reports_disability"]
            ):
                young = [
                    (q["age"], q["person_id"]) for q in home if q["age"] < 16
                ]
                has = p["monthly_survivors"] > 0
                if young:
                    p["care_child_person_id"] = min(young)[1]
                elif p["age"] >= 62 or (
                    has
                    and (
                        p["age"] >= 60
                        or (p["age"] >= 50 and p["reports_disability"])
                    )
                ):
                    p["family_role"] = "adult"
                else:
                    stop(p, "survivors", "no_child_under_16")
                    stop(p, "dependents", "no_child_under_16")
        if p["family_role"] in ("adult", "carer"):
            mate = p["spouse_person_id"]
            if p["partner_died_year"] == y:
                lost[i] = p["monthly_dependents"]
                stop(p, "dependents", "worker_died")
            elif mate in back and now[mate]["monthly_retirement"] == 0:
                stop(p, "dependents", "worker_not_paid")
    # New widows and widowers.
    for i, p in now.items():
        if p["survivor_outcome"] in (
            "waiting",
            "own_is_larger",
            "earlier_is_larger",
        ):
            had = p["monthly_survivors"]
            gets, says = widows(p)
            if says == "started":
                p["family_role"] = "adult"
            if gets != had:
                why[i, "survivors"] = "widowed"
            floor = had + lost.get(i, 0.0)
            if p["age"] >= 60 and lost.get(i, 0.0) > 0 and gets < floor:
                gets = floor
                p["family_role"] = "adult"
                why[i, "survivors"] = "kept"
            p["monthly_survivors"], p["survivor_outcome"] = gets, says
    changes = {}
    for i, p in now.items():
        if p["monthly_survivors"] == 0 and p["monthly_dependents"] == 0:
            p["family_role"] = "none"
        if p["family_role"] != "carer":
            p["care_child_person_id"] = None
        own = p["monthly_retirement"] + p["monthly_disability"]
        assert (p["claim_state"] == "paid") == (own > 0), p
        for a in AMOUNTS:
            if p[f"monthly_{a}"] != level[i][a]:
                changes[i, a] = (why[i, a], level[i][a], p[f"monthly_{a}"])
    copy_records(now)
    return now, changes
