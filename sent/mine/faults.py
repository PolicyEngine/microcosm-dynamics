"""Plant one change at a time, run the tests, and say which fail."""

import re
import subprocess
import sys
from pathlib import Path

HERE = Path("src/populace_dynamics/from_2024")
Y, D = HERE / "yearly_tables.py", HERE / "deaths.py"
BASE = """    base = [
        chance_of_death(q, f0=0.5) for q in rates.population_reference_death
    ]
    return replace(rates, population_reference_death=np.array(base))
"""
FIXED = """    base = np.array(
        [chance_of_death(q, f0=0.5) for q in rates.population_reference_death]
    )
    own = rates.death_attained
    base[:, 100:] = own[:, 100:] * (base[:, 99:100] / own[:, 99:100])
    return replace(rates, population_reference_death=base)
"""
OTHER = """    base = [
        chance_of_death([*(q := tr2026.death_probability(2000, sex)), q[-1]], f0=0.5)
        for sex in ("female", "male")
    ]
    return replace(rates, population_reference_death=np.array(base))
"""
IMPORT = "from populace_dynamics.engine.loop import PeriodContext\n"
CASES = [
    ("none", D, [], []),
    ("a: base table moved for women only", D, [("np.array(base))", "np.array([base[0], rates.population_reference_death[1]]))")], []),
    ("b: no registry not provided for", D, [("if context.rng_registry is not None:", "if True:")], []),
    ("c: last year of the run not asked for", D, [("context.year + left + 1)", "context.year + max(left, 1))")], []),
    ("d: f0 of the other sex", Y, [("f0[year, sex],", 'f0[year, {"male": "female", "female": "male"}[sex]],')], []),
    ("f: disabled people's surplus not in the log", D, [('        cells["expected_deaths_applied"]\n', '        cells["expected_deaths_applied"].where(~cells["infeasible"].astype(bool), cells["expected_deaths_population_model"])\n')], []),
    ("g: death tables called actual", Y, [('"alt2": "projected"', '"alt2": "actual"')], []),
    ("h: chances above 100 start to differ: base of 2000 cut to age 99 only", D, [("np.array(base))", "np.minimum(np.array(base), 0.25))")], []),
    ("i: women's factor for men as well", D, [("frame[\"sex\"].to_numpy())", 'np.where(frame["age"] > 100, "female", frame["sex"].to_numpy()))')], []),
    ("j: ages from 0 to 17 one year too old", D, [("    return tables.death_rates(", "    age = np.where(age < 18, age + 1, age)\n    return tables.death_rates(")], []),
    ("FIX: from 100 up the base keeps the ratio of age 99", D, [(BASE, FIXED)], ["last_ages", "alone"]),
    ("OTHER WAY: the report's own table of 2000 as the base", D, [(BASE, OTHER), (IMPORT, "from populace_dynamics.data import tr2026\n" + IMPORT)], ["last_ages"]),
]
for name, path, changes, sections in CASES:
    text = path.read_text()
    new = text
    planted = True
    for old, put in changes:
        if new.count(old) != 1:
            planted = False
        new = new.replace(old, put)
    if not planted:
        print("NOT PLANTED", name)
        continue
    try:
        path.write_text(new)
        r = subprocess.run([sys.executable, "-m", "pytest", "tests/from_2024", "-q", "-p", "no:cacheprovider", "--tb=line"], capture_output=True, text=True)
        failed = sorted(set(re.findall(r"^(?:FAILED|ERROR) \S+::(\w+)", r.stdout, re.M)))
        print(f"{name}: exit {r.returncode}, {r.stdout.strip().splitlines()[-1]}; {failed}", flush=True)
        if sections:
            r = subprocess.run([sys.executable, "mine/probe.py", "only", *sections], capture_output=True, text=True)
            print(r.stdout[-2500:], r.stderr[-300:], flush=True)
    finally:
        path.write_text(text)
