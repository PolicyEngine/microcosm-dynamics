"""check_table and check_changes against my own rules, on spoiled tables.

Usage: fuzz.py TABLES [--here]. My rules are written from the shared page's
list of what stops the run, one person at a time.
"""
import sys

if "--here" in sys.argv:
    import env
from collections import Counter
from random import Random

import bridge
import drawn
import law
import numpy as np
import pandas as pd

from populace_dynamics.from_2024.columns import COLUMNS, check_changes, check_table

CODES = {
    "sex": "female male",
    "marital_status": "never_married married divorced widowed",
    "no_link_reason": "separated spouse_absent link_missing",
    "survivor_outcome": "waiting started own_is_larger earlier_is_larger partner_not_paid no_full_benefit no_link",
    "family_role": "none adult carer child adult_child",
    "worker_type": "none retired_worker disabled_worker two_worker_amounts retirement_before_62",
    "claim_state": "paid never not_yet",
    "di_event": "opening none continuing award recovery conversion",
}
CODES = {c: v.split() for c, v in CODES.items()}
CODES["partner_worker_type"] = CODES["worker_type"]
CODES["partner_claim_state"] = CODES["claim_state"]
OPTIONAL = {"no_link_reason", "survivor_outcome", "partner_worker_type", "partner_claim_state"}


def number(x):
    return x is not None and x == x and abs(x) != float("inf")


def wrong(rows):
    """The rules that these people break."""
    said = set()
    by = {}
    for p in rows:
        if p["person_id"] in by:
            return {"repeated"}
        by[p["person_id"]] = p
    for p in rows:
        if p["age"] != p["year"] - p["birth_year"]:
            said.add("age")
        if not 0 <= p["age"] <= 120:
            said.add("age range")
        for c, codes in CODES.items():
            if p[c] is None:
                if c not in OPTIONAL:
                    said.add(f"code {c}")
            elif p[c] not in codes:
                said.add(f"code {c}")
        for c in ("weight", "earnings", *law.PAID):
            if not number(p[c]) or p[c] < 0:
                said.add(f"amount {c}")
        for c in ("full_benefit", "claim_factor", "partner_full_benefit", "partner_claim_factor"):
            if p[c] is not None and (not number(p[c]) or p[c] < 0):
                said.add(f"amount {c}")
        mate, married = p["spouse_person_id"], p["marital_status"] == "married"
        if mate is not None:
            q = by.get(mate)
            if q is None or q is p or q["spouse_person_id"] != p["person_id"] or q["marital_status"] != "married":
                said.add("link")
            else:
                for c in law.RECORD:
                    if p[f"partner_{c}"] != q[c]:
                        said.add("partner cell")
        if married and mate is None and p["no_link_reason"] is None:
            said.add("no reason")
        if p["no_link_reason"] is not None and (mate is not None or not married):
            said.add("a reason on others")
        child = p["care_child_person_id"]
        if (p["family_role"] == "carer") != (child is not None):
            said.add("care")
        if child is not None and (child not in by or by[child]["household_id"] != p["household_id"]):
            said.add("child elsewhere")
        ret, dis, surv, dep = (p[c] if number(p[c]) else float("nan") for c in law.PAID)
        if p["di_entitled"] != (dis > 0):
            said.add("entitled")
        if (p["claim_state"] == "paid") != (ret + dis > 0):
            said.add("claim state")
        if (p["family_role"] == "none") != (surv + dep == 0):
            said.add("role")
        full, factor = p["full_benefit"], p["claim_factor"]
        if (full is None) != (factor is None):
            said.add("record")
        if full is not None and factor is not None and not abs(full * factor - ret - dis) <= 1e-6:
            said.add("record")
        if (full is not None) != (p["worker_type"] in ("retired_worker", "disabled_worker")):
            said.add("record and type")
        if (p["survivor_outcome"] is None) != (p["partner_died_year"] is None):
            said.add("outcome")
    return said


def cell(luck, name, rows, p):
    """Another value of the column's type: a neighbour's, an edge or nothing."""
    kind = COLUMNS[name]
    others = [q[name] for q in rows]
    if kind == "bool":
        return not p[name]
    if kind == "object":
        return luck.choice([*CODES[name], *others, "x", None])
    if kind == "float64":
        same = p[name] or 0.0
        pool = [*others, 0.0, -0.01, same + 1e-7, same + 1e-5, same * 1.5 + 1, float("inf")]
        return luck.choice(pool + [None])
    pool = [*others, 0, 2024, 99, p["person_id"]]
    if name.endswith("person_id") and name != "person_id":
        pool += [q["person_id"] for q in rows]
    pool = [x for x in pool if x is not None]
    return luck.choice(pool + ([None] if kind == "Int64" else []))


def as_rows(table):
    out = []
    for r in table.to_dict("records"):
        out.append({c: None if x is None or x is pd.NA or x != x else x for c, x in r.items()})
    return out


def tables_check(n, luck, good):
    seen, wrong_verdicts = Counter(), 0
    for k in range(n):
        table = luck.choice(good)
        homes = luck.sample(sorted(set(table.household_id)), 3)
        small = table[table.household_id.isin(homes)].reset_index(drop=True)
        rows = as_rows(small)
        for _ in range(luck.choice([1, 1, 1, 2])):
            at, name = luck.randrange(len(rows)), luck.choice(list(COLUMNS))
            new = cell(luck, name, rows, rows[at])
            rows[at][name] = new
            missing = {"float64": np.nan, "Int64": pd.NA}.get(COLUMNS[name])
            small.loc[at, name] = missing if new is None else new
        mine = wrong(rows)
        try:
            check_table(small)
            theirs = ""
        except ValueError as error:
            theirs = str(error)
        seen["refused" if theirs else "passed"] += 1
        seen.update(mine)
        if bool(mine) != bool(theirs):
            wrong_verdicts += 1
            if wrong_verdicts < 8:
                print("   verdicts differ: mine", mine, "theirs", theirs[:200], (at, name, new))
    print(f"check_table: {n} spoiled tables, {wrong_verdicts} verdicts differ;", dict(seen))
    return wrong_verdicts


def broken(before, after, rate, changes, year):
    """The identity between two years, for everybody with a row in both."""
    listed = Counter((c["person_id"], c["kind"]) for c in changes)
    reasons = {
        "retirement": {"converted"},
        "disability": {"converted", "recovered"},
        "survivors": {"widowed", "kept", "own_ended", "reached_18", "no_child_under_16"},
        "dependents": {"worker_died", "worker_not_paid", "own_ended", "reached_18", "no_child_under_16"},
    }
    for c in changes:
        if c["year"] != year or c["reason"] not in reasons.get(c["kind"], ()):
            return True
        i = c["person_id"]
        if i not in before or i not in after:
            return True
        raised, now = before[i][f"monthly_{c['kind']}"] * (1 + rate), after[i][f"monthly_{c['kind']}"]
        if abs(raised - now) <= 1e-6 or not abs(c["before"] - raised) <= 1e-6 or not abs(c["after"] - now) <= 1e-6:
            return True
    for i in before.keys() & after.keys():
        for a in law.AMOUNTS:
            same = abs(before[i][f"monthly_{a}"] * (1 + rate) - after[i][f"monthly_{a}"]) <= 1e-6
            if listed[i, a] != (0 if same else 1):
                return True
        if after[i]["late_spouse_person_id"] is not None:
            was, now = before[i]["partner_full_benefit"], after[i]["partner_full_benefit"]
            if (was is None) != (now is None) or was is not None and abs(was * (1 + rate) - now) > 1e-6:
                return True
    return False


def changes_check(n, luck, done):
    seen, wrong_verdicts = Counter(), 0
    for k in range(n):
        year = luck.choice(bridge.YEARS)
        rate = drawn.RATES[year - 1]
        ids = set(done.tables[year].person_id)
        moved = sorted(set(done.changes[year].person_id))
        late = done.tables[year]
        late = late[late.late_spouse_person_id.notna()].person_id.tolist()
        few = {*luck.sample(moved, min(3, len(moved))), *luck.sample(sorted(ids), 4), *luck.sample(late, min(1, len(late)))}
        cut = lambda t: t[t.person_id.isin(few)].reset_index(drop=True)
        before, after, changes = cut(done.tables[year - 1]), cut(done.tables[year]), cut(done.changes[year])
        for _ in range(luck.choice([0, 1, 1, 2])):
            what = luck.choice(["after", "before", "list", "drop", "twice", "partner", "person"])
            if what in ("after", "before"):
                t = after if what == "after" else before
                at, a = luck.randrange(len(t)), luck.choice(law.AMOUNTS)
                t.loc[at, f"monthly_{a}"] = luck.choice([0.0, t.loc[at, f"monthly_{a}"] + luck.choice([1e-8, 1e-3, 5.0])])
            elif what == "partner":
                at = luck.randrange(len(after))
                after.loc[at, "partner_full_benefit"] = luck.choice([np.nan, 700.0])
            elif what == "person":
                after = after.drop(index=luck.randrange(len(after))).reset_index(drop=True)
                if not len(after):
                    after = cut(done.tables[year])
            elif len(changes):
                at = luck.randrange(len(changes))
                if what == "drop":
                    changes = changes.drop(index=at).reset_index(drop=True)
                elif what == "twice":
                    changes = pd.concat([changes, changes.iloc[[at]]], ignore_index=True)
                else:
                    name = luck.choice(["person_id", "year", "kind", "reason", "before", "after"])
                    new = {
                        "person_id": luck.choice([99, *few]),
                        "year": luck.choice([year, year - 1]),
                        "kind": luck.choice([*law.AMOUNTS, "x"]),
                        "reason": luck.choice(["converted", "kept", "worker_died", "reached_18"]),
                    }.get(name, luck.choice([0.0, 1.0, np.nan]))
                    changes.loc[at, name] = new
        by = lambda t: {r["person_id"]: r for r in as_rows(t)}
        rows = [r | {c: float("nan") if r[c] is None else r[c] for c in ("before", "after")} for r in as_rows(changes)]
        mine = broken(by(before), by(after), rate, rows, year)
        try:
            check_changes(before, after, rate, changes)
            theirs = ""
        except ValueError as error:
            theirs = str(error)
        seen["refused" if theirs else "passed"] += 1
        if mine != bool(theirs):
            wrong_verdicts += 1
            if wrong_verdicts < 8:
                print("   verdicts differ: mine", mine, "theirs", theirs[:200])
    print(f"check_changes: {n} spoiled years, {wrong_verdicts} verdicts differ;", dict(seen))
    return wrong_verdicts


if __name__ == "__main__":
    n = int(sys.argv[1])
    luck = Random(drawn.SEED)
    rows = drawn.crowd(20 if n < 500 else 300)
    done, *_, bad = drawn.compare(rows, drawn.deaths(rows), name="the tables to spoil")
    good = list(done.tables.values())
    bad = tables_check(n, luck, good) + changes_check(n // 2, luck, done) + bad
    sys.exit(bool(bad))
