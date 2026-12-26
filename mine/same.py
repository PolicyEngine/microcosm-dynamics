import json
a, b = (json.load(open(n)) for n in ("old.json", "new.json"))
assert list(a) == list(b)
for kind in ("uneven", "plain", "copied"):
    names = [n for n in a if n.startswith(kind)]
    print(kind, sum(a[n] == b[n] for n in names), "of", len(names), "sets have the same bytes,", sum(len(a[n]) for n in names), "bytes")
