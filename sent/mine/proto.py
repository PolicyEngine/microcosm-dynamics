"""Invented people through stand-ins for the other steps."""
from datetime import date
from dataclasses import replace
from functools import partial
import os
import numpy as np, pandas as pd
from populace_dynamics.engine.di_entitlement import apply_di_entitlement, prepare_opening_di_state, fra_attainment_year
from populace_dynamics.engine.di_entitlement_rates import SINGLE_YEAR_AGE_BANDS, DIEntitlementRates, DIEntitlementSpec
from populace_dynamics.engine.loop import MaritalStepResult, PeriodModules
from populace_dynamics.engine.steps import advance_age
from populace_dynamics.household import survivor_months_early
from populace_dynamics.open_population.gates import GateRunRequest, run_gate
from populace_dynamics.ss.benefits import widow_benefit
from populace_dynamics.ss.params import SSAParameters
from populace_dynamics.track_b.gross_benefits import widow_reduction_period_months

PARAMS = SSAParameters(
    nawi={y: 2800 * 1.04 ** (y - 1951) for y in range(1951, 2061)}, wage_base={1951: 1e9},
    pia_factors=(0.9, 0.32, 0.15),
    fra_months_by_birth_year=[(1900, 780), (1938, 782), (1939, 784), (1940, 786), (1941, 788), (1942, 790),
        (1943, 792), (1955, 794), (1956, 796), (1957, 798), (1958, 800), (1959, 802), (1960, 804)],
    early_monthly_rates=(5 / 900, 5 / 1200), early_first_bracket_months=36,
    delayed_credit_by_birth_year=[(1900, 0.08)], pe_us_revision="INVENTED")
RISE = {2024: 0.02, 2025: 0.03, 2026: 0.05}
KINDS = ["retirement", "disability", "survivors", "dependents"]
MONEY = [f"monthly_{k}" for k in KINDS]
RECORD = ["birth_year", "worker_type", "full_benefit", "claim_factor", "first_paid_year", "claim_state"]
COUPLE = ["marital_status", "spouse_person_id", "no_link_reason", "partner_died_year", "late_spouse_person_id", "survivor_outcome"]
INT = ["spouse_person_id", "partner_died_year", "late_spouse_person_id", "care_child_person_id", "first_paid_year", "partner_birth_year", "partner_first_paid_year"]

def person(i, born, sex, home, status="never_married", spouse=None, why=None, ret=0., dis=0., sur=0., dep=0.,
           factor=None, role=None, child=None, reports=False, converted=None):
    kind = "retired_worker" if ret or converted else "disabled_worker" if dis else "none"
    if ret and dis: kind = "two_worker_amounts"
    own = ret + dis
    factor = 1.0 if kind == "disabled_worker" or converted else factor
    full = own / factor if own and kind != "two_worker_amounts" else np.nan
    state = "paid" if own else "never" if 2024 - born >= 70 else "not_yet"
    return dict(person_id=i, household_id=home, year=2024, age=2024 - born, birth_year=born, sex=sex, weight=1.0, earnings=0.0,
        marital_status=status, spouse_person_id=spouse, no_link_reason=why, partner_died_year=None, late_spouse_person_id=None,
        survivor_outcome=None, monthly_retirement=ret, monthly_disability=dis, monthly_survivors=sur, monthly_dependents=dep,
        family_role=role or ("adult" if sur + dep else "none"), care_child_person_id=child, worker_type=kind, full_benefit=full,
        claim_factor=np.nan if factor is None or not own or kind == "two_worker_amounts" else factor,
        first_paid_year=None, claim_state=state, di_entitled=bool(dis), di_conversion_year=converted, reports_disability=reports,
        source_year=2024, two_benefits_possible=False, support_clone_index=0)

def table(rows):
    f = pd.DataFrame(rows)
    for c in RECORD: f[f"partner_{c}"] = np.nan if c in ("full_benefit", "claim_factor") else None
    for c in INT + ["di_conversion_year"]: f[c] = pd.array(f[c], dtype="Int64")
    return f

def mark_deaths(before, survivors, year):
    dead = set(before["person_id"]) - set(survivors["person_id"])
    out = survivors.copy()
    out.loc[out["spouse_person_id"].isin(dead), "partner_died_year"] = year
    return out

def marriage_step(frame, context, rng, *, death_rate, gap=2):
    s = frame[["person_id", "year", *COUPLE]].copy()
    linked = s["spouse_person_id"].notna()
    died = linked & s["partner_died_year"].eq(context.year).fillna(False).astype(bool)
    here = s["spouse_person_id"].isin(set(s["person_id"]))
    if (linked & ~here & ~died).any() or (died & here).any(): raise ValueError("a partner is missing without a death")
    s.loc[died, "late_spouse_person_id"] = s.loc[died, "spouse_person_id"]
    s.loc[died, "spouse_person_id"] = pd.NA
    alone = s["marital_status"].eq("married") & ~linked
    for i in s.index[alone]:
        r = frame.loc[i]; woman = r["sex"] == "female"
        a = min(max(r["age"] - 1 + (gap if woman else -gap), 18), 119)
        if context.person_generator("marital_core", r["person_id"]).random() < death_rate(context.year, a, "male" if woman else "female"):
            died.loc[i] = True; s.loc[i, "partner_died_year"] = context.year
    s.loc[died, "marital_status"] = "widowed"; s.loc[died, "no_link_reason"] = None; s.loc[died, "survivor_outcome"] = "waiting"
    return MaritalStepResult(sim_years=s, births=pd.DataFrame({"parent_person_id": pd.Series(dtype="int64"), "birth_year": pd.Series(dtype="int64")}))

def copy_marriage(frame, context, marital, rng):
    s = marital.sim_years.set_index("person_id"); out = frame.copy()
    for c in COUPLE: out[c] = s[c].reindex(out["person_id"]).array
    return out

def new_widow(row, params):
    earlier = float(row["monthly_survivors"])
    if pd.isna(row["late_spouse_person_id"]): return earlier, "no_link"
    if row["partner_claim_state"] != "paid": return earlier, "partner_not_paid"
    if pd.isna(row["partner_full_benefit"]): return earlier, "no_full_benefit"
    if row["age"] < 60: return earlier, "waiting"
    law = replace(params, survivor_reduction_period_months=widow_reduction_period_months(date(int(row["birth_year"]), 7, 1)))
    own = float(row["monthly_retirement"] + row["monthly_disability"])
    total = widow_benefit(own, float(row["partner_full_benefit"]), survivor_months_early(12 * int(row["age"]), law), float(row["partner_claim_factor"]), law)
    if total <= own: return earlier, "own_is_larger"
    return (total - own, "started") if total - own > earlier else (earlier, "earlier_is_larger")

def pay(frame, context, rng, *, increase, new_widow, changes):
    y = int(context.year); f = frame.copy(); up = 1 + increase(y - 1)
    f[[*MONEY, "full_benefit", "partner_full_benefit"]] *= up
    by = f.set_index("person_id"); log = []; raised = f[MONEY].copy(); why_ = {}
    def put(i, kind, after, why):
        b = float(f.at[i, f"monthly_{kind}"])
        if b != after: why_[(i, kind)] = why; f.at[i, f"monthly_{kind}"] = after
    for i in f.index:
        r = f.loc[i]; role = r["family_role"]
        if pd.notna(r["di_conversion_year"]) and r["di_conversion_year"] == y:
            put(i, "retirement", r["monthly_retirement"] + r["monthly_disability"], "converted"); put(i, "disability", 0.0, "converted")
            if r["worker_type"] == "disabled_worker": f.at[i, "worker_type"] = "retired_worker"
        if pd.notna(r["di_recovery_year"]) and r["di_recovery_year"] == y:
            put(i, "disability", 0.0, "recovered")
            if r["monthly_retirement"] == 0:
                f.loc[i, ["worker_type", "claim_state"]] = ["none", "not_yet"]; f.loc[i, ["full_benefit", "claim_factor"]] = np.nan
        if role == "child" and r["age"] >= 18:
            if r["reports_disability"]: f.at[i, "family_role"] = "adult_child"
            else:
                for k in ("survivors", "dependents"): put(i, k, 0.0, "reached_18")
        if role == "carer":
            c = r["care_child_person_id"]
            if pd.isna(c) or c not in by.index or (by.at[c, "age"] >= 16 and not by.at[c, "reports_disability"]):
                f.at[i, "care_child_person_id"] = pd.NA
                if r["age"] >= 62 or (r["age"] >= 60 and r["monthly_survivors"] > 0): f.at[i, "family_role"] = "adult"
                else:
                    for k in ("survivors", "dependents"): put(i, k, 0.0, "no_child_under_16")
        if role in ("adult", "carer") and f.at[i, "monthly_dependents"] > 0:
            if pd.notna(r["partner_died_year"]) and r["partner_died_year"] == y: put(i, "dependents", 0.0, "worker_died")
            elif pd.notna(r["spouse_person_id"]):
                w = by.loc[r["spouse_person_id"]]
                if pd.notna(w["di_recovery_year"]) and w["di_recovery_year"] == y and w["monthly_retirement"] == 0: put(i, "dependents", 0.0, "worker_not_paid")
        if f.at[i, "survivor_outcome"] == "waiting":
            amount, outcome = new_widow(f.loc[i], PARAMS); f.at[i, "survivor_outcome"] = outcome; put(i, "survivors", amount, "widowed")
            if outcome == "started": f.at[i, "family_role"] = "adult"
        if f.at[i, "monthly_survivors"] + f.at[i, "monthly_dependents"] == 0: f.at[i, "family_role"] = "none"
    for i in f.index:
        for kind in KINDS:
            b, after = float(raised.at[i, f"monthly_{kind}"]), float(f.at[i, f"monthly_{kind}"])
            if b != after: log.append((int(f.at[i, "person_id"]), y, kind, why_[(i, kind)], b, after))
    changes[y] = pd.DataFrame(log, columns=["person_id", "year", "kind", "reason", "before", "after"])
    return f

def copy_partners(frame, context=None, marital=None, rng=None):
    f = frame.copy(); by = f.set_index("person_id"); linked = f["spouse_person_id"].notna()
    for c in RECORD:
        got = by[c].reindex(f.loc[linked, "spouse_person_id"].astype("int64"))
        col = f[f"partner_{c}"].astype(object).copy(); col[linked] = got.to_numpy(dtype=object)
        f[f"partner_{c}"] = pd.array(col, dtype="Int64") if f"partner_{c}" in INT else col.astype(float) if c in ("full_benefit", "claim_factor") else col
    check(f); return f

def check(f):
    y = int(f["year"].iloc[0]); by = f.set_index("person_id"); bad = []
    assert f["person_id"].is_unique and f["year"].nunique() == 1 and (f["age"] == y - f["birth_year"]).all()
    for r in f.itertuples():
        link = pd.notna(r.spouse_person_id)
        if link:
            o = by.loc[r.spouse_person_id] if r.spouse_person_id in by.index else None
            if o is None or o["spouse_person_id"] != r.person_id or r.marital_status != "married": bad.append((r.person_id, "link"))
            else:
                for c in RECORD:
                    a, b = o[c], getattr(r, f"partner_{c}")
                    if not (pd.isna(a) and pd.isna(b)) and (pd.isna(a) or pd.isna(b) or a != b): bad.append((r.person_id, "partner_" + c))
        if (r.marital_status == "married" and not link) != pd.notna(r.no_link_reason): bad.append((r.person_id, "no_link_reason"))
        own = r.monthly_retirement + r.monthly_disability
        if (own > 0) != (r.claim_state == "paid"): bad.append((r.person_id, "claim_state"))
        if (r.monthly_disability > 0) != r.di_entitled: bad.append((r.person_id, "di_entitled"))
        if pd.notna(r.full_benefit) and abs(r.full_benefit * r.claim_factor - own) > 1e-6 * own: bad.append((r.person_id, "level"))
        if (r.family_role == "none") != (r.monthly_survivors + r.monthly_dependents == 0): bad.append((r.person_id, "role"))
        if pd.notna(r.partner_died_year) != pd.notna(r.survivor_outcome): bad.append((r.person_id, "outcome"))
    if bad: raise ValueError(f"{y}: {bad}")

def accounts(tables, changes):
    for a, b in zip(tables, tables[1:]):
        y = int(b["year"].iloc[0]); up = 1 + RISE[y - 1]; A = a.set_index("person_id"); B = b.set_index("person_id"); L = changes[y].set_index(["person_id", "kind"])
        assert L.index.is_unique
        for i in B.index:
            for k in KINDS:
                want = A.at[i, f"monthly_{k}"] * up; got = B.at[i, f"monthly_{k}"]
                if (i, k) in L.index: assert np.isclose(L.at[(i, k), "before"], want) and L.at[(i, k), "after"] == got, (i, k, y)
                else: assert np.isclose(got, want), (i, k, y, want, got)

def di_rates():
    shape = (2, len(SINGLE_YEAR_AGE_BANDS))
    return DIEntitlementRates(spec=DIEntitlementSpec(non_di_mortality="population_total"), incidence=np.zeros(shape), recovery_attained=np.zeros(shape),
        death_attained=np.full(shape, 0.25), population_reference_death=np.full(shape, 0.25), recovery_select=None, death_select=None,
        recovery_level_factor=1.0, death_level_factor=1.0)

def run(rows, deaths, last=2027, seed=1, death_rate=lambda y, a, s: 0.0, rates=None, recover=None, death_step=None):
    first = table(rows) if isinstance(rows, list) else rows; rates = rates or di_rates(); changes = {}; log = {}
    def kill(frame, context, rng):
        gone = frame["person_id"].isin(deaths.get(context.year, ())); return frame.loc[~gone].reset_index(drop=True)
    step = death_step or kill
    def di(frame, context, rng):
        out = apply_di_entitlement(frame, context, rng, rates=rates, fra_schedule=PARAMS.fra_months)
        for i in (recover or {}).get(context.year, ()):  # a scripted recovery
            m = out["person_id"] == i; out.loc[m, "di_entitled"] = False; out.loc[m, "di_recovery_year"] = context.year; out.loc[m, "di_event"] = "recovery"
        return out
    mods = PeriodModules(
        initialize=lambda f: copy_partners(prepare_opening_di_state(f, rates=rates, fra_schedule=PARAMS.fra_months)),
        mortality=lambda f, c, r: mark_deaths(f, step(f, c, r), c.year), aging=advance_age,
        marital_core=partial(marriage_step, death_rate=death_rate), fertility=copy_marriage, disability=di,
        earnings=lambda f, c, r: f, claiming=partial(pay, increase=RISE.__getitem__, new_widow=new_widow, changes=changes),
        household_composition=copy_partners)
    res = run_gate(first, mods, GateRunRequest(horizon=last, draw_index=seed, start_year=2024))
    return res, changes
