"""A recovery at home and a child's amount, through the real steps."""
import contextlib, io, sys
from functools import partial
sys.path.insert(0, "tests/from_2024")
from stand_ins import InventedTables, listed_deaths, recovery_rates, todays_law
from populace_dynamics.from_2024 import families, in_payment, widowing
from populace_dynamics.from_2024.runner import run

# The aunt recovers in 2026: she is 62 at the end of 2025. The father dies in 2025.
PEOPLE = """
1 Fa1 1975 male   never_married disability=1600
1 Au1 1963 female never_married disability=900
1 Ch1 2014 male   never_married dependents=200
1 Su1 2014 male   never_married survivors=300
2 Fa2 1975 male   couple        disability=1600
2 Mo2 1977 female couple
2 Au2 1963 female never_married disability=900
2 Ch2 2014 male   never_married dependents=200
3 Fa3 1975 male   never_married disability=1600
3 Gr3 1940 male   widowed       retirement=700
3 Au3 1963 female never_married disability=900
3 Ch3 2014 male   never_married dependents=200
"""
names = [l.split()[1] for l in PEOPLE.strip().splitlines()]
number = {n: i for i, n in enumerate(names, 1)}
with contextlib.redirect_stdout(io.StringIO()):
    done = run(
        families._table(PEOPLE), tables=InventedTables({2024: 2, 2025: 3, 2026: 5}),
        death_step=partial(listed_deaths, deaths={2025: [number[n] for n in names if n.startswith("Fa")]}),
        mark_deaths=widowing.mark_deaths, marriage_step=widowing.marriage_step, pay=in_payment.pay, new_widow=widowing.new_widow,
        params=todays_law(), di_rates=recovery_rates(women=[62]), seed=0,
    )
got = {n: [round(float(t.set_index("person_id").loc[number[n], c]), 2) for t in done.tables.values()]
       for n, c in (("Ch1", "monthly_dependents"), ("Su1", "monthly_survivors"), ("Ch2", "monthly_dependents"), ("Ch3", "monthly_dependents"))}
print(got)
# 200 x 1.02 = 204, x 1.03 = 210.12, x 1.05 = 220.63 (220.626); 300: 306, 315.18, 330.94 (330.939)
on, off = [200, 204, 210.12, 220.63], [200, 204, 0, 0]
want = {"Ch1": off, "Su1": [300, 306, 315.18, 330.94], "Ch2": on, "Ch3": on}
print("as the printed list says" if got == want else f"DIFFERENT, wanted {want}")
sys.exit(got != want)
