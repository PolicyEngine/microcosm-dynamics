"""Results on good input, as text, to compare the code before and after."""
import hashlib, json, sys
sys.path.insert(0, "tests")
import conftest  # the stand-ins
import numpy as np, pandas as pd
import test_projected_deaths_check as a, test_disabled_worker_deaths_check as b
rng, out = np.random.default_rng(7), []
for _ in range(100):
    r = a.check.compare_projected_deaths(a.invented_table(rng), **a.SOURCES)
    out.append(json.dumps(a.check.as_record(r)))
    pop = {(y, s): rng.uniform(0, 0.2, 120) for y in (2007, 2008, 2023) for s in b.SEXES}
    r = b.compare(population=pop, years=(2007, 2008, 2023))
    out += [r.cells.to_json(double_precision=15), r.totals.to_json(double_precision=15)]
    out.append(str(b.check.death_rates(b.RATES, "male", range(120), pop[2007, "male"], **b.EXACT).tolist()))
print("results on good input:", len(out), hashlib.sha256("".join(out).encode()).hexdigest()[:16])
