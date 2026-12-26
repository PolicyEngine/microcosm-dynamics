import json, sys
old, new = (json.load(open(p)) for p in sys.argv[1:])
assert list(old) == list(new)
for at in old:
    a, b = old[at], new[at]
    differ = [k for k in {*a, *b} if a.get(k) != b.get(k)]
    print(at, "|", len(a), "entries |", len(differ), "differ", sorted(differ)[:4], b.get("refused", "")[:150])
    for k in sorted(differ)[:2]: print("   ", str(a.get(k))[:200], "->", str(b.get(k))[:200])
