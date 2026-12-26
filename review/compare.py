"""Compare every row of the old and the new program, unrounded, digit for digit."""
import json
import sys

old, new = (json.load(open(p)) for p in sys.argv[1:3])
same = dict(unmerged=0, merged=0, copied=0)
texts = dict(same=0, other=[])
wrong, notes, one = [], [], []
percents = set()
for name in old:
    a, b = old[name], new[name]
    if "error" in a or "error" in b:
        one.append((name, a.get("error", "prints")[:40], b.get("error", "prints")[:60]))
        continue
    rows = [{(r[0], r[1], r[2]): r[3:] for r in x["raw"]} for x in (a, b)]
    assert [len(r) for r in rows] == [len(x["raw"]) for x in (a, b)]
    for key in rows[0].keys() | rows[1].keys():
        left, right = rows[0].get(key), rows[1].get(key)
        if left is None or left != right:
            wrong.append((name, key))
            continue
        kind = "copied" if left[3] is None else "unmerged" if len(left[0]) == 1 else "merged"
        same[kind] += 1
        percents.update(e[1] for e in left[2])
    for x, y in zip(a["blocks"], b["blocks"], strict=True):
        if {**x, "note": 0, "keys": 0} != {**y, "note": 0, "keys": 0}:
            wrong.append((name, x["group"]))
        if x["note"] != y["note"]:
            notes.append((name, y["group"], "rows" if y["rows"] else "no rows", "new warning" if y["note"] else "warning gone"))
    if a["text"] == b["text"]:
        texts["same"] += 1
    else:
        texts["other"].append(name)
print("rows that match in every digit:", same, "| different percents seen:", len(percents))
print("rows that differ:", wrong)
print("warnings that differ:", notes)
print("files with the same text:", texts["same"], "| other text:", texts["other"])
print("one of them stops:", one)
