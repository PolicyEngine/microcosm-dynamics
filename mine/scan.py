"""Two planted modules, seen by the guard of each file that is named."""

import importlib.util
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
    spec = importlib.util.spec_from_file_location("guard", path)
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    guard.ROOT = Path.cwd()
    print(path, len(guard._trees()), "files,", guard._household_strangers(guard._trees()))
for name in ("one", "two"):
    (inside / f"planted_{name}.py").unlink()
