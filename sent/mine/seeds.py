"""Run both files from twenty other seeds, four at a time."""

import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SEED = "2376621269"


def attempt(seed):
    with tempfile.TemporaryDirectory() as top:
        for part in ("src", "data", "tests"):
            shutil.copytree(part, Path(top, part))
        shutil.copy("pyproject.toml", top)
        for path in Path(top, "tests/group_breakdowns").glob("test_*.py"):
            text = path.read_text(encoding="utf-8")
            assert text.count(SEED) == 1
            text = text.replace(SEED, str(seed))
            path.write_text(text, encoding="utf-8")
        done = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-rf", "--tb=short"]
            + ["-p", "no:cacheprovider", "tests/group_breakdowns"],
            cwd=top,
            env={"PYTHONPATH": "src", "COLUMNS": "300"},
            capture_output=True,
            text=True,
        )
    out = done.stdout
    good = done.returncode == 0 and re.search(r"\d+ passed", out)
    said = out.strip().splitlines()[-1] if out.strip() else done.stderr[-500:]
    return bool(good), said if good else out[-3000:]


if __name__ == "__main__":
    seeds = range(101, 121)
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(attempt, seeds))
    for seed, (good, said) in zip(seeds, results, strict=True):
        print("seed", seed, "passes" if good else "FAILS", said)
    print(sum(good for good, _ in results), "of", len(results), "seeds pass")
