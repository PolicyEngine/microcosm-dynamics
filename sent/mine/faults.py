"""Plant one fault at a time and list the tests that fail."""
import re
import subprocess
import sys
from pathlib import Path

HERE = Path("src/populace_dynamics/from_2024")
Y, D = HERE / "yearly_tables.py", HERE / "deaths.py"
LEFT = "    left = np.divide(next_year, now, out=np.zeros(q.size), where=now > 0)"
LIVED = "    lived = period_life_table(held, f0=f0).Lx[: q.size + 1]"
SAFE = "np.append(q[:-1], max(q[-1], 1e-300))"
CASES = [
    # name, file, [(old, new), ...], is it harmless?
    ("control: no change", Y, [], True),
    ("control: life table for 1 birth, not 100,000", Y,
     [("period_life_table(held, f0=f0)", "period_life_table(held, f0=f0, radix=1.0)")], True),
    ("control: another f0 in the base table, for age 0 only", D,
     [("chance_of_death(q, f0=0.5)", "chance_of_death(q, f0=0.9)")], True),
    ("1 probability at exact age", Y, [(LEFT, "    left = 1.0 - q")], False),
    ("2 person-years of 119 and over as one year", Y,
     [(LIVED, f"    lived = np.append(period_life_table({SAFE}, f0=f0).Lx, 0.0)")], False),
    ("3 f0 of one half at age 0", Y,
     [("period_life_table(held, f0=f0)", "period_life_table(held, f0=0.5)")], False),
    ("4 ages over 119 start again at 0", Y,
     [("np.minimum(ages[rows], LAST_AGE)", "ages[rows] % (LAST_AGE + 1)")], False),
    ("5 the table of 2025 in every year", Y,
     [("table, rows = self._death_table(year, label), sexes == label",
       "table, rows = self._death_table(2025, label), sexes == label")], False),
    ("6 men's table for women", Y,
     [("tr2026.death_probability(year, sex)", 'tr2026.death_probability(year, "male")')], False),
    ("7 last maximum repeated", Y,
     [("parameters.wage_base[year]", "parameters.wage_base[min(year, 2026)]"),
      ("_LAST_ANNOUNCED_MAXIMUM = 2026", "_LAST_ANNOUNCED_MAXIMUM = 2027"),
      ("if year in parameters.wage_base", "if min(year, 2026) in parameters.wage_base")], False),
    ("8 forecast maximum called actual", Y,
     [("_LAST_ANNOUNCED_MAXIMUM = 2026", "_LAST_ANNOUNCED_MAXIMUM = 2027")], False),
    ("9 increase of the same December", Y,
     [("self.increase(year - 1)", "self.increase(year)")], False),
    ("10 increase filed under the year it's paid", Y,
     [("entry.determination_year: _trustees(", "entry.determination_year + 1: _trustees(")], False),
    ("11 missing age not noticed", Y,
     [("return int(missing[0]) if missing.size else None", "return None")], False),
    ("12 age below 0 not noticed", Y, [("if (ages[rows] < 0).any():", "if False:")], False),
    ("13 estimate called actual", Y, [('"estimated": "estimated"', '"estimated": "actual"')], False),
    ("14 figures can be changed", Y,
     [("MappingProxyType(dict(getattr(self, name)))", "getattr(self, name)")], False),
    ("15 probability above 1 accepted", Y,
     [("if ((q < 0) | (q > 1)).any():", "if False:")], False),
    ("16 age at the end of the year of death", D,
     [("context.year - 1 - frame[", "context.year - frame[")], False),
    ("17 table of the year before", D,
     [("tables.death_rates(context.year, age", "tables.death_rates(max(context.year - 1, 2025), age")], False),
    ("18 weights left out", D, [('weight_column="weight"', "weight_column=None")], False),
    ("19 cells of ten years of age", D,
     [("population_age_bands=SINGLE_YEAR_AGE_BANDS",
       "population_age_bands=[(a, a + 9) for a in range(0, 130, 10)]")], False),
    ("20 base table at exact age", D, [("rates=_half_a_year_on(rates)", "rates=rates")], False),
    ("21 missing deaths not reported", D,
     [("    _warn_of_missing_deaths(year, cells)\n", "")], False),
    ("22 unmatched deaths logged as none", D,
     [('        cells["expected_deaths_applied"]\n        - cells["expected_deaths_population_model"]',
       '        cells["expected_deaths_applied"]\n        - cells["expected_deaths_applied"]')], False),
    ("23 only this year's table required", D,
     [("context.year + left + 1)", "context.year + 1)")], False),
    ("24 rates that don't balance accepted", D,
     [('if rates.spec.non_di_mortality != "net_of_di_origin":', "if False:")], False),
    ("25 draw picked by row, not by number", D,
     [("        context,\n        rng,\n        population_model",
       "        replace(context, person_ordinals={p: i for i, p in "
       'enumerate(frame["person_id"])}),\n        rng,\n        population_model')], False),
    ("26 a column lost", D, [("    return survivors\n", '    return survivors.drop(columns="di_event")\n')], False),
]
bad = 0
for name, path, changes, harmless in CASES:
    text = path.read_text()
    new = text
    for old, put in changes:
        if new.count(old) != 1:
            print("NOT PLANTED", name, new.count(old), old[:60])
            bad += 1
            break
        new = new.replace(old, put)
    else:
        path.write_text(new)
        try:
            done = subprocess.run(
                [sys.executable, "-m", "pytest", "tests/from_2024", "-q", "-p", "no:cacheprovider", "--tb=line"],
                capture_output=True, text=True)
        finally:
            path.write_text(text)
        failed = re.findall(r"^(?:FAILED|ERROR) \S+::(\S+)", done.stdout, re.M)
        names = sorted({f.split("[")[0] for f in failed})
        ok = done.returncode == (0 if harmless else 1)
        bad += not ok
        last = done.stdout.strip().splitlines()[-1]
        print("as wanted" if ok else "NOT AS WANTED", "|", name, "|", last, "|", ", ".join(names))
        sys.stdout.flush()
print(bad, "not as wanted")
sys.exit(bool(bad))
