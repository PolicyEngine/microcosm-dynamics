"""List every NUMBER token of the two files by line, and tally my classes.

Reads the tests and classes.txt, whose lines hold a file, letters
and the line of code, with tabs between. Imports nothing from the files.
"""

import ast
import sys
import tokenize
from collections import Counter
from pathlib import Path

top = Path(".")
classes, used = {}, set()
listed = top / "mine/classes.txt"
if listed.exists():
    for row in listed.read_text().splitlines():
        if row.strip() and not row.startswith("#"):
            name, letters, code = row.split("\t")
            assert classes.setdefault((name, code), letters) == letters, row
bad, lines = 0, []
for name in ("compared_tables", "source_groups"):
    path = top / f"tests/group_breakdowns/test_{name}.py"
    source = path.read_text().splitlines()
    ast.parse(path.read_text())
    found = {}
    with path.open("rb") as f:
        for token in tokenize.tokenize(f.readline):
            if token.type == tokenize.NUMBER:
                found.setdefault(token.start[0], []).append(token.string)
    tally = Counter()
    for line, numbers in found.items():
        code = source[line - 1].strip()
        letters = classes.get((name, code), "")
        used.add((name, code))
        if len(letters) != len(numbers):
            bad += 1
            lines.append(f"{name}\t{letters or '?' * len(numbers)}\t{code}")
        tally.update(letters)
    count = sum(map(len, found.values()))
    print(name, count, "numbers", dict(sorted(tally.items())))
print("listed but absent:", [*sorted(set(classes) - used)])
print("lines without a full class:", bad)
print(*lines, sep="\n")
sys.exit(bad > 0)
