"""Monthly SSI for five invented households, with controls beside them."""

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


OLD = {"age": 70}
HELP = "ssi_receives_outside_shelter_support"
STATUS, YEARS = "immigration_status", "years_since_us_entry"
QUARTERS = "ssi_qualifying_quarters_earnings"
WAGES = {**OLD, "employment_income": 12_000}


def noncitizen(status, years, quarters):
    return household({**OLD, STATUS: status, YEARS: years, QUARTERS: quarters})


CASES = {
    "control, no income": household(OLD),
    "rental loss": household({**WAGES, "rental_income": -1_200}),
    "control, same wages and no rent": household(WAGES),
    "refugee, 8 years": noncitizen("REFUGEE", 8, 8),
    "control, refugee, 3 years": noncitizen("REFUGEE", 3, 8),
    "parolee, 1 year": noncitizen("PAROLED_ONE_YEAR", 1, 0),
    "conditional entrant, 1 year": noncitizen("CONDITIONAL_ENTRANT", 1, 0),
    "control, undocumented": noncitizen("UNDOCUMENTED", 1, 0),
    "couple, help recorded for one": household(
        {**OLD, HELP: True}, {**OLD, HELP: False}, married=True
    ),
    "control, couple, help for both": household(
        {**OLD, HELP: True}, {**OLD, HELP: True}, married=True
    ),
    "control, couple, no help": household(OLD, OLD, married=True),
    "former refugee with a green card": noncitizen(
        "LEGAL_PERMANENT_RESIDENT", 3, 8
    ),
    "control, green card and 40 quarters": noncitizen(
        "LEGAL_PERMANENT_RESIDENT", 8, 40
    ),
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
with open("scratch/ssi_five.json", "w") as file:
    json.dump(results, file, indent=1)
