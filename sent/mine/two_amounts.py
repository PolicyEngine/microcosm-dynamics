"""What the runner paid before it refused such a row. Everybody is invented."""
import sys
from functools import partial

sys.path.insert(0, "tests/from_2024")
from from_2024_figures import InventedTables, listed_deaths, recovery_rates, todays_law

from populace_dynamics.from_2024.families import NUMBERS, worked_example
from populace_dynamics.from_2024.in_payment import pay
from populace_dynamics.from_2024.runner import run
from populace_dynamics.from_2024.widowing import mark_deaths, marriage_step, new_widow

hugo, hilda = NUMBERS["Hugo"], NUMBERS["Hilda"]
first = worked_example()
first = first[first["person_id"].isin([hugo, hilda])].reset_index(drop=True)
first.loc[first["person_id"] == hilda, ["family_role", "monthly_dependents"]] = "adult_child", 100.0
done = run(
    first, tables=InventedTables({2024: 2, 2025: 3, 2026: 5}), death_step=partial(listed_deaths, deaths={2026: [hugo]}),
    mark_deaths=mark_deaths, marriage_step=marriage_step, pay=pay, new_widow=new_widow, params=todays_law(), di_rates=recovery_rates(), seed=0,
)
for year, table in done.tables.items():
    row = table.set_index("person_id").loc[hilda]
    print("TWO", year, row["family_role"], round(row["monthly_survivors"], 2), round(row["monthly_dependents"], 2))
