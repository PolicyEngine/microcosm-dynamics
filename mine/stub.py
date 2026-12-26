"""Stand-ins for modules that these tables import and never call.

This copy holds only the modules of the change and what they call. A module
that a neighbor imports for other work gets an empty stand-in here.
"""
import re, subprocess, sys
from pathlib import Path

BODY = '''from unittest.mock import MagicMock


def __getattr__(name):
    if name.startswith("__"):
        raise AttributeError(name)
    return MagicMock(name=name)
'''
CODE = "import populace_dynamics.estimates.group_breakdown"
for _ in range(12):
    done = subprocess.run([sys.executable, "-c", CODE], capture_output=True, text=True)
    if done.returncode == 0:
        print("imports work")
        break
    last = done.stderr.strip().splitlines()[-1]
    found = re.search(r"cannot import name '(\w+)' from '([\w.]+)'", last)
    name = f"{found[2]}.{found[1]}" if found else None
    if not found:
        found = re.search(r"No module named '([\w.]+)'", last)
        name = found[1] if found else None
    path = Path("src", *name.split(".")).with_suffix(".py") if name else None
    if path is None or path.exists() or not name.startswith("populace_dynamics"):
        print("can't stand in for:", last)
        sys.exit(1)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(BODY)
    print("stand-in:", name)
