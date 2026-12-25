"""Print what code 0 of the opening questions says, wave by wave."""

from populace_dynamics.data.psid_income_items import wave_registry

NAMES = (
    "coverage",
    "tax_deferred",
    "previous_coverage",
    "retirement_pensions_receipt",
)
for wave in (2013, 2015, 2017, 2019, 2021, 2023):
    items = {item.key: item for item in wave_registry(wave).items}
    for adult in ("head", "wife"):
        for name in NAMES:
            found = [
                code
                for code in items[f"{adult}_{name}"].codes
                if code.low <= 0 <= code.high
            ]
            for code in found:
                print(wave, adult, name, code.meaning, "|", code.text)
            if not found:
                print(wave, adult, name, "has no code 0")
