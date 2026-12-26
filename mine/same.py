"""Compare two files of unrounded tables, set by set."""
import json, sys

old, new = sys.argv[1:]
a, b = (json.load(open(name)) for name in (old, new))
assert list(a) == list(b)
for kind in ("uneven", "plain", "copied"):
    names = [n for n in a if n.startswith(kind)]
    size = sum(len(a[n]) for n in names)
    print(old, new, kind, sum(a[n] == b[n] for n in names), "of", len(names), "sets have the same bytes,", size, "bytes")
