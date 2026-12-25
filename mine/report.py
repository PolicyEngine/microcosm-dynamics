"""What each check did, against the word that the JSON has for it."""

import json
import re
import sys
import xml.etree.ElementTree as tree
from pathlib import Path


def words():
    out = {}
    for path in sorted(Path("tests/known_answers/cases").glob("*.json")):
        for case in json.loads(path.read_text())["cases"]:
            for check in case["checks"]:
                out[check["id"]] = check
    return out


def main():
    checks, seen, odd = words(), {}, []
    slow, other = [], []
    for item in tree.parse(sys.argv[1]).iter("testcase"):
        found = re.search(r"\[(\d+\.[^\]]+)\]$", item.get("name"))
        bad = item.find("failure")
        bad = item.find("error") if bad is None else bad
        word = "fail" if bad is not None else "pass"
        if item.find("skipped") is not None:
            word = "skip"
        slow.append((float(item.get("time")), item.get("name")))
        if not found or "test_the_rest" in item.get("name"):
            if word == "fail":
                other.append((item.get("name"), bad.text[-900:]))
            continue
        check = checks[found[1]]
        seen[found[1]] = word
        if word != check["today"]:
            odd.append((found[1], word, check["today"], bad))
        if word == "fail" and check["step"] != 1:
            said = bad.get("message").replace("\n", " ")
            print(found[1], said[:250])
    count = {}
    for name, word in seen.items():
        key = (checks[name]["step"], word)
        count[key] = count.get(key, 0) + 1
    print("step and outcome:", dict(sorted(count.items())))
    print("slowest:", *(f"{s:.1f} {n}" for s, n in sorted(slow)[:-13:-1]))
    print("sum of times:", round(sum(s for s, _ in slow), 1))
    for name, word, today, bad in odd:
        print("=== NOT AS EXPECTED", name, word, "and not", today)
        if bad is not None:
            print(bad.text[-1500:])
    for name, text in other:
        print("=== FAILED", name, text)
    Path("mine/before.json").write_text(json.dumps(seen))


main()
