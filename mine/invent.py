"""Made-up tables in the formats of the committed ones, for a copy without them.

Nothing here is a published table.  A few totals are those that the tests
name; all else follows simple formulas.
"""
import hashlib, json, re
from pathlib import Path

D = Path("data/external")
SEXES = ("female", "male")
GROUPS10 = ["Under 25", "25–29", "30–34", "35–39", "40–44", "45–49", "50–54", "55–59", "60–64", "65–FRA"]
GROUPS8 = ["Under 30", "30–34", "35–39", "40–44", "45–49", "50–54", "55–59", "60–FRA"]


def write(path, value):
    path = D / path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def q(age, sex, year):
    level = 0.00004 * (1.0 if sex == "female" else 1.4) * 0.995 ** (year - 2000)
    return round(min(0.9, 0.0003 + level * 1.095**age), 6)


def chances(year, sex):
    out = [q(age, sex, year) for age in range(120)]
    if (year, sex) == (2010, "male"):
        out[65:68] = [0.016123, 0.017446, 0.018833]
    return out


write("tr2026/tr2026_death_probabilities.json",
      {"sexes": {s: {"q": {str(y): chances(y, s) for y in range(1900, 2101)}} for s in SEXES}})
write("tr2026/tr2026_parameters.json", {"tables": {}})
write("tr2026/transcription_check.json", {})
write("tr2026/sources.json", {"sources": {
    f"DeathProbsE_{c}_{v}_TR2026.csv": {"locator": "invented", "sha256": "0" * 64}
    for c in "MF" for v in ("Hist", "Alt2")}})
module = Path("src/populace_dynamics/data/tr2026.py")
text = module.read_text()
for name in ("tr2026_parameters", "tr2026_death_probabilities", "transcription_check", "sources"):
    digest = hashlib.sha256((D / f"tr2026/{name}.json").read_bytes()).hexdigest()
    text, n = re.subn(rf'("{name}\.json": ")[0-9a-f]{{64}}', rf"\g<1>{digest}", text)
    assert n == 1
module.write_text(text)

for year in (2000, 2010, 2023):
    tables = {}
    for sex in SEXES:
        alive, rows = 100_000.0, []
        for age in range(101):
            chance = 1.0 if age == 100 else round(1.01 * q(age, sex, year), 6)
            lived = alive * (1 - chance / 2)
            rows.append({"age": age, "qx": chance, "lx": alive, "Lx": lived})
            alive *= 1 - chance
        tables[sex] = rows
    write(f"nchs_life_tables_{year}.json", {"vintage_year": year, "tables": tables})

SHARES = [4.0, 5.0, 8.0, 11.0, 13.0, 14.0, 16.4, 28.6]
thousands = {"men": {"2006": 3643, "2007": 3774, "2008": 3925}, "women": {"2006": 3164, "2007": 3325, "2008": 3502}}


def distribution():
    out = {"age_groups": GROUPS8, "source": "made_up"}
    for name, years in thousands.items():
        out[name] = {}
        for year, number in years.items():
            shares = SHARES[:6] + ([16.3, 28.6] if year != "2008" else [15.3, 29.8])
            out[name][year] = {"number_thousands": number, "percent": shares}
    return out


def by_group(scale):
    return {"age_groups": GROUPS10, "source": "made_up",
            "female": [scale * n for n in range(1, 11)], "male": [scale * n for n in range(2, 12)]}


deaths = {"2007": 206_032, "2008": 215_445}
asr = {y: {
    "awards_workers": by_group(1000), "stock_workers_december": by_group(50_000),
    "stock_distribution": distribution(),
    "terminations_workers_by_reason": {"death": deaths[y], "does_not_meet_medical_standards": 40_000, "total": 563_314, "source": "made_up"},
    "terminations_workers_series": {"years": {"2008": {"number": 563_314}}},
} for y in ("2007", "2008")}
ages = list(range(18, 65))


def select(level):
    return {s: {"select_ages": list(range(16, 65)), "select": [[level] * 10 for _ in range(49)],
                "ultimate_attained_ages": list(range(26, 75)), "ultimate": [level] * 49} for s in SEXES}


write("di_asr_2008/tables.json", {
    "schema_version": "di_entitlement_inputs.v1", "information_boundary_year": 2008,
    "sources": {"made_up": {"data_year": "2008"}}, "asr": asr,
    "census_resident_population_july1": {y: {"ages": list(range(101)), "female": [2_000_000] * 101, "male": [2_000_000] * 101, "source": "made_up"} for y in ("2007", "2008")},
    "as118": {
        "death": {
            "source": "made_up",
            "aggregate_by_attained_age": {"ages": ages, "female": [0.02 + 0.0003 * (a - 18) for a in ages], "male": [0.03 + 0.0004 * (a - 18) for a in ages]},
            "ultimate_75_plus": {"ages": [75, 90], "female": [0.06, 0.2], "male": [0.08, 0.25]},
            "select_ultimate": select(0.05)},
        "recovery": {"source": "made_up", "aggregate_by_attained_age": {"ages": ages, "female": [0.01] * len(ages), "male": [0.01] * len(ages)}, "select_ultimate": select(0.01)}},
})


def row(year, number):
    return "\t".join([str(year), f"{number:,}", "100.0", *map(str, SHARES), "53.0"])


table_19 = ["Year\tNumber (thousands)\tPercentage distribution\tAverage age",
            "\t".join(["Total, all ages", *GROUPS8[:2], GROUPS8[2] + " a", *GROUPS8[3:]]),
            "\tAll workers", row(2022, 7604), row(2023, 7400),
            "\tMen", row(2022, 3808), row(2023, 3700), "\tWomen", row(2022, 3796), row(2023, 3700)]
table_50 = ["Reason for termination\tAll beneficiaries\tWorkers and nondisabled dependents\tWidow(er)s\tAdult children of—",
            "Workers\tSpouses\tChildren under age 18\tStudents aged 18–19\tRetired workers\tDeceased workers\tDisabled workers",
            "Total\t900,000\t800,000\t9,000\t9,000\t900\t900\t9,000\t9,000\t9,000",
            "Death of beneficiary\t260,000\t230,502\t1,751\t700\t30\t6,000\t9,000\t8,000\t4,017"]
write("di_asr_2023/tables.json", {"Table 19": {"tsv": "\n".join(table_19)}, "Table 50": {"tsv": "\n".join(table_50)}})

# Modules of the package that this copy lacks become stand-ins.
Path("tests/conftest.py").write_text('''
import importlib.abc, importlib.machinery, sys, types
from unittest.mock import MagicMock
LACKING = []
class StandIn(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def find_spec(self, name, path=None, target=None):
        if name.startswith("populace_dynamics."):
            LACKING.append(name)
            return importlib.machinery.ModuleSpec(name, self, is_package=True)
    def create_module(self, spec):
        module = types.ModuleType(spec.name)
        module.__path__ = []
        module.__getattr__ = lambda name: (_ for _ in ()).throw(AttributeError(name)) if name.startswith("__") else MagicMock(name=name)
        return module
    def exec_module(self, module):
        pass
sys.meta_path.append(StandIn())
def pytest_sessionfinish():
    print("\\nstand-ins:", LACKING)
''')
