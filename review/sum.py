"""Add up the TALLY lines of the parallel runs."""
import re, sys
from collections import Counter
total = Counter()
for path in sys.argv[1:]:
    for line in open(path):
        if line.startswith("TALLY"):
            *name, count = [x.strip() for x in line[6:].rsplit("|", 1)]
            total[name[0]] += int(count)
for name, count in sorted(total.items()): print(count, "|", name)
