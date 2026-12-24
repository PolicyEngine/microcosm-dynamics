"""My own reading of the rules, in plain Python, for one household at a time.

Written from the interface page and the law, with exact fractions. It knows
nothing of the package. A person is a dict; a household is a list of them.
"""

from fractions import Fraction as F

CENT = F(1, 100)
AMOUNTS = ("ret", "dis", "surv", "dep")
ASKED = ("waiting", "own_is_larger", "earlier_is_larger")


def worker_full_age(born):
    """Months of the full retirement age, 416(l), by year of birth."""
    if born <= 1937:
        return 780
    if born <= 1942:
        return 780 + 2 * (born - 1937)
    if born <= 1954:
        return 792
    return min(804, 792 + 2 * (born - 1954))


def survivor_full_age(born):
    """The same for a widow or widower: two years of birth later."""
    if born <= 1939:
        return 780
    if born <= 1944:
        return 780 + 2 * (born - 1939)
    if born <= 1956:
        return 792
    return min(804, 792 + 2 * (born - 1956))


def full_age_year(born):
    """The year in which somebody born in July reaches full age."""
    return born + (6 + worker_full_age(born)) // 12


def widows_benefit(full, factor, born, age, disability=F(0)):
    """402(e): the whole benefit, before the own one is taken off.

    402(q)(3)(C): the part that an own disability benefit covers isn't cut.
    """
    span = survivor_full_age(born) - 720
    early = min(span, max(0, survivor_full_age(born) - 12 * age))
    basis = full * max(F(1), factor)
    spared = min(basis, disability)
    amount = spared + (basis - spared) * (1 - F(285, 1000) * early / span)
    if factor < 1:
        amount = min(amount, max(full * factor, full * F(825, 1000)))
    return amount


def answer(p):
    """(survivors' amount, outcome) for somebody widowed in the run."""
    if p["late"] is None:
        return p["surv"], "no_link"
    if p["p_state"] != "paid":
        return p["surv"], "partner_not_paid"
    if p["p_full"] is None:
        return p["surv"], "no_full_benefit"
    if p["age"] < 60:
        return p["surv"], "waiting"
    own = p["ret"] + p["dis"]
    whole = widows_benefit(p["p_full"], p["p_factor"], p["born"], p["age"], p["dis"])
    if whole - own < CENT:
        return p["surv"], "own_is_larger"
    if whole - own - p["surv"] < CENT:
        return p["surv"], "earlier_is_larger"
    return whole - own, "started"


def own(p):
    return p["ret"] + p["dis"]


def step(home, year, rise, dead, recovers, partner_dies, gap=2):
    """One year for one household. Returns the living and the changes."""
    living = [dict(p) for p in home if p["id"] not in dead]
    by_id = {p["id"]: p for p in living}
    for p in living:
        was = p["age"]
        p["age"] += 1
        if p["status"] == "married":
            if p["spouse"] is not None:
                if p["spouse"] in dead:
                    p["late"], p["spouse"] = p["spouse"], None
                    p.update(status="widowed", died=year, out="waiting")
            else:
                woman = p["sex"] == "female"
                other = min(119, max(18, was + gap if woman else was - gap))
                if partner_dies(year, other, "male" if woman else "female"):
                    p.update(status="widowed", died=year, out="waiting")
                    p["why"] = None
    converts, stops = set(), set()
    for p in living:
        if p["di"]:
            if full_age_year(p["born"]) == year:
                converts.add(p["id"])
                p["di"] = False
            elif recovers(p["sex"], p["age"] - 1):
                stops.add(p["id"])
                p["di"] = False
    # 1. Raise.
    for p in living:
        for name in (*AMOUNTS, "full", "p_full"):
            if p[name] is not None:
                p[name] *= 1 + rise
    raised = {p["id"]: {name: p[name] for name in AMOUNTS} for p in living}
    reason = {}
    # 2. The own record.
    for p in living:
        if p["id"] in converts:
            p["ret"], p["dis"] = p["ret"] + p["dis"], F(0)
            reason[p["id"], "ret"] = reason[p["id"], "dis"] = "converted"
            if p["type"] == "disabled_worker":
                p["type"] = "retired_worker"
        if p["id"] in stops:
            ended, p["dis"] = p["dis"], F(0)
            reason[p["id"], "dis"] = "recovered"
            if p["ret"] == 0:
                p.update(type="none", state="not_yet", full=None, factor=None)
            if p["out"] == "started":
                # The whole benefit, cut as at the start, if that is more.
                at = max(60, p["died"] - p["born"])
                now = widows_benefit(p["p_full"], p["p_factor"], p["born"], at) - p["ret"]
                if now - p["surv"] >= CENT:
                    p["surv"] = now
                    reason[p["id"], "surv"] = "own_ended"
            elif p["role"] == "carer" or (
                p["role"] == "adult" and p["age"] >= 60
            ):
                name = "surv" if p["surv"] > 0 else "dep"
                if p[name] > 0:
                    p[name] += ended
                    reason[p["id"], name] = "own_ended"
    # 3. On somebody else's record.
    # Somebody who lost a partner in the run stands for a dead parent.
    lost_worker = bool(stops) and not any(
        own(p) > 0 or p["died"] is not None for p in living
    )
    ended_dep = {}
    for p in living:
        if p["role"] == "child" and p["age"] >= 18:
            if p["disabled"]:
                p["role"] = "adult_child"
            else:
                for name in ("surv", "dep"):
                    p[name] = F(0)
                    reason[p["id"], name] = "reached_18"
        # An amount that ended at 18 isn't touched again by a recovery.
        if (
            p["role"] in ("child", "adult_child")
            and lost_worker
            and p["dep"] > 0
        ):
            p["dep"] = F(0)
            reason[p["id"], "dep"] = "worker_not_paid"
        if p["role"] == "carer":
            child = by_id.get(p["care"])
            if child is None or not (child["age"] < 16 or child["disabled"]):
                young = [
                    (c["age"], c["id"])
                    for c in living
                    if c["age"] < 16 and c["id"] != p["id"]
                ]
                if young:
                    p["care"] = min(young)[1]
                elif (
                    p["age"] >= 62
                    or (p["surv"] > 0 and p["age"] >= 60)
                    or (p["surv"] > 0 and p["disabled"] and p["age"] >= 50)
                ):
                    p["role"], p["care"] = "adult", None
                else:
                    for name in ("surv", "dep"):
                        p[name] = F(0)
                        reason[p["id"], name] = "no_child_under_16"
        if p["role"] in ("adult", "carer"):
            spouse = by_id.get(p["spouse"])
            why = None
            if p["died"] == year:
                why = "worker_died"
            elif (
                spouse is not None
                and spouse["id"] in stops
                and spouse["ret"] == 0
            ):
                why = "worker_not_paid"
            if why and p["dep"] > 0:
                if why == "worker_died":
                    ended_dep[p["id"]] = p["dep"]
                p["dep"] = F(0)
                reason[p["id"], "dep"] = why
    # 4. New widows and widowers.
    for p in living:
        if p["out"] in ASKED:
            floor = p["surv"] + ended_dep.get(p["id"], F(0))
            amount, p["out"] = answer(p)
            if amount != p["surv"]:
                reason[p["id"], "surv"] = "widowed"
            if p["out"] == "started":
                p["role"] = "adult"
            if p["id"] in ended_dep and p["age"] >= 60 and amount < floor:
                amount = floor
                p["role"] = "adult"
                reason[p["id"], "surv"] = "kept"
            p["surv"] = amount
    # 5. Close.
    changes = {}
    kinds = dict(
        ret="retirement", dis="disability", surv="survivors", dep="dependents"
    )
    for p in living:
        if p["surv"] == 0 and p["dep"] == 0:
            p["role"] = "none"
        if p["role"] != "carer":
            p["care"] = None
        for name in AMOUNTS:
            before = raised[p["id"]][name]
            if p[name] != before:
                changes[p["id"], kinds[name]] = (
                    reason.get((p["id"], name)),
                    before,
                    p[name],
                )
    # The partner's record as of this December.
    for p in living:
        spouse = by_id.get(p["spouse"])
        if spouse is not None:
            p["p_full"], p["p_factor"] = spouse["full"], spouse["factor"]
            p["p_state"], p["p_type"] = spouse["state"], spouse["type"]
    return living, changes


def start(home):
    """The first December: each living spouse's record goes to the other."""
    by_id = {p["id"]: p for p in home}
    for p in home:
        spouse = by_id.get(p["spouse"])
        for name in ("full", "factor", "state", "type"):
            p[f"p_{name}"] = spouse[name] if spouse else None
    return home
