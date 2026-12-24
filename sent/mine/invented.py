"""The project's own invented file, and what law.py makes of the same rows."""
import sys

if "--here" in sys.argv:
    import env
from collections import Counter

import bridge
import drawn
import law

from populace_dynamics.frame_start.invented import draw_invented_frame
from populace_dynamics.from_2024.start_invented import invented_start, person_table

n, seed = int(sys.argv[1]), 11
table, dropped = invented_start(n, seed, bridge.PARAMS)
file = person_table(draw_invented_frame(n_households=n, seed=seed)).to_dict("records")
of = table.set_index("person_id").to_dict("index")
none = lambda x: None if x is None or x != x or str(x) == "<NA>" else int(x)
rows, odd = [], 0
for r in file:
    p = of[r["person_id"]]
    first = none(p["first_paid_year"])
    band = {80: range(80, 85), 85: range(85, 96)}.get(int(r["age"]), [int(r["age"])])
    odd += p["age"] not in band
    rows.append(dict(
        id=r["person_id"], home=r["household_id"], female=bool(r["is_female"]), age=p["age"], code=int(r["cps_marital_code"]),
        spouse=none(r["spouse_person_id"]), source_year=r["source_year"],
        annual=tuple(r[f"social_security_{k}"] for k in law.AMOUNTS),
        claim_age=None if first is None else first - p["birth_year"],
        ill=bool(r["is_disabled"]), weight=r["person_weight"], pay=r["employment_income"] + r["self_employment_income"],
        reasons=(r["cps_ss_reason_1"], r["cps_ss_reason_2"]), clone=r["support_clone_index"]))
drawn.LEVEL = {2022: 1.0, 2023: 1.0, 2024: 1.0}
retired = [r for r in rows if r["claim_age"]]
print(len(rows), "people,", odd, "outside their band of ages; claims", dict(sorted(Counter(r["claim_age"] for r in retired).items())))
late = [r for r in rows if r["age"] >= 62 and r["annual"][0] > 0 and not r["annual"][1] and r["claim_age"] is None]
dead = drawn.deaths(rows)
mine, changes, mine_dropped, _ = drawn.project(rows, dead)
done = drawn.quiet(table, drawn.RATES, dead, drawn.WOMEN, drawn.MEN, drawn.chance, links_dropped=dropped)
a, k = bridge.differences(done.tables, mine)
b, m = bridge.change_differences(done.changes, changes)
print(f"{k} cells, {len(a)} differ; {m} changes, {len(b)} differ; dropped {dropped}, {mine_dropped}; no claim age: {len(late)}")
for d in a[:10] + b[:10]:
    print("  ", d)
sys.exit(bool(a or b or odd or late))
