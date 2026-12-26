"""Plant one fault at a time in a copy, and name the tests that see it."""

import json
import os
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

F = json.load(open("mine/faults.json"))


def one(number):
    path, test, name, chosen, was, new = F[number]
    text = open(path).read()
    if text.count(was) != 1:
        return f"{path[-14:]} {name}: NOT PLANTED ({text.count(was)})"
    top = f"planted/{number}"
    for folder in ("src", "tests", "data"):
        shutil.copytree(folder, f"{top}/{folder}")
    shutil.copy("pyproject.toml", top)
    open(f"{top}/{path}", "w").write(text.replace(was, new))
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
        + ["--tb=no", "-rfE", test, "-k", chosen],
        cwd=top,
        env={**os.environ, "PYTHONPATH": os.path.abspath(f"{top}/src")},
        capture_output=True,
        text=True,
    )
    failed = re.findall(r"^(?:FAILED|ERROR) \S+?::(\w+)", done.stdout, re.M)
    shutil.rmtree(top)
    last = done.stdout.strip().splitlines()[-1][:60]
    kinds = sorted(set(failed))
    word = "caught" if done.returncode == 1 and failed else "SURVIVED"
    return f"{path[-14:-3]} {name}: {word}; {last}; {kinds[:3]}"


with ThreadPoolExecutor(4) as pool:
    for line in pool.map(one, range(len(F))):
        print(line, flush=True)
