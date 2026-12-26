"""Put one fault after the other into a copy, and name the test that sees it."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

M = "src/populace_dynamics/joined/opening_records.py"
T = "tests/joined/test_opening_records.py"
TOP = Path.cwd()
FAULTS = [
    ('kinds: disability forgiven', 'only_retired = (retired > 0) & (disabled == 0)', 'only_retired = retired > 0'),
    ('refusal: last code first', 'code = next(code for code, n in counts.items() if n)', 'code = [code for code, n in counts.items() if n][-1]'),
    ('reason: July 1980', 'self.first_month < _FIRST_AWARD', 'self.first_month <= _FIRST_AWARD'),
    ('average pay: no dime up', 'ceil_dime(_not_below_zero(amount, "an amount")), 0', '_not_below_zero(amount, "an amount"), 0'),
    ('average pay: second width', 'second - first)', 'second)'),
    ('average pay: 16 percent', 'Fraction(3, 20)', 'Fraction(4, 25)'),
]


def run(name, change, *more):
    top = Path(tempfile.mkdtemp())
    for entry in TOP.iterdir():
        if entry.name in ("src", "tests"):
            shutil.copytree(entry, top / entry.name)
        elif entry.name not in ("old", "mine"):
            (top / entry.name).symlink_to(entry)
    problem = change(top / M)
    if problem:
        return f"{name}: {problem}"
    env = os.environ | {"PYTHONPATH": str(top / "src")}
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no", "-rfE", *more, T],
        cwd=top, env=env, capture_output=True, text=True,
    )
    shutil.rmtree(top)
    seen = re.findall(r"^(?:FAILED|ERROR) \S+?(?:::(\S+))?(?: |$)", done.stdout, re.M)
    last = done.stdout.strip().splitlines()[-1:] or [done.stderr[-200:]]
    return f"{name}: {', '.join(seen) or 'NOT SEEN'}" + ("" if more else f" | {last[0]}")


def planted(old, new):
    def change(path):
        text = path.read_text()
        if text.count(old) != 1:
            return f"stands there {text.count(old)} times"
        path.write_text(text.replace(old, new))
    return change


def before(path):
    old = TOP / "old" / M
    if not old.is_file():
        return "no older file"
    shutil.copyfile(old, path)


if __name__ == "__main__":
    with ThreadPoolExecutor(4) as pool:
        jobs = [pool.submit(run, name, planted(old, new), "-x") for name, old, new in FAULTS]
        for job in jobs:
            print(job.result(), flush=True)
