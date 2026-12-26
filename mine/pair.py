"""The old comparison of both footings, put back whole."""
from pathlib import Path
p = Path("src/populace_dynamics/disabled_worker_deaths_check.py"); s = p.read_text()
for a, b in (("        if footing is not None and not isinstance(footing, str):", "        if False:"),
             ("any(\n        footing is not None for footing in footings.values()\n    )", "tuple(footings.values()) != (None, None)")):
    assert s.count(a) == 1; s = s.replace(a, b)
p.write_text(s)
from populace_dynamics.engine.di_entitlement_rates import _series
print("engine's reader: chance at 64 from an age of 64.99:", _series([63, 64.99, 65], [0.1, 0.5, 0.2], fill="hold")[64])
