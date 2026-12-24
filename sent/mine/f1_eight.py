"""Invented people through stand-ins for the other steps."""
import time; t = time.time()
from fin import *
NAME = {1: "Ada", 2: "Bert", 3: "Carl", 4: "Cora", 5: "Dora", 6: "Dirk", 7: "Finn", 8: "Frank", 9: "Fay", 10: "Gail", 11: "Gabe", 12: "Gus", 13: "Gwen", 14: "Hugo", 15: "Hilda", 16: "Ines", 17: "Ivo", 18: "Jo", 19: "Edna", 20: "Edgar", 21: "Lena", 22: "Leo", 23: "Wilma", 24: "Walt"}
ROWS = [P(1, 1951, "female", 1, "married", 2, dep=700.), P(2, 1949, "male", 1, "married", 1, ret=1600., factor=0.8),
 P(3, 1959, "male", 2, "married", 4, dis=1500.), P(4, 1962, "female", 2, "married", 3),
 P(5, 1963, "female", 3, "married", 6, dis=900.), P(6, 1950, "male", 3, "married", 5, ret=1300., factor=1.0),
 P(7, 2012, "male", 4, dep=400., role="child"), P(8, 1975, "male", 4, "married", 9, dis=1600.), P(9, 1977, "female", 4, "married", 8, dep=400., role="carer", child=7),
 P(10, 1980, "female", 5, "widowed", sur=900., role="carer", child=13), P(11, 2007, "male", 5, sur=900., role="child"), P(12, 2014, "male", 5, sur=900., role="child"), P(13, 2016, "female", 5, sur=900., role="child"),
 P(14, 1934, "male", 6, "married", 15, ret=2000., factor=1.0), P(15, 1958, "female", 6, "married", 14),
 P(16, 1948, "female", 7, "married", None, "separated", dep=650.), P(17, 1946, "male", 8, "married", None, "separated", ret=1500., factor=1.0),
 P(18, 1945, "female", 9, "widowed", ret=900., factor=0.9, sur=400.),
 P(19, 1962, "female", 10, "married", 20, ret=1100., factor=0.7), P(20, 1950, "male", 10, "married", 19, ret=1300., factor=1.0),
 P(21, 1969, "female", 11, "widowed", sur=800., role="adult", reports=True), P(22, 2010, "male", 11),
 P(23, 1966, "female", 12, "married", 24), P(24, 1950, "male", 12, "married", 23, ret=1500., factor=1.0)]
DEATHS = {2025: {1, 2, 6, 13, 20, 24}, 2026: {14}, 2027: {3}}
RECOVER = [("female", 62), ("male", 50)]          # Dora and Frank, by their age at the end of 2025
def show(tabs, i):
    out = []
    for f in tabs:
        r = f[f["person_id"] == i]
        if r.empty: out.append("no row"); continue
        r = r.iloc[0]; s = " + ".join(f"{k[8:11]} {r[k]:.2f}" for k in MONEY if r[k]) or "0"
        out.append(s + (f" [{r['survivor_outcome']}]" if pd.notna(r["survivor_outcome"]) else "") + f" ({r['family_role']})")
    return " | ".join(out)
if __name__ == "__main__":
    tb = Tables({(2026, 79, "male")}); tabs, ch = run2(table(ROWS), tables=tb, death_step=from_list(DEATHS), di_rates=rates_with(RECOVER)); explained(tabs, ch, tb.increase)
    for i, n in NAME.items(): print(f"{n:6s}", show(tabs, i))
    back = {v: k for k, v in NAME.items()}
    for y, c in ch.items(): print(y, "; ".join(f"{NAME[a]} {k} {r} {b:.2f}>{z:.2f}" for a, k, r, b, z in zip(c["person_id"], c["kind"], c["reason"], c["before"], c["after"])))
    last = tabs[2].set_index("person_id"); print("care child 2026:", {NAME[i]: last.at[i, "care_child_person_id"] for i in (9, 10, 21)}, "| asked:", sorted(set(tb.asked)))
    from populace_dynamics.engine import di_entitlement_rates as d; print("basis of the package's disability rates:", d.load_di_entitlement_rates().spec.termination_basis)
    print(round(time.time() - t, 2), "s")
