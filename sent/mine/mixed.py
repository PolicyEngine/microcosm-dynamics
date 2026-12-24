"""The people and the stock in two orders."""
import sys
if "--here" in sys.argv: import env
import bridge, drawn
import pandas as pd
from populace_dynamics.from_2024.start_invented import first_table
from populace_dynamics.from_2024.columns import check_table, copy_partners
from populace_dynamics.starting_stock.assembly import assemble_starting_stock
R = lambda i, age, m: dict(id=i, home=i, female=True, age=age, code=4, spouse=None, source_year=2024, annual=(0.0, 0.0, 12.0 * m, 0.0), claim_age=None, ill=False, weight=1.0, pay=0.0, reasons=(0, 0), clone=0)
persons = bridge.person_table(bridge.raw_tables([R(1, 40, 100.0), R(2, 75, 900.0)]))
def stock(p):
    return assemble_starting_stock(p, payment_year=2024, cola_rates={}, params=bridge.PARAMS, award_shares=lambda *_: {}, age_shares=lambda *_: {}, seed=0)
turned = persons.sort_values("person_id", ascending=False).reset_index(drop=True)
for name, s in (("same order", stock(persons)), ("stock in another order", stock(turned))):
    table, _ = first_table(persons, s, bridge.PARAMS.fra_months)
    check_table(copy_partners(table))
    print(name, table[["person_id", "age", "monthly_survivors"]].values.tolist())
spoiled = copy_partners(table).assign(person_id=5, sex="x")
try: check_table(spoiled)
except ValueError as e: print("a repeated number and a wrong code:", e)
from populace_dynamics.from_2024 import families, runner
print("Cora:", drawn.quiet(families.worked_example(), drawn.RATES, {y: set() for y in bridge.YEARS}, set(), set(), lambda *_: False).tables[2027].set_index("person_id").loc[4, ["age", "monthly_dependents", "partner_claim_state"]].tolist())
print([l for l in runner.LEFT_OUT.splitlines() if "claim" in l or "spouse" in l])
