"""Print what the path and the quarter amounts give, as JSON."""
import json, sys
from dataclasses import replace
sys.path.insert(0, ".")
from populace_dynamics import benefit_parameter_path as module
from populace_dynamics.baselines import get_baseline
from populace_dynamics.cola_track_a.statutory import captured_ssa_parameters
from populace_dynamics.track_b.quarter_amounts import project_quarter_amounts, wage_path_from_baseline
from tests.test_benefit_parameter_path import _PINS, _params

print(module.__file__, file=sys.stderr)
found = {}
for name in ("tr2026_intermediate", "cbo2026_long_term", "tr2008_intermediate"):
    for which, params in (("published", _params()), ("captured", captured_ssa_parameters())):
        at = f"{name} {which}"
        try:
            path = module.build_parameter_path(get_baseline(name), params, **_PINS)
        except module.ParameterPathRefusal as refusal:
            found[at] = {"refused": str(refusal)}
            continue
        out = {}
        for year in range(2000, 2101):
            out[f"row {year}"] = repr(path.for_year(year))
            out[f"exempt {year}"] = repr(path.exempt_amounts.for_year(year))
        for year in range(1983, 2101):
            out[f"december {year}"] = repr(path.december_percent(year))
        for label, series in (("nawi", path.ssa.nawi), ("base", path.ssa.wage_base), ("increase", path.increases), ("dropped", path.dropped_bases)):
            for year, value in series.items():
                out[f"{label} {year!r}"] = repr(value)
        out["rest"] = repr(replace(path.ssa, nawi={}, wage_base={})) + path.baseline + path.vintage + repr(path.increases.provenance)
        found[at] = out
    try:
        table = project_quarter_amounts(wage_path_from_baseline(get_baseline(name), 2098), 2100)
        found[f"{name} quarters"] = {str(y): repr((a, table.basis[y])) for y, a in table.amounts.items()} | {"gaps": repr(table.gaps)}
    except Exception as error:
        found[f"{name} quarters"] = {"refused": repr(error)}
import os
print(json.dumps(found).replace(os.getcwd(), "HERE"))
