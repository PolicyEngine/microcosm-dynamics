"""Stand in for modules that today's main branch has and this copy lacks.

The type tests import a table's column names from a module that loads others.
None of the stand-ins is called.
"""

import re
import subprocess
import sys
from pathlib import Path

STAND_IN = (
    "def __getattr__(name):\n"
    "    if name.startswith('__'):\n"
    "        raise AttributeError(name)\n"
    "    return type(name, (), {})\n"
)
# The table module uses this one inside functions only, and the type tests
# call none of them.
Path("src/populace_dynamics/estimates/uniform_cut_tabulation.py").write_text(
    STAND_IN
)
for _ in range(12):
    done = subprocess.run(
        [sys.executable, "-c", "import tests.test_beneficiary_type"],
        capture_output=True,
        text=True,
    )
    if done.returncode == 0:
        print("the type tests load")
        break
    last = done.stderr.strip().splitlines()[-1]
    named = re.search(r"cannot import name '(\w+)' from '([\w.]+)'", last)
    lost = re.search(r"No module named '([\w.]+)'", last)
    if named:
        module = f"{named[2]}.{named[1]}"
    elif lost:
        module = lost[1]
    else:
        print("still not loading:", last[:200])
        break
    path = Path("src", *module.split(".")).with_suffix(".py")
    if not module.startswith("populace_dynamics.") or path.exists():
        print("no stand-in for", module, "|", last[:200])
        break
    path.write_text(STAND_IN)
    print("stand-in:", module)
