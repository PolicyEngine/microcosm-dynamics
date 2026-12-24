"""Monthly SSI for invented parents who get child support."""

import json
from importlib.metadata import version

from policyengine_us import CountryTaxBenefitSystem, Simulation

YEAR = 2026
SYSTEM = CountryTaxBenefitSystem()
MONTHLY = SYSTEM.variables["ssi"].definition_period == "month"


def over_time(name, value):
    """The value for the year, or for each month of a monthly variable."""
    if SYSTEM.variables[name].definition_period == "month":
        return {f"{YEAR}-{month:02}": value for month in range(1, 13)}
    return {str(YEAR): value}


def household(*people, married=False):
    names = [f"p{number}" for number, _ in enumerate(people, 1)]
    unit = {"unit": {"members": names}}
    apart = {name: {"members": [name]} for name in names}
    return {
        "people": {
            name: {key: over_time(key, value) for key, value in facts.items()}
            for name, facts in zip(names, people, strict=True)
        },
        "families": unit,
        "marital_units": unit if married else apart,
        "tax_units": unit,
        "spm_units": unit,
        "households": {
            "unit": {"members": names, "state_name": {str(YEAR): "TX"}}
        },
    }


PARENT = {"age": 40, "is_ssi_disabled": True}
SSI_CHILD = {"age": 10, "is_ssi_disabled": True}
CHILD = {"age": 10, "is_ssi_disabled": False}
SUPPORT = {"child_support_received": 3_600}
CASES = {
    "SSI child, support on the parent": household(
        {**PARENT, **SUPPORT}, SSI_CHILD
    ),
    "SSI child, support on the child": household(
        PARENT, {**SSI_CHILD, **SUPPORT}
    ),
    "control, SSI child, no support": household(PARENT, SSI_CHILD),
    "other child, support on the parent": household(
        {**PARENT, **SUPPORT}, CHILD
    ),
    "other child, support on the child": household(
        PARENT, {**CHILD, **SUPPORT}
    ),
    "control, other child, no support": household(PARENT, CHILD),
}

print("policyengine-us", version("policyengine-us"))
print("policyengine-core", version("policyengine-core"))
print("ssi is monthly:", MONTHLY)
results = {}
for name, situation in CASES.items():
    simulation = Simulation(situation=situation)
    if MONTHLY:
        paid = [
            simulation.calculate("ssi", f"{YEAR}-{month:02}")
            for month in range(1, 13)
        ]
    else:
        paid = [simulation.calculate("ssi", YEAR) / 12]
    results[name] = [
        sorted({round(float(month[person]), 2) for month in paid})
        for person in range(len(paid[0]))
    ]
    print(f"{name}: {results[name]}")
with open("scratch/ssi_support.json", "w") as file:
    json.dump(results, file, indent=1)
