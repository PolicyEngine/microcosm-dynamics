"""Writes every row of a program as text. Usage: rows.py SCRIPTS NAME"""
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
from joined_run_invented import families, run

lives = families.invented_lives()
print(sys.argv[2], "book", lives.digest()[:16])
for law, priced in run.three_runs(lives).items():
    for table in ("paid", "outcomes", "records"):
        path = Path("mine") / f"{sys.argv[2]}-{law}-{table}.csv"
        getattr(priced, table).to_csv(path, index=False)
