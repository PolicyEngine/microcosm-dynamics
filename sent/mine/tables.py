"""Compares the saved tables row by row."""
import pandas as pd
KEYS = {
    "paid": ["month", "group", "worker_id", "person_id", "role"],
    "records": ["month", "worker_id"],
    "outcomes": ["month", "group", "people", "reason"],
}
for law in ("today", "changed"):
    for name, keys in KEYS.items():
        old, new = (pd.read_csv(f"{w}-{law}-{name}.csv", keep_default_na=False, dtype=str) for w in ("old", "new"))
        assert list(old.columns) == list(new.columns) == [*keys, "dollars"] or set(old.columns) == {*keys, "dollars"}
        assert not old[keys].duplicated().any() and not new[keys].duplicated().any()
        both = old.merge(new, on=keys, how="outer", suffixes=("_old", "_new"), indicator=True)
        odd = both[(both["_merge"] != "both") | (both["dollars_old"] != both["dollars_new"])]
        print(f"{law} {name}: {len(old)} rows before, {len(new)} after, {len(odd)} differ, same order {old[keys].equals(new[keys])}")
        for row in odd.itertuples(index=False):
            month = int(row.month)
            where = [f"{k} {getattr(row, k)}" for k in keys if k != "month"]
            print(f"   {month // 12}-{month % 12 + 1:02d}", *where, ":", row.dollars_old, "->", row.dollars_new)
