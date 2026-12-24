"""Invented people through stand-ins for the other steps."""
import time; t = time.time()
from fin import *
from f1_eight import show
import fin
rows = [
 P(1, 1950, "male", 1, "married", 2, ret=1000.10, factor=1.0), P(2, 1950, "female", 1, "married", 1, ret=1000.10, factor=1.0),   # equal amounts, he dies 2025
 P(3, 1963, "female", 2, "married", 4, dis=300., dep=200., role="adult"), P(4, 1950, "male", 2, "married", 3, ret=1200., factor=1.0),   # her own ends 2026, husband lives
 P(5, 1963, "female", 3, "married", None, "separated", dis=300., dep=200., role="adult"),                                          # her own ends in the year in which the unlinked husband dies
 P(6, 1983, "male", 4), P(7, 2004, "female", 5, dep=350., role="adult_child", reports=True), P(8, 1975, "male", 5, dis=900.),     # adult child, father recovers 2026
 P(9, 1950, "male", 6, "married", 10), P(10, 1951, "female", 6, "married", 9, dep=500.),                                           # husband without an amount dies 2026
 P(11, 1980, "female", 7, "married", 12, dep=250., role="carer", child=13), P(12, 1960, "male", 7, "married", 11, ret=900., factor=0.8), P(13, 2016, "male", 7, dep=250., role="child"),  # carer of 45, husband dies 2025
 P(14, 1966, "female", 8, "widowed", sur=450., role="carer", child=15), P(15, 2009, "male", 8, sur=500., role="child", reports=True),       # disabled child of 16
 P(16, 1963, "female", 9, "married", 17, dis=1400.), P(17, 1950, "male", 9, "married", 16, ret=1300., factor=1.0),                  # own is larger in 2025, ends in 2026
 P(18, 1963, "female", 10, "married", 19, dis=700.), P(19, 1950, "male", 10, "married", 18, ret=1300., factor=1.0),                 # both in 2026: own ends, he dies
 P(20, 1948, "male", 11, "married", 21, ret=1000., factor=1.0), P(21, 1950, "female", 11, "married", 20, ret=200., factor=1.0, sur=900.),   # an earlier survivors' amount
 P(22, 1948, "male", 12, "married", 23, ret=1400., factor=1.0), P(23, 1950, "female", 12, "married", 22, ret=1500., factor=1.0, dep=100.),  # the file's amounts don't fit together, he dies 2025
 P(24, 1948, "male", 13, "married", 25, ret=1400., factor=1.0), P(25, 1950, "female", 13, "married", 24, ret=700., factor=1.0, dep=900.),   # the same, and his record pays something
]
tb = Tables({(2026, 64, "male")}); tabs, ch = run2(table(rows), tables=tb, death_step=from_list({2025: {1, 12, 17, 20, 22, 24}, 2026: {9, 19}}), di_rates=rates_with([("female", 62), ("male", 50)])); explained(tabs, ch, tb.increase)
for i, n in {2: "equal amounts", 3: "own ends, dep. go on", 5: "own ends, unlinked husband dies", 7: "adult child, father recovers", 10: "husband unpaid", 11: "carer of 45", 14: "disabled child in care", 16: "own larger, then ends", 18: "own ends as he dies", 21: "earlier amount", 23: "odd amounts, own larger", 25: "odd amounts, started"}.items(): print(f"{n:32s}", show(tabs, i))
for y, c in ch.items(): print(y, "; ".join(f"{a} {k} {r} {b:.2f}>{z:.2f}" for a, k, r, b, z in zip(c["person_id"], c["kind"], c["reason"], c["before"], c["after"])))
fin.new_widow2 = None
flip, _ = run2(table(rows[:2]), tables=tb, death_step=from_list({2025: {1}}), new_widow=lambda r, params: widow_rule(r, params), di_rates=rates_with([]))
print("without the half cent:", show(flip, 2), [float(f.set_index("person_id").at[2, "monthly_survivors"]) for f in flip])
# stand-ins for builder 1: do nothing, or do the least
def idle(f, c, r, **k): k["changes"][c.year] = None; return f
def least(f, c, r, **k):
    f = f.copy(); up = is_year(f["di_conversion_year"], c.year); off = is_year(f["di_recovery_year"], c.year)
    f.loc[up, "monthly_retirement"] += f.loc[up, "monthly_disability"]; f.loc[up | off, "monthly_disability"] = 0.0
    f.loc[off, "claim_state"] = "not_yet"; f.loc[off, ["full_benefit", "claim_factor"]] = np.nan; k["changes"][c.year] = None; return f
def widows(f, c, r, **k):
    s = f[["person_id", "year", *COUPLE]].copy(); gone = s["spouse_person_id"].notna() & ~s["spouse_person_id"].isin(set(s["person_id"]))
    s.loc[gone, "late_spouse_person_id"] = s.loc[gone, "spouse_person_id"]; s.loc[gone, "spouse_person_id"] = pd.NA; s.loc[gone, "marital_status"] = "widowed"; s.loc[gone, "survivor_outcome"] = "waiting"
    return MaritalStepResult(sim_years=s, births=pd.DataFrame({"parent_person_id": pd.Series(dtype="int64"), "birth_year": pd.Series(dtype="int64")}))
def same(f, c, r, **k): return MaritalStepResult(sim_years=f[["person_id", "year", *COUPLE]].copy(), births=pd.DataFrame({"parent_person_id": pd.Series(dtype="int64"), "birth_year": pd.Series(dtype="int64")}))
few = [P(1, 1950, "male", 1, "married", 2, ret=1000., factor=1.0), P(2, 1950, "female", 1, "married", 1), P(3, 1959, "male", 2, dis=900.), P(4, 1975, "male", 3, dis=900.)]
for name, p, m in (("nothing", idle, same), ("pay does the least, marriage nothing", least, same), ("both do the least", least, widows)):
    try:
        tabs, _ = run2(table(few), tables=tb, death_step=from_list({2025: {1}}), di_rates=rates_with([("male", 50)]), pay=p, marriage_step=m); w = tabs[1].set_index("person_id").loc[2]
        print("stand-ins,", name, ": runs;", w["marital_status"], int(w["late_spouse_person_id"]), w["partner_full_benefit"])
    except Exception as e: print("stand-ins,", name, ":", type(e).__name__, str(e)[:110])
print(round(time.time() - t, 2), "s")
