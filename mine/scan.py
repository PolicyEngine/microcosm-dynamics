"""Two planted modules, seen by the guard of the file that is named."""

import runpy
import sys
from pathlib import Path

inside = Path("src/populace_dynamics")
helper = "survivor_months_early"
(inside / "planted_one.py").write_text(
    f"from populace_dynamics.household import {helper} as early\n"
)
(inside / "planted_two.py").write_text(
    "from populace_dynamics.planted_one import early\n\nearly(63)\n"
)
for path in sys.argv[1:]:
    guard = runpy.run_path(path)
    guard["_trees"].__globals__["ROOT"] = Path.cwd()
    print(path, guard["_household_strangers"](guard["_trees"]()))
for name in ("one", "two"):
    (inside / f"planted_{name}.py").unlink()
