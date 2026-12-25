"""The words of the JSON, once the run has shown that they hold."""

import json
import sys
import xml.etree.ElementTree as tree
from collections import Counter
from pathlib import Path

words = {}
steps = Counter()
for path in Path("tests/known_answers/cases").glob("*.json"):
    for case in json.loads(path.read_text())["cases"]:
        for check in case["checks"]:
            words[check["id"]] = check["today"]
            steps[f"step {check['step']}: {check['today']}"] += 1
Path("mine/before.json").write_text(json.dumps(words))
print("checks:", len(words), dict(sorted(steps.items())))
items = list(tree.parse(sys.argv[1]).iter("testcase"))
times = sorted(((float(i.get("time")), i.get("name")) for i in items))
print("slowest:", *(f"{s:.1f} {n}" for s, n in times[:-9:-1]))
by = Counter()
for item in items:
    by[item.get("classname").split(".")[-1]] += float(item.get("time"))
print({name: round(took) for name, took in by.items()})
