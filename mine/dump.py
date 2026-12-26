"""Unrounded tables of invented people, written to compare two versions."""
import hashlib, json, sys
from tests.group_breakdowns import test_respondents as t

sha = lambda x: hashlib.sha256(x.encode()).hexdigest()
def bare(table):
    table["conventions"].pop("respondents", None)
    return table
sets = {}
for s in range(12):
    sets[f"uneven {s}"] = list(t._uneven_tables(s))
    sets[f"plain {s}"] = list(t._all_tables(t.people(t.SIXTY_EACH, s)))
    sets[f"copied {s}"] = [bare(x) for x in t._all_tables(t.with_copies(t.people(t.SIXTY_EACH, s)))]
json.dump({k: json.dumps(v) for k, v in sets.items()}, open(sys.argv[1], "w"))
for name, made in (("OLD", sets["plain 7"]), ("COPIED bare", sets["copied 7"]), ("UNEVEN", sets["uneven 9"])):
    print(name, sha(json.dumps([t._rounded(x) for x in made])))
def floats(x):
    if isinstance(x, dict): return [f for v in x.values() for f in floats(v)]
    if isinstance(x, (list, tuple)): return [f for v in x for f in floats(v)]
    return [x] if isinstance(x, float) else []
if len(sys.argv) > 2:
    small = t.people(["female"] * 6 + ["male"] * 5, 7)
    for label, frame in (("small plain", small), ("small copied", t.with_copies(small))):
        for i, table in enumerate(t._all_tables(frame)):
            f = floats(table); print(label, i, "floats", len(f), "different", len(set(f)), "not whole", len({x for x in f if x != int(x)}), "json", len(json.dumps(table)))
