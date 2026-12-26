"""Show which invented infants are born under each seed."""
from populace_dynamics.open_population.acs_bridge import (
    AttainedAgeRule,
    attained_ages,
)
from populace_dynamics.open_population.conventions import (
    ConventionSource,
    ConventionStatus,
)

rule = AttainedAgeRule(
    12, 31, 0.5, 0, ConventionSource("invented", ConventionStatus.INVENTED)
)
for year, ages in ((2013, [0, 40]), (2013, [0, 0, 40]), (2011, [0, 40]),
                   (2012, [0, 40])):
    for seed in range(1, 9):
        found = attained_ages(ages, rule, year=year, seed=seed).tolist()
        print(year, ages, seed, found)
