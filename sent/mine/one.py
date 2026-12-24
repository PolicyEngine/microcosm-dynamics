"""Prices the eleven families with the program in one folder and saves its tables: one.py SCRIPTS OUT"""
import sys
import time
sys.path.insert(0, sys.argv[1])
from joined_run_invented import families, run
start = time.time()
lives = families.invented_lives()
priced = run.three_runs(lives)
for law in ("today", "changed"):
    for name in ("paid", "records", "outcomes"):
        getattr(priced[law], name).to_csv(f"{sys.argv[2]}-{law}-{name}.csv", index=False)
print(sys.argv[2], f"{time.time() - start:.0f} s")
