"""Put one fault at a time into the code, run the tests, take it out again."""
import re, subprocess, sys
from pathlib import Path

ONE = Path("src/populace_dynamics/projected_deaths_check.py")
TWO = Path("src/populace_dynamics/disabled_worker_deaths_check.py")
T1 = "tests/test_projected_deaths_check.py"
T2 = "tests/test_disabled_worker_deaths_check.py"
MEN = f"{T2}::test_men_of_60_and_over_in_2008"
# name, file, old text, new text, the test that has to catch it (None: any)
FAULTS = [
    ("brief 1: chances at exact age", ONE, "return 1 - (1 - here) * (1 - above / 2) / (1 - here / 2)", "return here", f"{T1}::test_men_of_65_and_66_in_2010[trustees_2026"),
    ("brief 2: NCHS's 2010 used for 2011", ONE, "    year: _EXTERNAL / f\"nchs_life_tables_{year}.json\" for year in (2010, 2023)\n}", "    year: _EXTERNAL / f\"nchs_life_tables_{year}.json\" for year in (2010, 2023)\n}\nNCHS_PATHS[2011] = NCHS_PATHS[2010]", f"{T1}::test_nchs_has_no_table_for_2011"),
    ("brief 3: the year's own December as the one before", TWO, "for december in (year - 1, year)", "for december in (year, year)", f"{MEN}[study-december_before"),
    ("brief 4: women's study rates for men", TWO, "SEXES.index(sex)", "SEXES.index(\"female\")", f"{MEN}[study-december_before"),
    ("brief 5: the chances of 2007 for 2008", TWO, "else population[year, sex]", "else population[year - 1, sex]", f"{MEN}[moved-december_before"),
    ("own 1: 65 in the band before", ONE, "    (45, 64),\n    (65, 74),", "    (45, 65),\n    (66, 74),", None),
    ("own 2: every year realized", ONE, "endswith(\"_alt2\")", "endswith(\"_none\")", None),
    ("own 3: everybody dead is refused", ONE, "out[\"deaths\"] > out[\"people\"]", "out[\"deaths\"] >= out[\"people\"]", None),
    ("own 4: a wide cell passes", ONE, "        _refuse_row(wide, \"band_too_wide\", part, \"a cell of several ages\")\n", "", None),
    ("own 5: two draws pass", ONE, "    _refuse_row(repeated.to_numpy(), \"row_repeated\", table, detail)\n", "", None),
    ("own 6: certain death at 119", ONE, "out[-1] = q[-1]", "out[-1] = 1.0", None),
    ("own 7: nobody is left out at 0", ONE, "                    age == 0,", "                    age < 0,", None),
    ("own 8: people for deaths among those left out", ONE, "(count[here].sum(), deaths[here].sum())", "(count[here].sum(), count[here].sum())", None),
    ("own 9: the mean isn't held to its extremes", TWO, "np.clip(chance.mean(), low, high)", "chance.mean()", None),
    ("own 10: the last group ends at 65 in 2022", TWO, "2022: 66", "2022: 65", None),
    ("own 11: moved rates over 1", TWO, "np.minimum(study * now / then, 1.0)", "study * now / then", None),
    ("own 12: shares as printed", TWO, "* percent / total", "* percent / 100.0", None),
    ("own 13: fitted rates pass", TWO, "spec.death_level != \"as118_published\"", "spec.death_level == \"none\"", None),
    ("own 14: percent of the expected", TWO, "100 * (value / deaths - 1)", "100 * (1 - deaths / value)", None),
    ("own 15: highest and lowest exchanged", TWO, "low, high = chance.min(), chance.max()", "high, low = chance.min(), chance.max()", None),
    ("own 16: the first of two lines", TWO, "    if len(found) != 1:", "    if not found:", None),
    ("own 17: men and women exchanged", TWO, "{\"male\": \"men\", \"female\": \"women\"}", "{\"male\": \"women\", \"female\": \"men\"}", None),
]
only = sys.argv[1:]


def run(*args):
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=line", *args], capture_output=True, text=True)
    return done.returncode, done.stdout


code, said = run(T1, T2)
print("clean:", said.strip().splitlines()[-1])
if code:
    sys.exit("the tests fail without a fault, so faults prove nothing")
missed = 0
for name, path, old, new, named in FAULTS:
    before = path.read_text(encoding="utf-8")
    if before.count(old) != 1:
        print("NOT PLANTED", name, before.count(old)); missed += 1; continue
    path.write_text(before.replace(old, new), encoding="utf-8")
    try:
        code, said = run(T1, T2)
    finally:
        path.write_text(before, encoding="utf-8")
    failed = re.findall(r"^FAILED (\S+)", said, re.M)
    caught = bool(failed) if named is None else any(f.startswith(named) for f in failed)
    missed += not caught
    print("caught" if caught else "MISSED", "|", name, "|", len(failed), "fail:", ", ".join(sorted({f.split("::")[1].split("[")[0] for f in failed}))[:420])
    if named:
        for line in said.splitlines():
            if line.startswith("FAILED " + named): print("     ", line[:300])
code, said = run(T1, T2)
print("clean again:", said.strip().splitlines()[-1]); print("missed:", missed)
