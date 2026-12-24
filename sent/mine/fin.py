"""Invented people through stand-ins for the other steps."""
from proto import *
from proto import new_widow as widow_rule
P, OWN, OTHER = person, ["monthly_retirement", "monthly_disability"], ["monthly_survivors", "monthly_dependents"]
AGAIN = ("waiting", "own_is_larger", "earlier_is_larger")
from populace_dynamics.engine.di_entitlement_rates import SEXES  # female first
NOTHING = ("no_link", "partner_not_paid", "no_full_benefit")

def is_year(col, y): return col.eq(y).fillna(False).astype(bool)

def adult_right(r):
    return r["age"] >= 62 or (r["monthly_survivors"] > 0 and (r["age"] >= 60 or (r["age"] >= 50 and bool(r["reports_disability"]))))

def new_widow2(row, params, cent=0.01):
    earlier = float(row["monthly_survivors"]); amount, outcome = widow_rule(row, params)
    if outcome == "started" and amount < cent: return earlier, "own_is_larger"       # equal, or less than a cent more
    if outcome == "started" and amount - earlier < cent: return earlier, "earlier_is_larger"
    return amount, outcome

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
            if is_year(home["di_recovery_year"], y).any() and not (home[OWN].sum(axis=1) > 0).any(): put(i, "dependents", 0.0, "worker_not_paid")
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

def check2(f):
    check(f); by = f.set_index("person_id"); bad = []
    for r in f.itertuples():
        if pd.notna(r.spouse_person_id) and r.spouse_person_id == r.person_id: bad.append((r.person_id, "linked to oneself"))
        if pd.notna(r.no_link_reason) and (r.marital_status != "married" or pd.notna(r.spouse_person_id)): bad.append((r.person_id, "reason"))
        c = r.care_child_person_id
        if (r.family_role == "carer") != pd.notna(c): bad.append((r.person_id, "carer"))
        elif pd.notna(c) and (c not in by.index or by.at[c, "household_id"] != r.household_id): bad.append((r.person_id, "child elsewhere"))
    if bad: raise ValueError(bad)

def explained(tables, changes, increase):
    """The identity, with the dead partner's record."""
    for a, b in zip(tables, tables[1:]):
        y = int(b["year"].iloc[0]); up = 1 + increase(y - 1); A = a.set_index("person_id").loc[b["person_id"]]; B = b.set_index("person_id"); L = changes[y].set_index(["person_id", "kind"])
        assert L.index.is_unique
        for k in KINDS:
            want = A[f"monthly_{k}"] * up; got = B[f"monthly_{k}"]
            for i in B.index:
                if (i, k) in L.index: assert np.isclose(L.at[(i, k), "before"], want[i]) and L.at[(i, k), "after"] == got[i], (i, k, y)
                else: assert np.isclose(got[i], want[i]), (i, k, y, want[i], got[i])
        w = B["late_spouse_person_id"].notna()
        assert np.allclose(B.loc[w, "partner_full_benefit"].astype(float), A.loc[w, "partner_full_benefit"].astype(float) * up, equal_nan=True), "partner_full_benefit"

class Tables:
    """What the example hands to `run` in place of piece 2's object."""
    def __init__(self, dead=()): self.dead, self.asked = set(dead), []
    def increase(self, y): return RISE[y]
    def death_rate(self, y, age, sex): self.asked.append((y, age, sex)); return 1.0 if (y, age, sex) in self.dead else 0.0

def rates_with(recover):
    r = di_rates(); at = r.recovery_attained.copy()
    for sex, age in recover: at[SEXES.index(sex), age] = 1.0
    return replace(r, recovery_attained=at)

def from_list(deaths):
    def step(frame, context, rng): return frame.loc[~frame["person_id"].isin(deaths.get(context.year, ()))].reset_index(drop=True)
    return step

def run2(first, *, tables, death_step, mark_deaths=mark_deaths, marriage_step=marriage_step, pay=pay2, new_widow=new_widow2, params=PARAMS, di_rates, seed=1, last=2027, partner_age_gap=2):
    changes = {}
    def close(f, context=None, marital=None, rng=None): f = copy_partners(f); check2(f); return f
    mods = PeriodModules(initialize=lambda f: close(prepare_opening_di_state(f, rates=di_rates, fra_schedule=params.fra_months)),
        mortality=lambda f, c, r: mark_deaths(f, death_step(f, c, r), c.year), aging=advance_age,
        marital_core=partial(marriage_step, death_rate=tables.death_rate, gap=partner_age_gap), fertility=copy_marriage,
        disability=partial(apply_di_entitlement, rates=di_rates, fra_schedule=params.fra_months), earnings=lambda f, c, r: f,
        claiming=partial(pay, increase=tables.increase, new_widow=partial(new_widow, params=params), changes=changes), household_composition=close)
    res = run_gate(first, mods, GateRunRequest(horizon=last, draw_index=seed, start_year=2024)); return res.projection.slices, changes
