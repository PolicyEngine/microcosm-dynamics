"""Time and memory for many invented households.

Usage: big.py HOUSEHOLDS [all]. With "all" it takes the modules for payments
and widowing, otherwise the stand-ins.
"""
import resource
import sys
import time
from functools import partial
from types import SimpleNamespace

sys.path.insert(0, "tests/from_2024")
from stand_ins import (
    stand_in_mark_deaths,
    stand_in_marriage_step,
    stand_in_new_widow,
    stand_in_pay,
    todays_law,
)

from populace_dynamics.engine.di_entitlement_rates import load_di_entitlement_rates
from populace_dynamics.from_2024 import columns, runner
from populace_dynamics.from_2024.deaths import death_step
from populace_dynamics.from_2024.start_invented import invented_start
from populace_dynamics.from_2024.yearly_tables import YearlyTables

clock, spent = time.perf_counter, {}


def note(what, since):
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6
    print(f"{what}: {clock() - since:.1f} s, peak memory so far {peak:.2f} GB", flush=True)


def timed(name, step):
    def call(*args, **figures):
        since = clock()
        try:
            return step(*args, **figures)
        finally:
            spent[name] = spent.get(name, 0) + clock() - since

    return call


number = int(sys.argv[1])
since = clock()
law, rates = todays_law(), load_di_entitlement_rates()
first, dropped = invented_start(number, 1, law)
note(f"{number} households, {len(first)} people: the first table", since)
steps = stand_in_mark_deaths, stand_in_marriage_step, stand_in_pay, stand_in_new_widow
if sys.argv[2:] == ["all"]:
    from populace_dynamics.from_2024 import in_payment, widowing

    steps = widowing.mark_deaths, widowing.marriage_step, in_payment.pay, widowing.new_widow
else:
    # The stand-in for pay can't put another child in the place of one who died.
    carers = first["family_role"] == "carer"
    first.loc[carers, "family_role"] = "adult"
    first["care_child_person_id"] = first["care_child_person_id"].mask(carers)
    print(int(carers.sum()), "carers start as adults")
print("the steps:", *(f"{s.__module__}.{s.__qualname__}" for s in steps))
print(first["family_role"].value_counts().to_dict(), first["worker_type"].value_counts().to_dict())
tables = YearlyTables.published(SimpleNamespace(wage_base={}, pe_us_revision="none"))
for name in ("check_table", "copy_partners", "check_changes", "copy_marriage", "apply_di_entitlement", "_count"):
    setattr(runner, name, timed(name, getattr(runner, name)))
since = clock()
done = runner.run(
    first,
    tables=tables,
    death_step=timed("deaths", partial(death_step, tables=tables, rates=rates)),
    mark_deaths=timed("marks", steps[0]),
    marriage_step=timed("marriage", steps[1]),
    pay=timed("pay, with new_widow", steps[2]),
    new_widow=timed("new_widow", steps[3]),
    params=law,
    di_rates=rates,
    seed=1,
    links_dropped=dropped,
)
note("the run to 2027", since)
print({name: round(seconds, 1) for name, seconds in spent.items()})
print({year: len(table) for year, table in done.tables.items()})
for year, listed in done.changes.items():
    print(year, listed.groupby(["kind", "reason"]).size().to_dict())
size = sum(int(t.memory_usage(deep=True).sum()) for t in done.tables.values())
print(f"the four tables together: {size / 1e9:.2f} GB")
