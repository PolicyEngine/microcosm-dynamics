"""Run one test file on copies of the code, each with one change."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from changes import CHANGES, SEEDS

START = time.monotonic()
LIMIT = 15 * 60
TOP = Path.cwd()


def run(change):
    name, tests, edits, expect, reason = change
    if time.monotonic() - START > LIMIT:
        return name, "NOT RUN", [], 0
    with tempfile.TemporaryDirectory() as tmp:
        here = Path(tmp) / "top"
        here.mkdir()
        for part in ("src", "data", "tests"):
            shutil.copytree(TOP / part, here / part, ignore=shutil.ignore_patterns("__pycache__"))
        for file, old, new in edits:
            path = here / file
            text = path.read_text()
            if text.count(old) != 1:
                return name, f"BAD EDIT ({text.count(old)} places)", [], 0
            path.write_text(text.replace(old, new))
        env = os.environ | {"COLUMNS": "2000", "TMPDIR": tmp}
        env["PYTHONPATH"] = "src"
        began = time.monotonic()
        files = [f"tests/group_breakdowns/{t}" for t in tests]
        out = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-rfE", "--tb=no"]
            + ["-p", "no:cacheprovider", *files]
            + (["-k", expect] if expect and expect != "test_" else [])
            + (["-k", reason] if expect is None and reason else []),
            cwd=here, env=env, capture_output=True, text=True, timeout=900,
        )
        took = time.monotonic() - began
    failed = defaultdict(list)
    for line in out.stdout.splitlines():
        if line.startswith(("FAILED", "ERROR")):
            m = re.match(r"(?:FAILED|ERROR) \S*?(?:::(\w+))?(\[.*?\])? - (.*)", line)
            if m:
                failed[m[1] or "collection"].append((m[2] or "", m[3]))
            else:
                failed["?"].append(("", line[:300]))
    tail = out.stdout.strip().splitlines()[-1:] or [out.stderr[-300:]]
    lines = []
    for test, cases in failed.items():
        seen = []
        for _, why in cases:
            why = re.sub(r"0x[0-9a-f]+", "0x", why)[:120]
            if why not in seen:
                seen.append(why)
        lines.append(f"    {test} x{len(cases)}: " + " || ".join(seen[:2]))
    if expect is None:
        good = out.returncode == 0
        state = "PASSES as expected" if good else "FAILS, not expected"
    else:
        hits = [w for t, cs in failed.items() if t.startswith(expect)
                for _, w in cs if re.search(reason, w)]
        state = f"CAUGHT x{len(hits)}" if hits else "NOT CAUGHT as expected"
    return name, f"{state} | {tail[0]}", lines, took


with ThreadPoolExecutor(4) as pool:
    for name, state, lines, took in pool.map(run, [*CHANGES, *SEEDS]):
        print(f"{name}: {state} ({took:.0f} s)")
        for line in lines[:3]:
            print(line)
        sys.stdout.flush()
print("minutes", round((time.monotonic() - START) / 60, 1))
