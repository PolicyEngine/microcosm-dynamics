"""Add up what the parallel runs counted."""
import os, sys
from collections import Counter
total = Counter()
for path in sys.argv[1:]:
    for line in open(path) if os.path.exists(path) else ():
        name, count = line.rstrip("\n").rsplit("\t", 1); total[name] += int(count)
kinds = {}
for name, count in total.items():
    a, b = name.split(" | "); kinds.setdefault(a, []).append(f"{b} {count}".strip())
for a, b in sorted(kinds.items()): print(f"{a}: {'; '.join(sorted(b))}")
