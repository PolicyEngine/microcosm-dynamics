"""Plant one fault at a time and list the tests that fail."""
import re
import subprocess
import sys
from pathlib import Path

HERE = Path("src/populace_dynamics/from_2024")
Y, D = HERE / "yearly_tables.py", HERE / "deaths.py"
LEFT = "    left = np.divide(next_year, now, out=np.zeros(q.size), where=now > 0)"
LIVED = "    lived = period_life_table(held, f0=f0).Lx[: q.size + 1]"
RISE = "    base[:, _LAST_AGE_OF_2000 + 1 :] = base[:, [_LAST_AGE_OF_2000]] * rise\n"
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
     [("held[year] = parameters.wage_base[year]", "held[year] = parameters.wage_base[min(year, 2026)]"),
      ("2026: 184_500.0}", "2026: 184_500.0, 2027: 184_500.0}"),
      ("if year in parameters.wage_base", "if min(year, 2026) in parameters.wage_base")], False),
    ("8 forecast maximum called actual", Y,
     [("2026: 184_500.0}", "2026: 184_500.0, 2027: 190_200.0}")], False),
    ("9 increase of the same December", Y,
     [("self.increase(year - 1)", "self.increase(year)")], False),
    ("10 increase filed under the year it's paid", Y,
     [("entry.determination_year: Figure(", "entry.determination_year + 1: Figure(")], False),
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
    ("27 table of 2000 flat after its last figure", D, [(RISE, "")], False),
    ("28 excess held from 99, not 98", D, [("_LAST_AGE_OF_2000 = 98", "_LAST_AGE_OF_2000 = 99")], False),
    ("29 study's rate of zero divided by", D,
     [("np.divide(later, last, out=np.ones_like(later), where=last > 0)", "later / last")], False),
    ("30 study's own rates cut at 98", D,
     [("    return replace(rates, population_reference_death=base)",
       "    own = rates.death_attained.copy()\n    own[:, 99:] = own[:, [98]]\n"
       "    return replace(rates, population_reference_death=base, death_attained=own)")], False),
    ("31 a context without a registry not provided for", D,
     [("    if context.rng_registry is not None:", "    if True:")], False),
    ("32 later years asked for without a registry", D, [("    left = 0\n", "    left = 1\n")], False),
    ("33 chances locked, but not for good", Y,
     [("        return np.frombuffer(chance.tobytes(), dtype=np.float64)",
       "        chance.setflags(write=False)\n        return chance")], False),
    ("34 yearly tables without their way to be copied", Y,
     [("def __reduce__(self) -> tuple[type, tuple[dict, ...]]:", "def unused(self) -> tuple[type, tuple[dict, ...]]:")], False),
    ("35 death tables without theirs", Y,
     [("def __reduce__(self) -> tuple[type, tuple[object, ...]]:", "def unused(self) -> tuple[type, tuple[object, ...]]:")], False),
    ("36 maximum not compared", Y, [("if held[year] != announced:", "if False:")], False),
    ("37 a wrong maximum held here", Y, [("2025: 176_100.0", "2025: 176_400.0")], False),
    ("38 a maximum that is lacking filled in", Y,
     [("        if year in parameters.wage_base:\n", "        if year not in parameters.wage_base:\n            held[year] = announced\n        else:\n")], False),
    ("39 nothing asked for passes", Y, [("        if not only:", "        if False:")], False),
]
bad = 0
if "plant" in sys.argv:  # only see whether each change can be made
    HERE = Path(sys.argv[sys.argv.index("plant") + 1])
    for name, path, changes, _ in CASES:
        text = new = (HERE / path.name).read_text()
        for old, put in changes:
            assert new.count(old) == 1, (name, new.count(old), old)
            new = new.replace(old, put)
        compile(new, name, "exec")
        assert (new == text) == (not changes), name
    print(len(CASES), "changes can be made")
    sys.exit()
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
