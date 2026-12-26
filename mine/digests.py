"""Compare the plans of the old and the new module on invented people."""
from dataclasses import fields

import test_immigration_gate_cells as t

from populace_dynamics.open_population import immigration_gate_cells as new
from populace_dynamics.open_population import old_cells as old


def as_old(rule):
    values = {f.name: getattr(rule, f.name) for f in fields(rule)}
    values["pooling"] = old.Pooling[rule.pooling.name]
    return old.ImmigrationCellRule(**values)


def both(donors, rule, ages):
    made = []
    for module, its_rule in ((new, rule), (old, as_old(rule))):
        try:
            plan = module.plan_cells(
                donors, its_rule, age_rule=ages, seeds=(1, 2)
            )
            made.append(plan.sha256)
        except t.OpenPopulationError as error:
            made.append(str(error))
    return made


print("worked", both(t._donors(), t._RULE, t._AGES))
same = other = 0
for part in range(4):
    for _, files, rule, ages in t._drawn_sets(part):
        donors = tuple(t._acs(year, people) for year, people in files.items())
        one, two = both(donors, rule, ages)
        same += one == two
        if one != two:
            other += 1
            print("differ:", one[:90], two[:90])
print("same", same, "other", other)
