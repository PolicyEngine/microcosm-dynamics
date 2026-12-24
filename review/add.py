"""Tallies of the same kind added up, in a few long lines."""
import sys
from collections import defaultdict
all_ = defaultdict(lambda: defaultdict(int))
for p in sys.argv[1:]:
    try: head, *rows = open(p).read().splitlines()
    except (OSError, ValueError): print("nothing from", p.split("/")[-1]); continue
    kind = head.split(",")[0]
    for r in rows:
        v, k = r.split("\t"); all_[kind][k] = max(all_[kind][k], int(v)) if k == "slowest" else all_[kind][k] + int(v)
for kind, t in all_.items():
    print("##", kind)
    apart = {k: t.pop(k) for k in list(t) if k.startswith("option APART")}
    if apart: t["option APART, " + " and ".join(sorted({k.split(": ")[1] for k in apart})) + ", in up to 8 groups"] = max(apart.values())
    print("; ".join(f"{k} = {v}" for k, v in sorted(t.items())))
