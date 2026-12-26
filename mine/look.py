"""What the copy holds, and how the files that the readers use write keys."""
import collections, json
from pathlib import Path
D = Path("data/external")
print("data there:", sorted(str(p) for p in D.rglob("*") if p.is_file())[:60] if D.exists() else None)
for year in (2010, 2023):
    p = D / f"nchs_life_tables_{year}.json"
    if not p.exists():
        continue
    t = json.loads(p.read_text(encoding="utf-8"), parse_float=lambda s: "F" + s)
    print(p.name, sorted(t), type(t["vintage_year"]).__name__, t["vintage_year"], sorted(t["tables"]))
    for sex, rows in t["tables"].items():
        print(sex, len(rows), collections.Counter(type(r["age"]).__name__ for r in rows), rows[0], rows[-1])
        print(" qx kinds", collections.Counter(type(r["qx"]).__name__ for r in rows))
for which in ("2008", "2023"):
    p = D / f"di_asr_{which}" / "tables.json"
    if not p.exists():
        continue
    t = json.loads(p.read_text(encoding="utf-8"))
    print(which, sorted(t)[:12])
    if which == "2008":
        s = t["asr"]["2008"]["stock_distribution"]
        print(sorted(t["asr"]), sorted(s), {k: v for k, v in s["men"].items()} if len(str(s["men"])) < 1500 else list(s["men"]))
        print(t["asr"]["2007"]["terminations_workers_by_reason"])
    else:
        for name in ("Table 19", "Table 50"):
            print(t[name]["tsv"][:900])
