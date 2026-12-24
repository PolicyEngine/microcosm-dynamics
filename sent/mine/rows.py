"""Usage: rows.py OLD NEW. Compares every row of the three runs of the eleven families."""
import importlib
import sys

tables, names = {}, ("paid", "outcomes", "records")
for folder in sys.argv[1:3]:
    for name in [n for n in sys.modules if n.startswith("joined_run_inv")]:
        del sys.modules[name]
    sys.path.insert(0, folder)
    run = importlib.import_module("joined_run_invented.run")
    lives = run.invented_lives()
    print(folder, "book", lives.digest())
    for law, priced in run.three_runs(lives).items():
        for name in names:
            tables.setdefault((law, name), []).append(getattr(priced, name))
        tables.setdefault((law, "calls"), []).append(priced.calls)
    sys.path.remove(folder)
for key, (one, other) in tables.items():
    same = one == other if key[1] == "calls" else one.equals(other)
    print(*key, "" if key[1] == "calls" else f"{len(one)} rows", "the same" if same else "DIFFERENT")
