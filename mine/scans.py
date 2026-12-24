"""Run each test file that lists source files; repeat a failure without the piece."""
import re
import subprocess
import sys
import time
from pathlib import Path

PIECE = [
    Path("src/populace_dynamics/open_population/immigration_gate_cells.py"),
    Path("tests/open_population/test_immigration_gate_cells.py"),
]
START = time.time()


def run(path):
    try:
        done = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "--tb=no", "-p", "no:cacheprovider", path],
            capture_output=True,
            text=True,
            timeout=150,
        )
    except subprocess.TimeoutExpired:
        return "ran out of 150 s", []
    failed = re.findall(r"^(?:FAILED|ERROR) \S+?::(\S+)", done.stdout, re.M)
    return done.stdout.strip().splitlines()[-1][:80], failed


for path in sys.argv[1:]:
    if time.time() - START > 480:
        print("not run:", path)
        continue
    last, failed = run(path)
    print(path, "|", last)
    if failed:
        kept = [p.read_text() for p in PIECE]
        for p in PIECE:
            p.unlink()
        try:
            _, before = run(path)
        finally:
            for p, text in zip(PIECE, kept, strict=True):
                p.write_text(text)
        print("    fail only with the piece:", sorted(set(failed) - set(before))[:6])
        print("    fail without it too:", len(set(failed) & set(before)))
