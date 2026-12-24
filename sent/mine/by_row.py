"""The same rules, row by row, written by somebody else before the module."""

import numpy as np
import pandas as pd

KINDS = ["retirement", "disability", "survivors", "dependents"]
MONEY = [f"monthly_{k}" for k in KINDS]
OWN, OTHER = MONEY[:2], MONEY[2:]
AGAIN = ("waiting", "own_is_larger", "earlier_is_larger")


def is_year(col, y):
    return col.eq(y).fillna(False).astype(bool)


def adult_right(r):
    return r["age"] >= 62 or (
        r["monthly_survivors"] > 0
        and (r["age"] >= 60 or (r["age"] >= 50 and bool(r["reports_disability"])))
    )


def pay2(frame, context, rng, *, increase, new_widow, changes):
    y = int(context.year); f = frame.copy(); up = 1 + increase(y - 1); why = {}; ended = {}
    f[[*MONEY, "full_benefit", "partner_full_benefit"]] *= up; raised = f[MONEY].copy()                                  # 1
    def put(i, kind, after, reason):
        if float(f.at[i, f"monthly_{kind}"]) != after: why[(i, kind)] = reason; f.at[i, f"monthly_{kind}"] = after
    for i in f.index[is_year(f["di_conversion_year"], y)]:                                                               # 2
        put(i, "retirement", f.at[i, "monthly_retirement"] + f.at[i, "monthly_disability"], "converted"); put(i, "disability", 0.0, "converted")
        if f.at[i, "worker_type"] == "disabled_worker": f.at[i, "worker_type"] = "retired_worker"
    for i in f.index[is_year(f["di_recovery_year"], y)]:
        lost = float(f.at[i, "monthly_disability"]); put(i, "disability", 0.0, "recovered")
        if f.at[i, "monthly_retirement"] == 0:
            f.loc[i, ["worker_type", "claim_state"]] = ["none", "not_yet"]; f.loc[i, ["full_benefit", "claim_factor"]] = np.nan
        role = f.at[i, "family_role"]
        if role == "carer" or (role == "adult" and f.at[i, "age"] >= 60):
            for kind in ("survivors", "dependents"):
                if f.at[i, f"monthly_{kind}"] > 0: put(i, kind, float(f.at[i, f"monthly_{kind}"]) + lost, "own_ended"); break
    by = f.set_index("person_id")
    for i in f.index[f["family_role"].isin(["child", "adult_child"])]:                                                   # 3
        r = f.loc[i]
        if r["family_role"] == "child" and r["age"] >= 18:
            if r["reports_disability"]: f.at[i, "family_role"] = "adult_child"
            else:
                for k in ("survivors", "dependents"): put(i, k, 0.0, "reached_18")
        if f.at[i, "monthly_dependents"] > 0:
            home = f[f["household_id"] == r["household_id"]]
            if is_year(home["di_recovery_year"], y).any() and home["partner_died_year"].isna().all() and not (home[OWN].sum(axis=1) > 0).any(): put(i, "dependents", 0.0, "worker_not_paid")
    for i in f.index[f["family_role"].eq("carer")]:
        r = f.loc[i]; c = r["care_child_person_id"]
        if c in by.index and (by.at[c, "age"] < 16 or by.at[c, "reports_disability"]): continue
        young = f[(f["household_id"] == r["household_id"]) & (f["age"] < 16)].sort_values(["age", "person_id"])
        if len(young): f.at[i, "care_child_person_id"] = young["person_id"].iloc[0]
        elif adult_right(r): f.at[i, "family_role"] = "adult"
        else:
            for k in ("survivors", "dependents"): put(i, k, 0.0, "no_child_under_16")
    for i in f.index[f["family_role"].isin(["adult", "carer"]) & (f["monthly_dependents"] > 0)]:
        r = f.loc[i]; had = float(r["monthly_dependents"])
        if pd.notna(r["partner_died_year"]) and r["partner_died_year"] == y: ended[i] = had; put(i, "dependents", 0.0, "worker_died")
        elif pd.notna(r["spouse_person_id"]):
            w = by.loc[r["spouse_person_id"]]
            if pd.notna(w["di_recovery_year"]) and w["di_recovery_year"] == y and w["monthly_retirement"] == 0: put(i, "dependents", 0.0, "worker_not_paid")
    for i in f.index[f["survivor_outcome"].isin(AGAIN)]:                                                                 # 4
        had = float(f.at[i, "monthly_survivors"]); amount, outcome = new_widow(f.loc[i]); f.at[i, "survivor_outcome"] = outcome; put(i, "survivors", amount, "widowed")
        if outcome == "started": f.at[i, "family_role"] = "adult"
        if i in ended and f.at[i, "age"] >= 60 and had + ended[i] > f.at[i, "monthly_survivors"]:     # never less than before
            put(i, "survivors", had + ended[i], "kept"); f.at[i, "family_role"] = "adult"
    f.loc[f[OTHER].sum(axis=1).eq(0), "family_role"] = "none"                                                            # 5
    f.loc[f["family_role"].ne("carer"), "care_child_person_id"] = pd.NA
    log = [(int(f.at[i, "person_id"]), y, k, why[(i, k)], float(raised.at[i, f"monthly_{k}"]), float(f.at[i, f"monthly_{k}"]))
           for i in f.index for k in KINDS if raised.at[i, f"monthly_{k}"] != f.at[i, f"monthly_{k}"]]
    changes[y] = pd.DataFrame(log, columns=["person_id", "year", "kind", "reason", "before", "after"]); return f
