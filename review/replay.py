"""Does test 2's own cohort depend on an amount of yearly pay? And does the rule leave other pay alone?"""

from dataclasses import replace

from populace_dynamics.cohorts import age67
from populace_dynamics.group_breakdowns import compared_run as cr
from populace_dynamics.uniform_cut_track_u import invented

data = invented.invented_age67_inputs(seed=73, supplement_waves_staged=True)
pay = data.observed_earnings
print("rows of pay", len(pay), "people", pay.person_id.nunique(), "same after the rule", cr._without_losses(pay).equals(pay))


def read(given):
    cohort = age67.build_age67_cohort(given, age67.Age67Spec())
    return cohort.observations, age67.income_rows(cohort, given)


base = read(data)
for name, told in (
    ("every amount a loss", pay.assign(earnings=-5.0)),
    ("no row at all", pay.iloc[:0]),
):
    now = read(replace(data, observed_earnings=told, provenance={}))
    print(name, "observations and incomes the same:", [a.equals(b) for a, b in zip(base, now, strict=True)], len(now[1]))
