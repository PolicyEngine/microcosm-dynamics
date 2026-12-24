"""Does later.py notice the faults? One copy of the scripts with each."""
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from faults import ALL

TOP, HERE = Path.cwd(), Path(__file__).resolve().parent


def one(fault):
    name, file, _, old, new = fault
    with tempfile.TemporaryDirectory() as folder:
        shutil.copytree(TOP / "scripts", Path(folder) / "scripts")
        path = Path(folder) / "scripts/joined_run_invented" / file
        path.write_text(path.read_text().replace(old, new))
        found = subprocess.run(
            [sys.executable, HERE / "later.py", "130000", "3000", sys.argv[1]],
            cwd=folder, capture_output=True, text=True, env=os.environ | {"POOL": "1"},
        )
    lines = found.stdout.splitlines()
    if not lines:
        return name, found.stderr[-300:], "", ""
    at = next(n for n, line in enumerate(lines) if "with a difference" in line)
    return name, lines[0].split(" in ")[0], lines[at], " ".join(lines[at + 1 : at + 2])


if __name__ == "__main__":
    chosen = [f for f in ALL[:10] if "first" not in f[0]] + [f for f in ALL if f[0].startswith("control")]
    with ThreadPoolExecutor(4) as pool:
        for name, books, odd, some in pool.map(one, chosen):
            print(name, "|", books, "|", odd, "|", some.strip()[:230], flush=True)
