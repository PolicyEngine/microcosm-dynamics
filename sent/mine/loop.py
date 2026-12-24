"""Runs a script of invented people through the project's own loop.

    python loop.py SCRIPT module|by_row

The loop, the ageing and the disability step are the project's. Deaths come
from a list, and fin.py stands in for the marriages and the records.
"""

import runpy
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import fin
from populace_dynamics.from_2024.in_payment import pay

if sys.argv[2] == "module":
    fin.run2.__kwdefaults__["pay"] = pay
print("pay comes from", fin.run2.__kwdefaults__["pay"].__module__, file=sys.stderr)
runpy.run_path(str(HERE / sys.argv[1]), run_name="__main__")
