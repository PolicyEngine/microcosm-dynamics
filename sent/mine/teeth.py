"""Does the comparison notice a fault? Plants each one and counts the books that differ."""

import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from faults import EARLIER, FAULTS

TOP, HERE = Path.cwd(), Path(__file__).resolve().parent


def one(fault):
    name, file, old, new = fault
    with tempfile.TemporaryDirectory() as folder:
        shutil.copytree(TOP / "scripts", Path(folder) / "scripts")
        path = Path(folder) / "scripts/joined_run_invented" / file
        if new is not None:
            path.write_text(path.read_text().replace(old, new))
        found = subprocess.run(
            [sys.executable, HERE / "compare.py", "20000", "700", "75"],
            cwd=folder, capture_output=True, text=True, env=os.environ | {"POOL": "1"},
        )
    lines = found.stdout.splitlines()
    if not lines:
        return name, "", found.stderr[-300:], []
    at = next(n for n, line in enumerate(lines) if "with a difference" in line)
    return name, lines[0].split(" in ")[0], lines[at], lines[at + 1 : at + 3]


if __name__ == "__main__":
    with ThreadPoolExecutor(4) as pool:
        for name, books, odd, some in pool.map(one, [*FAULTS, EARLIER]):
            print(name, "|", books, "|", odd, flush=True)
            for line in some[:1]:
                print("     ", line.strip()[:230], flush=True)
