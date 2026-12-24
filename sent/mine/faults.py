"""Plants one fault at a time, in four copies of the folder side by side.

Usage: faults.py SECONDS GROUP... It starts no new one after SECONDS.
"""
import collections
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

CODE, TESTS = "src/populace_dynamics/from_2024/", "tests/from_2024/"
start, limit, groups = time.time(), float(sys.argv[1]), sys.argv[2:]
cases = [c for c in json.loads(Path("mine/cases.json").read_text()) if c[0] in groups]
folders = queue.Queue()
for _ in range(4):
    top = Path(tempfile.mkdtemp()) / "copy"
    shutil.copytree(".", top, ignore=shutil.ignore_patterns("mine", "old", "*.txt.out"))
    folders.put(top)


def tried(case):
    group, name, file, pairs, tests, aim = case
    if time.time() - start > limit:
        return group, "LATE", name, []
    path = Path(CODE + file)
    clean = text = path.resolve().read_text()
    for old, new in pairs:
        if text.count(old) != 1:
            return group, "NOT PLANTED", name, []
        text = text.replace(old, new)
    top = folders.get()
    try:
        there = (top / path).resolve()
        there.write_text(text)
        done = subprocess.run(
            [sys.executable, "-m", "pytest", *(TESTS + t for t in tests), "-q", "-p", "no:cacheprovider", "--tb=no", "-rfE", *(["-x"] if aim == "" else [])],
            cwd=top, env=os.environ | {"PYTHONPATH": str(top / "src")}, capture_output=True, text=True,
        )
        there.write_text(clean)
    finally:
        folders.put(top)
    names = {re.sub(r"^(FAILED|ERROR) \S*?(::|$)| - .*", "", x) for x in done.stdout.splitlines() if x.startswith(("FAILED", "ERROR"))}
    if done.returncode not in (0, 1) or bool(names) != (done.returncode == 1):
        return group, "PYTEST", name, [str(done.returncode), *done.stdout.strip().splitlines()[-2:], done.stderr[-200:]]
    good = not names if aim is None else any(aim in n for n in names)
    return group, "ok" if good else "LOOK", name, sorted(names)


with ThreadPoolExecutor(4) as pool:
    found = list(pool.map(tried, cases))
for group, verdict, name, names in found:
    if verdict not in ("ok", "LATE"):
        print(verdict, "|", group, "|", name, "|", ", ".join(names[:4]) or "none")
    elif group == "seams":
        print("ok |", group, "|", name, "|", len(names), "fail:", ", ".join(names[:3]))
print(dict(collections.Counter((g, v) for g, v, _, _ in found)), round(time.time() - start), "s")
late = sum(v == "LATE" for _, v, _, _ in found)
print("not reached in time:", late)
sys.exit(any(v not in ("ok", "LATE") for _, v, _, _ in found))
